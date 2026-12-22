"""Read Neware Li|Cu Aurbach tests and export an editable Origin voltage trace."""

from __future__ import annotations

from i18n import tr
from ndax_program import read_ndax_step_xml
from origin_output import origin_session, publish_origin_pair
from origin_plot_style import set_frame_width, set_line_width
from plot_limits import apply_origin_limits

from argparse import ArgumentParser
from dataclasses import dataclass
from math import ceil, floor, isclose, isfinite, log10
from os import environ
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import numpy as np
import ctypes

from compute_native import bind


DEFAULT_TEMPLATE = Path(__file__).resolve().parent / "templates" / "AurbachCE.otpu"
_CC = {"CC_Chg": "Charge_Capacity(mAh)", "CC_DChg": "Discharge_Capacity(mAh)"}


class AurbachError(ValueError):
    """An unreadable or unsupported Aurbach test, or an export failure."""


@dataclass(frozen=True)
class ProgramStep:
    index: int
    kind: int
    current_ma: float | None
    seconds: float | None
    cutoff_v: float | None
    loop_start: int | None
    loops: int | None

    @property
    def target_mah(self) -> float:
        if not self.current_ma or not self.seconds:
            raise AurbachError(tr("工步 {step} 缺少恒流或定时设定。",
                                  "Step {step} lacks a constant-current or time setting.").format(step=self.index))
        return abs(self.current_ma) * self.seconds / 3600


@dataclass(frozen=True)
class RecordedStep:
    number: int
    program_index: int
    status: str
    start: int
    stop: int
    step_s: float
    signed_current_ma: float
    capacity_mah: float | None
    last_voltage_v: float


@dataclass(frozen=True)
class AurbachResult:
    source: Path
    time_s: np.ndarray
    voltage_v: np.ndarray
    records: tuple[RecordedStep, ...]
    roles: dict[int, str]
    removed_rows: int
    removed_rest_s: float
    initial_rest_step_s: float
    later_rest_rows: int
    cycles: int
    qt_mah: float
    qc_mah: float
    qs_mah: float
    current_ma: float
    qt_target_mah: float
    qt_program_step: int
    qc_program_step: int
    qc_strip_program_step: int
    qc_target_current_ma: float
    qc_target_s: float
    qs_program_step: int
    qs_cutoff_v: float

    @property
    def duration_h(self) -> float:
        return float(self.time_s[-1]) / 3600

    @property
    def ce_percent(self) -> float:
        native = bind("es_ace_efficiency", ctypes.c_double, ctypes.c_double,
                      ctypes.c_double, ctypes.c_double, ctypes.POINTER(ctypes.c_double))
        if native is not None:
            result = ctypes.c_double()
            if native(self.cycles, self.qc_mah, self.qs_mah, self.qt_mah, ctypes.byref(result)) == 0:
                return result.value
        cycling = self.cycles * self.qc_mah
        return 100 * (cycling + self.qs_mah) / (cycling + self.qt_mah)


def _read_program(source: Path) -> list[ProgramStep]:
    root = read_ndax_step_xml(source)
    steps = root.findall("./config/Step_Info/*")
    if not steps:
        raise AurbachError(tr('NDAX 中缺少用于核对 Aurbach 协议的 Step.xml 工步配置。', 'The NDAX file lacks Step.xml protocol settings required to verify Aurbach CE.'))

    def field(node, tag: str, converter):
        item = node.find(f"./Limit/{tag}")
        return None if item is None else converter(item.attrib["Value"])

    return [
        ProgramStep(
            index=int(node.attrib["Step_ID"]),
            kind=int(node.attrib["Step_Type"]),
            current_ma=field(node, "Main/Curr", float),
            seconds=field(node, "Main/Time", lambda value: float(value) / 1000),
            cutoff_v=field(node, "Main/Stop_Volt", lambda value: float(value) / 10000),
            loop_start=field(node, "Other/Start_Step", int),
            loops=field(node, "Other/Cycle_Count", int),
        )
        for node in steps
    ]


