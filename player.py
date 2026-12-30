import os
import json
import time
import random
import re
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

import shutil
import zipfile
import hashlib
import io

FOLDER_DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                           "PemutarYouTube")
FOLDER_YTDLP = os.path.join(FOLDER_DATA, "ytdlp")

import vlc

if os.path.isdir(FOLDER_YTDLP):
    sys.path.insert(0, FOLDER_YTDLP)
try:
    import yt_dlp
except Exception:
    # Update rusak: buang dan kembali ke versi bawaan
    sys.path.remove(FOLDER_YTDLP)
    for nama in [n for n in sys.modules if n.startswith("yt_dlp")]:
        del sys.modules[nama]
    shutil.rmtree(FOLDER_YTDLP, ignore_errors=True)
    import yt_dlp
from yt_dlp.version import __version__ as VERSI_YTDLP
from yt_dlp.cookies import extract_cookies_from_browser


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


def lagu(url):
    return "music.youtube.com/watch" in url


def ambil_radio_musik(url):
    # Antrean otomatis seperti YouTube Music: daftar "mix" dari lagu ini
    vid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("v", [""])[0]
    for situs, awalan in (("music", "RDAMVM"), ("www", "RD")):
        try:
            info = ambil_daftar("https://%s.youtube.com/watch?v=%s&list=%s%s"
                                % (situs, vid, awalan, vid))
        except Exception:
            continue
        ids = [x.get("id") for x in info.get("entries") or [] if x and x.get("id")]
        if len(ids) > 1:
            return ["https://music.youtube.com/watch?v=" + x for x in ids if x != vid]
    return []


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
POLA_LINK = re.compile(r"^(https?://)?((www|m|music)\.)?(youtube\.com|youtu\.be)/\S+$")
MODE = ["Normal", "Ulang 1 lagu", "Acak", "Putar otomatis"]
KUALITAS = {"Audio MP3": ["128 kbps", "192 kbps", "256 kbps", "320 kbps"],
            "Video MP4": ["360p", "480p", "720p", "1080p"]}
KATEGORI = ["Bug", "Saran dan masukan", "Kritik dan saran", "Lainnya"]
_cache = {}
_kunci = threading.Lock()


_siap_pakai = []          # pengambil yang dipakai ulang (cookie dan data player tetap ada)
_ringan_ditolak = False


def ambil_cadangan(url):
    try:
        ydl = _siap_pakai.pop()
    except IndexError:
        ydl = yt_dlp.YoutubeDL({
            "format": "18/best[ext=mp4]/best", "quiet": True, "noplaylist": True,
            "cookiesfrombrowser": COOKIES,
            "extractor_args": {"youtube": {"skip": ["dash", "hls", "translated_subs"]}}})
    try:
        return ydl.extract_info(url, download=False)
    except Exception as e:
        if "Requested format" not in str(e):
            raise
        # Format biasa tidak ada: ambil semua jenis format yang tersedia
        opsi = {"format": "18/b[height<=720]/bv*[height<=720]+ba/b/bv*+ba/ba",
                "quiet": True, "noplaylist": True, "cookiesfrombrowser": COOKIES}
        with yt_dlp.YoutubeDL(opsi) as lengkap:
            return lengkap.extract_info(url, download=False)
    finally:
        _siap_pakai.append(ydl)


def buat_media(instance, info):
    bagian = info.get("requested_formats")
    if not bagian:
        return instance.media_new(info["url"])
    # Gambar dan suara terpisah: gabungkan di VLC
    media = instance.media_new(bagian[0]["url"])
    for lain in bagian[1:]:
        media.add_option(":input-slave=" + lain["url"])
    return media


def ambil_video(url):
    # Satu video hanya diambil sekali, hasilnya disimpan 30 menit
    with _kunci:
        data = _cache.get(url)
        if not data or time.time() - data["waktu"] > 1800:
            data = _cache[url] = {"waktu": time.time(), "kunci": threading.Lock()}
    with data["kunci"]:
        if "info" not in data:
            opsi = {"quiet": True, "noplaylist": True, "format": "bestaudio/18/best" if lagu(url) else "18/best[ext=mp4]/best"}
            cepat = dict(opsi, extractor_args={"youtube": {
                "player_client": ["android_vr"],
                "player_skip": ["webpage", "configs"],
                "skip": ["dash", "hls", "translated_subs"]}})
            global _ringan_ditolak
            awal = time.time()
            data["jalur"] = "cadangan"
            info = None
            if not _ringan_ditolak:
                try:
                    with yt_dlp.YoutubeDL(cepat) as ydl:
                        info = ydl.extract_info(url, download=False)
                    data["jalur"] = "ringan"
                except Exception as e:
                    # Sekali dikira bot, jangan dicoba lagi selama aplikasi terbuka
                    _ringan_ditolak = "not a bot" in str(e)
            data["info"] = info or ambil_cadangan(url)
            data["jalur"] += ", login " + ("terbaca" if COOKIES else "tidak terbaca")
            data["info"]["_ukur"] = (time.time() - awal, data["jalur"])
        return data["info"]


COOKIES = None       # diisi setelah login ditemukan
BROWSER = ["firefox", "chrome", "edge", "brave", "opera", "vivaldi"]


def browser_default():
    try:
        import winreg
        kunci = (r"Software\Microsoft\Windows\Shell\Associations"
                 r"\UrlAssociations\https\UserChoice")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, kunci) as k:
            nama = winreg.QueryValueEx(k, "ProgId")[0].lower()
    except Exception:
        return ""
    for kata, browser in (("firefox", "firefox"), ("chrome", "chrome"), ("msedge", "edge"),
                          ("brave", "brave"), ("opera", "opera"), ("vivaldi", "vivaldi")):
        if kata in nama:
            return browser
    return ""


def sudah_login():
    global COOKIES
    utama = browser_default()
    for browser in sorted(BROWSER, key=lambda x: x != utama):
        try:
            jar = extract_cookies_from_browser(browser)
            if any(c.name == "LOGIN_INFO" and "youtube.com" in c.domain for c in jar):
                COOKIES = (browser,)
                return True
        except Exception:
            continue
    return False


def versi_angka(v):
    return tuple(int(x) for x in v.strip().lstrip("vV").split("."))


def baca_pypi(nama, versi=None):
    alamat = "https://pypi.org/pypi/%s/%sjson" % (nama, versi + "/" if versi else "")
    with urllib.request.urlopen(alamat, timeout=20) as r:
        return json.load(r)


def pasang_ytdlp(data):
    ejs = next(re.search(r"==\s*([\d.]+)", x).group(1)
               for x in data["info"]["requires_dist"] if x.startswith("yt-dlp-ejs"))
    sementara = FOLDER_YTDLP + "_baru"
    shutil.rmtree(sementara, ignore_errors=True)
    for paket in (data, baca_pypi("yt-dlp-ejs", ejs)):
        berkas = next(u for u in paket["urls"] if u["filename"].endswith(".whl"))
        with urllib.request.urlopen(berkas["url"], timeout=60) as r:
            isi = r.read()
        if hashlib.sha256(isi).hexdigest() != berkas["digests"]["sha256"]:
            raise IOError(T("File update rusak, coba lagi."))
        zipfile.ZipFile(io.BytesIO(isi)).extractall(sementara)
    shutil.rmtree(FOLDER_YTDLP, ignore_errors=True)
    os.replace(sementara, FOLDER_YTDLP)


RADIO = {}       # alamat siaran -> nama stasiun
SERVER_RADIO = ["de1.api.radio-browser.info", "nl1.api.radio-browser.info",
                "at1.api.radio-browser.info", "fi1.api.radio-browser.info"]


_daftar_radio = {"ID": [], "MY": []}
NEGARA = {"ID": "Indonesia", "MY": "Malaysia"}


def ambil_radio(negara):
    if _daftar_radio[negara]:
        return _daftar_radio[negara]
    jalur = "/json/stations/bycountrycodeexact/%s?hidebroken=true&order=name" % negara
    for server in random.sample(SERVER_RADIO, len(SERVER_RADIO)):
        try:
            minta = urllib.request.Request("https://" + server + jalur,
                                           headers={"User-Agent": "PemutarYouTube/1.0"})
            with urllib.request.urlopen(minta, timeout=20) as r:
                data = json.load(r)
            break
        except Exception:
            continue
    else:
        raise IOError(T("Daftar radio tidak bisa diambil, coba lagi nanti."))
    isi = _daftar_radio[negara]
    for x in data:
        url = x.get("url_resolved") or x.get("url")
        nama = (x.get("name") or "").strip()
        if url and nama and url not in RADIO:
            RADIO[url] = nama
        if url in RADIO and all(i["url"] != url for i in isi):
            isi.append({"url": url, "jenis": "radio", "label": RADIO[url],
                        "daerah": (x.get("state") or "").strip(),
                        "cari": " ".join(str(x.get(k) or "") for k in
                                         ("name", "state", "tags")).lower()})
    return isi


BERKAS_ATUR = os.path.join(FOLDER_DATA, "pengaturan.json")
ATUR = {"folder": os.path.join(os.path.expanduser("~"), "Downloads"), "tanya_folder": True,
        "format": "Audio MP3", "mp3": "320 kbps", "video": "720p", "mode": "Normal",
        "volume": 80, "lompat": 10, "langkah_volume": 10, "sambutan": True,
        "konfirmasi": True, "bahasa": "Indonesia", "clipboard": True, "cek_update": True, "login": False}
try:
    with open(BERKAS_ATUR, encoding="utf-8") as f:
        ATUR.update(json.load(f))
except Exception:
    pass


def simpan_atur():
    os.makedirs(FOLDER_DATA, exist_ok=True)
    with open(BERKAS_ATUR, "w", encoding="utf-8") as f:
        json.dump(ATUR, f, indent=2)


