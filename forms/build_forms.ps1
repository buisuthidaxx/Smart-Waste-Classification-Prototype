param([string]$OutDir = 'C:\DS660\forms')
$ErrorActionPreference = 'Stop'

$FONT = 'Tahoma'
$C_INPUT = 13497087   # light yellow  RGB(255,242,204)
$C_HEAD  = 16247773   # light blue    RGB(221,235,247)
$C_TITLE = 14277081   # light gray    RGB(217,217,217)
$C_LINE  = 10066329   # gray border
$MD = "'ข้อมูลหลัก'"   # master-data sheet ref

$COMPANY = 'บริษัท ตัวอย่าง จำกัด (DEMO CO., LTD.)'
$ADDR1   = '123 ถนนตัวอย่าง แขวงบางนา เขตบางนา กรุงเทพมหานคร 10260  โทร 02-000-0000'
$ADDR2   = 'เลขประจำตัวผู้เสียภาษี 0000000000000  (ข้อมูลจำลองเพื่อการศึกษา)'

# ---------------- helpers ----------------
function Put-Cell($o, $v) {
    $cell = $o.Cells(1,1)
    if ($v -is [string]) { $cell.Formula = "'" + $v }
    else { $cell.Formula = ([double]$v).ToString([Globalization.CultureInfo]::InvariantCulture) }
}

function Init-Sheet($ws, $widths) {
    $ws.Cells.Font.Name = $FONT
    $ws.Cells.Font.Size = 10
    $i = 1
    foreach ($w in $widths) { $ws.Columns($i).ColumnWidth = $w; $i++ }
    try { $ws.Activate(); $script:xl.ActiveWindow.DisplayGridlines = $false } catch {}
}
function Header($ws, $title, $code, $last) {
    $r = $ws.Range("A1:${last}1"); $r.Merge(); Put-Cell ($r) ($COMPANY); $r.Font.Bold = $true; $r.Font.Size = 14; $r.HorizontalAlignment = -4108
    $r = $ws.Range("A2:${last}2"); $r.Merge(); Put-Cell ($r) ($ADDR1); $r.Font.Size = 9; $r.HorizontalAlignment = -4108
    $r = $ws.Range("A3:${last}3"); $r.Merge(); Put-Cell ($r) ($ADDR2); $r.Font.Size = 9; $r.HorizontalAlignment = -4108
    $r = $ws.Range("A4:${last}4"); $r.Merge(); Put-Cell ($r) ($title); $r.Font.Bold = $true; $r.Font.Size = 13
    $r.HorizontalAlignment = -4108; $r.Interior.Color = $C_TITLE; $r.RowHeight = 24; $r.VerticalAlignment = -4108
    $r = $ws.Range("${last}5"); Put-Cell ($r) ("แบบฟอร์ม $code"); $r.Font.Size = 8; $r.Font.Italic = $true; $r.HorizontalAlignment = -4152
}
function L($ws, $a, $t) { $c = $ws.Range($a); Put-Cell ($c) ($t); $c.Font.Bold = $true }
function I($ws, $a, $v, $fmt) {
    $r = $ws.Range($a)
    if ($r.Count -gt 1) { $r.Merge() }
    $r.Borders(9).LineStyle = 1; $r.Borders(9).Color = $C_LINE
    $r.HorizontalAlignment = -4131
    if ($script:Tpl) { $r.Interior.Color = $C_INPUT }
    if ($fmt) { $r.NumberFormat = $fmt }
    if (-not $script:Tpl -and $null -ne $v -and "$v" -ne '') {
        if ($v -is [datetime]) { Put-Cell ($r.Cells(1,1)) ($v.ToOADate()); if (-not $fmt) { $r.NumberFormat = 'dd/mm/yyyy' } }
        else { Put-Cell ($r.Cells(1,1)) ($v) }
    }
}
function F($ws, $a, $formula, $fmt) {
    $r = $ws.Range($a)
    if ($r.Count -gt 1) { $r.Merge() }
    $r.Cells(1,1).Formula = $formula
    if ($fmt) { $r.NumberFormat = $fmt }
}
function Box($ws, $a) { $ws.Range($a).Borders.LineStyle = 1; $ws.Range($a).Borders.Color = $C_LINE }
function List($ws, $a, $src) {
    $v = $ws.Range($a).Validation; $v.Delete(); $v.Add(3, 1, 1, $src) | Out-Null
}
function TableHead($ws, $row, $heads) {
    $c = 1
    foreach ($h in $heads) {
        $cell = $ws.Cells($row, $c); Put-Cell ($cell) ($h); $c++
    }
    $r = $ws.Range($ws.Cells($row,1), $ws.Cells($row,$heads.Count))
    $r.Font.Bold = $true; $r.Interior.Color = $C_HEAD; $r.HorizontalAlignment = -4108
    $r.VerticalAlignment = -4108; $r.WrapText = $true; $r.RowHeight = 30
}
# items: array of hashtables keyed by column letter
function ItemRows($ws, $hr, $n, $inputCols, $formulas, $items) {
    for ($i = 0; $i -lt $n; $i++) {
        $row = $hr + 1 + $i
        $ws.Range("A$row").Formula = "=IF(B$row=`"`",`"`",ROW()-$hr)"
        $ws.Range("A$row").HorizontalAlignment = -4108
        foreach ($col in $inputCols) {
            $cell = $ws.Range("$col$row")
            if ($script:Tpl) { $cell.Interior.Color = $C_INPUT }
            elseif ($i -lt $items.Count -and $items[$i].ContainsKey($col)) { Put-Cell ($cell) ($items[$i][$col]) }
        }
        foreach ($k in $formulas.Keys) { $ws.Range("$k$row").Formula = ($formulas[$k] -replace '\{r\}', $row) }
    }
}
function Sign($ws, $row, $cols, $roles, $names, $dates) {
    for ($k = 0; $k -lt $roles.Count; $k++) {
        $p = $cols[$k].Split(':')
        $rg = { param($n) "$($p[0])${n}:$($p[1])${n}" }
        $r = $ws.Range((& $rg $row)); $r.Merge(); Put-Cell ($r) ('ลงชื่อ .......................................'); $r.HorizontalAlignment = -4108
        $r = $ws.Range((& $rg ($row+1))); $r.Merge(); $r.HorizontalAlignment = -4108
        if (-not $script:Tpl -and $names -and $names[$k]) { Put-Cell ($r) ("( $($names[$k]) )") } else { Put-Cell ($r) ('(                                        )') }
        $r = $ws.Range((& $rg ($row+2))); $r.Merge(); Put-Cell ($r) ($roles[$k]); $r.Font.Bold = $true; $r.HorizontalAlignment = -4108
        $r = $ws.Range((& $rg ($row+3))); $r.Merge(); $r.HorizontalAlignment = -4108
        if (-not $script:Tpl -and $dates -and $dates[$k]) { Put-Cell ($r) ('วันที่ ' + $dates[$k].ToString('dd/MM/yyyy', [Globalization.CultureInfo]::InvariantCulture)) } else { Put-Cell ($r) ('วันที่ ......../......../........') }
    }
}
function Page($ws, $area) {
    try {
        $ps = $ws.PageSetup
        $ps.PrintArea = $area
        $ps.PaperSize = 9; $ps.Orientation = 1
        $ps.Zoom = $false; $ps.FitToPagesWide = 1; $ps.FitToPagesTall = 1
        $ps.CenterHorizontally = $true
        $ps.LeftMargin = $script:xl.InchesToPoints(0.5); $ps.RightMargin = $script:xl.InchesToPoints(0.5)
        $ps.TopMargin = $script:xl.InchesToPoints(0.6); $ps.BottomMargin = $script:xl.InchesToPoints(0.6)
    } catch { Write-Warning "PageSetup failed on $($ws.Name): $_" }
}

