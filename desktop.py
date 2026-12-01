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


def unblock_windows_files():
    """Remove Windows' "downloaded from the internet" mark from the app's own files.

    Explorer tags files extracted from a downloaded zip, and .NET then refuses to load
    the DLL that draws the app window (pythonnet's Python.Runtime.dll). Removing the
    tag (the Zone.Identifier stream, same as "Unblock" in Properties) fixes it.
    """
    if not (app.IS_WIN and app.FROZEN):
        return 0
    removed = 0
    for p in app.BUNDLE_DIR.rglob("*"):
        if p.suffix.lower() in (".dll", ".pyd", ".exe"):
            try:
                os.remove(str(p) + ":Zone.Identifier")
                removed += 1
            except OSError:
                pass
    exe = Path(sys.executable)
    try:
        os.remove(str(exe) + ":Zone.Identifier")
        removed += 1
    except OSError:
        pass
    if removed:
        print(f"Unblocked {removed} downloaded files")
    return removed


def open_in_browser_forever(url, reason=""):
    """Fallback when the app window can't open: use the default browser instead."""
    import webbrowser
    if reason:
        print(f"App window unavailable ({reason}); opening in the browser instead")
    webbrowser.open(url)
    while True:
        time.sleep(3600)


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

    def window_toolkit():
        if app.IS_WIN:
            dll = next(app.BUNDLE_DIR.rglob("Python.Runtime.dll"))
            with open(str(dll) + ":Zone.Identifier", "w") as f:   # pretend it was downloaded
                f.write("[ZoneTransfer]\nZoneId=3\n")
            unblock_windows_files()
            import clr  # noqa: F401  (pythonnet: what the Windows app window needs)
            return "pythonnet loads after unblocking"
        import webview  # noqa: F401
        return "pywebview imports"

    check("window_toolkit", window_toolkit)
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
    unblock_windows_files()
    versions = setup_tools()
    if "--selftest" in sys.argv:
        sys.exit(selftest())

    url = app.start_server()
    print(f"Serving at {url}")
    if app.FROZEN:
        updater.check_in_background(app.DATA_DIR / "updates", versions.get("yt-dlp"))

    if "--browser" in sys.argv:
        open_in_browser_forever(url)

    try:
        import webview
        window = webview.create_window(
            "Impact Clip Finder", url,
            width=1440, height=900, min_size=(1024, 680),
            background_color="#000000", text_select=True,
        )
        app.WINDOW = window
        webview.start()
    except Exception as e:
        # Never leave the user with a crash: the app still works in their browser
        traceback.print_exc()
        app.WINDOW = None
        open_in_browser_forever(url, repr(e))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise
