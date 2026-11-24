"""
ระบบตรวจเอกสารขายเศษซาก v2 (Claude Haiku 5.5 + กฎ C1-C12)

run:  python -m streamlit run app/app_v2.py

Roles: requester (ส่งเอกสาร/ดูสถานะ), accountant (คิวตรวจ/อนุมัติ/ส่งเมล/รายงาน), admin (accountant + ผู้ใช้/log)
"""
import html
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import emailer  # noqa: E402
import settings  # noqa: E402
import store2  # noqa: E402

TZ = ZoneInfo(settings.EMAIL_TIMEZONE)
ROLE_TH = {'requester': 'ผู้ขอ', 'accountant': 'บัญชี', 'admin': 'ผู้ดูแลระบบ'}
STATUS_TH = {
    'PROCESSING': '⏳ กำลังตรวจ', 'RETURNED': '↩️ ตีกลับให้แก้ไข', 'QUEUE': '📥 รอบัญชีตรวจ',
    'APPROVED': '✅ บัญชีอนุมัติแล้ว (ยังไม่ส่งเมล)', 'EMAILED': '📧 ส่งเมลแล้ว', 'ERROR': '❗ ระบบอ่านไม่สำเร็จ',
}
AI_TH = {'PASS': '🟢 ผ่าน', 'CONDITIONAL': '🟡 ผ่านแบบมีเงื่อนไข', 'REJECT': '🔴 ไม่ผ่าน'}
CHECK_ICON = {'PASS': '✅', 'WARN': '⚠️', 'FAIL': '❌', 'SKIP': '➖'}
ALLOWED_EXT = ['pdf', 'jpg', 'jpeg', 'png']

st.set_page_config(page_title='ตรวจเอกสารขายเศษซาก', page_icon='📄', layout='wide')
store2.init()


def thai_time(iso):
    if not iso:
        return '-'
    return datetime.fromisoformat(iso).astimezone(TZ).strftime('%d/%m/%Y %H:%M')


def money(v):
    return '-' if v in (None, '') else f'{float(v):,.2f}'


# ====================================================================== login
def login_screen():
    st.title('📄 ระบบตรวจเอกสารขายเศษซาก')
    st.caption('เข้าสู่ระบบด้วยรหัสพนักงาน (ครั้งแรกใช้รหัสผ่าน 12345 แล้วระบบจะให้ตั้งใหม่)')
    with st.form('login'):
        uid = st.text_input('รหัสพนักงาน', placeholder='เช่น E2001')
        pw = st.text_input('รหัสผ่าน', type='password')
        if st.form_submit_button('เข้าสู่ระบบ', type='primary'):
            u = store2.login(uid, pw)
            if u:
                st.session_state.user = u
                st.rerun()
            st.error('รหัสพนักงานหรือรหัสผ่านไม่ถูกต้อง')


def change_password_screen(u, forced):
    st.subheader('ตั้งรหัสผ่านใหม่' + (' (ต้องตั้งก่อนใช้งานครั้งแรก)' if forced else ''))
    with st.form('pw'):
        p1 = st.text_input('รหัสผ่านใหม่ (อย่างน้อย 8 ตัว)', type='password')
        p2 = st.text_input('ยืนยันรหัสผ่านใหม่', type='password')
        if st.form_submit_button('บันทึก', type='primary'):
            if len(p1) < 8:
                st.error('รหัสผ่านต้องยาวอย่างน้อย 8 ตัว')
            elif p1 != p2:
                st.error('รหัสผ่านสองช่องไม่ตรงกัน')
            elif p1 == store2.DEFAULT_PASSWORD:
                st.error('ห้ามใช้รหัสผ่านเริ่มต้น')
            else:
                store2.set_password(u['employee_id'], p1)
                store2.log('', u['employee_id'], 'password_changed')
                u['must_change'] = 0
                st.session_state.change_pw = False
                st.success('เปลี่ยนรหัสผ่านแล้ว')
                st.rerun()


