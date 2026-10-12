param(
    [string]$OutputPath = (Join-Path $PSScriptRoot "electrical_test_drawing.png")
)

Add-Type -AssemblyName System.Drawing

$width = 1700
$height = 1200
$bitmap = [System.Drawing.Bitmap]::new($width, $height)
$bitmap.SetResolution(144, 144)
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$graphics.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
$graphics.Clear([System.Drawing.Color]::White)

$black = [System.Drawing.Color]::FromArgb(24, 28, 34)
$blue = [System.Drawing.Color]::FromArgb(18, 70, 140)
$green = [System.Drawing.Color]::FromArgb(20, 130, 85)
$gray = [System.Drawing.Color]::FromArgb(110, 118, 128)
$red = [System.Drawing.Color]::FromArgb(188, 45, 45)

function New-Pen([System.Drawing.Color]$color, [single]$width, [System.Drawing.Drawing2D.DashStyle]$style = [System.Drawing.Drawing2D.DashStyle]::Solid) {
    $pen = [System.Drawing.Pen]::new($color, $width)
    $pen.DashStyle = $style
    return $pen
}

function New-TextFont([single]$size, [System.Drawing.FontStyle]$style = [System.Drawing.FontStyle]::Regular) {
    return [System.Drawing.Font]::new("Microsoft YaHei", $size, $style, [System.Drawing.GraphicsUnit]::Pixel)
}

function Draw-Text([string]$text, [single]$x, [single]$y, [single]$size, [System.Drawing.FontStyle]$style, [System.Drawing.Color]$color) {
    $font = New-TextFont $size $style
    $brush = [System.Drawing.SolidBrush]::new($color)
    $graphics.DrawString($text, $font, $brush, $x, $y)
    $brush.Dispose()
    $font.Dispose()
}

$outerPen = New-Pen $black 3
$innerPen = New-Pen $gray 1
$graphics.DrawRectangle($outerPen, 34, 34, $width - 68, $height - 68)
$graphics.DrawRectangle($innerPen, 48, 48, $width - 96, $height - 96)

Draw-Text "电气控制原理图 / ELECTRICAL CONTROL DRAWING" 72 66 24 ([System.Drawing.FontStyle]::Bold) $blue
Draw-Text "电机启停控制回路" 72 112 38 ([System.Drawing.FontStyle]::Bold) $black
Draw-Text "设备编号：EL-2024-018" 72 176 24 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "额定电压：AC220V" 72 214 24 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "导线规格：BV2.5 mm²" 72 252 24 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "功能：正反转控制" 72 290 24 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "备注：必须可靠接地" 72 328 24 ([System.Drawing.FontStyle]::Regular) $red

$wirePen = New-Pen $black 3
$powerPen = New-Pen $red 3.5
$controlPen = New-Pen $green 2.5
$dashPen = New-Pen $gray 1.5 ([System.Drawing.Drawing2D.DashStyle]::Dash)

# Power rails.
$graphics.DrawLine($powerPen, 150, 440, 1510, 440)
$graphics.DrawLine($powerPen, 150, 970, 1510, 970)
Draw-Text "L" 112 414 25 ([System.Drawing.FontStyle]::Bold) $red
Draw-Text "N" 112 946 25 ([System.Drawing.FontStyle]::Bold) $red
Draw-Text "AC220V" 1050 395 20 ([System.Drawing.FontStyle]::Bold) $red

# Main branch: fuse, switch, contactor, motor.
$graphics.DrawLine($wirePen, 270, 440, 270, 510)
$graphics.DrawRectangle($wirePen, 245, 510, 50, 80)
$graphics.DrawLine($wirePen, 270, 590, 270, 670)
Draw-Text "FU1" 305 538 20 ([System.Drawing.FontStyle]::Regular) $blue

$graphics.DrawLine($wirePen, 270, 670, 270, 735)
$graphics.DrawLine($wirePen, 235, 735, 315, 700)
$graphics.DrawEllipse($wirePen, 225, 730, 18, 18)
$graphics.DrawEllipse($wirePen, 307, 690, 18, 18)
Draw-Text "SB1" 320 700 20 ([System.Drawing.FontStyle]::Regular) $green

$graphics.DrawLine($wirePen, 270, 735, 270, 790)
$graphics.DrawRectangle($wirePen, 235, 790, 70, 95)
$graphics.DrawLine($wirePen, 245, 810, 295, 865)
$graphics.DrawLine($wirePen, 295, 810, 245, 865)
Draw-Text "KM1" 320 815 20 ([System.Drawing.FontStyle]::Regular) $blue

