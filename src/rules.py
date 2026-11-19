"""
Step 4: rule engine that checks one sale case (4 documents) the same way the AR checklist FM-AR-02 does.

Input : {'memo': {...}, 'bank_slip': {...}, 'gate_pass': {...}, 'invoice_request': {...}}  (output of extractor.py)
Output: {'decision': PASS | CONDITIONAL | REJECT, 'checks': [12 results], 'reasons': [...]}

ผลของแต่ละข้อ
  PASS = ถูกต้อง
  WARN = น่าจะถูกแต่ต้องให้คนยืนยัน (เช่น ชื่อย่อ บจก.)  -> ทำให้ทั้งเคสเป็น CONDITIONAL
  FAIL = ผิด                                          -> ทำให้ทั้งเคสเป็น REJECT
  SKIP = ตรวจไม่ได้เพราะเอกสารที่ต้องใช้ไม่มี (ข้อ 1 จะ FAIL อยู่แล้ว)
"""
import re
from datetime import date

from rapidfuzz import fuzz

from extractor import skeleton
from master_data import canonical

DOC_TYPES = ['memo', 'bank_slip', 'gate_pass', 'invoice_request']
DOC_NAMES = {'memo': 'Memo', 'bank_slip': 'สลิปโอนเงิน', 'gate_pass': 'ใบขนของ', 'invoice_request': 'ฟอร์มขอ Invoice'}

CHECKS = {
    1: 'เอกสารครบ 4 ประเภท',
    2: 'Memo ได้รับอนุมัติ',
    3: 'เลขที่ Memo อ้างอิงตรงกันทุกเอกสาร',
    4: 'ชื่อ Vendor ตรงกันทุกเอกสาร',
    5: 'เลขผู้เสียภาษี Vendor ตรงกัน',
    6: 'คลังต้นทางตรงกัน',
    7: 'รายการและจำนวนในใบขนตรงกับ Memo',
    8: 'รายการ จำนวน และราคาในฟอร์มขอ Invoice ตรงกับ Memo',
    9: 'ยอดรวมทั้งสิ้น Memo = ฟอร์มขอ Invoice',
    10: 'ยอดเงินในสลิป = ยอดรวมใน ฟอร์มขอ Invoice',
    11: 'ชื่อผู้โอนในสลิป = ชื่อ Vendor',
    12: 'ลำดับวันที่: อนุมัติ ≤ โอนเงิน ≤ ขนของออก ≤ ขอออก Invoice',
}

FUZZY_THRESHOLD = 85      # rapidfuzz score (0-100) ที่ถือว่า "ชื่อใกล้เคียง"
MONEY_TOLERANCE = 0.01    # บาท

# ----------------------------------------------------------------- name helpers
_PREFIXES = [skeleton(x) for x in ['ห้างหุ้นส่วนจำกัด', 'ห้างหุ้นส่วนสามัญ', 'บริษัท', 'บจก.', 'หจก.', 'บมจ.', 'ร้าน']]
_SUFFIXES = [skeleton(x) for x in ['จำกัด(มหาชน)', 'จำกัด']]
_PERSON = [skeleton(x) for x in ['นาย', 'นางสาว', 'นาง']]


def company_core(name) -> str:
    """'บริษัท รีไซเคิลไทย จำกัด' / 'บจก. รีไซเคิลไทย' -> skeleton of 'รีไซเคิลไทย'"""
    s = skeleton(name)
    for p in _PREFIXES:
        if s.startswith(p):
            s = s[len(p):]
            break
    for x in _SUFFIXES:
        if s.endswith(x):
            s = s[:-len(x)]
            break
    return s


def is_person(name) -> bool:
    return any(skeleton(name).startswith(p) for p in _PERSON)


def name_match(a, b):
    """PASS = same name, WARN = same company written differently / very similar, FAIL = different"""
    if not a or not b:
        return 'FAIL'
    if skeleton(a) == skeleton(b):
        return 'PASS'
    ca, cb = company_core(a), company_core(b)
    if ca and ca == cb:
        return 'WARN'
    if fuzz.partial_ratio(ca, cb) >= FUZZY_THRESHOLD and min(len(ca), len(cb)) >= 4:
        return 'WARN'
    return 'FAIL'


def show(v):
    """Display value for reasons: master-data spelling for known names, comma format for money."""
    if v in (None, ''):
        return '(ว่าง)'
    if isinstance(v, float):
        return f'{v:,.2f}'
    return str(canonical(v))


def to_date(s):
    try:
        y, m, d = (int(x) for x in str(s)[:10].split('-'))
        return date(y, m, d)
    except (TypeError, ValueError):
        return None


def money_eq(a, b):
    return a is not None and b is not None and abs(float(a) - float(b)) <= MONEY_TOLERANCE


