"""Qt workspace for comparing long-cycle Li|Cu coulombic efficiency."""

from __future__ import annotations

from i18n import tr
from origin_output import choose_origin_output

from dataclasses import dataclass
from functools import partial
import os
from pathlib import Path
import re

from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from PyQt6.QtCore import QSettings, QTimer, QThread, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QHeaderView, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from cycle_profiles import electrode_area_cm2, read_profiles, select_export_profiles
from cycle_profiles_gui import CycleProfilesPage
from cycle_profiles_origin import export_cycle_profiles
from long_cycle_ce import CEError, CESample, RAW_CYCLING_SUFFIXES, formal_cycles, read_sample
from long_cycle_ce_origin import CEPlotSeries, ce_plot_color, export_ce_origin
from long_cycle_ce_ranges import RangeSuggestion, ce_drawing_order, suggest_range
from tafel_canvas import TafelFigureCanvas
from tafel_ui import style_button


def _file_filter() -> str:
    return tr("长循环 CE 数据 (*.ndax *.xlsx *.csv *.cex);;所有文件 (*)",
              "Long-cycle CE data (*.ndax *.xlsx *.csv *.cex);;All files (*)")
_MARKERS = ("o", "o", "o", "s", "^", "D")


def _color_key(name: str) -> str:
    return " ".join(name.split()).casefold().encode("utf-8").hex()


@dataclass
class SampleView:
    data: CESample
    name: str
    mode: str = "auto"
    manual_activation: int = 0
    diameter: float = 12.0
    manual_cutoff: int | None = None
    manual_first: int = 1
    profile_mode: str = "auto"
    profile_cycles: str = ""

    @property
    def activation(self) -> int | None:
        if self.mode == "auto":
            return self.data.activation_count
        return self.manual_activation if self.mode == "manual" else 0

    @property
    def activation_basis(self) -> str:
        return {
            "auto": self.data.activation_reason,
            "none": tr('人工确认无活化', 'No activation, confirmed manually'),
            "manual": tr('用户指定活化圈数', 'Activation cycle count set by user'),
        }[self.mode]

    def cycles(self):
        n = self.activation
        return formal_cycles(self.data, n) if n is not None else ()

    def densities(self) -> tuple[float | None, float | None]:
        area = electrode_area_cm2(self.diameter)
        current, capacity = self.data.current_ma, self.data.target_capacity_mah
        return (current / area if current is not None else None,
                capacity / area if capacity is not None else None)


class CEJob(QThread):
    parsed = pyqtSignal(object)
    parse_failed = pyqtSignal(str, str)
    exported = pyqtSignal(str, str)
    export_failed = pyqtSignal(str)
    profile_done = pyqtSignal(object)
    profile_failed = pyqtSignal(str)

    def __init__(self, parent, *, paths=(), export=None, profile_task=None, overwrite=False, expand_y=False) -> None:
        super().__init__(parent)
        self.paths = paths
        self.export = export
        self.profile_task = profile_task
        self.overwrite = overwrite
        self.expand_y = expand_y

    def run(self) -> None:
        if self.profile_task is not None:
            try:
                self.profile_done.emit(self.profile_task())
            except Exception as exc:
                self.profile_failed.emit(str(exc))
            return
        if self.export is not None:
            destination, series, template, limits = self.export
            try:
                project, preview = export_ce_origin(destination, series, template=template, limits=limits,
                                                    overwrite=self.overwrite, expand_y=self.expand_y)
                self.exported.emit(str(project), str(preview))
            except Exception as exc:
                self.export_failed.emit(str(exc))
            return
        for path in self.paths:
            try:
                self.parsed.emit(read_sample(path))
            except Exception as exc:
                self.parse_failed.emit(str(path), str(exc))


