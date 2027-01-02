import datetime as dt
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / 'credgraph-stage.py'
SPEC = importlib.util.spec_from_file_location('stage', SCRIPT)
stage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stage)
CANARY = 'FIXTURE_VALUE_NOT_A_REAL_SECRET'
POLICY = {'version': 1, 'repo': 'example/disposable', 'repo_id': 12345,
          'source_project': '11111111-1111-4111-8111-111111111111',
          'source_secret': '22222222-2222-4222-8222-222222222222',
          'source_revision': '2026-12-30T12:34:56.123456Z', 'consumer': 'fixture.yml',
          'mode': 'stage-rotation', 'previous_secret': 'PREVIOUS'}


class Fake:
    def __init__(self):
        self.log = []
        self.existing = {'PREVIOUS'}
        self.private = True
        self.fail_at = None

    def repo(self, p):
        self.log.append('repo')
        return {'private': self.private, 'id': p['repo_id'], 'full_name': p['repo'], 'archived': False}

    def names(self, p):
        self.log.append('names')
        if self.fail_at == 'verify' and 'stage' in self.log:
            raise stage.Refused('METADATA_UNAVAILABLE')
        return self.existing.copy()

    def source(self, p):
        self.log.append('source')
        if self.fail_at == 'source':
            raise stage.Refused('SOURCE_DRIFT')
        return CANARY.encode()

    def stage(self, p, name, value):
        self.log.append('stage')
        assert value == CANARY.encode()
        assert name not in self.existing
        self.existing.add(name)
        if self.fail_at == 'stage':
            raise stage.Refused('PROVIDER_FAILED')


class StageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = pathlib.Path(self.temp.name)
        self.state.chmod(0o700)
        self.now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        self.plan = stage.make_plan(POLICY, self.now)
        self.fake = Fake()

    def tearDown(self):
        self.temp.cleanup()

    def execute(self, plan=None, approval=None, now=None, policy=None):
        return stage.execute(policy or POLICY, plan or self.plan, approval or self.plan['digest'],
                             now or self.now, self.state, lambda _: self.fake)

    def assert_private(self):
        for path in self.state.glob('*.json'):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(CANARY, path.read_text())

    def test_stage_leaves_previous_intact(self):
        self.assertEqual(self.execute(), 'staged_metadata_only')
        self.assertEqual(self.fake.existing, {'PREVIOUS', self.plan['stage_secret']})
        self.assertEqual(self.fake.log, ['repo', 'names', 'source', 'repo', 'names', 'stage', 'names'])
        self.assert_private()

    def test_create_without_previous(self):
        p = dict(POLICY, mode='create', previous_secret=None)
        plan = stage.make_plan(p, self.now)
        self.assertEqual(self.execute(plan, plan['digest'], policy=p), 'staged_metadata_only')

    def test_digest_change_approval_change_and_expired_fail_before_provider(self):
        mutated = dict(self.plan, stage_secret='PREVIOUS')
        for plan, approval, now in [(mutated, self.plan['digest'], self.now),
                                   (self.plan, 'wrong', self.now),
                                   (self.plan, self.plan['digest'], self.now + dt.timedelta(hours=1))]:
            with self.assertRaises(stage.Refused):
                self.execute(plan, approval, now)
        self.assertEqual(self.fake.log, [])
        self.assertEqual(list(self.state.iterdir()), [])

    def test_policy_change_rejected(self):
        with self.assertRaises(stage.Refused):
            self.execute(policy=dict(POLICY, repo='example/other'))
        self.assertEqual(self.fake.log, [])

    def test_public_target_no_secret_read(self):
        self.fake.private = False
        with self.assertRaises(stage.Refused):
            self.execute()
        self.assertEqual(self.fake.log, ['repo'])

    def test_stage_collision_no_read_or_write(self):
        self.fake.existing.add(self.plan['stage_secret'])
        with self.assertRaises(stage.Refused):
            self.execute()
        self.assertNotIn('source', self.fake.log)
        self.assertNotIn('stage', self.fake.log)

    def test_missing_previous_refuses(self):
        self.fake.existing.clear()
        with self.assertRaises(stage.Refused):
            self.execute()
        self.assertNotIn('source', self.fake.log)

    def test_source_drift_refuses(self):
        self.fake.fail_at = 'source'
        with self.assertRaises(stage.Refused):
            self.execute()
        self.assertNotIn('stage', self.fake.log)

    def test_target_drift_refuses(self):
        original = self.fake.source
        def source(p):
            self.fake.existing.add('UNEXPECTED')
            return original(p)
        self.fake.source = source
        with self.assertRaises(stage.Refused):
            self.execute()
        self.assertNotIn('stage', self.fake.log)

    def test_replay_and_uncertain_write_refuse(self):
        self.fake.fail_at = 'stage'
        with self.assertRaises(stage.Refused):
            self.execute()
        self.assertIn('PREVIOUS', self.fake.existing)
        self.assertIn(self.plan['stage_secret'], self.fake.existing)
        before = self.fake.log.copy()
        with self.assertRaises(stage.Refused):
            self.execute()
        self.assertEqual(before, self.fake.log)
        self.assert_private()
        result = json.loads((self.state / (self.plan['id'] + '.result.json')).read_text())
        self.assertEqual(result['status'], 'failed_closed')

    def test_failed_metadata_does_not_claim_verified(self):
        self.fake.fail_at = 'verify'
        with self.assertRaises(stage.Refused):
            self.execute()
        self.assertNotIn('staged_metadata_only', (self.state / (self.plan['id'] + '.result.json')).read_text())

    def test_file_permissions_symlink_and_duplicate_json(self):
        file = self.state / 'policy.json'
        file.write_text(json.dumps(POLICY))
        file.chmod(0o644)
        with self.assertRaises(stage.Refused):
            stage.read_private(file)
        file.chmod(0o600)
        self.assertEqual(stage.read_private(file), POLICY)
        link = self.state / 'link'
        link.symlink_to(file)
        with self.assertRaises(stage.Refused):
            stage.read_private(link)
        file.write_text('{"a":1,"a":2}')
        with self.assertRaises(stage.Refused):
            stage.read_private(file)

    def test_offline_cli_plan(self):
        p = self.state / 'policy.json'
        stage.write_new(p, POLICY)
        environ = {'PATH': '/nonexistent'}
        r = subprocess.run([sys.executable, str(SCRIPT), 'plan', '--policy', str(p), '--plan', str(self.state / 'plan.json')],
                           env=environ, capture_output=True, check=True)
        self.assertIn(b'planned', r.stdout)
        self.assert_private()

    def test_provider_fixed_commands_and_separate_env(self):
        with mock.patch.object(stage.shutil, 'which', side_effect=lambda n: '/usr/bin/' + n), mock.patch.dict(os.environ,
                {'BWS_ACCESS_TOKEN':'fixture_bws', 'CREDGRAPH_STAGE_GITHUB_TOKEN':'fixture_gh', 'GH_DEBUG':'api', 'HTTPS_PROXY':'unexpected'}):
            provider = stage.Provider(self.state)
            source = {'id': POLICY['source_secret'], 'projectId': POLICY['source_project'],
                      'revisionDate': POLICY['source_revision'], 'value': CANARY}
            with mock.patch.object(stage.subprocess, 'run', side_effect=[
                    subprocess.CompletedProcess([], 0, json.dumps(source).encode()),
                    subprocess.CompletedProcess([], 0, b'')]) as run:
                value = provider.source(POLICY)
                provider.stage(POLICY, self.plan['stage_secret'], value)
                a, b = run.call_args_list
                self.assertEqual(a.args[0], ['/usr/bin/bws','secret','get',POLICY['source_secret'],'--output','json'])
                self.assertNotIn('GH_TOKEN', a.kwargs['env'])
                self.assertEqual(b.kwargs['input'], CANARY.encode())
                self.assertNotIn(CANARY, ' '.join(b.args[0]))
                self.assertNotIn('BWS_ACCESS_TOKEN', b.kwargs['env'])
                self.assertNotIn('GH_DEBUG', b.kwargs['env'])
                self.assertNotIn('HTTPS_PROXY', b.kwargs['env'])
                self.assertEqual(b.kwargs['stderr'], subprocess.DEVNULL)

    def test_real_cli_with_fake_binaries(self):
        # Execute the actual entry point and subprocess boundary, not the network.
        bin_dir = self.state / 'bin'
        bin_dir.mkdir()
        sink = self.state / 'synthetic-sink.json'
        sink.write_text(json.dumps(['PREVIOUS']))
        bws = bin_dir / 'bws'
        gh = bin_dir / 'gh'
        bws.write_text(f"#!{sys.executable}\nimport os,json,sys\n"
                       f"assert 'GH_TOKEN' not in os.environ\n"
                       f"assert sys.argv[1:] == {['secret','get',POLICY['source_secret'],'--output','json']!r}\n"
                       f"print(json.dumps({dict(id=POLICY['source_secret'],projectId=POLICY['source_project'],revisionDate=POLICY['source_revision'],value=CANARY)!r}))\n")
        gh.write_text(f"#!{sys.executable}\nimport os,json,sys,pathlib\n"
                      f"assert 'BWS_ACCESS_TOKEN' not in os.environ\n"
                      f"p=pathlib.Path({str(sink)!r}); names=json.loads(p.read_text())\n"
                      f"if sys.argv[1:3]==['secret','set']:\n"
                      f" assert sys.argv[4:]==['--app','actions','--repo','github.com/example/disposable']\n"
                      f" assert sys.argv[3] not in names and sys.stdin.buffer.read()=={CANARY.encode()!r}\n"
                      f" names.append(sys.argv[3]); p.write_text(json.dumps(names))\n"
                      f" print({CANARY!r}); print({CANARY!r},file=sys.stderr)\n"
                      f"elif sys.argv[-1]=='repos/example/disposable':\n"
                      f" print(json.dumps({dict(private=True,id=12345,full_name='example/disposable',archived=False)!r}))\n"
                      f"else: print(json.dumps(dict(total_count=len(names),secrets=[dict(name=n) for n in names])))\n")
        bws.chmod(0o700)
        gh.chmod(0o700)
        policy_path = self.state / 'policy.json'
        plan_path = self.state / 'plan.json'
        stage.write_new(policy_path, POLICY)
        env = {'PATH':str(bin_dir), 'BWS_ACCESS_TOKEN':'fixture_bws', 'CREDGRAPH_STAGE_GITHUB_TOKEN':'fixture_gh'}
        cmd = [sys.executable, str(SCRIPT)]
        r = subprocess.run(cmd + ['plan','--policy',str(policy_path),'--plan',str(plan_path)],env=env,capture_output=True,check=True)
        plan = json.loads(plan_path.read_text())
        r = subprocess.run(cmd + ['apply','--policy',str(policy_path),'--plan',str(plan_path),'--approve',plan['digest'],'--state-dir',str(self.state)],env=env,capture_output=True,check=True)
        self.assertEqual(r.stdout,b'staged_metadata_only\n')
        self.assertNotIn(CANARY.encode(),r.stdout+r.stderr)
        self.assertEqual(set(json.loads(sink.read_text())), {'PREVIOUS',plan['stage_secret']})

    def test_bad_revision_or_value_rejected_by_real_adapter(self):
        with mock.patch.object(stage.shutil, 'which', side_effect=lambda n: '/usr/bin/' + n), mock.patch.dict(os.environ,
                {'BWS_ACCESS_TOKEN':'fixture_bws', 'CREDGRAPH_STAGE_GITHUB_TOKEN':'fixture_gh'}):
            provider = stage.Provider(self.state)
            row = {'id': POLICY['source_secret'], 'projectId': POLICY['source_project'],
                   'revisionDate': POLICY['source_revision'], 'value': CANARY}
            for change in ({'revisionDate':'changed'}, {'projectId':'changed'}, {'value':'line\nbreak'}):
                with mock.patch.object(provider, 'run', return_value=json.dumps(dict(row, **change)).encode()):
                    with self.assertRaises(stage.Refused):
                        provider.source(POLICY)

    def test_pagination_requires_complete_consistent_metadata(self):
        with mock.patch.object(stage.shutil, 'which', side_effect=lambda n: '/usr/bin/' + n), mock.patch.dict(os.environ,
                {'BWS_ACCESS_TOKEN':'fixture_bws', 'CREDGRAPH_STAGE_GITHUB_TOKEN':'fixture_gh'}):
            provider = stage.Provider(self.state)
            page1 = {'total_count':101,'secrets':[{'name':f'S{i}'} for i in range(100)]}
            page2 = {'total_count':101,'secrets':[{'name':'S100'}]}
            with mock.patch.object(provider, 'run', side_effect=[json.dumps(page1).encode(),json.dumps(page2).encode()]):
                self.assertEqual(len(provider.names(POLICY)), 101)
            with mock.patch.object(provider, 'run', return_value=json.dumps({'total_count':2,'secrets':[{'name':'S0'}]}).encode()):
                with self.assertRaises(stage.Refused):
                    provider.names(POLICY)


if __name__ == '__main__':
    unittest.main()
