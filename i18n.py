"""Language preference and runtime translations for the desktop interface."""
from __future__ import annotations

from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
import re
from string import Formatter
import sys
from threading import RLock

from PyQt6.QtCore import QLibraryInfo, QSettings, QSignalBlocker, Qt, QTranslator
from PyQt6.QtGui import QAction, QActionGroup
from PyQt6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QApplication, QComboBox, QGroupBox,
    QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QTabWidget,
    QTableWidget, QTextEdit, QToolBox, QTreeWidget,
)


LANGUAGES = {"en": "English", "zh_CN": "简体中文"}
DEFAULT_LANGUAGE = "en"

# Non-UI callers keep their original diagnostics until the desktop entry point
# loads the preference. Calls also record translation pairs for live widgets.
_language = "zh_CN"
_catalog: OrderedDict[tuple[str, str], None] = OrderedDict()
_static_catalog: dict[tuple[str, str], None] = {}
_catalog_lock = RLock()
_CATALOG_LIMIT = 4096
_active_translation = None


@lru_cache(maxsize=1024)
def _literal_strings(code) -> frozenset[str]:
    """Keep reusable literal translations independent of the dynamic-text cache."""
    return frozenset(value for value in code.co_consts if isinstance(value, str))


def tr(zh: str, en: str) -> str:
    if zh != en and len(zh) <= 16384 and len(en) <= 16384:
        pair = (zh, en)
        literals = _literal_strings(sys._getframe(1).f_code)
        is_literal = zh in literals and en in literals
        with _catalog_lock:
            if is_literal:
                _static_catalog[pair] = None
            else:
                _catalog[pair] = None
                _catalog.move_to_end(pair)
                if len(_catalog) > _CATALOG_LIMIT:
                    _catalog.popitem(last=False)
    return en if _language == "en" else zh


def _settings() -> QSettings:
    return QSettings("TafelAnalyzer", "Interface")


def _preferred_language(settings: QSettings) -> str:
    value = settings.value("language", DEFAULT_LANGUAGE, type=str)
    return value if value in LANGUAGES else DEFAULT_LANGUAGE


def _set_qt_translation(app) -> None:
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


def initialize_language(app) -> None:
    global _language
    _language = _preferred_language(_settings())
    app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    _set_qt_translation(app)


def _template_pattern(template: str):
    """Match formatted messages while keeping substituted values unchanged."""
    pieces = []
    fields: dict[str, str] = {}
    fixed_characters = 0
    try:
        for literal, field, _, _ in Formatter().parse(template):
            pieces.append(re.escape(literal))
            fixed_characters += len(literal.strip())
            if field is not None:
                if not field.isidentifier():
                    return None
                group = fields.get(field)
                if group:
                    pieces.append(f"(?P={group})")
                else:
                    group = f"value{len(fields)}"
                    fields[field] = group
                    pieces.append(f"(?P<{group}>[\\s\\S]*?)")
    except ValueError:
        return None
    if not fields or fixed_characters < 3:
        return None
    return re.compile("".join(pieces) + r"\Z"), fields


def _render_template(template: str, values: dict[str, str]) -> str | None:
    pieces = []
    try:
        for literal, field, _, _ in Formatter().parse(template):
            pieces.append(literal)
            if field is not None:
                if field not in values:
                    return None
                pieces.append(values[field])
    except ValueError:
        return None
    return "".join(pieces)


def _translator(source_language: str, target_language: str):
    with _catalog_lock:
        pairs = tuple(_static_catalog) + tuple(_catalog)
    source_index = 0 if source_language == "zh_CN" else 1
    target_index = 0 if target_language == "zh_CN" else 1
    exact = {}
    patterns = []
    for pair in pairs:
        source, target = pair[source_index], pair[target_index]
        exact.setdefault(source, target)
        compiled = _template_pattern(source) if len(source) <= 2048 else None
        if compiled is not None:
            patterns.append((compiled, target))
    # Prefer specific format strings to broad patterns containing user values.
    patterns.sort(key=lambda item: len(item[0][0].pattern), reverse=True)

    @lru_cache(maxsize=2048)
    def translate(text: str) -> str:
        if not text:
            return text
        if text in exact:
            return exact[text]
        if len(text) > 4096:
            return text
        for (pattern, fields), target in patterns:
            match = pattern.fullmatch(text)
            if match:
                rendered = _render_template(target, {field: match.group(group) for field, group in fields.items()})
                if rendered is not None:
                    return rendered
        return text

    return translate


