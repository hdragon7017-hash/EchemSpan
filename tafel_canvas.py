"""Qt canvas guard for pending Matplotlib draws during window teardown."""
from __future__ import annotations

from PyQt6 import sip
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


class TafelNavigationToolbar(NavigationToolbar2QT):
    def __init__(self, canvas, parent=None, coordinates=True):
        self.toolitems = [
            (tr(_TOOLBAR_ZH[callback][0], label),
             tr(_TOOLBAR_ZH[callback][1], tooltip), icon, callback)
            if callback in _TOOLBAR_ZH else (label, tooltip, icon, callback)
            for label, tooltip, icon, callback in NavigationToolbar2QT.toolitems
        ]
        super().__init__(canvas, parent, coordinates=coordinates)


class TafelFigureCanvas(FigureCanvasQTAgg):
    """Ignore a queued draw if Qt has already deleted the canvas widget."""

    def draw(self, *args, **kwargs):
        # Matplotlib schedules draw_idle with a zero-delay Qt timer. A user can
        # close a newly opened window before that callback runs; the Python
        # wrapper may then outlive its deleted C++ QWidget.
        if sip.isdeleted(self):
            return None
        try:
            return super().draw(*args, **kwargs)
        except RuntimeError as error:
            # Qt can invalidate a child QWidget as its parent is torn down
            # just before sip reports the wrapper deleted. Suppress only that
            # specific teardown condition; propagate drawing/runtime errors.
            message = str(error)
            if "wrapped C/C++ object" in message and "has been deleted" in message:
                return None
            raise
