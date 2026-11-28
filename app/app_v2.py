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
try:
    store2.init()
except RuntimeError as e:
    st.error(f'⚠️ ระบบยังเปิดไม่ได้: {e}')
    st.stop()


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
# The document checklist shown to requesters: (type, name, required, what to include, file-name keywords).
# Ticks from file names are only a guide; the real check is the AI reading every page after sending (rule C1).
CHECKLIST = [
    ('invoice_request', 'แบบฟอร์มขอออกใบแจ้งหนี้', True, 'ฟอร์ม Share Service Center ที่กรอกครบ',
     ['แบบฟอร์ม', 'แจ้งหนี้', 'invoice', 'ขอออก']),
    ('memo', 'Memo ขออนุมัติขาย', True, 'ฉบับที่มีลายเซ็นและวันที่อนุมัติ', ['memo', 'เมโม', 'ขออนุมัติ']),
    ('payment_voucher', 'ใบจ่ายเงิน (หรือใบรับสินค้า)', True, 'ที่ผู้ซื้อออกให้', ['จ่ายเงิน', 'voucher', 'รับสินค้า', 'goods']),
    ('transfer_slip', 'หลักฐานการโอนเงิน / สลิป', True, 'ครบทุกใบ ถ้าโอนหลายครั้ง', ['สลิป', 'slip', 'โอน', 'transfer', 'advice']),
    ('weight_report', 'ใบชั่งน้ำหนัก', True, 'ครบทุกเที่ยวรถ', ['ชั่ง', 'weight', 'ตาชั่ง']),
    ('gate_pass', 'ใบขออนุญาตนำของออก', True, 'มีลายเซ็นผู้อนุมัตินำออก', ['นำของออก', 'นำออก', 'gate']),
    ('ko2', 'ใบ กอ.2', True, 'เอกสารกำกับการขนส่ง', ['กอ2', 'ko2', 'manifest']),
    ('sale_photo', 'ภาพการขาย', True, 'ภาพวัสดุ การขนย้าย หรือการชั่ง', ['ภาพ', 'รูป', 'photo', 'pic', 'img']),
    ('contract', 'สัญญาซื้อขาย', False, 'ถ้ามี', ['สัญญา', 'contract']),
]
REQUIRED_TYPES = [t for t, _, req, _, _ in CHECKLIST if req]


def _norm(s):
    import re
    return re.sub(r'[\s_\-.()]', '', s.lower())


def guess_from_names(names):
    """{doc type: [file names]} guessed from file names. An image with no keyword is taken as a sale photo."""
    hit = {}
    for n in names:
        key = _norm(n)
        types = [t for t, _, _, _, kws in CHECKLIST if any(_norm(k) in key for k in kws)]
        if not types and Path(n).suffix.lower() in ('.jpg', '.jpeg', '.png'):
            types = ['sale_photo']
        for t in types:
            hit.setdefault(t, []).append(n)
    return hit


def ai_checklist(cs):
    """Checklist from what the AI actually read: which file and page holds each required document."""
    import process
    if not cs.get('read'):
        return
    found = {}
    for t, f, pg in process.documents_found(cs['read']):
        found.setdefault(t, []).append(f"{f} หน้า {', '.join(map(str, pg))}")
    rows = []
    for t, name, req, _, _ in CHECKLIST:
        where = found.get(t)
        if where:
            mark = '✅ พบ'
        elif t == 'payment_voucher' and found.get('goods_receipt'):
            where, mark = found['goods_receipt'], '⚠️ พบใบรับสินค้าแทน'
        else:
            mark = '❌ ไม่พบ' if req else '➖ ไม่มี (ไม่บังคับ)'
        rows.append({'เอกสาร': name + ('' if req else ' (ถ้ามี)'), 'ผลที่ AI อ่านได้': mark,
                     'อยู่ที่': ' · '.join(where or [])})
    st.markdown('**เช็คลิสต์เอกสาร (จาก AI อ่านทุกหน้า)**')
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch',
                 column_config={'อยู่ที่': st.column_config.TextColumn(width='large')})


MAX_UPLOAD_MB = 100          # same as server.maxUploadSize in .streamlit/config.toml


def count_pages(files):
    """(total pages, files that cannot be opened) before anything is sent to the AI."""
    import pypdfium2 as pdfium
    total, bad = 0, []
    for f in files:
        if f.name.lower().endswith('.pdf'):
            try:
                total += len(pdfium.PdfDocument(f.getvalue()))
            except Exception:
                bad.append(f.name)
        else:
            total += 1
    return total, bad


def notify_accounting(case_id, appeal=''):
    """One e-mail to every active accountant / admin: a request is waiting. Runs in the background so the
    requester does not wait; the result goes to the case log."""
    if not settings.NOTIFY_ACCOUNTING or store2.get_setting('notify_accounting', '1') != '1':
        return
    import threading

    def job():
        try:
            cs = store2.get(case_id)
            to = sorted({x['email'].strip() for x in store2.users()
                         if x['active'] and x['role'] in ('accountant', 'admin') and (x['email'] or '').strip()})
            decision = AI_TH.get(cs['ai_decision'], 'ระบบอ่านเอกสารไม่สำเร็จ ต้องตรวจเอง')
            subject, text, body = emailer.build_notice(case_id, store2.user_name(cs['requester_id']),
                                                       cs['memo_no'] or cs['memo_hint'], decision, cs['total'],
                                                       cs['note'], appeal, settings.APP_URL)
            emailer.send_notice(to, subject, text, body, case_id)
            store2.log(case_id, 'system', 'notify_accounting', f'{len(to)} คน')
        except Exception as e:
            store2.log(case_id, 'system', 'notify_failed', str(e)[:300])

    threading.Thread(target=job, daemon=True).start()