# ====================================================================== shared case view
def page_image(case_id, file, page_no):
    p = store2.UPLOADS / case_id / file
    if not p.exists():
        return None
    if p.suffix.lower() == '.pdf':
        import pypdfium2 as pdfium
        return pdfium.PdfDocument(str(p))[page_no - 1].render(scale=1.5).to_pil()
    from PIL import Image
    return Image.open(p)


def show_result(cs, show_pages=True):
    r = cs['result'] or {}
    if 'error' in r:
        st.error(f"ระบบอ่านเอกสารไม่สำเร็จ: {r['error']}")
        return
    st.markdown(f"**ผล AI + กฎ:** {AI_TH.get(cs['ai_decision'], '-')} &nbsp;|&nbsp; **Memo:** {cs['memo_no'] or '-'} "
                f"&nbsp;|&nbsp; **ยอดรวม:** {money(cs['total'])} บาท &nbsp;|&nbsp; **จำนวนหน้า:** {cs['pages'] or '-'}")
    for a in r.get('alerts', []):
        st.warning('🚨 ' + a)
    if r.get('skipped_files'):
        st.info('ไฟล์ที่ระบบไม่อ่าน (นามสกุลไม่รองรับ): ' + ', '.join(r['skipped_files']))
    rows = [{'': CHECK_ICON.get(c['status'], ''), 'กฎ': c['id'], 'เรื่อง': c.get('name', ''),
             'ผล': c['status'], 'รายละเอียด': c.get('detail', '')} for c in r.get('checks', [])]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch',
                 column_config={'รายละเอียด': st.column_config.TextColumn(width='large')})
    if not show_pages or not cs['read']:
        return
    import process
    with st.expander('เอกสารที่ระบบพบ (แยกตามประเภท) และดูหน้าเอกสาร'):
        docs = process.documents_found(cs['read'])
        st.dataframe(pd.DataFrame([{'ประเภท': emailer.DOC_TH.get(t, t), 'ไฟล์': f, 'หน้า': ', '.join(map(str, p))}
                                   for t, f, p in docs]), hide_index=True, width='stretch')
        pages = cs['read']['pages']
        labels = [f"{p['file']} หน้า {p['page_no']} — {emailer.DOC_TH.get(p['label'], p['label'])}" for p in pages]
        i = st.selectbox('เลือกหน้าที่ต้องการดู', range(len(labels)), format_func=lambda k: labels[k],
                         key=f"pv_{cs['case_id']}")
        img = page_image(cs['case_id'], pages[i]['file'], pages[i]['page_no'])
        if img is None:
            st.info('ไฟล์ต้นฉบับของเคสนี้ไม่อยู่บนเซิร์ฟเวอร์แล้ว (เซิร์ฟเวอร์รีสตาร์ต) '
                    + (f"ดูได้ที่ [Google Drive]({cs['drive_url']})" if (cs['drive_url'] or '').startswith('http')
                       else 'ให้ผู้ขออัปโหลดใหม่ถ้าต้องดูหน้าเอกสาร'))
        else:
            st.image(img, width=700)
    with st.expander('ข้อมูลที่ AI อ่านได้ (ดิบ)'):
        st.json(cs['read']['docs'], expanded=False)


def show_audit(case_id):
    with st.expander('ประวัติการทำงานของเคสนี้ (log)'):
        st.dataframe(pd.DataFrame([{'เวลา': thai_time(a['time_utc']), 'ผู้ทำ': store2.user_name(a['user_id']),
                                    'การกระทำ': a['action'], 'รายละเอียด': a['detail']}
                                   for a in store2.audit(case_id)]), hide_index=True, width='stretch')


def case_table(rows, extra=()):
    df = pd.DataFrame([{
        'เคส': c['case_id'], 'ส่งเมื่อ': thai_time(c['created_at']), 'ผู้ขอ': store2.user_name(c['requester_id']),
        'Memo': c['memo_no'] or c['memo_hint'] or '-', 'ผล AI': AI_TH.get(c['ai_decision'], '-'),
        'สถานะ': STATUS_TH.get(c['status'], c['status']), 'ยอดรวม': money(c['total']),
        **{k: f(c) for k, f in extra}} for c in rows])
    st.dataframe(df, hide_index=True, width='stretch')


