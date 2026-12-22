"""Shared presentation layer for the desktop Tafel analyser.

This module only styles Qt widgets.  It deliberately has no dependency on the
analysis, import, fitting, or export code so visual changes cannot change a
calculation result.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QDir, Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication, QDoubleSpinBox, QPushButton, QTabWidget, QWidget


APP_STYLE = """
QWidget {
    color: #101828;
    font-family: "Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", sans-serif;
    font-size: 9.5pt;
}
QMainWindow, QDialog {
    background: #F3F6F9;
}

/* Unified Obsidian Menu Bar matching the Obsidian navigation rail */
QMenuBar {
    background: #102237;
    color: #D1DCE8;
    border: 0;
    border-bottom: 1px solid #223B52;
    padding: 3px 10px;
    spacing: 2px;
}
QMenuBar::item {
    padding: 4px 10px;
    background: transparent;
    border-radius: 5px;
    color: #D1DCE8;
}
QMenuBar::item:selected, QMenuBar::item:pressed {
    background: #22435C;
    color: #F9FAFB;
}

/* Elevated surfaces & cards */
QWidget#sidePanel, QWidget#trendSummary {
    background: #FFFFFF;
    border: 1px solid #DCE4EB;
    border-radius: 12px;
}
QFrame#plotCard {
    background: #FFFFFF;
    border: 1px solid #DCE4EB;
    border-radius: 12px;
}
QWidget#sampleInspector, QWidget#mainControlPanel {
    background: #F8FAFC;
    border: 1px solid #DCE4EB;
    border-radius: 10px;
}
QLabel#sectionHint {
    color: #667085;
    font-size: 8.5pt;
}
QLabel#statusCard, QLabel#sourceCard {
    background: #FFFFFF;
    border: 1px solid #DCE4EB;
    border-radius: 8px;
    color: #344054;
    padding: 7px 10px;
}
QLabel#resultCard {
    background: #F2FAF9;
    border: 1px solid #C6E5E2;
    border-left: 3px solid #08766F;
    border-radius: 8px;
    color: #0B4F4F;
    font-weight: 600;
    padding: 8px 12px;
}
QLabel#plotCoordinates {
    color: #8492A6;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 8.5pt;
    padding-right: 6px;
}

/* Refined GroupBox cards */
QGroupBox {
    background: #F8FAFC;
    border: 1px solid #DCE4EB;
    border-radius: 10px;
    margin-top: 10px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: #344054;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: #667085;
    font-size: 8.5pt;
    font-weight: 600;
}

/* Precision Buttons */
QPushButton {
    background: #FFFFFF;
    border: 1px solid #D0D5DD;
    border-radius: 7px;
    min-height: 30px;
    padding: 2px 12px;
    color: #1D2939;
    font-weight: 500;
}
QPushButton:hover {
    background: #F4F6F9;
    border-color: #B8C2CE;
}
QPushButton:pressed {
    background: #EAEFF4;
    border-color: #98A2B3;
}
QPushButton:focus {
    border: 2px solid #08766F;
    padding: 1px 11px;
}
QPushButton:checked {
    background: #E8F4F4;
    color: #08766F;
    border-color: #8FCAC5;
    font-weight: 600;
}
QPushButton:disabled {
    background: #F2F4F7;
    border-color: #DCE4EB;
    color: #98A2B3;
}
QPushButton[kind="primary"] {
    background: #08766F;
    border-color: #08766F;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton[kind="primary"]:hover {
    background: #0B5858;
    border-color: #0B5858;
}
QPushButton[kind="primary"]:pressed {
    background: #084646;
    border-color: #084646;
}
QPushButton[kind="accent"] {
    background: #127B7B;
    border-color: #127B7B;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton[kind="accent"]:hover {
    background: #0D6464;
    border-color: #0D6464;
}
QPushButton[kind="export"] {
    background: #EDF7F6;
    border-color: #B6DCD8;
    color: #0D5959;
    font-weight: 600;
}
QPushButton[kind="export"]:hover {
    background: #DFF1EF;
    border-color: #8FCAC5;
}
QPushButton[kind="ghost"] {
    background: transparent;
    border-color: transparent;
    color: #475467;
}
QPushButton[kind="ghost"]:hover {
    background: #EEF1F5;
    color: #101828;
}
QPushButton[kind="primary"]:disabled, QPushButton[kind="accent"]:disabled,
QPushButton[kind="export"]:disabled {
    background: #F2F4F7;
    border-color: #DCE4EB;
    color: #98A2B3;
}
QPushButton::menu-indicator {
    width: 10px;
    height: 10px;
    subcontrol-position: right center;
    right: 8px;
}

