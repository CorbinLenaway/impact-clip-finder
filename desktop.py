"""
Impact Clip Finder — desktop app entry point.

Starts the app's engine (app.py) on a local port and shows it in its own window.
This is what the packaged Windows/Mac apps run. Extra flags:
  --selftest [report.json]   check that everything bundled works, write a report, exit
  --browser                  open in the default browser instead of an app window
"""

import json
import os
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path

import app
import updater


def setup_logging():
    """The packaged app has no Terminal window, so send all output to a log file."""
    if not app.FROZEN:
        return
    app.DATA_DIR.mkdir(parents=True, exist_ok=True)
    log = app.DATA_DIR / "clip-finder.log"
    try:
        if log.exists() and log.stat().st_size > 5_000_000:
            log.replace(log.with_suffix(".old.log"))
    except OSError:
        pass
    f = open(log, "a", buffering=1, encoding="utf-8", errors="replace")
    sys.stdout = sys.stderr = f
    print(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} Impact Clip Finder {app.APP_VERSION} =====")


def setup_tools():
    """Put the bundled ffmpeg and Deno on PATH and load the newest yt-dlp."""
    if not app.FROZEN:
        return {}
    os.environ["PATH"] = str(app.BUNDLE_DIR / "bin") + os.pathsep + os.environ.get("PATH", "")
    return updater.activate(app.BUNDLE_DIR / "wheels", app.DATA_DIR / "updates")


def selftest():
    out = Path(sys.argv[sys.argv.index("--selftest") + 1]) if len(sys.argv) > sys.argv.index("--selftest") + 1 \
        else app.DATA_DIR / "selftest.json"
    report, ok = {}, True

    def check(name, fn):
        nonlocal ok
        try:
            report[name] = fn()
        except Exception as e:
            ok = False
            report[name] = f"FAILED: {e!r}"

    def ytdlp():
        import yt_dlp
        import yt_dlp.version
        return f"{yt_dlp.version.__version__} ({Path(yt_dlp.__file__).parent})"

    def ejs():
        import yt_dlp_ejs
        return str(Path(yt_dlp_ejs.__file__).parent)

    def run(exe, *args):
        flags = 0x08000000 if app.IS_WIN else 0  # CREATE_NO_WINDOW
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=60, creationflags=flags)
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-300:])
        return (r.stdout or r.stderr).splitlines()[0]

    def ffmpeg():
        d = app.ffmpeg_dir()
        if not d:
            raise RuntimeError("not found")
        return run(str(Path(d) / ("ffmpeg.exe" if app.IS_WIN else "ffmpeg")), "-version")

    def deno():
        import shutil
        exe = shutil.which("deno")
        if not exe:
            raise RuntimeError("not on PATH")
        return run(exe, "--version")

    def server():
        url = app.start_server()
        html = urllib.request.urlopen(url + "/", timeout=10).read()
        if b"Clip Finder" not in html:
            raise RuntimeError("page didn't load")
        about = json.loads(urllib.request.urlopen(url + "/api/about", timeout=10).read())
        return about

    def matcher():
        words = [{"w": w, "t": i} for i, w in enumerate("and here comes in fact sim sport into turn one".split())]
        hits = app.find_hits(words, "impact simsport", 0.8)
        if not hits:
            raise RuntimeError("fuzzy match failed")
        return f"{len(hits)} hit"

    check("yt_dlp", ytdlp)
    check("yt_dlp_ejs", ejs)
    check("ffmpeg", ffmpeg)
    check("deno", deno)
    check("matcher", matcher)
    check("server", server)
    report["ok"] = ok
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0 if ok else 1


def main():
    setup_logging()
    versions = setup_tools()
    if "--selftest" in sys.argv:
        sys.exit(selftest())

    url = app.start_server()
    print(f"Serving at {url}")
    if app.FROZEN:
        updater.check_in_background(app.DATA_DIR / "updates", versions.get("yt-dlp"))

    if "--browser" in sys.argv:
        import webbrowser
        webbrowser.open(url)
        while True:
            time.sleep(3600)

    try:
        import webview
    except Exception:
        traceback.print_exc()
        import webbrowser
        webbrowser.open(url)
        while True:
            time.sleep(3600)

    window = webview.create_window(
        "Impact Clip Finder", url,
        width=1440, height=900, min_size=(1024, 680),
        background_color="#000000", text_select=True,
    )
    app.WINDOW = window
    webview.start()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise
