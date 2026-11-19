# สร้างเคสทดสอบ 50 ชุด จากไฟล์เคสตัวอย่าง (ใช้ Excel ผ่าน COM)
# ผลลัพธ์: forms\test_cases\TC-xxx\*.pdf + answer_key.csv + ground_truth_fields.csv
param(
    [string]$Base    = (Join-Path $PSScriptRoot 'CASE-2026-11-001\CASE-2026-11-001.xlsx'),
    [string]$OutRoot = (Join-Path $PSScriptRoot 'test_cases'),
    [int]$Seed = 660
)
$ErrorActionPreference = 'Stop'
$inv = [Globalization.CultureInfo]::InvariantCulture
$rng = New-Object System.Random $Seed
function Rand($a, $b) { $script:rng.Next($a, $b + 1) }            # inclusive
function Pick($arr) { $arr[$script:rng.Next(0, $arr.Count)] }
function D($d) { $d.ToString('dd/MM/yyyy', $script:inv) }

function Put($ws, $a, $v) {
    $c = $ws.Range($a).Cells(1, 1)
    if ($null -eq $v) { $c.Formula = ''; return }
    if ($v -is [datetime]) { $c.Formula = $v.ToOADate().ToString($script:inv) }
    elseif ($v -is [string]) { $c.Formula = "'" + $v }
    else { $c.Formula = ([double]$v).ToString($script:inv) }
}

# ---------------- master data (ตรงกับ sheet ข้อมูลหลัก) ----------------
$WHS = @(
    @{ Code='WH-BKK01'; Name='คลังสำนักงานใหญ่ (บางนา)'; Req='นายสมชาย ใจดี';      Guard='นายสมศักดิ์ เฝ้าประตู' },
    @{ Code='WH-CBI01'; Name='คลังชลบุรี (อมตะนคร)';     Req='นางสาวพรทิพย์ ขยันดี'; Guard='นายบุญมา รักษาการณ์' },
    @{ Code='WH-AYT01'; Name='คลังอยุธยา (โรจนะ)';       Req='นายวีระ มั่นคง';       Guard='นายสมหมาย ยืนยาม' }
)
$VENDORS = @(
    @{ Name='บริษัท รีไซเคิลไทย จำกัด';       Short='บจก. รีไซเคิลไทย';     Tax='0105599999012'; Addr='99/9 หมู่ 9 ตำบลบางพลีใหญ่ อำเภอบางพลี จังหวัดสมุทรปราการ 10540'; Person='นายมานพ ซื้อดี';     Tel='08-0000-0000' },
    @{ Name='ห้างหุ้นส่วนจำกัด กรีนเมทัล';     Short='หจก. กรีนเมทัล';       Tax='0103599999023'; Addr='45 ถนนพระราม 2 แขวงแสมดำ เขตบางขุนเทียน กรุงเทพมหานคร 10150';   Person='นายเขียว เหล็กดี';    Tel='08-1111-1111' },
    @{ Name='บริษัท อีเวสต์ โซลูชั่น จำกัด';   Short='บจก. อีเวสต์ โซลูชั่น'; Tax='0205599999034'; Addr='8/8 หมู่ 3 ตำบลบ้านเก่า อำเภอพานทอง จังหวัดชลบุรี 20160';         Person='นางสาวอรุณี จัดการ';  Tel='08-2222-2222' },
    @{ Name='ร้านรับซื้อของเก่า เจริญทรัพย์'; Short='ร้านเจริญทรัพย์';      Tax='3149999999045'; Addr='12 หมู่ 1 ตำบลคานหาม อำเภออุทัย จังหวัดพระนครศรีอยุธยา 13210';  Person='นายเจริญ ทรัพย์มาก';  Tel='08-3333-3333' }
)
# name, code prefix, unit, min price, max price, kg per unit (0 = sold by kg)
$CATALOG = @(
    @('เครื่องคอมพิวเตอร์ตั้งโต๊ะ (ชำรุด)', 'FA-IT', 'เครื่อง', 300, 450, 8),
    @('โน้ตบุ๊ก (ชำรุด)',                   'FA-IT', 'เครื่อง', 400, 700, 2.5),
    @('จอมอนิเตอร์ LCD 19 นิ้ว',             'FA-IT', 'จอ',     100, 200, 4),
    @('เครื่องพิมพ์เลเซอร์ (ชำรุด)',           'FA-IT', 'เครื่อง', 300, 500, 15),
    @('เครื่องถ่ายเอกสาร (ชำรุด)',            'FA-IT', 'เครื่อง', 1500, 3000, 80),
    @('เครื่องสำรองไฟ UPS (ชำรุด)',           'FA-IT', 'เครื่อง', 150, 300, 10),
    @('เก้าอี้สำนักงาน (ชำรุด)',               'FA-FN', 'ตัว',    50, 120, 10),
    @('โต๊ะทำงานเหล็ก',                      'FA-FN', 'ตัว',    200, 400, 35),
    @('ตู้เอกสารเหล็ก 4 ลิ้นชัก',              'FA-FN', 'ตู้',     400, 600, 40),
    @('เครื่องปรับอากาศ 12000 BTU (ชำรุด)',   'FA-EQ', 'เครื่อง', 800, 1500, 35),
    @('เศษสายไฟและสายแลน',                  'SC-CB', 'กิโลกรัม', 20, 40, 0),
    @('กระดาษเอกสารเก่า',                    'SC-PP', 'กิโลกรัม', 3, 6, 0)
)
$APPROVER = 'นางสาววิไล รักงาน'
$CHECKER  = 'นางสาวสุดา ตรวจดี'
$AR_CHECK = 'นางสาวกานดา บัญชีดี'
$BLANK_NAME = '(                                        )'
$BLANK_DATE = 'วันที่ ......../......../........'

