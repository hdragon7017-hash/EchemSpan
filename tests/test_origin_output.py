from os import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from origin_output import origin_session, publish_origin_pair


class OriginOutputTests(unittest.TestCase):
    def test_origin_session_refuses_embedded_origin_without_touching_it(self):
        origin = Mock(oext=False)
        with self.assertRaises(ValueError), origin_session(origin, ValueError):
            self.fail("Embedded Origin should never enter the export session.")
        self.assertEqual(origin.mock_calls, [])

    def test_cleanup_does_not_replace_the_original_startup_or_export_error(self):
        for failure in ("startup", "export"):
            with self.subTest(failure=failure):
                origin = Mock(oext=True)
                original = RuntimeError(failure)
                origin.exit.side_effect = OSError("cleanup failed")
                if failure == "startup":
                    origin.set_show.side_effect = original
                with self.assertRaises(RuntimeError) as caught, origin_session(origin, ValueError):
                    raise original
                self.assertIs(caught.exception, original)
                self.assertIn("cleanup failed", caught.exception.__notes__[0])
                origin.exit.assert_called_once_with()

    def test_cleanup_failure_after_success_is_reported(self):
        origin = Mock(oext=True)
        origin.exit.side_effect = OSError("cleanup failed")
        with self.assertRaisesRegex(OSError, "cleanup failed"), origin_session(origin, ValueError):
            origin.new()
        origin.set_show.assert_called_once_with(False)
        origin.new.assert_called_once_with()
        origin.exit.assert_called_once_with()

    def test_replace_both_outputs_and_restore_if_preview_is_locked(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            project, preview = root / "figure.opju", root / "figure.png"
            staged_project, staged_preview = root / "new.opju", root / "new.png"
            files = project, preview
            staged = staged_project, staged_preview
            for path, value in zip((*files, *staged), (b"old project", b"old png", b"new project", b"new png")):
                path.write_bytes(value)
            with self.assertRaises(OSError):
                publish_origin_pair(*staged, *files)
            self.assertEqual([p.read_bytes() for p in files], [b"old project", b"old png"])

            def replace_unless_locked(source, target):
                if target == preview:
                    raise PermissionError("file in use")
                return replace(source, target)

            with patch("origin_output.replace", side_effect=replace_unless_locked), self.assertRaises(OSError):
                publish_origin_pair(*staged, *files, overwrite=True)
            self.assertEqual([p.read_bytes() for p in files], [b"old project", b"old png"])
            self.assertFalse(list(root.glob(".origin-backup-*")))
            staged_project.write_bytes(b"new project")
            publish_origin_pair(*staged, *files, overwrite=True)
            self.assertEqual([p.read_bytes() for p in files], [b"new project", b"new png"])
