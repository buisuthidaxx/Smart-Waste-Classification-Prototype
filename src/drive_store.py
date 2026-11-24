"""
Store approved cases in Google Drive (only approved ones; scope drive.file = the app sees only what it creates).

Layout:  <root folder "ระบบตรวจเอกสารขายเศษซาก - เอกสารที่อนุมัติ"> / <memo no> / <case id> / files
The root folder id is kept in data/drive.json. You may move the root folder anywhere in your Drive
(e.g. My Drive/AI Agent/Document); the app keeps finding it by id.
"""
import json
import mimetypes
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from google_auth import get_credentials  # noqa: E402

CONF = ROOT / 'data' / 'drive.json'
ROOT_NAME = 'ระบบตรวจเอกสารขายเศษซาก - เอกสารที่อนุมัติ'
FOLDER = 'application/vnd.google-apps.folder'


def _svc():
    from googleapiclient.discovery import build
    return build('drive', 'v3', credentials=get_credentials(), cache_discovery=False)


def _folder(svc, name, parent=None):
    q = f"mimeType='{FOLDER}' and trashed=false and name='{name.replace(chr(39), '')}'"
    if parent:
        q += f" and '{parent}' in parents"
    hit = svc.files().list(q=q, fields='files(id)', pageSize=1).execute().get('files', [])
    if hit:
        return hit[0]['id']
    meta = {'name': name, 'mimeType': FOLDER, **({'parents': [parent]} if parent else {})}
    return svc.files().create(body=meta, fields='id').execute()['id']


def _root(svc):
    conf = json.loads(CONF.read_text(encoding='utf-8')) if CONF.exists() else {}
    if conf.get('root_id'):
        try:
            if not svc.files().get(fileId=conf['root_id'], fields='trashed').execute().get('trashed'):
                return conf['root_id']
        except Exception:
            pass
    rid = _folder(svc, ROOT_NAME)
    CONF.parent.mkdir(parents=True, exist_ok=True)
    CONF.write_text(json.dumps({'root_id': rid}), encoding='utf-8')
    return rid


def upload_case(case_id, memo_no, files):
    """Upload the case files; returns the Drive folder link."""
    from googleapiclient.http import MediaFileUpload
    svc = _svc()
    memo_folder = _folder(svc, re.sub(r'[\\/]', '-', memo_no or 'ไม่ทราบเลข memo'), _root(svc))
    case_folder = _folder(svc, case_id, memo_folder)
    existing = {f['name'] for f in svc.files().list(q=f"'{case_folder}' in parents and trashed=false",
                                                    fields='files(name)').execute().get('files', [])}
    for p in files:
        if p.name in existing:
            continue
        media = MediaFileUpload(str(p), mimetype=mimetypes.guess_type(p.name)[0] or 'application/octet-stream')
        svc.files().create(body={'name': p.name, 'parents': [case_folder]}, media_body=media, fields='id').execute()
    return f'https://drive.google.com/drive/folders/{case_folder}'