# ---------------- sample case data ----------------
$S = @{
    Case      = 'CASE-2026-11-001'
    Memo      = 'MEMO-WH-2026-11-001'
    MemoDate  = [datetime]'2026-11-03'
    ApproveDate = [datetime]'2026-11-05'
    PayDate   = [datetime]'2026-11-07 10:32'
    ShipDate  = [datetime]'2026-11-10'
    ReqDate   = [datetime]'2026-11-10'
    Requester = 'นายสมชาย ใจดี'
    Dept      = 'คลังสินค้า'
    Checker   = 'นางสาวสุดา ตรวจดี'
    Approver  = 'นางสาววิไล รักงาน'
    WH        = 'คลังสำนักงานใหญ่ (บางนา)'
    Vendor    = 'บริษัท รีไซเคิลไทย จำกัด'
    VendorTax = '0105599999012'
    VendorAddr= '99/9 หมู่ 9 ตำบลบางพลีใหญ่ อำเภอบางพลี จังหวัดสมุทรปราการ 10540'
    Contact   = 'คุณมานพ ซื้อดี  โทร 08-0000-0000'
    GatePass  = 'GP-2026-11-001'
    ReqNo     = 'INVREQ-2026-11-001'
    Amount    = 17815.50
    SlipRef   = '2026110710320045'
}
$ITEMS = @(
    @{ B='เครื่องคอมพิวเตอร์ตั้งโต๊ะ (ชำรุด)'; C='FA-IT-0012'; D=15; E='เครื่อง'; F=350; W=120 },
    @{ B='จอมอนิเตอร์ LCD 19 นิ้ว';          C='FA-IT-0045'; D=20; E='จอ';     F=150; W=80 },
    @{ B='เครื่องพิมพ์เลเซอร์ (ชำรุด)';        C='FA-IT-0078'; D=5;  E='เครื่อง'; F=400; W=75 },
    @{ B='เก้าอี้สำนักงาน (ชำรุด)';            C='FA-FN-0102'; D=30; E='ตัว';    F=80;  W=300 },
    @{ B='ตู้เอกสารเหล็ก 4 ลิ้นชัก';          C='FA-FN-0150'; D=8;  E='ตู้';    F=500; W=320 }
)

