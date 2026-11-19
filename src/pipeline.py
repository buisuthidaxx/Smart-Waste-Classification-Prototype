"""
End-to-end pipeline for one sale case: PDFs -> extract -> 12 checks -> decision + summary for storage/report.
"""
from datetime import datetime

from extractor import extract_document
from master_data import canonical
from rules import DOC_NAMES, evaluate_case

STATUS_BY_DECISION = {'PASS': 'พร้อมออก Invoice', 'CONDITIONAL': 'รอยืนยัน', 'REJECT': 'ตีกลับแก้ไข'}
STATUS_CONDITIONAL_APPROVED = 'ผ่านแบบมีเงื่อนไข'
REPORTABLE_STATUSES = [STATUS_BY_DECISION['PASS'], STATUS_CONDITIONAL_APPROVED]


def process_files(files):
    """files = list of (file_name, path_or_filelike). Returns dict with docs, result, summary, warnings."""
    docs, sources, warnings = {}, {}, []
    for name, f in files:
        rec = extract_document(f, name=name)
        t = rec['doc_type']
        if t == 'other':
            warnings.append(f'{name}: ไม่รู้จักประเภทเอกสาร (ไม่ได้นำมาตรวจ)')
        elif t in docs:
            warnings.append(f'{name}: เป็น{DOC_NAMES[t]}ซ้ำกับ {sources[t]} (ใช้ไฟล์แรก)')
        else:
            docs[t], sources[t] = rec['fields'], name
    result = evaluate_case(docs)
    return {'docs': docs, 'sources': sources, 'warnings': warnings,
            'result': result, 'summary': summarize(docs, result)}


def items_of(docs):
    """Line items for reporting (prefer the invoice request; fall back to the memo)."""
    src = (docs.get('invoice_request') or {}).get('items') or (docs.get('memo') or {}).get('items') or []
    return [{'description': canonical(it.get('description')), 'asset_code': it.get('asset_code'),
             'quantity': it.get('quantity'), 'unit': canonical(it.get('unit')),
             'unit_price': it.get('unit_price'), 'amount': it.get('amount')} for it in src]


def summarize(docs, result):
    memo = docs.get('memo') or {}
    inv = docs.get('invoice_request') or {}
    date_for_month = inv.get('request_date') or memo.get('memo_date') or ''
    return {
        'case_key': memo.get('memo_no') or inv.get('memo_ref') or f"UNKNOWN-{datetime.now():%Y%m%d%H%M%S}",
        'memo_no': memo.get('memo_no') or inv.get('memo_ref'),
        'request_no': inv.get('request_no'),
        'request_date': inv.get('request_date'),
        'month': date_for_month[:7] or None,
        'warehouse': canonical(memo.get('warehouse_name') or inv.get('warehouse_name')),
        'vendor': canonical(memo.get('vendor_name') or inv.get('customer_name')),
        'subtotal': inv.get('subtotal') if inv.get('subtotal') is not None else memo.get('subtotal'),
        'vat': inv.get('vat') if inv.get('vat') is not None else memo.get('vat'),
        'total': inv.get('total') if inv.get('total') is not None else memo.get('total'),
        'decision': result['decision'],
        'status': STATUS_BY_DECISION[result['decision']],
    }


def email_draft(summary, result):
    """Plain-text email draft (shown on screen; this app does not send email)."""
    s = summary
    money = f"{s['total']:,.2f}" if s.get('total') is not None else '-'
    if result['decision'] == 'REJECT':
        lines = [f"เรื่อง: ตีกลับเอกสารขายเศษซาก {s['memo_no'] or ''}", '',
                 f"เรียน เจ้าหน้าที่{s['warehouse'] or 'คลังสินค้า'}", '',
                 'ฝ่ายบัญชีลูกหนี้ตรวจเอกสารแล้ว พบจุดที่ต้องแก้ไขก่อนออกใบแจ้งหนี้ ดังนี้']
        lines += [f'  - {r}' for r in result['reasons']]
        lines += ['', 'กรุณาแก้ไขและส่งเอกสารชุดใหม่อีกครั้ง', 'ฝ่ายบัญชีลูกหนี้']
    else:
        lines = [f"เรื่อง: เอกสารขายเศษซาก {s['memo_no'] or ''} พร้อมออกใบแจ้งหนี้", '',
                 'เรียน ฝ่ายบัญชีลูกหนี้', '',
                 'ระบบตรวจเอกสารครบ 12 ข้อแล้ว สามารถออกใบแจ้งหนี้ได้',
                 f"  ผู้ซื้อ: {s['vendor'] or '-'}", f"  คลังต้นทาง: {s['warehouse'] or '-'}",
                 f"  เลขที่คำขอ: {s['request_no'] or '-'}", f'  ยอดรวมทั้งสิ้น: {money} บาท']
        if result['decision'] == 'CONDITIONAL':
            lines += ['', 'หมายเหตุ (ผ่านแบบมีเงื่อนไข):'] + [f'  - {r}' for r in result['reasons']]
    return '\n'.join(lines)
