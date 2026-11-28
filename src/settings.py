"""
System settings for the AI document checker (phase 1). Change values here, not in the code that uses them.
"""
import os
from pathlib import Path


def _env_list(name):
    """Comma separated value from the environment or .env (personal / company data stays out of the code)."""
    val = os.environ.get(name)
    env = Path(__file__).resolve().parents[1] / '.env'
    if val is None and env.exists():
        for line in env.read_text(encoding='utf-8').splitlines():
            if line.strip().startswith(name + '='):
                val = line.split('=', 1)[1]
    return [x.strip() for x in (val or '').split(',') if x.strip()]


# ---------------------------------------------------------------- AI model
# Decided 2026-11-22: Claude Haiku 5.5 is the ONLY model used in this project (no Opus / Sonnet, no fallback
# to a bigger model). Measured on 133 real pages: 87% page-type accuracy, 100% of required documents found,
# about 0.24 THB per case for classification.
AI_MODEL = 'claude-haiku-5-5'
AI_EFFORT = 'low'                 # page classification and field reading do not need deep reasoning
AI_MAX_PAGES_PER_CASE = 150       # cost guard: refuse cases with more pages than this
AI_PARALLEL_CALLS = 4             # simultaneous API calls (stay under rate limits)
PRICE_USD_PER_MTOK = (0.10, 0.50) # Haiku 5.5 input / output, for cost reporting
USD_THB = 35

# ---------------------------------------------------------------- routing of AI results
# AI result -> (where the request goes, status shown in the system)
ROUTING = {
    'PASS':        ('accounting_queue', 'พร้อมออก (รอบัญชียืนยัน)'),
    'CONDITIONAL': ('accounting_queue', '⚠️ ต้องตรวจ: ผ่านแบบมีเงื่อนไข'),   # goes straight to accounting
    'REJECT':      ('requester',        'ตีกลับให้แก้ไข'),
}
# A requester may send a rejected request on anyway with a written reason; it then enters the
# accounting queue flagged the same way as CONDITIONAL.
REQUESTER_CAN_FORCE_CONDITIONAL = True

# Accounting always makes the final decision; the AI never issues a document by itself.
FINAL_DECISION_BY = 'accountant'

# ---------------------------------------------------------------- e-mail (decided 2026-11-22)
# The AI never sends e-mail. Flow: accountant approves -> system prepares a draft (editable) ->
# accountant presses "ส่งเมล" and confirms -> system sends and logs who sent it and when.
# Approving and sending are two separate actions on purpose.
EMAIL_SEND_MODE = 'manual_button'          # never 'auto'
EMAIL_TO = _env_list('EMAIL_TO')          # allow-list of recipients, kept in .env (not on GitHub)
EMAIL_TIMEZONE = 'Asia/Bangkok'            # show times in Thai time, not UTC
EMAIL_INCLUDE_PAGE_NUMBERS = True          # list "file + page" for every document type found

# Our own company names (the seller). They appear on contracts / vouchers but are never the buyer.
SELLER_NAMES = _env_list('SELLER_NAMES')  # our company names, kept in .env (not on GitHub)


def _env_str(name, default=''):
    """One text value from the environment or .env (the comma rule of _env_list does not apply)."""
    val = os.environ.get(name)
    env = Path(__file__).resolve().parents[1] / '.env'
    if val is None and env.exists():
        for line in env.read_text(encoding='utf-8').splitlines():
            if line.strip().startswith(name + '='):
                val = line.split('=', 1)[1].strip().strip('"')
    return val or default


# ---------------------------------------------------------------- invoice (seller details kept in .env / Secrets)
# Defaults = the fictitious demo company of this course project; the admin page or .env can replace them.
INVOICE_SELLER_NAME = _env_str('INVOICE_SELLER_NAME', 'บริษัท เดโม่660 จำกัด')
INVOICE_SELLER_ADDRESS = _env_str('INVOICE_SELLER_ADDRESS', '555 ถ.ทองหล่อ เขตลอสแองเจอลิส กรุงเทพมหานคร 16984')
INVOICE_SELLER_TAX_ID = _env_str('INVOICE_SELLER_TAX_ID', '123456789555')
INVOICE_SELLER_BRANCH = _env_str('INVOICE_SELLER_BRANCH', 'สำนักงานใหญ่')
INVOICE_PREFIX = _env_str('INVOICE_PREFIX', 'INV')            # number = PREFIX-YYMM-0001, running per month
INVOICE_PAYMENT_TERMS = _env_str('INVOICE_PAYMENT_TERMS', 'ชำระแล้วโดยการโอนเงิน')
VAT_RATE = 0.07

# ---------------------------------------------------------------- notice to accounting (decided 2026-11-28)
# When a request reaches the accounting queue, one e-mail goes to every active accountant / admin (To: all of
# them) saying a request is waiting. It carries case facts only, never documents, and never goes outside the
# staff list. Admin can switch it off on the users page.
NOTIFY_ACCOUNTING = True
APP_URL = _env_str('APP_URL', 'https://smart-waste-classification-prototype-jxdoshhs3bakdzn5bvpecx.streamlit.app/')
