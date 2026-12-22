"""Shared full-cell plot data and native Origin export."""
from dataclasses import dataclass
from itertools import groupby
from math import isclose
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from textwrap import fill

from full_cell import FullSample, capacity_window, formal_full_cycles, full_points
import full_native
from i18n import tr
from origin_output import origin_session, publish_origin_pair
from origin_plot_style import set_frame_width
from long_cycle_ce import CEError
from long_cycle_ce_origin import DEFAULT_TEMPLATE, _safe_label, ce_plot_color
from plot_limits import PlotLimits, apply_origin_limits


FULL_CELL_TEXT_PT = 25


@dataclass(frozen=True)
class SamplePlot:
    data: FullSample
    name: str
    mass_mg: float
    formation: int
    loading: float | None
    cutoff: int | None
    style: int
    first_cycle: int = 1


def metric_headers(rate):
    if rate:
        return (
            ("Sample", "样品"), ("Stage", "倍率段"), ("First cycle", "起始圈"),
            ("Last cycle", "末圈"), ("Current (mA)", "电流 (mA)"),
            ("Complete discharges", "完整放电圈数"),
            ("Mean capacity (mAh/g)", "平均放电比容量 (mAh/g)"),
            ("Recovery window (cycles)", "恢复率对照圈数"),
            ("Recovery (%)", "容量恢复率 (%)"),
        )
    return (
        ("Sample", "样品"), ("Baseline cycle", "基准圈"),
        ("Baseline capacity (mAh/g)", "基准放电比容量 (mAh/g)"),
        ("Last completed discharge", "末次放电完成圈"),
        ("Last capacity (mAh/g)", "末圈放电比容量 (mAh/g)"),
        ("Retention (%)", "容量保持率 (%)"), ("First cycle at ≤80%", "首个 ≤80% 的圈"),
    )


def metric_rows(samples, *, rate):
    for sample in samples:
        if rate:
            yield from _rate_metrics(sample)
            continue
        points = full_points(sample.data, sample.formation, sample.mass_mg)
        if not points:
            continue
        computed = full_native.retention(points)
        if computed is not None:
            first_index, crossing_index, retained = computed
            first_cycle, baseline = points[first_index][:2]
            last_cycle, last_capacity = points[-1][:2]
            crossing = points[crossing_index][0] if crossing_index is not None else None
            yield (sample.name, first_cycle, baseline, last_cycle, last_capacity, retained, crossing)
            continue
        first = next((point for point in points if point[1] > 0), None)
        last_cycle, last_capacity = points[-1][:2]
        if first is None:
            yield (sample.name, None, None, last_cycle, last_capacity, None, None)
            continue
        first_cycle, baseline = first[:2]
        crossing = next((cycle for cycle, cap, _, _ in points
                         if cycle > first_cycle and cap <= .8 * baseline), None)
        yield (sample.name, first_cycle, baseline, last_cycle, last_capacity,
               100 * last_capacity / baseline, crossing)


def _rate_metrics(sample):
    formal = formal_full_cycles(sample.data, sample.formation)
    initial_current = None
    initial_capacities = []
    left_initial_current = False
    blocks = full_native.ranges(formal)
    if blocks:
        stats = full_native.rate_statistics(blocks, sample.mass_mg)
        if stats is not None:
            for stage, (block, row) in enumerate(zip(blocks, stats), 1):
                yield (sample.name, stage, block[0][0], block[-1][0], block[0][1].current_ma, *row)
            return
    if blocks is None:
        blocks = [list(group) for _, group in groupby(formal, key=lambda pair: pair[1].program_step)]
    for stage, block in enumerate(blocks, 1):
        current = block[0][1].current_ma
        capacities = [cycle.discharge_mah for _, cycle in block if cycle.discharge_mah is not None]
        average = mean(capacities) * 1000 / sample.mass_mg if capacities else None
        window = recovery = None
        if stage == 1:
            initial_current, initial_capacities = current, capacities
        elif current and initial_current:
            same_current = isclose(current, initial_current, rel_tol=.03)
            if not same_current:
                left_initial_current = True
            elif left_initial_current and initial_capacities and capacities:
                window = min(len(initial_capacities), len(capacities))
                baseline = mean(initial_capacities[:window])
                if baseline > 0:
                    recovery = 100 * mean(capacities[:window]) / baseline
        yield (sample.name, stage, block[0][0], block[-1][0], current, len(capacities), average, window, recovery)


