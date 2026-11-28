"""
Local store for app v2 (SQLite, data/app_v2.db): users, cases, audit log.

Nothing here talks to the AI or sends mail. Every action that changes a case is written to the audit table
(who, when, what) so accounting can always see the history of a case.
"""
import csv
import hashlib
import io
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'data' / 'app_v2.db'          # data/app.db belongs to the old free version
UPLOADS = ROOT / 'data' / 'uploads'
DEFAULT_PASSWORD = '12345'
# Streamlit Cloud wipes the disk on restart: with CLOUD_DB_BACKUP=1 the database is restored from / copied to Drive
CLOUD_BACKUP = os.environ.get('CLOUD_DB_BACKUP') == '1'
_backup_lock = threading.Lock()
_backup_due = [0.0]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  employee_id TEXT PRIMARY KEY, name TEXT, department TEXT, role TEXT, email TEXT,
  pw_salt TEXT, pw_hash TEXT, must_change INTEGER DEFAULT 1, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS cases (
  case_id TEXT PRIMARY KEY, created_at TEXT, requester_id TEXT, memo_hint TEXT, note TEXT,
  status TEXT,              -- PROCESSING | RETURNED | QUEUE | APPROVED | EMAILED | ERROR
  ai_decision TEXT,         -- PASS | CONDITIONAL | REJECT (what the rules said)
  requester_appeal TEXT,    -- reason when the requester asks accounting to look at a rejected case
  memo_key TEXT, memo_no TEXT, subtotal REAL, total REAL,
  result_json TEXT, read_json TEXT, ai_cost_thb REAL, ai_seconds REAL, pages INTEGER,
  final_decision TEXT,      -- PASS | CONDITIONAL | RETURNED (accountant)
  final_reason TEXT, reviewed_by TEXT, reviewed_at TEXT,
  invoice_json TEXT, email_subject TEXT, email_body TEXT,
  email_sent_by TEXT, email_sent_at TEXT, drive_url TEXT,
  assigned_to TEXT, assigned_at TEXT,    -- accountant who took the case from the queue
  invoice_no TEXT, invoice_date TEXT);   -- set once when the invoice PDF is first issued, never reused
CREATE TABLE IF NOT EXISTS audit (
  time_utc TEXT, case_id TEXT, user_id TEXT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT);   -- e.g. seller details for invoices
