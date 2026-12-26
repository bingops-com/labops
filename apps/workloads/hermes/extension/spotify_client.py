"""Read-only Spotify credentials, isolated from model tools and briefing collectors."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urlencode

CLIENT_ID='eeb022b993b94aef94a3fcc529d89eac'
REDIRECT_URI='http://127.0.0.1:8765/callback'
SCOPES={'playlist-read-private'}
MAX_BYTES=1024*1024


@contextmanager
def credential_lock(path):
    # Native no_agent cron scripts are separate processes. Serialize their
    # refresh/rotation with the gateway and the consent callback on the PVC.
    import fcntl
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if path.parent.is_symlink():raise SpotifyError('unsafe_credential_path')
    descriptor=os.open(str(path.with_suffix('.lock')),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(descriptor,fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor,fcntl.LOCK_UN);os.close(descriptor)


class SpotifyError(RuntimeError):
    def __init__(self,code,status=None,retry_after=None):
        self.code,self.status,self.retry_after=code,status,retry_after
        super().__init__('Spotify operation unavailable ('+code+'); private response suppressed')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise SpotifyError('unexpected_redirect')


def request_json(url,*,form=None,access_token=None):
    if not (url=='https://accounts.spotify.com/api/token' or url.startswith('https://api.spotify.com/v1/')):
        raise ValueError('Unapproved Spotify endpoint')
    headers={'Accept':'application/json','User-Agent':'Hubertnetes-LabOps/1.0'}
    if form is not None:headers['Content-Type']='application/x-www-form-urlencoded'
    if access_token:headers['Authorization']='Bearer '+access_token
    request=urllib.request.Request(url,headers=headers,data=urlencode(form).encode() if form is not None else None,method='POST' if form is not None else 'GET')
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=20) as response:raw=response.read(MAX_BYTES+1)
    except urllib.error.HTTPError as error:
        code='http_error'
        if url=='https://accounts.spotify.com/api/token':
            try:
                value=json.loads(error.read(4096)).get('error')
                if value in {'invalid_grant','invalid_client','invalid_scope','temporarily_unavailable'}:code=value
            except (ValueError,TypeError,AttributeError):pass
        retry=error.headers.get('Retry-After','') if error.headers else ''
        raise SpotifyError(code,error.code,min(3600,int(retry)) if retry.isdecimal() else None) from None
    except (urllib.error.URLError,TimeoutError):raise SpotifyError('network_error') from None
    if len(raw)>MAX_BYTES:raise SpotifyError('response_too_large')
    try:value=json.loads(raw)
    except ValueError:raise SpotifyError('invalid_response') from None
    if not isinstance(value,dict):raise SpotifyError('invalid_response')
    return value


def atomic_private_json(path,value,*,replace=True):
    path=Path(path).expanduser()
    if path.is_symlink():raise SpotifyError('unsafe_credential_path')
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if path.parent.is_symlink():raise SpotifyError('unsafe_credential_path')
    handle,temporary=tempfile.mkstemp(prefix='.spotify-',dir=path.parent)
    try:
        with os.fdopen(handle,'w') as stream:
            os.chmod(temporary,0o600)
            json.dump(value,stream);stream.write('\n');stream.flush();os.fsync(stream.fileno())
        if replace:os.replace(temporary,path)
        else:
            # Atomic no-overwrite publication; an existing grant is never replaced implicitly.
            os.link(temporary,path);os.unlink(temporary)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)


def credential(value):
    if not isinstance(value,dict) or value.get('client_id')!=CLIENT_ID:raise SpotifyError('wrong_client')
    refresh=value.get('refresh_token')
    if not isinstance(refresh,str) or not 1<=len(refresh)<=8192:raise SpotifyError('invalid_credential')
    scope=value.get('scope','')
    if not isinstance(scope,str) or set(scope.split())!=SCOPES:raise SpotifyError('invalid_scope')
    if type(value.get('authorized_at')) not in {int,float}:raise SpotifyError('invalid_credential')
    return dict(client_id=CLIENT_ID,refresh_token=refresh,scope=' '.join(sorted(SCOPES)),authorized_at=value['authorized_at'])


def access_response(value,*,fallback_refresh=None):
    access=value.get('access_token');expires=value.get('expires_in');scope=value.get('scope')
    if not isinstance(access,str) or not access or value.get('token_type','').lower()!='bearer':raise SpotifyError('invalid_response')
    if type(expires) not in {int,float} or not 60<=expires<=86400:raise SpotifyError('invalid_response')
    if scope is not None and (not isinstance(scope,str) or set(scope.split())!=SCOPES):raise SpotifyError('invalid_scope')
    refresh=value.get('refresh_token',fallback_refresh)
    if not isinstance(refresh,str) or not 1<=len(refresh)<=8192:raise SpotifyError('invalid_response')
    return access,float(expires),refresh


class Client:
    def __init__(self,state_path,seed=None,transport=request_json):
        self.path=Path(state_path);self.seed=seed;self.transport=transport
        self.access=None;self.expires=0;self.lock=threading.Lock()

    def configured(self):return bool(self.seed if self.seed is not None else os.environ.get('HERMES_SPOTIFY_CREDENTIALS')) or self.path.exists()

    def _state(self):
        seed=self.seed if self.seed is not None else os.environ.get('HERMES_SPOTIFY_CREDENTIALS','')
        if self.path.is_symlink():raise SpotifyError('unsafe_credential_path')
        saved=None
        if self.path.exists():
            try:saved=json.loads(self.path.read_text())
            except (OSError,ValueError):raise SpotifyError('invalid_local_state') from None
            if not isinstance(saved,dict):raise SpotifyError('invalid_local_state')
        if not seed:
            if not saved or saved.get('origin')!='hosted_oauth':raise SpotifyError('seed_required')
            if saved.get('reauthorization_required'):raise SpotifyError('reauthorization_required')
            fingerprint=saved.get('seed_fingerprint')
            if not isinstance(fingerprint,str) or len(fingerprint)!=64:raise SpotifyError('invalid_local_state')
            return dict(credential(saved),seed_fingerprint=fingerprint,origin='hosted_oauth')
        try:initial=credential(json.loads(seed))
        except (ValueError,TypeError):raise SpotifyError('invalid_credential') from None
        fingerprint=hashlib.sha256(json.dumps(initial,sort_keys=True).encode()).hexdigest()
        if saved and saved.get('seed_fingerprint')==fingerprint:
            if saved.get('reauthorization_required'):raise SpotifyError('reauthorization_required')
            return dict(credential(saved),seed_fingerprint=fingerprint)
        return dict(initial,seed_fingerprint=fingerprint)

    def token(self,force=False):
        with self.lock,credential_lock(self.path):
            # Re-read the seed before returning a cached token, so rotation takes effect.
            saved=self._state()
            fingerprint=saved['seed_fingerprint']
            if self.access and time.time()<self.expires-60 and not force and getattr(self,'fingerprint',None)==fingerprint:return self.access
            try:
                response=self.transport('https://accounts.spotify.com/api/token',form=dict(grant_type='refresh_token',client_id=CLIENT_ID,refresh_token=saved['refresh_token']))
                access,expires,refresh=access_response(response,fallback_refresh=saved['refresh_token'])
            except SpotifyError as error:
                if error.code=='invalid_grant':
                    # Discard the invalid grant while retaining its seed tombstone.
                    atomic_private_json(self.path,dict(seed_fingerprint=fingerprint,reauthorization_required=True,origin=saved.get('origin','bitwarden')))
                    self.access=None;self.expires=0
                raise
            # Persist a returned refresh-token rotation before issuing subsequent requests.
            atomic_private_json(self.path,dict(saved,refresh_token=refresh))
            self.access,self.expires,self.fingerprint=access,time.time()+expires,fingerprint
            return self.access

    def verify_read_access(self):
        value=self.transport('https://api.spotify.com/v1/me/playlists?limit=1',access_token=self.token())
        if not isinstance(value.get('items'),list):raise SpotifyError('invalid_response')
        # Private metadata remains inside this connector; only a non-sensitive success fact leaves it.
        return dict(authenticated=True,private_playlist_read_verified=True)
