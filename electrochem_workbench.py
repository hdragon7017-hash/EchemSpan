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
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QApplication, QAbstractItemView, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QMenu, QPushButton, QScrollArea, QStackedWidget,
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

    def __init__(self, host, tafel_page: QWidget, aurbach_page: QWidget, long_ce_page: QWidget) -> None:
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

    def _build(self, tafel_page: QWidget, aurbach_page: QWidget, long_ce_page: QWidget) -> None:
        self.setStyleSheet("""
            QWidget#workbenchContent, QWidget#WorkbenchShell { background: #F6F7F9; }
            QFrame#sidebar { background: #13161C; border-right: 1px solid #20252F; }
            QFrame#sidebarDivider { background: #222731; }
            QLabel#brand { color: #F9FAFB; font-size: 16px; font-weight: 700; letter-spacing: 0.2px; }
            QLabel#brandSub { color: #6B7280; font-size: 10px; font-weight: 500; }
            QLabel#navGroup { color: #667085; font-size: 10px; font-weight: 600; padding: 10px 10px 3px 10px; }
            QPushButton#navButton {
                color: #A0AAB8; text-align: left; border: 1px solid transparent;
                border-left: 3px solid transparent; border-radius: 7px;
                padding: 7px 9px; background: transparent; min-height: 26px; font-weight: 500;
            }
            QPushButton#navButton:hover { background: #1D222C; color: #F2F4F7; }
            QPushButton#navButton:checked {
                background: #212834; color: #FFFFFF; border-left-color: #1EB5AC; font-weight: 600;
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
            QLabel#topTitle { color: #101828; font-size: 16px; font-weight: 650; }
            QLabel#pageTitle { color: #101828; font-size: 20px; font-weight: 700; }
            QLabel#sectionTitle { color: #344054; font-size: 13.5px; font-weight: 650; }
            QLabel#muted { color: #667085; font-size: 12px; }
            QLabel#formatPill {
                background: #F1F4F8; color: #475467; border-radius: 9px;
                padding: 2px 8px; font-family: "Cascadia Mono", "Consolas", monospace;
                font-size: 10.5px; font-weight: 500;
            }
            QFrame#workbenchPanel { background: #FFFFFF; border: 1px solid #E4E7EC; border-radius: 12px; }
            QFrame#methodCard {
                background: #FFFFFF; border: 1px solid #E4E7EC; border-radius: 12px;
            }
            QFrame#methodCard:hover {
                border-color: #8FCAC5; background: #FCFDFE;
            }
            QFrame#dropBanner {
                background: #FFFFFF; border: 1.5px dashed #C7D0DC; border-radius: 12px;
            }
            QFrame#dropBanner:hover {
                border-color: #0F6E6E; background: #F2FAF9;
            }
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
            QPushButton#link, QPushButton#methodLink, QPushButton#systemQuickButton, QPushButton#dropAction {
                color: #101828; background: transparent; text-align: left; border: 1px solid transparent;
            }
            QPushButton#link { color: #0F6E6E; font-weight: 600; padding: 5px 8px; border-radius: 7px; }
            QPushButton#methodLink {
                padding: 4px 2px; font-size: 14px; font-weight: 650; min-height: 28px; color: #101828;
            }
            QPushButton#methodLink:hover { color: #0F6E6E; }
            QPushButton#methodLink:focus { border-color: #0F6E6E; border-radius: 6px; }
            QPushButton#systemQuickButton {
                padding: 6px 10px; font-size: 13px; font-weight: 600; color: #0F6E6E; border-radius: 7px;
            }
            QPushButton#systemQuickButton:hover, QPushButton#link:hover { background: #E8F4F4; }
            QPushButton#dropAction {
                color: #101828; font-size: 13.5px; font-weight: 650; padding: 2px 4px;
            }
            QPushButton#dropAction:hover { color: #0F6E6E; }
            QScrollArea#workbenchScroll { background: transparent; border: none; }
        """)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        sidebar = QFrame(self)
        sidebar.setObjectName('sidebar')
        self.sidebar = sidebar
        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(8, 14, 8, 10)
        nav.setSpacing(3)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        brand_icon = QLabel()
        brand_icon.setPixmap(QIcon(str(Path(__file__).parent / "design" / "EchemSpan.ico")).pixmap(28, 28))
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
                button.setIcon(_glyph(icon, '#98A2B3', active_color='#24C4BA'))
                button.setIconSize(QSize(17, 17))
            button.setToolTip(title)
            nav.addWidget(button)
            self._nav_buttons[key] = button

        navigation('home', self._titles['home'], 'home')
        for key, tests in [('half', self._methods[1:]), ('common', self._methods[:1])]:
            nav.addSpacing(2)
            group = self._label(self._systems[key][0], 'navGroup')
            nav.addWidget(group)
            for name, _, _, target in tests:
                navigation(target, name, target)
        nav.addSpacing(2)
        cell_group = self._label(tr('电池体系', 'Cell systems'), 'navGroup')
        nav.addWidget(cell_group)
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
        top.setFixedHeight(54)
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(16, 8, 16, 8)
        top_layout.setSpacing(8)
        self.top_title = self._label(tr('工作台', 'Workbench'), 'topTitle')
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
        top_layout.addWidget(self.top_title)
        top_layout.addStretch(1)
        self.axis_button = self._button(tr("X/Y 轴范围", "X/Y ranges"), self._edit_limits, 'topGhost')
        self.axis_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.axis_button.setIcon(_glyph('axes', '#475467'))
        self.axis_button.setIconSize(QSize(15, 15))
        self.axis_button.setToolTip(tr("设置 X/Y 轴上下限，应用到 Origin 导出。", "Set X/Y limits for the chart and Origin export."))
        top_layout.addWidget(self.axis_button)
        self.preview_toggle = self._button(tr('Origin 预览', 'Origin preview'), self._toggle_preview, 'topGhost')
        self.preview_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_toggle.setIcon(_glyph('preview', '#475467', active_color='#0F6E6E'))
        self.preview_toggle.setIconSize(QSize(15, 15))
        self.preview_toggle.setCheckable(True)
        top_layout.addWidget(self.preview_toggle)
        self.primary_button = self._button('', self._run_primary, 'primary')
        self.primary_button.setCursor(Qt.CursorShape.PointingHandCursor)
        top_layout.addWidget(self.primary_button)
        import_more = QPushButton(tr('导入选项', 'Import options'))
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
        if hasattr(self.host, 'symmetric_workspace'):
            import_menu.addAction(tr('按对称循环导入…', 'Import symmetric cycling…'),
                                  self._pick_symmetric)
        if hasattr(self.host, 'symmetric_rate_workspace'):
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
            wrapper = QWidget()
            wrapper.setObjectName('workbenchContent')
            layout = QVBoxLayout(wrapper)
            layout.setContentsMargins(14, 12, 14, 14)
            layout.addWidget(page)
            self._add_page(name, wrapper)
        if hasattr(self.host, 'symmetric_workspace'):
            self._add_page('symmetric_cycle', self.host.symmetric_workspace)
        if hasattr(self.host, 'symmetric_rate_workspace'):
            self._add_page('symmetric_rate', self.host.symmetric_rate_workspace)
        for route, page in getattr(self.host, 'full_workspaces', {}).items():
            self._add_page(route, page)
        from origin_preview_pane import OriginPreviewPane
        self.preview = OriginPreviewPane(self)
        self.stack.addWidget(self.preview)
        self.detail_page = self._planned_detail_page()
        self.stack.addWidget(self.detail_page)

    def _add_page(self, name: str, widget: QWidget) -> None:
        self._pages[name] = widget
        self.stack.addWidget(widget)

    def _apply_compact_workspace(self) -> None:
        """Protect the plot canvas at compact desktop widths; controls remain reopenable."""
        # Matplotlib reserves a practical minimum width for scientific axes.
        # A closed inspector is clearer than a narrow, clipped plot at 1100 px.
        compact = self.width() <= 1120
        if compact == self._compact_workspace:
            return
        self._compact_workspace = compact
        for inspector in self.findChildren(QWidget):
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
        self._apply_compact_workspace()

    def _content(self) -> tuple[QWidget, QVBoxLayout]:
        content = QWidget()
        content.setObjectName('workbenchContent')
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 20, 20, 24)
        layout.setSpacing(14)
        return content, layout

    def _home(self) -> QWidget:
        content, layout = self._content()
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(16)

        # Quick-import dropzone strip surfacing existing drag-and-drop capability
        drop = QFrame()
        drop.setObjectName('dropBanner')
        drop_row = QHBoxLayout(drop)
        drop_row.setContentsMargins(16, 14, 16, 14)
        drop_row.setSpacing(12)
        upload_badge = QLabel()
        upload_badge.setPixmap(_glyph_pixmap('upload', '#0F6E6E', tile=True, tile_bg='#E8F4F4').scaled(
            36, 36, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        ))
        drop_row.addWidget(upload_badge)
        drop_text = QVBoxLayout()
        drop_text.setContentsMargins(0, 0, 0, 0)
        drop_text.setSpacing(2)
        drop_btn = self._button(
            tr('拖入实验数据文件自动识别，或点击导入', 'Drop experimental files for auto-detection, or click to import'),
            self.host.open_file_dialog,
            'dropAction',
        )
        drop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        drop_text.addWidget(drop_btn)
        drop_text.addWidget(self._label(
            tr('支持单文件直入、多样品长循环对比与 Origin 论文模板一键导出', 'Single-file entry, multi-sample cycling comparison, and Origin publication export'),
            'muted',
        ))
        drop_row.addLayout(drop_text, 1)
        for ext in ('.ndax', '.cex', '.txt', '.xlsx'):
            pill = self._label(ext, 'formatPill')
            pill.setWordWrap(False)
            pill.setFixedHeight(22)
            drop_row.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(drop)

        heading = QHBoxLayout()
        heading.addWidget(self._label(tr('分析方法', 'Analysis methods'), 'pageTitle'))
        heading.addStretch()
        browse = QPushButton(tr('按体系浏览', 'Browse by system'))
        browse.setObjectName('browseSystems')
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        menu = QMenu(browse)
        for key, (name, _) in self._systems.items():
            menu.addAction(name, lambda checked=False, key=key: self.show_page(key))
        browse.setMenu(menu)
        heading.addWidget(browse)
        layout.addLayout(heading)

        # Elevated 2x2 Method Cards Grid (preserving exact 4 'methodLink' buttons for navigation/tests)
        cards_grid = QGridLayout()
        cards_grid.setSpacing(12)
        for index, (name, input_type, description, target) in enumerate(self._methods):
            card = QFrame()
            card.setObjectName('methodCard')
            card_box = QVBoxLayout(card)
            card_box.setContentsMargins(16, 14, 16, 14)
            card_box.setSpacing(8)
            top_row = QHBoxLayout()
            top_row.setSpacing(8)
            fg, bg = _METHOD_TILE_PALETTE.get(target, ('#0F6E6E', '#E8F4F4'))
            icon_lbl = QLabel()
            icon_lbl.setPixmap(_glyph_pixmap(target, fg, tile=True, tile_bg=bg).scaled(
                34, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            ))
            top_row.addWidget(icon_lbl)
            top_row.addStretch(1)
            fmt = self._label(input_type, 'formatPill')
            fmt.setWordWrap(False)
            fmt.setFixedHeight(22)
            top_row.addWidget(fmt, 0, Qt.AlignmentFlag.AlignVCenter)
            card_box.addLayout(top_row)
            button = self._button(name, lambda k=target: self.show_page(k), 'methodLink')
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            card_box.addWidget(button)
            card_box.addWidget(self._label(description, 'muted'))
            cards_grid.addWidget(card, index // 2, index % 2)
        cards_grid.setColumnStretch(0, 1)
        cards_grid.setColumnStretch(1, 1)
        layout.addLayout(cards_grid)

        if hasattr(self.host, 'symmetric_workspace'):
            sym_card = self._panel()
            sym_row = QHBoxLayout(sym_card)
            sym_row.setContentsMargins(16, 11, 16, 11)
            sym_row.setSpacing(12)
            sym_icon = QLabel()
            fg, bg = _METHOD_TILE_PALETTE['symmetric_cycle']
            sym_icon.setPixmap(_glyph_pixmap('symmetric', fg, tile=True, tile_bg=bg).scaled(
                32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            ))
            sym_row.addWidget(sym_icon)
            sym_info = QVBoxLayout()
            sym_info.setSpacing(1)
            sym_title = self._label(tr('锂｜锂对称循环', 'Li–Li symmetric cycling'), 'sectionTitle')
            sym_info.addWidget(sym_title)
            sym_info.addWidget(self._label(tr('自动扣除前置搁置、时钟回退校正与循环时间–电压绘图', 'Time–voltage cycling with automatic pre-rest removal and clock fix'), 'muted'))
            sym_row.addLayout(sym_info, 1)
            sym_pill = self._label('NDAX / CEX', 'formatPill')
            sym_pill.setWordWrap(False)
            sym_pill.setFixedHeight(22)
            sym_row.addWidget(sym_pill, 0, Qt.AlignmentFlag.AlignVCenter)
            sym_btn = self._button(tr('打开工作区 →', 'Open workspace →'), lambda: self.show_page('symmetric_cycle'), 'systemQuickButton')
            sym_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            sym_row.addWidget(sym_btn)
            layout.addWidget(sym_card)

        self.session_link = self._button('', lambda: self.show_page('files'), 'link')
        self.session_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.session_link.hide()
        layout.addWidget(self.session_link, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        return self._scroll(content)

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
            layout.addWidget(self._methods_panel(available, key))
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
        self.empty_label = self._label(tr('尚未导入文件。', 'No files imported.'), 'muted')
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
        self.axis_button.setVisible(canvas is not None)
        self.axis_button.setEnabled(canvas is not None and bool(canvas.figure.axes))
        title, _, enabled = self._primary_action()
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
        self.top_title.setText(self._titles[self.current_page])
        self.axis_button.setText(tr("X/Y 轴范围", "X/Y ranges"))
        self.axis_button.setToolTip(tr("设置 X/Y 轴上下限，应用到 Origin 导出。", "Set X/Y limits for the chart and Origin export."))
        self._update_session_link()
        if self.current_page == 'files':
            self._refresh_files()
        self.update_primary()

    def _update_session_link(self):
        self.session_link.setVisible(bool(self.records))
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
            self.empty_label.hide()
            self._refresh_file_row(index, record)
            self._update_file_details()

    def _refresh_files(self) -> None:
        self.file_table.setRowCount(len(self.records))
        self.empty_label.setVisible(not self.records)
        self.file_table.setVisible(bool(self.records))
        for row, record in enumerate(self.records):
            self._refresh_file_row(row, record)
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
            self.file_table.setItem(row, col, item)
        button = self._button(tr('打开', 'Open'), lambda: self.host.reopen_workbench_file(str(path), method), 'link')
        self.file_table.setCellWidget(row, 6, button)

    def _update_file_details(self) -> None:
        row = self.file_table.currentRow()
        selected = 0 <= row < len(self.records)
        self.file_table.setVisible(bool(self.records))
        self.outputs_title.setVisible(selected)
        self.file_details.setVisible(selected)
        if selected:
            outputs = self.records[row]['outputs']
            self.file_details.setPlainText('\n'.join((self.records[row]['path'], *outputs)))
        else:
            self.file_details.clear()
