"""
Copy the case list and the per-memo summary to a Google Sheet (for the team / Looker Studio).

Uses the same Google login as Drive (scope drive.file: the app may edit only the Sheet it created).
The Sheet is created once inside the Drive root folder and its id is kept in data/drive.json.
The local database stays the source of truth; the Sheet is rewritten in full on every sync.
"""
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import settings  # noqa: E402
import store2  # noqa: E402
from google_auth import get_credentials  # noqa: E402

CONF = ROOT / 'data' / 'drive.json'
TITLE = 'รายงานระบบตรวจเอกสารขายเศษซาก'
TZ = ZoneInfo(settings.EMAIL_TIMEZONE)
TABS = ['เคสทั้งหมด', 'สรุปตาม memo']


def _t(iso):
    return datetime.fromisoformat(iso).astimezone(TZ).strftime('%Y-%m-%d %H:%M') if iso else ''


def _conf():
    return json.loads(CONF.read_text(encoding='utf-8')) if CONF.exists() else {}


def _sheet_id(sheets, drive):
    conf = _conf()
    sid = conf.get('sheet_id')
    if sid:
        try:
            if not drive.files().get(fileId=sid, fields='trashed').execute().get('trashed'):
                return sid
        except Exception:
            pass
    import drive_store
    body = {'properties': {'title': TITLE}, 'sheets': [{'properties': {'title': t}} for t in TABS]}
    sid = sheets.spreadsheets().create(body=body, fields='spreadsheetId').execute()['spreadsheetId']
    root = drive_store._root(drive)                       # keep the Sheet next to the approved documents
    drive.files().update(fileId=sid, addParents=root, removeParents='root', fields='id').execute()
    conf = _conf()
    conf['sheet_id'] = sid
    CONF.write_text(json.dumps(conf), encoding='utf-8')
    return sid


def rows():
    cases = store2.cases()
    head = ['case_id', 'ส่งเมื่อ', 'ผู้ขอ', 'memo', 'ผล AI', 'กฎที่ติด', 'สถานะ', 'ผลบัญชี', 'เหตุผลบัญชี',
            'ผู้ตรวจ', 'ตรวจเมื่อ', 'ยอดก่อน VAT', 'ยอดรวม', 'ส่งเมลโดย', 'ส่งเมลเมื่อ', 'ค่า AI (บาท)',
            'เวลา AI (วินาที)', 'จำนวนหน้า', 'Drive']
    out = [head]
    for c in cases:
        flagged = ';'.join(x['id'] for x in (c['result'] or {}).get('checks', []) if x['status'] in ('FAIL', 'WARN'))
        out.append([c['case_id'], _t(c['created_at']), store2.user_name(c['requester_id']), c['memo_no'] or '',
                    c['ai_decision'] or '', flagged, c['status'], c['final_decision'] or '', c['final_reason'] or '',
                    store2.user_name(c['reviewed_by']) if c['reviewed_by'] else '', _t(c['reviewed_at']),
                    c['subtotal'] or 0, c['total'] or 0,
                    store2.user_name(c['email_sent_by']) if c['email_sent_by'] else '', _t(c['email_sent_at']),
                    c['ai_cost_thb'] or 0, c['ai_seconds'] or 0, c['pages'] or 0,
                    c['drive_url'] if (c['drive_url'] or '').startswith('http') else ''])
    memo = [['memo', 'จำนวนรอบที่อนุมัติ', 'มูลค่าที่ memo อนุมัติ', 'ขายแล้ว (ก่อน VAT)', 'คงเหลือ', 'รอบล่าสุด']]
    groups = {}
    for c in cases:
        if c['status'] in ('APPROVED', 'EMAILED') and c['memo_key']:
            groups.setdefault(c['memo_key'], []).append(c)
    for key, g in groups.items():
        approved = next((m.get('approved_total_thb') for c in g for m in ((c['read'] or {}).get('docs', {}).get('memo') or [])
                         if m.get('approved_total_thb')), None)
        sold = sum(c['subtotal'] or 0 for c in g)
        memo.append([g[0]['memo_no'] or key, len(g), approved or '', sold, (approved - sold) if approved else '',
                     max(_t(c['created_at']) for c in g)])
    return out, memo


def sync():
    """Rewrite both tabs; returns the Sheet link."""
    from googleapiclient.discovery import build
    creds = get_credentials()
    sheets = build('sheets', 'v4', credentials=creds, cache_discovery=False)
    drive = build('drive', 'v3', credentials=creds, cache_discovery=False)
    sid = _sheet_id(sheets, drive)
    case_rows, memo_rows = rows()
    v = sheets.spreadsheets().values()
    for tab, data in zip(TABS, (case_rows, memo_rows)):
        v.clear(spreadsheetId=sid, range=f"'{tab}'").execute()
        v.update(spreadsheetId=sid, range=f"'{tab}'!A1", valueInputOption='RAW', body={'values': data}).execute()
    return f'https://docs.google.com/spreadsheets/d/{sid}'


if __name__ == '__main__':
    print(sync())
