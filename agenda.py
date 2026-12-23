"""
Cross-project agenda: every task of every generated month, classified into kinds,
plus capacity conflicts (e.g. two recording sessions on the same day).
Tasks are regenerated deterministically from each month's stored parameters,
so the agenda always matches the Excel files exactly.
"""
import json
import re
from datetime import timedelta

import jdatetime

import engine
import reflow
from engine import fmt, parse_jdate

# kind -> (label, plural label, key event?)
KINDS = {
    "recording": ("جلسه ضبط", "جلسه‌های ضبط", True),
    "meeting":   ("جلسه تحلیل", "جلسه‌های تحلیل", True),
    "publish":   ("انتشار", "انتشارها", True),
    "report":    ("گزارش عملکرد", "گزارش‌ها", True),
    "planning":  ("برنامه‌ریزی ماه جدید", "برنامه‌ریزی", True),
    "send":      ("ارسال فایل ادیت", "ارسال فایل", True),
    "calendar":  ("تقویم محتوایی", "تقویم محتوایی", True),
    "design":    ("طراحی فایل سناریو", "طراحی", False),
    "scenario":  ("سناریونویسی", "سناریونویسی", False),
    "roughcut":  ("رافکات", "رافکات", False),
    "edit":      ("ادیت", "ادیت", False),
    "trial":     ("تریال", "تریال", False),
    "call":      ("تماس و پیگیری", "تماس‌ها", False),
    "internal":  ("کار داخلی", "کارهای داخلی", False),
    "custom":    ("کار سفارشی", "کارهای سفارشی", False),
}
# «کارهای داخلی مجموعه»: tasks that belong to no month plan (office errands, follow-ups, a project's side jobs).
# They live in db["internal"] and travel as ordinary events with this pseudo project / month id.
IN_PID = "_in"
IN_NAME = "کارهای داخلی مجموعه"
OFFICE = "دفتر"
SECTION_PREFIX = "s_"


def section_month(sid):
    """A custom section travels through the existing task APIs as a month-shaped container."""
    return SECTION_PREFIX + str(sid)
TAG_KIND = {"ضبط": "recording", "جلسه": "meeting", "گزارش": "report", "برنامه‌ریزی": "planning",
            "ادیت": "edit", "رافکات": "roughcut", "سناریونویسی": "scenario", "تماس": "call"}
_CODE = re.compile(r"محتوای (\d{4})")


def clean_time(value, strict=False):
    """Return a task's optional ``HH:MM`` clock time.

    The web time input and hand-written/legacy data can both contain Persian
    digits or a one-digit hour. Invalid legacy values are treated as "no time"
    so one bad old value never hides a task; API writes use ``strict=True`` and
    get a validation error instead of silently losing the input.
    """
    if isinstance(value, dict):
        value = value.get("time") or value.get("value") or ""
    s = str(value or "").translate(engine._FA_DIGITS).strip()
    if not s:
        return ""
    match = re.fullmatch(r"(\d{1,2})\s*[:.]\s*(\d{1,2})(?::(\d{1,2}))?", s)
    if match:
        hour, minute = int(match[1]), int(match[2])
        seconds = int(match[3]) if match[3] is not None else 0
        if hour <= 23 and minute <= 59 and seconds <= 59 and not (strict and match[3] is not None):
            return f"{hour:02d}:{minute:02d}"
    if strict:
        raise ValueError("ساعت باید بین ۰۰:۰۰ تا ۲۳:۵۹ باشد.")
    return ""


_cache = {}



# «روند»: each task's running log (what the person did, the manager's replies). The last THREAD_SHOWN go out with
# the task; «unread» = words from the team the manager has not opened yet.
THREAD_SHOWN = 60


def by_mgr(n):
    return n.get("who") == "mgr" or n.get("by") == "مدیر"


def unread_for(notes, seen, me=None):
    """me=None: the manager's view. me=(id, name): a member's view (anything not written by them)."""
    seen = str(seen or "")
    def other(n):
        if n.get("kind") == "move":
            return False
        if me is None:
            return not by_mgr(n)
        return n.get("who") != me[0] and n.get("by") != me[1]
    return sum(1 for n in notes if other(n) and str(n.get("at") or "") > seen)


def _thread(ev, m, key):
    lst = m["notes"][key]
    ev["notes"] = lst[-THREAD_SHOWN:]
    ev["notes_n"] = len(lst)
    seen = (m.get("notes_seen") or {}).get(key)
    ev["notes_seen"] = seen or ""
    ev["unread"] = unread_for(lst, seen)

