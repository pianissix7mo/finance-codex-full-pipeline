"""Read-only identity checks and explicit installed-app OAuth."""
import requests

SCOPES = ['https://www.googleapis.com/auth/youtube.upload','https://www.googleapis.com/auth/youtube.readonly']

def verify_channel(token, expected=None):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    if token.get('token_uri', 'https://oauth2.googleapis.com/token') != 'https://oauth2.googleapis.com/token':
        raise ValueError('OAuth token_uri 必须是 Google 官方端点。')
    cred = Credentials.from_authorized_user_info(token)
    cred.refresh(Request())
    response = requests.get('https://www.googleapis.com/youtube/v3/channels',params={'part':'id,snippet','mine':'true'},headers={'Authorization':'Bearer '+cred.token},timeout=30)
    response.raise_for_status()
    items = response.json().get('items',[])
    if len(items) != 1 or not items[0].get('id'):
        raise ValueError('OAuth 必须唯一对应一个实际 YouTube 频道。')
    item = items[0]
    if expected and item['id'] != expected:
        raise ValueError('OAuth 频道身份不匹配，禁止上传。')
    return item['id'], item['snippet']['title'], __import__('json').loads(cred.to_json())

def connect(client_file):
    from google_auth_oauthlib.flow import InstalledAppFlow
    flow = InstalledAppFlow.from_client_secrets_file(client_file, SCOPES)
    credentials = flow.run_local_server(port=0, access_type='offline', prompt='consent', timeout_seconds=180)
    return verify_channel(__import__('json').loads(credentials.to_json()))

def test_fish(key):
    response = requests.get('https://api.fish.audio/model',headers={'Authorization':'Bearer '+key},params={'page_size':1},timeout=30)
    if response.status_code in (401,403): raise ValueError('Fish API Key 无效或权限不足。')
    response.raise_for_status()
    return '连接成功（未合成音频）'