def _write_metrics(book, samples, *, rate):
    sheet = book.add_sheet("Metrics")
    rows = list(metric_rows(samples, rate=rate))
    for col, (name, _) in enumerate(metric_headers(rate)):
        sheet.from_list(col, ["" if row[col] is None else row[col] for row in rows], lname=name)


def select_curves(samples, *, rate, selection="all"):
    curves = [(sample, full_points(sample.data, sample.formation, sample.mass_mg)) for sample in samples]
    curves = [(sample, points) for sample, points in curves if points]
    if rate:
        return curves
    ranked = []
    for sample, points in curves:
        choice = capacity_window(points)
        baseline = median([p[1] for p in points[:5]])
        retention = median([p[1] for p in points[-5:]]) / baseline if baseline > 0 else 0
        ranked.append(((choice.onset or points[-1][0], choice.onset is None, retention, baseline),
                       sample, points))
    ranked.sort(key=lambda item: item[0], reverse=True)
    result = []
    for order, (_, sample, points) in enumerate(ranked):
        if selection == "auto":
            cutoff = capacity_window(points, best=order == 0).cutoff
            selected = [point for point in points if point[0] <= cutoff]
        elif selection == "manual":
            cutoff = sample.cutoff or points[-1][0]
            selected = [point for point in points if sample.first_cycle <= point[0] <= cutoff]
        else:
            selected = points
        if selected:
            result.append((sample, selected))
    return result


def conditions(curves, *, show_current=True):
    current_rows, loading_rows = [], []
    for sample, points in curves:
        values = list(dict.fromkeys(format(p[3], ".3g") for p in points if p[3] and p[3] > 0))
        if show_current and values:
            current_rows.append((sample.name, ", ".join(values) + " mA"))
        if sample.loading is not None:
            loading_rows.append((sample.name, f"{sample.loading:g} mg/cm²"))
    def describe(rows):
        if not rows:
            return ""
        if len({value for _, value in rows}) == 1:
            return rows[0][1]
        return " · ".join(f"{name}: {value}" for name, value in rows)

    return [fill(label + " " + describe(rows), width=54, break_long_words=False) for label, rows in
            (("Current", current_rows), ("Cathode loading", loading_rows)) if rows]


def rate_stage_markers(curves):
    """Label comparable stages using recorded currents and cycle numbers."""
    if not curves:
        return ()
    programs = [list(_rate_metrics(sample)) for sample, _ in curves]
    result = []
    for stages in zip(*programs):
        _, _, first, _, current, *_ = stages[0]
        if not current or any(row[2] != first or not row[4] or not isclose(row[4], current, rel_tol=.03)
                              for row in stages):
            return ()
        last = min(row[3] for row in stages)
        values = [p[1] for _, points in curves for p in points if first <= p[0] <= last]
        if values:
            peak = max(values)
            result.append(((first + last) / 2, peak, format(current, ".3g")))
    return tuple(result)


def rate_display_bounds(curves):
    capacities = [p[1] for _, pts in curves for p in pts]
    low, high = min(capacities), max(capacities)
    span = max(high - low, .05 * high, 1.)
    return max(0., low - .24 * span), high + .22 * span


