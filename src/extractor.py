"""
Free document extractor for scrap-sale documents (no paid API).

Pipeline:  PDF --pdfplumber--> text lines --classify--> doc_type --rules/regex--> fields (dict)

ปัญหาสำคัญของ PDF ภาษาไทย: ข้อความที่ดึงออกมามักเพี้ยน (มีช่องว่างแทรก, สระ/วรรณยุกต์สลับตำแหน่ง,
"า" กลายเป็น "ำ") จึงใช้ "skeleton" = ข้อความที่ตัดช่องว่างและสระบน/ล่าง/วรรณยุกต์ออก และแปลง ำ เป็น า
เพื่อหา label และเปรียบเทียบข้อความภาษาไทยได้แม่นยำ
"""
import re
from pathlib import Path

import pdfplumber

# ---------------------------------------------------------------- Thai normalization
THAI_MARKS = {chr(c) for c in [0x0E31, *range(0x0E34, 0x0E3B), *range(0x0E47, 0x0E4F)]}


def skeleton(s) -> str:
    """Comparison key that survives Thai PDF glyph garbling."""
    if s is None:
        return ''
    return ''.join('า' if ch == 'ำ' else ch for ch in str(s) if not ch.isspace() and ch not in THAI_MARKS)


def _skel_map(s: str):
    chars, idx = [], []
    for i, ch in enumerate(s):
        if ch.isspace() or ch in THAI_MARKS:
            continue
        chars.append('า' if ch == 'ำ' else ch)
        idx.append(i)
    return ''.join(chars), idx


def _clean(v):
    if v is None:
        return None
    v = v.strip()
    while v and (v[0] in THAI_MARKS or v[0].isspace()):
        v = v[1:]
    return v.strip() or None


def same_text(a, b) -> bool:
    return skeleton(a) == skeleton(b)


# ---------------------------------------------------------------- line helpers
NUM = r'-?\d[\d,]*\.\d+'
DATE_RE = re.compile(r'(\d{2})/(\d{2})/(\d{4})')
DATETIME_RE = re.compile(r'(\d{2})/(\d{2})/(\d{4})\s+(\d{2}):(\d{2})')
MEMO_RE = re.compile(r'MEMO-[A-Z]+-\d{4}-\d{2}-\d{3}')
GP_RE = re.compile(r'GP-\d{4}-\d{2}-\d{3}')
REQ_RE = re.compile(r'INVREQ-\d{4}-\d{2}-\d{3}')
WH_RE = re.compile(r'WH-[A-Z]{3}\d{2}')
TAX_RE = re.compile(r'(?<!\d)\d{13}(?!\d)')
ITEM_RE = re.compile(
    r'^(\d{1,2})\s+(.+?)\s+([A-Z]{2}-[A-Z]{2}-\d{4})\s+(\d[\d,]*)\s+(.+?)\s+(' + NUM + r')(?:\s+(' + NUM + r'))?\s*$')


def to_num(s):
    try:
        return float(str(s).replace(',', ''))
    except (TypeError, ValueError):
        return None


def to_iso_date(s):
    m = DATE_RE.search(s or '')
    return f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if m else None


def find_line(lines, label, startswith=False):
    key = skeleton(label)
    for line in lines:
        sk = skeleton(line)
        if (sk.startswith(key) if startswith else key in sk):
            return line
    return None


def after_label(line, label, until=None):
    """Raw text that follows `label` in `line` (optionally stopping at the next label)."""
    if not line:
        return None
    sk, idx = _skel_map(line)
    key = skeleton(label)
    p = sk.find(key)
    if p < 0:
        return None
    start = idx[p + len(key) - 1] + 1
    end = len(line)
    if until:
        q = sk.find(skeleton(until), p + len(key))
        if q >= 0:
            end = idx[q]
    return _clean(line[start:end])


def value_of(lines, label, until=None, startswith=False):
    return after_label(find_line(lines, label, startswith), label, until)


def last_number(line):
    nums = re.findall(NUM, line or '')
    return to_num(nums[-1]) if nums else None


def parse_items(lines, priced=True):
    items = []
    for line in lines:
        m = ITEM_RE.match(line.strip())
        if not m:
            continue
        it = {'no': int(m.group(1)), 'description': _clean(m.group(2)), 'asset_code': m.group(3),
              'quantity': to_num(m.group(4)), 'unit': _clean(m.group(5))}
        if priced:
            it.update(unit_price=to_num(m.group(6)), amount=to_num(m.group(7)))
        else:
            it.update(weight_kg=to_num(m.group(6)))
        items.append(it)
    return items


