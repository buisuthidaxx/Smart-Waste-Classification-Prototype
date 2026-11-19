"""Monthly scrap-sales report (only cases that passed, or were approved with conditions)."""
import io
import json

import pandas as pd

from pipeline import REPORTABLE_STATUSES, items_of


def sold_cases(cases: pd.DataFrame, month: str) -> pd.DataFrame:
    return cases[(cases.month == month) & (cases.status.isin(REPORTABLE_STATUSES))].copy()


def line_items(sold: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, c in sold.iterrows():
        for it in items_of(json.loads(c.docs_json)):
            rows.append({'เดือน': c.month, 'วันที่ขอออก Invoice': c.request_date, 'เลขที่ Memo': c.memo_no,
                         'เลขที่คำขอ': c.request_no, 'คลัง': c.warehouse, 'Vendor': c.vendor,
                         'รายการ': it['description'], 'รหัสสินทรัพย์': it['asset_code'],
                         'จำนวน': it['quantity'], 'หน่วย': it['unit'],
                         'ราคา/หน่วย': it['unit_price'], 'จำนวนเงิน (ก่อน VAT)': it['amount']})
    return pd.DataFrame(rows)


def group_summary(sold: pd.DataFrame, by: str, label: str) -> pd.DataFrame:
    g = (sold.groupby(by).agg(cases=('case_key', 'count'), subtotal=('subtotal', 'sum'),
                               vat=('vat', 'sum'), total=('total', 'sum'))
             .sort_values('total', ascending=False).reset_index())
    g.columns = [label, 'จำนวนเคส', 'ยอดก่อน VAT', 'VAT', 'ยอดรวม']
    return g


def item_summary(items: pd.DataFrame) -> pd.DataFrame:
    if items.empty:
        return items
    # ใช้ dict แทน keyword argument: Python จะ normalize ชื่อ keyword ภาษาไทย (ำ -> ํา) ทำให้ชื่อคอลัมน์เพี้ยน
    g = (items.groupby(['รายการ', 'หน่วย']).agg(**{'จำนวน': ('จำนวน', 'sum'),
                                                  'ยอดขาย': ('จำนวนเงิน (ก่อน VAT)', 'sum')})
              .sort_values('ยอดขาย', ascending=False).reset_index())
    return g


def build_report(cases: pd.DataFrame, month: str) -> dict:
    sold = sold_cases(cases, month)
    items = line_items(sold)
    in_month = cases[cases.month == month]
    return {
        'month': month,
        'sold': sold,
        'kpi': {'cases': int(len(sold)), 'subtotal': float(sold.subtotal.sum()),
                'vat': float(sold.vat.sum()), 'total': float(sold.total.sum())},
        'by_warehouse': group_summary(sold, 'warehouse', 'คลัง'),
        'by_vendor': group_summary(sold, 'vendor', 'Vendor'),
        'by_item': item_summary(items),
        'items': items,
        'status_count': in_month.status.value_counts().rename_axis('สถานะ').reset_index(name='จำนวนเคส'),
    }


def to_excel(rep: dict) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as xw:
        k = rep['kpi']
        pd.DataFrame({'หัวข้อ': ['เดือน', 'จำนวนเคสที่ขาย', 'ยอดก่อน VAT', 'VAT', 'ยอดรวม'],
                      'ค่า': [rep['month'], k['cases'], k['subtotal'], k['vat'], k['total']]}
                     ).to_excel(xw, sheet_name='สรุป', index=False)
        rep['status_count'].to_excel(xw, sheet_name='สรุป', index=False, startrow=8)
        rep['by_warehouse'].to_excel(xw, sheet_name='ตามคลัง', index=False)
        rep['by_vendor'].to_excel(xw, sheet_name='ตาม Vendor', index=False)
        rep['by_item'].to_excel(xw, sheet_name='ตามรายการ', index=False)
        rep['items'].to_excel(xw, sheet_name='รายการขายทั้งหมด', index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                width = max(len(str(c.value or '')) for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max(12, width + 2), 45)
                for c in col[1:]:
                    if isinstance(c.value, float):
                        c.number_format = '#,##0.00'
    return buf.getvalue()
