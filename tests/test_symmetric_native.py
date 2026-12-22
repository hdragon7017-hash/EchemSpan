"""Rust interoperability and compatibility tests for the desktop workbench."""
from pathlib import Path
import json
import struct
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np

import ndax_cache
import symmetric_native as bridge
from symmetric_cycling import SymmetricTrace
from symmetric_polarization import PolarizationCycle


def miniature(path, version=17, gap=False):
    def block(kind):
        data = bytearray(8192)
        data[:4] = bytes([kind, 0, version, 0])
        return data
    voltage, program, times = block(1), block(7), block(18)
    for i, value in enumerate([0.5, 0., -0.125, 0.25]):
        struct.pack_into('<ff', voltage, 4228 + i*8, value, 0)
        row = 4228 + i*100
        struct.pack_into('<i', times, row, 1000 * (i+1))
        struct.pack_into('<ii', times, row + 37, 1 if i<2 else 2, 0 if gap and i==2 else i+1)
    for i in range(2):
        struct.pack_into('<i', program, 4228+i*100+4, 7+i)
        struct.pack_into('<i', program, 4228+i*100+33, i+1)
    with ZipFile(path,'w') as z:
        for name, data in [('data.ndc',voltage),('data_step.ndc',program),('data_runInfo.ndc',times)]:
            z.writestr(name,data)


class NativeBridgeTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(ndax_cache.clear_cache)
        self.source = Path(folder.name) / '实测 数据.ndax'
        miniature(self.source)

    def test_native_reader_preserves_zero_slot_and_time(self):
        raw = bridge.read_records(self.source)
        self.assertIsNotNone(raw)
        self.assertFalse(raw.flags.writeable)
        self.assertEqual(raw.tolist(), [(1., .5, 1, 7), (3., -.125, 2, 8), (4., .25, 2, 8)])

    def test_old_layout_never_starts_rust(self):
        miniature(self.source, version=14)
        with patch('subprocess.run') as proc:
            self.assertIsNone(bridge.read_records(self.source))
            proc.assert_not_called()

    def test_missing_timer_goes_to_compatibility_path(self):
        miniature(self.source, gap=True)
        self.assertIsNone(bridge.read_records(self.source))

    def test_failure_and_invalid_response_fall_back(self):
        for error in [OSError('not installed'), subprocess.TimeoutExpired('read', 60)]:
            with patch('subprocess.run', side_effect=error):
                self.assertIsNone(bridge.read_records(self.source))
        header = struct.pack('<8sQ', b'ESNDAX01', 2)
        for payload in (b'', header, header+bytes(32), header+bytes(33),
                        header+struct.pack('<ffii',1,float("nan"),1,1)*2):
            self.assertIsNone(bridge._decode(payload))

    def test_compact_cache_never_supplies_a_full_frame(self):
        import pandas as pd
        token = ndax_cache.revision(self.source)
        first = ndax_cache.symmetric_records(self.source,token)
        self.assertIsNotNone(first)
        self.assertIs(first,ndax_cache.symmetric_records(self.source,token))
        with patch('NewareNDA.read',return_value=pd.DataFrame({'Step':[1],'Current(mA)':[1]})) as reader:
            self.assertIn('Current(mA)',ndax_cache.records(self.source,token).frame())
            self.assertIsNone(ndax_cache.symmetric_records(self.source,token))
            reader.assert_called_once()
        self.source.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            ndax_cache.symmetric_records(self.source,token)

    def test_viewer_input_preserves_all_values_without_reopening_file(self):
        self.source.unlink()
        trace=SymmetricTrace(self.source,np.array([0.,0.,3.]),np.array([0.,-1/3,1/7]),
                             1.,True,2,1,(PolarizationCycle(3,2,0.,None,-1/3,1/7),),4)
        size,meta,x,y=bridge.snapshot_parts(trace)
        self.assertEqual(len(meta),int.from_bytes(size,'little'))
        doc=json.loads(meta)
        self.assertEqual(doc['skipped'],4)
        self.assertEqual(doc['cycles'][0]['first'],-1/3)
        self.assertIsNone(doc['cycles'][0]['current'])
        np.testing.assert_array_equal(np.frombuffer(x,'<f8'),trace.time_h)
        np.testing.assert_array_equal(np.frombuffer(y,'<f8'),trace.voltage_mv)
