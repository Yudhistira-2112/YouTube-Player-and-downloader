@echo off
title Build Pemutar YouTube
cd /d "%~dp0"

set "VLC=%ProgramFiles%\VideoLAN\VLC"
if not exist "%VLC%\libvlc.dll" (
    echo VLC 64-bit belum ada, mencoba memasang...
    winget install -e --id VideoLAN.VLC --architecture x64
)
if not exist "%VLC%\libvlc.dll" (
    echo Pasang VLC 64-bit dari videolan.org lalu jalankan lagi file ini.
    goto gagal
)

echo Memasang kebutuhan...
python -m pip install --upgrade pip
python -m pip install --upgrade "yt-dlp[default]" python-vlc pyinstaller wxPython accessible_output2 numpy sounddevice
if errorlevel 1 goto gagal

if not exist ffbin\ffmpeg.exe (
    echo Mengunduh ffmpeg...
    powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-lgpl-shared.zip' -OutFile ffmpeg.zip; Expand-Archive ffmpeg.zip ffmpeg_tmp -Force; New-Item ffbin -ItemType Directory -Force; Get-ChildItem ffmpeg_tmp -Recurse -Include ffmpeg.exe,ffprobe.exe,*.dll | Copy-Item -Destination ffbin"
    if exist ffmpeg_tmp rmdir /S /Q ffmpeg_tmp
    if exist ffmpeg.zip del /Q ffmpeg.zip
)
if not exist ffbin\ffmpeg.exe goto gagal
if not exist ffbin\ffprobe.exe goto gagal

if not exist deno.exe (
    echo Mengunduh deno...
    powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest 'https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip' -OutFile deno.zip; Expand-Archive deno.zip . -Force"
    if exist deno.zip del /Q deno.zip
)
if not exist deno.exe goto gagal

echo Memilih komponen VLC...
if exist vlcplugins rmdir /S /Q vlcplugins
robocopy "%VLC%\plugins" vlcplugins /E /XD gui lua visualization control services_discovery stream_out mux access_output video_splitter /XF plugins.dat >nul
if errorlevel 8 goto gagal

echo Membuat helper updater...
if exist helper_dist rmdir /S /Q helper_dist
if exist helper_build rmdir /S /Q helper_build
if exist helper_spec rmdir /S /Q helper_spec
python -m PyInstaller --noconfirm --onefile --noconsole --name UpdateHelper --distpath helper_dist --workpath helper_build --specpath helper_spec update_helper.py
if errorlevel 1 goto gagal
if not exist helper_dist\UpdateHelper.exe goto gagal

echo Membuat file exe utama...
python -m PyInstaller --noconfirm --onefile --noconsole --name PemutarYouTube --add-binary "helper_dist\UpdateHelper.exe;." --add-binary "ffbin\*;." --add-binary "deno.exe;." --hidden-import=_overlapped --hidden-import=asyncio.windows_events --hidden-import=asyncio.windows_utils --collect-all yt_dlp_ejs --collect-all accessible_output2 --collect-all _sounddevice_data --add-binary "%VLC%\libvlc.dll;vlc" --add-binary "%VLC%\libvlccore.dll;vlc" --add-data "vlcplugins;vlc\plugins" player.py
if errorlevel 1 goto gagal
if not exist dist\PemutarYouTube.exe goto gagal

copy /Y dist\PemutarYouTube.exe PemutarYouTube.exe >nul
rmdir /S /Q build
rmdir /S /Q dist
rmdir /S /Q helper_dist
rmdir /S /Q helper_build
rmdir /S /Q helper_spec
del /Q PemutarYouTube.spec
echo Selesai. PemutarYouTube.exe ada di folder ini.
pause
exit /b 0

:gagal
echo Build gagal. Cek pesan error di atas.
pause
exit /b 1
