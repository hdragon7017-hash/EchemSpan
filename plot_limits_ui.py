"""Shared editor for limits passed unchanged to the export worker."""
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QLabel, QPushButton

from i18n import tr
from plot_limits import PlotLimits


def edit_plot_limits(canvas, parent):
    axes = canvas.figure.axes[0]
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("X/Y 轴范围", "X/Y ranges"))
    form = QFormLayout(dialog)
    instructions = QLabel(tr("设置图中可见范围，导出的 Origin 图使用同样的上下限。",
                             "Set the visible limits for this plot and the exported Origin graph."))
    instructions.setWordWrap(True)
    form.addRow(instructions)
    fields = []
    right = getattr(canvas, "right_axis", None)
    labels = [tr("X 轴最小值", "X minimum"), tr("X 轴最大值", "X maximum"),
              tr("Y 轴最小值", "Y minimum"), tr("Y 轴最大值", "Y maximum")]
    bounds = [*axes.get_xlim(), *axes.get_ylim()]
    if right is not None:
        labels += [tr("右 Y 轴最小值", "Right Y minimum"), tr("右 Y 轴最大值", "Right Y maximum")]
        bounds += list(right.get_ylim())
    for title, bounds in zip(labels, bounds):
        field = QLineEdit(format(bounds, ".10g"))
        form.addRow(title, field)
        fields.append(field)
    error = QLabel()
    error.setWordWrap(True)
    form.addRow(error)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    reset = QPushButton(tr("恢复自动", "Reset to auto"))
    buttons.addButton(reset, QDialogButtonBox.ButtonRole.ResetRole)
    form.addRow(buttons)

    def apply():
        try:
            values = [float(field.text()) for field in fields]
            canvas.plot_limits = PlotLimits(tuple(values[:2]), tuple(values[2:4]),
                                           tuple(values[4:]) if right is not None else None)
        except (ValueError, OverflowError):
            error.setText(tr("请输入有限数值，最小值须小于最大值。", "Enter finite values with each minimum below its maximum."))
            return
        dialog.accept()

    def clear():
        canvas.plot_limits = None
        axes.autoscale()
        if right is not None:
            right.autoscale()
        dialog.accept()

    buttons.accepted.connect(apply)
    buttons.rejected.connect(dialog.reject)
    reset.clicked.connect(clear)
    if dialog.exec():
        canvas.draw_idle()
        return True
    return False
