"""
Step 3 evaluation: run the free extractor on every test-case PDF and compare with the answer key.

usage:  python src/evaluate_step3.py <test_cases_dir> <output_dir>
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from extractor import extract_document, skeleton  # noqa: E402

TYPE_FROM_NAME = {'01_Memo': 'memo', '02_Slip': 'bank_slip', '03_GatePass': 'gate_pass',
                  '04_InvoiceRequest': 'invoice_request'}

# (ground-truth column, doc type, field, compare kind)
FIELDS = [
    ('memo_no', 'memo', 'memo_no', 'text'),
    ('memo_date', 'memo', 'memo_date', 'date'),
    ('memo_warehouse', 'memo', 'warehouse_name', 'text'),
    ('memo_vendor', 'memo', 'vendor_name', 'text'),
    ('memo_vendor_tax', 'memo', 'vendor_tax_id', 'text'),
    ('memo_status', 'memo', 'approval_status', 'text'),
    ('memo_approver', 'memo', 'approver_name', 'text'),
    ('memo_approve_date', 'memo', 'approve_date', 'date'),
    ('memo_subtotal', 'memo', 'subtotal', 'num'),
    ('memo_vat', 'memo', 'vat', 'num'),
    ('memo_total', 'memo', 'total', 'num'),
    ('slip_datetime', 'bank_slip', 'transaction_datetime', 'datetime'),
    ('slip_payer', 'bank_slip', 'payer_name', 'text'),
    ('slip_amount', 'bank_slip', 'amount', 'num'),
    ('slip_ref', 'bank_slip', 'reference_no', 'text'),
    ('gp_no', 'gate_pass', 'gate_pass_no', 'text'),
    ('gp_date', 'gate_pass', 'ship_date', 'date'),
    ('gp_memo_ref', 'gate_pass', 'memo_ref', 'text'),
    ('gp_warehouse', 'gate_pass', 'warehouse_name', 'text'),
    ('gp_total_qty', 'gate_pass', 'total_qty', 'num'),
    ('inv_req_no', 'invoice_request', 'request_no', 'text'),
    ('inv_req_date', 'invoice_request', 'request_date', 'date'),
    ('inv_memo_ref', 'invoice_request', 'memo_ref', 'text'),
    ('inv_customer', 'invoice_request', 'customer_name', 'text'),
    ('inv_tax', 'invoice_request', 'customer_tax_id', 'text'),
    ('inv_total', 'invoice_request', 'total', 'num'),
]


def to_iso(v, with_time=False):
    if not v:
        return ''
    fmt, out = ('%d/%m/%Y %H:%M', '%Y-%m-%dT%H:%M') if with_time else ('%d/%m/%Y', '%Y-%m-%d')
    return datetime.strptime(v, fmt).strftime(out)


def compare(kind, truth, pred):
    """returns (normalized_match, raw_exact_match)"""
    if kind == 'text':
        return skeleton(truth) == skeleton(pred), (truth or '') == (pred or '')
    if kind == 'num':
        try:
            ok = abs(float(truth) - float(pred)) < 0.01
        except (TypeError, ValueError):
            ok = False
        return ok, ok
    if kind == 'date':
        ok = to_iso(truth) == (pred or '')
        return ok, ok
    if kind == 'datetime':
        ok = to_iso(truth, True) == (pred or '')
        return ok, ok
    raise ValueError(kind)


def run(test_dir: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    pdfs = sorted(test_dir.glob('TC-*/*.pdf'))

    records, cases = [], {}
    for pdf in pdfs:
        rec = extract_document(pdf)
        rec['case_id'] = pdf.parent.name
        rec['expected_type'] = next(v for k, v in TYPE_FROM_NAME.items() if k in pdf.name)
        records.append(rec)
        if rec['doc_type'] in TYPE_FROM_NAME.values():
            cases.setdefault(rec['case_id'], {})[rec['doc_type']] = rec['fields']

    cls = pd.DataFrame([{'case_id': r['case_id'], 'file': r['file'], 'expected': r['expected_type'],
                         'predicted': r['doc_type'], 'score': r['score']} for r in records])
    cls['correct'] = cls.expected == cls.predicted

    gt = pd.read_csv(test_dir / 'ground_truth_fields.csv', dtype=str, encoding='utf-8-sig').fillna('')
    rows = []
    for _, g in gt.iterrows():
        for col, doc, field, kind in FIELDS:
            if doc == 'bank_slip' and g.slip_present != 'True':
                continue
            if doc == 'gate_pass' and g.gp_present != 'True':
                continue
            pred = cases.get(g.case_id, {}).get(doc, {}).get(field)
            norm_ok, raw_ok = compare(kind, g[col], pred)
            rows.append({'case_id': g.case_id, 'field': col, 'kind': kind, 'truth': g[col],
                         'predicted': pred, 'correct': norm_ok, 'raw_exact': raw_ok})
    fx = pd.DataFrame(rows)

    by_field = (fx.groupby('field', sort=False)
                  .agg(accuracy=('correct', 'mean'), raw_exact=('raw_exact', 'mean'), n=('correct', 'size')))
    thai = fx[fx.kind == 'text']
    summary = {
        'method': 'pdfplumber + rules (free)',
        'files': len(records),
        'classification_accuracy': round(float(cls.correct.mean()), 4),
        'field_extraction_accuracy': round(float(fx.correct.mean()), 4),
        'text_fields_raw_exact': round(float(thai.raw_exact.mean()), 4),
        'text_fields_normalized': round(float(thai.correct.mean()), 4),
        'values_checked': int(len(fx)),
        'values_wrong': int((~fx.correct).sum()),
    }

    (out_dir / 'cases_extracted.json').write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding='utf-8')
    cls.to_csv(out_dir / 'eval_classification.csv', index=False, encoding='utf-8-sig')
    fx.to_csv(out_dir / 'eval_fields.csv', index=False, encoding='utf-8-sig')
    by_field.to_csv(out_dir / 'eval_by_field.csv', encoding='utf-8-sig')
    (out_dir / 'eval_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'summary': summary, 'cls': cls, 'fx': fx, 'by_field': by_field}


if __name__ == '__main__':
    res = run(Path(sys.argv[1]), Path(sys.argv[2]))
    print(json.dumps(res['summary'], ensure_ascii=False, indent=2))
    print(res['by_field'].to_string())
    wrong = res['fx'][~res['fx'].correct]
    print(f'\n--- wrong values: {len(wrong)}')
    print(wrong.head(40).to_string())
    bad = res['cls'][~res['cls'].correct]
    print(f'\n--- misclassified: {len(bad)}')
    print(bad.to_string())
