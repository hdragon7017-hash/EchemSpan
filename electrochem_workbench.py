"""Native navigation shell for the electrochemistry analysis workbench.

Scientific operations and importing remain owned by the host/workspaces.
"""
from __future__ import annotations

from i18n import tr
from tafel_help import APP_NAME

import os
from pathlib import Path
from typing import Iterable

from PyQt6.QtCore import QByteArray, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QApplication, QAbstractItemView, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)


# Vector glyphs remain crisp at desktop scaling levels and in the compact rail.
_GLYPHS = {
    'home': 'M3 4h7v7H3z M14 4h7v7h-7z M3 15h7v6H3z M14 15h7v6h-7z',
    'files': 'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
    'templates': 'M4 4h16v16H4z M4 9h16 M10 9v11',
    'tafel': 'M3 6l9 11 9-10 M7 10l5 7 5-7',
    'aurbach': 'M2 10l2.5 7 2.5-11 2.5 10 2.5-9 2.5 9 2.5-8 2.5 6 2.5-9',
    'long_ce': 'M2 7l3-2 3 1 3-1 3 1 3 1 2 4 3 7',
    'cycle_profiles': 'M2 18c3-5 13-2 19-11 M2 12c3-5 12-1 18-9',
    'symmetric': 'M2 12h2l1.6-5.5 2.4 11 2.4-11 2.4 11 2.4-11 1.6 5.5H22',
    'full': 'M3 7h15a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H3a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z M22 10v4 M7 10v4 M11 10v4',
    'import': 'M12 3v12 M7 10l5 5 5-5 M4 16v4h16v-4',
    'upload': 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4 M17 8l-5-5-5 5 M12 3v12',
    'back': 'M19 12H5 M12 19l-7-7 7-7',
    'axes': 'M4 4v16h16 M8 14h9 M8 9h5',
    'preview': 'M4 4h16v16H4z M8.5 9.5a1.2 1.2 0 1 0 0-2.4 1.2 1.2 0 0 0 0 2.4z M20 15l-5-5-9 10',
}

_METHOD_TILE_PALETTE = {
    'tafel': ('#6D28D9', '#F3EEFE'),
    'aurbach': ('#C35B32', '#FDF0EB'),
    'long_ce': ('#1D5BD6', '#EBF2FF'),
    'cycle_profiles': ('#0F6E6E', '#E8F4F4'),
    'symmetric_cycle': ('#1E4E5F', '#EAF3F6'),
}


def _glyph_pixmap(name, color, tile=False, tile_bg='#E8F4F4'):
    path = _GLYPHS[name]
    backing = f'<rect x="1" y="1" width="30" height="30" rx="8" fill="{tile_bg}"/>' if tile else ''
    viewbox = '0 0 32 32' if tile else '0 0 24 24'
    transform = ' transform="translate(4 4)"' if tile else ''
    drawing = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{viewbox}">{backing}'
        f'<path{transform} d="{path}" stroke="{color}" stroke-width="1.75" fill="none" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    pixmap = QPixmap(96, 96)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(drawing.encode())).render(painter)
    painter.end()
    return pixmap


def _glyph(name, color, tile=False, tile_bg='#E8F4F4', active_color=None):
    icon = QIcon(_glyph_pixmap(name, color, tile=tile, tile_bg=tile_bg))
    if active_color:
        active_pm = _glyph_pixmap(name, active_color, tile=tile, tile_bg=tile_bg)
        icon.addPixmap(active_pm, QIcon.Mode.Normal, QIcon.State.On)
        icon.addPixmap(active_pm, QIcon.Mode.Active, QIcon.State.On)
    return icon


def _analysis_methods():
    return (
        ('Tafel', 'CHI TXT / CSV', tr('极化曲线拟合', 'Polarization fit'), 'tafel'),
        ('Aurbach CE', 'Neware NDAX', tr('时间–电压与平均 CE', 'Time–voltage and average CE'), 'aurbach'),
        (tr('长循环 CE', 'Long-cycle CE'), tr('NDAX／CEX／循环汇总表', 'NDAX / CEX / cycle summary'),
         tr('循环号–CE 散点图', 'Cycle–CE scatter'), 'long_ce'),
        (tr('逐圈充放电', 'Cycle profiles'), 'NDAX / CEX',
         tr('电压–面容量曲线', 'Voltage–areal capacity'), 'cycle_profiles'),
    )


def _systems(methods):
    return {
        'half': (tr('半电池', 'Half-cell'), (
            *methods,
            (tr('成核过电位', 'Nucleation overpotential'), '', tr('沉积初期电位与成核过电位', 'Initial plating potential and nucleation overpotential'), ''),
            (tr('阻抗 EIS / Rct', 'EIS / Rct'), '', tr('Nyquist 图及界面阻抗', 'Nyquist plot and interfacial resistance'), ''),
            (tr('CV / ECSA 与活化过程', 'CV / ECSA and activation'), '', tr('伏安曲线与面积分析', 'Voltammetry and surface area analysis'), ''),
        )),
        'symmetric': (tr('对称电池', 'Symmetric cell'), (
            (tr('循环与极化', 'Cycling and polarization'), 'NDAX / CEX', tr('循环时间–电压', 'Cycling time–voltage'), 'symmetric_cycle'),
            (tr('倍率性能', 'Rate performance'), 'NDAX / CEX', tr('倍率测试时间–电压', 'Rate-test time–voltage'), 'symmetric_rate'),
        )),
        'full': (tr('全电池', 'Full cell'), (
            (tr('长循环', 'Long cycling'), 'NDAX / CEX', tr('放电比容量与库仑效率', 'Discharge capacity and Coulombic efficiency'), 'full_cycling'),
            (tr('倍率性能', 'Rate performance'), 'NDAX / CEX', tr('循环号–放电比容量', 'Cycle number–discharge capacity'), 'full_rate'),
            (tr('阻抗 EIS', 'EIS'), '', tr('Nyquist 图及拟合参数', 'Nyquist plot and fit parameters'), ''),
            (tr('循环伏安 CV', 'Cyclic voltammetry (CV)'), '', tr('电流–电位曲线', 'Current–potential curve'), ''),
        )),
        'common': (tr('通用方法', 'General methods'), (methods[0],)),
    }

def _nav():
    return (('home', tr('工作台', 'Workbench')), ('files', tr('数据文件', 'Data files')), ('templates', tr('绘图模板', 'Plot templates')),
            ('half', tr('半电池', 'Half-cell')), ('symmetric', tr('对称电池', 'Symmetric cell')), ('full', tr('全电池', 'Full cell')),
            ('common', tr('通用方法', 'General methods')))

def _titles(systems):
    return {'home': tr('工作台', 'Workbench'), 'files': tr('数据文件', 'Data files'), 'templates': tr('绘图模板', 'Plot templates'),
               **{key: value[0] for key, value in systems.items()},
               'tafel': 'Tafel', 'aurbach': 'Aurbach CE', 'symmetric_cycle': tr('锂｜锂对称循环', 'Li–Li cycling'), 'long_ce': tr('半电池长循环 CE', 'Half-cell long-cycle CE'),
               'symmetric_rate': tr('对称电池倍率性能', 'Symmetric-cell rate performance'),
               'full_cycling': tr('全电池长循环', 'Full-cell cycling'),
               'full_rate': tr('全电池倍率性能', 'Full-cell rate performance')}

