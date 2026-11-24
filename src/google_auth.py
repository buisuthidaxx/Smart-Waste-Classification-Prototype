"""
Google login for a personal Gmail account (OAuth), used for Drive + Sheets.

Why not a service account: a service account has no Drive storage of its own, so it cannot upload
files into a personal "My Drive". OAuth lets the system act as your own Google account instead.

Permission asked: `drive.file` only = the system can see and change ONLY the files and folders it creates
itself (not the rest of your Drive). This is a "non-sensitive" scope, so Google does not need to review the app.

One-time setup:
  1. put the OAuth client file at secrets/google_oauth_client.json (see instructions in chat)
  2. run:  python src/google_auth.py
     -> a browser opens, sign in with your Gmail, press Allow
     -> secrets/google_token.json is saved; the system reuses it from then on
"""
import os
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

SECRETS = Path(__file__).resolve().parents[1] / 'secrets'
CLIENT_FILE = SECRETS / 'google_oauth_client.json'
TOKEN_FILE = SECRETS / 'google_token.json'
SCOPES = ['https://www.googleapis.com/auth/drive.file']   # Sheets created by the app are covered too


def get_credentials(interactive: bool = False) -> Credentials:
    # Streamlit Cloud has no secrets/ folder: the saved token is given as the secret GOOGLE_TOKEN_JSON
    if not TOKEN_FILE.exists() and os.environ.get('GOOGLE_TOKEN_JSON'):
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(os.environ['GOOGLE_TOKEN_JSON'], encoding='utf-8')
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES) if TOKEN_FILE.exists() else None
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_FILE.write_text(creds.to_json(), encoding='utf-8')
    if not creds or not creds.valid:
        if not interactive:
            raise RuntimeError('ยังไม่ได้ login Google: รัน python src/google_auth.py ก่อน')
        if not CLIENT_FILE.exists():
            sys.exit(f'ไม่พบไฟล์ {CLIENT_FILE} (ดาวน์โหลด OAuth client JSON จาก Google Cloud แล้ววางที่นี่)')
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), SCOPES)
        creds = flow.run_local_server(port=0, prompt='consent')
        TOKEN_FILE.write_text(creds.to_json(), encoding='utf-8')
    return creds


if __name__ == '__main__':
    from googleapiclient.discovery import build

    c = get_credentials(interactive=True)
    about = build('drive', 'v3', credentials=c).about().get(fields='user(emailAddress),storageQuota').execute()
    q = about['storageQuota']
    used, limit = int(q.get('usage', 0)) / 1e9, int(q.get('limit', 0)) / 1e9
    print('login สำเร็จ:', about['user']['emailAddress'])
    print(f'พื้นที่ Drive: ใช้ไป {used:.1f} GB จาก {limit:.0f} GB')
