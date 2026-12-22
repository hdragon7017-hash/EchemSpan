"""Li‖Li symmetric-cell cycling analysis and editable Origin export."""
import re
from colorsys import hsv_to_rgb
from dataclasses import dataclass
from math import ceil, floor, log10
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

import numpy as np

from i18n import tr
from origin_output import origin_session, publish_origin_pair
from origin_plot_style import set_frame_width, set_line_width
from land_cex import _cex_units, _RECORD, _HEADER, _FULL_SCALE, _CURRENT_RANGE_MA
from long_cycle_ce import CEError, _program
from plot_limits import origin_axis_range
from symmetric_polarization import HalfStep, analyze_steps, polarization_results


@dataclass(frozen=True)
class SymmetricTrace:
    source: Path
    time_h: np.ndarray
    voltage_mv: np.ndarray
    removed_hours: float
    removed_preplating: bool
    omitted_rows: int
    clock_corrections: int
    polarization: tuple = ()
    skipped_cycles: int = 0


SYMMETRIC_FRAME_ASPECT = 14.96 / 30
_SYMMETRIC_COLORS = ("#97b4cd", "#eb8182", "#feb48a", "#13489f", "#80b19b", "#a890c4")


def symmetric_color(index):
    if index < len(_SYMMETRIC_COLORS):
        return _SYMMETRIC_COLORS[index]
    rgb = hsv_to_rgb((index * .61803398875) % 1, .60, .73)
    return "#" + "".join(f"{round(channel * 255):02x}" for channel in rgb)


def symmetric_sample_name(source):
    stem = source.stem
    return re.sub(r"_(?:\d{1,3}(?:\.\d{1,3}){3}[-_]BTS.*|\d{3}_\d+)$", "", stem,
                  flags=re.IGNORECASE)


def _rounded_upper_limit(maximum, *, minimum_step=0):
    target = max(maximum / 7, minimum_step)
    power = 10 ** floor(log10(target))
    step = next(factor * power for factor in (1, 2, 2.5, 3, 5, 6, 10)
                if factor * power >= target)
    return ceil(maximum / step) * step, step


def symmetric_plot_axes(traces, limits=None, *, polarization=False):
    """Select a common full-record viewport and major tick spacing."""
    if polarization:
        cycles = [cycle for trace in traces for cycle in trace.polarization]
        last = max((cycle.number for cycle in cycles), default=1)
        peak = max((cycle.polarization_mv for cycle in cycles), default=1)
        x = (0, *_rounded_upper_limit(last, minimum_step=1))
        y = (0, *_rounded_upper_limit(max(peak, 1)))
    else:
        last = max(trace.time_h[-1] for trace in traces)
        peak = max(max(-float(trace.voltage_mv.min()), float(trace.voltage_mv.max())) for trace in traces)
        x = (0, *_rounded_upper_limit(max(last, .01)))
        if peak <= 150:
            upper = 100 if peak <= 100 else 150
            y = (-upper, upper, 50)
        else:
            upper, step = _rounded_upper_limit(peak, minimum_step=50)
            y = (-upper, upper, step)
    if limits is not None:
        x = origin_axis_range(limits.x) if limits.x is not None else x
        y = origin_axis_range(limits.y) if limits.y is not None else y
    return x, y


def read_symmetric_batch(paths):
    traces, failures = [], []
    for path in paths:
        try:
            traces.append(read_symmetric(path))
        except (OSError, ValueError, BadZipFile, KeyError) as exc:
            failures.append((path, str(exc)))
    return traces, failures


def _ndax_elapsed(step_instances: np.ndarray, step_seconds: np.ndarray) -> np.ndarray:
    """Accumulate recorded step timers, including rests within each cycle."""
    increments = np.empty_like(step_seconds, dtype=float)
    increments[0] = step_seconds[0]
    # Time resets on each executed step. The new step's timer accounts for
    # elapsed time before its first sample. Its predecessor stops at the
    # final recorded sample, even if the programmed duration was longer.
    increments[1:] = np.where(step_instances[1:] == step_instances[:-1],
                              np.diff(step_seconds), step_seconds[1:])
    return np.cumsum(increments)