def _summarize_steps(frame) -> tuple[RecordedStep, ...]:
    groups = None
    ptr_f64 = ctypes.POINTER(ctypes.c_double)
    ptr_usize = ctypes.POINTER(ctypes.c_size_t)
    native_groups = bind("es_ace_groups", ptr_f64, ptr_f64, ctypes.POINTER(ctypes.c_int64),
                         ptr_f64, ctypes.c_size_t, ptr_usize, ptr_usize, ptr_f64, ptr_usize)
    if native_groups is not None and len(frame):
        try:
            # Large integer identifiers cannot be represented exactly as float64.
            raw_steps = frame["Step"].to_numpy()
            raw_programs = frame["Step_Index"].to_numpy()
            if np.any(np.abs(raw_steps) > 2**53) or np.any(np.abs(raw_programs) > 2**53):
                raise ValueError("step identifier is outside the exact float64 range")
            step_values = np.require(raw_steps, dtype=np.float64, requirements="CA")
            program_values = np.require(raw_programs, dtype=np.float64, requirements="CA")
            if frame["Status"].isna().any():
                raise ValueError("missing status")
            status_values = np.require(frame["Status"].factorize(sort=False)[0], dtype=np.int64, requirements="CA")
            current_values = np.require(frame["Current(mA)"], dtype=np.float64, requirements="CA")
            starts = np.empty(len(frame), dtype=np.uintp)
            stops = np.empty(len(frame), dtype=np.uintp)
            medians = np.empty(len(frame), dtype=np.float64)
            count = ctypes.c_size_t()
            code = native_groups(step_values.ctypes.data_as(ptr_f64), program_values.ctypes.data_as(ptr_f64),
                                 status_values.ctypes.data_as(ctypes.POINTER(ctypes.c_int64)),
                                 current_values.ctypes.data_as(ptr_f64), len(frame),
                                 starts.ctypes.data_as(ptr_usize), stops.ctypes.data_as(ptr_usize),
                                 medians.ctypes.data_as(ptr_f64), ctypes.byref(count))
            if code == 0:
                groups = ((frame.iloc[int(starts[i]):int(stops[i])], float(medians[i]))
                          for i in range(count.value))
        except (TypeError, ValueError, OverflowError):
            pass
    if groups is None:
        grouped = (frame[["Step", "Step_Index", "Status"]] !=
                   frame[["Step", "Step_Index", "Status"]].shift()).any(axis=1).cumsum()
        groups = ((records, None) for _, records in frame.groupby(grouped, sort=False))
    steps = []
    for records, median in groups:
        start, last = records.iloc[0], records.iloc[-1]
        status = str(start["Status"])
        capacity_col = _CC.get(status)
        capacity = None
        if capacity_col is not None:
            capacities = records[capacity_col].to_numpy(dtype=float)
            native = bind("es_ace_capacity", ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
                          ctypes.c_double, ctypes.POINTER(ctypes.c_double))
            native_capacity = ctypes.c_double()
            if native is not None:
                contiguous = np.require(capacities, dtype=np.float64, requirements="CA")
                invalid = native(contiguous.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
                                 len(contiguous), float(start["Time"]), ctypes.byref(native_capacity)) != 0
            else:
                invalid = (
                    len(capacities) < 2 or not np.isfinite(capacities).all()
                    or np.any(np.diff(capacities) < -1e-5)
                    or start["Time"] > 1
                    or capacities[-1] <= capacities[0]
                )
            if invalid:
                raise AurbachError(tr("工步 {step} 的容量记录或起点不完整。",
                                      "Capacity records or the start of step {step} are incomplete.").format(step=start['Step']))
            capacity = native_capacity.value if native is not None else float(capacities[-1] - capacities[0])
        steps.append(RecordedStep(
            int(start["Step"]), int(start["Step_Index"]), status,
            int(records.index[0]), int(records.index[-1]) + 1, float(last["Time"]),
            float(records["Current(mA)"].median()) if median is None else median, capacity, float(last["Voltage"]),
        ))
    if any(left.number >= right.number for left, right in zip(steps, steps[1:])):
        raise AurbachError(tr('记录工步顺序异常，无法可靠划分循环。', 'Recorded steps are out of order; cycles cannot be identified reliably.'))
    return tuple(steps)


