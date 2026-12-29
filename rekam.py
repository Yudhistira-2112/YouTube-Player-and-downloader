"""Rekaman karaoke: rekam mikrofon, beri efek, gabungkan dengan musik."""
import os
import subprocess
import tempfile

import numpy as np
import sounddevice as sd
import yt_dlp

SR = 44100
EFEK = ["Studio", "Tanpa efek", "Gema", "Aula besar", "Chorus", "Telepon", "Robot"]


class Perekam:
    def __init__(self):
        self.potongan = []
        self.aliran = sd.InputStream(samplerate=SR, channels=1, dtype="float32",
                                     callback=self._terima)
        self.aliran.start()

    def _terima(self, data, jumlah, waktu, status):
        self.potongan.append(data[:, 0].copy())

    def berhenti(self):
        self.aliran.stop()
        self.aliran.close()
        if not self.potongan:
            return np.zeros(0, dtype="float32")
        return np.concatenate(self.potongan)


def umpan_balik(x, detik, kuat):
    d = int(SR * detik)
    y = x.copy()
    for i in range(d, len(y), d):
        n = min(d, len(y) - i)
        y[i:i + n] += kuat * y[i - d:i - d + n]
    return y


def reverb(x, kuat, campur):
    basah = sum(umpan_balik(x, t, kuat) for t in (0.0297, 0.0371, 0.0411, 0.0437)) / 4
    return (1 - campur) * x + campur * basah


def efek(x, nama):
    puncak = float(np.abs(x).max()) if len(x) else 0
    if puncak > 0:
        x = x / puncak * 0.8
    if nama == "Studio":
        x = np.sign(x) * np.abs(x) ** 0.75
        return reverb(x, 0.6, 0.25)
    if nama == "Gema":
        return umpan_balik(x, 0.28, 0.4)
    if nama == "Aula besar":
        return reverb(x, 0.85, 0.5)
    if nama == "Chorus":
        n = np.arange(len(x))
        tunda = SR * (0.02 + 0.004 * np.sin(2 * np.pi * 1.2 * n / SR))
        return 0.7 * x + 0.5 * np.interp(n - tunda, n, x).astype("float32")
    if nama == "Telepon":
        spektrum = np.fft.rfft(x)
        hz = np.fft.rfftfreq(len(x), 1 / SR)
        spektrum[(hz < 300) | (hz > 3400)] = 0
        return np.fft.irfft(spektrum, len(x)).astype("float32")
    if nama == "Robot":
        return (x * np.sin(2 * np.pi * 60 * np.arange(len(x)) / SR)).astype("float32")
    return x


def gabung(url, suara, mulai_ms, nama_efek, vokal, musik, geser_ms, tujuan, ffmpeg, cookies):
    """Unduh musik, gabungkan dengan vokal, simpan sebagai MP3."""
    exe = os.path.join(ffmpeg, "ffmpeg.exe") if ffmpeg else "ffmpeg"
    sembunyi = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with tempfile.TemporaryDirectory() as folder:
        opsi = {"format": "bestaudio/best", "quiet": True, "noplaylist": True,
                "outtmpl": os.path.join(folder, "musik.%(ext)s"),
                "cookiesfrombrowser": cookies}
        with yt_dlp.YoutubeDL(opsi) as ydl:
            ydl.download([url])
        sumber = os.path.join(folder, os.listdir(folder)[0])
        mentah = subprocess.run(
            [exe, "-i", sumber, "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
            capture_output=True, check=True, creationflags=sembunyi).stdout
    iringan = np.frombuffer(mentah, dtype="float32").reshape(-1, 2)
    iringan = iringan[int(SR * mulai_ms / 1000):]

    suara = efek(suara, nama_efek)
    geser = int(SR * geser_ms / 1000)     # vokal dimajukan untuk menutup jeda mikrofon
    suara = suara[geser:]
    panjang = len(suara)
    hasil = np.zeros((panjang, 2), dtype="float32")
    n = min(panjang, len(iringan))
    hasil[:n] += iringan[:n] * (musik / 100)
    hasil += suara[:, None] * (vokal / 100)
    puncak = float(np.abs(hasil).max()) if panjang else 0
    if puncak > 1:
        hasil /= puncak
    subprocess.run(
        [exe, "-y", "-f", "f32le", "-ac", "2", "-ar", str(SR), "-i", "-",
         "-b:a", "320k", tujuan],
        input=hasil.astype("float32").tobytes(), capture_output=True, check=True,
        creationflags=sembunyi)
