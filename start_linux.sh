#!/bin/sh
cd "$(dirname "$0")"
export HOST=0.0.0.0 PORT=8000 OPEN_BROWSER=1
if command -v python3 >/dev/null 2>&1; then
  python3 app.py
else
  echo "Python 3.10+ is not installed. Install it from python.org and run again."
  read -r _
fi
