"""Export the analyzer's current fit to a native, editable Origin project."""
from __future__ import annotations

from i18n import tr

import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

if TYPE_CHECKING:
    from tafel_analyzer import LinearFit, ParsedData, TafelResult


class OriginExportError(ValueError):
    """An Origin export error that can be shown in the application."""


_TEMPLATE = Path(__file__).resolve().parent / "templates" / "TafelOrigin.opju"
_THESIS_STYLE = _TEMPLATE.with_name("ThesisTafelStyle.json")
ORIGIN_EXPORT_LOCK = Lock()


def _fit_segments(
    fit: LinearFit, intersection: float,
) -> tuple[list[float], list[float], list[float], list[float]]:
    """Keep the regression range distinct from the part extrapolated to the intersection."""
    x = [fit.potential_low_v, fit.potential_high_v]
    y = [fit.slope * value + fit.intercept for value in x]
    nearest = min(max(intersection, x[0]), x[1])
    if intersection == nearest:
        return x, y, [], []
    line_x = sorted((nearest, intersection))
    return x, y, line_x, [fit.slope * value + fit.intercept for value in line_x]


def _axis_limits(
    low: float, high: float, original: tuple[float, float, float] | None = None,
    *, divisions: int = 5,
) -> tuple[float, float, float]:
    if original is not None and original[0] <= low < high <= original[1]:
        return original
    ideal = (high - low) / divisions
    power = 10 ** math.floor(math.log10(ideal))
    step = next(value * power for value in (1, 2, 2.5, 5, 10) if value * power >= ideal)
    return math.floor(low / step) * step, math.ceil(high / step) * step, step


def _set_curves(sheet, data: ParsedData, result: TafelResult, sample: str):
    cross = result.equilibrium_potential_v
    cathode_x, cathode_y, cathode_extra_x, cathode_extra_y = _fit_segments(result.cathodic, cross)
    anode_x, anode_y, anode_extra_x, anode_extra_y = _fit_segments(result.anodic, cross)
    sheet.from_list(0, data.potentials_v.tolist(), "Potential", "V", axis="X")
    sheet.from_list(1, result.log_current_density.tolist(), "log10(|j| / (mA cm^-2))", comments=sample, axis="Y")
    sheet.from_list(2, cathode_x, "Cathodic line potential", "V", axis="X")
    sheet.from_list(3, cathode_y, "Cathodic fit", axis="Y")
    sheet.from_list(4, anode_x, "Anodic line potential", "V", axis="X")
    sheet.from_list(5, anode_y, "Anodic fit", axis="Y")
    sheet.from_list(6, data.currents_a.tolist(), "Measured current", "A", axis="N")
    sheet.from_list(7, [cross], "Intersection potential", "V", axis="X")
    sheet.from_list(8, [result.log_j0], "Intersection log current density", axis="Y")
    for col, name, x, y in (
        (9, "Cathodic", cathode_extra_x, cathode_extra_y),
        (11, "Anodic", anode_extra_x, anode_extra_y),
    ):
        # Clear both template points when this branch already contains the intersection.
        sheet.from_list(col, x or [math.nan, math.nan], f"{name} extrapolation potential", "V", axis="X")
        sheet.from_list(col + 1, y or [math.nan, math.nan], f"{name} extrapolation", axis="Y")
    fit_x = cathode_x + anode_x + [cross]
    fit_y = cathode_y + anode_y + [result.log_j0]
    return fit_x, fit_y


