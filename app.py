#!/usr/bin/env python3
"""
Impact SimSport — Broadcast Clip Finder

The app's engine: a small local web server (http://127.0.0.1:8765) plus the page in static/.
Run from source with start.command, or packaged via desktop.py.
1. Paste a YouTube broadcast link and keywords.
2. It reads the broadcast's captions and finds every mention (fuzzy, so
   "impact sim sport" / "in fact simsport" still match).
3. Review the hits, adjust start/end, and download the clips as MP4s.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

FROZEN = getattr(sys, "frozen", False)          # True inside the packaged app
APP_DIR = Path(__file__).resolve().parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
STATIC_DIR = BUNDLE_DIR / "static"
IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"


def _data_dir():
    """Where settings, caption cache, logs and updates live."""
    if not FROZEN:
        return APP_DIR
    if IS_WIN:
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif IS_MAC:
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "Impact Clip Finder"


DATA_DIR = _data_dir()
CACHE_DIR = DATA_DIR / "cache"
SETTINGS_FILE = DATA_DIR / "settings.json"
OUTPUT_ROOT = Path.home() / ("Videos" if IS_WIN else "Movies") / "Impact Clips"
DEFAULT_PORT = 8765
APP_VERSION = "1.0.0"

CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Set by desktop.py when the app runs in its own window (gives us a native folder picker)
WINDOW = None


def load_settings():
    s = {"destination": str(OUTPUT_ROOT), "subfolder": True}
    try:
        s.update(json.loads(SETTINGS_FILE.read_text()))
    except Exception:
        pass
    return s


def save_settings(updates):
    s = load_settings()
    if "destination" in updates and updates["destination"]:
        s["destination"] = str(Path(updates["destination"]).expanduser())
    if "subfolder" in updates:
        s["subfolder"] = bool(updates["subfolder"])
    SETTINGS_FILE.write_text(json.dumps(s, indent=2))
    return s


def choose_folder_dialog(start):
    """Show the system folder picker. Returns a path, or None if cancelled."""
    start = start if Path(start).is_dir() else str(Path.home())
    if WINDOW is not None:
        import webview
        picked = WINDOW.create_file_dialog(webview.FOLDER_DIALOG, directory=start)
        if not picked:
            return None
        return str(picked[0] if isinstance(picked, (list, tuple)) else picked)
    if IS_MAC:
        safe = start.replace("\\", "\\\\").replace('"', '\\"')
        script = (
            'tell me to activate\n'
            f'set f to choose folder with prompt "Choose where to save clips" '
            f'default location (POSIX file "{safe}")\n'
            'return POSIX path of f'
        )
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        path = r.stdout.strip()
        if r.returncode != 0 or not path:
            return None  # cancelled
        return path.rstrip("/") or "/"
    try:  # Windows / Linux running from source
        import tkinter
        from tkinter import filedialog
        root = tkinter.Tk(); root.withdraw(); root.attributes("-topmost", True)
        path = filedialog.askdirectory(initialdir=start, title="Choose where to save clips")
        root.destroy()
        return path or None
    except Exception:
        return None


def open_in_file_manager(path):
    path = str(path)
    if IS_WIN:
        os.startfile(path)
    elif IS_MAC:
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])

JOBS = {}
JOBS_LOCK = threading.Lock()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def hms(seconds, sep=":"):
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if sep == "file":
        return f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s"
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def video_id_from_url(url):
    url = url.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        return url
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if host.endswith("youtu.be"):
        return p.path.strip("/").split("/")[0][:11] or None
    if "youtube" in host:
        q = parse_qs(p.query)
        if "v" in q:
            return q["v"][0][:11]
        m = re.search(r"/(?:live|shorts|embed|v)/([A-Za-z0-9_-]{11})", p.path)
        if m:
            return m.group(1)
    return None


def norm(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def safe_filename(text, limit=80):
    text = re.sub(r'[\\/:*?"<>|%\n\r\t]', " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].strip() or "clip"


def ffmpeg_dir():
    """Folder containing an `ffmpeg` binary: bundled in the app, Homebrew, or imageio-ffmpeg."""
    exe_name = "ffmpeg.exe" if IS_WIN else "ffmpeg"
    bundled = BUNDLE_DIR / "bin" / exe_name
    if FROZEN and bundled.exists():
        return str(bundled.parent)
    found = shutil.which("ffmpeg")
    if found:
        return str(Path(found).parent)
    local = DATA_DIR / "bin" / exe_name
    if local.exists():
        return str(local.parent)
    try:
        import imageio_ffmpeg
        exe = Path(imageio_ffmpeg.get_ffmpeg_exe())
        local.parent.mkdir(parents=True, exist_ok=True)
        try:
            if IS_WIN:
                raise OSError
            local.symlink_to(exe)
        except OSError:
            shutil.copy2(exe, local)
            local.chmod(0o755)
        return str(local.parent)
    except Exception:
        return None


# --------------------------------------------------------------------------
# Captions
# --------------------------------------------------------------------------

def parse_json3(data):
    """Turn YouTube json3 captions into a word list: [{'w': text, 't': seconds}]."""
    words = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs:
            continue
        start = ev.get("tStartMs", 0)
        dur = ev.get("dDurationMs", 0) or 0
        pieces = []
        for seg in segs:
            txt = seg.get("utf8", "")
            if not txt or txt == "\n":
                continue
            pieces.append((txt, seg.get("tOffsetMs")))
        if not pieces:
            continue
        has_offsets = any(off is not None for _, off in pieces[1:]) or len(pieces) == 1
        if has_offsets:
            for txt, off in pieces:
                t = (start + (off or 0)) / 1000.0
                for w in txt.split():
                    words.append({"w": w, "t": t})
        else:
            # One long line with no per-word timing: spread words across the event.
            line_words = " ".join(p for p, _ in pieces).split()
            n = max(1, len(line_words))
            for i, w in enumerate(line_words):
                words.append({"w": w, "t": (start + dur * i / n) / 1000.0})
    # Drop bracketed non-speech tags like [Music] / [Applause]
    cleaned = []
    for w in words:
        if re.fullmatch(r"\[[^\]]*\]", w["w"]):
            continue
        w["w"] = re.sub(r"\[[^\]]*\]", "", w["w"]).strip()
        if w["w"]:
            cleaned.append(w)
    return cleaned


def pick_caption_track(info):
    """Prefer human captions, then original-language auto captions."""
    lang_order = ["en", "en-US", "en-GB", "en-orig"]
    for source_key, label in (("subtitles", "manual"), ("automatic_captions", "auto")):
        tracks = info.get(source_key) or {}
        keys = [k for k in lang_order if k in tracks]
        if source_key == "automatic_captions":
            # "-orig" is the untranslated speech-recognition track
            keys = sorted(keys, key=lambda k: 0 if k.endswith("-orig") else 1)
            if not keys:
                keys = [k for k in tracks if k.endswith("-orig")]
        for k in keys:
            for fmt in tracks[k]:
                if fmt.get("ext") == "json3":
                    return fmt["url"], label, k
    return None, None, None


def load_video(url):
    vid = video_id_from_url(url)
    if not vid:
        raise ValueError("That doesn't look like a YouTube link.")
    cache_file = CACHE_DIR / f"{vid}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text())

    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
        if info.get("is_live"):
            raise ValueError("This stream is still live. Try again once it has finished and YouTube has processed it.")
        cap_url, source, lang = pick_caption_track(info)
        if not cap_url:
            raise ValueError(
                "YouTube has no captions for this video yet. Very long streams sometimes never get "
                "auto-captions; audio transcription (planned for a later version) would cover those."
            )
        raw = ydl.urlopen(cap_url).read().decode("utf-8")
    words = parse_json3(json.loads(raw))
    if not words:
        raise ValueError("The captions for this video came back empty.")
    video = {
        "id": vid,
        "title": info.get("title") or vid,
        "channel": info.get("channel") or info.get("uploader") or "",
        "duration": info.get("duration") or (words[-1]["t"] + 5),
        "url": f"https://www.youtube.com/watch?v={vid}",
        "caption_source": source,
        "caption_lang": lang,
        "words": words,
    }
    cache_file.write_text(json.dumps(video))
    return video


# --------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------

def find_hits(words, keyword, threshold):
    kw_tokens = [norm(t) for t in keyword.split() if norm(t)]
    if not kw_tokens:
        return []
    target = "".join(kw_tokens)
    n = len(kw_tokens)
    tokens = [norm(w["w"]) for w in words]
    sm = SequenceMatcher(None, autojunk=False)
    sm.set_seq2(target)
    slack = max(2, int(len(target) * 0.35))

    candidates = []
    for i in range(len(tokens)):
        if not tokens[i]:
            continue
        best = None
        for L in range(max(1, n - 1), n + 2):
            if i + L > len(tokens):
                break
            cand = "".join(tokens[i:i + L])
            if abs(len(cand) - len(target)) > slack:
                continue
            sm.set_seq1(cand)
            if sm.real_quick_ratio() < threshold or sm.quick_ratio() < threshold:
                continue
            r = sm.ratio()
            if r >= threshold and (best is None or r > best[2]):
                best = (i, i + L, r)
        if best:
            candidates.append(best)

    # Keep the strongest match where windows overlap
    candidates.sort(key=lambda c: -c[2])
    taken, hits = set(), []
    for s, e, r in candidates:
        if any(k in taken for k in range(s, e)):
            continue
        taken.update(range(s, e))
        hits.append((s, e, r))
    hits.sort()
    return hits


def build_clips(video, keywords, threshold, pre, post):
    words = video["words"]
    raw = []
    for kw in keywords:
        for s, e, r in find_hits(words, kw, threshold):
            t0 = words[s]["t"]
            t1 = words[e - 1]["t"] + 1.0
            ctx_a = max(0, s - 14)
            ctx_b = min(len(words), e + 14)
            raw.append({
                "keyword": kw,
                "score": round(r * 100),
                "time": t0,
                "time_label": hms(t0),
                "before": " ".join(w["w"] for w in words[ctx_a:s]),
                "match": " ".join(w["w"] for w in words[s:e]),
                "after": " ".join(w["w"] for w in words[e:ctx_b]),
                "_s": s,
                "_e": e,
                "_start": max(0.0, t0 - pre),
                "_end": min(video["duration"], t1 + post),
            })
    raw.sort(key=lambda h: h["_start"])

    clips = []
    for h in raw:
        if clips and h["_start"] <= clips[-1]["end"]:
            c = clips[-1]
            c["end"] = max(c["end"], h["_end"])
            c["hits"].append(h)
        else:
            clips.append({"start": h["_start"], "end": h["_end"], "hits": [h]})
    for i, c in enumerate(clips, 1):
        # "lenaway" inside a "corbin lenaway" hit is the same mention: show it once
        spans = [(h["_s"], h["_e"]) for h in c["hits"]]
        c["hits"] = [h for h in c["hits"] if not any(
            (s <= h["_s"] and h["_e"] <= e) and (e - s) > (h["_e"] - h["_s"])
            for s, e in spans)]
        c["id"] = i
        c["start"] = round(c["start"], 1)
        c["end"] = round(c["end"], 1)
        c["keywords"] = sorted({h["keyword"] for h in c["hits"]})
        for h in c["hits"]:
            for k in ("_start", "_end", "_s", "_e"):
                h.pop(k, None)
    return clips


# --------------------------------------------------------------------------
# Clip downloading
# --------------------------------------------------------------------------

def run_clip_job(job_id, video, clips):
    job = JOBS[job_id]
    try:
        import yt_dlp
        from yt_dlp.utils import download_range_func

        settings = load_settings()
        folder = Path(settings["destination"])
        if settings.get("subfolder", True):
            folder = folder / safe_filename(video["title"], 90)
        folder.mkdir(parents=True, exist_ok=True)
        job["folder"] = str(folder)
        ff = ffmpeg_dir()
        if not ff:
            raise RuntimeError("ffmpeg isn't available. Run install.command again.")

        manifest = []
        print(f"\n  Downloading {len(clips)} clip(s) to {folder}", flush=True)
        print(f"  ffmpeg: {ff}", flush=True)
        for idx, clip in enumerate(clips, 1):
            item = job["items"][idx - 1]
            item["status"] = "downloading"
            item["started"] = time.time()
            start, end = float(clip["start"]), float(clip["end"])
            print(f"\n  [clip {idx}/{len(clips)}] {hms(start)} -> {hms(end)}", flush=True)
            name = safe_filename(
                f"{idx:02d} {hms(start, 'file')} {' + '.join(clip.get('keywords') or ['clip'])}"
            )
            out_base = folder / name

            def hook(d, item=item):
                if d.get("status") == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate")
                    if total:
                        item["progress"] = round(100 * d.get("downloaded_bytes", 0) / total)

            opts = {
                # From source: show yt-dlp/ffmpeg output in Terminal. Packaged: it goes to the log file.
                "quiet": False,
                "no_warnings": False,
                "noprogress": FROZEN,
                "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
                "merge_output_format": "mp4",
                "download_ranges": download_range_func(None, [(start, end)]),
                "force_keyframes_at_cuts": True,
                "ffmpeg_location": ff,
                "outtmpl": str(out_base) + ".%(ext)s",
                "overwrites": True,
                "progress_hooks": [hook],
            }
            try:
                dl_error = None
                try:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        ydl.download([video["url"]])
                except Exception as e:
                    # yt-dlp can complain during a clean-up step after the clip is
                    # already saved, so judge success by the finished file.
                    dl_error = e
                produced = sorted(
                    (p for p in folder.iterdir()
                     if p.name.startswith(name + ".")
                     and p.suffix in (".mp4", ".mkv", ".webm", ".mov")
                     and p.stat().st_size > 0),
                    key=lambda p: p.stat().st_mtime)
                if not produced:
                    raise dl_error or RuntimeError("yt-dlp finished but no clip file was created.")
                if dl_error:
                    print(f"  [clip {idx}] note: clip saved, yt-dlp reported: {dl_error}", flush=True)
                item["file"] = produced[-1].name
                item["status"] = "done"
                item["progress"] = 100
                manifest.append({**clip, "file": item["file"]})
                print(f"  [clip {idx}] saved: {item['file']}", flush=True)
            except Exception as e:  # keep going with the other clips
                item["status"] = "error"
                item["error"] = str(e)[-300:]
                print(f"  [clip {idx}] FAILED:", flush=True)
                traceback.print_exc()

        (folder / "clips.json").write_text(json.dumps({
            "video": {k: video[k] for k in ("id", "title", "channel", "url")},
            "created": time.strftime("%Y-%m-%d %H:%M"),
            "clips": manifest,
        }, indent=2))
        job["status"] = "done"
        print("\n  Download job finished.\n", flush=True)
    except Exception as e:
        job["status"] = "error"
        job["error"] = str(e)
        for it in job["items"]:
            if it["status"] in ("waiting", "downloading"):
                it["status"], it["error"] = "error", str(e)[-300:]
        print("\n  Download job FAILED:", flush=True)
        traceback.print_exc()


# --------------------------------------------------------------------------
# Web server
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._send(200, (STATIC_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
        if self.path.startswith("/api/job/"):
            job = JOBS.get(self.path.rsplit("/", 1)[-1])
            return self._send(200 if job else 404, job or {"error": "Unknown job"})
        if self.path in ("/api/defaults", "/api/settings"):
            return self._send(200, load_settings())
        if self.path == "/api/about":
            return self._send(200, about())
        m = re.fullmatch(r"/fonts/([A-Za-z0-9_.\[\]-]+\.(?:ttf|woff2?))", self.path)
        if m and (STATIC_DIR / "fonts" / m.group(1)).is_file():
            ctype = "font/ttf" if m.group(1).endswith(".ttf") else "font/woff2"
            return self._send(200, (STATIC_DIR / "fonts" / m.group(1)).read_bytes(), ctype)
        self._send(404, {"error": "Not found"})

    def do_POST(self):
        try:
            body = self._json_body()
            if self.path == "/api/search":
                keywords = [k.strip() for k in body.get("keywords", []) if k.strip()]
                if not keywords:
                    return self._send(400, {"error": "Add at least one keyword."})
                video = load_video(body.get("url", ""))
                threshold = float(body.get("strictness", 80)) / 100.0
                clips = build_clips(video, keywords, threshold,
                                    float(body.get("pre", 8)), float(body.get("post", 12)))
                meta = {k: v for k, v in video.items() if k != "words"}
                return self._send(200, {"video": meta, "clips": clips,
                                        "word_count": len(video["words"])})

            if self.path == "/api/clips":
                vid = body.get("video_id")
                cache_file = CACHE_DIR / f"{vid}.json"
                if not cache_file.exists():
                    return self._send(400, {"error": "Search the video first."})
                video = json.loads(cache_file.read_text())
                clips = body.get("clips") or []
                if not clips:
                    return self._send(400, {"error": "Select at least one clip."})
                print(f"\n  Download requested: {len(clips)} clip(s)", flush=True)
                job_id = uuid.uuid4().hex[:10]
                with JOBS_LOCK:
                    JOBS[job_id] = {
                        "status": "running",
                        "folder": None,
                        "items": [{"id": c.get("id"), "status": "waiting", "progress": 0}
                                  for c in clips],
                    }
                threading.Thread(target=run_clip_job, args=(job_id, video, clips),
                                 daemon=True).start()
                return self._send(200, {"job_id": job_id})

            if self.path == "/api/open-folder":
                target = Path(body.get("folder") or load_settings()["destination"])
                target.mkdir(parents=True, exist_ok=True)
                open_in_file_manager(target)
                return self._send(200, {"ok": True})

            if self.path == "/api/choose-folder":
                picked = choose_folder_dialog(load_settings()["destination"])
                if not picked:
                    return self._send(200, {"cancelled": True, **load_settings()})
                return self._send(200, save_settings({"destination": picked}))

            if self.path == "/api/settings":
                return self._send(200, save_settings(body))

            if self.path == "/api/clear-cache":
                vid = body.get("video_id", "")
                f = CACHE_DIR / f"{vid}.json"
                if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) and f.exists():
                    f.unlink()
                return self._send(200, {"ok": True})

            self._send(404, {"error": "Not found"})
        except ValueError as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            msg = str(e)
            if "Sign in to confirm" in msg:
                msg = "YouTube asked for a bot check. Wait a few minutes and try again, or run install.command to update."
            self._send(500, {"error": msg[-500:]})


def about():
    info = {"app": APP_VERSION, "frozen": FROZEN, "data_dir": str(DATA_DIR)}
    try:
        import yt_dlp.version
        info["yt_dlp"] = yt_dlp.version.__version__
        info["yt_dlp_from"] = str(Path(yt_dlp.__file__).parent)
    except Exception as e:
        info["yt_dlp"] = f"missing ({e})"
    info["ffmpeg"] = ffmpeg_dir()
    info["deno"] = shutil.which("deno")
    return info


def start_server():
    """Start the web server on a free local port in a background thread. Returns its URL."""
    for p in range(DEFAULT_PORT, DEFAULT_PORT + 50):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    else:
        raise RuntimeError("Couldn't find a free port.")
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def main():
    url = start_server()
    print(f"\n  Impact Clip Finder is running at {url}")
    print("  Leave this window open while you use it. Close it (or press Ctrl+C) to quit.\n")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\n  Stopped.")


if __name__ == "__main__":
    main()