def _translate_widgets(app, translate) -> None:
    """Update display text only, preserving values, selections and user data."""
    from PyQt6 import sip

    def update(getter, setter) -> None:
        current = getter()
        translated = translate(current)
        if translated != current:
            setter(translated)

    widgets = tuple(app.allWidgets())
    actions = set()
    for widget in widgets:
        if sip.isdeleted(widget):
            continue
        blocker = QSignalBlocker(widget)
        try:
            if not widget.property("userDataText"):
                update(widget.windowTitle, widget.setWindowTitle)
                update(widget.toolTip, widget.setToolTip)
                update(widget.statusTip, widget.setStatusTip)
                update(widget.accessibleName, widget.setAccessibleName)
                update(widget.accessibleDescription, widget.setAccessibleDescription)
            if isinstance(widget, (QLabel, QAbstractButton)) and not widget.property("userDataText"):
                update(widget.text, widget.setText)
            elif isinstance(widget, QGroupBox):
                update(widget.title, widget.setTitle)
            elif isinstance(widget, QMenu):
                update(widget.title, widget.setTitle)
            if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
                update(widget.placeholderText, widget.setPlaceholderText)
            if isinstance(widget, QAbstractSpinBox) and hasattr(widget, "specialValueText"):
                update(widget.specialValueText, widget.setSpecialValueText)
            if isinstance(widget, QComboBox):
                editing = widget.isEditable()
                edit_text = widget.currentText() if editing else ""
                current = widget.currentIndex()
                selected_item = widget.itemText(current) if current >= 0 else None
                for index in range(widget.count()):
                    if widget.property("userDataCombo") and widget.itemData(index) not in (None, ""):
                        continue
                    old_text = widget.itemText(index)
                    new_text = translate(old_text)
                    if new_text != old_text:
                        widget.setItemText(index, new_text)
                if editing and edit_text != selected_item and edit_text != widget.currentText():
                    widget.setEditText(edit_text)
            if isinstance(widget, QTabWidget):
                for index in range(widget.count()):
                    old_text = widget.tabText(index)
                    new_text = translate(old_text)
                    if new_text != old_text:
                        widget.setTabText(index, new_text)
            if isinstance(widget, QToolBox):
                for index in range(widget.count()):
                    old_text = widget.itemText(index)
                    new_text = translate(old_text)
                    if new_text != old_text:
                        widget.setItemText(index, new_text)
            if isinstance(widget, QTableWidget):
                for index in range(widget.columnCount()):
                    item = widget.horizontalHeaderItem(index)
                    if item:
                        update(item.text, item.setText)
                for index in range(widget.rowCount()):
                    item = widget.verticalHeaderItem(index)
                    if item:
                        update(item.text, item.setText)
            if isinstance(widget, QTreeWidget):
                for index in range(widget.columnCount()):
                    item = widget.headerItem()
                    if item:
                        old_text = item.text(index)
                        new_text = translate(old_text)
                        if new_text != old_text:
                            item.setText(index, new_text)
            actions.update(widget.actions())
        finally:
            del blocker
    for action in actions:
        if sip.isdeleted(action):
            continue
        update(action.text, action.setText)
        update(action.toolTip, action.setToolTip)
        update(action.statusTip, action.setStatusTip)


def translate_during_switch(text: str) -> str:
    """Translate a derived display value retained from the previous language."""
    return _active_translation(text) if _active_translation is not None else text


def set_language(code: str, *, app=None, settings: QSettings | None = None) -> bool:
    """Persist and immediately apply a supported language to existing windows."""
    global _language, _active_translation
    if code not in LANGUAGES:
        raise ValueError(f"Unsupported language: {code}")
    settings = settings or _settings()
    previous = _preferred_language(settings)
    if previous != code:
        settings.setValue("language", code)
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            return False
    if code == _language:
        return True
    app = app or QApplication.instance()
    old = _language
    translate = _translator(old, code)
    _language = code
    if app is not None:
        _active_translation = translate
        try:
            _set_qt_translation(app)
            _translate_widgets(app, translate)
            from PyQt6 import sip
            for widget in tuple(app.allWidgets()):
                if not sip.isdeleted(widget):
                    callback = getattr(widget, "retranslate_language", None)
                    if callable(callback):
                        callback()
        finally:
            _active_translation = None
    return True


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

    def change_language(action) -> None:
        previous = _language
        if not set_language(action.data(), settings=settings):
            actions[previous].setChecked(True)
            QMessageBox.warning(parent, menu.title(), tr(
                "无法保存语言设置。", "The language preference could not be saved.",
            ))

    group.triggered.connect(change_language)
