"""
Invoice / tax invoice PDF for an approved case (ใบแจ้งหนี้/ใบกำกับภาษี).

Made only after an accountant approves the case and presses the button; the numbers come from the invoice
draft the accountant edited, never straight from the AI. Seller details are settings (.env / Secrets).
Thai text is shaped with HarfBuzz and printed in TH Sarabun New (SIPA national font, free to redistribute).

    python src/invoice_pdf.py      -> outputs/invoice_sample.pdf (sample with made-up data)
"""
import logging
import sys
from datetime import date
from pathlib import Path

from fpdf import FPDF

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import settings  # noqa: E402

FONT_DIR = ROOT / 'assets' / 'fonts'
logging.getLogger('fontTools.subset').setLevel(logging.ERROR)     # harmless "feat/morx not subset" notes
TH_MONTH = ['', 'มกราคม', 'กุมภาพันธ์', 'มีนาคม', 'เมษายน', 'พฤษภาคม', 'มิถุนายน', 'กรกฎาคม', 'สิงหาคม',
            'กันยายน', 'ตุลาคม', 'พฤศจิกายน', 'ธันวาคม']


# ------------------------------------------------------------------ amount in Thai words
_DIGIT = ['', 'หนึ่ง', 'สอง', 'สาม', 'สี่', 'ห้า', 'หก', 'เจ็ด', 'แปด', 'เก้า']
_PLACE = ['', 'สิบ', 'ร้อย', 'พัน', 'หมื่น', 'แสน']


