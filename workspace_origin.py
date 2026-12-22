"""Write the active Tauri graph to editable Origin columns without refitting."""
import json
import math
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from origin_output import origin_session, publish_origin_pair
from plot_limits import origin_axis_range


def finite(x):
    return type(x) in (float, int) and math.isfinite(x)


def validate(scene):
    limits = scene['limits']
    if len(limits) != 4 or not all(map(finite, limits)) or not (limits[0] < limits[1] and limits[2] < limits[3]):
        raise ValueError("Invalid axis limits")
    right = scene.get('rightLimits')
    if right is not None and (len(right) != 2 or not all(map(finite, right)) or right[0] >= right[1]):
        raise ValueError("Invalid right axis")
    if not scene['series'] or not any(s['x'] for s in scene['series']):
        raise ValueError("Empty graph")
    for s in scene['series']:
        if len(s['x']) != len(s['y']) or s.get('axis', 0) not in ((0, 1) if right else (0,)):
            raise ValueError("Invalid graph series")
        for key in ('x', 'y'):
            if not all(v is None or finite(v) for v in s[key]):
                raise ValueError("Invalid coordinate")
        if not re.fullmatch('#[A-Fa-f0-9]{6}', s.get('color','#346f70')):
            raise ValueError("Invalid curve color")
        for key in ('width','radius'):
            if key in s and not (finite(s[key]) and 0 <= s[key] <= 20):
                raise ValueError("Invalid curve style")


def export(scene, target):
    validate(scene)
    target = Path(target).resolve()
    if target.suffix.lower() != '.opju' or target.exists() or target.with_suffix('.png').exists():
        raise ValueError("Choose a new .opju filename")
    import originpro as op
    with TemporaryDirectory(dir=target.parent, prefix='.es-') as td:
        project = Path(td)/'Graph.opju'
        preview = project.with_suffix('.png')
        with origin_session(op, RuntimeError):
            op.new()
            template = None
            if scene.get("publication") and scene.get("plotIndex") == 0:
                template = {"aurbach": "AurbachCE.otpu", "long_ce": "LongCycleCE.otpu",
                            "cycle_profiles": "CycleProfiles.otpu"}.get(scene.get("route"))
            source = str(Path(__file__).resolve().parent / "templates" / template) if template else "line"
            graph = op.new_graph(template=source)
            if not graph or len(graph) != 1 or graph[0].plot_list():
                raise RuntimeError("Expected an empty single-layer graph template")
            if template:
                layer = graph[0]
                for key in ("Text", "Text1", "AurbachCEValue", "AurbachCurrent",
                            "AurbachReservoir", "AurbachCycling"):
                    old = layer.label(key)
                    if old:
                        if key == "AurbachCEValue" and finite(scene.get("ce")):
                            old.text = rf"CE\-(avg) = {scene['ce']:.2f}%"
                        else:
                            old.remove()
            graph.name = 'EchemSpan'
            graph.activate()
            layers = [graph[0]]
            if scene.get('rightLimits'):
                layers.append(graph.add_layer(2))
            sheet = op.new_sheet('w', lname='EchemSpan Data')
            counts = [0,0]
            legends = [[],[]]
            for i, s in enumerate(scene['series']):
                if not s['x']:
                    continue
                axis = s.get('axis',0)
                layer = layers[axis]
                label = s.get('label') or f"Series {i+1}"
                for j, k in enumerate(('x','y')):
                    col = 2*i+j
                    caption = scene['xlabel'] if not j else label
                    units = '' if not j else scene['rightLabel' if axis else 'ylabel']
                    sheet.from_list(col, [float('nan') if v is None else v for v in s[k]],
                                    lname=caption, units=units, axis=k.upper())
                mode = 's' if s.get('width') == 0 else ('y' if s.get('marker') not in (None,'none') else 'l')
                plot = layer.add_plot(sheet, colx=2*i, coly=2*i+1, type=mode)
                if not plot:
                    raise RuntimeError(f"Origin rejected series {i+1}")
                counts[axis] += 1
                plot.color = s.get('color','#346f70')
                if mode != 'l':
                    plot.symbol_kind = 20
                    plot.symbol_interior = 0 if s.get('marker')=='hollow' else 8
                    plot.symbol_size = s.get('radius',3)*2
                if mode != 's':
                    width = round(s.get('width',1)*500)
                    layer.lt_exec(f"range esCurve = !{counts[axis]}; set esCurve -w {width};")
                if s.get('label'):
                    legends[axis].append(rf"\l({counts[axis]}) " + label)
            graph.activate()
            size = int(scene.get('textSize') or 14)
            if not 10 <= size <= 24:
                raise ValueError("Invalid font size")
            for n, layer in enumerate(layers):
                if scene.get("publication"):
                    from origin_plot_style import set_frame_width
                    set_frame_width(layer)
                layer.xlim = origin_axis_range(scene['limits'][:2])
                layer.ylim = origin_axis_range(scene['rightLimits'] if n else scene['limits'][2:])
                for key, text in ([('YR',scene['rightLabel'])] if n else [('XB',scene['xlabel']),('YL',scene['ylabel'])]):
                    label = layer.label(key)
                    if label:
                        label.text = str(text)
                        label.set_float("fsize", round(1.4 * size) if scene.get("publication") else size)
                        if scene.get('serif'):
                            layer.lt_exec(f"{key}.font=font(Times New Roman);")
                for side in (('y2',) if n else ('x','y')):
                    grid = int(bool(scene.get('grid')) and not n)
                    layer.lt_exec(f"layer.{side}.majorGrid.show={grid}; layer.{side}.label.fsize={size};")
                    if scene.get('serif'):
                        layer.lt_exec(f"layer.{side}.label.font=font(Times New Roman);")
                legend = layer.label('Legend')
                if not legend and template and legends[n] and not scene.get("hideLegend"):
                    legend = layer.add_label("Legend")
                if legend:
                    legend.text = '' if scene.get('hideLegend') else '\r\n'.join(legends[n])
            if not op.save(str(project)) or not project.is_file():
                raise RuntimeError("Origin save failed")
            if not op.open(str(project), readonly=True):
                raise RuntimeError("Origin could not reopen the saved project")
            graph = op.find_graph("EchemSpan")
            if not graph or any(len(graph[n].plot_list()) != counts[n] for n in range(len(layers))):
                raise RuntimeError("Origin graph verification failed")
            graph.activate()
            if not graph.save_fig(str(preview), width=2400) or not preview.is_file():
                raise RuntimeError("Origin preview failed")
        publish_origin_pair(project, preview, target, target.with_suffix('.png'))


def pipe_stream(code, mode, flags):
    import os
    import ctypes
    import msvcrt
    if code in (-10, -12):
        get = ctypes.windll.kernel32.GetStdHandle
        get.restype = ctypes.c_void_p
        handle = get(code)
        if not handle or ctypes.windll.kernel32.GetFileType(ctypes.c_void_p(handle)) != 3:
            raise ValueError("Expected a pipe")
        return os.fdopen(msvcrt.open_osfhandle(handle, os.O_BINARY | flags), mode)
    raise ValueError("Unsupported stream")


def read_pipe():
    source = sys.stdin.buffer if sys.stdin else pipe_stream(-10, 'rb', 0)
    return source.read()


def main(destination):
    import os
    try:
        scene = json.loads(read_pipe())
        export(scene, destination)
        return 0
    except Exception as exc:
        try:
            output = sys.stderr.buffer if sys.stderr else pipe_stream(-12,'wb',os.O_WRONLY)
            output.write(str(exc)[:600].encode('utf8'))
            output.flush()
        except Exception:
            pass
        return 1
