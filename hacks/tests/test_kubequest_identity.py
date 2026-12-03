"""Offline identity migration checks: preserve immutable source/state ownership."""
import hashlib,json,subprocess,unittest
from pathlib import Path
import yaml
ROOT=Path(__file__).resolve().parents[2]
class IdentityMigration(unittest.TestCase):
 def test_release_snapshot_is_immutable_and_render_keeps_existing_state_owners(self):
  base=ROOT/'apps/workloads/kubequest/labprod'
  record=json.loads((base/'upstream/release.json').read_text())
  self.assertEqual(record['repository'],'https://github.com/bingops-com/kubequest')
  for name,digest in record['sha256'].items():self.assertEqual(hashlib.sha256((base/'upstream'/name).read_bytes()).hexdigest(),digest,name)
  values=list(yaml.safe_load_all(subprocess.check_output(['kubectl','kustomize',str(base)])))
  resources={(v['kind'],v['metadata']['name']):v for v in values}
  for key in [('Namespace','cka'),('Deployment','cka'),('Deployment','cka-controller'),('PersistentVolumeClaim','cka-controller')]:self.assertIn(key,resources)
  web=resources['Deployment','cka'];env={e['name']:e.get('value') for e in web['spec']['template']['spec']['containers'][0]['env']}
  self.assertEqual(env['CKA_PUBLIC_ORIGIN'],env['KUBEQUEST_PUBLIC_ORIGIN']);self.assertEqual(env['KUBEQUEST_PUBLIC_ORIGIN'],'https://kubequest.lab.bingo')
  redirect=resources['Deployment','kubequest-redirect']['spec']['template']['spec'];self.assertFalse(redirect['automountServiceAccountToken']);self.assertNotIn('secret',json.dumps(redirect).lower())
  self.assertEqual(resources['PersistentVolumeClaim','cka-controller']['metadata']['annotations']['argocd.argoproj.io/sync-options'],'Prune=false')
 def test_argo_keeps_the_existing_application_identity_and_dns_keeps_old_links(self):
  app=yaml.safe_load((ROOT/'apps/gitops/clusters/labprod/kubequest.yaml').read_text());self.assertEqual(app['metadata']['name'],'cka-labprod');self.assertEqual(app['spec']['destination']['namespace'],'cka');self.assertEqual(app['spec']['source']['path'],'apps/workloads/kubequest/labprod')
  routes=yaml.safe_load((ROOT/'apps/cloudflare/bingops/values.yaml').read_text())['cloudflare']['ingress'];routes={r['hostname']:r['service'] for r in routes}
  self.assertEqual(routes['kubequest.lab.bingo'],'http://cka.cka.svc.cluster.local:80');self.assertEqual(routes['cka.lab.bingo'],'http://kubequest-redirect.cka.svc.cluster.local:80')
  source=(ROOT/'terraform/cloudflare/locals.tf').read_text();self.assertIn('"kubequest.lab.bingo"',source);self.assertIn('"cka.lab.bingo"',source)
 def test_oidc_has_exact_new_callback_and_equivalent_legacy_release_claim(self):
  data=yaml.safe_load((ROOT/'apps/platform/authentik/blueprint.yaml').read_text())['data'];blueprint=data['kubequest.yaml'];yaml.compose(blueprint)
  for text in ['client_id: kubequest','slug: kubequest','https://kubequest.lab.bingo/api/auth/callback','name: kubequest-lab-users','"kubequest_labs":','"cka_labs":','[username, bingops]']:self.assertIn(text,blueprint)
  self.assertIn('cka.yaml',data)
  base=ROOT/'apps/workloads/kubequest/labprod'
  self.assertIn('canonical-sso.patch.yaml',(base/'kustomization.yaml').read_text())
  app=yaml.safe_load((ROOT/'apps/gitops/clusters/labprod/kubequest.yaml').read_text());release=json.loads((base/'upstream/release.json').read_text());self.assertTrue(all(image.endswith(':'+release['revision']) for image in app['spec']['source']['kustomize']['images']))
  self.assertIn('KUBEQUEST_SSO_IDENTITY_ISSUER',(base/'canonical-sso.patch.yaml').read_text())
  self.assertIn('sub_mode: hashed_user_id',blueprint)
if __name__=='__main__':unittest.main()