class LongCycleCEWorkspace(QWidget):
    file_state_changed = pyqtSignal(str, str, object)
    primary_action_changed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.samples: list[SampleView] = []
        self.worker: CEJob | None = None
        self._export_sources: tuple[Path, ...] = ()
        self._errors: list[str] = []
        self._preview_path: Path | None = None
        self._ce_origin_paths = {}
        self._profile_origin_paths = {}
        self._preview_options = None
        self._shown_suggestions: list[RangeSuggestion] = []
        self._sample_styles = QSettings("TafelAnalyzer", "LongCycleCE")
        self._sample_styles.beginGroup("SampleStyles")
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.add_button = QPushButton(tr('导入样品…', 'Import samples…'))
        self.add_button.clicked.connect(self.choose_sources)
        self.remove_button = QPushButton(tr('移出对比', 'Remove from comparison'))
        self.remove_button.clicked.connect(self._remove_selected)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        review = QWidget()
        page = QVBoxLayout(review)
        page.setContentsMargins(8, 8, 8, 6)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([tr('样品', 'Sample'), tr('活化', 'Activation'), tr('有效 / 正式', 'Valid / formal'), tr('下降起点', 'Decline onset'), tr('建议末圈', 'Suggested endpoint'), tr('采用末圈', 'Selected endpoint')])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMaximumHeight(145)
        self.table.currentCellChanged.connect(self._table_selection_changed)
        self.table.hide()

        tools = QHBoxLayout()
        self.range_label = QLabel(tr("循环范围", "Cycle range"))
        tools.addWidget(self.range_label)
        self.view_mode = QComboBox()
        for text, key in ((tr("全部正式圈", "All formal cycles"), "all"),
                          (tr("自动识别衰减", "Auto-detect decline"), "auto"),
                          (tr("手动范围", "Manual range"), "manual")):
            self.view_mode.addItem(text, key)
        self.view_mode.currentIndexChanged.connect(self._refresh_records)
        tools.addWidget(self.view_mode)
        self.expand_y = QCheckBox(tr('完整纵轴', 'Full Y range'))
        self.expand_y.setChecked(True)
        self.expand_y.toggled.connect(self._draw)
        tools.addWidget(self.expand_y)
        tools.addStretch(1)
        self.table_toggle = QPushButton(tr("样品表", "Sample table"))
        self.table_toggle.setCheckable(True)
        self.table_toggle.toggled.connect(self.table.setVisible)
        tools.addWidget(self.table_toggle)
        self.inspector_toggle = QPushButton(tr("收起样品设置", "Hide sample settings"))
        self.inspector_toggle.setCheckable(True)
        self.inspector_toggle.setChecked(True)
        self.inspector_toggle.toggled.connect(self._toggle_inspector)
        tools.addWidget(self.inspector_toggle)
        page.addLayout(tools)

        self.best = QComboBox()
        self.best.setProperty("userDataCombo", True)
        self.best.setToolTip(tr('用于建议论文选段末圈。散点按各样品的持续下降起点叠放。', 'Used to suggest the figure endpoint. Samples are layered by sustained decline onset.'))
        self.best.addItem(tr('暂未指定', 'Not selected'), "")
        self.best.currentIndexChanged.connect(self._refresh_records)
        self.best.setMaximumWidth(200)
        content = QHBoxLayout()
        self.figure = Figure()
        self.figure.subplots_adjust(left=.15, right=.98, top=.96, bottom=.19)
        self.canvas = TafelFigureCanvas(self.figure)
        self.axes = self.figure.add_subplot(111)
        content.addWidget(self.canvas, 1)
        self.controls = QWidget()
        self.controls.setObjectName("sampleInspector")
        self.controls.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.controls.setMinimumWidth(210)
        self.controls.setMaximumWidth(298)
        side = QVBoxLayout(self.controls)
        side.setContentsMargins(10, 10, 10, 10)
        side.setSpacing(8)
        side.addWidget(QLabel(tr("样品", "Sample")))
        self.sample_selector = QComboBox()
        self.sample_selector.setProperty("userDataCombo", True)
        self.sample_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.sample_selector.setMinimumContentsLength(12)
        self.sample_selector.currentIndexChanged.connect(self._sample_selector_changed)
        side.addWidget(self.sample_selector)
        sample_actions = QHBoxLayout()
        sample_actions.setContentsMargins(0, 0, 0, 0)
        sample_actions.setSpacing(6)
        sample_actions.addWidget(self.add_button, 1)
        sample_actions.addWidget(self.remove_button, 1)
        side.addLayout(sample_actions)
        side.addWidget(QLabel(tr("最佳样品（选段）", "Best sample (range)")))
        side.addWidget(self.best)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.editingFinished.connect(self._edit_name)
        form.addRow(tr('样品名', 'Sample name'), self.name)
        self.activation_mode = QComboBox()
        for label, value in ((tr('自动识别', 'Automatic'), "auto"), (tr('无活化', 'No activation'), "none"), (tr('手填圈数', 'Enter cycle count'), "manual")):
            self.activation_mode.addItem(label, value)
        self.activation_mode.currentIndexChanged.connect(self._edit_selection)
        form.addRow(tr('活化', 'Activation'), self.activation_mode)
        self.activation_spins = QSpinBox()
        self.activation_spins.setRange(1, 50000)
        self.activation_spins.valueChanged.connect(self._edit_selection)
        form.addRow(tr('活化圈数', 'Activation cycles'), self.activation_spins)
        self.diameter = QLineEdit()
        self.diameter.editingFinished.connect(self._edit_diameter)
        form.addRow(tr('直径 (mm)', 'Diameter (mm)'), self.diameter)
        self.first_cycle = QSpinBox()
        self.first_cycle.setRange(1, 99999999)
        self.first_cycle.setKeyboardTracking(False)
        self.first_cycle.valueChanged.connect(self._edit_cutoff)
        self.first_cycle_label = QLabel(tr("起始圈", "Start cycle"))
        form.addRow(self.first_cycle_label, self.first_cycle)
        self.cutoff = QSpinBox()
        self.cutoff.setRange(0, 99999999)
        self.cutoff.setSpecialValueText(tr("末个正式圈", "Last formal cycle"))
        self.cutoff.setKeyboardTracking(False)
        self.cutoff.valueChanged.connect(self._edit_cutoff)
        self.cutoff_label = QLabel(tr("末圈", "End cycle"))
        form.addRow(self.cutoff_label, self.cutoff)
        side.addLayout(form)
        self.note = QLabel()
        self.note.setWordWrap(True)
        side.addWidget(self.note)
        instructions = QPushButton(tr('识别与工步详情', 'Identification and step details'))
        instructions.clicked.connect(self._show_details)
        side.addWidget(instructions)
        side.addStretch(1)
        self.inspector_scroll = QScrollArea()
        self.inspector_scroll.setWidgetResizable(True)
        self.inspector_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inspector_scroll.setMinimumWidth(210)
        self.inspector_scroll.setMaximumWidth(302)
        self.inspector_scroll.setWidget(self.controls)
        content.addWidget(self.inspector_scroll)
        page.addLayout(content, 1)
        page.addWidget(self.table)
        self.message = QLabel(tr('导入 Neware NDAX，或导入蓝电导出的循环汇总表。', 'Import Neware NDAX or a LAND-exported cycle summary.'))
        self.message.setWordWrap(True)
        self.message.setObjectName("statusCard")
        page.addWidget(self.message)
        self.tabs.addTab(review, tr('长循环 CE', 'Long-cycle CE'))

        output_page = QWidget()
        self.output_page = output_page
        out = QVBoxLayout(output_page)
        out.setContentsMargins(12, 12, 12, 12)
        hint = QLabel(tr('同一项目包含选段论文图、全程对照图和逐圈审计表，并导出论文图 PNG。', 'The project contains selected-range and full-cycle plots with a cycle audit table, plus a PNG.'))
        hint.setWordWrap(True)
        out.addWidget(hint)
        self.template_action = QPushButton(tr('选择自定义 Origin 模板…', 'Choose custom Origin template…'))
        self.template_action.clicked.connect(self._choose_template)
        self.template_action.setCheckable(False)
        out.addWidget(self.template_action, 0, Qt.AlignmentFlag.AlignLeft)
        self.template_path = QLineEdit()
        self.template_path.setPlaceholderText(tr('留空使用论文 CE 模板', 'Leave blank for the thesis CE template'))
        out.addWidget(self.template_path)
        self.export_button = QPushButton(tr('导出 Origin 与 PNG…', 'Export Origin and PNG…'))
        style_button(self.export_button, "primary")
        self.export_button.clicked.connect(self._start_export)
        out.addWidget(self.export_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.export_button.hide()
        self.preview_button = QPushButton(tr('打开 PNG 预览', 'Open PNG preview'))
        self.preview_button.clicked.connect(self._open_preview)
        self.preview_button.setEnabled(False)
        out.addWidget(self.preview_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.export_status = QTextEdit()
        self.export_status.setReadOnly(True)
        self.export_status.setMaximumHeight(125)
        out.addWidget(self.export_status)
        out.addStretch(1)
        self.tabs.addTab(output_page, tr('导出', 'Export'))
        self.profile_page = CycleProfilesPage(self)
        self._attempted_browser = None
        self.browser_timer = QTimer(self)
        self.browser_timer.setSingleShot(True)
        self.browser_timer.timeout.connect(self._auto_browse)
        self.profile_page.browser_changed.connect(lambda: self.browser_timer.start(0))
        self.view_mode.currentIndexChanged.connect(lambda: self.browser_timer.start(0))
        self.tabs.currentChanged.connect(lambda: self.browser_timer.start(0))
        self.profile_page.preview_requested.connect(self._start_cycle_profiles)
        self.profile_page.export_requested.connect(self._export_cycle_profiles)
        self.profile_page.diameter_changed.connect(self._show_row)
        self.profile_page.sample_changed.connect(self._profile_sample_changed)
        self.profile_page.primary_action_changed.connect(self.primary_action_changed)
        self.profile_page.import_requested.connect(self.choose_sources)
        self.tabs.insertTab(1, self.profile_page, tr("逐圈充放电", "Cycle profiles"))
        self.tabs.currentChanged.connect(lambda _index: self.primary_action_changed.emit())
        self._refresh_records()

    def _toggle_inspector(self, visible: bool) -> None:
        self.inspector_scroll.setVisible(visible and bool(self.samples))
        self.inspector_toggle.setText(
            tr("收起样品设置", "Hide sample settings") if visible
            else tr("展开样品设置", "Show sample settings")
        )

    def get_primary_action(self) -> QPushButton | None:
        if not self.samples:
            return self.add_button
        if self.tabs.currentWidget() is self.profile_page:
            sample = self.profile_page._sample()
            if sample is None or sample.data.source.suffix.lower() not in RAW_CYCLING_SUFFIXES:
                return self.add_button
            return self.profile_page.export if self.profile_page.browser_result is not None else self.profile_page.generate
        return self.export_button

    def _sample_selector_changed(self, index: int) -> None:
        if 0 <= index < len(self.samples) and index != self.table.currentRow():
            self.table.selectRow(index)

    def _table_selection_changed(self, *_args) -> None:
        self._show_row()
        sample = self._row()
        if sample is not None:
            self.profile_page.select_source(str(sample.data.source))

    def _profile_sample_changed(self, source: str) -> None:
        row = next((i for i, sample in enumerate(self.samples) if str(sample.data.source) == source), -1)
        if row >= 0 and row != self.table.currentRow():
            self.table.selectRow(row)

    def _row(self) -> SampleView | None:
        row = self.table.currentRow()
        return self.samples[row] if 0 <= row < len(self.samples) else None

    def choose_sources(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr('导入半电池长循环 CE', 'Import half-cell long-cycle CE'), "", _file_filter())
        if paths:
            self.load_paths(paths)

    def load_paths(self, paths) -> None:
        if self.worker is not None:
            self.message.setText(tr('当前操作正在处理。', 'An operation is already running.'))
            return
        paths = tuple(paths)
        loaded = {row.data.source for row in self.samples}
        request = []
        for p in paths:
            path = Path(p).resolve()
            if path not in loaded:
                request.append(path)
                loaded.add(path)
        if not request:
            if paths:
                selected = Path(paths[0]).resolve()
                row = next((i for i, sample in enumerate(self.samples) if sample.data.source == selected), -1)
                if row >= 0:
                    self.table.selectRow(row)
                self.message.setText(tr('所选样品已在当前对比中。', 'The selected samples are already in the comparison.'))
            return
        self._errors.clear()
        if self.tabs.currentWidget() is not self.profile_page:
            self.tabs.setCurrentIndex(0)
        self.message.setText(tr("正在读取 {count} 份数据…", "Reading {count} file(s)…").format(count=len(request)))
        for path in request:
            self.file_state_changed.emit(str(path), "读取中", ())
        worker = CEJob(self, paths=tuple(request))
        worker.parsed.connect(self._loaded)
        worker.parse_failed.connect(self._load_error)
        self._start_worker(worker)

    def _loaded(self, data: CESample) -> None:
        name = re.split(r"_\d{1,3}(?:\.\d{1,3}){3}[-_]", data.source.stem, maxsplit=1)[0]
        self.samples.append(SampleView(data, name or data.source.stem))
        self.file_state_changed.emit(str(data.source), "待确认活化" if data.activation_count is None else "已读取", ())

    def _load_error(self, path: str, reason: str) -> None:
        self._errors.append(f"{Path(path).name}｜{reason}")
        self.file_state_changed.emit(path, "读取失败", ())

    def _start_worker(self, worker: CEJob) -> None:
        self.worker = worker
        self._set_busy(True)
        worker.finished.connect(self._finished)
        worker.start()

    def _set_busy(self, busy: bool) -> None:
        for widget in (self.add_button, self.remove_button, self.best, self.controls, self.view_mode, self.expand_y,
                       self.export_button, self.template_path, self.template_action, self.profile_page):
            widget.setEnabled(not busy)
        self.primary_action_changed.emit()

    def _finished(self) -> None:
        worker, self.worker = self.worker, None
        if worker is None:
            return
        self._set_busy(False)
        self._refresh_best()
        self._refresh_records()
        self.browser_timer.start(0)
        if worker.paths:
            message = tr("当前 {count} 组样品。", "{count} sample(s) loaded.").format(count=len(self.samples))
            if self._errors:
                message += "\n" + "\n".join(self._errors)
            self.message.setText(message)
        worker.deleteLater()

    def _refresh_best(self) -> None:
        previous = self.best.currentData() or ""
        self.best.blockSignals(True)
        try:
            self.best.clear()
            self.best.addItem(tr('暂未指定', 'Not selected'), "")
            for sample in self.samples:
                self.best.addItem(sample.name, str(sample.data.source))
            self.best.setCurrentIndex(max(0, self.best.findData(previous)))
        finally:
            self.best.blockSignals(False)

    def _range_for(self, sample: SampleView) -> RangeSuggestion:
        return suggest_range(sample.cycles(), best=self.best.currentData() == str(sample.data.source))

    def _bounds(self, sample, cycles, suggestion=None):
        if not cycles:
            return 1, 0
        mode = self.view_mode.currentData()
        if mode == "manual":
            return sample.manual_first, sample.manual_cutoff or cycles[-1][0]
        if mode == "auto":
            return 1, (suggestion or self._range_for(sample)).cutoff
        return 1, cycles[-1][0]

    def _refresh_records(self) -> None:
        row = self.table.currentRow()
        self.add_button.setVisible(bool(self.samples))
        self.table_toggle.setVisible(bool(self.samples))
        self.table.setVisible(bool(self.samples) and self.table_toggle.isChecked())
        self.inspector_toggle.setVisible(bool(self.samples))
        self.inspector_scroll.setVisible(bool(self.samples) and self.inspector_toggle.isChecked())
        self.table.blockSignals(True)
        self.sample_selector.blockSignals(True)
        self.table.setRowCount(len(self.samples))
        self.sample_selector.clear()
        self._shown_suggestions = []
        for index, sample in enumerate(self.samples):
            self.sample_selector.addItem(sample.name, str(sample.data.source))
            cycles = sample.cycles()
            suggestion = self._range_for(sample)
            self._shown_suggestions.append(suggestion)
            values = [
                sample.name, tr('待确认', 'Needs confirmation') if sample.activation is None else str(sample.activation),
                f"{sum(c.ce_percent is not None for _, c in cycles)} / {len(cycles)}" if cycles else "—",
                str(suggestion.onset or "—"), str(suggestion.cutoff or "—"),
                str(self._bounds(sample, cycles, suggestion)[1] or "—"),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(str(sample.data.source) if column == 0 else
                                sample.activation_basis if column == 1 else suggestion.reason if column >= 3 else value)
                self.table.setItem(index, column, item)
        if self.samples:
            selected = min(max(row, 0), len(self.samples) - 1)
            self.table.selectRow(selected)
            self.sample_selector.setCurrentIndex(selected)
        self.table.blockSignals(False)
        self.sample_selector.blockSignals(False)
        self._show_row()
        self.profile_page.set_samples(self.samples)
        self.browser_timer.start(0)
        sample = self._row()
        if sample is not None:
            self.profile_page.select_source(str(sample.data.source))
        self._draw()
        self.primary_action_changed.emit()

    def _show_row(self) -> None:
        sample = self._row()
        ready = sample is not None and self.worker is None
        self.remove_button.setEnabled(ready)
        self.controls.setEnabled(self.worker is None)
        self.sample_selector.setEnabled(ready)
        self.name.setEnabled(ready)
        self.activation_mode.setEnabled(ready)
        self.diameter.setEnabled(ready)
        manual = self.view_mode.currentData() == "manual"
        for control in (self.first_cycle, self.cutoff, self.first_cycle_label, self.cutoff_label):
            control.setVisible(manual)
        if sample is None:
            self.note.clear()
            self.activation_spins.setEnabled(False)
            self.first_cycle.setEnabled(False)
            self.cutoff.setEnabled(False)
            self.primary_action_changed.emit()
            return
        self.sample_selector.blockSignals(True)
        self.sample_selector.setCurrentIndex(self.table.currentRow())
        self.sample_selector.blockSignals(False)
        controls = (self.activation_mode, self.activation_spins, self.first_cycle, self.cutoff)
        for control in controls:
            control.blockSignals(True)
        try:
            self.name.setText(sample.name)
            self.name.setToolTip(str(sample.data.source))
            self.diameter.setText(f"{sample.diameter:g}")
            self.activation_mode.setCurrentIndex(self.activation_mode.findData(sample.mode))
            complete = sum(c.ce_percent is not None for c in sample.data.cycles)
            self.activation_spins.setMaximum(max(1, complete - 1))
            self.activation_spins.setValue(max(1, sample.manual_activation or sample.data.activation_count or 1))
            self.activation_spins.setEnabled(ready and sample.mode == "manual")
            cycles = sample.cycles()
            self.first_cycle.setMaximum(cycles[-1][0] if cycles else 1)
            self.first_cycle.setValue(sample.manual_first)
            self.first_cycle.setEnabled(ready and bool(cycles))
            self.cutoff.setMaximum(cycles[-1][0] if cycles else 0)
            self.cutoff.setValue(sample.manual_cutoff or 0)
            self.cutoff.setEnabled(ready and bool(cycles))
        finally:
            for control in controls:
                control.blockSignals(False)
        i = self.table.currentRow()
        suggestion = self._shown_suggestions[i] if 0 <= i < len(self._shown_suggestions) else self._range_for(sample)
        self._set_selected_summary(sample, suggestion)

    def _set_selected_summary(self, sample: SampleView, suggestion: RangeSuggestion) -> None:
        j, q = sample.densities()
        conditions = tr("条件 {current:.3g} mA/cm²", "Conditions {current:.3g} mA/cm²").format(current=j) if j is not None else tr('条件待核对', 'Conditions need confirmation')
        if q is not None:
            conditions += f" · {q:.3g} mAh/cm²"
        first, end = self._bounds(sample, sample.cycles(), suggestion)
        range_text = tr("展示正式圈 {first}–{end}", "Showing formal cycles {first}–{end}").format(first=first, end=end)
        if end < first:
            range_text = tr("当前范围没有正式圈。", "No formal cycles in the current range.")
        if self.view_mode.currentData() == "auto" and end >= first:
            range_text += f"\n{suggestion.reason}"
        self.note.setText(f"{conditions}\n{sample.activation_basis}\n{range_text}")
        self.note.setToolTip(self.note.text())

    def retranslate_language(self) -> None:
        self.range_label.setText(tr("循环范围", "Cycle range"))
        for i, text in enumerate((tr("全部正式圈", "All formal cycles"), tr("自动识别衰减", "Auto-detect decline"),
                                  tr("手动范围", "Manual range"))):
            self.view_mode.setItemText(i, text)
        self.first_cycle_label.setText(tr("起始圈", "Start cycle"))
        self.cutoff_label.setText(tr("末圈", "End cycle"))
        self.cutoff.setSpecialValueText(tr("末个正式圈", "Last formal cycle"))
        self._toggle_inspector(self.inspector_toggle.isChecked())
        if self.best.count():
            self.best.setItemText(0, tr("暂未指定", "Not selected"))
        self._shown_suggestions = [self._range_for(sample) for sample in self.samples]
        for row, (sample, suggestion) in enumerate(zip(self.samples, self._shown_suggestions)):
            activation = self.table.item(row, 1)
            if activation is not None:
                if sample.activation is None:
                    activation.setText(tr("待确认", "Needs confirmation"))
                activation.setToolTip(sample.activation_basis)
            for column in (3, 4, 5):
                item = self.table.item(row, column)
                if item is not None:
                    item.setToolTip(suggestion.reason)
        sample = self._row()
        row = self.table.currentRow()
        if sample is not None and 0 <= row < len(self._shown_suggestions):
            self._set_selected_summary(sample, self._shown_suggestions[row])
        limits = self.axes.get_xlim(), self.axes.get_ylim()
        self._draw()
        self.axes.set_xlim(limits[0])
        self.axes.set_ylim(limits[1])
        self.primary_action_changed.emit()

    def _edit_name(self) -> None:
        sample = self._row()
        if sample is not None and self.name.text().strip():
            name = self.name.text().strip()
            old_style = self._sample_styles.value(_color_key(sample.name), -1, type=int)
            if old_style >= 0 and not self._sample_styles.contains(_color_key(name)):
                self._style_for(name, previous_style=old_style)
            sample.name = name
            self._refresh_best()
            self._refresh_records()

    def _edit_selection(self) -> None:
        sample = self._row()
        if sample is not None:
            new_mode = self.activation_mode.currentData()
            new_count = self.activation_spins.value()
            if new_mode == "manual":
                try:
                    formal = formal_cycles(sample.data, new_count)
                    if not any(c.ce_percent is not None for _, c in formal):
                        raise CEError(tr('活化后须至少保留一个有效正式循环。', 'At least one valid formal cycle must remain after activation.'))
                except CEError as exc:
                    self.message.setText(str(exc))
                    self._show_row()
                    return
            sample.mode, sample.manual_activation = new_mode, new_count
            sample.manual_cutoff = None
            sample.manual_first = 1
            self._refresh_records()
            self.file_state_changed.emit(str(sample.data.source), "待确认活化" if sample.activation is None else "已确认活化", ())

    def _edit_diameter(self) -> None:
        sample = self._row()
        if sample is None:
            return
        try:
            value = float(self.diameter.text())
            electrode_area_cm2(value)
        except ValueError:
            self.message.setText(tr('极片直径须为正数（mm）。', 'Electrode diameter must be a positive number in mm.'))
        else:
            sample.diameter = value
            self.profile_page.set_samples(self.samples)
        self._show_row()

    def _edit_cutoff(self) -> None:
        sample = self._row()
        if sample is not None:
            sample.manual_first = self.first_cycle.value()
            sample.manual_cutoff = self.cutoff.value() or None
            self._refresh_records()

    def _remove_selected(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self.samples) and self.worker is None:
            self.samples.pop(row)
            self._refresh_best()
            self._refresh_records()

    def _show_details(self) -> None:
        sample = self._row()
        if sample is None:
            return
        fig = QDialog(self)
        fig.setWindowTitle(tr('活化工步与逐圈数据核对', 'Activation steps and cycle data'))
        fig.resize(660, 370)
        layout = QVBoxLayout(fig)
        details = QTextEdit()
        details.setReadOnly(True)
        quality = [
            tr("正式第 {number} 圈 · 原循环号 {raw} · {issue}",
               "Formal cycle {number} · instrument cycle {raw} · {issue}").format(
                   number=n, raw=c.instrument_cycle, issue=c.issue)
            for n, c in sample.cycles() if c.issue
        ]
        details.setPlainText("\n".join([
            str(sample.data.source), sample.activation_basis, sample.data.program_summary,
            tr("程序计划 {count} 圈", "Programmed cycles: {count}").format(
                count=sample.data.planned_cycles or tr('未提供', 'Not provided')), "",
            *(quality or [tr('没有带质量标记的正式循环。', 'No formal cycles have quality flags.')]),
        ]))
        layout.addWidget(details)
        fig.exec()

    def _style_for(self, name: str, *, previous_style: int | None = None) -> int:
        settings = self._sample_styles
        key = _color_key(name)
        style = settings.value(key, -1, type=int)
        if style >= 0:
            return style
        if previous_style is None:
            previous_style = 1 + max(
                (settings.value(saved, -1, type=int) for saved in settings.childKeys()),
                default=-1,
            )
        settings.setValue(key, previous_style)
        settings.sync()
        return previous_style

    def _draw(self, *_args) -> None:
        self.axes.clear()
        self.axes.set_xlabel(tr("循环圈号", "Cycle number"))
        self.axes.set_ylabel(tr("库仑效率 (%)", "Coulombic efficiency (%)"))
        full_cycles = [sample.cycles() for sample in self.samples]
        onsets = [
            self._shown_suggestions[i].onset if i < len(self._shown_suggestions) else None
            for i in range(len(self.samples))
        ]
        layers = ce_drawing_order(onsets)
        depths = {i: 2 + rank / max(1, len(layers)) for rank, i in enumerate(layers)}
        finite_ce = []
        for i, (sample, cycles) in enumerate(zip(self.samples, full_cycles)):
            suggestion = self._shown_suggestions[i] if i < len(self._shown_suggestions) else None
            first, cutoff = self._bounds(sample, cycles, suggestion)
            points = [(n, cycle.ce_percent) for n, cycle in cycles
                      if first <= n <= cutoff and cycle.ce_percent is not None]
            if points:
                x, y = zip(*points)
                finite_ce.extend(y)
                style = self._style_for(sample.name)
                self.axes.scatter(x, y, s=14, c=ce_plot_color(style),
                                  marker=_MARKERS[style % len(_MARKERS)], label=sample.name, zorder=depths[i])
        if finite_ce:
            chinese_font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "msyh.ttc"
            legend_font = FontProperties(fname=str(chinese_font)) if chinese_font.is_file() else None
            self.axes.legend(loc="best", prop=legend_font)
            if self.view_mode.currentData() != "manual":
                self.axes.set_xlim(left=0)
        else:
            text = (tr("当前范围没有有效循环", "No valid cycles in the current range") if self.samples
                    else tr("导入样品以显示曲线", "Import a sample"))
            self.axes.text(.5, .5, text, transform=self.axes.transAxes, ha="center", va="center")
        if self.expand_y.isChecked() and finite_ce:
            self.axes.set_ylim(min(0.0, min(finite_ce) * 1.04), max(110.0, max(finite_ce) * 1.04))
        else:
            self.axes.set_ylim(0, 110)
            hidden = sum(v < 0 or v > 110 for v in finite_ce)
            if hidden:
                self.axes.text(.98, .04, tr("纵轴范围外有 {n} 个点", "{n} point(s) outside Y range").format(n=hidden), transform=self.axes.transAxes, ha="right")
        self.axes.grid(alpha=.18)
        self.canvas.draw_idle()

    def show_export_settings(self) -> None:
        self.tabs.setCurrentWidget(self.output_page)

    def show_cycle_profiles(self) -> None:
        self.tabs.setCurrentWidget(self.profile_page)

    def _browser_range(self):
        key = self.profile_page.browser_key()
        if key is None:
            return None
        sample = self.profile_page._sample()
        cycles = sample.cycles()
        first, end = self._bounds(sample, cycles)
        return (*key, first, end) if first <= end else None

    def _auto_browse(self):
        if not self.profile_page.isVisible() or self.worker is not None:
            return
        key = self._browser_range()
        if key is None:
            self._attempted_browser = None
            if self.profile_page.browser_key() is not None:
                self.profile_page.clear_browser()
                self.profile_page.message.setText(tr("当前范围没有可浏览的循环。", "No cycles to browse in the current range."))
            return
        if key != self.profile_page.browser_range_key and key != self._attempted_browser:
            self._start_cycle_profiles()

    def _start_cycle_profiles(self):
        if self.worker is not None:
            return
        key = self._browser_range()
        if key is None:
            return
        self._attempted_browser = key
        self.profile_page.clear_browser()
        source, activation, diameter, first, end = key
        worker = self._profile_worker(partial(read_profiles, source, activation_count=activation,
                                               source_revision=self.profile_page._sample().data.source_revision,
                                               diameter_mm=diameter, browse_start=first, browse_end=end))
        def display(result):
            self._attempted_browser = None
            if key == self._browser_range():
                self.profile_page.show_browser(key, result)
        worker.profile_done.connect(display)
        self.profile_page.message.setText(tr("正在读取区间内的逐点曲线…", "Loading curves in the CE range…"))
        self._start_worker(worker)

    def _export_cycle_profiles(self) -> None:
        if self.worker is not None:
            return
        page = self.profile_page
        if page.browser_result is None or page.browser_range_key != self._browser_range():
            self._start_cycle_profiles()
            return
        try:
            _, options = page.request()
            result = select_export_profiles(page.browser_result, cycles=options["cycles"])
        except CEError as exc:
            page.message.setText(str(exc))
            return
        sample_name = page._sample().name
        choice = choose_origin_output(self, tr("导出逐圈充放电曲线", "Export cycle profiles"),
                                      self._profile_origin_paths.get(result.source, "CycleProfiles.opju"))
        if choice is None:
            return
        destination, overwrite = choice
        worker = self._profile_worker(partial(export_cycle_profiles, destination, result, sample_name=sample_name,
                                              limits=page.canvas.plot_limits, overwrite=overwrite))
        worker.profile_done.connect(partial(self._cycle_profiles_exported, result.source))
        self.profile_page.message.setText(tr("正在生成 Origin 工程与 PNG…", "Creating Origin project and PNG…"))
        self._start_worker(worker)

    def _profile_worker(self, task) -> CEJob:
        worker = CEJob(self, profile_task=task)
        worker.profile_failed.connect(self.profile_page.message.setText)
        return worker

    def _cycle_profiles_exported(self, source: Path, paths) -> None:
        self._profile_origin_paths[source] = paths[0]
        self.profile_page.exported(paths)
        self.file_state_changed.emit(str(source), "已导出", paths)

    def _choose_template(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('选择 Origin 模板', 'Choose Origin template'), "", tr('Origin 图模板 (*.otpu)', 'Origin graph templates (*.otpu)'))
        if path:
            self.template_path.setText(path)

    def export_series(self) -> tuple[CEPlotSeries, ...]:
        if not self.samples:
            raise CEError(tr('请先导入样品。', 'Import at least one sample first.'))
        output = []
        for sample in self.samples:
            if sample.activation is None:
                raise CEError(tr("请先确认 {name} 的活化设置。",
                                 "Confirm activation settings for {name}.").format(name=sample.name))
            cycles = sample.cycles()
            suggestion = self._range_for(sample)
            if not cycles:
                raise CEError(tr("{name} 没有可绘制的正式循环。",
                                 "{name} has no formal cycles to plot.").format(name=sample.name))
            first, cutoff = self._bounds(sample, cycles, suggestion)
            if not any(first <= n <= cutoff and c.ce_percent is not None for n, c in cycles):
                raise CEError(tr("{name} 的选段内没有可绘制的有效点。",
                                 "{name} has no valid points in the selected range.").format(name=sample.name))
            j, q = sample.densities()
            output.append(CEPlotSeries(
                name=sample.name, source=sample.data.source, cycles=cycles, cutoff=cutoff,
                cutoff_reason={"all": tr("全部正式圈", "All formal cycles"),
                               "manual": tr("手动范围", "Manual range"),
                               "auto": suggestion.reason}[self.view_mode.currentData()],
                onset=suggestion.onset, activation_count=sample.activation, activation_reason=sample.activation_basis,
                current_density=j, capacity_density=q,
                is_best=self.best.currentData() == str(sample.data.source), source_cycles=sample.data.cycles,
                style_index=self._style_for(sample.name), first_cycle=first,
            ))
        return tuple(output)

    def _start_export(self) -> None:
        if self.worker is not None:
            return
        self.show_export_settings()
        try:
            series = self.export_series()
        except CEError as exc:
            self.export_status.setPlainText(str(exc))
            return
        summary = "\n".join(tr("{name} · {first}–{cutoff} 圈 · {reason}",
                               "{name} · cycles {first}–{cutoff} · {reason}").format(
                                   name=item.name, first=item.first_cycle, cutoff=item.cutoff,
                                   reason=item.cutoff_reason) for item in series)
        if QMessageBox.question(
            self, tr('确认论文图范围', 'Confirm figure ranges'), summary, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        sources = tuple(item.source for item in series)
        choice = choose_origin_output(self, tr('导出半电池循环 CE', 'Export half-cell CE'),
                                      self._ce_origin_paths.get(tuple(sorted(sources)),
                                      tr("半电池循环CE.opju", "Half-cell cycling CE.opju")))
        if choice is None:
            return
        destination, overwrite = choice
        text = self.template_path.text().strip()
        template = Path(text) if text else None
        worker = CEJob(self, export=(destination, series, template, self.canvas.plot_limits),
                       overwrite=overwrite, expand_y=self.expand_y.isChecked())
        self._export_sources = sources
        worker.exported.connect(self._exported)
        worker.export_failed.connect(lambda error: self.export_status.setPlainText(error))
        self.export_status.setPlainText(tr('正在生成 Origin 工程与 PNG…', 'Creating the Origin project and PNG…'))
        self._start_worker(worker)

    def _exported(self, project: str, preview: str) -> None:
        self._ce_origin_paths[tuple(sorted(self._export_sources))] = Path(project)
        self.export_status.setPlainText(f"{project}\n{preview}")
        self._preview_options = self._comparison_options()
        self._preview_path = Path(preview)
        self.preview_button.setEnabled(self._preview_path.is_file())
        for source in self._export_sources:
            self.file_state_changed.emit(str(source), "已导出", (project, preview))

    def _comparison_options(self):
        return (self.template_path.text(), self.best.currentData(), self.view_mode.currentData(), self.expand_y.isChecked(),
                tuple((id(s.data), s.name, s.activation, s.manual_first, s.manual_cutoff, s.diameter)
                      for s in self.samples))

    def current_preview(self):
        return self._preview_path if self._preview_options == self._comparison_options() else None

    def _open_preview(self) -> None:
        if self._preview_path and self._preview_path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._preview_path)))
