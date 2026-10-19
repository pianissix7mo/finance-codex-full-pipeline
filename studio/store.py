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
        self.data.setdefault('fish', [])
        self.data.setdefault('voices', [])
        self.data.setdefault('channels', [])
        self.data.setdefault('last', {})
        self.migrate_fish_pairs()
    def save(self):
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.data,ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(temp,self.path)
    def migrate_fish_pairs(self):
        """Make one selectable API/voice pair, retaining old vault entries and queued jobs."""
        changed = False
        last = self.data['last']
        for account in list(self.data['fish']):
            if 'reference' in account:
                continue
            voices = [v for v in self.data['voices'] if v.get('account') == account['id']]
            if not voices:
                account['reference'] = ''
                account['voice_name'] = ''
                changed = True
                continue
            preferred = next((v for v in voices if v['id'] == last.get('voice')), voices[0])
            ordered = [preferred] + [v for v in voices if v is not preferred]
            account['reference'] = preferred['reference']
            account['voice_name'] = preferred['name']
            changed = True
            for voice in ordered[1:]:
                self.data['fish'].append({
                    'id': uuid.uuid4().hex,
                    'name': account['name'] + ' — ' + voice['name'],
                    'secret': account['secret'],
                    'reference': voice['reference'],
                    'voice_name': voice['name'],
                })
        if changed:
            self.save()

    def fish_pair(self, name, reference, key=None, profile=None):
        """Atomically store one API credential and its single Fish voice reference."""
        name = str(name).strip()
        reference = str(reference).strip()
        key = str(key or '').strip()
        if not name or not reference:
            raise ValueError('配置名称和声音 Reference ID 都不能为空。')
        existing = next((x for x in self.data['fish'] if x['id'] == profile), None)
        if not key and not existing:
            raise ValueError('新增配置需要 Fish API Key。')
        # Editing a name/ref must never discard an existing credential.
        secret = existing['secret'] if existing and not key else 'fish-' + uuid.uuid4().hex
        if key:
            self.vault.put(secret, key.strip())
        record = {'id':profile or uuid.uuid4().hex, 'name':name,
                  'secret':secret, 'reference':reference, 'voice_name':name}
        self.data['fish'] = [
            x for x in self.data['fish'] if x['id'] != record['id']
        ] + [record]
        self.save()
        return record

    def fish(self, name, key, profile=None):
        """Compatibility API for older integrations; preserve existing reference."""
        existing = next((x for x in self.data['fish'] if x['id'] == profile), None)
        return self.fish_pair(name, existing['reference'] if existing else '', key, profile)

    def channel(self, name, channel_id, token, profile=None):
        secret = 'youtube-'+uuid.uuid4().hex
        self.vault.put(secret,json.dumps(token))
        record = {'id':profile or uuid.uuid4().hex,'name':name,'channel_id':channel_id,'status':'已验证授权','secret':secret}
        self.data['channels'] = [x for x in self.data['channels'] if x['id'] != record['id']]+[record]; self.save()
        return record
    def delete(self, kind, profile):
        # Versioned secrets referenced by old jobs stay available for resume.
        self.data[kind] = [x for x in self.data[kind] if x['id'] != profile]
        # Retain legacy voices and versioned credentials: older frozen jobs may resume.
        self.save()