def _resolve_capacity(program, recorded):
    # The first supported profile has one Aurbach loop and paired CC steps.
    loop_positions = [i for i, step in enumerate(program) if step.kind == 5]
    if len(loop_positions) != 1:
        raise AurbachError(tr('首版需由一个循环工步定义 Aurbach 定容量循环。', 'The Aurbach fixed-capacity cycles must be defined by a single loop step.'))
    pos = loop_positions[0]
    loop = program[pos]
    if loop.loop_start is None or loop.loops is None or loop.loops < 1:
        raise AurbachError(tr('Aurbach 循环的起点或次数缺失。', 'The Aurbach loop start or cycle count is missing.'))
    before = [step for step in program[:pos] if step.kind in (1, 2) and step.index < loop.loop_start]
    pair = [step for step in program[:pos] if step.kind in (1, 2) and step.index >= loop.loop_start]
    after = [step for step in program[pos + 1:] if step.kind in (1, 2)]
    if len(before) not in (1, 3) or len(pair) != 2 or len(after) != 1:
        raise AurbachError(tr('工步序列与储锂、定容量循环和末次剥离的 Aurbach 协议不符。', 'The step sequence does not match the Aurbach reservoir, fixed-capacity cycles and final stripping protocol.'))
    reservoir, final = before[-1], after[0]
    if not (reservoir.kind == pair[1].kind != pair[0].kind == final.kind) or final.cutoff_v is None:
        raise AurbachError(tr('储锂、循环与末次截止剥离的电流方向或截止条件不符。', 'The current directions or cutoff conditions do not match the Aurbach protocol.'))

    active = [step for step in recorded if step.status in _CC]
    if any(step.status not in {*_CC, "Rest"} for step in recorded):
        raise AurbachError(tr('存在首版未支持的记录工步类型。', 'The file contains a step type that is not supported.'))
    expected = before + pair * int(loop.loops) + after
    if [step.program_index for step in active] != [step.index for step in expected]:
        raise AurbachError(tr('实测工步与程序的完整循环序列不一致，请核对测试是否完成。', 'Recorded steps do not match the programmed cycle sequence. Check whether the test finished.'))

    qt_step, qs_step = active[len(before) - 1], active[-1]
    cycling = active[len(before):-1]
    qc_strip, qc_plate = (step.target_mah for step in pair)
    if not isclose(qc_strip, qc_plate, rel_tol=1e-4):
        raise AurbachError(tr('循环沉积和剥离的设定容量不同，不能共用公式中的 Q_C。', 'The programmed plating and stripping capacities differ, so a single Q_C cannot be used.'))
    for configured, observed in zip(expected, active):
        expected_status = {1: "CC_Chg", 2: "CC_DChg"}[configured.kind]
        if observed.status != expected_status or not isclose(
            abs(observed.signed_current_ma), abs(configured.current_ma or 0), rel_tol=0.02
        ):
            raise AurbachError(tr("工步 {step} 的实测方向或电流与程序不一致。",
                                  "Recorded current or direction in step {step} differs from the program.").format(step=observed.number))
    for configured, observed in zip([reservoir] + pair * int(loop.loops), [qt_step] + cycling):
        if not isclose(observed.step_s, configured.seconds, rel_tol=0.01) or not isclose(
            observed.capacity_mah, configured.target_mah, rel_tol=0.02
        ):
            raise AurbachError(tr("工步 {step} 未达到设定时间或容量，无法确认完整循环。",
                                  "Step {step} did not reach its programmed time or capacity.").format(step=observed.number))
    cutoff = final.cutoff_v
    reached_cutoff = (qs_step.last_voltage_v >= cutoff - 0.02 if final.kind == 1
                      else qs_step.last_voltage_v <= cutoff + 0.02)
    if not reached_cutoff:
        raise AurbachError(tr('末次剥离未达到程序截止电压，无法计算有效 Aurbach CE。', 'Final stripping did not reach the programmed cutoff voltage. Aurbach CE cannot be calculated.'))

    roles = {step.number: "Conditioning" for step in active[:len(before) - 1]}
    roles[qt_step.number] = "Li reservoir (QT)"
    for i, step in enumerate(cycling):
        operation = "Stripping" if i % 2 == 0 else "Plating"
        roles[step.number] = f"Cycle {i // 2 + 1} {operation} (QC)"
    roles[qs_step.number] = "Final stripping (QS)"
    return qt_step, qs_step, len(cycling) // 2, reservoir, pair, final, roles


