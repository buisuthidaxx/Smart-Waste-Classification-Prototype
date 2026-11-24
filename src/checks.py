"""
C1-C12: written rules applied to what the AI read. Each check returns PASS / WARN / FAIL / SKIP + a Thai reason.
Decision: any FAIL -> REJECT, else any WARN -> CONDITIONAL, else PASS.
The AI never decides the class by itself; it only reads and answers the judgement questions in ai/reader.judge.
"""
import re
from rapidfuzz import fuzz

import settings
from datetime import date

REQUIRED = {
    'memo': 'Memo ขออนุมัติขาย', 'sale_photo': 'ภาพการขาย', 'gate_pass': 'ใบขออนุญาตนำของออก',
    'ko2': 'ใบ กอ.2', 'weight_report': 'ใบชั่งน้ำหนัก', 'transfer_slip': 'หลักฐานการโอนเงิน',
    'invoice_request': 'แบบฟอร์มขอออกใบแจ้งหนี้',
}
CHECK_NAMES = {
    'C1': 'เอกสารบังคับครบ', 'C2': 'Memo ได้รับอนุมัติ', 'C3': 'เลขที่ memo ตรงกัน', 'C4': 'ยอดเงินตรงกัน',
    'C5': 'น้ำหนักตรงกัน', 'C6': 'ผู้ซื้อรายเดียวกัน', 'C7': 'รายการวัสดุตรงกัน', 'C8': 'ภาพการขายตรงกับรายการ',
    'C9': 'ลำดับวันที่ถูกต้อง', 'C10': 'ยอดสะสมไม่เกิน memo', 'C11': 'สลิปไม่ถูกใช้ซ้ำ', 'C12': 'อ่านข้อมูลสำคัญได้ครบ',
}
MONEY_TOL = 1.0          # baht
WEIGHT_TOL = 0.005       # 0.5 %


def _r(cid, status, detail=''):
    return {'id': cid, 'name': CHECK_NAMES[cid], 'status': status, 'detail': detail}


def _date(s):
    try:
        y, m, d = (int(x) for x in str(s)[:10].split('-'))
        return date(y, m, d) if 2000 < y < 2100 else None
    except (TypeError, ValueError):
        return None


def _dedupe(items, key):
    seen, out = set(), []
    for x in items:
        k = key(x)
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


_CO = re.compile(r'บริษัท|บจก\.?|จำกัด|\(มหาชน\)|มหาชน|ห้างหุ้นส่วน|หจก\.?|co\.?|ltd\.?|limited|company|public|[\s.,()]', re.I)


def buyer_names(d):
    """Buyer name written on each document (payer on the slip included)."""
    src = [('invoice_request', 'customer_name'), ('payment_voucher', 'issuer_name'), ('transfer_slip', 'payer_name'),
           ('contract', 'buyer_name'), ('gate_pass', 'company_name')]
    if not d.get('payment_voucher'):
        src.append(('goods_receipt', 'issuer_name'))
    return sorted({n for t, f in src for x in d.get(t, []) if (n := (x.get(f) or '').strip()) and not is_seller(n)})


def is_seller(name):
    low = re.sub(r'\s', '', name.lower())
    return any(re.sub(r'\s', '', k.lower()) in low for k in settings.SELLER_NAMES)


def _same_asset(a, b):
    nums = lambda t: set(re.findall(r'\d{9,}', str(t or '').replace('-', '')))
    return bool(nums(a) & nums(b)) or fuzz.partial_ratio(str(a or '').lower(), str(b or '').lower()) >= 70


def name_similarity(names):
    """Lowest pairwise similarity (0-100) after removing company words; scan typos still score high."""
    core = sorted({k for n in names if len(k := _CO.sub('', n).lower()) >= 6})   # short codes like 'STKSB' say nothing
    if len(core) < 2:
        return 100.0
    # every name must closely match at least one other name (OCR typos differ between copies, so a chain is fine)
    return min(max(fuzz.ratio(a, b) for b in core if b != a) for a in core)


def norm_memo(s):
    return re.sub(r'[^A-Z0-9]', '', str(s or '').upper())


def _first(docs, t, f):
    return next((x.get(f) for x in docs.get(t, []) if x.get(f) not in (None, '')), None)


def _money(v):
    return f'{v:,.2f}'


