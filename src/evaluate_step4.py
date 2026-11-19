"""
Step 4 evaluation: run the rule engine on every case and compare with answer_key.csv.

usage:  python src/evaluate_step4.py <test_cases_dir> <step3_output_dir> <output_dir>
        (step3_output_dir must contain cases_extracted.json from evaluate_step3.py)
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from rules import evaluate_case  # noqa: E402

LABELS = ['PASS', 'CONDITIONAL', 'REJECT']


def _ids(s):
    return sorted(int(x) for x in str(s).split(';') if x.strip().isdigit())


def run(test_dir: Path, step3_dir: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = json.loads((step3_dir / 'cases_extracted.json').read_text(encoding='utf-8'))
    key = pd.read_csv(test_dir / 'answer_key.csv', dtype=str, encoding='utf-8-sig').fillna('')

    rows, details = [], {}
    for _, k in key.iterrows():
        res = evaluate_case(cases.get(k.case_id, {}))
        details[k.case_id] = res
        predicted_checks = res['failed_checks'] if res['decision'] == 'REJECT' else res['warn_checks']
        rows.append({
            'case_id': k.case_id, 'scenario': k.scenario,
            'expected': k.expected_result, 'predicted': res['decision'],
            'expected_checks': ';'.join(map(str, _ids(k.failed_checks))),
            'predicted_checks': ';'.join(map(str, predicted_checks)),
            'reasons': ' | '.join(res['reasons']),
        })
    df = pd.DataFrame(rows)
    df['decision_correct'] = df.expected == df.predicted
    df['checks_correct'] = df.decision_correct & (df.expected_checks == df.predicted_checks)

    confusion = pd.crosstab(pd.Categorical(df.expected, LABELS), pd.Categorical(df.predicted, LABELS),
                            rownames=['expected'], colnames=['predicted'], dropna=False)
    should_reject = df[df.expected == 'REJECT']
    summary = {
        'cases': int(len(df)),
        'decision_accuracy': round(float(df.decision_correct.mean()), 4),
        'reason_accuracy': round(float(df.checks_correct.mean()), 4),
        'false_pass': int((should_reject.predicted == 'PASS').sum()),
        'false_pass_rate': round(float((should_reject.predicted == 'PASS').mean()), 4),
        'reject_recall': round(float((should_reject.predicted == 'REJECT').mean()), 4),
        'false_reject': int(((df.expected != 'REJECT') & (df.predicted == 'REJECT')).sum()),
    }

    df.to_csv(out_dir / 'decisions.csv', index=False, encoding='utf-8-sig')
    confusion.to_csv(out_dir / 'confusion_matrix.csv', encoding='utf-8-sig')
    (out_dir / 'case_results.json').write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding='utf-8')
    (out_dir / 'eval_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'summary': summary, 'df': df, 'confusion': confusion, 'details': details}


if __name__ == '__main__':
    res = run(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
    print(json.dumps(res['summary'], ensure_ascii=False, indent=2))
    print(res['confusion'].to_string())
    bad = res['df'][~res['df'].checks_correct]
    print(f'\n--- cases with wrong decision or reason: {len(bad)}')
    print(bad[['case_id', 'scenario', 'expected', 'predicted', 'expected_checks', 'predicted_checks', 'reasons']].to_string())
    print('\n--- sample reasons')
    for _, r in res['df'][res['df'].expected != 'PASS'].drop_duplicates('scenario').iterrows():
        print(r.case_id, r.scenario, r.predicted, '::', r.reasons)
