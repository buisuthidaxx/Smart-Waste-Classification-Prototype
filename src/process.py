"""
Run one uploaded case: Haiku reads every page -> judgement -> rules C1-C12 -> route.
Routing (settings.ROUTING): PASS / CONDITIONAL -> accounting queue, REJECT -> back to the requester.
The AI never sets the final status; the accountant does.
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import settings  # noqa: E402
import store2  # noqa: E402
from ai import haiku  # noqa: E402
from ai.pages import case_pages  # noqa: E402
from ai.reader import judge, read_case  # noqa: E402
from checks import run_checks  # noqa: E402


def run(case_id):
    folder = store2.UPLOADS / case_id
    t0 = time.perf_counter()
    before = haiku.usage_snapshot()
    try:
        pages, skipped = case_pages(folder)
        read = read_case(pages)
        j = judge(read, read.pop('_photo_pages'))
        res = run_checks(read, j, store2.history(exclude_case=case_id), case_key=case_id)
    except Exception as e:                      # keep the case visible instead of losing it
        store2.update(case_id, status='ERROR', result_json={'error': str(e)})
        store2.log(case_id, 'system', 'ai_error', str(e))
        raise
    after = haiku.usage_snapshot()
    usd = after['usd'] - before['usd']
    res['judgement'] = j
    res['skipped_files'] = skipped
    route = settings.ROUTING[res['decision']][0]
    memo = (read['docs'].get('memo') or [{}])[0]
    inv = (read['docs'].get('invoice_request') or [{}])[0]
    store2.update(case_id, status='QUEUE' if route == 'accounting_queue' else 'RETURNED',
                  ai_decision=res['decision'], memo_key=res['memo_key'], memo_no=memo.get('memo_no'),
                  subtotal=inv.get('subtotal_thb'), total=inv.get('total_thb'),
                  result_json=res, read_json=read, invoice_json=prefill_invoice(read, res),
                  ai_cost_thb=round(usd * settings.USD_THB, 2), ai_seconds=round(time.perf_counter() - t0, 1),
                  pages=len(pages))
    store2.log(case_id, 'system', 'ai_checked',
               f"{res['decision']} | " + ';'.join(c['id'] for c in res['checks'] if c['status'] in ('FAIL', 'WARN')))
    return res


def prefill_invoice(read, res):
    """Draft of the invoice data; accounting edits it before anything is sent."""
    d = read['docs']
    inv = (d.get('invoice_request') or [{}])[0]
    pv = (d.get('payment_voucher') or d.get('goods_receipt') or [{}])[0]     # the buyer's own letterhead
    memo = (d.get('memo') or [{}])[0]
    slips = d.get('transfer_slip', [])
    weights = {(w.get('vehicle_plate'), w.get('net_weight_kg')): w.get('net_weight_kg') or 0
               for w in d.get('weight_report', [])}
    return {
        'memo_no': memo.get('memo_no') or inv.get('memo_ref') or '',
        'sale_date': inv.get('request_date') or '',
        'customer_name': inv.get('customer_name') or '',
        'customer_tax_id': inv.get('customer_tax_id') or pv.get('issuer_tax_id') or '',
        'customer_address': inv.get('customer_address') or pv.get('issuer_address') or '',
        'customer_branch': 'สำนักงานใหญ่',
        'items': inv.get('items') or memo.get('items') or '',
        'quantity': inv.get('total_quantity') or 0.0,
        'unit': inv.get('quantity_unit') or '',
        'weight_kg': float(sum(weights.values())),
        'subtotal': inv.get('subtotal_thb') or 0.0,
        'vat': inv.get('vat_thb') or 0.0,
        'total': inv.get('total_thb') or 0.0,
        'payment_ref': ', '.join(dict.fromkeys(str(s.get('reference_no')) for s in slips if s.get('reference_no'))),
        'warehouse': '',
    }


def documents_found(read):
    """[(doc_type, file, [pages])] for the e-mail and the review screen."""
    out = {}
    for p in read['pages']:
        if p['label'] in ('other', 'blank'):
            continue
        out.setdefault((p['label'], p['file']), []).append(p['page_no'])
    return [(t, f, pg) for (t, f), pg in out.items()]