# ---------------- sheets ----------------
function Build-Master($ws) {
    Init-Sheet $ws @(16, 40, 18, 40)
    L $ws 'A1' 'ข้อมูลหลัก (Master Data) - ใช้อ้างอิงในทุกแบบฟอร์ม'; $ws.Range('A1').Font.Size = 12
    L $ws 'A3' 'อัตราภาษี'
    Put-Cell ($ws.Range('A4')) ('VAT'); Put-Cell ($ws.Range('B4')) ('ภาษีมูลค่าเพิ่ม')
    Put-Cell ($ws.Range('C4')) (0.07); $ws.Range('C4').NumberFormat = '0%'; $ws.Range('C4').Font.Color = 16711680
    Put-Cell ($ws.Range('D4')) ('อัตรา VAT ประเทศไทยปัจจุบัน (สมมติฐาน: แก้ที่ช่องนี้ช่องเดียว ทุกฟอร์มจะคำนวณใหม่)')
    $ws.Range('D4').Font.Size = 8; $ws.Range('D4').Font.Italic = $true

    L $ws 'A6' 'คลังสินค้า'
    TableHead $ws 7 @('รหัสคลัง', 'ชื่อคลัง')
    $wh = @(@('WH-BKK01','คลังสำนักงานใหญ่ (บางนา)'), @('WH-CBI01','คลังชลบุรี (อมตะนคร)'), @('WH-AYT01','คลังอยุธยา (โรจนะ)'))
    for ($i=0; $i -lt $wh.Count; $i++) { Put-Cell ($ws.Cells(8+$i,1)) ($wh[$i][0]); Put-Cell ($ws.Cells(8+$i,2)) ($wh[$i][1]) }
    Box $ws 'A7:B10'

    L $ws 'A12' 'ผู้ซื้อ (Vendor) ที่ขึ้นทะเบียน - ข้อมูลจำลอง'
    TableHead $ws 13 @('รหัส Vendor', 'ชื่อ Vendor', 'เลขผู้เสียภาษี', 'ที่อยู่')
    $vd = @(
        @('V001','บริษัท รีไซเคิลไทย จำกัด','0105599999012','99/9 หมู่ 9 ตำบลบางพลีใหญ่ อำเภอบางพลี จังหวัดสมุทรปราการ 10540'),
        @('V002','ห้างหุ้นส่วนจำกัด กรีนเมทัล','0103599999023','45 ถนนพระราม 2 แขวงแสมดำ เขตบางขุนเทียน กรุงเทพมหานคร 10150'),
        @('V003','บริษัท อีเวสต์ โซลูชั่น จำกัด','0205599999034','8/8 หมู่ 3 ตำบลบ้านเก่า อำเภอพานทอง จังหวัดชลบุรี 20160'),
        @('V004','ร้านรับซื้อของเก่า เจริญทรัพย์','3149999999045','12 หมู่ 1 ตำบลคานหาม อำเภออุทัย จังหวัดพระนครศรีอยุธยา 13210')
    )
    for ($i=0; $i -lt $vd.Count; $i++) { for ($j=0; $j -lt 4; $j++) { $c=$ws.Cells(14+$i,1+$j); $c.NumberFormat='@'; Put-Cell ($c) ($vd[$i][$j]) } }
    Box $ws 'A13:D17'
    $ws.Range('D14:D17').WrapText = $true

    L $ws 'A19' 'ตัวเลือกอื่น ๆ'
    TableHead $ws 20 @('ผลการอนุมัติ', 'ผลการตรวจ')
    Put-Cell ($ws.Range('A21')) ('อนุมัติ');     Put-Cell ($ws.Range('B21')) ('ผ่าน')
    Put-Cell ($ws.Range('A22')) ('ไม่อนุมัติ');   Put-Cell ($ws.Range('B22')) ('ไม่ผ่าน')
    Put-Cell ($ws.Range('A23')) ('รอพิจารณา')
    Box $ws 'A20:B23'
}

