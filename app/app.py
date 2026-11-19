"""
Streamlit app: ระบบตรวจเอกสารขายเศษซากก่อนออก Invoice (เวอร์ชันฟรี)

run:  streamlit run app/app.py
"""
import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import report  # noqa: E402
import store  # noqa: E402
from pipeline import (REPORTABLE_STATUSES, STATUS_CONDITIONAL_APPROVED, email_draft,  # noqa: E402
                      process_files)
from rules import DOC_NAMES, DOC_TYPES  # noqa: E402

DB = ROOT / 'data' / 'app.db'
TEST_CASES = ROOT / 'forms' / 'test_cases'

st.set_page_config(page_title='ตรวจเอกสารขายเศษซาก', page_icon='🧾', layout='wide')

DECISION_UI = {
    'PASS': ('success', '✅ ออก Invoice ได้'),
    'CONDITIONAL': ('warning', '⚠️ ผ่านแบบมีเงื่อนไข: ต้องให้ฝ่ายบัญชียืนยันก่อน'),
    'REJECT': ('error', '❌ ตีกลับให้แก้ไขเอกสาร'),
}
STATUS_ICON = {'PASS': '✅', 'WARN': '⚠️', 'FAIL': '❌', 'SKIP': '➖'}


def import_test_cases(progress=None):
    folders = sorted(TEST_CASES.glob('TC-*'))
    for i, folder in enumerate(folders, 1):
        pdfs = sorted(folder.glob('*.pdf'))
        store.save_case(DB, process_files([(p.name, p) for p in pdfs]), [p.name for p in pdfs])
        if progress:
            progress.progress(i / len(folders), text=f'{folder.name} ({i}/{len(folders)})')


@st.cache_resource(show_spinner='กำลังเตรียมข้อมูลตัวอย่าง 50 เคส...')
def bootstrap_demo_data():
    """ครั้งแรกที่ไม่มีฐานข้อมูลเลย (เช่น deploy ใหม่บน Streamlit Cloud) ให้โหลดเคสทดสอบอัตโนมัติ"""
    if not DB.exists() and TEST_CASES.exists():
        import_test_cases()
    return True


def money(v):
    return '-' if v is None or pd.isna(v) else f'{v:,.2f}'


def show_result(processed, case_key=None, current_status=None, note=None):
    """Render one checked case (used on page 1 and page 2)."""
    res, s = processed['result'], processed['summary']
    kind, text = DECISION_UI[res['decision']]
    getattr(st, kind)(f"**{text}**  ·  {s['memo_no'] or 'ไม่พบเลขที่ Memo'}")
    if current_status:
        st.caption(f'สถานะในระบบ: **{current_status}**' + (f'  ·  หมายเหตุ: {note}' if note else ''))

    c1, c2, c3, c4 = st.columns(4)
    c1.metric('Vendor', s['vendor'] or '-')
    c2.metric('คลังต้นทาง', s['warehouse'] or '-')
    c3.metric('ยอดรวมทั้งสิ้น (บาท)', money(s['total']))
    c4.metric('เดือน', s['month'] or '-')

    left, right = st.columns([1, 2])
    with left:
        st.markdown('**เอกสารที่พบ**')
        sources = processed.get('sources', {})
        for t in DOC_TYPES:
            found = t in processed['docs']
            st.write(f"{'✅' if found else '❌'} {DOC_NAMES[t]}" + (f"  \n`{sources[t]}`" if found and t in sources else ''))
        for w in processed.get('warnings', []):
            st.caption(f'⚠️ {w}')
    with right:
        st.markdown('**ผลตรวจ 12 ข้อ**')
        checks = pd.DataFrame(res['checks'])
        checks['ผล'] = checks.status.map(lambda x: f'{STATUS_ICON[x]} {x}')
        st.dataframe(checks.rename(columns={'id': 'ข้อ', 'name': 'รายการตรวจ', 'detail': 'รายละเอียด'})
                     [['ข้อ', 'รายการตรวจ', 'ผล', 'รายละเอียด']], hide_index=True, use_container_width=True)

    if res['reasons']:
        st.markdown('**สิ่งที่ต้องแก้ไข / ยืนยัน**')
        for r in res['reasons']:
            st.markdown(f'- {r}')

    if res['decision'] == 'CONDITIONAL' and case_key and current_status != STATUS_CONDITIONAL_APPROVED:
        with st.form(f'approve_{case_key}'):
            reason = st.text_input('เหตุผลที่อนุมัติแบบมีเงื่อนไข (จำเป็น)',
                                   placeholder='เช่น โทรยืนยันกับผู้ซื้อแล้ว เป็นบริษัทเดียวกัน')
            if st.form_submit_button('ยืนยันผ่านแบบมีเงื่อนไข'):
                if reason.strip():
                    store.set_status(DB, case_key, STATUS_CONDITIONAL_APPROVED, reason.strip())
                    st.success('บันทึกแล้ว เคสนี้จะถูกนับในรายงานรายเดือน')
                    st.rerun()
                else:
                    st.error('กรุณาใส่เหตุผล')

    with st.expander('ร่าง email (ระบบนี้แสดงร่างเท่านั้น ไม่ได้ส่งจริง)'):
        st.code(email_draft(s, res), language=None)
    with st.expander('ข้อมูลที่อ่านได้จากเอกสาร (JSON)'):
        st.json(processed['docs'], expanded=False)


