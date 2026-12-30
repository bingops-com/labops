"""Hosted consent uses fake grants only, including real local HTTP and restart renewal."""
import asyncio
import json
import os
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from unittest.mock import Mock,patch
import yaml
from aiohttp.test_utils import TestClient,TestServer
from test_briefings import HERE
from test_spotify import response
from labops_daily_test import spotify_client as client,spotify_oauth as oauth


class HostedConsentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.env=patch.dict(os.environ,{'HERMES_SPOTIFY_CREDENTIALS':''});self.env.start();self.addCleanup(self.env.stop)
        self.exchange=Mock(return_value=response('TEST_ONLY_HOSTED_REFRESH'))
        self.consent=oauth.Consent(Path(self.temp.name),transport=self.exchange)

    async def http(self):
        self.success=Mock()
        http=TestClient(TestServer(oauth.application(self.consent,self.success)))
        await http.start_server();self.addAsyncCleanup(http.close)
        return http

    def start(self):
        link=self.consent.begin()
        parsed=parse_qs(urlsplit(link).query)
        self.assertEqual(parsed['redirect_uri'],[oauth.CALLBACK_URI])
        self.assertEqual(parsed['code_challenge_method'],['S256'])
        self.assertEqual(parsed['scope'],['playlist-read-private'])
        self.assertEqual(self.consent.pending.stat().st_mode&0o777,0o600)
        return parsed['state'][0]

    async def test_hosted_callback_rejects_bad_host_state_duplicate_and_replay_then_refreshes_after_restart(self):
        state=self.start();http=await self.http();path=urlsplit(oauth.CALLBACK_URI).path
        async def call(params,host='lab.bingo'):
            return await http.get(path,params=params,headers={'Host':host})
        self.assertEqual((await call(dict(state=state,code='TEST_ONLY_CODE'),host='example.invalid')).status,404)
        self.assertEqual((await call(dict(state='bad',code='TEST_ONLY_CODE'))).status,403)
        self.assertEqual((await call([('state',state),('state',state),('code','TEST_ONLY_CODE')])).status,400)
        self.exchange.assert_not_called();self.assertTrue(self.consent.pending.exists())
        accepted=await call(dict(state=state,code='TEST_ONLY_CODE'))
        self.assertEqual(accepted.status,200);self.assertEqual(accepted.headers['Cache-Control'],'no-store')
        self.assertNotIn('TEST_ONLY',await accepted.text());self.success.assert_called_once()
        self.assertFalse(self.consent.pending.exists())
        self.assertEqual((await call(dict(state=state,code='TEST_ONLY_CODE'))).status,410)
        self.exchange.assert_called_once()
        form=self.exchange.call_args.kwargs['form']
        self.assertEqual(form['redirect_uri'],oauth.CALLBACK_URI);self.assertNotIn('client_secret',form)
        saved=json.loads(self.consent.credentials.read_text());self.assertNotIn('access_token',saved)
        refresh=Mock(return_value=response('TEST_ONLY_HOSTED_ROTATION'))
        restarted=client.Client(self.consent.credentials,seed='',transport=refresh)
        self.assertTrue(restarted.configured());restarted.token()
        self.assertEqual(refresh.call_args.kwargs['form']['refresh_token'],'TEST_ONLY_HOSTED_REFRESH')
        another=Mock(return_value=response())
        client.Client(self.consent.credentials,seed='',transport=another).token()
        self.assertEqual(another.call_args.kwargs['form']['refresh_token'],'TEST_ONLY_HOSTED_ROTATION')
        invalid=Mock(side_effect=client.SpotifyError('invalid_grant'))
        revoked=client.Client(self.consent.credentials,seed='',transport=invalid)
        with self.assertRaises(client.SpotifyError):revoked.token()
        with self.assertRaises(client.SpotifyError) as error:revoked.token()
        self.assertEqual(error.exception.code,'reauthorization_required');invalid.assert_called_once()

    async def test_expired_or_denied_consent_does_not_save_credentials(self):
        state=self.start()
        pending=json.loads(self.consent.pending.read_text());pending['expires']=time.time()-1
        client.atomic_private_json(self.consent.pending,pending)
        with self.assertRaises(client.SpotifyError) as expired:self.consent.complete(state,'TEST_ONLY_CODE')
        self.assertEqual(expired.exception.code,'consent_expired');self.exchange.assert_not_called()
        state=self.start()
        with self.assertRaises(client.SpotifyError) as denied:self.consent.complete(state,denied=True)
        self.assertEqual(denied.exception.code,'authorization_denied')
        self.assertFalse(self.consent.credentials.exists());self.exchange.assert_not_called()

    async def test_existing_link_or_grant_requires_explicit_lifecycle_choice(self):
        state=self.start()
        with self.assertRaises(client.SpotifyError) as pending:self.consent.begin()
        self.assertEqual(pending.exception.code,'consent_already_pending')
        self.consent.complete(state,'TEST_ONLY_CODE')
        with self.assertRaises(client.SpotifyError):self.consent.begin()
        link=self.consent.begin(replace=True)
        state=parse_qs(urlsplit(link).query)['state'][0]
        self.consent.complete(state,'TEST_ONLY_NEW_CODE')
        with patch.dict(os.environ,{'HERMES_SPOTIFY_CREDENTIALS':'TEST_ONLY_EXISTING_SEED'}):
            with self.assertRaises(client.SpotifyError) as seeded:self.consent.begin(replace=True)
            self.assertEqual(seeded.exception.code,'bitwarden_seed_present')

    async def test_retired_music_has_no_public_callback_or_secret_consumer(self):
        root=HERE.parents[1]
        routes=yaml.safe_load((root/'cloudflare/bingops/values.yaml').read_text())['cloudflare']['ingress']
        rules=[r for r in routes if r.get('hostname')=='lab.bingo']
        self.assertEqual(len(rules),1)
        self.assertNotIn('path',rules[0]);self.assertEqual(rules[0]['service'],'http://hub.hub.svc.cluster.local:80')
        resources=yaml.safe_load((HERE/'clusters/labprod/kustomization.yaml').read_text())['resources']
        self.assertNotIn('spotify-oauth.yaml',resources)
        refs=yaml.safe_load((HERE/'clusters/labprod/values.yaml').read_text())['extraEnvFrom']
        self.assertNotIn('hermes-spotify',[r['secretRef']['name'] for r in refs])

    async def test_new_consent_survives_an_in_flight_rotation_of_the_previous_grant(self):
        self.consent.complete(self.start(),'TEST_ONLY_INITIAL_CODE')
        entered=threading.Event();release=threading.Event()
        def refreshing(*args,**kwargs):
            entered.set()
            if not release.wait(5):raise RuntimeError('Test release deadline')
            return response('TEST_ONLY_OLD_ROTATION')
        connection=client.Client(self.consent.credentials,seed='',transport=refreshing)
        replacement=oauth.Consent(Path(self.temp.name),transport=Mock(return_value=response('TEST_ONLY_NEW_CONSENT')),lock=connection.lock)
        state=parse_qs(urlsplit(replacement.begin(replace=True)).query)['state'][0]
        rotating=asyncio.create_task(asyncio.to_thread(connection.token))
        await asyncio.to_thread(entered.wait,3)
        self.assertTrue(entered.is_set())
        consenting=asyncio.create_task(asyncio.to_thread(replacement.complete,state,'TEST_ONLY_REPLACEMENT_CODE'))
        await asyncio.sleep(.02);release.set()
        await asyncio.gather(rotating,consenting)
        saved=json.loads(self.consent.credentials.read_text())
        self.assertEqual(saved['refresh_token'],'TEST_ONLY_NEW_CONSENT')
        another=Mock(return_value=response())
        client.Client(self.consent.credentials,seed='',transport=another).token()
        self.assertEqual(another.call_args.kwargs['form']['refresh_token'],'TEST_ONLY_NEW_CONSENT')
