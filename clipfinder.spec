# PyInstaller build recipe for the packaged Impact Clip Finder app.
# Built automatically by .github/workflows/build.yml on Windows and macOS.
#
# yt-dlp is analysed (so its dependencies and the Python modules it uses get bundled),
# then removed from the compiled bundle: the app loads it from a wheel file instead,
# which lets updater.py swap in newer yt-dlp versions without a new app release.

import os
import shutil
import sys

import imageio_ffmpeg

APP_NAME = "Impact Clip Finder"
IS_WIN = sys.platform.startswith("win")

a = Analysis(
    ["desktop.py"],
    pathex=["."],
    datas=[("static", "static"), ("wheels", "wheels")],
    hiddenimports=["yt_dlp", "yt_dlp_ejs", "certifi", "webview"],
    excludes=["tkinter"],
    noarchive=False,
)

# Drop the bundled copy of yt-dlp; the wheel in wheels/ (or a downloaded update) is used instead.
DROP = ("yt_dlp", "yt_dlp_ejs")
a.pure = [m for m in a.pure if not (m[0] in DROP or m[0].startswith(tuple(d + "." for d in DROP)))]
a.datas = [d for d in a.datas if not d[0].replace("\\", "/").startswith(tuple(d2 + "/" for d2 in DROP))]

# Bundle ffmpeg (clip cutting) and Deno (yt-dlp's YouTube helper) under bin/
ffmpeg_src = imageio_ffmpeg.get_ffmpeg_exe()
deno_src = shutil.which("deno")
if not deno_src:
    raise SystemExit("deno not found on PATH; pip install deno")
a.binaries += [
    (os.path.join("bin", "ffmpeg.exe" if IS_WIN else "ffmpeg"), ffmpeg_src, "BINARY"),
    (os.path.join("bin", "deno.exe" if IS_WIN else "deno"), deno_src, "BINARY"),
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
    upx=False,
    icon="assets/icon.ico" if IS_WIN else "assets/icon.icns",
)

coll = COLLECT(exe, a.binaries, a.datas, upx=False, name=APP_NAME)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=APP_NAME + ".app",
        bundle_identifier="com.impactsimsport.clipfinder",
        icon="assets/icon.icns",
        info_plist={
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": os.environ.get("APP_VERSION", "1.0.0"),
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
        },
    )
