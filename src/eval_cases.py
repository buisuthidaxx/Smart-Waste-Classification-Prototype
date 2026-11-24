"""
Run the whole pipeline (read with Haiku -> judge -> C1-C12 -> decision) on every case in mock/cases
and compare with mock/cases_manifest.csv.

usage:  python src/eval_cases.py [case_id ...]
Output: outputs/eval_cases/<case>.json + summary.csv
"""
import json
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from ai import haiku  # noqa: E402
from ai.pages import case_pages  # noqa: E402
from ai.reader import judge, read_case  # noqa: E402
from checks import remember, run_checks  # noqa: E402
import settings  # noqa: E402

CASES = ROOT / 'mock' / 'cases'
OUT = ROOT / 'outputs' / 'eval_cases'


def main(only):
    OUT.mkdir(parents=True, exist_ok=True)
    man = pd.read_csv(ROOT / 'mock' / 'cases_manifest.csv', encoding='utf-8-sig', dtype=str).fillna('')
    history = {'slip_refs': {}, 'memo_sold': {}}
    rows = []
    for _, m in man.iterrows():
        if only and m.case_id not in only:
            continue
        base = m.base or m.case_id                      # simulated copies share the identity of their base round
        haiku.reset_usage()
        t0 = time.perf_counter()
        pages, skipped = case_pages(CASES / m.case_id)
        read = read_case(pages)
        j = judge(read, read.pop('_photo_pages'))
        res = run_checks(read, j, history, case_key=base)
        sec = time.perf_counter() - t0
        u = haiku.usage_snapshot()
        if m.kind == 'real' and res['decision'] != 'REJECT':
            remember(history, base, res)               # approved real rounds become history for later cases
        failed = sorted({c['id'] for c in res['checks'] if c['status'] in ('FAIL', 'WARN')}, key=lambda x: int(x[1:]))
        exp_rules = {r for r in m.expected_rules.split(';') if r.startswith('C')}
        rec = {
            'case_id': m.case_id, 'kind': m.kind, 'expected': m.expected_class, 'predicted': res['decision'],
            'class_ok': m.expected_class == res['decision'],
            'expected_rules': ';'.join(sorted(exp_rules)), 'flagged_rules': ';'.join(failed),
            'rules_caught': (exp_rules <= set(failed)) if exp_rules else None,
            'injection_flag_expected': 'INJECTION_FLAG' in m.expected_rules,
            'injection_flagged': bool(read['injection_pages']),
            'pages': len(pages), 'api_calls': u['calls'], 'usd': round(u['usd'], 4),
            'thb': round(u['usd'] * settings.USD_THB, 2), 'seconds': round(sec, 1), 'skipped_files': ';'.join(skipped),
        }
        rows.append(rec)
        (OUT / f'{m.case_id}.json').write_text(json.dumps({'summary': rec, 'result': res, 'judgement': j,
                                                           'pages': read['pages'], 'docs': read['docs']},
                                                          ensure_ascii=False, indent=1, default=str), encoding='utf-8')
        print(f"{m.case_id:4} exp={m.expected_class:11} got={res['decision']:11} flagged={rec['flagged_rules']:20} "
              f"pages={len(pages):3} {rec['thb']:6.2f}฿ {rec['seconds']:5.0f}s", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(OUT / ('summary.csv' if not only else 'summary_partial.csv'), index=False, encoding='utf-8-sig')
    print('\nclass accuracy:', round(df.class_ok.mean(), 3), '| total THB:', round(df.thb.sum(), 2))


if __name__ == '__main__':
    main(set(sys.argv[1:]))
