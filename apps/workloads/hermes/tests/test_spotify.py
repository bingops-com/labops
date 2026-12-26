"""Offline PKCE callback and persistent renewal, with fake credentials only."""
import base64
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import Mock,patch
from test_briefings import HERE,load_script
from labops_daily_test import spotify_client as client


def seed(refresh='TEST_ONLY_REFRESH_SEED'):
    return dict(client_id=client.CLIENT_ID,refresh_token=refresh,scope='playlist-read-private',authorized_at=1)


def response(refresh=None):
    value=dict(access_token='TEST_ONLY_ACCESS_VALUE',expires_in=3600,token_type='Bearer',scope='playlist-read-private')
    if refresh:value['refresh_token']=refresh
    return value


class SpotifyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'private/credentials.json'

    def test_refresh_rotation_survives_restart_and_seed_change_replaces_the_grant(self):
        transport=Mock(return_value=response('TEST_ONLY_ROTATED_REFRESH'))
        connection=client.Client(self.path,json.dumps(seed()),transport)
        self.assertEqual(connection.token(),'TEST_ONLY_ACCESS_VALUE')
        connection.token();transport.assert_called_once()
        saved=json.loads(self.path.read_text())
        self.assertNotIn('access_token',saved)
        self.assertEqual(self.path.stat().st_mode&0o777,0o600)
        transport=Mock(return_value=response())
        restarted=client.Client(self.path,json.dumps(seed()),transport);restarted.token()
        self.assertEqual(transport.call_args.kwargs['form']['refresh_token'],'TEST_ONLY_ROTATED_REFRESH')
        transport=Mock(return_value=response())
        rotated=client.Client(self.path,json.dumps(seed('TEST_ONLY_NEW_CONSENT')),transport);rotated.token()
        self.assertEqual(transport.call_args.kwargs['form']['refresh_token'],'TEST_ONLY_NEW_CONSENT')

    def test_invalid_grant_requires_new_consent_without_retrying_the_old_seed(self):
        transport=Mock(side_effect=client.SpotifyError('invalid_grant',400))
        connection=client.Client(self.path,json.dumps(seed()),transport)
        with self.assertRaises(client.SpotifyError):connection.token()
        with self.assertRaises(client.SpotifyError) as stopped:connection.token()
        self.assertEqual(stopped.exception.code,'reauthorization_required');transport.assert_called_once()
        self.assertNotIn('TEST_ONLY',str(stopped.exception))
        self.assertNotIn('refresh_token',json.loads(self.path.read_text()))

    def test_no_client_secret_or_write_scope_and_no_raw_metadata_from_verification(self):
        transport=Mock(side_effect=[response(),dict(items=[dict(name='TEST_ONLY_PRIVATE_PLAYLIST')])])
        connection=client.Client(self.path,json.dumps(seed()),transport)
        result=connection.verify_read_access()
        self.assertTrue(result['private_playlist_read_verified'])
        self.assertNotIn('TEST_ONLY',json.dumps(result))
        self.assertNotIn('client_secret',transport.call_args_list[0].kwargs['form'])
        bad=seed();bad['scope']+=' playlist-modify-private'
        with self.assertRaises(client.SpotifyError):client.credential(bad)

    def test_pkce_matches_challenge_and_callback_rejects_bad_state_without_exchanging(self):
        helper=load_script('spotify_connect_test',HERE/'spotify_connect.py')
        verifier,state,url=helper.authorization(client)
        from urllib.parse import parse_qs,urlsplit,urlencode
        query=parse_qs(urlsplit(url).query)
        expected=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        self.assertEqual(query['code_challenge'],[expected]);self.assertEqual(query['scope'],['playlist-read-private'])
        result={};handler=helper.callback_handler(client,state,verifier,self.path,result,False)
        server=HTTPServer(('127.0.0.1',0),handler)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base='http://127.0.0.1:'+str(server.server_port)+'/callback?'
        def request(nonce):return urllib.request.Request(base+urlencode(dict(state=nonce,code='TEST_ONLY_CODE')),headers={'Host':'127.0.0.1:8765'})
        with patch.object(client,'request_json',return_value=response('TEST_ONLY_REFRESH')) as exchange:
            with self.assertRaises(urllib.error.HTTPError) as rejected:urllib.request.urlopen(request('bad-state'))
            self.assertEqual(rejected.exception.code,400);exchange.assert_not_called();self.assertFalse(self.path.exists())
            with urllib.request.urlopen(request(state)) as accepted:self.assertEqual(accepted.status,200)
        self.assertTrue(result['connected'])
        self.assertEqual(json.loads(self.path.read_text())['refresh_token'],'TEST_ONLY_REFRESH')

    def test_private_grant_is_not_replaced_without_explicit_intent(self):
        client.atomic_private_json(self.path,seed(),replace=False)
        with self.assertRaises(FileExistsError):client.atomic_private_json(self.path,seed('TEST_ONLY_OTHER'),replace=False)
        self.assertEqual(json.loads(self.path.read_text())['refresh_token'],seed()['refresh_token'])

    def test_refresh_endpoint_does_not_follow_redirects(self):
        with self.assertRaises(client.SpotifyError):client.NoRedirect().redirect_request(None,None,302,'redirect',{},'https://example.invalid')

    def test_uuid_mapping_is_idempotent_and_keeps_credentials_out_of_git(self):
        helper=load_script('configure_spotify_test',HERE/'configure_spotify.py')
        overlay=Path(self.temp.name)/'overlay'
        shutil.copytree(HERE/'clusters/labprod',overlay,ignore=shutil.ignore_patterns('charts'))
        ident='00000000-0000-4000-8000-000000000001'
        helper.configure(ident,overlay)
        first={p.name:p.read_text() for p in overlay.glob('*.yaml')}
        helper.configure(ident,overlay)
        self.assertEqual(first,{p.name:p.read_text() for p in overlay.glob('*.yaml')})
        import yaml
        mapping=yaml.safe_load((overlay/'spotify-secret.yaml').read_text())
        self.assertEqual(mapping['spec']['map'],[dict(bwSecretId=ident,secretKeyName='HERMES_SPOTIFY_CREDENTIALS')])
        self.assertEqual(yaml.safe_load((overlay/'kustomization.yaml').read_text())['resources'].count('spotify-secret.yaml'),1)
        config=yaml.safe_load((overlay/'briefings.yaml').read_text())['spotify']
        self.assertEqual((config['client_id'],config['redirect_uri']),(client.CLIENT_ID,client.REDIRECT_URI))

    def test_download_bundle_runs_without_the_repository_or_credentials(self):
        bundle=Path(self.temp.name)/'connect.py'
        subprocess.run([sys.executable,str(HERE/'spotify_connect.py'),'--bundle',str(bundle)],check=True,capture_output=True)
        outcome=subprocess.run([sys.executable,str(bundle),'--help'],cwd=self.temp.name,check=True,capture_output=True,text=True)
        self.assertIn('--output',outcome.stdout)
        self.assertNotIn('TEST_ONLY_REFRESH',bundle.read_text())

    def test_pvc_lock_serializes_native_script_and_gateway_processes(self):
        import time
        ready=Path(self.temp.name)/'ready';acquired=Path(self.temp.name)/'acquired'
        script='''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from spotify_client import credential_lock
Path(sys.argv[3]).write_text('ready')
with credential_lock(Path(sys.argv[2])):Path(sys.argv[4]).write_text('acquired')
'''
        with client.credential_lock(self.path):
            process=subprocess.Popen([sys.executable,'-c',script,str(HERE/'extension'),str(self.path),str(ready),str(acquired)])
            self.addCleanup(lambda:process.kill() if process.poll() is None else None)
            deadline=time.monotonic()+3
            while not ready.exists() and time.monotonic()<deadline:time.sleep(.01)
            self.assertTrue(ready.exists());self.assertFalse(acquired.exists())
        self.assertEqual(process.wait(timeout=3),0);self.assertTrue(acquired.exists())