# ====================================================================== requester
def page_submit(u):
    st.header('ส่งเอกสารขอออกใบแจ้งหนี้')
    st.caption('อัปโหลดเอกสารทั้งชุด (PDF หรือรูปถ่าย) จะรวมหลายเอกสารในไฟล์เดียว หรือแยกไฟล์ก็ได้ ตั้งชื่อไฟล์แบบไหนก็ได้')
    with st.expander('เอกสารที่ต้องมี'):
        st.markdown('- Memo ขออนุมัติขาย (ที่อนุมัติแล้ว)\n- ภาพการขาย\n- ใบขออนุญาตนำของออก\n- ใบ กอ.2\n'
                    '- ใบชั่งน้ำหนัก\n- ใบจ่ายเงิน (หรือใบรับสินค้า)\n- หลักฐานการโอนเงิน/สลิป\n'
                    '- แบบฟอร์มขอออกใบแจ้งหนี้\n- สัญญาซื้อขาย (ถ้ามี)')
    with st.form('submit', clear_on_submit=True):
        memo_hint = st.text_input('เลขที่ memo (ถ้าทราบ)', placeholder='เช่น ABC-001/69')
        note = st.text_input('หมายเหตุถึงบัญชี (ถ้ามี)', placeholder='เช่น รอบที่ 2 ของ memo นี้')
        files = st.file_uploader('ไฟล์เอกสาร', type=ALLOWED_EXT, accept_multiple_files=True)
        go = st.form_submit_button('ส่งให้ระบบตรวจ', type='primary')
    if not go:
        return
    if not files:
        st.error('ยังไม่ได้เลือกไฟล์')
        return
    case_id = store2.new_case_id()
    folder = store2.UPLOADS / case_id
    folder.mkdir(parents=True, exist_ok=True)
    for f in files:
        (folder / Path(f.name).name).write_bytes(f.getbuffer())
    store2.create_case(case_id, u['employee_id'], memo_hint, note)
    import process
    with st.spinner('AI กำลังอ่านทุกหน้าและตรวจตามกฎ C1-C12 (ประมาณ 10-60 วินาที)...'):
        try:
            res = process.run(case_id)
        except Exception as e:
            st.error(f'ระบบอ่านเอกสารไม่สำเร็จ ({e}) เคส {case_id} ถูกบันทึกไว้ให้บัญชีดูแล้ว')
            return
    msg = settings.ROUTING[res['decision']][1]
    (st.error if res['decision'] == 'REJECT' else st.success)(f'เคส {case_id}: {AI_TH[res["decision"]]} → {msg}')
    st.session_state.open_case = case_id
    show_result(store2.get(case_id), show_pages=False)


def page_my_cases(u):
    st.header('เคสของฉัน')
    rows = store2.cases('requester_id=?', (u['employee_id'],))[::-1]
    if not rows:
        st.info('ยังไม่มีเคส')
        return
    case_table(rows)
    cid = st.selectbox('เปิดดูเคส', [c['case_id'] for c in rows],
                       index=next((i for i, c in enumerate(rows) if c['case_id'] == st.session_state.get('open_case')), 0))
    cs = store2.get(cid)
    st.subheader(f"{cid} — {STATUS_TH.get(cs['status'])}")
    if cs['final_reason'] and cs['final_decision'] == 'RETURNED':
        st.error(f"บัญชีตีกลับ: {cs['final_reason']} (โดย {store2.user_name(cs['reviewed_by'])})")
    show_result(cs, show_pages=False)
    if cs['status'] == 'RETURNED' and settings.REQUESTER_CAN_FORCE_CONDITIONAL and not cs['final_decision']:
        st.markdown('**ถ้าคิดว่าระบบอ่านผิด** ส่งให้บัญชีพิจารณาได้ (ต้องให้เหตุผล) หรือแก้เอกสารแล้วส่งเคสใหม่')
        with st.form('appeal'):
            why = st.text_area('เหตุผลที่ขอให้บัญชีพิจารณา')
            if st.form_submit_button('ส่งให้บัญชีพิจารณา'):
                if not why.strip():
                    st.error('ต้องใส่เหตุผล')
                else:
                    store2.update(cid, status='QUEUE', requester_appeal=why.strip())
                    store2.log(cid, u['employee_id'], 'appeal', why.strip())
                    st.success('ส่งเข้าคิวบัญชีแล้ว')
                    st.rerun()
    show_audit(cid)


