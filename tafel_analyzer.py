"""Electrochemical data analysis workspace and CHI Tafel workflow.

The calculation is deliberately separated from the Qt window so it can be used
and tested without creating a QApplication.
"""
from __future__ import annotations

import argparse
import hashlib
import math
import os
import re
import sys
import tempfile
import traceback
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np
import compute_native
from electrochem_import import ImportMethod, classify_import
from i18n import tr, initialize_language, add_language_menu
from origin_output import choose_origin_output
from tafel_plot_export import (PlotExportError, PublicationFigureSettings,
                               PublicationSeries, SUPPORTED_FIGURE_FORMATS,
                               create_batch_comparison_figure,
                               create_single_tafel_figure, export_figure_atomic,
                               normalise_figure_path)
from tafel_project import (ProjectError, make_project_document, normalise_project_path,
                           read_project, validate_project_document, write_project)
from tafel_presets import ParameterPresetStore, ParameterTemplate, PresetError
from tafel_help import APP_NAME, APP_VERSION, about_html, quick_start_html


class TafelError(ValueError):
    """An input or numerical condition that can be shown to an end user."""


@dataclass(frozen=True)
class ParsedData:
    potentials_v: np.ndarray
    currents_a: np.ndarray
    source_name: str
    skipped_zero: int = 0
    skipped_nonfinite: int = 0
    skipped_malformed: int = 0

    @property
    def skipped_summary(self) -> str:
        return tr(
            "跳过行：电流为零 {zero}；非有限数 {nonfinite}；格式错误 {malformed}。",
            "Skipped rows: zero current {zero}; non-finite {nonfinite}; malformed {malformed}.",
        ).format(zero=self.skipped_zero, nonfinite=self.skipped_nonfinite, malformed=self.skipped_malformed)


@dataclass(frozen=True)
class LinearFit:
    slope: float
    intercept: float
    r_squared: float
    count: int
    potential_low_v: float
    potential_high_v: float


@dataclass(frozen=True)
class TafelResult:
    cathodic: LinearFit
    anodic: LinearFit
    equilibrium_potential_v: float
    log_j0: float
    j0_ma_cm2: float
    log_current_density: np.ndarray


_METADATA_LIMITS = {
    "sample_name": 200,
    "experiment_date": 64,
    "test_conditions": 2000,
    "reference_electrode": 300,
    "notes": 6000,
}


@dataclass(frozen=True)
class ExperimentMetadata:
    """Human-entered provenance that never participates in the calculation."""

    sample_name: str = ""
    experiment_date: str = ""
    test_conditions: str = ""
    reference_electrode: str = ""
    notes: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "sample_name": self.sample_name,
            "experiment_date": self.experiment_date,
            "test_conditions": self.test_conditions,
            "reference_electrode": self.reference_electrode,
            "notes": self.notes,
        }


def default_experiment_metadata(source_path_or_name: str) -> ExperimentMetadata:
    return ExperimentMetadata(sample_name=Path(source_path_or_name).name or Path(source_path_or_name).stem)


def validate_experiment_metadata(value: object, source_path_or_name: str) -> ExperimentMetadata:
    """Validate bounded free text; missing project metadata stays backward compatible."""
    if value is None:
        return default_experiment_metadata(source_path_or_name)
    if isinstance(value, ExperimentMetadata):
        raw = value.as_dict()
    elif isinstance(value, dict):
        raw = value
    else:
        raise TafelError(tr("实验信息格式无效。", 'Invalid experiment information.'))
    fields: dict[str, str] = {}
    for key, maximum in _METADATA_LIMITS.items():
        text = raw.get(key, "")
        if not isinstance(text, str) or len(text) > maximum:
            raise TafelError(tr(f"实验信息“{key}”格式无效或过长。", f"Experiment metadata field “{key}” is invalid or too long."))
        fields[key] = text.strip()
    if not fields["sample_name"]:
        fields["sample_name"] = default_experiment_metadata(source_path_or_name).sample_name
    return ExperimentMetadata(**fields)


