"""Native Origin CE scatter export with complete audit and unchanged input data."""
from __future__ import annotations

from i18n import tr
from origin_output import origin_session, publish_origin_pair
from plot_limits import apply_origin_limits

from collections import defaultdict, deque
from colorsys import hsv_to_rgb
from dataclasses import dataclass
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Sequence

from long_cycle_ce_ranges import ce_drawing_order

if TYPE_CHECKING:
    from long_cycle_ce import Cycle


@dataclass(frozen=True)
class CEPlotSeries:
    name: str
    source: Path
    cycles: tuple[tuple[int, Cycle], ...]
    cutoff: int
    cutoff_reason: str
    onset: int | None
    activation_count: int
    activation_reason: str
    current_density: float | None
    capacity_density: float | None
    is_best: bool = False
    source_cycles: tuple[Cycle, ...] = ()
    style_index: int | None = None
    first_cycle: int = 1


class CEExportError(ValueError):
    """An export condition that may be shown directly to the user."""


DEFAULT_TEMPLATE = Path(__file__).resolve().parent / 'templates' / 'LongCycleCE.otpu'
_PALETTE = ('#feb48a', '#eb8182', '#97b4cd', '#80b19b', '#a890c4', '#d1ad6c')


def ce_plot_color(style_index: int) -> str:
    if style_index < len(_PALETTE):
        return _PALETTE[style_index]
    rgb = hsv_to_rgb((style_index * .61803398875) % 1, .60, .73)
    return '#' + ''.join(f'{round(component * 255):02x}' for component in rgb)


def _number(value) -> float:
    if value is None:
        return math.nan
    try:
        number = float(value)
    except (TypeError, ValueError):
        return math.nan
    return number if math.isfinite(number) else math.nan


def _valid_points(item: CEPlotSeries, *, selected: bool) -> tuple[list[float], list[float]]:
    x, y = [], []
    for number, cycle in item.cycles:
        if selected and not item.first_cycle <= number <= item.cutoff:
            continue
        ce = _number(cycle.ce_percent)
        if math.isfinite(ce):
            x.append(float(number))
            y.append(ce)
    return x, y


def _cycle_key(cycle) -> tuple:
    return tuple(getattr(cycle, key, None) for key in (
        'instrument_cycle', 'deposition_step', 'stripping_step',
        'deposition_mah', 'stripping_mah', 'ce_percent', 'issue',
    ))


def _audit_rows(item: CEPlotSeries):
    """Retain source-only rows and unmatched formal rows without assuming equal numbering."""
    if not item.source_cycles:
        for formal, cycle in item.cycles:
            yield formal, cycle
        return
    by_id = defaultdict(deque)
    by_key = defaultdict(deque)
    for index, (formal, cycle) in enumerate(item.cycles):
        by_id[id(cycle)].append(index)
        by_key[_cycle_key(cycle)].append(index)
    used = set()
    for cycle in item.source_cycles:
        match = None
        for queue in (by_id[id(cycle)], by_key[_cycle_key(cycle)]):
            while queue and queue[0] in used:
                queue.popleft()
            if queue:
                match = queue.popleft()
                break
        if match is not None:
            used.add(match)
            yield item.cycles[match][0], cycle
        else:
            yield None, cycle
    for index, (formal, cycle) in enumerate(item.cycles):
        if index not in used:
            yield formal, cycle


def _validate(series: Sequence[CEPlotSeries]) -> None:
    if not series:
        raise CEExportError(tr('请至少选择一个样品。', 'Select at least one sample.'))
    any_points = False
    for item in series:
        if not item.name.strip():
            raise CEExportError(tr('样品名称不能为空。', 'Sample name cannot be empty.'))
        if item.style_index is not None and (
            type(item.style_index) is not int or item.style_index < 0
        ):
            raise CEExportError(tr('{name} 的绘图配色无效。', '{name} has an invalid plot color.').format(name=item.name))
        if type(item.first_cycle) is not int or type(item.cutoff) is not int or not 1 <= item.first_cycle <= item.cutoff:
            raise CEExportError(tr('{name} 的循环范围无效。', '{name} has an invalid cycle range.').format(name=item.name))
        previous = 0
        for number, cycle in item.cycles:
            if not isinstance(number, int) or isinstance(number, bool) or number <= previous:
                raise CEExportError(tr('{name} 的正式循环编号必须是递增的正整数。',
                                       '{name} must have increasing positive formal cycle numbers.').format(name=item.name))
            previous = number
            if not hasattr(cycle, 'ce_percent'):
                raise CEExportError(tr('{name} 的循环记录缺少 CE。', '{name} has cycle records without CE.').format(name=item.name))
        if not item.cycles:
            raise CEExportError(tr('{name} 没有正式循环。', '{name} has no formal cycles.').format(name=item.name))
        for density in (item.current_density, item.capacity_density):
            if density is not None and (not math.isfinite(density) or density <= 0):
                raise CEExportError(tr('{name} 的面电流和面容量必须为正的有限值。',
                                       '{name} must have positive finite current and capacity densities.').format(name=item.name))
        if _valid_points(item, selected=True)[0]:
            any_points = True
    if not any_points:
        raise CEExportError(tr('选定范围中没有可绘制的有效 CE 数据。', 'The selected range contains no valid CE points.'))