# ====================================================================== accounting
def page_queue(u):
    st.header('คิวตรวจของบัญชี')
    q = store2.cases("status IN ('QUEUE','APPROVED','ERROR')")          # oldest first = first come first served
    c1, c2, c3 = st.columns(3)
    c1.metric('รอตรวจ', sum(c['status'] == 'QUEUE' for c in q))
    c2.metric('⚠️ มีเงื่อนไข / ผู้ขอโต้แย้ง', sum(c['status'] == 'QUEUE' and
                                              (c['ai_decision'] != 'PASS' or bool(c['requester_appeal'])) for c in q))
    c3.metric('อนุมัติแล้ว รอส่งเมล', sum(c['status'] == 'APPROVED' for c in q))
    if not q:
        st.success('ไม่มีเคสค้าง')
        return
    case_table(q, extra=[('ผู้ขอโต้แย้ง', lambda c: '📝' if c['requester_appeal'] else '')])
    cid = st.selectbox('เปิดเคส (เรียงตามเวลาที่ส่ง เก่าสุดก่อน)', [c['case_id'] for c in q])
    review_case(u, store2.get(cid))


def review_case(u, cs):
    cid = cs['case_id']
    st.subheader(f"{cid} — {STATUS_TH.get(cs['status'])}")
    st.caption(f"ผู้ขอ {store2.user_name(cs['requester_id'])} | ส่งเมื่อ {thai_time(cs['created_at'])} | "
               f"memo ที่ผู้ขอกรอก: {cs['memo_hint'] or '-'} | หมายเหตุ: {cs['note'] or '-'} | "
               f"ค่า AI {cs['ai_cost_thb'] or 0:.2f} บาท, {cs['ai_seconds'] or 0:.0f} วินาที")
    if cs['requester_appeal']:
        st.warning(f"📝 ระบบตีกลับ แต่ผู้ขอขอให้พิจารณา: {cs['requester_appeal']}")
    show_result(cs)

    inv = cs['invoice'] or {}
    if cs['status'] in ('QUEUE', 'ERROR'):
        st.markdown('### ร่างข้อมูลใบแจ้งหนี้ (แก้ได้)')
        with st.form(f'inv_{cid}'):
            a, b = st.columns(2)
            inv['memo_no'] = a.text_input('เลขที่ memo', inv.get('memo_no', ''))
            inv['sale_date'] = b.text_input('วันที่ขอ/วันที่ขาย', inv.get('sale_date', ''))
            inv['customer_name'] = a.text_input('ชื่อลูกค้า', inv.get('customer_name', ''))
            inv['customer_tax_id'] = b.text_input('เลขผู้เสียภาษีลูกค้า', inv.get('customer_tax_id', ''))
            inv['items'] = st.text_area('รายการ', inv.get('items', ''), height=70)
            a, b, c = st.columns(3)
            inv['quantity'] = a.number_input('ปริมาณ', value=float(inv.get('quantity') or 0))
            inv['unit'] = b.text_input('หน่วย', inv.get('unit', ''))
            inv['weight_kg'] = c.number_input('น้ำหนักจากใบชั่ง (kg)', value=float(inv.get('weight_kg') or 0))
            inv['subtotal'] = a.number_input('ยอดก่อน VAT', value=float(inv.get('subtotal') or 0), format='%.2f')
            inv['vat'] = b.number_input('VAT', value=float(inv.get('vat') or 0), format='%.2f')
            inv['total'] = c.number_input('ยอดรวม', value=float(inv.get('total') or 0), format='%.2f')
            inv['payment_ref'] = a.text_input('เลขอ้างอิงการโอน', inv.get('payment_ref', ''))
            inv['warehouse'] = b.text_input('คลัง', inv.get('warehouse', ''))
            st.markdown('**การตัดสินของบัญชี**')
            options = ['PASS', 'CONDITIONAL', 'RETURNED']
            default = {'PASS': 0, 'CONDITIONAL': 1}.get(cs['ai_decision'], 2)
            dec = st.radio('ผล', options, index=default, horizontal=True,
                           format_func={'PASS': '✅ อนุมัติ (ผ่าน)', 'CONDITIONAL': '🟡 อนุมัติแบบมีเงื่อนไข',
                                        'RETURNED': '↩️ ตีกลับให้ผู้ขอแก้ไข'}.get)
            reason = st.text_area('เหตุผล (บังคับเมื่อมีเงื่อนไขหรือตีกลับ)')
            if st.form_submit_button('บันทึกการตัดสิน', type='primary'):
                if dec != 'PASS' and not reason.strip():
                    st.error('ต้องใส่เหตุผล')
                    return
                if abs(inv['subtotal'] + inv['vat'] - inv['total']) > 1:
                    st.warning('หมายเหตุ: ยอดก่อน VAT + VAT ไม่เท่ากับยอดรวม')
                store2.update(cid, invoice_json=inv, final_decision=dec, final_reason=reason.strip(),
                              reviewed_by=u['employee_id'], reviewed_at=store2.now(),
                              status='RETURNED' if dec == 'RETURNED' else 'APPROVED',
                              subtotal=inv['subtotal'], total=inv['total'], memo_no=inv['memo_no'])
                store2.log(cid, u['employee_id'], f'decision_{dec}', reason.strip())
                if dec != 'RETURNED':
                    save_to_drive(cid, inv['memo_no'], u)
                sync_sheet_later()
                st.rerun()
    elif cs['status'] == 'APPROVED':
        st.success(f"อนุมัติ: {emailer.STATUS_TH.get(cs['final_decision'])} โดย {store2.user_name(cs['reviewed_by'])} "
                   f"เมื่อ {thai_time(cs['reviewed_at'])}" + (f" | เหตุผล: {cs['final_reason']}" if cs['final_reason'] else ''))
        if cs['drive_url'] == 'UPLOADING':
            st.info('⏳ กำลังอัปโหลดเอกสารเข้า Google Drive (กดรีเฟรชหน้าเพื่อดูสถานะ)')
        elif cs['drive_url']:
            st.markdown(f"📁 เก็บใน Google Drive แล้ว: [เปิดโฟลเดอร์]({cs['drive_url']})")
        elif st.button('อัปโหลดเข้า Google Drive อีกครั้ง'):
            save_to_drive(cid, inv.get('memo_no'), u)
            st.rerun()
        email_section(u, cs)
    show_audit(cid)


