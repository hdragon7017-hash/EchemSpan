"""Process-local NDAX snapshots. Only the fixed raw Neware read mode is shared."""
from collections import OrderedDict
from pathlib import Path
from threading import Lock

from i18n import tr

# Budget covers retained DataFrames and estimated index/summary storage, not
# temporary reader allocations, active callers or the process working set.
MAX_BYTES = 96 * 1024**2
MAX_FILES = 4
_cache = OrderedDict()
_lock = Lock()
# Same path always takes the same stripe. Never hold the LRU lock during I/O.
_read_locks = tuple(Lock() for _ in range(16))


def revision(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def clear_cache():
    with _lock:
        _cache.clear()


class Records:
    def __init__(self, frame, version, native_steps=None):
        self.native_steps = native_steps
        self.version = version
        self._frame = frame
        self._lock = Lock()
        self._steps = None
        self._summary = None
        self._language = None
        # Reserve positions and per-step Python objects even before first use.
        steps = frame["Step"].nunique() if "Step" in frame else len(frame)
        self.cost = int(frame.memory_usage(deep=True).sum()) + 16 * len(frame) + (1536 if native_steps else 1024) * steps

    def frame(self):
        # pandas 3 (locked dependency) isolates writes to each shallow copy.
        with self._lock:
            return self._frame.copy(deep=False)

    def step_index(self):
        with self._lock:
            if self._steps is None:
                self._steps = self._frame.groupby("Step", sort=False).indices
            return self._steps

    def half_sample(self, build):
        with self._lock:
            language = tr("中文", "English")
            if self._summary is None or self._language != language:
                result = build(self._frame.copy(deep=False))
                self._summary, self._language = result, language
            return self._summary


def records(source, expected=None):
    path = Path(source).resolve()
    with _read_locks[hash(path) % len(_read_locks)]:
        version = revision(path)
        if expected is not None and version != expected:
            raise ValueError(tr("NDAX 文件已改变，请移除样品后重新导入。",
                                "NDAX file changed. Remove the sample and import it again."))
        with _lock:
            entry = _cache.pop(path, None)
            if isinstance(entry, Records) and entry.version == version:
                _cache[path] = entry
                return entry
        from ndax_native import read_frame
        result = read_frame(path)
        if result is None:
            import NewareNDA
            frame = NewareNDA.read(str(path), software_cycle_number=False, log_level="CRITICAL")
            steps = None
        else:
            frame, steps = result
        if revision(path) != version:
            raise ValueError(tr("读取期间 NDAX 文件已改变，请重新导入。",
                                "NDAX file changed during reading. Please import again."))
        entry = Records(frame, version, steps)
        _retain(path, entry)
        return entry


def _retain(path, entry):
    if entry.cost <= MAX_BYTES:
        with _lock:
            _cache[path] = entry
            while len(_cache) > MAX_FILES or sum(item.cost for item in _cache.values()) > MAX_BYTES:
                _cache.popitem(last=False)


class SymmetricRecords:
    def __init__(self, rows, version):
        self.rows = rows
        self.version = version
        self.cost = rows.nbytes + 16


def symmetric_records(source, expected):
    """Reuse a full frame when available. Never serve a partial frame to other analyses."""
    from symmetric_native import read_records
    path = Path(source).resolve()
    with _read_locks[hash(path) % len(_read_locks)]:
        if revision(path) != expected:
            raise ValueError(tr("文件已改变，请重新导入。", "File changed. Please import again."))
        with _lock:
            item = _cache.get(path)
            if item is not None and item.version == expected:
                _cache.move_to_end(path)
                return item.rows if isinstance(item, SymmetricRecords) else None
        rows = read_records(path)
        if revision(path) != expected:
            raise ValueError(tr("读取期间文件已改变，请重新导入。", "File changed during reading. Please import again."))
        if rows is not None:
            _retain(path, SymmetricRecords(rows, expected))
        return rows
