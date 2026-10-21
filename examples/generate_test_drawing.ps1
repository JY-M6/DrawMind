param(
    [string]$OutputPath = (Join-Path $PSScriptRoot "mechanical_test_drawing.png"),
    [string]$BoxesPath = (Join-Path $PSScriptRoot "mechanical_test_drawing.boxes.json")
)

# 本脚本既绘制合成图纸，也顺带量出每个字符串的实测包围框。
# 量框与画图走同一段代码，避免示例坐标与图片内容不一致（C 的原图证据交互需要这份坐标）。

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
$blue = [System.Drawing.Color]::FromArgb(25, 74, 130)
$gray = [System.Drawing.Color]::FromArgb(110, 118, 128)
$red = [System.Drawing.Color]::FromArgb(180, 45, 45)

function New-Pen([System.Drawing.Color]$color, [single]$width, [System.Drawing.Drawing2D.DashStyle]$style = [System.Drawing.Drawing2D.DashStyle]::Solid) {
    $pen = [System.Drawing.Pen]::new($color, $width)
    $pen.DashStyle = $style
    return $pen
}

function New-TextFont([single]$size, [System.Drawing.FontStyle]$style = [System.Drawing.FontStyle]::Regular) {
    return [System.Drawing.Font]::new("Microsoft YaHei", $size, $style, [System.Drawing.GraphicsUnit]::Pixel)
}

$script:boxList = [System.Collections.Generic.List[object]]::new()
$typographic = [System.Drawing.StringFormat]::GenericTypographic

function Draw-Text([string]$text, [single]$x, [single]$y, [single]$size, [System.Drawing.FontStyle]$style = [System.Drawing.FontStyle]::Regular, [System.Drawing.Color]$color = $black) {
    $font = New-TextFont $size $style
    $brush = [System.Drawing.SolidBrush]::new($color)
    $graphics.DrawString($text, $font, $brush, $x, $y)
    # 用排版紧包围盒量取，再留 2px 余量，形式与 OCR 返回的文字框一致。
    $measured = $graphics.MeasureString($text, $font, [System.Drawing.PointF]::new(0, 0), $typographic)
    $pad = 2.0
    $x0 = [math]::Round($x + $measured.X - $pad, 1)
    $y0 = [math]::Round($y + $measured.Y - $pad, 1)
    $x1 = [math]::Round($x + $measured.Width + $pad, 1)
    $y1 = [math]::Round($y + $measured.Height + $pad, 1)
    $script:boxList.Add([pscustomobject]@{
        text    = $text
        polygon = @(
            [pscustomobject]@{ x = $x0; y = $y0 },
            [pscustomobject]@{ x = $x1; y = $y0 },
            [pscustomobject]@{ x = $x1; y = $y1 },
            [pscustomobject]@{ x = $x0; y = $y1 }
        )
        left = $x0; top = $y0; width = [math]::Round($x1 - $x0, 1); height = [math]::Round($y1 - $y0, 1)
    })
    $brush.Dispose()
    $font.Dispose()
}

function Draw-Dimension([single]$x1, [single]$y1, [single]$x2, [single]$y2, [string]$label, [single]$labelX, [single]$labelY) {
    $pen = New-Pen $red 1.8
    $graphics.DrawLine($pen, $x1, $y1, $x2, $y2)
    if ($y1 -eq $y2) {
        $graphics.DrawLine($pen, $x1, $y1 - 10, $x1, $y1 + 10)
        $graphics.DrawLine($pen, $x2, $y2 - 10, $x2, $y2 + 10)
    } else {
        $graphics.DrawLine($pen, $x1 - 10, $y1, $x1 + 10, $y1)
        $graphics.DrawLine($pen, $x2 - 10, $y2, $x2 + 10, $y2)
    }
    Draw-Text $label $labelX $labelY 20 ([System.Drawing.FontStyle]::Regular) $red
    $pen.Dispose()
}

$outerPen = New-Pen $black 3
$innerPen = New-Pen $gray 1
$graphics.DrawRectangle($outerPen, 34, 34, $width - 68, $height - 68)
$graphics.DrawRectangle($innerPen, 48, 48, $width - 96, $height - 96)

Draw-Text "机械零件工程图 / MECHANICAL DRAWING" 72 66 24 ([System.Drawing.FontStyle]::Bold) $blue
Draw-Text "传动轴组件" 72 112 38 ([System.Drawing.FontStyle]::Bold) $black
Draw-Text "零件号：JX-2024-001" 72 176 24
Draw-Text "材料：45钢" 72 214 24
Draw-Text "数量：2" 72 252 24
Draw-Text "表面处理：发黑" 72 290 24
Draw-Text "尺寸：Ø32×120，M8×1.25，R5，120±0.05 mm" 72 334 22

$centerPen = New-Pen $blue 1.8 ([System.Drawing.Drawing2D.DashStyle]::DashDot)
$graphics.DrawLine($centerPen, 160, 500, 1470, 500)

