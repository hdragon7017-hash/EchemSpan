"""Editable Origin export for selected long-cycle voltage–capacity profiles."""
from __future__ import annotations

import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from i18n import tr
from origin_output import origin_session, publish_origin_pair
from origin_plot_style import set_frame_width, set_line_width
from half_cell_overpotential import DIP_WINDOW_END, METHOD_REFERENCE, MIN_DIP_MV, PLATEAU_WINDOW
from plot_limits import apply_origin_limits

if TYPE_CHECKING:
    from cycle_profiles import ProfileAnalysis


DEFAULT_TEMPLATE = Path(__file__).resolve().parent / "templates" / "CycleProfiles.otpu"
_COLORS = ("#97b4cd", "#8b0800", "#e51800", "#ff3e1c", "#ff5b00", "#ff9000")


class CycleProfileExportError(ValueError):
    """An export problem suitable for presentation in the workspace."""


def profile_color(index: int) -> str:
    """Return the cycle color shared by the workspace and Origin plots."""
    if type(index) is not int or index < 0:
        raise ValueError("index must be a nonnegative integer")
    return _COLORS[index % len(_COLORS)]


def cycle_label(number: int) -> str:
    """Format a formal cycle as an English ordinal."""
    if type(number) is not int or number < 1:
        raise ValueError("cycle number must be a positive integer")
    suffix = "th" if 10 <= number % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _points(branch, area: float) -> tuple[list[float], list[float], list[float]]:
    """Return physical and areal capacities and voltages, without joining branches."""
    raw = list(branch.capacity_mah)
    normalized = list(branch.areal_capacity(area))
    voltage = list(branch.voltage_v)
    if not raw or len(raw) != len(normalized) or len(raw) != len(voltage):
        raise CycleProfileExportError(tr("曲线容量与电压数据长度不一致或为空。",
                                         "Profile capacity and voltage arrays are empty or have different lengths."))
    try:
        raw = [float(value) for value in raw]
        normalized = [float(value) for value in normalized]
        voltage = [float(value) for value in voltage]
    except (TypeError, ValueError) as exc:
        raise CycleProfileExportError(tr("曲线数据必须为数值。", "Profile data must be numeric.")) from exc
    if any(not math.isfinite(value) for values in (raw, normalized, voltage) for value in values):
        raise CycleProfileExportError(tr("曲线数据包含非有限数值。", "Profile data contains non-finite values."))
    return raw, normalized, voltage


def _validate(result: ProfileAnalysis) -> None:
    area = result.area_cm2
    if not math.isfinite(area) or area <= 0:
        raise CycleProfileExportError(tr("电极面积必须为正的有限数值。", "Electrode area must be positive and finite."))
    if not result.curves:
        raise CycleProfileExportError(tr("没有可绘制的循环曲线。", "There are no cycle profiles to plot."))
    seen = set()
    for cycle in result.curves:
        if type(cycle.cycle_number) is not int or cycle.cycle_number < 1 or cycle.cycle_number in seen:
            raise CycleProfileExportError(tr("正式循环号必须是互不重复的正整数。",
                                             "Formal cycle numbers must be distinct positive integers."))
        seen.add(cycle.cycle_number)
        _points(cycle.plating, area)
        _points(cycle.stripping, area)


def _write_curve_sheet(book, result: ProfileAnalysis):
    sheet = book[0]
    sheet.name = "Profiles"
    for index, cycle in enumerate(result.curves):
        for side, (branch_name, branch) in enumerate((
            ("Plating", cycle.plating), ("Stripping", cycle.stripping),
        )):
            _, capacity, voltage = _points(branch, result.area_cm2)
            offset = index * 4 + side * 2
            label = f"{cycle_label(cycle.cycle_number)} {branch_name}"
            sheet.from_list(offset, capacity, lname=f"{label} capacity", units="mAh/cm²", axis="X")
            sheet.from_list(offset + 1, voltage, lname=f"{label} voltage", units="V", axis="Y")
    return sheet


def _write_audit(book, result: ProfileAnalysis, sample: str) -> None:
    rows = []
    for cycle in result.curves:
        for branch_name, branch in (("Plating", cycle.plating), ("Stripping", cycle.stripping)):
            raw, normalized, voltage = _points(branch, result.area_cm2)
            for index, (value, areal, potential) in enumerate(zip(raw, normalized, voltage), 1):
                rows.append((cycle.cycle_number, cycle.instrument_cycle, branch_name, branch.step_number,
                             index, value, areal, potential, cycle.ce_percent, cycle.issue))
    sheet = book.add_sheet("BranchData")
    names = ("Formal cycle", "Instrument cycle", "Branch", "Instrument step", "Point",
             "Capacity", "Areal capacity", "Voltage", "CE", "Issue")
    units = ("cycle", "cycle", "", "", "", "mAh", "mAh/cm²", "V", "%", "")
    for column, (name, unit) in enumerate(zip(names, units)):
        sheet.from_list(column, [row[column] if row[column] is not None else "" for row in rows],
                        lname=name, units=unit)

    info = book.add_sheet("Metadata")
    parameters = (
        ("Sample", sample, ""),
        ("Source file", str(result.source), ""),
        ("Electrode diameter", result.diameter_mm, "mm"),
        ("Electrode area", result.area_cm2, "cm²"),
        ("Activation cycles", result.activation_count, "cycles"),
        ("Decline onset", result.onset if result.onset is not None else "", "cycle"),
        ("Display endpoint", result.endpoint, "cycle"),
        ("Current density", result.current_density if result.current_density is not None else "", "mA/cm²"),
        ("Capacity density", result.capacity_density if result.capacity_density is not None else "", "mAh/cm²"),
        ("Selected formal cycles", ", ".join(str(cycle.cycle_number) for cycle in result.curves), "cycles"),
        ("Selected instrument cycles", ", ".join(str(cycle.instrument_cycle) for cycle in result.curves), "cycles"),
    )
    for index, title in enumerate(("Parameter", "Value", "Unit")):
        info.from_list(index, [row[index] for row in parameters], lname=title)


def _write_overpotentials(book, result):
    if not result.overpotentials:
        return
    sheet = book.add_sheet("Overpotentials")
    rows = [(("Activation" if r.activation else "Formal"), r.formal_cycle, r.instrument_cycle,
             r.plating_mv, r.stripping_mv, r.nucleation_mv, r.dip_mv, r.dip_capacity, r.issue)
            for r in result.overpotentials]
    names = ("Phase", "Cycle", "Instrument cycle", "Plating plateau", "Stripping plateau",
             "Nucleation overpotential", "Nucleation dip", "Dip areal capacity", "Status")
    units = ("", "", "", "mV", "mV", "mV", "mV", "mAh/cm²", "")
    for i, (name, unit) in enumerate(zip(names, units)):
        sheet.from_list(i, [row[i] if row[i] is not None else "" for row in rows], lname=name, units=unit)
    method = book.add_sheet("OverpotentialMethod")
    method.from_list(0, [
        f"Plateau: median signed voltage, {PLATEAU_WINDOW[0]:.0%}–{PLATEAU_WINDOW[1]:.0%} of each branch's capacity.",
        f"Nucleation: plating plateau minus a resolved dip in the first {DIP_WINDOW_END:.0%} of plating capacity.",
        f"Minimum prominence and plateau-to-dip difference: {MIN_DIP_MV:g} mV.",
        "Unresolved quantities are blank. The exported table covers the browsed range plus activation.",
        METHOD_REFERENCE,
    ], lname="Extraction method")


def _safe_label(text: str) -> str:
    table = str.maketrans({"\\": "＼", "(": "（", ")": "）", "%": "％", "$": "＄", "\r": " ", "\n": " "})
    return " ".join(text.split()).translate(table)


def _set_graph_labels(layer, result: ProfileAnalysis, sample: str) -> None:
    for name, text in (
        ("XB", r"\b(Areal capacity (mAh cm\+(-2)))"),
        ("YL", r"\b(Voltage (V))"),
        ("Legend", "\r\n".join(
            rf"\l({2 * index + 1})\b( {cycle_label(cycle.cycle_number)})"
            for index, cycle in enumerate(result.curves)
        )),
        ("Text1", rf"\b({_safe_label(sample)})"),
    ):
        label = layer.label(name)
        if label:
            label.text = text
    conditions = []
    if result.current_density is not None:
        conditions.append(rf"\b({result.current_density:.3g} mA cm\+(-2))")
    if result.capacity_density is not None:
        conditions.append(rf"\b({result.capacity_density:.3g} mAh cm\+(-2))")
    note = layer.label("Text")
    if note:
        if conditions:
            note.text = "\r\n".join(conditions)
        else:
            note.remove()


def _set_limits(layer, result: ProfileAnalysis) -> None:
    from tafel_origin_export import _axis_limits

    pairs = [_points(branch, result.area_cm2)
             for cycle in result.curves for branch in (cycle.plating, cycle.stripping)]
    capacities = [point for _, values, _ in pairs for point in values]
    voltages = [point for _, _, values in pairs for point in values]
    x_min, x_max = min(capacities), max(capacities)
    # Retain the reference 0.5 mAh cm⁻² frame and use the same half-tick
    # margin for other test capacities.
    if x_min >= -.05 and .25 <= x_max <= .53:
        layer.xlim = (-.05, .55, .1)
    else:
        _, _, x_step = _axis_limits(0, max(x_max, .1), divisions=6)
        x_low = min(-x_step / 2, x_min - .05 * x_step)
        x_high = (math.ceil(x_max / x_step - .4) + .5) * x_step
        layer.xlim = (x_low, x_high, x_step)
    y_low = min(-.1, math.floor(min(voltages) / .02) * .02)
    y_high = max(1., math.ceil(max(voltages) / .02) * .02)
    if y_high - y_low <= 1.5:
        layer.ylim = (y_low, y_high, .2)
    else:
        layer.ylim = _axis_limits(y_low, y_high, divisions=6)


