"""
Run one model on every sample page (page-type classification) and save results.

usage:
  python src/compare/run_models.py <model> [--limit N]
  model = tesseract | qwen-local | gemini-flash | claude-haiku | claude-sonnet | claude-opus

Results: outputs/model_compare/results/<model>.jsonl  (one line per page; re-running skips pages already done)
"""
import argparse
import base64
import json
import os
import re
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'outputs' / 'model_compare'
sys.path.insert(0, str(Path(__file__).parent))
from draft_labels import TYPES  # noqa: E402

LABELS = list(TYPES)
TYPE_LINES = '\n'.join(f'- {k}: {v}' for k, v in TYPES.items())

PROMPT = f"""You are checking documents for a scrap-sale tax invoice request at a Thai power company.
Look at this ONE page and decide which document type it is. Use the page content only.

Document types:
{TYPE_LINES}

Answer with JSON only: {{"label": "<one type key from the list>", "reason": "<max 15 words>"}}"""

# Claude / Gemini model ids and prices (USD per 1M input / output tokens)
CLAUDE = {
    'claude-haiku': ('claude-haiku-5-5', 0.10, 0.50),
    'claude-sonnet': ('claude-sonnet-5-5', 2.00, 10.00),
    'claude-opus': ('claude-opus-5-5', 4.00, 20.00),
}


def load_env():
    env = ROOT / '.env'
    if env.exists():
        for line in env.read_text(encoding='utf-8').splitlines():
            if '=' in line and not line.strip().startswith('#'):
                k, v = line.split('=', 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip())


def parse_label(text: str):
    m = re.search(r'\{.*\}', text or '', re.S)
    if m:
        try:
            lab = json.loads(m.group(0)).get('label', '')
            if lab in LABELS:
                return lab
        except json.JSONDecodeError:
            pass
    for lab in sorted(LABELS, key=len, reverse=True):     # fallback: first label name mentioned
        if lab in (text or ''):
            return lab
    return 'other'


# ------------------------------------------------------------------ free: Tesseract OCR + keywords
KEYWORDS = {
    'memo': ['MEMORANDUM', 'เรื่อง', 'เรียน', 'ขออนุมัติ', 'อนุมัติ'],
    'gate_pass': ['Material Gate Pass', 'GATE PASS', 'นำวัสดุ', 'ผ่านเข้า-ออก'],
    'ko2': ['Manifest', 'กอ.2', 'กอ.๒', 'ผู้ก่อกำเนิด', 'ผู้ขนส่ง'],
    'weight_report': ['WEIGHT REPORT', 'ใบชั่งน้ำหนัก', 'น้ำหนักสุทธิ', 'Weight In', 'Weight Out'],
    'payment_voucher': ['ใบจ่ายเงิน', 'การซื้อเศษวัสดุ'],
    'transfer_slip': ['โอนเงินสำเร็จ', 'ใบแจ้งการชำระเงิน', 'Payment Advice', 'Transfer Completed', 'ค่าธรรมเนียม'],
    'invoice_request': ['แบบฟอร์มขอออกใบแจ้งหนี้', 'Share Service Center', 'ขอออกใบแจ้งหนี้'],
    'contract': ['สัญญา', 'คู่สัญญา', 'ผู้ซื้อ', 'ข้อ'],
    'tax_invoice': ['TAX INVOICE', 'ใบกำกับภาษี', 'ใบแจ้งหนี้'],
    'journal_voucher': ['Journal Voucher'],
    'goods_receipt': ['ใบรับสินค้า', 'RECEIVED BY', 'DELIVERY BY'],
    'sales_summary': ['น้ำหนักสินค้า', 'น้ำหนักสายไฟ', 'น้ำหนักรวม'],
    'memo_attachment': ['PURCHASE ORDER', 'From:', 'Sent:', 'Subject:', 'Reservation'],
    'sale_photo': ['ภาพการขาย', 'รูปภาพ', 'Table of Contents'],
}


def run_tesseract(img_path: Path):
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
    os.environ['TESSDATA_PREFIX'] = str(ROOT / 'tools' / 'tessdata')
    text = pytesseract.image_to_string(str(img_path), lang='tha+eng')
    flat = re.sub(r'\s+', '', text).lower()
    scores = {t: sum(re.sub(r'\s+', '', k).lower() in flat for k in kws) for t, kws in KEYWORDS.items()}
    best = max(scores, key=scores.get)
    label = best if scores[best] > 0 else ('sale_photo' if len(flat) < 80 else 'other')
    return {'label': label, 'raw': text[:300], 'in_tok': 0, 'out_tok': 0, 'cost': 0.0}


