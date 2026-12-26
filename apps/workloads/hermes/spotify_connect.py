#!/usr/bin/env python3
"""One-time local Spotify PKCE consent. No Client Secret, token logs or playlist export."""
import argparse
import base64
import hashlib
import hmac
import importlib.util
import json
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlencode,urlsplit

# Keep the download self-contained: the client module can be embedded by --bundle.
ROOT=Path(__file__).resolve().parent


def load_client():
    source=ROOT/'extension/spotify_client.py'
    spec=importlib.util.spec_from_file_location('hubertnetes_spotify_client',source)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def authorization(client):
    verifier=secrets.token_urlsafe(64);state=secrets.token_urlsafe(32)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    url='https://accounts.spotify.com/authorize?'+urlencode(dict(client_id=client.CLIENT_ID,response_type='code',redirect_uri=client.REDIRECT_URI,scope=' '.join(sorted(client.SCOPES)),code_challenge_method='S256',code_challenge=challenge,state=state))
    return verifier,state,url


def callback_handler(client,state,verifier,output,result,replace):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def setup(self):super().setup();self.connection.settimeout(5)
        def reply(self,status,message):
            body=message.encode('utf-8');self.send_response(status)
            for k,v in [('Content-Type','text/plain; charset=utf-8'),('Cache-Control','no-store'),('Referrer-Policy','no-referrer'),('Content-Length',str(len(body)))]:self.send_header(k,v)
            self.end_headers();self.wfile.write(body)
        def do_GET(self):
            try:
                parsed=urlsplit(self.path);query=parse_qs(parsed.query,keep_blank_values=True)
                if parsed.path!='/callback' or self.headers.get('Host')!='127.0.0.1:8765':self.reply(404,'Adresse inconnue.');return
                states=query.get('state',[])
                if len(states)!=1 or not hmac.compare_digest(states[0],state):self.reply(400,'Autorisation non reconnue. Reviens à la fenêtre Spotify initiale.');return
                if result.get('done'):self.reply(409,'Cette autorisation a déjà été traitée.');return
                result['done']=True
                if query.get('error'):
                    result['error']='authorization_denied';self.reply(200,'Autorisation refusée. Aucun accès enregistré.');return
                codes=query.get('code',[])
                if len(codes)!=1 or not codes[0]:raise client.SpotifyError('missing_authorization_code')
                token=client.request_json('https://accounts.spotify.com/api/token',form=dict(grant_type='authorization_code',code=codes[0],redirect_uri=client.REDIRECT_URI,client_id=client.CLIENT_ID,code_verifier=verifier))
                _,_,refresh=client.access_response(token)
                if set(token.get('scope','').split())!=client.SCOPES:raise client.SpotifyError('invalid_scope')
                value=client.credential(dict(client_id=client.CLIENT_ID,refresh_token=refresh,scope=token['scope'],authorized_at=time.time()))
                client.atomic_private_json(output,value,replace=replace)
                result['connected']=True
                self.reply(200,'Spotify autorisé. Le fichier privé a été enregistré sur ton ordinateur. Tu peux fermer cet onglet.')
            except Exception as error:
                result.update(done=True,error=error.code if isinstance(error,client.SpotifyError) else 'local_connection_failed')
                self.reply(500,'Connexion non terminée. Consulte le statut du programme ; aucun diagnostic privé n’est affiché ici.')
    return Handler


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path.home()/'.config/hubertnetes/spotify-credentials.json')
    parser.add_argument('--replace',action='store_true',help='Explicitly replace the credential file selected by --output')
    parser.add_argument('--no-browser',action='store_true');parser.add_argument('--timeout',type=int,default=600)
    parser.add_argument('--bundle',type=Path,help='Build a standalone copy to download, without opening OAuth or reading credentials')
    args=parser.parse_args()
    if args.bundle:
        source=(ROOT/'extension/spotify_client.py').read_text()
        own=Path(__file__).read_text()
        start=own.index('def load_client():');end=own.index('\n\ndef authorization',start)
        replacement='def load_client():\n    import types\n    module=types.ModuleType("hubertnetes_spotify_client")\n    exec('+repr(source)+',module.__dict__)\n    return module'
        args.bundle.write_text(own[:start]+replacement+own[end:]);print('Outil autonome généré ; aucun accès Spotify demandé.');return
    client=load_client();output=args.output.expanduser()
    if output.exists() and not args.replace:raise client.SpotifyError('credential_file_already_exists')
    if not 30<=args.timeout<=900:raise client.SpotifyError('invalid_timeout')
    verifier,state,url=authorization(client);result={}
    # Bind before opening the browser; this must run on the browser's own computer.
    server=HTTPServer(('127.0.0.1',8765),callback_handler(client,state,verifier,output,result,args.replace))
    server.timeout=1
    try:
        print('Autorisation Spotify en lecture seule. Les playlists restent privées.')
        print('Si le navigateur ne s’ouvre pas, ouvre ce lien sur CET ordinateur :\n'+url)
        if not args.no_browser:webbrowser.open(url)
        deadline=time.monotonic()+args.timeout
        while not result.get('done') and time.monotonic()<deadline:server.handle_request()
    finally:server.server_close()
    if not result.get('connected'):
        print(json.dumps(dict(connected=False,error=result.get('error','authorization_timeout'))));return 1
    print(json.dumps(dict(connected=True,credential_file=str(output),next_step='Enregistrer le contenu de ce fichier dans un secret Bitwarden. Ne pas le coller dans le chat.')))
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except KeyboardInterrupt:print('Connexion annulée.');raise SystemExit(1)
    except Exception:
        print('Connexion interrompue ; vérifier le port local, le fichier de sortie et les paramètres Spotify. Aucune valeur privée affichée.')
        raise SystemExit(1)
