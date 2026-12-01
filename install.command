#!/bin/bash
# Impact Clip Finder — one-time setup (also run it again to update).
cd "$(dirname "$0")" || exit 1
echo ""
echo "  Impact Clip Finder — setup"
echo "  --------------------------"

# Find Python 3.10 or newer
PY=""
for c in python3.13 python3.12 python3.11 python3.10 \
         /Library/Frameworks/Python.framework/Versions/3.1*/bin/python3 \
         /usr/local/bin/python3 python3; do
  if command -v "$c" >/dev/null 2>&1; then
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
      PY="$c"; break
    fi
  fi
done

if [ -z "$PY" ]; then
  echo ""
  echo "  Python 3.10 or newer is needed."
  echo "  Opening python.org — download the macOS installer, run it, then run this setup again."
  open "https://www.python.org/downloads/macos/"
  exit 1
fi
echo "  Using $("$PY" --version)"

if [ ! -d .venv ]; then
  echo "  Creating private Python environment…"
  "$PY" -m venv .venv || { echo "  Couldn't create the environment."; exit 1; }
fi

echo "  Installing / updating yt-dlp and ffmpeg (a minute or two the first time)…"
./.venv/bin/python -m pip install --quiet --upgrade pip
./.venv/bin/python -m pip install --quiet --upgrade "yt-dlp[default]" imageio-ffmpeg || {
  echo "  Install failed. Check your internet connection and run this again."; exit 1; }

# YouTube downloads work best when yt-dlp has a JavaScript runtime (Deno).
if ! command -v deno >/dev/null 2>&1; then
  ./.venv/bin/python -m pip install --quiet --upgrade deno >/dev/null 2>&1 \
    && echo "  Added Deno (helps yt-dlp with YouTube)." \
    || echo "  (Optional Deno helper not installed — fine unless downloads fail.)"
fi

# Link the bundled ffmpeg where yt-dlp can find it
./.venv/bin/python - <<'EOF'
import sys; sys.path.insert(0, ".")
import app
d = app.ffmpeg_dir()
print("  ffmpeg ready." if d else "  WARNING: ffmpeg not found.")
EOF

chmod +x start.command 2>/dev/null
echo ""
echo "  Setup complete. Start the app with start.command."
echo ""
