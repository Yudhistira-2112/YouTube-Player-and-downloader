import os
import struct
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import update_helper


def make_fake_pyinstaller_exe():
    payload = b"MZ" + b"synthetic-pyinstaller-payload".ljust(1022, b"\0")
    cookie_length = 88
    package_length = len(payload) + cookie_length
    cookie = struct.pack(
        "!8sIIII64s", b"MEI\014\013\012\013\016",
        package_length, 2, 10, 312, b"python312.dll".ljust(64, b"\0"))
    return payload + cookie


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


@unittest.skipUnless(os.name == "nt", "Simulasi updater membutuhkan Windows")
class UpdateFlowTests(unittest.TestCase):
    def make_files(self, folder):
        exe = Path(folder) / "PemutarYouTube.exe"
        staged = Path(folder) / "PemutarYouTube.exe.baru"
        exe.write_bytes(b"old-version")
        staged.write_bytes(make_fake_pyinstaller_exe())
        return exe, staged

    def test_success_keeps_new_exe_and_removes_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            exe, staged = self.make_files(folder)

            class HealthyProcess:
                def poll(self):
                    return None

                def terminate(self):
                    pass

                def wait(self, timeout=None):
                    return 0

            def launch(command, cwd=None, env=None, creationflags=0):
                Path(env["PEMUTAR_UPDATE_MARKER"]).write_text("v10.11", encoding="utf-8")
                return HealthyProcess()

            with mock.patch.object(update_helper, "wait_for_process"), \
                 mock.patch.object(update_helper.subprocess, "Popen", side_effect=launch):
                result = update_helper.run_update(os.getpid(), exe, staged, "v10.11", 1)

            self.assertEqual(result, 0)
            self.assertEqual(exe.read_bytes(), make_fake_pyinstaller_exe())
            self.assertFalse(Path(str(exe) + ".lama").exists())

    def test_failed_startup_restores_old_exe(self):
        with tempfile.TemporaryDirectory() as folder:
            exe, staged = self.make_files(folder)

            class ExitedProcess:
                def poll(self):
                    return 1

            launches = []

            def launch(command, cwd=None, env=None, creationflags=0):
                launches.append((command, env))
                return ExitedProcess()

            with mock.patch.object(update_helper, "wait_for_process"), \
                 mock.patch.object(update_helper.subprocess, "Popen", side_effect=launch):
                result = update_helper.run_update(os.getpid(), exe, staged, "v10.11", 1)

            self.assertEqual(result, 2)
            self.assertEqual(exe.read_bytes(), b"old-version")
            self.assertEqual(Path(str(exe) + ".gagal").read_bytes(), make_fake_pyinstaller_exe())
            self.assertEqual(len(launches), 2)
            self.assertEqual(launches[1][1]["GAGAL_UPDATE"], "1")



class UpdateFileValidationTests(unittest.TestCase):
    def test_rejects_non_pe_before_installation(self):
        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder) / "PemutarYouTube.exe.baru"
            staged.write_bytes(b"not-an-executable" * 100)
            with self.assertRaisesRegex(ValueError, "bukan executable"):
                update_helper.validate_pe(staged)

    def test_rejects_too_small_file(self):
        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder) / "PemutarYouTube.exe.baru"
            staged.write_bytes(b"MZ")
            with self.assertRaisesRegex(ValueError, "terlalu kecil"):
                update_helper.validate_pe(staged)

    def test_rejects_missing_pyinstaller_archive_cookie(self):
        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder) / "PemutarYouTube.exe.baru"
            staged.write_bytes(b"MZ" + b"fake-exe-payload" * 100)
            with self.assertRaisesRegex(ValueError, "Arsip PyInstaller"):
                update_helper.validate_pe(staged)

    def test_rejects_invalid_pyinstaller_archive_bounds(self):
        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder) / "PemutarYouTube.exe.baru"
            payload = b"MZ" + (b"payload" * 160)
            package_length = len(payload) + 88
            cookie = struct.pack(
                "!8sIIII64s", b"MEI\\014\\013\\012\\013\\016",
                package_length, package_length, 10, 312,
                b"python312.dll".ljust(64, b"\0"))
            staged.write_bytes(payload + cookie)
            with self.assertRaisesRegex(ValueError, "Arsip PyInstaller"):
                update_helper.validate_pe(staged)

    def test_accepts_valid_pyinstaller_archive_and_returns_sha256(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder) / "PemutarYouTube.exe.baru"
            payload = make_fake_pyinstaller_exe()
            staged.write_bytes(payload)
            size, digest = update_helper.validate_pe(staged)
            self.assertEqual(size, len(payload))
            self.assertEqual(digest, hashlib.sha256(payload).hexdigest())


if __name__ == "__main__":
    unittest.main()