def _ndax(source):
    from ndax_cache import records as ndax_records, revision, symmetric_records
    version = revision(source)

    program = _program(source)
    starts = []
    scheduled = {}
    for loop in program:
        if loop.kind == 5 and loop.loop_start is not None:
            loop_steps = [step for step in program if loop.loop_start <= step.number < loop.number
                          and step.kind in (1, 2)]
            if len(loop_steps) == 2 and {step.kind for step in loop_steps} == {1, 2}:
                starts.append(loop_steps[0].number)
                scheduled.update((step.number, step) for step in loop_steps)
    if not starts:
        raise CEError(tr("NDAX 中没有包含一对恒流充放电的循环程序。", "The NDAX program lacks a repeated charge/discharge pair."))
    native = symmetric_records(source, version)
    if native is None:
        frame = ndax_records(source, version).frame()
        instances = frame["Step"].to_numpy()
        step_indices = frame["Step_Index"].to_numpy()
        step_seconds = frame["Time"].to_numpy(dtype=float)
        voltage = frame["Voltage"].to_numpy(dtype=float)
    else:
        instances, step_indices = native["step"], native["program"]
        step_seconds = native["time"].astype(float)
        voltage = native["voltage"].astype(float)
    records = np.flatnonzero(step_indices == starts[0])
    if not len(records):
        raise CEError(tr("尚无正式循环的采样记录。", "Formal cycling has no recorded samples yet."))
    index = int(records[0])
    if not np.isfinite(step_seconds).all() or np.any(step_seconds < 0):
        raise CEError(tr("NDAX 工步计时缺失或无效。", "The NDAX step timer is missing or invalid."))
    elapsed = _ndax_elapsed(instances, step_seconds)
    boundaries = np.r_[index, np.flatnonzero(instances[index + 1:] != instances[index:-1]) + index + 1, len(instances)]
    steps = []
    for lo, hi in zip(boundaries[:-1], boundaries[1:]):
        step = scheduled.get(int(step_indices[lo]))
        if step is None:
            continue
        closed = hi < len(instances) or bool(step.duration_s and step_seconds[hi - 1] >= step.duration_s - 1)
        steps.append(HalfStep(int(lo), int(hi), step.kind, step.number, abs(step.current_ma) if step.current_ma else None, closed))
    return elapsed, voltage, index, any(
        step.kind in (1, 2) and step.number < starts[0] for step in program
    ), steps


def _cex(source):
    contents = source.read_bytes()
    if (len(contents) < 80 or len(contents) % 16 or not contents.startswith(_HEADER)
            or contents[24:28] not in (b"\x05\xe0\x0a\xc0", b"\x06\xe0\x0a\xc0")):
        raise CEError(tr("该蓝电 CEX 布局或量程暂未适配。", "This LAND CEX layout or range is unsupported."))
    records = np.frombuffer(contents, dtype=_RECORD, offset=64)
    rows, active = [], []
    size = 0
    mode = None
    marker = None
    start = 0
    for index, next_index, kind, key, value, state in _cex_units(contents, records):
        if mode is not None and index > start:
            rows.append(records[start:index])
            size += index - start
        start = next_index
        if kind == 0x44:
            marker = (state & 0x7FFF, value)
        if kind == 0x22:
            mode = value & 255
            if mode in (2, 3):
                program_step = marker[0] if marker and marker[1] == int(mode == 2) else None
                active.append((mode, size, program_step, _CURRENT_RANGE_MA.get((value >> 8) & 255)))
            elif mode != 0x70:
                raise CEError(tr("CEX 包含不支持的工步类型。", "The CEX file contains an unsupported step type."))
            active_end = size
            if mode == 0x70 and active:
                half = active[-1]
                if len(half) == 4:
                    active[-1] = (*half, active_end)
            marker = None
    rows.append(records[start:])
    points = np.concatenate(rows)
    if len(active) < 2:
        raise CEError(tr("CEX 中尚未记录正反向循环。", "The CEX file has no recorded polarity reversal."))
    start_idx = 0
    if active[0][0] == active[1][0]:
        if len(active) < 3 or active[1][0] == active[2][0]:
            raise CEError(tr("无法确认 CEX 首圈的起点。", "Cannot establish the first CEX cycle."))
        first, second, third = (int(points["clock"][item[1]]) for item in active[:3])
        if second - first < 3 * (third - second) or third <= second:
            raise CEError(tr("CEX 循环前段无法确认为单独沉锂。", "The CEX prefix cannot be confirmed as separate pre-plating."))
        start_idx = 1
    voltage = points["voltage"].astype(float) * (contents[24] / _FULL_SCALE)
    # Empty slots have no clock or measurement bits. A real zero-voltage
    # reading with a recorded clock remains on the curve.
    blank = points.view(np.dtype((np.void, 16))) == np.void(bytes(16))
    voltage[blank] = np.nan
    steps = []
    for pos, (mode, lo, program_step, scale, *recorded_end) in enumerate(active[start_idx:], start_idx):
        following = active[pos + 1][1] if pos + 1 < len(active) else None
        hi = recorded_end[0] if recorded_end else following
        closed = hi is not None
        hi = hi if closed else len(points)
        measured = points["current"][lo:hi][~blank[lo:hi]]
        current = float(np.median(np.abs(measured.astype(float)))) * scale / _FULL_SCALE if scale and len(measured) else None
        steps.append(HalfStep(lo, hi, mode, program_step, current or None, closed))
    return points["clock"].astype(float) * .01, voltage, active[start_idx][1], bool(start_idx), steps


