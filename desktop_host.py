"""One Qt analysis session shared by the Tauri home and interactive viewers."""
import json
from PyQt6.QtCore import QObject, QProcess, QTimer
from PyQt6.QtWidgets import QApplication

from desktop_scene import chart_packet, home_packet
from i18n import set_language, tr
from symmetric_native import ENGINE


def dispatch(window, event):
    """Only user-facing actions are routable. No widget names come from IPC."""
    action = event.get("action")
    book = window.workbench
    if action == "workspace":
        route = event.get("route")
        if route not in {entry[0] for entry in book._tile_info()}:
            return False
        path = event.get("path")
        if path and isinstance(path, str):
            window.reopen_workbench_file(path, "long_ce" if route == "cycle_profiles" else route)
            if route == "cycle_profiles":
                book.show_page(route)
        else:
            book.show_page(route)
        return True
    if action == "drop":
        paths = event.get("paths")
        if isinstance(paths, list) and paths and all(isinstance(p, str) for p in paths):
            window.import_electrochem_paths(paths)
            return True
        return False
    if action in {entry[0] for entry in book._tile_info()} | {"files", "templates", *book._systems}:
        book.show_page(action)
        return True
    commands = {"import": window.open_file_dialog, "project": window.open_project,
                "batch": window.open_batch_analysis, "demo": window.open_demo,
                "help": window.show_quick_start}
    if action in commands:
        commands[action]()
        return True
    return False


class Desktop(QObject):
    def __init__(self, window, classic=False, *, probe=False):
        super().__init__(window)
        self.window = window
        self.classic = classic
        self.probe = probe
        self.children_running = {}
        self.probe_results = []
        window.desktop = self
        QApplication.instance().aboutToQuit.connect(self.shutdown)

    def busy(self):
        return self.window._origin_worker is not None or any(
            getattr(page, "worker", None) is not None for page in self.window._workspaces.values())

    def home(self):
        if self.classic or self.busy() or not ENGINE.is_file():
            self.window.show()
            return
        if "home" not in self.children_running:
            self.window.sync_workbench_files()
            self.launch("home", home_packet(self.window.workbench))

    def chart(self):
        if "plot" in self.children_running:
            self.window.show_error(tr("请先关闭现有交互图。", "Close the current interactive view first."))
            return
        book = self.window.workbench
        canvas = book._active_canvas()
        if canvas is None:
            return
        try:
            snapshot = chart_packet(canvas, book.top_title.text())
        except (ValueError, TypeError, AttributeError, RuntimeError, OverflowError) as exc:
            self.window.show_error(str(exc))
            return
        self.launch("plot", snapshot)

    def launch(self, kind, payload):
        import sys
        from pathlib import Path
        from PyQt6.QtCore import QProcessEnvironment
        process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("ECHEMSPAN_ORIGIN_HOST", sys.executable)
        env.remove("ECHEMSPAN_ORIGIN_SCRIPT")
        if not getattr(sys, "frozen", False):
            env.insert("ECHEMSPAN_ORIGIN_SCRIPT", str(Path(__file__).with_name("tafel_analyzer.py").resolve()))
        process.setProcessEnvironment(env)
        self.children_running[kind] = process
        timer = QTimer(process)
        timer.setSingleShot(True)
        ready = False
        result = {}

        def read():
            nonlocal ready, result
            while process.canReadLine():
                try:
                    event = json.loads(bytes(process.readLine()))
                except (ValueError, UnicodeError):
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("ready"):
                    ready = True
                    timer.stop()
                    if kind == "home" and not self.probe:
                        if self.window.workbench.route != "home" or self.busy():
                            process.kill()
                        else:
                            self.window.hide()
                else:
                    result = event

        def finish(code, *_):
            if self.children_running.get(kind) is not process:
                return
            timer.stop()
            read()
            del self.children_running[kind]
            process.deleteLater()
            if self.probe:
                self.probe_results.append((code, ready, result))
                return
            if code != 0 or not ready or "error" in result:
                if kind == "home":
                    self.classic = True
                    self.window.show()
                else:
                    self.window.show_error(tr("交互图不可用，原图仍可操作。", "Interactive view unavailable. Use the original chart."))
                return
            if kind == "plot":
                return
            self.resume(result)

        process.readyReadStandardOutput.connect(read)
        process.finished.connect(finish)
        process.errorOccurred.connect(lambda err: finish(-1) if err == QProcess.ProcessError.FailedToStart else None)
        timer.timeout.connect(process.kill)
        timer.start(15000)
        process.start(str(ENGINE), ["--desktop-probe" if self.probe else "--desktop"])
        process.write(payload)
        process.closeWriteChannel()

    def resume(self, result):
        if not result:
            # A hidden Qt window otherwise bypasses the save prompt on close.
            if self.window._has_unsaved_project_changes() or self.busy():
                self.window.show()
                self.window.close()
            else:
                QApplication.instance().quit()
            return
        if result.get("action") == "language":
            if set_language("zh_CN" if tr("工作台", "Workbench") == "Workbench" else "en"):
                self.home()
                return
        self.classic = result.get("action") == "classic"
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()
        dispatch(self.window, result)

    def shutdown(self):
        children = list(self.children_running.values())
        self.children_running.clear()
        for child in children:
            child.kill()
            child.waitForFinished(1500)

def check_desktop(app, window):
    """Exercise the installed WebView and the same pipe used in interactive mode."""
    import time
    from PyQt6.QtCore import Qt
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    desktop = Desktop(window, probe=True)

    def result():
        deadline = time.monotonic() + 25
        while desktop.children_running and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        if not desktop.probe_results:
            raise RuntimeError("WebView probe timeout")
        code, ready, report = desktop.probe_results.pop()
        if code or not ready or "error" in report:
            raise RuntimeError(report.get("error", "WebView startup failed"))
        return report

    try:
        desktop.home()
        home = result()
        if home["overflow"] or len(home["routes"]) != 8 or home["sections"] != dict(home=8, files=0, half=4, full=2, symmetric=2, common=1):
            return 1
        dispatch(window, {"action": "tafel"})
        window.open_demo()
        for widget, value in zip((window.cathodic_low, window.cathodic_high,
                                  window.anodic_low, window.anodic_high), (-.06, -.03, .03, .06)):
            widget.setValue(value)
        window.calculate()
        app.processEvents()
        before = window.current_result
        if before is None:
            return 1
        desktop.chart()
        plot = result()
        return int(not (plot["points"] >= len(before.log_current_density) and plot["changed"]
                        and plot["restored"] and before is window.current_result))
    finally:
        desktop.shutdown()
        window.hide()
        window.close()