def sync_sheet_later():
    """Refresh the Google Sheet report in the background; failures only go to the log."""
    import threading

    def job():
        try:
            import sheet_report
            sheet_report.sync()
        except Exception as e:
            store2.log('', 'system', 'sheet_failed', str(e)[:300])

    threading.Thread(target=job, daemon=True).start()


def save_to_drive(cid, memo_no, u):
    """Upload in the background (large scans take a minute); the accountant can keep working."""
    import threading

    def job():
        try:
            import drive_store
            files = store2.case_files(cid)
            if not files:
                raise RuntimeError('ไม่พบไฟล์ของเคสบนเซิร์ฟเวอร์ (อาจถูกล้างตอนรีสตาร์ต)')
            url = drive_store.upload_case(cid, memo_no, files)
            store2.update(cid, drive_url=url)
            store2.log(cid, u['employee_id'], 'drive_upload', url)
            sync_sheet_later()
        except Exception as e:
            store2.update(cid, drive_url='')
            store2.log(cid, u['employee_id'], 'drive_failed', str(e)[:300])

    store2.update(cid, drive_url='UPLOADING')
    store2.log(cid, u['employee_id'], 'drive_upload_started')
    threading.Thread(target=job, daemon=True).start()


def summary_for_email(cs):
    import process
    inv = cs['invoice'] or {}
    n_round = 1 + sum(1 for c in store2.cases("status IN ('APPROVED','EMAILED') AND memo_key=? AND created_at<?",
                                              (cs['memo_key'] or '', cs['created_at'])))
    return emailer.CaseSummary(
        case_id=cs['case_id'], memo_no=inv.get('memo_no', ''), round_label=f'รอบ {n_round}',
        sale_date=inv.get('sale_date', ''), items=inv.get('items', ''), warehouse=inv.get('warehouse', ''),
        weight_kg=float(inv.get('weight_kg') or 0), subtotal=float(inv.get('subtotal') or 0),
        vat=float(inv.get('vat') or 0), total=float(inv.get('total') or 0), vendor_name=inv.get('customer_name', ''),
        vendor_tax_id=inv.get('customer_tax_id', ''), payment_ref=inv.get('payment_ref', ''),
        requester=store2.user_name(cs['requester_id']), status=cs['final_decision'],
        condition_reason=cs['final_reason'] or '', approved_by=store2.user_name(cs['reviewed_by']),
        approved_at=datetime.fromisoformat(cs['reviewed_at']) if cs['reviewed_at'] else None,
        documents=process.documents_found(cs['read']) if cs['read'] else [],
        attachments=store2.case_files(cs['case_id']),
        warnings=(cs['result'] or {}).get('alerts', []))


