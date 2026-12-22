import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from workspace_origin import validate, export


class OriginSceneTests(unittest.TestCase):
    def setUp(self):
        self.scene = dict(limits=[0, 5, -1, 1], series=[dict(x=[0, 1], y=[None, 0.5])])

    def test_missing_values_and_second_axis(self):
        validate(self.scene)
        self.scene['series'][0]['axis'] = 1
        with self.assertRaises(ValueError):
            validate(self.scene)
        self.scene['rightLimits'] = [0, 110]
        validate(self.scene)

    def test_bad_coordinates(self):
        for y in ([1], [float('inf'), 0], ['text', 3]):
            self.scene['series'][0]['y'] = y
            with self.assertRaises(ValueError):
                validate(self.scene)

    def test_existing_preview_protected(self):
        with TemporaryDirectory() as td:
            out = Path(td) / 'review.opju'
            preview = out.with_suffix('.png')
            preview.write_bytes(b'keep')
            with self.assertRaises(ValueError):
                export(self.scene, out)
            self.assertEqual(preview.read_bytes(), b'keep')
            self.assertFalse(out.exists())