# ----------------------------------------------------------------- checks
def _r(cid, status, detail=''):
    return {'id': cid, 'name': CHECKS[cid], 'status': status, 'detail': detail}


def check_1(d):
    missing = [DOC_NAMES[t] for t in DOC_TYPES if t not in d]
    return _r(1, 'FAIL', 'ไม่มี ' + ', '.join(missing)) if missing else _r(1, 'PASS')


def check_2(d):
    m = d.get('memo')
    if not m:
        return _r(2, 'SKIP', 'ไม่มี Memo')
    status_ok = skeleton(m.get('approval_status')) == skeleton('อนุมัติ')
    if status_ok and m.get('approver_name') and m.get('approve_date'):
        return _r(2, 'PASS')
    return _r(2, 'FAIL', f"ผลการพิจารณา = {show(m.get('approval_status'))}, ผู้อนุมัติ = {show(m.get('approver_name'))}, "
                         f"วันที่อนุมัติ = {show(m.get('approve_date'))}")


def check_3(d):
    m = d.get('memo')
    if not m:
        return _r(3, 'SKIP', 'ไม่มี Memo')
    memo_no, bad = m.get('memo_no'), []
    if 'gate_pass' in d and d['gate_pass'].get('memo_ref') != memo_no:
        bad.append(f"ใบขนอ้างอิง {show(d['gate_pass'].get('memo_ref'))}")
    if 'invoice_request' in d and d['invoice_request'].get('memo_ref') != memo_no:
        bad.append(f"ฟอร์มขอ Invoice อ้างอิง {show(d['invoice_request'].get('memo_ref'))}")
    note = (d.get('bank_slip') or {}).get('memo_note') or ''
    refs = re.findall(r'MEMO-[A-Z]+-\d{4}-\d{2}-\d{3}', note)
    if refs and memo_no not in refs:
        bad.append(f'สลิปบันทึกช่วยจำอ้างอิง {refs[0]}')
    return _r(3, 'FAIL', f'Memo คือ {memo_no} แต่ ' + '; '.join(bad)) if bad else _r(3, 'PASS')


def check_4(d):
    m = d.get('memo')
    if not m:
        return _r(4, 'SKIP', 'ไม่มี Memo')
    vendor, worst, notes = m.get('vendor_name'), 'PASS', []
    others = [('gate_pass', 'vendor_name'), ('invoice_request', 'customer_name')]
    for doc, field in others:
        if doc in d:
            res = name_match(vendor, d[doc].get(field))
            if res != 'PASS':
                notes.append(f'{DOC_NAMES[doc]}: {show(d[doc].get(field))}')
                worst = 'FAIL' if 'FAIL' in (worst, res) else 'WARN'
    return _r(4, worst, (f'Memo: {show(vendor)} แต่ ' + '; '.join(notes)) if notes else '')


def check_5(d):
    m, inv = d.get('memo'), d.get('invoice_request')
    if not m or not inv:
        return _r(5, 'SKIP', 'ไม่มี Memo หรือฟอร์มขอ Invoice')
    a, b = m.get('vendor_tax_id'), inv.get('customer_tax_id')
    return _r(5, 'PASS') if a and a == b else _r(5, 'FAIL', f'Memo: {show(a)} / ฟอร์มขอ Invoice: {show(b)}')


def check_6(d):
    m = d.get('memo')
    if not m:
        return _r(6, 'SKIP', 'ไม่มี Memo')
    wh, bad = m.get('warehouse_name'), []
    for doc in ['gate_pass', 'invoice_request']:
        if doc in d and skeleton(d[doc].get('warehouse_name')) != skeleton(wh):
            bad.append(f"{DOC_NAMES[doc]}: {show(d[doc].get('warehouse_name'))}")
    return _r(6, 'FAIL', f'Memo: {show(wh)} แต่ ' + '; '.join(bad)) if bad else _r(6, 'PASS')


def _compare_items(memo_items, other_items, with_price):
    a = {it['asset_code']: it for it in memo_items or []}
    b = {it['asset_code']: it for it in other_items or []}
    diffs = []
    for code in sorted(set(a) | set(b)):
        if code not in b:
            diffs.append(f'{code} ไม่มีในเอกสาร')
        elif code not in a:
            diffs.append(f'{code} ไม่มีใน Memo')
        else:
            if a[code]['quantity'] != b[code]['quantity']:
                diffs.append(f"{code} จำนวน Memo {a[code]['quantity']:g} / เอกสาร {b[code]['quantity']:g}")
            if with_price and not money_eq(a[code].get('unit_price'), b[code].get('unit_price')):
                diffs.append(f"{code} ราคา Memo {a[code].get('unit_price')} / เอกสาร {b[code].get('unit_price')}")
    if not a:
        diffs.append('อ่านรายการใน Memo ไม่ได้')
    return diffs


