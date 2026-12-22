"""NDAX snapshot lifetime, consistency and reuse across worker threads."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import pandas as pd

import ndax_cache as cache


class NDAXCacheTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(cache.clear_cache)
        cache.clear_cache()
        self.path = Path(directory.name) / "sample.ndax"
        self.path.write_bytes(b"one")
        self.frame = pd.DataFrame({"Step": [3, 2, 3], "Voltage": [1., 2., 3.]})
        self.read = self.enterContext(patch("NewareNDA.read", return_value=self.frame))

    def test_parallel_reads_and_isolated_copies(self):
        with ThreadPoolExecutor(4) as pool:
            snapshots = list(pool.map(cache.records, [self.path] * 8))
        self.read.assert_called_once_with(str(self.path.resolve()), software_cycle_number=False, log_level="CRITICAL")
        first = snapshots[0]
        self.assertTrue(all(s is first for s in snapshots))
        view = first.frame()
        view.iloc[0, 1] = 9.
        self.assertEqual(view.iloc[0, 1], 9.)
        self.assertEqual(first.frame().iloc[0, 1], 1.)
        self.assertEqual(first.step_index()[3].tolist(), [0, 2])
        self.assertIs(first.step_index(), first.step_index())
        summary = Mock(return_value=object())
        self.assertIs(first.half_sample(summary), first.half_sample(summary))
        summary.assert_called_once()

    def test_file_replacement_and_deletion(self):
        first = cache.records(self.path)
        other = self.path.with_suffix(".tmp")
        other.write_bytes(b"two")
        other.replace(self.path)
        with self.assertRaises(ValueError):
            cache.records(self.path, first.version)
        self.assertIsNot(first, cache.records(self.path))
        self.path.unlink()
        with self.assertRaises(FileNotFoundError):
            cache.records(self.path)

    def test_changed_during_read_and_reader_error_not_cached(self):
        def change(*args, **kwargs):
            self.path.write_bytes(b"more records")
            return self.frame
        self.read.side_effect = change
        with self.assertRaises(ValueError):
            cache.records(self.path)
        self.read.side_effect = OSError("busy")
        with self.assertRaises(OSError):
            cache.records(self.path)
        self.read.side_effect = None
        cache.records(self.path)
        self.assertEqual(self.read.call_count, 3)

    def test_budget_and_lru(self):
        with patch.object(cache, "MAX_BYTES", 1):
            self.assertIsNot(cache.records(self.path), cache.records(self.path))
        with patch.object(cache, "MAX_FILES", 2):
            a = cache.records(self.path)
            b, c = [self.path.with_name(n) for n in ("b.ndax", "c.ndax")]
            b.touch()
            c.touch()
            previous = cache.records(b)
            self.assertIs(a, cache.records(self.path))
            cache.records(c)
            self.assertIsNot(previous, cache.records(b))
