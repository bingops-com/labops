"""Owner-initiated PKCE consent callback. No public login/start or token endpoint."""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlencode,urlsplit

try:
    from .spotify_client import CLIENT_ID,SCOPES,SpotifyError,access_response,atomic_private_json,credential,credential_lock,request_json
except ImportError:  # Operator CLI, directly from the mounted ConfigMap.
    from spotify_client import CLIENT_ID,SCOPES,SpotifyError,access_response,atomic_private_json,credential,credential_lock,request_json

CALLBACK_URI='https://lab.bingo/integrations/spotify/callback'
PORT=8790
TTL=600


class Consent:
    def __init__(self,home,transport=request_json,*,lock=None):
        self.directory=Path(home)/'integrations/spotify'
        self.pending=self.directory/'pending-consent.json'
        self.credentials=self.directory/'credentials.json'
        self.transport=transport
        self.lock=lock if lock is not None else threading.Lock()

    def begin(self,*,replace=False):
        if os.environ.get('HERMES_SPOTIFY_CREDENTIALS'):raise SpotifyError('bitwarden_seed_present')
        if self.credentials.exists() and not replace:raise SpotifyError('credential_file_already_exists')
        # Do not silently invalidate another owner authorization link.
        if self.pending.exists():
            if self.pending.is_symlink():raise SpotifyError('unsafe_credential_path')
            try:previous=json.loads(self.pending.read_text())
            except (OSError,ValueError):raise SpotifyError('invalid_local_state') from None
            if not isinstance(previous,dict):raise SpotifyError('invalid_local_state')
            if previous.get('expires',0)>time.time():raise SpotifyError('consent_already_pending')
            self.pending.unlink()
        verifier=secrets.token_urlsafe(64);state=secrets.token_urlsafe(32)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        atomic_private_json(self.pending,dict(state_hash=hashlib.sha256(state.encode()).hexdigest(),verifier=verifier,
            expires=time.time()+TTL,replace=replace),replace=False)
        return 'https://accounts.spotify.com/authorize?'+urlencode(dict(client_id=CLIENT_ID,response_type='code',
            redirect_uri=CALLBACK_URI,scope=' '.join(sorted(SCOPES)),code_challenge_method='S256',code_challenge=challenge,state=state))

    def complete(self,state,code=None,denied=False):
        # Share the refresh client's lock: an in-flight old refresh must never
        # overwrite a newly consented grant or its revocation tombstone.
        with self.lock,credential_lock(self.credentials):return self._complete(state,code,denied)

    def _complete(self,state,code,denied):
        if os.environ.get('HERMES_SPOTIFY_CREDENTIALS'):raise SpotifyError('bitwarden_seed_present')
        if not isinstance(state,str) or not 1<=len(state)<=256:raise SpotifyError('invalid_state')
        if self.pending.is_symlink():raise SpotifyError('unsafe_credential_path')
        try:pending=json.loads(self.pending.read_text())
        except FileNotFoundError:raise SpotifyError('no_pending_consent') from None
        except (OSError,ValueError):raise SpotifyError('invalid_local_state') from None
        if not isinstance(pending,dict):raise SpotifyError('invalid_local_state')
        if not hmac.compare_digest(hashlib.sha256(state.encode()).hexdigest(),pending.get('state_hash','')):raise SpotifyError('invalid_state')
        if pending.get('expires',0)<time.time():
            self.pending.unlink();raise SpotifyError('consent_expired')
        # Consume before exchange; retries/replays cannot exchange the same code twice.
        self.pending.unlink()
        if denied:raise SpotifyError('authorization_denied')
        if not isinstance(code,str) or not 1<=len(code)<=8192:raise SpotifyError('missing_authorization_code')
        token=self.transport('https://accounts.spotify.com/api/token',form=dict(grant_type='authorization_code',code=code,
            redirect_uri=CALLBACK_URI,client_id=CLIENT_ID,code_verifier=pending['verifier']))
        _,_,refresh=access_response(token)
        if not isinstance(token.get('scope'),str) or set(token['scope'].split())!=SCOPES:raise SpotifyError('invalid_scope')
        value=credential(dict(client_id=CLIENT_ID,refresh_token=refresh,scope=token['scope'],authorized_at=time.time()))
        value.update(origin='hosted_oauth',seed_fingerprint=hashlib.sha256(secrets.token_bytes(32)).hexdigest())
        atomic_private_json(self.credentials,value,replace=pending.get('replace') is True)
        return dict(authorized=True)


def application(consent,on_success=None):
    from aiohttp import web
    lock=asyncio.Lock()
    headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff',
        'Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'"}

    async def callback(request):
        # Host is preserved by Cloudflare Tunnel and the internal ingress.
        if request.host!=urlsplit(CALLBACK_URI).netloc:
            return web.Response(status=404,text='Adresse inconnue.',headers=headers)
        states=request.query.getall('state',[]);codes=request.query.getall('code',[]);errors=request.query.getall('error',[])
        if len(states)!=1 or len(codes)>1 or len(errors)>1 or (codes and errors):
            return web.Response(status=400,text='Autorisation non reconnue.',headers=headers)
        try:
            async with lock:
                await asyncio.to_thread(consent.complete,states[0],codes[0] if codes else None,bool(errors))
            if on_success:on_success()
            return web.Response(text='Spotify est autorisé pour Hubertnetes. La connexion est enregistrée ; tu peux fermer cet onglet.',headers=headers)
        except SpotifyError as error:
            status=403 if error.code=='invalid_state' else 410 if error.code in {'no_pending_consent','consent_expired'} else 400
            return web.Response(status=status,text='Connexion non terminée. Demande un nouveau lien à l’opérateur. Aucun jeton affiché.',headers=headers)
        except Exception:
            return web.Response(status=503,text='Connexion temporairement indisponible. Demande un nouveau lien à l’opérateur.',headers=headers)

    app=web.Application(client_max_size=4096,handler_args={'max_line_size':12288,'max_field_size':8192})
    app.router.add_get(urlsplit(CALLBACK_URI).path,callback,allow_head=False)
    return app


async def start_server(consent,on_success=None,*,port=PORT):
    from aiohttp import web
    runner=web.AppRunner(application(consent,on_success),access_log=None)
    await runner.setup()
    try:await web.TCPSite(runner,'0.0.0.0',port,shutdown_timeout=5).start()
    except BaseException:
        await runner.cleanup();raise
    return runner


def main():
    import argparse
    parser=argparse.ArgumentParser(description='Create one owner-only Spotify authorization link. Run inside the existing Hermes Pod.')
    parser.add_argument('--replace',action='store_true',help='Explicitly replace an existing Spotify authorization after owner approval')
    args=parser.parse_args()
    try:print(Consent(os.environ.get('HERMES_HOME','/opt/data')).begin(replace=args.replace))
    except SpotifyError as error:
        print('Authorization link unavailable: '+error.code);return 1
    except Exception:
        print('Authorization link unavailable: local_operation_failed');return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
