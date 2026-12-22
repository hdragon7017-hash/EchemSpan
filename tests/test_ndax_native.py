"""Binary parity, step boundaries and compatibility of the packaged Rust reader."""
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

import NewareNDA
import numpy as np
import pandas as pd

import ndax_cache
import ndax_native as bridge
from cycle_profiles import _IndexedBranches, _branch
from full_cell import _frame_cycles, _native_full_cycles
from long_cycle_ce import CEError, _native_half_cycles, _pair_steps, _recorded_steps


def miniature(path, version=11, *, gap=True, status=2, aux=False, reverse=False, duplicate=True):
    # Physical index 3 contains zero volts. Step IDs 7/11/18 are intentionally
    # non-sequential. The second timer for index 1 must never win.
    def page(kind):
        block = bytearray(8192)
        block[:4] = bytes((kind, 0, version, 0))
        return block

    data, run, steps = page(1), page(18), page(7)
    legacy = version in (11, 16)
    width = {11: 47, 14: 55, 16: 100, 17: 100}[version]
    for i, state in enumerate((status, 4, 1)):
        pos = 4228 + i * (37 if version in (11, 14) else 100)
        struct.pack_into("<ii16xb", steps, pos, 3, i + 2, state)
        if version in (16, 17):
            struct.pack_into("<i", steps, pos + 33, i + 1)
    rows = []
    for i, voltage in enumerate((1.5, 1.3, 0., 1.2, 1.1, 1., 1.3, 1.7, 1.8), 1):
        current = -0.501 if i < 5 else (0 if i < 7 else 0.502)
        struct.pack_into("<ff", data, 4228 + 8 * (i - 1), voltage * (10000 if legacy else 1),
                         current if legacy else current / 1000)
        if gap and i in (2, 3, 8):
            continue
        raw = 7 if i < 5 else (11 if i < 7 else 18)
        q = 0.01 if reverse and i == 4 else i * 0.0125
        q *= 3600 if legacy else 0.001
        charge, discharge = (0., q) if i < 5 else (q, 0.)
        rows.append(((i - 1) * 100, charge, discharge, charge * 2, discharge * 2,
                     100, 1700000000 + i, raw, i, 123))
        if i == 1 and duplicate:
            rows.append((9999, *rows[-1][1:]))
    for i, row in enumerate(rows):
        struct.pack_into("<ixffff8xiiiih", run, 4228 + width * i, *row)
    with ZipFile(path, "w") as archive:
        archive.writestr("data.ndc", data)
        archive.writestr("data_step.ndc", steps)
        archive.writestr("data_runInfo.ndc", run)
        if aux:
            stream = page(5)
            struct.pack_into("<9f", stream, 4228, *range(9))
            archive.writestr("data_AUX_1_2_3.ndc", stream)
            archive.writestr("TestInfo.xml",
                             '<root><config><TestInfo><Aux AuxID="7" ChlType="103"/></TestInfo></config></root>')


class NativeTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(ndax_cache.clear_cache)
        self.path = Path(folder.name) / "样品 01.ndax"

    def reference(self):
        return NewareNDA.read(str(self.path), software_cycle_number=False, log_level="CRITICAL")

    def test_all_layouts_and_interpolated_timestamps(self):
        for version in (11, 14, 16, 17):
            for gap in (False, True):
                with self.subTest(version=version, gap=gap):
                    miniature(self.path, version, gap=gap, aux=version in (14, 17),
                              duplicate=version != 16)
                    frame, steps = bridge.read_frame(self.path)
                    pd.testing.assert_frame_equal(self.reference(), frame, check_exact=True)
                    self.assertEqual([s.number for s in steps], [1, 2, 3])
                    self.assertEqual([s.half for s in steps], [1, 0, 1])
                    self.assertEqual(frame["Index"].tolist(), [1, 2, 4, 5, 6, 7, 8, 9])
                    self.assertEqual(frame["Time"].iloc[0], 0.)
                    self.assertEqual(steps[0].flags, 8)
                    self.assertEqual(steps[0].end, 3)

    def test_version_16_preserves_duplicate_timers_via_reference_join(self):
        miniature(self.path, 16, duplicate=True)
        snapshot = ndax_cache.records(self.path)
        self.assertIsNone(snapshot.native_steps)
        self.assertEqual(snapshot.frame()["Index"].tolist()[:2], [1, 1])
        pd.testing.assert_frame_equal(self.reference(), snapshot.frame(), check_exact=True)

    def test_pairing_and_both_branch_arrays(self):
        miniature(self.path)
        snapshot = ndax_cache.records(self.path)
        self.assertIsNotNone(snapshot.native_steps)
        frame = snapshot.frame()
        reference = self.reference()
        old = _pair_steps(_recorded_steps(reference), (), ())
        new = tuple(_native_half_cycles(frame, snapshot.native_steps, (), ()))
        self.assertEqual(old, new)
        self.assertEqual(_frame_cycles(snapshot, reference, {"CC_Chg", "CC_DChg"}, {}),
                         _native_full_cycles(snapshot.native_steps, frame, {}))
        for number, direction, field in ((1, True, "Discharge"), (3, False, "Charge")):
            self.assertEqual(_IndexedBranches(snapshot).read(number, direction),
                             _branch(reference[reference.Step == number], number, field + "_Capacity(mAh)"))

    def test_capacity_reversal_is_never_silently_exported(self):
        miniature(self.path, reverse=True)
        snapshot = ndax_cache.records(self.path)
        self.assertEqual(snapshot.native_steps[0].flags & (4 | 16), 4 | 16)
        with self.assertRaises(CEError):
            _IndexedBranches(snapshot).read(1, True)

    def test_unsupported_status_and_ambiguous_aux_delegate_whole_file(self):
        miniature(self.path, status=30)
        self.assertIsNone(bridge.read_frame(self.path))
        miniature(self.path, aux=True)
        with patch("NewareNDA.read", return_value=pd.DataFrame({"Step": [1]})) as fallback:
            self.assertIsNone(ndax_cache.records(self.path).native_steps)
            fallback.assert_called_once()

    def test_timeout_and_wire_corruption(self):
        miniature(self.path)
        ref = self.reference()
        with patch("ndax_native.subprocess.run", side_effect=subprocess.TimeoutExpired("ndax", 90)):
            snap = ndax_cache.records(self.path)
            self.assertIsNone(snap.native_steps)
            pd.testing.assert_frame_equal(ref, snap.frame(), check_exact=True)
        payload = subprocess.check_output([str(bridge.ENGINE), "--ndax", str(self.path)],
                                          creationflags=bridge._HIDDEN)
        broken = bytearray(payload)
        struct.pack_into("<f", broken, bridge._HEADER.size + 12, np.nan)
        for invalid in (payload[:-1], b"ESFRAME1" + payload[8:], broken):
            with self.assertRaises(ValueError):
                bridge._decode(invalid, {})

    def test_short_page_and_mixed_version_fail_closed(self):
        for header in (bytes((1, 0, 11, 0)), bytes((1, 0, 17, 0))):
            miniature(self.path)
            with ZipFile(self.path) as archive:
                blobs = {name: archive.read(name) for name in archive.namelist()}
            with ZipFile(self.path, "w") as archive:
                for name, data in blobs.items():
                    archive.writestr(name, header if name == "data.ndc" else data)
            self.assertIsNone(bridge.read_frame(self.path))