"""


def get_setting(key, default=''):
    with conn() as c:
        r = c.execute('SELECT value FROM app_settings WHERE key=?', (key,)).fetchone()
    return r['value'] if r and r['value'] is not None else default


def set_settings(values: dict, user_id):
    with conn() as c:
        for k, v in values.items():
            c.execute('INSERT INTO app_settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                      (k, (v or '').strip()))
    log('', user_id, 'settings_changed', ', '.join(values))


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def conn():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def _hash(pw, salt):
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), bytes.fromhex(salt), 200_000).hex()


def _employee_rows():
    """Employee list: mock/employees.csv on this computer, or the secret EMPLOYEES_CSV (same columns) on the cloud."""
    f = ROOT / 'mock' / 'employees.csv'
    text = f.read_text(encoding='utf-8-sig') if f.exists() else os.environ.get('EMPLOYEES_CSV', '').strip()
    if not text:
        raise RuntimeError('ไม่พบรายชื่อพนักงาน: ใส่ mock/employees.csv หรือ secret EMPLOYEES_CSV')
    return list(csv.DictReader(io.StringIO(text)))


_ready = [False]


def init():
    if _ready[0]:
        return
    if CLOUD_BACKUP and not DB.exists():
        import drive_store
        try:
            drive_store.restore_db(DB)
        except Exception as e:      # never start with an empty database: its backup would overwrite the real one
            raise RuntimeError('ดึงฐานข้อมูลจาก Google Drive ไม่ได้ ส่วนใหญ่เพราะการ login Google หมดอายุ (ทุก 7 วัน) '
                               'ให้ login Google ใหม่บนเครื่อง แล้วอัปเดต GOOGLE_TOKEN_JSON ใน Secrets ของแอป '
                               f'แล้ว Reboot app | รายละเอียด: {type(e).__name__}: {e}') from e
    with conn() as c:
        c.executescript(SCHEMA)
        have = {r[1] for r in c.execute('PRAGMA table_info(cases)')}
        for col in ('assigned_to', 'assigned_at', 'invoice_no', 'invoice_date'):                    # databases made before these columns
            if col not in have:
                c.execute(f'ALTER TABLE cases ADD COLUMN {col} TEXT')
        if c.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0:
            for r in _employee_rows():
                salt = os.urandom(16).hex()
                c.execute('INSERT INTO users VALUES (?,?,?,?,?,?,?,1,1)',
                          (r['employee_id'].strip(), r['name_th'], r['department'], r['role'], r['email'],
                           salt, _hash(DEFAULT_PASSWORD, salt)))
    _ready[0] = True


def backup_soon():
    """Copy the database to Drive a few seconds after the last change (cloud only, one upload at a time)."""
    if not CLOUD_BACKUP:
        return
    _backup_due[0] = time.time() + 3

    def job():
        while time.time() < _backup_due[0]:
            time.sleep(1)
        with _backup_lock:
            try:
                import drive_store
                with conn() as c:                      # consistent copy even while the app is writing
                    c.execute('PRAGMA wal_checkpoint')
                drive_store.backup_db(DB)
            except Exception as e:
                print('db backup failed:', e)

    threading.Thread(target=job, daemon=True).start()


def log(case_id, user_id, action, detail=''):
    with conn() as c:
        c.execute('INSERT INTO audit VALUES (?,?,?,?,?)', (now(), case_id, user_id, action, detail))
    backup_soon()                     # every change in the system is followed by a log line


# ------------------------------------------------------------------ users
def login(employee_id, password):
    with conn() as c:
        u = c.execute('SELECT * FROM users WHERE employee_id=? AND active=1', (employee_id.strip().upper(),)).fetchone()
    if u and _hash(password, u['pw_salt']) == u['pw_hash']:
        log('', u['employee_id'], 'login')
        return dict(u)
    log('', employee_id.strip().upper(), 'login_failed')
    return None


def set_password(employee_id, new_pw, must_change=False):
    salt = os.urandom(16).hex()
    with conn() as c:
        c.execute('UPDATE users SET pw_salt=?, pw_hash=?, must_change=? WHERE employee_id=?',
                  (salt, _hash(new_pw, salt), int(must_change), employee_id))


def case_files(case_id):
    """Uploaded files of a case; empty when they are gone (cloud restart). Approved ones are kept in Drive."""
    d = UPLOADS / case_id
    return sorted(p for p in d.iterdir() if p.is_file()) if d.exists() else []


def users():
    with conn() as c:
        return [dict(r) for r in c.execute('SELECT employee_id,name,department,role,email,must_change,active FROM users')]


def set_role(employee_id, role):
    with conn() as c:
        c.execute('UPDATE users SET role=? WHERE employee_id=?', (role, employee_id))
    backup_soon()


def add_user(employee_id, name, department, role, email):
    """New employee with the default password (must change it at first login). Returns False if the id exists."""
    eid = employee_id.strip().upper()
    salt = os.urandom(16).hex()
    with conn() as c:
        if c.execute('SELECT 1 FROM users WHERE employee_id=?', (eid,)).fetchone():
            return False
        c.execute('INSERT INTO users VALUES (?,?,?,?,?,?,?,1,1)',
                  (eid, name.strip(), department.strip(), role, email.strip(), salt, _hash(DEFAULT_PASSWORD, salt)))
    backup_soon()
    return True


def set_active(employee_id, active):
    """Leavers are deactivated, not deleted: their cases and log lines keep pointing at a real name."""
    with conn() as c:
        c.execute('UPDATE users SET active=? WHERE employee_id=?', (int(active), employee_id))
    backup_soon()


def is_active(employee_id):
    with conn() as c:
        r = c.execute('SELECT active FROM users WHERE employee_id=?', (employee_id,)).fetchone()
    return bool(r and r['active'])


def user_name(employee_id):
    with conn() as c:
        r = c.execute('SELECT name FROM users WHERE employee_id=?', (employee_id,)).fetchone()
    return r['name'] if r else employee_id


# ------------------------------------------------------------------ cases
def new_case_id():
    ym = datetime.now(timezone.utc).strftime('%Y%m')
    with conn() as c:
        n = c.execute("SELECT COUNT(*) FROM cases WHERE case_id LIKE ?", (f'SCR-{ym}-%',)).fetchone()[0]
    return f'SCR-{ym}-{n + 1:03d}'


def create_case(case_id, requester_id, memo_hint, note):
    with conn() as c:
        c.execute('INSERT INTO cases (case_id, created_at, requester_id, memo_hint, note, status) VALUES (?,?,?,?,?,?)',
                  (case_id, now(), requester_id, memo_hint, note, 'PROCESSING'))
    log(case_id, requester_id, 'upload', note)


def update(case_id, **fields):
    for k in ('result_json', 'read_json', 'invoice_json'):
        if k in fields and not isinstance(fields[k], str):
            fields[k] = json.dumps(fields[k], ensure_ascii=False, default=str)
    sets = ', '.join(f'{k}=?' for k in fields)
    with conn() as c:
        c.execute(f'UPDATE cases SET {sets} WHERE case_id=?', (*fields.values(), case_id))
    backup_soon()


def claim(case_id, user_id, take_over=False):
    """Accountant takes a queued case. Without take_over it only succeeds if nobody has it yet (two people
    pressing at the same moment cannot both get it)."""
    with conn() as c:
        cur = c.execute('UPDATE cases SET assigned_to=?, assigned_at=? WHERE case_id=?'
                        + ('' if take_over else ' AND assigned_to IS NULL'), (user_id, now(), case_id))
        ok = cur.rowcount == 1
    if ok:
        log(case_id, user_id, 'take_over' if take_over else 'claim')
    return ok


def issue_invoice_no(case_id, user_id, prefix):
    """Give the case its invoice number (PREFIX-YYMM-0001, running per month in Thai time) the first time only.
    Returns (number, date ISO). Asking again returns the same number, so a re-print never skips or doubles."""
    from zoneinfo import ZoneInfo
    with conn() as c:
        c.execute('BEGIN IMMEDIATE')                                  # two accountants cannot take the same number
        row = c.execute('SELECT invoice_no, invoice_date FROM cases WHERE case_id=?', (case_id,)).fetchone()
        if row and row['invoice_no']:
            return row['invoice_no'], row['invoice_date']
        today = datetime.now(ZoneInfo('Asia/Bangkok')).date()
        head = f'{prefix}-{today:%y%m}-'
        last = c.execute('SELECT MAX(invoice_no) FROM cases WHERE invoice_no LIKE ?', (head + '%',)).fetchone()[0]
        no = head + f'{int(last.rsplit("-", 1)[1]) + 1 if last else 1:04d}'
        c.execute('UPDATE cases SET invoice_no=?, invoice_date=? WHERE case_id=?', (no, today.isoformat(), case_id))
    log(case_id, user_id, 'invoice_issued', no)
    return no, today.isoformat()


def release(case_id, user_id):
    update(case_id, assigned_to=None, assigned_at=None)
    log(case_id, user_id, 'release')


def get(case_id):
    with conn() as c:
        r = c.execute('SELECT * FROM cases WHERE case_id=?', (case_id,)).fetchone()
    return _row(r) if r else None


def _row(r):
    d = dict(r)
    for k in ('result_json', 'read_json', 'invoice_json'):
        d[k[:-5]] = json.loads(d[k]) if d.get(k) else None
    return d


def cases(where='1=1', args=()):
    with conn() as c:
        return [_row(r) for r in c.execute(f'SELECT * FROM cases WHERE {where} ORDER BY created_at', args)]


def audit(case_id=None):
    with conn() as c:
        q = 'SELECT * FROM audit' + (' WHERE case_id=?' if case_id else '') + ' ORDER BY time_utc DESC LIMIT 500'
        return [dict(r) for r in c.execute(q, (case_id,) if case_id else ())]


def history(exclude_case=None):
    """Approved rounds -> the memory used by C10 (cumulative per memo) and C11 (slip reuse)."""
    h = {'slip_refs': {}, 'memo_sold': {}}
    for cs in cases("status IN ('APPROVED','EMAILED')"):
        if cs['case_id'] == exclude_case or not cs['result']:
            continue
        r = cs['result']
        for ref in r.get('slip_refs', []):
            h['slip_refs'].setdefault(ref, cs['case_id'])
        if r.get('memo_key') and r.get('subtotal'):
            h['memo_sold'].setdefault(r['memo_key'], {})[cs['case_id']] = r['subtotal']
    return h
