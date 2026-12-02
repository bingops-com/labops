"""Run actual pin editing in a disposable checkout with mocked external commands."""
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from test_briefings import HERE,load_script


class ExecutorTests(unittest.TestCase):
    def test_selected_pin_only_is_changed_and_validations_precede_staging(self):
        executor=load_script('test_update_executor',HERE/'update_executor.py')
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);target=root/'apps/gitops/clusters/labprod/cert-manager.yaml';target.parent.mkdir(parents=True)
            original='metadata:\n  name: cert-manager-labprod\nspec:\n  source:\n    repoURL: https://charts.jetstack.io\n    chart: cert-manager\n    targetRevision: v1.20.0\n    helm:\n      valuesObject:\n        crds: {enabled: true}\n'
            target.write_text(original)
            capi=root/'capi/clusters/labprod.yaml';capi.parent.mkdir(parents=True);capi.write_text('kind: TalosControlPlane\nspec: {version: v1.36.1}\n')
            commands=[]
            def run(args,**kwargs):
                commands.append(args)
                if args[:2]==['git','rev-parse']:return 'a'*40+'\n'
                if args[:3]==['git','diff','--name-only']:return 'apps/gitops/clusters/labprod/cert-manager.yaml\n'
                return ''
            response=io.BytesIO(json.dumps(dict(tag_name='v1.21.3',draft=False,prerelease=False)).encode())
            plan=dict(base_sha='a'*40,expires_at=time.time()+1800,items=[dict(component='cert-manager',before='v1.20.0',after='v1.21.3')])
            with patch.object(executor,'ROOT',root),patch.object(executor,'run',side_effect=run),patch('urllib.request.urlopen',return_value=response):
                executor.apply(plan)
            self.assertEqual(target.read_text(),original.replace('v1.20.0','v1.21.3'))
            self.assertTrue(any(x[:2]==['helm','template'] for x in commands))
            self.assertEqual(commands[-1][:3],['git','add','--'])
            self.assertFalse(any(x[:2]==['git','push'] for x in commands))

    def test_stale_base_and_expired_selection_leave_no_file_change(self):
        executor=load_script('test_update_executor_stale',HERE/'update_executor.py')
        plan=dict(base_sha='a'*40,expires_at=time.time()-1,items=[])
        with patch.object(executor,'run') as command:
            with self.assertRaises(ValueError):executor.apply(plan)
            command.assert_not_called()
        plan['expires_at']=time.time()+1800
        with patch.object(executor,'run',return_value='b'*40):
            with self.assertRaises(ValueError):executor.apply(plan)
