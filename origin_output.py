"""Destination confirmation and safe replacement of an Origin project/preview pair."""
from contextlib import contextmanager
from os import link, name as os_name, rename, replace
from pathlib import Path
from shutil import copyfile
from tempfile import mkdtemp
from threading import Lock

from i18n import tr


_OUTPUT_LOCK = Lock()

_ORIGIN_SESSION_LOCK = Lock()


@contextmanager
def origin_session(op, error_type):
    """Serialize standalone Origin sessions and preserve the primary export error."""
    if not op.oext:
        raise error_type(tr("请在独立 Origin 会话中导出。", "Export using an independent Origin session."))
    with _ORIGIN_SESSION_LOCK:
        try:
            op.set_show(False)
            yield
        except BaseException as error:
            try:
                op.exit()
            except Exception as cleanup_error:
                error.add_note(f"Origin session cleanup failed: {cleanup_error}")
            raise
        else:
            op.exit()


def origin_file_dialog(parent, title, suggestion):
    from PyQt6.QtWidgets import QFileDialog

    name, _ = QFileDialog.getSaveFileName(
        parent, title, str(suggestion), tr("Origin 工程 (*.opju)", "Origin project (*.opju)"),
        options=QFileDialog.Option.DontConfirmOverwrite,
    )
    if not name:
        return None
    return normalize_destination(name)


def normalize_destination(name):
    path = Path(name)
    return path if path.suffix.lower() == ".opju" else path.with_suffix(".opju")


def confirm_origin_output(parent, project):
    """True for confirmed replacement, False for a new pair, None for cancel."""
    from PyQt6.QtWidgets import QMessageBox

    preview = project.with_suffix(".png")
    if not (project.exists() or preview.exists()):
        return False
    choice = QMessageBox.question(
        parent, tr("覆盖 Origin 导出文件？", "Replace Origin export?"),
        tr("将覆盖已有的同名 Origin 工程和 PNG 预览。\n\n{project}\n{preview}",
           "The existing Origin project and companion PNG will be replaced.\n\n{project}\n{preview}").format(
               project=project, preview=preview),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
    )
    return True if choice == QMessageBox.StandardButton.Yes else None


def choose_origin_output(parent, title, suggestion):
    project = origin_file_dialog(parent, title, suggestion)
    if project is None:
        return None
    overwrite = confirm_origin_output(parent, project)
    return None if overwrite is None else (project, overwrite)


def publish_origin_pair(staged_project, staged_preview, project, preview, *, overwrite=False):
    """Install only a fully written pair, restoring prior files if installation fails."""
    with _OUTPUT_LOCK:
        _publish((staged_project, staged_preview), (project, preview), overwrite)


def _publish(sources, targets, overwrite):
    if any(not source.is_file() for source in sources):
        raise OSError(tr("Origin 未生成完整的工程和预览。", "Origin did not generate a complete project and preview."))
    backup_dir = Path(mkdtemp(prefix=".origin-backup-", dir=targets[0].parent)) if overwrite else None
    backups, installed = {}, []
    keep_backup = False
    try:
        if backup_dir:
            for index, target in enumerate(targets):
                if target.exists():
                    backups[target] = backup_dir / str(index)
                    copyfile(target, backups[target])
        for source, target in zip(sources, targets):
            if backup_dir and target in backups:
                replace(source, target)
            else:
                # A destination that appeared after our check must never be replaced.
                if os_name == "nt":
                    rename(source, target)
                else:
                    link(source, target)
            installed.append(target)
    except OSError as error:
        for target in reversed(installed):
            try:
                if target in backups:
                    replace(backups[target], target)
                else:
                    target.unlink()
            except OSError:
                keep_backup = True
        if keep_backup and backup_dir:
            raise OSError(tr("无法恢复全部文件，备份保存在：{folder}",
                             "Could not restore every file. Backups are in: {folder}").format(folder=backup_dir)) from error
        if overwrite:
            raise OSError(tr("无法覆盖导出文件。请关闭 Origin 中打开的工程、关闭占用 PNG 的程序，并检查目录写入权限。",
                             "Could not replace the export. Close any open project in Origin or program using the PNG, and check write permissions.")) from error
        raise
    finally:
        if backup_dir and not keep_backup:
            for path in backups.values():
                path.unlink(missing_ok=True)
            backup_dir.rmdir()