def read_symmetric(source: Path) -> SymmetricTrace:
    if source.suffix.lower() == ".ndax":
        time, voltage, start, preplating, steps = _ndax(source)
    elif source.suffix.lower() == ".cex":
        time, voltage, start, preplating, steps = _cex(source)
    else:
        raise CEError(tr("请选择 NDAX 或 CEX。", "Choose an NDAX or CEX file."))
    selected_time, selected_voltage = time[start:], voltage[start:]
    valid = np.isfinite(selected_time) & np.isfinite(selected_voltage)
    selected_time = selected_time[valid]
    if len(selected_time) < 2:
        raise CEError(tr("有效时间点不足。", "Too few valid points."))
    delta = np.diff(selected_time)
    corrections = int((delta < 0).sum())
    # Preserve measured positive intervals and rejoin overlapping clock segments
    # at their boundary without inventing a wait or discarding voltage readings.
    hours = np.r_[0., np.cumsum(np.maximum(delta, 0))] / 3600
    first = float(selected_time[0])
    voltage_mv = selected_voltage[valid] * 1000
    polarization, skipped = analyze_steps(steps, np.flatnonzero(valid) + start, hours, voltage_mv)
    return SymmetricTrace(source, hours, voltage_mv, (first - float(time[0])) / 3600, preplating,
                          int((~valid).sum()), corrections, polarization, skipped)


def _write_rows(sheet, headers, rows):
    for col, header in enumerate(headers):
        sheet.from_list(col, ["" if row[col] is None else row[col] for row in rows], lname=header)


def _polarization_origin(op, book, traces, template, limits):
    if not any(trace.polarization for trace in traces):
        return
    graph = op.new_graph(lname="Symmetric Cell Polarization", template=str(template))
    graph.name = "SymmetricPolarization"
    graph.activate()
    layer = graph[0]
    legends = []
    plots = 0
    for index, trace in enumerate(traces):
        cycles = trace.polarization
        if not cycles:
            continue
        sheet = book.add_sheet("Polarization" if index == 0 else f"Polarization{index + 1}")
        rows = [(c.number, c.time_h, c.polarization_mv, c.stage, c.current_ma, c.first_mv, c.reverse_mv)
                for c in cycles]
        _write_rows(sheet, ("Cycle", "Time (h)", "Polarization (mV)", "Stage", "Current (mA)",
                            "First half-cycle (mV)", "Reverse half-cycle (mV)"), rows)
        stages, alerts = polarization_results(cycles)
        for name, headers, data in (
            ("Stages", ("Stage", "First cycle", "Last cycle", "Pairs", "Current (mA)", "Mean (mV)", "Median (mV)"), stages),
            ("Alerts", ("Stage", "First cycle", "Time (h)", "Signal", "Reference (mV)", "Polarization (mV)"), alerts),
        ):
            result = book.add_sheet(name if index == 0 else f"{name}{index + 1}")
            _write_rows(result, headers, data)
        plot = layer.add_plot(sheet, colx=0, coly=2, type="l")
        plot.color = symmetric_color(index)
        plots += 1
        set_line_width(layer, plots)
        legends.append((plots, symmetric_sample_name(trace.source)))
        if alerts:
            sheet.from_list(7, [r[1] for r in alerts], lname="Flagged cycle")
            sheet.from_list(8, [r[5] for r in alerts], lname="Flagged polarization (mV)")
            markers = layer.add_plot(sheet, colx=7, coly=8, type="s")
            markers.color = "#a63825"
            markers.symbol_kind = 2
            markers.symbol_size = 9
            plots += 1
    layer.xlim, layer.ylim = symmetric_plot_axes(traces, limits, polarization=True)
    _format_origin_axes(layer, r"\b(Cycle number)", r"\b(Polarization (mV))", legends)