def signature_names(lines):
    """Names in '( ... )' on the line under the first 'ลงชื่อ' row (left to right)."""
    key = skeleton('ลงชื่อ')
    for i, line in enumerate(lines):
        if key in skeleton(line):
            for nxt in lines[i + 1:i + 3]:
                groups = re.findall(r'\(([^()]*)\)', nxt)
                if len(groups) >= 2:
                    return [_clean(g) for g in groups]
    return []


# ---------------------------------------------------------------- classification
KEYWORDS = {
    'memo':            ['FM-WH-01', 'บันทึกขออนุมัติขาย', 'เหตุผลการขาย', 'ผลการพิจารณา', 'ผู้อนุมัติ'],
    'gate_pass':       ['FM-WH-02', 'Gate Pass', 'ทะเบียนรถ', 'ผู้ตรวจปล่อย', 'น้ำหนักรวม'],
    'invoice_request': ['FM-AR-01', 'ขอออกใบแจ้งหนี้', 'ข้อมูลลูกค้า', 'เอกสารแนบ', 'ยอดที่ได้รับ'],
    'bank_slip':       ['โอนเงินสำเร็จ', 'เลขที่รายการ', 'เลขที่บัญชี', 'ค่าธรรมเนียม', 'บันทึกช่วยจำ'],
}


