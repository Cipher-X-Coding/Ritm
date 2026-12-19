"""Test seeder: a throwaway copy of the demo data + a client link (never touches the real data/).

Runs only with MIZITO_DATA_DIR set (the test runner sets it to a temp dir).
"""
import os
import sys

if not os.environ.get("MIZITO_DATA_DIR"):
    raise SystemExit("refusing to run without MIZITO_DATA_DIR (this would touch the real data/)")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import app as A

if os.path.exists(A.DATA):
    os.remove(A.DATA)          # importing app saves a default db; the seed needs a clean slate

from seed import SEED

TOKEN = "test-token-1234567890abcd"

db = {"settings": {"rule": "continuous"}, "projects": []}
for k, s in enumerate(SEED):
    p = {"id": f"p{k + 1:02d}", "name": s["name"], "slug": s["slug"], "package": s["package"],
         "contents": s["contents"], "reels_between": s["reels_between"], "recordings": s["recordings"], "lead_days": 0,
         "months": [], "created": "1405-seed"}
    for month, start, name in s["months"]:
        A.generate(db, p, month, A.parse_jdate(start), name)
    db["projects"].append(p)
db["projects"][0]["client_token"] = TOKEN
A.save(db)
print("seeded", len(db["projects"]), "projects")