def _format_origin_axes(layer, xlabel, ylabel, legends):
    from cycle_profiles_origin import _safe_label

    set_frame_width(layer)
    layer.lt_exec("page.width=8976; page.height=4724; "
                  "layer.unit=1; layer.left=12.82; layer.top=12.09; "
                  "layer.width=78.95; layer.height=74.81;")
    for name, title in (("XB", xlabel), ("YL", ylabel)):
        label = layer.label(name)
        label.text = title
        label.set_float("fsize", 35)
        layer.lt_exec(f"{name}.font=font(Times New Roman); {name}.show=1;")
    for axis in ("x", "y", "x2", "y2"):
        layer.lt_exec(f"layer.{axis}.label.font=font(Times New Roman); "
                      f"layer.{axis}.label.pt=25; layer.{axis}.label.bold=1;")
    for name in ("Text", "Text1"):
        label = layer.label(name)
        if label:
            label.remove()
    legend = layer.label("Legend")
    if legend:
        if len(legends) < 2:
            legend.remove()
        else:
            legend.text = "\r\n".join(rf"\l({index})\b( {_safe_label(name)})" for index, name in legends)
            legend.set_float("fsize", 25)
            xmin, xmax, _ = layer.xlim
            ymin, ymax, _ = layer.ylim
            layer.lt_exec(f"Legend.font=font(Times New Roman); "
                          f"Legend.x={xmax - .025 * (xmax - xmin)}-Legend.dx/2; "
                          f"Legend.y={ymax - .04 * (ymax - ymin)}-Legend.dy/2;")


def export_symmetric(destination: Path, trace: SymmetricTrace | tuple[SymmetricTrace, ...], limits=None, *, rate_performance=False,
                     polarization_limits=None, overwrite=False):
    import originpro as op
    from aurbach_ce import _render_thesis_preview
    from cycle_profiles_origin import DEFAULT_TEMPLATE

    traces = (trace,) if isinstance(trace, SymmetricTrace) else tuple(trace)
    if not traces:
        raise CEError(tr("没有可导出的曲线。", "No curves to export."))
    project = destination.resolve()
    png = project.with_suffix(".png")
    if project.suffix.lower() != ".opju" or not project.parent.is_dir() or (not overwrite and (project.exists() or png.exists())):
        raise CEError(tr("请选择新的 OPJU 文件名。", "Choose a new OPJU filename."))
    with TemporaryDirectory(prefix=".symmetric-", dir=project.parent) as temp:
        staged_project = Path(temp) / project.name
        staged_png = Path(temp) / png.name
        staged_svg = staged_png.with_suffix(".svg")
        with origin_session(op, CEError):
            op.new()
            name = "Li-Li Rate Performance" if rate_performance else "Li-Li Cycling"
            sheet = op.new_sheet("w", lname=name)
            book = sheet.get_book()
            audit = book.add_sheet("Audit")
            audit.from_list(0, ["Source", "Removed prefix (h)", "Pre-plating removed", "Missing rows omitted",
                                "Overlapping clock boundaries", "Time basis", "Skipped pairs",
                                "Polarization method", "Alert rule"])
            graph = op.new_graph(lname=name, template=str(DEFAULT_TEMPLATE))
            graph.name = "SymmetricRate" if rate_performance else "SymmetricCycling"
            graph.activate()
            layer = graph[0]
            legends = []
            for index, item in enumerate(traces):
                sample = symmetric_sample_name(item.source)
                data = sheet if index == 0 else book.add_sheet(f"Trace{index + 1}")
                data.from_list(0, item.time_h.tolist(), lname="Time", units="h", axis="X")
                data.from_list(1, item.voltage_mv.tolist(), lname=sample, units="mV", axis="Y")
                basis = "Accumulated NDAX step timers" if item.source.suffix.lower() == ".ndax" else "LAND CEX elapsed clock"
                audit.from_list(index + 1, [str(item.source), item.removed_hours, str(item.removed_preplating),
                                            item.omitted_rows, item.clock_corrections, basis, item.skipped_cycles,
                                            "Half of absolute difference of the two central-50%-time voltage medians",
                                            "First 3 consecutive cycles <=25% or >=200% of first 5 valid consecutive cycles per stage. Reference >=1 mV. Screening only."],
                                lname=sample)
                plot = layer.add_plot(data, colx=0, coly=1, type="l")
                plot.color = symmetric_color(index)
                set_line_width(layer, index + 1)
                legends.append((index + 1, sample))
            layer.xlim, layer.ylim = symmetric_plot_axes(traces, limits)
            _format_origin_axes(layer, r"\b(Time (h))", r"\b(Voltage (mV))", legends)
            _polarization_origin(op, book, traces, DEFAULT_TEMPLATE, polarization_limits)
            graph.activate()
            if not op.save(str(staged_project)) or not graph.save_fig(str(staged_svg), width=1600):
                raise CEError(tr("Origin 导出失败。", "Origin export failed."))
        _render_thesis_preview(staged_svg, staged_png)
        publish_origin_pair(staged_project, staged_png, project, png, overwrite=overwrite)
    return project, png