def classify(t):
    tag, title = t["tag"], t["title"]
    if tag == "انتشار":
        return "trial" if title.startswith("تریال") else "publish"
    if tag == "ارسال فایل":
        if title.startswith("ارسال فایل ادیت"):
            return "send"
        if "تقویم محتوایی" in title:
            return "calendar"
        return "design"
    return TAG_KIND.get(tag, "call")


def month_params(p, m):
    prm = m.get("params") or {}
    return {
        "name": m["name"], "start": m["start"], "month": m["month"],
        "package": prm.get("package", p["package"]),
        "contents": m.get("contents") or p["contents"],
        "reels_between": prm.get("reels_between", p["reels_between"]),
        "recordings": prm.get("recordings", p["recordings"]),
        "lead": prm.get("lead", 0),
        "edit": prm.get("edit", "cycle"),          # months built before the daily-edit rule keep their dates
    }


def month_plan(db, p, m, shifts=None):
    """(tasks, summary, changes, warnings) of a month, with the user's moves applied (or `shifts` if given)."""
    shifts = (m.get("shifts") or {}) if shifts is None else shifts
    rule = db["settings"].get("rule", "continuous")
    key = (p["id"], m["month"], m.get("created"), m["start"], m["name"], json.dumps(shifts, sort_keys=True))
    if key not in _cache:
        tasks, summary, warnings = engine.build_plan(month_params(p, m), rule)
        changes = []
        if shifts:
            tasks, summary, changes, w2 = reflow.apply(tasks, summary, shifts, rule)
            warnings = [w for w in warnings if not w.startswith("ادیت محتوای")] + w2
        _cache[key] = (tasks, summary, changes, warnings)
        if len(_cache) > 400:
            _cache.pop(next(iter(_cache)))
    return _cache[key]


def month_tasks(db, p, m):
    tasks, summary, _, _ = month_plan(db, p, m)
    return tasks, summary


def month_events(db, p, m, plan=None):
    tasks, summary = (plan[0], plan[1]) if plan else month_tasks(db, p, m)
    done = m.get("done") or {}
    done_by = m.get("done_by") or {}
    titles = m.get("titles") or {}
    shifted = m.get("shifts") or {}
    rec_codes = [r["codes"] for r in summary.get("recording_sessions", [])]
    crew = crew_of(db, m)
    team = db["settings"].get("team") or []
    times = m.get("times") or {}
    if not isinstance(times, dict):
        times = {}
    out, rec_i = [], 0
    for t in tasks:
        kind = classify(t)
        base = t["title"].rsplit(" | ", 1)[0]
        code = _CODE.search(base)
        ev = {
            "date": fmt(t["date"]), "pid": p["id"], "project": p["name"], "month": m["month"],
            "kind": kind, "title": base, "owner": t["owner"], "desc": t["desc"] or "",
            "time": clean_time(times.get(t.get("key", ""))),
            "code": code.group(1) if code else "",
            "ctype": "اسلاید" if "اسلایدی" in base else ("ریل" if code else ""),
            "key": t.get("key", ""), "done": t.get("key", "") in done, "shifted": t.get("key", "") in shifted,
        }
        if ev["key"] and team:
            roles = roles_of(ev["owner"])
            c = {r: crew[r] for r in roles if r in crew}
            if c:
                ev["crew"] = c
            ids = [i for r in roles for i in (c[r] if r in c else [t["id"] for t in team if r in (t.get("roles") or [])])]
            names = {t["id"]: t["name"] for t in team}
            who = list(dict.fromkeys(names[i] for i in ids if i in names))
            if who:
                ev["who"] = who
        if ev["done"] and done_by.get(ev["key"]):
            ev["done_by"] = done_by[ev["key"]]
        if ev["done"]:
            ev["done_at"] = str(done.get(ev["key"]) or "")
        ev["made_at"] = str(m.get("created") or "")          # who put this task in the plan, and when (day + hour)
        ev["made_by"] = str(m.get("created_by") or "")
        if (m.get("notes") or {}).get(ev["key"]):
            _thread(ev, m, ev["key"])
        if (m.get("attach") or {}).get(ev["key"]):
            ev["attach"] = m["attach"][ev["key"]]
        dl = (m.get("delays") or {}).get(ev["key"])
        if dl and not dl.get("resolved") and not ev["done"]:
            ev["delay"] = {k: dl.get(k) for k in ("by", "days", "to", "reason", "at")}
        if ev["code"] and titles.get(ev["code"]):
            ev["ctitle"] = titles[ev["code"]]
        if kind == "recording":
            ev["codes"] = rec_codes[rec_i] if rec_i < len(rec_codes) else ""
            ev["moved"] = bool(t["desc"])
            rec_i += 1
        if kind == "report":
            ev["detail"] = t["desc"].replace("گزارش عملکرد محتوا های ", "محتواهای ")
        out.append(ev)
    return out