def _write_results(sheet, data: ParsedData, result: TafelResult, area_cm2: float) -> None:
    summary = [
        ("Source file", data.source_name, ""),
        ("Electrode area", area_cm2, "cm^2"),
        ("Corrosion potential", result.equilibrium_potential_v, "V"),
        ("Corrosion current density", result.j0_ma_cm2, "mA/cm^2"),
        ("log10(|j_corr| / (mA cm^-2))", result.log_j0, ""),
        ("Accepted data points", len(data.potentials_v), ""),
    ]
    for branch, fit in (("Cathodic", result.cathodic), ("Anodic", result.anodic)):
        summary += [
            (f"{branch} range start", fit.potential_low_v, "V"),
            (f"{branch} range end", fit.potential_high_v, "V"),
            (f"{branch} slope", fit.slope, "decade/V"),
            (f"{branch} intercept", fit.intercept, ""),
            (f"{branch} R squared", fit.r_squared, ""),
            (f"{branch} point count", fit.count, ""),
        ]
    fields, values, units = zip(*summary)
    sheet.from_list(0, list(fields), "Parameter", axis="N")
    sheet.from_list(1, list(values), "Value", axis="N")
    sheet.from_list(2, list(units), "Unit", axis="N")


def _weighted(text: str, bold: bool) -> str:
    if text.startswith(r"\b(") and text.endswith(")"):
        text = text[3:-1]
    return rf"\b({text})" if bold else text


def _apply_thesis_style(layer, style: dict, *, measured: bool) -> None:
    axis, typography, widths = style["axis"], style["text"], style["line_width_pt"]
    layout = style["layout"]
    frame = layout["plot_frame_percent_of_page"].copy()
    if not measured:
        gutter = layout["fit_tick_gutter_percent_of_page"]
        frame["left"] += gutter
        frame["width"] -= gutter
    font = style["font_family"]
    layer.lt_exec("layer.unit=1;" + "".join(f"layer.{key}={value};" for key, value in frame.items()))
    for name in ("x", "y", "x2", "y2"):
        prefix = f"layer.{name}"
        layer.lt_exec(
            f"{prefix}.thickness={axis['frame_width_pt']}; "
            f"{prefix}.minorTicks={axis['minor_ticks_per_major_interval']}; "
            f"{prefix}.label.font=font({font});"
        )
    tick = typography["tick_label"]
    for name in ("x", "y"):
        prefix = f"layer.{name}"
        layer.lt_exec(
            f"{prefix}.ticklength={axis['tick_length_pt']}; "
            f"{prefix}.tickthickness={axis['frame_width_pt']}; "
            f"{prefix}.mtickthickness={axis['frame_width_pt']}; "
            f"{prefix}.label.pt={tick['size_pt']}; {prefix}.label.bold={int(tick['bold'])};"
        )
    layer.lt_exec("layer.x2.showopposite=1; layer.y2.showopposite=1;")

    placement = layout["axis_title_center_fraction_from_lower_left_of_plot"]
    x_low, x_high, _ = layer.xlim
    y_low, y_high, _ = layer.ylim
    title = typography["axis_title"]
    for name in ("XB", "YL"):
        label = layer.label(name)
        layer.lt_exec(f"{name}.font=font({font});")
        label.set_float("fsize", title["size_pt"])
        text = _weighted(label.text, title["bold"])
        if text != label.text:
            label.text = text
    x_title = layer.label("XB")
    x_fraction, y_fraction = placement["x_title"]
    for coordinate, fraction, low, high in (
        ("x", x_fraction, x_low, x_high),
        ("y", y_fraction, y_low, y_high),
    ):
        position = low + fraction * (high - low)
        if abs(x_title.get_float(coordinate) - position) > 0.0003 * (high - low):
            x_title.set_float(coordinate, position)

    for index in ((1,) if measured else (1, 2, 3, 4)):
        width = widths["measured_curve" if measured else "fit_and_extrapolation"]
        layer.lt_exec(f"range styledPlot = !{index}; set styledPlot -w {round(width * 500)};")