def page_submit(u):
    st.header('ส่งเอกสารขอออกใบแจ้งหนี้')
    st.caption('อัปโหลดเอกสารทั้งชุด (PDF หรือรูปถ่าย) จะรวมหลายเอกสารในไฟล์เดียว หรือแยกไฟล์ก็ได้ ตั้งชื่อไฟล์แบบไหนก็ได้')
    n = st.session_state.setdefault('upload_round', 0)      # a new round clears the form after sending
    a, b = st.columns(2)
    memo_hint = a.text_input('เลขที่ memo (ถ้าทราบ)', placeholder='เช่น ABC-001/69', key=f'memo_{n}')
    note = b.text_input('หมายเหตุถึงบัญชี (ถ้ามี)', placeholder='เช่น รอบที่ 2 ของ memo นี้', key=f'note_{n}')
    with st.expander('ℹ️ ข้อจำกัดของไฟล์ (อ่านก่อนอัปโหลด)'):
        st.markdown(
            f'- รับเฉพาะ **PDF, JPG, PNG** (ไม่รับ .zip, Word, Excel ให้แปลงเป็น PDF ก่อน)\n'
            f'- ไฟล์ละไม่เกิน **{MAX_UPLOAD_MB} MB** · รวมทั้งเคสไม่เกิน **{settings.AI_MAX_PAGES_PER_CASE} หน้า** '
            '(ชุดปกติประมาณ 40–50 หน้า)\n'
            '- รวมทุกเอกสารเป็นไฟล์เดียวได้ แยกไฟล์ก็ได้ ตั้งชื่อไฟล์แบบไหนก็ได้ ลำดับหน้าไม่สำคัญ\n'
            '- **1 ครั้งที่ส่ง = 1 รอบการขาย** อย่ารวมเอกสารของ memo อื่นหรือรอบอื่นมาด้วย (ระบบจะตีกลับ)\n'
            '- ภาพสแกนหรือรูปถ่ายต้อง **ชัด ไม่เอียงมาก ตัวเลขอ่านออก** ถ้าเบลอ AI อาจอ่านยอดเงินผิดแล้วตีกลับ\n'
            '- PDF ที่ตั้งรหัสผ่านไว้ระบบเปิดไม่ได้ ให้ปลดรหัสก่อน')
    files = st.file_uploader('ไฟล์เอกสาร', type=ALLOWED_EXT, accept_multiple_files=True, key=f'files_{n}')
    too_many = False
    if files:
        pages, bad = count_pages(files)
        too_many = pages > settings.AI_MAX_PAGES_PER_CASE
        msg = f'{len(files)} ไฟล์ · รวม {pages} หน้า (สูงสุด {settings.AI_MAX_PAGES_PER_CASE} หน้า)'
        if too_many:
            st.error(msg + ' → เกินขีดจำกัด ให้ตัดหน้าที่ไม่เกี่ยวข้องออก หรือแยกส่งตามรอบการขาย')
        else:
            st.caption('📄 ' + msg)
        if bad:
            st.error('เปิดไฟล์ไม่ได้ (ไฟล์เสียหรือตั้งรหัสผ่าน): ' + ', '.join(bad))
            too_many = True

    # ---- checklist: ticks itself from file names; the requester ticks what is inside a combined file
    guess = guess_from_names([f.name for f in files or []])
    st.markdown('#### เช็คลิสต์เอกสาร')
    st.caption('ระบบติ๊กให้เองจากชื่อไฟล์ ถ้าเอกสารรวมอยู่ในไฟล์อื่น (เช่น ไฟล์ทั้งชุด) ให้ติ๊กเอง '
               '· หลังกดส่ง AI จะอ่านทุกหน้าและยืนยันอีกครั้งว่ามีจริง')
    ready = []
    all_in = bool(files) and st.toggle('เอกสารทุกอย่างรวมอยู่ในไฟล์ที่อัปโหลดแล้ว (ติ๊กทั้งหมด)', key=f'allin_{n}',
                                       help='ใช้เมื่อสแกนทั้งชุดเป็นไฟล์เดียว ชื่อไฟล์จึงบอกไม่ได้ว่ามีอะไรบ้าง')
    cols = st.columns(2)
    for i, (t, name, req, hint, _) in enumerate(CHECKLIST):
        box = cols[i % 2]
        label = f"{name} {'*' if req else '(ถ้ามี)'}"
        if t in guess:
            box.checkbox(label, value=True, disabled=True, key=f'ck_{n}_{t}_auto',
                         help='ติ๊กอัตโนมัติจากชื่อไฟล์')
            box.caption(f"&nbsp;&nbsp;&nbsp;&nbsp;📎 {', '.join(guess[t])}")
            ready.append(t)
        elif all_in:
            box.checkbox(label, value=True, disabled=True, key=f'ck_{n}_{t}_all')
            box.caption(f'&nbsp;&nbsp;&nbsp;&nbsp;{hint}')
            ready.append(t)
        else:
            if box.checkbox(label, key=f'ck_{n}_{t}_manual', help='ติ๊กถ้าเอกสารนี้รวมอยู่ในไฟล์อื่นที่อัปโหลดแล้ว'):
                ready.append(t)
            box.caption(f'&nbsp;&nbsp;&nbsp;&nbsp;{hint}')
    have = sum(t in ready for t in REQUIRED_TYPES)
    st.progress(have / len(REQUIRED_TYPES), text=f'เอกสารบังคับ {have}/{len(REQUIRED_TYPES)} รายการ (* = บังคับ)')
    missing = [name for t, name, req, _, _ in CHECKLIST if req and t not in ready]
    force = True
    if files and missing:
        st.warning('ยังขาด: ' + ', '.join(missing) + ' → ถ้าส่งไปแล้ว AI ไม่พบ ระบบจะตีกลับ (กฎ C1)')
        force = st.checkbox('ส่งต่อได้เลย (มีครบแล้ว แค่ชื่อไฟล์ไม่ตรง หรือจะให้บัญชีพิจารณา)', key=f'force_{n}')

    go = st.button('ส่งให้ระบบตรวจ', type='primary', disabled=not files or not force or too_many)
    if not go:
        return
    case_id = store2.new_case_id()
    folder = store2.UPLOADS / case_id
    folder.mkdir(parents=True, exist_ok=True)
    for f in files:
        (folder / Path(f.name).name).write_bytes(f.getbuffer())
    store2.create_case(case_id, u['employee_id'], memo_hint, note)
    st.session_state.upload_round = n + 1                  # next visit starts with an empty form
    import process
    with st.spinner('AI กำลังอ่านทุกหน้าและตรวจตามกฎ C1-C12 (ประมาณ 10-60 วินาที)...'):
        try:
            res = process.run(case_id)
        except Exception as e:
            notify_accounting(case_id)
            st.error(f'ระบบอ่านเอกสารไม่สำเร็จ ({e}) เคส {case_id} ถูกบันทึกไว้ให้บัญชีดูแล้ว')
            return
    if settings.ROUTING[res['decision']][0] == 'accounting_queue':
        notify_accounting(case_id)
    msg = settings.ROUTING[res['decision']][1]
    (st.error if res['decision'] == 'REJECT' else st.success)(f'เคส {case_id}: {AI_TH[res["decision"]]} → {msg}')
    st.session_state.open_case = case_id
    cs = store2.get(case_id)
    ai_checklist(cs)
    show_result(cs, show_pages=False)
    if st.button('ส่งเอกสารชุดใหม่'):
        st.rerun()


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
    ai_checklist(cs)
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
                    notify_accounting(cid, appeal=why.strip())
                    st.success('ส่งเข้าคิวบัญชีแล้ว')
                    st.rerun()
    show_audit(cid)