def _sheet_columns(sheet, values):
    for index, (name, unit, data) in enumerate(values):
        sheet.from_list(index, data, lname=name, units=unit)


def _curve_sheet(book, name: str, series: Sequence[CEPlotSeries], *, selected: bool):
    sheet = book[0] if name == 'Comparison' else book.add_sheet(name)
    sheet.name = name
    for index, item in enumerate(series):
        x, y = _valid_points(item, selected=selected)
        sheet.from_list(index * 2, x or [math.nan], lname=f'{item.name} cycle', axis='X')
        sheet.from_list(index * 2 + 1, y or [math.nan], lname=f'{item.name} CE', units='%', axis='Y')
    return sheet


def _write_audit(book, series: Sequence[CEPlotSeries], drawing_order: Sequence[int]) -> None:
    rows = []
    for item in series:
        for formal, cycle in _audit_rows(item):
            rows.append((
                item.name, str(item.source), formal if formal is not None else '',
                getattr(cycle, 'instrument_cycle', None),
                getattr(cycle, 'deposition_step', None), getattr(cycle, 'stripping_step', None),
                getattr(cycle, 'deposition_program_step', None), getattr(cycle, 'stripping_program_step', None),
                _number(getattr(cycle, 'deposition_mah', None)), _number(getattr(cycle, 'stripping_mah', None)),
                _number(getattr(cycle, 'ce_percent', None)), str(getattr(cycle, 'issue', '') or ''),
                'formal' if formal is not None else 'not assigned to formal sequence',
                'yes' if formal is not None and item.first_cycle <= formal <= item.cutoff else 'no',
            ))
    names = ('Sample', 'Source', 'Formal cycle', 'Instrument cycle', 'Deposition record step',
             'Stripping record step', 'Deposition program step', 'Stripping program step',
             'Deposited capacity', 'Stripped capacity', 'Coulombic efficiency', 'Issue', 'Phase', 'Within comparison cutoff')
    units = ('', '', '', '', '', '', '', '', 'mAh', 'mAh', '%', '', '', '')
    sheet = book.add_sheet('Cycles')
    _sheet_columns(sheet, [(name, unit, [r[i] if r[i] is not None else '' for r in rows])
                           for i, (name, unit) in enumerate(zip(names, units))])
    info = []
    depth = {sample_index: rank for rank, sample_index in enumerate(reversed(drawing_order), 1)}
    for sample_index, item in enumerate(series):
        style = sample_index if item.style_index is None else item.style_index
        x, y = _valid_points(item, selected=True)
        full_x, _ = _valid_points(item, selected=False)
        info.append((item.name, str(item.source), item.cutoff, item.cutoff_reason,
                     item.onset if item.onset is not None else '', item.activation_count, item.activation_reason,
                     item.current_density if item.current_density is not None else math.nan,
                     item.capacity_density if item.capacity_density is not None else math.nan,
                     'yes' if item.is_best else 'no', len(item.cycles), len(full_x), len(x),
                     sum(value < 0 for value in y), sum(value > 110 for value in y),
                     max((n for n, _ in item.cycles), default=0), depth[sample_index], ce_plot_color(style), item.first_cycle))
    names = ('Sample', 'Source', 'Comparison cutoff', 'Cutoff reason', 'Suggested onset',
             'Activation count', 'Activation reason', 'Current density', 'Capacity density', 'Best sample',
             'Formal records', 'Full valid points', 'Comparison valid points',
             'Comparison below 0%', 'Comparison above 110%', 'Last formal cycle', 'Layer order (1 = front)',
             'Sample color', 'Comparison start')
    units = ('', '', 'cycle', '', 'cycle', 'cycles', '', 'mA/cm²', 'mAh/cm²', '', '', '', '', '', '', 'cycle', '', '', 'cycle')
    ranges = book.add_sheet('PlotRanges')
    _sheet_columns(ranges, [(name, unit, [r[i] for r in info]) for i, (name, unit) in enumerate(zip(names, units))])


