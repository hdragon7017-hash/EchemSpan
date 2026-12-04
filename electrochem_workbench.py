"""Native navigation shell for the electrochemistry analysis workbench.

Scientific operations and importing remain owned by the host/workspaces.
"""
from __future__ import annotations

from i18n import tr
from tafel_help import APP_NAME

import os
from pathlib import Path
from typing import Iterable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication, QAbstractItemView, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QMenu, QPushButton, QScrollArea, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)


def _systems():
    return {
        'half': (tr('半电池', 'Half-cell'), tr('锂铜半电池 CE、充放电与界面分析', 'Li–Cu efficiency, charge/discharge and interface analysis'), (
            ('Aurbach CE', 'Neware NDAX', tr('总时间–电压曲线', 'Total time–voltage curve'), 'aurbach'),
            ('Tafel', 'CHI TXT / CSV', tr('实测曲线与拟合交点图', 'Measured curve and fitted intersection'), 'tafel'),
            (tr('半电池长循环 CE', 'Half-cell long-cycle CE'), tr('NDAX／循环汇总表', 'NDAX / cycle summary'), tr('循环号–库仑效率散点图', 'Cycle number–coulombic efficiency scatter plot'), 'long_ce'),
            (tr('充放电曲线', 'Charge/discharge curves'), tr('格式适配待定', 'Format support planned'), tr('电压–容量曲线', 'Voltage–capacity curves'), ''),
            (tr('成核过电位', 'Nucleation overpotential'), tr('格式适配待定', 'Format support planned'), tr('沉积初期电位与成核过电位', 'Initial plating potential and nucleation overpotential'), ''),
            (tr('阻抗 EIS / Rct', 'EIS / Rct'), tr('格式适配待定', 'Format support planned'), tr('Nyquist 图及界面阻抗', 'Nyquist plot and interfacial resistance'), ''),
            (tr('CV / ECSA 与活化过程', 'CV / ECSA and activation'), tr('格式适配待定', 'Format support planned'), tr('伏安曲线与面积分析', 'Voltammetry and surface area analysis'), ''),
        )),
        'symmetric': (tr('对称电池', 'Symmetric cell'), tr('沉积／剥离循环、极化与倍率响应', 'Plating/stripping cycles, polarization and rate response'), (
            (tr('循环与极化', 'Cycling and polarization'), tr('格式适配待定', 'Format support planned'), tr('总时间–电压与极化对比', 'Time–voltage and polarization'), ''),
            (tr('倍率性能', 'Rate performance'), tr('格式适配待定', 'Format support planned'), tr('分电流密度的电压响应', 'Voltage response at each current density'), ''),
        )),
        'full': (tr('全电池', 'Full cell'), tr('循环寿命、倍率与阻抗', 'Cycle life, rate performance and impedance'), (
            (tr('循环寿命与充放电', 'Cycle life and charge/discharge'), tr('格式适配待定', 'Format support planned'), tr('循环容量与充放电曲线', 'Capacity and charge/discharge curves'), ''),
            (tr('倍率性能', 'Rate performance'), tr('格式适配待定', 'Format support planned'), tr('倍率–比容量与分段对比', 'Rate-specific capacity and segment comparison'), ''),
            (tr('阻抗 EIS', 'EIS'), tr('格式适配待定', 'Format support planned'), tr('Nyquist 图及拟合参数', 'Nyquist plot and fit parameters'), ''),
            (tr('循环伏安 CV', 'Cyclic voltammetry (CV)'), tr('格式适配待定', 'Format support planned'), tr('电流–电位曲线', 'Current–potential curve'), ''),
        )),
        'common': (tr('通用方法', 'General methods'), tr('按测量方法进入分析', 'Browse by measurement method'), (
            ('Tafel', 'CHI TXT / CSV', tr('实测曲线与拟合交点图', 'Measured curve and fitted intersection'), 'tafel'),
        )),
    }

def _nav():
    return (('home', tr('工作台', 'Workbench')), ('files', tr('数据文件', 'Data files')), ('templates', tr('绘图模板', 'Plot templates')),
            ('half', tr('半电池', 'Half-cell')), ('symmetric', tr('对称电池', 'Symmetric cell')), ('full', tr('全电池', 'Full cell')),
            ('common', tr('通用方法', 'General methods')))