def _safe_excel_text(value: object) -> str:
    """Do not allow editable provenance text to become an Excel formula."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def _batch_status_text(status: str) -> str:
    labels = {"待计算": "Pending", "成功": "Complete", "导入失败": "Import failed", "拟合失败": "Fit failed"}
    return tr(status, labels.get(status, status))


@dataclass
class BatchAnalysisRow:
    """One independently parameterised CHI file in a batch session."""

    source_path: str
    data: ParsedData | None
    area_cm2: float
    cathodic_range_v: tuple[float, float]
    anodic_range_v: tuple[float, float]
    result: TafelResult | None = None
    status: str = "待计算"
    error: str = ""
    metadata: ExperimentMetadata = field(default_factory=ExperimentMetadata)

    @property
    def sample_name(self) -> str:
        return self.metadata.sample_name or Path(self.source_path).name


@dataclass(frozen=True)
class RestoredSingleProject:
    """A fully validated single-file workspace, ready for one UI replacement."""

    data: ParsedData | None
    source_path: str | None
    area_cm2: float
    cathodic_range_v: tuple[float, float]
    anodic_range_v: tuple[float, float]
    export_range_v: tuple[float, float]
    result: TafelResult | None
    metadata: ExperimentMetadata


@dataclass(frozen=True)
class ImportDiscovery:
    """Normalized import candidates and non-fatal feedback for a user action."""

    files: tuple[str, ...]
    warnings: tuple[str, ...]
    has_directory: bool
    explicit_supported_count: int

    @property
    def routes_to_batch(self) -> bool:
        return self.has_directory or len(self.files) > 1


def normalise_import_path(path: str | Path) -> str:
    """Use an absolute, case-insensitive Windows comparison key for de-duplication."""
    return os.path.normcase(os.path.abspath(os.path.normpath(os.fspath(path))))


def _is_symlink_or_junction(path: Path) -> bool:
    try:
        is_junction = getattr(path, "is_junction", lambda: False)()
        return path.is_symlink() or is_junction
    except OSError:
        return True


def discover_import_paths(paths: Iterable[str | Path]) -> ImportDiscovery:
    """Find explicit TXT/CSV files and recursive TXT files without following links."""
    candidates: list[str] = []
    warnings: list[str] = []
    has_directory = False
    explicit_supported_count = 0
    for raw_path in paths:
        path = Path(raw_path)
        try:
            if not path.exists():
                warnings.append(tr(f"路径不存在：{path}", f"Path not found: {path}"))
                continue
            if path.is_dir():
                has_directory = True
                if _is_symlink_or_junction(path):
                    warnings.append(tr(f"已忽略符号链接或联接文件夹：{path}", f"Skipped symlink or junction: {path}"))
                    continue
                folder_files: list[str] = []

                def on_walk_error(error: OSError) -> None:
                    warnings.append(tr(f"无法读取文件夹：{error.filename or path}", f"Cannot read directory: {error.filename or path}"))

                for root, directories, filenames in os.walk(path, topdown=True, followlinks=False, onerror=on_walk_error):
                    directories[:] = [
                        directory for directory in directories
                        if not _is_symlink_or_junction(Path(root) / directory)
                    ]
                    for filename in filenames:
                        child = Path(root) / filename
                        if child.suffix.lower() == ".txt":
                            try:
                                if child.is_file() and not _is_symlink_or_junction(child):
                                    folder_files.append(normalise_import_path(child))
                            except OSError:
                                warnings.append(tr(f"无法读取文件：{child}", f"Cannot read file: {child}"))
                if not folder_files:
                    warnings.append(tr(f"文件夹中没有可导入的 TXT 文件：{path}", f"No importable TXT files in the directory: {path}"))
                candidates.extend(folder_files)
            elif path.is_file():
                if path.suffix.lower() in {".txt", ".csv"}:
                    explicit_supported_count += 1
                    candidates.append(normalise_import_path(path))
                else:
                    warnings.append(tr(f"不支持的文件类型：{path}", f"Unsupported file type: {path}"))
            else:
                warnings.append(tr(f"无法读取路径：{path}", f"Cannot read path: {path}"))
        except OSError:
            warnings.append(tr(f"无法读取路径：{path}", f"Cannot read path: {path}"))
    unique_files = tuple(sorted(set(candidates), key=lambda item: os.path.normcase(item)))
    return ImportDiscovery(unique_files, tuple(warnings), has_directory, explicit_supported_count)


def local_paths_from_mime(mime_data: object) -> tuple[list[str], list[str]]:
    """Extract only local drag/drop URLs and describe ignored content non-modally."""
    if not mime_data.hasUrls():  # type: ignore[union-attr]
        return [], [tr("拖入内容不包含本地文件或文件夹。", "The drop contains no local files or folders.")]
    paths: list[str] = []
    warnings: list[str] = []
    for url in mime_data.urls():  # type: ignore[union-attr]
        if url.isLocalFile():
            paths.append(url.toLocalFile())
        else:
            warnings.append(tr("已忽略非本地 URL。", "Non-local links were skipped."))
    return paths, warnings


def create_batch_rows(
    paths: Iterable[str | Path],
    area_cm2: float,
    cathodic_range_v: tuple[float, float],
    anodic_range_v: tuple[float, float],
) -> list[BatchAnalysisRow]:
    """Load every requested path, preserving import failures as batch rows."""
    area = _validate_area(area_cm2)
    cathodic = _validate_range(tr("阴极", "Cathodic"), cathodic_range_v)
    anodic = _validate_range(tr("阳极", "Anodic"), anodic_range_v)
    rows: list[BatchAnalysisRow] = []
    for requested_path in paths:
        source_path = str(Path(requested_path))
        try:
            data = load_chi_file(source_path)
        except TafelError as exc:
            rows.append(BatchAnalysisRow(source_path, None, area, cathodic, anodic, status="导入失败", error=str(exc), metadata=default_experiment_metadata(source_path)))
        else:
            rows.append(BatchAnalysisRow(source_path, data, area, cathodic, anodic, metadata=default_experiment_metadata(source_path)))
    return rows


def analyse_batch_row(row: BatchAnalysisRow) -> BatchAnalysisRow:
    """Calculate only this row, turning per-file errors into row state."""
    if row.data is None:
        row.result = None
        row.status = "导入失败"
        if not row.error:
            row.error = tr("文件未能导入。", "The file could not be imported.")
        return row
    try:
        row.result = analyse_tafel(row.data, row.area_cm2, row.cathodic_range_v, row.anodic_range_v)
    except TafelError as exc:
        row.result = None
        row.status = "拟合失败"
        row.error = str(exc)
    else:
        row.status = "成功"
        row.error = ""
    return row


def invalidate_batch_row(row: BatchAnalysisRow) -> None:
    """Discard a stale result without changing any other batch member."""
    row.result = None
    if row.data is not None:
        row.status = "待计算"
        row.error = ""


def apply_batch_parameters(
    rows: Iterable[BatchAnalysisRow],
    area_cm2: float,
    cathodic_range_v: tuple[float, float],
    anodic_range_v: tuple[float, float],
) -> None:
    """Apply common manual parameters while keeping failed imports explicit."""
    area = _validate_area(area_cm2)
    cathodic = _validate_range(tr("阴极", "Cathodic"), cathodic_range_v)
    anodic = _validate_range(tr("阳极", "Anodic"), anodic_range_v)
    for row in rows:
        row.area_cm2 = area
        row.cathodic_range_v = cathodic
        row.anodic_range_v = anodic
        invalidate_batch_row(row)


def _decode_chi_bytes(raw: bytes) -> str:
    """Decode the two common CHI text encodings without guessing silently."""
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    raise TafelError(tr("文件不是可识别的 UTF-8 或 GB18030 文本。", 'The file is not recognized UTF-8 or GB18030 text.'))


def _split_columns(line: str) -> list[str]:
    line = line.strip()
    if "," in line:
        return [part.strip() for part in line.split(",")]
    if "\t" in line:
        return [part.strip() for part in line.split("\t")]
    # CHI exports can use aligned spaces; ordinary whitespace also works.
    return re.split(r"\s+", line)


def _normalise_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _header_indexes(columns: Iterable[str]) -> tuple[int | None, int | None]:
    potential_index = current_index = None
    for index, column in enumerate(columns):
        token = _normalise_header(column)
        # Keep this narrowly scoped to actual column-shaped tokens.  Preamble
        # text such as "Current Range" must not be treated as a table header.
        if potential_index is None and token in {"potential", "potentialv", "potentialmv", "e", "ev", "emv"}:
            potential_index = index
        # Do not accept a logarithmic current column as a measurement.
        if current_index is None and token in {"current", "currenta", "currentma", "i", "ia", "ima"}:
            current_index = index
    return potential_index, current_index


def _validate_header_units(columns: list[str], potential_index: int, current_index: int) -> None:
    potential = _normalise_header(columns[potential_index])
    current = _normalise_header(columns[current_index])
    if potential not in {"potential", "potentialv", "e", "ev"}:
        raise TafelError(tr("只支持以 V 为单位的 Potential/V；不支持 mV 等电位单位。", 'Potential must be in V; mV and other units are not supported.'))
    if current not in {"current", "currenta", "i", "ia"}:
        raise TafelError(tr("只支持以 A 为单位的 Current/A；不支持 mA 等电流单位。", 'Current must be in A; mA and other units are not supported.'))


def _reject_ambiguous_sweeps(potentials: np.ndarray) -> None:
    """Reject forward/reverse CV files rather than combining their branches."""
    differences = np.diff(potentials)
    directions = np.sign(differences[np.abs(differences) > 1e-14])
    if len(directions) < 2:
        return
    if np.any(directions[1:] != directions[:-1]):
        raise TafelError(tr(
            "检测到电位扫描方向反转（正反扫混在同一文件）。MVP 不会把它们合并；请导出单一扫描方向的数据。",
            "Potential scan direction reverses within the file. Export a single scan direction.",
        ))


def parse_chi_text(text: str, source_name: str | None = None) -> ParsedData:
    """Parse a CHI-style export and ignore its precomputed log(i/A) column."""
    if source_name is None:
        source_name = tr("导入数据", "Imported data")
    lines = text.splitlines()
    header_line = None
    potential_index = current_index = None
    for line_number, line in enumerate(lines):
        candidate_potential, candidate_current = _header_indexes(_split_columns(line))
        if candidate_potential is not None and candidate_current is not None:
            header_line = line_number
            potential_index, current_index = candidate_potential, candidate_current
            _validate_header_units(_split_columns(line), potential_index, current_index)
            break
    if header_line is None or potential_index is None or current_index is None:
        raise TafelError(tr("找不到同时包含 Potential/V 和 Current/A 的表头。", 'No header containing both Potential/V and Current/A was found.'))

    potentials: list[float] = []
    currents: list[float] = []
    skipped_zero = skipped_nonfinite = skipped_malformed = 0
    required_index = max(potential_index, current_index)
    for line in lines[header_line + 1 :]:
        if not line.strip():
            continue
        columns = _split_columns(line)
        if len(columns) <= required_index:
            skipped_malformed += 1
            continue
        try:
            potential = float(columns[potential_index])
            current = float(columns[current_index])
        except ValueError:
            skipped_malformed += 1
            continue
        if not math.isfinite(potential) or not math.isfinite(current):
            skipped_nonfinite += 1
            continue
        if current == 0.0:
            skipped_zero += 1
            continue
        potentials.append(potential)
        currents.append(current)

    if not potentials:
        raise TafelError(tr("表头之后没有可用数据（零值、非有限值和格式错误行已跳过）。", 'No usable data follow the header; zero, non-finite and malformed rows were skipped.'))
    potential_values = np.asarray(potentials, dtype=float)
    current_values = np.asarray(currents, dtype=float)
    _reject_ambiguous_sweeps(potential_values)
    return ParsedData(
        potential_values,
        current_values,
        source_name,
        skipped_zero,
        skipped_nonfinite,
        skipped_malformed,
    )


def load_chi_file(path: str | Path) -> ParsedData:
    file_path = Path(path)
    try:
        raw = file_path.read_bytes()
    except OSError as exc:
        raise TafelError(tr("无法读取文件：{error}", "Cannot read file: {error}").format(error=exc)) from exc
    return parse_chi_text(_decode_chi_bytes(raw), file_path.name)


def _validate_range(name: str, values: tuple[float, float]) -> tuple[float, float]:
    low, high = (float(values[0]), float(values[1]))
    if not math.isfinite(low) or not math.isfinite(high) or low >= high:
        raise TafelError(tr(f"{name}电位范围必须是有限数，且下限小于上限。", f"The {name} potential range must be finite and the lower bound must be less than the upper bound."))
    return low, high


def _validate_area(area_cm2: float) -> float:
    try:
        area = float(area_cm2)
    except (TypeError, ValueError) as exc:
        raise TafelError(tr("电极面积必须是正的有限数（cm²）。", 'Electrode area must be a positive finite number (cm²).')) from exc
    if not math.isfinite(area) or area <= 0:
        raise TafelError(tr("电极面积必须是正的有限数（cm²）。", 'Electrode area must be a positive finite number (cm²).'))
    return area


def calculate_log_current_density(data: ParsedData, area_cm2: float) -> np.ndarray:
    """Return log10(abs(I) * 1000 / S) using the currently supplied area."""
    area = _validate_area(area_cm2)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        current_density = np.abs(data.currents_a) * 1000.0 / area
        log_j = np.log10(current_density)
    if not np.all(np.isfinite(log_j)):
        raise TafelError(tr("电流密度取对数后出现非有限数；请检查数据和面积。", 'Non-finite log current density; check the data and area.'))
    return log_j


def select_plot_data(
    data: ParsedData, area_cm2: float, potential_range_v: tuple[float, float],
) -> tuple[np.ndarray, np.ndarray]:
    """Select ordered plotting values for export without requiring a Tafel fit."""
    low, high = _validate_range(tr("导出", "export"), potential_range_v)
    log_j = calculate_log_current_density(data, area_cm2)
    selected = (data.potentials_v >= low) & (data.potentials_v <= high)
    if not np.any(selected):
        raise TafelError(tr("导出电位范围内没有数据点。", 'No data points fall within the export range.'))
    return data.potentials_v[selected], log_j[selected]


def _normalise_export_path(path: str | Path) -> Path:
    """Keep a requested suffix intact and append .xlsx when it is absent/different."""
    target = Path(path)
    return target if target.suffix.lower() == ".xlsx" else Path(f"{target}.xlsx")


def export_plot_data_xlsx(
    path: str | Path,
    data: ParsedData,
    area_cm2: float,
    potential_range_v: tuple[float, float],
    metadata: ExperimentMetadata | None = None,
    source_path: str | None = None,
) -> int:
    """Atomically write two numeric plotting columns and a separate metadata sheet."""
    potentials, log_j = select_plot_data(data, area_cm2, potential_range_v)
    area = _validate_area(area_cm2)
    low, high = _validate_range(tr("导出", "export"), potential_range_v)
    metadata = validate_experiment_metadata(metadata, data.source_name)
    target = _normalise_export_path(path)
    if not target.parent.is_dir():
        raise TafelError(tr("导出目录不存在或不可用。", 'The export directory does not exist or is unavailable.'))
    temporary_path: Path | None = None
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    workbook: Workbook | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{target.stem}-", suffix=".xlsx", dir=target.parent)
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        workbook = Workbook()
        data_sheet = workbook.active
        data_sheet.title = tr("绘图数据", "Plot Data")
        data_sheet.append(["Potential (V)", "log10[j/(mA cm^-2)]"])
        for cell in data_sheet[1]:
            cell.font = Font(bold=True)
        data_sheet.freeze_panes = "A2"
        data_sheet.column_dimensions["A"].width = 16
        data_sheet.column_dimensions["B"].width = 30
        for potential, log_value in zip(potentials, log_j, strict=True):
            data_sheet.append([float(potential), float(log_value)])
        information = workbook.create_sheet(tr("说明", "Metadata"))
        information.append([tr("项目", "Field"), tr("值", "Value")])
        for cell in information[1]:
            cell.font = Font(bold=True)
        information.column_dimensions["A"].width = 22
        information.column_dimensions["B"].width = 58
        information.append([tr("源文件", "Source file"), _safe_excel_text(data.source_name)])
        information.append([tr("原始路径", "Original path"), _safe_excel_text(source_path or data.source_name)])
        information.append([tr("样品名称", "Sample name"), _safe_excel_text(metadata.sample_name)])
        information.append([tr("实验日期", "Experiment date"), _safe_excel_text(metadata.experiment_date)])
        information.append([tr("测试条件", "Test conditions"), _safe_excel_text(metadata.test_conditions)])
        information.append([tr("参考电极", "Reference electrode"), _safe_excel_text(metadata.reference_electrode)])
        information.append([tr("备注", "Notes"), _safe_excel_text(metadata.notes)])
        information.append([tr("面积 S (cm²)", "Area S (cm²)"), area])
        information.append([tr("电位下限 (V)", "Lower potential (V)"), low])
        information.append([tr("电位上限 (V)", "Upper potential (V)"), high])
        information.append([tr("公式", "Formula"), "log10(abs(I) * 1000 / S)"])
        information.append([tr("单位", "Units"), "Potential: V; j: mA cm^-2"])
        information.append([tr("跳过行", "Skipped rows"), data.skipped_summary])
        for row in information.iter_rows(min_col=2, max_col=2):
            row[0].alignment = Alignment(wrap_text=True, vertical="top")
        workbook.save(temporary_path)
        workbook.close()
        workbook = None
        os.replace(temporary_path, target)
        temporary_path = None
        return len(potentials)
    except (OSError, ValueError) as exc:
        raise TafelError(tr(f"无法写入 Excel 文件（请确认目录可写且文件未被 Excel 打开）：{target}", f"Could not write the Excel file. Check that the directory is writable and the file is closed in Excel: {target}")) from exc
    finally:
        if workbook is not None:
            workbook.close()
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def _batch_sheet_name(index: int, row: BatchAnalysisRow, used_names: set[str]) -> str:
    safe_stem = re.sub(r"[\\/*?:\[\]]", "_", Path(row.source_path).stem).strip() or "sample"
    base = f"S{index:03d}_{safe_stem}"[:31]
    name = base
    suffix = 2
    while name in used_names:
        postfix = f"_{suffix}"
        name = f"{base[:31 - len(postfix)]}{postfix}"
        suffix += 1
    used_names.add(name)
    return name


def export_batch_results_xlsx(
    path: str | Path,
    rows: Iterable[BatchAnalysisRow],
    plot_range_v: tuple[float, float],
) -> int:
    """Export batch summary plus one exactly-two-column plot sheet per loaded row."""
    low, high = _validate_range(tr("批量导出", "batch export"), plot_range_v)
    target = _normalise_export_path(path)
    if not target.parent.is_dir():
        raise TafelError(tr("导出目录不存在或不可用。", 'The export directory does not exist or is unavailable.'))
    batch_rows = list(rows)
    temporary_path: Path | None = None
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    workbook: Workbook | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{target.stem}-", suffix=".xlsx", dir=target.parent)
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        workbook = Workbook()
        summary = workbook.active
        summary.title = tr("汇总", "Summary")
        summary_headers = [
            "Sample ID", "Sample name", "Source path", "Status", "Error", "Area (cm²)",
            "Cathodic low (V)", "Cathodic high (V)", "Anodic low (V)", "Anodic high (V)",
            "Eeq (V)", "log(j0)", "j0 (mA cm^-2)",
            "Cathodic slope", "Cathodic intercept", "Cathodic R²", "Cathodic count",
            "Anodic slope", "Anodic intercept", "Anodic R²", "Anodic count",
            "Plot sheet", "Plot status", "Experiment date", "Test conditions",
            "Reference electrode", "Notes",
        ]
        summary.append(summary_headers)
        for cell in summary[1]:
            cell.font = Font(bold=True)
        summary.freeze_panes = "A2"
        summary_widths = [13, 22, 45, 12, 42, 14, 16, 17, 14, 16, 17, 14, 16, 18, 16, 15, 16, 18, 14, 15, 18, 26]
        for column_index, width in enumerate(summary_widths, start=1):
            column_letter = chr(64 + column_index)
            summary.column_dimensions[column_letter].width = width
            summary.cell(1, column_index).alignment = Alignment(wrap_text=True, vertical="center")
        used_sheet_names = {tr("汇总", "Summary"), tr("说明", "Metadata")}
        mappings: list[tuple[str, str, str]] = []
        for index, row in enumerate(batch_rows, start=1):
            sample_id = f"S{index:03d}"
            plot_sheet_name = ""
            plot_status = tr("未导入，未生成绘图表", "No plot sheet because the file could not be imported.")
            if row.data is not None:
                plot_sheet_name = _batch_sheet_name(index, row, used_sheet_names)
                plot_sheet = workbook.create_sheet(plot_sheet_name)
                plot_sheet.append(["Potential (V)", "log10[j/(mA cm^-2)]"])
                for cell in plot_sheet[1]:
                    cell.font = Font(bold=True)
                plot_sheet.freeze_panes = "A2"
                plot_sheet.column_dimensions["A"].width = 16
                plot_sheet.column_dimensions["B"].width = 30
                try:
                    potentials, log_j = select_plot_data(row.data, row.area_cm2, (low, high))
                except TafelError as exc:
                    plot_status = tr(f"未导出数据：{exc}", f"No data exported: {exc}")
                else:
                    for potential, log_value in zip(potentials, log_j, strict=True):
                        plot_sheet.append([float(potential), float(log_value)])
                    plot_status = tr(f"{len(potentials)} 行", f"{len(potentials)} rows")
                mappings.append((sample_id, row.source_path, plot_sheet_name))
            result = row.result
            cathodic = result.cathodic if result is not None else None
            anodic = result.anodic if result is not None else None
            summary.append([
                sample_id, _safe_excel_text(row.sample_name), _safe_excel_text(row.source_path),
                _safe_excel_text(_batch_status_text(row.status)), _safe_excel_text(row.error), row.area_cm2,
                row.cathodic_range_v[0], row.cathodic_range_v[1], row.anodic_range_v[0], row.anodic_range_v[1],
                result.equilibrium_potential_v if result else None,
                result.log_j0 if result else None,
                result.j0_ma_cm2 if result else None,
                cathodic.slope if cathodic else None,
                cathodic.intercept if cathodic else None,
                cathodic.r_squared if cathodic else None,
                cathodic.count if cathodic else None,
                anodic.slope if anodic else None,
                anodic.intercept if anodic else None,
                anodic.r_squared if anodic else None,
                anodic.count if anodic else None,
                _safe_excel_text(plot_sheet_name), _safe_excel_text(plot_status),
                _safe_excel_text(row.metadata.experiment_date), _safe_excel_text(row.metadata.test_conditions),
                _safe_excel_text(row.metadata.reference_electrode), _safe_excel_text(row.metadata.notes),
            ])
            summary.cell(summary.max_row, 3).alignment = Alignment(wrap_text=True, vertical="top")
            summary.cell(summary.max_row, 5).alignment = Alignment(wrap_text=True, vertical="top")
        information = workbook.create_sheet(tr("说明", "Metadata"))
        information.append([tr("项目", "Field"), tr("值", "Value")])
        for cell in information[1]:
            cell.font = Font(bold=True)
        information.column_dimensions["A"].width = 24
        information.column_dimensions["B"].width = 70
        information.append([tr("批量绘图电位下限 (V)", "Batch plot lower potential (V)"), low])
        information.append([tr("批量绘图电位上限 (V)", "Batch plot upper potential (V)"), high])
        information.append([tr("绘图公式", "Plot formula"), tr("log10(abs(I) * 1000 / 此行面积 S)", "log10(abs(I) * 1000 / row area S)")])
        information.append([tr("映射", "Mapping"), tr("Sample、完整源路径和 Plot sheet 也在汇总表中逐行对应。", "See the summary for each sample's source path and plot sheet.")])
        for sample_id, source_path, plot_sheet_name in mappings:
            information.append([f"{sample_id} → {plot_sheet_name}", source_path])
        for sheet_row in information.iter_rows(min_col=2, max_col=2):
            sheet_row[0].alignment = Alignment(wrap_text=True, vertical="top")
        workbook.save(temporary_path)
        workbook.close()
        workbook = None
        os.replace(temporary_path, target)
        temporary_path = None
        return len(batch_rows)
    except (OSError, ValueError) as exc:
        raise TafelError(tr(f"无法写入批量 Excel 文件（请确认目录可写且文件未被 Excel 打开）：{target}", f"Could not write the batch Excel file. Check that the directory is writable and the file is closed in Excel: {target}")) from exc
    finally:
        if workbook is not None:
            workbook.close()
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def _fit_branch(
    name: str,
    potentials: np.ndarray,
    log_j: np.ndarray,
    potential_range: tuple[float, float],
    expected_slope_sign: int,
    *, native: bool = True,
) -> LinearFit:
    low, high = _validate_range(name, potential_range)
    if native:
        fitted = compute_native.fit(potentials, log_j, low, high, expected_slope_sign)
        if fitted is not None:
            return LinearFit(*fitted, low, high)
    selected = (potentials >= low) & (potentials <= high)
    x = potentials[selected]
    y = log_j[selected]
    distinct = np.unique(x)
    if len(x) < 3 or len(distinct) < 3:
        raise TafelError(tr("{name}区间至少需要 3 个不同电位点；当前为 {count} 个。", "The {name} range requires at least 3 distinct potentials; found {count}.").format(name=tr(name, {"阴极": "cathodic", "阳极": "anodic"}.get(name, name)), count=len(distinct)))
    x_scale = max(float(np.max(np.abs(x))), 1.0)
    y_scale = max(float(np.max(np.abs(y))), 1.0)
    if np.ptp(x) <= np.finfo(float).eps * x_scale * 64:
        raise TafelError(tr("{name}区间电位跨度过小，拟合不稳定。", "The {name} range is too narrow for a stable fit.").format(name=tr(name, {"阴极": "cathodic", "阳极": "anodic"}.get(name, name))))
    centered_y = y - np.mean(y)
    if float(np.linalg.norm(centered_y)) <= np.finfo(float).eps * y_scale * math.sqrt(len(y)) * 64:
        raise TafelError(tr(f"{name}区间的 log(j) 近似恒定，无法进行稳定的 Tafel 拟合。", f"The {name} range has nearly constant log(j). A stable Tafel fit is unavailable."))
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", np.exceptions.RankWarning)
            slope, intercept = np.polyfit(x, y, 1)
    except (np.linalg.LinAlgError, ValueError, np.exceptions.RankWarning) as exc:
        raise TafelError(tr("{name}线性拟合失败：{error}", "The {name} linear fit failed: {error}").format(name=tr(name, {"阴极": "cathodic", "阳极": "anodic"}.get(name, name)), error=exc)) from exc
    predicted = slope * x + intercept
    residual_sum = float(np.sum((y - predicted) ** 2))
    total_sum = float(np.sum((y - np.mean(y)) ** 2))
    if total_sum <= np.finfo(float).eps * y_scale**2 * len(y) * 64:
        raise TafelError(tr(f"{name}区间的 log(j) 变化过小，R² 不稳定。", f"The {name} range has too little variation in log(j) for a stable R²."))
    r_squared = 1.0 - residual_sum / total_sum
    if not all(math.isfinite(value) for value in (slope, intercept, r_squared)):
        raise TafelError(tr(f"{name}拟合产生了非有限数。", f"The {name} fit returned non-finite values."))
    if (expected_slope_sign < 0 and slope >= 0) or (expected_slope_sign > 0 and slope <= 0):
        needed = tr("负", "negative") if expected_slope_sign < 0 else tr("正", "positive")
        raise TafelError(tr(f"{name}支路斜率应为{needed}值；请检查手动电位范围和数据符号。", f"The {name} branch slope should be {needed}. Check the potential ranges and current signs."))
    return LinearFit(float(slope), float(intercept), float(r_squared), int(len(x)), low, high)


def analyse_tafel(
    data: ParsedData,
    area_cm2: float,
    cathodic_range_v: tuple[float, float] = (-0.06, -0.03),
    anodic_range_v: tuple[float, float] = (0.03, 0.06),
) -> TafelResult:
    """Fit log10(abs(I) * 1000 / S) against potential in volts."""
    _validate_area(area_cm2)
    cathode = _validate_range(tr("阴极", "Cathodic"), cathodic_range_v)
    anode = _validate_range(tr("阳极", "Anodic"), anodic_range_v)
    if max(cathode[0], anode[0]) <= min(cathode[1], anode[1]):
        raise TafelError(tr("阴极和阳极手动电位范围不能重叠。", 'Cathodic and anodic ranges cannot overlap.'))
    log_j = calculate_log_current_density(data, area_cm2)
    cathodic_fit = _fit_branch(tr("阴极", "Cathodic"), data.potentials_v, log_j, cathode, -1)
    anodic_fit = _fit_branch(tr("阳极", "Anodic"), data.potentials_v, log_j, anode, 1)
    crossing = compute_native.intersection(cathodic_fit, anodic_fit)
    if crossing is not None:
        return TafelResult(cathodic_fit, anodic_fit, *crossing, log_j)
    denominator = cathodic_fit.slope - anodic_fit.slope
    scale = max(abs(cathodic_fit.slope), abs(anodic_fit.slope), 1.0)
    if not math.isfinite(denominator) or abs(denominator) <= np.finfo(float).eps * scale * 32:
        raise TafelError(tr("两条拟合线近似平行，无法稳定计算交点。", 'The fit lines are nearly parallel; the intersection is unstable.'))
    equilibrium = (anodic_fit.intercept - cathodic_fit.intercept) / denominator
    log_j0 = cathodic_fit.slope * equilibrium + cathodic_fit.intercept
    if not math.isfinite(equilibrium) or not math.isfinite(log_j0):
        raise TafelError(tr("交点计算产生了非有限数。", 'The calculated intersection is non-finite.'))
    try:
        j0 = 10.0**log_j0
    except OverflowError as exc:
        raise TafelError(tr("交换电流密度溢出，无法显示。", 'Exchange current density overflowed.')) from exc
    if not math.isfinite(j0) or j0 == 0.0:
        raise TafelError(tr("交换电流密度上溢或下溢，无法显示。", 'Exchange current density overflowed or underflowed.'))
    return TafelResult(cathodic_fit, anodic_fit, float(equilibrium), float(log_j0), float(j0), log_j)


def automatic_tafel_ranges(data: ParsedData, area_cm2: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """Choose reproducible broad linear segments on signed branches; inspect before use.

    Current sign and the minimum absolute current separate the two branches.
    Candidate intervals must contain at least five distinct potentials, cover at
    least 20% of the search region and have R² >= 0.98 with the expected slope.
    For dense scans the search region is 10–25% of each branch from crossover.
    """
    log_j = calculate_log_current_density(data, area_cm2)
    potentials = data.potentials_v
    currents = data.currents_a
    pivot = float(potentials[int(np.argmin(np.abs(currents)))])
    chosen = []
    # CHI instruments may report either sign convention; infer it locally on
    # the low-potential side, then require the opposite sign on the high side.
    left_currents = currents[potentials < pivot]
    if not len(left_currents):
        raise TafelError(tr("自动拟合失败：电流最小值不在两支路之间，请手动选择区间。", 'Automatic fit failed: the minimum current is not between the branches. Select ranges manually.'))
    left_sign = np.sign(np.median(left_currents))
    if left_sign == 0:
        raise TafelError(tr("自动拟合失败：无法识别支路电流符号，请手动选择区间。", 'Automatic fit failed: branch current signs are unclear. Select ranges manually.'))
    for name, mask, sign in (
        (tr("阴极", "Cathodic"), (potentials < pivot) & (np.sign(currents) == left_sign), -1),
        (tr("阳极", "Anodic"), (potentials > pivot) & (np.sign(currents) == -left_sign), 1),
    ):
        values = np.unique(potentials[mask])
        # Prefer the near-equilibrium part of each branch, excluding the
        # immediate crossover and far tails. Short datasets retain their full
        # branch when this proportional window lacks five points.
        if len(values) >= 5:
            distances = np.abs(values - pivot)
            limit = float(np.max(distances))
            near = values[(distances >= 0.10 * limit) & (distances <= 0.25 * limit)]
            if len(near) >= 5:
                values = near
        if len(values) < 5:
            raise TafelError(tr("自动拟合失败：{name}支路少于 5 个不同电位点，请手动选择区间。", "Automatic fit failed: fewer than 5 distinct potentials in the {name} branch. Select a range manually.").format(name=tr(name, {"阴极": "cathodic", "阳极": "anodic"}.get(name, name))))
        minimum = max(5, int(math.ceil(len(values) * 0.2)))
        indices = np.unique(np.linspace(0, len(values) - 1, min(len(values), 31), dtype=int))
        candidate = compute_native.candidate(potentials, log_j, mask, values, indices, minimum, sign)
        if candidate is not None:
            chosen.append(candidate)
            continue
        best = None
        for left in indices:
            for right in indices:
                if right - left + 1 < minimum:
                    continue
                low, high = float(values[left]), float(values[right])
                in_range = (potentials >= low) & (potentials <= high)
                if np.any(in_range & ~mask):
                    continue
                try:
                    fit = _fit_branch(name, potentials, log_j, (low, high), sign, native=False)
                except TafelError:
                    continue
                if fit.r_squared < 0.98:
                    continue
                coverage = (high - low) / max(float(values[-1] - values[0]), np.finfo(float).eps)
                score = fit.r_squared + 0.01 * coverage
                if best is None or score > best[0]:
                    best = (score, (low, high))
        if best is None:
            raise TafelError(tr("自动拟合失败：{name}支路没有满足 R²≥0.98 的足够宽线性区间，请手动选择。", "Automatic fit failed: the {name} branch has no sufficiently broad region with R² ≥ 0.98. Select manually.").format(name=tr(name, {"阴极": "cathodic", "阳极": "anodic"}.get(name, name))))
        chosen.append(best[1])
    return chosen[0], chosen[1]


def fit_quality_summary(data: ParsedData, result: TafelResult, *, rich_text: bool = False) -> str:
    """Explain fit coverage without applying an automatic quality judgement."""
    potentials = np.asarray(data.potentials_v, dtype=float)
    data_low = float(np.min(potentials))
    data_high = float(np.max(potentials))
    intersection = result.equilibrium_potential_v

    def distance_to_range(value: float, bounds: tuple[float, float]) -> float:
        low, high = sorted(bounds)
        return max(low - value, 0.0, value - high)

    cathodic_bounds = (result.cathodic.potential_low_v, result.cathodic.potential_high_v)
    anodic_bounds = (result.anodic.potential_low_v, result.anodic.potential_high_v)
    cathodic_low, cathodic_high = sorted(cathodic_bounds)
    anodic_low, anodic_high = sorted(anodic_bounds)
    if data_low <= intersection <= data_high:
        intersection_location = tr(
            "交点位于全部数据电位范围内 [{low:.6g}, {high:.6g}] V。",
            "Intersection lies within the data range [{low:.6g}, {high:.6g}] V.",
        ).format(low=data_low, high=data_high)
    elif intersection < data_low:
        intersection_location = tr(
            "交点低于全部数据电位范围 [{low:.6g}, {high:.6g}] V，相距 {distance:.6g} V。",
            "Intersection is {distance:.6g} V below the data range [{low:.6g}, {high:.6g}] V.",
        ).format(low=data_low, high=data_high, distance=data_low - intersection)
    else:
        intersection_location = tr(
            "交点高于全部数据电位范围 [{low:.6g}, {high:.6g}] V，相距 {distance:.6g} V。",
            "Intersection is {distance:.6g} V above the data range [{low:.6g}, {high:.6g}] V.",
        ).format(low=data_low, high=data_high, distance=intersection - data_high)
    if cathodic_high < anodic_low:
        in_gap = cathodic_high <= intersection <= anodic_low
    elif anodic_high < cathodic_low:
        in_gap = anodic_high <= intersection <= cathodic_low
    else:
        in_gap = False
    intersection_interpretation = (
        tr("交点位于阴极与阳极手动区间之间；这是两支拟合线正常的外推相交位置，不单独作为错误。",
           "The intersection lies between the selected ranges; extrapolation into this gap is not itself an error.")
        if in_gap else tr("交点未落在两个手动区间的间隙内；请结合曲线形状和人工选区判断。",
                          "The intersection lies outside the gap between selected ranges; review the curve and ranges.")
    )
    lines = [
        tr("拟合质量提示（仅供人工判断；不会按 R² 自动判定好坏，结果依赖手动选区）：",
           "Fit quality (for review; R² alone does not determine quality, and results depend on the selected ranges):"),
        tr("阴极：n={n}，R²={r2:.5f}，手动区间 [{low:.6g}, {high:.6g}] V。",
           "Cathodic: n={n}, R²={r2:.5f}, selected range [{low:.6g}, {high:.6g}] V.").format(
               n=result.cathodic.count, r2=result.cathodic.r_squared, low=cathodic_low, high=cathodic_high),
        tr("阳极：n={n}，R²={r2:.5f}，手动区间 [{low:.6g}, {high:.6g}] V。",
           "Anodic: n={n}, R²={r2:.5f}, selected range [{low:.6g}, {high:.6g}] V.").format(
               n=result.anodic.count, r2=result.anodic.r_squared, low=anodic_low, high=anodic_high),
        intersection_location,
        tr("交点相对阴极选区的外推距离：{c:.6g} V；相对阳极选区的外推距离：{a:.6g} V。",
           "Extrapolation distance to intersection: cathodic {c:.6g} V; anodic {a:.6g} V.").format(
               c=distance_to_range(intersection, cathodic_bounds), a=distance_to_range(intersection, anodic_bounds)),
        intersection_interpretation,
        tr("导入{summary}", "Import: {summary}").format(summary=data.skipped_summary),
    ]
    return "<br>".join(lines) if rich_text else "\n".join(lines)


_PROJECT_MAX_POINTS = 1_000_000


def _project_number(value: object, field: str) -> float:
    if isinstance(value, bool):
        raise TafelError(tr(f"项目字段“{field}”必须是有限数值。", f"Project field “{field}” must be a finite number."))
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise TafelError(tr(f"项目字段“{field}”必须是有限数值。", f"Project field “{field}” must be a finite number.")) from exc
    if not math.isfinite(number):
        raise TafelError(tr(f"项目字段“{field}”必须是有限数值。", f"Project field “{field}” must be a finite number."))
    return number


def _project_count(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise TafelError(tr(f"项目字段“{field}”必须是非负整数。", f"Project field “{field}” must be a non-negative integer."))
    return value


def _project_text(value: object, field: str, *, maximum: int = 4096) -> str:
    if not isinstance(value, str) or len(value) > maximum:
        raise TafelError(tr(f"项目字段“{field}”格式无效。", f"Project field “{field}” is invalid."))
    return value


def _project_range(value: object, field: str) -> tuple[float, float]:
    if not isinstance(value, list) or len(value) != 2:
        raise TafelError(tr(f"项目字段“{field}”必须包含两个电位。", f"Project field “{field}” must contain two potentials."))
    return _validate_range(field, (_project_number(value[0], field), _project_number(value[1], field)))


def _parsed_data_hash(data: ParsedData) -> str:
    """Hash the embedded numerical snapshot, not a mutable source file path."""
    digest = hashlib.sha256()
    for values in (data.potentials_v, data.currents_a):
        array = np.ascontiguousarray(values, dtype="<f8")
        digest.update(len(array).to_bytes(8, "little", signed=False))
        digest.update(array.tobytes())
    for value in (data.source_name, data.skipped_zero, data.skipped_nonfinite, data.skipped_malformed):
        digest.update(str(value).encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def serialise_parsed_data(data: ParsedData) -> dict[str, object]:
    """Encode a validated parsed-data snapshot as JSON primitives."""
    return {
        "source_name": data.source_name,
        "potentials_v": [float(value) for value in data.potentials_v],
        "currents_a": [float(value) for value in data.currents_a],
        "skipped_zero": data.skipped_zero,
        "skipped_nonfinite": data.skipped_nonfinite,
        "skipped_malformed": data.skipped_malformed,
        "sha256": _parsed_data_hash(data),
    }


def deserialise_parsed_data(payload: object) -> ParsedData:
    """Decode an embedded snapshot while retaining parser-level invariants."""
    if not isinstance(payload, dict):
        raise TafelError(tr("项目中的嵌入数据格式无效。", "The embedded project data is invalid."))
    source_name = _project_text(payload.get("source_name"), "source_name", maximum=1024)
    potentials = payload.get("potentials_v")
    currents = payload.get("currents_a")
    if not isinstance(potentials, list) or not isinstance(currents, list) or not potentials:
        raise TafelError(tr("项目中的嵌入数据缺少有效电位/电流数组。", "The embedded project data lacks valid potential and current arrays."))
    if len(potentials) != len(currents) or len(potentials) > _PROJECT_MAX_POINTS:
        raise TafelError(tr("项目中的嵌入数据长度无效或过大。", "The embedded project data has an invalid length or is too large."))
    potential_values = np.asarray([_project_number(value, "potentials_v") for value in potentials], dtype=float)
    current_values = np.asarray([_project_number(value, "currents_a") for value in currents], dtype=float)
    if np.any(current_values == 0):
        raise TafelError(tr("项目中的嵌入数据包含零电流。", "The embedded project data contains zero current."))
    _reject_ambiguous_sweeps(potential_values)
    data = ParsedData(
        potential_values,
        current_values,
        source_name,
        _project_count(payload.get("skipped_zero"), "skipped_zero"),
        _project_count(payload.get("skipped_nonfinite"), "skipped_nonfinite"),
        _project_count(payload.get("skipped_malformed"), "skipped_malformed"),
    )
    expected_hash = payload.get("sha256")
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        raise TafelError(tr("项目中的嵌入数据缺少有效校验指纹。", "The embedded project data lacks a valid checksum."))
    if _parsed_data_hash(data) != expected_hash:
        raise TafelError(tr("项目中的嵌入数据校验失败，文件可能已损坏。", "The embedded project data failed its checksum. The file may be damaged."))
    return data


def _serialise_fit(fit: LinearFit) -> dict[str, object]:
    return {
        "slope": fit.slope,
        "intercept": fit.intercept,
        "r_squared": fit.r_squared,
        "count": fit.count,
        "potential_low_v": fit.potential_low_v,
        "potential_high_v": fit.potential_high_v,
    }


def serialise_result_signature(result: TafelResult) -> dict[str, object]:
    """Store numerical evidence that a restored result must reproduce exactly."""
    return {
        "equilibrium_potential_v": result.equilibrium_potential_v,
        "log_j0": result.log_j0,
        "j0_ma_cm2": result.j0_ma_cm2,
        "cathodic": _serialise_fit(result.cathodic),
        "anodic": _serialise_fit(result.anodic),
    }


def _validate_fit_signature(value: object, field: str) -> dict[str, float | int]:
    if not isinstance(value, dict):
        raise TafelError(tr(f"项目中的 {field} 拟合结果无效。", f"The saved {field} fit is invalid."))
    count = _project_count(value.get("count"), f"{field}.count")
    if count < 3:
        raise TafelError(tr(f"项目中的 {field} 拟合点数无效。", f"The saved {field} fit has an invalid point count."))
    low, high = _project_range([value.get("potential_low_v"), value.get("potential_high_v")], field)
    signature: dict[str, float | int] = {
        "slope": _project_number(value.get("slope"), f"{field}.slope"),
        "intercept": _project_number(value.get("intercept"), f"{field}.intercept"),
        "r_squared": _project_number(value.get("r_squared"), f"{field}.r_squared"),
        "count": count,
        "potential_low_v": low,
        "potential_high_v": high,
    }
    if not -1e-8 <= float(signature["r_squared"]) <= 1.0000001:
        raise TafelError(tr(f"项目中的 {field} R² 无效。", f"The saved {field} fit has an invalid R²."))
    return signature


def _validated_result_signature(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TafelError(tr("项目中的拟合结果无效。", "The saved fit result is invalid."))
    signature = {
        "equilibrium_potential_v": _project_number(value.get("equilibrium_potential_v"), "equilibrium_potential_v"),
        "log_j0": _project_number(value.get("log_j0"), "log_j0"),
        "j0_ma_cm2": _project_number(value.get("j0_ma_cm2"), "j0_ma_cm2"),
        "cathodic": _validate_fit_signature(value.get("cathodic"), "cathodic"),
        "anodic": _validate_fit_signature(value.get("anodic"), "anodic"),
    }
    if signature["j0_ma_cm2"] <= 0:
        raise TafelError(tr("项目中的交换电流密度无效。", "The saved exchange current density is invalid."))
    return signature


def result_matches_signature(result: TafelResult, saved_signature: object) -> bool:
    """Ensure restored calculations are not silently treated as current results."""
    expected = _validated_result_signature(saved_signature)
    actual = serialise_result_signature(result)
    for key in ("equilibrium_potential_v", "log_j0", "j0_ma_cm2"):
        if not math.isclose(float(actual[key]), float(expected[key]), rel_tol=2e-10, abs_tol=1e-12):
            return False
    for branch in ("cathodic", "anodic"):
        expected_fit = expected[branch]
        actual_fit = actual[branch]
        assert isinstance(expected_fit, dict) and isinstance(actual_fit, dict)
        if actual_fit["count"] != expected_fit["count"]:
            return False
        for key in ("slope", "intercept", "r_squared", "potential_low_v", "potential_high_v"):
            if not math.isclose(float(actual_fit[key]), float(expected_fit[key]), rel_tol=2e-10, abs_tol=1e-12):
                return False
    return True


# Qt and matplotlib UI code remains below the pure analysis functions.
from PyQt6.QtCore import QMimeData, QPoint, QPointF, QSignalBlocker, QThread, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
import matplotlib
from matplotlib import font_manager
from matplotlib.figure import Figure
from tafel_canvas import TafelFigureCanvas as FigureCanvasQTAgg, TafelNavigationToolbar
from tafel_ui import NoWheelDoubleSpinBox, style_button, style_status, style_window


_CJK_FONT_CANDIDATES = ("Microsoft YaHei", "SimHei", "SimSun")
_AVAILABLE_FONT_NAMES = {font.name for font in font_manager.fontManager.ttflist}
_HAS_CJK_FONT = any(font in _AVAILABLE_FONT_NAMES for font in _CJK_FONT_CANDIDATES)
matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False

# Keep scientific notation in the charts under Matplotlib's math renderer.
# This avoids literal ``^-2``/``_0`` text and still coexists with the Chinese
# labels configured above.
PLOT_LOG_CURRENT_DENSITY_LABEL = r"$\log_{10}\!\left[j/(\mathrm{mA}\,\mathrm{cm}^{-2})\right]$"
PLOT_INTERSECTION_LABEL = r"$E_{\mathrm{eq}}$ / $j_0$"


class HelpDialog(QDialog):
    """Read-only, scrollable help that remains available in the bundled EXE."""

    def __init__(self, page: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        if page not in {"quick_start", "about"}:
            raise ValueError(tr(f"未知帮助页面：{page}", f"Unknown help page: {page}"))
        self.page = page
        self.setWindowTitle(tr("快速开始", "Quick Start") if page == "quick_start" else tr("关于 {name}", "About {name}").format(name=APP_NAME))
        self.resize(690, 460)
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setReadOnly(True)
        self.browser.setOpenExternalLinks(False)
        self.browser.setOpenLinks(False)
        self.browser.setHtml(quick_start_html() if page == "quick_start" else about_html())
        layout.addWidget(self.browser, 1)
        self.link_status = QLabel(tr("链接可选择并复制；本窗口不会自动打开网页、发送信息或执行链接。", 'Links can be selected and copied. This window does not open links automatically.'))
        self.link_status.setWordWrap(True)
        self.link_status.setObjectName("sectionHint")
        layout.addWidget(self.link_status)
        buttons = QHBoxLayout()
        self.close_button = QPushButton(tr("关闭", 'Close'))
        style_button(self.close_button, "secondary")
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)
        self.close_button.clicked.connect(self.accept)
        self.browser.anchorClicked.connect(self._link_clicked)

    def _link_clicked(self, url: QUrl) -> None:
        self.link_status.setText(tr("链接未自动打开：{url}。可选择文字并复制到需要的位置。", "Link not opened automatically: {url}. Select and copy it if needed.").format(url=url.toString()))

    def retranslate_language(self):
        scroll = self.browser.verticalScrollBar()
        position = scroll.value()
        self.browser.setHtml(quick_start_html() if self.page == "quick_start" else about_html())
        scroll.setValue(position)



class ExperimentMetadataDialog(QDialog):
    """Small explicit editor for provenance text; it has no calculation controls."""

    def __init__(self, metadata: ExperimentMetadata, source_path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._source_path = source_path
        self.setWindowTitle(tr("编辑实验信息", 'Edit experiment information'))
        self.resize(480, 440)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("原始文件/路径（只读）：\n{path}", "Original file/path (read only):\n{path}").format(path=source_path)))
        form = QFormLayout()
        self.sample_name = QLineEdit(metadata.sample_name)
        self.experiment_date = QLineEdit(metadata.experiment_date)
        self.test_conditions = QTextEdit(metadata.test_conditions); self.test_conditions.setMaximumHeight(68)
        self.reference_electrode = QLineEdit(metadata.reference_electrode)
        self.notes = QTextEdit(metadata.notes); self.notes.setMaximumHeight(112)
        form.addRow(tr("样品名称", 'Sample name'), self.sample_name)
        form.addRow(tr("实验日期", 'Experiment date'), self.experiment_date)
        form.addRow(tr("测试条件", 'Test conditions'), self.test_conditions)
        form.addRow(tr("参考电极", 'Reference electrode'), self.reference_electrode)
        form.addRow(tr("备注", 'Notes'), self.notes)
        layout.addLayout(form)
        self.status = QLabel(tr("实验信息仅用于可追溯性；不会改变电流密度或拟合结果。", 'Experiment information is for traceability and does not change calculations.'))
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        cancel = QPushButton(tr("取消", 'Cancel'))
        save = QPushButton(tr("保存实验信息", 'Save experiment information'))
        style_button(cancel, "secondary"); style_button(save, "primary")
        buttons.addStretch(1); buttons.addWidget(cancel); buttons.addWidget(save)
        layout.addLayout(buttons)
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self._validate_and_accept)

    def metadata(self) -> ExperimentMetadata:
        return validate_experiment_metadata({
            "sample_name": self.sample_name.text(),
            "experiment_date": self.experiment_date.text(),
            "test_conditions": self.test_conditions.toPlainText(),
            "reference_electrode": self.reference_electrode.text(),
            "notes": self.notes.toPlainText(),
        }, self._source_path)

    def _validate_and_accept(self) -> None:
        try:
            self.metadata()
        except TafelError as exc:
            self.status.setText(str(exc))
            return
        self.accept()


class PublicationFigureExportDialog(QDialog):
    """A compact settings dialog shared by single and batch figure export."""

    def __init__(self, samples: Iterable[tuple[str, bool]], *, batch: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._samples = tuple(samples)
        self._batch = batch
        self.setWindowTitle(tr("导出论文图片", 'Export publication figure'))
        self.resize(510, 520 if batch else 390)
        layout = QVBoxLayout(self)
        settings_box = QGroupBox(tr("图片设置", 'Figure settings'))
        form = QFormLayout(settings_box)
        self.title_input = QLineEdit(tr("Tafel 曲线对比", "Tafel comparison") if batch else tr("Tafel 曲线", "Tafel curve"))
        self.x_label_input = QLineEdit("Potential E (V)")
        self.y_label_input = QLineEdit(PLOT_LOG_CURRENT_DENSITY_LABEL)
        self.width_input = QDoubleSpinBox(); self.width_input.setRange(1.0, 30.0); self.width_input.setDecimals(2); self.width_input.setValue(6.0); self.width_input.setSuffix(" in")
        self.height_input = QDoubleSpinBox(); self.height_input.setRange(1.0, 30.0); self.height_input.setDecimals(2); self.height_input.setValue(4.5); self.height_input.setSuffix(" in")
        self.font_size_input = QDoubleSpinBox(); self.font_size_input.setRange(5.0, 48.0); self.font_size_input.setDecimals(1); self.font_size_input.setValue(10.0); self.font_size_input.setSuffix(" pt")
        self.line_width_input = QDoubleSpinBox(); self.line_width_input.setRange(0.2, 12.0); self.line_width_input.setDecimals(1); self.line_width_input.setValue(1.6); self.line_width_input.setSuffix(" pt")
        self.format_combo = QComboBox()
        for image_format in SUPPORTED_FIGURE_FORMATS:
            self.format_combo.addItem(image_format.upper(), image_format)
        self.dpi_input = QDoubleSpinBox(); self.dpi_input.setRange(72, 1200); self.dpi_input.setDecimals(0); self.dpi_input.setValue(600); self.dpi_input.setSuffix(" dpi")
        self.show_data_check = QCheckBox(tr("显示原始 log(j) 曲线", 'Show measured log(j)')); self.show_data_check.setChecked(True)
        self.show_fit_check = QCheckBox(tr("显示可用的 Tafel 拟合线", 'Show available Tafel fits')); self.show_fit_check.setChecked(True)
        self.show_legend_check = QCheckBox(tr("显示图例", 'Show legend')); self.show_legend_check.setChecked(True)
        form.addRow(tr("图片标题", 'Figure title'), self.title_input)
        form.addRow(tr("横轴标题", 'X-axis title'), self.x_label_input)
        form.addRow(tr("纵轴标题", 'Y-axis title'), self.y_label_input)
        form.addRow(tr("图宽", 'Width'), self.width_input)
        form.addRow(tr("图高", 'Height'), self.height_input)
        form.addRow(tr("字号", 'Font size'), self.font_size_input)
        form.addRow(tr("线宽", 'Line width'), self.line_width_input)
        form.addRow(tr("格式", 'Format'), self.format_combo)
        form.addRow(tr("分辨率（PNG/TIFF 默认）", 'Resolution (PNG/TIFF default)'), self.dpi_input)
        form.addRow(self.show_data_check)
        form.addRow(self.show_fit_check)
        form.addRow(self.show_legend_check)
        layout.addWidget(settings_box)
        self.sample_table: QTableWidget | None = None
        if batch:
            sample_box = QGroupBox(tr("选择要比较的样品", 'Select samples to compare'))
            sample_layout = QVBoxLayout(sample_box)
            sample_layout.addWidget(QLabel(tr("有数据的未计算/失败行可导出原始 log(j) 曲线，但不会绘制拟合线。", 'Uncalculated or failed samples can be shown as measured curves without fits.')))
            self.sample_table = QTableWidget(len(self._samples), 2)
            self.sample_table.setHorizontalHeaderLabels([tr("导出", "Export"), tr("样品 / 当前状态", "Sample / current status")])
            self.sample_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.sample_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
            self.sample_table.setColumnWidth(0, 70)
            self.sample_table.setColumnWidth(1, 355)
            for index, (label, available) in enumerate(self._samples):
                check = QTableWidgetItem()
                check.setFlags(check.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                check.setCheckState(Qt.CheckState.Checked if available else Qt.CheckState.Unchecked)
                if not available:
                    check.setFlags(check.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                self.sample_table.setItem(index, 0, check)
                text = QTableWidgetItem(label if available else tr(f"{label}（无可用数据）", f"{label} (no usable data)"))
                if not available:
                    text.setFlags(text.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                self.sample_table.setItem(index, 1, text)
            sample_layout.addWidget(self.sample_table)
            layout.addWidget(sample_box, 1)
        self.status_label = QLabel(tr("PNG/TIFF 默认 600 dpi；PDF/SVG 为矢量格式。", 'PNG/TIFF default to 600 dpi; PDF/SVG are vector formats.'))
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        buttons = QHBoxLayout()
        self.next_button = QPushButton(tr("下一步：选择保存位置", 'Next: choose destination'))
        self.cancel_button = QPushButton(tr("取消", 'Cancel'))
        style_button(self.next_button, "export")
        style_button(self.cancel_button, "secondary")
        buttons.addStretch(1); buttons.addWidget(self.cancel_button); buttons.addWidget(self.next_button)
        layout.addLayout(buttons)
        self.next_button.clicked.connect(self._validate_and_accept)
        self.cancel_button.clicked.connect(self.reject)

    def settings(self) -> PublicationFigureSettings:
        return PublicationFigureSettings(
            title=self.title_input.text(),
            x_label=self.x_label_input.text() or "Potential E (V)",
            y_label=self.y_label_input.text() or PLOT_LOG_CURRENT_DENSITY_LABEL,
            width_in=self.width_input.value(), height_in=self.height_input.value(),
            font_size=self.font_size_input.value(), line_width=self.line_width_input.value(),
            show_data=self.show_data_check.isChecked(), show_fits=self.show_fit_check.isChecked(),
            show_legend=self.show_legend_check.isChecked(), dpi=int(self.dpi_input.value()),
        ).validated()

    def selected_indices(self) -> list[int]:
        if self.sample_table is None:
            return []
        return [index for index, (_, available) in enumerate(self._samples) if available and self.sample_table.item(index, 0).checkState() == Qt.CheckState.Checked]

    def image_format(self) -> str:
        return str(self.format_combo.currentData())

    def _validate_and_accept(self) -> None:
        try:
            self.settings()
            if self._batch and not self.selected_indices():
                raise PlotExportError(tr("请至少选择一个有可用数据的样品。", "Select at least one sample with usable data."))
        except PlotExportError as exc:
            self.status_label.setText(str(exc))
            return
        self.accept()


def _choose_figure_destination(parent: QWidget, image_format: str, suggested_name: str) -> Path | None:
    """Ask for a figure path and protect an existing normalized destination."""
    filters = tr("PNG 图片 (*.png);;TIFF 图片 (*.tiff *.tif);;PDF 文件 (*.pdf);;SVG 图片 (*.svg)", "PNG image (*.png);;TIFF image (*.tiff *.tif);;PDF file (*.pdf);;SVG image (*.svg)")
    path, _ = QFileDialog.getSaveFileName(parent, tr("导出论文图片", 'Export publication figure'), suggested_name, filters)
    if not path:
        return None
    target = normalise_figure_path(path, image_format)
    if target.exists():
        answer = QMessageBox.question(
            parent, tr("确认覆盖", 'Confirm overwrite'), tr(f"{target.name} 已存在。是否覆盖？", f"{target.name} already exists. Replace it?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return None
    return target


class ManualRangeSelector:
    """A small, explicit drag selector for one manual Tafel branch at a time.

    It intentionally does not infer a Tafel region.  A selection is only
    committed after a left-button drag produces at least three *different*
    potential points, the same prerequisite used by :func:`_fit_branch`.
    Keeping this logic outside the plot redraw also lets a user pan or zoom
    with Matplotlib's standard toolbar without a selector stealing that drag.
    """

    _BRANCH_LABELS = {"cathodic": "阴极", "anodic": "阳极"}
    _BRANCH_COLORS = {"cathodic": "#d95f0e", "anodic": "#1b9e77"}

    @classmethod
    def branch_label(cls, branch: str) -> str:
        return tr(cls._BRANCH_LABELS[branch], branch)

    def __init__(
        self,
        canvas: FigureCanvasQTAgg,
        axes: Any,
        potentials: callable,
        apply_range: callable,
        message: callable,
        mode_changed: callable,
    ) -> None:
        self.canvas = canvas
        self.axes = axes
        self._potentials = potentials
        self._apply_range = apply_range
        self._message = message
        self._mode_changed = mode_changed
        self.active_branch: str | None = None
        self._start_x: float | None = None
        self._preview_patch: Any | None = None
        self._press_cid = canvas.mpl_connect("button_press_event", self._on_press)
        self._motion_cid = canvas.mpl_connect("motion_notify_event", self._on_motion)
        self._release_cid = canvas.mpl_connect("button_release_event", self._on_release)
        self._key_cid = canvas.mpl_connect("key_press_event", self._on_key_press)

    @staticmethod
    def _finite_x(event: Any) -> float | None:
        if event.xdata is None:
            return None
        try:
            value = float(event.xdata)
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    def _toolbar_is_active(self) -> bool:
        toolbar = getattr(self.canvas, "toolbar", None)
        return bool(toolbar is not None and getattr(toolbar, "mode", ""))

    def activate(self, branch: str) -> bool:
        if branch not in self._BRANCH_LABELS:
            raise ValueError(tr(f"未知的手动选择分支：{branch}", f"Unknown selection branch: {branch}"))
        potentials = self._potentials()
        if potentials is None or len(potentials) < 3:
            self._message(tr("当前没有足够的有效数据；请先导入包含至少 3 个电位点的文件。", 'Not enough data. Import a file with at least three potential points.'))
            return False
        self._clear_drag_preview()
        self.active_branch = branch
        self._mode_changed(branch)
        self._message(tr("图上框选：正在选择{label}区间。拖动鼠标；Esc 或“取消框选”可放弃。",
                         "Selecting the {label} range. Drag on the plot or press Esc to cancel.")
                      .format(label=self.branch_label(branch)))
        return True

    def cancel(self, message: str | None = None) -> None:
        was_active = self.active_branch is not None or self._start_x is not None
        self._clear_drag_preview()
        self.active_branch = None
        self._mode_changed(None)
        if was_active:
            if message is None:
                message = tr("已取消图上框选；数值范围未修改。", "Selection canceled. The range is unchanged.")
            self._message(message)

    def axes_redrawn(self) -> None:
        """Forget a preview patch that was removed by ``Axes.clear``."""
        self._preview_patch = None
        self._start_x = None

    def _clear_drag_preview(self) -> None:
        self._start_x = None
        if self._preview_patch is not None:
            try:
                self._preview_patch.remove()
            except (ValueError, NotImplementedError):
                pass
        self._preview_patch = None
        self.canvas.draw_idle()

    def _show_preview(self, first: float, second: float) -> None:
        low, high = sorted((first, second))
        if self._preview_patch is not None:
            try:
                self._preview_patch.remove()
            except (ValueError, NotImplementedError):
                pass
        branch = self.active_branch or "cathodic"
        self._preview_patch = self.axes.axvspan(
            low,
            high,
            color=self._BRANCH_COLORS[branch],
            alpha=0.22,
            zorder=5,
        )
        self.canvas.draw_idle()

    def _on_press(self, event: Any) -> None:
        if self.active_branch is None or getattr(event, "button", None) != 1:
            return
        if self._toolbar_is_active():
            self._message(tr("缩放/平移工具正在使用；请先在工具栏中退出后再框选。", 'Turn off zoom or pan before selecting a range.'))
            return
        if event.inaxes is not self.axes:
            return
        value = self._finite_x(event)
        if value is None:
            return
        self._clear_drag_preview()
        self._start_x = value
        self._show_preview(value, value)

    def _on_motion(self, event: Any) -> None:
        if self._start_x is None or self.active_branch is None or event.inaxes is not self.axes:
            return
        if self._toolbar_is_active():
            return
        value = self._finite_x(event)
        if value is not None:
            self._show_preview(self._start_x, value)

    def _on_release(self, event: Any) -> None:
        if self._start_x is None or self.active_branch is None or getattr(event, "button", None) != 1:
            return
        branch = self.active_branch
        start = self._start_x
        self._clear_drag_preview()
        if self._toolbar_is_active() or event.inaxes is not self.axes:
            return
        end = self._finite_x(event)
        if end is None:
            return
        low, high = sorted((start, end))
        potentials = self._potentials()
        if potentials is None:
            self._message(tr("当前没有可选择的数据；数值范围未修改。", 'No data available for selection; the range was not changed.'))
            return
        selected = potentials[(potentials >= low) & (potentials <= high)]
        count = len(np.unique(selected))
        if count < 3:
            self._message(tr("{label}框选区间只有 {count} 个不同电位点；至少需要 3 个，数值范围未修改。",
                             "The {label} selection contains {count} distinct potentials. Select at least three.")
                          .format(label=self.branch_label(branch), count=count))
            return
        self.active_branch = None
        self._mode_changed(None)
        self._apply_range(branch, low, high)

    def _on_key_press(self, event: Any) -> None:
        if str(getattr(event, "key", "")).lower() in {"escape", "esc"}:
            self.cancel()


def _resource_directory() -> Path:
    """Return the source directory or PyInstaller's extracted data directory."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _app_icon() -> QIcon:
    return QIcon(str(_resource_directory() / "design" / "EchemSpan.ico"))