function Build-Memo($ws) {
    Init-Sheet $ws @(6, 34, 14, 9, 15, 14, 16)
    Header $ws 'บันทึกขออนุมัติขายเศษซากและสินทรัพย์ที่ไม่ใช้แล้ว (Memo)' 'FM-WH-01' 'G'
    L $ws 'B7'  'เลขที่ Memo:';            I $ws 'C7:D7' $S.Memo
    L $ws 'E7'  'วันที่:';                 I $ws 'F7:G7' $S.MemoDate
    L $ws 'B8'  'เรียน:';                  I $ws 'C8:G8' 'ผู้จัดการฝ่ายปฏิบัติการ'
    L $ws 'B9'  'จาก (ผู้ขอ):';            I $ws 'C9:D9' $S.Requester
    L $ws 'E9'  'แผนก:';                   I $ws 'F9:G9' $S.Dept
    L $ws 'B10' 'คลังต้นทาง:';             I $ws 'C10:D10' $S.WH
    L $ws 'E10' 'รหัสคลัง:';               F $ws 'F10:G10' "=IFERROR(INDEX($MD!`$A`$8:`$A`$10,MATCH(C10,$MD!`$B`$8:`$B`$10,0)),`"`")"
    List $ws 'C10' "=$MD!`$B`$8:`$B`$10"
    L $ws 'B11' 'ผู้ซื้อ (Vendor):';       I $ws 'C11:G11' $S.Vendor
    L $ws 'B12' 'เลขผู้เสียภาษี Vendor:';  I $ws 'C12:D12' $S.VendorTax '@'
    L $ws 'B13' 'เหตุผลการขาย:';           I $ws 'C13:G13' 'อุปกรณ์สำนักงานชำรุด เสื่อมสภาพ ไม่คุ้มค่าซ่อม และตัดจำหน่ายทางบัญชีแล้ว'

    TableHead $ws 15 @('ลำดับ', 'รายการ', 'รหัสสินทรัพย์', 'จำนวน', 'หน่วย', 'ราคา/หน่วย (บาท)', 'จำนวนเงิน (บาท)')
    ItemRows $ws 15 10 @('B','C','D','E','F') @{ G = '=IF(OR(D{r}="",F{r}=""),"",D{r}*F{r})' } $ITEMS
    Box $ws 'A15:G25'
    $ws.Range('D16:D25').NumberFormat = '#,##0'; $ws.Range('F16:G25').NumberFormat = '#,##0.00'
    $ws.Range('D16:E25').HorizontalAlignment = -4108

    L $ws 'F26' 'รวมเป็นเงิน';                     F $ws 'G26' '=SUM(G16:G25)' '#,##0.00'
    $ws.Range('F27').Formula = "=`"ภาษีมูลค่าเพิ่ม `"&TEXT($MD!`$C`$4,`"0%`")"; $ws.Range('F27').Font.Bold = $true
    F $ws 'G27' "=ROUND(G26*$MD!`$C`$4,2)" '#,##0.00'
    L $ws 'F28' 'รวมทั้งสิ้น';                      F $ws 'G28' '=G26+G27' '#,##0.00'
    $ws.Range('G28').Font.Bold = $true
    Box $ws 'F26:G28'; $ws.Range('F26:F28').HorizontalAlignment = -4152
    L $ws 'B29' 'จำนวนเงิน (ตัวอักษร):';           F $ws 'C29:G29' '=IF(G28=0,"",BAHTTEXT(G28))'
    L $ws 'B30' 'เงื่อนไขการชำระเงิน:';            I $ws 'C30:G30' 'ผู้ซื้อชำระเงินเต็มจำนวนก่อนขนของออกจากคลัง'

    Sign $ws 32 @('B:B','C:E','F:G') @('ผู้ขอ','ผู้ตรวจสอบ','ผู้อนุมัติ') @($S.Requester, $S.Checker, $S.Approver) @($S.MemoDate, $S.MemoDate, $S.ApproveDate)
    L $ws 'B37' 'ผลการพิจารณา:';                  I $ws 'C37:D37' 'อนุมัติ'
    List $ws 'C37' "=$MD!`$A`$21:`$A`$23"
    L $ws 'E37' 'วันที่อนุมัติ:';                  I $ws 'F37:G37' $S.ApproveDate
    Page $ws 'A1:G38'
}

function Build-Slip($ws) {
    Init-Sheet $ws @(3, 22, 36, 3)
    $r = $ws.Range('B2:C2'); $r.Merge(); Put-Cell ($r) ('ธนาคารตัวอย่าง (DEMO BANK)'); $r.Font.Bold = $true; $r.Font.Size = 14; $r.HorizontalAlignment = -4108
    $r = $ws.Range('B3:C3'); $r.Merge(); Put-Cell ($r) ('โอนเงินสำเร็จ'); $r.Font.Bold = $true; $r.Font.Size = 12; $r.Font.Color = 32768; $r.HorizontalAlignment = -4108
    L $ws 'B5'  'วันที่ทำรายการ';  I $ws 'C5'  $S.PayDate 'dd/mm/yyyy hh:mm'
    L $ws 'B6'  'เลขที่รายการ';    I $ws 'C6'  $S.SlipRef '@'
    L $ws 'B8'  'จาก';              I $ws 'C8'  $S.Vendor
    L $ws 'B9'  'เลขที่บัญชี';      I $ws 'C9'  'xxx-x-x4521-x'
    L $ws 'B10' 'ธนาคาร';           I $ws 'C10' 'ธนาคารตัวอย่าง'
    L $ws 'B12' 'ไปยัง';            I $ws 'C12' 'บริษัท ตัวอย่าง จำกัด'
    L $ws 'B13' 'เลขที่บัญชี';      I $ws 'C13' 'xxx-x-x8890-x'
    L $ws 'B14' 'ธนาคาร';           I $ws 'C14' 'ธนาคารตัวอย่าง'
    L $ws 'B16' 'จำนวนเงิน (บาท)';  I $ws 'C16' $S.Amount '#,##0.00'
    $ws.Range('C16').Font.Size = 16; $ws.Range('C16').Font.Bold = $true
    L $ws 'B17' 'ค่าธรรมเนียม (บาท)'; I $ws 'C17' 0 '#,##0.00'
    L $ws 'B18' 'บันทึกช่วยจำ';     I $ws 'C18' "ชำระค่าเศษซาก $($S.Memo)"
    $r = $ws.Range('B20:C20'); $r.Merge(); Put-Cell ($r) ('เอกสารจำลองเพื่อทดสอบระบบเท่านั้น - ไม่ใช่สลิปธนาคารจริง')
    $r.Font.Size = 8; $r.Font.Color = 255; $r.HorizontalAlignment = -4108
    $b = $ws.Range('B2:C20').Borders; foreach ($e in 7,8,9,10) { $b.Item($e).LineStyle = 1; $b.Item($e).Weight = -4138 }
    Page $ws 'A1:D21'
}

function Build-GatePass($ws) {
    Init-Sheet $ws @(6, 34, 14, 9, 15, 14, 18)
    Header $ws 'ใบนำสินค้าออก / ใบขนของ (Gate Pass)' 'FM-WH-02' 'G'
    L $ws 'B7'  'เลขที่ใบขน:';          I $ws 'C7:D7'  $S.GatePass
    L $ws 'E7'  'วันที่ขนออก:';         I $ws 'F7:G7'  $S.ShipDate
    L $ws 'B8'  'อ้างอิง Memo เลขที่:';  I $ws 'C8:D8'  $S.Memo
    L $ws 'E8'  'คลังต้นทาง:';          I $ws 'F8:G8'  $S.WH
    List $ws 'F8' "=$MD!`$B`$8:`$B`$10"
    L $ws 'B9'  'ผู้รับสินค้า (Vendor):'; I $ws 'C9:G9' $S.Vendor
    L $ws 'B10' 'ทะเบียนรถ:';           I $ws 'C10:D10' '3กข-1234 กรุงเทพมหานคร'
    L $ws 'E10' 'ชื่อผู้ขับ:';           I $ws 'F10:G10' 'นายประเสริฐ ขนส่ง'

    TableHead $ws 12 @('ลำดับ', 'รายการ', 'รหัสสินทรัพย์', 'จำนวน', 'หน่วย', 'น้ำหนักรวม (กก.)', 'หมายเหตุ')
    $gp = @(); foreach ($it in $ITEMS) { $gp += @{ B=$it.B; C=$it.C; D=$it.D; E=$it.E; F=$it.W } }
    ItemRows $ws 12 10 @('B','C','D','E','F','G') @{} $gp
    Box $ws 'A12:G22'
    $ws.Range('D13:D22').NumberFormat = '#,##0'; $ws.Range('F13:F22').NumberFormat = '#,##0.0'
    $ws.Range('D13:E22').HorizontalAlignment = -4108
    L $ws 'C23' 'รวม';  F $ws 'D23' '=SUM(D13:D22)' '#,##0'; F $ws 'F23' '=SUM(F13:F22)' '#,##0.0'
    $ws.Range('C23').HorizontalAlignment = -4152; Box $ws 'C23:F23'

    L $ws 'B25' 'สถานะการชำระเงิน:'; I $ws 'C25:G25' 'ผู้ซื้อชำระเงินแล้ว (ตรวจสลิปก่อนปล่อยของ)'
    Sign $ws 27 @('B:B','C:E','F:G') @('ผู้จ่ายของ (เจ้าหน้าที่คลัง)','ผู้ตรวจปล่อย (รปภ.)','ผู้รับสินค้า (Vendor)') @($S.Requester, 'นายสมศักดิ์ เฝ้าประตู', 'นายประเสริฐ ขนส่ง') @($S.ShipDate, $S.ShipDate, $S.ShipDate)
    Page $ws 'A1:G31'
}

function Build-InvReq($ws) {
    Init-Sheet $ws @(6, 34, 14, 9, 15, 14, 16)
    Header $ws 'แบบฟอร์มขอออกใบแจ้งหนี้ / ใบกำกับภาษี (ขายเศษซาก)' 'FM-AR-01' 'G'
    L $ws 'B7'  'เลขที่คำขอ:';          I $ws 'C7:D7'  $S.ReqNo
    L $ws 'E7'  'วันที่ขอ:';             I $ws 'F7:G7'  $S.ReqDate
    L $ws 'B8'  'อ้างอิง Memo เลขที่:';  I $ws 'C8:D8'  $S.Memo
    L $ws 'E8'  'อ้างอิงใบขนเลขที่:';     I $ws 'F8:G8'  $S.GatePass
    L $ws 'B9'  'ประเภทรายได้:';         I $ws 'C9:D9'  'รายได้จากการขายเศษซาก'
    L $ws 'E9'  'คลังต้นทาง:';          I $ws 'F9:G9'  $S.WH
    List $ws 'F9' "=$MD!`$B`$8:`$B`$10"

    $r = $ws.Range('A11:G11'); $r.Merge(); Put-Cell ($r) ('ข้อมูลลูกค้า (ผู้ซื้อ)'); $r.Font.Bold = $true; $r.Interior.Color = $C_HEAD
    L $ws 'B12' 'ชื่อลูกค้า:';            I $ws 'C12:G12' $S.Vendor
    L $ws 'B13' 'ที่อยู่:';               I $ws 'C13:G13' $S.VendorAddr
    L $ws 'B14' 'เลขผู้เสียภาษี:';        I $ws 'C14:D14' $S.VendorTax '@'
    L $ws 'E14' 'สาขา:';                 I $ws 'F14:G14' 'สำนักงานใหญ่'
    L $ws 'B15' 'ผู้ติดต่อ / โทร:';       I $ws 'C15:G15' $S.Contact

    TableHead $ws 17 @('ลำดับ', 'รายการ', 'รหัสสินทรัพย์', 'จำนวน', 'หน่วย', 'ราคา/หน่วย (บาท)', 'จำนวนเงิน (บาท)')
    ItemRows $ws 17 10 @('B','C','D','E','F') @{ G = '=IF(OR(D{r}="",F{r}=""),"",D{r}*F{r})' } $ITEMS
    Box $ws 'A17:G27'
    $ws.Range('D18:D27').NumberFormat = '#,##0'; $ws.Range('F18:G27').NumberFormat = '#,##0.00'
    $ws.Range('D18:E27').HorizontalAlignment = -4108
    L $ws 'F28' 'รวมเป็นเงิน'; F $ws 'G28' '=SUM(G18:G27)' '#,##0.00'
    $ws.Range('F29').Formula = "=`"ภาษีมูลค่าเพิ่ม `"&TEXT($MD!`$C`$4,`"0%`")"; $ws.Range('F29').Font.Bold = $true
    F $ws 'G29' "=ROUND(G28*$MD!`$C`$4,2)" '#,##0.00'
    L $ws 'F30' 'รวมทั้งสิ้น'; F $ws 'G30' '=G28+G29' '#,##0.00'; $ws.Range('G30').Font.Bold = $true
    Box $ws 'F28:G30'; $ws.Range('F28:F30').HorizontalAlignment = -4152
    L $ws 'B31' 'จำนวนเงิน (ตัวอักษร):'; F $ws 'C31:G31' '=IF(G30=0,"",BAHTTEXT(G30))'

    $r = $ws.Range('A33:G33'); $r.Merge(); Put-Cell ($r) ('ข้อมูลการรับชำระเงิน'); $r.Font.Bold = $true; $r.Interior.Color = $C_HEAD
    L $ws 'B34' 'วิธีชำระเงิน:';          I $ws 'C34:D34' 'โอนเงินเข้าบัญชีบริษัท'
    L $ws 'E34' 'วันที่รับชำระ:';         I $ws 'F34:G34' $S.PayDate.Date
    L $ws 'B35' 'เลขที่อ้างอิงการโอน:';   I $ws 'C35:D35' $S.SlipRef '@'
    L $ws 'E35' 'ยอดที่ได้รับ (บาท):';    I $ws 'F35:G35' $S.Amount '#,##0.00'

    $r = $ws.Range('A37:G37'); $r.Merge(); Put-Cell ($r) ('เอกสารแนบ'); $r.Font.Bold = $true; $r.Interior.Color = $C_HEAD
    L $ws 'B38' '1. Memo ขออนุมัติขาย (FM-WH-01)';  I $ws 'C38' 'แนบ'
    L $ws 'B39' '2. สลิปการโอนเงิน';                 I $ws 'C39' 'แนบ'
    L $ws 'B40' '3. ใบขนของ / Gate Pass (FM-WH-02)'; I $ws 'C40' 'แนบ'
    foreach ($a in 'C38','C39','C40') { List $ws $a 'แนบ,ไม่แนบ'; $ws.Range($a).HorizontalAlignment = -4108 }
    $ws.Range('B38:B40').Font.Bold = $false

    Sign $ws 42 @('B:B','C:E','F:G') @('ผู้ขอ (คลังสินค้า)','ผู้ตรวจสอบ (บัญชีลูกหนี้)','ผู้อนุมัติ') @($S.Requester, '', '') @($S.ReqDate, $null, $null)
    if (-not $script:Tpl) { Put-Cell ($ws.Range('C43')) ('(                                        )'); Put-Cell ($ws.Range('F43')) ('(                                        )') }

    $r = $ws.Range('A47:G47'); $r.Merge(); Put-Cell ($r) ('สำหรับฝ่ายบัญชีลูกหนี้'); $r.Font.Bold = $true; $r.Interior.Color = $C_TITLE
    L $ws 'B48' 'เลขที่ใบแจ้งหนี้ (Invoice No.):'; I $ws 'C48:D48' ''
    L $ws 'E48' 'วันที่ออก:';                       I $ws 'F48:G48' ''
    Page $ws 'A1:G49'
}