# ====================================================================== accounting
def page_queue(u):
    st.header('คิวตรวจของบัญชี')
    q = store2.cases("status IN ('QUEUE','APPROVED','ERROR')")          # oldest first = first come first served
    me = u['employee_id']
    waiting = [c for c in q if c['status'] in ('QUEUE', 'ERROR')]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric('🙋 ยังไม่มีคนรับ', sum(not c['assigned_to'] for c in waiting))
    c2.metric('📌 งานของฉัน (รอตรวจ)', sum(c['assigned_to'] == me for c in waiting))
    c3.metric('⚠️ มีเงื่อนไข / ผู้ขอโต้แย้ง', sum(c['ai_decision'] != 'PASS' or bool(c['requester_appeal']) for c in waiting))
    c4.metric('อนุมัติแล้ว รอส่งเมล', sum(c['status'] == 'APPROVED' for c in q))
    if not q:
        st.success('ไม่มีเคสค้าง')
        return
    if st.session_state.get('claim_msg'):
        st.warning(st.session_state.pop('claim_msg'))
    view = st.radio('แสดง', ['ทั้งหมด', 'ยังไม่มีคนรับ', 'งานของฉัน'], horizontal=True, label_visibility='collapsed',
                    key='queue_view')
    if view == 'ยังไม่มีคนรับ':
        q = [c for c in q if not c['assigned_to'] and c['status'] != 'APPROVED']
    elif view == 'งานของฉัน':
        q = [c for c in q if c['assigned_to'] == me or c['reviewed_by'] == me]
    if not q:
        st.info('ไม่มีเคสในมุมมองนี้')
        return
    case_table(q, extra=[('ผู้รับงาน', lambda c: store2.user_name(c['assigned_to']) if c['assigned_to'] else '🙋 ยังไม่มีคนรับ'),
                         ('ผู้ขอโต้แย้ง', lambda c: '📝' if c['requester_appeal'] else '')])
    ids = [c['case_id'] for c in q]
    if st.session_state.get('queue_case') not in ids:
        st.session_state.queue_case = ids[0]
    cid = st.selectbox('เปิดเคส (เรียงตามเวลาที่ส่ง เก่าสุดก่อน)', ids, key='queue_case')
    review_case(u, store2.get(cid))


def claim_bar(u, cs):
    """Who works on this case. Only the accountant who took it can record the decision. Returns True if that is u."""
    cid, me, owner = cs['case_id'], u['employee_id'], cs['assigned_to']
    if owner == me:
        a, b = st.columns([4, 1])
        a.success(f"📌 คุณรับงานนี้แล้ว เมื่อ {thai_time(cs['assigned_at'])}")
        if b.button('คืนงานเข้าคิว', key=f'rel_{cid}'):
            store2.release(cid, me)
            st.rerun()
        return True
    if not owner:
        a, b = st.columns([4, 1])
        a.info('🙋 ยังไม่มีคนรับงานนี้ กด "รับงาน" ก่อนจึงจะบันทึกการตัดสินได้ (กันสองคนตรวจเคสเดียวกัน)')
        def take():
            if store2.claim(cid, me):             # show the case under "my work" right after taking it
                st.session_state.queue_view, st.session_state.queue_case = 'งานของฉัน', cid
            else:
                st.session_state.claim_msg = 'มีคนรับงานนี้ไปก่อนแล้ว'
        b.button('🙋 รับงาน', type='primary', key=f'claim_{cid}', on_click=take)
        return False
    a, b = st.columns([4, 1])
    a.warning(f"🔒 {store2.user_name(owner)} รับงานนี้อยู่ (ตั้งแต่ {thai_time(cs['assigned_at'])}) ดูได้แต่บันทึกการตัดสินไม่ได้")
    if b.button('ขอรับงานต่อ', key=f'take_{cid}', help='ใช้เมื่อเจ้าของงานลา/ไม่อยู่ ระบบบันทึกใน log'):
        store2.claim(cid, me, take_over=True)
        st.rerun()
    return False