def check_7(d):
    if 'memo' not in d or 'gate_pass' not in d:
        return _r(7, 'SKIP', 'ไม่มี Memo หรือใบขน')
    diffs = _compare_items(d['memo'].get('items'), d['gate_pass'].get('items'), with_price=False)
    return _r(7, 'FAIL', '; '.join(diffs)) if diffs else _r(7, 'PASS')


def check_8(d):
    if 'memo' not in d or 'invoice_request' not in d:
        return _r(8, 'SKIP', 'ไม่มี Memo หรือฟอร์มขอ Invoice')
    diffs = _compare_items(d['memo'].get('items'), d['invoice_request'].get('items'), with_price=True)
    return _r(8, 'FAIL', '; '.join(diffs)) if diffs else _r(8, 'PASS')


def check_9(d):
    if 'memo' not in d or 'invoice_request' not in d:
        return _r(9, 'SKIP', 'ไม่มี Memo หรือฟอร์มขอ Invoice')
    a, b = d['memo'].get('total'), d['invoice_request'].get('total')
    return _r(9, 'PASS') if money_eq(a, b) else _r(9, 'FAIL', f'Memo {show(a)} / ฟอร์มขอ Invoice {show(b)}')


def check_10(d):
    if 'bank_slip' not in d or 'invoice_request' not in d:
        return _r(10, 'SKIP', 'ไม่มีสลิปหรือฟอร์มขอ Invoice')
    a, b = d['bank_slip'].get('amount'), d['invoice_request'].get('total')
    if money_eq(a, b):
        return _r(10, 'PASS')
    diff = f' (ต่าง {float(b) - float(a):,.2f} บาท)' if a is not None and b is not None else ''
    return _r(10, 'FAIL', f'สลิป {show(a)} / ยอดที่ต้องชำระ {show(b)}{diff}')


def check_11(d):
    if 'bank_slip' not in d or 'memo' not in d:
        return _r(11, 'SKIP', 'ไม่มีสลิปหรือ Memo')
    payer, vendor = d['bank_slip'].get('payer_name'), d['memo'].get('vendor_name')
    res = name_match(payer, vendor)
    if res == 'PASS':
        return _r(11, 'PASS')
    if res == 'WARN':
        return _r(11, 'WARN', f'ผู้โอน "{show(payer)}" เป็นชื่อย่อ/ชื่อใกล้เคียงของ "{show(vendor)}" ต้องให้คนยืนยัน')
    if is_person(payer):
        return _r(11, 'WARN', f'ผู้โอนเป็นบุคคล "{show(payer)}" โอนแทน "{show(vendor)}" ต้องให้คนยืนยัน')
    return _r(11, 'FAIL', f'ผู้โอน "{show(payer)}" ไม่ใช่ "{show(vendor)}"')


def check_12(d):
    steps = [
        ('อนุมัติ', (d.get('memo') or {}).get('approve_date')),
        ('โอนเงิน', (d.get('bank_slip') or {}).get('transaction_datetime')),
        ('ขนของออก', (d.get('gate_pass') or {}).get('ship_date')),
        ('ขอออก Invoice', (d.get('invoice_request') or {}).get('request_date')),
    ]
    known = [(n, to_date(v)) for n, v in steps if to_date(v)]
    if len(known) < 2:
        return _r(12, 'SKIP', 'วันที่ไม่พอให้ตรวจ')
    bad = [f'{n1} {v1:%d/%m/%Y} ช้ากว่า {n2} {v2:%d/%m/%Y}'
           for (n1, v1), (n2, v2) in zip(known, known[1:]) if v1 > v2]
    return _r(12, 'FAIL', '; '.join(bad)) if bad else _r(12, 'PASS')


ALL_CHECKS = [check_1, check_2, check_3, check_4, check_5, check_6,
              check_7, check_8, check_9, check_10, check_11, check_12]


def evaluate_case(docs: dict) -> dict:
    checks = [fn(docs) for fn in ALL_CHECKS]
    statuses = {c['status'] for c in checks}
    decision = 'REJECT' if 'FAIL' in statuses else 'CONDITIONAL' if 'WARN' in statuses else 'PASS'
    reasons = [f"ข้อ {c['id']} {c['name']}: {c['detail']}" for c in checks if c['status'] in ('FAIL', 'WARN')]
    return {'decision': decision, 'checks': checks, 'reasons': reasons,
            'failed_checks': [c['id'] for c in checks if c['status'] == 'FAIL'],
            'warn_checks': [c['id'] for c in checks if c['status'] == 'WARN']}
