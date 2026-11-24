"""
Small settings that the system writes itself (Drive folder id, Sheet id, database file id).

On this computer they live in data/drive.json. On Streamlit Cloud the disk is wiped on every restart,
so the same keys can also be given as secrets / environment variables (DRIVE_ROOT_ID, SHEET_ID, DB_FILE_ID).
"""
import json
import os
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / 'data' / 'drive.json'
ENV = {'root_id': 'DRIVE_ROOT_ID', 'sheet_id': 'SHEET_ID', 'db_file_id': 'DB_FILE_ID'}


def _read():
    try:
        return json.loads(FILE.read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return {}


def get(key):
    return _read().get(key) or os.environ.get(ENV.get(key, ''), '') or None


def put(key, value):
    data = _read()
    data[key] = value
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(data), encoding='utf-8')