def email_section(u, cs):
    st.markdown('### ร่างอีเมลถึงฝ่ายลูกหนี้ (ยังไม่ส่ง จนกว่าจะกดปุ่ม)')
    c = summary_for_email(cs)
    d = emailer.build_draft(c)
    key = cs['case_id']
    to = st.multiselect('ผู้รับ (เลือกได้เฉพาะรายชื่อที่อนุญาต)', settings.EMAIL_TO, default=d.to, key=f'to_{key}')
    subject = st.text_input('หัวข้อ', d.subject, key=f'sub_{key}')
    body = st.text_area('เนื้อหา (แก้ได้)', d.text, height=320, key=f'body_{key}')
    st.caption('ไฟล์แนบ: ' + (', '.join(p.name for p in d.attachments) or '-') +
               (f" | ไม่แนบเพราะเกินขนาด: {', '.join(d.skipped_attachments)}" if d.skipped_attachments else ''))
    confirm = st.checkbox('ฉันอ่านร่างแล้ว ยืนยันส่ง', key=f'cf_{key}')
    if st.button('📧 ส่งเมล', type='primary', disabled=not confirm, key=f'send_{key}'):
        d.to, d.subject, d.text = to, subject, body
        if body != emailer.build_draft(c).text:            # edited -> send the edited text as the HTML part too
            d.html = '<div style="white-space:pre-wrap;font-family:sans-serif">' + html.escape(body) + '</div>'
        try:
            with st.spinner('กำลังส่งเมลพร้อมไฟล์แนบ (ไฟล์ใหญ่อาจใช้ 1-2 นาที) อย่าปิดหน้านี้...'):
                emailer.send(c, d, sent_by=u['name'], user_role=u['role'], confirmed=confirm)
        except emailer.SendRefused as e:
            st.error(f'ไม่ส่ง: {e}')
            return
        except Exception as e:
            store2.log(key, u['employee_id'], 'email_failed', str(e)[:300])
            st.error(f'ส่งไม่สำเร็จ: {e}')
            return
        store2.update(key, status='EMAILED', email_subject=subject, email_body=body,
                      email_sent_by=u['employee_id'], email_sent_at=store2.now())
        store2.log(key, u['employee_id'], 'email_sent', 'to=' + ','.join(to))
        sync_sheet_later()
        st.success('ส่งเมลแล้ว และบันทึก log แล้ว')
        st.rerun()