def _prepare_measured(
    layer, data: ParsedData, result: TafelResult, sample: str, style: dict,
) -> None:
    label_chars = str.maketrans({"\\": "＼", "(": "（", ")": "）", "%": "％", "$": "＄"})
    short_sample = " ".join(sample.split()).translate(label_chars)
    if len(short_sample) > 16:
        short_sample = short_sample[:15] + "…"
    note = style["text"]["legend_and_annotation"]
    legend = layer.label("Legend")
    layer.lt_exec(f"Legend.font=font({style['font_family']});")
    legend.set_float("fsize", note["size_pt"])
    legend.text = r"\l(1)" + _weighted(f" {short_sample}", note["bold"])

    x_low, x_high, _ = layer.xlim
    data_low, data_high = sorted((float(data.potentials_v[0]), float(data.potentials_v[-1])))
    if data_low > x_low or data_high < x_high or not x_low < result.equilibrium_potential_v < x_high:
        layer.xlim = _axis_limits(data_low, data_high)
        x_low, x_high, _ = layer.xlim
    in_view = (data.potentials_v >= x_low) & (data.potentials_v <= x_high)
    displayed = result.log_current_density[in_view]
    layer.ylim = _axis_limits(float(displayed.min()), float(displayed.max()), layer.ylim)


def _fit_observations(potentials: np.ndarray, result: TafelResult):
    """Read exactly the measured rows used by each regression, including both endpoints."""
    observations = []
    for name, branch in (("Cathodic", result.cathodic), ("Anodic", result.anodic)):
        selected = (potentials >= branch.potential_low_v) & (potentials <= branch.potential_high_v)
        if np.count_nonzero(selected) != branch.count:
            raise OriginExportError(tr("{name} 的实测选区与拟合点数不一致。", "{name} has inconsistent measured and fitted point counts.").format(name=name))
        observations.append((name, potentials[selected], result.log_current_density[selected]))
    return observations


def _add_fit_observations(layer, book, observations, style: dict) -> None:
    sheet = book.add_sheet("FitObservations", active=False)
    sheet.cols = 4
    first_plot = len(layer.plot_list()) + 1
    appearance = style["fit_observations"]
    line_width = round(style["line_width_pt"]["measured_curve"] * 500)
    symbol_every = appearance["symbol_every"]
    for index, (name, x, y) in enumerate(observations):
        column = 2 * index
        sheet.from_list(column, x.tolist(), f"{name} selected potential", "V", axis="X")
        sheet.from_list(column + 1, y.tolist(), f"{name} measured log current density", axis="Y")
        plot = layer.add_plot(sheet, colx=column, coly=column + 1, type="y")
        plot.color = appearance["color"]
        plot.symbol_kind = 2
        plot.symbol_interior = 2
        plot.symbol_size = appearance["marker_size_pt"]
        layer.lt_exec(
            f"range observedFit = !{first_plot + index}; set observedFit -l 1; "
            f"set observedFit -d 0; set observedFit -w {line_width}; "
            f"set observedFit -skip {symbol_every};"
        )

    automatic_legend = layer.label("Legend")
    if automatic_legend is not None:
        automatic_legend.remove()
    layer.lt_exec("label -n MeasuredKey Measured;")
    key = layer.label("MeasuredKey")
    note = style["text"]["legend_and_annotation"]
    key.text = rf"\l({first_plot})" + _weighted(" Measured", note["bold"])
    layer.lt_exec(
        f"MeasuredKey.font=font({style['font_family']}); "
        f"MeasuredKey.fsize={note['size_pt']}; MeasuredKey.background=0;"
    )
    x_low, x_high, _ = layer.xlim
    y_low, y_high, _ = layer.ylim
    key.set_int("attach", 2)
    key.set_float("x", (x_low + x_high) / 2)
    key.set_float("y", y_high - 0.065 * (y_high - y_low))


