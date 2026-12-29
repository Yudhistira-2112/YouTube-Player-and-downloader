import os
import json
import time
import webbrowser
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


NOMOR_WA = "62895622341691"
KATEGORI = ["Bug", "Saran dan masukan", "Kritik dan saran", "Lainnya"]
_cache = {}
_kunci = threading.Lock()


def ambil_video(url):
    # Satu video hanya diambil sekali, hasilnya disimpan 30 menit
    with _kunci:
        data = _cache.get(url)
        if not data or time.time() - data["waktu"] > 1800:
            data = _cache[url] = {"waktu": time.time(), "kunci": threading.Lock()}
    with data["kunci"]:
        if "info" not in data:
            opsi = {"format": "18/best[ext=mp4]/best", "quiet": True, "noplaylist": True}
            with yt_dlp.YoutubeDL(opsi) as ydl:
                data["info"] = ydl.extract_info(url, download=False)
        return data["info"]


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
        ("Pilih folder download", "folder"), ("Kirim umpan balik ke developer", "umpan"), ("Cek pembaruan", "update"), ("Keluar", "keluar")]


class Utama(wx.Frame):
    def __init__(self):
        super().__init__(None, title="Pemutar YouTube", size=(800, 600))
        self.folder = os.path.join(os.path.expanduser("~"), "Downloads")
        self.tumpukan = []
        self.nomor = 0
        self.memuat = False
        self.tanpa_tanya = False
        self.siapkan = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.siapkan_video, self.siapkan)
        self.Bind(wx.EVT_CLOSE, self.saat_tutup)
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
        wx.CallLater(1000, ucap, "Selamat datang di Pemutar YouTube")
        wx.CallLater(4000, self.cek_update, True)

    def cek_update(self, diam=False):
        if not REPO or not getattr(sys, "frozen", False):
            if not diam:
                ucap("Updater hanya aktif pada versi dari GitHub")
            return

        def cek():
            alamat = "https://api.github.com/repos/%s/releases/latest" % REPO
            with urllib.request.urlopen(alamat, timeout=15) as r:
                rilis = json.load(r)
            try:
                catatan = "https://raw.githubusercontent.com/%s/%s/CHANGELOG.md" % (
                    REPO, rilis["tag_name"])
                with urllib.request.urlopen(catatan, timeout=15) as r:
                    rilis["catatan"] = r.read().decode("utf-8-sig")
            except Exception:
                rilis["catatan"] = "Catatan perubahan tidak tersedia."
            return rilis

        def selesai(rilis):
            if rilis["tag_name"] == VERSI:
                if not diam:
                    ucap("Sudah versi terbaru")
                return
            ukuran = next((a["size"] for a in rilis["assets"]
                           if a["name"].endswith(".exe")), 0)
            judul = "Versi %s tersedia, ukuran %d MB" % (
                rilis["tag_name"], round(ukuran / 1048576))
            with wx.Dialog(self, title=judul, size=(520, 420)) as d:
                isi = wx.TextCtrl(d, value=judul + "\n\n" + rilis["catatan"],
                                  style=wx.TE_MULTILINE | wx.TE_READONLY)
                tombol = d.CreateButtonSizer(wx.OK | wx.CANCEL)
                d.FindWindow(wx.ID_OK).SetLabel("Perbarui sekarang")
                d.FindWindow(wx.ID_CANCEL).SetLabel("Nanti saja")
                tata = wx.BoxSizer(wx.VERTICAL)
                tata.Add(isi, 1, wx.EXPAND | wx.ALL, 8)
                tata.Add(tombol, 0, wx.ALL, 8)
                d.SetSizer(tata)
                isi.SetFocus()
                setuju = d.ShowModal() == wx.ID_OK
            if setuju:
                self.pasang_update(rilis)

        di_latar(cek, selesai, (lambda p: None) if diam else self.gagal)

    def pasang_update(self, rilis):
        exe = sys.executable
        baru = exe + ".baru"
        alamat = next(a["browser_download_url"] for a in rilis["assets"]
                      if a["name"].endswith(".exe"))
        ukuran = next(a["size"] for a in rilis["assets"]
                      if a["name"].endswith(".exe"))

        def selesai():
            skrip = os.path.join(tempfile.gettempdir(), "update_pemutar.bat")
            with open(skrip, "w") as f:
                f.write('@echo off\n:ulang\ntimeout /t 2 /nobreak >nul\n'
                        'move /Y "%EXE_BARU%" "%EXE_LAMA%" >nul || goto ulang\n'
                        'start "" "%EXE_LAMA%"\ndel "%~f0"\n')
            env = dict(os.environ, EXE_BARU=baru, EXE_LAMA=exe,
                       PYINSTALLER_RESET_ENVIRONMENT="1")
            subprocess.Popen(["cmd", "/c", skrip], env=env,
                             creationflags=subprocess.CREATE_NO_WINDOW)
            self.tanpa_tanya = True
            self.Close()

        ProgresUpdate(self, alamat, baru, ukuran, selesai)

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
        elif jenis == "umpan":
            self.umpan_balik()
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

    def siapkan_video(self, e):
        item = self.item()
        if item and item["jenis"] == "video":
            di_latar(lambda: ambil_video(item["url"]), lambda _: None, lambda _: None)

    def saat_tutup(self, e):
        if not self.tanpa_tanya and e.CanVeto():
            jawab = wx.MessageBox("Yakin ingin menutup aplikasi?", "Konfirmasi",
                                  wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self)
            if jawab != wx.YES:
                e.Veto()
                return
            ucap("Terima kasih sudah memakai Pemutar YouTube")
            self.Hide()
            wx.CallLater(2500, self.Destroy)
        else:
            self.Destroy()

    def umpan_balik(self):
        with wx.Dialog(self, title="Umpan balik", size=(480, 420)) as d:
            tata = wx.BoxSizer(wx.VERTICAL)

            def tambah(label, buat, besar=0):
                tata.Add(wx.StaticText(d, label=label), 0, wx.LEFT | wx.TOP, 8)
                kontrol = buat()
                tata.Add(kontrol, besar, wx.EXPAND | wx.ALL, 8)
                return kontrol

            kategori = tambah("Kategori", lambda: wx.Choice(d, choices=KATEGORI))
            kategori.SetSelection(0)
            nama = tambah("Nama (boleh kosong)", lambda: wx.TextCtrl(d))
            pesan = tambah("Pesan", lambda: wx.TextCtrl(d, style=wx.TE_MULTILINE), 1)
            tata.Add(d.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL, 8)
            d.FindWindow(wx.ID_OK).SetLabel("Kirim lewat WhatsApp")
            d.SetSizer(tata)
            kategori.SetFocus()
            while d.ShowModal() == wx.ID_OK:
                if not pesan.GetValue().strip():
                    wx.MessageBox("Pesan belum diisi.", "Umpan balik", wx.OK, d)
                    pesan.SetFocus()
                    continue
                teks = "Kategori: %s\nNama: %s\nVersi: %s\n\n%s" % (
                    kategori.GetStringSelection(), nama.GetValue() or "-",
                    VERSI, pesan.GetValue().strip())
                webbrowser.open("https://wa.me/%s?text=%s" % (
                    NOMOR_WA, urllib.parse.quote(teks)))
                ucap("Membuka WhatsApp. Tekan kirim di WhatsApp.")
                break

    def saat_pindah(self, e):
        self.siapkan.StartOnce(800)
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
        with wx.DirDialog(induk or self, "Simpan hasil di folder", self.folder) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            self.folder = d.GetPath()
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
        di_latar(kerja, lambda _: ucap("Download selesai, disimpan di " + self.folder), self.gagal)


