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
$o=$null
try {
    $inputRequest=[Console]::In.ReadToEnd() | ConvertFrom-Json
    $target=[IO.Path]::GetFullPath([string]$inputRequest.target)
    $root=[IO.Path]::GetDirectoryName($target)
    $preview=[IO.Path]::ChangeExtension($target,'.png')
    if ([IO.Path]::GetFileName($target) -ne 'Graph.opju' -or $root.Contains('"') -or (Test-Path -LiteralPath $target) -or (Test-Path -LiteralPath $preview)) {throw 'Invalid staging path'}
    $o=New-Object -ComObject Origin.Application
    if (-not $o.NewProject()) {throw 'Could not create project'}
    $allCounts=@();$graphIndex=0
    $nativeGeometry=$null
    foreach ($request in $inputRequest.plots) {
    $scene = $request.scene
    $dir=[string]$request.dir
    if ($inputRequest.quick) {$bookName='ESData';$graphName='EchemSpan'}
    else {$bookName="ESData$graphIndex"; $graphName="ESGraph$graphIndex"}
    $limit = @($scene.limits)
    $dual = $null -ne $scene.rightLimits
    if ($limit.Count -ne 4 -or $limit[0] -ge $limit[1] -or $limit[2] -ge $limit[3]) {throw 'Invalid bounds'}
    if (-not $scene.series -or $scene.series.Count -gt 8192) {throw 'Invalid series count'}
    if ($dual -and ($scene.rightLimits.Count -ne 2 -or $scene.rightLimits[0] -ge $scene.rightLimits[1] -or -not ($scene.series | Where-Object {$_.axis -eq 1}))) {throw 'Invalid right axis'}
    $size = if ($scene.textSize) {[math]::Truncate([double]$scene.textSize)} else {14}
    if ($size -lt 10 -or $size -gt 24) {throw 'Invalid font size'}
    $titleSize=if ($scene.publication) {[math]::Round(1.4*$size)} else {$size}
    $tpl=if ($request.template) {[IO.Path]::Combine($dir,'Graph.otpu')} else {'line'}
    if ($request.template -and -not $nativeGeometry) {$nativeGeometry=Get-ESNativeGeometry}
    $book = $o.CreatePage(2,$bookName,'origin',524290)
    $graph = $o.CreatePage(3,$graphName,$tpl,524290)
    if ($book -ne $bookName -or $graph -ne $graphName) {throw 'Origin page creation failed'}
    $w = $o.FindWorksheet("[$bookName]1")
    $first = $o.FindGraphLayer("[$graphName]1")
    if (-not $w -or -not $first -or $first.DataPlots.Count) {throw 'Invalid graph template'}
    $pageName=[string]$request.pageName
    if (-not $pageName) {$pageName="EchemSpan plot $($graphIndex+1)"}
    $w.Parent.LongName=$pageName+' - data'
    $first.Parent.LongName=$pageName
    $full=$request.fullCell
    $cycling=$full -and -not $full.rate -and -not $full.profile
    if ($request.template) {Set-ESTemplateGeometry $graphName $nativeGeometry}
    if (-not $dual) {Show-ESOppositeAxes $first}
    if ($request.template) {
        $shapes=Labels $first
        $notes=$request.aurbachAnnotations
        if ($null -ne $notes -and $notes.Count -ne 3) {throw 'Invalid Aurbach annotations'}
        foreach ($key in 'Text','Text1','AurbachCEValue','AurbachCurrent','AurbachReservoir','AurbachCycling') {
            if (-not $shapes[$key]) {continue}
            if ($esStyle.font) { [void]$first.Execute("$key.font=font(Times New Roman);") }
            if ($full -and $key -in @('Text','Text1')) {
                # Never render the sample text stored in a template.
                $shapes[$key].Text=''
            } elseif ($key -eq 'AurbachCEValue' -and $null -ne $scene.ce) {
                $shapes[$key].Text='CE\-(avg) = '+([double]$scene.ce).ToString('F2',$culture)+'%'
            } elseif ($null -ne $notes -and $key -in @('AurbachCurrent','AurbachReservoir','AurbachCycling')) {
                $current=([double]$notes[0]).ToString('G3',$culture)+' mA cm\+(-2)'
                $reservoir=([double]$notes[1]).ToString('G3',$culture)+' mAh cm\+(-2)'
                $cycling=([double]$notes[2]).ToString('G3',$culture)+' mAh cm\+(-2)'
                $shapes[$key].Text=switch ($key) {
                    'AurbachCurrent' { '\b('+$current+')' }
                    'AurbachReservoir' { '\b('+$reservoir+')' }
                    'AurbachCycling' { '\b('+$current+')'+"`r`n"+'\b('+$cycling+')' }
                }
            } else { [void]$first.Execute("label -r $key;") }
        }
    }
    $layers=@($first)
    if ($dual) {
        if ($first.Execute('layadd type:=2;') -ne 1) {throw 'Could not add right axis'}
        $layers+=$o.FindGraphLayer("[$graphName]2")
        if (-not $layers[1]) {throw 'Missing right layer'}
    }
    $w.Cols = 2 * $scene.series.Count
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
        if (-not $o.PutWorksheet("[$bookName]1",$data,0,2*$n)) {throw 'Data write failed'}
        $x=2*$n+1; $y=$x+1
        $xc=$w.Columns.Item($x-1);$yc=$w.Columns.Item($y-1)
        [void]$w.Execute("wks.col$x.type=4;wks.col$y.type=1;")
        # Titles and captions use COM properties, never executable LabTalk.
        $xc.LongName=[string]$scene.xlabel
        $yc.LongName=if ($s.label) {[string]$s.label} else {"Series $($n+1)"}
        $yc.Units=if ($side) {[string]$scene.rightLabel} else {[string]$scene.ylabel}
        $mode=if ($s.width -eq 0) {201} elseif ($s.marker -and $s.marker -ne 'none') {202} else {200}
        if ($l.Execute("plotxy iy:=[$bookName]1!($x,$y) plot:=$mode ogl:=[$graphName]$layerNo;") -ne 1) {throw 'Origin plot failed'}
        $counts[$side]++
        $idx=$counts[$side]
        $color=$s.color
        if ($color -notmatch '^#[\da-fA-F]{6}$') {throw 'Invalid color'}
        $red=[Convert]::ToInt32($color.Substring(1,2),16); $green=[Convert]::ToInt32($color.Substring(3,2),16); $blue=[Convert]::ToInt32($color.Substring(5,2),16)
        $orgb=$o.Evaluate("color($red,$green,$blue)")
        [void]$l.SetNumProp("plot$idx.color",$orgb)
        if ($l.GetNumProp("plot$idx.color") -ne $orgb) {throw 'Color setting failed'}
        if ($mode -ne 200) {
            # Origin's 3D sphere ignores hollow fills. Use a true open circle
            # for efficiency, and a cross for the Tafel intersection.
            $kind=if ($s.marker -eq 'hollow') {2} elseif ($s.marker -eq 'x') {7} else {$esStyle.marker.kind}
            $fill=if ($s.marker -eq 'hollow') {1} elseif ($s.marker -eq 'x') {0} else {$esStyle.marker.interior}
            $r=if ($null -eq $s.radius) {3} else {[double]$s.radius}
            [void]$l.SetNumProp("plot$idx.symbol.kind",$kind)
            [void]$l.SetNumProp("plot$idx.symbol.interior",$fill)
            [void]$l.SetNumProp("plot$idx.symbol.size",2*$r)
        }
        if ($mode -ne 201) {
            $width=if ($null -eq $s.width) {500} else {[int][math]::Round([double]$s.width*500)}
            $dash=if ($s.dash.Count -gt 0) {1} else {0}
            [void]$l.Execute("range esCurve = !$idx; set esCurve -w $width; set esCurve -d $dash;")
        }
        if ($s.label) {
            # Keep the full caption in the worksheet. Break long file names into
            # lines instead of letting a wide legend run beyond the graph page.
            $caption=[string]$s.label
            if ($caption.Length -gt 34) {
                $caption=($caption -split '(?s)(?<=\G.{32})(?!$)') -join "`r`n"
            }
            $legends[$side]+="\l($idx) \b($caption)"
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
        $grid=[int]($scene.grid -and -not $side -and -not $full.profile)
        $axes=if ($side) {'y2'} else {'x','y'}
        foreach ($k in $axes) {
            $cmd+="layer.$k.majorGrid.show=$grid;layer.$k.grid.show=$grid;layer.$k.label.fsize=$size;"
            if ($esStyle.font) {$cmd+="layer.$k.label.font=font(Times New Roman);"}
        }
        if ($l.Execute($cmd) -ne 1) {throw 'Axis setting failed'}
        $titles=if ($side) {@{YR=$scene.rightLabel}} else {@{XB=$scene.xlabel;YL=$scene.ylabel}}
        $shapes=Labels $l
        foreach ($k in $titles.Keys) {
            if (-not $shapes[$k]) {throw 'Missing axis title'}
            $shapes[$k].Text=[string]$titles[$k]
            [void]$shapes[$k].SetNumProp('fsize',$titleSize)
            if ($esStyle.font) {[void]$l.Execute("$k.font=font(Times New Roman);")}
        }
        Set-ESAxes $l $esStyle.layouts.standard $side $dual
        if ($cycling) {
            # The linked right layer has its own inward tick default. Set both
            # major and minor ticks outward on the three visible scales.
            $cmd=if ($side) {'layer.y2.ticks=10;'} else {'layer.x.ticks=10;layer.y.ticks=10;layer.x2.ticks=0;layer.y2.ticks=0;'}
            if (-not $scene.grid -or $side) {
                $cmd+='layer.x.grid.show=0;layer.y.grid.show=0;layer.x2.grid.show=0;layer.y2.grid.show=0;'
            }
            if ($l.Execute($cmd) -ne 1) {throw 'Origin cycling axis styling failed'}
        }
        if ($full.profile -and -not $dual) {
            # Keep the box and both primary scales. Zero disables major and minor ticks.
            if ($l.Execute('layer.x2.ticks=0;layer.y2.ticks=0;') -ne 1) {throw 'Origin profile axis styling failed'}
        }
        # The full-cell template labels efficiency on the right axis. A second
        # auto-generated key at the bottom would cover the loading conditions.
        if ($side -and $full -and $full.details -and -not $full.profile) {
            if ($shapes.Legend) { [void]$l.Execute('label -r Legend;') }
            continue
        }
        if (-not $shapes.Legend -and -not $scene.hideLegend -and $legends[$side].Count) {
            [void]$l.Execute('legend -r;')
            $shapes=Labels $l
        }
        if ($shapes.Legend) {
            $shapes.Legend.Text=if ($scene.hideLegend) {''} else {$legends[$side] -join "`r`n"}
            if (-not $scene.hideLegend -and $legends[$side].Count) {
                $legendSize=[math]::Min($esStyle.legend_pt,[math]::Max(12,[math]::Floor(110/$legends[$side].Count)))
                [void]$l.Execute("Legend.font=font(Times New Roman);Legend.fsize=$legendSize;Legend.background=0;")
                if ($dual) {
                    $margin=if ($side) {'0.035'} else {'0.12'}
                    [void]$l.Execute("Legend.x=layer.x.from+0.085*(layer.x.to-layer.x.from)+Legend.dx/2;Legend.y=layer.y.from+$margin*(layer.y.to-layer.y.from)+Legend.dy/2;")
                } elseif ($request.tafel) {
                    # The arms of the Tafel curve occupy both upper corners.
                    [void]$l.Execute('Legend.x=(layer.x.from+layer.x.to)/2;Legend.y=layer.y.to-0.025*(layer.y.to-layer.y.from)-Legend.dy/2;')
                } else {
                    [void]$l.Execute('Legend.x=layer.x.from+0.035*(layer.x.to-layer.x.from)+Legend.dx/2;Legend.y=layer.y.to-0.025*(layer.y.to-layer.y.from)-Legend.dy/2;')
                }
            }
        }
    }
        if ($null -ne $request.aurbachAnnotations -and $request.template) {
            [void]$first.Execute('AurbachCurrent.x=layer.x.from+0.285*(layer.x.to-layer.x.from);AurbachCurrent.y=layer.y.from+0.56*(layer.y.to-layer.y.from);AurbachCycling.x=layer.x.from+0.68*(layer.x.to-layer.x.from);AurbachCycling.y=layer.y.from+0.55*(layer.y.to-layer.y.from);')
        }
        if ($full) {
            $shapes=Labels $first
            $details=$full.details
            if ($shapes.Text -and $details.condition) {
                $shapes.Text.Text=([string]$details.condition).Replace("`n","`r`n")
                [void]$first.Execute('Text.fsize=16;Text.x=layer.x.from+0.04*(layer.x.to-layer.x.from)+Text.dx/2;Text.y=layer.y.from+0.07*(layer.y.to-layer.y.from)+Text.dy/2;')
            }
            if ($full.profile -and $shapes.Text1 -and $details.name) {
                $caption=[string]$details.name
                $shapes.Text1.Text=($caption -split '(?s)(?<=\G.{32})(?!$)') -join "`r`n"
                [void]$first.Execute('Text1.fsize=14;Text1.x=layer.x.from+0.04*(layer.x.to-layer.x.from)+Text1.dx/2;Text1.y=layer.y.from+0.18*(layer.y.to-layer.y.from)+Text1.dy/2;')
            }
            if ($shapes.Legend -and -not $scene.hideLegend) {
                if ($full.profile) {
                    [void]$first.Execute('Legend.x=layer.x.from+0.04*(layer.x.to-layer.x.from)+Legend.dx/2;Legend.y=layer.y.to-0.045*(layer.y.to-layer.y.from)-Legend.dy/2;')
                } else {
                    [void]$first.Execute('Legend.x=layer.x.from+0.04*(layer.x.to-layer.x.from)+Legend.dx/2;Legend.y=layer.y.from+0.23*(layer.y.to-layer.y.from)+Legend.dy/2;')
                }
            }
            if ($full.rate -and -not $full.profile -and $details) {
                $markerIndex=0
                foreach ($m in $details.markers) {
                    if ($m.x -lt $limit[0] -or $m.x -gt $limit[1] -or $m.y -lt $limit[2] -or $m.y -gt $limit[3]) {continue}
                    $markerIndex++
                    $key="ESRate$markerIndex"
                    if ($first.Execute("label -n $key Current;") -ne 1) {throw 'Cannot create rate marker'}
                    $marker=(Labels $first)[$key]
                    if ($esStyle.font) { [void]$first.Execute("$key.font=font(Times New Roman);") }
                    if (-not $marker) {throw 'Rate marker missing'}
                    $marker.Text=([double]$m.current).ToString('G3',$culture)
                    $mx=Numeric $m.x
                    $my=Numeric ([Math]::Min([double]$m.y+0.06*($limit[3]-$limit[2]),$limit[3]-0.035*($limit[3]-$limit[2])))
                    [void]$first.Execute("$key.fsize=14;$key.x=$mx;$key.y=$my;")
                }
            }
        }
        $allCounts+=,@($counts)
        $graphIndex++
    }
    $tableIndex=0; $auditNames=@(); $auditBooks=@(); $sampleBooks=@(); $samplePages=@(); $sampleSheets=@()
    foreach ($entry in $inputRequest.audit) {
        $table=$entry.table
        $sampleIndex=[int]$entry.sample
        if ($sampleIndex -lt 0 -or $sampleIndex -gt 4095) {throw 'Invalid audit sample'}
        $sheetName=([string]$table.title -replace '[^A-Za-z0-9_]','')
        if (-not $sheetName -or $sheetName[0] -match '[0-9]') {$sheetName="Table$tableIndex"}
        if ($sheetName.Length -gt 20) {$sheetName=$sheetName.Substring(0,20)}
        $existing=$inputRequest.classicLayout -and $sampleBooks.Count -gt $sampleIndex -and $sampleBooks[$sampleIndex]
        if ($existing) {
            $bookName=$sampleBooks[$sampleIndex]
            $used=$sampleSheets[$sampleIndex]
            $base=$sheetName; $suffix=1
            while ($used.ContainsKey($sheetName)) {
                $tail="_$suffix"; $sheetName=$base.Substring(0,[Math]::Min($base.Length,20-$tail.Length))+$tail
                $suffix++
            }
            $w=$samplePages[$sampleIndex].Layers.Add()
            if ($w) {$w.Name=$sheetName}
        } else {
            $bookName="ESAudit$tableIndex"
            if ($o.CreatePage(2,$bookName,'origin',524290) -ne $bookName) {throw 'Could not create audit book'}
            $w=$o.FindWorksheet("[$bookName]1")
            if (-not $w) {throw 'Missing audit sheet'}
            $w.Name=$sheetName
            if ($inputRequest.classicLayout) {
                while ($sampleBooks.Count -le $sampleIndex) {$sampleBooks+=,$null; $samplePages+=,$null; $sampleSheets+=,$null}
                $sampleBooks[$sampleIndex]=$bookName; $samplePages[$sampleIndex]=$w.Parent; $sampleSheets[$sampleIndex]=@{}
            }
        }
        if (-not $w -or $w.Name -ne $sheetName) {throw 'Could not create named audit sheet'}
        if ($inputRequest.classicLayout) {$sampleSheets[$sampleIndex][$sheetName]=$true}
        $auditLabel=if ($inputRequest.classicLayout) {[string]$entry.name+' / Audit'} else {[string]$entry.name+' / '+[string]$table.title}
        if ($auditLabel.Length -gt 80) {$auditLabel=$auditLabel.Substring(0,80)}
        $w.Parent.LongName=$auditLabel
        $auditNames+=,$sheetName; $auditBooks+=,$bookName
        $w.Cols=$table.headers.Count
        for ($c=0; $c -lt $table.headers.Count; $c++) {
            $col=$w.Columns.Item($c);$col.LongName=[string]$table.headers[$c]
            if ($table.units) {$col.Units=[string]$table.units[$c]}
            $rows=@($table.rows)
            if ($rows.Count) {
                $kind=[string]$entry.kinds[$c]
                if ($kind -notin @('numeric','mixed','text')) {throw 'Invalid audit column kind'}
                if ($kind -ne 'text') {
                    $bytes=[IO.File]::ReadAllBytes([IO.Path]::Combine($root,"audit${tableIndex}_${c}.bin"))
                    if ($bytes.Length -ne 8*$rows.Count) {throw 'Invalid audit binary length'}
                    $numbers=[double[]]::new($rows.Count)
                    [Buffer]::BlockCopy($bytes,0,$numbers,0,$bytes.Length)
                }
                if ($kind -eq 'numeric') {
                    [void]$col.SetData($numbers,0)
                } elseif ($kind -eq 'text') {
                    $values=[string[]]::new($rows.Count)
                    for ($j=0;$j -lt $rows.Count;$j++) {$values[$j]=if ($null -eq $rows[$j][$c]) {''} else {[string]$rows[$j][$c]}}
                    [void]$col.SetData($values,0)
                } else {
                    # Seed all rows, including trailing missing values, in one
                    # binary write; overlay only text cells in mixed columns.
                    [void]$col.SetData($numbers,0)
                    for ($j=0;$j -lt $rows.Count;$j++) {
                        if ([double]::IsNaN($numbers[$j]) -and $null -ne $rows[$j][$c]) {
                            [void]$col.SetData([string[]]@([string]$rows[$j][$c]),$j)
                        }
                    }
                }
            }
        }
        $w.Columns.Item(0).Comments=([string]$entry.name+' / '+[string]$table.title)
        $tableIndex++
    }
    if (-not $o.Save($target)) {throw 'Origin save failed'}
    if (-not $o.Load($target,$true)) {throw 'Origin reopen failed'}
    for ($i=0;$i -lt $inputRequest.plots.Count;$i++) {
        $scene=$inputRequest.plots[$i].scene; $counts=$allCounts[$i]
        if (-not $inputRequest.quick) {$bookName="ESData$i";$graphName="ESGraph$i"}
        $w=$o.FindWorksheet("[$bookName]1")
        if (-not $w -or $w.Cols -lt 2*$scene.series.Count) {throw 'Incomplete worksheet'}
        for ($side=0;$side -lt $(if ($null -ne $scene.rightLimits) {2} else {1});$side++) {
            $l=$o.FindGraphLayer("[$graphName]$($side+1)")
            if (-not $l -or $l.DataPlots.Count -ne $counts[$side]) {throw 'Saved graph verification failed'}
        }
    }
    for ($i=0;$i -lt $tableIndex;$i++) {if (-not $o.FindWorksheet("[$($auditBooks[$i])]$($auditNames[$i])")) {throw 'Missing saved audit'}}
    if (-not $inputRequest.quick) {$graphName='ESGraph0'}
    if (-not $o.Execute("win -a $graphName; expgraph -sw type:=png filename:=`"Graph.png`" path:=`"$root`" overwrite:=skip tr1.Unit:=2 tr1.Width:=2400;")) {throw 'Origin preview failed'}
    try { [void]$o.Execute("expgraph -sw type:=svg filename:=`"Graph.svg`" path:=`"$root`" overwrite:=skip tr1.Unit:=2 tr1.Width:=2400;") } catch { }
    if (-not [IO.File]::Exists($target) -or -not [IO.File]::Exists($preview)) {throw 'Output pair incomplete'}
} catch {
    [Console]::Error.WriteLine("$($_.InvocationInfo.ScriptLineNumber) $($_.Exception.Message)")
    exit 1
} finally {if ($o) {[void]$o.Exit()}}