def _prepare_fit(layer, result: TafelResult, fit_x: list[float], fit_y: list[float], style: dict) -> None:
    x_pad = (max(fit_x) - min(fit_x)) * 0.07
    y_span = max(fit_y) - min(fit_y)
    layer.xlim = _axis_limits(min(fit_x) - x_pad, max(fit_x) + x_pad, divisions=6)
    layer.ylim = _axis_limits(min(fit_y) - 0.46 * y_span, max(fit_y) + 0.20 * y_span, divisions=6)
    x_low, x_high, _ = layer.xlim
    y_low, y_high, _ = layer.ylim
    width, height = x_high - x_low, y_high - y_low
    note = style["text"]["legend_and_annotation"]
    bold = note["bold"]
    for name in ("Cathodic", "Anodic", "Text"):
        layer.lt_exec(f"{name}.font=font({style['font_family']}); {name}.fsize={note['size_pt']};")

    for name, fit in (("Cathodic", result.cathodic), ("Anodic", result.anodic)):
        label = layer.label(name)
        start, end = fit.potential_low_v, fit.potential_high_v
        label.text = _weighted(label.text, bold)
        half_width = label.get_float("dx") / 2 + 0.025 * width
        center = min(max((start + end) / 2, x_low + half_width), x_high - half_width)
        upper = max(fit.slope * start + fit.intercept, fit.slope * end + fit.intercept)
        label.set_int("attach", 2)
        label.set_float("x", center)
        label.set_float("y", min(upper + 0.065 * height, y_high - 0.035 * height))

    cross_x, cross_y = result.equilibrium_potential_v, result.log_j0
    right = cross_x < x_low + 0.6 * width
    note_x = x_low + (0.61 if right else 0.06) * width
    note_y = y_low + 0.22 * height
    potential = f"{result.equilibrium_potential_v:.3g}".replace("-", "−")
    annotation = layer.label("Text")
    annotation.text = "\r\n".join(
        _weighted(text, bold) for text in (
            rf"\i(i)\-(corr) = {result.j0_ma_cm2:.3g} mA cm\+(-2)",
            rf"\i(E)\-(corr) = {potential} V",
        )
    )
    note_width = annotation.get_float("dx")
    note_x = min(note_x, x_high - note_width - 0.03 * width)
    annotation.set_float("x1", note_x)
    annotation.set_float("y1", note_y)
    end_x = note_x - 0.018 * width if right else note_x + annotation.get_float("dx") + 0.018 * width
    direction = 1 if right else -1
    leader = layer.add_line(
        cross_x + direction * 0.009 * width, cross_y - 0.012 * height,
        end_x, note_y - 0.034 * height,
    )
    leader.width = style["line_width_pt"]["intersection_leader"]
    leader.color = "#7D8387"


def _render_native(
    op, data: ParsedData, result: TafelResult, area_cm2: float, sample: str,
    project_path: Path, panels: tuple[Path, Path],
) -> None:
    style = json.loads(_THESIS_STYLE.read_text(encoding="utf-8-sig"))
    op.set_show(False)
    if not op.open(str(_TEMPLATE), readonly=True):
        raise OriginExportError(tr('Origin 无法打开内置 Tafel 图形模板。', 'Origin cannot open the built-in Tafel graph template.'))

    sheet = op.find_sheet("w", "[Data]Curve")
    measured = op.find_graph("TafelMeasured")
    fit = op.find_graph("TafelFit")
    fit_x, fit_y = _set_curves(sheet, data, result, sample)
    _write_results(sheet.get_book().add_sheet("Results"), data, result, area_cm2)

    for graph, plot_count in ((measured, 1), (fit, 5)):
        graph.activate()
        layer = graph[0]
        for index in range(1, plot_count + 1):
            # Let each plot follow the full column length after replacing template data.
            layer.lt_exec(f"range tafelPlot = !{index}; set tafelPlot -e;")
    # Bind title anchors on the shared reference scales before adapting either graph's limits.
    for graph, is_measured in ((measured, True), (fit, False)):
        graph.activate()
        _apply_thesis_style(graph[0], style, measured=is_measured)
    measured.activate()
    _prepare_measured(measured[0], data, result, sample, style)
    fit.activate()
    observations = _fit_observations(data.potentials_v, result)
    observed_y = [value for _, _, y in observations for value in (float(y.min()), float(y.max()))]
    _prepare_fit(fit[0], result, fit_x, fit_y + observed_y, style)
    _add_fit_observations(fit[0], sheet.get_book(), observations, style)

    # Keep the vertical title in the reference page position while reserving space for decimal ticks.
    layout = style["layout"]
    width = layout["plot_frame_percent_of_page"]["width"]
    offset = layout["origin_y_title_offset_percent_of_reference_plot_width"]
    gutter = layout["fit_tick_gutter_percent_of_page"]
    measured[0].lt_exec(f"page.ytitle={offset};")
    fit[0].lt_exec(f"page.ytitle={(width * offset + 100 * gutter) / (width - gutter)};")

    if not op.save(str(project_path)) or not project_path.is_file():
        raise OriginExportError(tr('Origin 保存 OPJU 工程失败。', 'Origin could not save the OPJU project.'))
    for graph_name, panel in zip(("TafelMeasured", "TafelFit"), panels):
        graph = op.find_graph(graph_name)
        if not graph.save_fig(str(panel), width=1400) or not panel.is_file():
            raise OriginExportError(tr('Origin 图形预览导出失败。', 'Origin could not export the graph preview.'))


