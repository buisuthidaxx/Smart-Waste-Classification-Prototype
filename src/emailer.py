"""
E-mail to the accounts-receivable team after an accountant approves a case.

Rules (src/settings.py):
- The AI never sends mail. `send()` is only called from the accountant's "ส่งเมล" button.
- A case must already be approved (PASS / CONDITIONAL) by a named accountant before it can be sent.
- Mail goes only to the addresses in settings.EMAIL_TO (an allow-list), never to an address read from a document.
- Every send (and every refusal) is written to the e-mail log.

Mail account: put SMTP_USER and SMTP_APP_PASSWORD (a Gmail "App password") in .env.
"""
import csv
import html
import mimetypes
import os
import smtplib
import ssl
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import settings

LOG_FILE = Path(__file__).resolve().parents[1] / 'data' / 'email_log.csv'
MAX_ATTACH_MB = 20                       # Gmail limit is 25 MB per message; keep a margin
STATUS_TH = {'PASS': 'ผ่าน', 'CONDITIONAL': 'ผ่านแบบมีเงื่อนไข'}
DOC_TH = {
    'memo': 'Memo ขออนุมัติขาย', 'sale_photo': 'ภาพการขาย', 'gate_pass': 'ใบขออนุญาตนำของออก',
    'ko2': 'ใบ กอ.2', 'weight_report': 'ใบชั่งน้ำหนัก', 'payment_voucher': 'ใบจ่ายเงิน',
    'transfer_slip': 'หลักฐานการโอนเงิน', 'invoice_request': 'แบบฟอร์มขอออกใบแจ้งหนี้', 'contract': 'สัญญาซื้อขาย',
    'goods_receipt': 'ใบรับสินค้า', 'tax_invoice': 'ใบแจ้งหนี้/ใบกำกับภาษีที่ออกแล้ว',
}


class SendRefused(Exception):
    """Raised when a send would break one of the rules above. Nothing is sent."""


@dataclass
class CaseSummary:
    case_id: str
    memo_no: str
    round_label: str
    sale_date: str
    items: str
    warehouse: str
    weight_kg: float
    subtotal: float
    vat: float
    total: float
    vendor_name: str
    vendor_tax_id: str = ''
    payment_ref: str = ''
    requester: str = ''
    status: str = 'PASS'                       # PASS | CONDITIONAL (after the accountant's decision)
    condition_reason: str = ''
    approved_by: str = ''                      # accountant's name; empty = not approved
    approved_at: datetime | None = None        # stored in UTC
    documents: list = field(default_factory=list)   # [(doc_type, file_name, [page numbers])]
    attachments: list = field(default_factory=list) # [Path]
    warnings: list = field(default_factory=list)    # e.g. "found an already-issued tax invoice"
    invoice_no: str = ''                            # set when the invoice PDF has been issued
    invoice_pdf: Path | None = None                 # attached first; the e-mail is the invoice
    customer_address: str = ''


@dataclass
class Draft:
    case_id: str
    to: list
    subject: str
    text: str
    html: str
    attachments: list
    skipped_attachments: list


def _thai_time(dt):
    if dt is None:
        return '-'
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo(settings.EMAIL_TIMEZONE)).strftime('%d/%m/%Y %H:%M น.')


def _money(v):
    return f'{v:,.2f}'


