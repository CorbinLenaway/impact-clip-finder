#!/bin/bash
# Impact Clip Finder — start the app (opens in your browser).
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "  Run install.command first."; exit 1
fi
export PATH="$(pwd)/.venv/bin:$(pwd)/bin:$PATH"
exec ./.venv/bin/python app.py
