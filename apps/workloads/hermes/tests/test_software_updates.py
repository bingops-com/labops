"""Selected-update scope, daily UI and dispatch failure recovery; no live writes."""
import base64
import copy
import json
import tempfile
import urllib.error
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from test_briefings import Store
from labops_daily_test.software_updates import Updates,selection_view,deployment_verified
from labops_daily_test.update_catalog import validate_items,eligibility,CATALOG
from labops_daily_test.discord_ui import view_for
from labops_daily_test import collectors
from labops_daily_test.collectors import compatible_release


class SoftwareUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'state.db')
        source=self.store.sources('software-updates',[dict(url='https://github.com/cert-manager/cert-manager/releases/tag/v1.21.3')])[0]
        ident=self.store.enqueue('software-updates','Versions',[dict(source_id=source['source_id'],title='cert-manager',summary='Release',why='')])
        self.store.delivered(ident,777,888);self.ident=ident
        self.config=dict(discord=dict(owner_id='owner'),software_updates=dict(enabled=True))
        catalogue=patch('labops_daily_test.software_updates.CATALOG',{'cert-manager':CATALOG['cert-manager']})
        catalogue.start();self.addCleanup(catalogue.stop)
        compatible=patch('labops_daily_test.software_updates.collectors.compatible_release',return_value=dict(tag_name='v1.21.3',html_url='https://github.com/cert-manager/cert-manager/releases/tag/v1.21.3'))
        self.compatible=compatible.start();self.addCleanup(compatible.stop)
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

    def test_major_is_not_mislabeled_as_applied_and_catalogue_is_not_limited_to_briefing(self):
        from labops_daily_test import software_updates
        software_updates.CATALOG['monitoring']=CATALOG['monitoring']
        old_read=self.github.read.side_effect
        def read(path):
            if '/monitoring.yaml' in path:
                return dict(content=base64.b64encode(b'metadata:\n  name: monitoring-labprod\nspec:\n  source:\n    targetRevision: 87.19.0\n').decode())
            return old_read(path)
        self.github.read.side_effect=read
        self.compatible.side_effect=lambda repo,prefix,before:dict(tag_name='kube-prometheus-stack-87.21.0',html_url='https://github.com/prometheus-community/helm-charts/releases/tag/kube-prometheus-stack-87.21.0') if repo.startswith('prometheus-') else dict(tag_name='v1.21.3',html_url='https://github.com/cert-manager/cert-manager/releases/tag/v1.21.3')
        row=self.store.sources('software-updates',[dict(url='https://github.com/prometheus-community/helm-charts/releases/tag/kube-prometheus-stack-94.4.1')])[0]
        edition=self.store.enqueue('software-updates','Only the major appeared in the briefing',[dict(source_id=row['source_id'],title='kube-prometheus-stack',summary='Release',why='')])
        self.store.delivered(edition,777,888)
        request,excluded=self.updates.create(edition,'owner')
        self.assertEqual({i['component'] for i in request['candidates']},{'cert-manager','monitoring'})
        self.assertEqual(next(i['after'] for i in request['candidates'] if i['component']=='monitoring'),'87.21.0')
        self.assertIn('migration majeure',excluded[0])
        self.assertNotIn('déjà',excluded[0])
        self.assertIn('87.19.0',excluded[0]);self.assertIn('94.4.1',excluded[0])

    def test_source_failure_is_unknown_and_selection_never_accepts_an_unverified_version(self):
        self.compatible.side_effect=TimeoutError('PRIVATE_TEST_DETAIL')
        request,excluded=self.updates.create(self.ident,'owner')
        self.assertEqual(request['candidates'],[])
        self.assertIn('indisponible',excluded[0]);self.assertNotIn('PRIVATE_TEST_DETAIL',excluded[0])
        with self.assertRaises(ValueError):self.updates.choose(request['id'],['cert-manager'])

    def test_version_reasons_are_distinct(self):
        for before,after,status in [('87.19.0','94.4.1','major_review'),('87.19.0','v87.19.0','already_declared'),
                                    ('87.19.0','87.18.0','outdated_proposal'),('87.19.0','87.21.0','eligible'),
                                    ('87.19.0','87.22.0-rc.1','unsupported_version')]:
            self.assertEqual(eligibility(before,after),status)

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


