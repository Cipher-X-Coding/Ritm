"""
Reality layer on top of the engine.

A month's plan is generated deterministically by engine.build_plan. When reality differs
("the recording slipped 2 days"), the user moves ONE task; this module moves everything
that depends on it — and only what must move:

  • tasks attached to a moved task travel with it (recording -> reminder, feedback, roughcut;
    publish -> its send-file and trial; analysis meeting -> its reminder)
  • downstream constraints are then re-satisfied by pushing later only, never earlier:
        roughcut -> edits of that recording's contents (one edit per day, in order)
        edit -> send file (next day at the earliest) -> publish (send + 2) -> trial (publish + 1)
        publishes stay in order, one per day
        publish -> report (publish + 1) -> analysis meeting (report + 1, never on Friday)
        last publish -> planning (10 days before it) -> next month start
With no moves, the output is identical to the engine's (verified in tests).
"""
import re
from datetime import timedelta

import engine
from engine import fmt, parse_jdate, date_info, is_friday

ATTACHED = {
    "rec": ["remind", "feedback", "rough1", "rough2"],    # r{R}.rec
}


def _attached(key):
    m = re.fullmatch(r"r(\d)\.rec", key)
    if m:
        return [f"r{m[1]}.{x}" for x in ATTACHED["rec"]]
    m = re.fullmatch(r"pub\.(\d+)", key)
    if m:
        return [f"send.{m[1]}", f"trial.{m[1]}"]
    m = re.fullmatch(r"meet\.(\d+)", key)
    if m:
        return [f"rep.{m[1]}.remind"]
    return []


def movable(key):
    """Recordings, meetings must stay off Fridays; every task can be moved."""
    return bool(key)


def no_friday(key):
    return bool(re.fullmatch(r"r\d\.rec|meet\.\d+", key))