# ------------------------------------------------------------------ free: local vision model via Ollama
def run_qwen(img_path: Path):
    import ollama
    r = ollama.chat(model='qwen2.5vl:3b', format='json', options={'temperature': 0},
                    messages=[{'role': 'user', 'content': PROMPT, 'images': [str(img_path)]}])
    text = r['message']['content']
    return {'label': parse_label(text), 'raw': text[:300], 'in_tok': r.get('prompt_eval_count', 0),
            'out_tok': r.get('eval_count', 0), 'cost': 0.0}


# ------------------------------------------------------------------ Gemini free tier
def run_gemini(img_path: Path, client, model_id):
    from google.genai import types
    r = client.models.generate_content(
        model=model_id,
        contents=[types.Part.from_bytes(data=img_path.read_bytes(), mime_type='image/png'), PROMPT],
        config=types.GenerateContentConfig(response_mime_type='application/json', temperature=0))
    u = r.usage_metadata
    return {'label': parse_label(r.text), 'raw': (r.text or '')[:300],
            'in_tok': u.prompt_token_count or 0, 'out_tok': u.candidates_token_count or 0, 'cost': 0.0}


# ------------------------------------------------------------------ Claude
CLAUDE_SCHEMA = {'type': 'object', 'properties': {'label': {'type': 'string', 'enum': LABELS},
                                                  'reason': {'type': 'string'}},
                 'required': ['label', 'reason'], 'additionalProperties': False}


def run_claude(img_path: Path, client, key):
    model_id, p_in, p_out = CLAUDE[key]
    data = base64.standard_b64encode(img_path.read_bytes()).decode()
    r = client.messages.create(
        model=model_id, max_tokens=2000,
        output_config={'format': {'type': 'json_schema', 'schema': CLAUDE_SCHEMA}, 'effort': 'low'},
        messages=[{'role': 'user', 'content': [
            {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': data}},
            {'type': 'text', 'text': PROMPT}]}])
    text = next((b.text for b in r.content if b.type == 'text'), '')
    if r.stop_reason == 'refusal':
        text = '{"label": "other"}'
    i, o = r.usage.input_tokens, r.usage.output_tokens
    return {'label': parse_label(text), 'raw': text[:300], 'in_tok': i, 'out_tok': o,
            'cost': i / 1e6 * p_in + o / 1e6 * p_out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('model')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    load_env()

    sample = pd.read_csv(OUT / 'sample.csv', encoding='utf-8-sig')
    if a.limit:
        sample = sample.head(a.limit)
    res_dir = OUT / 'results'
    res_dir.mkdir(exist_ok=True)
    res_file = res_dir / f'{a.model}.jsonl'
    done = set()
    if res_file.exists():
        done = {json.loads(l)['page_id'] for l in res_file.read_text(encoding='utf-8').splitlines() if l.strip()}

    if a.model == 'tesseract':
        fn = run_tesseract
    elif a.model == 'qwen-local':
        fn = run_qwen
    elif a.model == 'gemini-flash':
        from google import genai
        client = genai.Client(api_key=os.environ['GEMINI_API_KEY'])
        model_id = os.environ.get('GEMINI_MODEL', 'gemini-3.8-flash')
        fn = lambda p: run_gemini(p, client, model_id)      # noqa: E731
    elif a.model in CLAUDE:
        import anthropic
        client = anthropic.Anthropic()
        fn = lambda p: run_claude(p, client, a.model)       # noqa: E731
    else:
        sys.exit(f'unknown model {a.model}')

    with open(res_file, 'a', encoding='utf-8') as fh:
        for _, row in sample.iterrows():
            if row.page_id in done:
                continue
            img = OUT / 'pages' / f'{row.page_id}.png'
            t0 = time.perf_counter()
            try:
                r = fn(img)
                err = ''
            except Exception as e:                                   # keep going; record the failure
                r, err = {'label': 'ERROR', 'raw': '', 'in_tok': 0, 'out_tok': 0, 'cost': 0.0}, f'{type(e).__name__}: {e}'
            r.update(page_id=row.page_id, seconds=round(time.perf_counter() - t0, 2), error=err[:300])
            fh.write(json.dumps(r, ensure_ascii=False) + '\n')
            fh.flush()
            print(row.page_id, r['label'], r['seconds'], 's', err[:80], flush=True)
            if a.model == 'gemini-flash':
                time.sleep(4)   # stay under free-tier per-minute limits


if __name__ == '__main__':
    main()