def internal_events(db):
    """Every internal task as an event: assigned to people by id (not by role), linked to a project or to the office."""
    st = db.get("internal") or {}
    team = {t["id"]: t for t in db["settings"].get("team") or []}
    pn = {p["id"]: p["name"] for p in db["projects"]}
    done, done_by = st.get("done") or {}, st.get("done_by") or {}
    out = []
    for t in st.get("tasks") or []:
        k = t["id"]
        ids = [i for i in t.get("who") or [] if i in team]
        names = [team[i]["name"] for i in ids] + (["مدیر"] if "mgr" in (t.get("who") or []) else [])
        link = t.get("link") or ""
        lname = pn.get(link) or OFFICE
        ev = {"date": t["date"], "pid": IN_PID, "project": lname, "month": IN_PID, "kind": "internal",
              "title": t["title"], "owner": "، ".join(names), "desc": t.get("desc") or "", "time": clean_time(t.get("time")),
              "code": "", "ctype": "",
              "key": k, "done": k in done, "shifted": False, "who_ids": ids, "link": link if link in pn else "",
              "group": IN_NAME, "rep": t.get("rep") or "", "by": t.get("by") or "",
              "made_by": t.get("by") or "", "made_at": t.get("at") or ""}
        if names:
            ev["who"] = names
        if ev["done"] and done_by.get(k):
            ev["done_by"] = done_by[k]
        if ev["done"]:
            ev["done_at"] = str(done.get(k) or "")
        if (st.get("notes") or {}).get(k):
            _thread(ev, st, k)
        dl = (st.get("delays") or {}).get(k)
        if dl and not dl.get("resolved") and not ev["done"]:
            ev["delay"] = {x: dl.get(x) for x in ("by", "days", "to", "reason", "at")}
        out.append(ev)
    return out


def custom_categories(section):
    """The category list used by both the agenda and the read-only client projection.

    Older hand-written section data may not have a general category (or may have
    categories without ids).  Keep those categories usable and give the client a
    stable general category instead of dropping the task into an unnamed group.
    """
    values = section.get("categories") or []
    if isinstance(values, str):
        values = re.split(r"[،,\n]", values)
    if not isinstance(values, list):
        values = []
    out, seen = [], set()
    for i, value in enumerate(values):
        if isinstance(value, dict):
            cid, name = str(value.get("id") or ""), str(value.get("name") or "").strip()
        else:
            cid, name = "", str(value or "").strip()
        if not name:
            continue
        if not cid:
            cid = "general" if name.casefold() == "عمومی" else f"c{i + 1}"
        if cid in seen:
            continue
        seen.add(cid)
        out.append({"id": cid, "name": name})
    if not any(c["id"] == "general" for c in out):
        out.insert(0, {"id": "general", "name": "عمومی"})
    return out


def custom_category(section, task):
    """Resolve a task's category, falling back to its existing/general category."""
    cats = custom_categories(section)
    by_id = {c["id"]: c for c in cats}
    raw_value = task.get("category")
    if isinstance(raw_value, dict):
        raw_value = raw_value.get("id") or raw_value.get("name") or ""
    raw = str(raw_value or "").strip()
    cat = by_id.get(raw)
    if cat is None and raw:
        cat = next((c for c in cats if c["name"].casefold() == raw.casefold()), None)
    cat = cat or by_id["general"]
    return cat["id"], cat["name"]