class BatchAnalysisDialog(QDialog):
    """A per-file-parameter batch workspace kept separate from the main plot."""

    TABLE_HEADERS = ["文件名", "状态", "Eₑq (V)", "log(j₀)", "j₀ (mA cm⁻²)", "阴极 R²", "阳极 R²", "源路径", "错误"]

    def __init__(
        self,
        area_cm2: float,
        cathodic_range_v: tuple[float, float],
        anodic_range_v: tuple[float, float],
        plot_range_v: tuple[float, float],
        parent: QWidget | None = None,
        preset_store: ParameterPresetStore | None = None,
    ) -> None:
        super().__init__(parent)
        self.preset_store = preset_store or ParameterPresetStore()
        self.rows: list[BatchAnalysisRow] = []
        # A modal TrendAnalysisDialog is short-lived.  Keep its JSON-safe state
        # here so a later project save still contains grouping and baseline.
        self.trend_project_state: dict[str, object] | None = None
        self.project_dirty = False
        self._busy = False
        self._selected_draft_dirty = False
        self._active_row_index: int | None = None
        self._restoring_project = False
        self.setAcceptDrops(True)
        self.setWindowTitle(tr("Tafel 批量分析", 'Tafel batch analysis'))
        self.resize(1200, 740)
        self._build_ui(area_cm2, cathodic_range_v, anodic_range_v, plot_range_v)
        style_window(self, self.findChild(QWidget, "batchControlPanel"))

    @staticmethod
    def _spin(value: float, minimum: float, maximum: float, decimals: int = 5) -> QDoubleSpinBox:
        control = NoWheelDoubleSpinBox()
        control.setRange(minimum, maximum)
        control.setDecimals(decimals)
        control.setSingleStep(0.001)
        control.setValue(value)
        return control

    def _build_ui(
        self,
        area_cm2: float,
        cathodic_range_v: tuple[float, float],
        anodic_range_v: tuple[float, float],
        plot_range_v: tuple[float, float],
    ) -> None:
        outer = QHBoxLayout(self)
        left = QWidget()
        left.setObjectName("batchControlPanel")
        left.setMinimumWidth(330)
        controls = QVBoxLayout(left)
        self.load_button = QPushButton(tr("导入文件 / 文件夹…", 'Import files / folder…'))
        self.import_hint = QLabel(tr("也可拖入文件或文件夹（含子文件夹 TXT）。", 'Files and folders can also be dropped here (including TXT files in subfolders).'))
        self.import_hint.setWordWrap(True)
        self.run_all_button = QPushButton(tr("运行全部", 'Run all'))
        self.run_selected_button = QPushButton(tr("计算选中行", 'Calculate selected'))
        self.trend_button = QPushButton(tr("趋势分析…", 'Trend analysis…'))
        style_button(self.load_button, "primary", tr("导入一个或多个 CHI 文件，或选择包含 TXT 的文件夹", 'Import CHI files or a folder containing TXT files'))
        style_button(self.run_all_button, "primary", tr("按每行保存的参数依次计算所有样品", 'Calculate each sample with its saved parameters'))
        style_button(self.run_selected_button, "secondary", tr("只计算当前选中的样品", 'Calculate only the selected sample'))
        style_button(self.trend_button, "accent", tr("比较批量拟合结果，查看分组趋势和基准差异", 'Compare fitted results, groups and baselines'))
        controls.addWidget(self.load_button)
        controls.addWidget(self.import_hint)
        controls.addWidget(self.run_all_button)
        controls.addWidget(self.run_selected_button)
        controls.addWidget(self.trend_button)

        management_box = QGroupBox(tr("批量结果管理", 'Batch results'))
        management_form = QFormLayout(management_box)
        self.status_filter = QComboBox()
        self.status_filter.addItem(tr("全部状态", 'All statuses'), "all")
        self.status_filter.addItem(tr("成功", 'Succeeded'), "success")
        self.status_filter.addItem(tr("失败", 'Failed'), "failed")
        self.status_filter.addItem(tr("待计算", 'Pending'), "pending")
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(tr("按文件名或来源路径搜索", 'Search file name or source path'))
        self.reload_selected_button = QPushButton(tr("重新导入选中样品", 'Reimport selected sample'))
        self.delete_selected_button = QPushButton(tr("从列表移除选中样品", 'Remove selected sample'))
        style_button(self.reload_selected_button, "secondary", tr("重新解析选中行的源文件；源数据改变时会要求确认", 'Reparse the source; confirm any changed data'))
        style_button(self.delete_selected_button, "secondary", tr("仅从本次分析列表移除，不会删除原始文件", 'Remove from the list without deleting the source'))
        management_form.addRow(tr("状态筛选", 'Filter status'), self.status_filter)
        management_form.addRow(tr("搜索", 'Search'), self.search_input)
        management_form.addRow(self.reload_selected_button)
        management_form.addRow(self.delete_selected_button)
        controls.addWidget(management_box)

        common_box = QGroupBox(tr("公共参数（应用到全部行）", 'Shared parameters (all rows)'))
        common_form = QFormLayout(common_box)
        self.common_area = self._spin(area_cm2, 0.000001, 1_000_000.0, 6)
        self.common_cathodic_low = self._spin(cathodic_range_v[0], -10, 10)
        self.common_cathodic_high = self._spin(cathodic_range_v[1], -10, 10)
        self.common_anodic_low = self._spin(anodic_range_v[0], -10, 10)
        self.common_anodic_high = self._spin(anodic_range_v[1], -10, 10)
        self.apply_common_button = QPushButton(tr("应用公共参数到全部行", 'Apply shared parameters to all'))
        style_button(self.apply_common_button, "secondary")
        common_form.addRow(tr("面积 S (cm²)", 'Area S (cm²)'), self.common_area)
        common_form.addRow(tr("阴极下限 (V)", 'Cathodic lower (V)'), self.common_cathodic_low)
        common_form.addRow(tr("阴极上限 (V)", 'Cathodic upper (V)'), self.common_cathodic_high)
        common_form.addRow(tr("阳极下限 (V)", 'Anodic lower (V)'), self.common_anodic_low)
        common_form.addRow(tr("阳极上限 (V)", 'Anodic upper (V)'), self.common_anodic_high)
        common_form.addRow(self.apply_common_button)
        controls.addWidget(common_box)

        template_box = QGroupBox(tr("参数模板（本机）", 'Parameter templates (local)'))
        template_form = QFormLayout(template_box)
        self.template_combo = QComboBox()
        self.template_combo.setProperty("userDataCombo", True)
        self.load_template_button = QPushButton(tr("加载到公共参数", 'Load shared parameters'))
        self.save_template_button = QPushButton(tr("保存当前公共参数…", 'Save shared parameters…'))
        self.delete_template_button = QPushButton(tr("删除选中模板", 'Delete selected template'))
        for button, tooltip in (
            (self.load_template_button, tr("只填入公共参数；仍须明确点击“应用公共参数到全部行”", 'Load shared parameters; explicitly apply them to all rows')),
            (self.save_template_button, tr("保存当前公共参数和批量导出范围到本机模板", 'Save shared parameters and export range locally')),
            (self.delete_template_button, tr("删除本机模板，不影响项目或原始数据", 'Delete the local template without changing projects or data')),
        ):
            style_button(button, "secondary", tooltip)
        self.template_status_label = QLabel(tr("模板：正在读取。", 'Templates: loading.'))
        self.template_status_label.setWordWrap(True)
        self.template_status_label.setObjectName("sectionHint")
        template_form.addRow(tr("命名模板", 'Template'), self.template_combo)
        template_form.addRow(self.load_template_button)
        template_form.addRow(self.save_template_button)
        template_form.addRow(self.delete_template_button)
        template_form.addRow(self.template_status_label)
        controls.addWidget(template_box)

        selected_box = QGroupBox(tr("选中行参数（仅该行）", 'Selected row parameters'))
        selected_form = QFormLayout(selected_box)
        self.selected_area = self._spin(area_cm2, 0.000001, 1_000_000.0, 6)
        self.selected_cathodic_low = self._spin(cathodic_range_v[0], -10, 10)
        self.selected_cathodic_high = self._spin(cathodic_range_v[1], -10, 10)
        self.selected_anodic_low = self._spin(anodic_range_v[0], -10, 10)
        self.selected_anodic_high = self._spin(anodic_range_v[1], -10, 10)
        self.apply_selected_button = QPushButton(tr("保存选中行参数", 'Save selected parameters'))
        self.edit_selected_metadata_button = QPushButton(tr("编辑选中样品实验信息…", 'Edit sample information…'))
        style_button(self.apply_selected_button, "secondary")
        style_button(self.edit_selected_metadata_button, "secondary", tr("编辑样品名称、日期、条件、参考电极和备注；不改变拟合", 'Edit provenance without changing the fit'))
        selection_widget = QWidget()
        self.range_selection_widget = selection_widget
        # A plain QWidget with only a layout can collapse to zero height in a
        # QFormLayout, causing the hint below it to paint over the buttons.
        selection_widget.setObjectName("rangeButtons")
        selection_widget.setFixedHeight(36)
        selection_layout = QHBoxLayout(selection_widget)
        selection_layout.setContentsMargins(0, 0, 0, 0)
        selection_layout.setSpacing(6)
        self.select_cathodic_button = QPushButton(tr("框选阴极", 'Cathodic'))
        self.select_anodic_button = QPushButton(tr("框选阳极", 'Anodic'))
        self.cancel_selection_button = QPushButton(tr("取消框选", 'Cancel'))
        for button, tooltip in (
            (self.select_cathodic_button, tr("在下方曲线图拖动以设置本行的阴极草稿区间", 'Drag to draft the selected row cathodic range')),
            (self.select_anodic_button, tr("在下方曲线图拖动以设置本行的阳极草稿区间", 'Drag to draft the selected row anodic range')),
            (self.cancel_selection_button, tr("放弃当前图上框选，不修改数值", 'Cancel the selection without changing values')),
        ):
            style_button(button, "secondary", tooltip)
        self.select_cathodic_button.setCheckable(True)
        self.select_anodic_button.setCheckable(True)
        selection_layout.addWidget(self.select_cathodic_button, 1)
        selection_layout.addWidget(self.select_anodic_button, 1)
        selection_layout.addWidget(self.cancel_selection_button, 1)
        self.selection_hint = QLabel(tr("图上框选：先选择一行；结果须点击“保存选中行参数”才生效。", 'Select a row and drag on the plot. Save row parameters to apply.'))
        self.selection_hint.setWordWrap(True)
        self.selection_hint.setObjectName("sectionHint")
        selected_form.addRow(tr("面积 S (cm²)", 'Area S (cm²)'), self.selected_area)
        selected_form.addRow(tr("阴极下限 (V)", 'Cathodic lower (V)'), self.selected_cathodic_low)
        selected_form.addRow(tr("阴极上限 (V)", 'Cathodic upper (V)'), self.selected_cathodic_high)
        selected_form.addRow(tr("阳极下限 (V)", 'Anodic lower (V)'), self.selected_anodic_low)
        selected_form.addRow(tr("阳极上限 (V)", 'Anodic upper (V)'), self.selected_anodic_high)
        selected_form.addRow(QLabel(tr("图上选择", 'Plot selection')))
        selected_form.addRow(selection_widget)
        selected_form.addRow(self.selection_hint)
        selected_form.addRow(self.apply_selected_button)
        selected_form.addRow(self.edit_selected_metadata_button)
        controls.addWidget(selected_box)

        export_box = QGroupBox(tr("批量导出", 'Batch export'))
        export_form = QFormLayout(export_box)
        self.batch_export_low = self._spin(plot_range_v[0], -10, 10)
        self.batch_export_high = self._spin(plot_range_v[1], -10, 10)
        self.batch_export_button = QPushButton(tr("导出批量结果 (.xlsx)", 'Export batch results (.xlsx)'))
        self.batch_figure_export_button = QPushButton(tr("导出样品对比图片…", 'Export comparison figure…'))
        style_button(self.batch_export_button, "export", tr("导出批量汇总和每个样品的绘图数据", 'Export a summary and plot data for each sample'))
        style_button(self.batch_figure_export_button, "export", tr("选择样品并导出论文级 Tafel 曲线对比图", 'Select samples and export a Tafel comparison figure'))
        export_form.addRow(tr("绘图下限 (V)", 'Plot lower limit (V)'), self.batch_export_low)
        export_form.addRow(tr("绘图上限 (V)", 'Plot upper limit (V)'), self.batch_export_high)
        export_form.addRow(self.batch_export_button)
        export_form.addRow(self.batch_figure_export_button)
        controls.addWidget(export_box)
        self.progress_label = QLabel(tr("请添加 CHI 文件。", 'Add CHI files.'))
        self.progress_label.setWordWrap(True)
        style_status(self.progress_label, "status")
        controls.addWidget(self.progress_label)
        self.selected_detail_label = QLabel(tr("选中行详情：无", 'Selected row: none'))
        self.selected_detail_label.setWordWrap(True)
        style_status(self.selected_detail_label, "source")
        controls.addWidget(self.selected_detail_label)
        controls.addStretch(1)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setWidget(left)
        left_scroll.setMinimumWidth(int(tr("345", "390")))
        left_scroll.setMaximumWidth(int(tr("385", "430")))
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(left_scroll)

        right_splitter = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(0, len(self.TABLE_HEADERS))
        self.table.setHorizontalHeaderLabels([tr("文件名", "File name"), tr("状态", "Status"), "Eₑq (V)", "log(j₀)", "j₀ (mA cm⁻²)", tr("阴极 R²", "Cathodic R²"), tr("阳极 R²", "Anodic R²"), tr("源路径", "Source path"), tr("错误", "Error")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setColumnWidth(0, 150)
        self.table.setColumnWidth(1, 90)
        self.table.setColumnWidth(7, 360)
        self.table.setColumnWidth(8, 300)
        right_splitter.addWidget(self.table)
        self.preview_figure = Figure(constrained_layout=True)
        self.preview_canvas = FigureCanvasQTAgg(self.preview_figure)
        self.preview_axes = self.preview_figure.add_subplot(111)
        self.preview_toolbar = TafelNavigationToolbar(self.preview_canvas, self)
        preview_panel = QWidget()
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(2)
        preview_layout.addWidget(self.preview_toolbar)
        preview_layout.addWidget(self.preview_canvas, 1)
        right_splitter.addWidget(preview_panel)
        right_splitter.setSizes([430, 360])
        outer.addWidget(right_splitter, 1)

        self.import_menu = QMenu(self)
        self.import_menu.addAction(tr("选择文件…", 'Choose files…'), self.choose_files)
        self.import_menu.addAction(tr("选择文件夹…", 'Choose folder…'), self.choose_folder)
        self.load_button.setMenu(self.import_menu)
        self.run_all_button.clicked.connect(self.run_all)
        self.run_selected_button.clicked.connect(self.run_selected)
        self.trend_button.clicked.connect(self.open_trend_analysis)
        self.apply_common_button.clicked.connect(self.apply_common)
        self.load_template_button.clicked.connect(self.load_template_to_common)
        self.save_template_button.clicked.connect(self.save_common_template)
        self.delete_template_button.clicked.connect(self.delete_common_template)
        self.apply_selected_button.clicked.connect(self.apply_selected)
        self.edit_selected_metadata_button.clicked.connect(self.edit_selected_metadata)
        self.batch_export_button.clicked.connect(self.export_batch)
        self.batch_figure_export_button.clicked.connect(self.export_batch_figure)
        self.status_filter.currentIndexChanged.connect(self._apply_table_filter)
        self.search_input.textChanged.connect(self._apply_table_filter)
        self.reload_selected_button.clicked.connect(self.reimport_selected)
        self.delete_selected_button.clicked.connect(self.delete_selected)
        self.table.itemSelectionChanged.connect(self.select_row)
        self.select_cathodic_button.clicked.connect(lambda: self._activate_plot_selector("cathodic"))
        self.select_anodic_button.clicked.connect(lambda: self._activate_plot_selector("anodic"))
        self.cancel_selection_button.clicked.connect(self._cancel_plot_selector)
        for control in (
            self.selected_area, self.selected_cathodic_low, self.selected_cathodic_high,
            self.selected_anodic_low, self.selected_anodic_high,
        ):
            control.valueChanged.connect(self.selected_parameters_changed)
        for control in (
            self.common_area, self.common_cathodic_low, self.common_cathodic_high,
            self.common_anodic_low, self.common_anodic_high,
            self.batch_export_low, self.batch_export_high,
        ):
            control.valueChanged.connect(self.common_or_export_parameters_changed)
        self.range_selector = ManualRangeSelector(
            self.preview_canvas,
            self.preview_axes,
            self._selected_row_potentials,
            self._apply_plot_selection,
            self._set_selection_hint,
            self._plot_selection_mode_changed,
        )
        self.refresh_templates()
        self._draw_preview(None)

    def _common_parameters(self) -> tuple[float, tuple[float, float], tuple[float, float]]:
        return (
            self.common_area.value(),
            (self.common_cathodic_low.value(), self.common_cathodic_high.value()),
            (self.common_anodic_low.value(), self.common_anodic_high.value()),
        )

    def _selected_parameters(self) -> tuple[float, tuple[float, float], tuple[float, float]]:
        return (
            self.selected_area.value(),
            (self.selected_cathodic_low.value(), self.selected_cathodic_high.value()),
            (self.selected_anodic_low.value(), self.selected_anodic_high.value()),
        )

    def _plot_range(self) -> tuple[float, float]:
        return self.batch_export_low.value(), self.batch_export_high.value()

    def refresh_templates(self, selected_name: str | None = None) -> None:
        """Refresh the local template chooser without changing analysis data."""
        current = selected_name or self.template_combo.currentData()
        blocker = QSignalBlocker(self.template_combo)
        self.template_combo.clear()
        try:
            templates = self.preset_store.list_templates()
        except PresetError as exc:
            self.template_status_label.setText(tr(f"模板提示：{exc}", f"Template notice: {exc}"))
            self.template_combo.addItem(tr("模板不可用", "Templates unavailable"), None)
        else:
            self.template_combo.addItem(tr("选择一个模板", 'Select a template'), None)
            for template in templates:
                self.template_combo.addItem(template.name, template)
            self.template_status_label.setText(tr("模板：仅在明确加载或保存时修改本机设置。", 'Templates: local settings change only when explicitly loaded or saved.'))
            if current:
                matching = self.template_combo.findData(current)
                if matching >= 0:
                    self.template_combo.setCurrentIndex(matching)
        del blocker

    def _current_template(self, name: str) -> ParameterTemplate:
        return ParameterTemplate(name, self.common_area.value(), (
            self.common_cathodic_low.value(), self.common_cathodic_high.value(),
        ), (
            self.common_anodic_low.value(), self.common_anodic_high.value(),
        ), self._plot_range())

    def load_template_to_common(self) -> None:
        if self._busy:
            return
        if self._selected_draft_dirty:
            self.show_error(tr("选中行参数尚未保存；请先保存或放弃草稿后再加载模板。", 'Save or discard the selected row draft before loading a template.'))
            return
        template = self.template_combo.currentData()
        if not isinstance(template, ParameterTemplate):
            self.show_error(tr("请先选择一个参数模板。", 'Select a parameter template first.'))
            return
        controls_and_values = (
            (self.common_area, template.area_cm2),
            (self.common_cathodic_low, template.cathodic_range_v[0]),
            (self.common_cathodic_high, template.cathodic_range_v[1]),
            (self.common_anodic_low, template.anodic_range_v[0]),
            (self.common_anodic_high, template.anodic_range_v[1]),
            (self.batch_export_low, template.export_range_v[0]),
            (self.batch_export_high, template.export_range_v[1]),
        )
        for control, value in controls_and_values:
            blocker = QSignalBlocker(control)
            control.setValue(value)
            del blocker
        self.project_dirty = True
        self.progress_label.setText(
            tr(f"已加载模板“{template.name}”到公共参数；尚未改动样品，请明确点击“应用公共参数到全部行”。", f"Loaded “{template.name}” into the common parameters. Apply the common parameters to update samples.")
        )

    def save_common_template(self) -> None:
        name, accepted = QInputDialog.getText(self, tr("保存参数模板", "Save parameter template"), tr("模板名称：", "Template name:"))
        if not accepted:
            return
        try:
            template = self._current_template(name)
            self.preset_store.save(template)
        except PresetError as exc:
            if tr("已存在", "Already exists") not in str(exc):
                self.show_error(str(exc))
                return
            answer = QMessageBox.question(
                self, tr("确认覆盖模板", "Replace template"), tr(f"参数模板“{name.strip()}”已存在。是否用当前公共参数覆盖？", f"Replace parameter template “{name.strip()}” with the current common parameters?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            try:
                template = self.preset_store.save(self._current_template(name), overwrite=True)
            except PresetError as overwrite_error:
                self.show_error(str(overwrite_error))
                return
        self.refresh_templates(template.name)
        self.template_status_label.setText(tr(f"已保存本机参数模板“{template.name}”。", f"Saved local parameter template “{template.name}”."))

    def delete_common_template(self) -> None:
        template = self.template_combo.currentData()
        if not isinstance(template, ParameterTemplate):
            self.show_error(tr("请先选择要删除的参数模板。", 'Select a parameter template to delete.'))
            return
        answer = QMessageBox.question(
            self, tr("确认删除模板", "Delete template"), tr(f"删除本机参数模板“{template.name}”？\n项目、样品和原始数据不会受影响。", f"Delete local parameter template “{template.name}”?\nProjects, samples, and source data are kept."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.preset_store.delete(template.name)
        except PresetError as exc:
            self.show_error(str(exc))
            return
        self.refresh_templates()
        self.template_status_label.setText(tr(f"已删除本机参数模板“{template.name}”。", f"Deleted local parameter template “{template.name}”."))

    def _set_selection_hint(self, message: str) -> None:
        self.selection_hint.setText(message)

    def _plot_selection_mode_changed(self, branch: str | None) -> None:
        for button, expected in (
            (self.select_cathodic_button, "cathodic"),
            (self.select_anodic_button, "anodic"),
        ):
            blocker = QSignalBlocker(button)
            button.setChecked(branch == expected)
            del blocker
        if branch is None:
            self.select_cathodic_button.setText(tr("框选阴极", 'Cathodic'))
            self.select_anodic_button.setText(tr("框选阳极", 'Anodic'))
        else:
            label = ManualRangeSelector.branch_label(branch)
            self.selection_hint.setText(
                tr(f"图上框选：正在选择{label}区间。拖动鼠标；Esc 或“取消框选”可放弃。", f"Selecting the {label} range. Drag on the plot or press Esc to cancel.")
            )

    def _selected_row_potentials(self) -> np.ndarray | None:
        index = self._active_row_index
        if index is None or not 0 <= index < len(self.rows):
            return None
        data = self.rows[index].data
        return data.potentials_v if data is not None else None

    def _activate_plot_selector(self, branch: str) -> None:
        if self._busy:
            return
        if self._active_row_index is None:
            self._set_selection_hint(tr("图上框选：请先在表格中选择一个已导入数据的样品。", "Select an imported sample in the table before selecting a range."))
            return
        self.range_selector.activate(branch)

    def _cancel_plot_selector(self) -> None:
        self.range_selector.cancel()

    def _apply_plot_selection(self, branch: str, low: float, high: float) -> None:
        """Place a valid mouse selection into the current row's unsaved draft."""
        index = self._active_row_index
        if index is None or not 0 <= index < len(self.rows):
            self._set_selection_hint(tr("图上框选未应用：当前没有选中行。", "Select a sample before applying the plot selection."))
            return
        controls = (
            (self.selected_cathodic_low, low),
            (self.selected_cathodic_high, high),
        ) if branch == "cathodic" else (
            (self.selected_anodic_low, low),
            (self.selected_anodic_high, high),
        )
        for control, value in controls:
            control.setValue(value)
        # The controls' valueChanged handlers mark an uncommitted draft and
        # redraw the preview.  Stored row parameters/results remain untouched.
        self._set_selection_hint(
            tr(f"已将{ManualRangeSelector._BRANCH_LABELS[branch]}区间写入 {self.rows[index].sample_name} 的草稿；"
            "请点击“保存选中行参数”后才会使该行结果过期。", f"Saved the {ManualRangeSelector.branch_label(branch)} range to the draft for {self.rows[index].sample_name}. Save the row parameters to recalculate the fit.")
        )

    def common_or_export_parameters_changed(self, *_: object) -> None:
        """Project snapshots include these controls even before they are applied."""
        if not self._busy and not self._restoring_project:
            self.project_dirty = True

    def _clear_trend_state(self) -> None:
        """Do not let a trend configuration claim to describe changed results."""
        self.trend_project_state = None

    def mark_project_saved(self) -> None:
        self.project_dirty = False

    def project_state(self) -> dict[str, object]:
        """Return a complete JSON-safe batch snapshot without reading source files."""
        if self._busy:
            raise TafelError(tr("批量计算进行中，暂不能保存项目。", "Wait for batch calculations to finish before saving the project."))
        if self._selected_draft_dirty:
            raise TafelError(tr("选中行参数尚未保存；请先保存后再保存项目。", "Save the selected row parameters before saving the project."))
        area, cathodic, anodic = self._common_parameters()
        area = _validate_area(area)
        cathodic = _validate_range(tr("阴极", "Cathodic"), cathodic)
        anodic = _validate_range(tr("阳极", "Anodic"), anodic)
        plot_range = _validate_range(tr("批量绘图", "batch plot"), self._plot_range())
        saved_rows: list[dict[str, object]] = []
        for row in self.rows:
            source_path = _project_text(row.source_path, "source_path", maximum=32768)
            embedded = serialise_parsed_data(row.data) if row.data is not None else None
            try:
                source_exists = Path(source_path).is_file()
            except OSError:
                source_exists = False
            saved_rows.append({
                "source_path": source_path,
                "source_snapshot": {
                    "policy": "embedded_snapshot_only",
                    "source_exists_at_save": source_exists,
                    "embedded_sha256": embedded["sha256"] if embedded is not None else None,
                },
                "data": embedded,
                "parameters": {
                    "area_cm2": row.area_cm2,
                    "cathodic_range_v": list(row.cathodic_range_v),
                    "anodic_range_v": list(row.anodic_range_v),
                },
                "status": row.status,
                "error": row.error,
                "metadata": validate_experiment_metadata(row.metadata, row.source_path).as_dict(),
                "result_signature": serialise_result_signature(row.result) if row.result is not None else None,
            })
        return {
            "state_version": 1,
            "common_parameters": {
                "area_cm2": area,
                "cathodic_range_v": list(cathodic),
                "anodic_range_v": list(anodic),
            },
            "plot_range_v": list(plot_range),
            "rows": saved_rows,
            "trend_state": self.trend_project_state,
            "quality_flags": [tr("使用嵌入的已解析数据快照；恢复时不会重新读取源路径。", "Restoring the project uses its embedded data snapshot.")],
        }

    @staticmethod
    def _project_row(raw: object) -> BatchAnalysisRow:
        if not isinstance(raw, dict):
            raise TafelError(tr("项目中的批量行格式无效。", "A batch row in the project is invalid."))
        source_path = _project_text(raw.get("source_path"), "source_path", maximum=32768)
        parameters = raw.get("parameters")
        if not isinstance(parameters, dict):
            raise TafelError(tr("项目中的批量行缺少参数。", "A batch row in the project is missing parameters."))
        area = _validate_area(_project_number(parameters.get("area_cm2"), "area_cm2"))
        cathodic = _project_range(parameters.get("cathodic_range_v"), tr("阴极", "Cathodic"))
        anodic = _project_range(parameters.get("anodic_range_v"), tr("阳极", "Anodic"))
        if max(cathodic[0], anodic[0]) <= min(cathodic[1], anodic[1]):
            raise TafelError(tr("项目中的阴极和阳极范围不能重叠。", "The cathodic and anodic ranges in the project overlap."))
        status = _project_text(raw.get("status"), "status", maximum=100)
        error = _project_text(raw.get("error"), "error", maximum=10000)
        metadata = validate_experiment_metadata(raw.get("metadata"), source_path)
        source_snapshot = raw.get("source_snapshot")
        if not isinstance(source_snapshot, dict) or source_snapshot.get("policy") != "embedded_snapshot_only" or not isinstance(source_snapshot.get("source_exists_at_save"), bool):
            raise TafelError(tr("项目中的源数据溯源信息无效。", "Invalid source provenance in the project."))
        data_payload = raw.get("data")
        saved_signature = raw.get("result_signature")
        if data_payload is None:
            if status != "导入失败" or saved_signature is not None:
                raise TafelError(tr("未嵌入数据的批量行状态无效。", "Invalid batch status for a row with no embedded data."))
            return BatchAnalysisRow(source_path, None, area, cathodic, anodic, status=status, error=error or tr("保存时该文件未能导入。", "The file had not been imported successfully when this project was saved."), metadata=metadata)
        data = deserialise_parsed_data(data_payload)
        expected_hash = source_snapshot.get("embedded_sha256")
        if not isinstance(expected_hash, str) or expected_hash != _parsed_data_hash(data):
            raise TafelError(tr("项目中的批量数据与其溯源校验指纹不一致。", "Batch data does not match its stored checksum."))
        row = BatchAnalysisRow(source_path, data, area, cathodic, anodic, metadata=metadata)
        if saved_signature is not None:
            if status != "成功":
                raise TafelError(tr("项目中的成功拟合状态无效。", "The project contains an invalid status for a successful fit."))
            try:
                restored = analyse_tafel(data, area, cathodic, anodic)
            except TafelError as exc:
                raise TafelError(tr(f"项目中的批量拟合无法通过恢复校验：{source_path}", f"Could not validate the batch fit on restore: {source_path}")) from exc
            if not result_matches_signature(restored, saved_signature):
                raise TafelError(tr(f"项目中的批量拟合校验不一致：{source_path}", f"The batch fit did not match when revalidated: {source_path}"))
            row.result = restored
            row.status = "成功"
            row.error = ""
        else:
            if status not in {"待计算", "拟合失败"}:
                raise TafelError(tr("项目中的批量行缺少可验证的拟合结果。", "A batch row in the project lacks a verifiable fit."))
            row.status = status
            row.error = error
        return row

    def restore_project_state(self, state: object) -> None:
        """Fully decode into temporary rows before altering the live batch workspace."""
        if not isinstance(state, dict) or state.get("state_version") != 1:
            raise TafelError(tr("批量项目状态格式或版本无效。", "The batch project state or version is invalid."))
        common = state.get("common_parameters")
        if not isinstance(common, dict):
            raise TafelError(tr("批量项目缺少公共参数。", "The batch project is missing common parameters."))
        common_area = _validate_area(_project_number(common.get("area_cm2"), "area_cm2"))
        common_cathodic = _project_range(common.get("cathodic_range_v"), tr("阴极", "Cathodic"))
        common_anodic = _project_range(common.get("anodic_range_v"), tr("阳极", "Anodic"))
        plot_range = _project_range(state.get("plot_range_v"), tr("批量绘图", "batch plot"))
        raw_rows = state.get("rows")
        if not isinstance(raw_rows, list):
            raise TafelError(tr("批量项目缺少样品行。", "The batch project is missing sample rows."))
        restored_rows = [self._project_row(raw) for raw in raw_rows]
        trend_state = state.get("trend_state")
        if trend_state is not None:
            try:
                from tafel_trend import TrendAnalysisDialog, make_trend_records
                probe = TrendAnalysisDialog(make_trend_records(restored_rows), self)
                try:
                    probe._validated_project_state(trend_state)
                finally:
                    probe.deleteLater()
            except Exception as exc:
                raise TafelError(tr(f"项目中的趋势设置无效：{exc}", f"Invalid trend settings in the project: {exc}")) from exc
        # Every potentially failing step is complete.  Only now replace widgets
        # and rows, so a corrupt project cannot clear an active session.
        controls_and_values = (
            (self.common_area, common_area),
            (self.common_cathodic_low, common_cathodic[0]),
            (self.common_cathodic_high, common_cathodic[1]),
            (self.common_anodic_low, common_anodic[0]),
            (self.common_anodic_high, common_anodic[1]),
            (self.batch_export_low, plot_range[0]),
            (self.batch_export_high, plot_range[1]),
        )
        self._restoring_project = True
        try:
            for control, value in controls_and_values:
                blocker = QSignalBlocker(control)
                control.setValue(value)
                del blocker
            self.rows = restored_rows
            self.trend_project_state = dict(trend_state) if isinstance(trend_state, dict) else None
            self._selected_draft_dirty = False
            self._active_row_index = None
            self._refresh_table(0 if restored_rows else None)
            self._draw_preview(None)
        finally:
            self._restoring_project = False
        self.project_dirty = False
        recovered = sum(row.status == "成功" for row in restored_rows)
        self.progress_label.setText(
            tr(f"已恢复 {len(restored_rows)} 个批量样品（可验证结果 {recovered} 个）。"
            "数据来自嵌入快照，未重新读取源文件路径。", f"Restored {len(restored_rows)} batch samples, including {recovered} verified fits. Data came from the embedded project snapshot.")
        )

    def _selected_index(self) -> int | None:
        index = self.table.currentRow()
        return index if 0 <= index < len(self.rows) else None

    def _row_matches_filter(self, row: BatchAnalysisRow) -> bool:
        """Match the non-destructive table view filter without changing rows."""
        status = self.status_filter.currentData()
        status_matches = {
            "all": True,
            "success": row.status == "成功",
            "failed": row.status in {"导入失败", "拟合失败"},
            "pending": row.status == "待计算",
        }.get(status, True)
        query = self.search_input.text().strip().casefold()
        return status_matches and (not query or query in row.sample_name.casefold() or query in row.source_path.casefold())

    def _apply_table_filter(self, *_: object) -> None:
        """Hide nonmatching display rows while retaining the stable rows index."""
        for index, row in enumerate(self.rows):
            self.table.setRowHidden(index, not self._row_matches_filter(row))

    def _reset_selection_after_row_removal(self, preferred_index: int) -> None:
        """Select a remaining visible row if possible, without carrying a stale draft."""
        self._active_row_index = None
        self._selected_draft_dirty = False
        self.range_selector.cancel(tr("已结束图上框选。", 'Plot selection ended.'))
        self._refresh_table(None)
        visible = [index for index, row in enumerate(self.rows) if self._row_matches_filter(row)]
        if visible:
            following = next((index for index in visible if index >= preferred_index), visible[-1])
            self.table.selectRow(following)
        else:
            self.table.clearSelection()
            self.selected_detail_label.setText(tr("选中行详情：无（当前筛选没有匹配样品）", 'Selected row: none (no samples match the filter)'))
            self._draw_preview(None)

    def delete_selected(self) -> None:
        """Remove just the selected session row after explicit, non-file deletion consent."""
        if self._busy:
            return
        index = self._selected_index()
        if index is None:
            self.show_error(tr("请先在表格中选择要移除的样品。", 'Select a sample to remove.'))
            return
        row = self.rows[index]
        if self._selected_draft_dirty and self._active_row_index == index:
            answer = QMessageBox.question(
                self,
                tr("未保存的选中行参数", "Unsaved row parameters"),
                tr(f"{row.sample_name} 有未保存的参数草稿。继续移除会放弃该草稿；原始文件不会删除。是否继续？", f"{row.sample_name} has unsaved parameter changes. Remove the row and discard its draft?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        answer = QMessageBox.question(
            self,
            tr("确认移除样品", "Remove sample"),
            tr(f"将仅从当前批量分析列表中移除“{row.sample_name}”。\n\n"
            "不会删除、移动或修改原始源文件。是否继续？", f"Remove “{row.sample_name}” from the current batch list? Its source file will be kept."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        del self.rows[index]
        self._clear_trend_state()
        self.project_dirty = True
        self._reset_selection_after_row_removal(index)
        self.progress_label.setText(tr(f"已从当前分析列表移除 {row.sample_name}；原始文件未删除。", f"Removed {row.sample_name} from the batch list."))

    def reimport_selected(self) -> None:
        """Parse first, then replace one changed source only after confirmation."""
        if self._busy:
            return
        index = self._selected_index()
        if index is None:
            self.show_error(tr("请先在表格中选择要重新导入的样品。", 'Select a sample to reimport.'))
            return
        if self._selected_draft_dirty:
            self.show_error(tr("选中行参数尚未保存；请先保存或放弃草稿后再重新导入。", 'Save or discard the selected row draft before reimporting.'))
            return
        row = self.rows[index]
        try:
            candidate = load_chi_file(row.source_path)
        except (OSError, TafelError) as exc:
            self.progress_label.setText(
                tr(f"重新导入失败：{row.sample_name} 未被替换；已保留当前数据、结果和状态。\n{exc}", f"Could not reimport {row.sample_name}. Its existing data, results and status were kept.\n{exc}")
            )
            return
        unchanged = row.data is not None and _parsed_data_hash(candidate) == _parsed_data_hash(row.data)
        if unchanged:
            self.progress_label.setText(tr(f"重新导入完成：{row.sample_name} 的源数据未变化，已保留当前拟合结果。", f"Reimported {row.sample_name}. Its data and fit are unchanged."))
            return
        answer = QMessageBox.question(
            self,
            tr("确认替换源数据", "Replace source data"),
            tr(f"检测到 {row.sample_name} 的源数据已变化。\n\n"
            "替换后仅该行的拟合结果会标记为待计算，趋势设置也会过期；其他行不受影响。"
            "是否替换？", f"The source data for {row.sample_name} changed. Replace it and mark this fit and the trend settings for recalculation?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.progress_label.setText(tr(f"已取消重新导入：{row.sample_name} 保留原有数据和结果。", f"Canceled reimport. The existing data and fit for {row.sample_name} were kept."))
            return
        row.data = candidate
        invalidate_batch_row(row)
        self._clear_trend_state()
        self.project_dirty = True
        self._write_table_row(index, row)
        self._apply_table_filter()
        self.selected_detail_label.setText(self._selected_detail_text(row))
        self._draw_preview(row)
        self.progress_label.setText(
            tr(f"已替换 {row.sample_name} 的源数据；仅该行结果已标记为待计算，其他行保持不变。", f"Replaced the source data for {row.sample_name}. Recalculate this fit.")
        )

    @staticmethod
    def _number(value: float | None) -> str:
        return "" if value is None else f"{value:.7g}"

    @staticmethod
    def _selected_detail_text(row: BatchAnalysisRow) -> str:
        metadata = validate_experiment_metadata(row.metadata, row.source_path)
        lines = [tr(f"样品名称：{metadata.sample_name}", f"Sample name: {metadata.sample_name}"), tr(f"源路径：{row.source_path}", f"Source path: {row.source_path}")]
        if metadata.experiment_date:
            lines.append(tr(f"实验日期：{metadata.experiment_date}", f"Experiment date: {metadata.experiment_date}"))
        if metadata.reference_electrode:
            lines.append(tr(f"参考电极：{metadata.reference_electrode}", f"Reference electrode: {metadata.reference_electrode}"))
        if row.data is not None:
            lines.append(tr(f"导入{row.data.skipped_summary}", f"Import: {row.data.skipped_summary}"))
        if row.result is not None and row.data is not None:
            lines.append(fit_quality_summary(row.data, row.result))
        if row.error:
            lines.append(tr(f"错误：{row.error}", f"Error: {row.error}"))
        return "\n".join(lines)

    def retranslate_language(self):
        for index, row in enumerate(self.rows):
            status = self.table.item(index, 1)
            if status is not None:
                status.setText(_batch_status_text(row.status))
        selected = self._selected_index()
        row = self.rows[selected] if selected is not None and 0 <= selected < len(self.rows) else None
        if row is not None:
            self.selected_detail_label.setText(self._selected_detail_text(row))
        limits = self.preview_axes.get_xlim(), self.preview_axes.get_ylim()
        self._draw_preview(row)
        self.preview_axes.set_xlim(limits[0])
        self.preview_axes.set_ylim(limits[1])

    def _refresh_table(self, selected_index: int | None = None) -> None:
        if selected_index is None:
            selected_index = self._selected_index()
        self.table.setRowCount(len(self.rows))
        for index, row in enumerate(self.rows):
            self._write_table_row(index, row)
        self._apply_table_filter()
        if selected_index is not None and 0 <= selected_index < len(self.rows) and not self.table.isRowHidden(selected_index):
            self.table.selectRow(selected_index)

    def _write_table_row(self, index: int, row: BatchAnalysisRow) -> None:
        """Refresh one display row without changing the table selection."""
        result = row.result
        values = [
            row.sample_name,
            _batch_status_text(row.status),
            self._number(result.equilibrium_potential_v if result else None),
            self._number(result.log_j0 if result else None),
            self._number(result.j0_ma_cm2 if result else None),
            self._number(result.cathodic.r_squared if result else None),
            self._number(result.anodic.r_squared if result else None),
            row.source_path,
            row.error,
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column in (7, 8):
                item.setToolTip(value)
            self.table.setItem(index, column, item)

    def dragEnterEvent(self, event: object) -> None:
        if event.mimeData().hasUrls():  # type: ignore[union-attr]
            event.acceptProposedAction()  # type: ignore[union-attr]
        else:
            event.ignore()  # type: ignore[union-attr]

    def dropEvent(self, event: object) -> None:
        paths, drop_warnings = local_paths_from_mime(event.mimeData())  # type: ignore[union-attr]
        discovery = self.import_paths(paths)
        messages = [*discovery.warnings, *drop_warnings]
        if drop_warnings:
            existing = self.progress_label.text()
            self.progress_label.setText("\n".join([existing, *messages]))
        event.acceptProposedAction()  # type: ignore[union-attr]

    def choose_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("选择 CHI 文本（可多选）", 'Select CHI text files'), "", tr("文本文件 (*.txt *.csv);;所有文件 (*)", 'Text files (*.txt *.csv);;All files (*)'))
        if not paths:
            return
        self.import_paths(paths)

    def choose_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, tr("选择包含 CHI TXT 的文件夹", 'Select a folder containing CHI TXT files'))
        if not directory:
            return
        self.import_paths([directory])

    def import_paths(self, paths: Iterable[str | Path]) -> ImportDiscovery:
        return self.add_discovery(discover_import_paths(paths))

    def add_discovery(self, discovery: ImportDiscovery) -> ImportDiscovery:
        if self._busy:
            self.progress_label.setText(tr("批量计算进行中，暂不能导入新文件。", 'Wait for the batch calculation to finish before importing.'))
            return discovery
        if self._selected_draft_dirty:
            self.progress_label.setText(tr("选中行参数尚未保存；请先保存后再导入。", 'Save the selected row parameters before importing.'))
            return discovery
        existing_paths = {normalise_import_path(row.source_path) for row in self.rows}
        new_paths = [path for path in discovery.files if normalise_import_path(path) not in existing_paths]
        duplicate_count = len(discovery.files) - len(new_paths)
        if not new_paths:
            messages = list(discovery.warnings)
            if duplicate_count:
                messages.append(tr(f"已忽略 {duplicate_count} 个已在批量工作区中的重复文件。", f"Skipped {duplicate_count} files already in the batch."))
            if not messages:
                messages.append(tr("没有新的可导入文件。", "No new importable files."))
            self.progress_label.setText("\n".join(messages))
            return discovery
        try:
            area, cathodic, anodic = self._common_parameters()
            added = create_batch_rows(new_paths, area, cathodic, anodic)
        except TafelError as exc:
            self.show_error(str(exc))
            return discovery
        start = len(self.rows)
        self.rows.extend(added)
        self._clear_trend_state()
        self.project_dirty = True
        self._refresh_table(start if added else None)
        failures = sum(row.data is None for row in added)
        messages = [tr(f"已添加 {len(added)} 个文件，其中导入失败 {failures} 个。", f"Added {len(added)} files. {failures} failed to import.")]
        if duplicate_count:
            messages.append(tr(f"已忽略 {duplicate_count} 个重复文件。", f"Skipped {duplicate_count} duplicate files."))
        messages.extend(discovery.warnings)
        self.progress_label.setText("\n".join(messages))
        return discovery

    def apply_common(self) -> None:
        if self._busy:
            return
        if self._selected_draft_dirty:
            self.show_error(tr("选中行参数尚未保存；请先点击“保存选中行参数”。", 'Save the selected row parameters first.'))
            return
        try:
            area, cathodic, anodic = self._common_parameters()
            apply_batch_parameters(self.rows, area, cathodic, anodic)
        except TafelError as exc:
            self.show_error(str(exc))
            return
        self._refresh_table()
        self._clear_trend_state()
        self.project_dirty = True
        self.progress_label.setText(tr("公共参数已应用；请重新计算。", 'Shared parameters applied; recalculate the results.'))

    def apply_selected(self) -> None:
        if self._busy:
            return
        index = self._active_row_index
        if index is None or self._selected_index() != index:
            self.show_error(tr("请先在表格中选择一行。", 'Select a row first.'))
            return
        try:
            self._save_selected_draft(index)
        except TafelError as exc:
            self.show_error(str(exc))
            return
        self._write_table_row(index, self.rows[index])
        self.selected_detail_label.setText(self._selected_detail_text(self.rows[index]))
        self._draw_preview(self.rows[index])
        self.progress_label.setText(tr(f"已更新 {self.rows[index].sample_name}；仅该行结果已过期。", f"Updated {self.rows[index].sample_name}. Recalculate its fit."))

    def edit_selected_metadata(self) -> None:
        """Persist only provenance for the active row; a fit and draft stay intact."""
        if self._busy:
            return
        index = self._selected_index()
        if index is None:
            self.show_error(tr("请先在表格中选择一个样品。", 'Select a sample first.'))
            return
        row = self.rows[index]
        dialog = ExperimentMetadataDialog(
            validate_experiment_metadata(row.metadata, row.source_path), row.source_path, self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            row.metadata = dialog.metadata()
        except TafelError as exc:
            self.show_error(str(exc))
            return
        self.project_dirty = True
        self._write_table_row(index, row)
        self.selected_detail_label.setText(self._selected_detail_text(row))
        self.progress_label.setText(tr(f"已保存 {row.sample_name} 的实验信息；拟合结果保持不变。", f"Saved experiment metadata for {row.sample_name}. The existing fit remains available."))

    def _save_selected_draft(self, index: int) -> None:
        """Validate and persist controls for their owning row, never another row."""
        if self._active_row_index != index or not 0 <= index < len(self.rows):
            raise TafelError(tr("选中行已变化；请重新选择后再保存参数。", "The selection changed. Re-select the row before saving its parameters."))
        area, cathodic, anodic = self._selected_parameters()
        area = _validate_area(area)
        cathodic = _validate_range(tr("阴极", "Cathodic"), cathodic)
        anodic = _validate_range(tr("阳极", "Anodic"), anodic)
        if max(cathodic[0], anodic[0]) <= min(cathodic[1], anodic[1]):
            raise TafelError(tr("阴极和阳极范围不能重叠；请调整手动范围。", "The cathodic and anodic ranges must be separate. Adjust the ranges."))
        row = self.rows[index]
        row.area_cm2 = area
        row.cathodic_range_v = cathodic
        row.anodic_range_v = anodic
        invalidate_batch_row(row)
        self._clear_trend_state()
        self._selected_draft_dirty = False
        self.project_dirty = True

    def selected_parameters_changed(self, *_: object) -> None:
        """Expose an uncommitted draft; it cannot be exported or calculated."""
        if self._busy:
            return
        index = self._active_row_index
        if index is None:
            return
        self._selected_draft_dirty = True
        self.progress_label.setText(tr(f"{self.rows[index].sample_name} 有未保存的参数草稿；请点击“保存选中行参数”。", f"{self.rows[index].sample_name} has unsaved parameters. Save the selected row parameters."))
        self._draw_preview(self.rows[index])

    def select_row(self) -> None:
        index = self._selected_index()
        previous_index = self._active_row_index
        if index != previous_index and self._selected_draft_dirty and previous_index is not None:
            answer = QMessageBox.question(
                self,
                tr("未保存的选中行参数", "Unsaved row parameters"),
                tr(f"{self.rows[previous_index].sample_name} 有未保存的参数草稿。\n"
                "是否保存草稿后再切换样品？", f"{self.rows[previous_index].sample_name} has unsaved parameters.\nSave the draft before selecting another sample?"),
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Save:
                try:
                    self._save_selected_draft(previous_index)
                    self._write_table_row(previous_index, self.rows[previous_index])
                except TafelError as exc:
                    self.show_error(str(exc))
                    self._restore_table_selection(previous_index)
                    return
            elif answer == QMessageBox.StandardButton.Cancel:
                self._restore_table_selection(previous_index)
                return
            else:
                self._selected_draft_dirty = False
            self.range_selector.cancel(tr("已结束上一行的图上框选。", 'The previous row plot selection ended.'))
        if index is None:
            self._active_row_index = None
            self._draw_preview(None)
            return
        row = self.rows[index]
        controls_and_values = (
            (self.selected_area, row.area_cm2),
            (self.selected_cathodic_low, row.cathodic_range_v[0]),
            (self.selected_cathodic_high, row.cathodic_range_v[1]),
            (self.selected_anodic_low, row.anodic_range_v[0]),
            (self.selected_anodic_high, row.anodic_range_v[1]),
        )
        for control, value in controls_and_values:
            blocker = QSignalBlocker(control)
            control.setValue(value)
            del blocker
        self._selected_draft_dirty = False
        self._active_row_index = index
        self.selected_detail_label.setText(self._selected_detail_text(row))
        self._set_selection_hint(tr("图上框选：选择阴极或阳极后，在下方曲线图拖动；修改先进入草稿。", "Choose a branch and drag on the plot. Save the draft to update the sample."))
        self._draw_preview(row)

    def _restore_table_selection(self, index: int) -> None:
        blocker = QSignalBlocker(self.table)
        self.table.selectRow(index)
        del blocker

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for control in (
            self.load_button, self.run_all_button, self.run_selected_button, self.trend_button,
            self.apply_common_button, self.apply_selected_button, self.edit_selected_metadata_button, self.batch_export_button, self.batch_figure_export_button,
            self.load_template_button, self.save_template_button, self.delete_template_button, self.template_combo,
            self.reload_selected_button, self.delete_selected_button, self.status_filter, self.search_input,
            self.select_cathodic_button, self.select_anodic_button, self.cancel_selection_button,
            self.common_area, self.common_cathodic_low, self.common_cathodic_high,
            self.common_anodic_low, self.common_anodic_high, self.selected_area,
            self.selected_cathodic_low, self.selected_cathodic_high,
            self.selected_anodic_low, self.selected_anodic_high,
            self.batch_export_low, self.batch_export_high, self.table,
        ):
            control.setEnabled(not busy)

    def run_selected(self) -> None:
        if self._busy:
            return
        index = self._selected_index()
        if index is None:
            self.show_error(tr("请先在表格中选择一行。", 'Select a row first.'))
            return
        if self._selected_draft_dirty:
            self.show_error(tr("选中行参数尚未保存；请先点击“保存选中行参数”。", 'Save the selected row parameters first.'))
            return
        self._set_busy(True)
        try:
            analyse_batch_row(self.rows[index])
            QApplication.processEvents()
        finally:
            self._set_busy(False)
        self._clear_trend_state()
        self.project_dirty = True
        self._refresh_table(index)
        self.selected_detail_label.setText(self._selected_detail_text(self.rows[index]))
        self.progress_label.setText(tr(f"已计算 {self.rows[index].sample_name}：{self.rows[index].status}。", f"Calculated {self.rows[index].sample_name}: {_batch_status_text(self.rows[index].status)}."))

    def run_all(self) -> None:
        if self._busy:
            return
        if not self.rows:
            self.show_error(tr("请先添加至少一个 CHI 文件。", 'Add at least one CHI file first.'))
            return
        if self._selected_draft_dirty:
            self.show_error(tr("选中行参数尚未保存；请先点击“保存选中行参数”。", 'Save the selected row parameters first.'))
            return
        self._set_busy(True)
        try:
            total = len(self.rows)
            for index, row in enumerate(self.rows, start=1):
                self.progress_label.setText(tr("正在计算 {index}/{total}：{name}", "Calculating {index}/{total}: {name}").format(index=index, total=total, name=row.sample_name))
                QApplication.processEvents()
                analyse_batch_row(row)
        finally:
            self._set_busy(False)
        self._clear_trend_state()
        self.project_dirty = True
        success_count = sum(row.status == "成功" for row in self.rows)
        self._refresh_table()
        selected_index = self._selected_index()
        if selected_index is not None:
            self.selected_detail_label.setText(self._selected_detail_text(self.rows[selected_index]))
        self.progress_label.setText(tr("批量完成：成功 {success}/{total}，其余行请查看错误列。", "Batch complete: {success}/{total} succeeded; see the error column for the rest.").format(success=success_count, total=len(self.rows)))

    def open_trend_analysis(self) -> None:
        """Open a modal trend workspace from a frozen copy of completed results."""
        if self._busy:
            return
        if self._selected_draft_dirty:
            self.show_error(tr("选中行参数尚未保存；请先点击“保存选中行参数”。", 'Save the selected row parameters first.'))
            return
        if not any(row.status == "成功" and row.result is not None for row in self.rows):
            self.show_error(tr("请先完成至少一个批量拟合，再进行趋势分析。", 'Complete at least one batch fit before trend analysis.'))
            return
        successful_rows = [row for row in self.rows if row.status == "成功" and row.result is not None]
        references = {validate_experiment_metadata(row.metadata, row.source_path).reference_electrode for row in successful_rows}
        if not references or "" in references:
            self.progress_label.setText(
                tr("趋势提示：至少一个成功样品未填写参考电极；将正常显示趋势，但不会自动进行任何电位换算。", "A fitted sample is missing its reference electrode. Trends use the recorded potentials.")
            )
        elif len(references) > 1:
            self.progress_label.setText(
                tr("趋势提示：成功样品的参考电极不同；将正常显示原始结果，但不会自动换算或推断可比性。", "Reference electrodes differ between fitted samples. Trends use the recorded potentials.")
            )
        try:
            from tafel_trend import TrendAnalysisDialog, make_trend_records
            dialog = TrendAnalysisDialog(make_trend_records(self.rows), self, self.trend_project_state)
        except Exception as exc:
            self.show_error(tr(f"无法打开趋势分析：{exc}", f"Could not open trend analysis: {exc}"))
            return
        dialog.exec()
        try:
            self.trend_project_state = dialog.project_state()
            self.project_dirty = True
        except Exception as exc:
            # Invalid uncommitted UI text must not poison a later project save.
            self.trend_project_state = None
            self.progress_label.setText(tr(f"趋势设置未保存：{exc}", f"Trend settings were not saved: {exc}"))

    def _draw_preview(self, row: BatchAnalysisRow | None) -> None:
        self.preview_axes.clear()
        self.preview_axes.set_xlabel("Potential E (V)")
        self.preview_axes.set_ylabel(PLOT_LOG_CURRENT_DENSITY_LABEL)
        self.preview_axes.grid(True, alpha=0.25)
        if row is None:
            self.preview_axes.text(0.5, 0.5, tr("选择一行以预览曲线和拟合", "Select a row to preview its curve and fit"), ha="center", va="center", transform=self.preview_axes.transAxes)
        elif row.data is None:
            self.preview_axes.text(0.5, 0.5, tr(f"导入失败\n{row.error}", f"Import failed\n{row.error}"), ha="center", va="center", transform=self.preview_axes.transAxes, wrap=True)
        else:
            use_draft = self._selected_draft_dirty and self._active_row_index is not None and self.rows[self._active_row_index] is row
            if use_draft:
                area, cathodic_range, anodic_range = self._selected_parameters()
                displayed_result = None
            else:
                area, cathodic_range, anodic_range = row.area_cm2, row.cathodic_range_v, row.anodic_range_v
                displayed_result = row.result
            try:
                log_j = calculate_log_current_density(row.data, area)
            except TafelError as exc:
                self.preview_axes.text(0.5, 0.5, str(exc), ha="center", va="center", transform=self.preview_axes.transAxes)
            else:
                self.preview_axes.scatter(row.data.potentials_v, log_j, s=18, color="#2c7fb8", label=tr("数据", "Data"))
                self.preview_axes.axvspan(*cathodic_range, color="#d95f0e", alpha=0.08, label=tr("阴极手动区间", "Cathodic range"))
                self.preview_axes.axvspan(*anodic_range, color="#1b9e77", alpha=0.08, label=tr("阳极手动区间", "Anodic range"))
                if use_draft:
                    self.preview_axes.text(
                        0.02, 0.98, tr("显示未保存草稿；已计算结果仍保留在表格中，保存后才失效。", "Viewing an unsaved draft. The recorded fit stays available until you save."),
                        ha="left", va="top", transform=self.preview_axes.transAxes, color="#9a3412", fontsize=8,
                    )
                if displayed_result is not None:
                    for fit, color, label in (
                        (displayed_result.cathodic, "#d95f0e", tr("阴极拟合", "Cathodic fit")),
                        (displayed_result.anodic, "#1b9e77", tr("阳极拟合", "Anodic fit")),
                    ):
                        potentials = np.linspace(min(fit.potential_low_v, displayed_result.equilibrium_potential_v), max(fit.potential_high_v, displayed_result.equilibrium_potential_v), 100)
                        self.preview_axes.plot(potentials, fit.slope * potentials + fit.intercept, color=color, label=label)
                    self.preview_axes.scatter([displayed_result.equilibrium_potential_v], [displayed_result.log_j0], color="crimson", marker="x", s=70, label=PLOT_INTERSECTION_LABEL)
                self.preview_axes.legend(loc="best")
        self.range_selector.axes_redrawn()
        self.preview_canvas.draw_idle()

    def export_batch_figure(self) -> None:
        """Export selected batch curves without implying a fit where none exists."""
        if self._busy:
            return
        if self._selected_draft_dirty:
            self.show_error(tr("选中行参数尚未保存；请先保存或放弃草稿后再导出图片。", 'Save or discard the selected row draft before exporting the figure.'))
            return
        if not any(row.data is not None for row in self.rows):
            self.show_error(tr("批量列表中没有可绘制数据的样品。", 'There are no samples with plottable data.'))
            return
        labels = [(f"{row.sample_name} — {_batch_status_text(row.status)}", row.data is not None) for row in self.rows]
        dialog = PublicationFigureExportDialog(labels, batch=True, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            settings = dialog.settings()
            selected = dialog.selected_indices()
            series: list[PublicationSeries] = []
            for index in selected:
                row = self.rows[index]
                if row.data is None:
                    continue
                series.append(PublicationSeries(
                    f"{row.sample_name} ({_batch_status_text(row.status)})",
                    row.data.potentials_v,
                    calculate_log_current_density(row.data, row.area_cm2),
                    row.result if row.status == "成功" else None,
                ))
            figure = create_batch_comparison_figure(series, settings)
        except (TafelError, PlotExportError) as exc:
            self.show_error(str(exc))
            return
        image_format = dialog.image_format()
        destination = _choose_figure_destination(self, image_format, f"tafel_batch_comparison.{image_format}")
        if destination is None:
            return
        try:
            target = export_figure_atomic(figure, destination, image_format, settings.dpi)
        except PlotExportError as exc:
            self.show_error(str(exc))
            return
        self.progress_label.setText(tr("已导出 {count} 个样品的对比图片：{path}", "Exported comparison of {count} samples: {path}").format(count=len(series), path=target))

    def export_batch(self) -> None:
        if self._busy:
            return
        if not self.rows:
            self.show_error(tr("请先添加至少一个 CHI 文件。", 'Add at least one CHI file first.'))
            return
        if self._selected_draft_dirty:
            self.show_error(tr("选中行参数尚未保存；请先点击“保存选中行参数”。", 'Save the selected row parameters first.'))
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("导出批量结果", "Export batch results"), "batch_tafel_results.xlsx", tr("Excel 工作簿 (*.xlsx)", 'Excel workbook (*.xlsx)'))
        if not path:
            return
        destination = _normalise_export_path(path)
        if destination != Path(path) and destination.exists():
            answer = QMessageBox.question(
                self, tr("确认覆盖", 'Confirm overwrite'), tr(f"{destination.name} 已存在。是否覆盖？", f"{destination.name} already exists. Replace it?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            count = export_batch_results_xlsx(path, self.rows, self._plot_range())
        except TafelError as exc:
            self.show_error(str(exc))
            return
        self.progress_label.setText(tr(f"已导出 {count} 个批量行：{destination}", f"Exported {count} batch rows: {destination}"))

    def reject(self) -> None:
        if not self._busy:
            super().reject()

    def closeEvent(self, event: object) -> None:  # Qt event type kept generic for runtime compatibility.
        if self._busy:
            event.ignore()  # type: ignore[union-attr]
            return
        super().closeEvent(event)  # type: ignore[arg-type]

    def show_error(self, message: str) -> None:
        QMessageBox.warning(self, tr("批量分析", 'Batch analysis'), message)


class OriginExportWorker(QThread):
    succeeded = pyqtSignal(str, str)
    failed = pyqtSignal(str)

    def __init__(self, destination: Path, data: ParsedData, result: TafelResult, area_cm2: float, sample_name: str, parent: QWidget, limits=None, *, overwrite=False) -> None:
        super().__init__(parent)
        self.limits = limits
        self.overwrite = overwrite
        self.destination, self.data, self.result, self.area_cm2, self.sample_name = destination, data, result, area_cm2, sample_name

    def run(self) -> None:
        try:
            from tafel_origin_export import export_origin_project
            options = {"limits": self.limits} if self.limits else {}
            if self.overwrite:
                options["overwrite"] = True
            project, preview = export_origin_project(
                self.destination, self.data, self.result, area_cm2=self.area_cm2,
                sample_name=self.sample_name, **options,
            )
            self.succeeded.emit(str(project), str(preview))
        except Exception as exc:
            self.failed.emit(str(exc) or repr(exc))


class FullCellPages(Mapping):
    """Expose both routes without constructing either page during lookup of keys."""
    routes = ("full_cycling", "full_rate")

    def __init__(self, host):
        self.host = host

    def __contains__(self, key):
        return key in self.routes

    def __getitem__(self, key):
        if key not in self:
            raise KeyError(key)
        return self.host.workspace_for(key)

    def __iter__(self):
        return iter(self.routes)

    def __len__(self):
        return len(self.routes)


class TafelMainWindow(QMainWindow):
    """Small manual-range GUI; state is deliberately invalidated on edits."""

    def __init__(self) -> None:
        super().__init__()
        self.data: ParsedData | None = None
        self.current_result: TafelResult | None = None
        self.current_source_path: str | None = None
        self._origin_worker: OriginExportWorker | None = None
        self._origin_export_paths = {}
        self._origin_source_path: str | None = None
        self.metadata = ExperimentMetadata()
        self.batch_dialog: BatchAnalysisDialog | None = None
        self.project_file_path: Path | None = None
        self._project_dirty = False
        self._restoring_project = False
        self.preset_store = ParameterPresetStore()
        self._startup_template_warning: str | None = None
        self._startup_template: ParameterTemplate | None = None
        try:
            self._startup_template = self.preset_store.startup_template()
        except PresetError as exc:
            self._startup_template_warning = str(exc)
        self.setAcceptDrops(True)
        self.setWindowTitle(APP_NAME)
        self.resize(1100, 750)
        self._build_ui()
        style_window(self)

    @staticmethod
    def _spin(value: float, minimum: float, maximum: float, decimals: int = 5) -> QDoubleSpinBox:
        control = NoWheelDoubleSpinBox()
        control.setRange(minimum, maximum)
        control.setDecimals(decimals)
        control.setSingleStep(0.001)
        control.setValue(value)
        return control

    def _build_ui(self) -> None:
        from electrochem_workbench import WorkbenchShell

        tafel_page = QWidget()
        project_menu = self.menuBar().addMenu(tr("项目", 'Project'))
        self.save_project_action = project_menu.addAction(tr("保存项目…", 'Save project…'), self.save_project)
        self.open_project_action = project_menu.addAction(tr("打开项目…", 'Open project…'), self.open_project)
        self.edit_metadata_action = project_menu.addAction(tr("编辑单样品实验信息…", 'Edit single-sample information…'), self.edit_experiment_metadata)
        template_menu = self.menuBar().addMenu(tr("参数模板", 'Parameter templates'))
        self.load_template_action = template_menu.addAction(tr("加载模板到当前参数…", 'Load template into current parameters…'), self.load_parameter_template)
        self.save_template_action = template_menu.addAction(tr("保存当前参数为模板…", 'Save parameters as template…'), self.save_parameter_template)
        self.delete_template_action = template_menu.addAction(tr("删除模板…", 'Delete template…'), self.delete_parameter_template)
        self.set_startup_template_action = template_menu.addAction(tr("设为启动默认…", 'Set as startup default…'), self.set_startup_template)
        self.clear_startup_template_action = template_menu.addAction(tr("取消启动默认", 'Clear startup default'), self.clear_startup_template)
        battery_menu = self.menuBar().addMenu(tr("电池分析", 'Battery analysis'))
        self.aurbach_action = battery_menu.addAction("Aurbach CE…", self.open_aurbach_ce)
        battery_menu.addAction(tr("逐圈充放电", "Cycle profiles"), lambda: self.workbench.show_page("cycle_profiles"))
        help_menu = self.menuBar().addMenu(tr("帮助", 'Help'))
        self.quick_start_action = help_menu.addAction(tr("快速开始", 'Quick Start'), self.show_quick_start)
        self.about_action = help_menu.addAction(tr("关于", 'About'), self.show_about)
        add_language_menu(self.menuBar(), self)
        workspace = QVBoxLayout(tafel_page)
        workspace.setContentsMargins(0, 0, 0, 0)
        workspace.setSpacing(10)
        title_row = QHBoxLayout()

        batch_button = QPushButton(tr("批量分析", 'Batch analysis'))
        batch_button.clicked.connect(self.open_batch_analysis)
        title_row.addWidget(batch_button)
        controls = QWidget()
        controls.setObjectName("mainControlPanel")
        controls.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        controls.setMaximumWidth(int(tr("350", "400")))
        layout = QVBoxLayout(controls)
        self.import_button = QPushButton(tr("更换数据…", 'Change data…'))
        style_button(self.import_button, "secondary", tr("自动识别并导入，或手动选择分析方法", 'Identify data automatically or select an analysis method'))
        self.open_button = self.import_button
        self.import_menu = QMenu(self)
        self.import_menu.addAction(tr("选择文件并识别…", 'Choose and identify files…'), self.open_file_dialog)
        self.import_menu.addSeparator()
        self.import_menu.addAction(tr("按 Tafel 导入文件…", 'Import as Tafel…'), self.open_tafel_files)
        self.import_menu.addAction(tr("按 Aurbach CE 导入…", 'Import as Aurbach CE…'), self.open_aurbach_ce)
        self.import_menu.addAction(tr("选择文件夹（Tafel 批量）…", 'Choose folder (Tafel batch)…'), self.choose_folder)
        self.import_menu.addAction(tr("打开 Tafel 批量工作区", 'Open Tafel batch workspace'), self.open_batch_analysis)
        self.import_menu.addAction(tr("打开 Tafel 合成示例", 'Open synthetic Tafel example'), self.open_demo)
        self.import_button.setMenu(self.import_menu)
        title_row.addWidget(self.import_button)
        workspace.addLayout(title_row)
        initial_source_text = tr("尚未导入文件", "No file imported")
        if self._startup_template_warning:
            initial_source_text = tr(f"模板提示：{self._startup_template_warning}\n尚未导入文件", f"Template notice: {self._startup_template_warning}\nNo file imported")
        elif self._startup_template is not None:
            initial_source_text = tr(f"已加载启动默认模板：{self._startup_template.name}\n尚未导入文件", f"Loaded startup template: {self._startup_template.name}\nNo file imported")
        self.source_label = QLabel(initial_source_text)
        self.source_label.setWordWrap(True)
        style_status(self.source_label, "source")
        title_row.insertWidget(0, self.source_label, 1)

        self.tafel_tabs = QTabWidget(tafel_page)
        workspace.addWidget(self.tafel_tabs, 1)
        curve_page = QWidget()
        curve_layout = QHBoxLayout(curve_page)
        curve_layout.setContentsMargins(10, 10, 10, 10)
        curve_layout.setSpacing(12)
        self.tafel_tabs.addTab(curve_page, tr("曲线与参数", "Curve and parameters"))

        parameter_box = QGroupBox(tr("分析参数", 'Analysis parameters'))
        form = QFormLayout(parameter_box)
        form.setContentsMargins(8, 12, 8, 8)
        form.setHorizontalSpacing(6)
        layout.setContentsMargins(4, 2, 4, 4)
        defaults = self._startup_template or ParameterTemplate("", 1.13, (-0.12, -0.06), (0.06, 0.12), (-0.2, 0.2))
        self.area_input = self._spin(defaults.area_cm2, 0.000001, 1_000_000.0, 6)
        self.cathodic_low = self._spin(defaults.cathodic_range_v[0], -10, 10)
        self.cathodic_high = self._spin(defaults.cathodic_range_v[1], -10, 10)
        self.anodic_low = self._spin(defaults.anodic_range_v[0], -10, 10)
        self.anodic_high = self._spin(defaults.anodic_range_v[1], -10, 10)
        form.addRow(tr("面积 S (cm²)", 'Area S (cm²)'), self.area_input)
        form.addRow(tr("阴极下限 (V)", 'Cathodic lower (V)'), self.cathodic_low)
        form.addRow(tr("阴极上限 (V)", 'Cathodic upper (V)'), self.cathodic_high)
        form.addRow(tr("阳极下限 (V)", 'Anodic lower (V)'), self.anodic_low)
        form.addRow(tr("阳极上限 (V)", 'Anodic upper (V)'), self.anodic_high)
        selection_widget = QWidget()
        self.range_selection_widget = selection_widget
        # Keep all three buttons fully readable at the default 1100×720 size.
        selection_widget.setObjectName("rangeButtons")
        selection_widget.setFixedHeight(36)
        selection_layout = QHBoxLayout(selection_widget)
        selection_layout.setContentsMargins(0, 0, 0, 0)
        selection_layout.setSpacing(6)
        self.select_cathodic_button = QPushButton(tr("框选阴极", 'Cathodic'))
        self.select_anodic_button = QPushButton(tr("框选阳极", 'Anodic'))
        self.cancel_selection_button = QPushButton(tr("取消框选", 'Cancel'))
        for button, tooltip in (
            (self.select_cathodic_button, tr("在曲线图拖动以设置阴极拟合区间", 'Drag on the plot to set the cathodic fit range')),
            (self.select_anodic_button, tr("在曲线图拖动以设置阳极拟合区间", 'Drag on the plot to set the anodic fit range')),
            (self.cancel_selection_button, tr("放弃当前图上框选，不修改数值范围", 'Cancel the plot selection without changing the range')),
        ):
            style_button(button, "secondary", tooltip)
        self.select_cathodic_button.setCheckable(True)
        self.select_anodic_button.setCheckable(True)
        selection_layout.addWidget(self.select_cathodic_button, 1)
        selection_layout.addWidget(self.select_anodic_button, 1)
        selection_layout.addWidget(self.cancel_selection_button, 1)
        self.selection_hint = QLabel(tr("图上框选：选择阴极或阳极后，在曲线图中拖动。", 'Select a branch and drag on the plot.'))
        self.selection_hint.setWordWrap(True)
        self.selection_hint.setObjectName("sectionHint")

        form.addRow(selection_widget)
        form.addRow(self.selection_hint)
        self.fit_view = QComboBox()
        self.fit_view.addItem(tr("含拟合与选区", "Fit and ranges"), "fit")
        self.fit_view.addItem(tr("仅实测曲线", "Measured curve"), "measured")
        form.insertRow(0, tr("视图", "View"), self.fit_view)

        layout.addWidget(parameter_box)
        self.calculate_button = QPushButton(tr("按当前范围计算", 'Calculate selected ranges'))
        style_button(self.calculate_button, "primary", tr("按当前手动选择的阴极和阳极区间进行线性拟合", 'Fit the current cathodic and anodic ranges'))
        self.calculate_button.hide()  # The workbench header presents the current primary action.
        self.tafel_result_page = QWidget()
        result_layout = QVBoxLayout(self.tafel_result_page)
        result_layout.setContentsMargins(8, 10, 8, 8)
        self.status_label = QLabel(tr("结果：未计算", 'Result: not calculated'))
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.TextFormat.RichText)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        style_status(self.status_label, "result")
        result_layout.addWidget(self.status_label)
        metadata_button = QPushButton(tr("编辑样品实验信息…", 'Edit sample information…'))
        metadata_button.clicked.connect(self.edit_experiment_metadata)
        result_layout.addWidget(metadata_button, 0, Qt.AlignmentFlag.AlignLeft)
        result_layout.addStretch(1)
        self.tafel_tabs.addTab(self.tafel_result_page, tr("结果", 'Results'))
        self.tafel_export_page = QWidget()
        export_layout = QVBoxLayout(self.tafel_export_page)
        export_layout.setContentsMargins(8, 10, 8, 8)
        export_box = QGroupBox(tr("绘图数据导出", 'Export plot data'))
        export_form = QFormLayout(export_box)
        self.export_low = self._spin(defaults.export_range_v[0], -10, 10)
        self.export_high = self._spin(defaults.export_range_v[1], -10, 10)
        self.export_button = QPushButton(tr("导出 Excel (.xlsx)", 'Export Excel (.xlsx)'))
        self.figure_export_button = QPushButton(tr("导出论文级拟合图…", 'Export publication figure…'))
        self.origin_export_button = QPushButton(tr("拟合并导出 Origin…", 'Fit and export Origin…'))
        style_button(self.export_button, "export", tr("导出选定电位范围内的电位与 log10(j) 数据", 'Export potential and log10(j) within the selected range'))
        style_button(self.figure_export_button, "export", tr("导出当前有效拟合的 PNG/TIFF/PDF/SVG 图片", 'Export the current valid fit as PNG/TIFF/PDF/SVG'))
        style_button(self.origin_export_button, "export", tr("优先导出当前有效拟合；未计算时自动选区拟合并生成 Origin 项目及预览", 'Export the current valid fit, or automatically select ranges first'))
        self.export_status_label = QLabel(tr("导出：未导出", 'Export: not exported'))
        self.export_status_label.setWordWrap(True)
        self.export_status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        style_status(self.export_status_label, "status")
        export_form.addRow(tr("Origin 绘图模板", 'Origin graph template'), QLabel(tr("内置 Tafel 论文双图", 'Built-in Tafel two-panel figure')))
        export_form.addRow(tr("导出下限 (V)", 'Export lower limit (V)'), self.export_low)
        export_form.addRow(tr("导出上限 (V)", 'Export upper limit (V)'), self.export_high)
        export_form.addRow(self.export_button)
        export_form.addRow(self.figure_export_button)
        export_form.addRow(self.origin_export_button)
        export_form.addRow(self.export_status_label)
        export_layout.addWidget(export_box)
        export_layout.addStretch(1)
        self.tafel_tabs.addTab(self.tafel_export_page, tr("导出", 'Export'))
        layout.addStretch(1)
        notation_hint = QLabel(tr(
            "横轴：电位 <i>E</i> (V)<br>纵轴：log<sub>10</sub>[<i>j</i>/(mA cm<sup>−2</sup>)]<br>计算使用 log<sub>10</sub>(abs(<i>I</i>)×1000/<i>S</i>)。",
            "X-axis: potential <i>E</i> (V)<br>Y-axis: log<sub>10</sub>[<i>j</i>/(mA cm<sup>−2</sup>)]<br>Calculated as log<sub>10</sub>(abs(<i>I</i>)×1000/<i>S</i>).",
        ))
        notation_hint.setTextFormat(Qt.TextFormat.RichText)
        notation_hint.setWordWrap(True)
        result_layout.insertWidget(result_layout.count() - 1, notation_hint)
        controls_scroll = QScrollArea()
        controls_scroll.setWidgetResizable(True)
        controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        controls_scroll.setWidget(controls)
        controls_scroll.setFixedWidth(352)
        from tafel_ui import add_inspector_toggle
        add_inspector_toggle(self.tafel_tabs, controls_scroll)

        self.figure = Figure(constrained_layout=True)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.axes = self.figure.add_subplot(111)
        self.plot_toolbar = TafelNavigationToolbar(self.canvas, self)
        plot_panel = QWidget()
        plot_layout = QVBoxLayout(plot_panel)
        plot_layout.setContentsMargins(0, 0, 0, 0)
        plot_layout.setSpacing(2)
        plot_layout.addWidget(self.plot_toolbar)
        plot_layout.addWidget(self.canvas, 1)
        self.fit_summary = QLabel()
        style_status(self.fit_summary, 'result')
        self.fit_summary.setWordWrap(True)
        plot_layout.addWidget(self.fit_summary)
        curve_layout.addWidget(plot_panel, 1)
        curve_layout.addWidget(controls_scroll)
        self.calculate_button.clicked.connect(self.calculate)
        self.export_button.clicked.connect(self.export_excel)
        self.figure_export_button.clicked.connect(self.export_publication_figure)
        self.origin_export_button.clicked.connect(self.export_origin_automatic)
        self.select_cathodic_button.clicked.connect(lambda: self._activate_plot_selector("cathodic"))
        self.select_anodic_button.clicked.connect(lambda: self._activate_plot_selector("anodic"))
        self.cancel_selection_button.clicked.connect(self._cancel_plot_selector)
        self.area_input.valueChanged.connect(self.invalidate_result)
        self.area_input.valueChanged.connect(self.invalidate_export_status)
        for input_control in (self.cathodic_low, self.cathodic_high, self.anodic_low, self.anodic_high):
            input_control.valueChanged.connect(self.invalidate_result)
        for input_control in (self.export_low, self.export_high):
            input_control.valueChanged.connect(self.invalidate_export_status)
        self.range_selector = ManualRangeSelector(
            self.canvas,
            self.axes,
            lambda: self.data.potentials_v if self.data is not None else None,
            self._apply_plot_selection,
            self._set_selection_hint,
            self._plot_selection_mode_changed,
        )
        self._workspaces = {}
        self.full_workspaces = FullCellPages(self)
        self.workbench = WorkbenchShell(self, tafel_page)
        self.setCentralWidget(self.workbench)
        self.tafel_plot_limits = {}
        self.fit_view.currentIndexChanged.connect(self._redraw)
        self._redraw()

    @property
    def aurbach_workspace(self):
        return self.workspace_for("aurbach")

    @property
    def long_cycle_workspace(self):
        return self.workspace_for("long_ce")

    @property
    def symmetric_workspace(self):
        return self.workspace_for("symmetric_cycle")

    @property
    def symmetric_rate_workspace(self):
        return self.workspace_for("symmetric_rate")

    def workspace_for(self, method):
        """Navigation and direct imports share one live widget per method."""
        if method in self._workspaces:
            return self._workspaces[method]
        previews = ()
        if method == "aurbach":
            from aurbach_gui import AurbachWorkspace
            page = AurbachWorkspace(self)
            previews = ((page.preview_button, page.show_preview),)
            page.tabs.currentChanged.connect(self.workbench.update_primary)
            page.availability_changed.connect(self.workbench.update_primary)
        elif method == "long_ce":
            from long_cycle_ce_gui import LongCycleCEWorkspace
            page = LongCycleCEWorkspace(self)
            previews = ((page.preview_button, page._open_preview),
                        (page.profile_page.open_preview, page.profile_page._open_png))
            page.primary_action_changed.connect(self.workbench.update_primary)
        elif method in ("symmetric_cycle", "symmetric_rate"):
            from symmetric_workspace import SymmetricWorkspace
            page = SymmetricWorkspace(self, rate_performance=method == "symmetric_rate")
            page.changed.connect(self.workbench.update_primary)
        elif method in self.full_workspaces:
            from full_cell_workspace import FullCellWorkspace
            page = FullCellWorkspace(self, rate=method == "full_rate")
            page.changed.connect(self.workbench.update_primary)
        else:
            raise ValueError(f"Unknown workbench page: {method}")
        for button, original in previews:
            button.clicked.disconnect(original)
            button.clicked.connect(self.workbench.show_origin_preview)
        page.file_state_changed.connect(
            lambda path, status, outputs: self.workbench.record_file(path, method, status, outputs)
        )
        self._workspaces[method] = page
        self.workbench.add_workspace(method, page)
        return page

    def retranslate_language(self):
        limits = self.axes.get_xlim(), self.axes.get_ylim()
        if self.data is not None:
            lines = self.source_label.text().splitlines()
            for index, line in enumerate(lines):
                if line.startswith(("Skipped rows: ", "跳过行：")):
                    lines[index] = self.data.skipped_summary
            self.source_label.setText("\n".join(lines))
        if self.current_result is not None and self.data is not None:
            previous = self.status_label.text()
            result_text = self._result_status_text(self.current_result, self.data)
            notice = tr("<br>自动选区仅供参考，请检查拟合范围和图形。", "<br>Automatic ranges are suggestions; review the fit and plot.")
            if previous.endswith(("<br>自动选区仅供参考，请检查拟合范围和图形。", "<br>Automatic ranges are suggestions; review the fit and plot.")):
                result_text += notice
            self.status_label.setText(result_text)
        self._redraw()
        if self.data is not None:
            self.axes.set_xlim(limits[0])
            self.axes.set_ylim(limits[1])

    def show_tafel_export_settings(self) -> None:
        self.workbench.show_page("tafel")
        self.tafel_tabs.setCurrentWidget(self.tafel_export_page)

    def open_aurbach_ce(self, *, source: Path | None = None) -> None:
        if self._origin_worker is not None:
            self.show_error(tr("Origin 正在导出，请等待完成后再启动 Aurbach CE。", 'Wait for the Origin export to finish before starting Aurbach CE.'))
            return
        if source is not None and not self.aurbach_workspace.set_source_path(source):
            return
        self.workbench.show_page("aurbach")

    def open_file_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("选择电化学数据文件", 'Select electrochemical data'), "", tr("电化学数据 (*.txt *.csv *.ndax *.cex *.xlsx);;所有文件 (*)", 'Electrochemical data (*.txt *.csv *.ndax *.cex *.xlsx);;All files (*)'),
        )
        if paths:
            self.import_electrochem_paths(paths)

    def open_long_cycle_ce(self, *, paths: Iterable[str | Path] = (), pick: bool = False) -> None:
        self.workbench.show_page("long_ce")
        if paths:
            self.long_cycle_workspace.load_paths(paths)
        elif pick:
            self.long_cycle_workspace.choose_sources()

    def _confirm_ndax_method(self, path: Path) -> str | None:
        long_cycle_label = tr("半电池长循环 CE", "Half-cell long-cycle CE")
        symmetric_label = tr("对称电池循环", "Symmetric cycling")
        rate_label = tr("对称电池倍率性能", "Symmetric-cell rate performance")
        options = (tr("请选择", "Select a method"), "Aurbach CE", long_cycle_label, symmetric_label, rate_label)
        selected, accepted = QInputDialog.getItem(
            self, tr("确认 NDAX 分析方式", "Confirm NDAX method"),
            tr("{name}\n请选择这一文件的测试方法。", "{name}\nChoose the test method for this file.").format(name=path.name),
            options, 0, False,
        )
        return ({"Aurbach CE": "aurbach", long_cycle_label: "long_ce", symmetric_label: "symmetric_cycle", rate_label: "symmetric_rate"}.get(selected)
                if accepted else None)

    def open_tafel_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("选择 CHI 文本（可多选）", 'Select CHI text files'), "", tr("文本文件 (*.txt *.csv);;所有文件 (*)", 'Text files (*.txt *.csv);;All files (*)'))
        if paths:
            self.import_paths(paths)

    def _confirm_import_method(self, path: Path, method: str) -> bool:
        dialog = QMessageBox(self)
        dialog.setWindowTitle(tr("确认分析方式", 'Confirm analysis method'))
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(tr("无法从文件名和格式确认“{name}”的分析方式。", "The method for {name} cannot be confirmed from its name and format.").format(name=path.name))
        dialog.setInformativeText(tr("仅当该文件来自 {method} 测试时继续。", "Continue only if this file is from a {method} test.").format(method=method))
        accept = dialog.addButton(tr("按 {method} 打开", "Open as {method}").format(method=method), QMessageBox.ButtonRole.AcceptRole)
        cancel = dialog.addButton(QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        return dialog.clickedButton() == accept

    def import_electrochem_paths(self, paths: Iterable[str | Path], warnings: Iterable[str] = ()) -> None:
        tafel_paths: list[Path] = []
        aurbach_paths: list[Path] = []
        long_cycle_paths: list[Path] = []
        symmetric_paths: list[tuple[Path, str]] = []
        full_paths = {"full_cycling": [], "full_rate": []}
        feedback = list(warnings)
        seen: set[str] = set()
        for candidate in paths:
            path = Path(candidate)
            key = normalise_import_path(path)
            if key in seen:
                continue
            seen.add(key)
            try:
                if path.is_dir():
                    tafel_paths.append(path)
                    continue
                if not path.is_file():
                    feedback.append(tr("文件不存在或不可读 {path}", "File not found or unreadable: {path}").format(path=path))
                    self.workbench.record_file(path, "", "文件不存在或不可读")
                    continue
                method = classify_import(path)
            except OSError:
                feedback.append(tr("无法读取 {path}", "Cannot read: {path}").format(path=path))
                self.workbench.record_file(path, "", "无法读取")
                continue
            if method is ImportMethod.TAFEL:
                tafel_paths.append(path)
            elif method is ImportMethod.AURBACH_CE:
                aurbach_paths.append(path)
            elif method in (ImportMethod.FULL_CYCLING, ImportMethod.FULL_RATE):
                full_paths[method.value].append(path)
            elif method is ImportMethod.SYMMETRIC:
                symmetric_paths.append((path, "symmetric_cycle"))
            elif method is ImportMethod.SYMMETRIC_RATE:
                symmetric_paths.append((path, "symmetric_rate"))
            elif method is ImportMethod.LONG_CYCLE_CE:
                long_cycle_paths.append(path)
            elif method is ImportMethod.CONFIRM_TAFEL:
                if self._confirm_import_method(path, "Tafel"):
                    tafel_paths.append(path)
                else:
                    self.workbench.record_file(path, "", "待确认")
            elif method is ImportMethod.CONFIRM_AURBACH_CE:
                choice = self._confirm_ndax_method(path)
                if choice == "aurbach":
                    aurbach_paths.append(path)
                elif choice == "long_ce":
                    long_cycle_paths.append(path)
                elif choice in ("symmetric_cycle", "symmetric_rate"):
                    symmetric_paths.append((path, choice))
                else:
                    self.workbench.record_file(path, "", "待确认")
            else:
                feedback.append(tr("不支持的文件类型 {path}", "Unsupported file type: {path}").format(path=path))
                self.workbench.record_file(path, "", "不支持此格式")
        if tafel_paths:
            self.import_paths(tafel_paths, feedback)
        elif feedback:
            self.source_label.setText("\n".join(feedback))
            self.workbench.show_page("files")
        if aurbach_paths:
            for path in aurbach_paths:
                self.workbench.record_file(path, "aurbach", None)
            if len(aurbach_paths) == 1:
                self.open_aurbach_ce(source=aurbach_paths[0])
            else:
                self.workbench.show_page("files")
                self.statusBar().showMessage(tr("已登记 NDAX 文件，可从数据文件逐个进入 Aurbach CE。", 'NDAX files are listed in Data files; open them individually for Aurbach CE.'), 7000)
        if long_cycle_paths:
            self.open_long_cycle_ce(paths=long_cycle_paths)
        if symmetric_paths:
            batches = {"symmetric_cycle": [], "symmetric_rate": []}
            for path, method in symmetric_paths:
                self.workbench.record_file(path, method, None)
                batches[method].append(path)
            self.workbench.show_page(symmetric_paths[0][1])
            for method, paths in batches.items():
                if paths:
                    self.workspace_for(method).load_paths(paths)

        for method, paths in full_paths.items():
            if paths:
                self.workbench.show_page(method)
                self.full_workspaces[method].load_paths(paths)

    def sync_workbench_files(self) -> None:
        if self.batch_dialog is None:
            return
        active = normalise_import_path(self.current_source_path) if self.current_source_path else None
        for row in self.batch_dialog.rows:
            if normalise_import_path(row.source_path) != active:
                self.workbench.record_file(row.source_path, "tafel", row.status)

    def reopen_workbench_file(self, path: str | Path, method: str) -> None:
        path = Path(path)
        if method == "aurbach":
            self.open_aurbach_ce(source=path)
        elif method in self.full_workspaces:
            self.workbench.show_page(method)
            self.full_workspaces[method].load_paths([path])
        elif method in ("symmetric_cycle", "symmetric_rate"):
            workspace = self.symmetric_rate_workspace if method == "symmetric_rate" else self.symmetric_workspace
            self.workbench.show_page(method)
            workspace.load_paths([path])
        elif method == "long_ce":
            self.open_long_cycle_ce(paths=[path])
        elif method == "tafel":
            if self.data is not None and self.current_source_path and normalise_import_path(path) == normalise_import_path(self.current_source_path):
                self.workbench.show_page("tafel")
            else:
                self.import_paths([path])
        else:
            self.import_electrochem_paths([path])

    def choose_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, tr("选择包含 CHI TXT 的文件夹", 'Select a folder containing CHI TXT files'))
        if directory:
            self.import_paths([directory])

    def import_paths(self, paths: Iterable[str | Path], extra_warnings: Iterable[str] = ()) -> ImportDiscovery:
        discovery = discover_import_paths(paths)
        warnings = [*discovery.warnings, *extra_warnings]
        if not discovery.files:
            if warnings:
                self.source_label.setText(tr("导入提示：\n", "Import notes:\n") + "\n".join(warnings))
            return discovery
        if discovery.routes_to_batch:
            dialog = self._batch_workspace()
            dialog.add_discovery(discovery)
            self.sync_workbench_files()
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            if warnings:
                dialog.progress_label.setText("\n".join([dialog.progress_label.text(), *warnings]))
            return discovery
        try:
            if not self._confirm_tafel_replacement(discovery.files[0]):
                return discovery
            self.load_path(discovery.files[0])
        except TafelError as exc:
            self.source_label.setText(tr("导入失败：{error}", "Import failed: {error}").format(error=exc))
            self.workbench.record_file(discovery.files[0], "tafel", "导入失败")
            self.workbench.show_page("files")
            return discovery
        if warnings:
            self.source_label.setText(self.source_label.text() + tr("\n导入提示：\n", "\nImport notices:\n") + "\n".join(warnings))
        return discovery

    def _confirm_tafel_replacement(self, source: str | Path) -> bool:
        if not self.isVisible() or self.data is None or not self._project_dirty:
            return True
        if self.current_source_path and normalise_import_path(source) == normalise_import_path(self.current_source_path):
            return True
        choice = QMessageBox.question(
            self, tr("切换 Tafel 数据", 'Switch Tafel data'), tr("当前 Tafel 工作区有未保存的改动。可以先保存项目，再切换文件。", 'The Tafel workspace has unsaved changes. Save the project before switching files if needed.'),
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return choice == QMessageBox.StandardButton.Discard or (
            choice == QMessageBox.StandardButton.Save and self.save_project()
        )

    def open_demo(self) -> None:
        demo_path = _resource_directory() / "samples" / "synthetic_chi_case1.txt"
        try:
            if self._confirm_tafel_replacement(demo_path):
                self.load_path(demo_path)
        except TafelError as exc:
            self.show_error(str(exc))

    def open_batch_analysis(self) -> None:
        dialog = self._batch_workspace()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _batch_workspace(self) -> BatchAnalysisDialog:
        if self.batch_dialog is None:
            cathodic_range, anodic_range = self._ranges()
            self.batch_dialog = BatchAnalysisDialog(
                self.area_input.value(),
                cathodic_range,
                anodic_range,
                self._export_range(),
                self,
                self.preset_store,
            )
        else:
            self.batch_dialog.refresh_templates()
        return self.batch_dialog

    def _mark_project_dirty(self) -> None:
        if not self._restoring_project:
            self._project_dirty = True

    def _show_help_page(self, page: str) -> None:
        dialog = HelpDialog(page, self)
        dialog.exec()

    def show_quick_start(self) -> None:
        self._show_help_page("quick_start")

    def show_about(self) -> None:
        self._show_help_page("about")

    def _has_unsaved_project_changes(self) -> bool:
        batch_dirty = self.batch_dialog is not None and (
            self.batch_dialog.project_dirty or self.batch_dialog._selected_draft_dirty
        )
        has_workspace = self.data is not None or (self.batch_dialog is not None and bool(self.batch_dialog.rows))
        return self._project_dirty or batch_dirty or (self.project_file_path is None and has_workspace)

    def _single_project_state(self) -> dict[str, object]:
        cathodic, anodic = self._ranges()
        cathodic = _validate_range(tr("阴极", "Cathodic"), cathodic)
        anodic = _validate_range(tr("阳极", "Anodic"), anodic)
        export_range = _validate_range(tr("导出", "export"), self._export_range())
        source_path = self.current_source_path
        if source_path is not None:
            source_path = _project_text(source_path, "source_path", maximum=32768)
        embedded = serialise_parsed_data(self.data) if self.data is not None else None
        if self.current_result is not None and self.data is None:
            raise TafelError(tr("当前拟合结果没有对应的数据，不能保存项目。", "A project cannot save a fit without its underlying data."))
        try:
            source_exists = bool(source_path and Path(source_path).is_file())
        except OSError:
            source_exists = False
        return {
            "state_version": 1,
            "source_path": source_path,
            "source_snapshot": {
                "policy": "embedded_snapshot_only",
                "source_exists_at_save": source_exists,
                "embedded_sha256": embedded["sha256"] if embedded is not None else None,
            },
            "data": embedded,
            "parameters": {
                "area_cm2": self.area_input.value(),
                "cathodic_range_v": list(cathodic),
                "anodic_range_v": list(anodic),
                "export_range_v": list(export_range),
            },
            "result_signature": serialise_result_signature(self.current_result) if self.current_result is not None else None,
            "metadata": validate_experiment_metadata(self.metadata, self.data.source_name if self.data is not None else "sample").as_dict(),
            "quality_flags": [tr("使用嵌入的已解析数据快照；恢复时不会重新读取源路径。", "Restoring the project uses its embedded data snapshot.")] if embedded is not None else [],
        }

    @staticmethod
    def _decode_single_project_state(state: object) -> RestoredSingleProject:
        if not isinstance(state, dict) or state.get("state_version") != 1:
            raise TafelError(tr("单文件项目状态格式或版本无效。", "The single-file project state or version is invalid."))
        parameters = state.get("parameters")
        if not isinstance(parameters, dict):
            raise TafelError(tr("单文件项目缺少参数。", "The single-file project is missing parameters."))
        area = _validate_area(_project_number(parameters.get("area_cm2"), "area_cm2"))
        cathodic = _project_range(parameters.get("cathodic_range_v"), tr("阴极", "Cathodic"))
        anodic = _project_range(parameters.get("anodic_range_v"), tr("阳极", "Anodic"))
        export_range = _project_range(parameters.get("export_range_v"), tr("导出", "export"))
        raw_source_path = state.get("source_path")
        if raw_source_path is not None and not isinstance(raw_source_path, str):
            raise TafelError(tr("项目中的源路径无效。", "The source path in the project is invalid."))
        source_path = raw_source_path
        metadata_source = source_path or "sample"
        metadata = validate_experiment_metadata(state.get("metadata"), metadata_source)
        source_snapshot = state.get("source_snapshot")
        if not isinstance(source_snapshot, dict) or source_snapshot.get("policy") != "embedded_snapshot_only" or not isinstance(source_snapshot.get("source_exists_at_save"), bool):
            raise TafelError(tr("项目中的源数据溯源信息无效。", "Invalid source provenance in the project."))
        data_payload = state.get("data")
        signature = state.get("result_signature")
        if data_payload is None:
            if signature is not None or source_snapshot.get("embedded_sha256") is not None:
                raise TafelError(tr("没有嵌入数据的单文件项目不能包含拟合结果。", "The project needs embedded data to restore a single-file fit."))
            return RestoredSingleProject(None, source_path, area, cathodic, anodic, export_range, None, metadata)
        data = deserialise_parsed_data(data_payload)
        expected_hash = source_snapshot.get("embedded_sha256")
        if not isinstance(expected_hash, str) or expected_hash != _parsed_data_hash(data):
            raise TafelError(tr("项目中的单文件数据与其溯源校验指纹不一致。", "Single-file data does not match its stored checksum."))
        result: TafelResult | None = None
        if signature is not None:
            try:
                result = analyse_tafel(data, area, cathodic, anodic)
            except TafelError as exc:
                raise TafelError(tr("项目中的单文件拟合无法通过恢复校验。", "Could not validate the single-file fit on restore.")) from exc
            if not result_matches_signature(result, signature):
                raise TafelError(tr("项目中的单文件拟合校验不一致。", "The single-file fit did not match when revalidated."))
        metadata = validate_experiment_metadata(state.get("metadata"), data.source_name)
        return RestoredSingleProject(data, source_path, area, cathodic, anodic, export_range, result, metadata)

    def build_project_document(self) -> dict[str, object]:
        """Build one portable analysis snapshot; source TXT files remain untouched."""
        batch_state = self.batch_dialog.project_state() if self.batch_dialog is not None else None
        active_view = "batch" if self.batch_dialog is not None and self.batch_dialog.isVisible() else "single"
        return make_project_document(single=self._single_project_state(), batch=batch_state, active_view=active_view)

    def _prepare_project_document(self, document: object) -> tuple[RestoredSingleProject, BatchAnalysisDialog | None, str]:
        """Validate all data and build an isolated candidate before UI replacement."""
        try:
            validated = validate_project_document(document)
        except ProjectError as exc:
            raise TafelError(str(exc)) from exc
        single_state = self._decode_single_project_state(validated.get("single"))
        candidate_batch: BatchAnalysisDialog | None = None
        try:
            batch_state = validated.get("batch")
            if batch_state is not None:
                candidate_batch = BatchAnalysisDialog(
                    single_state.area_cm2,
                    single_state.cathodic_range_v,
                    single_state.anodic_range_v,
                    single_state.export_range_v,
                    self,
                )
                candidate_batch.restore_project_state(batch_state)
            return single_state, candidate_batch, str(validated["active_view"])
        except Exception:
            if candidate_batch is not None:
                candidate_batch.deleteLater()
            raise

    def _discard_project_candidate(self, candidate: BatchAnalysisDialog | None) -> None:
        if candidate is not None:
            candidate.close()
            candidate.deleteLater()

    def _result_status_text(self, result: TafelResult, data: ParsedData) -> str:
        c, a = result.cathodic, result.anodic
        return tr(
            "阴极：a={cs:.6g}, b={ci:.6g}, R²={cr:.5f}, n={cn}\n"
            "阳极：a={as_:.6g}, b={ai:.6g}, R²={ar:.5f}, n={an}\n"
            "交点：<i>E</i><sub>eq</sub>={eq:.8g} V，log(<i>j</i><sub>0</sub>)={log:.8g}，<i>j</i><sub>0</sub>={j:.8g} mA cm<sup>−2</sup><br>{quality}",
            "Cathodic: a={cs:.6g}, b={ci:.6g}, R²={cr:.5f}, n={cn}\n"
            "Anodic: a={as_:.6g}, b={ai:.6g}, R²={ar:.5f}, n={an}\n"
            "Intersection: <i>E</i><sub>eq</sub>={eq:.8g} V, log(<i>j</i><sub>0</sub>)={log:.8g}, <i>j</i><sub>0</sub>={j:.8g} mA cm<sup>−2</sup><br>{quality}",
        ).format(cs=c.slope, ci=c.intercept, cr=c.r_squared, cn=c.count,
                 as_=a.slope, ai=a.intercept, ar=a.r_squared, an=a.count,
                 eq=result.equilibrium_potential_v, log=result.log_j0, j=result.j0_ma_cm2,
                 quality=fit_quality_summary(data, result, rich_text=True))

    def _apply_prepared_project(
        self,
        prepared: tuple[RestoredSingleProject, BatchAnalysisDialog | None, str],
        project_path: Path | None = None,
    ) -> None:
        single, candidate_batch, active_view = prepared
        old_batch = self.batch_dialog
        self._restoring_project = True
        try:
            for control, value in (
                (self.area_input, single.area_cm2),
                (self.cathodic_low, single.cathodic_range_v[0]),
                (self.cathodic_high, single.cathodic_range_v[1]),
                (self.anodic_low, single.anodic_range_v[0]),
                (self.anodic_high, single.anodic_range_v[1]),
                (self.export_low, single.export_range_v[0]),
                (self.export_high, single.export_range_v[1]),
            ):
                blocker = QSignalBlocker(control)
                control.setValue(value)
                del blocker
            self.data = single.data
            self.current_source_path = single.source_path
            self.current_result = single.result
            self.metadata = single.metadata
            if single.data is None:
                self.source_label.setText(tr("已恢复项目：没有单文件数据。", "Project restored. No single-file data."))
                self.status_label.setText(tr("结果：未计算", 'Result: not calculated'))
                self.export_status_label.setText(tr("导出：未导出", 'Export: not exported'))
            else:
                source_detail = tr(f"\n原源路径：{single.source_path}", f"\nOriginal source: {single.source_path}") if single.source_path else ""
                self.source_label.setText(
                    tr(f"样品：{single.metadata.sample_name}\n已恢复：{single.data.source_name}{source_detail}\n"
                    "数据来自嵌入快照，未重新读取源文件。\n"
                    f"{single.data.skipped_summary}", f"Sample: {single.metadata.sample_name}\nRestored: {single.data.source_name}{source_detail}\nData came from the embedded project snapshot.\n{single.data.skipped_summary}")
                )
                self.status_label.setText(self._result_status_text(single.result, single.data) if single.result is not None else tr("结果：已恢复数据；请按当前范围计算。", "Data restored. Calculate the selected ranges."))
                self.export_status_label.setText(tr("导出：已恢复数据；请重新导出。", "Data restored. Export it again to create new files."))
            self.batch_dialog = candidate_batch
            self.project_file_path = project_path
            self._project_dirty = False
            if candidate_batch is not None:
                candidate_batch.mark_project_saved()
            self._redraw()
        finally:
            self._restoring_project = False
        if old_batch is not None and old_batch is not candidate_batch:
            old_batch.close()
            old_batch.deleteLater()
        self._record_tafel_status("已计算" if single.result is not None else "待计算")
        self.sync_workbench_files()
        self.workbench.show_page("tafel" if active_view != "batch" else "files")
        if candidate_batch is not None and active_view == "batch":
            candidate_batch.show()
            candidate_batch.raise_()
            candidate_batch.activateWindow()

    def apply_project_document(self, document: object, project_path: str | Path | None = None) -> None:
        """Programmatic transactional project restore used by tests and open-project UI."""
        prepared = self._prepare_project_document(document)
        target = Path(project_path) if project_path is not None else None
        self._apply_prepared_project(prepared, target)

    def save_project(self) -> bool:
        try:
            document = self.build_project_document()
        except (TafelError, ProjectError) as exc:
            self.show_error(tr("无法保存项目：{error}", "Cannot save project: {error}").format(error=exc))
            return False
        suggested = self.project_file_path.name if self.project_file_path is not None else "tafel_analysis.tafelproj"
        path, _ = QFileDialog.getSaveFileName(self, tr("保存 Tafel 分析项目", 'Save Tafel project'), suggested, tr("Tafel 项目 (*.tafelproj);;所有文件 (*)", 'Tafel project (*.tafelproj);;All files (*)'))
        if not path:
            return False
        target = normalise_project_path(path)
        if target.exists():
            answer = QMessageBox.question(
                self, tr("确认覆盖", 'Confirm overwrite'), tr(f"{target.name} 已存在。是否覆盖该项目文件？\n原始 CHI/Excel 文件不会被修改。", f"{target.name} already exists. Replace the project file?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        try:
            target = write_project(target, document)
        except ProjectError as exc:
            self.show_error(str(exc))
            return False
        self.project_file_path = target
        self._project_dirty = False
        if self.batch_dialog is not None:
            self.batch_dialog.mark_project_saved()
        self.statusBar().showMessage(tr("项目已保存：{path}", "Project saved: {path}").format(path=target), 8000)
        return True

    def open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("打开 Tafel 分析项目", 'Open Tafel project'), "", tr("Tafel 项目 (*.tafelproj);;所有文件 (*)", 'Tafel project (*.tafelproj);;All files (*)'))
        if not path:
            return
        try:
            document = read_project(path)
            prepared = self._prepare_project_document(document)
        except (ProjectError, TafelError) as exc:
            self.show_error(tr("无法打开项目：{error}", "Cannot open project: {error}").format(error=exc))
            return
        if self._has_unsaved_project_changes():
            answer = QMessageBox.question(
                self, tr("替换当前分析？", 'Replace current analysis?'), tr("当前分析尚未保存。打开项目会替换当前单文件和批量工作区。是否继续？", 'The current analysis is unsaved. Opening a project replaces the single and batch workspaces. Continue?'),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._discard_project_candidate(prepared[1])
                return
        self._apply_prepared_project(prepared, Path(path))
        self.statusBar().showMessage(tr("项目已打开：{path}", "Project opened: {path}").format(path=Path(path)), 8000)

    def closeEvent(self, event: object) -> None:  # Qt event kept generic for compatibility.
        if any(page.worker is not None for key, page in self._workspaces.items() if key != "aurbach"):
            self.show_error(tr("数据正在处理，请等待完成后再关闭窗口。", 'Data processing is in progress. Wait until it finishes before closing.'))
            event.ignore()  # type: ignore[union-attr]
            return
        if "aurbach" in self._workspaces and self.aurbach_workspace.worker is not None:
            self.show_error(tr("Aurbach CE 正在处理，请等待完成后再关闭窗口。", 'Aurbach CE is processing. Wait until it finishes before closing.'))
            event.ignore()  # type: ignore[union-attr]
            return
        if self._origin_worker is not None:
            self.show_error(tr("Origin 正在导出，请等待完成后再关闭窗口。", 'Origin export is running. Wait until it finishes before closing.'))
            event.ignore()  # type: ignore[union-attr]
            return
        """Never discard a live analysis, including uncommitted batch drafts, silently."""
        # Unit/integration helpers often dispose of an unshown temporary window.
        # A real user-visible application window is always shown before a close
        # request, while prompting an invisible fixture would deadlock tests.
        if not self.isVisible():
            event.accept()  # type: ignore[union-attr]
            return
        if not self._has_unsaved_project_changes():
            event.accept()  # type: ignore[union-attr]
            return
        answer = QMessageBox.question(
            self,
            tr("保存分析项目？", 'Save analysis project?'),
            tr("当前分析、批量结果或趋势设置尚未保存。关闭会丢失这些内容。", 'The analysis, batch results or trend settings contain unsaved changes. Closing will discard them.'),
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Discard:
            event.accept()  # type: ignore[union-attr]
            return
        if answer == QMessageBox.StandardButton.Save and self.save_project():
            event.accept()  # type: ignore[union-attr]
            return
        # Cancel, a cancelled Save dialog, or a failed atomic write all keep
        # the window and its in-memory result intact.
        event.ignore()  # type: ignore[union-attr]

    def dragEnterEvent(self, event: object) -> None:
        if event.mimeData().hasUrls():  # type: ignore[union-attr]
            event.acceptProposedAction()  # type: ignore[union-attr]
        else:
            event.ignore()  # type: ignore[union-attr]

    def dropEvent(self, event: object) -> None:
        paths, warnings = local_paths_from_mime(event.mimeData())  # type: ignore[union-attr]
        self.import_electrochem_paths(paths, warnings)
        event.acceptProposedAction()  # type: ignore[union-attr]

    def load_path(self, path: str | Path) -> None:
        self.load_parsed_data(load_chi_file(path), source_path=str(Path(path)))

    def edit_experiment_metadata(self) -> None:
        """Edit provenance only; numerical data and a valid fit remain unchanged."""
        source = self.current_source_path or (self.data.source_name if self.data is not None else tr("未导入样品", "Sample not imported"))
        dialog = ExperimentMetadataDialog(validate_experiment_metadata(self.metadata, source), source, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.metadata = dialog.metadata()
        except TafelError as exc:
            self.show_error(str(exc))
            return
        if not self._restoring_project:
            self._project_dirty = True
        original_path = self.current_source_path or (self.data.source_name if self.data is not None else "")
        self.source_label.setText(
            tr(f"样品：{self.metadata.sample_name}\n", f"Sample: {self.metadata.sample_name}\n")
            + (tr("已导入：{name}\n原始路径：{path}\n{summary}", "Imported: {name}\nOriginal path: {path}\n{summary}")
               .format(name=self.data.source_name, path=original_path, summary=self.data.skipped_summary)
               if self.data is not None else tr("尚未导入文件", "No file imported"))
        )

    def load_parsed_data(self, data: ParsedData, source_path: str | None = None) -> None:
        self.data = data
        self.current_source_path = source_path
        self.metadata = default_experiment_metadata(source_path or data.source_name)
        self.current_result = None
        self.source_label.setText(tr("已导入：{name}\n{summary}", "Imported: {name}\n{summary}").format(name=data.source_name, summary=data.skipped_summary))
        self.status_label.setText(tr("结果：文件已变更，请按当前范围计算。", 'Result: file changed. Calculate the current ranges.'))
        self.export_status_label.setText(tr("导出：文件已变更，请重新导出。", 'Export: file changed. Export again.'))
        self._mark_project_dirty()
        self._redraw()
        self._record_tafel_status("待计算")
        self.tafel_tabs.setCurrentIndex(0)
        self.workbench.show_page("tafel")

    def _record_tafel_status(self, status: str, outputs: tuple[Path, ...] = ()) -> None:
        if self.current_source_path:
            self.workbench.record_file(self.current_source_path, "tafel", status, outputs)

    def invalidate_result(self, *_: object) -> None:
        stale = self.current_result is not None
        self.current_result = None
        self._mark_project_dirty()
        if self.data is not None:
            self.status_label.setText(tr("结果已过期：面积或范围已修改，请重新计算。", 'Result is out of date: area or range changed. Recalculate.'))
            self._record_tafel_status("结果已过期" if stale else "待计算")
        self._redraw()

    def invalidate_export_status(self, *_: object) -> None:
        self._mark_project_dirty()
        if self.data is None:
            self.export_status_label.setText(tr("导出：未导出", 'Export: not exported'))
        else:
            self.export_status_label.setText(tr("导出结果已过期：面积或导出范围已修改，请重新导出。", 'Export is out of date: area or export range changed. Export again.'))

    def _ranges(self) -> tuple[tuple[float, float], tuple[float, float]]:
        return (
            (self.cathodic_low.value(), self.cathodic_high.value()),
            (self.anodic_low.value(), self.anodic_high.value()),
        )

    def _export_range(self) -> tuple[float, float]:
        return self.export_low.value(), self.export_high.value()

    def _template_choices(self, title: str) -> ParameterTemplate | None:
        try:
            templates = self.preset_store.list_templates()
        except PresetError as exc:
            self.show_error(str(exc))
            return None
        if not templates:
            self.show_error(tr("尚未保存参数模板。请先使用“保存当前参数为模板…”。", 'No parameter templates saved. Save current parameters as a template first.'))
            return None
        names = [template.name for template in templates]
        name, accepted = QInputDialog.getItem(self, title, tr("模板：", "Template:"), names, 0, False)
        if not accepted:
            return None
        return next(template for template in templates if template.name == name)

    def _current_parameter_template(self, name: str) -> ParameterTemplate:
        return ParameterTemplate(name, self.area_input.value(), self._ranges()[0], self._ranges()[1], self._export_range())

    def load_parameter_template(self) -> None:
        template = self._template_choices(tr("加载参数模板", "Load parameter template"))
        if template is None:
            return
        controls_and_values = (
            (self.area_input, template.area_cm2),
            (self.cathodic_low, template.cathodic_range_v[0]),
            (self.cathodic_high, template.cathodic_range_v[1]),
            (self.anodic_low, template.anodic_range_v[0]),
            (self.anodic_high, template.anodic_range_v[1]),
            (self.export_low, template.export_range_v[0]),
            (self.export_high, template.export_range_v[1]),
        )
        for control, value in controls_and_values:
            blocker = QSignalBlocker(control)
            control.setValue(value)
            del blocker
        # Deliberately use the normal invalidation path once: a template must
        # never make an existing fit appear current.
        self.invalidate_result()
        self.invalidate_export_status()
        self.selection_hint.setText(tr(f"已加载参数模板“{template.name}”；当前拟合已过期，请按当前范围计算。", f"Loaded parameter template “{template.name}”. Calculate the selected ranges to update the fit."))

    def save_parameter_template(self) -> None:
        name, accepted = QInputDialog.getText(self, tr("保存参数模板", "Save parameter template"), tr("模板名称：", "Template name:"))
        if not accepted:
            return
        try:
            template = self.preset_store.save(self._current_parameter_template(name))
        except PresetError as exc:
            if tr("已存在", "Already exists") not in str(exc):
                self.show_error(str(exc))
                return
            answer = QMessageBox.question(
                self, tr("确认覆盖模板", "Replace template"), tr(f"参数模板“{name.strip()}”已存在。是否用当前参数覆盖？", f"Replace parameter template “{name.strip()}” with the current parameters?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            try:
                template = self.preset_store.save(self._current_parameter_template(name), overwrite=True)
            except PresetError as overwrite_error:
                self.show_error(str(overwrite_error))
                return
        if self.batch_dialog is not None:
            self.batch_dialog.refresh_templates(template.name)
        self.selection_hint.setText(tr(f"已保存本机参数模板“{template.name}”。", f"Saved local parameter template “{template.name}”."))

    def delete_parameter_template(self) -> None:
        template = self._template_choices(tr("删除参数模板", "Delete parameter template"))
        if template is None:
            return
        answer = QMessageBox.question(
            self, tr("确认删除模板", "Delete template"), tr(f"删除本机参数模板“{template.name}”？\n项目、样品和原始数据不会受影响。", f"Delete local parameter template “{template.name}”?\nProjects, samples, and source data are kept."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.preset_store.delete(template.name)
        except PresetError as exc:
            self.show_error(str(exc))
            return
        if self.batch_dialog is not None:
            self.batch_dialog.refresh_templates()
        self.selection_hint.setText(tr(f"已删除本机参数模板“{template.name}”。", f"Deleted local parameter template “{template.name}”."))

    def set_startup_template(self) -> None:
        template = self._template_choices(tr("设为启动默认模板", "Set startup template"))
        if template is None:
            return
        try:
            self.preset_store.set_startup_default(template.name)
        except PresetError as exc:
            self.show_error(str(exc))
            return
        self.selection_hint.setText(tr(f"已将“{template.name}”设为启动默认模板；下次打开软件时生效。", f"“{template.name}” will be loaded the next time you open the app."))

    def clear_startup_template(self) -> None:
        answer = QMessageBox.question(
            self, tr("取消启动默认", 'Clear startup default'), tr("取消启动默认模板？下次启动将使用内置默认参数。", "Clear the startup template and use the built-in defaults next time?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.preset_store.set_startup_default(None)
        except PresetError as exc:
            self.show_error(str(exc))
            return
        self.selection_hint.setText(tr("已取消启动默认模板；下次启动将使用内置默认参数。", "Startup template cleared. The app will use the built-in defaults next time."))

    def _set_selection_hint(self, message: str) -> None:
        self.selection_hint.setText(message)

    def _plot_selection_mode_changed(self, branch: str | None) -> None:
        for button, expected in (
            (self.select_cathodic_button, "cathodic"),
            (self.select_anodic_button, "anodic"),
        ):
            blocker = QSignalBlocker(button)
            button.setChecked(branch == expected)
            del blocker

    def _activate_plot_selector(self, branch: str) -> None:
        self.range_selector.activate(branch)

    def _cancel_plot_selector(self) -> None:
        self.range_selector.cancel()

    def _apply_plot_selection(self, branch: str, low: float, high: float) -> None:
        """Write a validated mouse range into the normal manual inputs.

        The existing ``valueChanged`` connections invalidate a previous result
        and mark the project dirty, so the visual path has exactly the same
        stale-result semantics as direct numeric editing.
        """
        controls = (
            (self.cathodic_low, low),
            (self.cathodic_high, high),
        ) if branch == "cathodic" else (
            (self.anodic_low, low),
            (self.anodic_high, high),
        )
        for control, value in controls:
            control.setValue(value)
        self._set_selection_hint(
            tr(f"已更新{ManualRangeSelector._BRANCH_LABELS[branch]}手动区间（{low:.5g} 至 {high:.5g} V）；请按当前范围计算。", f"Updated the {ManualRangeSelector.branch_label(branch)} range ({low:.5g} to {high:.5g} V). Calculate the selected ranges.")
        )

    def _export_default_filename(self) -> str:
        stem = Path(self.data.source_name).stem if self.data is not None else "plot_data"
        low, high = self._export_range()
        return f"{stem}_{low:g}_to_{high:g}.xlsx"

    def export_origin_automatic(self) -> None:
        if self.data is None:
            self.show_error(tr("请先导入单个 CHI 文本。", 'Import one CHI text file first.'))
            return
        if self._origin_worker is not None:
            return
        result = self.current_result
        if result is None:
            try:
                cathode, anode = automatic_tafel_ranges(self.data, self.area_input.value())
                # Spin boxes have finite precision; fit exactly the ranges displayed.
                for control, value in zip((self.cathodic_low, self.cathodic_high, self.anodic_low, self.anodic_high), (*cathode, *anode)):
                    control.setValue(value)
                result = analyse_tafel(self.data, self.area_input.value(), *self._ranges())
            except TafelError as exc:
                self.show_error(str(exc))
                return
            self.current_result = result
            self.status_label.setText(self._result_status_text(result, self.data) + tr("<br>自动选区仅供参考，请检查拟合范围和图形。", "<br>Automatic ranges are suggestions; review the fit and plot."))
            self._record_tafel_status("已计算")
            self._mark_project_dirty()
            self._redraw()
        default = str(Path(self.current_source_path).with_suffix('.opju')) if self.current_source_path else Path(self.data.source_name).stem + '.opju'
        key = self.current_source_path or self.data.source_name
        choice = choose_origin_output(self, tr("保存 Origin 项目", 'Save Origin project'),
                                      self._origin_export_paths.get(key, default))
        if choice is None:
            return
        destination, overwrite = choice
        self.origin_export_button.setEnabled(False)
        self.workbench.update_primary()
        self.export_status_label.setText(tr("正在生成 Origin 项目和预览，请稍候…", 'Creating the Origin project and preview…'))
        worker = OriginExportWorker(destination, self.data, result, self.area_input.value(), self.metadata.sample_name,
                                    self, {view: limits for view, limits in self.tafel_plot_limits.items() if limits is not None},
                                    overwrite=overwrite)
        self._origin_worker = worker
        self._origin_source_path = self.current_source_path
        worker.succeeded.connect(self._origin_export_succeeded)
        worker.failed.connect(self._origin_export_failed)
        worker.finished.connect(self._origin_export_finished)
        worker.start()

    def _origin_export_succeeded(self, project: str, preview: str) -> None:
        same_result = self._origin_matches_current()
        if self._origin_worker is not None:
            self._origin_export_paths[self._origin_source_path or self._origin_worker.data.source_name] = Path(project)
        if self._origin_source_path:
            self.workbench.record_file(
                self._origin_source_path, "tafel", "已导出" if same_result else None,
                (project, preview),
            )
        if not same_result:
            self.statusBar().showMessage(tr("之前的 Tafel 结果已导出，可在数据文件页查看。", 'The previous Tafel result was exported; see Data files.'), 7000)
            return
        self.export_status_label.setText(tr("Origin 导出成功：\n{project}\n预览：{preview}", "Origin export succeeded:\n{project}\nPreview: {preview}").format(project=project, preview=preview))
        self._tafel_preview = self.current_result, Path(preview)
        if self.workbench.current_page == 'tafel':
            self.workbench.preview_toggle.setChecked(True)
            self.workbench._toggle_preview()
            return

    def _origin_export_failed(self, message: str) -> None:
        if self._origin_matches_current():
            self.export_status_label.setText(tr("Origin 导出失败。", 'Origin export failed.'))
        self.show_error(tr("Origin 导出失败：", "Origin export failed: ") + message)

    def _origin_matches_current(self) -> bool:
        worker = self._origin_worker
        return worker is None or (
            worker.data is self.data and worker.result is self.current_result
            and worker.sample_name == self.metadata.sample_name
        )

    def _origin_export_finished(self) -> None:
        self.origin_export_button.setEnabled(True)
        self.workbench.update_primary()
        worker = self._origin_worker
        self._origin_worker = None
        self._origin_source_path = None
        if worker is not None:
            worker.deleteLater()

    def export_publication_figure(self) -> None:
        """Export only the visible, currently valid manual fit as a publication figure."""
        if self.data is None or self.current_result is None:
            self.show_error(tr("请先完成当前范围的 Tafel 拟合，再导出论文级拟合图。", 'Calculate the current Tafel fit before exporting.'))
            return
        dialog = PublicationFigureExportDialog(((self.data.source_name, True),), batch=False, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            settings = dialog.settings()
            series = PublicationSeries(
                Path(self.data.source_name).stem or "sample",
                self.data.potentials_v,
                calculate_log_current_density(self.data, self.area_input.value()),
                self.current_result,
            )
            figure = create_single_tafel_figure(series, settings)
        except (TafelError, PlotExportError) as exc:
            self.show_error(str(exc))
            return
        image_format = dialog.image_format()
        stem = Path(self.data.source_name).stem or "tafel"
        destination = _choose_figure_destination(self, image_format, f"{stem}_tafel_fit.{image_format}")
        if destination is None:
            return
        try:
            target = export_figure_atomic(figure, destination, image_format, settings.dpi)
        except PlotExportError as exc:
            self.show_error(str(exc))
            return
        self.export_status_label.setText(tr("论文图导出成功：\n{path}", "Publication figure exported:\n{path}").format(path=target))
        self._record_tafel_status("已导出", (target,))

    def export_excel(self) -> None:
        if self.data is None:
            self.show_error(tr("请先导入 CHI 文本，或点击“打开合成示例”。", 'Import CHI text or open the synthetic example first.'))
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("导出绘图数据", 'Export plot data'),
            self._export_default_filename(),
            tr("Excel 工作簿 (*.xlsx)", 'Excel workbook (*.xlsx)'),
        )
        if not path:
            return
        destination = _normalise_export_path(path)
        if destination != Path(path) and destination.exists():
            answer = QMessageBox.question(
                self,
                tr("确认覆盖", 'Confirm overwrite'),
                tr(f"{destination.name} 已存在。是否覆盖？", f"{destination.name} already exists. Replace it?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            row_count = export_plot_data_xlsx(path, self.data, self.area_input.value(), self._export_range(), self.metadata, self.current_source_path)
        except TafelError as exc:
            self.show_error(str(exc))
            return
        self.export_status_label.setText(tr("导出成功：{count} 行\n{path}", "Exported {count} rows:\n{path}").format(count=row_count, path=destination))
        if self.current_source_path:
            self.workbench.record_file(self.current_source_path, "tafel", None, (destination,))

    def calculate(self) -> None:
        if self.data is None:
            self.show_error(tr("请先导入 CHI 文本，或点击“打开合成示例”。", 'Import CHI text or open the synthetic example first.'))
            return
        cathodic_range, anodic_range = self._ranges()
        try:
            result = analyse_tafel(self.data, self.area_input.value(), cathodic_range, anodic_range)
        except TafelError as exc:
            self.current_result = None
            self._redraw()
            self._record_tafel_status("计算失败")
            self.show_error(str(exc))
            return
        self.current_result = result
        self.status_label.setText(self._result_status_text(result, self.data))
        self._record_tafel_status("已计算")
        self._mark_project_dirty()
        self._redraw()

    def _redraw(self) -> None:
        self.canvas.plot_limits = self.tafel_plot_limits.get(self.fit_view.currentData())
        self.axes.clear()
        if _HAS_CJK_FONT:
            self.axes.set_xlabel(tr("电位 E (V)", "Potential E (V)"))
            self.axes.set_ylabel(PLOT_LOG_CURRENT_DENSITY_LABEL)
            raw_label, cathodic_label, anodic_label, cross_label = tr("原始点（保留采集顺序）", "Data (acquisition order)"), tr("阴极拟合/外推", "Cathodic fit/extrapolation"), tr("阳极拟合/外推", "Anodic fit/extrapolation"), PLOT_INTERSECTION_LABEL
        else:
            self.axes.set_xlabel("Potential E (V)")
            self.axes.set_ylabel(PLOT_LOG_CURRENT_DENSITY_LABEL)
            raw_label, cathodic_label, anodic_label, cross_label = "Data (acquisition order)", "Cathodic fit/extrapolation", "Anodic fit/extrapolation", PLOT_INTERSECTION_LABEL
        self.axes.spines[['top', 'right']].set_visible(False)
        self.axes.grid(True, axis='y', color='#dce6e1', linewidth=0.7)
        show_fit = self.fit_view.currentData() == 'fit'
        self.fit_summary.setVisible(self.current_result is not None)
        if self.current_result is not None:
            self.fit_summary.setText(
                f"E<sub>corr</sub>　{self.current_result.equilibrium_potential_v:.5g} V"
                f"　　 i<sub>corr</sub>　{self.current_result.j0_ma_cm2:.4g} mA cm<sup>−2</sup>"
            )
        if hasattr(self, 'workbench'):
            self.workbench.update_primary()
        if self.data is not None:
            try:
                log_j = calculate_log_current_density(self.data, self.area_input.value())
            except TafelError:
                log_j = None
            if log_j is not None:
                self.axes.scatter(self.data.potentials_v, log_j, s=18, color="#2c7fb8", label=raw_label)
            cathodic_range, anodic_range = self._ranges()
            if show_fit:
                self.axes.axvspan(*cathodic_range, color="#b16d47", alpha=0.08)
                self.axes.axvspan(*anodic_range, color="#27776c", alpha=0.08)
        if self.current_result is not None and show_fit:
            result = self.current_result
            for fit, color, label in (
                (result.cathodic, "#d95f0e", cathodic_label),
                (result.anodic, "#1b9e77", anodic_label),
            ):
                y = np.linspace(min(fit.potential_low_v, result.equilibrium_potential_v), max(fit.potential_high_v, result.equilibrium_potential_v), 100)
                self.axes.plot(y, fit.slope * y + fit.intercept, color=color, linewidth=2, label=label)
            self.axes.scatter([result.equilibrium_potential_v], [result.log_j0], color="crimson", marker="x", s=70, zorder=3, label=cross_label)
        handles, labels = self.axes.get_legend_handles_labels()
        if handles:
            self.axes.legend(loc="best")
        self.range_selector.axes_redrawn()
        self.canvas.draw_idle()

    def show_error(self, message: str) -> None:
        QMessageBox.warning(self, tr("无法计算", 'Unable to calculate'), message)


def main(argv: list[str] | None = None) -> int:
    if argv is None and len(sys.argv) == 3 and sys.argv[1] == "--origin-scene":
        from workspace_origin import main as origin_scene
        return origin_scene(sys.argv[2])
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--check-desktop", action="store_true", help="Verify hidden Tauri home and interactive plot")
    parser.add_argument("--classic-event", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--classic", action="store_true", help="Use the classic home screen")
    parser.add_argument("--self-test", action="store_true", help="Verify that the bundled application can load and exit")
    parser.add_argument("--check-ndax", type=Path, help="Check the complete native NDAX frame against NewareNDA")
    parser.add_argument("--check-symmetric", type=Path, help="Check native decoding and the hidden Tauri viewer against the Python reference")
    args = parser.parse_args(argv)
    if args.check_ndax:
        from ndax_native import verify_file
        return verify_file(args.check_ndax.resolve())
    if args.check_symmetric:
        from symmetric_native import verify_native
        return verify_native(args.check_symmetric.resolve())
    if args.self_test:
        # Packaging smoke test: no window and no user data, but exercise bundled assets.
        try:
            from openpyxl import load_workbook
            from NewareNDA import read as read_neware_file
            from aurbach_ce import DEFAULT_TEMPLATE
            if getattr(sys, "frozen", False):
                library = compute_native._library()
                if not all(hasattr(library, name) for name in (
                    "es_tafel_fit", "es_tafel_search", "es_tafel_cross",
                    "es_ace_groups", "es_ace_capacity", "es_ace_efficiency",
                    "es_half_pairs", "es_half_formal", "es_cycle_onset",
                    "es_full_points", "es_full_ranges", "es_full_retention", "es_full_rate"
                )):
                    return 1
            from aurbach_gui import AurbachDialog
            from cycle_profiles_origin import DEFAULT_TEMPLATE as CYCLE_PROFILE_TEMPLATE
            from long_cycle_ce_origin import DEFAULT_TEMPLATE as LONG_CE_TEMPLATE

            app = QApplication.instance() or QApplication([])
            app.setWindowIcon(_app_icon())
            window = TafelMainWindow()
            from PyQt6.QtCore import QSettings
            from i18n import set_language
            with tempfile.TemporaryDirectory() as language_dir:
                preference = QSettings(str(Path(language_dir) / "language.ini"), QSettings.Format.IniFormat)
                for code, title in (("en", "Workbench"), ("zh_CN", "工作台")):
                    if not set_language(code, app=app, settings=preference) or window.workbench.top_title.text() != title:
                        return 1
            if any(not (_resource_directory() / "design" / "Controls" / name).is_file()
                   for name in ("up.svg", "down.svg", "check.svg")):
                return 1
            if window._workspaces:
                return 1
            for route in ("symmetric_cycle", "symmetric_rate", "full_cycling", "full_rate"):
                window.workbench.show_page(route)
                if window.workbench.stack.currentWidget() is not window.workspace_for(route):
                    return 1
            window.workbench.show_page("home")
            battery_dialog = AurbachDialog(window)
            if (
                window.windowTitle() != APP_NAME
                or window.windowIcon().isNull()
                or window.workbench.current_page != "home"
                or classify_import("示例-ACE-1.ndax") is not ImportMethod.AURBACH_CE
                or not callable(read_neware_file)
                or not DEFAULT_TEMPLATE.is_file()
                or not LONG_CE_TEMPLATE.is_file()
                or not CYCLE_PROFILE_TEMPLATE.is_file()
                or window.aurbach_workspace.tabs.count() != 3
                or window.long_cycle_workspace.tabs.count() != 3
                or not battery_dialog.run_button.isEnabled()
            ):
                return 1
            window.workbench.show_page("cycle_profiles")
            if window.long_cycle_workspace.tabs.currentWidget() is not window.long_cycle_workspace.profile_page:
                return 1
            battery_dialog.close()
            window.show_error = lambda message: (_ for _ in ()).throw(TafelError(message))
            quick_help = HelpDialog("quick_start", window)
            about_help = HelpDialog("about", window)
            if (
                "单文件分析" not in quick_help.browser.toPlainText()
                or "Origin" not in quick_help.browser.toPlainText()
                or APP_VERSION not in about_help.browser.toPlainText()
                or quick_help.browser.openExternalLinks()
            ):
                return 1
            quick_help.close()
            about_help.close()
            # The bundled reference fixture spans only -0.07 to 0.07 V.
            window.cathodic_low.setValue(-0.06)
            window.cathodic_high.setValue(-0.03)
            window.anodic_low.setValue(0.03)
            window.anodic_high.setValue(0.06)
            window.load_parsed_data(load_chi_file(_resource_directory() / "samples" / "synthetic_chi_case1.txt"))
            window.calculate()
            result = window.current_result
            if result is None or not math.isclose(result.j0_ma_cm2, 0.7293781070910785, rel_tol=1e-8):
                return 1
            window.area_input.setValue(2.26)
            if window.current_result is not None:
                return 1
            with tempfile.TemporaryDirectory() as directory:
                export_path = Path(directory) / "plot_data.xlsx"
                row_count = export_plot_data_xlsx(export_path, window.data, window.area_input.value(), (-0.06, 0.06))
                workbook = load_workbook(export_path, data_only=True)
                data_sheet = workbook["绘图数据"]
                rows = list(data_sheet.iter_rows(values_only=True))
                workbook.close()
                expected_potentials, expected_log_j = select_plot_data(window.data, 2.26, (-0.06, 0.06))
                if row_count != 13 or rows[0] != ("Potential (V)", "log10[j/(mA cm^-2)]"):
                    return 1
                if not all(isinstance(value, (int, float)) for row in rows[1:] for value in row):
                    return 1
                if not all(
                    math.isclose(row[0], float(potential), rel_tol=0.0, abs_tol=1e-14)
                    and math.isclose(row[1], float(log_value), rel_tol=0.0, abs_tol=1e-14)
                    for row, potential, log_value in zip(rows[1:], expected_potentials, expected_log_j, strict=True)
                ):
                    return 1
                publication_settings = PublicationFigureSettings(width_in=3.0, height_in=2.5, dpi=120)
                publication_series = PublicationSeries(
                    "synthetic", window.data.potentials_v,
                    calculate_log_current_density(window.data, 1.13), result,
                )
                publication_figure = create_single_tafel_figure(publication_series, publication_settings)
                for image_format in SUPPORTED_FIGURE_FORMATS:
                    publication_path = export_figure_atomic(
                        publication_figure, Path(directory) / f"publication_{image_format}", image_format, 120,
                    )
                    if not publication_path.is_file() or publication_path.stat().st_size <= 0:
                        return 1
                cathodic_only = Path(directory) / "cathodic_only.csv"
                cathodic_only.write_text(
                    "Potential/V,Current/A\n-0.06,-1e-3\n-0.05,-1e-3\n-0.04,-1e-3\n",
                    encoding="utf-8",
                )
                batch_rows = create_batch_rows(
                    [
                        _resource_directory() / "samples" / "synthetic_chi_case1.txt",
                        _resource_directory() / "samples" / "synthetic_chi_case1.txt",
                        cathodic_only,
                        Path(directory) / "missing.txt",
                    ],
                    1.13,
                    (-0.06, -0.03),
                    (0.03, 0.06),
                )
                batch_rows[1].area_cm2 = 2.26
                for batch_row in batch_rows:
                    analyse_batch_row(batch_row)
                if [batch_row.status for batch_row in batch_rows] != ["成功", "成功", "拟合失败", "导入失败"]:
                    return 1
                if not math.isclose(batch_rows[1].result.j0_ma_cm2, batch_rows[0].result.j0_ma_cm2 / 2, rel_tol=1e-8):
                    return 1
                from tafel_trend import TrendAnalysisDialog, TrendSettings, analyse_trend, default_trend_inputs, export_trend_png, export_trend_xlsx, make_trend_records
                trend_inputs = default_trend_inputs(batch_rows)
                trend_analysis = analyse_trend(trend_inputs, TrendSettings())
                if len(trend_analysis.summaries) != 2 or len(trend_analysis.included) != 2:
                    return 1
                trend_dialog = TrendAnalysisDialog(make_trend_records(batch_rows))
                trend_dialog.update_analysis()
                if trend_dialog.analysis is None or not trend_dialog.export_button.isEnabled():
                    return 1
                trend_dialog.canvas.draw()
                trend_xlsx = export_trend_xlsx(Path(directory) / "trend.xlsx", trend_inputs, trend_analysis, trend_analysis.summaries[0].key)
                trend_png = export_trend_png(Path(directory) / "trend.png", trend_dialog.figure)
                if not trend_xlsx.is_file() or not trend_png.is_file() or trend_png.stat().st_size <= 0:
                    return 1
                trend_dialog.close()
                batch_path = Path(directory) / "batch.xlsx"
                export_batch_results_xlsx(batch_path, batch_rows, (-0.04, 0.04))
                batch_book = load_workbook(batch_path, data_only=True)
                summary = batch_book["汇总"]
                batch_headers = [cell.value for cell in summary[1]]
                first_sheet = summary.cell(2, batch_headers.index("Plot sheet") + 1).value
                first_batch_plot = list(batch_book[first_sheet].iter_rows(values_only=True))
                batch_book.close()
                if (
                    summary.max_row != 5
                    or first_batch_plot[0] != ("Potential (V)", "log10[j/(mA cm^-2)]")
                    or not isinstance(first_batch_plot[1][1], (int, float))
                ):
                    return 1
                import_folder = Path(directory) / "import_folder"
                import_folder.mkdir()
                import_file = import_folder / "only.TXT"
                import_file.write_bytes((_resource_directory() / "samples" / "synthetic_chi_case1.txt").read_bytes())
                import_discovery = discover_import_paths([import_folder])
                if len(import_discovery.files) != 1 or not import_discovery.routes_to_batch:
                    return 1
                routing_window = TafelMainWindow()
                routing_window.import_paths([import_folder])
                if routing_window.data is not None or routing_window.batch_dialog is None or len(routing_window.batch_dialog.rows) != 1:
                    return 1
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(import_folder))])
                drag_event = QDragEnterEvent(QPoint(1, 1), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
                routing_window.dragEnterEvent(drag_event)
                if not drag_event.isAccepted():
                    return 1
                drop_event = QDropEvent(QPointF(1, 1), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
                routing_window.dropEvent(drop_event)
                if len(routing_window.batch_dialog.rows) != 1:
                    return 1
                routing_window.batch_dialog.close()
                routing_window.close()
            window.canvas.draw()
            window.close()
            del app
            return 0
        except Exception:
            diagnostic_path = os.environ.get("TAFEL_SELF_TEST_TRACE")
            if diagnostic_path:
                try:
                    Path(diagnostic_path).write_text(traceback.format_exc(), encoding="utf-8")
                except OSError:
                    pass
            return 1
    app = QApplication(sys.argv)
    initialize_language(app)
    app.setApplicationDisplayName(APP_NAME)
    app.setWindowIcon(_app_icon())
    window = TafelMainWindow()
    from desktop_host import Desktop, check_desktop
    if args.check_desktop:
        return check_desktop(app, window)
    Desktop(window, classic=args.classic or args.classic_event).home()
    if args.classic_event:
        import json
        from PyQt6.QtCore import QTimer
        from desktop_host import dispatch
        from workspace_origin import read_pipe
        event = json.loads(read_pipe())
        if event.get("action") != "classic":
            QTimer.singleShot(0, lambda: dispatch(window, event))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
