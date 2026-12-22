"""Full-cell workspaces for comparing samples and exporting figures."""
from functools import partial
from math import isfinite
from pathlib import Path
import re

from matplotlib.figure import Figure
from PyQt6.QtCore import pyqtSignal, Qt
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from full_cell import read_full_cell
from full_cell_plot import (SamplePlot, conditions, export_full, metric_headers, metric_rows,
                            rate_display_bounds, rate_stage_markers, select_curves)
from full_cell_profiles import export_full_profiles, full_profile_color, profile_label, read_full_profiles, specific_capacity
from i18n import tr
from long_cycle_ce_origin import ce_plot_color
from origin_output import choose_origin_output
from symmetric_workspace import SymmetricJob
from tafel_canvas import TafelFigureCanvas, TafelNavigationToolbar
from tafel_ui import style_status


class FullCellWorkspace(QWidget):
    changed = pyqtSignal()
    file_state_changed = pyqtSignal(str, str, object)

    def __init__(self, parent, *, rate=False):
        super().__init__(parent)
        self.rate = rate
        self.worker = None
        self.summary_preview = None
        self.profile_preview = None
        self._summary_origin_paths = {}
        self._profile_origin_paths = {}
        self.profiles = None
        self._profile_key = None
        self._profile_selection_text = {}
        self._profile_input_source = None
        self._export_profile_after_read = False
        self.samples = []
        layout = QVBoxLayout(self)
        actions = QHBoxLayout()
        self.import_button = QPushButton()
        self.import_button.clicked.connect(self.pick)
        actions.addWidget(self.import_button)
        self.remove_button = QPushButton()
        self.remove_button.clicked.connect(self.remove_selected)
        actions.addWidget(self.remove_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.table = QTableWidget(0, 4 if rate else 6)
        self.table.setMaximumHeight(152)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setMinimumSectionSize(96)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.cellChanged.connect(self._edited)
        self.table.currentCellChanged.connect(self._request_profile)
        layout.addWidget(self.table)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        summary_page = QWidget()
        summary = QVBoxLayout(summary_page)
        summary.setContentsMargins(10, 8, 10, 8)
        self.tabs.addTab(summary_page, "")
        self.range_label = QLabel()
        self.range_mode = QComboBox()
        for key in ("all", "manual", "auto"):
            self.range_mode.addItem("", key)
        if not rate:
            range_controls = QHBoxLayout()
            range_controls.addWidget(self.range_label)
            range_controls.addWidget(self.range_mode)
            range_controls.addStretch(1)
            summary.addLayout(range_controls)
        else:
            self.range_label.hide()
            self.range_mode.hide()
        figure = Figure(layout="constrained")
        self.axes = figure.add_subplot()
        self.right = None if rate else self.axes.twinx()
        self.canvas = TafelFigureCanvas(figure)
        self.canvas.right_axis = self.right
        summary.addWidget(TafelNavigationToolbar(self.canvas, self))
        summary.addWidget(self.canvas, 1)
        profile_page = QWidget()
        profile_layout = QVBoxLayout(profile_page)
        profile_layout.setContentsMargins(10, 8, 10, 8)
        self.tabs.addTab(profile_page, "")
        tools = QHBoxLayout()
        self.manual_cycles = QLineEdit()
        self.manual_cycles.returnPressed.connect(self._refresh_profiles)
        tools.addWidget(self.manual_cycles, 1)
        self.refresh_profiles = QPushButton()
        self.refresh_profiles.clicked.connect(self._refresh_profiles)
        tools.addWidget(self.refresh_profiles)
        profile_layout.addLayout(tools)
        profile_figure = Figure(layout="constrained")
        self.profile_axes = profile_figure.add_subplot()
        self.profile_canvas = TafelFigureCanvas(profile_figure)
        profile_layout.addWidget(TafelNavigationToolbar(self.profile_canvas, self))
        profile_layout.addWidget(self.profile_canvas, 1)
        results_page = QWidget()
        results = QVBoxLayout(results_page)
        self.metric_note = QLabel()
        self.metric_note.setWordWrap(True)
        results.addWidget(self.metric_note)
        self.metrics = QTableWidget(0, len(metric_headers(self.rate)))
        self.metrics.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.metrics.verticalHeader().hide()
        self.metrics.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        results.addWidget(self.metrics, 1)
        self.tabs.addTab(results_page, "")
        self.status = QLabel()
        self.status.setWordWrap(True)
        style_status(self.status, "result")
        layout.addWidget(self.status)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.range_mode.currentIndexChanged.connect(self._range_changed)
        self.retranslate_language()
        self._range_changed()

    @property
    def preview_path(self):
        return self.profile_preview if self.tabs.currentIndex() == 1 else self.summary_preview

    @property
    def active_canvas(self):
        return self.profile_canvas if self.tabs.currentIndex() == 1 else self.canvas

    def retranslate_language(self):
        self.import_button.setText(tr("导入样品…", "Import samples…"))
        self.remove_button.setText(tr("移除选中样品", "Remove selected sample"))
        headers = [tr("样品名", "Sample"), tr("活性质量 (mg)", "Active mass (mg)"),
                   tr("活化圈数", "Formation"), tr("正极面载 (mg/cm²)", "Cathode loading (mg/cm²)")]
        if not self.rate:
            headers.extend((tr("起始圈", "Start cycle"), tr("末圈", "End cycle")))
        self.table.setHorizontalHeaderLabels(headers)
        for col in range(1, len(headers)):
            self.table.setColumnWidth(col, max(119, self.table.horizontalHeader().sectionSizeHint(col) + 16))
        self.range_label.setText(tr("循环范围", "Cycle range"))
        for i, text in enumerate((tr("全部正式圈", "All formal cycles"), tr("手动范围", "Manual range"),
                                  tr("自动识别衰减", "Auto-detect decline"))):
            self.range_mode.setItemText(i, text)
        self.tabs.setTabText(0, tr("循环统计", "Cycle summary"))
        self.tabs.setTabText(1, tr("充放电曲线", "Voltage profiles"))
        self.tabs.setTabText(2, tr("分析结果", "Results"))
        self.metrics.setHorizontalHeaderLabels([tr(zh, en) for en, zh in metric_headers(self.rate)])
        if self.rate:
            self.metric_note.setText(tr("各段均值使用完整放电记录。恢复率对比返回段与首段开头相同圈数的完整放电。",
                                        "Stage means use complete discharges. Recovery compares equal numbers of complete discharges at the start of the initial and return stages."))
        else:
            self.metric_note.setText(tr("以首个已完成且容量大于零的正式放电为基准。统计使用所有正式记录，破折号表示无结果。",
                                        "The first completed formal discharge with positive capacity is the baseline. A dash indicates no result."))
        if self.rate:
            self.manual_cycles.setPlaceholderText(tr("留空取每档首圈，或输入正式圈号，如 2, 7, 12",
                                                     "Blank uses first cycle per stage. Enter formal cycles, e.g. 2, 7, 12"))
        else:
            self.manual_cycles.setPlaceholderText(tr("留空自动选圈，或输入正式圈号，如 1, 20, 50",
                                                     "Automatic if blank, or enter cycles such as 1, 20, 50"))
        self.refresh_profiles.setText(tr("更新曲线", "Update profiles"))
        self.redraw()
        self._draw_profiles()

    def _run(self, task, done):
        self.status.setText(tr("处理中…", "Processing…"))
        self.table.setEnabled(False)
        self.manual_cycles.setEnabled(False)
        self.refresh_profiles.setEnabled(False)
        self.import_button.setEnabled(False)
        self.remove_button.setEnabled(False)
        self.worker = SymmetricJob(task, self)
        self.worker.completed.connect(done)
        self.worker.failed.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self.worker.start()
        self.changed.emit()

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.table.setEnabled(True)
        self.manual_cycles.setEnabled(True)
        self.refresh_profiles.setEnabled(True)
        self.import_button.setEnabled(True)
        self.remove_button.setEnabled(True)
        self.changed.emit()
        self._request_profile()
        if self._export_profile_after_read:
            self._export_profile_after_read = False
            if self.profiles is not None and self.tabs.currentIndex() == 1:
                self.export()

    def pick(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("导入全电池数据", "Import full-cell data"),
                                               "", "Cycler data (*.ndax *.cex)")
        self.load_paths(paths)

    def load_paths(self, paths):
        paths = tuple(dict.fromkeys(Path(path).resolve() for path in paths))
        paths = tuple(path for path in paths if all(s.source != path for s in self.samples))
        if not paths or self.worker is not None:
            return
        for path in paths:
            self.file_state_changed.emit(str(path),"读取中",())
        self._run(partial(self._read, paths, self.rate), self._loaded)

    @staticmethod
    def _read(paths, rate):
        output = []
        for path in paths:
            try:
                output.append((path, read_full_cell(path, rate=rate), ""))
            except Exception as error:
                output.append((path, None, str(error)))
        return output

    def _loaded(self, output):
        errors = []
        self.table.blockSignals(True)
        try:
            for path, result, error in output:
                if result is None:
                    errors.append(f"{path.name}: {error}")
                    self.file_state_changed.emit(str(path),"读取失败",())
                    continue
                row = self.table.rowCount()
                self.samples.append(result)
                self.table.insertRow(row)
                name = re.split(r'_127\.0\.0\.1|_\d{3}_\d+$', path.stem)[0]
                values = [name, f"{result.mass_mg:.6g}" if result.mass_mg else "",
                          str(result.formation) if result.formation is not None else "", ""]
                if not self.rate:
                    values.extend(("", ""))
                for col, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    if col >= 4:
                        item.setToolTip(tr("留空使用记录的起始或末圈。", "Leave blank to use the recorded start or end cycle."))
                    self.table.setItem(row,col,item)
                self.file_state_changed.emit(str(path),"已读取",())
        finally:
            self.table.blockSignals(False)
        for col in range(1, self.table.columnCount()):
            if not self.table.isColumnHidden(col):
                self.table.setColumnWidth(col, max(self.table.columnWidth(col), self.table.sizeHintForColumn(col) + 16))
        if self.table.rowCount() and self.table.currentRow() < 0:
            self.table.selectRow(0)
        self._edited()
        if errors:
            self.status.setText(self.status.text() + "\n" + "\n".join(errors))

    def remove_selected(self):
        row = self.table.currentRow()
        if row >= 0 and self.worker is None:
            self.samples.pop(row)
            self.table.removeRow(row)
            self._edited()

    def _edited(self, *_):
        header = self.table.horizontalHeader().sizeHint().height()
        rows = max(1, min(3, self.table.rowCount()))
        self.table.setMaximumHeight(header + rows * self.table.verticalHeader().defaultSectionSize() + 8)
        self.summary_preview = None
        self.profile_preview = None
        self._profile_key = None
        self.profiles = None
        self.redraw()
        self._request_profile()
        self.changed.emit()

    def _range_changed(self):
        if self.rate:
            return
        manual = self.range_mode.currentData() == "manual"
        self.table.setColumnHidden(4, not manual)
        self.table.setColumnHidden(5, not manual)
        if manual:
            self.table.setColumnWidth(4, max(92, self.table.columnWidth(4)))
        self._edited()

    def _tab_changed(self, index):
        if index == 1:
            self._draw_profiles()
        else:
            self.redraw()
        self._request_profile()
        self.changed.emit()

    def _refresh_profiles(self):
        self._profile_key = None
        self._request_profile()

    def _request_profile(self, *_):
        if self.tabs.currentIndex() != 1 or self.worker is not None:
            return
        row = self.table.currentRow()
        if not 0 <= row < len(self.samples):
            self._draw_profiles()
            return
        source = self.samples[row].source
        if source != self._profile_input_source:
            if self._profile_input_source is not None:
                self._profile_selection_text[self._profile_input_source] = self.manual_cycles.text()
            self._profile_input_source = source
            self.manual_cycles.setText(self._profile_selection_text.get(source, ""))
        sample = next((s for s in self.settings()[0] if s.data is self.samples[row]), None)
        if sample is None:
            self.profiles = None
            self._draw_profiles()
            self.status.setText(tr("请确认选中样品的活性质量和活化圈数。", "Check the selected sample's active mass and formation count."))
            return
        manual = None
        if self.manual_cycles.text().strip():
            try:
                manual = tuple(int(n) for n in re.split(r"[,，\s]+", self.manual_cycles.text().strip()))
            except ValueError:
                self.profiles = self.profile_preview = self._profile_key = None
                self._draw_profiles()
                self.status.setText(tr("请输入用逗号分隔的正式圈号。", "Enter comma-separated formal cycle numbers."))
                return
        key = (sample, manual)
        if key == self._profile_key:
            return
        self._profile_key = key
        self.profiles = self.profile_preview = None
        self._draw_profiles()
        self._run(partial(read_full_profiles, sample, rate=self.rate, manual=manual), self._profile_loaded)

    def _profile_loaded(self, result):
        self.profiles = result
        self._draw_profiles()

    def _draw_profiles(self):
        self.profile_axes.clear()
        self.profile_axes.set_xlabel(tr("比容量 (mAh/g)", "Specific capacity (mAh/g)"))
        self.profile_axes.set_ylabel(tr("电压 (V)", "Voltage (V)"))
        status = tr("选择一个样品查看充放电曲线。", "Select a sample to view its voltage profiles.")
        if self.profiles is not None:
            result = self.profiles
            for index, curve in enumerate(result.curves):
                label = profile_label(curve.number, curve.cycle, self.rate)
                for side, branch in enumerate((curve.charge, curve.discharge)):
                    self.profile_axes.plot(specific_capacity(branch, result.sample.mass_mg),
                                           branch.voltage_v, color=full_profile_color(index, self.rate), lw=1.2,
                                           label=label if side == 0 else None)
            if self.rate:
                self.profile_axes.legend(loc="upper left", bbox_to_anchor=(1.01, 1))
            else:
                self.profile_axes.legend(loc="best")
            status = result.sample.name + " · " + tr("正式圈号 ", "Formal cycles ") + ", ".join(str(c.number) for c in result.curves)
            if result.omitted:
                status += " · " + tr("缺少完整记录 ", "Incomplete records ") + ", ".join(map(str, result.omitted))
        if self.tabs.currentIndex() == 1:
            self.status.setText(status)
        self.profile_canvas.draw_idle()

    def settings(self):
        samples, issues = [], []
        manual = not self.rate and self.range_mode.currentData() == "manual"
        for row, data in enumerate(self.samples):
            coll = [self.table.item(row, i).text().strip() for i in range(self.table.columnCount())]
            name, raw_mass, raw_formation, raw_loading = coll[:4]
            try:
                mass = float(raw_mass)
                formation = int(raw_formation)
                loading = float(raw_loading) if raw_loading else None
                first = int(coll[4]) if manual and coll[4] else 1
                cutoff = int(coll[5]) if manual and coll[5] else None
                if (not isfinite(mass) or mass <= 0 or not 0 <= formation < len(data.cycles)
                    or (loading is not None and (not isfinite(loading) or loading <= 0))
                    or first < 1 or (cutoff is not None and cutoff < first)):
                    raise ValueError
            except ValueError:
                issues.append(name or data.source.stem)
                continue
            samples.append(SamplePlot(data, name or data.source.stem, mass, formation, loading, cutoff, row, first))
        return samples, issues

    def redraw(self):
        self.axes.clear()
        if self.right is not None:
            self.right.clear()
            self.right.yaxis.tick_right()
            self.right.yaxis.set_label_position("right")
            self.right.set_ylabel(tr("库仑效率 (%)", "Coulombic efficiency (%)"))
            self.right.set_zorder(self.axes.get_zorder()+1)
            self.right.patch.set_visible(False)
        self.axes.set_xlabel(tr("循环号", "Cycle number"))
        self.axes.set_ylabel(tr("放电比容量 (mAh/g)", "Discharge capacity (mAh/g)"))
        samples, issues = self.settings()
        if self.tabs.currentIndex() == 2:
            self._show_metrics(samples)
        curves = select_curves(samples, rate=self.rate, selection=self.range_mode.currentData())
        for order, (sample, points) in enumerate(curves, 2):
            x, capacity, ce, _ = zip(*points)
            color = ce_plot_color(sample.style)
            if self.rate:
                self.axes.scatter(x, capacity, s=28, color=color, label=sample.name, zorder=order)
            else:
                self.axes.scatter(x,capacity,s=18, color=color,label=sample.name,zorder=order)
                present = [(n,value) for n,value in zip(x,ce) if value is not None]
                if present:
                    self.right.scatter(*zip(*present),s=14,facecolors="none",edgecolors=color,zorder=order)
        if curves:
            self.axes.legend(loc="best")
            if self.range_mode.currentData() != "manual":
                self.axes.set_xlim(left=0)
            if self.rate:
                self.axes.set_ylim(*rate_display_bounds(curves))
            else:
                self.axes.set_ylim(bottom=0)
            if self.right is not None:
                self.right.set_ylim(bottom=0,top=max(110,self.right.get_ylim()[1]))
            markers = rate_stage_markers(curves) if self.rate else ()
            texts = conditions(curves, show_current=not markers)
            if markers:
                texts.insert(0, tr("电流 (mA)", "Current (mA)"))
                for x, peak, current in markers:
                    self.axes.annotate(current, (x, peak), xytext=(0, 6), textcoords="offset points",
                                       ha="center", va="bottom", annotation_clip=True)
            if texts:
                x, align = (.97, "right") if self.rate else (.03, "left")
                self.axes.text(x, .05, "\n".join(texts), transform=self.axes.transAxes,
                               fontsize=8, va="bottom", ha=align)
        status = tr("导入 NDAX 或 CEX，可对比多个样品。", "Import NDAX or CEX files to compare samples.")
        if self.samples:
            status = tr("放电比容量取左轴，库仑效率取右轴。", "Capacity uses the left axis; efficiency uses the right.") if self.right else ""
            if issues:
                status = tr("请确认活性质量、活化圈数或手动范围。", "Check active mass, formation count or manual range.") + " " + ", ".join(issues)
            elif not curves:
                status = tr("当前范围没有可绘制的正式循环。", "No plottable formal cycles in this range.")
        self.status.setText(status)
        self.canvas.draw_idle()

    def _show_metrics(self, samples):
        rows = list(metric_rows(samples, rate=self.rate))
        self.metrics.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for col, value in enumerate(row):
                display = f"{value:.4g}" if isinstance(value, float) else str(value) if value is not None else "—"
                self.metrics.setItem(row_index, col, QTableWidgetItem(display))

    def export(self):
        if self.worker is not None:
            return
        if self.tabs.currentIndex() == 1:
            self._request_profile()
            if self.worker is not None:
                self._export_profile_after_read = True
                return
            if self.profiles is None:
                return
            filename = "FullRateProfiles.opju" if self.rate else "FullCycleProfiles.opju"
            choice = choose_origin_output(self, tr("导出比容量–电压曲线", "Export specific-capacity voltage profiles"),
                                          self._profile_origin_paths.get(self.profiles.sample.data.source, filename))
            if choice:
                path, overwrite = choice
                self._run(partial(export_full_profiles, path, self.profiles,
                                  self.profile_canvas.plot_limits, overwrite=overwrite), self._profile_exported)
            return
        samples, issues = self.settings()
        selection = self.range_mode.currentData()
        if issues or not select_curves(samples, rate=self.rate, selection=selection):
            self.redraw()
            return
        filename = "FullCellRate.opju" if self.rate else "FullCellCycling.opju"
        key = tuple(sorted(sample.source for sample in self.samples))
        choice = choose_origin_output(self, tr("导出 Origin 工程", "Export Origin project"),
                                      self._summary_origin_paths.get(key, filename))
        if choice:
            path, overwrite = choice
            self._run(partial(export_full, path, samples, rate=self.rate,
                              limits=self.canvas.plot_limits, overwrite=overwrite, selection=selection),
                      partial(self._exported, key))

    def _exported(self, key, paths):
        self._summary_origin_paths[key] = paths[0]
        self.summary_preview = paths[1]
        self.status.setText(str(paths[0]))
        for source in self.samples:
            self.file_state_changed.emit(str(source.source),"已导出",paths)

    def _profile_exported(self, paths):
        self._profile_origin_paths[self.profiles.sample.data.source] = paths[0]
        self.profile_preview = paths[1]
        self.status.setText(str(paths[0]))
        self.file_state_changed.emit(str(self.profiles.sample.data.source), "已导出", paths)