def process_ndax(source: Path) -> AurbachResult:
    source = Path(source).resolve()
    if source.suffix.lower() != ".ndax" or not source.is_file():
        raise AurbachError(tr('请选择存在的 Neware .ndax 测试文件。', 'Choose an existing Neware .ndax test file.'))
    try:
        from ndax_cache import records, revision
        version = revision(source)
        program = _read_program(source)
        frame = records(source, version).frame()
    except AurbachError:
        raise
    except Exception as exc:
        raise AurbachError(tr("无法读取 NDAX 的记录或程序工步：{error}",
                              "Could not read NDAX records or programmed steps: {error}").format(error=exc)) from exc

    required = {"Index", "Step", "Step_Index", "Status", "Time", "Voltage",
                "Current(mA)", "Timestamp", *_CC.values()}
    if frame.empty or not required.issubset(frame) or frame[list(required)].isna().any().any():
        raise AurbachError(tr('NDAX 缺少有效的电压、时间、工步或容量记录。', 'The NDAX file lacks valid voltage, time, step or capacity records.'))
    numeric = frame[["Time", "Voltage", "Current(mA)", *_CC.values()]].to_numpy(dtype=float)
    if not np.isfinite(numeric).all() or not np.all(np.diff(frame["Index"].to_numpy(dtype=float)) > 0):
        raise AurbachError(tr('NDAX 记录包含异常数值或重复、乱序记录。', 'The NDAX records contain invalid values or duplicate/out-of-order records.'))
    frame = frame.reset_index(drop=True)
    timestamps = frame["Timestamp"]
    total_s = (timestamps - timestamps.iloc[0]).dt.total_seconds().to_numpy()
    if np.any(np.diff(total_s) < 0) or total_s[-1] <= 0:
        raise AurbachError(tr('NDAX 总时间无法从单调递增的记录时间戳重建。', 'Total time cannot be reconstructed from monotonic NDAX timestamps.'))

    steps = _summarize_steps(frame)
    first_active = next((i for i, step in enumerate(steps) if step.status != "Rest"), None)
    if first_active is None:
        raise AurbachError(tr('NDAX 仅含搁置记录。', 'The NDAX file contains only rest records.'))
    removed_rows = steps[first_active].start
    rest_s = float(total_s[removed_rows])
    recorded_rest = sum(step.step_s for step in steps[:first_active])
    qt, qs, n, reservoir, (cycle_strip, cycle_plate), final, roles = _resolve_capacity(
        program, steps[first_active:]
    )
    for step in steps[:first_active]:
        roles[step.number] = "Initial rest (excluded)"
    later_rest_rows = sum(step.stop - step.start for step in steps[first_active:] if step.status == "Rest")
    return AurbachResult(
        source, total_s[removed_rows:] - rest_s, frame["Voltage"].to_numpy(dtype=float)[removed_rows:],
        steps, roles, removed_rows, rest_s, recorded_rest, later_rest_rows, n,
        qt.capacity_mah, cycle_plate.target_mah, qs.capacity_mah,
        abs(reservoir.current_ma), reservoir.target_mah,
        reservoir.index, cycle_plate.index, cycle_strip.index, abs(cycle_plate.current_ma), cycle_plate.seconds,
        final.index, final.cutoff_v,
    )