def review_case(u, cs):
    cid = cs['case_id']
    st.subheader(f"{cid} — {STATUS_TH.get(cs['status'])}")
    st.caption(f"ผู้ขอ {store2.user_name(cs['requester_id'])} | ส่งเมื่อ {thai_time(cs['created_at'])} | "
               f"memo ที่ผู้ขอกรอก: {cs['memo_hint'] or '-'} | หมายเหตุ: {cs['note'] or '-'} | "
               f"ค่า AI {cs['ai_cost_thb'] or 0:.2f} บาท, {cs['ai_seconds'] or 0:.0f} วินาที")
    if cs['requester_appeal']:
        st.warning(f"📝 ระบบตีกลับ แต่ผู้ขอขอให้พิจารณา: {cs['requester_appeal']}")
    if cs['status'] not in ('QUEUE', 'ERROR'):
        show_result(cs)

    inv = cs['invoice'] or {}
    if cs['status'] in ('QUEUE', 'ERROR') and not claim_bar(u, cs):
        show_result(cs)
        show_audit(cid)
        return
    if cs['status'] in ('QUEUE', 'ERROR'):
        show_result(cs)
        st.markdown('### ร่างข้อมูลใบแจ้งหนี้ (แก้ได้)')
        with st.form(f'inv_{cid}'):
            a, b = st.columns(2)
            inv['memo_no'] = a.text_input('เลขที่ memo', inv.get('memo_no', ''))
            inv['sale_date'] = b.text_input('วันที่ขอ/วันที่ขาย', inv.get('sale_date', ''))
            inv['customer_name'] = a.text_input('ชื่อลูกค้า', inv.get('customer_name', ''))
            inv['customer_tax_id'] = b.text_input('เลขผู้เสียภาษีลูกค้า', inv.get('customer_tax_id', ''))
            inv['customer_address'] = a.text_area('ที่อยู่ลูกค้า (พิมพ์บนใบกำกับภาษี)', inv.get('customer_address', ''),
                                                  height=70)
            inv['customer_branch'] = b.text_input('สาขาของลูกค้า', inv.get('customer_branch') or 'สำนักงานใหญ่')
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
                if store2.get(cid)['assigned_to'] != u['employee_id']:
                    st.error('มีคนอื่นรับงานนี้ต่อไปแล้ว ระบบไม่บันทึก')
                    return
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
        if invoice_section(u, cs):
            email_section(u, store2.get(cid))
    elif cs['status'] == 'EMAILED' and cs.get('invoice_no'):
        st.success(f"📧 ส่งเมลแล้วโดย {store2.user_name(cs['email_sent_by'])} เมื่อ {thai_time(cs['email_sent_at'])}")
        invoice_section(u, cs)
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


INVOICE_DIR = ROOT / 'data' / 'invoices'


SELLER_FIELDS = [('seller_name', 'ชื่อบริษัทผู้ขาย (ตามจดทะเบียน)', 'เช่น บริษัท ... จำกัด'),
                 ('seller_address', 'ที่อยู่', 'เลขที่ ถนน ตำบล อำเภอ จังหวัด รหัสไปรษณีย์'),
                 ('seller_tax_id', 'เลขประจำตัวผู้เสียภาษี (13 หลัก)', ''),
                 ('seller_branch', 'สาขา', 'สำนักงานใหญ่'),
                 ('seller_phone', 'เบอร์โทร (ถ้ามี)', ''),
                 ('payment_terms', 'เงื่อนไขการชำระเงิน', 'ชำระแล้วโดยการโอนเงิน'),
                 ('invoice_prefix', 'ตัวนำหน้าเลขที่ใบแจ้งหนี้', 'INV')]


def seller():
    """Seller details for the invoice: what the admin saved in the app, else .env / Secrets."""
    import invoice_pdf
    base = dict(invoice_pdf.seller_from_settings(), invoice_prefix=settings.INVOICE_PREFIX)
    return {k: store2.get_setting(k) or base.get(k, '') for k, _, _ in SELLER_FIELDS}


def invoice_file(cs):
    """Build the invoice PDF from the accountant's draft (same number every time) and return its path."""
    import invoice_pdf
    from datetime import date
    inv = dict(cs['invoice'] or {}, case_id=cs['case_id'])
    INVOICE_DIR.mkdir(parents=True, exist_ok=True)
    p = INVOICE_DIR / f"{cs['invoice_no']}.pdf"
    p.write_bytes(invoice_pdf.make_pdf(inv, cs['invoice_no'], date.fromisoformat(cs['invoice_date']), seller=seller()))
    return p