EN = {'Pembaruan gagal dipasang.': 'The update could not be installed.', 'Judul lagu atau penyanyi': 'Song title or artist', 'Kecepatan %g kali': 'Speed %g times', 'Mati': 'Off', 'Bawaan (Full Bass)': 'Default (Full Bass)', 'File equalizer tidak bisa dibaca.': 'Could not read the equalizer file.', 'Nama setelan': 'Setting name', 'Nama sudah ada. Timpa?': 'That name exists. Overwrite?', 'Setelan equalizer disimpan': 'Equalizer setting saved', 'Buka file .equ': 'Open .equ file', 'Simpan sebagai .equ': 'Save as .equ', 'Selesaikan rekaman dulu': 'Finish the recording first', 'Dihapus dari favorit': 'Removed from favorites', 'Ditambahkan ke favorit': 'Added to favorites', 'Ditambahkan ke antrean, nomor %d': 'Added to queue, number %d', 'Lihat antrean': 'View queue', 'Favorit': 'Favorites', 'Riwayat': 'History', 'Daftar pintasan (F1)': 'Keyboard shortcuts (F1)', 'Masih kosong': 'Nothing here yet', 'Naikkan': 'Move up', 'Turunkan': 'Move down', 'Hapus dari antrean': 'Remove from queue', 'Tambah ke antrean': 'Add to queue', 'Hapus dari favorit': 'Remove from favorites', 'Tambah ke favorit': 'Add to favorites', 'Hapus semua riwayat': 'Clear history', 'Melanjutkan dari menit %d': 'Resuming from minute %d', 'Antrean kosong': 'Queue is empty', 'Pembaruan gagal dipasang. Aplikasi lama dibuka kembali.': 'The update could not be installed. The old version was reopened.', 'Simpan rekaman': 'Save recording', 'Efek suara': 'Voice effect', 'Volume vokal, persen': 'Vocal volume, percent', 'Volume musik, persen': 'Music volume, percent', 'Koreksi jeda mikrofon, milidetik': 'Microphone delay correction, milliseconds', 'Rekaman tidak tersedia sekarang': 'Recording is not available now', 'Pakai headset supaya musik tidak ikut terekam. Lagu diulang dari awal. Tekan C lagi untuk selesai. Mulai?': 'Use headphones so the music is not recorded. The song restarts. Press C again to finish. Start?', 'Rekam karaoke': 'Karaoke recording', 'Rekaman dibuang': 'Recording discarded', 'Memproses rekaman, tunggu': 'Processing recording, please wait', 'Rekaman tersimpan: ': 'Recording saved: ', 'Buang rekaman ini?': 'Discard this recording?', 'Tautan disalin': 'Link copied', 'Gagal menyalin, coba lagi': 'Could not copy, try again', 'Mengunduh': 'Downloading', 'Menyiapkan download': 'Preparing download', 'Mulai download. Tekan spasi untuk mendengar progres.': 'Download started. Press space to hear progress.', 'Memproses file, tunggu': 'Processing file, please wait', 'Terunduh %.1f MB': 'Downloaded %.1f MB', '%d persen, terunduh %.1f dari %.1f MB': '%d percent, downloaded %.1f of %.1f MB', '%d persen': '%d percent', 'Download dibatalkan': 'Download cancelled', 'Download sebagai audio': 'Download as audio', 'Download sebagai video': 'Download as video', 'Salin tautan': 'Copy link', "Video ini tidak menyediakan format yang bisa diputar atau diunduh. Coba Update yt-dlp di menu, atau pilih video lain.": "This video has no playable or downloadable format. Try Update yt-dlp in the menu, or pick another video.", 'Ulang 1 lagu': 'Repeat one', 'Acak': 'Shuffle', 'Putar otomatis': 'Autoplay', 'Saran dan masukan': 'Suggestion', 'Kritik dan saran': 'Criticism', 'Lainnya': 'Other', 'Format download bawaan': 'Default download format', 'Kualitas MP3 bawaan': 'Default MP3 quality', 'Kualitas video bawaan': 'Default video quality', 'Tanya folder setiap download': 'Ask for folder on every download', 'Mode pemutaran bawaan': 'Default playback mode', 'Volume awal, persen': 'Starting volume, percent', 'Lompatan maju mundur, detik (Shift dua kali lipat)': 'Seek step, seconds (Shift doubles it)', 'Langkah volume, persen': 'Volume step, percent', 'Ucapan selamat datang': 'Welcome message', 'Konfirmasi sebelum keluar': 'Confirm before exit', 'Deteksi link dari clipboard': 'Detect links in clipboard', 'Cek pembaruan saat dibuka': 'Check for updates at startup', 'Pakai login YouTube dari browser (opsional)': 'Use YouTube login from browser (optional)', 'Bahasa aplikasi (buka ulang aplikasi)': 'App language (restart the app)', 'Cari video': 'Search videos', 'Cari channel': 'Search channels', 'Cari playlist': 'Search playlists', 'Buka link': 'Open link', 'Dengar radio Indonesia': 'Indonesian radio', 'Dengar radio Malaysia': 'Malaysian radio', 'Pengaturan': 'Settings', 'Masuk akun YouTube (opsional)': 'Sign in to YouTube (optional)', 'Kirim umpan balik ke developer': 'Send feedback to developer', 'Cek pembaruan': 'Check for updates', 'Update yt-dlp': 'Update yt-dlp', 'Keluar': 'Exit', 'Video belum mulai.': 'Video has not started.', 'Daftar radio tidak bisa diambil, coba lagi nanti.': 'Could not get the radio list, try again later.', '(tanpa judul)': '(no title)', 'Gagal': 'Failed', 'Memuat': 'Loading', 'Memeriksa akun YouTube': 'Checking YouTube account', 'Pengaturan disimpan': 'Settings saved', 'Isi link': 'Link contents', 'Radio ': 'Radio ', 'Memuat daftar radio': 'Loading radio list', 'Batal': 'Cancel', 'Mengunduh pembaruan. Tekan spasi untuk mendengar progres.': 'Downloading update. Press space to hear progress.', 'Pembaruan dibatalkan': 'Update cancelled', 'Memuat video': 'Loading video', 'File update rusak, coba lagi.': 'Update file is damaged, try again.', 'Pemutar YouTube': 'YouTube Player', 'Menu utama': 'Main menu', 'Selamat datang di Pemutar YouTube': 'Welcome to YouTube Player', 'Versi %s tersedia, ukuran %d MB': 'Version %s is available, size %d MB', 'Yakin ingin menutup aplikasi?': 'Are you sure you want to close the app?', 'Konfirmasi': 'Confirm', 'Terima kasih sudah memakai Pemutar YouTube': 'Thank you for using YouTube Player', 'Setelah berhasil masuk, tutup browsernya lalu pilih OK.': 'After signing in, close the browser and choose OK.', 'Masuk': 'Sign in', 'Simpan': 'Save', 'yt-dlp %s tersedia, yang dipakai %s. Update sekarang?': 'yt-dlp %s is available, you have %s. Update now?', 'Mengunduh yt-dlp, tunggu': 'Downloading yt-dlp, please wait', 'Link terdeteksi': 'Link detected', 'Kategori': 'Category', 'Nama (boleh kosong)': 'Name (optional)', 'Pesan': 'Message', 'Kirim lewat WhatsApp': 'Send via WhatsApp', 'Pilih daerah': 'Choose region', 'Mulai download ': 'Starting download ', 'Mengunduh pembaruan': 'Downloading update', 'Unduhan selesai, aplikasi akan dibuka ulang': 'Download complete, the app will restart', '%d persen, %d dari %d MB': '%d percent, %d of %d MB', 'Jendela pemutar': 'Player window', 'Memutar ': 'Playing ', 'Updater hanya aktif pada versi dari GitHub': 'The updater only works in the GitHub build', 'Catatan perubahan tidak tersedia.': 'Change log not available.', 'Perbarui sekarang': 'Update now', 'Nanti saja': 'Later', 'Kata kunci ': 'Keyword ', 'Tempel link YouTube': 'Paste a YouTube link', 'Tidak ada hasil': 'No results', '%d hasil. %s': '%d results. %s', 'Akun YouTube': 'YouTube account', 'Link YouTube terdeteksi di clipboard. Buka sekarang?\n': 'A YouTube link was found in the clipboard. Open it?\n', 'Umpan balik': 'Feedback', 'Membuka WhatsApp. Tekan kirim di WhatsApp.': 'Opening WhatsApp. Press send in WhatsApp.', 'Cari radio (nama atau kota)': 'Search radio (name or city)', 'Daftar lengkap radio': 'All radio stations', 'Pilih kota atau daerah': 'Choose city or region', 'Daftar radio': 'Radio list', 'Tidak ditemukan': 'Not found', '%d pilihan. %s': '%d choices. %s', 'Simpan hasil di folder': 'Save to folder', 'Unduhan tidak lengkap, coba lagi.': 'Download incomplete, try again.', 'Tidak tersedia untuk radio': 'Not available for radio', ', %d menit %d detik': ', %d minutes %d seconds', 'Sudah versi terbaru': 'Already up to date', 'Hasil ': 'Results ', 'Folder download: ': 'Download folder: ', 'Folder download': 'Download folder', 'yt-dlp sudah versi terbaru': 'yt-dlp is up to date', 'Selesai. Tutup lalu buka lagi aplikasinya.': 'Done. Close and reopen the app.', 'Pesan belum diisi.': 'The message is empty.', 'Nama radio atau kota': 'Radio name or city', 'Kualitas': 'Quality', 'Download selesai, disimpan di ': 'Download complete, saved to ', 'Pilih video dulu': 'Select a video first', 'Login terbaca dari browser ': 'Login found in browser ', 'Siaran terputus': 'Stream disconnected', 'Video selesai': 'Video finished', '%s %d detik': '%s %d seconds', 'Volume %d persen': 'Volume %d percent', 'Maju': 'Forward', 'Mundur': 'Back', 'Memutar ulang': 'Replaying', 'Mode ': 'Mode ', 'Judul lagu untuk karaoke': 'Song title for karaoke', '%d Hz, desibel': '%d Hz, decibels', 'Vokal dikurangi': 'Vocals reduced', 'Vokal normal': 'Vocals normal', 'Login belum terbaca. Login bersifat opsional, aplikasi tetap bisa dipakai tanpa akun. Chrome dan Edge sering mengunci data login, Firefox biasanya bisa dibaca. Sebaiknya pakai akun cadangan, karena akun bisa dibatasi Google.\n\nBuka halaman masuk?': 'Login could not be read. Signing in is optional, the app works without an account. Chrome and Edge often lock login data, Firefox can usually be read. A spare account is safer, because Google may restrict the account.\n\nOpen the sign-in page?'}


def T(teks):
    return EN.get(teks, teks) if ATUR["bahasa"] == "English" else teks


# nama setelan, label, pilihan (None = centang)
SETELAN = [
    ("bahasa", T("Bahasa aplikasi (buka ulang aplikasi)"), ["Indonesia", "English"]),
    ("format", T("Format download bawaan"), ["Audio MP3", "Video MP4"]),
    ("mp3", T("Kualitas MP3 bawaan"), KUALITAS["Audio MP3"]),
    ("video", T("Kualitas video bawaan"), KUALITAS["Video MP4"]),
    ("tanya_folder", T("Tanya folder setiap download"), None),
    ("mode", T("Mode pemutaran bawaan"), MODE),
    ("volume", T("Volume awal, persen"), [20, 40, 60, 80, 100]),
    ("lompat", T("Lompatan maju mundur, detik (Shift dua kali lipat)"), [5, 10, 15, 30]),
    ("langkah_volume", T("Langkah volume, persen"), [2, 5, 10, 20]),
    ("sambutan", T("Ucapan selamat datang"), None),
    ("konfirmasi", T("Konfirmasi sebelum keluar"), None),
    ("clipboard", T("Deteksi link dari clipboard"), None),
    ("cek_update", T("Cek pembaruan saat dibuka"), None),
    ("login", T("Pakai login YouTube dari browser (opsional)"), None),
]



