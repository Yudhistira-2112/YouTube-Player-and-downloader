import os
import json
import subprocess
import tempfile
import urllib.request
import sys
import threading
import urllib.parse

import wx
from accessible_output2.outputs.auto import Auto

# VLC ikut dibungkus di dalam exe, arahkan python-vlc ke sana
if getattr(sys, "_MEIPASS", None):
    folder_vlc = os.path.join(sys._MEIPASS, "vlc")
    os.environ["PYTHON_VLC_LIB_PATH"] = os.path.join(folder_vlc, "libvlc.dll")
    os.environ["PYTHON_VLC_MODULE_PATH"] = folder_vlc
    os.environ["VLC_PLUGIN_PATH"] = os.path.join(folder_vlc, "plugins")
    os.add_dll_directory(folder_vlc)

import vlc
import yt_dlp


def lokasi_ffmpeg():
    # Saat jadi exe, ffmpeg dan deno ada di folder sementara PyInstaller
    return getattr(sys, "_MEIPASS", None)


if lokasi_ffmpeg():
    os.environ["PATH"] = lokasi_ffmpeg() + os.pathsep + os.environ.get("PATH", "")


UKURAN_HALAMAN = 25


def ambil_daftar(url, mulai=1):
    opsi = {"quiet": True, "extract_flat": True, "skip_download": True,
            "playlist_items": "%d-%d" % (mulai, mulai + UKURAN_HALAMAN - 1)}
    with yt_dlp.YoutubeDL(opsi) as ydl:
        return ydl.extract_info(url, download=False)


def url_cari(kata, jenis):
    if jenis == "Video":
        return "ytsearchall:" + kata
    kode = {"Channel": "EgIQAg%3D%3D", "Playlist": "EgIQAw%3D%3D"}[jenis]
    return "https://www.youtube.com/results?search_query=%s&sp=%s" % (
        urllib.parse.quote_plus(kata), kode)


try:
    from versi import VERSI, REPO     # dibuat otomatis oleh GitHub
except ImportError:
    VERSI, REPO = "lokal", ""

suara = Auto()


def ucap(teks):
    try:
        suara.speak(teks, interrupt=True)
    except Exception:
        pass


def di_latar(fungsi, selesai, gagal):
    def jalan():
        try:
            hasil = fungsi()
        except Exception as e:
            wx.CallAfter(gagal, str(e))
        else:
            wx.CallAfter(selesai, hasil)
    threading.Thread(target=jalan, daemon=True).start()


def baca_hasil(entri):
    hasil = []
    for item in entri:
        if not item:
            continue
        judul = item.get("title") or item.get("channel") or "(tanpa judul)"
        url = item.get("url") or item.get("webpage_url") or ""
        if url and not url.startswith("http"):
            url = "https://www.youtube.com/watch?v=" + url
        if "/channel/" in url or "/@" in url:
            jenis, label = "channel", "Channel: " + judul
        elif "/playlist?" in url:
            jenis, label = "playlist", "Playlist: " + judul
        else:
            jenis, label = "video", judul
            if item.get("duration"):
                label += ", %d menit %d detik" % divmod(int(item["duration"]), 60)
        hasil.append({"url": url, "jenis": jenis, "label": label})
    return hasil


MENU = [("Cari video", "Video"), ("Cari channel", "Channel"),
        ("Cari playlist", "Playlist"), ("Buka link", "link"),
        ("Pilih folder download", "folder"), ("Cek pembaruan", "update"), ("Keluar", "keluar")]