def _boxes_overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _place_rate_annotations(layer, curves, markers):
    xmin, xmax, _ = layer.xlim
    ymin, ymax, _ = layer.ylim
    xspan, yspan = xmax - xmin, ymax - ymin
    left, bottom, top = xmin + .035 * xspan, ymin + .045 * yspan, ymax - .045 * yspan
    right = xmax - .035 * xspan
    padding_x, padding_y = .012 * xspan, .012 * yspan
    points = [(x, cap) for _, trace in curves for x, cap, _, _ in trace
              if xmin <= x <= xmax and ymin <= cap <= ymax]
    occupied = []

    def place(label, boxes):
        def score(box):
            x0, y0, x1, y1 = box
            covered = sum(x0 - padding_x <= x <= x1 + padding_x and
                          y0 - padding_y <= y <= y1 + padding_y for x, y in points)
            return (sum(_boxes_overlap(box, other) for other in occupied), covered)

        box = min(boxes, key=score)
        label.set_float("x", (box[0] + box[2]) / 2)
        label.set_float("y", (box[1] + box[3]) / 2)
        occupied.append(box)

    for index, (x, peak, current) in enumerate(markers, 1):
        if xmin <= x <= xmax and ymin <= peak < ymax:
            name = f"RateStage{index}"
            layer.lt_exec(rf"label -n {name} \b({current});")
            label = layer.label(name)
            if label:
                label.set_float("fsize", FULL_CELL_TEXT_PT)
                layer.lt_exec(f"{name}.font=font(Times New Roman);")
                width, height = label.get_float("dx"), label.get_float("dy")
                x0 = max(left, min(x - width / 2, right - width))
                y0 = min(peak + .025 * yspan, top - height)
                bottoms = [min(y0 + i * (height + padding_y), top - height) for i in range(4)]
                place(label, [(x0, y, x0 + width, y + height) for y in bottoms])

    for name, prefer_left in (("Legend", True), ("Text", False)):
        label = layer.label(name)
        if label:
            width, height = label.get_float("dx"), label.get_float("dy")
            xl, xr = left, max(left, right - width)
            xpos = (xl, xr) if prefer_left else (xr, xl)
            y_positions = (bottom, top - height, (bottom + top - height) / 2)
            if name == "Text":
                y_positions += tuple(bottom + i * (top - height - bottom) / 8 for i in (1, 2, 3, 5, 6, 7))
            boxes = [(x, y, x + width, y + height)
                     for y in y_positions
                     for x in xpos]
            place(label, boxes)


def _write_audit(book, samples):
    sheet = book.add_sheet("Audit")
    columns = [[] for _ in range(9)]
    for sample in samples:
        for index, cycle in enumerate(sample.data.cycles):
            row = (str(sample.data.source), sample.name, cycle.instrument_cycle, index < sample.formation,
                   cycle.charge_mah, cycle.discharge_mah, cycle.efficiency, sample.mass_mg, sample.loading)
            for column, value in zip(columns, row):
                column.append("" if value is None else value)
    for col, (name, values) in enumerate(zip(
        ("Source", "Sample", "Instrument cycle", "Formation", "Charge (mAh)", "Discharge (mAh)",
         "CE (%)", "Active mass (mg)", "Cathode loading (mg/cm²)"), columns,
    )):
        sheet.from_list(col, values, lname=name)


def _label(layer, name, text):
    label = layer.label(name)
    if label:
        if not text:
            label.remove()
            return
        label.text = text
        layer.lt_exec(f"{name}.font=font(Times New Roman);")


def _set_tick_typography(layer):
    for axis in ("x", "y", "x2", "y2"):
        layer.lt_exec(f"layer.{axis}.label.font=font(Times New Roman); "
                      f"layer.{axis}.label.pt={FULL_CELL_TEXT_PT};")