def _display_status(status: str) -> str:
    labels = {
        "待处理": "Pending", "待计算": "Pending", "待确认": "Needs confirmation", "待分析": "Ready to analyze",
        "处理中": "Processing", "读取中": "Reading", "已读取": "Loaded",
        "读取失败": "Read failed", "待确认活化": "Confirm activation", "已确认活化": "Activation confirmed",
        "已分析": "Analyzed", "已导出": "Exported", "成功": "Complete", "已计算": "Calculated",
        "拟合失败": "Fit failed", "计算失败": "Calculation failed", "结果已过期": "Recalculation needed",
        "导入失败": "Import failed", "不支持此格式": "Unsupported format",
        "文件不存在或不可读": "File missing or unreadable", "无法读取": "Cannot read",
    }
    if status in labels:
        return tr(status, labels[status])
    for prefix, english in (("分析失败：", "Analysis failed: "), ("导出失败：", "Export failed: ")):
        if status.startswith(prefix):
            return tr(status, english + status[len(prefix):])
    return status



class WorkbenchShell(QWidget):
    """Host-owned workspaces inside a native, method-neutral navigation shell."""

    def __init__(self, host, tafel_page: QWidget, aurbach_page: QWidget | None = None, long_ce_page: QWidget | None = None) -> None:
        super().__init__(host)
        self.setObjectName('WorkbenchShell')
        self.host = host
        self.current_page = 'home'
        self.records: list[dict] = []
        self._record_rows: dict[str, int] = {}
        self._syncing_files = False
        self._compact_workspace: bool | None = None
        self._inspector_visibility_before_compact: dict[int, bool] = {}
        self._nav_buttons: dict[str, QPushButton] = {}
        self._pages: dict[str, QWidget] = {}
        self.history = []
        self.route = 'home'
        self._detail_origin = 'half'
        self._methods = _analysis_methods()
        self._systems = _systems(self._methods)
        self._nav = _nav()
        self._titles = _titles(self._systems)
        self._build(tafel_page, aurbach_page, long_ce_page)
        self._apply_compact_workspace()
        self.show_page('home')

    def minimumSizeHint(self) -> QSize:
        """Let the adaptive canvas, not an off-screen page, set the window floor."""
        return QSize(720, 520)

    @staticmethod
    def _label(text: str, role: str = '') -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        if role:
            label.setObjectName(role)
        return label

    @staticmethod
    def _button(text: str, callback, role: str = 'secondary') -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(role)
        button.clicked.connect(lambda _checked=False: callback())
        return button

    @staticmethod
    def _panel() -> QFrame:
        panel = QFrame()
        panel.setObjectName('workbenchPanel')
        return panel

    @staticmethod
    def _scroll(content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setObjectName('workbenchScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        return scroll

    def _build(self, tafel_page: QWidget, aurbach_page: QWidget | None = None, long_ce_page: QWidget | None = None) -> None:
        self.setStyleSheet("""
            QWidget#workbenchContent, QWidget#WorkbenchShell { background: #F3F6F9; }
            QFrame#sidebar { background: #102237; border-right: 1px solid #152D44; }
            QFrame#sidebarDivider { background: #264055; }
            QLabel#brand { color: #F9FAFB; font-size: 16px; font-weight: 700; letter-spacing: 0.2px; }
            QLabel#brandSub { color: #9BAFC3; font-size: 10px; font-weight: 500; }
            QLabel#navGroup { color: #91A9BE; font-size: 11px; font-weight: 600; padding: 10px 10px 3px 10px; }
            QPushButton#navButton {
                color: #D1DCE8; text-align: left; border: 1px solid transparent;
                border-left: 3px solid transparent; border-radius: 7px;
                padding: 6px 9px; background: transparent; min-height: 26px; font-weight: 500;
            }
            QPushButton#navButton:hover { background: #192F47; color: #F2F4F7; }
            QPushButton#navButton:checked {
                background: #1D4053; color: #FFFFFF; border-left-color: #55E3CD; font-weight: 600;
            }
            QPushButton#navButton:focus { border-color: #2EBDB4; border-left-color: #2EBDB4; }
            QFrame#topBar { background: #FFFFFF; border-bottom: 1px solid #E4E7EC; }
            QPushButton#backButton {
                background: transparent; border: 1px solid #E4E7EC; border-radius: 7px; padding: 0;
            }
            QPushButton#backButton:hover { background: #F4F6F9; border-color: #C7D0DC; }
            QPushButton#backButton:pressed { background: #EAEFF4; }
            QPushButton#backButton:focus { border: 2px solid #0F6E6E; }
            QPushButton#backButton:disabled { background: transparent; border-color: transparent; }
            QPushButton#importMore, QPushButton#browseSystems { padding-right: 24px; }
            QPushButton#importMore::menu-indicator, QPushButton#browseSystems::menu-indicator {
                subcontrol-position: right center; right: 8px;
            }
            QLabel#topTitle { color: #101828; font-size: 16px; font-weight: 600; }
            QLabel#pageTitle { color: #101828; font-size: 19px; font-weight: 700; }
            QLabel#sectionTitle { color: #344054; font-size: 13px; font-weight: 600; }
            QLabel#muted { color: #667085; font-size: 12px; }
            QLabel#formatPill {
                background: #F1F4F8; color: #475467; border-radius: 9px;
                padding: 2px 8px; font-family: "Cascadia Mono", "Consolas", monospace;
                font-size: 10.5px; font-weight: 500;
            }
            QFrame#workbenchPanel { background: #FFFFFF; border: 1px solid #E4E7EC; border-radius: 12px; }
            QPushButton#methodLink {
                padding: 6px 9px; text-align: left; color: #14344D; font-weight: 600;
                border: 1px solid transparent; background: transparent; border-radius: 7px;
            }
            QPushButton#methodLink:hover { background: #EFF7F8; color: #076D68; }
            QPushButton#methodLink:focus { border-color: #16837F; }
            QLabel#fileCount {
                background: #E1EBF2; color: #38556E; padding: 3px 9px; font-size: 12px;
                border-radius: 9px; font-weight: 600;
            }
            QLabel#emptyFiles {
                background: white; border: 1px dashed #BECDD9; border-radius: 12px;
                font-size: 14px; padding: 30px; color: #4D6278;
            }
            QLineEdit { selection-background-color: #CBE9E6; }
            QLineEdit#fileFilter { background: white; padding: 4px 10px; }
            QFrame#plotPrompt { background: #FFFFFF; border: none; }
            QLabel#promptHeading { color: #1B344D; font-size: 17px; font-weight: 600; }
            QLabel#promptHint { color: #526A7F; font-size: 13px; margin-bottom: 7px; }
            QFrame#plotPrompt QPushButton {
                color: #096960; background: #EDFAF7; border: 1px solid #B6DCD7; padding: 2px 16px;
            }
            QFrame#plotPrompt QPushButton:hover { background: #D5F2EB; }
            QFrame#plotPrompt QPushButton:focus { border-color: #08766F; }
            QFrame#plotPrompt QPushButton:disabled { color: #8492A6; background: #F4F6F8; }
            QFrame#rowDivider { background: #EEF0F4; }
            QPushButton#primary {
                background: #0F6E6E; color: #FFFFFF; padding: 4px 14px;
                border: 1px solid #0F6E6E; border-radius: 7px; font-weight: 600;
            }
            QPushButton#primary:hover { background: #0B5858; border-color: #0B5858; }
            QPushButton#primary:pressed { background: #084646; border-color: #084646; }
            QPushButton#primary:disabled { background: #EAEFF4; color: #98A2B3; border-color: #DCE1E8; }
            QPushButton#topGhost {
                background: transparent; border: 1px solid transparent; color: #475467;
                padding: 2px 10px; border-radius: 7px; font-weight: 500;
            }
            QPushButton#topGhost:hover { background: #EEF1F5; color: #101828; }
            QPushButton#topGhost:checked {
                background: #E8F4F4; color: #0F6E6E; border-color: #B6DCD8; font-weight: 600;
            }
            QPushButton#link, QPushButton#quickTool {
                color: #235C69; font-weight: 600; padding: 2px 10px;
                border: 1px solid transparent; border-radius: 7px; background: transparent;
            }
            QPushButton#quickTool { color: #425871; font-weight: 500; }
            QPushButton#quickTool:hover, QPushButton#link:hover { background: #DEEDEF; color: #06575C; }
            QPushButton#quickTool:focus, QPushButton#link:focus { border-color: #07827E; }
            QLabel#heroTitle { color: #FCFFFF; font-size: 26px; font-weight: 700; }
            QLabel#heroHint { color: #D0E6ED; font-size: 14px; }
            QLabel#heroTypes { color: #B7D9DF; font-size: 11px; font-weight: 600; }
            QPushButton#dropAction {
                color: #0B3441; background: #73EFDA; font-size: 14px; font-weight: 700;
                border-radius: 8px; padding: 3px 17px; border: 2px solid transparent;
            }
            QPushButton#dropAction:hover { background: #A2F7E8; }
            QPushButton#dropAction:pressed { background: #50DAC3; }
            QPushButton#dropAction:focus { border-color: #FFFFFF; }
            QPushButton#browseSystems { background: transparent; color: #36526A; border-color: transparent; }
            QPushButton#browseSystems:hover { background: #E4EDF3; }
            QScrollArea#workbenchScroll { background: transparent; border: none; }
        """)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        sidebar = QFrame(self)
        sidebar.setObjectName('sidebar')
        self.sidebar = sidebar
        self._nav_sections = []
        self.system_tiles = []
        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(9, 16, 9, 10)
        nav.setSpacing(3)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(7)
        brand_icon = QLabel()
        brand_icon.setPixmap(QIcon(str(Path(__file__).parent / "prototype" / "icons" / "icon.ico")).pixmap(28, 28))
        brand_row.addSpacing(5)
        brand_row.addWidget(brand_icon)
        brand_col = QVBoxLayout()
        brand_col.setContentsMargins(0, 0, 0, 0)
        brand_col.setSpacing(0)
        self.brand = self._label(APP_NAME, 'brand')
        brand_col.addWidget(self.brand)
        brand_sub = self._label('Electrochemistry', 'brandSub')
        brand_sub.setWordWrap(False)
        brand_col.addWidget(brand_sub)
        brand_row.addLayout(brand_col)
        brand_row.addStretch()
        nav.addLayout(brand_row)
        nav.addSpacing(12)

        def navigation(key, title, icon=None):
            button = self._button(title, lambda: self.show_page(key), 'navButton')
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if icon:
                button.setIcon(_glyph(icon, '#ADC1D5', active_color='#68E7D4'))
                button.setIconSize(QSize(17, 17))
            button.setToolTip(title)
            nav.addWidget(button)
            self._nav_buttons[key] = button

        navigation('home', self._titles['home'], 'home')
        for key, tests in [('half', self._methods[1:]), ('common', self._methods[:1])]:
            nav.addSpacing(2)
            group = self._label(self._systems[key][0], 'navGroup')
            nav.addWidget(group)
            self._nav_sections.append(group)
            for name, _, _, target in tests:
                navigation(target, name, target)
        nav.addSpacing(2)
        cell_group = self._label(tr('电池体系', 'Cell systems'), 'navGroup')
        nav.addWidget(cell_group)
        self._nav_sections.append(cell_group)
        for key in ('symmetric', 'full'):
            navigation(key, self._systems[key][0], key)
        nav.addStretch(1)
        divider = QFrame(sidebar)
        divider.setObjectName('sidebarDivider')
        divider.setFixedHeight(1)
        nav.addWidget(divider)
        nav.addSpacing(4)
        for key in ('files', 'templates'):
            navigation(key, self._titles[key], key)
        sidebar.setFixedWidth(168)
        outer.addWidget(sidebar)
        right = QWidget(self)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        top = QFrame(right)
        top.setObjectName('topBar')
        top.setFixedHeight(58)
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(16, 8, 16, 8)
        top_layout.setSpacing(8)
        self.top_title = self._label(tr('工作台', 'Workbench'), 'topTitle')
        self.top_title.setWordWrap(False)
        self.back = self._button('', self.go_back, 'backButton')
        self.back.setCursor(Qt.CursorShape.PointingHandCursor)
        back_icon = _glyph('back', '#344054')
        back_icon.addPixmap(_glyph_pixmap('back', '#D0D5DD'), QIcon.Mode.Disabled)
        self.back.setIcon(back_icon)
        self.back.setIconSize(QSize(18, 18))
        self.back.setFixedSize(32, 32)
        self.back.setToolTip(tr('返回上一页', 'Back'))
        self.back.setAccessibleName(self.back.toolTip())
        top_layout.addWidget(self.back)
        top_layout.addWidget(self.top_title, 1)
        self.axis_button = self._button(tr("X/Y 轴范围", "X/Y ranges"), self._edit_limits, 'topGhost')
        self.axis_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.axis_button.setIcon(_glyph('axes', '#475467'))
        self.axis_button.setIconSize(QSize(15, 15))
        self.axis_button.setToolTip(tr("设置 X/Y 轴上下限，应用到 Origin 导出。", "Set X/Y limits for the chart and Origin export."))
        self.interactive_plot = self._button(tr("交互图", "Interactive"), self._open_interactive, "topGhost")
        self.interactive_plot.setIcon(_glyph("preview", "#087A70"))
        self.interactive_plot.setToolTip(tr("打开轻量交互图并查看原图", "Explore data and compare the original chart"))
        self.interactive_plot.setCursor(Qt.CursorShape.PointingHandCursor)
        top_layout.addWidget(self.interactive_plot)
        top_layout.addWidget(self.axis_button)
        self.preview_toggle = self._button(tr('Origin 预览', 'Origin preview'), self._toggle_preview, 'topGhost')
        self.preview_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_toggle.setIcon(_glyph('preview', '#475467', active_color='#0F6E6E'))
        self.preview_toggle.setIconSize(QSize(15, 15))
        self.preview_toggle.setCheckable(True)
        top_layout.addWidget(self.preview_toggle)
        self.primary_button = self._button('', self._run_primary, 'primary')
        self.primary_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_project = self._button(tr('打开项目', 'Open project'), self.host.open_project, 'topGhost')
        self.open_project.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_project.setIcon(_glyph('files', '#40566E'))
        top_layout.addWidget(self.open_project)
        top_layout.addWidget(self.primary_button)
        import_more = QPushButton(tr('导入选项', 'Import options'))
        self.import_more = import_more
        import_more.setObjectName('importMore')
        import_more.setCursor(Qt.CursorShape.PointingHandCursor)
        import_more.setToolTip(tr('更多导入方式', 'More import options'))
        import_menu = QMenu(import_more)
        import_menu.addAction(tr('按 Tafel 导入…', 'Import as Tafel…'), self.host.open_tafel_files)
        import_menu.addAction(tr('按 Aurbach CE 导入…', 'Import as Aurbach CE…'), lambda: self.host.open_aurbach_ce(source=None))
        import_menu.addAction(tr('按长循环 CE 导入…', 'Import as long-cycle CE…'), lambda: self.host.open_long_cycle_ce(pick=True))
        import_menu.addAction(tr('选择文件夹（Tafel 批量）…', 'Choose folder (Tafel batch)…'), self.host.choose_folder)
        import_menu.addAction(tr('打开 Tafel 批量工作区', 'Open Tafel batch workspace'), self.host.open_batch_analysis)
        import_menu.addAction(tr('打开 Tafel 合成示例', 'Open Tafel demo'), self.host.open_demo)
        if hasattr(self.host, 'workspace_for') or hasattr(self.host, 'symmetric_workspace'):
            import_menu.addAction(tr('按对称循环导入…', 'Import symmetric cycling…'),
                                  self._pick_symmetric)
        if hasattr(self.host, 'workspace_for') or hasattr(self.host, 'symmetric_rate_workspace'):
            import_menu.addAction(tr('按对称倍率导入…', 'Import symmetric-cell rate test…'),
                                  lambda: self._pick_symmetric('symmetric_rate'))
        import_more.setMenu(import_menu)
        top_layout.addWidget(import_more)
        right_layout.addWidget(top)
        self.stack = QStackedWidget(right)
        right_layout.addWidget(self.stack, 1)
        outer.addWidget(right, 1)
        self._add_page('home', self._home())
        self._add_page('files', self._files())
        self._add_page('templates', self._templates())
        for key in self._systems:
            self._add_page(key, self._system_page(key))
        for name, page in (('tafel', tafel_page), ('aurbach', aurbach_page), ('long_ce', long_ce_page)):
            if page is not None:
                self.add_workspace(name, page)
        from origin_preview_pane import OriginPreviewPane
        self.preview = OriginPreviewPane(self)
        self.stack.addWidget(self.preview)
        self.detail_page = self._planned_detail_page()
        self.stack.addWidget(self.detail_page)

    def add_workspace(self, name, page):
        widget = page
        if name in ('tafel', 'aurbach', 'long_ce'):
            widget = QWidget()
            widget.setObjectName('workbenchContent')
            layout = QVBoxLayout(widget)
            layout.setContentsMargins(14, 12, 14, 14)
            layout.addWidget(page)
        self._add_page(name, widget)
        self._add_plot_prompts(name, page)
        if self._compact_workspace is not None:
            self._apply_compact_workspace(widget)

    def _add_plot_prompts(self, name, page):
        from workbench_home import PlotPrompt
        owner = self.host if name == 'tafel' else page
        if not hasattr(owner, 'canvas'):
            return
        hint = 'Neware NDAX   /   LAND CEX'
        icon = name
        choose = None
        canvases = [owner.canvas]
        if name == 'tafel':
            hint = 'CHI TXT   /   CSV'
            button = owner.import_button
            choose = owner.open_tafel_files
            empty = lambda: owner.data is None
        elif name == 'aurbach':
            hint = 'Neware NDAX'
            button = owner.source_button
            empty = lambda: owner._source_path is None
        elif name == 'long_ce':
            hint = tr('NDAX   /   CEX   /   循环汇总表', 'NDAX   /   CEX   /   Cycle summary')
            button = owner.add_button
            empty = lambda: not owner.samples
            canvases.append(owner.profile_page.canvas)
        elif name.startswith('symmetric'):
            icon = 'symmetric'
            button = owner.import_button
            empty = lambda: not owner.traces
            canvases.append(owner.polarization_canvas)
        elif name.startswith('full'):
            icon = 'full'
            button = owner.import_button
            empty = lambda: not owner.samples
            canvases.append(owner.profile_canvas)
        else:
            return
        if name.startswith(('symmetric', 'full')):
            # The header and the prompt provide the first import action. Only
            # show per-sample controls when the workbench has something to edit.
            fields = [button, owner.remove_button]
            if icon == 'full':
                fields.append(owner.table)
            else:
                fields.extend((owner.samples, owner.viewer_button))

            def show_sample_controls():
                visible = not empty()
                for field in fields:
                    field.setVisible(visible)

            owner.changed.connect(show_sample_controls)
            show_sample_controls()
        for canvas in canvases:
            canvas.empty_prompt = PlotPrompt(
                canvas, _glyph(icon, '#08766F', True, '#E3F5F2'), hint, button, empty, choose,
            )

    def _add_page(self, name: str, widget: QWidget) -> None:
        self._pages[name] = widget
        self.stack.addWidget(widget)

    def _apply_compact_workspace(self, added=None) -> None:
        """Protect the plot canvas at compact desktop widths; controls remain reopenable."""
        # Matplotlib reserves a practical minimum width for scientific axes.
        # A closed inspector is clearer than a narrow, clipped plot at 1100 px.
        compact = self.width() <= 1120
        if added is None and compact == self._compact_workspace:
            return
        self._compact_workspace = compact
        for inspector in (added if added is not None else self).findChildren(QWidget):
            if not inspector.property('analysisInspector'):
                continue
            toggle = getattr(inspector, '_inspector_toggle', None)
            if compact:
                self._inspector_visibility_before_compact[id(inspector)] = (
                    toggle.isChecked() if toggle is not None else inspector.isVisible()
                )
                if toggle is not None:
                    toggle.blockSignals(True)
                    toggle.setChecked(False)
                    toggle.blockSignals(False)
                inspector.hide()
            else:
                visible = self._inspector_visibility_before_compact.pop(id(inspector), True)
                if toggle is not None:
                    toggle.blockSignals(True)
                    toggle.setChecked(visible)
                    toggle.blockSignals(False)
                inspector.setVisible(visible)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange_home()
        self._arrange_header()
        for label in self._nav_sections:
            label.setVisible(self.height() >= 595)
        self._apply_compact_workspace()

    def _arrange_header(self):
        compact = self.width() < 1100
        self.top_title.setWordWrap(self.width() < 1100)
        narrow = self.width() < 900
        self.import_more.setText('' if narrow else tr('导入选项', 'Import options'))
        self.import_more.setAccessibleName(tr('导入选项', 'Import options'))
        if self.import_more.icon().isNull() == narrow:
            self.import_more.setIcon(_glyph('upload', '#36526A') if narrow else QIcon())
        for button, title in ((self.interactive_plot, tr("交互图", "Interactive")),
                              (self.axis_button, tr('X/Y 轴范围', 'X/Y ranges')),
                              (self.preview_toggle, tr('Origin 预览', 'Origin preview'))):
            button.setText('' if compact else title)
            button.setAccessibleName(title)
        self.preview_toggle.setToolTip(self.preview_toggle.accessibleName())

    def _content(self) -> tuple[QWidget, QVBoxLayout]:
        content = QWidget()
        content.setObjectName('workbenchContent')
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 20, 20, 24)
        layout.setSpacing(14)
        return content, layout

    def _tile_info(self):
        entries = [
            ('tafel', 'Tafel', tr('极化曲线拟合', 'Polarization fit'), 'CHI TXT  /  CSV'),
            ('aurbach', 'Aurbach CE', tr('时间–电压与平均效率', 'Voltage and mean CE'), 'Neware NDAX'),
            ('long_ce', tr('长循环 CE', 'Long-cycle CE'), tr('库仑效率随圈数的变化', 'Efficiency by cycle'), tr('NDAX  /  CEX  /  汇总表', 'NDAX  /  CEX  /  Summary')),
            ('cycle_profiles', tr('逐圈充放电', 'Cycle profiles'), tr('电压与面容量', 'Voltage vs. areal capacity'), 'NDAX  /  CEX'),
        ]
        if hasattr(self.host, 'workspace_for'):
            entries.extend([
                ('symmetric_cycle', tr('对称电池 · 循环', 'Symmetric cycling'), tr('时间–电压与极化', 'Voltage and polarization'), 'NDAX  /  CEX'),
                ('symmetric_rate', tr('对称电池 · 倍率', 'Symmetric rate'), tr('不同电流下的电压响应', 'Voltage by current step'), 'NDAX  /  CEX'),
                ('full_cycling', tr('全电池 · 长循环', 'Full-cell cycling'), tr('放电比容量与库仑效率', 'Capacity and efficiency'), 'NDAX  /  CEX'),
                ('full_rate', tr('全电池 · 倍率', 'Full-cell rate'), tr('不同倍率下的放电比容量', 'Specific capacity by rate'), 'NDAX  /  CEX'),
            ])
        elif hasattr(self.host, 'symmetric_workspace'):
            entries.append(('symmetric_cycle', self._titles['symmetric_cycle'], tr('循环时间–电压', 'Cycling time–voltage'), 'NDAX  /  CEX'))
        return entries

    def _home(self):
        from workbench_home import ImportBanner, MethodTile
        content, layout = self._content()
        self.home_layout = layout
        banner = ImportBanner()
        self.banner = banner
        hero = QVBoxLayout(banner)
        hero.setContentsMargins(28, 16, 18, 16)
        hero.setSpacing(5)
        hero.addStretch()
        hero.addWidget(self._label(tr('电化学数据分析', 'Electrochemical analysis'), 'heroTitle'))
        hero.addWidget(self._label(tr('拖入实验文件，自动识别数据格式', 'Drop files here to detect the data format'), 'heroHint'))
        hero.addSpacing(10)
        actions = QHBoxLayout()
        actions.setSpacing(16)
        pick = self._button(tr('导入数据', 'Import data'), self.host.open_file_dialog, 'dropAction')
        pick.setIcon(_glyph('upload', '#103F4D'))
        pick.setIconSize(QSize(17, 17))
        pick.setCursor(Qt.CursorShape.PointingHandCursor)
        actions.addWidget(pick)
        formats = self._label('NDAX   /   CEX   /   TXT   /   CSV   /   XLSX', 'heroTypes')
        formats.setWordWrap(False)
        self.format_hint = formats
        actions.addWidget(formats)
        actions.addStretch()
        hero.addLayout(actions)
        hero.addStretch()
        layout.addWidget(banner)

        heading = QHBoxLayout()
        heading.addWidget(self._label(tr('分析方法', 'Analysis methods'), 'pageTitle'))
        heading.addStretch()
        self.session_link = self._button('', lambda: self.show_page('files'), 'link')
        self.session_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.session_link.hide()
        heading.addWidget(self.session_link)
        browse = QPushButton(tr('按体系浏览', 'Browse by system'))
        browse.setObjectName('browseSystems')
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        menu = QMenu(browse)
        for key, (name, _) in self._systems.items():
            menu.addAction(name, lambda checked=False, key=key: self.show_page(key))
        browse.setMenu(menu)
        heading.addWidget(browse)
        layout.addLayout(heading)

        self.tile_grid = QGridLayout()
        self.tiles = []
        for route, title, description, inputs in self._tile_info():
            tile = MethodTile(route, title, description, inputs)
            tile.setObjectName('methodLink' if len(self.tiles) < 4 else 'cellLink')
            tile.clicked.connect(lambda checked=False, k=route: self.show_page(k))
            self.tiles.append(tile)
        self._tile_columns = 0
        layout.addLayout(self.tile_grid)

        tools = QHBoxLayout()
        tools.setSpacing(8)
        tools.addWidget(self._label(tr('快捷操作', 'Shortcuts'), 'sectionTitle'))
        tools.addSpacing(8)
        for name, icon, callback in (
            (tr('Tafel 批量分析', 'Tafel batch'), 'templates', self.host.open_batch_analysis),
            (tr('打开合成示例', 'Open demo'), 'tafel', self.host.open_demo),
            (tr('绘图模板', 'Plot templates'), 'preview', lambda: self.show_page('templates')),
        ):
            btn = self._button(name, callback, 'quickTool')
            btn.setIcon(_glyph(icon, '#407082'))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            tools.addWidget(btn)
        tools.addStretch()
        layout.addSpacing(2)
        layout.addLayout(tools)
        layout.addStretch(1)
        self._arrange_home()
        return self._scroll(content)

    def _arrange_home(self):
        compact = self.height() < 745
        self.format_hint.setVisible(self.width() >= 900)
        margin = 16 if compact or self.width() < 1100 else 26
        self.session_link.setVisible(bool(self.records) and self.width() >= 840)
        self.home_layout.setContentsMargins(margin, margin, margin, margin)
        self.home_layout.setSpacing(10 if compact else 16)
        self.banner.setFixedHeight(max(150, min(230, int(self.height()*.239))))
        self.tile_grid.setSpacing(10 if compact else 14)
        columns = 4 if self.width() >= 940 else 2
        if columns != self._tile_columns:
            for i, tile in enumerate(self.tiles):
                self.tile_grid.removeWidget(tile)
                self.tile_grid.addWidget(tile, i // columns, i % columns)
            for col in range(4):
                self.tile_grid.setColumnStretch(col, int(col < columns))
            self._tile_columns = columns
        for tile in self.tiles:
            tile.setFixedHeight(max(136, min(185, int(self.height()*.20))))


    def _action_panel(self, rows: list[tuple]) -> QFrame:
        panel = self._panel()
        grid = QGridLayout(panel)
        grid.setContentsMargins(16, 6, 16, 6)
        grid.setSpacing(0)
        show_format = any(input_type for _, input_type, _, _ in rows)
        description_column = 2 if show_format else 1
        for index, (name, input_type, description, callback) in enumerate(rows):
            row = index * 2
            if index:
                divider = QFrame(panel)
                divider.setObjectName('rowDivider')
                divider.setFixedHeight(1)
                grid.addWidget(divider, row - 1, 0, 1, description_column + 1)
            button = self._button(name, callback, 'methodLink')
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            key = next((item[3] for item in self._methods if item[0] == name), None)
            if key:
                fg, bg = _METHOD_TILE_PALETTE.get(key, ('#0F6E6E', '#E8F4F4'))
                button.setIcon(_glyph(key, fg, tile=True, tile_bg=bg))
                button.setIconSize(QSize(30, 30))
            grid.addWidget(button, row, 0)
            if show_format:
                grid.addWidget(self._label(input_type, 'muted'), row, 1)
            grid.addWidget(self._label(description, 'muted'), row, description_column)
        grid.setColumnStretch(0, 2)
        if show_format:
            grid.setColumnStretch(1, 2)
        grid.setColumnStretch(description_column, 3)
        return panel

    def _methods_panel(self, methods: Iterable[tuple], origin: str) -> QFrame:
        rows = []
        for name, input_type, plot, target in methods:
            if target:
                callback = lambda k=target: self.show_page(k)
            else:
                position = self._systems[origin][1].index((name, input_type, plot, target))
                callback = lambda i=position, key=origin: self._show_system_method(key, i)
            rows.append((name, input_type, plot, callback))
        return self._action_panel(rows)

    def _system_page(self, key: str) -> QWidget:
        content, layout = self._content()
        _, methods = self._systems[key]
        available = [method for method in methods if method[-1]]
        planned = [method for method in methods if not method[-1]]
        if available:
            from workbench_home import MethodTile
            grid = QGridLayout()
            grid.setSpacing(14)
            for i, (name, formats, caption, route) in enumerate(available):
                tile = MethodTile(route, name, caption, formats)
                tile.clicked.connect(lambda checked=False, k=route: self.show_page(k))
                self.system_tiles.append((key, tile))
                grid.addWidget(tile, i // 2, i % 2)
            layout.addLayout(grid)
        if planned:
            layout.addWidget(self._label(tr('规划中', 'Planned'), 'sectionTitle'))
            layout.addWidget(self._methods_panel(planned, key))
        layout.addStretch(1)
        return self._scroll(content)

    def _planned_detail_page(self) -> QWidget:
        content, layout = self._content()
        layout.addWidget(self._button(tr('← 返回体系目录', '← Back to cell system'), lambda: self.show_page(self._detail_origin), 'link'), alignment=Qt.AlignmentFlag.AlignLeft)
        self.detail_title = self._label('', 'pageTitle')
        layout.addWidget(self.detail_title)
        panel = self._panel()
        box = QVBoxLayout(panel)
        box.setContentsMargins(20, 20, 20, 20)
        box.addWidget(self._label(tr('预期输出', 'Planned output'), 'sectionTitle'))
        self.detail_output = self._label('', 'muted')
        box.addWidget(self.detail_output)
        layout.addWidget(panel)
        layout.addStretch(1)
        return self._scroll(content)

    def _show_system_method(self, origin, position):
        name, _, output, _ = self._systems[origin][1][position]
        self._show_planned(name, output, origin)

    def _show_planned(self, name: str, output: str, origin: str) -> None:
        self._detail_origin = origin
        self.history.append(origin)
        self.detail_title.setText(name)
        self.detail_output.setText(output)
        self.current_page = origin
        self.top_title.setText(self._titles[origin])
        self.stack.setCurrentWidget(self.detail_page)
        self._select_nav(origin)
        self.update_primary()

    def _files(self) -> QWidget:
        content, layout = self._content()
        search = QHBoxLayout()
        search.addWidget(self._label(tr('本次会话', 'Current session'), 'pageTitle'))
        self.file_count = self._label('', 'fileCount')
        self.file_count.setWordWrap(False)
        search.addWidget(self.file_count)
        search.addStretch()
        self.file_filter = QLineEdit()
        self.file_filter.setObjectName('fileFilter')
        self.file_filter.setClearButtonEnabled(True)
        self.file_filter.setMinimumWidth(270)
        self.file_filter.setPlaceholderText(tr('搜索文件名、方法或状态', 'Search files, methods or status'))
        self.file_filter.setAccessibleName(tr('筛选数据文件', 'Filter data files'))
        self.file_filter.textChanged.connect(self._filter_files)
        search.addWidget(self.file_filter)
        layout.addLayout(search)
        self.empty_label = self._label('', 'emptyFiles')
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_label)
        self.file_table = QTableWidget(0, 7)
        self.file_table.setObjectName('fileTable')
        self.file_table.setShowGrid(False)
        self.file_table.setAlternatingRowColors(True)
        self.file_table.setHorizontalHeaderLabels([tr('文件', 'File'), tr('原始路径', 'Source path'), tr('格式', 'Format'), tr('体系', 'Cell system'), tr('方法', 'Method'), tr('状态', 'Status'), ''])
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.file_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.file_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.file_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.file_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.file_table.setColumnWidth(6, 76)
        self.file_table.verticalHeader().setDefaultSectionSize(38)
        self.file_table.setColumnHidden(1, True)
        self.file_table.cellDoubleClicked.connect(lambda row, _: self.host.reopen_workbench_file(
            self.records[row]['path'], self.records[row]['method']))
        self.file_table.itemSelectionChanged.connect(self._update_file_details)
        layout.addWidget(self.file_table, 1)
        self.outputs_title = self._label(tr('原始文件与导出结果', 'Source and outputs'), 'sectionTitle')
        layout.addWidget(self.outputs_title)
        self.file_details = QTextEdit()
        self.file_details.setObjectName('fileDetails')
        self.file_details.setReadOnly(True)
        self.file_details.setMaximumHeight(110)
        self.file_details.setPlaceholderText(tr('选择文件后显示关联的结果路径。', 'Select a file to see its outputs.'))
        layout.addWidget(self.file_details)
        return content

    def _templates(self) -> QWidget:
        content, layout = self._content()
        layout.addWidget(self._action_panel([
            ('Tafel', '', tr('实测曲线与拟合交点', 'Measured curve and fit'), self._tafel_template),
            ('Aurbach CE', '', tr('总时间–电压曲线', 'Time–voltage curve'), self._aurbach_template),
            (tr('长循环 CE', 'Long-cycle CE'), '', tr('选段图与全循环图', 'Selected and full-cycle scatter'), self._long_ce_template),
            (tr('逐圈充放电', 'Cycle profiles'), '', tr('电压–面容量曲线', 'Voltage–areal capacity'), lambda: self.show_page('cycle_profiles')),
        ]))
        layout.addStretch(1)
        return self._scroll(content)

    def _tafel_template(self) -> None:
        self.show_page('tafel')
        self.host.show_tafel_export_settings()

    def _aurbach_template(self) -> None:
        self.host.aurbach_workspace.show_export_settings()
        self.show_page('aurbach')

    def _symmetric_workspace(self, route):
        return (self.host.symmetric_rate_workspace if route == 'symmetric_rate'
                else self.host.symmetric_workspace)

    def _pick_symmetric(self, route='symmetric_cycle') -> None:
        self.show_page(route)
        self._symmetric_workspace(route).pick()

    def _long_ce_template(self) -> None:
        self.show_page('long_ce')
        self.host.long_cycle_workspace.show_export_settings()

    def _select_nav(self, page: str) -> None:
        for key, button in self._nav_buttons.items():
            button.setChecked(key == page)

    def go_back(self):
        if self.stack.currentWidget() is self.preview:
            self.preview_toggle.click()
        elif self.history:
            self.show_page(self.history.pop(), remember=False)
        elif self.current_page != 'home':
            self.show_page('home', remember=False)

    def show_origin_preview(self):
        self.preview_toggle.setChecked(True)
        self._toggle_preview()

    def _toggle_preview(self):
        if self.preview_toggle.isChecked():
            workspace = self.host
            if self.route == 'tafel':
                result, path = getattr(workspace, '_tafel_preview', (None, None))
                path = path if result is workspace.current_result else None
            elif self.route in ('symmetric_cycle', 'symmetric_rate'):
                path = self._symmetric_workspace(self.route).preview_path
            elif self.route in getattr(workspace, 'full_workspaces', {}):
                path = workspace.full_workspaces[self.route].preview_path
            elif self.route == 'aurbach':
                path = workspace.aurbach_workspace.preview_path
            else:
                ce = workspace.long_cycle_workspace
                path = ce.profile_page._preview_path if self.route == 'cycle_profiles' else ce.current_preview()
            self.preview.set_paths([path] if path else [])
            self.stack.setCurrentWidget(self.preview)
        else:
            self.stack.setCurrentWidget(self._pages[self.current_page])

    def show_page(self, page: str, *, remember=True) -> None:
        route = page
        if page == 'cycle_profiles':
            page = 'long_ce'
        if page not in self._pages and hasattr(self.host, 'workspace_for'):
            self.host.workspace_for(page)
        if page not in self._pages:
            raise ValueError(f'Unknown workbench page: {page}')
        if remember and route != self.route:
            self.history.append(self.route)
        self.route = route
        self.preview_toggle.setChecked(False)
        if page == 'long_ce':
            if route == 'cycle_profiles':
                self.host.long_cycle_workspace.show_cycle_profiles()
            elif hasattr(self.host.long_cycle_workspace, 'tabs'):
                self.host.long_cycle_workspace.tabs.setCurrentIndex(0)
        if page == 'files':
            self._syncing_files = True
            try:
                self.host.sync_workbench_files()
            finally:
                self._syncing_files = False
            self._refresh_files()
        self.current_page = page
        self.top_title.setText(self._titles[page])
        self.stack.setCurrentWidget(self._pages[page])
        self._apply_compact_workspace()
        nav = 'full' if page in ('full_cycling', 'full_rate') else page
        self._select_nav('symmetric' if page in ('symmetric_cycle', 'symmetric_rate') else nav)
        self.update_primary()
        if route == "home" and hasattr(self.host, "desktop") and self.host.isVisible():
            self.host.desktop.home()

    def _primary_action(self):
        page = self.current_page
        h = self.host
        if page in getattr(h, 'full_workspaces', {}):
            w = h.full_workspaces[page]
            if not w.samples:
                return w.import_button.text(), w.pick, w.worker is None
            return tr('导出 Origin 与 PNG…', 'Export Origin and PNG…'), w.export, w.worker is None
        if page in ('symmetric_cycle', 'symmetric_rate'):
            w = self._symmetric_workspace(page)
            if not w.traces:
                return w.import_button.text(), w.pick, w.worker is None
            return tr('导出 Origin 与 PNG…', 'Export Origin and PNG…'), w.export, w.worker is None
        if page == 'long_ce' and hasattr(h.long_cycle_workspace, 'get_primary_action'):
            button = h.long_cycle_workspace.get_primary_action()
            if button:
                return button.text(), button.click, button.isEnabled()
        if page == 'tafel' and hasattr(h, 'data'):
            if h.data is None:
                return tr('导入 Tafel', 'Import Tafel'), h.open_tafel_files, True
            if h.current_result is None:
                return tr('计算拟合', 'Calculate fit'), h.calculate, True
            return tr('导出 Origin 与 PNG…', 'Export Origin and PNG…'), h.origin_export_button.click, h.origin_export_button.isEnabled()
        if page == 'aurbach' and hasattr(h.aurbach_workspace, '_source_path'):
            w = h.aurbach_workspace
            if w._source_path is None:
                return tr('导入 NDAX', 'Import NDAX'), w.source_button.click, True
            if w.result is None and w.tabs.currentIndex() != 2:
                return tr('分析并绘图', 'Analyze and plot'), w.start_analysis, w.worker is None
            return tr('导出 Origin 与 PNG…', 'Export Origin and PNG…'), w.start_export, w.worker is None
        return tr('导入数据…', 'Import data…'), h.open_file_dialog, True

    def _active_canvas(self):
        host = self.host
        if self.route in getattr(host, 'full_workspaces', {}):
            return host.full_workspaces[self.route].active_canvas
        if self.route == 'tafel':
            return getattr(host, 'canvas', None)
        if self.route == 'aurbach':
            return getattr(host.aurbach_workspace, 'canvas', None)
        if self.route in ('symmetric_cycle', 'symmetric_rate'):
            return self._symmetric_workspace(self.route).active_canvas
        if self.route == 'long_ce':
            return getattr(host.long_cycle_workspace, 'canvas', None)
        if self.route == 'cycle_profiles':
            return getattr(getattr(host.long_cycle_workspace, 'profile_page', None), 'canvas', None)
        return None

    def _open_interactive(self):
        if hasattr(self.host, "desktop"):
            self.host.desktop.chart()

    def _edit_limits(self):
        from plot_limits_ui import edit_plot_limits
        canvas = self._active_canvas()
        if canvas is not None:
            if not edit_plot_limits(canvas, self):
                return
            if self.route == 'tafel':
                self.host.tafel_plot_limits[self.host.fit_view.currentData()] = canvas.plot_limits
            elif self.route in ('symmetric_cycle', 'symmetric_rate'):
                self._symmetric_workspace(self.route).redraw()

    def update_primary(self, *_):
        self.preview_toggle.setVisible(self.current_page in ("tafel", "aurbach", "long_ce", "symmetric_cycle", "symmetric_rate", "full_cycling", "full_rate"))
        self.back.setEnabled(bool(self.history) or self.current_page != "home")
        if self.current_page == 'long_ce':
            w = self.host.long_cycle_workspace
            profiles = hasattr(w, 'profile_page') and w.tabs.currentWidget() is w.profile_page
            if hasattr(w, 'profile_page'):
                self.route = 'cycle_profiles' if profiles else 'long_ce'
            self._select_nav(self.route)
            self.top_title.setText(tr('半电池逐圈充放电', 'Half-cell cycle profiles') if profiles else self._titles['long_ce'])
        canvas = self._active_canvas()
        if canvas is not None and hasattr(canvas, 'empty_prompt'):
            canvas.empty_prompt.refresh()
        self.interactive_plot.setVisible(canvas is not None and hasattr(self.host, "desktop"))
        self.axis_button.setVisible(canvas is not None)
        self.axis_button.setEnabled(canvas is not None and bool(canvas.figure.axes))
        title, _, enabled = self._primary_action()
        self.open_project.setVisible(self.current_page == 'home')
        self.primary_button.setVisible(self.current_page != 'home')
        self.primary_button.setText(title)
        self.primary_button.setEnabled(enabled)

    def _run_primary(self):
        _, action, enabled = self._primary_action()
        if enabled:
            action()
        self.update_primary()

    def retranslate_language(self):
        self._methods = _analysis_methods()
        self._systems = _systems(self._methods)
        self._nav = _nav()
        self._titles = _titles(self._systems)
        for tile, (_, name, description, formats) in zip(self.tiles, self._tile_info()):
            tile.describe(name, description, formats)
        for key, tile in self.system_tiles:
            name, formats, caption, _ = next(
                entry for entry in self._systems[key][1] if entry[3] == tile.route)
            tile.describe(name, caption, formats)
        self._arrange_home()
        self.top_title.setText(self._titles[self.current_page])
        self._arrange_header()
        self.axis_button.setToolTip(tr("设置 X/Y 轴上下限，应用到 Origin 导出。", "Set X/Y limits for the chart and Origin export."))
        self._update_session_link()
        if self.current_page == 'files':
            self._refresh_files()
        self.update_primary()

    def _update_session_link(self):
        self.session_link.setVisible(bool(self.records) and self.width() >= 840)
        self.session_link.setText(tr('当前会话 · {n} 个文件　→', 'Current session · {n} files　→').format(n=len(self.records)))

    @staticmethod
    def _identity(path: str | Path) -> str:
        try:
            return os.path.normcase(os.fspath(Path(path).resolve()))
        except (OSError, RuntimeError):
            return os.path.normcase(os.path.abspath(path))

    def record_file(self, path: str | Path, method: str, status: str | None, outputs=()) -> None:
        if method not in ('tafel', 'aurbach', 'long_ce', 'symmetric_cycle', 'symmetric_rate', 'full_cycling', 'full_rate', ''):
            raise ValueError(f'Unknown analysis method: {method}')
        path = Path(path)
        identity = self._identity(path)
        record = {'path': str(path.absolute()), 'method': method, 'status': str(status) if status is not None else '待处理',
                  'outputs': tuple(str(p) for p in outputs), 'identity': identity}
        index = self._record_rows.get(identity)
        if index is None:
            index = len(self.records)
            self._record_rows[identity] = index
            self.records.append(record)
        else:
            existing = self.records[index]
            if status is None:
                record['status'] = existing['status']
            if record['outputs']:
                unique = {self._identity(output): output for output in (*existing['outputs'], *record['outputs'])}
                record['outputs'] = tuple(unique.values())
            else:
                record['outputs'] = existing['outputs']
            self.records[index] = record
        self._update_session_link()
        self.update_primary()
        if outputs and self.stack.currentWidget() is self.preview:
            current = self.preview.selector.currentData()
            if current and any(self._identity(p) == self._identity(current) for p in outputs):
                self.preview.refresh()
        if self.current_page == 'files' and not self._syncing_files:
            self.file_table.setRowCount(len(self.records))
            self._refresh_file_row(index, record)
            self._filter_files()

    def _refresh_files(self) -> None:
        self.file_table.setRowCount(len(self.records))
        for row, record in enumerate(self.records):
            self._refresh_file_row(row, record)
        self._filter_files()

    def _filter_files(self):
        # Hide rows in place so selection and output paths keep their source IDs.
        query = self.file_filter.text().strip().casefold()
        count = len(self.records)
        if query or getattr(self, '_filtered', False):
            for row in range(self.file_table.rowCount()):
                hidden = bool(query) and query not in self.file_table.item(
                    row, 0).data(Qt.ItemDataRole.UserRole)
                self.file_table.setRowHidden(row, hidden)
                count -= int(hidden)
        self._filtered = bool(query)
        self.file_count.setText(f'{count} / {len(self.records)}' if query else str(count))
        self.empty_label.setText(
            tr('没有匹配的文件，请更换关键词。', 'No matches. Try a different search.')
            if self.records else tr('导入数据后，可在这里查看源文件、分析状态和导出结果。',
                                    'Import data to see source files, analysis status and outputs here.'))
        self.empty_label.setVisible(count == 0)
        self.file_table.setVisible(count > 0)
        if self.file_table.currentRow() >= 0 and self.file_table.isRowHidden(self.file_table.currentRow()):
            self.file_table.setCurrentCell(-1, -1)
        self._update_file_details()

    def _refresh_file_row(self, row: int, record: dict) -> None:
        path = Path(record['path'])
        method = record['method']
        system = {'tafel': tr('通用方法', 'General methods'), 'aurbach': tr('半电池', 'Half-cell'), 'long_ce': tr('半电池', 'Half-cell'), 'symmetric_cycle': tr('对称电池', 'Symmetric cell'), 'symmetric_rate': tr('对称电池', 'Symmetric cell'), 'full_cycling': tr('全电池', 'Full cell'), 'full_rate': tr('全电池', 'Full cell')}.get(method, tr('待确认', 'Needs confirmation'))
        values = (path.name, str(path), path.suffix.upper().lstrip('.') or '—', system,
                  self._titles.get(method, tr('待确认', 'Needs confirmation')), _display_status(record['status']))
        for col, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            if col == 0:
                item.setData(Qt.ItemDataRole.UserRole, ' '.join((values[0], *values[2:])).casefold())
            elif col == 5:
                status = record['status']
                if '失败' in status or status.startswith(('无法', '不支持', '文件不存在')):
                    item.setForeground(QColor('#B63831'))
                elif status in ('已读取', '已分析', '成功', '已完成', '已计算', '已导出'):
                    item.setForeground(QColor('#067063'))
                elif status.startswith('待'):
                    item.setForeground(QColor('#91510E'))
            if col >= 2:
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.file_table.setItem(row, col, item)
        button = self._button(tr('打开', 'Open'), lambda: self.host.reopen_workbench_file(str(path), method), 'link')
        self.file_table.setCellWidget(row, 6, button)

    def _update_file_details(self) -> None:
        row = self.file_table.currentRow()
        selected = 0 <= row < len(self.records) and not self.file_table.isRowHidden(row)
        self.outputs_title.setVisible(selected)
        self.file_details.setVisible(selected)
        if selected:
            outputs = self.records[row]['outputs']
            self.file_details.setPlainText('\n'.join((self.records[row]['path'], *outputs)))
        else:
            self.file_details.clear()