# ---------------- scenarios ----------------
$DESC = @{
    'OK'  = @('PASS',        '',     'เอกสารถูกต้องครบถ้วน')
    'C1'  = @('CONDITIONAL', '11',   'ชื่อผู้โอนในสลิปเป็นชื่อย่อของ Vendor (บจก./หจก.) ต้องให้คนยืนยัน')
    'C2'  = @('CONDITIONAL', '11',   'ผู้โอนเป็นบุคคล (ผู้ติดต่อของ Vendor) โอนแทนบริษัท')
    'E1'  = @('REJECT',      '10',   'ยอดเงินในสลิปไม่ตรงกับยอดรวมทั้งสิ้น')
    'E2'  = @('REJECT',      '2',    'Memo ยังไม่ได้รับอนุมัติ')
    'E3'  = @('REJECT',      '4;5',  'ชื่อลูกค้าและเลขภาษีในฟอร์มขอ Invoice เป็นคนละ Vendor กับ Memo')
    'E4'  = @('REJECT',      '7',    'จำนวนสินค้าในใบขนไม่ตรงกับ Memo')
    'E5'  = @('REJECT',      '3',    'เลขที่ Memo อ้างอิงในใบขนไม่ถูกต้อง')
    'E6'  = @('REJECT',      '12',   'ขนของออกก่อนวันที่โอนเงิน')
    'E7S' = @('REJECT',      '1',    'ไม่มีสลิปการโอนเงิน (เอกสารไม่ครบ)')
    'E7G' = @('REJECT',      '1',    'ไม่มีใบขนของ (เอกสารไม่ครบ)')
    'E8'  = @('REJECT',      '5',    'เลขผู้เสียภาษีในฟอร์มขอ Invoice ไม่ตรงกับ Memo')
    'E9'  = @('REJECT',      '8;9;10','ราคาต่อหน่วยในฟอร์มขอ Invoice ไม่ตรงกับ Memo ทำให้ยอดรวมไม่ตรง')
    'E10' = @('REJECT',      '6',    'คลังต้นทางในใบขนไม่ตรงกับ Memo')
}
$plan = @()
$plan += ,'OK' * 25
$plan += ,'C1' * 3; $plan += 'C2'
$plan += ,'E1' * 3; $plan += ,'E2' * 3; $plan += ,'E3' * 2; $plan += ,'E4' * 3; $plan += ,'E5' * 2
$plan += ,'E6' * 2; $plan += 'E7S'; $plan += 'E7G'; $plan += 'E8'; $plan += ,'E9' * 2; $plan += 'E10'
$plan = @($plan | ForEach-Object { $_ })
# shuffle
for ($i = $plan.Count - 1; $i -gt 0; $i--) { $j = $rng.Next(0, $i + 1); $t = $plan[$i]; $plan[$i] = $plan[$j]; $plan[$j] = $t }