def invoice_section(u, cs):
    """Issue the invoice number and show the PDF. Returns True once the case has an invoice (e-mail may follow)."""
    st.markdown('### 🧾 ใบแจ้งหนี้ / ใบกำกับภาษี')
    sel = seller()
    missing = [label for k, label, _ in SELLER_FIELDS[:3] if not sel.get(k)]
    if missing:
        st.warning('ยังไม่ได้ใส่ข้อมูลบริษัทผู้ขาย (ส่วนหัวของใบ): ' + ', '.join(missing)
                   + ' → ผู้ดูแลระบบใส่ได้ที่เมนู "ผู้ใช้และ log" หัวข้อ "ข้อมูลบริษัทผู้ขาย"')
    inv = cs['invoice'] or {}
    gaps = [n for k, n in [('customer_name', 'ชื่อลูกค้า'), ('customer_tax_id', 'เลขผู้เสียภาษีลูกค้า'),
                           ('customer_address', 'ที่อยู่ลูกค้า')] if not inv.get(k)]
    if not cs['invoice_no']:
        if gaps:
            st.info('ร่างใบแจ้งหนี้ยังไม่มี: ' + ', '.join(gaps) + ' (ใบกำกับภาษีเต็มรูปต้องมีข้อมูลนี้)')
        st.caption('กดปุ่มแล้วระบบจะให้เลขที่ใบแจ้งหนี้ถัดไปทันที เลขที่นี้ใช้กับเคสนี้ตลอด ไม่ข้ามและไม่ซ้ำ')
        if st.button('🧾 ออกใบแจ้งหนี้ (ให้เลขที่)', type='primary', key=f"inv_{cs['case_id']}"):
            store2.issue_invoice_no(cs['case_id'], u['employee_id'], sel.get('invoice_prefix') or 'INV')
            st.rerun()
        return False
    p = invoice_file(cs)
    a, b = st.columns([3, 1])
    a.success(f"เลขที่ {cs['invoice_no']} · วันที่ {cs['invoice_date']} · ยอดรวม {money(inv.get('total'))} บาท")
    b.download_button('⬇️ ดาวน์โหลด PDF', p.read_bytes(), p.name, 'application/pdf', key=f"dl_{cs['case_id']}")
    with st.expander('ดูตัวอย่างใบแจ้งหนี้'):
        import pypdfium2 as pdfium
        st.image(pdfium.PdfDocument(str(p))[0].render(scale=1.4).to_pil(), width=650)
    return True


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
        attachments=store2.case_files(cs['case_id']) if st.session_state.get(f"withdocs_{cs['case_id']}") else [],
        warnings=(cs['result'] or {}).get('alerts', []),
        invoice_no=cs.get('invoice_no') or '', customer_address=inv.get('customer_address', ''),
        invoice_pdf=invoice_file(cs) if cs.get('invoice_no') else None)


def email_section(u, cs):
    st.markdown('### 📧 ร่างอีเมลส่งใบแจ้งหนี้ (ยังไม่ส่ง จนกว่าจะกดปุ่ม)')
    st.checkbox('แนบเอกสารประกอบของเคสด้วย (memo, สลิป, ใบชั่ง ฯลฯ)', key=f"withdocs_{cs['case_id']}",
                help='ปกติแนบเฉพาะไฟล์ใบแจ้งหนี้ PDF')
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
COLORS = {'ผ่าน': '#2E7D5B', 'มีเงื่อนไข': '#D99A1E', 'ไม่ผ่าน': '#B8423A'}
AI_SHORT = {'PASS': 'ผ่าน', 'CONDITIONAL': 'มีเงื่อนไข', 'REJECT': 'ไม่ผ่าน'}
STATUS_SHORT = {'PROCESSING': 'กำลังตรวจ', 'QUEUE': 'รอบัญชีตรวจ', 'RETURNED': 'ตีกลับผู้ขอ',
                'APPROVED': 'อนุมัติ รอส่งเมล', 'EMAILED': 'ส่งเมลแล้ว', 'ERROR': 'ระบบอ่านไม่สำเร็จ'}


def _hbar(data, cat, val, title, color='#3B5B92', color_map=None, fmt=',.0f'):
    """Horizontal bars with the number written at the end of each bar (readable without an axis)."""
    import altair as alt
    top = float(data[val].max() or 1) * 1.15                     # room for the number after the longest bar
    base = alt.Chart(data).encode(
        y=alt.Y(f'{cat}:N', sort='-x', title=None, scale=alt.Scale(paddingInner=0.35),
                axis=alt.Axis(labelLimit=320, labelFontSize=13, ticks=False, domain=False)),
        x=alt.X(f'{val}:Q', title=None, scale=alt.Scale(domain=[0, top]),
                axis=alt.Axis(grid=False, labels=False, ticks=False, domain=False)))
    if color_map:
        bars = base.mark_bar(cornerRadiusEnd=4).encode(
            color=alt.Color(f'{cat}:N', legend=None,
                            scale=alt.Scale(domain=list(color_map), range=list(color_map.values()))))
    else:
        bars = base.mark_bar(cornerRadiusEnd=4, color=color)
    text = base.mark_text(align='left', dx=6, fontSize=14, fontWeight='bold').encode(
        text=alt.Text(f'{val}:Q', format=fmt))
    return ((bars + text).properties(title=title, height=alt.Step(44))
            .configure_view(stroke=None).configure_title(fontSize=16, anchor='start'))


