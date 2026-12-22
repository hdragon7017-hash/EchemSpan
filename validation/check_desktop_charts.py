"""Verify WebView chart coordinates against the open workspaces, without opening desktop windows."""
from pathlib import Path
import argparse
import json
import struct
import sys
import time

import numpy as np
from matplotlib.collections import LineCollection, PathCollection
from PyQt6.QtCore import Qt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop_host import Desktop, dispatch
from desktop_scene import chart_packet
from tafel_analyzer import QApplication, TafelMainWindow


def compare(canvas, name):
    payload = chart_packet(canvas, name)
    size = struct.unpack_from("<Q", payload)[0]
    meta = json.loads(payload[8:8+size])
    pos = 8 + (size + 7) // 8 * 8
    original = []
    for ax in canvas.figure.axes:
        if not ax.get_visible():
            continue
        for artist in sorted([*ax.lines, *ax.collections], key=lambda item: item.get_zorder()):
            if not artist.get_visible():
                continue
            if isinstance(artist, LineCollection):
                original.extend(p.vertices for p in artist.get_paths() if len(p.vertices))
            elif isinstance(artist, PathCollection):
                original.append(artist.get_offsets())
            else:
                original.append(artist.get_xydata())
    assert len(original) == len(meta["series"])
    for item, coords in zip(meta["series"], original):
        assert item["n"] == len(coords)
        for col in coords.T:
            np.testing.assert_array_equal(col, np.frombuffer(payload, dtype="<f8", offset=pos, count=len(col)))
            pos += 8 * len(col)
    assert pos == len(payload)
    return sum(len(x) for x in original)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("half", "full", "rate", "aurbach", "symmetric"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    app = QApplication([])
    window = TafelMainWindow()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.resize(1440, 900)
    window.show()
    desktop = Desktop(window, probe=True)

    def wait(page=None):
        deadline = time.monotonic() + 60
        for _ in range(5):
            app.processEvents()
        while desktop.children_running or (page and page.worker is not None):
            assert time.monotonic() < deadline
            app.processEvents()
            time.sleep(.01)

    def verify(name):
        wait()
        book = window.workbench
        assert book.interactive_plot.isVisible()
        points = compare(book._active_canvas(), name)
        book.interactive_plot.click()
        wait()
        code, ready, report = desktop.probe_results.pop()
        assert code == 0 and ready and "error" not in report
        assert report["points"] == points and report["restored"] and report["changed"]
        print(name, points, flush=True)

    try:
        dispatch(window, {"action": "tafel"})
        window.open_demo()
        for box, value in zip((window.cathodic_low, window.cathodic_high, window.anodic_low,
                               window.anodic_high), (-.06, -.03, .03, .06)):
            box.setValue(value)
        window.calculate()
        verify("tafel")
        window.open_aurbach_ce(source=args.aurbach)
        wait(window.aurbach_workspace)
        verify("aurbach")
        for route, path in (("long_ce", args.half), ("full_cycling", args.full),
                            ("full_rate", args.rate), ("symmetric_cycle", args.symmetric),
                            ("symmetric_rate", args.symmetric)):
            dispatch(window, {"action": route})
            page = window.workspace_for(route)
            page.load_paths([path])
            wait(page)
            if route.startswith("full"):
                page.table.item(0, 1).setText("10")
                page.table.item(0, 2).setText("0")
            verify(route)
            if route == "long_ce":
                dispatch(window, {"action": "cycle_profiles"})
                wait(page)
                verify("profiles")
            elif route.startswith("full") or route == "symmetric_cycle":
                page.tabs.setCurrentIndex(1)
                wait(page)
                verify(route + "-profiles" if route.startswith("full") else "polarization")
    finally:
        desktop.shutdown()
        window.hide()
        window.close()


if __name__ == "__main__":
    main()