def build_draft(c: CaseSummary) -> Draft:
    """Prepare the e-mail for the accountant to read and edit. Sends nothing."""
    status_th = STATUS_TH.get(c.status, c.status)
    if c.invoice_no:
        subject = f'ใบแจ้งหนี้/ใบกำกับภาษี เลขที่ {c.invoice_no} - {c.vendor_name} ({c.memo_no} {c.round_label})'
    else:
        subject = f'[{status_th}] {c.memo_no} {c.round_label} ออก invoice ได้'
    rows = ([('เลขที่ใบแจ้งหนี้', c.invoice_no), ('จำนวนเงินรวมทั้งสิ้น', _money(c.total) + ' บาท')] if c.invoice_no else []) + [
        ('Memo', c.memo_no), ('รอบ', c.round_label), ('วันที่ขาย', c.sale_date), ('รายการ', c.items),
        ('คลัง', c.warehouse), ('น้ำหนัก (kg)', f'{c.weight_kg:,.0f}'), ('ยอดก่อน VAT', _money(c.subtotal)),
        ('VAT', _money(c.vat)), ('ยอดรวม', _money(c.total)), ('คู่ค้า', c.vendor_name),
        ('เลขผู้เสียภาษีคู่ค้า', c.vendor_tax_id or '-'), ('เลขอ้างอิงการโอน', c.payment_ref or '-'),
        ('ผู้ขอ', c.requester or '-'), ('สถานะ', status_th),
    ]
    if c.status == 'CONDITIONAL':
        rows.append(('เหตุผล (เงื่อนไข)', c.condition_reason or '-'))
    rows += [('อนุมัติโดย', c.approved_by or '-'), ('เวลาอนุมัติ', _thai_time(c.approved_at))]

    doc_lines = []
    for t, fname, pages in c.documents:
        pg = f" หน้า {', '.join(map(str, pages))}" if (pages and settings.EMAIL_INCLUDE_PAGE_NUMBERS) else ''
        doc_lines.append(f'{DOC_TH.get(t, t)}: {fname}{pg}')

    # attachments: keep under the size limit, list the rest instead of attaching
    keep, skipped, size = [], [], 0.0
    if c.invoice_pdf:                                   # the invoice always goes first and is never dropped
        keep.append(Path(c.invoice_pdf))
        size += Path(c.invoice_pdf).stat().st_size / 1e6
    for p in c.attachments:
        mb = Path(p).stat().st_size / 1e6
        if size + mb <= MAX_ATTACH_MB:
            keep.append(Path(p))
            size += mb
        else:
            skipped.append(Path(p).name)

    intro = ([f'เรียน {c.vendor_name}' if c.vendor_name else 'เรียน ผู้เกี่ยวข้อง', '',
              f'ขอส่งใบแจ้งหนี้/ใบกำกับภาษี เลขที่ {c.invoice_no} ตามไฟล์ PDF ที่แนบมา รายละเอียดดังนี้', '']
             if c.invoice_no else [subject, ''])
    text = '\n'.join(intro + [f'{k}\t{v}' for k, v in rows] + ['', 'เอกสารในรอบนี้:'] +
                     [f'- {d}' for d in doc_lines] +
                     ([''] + [f'⚠️ {w}' for w in c.warnings] if c.warnings else []) +
                     ([''] + ['ไฟล์ที่ไม่ได้แนบเพราะเกินขนาด: ' + ', '.join(skipped)] if skipped else []) +
                     ['', 'ส่งโดยฝ่ายบัญชีผ่านระบบตรวจเอกสารขายเศษซาก'])
    e = html.escape
    html_body = (
        ''.join(f'<p>{e(x)}</p>' for x in intro if x)
        + '<table border="1" cellpadding="4" style="border-collapse:collapse">'
        + ''.join(f'<tr><td><b>{e(k)}</b></td><td>{e(str(v))}</td></tr>' for k, v in rows) + '</table>'
        + '<p><b>เอกสารในรอบนี้:</b></p><ul>' + ''.join(f'<li>{e(d)}</li>' for d in doc_lines) + '</ul>'
        + (''.join(f'<p style="color:#b45309">⚠️ {e(w)}</p>' for w in c.warnings))
        + (f'<p>ไฟล์ที่ไม่ได้แนบเพราะเกินขนาด: {e(", ".join(skipped))}</p>' if skipped else '')
        + '<p style="color:#666">ส่งโดยฝ่ายบัญชีผ่านระบบตรวจเอกสารขายเศษซาก</p>')
    return Draft(c.case_id, list(settings.EMAIL_TO), subject, text, html_body, keep, skipped)


def _log(case_id, action, user, detail):
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    new = not LOG_FILE.exists()
    with open(LOG_FILE, 'a', newline='', encoding='utf-8-sig') as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(['time_utc', 'case_id', 'action', 'user', 'detail'])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec='seconds'), case_id, action, user, detail])


def check_can_send(c: CaseSummary, d: Draft, sent_by: str, user_role: str, confirmed: bool):
    """All the rules in one place. Raises SendRefused with the reason; returns None when sending is allowed."""
    if settings.EMAIL_SEND_MODE != 'manual_button':
        raise SendRefused('ระบบตั้งค่าไม่ให้ส่งเมลแบบนี้')
    if user_role not in ('accountant', 'admin'):
        raise SendRefused('เฉพาะบัญชีหรือ Admin ส่งเมลได้')
    if not confirmed:
        raise SendRefused('ต้องกดยืนยันก่อนส่ง')
    if c.status not in STATUS_TH:
        raise SendRefused(f'เคสสถานะ {c.status} ส่งเมลไม่ได้ (ต้องผ่านหรือผ่านแบบมีเงื่อนไข)')
    if not c.approved_by or c.approved_at is None:
        raise SendRefused('เคสนี้ยังไม่มีบัญชีอนุมัติ')
    if c.status == 'CONDITIONAL' and not c.condition_reason.strip():
        raise SendRefused('ผ่านแบบมีเงื่อนไขต้องมีเหตุผล')
    outside = [a for a in d.to if a not in settings.EMAIL_TO]
    if outside or not d.to:
        raise SendRefused(f'ผู้รับไม่อยู่ในรายชื่อที่อนุญาต: {outside}')