def page_report(u):
    import altair as alt
    st.header('📊 แดชบอร์ด')
    import cloud_conf
    sid = cloud_conf.get('sheet_id')
    a, b = st.columns([3, 1])
    if sid:
        a.markdown(f'Google Sheet (ใช้ต่อกับ Looker Studio ได้): [เปิด Sheet](https://docs.google.com/spreadsheets/d/{sid})')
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
    months = sorted(df.month.unique(), reverse=True)
    pick = st.selectbox('ช่วงเวลา', ['ทุกเดือน'] + months)
    d = df if pick == 'ทุกเดือน' else df[df.month == pick]
    done = d[d.status.isin(['APPROVED', 'EMAILED'])]

    # ---- KPI row
    k = st.columns(3) + st.columns(3)                 # two rows of three: numbers never get cut off
    k[0].metric('ชุดเอกสารทั้งหมด', len(d))
    k[1].metric('รอบัญชีตรวจ', int((d.status == 'QUEUE').sum()))
    k[2].metric('อนุมัติแล้ว', len(done))
    k[3].metric('ตีกลับผู้ขอ', int((d.status == 'RETURNED').sum()))
    k[4].metric('ยอดขายที่อนุมัติ (บาท)', f"{done.total.fillna(0).sum():,.0f}")
    k[5].metric('ค่า AI รวม (บาท)', f"{d.ai_cost_thb.fillna(0).sum():,.2f}",
                help=f"เฉลี่ย {d.ai_cost_thb.fillna(0).mean():.2f} บาท และ {d.ai_seconds.fillna(0).mean():.0f} วินาทีต่อชุด")
    st.divider()

    # ---- AI result and current status side by side
    left, right = st.columns(2)
    ai = d.ai_decision.map(AI_SHORT).dropna().value_counts().reindex(list(COLORS), fill_value=0)
    left.altair_chart(_hbar(pd.DataFrame({'ผล': ai.index, 'จำนวน': ai.values}), 'ผล', 'จำนวน',
                            'ผลตรวจของ AI + กฎ (ชุด)', color_map=COLORS), width='stretch')
    stt = d.status.map(STATUS_SHORT).value_counts()
    right.altair_chart(_hbar(pd.DataFrame({'สถานะ': stt.index, 'จำนวน': stt.values}), 'สถานะ', 'จำนวน',
                             'สถานะงานตอนนี้ (ชุด)'), width='stretch')

    # ---- per month (always all months, to show the trend)
    m = (df.assign(ผล=df.ai_decision.map(AI_SHORT)).dropna(subset=['ผล'])
         .groupby(['month', 'ผล']).size().reset_index(name='จำนวน'))
    if not m.empty:
        bars = alt.Chart(m).mark_bar(size=38).encode(
            x=alt.X('month:N', title='เดือน', axis=alt.Axis(labelAngle=0)),
            y=alt.Y('sum(จำนวน):Q', title='จำนวนชุด', axis=alt.Axis(tickMinStep=1)),
            color=alt.Color('ผล:N', title='ผลตรวจ', sort=list(COLORS),
                            scale=alt.Scale(domain=list(COLORS), range=list(COLORS.values())),
                            legend=alt.Legend(orient='top')),
            tooltip=['month', 'ผล', 'จำนวน'])
        total = alt.Chart(m).mark_text(dy=-10, fontSize=14, fontWeight='bold').encode(
            x='month:N', y='sum(จำนวน):Q', text='sum(จำนวน):Q')
        st.altair_chart((bars + total).properties(title='จำนวนชุดเอกสารต่อเดือน แยกตามผลตรวจ', height=320)
                        .configure_view(stroke=None).configure_title(fontSize=16, anchor='start'), width='stretch')

    # ---- rules that fail most, and accountant workload
    left, right = st.columns(2)
    hits = {}
    for r in d.result:
        for c in (r or {}).get('checks', []):
            if c['status'] in ('FAIL', 'WARN'):
                key = f"{c['id']} {c.get('name', '')}"
                hits[key] = hits.get(key, 0) + 1
    if hits:
        left.altair_chart(_hbar(pd.DataFrame({'กฎ': list(hits), 'จำนวน': list(hits.values())}), 'กฎ', 'จำนวน',
                                'กฎที่เอกสารติดบ่อย (ชุด)', color='#B85A1B'), width='stretch')
    else:
        left.info('ยังไม่มีเอกสารที่ติดกฎ')
    rev = d[d.reviewed_by.notna()].reviewed_by.map(store2.user_name).value_counts()
    if not rev.empty:
        right.altair_chart(_hbar(pd.DataFrame({'ผู้ตรวจ': rev.index, 'จำนวน': rev.values}), 'ผู้ตรวจ', 'จำนวน',
                                 'จำนวนชุดที่บัญชีแต่ละคนตัดสิน', color='#2E7D5B'), width='stretch')
    else:
        right.info('ยังไม่มีเคสที่บัญชีตัดสิน')

    # ---- memo budget used
    st.subheader('ยอดขายสะสมเทียบมูลค่าที่ memo อนุมัติ')
    memo_rows = []
    for key, g in done.groupby('memo_key'):
        approved_total = None
        for r in g.read:
            mm = (r or {}).get('docs', {}).get('memo') or []
            approved_total = approved_total or next((x.get('approved_total_thb') for x in mm if x.get('approved_total_thb')), None)
        sold = float(g.subtotal.fillna(0).sum())
        memo_rows.append({'_key': key, 'Memo': g.memo_no.dropna().iloc[0] if g.memo_no.notna().any() else key, 'รอบ': len(g),
                          'อนุมัติ': approved_total, 'ขายแล้ว': sold,
                          'ใช้ไป %': round(100 * sold / approved_total, 1) if approved_total else None,
                          'รอบล่าสุด': thai_time(g.created_at.max())})
    if memo_rows:
        mdf = pd.DataFrame(memo_rows).sort_values('Memo')
        a, b = st.columns([3, 1])
        picked = a.multiselect('กรองเลข memo (ไม่เลือก = แสดงทั้งหมด)', mdf['Memo'].tolist(),
                               placeholder='พิมพ์หรือเลือกเลข memo')
        only_over = b.toggle('เฉพาะที่เกิน 100%', help='memo ที่ขายสะสมเกินมูลค่าที่อนุมัติ')
        if picked:
            mdf = mdf[mdf['Memo'].isin(picked)]
        if only_over:
            mdf = mdf[mdf['ใช้ไป %'].fillna(0) > 100]
        if mdf.empty:
            st.info('ไม่มี memo ตามตัวกรองนี้')
        cdf = mdf.dropna(subset=['ใช้ไป %'])
        if not cdf.empty:
            cdf = cdf.assign(ป้าย=cdf['ใช้ไป %'].map(lambda v: f'{v:.0f}%'), เต็ม=100)
            top = max(100.0, float(cdf['ใช้ไป %'].max()))
            base = alt.Chart(cdf).encode(y=alt.Y('Memo:N', sort='-x', title=None, scale=alt.Scale(paddingInner=0.35),
                                                 axis=alt.Axis(labelLimit=260, ticks=False, domain=False)))
            track = base.mark_bar(color='#E6E1D6').encode(
                x=alt.X('เต็ม:Q', title='% ของมูลค่าที่ memo อนุมัติ', scale=alt.Scale(domain=[0, top * 1.12])))
            used = base.mark_bar().encode(
                x='ใช้ไป %:Q',
                color=alt.condition(alt.datum['ใช้ไป %'] > 100, alt.value('#B8423A'), alt.value('#3B5B92')),
                tooltip=['Memo', 'รอบ', alt.Tooltip('อนุมัติ:Q', format=',.2f'), alt.Tooltip('ขายแล้ว:Q', format=',.2f')])
            label = base.mark_text(align='left', dx=6, fontSize=13, fontWeight='bold').encode(x='ใช้ไป %:Q', text='ป้าย:N')
            st.altair_chart((track + used + label).properties(height=alt.Step(40)).configure_view(stroke=None),
                            width='stretch')
        if not mdf.empty:
            st.dataframe(mdf.drop(columns='_key').assign(
                อนุมัติ=mdf['อนุมัติ'].map(money), ขายแล้ว=mdf['ขายแล้ว'].map(money),
                คงเหลือ=[money(a - s) if a else '-' for a, s in zip(mdf['อนุมัติ'], mdf['ขายแล้ว'])]),
                hide_index=True, width='stretch')
        if picked and not mdf.empty:                       # the rounds behind the chosen memos
            rounds = done[done.memo_key.isin(mdf['_key'])].sort_values('created_at')
            st.markdown('**รอบการขายของ memo ที่เลือก**')
            st.dataframe(pd.DataFrame([{
                'Memo': r.memo_no, 'เคส': r.case_id, 'ส่งเมื่อ': thai_time(r.created_at),
                'ผู้ขอ': store2.user_name(r.requester_id), 'ยอดก่อน VAT': money(r.subtotal), 'ยอดรวม': money(r.total),
                'สถานะ': STATUS_TH.get(r.status, r.status),
                'เลขที่ใบแจ้งหนี้': (r.invoice_no if isinstance(r.invoice_no, str) else '') or '-'}
                for r in rounds.itertuples()]), hide_index=True, width='stretch')
    else:
        st.info('ยังไม่มีรอบที่บัญชีอนุมัติ')

    with st.expander('ตารางสรุปรายเดือน และดาวน์โหลดข้อมูล'):
        month = df.groupby('month').agg(
            เคสทั้งหมด=('case_id', 'count'),
            AI_ผ่าน=('ai_decision', lambda s: (s == 'PASS').sum()),
            AI_มีเงื่อนไข=('ai_decision', lambda s: (s == 'CONDITIONAL').sum()),
            AI_ไม่ผ่าน=('ai_decision', lambda s: (s == 'REJECT').sum()),
            บัญชีอนุมัติ=('status', lambda s: s.isin(['APPROVED', 'EMAILED']).sum()),
            ส่งเมลแล้ว=('status', lambda s: (s == 'EMAILED').sum()),
            ค่า_AI_บาท=('ai_cost_thb', 'sum'), เวลาAIเฉลี่ย_วินาที=('ai_seconds', 'mean')).reset_index()
        st.dataframe(month.round(2), hide_index=True, width='stretch')
        st.download_button('ดาวน์โหลดรายการเคส (CSV)',
                           df.drop(columns=['result_json', 'read_json', 'invoice_json', 'result', 'read', 'invoice',
                                            'email_body']).to_csv(index=False).encode('utf-8-sig'),
                           'cases.csv', 'text/csv')