def _words(n, after_million=False):
    """Integer -> Thai words (0 -> ''). A final 1 reads เอ็ด when anything comes before it (11, 101, 1,000,001)."""
    if n >= 1_000_000:
        return _words(n // 1_000_000) + 'ล้าน' + _words(n % 1_000_000, after_million=True)
    if n == 1 and after_million:
        return 'เอ็ด'
    out, s = '', str(n)
    for i, ch in enumerate(s):
        d, pos = int(ch), len(s) - i - 1
        if d == 0:
            continue
        if pos == 1 and d == 1:
            out += 'สิบ'
        elif pos == 1 and d == 2:
            out += 'ยี่สิบ'
        elif pos == 0 and d == 1 and len(s) > 1:
            out += 'เอ็ด'
        else:
            out += _DIGIT[d] + _PLACE[pos]
    return out


def baht_text(amount):
    """1234.50 -> 'หนึ่งพันสองร้อยสามสิบสี่บาทห้าสิบสตางค์'"""
    satang_total = round(amount * 100)
    baht, satang = divmod(satang_total, 100)
    text = (_words(baht) or 'ศูนย์') + 'บาท'
    return text + (_words(satang) + 'สตางค์' if satang else 'ถ้วน')


def th_date(d: date):
    return f'{d.day} {TH_MONTH[d.month]} {d.year + 543}'


# ------------------------------------------------------------------ PDF
def _money(v):
    return f'{float(v or 0):,.2f}'


SELLER_KEYS = ['seller_name', 'seller_address', 'seller_tax_id', 'seller_branch', 'seller_phone', 'payment_terms']


def seller_from_settings():
    """Seller details from .env / Secrets (the app passes the values saved on the admin page instead)."""
    return {'seller_name': settings.INVOICE_SELLER_NAME, 'seller_address': settings.INVOICE_SELLER_ADDRESS,
            'seller_tax_id': settings.INVOICE_SELLER_TAX_ID, 'seller_branch': settings.INVOICE_SELLER_BRANCH,
            'seller_phone': '', 'payment_terms': settings.INVOICE_PAYMENT_TERMS}


def make_pdf(inv: dict, invoice_no: str, invoice_date: date, copy_label='ต้นฉบับ (Original)', seller=None) -> bytes:
    """inv = the accountant-edited draft: customer_name, customer_tax_id, customer_address, customer_branch,
    items, quantity, unit, subtotal, vat, total, memo_no, payment_ref, sale_date."""
    pdf = FPDF(format='A4')
    pdf.set_margins(15, 14, 15)
    pdf.set_auto_page_break(True, 18)
    pdf.add_font('sarabun', '', str(FONT_DIR / 'THSarabunNew.ttf'))
    pdf.add_font('sarabun', 'B', str(FONT_DIR / 'THSarabunNew-Bold.ttf'))
    pdf.set_text_shaping(True)
    pdf.add_page()
    W = pdf.epw
    dark, line = (22, 33, 58), (150, 150, 150)

    def t(size, style=''):
        pdf.set_font('sarabun', style, size)

    # ---- header: seller (left) and document title / number (right)
    t(20, 'B'); pdf.set_text_color(*dark)
    sel = seller or seller_from_settings()
    pdf.cell(W * 0.6, 9, sel.get('seller_name') or '[ใส่ชื่อบริษัทผู้ขาย]')
    t(14); pdf.cell(W * 0.4, 9, copy_label, align='R', new_x='LMARGIN', new_y='NEXT')
    pdf.set_text_color(40, 40, 40); t(14)
    y0 = pdf.get_y()
    pdf.multi_cell(W * 0.6, 6.5, (sel.get('seller_address') or '[ใส่ที่อยู่บริษัทผู้ขาย]') + '\n'
                   f'เลขประจำตัวผู้เสียภาษี {sel.get("seller_tax_id") or "[ใส่เลขผู้เสียภาษี]"}'
                   f'  ({sel.get("seller_branch") or "สำนักงานใหญ่"})'
                   + (f'\nโทร {sel["seller_phone"]}' if sel.get('seller_phone') else ''), new_x='LMARGIN', new_y='NEXT')
    y_left = pdf.get_y()
    pdf.set_xy(pdf.l_margin + W * 0.6, y0)
    t(22, 'B'); pdf.set_text_color(*dark)
    pdf.cell(W * 0.4, 10, 'ใบแจ้งหนี้ / ใบกำกับภาษี', align='R', new_x='LEFT', new_y='NEXT')
    t(14); pdf.set_text_color(70, 70, 70)
    pdf.cell(W * 0.4, 6.5, 'INVOICE / TAX INVOICE', align='R', new_x='LMARGIN', new_y='NEXT')
    pdf.set_y(max(y_left, pdf.get_y()) + 3)
    pdf.set_draw_color(*dark); pdf.set_line_width(0.6)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + W, pdf.get_y())
    pdf.ln(4)

    # ---- customer box (left) and invoice facts (right)
    pdf.set_text_color(30, 30, 30); pdf.set_draw_color(*line); pdf.set_line_width(0.25)
    y = pdf.get_y()
    bw, gap = W * 0.62, 4
    t(14, 'B'); pdf.set_xy(pdf.l_margin + 3, y + 2); pdf.cell(bw - 6, 7, 'ลูกค้า (Customer)', new_x='LEFT', new_y='NEXT')
    t(15, 'B'); pdf.multi_cell(bw - 6, 7, inv.get('customer_name') or '-', new_x='LEFT', new_y='NEXT')
    t(14)
    if inv.get('customer_address'):
        pdf.multi_cell(bw - 6, 6.5, inv['customer_address'], new_x='LEFT', new_y='NEXT')
    pdf.multi_cell(bw - 6, 6.5, f"เลขประจำตัวผู้เสียภาษี {inv.get('customer_tax_id') or '-'}"
                   f"  ({inv.get('customer_branch') or 'สำนักงานใหญ่'})", new_x='LEFT', new_y='NEXT')
    y_cust = pdf.get_y() + 2
    facts = [('เลขที่ (No.)', invoice_no), ('วันที่ (Date)', th_date(invoice_date)),
             ('อ้างอิง Memo', inv.get('memo_no') or '-'), ('อ้างอิงการโอน', inv.get('payment_ref') or '-')]
    fx, fw = pdf.l_margin + bw + gap, W - bw - gap
    pdf.set_xy(fx + 3, y + 2)
    for k, v in facts:
        t(13); pdf.set_x(fx + 3); pdf.cell(fw * 0.42, 7, k)
        t(14, 'B'); pdf.multi_cell(fw * 0.58 - 6, 7, str(v), new_x='LMARGIN', new_y='NEXT')
    y_end = max(y_cust, pdf.get_y() + 2)
    pdf.rect(pdf.l_margin, y, bw, y_end - y)
    pdf.rect(fx, y, fw, y_end - y)
    pdf.set_y(y_end + 5)

    # ---- items table
    cols = [('ลำดับ', 0.08, 'C'), ('รายการ', 0.44, 'L'), ('จำนวน', 0.14, 'R'), ('หน่วย', 0.08, 'C'),
            ('ราคาต่อหน่วย', 0.12, 'R'), ('จำนวนเงิน', 0.14, 'R')]
    qty = float(inv.get('quantity') or 0)
    sub = float(inv.get('subtotal') or 0)
    unit_price = sub / qty if qty else sub
    row = ['1', inv.get('items') or '-', f'{qty:,.2f}' if qty else '-', inv.get('unit') or '', _money(unit_price), _money(sub)]
    pdf.set_fill_color(232, 236, 244); t(14, 'B')
    for (h, w, a) in cols:
        pdf.cell(W * w, 9, h, border=1, align='C', fill=True)
    pdf.ln()
    t(14); pdf.set_fill_color(255, 255, 255)
    with pdf.table(width=W, col_widths=[w for _, w, _ in cols], text_align=[a for _, _, a in cols],
                   first_row_as_headings=False, line_height=7, borders_layout='SINGLE_TOP_LINE',
                   padding=1.5) as tb:
        r = tb.row()
        for v in row:
            r.cell(v)
    pdf.ln(2)

    # ---- totals (right) and amount in words (left)
    vat, total = float(inv.get('vat') or 0), float(inv.get('total') or 0)
    y = pdf.get_y()
    tx, tw = pdf.l_margin + W * 0.58, W * 0.42
    for k, v, bold in [('รวมเงิน (Subtotal)', sub, False), (f'ภาษีมูลค่าเพิ่ม {settings.VAT_RATE:.0%} (VAT)', vat, False),
                       ('จำนวนเงินรวมทั้งสิ้น (Total)', total, True)]:
        pdf.set_x(tx); t(14, 'B' if bold else '')
        pdf.cell(tw * 0.6, 8, k, border='T' if bold else 0)
        pdf.cell(tw * 0.4, 8, _money(v), border='T' if bold else 0, align='R', new_x='LMARGIN', new_y='NEXT')
    y_tot = pdf.get_y()
    pdf.set_xy(pdf.l_margin, y)
    pdf.set_fill_color(246, 243, 236); t(14, 'B')
    pdf.multi_cell(W * 0.55, 8, f'({baht_text(total)})', fill=True, new_x='LMARGIN', new_y='NEXT')
    t(13); pdf.multi_cell(W * 0.55, 6.5, f"การชำระเงิน: {sel.get('payment_terms') or settings.INVOICE_PAYMENT_TERMS}", new_x='LMARGIN', new_y='NEXT')
    pdf.set_y(max(y_tot, pdf.get_y()) + 18)

    # ---- signatures
    t(14)
    sw = W / 2
    for label in ('ผู้รับสินค้า / ผู้ซื้อ', 'ผู้มีอำนาจลงนาม'):
        x = pdf.get_x()
        pdf.cell(sw, 7, '..............................................', align='C', new_x='LEFT', new_y='NEXT')
        pdf.cell(sw, 7, f'({label})', align='C', new_x='LEFT', new_y='NEXT')
        pdf.cell(sw, 7, 'วันที่ ........./........./.........', align='C')
        pdf.set_xy(x + sw, pdf.get_y() - 14)
    pdf.set_auto_page_break(False)          # the footer sits in the bottom margin; no second page
    pdf.set_y(-16)
    t(11); pdf.set_text_color(130, 130, 130)
    pdf.cell(W, 5, f'ออกโดยระบบตรวจเอกสารขายเศษซาก · เคส {inv.get("case_id", "")} · หากข้อมูลไม่ถูกต้องโปรดแจ้งฝ่ายบัญชี',
             align='C')
    return bytes(pdf.output())


if __name__ == '__main__':
    sample = {'case_id': 'SCR-202611-001', 'customer_name': 'บริษัท ตัวอย่างรีไซเคิล จำกัด (สมมติ)',
              'customer_tax_id': '0105561000011', 'customer_address': '12 ถ.บางนา-ตราด กม.18 จ.สมุทรปราการ 10540',
              'items': 'เศษสายไฟทองแดง ตาม Memo DM-SCR 101/69', 'quantity': 870, 'unit': 'กก.',
              'subtotal': 213150.00, 'vat': 14920.50, 'total': 228070.50, 'memo_no': 'DM-SCR 101/69',
              'payment_ref': '202610121234567890'}
    out = ROOT / 'outputs' / 'invoice_sample.pdf'
    out.write_bytes(make_pdf(sample, 'INV-2611-0001', date(2026, 11, 28)))
    print(out, baht_text(228070.50))
