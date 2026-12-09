"""Preview representative Li–Cu voltage–capacity cycles for one sample."""
from __future__ import annotations

from pathlib import Path
import re

import numpy as np
from matplotlib.figure import Figure
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from PyQt6.QtCore import QSignalBlocker, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
    QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from cycle_profiles import electrode_area_cm2
from half_cell_overpotential import PLATEAU_WINDOW
from i18n import tr
from long_cycle_ce import CEError, RAW_CYCLING_SUFFIXES
from tafel_canvas import TafelFigureCanvas
from tafel_ui import NoWheelDoubleSpinBox, style_button


class CycleProfilesPage(QWidget):
    preview_requested = pyqtSignal()
    export_requested = pyqtSignal()
    diameter_changed = pyqtSignal()
    sample_changed = pyqtSignal(str)
    primary_action_changed = pyqtSignal()
    import_requested = pyqtSignal()
    browser_changed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._samples = {}
        self._preview_path: Path | None = None
        self.browser_result = None
        self.browser_range_key = None
        self._last_browser_key = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.setSpacing(6)

        tools = QHBoxLayout()
        tools.addStretch(1)
        self.inspector_toggle = QPushButton(tr("收起样品设置", "Hide sample settings"))
        self.inspector_toggle.setCheckable(True)
        self.inspector_toggle.setChecked(True)
        self.inspector_toggle.toggled.connect(self._toggle_inspector)
        tools.addWidget(self.inspector_toggle)
        layout.addLayout(tools)

        content = QHBoxLayout()
        content.setSpacing(10)
        self.figure = Figure()
        self.figure.subplots_adjust(left=.13, right=.97, top=.95, bottom=.16)
        self.axes = self.figure.add_subplot(111)
        self.canvas = TafelFigureCanvas(self.figure)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.views = QTabWidget()
        self.views.addTab(self.canvas, tr("循环曲线", "Cycle curves"))
        result_page = QWidget()
        results = QVBoxLayout(result_page)
        self.overpotential_note = QLabel()
        self.overpotential_note.setWordWrap(True)
        results.addWidget(self.overpotential_note)
        self.overpotential_table = QTableWidget(0, 7)
        self.overpotential_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.overpotential_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.overpotential_table.verticalHeader().hide()
        self.overpotential_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.overpotential_table.cellDoubleClicked.connect(self._show_overpotential_curve)
        results.addWidget(self.overpotential_table, 1)
        self.views.addTab(result_page, tr("过电位", "Overpotentials"))
        self._retranslate_overpotentials()
        content.addWidget(self.views, 1)

        self.inspector = QWidget()
        self.inspector.setObjectName("sampleInspector")
        self.inspector.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.inspector.setMinimumWidth(210)
        self.inspector.setMaximumWidth(380)
        side = QVBoxLayout(self.inspector)
        side.setContentsMargins(10, 10, 10, 10)
        side.setSpacing(8)
        side.addWidget(QLabel(tr("样品", "Sample")))
        self.sample = QComboBox()
        self.sample.setProperty("userDataCombo", True)
        self.sample.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.sample.setMinimumContentsLength(12)
        self.sample.currentIndexChanged.connect(self._sample_changed)
        side.addWidget(self.sample)
        self.import_button = QPushButton(tr("导入样品…", "Import samples…"))
        self.import_button.clicked.connect(self.import_requested)
        side.addWidget(self.import_button)
        settings_toggle = QPushButton(tr("极片与导出设置", "Electrode and export settings"))
        settings_toggle.setCheckable(True)
        side.addWidget(settings_toggle)
        panel = QWidget()
        settings = QVBoxLayout(panel)
        settings.setContentsMargins(0, 0, 0, 0)
        side.addWidget(panel)
        panel.hide()
        settings_toggle.toggled.connect(panel.setVisible)
        settings.addWidget(QLabel(tr("极片直径", "Electrode diameter")))
        self.diameter = NoWheelDoubleSpinBox()
        self.diameter.setDecimals(6)
        self.diameter.setRange(0.000001, 1000)
        self.diameter.setSingleStep(.5)
        self.diameter.setSuffix(" mm")
        self.diameter.setKeyboardTracking(False)
        self.diameter.valueChanged.connect(self._edit_diameter)
        settings.addWidget(self.diameter)
        self.area = QLabel()
        settings.addWidget(self.area)

        settings.addWidget(QLabel(tr("导出选圈", "Export cycle selection")))
        self.cycle_mode = QComboBox()
        self.cycle_mode.addItem(tr("自动选圈", "Automatic"), "auto")
        self.cycle_mode.addItem(tr("手动指定", "Manual"), "manual")
        self.cycle_mode.currentIndexChanged.connect(self._edit_cycles)
        settings.addWidget(self.cycle_mode)
        self.cycles = QLineEdit()
        self.cycles.setPlaceholderText(tr("正式圈号，例如 10, 20, 36", "Formal cycle numbers, e.g. 10, 20, 36"))
        self.cycles.setToolTip(tr("输入去掉活化后重新编号的正式圈号。手动留空时按默认规则绘图。",
                                  "Use cycle numbers after activation. An empty list uses automatic selection."))
        self.cycles.textChanged.connect(self._edit_cycles)
        settings.addWidget(self.cycles)
        self.cycle_hint = QLabel()
        self.cycle_hint.setWordWrap(True)
        settings.addWidget(self.cycle_hint)
        self.jump = QLineEdit()
        self.jump.setPlaceholderText(tr("输入正式圈号，回车查看", "Enter a cycle and press Enter"))
        self.jump.returnPressed.connect(self._jump_cycle)
        side.addWidget(self.jump)
        self.show_all_button = QPushButton(tr("显示全部循环", "Show all cycles"))
        self.show_all_button.clicked.connect(self._show_all_cycles)
        self.show_all_button.setEnabled(False)
        side.addWidget(self.show_all_button)
        self.cycle_table = QTableWidget(0, 4)
        self.cycle_table.setHorizontalHeaderLabels([
            tr("正式圈", "Formal"), tr("仪器圈", "Device"),
            tr("充电", "Charge"), tr("放电", "Discharge"),
        ])
        self.cycle_table.setToolTip(tr("容量单位：mAh cm⁻²。点击行查看单圈。",
                                      "Capacity in mAh cm⁻². Click a row to view one cycle."))
        self.cycle_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.cycle_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.cycle_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.cycle_table.verticalHeader().hide()
        self.cycle_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.cycle_table.currentCellChanged.connect(self._cycle_selected)
        self.cycle_table.setMinimumHeight(150)
        side.addWidget(self.cycle_table, 1)
        self.generate = QPushButton(tr("生成曲线", "Generate profiles"))
        style_button(self.generate, "primary")
        self.generate.clicked.connect(self.preview_requested)
        side.addWidget(self.generate)
        self.generate.hide()
        self.inspector_scroll = QScrollArea()
        self.inspector_scroll.setWidgetResizable(True)
        self.inspector_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inspector_scroll.setMinimumWidth(210)
        self.inspector_scroll.setMaximumWidth(384)
        self.inspector_scroll.setWidget(self.inspector)
        content.addWidget(self.inspector_scroll)
        layout.addLayout(content, 1)

        output = QHBoxLayout()
        self.message = QLabel()
        self.message.setWordWrap(True)
        output.addWidget(self.message, 1)
        self.export = QPushButton(tr("导出 Origin 与 PNG…", "Export Origin and PNG…"))
        self.export.clicked.connect(self.export_requested)
        output.addWidget(self.export)
        self.export.hide()
        self.open_preview = QPushButton(tr("打开 PNG", "Open PNG"))
        self.open_preview.clicked.connect(self._open_png)
        output.addWidget(self.open_preview)
        layout.addLayout(output)
        self.import_button.hide()
        self.inspector_toggle.hide()
        self.inspector_scroll.hide()
        self._load_options()
        self._invalidate()

    def _toggle_inspector(self, visible: bool) -> None:
        self.inspector_scroll.setVisible(visible and bool(self._samples))
        self.inspector_toggle.setText(
            tr("收起样品设置", "Hide sample settings") if visible
            else tr("展开样品设置", "Show sample settings")
        )

    def set_samples(self, samples) -> None:
        previous = self.sample.currentData()
        self._samples = {str(s.data.source): s for s in samples}
        self.import_button.setVisible(bool(self._samples))
        self.inspector_toggle.setVisible(bool(self._samples))
        self.inspector_scroll.setVisible(bool(self._samples) and self.inspector_toggle.isChecked())
        self.sample.blockSignals(True)
        try:
            self.sample.clear()
            for key, sample in self._samples.items():
                self.sample.addItem(sample.name, key)
            self.sample.setCurrentIndex(max(0, self.sample.findData(previous)))
        finally:
            self.sample.blockSignals(False)
        self._load_options()
        if self._selection_key != self._key():
            self._invalidate()
        self._sync_browser_key()

    def select_source(self, source: str) -> None:
        index = self.sample.findData(source)
        if index >= 0 and index != self.sample.currentIndex():
            self.sample.setCurrentIndex(index)

    def _sample(self):
        return self._samples.get(self.sample.currentData())

    def _key(self):
        sample = self._sample()
        if sample is None:
            return None
        cycles = sample.profile_cycles if sample.profile_mode == "manual" else ""
        return sample.data.source, sample.name, sample.activation, sample.diameter, cycles

    def _sample_changed(self) -> None:
        self._load_options()
        self._invalidate()
        self._sync_browser_key()
        source = self.sample.currentData()
        if source:
            self.sample_changed.emit(source)

    def _load_options(self) -> None:
        sample = self._sample()
        eligible = sample is not None and sample.data.source.suffix.lower() in RAW_CYCLING_SUFFIXES
        with QSignalBlocker(self.cycle_mode), QSignalBlocker(self.cycles), QSignalBlocker(self.diameter):
            self.cycle_mode.setCurrentIndex(self.cycle_mode.findData(sample.profile_mode if sample else "auto"))
            self.cycles.setText(sample.profile_cycles if sample else "")
            self.diameter.setValue(sample.diameter if sample else 12.0)
        self.cycle_mode.setEnabled(eligible)
        self.cycles.setEnabled(eligible and sample.profile_mode == "manual")
        self.diameter.setEnabled(sample is not None)
        self.generate.setEnabled(eligible)
        self._show_area()
        self._show_cycle_hint()
        self.primary_action_changed.emit()

    def _show_area(self) -> None:
        sample = self._sample()
        area = f"{electrode_area_cm2(sample.diameter):.5g} cm²" if sample else "—"
        self.area.setText(tr("面积 {area}", "Area {area}").format(area=area))

    def _edit_cycles(self) -> None:
        sample = self._sample()
        if sample is not None:
            sample.profile_mode = self.cycle_mode.currentData()
            sample.profile_cycles = self.cycles.text().strip()
            self.cycles.setEnabled(sample.profile_mode == "manual")
            if self._selection_key != self._key():
                self._invalidate_export()
            self._show_cycle_hint()

    def _show_cycle_hint(self) -> None:
        sample = self._sample()
        if sample is None:
            self.cycle_hint.clear()
        elif sample.data.source.suffix.lower() not in RAW_CYCLING_SUFFIXES:
            self.cycle_hint.setText(tr("此文件只有循环汇总，逐圈曲线需要原始 NDAX 或 CEX。",
                                       "This cycle summary lacks point data. Profiles require an original NDAX or CEX file."))
        elif sample.activation is None:
            self.cycle_hint.setText(tr("请先确认活化圈数。", "Confirm the activation count first."))
        elif sample.profile_mode == "manual" and sample.profile_cycles:
            try:
                numbers = [int(value) for value in re.split(r"[,，;；\s]+", sample.profile_cycles)]
                eligible = {number for number, cycle in sample.cycles()
                            if cycle.ce_percent is not None and cycle.deposition_step is not None
                            and cycle.stripping_step is not None}
                missing = [number for number in numbers if number not in eligible]
                if not numbers or any(number <= 0 for number in numbers) or len(set(numbers)) != len(numbers):
                    raise ValueError
            except ValueError:
                self.cycle_hint.setText(tr("请输入互不重复的正整数圈号。", "Enter distinct positive cycle numbers."))
            else:
                self.cycle_hint.setText(
                    tr("所选圈号缺少完整工步：{cycles}", "Cycles lacking complete steps: {cycles}").format(
                        cycles=", ".join(str(number) for number in missing)) if missing else ""
                )
        else:
            self.cycle_hint.clear()

    def _edit_diameter(self, diameter: float) -> None:
        sample = self._sample()
        if sample is not None and diameter != sample.diameter:
            sample.diameter = diameter
            self._show_area()
            self._invalidate()
            self._sync_browser_key()
            self.diameter_changed.emit()

    def _invalidate(self) -> None:
        self._invalidate_export()
        if self.browser_result is not None and self.browser_range_key and self.browser_range_key[:3] == self.browser_key():
            return
        self._clear_axes()
        self.canvas.draw_idle()
        self.message.setText(
            tr("选定样品后生成曲线。", "Choose a sample and generate profiles.")
            if self._sample() and self._sample().data.source.suffix.lower() in RAW_CYCLING_SUFFIXES else
            tr("逐圈曲线需要含逐点记录的 NDAX 或 CEX。", "Profiles require an NDAX or CEX file with point-by-point records.")
        )

    def _invalidate_export(self) -> None:
        self._selection_key = self._key()
        self._preview_path = None
        self.export.setEnabled(self.browser_result is not None)
        self.open_preview.setEnabled(False)
        self.message.setToolTip("")
        self.primary_action_changed.emit()

    def browser_key(self):
        """Identity of the measured data required by the browsing view."""
        sample = self._sample()
        if sample is None or sample.data.source.suffix.lower() not in RAW_CYCLING_SUFFIXES or sample.activation is None:
            return None
        return sample.data.source, sample.activation, sample.diameter

    def _sync_browser_key(self):
        key = self.browser_key()
        if key != self._last_browser_key:
            self._last_browser_key = key
            self.clear_browser()
            self.browser_changed.emit()

    def clear_browser(self):
        """Discard a stale browsing range without scheduling another read."""
        self.browser_result = None
        self.browser_range_key = None
        self.jump.clear()
        self.export.setEnabled(False)
        with QSignalBlocker(self.cycle_table):
            self.cycle_table.setRowCount(0)
        self.overpotential_table.setRowCount(0)
        self.show_all_button.setEnabled(False)
        self._clear_axes()
        self.canvas.draw_idle()
        self.primary_action_changed.emit()

    def showEvent(self, event):
        super().showEvent(event)
        self.browser_changed.emit()

    def show_browser(self, key, result):
        """Display a range only if it still belongs to the active sample and settings."""
        if not key or key[:3] != self.browser_key():
            return
        self.browser_range_key = key
        self.browser_result = result
        self.export.setEnabled(True)
        with QSignalBlocker(self.cycle_table):
            self.cycle_table.setRowCount(len(result.curves))
            for row, curve in enumerate(result.curves):
                charge = curve.stripping.areal_capacity(result.area_cm2)
                discharge = curve.plating.areal_capacity(result.area_cm2)
                values = (str(curve.cycle_number),
                          str(curve.instrument_cycle) if curve.instrument_cycle is not None else '—',
                          f'{charge[-1]:.4g}' if charge else '—',
                          f'{discharge[-1]:.4g}' if discharge else '—')
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.cycle_table.setItem(row, column, item)
            self.jump.clear()
            self.cycle_table.clearSelection()
            self.cycle_table.setCurrentCell(-1, -1)
        self.show_all_button.setEnabled(bool(result.curves))
        self._fill_overpotentials()
        self._plot_browser(result.curves)
        self.primary_action_changed.emit()

    def _show_all_cycles(self):
        if self.browser_result is None:
            return
        with QSignalBlocker(self.cycle_table):
            self.jump.clear()
            self.cycle_table.clearSelection()
            self.cycle_table.setCurrentCell(-1, -1)
        self._plot_browser(self.browser_result.curves)

    def _jump_cycle(self):
        text = self.jump.text().strip()
        if not text:
            self._show_all_cycles()
            return
        matches = self.cycle_table.findItems(text, Qt.MatchFlag.MatchExactly)
        for item in matches:
            if item.column() == 0:
                self.cycle_table.selectRow(item.row())
                self.cycle_table.scrollToItem(item)
                return
        self.message.setText(tr("当前区间内没有该圈的完整曲线。", "No complete curve for that cycle in this range."))

    def _cycle_selected(self, row, _column, _previous_row, _previous_column):
        if self.browser_result is not None and 0 <= row < len(self.browser_result.curves):
            curve = self.browser_result.curves[row]
            self.jump.setText(str(curve.cycle_number))
            self._plot_browser((curve,))

    def _retranslate_overpotentials(self):
        self.views.setTabText(0, tr("循环曲线", "Cycle curves"))
        self.views.setTabText(1, tr("过电位", "Overpotentials"))
        self.overpotential_note.setText(tr(
            "平台取各工步容量的 50%–75% 电压中位数，保留相对 0 V 的符号。成核为沉积平台与初期谷底的电压差，空白表示无法确认。双击该行查看曲线。",
            "Plateaus use the signed voltage median over 50–75% of branch capacity. Nucleation is the plating plateau minus the early dip. A dash means unresolved. Double-click a row to view its curve."
        ))
        self.overpotential_table.setHorizontalHeaderLabels([
            tr("阶段", "Phase"), tr("圈号", "Cycle"), tr("仪器圈", "Device cycle"),
            tr("沉积 (mV)", "Plating (mV)"), tr("剥离 (mV)", "Stripping (mV)"),
            tr("成核 (mV)", "Nucleation (mV)"), tr("状态", "Status"),
        ])

    def _fill_overpotentials(self):
        rows = getattr(self.browser_result, "overpotentials", ())
        self.overpotential_table.setRowCount(len(rows))
        issues = {"Incomplete cycle": tr("循环不完整", "Incomplete cycle"),
                  "Insufficient plateau samples": tr("平台点不足", "Insufficient plateau samples"),
                  "No resolved early dip": tr("未确认初期谷底", "No resolved early dip")}
        for index, row in enumerate(rows):
            values = (tr("活化", "Activation") if row.activation else tr("正式", "Formal"),
                      row.formal_cycle, row.instrument_cycle, row.plating_mv, row.stripping_mv,
                      row.nucleation_mv, issues.get(row.issue, row.issue))
            for col, value in enumerate(values):
                item = QTableWidgetItem(f"{value:.4g}" if isinstance(value, float) else str(value) if value is not None else "—")
                self.overpotential_table.setItem(index, col, item)

    def _show_overpotential_curve(self, index, _):
        result = self.browser_result
        if result is None:
            return
        row = result.overpotentials[index]
        profiles = result.activation_curves if row.activation else result.curves
        curve = next((item for item in profiles if item.cycle_number == row.formal_cycle), None)
        if curve is None:
            return
        self.views.setCurrentIndex(0)
        self._plot_browser((curve,), measurement=row)
        phase = tr("活化圈", "Activation cycle") if row.activation else tr("正式圈", "Formal cycle")
        self.message.setText(f"{phase} {row.formal_cycle}")

    def _plot_browser(self, curves, *, measurement=None):
        self._clear_axes()
        if not self.browser_result or not curves:
            self.canvas.draw_idle()
            return
        area = self.browser_result.area_cm2
        styles = (("stripping", "#27658b", tr("充电", "Charge")),
                  ("plating", "#c46646", tr("放电", "Discharge")))
        legend = []
        for attribute, color, label in styles:
            lines = []
            for curve in curves:
                branch = getattr(curve, attribute)
                lines.append(np.column_stack((branch.areal_capacity(area), branch.voltage_v)))
            self.axes.add_collection(LineCollection(lines, colors=color, linewidths=1.1,
                                                    alpha=0.45 if len(curves) > 1 else 1.0))
            legend.append(Line2D([], [], color=color, label=label))
        if measurement is not None:
            curve = curves[0]
            for branch, value, color in ((curve.plating, measurement.plating_mv, "#c46646"),
                                         (curve.stripping, measurement.stripping_mv, "#27658b")):
                if value is not None:
                    capacity = branch.areal_capacity(area)[-1]
                    a, b = (fraction * capacity for fraction in PLATEAU_WINDOW)
                    self.axes.hlines(value / 1000, a, b, colors=color, linestyles="dashed", linewidths=1.2)
            if measurement.dip_mv is not None:
                self.axes.scatter(measurement.dip_capacity, measurement.dip_mv / 1000, color="#c46646",
                                  edgecolors="white", linewidths=.6, s=34, zorder=4)
        self.axes.autoscale_view()
        self.axes.legend(handles=legend, loc="best", frameon=False)
        self.axes.grid(alpha=.15)
        self.canvas.draw_idle()
        self._browser_summary(len(curves))

    def _browser_summary(self, count):
        message = tr("显示 {count} 个循环", "Showing {count} cycles").format(count=count)
        missing = getattr(self.browser_result, 'unavailable_cycles', ())
        if missing:
            message += tr(" · {count} 圈缺少完整曲线", " · {count} cycles lack complete curves").format(count=len(missing))
        self.message.setText(message)

    def _clear_axes(self) -> None:
        self.axes.clear()
        self._set_axis_titles()

    def _set_axis_titles(self):
        self.axes.set_xlabel(tr(r"面容量 (mAh cm$^{-2}$)", r"Areal capacity (mAh cm$^{-2}$)"))
        self.axes.set_ylabel(tr("电压 (V)", "Voltage (V)"))

    def request(self):
        key = self._key()
        if key is None:
            raise CEError(tr("请选择 NDAX 或 CEX 样品。", "Choose an NDAX or CEX sample."))
        source, _, activation, diameter, text = key
        if source.suffix.lower() not in RAW_CYCLING_SUFFIXES:
            raise CEError(tr("此文件只有循环汇总，逐圈曲线需要原始 NDAX 或 CEX。",
                             "This cycle summary lacks point data. Profiles require an original NDAX or CEX file."))
        if activation is None:
            raise CEError(tr("请在「长循环 CE」的样品设置中确认活化圈数。",
                             "Confirm the activation count in the Long-cycle CE sample settings."))
        cycles = None
        if text:
            try:
                cycles = tuple(int(value) for value in re.split(r"[,，;；\s]+", text))
            except ValueError as error:
                raise CEError(tr("请输入用逗号或空格分隔的整数圈号。",
                                 "Enter integer cycle numbers separated by commas or spaces.")) from error
        return key, {"source": source, "diameter_mm": diameter, "activation_count": activation, "cycles": cycles}

    def retranslate_language(self) -> None:
        self._retranslate_overpotentials()
        self._fill_overpotentials()
        self._toggle_inspector(self.inspector_toggle.isChecked())
        self._show_area()
        self._show_cycle_hint()
        self._set_axis_titles()
        self.cycle_table.setHorizontalHeaderLabels([
            tr("正式圈", "Formal"), tr("仪器圈", "Device"),
            tr("充电", "Charge"), tr("放电", "Discharge"),
        ])
        legend = self.axes.get_legend()
        if self.browser_result is not None and legend is not None:
            for text, label in zip(legend.get_texts(), (tr("充电", "Charge"), tr("放电", "Discharge"))):
                text.set_text(label)
            self._browser_summary(1 if self.cycle_table.currentRow() >= 0 else len(self.browser_result.curves))
        self.canvas.draw_idle()
        # Messages may describe an export, worker progress or an input error.
        # The generic UI pass already translated them without changing that state.

    def exported(self, paths) -> None:
        project, self._preview_path = paths
        self.open_preview.setEnabled(self._preview_path.is_file())
        self.message.setText(tr("已导出 {filename}", "Exported {filename}").format(filename=project.name))
        self.message.setToolTip(f"{project}\n{self._preview_path}")

    def _open_png(self) -> None:
        if self._preview_path and self._preview_path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._preview_path)))