# ---------------- build ----------------
if (Test-Path $OutRoot) { Remove-Item -Recurse -Force $OutRoot }
New-Item -ItemType Directory -Force $OutRoot | Out-Null
$key = New-Object System.Collections.Generic.List[object]
$truth = New-Object System.Collections.Generic.List[object]
$monthSeq = @{}
$e1n = 0; $e2n = 0

$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false; $xl.DisplayAlerts = $false; $xl.ScreenUpdating = $false
try {
for ($n = 0; $n -lt $plan.Count; $n++) {
    $sc = $plan[$n]
    $tc = 'TC-{0:000}' -f ($n + 1)

    # dates spread 1 Sep - 15 Nov 2026
    $memoDate = ([datetime]'2026-09-01').AddDays([math]::Floor($n * 76 / $plan.Count))
    $mKey = $memoDate.ToString('yyyy-MM', $inv)
    if (-not $monthSeq.ContainsKey($mKey)) { $monthSeq[$mKey] = 0 }
    $monthSeq[$mKey]++
    $seq = '{0:000}' -f $monthSeq[$mKey]
    $ym = $memoDate.ToString('yyyy-MM', $inv)
    $memoNo = "MEMO-WH-$ym-$seq"; $gpNo = "GP-$ym-$seq"; $reqNo = "INVREQ-$ym-$seq"; $caseNo = "CASE-$ym-$seq"

    $approveDate = $memoDate.AddDays((Rand 1 3))
    $payDate = $approveDate.AddDays((Rand 1 3)).AddHours((Rand 9 16)).AddMinutes((Rand 0 59))
    $shipDate = $payDate.Date.AddDays((Rand 1 3))
    $reqDate = $shipDate.AddDays((Rand 0 2))

    $wh = Pick $WHS
    $vd = Pick $VENDORS
    $nItems = Rand 2 6
    $idx = 0..($CATALOG.Count - 1) | Sort-Object { $rng.Next() } | Select-Object -First $nItems
    $items = @()
    foreach ($k in $idx) {
        $c = $CATALOG[$k]
        if ($c[5] -eq 0) { $qty = (Rand 5 50) * 10; $price = Rand $c[3] $c[4]; $kg = $qty }
        else { $qty = Rand 2 30; $price = (Rand ($c[3] / 10) ($c[4] / 10)) * 10; $kg = $qty * $c[5] }
        $items += @{ B = $c[0]; C = ('{0}-{1:0000}' -f $c[1], (Rand 1 999)); D = $qty; E = $c[2]; F = $price; W = $kg }
    }
    $sum = 0; foreach ($it in $items) { $sum += $it.D * $it.F }
    $vat = [math]::Round($sum * 0.07, 2, [MidpointRounding]::AwayFromZero)
    $total = $sum + $vat

    # document-level values (start correct, then mutate)
    $docs = @('Memo', 'Slip', 'GatePass', 'InvoiceRequest')
    $status = 'อนุมัติ'; $apprName = $APPROVER; $apprDate = $approveDate
    $payer = $vd.Name; $slipAmt = $total
    $gpRef = $memoNo; $gpWh = $wh; $gpItems = @($items | ForEach-Object { $_.Clone() })
    $invName = $vd.Name; $invTax = $vd.Tax; $invAddr = $vd.Addr
    $invItems = @($items | ForEach-Object { $_.Clone() })
    $note = ''
    switch ($sc) {
        'C1'  { $payer = $vd.Short }
        'C2'  { $payer = $vd.Person }
        'E1'  { $e1n++; if ($e1n -eq 1) { $slipAmt = $sum; $note = 'โอนเฉพาะยอดก่อน VAT' } else { $slipAmt = $total - (Rand 5 30) * 100; $note = 'โอนขาด' } }
        'E2'  { $e2n++; if ($e2n -eq 2) { $status = 'ไม่อนุมัติ' } else { $status = 'รอพิจารณา'; $apprName = $null; $apprDate = $null } }
        'E3'  { $o = Pick @($VENDORS | Where-Object { $_.Name -ne $vd.Name }); $invName = $o.Name; $invTax = $o.Tax; $invAddr = $o.Addr }
        'E4'  { $j = $rng.Next(0, $gpItems.Count); $gpItems[$j].D = $gpItems[$j].D + (Rand 1 5) * (Pick @(1, -1)); if ($gpItems[$j].D -lt 1) { $gpItems[$j].D += 6 }
                if ($items[$j].W -eq $items[$j].D) { $gpItems[$j].W = $gpItems[$j].D } else { $gpItems[$j].W = $gpItems[$j].D * ($items[$j].W / $items[$j].D) }
                $note = "รายการที่ $($j+1): Memo $($items[$j].D) / ใบขน $($gpItems[$j].D)" }
        'E5'  { $gpRef = "MEMO-WH-$ym-" + ('{0:000}' -f ($monthSeq[$mKey] + 10)); $note = "ใบขนอ้างอิง $gpRef" }
        'E6'  { $payDate = $approveDate.AddDays(3).AddHours(14).AddMinutes((Rand 0 59)); $shipDate = $approveDate.AddDays(1); $reqDate = $payDate.Date.AddDays(1) }
        'E7S' { $docs = @('Memo', 'GatePass', 'InvoiceRequest') }
        'E7G' { $docs = @('Memo', 'Slip', 'InvoiceRequest') }
        'E8'  { $p = Rand 3 11; $ch = [char](48 + ((([int][string]$invTax[$p]) + (Rand 1 8)) % 10)); $invTax = $invTax.Substring(0, $p) + $ch + $invTax.Substring($p + 1); $note = "เลขภาษี Invoice: $invTax" }
        'E9'  { $j = $rng.Next(0, $invItems.Count); $invItems[$j].F = $invItems[$j].F + (Pick @(10, 50, 100)); $note = "รายการที่ $($j+1): Memo $($items[$j].F) / Invoice $($invItems[$j].F)" }
        'E10' { $gpWh = Pick @($WHS | Where-Object { $_.Code -ne $wh.Code }) }
    }
    if ($sc -eq 'E3' -or $sc -eq 'E8') { if (-not $note) { $note = "Invoice: $invName / $invTax" } }
    $invSum = 0; foreach ($it in $invItems) { $invSum += $it.D * $it.F }
    $invTotal = $invSum + [math]::Round($invSum * 0.07, 2, [MidpointRounding]::AwayFromZero)
    $slipRef = $payDate.ToString('yyyyMMddHHmm', $inv) + (Rand 1000 9999)
    $plate = '{0}{1}-{2}' -f (Rand 1 9), (Pick @('กข','ขค','งจ','ฒล','บท','ผย')), (Rand 1000 9999)
    $driver = Pick @('นายประเสริฐ ขนส่ง', 'นายสมพงษ์ ขับดี', 'นายชาญ รถเร็ว', 'นายอำนาจ บรรทุก')

    # ---------- write workbook ----------
    $dir = Join-Path $OutRoot $tc; New-Item -ItemType Directory -Force $dir | Out-Null
    $wb = $xl.Workbooks.Open($Base)
    $m = $wb.Worksheets.Item('1_Memo')
    Put $m 'C7' $memoNo; Put $m 'F7' $memoDate; Put $m 'C9' $wh.Req; Put $m 'C10' $wh.Name
    Put $m 'C11' $vd.Name; Put $m 'C12' $vd.Tax
    [void]$m.Range('B16:F25').ClearContents()
    for ($i = 0; $i -lt $items.Count; $i++) { $r = 16 + $i; foreach ($col in 'B','C','D','E','F') { Put $m "$col$r" $items[$i][$col] } }
    Put $m 'B33' "( $($wh.Req) )"; Put $m 'C33' "( $CHECKER )"
    Put $m 'B35' "วันที่ $(D $memoDate)"; Put $m 'C35' "วันที่ $(D $memoDate)"
    if ($apprName) { Put $m 'F33' "( $apprName )"; Put $m 'F35' "วันที่ $(D $apprDate)"; Put $m 'F37' $apprDate }
    else { Put $m 'F33' $BLANK_NAME; Put $m 'F35' $BLANK_DATE; Put $m 'F37' $null }
    Put $m 'C37' $status

    $s = $wb.Worksheets.Item('2_สลิปโอนเงิน')
    Put $s 'C5' $payDate; Put $s 'C6' $slipRef; Put $s 'C8' $payer
    Put $s 'C9' ('xxx-x-x{0}-x' -f (Rand 1000 9999)); Put $s 'C16' $slipAmt
    Put $s 'C18' "ชำระค่าเศษซาก $memoNo"

    $g = $wb.Worksheets.Item('3_ใบขนของ')
    Put $g 'C7' $gpNo; Put $g 'F7' $shipDate; Put $g 'C8' $gpRef; Put $g 'F8' $gpWh.Name; Put $g 'C9' $vd.Name
    Put $g 'C10' $plate; Put $g 'F10' $driver
    [void]$g.Range('B13:G22').ClearContents()
    for ($i = 0; $i -lt $gpItems.Count; $i++) { $r = 13 + $i; Put $g "B$r" $gpItems[$i].B; Put $g "C$r" $gpItems[$i].C; Put $g "D$r" $gpItems[$i].D; Put $g "E$r" $gpItems[$i].E; Put $g "F$r" $gpItems[$i].W }
    Put $g 'B28' "( $($gpWh.Req) )"; Put $g 'C28' "( $($gpWh.Guard) )"; Put $g 'F28' "( $driver )"
    foreach ($a in 'B30','C30','F30') { Put $g $a "วันที่ $(D $shipDate)" }

    $q = $wb.Worksheets.Item('4_ขอออกInvoice')
    Put $q 'C7' $reqNo; Put $q 'F7' $reqDate; Put $q 'C8' $memoNo; Put $q 'F8' $gpNo; Put $q 'F9' $wh.Name
    Put $q 'C12' $invName; Put $q 'C13' $invAddr; Put $q 'C14' $invTax; Put $q 'C15' "$($vd.Person)  โทร $($vd.Tel)"
    [void]$q.Range('B18:F27').ClearContents()
    for ($i = 0; $i -lt $invItems.Count; $i++) { $r = 18 + $i; foreach ($col in 'B','C','D','E','F') { Put $q "$col$r" $invItems[$i][$col] } }
    Put $q 'F34' $payDate.Date; Put $q 'C35' $slipRef; Put $q 'F35' $slipAmt
    Put $q 'B43' "( $($wh.Req) )"; Put $q 'B45' "วันที่ $(D $reqDate)"

    # AR checklist = answer for this case
    $exp = $DESC[$sc]
    $failed = @(); if ($exp[1]) { $failed = $exp[1].Split(';') | ForEach-Object { [int]$_ } }
    $ck = $wb.Worksheets.Item('5_ตรวจเอกสาร_AR')
    Put $ck 'C7' $caseNo; Put $ck 'C8' $memoNo; Put $ck 'C9' $AR_CHECK; Put $ck 'C10' $reqDate.AddDays(1)
    for ($i = 1; $i -le 12; $i++) {
        $r = 12 + $i
        if ($exp[0] -eq 'REJECT' -and $failed -contains $i) { Put $ck "D$r" 'ไม่ผ่าน'; Put $ck "E$r" $exp[2] }
        else { Put $ck "D$r" 'ผ่าน'; if ($exp[0] -eq 'CONDITIONAL' -and $failed -contains $i) { Put $ck "E$r" 'ชื่อใกล้เคียง ต้องให้คนยืนยัน' } else { Put $ck "E$r" $null } }
    }
    if ($exp[0] -eq 'PASS') { Put $ck 'C28' $null } else { Put $ck 'C28' $exp[2] }

    $xl.Calculate()
    $wb.SaveAs((Join-Path $dir "$tc.xlsx"), 51)
    $map = @{ Memo = @('1_Memo', '01_Memo'); Slip = @('2_สลิปโอนเงิน', '02_Slip'); GatePass = @('3_ใบขนของ', '03_GatePass'); InvoiceRequest = @('4_ขอออกInvoice', '04_InvoiceRequest') }
    foreach ($d in $docs) { $wb.Worksheets.Item($map[$d][0]).ExportAsFixedFormat(0, (Join-Path $dir "${tc}_$($map[$d][1]).pdf")) }
    $wb.Close($false)

    # ---------- answer key ----------
    $key.Add([pscustomobject]@{
        case_id = $tc; case_no = $caseNo; scenario = $sc; expected_result = $exp[0]
        failed_checks = $exp[1]; reason = $exp[2]; detail = $note
        docs_included = ($docs -join ';'); month = $mKey; memo_no = $memoNo
        warehouse_code = $wh.Code; warehouse = $wh.Name; vendor = $vd.Name
        n_items = $items.Count; subtotal = $sum; vat = $vat; total = $total
    })
    $truth.Add([pscustomobject]@{
        case_id = $tc
        memo_no = $memoNo; memo_date = (D $memoDate); memo_warehouse = $wh.Name; memo_vendor = $vd.Name; memo_vendor_tax = $vd.Tax
        memo_status = $status; memo_approver = $(if ($apprName) { $apprName } else { '' }); memo_approve_date = $(if ($apprDate) { D $apprDate } else { '' })
        memo_subtotal = $sum; memo_vat = $vat; memo_total = $total
        slip_present = ($docs -contains 'Slip'); slip_datetime = $payDate.ToString('dd/MM/yyyy HH:mm', $inv); slip_payer = $payer; slip_amount = $slipAmt; slip_ref = $slipRef
        gp_present = ($docs -contains 'GatePass'); gp_no = $gpNo; gp_date = (D $shipDate); gp_memo_ref = $gpRef; gp_warehouse = $gpWh.Name
        gp_total_qty = (($gpItems | ForEach-Object { $_.D }) | Measure-Object -Sum).Sum
        inv_req_no = $reqNo; inv_req_date = (D $reqDate); inv_memo_ref = $memoNo; inv_customer = $invName; inv_tax = $invTax; inv_total = $invTotal
    })
    Write-Output ("{0} {1,-4} {2,-11} {3}" -f $tc, $sc, $exp[0], $memoNo)
}
} finally {
    $xl.Quit(); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($xl)
}
$key   | Export-Csv (Join-Path $OutRoot 'answer_key.csv') -NoTypeInformation -Encoding UTF8
$truth | Export-Csv (Join-Path $OutRoot 'ground_truth_fields.csv') -NoTypeInformation -Encoding UTF8
Write-Output 'DONE'
