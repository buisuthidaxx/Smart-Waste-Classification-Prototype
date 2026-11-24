"""
Score every model in outputs/model_compare/results/ against the page labels.

Uses labels_final.csv if the person has checked the labels, otherwise labels_draft.csv.
A page that holds two documents counts as correct if the model names either one.

usage: python src/compare/score.py
"""
import json
from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parents[2] / 'outputs' / 'model_compare'
REQUIRED = ['memo', 'sale_photo', 'gate_pass', 'ko2', 'weight_report', 'payment_voucher', 'transfer_slip',
            'invoice_request']
CASES_PER_MONTH = 100        # assumption for monthly cost
PAGES_PER_CASE = 20          # assumption for cost per case
USD_THB = 35


def main():
    lab_file = OUT / 'labels_final.csv' if (OUT / 'labels_final.csv').exists() else OUT / 'labels_draft.csv'
    labels = pd.read_csv(lab_file, encoding='utf-8-sig').fillna('')
    rows, per_page = [], []
    for f in sorted((OUT / 'results').glob('*.jsonl')):
        res = pd.DataFrame([json.loads(l) for l in f.read_text(encoding='utf-8').splitlines() if l.strip()])
        df = labels.merge(res, on='page_id', how='inner', suffixes=('', '_pred'))
        if df.empty:
            continue
        df['correct'] = (df.label_pred == df.label) | ((df.second_label != '') & (df.label_pred == df.second_label))
        req = df[df.label.isin(REQUIRED)]
        # case-level: for each case, did the model find every required type that the labels say is present?
        found = []
        for case, g in df.groupby('case'):
            truth = set(g.label) | set(g.second_label) - {''}
            pred = set(g.label_pred)
            need = truth & set(REQUIRED)
            found.append(len(need & pred) / len(need) if need else 1.0)
        n = len(df)
        cost_page = df.cost.mean()
        rows.append({
            'model': f.stem, 'pages': n,
            'accuracy_all_pages': round(df.correct.mean(), 3),
            'accuracy_required_types': round(req.correct.mean(), 3) if len(req) else None,
            'required_docs_found_per_case': round(sum(found) / len(found), 3),
            'errors': int((df.label_pred == 'ERROR').sum()),
            'sec_per_page': round(df.seconds.mean(), 1),
            'usd_per_page': round(cost_page, 5),
            'thb_per_case(20p)': round(cost_page * PAGES_PER_CASE * USD_THB, 2),
            'thb_per_month(100 cases)': round(cost_page * PAGES_PER_CASE * CASES_PER_MONTH * USD_THB, 0),
        })
        df['model'] = f.stem
        per_page.append(df[['model', 'page_id', 'case', 'file', 'page_no', 'label', 'second_label', 'label_pred', 'correct']])
    summary = pd.DataFrame(rows)
    summary.to_csv(OUT / 'comparison_summary.csv', index=False, encoding='utf-8-sig')
    if per_page:
        pp = pd.concat(per_page)
        pp.to_csv(OUT / 'comparison_per_page.csv', index=False, encoding='utf-8-sig')
        # which types each model confuses
        wrong = pp[~pp.correct].groupby(['model', 'label', 'label_pred']).size().reset_index(name='n')
        wrong.sort_values(['model', 'n'], ascending=[True, False]).to_csv(OUT / 'comparison_confusions.csv',
                                                                          index=False, encoding='utf-8-sig')
    print('labels:', lab_file.name)
    print(summary.to_string(index=False))


if __name__ == '__main__':
    main()