def page_all_cases(u):
    st.header('เคสทั้งหมด')
    rows = store2.cases()[::-1]
    if not rows:
        st.info('ยังไม่มีเคส')
        return
    status = st.multiselect('กรองสถานะ', list(STATUS_TH), format_func=STATUS_TH.get)
    rows = [c for c in rows if not status or c['status'] in status]
    case_table(rows, extra=[('ส่งเมลโดย', lambda c: store2.user_name(c['email_sent_by']) if c['email_sent_by'] else ''),
                            ('ส่งเมลเมื่อ', lambda c: thai_time(c['email_sent_at']) if c['email_sent_at'] else '')])
    if rows:
        cid = st.selectbox('เปิดดูเคส', [c['case_id'] for c in rows])
        review_case(u, store2.get(cid))


# ====================================================================== report
def page_report(u):
    st.header('รายงานตาม memo และสรุปรายเดือน')
    import cloud_conf
    sid = cloud_conf.get('sheet_id')
    a, b = st.columns([3, 1])
    if sid:
        a.markdown(f'📊 Google Sheet (ใช้ต่อกับ Looker Studio ได้): '
                   f'[เปิด Sheet](https://docs.google.com/spreadsheets/d/{sid})')
    if b.button('อัปเดต Google Sheet ตอนนี้'):
        try:
            import sheet_report
            with st.spinner('กำลังอัปเดต...'):
                url = sheet_report.sync()
            st.success(f'อัปเดตแล้ว: {url}')
        except Exception as e:
            st.error(f'อัปเดตไม่สำเร็จ: {e}')
    rows = store2.cases()
    if not rows:
        st.info('ยังไม่มีข้อมูล')
        return
    df = pd.DataFrame(rows)
    df['month'] = pd.to_datetime(df.created_at).dt.tz_convert(TZ).dt.strftime('%Y-%m')
    done = df[df.status.isin(['APPROVED', 'EMAILED'])]

    st.subheader('ยอดขายสะสมตาม memo (เฉพาะรอบที่บัญชีอนุมัติ)')
    memo_rows = []
    for key, g in done.groupby('memo_key'):
        approved_total = None
        for r in g.read:
            m = (r or {}).get('docs', {}).get('memo') or []
            approved_total = approved_total or next((x.get('approved_total_thb') for x in m if x.get('approved_total_thb')), None)
        sold = g.subtotal.fillna(0).sum()
        memo_rows.append({'Memo': g.memo_no.dropna().iloc[0] if g.memo_no.notna().any() else key, 'จำนวนรอบ': len(g),
                          'มูลค่าที่ memo อนุมัติ': money(approved_total), 'ขายแล้ว (ก่อน VAT)': money(sold),
                          'คงเหลือ': money(approved_total - sold) if approved_total else '-',
                          'รอบล่าสุด': thai_time(g.created_at.max())})
    st.dataframe(pd.DataFrame(memo_rows), hide_index=True, width='stretch')

    st.subheader('สรุปรายเดือน')
    month = df.groupby('month').agg(
        เคสทั้งหมด=('case_id', 'count'),
        AI_ผ่าน=('ai_decision', lambda s: (s == 'PASS').sum()),
        AI_มีเงื่อนไข=('ai_decision', lambda s: (s == 'CONDITIONAL').sum()),
        AI_ไม่ผ่าน=('ai_decision', lambda s: (s == 'REJECT').sum()),
        บัญชีอนุมัติ=('status', lambda s: s.isin(['APPROVED', 'EMAILED']).sum()),
        ส่งเมลแล้ว=('status', lambda s: (s == 'EMAILED').sum()),
        ค่า_AI_บาท=('ai_cost_thb', 'sum'), เวลาAIเฉลี่ย_วินาที=('ai_seconds', 'mean')).reset_index()
    st.dataframe(month.round(2), hide_index=True, width='stretch')
    st.bar_chart(month.set_index('month')[['AI_ผ่าน', 'AI_มีเงื่อนไข', 'AI_ไม่ผ่าน']], stack=True)

    st.subheader('กฎที่พบปัญหาบ่อย')
    hits = {}
    for r in df.result:
        for c in (r or {}).get('checks', []):
            if c['status'] in ('FAIL', 'WARN'):
                hits[f"{c['id']} {c.get('name', '')}"] = hits.get(f"{c['id']} {c.get('name', '')}", 0) + 1
    if hits:
        st.bar_chart(pd.Series(hits, name='จำนวนเคส').sort_values(ascending=False))
    st.download_button('ดาวน์โหลดรายการเคส (CSV)',
                       df.drop(columns=['result_json', 'read_json', 'invoice_json', 'result', 'read', 'invoice',
                                        'email_body']).to_csv(index=False).encode('utf-8-sig'),
                       'cases.csv', 'text/csv')


