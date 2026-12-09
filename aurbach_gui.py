from __future__ import annotations

from i18n import tr
from origin_output import confirm_origin_output, normalize_destination, origin_file_dialog

import math
from pathlib import Path

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)
from matplotlib.figure import Figure
from tafel_canvas import TafelFigureCanvas, TafelNavigationToolbar
from tafel_ui import style_button


class AurbachWorker(QThread):
    succeeded = pyqtSignal(object, str, str)
    failed = pyqtSignal(str)

    def __init__(self, source: Path, destination: Path, sample: str | None,
                 template: Path | None, area: float | None, parent: QWidget, *, overwrite=False) -> None:
        super().__init__(parent)
        self.source, self.destination = source, destination
        self.sample, self.template, self.area = sample, template, area
        self.overwrite = overwrite

    def run(self) -> None:
        try:
            from aurbach_ce import process_ndax, export_origin_project
            result = process_ndax(self.source)
            project, preview = export_origin_project(
                self.destination, result, sample_name=self.sample,
                template=self.template, area_cm2=self.area, overwrite=self.overwrite,
            )
            self.succeeded.emit(result, str(project), str(preview))
        except Exception as exc:
            self.failed.emit(str(exc) or repr(exc))


class AurbachDialog(QDialog):
    """Single-file Aurbach workflow; all Origin work stays off the Qt thread."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr('Aurbach CE 分析', 'Aurbach CE analysis'))
        self.resize(720, 410)
        self.worker: AurbachWorker | None = None
        self.preview_path: Path | None = None
        self._origin_paths = {}
        layout = QVBoxLayout(self)
        self.inputs = QWidget(self)
        form = QFormLayout(self.inputs)
        self.source_input = QLineEdit()
        self.source_input.setPlaceholderText(tr('选择 Neware .ndax 文件', 'Choose a Neware .ndax file'))
        source_row = self._browse_row(self.source_input, self.choose_source)
        self.sample_input = QLineEdit()
        self.sample_input.setPlaceholderText(tr('可选；留空时使用源文件名', 'Optional; defaults to the source filename'))
        self.template_input = QLineEdit()
        self.template_input.setPlaceholderText(tr('可选；留空时使用内置模板', 'Optional; defaults to the built-in template'))
        template_row = self._browse_row(self.template_input, self.choose_template)
        self.area_input = QLineEdit()
        self.area_input.setPlaceholderText(tr('可选；cm²，留空时不做面积归一化', 'Optional; cm². Leave blank for no area normalization'))
        self.destination_input = QLineEdit()
        self.destination_input.setPlaceholderText(tr('选择输出 .opju 路径', 'Choose an output .opju path'))
        destination_row = self._browse_row(self.destination_input, self.choose_destination)
        form.addRow(tr('NDAX 文件', 'NDAX file'), source_row)
        form.addRow(tr('样品名称', 'Sample name'), self.sample_input)
        form.addRow(tr('Origin 模板', 'Origin template'), template_row)
        form.addRow(tr('电极面积 (cm²)', 'Electrode area (cm²)'), self.area_input)
        form.addRow(tr('输出项目', 'Output project'), destination_row)
        layout.addWidget(self.inputs)
        self.run_button = QPushButton(tr('处理并导出 Origin', 'Analyze and export to Origin'))
        self.run_button.clicked.connect(self.start_export)
        layout.addWidget(self.run_button)
        self.status = QLabel(tr('选择文件后开始分析。', 'Choose a file to begin analysis.'))
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.preview_button = QPushButton(tr('查看导出预览', 'View exported preview'))
        self.preview_button.setEnabled(False)
        self.preview_button.clicked.connect(self.show_preview)
        layout.addWidget(self.preview_button)
        layout.addStretch(1)

    def _browse_row(self, edit: QLineEdit, slot) -> QWidget:
        row = QWidget(self)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(edit, 1)
        button = QPushButton(tr('浏览…', 'Browse…'))
        button.clicked.connect(slot)
        layout.addWidget(button)
        return row

    def choose_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('选择 Neware NDAX', 'Choose Neware NDAX'), "", tr('Neware 文件 (*.ndax)', 'Neware files (*.ndax)'))
        if path:
            self.set_source_path(Path(path))

    def set_source_path(self, path: Path) -> None:
        previous = self.source_input.text().strip()
        sample = self.sample_input.text().strip()
        self.source_input.setText(str(path))
        if previous and Path(previous).resolve() != path.resolve():
            self.destination_input.setText(str(self._origin_paths.get(path.resolve(), "")))
        if not sample or (previous and sample == Path(previous).stem):
            self.sample_input.setText(path.stem)

    def choose_template(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('选择 Origin 模板', 'Choose Origin template'), "", tr('Origin 模板 (*.otpu)', 'Origin templates (*.otpu)'))
        if path:
            self.template_input.setText(path)

    def choose_destination(self) -> None:
        source = self.source_input.text().strip()
        default = str(Path(source).with_suffix('.opju')) if source else "AurbachCE.opju"
        key = Path(source).resolve() if source else None
        candidate = self.destination_input.text().strip() or self._origin_paths.get(key, default)
        path = origin_file_dialog(self, tr('保存 Origin 项目', 'Save Origin project'), candidate)
        if path:
            self.destination_input.setText(str(path))

    def start_export(self) -> None:
        if self.worker is not None:
            return
        source_text = self.source_input.text().strip()
        source = Path(source_text)
        if not source_text or not source.is_file() or source.suffix.lower() != '.ndax':
            self._error(tr('请选择存在的 .ndax 文件。', 'Choose an existing .ndax file.'))
            return
        template_text = self.template_input.text().strip()
        template = Path(template_text) if template_text else None
        if template is not None and (not template.is_file() or template.suffix.lower() != '.otpu'):
            self._error(tr('请选择存在的 .otpu 模板，或留空使用内置模板。', 'Choose an existing .otpu template or leave blank to use the built-in template.'))
            return
        area_text = self.area_input.text().strip()
        area = None
        if area_text:
            try:
                area = float(area_text)
                if not math.isfinite(area) or area <= 0:
                    raise ValueError
            except ValueError:
                self._error(tr('电极面积必须为正的有限数值，或留空。', 'Electrode area must be a positive finite number, or blank.'))
                return
        if not self.destination_input.text().strip():
            self.choose_destination()
        output_text = self.destination_input.text().strip()
        if not output_text:
            return
        destination = normalize_destination(output_text)
        if str(destination) != output_text:
            self.destination_input.setText(str(destination))
        if not destination.parent.is_dir():
            self._error(tr('输出目录不存在。', 'The output directory does not exist.'))
            return
        overwrite = confirm_origin_output(self, destination)
        if overwrite is None:
            return
        self.preview_path = None
        self.preview_button.setEnabled(False)
        self.inputs.setEnabled(False)
        self.run_button.setEnabled(False)
        self.status.setText(tr('正在处理 NDAX 并生成 Origin 项目，请稍候…', 'Processing NDAX and creating the Origin project…'))
        worker = AurbachWorker(source, destination, self.sample_input.text().strip() or None, template, area, self,
                               overwrite=overwrite)
        self.worker = worker
        worker.succeeded.connect(self._succeeded)
        worker.failed.connect(self._failed)
        worker.finished.connect(self._finished)
        worker.start()

    def _succeeded(self, result: object, project: str, preview: str) -> None:
        self._origin_paths[Path(self.source_input.text()).resolve()] = Path(project)
        self.destination_input.setText(project)
        self.preview_path = Path(preview)
        self.preview_button.setEnabled(self.preview_path.is_file())
        self.status.setText(
            tr(
                "平均库仑效率 {ce:.4f}% · {cycles} 圈\n"
                "Q_T {qt:.6f} mAh（工步 {qt_step}，实测）\n"
                "Q_C {qc:.6f} mAh（工步 {qc_step}，设定）\n"
                "Q_S {qs:.6f} mAh（工步 {qs_step}，实测至 {cutoff:g} V）\n"
                "移除初始搁置 {rest:g} s · 曲线时长 {duration:.3f} h\n"
                "Origin 项目：{project}\n预览：{preview}",
                "Average coulombic efficiency {ce:.4f}% · {cycles} cycles\n"
                "Q_T {qt:.6f} mAh (step {qt_step}, measured)\n"
                "Q_C {qc:.6f} mAh (step {qc_step}, programmed)\n"
                "Q_S {qs:.6f} mAh (step {qs_step}, measured to {cutoff:g} V)\n"
                "Initial rest removed {rest:g} s · duration {duration:.3f} h\n"
                "Origin project: {project}\nPreview: {preview}",
            ).format(ce=result.ce_percent, cycles=result.cycles, qt=result.qt_mah,
                     qt_step=result.qt_program_step, qc=result.qc_mah, qc_step=result.qc_program_step,
                     qs=result.qs_mah, qs_step=result.qs_program_step, cutoff=result.qs_cutoff_v,
                     rest=result.removed_rest_s, duration=result.duration_h, project=project, preview=preview)
        )

    def _failed(self, message: str) -> None:
        self.status.setText(tr('处理或导出失败。', 'Analysis or export failed.'))
        self._error(message)

    def _finished(self) -> None:
        worker = self.worker
        self.worker = None
        self.inputs.setEnabled(True)
        self.run_button.setEnabled(True)
        if worker is not None:
            worker.deleteLater()

    def _error(self, message: str) -> None:
        QMessageBox.warning(self, "Aurbach CE", message)

    def show_preview(self) -> None:
        if self.preview_path is None:
            return
        pixmap = QPixmap(str(self.preview_path))
        if pixmap.isNull():
            self._error(tr('无法读取预览图片。', 'Unable to read the preview image.'))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('Aurbach CE 预览', 'Aurbach CE preview'))
        screen = QApplication.primaryScreen()
        bounds = screen.availableGeometry() if screen is not None else None
        width = min(1200, int(bounds.width() * .9)) if bounds else 1000
        height = min(800, int(bounds.height() * .9)) if bounds else 700
        dialog.resize(width, height)
        layout = QVBoxLayout(dialog)
        scroll = QScrollArea(dialog)
        image = QLabel(scroll)
        image.setPixmap(pixmap.scaled(max(1, width - 50), max(1, height - 80),
                                      Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation))
        image.adjustSize()
        scroll.setWidget(image)
        layout.addWidget(scroll)
        dialog.exec()

    def reject(self) -> None:
        if self.worker is not None:
            self._error(tr('正在导出，请等待完成后再关闭窗口。', 'Wait for the export to finish before closing.'))
            return
        super().reject()

    def closeEvent(self, event) -> None:
        if self.worker is not None:
            self._error(tr('正在导出，请等待完成后再关闭窗口。', 'Wait for the export to finish before closing.'))
            event.ignore()
            return
        super().closeEvent(event)


class AurbachWorkspaceWorker(QThread):
    """Read a test and optionally export it in the same background operation."""

    analyzed = pyqtSignal(object)
    exported = pyqtSignal(str, str)
    failed = pyqtSignal(str)

    def __init__(self, source: Path, destination: Path | None, sample: str | None,
                 template: Path | None, area: float | None, parent: QWidget, limits=None, *, overwrite=False) -> None:
        super().__init__(parent)
        self.source = source
        self.destination = destination
        self.sample = sample
        self.template = template
        self.area = area
        self.limits = limits
        self.overwrite = overwrite

    def run(self) -> None:
        try:
            from aurbach_ce import process_ndax, export_origin_project

            result = process_ndax(self.source)
            self.analyzed.emit(result)
            if self.destination is not None:
                project, preview = export_origin_project(
                    self.destination, result, sample_name=self.sample,
                    template=self.template, area_cm2=self.area, limits=self.limits, overwrite=self.overwrite,
                )
                self.exported.emit(str(project), str(preview))
        except Exception as exc:
            self.failed.emit(str(exc) or repr(exc))


class AurbachWorkspace(QWidget):
    """Embedded Aurbach analysis with separate curve, result, and export views."""

    availability_changed = pyqtSignal()
    file_state_changed = pyqtSignal(str, str, object)

    # These controls use the same dialogs and preview as the legacy interface.
    _browse_row = AurbachDialog._browse_row
    choose_source = AurbachDialog.choose_source
    choose_template = AurbachDialog.choose_template
    choose_destination = AurbachDialog.choose_destination
    _error = AurbachDialog._error
    show_preview = AurbachDialog.show_preview

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.worker: AurbachWorkspaceWorker | None = None
        self.preview_path: Path | None = None
        self._origin_paths = {}
        self.result = None
        self._source_path: Path | None = None
        self._result_source: Path | None = None
        self._work_source: Path | None = None
        self._exporting = False
        self._outputs: tuple[str, ...] = ()
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        source_row = QHBoxLayout()
        self.source_input = QLineEdit()
        self.source_input.setReadOnly(True)
        self.source_input.setPlaceholderText(tr('选择 Neware NDAX 文件', 'Choose a Neware NDAX file'))
        self.source_button = QPushButton(tr('选择文件…', 'Choose file…'))
        self.source_button.clicked.connect(self.choose_source)
        source_row.addWidget(self.source_input, 1)
        source_row.addWidget(self.source_button)
        layout.addLayout(source_row)
        self.source_input.hide()
        self.source_button.hide()

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        curve_page = QWidget()
        curve_layout = QHBoxLayout(curve_page)
        curve_layout.setContentsMargins(10, 10, 10, 10)
        curve_layout.setSpacing(12)
        plot_panel = QWidget()
        plot_layout = QVBoxLayout(plot_panel)
        plot_layout.setContentsMargins(0, 0, 0, 0)
        plot_layout.setSpacing(6)
        self.figure = Figure(constrained_layout=True)
        self.canvas = TafelFigureCanvas(self.figure)
        self.axes = self.figure.add_subplot(111)
        self.toolbar = TafelNavigationToolbar(self.canvas, self)
        plot_layout.addWidget(self.toolbar)
        plot_layout.addWidget(self.canvas, 1)
        curve_layout.addWidget(plot_panel, 1)

        self.inputs = QGroupBox(tr('分析参数', 'Analysis parameters'))
        self.inputs.setMinimumWidth(200)
        self.inputs.setMaximumWidth(252)
        parameters = QVBoxLayout(self.inputs)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.sample_input = QLineEdit()
        self.sample_input.setPlaceholderText(tr('可选，默认使用文件名', 'Optional; defaults to filename'))
        self.area_input = QLineEdit()
        self.area_input.setPlaceholderText(tr('可选，用于图件标注', 'Optional; used for plot labels'))
        form.addRow(tr('样品名称', 'Sample name'), self.sample_input)
        form.addRow(tr('电极面积 (cm²)', 'Electrode area (cm²)'), self.area_input)
        parameters.addLayout(form)
        self.analyze_button = QPushButton(tr('分析并绘图', 'Analyze and plot'))
        style_button(self.analyze_button, "primary")
        self.analyze_button.clicked.connect(self.start_analysis)
        self.analyze_button.hide()
        self.analyze_export_button = QPushButton(tr('处理并导出 Origin…', 'Analyze and export to Origin…'))
        self.analyze_export_button.clicked.connect(self.start_export)
        self.analyze_export_button.hide()
        self.status = QLabel(tr('选择文件后开始分析。', 'Choose a file to begin analysis.'))
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status.setObjectName("resultCard")
        plot_layout.addWidget(self.status)
        parameters.addStretch(1)
        curve_layout.addWidget(self.inputs)
        self.tabs.addTab(curve_page, tr('曲线与参数', 'Curve and parameters'))

        result_page = QWidget()
        result_layout = QVBoxLayout(result_page)
        result_layout.setContentsMargins(14, 16, 14, 14)
        self.result_label = QLabel(tr('分析完成后显示计算结果和工步依据。', 'Results and step details appear after analysis.'))
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.result_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        result_layout.addWidget(self.result_label)
        result_layout.addStretch(1)
        self.tabs.addTab(result_page, tr('结果', 'Results'))

        export_page = QWidget()
        export_layout = QVBoxLayout(export_page)
        export_layout.setContentsMargins(14, 16, 14, 14)
        self.export_inputs = QGroupBox(tr('导出设置', 'Export settings'))
        export_form = QFormLayout(self.export_inputs)
        self.template_input = QLineEdit()
        self.template_input.setPlaceholderText(tr('留空使用内置论文样式', 'Leave blank for the built-in thesis style'))
        self.destination_input = QLineEdit()
        self.destination_input.setPlaceholderText(tr('选择保存位置', 'Choose a save location'))
        export_form.addRow(tr('Origin 模板', 'Origin template'), self._browse_row(self.template_input, self.choose_template))
        export_form.addRow(tr('输出项目', 'Output project'), self._browse_row(self.destination_input, self.choose_destination))
        export_layout.addWidget(self.export_inputs)
        output_hint = QLabel(tr('导出可编辑的 Origin 工程和同名 PNG 预览。', 'Export an editable Origin project and matching PNG preview.'))
        output_hint.setWordWrap(True)
        export_layout.addWidget(output_hint)
        self.run_button = QPushButton(tr('处理并导出 Origin', 'Analyze and export to Origin'))
        style_button(self.run_button, "primary")
        self.run_button.clicked.connect(self.start_export)
        export_layout.addWidget(self.run_button)
        self.export_status = QLabel(tr('尚未导出。', 'Not yet exported.'))
        self.export_status.setWordWrap(True)
        self.export_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        export_layout.addWidget(self.export_status)
        self.preview_button = QPushButton(tr('查看导出预览', 'View exported preview'))
        self.preview_button.setEnabled(False)
        self.preview_button.clicked.connect(self.show_preview)
        export_layout.addWidget(self.preview_button)
        export_layout.addStretch(1)
        from tafel_ui import add_inspector_toggle
        add_inspector_toggle(self.tabs, self.inputs)
        self.tabs.addTab(export_page, tr('导出', 'Export'))
        self._redraw()

    def set_source_path(self, path: Path) -> bool:
        if not self._select_source(path):
            return False
        if self.result is None and self.worker is None:
            self.start_analysis()
        return True

    def _select_source(self, path: Path) -> bool:
        if self.worker is not None:
            self._error(tr('正在处理，请等待完成后再更换文件。', 'Wait for the current operation before changing files.'))
            return False
        source = Path(path).resolve()
        if self._source_path == source:
            return True
        self._source_path = source
        self._result_source = None
        self.result = None
        self._outputs = ()
        self.preview_path = None
        self.source_input.show()
        self.source_button.show()
        self.source_input.setText(str(source))
        self.sample_input.setText(source.stem)
        self.sample_input.setCursorPosition(0)
        self.sample_input.setToolTip(source.stem)
        self.area_input.clear()
        self.destination_input.setText(str(self._origin_paths.get(source, "")))
        self.preview_button.setEnabled(False)
        self.status.setText(tr("待分析", "Ready to analyze"))
        self.result_label.setText(tr('分析完成后显示计算结果和工步依据。', 'Results and step details appear after analysis.'))
        self.export_status.setText(tr('尚未导出。', 'Not yet exported.'))
        self.tabs.setCurrentIndex(0)
        self._redraw()
        self.file_state_changed.emit(str(source), "待分析", ())
        return True

    def show_export_settings(self) -> None:
        self.tabs.setCurrentIndex(2)

    def _redraw(self) -> None:
        self.axes.clear()
        self.axes.set_xlabel(tr("总时间 (h)", "Time (h)"))
        self.axes.set_ylabel(tr("电压 (V)", "Voltage (V)"))
        if self.result is None:
            message = self.status.text() if self._source_path else tr("导入 NDAX 后查看时间–电压曲线", "Import NDAX to view the time–voltage curve")
            self.axes.text(0.5, 0.5, message, transform=self.axes.transAxes,
                           ha="center", va="center", color="#64748b")
        else:
            self.axes.plot(self.result.time_s / 3600, self.result.voltage_v,
                           color="#c36537", linewidth=1.4)
            self.axes.set_xlim(left=0)
        self.axes.spines[['top', 'right']].set_visible(False)
        self.axes.grid(True, axis="y", color="#dce6e1", linewidth=0.7)
        self.canvas.draw_idle()

    def _source(self) -> Path | None:
        source = self._source_path
        if source is None or not source.is_file() or source.suffix.lower() != ".ndax":
            self._error(tr('请选择存在的 .ndax 文件。', 'Choose an existing .ndax file.'))
            return None
        return source

    def _export_settings(self) -> tuple[Path, Path | None, float | None, bool] | None:
        template_text = self.template_input.text().strip()
        template = Path(template_text) if template_text else None
        if template is not None and (not template.is_file() or template.suffix.lower() != ".otpu"):
            self._error(tr('请选择存在的 .otpu 模板，或留空使用内置模板。', 'Choose an existing .otpu template or leave blank to use the built-in template.'))
            return None
        area_text = self.area_input.text().strip()
        area = None
        if area_text:
            try:
                area = float(area_text)
                if not math.isfinite(area) or area <= 0:
                    raise ValueError
            except ValueError:
                self._error(tr('电极面积必须为正的有限数值，或留空。', 'Electrode area must be a positive finite number, or blank.'))
                return None
        if not self.destination_input.text().strip():
            self.choose_destination()
        output = self.destination_input.text().strip()
        if not output:
            return None
        destination = normalize_destination(output)
        if str(destination) != output:
            self.destination_input.setText(str(destination))
        if not destination.parent.is_dir():
            self._error(tr('输出目录不存在。', 'The output directory does not exist.'))
            return None
        overwrite = confirm_origin_output(self, destination)
        if overwrite is None:
            return None
        return destination, template, area, overwrite

    def start_analysis(self) -> None:
        if self.worker is not None:
            return
        source = self._source()
        if source is not None:
            self._start_worker(source, None, None, None)

    def start_export(self) -> None:
        if self.worker is not None:
            return
        source = self._source()
        if source is None:
            return
        settings = self._export_settings()
        if settings is not None:
            self._start_worker(source, *settings)

    def _start_worker(self, source: Path, destination: Path | None,
                      template: Path | None, area: float | None, overwrite=False) -> None:
        self._work_source = source
        self._exporting = destination is not None
        self.result = None
        self._result_source = None
        self._outputs = ()
        self.preview_path = None
        self.preview_button.setEnabled(False)
        self.result_label.setText(tr('分析完成后显示计算结果和工步依据。', 'Results and step details appear after analysis.'))
        self.export_status.setText(tr('尚未导出。', 'Not yet exported.'))
        self.source_button.setEnabled(False)
        self.inputs.setEnabled(False)
        self.export_inputs.setEnabled(False)
        self.run_button.setEnabled(False)
        self.status.setText(tr('正在处理 NDAX，请稍候…', 'Processing NDAX…'))
        if self._exporting:
            self.export_status.setText(tr('正在处理并导出 Origin，请稍候…', 'Processing data and exporting to Origin…'))
        self.file_state_changed.emit(str(source), "处理中", self._outputs)
        worker = AurbachWorkspaceWorker(
            source, destination, self.sample_input.text().strip() or None, template, area, self, self.canvas.plot_limits,
            overwrite=overwrite,
        )
        self.worker = worker
        self._redraw()
        self.availability_changed.emit()
        worker.analyzed.connect(self._analyzed)
        worker.exported.connect(self._exported)
        worker.failed.connect(self._failed)
        worker.finished.connect(self._finished)
        worker.start()

    def _analyzed(self, result: object) -> None:
        self.result = result
        self._result_source = self._work_source
        self._redraw()
        self._show_result_details(result)
        self.status.setText(tr("平均 CE　{ce:.4f}%　·　初始搁置 {rest:g} s",
                               "Average CE　{ce:.4f}%　·　Initial rest {rest:g} s").format(ce=result.ce_percent, rest=result.removed_rest_s))
        self.file_state_changed.emit(str(self._work_source), "已分析", self._outputs)

    def retranslate_language(self):
        limits = self.axes.get_xlim(), self.axes.get_ylim()
        self._redraw()
        if self.result is not None:
            self.axes.set_xlim(limits[0])
            self.axes.set_ylim(limits[1])
            self._show_result_details(self.result)

    def _show_result_details(self, result):
        self.result_label.setText(
            tr(
                "平均库仑效率  {ce:.4f}%\n完成循环  {cycles} 圈\n\n"
                "Q_T  {qt:.6f} mAh  ·  工步 {qt_step}，储锂实测\n"
                "Q_C  {qc:.6f} mAh  ·  工步 {qc_step}，循环设定\n"
                "Q_S  {qs:.6f} mAh  ·  工步 {qs_step}，实测至 {cutoff:g} V\n\n"
                "初始搁置  {rest:g} s\n曲线时长  {duration:.3f} h",
                "Average coulombic efficiency  {ce:.4f}%\nCompleted cycles  {cycles}\n\n"
                "Q_T  {qt:.6f} mAh  ·  step {qt_step}, reservoir measured\n"
                "Q_C  {qc:.6f} mAh  ·  step {qc_step}, cycle programmed\n"
                "Q_S  {qs:.6f} mAh  ·  step {qs_step}, measured to {cutoff:g} V\n\n"
                "Initial rest  {rest:g} s\nCurve duration  {duration:.3f} h",
            ).format(ce=result.ce_percent, cycles=result.cycles, qt=result.qt_mah,
                     qt_step=result.qt_program_step, qc=result.qc_mah, qc_step=result.qc_program_step,
                     qs=result.qs_mah, qs_step=result.qs_program_step, cutoff=result.qs_cutoff_v,
                     rest=result.removed_rest_s, duration=result.duration_h)
        )

    def _exported(self, project: str, preview: str) -> None:
        self._outputs = (project, preview)
        self._origin_paths[self._work_source] = Path(project)
        self.destination_input.setText(project)
        self.preview_path = Path(preview)
        self.preview_button.setEnabled(self.preview_path.is_file())
        self.export_status.setText(tr("Origin 项目：{project}\n预览：{preview}",
                                      "Origin project: {project}\nPreview: {preview}").format(project=project, preview=preview))
        self.status.setText(tr("导出完成 · 平均库仑效率 {ce:.4f}%",
                               "Export complete · average coulombic efficiency {ce:.4f}%").format(ce=self.result.ce_percent))
        self.file_state_changed.emit(str(self._work_source), "已导出", self._outputs)

    def _failed(self, message: str) -> None:
        exporting = self._exporting and self._result_source == self._work_source
        action = "导出" if exporting else "分析"
        self.status.setText(tr("导出失败。", "Export failed.") if exporting else tr("分析失败。", "Analysis failed."))
        if self._exporting:
            self.export_status.setText(tr("导出失败：{message}", "Export failed: {message}").format(message=message)
                                       if exporting else tr("分析失败：{message}", "Analysis failed: {message}").format(message=message))
        self.file_state_changed.emit(str(self._work_source), f"{action}失败：{message}", self._outputs)
        self._error(message)

    def _finished(self) -> None:
        worker = self.worker
        self.worker = None
        self._redraw()
        self.source_button.setEnabled(True)
        self.inputs.setEnabled(True)
        self.export_inputs.setEnabled(True)
        self.run_button.setEnabled(True)
        self.availability_changed.emit()
        if worker is not None:
            worker.deleteLater()
