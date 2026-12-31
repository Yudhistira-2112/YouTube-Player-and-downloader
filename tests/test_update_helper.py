import os
from pathlib import Path
import tempfile
import unittest

import update_helper


@unittest.skipUnless(os.name == "nt", "Pengujian jalur updater membutuhkan Windows")
class SafePathTests(unittest.TestCase):
    def test_accepts_expected_sibling_files(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "PemutarYouTube.exe"
            staged = Path(folder) / "PemutarYouTube.exe.baru"
            exe.write_bytes(b"old")
            staged.write_bytes(b"new")
            actual_exe, actual_staged = update_helper.safe_paths(exe, staged)
            self.assertEqual(actual_exe, exe.resolve())
            self.assertEqual(actual_staged, staged.resolve())

    def test_rejects_staged_file_outside_install_folder(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as other:
            exe = Path(folder) / "PemutarYouTube.exe"
            staged = Path(other) / "PemutarYouTube.exe.baru"
            exe.write_bytes(b"old")
            staged.write_bytes(b"new")
            with self.assertRaises(ValueError):
                update_helper.safe_paths(exe, staged)

    def test_rejects_unexpected_executable_name(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "something-else.exe"
            staged = Path(folder) / "something-else.exe.baru"
            exe.write_bytes(b"old")
            staged.write_bytes(b"new")
            with self.assertRaises(ValueError):
                update_helper.safe_paths(exe, staged)

    def test_rejects_directory_instead_of_executable(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "PemutarYouTube.exe"
            staged = Path(folder) / "PemutarYouTube.exe.baru"
            exe.mkdir()
            staged.write_bytes(b"new")
            with self.assertRaises(FileNotFoundError):
                update_helper.safe_paths(exe, staged)


if __name__ == "__main__":
    unittest.main()
