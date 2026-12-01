"""
Keeps yt-dlp current inside the packaged app.

YouTube changes often, and an old yt-dlp eventually stops working. The packaged app
ships yt-dlp (and its matching yt-dlp-ejs helper) as wheel files. On every launch:

  activate()             puts the newest wheel we have (bundled or downloaded) on sys.path
  check_in_background()  asks PyPI for a newer yt-dlp; if there is one, downloads it and
                         the yt-dlp-ejs version it requires, ready for the next launch.

Only used by the packaged app; running from source uses the pip-installed yt-dlp.
"""

import hashlib
import json
import re
import ssl
import sys
import threading
import urllib.request
import zipfile
from pathlib import Path

MAIN = "yt-dlp"
HELPER = "yt-dlp-ejs"
STATE_FILE = "state.json"


def _ver_key(v):
    return tuple(int(x) if x.isdigit() else -1 for x in re.split(r"[.\-+]", str(v)))


def _wheels(folder, dist):
    folder = Path(folder)
    if not folder.is_dir():
        return []
    prefix = dist.replace("-", "_") + "-"
    found = []
    for w in folder.glob(prefix + "*.whl"):
        parts = w.name.split("-")
        if len(parts) >= 3:
            found.append((parts[1], w))
    return found


def activate(bundled_dir, updates_dir):
    """Choose the newest yt-dlp wheel (bundled or updated) and its helper; put both on sys.path."""
    state = _read_state(updates_dir)
    main = _wheels(bundled_dir, MAIN)
    # A downloaded update only counts if its matching helper was downloaded too
    if state.get("yt-dlp") and state.get("yt-dlp-ejs"):
        main += [(v, w) for v, w in _wheels(updates_dir, MAIN) if v == state["yt-dlp"]]
    if not main:
        return {}
    version, wheel = max(main, key=lambda t: _ver_key(t[0]))
    helpers = _wheels(bundled_dir, HELPER) + _wheels(updates_dir, HELPER)
    if wheel.parent == Path(updates_dir) and state.get("yt-dlp-ejs"):
        helpers = [(v, w) for v, w in helpers if v == state["yt-dlp-ejs"]] or helpers
    else:
        helpers = [(v, w) for v, w in helpers if w.parent == Path(bundled_dir)] or helpers
    lib_dir = Path(updates_dir).parent / "lib"
    chosen = {MAIN: version}
    if helpers:
        hv, hw = max(helpers, key=lambda t: _ver_key(t[0]))
        sys.path.insert(0, str(_unpacked(hw, lib_dir)))
        chosen[HELPER] = hv
    sys.path.insert(0, str(_unpacked(wheel, lib_dir)))
    print(f"[updater] using yt-dlp {version} from {wheel.parent.name}", flush=True)
    return chosen


def _unpacked(wheel, lib_dir):
    """Unpack a wheel once into lib_dir/<wheel name>/ and return that folder."""
    target = Path(lib_dir) / Path(wheel).stem
    if (target / ".complete").exists():
        return target
    tmp = target.with_name(target.name + ".tmp")
    if tmp.exists():
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with zipfile.ZipFile(wheel) as z:
        z.extractall(tmp)
    (tmp / ".complete").write_text("ok")
    if target.exists():
        import shutil
        shutil.rmtree(target, ignore_errors=True)
    tmp.rename(target)
    return target


def _read_state(updates_dir):
    try:
        return json.loads((Path(updates_dir) / STATE_FILE).read_text())
    except Exception:
        return {}


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "ImpactClipFinder-updater"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as r:
        return r.read()


def _pure_wheel(dist, version):
    data = json.loads(_get(f"https://pypi.org/pypi/{dist}/{version}/json"))
    for f in data.get("urls", []):
        if f.get("packagetype") == "bdist_wheel" and f["filename"].endswith("-py3-none-any.whl"):
            return f["filename"], f["url"], f["digests"]["sha256"], data["info"].get("requires_dist") or []
    return None


def _download(updates_dir, filename, url, sha256):
    blob = _get(url, timeout=120)
    if hashlib.sha256(blob).hexdigest() != sha256:
        raise RuntimeError(f"checksum mismatch for {filename}")
    tmp = Path(updates_dir) / (filename + ".part")
    tmp.write_bytes(blob)
    tmp.replace(Path(updates_dir) / filename)


def update(updates_dir, current_version):
    updates_dir = Path(updates_dir)
    updates_dir.mkdir(parents=True, exist_ok=True)
    latest = json.loads(_get(f"https://pypi.org/pypi/{MAIN}/json"))["info"]["version"]
    if _ver_key(latest) <= _ver_key(current_version or "0"):
        print(f"[updater] yt-dlp {current_version} is current", flush=True)
        return None
    main = _pure_wheel(MAIN, latest)
    if not main:
        return None
    m_name, m_url, m_sha, requires = main
    helper_version = None
    for req in requires:
        m = re.match(r"yt-dlp-ejs\s*==\s*([0-9][^;,\s]*)", req)
        if m:
            helper_version = m.group(1)
            break
    if not helper_version:
        print("[updater] couldn't tell which yt-dlp-ejs the new yt-dlp needs; skipping", flush=True)
        return None
    helper = _pure_wheel(HELPER, helper_version)
    if not helper:
        return None
    h_name, h_url, h_sha, _ = helper
    _download(updates_dir, h_name, h_url, h_sha)
    _download(updates_dir, m_name, m_url, m_sha)
    (updates_dir / STATE_FILE).write_text(json.dumps({MAIN: latest, HELPER: helper_version}))
    for dist, keep in ((MAIN, m_name), (HELPER, h_name)):
        for _, w in _wheels(updates_dir, dist):
            if w.name != keep:
                try:
                    w.unlink()
                except OSError:
                    pass
    print(f"[updater] downloaded yt-dlp {latest}; it will be used next launch", flush=True)
    return latest


def check_in_background(updates_dir, current_version):
    def run():
        try:
            update(updates_dir, current_version)
        except Exception as e:
            print(f"[updater] update check failed: {e}", flush=True)
    threading.Thread(target=run, daemon=True).start()
