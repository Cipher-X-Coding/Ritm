#!/usr/bin/env python3
"""The GM lives in the panel: picked from the team, no personal page, «کارهای من» inside.

Run:  python3 tests/test_gm.py   (stdlib only; Flask test client on a temp DATA_DIR)

The contract:
  select   the existing «مدیر تیم» (boss) flag crowns the GM — nothing new to learn.
  dead     the GM's /me link and every token API refuse with words pointing at the panel;
           other members are untouched, and un-selecting restores the page (reversible).
  panel    #btnMine shows iff a boss exists and opens #/mine: the same task set /me
           showed (GET /api/team/<mid>/me), as native rows (tick/move/sheets keep working).
  pushes   task + chat pushes to the GM open the panel, never the dead link.
  gone     the Telegram-code hub (server endpoints + me.html UI) is removed.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="ritm-gm-")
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


BOSS_TOK, MEM_TOK = "b" * 24, "m" * 24
db = A.load()
db["settings"]["team"] = [
    {"id": "tBOSS01", "name": "مدیر کل آزمایشی", "roles": ["مدیریت"], "me_token": BOSS_TOK,
     "boss": True, "opened_at": "1405-01-01T08:00:00", "chat_id": "111"},
    {"id": "tMEM02", "name": "عضو آزمایشی", "roles": ["اجرا"], "me_token": MEM_TOK,
     "opened_at": "1405-01-01T08:00:00", "chat_id": "222"},
]
A.save(db)
c = A.app.test_client()

try:
    # ------------------------------------------------- the dead personal page
    r = c.get(f"/me/{BOSS_TOK}")
    ok("G1. GM page is a 404 notice pointing home",
       r.status_code == 404 and "مدیر کل" in r.get_data(as_text=True) and "پنل اصلی" in r.get_data(as_text=True)
       and "صفحه اصلی ریتم" in r.get_data(as_text=True), r.status_code)
    r = c.get(f"/api/me/{BOSS_TOK}")
    ok("G2. GM payload refuses with words",
       r.status_code == 400 and r.get_json().get("error", "").startswith("مدیر کل صفحه شخصی نداره"),
       f"{r.status_code} {r.get_data(as_text=True)[:80]}")
    r = c.post(f"/api/me/{BOSS_TOK}/done", json={"pid": "x", "month": "y", "key": "z"})
    ok("G3. GM tick refuses, no crash", r.status_code == 400 and "پنل اصلی" in r.get_json().get("error", ""), r.status_code)
    r = c.post(f"/api/me/{BOSS_TOK}/note", json={"pid": "x", "month": "y", "key": "z", "text": "hi"})
    ok("G4. GM note is silently gone", r.status_code == 404, r.status_code)
    r = c.get(f"/me/{BOSS_TOK}/manifest.webmanifest")
    ok("G5. GM manifest gone (no hub home-screen app)", r.status_code == 404, r.status_code)

    # ------------------------------------------------- everyone else untouched
    r = c.get(f"/api/me/{MEM_TOK}")
    ok("G6. member payload still 200",
       r.status_code == 200 and r.get_json()["member"]["id"] == "tMEM02", r.status_code)
    r = c.get(f"/me/{MEM_TOK}")
    ok("G7. member page still 200", r.status_code == 200, r.status_code)

    # ------------------------------------------------- the panel's mine source
    r = c.get("/api/team/tBOSS01/me")
    j = r.get_json()
    ok("G8. panel reads the GM's tasks", r.status_code == 200 and "events" in j and j["member"]["boss"] is True,
       r.status_code)

    # ------------------------------------------------- links
    r = c.post("/api/team/tBOSS01/link", json={})
    ok("G9. no personal link for the GM",
       r.status_code == 400 and "لینک شخصی نداره" in r.get_json().get("error", ""), f"{r.status_code}")
    r = c.post("/api/team/tMEM02/link", json={})
    ok("G10. member link still minted", r.status_code == 200 and r.get_json()["path"].startswith("/me/"),
       r.status_code)
    r = c.post("/api/team/tBOSS01/link/telegram", json={"url": "x"})
    ok("G11. dead link never sent to Telegram", r.status_code == 400, r.status_code)

    # ------------------------------------------------- hub endpoints gone
    r = c.get(f"/api/me/{MEM_TOK}/hub")
    ok("G12. hub status gone", r.status_code == 404, r.status_code)
    r = c.post(f"/api/me/{MEM_TOK}/hub/code", json={})
    ok("G13. hub code gone", r.status_code == 404, r.status_code)

    # ------------------------------------------------- pushes open the panel
    db = A.load()
    boss = next(m for m in db["settings"]["team"] if m["id"] == "tBOSS01")
    ev = {"pid": "_in", "month": "_in", "key": "t1", "kind": "internal", "title": "کاری برای مدیر کل",
          "project": "داخلی", "who_ids": ["tBOSS01"]}
    items = A._sup_tell(db, {"id": "tMEM02", "name": "عضو آزمایشی"}, [(ev, "new", "")])
    urls = {k: d["url"] for k, d in items}
    ok("G14. task push to GM opens /", urls.get("m:tBOSS01") == "/", urls)
    mem = next(m for m in db["settings"]["team"] if m["id"] == "tMEM02")
    ev2 = dict(ev, who_ids=["tMEM02"])
    items = A._sup_tell(db, {"id": "tBOSS01", "name": "مدیر کل آزمایشی"}, [(ev2, "new", "")])
    urls = {k: d["url"] for k, d in items}
    ok("G15. task push to member keeps /me link",
       urls.get("m:tMEM02", "").startswith(f"/me/{mem['me_token']}?task="), urls)
    src = (ROOT / "app.py").read_text(encoding="utf8")
    ok("G16. chat push branches for the GM", '("/" if u in gm else' in src)

    # ------------------------------------------------- static: hub UI gone from me
    me = (ROOT / "static" / "me.html").read_text(encoding="utf8")
    for _dead in ["hubChoose", "hubAll", "ritm-hub", "m41-hubo", "m41-hc", "m41-hcode",
                  "m41-hx", "m41-hub", 'data-act="hub"', "/hub/login", "/hub/code"]:
        ok(f"G17. me has no {_dead}", _dead not in me)
    for _live in [".m41-pick{", ".m41-av{", ".m41-bar .d", "supTick", "moveSheet"]:
        ok(f"G18. me keeps {_live}", _live in me)

    # ------------------------------------------------- static: the in-panel view
    idx = (ROOT / "static" / "index.html").read_text(encoding="utf8")
    for _need in ['#/mine', "function renderMine", "function paintMine", "/api/team/${boss.id}/me",
                  "if(pid===IN_PID) return taskSheet(pid,month,key)", "<b>مدیر کل</b>",
                  "مدیر کل — بدون لینک شخصی", "mine:0"]:
        ok(f"G19. index has {_need[:40]}", _need in idx)
    for _dead in ["ritm-hub", "?v=me", "کل سیستم", "کارهای خودم"]:
        ok(f"G20. index has no {_dead}", _dead not in idx)
    ok("G21. btnMine is a button into the view",
       'id="btnMine"' in idx and "go('#/mine')" in idx and '<a class="icon-btn" id="btnMine"' not in idx)

    # ------------------------------------------------- reversible: un-select restores the page
    r = c.put("/api/team/tBOSS01", json={"boss": False})
    ok("G22. un-select works", r.status_code == 200, r.status_code)
    r = c.get(f"/api/me/{BOSS_TOK}")
    ok("G23. ex-GM page works again",
       r.status_code == 200 and r.get_json()["member"]["id"] == "tBOSS01", r.status_code)
    r = c.post("/api/team/tBOSS01/link", json={})
    ok("G24. ex-GM link minted again", r.status_code == 200, r.status_code)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\ngm: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
