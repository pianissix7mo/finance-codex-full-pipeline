"""Nonsecret profile registry + fail-closed Windows Credential Manager secrets."""
import json
import os
from pathlib import Path
import uuid

SERVICE = 'FinanceVideoStudio.v1'

class Vault:
    def __init__(self):
        if os.name != 'nt':
            raise RuntimeError('凭据安全存储需要 Windows。')
        from keyring.backends.Windows import WinVaultKeyring
        self.backend = WinVaultKeyring()
    def put(self, name, value):
        self.backend.set_password(SERVICE, name, value)
    def get(self, name):
        value = self.backend.get_password(SERVICE, name)
        if not value:
            raise ValueError('原始任务凭据不存在，请恢复原凭据。')
        return value
    def delete(self, name):
        self.backend.delete_password(SERVICE, name)

class Profiles:
    def __init__(self, directory, vault):
        self.directory = Path(directory); self.directory.mkdir(parents=True,exist_ok=True)
        self.path = self.directory/'profiles.json'; self.vault = vault
        self.data = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {'fish':[], 'voices':[], 'channels':[], 'last':{}}
    def save(self):
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.data,ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(temp,self.path)
    def fish(self, name, key, profile=None):
        version = uuid.uuid4().hex
        secret = 'fish-'+version
        self.vault.put(secret,key)
        record = {'id':profile or uuid.uuid4().hex,'name':name,'secret':secret}
        self.data['fish'] = [x for x in self.data['fish'] if x['id'] != record['id']]+[record]; self.save()
        return record
    def channel(self, name, channel_id, token, profile=None):
        secret = 'youtube-'+uuid.uuid4().hex
        self.vault.put(secret,json.dumps(token))
        record = {'id':profile or uuid.uuid4().hex,'name':name,'channel_id':channel_id,'status':'已验证授权','secret':secret}
        self.data['channels'] = [x for x in self.data['channels'] if x['id'] != record['id']]+[record]; self.save()
        return record
    def delete(self, kind, profile):
        # Versioned secrets referenced by old jobs stay available for resume.
        self.data[kind] = [x for x in self.data[kind] if x['id'] != profile]
        if kind == 'fish': self.data['voices'] = [x for x in self.data['voices'] if x['account'] != profile]
        self.save()