class Utama(wx.Frame):
    def __init__(self):
        super().__init__(None, title="Pemutar YouTube", size=(800, 600))
        self.folder = os.path.join(os.path.expanduser("~"), "Downloads")
        self.tumpukan = []
        self.nomor = 0
        self.memuat = False
        panel = wx.Panel(self)
        self.judul = wx.StaticText(panel, label="Menu utama")
        self.daftar = wx.ListBox(panel, style=wx.LB_SINGLE)
        tata = wx.BoxSizer(wx.VERTICAL)
        tata.Add(self.judul, 0, wx.ALL, 8)
        tata.Add(self.daftar, 1, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(tata)
        self.Bind(wx.EVT_CHAR_HOOK, self.tombol)
        self.daftar.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.pilih())
        self.daftar.Bind(wx.EVT_LISTBOX, self.saat_pindah)
        self.tampil({"nama": "Menu utama", "url": None,
                     "isi": [{"label": a, "jenis": b} for a, b in MENU]})
        self.Show()
        self.daftar.SetFocus()
        self.cek_update(diam=True)

    def cek_update(self, diam=False):
        if not REPO or not getattr(sys, "frozen", False):
            if not diam:
                ucap("Updater hanya aktif pada versi dari GitHub")
            return

        def cek():
            alamat = "https://api.github.com/repos/%s/releases/latest" % REPO
            with urllib.request.urlopen(alamat, timeout=15) as r:
                return json.load(r)

        def selesai(rilis):
            if rilis["tag_name"] == VERSI:
                if not diam:
                    ucap("Sudah versi terbaru")
                return
            tanya = "Versi %s tersedia. Perbarui sekarang?" % rilis["tag_name"]
            if wx.MessageBox(tanya, "Pembaruan", wx.YES_NO) == wx.YES:
                self.pasang_update(rilis)

        di_latar(cek, selesai, (lambda p: None) if diam else self.gagal)

    def pasang_update(self, rilis):
        exe = sys.executable
        baru = exe + ".baru"
        alamat = next(a["browser_download_url"] for a in rilis["assets"]
                      if a["name"].endswith(".exe"))
        ucap("Mengunduh pembaruan, tunggu")

        def selesai(_):
            skrip = os.path.join(tempfile.gettempdir(), "update_pemutar.bat")
            with open(skrip, "w") as f:
                f.write('@echo off\n:ulang\ntimeout /t 2 /nobreak >nul\n'
                        'move /Y "%EXE_BARU%" "%EXE_LAMA%" >nul || goto ulang\n'
                        'start "" "%EXE_LAMA%"\ndel "%~f0"\n')
            env = dict(os.environ, EXE_BARU=baru, EXE_LAMA=exe,
                       PYINSTALLER_RESET_ENVIRONMENT="1")
            subprocess.Popen(["cmd", "/c", skrip], env=env,
                             creationflags=subprocess.CREATE_NO_WINDOW)
            self.Close()

        di_latar(lambda: urllib.request.urlretrieve(alamat, baru), selesai, self.gagal)

    def tampil(self, halaman, posisi=0):
        self.halaman = halaman
        self.memuat = False
        self.judul.SetLabel(halaman["nama"])
        self.daftar.Set([i["label"] for i in halaman["isi"]])
        if halaman["isi"]:
            self.daftar.SetSelection(posisi)
        self.daftar.SetFocus()

    def tombol(self, e):
        k = e.GetKeyCode()
        if k in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.pilih()
        elif k == wx.WXK_ESCAPE:
            self.kembali()
        elif k == ord("D") and e.ControlDown():
            item = self.item()
            if item and item["jenis"] == "video":
                self.unduh(item["url"])
            else:
                ucap("Pilih video dulu")
        else:
            e.Skip()

    def item(self):
        i = self.daftar.GetSelection()
        return self.halaman["isi"][i] if i != wx.NOT_FOUND else None

    def tanya(self, pertanyaan):
        with wx.TextEntryDialog(self, pertanyaan, "Pemutar YouTube") as d:
            return d.GetValue().strip() if d.ShowModal() == wx.ID_OK else ""

    def pilih(self):
        item = self.item()
        if not item:
            return
        jenis = item["jenis"]
        if jenis in ("Video", "Channel", "Playlist"):
            kata = self.tanya("Kata kunci " + jenis.lower())
            if kata:
                self.buka_daftar(url_cari(kata, jenis), "Hasil " + kata)
        elif jenis == "link":
            url = self.tanya("Tempel link YouTube")
            if url:
                if not url.startswith("http"):
                    url = "https://" + url
                bagian = url.split("?")[0].rstrip("/")
                if "watch" in url and "list=" not in url or "youtu.be/" in url:
                    self.putar(url)
                else:
                    if any(x in bagian for x in ("/@", "/channel/", "/c/", "/user/")):
                        if not bagian.endswith(("/videos", "/playlists", "/shorts", "/streams")):
                            url = bagian + "/videos"
                    self.buka_daftar(url, "Isi link")
        elif jenis == "folder":
            with wx.DirDialog(self, "Pilih folder download", self.folder) as d:
                if d.ShowModal() == wx.ID_OK:
                    self.folder = d.GetPath()
        elif jenis == "update":
            self.cek_update()
        elif jenis == "keluar":
            self.Close()
        elif jenis == "video":
            self.putar(item["url"])
        else:
            self.buka_daftar(item["url"], item["label"])

    def gagal(self, pesan):
        self.memuat = False
        ucap("Gagal")
        wx.MessageBox(pesan, "Error", wx.OK | wx.ICON_ERROR)

    def buka_daftar(self, url, nama):
        self.nomor += 1
        nomor = self.nomor
        ucap("Memuat")

        def selesai(info):
            if nomor != self.nomor:
                return
            if info.get("entries") is None:
                self.putar(url)
                return
            entri = list(info["entries"])
            if not entri:
                ucap("Tidak ada hasil")
                return
            self.tumpukan.append((self.halaman, max(self.daftar.GetSelection(), 0)))
            self.tampil({"nama": nama, "url": url, "isi": baca_hasil(entri),
                         "posisi": 1 + UKURAN_HALAMAN,
                         "habis": len(entri) < UKURAN_HALAMAN})
            ucap("%d hasil. %s" % (len(self.halaman["isi"]), self.daftar.GetStringSelection()))

        di_latar(lambda: ambil_daftar(url), selesai, self.gagal)

    def saat_pindah(self, e):
        h = self.halaman
        if (h["url"] and not h["habis"] and not self.memuat
                and self.daftar.GetSelection() >= len(h["isi"]) - 3):
            self.memuat = True

            def selesai(info):
                if h is not self.halaman:
                    return
                entri = list(info.get("entries") or [])
                baru = baca_hasil(entri)
                h["isi"] += baru
                h["posisi"] += UKURAN_HALAMAN
                h["habis"] = len(entri) < UKURAN_HALAMAN
                if baru:
                    self.daftar.Append([i["label"] for i in baru])
                self.memuat = False

            di_latar(lambda: ambil_daftar(h["url"], h["posisi"]), selesai, self.gagal)
        e.Skip()

    def kembali(self):
        self.nomor += 1
        if self.tumpukan:
            self.tampil(*self.tumpukan.pop())

    def putar(self, url):
        Pemutar(self, url)

    def unduh(self, url, induk=None):
        with wx.SingleChoiceDialog(induk or self, "Pilih format", "Download",
                                   ["Video MP4", "Audio MP3"]) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            mp3 = d.GetSelection() == 1
        opsi = {"outtmpl": os.path.join(self.folder, "%(title)s.%(ext)s"),
                "noplaylist": True, "quiet": True}
        if lokasi_ffmpeg():
            opsi["ffmpeg_location"] = lokasi_ffmpeg()
        if mp3:
            opsi["format"] = "bestaudio/best"
            opsi["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]
        else:
            opsi["format"] = "bv*[ext=mp4]+ba[ext=m4a]/best[ext=mp4]/best"
            opsi["merge_output_format"] = "mp4"

        def kerja():
            with yt_dlp.YoutubeDL(opsi) as ydl:
                ydl.download([url])

        ucap("Mulai download")
        di_latar(kerja, lambda _: ucap("Download selesai"), self.gagal)


class Pemutar(wx.Frame):
    def __init__(self, induk, url):
        super().__init__(induk, title="Jendela pemutar", size=(900, 560))
        self.induk = induk
        self.url = url
        self.volume = 80
        self.tutup_sudah = False
        self.instance = vlc.Instance()
        self.player = self.instance.media_player_new()
        self.layar = wx.Panel(self, style=wx.WANTS_CHARS)
        self.layar.SetBackgroundColour(wx.BLACK)
        self.Bind(wx.EVT_CHAR_HOOK, self.tombol)
        self.Bind(wx.EVT_CLOSE, self.tutup)
        induk.Disable()
        self.Show()
        self.layar.SetFocus()
        self.player.set_hwnd(self.layar.GetHandle())
        ucap("Memuat video")

        def ambil():
            opsi = {"format": "best[ext=mp4]/best", "quiet": True, "noplaylist": True}
            with yt_dlp.YoutubeDL(opsi) as ydl:
                return ydl.extract_info(url, download=False)

        di_latar(ambil, self.mulai, self.gagal)

    def mulai(self, info):
        if self.tutup_sudah:
            return
        self.SetTitle(info.get("title", "Jendela pemutar"))
        self.player.set_media(self.instance.media_new(info["url"]))
        self.player.play()
        ucap("Memutar " + info.get("title", ""))
        # Volume baru bisa diatur setelah audio VLC benar-benar aktif
        for jeda in (500, 1500, 3000):
            wx.CallLater(jeda, self.pastikan_suara)

    def pastikan_suara(self):
        if not self.tutup_sudah:
            self.player.audio_set_mute(False)
            self.player.audio_set_volume(self.volume)

    def gagal(self, pesan):
        if not self.tutup_sudah:
            self.Close()
            self.induk.gagal(pesan)

    def tombol(self, e):
        k = e.GetKeyCode()
        if k == wx.WXK_ESCAPE:
            self.Close()
        elif k in (wx.WXK_LEFT, wx.WXK_RIGHT):
            detik = 20 if e.ShiftDown() else 10
            if k == wx.WXK_LEFT:
                detik = -detik
            self.player.set_time(max(0, self.player.get_time() + detik * 1000))
            ucap("%s %d detik" % ("Maju" if detik > 0 else "Mundur", abs(detik)))
        elif k in (wx.WXK_UP, wx.WXK_DOWN):
            self.volume = min(100, max(0, self.volume + (10 if k == wx.WXK_UP else -10)))
            self.player.audio_set_volume(self.volume)
            ucap("Volume %d persen" % self.volume)
        elif k == wx.WXK_SPACE:
            self.player.pause()
        elif k == ord("D") and e.ControlDown():
            self.induk.unduh(self.url, self)
        else:
            e.Skip()

    def tutup(self, e):
        self.tutup_sudah = True
        self.player.stop()
        self.induk.Enable()
        self.induk.Raise()
        self.induk.daftar.SetFocus()
        self.Destroy()


if __name__ == "__main__":
    app = wx.App()
    Utama()
    app.MainLoop()
