"""SQLite storage for checked cases (one row per sale case, keyed by memo number)."""
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_key     TEXT PRIMARY KEY,
    memo_no      TEXT,
    request_no   TEXT,
    request_date TEXT,
    month        TEXT,
    warehouse    TEXT,
    vendor       TEXT,
    subtotal     REAL,
    vat          REAL,
    total        REAL,
    decision     TEXT,
    status       TEXT,
    note         TEXT,
    files        TEXT,
    docs_json    TEXT,
    result_json  TEXT,
    updated_at   TEXT
)"""


def connect(db_path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.execute(SCHEMA)
    return con


def save_case(db_path, processed, files):
    s = processed['summary']
    row = {**s, 'note': None, 'files': json.dumps(files, ensure_ascii=False),
           'docs_json': json.dumps(processed['docs'], ensure_ascii=False),
           'result_json': json.dumps(processed['result'], ensure_ascii=False),
           'updated_at': datetime.now().isoformat(timespec='seconds')}
    cols = list(row)
    with connect(db_path) as con:
        con.execute(f"INSERT OR REPLACE INTO cases ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                    [row[c] for c in cols])


def set_status(db_path, case_key, status, note=None):
    with connect(db_path) as con:
        con.execute('UPDATE cases SET status=?, note=?, updated_at=? WHERE case_key=?',
                    (status, note, datetime.now().isoformat(timespec='seconds'), case_key))


def load_cases(db_path) -> pd.DataFrame:
    with connect(db_path) as con:
        return pd.read_sql_query('SELECT * FROM cases ORDER BY request_date, case_key', con)


def clear_all(db_path):
    with connect(db_path) as con:
        con.execute('DELETE FROM cases')