function Build-Check($ws) {
    Init-Sheet $ws @(6, 52, 30, 12, 26)
    Header $ws 'แบบตรวจสอบเอกสารก่อนออกใบแจ้งหนี้ (AR Checklist)' 'FM-AR-02' 'E'
    L $ws 'B7' 'เลขที่เคส:';         I $ws 'C7' $S.Case
    L $ws 'B8' 'อ้างอิง Memo เลขที่:'; I $ws 'C8' $S.Memo
    L $ws 'B9' 'ผู้ตรวจ:';           I $ws 'C9' $S.Checker
    L $ws 'B10' 'วันที่ตรวจ:';        I $ws 'C10' $S.ReqDate

    TableHead $ws 12 @('ข้อ', 'รายการตรวจ', 'เอกสารที่เกี่ยวข้อง', 'ผล', 'หมายเหตุ')
    $chk = @(
        @('เอกสารครบ 4 ประเภท', 'ทุกเอกสาร'),
        @('Memo ได้รับอนุมัติ (มีผู้อนุมัติ + วันที่อนุมัติ)', 'Memo'),
        @('เลขที่ Memo อ้างอิงตรงกันทุกเอกสาร', 'Memo, ใบขน, ฟอร์มขอ Invoice'),
        @('ชื่อ Vendor ตรงกันทุกเอกสาร', 'ทุกเอกสาร'),
        @('เลขผู้เสียภาษี Vendor ตรงกัน', 'Memo, ฟอร์มขอ Invoice'),
        @('คลังต้นทางตรงกัน', 'Memo, ใบขน, ฟอร์มขอ Invoice'),
        @('รายการ รหัสสินทรัพย์ และจำนวนในใบขน ตรงกับ Memo', 'Memo, ใบขน'),
        @('รายการ จำนวน และราคาในฟอร์มขอ Invoice ตรงกับ Memo', 'Memo, ฟอร์มขอ Invoice'),
        @('ยอดรวมทั้งสิ้นใน Memo = ฟอร์มขอ Invoice', 'Memo, ฟอร์มขอ Invoice'),
        @('ยอดเงินในสลิป = ยอดรวมทั้งสิ้น', 'สลิป, ฟอร์มขอ Invoice'),
        @('ชื่อผู้โอนในสลิป = ชื่อ Vendor', 'สลิป, Memo'),
        @('ลำดับวันที่: อนุมัติ ≤ โอนเงิน ≤ ขนของออก ≤ ขอออก Invoice', 'ทุกเอกสาร')
    )
    for ($i = 0; $i -lt $chk.Count; $i++) {
        $row = 13 + $i
        $num = $ws.Range("A$row"); Put-Cell ($num) ([double]($i + 1)); $num.HorizontalAlignment = -4108
        Put-Cell ($ws.Cells($row,2)) ($chk[$i][0]); Put-Cell ($ws.Cells($row,3)) ($chk[$i][1])
        $c = $ws.Cells($row,4); $c.HorizontalAlignment = -4108
        if ($script:Tpl) { $c.Interior.Color = $C_INPUT; $ws.Cells($row,5).Interior.Color = $C_INPUT } else { Put-Cell ($c) ('ผ่าน') }
    }
    $last = 12 + $chk.Count
    List $ws "D13:D$last" "=$MD!`$B`$21:`$B`$22"
    Box $ws "A12:E$last"; $ws.Range("B13:C$last").WrapText = $true

    $s = $last + 2
    L $ws "B$s" 'จำนวนข้อที่ผ่าน:';   F $ws "C$s" "=COUNTIF(D13:D$last,`"ผ่าน`")&`" / $($chk.Count)`""
    L $ws "B$($s+1)" 'สรุปผลการตรวจ:'
    F $ws "C$($s+1):E$($s+1)" "=IF(COUNTIF(D13:D$last,`"ไม่ผ่าน`")>0,`"ตีกลับให้แก้ไขเอกสาร`",IF(COUNTIF(D13:D$last,`"ผ่าน`")=$($chk.Count),`"ออกใบแจ้งหนี้ได้`",`"ยังตรวจไม่ครบ`"))"
    $ws.Range("C$($s+1)").Font.Bold = $true; $ws.Range("C$($s+1)").Font.Size = 12
    L $ws "B$($s+2)" 'เหตุผลกรณีตีกลับ / อนุมัติแบบมีเงื่อนไข:'; I $ws "C$($s+2):E$($s+2)" ''
    Page $ws "A1:E$($s+3)"
}

