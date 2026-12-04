"""Language preference and translations for the desktop interface."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QLibraryInfo, QSettings, Qt, QTranslator
from PyQt6.QtGui import QActionGroup
from PyQt6.QtWidgets import QMessageBox


LANGUAGES = {"en": "English", "zh_CN": "简体中文"}
DEFAULT_LANGUAGE = "en"

# Standalone analysis callers retain their original diagnostics. The desktop
# entry point loads the saved preference before it creates any widgets.
_language = "zh_CN"


def tr(zh: str, en: str) -> str:
    return en if _language == "en" else zh


def _settings() -> QSettings:
    return QSettings("TafelAnalyzer", "Interface")


def _preferred_language(settings: QSettings) -> str:
    value = settings.value("language", DEFAULT_LANGUAGE, type=str)
    return value if value in LANGUAGES else DEFAULT_LANGUAGE


def initialize_language(app) -> None:
    global _language
    _language = _preferred_language(_settings())
    # Use Qt's translated dialogs even when Windows uses another language.
    app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    translator = getattr(app, "_interface_translator", None)
    if translator is not None:
        app.removeTranslator(translator)
        app._interface_translator = None
    if _language == "zh_CN":
        directory = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
        translator = QTranslator(app)
        if translator.load(str(directory / "qtbase_zh_CN.qm")):
            app.installTranslator(translator)
            app._interface_translator = translator


def add_language_menu(menu_bar, parent) -> None:
    settings = _settings()
    menu = menu_bar.addMenu(tr("语言", "Language"))
    group = QActionGroup(menu)
    actions = {}
    for code, label in LANGUAGES.items():
        action = menu.addAction(label)
        action.setCheckable(True)
        action.setChecked(code == _preferred_language(settings))
        action.setData(code)
        group.addAction(action)
        actions[code] = action

    def save_language(action) -> None:
        code = action.data()
        previous = _preferred_language(settings)
        if code == previous:
            return
        settings.setValue("language", code)
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            actions[previous].setChecked(True)
            QMessageBox.warning(parent, menu.title(), tr(
                "无法保存语言设置。", "The language preference could not be saved.",
            ))
        elif code != _language:
            QMessageBox.information(parent, menu.title(), tr(
                "下次启动软件时将使用{language}。", "{language} will be used the next time you open the app.",
            ).format(language=LANGUAGES[code]))

    group.triggered.connect(save_language)