$shaftPen = New-Pen $black 3.2
$graphics.DrawLine($shaftPen, 250, 380, 430, 380)
$graphics.DrawLine($shaftPen, 430, 380, 430, 410)
$graphics.DrawLine($shaftPen, 430, 410, 720, 410)
$graphics.DrawLine($shaftPen, 720, 410, 720, 350)
$graphics.DrawLine($shaftPen, 720, 350, 1190, 350)
$graphics.DrawLine($shaftPen, 1190, 350, 1190, 420)
$graphics.DrawLine($shaftPen, 1190, 420, 1400, 420)
$graphics.DrawLine($shaftPen, 1400, 420, 1400, 580)
$graphics.DrawLine($shaftPen, 1400, 580, 1190, 580)
$graphics.DrawLine($shaftPen, 1190, 580, 1190, 650)
$graphics.DrawLine($shaftPen, 1190, 650, 720, 650)
$graphics.DrawLine($shaftPen, 720, 650, 720, 590)
$graphics.DrawLine($shaftPen, 720, 590, 430, 590)
$graphics.DrawLine($shaftPen, 430, 590, 430, 620)
$graphics.DrawLine($shaftPen, 430, 620, 250, 620)
$graphics.DrawLine($shaftPen, 250, 620, 250, 380)

$graphics.DrawRectangle($shaftPen, 430, 410, 290, 180)
$graphics.DrawRectangle($shaftPen, 720, 350, 470, 300)
$graphics.DrawRectangle($shaftPen, 1190, 420, 210, 160)

# Local center lines.
$graphics.DrawLine($centerPen, 270, 500, 1380, 500)
$graphics.DrawLine($centerPen, 500, 330, 500, 670)
$graphics.DrawLine($centerPen, 950, 330, 950, 670)

# Round corner indicator.
$roundPen = New-Pen $red 2
$graphics.DrawArc($roundPen, 700, 330, 42, 42, 180, 90)
Draw-Text "R5" 668 285 22 ([System.Drawing.FontStyle]::Regular) $red

# Diameter / thread dimension hints.
Draw-Dimension 250 700 430 700 "Ø32" 310 712
Draw-Dimension 1190 700 1400 700 "M8×1.25" 1195 712
Draw-Dimension 250 780 1400 780 "120±0.05" 760 792

# Section marker.
$sectionPen = New-Pen $red 2
$graphics.DrawLine($sectionPen, 950, 250, 950, 330)
$graphics.DrawLine($sectionPen, 920, 250, 980, 250)
Draw-Text "A" 892 220 24 ([System.Drawing.FontStyle]::Bold) $red
Draw-Text "A" 978 220 24 ([System.Drawing.FontStyle]::Bold) $red

# Cross-section view.
$graphics.DrawEllipse($shaftPen, 1450, 340, 165, 165)
$graphics.DrawLine($centerPen, 1435, 422, 1630, 422)
$graphics.DrawLine($centerPen, 1532, 325, 1532, 520)
Draw-Text "A-A" 1485 545 22 ([System.Drawing.FontStyle]::Bold) $blue

Draw-Text "技术要求" 72 840 26 ([System.Drawing.FontStyle]::Bold) $blue
Draw-Text "1. 未注圆角R2。" 92 882 22
Draw-Text "2. 未注公差按GB/T 1804-m执行。" 92 918 22
Draw-Text "3. 安装前去除毛刺。" 92 954 22
Draw-Text "备注：装配时注意方向标记。" 92 1000 22 ([System.Drawing.FontStyle]::Regular) $red

# Title block.
$titlePen = New-Pen $black 2
$graphics.DrawRectangle($titlePen, 980, 860, 650, 260)
$graphics.DrawLine($titlePen, 980, 930, 1630, 930)
$graphics.DrawLine($titlePen, 980, 1000, 1630, 1000)
$graphics.DrawLine($titlePen, 980, 1070, 1630, 1070)
$graphics.DrawLine($titlePen, 1280, 860, 1280, 1120)
$graphics.DrawLine($titlePen, 1450, 860, 1450, 1120)

Draw-Text "图纸名称" 1000 885 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "传动轴组件" 1320 883 24 ([System.Drawing.FontStyle]::Bold) $black
Draw-Text "零件号" 1000 960 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "JX-2024-001" 1300 958 22 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "材料" 1000 1030 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "45钢" 1300 1028 22 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "图号" 1000 1094 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "DWG-2024-001-A" 1300 1092 20 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "比例" 1470 960 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "1:1" 1540 958 22 ([System.Drawing.FontStyle]::Regular) $black
Draw-Text "设计" 1470 1030 20 ([System.Drawing.FontStyle]::Bold) $gray
Draw-Text "ICT TEAM" 1540 1028 18 ([System.Drawing.FontStyle]::Regular) $black

$graphics.Dispose()
$bitmap.Save($OutputPath, [System.Drawing.Imaging.ImageFormat]::Png)
$bitmap.Dispose()

$payload = [pscustomobject]@{
    schema       = "drawmind.demo-annotation/1"
    note         = "合成示例图纸的文字标注坐标，由 examples/generate_test_drawing.ps1 与图片同时生成；仅用于演示与联调，不是 OCR 输出"
    source_image = [System.IO.Path]::GetFileName($OutputPath)
    image_width  = $width
    image_height = $height
    confidence   = $null
    blocks       = $script:boxList
}
$json = $payload | ConvertTo-Json -Depth 8
[System.IO.File]::WriteAllText($BoxesPath, $json, [System.Text.UTF8Encoding]::new($false))
Write-Output $OutputPath
Write-Output $BoxesPath