def _nice_step(span: float) -> float:
    rough = span / 6
    order = 10 ** floor(log10(rough))
    return next(k * order for k in (1, 2, 2.5, 5, 10) if k * order >= rough)


def _adapt_axes(layer, result: AurbachResult) -> None:
    _, x_high, x_step = layer.xlim
    y_low, y_high, y_step = layer.ylim
    # Retain the template ranges when the trace fits. Expand to include all measured records.
    if x_high <= 0 or result.duration_h > x_high:
        x_step = _nice_step(result.duration_h)
        x_high = ceil(result.duration_h / x_step) * x_step
    if not x_step > 0:
        x_step = _nice_step(x_high)
    layer.set_xlim(0, x_high, x_step)

    measured_low = float(result.voltage_v.min())
    measured_high = float(result.voltage_v.max())
    if not y_step > 0:
        y_step = _nice_step(max(measured_high - measured_low, 0.1))
    lower = floor(measured_low / y_step) * y_step if measured_low < y_low else y_low
    upper = ceil(measured_high / y_step) * y_step if measured_high > y_high else y_high
    layer.set_ylim(lower, upper, y_step)


def _write_audit(book, result: AurbachResult, template: Path, area_cm2: float | None) -> None:
    results = book.add_sheet("Results")
    parameters = [
        ("CE_avg", result.ce_percent, "%"),
        ("n", result.cycles, "complete cycles"),
        ("Q_T", result.qt_mah, "mAh"),
        ("Q_C", result.qc_mah, "mAh"),
        ("Q_S", result.qs_mah, "mAh"),
        ("Q_C deposition step current", result.qc_target_current_ma, "mA, programmed"),
        ("Q_C deposition step duration", result.qc_target_s, "s, programmed"),
        ("Q_S cutoff voltage", result.qs_cutoff_v, "V, programmed"),
        ("Initial rest removed", result.removed_rest_s, "s, first active timestamp minus initial timestamp"),
        ("Initial rest step duration", result.initial_rest_step_s, "s, instrument step clock"),
        ("Initial rest records removed", result.removed_rows, "records"),
        ("Later rest records retained", result.later_rest_rows, "records"),
        ("Trace duration", result.duration_h, "h"),
        ("Reservoir target", result.qt_target_mah, "mAh"),
        ("Reservoir programmed current", result.current_ma, "mA"),
    ]
    if area_cm2 is not None:
        parameters += [("Normalization area", area_cm2, "cm^2")]
    results.from_list(0, [name for name, _, _ in parameters] + ["Input file", "Origin template"], lname="Parameter")
    results.from_list(1, [value for _, value, _ in parameters], lname="Value")
    results.from_list(2, [unit for _, _, unit in parameters] + [result.source.name, template.name], lname="Unit / source")
    results.from_list(3, [float("nan"), float("nan"), result.qt_program_step, result.qc_program_step,
                          result.qs_program_step], lname="BTS program step")
    results.from_list(4, [
        "100 * (n * Q_C + Q_S) / (n * Q_C + Q_T)",
        f"Completed stripping step {result.qc_strip_program_step} and deposition step {result.qc_program_step} pairs",
        "Measured capacity of the reservoir deposition",
        f"Programmed deposition current x duration; checked against stripping step {result.qc_strip_program_step}",
        f"Measured capacity of the final strip to {result.qs_cutoff_v:g} V",
    ], lname="Calculation basis")

    audit = book.add_sheet("Steps")
    rows = [
        (step.number, step.program_index, step.status, step.step_s, step.signed_current_ma,
         step.capacity_mah if step.capacity_mah is not None else float("nan"),
         step.last_voltage_v, step.stop - step.start, result.roles.get(step.number, "Rest (retained)"))
        for step in result.records
    ]
    for i, (name, units) in enumerate([
        ("Recorded step", ""), ("Program step", ""), ("BTS status", ""), ("Step duration", "s"),
        ("Median current", "mA"), ("Measured capacity", "mAh"), ("Final voltage", "V"),
        ("Records", ""), ("Aurbach role", ""),
    ]):
        audit.from_list(i, [row[i] for row in rows], lname=name, units=units)


