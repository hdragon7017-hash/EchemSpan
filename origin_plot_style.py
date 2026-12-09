"""Thesis line widths for native Origin line graphs."""

THESIS_LINE_WIDTH_PT = 3


def set_line_width(layer, index):
    layer.lt_exec(f"range thesisLine = !{index}; set thesisLine -w {THESIS_LINE_WIDTH_PT * 500};")


def set_frame_width(layer):
    for side in ("x", "y", "x2", "y2"):
        layer.lt_exec(f"layer.{side}.thickness={THESIS_LINE_WIDTH_PT};")
    layer.lt_exec("layer.x2.showopposite=1; layer.y2.showopposite=1;")
