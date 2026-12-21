#!/usr/bin/env python3
"""The support home + the tick rule: پشتیبان/مدیرپروژه follow up from their /me page.

Run:  python3 tests/test_team.py   (stdlib only; Flask test client on a temp DATA_DIR)

The contract:
  home    the team view is a follow-up desk, not a wall of rows: one flat queue of
          every overdue task (oldest first, owner on each row), then one progress
          row per person for today (tap to enter their page). Nothing expanded.
  tick    a tick is the assignee's word — from any /me page (team view, projects
          browser, Telegram) only the person the task belongs to can tick it.
          Support keeps every other power (note, move, give, edit, delete), and
          the manager's panel keeps the master switch.
Behavior is proven separately by tests/client/meteam.mjs (a hand-rolled DOM);
T-live below runs it and fails if it fails.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="ritm-team-")
os.environ["MIZITO_DATA_DIR"] = TMP
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402  (import saves a default db into the temp dir)

passed, failed = 0, 0


def ok(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print(f"FAIL  {name}  ← {str(extra)[:200]}")


SUP_TOK, MEM_TOK = "s" * 24, "m" * 24
today = A.agenda.today()
D = lambda off: A.fmt(today + timedelta(days=off))  # noqa: E731

if os.path.exists(A.DATA):
    os.remove(A.DATA)          # importing app saves a default db; the seed needs a clean slate
db = {"settings": {"rule": "continuous", "team": [
    {"id": "m1", "name": "سارا پشتیبان", "roles": ["پشتیبان"], "me_token": SUP_TOK, "chat_id": 111},
    {"id": "m2", "name": "علی ادیتور", "roles": ["ادیتور"], "me_token": MEM_TOK, "chat_id": 222},
]}, "projects": [], "internal": {"tasks": [
    {"id": "t1", "title": "کار خود پشتیبان", "date": D(0), "who": ["m1"]},
    {"id": "t2", "title": "کار دیگری", "date": D(0), "who": ["m2"]},
], "done": {}, "done_by": {}}}
p = {"id": "p01", "name": "پروژه تست", "slug": "T", "package": "pro", "contents": 4,
     "reels_between": 3, "recordings": 1, "lead_days": 0, "months": [], "created": "seed-team"}
db["projects"].append(p)
A.generate(db, p, "01", A.parse_jdate(D(-6).replace("-", ".")), "پروژه تست")
A.save(db)
c = A.app.test_client()

APP = (ROOT / "app.py").read_text(encoding="utf8")
ME = (ROOT / "static" / "me.html").read_text(encoding="utf8")
INLINES = re.findall(r"<script>([\s\S]*?)</script>", ME)
SRC = INLINES[-1]
CSS = "\n".join(re.findall(r"<style.*?>(.*?)</style>", ME, re.S))


def afn(name):
    i = APP.find(f"\ndef {name}(")
    assert i >= 0, name
    j = APP.find("\ndef ", i + 1)
    return APP[i:j]


def fn(name):
    i = SRC.find(f"function {name}(")
    if i < 0:
        i = SRC.find(f"const {name} =")
    assert i >= 0, name
    j = SRC.find("\n}\n", i)
    return SRC[i:j]


try:
    # ------------------------------------------------- the payload flags mine
    r = c.get(f"/api/me/{SUP_TOK}/team")
    team = r.get_json()
    mine = [e for m in team["members"] for e in m["events"] if e.get("mine")]
    theirs = [e for m in team["members"] for e in m["events"] if e.get("mine") is False]
    ok("T1. /team carries mine both ways",
       r.status_code == 200 and mine and theirs, f"{r.status_code} mine={len(mine)} others={len(theirs)}")
    t1 = next(e for m in team["members"] for e in m["events"] if e["key"] == "t1")
    t2 = next(e for m in team["members"] for e in m["events"] if e["key"] == "t2")
    ok("T2. own internal is mine, another's is not",
       t1["mine"] is True and t2["mine"] is False, f"t1={t1.get('mine')} t2={t2.get('mine')}")

    # ------------------------------------------------- sup/done obeys the rule
    def done(tok, e, on=True):
        return c.post(f"/api/me/{tok}/sup/done",
                      json={"pid": e["pid"], "month": e["month"], "key": e["key"], "done": on})

    r = done(SUP_TOK, t2)
    ok("T3. support cannot tick another's task",
       r.status_code == 400 and "می‌تونه تیک بزنه" in r.get_json().get("error", ""),
       f"{r.status_code} {r.get_data(as_text=True)[:100]}")
    db = A.load()
    m2mem = next(m for m in db["settings"]["team"] if m["id"] == "m2")
    ok("T4. the refused tick left nothing behind",
       "t2" not in (A._in_store(db).get("done") or {}), "t2 done!")
    r = done(SUP_TOK, t1)
    j = r.get_json()
    ok("T5. own task still ticks",
       r.status_code == 200 and any(e["key"] == "t1" and e["done"]
                                    for m in j["members"] for e in m["events"]), r.status_code)
    r = done(SUP_TOK, t1, on=False)
    ok("T6. own untick works too",
       r.status_code == 200 and not any(e["key"] == "t1" and e["done"]
                                        for m in r.get_json()["members"] for e in m["events"]), r.status_code)

    # ------------------------------------------------- the panel keeps the master switch
    r = c.post(f"/api/projects/{t2['pid']}/months/{t2['month']}/done", json={"keys": ["t2"], "done": True})
    ok("T7. panel ticks anyone's task", r.status_code == 200, r.status_code)
    db = A.load()
    ok("T8. panel tick landed", "t2" in (A._in_store(db).get("done") or {}))
    c.post(f"/api/projects/{t2['pid']}/months/{t2['month']}/done", json={"keys": ["t2"], "done": False})

    # ------------------------------------------------- every other support power stays
    r = c.post(f"/api/me/{SUP_TOK}/sup/note",
               json={"pid": t2["pid"], "month": t2["month"], "key": t2["key"], "text": "پیگیری شد"})
    ok("T9. support still notes on another's tasks", r.status_code == 200, r.status_code)
    r = c.post(f"/api/me/{SUP_TOK}/sup/shift",
               json={"pid": t2["pid"], "month": t2["month"], "key": t2["key"], "date": D(3)})
    ok("T10. support still moves another's tasks", r.status_code == 200, r.status_code)

    # ------------------------------------------------- static: the server rule
    ok("T11. sup_done enforces assignee-only",
       "_mine(mem, e)" in afn("sup_done") and "می‌تونه تیک بزنه" in afn("sup_done")
       and "مسئول نداره" in afn("sup_done"))
    ok("T12. _lite carries the flag", '"mine"' in afn("_lite") and "_mine(req, e)" in afn("_lite"))
    ok("T13. Telegram binds support too",
       "_is_sup" not in afn("team_callback") and "is_mine(mem, e)" in afn("team_callback"))
    ok("T14. mark_done untouched (panel = master switch)", "_mine" not in afn("mark_done"))

    # ------------------------------------------------- static: the home
    TH = fn("tTodayAll")
    ok("T15. the chase queue first", "عقب‌افتاده‌ها" in TH and 'tList().filter(e => e.when === "late"' in TH)
    ok("T16. one board row per person", 'class="tmr' in TH and 'data-act="t-who"' in TH)
    ok("T17. nothing expanded on the home", TH.count("trow(") == 1 and "tmem" not in SRC)
    ok("T18. board styling", ".tmr{" in CSS and ".tmr .bar i{" in CSS and ".tmr.hot" in CSS)
    for _dead in ["TOPEN", "TNEXT", "tSplit", "t-next", "نیازمند توجه"]:
        ok(f"T19. no {_dead}", _dead not in SRC)

    # ------------------------------------------------- static: the locks
    ok("T20.  locked boxes boxes", 'chk lock' in fn("trow") and "disabled" in fn("trow"))
    ok("T21. supTick refuses with words",
       "e.mine === false" in fn("supTick") and "tickHint(e)" in fn("supTick"))
    ok("T22. touch menu drops others' ticks", "e.mine === false ? []" in SRC)
    ok("T23. swipe on others' toasts", 'if (e.mine === false) { toast(tickHint(e)); return true; }' in SRC)
    SH = fn("supSheet")
    ok("T24. sheet gates its tick buttons",
       "e.mine !== false" in SH and "t-done" in SH and "t-move" in SH)
    ok("T25. the hint names the ticker", "فقط ${w.slice(0, 2).join" in SRC and "مسئول نداره" in SRC)

    # ------------------------------------------------- T-live. behavior
    r = subprocess.run(["node", str(ROOT / "tests" / "client" / "meteam.mjs")],
                       capture_output=True, text=True, cwd=ROOT)
    m = re.search(r"meteam: (\d+) passed, (\d+) failed", r.stdout)
    ok("T-live. meteam.mjs green", r.returncode == 0 and m and m.group(2) == "0",
       (r.stdout.strip().splitlines() or [""])[-1][:120] + r.stderr[:80])
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\nteam: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