def _safe_label(text: str) -> str:
    table = str.maketrans({'\\': '＼', '(': '（', ')': '）', '%': '％', '$': '＄', '\r': ' ', '\n': ' '})
    return ' '.join(text.split()).translate(table)


def _set_limits(layer, series: Sequence[CEPlotSeries], *, selected: bool, expand_y=False) -> None:
    from tafel_origin_export import _axis_limits
    all_points = [_valid_points(item, selected=selected) for item in series]
    xs = [v for pair in all_points for v in pair[0]]
    ys = [v for pair in all_points for v in pair[1]]
    included_numbers = [n for item in series for n, _ in item.cycles
                        if not selected or item.first_cycle <= n <= item.cutoff]
    xmax = max(included_numbers, default=max(xs, default=1.0))
    xmin = min(included_numbers, default=0) if selected and all(item.first_cycle > 1 for item in series) else 0
    layer.xlim = _axis_limits(xmin, max(1.0, xmax * 1.03), divisions=10)
    if selected and not expand_y:
        layer.ylim = (0, 110, 20)
    else:
        lower = min(0.0, min(ys, default=0.0))
        upper = max(110.0, max(ys, default=110.0))
        layer.ylim = _axis_limits(lower, upper, divisions=6) if (lower < 0 or upper > 110) else (0, 110, 20)


def _set_legend_and_conditions(
    layer, series: Sequence[CEPlotSeries], plot_numbers: dict[int, int],
) -> None:
    shared = all(item.current_density is not None and item.capacity_density is not None for item in series)
    if shared:
        first = series[0]
        # Nominal labels share one precision, while PlotRanges retains every
        # sample's exact programmed area-normalized conditions.
        shared = all(f'{item.current_density:.2g}' == f'{first.current_density:.2g}' and
                     f'{item.capacity_density:.2g}' == f'{first.capacity_density:.2g}' for item in series)
    legend_lines = []
    for index, item in enumerate(series):
        sample = _safe_label(item.name)
        legend_lines.append(rf'\l({plot_numbers[index]})\b( {sample})')
    legend = layer.label('Legend')
    if legend:
        legend.text = '\r\n'.join(legend_lines)
    else:
        layer.add_label('\r\n'.join(legend_lines))
    note = layer.label('Text')
    if note:
        if shared:
            note.text = (rf'\b({series[0].current_density:.2g} mA cm\+(-2))' + '\r\n' +
                         rf'\b({series[0].capacity_density:.2g} mAh cm\+(-2))')
        else:
            note.remove()


def _make_graph(
    op, sheet, series: Sequence[CEPlotSeries], template: Path, drawing_order: Sequence[int], *, selected: bool,
    limits=None, expand_y=False,
):
    graph = op.new_graph(template=str(template))
    if not graph or len(graph) != 1:
        raise CEExportError(tr('Origin 模板必须是可打开的单图层二维 .otpu。', 'The Origin template must be a readable single-layer 2D .otpu.'))
    graph.name = 'CEComparison' if selected else 'CEAllCycles'
    layer = graph[0]
    if layer.plot_list():
        raise CEExportError(tr('Origin 模板不能包含已有数据绑定。', 'The Origin template must not contain existing data bindings.'))
    plot_numbers = {}
    for plot_number, index in enumerate(drawing_order, 1):
        item = series[index]
        style = index if item.style_index is None else item.style_index
        plot = layer.add_plot(sheet, colx=index * 2, coly=index * 2 + 1, type='s')
        if not plot:
            raise CEExportError(tr('Origin 无法添加样品 {name} 的散点。',
                                   'Origin could not add the scatter plot for {name}.').format(name=item.name))
        plot.color = ce_plot_color(style)
        plot.symbol_kind = (20, 20, 20, 1, 2, 3)[style % 6]
        plot.symbol_size = 15
        plot.symbol_interior = 8 if style % 6 < 3 else 0
        plot_numbers[index] = plot_number
    graph.activate()
    # The user may supply a template for another graph type; bind labels to the
    # data being exported rather than retaining its previous axis descriptions.
    for name, text in (('XB', r'\b(Cycle number)'), ('YL', r'\b(Coulombic efficiency (%))')):
        label = layer.label(name)
        if label:
            label.text = text
    _set_limits(layer, series, selected=selected, expand_y=expand_y)
    apply_origin_limits(layer, limits)
    _set_legend_and_conditions(layer, series, plot_numbers)
    for name in ('XB', 'YL', 'Legend', 'Text'):
        if layer.label(name):
            layer.lt_exec(f'{name}.font=font(Times New Roman);')
    for axis in ('x', 'y', 'x2', 'y2'):
        layer.lt_exec(f'layer.{axis}.label.font=font(Times New Roman);')
    if template == DEFAULT_TEMPLATE and layer.label('Legend'):
        low, high, _ = layer.xlim
        width = op.lt_float('Legend.dx')
        right = high - .035 * (high - low)
        if math.isfinite(width) and width > 0:
            layer.lt_exec(f'Legend.x=min(Legend.x,{right - width / 2:.10g});')
    return graph