function Build-Guide($ws) {
    Init-Sheet $ws @(4, 28, 90)
    L $ws 'B1' 'ชุดแบบฟอร์มขายเศษซากและสินทรัพย์ที่ไม่ใช้แล้ว (อุปกรณ์สำนักงาน)'; $ws.Range('B1').Font.Size = 14
    Put-Cell ($ws.Range('B2')) ('ข้อมูลทั้งหมดเป็นข้อมูลจำลองเพื่อใช้ทดสอบโปรเจค Document Intelligence (DS660)')
    $ws.Range('B2').Font.Italic = $true
    TableHead $ws 4 @('', 'Sheet', 'ใช้ทำอะไร / ใครกรอก')
    $rows = @(
        @('1_Memo', 'FM-WH-01 บันทึกขออนุมัติขาย: คลังสินค้ากรอก ผู้จัดการอนุมัติ (ราคาคิดยอดและ VAT อัตโนมัติ)'),
        @('2_สลิปโอนเงิน', 'สลิปจำลองเพื่อทดสอบ: ของจริงจะเป็นรูปหรือ PDF จากแอปธนาคาร ไม่ได้มาจาก Excel'),
        @('3_ใบขนของ', 'FM-WH-02 Gate Pass: คลังสินค้ากรอกตอนปล่อยของออก อ้างอิงเลขที่ Memo'),
        @('4_ขอออกInvoice', 'FM-AR-01 ฟอร์มขอออกใบแจ้งหนี้: คลังสินค้ากรอก ส่งให้บัญชีลูกหนี้ พร้อมเอกสารแนบ'),
        @('5_ตรวจเอกสาร_AR', 'FM-AR-02 Checklist ที่บัญชีลูกหนี้ใช้ตรวจ: ระบบ AI จะทำงานแทน checklist นี้ และใช้เป็นเฉลย (ground truth)'),
        @('ข้อมูลหลัก', 'Master data: อัตรา VAT, รายชื่อคลัง, รายชื่อ Vendor (แก้ที่นี่ที่เดียว)')
    )
    for ($i=0; $i -lt $rows.Count; $i++) { Put-Cell ($ws.Cells(5+$i,2)) ($rows[$i][0]); Put-Cell ($ws.Cells(5+$i,3)) ($rows[$i][1]) }
    Box $ws 'B4:C10'

    L $ws 'B12' 'สัญลักษณ์'
    $ws.Range('B13').Interior.Color = $C_INPUT; $ws.Range('B13').Borders.LineStyle = 1
    Put-Cell ($ws.Range('C13')) ('ช่องสีเหลือง = ช่องที่ต้องกรอก (ไฟล์ Template)  |  ช่องอื่นเป็นสูตร คำนวณอัตโนมัติ ห้ามแก้')
    Put-Cell ($ws.Range('C14')) ('ดูตัวอย่างการกรอกที่ถูกต้องได้ในไฟล์ CASE-2026-11-001.xlsx')

    L $ws 'B16' 'วิธี export เป็น PDF'
    Put-Cell ($ws.Range('C16')) ('เลือก sheet  >  File  >  Export  >  Create PDF/XPS  >  Options: เลือก Active sheet(s)')
    L $ws 'B17' 'ตั้งชื่อไฟล์'
    Put-Cell ($ws.Range('C17')) ('<เลขที่เคส>_<ลำดับ>_<ประเภท>.pdf  เช่น CASE-2026-11-001_01_Memo.pdf')

    L $ws 'B19' 'ลำดับขั้นตอนจริง'
    Put-Cell ($ws.Range('C19')) ('Memo อนุมัติ  ->  Vendor โอนเงิน (สลิป)  ->  ขนของออก (Gate Pass)  ->  ขอออก Invoice  ->  AR ตรวจ  ->  ออก Invoice')
    L $ws 'B20' 'Key ที่เชื่อมเอกสาร'
    Put-Cell ($ws.Range('C20')) ('เลขที่ Memo ต้องปรากฏในทุกเอกสาร (ใบขน, ฟอร์มขอ Invoice, บันทึกช่วยจำในสลิป)')

    L $ws 'B22' 'ไอเดียทำเคสผิด (ทดสอบ AI)'
    $err = @('ยอดเงินในสลิปไม่ตรงกับยอดรวมทั้งสิ้น', 'ชื่อ Vendor สะกดต่างกัน เช่น "บจก. รีไซเคิลไทย" (ควรผ่านแบบมีเงื่อนไข)',
             'Memo ผลการพิจารณา = รอพิจารณา หรือไม่มีผู้อนุมัติ', 'จำนวนในใบขนไม่ตรงกับ Memo', 'เลขที่ Memo อ้างอิงผิด 1 หลัก',
             'วันที่ขนของออกก่อนวันที่โอนเงิน', 'ไม่แนบสลิป หรือเอกสารขาด', 'เลขผู้เสียภาษีไม่ตรงกัน')
    for ($i=0; $i -lt $err.Count; $i++) { Put-Cell ($ws.Cells(22+$i,3)) ("- $($err[$i])") }
}

