$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false, $true)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$culture=[Globalization.CultureInfo]::InvariantCulture
function Numeric($v) {
    if ($null -eq $v -or [double]::IsNaN([double]$v) -or [double]::IsInfinity([double]$v)) {throw 'Invalid number'}
    ([double]$v).ToString('R',$culture)
}
function Labels($layer) {
    $map=@{}
    foreach ($g in $layer.GraphObjects) { $map[$g.Name]=$g }
    $map
}
$o = $null
try {
    $request = [Console]::In.ReadToEnd() | ConvertFrom-Json
    $scene = $request.scene
    $target = [IO.Path]::GetFullPath([string]$request.target)
    $dir = [IO.Path]::GetDirectoryName($target)
    $preview = [IO.Path]::ChangeExtension($target,'.png')
    if ([IO.Path]::GetFileName($target) -ne 'Graph.opju' -or (Test-Path -LiteralPath $target) -or (Test-Path -LiteralPath $preview)) {throw 'Invalid or occupied staging path'}
    $limit = @($scene.limits)
    $dual = $null -ne $scene.rightLimits
    if ($limit.Count -ne 4 -or $limit[0] -ge $limit[1] -or $limit[2] -ge $limit[3]) {throw 'Invalid bounds'}
    if (-not $scene.series -or $scene.series.Count -gt 8192) {throw 'Invalid series count'}
    if ($dual -and ($scene.rightLimits.Count -ne 2 -or $scene.rightLimits[0] -ge $scene.rightLimits[1] -or -not ($scene.series | Where-Object {$_.axis -eq 1}))) {throw 'Invalid right axis'}
    $size = if ($scene.textSize) {[math]::Truncate([double]$scene.textSize)} else {14}
    if ($size -lt 10 -or $size -gt 24) {throw 'Invalid font size'}
    $titleSize=if ($scene.publication) {[math]::Round(1.4*$size)} else {$size}
    $tpl=if ($request.template) {[IO.Path]::Combine($dir,'Graph.otpu')} else {'line'}
    $o = New-Object -ComObject Origin.Application
    if (-not $o.NewProject()) {throw 'Could not create project'}
    $book = $o.CreatePage(2,'ESData','origin',524290)
    $graph = $o.CreatePage(3,'EchemSpan',$tpl,524290)
    if ($book -ne 'ESData' -or $graph -ne 'EchemSpan') {throw 'Origin page creation failed'}
    $w = $o.FindWorksheet('[ESData]1')
    $first = $o.FindGraphLayer('[EchemSpan]1')
    if (-not $w -or -not $first -or $first.DataPlots.Count) {throw 'Invalid graph template'}
    if ($request.template) {
        $shapes=Labels $first
        foreach ($key in 'Text','Text1','AurbachCEValue','AurbachCurrent','AurbachReservoir','AurbachCycling') {
            if (-not $shapes[$key]) {continue}
            if ($scene.serif) { [void]$first.Execute("$key.font=font(Times New Roman);") }
            if ($key -eq 'AurbachCEValue' -and $null -ne $scene.ce) {
                $shapes[$key].Text='CE\-(avg) = '+([double]$scene.ce).ToString('F2',$culture)+'%'
            } else { [void]$first.Execute("label -r $key;") }
        }
    }
    $layers=@($first)
    if ($dual) {
        if ($first.Execute('layadd type:=2;') -ne 1) {throw 'Could not add right axis'}
        $layers+=$o.FindGraphLayer('[EchemSpan]2')
        if (-not $layers[1]) {throw 'Missing right layer'}
    }
    $w.Cols = 2 * $scene.series.Count
    [void]$w.Execute('page.longname$="EchemSpan Data";')
    $counts=@(0,0)
    $legends=@(@(),@())
    for ($n=0; $n -lt $scene.series.Count; $n++) {
        $s=$scene.series[$n]
        $side=[int]$s.axis
        if ($side -lt 0 -or $side -ge $layers.Count) {throw 'Invalid layer'}
        $l=$layers[$side]
        $layerNo=$side+1
        if ($request.binary) {
            $len=[int]$s.count
            if (-not $len) {continue}
            $data=[double[,]]::new($len,2)
            $raw=[IO.File]::ReadAllBytes([IO.Path]::Combine($dir,"xy$n.bin"))
            if ($raw.Length -ne 16*$len) {throw 'Invalid binary length'}
            [Buffer]::BlockCopy($raw,0,$data,0,$raw.Length)
        } else {
            if ($s.x.Count -ne $s.y.Count) {throw 'Invalid coordinates'}
            $data=[double[,]]::new($s.x.Count,2)
            for ($i=0; $i -lt $s.x.Count; $i++) {
                $data[$i,0]=if ($null -eq $s.x[$i]) {[double]::NaN} else {[double]$s.x[$i]}
                $data[$i,1]=if ($null -eq $s.y[$i]) {[double]::NaN} else {[double]$s.y[$i]}
            }
        }
        if (-not $o.PutWorksheet('[ESData]1',$data,0,2*$n)) {throw 'Data write failed'}
        $x=2*$n+1; $y=$x+1
        $xc=$w.Columns.Item($x-1);$yc=$w.Columns.Item($y-1)
        [void]$w.Execute("wks.col$x.type=4;wks.col$y.type=1;")
        # Titles and captions use COM properties, never executable LabTalk.
        $xc.LongName=[string]$scene.xlabel
        $yc.LongName=if ($s.label) {[string]$s.label} else {"Series $($n+1)"}
        $yc.Units=if ($side) {[string]$scene.rightLabel} else {[string]$scene.ylabel}
        $mode=if ($s.width -eq 0) {201} elseif ($s.marker -and $s.marker -ne 'none') {202} else {200}
        if ($l.Execute("plotxy iy:=[ESData]1!($x,$y) plot:=$mode ogl:=[EchemSpan]$layerNo;") -ne 1) {throw 'Origin plot failed'}
        $counts[$side]++
        $idx=$counts[$side]
        $color=$s.color
        if ($color -notmatch '^#[\da-fA-F]{6}$') {throw 'Invalid color'}
        $red=[Convert]::ToInt32($color.Substring(1,2),16); $green=[Convert]::ToInt32($color.Substring(3,2),16); $blue=[Convert]::ToInt32($color.Substring(5,2),16)
        $orgb=$o.Evaluate("color($red,$green,$blue)")
        [void]$l.SetNumProp("plot$idx.color",$orgb)
        if ($l.GetNumProp("plot$idx.color") -ne $orgb) {throw 'Color setting failed'}
        if ($mode -ne 200) {
            $fill=if ($s.marker -eq 'hollow') {0} else {8}
            $r=if ($null -eq $s.radius) {3} else {[double]$s.radius}
            [void]$l.SetNumProp("plot$idx.symbol.kind",20)
            [void]$l.SetNumProp("plot$idx.symbol.interior",$fill)
            [void]$l.SetNumProp("plot$idx.symbol.size",2*$r)
        }
        if ($mode -ne 201) {
            $width=if ($null -eq $s.width) {500} else {[int][math]::Round([double]$s.width*500)}
            [void]$l.Execute("range esCurve = !$idx; set esCurve -w $width;")
        }
        if ($s.label) {
            # Keep the full caption in the worksheet. Break long file names into
            # lines instead of letting a wide legend run beyond the graph page.
            $caption=[string]$s.label
            if ($caption.Length -gt 34) {
                $caption=($caption -split '(?s)(?<=\G.{32})(?!$)') -join "`r`n"
            }
            $legends[$side]+="\l($idx) $caption"
        }
    }
    $a=@($limit | ForEach-Object {Numeric $_})
    for ($side=0; $side -lt $layers.Count; $side++) {
        $l=$layers[$side]
        if (-not $counts[$side] -or $l.DataPlots.Count -ne $counts[$side]) {throw 'Plot count mismatch'}
        $lo=if ($side) {Numeric $scene.rightLimits[0]} else {$a[2]}
        $hi=if ($side) {Numeric $scene.rightLimits[1]} else {$a[3]}
        $cmd="layer.x.from=$($a[0]);layer.x.to=$($a[1]);layer.y.from=$lo;layer.y.to=$hi;"
        if ($request.binary) {
            $dy=if ($side) {Numeric $request.dr} else {Numeric $request.dy}
            $cmd+="layer.x.inc=$(Numeric $request.dx);layer.y.inc=$dy;"
        }
        if ($scene.publication) {
            foreach ($k in 'x','y','x2','y2') {$cmd+="layer.$k.thickness=3;"}
            $cmd+='layer.x2.showopposite=1;layer.y2.showopposite=1;'
        }
        $grid=[int]($scene.grid -and -not $side)
        $axes=if ($side) {'y2'} else {'x','y'}
        foreach ($k in $axes) {
            $cmd+="layer.$k.majorGrid.show=$grid;layer.$k.grid.show=$grid;layer.$k.label.fsize=$size;"
            if ($scene.serif) {$cmd+="layer.$k.label.font=font(Times New Roman);"}
        }
        if ($l.Execute($cmd) -ne 1) {throw 'Axis setting failed'}
        $titles=if ($side) {@{YR=$scene.rightLabel}} else {@{XB=$scene.xlabel;YL=$scene.ylabel}}
        $shapes=Labels $l
        foreach ($k in $titles.Keys) {
            if (-not $shapes[$k]) {throw 'Missing axis title'}
            $shapes[$k].Text=[string]$titles[$k]
            [void]$shapes[$k].SetNumProp('fsize',$titleSize)
            if ($scene.serif) {[void]$l.Execute("$k.font=font(Times New Roman);")}
        }
        if (-not $shapes.Legend -and -not $scene.hideLegend -and $legends[$side].Count) {
            [void]$l.Execute('legend -r;')
            $shapes=Labels $l
        }
        if ($shapes.Legend) {
            $shapes.Legend.Text=if ($scene.hideLegend) {''} else {$legends[$side] -join "`r`n"}
            if (-not $scene.hideLegend -and $legends[$side].Count) {
                if ($scene.serif) {[void]$l.Execute('Legend.font=font(Times New Roman);')}
                if ($dual) {
                    $margin=if ($side) {'0.035'} else {'0.12'}
                    [void]$l.Execute("Legend.fsize=12;Legend.x=layer.x.from+0.085*(layer.x.to-layer.x.from)+Legend.dx/2;Legend.y=layer.y.from+$margin*(layer.y.to-layer.y.from)+Legend.dy/2;")
                } else {
                    [void]$l.Execute('Legend.x=min(Legend.x,layer.x.to-0.025*(layer.x.to-layer.x.from)-Legend.dx/2);')
                }
            }
        }
    }
    if (-not $o.Save($target)) {throw 'Origin save failed'}
    if (-not $o.Load($target,$true)) {throw 'Origin reopen failed'}
    $w=$o.FindWorksheet('[ESData]1')
    if (-not $w -or $w.Cols -lt 2*$scene.series.Count) {throw 'Incomplete worksheet'}
    for ($i=0; $i -lt $layers.Count; $i++) {
        $l=$o.FindGraphLayer("[EchemSpan]$($i+1)")
        if (-not $l -or $l.DataPlots.Count -ne $counts[$i]) {throw 'Saved project verification failed'}
    }
    if ($dir.Contains('"')) {throw 'Invalid staging path'}
    if (-not $o.Execute("win -a EchemSpan; expgraph -sw type:=png filename:=`"Graph.png`" path:=`"$dir`" overwrite:=skip tr1.Unit:=2 tr1.Width:=2400;")) {throw 'Origin preview failed'}
    try { [void]$o.Execute("expgraph -sw type:=svg filename:=`"Graph.svg`" path:=`"$dir`" overwrite:=skip tr1.Unit:=2 tr1.Width:=2400;") } catch { }
    if (-not [IO.File]::Exists($target) -or -not [IO.File]::Exists($preview)) {throw 'Output pair incomplete'}
} catch {
    [Console]::Error.WriteLine("$($_.InvocationInfo.ScriptLineNumber) $($_.Exception.Message)")
    exit 1
} finally {
    if ($o) { [void]$o.Exit() }
}