def _combine_panels(panels: tuple[Path, Path], preview: Path) -> None:
    with Image.open(panels[0]) as measured, Image.open(panels[1]) as fitted:
        images = (measured.convert("RGBA"), fitted.convert("RGBA"))
    width = sum(image.width for image in images)
    height = max(image.height for image in images)
    combined = Image.new("RGB", (width, height), "white")
    for x, image in zip((0, images[0].width), images):
        combined.paste(image, (x, 0), mask=image.getchannel("A"))
    combined.save(preview)


def export_origin_project(
    destination: Path, data: ParsedData, result: TafelResult, *,
    area_cm2: float = 1.0, sample_name: str | None = None,
) -> tuple[Path, Path]:
    """Write an OPJU and its native graph preview without replacing existing files."""
    project = Path(destination).resolve()
    if project.suffix.lower() != ".opju" or not project.parent.is_dir():
        raise OriginExportError(tr('请选择有效的 .opju 文件名和存在的导出目录。', 'Choose a valid .opju filename and an existing export folder.'))
    preview = project.with_suffix(".png")
    if project.exists() or preview.exists():
        raise OriginExportError(tr('同名 OPJU 或 PNG 已存在，请选择新的文件名。', 'An OPJU or PNG with this name already exists. Choose another filename.'))
    if not _TEMPLATE.is_file() or not _THESIS_STYLE.is_file():
        raise OriginExportError(tr('缺少内置的 Origin 图形模板或论文绘图样式。', 'The built-in Origin graph template or thesis style is missing.'))
    try:
        import originpro as op
    except ImportError as exc:
        raise OriginExportError(tr('Origin 导出组件无法加载，请检查分析器安装。', 'Cannot load the Origin export component. Check the installation.')) from exc
    if not op.oext:
        raise OriginExportError(tr('请通过 Tafel 分析器在独立的 Origin 会话中导出。', 'Export through the analyzer in a separate Origin session.'))

    sample = (sample_name or Path(data.source_name).stem).strip() or "Sample"
    try:
        with TemporaryDirectory(prefix=".tafel-", dir=project.parent) as staging:
            native_project = Path(staging) / project.name
            panels = (Path(staging) / "measured.png", Path(staging) / "fitted.png")
            native_preview = Path(staging) / "preview.png"
            with ORIGIN_EXPORT_LOCK:
                try:
                    _render_native(op, data, result, area_cm2, sample, native_project, panels)
                finally:
                    op.exit()

            _combine_panels(panels, native_preview)
            native_preview.rename(preview)
            try:
                native_project.rename(project)
            except OSError:
                preview.unlink()
                raise
    except OriginExportError:
        raise
    except Exception as exc:
        raise OriginExportError(tr("Origin 导出失败，请确认本机 Origin 可以正常启动。\n{error}", "Origin export failed. Check that Origin can start.\n{error}").format(error=exc)) from exc
    return project, preview
