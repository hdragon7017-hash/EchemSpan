"""Inline, read-only preview of PNG files exported by Origin."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtGui import QImageReader, QPixmap
from PyQt6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from i18n import tr


class OriginPreviewPane(QWidget):
    """Show one of the supplied PNGs, fitted to the viewport or at 100%."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pixmap = QPixmap()
        self._fit = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(10)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.selector = QComboBox()
        self.selector.setProperty('userDataCombo', True)
        self.selector.currentIndexChanged.connect(self._load_selected)
        controls.addWidget(self.selector, 1)
        self.fit_button = QPushButton(tr('适应窗口', 'Fit to window'))
        self.fit_button.setCheckable(True)
        self.fit_button.setChecked(True)
        self.fit_button.clicked.connect(lambda: self._set_fit(True))
        controls.addWidget(self.fit_button)
        self.actual_button = QPushButton(tr('原始大小', 'Actual size'))
        self.actual_button.setCheckable(True)
        self.actual_button.clicked.connect(lambda: self._set_fit(False))
        controls.addWidget(self.actual_button)
        layout.addLayout(controls)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setStyleSheet("QScrollArea { background: #ECEFF3; border: 1px solid #E4E7EC; border-radius: 12px; }")
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.scroll.setWidget(self.image)
        layout.addWidget(self.scroll, 1)
        self._show_empty()

    def set_paths(self, paths):
        """Replace the current set; paths may contain PNG and non-PNG outputs."""
        values = []
        seen = set()
        if isinstance(paths, (str, Path)):
            paths = (paths,)
        for value in paths or ():
            if not value:
                continue
            path = Path(value)
            key = str(path)
            if path.suffix.lower() == '.png' and key not in seen:
                values.append(path)
                seen.add(key)
        with QSignalBlocker(self.selector):
            self.selector.clear()
            for path in values:
                self.selector.addItem(path.name, str(path))
                self.selector.setItemData(self.selector.count() - 1, str(path), Qt.ItemDataRole.ToolTipRole)
        self.selector.setVisible(len(values) > 1)
        self._load_selected()

    def _load_selected(self, *_):
        name = self.selector.currentData()
        self._pixmap = QPixmap.fromImage(QImageReader(str(name)).read()) if name else QPixmap()
        self.image.setToolTip(str(name) if name else '')
        self.fit_button.setEnabled(not self._pixmap.isNull())
        self.actual_button.setEnabled(not self._pixmap.isNull())
        if self._pixmap.isNull():
            self._show_empty(missing=bool(name))
        else:
            self._render()

    def refresh(self):
        self._load_selected()

    def _show_empty(self, missing=False):
        self.image.clear()
        self.image.setText(tr('无法读取预览图片。', 'Cannot read the preview image.') if missing else
                           tr('导出 Origin 工程后，图片将在此显示。', 'The image will appear here after Origin export.'))
        self.image.resize(440, 100)
        self.fit_button.setEnabled(False)
        self.actual_button.setEnabled(False)
        if self.selector.count() == 0:
            self.selector.hide()

    def _set_fit(self, fit):
        self._fit = fit
        self.fit_button.setChecked(fit)
        self.actual_button.setChecked(not fit)
        if not self._pixmap.isNull():
            self._render()

    def _render(self):
        pixmap = self._pixmap
        if self._fit:
            bounds = self.scroll.viewport().size()
            if bounds.width() > 0 and bounds.height() > 0:
                pixmap = pixmap.scaled(bounds, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
        self.image.setPixmap(pixmap)
        self.image.resize(pixmap.size())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit and not self._pixmap.isNull():
            self._render()

    def retranslate_language(self):
        """Refresh dynamic empty-state text without changing the chosen image."""
        if self._pixmap.isNull():
            self._show_empty(missing=bool(self.selector.currentData()))
