"""Run from a fresh Windows Python process. Excludes one-file extraction."""
import ctypes
import os
from pathlib import Path
import sys
from time import perf_counter


def working_set_mib():
    # PROCESS_MEMORY_COUNTERS contains two DWORDs followed by eight SIZE_Ts.
    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_uint32), ("faults", ctypes.c_uint32),
                    ("peak", ctypes.c_size_t), ("working_set", ctypes.c_size_t),
                    ("other", ctypes.c_size_t * 6)]

    counts = Counters()
    counts.cb = ctypes.sizeof(counts)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(counts), counts.cb):
        raise ctypes.WinError()
    return counts.working_set / 2**20


def main():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    start = perf_counter()
    import tafel_analyzer as ta

    app = ta.QApplication([])
    ta.initialize_language(app)
    window = ta.TafelMainWindow()
    window.show()

    def report(route, began):
        app.processEvents()
        app.processEvents()
        print(f"{route} {perf_counter() - began:.3f} {working_set_mib():.1f}", flush=True)

    report("home", start)
    deferred = {"openpyxl", "pandas", "originpro", "aurbach_gui", "long_cycle_ce_gui",
                "symmetric_workspace", "full_cell_workspace"}
    loaded = deferred.intersection(sys.modules)
    if loaded or window._workspaces:
        raise RuntimeError(f"Unexpected eager loading: {loaded}, {list(window._workspaces)}")
    for route in ("aurbach", "long_ce", "cycle_profiles", "symmetric_cycle", "symmetric_rate",
                  "full_cycling", "full_rate", "tafel", "home", "long_ce"):
        start = perf_counter()
        window.workbench.show_page(route)
        report(route, start)
    window.close()


if __name__ == "__main__":
    main()