def saringan(entri, saring):
    entri = [x for x in entri if x]
    if saring:            # lama minimum dalam detik
        return [x for x in entri if (x.get("duration") or 0) >= saring]
    return entri



def baca_hasil(entri):
    hasil = []
    for item in entri:
        if not item:
            continue
        judul = item.get("title") or item.get("channel") or T("(tanpa judul)")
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
                label += T(", %d menit %d detik") % divmod(int(item["duration"]), 60)
        if jenis == "video" and item.get("channel"):
            label += ", " + item["channel"]
        hasil.append({"url": url, "jenis": jenis, "label": label})
    return hasil


BERKAS_DATA = os.path.join(FOLDER_DATA, "koleksi.json")
KOLEKSI = {"favorit": [], "riwayat": []}
try:
    with open(BERKAS_DATA, encoding="utf-8") as f:
        KOLEKSI.update(json.load(f))
except Exception:
    pass
ANTREAN = []


def simpan_koleksi():
    try:
        os.makedirs(FOLDER_DATA, exist_ok=True)
        with open(BERKAS_DATA, "w", encoding="utf-8") as f:
            json.dump(KOLEKSI, f, indent=1)
    except OSError:
        pass


def cari_koleksi(kunci, url):
    return next((x for x in KOLEKSI[kunci] if x["url"] == url), None)


def ubah_favorit(item):
    lama = cari_koleksi("favorit", item["url"])
    if lama:
        KOLEKSI["favorit"].remove(lama)
    else:
        KOLEKSI["favorit"].append({k: item[k] for k in ("label", "url", "jenis")})
    simpan_koleksi()
    ucap(T("Dihapus dari favorit") if lama else T("Ditambahkan ke favorit"))


def tambah_antrean(item):
    if item["jenis"] == "radio":
        RADIO[item["url"]] = item["label"]
    ANTREAN.append({"label": item["label"], "url": item["url"], "jenis": "antrean"})
    ucap(T("Ditambahkan ke antrean, nomor %d") % len(ANTREAN))


PINTASAN = [
    "F1: daftar pintasan",
    "Daftar: Enter buka, Escape kembali, Ctrl+P ke pemutar",
    "Daftar: Ctrl+F favorit, Ctrl+T tambah ke antrean, Ctrl+D download",
    "Pemutar: Spasi jeda, panah kiri dan kanan lompat, atas dan bawah volume",
    "Pemutar: D percepat, S perlambat",
    "Pemutar: N antrean atau lagu berikutnya, F favorit, R mode putar",
    "Pemutar: C rekam karaoke, V kurangi vokal, E equalizer, 8 efek binaural",
    "Pemutar: K salin tautan, I waktu muat, Ctrl+D download, Backspace ke daftar, Escape tutup",
]


MENU = [(T("Cari video"), "Video"), (T("Cari channel"), "Channel"),
        (T("Cari playlist"), "Playlist"), ("YouTube Music", "musik"), ("Karaoke", "karaoke"), ("Equalizer", "eq"), (T("Buka link"), "link"), (T("Dengar radio Indonesia"), "radio_ID"), (T("Dengar radio Malaysia"), "radio_MY"),
        (T("Pengaturan"), "atur"), (T("Masuk akun YouTube (opsional)"), "masuk"), (T("Kirim umpan balik ke developer"), "umpan"), (T("Cek pembaruan"), "update"), (T("Update yt-dlp"), "ytdlp"), (T("Keluar"), "keluar")]
MENU[-1:-1] = [(T("Lihat antrean"), "lihat_antrean"), (T("Favorit"), "favorit"),
               (T("Riwayat"), "riwayat"), (T("Daftar pintasan (F1)"), "pintasan")]