/* Inputs & Pickers */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QListWidget {
    background: #F4F6F9;
    border: 1px solid #DCE1E8;
    border-radius: 7px;
    min-height: 27px;
    padding: 1px 8px;
    color: #101828;
    selection-background-color: #C2E5E2;
    selection-color: #083D3D;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {
    background: #FFFFFF;
    border-color: #B8C2CE;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus {
    background: #FFFFFF;
    border: 2px solid #08766F;
    padding: 0 7px;
}
QLineEdit:read-only {
    background: #F8F9FB;
    color: #475467;
}
QComboBox::drop-down {
    width: 22px;
    border: 0;
}
QComboBox::down-arrow, QPushButton::menu-indicator {
    image: url(echemglyph:down.svg);
    width: 11px;
    height: 11px;
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: url(echemglyph:up.svg);
    width: 9px;
    height: 9px;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    image: url(echemglyph:down.svg);
    width: 9px;
    height: 9px;
}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {
    width: 17px;
    border: 0;
    border-left: 1px solid #DCE4EB;
    background: transparent;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
    background: #EAEFF4;
}
QComboBox QAbstractItemView {
    background: #FFFFFF;
    border: 1px solid #D0D5DD;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: #E8F4F4;
    selection-color: #0B4F4F;
    outline: 0;
}

/* Checkboxes */
QCheckBox {
    spacing: 7px;
    color: #344054;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #B8C2CE;
    border-radius: 4px;
    background: #FFFFFF;
}
QCheckBox::indicator:hover {
    border-color: #08766F;
}
QCheckBox::indicator:checked {
    image: url(echemglyph:check.svg);
    background: #08766F;
    border-color: #08766F;
}

/* Data Tables */
QTableWidget {
    background: #FFFFFF;
    alternate-background-color: #F8FAFC;
    border: 1px solid #DCE4EB;
    border-radius: 10px;
    gridline-color: #F1F3F6;
    selection-background-color: #E8F4F4;
    selection-color: #0B4F4F;
    outline: 0;
}
QTableWidget::item {
    padding: 4px 6px;
}
QHeaderView::section {
    background: #F8F9FB;
    border: 0;
    border-bottom: 1px solid #DCE4EB;
    padding: 7px 8px;
    font-weight: 600;
    font-size: 8.5pt;
    color: #667085;
}

/* Slim Scrollbars */
QScrollArea {
    border: 0;
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #CBD3DE;
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #98A2B3;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0;
}
QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #CBD3DE;
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #98A2B3;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0;
}

/* Context Menus */
QMenu {
    background: #FFFFFF;
    border: 1px solid #DCE1E8;
    border-radius: 8px;
    padding: 5px;
}
QMenu::item {
    padding: 7px 26px 7px 12px;
    border-radius: 6px;
    color: #1D2939;
}
QMenu::item:selected {
    background: #E8F4F4;
    color: #0B4F4F;
}
QMenu::separator {
    height: 1px;
    background: #EAECEF;
    margin: 4px 8px;
}

/* Precision Plot Toolbar */
QToolBar#plotToolbar, QToolBar {
    background: #FCFDFE;
    border: 0;
    border-bottom: 1px solid #F0F2F5;
    spacing: 2px;
    padding: 3px 6px;
}
QToolBar#plotToolbar QToolButton, QToolButton {
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px;
    background: transparent;
}
QToolBar#plotToolbar QToolButton:hover, QToolButton:hover {
    background: #EEF1F5;
}
QToolBar#plotToolbar QToolButton:checked, QToolButton:checked {
    background: #E8F4F4;
    border-color: #B6DCD8;
}

