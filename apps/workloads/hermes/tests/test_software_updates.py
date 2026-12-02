"""Selected-update scope, daily UI and dispatch failure recovery; no live writes."""
import base64
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from test_briefings import Store
from labops_daily_test.software_updates import Updates,selection_view,deployment_verified
from labops_daily_test.update_catalog import validate_items
from labops_daily_test.discord_ui import view_for


class SoftwareUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'state.db')
        source=self.store.sources('software-updates',[dict(url='https://github.com/cert-manager/cert-manager/releases/tag/v1.21.3')])[0]
        ident=self.store.enqueue('software-updates','Versions',[dict(source_id=source['source_id'],title='cert-manager',summary='Release',why='')])
        self.store.delivered(ident,777,888);self.ident=ident
        self.config=dict(discord=dict(owner_id='owner'),software_updates=dict(enabled=True))
        self.github=Mock()
        content=base64.b64encode(b'metadata:\n  name: cert-manager-labprod\nspec:\n  source:\n    targetRevision: v1.20.0\n').decode()
        self.github.read.side_effect=lambda path:dict(sha='a'*40) if path.startswith('/commits/') else dict(content=content)
        self.updates=Updates(self.config,self.store,self.github)

    def request(self):
        request,excluded=self.updates.create(self.ident,'owner')
        self.assertEqual(excluded,[])
        return self.updates.choose(request['id'],['cert-manager'])

    def test_only_owner_and_current_board_can_form_a_selection(self):
        with self.assertRaises(PermissionError):self.updates.create(self.ident,'someone-else')
        with self.assertRaises(ValueError):self.updates.create(self.ident+100,'owner')
        request=self.request()
        self.assertEqual(request['selected'][0]['after'],'v1.21.3')
        with self.assertRaises(ValueError):self.updates.choose(request['id'],['invented'])
        self.assertEqual(len(selection_view(request).children),2)
        board=view_for(self.store.briefing(self.ident))
        self.assertTrue(any(x.custom_id==f'lsu:choose:{self.ident}' for x in board.children))
        self.assertEqual(sum(getattr(x,'row',None)==1 for x in board.children),5)

    def test_downgrades_majors_prereleases_and_control_plane_are_rejected(self):
        for item in [dict(component='traefik',before='40.2.0',after='43.0.0'),dict(component='traefik',before='40.2.0',after='40.1.0'),dict(component='traefik',before='40.2.0',after='40.3.0-beta.1'),dict(component='Kubernetes',before='1.36.1',after='1.37.3')]:
            with self.assertRaises(ValueError):validate_items([item])
        self.assertEqual(len(validate_items([dict(component='traefik',before='40.2.0',after='40.3.0'),dict(component='monitoring',before='87.19.0',after='87.20.0')])),2)

    def test_dispatch_is_once_even_if_the_network_acknowledgement_is_lost(self):
        request=self.request();self.updates.save(request['id'],state='reviewing')
        self.github.dispatch.side_effect=TimeoutError('TEST_ONLY_PRIVATE_EXCEPTION')
        with patch('labops_daily_test.software_updates.available',return_value=True):
            with self.assertRaises(TimeoutError):self.updates.dispatch(request['id'])
            self.assertEqual(self.updates.get(request['id'])['state'],'dispatching')
            with self.assertRaises(PermissionError):self.updates.dispatch(request['id'])
        self.github.dispatch.assert_called_once()
        payload=self.github.dispatch.call_args.args[1]
        self.assertEqual(payload,dict(base_sha='a'*40,expires_at=request['expires'],items=[dict(component='cert-manager',before='v1.20.0',after='v1.21.3')]))

    def test_missing_credential_or_moving_master_never_dispatches(self):
        request=self.request();self.updates.save(request['id'],state='reviewing')
        with patch('labops_daily_test.software_updates.available',return_value=False):
            with self.assertRaises(PermissionError):self.updates.dispatch(request['id'])
        self.github.read.side_effect=lambda _:dict(sha='b'*40)
        with patch('labops_daily_test.software_updates.available',return_value=True):
            with self.assertRaises(ValueError):self.updates.dispatch(request['id'])
        self.github.dispatch.assert_not_called()

    def test_daily_repeat_creates_a_fresh_edition_even_when_versions_are_identical(self):
        previous=self.store.briefing(self.ident)
        fresh=self.store.enqueue('software-updates',previous['payload']['summary'],previous['payload']['items'],repeat_sources=True)
        again=self.store.enqueue('software-updates',previous['payload']['summary'],previous['payload']['items'],repeat_sources=True)
        self.assertNotEqual(fresh,again)

    def test_credential_helper_maps_only_ids_and_switches_modes_without_values(self):
        import shutil,types,yaml,sys
        from test_briefings import HERE,load_script
        overlay=Path(self.temp.name)/'overlay';overlay.mkdir()
        for name in ['production-secrets.yaml','kustomization.yaml','briefings.yaml','values.yaml']:
            shutil.copy(HERE/'clusters/labprod'/name,overlay/name)
        with patch.object(sys,'path',[str(HERE),*sys.path]):helper=load_script('update_credential_configuration',HERE/'configure_updates.py')
        fake='00000000-0000-4000-8000-000000000001'
        helper.configure(types.SimpleNamespace(token_id=None,private_key_id=fake,app_id='12345',installation_id='67890'),overlay)
        mapping=yaml.safe_load((overlay/'software-updates-secret.yaml').read_text())
        self.assertEqual(mapping['spec']['map'],[dict(bwSecretId=fake,secretKeyName='HERMES_GITHUB_APP_PRIVATE_KEY')])
        self.assertEqual(yaml.safe_load((overlay/'briefings.yaml').read_text())['software_updates']['app_id'],'12345')
        helper.configure(types.SimpleNamespace(token_id=fake),overlay)
        self.assertNotIn('app_id',yaml.safe_load((overlay/'briefings.yaml').read_text())['software_updates'])
        self.assertEqual(yaml.safe_load((overlay/'kustomization.yaml').read_text())['resources'].count('software-updates-secret.yaml'),1)

    def test_old_healthy_status_does_not_prove_selected_version_is_deployed(self):
        item=dict(after='v1.21.3')
        app=dict(spec=dict(source=dict(targetRevision='v1.21.3')),status=dict(sync=dict(status='Synced',revision='v1.20.0',comparedTo=dict(source=dict(targetRevision='v1.20.0'))),health=dict(status='Healthy')))
        self.assertFalse(deployment_verified(app,item))
        app['status']['sync'].update(revision='v1.21.3')
        self.assertFalse(deployment_verified(app,item))
        app['status']['sync']['comparedTo']['source']['targetRevision']='v1.21.3'
        self.assertTrue(deployment_verified(app,item))
        app['status']['health']['status']='Progressing'
        self.assertFalse(deployment_verified(app,item))