def send(c: CaseSummary, d: Draft, sent_by: str, user_role: str, confirmed: bool):
    """Called only by the accountant's "ส่งเมล" button after they read the draft."""
    try:
        check_can_send(c, d, sent_by, user_role, confirmed)
    except SendRefused as e:
        _log(c.case_id, 'refused', sent_by, str(e))
        raise
    user, pwd = os.environ.get('SMTP_USER'), (os.environ.get('SMTP_APP_PASSWORD') or '').replace(' ', '')
    if not user or not pwd:
        _log(c.case_id, 'refused', sent_by, 'no SMTP account in .env')
        raise SendRefused('ยังไม่ได้ตั้งบัญชีส่งเมล (SMTP_USER / SMTP_APP_PASSWORD ใน .env)')

    msg = EmailMessage()
    msg['Subject'], msg['To'] = d.subject, ', '.join(d.to)
    msg['From'] = f"{os.environ.get('SMTP_FROM_NAME', 'ระบบตรวจเอกสารขายเศษซาก')} <{user}>"
    msg.set_content(d.text)
    msg.add_alternative(d.html, subtype='html')
    for p in d.attachments:
        ctype = mimetypes.guess_type(p.name)[0] or 'application/octet-stream'
        maintype, subtype = ctype.split('/', 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)

    with smtplib.SMTP_SSL('smtp.gmail.com', 465, context=ssl.create_default_context()) as s:
        s.login(user, pwd)
        s.send_message(msg)
    _log(c.case_id, 'sent', sent_by, f'to={",".join(d.to)} files={len(d.attachments)}')


def send_notice(to: list, subject: str, text: str, html_body: str, case_id: str = ''):
    """Internal notice to staff (no attachments). Used for "a request is waiting"; not for invoices."""
    user, pwd = os.environ.get('SMTP_USER'), (os.environ.get('SMTP_APP_PASSWORD') or '').replace(' ', '')
    if not user or not pwd:
        raise SendRefused('ยังไม่ได้ตั้งบัญชีส่งเมล (SMTP_USER / SMTP_APP_PASSWORD)')
    if not to:
        raise SendRefused('ไม่มีอีเมลฝ่ายบัญชีในระบบ')
    msg = EmailMessage()
    msg['Subject'], msg['To'] = subject, ', '.join(to)
    msg['From'] = f"{os.environ.get('SMTP_FROM_NAME', 'ระบบตรวจเอกสารขายเศษซาก')} <{user}>"
    msg.set_content(text)
    msg.add_alternative(html_body, subtype='html')
    with smtplib.SMTP_SSL('smtp.gmail.com', 465, context=ssl.create_default_context()) as s:
        s.login(user, pwd)
        s.send_message(msg)
    _log(case_id, 'notice_sent', 'system', f'to={",".join(to)}')


def build_notice(case_id, requester, memo_no, decision_th, total, note, appeal, app_url):
    """One e-mail to all of accounting: a request is waiting in the queue."""
    subject = f'[แจ้งเตือน] มีคำขอออกใบแจ้งหนี้ใหม่ {case_id} รอตรวจ' + (' (ผู้ขอโต้แย้งผล)' if appeal else '')
    rows = [('เลขเคส', case_id), ('ผู้ขอ', requester), ('เลขที่ memo', memo_no or '-'),
            ('ผลตรวจเบื้องต้น (AI + กฎ)', decision_th), ('ยอดรวม', f'{_money(total)} บาท' if total else '-')]
    if note:
        rows.append(('หมายเหตุจากผู้ขอ', note))
    if appeal:
        rows.append(('เหตุผลที่ผู้ขอโต้แย้ง', appeal))
    lines = ['เรียน ฝ่ายบัญชีทุกท่าน', '',
             'มีคำขอออกใบแจ้งหนี้เข้ามาในระบบตรวจเอกสารขายเศษซาก รายละเอียดดังนี้', '']
    lines += [f'{k}: {v}' for k, v in rows]
    lines += ['', f'โปรดเข้าระบบเพื่อรับงานและตรวจสอบ: {app_url}', '(เมนู "คิวตรวจ" → เลือกเคส → กด "รับงาน")', '',
              'อีเมลนี้ส่งอัตโนมัติจากระบบ ไม่ต้องตอบกลับ']
    e = html.escape
    html_body = ('<p>เรียน ฝ่ายบัญชีทุกท่าน</p><p>มีคำขอออกใบแจ้งหนี้เข้ามาในระบบตรวจเอกสารขายเศษซาก รายละเอียดดังนี้</p>'
                 '<table border="1" cellpadding="6" style="border-collapse:collapse">'
                 + ''.join(f'<tr><td><b>{e(k)}</b></td><td>{e(str(v))}</td></tr>' for k, v in rows) + '</table>'
                 f'<p>โปรดเข้าระบบเพื่อรับงานและตรวจสอบ: <a href="{e(app_url)}">{e(app_url)}</a><br>'
                 '(เมนู "คิวตรวจ" → เลือกเคส → กด "รับงาน")</p>'
                 '<p style="color:#888">อีเมลนี้ส่งอัตโนมัติจากระบบ ไม่ต้องตอบกลับ</p>')
    return subject, '\n'.join(lines), html_body


def save_eml(d: Draft, path: Path):
    """Write the draft as an .eml file (opens in Outlook/Thunderbird) for previewing. Sends nothing."""
    msg = EmailMessage()
    msg['Subject'], msg['To'], msg['From'] = d.subject, ', '.join(d.to), 'preview@localhost'
    msg.set_content(d.text)
    msg.add_alternative(d.html, subtype='html')
    path.write_bytes(bytes(msg))
