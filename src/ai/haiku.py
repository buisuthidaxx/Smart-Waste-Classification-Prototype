"""
One place that calls Claude Haiku 5.5 (the only model in this project).

- Structured output (JSON schema) so answers are always parseable.
- Disk cache: the same request (same images + prompt + schema) is never paid for twice.
- Cost and time are recorded for every call (used for criterion A6).
"""
import base64
import hashlib
import io
import json
import os
import sys
import threading
import time
from pathlib import Path

import anthropic
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import settings  # noqa: E402

CACHE = ROOT / 'outputs' / 'cache' / 'haiku'
CACHE.mkdir(parents=True, exist_ok=True)
_lock = threading.Lock()
USAGE = {'calls': 0, 'cached': 0, 'in_tok': 0, 'out_tok': 0, 'usd': 0.0, 'seconds': 0.0}


def _load_env():
    env = ROOT / '.env'
    if env.exists():
        for line in env.read_text(encoding='utf-8').splitlines():
            if '=' in line and not line.strip().startswith('#'):
                k, v = line.split('=', 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip())


_load_env()
_client = anthropic.Anthropic(max_retries=4)


def image_block(img: Image.Image):
    buf = io.BytesIO()
    img.convert('RGB').save(buf, 'JPEG', quality=85)
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                        'data': base64.standard_b64encode(buf.getvalue()).decode()}}


def ask(prompt: str, schema: dict, images=(), max_tokens: int = 4000) -> dict:
    """Send images + prompt to Haiku and return the parsed JSON answer."""
    blocks = [image_block(im) for im in images]
    key_src = json.dumps([settings.AI_MODEL, prompt, schema], ensure_ascii=False, sort_keys=True).encode()
    h = hashlib.sha256(key_src)
    for b in blocks:
        h.update(b['source']['data'].encode())
    cache_file = CACHE / f'{h.hexdigest()}.json'
    if cache_file.exists():
        hit = json.loads(cache_file.read_text(encoding='utf-8'))
        with _lock:                       # report the original price/time so cost numbers stay honest on re-runs
            USAGE['cached'] += 1
            USAGE['usd'] += hit.get('usd', 0.0)
            USAGE['seconds'] += hit.get('seconds', 0.0)
        return hit['answer']

    t0 = time.perf_counter()
    r = _client.messages.create(
        model=settings.AI_MODEL, max_tokens=max_tokens,
        output_config={'format': {'type': 'json_schema', 'schema': schema}, 'effort': settings.AI_EFFORT},
        messages=[{'role': 'user', 'content': blocks + [{'type': 'text', 'text': prompt}]}])
    sec = time.perf_counter() - t0
    if r.stop_reason == 'refusal':
        raise RuntimeError('model refused this request')
    if r.stop_reason == 'max_tokens':
        raise RuntimeError('answer was cut off (max_tokens)')
    text = next(b.text for b in r.content if b.type == 'text')
    answer = json.loads(text)
    p_in, p_out = settings.PRICE_USD_PER_MTOK
    usd = r.usage.input_tokens / 1e6 * p_in + r.usage.output_tokens / 1e6 * p_out
    with _lock:
        USAGE['calls'] += 1
        USAGE['in_tok'] += r.usage.input_tokens
        USAGE['out_tok'] += r.usage.output_tokens
        USAGE['usd'] += usd
        USAGE['seconds'] += sec
    cache_file.write_text(json.dumps({'answer': answer, 'usd': usd, 'seconds': sec}, ensure_ascii=False),
                          encoding='utf-8')
    return answer


def usage_snapshot():
    with _lock:
        return dict(USAGE)


def reset_usage():
    with _lock:
        for k in USAGE:
            USAGE[k] = 0 if k != 'usd' else 0.0