# ====================================================================== admin
def seller_form(u):
    """Admin enters the company details printed at the top of every invoice (saved in the database)."""
    cur = seller()
    with st.expander('🏢 ข้อมูลบริษัทผู้ขาย (พิมพ์ที่หัวใบแจ้งหนี้ / ใบกำกับภาษี)', expanded=not cur.get('seller_name')):
        with st.form('seller'):
            vals = {}
            for k, label, hint in SELLER_FIELDS:
                if k == 'seller_address':
                    vals[k] = st.text_area(label, cur.get(k, ''), placeholder=hint, height=80)
                else:
                    vals[k] = st.text_input(label, cur.get(k, ''), placeholder=hint)
            if st.form_submit_button('บันทึกข้อมูลบริษัท', type='primary'):
                tax = vals['seller_tax_id'].replace('-', '').replace(' ', '')
                if tax and (not tax.isdigit() or len(tax) != 13):
                    st.error('เลขประจำตัวผู้เสียภาษีต้องเป็นตัวเลข 13 หลัก')
                else:
                    store2.set_settings(dict(vals, seller_tax_id=tax), u['employee_id'])
                    st.success('บันทึกแล้ว ใบแจ้งหนี้ที่สร้างหลังจากนี้จะใช้ข้อมูลนี้')
        st.caption('ใบที่ออกเลขที่ไปแล้วจะถูกสร้าง PDF ใหม่ด้วยข้อมูลล่าสุดเมื่อเปิดดู/ส่งเมล (เลขที่เดิม)')