def apply(tasks, summary, shifts, rule="continuous"):
    """
    tasks/summary: output of engine.build_plan. shifts: {task_key: 'YYYY.MM.DD'} (explicit user moves).
    Returns (tasks, summary, changes, warnings). Input objects are not mutated.
    """
    tasks = [dict(t) for t in tasks]
    by = {t["key"]: t for t in tasks}
    orig = {k: t["date"] for k, t in by.items()}
    date = dict(orig)
    shifts = {k: v for k, v in (shifts or {}).items() if k in by}

    # 1. explicit moves (+ the tasks that travel with them)
    explicit = {k: parse_jdate(v) for k, v in shifts.items()}
    for k, d in explicit.items():
        delta = d - orig[k]
        for a in _attached(k):
            if a in date and a not in explicit:
                date[a] = orig[a] + delta
    date.update(explicit)

    n = summary["contents"]
    n_rec = summary["recordings"]
    half = (n + 1) // 2 if n_rec == 2 else n
    group = lambda i: 1 if i <= half else 2
    one = timedelta(days=1)

    def push(k, at_least):
        if k in date and date[k] < at_least and k not in explicit:
            date[k] = at_least

    # 2. downstream constraints (push later only)
    for R in range(1, n_rec + 1):
        rk = f"r{R}.rec"
        for k in ("feedback", "rough1", "rough2"):          # keep the engine's original gap to the recording
            push(f"r{R}.{k}", date[rk] + (orig[f"r{R}.{k}"] - orig[rk]))
        push(f"r{R}.rough2", date[f"r{R}.rough1"] + one)
    for i in range(1, n + 1):
        push(f"edit.{i}", date[f"r{group(i)}.rough2"] + one)
        if i > 1:
            push(f"edit.{i}", date[f"edit.{i - 1}"] + one)
    for i in range(1, n + 1):
        push(f"send.{i}", date[f"edit.{i}"] + one)
        push(f"pub.{i}", date[f"send.{i}"] + 2 * one)
        if i > 1:
            push(f"pub.{i}", date[f"pub.{i - 1}"] + one)
        push(f"trial.{i}", date[f"pub.{i}"] + one)
    for k in list(date):
        m = re.fullmatch(r"rep\.(\d+)", k)
        if not m:
            continue
        c = int(m[1])
        push(k, date[f"pub.{c}"] + one)
        push(f"{k}.remind", date[k])
        mk = f"meet.{c}"
        if mk in date:
            push(mk, date[k] + one)
            if is_friday(date[mk]) and date[mk] != orig[mk] and mk not in explicit:
                date[mk] += one
    last_pub = date[f"pub.{n}"]
    push("planning", last_pub - timedelta(days=10))

    # 3. write back + texts that quote dates
    replace = {fmt(orig[k]): fmt(date[k]) for k in (f"r{R}.rec" for R in range(1, n_rec + 1)) if date[k] != orig[k]}
    if last_pub != orig[f"pub.{n}"]:
        replace[fmt(orig[f"pub.{n}"])] = fmt(last_pub)
    for t in tasks:
        t["date"] = date[t["key"]]
        if replace and t["key"] in ("d0.call", "planning"):
            for a, b in replace.items():
                t["desc"] = t["desc"].replace(a, b)
            if t["key"] == "d0.call":
                for R in range(1, n_rec + 1):
                    k = f"r{R}.rec"
                    if date[k] != orig[k]:
                        t["desc"] = t["desc"].replace(f"{fmt(date[k])} ({engine.wd(orig[k])})",
                                                      f"{fmt(date[k])} ({engine.wd(date[k])})")
            if t["key"] == "planning" and last_pub != orig[f"pub.{n}"]:
                t["desc"] = re.sub(r"روز \d+ پروژه", f"روز {(last_pub - parse_jdate(summary['start']['date'])).days + 1} پروژه",
                                   t["desc"])
        if t["key"] in explicit and t["desc"] in (engine.FRI_REC, engine.FRI_ANA):
            t["desc"] = ""                                      # no longer the Friday auto-move
    tasks.sort(key=lambda t: (t["date"].togregorian(), t["seq"]))

    changes = [{"key": t["key"], "title": t["title"].rsplit(" | ", 1)[0],
                "from": fmt(orig[t["key"]]), "to": fmt(t["date"]), "explicit": t["key"] in explicit,
                "days": (t["date"] - orig[t["key"]]).days}
               for t in tasks if t["date"] != orig[t["key"]]]

    # 4. summary
    s = dict(summary)
    start = parse_jdate(summary["start"]["date"])
    s["first_publish"] = date_info(date["pub.1"])
    s["last_publish"] = {**date_info(last_pub), "day": (last_pub - start).days + 1}
    gap = (parse_jdate(summary["next01_publish"]["date"]) - orig[f"pub.{n}"]).days
    next01 = last_pub + timedelta(days=gap)
    offset = engine.FIRST_PUBLISH_DAY - 1 if rule == "continuous" else 8
    s["next01_publish"] = date_info(next01)
    s["next_start"] = date_info(next01 - timedelta(days=offset))
    s["end"] = date_info(next01 - timedelta(days=offset + 1))
    s["planning"] = date_info(date["planning"])
    s["recording_sessions"] = [
        {**r, **date_info(date[f"r{k + 1}.rec"]),
         "moved": r["moved"] and f"r{k + 1}.rec" not in explicit,
         "shifted": date[f"r{k + 1}.rec"] != orig[f"r{k + 1}.rec"]}
        for k, r in enumerate(summary["recording_sessions"])]
    meets = sorted(k for k in date if k.startswith("meet."))
    meets.sort(key=lambda k: int(k.split(".")[1]))
    s["analysis_meetings"] = [
        {**m, **date_info(date[k]), "moved": m["moved"] and date[k] == orig[k],
         "shifted": date[k] != orig[k]}
        for m, k in zip(summary["analysis_meetings"], meets)]
    s["rows"] = len(tasks)
    s["shifted"] = bool(changes)

    warnings = []
    for i in range(1, n + 1):
        if not date[f"edit.{i}"] < date[f"send.{i}"]:
            code = f"{summary['month']}{i:02d}"
            warnings.append(f"ادیت محتوای {code} ({fmt(date[f'edit.{i}'])}) دیرتر از ارسال فایل اون "
                            f"({fmt(date[f'send.{i}'])}) است.")
    for k in explicit:
        if no_friday(k) and is_friday(date[k]):
            warnings.append(f"«{by[k]['title'].rsplit(' | ', 1)[0]}» روز جمعه قرار گرفته.")
    return tasks, s, changes, warnings