$graphics.DrawLine($wirePen, 270, 885, 270, 970)
$graphics.DrawEllipse($wirePen, 210, 790, 120, 120)
Draw-Text "M" 250 830 38 ([System.Drawing.FontStyle]::Bold) $blue

# Parallel start branch.
$graphics.DrawLine($wirePen, 270, 735, 540, 735)
$graphics.DrawLine($wirePen, 540, 735, 540, 805)
$graphics.DrawLine($wirePen, 505, 805, 575, 805)
$graphics.DrawLine($wirePen, 505, 850, 575, 850)
$graphics.DrawLine($wirePen, 540, 805, 540, 850)
Draw-Text "SB2" 585 805 20 ([System.Drawing.FontStyle]::Regular) $green
$graphics.DrawLine($wirePen, 540, 850, 540, 970)

# Contactor coil and indicator lamp branch.
$graphics.DrawLine($wirePen, 540, 735, 840, 735)
$graphics.DrawLine($wirePen, 840, 735, 840, 805)
$graphics.DrawRectangle($wirePen, 805, 805, 70, 100)
Draw-Text "KM1" 892 830 20 ([System.Drawing.FontStyle]::Regular) $blue
$graphics.DrawLine($wirePen, 840, 905, 840, 970)

$graphics.DrawLine($controlPen, 840, 735, 1110, 735)
$graphics.DrawLine($controlPen, 1110, 735, 1110, 805)
$graphics.DrawEllipse($controlPen, 1080, 805, 60, 60)
$graphics.DrawLine($controlPen, 1095, 820, 1125, 850)
$graphics.DrawLine($controlPen, 1125, 820, 1095, 850)
Draw-Text "HL1" 1165 815 20 ([System.Drawing.FontStyle]::Regular) $green
$graphics.DrawLine($controlPen, 1110, 865, 1110, 970)

# Motor protection contact.
$graphics.DrawLine($wirePen, 1110, 970, 1370, 970)
$graphics.DrawLine($wirePen, 1370, 970, 1370, 900)
$graphics.DrawRectangle($wirePen, 1335, 820, 70, 80)
$graphics.DrawLine($wirePen, 1345, 840, 1395, 880)
Draw-Text "FR1" 1420 838 20 ([System.Drawing.FontStyle]::Regular) $red
$graphics.DrawLine($wirePen, 1370, 820, 1370, 735)
$graphics.DrawLine($wirePen, 1370, 735, 840, 735)

# Ground.
$graphics.DrawLine($wirePen, 1510, 970, 1510, 1040)
$graphics.DrawLine($wirePen, 1470, 1040, 1550, 1040)
$graphics.DrawLine($wirePen, 1484, 1054, 1536, 1054)
$graphics.DrawLine($wirePen, 1498, 1068, 1522, 1068)
Draw-Text "PE" 1500 1085 20 ([System.Drawing.FontStyle]::Bold) $red

Draw-Text "技术要求" 72 840 26 ([System.Drawing.FontStyle]::Bold) $blue
Draw-Text "1. 导线颜色和线径按电气规范执行。" 92 882 22 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "2. 接线端子编号必须清晰、牢固。" 92 918 22 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "3. 通电前检查绝缘和接地电阻。" 92 954 22 ([System.Drawing.FontStyle]::Regular) $black

$titlePen = New-Pen $black 2
$graphics.DrawRectangle($titlePen, 980, 860, 650, 260)
$graphics.DrawLine($titlePen, 980, 930, 1630, 930)
$graphics.DrawLine($titlePen, 980, 1000, 1630, 1000)
$graphics.DrawLine($titlePen, 980, 1070, 1630, 1070)
$graphics.DrawLine($titlePen, 1280, 860, 1280, 1120)
$graphics.DrawLine($titlePen, 1450, 860, 1450, 1120)

Draw-Text "图纸名称" 1000 885 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "电机启停控制回路" 1320 883 22 ([System.Drawing.FontStyle]::Bold) $black
Draw-Text "设备编号" 1000 960 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "EL-2024-018" 1300 958 22 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "额定电压" 1000 1030 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "AC220V" 1300 1028 22 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "图号" 1000 1094 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "DWG-EL-018-A" 1300 1092 20 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "版本" 1470 960 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "V1.0" 1540 958 22 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "设计" 1470 1030 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "ICT TEAM" 1540 1028 18 ([System.Drawing.FontStyle]::Regular) $black

$graphics.Dispose()
$bitmap.Save($OutputPath, [System.Drawing.Imaging.ImageFormat]::Png)
$bitmap.Dispose()
Write-Output $OutputPath