def _write_origin(project: Path, preview: Path, series: Sequence[CEPlotSeries], template: Path, limits=None,
                  *, expand_y=False) -> None:
    import originpro as op
    from aurbach_ce import _render_thesis_preview
    native = preview.with_suffix('.svg') if template == DEFAULT_TEMPLATE else preview
    drawing_order = ce_drawing_order(sample.onset for sample in series)
    with origin_session(op, CEExportError):
        op.new()
        sheet = op.new_sheet('w', lname='Long-cycle CE')
        book = sheet.get_book()
        book.name = 'CEData'
        comparison = _curve_sheet(book, 'Comparison', series, selected=True)
        full = _curve_sheet(book, 'AllCycles', series, selected=False)
        _write_audit(book, series, drawing_order)
        graph = _make_graph(op, comparison, series, template, drawing_order, selected=True,
                            limits=limits, expand_y=expand_y)
        _make_graph(op, full, series, template, drawing_order, selected=False, limits=limits)
        graph.activate()
        if not op.save(str(project)) or not project.is_file():
            raise CEExportError(tr('Origin 保存 OPJU 工程失败。', 'Origin could not save the OPJU project.'))
        if not graph.save_fig(str(native), width=1600) or not native.is_file():
            raise CEExportError(tr('Origin 导出预览失败。', 'Origin could not export the preview.'))
    if native != preview:
        _render_thesis_preview(native, preview)
    else:
        from PIL import Image
        with Image.open(preview) as img:
            rgba = img.convert('RGBA')
        white = Image.new('RGB', rgba.size, 'white')
        white.paste(rgba, mask=rgba.getchannel('A'))
        white.save(preview)


def export_ce_origin(destination: Path, series: Sequence[CEPlotSeries], *, template: Path | None = None,
                     limits=None, overwrite=False, expand_y=False) -> tuple[Path, Path]:
    project = Path(destination).resolve()
    preview = project.with_suffix('.png')
    selected_template = Path(template).resolve() if template is not None else DEFAULT_TEMPLATE.resolve()
    if project.suffix.lower() != '.opju' or not project.parent.is_dir():
        raise CEExportError(tr('请选择存在的导出目录及 .opju 文件名。', 'Choose an existing output folder and an .opju filename.'))
    if not overwrite and (project.exists() or preview.exists()):
        raise CEExportError(tr('同名 OPJU 或 PNG 已存在，请选择新的文件名。', 'An OPJU or PNG with this name already exists. Choose a new filename.'))
    if selected_template.suffix.lower() != '.otpu' or not selected_template.is_file():
        raise CEExportError(tr('请选择存在的 Origin .otpu 图形模板。', 'Choose an existing Origin .otpu graph template.'))
    _validate(series)
    try:
        with TemporaryDirectory(prefix='.long-cycle-ce-', dir=project.parent) as staging:
            native_project = Path(staging) / project.name
            native_preview = Path(staging) / preview.name
            options = {"limits": limits} if limits else {}
            if expand_y:
                options["expand_y"] = True
            _write_origin(native_project, native_preview, series, selected_template, **options)
            publish_origin_pair(native_project, native_preview, project, preview, overwrite=overwrite)
    except CEExportError:
        raise
    except Exception as exc:
        raise CEExportError(tr('Origin 导出失败：{error}', 'Origin export failed: {error}').format(error=exc)) from exc
    return project, preview
