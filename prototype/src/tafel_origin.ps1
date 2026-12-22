$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::InputEncoding=[Text.UTF8Encoding]::new($false,$true)
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$culture=[Globalization.CultureInfo]::InvariantCulture
function N($v) {
    $x=[double]$v
    if ([double]::IsNaN($x) -or [double]::IsInfinity($x)) {throw 'Invalid numeric value'}
    $x.ToString('R',$culture)
}
function ReadDoubles($path,$count) {
    if ($count -lt 1 -or $count -gt 16000000) {throw 'Invalid column length'}
    $bytes=[IO.File]::ReadAllBytes($path)
    if ($bytes.Length -ne 8*$count) {throw 'Invalid binary length'}
    $v=[double[]]::new($count)
    [Buffer]::BlockCopy($bytes,0,$v,0,$bytes.Length)
    return ,$v
}
function Obj($layer,$name) {
    foreach ($x in $layer.GraphObjects) {if ($x.Name -eq $name) {return $x}}
    throw "Missing graph object: $name"
}
function Exec($object,$command) {if ($object.Execute($command) -ne 1) {throw "Origin command failed: $command"}}
function PutColumn($sheet,$index,$values,$name,$unit,$designation) {
    $col=$sheet.Columns.Item($index)
    [void]$col.SetData($values,0)
    $col.LongName=$name
    $col.Units=$unit
    [void]$sheet.SetColDesignations($designation,0,$index,$index)
}
function SetAxes($layer,$values) {
    if ($values.Count -ne 6) {throw 'Invalid axis limits'}
    $a=@($values | ForEach-Object {N $_})
    if ([double]$a[0] -ge [double]$a[1] -or [double]$a[2] -le 0 -or [double]$a[3] -ge [double]$a[4] -or [double]$a[5] -le 0) {throw 'Invalid axis limits'}
    Exec $layer "layer.x.from=$($a[0]);layer.x.to=$($a[1]);layer.x.inc=$($a[2]);layer.y.from=$($a[3]);layer.y.to=$($a[4]);layer.y.inc=$($a[5]);"
}
function Style($layer,$s,$isMeasured) {
    $layout=$s.layout; $frame=$layout.plot_frame_percent_of_page
    $g=if ($isMeasured) {0} else {[double]$layout.fit_tick_gutter_percent_of_page}
    $left=N ([double]$frame.left+$g);$width=N ([double]$frame.width-$g)
    $top=N $frame.top;$height=N $frame.height
    $thick=N $s.axis.frame_width_pt;$minor=N $s.axis.minor_ticks_per_major_interval
    $ticklen=N $s.axis.tick_length_pt;$size=N $s.text.tick_label.size_pt
    $bold=[int][bool]$s.text.tick_label.bold
    $cmd="layer.unit=1;layer.left=$left;layer.top=$top;layer.width=$width;layer.height=$height;"
    foreach ($axis in 'x','y','x2','y2') {$cmd+="layer.$axis.thickness=$thick;layer.$axis.minorTicks=$minor;layer.$axis.label.font=font(Times New Roman);"}
    foreach ($axis in 'x','y') {$cmd+="layer.$axis.ticklength=$ticklen;layer.$axis.tickthickness=$thick;layer.$axis.mtickthickness=$thick;layer.$axis.label.pt=$size;layer.$axis.label.bold=$bold;"}
    $cmd+='layer.x2.showopposite=1;layer.y2.showopposite=1;XB.font=font(Times New Roman);YL.font=font(Times New Roman);'
    Exec $layer $cmd
    foreach ($name in 'XB','YL') {
        $label=Obj $layer $name
        [void]$label.SetNumProp('fsize',[double]$s.text.axis_title.size_pt)
        $t=[string]$label.Text
        if ($t.StartsWith('\b(') -and $t.EndsWith(')')) {$t=$t.Substring(3,$t.Length-4)}
        if ($s.text.axis_title.bold) {$t='\b('+$t+')'}
        $label.Text=$t
    }
    $w=if ($isMeasured) {$s.line_width_pt.measured_curve} else {$s.line_width_pt.fit_and_extrapolation}
    $n=if ($isMeasured) {1} else {4}
    for ($i=1;$i -le $n;$i++) {Exec $layer "range styledPlot = !$i; set styledPlot -w $([int][math]::Round([double]$w*500));"}
    $offset=if ($isMeasured) {[double]$layout.origin_y_title_offset_percent_of_reference_plot_width} else {([double]$frame.width*[double]$layout.origin_y_title_offset_percent_of_reference_plot_width+100*$g)/([double]$frame.width-$g)}
    Exec $layer "page.ytitle=$(N $offset);"
}
$o=$null
try {
    $r=[Console]::In.ReadToEnd() | ConvertFrom-Json
    $target=[IO.Path]::GetFullPath([string]$r.target);$dir=[IO.Path]::GetDirectoryName($target)
    $png=[IO.Path]::Combine($dir,'Graph.png')
    if ([IO.Path]::GetFileName($target) -ne 'Graph.opju' -or $dir.Contains('"') -or (Test-Path -LiteralPath $target) -or (Test-Path -LiteralPath $png)) {throw 'Invalid or occupied staging path'}
    if ($r.counts.Count -ne 13 -or $r.observations.Count -ne 4 -or $r.results.Count -ne 18 -or $r.branches.Count -ne 2 -or $r.cross.Count -ne 3 -or $r.annotation.Count -ne 2) {throw 'Invalid request shape'}
    if ([string]$r.style.font_family -ne 'Times New Roman') {throw 'Invalid font'}
    $curve=@();for ($i=0;$i -lt 13;$i++) {$curve+=,(ReadDoubles ([IO.Path]::Combine($dir,"c$i.bin")) ([int]$r.counts[$i]))}
    $obs=@();for ($i=0;$i -lt 4;$i++) {$obs+=,(ReadDoubles ([IO.Path]::Combine($dir,"o$i.bin")) ([int]$r.observations[$i]))}
    if ($r.counts[0] -ne $r.counts[1] -or $r.counts[0] -ne $r.counts[6] -or $r.observations[0] -ne $r.observations[1] -or $r.observations[2] -ne $r.observations[3]) {throw 'Mismatched column lengths'}
    $results=ReadDoubles ([IO.Path]::Combine($dir,'results.bin')) 17
    foreach ($v in $results) {[void](N $v)}
    $o=New-Object -ComObject Origin.Application
    if (-not $o.Load([IO.Path]::Combine($dir,'Template.opju'),$true)) {throw 'Could not open template'}
    $w=$o.FindWorksheet('[Data]Curve');$m=$o.FindGraphLayer('[TafelMeasured]1');$f=$o.FindGraphLayer('[TafelFit]1')
    if (-not $w -or -not $m -or -not $f -or $w.Cols -ne 13 -or $m.DataPlots.Count -ne 1 -or $f.DataPlots.Count -ne 5) {throw 'Invalid template'}
    $names=@('Potential','log10(|j| / (mA cm^-2))','Cathodic line potential','Cathodic fit','Anodic line potential','Anodic fit','Measured current','Intersection potential','Intersection log current density','Cathodic extrapolation potential','Cathodic extrapolation','Anodic extrapolation potential','Anodic extrapolation')
    $units=@('V','','V','','V','','A','V','','V','','V','')
    $axes=@('X','Y','X','Y','X','Y','N','X','Y','X','Y','X','Y')
    for ($i=0;$i -lt 13;$i++) {PutColumn $w $i ([double[]]$curve[$i]) $names[$i] $units[$i] $axes[$i]}
    $w.Columns.Item(1).Comments=[IO.Path]::GetFileNameWithoutExtension([string]$r.source)
    Exec $w 'newsheet book:=Data name:=Results cols:=3;'
    Exec $w 'newsheet book:=Data name:=FitObservations cols:=4;'
    $res=$o.FindWorksheet('[Data]Results');$ow=$o.FindWorksheet('[Data]FitObservations')
    if (-not $res -or -not $ow) {throw 'Missing output sheets'}
    $fields=[string[]]@($r.results | ForEach-Object {[string]$_[0]});$un=[string[]]@($r.results | ForEach-Object {[string]$_[2]})
    PutColumn $res 0 $fields 'Parameter' '' 'N';PutColumn $res 2 $un 'Unit' '' 'N'
    $col=$res.Columns.Item(1);$col.LongName='Value';[void]$col.SetData([string[]]@([string]$r.results[0][1]),0);[void]$col.SetData([double[]]$results,1)
    $onames=@('Cathodic selected potential','Cathodic measured log current density','Anodic selected potential','Anodic measured log current density')
    for ($i=0;$i -lt 4;$i++) {PutColumn $ow $i ([double[]]$obs[$i]) $onames[$i] $(if ($i%2 -eq 0) {'V'} else {''}) $(if ($i%2 -eq 0) {'X'} else {'Y'})}
    Exec $o 'win -a TafelMeasured;';for ($i=1;$i -le 1;$i++) {Exec $m "range tafelPlot = !$i; set tafelPlot -e;"}
    Style $m $r.style $true;SetAxes $m $r.measured
    Exec $o 'win -a TafelFit;';for ($i=1;$i -le 5;$i++) {Exec $f "range tafelPlot = !$i; set tafelPlot -e;"}
    Style $f $r.style $false;SetAxes $f $r.fit
    $note=$r.style.text.legend_and_annotation;$bold=[bool]$note.bold
    $legend=Obj $m 'Legend';$t=' '+[string]$r.sample;if ($bold) {$t='\b('+$t+')'};$legend.Text='\l(1)'+$t
    Exec $o 'win -a TafelMeasured;';Exec $m "Legend.font=font(Times New Roman);Legend.fsize=$(N $note.size_pt);"
    [void]$legend.SetNumProp('attach',2);[void]$legend.SetNumProp('x',([double]$r.measured[0]+[double]$r.measured[1])/2);[void]$legend.SetNumProp('y',[double]$r.measured[4]+0.06*([double]$r.measured[4]-[double]$r.measured[3]))
    Exec $o 'win -a TafelFit;'
    $xl=[double]$r.fit[0];$xh=[double]$r.fit[1];$yl=[double]$r.fit[3];$yh=[double]$r.fit[4];$width=$xh-$xl;$height=$yh-$yl
    for ($i=0;$i -lt 2;$i++) {
        $name=@('Cathodic','Anodic')[$i];$b=$r.branches[$i];$label=Obj $f $name
        Exec $f "$name.font=font(Times New Roman);$name.fsize=$(N $note.size_pt);"
        $t=[string]$label.Text;if ($t.StartsWith('\b(') -and $t.EndsWith(')')) {$t=$t.Substring(3,$t.Length-4)};if ($bold) {$t='\b('+$t+')'};$label.Text=$t
        $half=$label.GetNumProp('dx')/2+0.025*$width
        [void]$label.SetNumProp('attach',2);[void]$label.SetNumProp('x',[math]::Min([math]::Max(([double]$b.lo+[double]$b.hi)/2,$xl+$half),$xh-$half));[void]$label.SetNumProp('y',[math]::Min([double]$b.upper+0.065*$height,$yh-0.035*$height))
    }
    $annotation=Obj $f 'Text';Exec $f "Text.font=font(Times New Roman);Text.fsize=$(N $note.size_pt);"
    $t1='\i(i)\-(corr) = '+[string]$r.annotation[0]+' mA cm\+(-2)';$t2='\i(E)\-(corr) = '+[string]$r.annotation[1]+' V';if ($bold) {$t1='\b('+$t1+')';$t2='\b('+$t2+')'};$annotation.Text=$t1+"`r`n"+$t2
    $right=[double]$r.cross[0] -lt $xl+0.6*$width;$nx=$xl+$(if ($right) {0.61} else {0.06})*$width;$ny=$yl+0.22*$height
    $nx=[math]::Min($nx,$xh-$annotation.GetNumProp('dx')-0.03*$width)
    [void]$annotation.SetNumProp('x1',$nx);[void]$annotation.SetNumProp('y1',$ny)
    $end=if ($right) {$nx-0.018*$width} else {$nx+$annotation.GetNumProp('dx')+0.018*$width};$direction=if ($right) {1} else {-1}
    $line=$f.GraphObjects.Add(4);if (-not $line) {throw 'Could not create leader'}
    foreach ($kv in @(@('attach',2),@('x1',([double]$r.cross[0]+$direction*0.009*$width)),@('y1',([double]$r.cross[1]-0.012*$height)),@('x2',$end),@('y2',($ny-0.034*$height)),@('linewidth',[double]$r.style.line_width_pt.intersection_leader))) {[void]$line.SetNumProp($kv[0],$kv[1])}
    [void]$line.SetNumProp('color',$o.Evaluate('color(125,131,135)'))
    $color=[string]$r.style.fit_observations.color;if ($color -notmatch '^#[\da-fA-F]{6}$') {throw 'Invalid observation color'}
    $rgb=@(1,3,5 | ForEach-Object {[Convert]::ToInt32($color.Substring($_,2),16)});$orgb=$o.Evaluate("color($($rgb[0]),$($rgb[1]),$($rgb[2]))")
    for ($i=0;$i -lt 2;$i++) {
        $x=2*$i+1;$y=$x+1;$p=6+$i
        Exec $f "plotxy iy:=[Data]FitObservations!($x,$y) plot:=202 ogl:=[TafelFit]1;"
        foreach ($kv in @(@('color',$orgb),@('symbol.kind',2),@('symbol.interior',2),@('symbol.size',[double]$r.style.fit_observations.marker_size_pt))) {[void]$f.SetNumProp("plot$p.$($kv[0])",$kv[1])}
        $w0=[int][math]::Round([double]$r.style.line_width_pt.measured_curve*500);$skip=[int]$r.style.fit_observations.symbol_every
        Exec $f "range observedFit = !$p; set observedFit -l 1; set observedFit -d 0; set observedFit -w $w0; set observedFit -skip $skip;"
    }
    [void]$f.Execute('label -r Legend;');Exec $f 'label -n MeasuredKey Measured;'
    $key=Obj $f 'MeasuredKey';$t=' Measured';if ($bold) {$t='\b('+$t+')'};$key.Text='\l(6)'+$t
    Exec $f "MeasuredKey.font=font(Times New Roman);MeasuredKey.fsize=$(N $note.size_pt);MeasuredKey.background=0;"
    [void]$key.SetNumProp('attach',2);[void]$key.SetNumProp('x',($xl+$xh)/2);[void]$key.SetNumProp('y',$yh-0.065*$height)
    Exec $o 'win -a TafelMeasured;';SetAxes $m $r.measured
    Exec $o 'win -a TafelFit;';SetAxes $f $r.fit
    if ($f.DataPlots.Count -ne 7 -or -not $o.Save($target)) {throw 'Origin save failed'}
    if (-not $o.Load($target,$true)) {throw 'Origin reopen failed'}
    $m=$o.FindGraphLayer('[TafelMeasured]1');$f=$o.FindGraphLayer('[TafelFit]1');$w=$o.FindWorksheet('[Data]Curve');$res=$o.FindWorksheet('[Data]Results');$ow=$o.FindWorksheet('[Data]FitObservations')
    if (-not $m -or -not $f -or -not $w -or -not $res -or -not $ow -or $m.DataPlots.Count -ne 1 -or $f.DataPlots.Count -ne 7 -or $w.Cols -ne 13 -or $ow.Cols -ne 4) {throw 'Saved project verification failed'}
    foreach ($entry in @(@('TafelMeasured','measured.png'),@('TafelFit','fitted.png'))) {
        Exec $o "win -a $($entry[0]); expgraph -sw type:=png filename:=`"$($entry[1])`" path:=`"$dir`" overwrite:=skip tr1.Unit:=2 tr1.Width:=1400;"
        if (-not [IO.File]::Exists([IO.Path]::Combine($dir,$entry[1]))) {throw 'Preview export failed'}
        $svgName=[IO.Path]::ChangeExtension($entry[1],'.svg')
        try { [void]$o.Execute("expgraph -sw type:=svg filename:=`"$svgName`" path:=`"$dir`" overwrite:=skip tr1.Unit:=2 tr1.Width:=1400;") } catch { }
    }
    Add-Type -AssemblyName System.Drawing
    $a=[Drawing.Image]::FromFile([IO.Path]::Combine($dir,'measured.png'));$b=[Drawing.Image]::FromFile([IO.Path]::Combine($dir,'fitted.png'))
    try {
        if ($a.Width -ne 1400 -or $b.Width -ne 1400) {throw 'Unexpected panel width'}
        $bitmap=[Drawing.Bitmap]::new(2800,[math]::Max($a.Height,$b.Height));$graphics=[Drawing.Graphics]::FromImage($bitmap)
        try {$graphics.Clear([Drawing.Color]::White);$graphics.DrawImage($a,[Drawing.Rectangle]::new(0,0,$a.Width,$a.Height),0,0,$a.Width,$a.Height,[Drawing.GraphicsUnit]::Pixel);$graphics.DrawImage($b,[Drawing.Rectangle]::new(1400,0,$b.Width,$b.Height),0,0,$b.Width,$b.Height,[Drawing.GraphicsUnit]::Pixel);$bitmap.Save($png,[Drawing.Imaging.ImageFormat]::Png)} finally {$graphics.Dispose();$bitmap.Dispose()}
    } finally {$a.Dispose();$b.Dispose()}
    if (-not [IO.File]::Exists($target) -or -not [IO.File]::Exists($png)) {throw 'Output pair incomplete'}
} catch {[Console]::Error.WriteLine("$($_.InvocationInfo.ScriptLineNumber) $($_.Exception.Message)");exit 1} finally {if ($o) {[void]$o.Exit()}}