function Build-Workbook($tpl, $path, $pdfDir, $prefix) {
    $script:Tpl = $tpl
    $wb = $script:xl.Workbooks.Add()
    while ($wb.Worksheets.Count -lt 7) { $wb.Worksheets.Add([Type]::Missing, $wb.Worksheets.Item($wb.Worksheets.Count)) | Out-Null }
    $names = @('วิธีใช้', '1_Memo', '2_สลิปโอนเงิน', '3_ใบขนของ', '4_ขอออกInvoice', '5_ตรวจเอกสาร_AR', 'ข้อมูลหลัก')
    for ($i=0; $i -lt 7; $i++) { $wb.Worksheets.Item($i+1).Name = $names[$i] }
    Build-Master   $wb.Worksheets.Item('ข้อมูลหลัก')
    Build-Memo     $wb.Worksheets.Item('1_Memo')
    Build-Slip     $wb.Worksheets.Item('2_สลิปโอนเงิน')
    Build-GatePass $wb.Worksheets.Item('3_ใบขนของ')
    Build-InvReq   $wb.Worksheets.Item('4_ขอออกInvoice')
    Build-Check    $wb.Worksheets.Item('5_ตรวจเอกสาร_AR')
    Build-Guide    $wb.Worksheets.Item('วิธีใช้')
    $wb.Worksheets.Item('วิธีใช้').Activate()
    $script:xl.CalculateFull()
    if (Test-Path $path) { Remove-Item $path -Force }
    $wb.SaveAs($path, 51)
    if ($pdfDir) {
        $map = @(@('1_Memo','01_Memo'), @('2_สลิปโอนเงิน','02_Slip'), @('3_ใบขนของ','03_GatePass'), @('4_ขอออกInvoice','04_InvoiceRequest'))
        foreach ($m in $map) {
            $out = Join-Path $pdfDir "${prefix}_$($m[1]).pdf"
            $wb.Worksheets.Item($m[0]).ExportAsFixedFormat(0, $out)
        }
    }
    $wb.Close($false)
}

New-Item -ItemType Directory -Force $OutDir | Out-Null
$caseDir = Join-Path $OutDir $S.Case
New-Item -ItemType Directory -Force $caseDir | Out-Null

$script:xl = New-Object -ComObject Excel.Application
$script:xl.Visible = $false; $script:xl.DisplayAlerts = $false
try {
    Build-Workbook $true  (Join-Path $OutDir 'Template_แบบฟอร์มขายเศษซาก.xlsx') $null $null
    Build-Workbook $false (Join-Path $caseDir "$($S.Case).xlsx") $caseDir $S.Case
    Write-Output 'DONE'
} finally {
    $script:xl.Quit()
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($script:xl)
}