# ====================================================================== admin
def page_admin(u):
    st.header('ผู้ใช้และ log')
    us = store2.users()
    st.dataframe(pd.DataFrame(us), hide_index=True, width='stretch')
    with st.form('admin_user'):
        a, b = st.columns(2)
        who = a.selectbox('ผู้ใช้', [x['employee_id'] for x in us])
        role = b.selectbox('บทบาท', list(ROLE_TH), format_func=ROLE_TH.get)
        c1, c2 = st.columns(2)
        if c1.form_submit_button('เปลี่ยนบทบาท'):
            store2.set_role(who, role)
            store2.log('', u['employee_id'], 'set_role', f'{who}->{role}')
            st.rerun()
        if c2.form_submit_button('รีเซ็ตรหัสผ่านเป็น 12345'):
            store2.set_password(who, store2.DEFAULT_PASSWORD, must_change=True)
            store2.log('', u['employee_id'], 'reset_password', who)
            st.success(f'รีเซ็ตรหัสผ่าน {who} แล้ว (ต้องตั้งใหม่ตอน login)')
    st.subheader('log ทั้งระบบ (500 รายการล่าสุด)')
    st.dataframe(pd.DataFrame([{'เวลา': thai_time(a['time_utc']), 'เคส': a['case_id'], 'ผู้ทำ': a['user_id'],
                                'การกระทำ': a['action'], 'รายละเอียด': a['detail']} for a in store2.audit()]),
                 hide_index=True, width='stretch')


# ====================================================================== main
def main():
    u = st.session_state.get('user')
    if not u:
        login_screen()
        return
    if u['must_change']:
        change_password_screen(u, forced=True)
        return
    pages = {'requester': {'ส่งเอกสารใหม่': page_submit, 'เคสของฉัน': page_my_cases},
             'accountant': {'คิวตรวจ': page_queue, 'เคสทั้งหมด': page_all_cases, 'รายงาน': page_report,
                            'ส่งเอกสารใหม่': page_submit, 'เคสของฉัน': page_my_cases}}
    pages['admin'] = {**pages['accountant'], 'ผู้ใช้และ log': page_admin}
    with st.sidebar:
        st.markdown(f"**{u['name']}** ({u['employee_id']})  \n{ROLE_TH.get(u['role'], u['role'])} · {u['department']}")
        choice = st.radio('เมนู', list(pages[u['role']]))
        st.divider()
        if st.button('เปลี่ยนรหัสผ่าน'):
            st.session_state.change_pw = True
        if st.button('ออกจากระบบ'):
            store2.log('', u['employee_id'], 'logout')
            st.session_state.clear()
            st.rerun()
        st.caption(f'AI: {settings.AI_MODEL} อ่านเอกสาร | การตัดสินสุดท้ายเป็นของบัญชี')
    if st.session_state.get('change_pw'):
        change_password_screen(u, forced=False)
        if st.button('ยกเลิก'):
            st.session_state.change_pw = False
            st.rerun()
        return
    pages[u['role']][choice](u)


main()
