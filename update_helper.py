"""Helper updater terpisah untuk mengganti EXE Windows dengan rollback aman."""
import argparse
import ctypes
import hashlib
import os
from pathlib import Path
import subprocess
import struct
import sys
import tempfile
import time
import traceback
import uuid


def log_path():
    root = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir())
    return root / "PemutarYouTube" / "update.log"


def write_log(exe, message):
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(time.strftime("%Y-%m-%d %H:%M:%S") + " " + str(message) + "\n")
    except Exception:
        pass


def wait_for_process(pid, timeout=120):
    if os.name != "nt":
        raise RuntimeError("UpdateHelper hanya didukung di Windows.")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel32.WaitForSingleObject.restype = ctypes.c_uint
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(0x00100000, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:
            return
        raise ctypes.WinError(error)
    try:
        result = kernel32.WaitForSingleObject(handle, int(timeout * 1000))
        if result != 0:
            raise TimeoutError("Aplikasi lama belum berhenti dalam batas waktu.")
    finally:
        kernel32.CloseHandle(handle)


def safe_paths(exe_arg, staged_arg):
    exe = Path(exe_arg).resolve(strict=True)
    staged = Path(staged_arg).resolve(strict=True)
    if os.name != "nt":
        raise RuntimeError("UpdateHelper hanya didukung di Windows.")
    if exe.name.lower() != "pemutaryoutube.exe":
        raise ValueError("Nama EXE target tidak sesuai.")
    if exe.parent != staged.parent or staged.name.lower() != (exe.name + ".baru").lower():
        raise ValueError("File sementara harus berada di folder yang sama dengan EXE.")
    if not exe.is_file() or not staged.is_file():
        raise FileNotFoundError("EXE lama atau file update tidak ditemukan.")
    return exe, staged


def validate_pe(path):
    """Tolak file kosong/unduhan parsial sebelum EXE lama disentuh."""
    path = Path(path)
    size = path.stat().st_size
    if size < 1024:
        raise ValueError("File update terlalu kecil, kemungkinan unduhan tidak lengkap.")
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("File update bukan executable Windows yang valid (header MZ tidak ditemukan).")
        stream.seek(-88, os.SEEK_END)
        cookie = stream.read(88)
    try:
        magic, package_length, toc_offset, toc_length, _python_version, _python_lib = struct.unpack(
            "!8sIIII64s", cookie)
    except struct.error as exc:
        raise ValueError("Arsip PyInstaller pada file update tidak valid.") from exc
    if (magic != b"MEI\014\013\012\013\016"
            or package_length < 88 or package_length > size
            or toc_offset > package_length - 88
            or toc_length > package_length - 88 - toc_offset):
        raise ValueError(
            "Arsip PyInstaller tidak lengkap atau rusak; file update ditolak sebelum pemasangan.")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return size, digest.hexdigest()


def _launch(exe, env):
    return subprocess.Popen(
        [str(exe)], cwd=str(exe.parent), env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def run_update(pid, exe_arg, staged_arg, version, startup_timeout=90):
    exe, staged = safe_paths(exe_arg, staged_arg)
    backup = exe.with_name(exe.name + ".lama")
    failed = exe.with_name(exe.name + ".gagal")
    marker = Path(tempfile.gettempdir()) / (
        "PemutarYouTube-helper-" + str(os.getpid()) + "-" + uuid.uuid4().hex + ".ok")
    moved_old = False
    installed_new = False
    proc = None

    write_log(exe, "Updater mulai; target=" + str(exe) + "; versi=" + version)
    try:
        size, digest = validate_pe(staged)
        write_log(exe, "Validasi file update lolos; bytes=%d; sha256=%s" % (size, digest))
        if backup.exists():
            raise FileExistsError("Backup lama sudah ada; tidak akan ditimpa.")
        if failed.exists():
            raise FileExistsError("File update gagal sebelumnya masih ada; tidak akan ditimpa.")
        wait_for_process(pid)
        write_log(exe, "Proses aplikasi lama sudah berhenti.")
        os.replace(exe, backup)
        moved_old = True
        write_log(exe, "EXE lama diamankan sebagai backup.")
        os.replace(staged, exe)
        installed_new = True
        write_log(exe, "EXE baru dipasang; menjalankan pemeriksaan startup.")
        env = os.environ.copy()
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        env["PEMUTAR_UPDATE_MARKER"] = str(marker)
        env.pop("GAGAL_UPDATE", None)
        proc = _launch(exe, env)

        deadline = time.monotonic() + startup_timeout
        healthy = False
        while time.monotonic() < deadline:
            if marker.is_file():
                try:
                    healthy = marker.read_text(encoding="utf-8").strip() == version
                except OSError:
                    healthy = False
                if healthy:
                    break
            if proc.poll() is not None:
                break
            time.sleep(0.5)

        if healthy:
            write_log(exe, "Startup aplikasi baru terkonfirmasi sehat.")
            try:
                backup.unlink()
                write_log(exe, "Backup versi lama dibersihkan setelah startup sehat.")
            except OSError as exc:
                write_log(exe, "PERINGATAN: backup masih tersimpan: " + repr(exc))
            return 0

        state = "proses aplikasi baru berhenti" if proc.poll() is not None else "batas waktu startup habis"
        raise RuntimeError("Pemeriksaan startup gagal: " + state)

    except Exception as exc:
        write_log(exe, "KESALAHAN updater: " + repr(exc))
        write_log(exe, traceback.format_exc())
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=8)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except Exception as stop_exc:
                    write_log(exe, "Gagal menghentikan proses versi baru: " + repr(stop_exc))

        if moved_old and backup.exists():
            try:
                if exe.exists():
                    if failed.exists():
                        raise FileExistsError("Tidak menimpa file .gagal yang sudah ada.")
                    os.replace(exe, failed)
                    write_log(exe, "EXE baru dipindahkan ke file .gagal.")
                os.replace(backup, exe)
                write_log(exe, "ROLLBACK BERHASIL: EXE lama dipulihkan.")
                old_env = os.environ.copy()
                old_env["GAGAL_UPDATE"] = "1"
                _launch(exe, old_env)
                return 2
            except Exception as rollback_exc:
                write_log(exe, "ROLLBACK GAGAL: " + repr(rollback_exc))
                write_log(exe, traceback.format_exc())
                raise RuntimeError(
                    "Update gagal dan rollback otomatis belum berhasil. "
                    "Jangan hapus file .lama/.gagal; periksa update.log.") from rollback_exc
        raise
    finally:
        try:
            marker.unlink(missing_ok=True)
        except OSError as exc:
            write_log(exe, "Tidak bisa menghapus marker sementara: " + repr(exc))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--exe", required=True)
    parser.add_argument("--staged", required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        return run_update(args.pid, args.exe, args.staged, args.version)
    except Exception as exc:
        try:
            write_log(Path(args.exe), "UPDATER BERHENTI DENGAN ERROR: " + repr(exc))
            write_log(Path(args.exe), traceback.format_exc())
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