def custom_events(db):
    """Named sections inside a project, independent of its generated months.

    A section is stored on its project as ``sections: [{id, name, categories, tasks,
    done, done_by, notes, delays}]``.  Each task has the same completion metadata as an
    internal task, so the existing member/team tick and note flows can use it unchanged.
    The pseudo-month id is only an API/router detail; it is never put in ``projects[].months``.
    """
    team = {t["id"]: t for t in db["settings"].get("team") or []}
    out = []
    for p in db.get("projects") or []:
        for s in p.get("sections") or []:
            sid = str(s.get("id") or "")
            if not sid:
                continue
            month = section_month(sid)
            done, done_by = s.get("done") or {}, s.get("done_by") or {}
            for t in s.get("tasks") or []:
                k = str(t.get("id") or "")
                if not k or not t.get("date"):
                    continue
                raw_who = t.get("who") or []
                if isinstance(raw_who, str):
                    raw_who = [raw_who]
                elif not isinstance(raw_who, (list, tuple)):
                    raw_who = []
                raw_who = [str(i) for i in raw_who]
                ids = [i for i in raw_who if i in team]
                names = [team[i]["name"] for i in ids]
                if "mgr" in raw_who:
                    names.append("مدیر")
                cat, cat_name = custom_category(s, t)
                ev = {
                    "date": t["date"], "pid": p["id"], "project": p["name"], "month": month,
                    "kind": "custom", "title": t["title"], "owner": "، ".join(names),
                    "desc": t.get("desc") or "", "time": clean_time(t.get("time")), "code": "", "ctype": "", "key": k,
                    "done": k in done, "shifted": False, "who_ids": ids, "link": p["id"],
                    "group": s.get("name") or "", "section": sid, "section_name": s.get("name") or "",
                    "category": cat, "category_name": cat_name,
                    "rep": "", "by": t.get("by") or "", "made_by": t.get("by") or "",
                    "made_at": t.get("at") or "",
                }
                if names:
                    ev["who"] = names
                if ev["done"] and done_by.get(k):
                    ev["done_by"] = done_by[k]
                if ev["done"]:
                    ev["done_at"] = str(done.get(k) or "")
                if (s.get("notes") or {}).get(k):
                    _thread(ev, s, k)
                dl = (s.get("delays") or {}).get(k)
                if dl and not dl.get("resolved") and not ev["done"]:
                    ev["delay"] = {x: dl.get(x) for x in ("by", "days", "to", "reason", "at")}
                out.append(ev)
    return out


def all_events(db):
    evs = []
    for p in db["projects"]:
        for m in p["months"]:
            try:
                evs.extend(month_events(db, p, m))
            except engine.PlanError:
                continue
    evs.extend(internal_events(db))
    evs.extend(custom_events(db))
    evs.sort(key=lambda e: (e["date"], e.get("time") or "", e["project"]))
    return evs


def capacity(db):
    c = db["settings"].get("capacity") or {}
    return {"recording": int(c.get("recording", 1) or 1), "meeting": int(c.get("meeting", 2) or 2)}


def conflicts(db, events=None):
    """Days where recordings / analysis meetings across projects exceed the daily capacity."""
    events = all_events(db) if events is None else events
    cap = capacity(db)
    by = {}
    for e in events:
        if e["kind"] in cap:
            by.setdefault((e["date"], e["kind"]), []).append(e)
    out = []
    for (date, kind), items in sorted(by.items()):
        if len(items) > cap[kind]:
            d = parse_jdate(date)
            names = [i["project"] for i in items]
            label = "جلسه ضبط" if kind == "recording" else "جلسه تحلیل"
            out.append({
                "date": date, "weekday": engine.wd(d), "kind": kind,
                "severity": "high" if kind == "recording" else "medium",
                "count": len(items), "capacity": cap[kind],
                "projects": names,
                "items": [{"pid": i["pid"], "project": i["project"], "month": i["month"],
                           "codes": i.get("codes", ""), "key": i.get("key", "")} for i in items],
                "text": f"{_fa_count(len(items))} {label} هم‌زمان: {'، '.join(names)}",
            })
    return out


def _fa_count(n):
    return {2: "دو", 3: "سه", 4: "چهار", 5: "پنج"}.get(n, str(n))


def today():
    return jdatetime.date.today()


def nice(d):
    return f"{d.day} {jdatetime.date.j_months_fa[d.month - 1]}"


KEY_KINDS = ("recording", "meeting", "publish", "send", "report", "planning", "calendar")