def _set_graph_labels(layer, sample: str, result: AurbachResult, area_cm2: float | None) -> None:
    sample = " ".join(sample.split()).translate(str.maketrans({"\\": "＼", "%": "％", "$": "＄",
                                                               "(": "（", ")": "）"}))
    legend = layer.label("Legend")
    if legend:
        if "{{sample}}" in legend.text:
            legend.text = legend.text.replace("{{sample}}", sample)
        else:
            legend.text = rf"\l(1)\b( {sample})" if r"\b(" in legend.text else rf"\l(1) {sample}"
    else:
        layer.add_label(rf"\l(1) {sample}")
    note = layer.label("AurbachCEValue")
    ce_text = rf"CE\-(avg) = {result.ce_percent:.2f}%"
    if note:
        note.text = rf"\b({ce_text})" if r"\b(" in note.text else ce_text
    else:
        xmin, xmax, _ = layer.xlim
        ymin, ymax, _ = layer.ylim
        layer.add_label(ce_text, xmin + 0.55 * (xmax - xmin), ymin + 0.81 * (ymax - ymin))

    values = {}
    if area_cm2 is not None:
        density = result.current_ma / area_cm2
        current = rf"{density:.3g} mA cm\+(-2)"
        values = {
            "AurbachCurrent": rf"\b({current})",
            "AurbachReservoir": rf"\b({result.qt_target_mah / area_cm2:.3g} mAh cm\+(-2))",
            "AurbachCycling": rf"\b({current})" + "\r\n" + rf"\b({result.qc_mah / area_cm2:.3g} mAh cm\+(-2))",
        }
    for name in ("AurbachCurrent", "AurbachReservoir", "AurbachCycling"):
        label = layer.label(name)
        if label:
            if name in values:
                label.text = values[name]
            else:
                label.remove()


_SVG = "{http://www.w3.org/2000/svg}"
_STROKE = re.compile(r"M\s+([-.\d]+),([-.\d]+)\s+L\s+([-.\d]+),([-.\d]+)")


def _is_export_overline(label, path) -> bool:
    """Match Origin's separate decoration segment immediately after a text run."""
    if path.tag != _SVG + "path" or "stroke-linecap:butt" not in path.get("style", ""):
        return False
    segment = _STROKE.fullmatch(path.get("d", ""))
    if not segment:
        return False
    transform = label.get("transform", "")
    if transform and not transform.startswith("matrix("):
        return False
    matrix = tuple(map(float, transform[7:-1].split())) if transform else (1, 0, 0, 1, 0, 0)
    along_x, along_y, normal_x, normal_y, origin_x, origin_y = matrix
    x, y = float(label.get("x", "0")), float(label.get("y", "0"))
    text_x = along_x * x + normal_x * y + origin_x
    text_y = along_y * x + normal_y * y + origin_y
    x0, y0, x1, y1 = map(float, segment.groups())
    offset = (text_x - x0) * normal_x + (text_y - y0) * normal_y
    start = (x0 - text_x) * along_x + (y0 - text_y) * along_y
    along = (x1 - x0) * along_x + (y1 - y0) * along_y
    across = (x1 - x0) * normal_x + (y1 - y0) * normal_y
    size = float(label.get("font-size", "0"))
    return abs(start) < 2 and abs(across) < 2 and along > 0 and 0.80 * size < offset < 0.91 * size