def _write_origin(project: Path, preview: Path, result: ProfileAnalysis, sample: str, limits=None) -> None:
    import originpro as op
    from aurbach_ce import _render_thesis_preview

    native = preview.with_suffix(".svg")
    with origin_session(op, CycleProfileExportError):
        op.new()
        sheet = op.new_sheet("w", lname="Cycle Profiles")
        book = sheet.get_book()
        book.name = "ProfileData"
        sheet = _write_curve_sheet(book, result)
        _write_audit(book, result, sample)
        _write_overpotentials(book, result)
        graph = op.new_graph(lname="Voltage-Capacity Profiles", template=str(DEFAULT_TEMPLATE))
        if not graph or len(graph) != 1:
            raise CycleProfileExportError(tr("Origin 模板必须是单图层二维图。",
                                             "The Origin template must be a single-layer 2D graph."))
        graph.name = "CycleProfiles"
        layer = graph[0]
        if layer.plot_list():
            raise CycleProfileExportError(tr("Origin 模板不能包含已有数据绑定。",
                                             "The Origin template must not contain data bindings."))
        for index, cycle in enumerate(result.curves):
            for side in range(2):
                plot = layer.add_plot(sheet, colx=index * 4 + side * 2,
                                      coly=index * 4 + side * 2 + 1, type="l")
                if not plot:
                    raise CycleProfileExportError(tr("Origin 无法添加第 {cycle} 圈曲线。",
                                                     "Origin could not add the profile for cycle {cycle}.")
                                                  .format(cycle=cycle.cycle_number))
                plot.color = profile_color(index)
                plot_number = index * 2 + side + 1
                set_line_width(layer, plot_number)
        graph.activate()
        set_frame_width(layer)
        _set_limits(layer, result)
        apply_origin_limits(layer, limits)
        _set_graph_labels(layer, result, sample)
        for name in ("XB", "YL", "Legend", "Text", "Text1"):
            if layer.label(name):
                layer.lt_exec(f"{name}.font=font(Times New Roman);")
        for axis in ("x", "y", "x2", "y2"):
            layer.lt_exec(f"layer.{axis}.label.font=font(Times New Roman);")
        if not op.save(str(project)) or not project.is_file():
            raise CycleProfileExportError(tr("Origin 保存 OPJU 失败。", "Origin could not save the OPJU project."))
        # Origin can retain a pending automatic legend entry from the last
        # added branch in its first rendering. Reopen the saved graph so the
        # preview is rendered from the persisted, explicitly edited legend.
        if not op.open(str(project), readonly=True):
            raise CycleProfileExportError(tr("Origin 无法重开已保存的工程。",
                                             "Origin could not reopen the saved project."))
        graph = op.find_graph("CycleProfiles")
        if not graph:
            raise CycleProfileExportError(tr("已保存的工程缺少循环曲线图。",
                                             "The saved project is missing the cycle profile graph."))
        graph.activate()
        if not graph.save_fig(str(native), width=1600) or not native.is_file():
            raise CycleProfileExportError(tr("Origin 导出预览失败。", "Origin could not export the preview."))
    _render_thesis_preview(native, preview)


def export_cycle_profiles(
    destination: Path, result: ProfileAnalysis, *, sample_name: str | None = None, limits=None, overwrite=False,
) -> tuple[Path, Path]:
    """Save a self-contained editable Origin project and a same-name PNG preview."""
    project = Path(destination).resolve()
    preview = project.with_suffix(".png")
    if project.suffix.lower() != ".opju" or not project.parent.is_dir():
        raise CycleProfileExportError(tr("请选择存在的导出目录及 .opju 文件名。",
                                         "Choose an existing output folder and an .opju filename."))
    if not overwrite and (project.exists() or preview.exists()):
        raise CycleProfileExportError(tr("同名 OPJU 或 PNG 已存在，请选择新的文件名。",
                                         "An OPJU or PNG with this name already exists. Choose a new filename."))
    if not DEFAULT_TEMPLATE.is_file():
        raise CycleProfileExportError(tr("缺少内置的 Origin 循环曲线模板。",
                                         "The built-in Origin cycle profile template is missing."))
    _validate(result)
    sample = result.source.stem if sample_name is None else sample_name.strip()
    if not sample:
        raise CycleProfileExportError(tr("样品名称不能为空。", "The sample name cannot be empty."))
    try:
        with TemporaryDirectory(prefix=".cycle-profiles-", dir=project.parent) as staging:
            native_project = Path(staging) / project.name
            native_preview = Path(staging) / preview.name
            _write_origin(native_project, native_preview, result, sample, **({"limits": limits} if limits else {}))
            publish_origin_pair(native_project, native_preview, project, preview, overwrite=overwrite)
    except CycleProfileExportError:
        raise
    except Exception as exc:
        raise CycleProfileExportError(tr("Origin 导出失败：{error}", "Origin export failed: {error}").format(error=exc)) from exc
    return project, preview