class ProgresUpdate(wx.Dialog):
    def __init__(self, induk, alamat, tujuan, ukuran, selesai):
        super().__init__(induk, title="Mengunduh pembaruan", size=(460, 200))
        self.induk = induk
        self.batal = False
        self.teks = wx.TextCtrl(self, style=wx.TE_READONLY)
        self.batang = wx.Gauge(self, range=100)
        tombol = wx.Button(self, wx.ID_CANCEL, "Batal")
        tata = wx.BoxSizer(wx.VERTICAL)
        for isi in (self.teks, self.batang, tombol):
            tata.Add(isi, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(tata)
        self.Bind(wx.EVT_CHAR_HOOK, self.tombol_ditekan)
        self.Bind(wx.EVT_BUTTON, lambda e: self.batalkan(), tombol)
        self.Bind(wx.EVT_CLOSE, lambda e: self.batalkan())
        self.perbarui(0, ukuran)
        induk.Disable()
        self.Show()
        self.teks.SetFocus()
        ucap("Mengunduh pembaruan. Tekan spasi untuk mendengar progres.")

        def kerja():
            diterima = 0
            persen_lama = 0
            with urllib.request.urlopen(alamat, timeout=30) as r, open(tujuan, "wb") as f:
                while not self.batal:
                    potong = r.read(262144)
                    if not potong:
                        break
                    f.write(potong)
                    diterima += len(potong)
                    persen = diterima * 100 // ukuran
                    if persen != persen_lama:
                        persen_lama = persen
                        wx.CallAfter(self.perbarui, diterima, ukuran)
            if not self.batal and diterima != ukuran:
                raise IOError("Unduhan tidak lengkap, coba lagi.")

        def beres(_):
            if self.batal:
                if os.path.exists(tujuan):
                    os.remove(tujuan)
                return
            self.tutup()
            ucap("Unduhan selesai, aplikasi akan dibuka ulang")
            selesai()

        def gagal(pesan):
            if not self.batal:
                self.tutup()
                induk.gagal(pesan)

        di_latar(kerja, beres, gagal)

    def perbarui(self, diterima, ukuran):
        persen = min(100, diterima * 100 // ukuran)
        self.batang.SetValue(persen)
        self.teks.SetValue("%d persen, %d dari %d MB" % (
            persen, diterima // 1048576, round(ukuran / 1048576)))

    def tombol_ditekan(self, e):
        if e.GetKeyCode() == wx.WXK_SPACE:
            ucap(self.teks.GetValue())
        elif e.GetKeyCode() == wx.WXK_ESCAPE:
            self.batalkan()
        else:
            e.Skip()

    def batalkan(self):
        self.batal = True
        self.tutup()
        ucap("Pembaruan dibatalkan")

    def tutup(self):
        self.induk.Enable()
        self.induk.daftar.SetFocus()
        self.Destroy()


class Pemutar(wx.Frame):
    def __init__(self, induk, url):
        super().__init__(induk, title="Jendela pemutar", size=(900, 560))
        self.induk = induk
        self.url = url
        self.volume = 80
        self.tutup_sudah = False
        self.instance = vlc.Instance("--network-caching=600")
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

        di_latar(lambda: ambil_video(url), self.mulai, self.gagal)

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