QStatusBar {
    background: #F3F6F9;
    border-top: 1px solid #DCE4EB;
    color: #667085;
}

/* Segmented Pill-Style Tabs */
QTabWidget::pane {
    background: #FFFFFF;
    border: 1px solid #DCE4EB;
    border-radius: 12px;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: #475467;
    padding: 6px 14px;
    margin: 0 3px 6px 0;
    border: 1px solid transparent;
    border-radius: 7px;
    font-weight: 500;
}
QTabBar::tab:selected {
    background: #DBEFED;
    color: #08635F;
    border: 1px solid #C2E4E0;
    font-weight: 600;
}
QTabBar::tab:hover:!selected {
    background: #EAEFF4;
    color: #101828;
}

QWidget#rangeButtons QPushButton { padding: 1px 5px; }
QWidget#mainControlPanel QLineEdit, QWidget#mainControlPanel QDoubleSpinBox,
QWidget#mainControlPanel QComboBox, QWidget#sampleInspector QLineEdit {
    background: #FFFFFF;
}
QPushButton#inspectorToggle {
    min-height: 26px;
    padding: 2px 8px;
    min-width: 84px;
    margin-bottom: 6px;
    border-radius: 7px;
    font-size: 9pt;
}

QToolTip {
    color: #F9FAFB;
    background: #102237;
    border: 1px solid #2A313E;
    border-radius: 6px;
    padding: 5px 8px;
}
"""


class NoWheelDoubleSpinBox(QDoubleSpinBox):
    """Prevent incidental wheel movement from changing scientific inputs."""

    def wheelEvent(self, event) -> None:
        event.ignore()


def install_application_style() -> None:
    """Install the shared desktop theme once an application exists."""
    app = QApplication.instance()
    if app is None:
        return
    if getattr(app, "_tafel_theme_installed", False):
        return
    QDir.addSearchPath("echemglyph", str(Path(__file__).resolve().parent / "design" / "Controls"))
    app.setStyleSheet(APP_STYLE)
    app.setFont(QFont("Segoe UI", 9))
    setattr(app, "_tafel_theme_installed", True)


def style_window(window: QWidget, panel: QWidget | None = None) -> None:
    """Mark a window and optional controls panel for the common surface style."""
    install_application_style()
    window.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    if panel is not None:
        panel.setObjectName("sidePanel")
        panel.setContentsMargins(10, 10, 10, 10)


def style_button(button: QPushButton, kind: str = "secondary", tooltip: str = "") -> None:
    """Give a button a semantic visual role without changing its action."""
    button.setProperty("kind", kind)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if tooltip:
        button.setToolTip(tooltip)


def style_status(label: QWidget, role: str = "status") -> None:
    """Use concise cards for feedback, source details, and calculated results."""
    label.setObjectName({"source": "sourceCard", "result": "resultCard"}.get(role, "statusCard"))


def add_inspector_toggle(tabs: QTabWidget, inspector: QWidget) -> None:
    from i18n import tr
    toggle = QPushButton(tr("参数面板", "Parameters"))
    toggle.setObjectName("inspectorToggle")
    toggle.setCheckable(True)
    toggle.setChecked(True)
    toggle.setCursor(Qt.CursorShape.PointingHandCursor)
    toggle.setAccessibleName(tr("显示或收起参数面板", "Show or hide parameters"))
    toggle.setToolTip(toggle.accessibleName())
    toggle.toggled.connect(inspector.setVisible)
    inspector.setProperty("analysisInspector", True)
    inspector._inspector_toggle = toggle
    tabs.setCornerWidget(toggle, Qt.Corner.TopRightCorner)
    tabs.currentChanged.connect(lambda index: toggle.setVisible(index == 0))
