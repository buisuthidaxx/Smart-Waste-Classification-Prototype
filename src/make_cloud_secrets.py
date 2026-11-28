"""
Build the text to paste into Streamlit Cloud -> App settings -> Secrets.

python src/make_cloud_secrets.py
 -> writes secrets/streamlit_secrets.toml (secrets/ is never uploaded to GitHub)
 -> open that file, copy everything, paste it into the Secrets box. Do not paste it into a chat.

It collects: the keys in .env, the saved Google login, the Drive/Sheet/database ids, and the employee list.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import cloud_conf  # noqa: E402

KEEP = ['ANTHROPIC_API_KEY', 'SMTP_USER', 'SMTP_APP_PASSWORD', 'SMTP_FROM_NAME', 'EMAIL_TO', 'SELLER_NAMES',
        'INVOICE_SELLER_NAME', 'INVOICE_SELLER_ADDRESS', 'INVOICE_SELLER_TAX_ID', 'INVOICE_SELLER_BRANCH',
        'INVOICE_PREFIX', 'INVOICE_PAYMENT_TERMS']


def _env():
    out = {}
    for line in (ROOT / '.env').read_text(encoding='utf-8').splitlines():
        if '=' in line and not line.strip().startswith('#'):
            k, v = line.split('=', 1)
            out[k.strip()] = v.strip()
    return out


def _q(v):
    return '"' + str(v).replace('\\', '\\\\').replace('"', '\\"') + '"'


def main():
    env = _env()
    lines = ['# Streamlit Cloud secrets for app/app_v2.py (made by src/make_cloud_secrets.py)', '']
    missing = [k for k in KEEP if not env.get(k)]
    lines += [f'{k} = {_q(env[k])}' for k in KEEP if env.get(k)]
    lines += ['', 'CLOUD_DB_BACKUP = "1"']
    for key, name in cloud_conf.ENV.items():
        if cloud_conf.get(key):
            lines.append(f'{name} = {_q(cloud_conf.get(key))}')
        else:
            missing.append(name)
    token = ROOT / 'secrets' / 'google_token.json'
    if token.exists():
        lines += ['', "GOOGLE_TOKEN_JSON = '''", token.read_text(encoding='utf-8').strip(), "'''"]
    else:
        missing.append('GOOGLE_TOKEN_JSON')
    emp = ROOT / 'mock' / 'employees.csv'
    lines += ['', "EMPLOYEES_CSV = '''", emp.read_text(encoding='utf-8-sig').strip(), "'''"]
    out = ROOT / 'secrets' / 'streamlit_secrets.toml'
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'เขียนไฟล์แล้ว: {out}')
    print('ขาด:', ', '.join(missing) if missing else 'ไม่มี (ครบ)')


if __name__ == '__main__':
    main()