def catat_update(teks):
    try:
        os.makedirs(FOLDER_DATA, exist_ok=True)
        with open(os.path.join(FOLDER_DATA, "update.log"), "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), teks))
    except OSError:
        pass


def pasang_exe(baru, exe):
    # exe yang sedang jalan tidak bisa ditimpa, tapi bisa diganti namanya
    lama = exe + ".lama"
    for coba in range(10):
        try:
            if os.path.exists(exe):
                os.replace(exe, lama)
            os.replace(baru, exe)
            return
        except OSError:
            # Kembalikan yang lama, lalu coba lagi (misalnya sedang dipindai antivirus)
            if not os.path.exists(exe) and os.path.exists(lama):
                os.replace(lama, exe)
            if coba == 9:
                raise
            time.sleep(1)


class Utama(wx.Frame):
    def __init__(self):
        super().__init__(None, title=T("Pemutar YouTube") + " " + VERSI, size=(800, 600))
        self.folder = ATUR["folder"]
        self.tumpukan = []
        self.pemutar = None
        self.nomor = 0
        self.memuat = False
        self.tanpa_tanya = False
        self.link_clipboard = ""
        self.mode = MODE.index(ATUR["mode"])
        self.login = True
        self.Bind(wx.EVT_ACTIVATE, self.saat_aktif)
        self.siapkan = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.siapkan_video, self.siapkan)
        self.Bind(wx.EVT_CLOSE, self.saat_tutup)
        panel = wx.Panel(self)
        self.judul = wx.StaticText(panel, label=T("Menu utama"))
        self.daftar = wx.ListBox(panel, style=wx.LB_SINGLE)
        tata = wx.BoxSizer(wx.VERTICAL)
        tata.Add(self.judul, 0, wx.ALL, 8)
        tata.Add(self.daftar, 1, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(tata)
        self.Bind(wx.EVT_CHAR_HOOK, self.tombol)
        self.daftar.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.pilih())
        self.daftar.Bind(wx.EVT_LISTBOX, self.saat_pindah)
        self.daftar.Bind(wx.EVT_CONTEXT_MENU, self.menu_konteks)
        self.tampil({"nama": T("Menu utama"), "url": None,
                     "isi": [{"label": a, "jenis": b} for a, b in MENU]})
        self.Show()
        self.daftar.SetFocus()
        if ATUR["sambutan"]:
            wx.CallLater(1000, ucap, T("Selamat datang di Pemutar YouTube"))
        if ATUR["cek_update"]:
            wx.CallLater(4000, self.cek_update, True)
        wx.CallLater(2500, self.awal)

    def cek_update(self, diam=False):
        if not REPO or not getattr(sys, "frozen", False):
            if not diam:
                ucap(T("Updater hanya aktif pada versi dari GitHub"))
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
                # hanya catatan yang lebih baru dari versi terpasang
                rilis["catatan"] = re.split(r"(?m)^Versi %s\s*$" % re.escape(VERSI.lstrip("v")),
                                            rilis["catatan"])[0].strip()
            except Exception:
                rilis["catatan"] = T("Catatan perubahan tidak tersedia.")
            return rilis

        def selesai(rilis):
            if versi_angka(rilis["tag_name"]) <= versi_angka(VERSI):
                if not diam:
                    ucap(T("Sudah versi terbaru"))
                return
            ukuran = next((a["size"] for a in rilis["assets"]
                           if a["name"].endswith(".exe")), 0)
            judul = T("Versi %s tersedia, ukuran %d MB") % (
                rilis["tag_name"], round(ukuran / 1048576))
            with wx.Dialog(self, title=judul, size=(520, 420)) as d:
                isi = wx.TextCtrl(d, value=judul + "\n\n" + rilis["catatan"],
                                  style=wx.TE_MULTILINE | wx.TE_READONLY)
                tombol = d.CreateButtonSizer(wx.OK | wx.CANCEL)
                d.FindWindow(wx.ID_OK).SetLabel(T("Perbarui sekarang"))
                d.FindWindow(wx.ID_CANCEL).SetLabel(T("Nanti saja"))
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
        aset = next((a for a in rilis.get("assets", [])
                     if a.get("name", "").lower().endswith(".exe")), None)
        if not aset:
            self.gagal("Rilis ini tidak menyediakan file EXE.")
            return
        alamat = aset.get("browser_download_url")
        ukuran = aset.get("size", 0)
        sidik = aset.get("digest")
        if (not alamat or not isinstance(ukuran, int) or ukuran <= 0
                or not isinstance(sidik, str)
                or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", sidik)):
            self.gagal("Informasi file update tidak lengkap atau tidak valid. Coba lagi nanti.")
            return

        def selesai():
            marker = os.path.join(
                tempfile.gettempdir(),
                "PemutarYouTube-update-%s.ok" % os.getpid())
            try:
                if os.path.exists(marker):
                    os.remove(marker)
                pasang_exe(baru, exe)
                lingkungan = dict(
                    os.environ,
                    PYINSTALLER_RESET_ENVIRONMENT="1",
                    PEMUTAR_UPDATE_MARKER=marker)
                proses = subprocess.Popen([exe], env=lingkungan)
            except OSError as e:
                try:
                    lama = exe + ".lama"
                    if os.path.exists(lama):
                        if os.path.exists(exe):
                            os.remove(exe)
                        os.replace(lama, exe)
                except OSError as pulih:
                    catat_update("Rollback setelah gagal menjalankan update gagal: %s" % pulih)
                catat_update("Gagal memasang %s ke %s: %s" % (rilis["tag_name"], exe, e))
                self.gagal(T("Pembaruan gagal dipasang.") + "\n" + str(e))
                return

            catat_update("Menunggu pemeriksaan startup %s" % rilis["tag_name"])
            self.tanpa_tanya = True
            self.Hide()

            def pantau():
                batas = time.monotonic() + 60
                sehat = False
                while time.monotonic() < batas:
                    if os.path.isfile(marker):
                        sehat = True
                        break
                    if proses.poll() is not None:
                        break
                    time.sleep(0.5)

                if sehat:
                    try:
                        os.remove(exe + ".lama")
                    except OSError:
                        pass
                    try:
                        os.remove(exe + ".gagal")
                    except OSError:
                        pass
                    try:
                        os.remove(marker)
                    except OSError:
                        pass
                    catat_update("Startup %s berhasil; backup versi lama dibersihkan" % rilis["tag_name"])
                    wx.CallAfter(self.Destroy)
                    return

                # Versi baru gagal startup atau macet. Hentikan sebelum memulihkan EXE lama.
                try:
                    if proses.poll() is None:
                        proses.terminate()
                        try:
                            proses.wait(timeout=8)
                        except subprocess.TimeoutExpired:
                            proses.kill()
                            proses.wait(timeout=5)
                    lama = exe + ".lama"
                    if not os.path.isfile(lama):
                        raise OSError("Backup EXE lama tidak ditemukan.")
                    gagal = exe + ".gagal"
                    try:
                        os.remove(gagal)
                    except OSError:
                        pass
                    if os.path.exists(exe):
                        os.replace(exe, gagal)
                    os.replace(lama, exe)
                    try:
                        os.remove(marker)
                    except OSError:
                        pass
                    subprocess.Popen([exe], env=dict(os.environ))
                    catat_update("Rollback berhasil untuk %s; versi lama dijalankan kembali" % rilis["tag_name"])
                    wx.CallAfter(self.Destroy)
                except Exception as e:
                    catat_update("Rollback gagal untuk %s: %s" % (rilis["tag_name"], e))
                    wx.CallAfter(self.tampilkan_gagal_pemulihan, str(e))

            threading.Thread(target=pantau, daemon=True).start()

        ProgresUpdate(self, alamat, baru, ukuran, sidik, selesai)

    def tampilkan_gagal_pemulihan(self, pesan):
        self.Show()
        self.Raise()
        self.daftar.SetFocus()
        self.gagal("Versi baru gagal dijalankan dan pemulihan otomatis belum berhasil. "
                   "File cadangan mungkin masih tersedia.\n" + pesan)

    def tampil(self, halaman, posisi=0):
        self.halaman = halaman
        self.memuat = False
        self.judul.SetLabel(halaman["nama"])
        self.daftar.Set([i["label"] for i in halaman["isi"]])
        if halaman["isi"]:
            self.daftar.SetSelection(posisi)
        self.daftar.SetFocus()

    def buka_pemutar(self, url, daftar):
        p = self.pemutar
        if not p:
            self.pemutar = Pemutar(self, url, daftar)
            return
        if p.perekam:
            ucap(T("Selesaikan rekaman dulu"))
            return
        p.daftar_video = daftar
        p.muat(url)
        p.Raise()
        p.layar.SetFocus()

    def halaman_koleksi(self, jenis, baru=True, posisi=0):
        if jenis == "pintasan":
            nama, isi = T("Daftar pintasan (F1)"), [{"label": T(x), "jenis": "info"} for x in PINTASAN]
        elif jenis == "lihat_antrean":
            nama, isi = T("Lihat antrean"), list(ANTREAN)
        else:
            nama = T("Favorit") if jenis == "favorit" else T("Riwayat")
            isi = [dict(x) for x in KOLEKSI[jenis]]
        if not isi:
            ucap(T("Masih kosong"))
            if baru:
                return
        halaman = {"nama": nama, "url": None, "isi": isi}
        if baru:
            self.halaman_baru(nama, isi)
        else:
            self.tampil(halaman, max(0, min(posisi, len(isi) - 1)))

    def geser_antrean(self, i, arah):
        if i >= len(ANTREAN):
            return
        j = i + arah
        if arah == 0:
            ANTREAN.pop(i)
        elif 0 <= j < len(ANTREAN):
            ANTREAN[i], ANTREAN[j] = ANTREAN[j], ANTREAN[i]
        else:
            return
        self.halaman_koleksi("lihat_antrean", False, i if arah == 0 else j)

    def tombol(self, e):
        k = e.GetKeyCode()
        item = self.item()
        if k == wx.WXK_F1:
            self.halaman_koleksi("pintasan")
        elif k == ord("P") and e.ControlDown():
            if self.pemutar:
                self.pemutar.Raise()
                self.pemutar.layar.SetFocus()
        elif k == ord("F") and e.ControlDown():
            if item and item["jenis"] in ("video", "channel", "playlist", "radio"):
                ubah_favorit(item)
        elif k == ord("T") and e.ControlDown():
            if item and item["jenis"] in ("video", "radio"):
                tambah_antrean(item)
        elif k in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.pilih()
        elif k == wx.WXK_ESCAPE:
            self.kembali()
        elif k == ord("D") and e.ControlDown():
            item = self.item()
            if item and item["jenis"] == "video":
                self.unduh(item["url"])
            else:
                ucap(T("Pilih video dulu"))
        else:
            e.Skip()

    def item(self):
        i = self.daftar.GetSelection()
        return self.halaman["isi"][i] if i != wx.NOT_FOUND else None

    def tanya(self, pertanyaan):
        with wx.TextEntryDialog(self, pertanyaan, T("Pemutar YouTube")) as d:
            return d.GetValue().strip() if d.ShowModal() == wx.ID_OK else ""

    def pilih(self):
        item = self.item()
        if item and not self.login and item["jenis"] != "keluar":
            ucap("Masuk ke YouTube dulu")
            return
        if not item:
            return
        jenis = item["jenis"]
        if jenis in ("Video", "Channel", "Playlist"):
            kata = self.tanya(T("Kata kunci ") + jenis.lower())
            if kata:
                self.buka_daftar(url_cari(kata, jenis), T("Hasil ") + kata)
        elif jenis == "musik":
            kata = self.tanya(T("Judul lagu atau penyanyi"))
            if kata:
                self.buka_daftar("https://music.youtube.com/search?q=%s#songs"
                                 % urllib.parse.quote_plus(kata), "YouTube Music " + kata)
        elif jenis == "karaoke":
            kata = self.tanya(T("Judul lagu untuk karaoke"))
            if kata:
                self.buka_daftar(url_cari(kata + " karaoke", "Video"), "Karaoke " + kata)
        elif jenis == "eq":
            atur_equalizer(self, None)
        elif jenis == "link":
            url = self.tanya(T("Tempel link YouTube"))
            if url:
                self.buka_url(url)
        elif jenis in ("radio_ID", "radio_MY"):
            self.buka_radio(jenis[-2:])
        elif jenis in ("radio_cari", "radio_semua", "radio_daerah"):
            self.pilih_radio(jenis)
        elif jenis == "daerah":
            self.pilih_radio(jenis, item["label"])
        elif jenis == "radio":
            RADIO[item["url"]] = item["label"]
            self.buka_pemutar(item["url"], [item["url"]])
        elif jenis == "atur":
            self.pengaturan()
        elif jenis == "masuk":
            self.masuk_akun()
        elif jenis == "umpan":
            self.umpan_balik()
        elif jenis == "ytdlp":
            self.cek_ytdlp()
        elif jenis == "update":
            self.cek_update()
        elif jenis == "keluar":
            self.Close()
        elif jenis in ("lihat_antrean", "favorit", "riwayat", "pintasan"):
            self.halaman_koleksi(jenis)
        elif jenis == "info":
            ucap(item["label"])
        elif jenis == "antrean":
            if item in ANTREAN:
                ANTREAN.remove(item)
            self.buka_pemutar(item["url"], [item["url"]])
            self.halaman_koleksi("lihat_antrean", False)
        elif jenis == "video":
            self.putar(item["url"])
        else:
            self.buka_daftar(item["url"], item["label"])

    def gagal(self, pesan):
        self.memuat = False
        ucap(T("Gagal"))
        if "Requested format" in pesan:
            pesan = T("Video ini tidak menyediakan format yang bisa diputar atau diunduh. "
                      "Coba Update yt-dlp di menu, atau pilih video lain.")
        wx.MessageBox(pesan, "Error", wx.OK | wx.ICON_ERROR)

    def buka_daftar(self, url, nama, saring=None):
        self.nomor += 1
        nomor = self.nomor
        ucap(T("Memuat"))

        def selesai(info):
            if nomor != self.nomor:
                return
            if info.get("entries") is None:
                self.putar(url)
                return
            entri = list(info["entries"])
            if not entri:
                ucap(T("Tidak ada hasil"))
                return
            self.tumpukan.append((self.halaman, max(self.daftar.GetSelection(), 0)))
            isi = baca_hasil(saringan(entri, saring))
            if not isi:
                ucap(T("Tidak ada hasil"))
                return
            self.tampil({"nama": nama, "url": url, "isi": isi, "saring": saring,
                         "posisi": 1 + UKURAN_HALAMAN,
                         "habis": len(entri) < UKURAN_HALAMAN})
            ucap(T("%d hasil. %s") % (len(self.halaman["isi"]), self.daftar.GetStringSelection()))

        di_latar(lambda: ambil_daftar(url), selesai, self.gagal)

    def siapkan_video(self, e):
        item = self.item()
        if item and item["jenis"] == "video":
            di_latar(lambda: ambil_video(item["url"]), lambda _: None, lambda _: None)

    def saat_tutup(self, e):
        if ATUR["konfirmasi"] and not self.tanpa_tanya and e.CanVeto():
            jawab = wx.MessageBox(T("Yakin ingin menutup aplikasi?"), T("Konfirmasi"),
                                  wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self)
            if jawab != wx.YES:
                e.Veto()
                return
            if self.pemutar:
                self.pemutar.Close()
            ucap(T("Terima kasih sudah memakai Pemutar YouTube"))
            self.Hide()
            wx.CallLater(2500, self.Destroy)
        else:
            if self.pemutar:
                self.pemutar.Close()
            self.Destroy()

    def awal(self):
        # Beri tahu proses updater bahwa jendela utama berhasil dibuat dan startup berjalan.
        # Backup EXE lama baru dihapus oleh proses updater setelah menerima tanda ini.
        marker = os.environ.pop("PEMUTAR_UPDATE_MARKER", "")
        if marker:
            try:
                sementara = marker + ".tmp"
                with open(sementara, "w", encoding="utf-8") as f:
                    f.write(VERSI)
                os.replace(sementara, marker)
            except OSError as e:
                catat_update("Tidak bisa menulis tanda startup sehat: %s" % e)
        if os.environ.pop("GAGAL_UPDATE", ""):
            wx.MessageBox(T("Pembaruan gagal dipasang. Aplikasi lama dibuka kembali."),
                          T("Gagal"), wx.OK, self)
        self.cek_clipboard()
        if ATUR["cek_update"]:
            self.cek_ytdlp(diam=True)
        if ATUR["login"]:
            di_latar(sudah_login, lambda ada: None, lambda p: None)

    def masuk_akun(self):
        ucap(T("Memeriksa akun YouTube"))

        def selesai(ada):
            if ada:
                ATUR["login"] = True
                simpan_atur()
                _siap_pakai.clear()
                wx.MessageBox(T("Login terbaca dari browser ") + COOKIES[0] + ".",
                              T("Akun YouTube"), wx.OK, self)
                return
            tanya = (T(("Login belum terbaca. Login bersifat opsional, aplikasi tetap bisa "
                     "dipakai tanpa akun. Chrome dan Edge sering mengunci data login, "
                     "Firefox biasanya bisa dibaca. Sebaiknya pakai akun cadangan, "
                     "karena akun bisa dibatasi Google.\n\nBuka halaman masuk?")))
            if wx.MessageBox(tanya, "Akun YouTube", wx.YES_NO | wx.NO_DEFAULT, self) != wx.YES:
                return
            webbrowser.open("https://accounts.google.com/ServiceLogin?service=youtube"
                            "&continue=https%3A%2F%2Fwww.youtube.com%2F")
            wx.MessageBox(T("Setelah berhasil masuk, tutup browsernya lalu pilih OK."),
                          T("Masuk"), wx.OK, self)
            self.masuk_akun()

        di_latar(sudah_login, selesai, self.gagal)

    def pengaturan(self):
        global COOKIES
        with wx.Dialog(self, title=T("Pengaturan")) as d:
            tata = wx.BoxSizer(wx.VERTICAL)
            kontrol = {}
            for kunci, label, pilihan in SETELAN:
                if pilihan is None:
                    k = wx.CheckBox(d, label=label)
                    k.SetValue(bool(ATUR[kunci]))
                else:
                    tata.Add(wx.StaticText(d, label=label), 0, wx.LEFT | wx.TOP, 6)
                    k = wx.ComboBox(d, choices=[T(str(p)) for p in pilihan], style=wx.CB_READONLY)
                    k.SetStringSelection(T(str(ATUR[kunci])))
                tata.Add(k, 0, wx.EXPAND | wx.ALL, 4)
                kontrol[kunci] = (k, pilihan)
            folder = wx.Button(d, label=T("Folder download: ") + ATUR["folder"])
            tata.Add(folder, 0, wx.EXPAND | wx.ALL, 4)
            baru = [ATUR["folder"]]

            def ganti(e):
                with wx.DirDialog(d, T("Folder download"), baru[0]) as f:
                    if f.ShowModal() == wx.ID_OK:
                        baru[0] = f.GetPath()
                        folder.SetLabel(T("Folder download: ") + baru[0])

            folder.Bind(wx.EVT_BUTTON, ganti)
            simpan = wx.Button(d, wx.ID_OK, T("Simpan"))
            batal = wx.Button(d, wx.ID_CANCEL, T("Batal"))
            baris = wx.BoxSizer(wx.HORIZONTAL)
            baris.Add(simpan, 0, wx.ALL, 4)
            baris.Add(batal, 0, wx.ALL, 4)
            tata.Add(baris)
            d.SetSizerAndFit(tata)
            kontrol["format"][0].SetFocus()
            # Enter pada tombol folder harus membuka folder, bukan menyimpan
            d.Bind(wx.EVT_CHAR_HOOK, lambda e: ganti(e) if (
                e.GetKeyCode() == wx.WXK_RETURN and wx.Window.FindFocus() is folder) else e.Skip())
            if d.ShowModal() != wx.ID_OK:
                return
            for kunci, (k, pilihan) in kontrol.items():
                if pilihan is None:
                    ATUR[kunci] = k.GetValue()
                else:
                    ATUR[kunci] = pilihan[k.GetSelection()]
            ATUR["folder"] = self.folder = baru[0]
        simpan_atur()
        self.mode = MODE.index(ATUR["mode"])
        _siap_pakai.clear()
        if not ATUR["login"]:
            COOKIES = None
        elif not COOKIES:
            self.masuk_akun()
        ucap(T("Pengaturan disimpan"))

    def cek_ytdlp(self, diam=False):
        def selesai(data):
            baru = data["info"]["version"]
            if versi_angka(baru) <= versi_angka(VERSI_YTDLP):
                if not diam:
                    ucap(T("yt-dlp sudah versi terbaru"))
                return
            tanya = T("yt-dlp %s tersedia, yang dipakai %s. Update sekarang?") % (baru, VERSI_YTDLP)
            if wx.MessageBox(tanya, "Update yt-dlp", wx.YES_NO, self) != wx.YES:
                return
            ucap(T("Mengunduh yt-dlp, tunggu"))
            di_latar(lambda: pasang_ytdlp(data), lambda _: wx.MessageBox(
                T("Selesai. Tutup lalu buka lagi aplikasinya."), T("Update yt-dlp"),
                wx.OK, self), self.gagal)

        di_latar(lambda: baca_pypi("yt-dlp"), selesai,
                 (lambda p: None) if diam else self.gagal)

    def saat_aktif(self, e):
        if e.GetActive():
            wx.CallLater(300, self.cek_clipboard)
        e.Skip()

    def cek_clipboard(self):
        if not self or not self.IsEnabled() or not self.IsActive() or not ATUR["clipboard"]:
            return
        data = wx.TextDataObject()
        if not wx.TheClipboard.Open():
            return
        try:
            ada = wx.TheClipboard.GetData(data)
        finally:
            wx.TheClipboard.Close()
        teks = data.GetText().strip() if ada else ""
        if teks == self.link_clipboard or not POLA_LINK.match(teks):
            return
        self.link_clipboard = teks
        if wx.MessageBox("Link YouTube terdeteksi di clipboard. Buka sekarang?\n" + teks,
                         "Link terdeteksi", wx.YES_NO, self) == wx.YES:
            self.buka_url(teks)

    def buka_url(self, url):
        if not url.startswith("http"):
            url = "https://" + url
        if "youtu.be/" in url or "/shorts/" in url or ("watch" in url and "list=" not in url):
            self.putar(url)
            return
        bagian = url.split("?")[0].rstrip("/")
        if any(x in bagian for x in ("/@", "/channel/", "/c/", "/user/")):
            if not bagian.endswith(("/videos", "/playlists", "/shorts", "/streams")):
                url = bagian + "/videos"
        self.buka_daftar(url, T("Isi link"))

    def umpan_balik(self):
        with wx.Dialog(self, title=T("Umpan balik"), size=(480, 420)) as d:
            tata = wx.BoxSizer(wx.VERTICAL)

            def tambah(label, buat, besar=0):
                tata.Add(wx.StaticText(d, label=label), 0, wx.LEFT | wx.TOP, 8)
                kontrol = buat()
                tata.Add(kontrol, besar, wx.EXPAND | wx.ALL, 8)
                return kontrol

            kategori = tambah(T("Kategori"), lambda: wx.Choice(d, choices=[T(x) for x in KATEGORI]))
            kategori.SetSelection(0)
            nama = tambah(T("Nama (boleh kosong)"), lambda: wx.TextCtrl(d))
            pesan = tambah(T("Pesan"), lambda: wx.TextCtrl(d, style=wx.TE_MULTILINE), 1)
            tata.Add(d.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL, 8)
            d.FindWindow(wx.ID_OK).SetLabel(T("Kirim lewat WhatsApp"))
            d.SetSizer(tata)
            kategori.SetFocus()
            while d.ShowModal() == wx.ID_OK:
                if not pesan.GetValue().strip():
                    wx.MessageBox(T("Pesan belum diisi."), T("Umpan balik"), wx.OK, d)
                    pesan.SetFocus()
                    continue
                teks = "Kategori: %s\nNama: %s\nVersi: %s\n\n%s" % (
                    kategori.GetStringSelection(), nama.GetValue() or "-",
                    VERSI, pesan.GetValue().strip())
                webbrowser.open("https://wa.me/%s?text=%s" % (
                    NOMOR_WA, urllib.parse.quote(teks)))
                ucap(T("Membuka WhatsApp. Tekan kirim di WhatsApp."))
                break

    def halaman_baru(self, nama, isi):
        self.tumpukan.append((self.halaman, max(self.daftar.GetSelection(), 0)))
        self.tampil({"nama": nama, "url": None, "isi": isi})

    def buka_radio(self, negara):
        self.nomor += 1
        self.negara = negara
        judul = T("Radio ") + NEGARA[negara]
        self.halaman_baru(judul, [
            {"label": T("Cari radio (nama atau kota)"), "jenis": "radio_cari"},
            {"label": T("Daftar lengkap radio"), "jenis": "radio_semua"},
            {"label": T("Pilih kota atau daerah"), "jenis": "radio_daerah"}])
        ucap(judul)

    def pilih_radio(self, jenis, daerah=None):
        kata = ""
        if jenis == "radio_cari":
            kata = self.tanya(T("Nama radio atau kota")).lower()
            if not kata:
                return
        self.nomor += 1
        nomor = self.nomor
        ucap(T("Memuat daftar radio"))

        def selesai(semua):
            if nomor != self.nomor:
                return
            if jenis == "radio_daerah":
                nama = sorted({x["daerah"] for x in semua if x["daerah"]}, key=str.lower)
                isi = [{"label": n, "jenis": "daerah"} for n in nama]
                judul = T("Pilih daerah")
            elif jenis == "daerah":
                isi = [x for x in semua if x["daerah"] == daerah]
                judul = T("Radio ") + daerah
            else:
                isi = [x for x in semua if kata in x["cari"]]
                judul = T("Daftar radio")
            if not isi:
                ucap(T("Tidak ditemukan"))
                return
            self.halaman_baru(judul, isi)
            ucap(T("%d pilihan. %s") % (len(isi), isi[0]["label"]))

        negara = self.negara
        di_latar(lambda: ambil_radio(negara), selesai, self.gagal)

    def menu_konteks(self, e):
        item = self.item()
        if not item or item["jenis"] not in ("video", "channel", "playlist", "radio", "antrean"):
            return
        url = item["url"]
        menu = wx.Menu()

        def tambah(label, aksi):
            pilihan = menu.Append(wx.ID_ANY, T(label))
            menu.Bind(wx.EVT_MENU, lambda e: wx.CallAfter(aksi), pilihan)

        if item["jenis"] == "video":
            tambah("Download sebagai audio", lambda: self.unduh(url, tetap="Audio MP3"))
            tambah("Download sebagai video", lambda: self.unduh(url, tetap="Video MP4"))
        tambah("Salin tautan", lambda: salin_tautan(url))
        i = self.daftar.GetSelection()
        if item["jenis"] == "antrean":
            tambah("Naikkan", lambda: self.geser_antrean(i, -1))
            tambah("Turunkan", lambda: self.geser_antrean(i, 1))
            tambah("Hapus dari antrean", lambda: self.geser_antrean(i, 0))
        else:
            if item["jenis"] in ("video", "radio"):
                tambah("Tambah ke antrean", lambda: tambah_antrean(item))
            tambah("Hapus dari favorit" if cari_koleksi("favorit", url) else "Tambah ke favorit",
                   lambda: ubah_favorit(item))
        if self.halaman["nama"] == T("Riwayat"):
            def bersihkan():
                KOLEKSI["riwayat"].clear()
                simpan_koleksi()
                self.halaman_koleksi("riwayat", False)
            tambah("Hapus semua riwayat", bersihkan)
        self.daftar.PopupMenu(menu)
        menu.Destroy()

    def saat_pindah(self, e):
        self.siapkan.StartOnce(300)
        h = self.halaman
        if (h["url"] and not h["habis"] and not self.memuat
                and self.daftar.GetSelection() >= len(h["isi"]) - 3):
            self.memuat = True

            def selesai(info):
                if h is not self.halaman:
                    return
                entri = list(info.get("entries") or [])
                baru = baca_hasil(saringan(entri, h.get("saring")))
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
        daftar = [i["url"] for i in self.halaman["isi"] if i["jenis"] == "video"]
        # Hasil cari YouTube Music: lanjutannya dari radio lagu, bukan dari hasil cari
        if "music.youtube.com/search" in (self.halaman.get("url") or ""):
            daftar = [url]
        self.buka_pemutar(url, daftar if url in daftar else [url])

    def pilih_kualitas(self, induk, tetap=None):
        with wx.Dialog(induk, title="Download") as d:
            tata = wx.BoxSizer(wx.VERTICAL)
            tata.Add(wx.StaticText(d, label="Format"), 0, wx.ALL, 8)
            jenis = wx.ComboBox(d, choices=list(KUALITAS), style=wx.CB_READONLY)
            tata.Add(jenis, 0, wx.EXPAND | wx.ALL, 8)
            tata.Add(wx.StaticText(d, label=T("Kualitas")), 0, wx.ALL, 8)
            mutu = wx.ComboBox(d, style=wx.CB_READONLY)
            tata.Add(mutu, 0, wx.EXPAND | wx.ALL, 8)
            tata.Add(d.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL, 8)

            def isi(e=None):
                mutu.Set(KUALITAS[jenis.GetValue()])
                mutu.SetSelection(mutu.GetCount() - 1)

            def isi_awal():
                isi()
                mutu.SetStringSelection(ATUR["mp3" if jenis.GetValue() == "Audio MP3" else "video"])

            jenis.SetStringSelection(tetap or ATUR["format"])
            jenis.Enable(not tetap)
            isi_awal()
            jenis.Bind(wx.EVT_COMBOBOX, lambda e: isi_awal())
            d.SetSizerAndFit(tata)
            (mutu if tetap else jenis).SetFocus()
            if d.ShowModal() != wx.ID_OK:
                return None
            return jenis.GetValue(), mutu.GetValue()

    def unduh(self, url, induk=None, tetap=None):
        induk = induk or self
        pilihan = self.pilih_kualitas(induk, tetap)
        if not pilihan:
            return
        jenis, mutu = pilihan
        if ATUR["tanya_folder"]:
            with wx.DirDialog(induk, T("Simpan hasil di folder"), self.folder) as d:
                if d.ShowModal() != wx.ID_OK:
                    return
                self.folder = d.GetPath()
        angka = re.sub(r"\D", "", mutu)
        opsi = {"outtmpl": os.path.join(self.folder, "%(title)s [" + mutu + "].%(ext)s"),
                "noplaylist": True, "quiet": True, "cookiesfrombrowser": COOKIES}
        if lokasi_ffmpeg():
            opsi["ffmpeg_location"] = lokasi_ffmpeg()
        if jenis == "Audio MP3":
            opsi["format"] = "bestaudio/best"
            opsi["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                       "preferredcodec": "mp3",
                                       "preferredquality": angka}]
        else:
            opsi["format"] = ("bv*[height<=%s][ext=mp4]+ba[ext=m4a]/"
                              "bv*[height<=%s]+ba/b[height<=%s]/b/bv*+ba" % (angka, angka, angka))
            opsi["merge_output_format"] = "mp4"

        ProgresDownload(induk, self, url, opsi)