def _render_thesis_preview(svg: Path, preview: Path) -> None:
    from PyQt6.QtCore import QByteArray, QRectF
    from PyQt6.QtGui import QColor, QFontDatabase, QGuiApplication, QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer

    # Origin 2024's unattended renderer can add an overline to every graphical label.
    # The built-in template has no intended overlines. Filter native SVG decorations before rasterizing.
    root = ET.parse(svg).getroot()
    for group in root.iter():
        children = list(group)
        for label, following in zip(children, children[1:]):
            if label.tag == _SVG + "text" and _is_export_overline(label, following):
                group.remove(following)
    for label in root.iter(_SVG + "text"):
        # QtSvg treats the native export's comma-separated fallback list as a single font.
        family = label.get("font-family")
        if family:
            label.set("font-family", family.split(",")[0].strip("'"))

    application = QGuiApplication.instance()
    if application is None:
        application = QGuiApplication(["aurbach-ce", "-platform", "offscreen"])
    if "Times New Roman" not in QFontDatabase.families():
        system_fonts = Path(environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for name in ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf", "simsun.ttc"):
            font = system_fonts / name
            if font.is_file():
                QFontDatabase.addApplicationFont(str(font))
    ET.register_namespace("", _SVG[1:-1])
    renderer = QSvgRenderer(QByteArray(ET.tostring(root, encoding="utf-8")))
    bounds = renderer.viewBoxF()
    if not renderer.isValid() or bounds.isEmpty():
        raise AurbachError(tr('Origin 图形无法渲染为 PNG。', 'The Origin graph could not be rendered to PNG.'))
    width = 1600
    height = max(1, round(width * bounds.height() / bounds.width()))
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        renderer.render(painter, QRectF(0, 0, width, height))
    finally:
        painter.end()
    if not image.save(str(preview)):
        raise AurbachError(tr('Origin 预览 PNG 保存失败。', 'The PNG preview could not be saved.'))


def _write_origin(project, preview, result, template, sample, area_cm2, limits=None) -> None:
    import originpro as op
    from PIL import Image

    native_preview = preview.with_suffix(".svg") if template == DEFAULT_TEMPLATE else preview
    with origin_session(op, AurbachError):
        op.new()
        curve = op.new_sheet("w", lname="Aurbach CE Data")
        curve.get_book().name = "AurbachData"
        curve.name = "Curve"
        curve.from_list(0, (result.time_s / 3600).tolist(), lname="Time", units="h", axis="X")
        curve.from_list(1, result.voltage_v.tolist(), lname="Voltage", units="V", axis="Y")
        curve.from_list(2, result.time_s.tolist(), lname="Elapsed after initial rest", units="s")
        _write_audit(curve.get_book(), result, template, area_cm2)

        graph = op.new_graph(lname="Aurbach CE", template=str(template))
        if not graph or len(graph) != 1:
            raise AurbachError(tr('请选择可打开的单图层二维 Origin .otpu 模板。', 'Choose a valid single-layer 2D Origin .otpu template.'))
        graph.name = "AurbachCE"
        layer = graph[0]
        if layer.plot_list():
            raise AurbachError(tr('Origin 模板应保存为不包含数据绑定的 .otpu。', 'The Origin .otpu template must not contain data bindings.'))
        if not layer.add_plot(curve, colx=0, coly=1, type="l"):
            raise AurbachError(tr('Origin 无法向该模板添加时间–电压曲线。', 'Origin could not add the time–voltage curve to this template.'))
        graph.activate()
        set_line_width(layer, 1)
        set_frame_width(layer)
        if template == DEFAULT_TEMPLATE:
            for name in ("XB", "YL", "Legend", "AurbachCEValue", "AurbachCurrent",
                         "AurbachReservoir", "AurbachCycling"):
                layer.lt_exec(f"{name}.font=font(Times New Roman);")
            for axis in ("x", "y", "x2", "y2"):
                layer.lt_exec(f"layer.{axis}.label.font=font(Times New Roman);")
        _adapt_axes(layer, result)
        apply_origin_limits(layer, limits)
        _set_graph_labels(layer, sample, result, area_cm2)
        if not op.save(str(project)) or not project.is_file():
            raise AurbachError(tr('Origin 保存 OPJU 失败。', 'Origin could not save the OPJU project.'))
        if not graph.save_fig(str(native_preview), width=1600) or not native_preview.is_file():
            raise AurbachError(tr('Origin 导出图形预览失败。', 'Origin could not export the plot preview.'))
    if native_preview != preview:
        _render_thesis_preview(native_preview, preview)
        return
    # Origin's native PNG may use a transparent page. Match the white thesis figure in previews.
    with Image.open(preview) as exported:
        native = exported.convert("RGBA")
    background = Image.new("RGB", native.size, "white")
    background.paste(native, mask=native.getchannel("A"))
    background.save(preview)


def export_origin_project(
    destination: Path,
    result: AurbachResult,
    *,
    sample_name: str | None = None,
    template: Path | None = None,
    area_cm2: float | None = None,
    limits=None,
    overwrite=False,
) -> tuple[Path, Path]:
    project = Path(destination).resolve()
    preview = project.with_suffix(".png")
    template = Path(template).resolve() if template is not None else DEFAULT_TEMPLATE
    if project.suffix.lower() != ".opju" or not project.parent.is_dir():
        raise AurbachError(tr('请选择存在的导出目录及 .opju 文件名。', 'Choose an existing output folder and an .opju filename.'))
    if not overwrite and (project.exists() or preview.exists()):
        raise AurbachError(tr('同名 OPJU 或 PNG 已存在，请选择新的文件名。', 'An OPJU or PNG with this name already exists. Choose a new filename.'))
    if template.suffix.lower() != ".otpu" or not template.is_file():
        raise AurbachError(tr('请选择存在的 Origin .otpu 绘图模板。', 'Choose an existing Origin .otpu graph template.'))
    if area_cm2 is not None and (not isfinite(area_cm2) or area_cm2 <= 0):
        raise AurbachError(tr('电极面积必须是正数。', 'Electrode area must be positive.'))
    sample = (sample_name or "").strip() or result.source.stem
    try:
        with TemporaryDirectory(prefix=".aurbach-", dir=project.parent) as staging:
            stage_project = Path(staging) / project.name
            stage_preview = Path(staging) / preview.name
            _write_origin(stage_project, stage_preview, result, template, sample, area_cm2, **({"limits": limits} if limits else {}))
            publish_origin_pair(stage_project, stage_preview, project, preview, overwrite=overwrite)
    except AurbachError:
        raise
    except Exception as exc:
        raise AurbachError(tr("Origin 导出失败：{error}", "Origin export failed: {error}").format(error=exc)) from exc
    return project, preview


def main() -> None:
    parser = ArgumentParser(description="Process a Neware Li|Cu Aurbach CE NDAX and export an Origin graph.")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--sample", help="Legend label")
    parser.add_argument("--template", type=Path, help="Optional native Origin .otpu graph template")
    parser.add_argument("--area-cm2", type=float, help="Optional area for plot labels only")
    args = parser.parse_args()
    try:
        result = process_ndax(args.source)
        project, preview = export_origin_project(args.destination, result, sample_name=args.sample,
                                                  template=args.template, area_cm2=args.area_cm2)
    except AurbachError as exc:
        parser.exit(1, f"{exc}\n")
    print(f"CE_avg = {result.ce_percent:.6f}% | n = {result.cycles} | "
          f"QT, QC, QS = {result.qt_mah:.6f}, {result.qc_mah:.6f}, {result.qs_mah:.6f} mAh")
    print(f"Initial rest removed: {result.removed_rest_s:.3f} s ({result.removed_rows} rows); "
          f"duration after rest: {result.duration_h:.6f} h")
    print(project)
    print(preview)


if __name__ == "__main__":
    main()
