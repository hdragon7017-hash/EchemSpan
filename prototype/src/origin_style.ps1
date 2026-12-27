# Only bundled constants and validated numbers enter LabTalk. Captions use COM.
# Take only the geometry from this installation's Line graph. The bundled
# templates still supply the editable labels, plots and specialist styles.
function Get-ESGeometryCommand {
    # Release the template's aspect lock before setting both page dimensions.
    $cmd='page.kar=0;'
    foreach ($key in 'page.width','page.height','page.kar','layer.unit','layer.left','layer.top','layer.width','layer.height') {
        $v=[double]$o.Evaluate($key)
        if ([double]::IsNaN($v) -or [double]::IsInfinity($v) -or ($key -match '\.(width|height)$' -and $v -le 0)) {
            throw 'Invalid Origin graph geometry'
        }
        $cmd+="$key="+$v.ToString('R',[Globalization.CultureInfo]::InvariantCulture)+';'
    }
    $cmd
}

function Get-ESNativeGeometry {
    if ($o.CreatePage(3,'ESNativeFrame','line',524290) -ne 'ESNativeFrame') {throw 'Cannot read Origin default graph'}
    try {
        if ($o.Execute('win -a ESNativeFrame;') -ne 1) {throw 'Cannot activate Origin default graph'}
        Get-ESGeometryCommand
    } finally {
        if ($o.Execute('win -cd ESNativeFrame;') -ne 1) {throw 'Cannot remove Origin reference graph'}
    }
}

function Set-ESTemplateGeometry($name,$geometry) {
    if ($o.Execute("win -a $name;") -ne 1) {throw 'Cannot activate Origin template graph'}
    if ((Get-ESGeometryCommand) -ne $geometry -and $o.Execute($geometry) -ne 1) {
        throw 'Could not apply Origin default graph geometry'
    }
}

function Show-ESOppositeAxes($layer) {
    $cmd='layer.x.showaxes=3;layer.y.showaxes=3;layer.x2.showopposite=1;layer.y2.showopposite=1;'
    if ($layer.Execute($cmd) -ne 1) {throw 'Origin axis visibility failed'}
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
