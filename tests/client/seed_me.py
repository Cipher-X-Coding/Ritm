"""Test seeder for the tick suite: a member with open tasks + one live project month (never touches the real data/).

Runs only with MIZITO_DATA_DIR set (the test runner sets it to a temp dir).
"""
import os
import sys
from datetime import timedelta

if not os.environ.get("MIZITO_DATA_DIR"):
    raise SystemExit("refusing to run without MIZITO_DATA_DIR (this would touch the real data/)")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import app as A

if os.path.exists(A.DATA):
    os.remove(A.DATA)          # importing app saves a default db; the seed needs a clean slate

TOKEN = "metest-token-1234567890ab"

today = A.agenda.today()
D = lambda off: A.fmt(today + timedelta(days=off))          # noqa: E731
T = lambda off, h="10:00:00": D(off) + "T" + h              # noqa: E731

mem = {"id": "m1", "name": "تست‌چی", "roles": ["سناریونویس", "فیلمبردار", "ادیتور", "مدیرپروژه"],
       "me_token": TOKEN, "chat_id": 0, "since": D(-90)}
db = {"settings": {"rule": "continuous", "team": [mem]}, "projects": [],
      "internal": {"tasks": [
          {"id": "t1", "title": "کار امروز اول", "date": D(0), "who": ["m1"]},
          {"id": "t2", "title": "کار امروز دوم", "date": D(0), "who": ["m1"]},
          {"id": "t3", "title": "کار امروز تمام‌شده", "date": D(0), "who": ["m1"]},
          {"id": "t4", "title": "کار عقب‌افتاده", "date": D(-3), "who": ["m1"]},
          {"id": "t5", "title": "کار فردا", "date": D(2), "who": ["m1"]},
      ], "done": {"t3": T(0, "09:00:00")}, "done_by": {"t3": "تست‌چی"}}}
p = {"id": "p01", "name": "پروژه تست", "slug": "T", "package": "pro", "contents": 4,
     "reels_between": 3, "recordings": 1, "lead_days": 0, "months": [], "created": "seed-me"}
db["projects"].append(p)
A.generate(db, p, "01", A.parse_jdate(D(-6).replace("-", ".")), "پروژه تست")
A.save(db)

db = A.load()
mine = [e for e in A.agenda.all_events(db) if A._mine(db["settings"]["team"][0], e)]
print("seeded 1 member,", len(mine), "tasks")
