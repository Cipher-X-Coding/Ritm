#!/usr/bin/env python3
"""Optional task clock times: validation, persistence, projections and change tracking.

Run: python3 tests/test_hours.py (Flask test client, temporary data only).
"""
import copy
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="ritm-hours-test-")
os.environ["MIZITO_DATA_DIR"] = TMP
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402

passed, failed = 0, 0


def ok(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print(f"FAIL  {name}  ← {str(extra)[:240]}")


ME_TOK = "h" * 24
c = A.app.test_client()

try:
    # The parser is deliberately forgiving for old hand-written data, but the
    # API boundary must reject malformed values instead of silently dropping them.
    ok("H0. Persian digits normalize", A.agenda.clean_time("۰۹:۳۰") == "09:30")
    ok("H0. one-digit legacy hour normalizes", A.agenda.clean_time("9.5") == "09:05")
    ok("H0. invalid legacy values are harmless", A.agenda.clean_time("25:00") == "" and A.agenda.clean_time("09:30:60") == "")
    try:
        A.agenda.clean_time("09:30:60", strict=True)
        ok("H0. strict seconds validation", False)
    except ValueError:
        ok("H0. strict seconds validation", True)

    db = A.load()
    db["settings"]["team"] = [{
        "id": "member1", "name": "علی",
        "roles": ["پشتیبان", "ادیتور", "ادمین انتشار", "فیلمبردار", "سناریونویس"],
        "me_token": ME_TOK, "chat_id": "",
    }]
    A.save(db)

    today = A.agenda.today()
    start = A.fmt(today - A.timedelta(days=2))
    month = f"{today.month:02d}"
    ds = A.fmt(today)
    r = c.post("/api/projects", json={
        "name": "پروژهٔ ساعت", "package": "pro", "contents": 4,
        "start": start, "month": month,
    })
    ok("H1. monthly fixture", r.status_code == 200, r.get_data(as_text=True)[:180])
    pid = r.get_json()["project"]["id"]

    db = A.load()
    p = next(x for x in db["projects"] if x["id"] == pid)
    m = next(x for x in p["months"] if x["month"] == month)
    events = A.agenda.month_events(db, p, m)
    pub = next(e for e in events if e["kind"] == "publish" and e.get("code"))
    rec = next(e for e in events if e["kind"] == "recording")
    scn = next(e for e in events if e["kind"] == "scenario" and ".scen" in e["key"])
    ok("H2. generated monthly keys", bool(pub["key"] and rec["key"] and scn["key"]))

    # A clock override is metadata only: it does not move the plan or its reflow state.
    old_date, old_shifts = pub["date"], copy.deepcopy(m.get("shifts") or {})
    r = c.post(f"/api/projects/{pid}/months/{month}/time", json={"key": pub["key"], "time": "۰۹:۳۰"})
    ok("H3. manager monthly write", r.status_code == 200 and r.get_json().get("time") == "09:30", r.get_data(as_text=True)[:180])
    db = A.load()
    p = next(x for x in db["projects"] if x["id"] == pid)
    m = next(x for x in p["months"] if x["month"] == month)
    pub_now = next(e for e in A.agenda.month_events(db, p, m) if e["key"] == pub["key"])
    ok("H4. override stored without moving date/reflow", pub_now["time"] == "09:30" and pub_now["date"] == old_date and (m.get("shifts") or {}) == old_shifts, pub_now)

    r = c.post(f"/api/me/{ME_TOK}/sup/time", json={"pid": pid, "month": month, "key": pub["key"], "time": "10:15"})
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    pub_now = next(e for e in A.agenda.month_events(db, p, m) if e["key"] == pub["key"])
    ok("H5. support monthly write", r.status_code == 200 and pub_now["time"] == "10:15", r.get_data(as_text=True)[:180])
    r = c.post(f"/api/projects/{pid}/months/{month}/time", json={"key": pub["key"], "time": "25:00"})
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    pub_now = next(e for e in A.agenda.month_events(db, p, m) if e["key"] == pub["key"])
    ok("H6. invalid write is rejected and preserves old value", r.status_code == 400 and pub_now["time"] == "10:15", r.get_data(as_text=True)[:180])

    # Rebuilding the same month keeps the override, including its generated key.
    r = c.post(f"/api/projects/{pid}/months", json={"month": month, "start": start, "name": "پروژهٔ ساعت"})
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    pub_now = next(e for e in A.agenda.month_events(db, p, m) if e["key"] == pub["key"])
    ok("H7. regeneration preserves monthly override", r.status_code == 200 and pub_now["time"] == "10:15" and pub_now["date"] == old_date, r.get_data(as_text=True)[:180])

    # Named-section task: omitted time on a later edit means retain, not erase.
    r = c.post(f"/api/projects/{pid}/sections", json={"name": "ساعت‌های کنار ماه"})
    sid = r.get_json()["section"]["id"]
    custom_month = "s_" + sid
    r = c.post(f"/api/projects/{pid}/sections/{sid}/tasks", json={
        "title": "تماس ساعت‌دار", "who": ["member1"], "date": ds, "time": "07:05",
    })
    ok("H8. custom task creation", r.status_code == 200 and r.get_json()["task"].get("time") == "07:05", r.get_data(as_text=True)[:180])
    cid = r.get_json()["task"]["id"]
    r = c.post(f"/api/projects/{pid}/sections/{sid}/tasks", json={
        "id": cid, "title": "تماس ساعت‌دار", "who": ["member1"], "date": ds,
    })
    ok("H9. custom edit without time retains it", r.status_code == 200 and r.get_json()["task"].get("time") == "07:05", r.get_data(as_text=True)[:180])
    r = c.post(f"/api/projects/{pid}/months/{custom_month}/time", json={"key": cid, "time": "10:15"})
    ok("H10. manager custom write", r.status_code == 200, r.get_data(as_text=True)[:180])
    r = c.post(f"/api/me/{ME_TOK}/sup/time", json={"pid": pid, "month": custom_month, "key": cid, "time": "11:11"})
    ok("H11. support custom write", r.status_code == 200 and next(e for e in A.agenda.custom_events(A.load()) if e["key"] == cid)["time"] == "11:11", r.get_data(as_text=True)[:180])

    # Internal tasks use the same optional field and the same manager/support routes.
    r = c.post("/api/internal", json={"title": "کار داخلی ساعت‌دار", "who": ["member1"], "date": ds, "time": "23:59"})
    ok("H12. internal task creation", r.status_code == 200 and r.get_json()["task"].get("time") == "23:59", r.get_data(as_text=True)[:180])
    iid = r.get_json()["task"]["id"]
    r = c.post("/api/internal", json={"id": iid, "title": "کار داخلی ساعت‌دار", "who": ["member1"], "date": ds})
    ok("H13. internal edit without time retains it", r.status_code == 200 and r.get_json()["task"].get("time") == "23:59", r.get_data(as_text=True)[:180])
    r = c.post("/api/projects/_in/months/_in/time", json={"key": iid, "time": "22:45"})
    ok("H14. manager internal write", r.status_code == 200, r.get_data(as_text=True)[:180])
    r = c.post(f"/api/me/{ME_TOK}/sup/time", json={"pid": "_in", "month": "_in", "key": iid, "time": "11:11"})
    ok("H15. support internal write", r.status_code == 200 and next(e for e in A.agenda.internal_events(A.load()) if e["key"] == iid)["time"] == "11:11", r.get_data(as_text=True)[:180])

    # Validation applies to create/edit as well as the dedicated time route.
    r = c.post("/api/internal", json={"title": "ساعت بد", "who": ["member1"], "date": ds, "time": "25:00"})
    ok("H16. invalid internal create rejected", r.status_code == 400, r.status_code)
    r = c.post(f"/api/projects/{pid}/sections/{sid}/tasks", json={
        "title": "ساعت بد", "who": ["member1"], "date": ds, "time": "not-a-time",
    })
    ok("H17. invalid custom create rejected", r.status_code == 400, r.status_code)
    r = c.post(f"/api/me/{ME_TOK}/sup/time", json={"pid": pid, "month": month, "key": pub["key"], "time": "09:30:60"})
    ok("H18. invalid support write rejected", r.status_code == 400, r.status_code)

    # Bad old values never hide an event; they simply mean “no clock time”.
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    m.setdefault("times", {})[pub["key"]] = "25:00"
    next(t for t in db["internal"]["tasks"] if t["id"] == iid)["time"] = "bad"
    next(t for s in p["sections"] if s["id"] == sid for t in s["tasks"] if t["id"] == cid)["time"] = "bad"
    A.save(db)
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    legacy = [next(e for e in A.agenda.month_events(db, p, m) if e["key"] == pub["key"]),
              next(e for e in A.agenda.internal_events(db) if e["key"] == iid),
              next(e for e in A.agenda.custom_events(db) if e["key"] == cid)]
    ok("H19. invalid legacy values stay visible", all(e["time"] == "" for e in legacy) and len(legacy) == 3, legacy)
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    m["times"] = "malformed-legacy-container"
    A.save(db)
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    legacy_container = next(e for e in A.agenda.month_events(db, p, m) if e["key"] == pub["key"])
    ok("H19b. malformed legacy times container is harmless", legacy_container["time"] == "", legacy_container)

    # Put valid values back for the public/crew projections.
    for key, value in ((pub["key"], "08:05"), (rec["key"], "07:06"), (scn["key"], "06:07")):
        r = c.post(f"/api/projects/{pid}/months/{month}/time", json={"key": key, "time": value})
        ok(f"H20. projection fixture {key}", r.status_code == 200, r.get_data(as_text=True)[:120])
    for target, key, value in ((f"/api/projects/{pid}/months/{custom_month}/time", cid, "10:15"),
                               ("/api/projects/_in/months/_in/time", iid, "11:11")):
        r = c.post(target, json={"key": key, "time": value})
        ok(f"H21. projection fixture {key}", r.status_code == 200, r.get_data(as_text=True)[:120])

    r = c.post(f"/api/projects/{pid}/client-link", json={})
    client_token = r.get_json()["path"].rsplit("/", 1)[1]
    payload = c.get(f"/api/c/{client_token}").get_json()
    cm = next(x for x in payload["months"] if x["month"] == month)
    content = next(x for x in cm["contents"] if x["code"] == pub["code"])
    session = next(x for x in cm["sessions"] if x["key"] == rec["key"])
    section = next(x for x in payload["sections"] if x["id"] == sid)
    custom = next(x for x in section["tasks"] if x["id"] == cid)
    ok("H22. client content/session times", content["time"] == "08:05" and session["time"] == "07:06", cm)
    ok("H23. client custom task time", custom["time"] == "10:15", custom)

    r = c.get(f"/api/me/{ME_TOK}")
    me = r.get_json()
    me_by_key = {e["key"]: e for e in me["events"]}
    ok("H24. member custom/internal times", me_by_key.get(cid, {}).get("time") == "10:15" and me_by_key.get(iid, {}).get("time") == "11:11", me_by_key.keys())
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    mem = next(x for x in db["settings"]["team"] if x["id"] == "member1")
    monthly_out = A._me_event_out(db, mem, next(e for e in A.agenda.month_events(db, p, m) if e["key"] == pub["key"]), A.agenda.today())
    ok("H25. member monthly projection", monthly_out["time"] == "08:05", monthly_out)

    r = c.get(f"/api/shoot/{pid}/{month}/{rec['key']}")
    shoot = r.get_json()
    ok("H26. shoot payload time", r.status_code == 200 and shoot.get("time") == "07:06", r.get_data(as_text=True)[:180])
    r = c.get(f"/api/studio/{pid}/{month}/{scn['key']}")
    studio = r.get_json()
    studio_content = next((x for x in studio.get("contents", []) if x["code"] == pub["code"]), {})
    ok("H27. studio task/recording/publish times", r.status_code == 200 and studio.get("time") == "06:07" and studio.get("rec_time") == "07:06" and studio_content.get("pub_time") == "08:05", studio)

    # Time-only edits are changes too.  Old snapshots without a time field stay
    # quiet when the old and new values both normalize to “no time”.
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    snap = A._client_snap(db, p, m)
    snap[pub["key"]]["time"] = "08:00"
    m["approval"] = {"snap": snap}
    A.save(db)
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    changes = A._client_changes(db, p, m)
    time_change = next((x for x in changes if x["key"] == pub["key"] and x["type"] == "time"), None)
    ok("H28. time-only client change", time_change and time_change["from"] == "08:00" and time_change["to"] == "08:05" and time_change["date"] == pub["date"], changes)

    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    legacy_snap = copy.deepcopy(m["approval"]["snap"])
    for value in legacy_snap.values():
        value.pop("time", None)
    m["approval"]["snap"] = legacy_snap
    m.setdefault("times", {}).pop(pub["key"], None)
    A.save(db)
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    legacy_changes = A._client_changes(db, p, m)
    ok("H29. legacy snapshot does not invent a time change", not any(x["key"] == pub["key"] and x["type"] == "time" for x in legacy_changes), legacy_changes)

    # The existing client-change notifier also carries time-only changes.  Keep
    # Telegram mocked so this verifies the real pending/settle/send bookkeeping.
    db = A.load()
    p = A._proj(db, pid)
    m = A._month(p, month)
    snap = A._client_snap(db, p, m)
    snap[pub["key"]]["time"] = "08:00"
    m.setdefault("times", {})[pub["key"]] = "08:05"
    m["approval"] = {"status": "approved", "snap": snap}
    m["summary"]["last_publish"]["date"] = A.fmt(A.agenda.today())
    m.pop("client_notified", None)
    p["telegram"] = {"chat_id": "client-chat"}
    for other in db["projects"]:
        if other["id"] != pid:
            other["telegram"] = {}
    db["settings"].setdefault("client_notify", {}).update({"enabled": True, "changes": True})
    A.save(db)
    sent_messages = []
    now = A.datetime.now()
    try:
        with mock.patch.object(A.tg, "config", return_value={"token": "test"}), \
                mock.patch.object(A, "_page_kb", return_value=None), \
                mock.patch.object(A, "_tg_client_text", side_effect=lambda *args: sent_messages.append(args[3])):
            A.client_change_news(now=now, settle=10)
            current = next(x for x in A.load()["projects"] if x["id"] == pid)
            current_m = next(x for x in current["months"] if x["month"] == month)
            first_pending = bool(current_m.get("client_notified"))
            ok("H34. time change waits before client notification", not sent_messages and first_pending, sent_messages)
            A.client_change_news(now=now + A.timedelta(seconds=11), settle=10)
            current = next(x for x in A.load()["projects"] if x["id"] == pid)
            current_m = next(x for x in current["months"] if x["month"] == month)
            notified = current_m.get("client_notified") or {}
            ok("H35. time change is sent to client", len(sent_messages) == 1
               and ("08:05" in sent_messages[0] or "۰۸:۰۵" in sent_messages[0])
               and any(k.startswith("chg:") for k in notified), sent_messages)
            A.client_change_news(now=now + A.timedelta(seconds=22), settle=10)
            ok("H36. sent time change is not repeated", len(sent_messages) == 1, sent_messages)
    except Exception as exc:  # make a notification failure visible in the suite
        ok("H34-H36. client notification pipeline", False, repr(exc))

    # The pages expose the controls and the related date labels, not just the API.
    index = (ROOT / "static" / "index.html").read_text(encoding="utf8")
    me_html = (ROOT / "static" / "me.html").read_text(encoding="utf8")
    client_html = (ROOT / "static" / "c.html").read_text(encoding="utf8")
    studio_html = (ROOT / "static" / "studio.html").read_text(encoding="utf8")
    shoot_html = (ROOT / "static" / "shoot.html").read_text(encoding="utf8")
    core = (ROOT / "static" / "core.js").read_text(encoding="utf8")
    ok("H30. manager time controls and card labels", 'id="taskTime"' in index and 'id="ctTime"' in index and 'id="ifTime"' in index and "taskTime(c.pub.time)" in index)
    ok("H31. member/support time controls and search", 'id="supTime"' in me_html and 'id="tfTime"' in me_html and "/sup/time" in me_html and "e.time || \"\"" in me_html)
    ok("H32. client date/time rows and sorting", "taskClock(x.time)" in client_html and "sort(byWhen)" in client_html)
    ok("H33. shoot/studio related times", "D.time" in shoot_html and "D.rec_time" in studio_html and "c.pub_time" in studio_html)
    ok("H37. all five native inputs retain their ids and opt into the picker",
       all(f'id="{name}" data-time-picker' in index + me_html for name in ("ctTime", "ifTime", "taskTime", "supTime", "tfTime")))
    ok("H38. an empty picker does not invent an hour",
       "hour:current ? current.hour : null" in core and "minute:current ? current.minute : null" in core and '"09:00"' not in core)
    ok("H39. shared clock badges reach every requested view",
       all("taskClockBadge" in page for page in (index, me_html, client_html, shoot_html, studio_html)))
    ok("H40. both sheet renderers initialize the enhanced inputs",
       index.count("enhanceTimeInputs(sh)") == 1 and me_html.count("enhanceTimeInputs(s)") == 1)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\nhours: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
