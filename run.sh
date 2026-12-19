#!/bin/sh
cd "$(dirname "$0")"
[ -d vendor ] || pip install -q -r requirements.txt 2>/dev/null
[ -f data/projects.json ] || python3 seed.py
exec python3 app.py