def classify(text: str):
    """Keyword scoring on the skeleton text. Returns (doc_type, score)."""
    sk = skeleton(text)
    scores = {t: sum(skeleton(k) in sk for k in kws) for t, kws in KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return (best, scores[best]) if scores[best] >= 2 else ('other', scores[best])


# ---------------------------------------------------------------- per-document extractors
def extract_memo(lines, text):
    names = signature_names(lines)
    status_line = find_line(lines, 'ผลการพิจารณา:')
    head = find_line(lines, 'เลขที่ Memo:')
    m = MEMO_RE.search(head or text)
    total_line = find_line(lines, 'รวมทั้งสิ้น')
    return {
        'memo_no': m.group(0) if m else None,
        'memo_date': to_iso_date(after_label(head, 'วันที่:')),
        'requester': value_of(lines, 'จาก (ผู้ขอ):', until='แผนก:'),
        'department': value_of(lines, 'แผนก:'),
        'warehouse_name': value_of(lines, 'คลังต้นทาง:', until='รหัสคลัง:'),
        'warehouse_code': (WH_RE.search(find_line(lines, 'รหัสคลัง:') or '') or [None])[0],
        'vendor_name': value_of(lines, 'ผู้ซื้อ (Vendor):'),
        'vendor_tax_id': (TAX_RE.search(find_line(lines, 'เลขผู้เสียภาษี Vendor:') or '') or [None])[0],
        'items': parse_items(lines, priced=True),
        'subtotal': last_number(find_line(lines, 'รวมเป็นเงิน')),
        'vat': last_number(find_line(lines, 'ภาษีมูลค่าเพิ่ม')),
        'total': last_number(total_line),
        'approval_status': after_label(status_line, 'ผลการพิจารณา:', until='วันที่อนุมัติ:'),
        'approver_name': names[2] if len(names) >= 3 else None,
        'approve_date': to_iso_date(after_label(status_line, 'วันที่อนุมัติ:')),
    }


def extract_slip(lines, text):
    dt = DATETIME_RE.search(text)
    amount_line = find_line(lines, 'จำนวนเงิน (บาท)')
    amount = last_number(amount_line)
    if amount is None:   # ตัวเลขตัวใหญ่บางครั้งถูกแยกไปอยู่อีกบรรทัด
        alone = [ln for ln in lines if re.fullmatch(r'\s*' + NUM + r'\s*', ln)]
        amount = to_num(alone[0]) if alone else None
    ref_line = find_line(lines, 'เลขที่รายการ')
    acct = re.findall(r'x{3}-x-x\d{4}-x', text)
    return {
        'transaction_datetime': f'{dt.group(3)}-{dt.group(2)}-{dt.group(1)}T{dt.group(4)}:{dt.group(5)}' if dt else None,
        'reference_no': (re.search(r'\d{10,}', ref_line or '') or [None])[0],
        'payer_name': value_of(lines, 'จาก', startswith=True),
        'payer_account': acct[0] if acct else None,
        'payee_name': value_of(lines, 'ไปยัง', startswith=True),
        'amount': amount,
        'fee': last_number(find_line(lines, 'ค่าธรรมเนียม')),
        'memo_note': value_of(lines, 'บันทึกช่วยจำ'),
    }


def extract_gate_pass(lines, text):
    head = find_line(lines, 'เลขที่ใบขน:')
    ref = find_line(lines, 'อ้างอิง Memo เลขที่:')
    total = next((re.match(r'^รวม\s+(\d[\d,]*)\s+(' + NUM + ')', ln.strip()) for ln in lines
                  if re.match(r'^รวม\s+\d', ln.strip())), None)
    m_gp = GP_RE.search(head or text)
    m_ref = MEMO_RE.search(ref or '')
    return {
        'gate_pass_no': m_gp.group(0) if m_gp else None,
        'ship_date': to_iso_date(after_label(head, 'วันที่ขนออก:')),
        'memo_ref': m_ref.group(0) if m_ref else None,
        'warehouse_name': after_label(ref, 'คลังต้นทาง:'),
        'vendor_name': value_of(lines, 'ผู้รับสินค้า (Vendor):'),
        'vehicle_plate': value_of(lines, 'ทะเบียนรถ:', until='ชื่อผู้ขับ:'),
        'driver_name': value_of(lines, 'ชื่อผู้ขับ:'),
        'items': parse_items(lines, priced=False),
        'total_qty': to_num(total.group(1)) if total else None,
        'total_weight_kg': to_num(total.group(2)) if total else None,
    }


def _attached(lines, label):
    line = find_line(lines, label)
    if not line:
        return None
    sk = skeleton(line)
    return sk.endswith(skeleton('แนบ')) and not sk.endswith(skeleton('ไม่แนบ'))


def extract_invoice_request(lines, text):
    head = find_line(lines, 'เลขที่คำขอ:')
    ref = find_line(lines, 'อ้างอิง Memo เลขที่:')
    m_req = REQ_RE.search(head or text)
    m_memo = MEMO_RE.search(ref or '')
    m_gp = GP_RE.search(ref or '')
    return {
        'request_no': m_req.group(0) if m_req else None,
        'request_date': to_iso_date(after_label(head, 'วันที่ขอ:')),
        'memo_ref': m_memo.group(0) if m_memo else None,
        'gate_pass_ref': m_gp.group(0) if m_gp else None,
        'warehouse_name': value_of(lines, 'คลังต้นทาง:'),
        'customer_name': value_of(lines, 'ชื่อลูกค้า:'),
        'customer_address': value_of(lines, 'ที่อยู่:'),
        'customer_tax_id': (TAX_RE.search(find_line(lines, 'เลขผู้เสียภาษี:') or '') or [None])[0],
        'branch': value_of(lines, 'สาขา:'),
        'items': parse_items(lines, priced=True),
        'subtotal': last_number(find_line(lines, 'รวมเป็นเงิน')),
        'vat': last_number(find_line(lines, 'ภาษีมูลค่าเพิ่ม')),
        'total': last_number(find_line(lines, 'รวมทั้งสิ้น')),
        'payment_date': to_iso_date(value_of(lines, 'วันที่รับชำระ:')),
        'payment_ref': (re.search(r'\d{10,}', find_line(lines, 'เลขที่อ้างอิงการโอน:') or '') or [None])[0],
        'amount_received': to_num(re.sub(r'[^\d.,]', '', value_of(lines, 'ยอดที่ได้รับ (บาท):') or '') or None),
        'attachments': {
            'memo': _attached(lines, 'Memo ขออนุมัติขาย'),
            'bank_slip': _attached(lines, 'สลิปการโอนเงิน'),
            'gate_pass': _attached(lines, 'ใบขนของ / Gate Pass'),
        },
    }


EXTRACTORS = {
    'memo': extract_memo,
    'bank_slip': extract_slip,
    'gate_pass': extract_gate_pass,
    'invoice_request': extract_invoice_request,
}


def read_pdf_text(pdf) -> str:
    """pdf = file path or a file-like object (e.g. Streamlit upload)"""
    if hasattr(pdf, 'seek'):
        pdf.seek(0)
    with pdfplumber.open(pdf if hasattr(pdf, 'read') else str(pdf)) as doc:
        return '\n'.join((p.extract_text() or '') for p in doc.pages)


def extract_document(pdf, name=None) -> dict:
    """Read one PDF -> {'file', 'doc_type', 'score', 'fields'}"""
    text = read_pdf_text(pdf)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    doc_type, score = classify(text)
    fields = EXTRACTORS[doc_type](lines, text) if doc_type in EXTRACTORS else {}
    return {'file': name or Path(str(pdf)).name, 'doc_type': doc_type, 'score': score, 'fields': fields}