def day_digest(db, d=None, events=None):
    """Plain-text summary of key events of a day (used by notifications)."""
    d = d or today()
    events = all_events(db) if events is None else events
    ds = fmt(d)
    day = [e for e in events if e["date"] == ds]
    lines = []

    def grp(kind, fmt_item):
        items = [e for e in day if e["kind"] == kind]
        if items:
            lines.append(f"{ICON[kind]} {KINDS[kind][0]}: " + "، ".join(fmt_item(e) for e in items))

    grp("recording", lambda e: e["project"])
    grp("publish", lambda e: f"{e['project']} ({e['code']})")
    grp("send", lambda e: f"{e['project']} ({e['code']})")
    grp("report", lambda e: e["project"])
    grp("meeting", lambda e: e["project"])
    grp("planning", lambda e: e["project"])
    grp("calendar", lambda e: e["project"])
    grp("custom", lambda e: f"{e['title']} · {e['project']}")
    soon = [c for c in conflicts(db, events) if ds <= c["date"] <= fmt(d + timedelta(days=7))]
    for c in soon:
        lines.append(f"⚠️ {nice(parse_jdate(c['date']))}: {c['text']}")
    # client asked for changes and nobody has handled it yet
    for p in db["projects"]:
        for m in p["months"][-2:]:
            ap = m.get("approval") or {}
            if ap.get("status") == "changes_requested" and not ap.get("resolved"):
                lines.append(f"✏️ {p['name']} — درخواست تغییر تقویم ماه {m['month']}: «{ap.get('note') or '…'}»")
    # team members who said a task will be late (via the bot) and the PM hasn't moved it yet
    for p in db["projects"]:
        for m in p["months"][-2:]:
            for k, dl in (m.get("delays") or {}).items():
                if not dl.get("resolved"):
                    lines.append(f"⏰ {dl.get('by', '')}: «{dl.get('title', k)}» ({p['name']}) "
                                 + (f"{dl['days']} روز عقب می‌افتد" if dl.get("days") else "عقب افتاده"))
    # Named-section delays use the same manager digest, but name the section rather
    # than exposing the pseudo-month router id.
    for p in db["projects"]:
        for s in p.get("sections") or []:
            tasks = {str(t.get("id") or ""): t for t in s.get("tasks") or []}
            for k, dl in (s.get("delays") or {}).items():
                if dl.get("resolved"):
                    continue
                title = dl.get("title") or (tasks.get(str(k)) or {}).get("title") or k
                lines.append(f"⏰ {dl.get('by', '')}: «{title}» ({p['name']} · {s.get('name') or 'بخش سفارشی'}) "
                             + (f"{dl['days']} روز عقب می‌افتد" if dl.get("days") else "عقب افتاده"))
    # key tasks from earlier days that were never ticked (only since tracking started)
    since = db["settings"].get("tracking_since") or ds
    od = [e for e in events if (e["kind"] in KEY_KINDS or e["kind"] == "custom") and not e.get("done")
          and max(since, fmt(d - timedelta(days=14))) <= e["date"] < ds]
    if od:
        lines.append(f"⏳ {len(od)} کار از روزهای قبل هنوز تیک «انجام شد» نخورده")
    return lines


ICON = {"recording": "🎬", "publish": "📤", "send": "📨", "report": "📊", "meeting": "🤝",
        "planning": "🗓", "calendar": "🖼", "design": "✏️", "scenario": "✍️", "roughcut": "🎞",
        "edit": "✂️", "trial": "🔁", "call": "📞", "internal": "📌", "custom": "🗂"}


def roles_of(owner):
    """'ادیتور، مدیرپروژه' -> ['ادیتور', 'مدیرپروژه']"""
    return [r.strip() for r in re.split(r"[،,]", owner or "") if r.strip()]


ROLES = ["مدیرپروژه", "سناریونویس", "گرافیست", "پشتیبان", "فیلمبردار", "دستیار فیلمبردار",
         "مسئول رافکات", "ادیتور", "ادیتور اسلایدی", "ادمین انتشار", "مسئول جلسات"]


def crew_of(db, m):
    """The people picked for this month, per role: {role: [member ids]}. Only people still in the team with that role;
    a role nobody was picked for is done by everyone who has it."""
    team = {t["id"]: t for t in db["settings"].get("team") or []}
    out = {}
    for r, ids in (m.get("crew") or {}).items():
        keep = [i for i in ids or [] if i in team and r in (team[i].get("roles") or [])]
        if keep:
            out[r] = keep
    return out


def is_mine(member, e):
    """A task is someone's when they have one of its roles and, if the month has a crew for that role, they are in it."""
    if not e.get("key"):
        return False
    if e.get("kind") in ("internal", "custom"):     # named-section tasks are given to people, not roles
        return member.get("id") in (e.get("who_ids") or [])
    mine, crew = set(member.get("roles") or []), e.get("crew") or {}
    return any(r in mine and (r not in crew or member.get("id") in crew[r]) for r in roles_of(e.get("owner")))


def member_tasks(events, member, ds, include_done=False):
    """Tasks of one day that are this member's (role + the month's crew)."""
    return [e for e in events if e["date"] == ds and (include_done or not e.get("done")) and is_mine(member, e)]
