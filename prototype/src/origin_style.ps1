# Only bundled constants and validated numbers enter LabTalk. Captions use COM.
function Set-ESFrame($layer,$layout,$dual,$gutter=0) {
    $p=$layout.page; $f=$layout.frame_pct
    $left=$f[0]+$gutter; $width=$f[2]-$gutter
    if ($dual) { $width=100-2*$left }
    $cmd="page.kar=0;page.width=$($p[0]);page.height=$($p[1]);page.kar=1;"
    $cmd+="layer.unit=1;layer.left=$left;layer.top=$($f[1]);layer.width=$width;layer.height=$($f[3]);"
    if (-not $dual) {$cmd+='layer.x.showaxes=3;layer.y.showaxes=3;layer.x2.showopposite=1;layer.y2.showopposite=1;'}
    if ($layer.Execute($cmd) -ne 1) {throw 'Origin page layout failed'}
}

function Set-ESAxes($layer,$layout,$side,$dual,$extra=0) {
    $s=$esStyle; $w=$s.frame_pt; $font=$s.font; $cmd=''
    foreach ($axis in 'x','y','x2','y2') {
        $a="layer.$axis"
        $cmd+="$a.thickness=$w;$a.minorTicks=$($s.minor_ticks);$a.ticklength=$($s.tick_length_pt);$a.tickthickness=$w;$a.mtickthickness=$w;"
        $cmd+="$a.label.font=font($font);$a.label.pt=$($s.tick_pt);$a.label.bold=$([int]$s.bold);"
    }
    if ($layer.Execute($cmd) -ne 1) {throw 'Origin axis styling failed'}
    $pos=@{}
    $offset=[double]$layout.title_y[0]-$extra
    if ($dual) {$offset-=0.018}
    if ($side) {$pos.YR=@((1-$offset),0.5)}
    else {$pos.XB=$layout.title_x;$pos.YL=@($offset,$layout.title_y[1])}
    foreach ($obj in $layer.GraphObjects) {
        $key=$obj.Name
        if (-not $pos.ContainsKey($key)) {continue}
        $t=[string]$obj.Text
        if ($s.bold -and $t -and -not $t.StartsWith('\b(')) {$obj.Text='\b('+$t+')'}
        $x=$pos[$key][0];$y=$pos[$key][1]
        [void]$obj.SetNumProp('attach',1)
        [void]$obj.SetNumProp('fsize',$s.title_pt)
        if ($layer.Execute("$key.font=font($font);$key.x=layer.x.from+($x)*(layer.x.to-layer.x.from);$key.y=layer.y.from+($y)*(layer.y.to-layer.y.from);") -ne 1) {throw 'Origin title placement failed'}
    }
}
function Set-ESColor($layer,$index,$slot) {
    $c=$esStyle.colors[$slot]
    $rgb=@(1,3,5 | ForEach-Object {[Convert]::ToInt32($c.Substring($_,2),16)})
    [void]$layer.SetNumProp("plot$index.color",$o.Evaluate("color($($rgb[0]),$($rgb[1]),$($rgb[2]))"))
}