class CompatibleReleaseTests(unittest.TestCase):
    def test_numeric_same_major_lookup_ignores_unrelated_and_prerelease_tags(self):
        refs=[dict(ref='refs/tags/'+t) for t in ['kube-prometheus-stack-87.9.0','kube-prometheus-stack-87.19.2','kube-prometheus-stack-87.21.0','kube-prometheus-stack-87.22.0-rc.1','kube-prometheus-stack-94.4.1','prometheus-87.99.0']]
        calls=[]
        def fetch(url,**kwargs):
            calls.append(url)
            if '/git/matching-refs/' in url:return refs
            return dict(tag_name='kube-prometheus-stack-87.21.0',draft=False,prerelease=False)
        with patch.object(collectors,'fetch',side_effect=fetch):
            release=compatible_release('prometheus-community/helm-charts','kube-prometheus-stack-','87.19.0')
        self.assertEqual(release['tag_name'],'kube-prometheus-stack-87.21.0')
        self.assertTrue(calls[0].endswith('tags/kube-prometheus-stack-87.'))
        self.assertEqual(len(calls),2)

    def test_draft_and_unpublished_tags_cannot_be_selected(self):
        refs=[dict(ref='refs/tags/v1.'+v) for v in ['21.3','21.2','20.5']]
        def fetch(url,**kwargs):
            if '/git/matching-refs/' in url:
                self.assertTrue(url.endswith('tags/v1.'));return refs
            if url.endswith('v1.21.3'):return dict(tag_name='v1.21.3',draft=True)
            if url.endswith('v1.21.2'):raise urllib.error.HTTPError(url,404,'missing',{},None)
            return dict(tag_name='v1.20.5',draft=False,prerelease=False)
        with patch.object(collectors,'fetch',side_effect=fetch):
            release=compatible_release('cert-manager/cert-manager','','v1.20.0')
        self.assertEqual(release['tag_name'],'v1.20.5')
        with patch.object(collectors,'fetch',return_value=[]):
            self.assertIsNone(compatible_release('cert-manager/cert-manager','','v1.20.5'))

    def test_daily_sources_include_the_eligible_branch_beside_the_latest_major(self):
        def fetch(url,**kwargs):
            if '/releases?' in url:return [dict(tag_name='kube-prometheus-stack-94.4.1',html_url='https://github.com/prometheus-community/helm-charts/releases/tag/kube-prometheus-stack-94.4.1')]
            if '/git/matching-refs/' in url:return [dict(ref='refs/tags/kube-prometheus-stack-87.21.0')]
            return dict(tag_name='kube-prometheus-stack-87.21.0',draft=False,prerelease=False)
        with patch.object(collectors,'fetch',side_effect=fetch):
            rows=collectors.releases([dict(repo='prometheus-community/helm-charts',tag_prefix='kube-prometheus-stack-',installed='kube-prometheus-stack-87.19.0')])
        self.assertEqual([json.loads(r['excerpt'])['eligibility'] for r in rows],['eligible','major_review'])

    def test_existing_major_briefing_gets_an_accurate_badge_without_model_regeneration(self):
        from labops_daily_test.discord_ui import embed_for
        with tempfile.TemporaryDirectory() as temp:
            store=Store(Path(temp)/'state.db')
            row=store.sources('software-updates',[dict(url='https://github.com/prometheus-community/helm-charts/releases/tag/kube-prometheus-stack-94.4.1',excerpt='Version déclarée dans LabOps: kube-prometheus-stack-87.19.0. Original release notes.')])[0]
            ident=store.enqueue('software-updates','Versions',[dict(source_id=row['source_id'],title='87.19.0 → 94.4.1',summary='Release',why='')])
            card=embed_for(store.briefing(ident),dict(title='Versions',layout='updates'),store=store)
            self.assertIn('Revue majeure requise',card.fields[0].value)
            self.assertNotIn('déjà appliquée',card.fields[0].value)
