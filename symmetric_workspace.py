"""Symmetric-cell time–voltage workspace."""
from functools import partial
from threading import Thread
from pathlib import Path

from matplotlib.figure import Figure
from matplotlib.ticker import MultipleLocator
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                             QLabel, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from i18n import tr
from origin_output import choose_origin_output
from symmetric_cycling import (SYMMETRIC_FRAME_ASPECT, export_symmetric, read_symmetric_batch,
                               symmetric_color, symmetric_plot_axes, symmetric_sample_name)
from symmetric_polarization import polarization_results
from tafel_canvas import TafelFigureCanvas, TafelNavigationToolbar
from tafel_ui import style_status


class SymmetricJob(QThread):
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, task, parent):
        super().__init__(parent)
        self.task = task

    def run(self):
        try:
            self.completed.emit(self.task())
        except Exception as exc:
            self.failed.emit(str(exc))


class SymmetricWorkspace(QWidget):
    changed = pyqtSignal()
    viewer_finished = pyqtSignal(bool)
    file_state_changed = pyqtSignal(str, str, object)

    def __init__(self, parent, *, rate_performance=False):
        super().__init__(parent)
        self.rate_performance = rate_performance
        self.traces = []
        self.preview_path = None
        self._origin_paths = {}
        self.worker = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.samples = QComboBox()
        self.samples.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.samples.setMinimumContentsLength(20)
        row.addWidget(self.samples, 1)
        self.import_button = QPushButton()
        self.import_button.clicked.connect(self.pick)
        row.addWidget(self.import_button)
        self.viewer_button = QPushButton()
        self.viewer_button.setEnabled(False)
        self.viewer_button.clicked.connect(self._open_viewer)
        self.viewer_finished.connect(self._viewer_finished)
        self._viewing = False
        row.addWidget(self.viewer_button)
        self.remove_button = QPushButton()
        self.remove_button.clicked.connect(self._remove_sample)
        self.remove_button.setEnabled(False)
        row.addWidget(self.remove_button)
        layout.addLayout(row)
        plot_card = QFrame(self)
        plot_card.setObjectName("plotCard")
        plot_box = QVBoxLayout(plot_card)
        plot_box.setContentsMargins(8, 6, 8, 6)
        plot_box.setSpacing(0)
        figure = Figure(layout="constrained")
        self.axes = figure.add_subplot()
        self.canvas = TafelFigureCanvas(figure)
        plot_box.addWidget(TafelNavigationToolbar(self.canvas, self))
        plot_box.addWidget(self.canvas, 1)
        self.tabs = QTabWidget()
        self.tabs.addTab(plot_card, "")
        trend = QWidget()
        trend_box = QVBoxLayout(trend)
        trend_box.setContentsMargins(8, 6, 8, 6)
        polarization_figure = Figure(layout="constrained")
        self.polarization_axes = polarization_figure.add_subplot()
        self.polarization_canvas = TafelFigureCanvas(polarization_figure)
        trend_box.addWidget(TafelNavigationToolbar(self.polarization_canvas, self))
        trend_box.addWidget(self.polarization_canvas, 1)
        self.tabs.addTab(trend, "")
        report = QWidget()
        report_box = QVBoxLayout(report)
        self.method_note = QLabel()
        self.method_note.setWordWrap(True)
        report_box.addWidget(self.method_note)
        self.stage_table = self._report_table(8)
        self.alert_note = QLabel()
        self.alert_note.setWordWrap(True)
        self.alert_table = self._report_table(7)
        report_box.addWidget(self.stage_table, 2)
        report_box.addWidget(self.alert_note)
        report_box.addWidget(self.alert_table, 1)
        self.tabs.addTab(report, "")
        self.tabs.currentChanged.connect(self._tab_changed)
        layout.addWidget(self.tabs, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        style_status(self.status, "result")
        layout.addWidget(self.status)
        self.retranslate_language()

    def retranslate_language(self):
        self.viewer_button.setText(tr("交互图", "Interactive plot"))
        self.viewer_button.setToolTip(tr("在独立窗口浏览所选样品的全精度数据并导出 CSV。",
                                         "Inspect the selected trace in a separate window and export CSV."))
        self.import_button.setText(tr("导入样品…", "Import samples…"))
        self.remove_button.setText(tr("移除所选样品", "Remove selected sample"))
        self.samples.setPlaceholderText(tr("导入新威 NDAX 或蓝电 CEX", "Import Neware NDAX or LAND CEX"))
        self.tabs.setTabText(0, tr("时间–电压", "Time–voltage"))
        self.tabs.setTabText(1, tr("逐圈极化", "Polarization"))
        self.tabs.setTabText(2, tr("分析结果", "Results"))
        self.stage_table.setHorizontalHeaderLabels([
            tr("样品", "Sample"), tr("阶段", "Stage"), tr("首圈", "First cycle"), tr("末圈", "Last cycle"),
            tr("有效圈数", "Valid cycles"), tr("电流 (mA)", "Current (mA)"),
            tr("均值 (mV)", "Mean (mV)"), tr("中位数 (mV)", "Median (mV)"),
        ])
        self.alert_table.setHorizontalHeaderLabels([
            tr("样品", "Sample"), tr("阶段", "Stage"), tr("起始圈", "Onset cycle"), tr("时间 (h)", "Time (h)"),
            tr("异常趋势", "Signal"), tr("基准 (mV)", "Baseline (mV)"), tr("极化 (mV)", "Polarization (mV)"),
        ])
        if not self.traces:
            self.status.setText(tr("导入对称电池样品后自动绘制对比曲线。", "Import symmetric-cell samples to compare their curves."))
        self.redraw()

    def redraw(self):
        if self.tabs.currentIndex() != 0:
            self._redraw_polarization()
            return
        self.axes.clear()
        self.axes.set_box_aspect(SYMMETRIC_FRAME_ASPECT)
        time_label = tr("倍率测试时间 (h)", "Rate-test time (h)") if self.rate_performance else tr("循环时间 (h)", "Cycling time (h)")
        self.axes.set_xlabel(time_label)
        self.axes.set_ylabel(tr("电压 (mV)", "Voltage (mV)"))
        for index, trace in enumerate(self.traces):
            self.axes.plot(trace.time_h, trace.voltage_mv, color=symmetric_color(index),
                           linewidth=.8, label=symmetric_sample_name(trace.source))
        if self.traces:
            self._apply_axes(self.canvas)
        if len(self.traces) > 1:
            self.axes.legend(loc="best")
        self.canvas.draw_idle()

    def _apply_axes(self, canvas, *, polarization=False):
        axes = canvas.figure.axes[0]
        x, y = symmetric_plot_axes(self.traces, canvas.plot_limits, polarization=polarization)
        axes.set_xlim(*x[:2])
        axes.set_ylim(*y[:2])
        axes.xaxis.set_major_locator(MultipleLocator(x[2]))
        axes.yaxis.set_major_locator(MultipleLocator(y[2]))

    @property
    def active_canvas(self):
        return self.polarization_canvas if self.tabs.currentIndex() == 1 else self.canvas

    def _tab_changed(self):
        self.redraw()
        self.changed.emit()

    @staticmethod
    def _report_table(columns):
        table = QTableWidget(0, columns)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        return table

    @staticmethod
    def _fill_report(table, rows):
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for col, value in enumerate(row):
                text = f"{value:.4g}" if isinstance(value, float) else str(value) if value is not None else "—"
                table.setItem(index, col, QTableWidgetItem(text))

    def _redraw_polarization(self):
        results = [(trace, *polarization_results(trace.polarization)) for trace in self.traces]
        if self.tabs.currentIndex() == 2:
            note = tr("逐圈极化取两个恒流半圈中段电压中位数之差的绝对值的一半。",
                      "Polarization is half the absolute difference of the two constant-current plateau medians.")
            if self.traces:
                note += tr(" 跳过 {n} 个不完整或采样不足的圈。", " {n} incomplete or undersampled cycles skipped.").format(
                    n=sum(trace.skipped_cycles for trace in self.traces))
            self.method_note.setText(note)
            self.alert_note.setText(tr("各阶段最初连续 5 圈的中位数为基准（至少 1 mV）。连续 3 圈达到基准的 ≤25% 或 ≥200% 时标记，仅供复核。",
                                       "The first 5 consecutive valid cycles define the stage median baseline (minimum 1 mV). Flags mark 3 consecutive cycles at ≤25% or ≥200%.")
                                    + ("" if any(alerts for _, _, alerts in results) else tr(" 无异常标记。", " No flags.")))
            labels = {"Low": tr("极化骤降", "Polarization drop"), "High": tr("极化升高", "Polarization rise")}
            self._fill_report(self.stage_table, [(symmetric_sample_name(trace.source), *row)
                                                for trace, stages, _ in results for row in stages])
            self._fill_report(self.alert_table, [(symmetric_sample_name(trace.source), *r[:3], labels[r[3]], *r[4:])
                                                for trace, _, alerts in results for r in alerts])
            return
        axes = self.polarization_axes
        axes.clear()
        axes.set_box_aspect(SYMMETRIC_FRAME_ASPECT)
        axes.set_xlabel(tr("循环号", "Cycle number"))
        axes.set_ylabel(tr("极化电压 (mV)", "Polarization (mV)"))
        for index, (trace, _, alerts) in enumerate(results):
            cycles = trace.polarization
            if cycles:
                axes.plot([c.number for c in cycles], [c.polarization_mv for c in cycles],
                          color=symmetric_color(index), linewidth=1.0, marker=".", markersize=3,
                          label=symmetric_sample_name(trace.source))
            if alerts:
                axes.scatter([row[1] for row in alerts], [row[5] for row in alerts],
                             c="#a63825", zorder=3, s=30)
        if axes.lines:
            self._apply_axes(self.polarization_canvas, polarization=True)
        if len(axes.lines) > 1:
            axes.legend(loc="best")
        self.polarization_canvas.draw_idle()

    def pick(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr("选择对称电池数据", "Choose symmetric cell data"),
                                                "", "Cycler data (*.ndax *.cex)")
        self.load_paths(files)

    def load_paths(self, paths):
        if self.worker is not None:
            return
        imported = {trace.source for trace in self.traces}
        sources = [path for path in dict.fromkeys(Path(file).resolve() for file in paths) if path not in imported]
        if not sources:
            return
        for source in sources:
            self.file_state_changed.emit(str(source), "读取中", ())
        self._run(partial(read_symmetric_batch, sources), self._loaded)

    def _open_viewer(self):
        index = self.samples.currentIndex()
        if self._viewing or self.worker is not None or not 0 <= index < len(self.traces):
            return
        from symmetric_native import show_snapshot
        trace = self.traces[index]
        self._viewing = True
        self.viewer_button.setEnabled(False)

        def launch():
            ok = False
            try:
                show_snapshot(trace)
                ok = True
            except (OSError, ValueError, OverflowError):
                pass
            # The main window may already have been closed by the user.
            try:
                self.viewer_finished.emit(ok)
            except RuntimeError:
                pass

        # No Qt objects are accessed in the background. Keep the one-file
        # extraction directory alive until the last independent viewer exits.
        Thread(target=launch, name="EchemSpan-viewer", daemon=False).start()

    def _viewer_finished(self, success):
        self._viewing = False
        self.viewer_button.setEnabled(bool(self.traces) and self.worker is None)
        if not success:
            self.status.setText(tr("交互图未能打开，请检查 WebView2。原图及导出仍可用。",
                                   "Interactive plot unavailable. Check WebView2. Original plots and export remain available."))

    def _update_samples(self):
        self.samples.clear()
        for index, trace in enumerate(self.traces):
            self.samples.addItem(symmetric_sample_name(trace.source))
            self.samples.setItemData(index, str(trace.source), Qt.ItemDataRole.ToolTipRole)
        if self.traces:
            self.samples.setCurrentIndex(len(self.traces) - 1)
        self.viewer_button.setEnabled(bool(self.traces) and self.worker is None and not self._viewing)
        self.remove_button.setEnabled(bool(self.traces) and self.worker is None)
        self.preview_path = None
        self.status.setText(tr("已导入 {n} 个样品", "{n} samples loaded").format(n=len(self.traces)))
        self.redraw()
        self.changed.emit()

    def _remove_sample(self):
        index = self.samples.currentIndex()
        if self.worker is None and 0 <= index < len(self.traces):
            del self.traces[index]
            self._update_samples()

    def export(self):
        if not self.traces or self.worker is not None:
            return
        filename = "SymmetricRate.opju" if self.rate_performance else "SymmetricCycling.opju"
        choice = choose_origin_output(self, tr("导出 Origin 工程", "Export Origin project"),
                                      self._origin_paths.get(tuple(trace.source for trace in self.traces), filename))
        if choice:
            path, overwrite = choice
            self._run(partial(export_symmetric, path, tuple(self.traces),
                              self.canvas.plot_limits, rate_performance=self.rate_performance,
                              polarization_limits=self.polarization_canvas.plot_limits,
                              overwrite=overwrite), self._exported)

    def _run(self, task, complete):
        self.status.setText(tr("处理中…", "Processing…"))
        self.viewer_button.setEnabled(False)
        self.import_button.setEnabled(False)
        self.remove_button.setEnabled(False)
        self.worker = SymmetricJob(task, self)
        self.worker.completed.connect(complete)
        self.worker.failed.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self.worker.start()
        self.changed.emit()

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.import_button.setEnabled(True)
        self.viewer_button.setEnabled(bool(self.traces) and not self._viewing)
        self.remove_button.setEnabled(bool(self.traces))
        self.changed.emit()

    def _loaded(self, result):
        traces, failures = result
        if traces:
            if not self.traces:
                self.canvas.plot_limits = None
                self.polarization_canvas.plot_limits = None
            self.traces.extend(traces)
            self._update_samples()
            for trace in traces:
                self.file_state_changed.emit(str(trace.source), "已分析", ())
            if len(self.traces) == 1:
                trace = self.traces[0]
                self.status.setText(tr("扣除前置 {hours:.3f} h · 有效 {count:,} 点 · 去除空白 {omitted} 点 · 时钟回退 {clock} 处",
                                       "Removed {hours:.3f} h before cycling · {count:,} valid points · {omitted} blanks omitted · {clock} clock reversals").format(
                                           hours=trace.removed_hours, count=len(trace.time_h), omitted=trace.omitted_rows, clock=trace.clock_corrections))
        if failures:
            self.status.setText(tr("读取失败", "Read failed") + " · " +
                                " · ".join(f"{path.name}: {message}" for path, message in failures))
            for path, _ in failures:
                self.file_state_changed.emit(str(path), "读取失败", ())

    def _exported(self, paths):
        self._origin_paths[tuple(trace.source for trace in self.traces)] = paths[0]
        self.preview_path = paths[1]
        self.status.setText(str(paths[0]))
        for trace in self.traces:
            self.file_state_changed.emit(str(trace.source), "已导出", paths)