# ------------------------------------------------------------------ pages
def page_check():
    st.header('1. ตรวจเอกสาร')
    st.write('Upload เอกสาร PDF ของการขาย **1 ครั้ง** (Memo, สลิปโอนเงิน, ใบขนของ, ฟอร์มขอ Invoice) '
             'ระบบจะแยกประเภทเอง ไม่ต้องเรียงลำดับหรือตั้งชื่อไฟล์')
    files = st.file_uploader('เลือกไฟล์ PDF', type=['pdf'], accept_multiple_files=True)
    if st.button('ตรวจเอกสาร', type='primary', disabled=not files):
        with st.spinner('กำลังอ่านและตรวจเอกสาร...'):
            processed = process_files([(f.name, f) for f in files])
        store.save_case(DB, processed, [f.name for f in files])
        st.session_state['current'] = processed
    if 'current' in st.session_state:
        p = st.session_state['current']
        row = store.load_cases(DB).set_index('case_key').get('status', pd.Series()).get(p['summary']['case_key'])
        show_result(p, case_key=p['summary']['case_key'], current_status=row)


def page_cases():
    st.header('2. รายการเคสทั้งหมด')
    cases = store.load_cases(DB)

    with st.expander('ข้อมูลตัวอย่าง', expanded=cases.empty):
        st.write(f'นำเข้าเคสทดสอบจาก `{TEST_CASES.relative_to(ROOT)}` (50 เคส) เพื่อทดลองระบบและดูรายงาน')
        c1, c2 = st.columns(2)
        if c1.button('นำเข้าเคสทดสอบทั้งหมด', disabled=not TEST_CASES.exists()):
            import_test_cases(st.progress(0.0))
            st.rerun()
        confirm = c2.checkbox('ยืนยันว่าจะลบข้อมูลทั้งหมด')
        if c2.button('ล้างข้อมูลทั้งหมด', disabled=not confirm):
            store.clear_all(DB)
            st.session_state.pop('current', None)
            st.rerun()

    if cases.empty:
        st.info('ยังไม่มีเคสในระบบ')
        return

    counts = cases.status.value_counts()
    cols = st.columns(4)
    for col, name in zip(cols, ['พร้อมออก Invoice', 'ผ่านแบบมีเงื่อนไข', 'รอยืนยัน', 'ตีกลับแก้ไข']):
        col.metric(name, int(counts.get(name, 0)))

    statuses = st.multiselect('กรองตามสถานะ', sorted(cases.status.unique()), default=sorted(cases.status.unique()))
    view = cases[cases.status.isin(statuses)]
    table = view[['case_key', 'request_date', 'warehouse', 'vendor', 'total', 'status', 'note']].rename(columns={
        'case_key': 'เลขที่ Memo', 'request_date': 'วันที่ขอ Invoice', 'warehouse': 'คลัง', 'vendor': 'Vendor',
        'total': 'ยอดรวม', 'status': 'สถานะ', 'note': 'หมายเหตุ'})
    st.dataframe(table, hide_index=True, use_container_width=True,
                 column_config={'ยอดรวม': st.column_config.NumberColumn(format='%.2f')})

    st.subheader('ดูรายละเอียดเคส')
    key = st.selectbox('เลือกเคส', view.case_key.tolist())
    if key:
        c = cases.set_index('case_key').loc[key]
        processed = {'docs': json.loads(c.docs_json), 'result': json.loads(c.result_json),
                     'summary': {**c.to_dict(), 'case_key': key}, 'warnings': [],
                     'sources': {}}
        show_result(processed, case_key=key, current_status=c.status, note=c.note)


