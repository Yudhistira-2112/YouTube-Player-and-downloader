"""Helper updater terpisah untuk mengganti EXE Windows dengan rollback."""
import argparse
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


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
        # ERROR_INVALID_PARAMETER berarti PID sudah tidak ada.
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


def write_log(exe, message):
    try:
        log = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "PemutarYouTube" / "update.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as stream:
            stream.write(time.strftime("%Y-%m-%d %H:%M:%S") + " " + message + "\n")
    except OSError:
        pass


def run_update(pid, exe_arg, staged_arg, version, startup_timeout=90):
    exe, staged = safe_paths(exe_arg, staged_arg)
    backup = exe.with_name(exe.name + ".lama")
    failed = exe.with_name(exe.name + ".gagal")
    marker = Path(tempfile.gettempdir()) / ("PemutarYouTube-helper-" + str(os.getpid()) + ".ok")
    if backup.exists():
        raise FileExistsError("Backup lama sudah ada; hentikan agar tidak menimpa cadangan.")
    wait_for_process(pid)
    moved_old = False
    try:
        os.replace(exe, backup)
        moved_old = True
        os.replace(staged, exe)
        env = os.environ.copy()
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        env["PEMUTAR_UPDATE_MARKER"] = str(marker)
        env.pop("GAGAL_UPDATE", None)
        if marker.exists():
            marker.unlink()
        proc = subprocess.Popen([str(exe)], cwd=str(exe.parent), env=env)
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
            try:
                backup.unlink()
            except OSError as exc:
                write_log(exe, "Startup sehat, backup belum bisa dihapus: " + str(exc))
            write_log(exe, "Update " + version + " lolos pemeriksaan startup.")
            return 0
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        if exe.exists():
            os.replace(exe, failed)
        os.replace(backup, exe)
        old_env = os.environ.copy()
        old_env["GAGAL_UPDATE"] = "1"
        subprocess.Popen([str(exe)], cwd=str(exe.parent), env=old_env)
        write_log(exe, "Update " + version + " gagal; versi lama dipulihkan.")
        return 2
    except Exception:
        if moved_old and backup.exists():
            if exe.exists():
                try:
                    os.replace(exe, failed)
                except OSError:
                    # Jangan menimpa backup; biarkan kedua file untuk pemulihan manual.
                    raise
            os.replace(backup, exe)
        raise
    finally:
        try:
            marker.unlink(missing_ok=True)
        except OSError:
            pass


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
        print("Pembaruan gagal: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