class ProgresUpdate(wx.Dialog):
    def __init__(self, induk, alamat, tujuan, ukuran, sidik, selesai):
        super().__init__(induk, title=T("Mengunduh pembaruan"), size=(460, 200))
        self.induk = induk
        self.batal = False
        self.teks = wx.TextCtrl(self, style=wx.TE_READONLY)
        self.batang = wx.Gauge(self, range=100)
        tombol = wx.Button(self, wx.ID_CANCEL, T("Batal"))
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
        ucap(T("Mengunduh pembaruan. Tekan spasi untuk mendengar progres."))

        def kerja():
            diterima = 0
            persen_lama = 0
            cacah = hashlib.sha256()
            with urllib.request.urlopen(alamat, timeout=30) as r, open(tujuan, "wb") as f:
                while not self.batal:
                    potong = r.read(262144)
                    if not potong:
                        break
                    f.write(potong)
                    cacah.update(potong)
                    diterima += len(potong)
                    persen = diterima * 100 // ukuran
                    if persen != persen_lama:
                        persen_lama = persen
                        wx.CallAfter(self.perbarui, diterima, ukuran)
            if not self.batal and diterima != ukuran:
                raise IOError(T("Unduhan tidak lengkap, coba lagi."))
            if not self.batal and sidik != "sha256:" + cacah.hexdigest():
                os.remove(tujuan)
                raise IOError(T("File update rusak, coba lagi."))

        def beres(_):
            if self.batal:
                if os.path.exists(tujuan):
                    os.remove(tujuan)
                return
            self.tutup()
            ucap(T("Unduhan selesai, aplikasi akan dibuka ulang"))
            selesai()

        def gagal(pesan):
            if not self.batal:
                self.tutup()
                induk.gagal(pesan)

        di_latar(kerja, beres, gagal)

    def perbarui(self, diterima, ukuran):
        persen = min(100, diterima * 100 // ukuran)
        self.batang.SetValue(persen)
        self.teks.SetValue(T("%d persen, %d dari %d MB") % (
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
        ucap(T("Pembaruan dibatalkan"))

    def tutup(self):
        self.induk.Enable()
        self.induk.daftar.SetFocus()
        self.Destroy()


EQ_BAWAAN = [-11, 20, 20, -11, 12, 6, 4, 16, 20, -11]    # Full bass
MODE_EQ = ["mati", "bawaan", "custom"]
FOLDER_EQ = os.path.join(FOLDER_DATA, "equalizer")


def mode_eq():
    return ATUR.get("eq_mode") or ("custom" if any(ATUR.get("eq") or []) else "mati")


def nilai_eq():
    return {"mati": None, "bawaan": EQ_BAWAAN, "custom": ATUR.get("eq") or [0] * 10}[mode_eq()]


def baca_equ(berkas):
    with open(berkas, encoding="utf-8") as f:
        nilai = [max(-20, min(20, int(x))) for x in json.load(f)["nilai"]]
    if len(nilai) != 10:
        raise ValueError
    return nilai


def pasang_equalizer(player, nilai):
    if nilai is None:
        player.set_equalizer(None)
        return
    eq = vlc.libvlc_audio_equalizer_new()
    for pita, amp in enumerate(nilai):
        vlc.libvlc_audio_equalizer_set_amp_at_index(eq, float(amp), pita)
    player.set_equalizer(eq)


def atur_equalizer(induk, player):
    with wx.Dialog(induk, title="Equalizer") as d:
        tata = wx.BoxSizer(wx.VERTICAL)
        mode = wx.RadioBox(d, label="Equalizer", choices=[T("Mati"), T("Bawaan (Full Bass)"), "Custom"])
        mode.SetSelection(MODE_EQ.index(mode_eq()))
        tata.Add(mode, 0, wx.EXPAND | wx.ALL, 4)
        tata.Add(wx.StaticText(d, label="Preset"), 0, wx.ALL, 4)
        preset = wx.ComboBox(d, style=wx.CB_READONLY)
        tata.Add(preset, 0, wx.EXPAND | wx.ALL, 4)
        custom = list(ATUR.get("eq") or [0] * 10)
        daftar = []    # (nama, fungsi yang mengembalikan 10 nilai)

        def nilai_vlc(i):
            eq = vlc.libvlc_audio_equalizer_new_from_preset(i)
            return [round(vlc.libvlc_audio_equalizer_get_amp_at_index(eq, p)) for p in range(10)]

        def isi_preset():
            daftar.clear()
            if os.path.isdir(FOLDER_EQ):
                for berkas in sorted(os.listdir(FOLDER_EQ)):
                    if berkas.lower().endswith(".equ"):
                        jalur = os.path.join(FOLDER_EQ, berkas)
                        daftar.append((berkas[:-4], lambda j=jalur: baca_equ(j)))
            for i in range(vlc.libvlc_audio_equalizer_get_preset_count()):
                nama = vlc.libvlc_audio_equalizer_get_preset_name(i).decode()
                # "Full bass" memakai angka bawaan aplikasi, bukan angka VLC
                daftar.append((nama, (lambda: EQ_BAWAAN) if nama == "Full bass"
                               else (lambda i=i: nilai_vlc(i))))
            preset.Set([nama for nama, _ in daftar])

        geser = []
        for pita in range(10):
            hz = vlc.libvlc_audio_equalizer_get_band_frequency(pita)
            label = T("%d Hz, desibel") % hz
            tata.Add(wx.StaticText(d, label=label), 0, wx.LEFT, 4)
            g = wx.Slider(d, value=0, minValue=-20, maxValue=20, name=label)
            tata.Add(g, 0, wx.EXPAND | wx.ALL, 2)
            geser.append(g)

        def pilihan():
            return MODE_EQ[mode.GetSelection()]

        def terapkan(e=None):
            if player:
                jenis = pilihan()
                pasang_equalizer(player, None if jenis == "mati" else [g.GetValue() for g in geser])

        def tampilkan(e=None):
            jenis = pilihan()
            nilai = EQ_BAWAAN if jenis == "bawaan" else custom
            for g, x in zip(geser, nilai):
                g.SetValue(int(x))
                g.Enable(jenis == "custom")
            preset.Enable(jenis == "custom")
            if jenis == "bawaan":
                preset.SetStringSelection("Full bass")
            simpan.Enable(jenis == "custom")
            terapkan()

        def geser_ubah(e):
            custom[:] = [g.GetValue() for g in geser]
            terapkan()

        def muat(ambil):
            try:
                custom[:] = ambil()
            except Exception:
                wx.MessageBox(T("File equalizer tidak bisa dibaca."), T("Gagal"), wx.OK, d)
                return
            mode.SetSelection(2)
            tampilkan()

        def simpan_equ(e):
            nama = wx.GetTextFromUser(T("Nama setelan"), "Equalizer", parent=d)
            nama = re.sub(r'[\\/:*?"<>|]', "", nama).strip(" .")
            if not nama:
                return
            berkas = os.path.join(FOLDER_EQ, nama + ".equ")
            if os.path.exists(berkas) and wx.MessageBox(
                    T("Nama sudah ada. Timpa?"), "Equalizer", wx.YES_NO, d) != wx.YES:
                return
            try:
                os.makedirs(FOLDER_EQ, exist_ok=True)
                with open(berkas, "w", encoding="utf-8") as f:
                    json.dump({"nilai": custom}, f)
            except OSError as salah:
                wx.MessageBox(str(salah), T("Gagal"), wx.OK, d)
                return
            isi_preset()
            preset.SetStringSelection(nama)
            ucap(T("Setelan equalizer disimpan"))

        def buka_equ(e):
            with wx.FileDialog(d, T("Buka file .equ"), wildcard="Equalizer (*.equ)|*.equ",
                               style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as f:
                if f.ShowModal() == wx.ID_OK:
                    muat(lambda: baca_equ(f.GetPath()))

        simpan = wx.Button(d, label=T("Simpan sebagai .equ"))
        buka = wx.Button(d, label=T("Buka file .equ"))
        tata.Add(simpan, 0, wx.ALL, 4)
        tata.Add(buka, 0, wx.ALL, 4)
        simpan.Bind(wx.EVT_BUTTON, simpan_equ)
        buka.Bind(wx.EVT_BUTTON, buka_equ)
        mode.Bind(wx.EVT_RADIOBOX, tampilkan)
        preset.Bind(wx.EVT_COMBOBOX, lambda e: muat(daftar[preset.GetSelection()][1]))
        for g in geser:
            g.Bind(wx.EVT_SLIDER, geser_ubah)
        tata.Add(d.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL, 4)
        isi_preset()
        tampilkan()
        d.SetSizerAndFit(tata)
        mode.SetFocus()
        if d.ShowModal() == wx.ID_OK:
            ATUR["eq_mode"], ATUR["eq"] = pilihan(), list(custom)
            simpan_atur()
        if player:
            pasang_equalizer(player, nilai_eq())


def salin_tautan(url):
    if wx.TheClipboard.Open():
        wx.TheClipboard.SetData(wx.TextDataObject(url))
        wx.TheClipboard.Close()
        ucap(T("Tautan disalin"))
    else:
        ucap(T("Gagal menyalin, coba lagi"))


class ProgresDownload(wx.Dialog):
    def __init__(self, induk, utama, url, opsi):
        super().__init__(induk, title=T("Mengunduh"), size=(480, 200))
        self.induk = induk
        self.utama = utama
        self.batal = False
        self.tutup_sudah = False
        self.tonggak = 0
        self.berkas = ""
        self.teks = wx.TextCtrl(self, value=T("Menyiapkan download"), style=wx.TE_READONLY)
        self.batang = wx.Gauge(self, range=100)
        tombol = wx.Button(self, wx.ID_CANCEL, T("Batal"))
        tata = wx.BoxSizer(wx.VERTICAL)
        for isi in (self.teks, self.batang, tombol):
            tata.Add(isi, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(tata)
        self.Bind(wx.EVT_CHAR_HOOK, self.tombol_ditekan)
        self.Bind(wx.EVT_BUTTON, lambda e: self.batalkan(), tombol)
        self.Bind(wx.EVT_CLOSE, lambda e: self.batalkan())
        induk.Disable()
        self.Show()
        self.teks.SetFocus()
        ucap(T("Mulai download. Tekan spasi untuk mendengar progres."))

        def kait(d):
            if self.batal:
                raise yt_dlp.utils.DownloadCancelled()
            wx.CallAfter(self.perbarui, d["status"], d.get("filename", ""),
                         d.get("downloaded_bytes") or 0,
                         d.get("total_bytes") or d.get("total_bytes_estimate") or 0)

        def kerja():
            with yt_dlp.YoutubeDL(dict(opsi, progress_hooks=[kait])) as ydl:
                ydl.download([url])

        def beres(_):
            if not self.batal:
                self.tutup()
                ucap(T("Download selesai, disimpan di ") + utama.folder)

        def gagal(pesan):
            if not self.batal:
                self.tutup()
                utama.gagal(pesan)

        di_latar(kerja, beres, gagal)

    def perbarui(self, status, berkas, diterima, total):
        if self.tutup_sudah:
            return
        if berkas != self.berkas:
            self.berkas, self.tonggak = berkas, 0
        if status == "finished":
            self.teks.SetValue(T("Memproses file, tunggu"))
            return
        mb = diterima / 1048576
        if not total:
            self.teks.SetValue(T("Terunduh %.1f MB") % mb)
            return
        persen = min(100, int(diterima * 100 / total))
        self.batang.SetValue(persen)
        self.teks.SetValue(T("%d persen, terunduh %.1f dari %.1f MB") % (
            persen, mb, total / 1048576))
        if persen // 25 > self.tonggak and persen < 100:
            self.tonggak = persen // 25
            ucap(T("%d persen") % persen)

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
        ucap(T("Download dibatalkan"))

    def tutup(self):
        self.tutup_sudah = True
        self.induk.Enable()
        self.induk.SetFocus()
        if self.induk is self.utama:
            self.utama.daftar.SetFocus()
        else:
            self.induk.layar.SetFocus()
        self.Destroy()


def dialog_rekaman(induk):
    import rekam
    with wx.Dialog(induk, title=T("Simpan rekaman")) as d:
        tata = wx.BoxSizer(wx.VERTICAL)

        def pilih(label, isi, awal):
            tata.Add(wx.StaticText(d, label=T(label)), 0, wx.ALL, 4)
            k = wx.ComboBox(d, choices=[str(x) for x in isi], style=wx.CB_READONLY)
            k.SetSelection(awal)
            tata.Add(k, 0, wx.EXPAND | wx.ALL, 4)
            return k

        angka = [25, 50, 75, 100, 125, 150]
        efek = pilih("Efek suara", rekam.EFEK, 0)
        vokal = pilih("Volume vokal, persen", angka, 3)
        musik = pilih("Volume musik, persen", angka, 2)
        geser = pilih("Koreksi jeda mikrofon, milidetik", [0, 100, 150, 200, 300, 400], 2)
        tata.Add(d.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL, 4)
        d.SetSizerAndFit(tata)
        efek.SetFocus()
        if d.ShowModal() != wx.ID_OK:
            return None
        return (efek.GetValue(), int(vokal.GetValue()), int(musik.GetValue()),
                int(geser.GetValue()))


class Pemutar(wx.Frame):
    def __init__(self, induk, url, daftar):
        super().__init__(None, title=T("Jendela pemutar"), size=(900, 560))
        self.induk = induk
        self.url = url
        self.daftar_video = daftar
        self.volume = ATUR["volume"]
        self.tutup_sudah = False
        self.siap = False
        self.perekam = None
        self.vokal_dikurangi = False
        self.spatial_audio = False
        self.kecepatan = 1.0
        self.instance = vlc.Instance("--network-caching=150")
        self.player = self.instance.media_player_new()
        self.layar = wx.Panel(self, style=wx.WANTS_CHARS)
        self.layar.SetBackgroundColour(wx.BLACK)
        self.Bind(wx.EVT_CHAR_HOOK, self.tombol)
        self.Bind(wx.EVT_CLOSE, self.tutup)
        self.pantau = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.cek_selesai, self.pantau)
        self.Show()
        self.layar.SetFocus()
        self.player.set_hwnd(self.layar.GetHandle())
        self.muat(url)
        self.pantau.Start(500)

    def muat(self, url):
        self.simpan_posisi()
        self.url = url
        self.siap = False
        self.diminta = time.time()
        self.laporan = T("Video belum mulai.")
        self.player.stop()
        if url in RADIO:
            self.mulai({"url": url, "title": RADIO[url]})
            return
        ucap(T("Memuat video"))

        def selesai(info):
            if not self.tutup_sudah and url == self.url:
                self.mulai(info)

        def gagal(pesan):
            if not self.tutup_sudah and url == self.url:
                self.gagal(pesan)

        di_latar(lambda: ambil_video(url), selesai, gagal)

    def mulai(self, info):
        self.SetTitle(info.get("title", T("Jendela pemutar")))
        self.info = info
        self.player.set_media(buat_media(self.instance, info))
        self.player.play()
        self.player.set_rate(1.0 if self.url in RADIO else self.kecepatan)
        pasang_equalizer(self.player, nilai_eq())
        self.siap = True
        ambil, jalur = info.get("_ukur", (0, "tidak diketahui"))
        self.ukur_putar(url=self.url, mulai=time.time(), ambil=ambil,
                        tunggu=time.time() - self.diminta, jalur=jalur)
        ucap(T("Memutar ") + info.get("title", ""))
        if self.url not in RADIO:
            self.catat_riwayat()
        # Volume baru bisa diatur setelah audio VLC benar-benar aktif
        for jeda in (500, 1500, 3000):
            wx.CallLater(jeda, self.pastikan_suara)
        # Siapkan video berikutnya supaya pindahnya cepat
        i = self.daftar_video.index(self.url) + 1
        if i < len(self.daftar_video):
            lanjut = self.daftar_video[i]
            di_latar(lambda: ambil_video(lanjut), lambda _: None, lambda _: None)
        if lagu(self.url) and len(self.daftar_video) - i < 3:
            self.isi_radio(self.url)

    def isi_radio(self, url):
        daftar = self.daftar_video

        def selesai(hasil):
            if self.tutup_sudah or daftar is not self.daftar_video:
                return
            baru = [u for u in hasil if u not in daftar]
            daftar.extend(baru)
            if baru and url == self.url:
                lanjut = daftar[daftar.index(url) + 1]
                di_latar(lambda: ambil_video(lanjut), lambda _: None, lambda _: None)

        di_latar(lambda: ambil_radio_musik(url), selesai, lambda _: None)

    def catat_riwayat(self):
        lama = cari_koleksi("riwayat", self.url)
        posisi = lama.get("posisi", 0) if lama else 0
        if lama:
            KOLEKSI["riwayat"].remove(lama)
        KOLEKSI["riwayat"].insert(0, {"label": self.info.get("title", self.url), "url": self.url,
                                      "jenis": "video", "posisi": posisi})
        del KOLEKSI["riwayat"][100:]
        simpan_koleksi()
        if posisi:
            wx.CallLater(1500, self.lanjutkan, self.url, posisi)

    def lanjutkan(self, url, posisi):
        if not self.tutup_sudah and url == self.url and not self.perekam:
            self.player.set_time(posisi)
            ucap(T("Melanjutkan dari menit %d") % (posisi // 60000))

    def simpan_posisi(self):
        item = cari_koleksi("riwayat", self.url)
        if not item or not self.siap or self.perekam:
            return
        t, panjang = self.player.get_time(), self.player.get_length()
        item["posisi"] = t if 60000 < t < panjang - 30000 else 0
        simpan_koleksi()

    def putar_antrean(self):
        item = ANTREAN.pop(0)
        if item["url"] not in self.daftar_video:
            self.daftar_video.insert(self.daftar_video.index(self.url) + 1, item["url"])
        self.muat(item["url"])
        if self.induk.halaman["nama"] == T("Lihat antrean"):
            self.induk.halaman["isi"] = list(ANTREAN)
            self.induk.daftar.Set([x["label"] for x in ANTREAN])

    def ukur_putar(self, url, mulai, ambil, tunggu, jalur):
        if self.tutup_sudah or url != self.url:
            return
        if self.player.get_time() <= 0 and time.time() - mulai < 60:
            wx.CallLater(100, self.ukur_putar, url, mulai, ambil, tunggu, jalur)
            return
        self.laporan = ("Ambil alamat %.1f detik. Menunggu alamat %.1f detik. "
                        "VLC mulai %.1f detik. Jalur %s" % (
                            ambil, tunggu, time.time() - mulai, jalur))

    def mulai_rekam(self):
        if self.url in RADIO or not self.siap:
            ucap(T("Rekaman tidak tersedia sekarang"))
            return
        if wx.MessageBox(T("Pakai headset supaya musik tidak ikut terekam. Lagu diulang dari awal. "
                           "Tekan C lagi untuk selesai. Mulai?"),
                         T("Rekam karaoke"), wx.YES_NO, self) != wx.YES:
            return
        # Rekaman harus pada kecepatan normal supaya suara dan musik sinkron
        self.kecepatan = 1.0
        self.player.stop()
        self.player.play()
        self.player.set_rate(1.0)
        self.tunggu_rekam(self.url, time.time())

    def tunggu_rekam(self, url, sejak):
        if self.tutup_sudah or url != self.url:
            return
        if self.player.get_time() <= 0:
            if time.time() - sejak < 30:
                wx.CallLater(50, self.tunggu_rekam, url, sejak)
            return
        try:
            import rekam
            self.mulai_ms = self.player.get_time()
            self.perekam = rekam.Perekam()
        except Exception as e:
            self.induk.gagal(str(e))
            return
        self.pastikan_suara()

    def selesai_rekam(self):
        suara = self.perekam.berhenti()
        self.perekam = None
        self.siap = False
        self.player.stop()
        pilihan = dialog_rekaman(self)
        if not pilihan:
            ucap(T("Rekaman dibuang"))
            return
        with wx.FileDialog(self, T("Simpan rekaman"), self.induk.folder, "karaoke.mp3",
                           "MP3 (*.mp3)|*.mp3",
                           wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as d:
            if d.ShowModal() != wx.ID_OK:
                ucap(T("Rekaman dibuang"))
                return
            tujuan = d.GetPath()
        import rekam
        args = (self.url, suara, self.mulai_ms) + pilihan + (tujuan, lokasi_ffmpeg(), COOKIES)
        ucap(T("Memproses rekaman, tunggu"))
        utama = self.induk
        di_latar(lambda: rekam.gabung(*args),
                 lambda _: wx.MessageBox(T("Rekaman tersimpan: ") + tujuan, T("Rekam karaoke")),
                 utama.gagal)

    def cek_selesai(self, e):
        if not self.siap or self.player.get_state() not in (vlc.State.Ended, vlc.State.Error):
            return
        self.siap = False
        riwayat = cari_koleksi("riwayat", self.url)
        if riwayat and self.player.get_state() == vlc.State.Ended:
            riwayat["posisi"] = 0
            simpan_koleksi()
        if self.perekam:
            self.selesai_rekam()
            return
        if ANTREAN:
            self.putar_antrean()
            return
        mode = MODE[self.induk.mode]
        i = self.daftar_video.index(self.url)
        if mode == "Ulang 1 lagu":
            self.muat(self.url)
        elif mode == "Acak" and len(self.daftar_video) > 1:
            self.muat(random.choice([u for u in self.daftar_video if u != self.url]))
        elif (mode == "Putar otomatis" or lagu(self.url)) and i + 1 < len(self.daftar_video):
            self.muat(self.daftar_video[i + 1])
        else:
            ucap(T("Siaran terputus") if self.url in RADIO else T("Video selesai"))

    def bangun_ulang_audio(self, posisi):
        # Bangun ulang VLC agar filter vokal dan binaural bisa digabung.
        self.player.stop()
        self.player.release()
        opsi = ["--network-caching=150"]
        filter_audio = []
        if self.vokal_dikurangi:
            filter_audio.append("karaoke")
        if self.spatial_audio:
            filter_audio.append("headphone")
        if filter_audio:
            opsi.append("--audio-filter=" + ",".join(filter_audio))
        self.instance = vlc.Instance(*opsi)
        self.player = self.instance.media_player_new()
        self.player.set_hwnd(self.layar.GetHandle())
        self.player.set_media(buat_media(self.instance, self.info))
        self.player.play()
        self.player.set_rate(1.0 if self.url in RADIO else self.kecepatan)
        pasang_equalizer(self.player, nilai_eq())
        wx.CallLater(800, self.player.set_time, max(0, posisi))
        wx.CallLater(800, self.pastikan_suara)

    def ganti_vokal(self):
        if not self.player.get_media():
            return
        posisi = self.player.get_time()
        self.vokal_dikurangi = not self.vokal_dikurangi
        self.bangun_ulang_audio(posisi)
        ucap(T("Vokal dikurangi") if self.vokal_dikurangi else T("Vokal normal"))

    def ganti_8d(self):
        if not self.player.get_media():
            ucap(T("Video belum mulai."))
            return
        posisi = self.player.get_time()
        self.spatial_audio = not self.spatial_audio
        self.bangun_ulang_audio(posisi)
        ucap("Efek 8D binaural aktif" if self.spatial_audio else "Efek 8D binaural nonaktif")

    def pastikan_suara(self):
        if not self.tutup_sudah:
            self.player.audio_set_mute(False)
            self.player.audio_set_volume(self.volume)

    def gagal(self, pesan):
        self.Close()
        self.induk.gagal(pesan)

    def tombol(self, e):
        k = e.GetKeyCode()
        if self.perekam:
            # Selama merekam hanya C, Escape, dan volume, supaya musik tetap sinkron
            if k == ord("C"):
                self.selesai_rekam()
                return
            if k == wx.WXK_ESCAPE:
                if wx.MessageBox(T("Buang rekaman ini?"), T("Rekam karaoke"),
                                 wx.YES_NO, self) == wx.YES and self.perekam:
                    self.perekam.berhenti()
                    self.perekam = None
                    self.Close()
                return
            if k not in (wx.WXK_UP, wx.WXK_DOWN):
                return
        if k == ord("C") and not e.ControlDown():
            self.mulai_rekam()
        elif k == wx.WXK_ESCAPE:
            self.Close()
        elif self.url in RADIO and (k in (wx.WXK_LEFT, wx.WXK_RIGHT)
                                    or k in (ord("D"), ord("S"))):
            ucap(T("Tidak tersedia untuk radio"))
        elif k in (ord("D"), ord("S")) and not e.ControlDown() and not e.AltDown():
            langkah = 0.25 if k == ord("D") else -0.25
            self.kecepatan = min(2.0, max(0.25, self.kecepatan + langkah))
            self.player.set_rate(self.kecepatan)
            ucap(T("Kecepatan %g kali") % self.kecepatan)
        elif k in (wx.WXK_LEFT, wx.WXK_RIGHT):
            detik = ATUR["lompat"] * (2 if e.ShiftDown() else 1)
            if k == wx.WXK_LEFT:
                detik = -detik
            self.player.set_time(max(0, self.player.get_time() + detik * 1000))
            ucap(T("%s %d detik") % (T("Maju") if detik > 0 else T("Mundur"), abs(detik)))
        elif k in (wx.WXK_UP, wx.WXK_DOWN):
            self.volume = min(100, max(0, self.volume + (1 if k == wx.WXK_UP else -1) * ATUR["langkah_volume"]))
            self.player.audio_set_volume(self.volume)
            ucap(T("Volume %d persen") % self.volume)
        elif k == wx.WXK_SPACE:
            if self.player.get_state() in (vlc.State.Ended, vlc.State.Stopped, vlc.State.Error):
                if self.player.get_media():
                    ucap(T("Memutar ulang"))
                    self.player.stop()
                    self.player.play()
                    self.siap = True
                    wx.CallLater(500, self.pastikan_suara)
            else:
                self.player.pause()
        elif k == wx.WXK_BACK:
            self.induk.Raise()
            self.induk.daftar.SetFocus()
        elif k == wx.WXK_F1:
            ucap(". ".join(T(x) for x in PINTASAN[3:]))
        elif k == ord("N"):
            if ANTREAN:
                self.putar_antrean()
            elif lagu(self.url) and self.daftar_video.index(self.url) + 1 < len(self.daftar_video):
                self.muat(self.daftar_video[self.daftar_video.index(self.url) + 1])
            else:
                ucap(T("Antrean kosong"))
        elif k == ord("F") and not e.ControlDown():
            ubah_favorit({"url": self.url, "label": RADIO.get(self.url) or self.GetTitle(),
                          "jenis": "radio" if self.url in RADIO else "video"})
        elif k == ord("E"):
            atur_equalizer(self, self.player)
        elif k == ord("V"):
            self.ganti_vokal()
        elif k == ord("8") and not e.ControlDown() and not e.AltDown():
            self.ganti_8d()
        elif k == ord("K"):
            salin_tautan(self.url)
        elif k == ord("I"):
            ucap(self.laporan)
            if wx.TheClipboard.Open():
                wx.TheClipboard.SetData(wx.TextDataObject(self.laporan))
                wx.TheClipboard.Close()
        elif k == ord("R") and not e.ControlDown():
            self.induk.mode = (self.induk.mode + 1) % len(MODE)
            ucap(T(T("Mode ")) + T(MODE[self.induk.mode]))
        elif k == ord("D") and e.ControlDown():
            self.induk.unduh(self.url, self)
        else:
            e.Skip()

    def tutup(self, e):
        self.simpan_posisi()
        self.tutup_sudah = True
        if self.perekam:
            self.perekam.berhenti()
            self.perekam = None
        self.pantau.Stop()
        self.player.stop()
        self.induk.pemutar = None
        self.induk.Raise()
        self.induk.daftar.SetFocus()
        if self.induk.halaman["nama"] == T("Lihat antrean"):
            self.induk.halaman_koleksi("lihat_antrean", False)
        self.Destroy()


if __name__ == "__main__":
    app = wx.App()
    Utama()
    app.MainLoop()