def page_report():
    st.header('3. รายงานการขายเศษซากรายเดือน')
    cases = store.load_cases(DB)
    months = sorted(cases.month.dropna().unique(), reverse=True)
    if not months:
        st.info('ยังไม่มีข้อมูล ไปที่เมนู "รายการเคสทั้งหมด" เพื่อนำเข้าเคสทดสอบ หรือตรวจเอกสารก่อน')
        return
    month = st.selectbox('เดือน', months)
    rep = report.build_report(cases, month)
    st.caption('นับเฉพาะเคสสถานะ ' + ' และ '.join(f'"{s}"' for s in REPORTABLE_STATUSES))

    k = rep['kpi']
    c1, c2, c3, c4 = st.columns(4)
    c1.metric('จำนวนเคสที่ขาย', k['cases'])
    c2.metric('ยอดก่อน VAT (บาท)', money(k['subtotal']))
    c3.metric('VAT (บาท)', money(k['vat']))
    c4.metric('ยอดรวม (บาท)', money(k['total']))

    st.download_button('⬇️ ดาวน์โหลดรายงาน Excel', report.to_excel(rep),
                       file_name=f'scrap_sales_report_{month}.xlsx',
                       mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    money_cols = {c: st.column_config.NumberColumn(format='%.2f') for c in ['ยอดก่อน VAT', 'VAT', 'ยอดรวม', 'ยอดขาย']}
    left, right = st.columns(2)
    with left:
        st.subheader('ยอดขายตามคลัง')
        st.bar_chart(rep['by_warehouse'], x='คลัง', y='ยอดรวม', horizontal=True)
        st.dataframe(rep['by_warehouse'], hide_index=True, use_container_width=True, column_config=money_cols)
    with right:
        st.subheader('ยอดขายตาม Vendor')
        st.bar_chart(rep['by_vendor'], x='Vendor', y='ยอดรวม', horizontal=True)
        st.dataframe(rep['by_vendor'], hide_index=True, use_container_width=True, column_config=money_cols)

    st.subheader('ขายรายการอะไรบ้าง')
    st.dataframe(rep['by_item'], hide_index=True, use_container_width=True, column_config=money_cols)
    with st.expander('รายการขายทั้งหมด (ทุกบรรทัด)'):
        st.dataframe(rep['items'], hide_index=True, use_container_width=True)
    with st.expander('สถานะเคสทั้งหมดในเดือนนี้ (รวมเคสที่ยังไม่ผ่าน)'):
        st.dataframe(rep['status_count'], hide_index=True)


# ------------------------------------------------------------------ main
st.sidebar.title('🧾 ตรวจเอกสารขายเศษซาก')
st.sidebar.caption('Document Intelligence · DS660 (เวอร์ชันฟรี: pdfplumber + rules)')
bootstrap_demo_data()
st.sidebar.info('ข้อมูลทั้งหมดในระบบเป็นข้อมูลจำลองเพื่อการศึกษา กรุณาอย่า upload เอกสารจริงของบริษัท', icon='ℹ️')
PAGES = {'1. ตรวจเอกสาร': page_check, '2. รายการเคสทั้งหมด': page_cases, '3. รายงานรายเดือน': page_report}
choice = st.sidebar.radio('เมนู', list(PAGES))
PAGES[choice]()
