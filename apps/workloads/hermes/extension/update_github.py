"""Dedicated Actions dispatch credential. No repository write capability in Hermes."""
import base64
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime

REPO='bingops-com/labops'
WORKFLOW='software-update-agent.yml'


def available(config):
    return bool(os.environ.get('HERMES_GITHUB_ACTIONS_TOKEN') or
                (os.environ.get('HERMES_GITHUB_APP_PRIVATE_KEY') and config.get('app_id') and config.get('installation_id')))


class GitHub:
    def __init__(self,config):self.config=config;self.token=None;self.expires=0

    def _request(self,method,path,body=None,token=None):
        headers={'Content-Type':'application/json','User-Agent':'Hubertnetes-LabOps/1.0','Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'}
        if token:headers['Authorization']='Bearer '+token
        request=urllib.request.Request('https://api.github.com'+path,headers=headers,
                                       data=json.dumps(body).encode() if body is not None else None,method=method)
        try:
            with urllib.request.urlopen(request,timeout=20) as response:raw=response.read(2*1024*1024+1)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f'GitHub operation rejected ({error.code}); response suppressed') from None
        if len(raw)>2*1024*1024:raise ValueError('GitHub response exceeds limit')
        return json.loads(raw) if raw else {}

    def credential(self):
        personal=os.environ.get('HERMES_GITHUB_ACTIONS_TOKEN')
        if personal:return personal
        if not available(self.config):raise PermissionError('Dedicated GitHub Actions credential not configured')
        if self.token and time.time()<self.expires-120:return self.token
        from cryptography.hazmat.primitives import hashes,serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        def encode(value):return base64.urlsafe_b64encode(value).rstrip(b'=')
        now=int(time.time())
        unsigned=encode(b'{"alg":"RS256","typ":"JWT"}')+b'.'+encode(json.dumps(dict(iat=now-60,exp=now+540,iss=str(self.config['app_id']))).encode())
        key=serialization.load_pem_private_key(os.environ['HERMES_GITHUB_APP_PRIVATE_KEY'].encode(),password=None)
        jwt=(unsigned+b'.'+encode(key.sign(unsigned,padding.PKCS1v15(),hashes.SHA256()))).decode()
        installation=str(self.config['installation_id'])
        if not installation.isdecimal():raise ValueError('Invalid installation id')
        result=self._request('POST','/app/installations/'+installation+'/access_tokens',
                             dict(repositories=['labops'],permissions=dict(actions='write',contents='read')),jwt)
        self.token=result['token'];self.expires=datetime.fromisoformat(result['expires_at'].replace('Z','+00:00')).timestamp()
        return self.token

    def read(self,suffix):
        if not suffix.startswith(('/commits/','/contents/','/actions/')):raise PermissionError('Unsupported GitHub read')
        return self._request('GET','/repos/'+REPO+suffix,token=self.credential() if available(self.config) else None)

    def dispatch(self,ident,plan):
        if not isinstance(ident,str) or len(ident)!=16 or any(c not in 'abcdef0123456789' for c in ident):raise ValueError('Invalid update request')
        return self._request('POST','/repos/'+REPO+'/actions/workflows/'+WORKFLOW+'/dispatches',
                             dict(ref='master',inputs=dict(request_id=ident,plan=json.dumps(plan),dry_run='false')),self.credential())