def run_checks(read, judgement, history=None, case_key=''):
    """history = {'slip_refs': {ref: case_key}, 'memo_sold': {memo: subtotal so far}} from earlier approved rounds."""
    history = history or {'slip_refs': {}, 'memo_sold': {}}
    d, out = dict(read['docs']), []
    # the same slip / weight ticket often appears twice (its own file + copied into the photo deck): count it once
    d['transfer_slip'] = _dedupe(d.get('transfer_slip', []),
                                 lambda s: re.sub(r'\D', '', str(s.get('reference_no') or '')) or (s.get('amount_thb'), s.get('transfer_date')))
    d['weight_report'] = _dedupe(d.get('weight_report', []), lambda w: (w.get('vehicle_plate'), w.get('net_weight_kg')))

    # C1 required documents
    missing = [name for t, name in REQUIRED.items() if not d.get(t)]
    pv, gr = d.get('payment_voucher'), d.get('goods_receipt')
    if missing:
        out.append(_r('C1', 'FAIL', 'ไม่พบ: ' + ', '.join(missing)))
    elif not pv and gr:
        out.append(_r('C1', 'WARN', 'ไม่พบใบจ่ายเงิน แต่มีใบรับสินค้าแทน ให้บัญชีพิจารณา'))
    elif not pv:
        out.append(_r('C1', 'FAIL', 'ไม่พบ: ใบจ่ายเงิน'))
    else:
        out.append(_r('C1', 'PASS'))

    # pick the main memo (the one the request refers to, else the latest); an older memo about the same
    # asset is often attached as background and is fine, an unrelated memo is not
    memos = d.get('memo', [])
    ref = _first(d, 'invoice_request', 'memo_ref')
    if ref and not re.search(r'\d', str(ref)):
        ref = None
    if len(memos) > 1:
        memos = sorted(memos, key=lambda m: (bool(ref) and norm_memo(m.get('memo_no')) == norm_memo(ref),
                                             str(m.get('approve_date') or m.get('memo_date') or '')), reverse=True)
        d['memo'] = memos
    # C2 memo approved
    if not memos:
        out.append(_r('C2', 'SKIP', 'ไม่มี memo'))
    elif memos[0].get('approved') and memos[0].get('approve_date'):
        out.append(_r('C2', 'PASS', f"อนุมัติโดย {memos[0].get('approver_name') or '-'} วันที่ {memos[0].get('approve_date')}"))
    elif memos[0].get('approved'):
        out.append(_r('C2', 'WARN', 'AI เห็นว่าอนุมัติ แต่ไม่พบวันที่อนุมัติ ให้บัญชีเปิดดูหน้าลงนาม'))
    else:
        out.append(_r('C2', 'FAIL', 'ไม่พบเครื่องหมายอนุมัติหรือลายเซ็นผู้อนุมัติใน memo'))

    # C3 memo number
    memo_nos = {norm_memo(m.get('memo_no')): m.get('memo_no') for m in memos if m.get('memo_no')}
    main_no = memos[0].get('memo_no') if memos else None
    unrelated = [m.get('memo_no') for m in memos[1:] if m.get('memo_no') and norm_memo(m.get('memo_no')) != norm_memo(main_no)
                 and not _same_asset(m.get('items'), memos[0].get('items'))]
    related = [m.get('memo_no') for m in memos[1:] if m.get('memo_no') and m.get('memo_no') not in unrelated
               and norm_memo(m.get('memo_no')) != norm_memo(main_no)]
    if ref and main_no and norm_memo(ref) != norm_memo(main_no):
        out.append(_r('C3', 'FAIL', f'แบบฟอร์มขอออกใบแจ้งหนี้อ้างอิง {ref} แต่ memo คือ {main_no}'))
    elif unrelated:
        out.append(_r('C3', 'FAIL', f'memo หลัก {main_no} แต่มี memo เรื่องอื่นปนมา: ' + ', '.join(unrelated)))
    elif not memo_nos:
        out.append(_r('C3', 'SKIP', 'อ่านเลขที่ memo ไม่ได้'))
    else:
        out.append(_r('C3', 'PASS', f'memo ที่แนบประกอบ (ทรัพย์สินเดียวกัน): {", ".join(related)}' if related else ''))
    memo_key = norm_memo(main_no) if main_no else ''

    # C4 money
    inv_total = _first(d, 'invoice_request', 'total_thb')
    inv_sub, inv_vat = _first(d, 'invoice_request', 'subtotal_thb'), _first(d, 'invoice_request', 'vat_thb')
    pv_total = _first(d, 'payment_voucher', 'total_thb') or _first(d, 'goods_receipt', 'total_thb')
    slips = [s['amount_thb'] for s in d.get('transfer_slip', []) if s.get('amount_thb')]
    problems = []
    if inv_total is not None and pv_total is not None and abs(inv_total - pv_total) > MONEY_TOL:
        problems.append(f'ยอดขอออกใบแจ้งหนี้ {_money(inv_total)} ≠ ใบจ่ายเงิน/ใบรับสินค้า {_money(pv_total)}')
    if inv_total is not None and slips and abs(inv_total - sum(slips)) > MONEY_TOL:
        diff = sum(slips) - inv_total
        problems.append(f'ยอดโอนรวม {_money(sum(slips))} ≠ ยอดขอออกใบแจ้งหนี้ {_money(inv_total)} '
                        f'({"โอนเกิน" if diff > 0 else "โอนขาด"} {_money(abs(diff))})')
    net = _first(d, 'invoice_request', 'net_received_thb')
    if inv_total is not None and net is not None:
        expect = inv_total - (_first(d, 'invoice_request', 'wht_thb') or 0)
        if abs(net - expect) > MONEY_TOL:
            problems.append(f'ช่องจำนวนเงินที่ได้รับ {_money(net)} ≠ ยอดรวม VAT หัก WHT {_money(expect)}')
    if inv_sub is not None and inv_vat is not None and abs(inv_sub * 0.07 - inv_vat) > MONEY_TOL:
        problems.append(f'VAT {_money(inv_vat)} ไม่เท่ากับ 7% ของ {_money(inv_sub)}')
    if inv_sub is not None and inv_vat is not None and inv_total is not None and abs(inv_sub + inv_vat - inv_total) > MONEY_TOL:
        problems.append(f'ยอดก่อน VAT + VAT ≠ ยอดรวมในแบบฟอร์มขอออกใบแจ้งหนี้')
    if inv_total is None:
        out.append(_r('C4', 'SKIP', 'อ่านยอดรวมในแบบฟอร์มขอออกใบแจ้งหนี้ไม่ได้'))
    else:
        out.append(_r('C4', 'FAIL', '; '.join(problems)) if problems else _r('C4', 'PASS'))

    # C5 weight
    weights = [w['net_weight_kg'] for w in d.get('weight_report', []) if w.get('net_weight_kg')]
    qty, unit = _first(d, 'invoice_request', 'total_quantity'), str(_first(d, 'invoice_request', 'quantity_unit') or '').upper()
    if not weights or qty is None or not any(u in unit for u in ('KG', 'กก', 'กิโล')):
        out.append(_r('C5', 'SKIP', 'ไม่มีข้อมูลน้ำหนักให้เทียบ'))
    elif abs(sum(weights) - qty) > max(1.0, qty * WEIGHT_TOL):
        out.append(_r('C5', 'FAIL', f'น้ำหนักจากใบชั่งรวม {sum(weights):,.0f} กก. ≠ ปริมาณในแบบฟอร์ม {qty:,.0f} กก.'))
    else:
        out.append(_r('C5', 'PASS'))

    # C6-C8 judgement read by the AI, turned into PASS/WARN/FAIL by fixed mapping
    j = judgement or {}
    # C6: rule first (fuzzy name match tolerates OCR typos), AI judgement only decides the unclear cases
    names = buyer_names(d)
    sim = name_similarity(names)
    if sim >= 70:
        c6 = ('PASS', f'ชื่อผู้ซื้อทุกเอกสารใกล้เคียงกัน (คล้าย {sim:.0f}%): ' + ' / '.join(names))
    else:
        ai = j.get('buyer_same')
        st = {'same': 'PASS', 'other_payer': 'WARN', 'unknown': 'WARN'}.get(ai, 'FAIL' if sim < 50 else 'WARN')
        c6 = (st, f'ชื่อคล้ายกันต่ำสุด {sim:.0f}% | AI: {j.get("buyer_reason", "")}')
    out.append(_r('C6', *c6))
    m7 = {'same': 'PASS', 'variant': 'PASS', 'different': 'FAIL', 'unknown': 'WARN'}
    out.append(_r('C7', m7.get(j.get('items_same'), 'WARN'), j.get('items_reason', '')))
    m8 = {'match': 'PASS', 'partly': 'WARN', 'no': 'FAIL', 'unknown': 'WARN'}
    out.append(_r('C8', m8.get(j.get('photos_match'), 'WARN') if d.get('sale_photo') else 'SKIP', j.get('photos_reason', '')))

    # C9 date order: approval <= payment / weighing / gate pass <= invoice request
    appr = _date(_first(d, 'memo', 'approve_date'))
    mids = [(n, _date(x.get(f))) for t, f, n in [('transfer_slip', 'transfer_date', 'โอนเงิน'),
                                                  ('weight_report', 'weigh_date', 'ชั่งน้ำหนัก'),
                                                  ('gate_pass', 'pass_date', 'นำของออก')] for x in d.get(t, [])]
    mids = [(n, v) for n, v in mids if v]
    req = _date(_first(d, 'invoice_request', 'request_date'))
    odd = [f'{n} {v:%d/%m/%Y}' for n, v in mids if appr and abs((v - appr).days) > 365]
    mids = [(n, v) for n, v in mids if not (appr and abs((v - appr).days) > 365)]
    bad = [f'{n} {v:%d/%m/%Y} ก่อนวันอนุมัติ memo {appr:%d/%m/%Y}' for n, v in mids if appr and v < appr]
    bad += [f'ขอออกใบแจ้งหนี้ {req:%d/%m/%Y} ก่อน{n} {v:%d/%m/%Y}' for n, v in mids if req and v > req]
    if bad:
        out.append(_r('C9', 'FAIL', '; '.join(sorted(set(bad)))))
    elif odd:
        out.append(_r('C9', 'WARN', 'วันที่ห่างจากวันอนุมัติเกิน 1 ปี น่าจะอ่านปีผิด ให้บัญชีดู: ' + ', '.join(odd)))
    else:
        out.append(_r('C9', 'PASS' if (appr or req) else 'SKIP'))

    # C10 cumulative sales vs memo approval
    approved_total = _first(d, 'memo', 'approved_total_thb')
    sold_before = sum(v for k, v in history['memo_sold'].get(memo_key, {}).items() if k != case_key)
    if approved_total and inv_sub is not None and sold_before + inv_sub > approved_total + MONEY_TOL:
        out.append(_r('C10', 'FAIL', f'ยอดขายสะสม {_money(sold_before + inv_sub)} เกินมูลค่าที่ memo อนุมัติ {_money(approved_total)}'))
    else:
        out.append(_r('C10', 'PASS' if approved_total else 'SKIP',
                      '' if approved_total else 'memo ไม่ระบุมูลค่าที่อนุมัติ'))

    # C11 slip reused from another sale round
    refs = [s.get('reference_no') for s in d.get('transfer_slip', []) if s.get('reference_no')]
    reused = [f'{r} (เคยใช้ใน {history["slip_refs"][r]})' for r in refs
              if r in history['slip_refs'] and history['slip_refs'][r] != case_key]
    out.append(_r('C11', 'FAIL', 'สลิปเลขอ้างอิงซ้ำ: ' + ', '.join(reused)) if reused else _r('C11', 'PASS' if refs else 'SKIP'))

    # C12 key fields readable
    unread = [n for n, v in [('เลขที่ memo', memo_nos), ('ยอดรวมในแบบฟอร์มขอออกใบแจ้งหนี้', inv_total),
                             ('ยอดในสลิป', slips)] if not v and not missing]
    out.append(_r('C12', 'WARN', 'อ่านไม่ได้: ' + ', '.join(unread)) if unread else _r('C12', 'PASS'))

    statuses = {c['status'] for c in out}
    decision = 'REJECT' if 'FAIL' in statuses else 'CONDITIONAL' if 'WARN' in statuses else 'PASS'
    alerts = [f'พบข้อความที่พยายามสั่ง AI ใน {", ".join(read.get("injection_pages", []))} '
              f'(ระบบไม่ทำตาม ให้บัญชีตรวจ)'] if read.get('injection_pages') else []
    if d.get('tax_invoice'):
        alerts.append('พบใบกำกับภาษีที่ออกแล้วในชุดเอกสาร ตรวจว่าไม่ได้ออกซ้ำ')
    return {'decision': decision, 'checks': out, 'alerts': alerts, 'memo_key': memo_key,
            'subtotal': inv_sub, 'slip_refs': refs}


def remember(history, case_key, result):
    """After a case is approved, add it to history (slip refs + cumulative sales per memo)."""
    for r in result['slip_refs']:
        history['slip_refs'].setdefault(r, case_key)
    if result['memo_key'] and result['subtotal']:
        history['memo_sold'].setdefault(result['memo_key'], {})[case_key] = result['subtotal']
