#!/usr/bin/env python3
"""Local-only, private-repository pilot: stage an issuer-owned secret from BWS.

This deliberately does not issue, overwrite, promote, or revoke credentials.
The existing CredGraph audit never invokes this executable.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import tempfile
import uuid


class Refused(Exception):
    pass


def require(condition, code):
    if not condition:
        raise Refused(code)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def strict_json(raw):
    def pairs(items):
        data = dict(items)
        require(len(data) == len(items), 'DUPLICATE_KEY')
        return data
    try:
        return json.loads(raw, object_pairs_hook=pairs)
    except (ValueError, UnicodeError):
        raise Refused('INVALID_JSON') from None


def read_private(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as f:
            info = os.fstat(f.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                    and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
                    'PRIVATE_FILE_REQUIRED')
            raw = f.read(65537)
            require(len(raw) <= 65536, 'FILE_TOO_LARGE')
        return strict_json(raw)
    except OSError:
        raise Refused('PRIVATE_FILE_REQUIRED') from None


def ensure_private_dir(path):
    try:
        info = path.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o700, 'PRIVATE_DIRECTORY_REQUIRED')
    except OSError:
        raise Refused('PRIVATE_DIRECTORY_REQUIRED') from None


def write_new(path, obj):
    ensure_private_dir(path.parent)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as f:
            f.write(canonical(obj) + b'\n')
            f.flush()
            os.fsync(f.fileno())
        sync_dir(path.parent)
    except OSError:
        raise Refused('PRIVATE_WRITE_OR_REPLAY_REFUSED') from None


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def uuid_ok(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', value))


def timestamp(value):
    require(isinstance(value, str) and bool(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z', value)), 'BAD_TIMESTAMP')
    try:
        return dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise Refused('BAD_TIMESTAMP') from None


def policy_valid(p):
    keys = {'version', 'repo', 'repo_id', 'source_project', 'source_secret',
            'source_revision', 'consumer', 'mode', 'previous_secret'}
    require(isinstance(p, dict) and set(p) == keys and type(p['version']) is int
            and p['version'] == 1, 'BAD_POLICY')
    require(isinstance(p['repo'], str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}', p['repo'])), 'BAD_REPO')
    require(type(p['repo_id']) is int and p['repo_id'] > 0, 'BAD_REPO_ID')
    require(uuid_ok(p['source_project']) and uuid_ok(p['source_secret']), 'BAD_SOURCE_ID')
    timestamp(p['source_revision'])
    require(isinstance(p['consumer'], str) and re.fullmatch(r'[A-Za-z0-9_./-]{1,120}', p['consumer']), 'BAD_CONSUMER')
    require(p['mode'] in ('create', 'stage-rotation'), 'BAD_MODE')
    prev = p['previous_secret']
    require((p['mode'] == 'create' and prev is None) or
            (p['mode'] == 'stage-rotation' and isinstance(prev, str) and
             re.fullmatch(r'[A-Z_][A-Z0-9_]{0,100}', prev) and not prev.startswith('GITHUB_')),
            'BAD_PREVIOUS_SECRET')
    return p


def make_plan(p, now, nonce=None):
    policy_valid(p)
    nonce = nonce or uuid.uuid4().hex
    require(isinstance(nonce, str) and re.fullmatch(r'[a-f0-9]{32}', nonce), 'BAD_PLAN_ID')
    when = now.astimezone(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    expires = (now + dt.timedelta(hours=1)).astimezone(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    body = {'version': 1, 'id': nonce, 'issued': when, 'expires': expires,
            'policy_digest': digest(p), 'binding': p,
            'stage_secret': 'CREDGRAPH_STAGE_' + nonce.upper(),
            'operations': ['verify-private-repository', 'check-stage-absent',
                           'read-exact-bitwarden-revision', 'create-stage-secret',
                           'verify-stage-metadata'],
            'promotion': 'manual-consumer-verification-required',
            'revocation': 'not-supported'}
    return dict(body, digest=digest(body))


def review_plan(p, plan, approval, now):
    require(isinstance(plan, dict) and 'issued' in plan and 'id' in plan, 'BAD_PLAN')
    issued = timestamp(plan['issued'])
    expected = make_plan(p, issued, plan['id'])
    require(canonical(plan) == canonical(expected) and isinstance(approval, str) and approval == expected['digest'], 'PLAN_OR_APPROVAL_MISMATCH')
    require(issued <= now < timestamp(expected['expires']), 'PLAN_EXPIRED_OR_FUTURE')
    return expected


class Provider:
    """Fixed subprocesses, isolated homes, explicit separate operator tokens."""
    def __init__(self, workdir):
        self.workdir = pathlib.Path(workdir).resolve()
        self.bws = shutil.which('bws')
        self.gh = shutil.which('gh')
        require(self.bws and self.gh and os.path.isabs(self.bws) and os.path.isabs(self.gh), 'CLI_MISSING')
        for env in ('BWS_ACCESS_TOKEN', 'CREDGRAPH_STAGE_GITHUB_TOKEN'):
            require(bool(os.getenv(env)), 'OPERATOR_TOKEN_MISSING')
        for name in ('bws', 'gh'):
            (self.workdir / name).mkdir(mode=0o700)

    def run(self, tool, args, data=None):
        home = self.workdir / tool
        env = {'HOME': str(home), 'XDG_CONFIG_HOME': str(home), 'PATH': os.defpath,
               'LANG': 'C.UTF-8', 'TERM': 'dumb'}
        if tool == 'gh':
            env.update({'GH_TOKEN': os.environ['CREDGRAPH_STAGE_GITHUB_TOKEN'],
                        'GH_HOST': 'github.com', 'GH_PROMPT_DISABLED': '1',
                        'GH_CONFIG_DIR': str(home), 'NO_COLOR': '1'})
        else:
            env['BWS_ACCESS_TOKEN'] = os.environ['BWS_ACCESS_TOKEN']
        try:
            result = subprocess.run([getattr(self, tool), *args], input=data or b'',
                                    env=env, cwd=home, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=30, check=False)
        except (OSError, subprocess.SubprocessError):
            raise Refused('PROVIDER_FAILED') from None
        require(result.returncode == 0 and len(result.stdout) <= 2_000_000, 'PROVIDER_FAILED')
        return result.stdout

    def repo(self, p):
        return strict_json(self.run('gh', ['api', '--hostname', 'github.com', '--method', 'GET', 'repos/' + p['repo']]))

    def names(self, p):
        page, names, count = 1, set(), None
        while page <= 20:
            resp = strict_json(self.run('gh', ['api', '--hostname', 'github.com', '--method', 'GET',
                f"repos/{p['repo']}/actions/secrets?per_page=100&page={page}"]))
            require(isinstance(resp, dict) and type(resp.get('total_count')) is int
                    and isinstance(resp.get('secrets'), list), 'METADATA_UNAVAILABLE')
            if count is None:
                count = resp['total_count']
            require(0 <= count <= 2000 and resp['total_count'] == count, 'METADATA_INCONSISTENT')
            for row in resp['secrets']:
                require(isinstance(row, dict) and isinstance(row.get('name'), str) and row['name'] not in names,
                        'METADATA_INCONSISTENT')
                names.add(row['name'])
            if len(names) == count:
                return names
            require(len(resp['secrets']) == 100 and len(names) < count, 'METADATA_INCOMPLETE')
            page += 1
        raise Refused('METADATA_INCOMPLETE')

    def source(self, p):
        raw = self.run('bws', ['secret', 'get', p['source_secret'], '--output', 'json'])
        row = strict_json(raw)
        if isinstance(row, list) and len(row) == 1:
            row = row[0]
        require(isinstance(row, dict) and row.get('id') == p['source_secret']
                and row.get('projectId') == p['source_project']
                and row.get('revisionDate') == p['source_revision'], 'SOURCE_DRIFT')
        value = row.get('value')
        # Only single-line opaque credentials in this pilot. Reject normalization risks.
        require(isinstance(value, str) and re.fullmatch(r'[!-~]{1,4096}', value), 'UNSUPPORTED_SECRET_FORMAT')
        return value.encode('ascii')

    def stage(self, p, name, value):
        self.run('gh', ['secret', 'set', name, '--app', 'actions', '--repo', 'github.com/' + p['repo']], value)


def check_repo(provider, p):
    r = provider.repo(p)
    require(isinstance(r, dict) and r.get('private') is True and r.get('id') == p['repo_id']
            and isinstance(r.get('full_name'), str) and r['full_name'].lower() == p['repo'].lower()
            and r.get('archived') is False, 'PRIVATE_TARGET_NOT_VERIFIED')


def execute(p, plan, approval, now, state, provider_factory=Provider):
    plan = review_plan(p, plan, approval, now)
    ensure_private_dir(state)
    # O_EXCL claim is durable, including crashes; no automatic retry after uncertain writes.
    claim = state / (plan['id'] + '.claim.json')
    write_new(claim, {'plan_digest': plan['digest'], 'status': 'started'})
    result_path = state / (plan['id'] + '.result.json')
    stage = plan['stage_secret']
    status = 'failed_closed'
    try:
        with tempfile.TemporaryDirectory(prefix='provider-', dir=state) as d:
            provider = provider_factory(d)
            check_repo(provider, p)
            before = provider.names(p)
            require(stage not in before, 'STAGE_ALREADY_EXISTS')
            require(p['previous_secret'] is None or p['previous_secret'] in before, 'PREVIOUS_SECRET_NOT_FOUND')
            value = provider.source(p)
            # Recheck just before writing. GitHub PUT is not atomic create-only, so
            # the policy requires an isolated, single-writer disposable repository.
            check_repo(provider, p)
            require(provider.names(p) == before, 'TARGET_DRIFT')
            provider.stage(p, stage, value)
            del value
            require(provider.names(p) == before | {stage}, 'STAGE_METADATA_UNVERIFIED')
            status = 'staged_metadata_only'
    finally:
        write_new(result_path, {'plan_digest': plan['digest'], 'status': status})
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for cmd in ('plan', 'apply'):
        s = sub.add_parser(cmd)
        s.add_argument('--policy', type=pathlib.Path, required=True)
        s.add_argument('--plan', type=pathlib.Path, required=True)
        if cmd == 'apply':
            s.add_argument('--approve', required=True)
            s.add_argument('--state-dir', type=pathlib.Path, required=True)
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        require(os.getenv('CI', '').lower() not in ('true', '1') and not os.getenv('GITHUB_ACTIONS'), 'LOCAL_OPERATOR_ONLY')
        p = policy_valid(read_private(args.policy))
        now = dt.datetime.now(dt.timezone.utc)
        if args.command == 'plan':
            plan = make_plan(p, now)
            write_new(args.plan, plan)
            print('planned; inspect private plan and approve its exact digest')
        else:
            print(execute(p, read_private(args.plan), args.approve, now, args.state_dir))
        return 0
    except Refused as e:
        print('refused: ' + str(e))
        return 2
    except Exception:
        # Never serialize exceptions, provider responses, values or tracebacks.
        print('refused: INTERNAL_FAILURE')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