def page_admin(u):
    st.header('ผู้ใช้และ log')
    me = u['employee_id']
    seller_form(u)
    on = store2.get_setting('notify_accounting', '1') == '1'
    new = st.toggle('📧 ส่งอีเมลแจ้งฝ่ายบัญชีทุกคนเมื่อมีคำขอเข้าคิว', value=on,
                    help='ส่ง 1 ฉบับถึงบัญชีและผู้ดูแลระบบทุกคนที่ใช้งานอยู่และมีอีเมล')
    if new != on:
        store2.set_settings({'notify_accounting': '1' if new else '0'}, me)
        st.rerun()
    us = store2.users()
    show_off = st.toggle('แสดงพนักงานที่ปิดสิทธิ์แล้ว (ลาออก)', value=False)
    st.dataframe(pd.DataFrame([{
        'รหัส': x['employee_id'], 'ชื่อ': x['name'], 'แผนก': x['department'], 'บทบาท': ROLE_TH.get(x['role'], x['role']),
        'อีเมล': x['email'], 'สถานะ': '🟢 ใช้งาน' if x['active'] else '⚪ ปิดสิทธิ์', 'ยังไม่ตั้งรหัสใหม่': '✔' if x['must_change'] else ''}
        for x in us if x['active'] or show_off]), hide_index=True, width='stretch')

    t_add, t_edit = st.tabs(['➕ เพิ่มพนักงานใหม่', '✏️ แก้ไข / ปิดสิทธิ์พนักงาน'])
    with t_add, st.form('add_user', clear_on_submit=True):
        a, b = st.columns(2)
        eid = a.text_input('รหัสพนักงาน', placeholder='เช่น E2010')
        name = b.text_input('ชื่อ-นามสกุล')
        dept = a.text_input('แผนก')
        email = b.text_input('อีเมล')
        role = a.selectbox('บทบาท', list(ROLE_TH), format_func=ROLE_TH.get)
        if st.form_submit_button('เพิ่มพนักงาน', type='primary'):
            if not eid.strip() or not name.strip():
                st.error('ต้องใส่รหัสพนักงานและชื่อ')
            elif not store2.add_user(eid, name, dept, role, email):
                st.error(f'มีรหัส {eid.strip().upper()} อยู่แล้ว (ถ้าเป็นคนเดิมกลับมาทำงาน ให้เปิดสิทธิ์ในแท็บแก้ไข)')
            else:
                store2.log('', me, 'add_user', f'{eid.strip().upper()} {name.strip()} ({role})')
                st.success(f'เพิ่ม {eid.strip().upper()} แล้ว รหัสผ่านแรกคือ {store2.DEFAULT_PASSWORD} '
                           '(ระบบบังคับให้ตั้งใหม่ตอน login ครั้งแรก)')
    with t_edit, st.form('admin_user'):
        a, b = st.columns(2)
        who = a.selectbox('พนักงาน', [x['employee_id'] for x in us],
                          format_func=lambda k: next(f"{k} {x['name']}" + ('' if x['active'] else ' (ปิดสิทธิ์)')
                                                     for x in us if x['employee_id'] == k))
        role = b.selectbox('บทบาทใหม่', list(ROLE_TH), format_func=ROLE_TH.get)
        c1, c2, c3, c4 = st.columns(4)
        if c1.form_submit_button('เปลี่ยนบทบาท'):
            store2.set_role(who, role)
            store2.log('', me, 'set_role', f'{who}->{role}')
            st.rerun()
        if c2.form_submit_button('รีเซ็ตรหัสผ่านเป็น 12345'):
            store2.set_password(who, store2.DEFAULT_PASSWORD, must_change=True)
            store2.log('', me, 'reset_password', who)
            st.success(f'รีเซ็ตรหัสผ่าน {who} แล้ว (ต้องตั้งใหม่ตอน login)')
        if c3.form_submit_button('⚪ ปิดสิทธิ์ (ลาออก)'):
            if who == me:
                st.error('ปิดสิทธิ์ตัวเองไม่ได้')
            else:
                store2.set_active(who, False)
                mine = store2.cases("assigned_to=? AND status IN ('QUEUE','ERROR')", (who,))
                for c in mine:                                    # their unfinished work goes back to the queue
                    store2.release(c['case_id'], me)
                store2.log('', me, 'deactivate_user', f'{who} (คืนงาน {len(mine)} เคสเข้าคิว)')
                st.rerun()
        if c4.form_submit_button('🟢 เปิดสิทธิ์อีกครั้ง'):
            store2.set_active(who, True)
            store2.log('', me, 'activate_user', who)
            st.rerun()
        st.caption('พนักงานที่ลาออกจะถูกปิดสิทธิ์ ไม่ลบทิ้ง เพื่อให้ประวัติเคสและ log ยังแสดงชื่อผู้ทำได้ครบ')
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
    if not store2.is_active(u['employee_id']):          # deactivated while logged in
        st.session_state.clear()
        st.rerun()
    if u['must_change']:
        change_password_screen(u, forced=True)
        return
    pages = {'requester': {'ส่งเอกสารใหม่': page_submit, 'เคสของฉัน': page_my_cases},
             'accountant': {'คิวตรวจ': page_queue, 'เคสทั้งหมด': page_all_cases, 'แดชบอร์ด': page_report,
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
