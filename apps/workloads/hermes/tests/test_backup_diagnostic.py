"""Exercise the complete embedded backup failure path without any network/files."""
import base64
import contextlib
import gzip
import io
import json
import os
import types
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import yaml


class BackupDiagnosticTests(unittest.TestCase):
    def test_locked_repository_emits_only_a_bounded_failure_code_and_stage(self):
        manifest=Path(__file__).resolve().parents[2]/'gaas/production/system/state-backup.yaml'
        job=yaml.safe_load(manifest.read_text())
        source=job['spec']['jobTemplate']['spec']['template']['spec']['containers'][0]['args'][0]
        state=base64.b64encode(gzip.compress(json.dumps(dict(lineage='TEST_ONLY',serial=1)).encode())).decode()
        secret=dict(metadata=dict(name='tfstate-default-edge-gateway',labels={}),data=dict(tfstate=state))
        class MemoryPath:
            def __init__(self,value):self.value=str(value)
            def __truediv__(self,other):return MemoryPath(self.value+'/'+other)
            def __str__(self):return self.value
            def read_text(self):return 'TEST_ONLY_PRIVATE_CREDENTIAL'
            def write_text(self,value):pass
            def mkdir(self,**kwargs):pass
        def response(request,**kwargs):
            value=dict(items=[]) if '/leases' in request.full_url else dict(items=[secret])
            result=Mock();result.__enter__=Mock(return_value=io.BytesIO(json.dumps(value).encode()));result.__exit__=Mock(return_value=None)
            return result
        def run(args,**kwargs):
            if args[:2]==['restic','backup']:
                return types.SimpleNamespace(returncode=11,stdout='',stderr='repository is already locked exclusively; TEST_ONLY_PRIVATE_CREDENTIAL')
            return types.SimpleNamespace(returncode=0,stdout='',stderr='')
        output=io.StringIO()
        with patch('pathlib.Path',MemoryPath),patch('urllib.request.urlopen',side_effect=response),patch('ssl.create_default_context'),patch('subprocess.run',side_effect=run),patch('os.umask'),patch.dict(os.environ,dict(KUBERNETES_SERVICE_HOST='example.invalid')),contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as stopped:exec(compile(source,'state-backup-inline.py','exec'),{})
        lines=output.getvalue().splitlines()
        self.assertEqual(len(lines),1)
        diagnostic=json.loads(lines[0].split('=',1)[1])
        self.assertEqual(diagnostic,dict(stage='backup',code='repository_locked',return_code=11))
        self.assertNotIn('TEST_ONLY_PRIVATE',output.getvalue()+str(stopped.exception))
