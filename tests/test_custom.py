#!/usr/bin/env python3
"""Named sections/tasks stay separate from generated month plans.

Run: python3 tests/test_custom.py (Flask test client, temporary data only).
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="ritm-custom-test-")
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


ME_TOK, OTHER_TOK = "a" * 24, "b" * 24
db = A.load()
db["settings"]["team"] = [
    {"id": "member1", "name": "علی", "roles": ["ادیتور"], "me_token": ME_TOK, "chat_id": ""},
    {"id": "member2", "name": "مریم", "roles": ["گرافیست"], "me_token": OTHER_TOK, "chat_id": ""},
]
A.save(db)
c = A.app.test_client()

try:
    # A custom project is a different mode: no package plan and no generated month.
    r = c.post("/api/projects", json={
        "mode": "custom", "name": "پروژهٔ آزمایشی", "section_name": "پیگیری‌ها",
        "categories": ["مشتری"],
    })
    ok("C1. custom project creation", r.status_code == 200, r.status_code)
    project = r.get_json()["project"]
    pid = project["id"]
    section = project["sections"][0]
    sid = section["id"]
    month = "s_" + sid
    ok("C2. custom project has no generated months", project["mode"] == "custom" and project["months"] == [], project["months"])
    ok("C3. ready-made and user categories", {"عمومی", "نیازمند پیگیری", "مشتری"} <= {x["name"] for x in section["categories"]})

    # Sections can also be added to an ordinary, generated-month project.
    r = c.post("/api/projects", json={
        "name": "پروژهٔ ماهانه", "package": "pro", "contents": 4,
        "start": "1405.01.01", "month": "01",
    })
    ok("C4. ordinary project fixture", r.status_code == 200, r.get_data(as_text=True)[:180])
    normal_pid = r.get_json()["project"]["id"]
    r = c.post(f"/api/projects/{normal_pid}/sections", json={"name": "کارهای کنار ماه", "categories": ["قرارداد"]})
    ok("C5. section inside existing project", r.status_code == 200 and len(r.get_json()["project"]["sections"]) == 1, r.status_code)
    normal_sid = r.get_json()["section"]["id"]

    # Task fields and a user-created category are persisted together.
    r = c.post(f"/api/projects/{pid}/sections/{sid}/tasks", json={
        "title": "تماس با کارفرما", "who": ["member1"], "date": "1405.01.01",
        "desc": "توضیح قابل دیدن", "category": "general", "new_category": "قرارداد",
    })
    ok("C6. custom task creation", r.status_code == 200, r.get_data(as_text=True)[:180])
    task = r.get_json()["task"]
    tid = task["id"]
    ok("C7. task fields", task["title"] == "تماس با کارفرما" and task["who"] == ["member1"] and task["desc"] == "توضیح قابل دیدن")
    ok("C8. new category saved", any(x["name"] == "قرارداد" for x in r.get_json()["section"]["categories"]))

    r = c.get("/api/agenda")
    events = r.get_json()["events"]
    custom = next((e for e in events if e["key"] == tid), None)
    ok("C9. custom event in manager agenda", r.status_code == 200 and custom and custom["kind"] == "custom" and custom["section"] == sid)
    ok("C10. pseudo-month is not a real month", month not in [m["month"] for m in A.load()["projects"][0]["months"]])
    ok("C11. event keeps category and assignee", custom["category_name"] == "قرارداد" and custom["owner"] == "علی")

    # The client gets a read-only projection, not assignee IDs or internal notes.
    r = c.post(f"/api/projects/{pid}/client-link", json={})
    client_token = r.get_json()["path"].rsplit("/", 1)[1]
    r = c.get(f"/api/c/{client_token}")
    payload = r.get_json()
    client_task = payload["sections"][0]["tasks"][0]
    ok("C12. client sees project sections", r.status_code == 200 and payload["months"] == [] and len(payload["sections"]) == 1)
    ok("C13. client task fields and date labels", client_task["title"] == task["title"] and client_task["desc"] == task["desc"] and bool(client_task["wd"]) and bool(client_task["nice"]))
    ok("C14. no internal assignee ids/notes in client task", "who_ids" not in client_task and "notes" not in client_task and "who" not in client_task)

    # Only the assignee sees the task in the personal page; the manager agenda has it too.
    r = c.get(f"/api/me/{ME_TOK}")
    mine = [e for e in r.get_json()["events"] if e["key"] == tid]
    ok("C15. assignee sees custom task", r.status_code == 200 and len(mine) == 1 and mine[0]["kind"] == "custom")
    r = c.get(f"/api/me/{OTHER_TOK}")
    ok("C16. another assignee does not see it", not any(e["key"] == tid for e in r.get_json()["events"]))
    r = c.post(f"/api/me/{ME_TOK}/done?light=1", json={"pid": pid, "month": month, "key": tid, "done": True})
    ok("C17. existing member tick flow", r.status_code == 200 and r.get_json().get("event", {}).get("done") is True, r.get_data(as_text=True)[:180])

    # Editing can select an existing category; it must not be silently ignored.
    categories = A.load()["projects"][0]["sections"][0]["categories"]
    followup = next(x["id"] for x in categories if x["name"] == "نیازمند پیگیری")
    r = c.post(f"/api/projects/{pid}/sections/{sid}/tasks", json={
        "id": tid, "title": task["title"], "who": ["member1"], "date": task["date"],
        "desc": task["desc"], "category": followup,
    })
    ok("C18. edit existing category", r.status_code == 200 and r.get_json()["task"]["category"] == followup)

    # The ordinary project's generated months remain intact after adding a section.
    normal = next(p for p in A.load()["projects"] if p["id"] == normal_pid)
    ok("C19. existing month flow unchanged", len(normal["months"]) == 1 and normal["sections"][0]["id"] == normal_sid)

    # Deletion removes the task metadata as well as the task itself.
    r = c.delete(f"/api/projects/{pid}/sections/{sid}/tasks/{tid}")
    ok("C20. custom task deletion", r.status_code == 200 and not A.agenda.custom_events(A.load()))

    # Category lifecycle: omitted ids keep the old choice, a new task defaults to
    # general, and deleting a category moves its tasks instead of orphaning them.
    r = c.post(f"/api/projects/{pid}/sections", json={"name": "بخش دسته‌ها", "categories": ["موقت"]})
    ok("C21. second section and category", r.status_code == 200 and len(r.get_json()["section"]["categories"]) >= 4, r.status_code)
    sid2 = r.get_json()["section"]["id"]
    r = c.post(f"/api/projects/{pid}/sections/{sid2}/tasks", json={
        "title": "وظیفه دسته", "who": ["member1"], "date": task["date"],
    })
    tid2 = r.get_json()["task"]["id"]
    ok("C22. omitted category defaults to general", r.status_code == 200 and r.get_json()["task"]["category"] == "general", r.get_data(as_text=True)[:160])
    r = c.post(f"/api/projects/{pid}/sections/{sid2}/tasks", json={
        "id": tid2, "title": "وظیفه دسته", "who": ["member1"], "date": task["date"], "category": "followup",
    })
    r2 = c.post(f"/api/projects/{pid}/sections/{sid2}/tasks", json={
        "id": tid2, "title": "وظیفه دسته", "who": ["member1"], "date": task["date"],
    })
    ok("C23. omitted category retains existing choice", r.status_code == 200 and r2.status_code == 200 and r2.get_json()["task"]["category"] == "followup", r2.get_data(as_text=True)[:160])
    r = c.put(f"/api/projects/{pid}/sections/{sid2}/categories/followup", json={"name": "پیگیری ویژه"})
    ev2 = next(e for e in A.agenda.custom_events(A.load()) if e["key"] == tid2)
    ok("C24. category rename reaches agenda", r.status_code == 200 and ev2["category_name"] == "پیگیری ویژه", r.get_data(as_text=True)[:160])
    r = c.post(f"/api/projects/{pid}/sections/{sid2}/categories", json={"name": "موقت تازه"})
    cat2 = next(x["id"] for x in r.get_json()["section"]["categories"] if x["name"] == "موقت تازه")
    assigned = c.post(f"/api/projects/{pid}/sections/{sid2}/tasks", json={
        "id": tid2, "title": "وظیفه دسته", "who": ["member1"], "date": task["date"], "category": cat2,
    })
    r = c.delete(f"/api/projects/{pid}/sections/{sid2}/categories/{cat2}")
    stored2 = next(s for p in A.load()["projects"] if p["id"] == pid for s in p["sections"] if s["id"] == sid2)
    stored_task2 = next(t for t in stored2["tasks"] if t["id"] == tid2)
    ok("C25. category deletion reassigns tasks", assigned.status_code == 200 and r.status_code == 200 and stored_task2["category"] == "general" and cat2 not in {x["id"] for x in stored2["categories"]}, r.get_data(as_text=True)[:160])
    r = c.put(f"/api/projects/{pid}/sections/{sid2}", json={
        "category_updates": [{"id": "decision", "name": "تصمیم ویژه"}], "category_delete": ["followup"],
    })
    ok("C26. atomic category rename/delete", r.status_code == 200 and "تصمیم ویژه" in {x["name"] for x in r.get_json()["section"]["categories"]} and "followup" not in {x["id"] for x in r.get_json()["section"]["categories"]}, r.get_data(as_text=True)[:160])
    r = c.delete(f"/api/projects/{pid}/sections/{sid2}/categories/general")
    ok("C27. general category cannot be deleted", r.status_code == 400, r.status_code)

    # Notes and assignee ids stay out of the public client projection, including
    # when a note was written through the ordinary month-shaped task endpoint.
    r = c.post(f"/api/projects/{pid}/months/s_{sid2}/notes/{tid2}", json={"text": "یادداشت داخلی مخفی"})
    ok("C28. custom task accepts internal note", r.status_code == 200, r.get_data(as_text=True)[:160])
    payload = c.get(f"/api/c/{client_token}").get_json()
    public_sections = json.dumps(payload["sections"], ensure_ascii=False)

    def public_keys(value):
        if isinstance(value, dict):
            for k, v in value.items():
                yield k
                yield from public_keys(v)
        elif isinstance(value, list):
            for v in value:
                yield from public_keys(v)

    ok("C29. client projection hides notes and assignee ids",
       "یادداشت داخلی مخفی" not in public_sections and "member1" not in public_sections
       and not ({"who", "who_ids", "notes", "notes_n", "notes_seen"} & set(public_keys(payload["sections"]))), public_sections[:240])

    # An empty section is still a real section, and a custom project remains a
    # custom project even after its last section is removed.
    r = c.post(f"/api/projects/{pid}/sections", json={"name": "بخش خالی"})
    empty_sid = r.get_json()["section"]["id"]
    payload = c.get(f"/api/c/{client_token}").get_json()
    empty = next(s for s in payload["sections"] if s["id"] == empty_sid)
    ok("C30. empty section and custom flag in client payload", payload["custom"] is True and empty["tasks"] == [] and payload["months"] == [], payload)
    r = c.put(f"/api/projects/{pid}", json={"name": "  پروژهٔ تازه  "})
    renamed = next(p for p in A.load()["projects"] if p["id"] == pid)
    ok("C31. custom project rename preserves sections/monthless mode", r.status_code == 200 and renamed["name"] == "پروژهٔ تازه" and renamed["months"] == [] and len(renamed["sections"]) == 3, r.get_data(as_text=True)[:160])
    r = c.post(f"/api/projects/{pid}/months", json={})
    ok("C32. custom project cannot generate a month", r.status_code == 400 and next(p for p in A.load()["projects"] if p["id"] == pid)["months"] == [], r.status_code)

    # A legacy section without its cached pseudo-month field still resolves through
    # the same event APIs used by member ticks and Telegram callbacks.
    db = A.load()
    p2 = next(p for p in db["projects"] if p["id"] == pid)
    s2 = next(s for s in p2["sections"] if s["id"] == sid2)
    s2.pop("month", None)
    m2 = A._month(p2, "s_" + sid2)
    ev2 = A._event_of(db, p2, m2, tid2)
    ok("C33. legacy section container resolves", ev2 is not None and ev2["section"] == sid2, ev2)

    # Today's custom work participates in the existing member/manager digest paths.
    today = A.agenda.today()
    ds = A.fmt(today)
    r = c.post(f"/api/projects/{pid}/sections/{sid2}/tasks", json={
        "id": tid2, "title": "وظیفه دسته", "who": ["member1"], "date": ds,
    })
    db = A.load()
    db["settings"]["tracking_since"] = A.fmt(today - A.timedelta(days=30))
    db["settings"]["notify"]["digest"] = True
    db["settings"]["notify"]["digest_hour"] = 0
    A.save(db)
    lines = A.agenda.day_digest(db, today)
    ok("C34. custom task in day digest", r.status_code == 200 and any("وظیفه دسته" in line for line in lines), lines)
    due = A.NOTIFIER.due(db, A.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0))
    ok("C35. custom-only project produces digest, not month reminder",
       any(k.startswith("digest:") and "وظیفه دسته" in body for k, _, body, _ in due)
       and not any(k.startswith(f"plan:{pid}:") for k, *_ in due), due)
    mem = next(m for m in db["settings"]["team"] if m["id"] == "member1")
    text, items = A.team_message(db, mem, ds, "morning")
    ok("C36. custom task in member morning message", "وظیفه دسته" in text and any(x[2] == tid2 for x in items), text)
    r = c.post(f"/api/projects/{pid}/sections/{sid2}/tasks", json={
        "id": tid2, "title": "وظیفه دسته", "who": ["mgr"], "date": ds,
    })
    db = A.load()
    ok("C37. manager-owned custom task in manager digest queue", r.status_code == 200 and any(e["key"] == tid2 for e in A.manager_tasks(db, ds)), r.get_data(as_text=True)[:160])
    db = A.load()
    p2 = next(p for p in db["projects"] if p["id"] == pid)
    s2 = next(s for s in p2["sections"] if s["id"] == sid2)
    s2.setdefault("delays", {})[tid2] = {"by": "علی", "days": 2, "title": "وظیفه دسته", "resolved": False}
    A.save(db)
    lines = A.agenda.day_digest(db, today)
    ok("C38. custom delay names section instead of pseudo-month", any("بخش دسته‌ها" in line and "s_" not in line for line in lines), lines)
    index = (ROOT / "static" / "index.html").read_text(encoding="utf8")
    ok("C39. manager category editor sends atomic lifecycle changes", "category_updates" in index and "category_delete" in index and "data-cat-del" in index)

    # Telegram callbacks use the same pseudo-month container as the web APIs.  Stub
    # the network boundary: member tick, manager untick, and a late-callback move.
    r = c.post(f"/api/projects/{pid}/sections/{sid2}/tasks", json={
        "title": "کار تلگرام", "who": ["member1"], "date": ds,
    })
    callback_tid = r.get_json()["task"]["id"]
    db = A.load()
    db["settings"]["team"][0]["chat_id"] = "member-chat"
    db["settings"]["notify"]["bot"].update({"enabled": True, "provider": "telegram", "token": "test", "chat_id": "manager-chat"})
    A.save(db)
    answers, deliveries = [], []
    fake_tg = SimpleNamespace(
        answer_callback=lambda cfg, cid, *args: answers.append((cid, args)),
        send_text=lambda *args, **kwargs: {"message_id": 77},
        edit_markup=lambda *args, **kwargs: None,
        buttons=lambda rows: {"inline_keyboard": rows},
        config=lambda settings: {"token": "test"},
    )
    with patch.object(A, "tg", fake_tg), \
         patch.object(A.NOTIFIER, "deliver", lambda *args: deliveries.append(args)), \
         patch.object(A.NOTIFIER, "url", lambda path="": "https://example.invalid/"):
        A.team_callback({}, {"id": "cb-tick"}, ["tk", pid, "s_" + sid2, callback_tid, "d"],
                        {"id": "member-chat"}, {"message_id": 77})
        ticked = next(e for e in A.agenda.custom_events(A.load()) if e["key"] == callback_tid)
        ok("C40. Telegram custom member tick", ticked["done"] is True, ticked)
        A.team_callback({}, {"id": "cb-untick"}, ["tk", pid, "s_" + sid2, callback_tid, "u"],
                        {"id": "manager-chat"}, {"message_id": 77})
        unticked = next(e for e in A.agenda.custom_events(A.load()) if e["key"] == callback_tid)
        ok("C41. Telegram custom manager untick", unticked["done"] is False, unticked)
        old_date = unticked["date"]
        A.team_callback({}, {"id": "cb-late"}, ["tl", pid, "s_" + sid2, callback_tid, "1"],
                        {"id": "member-chat"}, {"message_id": 77})
        moved = next(e for e in A.agenda.custom_events(A.load()) if e["key"] == callback_tid)
        ok("C42. Telegram custom late callback moves task", moved["date"] != old_date and bool(deliveries), moved)
        ok("C43. custom late notification names section", deliveries and "بخش دسته‌ها" in deliveries[-1][2] and "s_" not in deliveries[-1][2], deliveries[-1][2] if deliveries else "")

    # Hand-written/legacy sections may use category names and a single assignee
    # string instead of the normalized ids/list.  Renaming must retain that task.
    db = A.load()
    p2 = next(p for p in db["projects"] if p["id"] == pid)
    p2.setdefault("sections", []).append({
        "id": "legacysec", "name": "بخش قدیمی", "categories": ["مشتری", "قرارداد"],
        "tasks": [{"id": "legacytask", "title": "کار قدیمی", "who": "member1", "date": ds, "category": "مشتری"}],
    })
    A.save(db)
    legacy_event = next(e for e in A.agenda.custom_events(A.load()) if e["key"] == "legacytask")
    ok("C44. legacy category and assignee normalize", legacy_event["category_name"] == "مشتری" and legacy_event["owner"] == "علی", legacy_event)
    r = c.put(f"/api/projects/{pid}/sections/legacysec/categories/c1", json={"name": "مشتری ویژه"})
    legacy_task = next(t for p in A.load()["projects"] if p["id"] == pid for s in p["sections"] if s["id"] == "legacysec" for t in s["tasks"] if t["id"] == "legacytask")
    legacy_event = next(e for e in A.agenda.custom_events(A.load()) if e["key"] == "legacytask")
    ok("C45. legacy name follows category rename", r.status_code == 200 and legacy_task["category"] == "c1" and legacy_event["category_name"] == "مشتری ویژه", r.get_data(as_text=True)[:160])
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\ncustom: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