def _titles(systems):
    return {'home': tr('工作台', 'Workbench'), 'files': tr('数据文件', 'Data files'), 'templates': tr('绘图模板', 'Plot templates'),
               **{key: value[0] for key, value in systems.items()},
               'tafel': 'Tafel', 'aurbach': 'Aurbach CE', 'long_ce': tr('半电池长循环 CE', 'Half-cell long-cycle CE')}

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
        self._nav_buttons: dict[str, QPushButton] = {}
        self._pages: dict[str, QWidget] = {}
        self._detail_origin = 'half'
        self._systems = _systems()
        self._nav = _nav()
        self._titles = _titles(self._systems)
        self._build(tafel_page, aurbach_page, long_ce_page)
        self.show_page('home')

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
        self.setStyleSheet('''
            QWidget#WorkbenchShell { background: #f2f5f9; color: #142b48; font-family: "Microsoft YaHei"; font-size: 13px; }
            QWidget#workbenchContent { background: #f2f5f9; }
            QFrame#sidebar { background: #122844; }
            QLabel#brand { color: white; font-size: 15px; font-weight: 700; }
            QLabel#sidebarSection { color: #9bb3ce; font-size: 11px; }
            QPushButton#navButton { color: #e6eef8; text-align: left; border: 0; border-radius: 6px; padding: 10px 12px; background: transparent; font-weight: 600; }
            QPushButton#navButton:hover { background: #203f65; }
            QPushButton#navButton:checked { background: #2b4d76; border-left: 3px solid #72b5ff; }
            QFrame#topBar { background: white; border-bottom: 1px solid #d9e3ef; }
            QLabel#topTitle { color: #102b4d; font-weight: 700; }
            QLabel#pageTitle { color: #102b4d; font-size: 26px; font-weight: 700; }
            QLabel#sectionTitle { color: #102b4d; font-size: 17px; font-weight: 700; }
            QLabel#cardTitle { color: #102b4d; font-size: 15px; font-weight: 700; }
            QLabel#muted { color: #526b86; font-size: 12px; }
            QLabel#available { color: #087257; background: #e6f5ed; border-radius: 4px; padding: 4px 7px; font-size: 11px; font-weight: 700; }
            QLabel#planned { color: #8b5915; background: #f9f0e0; border-radius: 4px; padding: 4px 7px; font-size: 11px; font-weight: 700; }
            QFrame#workbenchPanel { background: white; border: 1px solid #d7e3f0; border-radius: 9px; }
            QPushButton#primary { color: white; background: #2363c5; border: 0; border-radius: 6px; padding: 9px 15px; font-weight: 700; }
            QPushButton#primary:hover { background: #1d53a7; }
            QPushButton#secondary { color: #1b5bb1; background: white; border: 1px solid #cbd9e9; border-radius: 6px; padding: 8px 12px; }
            QPushButton#secondary:hover { background: #edf4fd; }
            QPushButton#link { color: #1b5bb1; background: transparent; border: 0; text-align: left; padding: 5px 0; font-weight: 600; }
            QScrollArea#workbenchScroll { background: transparent; border: 0; }
            QTableWidget#fileTable { background: white; border: 1px solid #d7e3f0; border-radius: 6px; gridline-color: #e5edf5; }
            QTableWidget#fileTable QHeaderView::section { background: #edf2f8; color: #496480; border: 0; padding: 7px; }
            QTextEdit#fileDetails { background: white; border: 1px solid #d7e3f0; border-radius: 6px; color: #243f60; }
            QTabWidget::pane { border: 1px solid #d7e3f0; border-radius: 6px; background: white; }
            QTabBar::tab { color: #526b86; padding: 7px 12px; border-bottom: 2px solid transparent; }
            QTabBar::tab:selected { color: #174c9b; font-weight: 700; border-bottom: 2px solid #2160bb; }
            QTabBar::tab:hover:!selected { color: #174c9b; background: #edf4fd; }
        ''')
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        sidebar = QFrame(self)
        sidebar.setObjectName('sidebar')
        sidebar.setFixedWidth(184)
        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(12, 24, 12, 16)
        nav.setSpacing(3)
        brand = self._label(APP_NAME, 'brand')
        nav.addWidget(brand)
        nav.addSpacing(24)
        for key, title in self._nav:
            if key == 'half':
                nav.addSpacing(18)
                nav.addWidget(self._label(tr('按实验体系', 'By cell system'), 'sidebarSection'))
                nav.addSpacing(6)
            button = self._button(title, lambda k=key: self.show_page(k), 'navButton')
            button.setCheckable(True)
            nav.addWidget(button)
            self._nav_buttons[key] = button
        nav.addStretch(1)
        nav.addWidget(self._label(tr('本地工作区', 'Local workspace'), 'sidebarSection'))
        outer.addWidget(sidebar)
        right = QWidget(self)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        top = QFrame(right)
        top.setObjectName('topBar')
        top.setFixedHeight(62)
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(24, 8, 24, 8)
        self.top_title = self._label(tr('工作台', 'Workbench'), 'topTitle')
        top_layout.addWidget(self.top_title)
        top_layout.addStretch(1)
        top_layout.addWidget(self._label(tr('本地工作区', 'Local workspace'), 'muted'))
        top_layout.addSpacing(14)
        top_layout.addWidget(self._button(tr('＋  导入数据', '＋  Import data'), self.host.open_file_dialog, 'primary'))
        import_more = QPushButton(tr('更多', 'More'))
        import_more.setObjectName('secondary')
        import_more.setToolTip(tr('更多导入方式', 'More import options'))
        import_menu = QMenu(import_more)
        import_menu.addAction(tr('按 Tafel 导入…', 'Import as Tafel…'), self.host.open_tafel_files)
        import_menu.addAction(tr('按 Aurbach CE 导入…', 'Import as Aurbach CE…'), lambda: self.host.open_aurbach_ce(source=None))
        import_menu.addAction(tr('按长循环 CE 导入…', 'Import as long-cycle CE…'), lambda: self.host.open_long_cycle_ce(pick=True))
        import_menu.addAction(tr('选择文件夹（Tafel 批量）…', 'Choose folder (Tafel batch)…'), self.host.choose_folder)
        import_menu.addAction(tr('打开 Tafel 批量工作区', 'Open Tafel batch workspace'), self.host.open_batch_analysis)
        import_menu.addAction(tr('打开 Tafel 合成示例', 'Open Tafel demo'), self.host.open_demo)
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
            layout.setContentsMargins(22, 16, 22, 18)
            layout.addWidget(page)
            self._add_page(name, wrapper)
        self.detail_page = self._planned_detail_page()
        self.stack.addWidget(self.detail_page)

    def _add_page(self, name: str, widget: QWidget) -> None:
        self._pages[name] = widget
        self.stack.addWidget(widget)

    def _content(self) -> tuple[QWidget, QVBoxLayout]:
        content = QWidget()
        content.setObjectName('workbenchContent')
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 25, 24, 28)
        layout.setSpacing(16)
        return content, layout

    def _heading(self, layout: QVBoxLayout, title: str, subtitle: str) -> None:
        layout.addWidget(self._label(title, 'pageTitle'))
        layout.addWidget(self._label(subtitle, 'muted'))

    def _home(self) -> QWidget:
        content, layout = self._content()
        heading = QVBoxLayout()
        heading.setSpacing(6)
        self._heading(heading, tr('电化学分析工作台', 'Electrochemical analysis workbench'), tr('导入实验文件获取分析建议，或按电池体系选择方法。', 'Import experimental data for a suggested analysis, or browse by cell system.'))
        actions = QHBoxLayout()
        actions.addLayout(heading, 1)
        manual = QPushButton(tr('手动选择方法', 'Choose a method'))
        manual.setObjectName('secondary')
        menu = QMenu(manual)
        menu.addAction('Tafel', lambda: self.show_page('tafel'))
        menu.addAction('Aurbach CE', lambda: self.show_page('aurbach'))
        menu.addAction(tr('半电池长循环 CE', 'Half-cell long-cycle CE'), lambda: self.show_page('long_ce'))
        manual.setMenu(menu)
        actions.addWidget(manual, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(actions)
        layout.addWidget(self._label(tr('按实验体系', 'By cell system'), 'sectionTitle'))
        cards = QHBoxLayout()
        cards.setSpacing(12)
        for key in ('half', 'symmetric', 'full'):
            title, description, _ = self._systems[key]
            panel = self._panel()
            box = QVBoxLayout(panel)
            box.setContentsMargins(14, 12, 14, 12)
            badge = self._label(tr('已有可用方法', 'Methods available') if key == 'half' else tr('规划中', 'Planned'), 'available' if key == 'half' else 'planned')
            box.addWidget(badge, alignment=Qt.AlignmentFlag.AlignRight)
            box.addWidget(self._label(title, 'cardTitle'))
            box.addWidget(self._label(description, 'muted'))
            box.addStretch(1)
            box.addWidget(self._button(tr('查看分析方法  →', 'View methods  →'), lambda k=key: self.show_page(k), 'link'))
            cards.addWidget(panel, 1)
        layout.addLayout(cards)
        layout.addWidget(self._label(tr('已接入的分析方法', 'Available analysis methods'), 'sectionTitle'))
        layout.addWidget(self._methods_panel((
            ('Tafel', 'CHI TXT / CSV', tr('实测曲线与拟合交点图', 'Measured curve and fitted intersection'), 'tafel'),
            ('Aurbach CE', 'Neware NDAX', tr('总时间–电压曲线', 'Total time–voltage curve'), 'aurbach'),
            (tr('半电池长循环 CE', 'Half-cell long-cycle CE'), tr('NDAX／循环汇总表', 'NDAX / cycle summary'), tr('循环号–库仑效率散点图', 'Cycle number–coulombic efficiency scatter plot'), 'long_ce'),
        ), 'home'))
        layout.addStretch(1)
        return self._scroll(content)

    def _methods_panel(self, methods: Iterable[tuple], origin: str) -> QFrame:
        panel = self._panel()
        grid = QGridLayout(panel)
        grid.setContentsMargins(14, 10, 14, 10)
        grid.setHorizontalSpacing(12)
        for col, text in enumerate((tr('分析方法', 'Analysis'), tr('输入格式', 'Input format'), tr('目标图件', 'Output plot'), tr('状态', 'Status'), '')):
            grid.addWidget(self._label(text, 'muted'), 0, col)
        for row, (name, input_type, plot, target) in enumerate(methods, 1):
            grid.addWidget(self._label(name, 'cardTitle'), row, 0)
            grid.addWidget(self._label(input_type, 'muted'), row, 1)
            grid.addWidget(self._label(plot, 'muted'), row, 2)
            grid.addWidget(self._label(tr('可用', 'Available') if target else tr('规划中', 'Planned'), 'available' if target else 'planned'), row, 3)
            if target:
                callback = lambda k=target: self.show_page(k)
                text = tr('打开工作区 →', 'Open workspace →')
            else:
                callback = lambda n=name, p=plot, o=origin: self._show_planned(n, p, o)
                text = tr('查看详情 →', 'View details →')
            grid.addWidget(self._button(text, callback, 'link'), row, 4)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 3)
        return panel

    def _system_page(self, key: str) -> QWidget:
        content, layout = self._content()
        title, subtitle, methods = self._systems[key]
        layout.addWidget(self._button(tr('← 返回工作台', '← Back to workbench'), lambda: self.show_page('home'), 'link'), alignment=Qt.AlignmentFlag.AlignLeft)
        self._heading(layout, title, subtitle)
        layout.addWidget(self._methods_panel(methods, key))
        layout.addWidget(self._label(tr('规划方法待以该体系实测样本验证格式、计算口径和输出。', 'Planned methods require validation with representative measurements.'), 'muted'))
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
        box.addWidget(self._label(tr('规划中', 'Planned'), 'planned'), alignment=Qt.AlignmentFlag.AlignLeft)
        box.addWidget(self._label(tr('预期输出', 'Planned output'), 'sectionTitle'))
        self.detail_output = self._label('', 'muted')
        box.addWidget(self.detail_output)
        box.addWidget(self._label(tr('导入格式、计算口径和绘图模板待以该体系实测样本验证。', 'Input, calculation and plot template require validation with representative measurements.'), 'muted'))
        layout.addWidget(panel)
        layout.addStretch(1)
        return self._scroll(content)

    def _show_planned(self, name: str, output: str, origin: str) -> None:
        self._detail_origin = origin
        self.detail_title.setText(name)
        self.detail_output.setText(output)
        self.current_page = origin
        self.top_title.setText(name)
        self.stack.setCurrentWidget(self.detail_page)
        self._select_nav(origin)

    def _files(self) -> QWidget:
        content, layout = self._content()
        self._heading(layout, tr('数据文件', 'Data files'), tr('查看当前工作区的文件、分析状态和结果路径。', 'View source files, analysis status and output paths in this workspace.'))
        actions = QHBoxLayout()
        for text, callback in (
            (tr('导入数据', 'Import data'), self.host.open_file_dialog), (tr('打开项目…', 'Open project…'), self.host.open_project),
            (tr('保存项目…', 'Save project…'), self.host.save_project), (tr('Tafel 批量', 'Tafel batch'), self.host.open_batch_analysis),
        ):
            actions.addWidget(self._button(text, callback))
        actions.addStretch(1)
        layout.addLayout(actions)
        self.empty_label = self._label(tr('尚未导入文件。导入后可在此查看来源与方法。', 'Import a file to see its source and analysis method here.'), 'muted')
        layout.addWidget(self.empty_label)
        self.file_table = QTableWidget(0, 7)
        self.file_table.setObjectName('fileTable')
        self.file_table.setHorizontalHeaderLabels([tr('文件', 'File'), tr('原始路径', 'Source path'), tr('格式', 'Format'), tr('体系', 'Cell system'), tr('方法', 'Method'), tr('状态', 'Status'), ''])
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.file_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.file_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.file_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.file_table.itemSelectionChanged.connect(self._update_file_details)
        layout.addWidget(self.file_table, 1)
        layout.addWidget(self._label(tr('结果路径（可选择并复制）', 'Output paths (select and copy)'), 'sectionTitle'))
        self.file_details = QTextEdit()
        self.file_details.setObjectName('fileDetails')
        self.file_details.setReadOnly(True)
        self.file_details.setMaximumHeight(110)
        self.file_details.setPlaceholderText(tr('选择文件后显示关联的结果路径。', 'Select a file to see its outputs.'))
        layout.addWidget(self.file_details)
        return content

    def _templates(self) -> QWidget:
        content, layout = self._content()
        self._heading(layout, tr('绘图模板', 'Plot templates'), tr('模板按图型选择，在对应分析方法的导出中应用。', 'Choose the appropriate template in the analysis export settings.'))
        for title, desc, callback in (
            (tr('Tafel 论文双图', 'Tafel thesis plots'), tr('实测曲线与拟合交点分图，保留选区数据与交点。', 'Measured and fitted-intersection plots with selected observations.'), self._tafel_template),
            (tr('Aurbach CE 论文图', 'Aurbach CE thesis plot'), tr('总时间–电压，Origin 可编辑图形及工步表。', 'Editable Origin time–voltage plot with step data.'), self._aurbach_template),
            (tr('半电池长循环 CE 论文图', 'Half-cell long-cycle CE thesis plot'), tr('多样品选段散点图、全程对照和逐圈审计。', 'Selected and full-cycle scatter plots with cycle-level audit data.'), self._long_ce_template),
        ):
            panel = self._panel()
            box = QVBoxLayout(panel)
            box.setContentsMargins(16, 14, 16, 14)
            box.addWidget(self._label(tr('内置样式', 'Built-in style'), 'available'), alignment=Qt.AlignmentFlag.AlignLeft)
            box.addWidget(self._label(title, 'cardTitle'))
            box.addWidget(self._label(desc, 'muted'))
            box.addWidget(self._button(tr('前往导出设置 →', 'Go to export settings →'), callback, 'link'), alignment=Qt.AlignmentFlag.AlignLeft)
            layout.addWidget(panel)
        layout.addWidget(self._label(tr('绘图模板与实验面积、选区等参数模板分别管理。', 'Plot templates are managed separately from analysis parameter presets.'), 'muted'))
        layout.addStretch(1)
        return self._scroll(content)

    def _tafel_template(self) -> None:
        self.show_page('tafel')
        self.host.show_tafel_export_settings()

    def _aurbach_template(self) -> None:
        self.host.aurbach_workspace.show_export_settings()
        self.show_page('aurbach')

    def _long_ce_template(self) -> None:
        self.host.long_cycle_workspace.show_export_settings()
        self.show_page('long_ce')

    def _select_nav(self, page: str) -> None:
        selected = 'common' if page == 'tafel' else 'half' if page in ('aurbach', 'long_ce') else page
        for key, button in self._nav_buttons.items():
            button.setChecked(key == selected)

    def show_page(self, page: str) -> None:
        if page not in self._pages:
            raise ValueError(f'Unknown workbench page: {page}')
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
        self._select_nav(page)

    @staticmethod
    def _identity(path: str | Path) -> str:
        try:
            return os.path.normcase(os.fspath(Path(path).resolve()))
        except (OSError, RuntimeError):
            return os.path.normcase(os.path.abspath(path))

    def record_file(self, path: str | Path, method: str, status: str | None, outputs=()) -> None:
        if method not in ('tafel', 'aurbach', 'long_ce', ''):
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
        if self.current_page == 'files' and not self._syncing_files:
            self.file_table.setRowCount(len(self.records))
            self.empty_label.hide()
            self._refresh_file_row(index, record)
            self._update_file_details()

    def _refresh_files(self) -> None:
        self.file_table.setRowCount(len(self.records))
        self.empty_label.setVisible(not self.records)
        for row, record in enumerate(self.records):
            self._refresh_file_row(row, record)
        self._update_file_details()

    def _refresh_file_row(self, row: int, record: dict) -> None:
        path = Path(record['path'])
        method = record['method']
        system = {'tafel': tr('通用方法', 'General methods'), 'aurbach': tr('半电池', 'Half-cell'), 'long_ce': tr('半电池', 'Half-cell')}.get(method, tr('待确认', 'Needs confirmation'))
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
        if 0 <= row < len(self.records):
            outputs = self.records[row]['outputs']
            self.file_details.setPlainText('\n'.join(outputs) if outputs else tr('暂无关联结果。', 'No associated outputs.'))
        else:
            self.file_details.clear()