def export_full(destination: Path, samples, *, rate=False, limits=None, overwrite=False, selection="all"):
    import originpro as op
    from aurbach_ce import _render_thesis_preview
    from tafel_origin_export import _axis_limits

    project = destination.resolve()
    png = project.with_suffix(".png")
    if project.suffix.lower() != ".opju" or (not overwrite and (project.exists() or png.exists())):
        raise CEError(tr("请选择新的 OPJU 文件名。", "Choose a new OPJU filename."))
    curves = select_curves(samples, rate=rate, selection=selection)
    if not curves:
        raise CEError(tr("没有可绘制的正式循环。", "No formal cycles can be plotted."))
    with TemporaryDirectory(prefix=".full-cell-", dir=project.parent) as temp:
        path = Path(temp) / project.name
        svg = Path(temp) / "graph.svg"
        preview = path.with_suffix(".png")
        with origin_session(op, CEError):
            op.new()
            sheet = op.new_sheet("w", lname="Full Cell Cycling Data")
            graph = op.new_graph(template=str(DEFAULT_TEMPLATE))
            graph.name = "FullCellRate" if rate else "FullCellCycling"
            left = graph[0]
            graph.activate()
            right = None if rate else graph.add_layer(2)
            for index, (sample, points) in enumerate(curves):
                col = index * 3
                x, cap, ce, _ = zip(*points)
                sheet.from_list(col, list(x), lname="Cycle number", axis="X")
                sheet.from_list(col+1, list(cap), lname=sample.name, units="mAh/g", axis="Y")
                plot = left.add_plot(sheet, colx=col, coly=col+1, type="s")
                plot.color = ce_plot_color(sample.style)
                plot.symbol_kind = 20
                plot.symbol_size = 12 if rate else 10
                if rate:
                    plot.symbol_interior = 8
                if not rate:
                    if any(value is not None for value in ce):
                        sheet.from_list(col+2, [float("nan") if value is None else value for value in ce],
                                        lname=sample.name, units="%", axis="Y")
                        plot = right.add_plot(sheet,colx=col,coly=col+2,type="s")
                        plot.color = ce_plot_color(sample.style)
                        plot.symbol_kind = 20
                        plot.symbol_interior = 0
                        plot.symbol_size = 7
            if rate:
                set_frame_width(left)
                left.lt_exec("page.width=6432; page.height=4923;")
                left.lt_exec("layer.unit=1; layer.left=17.86; layer.top=11.58; "
                             "layer.width=68.24; layer.height=71.77;")
                for axis in ("x", "y"):
                    left.lt_exec(f"layer.{axis}.label.bold=1; layer.{axis}.ticks=10; "
                                 f"layer.{axis}.ticklength=8; layer.{axis}.minorTicks=1;")
            plotted_cycles = [p[0] for _, pts in curves for p in pts]
            first = min(plotted_cycles) if not rate and selection == "manual" and min(plotted_cycles) > 1 else 0
            left.xlim = _axis_limits(first, max(plotted_cycles)*1.04, divisions=8)
            if rate:
                left.ylim = _axis_limits(*rate_display_bounds(curves), divisions=6)
            else:
                left.ylim = _axis_limits(0, max(1., max(p[1] for _, pts in curves for p in pts))*1.08, divisions=6)
            apply_origin_limits(left, limits)
            if right is not None:
                ce_values = [p[2] for _, pts in curves for p in pts if p[2] is not None]
                right.xlim = left.xlim
                right.ylim = _axis_limits(0, max([110., *ce_values]), divisions=6)
                if limits is not None:
                    apply_origin_limits(right, PlotLimits(y=limits.right_y))
                right.axis("y2").title = "Coulombic efficiency (%)"
                _label(right, "YR", r"\b(Coulombic efficiency (%))")
                right.lt_exec("layer.y2.label.bold=1; layer.y2.ticklength=6; layer.y2.tickthickness=2;")
                _label(right, "Legend", "")
            _label(left, "XB", r"\b(Cycle number)")
            _label(left, "YL", r"\b(Discharge capacity (mAh g\+(-1)))")
            _label(left, "Legend", "\r\n".join(rf"\l({i+1})\b( {_safe_label(sample.name)})"
                                                for i, (sample, _) in enumerate(curves)))
            markers = rate_stage_markers(curves) if rate else ()
            notes = conditions(curves, show_current=not markers)
            if markers:
                notes.insert(0, "Unit: mA")
            if rate:
                # The narrower block can fit beside capacity decay at the right of the plot.
                notes = [item.replace("Cathode loading ", "Cathode loading\n", 1)
                         if item.startswith("Cathode loading ") else item for item in notes]
            note_lines = [_safe_label(line) for item in notes for line in item.splitlines()]
            _label(left, "Text", "\r\n".join(rf"\b({line})" if rate else line for line in note_lines))
            if left.label("Text"):
                left.lt_exec(f"Text.fsize={FULL_CELL_TEXT_PT};")
            left.lt_exec(f"Legend.fsize={FULL_CELL_TEXT_PT};")
            xmin, xmax, _ = left.xlim
            ymin, ymax, _ = left.ylim
            xpad, ypad = .035 * (xmax-xmin), .045 * (ymax-ymin)
            if rate:
                for name in ("XB", "YL"):
                    label = left.label(name)
                    if label:
                        label.set_float("fsize", 35)
                _place_rate_annotations(left, curves, markers)
            else:
                if left.label("Text"):
                    left.lt_exec(f"Text.x={xmin+xpad}+Text.dx/2; Text.y={ymin+ypad}+Text.dy/2;")
                legend_floor = ymin + .24 * (ymax-ymin)
                left.lt_exec(f"Legend.x={xmin+xpad}+Legend.dx/2; Legend.y={legend_floor}+Legend.dy/2;")
            for layer in graph:
                _set_tick_typography(layer)
            _write_audit(sheet.get_book(), samples)
            _write_metrics(sheet.get_book(), samples, rate=rate)
            graph.activate()
            if not op.save(str(path)) or not graph.save_fig(str(svg), width=1600):
                raise CEError(tr("Origin 导出失败。", "Origin export failed."))
        _render_thesis_preview(svg, preview)
        publish_origin_pair(path, preview, project, png, overwrite=overwrite)
    return project, png
