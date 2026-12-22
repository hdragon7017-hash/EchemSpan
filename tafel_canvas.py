"""Qt canvas guard for pending Matplotlib draws during window teardown."""
from __future__ import annotations

from PyQt6 import sip
from PyQt6.QtCore import QByteArray, QSize, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT

from i18n import tr


_TOOLBAR_ZH = {
    "home": ("初始视图", "恢复初始视图"),
    "back": ("后退", "返回上一个视图"),
    "forward": ("前进", "前往下一个视图"),
    "pan": ("平移", "左键平移，右键缩放。按 x 或 y 限定轴，按 Ctrl 固定纵横比。"),
    "zoom": ("缩放", "拖动选择缩放区域。按 x 或 y 限定轴。"),
    "configure_subplots": ("子图", "调整子图范围和间距"),
    "edit_parameters": ("图形设置", "编辑坐标轴、曲线和图像属性"),
    "save_figure": ("保存图像", "保存当前图像"),
}

_TOOLBAR_SVG_PATHS = {
    "home": "M3 10.5L12 3l9 7.5 M5.5 9.5V20h13V9.5",
    "back": "M15 18l-6-6 6-6",
    "forward": "M9 18l6-6-6-6",
    "pan": "M12 2.5v19 M2.5 12h19 M12 2.5l-2.5 2.5 M12 2.5l2.5 2.5 M12 21.5l-2.5-2.5 M12 21.5l2.5-2.5 M2.5 12l2.5-2.5 M2.5 12l2.5 2.5 M21.5 12l-2.5-2.5 M21.5 12l-2.5 2.5",
    "zoom": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z M20.5 20.5l-4.2-4.2 M11 8v6 M8 11h6",
    "configure_subplots": "M4 20v-6 M4 10V4 M12 20v-8 M12 8V4 M20 20v-4 M20 12V4 M2 14h4 M10 8h4 M18 16h4",
    "edit_parameters": "M4 20h16 M4 20V4 M7 15l4-5 3.5 3 4.5-6",
    "save_figure": "M19 20H5a1.5 1.5 0 0 1-1.5-1.5v-13A1.5 1.5 0 0 1 5 4h11l4.5 4.5v10A1.5 1.5 0 0 1 19 20z M16.5 20v-6.5h-9V20 M7.5 4v4.5h7",
}


def _toolbar_svg_pixmap(path: str, color: str) -> QPixmap:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{path}" stroke="{color}" stroke-width="1.75" fill="none" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return pixmap


def _toolbar_icon(name: str) -> QIcon | None:
    path = _TOOLBAR_SVG_PATHS.get(name)
    if not path:
        return None
    icon = QIcon(_toolbar_svg_pixmap(path, "#475467"))
    icon.addPixmap(_toolbar_svg_pixmap(path, "#0F6E6E"), QIcon.Mode.Normal, QIcon.State.On)
    icon.addPixmap(_toolbar_svg_pixmap(path, "#0F6E6E"), QIcon.Mode.Active, QIcon.State.On)
    icon.addPixmap(_toolbar_svg_pixmap(path, "#101828"), QIcon.Mode.Active, QIcon.State.Off)
    icon.addPixmap(_toolbar_svg_pixmap(path, "#CBD5E1"), QIcon.Mode.Disabled, QIcon.State.Off)
    return icon


class TafelNavigationToolbar(NavigationToolbar2QT):
    def __init__(self, canvas, parent=None, coordinates=True):
        self.toolitems = [
            (tr(_TOOLBAR_ZH[callback][0], label),
             tr(_TOOLBAR_ZH[callback][1], tooltip), icon, callback)
            if callback in _TOOLBAR_ZH else (label, tooltip, icon, callback)
            for label, tooltip, icon, callback in NavigationToolbar2QT.toolitems
        ]
        super().__init__(canvas, parent, coordinates=coordinates)
        self.setObjectName("plotToolbar")
        self.setIconSize(QSize(16, 16))
        self.setContentsMargins(6, 2, 6, 2)
        for name, action in getattr(self, "_actions", {}).items():
            icon = _toolbar_icon(name)
            if icon is not None:
                action.setIcon(icon)
        loc = getattr(self, "locLabel", None)
        if loc is not None:
            loc.setObjectName("plotCoordinates")


class TafelFigureCanvas(FigureCanvasQTAgg):
    """Ignore a queued draw if Qt has already deleted the canvas widget."""

    plot_limits = None

    def draw(self, *args, **kwargs):
        # Matplotlib schedules draw_idle with a zero-delay Qt timer. A user can
        # close a newly opened window before that callback runs; the Python
        # wrapper may then outlive its deleted C++ QWidget.
        if sip.isdeleted(self):
            return None
        try:
            if self.plot_limits is not None and self.figure.axes:
                self.plot_limits.apply_mpl(self.figure.axes[0])
                right = getattr(self, "right_axis", None)
                if right is not None and self.plot_limits.right_y is not None:
                    right.set_ylim(*self.plot_limits.right_y)
            return super().draw(*args, **kwargs)
        except RuntimeError as error:
            # Qt can invalidate a child QWidget as its parent is torn down
            # just before sip reports the wrapper deleted. Suppress only that
            # specific teardown condition; propagate drawing/runtime errors.
            message = str(error)
            if "wrapped C/C++ object" in message and "has been deleted" in message:
                return None
            raise
