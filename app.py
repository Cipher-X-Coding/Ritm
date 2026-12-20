"""
ریتم — پلتفرم برنامه‌ریزی پروژه‌ها (خروجی Excel برای میزیتو)
Run:  python3 app.py   (serves on 0.0.0.0:8000)
"""
import html
import json
import urllib.parse
import os
import re
import shutil
import threading
import sys
import time
import uuid
from datetime import datetime, timedelta

# bundled offline libraries (vendor/) take precedence, so no pip/internet is needed
_VENDOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor")
if os.path.isdir(_VENDOR):
    sys.path.insert(0, _VENDOR)

from flask import Flask, Response, jsonify, request, send_from_directory, abort, send_file

import engine
import vmeta
from engine import PlanError, parse_jdate, fmt, date_info
import agenda
import notifier
import tgvideo
import telegram_bot as tg
import voice
import og
import chat as chat_mod
import reflow
import remote
import texts
import webpush
import tgapp
from texts import t as T


def _mention(text, who, user):
    """Telegram «text_mention» for the client's name wherever it now sits in an (editable) text."""
    if not (user or {}).get("id") or not who or who not in text:
        return None
    return [{"type": "text_mention", "offset": tg.utf16_len(text[:text.index(who)]), "length": tg.utf16_len(who), "user": user}]

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("MIZITO_DATA_DIR") or BASE
DATA = os.path.join(DATA_DIR, "data", "projects.json")
FILES = os.path.join(DATA_DIR, "files")
VOICES = os.path.join(FILES, "voices")                  # clients' spoken change requests (kept in backups)
VIDEOS = os.path.join(DATA_DIR, "data", "videos")      # edits waiting for the client; gone after approval (never in backups)
os.makedirs(os.path.dirname(DATA), exist_ok=True)
os.makedirs(FILES, exist_ok=True)

app = Flask(__name__, static_folder=os.path.join(BASE, "static"), static_url_path="/static")
_lock = threading.Lock()


# ----------------------------------------------------------------- storage
DEFAULT_SETTINGS = {
    "rule": "continuous",
    "capacity": {"recording": 1, "meeting": 2},
    "notify": {"desktop": True, "digest": True, "digest_hour": 8,
               "bot": {"enabled": False, "provider": "bale", "token": "", "chat_id": ""}},
    "brand": {"name": "", "contact": "", "color": "#0b7a52", "logo": ""},
    "telegram": {"token": "", "proxy": ""},
    "tracking_since": "",
    "fresh_start_at": "",
    "team": [],
    "team_notify": {"enabled": True, "morning": 9, "evening": 18},
    "devices": [],
    "reports": [],
    "dismissed": {},
    "remote": {"enabled": False},
    "client_notify": {"enabled": True, "published": True, "reports": True, "recording": True, "changes": True, "hour": 11},
    "moved_to": "",
    "my_roles": [],          # roles the manager does himself: their tasks are his, never «بی‌صاحب»
}


def _merge(defaults, value):
    if not isinstance(defaults, dict):
        return value if value is not None else (list(defaults) if isinstance(defaults, list) else defaults)
    value = value if isinstance(value, dict) else {}
    out = {k: _merge(v, value.get(k)) for k, v in defaults.items()}
    out.update({k: v for k, v in value.items() if k not in defaults})
    return out


CODE_FORMAT = "mmnn"            # content codes: month then number («0703» = content 3 of month 7). A short-lived build wrote «0307» («nnmm»)
_CODE_TOKEN = re.compile(r"(?<![\d.:/-])(\d{4})(?![\d.:/-])")


def _old_code(month, code):
    """Month-aware: in month 07 a «nnmm» code is «NN07» (NN ≠ 07) and becomes «07NN». Returns the fixed code or None."""
    code = str(code)
    return code[2:] + code[:2] if len(code) == 4 and code.isdigit() and code[2:] == month and code[:2] != month else None


def _migrate_codes(db):
    """One time, only for data written by the «nnmm» build: «NNMM» → «MMNN» everywhere it is stored per month."""
    def conv_str(month, t):
        return _CODE_TOKEN.sub(lambda mt: _old_code(month, mt.group(1)) or mt.group(1), t)

    def conv_deep(month, o):
        if isinstance(o, str):
            return conv_str(month, o)
        if isinstance(o, list):
            return [conv_deep(month, x) for x in o]
        if isinstance(o, dict):
            return {k: conv_deep(month, v) for k, v in o.items()}
        return o
    for p in db.get("projects") or []:
        for m in p.get("months") or []:
            month = str(m.get("month") or "")
            if len(month) != 2:
                continue
            for k in ("titles", "scenarios", "videos", "shot", "client_comments"):
                if isinstance(m.get(k), dict):
                    m[k] = {(_old_code(month, c) or c): v for c, v in m[k].items()}
            for k in ("summary", "warnings", "changes"):
                if k in m:
                    m[k] = conv_deep(month, m[k])
    db["code_format"] = CODE_FORMAT
    return db


def load():
    if not os.path.exists(DATA):
        db = {"settings": {}, "projects": []}
    else:
        with open(DATA, encoding="utf-8") as f:
            db = json.load(f)
    if db.get("code_format") == "nnmm":            # only that build's data needs turning back; older data is already «0703»
        _migrate_codes(db)
        if os.path.exists(DATA):
            save(db)
    db["settings"] = _merge(DEFAULT_SETTINGS, db.get("settings"))
    texts.OVR = db["settings"].get("texts") if isinstance(db["settings"].get("texts"), dict) else {}
    return db


def public_settings(st):
    """Settings for the browser: the bot token is never sent back, only a hint."""
    out = json.loads(json.dumps(st))
    tok = out["notify"]["bot"].pop("token", "")
    out["notify"]["bot"]["token_set"] = bool(tok)
    out["notify"]["bot"]["token_hint"] = ("…" + tok[-4:]) if tok else ""
    ttok = out["telegram"].pop("token", "")
    out["telegram"]["token_set"] = bool(ttok)
    out["telegram"]["token_hint"] = ("…" + ttok[-4:]) if ttok else ""
    out["telegram"]["effective"] = bool(tg.config(st)["token"])
    out["telegram"]["auto_proxy"] = tg.AUTO["proxy"]
    out["telegram"]["bot"] = INBOX_STATE.get("me", "") if out["telegram"]["effective"] else ""
    out["telegram"]["inbox"] = {"ok": INBOX["ok"], "error": INBOX["error"]}
    out["telegram"].pop("api_hash", None)
    out["telegram"]["video"] = tgvideo.status(st)
    me = None
    try:
        me = _device_of_request()
        out["is_local"] = bool(OPEN_ACCESS or _is_local())
    except RuntimeError:            # outside a request (tests, background jobs)
        out["is_local"] = True
    out["server"] = SERVER_URL if SERVER else ""
    out["devices"] = [{k: d.get(k) for k in ("id", "name", "paired_at", "last_seen")} | {"me": bool(me and me["id"] == d["id"])}
                      for d in out.get("devices") or []]
    for t in out.get("team") or []:
        t["has_link"] = bool(t.pop("me_token", ""))
    out.pop("reports", None)
    out.pop("texts", None)          # served on their own by /api/texts
    return out


# Live: every saved change bumps a counter. Open pages ask «/api/pulse» every ~2 seconds (a few bytes) and
# repaint only when it moved — so a tick on the editor's phone shows on the manager's screen almost at once.
# Plain short requests on purpose: they pass every proxy and never pin one of the server's threads.
_REV = {"boot": uuid.uuid4().hex[:6], "n": 0}
_TG_SYNC = threading.Event()   # wakes the loop that keeps ✅ buttons in Telegram equal to the ticks here


def rev():
    return f'{_REV["boot"]}.{_REV["n"]}'


def save(db, quiet=False):
    tmp = DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA)
    if not quiet:
        _REV["n"] += 1
        _TG_SYNC.set()


def find(db, pid):
    for p in db["projects"]:
        if p["id"] == pid:
            return p
    abort(404)


# ----------------------------------------------------------------- helpers
_TR = {"ا": "a", "آ": "a", "ب": "b", "پ": "p", "ت": "t", "ث": "s", "ج": "j", "چ": "ch", "ح": "h", "خ": "kh",
       "د": "d", "ذ": "z", "ر": "r", "ز": "z", "ژ": "zh", "س": "s", "ش": "sh", "ص": "s", "ض": "z", "ط": "t",
       "ظ": "z", "ع": "a", "غ": "gh", "ف": "f", "ق": "gh", "ک": "k", "ك": "k", "گ": "g", "ل": "l", "م": "m",
       "ن": "n", "و": "v", "ه": "h", "ی": "i", "ي": "i", "ئ": "i", "ء": "", "أ": "a", "ؤ": "v", "ة": "h"}


def make_slug(text):
    text = re.sub(r"\(.*?\)", "", text or "")
    words = []
    for w in text.split():
        t = "".join(_TR.get(ch, ch) for ch in w)
        t = re.sub(r"[^A-Za-z0-9]", "", t)
        if t:
            words.append(t[:1].upper() + t[1:])
    return "".join(words)[:40] or "Project"


def clean_slug(s):
    return re.sub(r"[^A-Za-z0-9_\-]", "", s or "")[:40]


def to_int(v, default=0):
    s = str(v if v is not None else "").translate(engine._FA_DIGITS).replace(",", "").replace("٬", "").strip()
    return int(s) if s.lstrip("-").isdigit() else default


def file_name(project, month):
    return f"ProjectPlan_{project['slug']}_M{month}.xlsx"


def month_lead(project, month):
    """Lead (start -> scenario day 1) applies only to a new project's first month."""
    return project.get("lead_days", 0) if project.get("first_month") == month else 0


def generate(db, project, month, start, name, contents=None, edit="daily"):
    params = {
        "name": name, "start": start, "month": month, "package": project["package"],
        "contents": contents or project["contents"], "reels_between": project["reels_between"],
        "recordings": project["recordings"], "lead": month_lead(project, f"{int(month):02d}"),
        "edit": edit,
    }
    tasks, summary, warnings = engine.build_plan(params, db["settings"].get("rule", "continuous"))
    fname = file_name(project, summary["month"])
    engine.write_excel(tasks, os.path.join(FILES, fname))
    entry = {
        "month": summary["month"], "start": fmt(start), "name": name,
        "contents": params["contents"], "file": fname, "summary": summary, "warnings": warnings,
        "params": {"package": params["package"], "reels_between": params["reels_between"],
                   "recordings": params["recordings"], "lead": params["lead"], "edit": edit},
        "created": datetime.now().isoformat(timespec="seconds"),
    }
    old = next((m for m in project["months"] if m["month"] == entry["month"]), None)
    for k in ("scenarios", "titles", "crew", "shot", "videos"):   # rebuilding a month must not throw away what people wrote or chose
        if old and old.get(k):
            entry[k] = old[k]
    project["months"] = [m for m in project["months"] if m["month"] != entry["month"]]
    project["months"].append(entry)
    project["months"].sort(key=lambda m: int(m["month"]))
    return entry


def write_changes_excel(m, tasks, changes):
    """Same 6 columns as the main file, only the moved tasks; the old date is noted in توضیحات."""
    path = os.path.join(FILES, m["file"].replace(".xlsx", "_changes.xlsx"))
    if not changes:
        if os.path.exists(path):
            os.remove(path)
        m.pop("changes_file", None)
        return
    old = {c["key"]: c["from"] for c in changes}
    rows = [{**t, "desc": f"تاریخ قبلی: {old[t['key']]}" + (f"\n{t['desc']}" if t["desc"] else "")}
            for t in tasks if t["key"] in old]
    engine.write_excel(rows, path)
    m["changes_file"] = os.path.basename(path)


def regen_month(db, p, m):
    """Rebuild a stored month from its parameters + the user's moves: Excel, summary, change list."""
    tasks, summary, changes, warnings = agenda.month_plan(db, p, m)
    engine.write_excel(tasks, os.path.join(FILES, m["file"]))
    m["summary"], m["warnings"], m["changes"] = summary, warnings, changes
    write_changes_excel(m, tasks, changes)
    return tasks


def next_defaults(db, project):
    if not project["months"]:
        return None
    last = project["months"][-1]
    start = parse_jdate(last["start"])
    lead = month_lead(project, last["month"])
    rule = db["settings"].get("rule", "continuous")
    if last.get("shifts"):
        nstart = parse_jdate(last["summary"]["next_start"]["date"])
    else:
        nstart = engine.next_month_start(start, project["package"], last.get("contents", project["contents"]), rule, lead)
    scen = nstart
    return {
        "month": f"{int(last['month']) + 1:02d}",
        "start": fmt(nstart),
        "start_info": date_info(nstart),
        "scenario_start": date_info(scen),
        "first_publish": date_info(scen + timedelta(days=engine.FIRST_PUBLISH_DAY - 1)),
        "name": project["name"],
        "crew": last.get("crew") or {},
    }


def project_view(db, p):
    v = dict(p)
    v["has_client_link"] = bool(v.pop("client_token", ""))
    today = fmt(agenda.today())
    months = []
    for m in p["months"]:
        m2 = dict(m)
        if m.get("scenarios"):
            cnt = {}
            for x in m2.pop("scenarios").values():
                stt = x.get("state") if x.get("pub") else "draft"
                cnt[stt] = cnt.get(stt, 0) + 1
            m2["scn"] = cnt
        if m.get("videos"):
            cnt = {}
            for x in m2.pop("videos").values():
                cnt[x.get("state", "sent")] = cnt.get(x.get("state", "sent"), 0) + 1
            m2["vid"] = cnt
        w = _client_waiting(db, p, m)
        if w:
            m2["waiting"] = w
        ap = m.get("approval") or {}
        if "snap" in ap:
            m2["approval"] = {k: x for k, x in ap.items() if k != "snap"}
            if m["summary"]["last_publish"]["date"] >= today:
                seen = set(m.get("changes_seen") or [])
                m2["client_changes"] = [{"text": c["text"], "seen": c["id"] in seen} for c in _client_changes(db, p, m)]
        months.append(m2)
    v["months"] = months
    v["package_label"] = engine.PACKAGES[p["package"]]["label"]
    v["next"] = next_defaults(db, p)
    return v


def resolve_start(body, lead):
    """Start can be given directly, or derived from the desired first-publish date."""
    if body.get("start_mode") == "first_publish":
        return engine.start_from_first_publish(parse_jdate(body.get("first_publish")), lead)
    return parse_jdate(body.get("start"))


TRACK_ALL = "1390.01.01"


def migrate(db):
    """Drop finance data and regenerate stored months without finance tasks (schedule unchanged)."""
    changed = False
    st = db["settings"]
    if not st.get("tracking_since") or (not st.get("fresh_start_at") and st["tracking_since"] != TRACK_ALL and not st.get("track_all_v41")):
        # every step of every project is watched — an imported month's past steps show as «عقب افتاده», never as
        # silently done. Only an explicit «شروع تازه» by the manager moves the start.
        st["client_since"] = st.get("tracking_since") or fmt(agenda.today())   # what the client already saw as published
        st["tracking_since"] = TRACK_ALL
        st["track_all_v41"] = True
        changed = True
    elif st["tracking_since"] > fmt(agenda.today()):  # a start in the future (data from a computer whose clock
        st["tracking_since"] = fmt(agenda.today())    # ran ahead) would hide real lateness: start today instead
        changed = True
    nb = st["notify"]["bot"]
    if nb.get("provider") == "telegram" and nb.get("token") and not st["telegram"].get("token"):
        st["telegram"]["token"] = nb["token"]       # one Telegram bot for everything
        changed = True
    for p in db["projects"]:
        if "lead_days" not in p:
            p["lead_days"] = 0
            changed = True
        if "first_month" not in p:
            p["first_month"] = p["months"][0]["month"] if p["months"] else "01"
            changed = True
        for m in p["months"]:
            if "params" not in m:   # freeze each month's own parameters (agenda / client calendar)
                m["params"] = {"package": p["package"], "reels_between": p["reels_between"],
                               "recordings": p["recordings"], "lead": month_lead(p, m["month"])}
                changed = True
        for m in p["months"]:
            ap = m.get("approval") or {}
            if ap.get("status") == "approved" and "snap" not in ap:
                ap["snap"] = _client_snap(db, p, m)
                ap["snap_at"] = datetime.now().isoformat(timespec="seconds")
                changed = True
        if not st.get("mig_cal_info"):
            if p.get("telegram"):
                p["telegram"]["approval"] = False
            for m in p["months"]:
                ap = m.get("approval") or {}
                if ap.get("status") == "pending":
                    m["approval"] = {**ap, "status": "informed"}
                    if "snap" not in ap:
                        m["approval"].update(snap=_client_snap(db, p, m),
                                             snap_at=(m.get("calendar_sent") or {}).get("at") or datetime.now().isoformat(timespec="seconds"))
            changed = True
        if any("payment" in m for m in p["months"]):
            for m in list(p["months"]):
                generate(db, p, m["month"], parse_jdate(m["start"]), m["name"], m.get("contents"),
                         (m.get("params") or {}).get("edit", "cycle"))   # an old-data migration never changes a month's dates
            changed = True
    if not st.get("mig_cal_info"):
        st["mig_cal_info"] = datetime.now().isoformat(timespec="seconds")
        changed = True
    if changed:
        save(db)


# ----------------------------------------------------------------- routes
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024         # same ceiling as Caddy; video comes in 4 MB pieces


@app.errorhandler(413)
def too_large(e):
    return jsonify({"error": "فایل بزرگ‌تر از حد مجازه."}), 413


@app.errorhandler(500)
def server_error(e):
    return jsonify({"error": "خطای داخلی؛ دوباره امتحان کنین."}), 500


@app.errorhandler(404)
def _not_found(_e):
    if request.path.startswith("/api/"):
        return jsonify({"error": "پیدا نشد."}), 404
    return _notice("این صفحه پیدا نشد.<br><small>شاید آدرس کامل کپی نشده.</small>", home=True)


@app.errorhandler(PlanError)
def plan_error(e):
    return jsonify({"error": str(e)}), 400


# ----------------------------------------------------------------- phones & tablets: pair once with a QR, everyone else is locked out
import gzip
import hashlib
import secrets as _secrets
import socket as _socket

OPEN_ACCESS = os.environ.get("RITM_OPEN") == "1"          # only for trusted setups (e.g. behind a private proxy)
# Server mode: ریتم lives on an always-on server behind Caddy (https). Nothing is "this computer" any more:
# the manager signs in with a password, everyone else uses their personal link, the address never changes.
SERVER_URL = os.environ.get("RITM_PUBLIC_URL", "").strip().rstrip("/")
SERVER = bool(SERVER_URL)
ADMIN_FILE = os.path.join(DATA_DIR, "data", "admin.json")
LOGIN_FAILS = []     # timestamps of all failed logins (a cap across every address)
DEVICE_COOKIE = "ritm_device"
PAIR = {}            # code -> {"exp": t, "pin": "123456"}
PIN_FAILS = {}       # ip -> [timestamps]
PUBLIC = ("/pair", "/api/pulse", "/static/voice.js", "/static/chat.js", "/me/", "/api/me/", "/c/", "/api/c/", "/up/", "/api/up/", "/static/fonts/", "/static/icons/", "/manifest.webmanifest", "/sw.js", "/favicon.ico")


def _is_local():
    if SERVER:                       # every request arrives from Caddy on 127.0.0.1; none of them is "this computer"
        return False
    ip = request.remote_addr or ""
    return ip in ("::1", "localhost") or ip.startswith("127.") or ip.startswith("::ffff:127.")


_GZ_TYPES = ("text/html", "application/json", "application/javascript", "text/javascript", "text/css", "image/svg+xml")


@app.get("/api/pulse")
def pulse():
    r = jsonify({"rev": rev()})
    r.headers["Cache-Control"] = "no-store"
    return r


@app.after_request
def _rev_header(resp):
    if request.path.startswith("/api/"):
        resp.headers["X-Ritm-Rev"] = rev()
    return resp


@app.after_request
def _compress(resp):
    """Phones on the office Wi-Fi get compressed pages (the agenda shrinks ~10x). This computer itself
    doesn't need it, and the tunnel compresses on its own."""
    try:
        if (_is_local() or resp.status_code != 200 or resp.headers.get("Content-Encoding")
                or "gzip" not in (request.headers.get("Accept-Encoding") or "") or resp.mimetype not in _GZ_TYPES):
            return resp
        resp.direct_passthrough = False
        data = resp.get_data()
        if len(data) < 1500:
            return resp
        z = gzip.compress(data, 6)
        resp.set_data(z)
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Content-Length"] = str(len(z))
        resp.vary.add("Accept-Encoding")
    except Exception:                                    # never break a response for the sake of speed
        pass
    return resp


@app.after_request
def _immutable(resp):
    """Versioned static files (?v=…) never change under the same URL: skip even the 304
    roundtrip. Unversioned files (HTML shell, service workers, font) keep revalidating,
    so updates still land fast. Discipline: bump ?v= every time the file changes."""
    try:
        if (request.method == "GET" and resp.status_code == 200 and request.path.startswith("/static/")
                and request.args.get("v")):
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    except Exception:
        pass
    return resp


def _hash(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def _device_of_request(db=None):
    tok = request.cookies.get(DEVICE_COOKIE) or ""
    if len(tok) < 20:
        return None
    h = _hash(tok)
    db = db or load()
    d = next((d for d in db["settings"].get("devices") or [] if d.get("hash") == h), None)
    if d and _device_idle(d):
        return None
    return d


def _device_idle(d):
    seen = d.get("seen_ts")
    if not seen:
        try:
            seen = datetime.fromisoformat(d.get("last_seen") or d.get("paired_at") or "").timestamp()
        except ValueError:
            return False
    return time.time() - seen > DEVICE_IDLE_DAYS * 86400


def _drop_idle_devices():
    with _lock:
        db = load()
        devs = db["settings"].get("devices") or []
        gone = [d for d in devs if _device_idle(d)]
        if gone:
            db["settings"]["devices"] = [d for d in devs if not _device_idle(d)]
            save(db)
    for d in gone:
        sec_log("device-idle", f"«{d.get('name', 'دستگاه')}» {DEVICE_IDLE_DAYS} روز استفاده نشده بود؛ خودکار قطع شد", "")


def _device_name(ua):
    ua = ua or ""
    for k, n in (("iPhone", "آیفون"), ("iPad", "آیپد"), ("Android", "اندروید"), ("Macintosh", "مک"),
                 ("Windows", "ویندوز"), ("Linux", "لینوکس")):
        if k in ua:
            if k == "Android" and "Mobile" not in ua:
                return "تبلت اندروید"
            return n
    return "دستگاه"


LOCKED_HTML = """<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>ریتم</title>
<meta name="theme-color" content="#f2f6f3"><link rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png?v=41">
<style>@font-face{font-family:V;src:url(/static/fonts/Vazirmatn.woff2) format("woff2");font-weight:100 900}
body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;background:#f2f6f3;color:#1d1d1f;font:16px/1.7 V,system-ui;text-align:center;padding:24px;box-sizing:border-box}
@media (prefers-color-scheme:dark){body{background:#000;color:#f5f5f7}.c{background:#1c1c1e!important}input{background:#2c2c2e!important;color:#fff!important}}
.c{background:#fff;border-radius:26px;padding:34px 26px;max-width:380px;box-shadow:0 20px 60px rgba(0,0,0,.08)}
img{width:64px;height:64px;border-radius:16px}h1{font-size:24px;margin:14px 0 6px}p{color:#86868b;margin:0 0 20px}
.err{color:#d70015;font-weight:600;margin:-6px 0 14px}
input{font:600 30px V,system-ui;letter-spacing:10px;text-align:center;width:100%;box-sizing:border-box;border:0;border-radius:14px;background:#f2f2f7;padding:12px;direction:ltr;outline:none}
button{margin-top:12px;width:100%;height:50px;border:0;border-radius:999px;background:#0b7a52;color:#fff;font:600 16px V,system-ui}</style></head>
<body><form class="c" method="post" action="/pair"><img src="/static/icons/icon-192.png?v=41" alt=""><h1>ریتم</h1>
<p>%MSG%</p>%ERR%
<input name="pin" inputmode="numeric" pattern="[0-9۰-۹ ]*" maxlength="7" placeholder="------" autocomplete="one-time-code" autofocus>
<button>وصل شو</button></form></body></html>"""

# a message with no form: an old link, a page that is not there. Never a login box for a client or a team member.
NOTICE_HTML = LOCKED_HTML.split("<body>")[0].replace("</style>", """.c{min-width:min(300px,100%)}a.b,button.b{display:flex;align-items:center;justify-content:center;margin-top:12px;width:100%;height:50px;border:0;border-radius:999px;background:#0b7a52;color:#fff;font:600 16px V,system-ui;text-decoration:none;cursor:pointer}
.b.g{background:#e8e8ed;color:#1d1d1f}@media (prefers-color-scheme:dark){.b.g{background:#2c2c2e;color:#f5f5f7}}</style>""") + \
    """<body><div class="c"><img src="/static/icons/icon-192.png?v=41" alt=""><h1>ریتم</h1><p>%MSG%</p>%BTN%</div></body></html>"""


def _notice(msg, status=404, home=False):
    btn = ('<button class="b g" id="bk" hidden onclick="history.back()">برگشت</button>'
           '<script>if(history.length>1)document.getElementById("bk").hidden=false</script>')
    if home:
        btn = '<a class="b" href="/">صفحه اصلی ریتم</a>' + btn
    html = NOTICE_HTML.replace("%MSG%", msg).replace("%BTN%", btn)
    return html, status, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}


LOCK_MSG = ("این دستگاه هنوز به ریتم وصل نشده.<br>روی کامپیوتر دفتر: <b>تنظیمات ← روی گوشی</b>.<br>"
            "QR رو با دوربین اسکن کنین، یا کد ۶ رقمی رو این‌جا بنویسین.")


LOCK_MSG_SERVER = ("این بخش مخصوص مدیره؛ رمز رو بنویسین.<br>"
                   "<small>عضو تیم یا کارفرما هستین؟ لینک شخصی خودتون رو باز کنین.</small>")


def _locked(msg=None, err="", status=401):
    msg = msg or (LOCK_MSG_SERVER if SERVER else LOCK_MSG)
    page = LOCKED_HTML
    if SERVER:
        page = page.replace('''<input name="pin" inputmode="numeric" pattern="[0-9۰-۹ ]*" maxlength="7" placeholder="------" autocomplete="one-time-code" autofocus>''',
                            '''<input name="pin" type="password" maxlength="128" placeholder="رمز" autocomplete="current-password" autofocus style="letter-spacing:2px;font-size:22px">''')
        page = page.replace("<button>وصل شو</button>", "<button>ورود</button>")
    html = page.replace("%MSG%", msg).replace("%ERR%", f'<div class="err">{err}</div>' if err else "")
    return html, status, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}


@app.before_request
def _guard():
    if _cross_site():
        print(f"RITM-SEC cross-site {request.method} {request.path} from {request.headers.get('Origin')}")
        return jsonify({"error": "این درخواست از سایت دیگری آمده بود و رد شد."}), 403
    if OPEN_ACCESS or _is_local() or request.path.startswith(PUBLIC):
        return None
    dev = _device_of_request()
    if dev:
        now = time.time()
        if now - dev.get("seen_ts", 0) > 600:          # remember «last seen» without writing on every request
            with _lock:
                db = load()
                d = next((x for x in db["settings"]["devices"] if x.get("id") == dev["id"]), None)
                if d:
                    d["seen_ts"], d["last_seen"] = now, datetime.now().isoformat(timespec="seconds")
                    save(db, quiet=True)
        return None
    if request.cookies.get(DEVICE_COOKIE):
        _drop_idle_devices()
    if request.path.startswith("/api/"):
        return jsonify({"error": "این دستگاه وصل نیست.", "locked": True}), 401
    return _locked()


def _local_only():
    if SERVER and _device_of_request():          # on the server a signed-in manager device is the office
        return
    if not (OPEN_ACCESS or _is_local()):
        raise PlanError("این کار فقط روی خود کامپیوتر دفتر انجام می‌شه.")


def _client_ip():
    """Real visitor address. Caddy replaces X-Forwarded-For with what it saw, so the last entry is trustworthy."""
    if SERVER:
        xff = (request.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
        if xff:
            return xff
    return request.remote_addr or ""


# ----------------------------------------------------------------- security: a log nobody can miss, alerts that find the manager
SEC_LOG = os.path.join(DATA_DIR, "data", "security_log.json")
_sec_lock = threading.Lock()
DEVICE_IDLE_DAYS = 90                    # a phone nobody has opened Ritm on for 3 months is signed out by itself
SEC_ALERTED = {}                         # what -> last alert time (one alert per hour per kind, never a flood)


def _now_s():
    return datetime.now().isoformat(timespec="seconds")


def sec_log(ev, text, ip=None):
    """One line per thing that matters: sign-ins, removed devices, deleted projects, renewed links… newest first."""
    if ip is None:
        try:
            ip = _client_ip()
        except RuntimeError:              # outside a request (the bot, the command line)
            ip = ""
    rec = {"at": _now_s(), "ev": ev, "text": str(text)[:300], "ip": str(ip)[:60]}
    print(f"RITM-SEC {ev} ip={rec['ip'] or '-'} {rec['text']}")
    with _sec_lock:
        try:
            with open(SEC_LOG, encoding="utf-8") as f:
                log = json.load(f)
        except (OSError, ValueError):
            log = []
        log.insert(0, rec)
        try:
            os.makedirs(os.path.dirname(SEC_LOG), exist_ok=True)
            with open(SEC_LOG + ".tmp", "w", encoding="utf-8") as f:
                json.dump(log[:400], f, ensure_ascii=False, indent=0)
            os.replace(SEC_LOG + ".tmp", SEC_LOG)
            os.chmod(SEC_LOG, 0o600)
        except OSError:
            pass
    return rec


def sec_read(n=100):
    try:
        with open(SEC_LOG, encoding="utf-8") as f:
            return json.load(f)[:n]
    except (OSError, ValueError):
        return []


def sec_alert(text, kind=None):
    """A Telegram message to the manager, in the background. kind = at most one per hour of that kind."""
    if kind:
        if time.time() - SEC_ALERTED.get(kind, 0) < 3600:
            return
        SEC_ALERTED[kind] = time.time()

    def go():
        try:
            st = load()["settings"]
            chat, cfg = _mgr_chat(st), tg.config(st)
            if chat and cfg["token"]:
                tg.send_text(cfg, chat, None, text)
        except Exception as e:  # noqa: BLE001 — an alert must never break the request that caused it
            print("security alert not sent:", e)
    threading.Thread(target=go, daemon=True).start()


def _when_fa():
    return engine.fmt(agenda.today()).translate(FA) + "، ساعت " + datetime.now().strftime("%H:%M").translate(FA)


# ----------------------------------------------------------------- two-step sign-in: password + a code from the bot
TWOFA = {}                # nonce -> {"h": sha256(code), "exp": t, "tries": n, "ua": ..}
RESCUE_FILE = os.path.join(DATA_DIR, "data", "rescue_code.json")


def twofa_ready(st=None):
    """Possible only when the bot can reach the manager: a bot token and the manager's own chat."""
    st = st or load()["settings"]
    return bool(SERVER and _mgr_chat(st) and tg.config(st)["token"])


def _code_page(nonce, err="", note=""):
    page = LOCKED_HTML.replace('<form class="c" method="post" action="/pair">', '<form class="c" method="post" action="/pair/2fa">')
    page = page.replace('<input name="pin" inputmode="numeric"',
                        f'<input type="hidden" name="n" value="{nonce}"><input name="code" inputmode="numeric"')
    page = page.replace("<button>وصل شو</button>", "<button>ورود</button>")
    msg = ("رمز درست بود. حالا کد ۶ رقمی رو بنویسین که ربات تلگرام همین الان برای مدیر فرستاد."
           + (f"<br><small>{note}</small>" if note else
              "<br><small>کد نرسید؟ روی سرور بزنین: <b dir=\"ltr\">sudo ritm code</b></small>"))
    html = page.replace("%MSG%", msg).replace("%ERR%", f'<div class="err">{err}</div>' if err else "")
    return html, 200, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}


def _twofa_start(ip):
    now = time.time()
    for k in [k for k, v in TWOFA.items() if v["exp"] < now]:
        TWOFA.pop(k, None)
    code = f"{_secrets.randbelow(10 ** 6):06d}"
    nonce = _secrets.token_urlsafe(18)
    ua = request.headers.get("User-Agent", "")
    TWOFA[nonce] = {"h": _hash(code), "exp": now + 300, "tries": 0, "ua": ua[:200]}
    st = load()["settings"]
    note = ""
    try:
        tg.send_text(tg.config(st), _mgr_chat(st), None,
                     T("sec.code", code=code, device=_device_name(ua), when=_when_fa(), ip=ip))
    except Exception as e:  # noqa: BLE001
        print("2fa code not sent:", e)
        note = "کد به تلگرام نرسید (اتصال سرور به تلگرام). روی سرور بزنین: <b dir=\"ltr\">sudo ritm code</b>"
    sec_log("2fa-sent", f"رمز درست بود؛ کد ورود برای {_device_name(ua)} فرستاده شد", ip)
    return _code_page(nonce, note=note)


def _rescue_ok(code):
    """`sudo ritm code` writes a one-time code on the server itself: whoever is on the server is already trusted."""
    try:
        with open(RESCUE_FILE, encoding="utf-8") as f:
            r = json.load(f)
    except (OSError, ValueError):
        return False
    if r.get("exp", 0) < time.time() or not _hmac.compare_digest(_hash(code), r.get("h", "")):
        return False
    try:
        os.remove(RESCUE_FILE)
    except OSError:
        pass
    return True


def make_rescue_code():
    code = f"{_secrets.randbelow(10 ** 6):06d}"
    os.makedirs(os.path.dirname(RESCUE_FILE), exist_ok=True)
    with open(RESCUE_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"h": _hash(code), "exp": time.time() + 600}, f)
    os.replace(RESCUE_FILE + ".tmp", RESCUE_FILE)
    try:
        os.chmod(RESCUE_FILE, 0o600)
    except OSError:
        pass
    return code


def _auth_fail(ip, why):
    """Every wrong password / code leaves one line the server's guard (fail2ban) reads to block repeat guessers."""
    print(f"RITM-AUTH-FAIL ip={ip} {why}")
    n = len([t for t in PIN_FAILS.get(ip, []) if time.time() - t < 600])
    if n == 5:
        sec_log("login-fail", f"۵ تلاش ناموفق برای ورود ({why})", ip)
        sec_alert(T("sec.fails_2fa" if twofa_ready() else "sec.fails", ip=ip, when=_when_fa()), kind="fail:" + ip)


# ----------------------------------------------------------------- backup lock: files that leave the server are encrypted
BACKUP_KEY_FILE = os.path.join(DATA_DIR, "data", "backup_key.json")
ENC_MAGIC = b"RITMENC1"


def backup_password():
    try:
        with open(BACKUP_KEY_FILE, encoding="utf-8") as f:
            return json.load(f).get("pw") or ""
    except (OSError, ValueError):
        return ""


def set_backup_password(pw):
    os.makedirs(os.path.dirname(BACKUP_KEY_FILE), exist_ok=True)
    with open(BACKUP_KEY_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"pw": pw, "at": _now_s()}, f)
    os.replace(BACKUP_KEY_FILE + ".tmp", BACKUP_KEY_FILE)
    try:
        os.chmod(BACKUP_KEY_FILE, 0o600)
    except OSError:
        pass
    with _tg_lock:                                     # tonight's copy goes out locked even if nothing changed
        st = INBOX_STATE.get("tg_backup") or {}
        st.pop("hash", None)
        st.pop("day", None)
        INBOX_STATE["tg_backup"] = st
        _save_tg_state()


def _aes_ctr(key, iv, data):
    """AES-256-CTR. openssl when it is there (fast), else the bundled pure-Python AES. Same bytes either way."""
    import subprocess
    try:
        r = subprocess.run(["openssl", "enc", "-aes-256-ctr", "-K", key.hex(), "-iv", iv.hex(), "-nosalt"],
                           input=data, capture_output=True, timeout=300)
        if r.returncode == 0 and len(r.stdout) == len(data):
            return r.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    import pyaes
    return pyaes.AESModeOfOperationCTR(key, counter=pyaes.Counter(int.from_bytes(iv, "big"))).encrypt(data)


def _backup_keys(pw, salt):
    k = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 300_000, dklen=64)
    return k[:32], k[32:]


def encrypt_backup(data, pw):
    salt, iv = _secrets.token_bytes(16), _secrets.token_bytes(16)
    ek, mk = _backup_keys(pw, salt)
    head = ENC_MAGIC + salt + iv
    ct = _aes_ctr(ek, iv, data)
    return head + ct + _hmac.new(mk, head + ct, "sha256").digest()


def decrypt_backup(blob, pw):
    if not blob.startswith(ENC_MAGIC) or len(blob) < 8 + 32 + 32:
        raise ValueError("این فایل پشتیبانِ قفل‌شده ریتم نیست.")
    head, ct, tag = blob[:40], blob[40:-32], blob[-32:]
    ek, mk = _backup_keys(pw, head[8:24])
    if not _hmac.compare_digest(_hmac.new(mk, head + ct, "sha256").digest(), tag):
        raise ValueError("رمز پشتیبان درست نیست (یا فایل خراب شده).")
    return _aes_ctr(ek, head[24:40], ct)


def _sec_headers(resp):
    """Browsers get told: no framing by strangers, no sending data to other sites, no leaking links in Referer."""
    h, path = resp.headers, request.path
    h.setdefault("X-Content-Type-Options", "nosniff")
    h["Referrer-Policy"] = "no-referrer"                   # personal links live in the address; never hand them to another site
    mic = "(self)" if path.startswith(("/c/", "/me/")) or path == "/" else "()"   # client change requests; team chat voices
    h.setdefault("Permissions-Policy", f"camera=(), microphone={mic}, geolocation=(), payment=(), usb=()")
    if path.startswith("/brand/") or re.fullmatch(r"/api/c/[\w-]+/logo", path):
        h["Content-Security-Policy"] = "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"
    elif resp.mimetype == "text/html":
        personal = path.startswith(("/me/", "/c/", "/up/", "/studio/", "/shoot/"))
        # the team opens its pages inside Telegram; Telegram's web version shows them in a frame
        frames = "'self' https://web.telegram.org https://*.telegram.org" if personal else "'self'"
        h["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; connect-src 'self'; "
            f"object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors {frames}")
        if not personal:
            h["X-Frame-Options"] = "SAMEORIGIN"
    return resp


app.after_request(_sec_headers)


def _cross_site():
    """A change that comes from another website (a hidden form, a script elsewhere) is refused."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return False
    origin = request.headers.get("Origin")
    if origin and origin != "null":
        from urllib.parse import urlparse
        return urlparse(origin).netloc.lower() != (request.host or "").lower()
    return request.headers.get("Sec-Fetch-Site") == "cross-site"


# ----------------------------------------------------------------- manager password (server mode)
def _pw_hash(pw, salt, n=240_000):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), n).hex()


def set_password(pw):
    salt = _secrets.token_hex(16)
    rec = {"salt": salt, "n": 240_000, "hash": _pw_hash(pw, salt), "at": datetime.now().isoformat(timespec="seconds")}
    os.makedirs(os.path.dirname(ADMIN_FILE), exist_ok=True)
    tmp = ADMIN_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f)
    os.replace(tmp, ADMIN_FILE)
    try:
        os.chmod(ADMIN_FILE, 0o600)
    except OSError:
        pass


def has_password():
    return os.path.exists(ADMIN_FILE)


def check_password(pw):
    try:
        with open(ADMIN_FILE, encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return False
    if not pw:
        return False
    return _hmac.compare_digest(_pw_hash(pw, rec["salt"], int(rec.get("n", 240_000))), rec["hash"])


def lan_ips():
    ips = set()
    for probe in ("10.255.255.255", "192.168.255.255", "8.8.8.8"):
        try:
            with _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM) as s:
                s.connect((probe, 1))
                ips.add(s.getsockname()[0])
        except OSError:
            pass
    try:
        for info in _socket.getaddrinfo(_socket.gethostname(), None, _socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    good = [ip for ip in ips if not ip.startswith(("127.", "169.254.", "0."))]
    forced = [x.strip() for x in os.environ.get("RITM_LAN_IP", "").split(",") if x.strip()]   # unusual networks
    if forced:
        return forced + [ip for ip in good if ip not in forced]

    def rank(ip):
        return (0 if ip.startswith("192.168.") else 1 if ip.startswith("10.") else
                2 if re.match(r"172\.(1[6-9]|2\d|3[01])\.", ip) else 3, ip)
    return sorted(good, key=rank)


def _qr_svg(url):
    import segno
    import io
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=6, border=2, dark="#1d1d1f", light="#ffffff", xmldecl=False,
                                    svgns=True, nl=False)
    svg = buf.getvalue().decode()
    # a viewBox lets the page draw it at any size; without one, a smaller box just crops the code
    return re.sub(r'<svg([^>]*?) width="(\d+)" height="(\d+)"',
                  lambda m: f'<svg{m.group(1)} viewBox="0 0 {m.group(2)} {m.group(3)}" width="{m.group(2)}" height="{m.group(3)}"', svg, count=1)


@app.post("/api/devices/pair")
def devices_pair():
    _local_only()
    port = int(os.environ.get("PORT", 8000))
    now = time.time()
    for k in [k for k, v in PAIR.items() if v["exp"] < now]:
        PAIR.pop(k, None)
    code = _secrets.token_urlsafe(9)
    pin = f"{_secrets.randbelow(10 ** 6):06d}"
    PAIR[code] = {"exp": now + 600, "pin": pin}
    if SERVER:
        u = f"{SERVER_URL}/pair/{code}"
        return jsonify({"ok": True, "pin": pin, "links": [{"ip": "اینترنت", "url": u, "qr": _qr_svg(u)}], "port": port,
                        "expires": 600, "error": "", "server": True})
    host = os.environ.get("HOST", "0.0.0.0")
    ips = lan_ips() if host in ("0.0.0.0", "") else ([] if host.startswith("127.") else [host])
    out = [{"ip": ip, "url": f"http://{ip}:{port}/pair/{code}", "qr": _qr_svg(f"http://{ip}:{port}/pair/{code}")} for ip in ips[:4]]
    return jsonify({"ok": bool(out), "pin": pin, "links": out, "port": port, "expires": 600,
                    "error": "" if out else ("برنامه فقط برای همین کامپیوتر بازه (HOST=127.0.0.1). اون رو با Ritm.exe اجرا کنین." if host.startswith("127.") else "این کامپیوتر به هیچ شبکه‌ای (Wi-Fi یا کابل) وصل نیست.")})


def _pair_device(how="", alert=True, as_json=False):
    tok = _secrets.token_urlsafe(32)
    ua = request.headers.get("User-Agent", "")
    ip = _client_ip()
    with _lock:
        db = load()
        devs = db["settings"].setdefault("devices", [])
        name = _device_name(ua)
        same = sum(1 for d in devs if d.get("name", "").startswith(name))
        devs.append({"id": "d" + uuid.uuid4().hex[:6], "name": name + (f" {same + 1}".translate(FA) if same else ""),
                     "hash": _hash(tok), "ua": ua[:200], "paired_at": datetime.now().isoformat(timespec="seconds"),
                     "last_seen": datetime.now().isoformat(timespec="seconds"), "seen_ts": time.time()})
        save(db)
        dname = devs[-1]["name"]
    sec_log("login", f"دستگاه تازه وصل شد: {dname}" + (f" ({how})" if how else ""), ip)
    if alert:
        sec_alert(T("sec.newdev", device=dname + (f" ({how})" if how else ""), when=_when_fa(), ip=ip))
    from flask import redirect
    r = jsonify({"ok": True, "go": "/#/today"}) if as_json else redirect("/?paired=1#/today", code=303)
    r.set_cookie(DEVICE_COOKIE, tok, max_age=400 * 86400, httponly=True, samesite="Lax", secure=SERVER_URL.startswith("https://"))
    return r


@app.get("/pair/<code>")
def pair_link(code):
    c = PAIR.get(code)
    if not c or c["exp"] < time.time():
        return _locked("این QR منقضی شده. روی کامپیوتر دوباره «روی گوشی» رو بزنین و QR تازه رو اسکن کنین.", status=410)
    PAIR.pop(code, None)
    return _pair_device("با QR")


@app.get("/pair")
def pair_page():
    return _locked(status=200)


@app.post("/pair")
def pair_pin():
    ip = _client_ip()
    now = time.time()
    fails = [t for t in PIN_FAILS.get(ip, []) if now - t < 600]
    LOGIN_FAILS[:] = [t for t in LOGIN_FAILS if now - t < 600]
    if len(fails) >= 8 or len(LOGIN_FAILS) >= 40:
        print(f"RITM-AUTH-FAIL ip={ip} locked")
        return _locked(err="تلاش زیاد بود. ده دقیقه دیگه دوباره امتحان کنین.", status=429)
    raw = (request.form.get("pin") or "")[:128]
    pin = re.sub(r"\D", "", raw.translate(engine._FA_DIGITS))
    code = next((k for k, v in PAIR.items() if v["pin"] == pin and v["exp"] > now), None) if len(pin) == 6 else None
    if code:
        PAIR.pop(code, None)
        return _pair_device("با کد ۶ رقمی")
    if SERVER and check_password(raw):
        PIN_FAILS.pop(ip, None)
        if twofa_ready():
            return _twofa_start(ip)
        return _pair_device("فقط با رمز؛ ورود دومرحله‌ای خاموشه چون ربات تلگرام به مدیر وصل نیست")
    PIN_FAILS[ip] = fails + [now]
    LOGIN_FAILS.append(now)
    _auth_fail(ip, "wrong password" if SERVER else "wrong pin")
    time.sleep(0.6)                                   # slows guessing without bothering a human
    return _locked(err="رمز درست نیست." if SERVER else "کد درست نیست یا منقضی شده.")


@app.post("/pair/2fa")
def pair_2fa():
    ip = _client_ip()
    now = time.time()
    nonce = (request.form.get("n") or "")[:64]
    t = TWOFA.get(nonce)
    if not t or t["exp"] < now:
        TWOFA.pop(nonce, None)
        return _locked(err="وقت کد تموم شد. دوباره رمز رو بزنین تا کد تازه بیاد.")
    fails = [x for x in PIN_FAILS.get(ip, []) if now - x < 600]
    if len(fails) >= 8:
        print(f"RITM-AUTH-FAIL ip={ip} locked")
        return _locked(err="تلاش زیاد بود. ده دقیقه دیگه دوباره امتحان کنین.", status=429)
    code = re.sub(r"\D", "", (request.form.get("code") or "")[:20].translate(engine._FA_DIGITS))
    if len(code) == 6 and (_hmac.compare_digest(_hash(code), t["h"]) or _rescue_ok(code)):
        TWOFA.pop(nonce, None)
        PIN_FAILS.pop(ip, None)
        return _pair_device("رمز + کد تلگرام", alert=False)
    t["tries"] += 1
    PIN_FAILS[ip] = fails + [now]
    _auth_fail(ip, "wrong 2fa code")
    time.sleep(0.6)
    if t["tries"] >= 5:
        TWOFA.pop(nonce, None)
        sec_log("2fa-fail", "۵ بار کد ورود اشتباه زده شد؛ کد باطل شد", ip)
        sec_alert(T("sec.2fa_fail", ip=ip), kind="2fa:" + ip)
        return _locked(err="کد چند بار اشتباه بود. دوباره رمز رو بزنین.")
    return _code_page(nonce, err="کد درست نیست.")


@app.delete("/api/devices/<did>")
def devices_delete(did):
    _local_only()
    with _lock:
        db = load()
        gone = next((d for d in db["settings"].get("devices") or [] if d.get("id") == did), None)
        db["settings"]["devices"] = [d for d in db["settings"].get("devices") or [] if d.get("id") != did]
        save(db)
    if gone:
        me = _device_of_request()
        sec_log("device-removed", f"«{gone.get('name')}» قطع شد" + (f" (از {me['name']})" if me else ""))
    return jsonify(public_settings(db["settings"]))


@app.post("/api/devices/logout")
def devices_logout():
    me = _device_of_request()
    if me:
        with _lock:
            db = load()
            db["settings"]["devices"] = [d for d in db["settings"].get("devices") or [] if d.get("id") != me["id"]]
            save(db)
        sec_log("logout", f"«{me.get('name')}» خودش خارج شد")
    r = jsonify({"ok": True})
    r.delete_cookie(DEVICE_COOKIE)
    return r


@app.get("/manifest.webmanifest")
def manifest():
    m = {"name": "ریتم", "short_name": "ریتم", "description": "برنامه‌ریزی پروژه‌های محتوا",
         "start_url": "/", "scope": "/", "display": "standalone", "dir": "rtl", "lang": "fa",
         "background_color": "#f2f6f3", "theme_color": "#0b7a52",
         "icons": [{"src": "/static/icons/icon-192.png?v=41", "sizes": "192x192", "type": "image/png"},
                   {"src": "/static/icons/icon-512.png?v=41", "sizes": "512x512", "type": "image/png"},
                   {"src": "/static/icons/maskable-512.png?v=41", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]}
    return app.response_class(json.dumps(m, ensure_ascii=False), mimetype="application/manifest+json")


def _personal_manifest(start, name, scope=None):
    m = {"name": name, "short_name": name[:12], "start_url": start, "scope": scope or start, "display": "standalone",
         "dir": "rtl", "lang": "fa", "background_color": "#f2f6f3", "theme_color": "#0b7a52",
         "icons": [{"src": "/static/icons/icon-192.png?v=41", "sizes": "192x192", "type": "image/png"},
                   {"src": "/static/icons/icon-512.png?v=41", "sizes": "512x512", "type": "image/png"},
                   {"src": "/static/icons/maskable-512.png?v=41", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]}
    r = app.response_class(json.dumps(m, ensure_ascii=False), mimetype="application/manifest+json")
    r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/me/<token>/manifest.webmanifest")
def me_manifest(token):
    db = load()
    mem = _me_member(db, token) or abort(404)
    if _is_boss(db, mem):                      # one icon for both: «کارهای من» and the whole system stay inside the app
        return _personal_manifest(f"/me/{token}?hub=1", "ریتم", scope="/")
    return _personal_manifest(f"/me/{token}", f"کارهای {mem['name'].split()[0]}")


@app.get("/c/<token>/manifest.webmanifest")
def client_manifest(token):
    p = _client_project(load(), token) or abort(404)
    return _personal_manifest(f"/c/{token}", re.sub(r"\s*\(.*?\)\s*", " ", p["name"]).strip())


@app.get("/sw.js")
def service_worker():
    r = send_from_directory(app.static_folder, "sw.js")
    r.headers["Cache-Control"] = "no-cache"
    r.headers["Service-Worker-Allowed"] = "/"
    return r


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(os.path.join(app.static_folder, "icons"), "icon-192.png")


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/meta")
def meta():
    return jsonify({
        "packages": {k: {"label": v["label"], "standard": v["standard"], "slides": v["slides"],
                         "max": len(v["publish"]), "publish": v["publish"],
                         "gap_after_last": v["gap_after_last"]} for k, v in engine.PACKAGES.items()},
        "first_publish_day": engine.FIRST_PUBLISH_DAY,
        "new_project_lead": engine.NEW_PROJECT_LEAD,
        "rules": engine.NEXT_RULES,
        "roles": agenda.ROLES,
    })


@app.get("/api/settings")
def get_settings():
    return jsonify(public_settings(load()["settings"]))


# ------------------------------------------------------------------ «متن پیام‌ها»: every word the bot says, editable
TEXT_MAX = {"button": 64, "popup": 200, "placeholder": 64, "msg": 3500}


def _text_limit(key):
    e = texts.REG[key]
    if key.endswith("_ph"):
        return TEXT_MAX["placeholder"]
    if e["kind"] == "button":
        return TEXT_MAX["button"]
    if key.startswith("pop."):
        return TEXT_MAX["popup"]
    return TEXT_MAX["msg"]


def _texts_payload():
    load()
    cat = texts.catalog()
    for f in cat["families"]:
        for x in f["parts"]:
            x["max"] = _text_limit(x["key"])
    st = load()["settings"]
    cat["can_test"] = bool(tg.config(st).get("token") and _mgr_chat(st))
    return cat


@app.get("/api/texts")
def get_texts():
    return jsonify(_texts_payload())


@app.put("/api/texts")
def put_texts():
    body = request.get_json(force=True) or {}
    changes = body.get("texts") if isinstance(body.get("texts"), dict) else {}
    warn = {}
    with _lock:
        db = load()
        cur = dict(db["settings"].get("texts") or {})
        for key, val in changes.items():
            if key not in texts.REG:
                continue
            val = str(val or "").replace("\r\n", "\n").replace("\r", "\n")
            val = "\n".join(line.rstrip() for line in val.split("\n")).strip("\n")
            if not val.strip() or val == texts.REG[key]["text"]:
                cur.pop(key, None)                      # blank or the same as the original → back to the original
                continue
            if len(val) > _text_limit(key):
                raise PlanError(f"«{texts.REG[key]['label']}» حداکثر {_text_limit(key)} حرف می‌تونه باشه.".translate(FA))
            cur[key] = val
            bad = texts.unknown_vars(key, val)
            if bad:
                warn[key] = bad
        db["settings"]["texts"] = cur
        save(db)
    return jsonify({**_texts_payload(), "warn": warn})


@app.post("/api/texts/test")
def test_text():
    """Send one message, filled with its sample values, to the manager's own Telegram — to see it for real."""
    b = request.get_json(force=True) or {}
    fid = str(b.get("family") or "")
    fam = texts.FAMILIES.get(fid) or abort(404)
    st = load()["settings"]
    cfg, chat = tg.config(st), _mgr_chat(st)
    if not (cfg.get("token") and chat):
        raise PlanError("اول ربات تلگرام و چت مدیر رو در تنظیمات وصل کنین.")
    draft = b.get("texts") if isinstance(b.get("texts"), dict) else {}

    def one(k):
        if k.startswith("~"):
            return k[1:]
        out = []
        for part in k.split("+"):
            e = texts.REG.get(part)
            if not e:
                continue
            src = draft.get(part) if isinstance(draft.get(part), str) and draft.get(part).strip() else texts.raw(part)
            out.append(texts.fill(src, e["sample"], keep=True))
        return "".join(out)
    comp = fam["compose"] or [k for k in fam["parts"] if texts.REG[k]["kind"] != "button"][:1]
    body = "\n".join(one(k) if k else "" for k in comp).strip()
    rows = [[{"text": one(k)[:64] or "·", "callback_data": "noop"} for k in row] for row in fam["buttons"]]
    try:
        tg.send_text(cfg, chat, None, ("🧪 پیش‌نمایش — " + fam["title"] + "\n\n" + body)[:4000],
                     {"inline_keyboard": rows} if rows else None)
    except tg.TgError as e:
        raise PlanError(f"تلگرام نپذیرفت: {e}")
    return jsonify({"ok": True})


@app.put("/api/settings")
def put_settings():
    body = request.get_json(force=True)
    with _lock:
        db = load()
        st = db["settings"]
        if body.get("rule") in engine.NEXT_RULES:
            st["rule"] = body["rule"]
        cap = body.get("capacity") or {}
        for k in ("recording", "meeting"):
            if k in cap:
                st["capacity"][k] = max(1, min(9, to_int(cap[k], st["capacity"][k])))
        n = body.get("notify") or {}
        for k in ("desktop", "digest"):
            if k in n:
                st["notify"][k] = bool(n[k])
        if "digest_hour" in n:
            st["notify"]["digest_hour"] = max(0, min(23, to_int(n["digest_hour"], 8)))
        bot = n.get("bot") or {}
        if "enabled" in bot:
            st["notify"]["bot"]["enabled"] = bool(bot["enabled"])
        if bot.get("provider") in notifier.BOT_API:
            st["notify"]["bot"]["provider"] = bot["provider"]
        if "chat_id" in bot:
            st["notify"]["bot"]["chat_id"] = str(bot["chat_id"]).strip()
        if str(bot.get("token") or "").strip():
            st["notify"]["bot"]["token"] = str(bot["token"]).strip()
        if bot.get("clear_token"):
            st["notify"]["bot"]["token"] = ""
            st["notify"]["bot"]["enabled"] = False
        t = body.get("telegram") or {}
        if str(t.get("token") or "").strip():
            st["telegram"]["token"] = str(t["token"]).strip()
        if t.get("clear_token"):
            st["telegram"]["token"] = ""
        if "proxy" in t:
            st["telegram"]["proxy"] = str(t["proxy"]).strip()
        tn = body.get("team_notify") or {}
        if "enabled" in tn:
            st["team_notify"]["enabled"] = bool(tn["enabled"])
        for k, lo, hi in (("morning", 5, 13), ("evening", 14, 23)):
            if k in tn:
                st["team_notify"][k] = max(lo, min(hi, to_int(tn[k], st["team_notify"][k])))
        br = body.get("brand") or {}
        for k in ("name", "contact"):
            if k in br:
                st["brand"][k] = str(br[k]).strip()[:120]
        if re.fullmatch(r"#[0-9a-fA-F]{6}", str(br.get("color", ""))):
            st["brand"]["color"] = br["color"]
        if "mgr_name" in body:
            st["mgr_name"] = re.sub(r"\s+", " ", str(body["mgr_name"] or "")).strip()[:40]
        if "mgr_title" in body:
            st["mgr_title"] = _clean_title(body["mgr_title"])
        if "mgr_name" in body or "mgr_title" in body:
            threading.Timer(0.05, _chat_nudge).start()
        if isinstance(body.get("my_roles"), list):
            st["my_roles"] = list(dict.fromkeys(str(r).strip()[:40] for r in body["my_roles"] if str(r).strip()))[:30]
        cn = body.get("client_notify") or {}
        for k in ("enabled", "published", "reports", "recording"):
            if k in cn:
                st["client_notify"][k] = bool(cn[k])
        if "hour" in cn:
            st["client_notify"]["hour"] = max(8, min(20, to_int(cn["hour"], 11)))
        save(db)
        return jsonify(public_settings(st))


# ----------------------------------------------------------------- agenda / conflicts
_EV_CACHE = {"key": None, "events": None}


def fresh_events():
    """(db, events) straight from disk. Building every month's plan is the slowest thing the server
    does, so the result is reused until projects.json changes (or the day turns). Read-only."""
    try:
        stt = os.stat(DATA)
        key = (DATA, stt.st_mtime_ns, stt.st_size, fmt(agenda.today()))
    except OSError:
        key = None
    db = load()
    if key and _EV_CACHE["key"] == key:
        return db, _EV_CACHE["events"]
    evs = agenda.all_events(db)
    if key:
        _EV_CACHE.update(key=key, events=evs)
    return db, evs


@app.get("/api/agenda")
def api_agenda():
    db, events = fresh_events()
    return jsonify({"events": events, "conflicts": agenda.conflicts(db, events),
                    "capacity": agenda.capacity(db), "kinds": {k: v[0] for k, v in agenda.KINDS.items()}})


# ----------------------------------------------------------------- notifications
NOTIFIER = notifier.Notifier(BASE, load, lambda: int(os.environ.get("PORT", 8000)),
                             extra=lambda: auto_send_due())
if SERVER:
    NOTIFIER.url = lambda path="": f"{SERVER_URL}/{path}"
    remote.STATE.update(status="on", url=SERVER_URL, error="", server=True)
    notifier.desktop = lambda *a, **k: (False, "روی سرور اعلان دسکتاپ پشتیبانی نمی‌شه")
_tick0 = NOTIFIER.tick
NOTIFIER.digest_hook = lambda db, title, body: manager_digest(db, title, body)
NOTIFIER.tick = lambda: None if _moved() else _tick0()


@app.get("/api/notify/status")
def notify_status():
    st = NOTIFIER.state()
    db = load()
    return jsonify({"log": st.get("log", [])[:10], "tg_backup": INBOX_STATE.get("tg_backup") or {},
                    "pending": [{"title": t, "body": b} for k, t, b, u in NOTIFIER.due(db)
                                if k not in st.get("sent", {})]})


@app.post("/api/notify/test")
def notify_test():
    b = request.get_json(force=True)
    st = load()["settings"]
    title, body = "ریتم", "اعلان‌ها درست کار می‌کنن. ✓"
    if b.get("channel") == "bot":
        cfg = dict(st["notify"]["bot"])
        for k in ("provider", "chat_id", "token"):
            if str(b.get(k) or "").strip():
                cfg[k] = str(b[k]).strip()
        ok, err = notifier.send_bot(st, cfg, f"{title}\n{body}")
    else:
        ok, err = notifier.desktop(title, body, NOTIFIER.url(""))
    return jsonify({"ok": ok, "error": err})


@app.post("/api/notify/detect-chat")
def notify_detect():
    b = request.get_json(force=True)
    st = load()["settings"]["notify"]["bot"]
    token = str(b.get("token") or "").strip() or st.get("token", "")
    ok, err, chats = notifier.bot_detect_chats(b.get("provider") or st.get("provider"), token)
    return jsonify({"ok": ok, "error": err, "chats": chats})


# ----------------------------------------------------------------- brand logo / client calendar
LOGO_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/svg+xml": "svg", "image/webp": "webp"}


@app.post("/api/brand/logo")
def upload_logo():
    import base64
    b = request.get_json(force=True)
    m = re.fullmatch(r"data:([\w/+.-]+);base64,(.+)", str(b.get("data_url") or ""), re.S)
    if not m or m[1] not in LOGO_TYPES:
        raise PlanError("فقط فایل PNG، JPG، SVG یا WEBP قابل قبوله.")
    if len(m[2]) > 2_800_000:                                  # check before decoding, not after
        raise PlanError("حجم لوگو باید کمتر از ۲ مگابایت باشه.")
    raw = base64.b64decode(m[2])
    if len(raw) > 2_000_000:
        raise PlanError("حجم لوگو باید کمتر از ۲ مگابایت باشه.")
    with _lock:
        db = load()
        old = db["settings"]["brand"].get("logo")
        if old and os.path.exists(os.path.join(BASE, "data", old)):
            os.remove(os.path.join(BASE, "data", old))
        name = f"logo_{int(datetime.now().timestamp())}.{LOGO_TYPES[m[1]]}"
        with open(os.path.join(BASE, "data", name), "wb") as f:
            f.write(raw)
        db["settings"]["brand"]["logo"] = name
        save(db)
        return jsonify(public_settings(db["settings"]))


@app.delete("/api/brand/logo")
def delete_logo():
    with _lock:
        db = load()
        old = db["settings"]["brand"].get("logo")
        if old and os.path.exists(os.path.join(BASE, "data", old)):
            os.remove(os.path.join(BASE, "data", old))
        db["settings"]["brand"]["logo"] = ""
        save(db)
        return jsonify(public_settings(db["settings"]))


@app.get("/brand/<name>")
def brand_file(name):
    if not re.fullmatch(r"logo_\d+\.(png|jpg|svg|webp)", name):
        abort(404)
    return send_from_directory(os.path.join(BASE, "data"), name)


@app.get("/api/date-info")
def api_date_info():
    d = parse_jdate(request.args.get("d"))
    lead = to_int(request.args.get("lead"), 0)
    if request.args.get("mode") == "first_publish":
        start = engine.start_from_first_publish(d, lead)
    else:
        start = d
    scen = start + timedelta(days=lead)
    first = scen + timedelta(days=engine.FIRST_PUBLISH_DAY - 1)
    return jsonify({"start": date_info(start), "scenario_start": date_info(scen), "first_publish": date_info(first)})


@app.get("/api/projects")
def list_projects():
    db = load()
    return jsonify([project_view(db, p) for p in db["projects"]])


@app.post("/api/projects")
def create_project():
    b = request.get_json(force=True)
    with _lock:
        db = load()
        name = str(b.get("name", "")).strip()
        if not name:
            raise PlanError("نام پروژه رو وارد کنین.")
        package = b.get("package")
        if package not in engine.PACKAGES:
            raise PlanError("پکیج رو انتخاب کنین.")
        slug = clean_slug(b.get("slug")) or make_slug(name)
        used = {p["slug"] for p in db["projects"]}
        base, k = slug, 2
        while slug in used:
            slug = f"{base}{k}"
            k += 1
        lead = engine.NEW_PROJECT_LEAD
        start = resolve_start(b, lead)
        project = {
            "id": uuid.uuid4().hex[:10], "name": name, "slug": slug, "package": package,
            "contents": to_int(b.get("contents"), engine.PACKAGES[package]["standard"]),
            "reels_between": to_int(b.get("reels_between"), 3),
            "recordings": to_int(b.get("recordings"), 1),
            "lead_days": lead,
            "first_month": f"{to_int(b.get('month'), 1):02d}",
            "months": [], "created": datetime.now().isoformat(timespec="seconds"),
        }
        month = f"{to_int(b.get('month'), 1):02d}"
        entry = generate(db, project, month, start, name)
        crew = _clean_crew(db, b.get("crew"))
        if crew:
            entry["crew"] = crew
        db["projects"].append(project)
        save(db)
        return jsonify({"project": project_view(db, project), "month": entry})


@app.put("/api/projects/<pid>")
def edit_project(pid):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        p = find(db, pid)
        if "name" in b and str(b["name"]).strip():
            p["name"] = str(b["name"]).strip()
        if b.get("package") in engine.PACKAGES:
            p["package"] = b["package"]
        for key in ("contents", "reels_between", "recordings"):
            if key in b and str(b[key]).strip() != "":
                p[key] = to_int(b[key], p[key])
        if p["recordings"] not in (1, 2):
            raise PlanError("تعداد ضبط باید ۱ یا ۲ باشه.")
        if p["contents"] > len(engine.PACKAGES[p["package"]]["publish"]):
            raise PlanError("تعداد محتوا بیشتر از جدول انتشار پکیجه.")
        save(db)
        return jsonify(project_view(db, p))


@app.delete("/api/projects/<pid>")
def delete_project(pid):
    with _lock:
        db = load()
        p = find(db, pid)
        sec_log("project-deleted", f"پروژه «{p['name']}» حذف شد")
        for m in p["months"]:
            fp = os.path.join(FILES, m["file"])
            if os.path.exists(fp):
                os.remove(fp)
        db["projects"] = [x for x in db["projects"] if x["id"] != pid]
        save(db)
        return jsonify({"ok": True})


@app.post("/api/projects/<pid>/months")
def create_month(pid):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        p = find(db, pid)
        nd = next_defaults(db, p) or {}
        month = f"{to_int(b.get('month'), to_int(nd.get('month'), 1)):02d}"
        lead = month_lead(p, month)
        start = resolve_start(b, lead) if (b.get("start") or b.get("first_publish")) else parse_jdate(nd["start"])
        name = str(b.get("name") or p["name"]).strip()
        entry = generate(db, p, month, start, name)
        entry.pop("calendar_sent", None)
        crew = _clean_crew(db, b["crew"]) if isinstance(b.get("crew"), dict) else (entry.get("crew") or _prev_crew(p, month))
        if crew:
            entry["crew"] = crew
        else:
            entry.pop("crew", None)
        save(db)
    sending = send_after_build(pid, entry["month"])
    return jsonify({"project": project_view(load(), find(load(), pid)), "month": entry, "telegram_sending": sending})


@app.delete("/api/projects/<pid>/months/<month>")
def delete_month(pid, month):
    with _lock:
        db = load()
        p = find(db, pid)
        sec_log("month-deleted", f"ماه {month} «{p['name']}» حذف شد")
        keep = []
        for m in p["months"]:
            if m["month"] == month:
                fp = os.path.join(FILES, m["file"])
                if os.path.exists(fp):
                    os.remove(fp)
            else:
                keep.append(m)
        p["months"] = keep
        save(db)
        return jsonify(project_view(db, p))


# ----------------------------------------------------------------- reality: done + moves
def _month(p, month):
    m = next((x for x in p["months"] if x["month"] == month), None)
    if not m:
        raise PlanError("این ماه پیدا نشد.")
    return m


@app.post("/api/projects/<pid>/months/<month>/done")
def mark_done(pid, month):
    b = request.get_json(force=True)
    keys = [str(k) for k in (b.get("keys") or [])][:500]
    with _lock:
        db = load()
        m = _month(_pfind(db, pid), month)
        _set_done(m, keys, b.get("done", True), None)
        save(db)
    return jsonify({"ok": True})


def _set_done(m, keys, on, by):
    done = m.setdefault("done", {})
    done_by = m.setdefault("done_by", {})
    for k in keys:
        if on:
            done[k] = datetime.now().isoformat(timespec="seconds")
            if by:
                done_by[k] = by
            else:
                done_by.pop(k, None)
        else:
            done.pop(k, None)
            done_by.pop(k, None)
    if m.get("month") == agenda.IN_PID:
        _in_recur(m, keys, on)


# ----------------------------------------------------------------- «کارهای داخلی مجموعه»
# db["internal"] = {"month": "_in", "tasks": [...], "done", "done_by", "notes", "delays"}: shaped like a month, so ticks,
# notes and «عقب افتاد» use the very same code as the plan's tasks. A task: {id, title, who: [member ids | "mgr"],
# date, rep: "" | "w" | "m", link: "" (the office) | project id, desc, by, at, next (id of the occurrence it brought)}.
IN_PID = agenda.IN_PID
IN_REP = {"": "یک‌بار", "w": "هر هفته", "m": "هر ماه"}


def _in_store(db):
    st = db.setdefault("internal", {})
    st["month"] = IN_PID
    st.setdefault("tasks", [])
    return st


def _in_proj(db):
    return {"id": IN_PID, "name": agenda.IN_NAME, "months": [_in_store(db)], "telegram": {}}


def _pfind(db, pid):
    return _in_proj(db) if pid == IN_PID else find(db, pid)


def _pj(db, pid):
    return _in_proj(db) if pid == IN_PID else _proj(db, pid)


def _in_task(db, tid):
    t = next((x for x in _in_store(db)["tasks"] if x["id"] == tid), None)
    if not t:
        raise PlanError("این کار دیگه نیست.")
    return t


def _in_next_date(ds, rep, after):
    """The next occurrence: a week / a month later, and never one that is already behind (a late tick skips ahead).
    «Every month on the 31st» lands on the 30th / 29th in shorter months and goes back to the 31st after."""
    import jdatetime
    d0 = parse_jdate(ds)
    d = d0
    for n in range(1, 400):
        if rep == "w":
            d = d0 + timedelta(days=7 * n)
        else:
            k = d0.month - 1 + n
            y, mo = d0.year + k // 12, k % 12 + 1
            for dd in (d0.day, 30, 29):
                try:
                    d = jdatetime.date(y, mo, min(dd, d0.day))
                    break
                except ValueError:
                    continue
        if d > after:
            return fmt(d)
    return fmt(d)


def _in_recur(st, keys, on):
    tasks = st.get("tasks") or []
    for k in keys:
        t = next((x for x in tasks if x["id"] == k), None)
        if not t or t.get("rep") not in ("w", "m"):
            continue
        if on and not t.get("next"):
            nt = {x: v for x, v in t.items() if x not in ("next",)}
            nt.update(id="i" + uuid.uuid4().hex[:9], date=_in_next_date(t["date"], t["rep"], max(parse_jdate(t["date"]), agenda.today())),
                      at=datetime.now().isoformat(timespec="seconds"), prev=t["id"])
            tasks.append(nt)
            t["next"] = nt["id"]
        elif not on and t.get("next"):          # un-ticked: take back the occurrence it brought, if nobody touched it yet
            nx = next((x for x in tasks if x["id"] == t["next"]), None)
            if not nx or (nx["id"] not in (st.get("done") or {}) and not (st.get("notes") or {}).get(nx["id"]) and not nx.get("next")):
                if nx:
                    tasks.remove(nx)
                t.pop("next", None)


def _in_clean(st):
    """Ticked tasks older than half a year are history; keep the file small."""
    old = fmt(agenda.today() - timedelta(days=180))
    done = st.get("done") or {}
    gone = {t["id"] for t in st["tasks"] if t["id"] in done and t["date"] < old}
    if gone:
        st["tasks"] = [t for t in st["tasks"] if t["id"] not in gone]
        for k in ("done", "done_by", "notes", "delays"):
            for g in gone:
                (st.get(k) or {}).pop(g, None)


def _in_upsert(db, b, by):
    """Create or edit an internal task (manager or «پشتیبان»). Returns (task, newly assigned member ids)."""
    st = _in_store(db)
    title = re.sub(r"\s+", " ", str(b.get("title") or "")).strip()[:160]
    if not title:
        raise PlanError("چه کاری؟ یک خط بنویسین.")
    team = {t["id"] for t in db["settings"].get("team") or []}
    who = list(dict.fromkeys(str(x) for x in (b.get("who") or []) if str(x) in team or str(x) == "mgr"))
    if not who:
        raise PlanError("برای چه کسی؟ دست‌کم یک نفر رو انتخاب کنین.")
    date_s = str(b.get("date") or "").translate(engine._FA_DIGITS).strip()
    try:
        date_s = fmt(parse_jdate(date_s))
    except Exception:  # noqa: BLE001
        raise PlanError("تاریخ درست نیست.")
    rep = str(b.get("rep") or "")
    if rep not in IN_REP:
        rep = ""
    link = str(b.get("link") or "")
    if link and not _proj(db, link):
        link = ""
    desc = str(b.get("desc") or "").strip()[:600]
    if b.get("id"):
        t = _in_task(db, str(b["id"]))
        fresh = [i for i in who if i not in (t.get("who") or [])]
        if t["date"] != date_s and (st.get("delays") or {}).get(t["id"]):
            st["delays"][t["id"]]["resolved"] = True
        t.update(title=title, who=who, date=date_s, rep=rep, link=link, desc=desc)
        if not rep:
            t.pop("next", None)
    else:
        _in_clean(st)
        t = {"id": "i" + uuid.uuid4().hex[:9], "title": title, "who": who, "date": date_s, "rep": rep, "link": link,
             "desc": desc, "by": by, "at": datetime.now().isoformat(timespec="seconds")}
        st["tasks"].append(t)
        fresh = who
    return t, [i for i in fresh if i != "mgr"]


def _in_delete(db, tid):
    """Delete at once; what is returned puts it back exactly (the «برگرداندن» of the toast)."""
    st = _in_store(db)
    t = _in_task(db, tid)
    snap = {"task": dict(t), "prev": next((x["id"] for x in st["tasks"] if x.get("next") == tid), "")}
    st["tasks"].remove(t)
    for k in ("done", "done_by", "notes", "delays"):
        v = (st.get(k) or {}).pop(tid, None)
        if v is not None:
            snap[k] = v
    for x in st["tasks"]:
        if x.get("next") == tid:
            x.pop("next", None)
    return snap


def _in_restore(db, snap):
    st = _in_store(db)
    t = (snap or {}).get("task") or {}
    if not t.get("id") or not t.get("title") or not t.get("date") or any(x["id"] == t["id"] for x in st["tasks"]):
        raise PlanError("برگرداندن ممکن نشد.")
    st["tasks"].append({k: t[k] for k in ("id", "title", "who", "date", "rep", "link", "desc", "by", "at", "next", "prev") if k in t})
    for k in ("done", "done_by", "notes", "delays"):
        if k in snap:
            st.setdefault(k, {})[t["id"]] = snap[k]
    for x in st["tasks"]:
        if x["id"] == snap.get("prev") and not x.get("next"):
            x["next"] = t["id"]


def _in_move(db, key, to, who):
    """An internal task has no plan behind it: moving it is just a new date."""
    st = _in_store(db)
    t = _in_task(db, key)
    old, t["date"] = t["date"], fmt(parse_jdate(to))
    if (st.get("delays") or {}).get(key):
        st["delays"][key]["resolved"] = True
    if old != t["date"]:
        d = parse_jdate(t["date"])
        _add_note(st, key, who, f"جابه‌جا شد به {engine.wd(d)} {agenda.nice(d)}".translate(FA), "move")
    return t


def _in_tell(t_title, date_s, link_name, mids, by):
    """Whoever is given a task hears it once, in their own chat, with a button to their page."""
    try:
        db = load()
        cfg = tg.config(db["settings"])
        if not cfg.get("token") or _moved():
            return
        d = parse_jdate(date_s)
        pub = remote.public_url()
        for mem in db["settings"].get("team") or []:
            if mem["id"] not in mids or not mem.get("chat_id") or mem["name"] == by:
                continue
            text = T("team.new_task", name=mem["name"], task=t_title, project=link_name, date=f"{engine.wd(d)} {agenda.nice(d)}", by=by)
            kb = ({"inline_keyboard": [[{"text": T("btn.my_page"), "web_app": {"url": f"{pub}/me/{mem['me_token']}"}}]]}
                  if pub.startswith("https://") and mem.get("me_token") else None)
            try:
                tg.send_text(cfg, mem["chat_id"], None, text.translate(FA), kb)
            except tg.TgError as er:
                print("internal task message:", mem.get("name"), er)
    except Exception as er:  # noqa: BLE001
        print("internal task message:", type(er).__name__, er)


def _in_tell_bg(db, t, mids, by):
    if mids:
        ln = (_proj(db, t.get("link") or "") or {}).get("name") or agenda.OFFICE
        threading.Thread(target=_in_tell, args=(t["title"], t["date"], ln, mids, by), daemon=True).start()


@app.post("/api/internal")
def internal_save():
    b = request.get_json(force=True)
    with _lock:
        db = load()
        t, fresh = _in_upsert(db, b, "مدیر")
        save(db)
    _in_tell_bg(db, t, fresh, "مدیر")
    return jsonify({"ok": True, "task": t})


@app.post("/api/internal/<tid>/delete")
def internal_delete(tid):
    with _lock:
        db = load()
        snap = _in_delete(db, tid)
        save(db)
    return jsonify({"ok": True, "undo": snap})


@app.post("/api/internal/restore")
def internal_restore():
    b = request.get_json(force=True)
    with _lock:
        db = load()
        _in_restore(db, b.get("undo"))
        save(db)
    return jsonify({"ok": True})


@app.post("/api/internal/<tid>/note")
def internal_note(tid):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        _in_task(db, tid)
        if not str(b.get("text") or "").strip():
            raise PlanError("یادداشت خالیه.")
        _add_note(_in_store(db), tid, "مدیر", b.get("text"), "note", "mgr")
        save(db)
    return jsonify({"ok": True})


@app.post("/api/projects/<pid>/months/<month>/notes/<path:key>")
def mgr_note(pid, month, key):
    """The manager writes in a task's «روند» (a reply the person sees on their page)."""
    b = request.get_json(force=True)
    with _lock:
        db = load()
        p, m, e = _any_event(db, pid, month, key)
        if not _add_note(m, e["key"], "مدیر", b.get("text"), "note", "mgr"):
            raise PlanError("چیزی ننوشته‌اید.")
        save(db)
        lst = m["notes"][e["key"]]
    return jsonify({"ok": True, "notes": lst[-agenda.THREAD_SHOWN:], "notes_n": len(lst)})


@app.post("/api/projects/<pid>/months/<month>/seen/<path:key>")
def mgr_seen(pid, month, key):
    """The manager opened the task: its «روند» is read."""
    with _lock:
        db = load()
        p, m, e = _any_event(db, pid, month, key)
        if (m.get("notes") or {}).get(e["key"]):
            m.setdefault("notes_seen", {})[e["key"]] = datetime.now().isoformat(timespec="milliseconds")
            save(db)
    return jsonify({"ok": True})


@app.put("/api/projects/<pid>/months/<month>/titles")
def set_titles(pid, month):
    """One-line title (idea) per content code; shown in the app and the client calendar."""
    b = request.get_json(force=True)
    items = b.get("titles") if isinstance(b.get("titles"), dict) else {b.get("code"): b.get("title")}
    with _lock:
        db = load()
        m = _month(find(db, pid), month)
        titles = m.setdefault("titles", {})
        for code, title in items.items():
            code = str(code or "").translate(engine._FA_DIGITS)
            if not re.fullmatch(r"\d{4}", code):
                raise PlanError("کد محتوا نامعتبره.")
            title = re.sub(r"\s+", " ", str(title or "")).strip()[:140]
            if title:
                titles[code] = title
            else:
                titles.pop(code, None)
        save(db)
        return jsonify({"ok": True, "titles": titles})


@app.post("/api/projects/<pid>/months/<month>/delays/<key>/resolve")
def resolve_delay(pid, month, key):
    with _lock:
        db = load()
        m = _month(_pfind(db, pid), month)
        d = (m.get("delays") or {}).get(key)
        if d:
            d["resolved"] = True
            save(db)
    return jsonify({"ok": True})


def _diff(before, after):
    a = {t["key"]: t for t in before}
    return [{"key": t["key"], "title": t["title"].rsplit(" | ", 1)[0], "from": fmt(a[t["key"]]["date"]),
             "to": fmt(t["date"]), "days": (t["date"] - a[t["key"]]["date"]).days}
            for t in after if t["key"] in a and t["date"] != a[t["key"]]["date"]]


def _what_if(db, p, m, shifts):
    """Plan + conflicts if this month had `shifts` instead of its current moves."""
    cur = agenda.month_plan(db, p, m)
    new = agenda.month_plan(db, p, m, shifts)
    others = [e for e in agenda.all_events(db) if not (e["pid"] == p["id"] and e["month"] == m["month"])]
    now_conf = agenda.conflicts(db)
    new_conf = agenda.conflicts(db, sorted(others + agenda.month_events(db, p, m, new), key=lambda e: e["date"]))
    sig = lambda c: (c["date"], c["kind"], tuple(sorted(i["pid"] for i in c["items"])))
    old_sigs = {sig(c) for c in now_conf}
    diff = _diff(cur[0], new[0])
    return {
        "changes": diff,
        "publish_moved": sum(1 for c in diff if c["key"].startswith("pub.")),
        "summary": {k: new[1][k] for k in ("first_publish", "last_publish", "next_start", "planning")},
        "before": {k: cur[1][k] for k in ("first_publish", "last_publish", "next_start", "planning")},
        "new_conflicts": [c for c in new_conf if sig(c) not in old_sigs],
        "solved_conflicts": [c for c in now_conf if sig(c) not in {sig(x) for x in new_conf}],
        "warnings": new[3],
    }


def _shift_target(db, p, m, key, date_s):
    base_tasks = agenda.month_plan(db, p, m, {})[0]
    orig = next((t for t in base_tasks if t["key"] == key), None)
    if not orig:
        raise PlanError("این فعالیت پیدا نشد.")
    d = parse_jdate(date_s)
    if reflow.no_friday(key) and engine.is_friday(d):
        raise PlanError("جلسات ضبط و تحلیل روز جمعه برگزار نمی‌شوند. روز دیگری انتخاب کنین.")
    shifts = dict(m.get("shifts") or {})
    if d == orig["date"]:
        shifts.pop(key, None)          # back to the original plan
    else:
        shifts[key] = fmt(d)
    return shifts


@app.post("/api/projects/<pid>/months/<month>/shift")
def shift_task(pid, month):
    return jsonify(_shift_do(pid, month, request.get_json(force=True)))


def _shift_do(pid, month, b, by=None, tell=True):
    with _lock:
        db = load()
        p = find(db, pid)
        m = _month(p, month)
        if b.get("reset_all"):
            shifts = {}
        elif b.get("reset"):
            shifts = {k: v for k, v in (m.get("shifts") or {}).items() if k != b["reset"]}
        else:
            shifts = _shift_target(db, p, m, str(b.get("key") or ""), b.get("date"))
        result = _what_if(db, p, m, shifts)
        if b.get("preview"):
            return result
        m["shifts"] = shifts
        if b.get("key") and (m.get("delays") or {}).get(b["key"]):
            m["delays"][b["key"]]["resolved"] = True
        if by and b.get("key") and b.get("date"):
            d = parse_jdate(b["date"])
            _add_note(m, str(b["key"]), by, f"جابه‌جا شد به {engine.wd(d)} {agenda.nice(d)}".translate(FA), "move")
        regen_month(db, p, m)
        save(db)
    if result["changes"] and tell:
        threading.Thread(target=_tell_moved, args=(pid, month, result["changes"]), daemon=True).start()
    sent = (m.get("calendar_sent") or {}).get("ok")
    client_visible = any(c["key"].split(".")[0] in ("pub", "rep", "meet") or c["key"].endswith(".rec")
                         for c in result["changes"])
    return {**result, "month": m, "project": project_view(load(), find(load(), pid)),
            "offer_resend": bool(sent and client_visible and (p.get("telegram") or {}).get("chat_id"))}


def _tell_moved(pid, month, changes):
    """Each member hears only about their own tasks that moved, in one short message."""
    try:
        db = load()
        cfg = tg.config(db["settings"])
        if not cfg.get("token") or _moved():
            return
        p = find(db, pid)
        m = _month(p, month)
        evs = {e["key"]: e for e in agenda.month_events(db, p, m)}
        today = fmt(agenda.today())
        for mem in db["settings"].get("team") or []:
            if not mem.get("chat_id"):
                continue
            lines = []
            for c in changes:
                e = evs.get(c["key"])
                if not e or e["done"] or not _mine(mem, e) or max(c["from"], c["to"]) < today:
                    continue
                a, b = parse_jdate(c["from"]), parse_jdate(c["to"])
                lines.append(f"• {_me_label(e)} · {p['name']}\n   {engine.wd(a)} {agenda.nice(a)} ← {engine.wd(b)} {agenda.nice(b)}")
            if not lines:
                continue
            text = T("team.moved", name=mem["name"]) + "\n\n" + "\n".join(lines[:12])
            pub = remote.public_url()
            kb = ({"inline_keyboard": [[{"text": T("btn.my_page"), "web_app": {"url": f"{pub}/me/{mem['me_token']}"}}]]}
                  if pub.startswith("https://") and mem.get("me_token") else None)
            try:
                tg.send_text(cfg, mem["chat_id"], None, text.translate(FA), kb)
            except tg.TgError as er:
                print("moved message:", mem.get("name"), er)
    except Exception as er:  # noqa: BLE001
        print("moved message:", type(er).__name__, er)


@app.get("/api/conflicts/suggest")
def conflict_suggest():
    """For a capacity conflict, find the smallest move (±1–3 days, never Friday, never in the past)
    that solves it without creating a new conflict, preferring moves that keep publishing untouched."""
    db = load()
    date_s, kind = request.args.get("date"), request.args.get("kind", "recording")
    conf = next((c for c in agenda.conflicts(db) if c["date"] == date_s and c["kind"] == kind), None)
    if not conf:
        return jsonify({"suggestions": []})
    d0 = parse_jdate(date_s)
    today = agenda.today()
    out = []
    for it in conf["items"]:
        p = next((x for x in db["projects"] if x["id"] == it["pid"]), None)
        if not p or not it.get("key"):
            continue
        m = next(x for x in p["months"] if x["month"] == it["month"])
        for off in (-1, 1, 2, -2, 3, -3):
            nd = d0 + timedelta(days=off)
            if engine.is_friday(nd) or nd <= today:
                continue
            try:
                shifts = _shift_target(db, p, m, it["key"], fmt(nd))
                w = _what_if(db, p, m, shifts)
            except PlanError:
                continue
            if w["new_conflicts"] or not any(c["date"] == date_s and c["kind"] == kind for c in w["solved_conflicts"]):
                continue
            out.append({"pid": p["id"], "project": p["name"], "month": m["month"], "key": it["key"],
                        "codes": it.get("codes", ""), "from": date_s, "to": fmt(nd), "weekday": engine.wd(nd),
                        "days": off, "moved": len(w["changes"]), "publish_moved": w["publish_moved"],
                        "changes": w["changes"], "summary": w["summary"], "before": w["before"]})
    out.sort(key=lambda x: (x["publish_moved"], x["moved"], abs(x["days"]), x["days"] < 0))
    return jsonify({"conflict": conf, "suggestions": out[:3]})


ATTACH_EXT = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}


@app.post("/api/projects/<pid>/months/<month>/attach")
def attach_set(pid, month):
    """A report file or a link (the live post, a report on Drive…) that shows up on the client's page."""
    key = str(request.form.get("key") or (request.get_json(silent=True) or {}).get("key") or "")
    url = str(request.form.get("url") or (request.get_json(silent=True) or {}).get("url") or "").strip()
    clear = bool(request.form.get("clear") or (request.get_json(silent=True) or {}).get("clear"))
    f = request.files.get("file")
    if not re.fullmatch(r"(pub|rep)\.[\w]+", key):
        raise PlanError("پیوست فقط برای انتشار و گزارشه.")
    if url and not re.fullmatch(r"https?://\S{3,600}", url):
        raise PlanError("لینک باید با https:// شروع بشه.")
    rec = None
    if f and f.filename:
        ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
        if ext not in ATTACH_EXT:
            raise PlanError("فایل باید PDF یا عکس باشه.")
        data = f.read(25 * 1024 * 1024 + 1)
        if len(data) > 25 * 1024 * 1024:
            raise PlanError("فایل بزرگ‌تر از ۲۵ مگابایته.")
        os.makedirs(os.path.join(FILES, "attach"), exist_ok=True)
        name = f"{pid}_{month}_{key.replace('.', '-')}_{_secrets.token_hex(4)}.{ext}"
        with open(os.path.join(FILES, "attach", name), "wb") as out:
            out.write(data)
        rec = {"file": name, "name": f.filename[:80], "at": datetime.now().isoformat(timespec="seconds")}
    elif url:
        rec = {"url": url, "at": datetime.now().isoformat(timespec="seconds")}
    with _lock:
        db = load()
        p = find(db, pid)
        m = _month(p, month)
        att = m.setdefault("attach", {})
        old = att.get(key) or {}
        if clear or rec:
            if old.get("file") and (clear or rec.get("file") or rec.get("url")):
                try:
                    os.remove(os.path.join(FILES, "attach", old["file"]))
                except OSError:
                    pass
            if clear:
                att.pop(key, None)
            else:
                att[key] = rec
            save(db)
    return jsonify({"ok": True, "attach": (m.get("attach") or {}).get(key), "project": project_view(load(), find(load(), pid))})


@app.get("/files/<path:name>")
def download(name):
    return send_from_directory(FILES, name, as_attachment=True)


# ----------------------------------------------------------------- telegram groups
AUTO_MODES = ("day0", "build", "manual")


def calendar_caption(p, m, db=None, hide=()):
    """The month as a person would write it: when each piece goes out, and the days the client is needed. No codes."""
    s = m["summary"]
    nice = lambda d: agenda.nice(parse_jdate(d))
    recs = "، ".join(f"{r['weekday']} {nice(r['date'])}" for r in s.get("recording_sessions", []))
    lines = [T("cal.head", month=m["month"], project=re.sub(r"\s*\(.*?\)\s*", " ", m["name"]).strip()),
             T("cal.range", n=s["contents"], first=nice(s["first_publish"]["date"]), last=nice(s["last_publish"]["date"]))]
    if recs:
        lines.append(T("cal.rec", recs=recs))
    if db is not None:
        evs = agenda.month_events(db, p, m)
        pubs = [e for e in evs if e["kind"] == "publish"]
        if pubs:
            lines.append("")
            for e in pubs:
                d = parse_jdate(e["date"])
                kind = "اسلاید" if e["ctype"] == "اسلاید" else "ریل"
                lines.append(f"• {engine.wd(d)} {agenda.nice(d)} — " + (f"«{e['ctitle']}» ({kind})" if e.get("ctitle") else kind))
        extra = []
        for kind, lab in (("report", "📊 گزارش"), ("meeting", "🤝 جلسه تحلیل")):
            if kind in hide:
                continue
            ds = [nice(e["date"]) for e in evs if e["kind"] == kind]
            if ds:
                extra.append(f"{lab}: {'، '.join(ds)}")
        if extra:
            lines += [""] + extra
    return "\n".join(lines).translate(FA)


def send_calendar(pid, month, trigger="manual"):
    """Post the month's calendar as a message (with the client-page button) to the project's Telegram topic."""
    db = load()
    p = find(db, pid)
    link = p.get("telegram") or {}
    if not link.get("chat_id"):
        raise PlanError("این پروژه به گروه تلگرامی وصل نیست.")
    m = next((x for x in p["months"] if x["month"] == month), None)
    if not m:
        raise PlanError("این ماه پیدا نشد.")
    cfg = tg.config(db["settings"])
    hide = [k for k in ("report", "meeting") if not link.get(f"include_{k}s", True)]
    result = {"at": datetime.now().isoformat(timespec="seconds"), "trigger": trigger,
              "chat_title": link.get("chat_title", ""), "topic_name": link.get("topic_name", "")}
    want_ok = link.get("approval", False)
    try:
        caption = calendar_caption(p, m, db, hide)
        changes = [c for c in _client_changes(db, p, m) if c["type"] != "added"]
        if m.get("calendar_sent", {}).get("ok"):
            head = T("cal.revised")
            if changes:
                head += "\n" + "\n".join("• " + c["text"] for c in changes[:12])
            caption = (head + "\n\n" + caption).translate(FA)
        if want_ok:
            caption += "\n\n" + T("cal.ask")
        kb = approval_markup(pid, month, p) if want_ok else _page_kb(p)
        r = _tg_client_text(cfg, p, "cal", caption[:4000], kb)
        result.update(ok=True, msg_id=r.get("message_id"))
        push_client(p, "cal", T("push.cal_t", month=int(month)), T("push.cal_b" if want_ok else "push.cal_info_b"),
                    tag="cal" + month)
    except tg.TgError as e:
        result.update(ok=False, error=str(e))
    with _lock:
        db = load()
        p = find(db, pid)
        mm = next((x for x in p["months"] if x["month"] == month), None)
        if mm is not None:
            prev = mm.get("calendar_sent") or {}
            result["attempts"] = (prev.get("attempts", 0) + 1) if not prev.get("ok") else 1
            if result["ok"]:
                if mm.get("approval"):
                    mm.setdefault("approval_history", []).append(mm["approval"])
                    mm["approval_history"] = mm["approval_history"][-10:]
                old = mm.get("approval") or {}
                keep = old.get("status") == "approved" and not want_ok      # a correction of an approved month stays approved
                mm["approval"] = dict(old) if keep else {"status": "pending", "reminders": 0} if want_ok else {"status": "informed"}
                mm["approval"].pop("lapsed_at", None)
                if old.get("snap"):
                    mm["approval"].update(snap=old["snap"], snap_at=old.get("snap_at"))
                elif not want_ok:                         # changes from now on are shown to the client
                    mm["approval"].update(snap=_client_snap(db, p, mm), snap_at=result["at"])
                cs = mm.setdefault("client_notified", {})
                for c in _client_changes(db, p, mm):
                    cs["chg:" + c["id"]] = result["at"]
            stored = result
            if not result["ok"] and prev.get("ok"):     # a failed re-send must not hide the earlier success
                stored = {**prev, "last_error": result.get("error"), "error_at": result["at"]}
            mm["calendar_sent"] = stored
            save(db)
    return result


def _page_kb(p, rows=None):
    """Inline keyboard with the client's page button under any other rows (no https address: just the rows)."""
    rows = list((rows or {}).get("inline_keyboard") or [])
    url = _client_url(p) if p else ""
    if url:
        rows.append([{"text": T("btn.open_cal"), "url": url}])
    return {"inline_keyboard": rows} if rows else None


def approval_markup(pid, month, p=None):
    if p is None:
        p = _proj(load(), pid)
    return _page_kb(p, tg.buttons([[(T("btn.cal_ok"), f"ap|{pid}|{month}|ok"), (T("btn.cal_chg"), f"ap|{pid}|{month}|chg")]]))


def _day0(m):
    s = m["summary"]
    start = parse_jdate(s["start"]["date"])
    return start if s.get("lead") else start - timedelta(days=1)


def auto_send_due():
    """Called by the background scheduler: send calendars whose day-0 has come (mode 'day0')."""
    if _moved():
        return
    db = load()
    today = agenda.today()
    for p in db["projects"]:
        link = p.get("telegram") or {}
        if not link.get("chat_id") or link.get("auto", "day0") != "day0":
            continue
        for m in p["months"][-2:]:
            sent = m.get("calendar_sent") or {}
            if sent.get("ok") or sent.get("attempts", 0) >= 5:
                continue
            if sent.get("at", "")[:10] == datetime.now().date().isoformat() and sent.get("attempts", 0) >= 3:
                continue
            fresh = fmt(_day0(m)) >= link.get("linked_day", "") or m.get("created", "") >= link.get("linked_at", "")
            if fresh and _day0(m) <= today <= parse_jdate(m["summary"]["last_publish"]["date"]):
                r = send_calendar(p["id"], m["month"], "auto")
                title = T("mgr.autocal_title", month=m["month"], project=p["name"])
                body = (T("mgr.autocal_ok", chat=link.get("chat_title", "")) if r.get("ok")
                        else T("mgr.autocal_fail", error=r.get("error")))
                NOTIFIER.deliver(db["settings"], title, body, NOTIFIER.url(""))
    approval_reminders()
    try:
        approval_lapse()
    except Exception as e:  # noqa: BLE001
        print("approval lapse:", type(e).__name__, e)
    try:
        client_late()
    except Exception as e:  # noqa: BLE001
        print("client late:", type(e).__name__, e)
    team_tick()
    try:
        tg_backup()
    except Exception as e:  # noqa: BLE001
        print("tg backup:", type(e).__name__, e)
    try:
        video_cleanup()
    except Exception as e:  # noqa: BLE001
        print("video cleanup:", type(e).__name__, e)
    try:
        voice_cleanup()
    except Exception as e:  # noqa: BLE001
        print("voice cleanup:", type(e).__name__, e)
    try:
        client_news()
    except Exception as e:  # noqa: BLE001 — news must never stop the scheduler
        print("client news:", type(e).__name__, e)
    try:
        client_change_news()
    except Exception as e:  # noqa: BLE001
        print("client change news:", type(e).__name__, e)
    try:
        scenario_news()
    except Exception as e:  # noqa: BLE001
        print("scenario news:", type(e).__name__, e)
    try:
        video_backfill()
    except Exception as e:  # noqa: BLE001
        print("video backfill:", type(e).__name__, e)


def client_change_news(now=None, settle=600):
    """After approval, the client hears about a moved date in their group — once, after the edits settle."""
    now = now or datetime.now()
    db = load()
    cn = db["settings"].get("client_notify") or {}
    cfg = tg.config(db["settings"])
    if not cn.get("enabled", True) or not cn.get("changes", True) or not cfg.get("token"):
        return
    for p in db["projects"]:
        link = p.get("telegram") or {}
        if not link.get("chat_id"):
            continue
        for m in p["months"]:
            if not (m.get("approval") or {}).get("snap") or m["summary"]["last_publish"]["date"] < fmt(agenda.today()):
                continue
            sent = m.get("client_notified") or {}
            fresh = [c for c in _client_changes(db, p, m) if "chg:" + c["id"] not in sent]
            if not fresh and not any(k.startswith("pend:") for k in sent):
                continue
            stamp = now.isoformat(timespec="seconds")
            ready = [c for c in fresh if sent.get("pend:" + c["id"]) and
                     (now - datetime.fromisoformat(sent["pend:" + c["id"]])).total_seconds() >= settle]
            ok = False
            if ready:
                text = (T("chg.one" if len(ready) == 1 else "chg.many", month=int(m["month"])) + "\n"
                        + "\n".join("• " + c["text"] for c in ready[:12])).translate(FA)
                try:
                    _tg_client_text(cfg, p, "cal", text, _page_kb(p))
                    ok = True
                except tg.TgError as e:
                    print("client change news:", e)
            with _lock:
                d2 = load()
                mm = next((x for x in (_proj(d2, p["id"]) or {"months": []})["months"] if x["month"] == m["month"]), None)
                if mm is None:
                    continue
                cs = mm.setdefault("client_notified", {})
                live = {c["id"] for c in fresh}
                for k in [k for k in cs if k.startswith("pend:") and k[5:] not in live]:
                    cs.pop(k)                          # moved back before anyone was told: nothing to say
                for c in fresh:
                    cs.setdefault("pend:" + c["id"], stamp)
                if ok:
                    for c in ready:
                        cs["chg:" + c["id"]] = stamp
                        cs.pop("pend:" + c["id"], None)
                save(d2)


# ----------------------------------------------------------------- push: the client's phone, for the few moments that matter
PUSH_FILE = os.path.join(DATA_DIR, "data", "push.json")
_push_lock = threading.Lock()
# only real push services: the server never POSTs to an address a visitor made up
PUSH_HOSTS = ("fcm.googleapis.com", ".push.apple.com", ".push.services.mozilla.com", "push.services.mozilla.com",
              ".notify.windows.com", "updates.push.services.mozilla.com")


def _push_db():
    try:
        with open(PUSH_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if not (d.get("key") or {}).get("d"):
        k, pub = webpush.new_key()
        d["key"] = {"d": format(k, "064x"), "pub": webpush.b64u(pub)}
        _push_write(d)
    d.setdefault("subs", {})
    return d


def _push_write(d):
    os.makedirs(os.path.dirname(PUSH_FILE), exist_ok=True)
    tmp = PUSH_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, PUSH_FILE)


def push_public_key():
    with _push_lock:
        return _push_db()["key"]["pub"]


def _push_ok_endpoint(ep):
    try:
        u = urllib.parse.urlsplit(str(ep or ""))
    except ValueError:
        return False
    h = (u.hostname or "").lower()
    return u.scheme == "https" and any(h == x.lstrip(".") or (x.startswith(".") and h.endswith(x)) for x in PUSH_HOSTS)


def push_count(pid):
    with _push_lock:
        return len(_push_db()["subs"].get(pid) or [])


def push_client(p, kind, title, body, tag=None, wait=False, open_=""):
    """The same moment as the group message, on the phones of the client's people who said «خبرم کن».
    Never blocks the caller; a phone that left (404/410) is forgotten."""
    if not p or not p.get("client_token"):
        return
    with _push_lock:
        d = _push_db()
        subs = list(d["subs"].get(p["id"]) or [])
        key, subject = d["key"], d.get("subject") or "mailto:ritm@localhost"
    if not subs:
        return
    q = ("?open=" + urllib.parse.quote(open_, safe=":")) if open_ else ""     # «month:code» → that content opens on tap
    data = {"title": str(title).translate(FA)[:120], "body": str(body).translate(FA)[:240], "url": f"/c/{p['client_token']}{q}", "tag": tag or kind,
            "kind": kind}

    def go():
        gone = []
        for sub in subs:
            try:
                webpush.send(sub, data, int(key["d"], 16), webpush.unb64u(key["pub"]), subject,
                             urgency="high")
            except webpush.Gone:
                gone.append(sub.get("endpoint"))
            except RuntimeError as e:
                print("push:", e)
        if gone:
            with _push_lock:
                d2 = _push_db()
                d2["subs"][p["id"]] = [x for x in d2["subs"].get(p["id"]) or [] if x.get("endpoint") not in gone]
                _push_write(d2)
    t = threading.Thread(target=go, daemon=True, name="push")
    t.start()
    if wait:
        t.join(30)


def _client_url(p):
    pub = remote.public_url()
    return f"{pub}/c/{p['client_token']}" if pub.startswith("https://") and p.get("client_token") else ""


def client_news(now=None):
    """What the client cares about, said once in their group: on Thursdays a word on what went live that week, a report
    that's ready, and a heads-up the day before a recording. Only fresh things (never a flood after back-filling ticks)."""
    now = now or datetime.now()
    db = load()
    cn = db["settings"].get("client_notify") or {}
    cfg = tg.config(db["settings"])
    if not cn.get("enabled", True) or not cfg.get("token"):
        return
    today = agenda.today()
    tomorrow = fmt(today + timedelta(days=1))
    recent = (now - timedelta(hours=6)).isoformat(timespec="seconds")
    old_ok = fmt(today - timedelta(days=3))
    weekly = cn.get("published_weekly", True)
    push_later, said = [], set()
    for p in db["projects"]:
        link = p.get("telegram") or {}
        if not link.get("chat_id"):
            continue
        url = _client_url(p)
        for m in p["months"][-2:]:
            evs = agenda.month_events(db, p, m)
            sent = m.get("client_notified") or {}
            outbox = []
            for e in evs:
                k = e["key"]
                if not k or k in sent or (e["kind"] == "recording" and f"{k}@{e['date']}" in sent):
                    continue
                if e["kind"] == "publish" and cn.get("published", True) and e["done"]:
                    if not weekly and e.get("done_at", "") >= recent and e["date"] >= old_ok:
                        pubs = [x for x in evs if x["kind"] == "publish"]
                        n = sum(1 for x in pubs if x["done"])
                        outbox.append((k, T("news.one", what=_plain_name(e), done=n, total=len(pubs)), None))
                    else:
                        outbox.append((k, None, None))           # said in the weekly word (or an old tick): remember silently
                elif e["kind"] == "report" and cn.get("reports", True) and e["done"]:
                    if e.get("done_at", "") >= recent and e["date"] >= old_ok:
                        att = (m.get("attach") or {}).get(k) or {}
                        see = {"inline_keyboard": [[{"text": T("btn.see_report"), "url": url}]]} if att and url else None
                        outbox.append((k, T("news.report", title=e["title"]), see))
                        push_later.append((p, "report", T("push.report_t", title=e["title"]), T("push.report_b"), k))
                    else:
                        outbox.append((k, None, None))
                elif (e["kind"] == "recording" and cn.get("recording", True) and e["date"] == tomorrow
                      and now.hour >= int(cn.get("hour", 11)) and now.hour < 21):
                    d = parse_jdate(e["date"])
                    extra = ""
                    if e.get("codes"):
                        a, _, b = str(e["codes"]).partition(" تا ")
                        try:
                            n = engine.cnum(b or a) - engine.cnum(a) + 1
                            extra = "\n" + T("news.rec_codes", n=n) if n > 1 else ""
                        except (ValueError, TypeError):
                            extra = ""
                    when = f"{engine.wd(d)} {agenda.nice(d)}"
                    outbox.append((f"{k}@{e['date']}", T("news.rec", date=when) + extra, None))
                    push_later.append((p, "rec", T("push.rec_t"), T("push.rec_b", date=when), f"{k}@{e['date']}"))
            if not outbox:
                continue
            delivered = []
            for k, text, mk in outbox[:4]:
                if text:
                    try:
                        _tg_client_text(cfg, p, "news", text.translate(FA), mk)
                    except tg.TgError as er:
                        print("client news:", er)
                        continue
                    said.add((p["id"], k))
                delivered.append(k)
            delivered += [k for k, t, _ in outbox[4:] if not t]
            if delivered:
                _client_mark(p["id"], m["month"], delivered, now)
        if weekly and cn.get("published", True):
            _weekly_published(cfg, db, p, link, None, today, now, cn)
    for p, kind, title, body, tag in push_later:
        if (p["id"], tag) in said:                     # the same moment, on the phone too (only what was really said)
            push_client(p, kind, title, body, tag=tag)


def _plain_name(e):
    """How the client names a content: its title, or «ریل ۸ دی» — never the team's code."""
    if e.get("ctitle"):
        return f"«{e['ctitle']}»"
    return f"{'اسلاید' if e.get('ctype') == 'اسلاید' else 'ریل'} {agenda.nice(parse_jdate(e['date']))}"


def _client_mark(pid, month, keys, now):
    with _lock:
        d2 = load()
        mm = next((x for x in (_proj(d2, pid) or {"months": []})["months"] if x["month"] == month), None)
        if mm is None:
            return
        cs = mm.setdefault("client_notified", {})
        for k in keys:
            cs[k] = now.isoformat(timespec="seconds")
        if len(cs) > 300:
            for old in sorted(cs, key=cs.get)[:100]:
                cs.pop(old, None)
        save(d2)


def _weekly_published(cfg, db, p, link, kb, today, now, cn):
    """Thursdays (from the morning hour): one friendly word on the week's published contents. Nothing to say: silence."""
    if today.weekday() != 5 or not (int(cn.get("hour", 11)) <= now.hour < 21):     # jdatetime: Saturday 0 … Thursday 5
        return
    last = p["months"][-1] if p["months"] else None
    key = "wk:" + fmt(today)
    if not last or key in (last.get("client_notified") or {}):
        return
    start, done, month_of = fmt(today - timedelta(days=6)), [], None
    for m in p["months"][-2:]:
        for e in agenda.month_events(db, p, m):
            if e["kind"] == "publish" and e["done"] and start <= e["date"] <= fmt(today):
                done.append(e)
                month_of = m
    if done:
        names = [_plain_name(e) for e in done]
        shown = "، ".join(names[:4]) + (" " + T("news.more", n=len(names) - 4) if len(names) > 4 else "")
        pubs = [x for x in agenda.month_events(db, p, month_of) if x["kind"] == "publish"]
        n = sum(1 for x in pubs if x["done"])
        text = T("news.weekly", n=len(done), names=shown, done=n, total=len(pubs)).translate(FA)
        try:
            _tg_client_text(cfg, p, "news", text, kb)
        except tg.TgError as e:
            print("weekly published:", e)
            return
    _client_mark(p["id"], last["month"], [key], now)


def approval_reminders(now=None):
    """Polite reminder in the topic if the client hasn't answered: 2 and 4 days after sending, max twice,
    during working hours, never on Friday, and only until the first publish."""
    now = now or datetime.now()
    today = agenda.today()
    if not (10 <= now.hour < 19) or engine.is_friday(today):
        return
    db = load()
    cfg = tg.config(db["settings"])
    for p in db["projects"]:
        link = p.get("telegram") or {}
        if not link.get("chat_id") or not link.get("approval", False):
            continue
        for m in p["months"][-2:]:
            cs, ap = m.get("calendar_sent") or {}, m.get("approval") or {}
            if not cs.get("ok") or not cs.get("msg_id") or ap.get("status") != "pending":
                continue
            if today > parse_jdate(m["summary"]["first_publish"]["date"]):
                continue
            days = (now - datetime.fromisoformat(cs["at"])).days
            n = ap.get("reminders", 0)
            if not (n == 0 and days >= 2):                # one gentle reminder, not a chase
                continue
            text = T("cal.remind", month=int(m["month"])).translate(FA)
            try:
                _tg_client_text(cfg, p, "cal", text,
                             approval_markup(p["id"], m["month"]), reply_to=cs["msg_id"])
            except tg.TgError as e:
                print("reminder:", e)
                continue
            push_client(p, "remind", T("push.remind_t", month=int(m["month"])), T("push.remind_b"), tag="cal" + m["month"])
            with _lock:
                d2 = load()
                mm = next((x for x in (_proj(d2, p["id"]) or {"months": []})["months"] if x["month"] == m["month"]), None)
                if mm and (mm.get("approval") or {}).get("status") == "pending":
                    mm["approval"]["reminders"] = n + 1
                    mm["approval"]["last_reminder"] = now.isoformat(timespec="seconds")
                    save(d2)


FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def approval_lapse(today=None):
    """A calendar question nobody answered before the first publish is not a question any more: close it quietly
    (the client page stops asking; later changes are still shown to them)."""
    today = today or agenda.today()
    with _lock:
        db = load()
        changed = False
        for p in db["projects"]:
            for m in p["months"]:
                ap = m.get("approval") or {}
                if ap.get("status") == "pending" and today > parse_jdate(m["summary"]["first_publish"]["date"]):
                    ap.update(status="lapsed", lapsed_at=datetime.now().isoformat(timespec="seconds"))
                    if "snap" not in ap:
                        ap.update(snap=_client_snap(db, p, m), snap_at=ap["lapsed_at"])
                    m["approval"] = ap
                    changed = True
        if changed:
            save(db)


# ----------------------------------------------------------------- client deadlines: every question to the client has a due time
DUE_HOUR = 18


def _dues(db, p, m, evs=None):
    """{code: {"scn": jdate, "vid": jdate}} — a scenario is needed the day before its recording, a video the day before
    it is published (both by 18:00). Dates follow the plan as moved."""
    evs = evs if evs is not None else agenda.month_events(db, p, m)
    rec_of = {}
    for e in evs:
        if e["kind"] == "recording" and e.get("codes"):
            a, _, b = str(e["codes"]).partition(" تا ")
            try:
                lo, hi = engine.cnum(a), engine.cnum(b or a)
            except ValueError:
                continue
            for i in range(lo, hi + 1):
                rec_of.setdefault(engine.ccode(m["month"], i), e["date"])
    out = {}
    for e in evs:
        if e["kind"] == "publish" and e.get("code"):
            d = {"vid": fmt(parse_jdate(e["date"]) - timedelta(days=1))}
            if rec_of.get(e["code"]):
                d["scn"] = fmt(parse_jdate(rec_of[e["code"]]) - timedelta(days=1))
            out[e["code"]] = d
    return out


def _due_dt(ds):
    return datetime.combine(parse_jdate(ds).togregorian(), datetime.min.time()).replace(hour=DUE_HOUR)


def _due_view(ds, now=None):
    now = now or datetime.now()
    d, today = parse_jdate(ds), agenda.today()
    late = now >= _due_dt(ds)
    x = (d - today).days
    if late:
        txt = "مهلتش گذشته؛ هر چه زودتر لطفاً"
    elif x == 0:
        txt = f"تا امروز ساعت {DUE_HOUR}"
    elif x == 1:
        txt = f"تا فردا ساعت {DUE_HOUR}"
    else:
        txt = f"تا {engine.wd(d)} {agenda.nice(d)}، ساعت {DUE_HOUR}"
    return {"due": ds, "txt": txt.translate(FA), "late": late, "soon": not late and x <= 1}


def _client_waiting(db, p, m, evs=None, now=None):
    """What this month is waiting on the client for: sent scenarios and videos, each with its due time."""
    today = fmt(agenda.today())
    if m["summary"]["last_publish"]["date"] < today:
        return []
    dues = _dues(db, p, m, evs)
    out = []
    for code, s in (m.get("scenarios") or {}).items():
        if s.get("pub") and s.get("state") == "sent" and dues.get(code, {}).get("scn"):
            out.append({"t": "scn", "code": code, **_due_view(dues[code]["scn"], now)})
    for code, v in (m.get("videos") or {}).items():
        if (v.get("state") or "sent") == "sent" and v.get("cur") and dues.get(code, {}).get("vid"):
            out.append({"t": "vid", "code": code, **_due_view(dues[code]["vid"], now)})
    return sorted(out, key=lambda w: (w["due"], w["t"] != "scn", w["code"]))


def client_late(now=None):
    """Past the due time and still no answer from the client: the manager hears it once (per version)."""
    now = now or datetime.now()
    with _lock:
        db = load()
        news = []
        for p in db["projects"]:
            lines = []
            for m in p["months"][-2:]:
                evs = None
                for w in _client_waiting(db, p, m, evs, now):
                    if not w["late"]:
                        continue
                    box = (m.get("scenarios") if w["t"] == "scn" else m.get("videos")) or {}
                    it = box.get(w["code"]) or {}
                    if it.get("late_told") == it.get("v", 1):
                        continue
                    it["late_told"] = it.get("v", 1)
                    d = parse_jdate(w["due"]) + timedelta(days=1)
                    lines.append((w["t"], w["code"], d))
            if lines:
                news.append((p, lines))
        if news:
            save(db)
        st = db["settings"]
    for p, lines in news:
        scn = [x for x in lines if x[0] == "scn"]
        vid = [x for x in lines if x[0] == "vid"]
        body = []
        if scn:
            body.append(T("mgr.lapse_scn", codes="، ".join(engine.clabel(c) for _, c, _ in scn), date=f"{engine.wd(scn[0][2])} {agenda.nice(scn[0][2])}"))
        if vid:
            body.append(T("mgr.lapse_vid", codes="، ".join(engine.clabel(c) for _, c, _ in vid), date=f"{engine.wd(vid[0][2])} {agenda.nice(vid[0][2])}"))
        body.append(T("mgr.lapse_hint"))
        NOTIFIER.deliver(st, T("mgr.lapse_title", project=p["name"]).translate(FA), "\n".join(body).translate(FA), NOTIFIER.url(f"#/p/{p['id']}"))


# ----------------------------------------------------------------- the work is the tick: finished steps tick their own tasks
def _rec_groups(m):
    """[(«r1», [codes…]), …] — the contents of each recording."""
    sess = (m.get("summary") or {}).get("recording_sessions") or []
    return [(f"r{i + 1}", _scenario_codes(m, f"r{i + 1}.scen1")) for i in range(len(sess))]


def _auto_ticks(m, who):
    """Scenarios of a recording all sent -> its writing days are done; all approved by the client -> «follow up the
    approval» is done; all shot -> the recording is done. Only ever ticks; never unticks what a person did."""
    sc, shot, done = m.get("scenarios") or {}, m.get("shot") or {}, m.get("done") or {}
    add = []
    for R, codes in _rec_groups(m):
        if not codes:
            continue
        if all((sc.get(c) or {}).get("pub") for c in codes):
            add += [f"{R}.scen1", f"{R}.scen2"]
        if all((sc.get(c) or {}).get("state") == "approved" for c in codes):
            add.append(f"{R}.approve")
        if all(c in shot for c in codes):
            add.append(f"{R}.rec")
    add = [k for k in dict.fromkeys(add) if k not in done]
    if add:
        _set_done(m, add, True, who)
    return add


def _proj(db, pid):
    return next((x for x in db["projects"] if x["id"] == pid), None)


def send_after_build(pid, month):
    p = find(load(), pid)
    if (p.get("telegram") or {}).get("chat_id") and p["telegram"].get("auto") == "build":
        threading.Thread(target=lambda: send_calendar(pid, month, "build"), daemon=True).start()
        return True
    return False


# ----------------------------------------------------------------- telegram inbox (the bot listens)
TG_STATE = os.path.join(DATA_DIR, "data", "tg_state.json")
_tg_lock = threading.RLock()
INBOX = {"ok": False, "error": "", "running": False}


def _load_tg_state():
    try:
        with open(TG_STATE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


INBOX_STATE = _load_tg_state()
if INBOX_STATE.get("code_format") == "nnmm":               # the same one-time fix for the bot's memory
    for _r in (INBOX_STATE.get("vreply") or {}).values():
        _r["code"] = _old_code(str(_r.get("month") or ""), _r.get("code")) or _r.get("code")
    INBOX_STATE.pop("title_pending", None)
    INBOX_STATE["code_format"] = CODE_FORMAT


def _save_tg_state():
    tmp = TG_STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(INBOX_STATE, f, ensure_ascii=False, indent=1)
    os.replace(tmp, TG_STATE)


def _norm(t):
    t = re.sub(r"\(.*?\)", "", t or "")
    t = t.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").replace("ـ", "")
    return re.sub(r"\s+", " ", t).strip().lower()


def match_projects(db, text):
    q = _norm(text)
    if not q:
        return []
    exact = [p for p in db["projects"] if _norm(p["name"]) == q]
    if exact:
        return exact
    return [p for p in db["projects"]
            if q in _norm(p["name"]) or _norm(p["name"]) in q or all(w in _norm(p["name"]) for w in q.split())]


def new_code(kind, pid=""):
    import secrets
    code = {"link": "L", "team": "T"}.get(kind, "N") + secrets.token_urlsafe(6).replace("-", "x").replace("_", "y")
    with _tg_lock:
        codes = {k: v for k, v in INBOX_STATE.get("codes", {}).items() if v["exp"] > time.time()}
        codes[code] = {"kind": kind, "pid": pid, "exp": time.time() + 3600}
        INBOX_STATE["codes"] = codes
        _save_tg_state()
    return code


# ---- round 39: each kind of message to the client can go to its own topic of the client's group
TOPIC_KINDS = (("cal", "تقویم ماه، تغییرات و یادآوری تأیید"), ("scn", "سناریوها"), ("vid", "ویدیوها"),
               ("news", "خبر روز ضبط، انتشار و خلاصه هفتگی"), ("link", "لینک صفحه کارفرما"))


def _client_thread(p, kind):
    """The topic for this kind: the one the manager picked (0 = General), else the topic the group was linked in."""
    link = p.get("telegram") or {}
    t = (link.get("topics") or {}).get(kind)
    if t is None:
        return link.get("thread_id") or None
    return int(t) or None


def _tg_client_text(cfg, p, kind, text, kb=None, **kw):
    """Send to the client's group in the topic of this kind; a topic that was deleted falls back to the main one."""
    link = p["telegram"]
    th, main = _client_thread(p, kind), link.get("thread_id") or None
    try:
        return tg.send_text(cfg, link["chat_id"], th, text, kb, **kw)
    except tg.TgError as e:
        if th == main or not _topicish(e):
            raise
        print("topic fallback:", kind, e)
        return tg.send_text(cfg, link["chat_id"], main, text, kb, **kw)


def link_project(pid, chat_id, chat_title, thread_id, topic_name):
    with _lock:
        db = load()
        p = _proj(db, pid)
        if not p:
            return None
        old = p.get("telegram") or {}
        same_chat = str(old.get("chat_id")) == str(chat_id)
        p["telegram"] = {
            "chat_id": str(chat_id), "chat_title": chat_title or old.get("chat_title", ""),
            "thread_id": thread_id, "topic_name": topic_name or "",
            "auto": old.get("auto", "day0"), "approval": old.get("approval", False),
            "include_reports": old.get("include_reports", False), "include_meetings": old.get("include_meetings", True),
            "linked_at": old.get("linked_at") if same_chat and old.get("linked_at") else datetime.now().isoformat(timespec="seconds"),
            "linked_day": old.get("linked_day") if same_chat and old.get("linked_day") else fmt(agenda.today()),
            "linked_via": "bot",
        }
        if same_chat and old.get("edit_thread"):
            p["telegram"].update(edit_thread=old["edit_thread"], edit_topic=old.get("edit_topic", ""))
        if same_chat and old.get("topics"):
            p["telegram"]["topics"] = old["topics"]
        save(db)
        return p


def set_edit_topic(pid, thread, topic_name, chat_id=None):
    """The «edit files» topic of a project (None turns it off). Only within the group the project is linked to."""
    with _lock:
        db = load()
        p = _proj(db, pid)
        l = (p or {}).get("telegram")
        if not l or (chat_id is not None and str(l.get("chat_id")) != str(chat_id)):
            return None
        if thread:
            l.update(edit_thread=int(thread), edit_topic=topic_name or f"تاپیک #{thread}")
        else:
            l.pop("edit_thread", None)
            l.pop("edit_topic", None)
        save(db)
        return p


def set_arch_topic(mid, chat_id, thread, topic_name):
    """One editor's archive topic. Every upload of theirs also lands here (None clears it)."""
    with _lock:
        db = load()
        mem = _member(db, mid)
        if not mem:
            return None
        if thread:
            mem["edit_group"] = {"chat": int(chat_id) if re.fullmatch(r"-?\d+", str(chat_id)) else chat_id,
                                 "thread": int(thread), "topic": topic_name or f"تاپیک #{thread}"}
        else:
            mem.pop("edit_group", None)
        save(db)
        return mem


def _arch_of(mem):
    g = (mem or {}).get("edit_group") or {}
    return g if g.get("chat") and g.get("thread") else None


def _edit_topic_reply(p):
    return T("setup.edits_set", project=p["name"])


def _linked_reply(p):
    last = p["months"][-1] if p["months"] else None
    line = T("setup.when_any")
    if last and p["telegram"].get("auto", "day0") == "day0" and _day0(last) > agenda.today():
        line = T("setup.when_day0", month=last["month"], date=agenda.nice(_day0(last)))
    return (T("setup.linked", project=p["name"]) + "\n" + line).translate(FA)


def _set_approval(pid, month, **kw):
    with _lock:
        db = load()
        p = _proj(db, pid)
        m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
        if not m:
            return None, None
        m["approval"] = {**(m.get("approval") or {}), **kw}
        if kw.get("status") == "approved":
            m["approval"].update(snap=_client_snap(db, p, m), snap_at=datetime.now().isoformat(timespec="seconds"))
        save(db)
        return p, m


def handle_update(cfg, u):
    st = INBOX_STATE
    if u.get("my_chat_member"):
        tg.remember(st, u["my_chat_member"]["chat"])
        return
    if u.get("callback_query"):
        return handle_callback(cfg, u["callback_query"])
    msg = u.get("message") or u.get("edited_message")
    if not msg:
        return
    chat = msg.get("chat") or {}
    thread, tname = tg.topic_of(msg)
    tg.remember(st, chat, thread, tname)
    text = (msg.get("text") or "").strip()
    if text.startswith("/") and msg.get("date") and time.time() - msg["date"] > 1800:
        return  # stale *commands* from a backlog are ignored; late replies (change notes) are still kept
    who = tg.user_name(msg.get("from"))
    reply = lambda t, markup=None: tg.send_text(cfg, chat["id"], thread, t, markup, reply_to=msg.get("message_id"))

    if chat.get("type") == "private":
        st.setdefault("private", {})[str(chat["id"])] = who
        fv = _video_file(msg) if u.get("message") else None
        if fv and video_dm_in(cfg, msg, chat, fv):
            return
        if team_private(cfg, chat, msg, text, reply):
            return
        mm = re.match(r"^/start\s+(\S+)", text)
        code = (st.get("codes") or {}).get(mm[1]) if mm else None
        if code and code["kind"] == "notify" and code["exp"] > time.time():
            with _lock:
                db = load()
                db["settings"]["notify"]["bot"].update({"enabled": True, "provider": "telegram", "chat_id": str(chat["id"])})
                save(db)
            st["codes"].pop(mm[1], None)
            reply(T("setup.mgr_linked"))
        elif text.startswith("/start"):
            reply(T("setup.start"))
        return

    if chat.get("type") in ("group", "supergroup") and u.get("message"):
        f = _video_file(msg)
        if f:
            return video_in(cfg, msg, chat, thread, f)

    if chat.get("type") in ("group", "supergroup") and u.get("message") and (msg.get("reply_to_message") or {}).get("message_id"):
        if video_reply_in(cfg, msg, chat, thread):
            return

    # a client answering "what should change?"
    rt = msg.get("reply_to_message") or {}
    pend = (st.get("pending") or {}).get(f"{chat['id']}:{rt.get('message_id')}")
    if pend and text and not text.startswith("/") and not _team_user(load(), msg.get("from")):
        p, m = _set_approval(pend["pid"], pend["month"], status="changes_requested", note=text[:1500], by=who,
                             at=datetime.now().isoformat(timespec="seconds"), resolved=False)
        st["pending"].pop(f"{chat['id']}:{rt.get('message_id')}", None)
        if p:
            tg.delete_message(cfg, chat["id"], rt.get("message_id"))
            if not _react(cfg, chat["id"], msg.get("message_id")):
                reply(T("cal.thanks"))
            NOTIFIER.deliver(load()["settings"], T("mgr.cal_chg_title", project=p["name"], month=m["month"]),
                             T("mgr.cal_chg_body", who=who, text=text[:300]), NOTIFIER.url(""))
        return

    cmd = re.match(r"^/(\w+)(?:@(\w+))?\s*(.*)$", text, re.S)
    if not cmd:
        return
    name, botname, arg = cmd[1].lower(), cmd[2], cmd[3].strip()
    if botname and st.get("me") and botname.lower() != st["me"].lower():
        return
    if chat.get("type") in ("group", "supergroup"):          # setup talk in a client's group cleans itself up
        _reply0 = reply

        def reply(t, markup=None):
            r = _reply0(t, markup)
            _ephemeral(cfg, chat["id"], msg.get("message_id"), (r or {}).get("message_id"), after=600 if markup else 180)
            return r
    title = chat.get("title") or ""
    topic = tg.topic_name(st, chat["id"], thread)
    if name == "start" and arg:
        code = (st.get("codes") or {}).get(arg)
        if code and code["kind"] == "link" and code["exp"] > time.time():
            p = link_project(code["pid"], chat["id"], title, thread, topic)
            st["codes"].pop(arg, None)
            if p:
                reply(_linked_reply(p) + ("\n\n" + T("setup.forum") if chat.get("is_forum") else ""))
        return
    if name in ("edits", "videos"):
        if not tg.is_admin(cfg, chat["id"], (msg.get("from") or {}).get("id")):
            reply(T("setup.edits_admin"))
            return
        if not thread:
            reply(T("setup.edits_thread"))
            return
        db = load()
        linked = [p for p in db["projects"] if str((p.get("telegram") or {}).get("chat_id")) == str(chat["id"])]
        if arg.lower() in ("off", "خاموش"):
            hit = [p for p in linked if p["telegram"].get("edit_thread") == thread]
            gone = [p["name"] for p in hit]
            for p in hit:
                set_edit_topic(p["id"], None, "")
            reply(T("setup.edits_off", names="»، «".join(gone)) if gone else T("setup.edits_off_none"))
            return
        if not linked:
            reply(T("setup.edits_nolink"))
            return
        found = [p for p in match_projects(db, arg) if p in linked] if arg else []
        if len(linked) == 1 or len(found) == 1:
            p = set_edit_topic((found or linked)[0]["id"], thread, topic)
            reply(_edit_topic_reply(p))
            return
        rows = [[(("✓ " if p["telegram"].get("edit_thread") == thread else "") + p["name"], f"et|{p['id']}")] for p in linked[:12]]
        reply(T("setup.edits_pick"), tg.buttons(rows))
        return
    if name == "archive":
        db = load()
        if not _is_mgr_user(db, msg.get("from")):
            reply(T("setup.arch_admin"))
            return
        if not thread:
            reply(T("setup.arch_thread"))
            return
        if arg.lower() in ("off", "خاموش"):
            gone = []
            with _lock:
                db = load()
                for m in db["settings"].get("team") or []:
                    g = m.get("edit_group") or {}
                    if str(g.get("chat")) == str(chat["id"]) and g.get("thread") == thread:
                        m.pop("edit_group", None)
                        gone.append(m["name"])
                save(db)
            reply(T("setup.arch_off", names="، ".join(gone)) if gone else T("setup.arch_off_none"))
            return
        eds = [m for m in (db["settings"].get("team") or []) if _can_vup(m)]
        if not eds:
            reply(T("setup.arch_nomem"))
            return
        rows = [[(("" if not ((m.get("edit_group") or {}).get("thread") == thread and
                              str((m.get("edit_group") or {}).get("chat")) == str(chat["id"])) else "✓ ") + m["name"],
                   f"ea|{m['id']}")] for m in eds[:12]]
        reply(T("setup.arch_pick"), tg.buttons(rows))
        return
    if name in ("link", "unlink"):
        if not tg.is_admin(cfg, chat["id"], (msg.get("from") or {}).get("id")):
            reply(T("setup.admin_only"))
            return
        db = load()
        here = [p for p in db["projects"] if str((p.get("telegram") or {}).get("chat_id")) == str(chat["id"])]
        mgr = _is_mgr_user(db, msg.get("from"))
        if name == "link" and not mgr and not here:
            # a stranger who adds the bot to their own group must not see, or take, any project
            sec_log("tg-link-refused", f"«{tg.user_name(msg.get('from'))}» خواست پروژه‌ای رو به گروه «{title}» وصل کنه؛ رد شد", "telegram")
            reply(T("setup.stranger"))
            return
        if name == "unlink":
            gone = []
            with _lock:
                db = load()
                for p in db["projects"]:
                    l = p.get("telegram") or {}
                    if str(l.get("chat_id")) == str(chat["id"]) and l.get("thread_id") == thread:
                        p.pop("telegram")
                        gone.append(p["name"])
                save(db)
            reply(T("setup.unlinked", names="»، «".join(gone)) if gone else T("setup.unlinked_none"))
            return
        pool = db["projects"] if mgr else here
        found = [p for p in match_projects(db, arg) if p in pool]
        if len(found) == 1:
            p = link_project(found[0]["id"], chat["id"], title, thread, topic)
            reply(_linked_reply(p))
            return
        choices = found or pool
        if not choices:
            reply(T("setup.no_projects"))
            return
        rows = [[(("✓ " if str((p.get("telegram") or {}).get("chat_id")) == str(chat["id"]) else "") + p["name"],
                  f"lk|{p['id']}")] for p in choices[:12]]
        reply((T("setup.not_found", q=arg) + " " if arg else "") + T("setup.pick"), tg.buttons(rows))


def handle_callback(cfg, cb):
    st = INBOX_STATE
    data = cb.get("data") or ""
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    thread = msg.get("message_thread_id") if msg.get("is_topic_message") else None
    who = tg.user_name(cb.get("from"))
    parts = data.split("|")
    if parts[0] in ("tk", "tl") and len(parts) == 5:
        return team_callback(cfg, cb, parts, chat, msg)
    if parts[0] == "tt" and len(parts) == 3:
        return title_callback(cfg, cb, parts, chat, msg)
    if (parts[0] == "vd" and len(parts) == 5 or parts[0] == "vc" and len(parts) == 2) and parts[-1].isdigit():
        return video_callback(cfg, cb, parts, chat, msg)
    if parts[0] == "vq" and len(parts) == 3:
        return video_q_callback(cfg, cb, parts, chat, msg)
    if parts[0] == "vk" and len(parts) == 6:
        return video_client_callback(cfg, cb, parts, chat, msg)
    if parts[0] in ("vy", "vn") and len(parts) == 2 and parts[1].isdigit():
        return video_maybe_callback(cfg, cb, parts, chat, msg)
    if parts[0] == "et" and len(parts) == 2:
        if not tg.is_admin(cfg, chat["id"], (cb.get("from") or {}).get("id")):
            tg.answer_callback(cfg, cb["id"], T("pop.admins"), alert=True)
            return
        if not thread:
            tg.answer_callback(cfg, cb["id"])
            return
        p = set_edit_topic(parts[1], thread, tg.topic_name(st, chat["id"], thread), chat_id=chat["id"])
        tg.answer_callback(cfg, cb["id"], T("pop.saved") if p else T("pop.not_linked"))
        if p:
            tg.call(cfg, "editMessageText", {"chat_id": chat["id"], "message_id": msg.get("message_id"), "text": _edit_topic_reply(p)}, timeout=15)
            _ephemeral(cfg, chat["id"], msg.get("message_id"))
        return
    if parts[0] == "ea" and len(parts) == 2:
        db = load()
        if not _is_mgr_user(db, cb.get("from")):
            tg.answer_callback(cfg, cb["id"], T("pop.admins"), alert=True)
            return
        if not thread:
            tg.answer_callback(cfg, cb["id"])
            return
        mem = set_arch_topic(parts[1], chat["id"], thread, tg.topic_name(st, chat["id"], thread))
        tg.answer_callback(cfg, cb["id"], T("pop.saved") if mem else T("pop.not_linked"))
        if mem:
            tg.call(cfg, "editMessageText", {"chat_id": chat["id"], "message_id": msg.get("message_id"),
                                             "text": T("setup.arch_set", name=mem["name"])}, timeout=15)
            _ephemeral(cfg, chat["id"], msg.get("message_id"))
        return
    if parts[0] == "lk" and len(parts) == 2:
        if not tg.is_admin(cfg, chat["id"], (cb.get("from") or {}).get("id")):
            tg.answer_callback(cfg, cb["id"], T("pop.link_admins"), alert=True)
            return
        db = load()
        if not _is_mgr_user(db, cb.get("from")) and not any(
                str((p.get("telegram") or {}).get("chat_id")) == str(chat["id"]) for p in db["projects"]):
            sec_log("tg-link-refused", f"دکمه وصل پروژه از گروه «{chat.get('title', '')}» بدون اجازه زده شد", "telegram")
            tg.answer_callback(cfg, cb["id"], T("pop.link_inside"), alert=True)
            return
        p = link_project(parts[1], chat["id"], chat.get("title", ""), thread, tg.topic_name(st, chat["id"], thread))
        tg.answer_callback(cfg, cb["id"], T("pop.linked"))
        tg.edit_markup(cfg, chat["id"], msg.get("message_id"), None)
        if p:
            r = tg.send_text(cfg, chat["id"], thread, _linked_reply(p))
            _ephemeral(cfg, chat["id"], msg.get("message_id"), (r or {}).get("message_id"))
        return
    if parts[0] == "ap" and len(parts) == 4:
        _, pid, month, action = parts
        db = load()
        p = _proj(db, pid)
        if p and str((p.get("telegram") or {}).get("chat_id")) != str(chat.get("id")) and str(chat.get("id")) != _mgr_chat(db["settings"]):
            sec_log("tg-button-refused", f"دکمه تأیید تقویم «{p['name']}» از چت دیگری زده شد", "telegram")
            tg.answer_callback(cfg, cb["id"], T("pop.cal_other"))
            return
        if chat.get("type") in ("group", "supergroup") and _team_user(db, cb.get("from")):
            tg.answer_callback(cfg, cb["id"], T("pop.client_only_cal"), alert=True)
            return
        m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
        if not m:
            tg.answer_callback(cfg, cb["id"], T("pop.cal_gone"))
            return
        ap = m.get("approval") or {}
        if action == "ok":
            if ap.get("status") == "approved":
                tg.answer_callback(cfg, cb["id"], T("pop.cal_already", who=ap.get("by", "")))
                return
            _set_approval(pid, month, status="approved", by=who, at=datetime.now().isoformat(timespec="seconds"))
            tg.answer_callback(cfg, cb["id"], T("pop.cal_ok"))
            done_kb = _page_kb(p, tg.buttons([[(T("btn.cal_done", who=who), "noop")]]))
            tg.edit_markup(cfg, chat["id"], msg.get("message_id"), done_kb)
            sent_id = (m.get("calendar_sent") or {}).get("msg_id")
            if sent_id and sent_id != msg.get("message_id"):
                tg.edit_markup(cfg, chat["id"], sent_id, done_kb)
            NOTIFIER.deliver(db["settings"], T("mgr.cal_ok_title", month=month, project=p["name"]),
                             T("mgr.cal_ok_body", who=who), NOTIFIER.url(""))
        elif action == "chg":
            tg.answer_callback(cfg, cb["id"], T("pop.cal_chg"))
            u0 = cb.get("from") or {}
            ask_text = T("cal.ask_change", who=who, month=int(month)).translate(FA)
            params = {"chat_id": chat["id"], "message_thread_id": thread,
                      "text": ask_text,
                      "reply_markup": {"force_reply": True, "selective": True, "input_field_placeholder": T("cal.ask_ph")[:64]},
                      "reply_to_message_id": msg.get("message_id"), "allow_sending_without_reply": True,
                      "entities": _mention(ask_text, who, u0)}
            try:
                r = tg.call(cfg, "sendMessage", params, timeout=15)
            except tg.TgError:
                params.pop("entities", None)
                params["reply_markup"].pop("selective", None)
                r = tg.call(cfg, "sendMessage", params, timeout=15)
            with _tg_lock:
                st.setdefault("pending", {})[f"{chat['id']}:{r['message_id']}"] = {"pid": pid, "month": month,
                                                                                 "exp": time.time() + 7 * 86400}
            _set_approval(pid, month, status="changes_requested", by=who, note="",
                          at=datetime.now().isoformat(timespec="seconds"), resolved=False)
        return
    tg.answer_callback(cfg, cb["id"])


def inbox_loop():
    """Long-polls Telegram for updates while a bot token is configured. Never raises."""
    INBOX["running"] = True
    backoff = 5
    while True:
        try:
            cfg = tg.config(load()["settings"])
            if not cfg["token"] or _moved():
                INBOX.update(ok=False, error="")
                time.sleep(8)
                continue
            with _tg_lock:
                if INBOX_STATE.get("token_tail") != cfg["token"][-10:]:
                    keep = {k: INBOX_STATE[k] for k in ("uploads", "tg_backup") if k in INBOX_STATE}   # not about the bot
                    INBOX_STATE.clear()
                    INBOX_STATE.update(keep, token_tail=cfg["token"][-10:])
                if not INBOX_STATE.get("me"):
                    INBOX_STATE["me"] = tg.me(cfg).get("username", "")
                    _save_tg_state()
                offset = INBOX_STATE.get("offset")
            ups = tg.call(cfg, "getUpdates", {"offset": offset + 1 if offset else None, "timeout": 25,
                                              "allowed_updates": ["message", "edited_message", "callback_query",
                                                                  "my_chat_member"]}, timeout=40)
            INBOX.update(ok=True, error="")
            backoff = 5
            for u in ups:
                with _tg_lock:
                    try:
                        handle_update(cfg, u)
                    except Exception as e:  # noqa: BLE001 — one bad update must not block the queue
                        print("telegram update:", type(e).__name__, e)
                    INBOX_STATE["offset"] = u["update_id"]
                    pend = INBOX_STATE.get("pending") or {}
                    INBOX_STATE["pending"] = {k: v for k, v in pend.items() if v.get("exp", 0) > time.time()}
                    _save_tg_state()
        except tg.TgError as e:
            INBOX.update(ok=False, error=str(e))
            time.sleep(backoff)
            backoff = min(backoff * 2, 300)
        except Exception as e:  # noqa: BLE001
            INBOX.update(ok=False, error=f"{type(e).__name__}: {e}")
            time.sleep(backoff)
            backoff = min(backoff * 2, 300)


def start_inbox():
    if not INBOX["running"]:
        threading.Thread(target=inbox_loop, daemon=True, name="telegram-inbox").start()


# ----------------------------------------------------------------- team: everyone ticks their own tasks in Telegram
def _member(db, mid):
    return next((x for x in db["settings"].get("team") or [] if x.get("id") == mid), None)


def _is_mgr_user(db, user):
    """The manager's own Telegram account (the bot's private chat with a person has the person's id)."""
    mc = _mgr_chat(db["settings"])
    return bool(mc and user and str(user.get("id")) == mc)


def _member_by_chat(db, chat_id):
    return next((x for x in db["settings"].get("team") or [] if x.get("chat_id") and str(x["chat_id"]) == str(chat_id)), None)


def _clean_roles(roles):
    return [r.strip()[:40] for r in (roles or []) if isinstance(r, str) and r.strip()][:12]


@app.post("/api/team")
def team_add():
    b = request.get_json(force=True)
    if isinstance(b.get("restore"), dict):           # «برگرداندن» after a delete
        r = b["restore"]
        with _lock:
            db = load()
            if not _member(db, str(r.get("id"))):
                db["settings"]["team"].append({k: str(r.get(k) or "") for k in ("id", "name", "chat_id", "tg_name", "joined_at", "since", "chat_title")}
                                              | {"roles": _clean_roles(r.get("roles")), "photo": to_int(r.get("photo"), 0)})
                save(db)
            return jsonify(public_settings(db["settings"]))
    name = re.sub(r"\s+", " ", str(b.get("name") or "")).strip()[:60]
    roles = _clean_roles(b.get("roles"))
    if not name:
        raise PlanError("نام عضو تیم رو بنویسین.")
    if not roles:
        raise PlanError("حداقل یک نقش انتخاب کنین.")
    with _lock:
        db = load()
        mem = {"id": "t" + uuid.uuid4().hex[:6], "name": name, "roles": roles, "chat_id": "", "tg_name": "", "joined_at": "",
               "since": fmt(agenda.today()), "chat_title": _clean_title(b.get("chat_title"))}
        db["settings"]["team"].append(mem)
        save(db)
        return jsonify({**public_settings(db["settings"]), "member": mem})


@app.put("/api/team/<mid>")
def team_edit(mid):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        mem = _member(db, mid) or abort(404)
        if "name" in b and str(b["name"]).strip():
            mem["name"] = re.sub(r"\s+", " ", str(b["name"])).strip()[:60]
        if "roles" in b and _clean_roles(b["roles"]):
            mem["roles"] = _clean_roles(b["roles"])
        if "chat_title" in b:
            mem["chat_title"] = _clean_title(b["chat_title"])
        if b.get("photo_off"):                    # the manager takes down a photo that should not be there
            _av_drop(mid)
            mem["photo"] = 0
        if b.get("unpair"):
            mem.update(chat_id="", tg_name="", joined_at="")
        if "boss" in b:                            # «مدیر» of the team: one person at a time
            on = bool(b["boss"])
            if on and not mem.get("opened_at"):
                raise PlanError("اول باید یک بار با لینک خودش وارد شده باشه.")
            for t in db["settings"].get("team") or []:
                if on or t["id"] == mid:
                    t.pop("boss", None)
            if on:
                mem["boss"] = True
            sec_log("boss", f"«{mem['name']}» {'مدیر شد' if on else 'دیگه مدیر نیست'}")
        save(db)
        out = public_settings(db["settings"])
    _chat_nudge()
    return jsonify(out)


@app.delete("/api/team/<mid>")
def team_delete(mid):
    with _lock:
        db = load()
        db["settings"]["team"] = [x for x in db["settings"]["team"] if x.get("id") != mid]
        save(db)
        return jsonify(public_settings(db["settings"]))


@app.post("/api/team/<mid>/invite")
def team_invite(mid):
    db = load()
    mem = _member(db, mid) or abort(404)
    try:
        bot = INBOX_STATE.get("me") or tg.me(tg.config(db["settings"])).get("username", "")
    except tg.TgError as e:
        return jsonify({"ok": False, "error": str(e)})
    return jsonify({"ok": True, "bot": bot, "url": f"https://t.me/{bot}?start={new_code('team', mid)}", "name": mem["name"]})


@app.post("/api/team/<mid>/send")
def team_send_now(mid):
    db = load()
    mem = _member(db, mid) or abort(404)
    if not mem.get("chat_id"):
        raise PlanError("این عضو هنوز ربات رو در تلگرام شروع نکرده.")
    try:
        n = send_team(tg.config(db["settings"]), db, mem, fmt(agenda.today()), "now")
    except tg.TgError as e:
        return jsonify({"ok": False, "error": str(e)})
    return jsonify({"ok": True, "count": n})


# ----------------------------------------------------------------- «صفحه من»: everyone's own page (personal link, no pairing)
import hmac as _hmac

ME_REPORTS_KEEP = 600


def _me_member(db, token):
    token = str(token or "")
    if len(token) < 20:
        return None
    for m in db["settings"].get("team") or []:
        t = m.get("me_token") or ""
        if t and _hmac.compare_digest(t, token):
            return m
    return None


def _mem_since(db, mem, ts):
    """Lateness counts from «شروع تازه» (if the manager pressed it); otherwise every unticked past task is late."""
    return db["settings"].get("tracking_since") or TRACK_ALL


def _mine(mem, e):
    return agenda.is_mine(mem, e)


def _rel_fa(d, today):
    x = (d - today).days
    if x == 0:
        return "امروز"
    if x == 1:
        return "فردا"
    if x == -1:
        return "دیروز"
    return (f"{x} روز دیگه" if x > 0 else f"{-x} روز پیش").translate(FA)


def _me_label(e):
    kind = agenda.KINDS.get(e["kind"], ("",))[0]
    if e.get("code"):
        n = engine.clabel(e["code"])
        return f"{kind} محتوای {n}".translate(FA)
    return e["title"].translate(FA)


def _me_payload(db, mem, days_ahead=7, all_done=True):
    """all_done: also what was ticked on earlier days (last 60) — the per-project progress and the «انجام شده» filter."""
    today = agenda.today()
    lo_done = fmt(today - timedelta(days=60))
    ts = fmt(today)
    gtoday = today.togregorian().isoformat()
    since = _mem_since(db, mem, ts)
    hi = fmt(today + timedelta(days=days_ahead))
    out = []
    can_up = _can_vup(mem)
    arch_up = bool(_arch_of(mem))
    proj = {}                                       # per project: this person's tasks in its live months → the progress bars
    win_lo, win_hi = fmt(today - timedelta(days=40)), fmt(today + timedelta(days=40))
    for e in agenda.all_events(db):
        if not _mine(mem, e):
            continue
        if win_lo <= e["date"] <= win_hi or (not e["done"] and since <= e["date"] < ts):
            g = proj.setdefault(e["pid"], {"pid": e["pid"], "name": agenda.IN_NAME if e["pid"] == agenda.IN_PID else e["project"], "group": e.get("group") or "", "total": 0, "done": 0, "late": 0,
                                           "first": e["date"], "last": e["date"], "next": ""})
            g["total"] += 1
            g["done"] += 1 if e["done"] else 0
            g["late"] += 1 if not e["done"] and since <= e["date"] < ts else 0
            g["first"], g["last"] = min(g["first"], e["date"]), max(g["last"], e["date"])
            if not e["done"] and e["date"] >= ts and (not g["next"] or e["date"] < g["next"]):
                g["next"] = e["date"]
        if e["date"] > hi:
            continue
        if e["date"] < ts and (e["done"] and not str(e.get("done_at", "")).startswith(gtoday) and not all_done or
                               not e["done"] and e["date"] < since):
            continue
        if e["done"] and all_done and e["date"] < lo_done and not str(e.get("done_at", "")).startswith(gtoday):
            continue
        d = parse_jdate(e["date"])
        out.append({**{k: e.get(k) for k in ("pid", "project", "month", "key", "kind", "title", "owner", "code", "ctype", "ctitle",
                                             "done", "done_by", "done_at", "notes", "notes_n", "delay", "detail", "codes", "rep", "desc", "group", "made_by", "made_at")},
                    "unread": agenda.unread_for(e.get("notes") or [], (mem.get("seen") or {}).get(_mem_seen_key(e["pid"], e["month"], e["key"])),
                                                (mem["id"], mem["name"])),
                    "fresh": _fresh_for(mem, e),
                    "date": e["date"], "label": _me_label(e), "wd": engine.wd(d), "nice": agenda.nice(d),
                    "rel": _rel_fa(d, today), "when": "late" if e["date"] < ts else "today" if e["date"] == ts else "next"})
        if e["kind"] == "scenario" and ".scen" in str(e["key"]):
            p = _proj(db, e["pid"])
            m = next((x for x in p["months"] if x["month"] == e["month"]), None)
            if m:
                sc = m.get("scenarios") or {}
                out[-1]["contents"] = [{**c, "scn": (_scn_view(sc[c["code"]])["state"] if c["code"] in sc else "empty")}
                                       for c in _scenario_contents(db, p, m, e["key"])]
        elif e["kind"] == "recording" and str(e["key"]).endswith(".rec"):
            p = _proj(db, e["pid"])
            m = next((x for x in p["months"] if x["month"] == e["month"]), None)
            codes = _rec_codes(m, e["key"]) if m else []
            if codes:
                sc, shot = m.get("scenarios") or {}, m.get("shot") or {}
                out[-1]["shoot"] = {"n": len(codes), "ready": sum(1 for c in codes if _crew_scn(sc.get(c))),
                                    "shot": sum(1 for c in codes if c in shot), "crew": e.get("who") or []}
        elif e["kind"] == "edit" and e.get("code"):
            p = _proj(db, e["pid"])
            m = next((x for x in p["months"] if x["month"] == e["month"]), None)
            s_ = _crew_scn(((m or {}).get("scenarios") or {}).get(e["code"]))
            if s_:
                out[-1]["scenario"] = s_
        if e.get("code") and re.match(r"(edit|send|pub)\.\d+$", str(e["key"])):
            p = _proj(db, e["pid"])
            m = next((x for x in p["months"] if x["month"] == e["month"]), None)
            vv = _video_view(db["settings"], ((m or {}).get("videos") or {}).get(e["code"]),
                             f"/api/me/{mem['me_token']}/video/{e['pid']}/{e['month']}/{e['code']}")
            if vv:
                out[-1]["video"] = vv
            if can_up and re.match(r"(edit|send)\.", str(e["key"])) and m:
                out[-1]["vup"] = "ok" if (p.get("telegram") or {}).get("chat_id") or arch_up else "nolink"
                out[-1]["chat"] = bool((p.get("telegram") or {}).get("chat_id"))
    reps = [r for r in db["settings"].get("reports") or [] if r.get("mid") == mem["id"]][:14]
    mname = _mgr_name(db)
    for x in out:
        x["made_by"] = x.get("made_by") or mname
    for g in proj.values():
        if g["next"]:
            g["next_rel"] = _rel_fa(parse_jdate(g["next"]), today)
    projects = sorted(proj.values(), key=lambda g: (g["pid"] == agenda.IN_PID, -g["late"], g["next"] or "9", g["name"]))
    return {"member": {"id": mem["id"], "name": mem["name"], "roles": mem.get("roles") or [], "title": _clean_title(mem.get("chat_title")),
                       "photo": to_int(mem.get("photo"), 0), "since": mem.get("since") or "", "boss": _is_boss(db, mem)},
            "support": _is_sup(mem) or _is_boss(db, mem), "projects": projects, "since": since, "can_vup": can_up,
            "days": [{"d": fmt(today + timedelta(days=i)), "wd": engine.wd(today + timedelta(days=i)), "nice": agenda.nice(today + timedelta(days=i)),
                      "fri": engine.is_friday(today + timedelta(days=i))} for i in range(0, 62)],
            "revisions": _scn_revisions_for(db, mem) + _video_revisions_for(db, mem), "today": ts, "today_label": f"{engine.wd(today)} {agenda.nice(today)}", "events": out, "reports": reps,
            "kinds": {k: v[0] for k, v in agenda.KINDS.items()}}


def _fresh_for(mem, e):
    """Someone else (پشتیبان / مدیرپروژه) moved this task or gave it — until this person opens it."""
    k = _mem_seen_key(e["pid"], e["month"], e["key"])
    n = (mem.get("news") or {}).get(k)
    if not n or str(n.get("at") or "") <= str((mem.get("seen") or {}).get(k) or ""):
        return None
    return {"by": n.get("by", ""), "kind": n.get("kind", ""), "text": n.get("text", "")}


def _me_event(db, mem, pid, month, key):
    p = _pj(db, pid)
    m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
    e = _event_of(db, p, m, key) if m else None
    if not e or not _mine(mem, e):
        raise PlanError("این کار به شما مربوط نیست.")
    return p, m, e


NOTE_MAX, NOTE_KEEP = 1000, 200


def _clean_note(text):
    """Keep the person's line breaks (a progress report has lines); tidy the rest."""
    lines = [re.sub(r"[ \t\u00a0\u200f\u200e]+", " ", ln).strip() for ln in str(text or "").replace("\r", "").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:NOTE_MAX]


def _add_note(m, key, who, text, kind="note", wid=None):
    """One line in the task's «روند». who = the name shown; wid = member id or "mgr"."""
    text = _clean_note(text)
    if not text:
        return None
    lst = m.setdefault("notes", {}).setdefault(key, [])
    n = {"id": uuid.uuid4().hex[:8], "by": who, "who": wid or ("mgr" if who == "مدیر" else ""),
         "at": datetime.now().isoformat(timespec="milliseconds"), "text": text, "kind": kind}
    lst.append(n)
    del lst[:-NOTE_KEEP]
    if n["who"] == "mgr" and kind != "move":
        m.setdefault("notes_seen", {})[key] = n["at"]          # what the manager writes, the manager has read
    return n


def _mem_seen_key(pid, month, key):
    return f"{pid}|{month}|{key}"


def _mem_mark_seen(mem, pid, month, key):
    seen = mem.setdefault("seen", {})
    seen[_mem_seen_key(pid, month, key)] = datetime.now().isoformat(timespec="milliseconds")
    if len(seen) > 400:                                         # keep the newest; old tasks fall away
        for k, _ in sorted(seen.items(), key=lambda kv: kv[1])[:len(seen) - 400]:
            seen.pop(k, None)


def pid_is_in(e):
    return e.get("pid") == IN_PID


def _me_auth(token):
    db = load()
    mem = _me_member(db, token)
    if not mem:
        abort(404)
    return db, mem


OGCACHE = os.path.join(DATA_DIR, "data", "og")  # rendered preview cards; regenerable, like videos


def _pub_base():
    pub = SERVER_URL if SERVER else remote.public_url()
    return pub if pub.startswith("https://") else ""


def _og_page(filename, title, desc, img):
    """The static page + link-preview tags (cheap: one file read, no payload)."""
    with open(os.path.join(app.static_folder, filename), encoding="utf-8") as f:
        body = f.read()
    tags = ('<meta property="og:type" content="website">\n<meta property="og:locale" content="fa_IR">\n'
            f'<meta property="og:title" content="{html.escape(title, quote=True)}">\n'
            f'<meta property="og:description" content="{html.escape(desc, quote=True)}">\n'
            + (f'<meta property="og:image" content="{img}">\n<meta property="og:image:width" content="1200">\n'
               '<meta property="og:image:height" content="630">\n' if img else '')
            + '<meta name="twitter:card" content="summary_large_image">\n')
    return body.replace("<title>", tags + "<title>", 1)


def _og_file(kind, title, subtitle, stats):
    """This card from the cache (or freshly rendered); the static card when Pillow is missing."""
    key = hashlib.sha1(json.dumps([kind, title, subtitle, stats], ensure_ascii=False).encode()).hexdigest()[:16]
    os.makedirs(OGCACHE, exist_ok=True)
    path = os.path.join(OGCACHE, f"{kind}-{key}.png")
    if not os.path.isfile(path):
        try:
            data = og.render(kind, title, subtitle, stats) if og.available() else None
        except Exception as e:  # noqa: BLE001 — a card never breaks the page
            print("og:", type(e).__name__, e)
            data = None
        if data:
            with open(path, "wb") as f:
                f.write(data)
        else:
            return os.path.join(app.static_folder, f"og-{kind}.png")
    return path


ME_OG_SUB = "برنامه امروزت اینجاست — بزن و ببین"
C_OG_SUB = "تقویم محتواییت اینجاست — بزن و تأیید کن"


@app.get("/me/<token>/og.png")
def me_og(token):
    db, mem = _me_auth(token)
    evs = _me_payload(db, mem)["events"]
    t = sum(1 for e in evs if e.get("when") == "today" and not e.get("done"))
    late = sum(1 for e in evs if e.get("when") == "late" and not e.get("done"))
    stats = [f"{t} کار امروز"] + ([f"{late} عقب‌افتاده"] if late else [])
    r = send_file(_og_file("me", mem["name"], ME_OG_SUB, stats), mimetype="image/png")
    r.headers["Cache-Control"] = "public, max-age=3600"
    return r


@app.get("/c/<token>/og.png")
def client_og(token):
    db = load()
    p = _client_project(db, token) or abort(404)
    n = 0
    for m in _client_payload(db, p)["months"]:
        if m.get("over"):
            continue
        if m.get("asks"):
            n += 1
        n += sum(1 for x in m["contents"] if not x.get("published")
                 and ((x.get("video") or {}).get("state") == "sent" or (x.get("scenario") or {}).get("state") == "sent"))
    name = re.sub(r"\s*\(.*?\)\s*", " ", p["name"]).strip()
    stats = [f"{n} منتظر تأیید"] if n else ["همه‌چیز به‌روزه"]
    r = send_file(_og_file("c", name, C_OG_SUB, stats), mimetype="image/png")
    r.headers["Cache-Control"] = "public, max-age=3600"
    return r


@app.get("/me/<token>")
def me_page(token):
    mem = _me_member(load(), token)
    if not mem:
        return _notice("این لینک دیگه معتبر نیست.<br>از مدیرپروژه بخواین لینک تازه بفرسته.")
    pub = _pub_base()
    r = app.response_class(_og_page("me.html", f"ریتم · {mem['name']}", ME_OG_SUB,
                                     f"{pub}/me/{token}/og.png" if pub else ""), mimetype="text/html")
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


@app.get("/api/me/<token>")
def me_data(token):
    db, mem = _me_auth(token)
    last = str(mem.get("opened_at") or "")
    if not last or (datetime.now() - datetime.fromisoformat(last)).total_seconds() > 1800:     # «وارد شده» in the team list
        with _lock:
            db = load()
            mem = _me_member(db, token) or abort(404)
            mem["opened_at"] = datetime.now().isoformat(timespec="seconds")
            mem.setdefault("first_opened_at", mem["opened_at"])
            save(db)
    return jsonify(_me_payload(db, mem))


# ----------------------------------------------------------------- «مدیر» from their own page: my tasks, or the whole system
HUB_CODES = {}       # member id -> {"h", "exp", "tries", "sent": [t]}


def _boss_of(token):
    db = load()
    mem = _me_member(db, token) or abort(404)
    if not _is_boss(db, mem):
        raise PlanError("این بخش فقط برای مدیره.")
    return db, mem


@app.get("/api/me/<token>/hub")
def me_hub(token):
    db, mem = _boss_of(token)
    authed = bool(OPEN_ACCESS or _is_local() or _device_of_request(db))
    return jsonify({"authed": authed, "tg": bool(mem.get("chat_id") and tg.config(db["settings"])["token"]), "server": SERVER})


@app.post("/api/me/<token>/hub/code")
def me_hub_code(token):
    db, mem = _boss_of(token)
    if not (mem.get("chat_id") and tg.config(db["settings"])["token"]):
        raise PlanError("تلگرامت به ربات ریتم وصل نیست؛ یک بار با رمز مدیر وارد شو.")
    now = time.time()
    h = HUB_CODES.get(mem["id"]) or {}
    sent = [t for t in h.get("sent", []) if now - t < 600]
    if len(sent) >= 3:
        raise PlanError("چند بار کد گرفتی؛ ده دقیقه دیگه دوباره امتحان کن.")
    code = f"{_secrets.randbelow(10 ** 6):06d}"
    HUB_CODES[mem["id"]] = {"h": _hash(code), "exp": now + 300, "tries": 0, "sent": sent + [now]}
    ua = request.headers.get("User-Agent", "")
    try:
        tg.send_text(tg.config(db["settings"]), mem["chat_id"], None,
                     T("sec.code", code=code, device=_device_name(ua), when=_when_fa(), ip=_client_ip()))
    except Exception as e:  # noqa: BLE001
        print("hub code not sent:", e)
        raise PlanError("کد به تلگرام نرسید؛ چند لحظه بعد دوباره بزن.")
    sec_log("2fa-sent", f"کد ورود به کل سیستم برای «{mem['name']}» فرستاده شد", _client_ip())
    return jsonify({"ok": True})


@app.post("/api/me/<token>/hub/login")
def me_hub_login(token):
    db, mem = _boss_of(token)
    b = request.get_json(force=True) or {}
    h = HUB_CODES.get(mem["id"])
    if not h or h["exp"] < time.time():
        raise PlanError("وقت کد تموم شد؛ دوباره «کد بفرست» رو بزن.")
    code = re.sub(r"\D", "", str(b.get("code") or "")[:20].translate(engine._FA_DIGITS))
    if len(code) == 6 and _hmac.compare_digest(_hash(code), h["h"]):
        HUB_CODES.pop(mem["id"], None)
        return _pair_device(f"مدیر «{mem['name']}» با لینک خودش و کد تلگرام", as_json=True)
    h["tries"] += 1
    _auth_fail(_client_ip(), "wrong hub code")
    time.sleep(0.5)
    if h["tries"] >= 5:
        HUB_CODES.pop(mem["id"], None)
        raise PlanError("کد چند بار اشتباه بود؛ دوباره کد بگیر.")
    raise PlanError("کد درست نیست.")


@app.post("/api/me/<token>/done")
def me_done(token):
    db, mem = _me_auth(token)
    b = request.get_json(force=True)
    with _lock:
        db = load()
        mem = _me_member(db, token) or abort(404)
        p, m, e = _me_event(db, mem, b.get("pid"), b.get("month"), str(b.get("key")))
        on = bool(b.get("done", True))
        _set_done(m, [e["key"]], on, mem["name"])
        if on and b.get("note"):
            _add_note(m, e["key"], mem["name"], b["note"], "done", mem["id"])
        if on and (m.get("delays") or {}).get(e["key"]):
            m["delays"][e["key"]]["resolved"] = True
        save(db)
    return jsonify(_me_payload(load(), mem))


@app.post("/api/me/<token>/note")
def me_note(token):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        mem = _me_member(db, token) or abort(404)
        p, m, e = _me_event(db, mem, b.get("pid"), b.get("month"), str(b.get("key")))
        if not _add_note(m, e["key"], mem["name"], b.get("text"), "note", mem["id"]):
            raise PlanError("چیزی ننوشته‌اید.")
        _mem_mark_seen(mem, p["id"], m["month"], e["key"])
        save(db)
    return jsonify(_me_payload(load(), mem))


@app.post("/api/me/<token>/seen")
def me_seen(token):
    """The member opened a task: the manager's replies in its «روند» are read."""
    b = request.get_json(force=True)
    with _lock:
        db = load()
        mem = _me_member(db, token) or abort(404)
        try:
            p, m, e = _any_event(db, b.get("pid"), b.get("month"), str(b.get("key")))
        except PlanError:
            return jsonify({"ok": False})
        _mem_mark_seen(mem, p["id"], m["month"], e["key"])
        save(db)
    return jsonify({"ok": True})


@app.post("/api/me/<token>/late")
def me_late(token):
    b = request.get_json(force=True)
    days = max(0, min(60, to_int(b.get("days"), 0)))
    want = str(b.get("to") or "").translate(engine._FA_DIGITS).strip()      # «تاریخ دیگه»: a day picked on the calendar
    reason = re.sub(r"\s+", " ", str(b.get("reason") or "")).strip()[:300]
    if not reason:
        raise PlanError("دلیلش رو در یک جمله بنویسین.")
    with _lock:
        db = load()
        mem = _me_member(db, token) or abort(404)
        p, m, e = _me_event(db, mem, b.get("pid"), b.get("month"), str(b.get("key")))
        to = ""
        if want:
            try:
                wd_ = parse_jdate(want)
            except Exception:  # noqa: BLE001
                raise PlanError("تاریخ درست نیست.")
            base = max(parse_jdate(e["date"]), agenda.today())
            if wd_ <= agenda.today():
                raise PlanError("یک روز بعد از امروز انتخاب کن.")
            days = max(1, (wd_ - base).days)
            to = fmt(wd_)
        elif days:
            nd = max(parse_jdate(e["date"]), agenda.today()) + timedelta(days=days)   # overdue: counted from today
            if reflow.no_friday(e["key"]) and engine.is_friday(nd):
                nd += timedelta(days=1)
            to = fmt(nd)
        m.setdefault("delays", {})[e["key"]] = {"by": mem["name"], "at": datetime.now().isoformat(timespec="seconds"), "days": days,
                                                "from": e["date"], "to": to, "title": e["title"], "reason": reason, "resolved": False}
        _add_note(m, e["key"], mem["name"], reason, "late", mem["id"])
        if pid_is_in(e) and to:
            _in_move(db, e["key"], to, mem["name"])
        save(db)
        st = db["settings"]
    when = (f"تا {_day_fa(to)}" if want else
            {0: "زمانش هنوز معلوم نیست", 1: "یک روز", 2: "دو روز", 3: "سه روز"}.get(days, f"{days} روز"))
    threading.Thread(target=lambda: NOTIFIER.deliver(st, T("mgr.late_title", who=mem["name"], task=e["title"], when=when),
                                                     T("mgr.me_late_body", project=e["project"], month=e["month"], reason=reason), NOTIFIER.url("")),
                     daemon=True).start()
    return jsonify(_me_payload(load(), mem))


# ----------------------------------------------------------------- «پشتیبان»: the manager's right hand, on their own link
# Anyone whose roles include «پشتیبان» or «مدیرپروژه» sees the whole team's plan from their /me page and can tick, move,
# note and give tasks to anyone. Settings and building projects stay with the manager.
SUP_ROLE = "پشتیبان"
SUP_ROLES = (SUP_ROLE, "مدیرپروژه")


def _is_sup(mem):
    return bool(mem.get("boss")) or any(r in SUP_ROLES for r in (mem.get("roles") or []))


def _is_boss(db, mem):
    """The one person the manager chose as «مدیر» among the team: full access from their own page, and the «کارهای من /
    کل سیستم» choice every time it opens."""
    return bool(mem and mem.get("boss"))


def _sup_member(db, token):
    mem = _me_member(db, token)
    if not mem:
        abort(404)
    if not _is_sup(mem):
        raise PlanError("این بخش فقط برای پشتیبان و مدیرپروژه‌ست.")
    return mem


def _lite(e, today, ts):
    d = parse_jdate(e["date"])
    return {**{k: e.get(k) for k in ("pid", "project", "month", "key", "kind", "title", "owner", "code", "ctitle", "done", "done_by",
                                     "done_at", "notes", "notes_n", "delay", "rep", "link", "who", "who_ids", "desc", "group", "made_by", "made_at", "shifted")},
            "date": e["date"], "label": _me_label(e), "wd": engine.wd(d), "nice": agenda.nice(d), "rel": _rel_fa(d, today),
            "when": "late" if e["date"] < ts else "today" if e["date"] == ts else "next"}


TEAM_AHEAD = 48                                                 # the month view: six weeks from this week's Saturday


def _team_payload(me=None):
    db, evs = fresh_events()
    today = agenda.today()
    ts, gtoday = fmt(today), today.togregorian().isoformat()
    lo, hi = fmt(today - timedelta(days=14)), fmt(today + timedelta(days=TEAM_AHEAD))
    team = db["settings"].get("team") or []
    reps = db["settings"].get("reports") or []

    def shown(e, since):
        if e["date"] > hi:
            return False
        if e["date"] < ts:
            return str(e.get("done_at", "")).startswith(gtoday) if e["done"] else e["date"] >= max(since, lo)
        return True

    members = []
    for mem in team:
        since = _mem_since(db, mem, ts)
        members.append({"id": mem["id"], "name": mem["name"], "roles": mem.get("roles") or [],
                        "reported": any(r.get("mid") == mem["id"] and r.get("date") == ts for r in reps),
                        "events": [_lite(e, today, ts) for e in evs if _mine(mem, e) and shown(e, since)]})
    since = db["settings"].get("tracking_since") or ts
    mgr = [_lite(e, today, ts) for e in evs if e.get("key") and shown(e, since) and not any(_mine(m, e) for m in team)]
    members.append({"id": "mgr", "name": _mgr_name(db), "roles": [], "mgr": True, "events": mgr})
    internal = [_lite(e, today, ts) for e in evs if e["kind"] == "internal"
                and (not e["done"] or str(e.get("done_at", "")).startswith(gtoday))]
    days = []
    for i in range(-7, TEAM_AHEAD + 1):
        d = today + timedelta(days=i)
        days.append({"d": fmt(d), "wd": engine.wd(d), "nice": agenda.nice(d), "rel": _rel_fa(d, today), "fri": engine.is_friday(d),
                     "dn": int(fmt(d)[-2:]), "wi": d.weekday()})
    return {"me": me, "today": ts, "today_label": f"{engine.wd(today)} {agenda.nice(today)}", "members": members, "internal": internal,
            "projects": [{"id": p["id"], "name": p["name"]} for p in db["projects"]],
            "people": [{"id": m["id"], "name": m["name"]} for m in team] + [{"id": "mgr", "name": _mgr_name(db)}],
            "days": days, "office": agenda.OFFICE, "in_name": agenda.IN_NAME}


def _any_event(db, pid, month, key):
    p = _pj(db, pid)
    m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
    e = _event_of(db, p, m, key) if m else None
    if not e:
        raise PlanError("این کار دیگه در برنامه نیست.")
    return p, m, e


@app.get("/api/me/<token>/team")
def sup_team(token):
    mem = _sup_member(load(), token)
    return jsonify(_team_payload(mem["id"]))


SUP_LOG_KEEP, NEWS_KEEP = 400, 300


def _sup_log(db, mem, kind, label, project, text="", where=None, n=0):
    """What «پشتیبان» or «مدیرپروژه» changed in someone else's plan. The manager reads it under «تغییرات امروز» — no message."""
    lst = db["settings"].setdefault("sup_log", [])
    w = where or {}
    lst.insert(0, {"id": uuid.uuid4().hex[:8], "at": datetime.now().isoformat(timespec="milliseconds"), "by": mem["name"], "by_id": mem["id"],
                   "kind": kind, "label": label, "project": project, "text": text, "n": n,
                   "pid": w.get("pid"), "month": w.get("month"), "key": w.get("key")})
    del lst[SUP_LOG_KEEP:]


def _day_fa(ds):
    d = parse_jdate(ds)
    return f"{engine.wd(d)} {agenda.nice(d)}".translate(FA)


def _sup_tell(db, actor, items):
    """items: [(event, kind, text)]. Whoever the task belongs to (not the one who did it) gets a «تازه» mark on it in their
    page and one quiet push for all of it. Nothing on Telegram. The caller saves db and then sends what is returned."""
    team = db["settings"].get("team") or []
    now = datetime.now().isoformat(timespec="milliseconds")
    per = {}
    for e, kind, text in items:
        for m in team:
            if m["id"] == actor["id"] or not _mine(m, e):
                continue
            if kind != "note":                              # a note already shows as «پیام تازه»
                news = m.setdefault("news", {})
                news[_mem_seen_key(e["pid"], e["month"], e["key"])] = {"at": now, "by": actor["name"], "kind": kind, "text": text}
                if len(news) > NEWS_KEEP:
                    for k, _ in sorted(news.items(), key=lambda kv: kv[1]["at"])[:len(news) - NEWS_KEEP]:
                        news.pop(k, None)
            per.setdefault(m["id"], (m, []))[1].append((e, kind, text))
    out = []
    for mid, (m, lst) in per.items():
        if not m.get("me_token"):
            continue
        e, kind, text = lst[0]
        lab = _me_label(e)
        if len(lst) == 1:
            title = {"move": f"{actor['name']} کارت رو جابه‌جا کرد", "new": f"{actor['name']} برات کار تازه گذاشت",
                     "note": f"{actor['name']} روی کارت نوشت"}.get(kind, actor["name"])
            body = f"«{lab}»" + (f"\n{text}" if text else "")
        else:
            moves = all(k == "move" for _, k, _ in lst)
            title = (f"{actor['name']} {len(lst)} کارت رو جابه‌جا کرد" if moves else f"{actor['name']}: {len(lst)} تغییر در کارهایت").translate(FA)
            body = "، ".join(f"«{_me_label(x)}»" for x, _, _ in lst[:3]) + ("…" if len(lst) > 3 else "")
        k = f"{e['pid']}|{e['month']}|{e['key']}"
        out.append(("m:" + mid, {"title": title, "body": body[:240], "tag": "task:" + k, "kind": "task",
                                 "icon": _av_icon(db, actor.get("id") or "mgr", mid),
                                 "url": f"/me/{m['me_token']}?task=" + urllib.parse.quote(k, safe="")}))
    return out


@app.post("/api/me/<token>/sup/done")
def sup_done(token):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        mem = _sup_member(db, token)
        p, m, e = _any_event(db, b.get("pid"), b.get("month"), str(b.get("key")))
        on = bool(b.get("done", True))
        _set_done(m, [e["key"]], on, mem["name"])
        if on and b.get("note"):
            _add_note(m, e["key"], mem["name"], b["note"], "done", mem["id"])
        if on and (m.get("delays") or {}).get(e["key"]):
            m["delays"][e["key"]]["resolved"] = True
        if not _mine(mem, e):
            _sup_log(db, mem, "done" if on else "undone", _me_label(e), e["project"], _clean_note(b.get("note")) if on else "", e)
        save(db)
    return jsonify(_team_payload(mem["id"]))


@app.post("/api/me/<token>/sup/note")
def sup_note(token):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        mem = _sup_member(db, token)
        p, m, e = _any_event(db, b.get("pid"), b.get("month"), str(b.get("key")))
        n = _add_note(m, e["key"], mem["name"], b.get("text"), "note", mem["id"])
        if not n:
            raise PlanError("چیزی ننوشته‌اید.")
        if not _mine(mem, e):
            _sup_log(db, mem, "note", _me_label(e), e["project"], n["text"], e)
        pushes = _sup_tell(db, mem, [(e, "note", n["text"][:180])])
        save(db)
    push_people(pushes)
    return jsonify(_team_payload(mem["id"]))


@app.post("/api/me/<token>/sup/shift")
def sup_shift(token):
    """Move anyone's task. A plan task goes through the same reflow as the manager's (preview first);
    an internal task just gets its new date. Everyone whose task moved sees «تازه» on it and gets a push; the manager
    finds it under «تغییرات امروز»."""
    b = request.get_json(force=True)
    db = load()
    mem = _sup_member(db, token)
    pid, month, key, date_s = b.get("pid"), b.get("month"), str(b.get("key") or ""), str(b.get("date") or "")
    p, m, e = _any_event(db, pid, month, key)
    try:
        parse_jdate(date_s)
    except Exception:  # noqa: BLE001
        raise PlanError("تاریخ درست نیست.")
    if pid == IN_PID:
        if b.get("preview"):
            return jsonify({"changes": [{"key": key, "title": e["title"], "from": e["date"], "to": date_s}],
                            "publish_moved": 0, "new_conflicts": [], "solved_conflicts": []})
        with _lock:
            db = load()
            old = e["date"]
            _in_move(db, key, date_s, mem["name"])
            pushes = []
            if old != fmt(parse_jdate(date_s)):
                _sup_log(db, mem, "move", _me_label(e), e["project"], _day_fa(date_s), e)
                pushes = _sup_tell(db, mem, [(e, "move", f"از {_day_fa(old)} به {_day_fa(date_s)}")])
            save(db)
        push_people(pushes)
        return jsonify(_team_payload(mem["id"]))
    r = _shift_do(pid, month, {"key": key, "date": date_s, "preview": bool(b.get("preview"))}, by=mem["name"], tell=False)
    if b.get("preview"):
        return jsonify({k: r.get(k) for k in ("changes", "publish_moved", "new_conflicts", "solved_conflicts")})
    ch = r.get("changes") or []
    if ch:
        with _lock:
            db = load()
            p = _pj(db, pid)
            m = next((x for x in p["months"] if x["month"] == month), None)
            items = []
            for c in ch:
                ev = _event_of(db, p, m, c["key"]) if m else None
                if ev and not ev["done"]:
                    items.append((ev, "move", f"از {_day_fa(c['from'])} به {_day_fa(c['to'])}"))
            _sup_log(db, mem, "move", _me_label(e), e["project"], _day_fa(date_s), e, n=len(ch) - 1)
            pushes = _sup_tell(db, mem, items)
            save(db)
        push_people(pushes)
    return jsonify(_team_payload(mem["id"]))


@app.post("/api/me/<token>/sup/task")
def sup_task(token):
    """Create, edit or delete an internal task. Whoever gets it sees «تازه» in their page and a push on their phone."""
    b = request.get_json(force=True)
    t, pushes = None, []
    with _lock:
        db = load()
        mem = _sup_member(db, token)
        snap = None
        names = {x["id"]: x["name"] for x in db["settings"].get("team") or []}
        names["mgr"] = _mgr_name(db)
        lname = lambda x: (_proj(db, x.get("link") or "") or {}).get("name") or agenda.OFFICE  # noqa: E731
        if b.get("delete"):
            old = _in_task(db, str(b.get("id") or ""))
            snap = _in_delete(db, str(b.get("id") or ""))
            _sup_log(db, mem, "del", old["title"], lname(old))
        elif b.get("restore"):
            _in_restore(db, b["restore"])
            rt = (b["restore"] or {}).get("task") or {}
            _sup_log(db, mem, "restore", rt.get("title", ""), lname(rt), where={"pid": IN_PID, "month": IN_PID, "key": rt.get("id")})
        else:
            before = dict(_in_task(db, str(b["id"]))) if b.get("id") else None
            t, fresh = _in_upsert(db, b, mem["name"])
            where = {"pid": IN_PID, "month": IN_PID, "key": t["id"]}
            who = "، ".join(names.get(i, "") for i in t["who"] if names.get(i))
            ev = None
            try:
                ev = _any_event(db, IN_PID, IN_PID, t["id"])[2]
            except PlanError:
                pass
            items = []
            if before is None:
                _sup_log(db, mem, "new", t["title"], lname(t), f"برای {who}، {_day_fa(t['date'])}", where)
                if ev:
                    items = [(ev, "new", _day_fa(t["date"]))]
            else:
                moved = before["date"] != t["date"]
                _sup_log(db, mem, "edit", t["title"], lname(t), (f"به {_day_fa(t['date'])}" if moved else ""), where)
                if ev:
                    fr = set(fresh)
                    items = [(ev, "move", f"از {_day_fa(before['date'])} به {_day_fa(t['date'])}")] if moved else []
                    if fr:                                  # newly added people hear «new»; the rest only about the move
                        tell_new = _sup_tell(db, mem, [({**ev, "who_ids": list(fr)}, "new", _day_fa(t["date"]))])
                        pushes += tell_new
                        items = [({**ev, "who_ids": [i for i in ev.get("who_ids") or [] if i not in fr]}, k, x) for _, k, x in items]
            pushes += _sup_tell(db, mem, items)
        save(db)
    push_people(pushes)
    return jsonify({**_team_payload(mem["id"]), "task": t, "undo": snap})


def _report_lines(evs_today, delays_today):
    done = [_me_label(e) + " · " + re.sub(r"\(.*?\)", "", e["project"]).strip() for e in evs_today if e["done"]]
    late = [{"label": _me_label(e) + " · " + re.sub(r"\(.*?\)", "", e["project"]).strip(), "reason": (e.get("delay") or {}).get("reason", "")}
            for e in evs_today if not e["done"] and e.get("delay")]
    open_ = [_me_label(e) + " · " + re.sub(r"\(.*?\)", "", e["project"]).strip() for e in evs_today if not e["done"] and not e.get("delay")]
    return done, late, open_


@app.post("/api/me/<token>/report")
def me_report(token):
    b = request.get_json(force=True)
    text = str(b.get("text") or "").strip()[:1200]
    with _lock:
        db = load()
        mem = _me_member(db, token) or abort(404)
        pl = _me_payload(db, mem, days_ahead=0)
        todays = [e for e in pl["events"] if e["when"] in ("today", "late")]
        done, late, open_ = _report_lines(todays, None)
        now_s = datetime.now().isoformat(timespec="seconds")
        old = next((r for r in db["settings"].setdefault("reports", []) if r.get("mid") == mem["id"] and r.get("date") == pl["today"]), None)
        rep = {"id": (old or {}).get("id") or "r" + uuid.uuid4().hex[:8], "mid": mem["id"], "name": mem["name"], "date": pl["today"],
               "at": (old or {}).get("created") or (old or {}).get("at") or now_s, "text": text, "done": done, "late": late, "open": open_}
        rep["created"] = rep["at"]                     # «فرستاده شد» keeps the first time; every change after it is «ویرایش شد»
        if old:
            rep["edited_at"] = now_s
            rep["edits"] = int(old.get("edits") or 0) + 1
        reps = [r for r in db["settings"]["reports"] if not (r.get("mid") == mem["id"] and r.get("date") == pl["today"])]
        db["settings"]["reports"] = ([rep] + reps)[:ME_REPORTS_KEEP]
        save(db)
        st = db["settings"]
    body = []
    if done:
        body.append(f"✅ انجام شد ({len(done)}):\n" + "\n".join("• " + x for x in done[:15]))
    if late:
        body.append(f"⏰ عقب ({len(late)}):\n" + "\n".join(f"• {x['label']}" + (f" — {x['reason']}" if x["reason"] else "") for x in late[:10]))
    if open_:
        body.append(f"○ مونده ({len(open_)}):\n" + "\n".join("• " + x for x in open_[:10]))
    if text:
        body.append(f"📝 «{text}»")
    threading.Thread(target=lambda: NOTIFIER.deliver(st, T("mgr.me_report", who=mem["name"]) + (" (ویرایش شد)" if old else ""),
                                                     "\n\n".join(body) or T("mgr.me_report_empty"),
                                                     NOTIFIER.url("#/team")), daemon=True).start()
    return jsonify({**_me_payload(load(), mem), "sent": rep})


@app.post("/api/team/<mid>/link")
def team_link(mid):
    """Personal page link for one member (rotate=true makes the old link stop working)."""
    b = request.get_json(silent=True) or {}
    with _lock:
        db = load()
        mem = _member(db, mid) or abort(404)
        if b.get("rotate") or not mem.get("me_token"):
            if mem.get("me_token"):
                sec_log("link-renewed", f"لینک شخصی «{mem['name']}» عوض شد؛ لینک قبلی دیگه باز نمی‌شه")
            mem["me_token"] = _secrets.token_urlsafe(24)
            save(db)
        tok = mem["me_token"]
    links = _links_for(f"/me/{tok}")
    return jsonify({"ok": True, "name": mem["name"], "path": f"/me/{tok}", "links": links, "can_tg": bool(mem.get("chat_id")),
                    "remote": remote.STATE["status"],
                    "error": "" if links else "این کامپیوتر به شبکه وصل نیست یا برنامه فقط برای همین کامپیوتر بازه؛ لینک فقط روی همین کامپیوتر کار می‌کنه."})


@app.post("/api/team/<mid>/link/telegram")
def team_link_tg(mid):
    b = request.get_json(silent=True) or {}
    db = load()
    mem = _member(db, mid) or abort(404)
    if not mem.get("chat_id") or not mem.get("me_token"):
        raise PlanError("اول عضو باید ربات رو در تلگرام شروع کرده باشه.")
    url = str(b.get("url") or "")
    if not url.endswith("/me/" + mem["me_token"]):
        raise PlanError("لینک نامعتبره.")
    try:
        https = url.startswith("https://")
        tg.send_text(tg.config(db["settings"]), mem["chat_id"], None,
                     T("team.mylink", name=mem["name"]) if https else T("team.mylink_lan", name=mem["name"], url=url),
                     {"inline_keyboard": [[{"text": T("btn.my_tasks"), "web_app": {"url": url}}]]} if https else None)
    except tg.TgError as e:
        return jsonify({"ok": False, "error": str(e)})
    return jsonify({"ok": True})


@app.get("/api/team/overview")
def team_overview():
    """Manager's view: every member's day at a glance + latest reports."""
    db, evs = fresh_events()
    today = agenda.today()
    ts = fmt(today)
    since = db["settings"].get("tracking_since") or ts
    reps = db["settings"].get("reports") or []
    out = []
    for mem in db["settings"].get("team") or []:
        mine = [e for e in evs if _mine(mem, e)]
        tday = [e for e in mine if e["date"] == ts]
        msince = _mem_since(db, mem, ts)
        late = [e for e in mine if msince <= e["date"] < ts and not e["done"]]
        delays = [{"label": _me_label(e), "project": e["project"], **e["delay"]} for e in mine if e.get("delay")]
        own = [{**n, "label": _me_label(e), "project": e["project"], "pid": e["pid"], "month": e["month"], "key": e["key"],
                 "new": str(n.get("at") or "") > str(e.get("notes_seen") or "")}
                for e in mine for n in e.get("notes") or []
                if n.get("kind") != "move" and (n.get("who") == mem["id"] or n.get("by") == mem["name"])]
        unread = sum(1 for n in own if n["new"])
        notes = sorted(own, key=lambda n: n["at"], reverse=True)[:6]
        out.append({"id": mem["id"], "name": mem["name"], "roles": mem.get("roles") or [], "has_link": bool(mem.get("me_token")),
                    "tg": bool(mem.get("chat_id")),
                    "today": {"total": len(tday), "done": sum(1 for e in tday if e["done"])}, "late": len(late),
                    "delays": delays[:6], "notes": notes, "unread": unread,
                    "report": next((r for r in reps if r.get("mid") == mem["id"]), None),
                    "reported_today": any(r.get("mid") == mem["id"] and r.get("date") == ts for r in reps)})
    team = {}
    for e in evs:                                   # shared tasks count once for the team
        if any(_mine(m, e) for m in db["settings"].get("team") or []):
            team[(e["pid"], e["month"], e["key"])] = e
    tv = list(team.values())
    totals = {"total": sum(1 for e in tv if e["date"] == ts), "done": sum(1 for e in tv if e["date"] == ts and e["done"]),
              "late": sum(1 for e in tv if since <= e["date"] < ts and not e["done"]), "delays": sum(1 for e in tv if e.get("delay"))}
    gtoday = today.togregorian().isoformat()
    changes = [x for x in db["settings"].get("sup_log") or [] if str(x.get("at") or "").startswith(gtoday)][:80]
    return jsonify({"today": ts, "members": out, "reports": reps[:40], "totals": totals, "changes": changes})


# ----------------------------------------------------------------- «هفته‌ای که گذشت»: one card, sendable to the team
def _week_summary(db, evs):
    today = agenda.today()
    lo = max(fmt(today - timedelta(days=6)), db["settings"].get("tracking_since") or "")
    ts = fmt(today)
    wk = [e for e in evs if e.get("key") and lo <= e["date"] <= ts]
    done = [e for e in wk if e["done"]]

    def on_time(e):
        at = str(e.get("done_at") or "")[:10]
        try:
            return bool(at) and at <= parse_jdate(e["date"]).togregorian().isoformat()
        except Exception:  # noqa: BLE001
            return False
    team = db["settings"].get("team") or []
    people = []
    for mem in team:
        mine = [e for e in wk if _mine(mem, e)]
        n = sum(1 for e in mine if e["done"])
        if n:                                       # the thank-you line names only who actually did something
            people.append({"name": mem["name"], "done": n, "total": len(mine)})
    people.sort(key=lambda x: (-x["done"], x["name"]))
    a, b = today - timedelta(days=6), today
    out = {"from": fmt(a), "to": ts, "range": f"{agenda.nice(a)} تا {agenda.nice(b)}".translate(FA),
           "total": len(wk), "done": len(done), "on_time": sum(1 for e in done if on_time(e)),
           "publish": sum(1 for e in done if e["kind"] == "publish"),
           "recording": sum(1 for e in done if e["kind"] == "recording"),
           "internal": sum(1 for e in done if e["kind"] == "internal"),
           "open": len(wk) - len(done), "people": people}
    out["text"] = _week_text(out)
    return out


def _week_text(w):
    lines = [T("week.head", range=w["range"]), ""]
    if not w["total"]:
        return "\n".join(lines + [T("week.empty")])
    lines.append(T("week.done", done=w["done"], total=w["total"]) + (T("week.on_time", on_time=w["on_time"]) if w["done"] else ""))
    if w["publish"]:
        lines.append(T("week.pub", n=w["publish"]))
    if w["recording"]:
        lines.append(T("week.rec", n=w["recording"]))
    if w["internal"]:
        lines.append(T("week.internal", n=w["internal"]))
    if w["people"]:
        lines += ["", "👏 " + "، ".join(f"{p['name']} {p['done']}" for p in w["people"][:8])]
    lines += ["", T("week.all_done") if w["open"] == 0 else T("week.open", n=w["open"])]
    return "\n".join(lines).translate(FA)


@app.get("/api/week")
def week_summary():
    db, evs = fresh_events()
    return jsonify(_week_summary(db, evs))


@app.post("/api/week/send")
def week_send():
    """The card goes to every team member who is connected to the bot (and to the manager)."""
    db, evs = fresh_events()
    cfg = tg.config(db["settings"])
    if not cfg.get("token"):
        raise PlanError("اول ربات تلگرام رو در تنظیمات وصل کنین.")
    text = _week_summary(db, evs)["text"]
    chats = [m["chat_id"] for m in db["settings"].get("team") or [] if m.get("chat_id")]
    mgr = _mgr_chat(db["settings"])
    if mgr and mgr not in chats:
        chats.append(mgr)
    if not chats:
        raise PlanError("هنوز کسی از تیم به ربات وصل نیست.")
    sent = 0
    for c in chats:
        try:
            tg.send_text(cfg, c, None, text)
            sent += 1
        except tg.TgError as er:
            print("week card:", c, er)
    if not sent:
        raise PlanError("پیام نرفت؛ اتصال تلگرام رو بررسی کنین.")
    db = load()
    db["settings"]["week_sent"] = fmt(agenda.today())
    save(db)
    return jsonify({"ok": True, "sent": sent})


@app.get("/api/team/<mid>/me")
def team_member_view(mid):
    """Manager opens a member's page inside the app (same data the member sees)."""
    db = load()
    mem = _member(db, mid) or abort(404)
    return jsonify(_me_payload(db, mem))


# ----------------------------------------------------------------- «صفحه مشتری»: the client's own page (personal link per project)
def _client_project(db, token):
    token = str(token or "")
    if len(token) < 20:
        return None
    return next((p for p in db["projects"] if p.get("client_token") and _hmac.compare_digest(p["client_token"], token)), None)


def _client_months(p):
    """Every month of the project: the client has one page for the whole collaboration."""
    return sorted(p["months"], key=lambda m: m["summary"]["first_publish"]["date"])


CLIENT_KINDS = ("recording", "publish", "report", "meeting")


def _client_snap(db, p, m):
    """What the client sees, frozen: key -> date (+ title/number for contents)."""
    out = {}
    for e in agenda.month_events(db, p, m):
        if e["kind"] in CLIENT_KINDS and e.get("key"):
            x = {"d": e["date"], "k": e["kind"]}
            if e["kind"] == "publish":
                x.update(n=engine.cnum(e["code"]), t=e.get("ctitle") or "")
            out[e["key"]] = x
    return out


def _session_label(kind, key, keys):
    lab = {"recording": "جلسه ضبط", "report": "گزارش عملکرد", "meeting": "جلسه تحلیل"}[kind]
    same = sorted(k for k in keys if keys[k] == kind)
    if len(same) > 1 and key in same:
        lab += " " + ("اول", "دوم", "سوم", "چهارم", "پنجم")[min(same.index(key), 4)]
    return lab


def _client_changes(db, p, m, evs=None):
    """What moved after the client approved: dates, titles, contents added or dropped. Newest plan vs the baseline."""
    snap = (m.get("approval") or {}).get("snap")
    if not snap:
        return []
    evs = evs if evs is not None else agenda.month_events(db, p, m)
    now = {e["key"]: e for e in evs if e["kind"] in CLIENT_KINDS and e.get("key")}
    kinds_old = {k: v["k"] for k, v in snap.items()}
    kinds_new = {k: e["kind"] for k, e in now.items()}
    nice = lambda ds: f"{engine.wd(parse_jdate(ds))} {agenda.nice(parse_jdate(ds))}"
    out = []
    for k, old in snap.items():
        e = now.get(k)
        if old["k"] == "publish":
            name = f"«{old['t']}»" if old.get("t") else f"محتوای {old.get('n', '')}"
        else:
            name = _session_label(old["k"], k, kinds_old)
        if e is None:
            out.append({"id": f"{k}|x", "key": k, "type": "removed", "kind": old["k"], "code": "",
                        "date": old["d"], "from": old["d"], "to": "", "text": f"{name} از برنامه برداشته شد"})
            continue
        if e["date"] != old["d"]:
            out.append({"id": f"{k}|{e['date']}", "key": k, "type": "date", "kind": old["k"], "code": e.get("code", ""),
                        "date": e["date"], "from": old["d"], "to": e["date"], "from_nice": nice(old["d"]), "to_nice": nice(e["date"]),
                        "text": f"{name} از {nice(old['d'])} به {nice(e['date'])} رفت"})
        if old["k"] == "publish" and old.get("t") and (e.get("ctitle") or "") != old["t"]:
            nt = e.get("ctitle") or ""
            out.append({"id": f"{k}|t|{nt[:40]}", "key": k, "type": "title", "kind": "publish", "code": e.get("code", ""),
                        "date": e["date"], "from": old["t"], "to": nt,
                        "text": f"«{old['t']}» حالا «{nt}» هست" if nt
                        else f"عنوان «{old['t']}» برداشته شد"})
    for k, e in now.items():
        if k not in snap:
            if e["kind"] == "publish":
                text = (f"«{e['ctitle']}» به برنامه اضافه شد ({nice(e['date'])})" if e.get("ctitle")
                        else f"یک محتوای تازه برای {nice(e['date'])} اضافه شد")
            else:
                text = f"{_session_label(e['kind'], k, kinds_new)} اضافه شد ({nice(e['date'])})"
            out.append({"id": f"{k}|+{e['date']}", "key": k, "type": "added", "kind": e["kind"], "code": e.get("code", ""),
                        "date": e["date"], "from": "", "to": e["date"], "text": text})
    out.sort(key=lambda c: (c["date"] or "", c["id"]))
    return out


def _client_grid(items, today):
    """The month on one screen: whole weeks (Saturday → Friday) from the first thing to the last."""
    ds = sorted(parse_jdate(x["date"]) for x in items if x.get("date"))
    if not ds:
        return []
    start = ds[0] - timedelta(days=ds[0].weekday())                     # jdatetime: Saturday 0 … Friday 6
    end = ds[-1] + timedelta(days=6 - ds[-1].weekday())
    out, d = [], start
    while d <= end and len(out) < 84:
        out.append({"d": fmt(d), "n": d.day, "mn": agenda.nice(d).split(" ")[-1] if (d.day == 1 or d == start) else "",
                    "past": d < today, "today": d == today, "fri": engine.is_friday(d)})
        d += timedelta(days=1)
    return out


def _client_payload(db, p):
    brand = db["settings"].get("brand") or {}
    today = agenda.today()
    since = db["settings"].get("tracking_since") or fmt(today)
    if since == TRACK_ALL:      # the team sees every old step as «عقب افتاده»; the client keeps seeing old posts as published
        since = db["settings"].get("client_since") or since
    months = []
    for m in _client_months(p):
        evs = [e for e in agenda.month_events(db, p, m) if e["kind"] in ("recording", "publish", "report", "meeting")]
        contents, sessions = [], []
        recs = [e for e in evs if e["kind"] == "recording"]
        for e in evs:
            d = parse_jdate(e["date"])
            when = {"date": e["date"], "wd": engine.wd(d), "nice": agenda.nice(d), "past": d < today, "today": d == today}
            att = (m.get("attach") or {}).get(e["key"]) or {}
            link = att.get("url") or (f"/api/c/{p['client_token']}/file/{m['month']}/{e['key']}" if att.get("file") else "")
            if e["kind"] == "publish":
                contents.append({**when, "n": engine.cnum(e["code"]), "code": e["code"],
                                 "type": "اسلاید" if e["ctype"] == "اسلاید" else "ریل", "title": e.get("ctitle") or "",
                                 "published": bool(e["done"]) or e["date"] < since, "link": link,
                                 "scenario": _scn_view((m.get("scenarios") or {}).get(e["code"]), client=True),
                                 "video": _video_view(db["settings"], (m.get("videos") or {}).get(e["code"]),
                                                      f"/api/c/{p['client_token']}/video/{m['month']}/{e['code']}", client=True),
                                 "comments": [{k: c.get(k) for k in ("by", "at", "text")}
                                              for c in (m.get("client_comments") or {}).get(e["code"], [])][-10:]})
            else:
                lab = {"recording": "جلسه ضبط", "report": "گزارش عملکرد", "meeting": "جلسه تحلیل"}[e["kind"]]
                if e["kind"] == "recording" and len(recs) > 1:
                    lab += " اول" if e is recs[0] else " دوم"
                extra = ""
                if e["kind"] == "recording" and e.get("codes"):
                    a, _, b = str(e["codes"]).partition(" تا ")
                    try:
                        extra = f"محتواهای {engine.clabel(a)} تا {engine.clabel(b)}"
                    except ValueError:
                        extra = ""
                sessions.append({**when, "kind": e["kind"], "label": lab, "extra": extra, "done": bool(e["done"]), "key": e["key"],
                                 "link": link if e["kind"] == "report" else "", "file": bool(att.get("file"))})
        dues = _dues(db, p, m)
        for x in contents:
            dd = dues.get(x["code"]) or {}
            if x["scenario"] and x["scenario"].get("state") == "sent" and dd.get("scn") and not x["published"]:
                x["scn_due"] = _due_view(dd["scn"])
            if x["video"] and x["video"].get("state") == "sent" and dd.get("vid") and not x["published"]:
                x["vid_due"] = _due_view(dd["vid"])
        ap = m.get("approval") or {}
        s = m["summary"]
        seen = set(m.get("changes_seen") or [])
        changes = [{**c, "seen": c["id"] in seen} for c in _client_changes(db, p, m, evs)]
        moved = {c["key"]: c for c in changes if c["type"] == "date"}
        for x in contents:
            c = moved.get(f"pub.{x['code']}") or next((c for c in changes if c["type"] == "date" and c["code"] == x["code"]
                                                       and c["kind"] == "publish"), None)
            if c:
                x["was"] = c["from_nice"]
        for x in sessions:
            c = moved.get(x["key"])
            if c:
                x["was"] = c["from_nice"]
        months.append({"month": m["month"], "label": f"ماه {int(m['month'])}", "grid": _client_grid(contents + sessions, today),
                       "range": f"{agenda.nice(parse_jdate(s['first_publish']['date']))} تا {agenda.nice(parse_jdate(s['last_publish']['date']))}",
                       "approval": {k: ap.get(k) for k in ("status", "by", "at", "note", "resolved", "voice")},
                       "asks": bool(ap.get("status") == "pending" and (m.get("calendar_sent") or {}).get("ok")
                                    and s["first_publish"]["date"] >= fmt(today)),
                       "contents": contents, "sessions": sessions, "changes": changes,
                       "approved_at": ap.get("snap_at") if ap.get("snap") else None,
                       "first": s["first_publish"]["date"], "last": s["last_publish"]["date"],
                       "over": s["last_publish"]["date"] < fmt(today) and all(x["past"] for x in sessions),
                       "published": sum(1 for c in contents if c["published"])})
    return {"project": re.sub(r"\s*\(.*?\)\s*", " ", p["name"]).strip(), "brand": {"name": brand.get("name") or "", "color": ("#0b7a52" if (brand.get("color") or "").lower() in ("", "#0071e3") else brand["color"]),
            "contact": brand.get("contact") or "", "logo": bool(brand.get("logo"))}, "months": months,
            "push": {"key": push_public_key(), "ask": T("push.ask")}}


@app.get("/c/<token>")
def client_page(token):
    p = _client_project(load(), token)
    if not p:
        return _notice("این لینک دیگه معتبر نیست.<br>لطفاً لینک تازه رو از تیم بخواین.")
    pub = _pub_base()
    name = re.sub(r"\s*\(.*?\)\s*", " ", p["name"]).strip()
    r = app.response_class(_og_page("c.html", f"ریتم · {name}", C_OG_SUB,
                                     f"{pub}/c/{token}/og.png" if pub else ""), mimetype="text/html")
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


@app.get("/api/c/<token>")
def client_data(token):
    db = load()
    p = _client_project(db, token) or abort(404)
    if any(not (m.get("approval") or {}).get("status") for m in _client_months(p)):
        with _lock:                       # the first time the client sees a month is the baseline for «what changed»
            db = load()
            p = _client_project(db, token) or abort(404)
            now = datetime.now().isoformat(timespec="seconds")
            for m in _client_months(p):
                if not (m.get("approval") or {}).get("status"):
                    m["approval"] = {**(m.get("approval") or {}), "status": "informed", "snap": _client_snap(db, p, m), "snap_at": now}
            save(db)
    return jsonify(_client_payload(db, p))


@app.get("/api/c/<token>/logo")
def client_logo(token):
    db = load()
    _client_project(db, token) or abort(404)
    logo = (db["settings"].get("brand") or {}).get("logo")
    if not logo or "/" in logo or "\\" in logo:
        abort(404)
    return send_from_directory(os.path.join(BASE, "data"), logo)


@app.post("/api/c/<token>/comment")
def client_comment(token):
    """A note on one content («the caption of 4 should mention the branch»): lands on the publish task and with you."""
    b = request.get_json(force=True)
    db = load()
    p = _client_project(db, token) or abort(404)
    month, code = str(b.get("month") or ""), str(b.get("code") or "")
    text = re.sub(r"\s+", " ", str(b.get("text") or "")).strip()[:1000]
    who = re.sub(r"\s+", " ", str(b.get("name") or "")).strip()[:40] or "کارفرما"
    if not text:
        raise PlanError("لطفاً نظرتون رو بنویسین.")
    if month not in [m["month"] for m in _client_months(p)]:
        raise PlanError("این ماه پیدا نشد.")
    with _lock:
        db = load()
        p = _client_project(db, token) or abort(404)
        m = _month(p, month)
        ev = next((e for e in agenda.month_events(db, p, m) if e["kind"] == "publish" and e["code"] == code), None)
        if not ev:
            raise PlanError("این محتوا پیدا نشد.")
        lst = m.setdefault("client_comments", {}).setdefault(code, [])
        if len(lst) >= 30:
            raise PlanError("برای این محتوا نظر زیادی ثبت شده؛ لطفاً با تیم تماس بگیرین.")
        lst.append({"by": who, "at": datetime.now().isoformat(timespec="seconds"), "text": text})
        _add_note(m, ev["key"], who, text, "client")
        save(db)
    label = f"«{ev['ctitle']}»" if ev.get("ctitle") else f"محتوای {engine.clabel(code)}"
    st = load()["settings"]
    threading.Thread(target=lambda: NOTIFIER.deliver(st, T("mgr.comment_title", project=p["name"]), T("mgr.comment_body", who=who, label=label, text=text[:300]),
                                                     NOTIFIER.url("")), daemon=True).start()
    return jsonify(_client_payload(load(), _client_project(load(), token)))


@app.post("/api/c/<token>/seen")
def client_seen(token):
    """The client read the change notes: stop highlighting them (on every device)."""
    b = request.get_json(force=True)
    ids = [str(x)[:120] for x in (b.get("ids") or [])][:200]
    with _lock:
        db = load()
        p = _client_project(db, token) or abort(404)
        dirty = False
        for m in p["months"]:
            mine = {c["id"] for c in _client_changes(db, p, m)}
            new = [i for i in ids if i in mine and i not in (m.get("changes_seen") or [])]
            if new:
                m["changes_seen"] = ((m.get("changes_seen") or []) + new)[-300:]
                dirty = True
        if dirty:
            save(db)
    return jsonify(_client_payload(load(), _client_project(load(), token)))


@app.get("/api/c/<token>/file/<month>/<key>")
def client_file(token, month, key):
    db = load()
    p = _client_project(db, token) or abort(404)
    m = next((x for x in p["months"] if x["month"] == month), None) or abort(404)
    att = (m.get("attach") or {}).get(key) or {}
    name = att.get("file") or ""
    if not re.fullmatch(r"[\w\-]+\.(pdf|png|jpg|jpeg|webp)", name):
        abort(404)
    r = send_from_directory(os.path.join(FILES, "attach"), name, as_attachment=False)
    r.headers["Cache-Control"] = "private, max-age=300"
    r.headers["Content-Disposition"] = "inline"
    return r



# ----------------------------------------------------------------- team chat («پیام‌ها»): like Telegram, inside Ritm
CHAT = chat_mod.Chat(os.path.join(DATA_DIR, "data", "chat.json"), os.path.join(FILES, "chat"))
CHAT_VOICE_MAX = 10 * 1024 * 1024
CHAT_VOICE_SECS = 300
MGR_NAME = "مدیر"
CHAT_BOSS = "مدیر کل"
CHAT_STAFF = ("پشتیبان", "مدیرپروژه")       # with the مدیر کل: write to anyone and make groups


def _mgr_name(db):
    return re.sub(r"\s+", " ", str(db["settings"].get("mgr_name") or "")).strip()[:40] or MGR_NAME


def _clean_title(v):
    return re.sub(r"\s+", " ", str(v or "")).strip()[:30]


def _chat_label(name, title):
    """What the chat shows: «پشتیبان - مریم ره‌انجام» (the title the manager set, then the name)."""
    return f"{title} - {name}" if title else name


def _chat_people(db):
    st = db["settings"]
    team = st.get("team") or []
    out = [{"id": m["id"], "name": m["name"], "roles": (m.get("roles") or []) + (["مدیر"] if m.get("boss") else []),
            "title": _clean_title(m.get("chat_title")), "photo": to_int(m.get("photo"), 0), "boss": bool(m.get("boss"))} for m in team]
    for p in db.get("projects") or []:
        if p.get("client_token"):
            out.append({"id": "c:" + p["id"], "name": p.get("name") or "پروژه", "roles": ["کارفرما"], "title": "کارفرما",
                        "photo": 0, "boss": False})
    out.append({"id": "mgr", "name": _mgr_name(db), "roles": [CHAT_BOSS], "title": _clean_title(st.get("mgr_title")),
                "photo": to_int(st.get("mgr_photo"), 0)})
    for p in out:
        p["label"] = _chat_label(p["name"], p["title"])
    return out


def _chat_nudge():
    """Profiles changed: open chat pages pick up the new names and photos on their next poll."""
    with CHAT.lock:
        CHAT._bump(save=False)


AV_DIR = os.path.join(FILES, "avatars")
AV_MAX = 800_000
AV_MIME = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def _av_kind(b):
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    return None


def _av_drop(uid):
    for e in AV_MIME:
        try:
            os.remove(os.path.join(AV_DIR, f"{uid}.{e}"))
        except OSError:
            pass


def chat_profile(token=None):
    """Everyone sets (or removes) their own photo. The page sends it already cut square and small."""
    uid, name, people, db = _chat_who(token)
    if uid.startswith("c:"):
        raise PlanError("پروفایل کارفرما عکس نداره.")
    if not CHAT._rate_ok("av:" + uid, 30, 3600):
        return jsonify({"error": "چند بار پشت هم عوض شد؛ کمی بعد دوباره امتحان کنین."}), 429
    if request.mimetype == "application/json":
        if not (request.get_json(force=True, silent=True) or {}).get("remove"):
            raise PlanError("عکسی نرسید.")
        data, kind, ver = None, None, 0
    else:
        data = request.get_data(cache=False)
        if len(data) > AV_MAX:
            raise PlanError("این عکس خیلی بزرگه؛ عکس دیگری انتخاب کنین.")
        kind = _av_kind(data)
        if not kind:
            raise PlanError("این فایل عکس نیست؛ یک عکس JPG یا PNG انتخاب کنین.")
        ver = int(time.time() * 1000) % 10 ** 12
    with _lock:
        _av_drop(uid)
        if data:
            os.makedirs(AV_DIR, exist_ok=True)
            tmp = os.path.join(AV_DIR, f".{uid}.{kind}.tmp")
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, os.path.join(AV_DIR, f"{uid}.{kind}"))
        db = load()
        if uid == "mgr":
            db["settings"]["mgr_photo"] = ver
        else:
            mem = _member(db, uid) or abort(404)
            mem["photo"] = ver
        save(db)
    _chat_nudge()
    return jsonify({"ok": True, "photo": ver})


def chat_avatar(pid, token=None):
    uid, name, people, db = _chat_who(token)
    if pid not in [p["id"] for p in people]:
        abort(404)
    f = next((os.path.join(AV_DIR, f"{pid}.{e}") for e in AV_MIME if os.path.isfile(os.path.join(AV_DIR, f"{pid}.{e}"))), None)
    if not f:
        abort(404)
    resp = send_file(f, mimetype=AV_MIME[f.rsplit(".", 1)[1]], conditional=True, max_age=0)
    resp.headers["Cache-Control"] = "private, max-age=2592000, immutable"      # the address changes with every new photo
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp


def _chat_free(uid, people):
    """The مدیر کل, support and project managers: write to anyone, make groups."""
    if uid == "mgr":
        return True
    p = next((x for x in people if x["id"] == uid), None)
    return bool(p and (p.get("boss") or set(p.get("roles") or []) & set(CHAT_STAFF)))


def _is_support_id(pid, people):
    p = next((x for x in people if x["id"] == pid), None)
    return bool(p and "پشتیبان" in (p.get("roles") or []))


def _dm_rule(uid, cid, people):
    """Everyone else writes only to support and project managers; to the مدیر کل only once he has written to them.
    Two such people never had a reason to talk here: their old conversation leaves both lists (it is not deleted)."""
    if not cid.startswith("d:"):
        return "hidden" if uid.startswith("c:") else "open"
    ab = cid[2:].split("|")
    if uid not in ab or len(ab) != 2:
        return "open"
    other = ab[1] if ab[0] == uid else ab[0]
    if uid.startswith("c:") or other.startswith("c:"):
        # the client talks only with support: one side the client, the other a «پشتیبان» (the manager reads along)
        peer = other if uid.startswith("c:") else uid
        return "open" if (uid.startswith("c:") != other.startswith("c:")) and _is_support_id(peer, people) else "hidden"
    if _chat_free(uid, people) or (other != "mgr" and _chat_free(other, people)):
        return "open"
    if other == "mgr":
        return "open" if CHAT.has_from(cid, "mgr") else "locked"
    return "hidden"


def _chat_gate(uid, cid, people, write=False):
    st = _dm_rule(uid, cid, people)
    if st == "hidden":
        raise PlanError("این گفتگو پیدا نشد.")
    if write and st == "locked":
        raise PlanError(_locked_text(people))
    return st


def _locked_text(people):
    boss = next((p["name"] for p in people if p["id"] == "mgr"), MGR_NAME)
    return f"پیام به {boss} از طریق مدیرپروژه یا پشتیبانه؛ اگه خودش پیام بده، همین‌جا جواب می‌دهی."


def _chat_who(token):
    """(uid, name, people, db): a member by their link, or the manager (token None)."""
    db = load()
    people = _chat_people(db)
    if token is None:
        return "mgr", people[-1]["label"], people, db
    mem = _me_member(db, token)
    if mem:
        return mem["id"], _chat_label(mem["name"], _clean_title(mem.get("chat_title"))), people, db
    p = _client_project(db, token) or abort(404)
    me = next(x for x in people if x["id"] == "c:" + p["id"])
    return me["id"], me["label"], people, db


def _chat_state(uid, people, spy_all=False):
    ids = [p["id"] for p in people]
    with CHAT.lock:
        convs = CHAT.summary(uid, people, spy_all)
        for c in convs:
            if c["mine"]:
                ty, rc = CHAT.typers(c["id"], uid), CHAT.recorders(c["id"], uid)
                if ty:
                    c["typing"] = ty
                if rc:
                    c["rec"] = rc
        free = _chat_free(uid, people)
        ppl = [dict(p, dm=p["id"] != uid and (_is_support_id(uid, people) if p["id"].startswith("c:")
                             else (free or _dm_rule(uid, chat_mod.dm_id(uid, p["id"]), people) == "open"))) for p in people]
        locked_text = "" if free else _locked_text(people)
        if uid.startswith("c:"):
            sup = {p["id"] for p in people if _is_support_id(p["id"], people)}
            convs = [c for c in convs if c["id"].startswith("d:")]
            ppl = [p for p in ppl if p["id"] == uid or p["id"] in sup]
            locked_text = ""
        return {"me": uid, "rev": CHAT.rev, "convs": convs, "people": ppl, "presence": CHAT.presence(ids),
                "unread": sum(c["unread"] for c in convs if c["mine"] and not c["muted"]), "reacts": list(chat_mod.REACTS),
                "can_group": free, "locked_text": locked_text}


def _chat_open(uid, cid, ids, v=0):
    with CHAT.lock:
        return {"cid": cid, "delta": CHAT.delta(cid, v), "v": CHAT.last_v(cid), "reads": CHAT.reads(cid, ids),
                "typing": CHAT.typers(cid, uid), "rec": CHAT.recorders(cid, uid), "pin": CHAT.pin_of(cid)}


def push_people(items, urgency="high"):
    """items: [(key, data)] — key "mgr" or "m:<member id>". Never blocks; phones that left are forgotten."""
    with _push_lock:
        d = _push_db()
        subs = [(k, s, data) for k, data in items for s in d["subs"].get(k) or []]
        key, subject = d["key"], d.get("subject") or "mailto:ritm@localhost"
    if not subs:
        return

    def go():
        gone = []
        for k, sub, data in subs:
            try:
                webpush.send(sub, data, int(key["d"], 16), webpush.unb64u(key["pub"]), subject, urgency=urgency)
            except webpush.Gone:
                gone.append((k, sub.get("endpoint")))
            except RuntimeError as e:
                print("push:", e)
        if gone:
            with _push_lock:
                d2 = _push_db()
                for k, ep in gone:
                    d2["subs"][k] = [x for x in d2["subs"].get(k) or [] if x.get("endpoint") != ep]
                _push_write(d2)
    threading.Thread(target=go, daemon=True, name="push-chat").start()


def _av_icon(db, pid, to):
    """The face of «pid» for a notification on the phone of «to» ("mgr" or a member id); "" = no photo yet."""
    st = db["settings"]
    if pid == "mgr":
        v = to_int(st.get("mgr_photo"), 0)
    else:
        v = next((to_int(t.get("photo"), 0) for t in st.get("team") or [] if t["id"] == pid), 0)
    if not v:
        return ""
    if to == "mgr":
        return f"/api/chat/av/{pid}?v={v}"
    tok = next((t.get("me_token") for t in st.get("team") or [] if t["id"] == to), "")
    return f"/api/me/{tok}/chat/av/{pid}?v={v}" if tok else ""


def _chat_push(db, cid, m, mem, title, people):
    """One quiet line per new message, to the phones of everyone in it — not the sender, not whoever is looking at it,
    not a conversation someone muted (unless they were @mentioned). It says who, where and how many are waiting."""
    tokens = {t["id"]: t.get("me_token") for t in db["settings"].get("team") or []}
    cmap = {p["id"]: p.get("client_token") for p in db.get("projects") or []}
    body = (m.get("text") or "").strip()
    body = (body[:180] + "…" if len(body) > 180 else body) or "🎤 پیام صوتی"
    if m.get("fwd"):
        body = "↪️ " + body
    items = []
    with CHAT.lock:
        for u in mem:
            if u == m["from"] or CHAT.looking(u, cid):
                continue
            if u.startswith("c:") and not cid.startswith("d:"):
                continue
            men = u in (m.get("men") or [])
            pf = CHAT.prefs(u)
            if cid in pf["muted"] and not men:
                continue
            n = CHAT.unread(u, cid)
            if cid.startswith("d:"):
                head = m["name"]
            elif men:
                head = f"{m['name']} در «{title}» به تو اشاره کرد"
            else:
                head = f"{m['name']} در «{title}»"
            if n > 1 and not men:
                head += f" ({fa_digits(n)} پیام)"
            total = sum(CHAT.unread(u, c["id"]) for c in CHAT.summary(u, people) if c["mine"] and c["id"] not in pf["muted"])
            q = "?chat=" + urllib.parse.quote(cid, safe="")
            data = {"title": head, "body": body, "tag": "chat:" + cid, "kind": "chat", "n": total}
            q += "&msg=" + urllib.parse.quote(str(m.get("id") or ""), safe="")
            data["icon"] = _av_icon(db, m["from"], u)
            if u == "mgr":
                items.append(("mgr", dict(data, url="/" + q)))
            elif tokens.get(u):
                items.append(("m:" + u, dict(data, url=f"/me/{tokens[u]}{q}")))
            elif u.startswith("c:") and cmap.get(u[2:]):
                items.append((u[2:], dict(data, url=f"/c/{cmap[u[2:]]}{q}")))
    if items:
        push_people(items)


def fa_digits(n):
    return str(n).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def _chat_title(cid, people):
    if cid == chat_mod.ALL:
        return chat_mod.ALL_TITLE
    g = CHAT._data()["groups"].get(cid)
    return g["title"] if g else ""


def chat_home(token=None):
    uid, name, people, db = _chat_who(token)
    CHAT.touch(uid)
    s = _chat_state(uid, people, token is None and request.args.get("scope") == "1")
    s.update(push_key=push_public_key(), mgr=token is None, name=name)
    return jsonify(s)


def chat_poll(token=None):
    uid, name, people, db = _chat_who(token)
    ids = [p["id"] for p in people]
    since = to_int(request.args.get("rev"), 0)
    cid = str(request.args.get("open") or "")
    vis = request.args.get("vis") == "1"
    if cid and (not CHAT.can(uid, cid, ids, spy=token is None) or _dm_rule(uid, cid, people) == "hidden"):
        cid = ""
    member_of = bool(cid) and uid in (CHAT.members(cid, ids) or [])
    CHAT.touch(uid, cid if member_of else None, vis)
    CHAT.wait(since, (20 if vis and member_of else 25) if request.args.get("wait") == "1" else 0)
    CHAT.alive(uid)                           # a phone locked mid-wait must not count as «looking» → the push goes out
    people = _chat_people(load())             # names, titles and photos may have changed while we waited
    out = _chat_state(uid, people, token is None and request.args.get("scope") == "1")
    if cid:
        out["open"] = _chat_open(uid, cid, ids, to_int(request.args.get("v"), 0))
    return jsonify(out)


def chat_away(token=None):
    """The page went to the background (sendBeacon): from now on messages ring this phone."""
    uid, name, people, db = _chat_who(token)
    CHAT.touch(uid)
    return ("", 204)


def chat_conv(token=None):
    uid, name, people, db = _chat_who(token)
    ids = [p["id"] for p in people]
    cid = str(request.args.get("cid") or "")
    if not CHAT.can(uid, cid, ids, spy=token is None):
        raise PlanError("این گفتگو پیدا نشد.")
    st = _chat_gate(uid, cid, people)
    CHAT.touch(uid)
    with CHAT.lock:
        msgs, more = CHAT.history(cid, request.args.get("before") or None, max(10, min(200, to_int(request.args.get("limit"), 60))),
                                  request.args.get("around") or None)
        mem = CHAT.members(cid, ids)
        r = (CHAT._data()["read"].get(uid) or {}).get(cid, "")
        out = {"cid": cid, "msgs": msgs, "more": more, "v": CHAT.last_v(cid), "reads": CHAT.reads(cid, ids),
               "members": mem, "member": uid in mem, "title": _chat_title(cid, people), "my_read": r,
               "typing": CHAT.typers(cid, uid), "rec": CHAT.recorders(cid, uid), "presence": CHAT.presence(mem), "pin": CHAT.pin_of(cid),
               "locked": st == "locked", "by": CHAT.group_by(cid) if cid.startswith("g:") and cid != chat_mod.ALL else None}
    return jsonify(out)


def _chat_err(fn):
    try:
        return fn()
    except chat_mod.ChatError as e:
        raise PlanError(str(e))


def chat_send(token=None):
    uid, name, people, db = _chat_who(token)
    ids = [p["id"] for p in people]
    b = request.get_json(force=True)
    cid = str(b.get("cid") or "")
    fwd = None
    if isinstance(b.get("fwd"), dict):
        src = str(b["fwd"].get("cid") or "")
        if uid not in (CHAT.members(src, ids) or []) or _dm_rule(uid, src, people) == "hidden":   # only from a conversation one is really in
            raise PlanError("این پیام رو نمی‌شه هدایت کرد.")
        fwd = (src, str(b["fwd"].get("id") or ""))
    if _dm_rule(uid, cid, people) == "hidden":
        raise PlanError("گفتگو فقط با پشتیبانه." if uid.startswith("c:") else "فقط به مدیرپروژه‌ها و پشتیبان‌ها می‌شه پیام داد.")
    _chat_gate(uid, cid, people, write=True)
    men = [str(x) for x in b.get("mentions") or [] if isinstance(x, str)][:20]
    m, mem = _chat_err(lambda: CHAT.send(uid, name, cid, ids, b.get("text"),
                                         b.get("voice") if isinstance(b.get("voice"), dict) else None, b.get("reply_to"), men, fwd))
    _chat_push(db, cid, m, mem, _chat_title(cid, people), people)
    return jsonify({"msg": m, "rev": CHAT.rev})


def chat_read(token=None):
    uid, name, people, db = _chat_who(token)
    b = request.get_json(force=True)
    cid = str(b.get("cid") or "")
    if uid in (CHAT.members(cid, [p["id"] for p in people]) or []):      # the manager looking in from outside: no trace
        CHAT.mark_read(uid, cid, str(b.get("at") or "") or None)
    return jsonify({"ok": True})


def chat_typing(token=None):
    uid, name, people, db = _chat_who(token)
    b = request.get_json(force=True) or {}
    cid = str(b.get("cid") or "")
    if uid in (CHAT.members(cid, [p["id"] for p in people]) or []) and _dm_rule(uid, cid, people) == "open":
        if b.get("stop"):
            CHAT.stop_typing(uid, cid)
        else:
            CHAT.set_typing(uid, cid, str(b.get("kind") or "t"))
    return jsonify({"ok": True})


def chat_edit(token=None):
    uid, name, people, db = _chat_who(token)
    b = request.get_json(force=True)
    _chat_gate(uid, str(b.get("cid") or ""), people)
    if b.get("delete"):
        _chat_err(lambda: CHAT.delete(uid, str(b.get("cid") or ""), str(b.get("id") or "")))
        return jsonify({"ok": True})
    return jsonify({"msg": _chat_err(lambda: CHAT.edit(uid, str(b.get("cid") or ""), str(b.get("id") or ""), b.get("text")))})


def chat_react(token=None):
    uid, name, people, db = _chat_who(token)
    b = request.get_json(force=True)
    _chat_gate(uid, str(b.get("cid") or ""), people, write=True)
    m = _chat_err(lambda: CHAT.react(uid, str(b.get("cid") or ""), str(b.get("id") or ""), str(b.get("e") or ""), [p["id"] for p in people]))
    return jsonify({"msg": m})


def chat_heard(token=None):
    uid, name, people, db = _chat_who(token)
    b = request.get_json(force=True)
    _chat_gate(uid, str(b.get("cid") or ""), people)
    _chat_err(lambda: CHAT.heard(uid, str(b.get("cid") or ""), str(b.get("id") or ""), [p["id"] for p in people]))
    return jsonify({"ok": True})


def chat_pin(token=None):
    uid, name, people, db = _chat_who(token)
    b = request.get_json(force=True)
    cid = str(b.get("cid") or "")
    _chat_gate(uid, cid, people, write=True)
    _chat_err(lambda: CHAT.pin(uid, cid, str(b.get("id") or "") or None, [p["id"] for p in people]))
    return jsonify({"ok": True, "pin": CHAT.pin_of(cid)})


def chat_prefs(token=None):
    uid, name, people, db = _chat_who(token)
    b = request.get_json(force=True)
    _chat_gate(uid, str(b.get("cid") or ""), people)
    pf = _chat_err(lambda: CHAT.set_pref(uid, str(b.get("cid") or ""), [p["id"] for p in people],
                                         pin=b.get("pin") if isinstance(b.get("pin"), bool) else None,
                                         mute=b.get("mute") if isinstance(b.get("mute"), bool) else None))
    return jsonify({"ok": True, "prefs": pf})


def chat_search(token=None):
    uid, name, people, db = _chat_who(token)
    ids = [p["id"] for p in people]
    cid = str(request.args.get("cid") or "")
    with CHAT.lock:
        if cid:
            if not CHAT.can(uid, cid, ids, spy=token is None) or _dm_rule(uid, cid, people) == "hidden":
                raise PlanError("این گفتگو پیدا نشد.")
            cids = [cid]
        else:
            cids = [c["id"] for c in CHAT.summary(uid, people, token is None and request.args.get("scope") == "1")]
        hits = CHAT.search(cids, request.args.get("q"))
    return jsonify({"hits": hits})


def chat_voice_up(token=None):
    uid, name, people, db = _chat_who(token)
    data = request.get_data(cache=False)
    if len(data) > CHAT_VOICE_MAX:
        raise PlanError("صدا طولانی‌تر از حده؛ حداکثر ۵ دقیقه.")
    if len(data) < 600:
        raise PlanError("صدایی ضبط نشد؛ دوباره امتحان کنین.")
    ext = voice.sniff(data)
    if not ext:
        raise PlanError("این صدا شناخته نشد؛ دوباره ضبط کنین.")
    try:
        dur = float(request.args.get("dur") or 0)
    except ValueError:
        dur = 0.0
    try:
        if ext == "webm":
            dur = voice.webm_to_ogg(data)[1] or dur
        elif ext == "ogg":
            dur = voice.ogg_seconds(data) or dur
    except voice.VoiceError:
        pass
    if dur > CHAT_VOICE_SECS + 8:
        raise PlanError("صدا طولانی‌تر از حده؛ حداکثر ۵ دقیقه.")
    if not CHAT._rate_ok("v:" + uid, 60, 3600):
        return jsonify({"error": "تعداد ضبط‌ها زیاد شد؛ کمی بعد دوباره امتحان کنین."}), 429
    return jsonify(CHAT.voice_new(uid, data, ext, dur))


def chat_voice_get(vid, token=None):
    uid, name, people, db = _chat_who(token)
    f = CHAT.voice_file(uid, vid, [p["id"] for p in people], spy=token is None) or abort(404)
    resp = send_file(f[0], mimetype=voice.MIME[f[1]], conditional=True, max_age=0)
    resp.headers["Cache-Control"] = "private, max-age=86400"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp


def chat_push_sub(token=None):
    uid, name, people, db = _chat_who(token)
    b = request.get_json(force=True, silent=True) or {}
    sub = b.get("sub") if isinstance(b.get("sub"), dict) else {}
    ep = str(sub.get("endpoint") or "")[:800]
    if not _push_ok_endpoint(ep):
        raise PlanError("این مرورگر اعلان رو پشتیبانی نمی‌کنه.")
    keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
    clean = {"endpoint": ep, "keys": {"p256dh": str(keys.get("p256dh") or "")[:200], "auth": str(keys.get("auth") or "")[:100]},
             "at": datetime.now().isoformat(timespec="seconds"), "ua": str(request.headers.get("User-Agent") or "")[:160]}
    if not b.get("off"):
        try:
            webpush._pub_point(webpush.unb64u(clean["keys"]["p256dh"]))
            assert len(webpush.unb64u(clean["keys"]["auth"])) >= 16
        except Exception:  # noqa: BLE001
            raise PlanError("این مرورگر اعلان رو پشتیبانی نمی‌کنه.")
    k = "mgr" if uid == "mgr" else (uid[2:] if uid.startswith("c:") else "m:" + uid)
    with _push_lock:
        d = _push_db()
        lst = [x for x in d["subs"].get(k) or [] if x.get("endpoint") != ep]
        if not b.get("off"):
            lst = (lst + [clean])[-10:]
            d["subject"] = "https://" + request.host if SERVER or request.is_secure else d.get("subject") or ""
        d["subs"][k] = lst
        _push_write(d)
    if b.get("test") and not b.get("off"):
        push_people([(k, {"title": "🔔 اعلان پیام‌ها روشن شد", "body": "از این به بعد پیام تازه که بیاد، همین‌جا خبرت می‌کنیم.",
                          "url": ("/" if uid == "mgr" else f"/{'c' if uid.startswith('c:') else 'me'}/{token}") + "?chat=", "tag": "chat-hello", "kind": "chat"})], "normal")
    return jsonify({"ok": True, "on": not b.get("off")})


def chat_group(token=None):
    """The مدیر کل, support and project managers make groups; a group is changed or removed by its maker or the مدیر کل."""
    uid, name, people, db = _chat_who(token)
    if not _chat_free(uid, people):
        raise PlanError("گروه رو مدیرپروژه، پشتیبان یا مدیر کل می‌سازد.")
    b = request.get_json(force=True)
    if any(str(m).startswith("c:") for m in b.get("members") or []):
        raise PlanError("کارفرما فقط با پشتیبان گفتگو می‌کنه؛ به گروه اضافه نمی‌شه.")
    gid = str(b.get("id") or "") or None
    if gid:
        maker = CHAT.group_by(gid)
        if maker is None:
            raise PlanError("این گروه دیگه نیست.")
        if uid != "mgr" and maker != uid:
            raise PlanError("این گروه رو کس دیگری ساخته؛ فقط او یا مدیر کل تغییرش می‌دن.")
    try:
        if b.get("delete"):
            CHAT.group_delete(gid or "")
            return jsonify({"ok": True})
        gid = CHAT.group_save(gid, b.get("title"), b.get("members") or [], [p["id"] for p in people], by=uid)
    except chat_mod.ChatError as e:
        raise PlanError(str(e))
    return jsonify({"ok": True, "id": gid})


for _base, _sfx in (("/api/chat", "_mgr"), ("/api/me/<token>/chat", "_me"), ("/api/c/<token>/chat", "_c")):
    for _path, _fn, _meth in (("", chat_home, "GET"), ("/poll", chat_poll, "GET"), ("/away", chat_away, "POST"), ("/conv", chat_conv, "GET"),
                              ("/send", chat_send, "POST"), ("/read", chat_read, "POST"), ("/typing", chat_typing, "POST"),
                              ("/edit", chat_edit, "POST"), ("/voice", chat_voice_up, "POST"),
                              ("/voice/<vid>", chat_voice_get, "GET"), ("/push", chat_push_sub, "POST"),
                              ("/react", chat_react, "POST"), ("/heard", chat_heard, "POST"), ("/pin", chat_pin, "POST"),
                              ("/prefs", chat_prefs, "POST"), ("/search", chat_search, "GET"),
                              ("/profile", chat_profile, "POST"), ("/av/<pid>", chat_avatar, "GET")):
        app.add_url_rule(_base + _path, endpoint=_fn.__name__ + _sfx, view_func=_fn, methods=[_meth])
app.add_url_rule("/api/chat/group", endpoint="chat_group", view_func=chat_group, methods=["POST"])
app.add_url_rule("/api/me/<token>/chat/group", endpoint="chat_group_me", view_func=chat_group, methods=["POST"])
CHAT.rule = _dm_rule


@app.get("/me/sw.js")
def member_service_worker():
    r = send_from_directory(app.static_folder, "msw.js")
    r.headers["Cache-Control"] = "no-cache"
    r.headers["Service-Worker-Allowed"] = "/me/"
    return r


# ----------------------------------------------------------------- client voice notes
VOICE_MAX_BYTES = 6 * 1024 * 1024
VOICE_MAX_SECS = 180
_VOICE_RATE = {}


def _voice_path(vid):
    if not re.fullmatch(r"[0-9a-f]{20}", str(vid or "")):
        return None
    for ext in voice.MIME:
        f = os.path.join(VOICES, f"{vid}.{ext}")
        if os.path.exists(f):
            return f, ext
    return None


def _voice_refs(p):
    """Every voice id a project still points to (open or done requests, past approvals)."""
    ids = set()
    for m in p.get("months") or []:
        for a in [m.get("approval") or {}] + list(m.get("approval_history") or []):
            if (a.get("voice") or {}).get("id"):
                ids.add(a["voice"]["id"])
        for coll in ("scenarios", "videos"):
            for x in (m.get(coll) or {}).values():
                for r in x.get("reqs") or []:
                    if (r.get("voice") or {}).get("id"):
                        ids.add(r["voice"]["id"])
    return ids


def _voice_take(p, vid):
    """The voice the client just recorded for this project, ready to pin on a request (None when not sent)."""
    if not vid:
        return None
    up = (INBOX_STATE.get("voice_up") or {}).get(str(vid))
    if not up or up.get("pid") != p["id"] or not _voice_path(vid):
        raise PlanError("صدای ضبط‌شده پیدا نشد؛ یک بار دیگه ضبط کنین.")
    return {"id": str(vid), "dur": int(up.get("dur") or 0)}


@app.post("/api/c/<token>/push")
def client_push(token):
    """«خبرم کن» on the client's phone: keep (or drop) this phone's push address for the project."""
    p = _client_project(load(), token) or abort(404)
    b = request.get_json(force=True, silent=True) or {}
    sub = b.get("sub") if isinstance(b.get("sub"), dict) else {}
    ep = str(sub.get("endpoint") or "")[:800]
    if not _push_ok_endpoint(ep):
        raise PlanError("این مرورگر اعلان رو پشتیبانی نمی‌کنه.")
    keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
    clean = {"endpoint": ep, "keys": {"p256dh": str(keys.get("p256dh") or "")[:200], "auth": str(keys.get("auth") or "")[:100]},
             "at": datetime.now().isoformat(timespec="seconds"), "ua": str(request.headers.get("User-Agent") or "")[:160]}
    if not b.get("off"):
        try:
            webpush._pub_point(webpush.unb64u(clean["keys"]["p256dh"]))
            assert len(webpush.unb64u(clean["keys"]["auth"])) >= 16
        except Exception:  # noqa: BLE001
            raise PlanError("این مرورگر اعلان رو پشتیبانی نمی‌کنه.")
    with _push_lock:
        d = _push_db()
        lst = [x for x in d["subs"].get(p["id"]) or [] if x.get("endpoint") != ep]
        if not b.get("off"):
            lst = (lst + [clean])[-20:]
            d["subject"] = "https://" + request.host if SERVER or request.is_secure else d.get("subject") or ""
        d["subs"][p["id"]] = lst
        _push_write(d)
    if b.get("test") and not b.get("off"):
        push_client(p, "hello", "🔔 اعلان روشن شد", "از این به بعد هر وقت چیزی آماده شد، همین‌جا خبرتون می‌کنیم.", tag="hello")
    return jsonify({"ok": True, "on": not b.get("off")})


@app.post("/api/c/push/renew")
def client_push_renew():
    """The browser replaced this phone's push address by itself: move every project that had the old one."""
    b = request.get_json(force=True, silent=True) or {}
    old, sub = str(b.get("old") or ""), b.get("sub") if isinstance(b.get("sub"), dict) else {}
    ep = str(sub.get("endpoint") or "")[:800]
    if not old or not _push_ok_endpoint(ep):
        return jsonify({"ok": False})
    keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
    with _push_lock:
        d = _push_db()
        n = 0
        for pid, lst in d["subs"].items():
            for x in lst:
                if x.get("endpoint") == old:
                    x.update(endpoint=ep, keys={"p256dh": str(keys.get("p256dh") or "")[:200],
                                                "auth": str(keys.get("auth") or "")[:100]})
                    n += 1
        if n:
            _push_write(d)
    return jsonify({"ok": bool(n)})


@app.get("/c/sw.js")
def client_service_worker():
    r = send_from_directory(app.static_folder, "csw.js")
    r.headers["Cache-Control"] = "no-cache"
    r.headers["Service-Worker-Allowed"] = "/c/"
    return r


@app.post("/api/c/<token>/voice")
def client_voice_upload(token):
    """The client's recording arrives as soon as they stop; sending the request later only points to it."""
    db = load()
    p = _client_project(db, token) or abort(404)
    now = time.time()
    hits = [x for x in _VOICE_RATE.get(p["id"], []) if now - x < 3600]
    if len(hits) >= 40:
        return jsonify({"error": "تعداد ضبط‌ها زیاد شد؛ کمی بعد دوباره امتحان کنین."}), 429
    data = request.get_data(cache=False)
    if len(data) > VOICE_MAX_BYTES:
        raise PlanError("صدا طولانی‌تر از حده؛ حداکثر ۳ دقیقه.")
    if len(data) < 600:
        raise PlanError("صدایی ضبط نشد؛ دوباره امتحان کنین.")
    ext = voice.sniff(data)
    if not ext:
        raise PlanError("این صدا شناخته نشد؛ دوباره ضبط کنین.")
    try:
        dur = float(request.args.get("dur") or 0)
    except ValueError:
        dur = 0.0
    try:
        if ext == "webm":
            dur = voice.webm_to_ogg(data)[1] or dur
        elif ext == "ogg":
            dur = voice.ogg_seconds(data) or dur
    except voice.VoiceError:
        pass
    if dur > VOICE_MAX_SECS + 8:
        raise PlanError("صدا طولانی‌تر از حده؛ حداکثر ۳ دقیقه.")
    vid = uuid.uuid4().hex[:20]
    os.makedirs(VOICES, exist_ok=True)
    with open(os.path.join(VOICES, f"{vid}.{ext}"), "wb") as f:
        f.write(data)
    with _tg_lock:
        ups = {k: u for k, u in (INBOX_STATE.get("voice_up") or {}).items() if now - u.get("at", 0) < 86400}
        ups[vid] = {"pid": p["id"], "ext": ext, "dur": round(max(0.0, dur)), "at": now}
        INBOX_STATE["voice_up"] = ups
        _save_tg_state()
    _VOICE_RATE[p["id"]] = hits + [now]
    return jsonify({"id": vid, "dur": round(max(0.0, dur))})


def _voice_send(vid):
    f = _voice_path(vid) or abort(404)
    resp = send_file(f[0], mimetype=voice.MIME[f[1]], conditional=True, max_age=0)
    resp.headers["Cache-Control"] = "private, max-age=86400"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp


@app.get("/api/c/<token>/voice/<vid>")
def client_voice_get(token, vid):
    p = _client_project(load(), token) or abort(404)
    if vid not in _voice_refs(p):
        abort(404)
    return _voice_send(vid)


@app.get("/api/voice/<vid>")
def voice_get(vid):
    return _voice_send(vid)


@app.get("/api/me/<token>/voice/<vid>")
def member_voice_get(token, vid):
    db, _mem = _me_auth(token)
    if not any(vid in _voice_refs(p) for p in db["projects"]):
        abort(404)
    return _voice_send(vid)


def _tg_voice(cfg, chat, thread, vo, caption, reply_to=None):
    """Hand the client's voice to Telegram as a voice bubble; if that is refused, as a plain audio file."""
    if (vo or {}).get("tg") and chat:
        try:
            return tg.call(cfg, "sendVoice", {"chat_id": chat, "message_thread_id": thread, "voice": vo["tg"],
                                              "caption": caption.translate(FA), "duration": vo.get("dur") or None,
                                              "reply_to_message_id": reply_to, "allow_sending_without_reply": True if reply_to else None},
                           timeout=30)
        except tg.TgError as e:
            print("voice by id:", e)
    f = _voice_path((vo or {}).get("id"))
    if not f or not chat:
        return None
    with open(f[0], "rb") as fh:
        data = fh.read()
    blob, name, as_voice = voice.for_telegram(data, f[1])
    if as_voice:
        try:
            return tg.send_voice(cfg, chat, thread, name, blob, caption.translate(FA), duration=vo.get("dur"), reply_to=reply_to)
        except tg.TgError as e:
            print("voice bubble refused, sending as a file:", e)
    try:
        return tg.send_document(cfg, chat, thread, name, blob, caption.translate(FA))
    except tg.TgError as e:
        print("voice file:", e)
        return None


def _voice_label(note, vo):
    """How a request reads in a notification: the words, or that it was spoken."""
    dur = f" ({_tclock(vo.get('dur') or 0)})" if vo and vo.get("dur") else ""
    if note:
        return f"«{note}»" + ("\n" + T("voice.with", _keep=True, dur=dur) if vo else "")
    return T("voice.only", _keep=True, dur=dur)


def voice_cleanup():
    """Recordings nobody points to (recorded but never sent, or whose project is gone) leave after a day."""
    if not os.path.isdir(VOICES):
        return
    db = load()
    keep = set().union(*[_voice_refs(p) for p in db["projects"]]) if db["projects"] else set()
    keep |= set((INBOX_STATE.get("voice_up") or {}).keys())
    now = time.time()
    for n in os.listdir(VOICES):
        vid = n.split(".")[0]
        full = os.path.join(VOICES, n)
        if vid not in keep and now - os.path.getmtime(full) > 86400:
            try:
                os.remove(full)
            except OSError:
                pass


@app.post("/api/c/<token>/approval")
def client_approval(token):
    b = request.get_json(force=True)
    db = load()
    p = _client_project(db, token) or abort(404)
    month = str(b.get("month") or "")
    if month not in [m["month"] for m in _client_months(p)]:
        raise PlanError("این ماه پیدا نشد.")
    who = re.sub(r"\s+", " ", str(b.get("name") or "")).strip()[:40] or "کارفرما"
    now = datetime.now().isoformat(timespec="seconds")
    if b.get("action") == "approve":
        _set_approval(p["id"], month, status="approved", by=who, at=now, resolved=True)
        title, body = T("mgr.page_ok_title", project=p["name"], month=month), T("mgr.page_ok_body", who=who)
    elif b.get("action") == "changes":
        note = re.sub(r"\s+", " ", str(b.get("note") or "")).strip()[:1500]
        vo = _voice_take(p, b.get("voice"))
        if not note and not vo:
            raise PlanError("لطفاً بگین یا بنویسین چی تغییر کنه.")
        _set_approval(p["id"], month, status="changes_requested", by=who, note=note, voice=vo, at=now, resolved=False)
        title, body = T("mgr.cal_chg_title", project=p["name"], month=month), T("mgr.cal_chg_body", who=who, text=_voice_label(note, vo))
        if vo:
            st0 = load()["settings"]
            cfg0, mc = tg.config(st0), _mgr_chat(st0)
            if cfg0.get("token") and mc and not _moved():
                threading.Thread(target=_tg_voice, args=(cfg0, mc, None, vo, T("voice.cal_cap", who=who, month=int(month), project=p["name"])),
                                 daemon=True).start()
    else:
        raise PlanError("عملیات نامعتبره.")
    db = load()
    st = db["settings"]
    threading.Thread(target=lambda: NOTIFIER.deliver(st, title, body, NOTIFIER.url("")), daemon=True).start()
    p = _client_project(db, token)
    m = next((x for x in p["months"] if x["month"] == month), None)
    link, sent = p.get("telegram") or {}, (m or {}).get("calendar_sent") or {}
    if b.get("action") == "approve" and link.get("chat_id") and sent.get("msg_id"):
        cfg = tg.config(st)
        if cfg.get("token"):
            threading.Thread(target=lambda: tg.edit_markup(cfg, link["chat_id"], sent["msg_id"],
                                                            _page_kb(p, tg.buttons([[(f"✅ تأیید شد — {who}", "noop")]]))),
                             daemon=True).start()
    return jsonify(_client_payload(db, p))


def _links_for(path, prefer_public=False):
    """Every address a phone could use: the internet one (if «از هر جا» is on) first, then office Wi-Fi."""
    port = int(os.environ.get("PORT", 8000))
    host = os.environ.get("HOST", "0.0.0.0")
    out = []
    pub = remote.public_url()
    if pub:
        out.append({"ip": "اینترنت", "url": pub + path, "qr": _qr_svg(pub + path), "public": True})
    ips = lan_ips() if host in ("0.0.0.0", "") else ([] if host.startswith("127.") else [host])
    out += [{"ip": ip, "url": f"http://{ip}:{port}{path}", "qr": _qr_svg(f"http://{ip}:{port}{path}"), "public": False} for ip in ips[:4]]
    return out


@app.post("/api/projects/<pid>/client-link")
def project_client_link(pid):
    b = request.get_json(silent=True) or {}
    with _lock:
        db = load()
        p = find(db, pid)
        if b.get("rotate") or not p.get("client_token"):
            if p.get("client_token"):
                sec_log("link-renewed", f"لینک کارفرمای «{p['name']}» عوض شد؛ لینک قبلی دیگه باز نمی‌شه")
            p["client_token"] = _secrets.token_urlsafe(24)
            save(db)
        tok = p["client_token"]
    path = f"/c/{tok}"
    return jsonify({"ok": True, "name": p["name"], "path": path, "links": _links_for(path), "remote": remote.STATE["status"],
                    "can_tg": bool((p.get("telegram") or {}).get("chat_id"))})


@app.post("/api/projects/<pid>/client-link/telegram")
def project_client_link_tg(pid):
    b = request.get_json(silent=True) or {}
    db = load()
    p = find(db, pid)
    link = p.get("telegram") or {}
    if not link.get("chat_id") or not p.get("client_token"):
        raise PlanError("این پروژه به گروه تلگرامی وصل نیست.")
    url = str(b.get("url") or "")
    if not url.endswith("/c/" + p["client_token"]):
        raise PlanError("لینک نامعتبره.")
    try:
        _tg_client_text(tg.config(db["settings"]), p, "link",
                     T("client.link", project=p["name"], url=url),
                     {"inline_keyboard": [[{"text": T("btn.cal_page"), "url": url}]]} if url.startswith("https://") else None)
    except tg.TgError as e:
        return jsonify({"ok": False, "error": str(e)})
    return jsonify({"ok": True})


# ----------------------------------------------------------------- scenario writer: titles from her own page
def _scenario_codes(m, key):
    """r2.scen1 -> the content codes of recording 2."""
    mt = re.match(r"r(\d+)\.scen", key or "")
    if not mt:
        return []
    sess = (m.get("summary") or {}).get("recording_sessions") or []
    i = int(mt.group(1)) - 1
    if i >= len(sess):
        return []
    a, _, b = str(sess[i].get("codes") or "").partition(" تا ")
    try:
        lo, hi = engine.cnum(a), engine.cnum(b)
    except ValueError:
        return []
    return [engine.ccode(m["month"], n) for n in range(lo, hi + 1)]


def _scenario_contents(db, p, m, key):
    codes = _scenario_codes(m, key)
    if not codes:
        return []
    titles = m.get("titles") or {}
    types = {e["code"]: e["ctype"] for e in agenda.month_events(db, p, m) if e["kind"] == "publish"}
    return [{"code": c, "n": engine.cnum(c), "type": "اسلاید" if types.get(c) == "اسلاید" else "ریل", "title": titles.get(c, "")} for c in codes]


@app.post("/api/me/<token>/title")
def me_title(token):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        mem = _me_member(db, token) or abort(404)
        p, m, e = _me_event(db, mem, b.get("pid"), b.get("month"), str(b.get("key")))
        code = str(b.get("code") or "").translate(engine._FA_DIGITS)
        if code not in _scenario_codes(m, e["key"]):
            raise PlanError("این محتوا مربوط به این سناریو نیست.")
        title = re.sub(r"\s+", " ", str(b.get("title") or "")).strip()[:140]
        t = m.setdefault("titles", {})
        if title:
            t[code] = title
        else:
            t.pop(code, None)
        save(db)
    return jsonify({"ok": True, "contents": _scenario_contents(load(), p, m, e["key"])})


# ----------------------------------------------------------------- scenarios: written per content, seen and approved by the client
SCN_FIELDS = ("hook", "body", "caption", "shoot")          # shoot = note for the recording team, never shown to the client
SCN_LIMITS = {"hook": 300, "body": 6000, "caption": 2200, "shoot": 1500}
SCN_STATE_FA = {"sent": "منتظر نظر کارفرما", "approved": "تأیید کارفرما", "changes": "اصلاحیه کارفرما"}


def _scn_clean(f):
    out = {}
    for k in SCN_FIELDS:
        v = str((f or {}).get(k) or "").replace("\r\n", "\n").replace("\r", "\n")
        v = re.sub(r"[ \t]+\n", "\n", v)
        v = re.sub(r"\n{4,}", "\n\n\n", v).strip()
        out[k] = v[:SCN_LIMITS[k]]
    return out


def _scn_key_for(m, code):
    """The scenario-writing task (r1.scen1 / r2.scen1) that covers this content."""
    for r in (1, 2, 3):
        if code in _scenario_codes(m, f"r{r}.scen1"):
            return f"r{r}.scen1"
    return ""


def _scn_open_req(s):
    return next((r for r in reversed(s.get("reqs") or []) if not r.get("done")), None)


def _scn_view(s, client=False):
    """One content's scenario, for the studio (everything) or the client (only what was sent, no team note)."""
    s = s or {}
    pub = s.get("pub")
    req = _scn_open_req(s)
    if client:
        if not pub:
            return None
        return {"v": s.get("v", 1), "hook": pub.get("hook", ""), "body": pub.get("body", ""), "caption": pub.get("caption", ""),
                "at": pub.get("at"), "state": s.get("state", "sent"), "ok": s.get("ok"),
                "req": {k: req.get(k) for k in ("note", "by", "at", "voice")} if req else None}
    draft = {k: (s.get("draft") or {}).get(k, "") for k in SCN_FIELDS}
    dirty = bool(pub) and any(draft[k] != pub.get(k, "") for k in ("hook", "body", "caption"))
    return {"draft": draft, "edited_at": s.get("edited_at"), "edited_by": s.get("edited_by"),
            "v": s.get("v", 0), "pub": pub, "state": s.get("state") if pub else ("draft" if draft["body"] or draft["hook"] else "empty"),
            "dirty": dirty, "ok": s.get("ok"), "req": req, "reqs": (s.get("reqs") or [])[-6:], "hist": (s.get("hist") or [])[-3:]}


def _studio_payload(db, p, m, key, mem=None):
    e = _event_of(db, p, m, key)
    if not e or e["kind"] != "scenario" or ".scen" not in key:
        raise PlanError("این کار سناریونویسی نیست.")
    today = agenda.today()
    d = parse_jdate(e["date"])
    sc = m.get("scenarios") or {}
    pubd = {x["code"]: x["date"] for x in agenda.month_events(db, p, m) if x["kind"] == "publish"}
    contents = []
    for c in _scenario_contents(db, p, m, key):
        pd = parse_jdate(pubd[c["code"]]) if c["code"] in pubd else None
        contents.append({**c, "scn": _scn_view(sc.get(c["code"])), "pub_nice": f"{engine.wd(pd)} {agenda.nice(pd)}" if pd else ""})
    rmt = re.match(r"r(\d+)\.", key)
    rec = int(rmt.group(1)) if rmt else 1
    sess = (m.get("summary") or {}).get("recording_sessions") or []
    rec_date = ""
    if rec - 1 < len(sess):
        rd = parse_jdate(sess[rec - 1]["date"])
        rec_date = f"{engine.wd(rd)} {agenda.nice(rd)}"
    return {"project": p["name"], "pid": p["id"], "month": m["month"], "key": key,
            "label": f"سناریوی {'ضبط اول' if rec == 1 else 'ضبط دوم'} · ماه {int(m['month'])}",
            "date": e["date"], "nice": f"{engine.wd(d)} {agenda.nice(d)}", "rel": _rel_fa(d, today), "done": bool(e["done"]),
            "rec_date": rec_date, "writer": mem["name"] if mem else "مدیر", "client_link": bool(p.get("client_token")),
            "contents": contents}


def scn_save(p, m, code, body, who):
    if code not in [c for k in ("r1.scen1", "r2.scen1", "r3.scen1") for c in _scenario_codes(m, k)]:
        raise PlanError("این محتوا در این ماه نیست.")
    s = m.setdefault("scenarios", {}).setdefault(code, {})
    if any(k in body for k in SCN_FIELDS):
        cur = s.get("draft") or {}
        s["draft"] = _scn_clean({**cur, **{k: body[k] for k in SCN_FIELDS if k in body}})
        s["edited_at"], s["edited_by"] = datetime.now().isoformat(timespec="seconds"), who
    if "title" in body:
        title = re.sub(r"\s+", " ", str(body.get("title") or "")).strip()[:140]
        t = m.setdefault("titles", {})
        if title:
            t[code] = title
        else:
            t.pop(code, None)
    return s


def scn_send(m, code, who):
    """Publish the draft as the client's next version; an open revision request counts as answered."""
    s = (m.get("scenarios") or {}).get(code)
    dr = (s or {}).get("draft") or {}
    if not dr.get("body") and not dr.get("hook"):
        raise PlanError(f"سناریوی محتوای {engine.clabel(code)} هنوز خالیه.".translate(FA))
    pub = s.get("pub")
    if pub and all(dr.get(k, "") == pub.get(k, "") for k in ("hook", "body", "caption")) and s.get("state") != "changes":
        return False                                     # nothing new to send
    now = datetime.now().isoformat(timespec="seconds")
    if pub:
        s.setdefault("hist", []).append({**pub, "v": s.get("v", 1), "state": s.get("state")})
        s["hist"] = s["hist"][-5:]
    s["v"] = s.get("v", 0) + 1
    s["pub"] = {**{k: dr.get(k, "") for k in SCN_FIELDS}, "at": now, "by": who}
    s["state"] = "sent"
    s.pop("ok", None)
    for r in s.get("reqs") or []:
        if not r.get("done"):
            r.update(done=True, done_at=now, answer_v=s["v"])
    return True


def _studio_ctx(token, pid, month, key):
    """(db, p, m, who, mem) for a member's own scenario task, or for the manager (token None)."""
    db = load()
    mem = None
    if token is not None:
        mem = _me_member(db, token) or abort(404)
        p, m, e = _me_event(db, mem, pid, month, key)
    else:
        p = find(db, pid)
        m = _month(p, month)
    return db, p, m, mem


def _studio_get(token, pid, month, key):
    db, p, m, mem = _studio_ctx(token, pid, month, key)
    return jsonify(_studio_payload(db, p, m, key, mem))


def _studio_save(token, pid, month, key):
    b = request.get_json(force=True)
    code = str(b.get("code") or "").translate(engine._FA_DIGITS)
    with _lock:
        db, p, m, mem = _studio_ctx(token, pid, month, key)
        if code not in _scenario_codes(m, key):
            raise PlanError("این محتوا مربوط به این سناریو نیست.")
        s = scn_save(p, m, code, b, mem["name"] if mem else "مدیر")
        save(db)
    return jsonify({"ok": True, "code": code, "scn": _scn_view(s), "title": (m.get("titles") or {}).get(code, "")})


def _studio_send(token, pid, month, key):
    b = request.get_json(force=True)
    codes = [str(c).translate(engine._FA_DIGITS) for c in (b.get("codes") or [])][:30]
    with _lock:
        db, p, m, mem = _studio_ctx(token, pid, month, key)
        who = mem["name"] if mem else "مدیر"
        mine = _scenario_codes(m, key)
        sent, answered = [], []
        for code in codes:
            if code not in mine:
                raise PlanError("این محتوا مربوط به این سناریو نیست.")
            had_req = bool(_scn_open_req((m.get("scenarios") or {}).get(code) or {}))
            if scn_send(m, code, who):
                (answered if had_req else sent).append(code)
        _auto_ticks(m, who)
        save(db)
        st = db["settings"]
    if sent or answered:
        n = lambda cs: "، ".join(engine.clabel(c) for c in cs).translate(FA)
        parts = ([T("mgr.scn_sent", codes=n(sent))] if sent else []) + \
                ([T("mgr.scn_answered", codes=n(answered))] if answered else [])
        if mem:
            threading.Thread(target=lambda: NOTIFIER.deliver(st, T("mgr.scn_sent_title", who=who, project=p["name"]),
                                                             ("؛ ".join(parts) + " " + T("mgr.scn_month", month=int(month))).translate(FA),
                                                             NOTIFIER.url("")), daemon=True).start()
    db = load()
    p = find(db, pid)
    return jsonify({**_studio_payload(db, p, _month(p, month), key, mem), "sent": sent, "answered": answered})


@app.get("/me/<token>/s/<pid>/<month>/<key>")
def me_studio_page(token, pid, month, key):
    if not _me_member(load(), token):
        return _notice("این لینک دیگه معتبر نیست.<br>از مدیرپروژه بخواین لینک تازه بفرسته.")
    r = send_from_directory(app.static_folder, "studio.html")
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


@app.get("/api/me/<token>/scn/<pid>/<month>/<key>")
def me_studio_get(token, pid, month, key):
    return _studio_get(token, pid, month, key)


@app.post("/api/me/<token>/scn/<pid>/<month>/<key>/save")
def me_studio_save(token, pid, month, key):
    return _studio_save(token, pid, month, key)


@app.post("/api/me/<token>/scn/<pid>/<month>/<key>/send")
def me_studio_send(token, pid, month, key):
    return _studio_send(token, pid, month, key)


@app.get("/studio/<pid>/<month>/<key>")
def studio_page(pid, month, key):
    r = send_from_directory(app.static_folder, "studio.html")
    r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/api/studio/<pid>/<month>/<key>")
def studio_get(pid, month, key):
    return _studio_get(None, pid, month, key)


@app.post("/api/studio/<pid>/<month>/<key>/save")
def studio_save(pid, month, key):
    return _studio_save(None, pid, month, key)


@app.post("/api/studio/<pid>/<month>/<key>/send")
def studio_send(pid, month, key):
    return _studio_send(None, pid, month, key)


@app.post("/api/studio/<pid>/<month>/<key>/done")
def studio_done(pid, month, key):
    with _lock:
        db = load()
        p = find(db, pid)
        m = _month(p, month)
        _set_done(m, [key], bool((request.get_json(silent=True) or {}).get("done", True)), "مدیر")
        save(db)
    return _studio_get(None, pid, month, key)


def _scn_revisions_for(db, mem):
    """Open client revision requests on scenarios this member writes: their to-do list at the top of «my tasks»."""
    out = []
    for p in db["projects"]:
        for m in p["months"]:
            for code, s in (m.get("scenarios") or {}).items():
                r = _scn_open_req(s)
                if not r:
                    continue
                key = _scn_key_for(m, code)
                e = _event_of(db, p, m, key) if key else None
                if not e or not _mine(mem, e):
                    continue
                out.append({"pid": p["id"], "project": p["name"], "month": m["month"], "key": key, "code": code,
                            "n": engine.cnum(code), "title": (m.get("titles") or {}).get(code, ""),
                            "note": r.get("note", ""), "by": r.get("by", ""), "at": r.get("at", ""), "voice": r.get("voice")})
    out.sort(key=lambda x: x["at"])
    return out


def _tell_writers(p, m, code, text, vo=None):
    """Personal Telegram to whoever writes this content's scenario, with a button straight into the studio."""
    try:
        db = load()
        cfg = tg.config(db["settings"])
        if not cfg.get("token") or _moved():
            return
        key = _scn_key_for(m, code)
        e = _event_of(db, _proj(db, p["id"]), _month(_proj(db, p["id"]), m["month"]), key) if key else None
        if not e:
            return
        pub = remote.public_url()
        for mem in db["settings"].get("team") or []:
            if not mem.get("chat_id") or not _mine(mem, e):
                continue
            url = f"{pub}/me/{mem['me_token']}/s/{p['id']}/{m['month']}/{key}?c={code}"
            kb = ({"inline_keyboard": [[{"text": T("btn.open_scn"), "web_app": {"url": url}}]]}
                  if pub.startswith("https://") and mem.get("me_token") else None)
            try:
                r = tg.send_text(cfg, mem["chat_id"], None, text.translate(FA), kb)
                if vo:
                    _tg_voice(cfg, mem["chat_id"], None, vo, T("voice.client_cap"), reply_to=(r or {}).get("message_id"))
            except tg.TgError as er:
                print("scenario message:", mem.get("name"), er)
    except Exception as er:  # noqa: BLE001
        print("scenario message:", type(er).__name__, er)


@app.post("/api/c/<token>/scenario")
def client_scenario(token):
    """The client approves a content's scenario, or asks for a revision (it lands with the writer)."""
    b = request.get_json(force=True)
    month, code = str(b.get("month") or ""), str(b.get("code") or "")
    who = re.sub(r"\s+", " ", str(b.get("name") or "")).strip()[:40] or "کارفرما"
    action = b.get("action")
    note = re.sub(r"[ \t]+", " ", str(b.get("note") or "")).strip()[:1500]
    now = datetime.now().isoformat(timespec="seconds")
    with _lock:
        db = load()
        p = _client_project(db, token) or abort(404)
        m = next((x for x in p["months"] if x["month"] == month), None)
        s = ((m or {}).get("scenarios") or {}).get(code)
        if not s or not s.get("pub"):
            raise PlanError("سناریوی این محتوا هنوز ارسال نشده.")
        if action == "approve":
            s["state"], s["ok"] = "approved", {"by": who, "at": now, "v": s.get("v", 1)}
        elif action == "changes":
            vo = _voice_take(p, b.get("voice"))
            if not note and not vo:
                raise PlanError("لطفاً بگین یا بنویسین چی در سناریو عوض بشه.")
            s["state"] = "changes"
            s.pop("ok", None)
            s.setdefault("reqs", []).append({"id": uuid.uuid4().hex[:8], "note": note, "by": who, "at": now, "v": s.get("v", 1), "done": False,
                                             **({"voice": vo} if vo else {})})
            s["reqs"] = s["reqs"][-20:]
        else:
            raise PlanError("عملیات نامعتبره.")
        title = (m.get("titles") or {}).get(code, "")
        _auto_ticks(m, "کارفرما")
        save(db)
        st = db["settings"]
    label = T("lbl.content", code=engine.clabel(code), title=title)
    if action == "approve":
        t, body = T("mgr.scn_ok_title", label=label), T("mgr.scn_ok_body", who=who, project=p["name"], month=int(month))
    else:
        vo = (s.get("reqs") or [{}])[-1].get("voice")
        t, body = T("mgr.scn_fix_title", project=p["name"]), T("mgr.scn_fix_body", who=who, label=label, note=_voice_label(note[:400], vo))
        threading.Thread(target=_tell_writers, args=(p, m, code, T("scn.to_writer", label=label, project=p["name"], note=_voice_label(note[:800], vo)), vo),
                         daemon=True).start()
    threading.Thread(target=lambda: NOTIFIER.deliver(st, t.translate(FA), body.translate(FA), NOTIFIER.url("")), daemon=True).start()
    return jsonify(_client_payload(load(), _client_project(load(), token)))


def scenario_news(now=None, settle=600):
    """Fresh scenario versions are announced in the client's group once, together, after the writer pauses."""
    now = now or datetime.now()
    db = load()
    cn = db["settings"].get("client_notify") or {}
    cfg = tg.config(db["settings"])
    if not cn.get("enabled", True) or not cfg.get("token"):
        return
    for p in db["projects"]:
        link = p.get("telegram") or {}
        if not link.get("chat_id"):
            continue
        for m in p["months"]:
            sc = m.get("scenarios") or {}
            fresh = {c: s for c, s in sc.items() if s.get("pub") and s.get("v", 0) > s.get("told", 0) and s.get("state") == "sent"}
            if not fresh:
                continue
            newest = max(datetime.fromisoformat(s["pub"]["at"]) for s in fresh.values())
            if (now - newest).total_seconds() < settle:
                continue
            first = sorted(c for c, s in fresh.items() if s.get("v", 1) == 1 or not s.get("hist"))
            again = sorted(c for c in fresh if c not in first)
            pubs = {e["code"]: e for e in agenda.month_events(db, p, m) if e["kind"] == "publish"}
            name = lambda c: _plain_name(pubs[c]) if c in pubs else engine.clabel(c)
            n = lambda cs: (" و ".join(name(c) for c in cs) if len(cs) <= 3 else T("scn.many", n=len(cs)))
            lines = []
            if first:
                lines.append(T("scn.ready", names=n(first)))
            if again:
                lines.append(T("scn.again_too" if first else "scn.again", names=n(again)))
            url = _client_url(p)
            if url:
                lines.append("\n" + T("scn.page"))
            kb = {"inline_keyboard": [[{"text": T("btn.read_scn"), "url": url}]]} if url else None
            try:
                _tg_client_text(cfg, p, "scn", "\n".join(lines).translate(FA), kb)
            except tg.TgError as e:
                print("scenario news:", e)
                continue
            push_client(p, "scn", T("push.scn_t"), T("push.scn_b", names=n(first + again)).translate(FA), tag="scn" + m["month"],
                        open_=f"{m['month']}:{(first + again)[0]}" if len(first + again) == 1 else "")
            with _lock:
                d2 = load()
                mm = next((x for x in (_proj(d2, p["id"]) or {"months": []})["months"] if x["month"] == m["month"]), None)
                if mm is not None:
                    for c, s in fresh.items():
                        if c in (mm.get("scenarios") or {}):
                            mm["scenarios"][c]["told"] = s.get("v", 1)
                    save(d2)


# ----------------------------------------------------------------- crew: who works on this month, and the recording-day page
def _clean_crew(db, raw):
    """{role: [member ids]} from the browser; only real members who have that role."""
    team = {t["id"]: t for t in db["settings"].get("team") or []}
    out = {}
    for r, ids in (raw or {}).items() if isinstance(raw, dict) else []:
        r = str(r).strip()[:40]
        keep = list(dict.fromkeys(str(i) for i in (ids or []) if str(i) in team and r in (team[str(i)].get("roles") or [])))
        if r and keep:
            out[r] = list(dict.fromkeys(out.get(r, []) + keep))
    return out


def _prev_crew(p, month):
    """The crew of the month before (the natural default for the next one)."""
    prev = [m for m in p["months"] if int(m["month"]) < int(month) and m.get("crew")]
    return dict(prev[-1]["crew"]) if prev else {}


@app.put("/api/projects/<pid>/months/<month>/crew")
def set_crew(pid, month):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        p = find(db, pid)
        m = _month(p, month)
        old = agenda.crew_of(db, m)
        m["crew"] = _clean_crew(db, b.get("crew"))
        save(db)
        new = agenda.crew_of(db, m)
    added = {i for ids in new.values() for i in ids} - {i for ids in old.values() for i in ids}
    if added and old:
        threading.Thread(target=_tell_crew_added, args=(pid, month, added), daemon=True).start()
    return jsonify(project_view(load(), find(load(), pid)))


def _tell_crew_added(pid, month, ids):
    """Someone joined an existing month: a short personal note, so their new tasks are not a surprise."""
    try:
        db = load()
        cfg = tg.config(db["settings"])
        if not cfg.get("token") or _moved():
            return
        p = _proj(db, pid)
        pub = remote.public_url()
        for mem in db["settings"].get("team") or []:
            if mem["id"] not in ids or not mem.get("chat_id"):
                continue
            kb = ({"inline_keyboard": [[{"text": T("btn.crew_tasks"), "web_app": {"url": f"{pub}/me/{mem['me_token']}"}}]]}
                  if pub.startswith("https://") and mem.get("me_token") else None)
            tg.send_text(cfg, mem["chat_id"], None, T("team.crew_added", month=int(month), project=p["name"]).translate(FA), kb)
    except Exception as er:  # noqa: BLE001
        print("crew message:", type(er).__name__, er)


def _crew_scn(s):
    """What the crew and the editor read: the version the client saw (or the draft if nothing was sent yet), with the team note."""
    s = s or {}
    pub, dr = s.get("pub"), s.get("draft") or {}
    src = pub or dr
    if not (src.get("body") or src.get("hook")):
        return None
    st = s.get("state") if pub else "draft"
    note = dr.get("shoot") or (pub or {}).get("shoot") or ""
    req = _scn_open_req(s)
    return {"hook": src.get("hook", ""), "body": src.get("body", ""), "caption": src.get("caption", ""), "shoot": note,
            "state": st, "v": s.get("v", 0), "req": req.get("note") if req else "", "req_voice": req.get("voice") if req else None}


def _rec_codes(m, key):
    mt = re.match(r"r(\d+)\.rec$", key or "")
    return _scenario_codes(m, f"r{mt.group(1)}.scen1") if mt else []


def _shoot_payload(db, p, m, key, mem=None):
    e = _event_of(db, p, m, key)
    if not e or e["kind"] != "recording":
        raise PlanError("این کار جلسه ضبط نیست.")
    d = parse_jdate(e["date"])
    sc, shot, titles = m.get("scenarios") or {}, m.get("shot") or {}, m.get("titles") or {}
    types = {c["code"]: c["type"] for c in _scenario_contents(db, p, m, key.replace(".rec", ".scen1"))}
    items = [{"code": c, "n": engine.cnum(c), "type": types.get(c, "ریل"), "title": titles.get(c, ""),
              "scn": _crew_scn(sc.get(c)), "shot": shot.get(c)} for c in _rec_codes(m, key)]
    rec = int(key[1:key.index(".")])
    return {"project": p["name"], "pid": p["id"], "month": m["month"], "key": key,
            "label": f"{'ضبط اول' if rec == 1 else 'ضبط دوم'} · ماه {int(m['month'])}",
            "date": e["date"], "nice": f"{engine.wd(d)} {agenda.nice(d)}", "rel": _rel_fa(d, agenda.today()),
            "note": e.get("desc") or "", "crew": e.get("who") or [], "me": mem["name"] if mem else "مدیر",
            "done": bool(e["done"]), "items": items, "at": datetime.now().isoformat(timespec="seconds")}


def _shoot_ctx(token, pid, month, key):
    db = load()
    mem = None
    if token is not None:
        mem = _me_member(db, token) or abort(404)
        p, m, e = _me_event(db, mem, pid, month, key)
    else:
        p = find(db, pid)
        m = _month(p, month)
    return db, p, m, mem


def _shoot_get(token, pid, month, key):
    db, p, m, mem = _shoot_ctx(token, pid, month, key)
    return jsonify(_shoot_payload(db, p, m, key, mem))


def _shoot_mark(token, pid, month, key):
    """«ضبط شد» on one content (many people on set may tick; the last word wins)."""
    b = request.get_json(force=True)
    code = str(b.get("code") or "").translate(engine._FA_DIGITS)
    with _lock:
        db, p, m, mem = _shoot_ctx(token, pid, month, key)
        if code not in _rec_codes(m, key):
            raise PlanError("این محتوا در این جلسه ضبط نیست.")
        sh = m.setdefault("shot", {})
        if b.get("on", True):
            sh[code] = {"by": mem["name"] if mem else "مدیر", "at": datetime.now().isoformat(timespec="seconds")}
        else:
            sh.pop(code, None)
        _auto_ticks(m, mem["name"] if mem else "مدیر")
        save(db)
        return jsonify(_shoot_payload(db, p, m, key, mem))


@app.get("/me/<token>/r/<pid>/<month>/<key>")
def me_shoot_page(token, pid, month, key):
    if not _me_member(load(), token):
        return _notice("این لینک دیگه معتبر نیست.<br>از مدیرپروژه بخواین لینک تازه بفرسته.")
    r = send_from_directory(app.static_folder, "shoot.html")
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


@app.get("/api/me/<token>/shoot/<pid>/<month>/<key>")
def me_shoot_get(token, pid, month, key):
    return _shoot_get(token, pid, month, key)


@app.post("/api/me/<token>/shoot/<pid>/<month>/<key>/shot")
def me_shoot_mark(token, pid, month, key):
    return _shoot_mark(token, pid, month, key)


@app.get("/shoot/<pid>/<month>/<key>")
def shoot_page(pid, month, key):
    r = send_from_directory(app.static_folder, "shoot.html")
    r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/api/shoot/<pid>/<month>/<key>")
def shoot_get(pid, month, key):
    return _shoot_get(None, pid, month, key)


@app.post("/api/shoot/<pid>/<month>/<key>/shot")
def shoot_mark(pid, month, key):
    return _shoot_mark(None, pid, month, key)


# ----------------------------------------------------------------- videos: the edit lives in the project's Telegram group, plays in Ritm
tgvideo.SESSION_PATH = os.path.join(DATA_DIR, "data", "tg_video.session")
_LATIN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
VIDEO_SAFE = ("video/mp4", "video/webm")


def _video_file(msg):
    """The video inside a Telegram message (sent as a video, or as a file that is one) -> what Ritm keeps, or None."""
    v, kind = msg.get("video"), "video"
    if not v:
        d = msg.get("document") or {}
        if str(d.get("mime_type") or "").startswith("video/") or re.search(r"\.(mp4|m4v|mov|webm|mkv)$", d.get("file_name") or "", re.I):
            v, kind = d, "file"
    if not v or not v.get("file_id"):
        return None
    th = v.get("thumbnail") or v.get("thumb") or {}
    name = v.get("file_name") or ""
    mime = v.get("mime_type") or ("video/quicktime" if name.lower().endswith(".mov") else "video/mp4")
    out = {"chat": (msg.get("chat") or {}).get("id"), "msg": msg.get("message_id"), "fid": v["file_id"],
           "fuid": v.get("file_unique_id", ""), "size": int(v.get("file_size") or 0), "mime": mime,
           "dur": int(v.get("duration") or 0), "w": int(v.get("width") or 0), "h": int(v.get("height") or 0),
           "thumb": th.get("file_id", ""), "name": name[:120], "as": kind}
    if out["size"] > tgvideo.BOTAPI_MAX:
        alt = tgvideo.pick_quality(v.get("qualities"))
        if alt:
            out["alt"] = alt
    return out


# A big video's lighter qualities are sometimes made by Telegram a little after the message arrives. Forwarding the
# message (silently, to the manager's own chat, deleted at once) returns it again — now with its qualities.
_ALT_TRIED = {}


def _iso_ts(s):
    try:
        return datetime.fromisoformat(str(s)).timestamp()
    except (TypeError, ValueError):
        return 0


def video_fetch_alt(settings, f):
    chat = _mgr_chat(settings)
    cfg = tg.config(settings)
    if not chat or not cfg["token"] or not f.get("chat") or not f.get("msg"):
        return None
    try:
        r = tg.call(cfg, "forwardMessage", {"chat_id": chat, "from_chat_id": f["chat"], "message_id": f["msg"],
                                            "disable_notification": True}, timeout=20)
    except tg.TgError as e:
        print("video alt:", e)
        return None
    try:
        if r.get("message_id"):
            tg.call(cfg, "deleteMessage", {"chat_id": chat, "message_id": r["message_id"]}, timeout=15)
    except tg.TgError:
        pass
    return tgvideo.pick_quality((r.get("video") or {}).get("qualities"))


def _store_alt(pid, month, code, msg_id, alt):
    with _lock:
        db = load()
        v = _video_of(_proj(db, pid), month, code)
        if v and v.get("cur") and v["cur"].get("msg") == msg_id:
            v["cur"]["alt"] = alt
            save(db)
            return True
    return False


def video_alt_later(pid, month, code, f, delays=(20, 90, 300, 900), on_fail=None):
    """Background: try a few times over ~20 minutes to find a lighter quality for a big video."""
    def run():
        for d in delays:
            time.sleep(d)
            v = _video_of(_proj(load(), pid), month, code)
            if not v or (v.get("cur") or {}).get("msg") != f["msg"]:
                return                                   # replaced or unlinked meanwhile
            if v["cur"].get("alt"):
                return
            if _local_ok(v["cur"]):
                return                                   # the editor uploaded it meanwhile
            alt = video_fetch_alt(load()["settings"], f)
            if alt and _store_alt(pid, month, code, f["msg"], alt):
                video_fetch_local(pid, month, code, {**f, "alt": alt})
                return
        if on_fail:
            on_fail()
    threading.Thread(target=run, daemon=True, name="video-alt").start()


def _projects_in_chat(db, chat_id, thread):
    linked = [p for p in db["projects"] if str((p.get("telegram") or {}).get("chat_id")) == str(chat_id)]
    exact = [p for p in linked if p["telegram"].get("thread_id") == thread]
    return exact or [p for p in linked if not p["telegram"].get("thread_id")]


def _projects_for_video(db, chat_id, thread):
    """(projects, in_edit_topic). A project with an «edit files» topic only listens there; the others keep listening
    in their own group/topic as before."""
    linked = [p for p in db["projects"] if str((p.get("telegram") or {}).get("chat_id")) == str(chat_id)]
    et = [p for p in linked if thread and p["telegram"].get("edit_thread") == thread]
    if et:
        return et, True
    return [p for p in _projects_in_chat(db, chat_id, thread) if not p["telegram"].get("edit_thread")], False


def _video_sender(db, cfg, chat_id, user):
    """Only the team (or a group admin / the manager) can hand a video to Ritm — a client's clip is just a message."""
    uid = str((user or {}).get("id") or "")
    if not uid:
        return None
    for mem in db["settings"].get("team") or []:
        if str(mem.get("chat_id") or "") == uid:
            return mem["name"]
    if str(((db["settings"].get("notify") or {}).get("bot") or {}).get("chat_id") or "") == uid:
        return "مدیر"
    if tg.is_admin(cfg, chat_id, user.get("id")):
        return tg.user_name(user)
    return None


def _video_candidates(db, p):
    """Contents that can still take a video: not published yet and not already approved, nearest first."""
    today = fmt(agenda.today() - timedelta(days=2))
    out = []
    for m in p["months"]:
        if m["summary"]["last_publish"]["date"] < today:
            continue
        vids = m.get("videos") or {}
        for e in agenda.month_events(db, p, m):
            if e["kind"] != "publish" or e["done"] or e["date"] < today:
                continue
            v = vids.get(e["code"]) or {}
            if v.get("state") == "approved":
                continue
            out.append({"pid": p["id"], "project": p["name"], "month": m["month"], "code": e["code"], "n": engine.cnum(e["code"]),
                        "title": e.get("ctitle") or "", "date": e["date"], "type": "اسلاید" if e["ctype"] == "اسلاید" else "ریل",
                        "v": v.get("v", 0)})
    out.sort(key=lambda c: (c["date"], c["code"]))
    return out


def _cand_label(c, many=False, months=False):
    t = f"{c['code']} · {c.get('type') or 'ریل'}" + (f" · {c['title'][:24]}" if c.get("title") else "")
    if c.get("v"):
        t += " " + T("lbl.version_next", ver=c["v"] + 1)
    if many:
        t = f"{c['project'][:14]} · " + t
    return t.translate(FA)


def _cands_for(db, cands, user):
    """The sender's own edits first (by role and this month's crew), then the rest — each group nearest first."""
    uid = str((user or {}).get("id") or "")
    mem = next((x for x in db["settings"].get("team") or [] if str(x.get("chat_id") or "") == uid), None)
    if not mem:
        return cands
    def mine(c):
        p = _proj(db, c["pid"])
        m = next((x for x in p["months"] if x["month"] == c["month"]), None)
        e = _event_of(db, p, m, f"edit.{c['n']}") if m else None
        return bool(e and _mine(mem, e))
    flags = [mine(c) for c in cands]
    return [c for c, f in zip(cands, flags) if f] + [c for c, f in zip(cands, flags) if not f]


def _caption_pick(caption, cands):
    nums = [int(x) for x in re.findall(r"\d{1,4}", (caption or "").translate(_LATIN))]
    for n in nums:
        hit = [c for c in cands if c["n"] == n or (n > 99 and int(c["code"]) == n)]
        if len({(c["pid"], c["month"], c["code"]) for c in hit}) == 1:
            return hit[0]
    return None


def _video_where(db, chat_id, msg_id):
    """(project, month, code, is_current) of a Telegram message that was registered as a video."""
    def hit(f):
        return str(f.get("chat")) == str(chat_id) and msg_id in (f.get("msg"), f.get("orig"), (f.get("card") or {}).get("msg"))
    for p in db["projects"]:
        for m in p["months"]:
            for code, v in (m.get("videos") or {}).items():
                if hit(v.get("cur") or {}):
                    return p, m, code, True
                if any(hit(h) for h in v.get("hist") or []):
                    return p, m, code, False
    return None


def _video_open_req(v):
    return next((r for r in reversed(v.get("reqs") or []) if not r.get("done")), None)


def video_register(pid, month, code, f, who):
    """A new version of one content's video. The edit and the «send file» task are done by this very act."""
    with _lock:
        db = load()
        p = _proj(db, pid)
        m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
        if not m:
            return None
        v = m.setdefault("videos", {}).setdefault(code, {})
        cur = v.get("cur") or {}
        if str(cur.get("chat")) == str(f["chat"]) and cur.get("msg") == f["msg"]:
            return p, m, v
        if cur:
            v.setdefault("hist", []).append({**cur, "v": v.get("v", 1), "state": v.get("state"), "ok": v.get("ok")})
            v["hist"] = v["hist"][-8:]
        v["v"] = v.get("v", 0) + 1
        v["cur"], v["state"] = f, "sent"
        v.pop("ok", None)
        for r in (v.get("reqs") or []) + (v.get("tnotes") or []):
            if not r.get("done"):
                r.update(done=True, fixed_v=v["v"])
        i = engine.cnum(code)
        _set_done(m, [k for k in (f"edit.{i}", f"send.{i}") if k not in (m.get("done") or {})], True, who)
        save(db)
        return p, m, v


def video_unlink(chat_id, msg_id):
    """«wrong content»: take this message back off the content it was attached to (the previous version returns)."""
    with _lock:
        db = load()
        w = _video_where(db, chat_id, msg_id)
        if not w or not w[3]:
            return None
        p, m, code, _ = w
        v = m["videos"][code]
        if v.get("hist"):
            h = v["hist"].pop()
            v["v"], v["state"] = h.pop("v", 1), h.pop("state", "sent") or "sent"
            ok = h.pop("ok", None)
            v["cur"] = h
            if ok:
                v["ok"] = ok
            else:
                v.pop("ok", None)
        else:
            m["videos"].pop(code, None)
        save(db)
        return p["id"], m["month"], code


def _video_warn(settings, f):
    w = []
    if f["mime"] not in VIDEO_SAFE or f["name"].lower().endswith((".mov", ".mkv")):
        w.append(T("vid.w_mp4"))
    if not tgvideo.playable(settings, f["size"], f.get("alt")):
        if f.get("as") == "file":
            w.append(T("vid.w_file"))
        elif not _mgr_chat(settings):          # nobody to ask Telegram again later → say it now, in the same message
            w.append(T("vid.w_big"))
    return w


BIG_AS_FILE = ("⚠️ این ویدیو به‌صورت «فایل» فرستاده شده و بیشتر از ۲۰ مگابایته، پس در ریتم پخش نمی‌شه. "
               "لطفاً همین رو دوباره به‌صورت «ویدیو» بفرستین (نه فایل)؛ تلگرام خودش یک نسخه سبک‌تر می‌سازد و همون در ریتم پخش می‌شه.")
BIG_NO_ALT = ("⚠️ این ویدیو بیشتر از ۲۰ مگابایته و تلگرام نسخه سبک‌تری از اون نساخت، پس در ریتم پخش نمی‌شه. "
              "لطفاً خروجی سبک‌تر بفرستین (مثلاً 720p یا بیت‌ریت کمتر، زیر ۲۰ مگ).")


# ---- edits live on the server until the client approves them; then only the Telegram message remains
def _vpath(name):
    return os.path.join(VIDEOS, os.path.basename(name or "x"))


def _local_ok(f):
    return bool(f and f.get("local") and os.path.isfile(_vpath(f["local"])))


def tg_msg_link(f):
    """t.me link of the video's message (supergroups only; the viewer must be a member of the group)."""
    chat, msg = str((f or {}).get("chat") or ""), (f or {}).get("msg")
    if not chat.startswith("-100") or not msg:
        return ""
    return f"https://t.me/c/{chat[4:]}/{msg}"


def _set_local(pid, month, code, msg_id, name, size):
    """Attach a file in VIDEOS to the content's current version. False (and the file is removed) if it no longer fits."""
    with _lock:
        db = load()
        v = _video_of(_proj(db, pid), month, code)
        if v and v.get("cur") and v["cur"].get("msg") == msg_id and v.get("state") != "approved":
            old = v["cur"].get("local")
            v["cur"].update(local=os.path.basename(name), lsize=int(size), lat=datetime.now().isoformat(timespec="seconds"))
            save(db)
            if old and old != os.path.basename(name):
                try:
                    os.remove(_vpath(old))
                except OSError:
                    pass
            return True
    try:
        os.remove(_vpath(name))
    except OSError:
        pass
    return False


_FETCHING = set()
_fetch_lock = threading.Lock()


def video_fetch_local(pid, month, code, f):
    """Copy the edit from Telegram to the server, by itself — nobody uploads anything. Up to 20 MB through the bot;
    bigger ones in full quality through the bot's MTProto login (settings → ویدیو), else Telegram's lighter copy."""
    with _fetch_lock:
        k = f"{pid}|{month}|{code}|{f.get('msg')}"
        if k in _FETCHING:
            return False
        _FETCHING.add(k)
    try:
        return _video_fetch(pid, month, code, f)
    finally:
        with _fetch_lock:
            _FETCHING.discard(k)


def _video_fetch(pid, month, code, f):
    settings = load()["settings"]
    size = int(f.get("size") or 0)
    mt = False
    if 0 < size <= tgvideo.BOTAPI_MAX:
        fid = f["fid"]
    elif size > 0 and f.get("chat") and f.get("msg") and tgvideo.mt_ready(settings):
        fid, mt = None, True
    elif (f.get("alt") or {}).get("fid"):
        fid, size = f["alt"]["fid"], int(f["alt"]["size"])
    else:
        return False
    os.makedirs(VIDEOS, exist_ok=True)
    try:
        if shutil.disk_usage(VIDEOS).free < size + 300 * 1024 ** 2:   # never fill the disk: 300 MB stays free
            print("video copy: not enough disk space")
            return False
    except OSError:
        pass
    name = f"{pid}-{month}-{code}-{f.get('msg')}.mp4"
    tmp = _vpath(name) + ".part"
    try:
        with open(tmp, "wb") as out:
            if mt:
                try:
                    chunks = tgvideo._mt_chunks(tgvideo.mt_config(settings), f["chat"], f["msg"], 0, size - 1)
                except tgvideo.VideoError:
                    if not (f.get("alt") or {}).get("fid"):
                        raise
                    mt, fid, size = False, f["alt"]["fid"], int(f["alt"]["size"])
            if not mt:
                chunks = tgvideo._bot_chunks(tg.config(settings), fid, 0, size - 1)
            for b in chunks:
                out.write(b)
        if os.path.getsize(tmp) < size:
            raise tgvideo.VideoError("ناقص رسید")
        os.replace(tmp, _vpath(name))
    except (tgvideo.VideoError, OSError) as e:
        print("video copy:", e)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
    return _set_local(pid, month, code, f.get("msg"), name, size)


def video_fetch_local_bg(pid, month, code, f):
    threading.Thread(target=video_fetch_local, args=(pid, month, code, f), daemon=True, name="video-copy").start()


_BACKFILL = {"at": 0.0}


def video_backfill(force=False):
    """Every waiting edit that has no server copy yet gets one (e.g. right after big videos were switched on,
    or after a copy failed). One at a time, in the background; approved ones are left alone."""
    if not force and time.time() - _BACKFILL["at"] < 1800:
        return
    _BACKFILL["at"] = time.time()
    db = load()
    todo = []
    for p in db["projects"]:
        for m in p["months"]:
            for code, v in (m.get("videos") or {}).items():
                cur = v.get("cur") or {}
                if cur.get("msg") and v.get("state") != "approved" and not _local_ok(cur) \
                        and (tgvideo.mt_ready(db["settings"]) or int(cur.get("size") or 0) <= tgvideo.BOTAPI_MAX
                             or (cur.get("alt") or {}).get("fid")):
                    todo.append((p["id"], m["month"], code, cur))
    if todo:
        threading.Thread(target=lambda: [video_fetch_local(*x) for x in todo[:30]], daemon=True, name="video-backfill").start()


def video_cleanup():
    """Approved → the server copy goes (the Telegram message stays). Replaced versions and strays go too."""
    keep, dropped = set(), 0
    with _lock:
        db = load()
        for p in db["projects"]:
            for m in p["months"]:
                for v in (m.get("videos") or {}).values():
                    cur = v.get("cur") or {}
                    for h in v.get("hist") or []:
                        if h.get("local"):
                            h.pop("local", None)
                            dropped += 1
                    if cur.get("local"):
                        if v.get("state") == "approved":
                            cur.pop("local", None)
                            cur["dropped_at"] = datetime.now().isoformat(timespec="seconds")
                            dropped += 1
                        else:
                            keep.add(cur["local"])
        if dropped:
            save(db)
    removed = 0
    if os.path.isdir(VIDEOS):
        for n in os.listdir(VIDEOS):
            full = os.path.join(VIDEOS, n)
            if n in keep:
                continue
            if n.endswith(".part") and time.time() - os.path.getmtime(full) < 2 * 86400:
                continue                                      # an upload or copy still in progress
            try:
                os.remove(full)
                removed += 1
            except OSError:
                pass
    return removed


def video_cleanup_bg():
    threading.Thread(target=lambda: video_cleanup(), daemon=True, name="video-clean").start()


# ---- big edits: one button under the video → a tiny page where the editor drops the same file
UPLOAD_MAX = 1536 * 1024 * 1024
CHUNK_MAX = 8 * 1024 * 1024


def upload_link(pid, month, code, f):
    pub = SERVER_URL if SERVER else remote.public_url()
    if not pub.startswith("https://"):
        return ""
    key = uuid.uuid4().hex[:10] + uuid.uuid4().hex[:14]
    with _tg_lock:
        ups = {k: u for k, u in (INBOX_STATE.get("uploads") or {}).items() if u.get("exp", 0) > time.time()}
        ups[key] = {"pid": pid, "month": month, "code": code, "msg": f.get("msg"), "exp": time.time() + 7 * 86400}
        INBOX_STATE["uploads"] = ups
        _save_tg_state()
    return f"{pub}/up/{key}"


def _upload(key):
    u = (INBOX_STATE.get("uploads") or {}).get(key)
    if not u or u.get("exp", 0) < time.time() or not re.fullmatch(r"[0-9a-f]{24}", key):
        abort(404)
    return u


def _upload_state(u):
    db = load()
    p = _proj(db, u["pid"])
    v = _video_of(p, u["month"], u["code"])
    if u.get("kind") == "new":                    # uploaded in Ritm first; the bot then posts it in the group
        return p, v, u.get("st") or "wait"
    cur = (v or {}).get("cur") or {}
    if not v or cur.get("msg") != u["msg"]:
        return p, v, "replaced"
    if v.get("state") == "approved":
        return p, v, "approved"
    if _local_ok(cur):
        return p, v, "done"
    return p, v, "wait"


@app.get("/up/<key>")
def upload_page(key):
    if not (INBOX_STATE.get("uploads") or {}).get(key):
        return _notice("این لینک گذاشتن فایل دیگه معتبر نیست.<br>اگه هنوز لازمه، ویدیو رو دوباره در گروه بفرستین تا دکمه تازه بیاد.")
    r = send_from_directory(app.static_folder, "up.html")
    r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/api/up/<key>")
def upload_info(key):
    u = _upload(key)
    p, v, st = _upload_state(u)
    m = next((x for x in (p or {"months": []})["months"] if x["month"] == u["month"]), None)
    part = _vpath(f"up-{key}.part")
    return jsonify({"project": (p or {}).get("name", ""), "code": engine.clabel(u["code"]), "v": (v or {}).get("v", 1),
                    "title": ((m or {}).get("titles") or {}).get(u["code"], ""), "state": st,
                    "have": os.path.getsize(part) if os.path.exists(part) else 0, "chunk": 1 * 1024 * 1024,
                    "max": UPLOAD_MAX, "tg": tg_msg_link((v or {}).get("cur")) if u.get("kind") != "new" else
                    tg_msg_link({"chat": u.get("chat"), "msg": u.get("msg")}),
                    "kind": u.get("kind") or "", "err": u.get("err") or "", "pct": u.get("pct") or 0, "arch_err": u.get("arch_err") or ""})


@app.post("/api/up/<key>/cancel")
def upload_cancel(key):
    u = _upload(key)
    with _tg_lock:
        u["cancel"] = True
        _save_tg_state()
    try:
        os.remove(_vpath(f"up-{key}.part"))
    except OSError:
        pass
    return jsonify({"ok": True})


@app.put("/api/up/<key>/chunk")
def upload_chunk(key):
    u = _upload(key)
    if _upload_state(u)[2] != "wait":
        return jsonify({"error": "دیگه لازم نیست ✓"}), 409
    off = to_int(request.args.get("offset"), -1)
    data = request.get_data(cache=False)
    if len(data) > CHUNK_MAX:
        raise PlanError("تکه بزرگ‌تر از حده.")
    os.makedirs(VIDEOS, exist_ok=True)
    part = _vpath(f"up-{key}.part")
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if off != have:
        return jsonify({"have": have}), 409                   # resume from where the server really is
    if have + len(data) > UPLOAD_MAX:
        raise PlanError("فایل بزرگ‌تر از ۱.۵ گیگابایته.")
    with open(part, "ab") as f:
        f.write(data)
    return jsonify({"have": have + len(data)})


def _looks_like_video(path):
    with open(path, "rb") as f:
        head = f.read(16)
    return head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free") or head[:4] == b"\x1a\x45\xdf\xa3"


@app.post("/api/up/<key>/done")
def upload_done(key):
    u = _upload(key)
    if u.get("kind") == "new":
        return _vup_done(key, u)
    part = _vpath(f"up-{key}.part")
    if not os.path.exists(part) or os.path.getsize(part) < 1024:
        raise PlanError("فایلی نرسید؛ دوباره انتخاب کنین.")
    if not _looks_like_video(part):
        os.remove(part)
        raise PlanError("این فایل ویدیو نیست (MP4 یا MOV بفرستین).")
    size = os.path.getsize(part)
    name = f"{u['pid']}-{u['month']}-{u['code']}-{u['msg']}-up.mp4"
    os.replace(part, _vpath(name))
    if not _set_local(u["pid"], u["month"], u["code"], u["msg"], name, size):
        return jsonify({"state": _upload_state(u)[2]})
    return jsonify({"state": "done", "mb": round(size / 1048576, 1)})


# ---- round 39: the editor uploads the edit in Ritm; the bot posts that very file (original quality) in the group
BOT_UP_MAX = 49 * 1024 * 1024          # Bot API sendVideo stops at 50 MB; above that the bot's own MTProto login sends it


def _prune_upload_parts():
    """Incomplete uploads abandoned mid-way (crashed browser, killed app): their .part files would sit
    on the disk forever and eventually choke new uploads. Anything untouched for 3 days goes."""
    try:
        now = time.time()
        for n in os.listdir(VIDEOS):
            if n.startswith("up-") and n.endswith(".part"):
                pp = _vpath(n)
                if now - os.path.getmtime(pp) > 3 * 86400:
                    os.remove(pp)
    except OSError:
        pass


def _vup_new(db, pid, month, code, who, mid=""):
    _prune_upload_parts()
    p = _proj(db, pid)
    m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
    if not p or not m or not any(e["kind"] == "publish" and e["code"] == code for e in agenda.month_events(db, p, m)):
        raise PlanError("این محتوا در برنامه پیدا نشد.")
    v = (m.get("videos") or {}).get(code) or {}
    st = db["settings"]
    mem = next((x for x in st.get("team") or [] if x.get("id") == mid), None)
    arch = _arch_of(mem)
    if not (p.get("telegram") or {}).get("chat_id") and not arch:
        raise PlanError("این پروژه هنوز به گروه تلگرام کارفرما وصل نیست؛ به مدیر بگو وصلش کنه." if not mid else
                        "نه گروه کارفرما وصل است نه گروه آرشیو شما؛ به مدیر بگو یکیش رو وصل کنه.")
    if not tg.config(st)["token"]:
        raise PlanError("ربات تلگرام هنوز تنظیم نشده.")
    key = uuid.uuid4().hex[:10] + uuid.uuid4().hex[:14]
    with _tg_lock:
        ups = {k: u for k, u in (INBOX_STATE.get("uploads") or {}).items() if u.get("exp", 0) > time.time()}
        ups[key] = {"kind": "new", "pid": pid, "month": month, "code": code, "by": who, "mid": mid, "st": "wait",
                    "arch": {"chat": arch["chat"], "thread": arch["thread"]} if arch else None,
                    "exp": time.time() + 2 * 86400}
        INBOX_STATE["uploads"] = ups
        _save_tg_state()
    return {"key": key, "chunk": 1 * 1024 * 1024, "max": UPLOAD_MAX, "bot_max": BOT_UP_MAX, "big_ok": tgvideo.mt_ready(st),
            "v": v.get("v", 0) + 1}


def _can_vup(mem):
    """Who uploads the final video of a content from /me: editors, and پشتیبان / مدیرپروژه."""
    return _is_sup(mem) or any("ادیتور" in r for r in (mem.get("roles") or []))


def _vup_big_text(size):
    return (f"این ویدیو {fa_digits(round(size / 1048576))} مگابایته. ربات بدون «ویدیوهای بزرگ» فقط تا ۵۰ مگ می‌فرستد؛ "
            "خروجی سبک‌تر بگیر، یا مدیر یک بار «ویدیوهای بزرگ» رو در تنظیمات ← تلگرام روشن کنه.")


def _vup_done(key, u):
    if u.get("st") != "wait":
        return jsonify({"state": u.get("st")})
    if u.get("cancel"):
        raise PlanError("لغو شد.")
    part = _vpath(f"up-{key}.part")
    if not os.path.exists(part) or os.path.getsize(part) < 1024:
        raise PlanError("فایلی نرسید؛ دوباره انتخاب کن.")
    with open(part, "rb") as fh:
        head = fh.read(16)
    if head[4:8] not in (b"ftyp", b"moov", b"mdat", b"wide", b"free"):
        os.remove(part)
        raise PlanError("این فایل MP4 یا MOV نیست؛ خروجی MP4 بگیر و دوباره بذار.")
    size = os.path.getsize(part)
    if size > BOT_UP_MAX and not tgvideo.mt_ready(load()["settings"]):
        os.remove(part)
        raise PlanError(_vup_big_text(size))
    brand = head[8:12]
    name = f"{u['pid']}-{u['month']}-{u['code']}-n{key[:10]}" + (".mov" if brand == b"qt  " else ".mp4")
    os.replace(part, _vpath(name))
    with _tg_lock:
        u.update(st="posting", file=name, size=size, pct=0)
        _save_tg_state()
    threading.Thread(target=_vup_post, args=(key,), daemon=True, name="vup").start()
    return jsonify({"state": "posting", "mb": round(size / 1048576, 1)})


def _topicish(e):
    s = str(e)
    return "تاپیک" in s or any(w in s.lower() for w in ("thread", "topic", "repl", "msgid"))


def _vup_send(cfg, st, chat, thread, default_thread, path, f, cap, kb, u):
    """sendVideo (≤ 50 MB) or the MTProto login (bigger). Tries: in reply → plain in the topic → the main topic.
    -> (message, thread used)."""
    def bot(th, rt):
        params = {"chat_id": chat, "message_thread_id": th, "caption": cap,
                  "supports_streaming": "true", "width": f["w"] or None, "height": f["h"] or None, "duration": f["dur"] or None}
        if kb is not None:
            params["reply_markup"] = json.dumps(kb, ensure_ascii=False)
        if rt:
            params["reply_parameters"] = json.dumps({"message_id": rt, "allow_sending_without_reply": True})
        with open(path, "rb") as fh:
            data = fh.read()
        return tg.call(cfg, "sendVideo", params, files={"video": (f["name"], data)}, timeout=900)

    def mt(th, rt):
        def prog(done, total):
            u["pct"] = int(done * 100 / total) if total else 0
        mid = tgvideo.mt_send_video(st, chat, path, cap, f["w"], f["h"], f["dur"], reply_to=rt or th, progress=prog)
        if kb is None:
            return {"message_id": mid}
        try:                                        # the buttons (and the Bot API's own file id) come with this edit
            return tg.call(cfg, "editMessageCaption", {"chat_id": chat, "message_id": mid, "caption": cap, "reply_markup": kb},
                           timeout=30)
        except tg.TgError as e:
            print("vup caption:", e)
            return {"message_id": mid}

    send = bot if f["size"] <= BOT_UP_MAX else mt
    tries = [(thread, f.get("rt"))] if f.get("rt") else []
    tries.append((thread, None))
    if thread != default_thread:
        tries.append((default_thread, None))
    err = None
    for th, rt in tries:
        try:
            return send(th, rt), th
        except (tg.TgError, tgvideo.VideoError) as e:
            err = e
            if not _topicish(e):
                break
    raise err


def _arch_name(p, code, ver, ext):
    """«Project - code - version»: the archive's file has no caption, so its name carries everything."""
    base = (p.get("slug") or "").strip() or re.sub(r"\s*\(.*?\)\s*", " ", p["name"]).strip()
    return re.sub(r'[<>:"/\\|?*\n\r]', "_", f"{base} - {code} - {ver}{ext}").strip()


def _arch_send(cfg, st, p, code, ver, path, f, arch, u):
    """The uploader's archive copy: the file itself (Bot API ≤ 50 MB, else the MTProto login),
    named «project - code - version», no caption, no buttons. -> (r, used), shaped like _vup_send."""
    achat, ath = arch["chat"], arch.get("thread") or None
    fname = _arch_name(p, code, ver, os.path.splitext(path)[1])
    if f["size"] <= BOT_UP_MAX:
        with open(path, "rb") as fh:
            data = fh.read()
        return tg.call(cfg, "sendDocument", {"chat_id": achat, "message_thread_id": ath},
                       files={"document": (fname, data)}, timeout=900), ath

    def prog(done, total):
        u["pct"] = int(done * 100 / total) if total else 0
    mid = tgvideo.mt_send_video(st, achat, path, "", f["w"], f["h"], f["dur"], reply_to=ath, progress=prog,
                                document=True, filename=fname)
    return {"message_id": mid}, ath


def _vup_post(key):
    u = (INBOX_STATE.get("uploads") or {}).get(key)
    if not u:
        return
    path = _vpath(u["file"])

    def fail(msg):
        with _tg_lock:
            u.update(st="error", err=msg)
            _save_tg_state()
        try:
            os.remove(path)
        except OSError:
            pass

    code = u["code"]
    try:
        db = load()
        st = db["settings"]
        cfg = tg.config(st)
        p = _proj(db, u["pid"])
        m = next((x for x in (p or {"months": []})["months"] if x["month"] == u["month"]), None)
        if not p or not m:
            return fail("این محتوا دیگه در برنامه نیست.")
        link = p.get("telegram") or {}
        chat = link.get("chat_id")
        arch = u.get("arch") or None
        if not chat and not arch:
            return fail("نه گروه کارفرما وصل است نه گروه آرشیو؛ به مدیر بگو یکیش رو وصل کنه.")
        v0 = (m.get("videos") or {}).get(code) or {}
        meta = vmeta.info(path)
        ext = os.path.splitext(path)[1]
        thread = _client_thread(p, "vid")
        now = datetime.now().isoformat(timespec="seconds")
        f = {"fid": "", "size": u["size"], "mime": "video/quicktime" if ext == ".mov" else "video/mp4", "name": f"{code}{ext}",
             "as": "video", "w": meta["w"], "h": meta["h"], "dur": meta["dur"], "thread": thread, "by": u["by"], "by_id": None,
             "at": now, "note": "", "rt": _reply_anchor(v0, chat), "via": "ritm"}
        ver = v0.get("v", 0) + 1
        cap, kb = _vcard(st, db, p, m, code, {"v": ver, "state": "sent", "cur": f}, f)
    except tgvideo.VideoError as e:
        return fail(str(e))
    except tg.TgError as e:
        return fail(f"تلگرام نپذیرفت: {e}")
    except Exception as e:  # noqa: BLE001
        print("vup:", type(e).__name__, e)
        return fail("گذاشتن در گروه نشد؛ دوباره امتحان کن.")
    if u.get("cancel"):
        return fail("لغو شد.")
    cres = ares = None
    errs = []
    if chat:
        try:
            cres, cused = _vup_send(cfg, st, chat, thread, link.get("thread_id") or None, path, f, cap, kb, u)
        except Exception as e:  # noqa: BLE001 — one target failing must not take the other with it
            print("vup client:", type(e).__name__, e)
            errs.append(f"کارفرما: {e}")
    if arch:
        try:
            ares = _arch_send(cfg, st, p, code, ver, path, f, arch, u)
        except Exception as e:  # noqa: BLE001 — one target failing must not take the other with it
            print("vup arch:", type(e).__name__, e)
            errs.append(f"آرشیو: {e}")
    if not cres and not ares:
        return fail("؛ ".join(errs) or "گذاشتن در گروه نشد؛ دوباره امتحان کن.")
    if errs:
        with _tg_lock:
            u["arch_err"] = "؛ ".join(errs)
            _save_tg_state()
    if u.get("cancel"):
        if cres:
            tg.delete_message(cfg, chat, cres["message_id"])
        if ares:
            tg.delete_message(cfg, arch["chat"], ares[0]["message_id"])
        return fail("لغو شد.")
    (r, used), here = (cres, cused) if cres else ares, chat if cres else arch["chat"]
    nv = r.get("video") or r.get("document") or {}
    cid = int(here) if re.fullmatch(r"-?\d+", str(here)) else here
    f.update(chat=cid, msg=r["message_id"], thread=used, post=True, local=u["file"], lsize=u["size"], lat=now)
    if nv.get("file_id"):
        f["fid"] = nv["file_id"]
    th = nv.get("thumbnail") or nv.get("thumb") or {}
    if th.get("file_id"):
        f["thumb"] = th["file_id"]
    if f["size"] > tgvideo.BOTAPI_MAX:
        alt = tgvideo.pick_quality(nv.get("qualities"))
        if alt:
            f["alt"] = alt
    if cres:
        f["card"] = {"msg": f["msg"], "cap": True}
    with _tg_lock:
        vids = {k: x for k, x in (INBOX_STATE.get("vids") or {}).items() if x.get("exp", 0) > time.time()}
        vids[f"{cid}:{f['msg']}"] = {**f, "pids": [u["pid"]], "exp": time.time() + 14 * 86400}
        INBOX_STATE["vids"] = vids
        _save_tg_state()
    rr = video_register(u["pid"], u["month"], code, f, u["by"])
    if not rr:
        if cres:
            tg.delete_message(cfg, cid, f["msg"])
        if ares:
            tg.delete_message(cfg, arch["chat"], ares[0]["message_id"])
        return fail("این محتوا دیگه در برنامه نیست.")
    p, m, v = rr
    db = load()
    cm = _content_meta(db, p, m, code)
    name = f"«{cm['title']}»" if cm["title"] else " ".join(x for x in (cm["type"], cm["when"]) if x)
    push_client(p, "vid", T("push.vid_next_t" if v.get("v", 1) > 1 else "push.vid_t"),
                T("push.vid_b", label=name).translate(FA), tag=f"vid{code}", open_=f"{m['month']}:{code}")
    try:
        if cres:
            video_card_refresh(p["id"], m["month"], code, cur=False, old=True)
    except Exception as e:  # noqa: BLE001 — the post is already there; an old card not updating is not a failure
        print("vup cards:", e)
    with _tg_lock:
        u.update(st="done", chat=cid, msg=f["msg"], v=v.get("v", 1))
        _save_tg_state()


def _month_live(m, evs, ts):
    """Same «not over» as the client's page: last publish ahead, or a session still to come."""
    s = m.get("summary") or {}
    last_pub = (s.get("last_publish") or {}).get("date") or ""
    if not last_pub:
        pubs = [e["date"] for e in evs if e["kind"] == "publish"]
        last_pub = max(pubs) if pubs else ""
    if last_pub >= ts:
        return True
    return any(e["date"] >= ts for e in evs if e["kind"] in ("recording", "report", "meeting"))


def _vups_payload(db, mem):
    """«آپلود ادیت»: my projects (tasks in the live window) → live months → all publish contents."""
    today = agenda.today()
    ts = fmt(today)
    since = _mem_since(db, mem, ts)
    win_lo, win_hi = fmt(today - timedelta(days=40)), fmt(today + timedelta(days=40))
    pids = set()
    for e in agenda.all_events(db):
        if e["pid"] == agenda.IN_PID or not _mine(mem, e):
            continue
        if win_lo <= e["date"] <= win_hi or (not e["done"] and since <= e["date"] < ts):
            pids.add(e["pid"])
    out = []
    for pid in pids:
        p = _proj(db, pid)
        if not p:
            continue
        months = []
        for m in p.get("months") or []:
            evs = agenda.month_events(db, p, m)
            if not _month_live(m, evs, ts):
                continue
            pubs = sorted((e for e in evs if e["kind"] == "publish" and e.get("code")), key=lambda e: e["date"])
            if not pubs:
                continue
            vids = m.get("videos") or {}
            months.append({"month": m["month"], "label": f"ماه {int(m['month'])}",
                           "contents": [{"code": e["code"], "clabel": engine.clabel(e["code"]), "title": e.get("ctitle") or "",
                                         "type": "اسلاید" if e["ctype"] == "اسلاید" else "ریل",
                                         "date": e["date"], "wd": engine.wd(parse_jdate(e["date"])),
                                         "nice": agenda.nice(parse_jdate(e["date"])),
                                         "video": {"state": (vids.get(e["code"]) or {}).get("state") or "",
                                                   "v": (vids.get(e["code"]) or {}).get("v", 0)}} for e in pubs]})
        if months:
            out.append({"pid": pid, "name": p["name"], "group": p.get("group") or "",
                        "chat": bool((p.get("telegram") or {}).get("chat_id")), "months": months})
    return {"projects": sorted(out, key=lambda g: g["name"]), "arch": bool(_arch_of(mem))}


@app.get("/api/me/<token>/vups")
def member_vups(token):
    db, mem = _me_auth(token)
    if not _can_vup(mem):
        raise PlanError("گذاشتن ویدیوی نهایی با ادیتوره.")
    return jsonify(_vups_payload(db, mem))


@app.post("/api/me/<token>/vup")
def member_vup(token):
    db, mem = _me_auth(token)
    if not _can_vup(mem):
        raise PlanError("گذاشتن ویدیوی نهایی با ادیتوره.")
    b = request.get_json(force=True)
    return jsonify(_vup_new(db, str(b.get("pid") or ""), str(b.get("month") or ""), str(b.get("code") or ""), mem["name"], mem["id"]))


@app.post("/api/projects/<pid>/months/<month>/vup")
def manager_vup(pid, month):
    db = load()
    b = request.get_json(force=True)
    return jsonify(_vup_new(db, pid, month, str(b.get("code") or ""), "مدیر"))


# ================= the client's group shows only what the client needs; the team's side lives in private and in Ritm
def _team_user(db, user):
    """Anyone on the team — the members and the manager. In a client's group their taps and replies are not the client's."""
    return bool(user and user.get("id") and (_member_by_chat(db, user.get("id")) or _is_mgr_user(db, user)))


def _react(cfg, chat_id, msg_id, emoji="🙏"):
    """A quiet «got it» on the person's own message instead of one more message. False if the group doesn't allow it."""
    if not msg_id:
        return False
    try:
        tg.call(cfg, "setMessageReaction", {"chat_id": chat_id, "message_id": msg_id,
                                            "reaction": [{"type": "emoji", "emoji": emoji}]}, timeout=10)
        return True
    except tg.TgError as e:
        print("reaction:", e)
        return False


def _ephemeral(cfg, chat_id, *msg_ids, after=180):
    """Setup chatter in a group (link, topic, test) cleans itself up after a while."""
    ids = [i for i in msg_ids if i]
    if not ids or not chat_id:
        return
    def gone():
        for i in ids:
            tg.delete_message(cfg, chat_id, i)
    t = threading.Timer(after, gone)
    t.daemon = True
    t.start()


def _remember_vreply(chat_id, msg_id, pid, month, code):
    """A message the editor may answer with the next version: that version then belongs to this content."""
    if not chat_id or not msg_id:
        return
    with _tg_lock:
        vr = INBOX_STATE.setdefault("vreply", {})
        vr[f"{chat_id}:{msg_id}"] = {"pid": pid, "month": month, "code": code}
        if len(vr) > 400:
            INBOX_STATE["vreply"] = dict(list(vr.items())[-300:])
        _save_tg_state()


def _reply_anchor(v, chat_id):
    """Where the next version sits in the client's group: under the client's own words, else under the last post."""
    r = _video_open_req(v) or {}
    t = r.get("tg") or {}
    if t.get("msg") and str(t.get("chat")) == str(chat_id):
        return t["msg"]
    cur = v.get("cur") or {}
    if cur.get("msg") and str(cur.get("chat")) == str(chat_id):
        return cur["msg"]
    return None


def _video_place(cfg, c, f, who, src, ask=None, tok=None):
    """The content's code was picked. The client gets one clean post of the video in their group — a short caption and
    «تأیید / اصلاحیه», nothing else. Everything for the team (receipt, warnings, the upload button) goes to the editor
    in private. src: where the editor sent it {kind: dm|group, chat, msg, thread}; ask: the «which content?» message."""
    db = load()
    st = db["settings"]
    p0 = _proj(db, c["pid"])
    m0 = next((x for x in (p0 or {"months": []})["months"] if x["month"] == c["month"]), None)
    if not m0:
        return
    link = p0.get("telegram") or {}
    gchat, gthread = link.get("chat_id"), _client_thread(p0, "vid")
    same_group = src["kind"] == "group" and str(src["chat"]) == str(gchat)
    big = not tgvideo.playable(st, f["size"], f.get("alt"))
    if big and not f.get("up"):
        f["up"] = upload_link(c["pid"], c["month"], c["code"], f)
    repick = bool(f.get("post"))           # another content for a post that is already there: same post, new caption
    posted, card_needed = repick, False
    if not repick and gchat:
        v0 = (m0.get("videos") or {}).get(c["code"]) or {}
        if not (same_group and f.get("rt")):
            f["rt"] = _reply_anchor(v0, gchat)
        cap, kb = _vcard(st, db, p0, m0, c["code"], {"v": c["v"] + 1, "state": "sent", "cur": f}, f)
        nf = None
        if not same_group:
            nf = _video_repost(cfg, gchat, gthread, f, cap, kb, delete=False)
        elif tg.can_delete(cfg, gchat):
            nf = _video_repost(cfg, gchat, gthread, f, cap, kb, delete=True)
        else:
            _clean_hint(st)
        if nf:
            f, posted = nf, True
            if f.get("up"):
                _upload_retarget(f["up"], f["msg"])
        elif same_group:
            card_needed = True
    if posted:
        f["card"] = {"msg": f["msg"], "cap": True}
    with _tg_lock:
        if posted:
            vids = INBOX_STATE.setdefault("vids", {})
            key = f"{f['chat']}:{f.get('orig') or f['msg']}"
            vids[key] = {**f, "pids": [c["pid"]], "exp": time.time() + 14 * 86400}
        q = (INBOX_STATE.get("vq") or {}).get(tok) if tok else None
        if q is not None:
            q.update(done=[c["pid"], c["month"], c["code"]], posted=f)
        _save_tg_state()
    r = video_register(c["pid"], c["month"], c["code"], f, who)
    if not r:
        return
    p, m, v = r
    db = load()
    if not repick:
        cm = _content_meta(db, p, m, c["code"])
        name = f"«{cm['title']}»" if cm["title"] else " ".join(x for x in (cm["type"], cm["when"]) if x)
        push_client(p, "vid", T("push.vid_next_t" if v.get("v", 1) > 1 else "push.vid_t"),
                    T("push.vid_b", label=name).translate(FA), tag=f"vid{c['code']}", open_=f"{m['month']}:{c['code']}")
    if posted:
        video_card_refresh(p["id"], m["month"], c["code"], cur=repick, old=True)
    elif card_needed:                     # the bot may not delete here: the client's buttons ride on a card under it
        text, kb = _vcard(st, db, p, m, c["code"], v, v["cur"])
        try:
            if ask and ask.get("where") == "group":
                tg.call(cfg, "editMessageText", {"chat_id": ask["chat"], "message_id": ask["msg"], "text": text, "reply_markup": kb}, timeout=15)
                card = ask["msg"]
            else:
                card = tg.send_text(cfg, gchat, src.get("thread"), text, kb, reply_to=src["msg"]).get("message_id")
            _video_set_card(p["id"], m["month"], c["code"], f["msg"], card)
        except tg.TgError as e:
            print("video card:", e)
        video_card_refresh(p["id"], m["month"], c["code"], cur=False, old=True)
    if ask and ask.get("where") == "group" and posted:
        tg.delete_message(cfg, ask["chat"], ask["msg"])
    _video_receipt(cfg, st, p, m, c, v, f, link, posted or card_needed, ask, tok)
    label = T("lbl.content", code=engine.clabel(c["code"]), title=c["title"])
    if not big:
        video_fetch_local_bg(c["pid"], c["month"], c["code"], f)
    elif f.get("up"):
        if _mgr_chat(st) and f.get("as") != "file":   # Telegram's lighter copy may still turn up first
            video_alt_later(c["pid"], c["month"], c["code"], f)
    else:
        def failed(tell=True):
            if tell and f.get("by_id"):
                try:
                    tg.send_text(cfg, f["by_id"], None, f"{label} · {p['name']}\n{T('vid.w_big')}".translate(FA))
                except tg.TgError as e:
                    print("video big:", e)
            NOTIFIER.deliver(load()["settings"], T("mgr.vbig_title"), T("mgr.vbig", project=p["name"], label=label), NOTIFIER.url(""))
        if f.get("as") == "file":
            NOTIFIER.deliver(st, T("mgr.vfile_title"), T("mgr.vfile", project=p["name"], label=label), NOTIFIER.url(""))
        elif _mgr_chat(st):
            video_alt_later(c["pid"], c["month"], c["code"], f, on_fail=failed)
        else:
            failed()


def _video_receipt(cfg, st, p, m, c, v, f, link, in_group, ask, tok):
    """The editor's private receipt: where it went, and anything only the team needs to do about it."""
    label = T("lbl.content", code=engine.clabel(c["code"]), title=c["title"])
    if in_group:
        where = T("vid.r_group", chat=link.get("chat_title") or p["name"])
    elif link.get("chat_id"):
        where = T("vid.r_nogroup")
    else:
        where = T("vid.r_page")
    lines = [T("vid.r_head", label=label, project=p["name"]) + (T("vid.r_ver", ver=v["v"]) if v.get("v", 1) > 1 else ""), where]
    rows = []
    if f.get("up") and not _local_ok(f):
        lines.append("\n" + T("vid.r_upload"))
        rows.append([{"text": T("btn.v_upload"), "url": f["up"]}])
    if tok:
        rows.append([{"text": T("btn.v_wrong"), "callback_data": f"vq|{tok}|r"}])
    text = "\n".join(lines).translate(FA)
    warn = [] if f.get("up") else _video_warn(st, f)
    text = "\n\n".join([text] + warn) if warn else text          # «MP4» in the warnings keeps its Latin digit
    kb = {"inline_keyboard": rows}
    try:
        if ask and ask.get("where") == "dm":
            tg.call(cfg, "editMessageText", {"chat_id": ask["chat"], "message_id": ask["msg"], "text": text, "reply_markup": kb}, timeout=15)
            _remember_vreply(ask["chat"], ask["msg"], p["id"], m["month"], c["code"])
        elif f.get("by_id") and (warn or rows):    # asked in the group (the editor never opened the bot): try private
            r = tg.send_text(cfg, f["by_id"], None, text, kb if rows else None)
            _remember_vreply(f["by_id"], r.get("message_id"), p["id"], m["month"], c["code"])
    except tg.TgError as e:
        print("video receipt:", e)


# ---- the clean post: the bot's own copy of the edit, its caption, and the client's buttons under it
def _content_meta(db, p, m, code):
    e = next((x for x in agenda.month_events(db, p, m) if x["kind"] == "publish" and x["code"] == code), None) or {}
    when = ""
    try:
        if e.get("date"):
            d = engine.parse_jdate(e["date"])
            when = f"{engine.wd(d)} {agenda.nice(d)}"
    except Exception:  # noqa: BLE001
        when = ""
    return {"title": e.get("ctitle") or (m.get("titles") or {}).get(code, ""),
            "type": "اسلاید" if e.get("ctype") == "اسلاید" else "ریل", "when": when}


def _vcard(settings, db, p, m, code, v, f):
    """(caption, keyboard) of the client's post: what this is, where it stands, and the one thing they can do now.
    Nothing for the team here — no editor, no file sizes, no «wrong code»."""
    cm = _content_meta(db, p, m, code)
    cur = v.get("cur") is f or (v.get("cur") or {}).get("msg") == f.get("msg")
    ver = v.get("v", 1) if cur else f.get("v", 1)
    chat = f.get("chat") or (p.get("telegram") or {}).get("chat_id")
    many = sum(1 for x in db["projects"] if str((x.get("telegram") or {}).get("chat_id")) == str(chat)) > 1
    plain = " ".join(x for x in (cm["type"] or "ویدیو", cm["when"]) if x)
    head = T("vid.head_title", title=cm["title"]) if cm["title"] else T("vid.head_code", label=plain)
    sub = [re.sub(r"\s*\(.*?\)\s*", " ", p["name"]).strip() if many else ""]
    if cm["title"]:
        sub += [cm["type"], T("vid.when", date=cm["when"]) if cm["when"] else ""]
    subline = " · ".join(x for x in sub if x)
    lines = [head] + ([subline] if subline else []) + [""]
    key = f"{p['id']}|{m['month']}|{code}|{ver}"
    rows = []
    if not cur:
        lines.append(T("vid.older"))
    else:
        stt = v.get("state") or "sent"
        if stt == "approved":
            lines.append(T("vid.approved", who=(v.get("ok") or {}).get("by") or "کارفرما"))
            rows.append([(T("btn.v_after_ok"), f"vk|fx|{key}")])
        elif stt == "changes":
            r = _video_open_req(v) or {}
            lines.append(T("vid.changes", who=r.get("by") or "شما"))
            if r:
                at = f"⏱ {_tclock(r['t'])} — " if r.get("t") is not None else ""
                lines.append(at + _voice_label((r.get("note") or "")[:300], r.get("voice")))
            lines.append(T("vid.changes_end"))
            rows.append([(T("btn.v_more"), f"vk|fx|{key}")])
        else:
            lines.append(T("vid.next") if ver > 1 else T("vid.first"))
            rows.append([(T("btn.v_ok"), f"vk|ok|{key}"), (T("btn.v_fix"), f"vk|fx|{key}")])
    text = "\n".join(lines).translate(FA)[:1020]
    return text, (tg.buttons(rows) if rows else {"inline_keyboard": []})


def _video_repost(cfg, chat_id, thread, f, caption, kb, delete=True):
    """Post the same file as the bot (no upload: Telegram reuses it). delete: the editor's message in the same group
    goes — and only if that works does the post replace it (never two copies, never none)."""
    doc = f.get("as") == "file"
    params = {"chat_id": chat_id, "message_thread_id": thread, ("document" if doc else "video"): f["fid"],
              "caption": caption, "reply_markup": kb}
    if not doc:
        params.update(supports_streaming=True, duration=f.get("dur") or None, width=f.get("w") or None, height=f.get("h") or None)
    if f.get("rt"):
        params["reply_parameters"] = {"message_id": f["rt"], "allow_sending_without_reply": True}
    try:
        r = tg.call(cfg, "sendDocument" if doc else "sendVideo", params, timeout=40)
    except tg.TgError as e:
        print("video repost:", e)
        return None
    if delete and not tg.delete_message(cfg, f["chat"], f["msg"]):
        tg.delete_message(cfg, chat_id, r["message_id"])
        tg._CAN_DELETE.pop(str(chat_id), None)
        return None
    nv = r.get("document" if doc else "video") or {}
    cid = int(chat_id) if re.fullmatch(r"-?\d+", str(chat_id)) else chat_id      # same shape as a chat id from Telegram
    nf = {**f, "chat": cid, "thread": thread, "msg": r["message_id"], "post": True}
    if delete:
        nf["orig"] = f["msg"]
    else:
        nf.pop("orig", None)
        nf["src"] = {"chat": f["chat"], "msg": f["msg"]}
    if nv.get("file_id"):
        nf["fid"] = nv["file_id"]
    th = nv.get("thumbnail") or nv.get("thumb") or {}
    if th.get("file_id"):
        nf["thumb"] = th["file_id"]
    if int(nf.get("size") or 0) > tgvideo.BOTAPI_MAX and not nf.get("alt"):
        alt = tgvideo.pick_quality(nv.get("qualities"))
        if alt:
            nf["alt"] = alt
    return nf


def _upload_retarget(url, msg_id):
    key = str(url).rsplit("/", 1)[-1]
    with _tg_lock:
        u = (INBOX_STATE.get("uploads") or {}).get(key)
        if u:
            u["msg"] = msg_id
            _save_tg_state()


def _video_set_card(pid, month, code, msg_id, card_id):
    if not card_id:
        return
    with _lock:
        db = load()
        v = _video_of(_proj(db, pid), month, code)
        if v and (v.get("cur") or {}).get("msg") == msg_id:
            v["cur"]["card"] = {"msg": card_id, "cap": False}
            save(db)


def _clean_hint(settings):
    """Once a week: the manager learns why a video posted in the group still comes with a separate card."""
    with _tg_lock:
        if time.time() - float(INBOX_STATE.get("clean_hint") or 0) < 7 * 86400:
            return
        INBOX_STATE["clean_hint"] = time.time()
        _save_tg_state()
    threading.Thread(target=lambda: NOTIFIER.deliver(
        settings, T("mgr.vdel_title"), T("mgr.vdel"),
        NOTIFIER.url("")), daemon=True).start()


def _vcard_edit(cfg, settings, db, p, m, code, v, f):
    c = f.get("card") or {}
    if not c.get("msg") or not f.get("chat"):
        return
    text, kb = _vcard(settings, db, p, m, code, v, f)
    params = {"chat_id": f["chat"], "message_id": c["msg"], "reply_markup": kb}
    try:
        if c.get("cap"):
            tg.call(cfg, "editMessageCaption", {**params, "caption": text}, timeout=15)
        else:
            tg.call(cfg, "editMessageText", {**params, "text": text}, timeout=15)
    except tg.TgError as e:
        if "not modified" not in str(e).lower():
            print("video card:", e)


def video_card_refresh(pid, month, code, cur=True, old=False):
    """The post in Telegram follows what happened anywhere (the client's page, the phone, the group itself)."""
    try:
        db = load()
        cfg = tg.config(db["settings"])
        if not cfg.get("token") or _moved():
            return
        p = _proj(db, pid)
        m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
        v = ((m or {}).get("videos") or {}).get(code)
        if not v:
            return
        if cur and v.get("cur"):
            _vcard_edit(cfg, db["settings"], db, p, m, code, v, v["cur"])
        if old and v.get("hist"):
            _vcard_edit(cfg, db["settings"], db, p, m, code, v, v["hist"][-1])
    except Exception as e:  # noqa: BLE001
        print("video card refresh:", type(e).__name__, e)


def video_card_bg(pid, month, code):
    threading.Thread(target=video_card_refresh, args=(pid, month, code), daemon=True, name="video-card").start()


def _edit_any(cfg, msg, text, kb=None):
    """Edit a bot message whether it is text or a media post (then its caption)."""
    media = bool(msg.get("video") or msg.get("document") or msg.get("photo"))
    params = {"chat_id": (msg.get("chat") or {}).get("id"), "message_id": msg.get("message_id"),
              "reply_markup": kb or {"inline_keyboard": []}}
    try:
        tg.call(cfg, "editMessageCaption" if media else "editMessageText", {**params, ("caption" if media else "text"): text}, timeout=15)
    except tg.TgError as e:
        print("edit:", e)


def _video_ask(cfg, chat_id, thread, msg_id, cands, edit_id=None, guess=None, reply_to=None):
    """Asked in the group itself — only when the editor can't be reached in private (never opened the bot)."""
    if guess:
        cands = [guess] + [c for c in cands if (c["pid"], c["month"], c["code"]) != (guess["pid"], guess["month"], guess["code"])]
    cands = cands[:10]
    many = len({c["pid"] for c in cands}) > 1
    rows = [[(("⭐ " if guess and i == 0 else "") + _cand_label(c, many), f"vd|{c['pid']}|{c['month']}|{c['code']}|{msg_id}")]
            for i, c in enumerate(cands)]
    rows.append([(T("btn.v_notc_group"), f"vd|x|x|x|{msg_id}")])
    text = T("vid.q_group_ask") if cands else "🎬 " + T("vid.q_none")
    if edit_id:
        tg.call(cfg, "editMessageText", {"chat_id": chat_id, "message_id": edit_id, "text": text, "reply_markup": tg.buttons(rows)}, timeout=15)
    else:
        tg.send_text(cfg, chat_id, thread, text, tg.buttons(rows), reply_to=reply_to or msg_id)


def _video_guess(db, chat_id, rt):
    """A video sent as a reply (to the client's words, a post, or the bot's note to the editor) is that content's next version."""
    if not rt:
        return None
    ref = (INBOX_STATE.get("vreply") or {}).get(f"{chat_id}:{rt}")
    if not ref:
        w = _video_where(db, chat_id, rt)
        ref = {"pid": w[0]["id"], "month": w[1]["month"], "code": w[2]} if w else None
    if not ref:
        return None
    p = _proj(db, ref["pid"])
    m = next((x for x in (p or {"months": []})["months"] if x["month"] == ref["month"]), None)
    if not m:
        return None
    v = (m.get("videos") or {}).get(ref["code"]) or {}
    return {"pid": p["id"], "project": p["name"], "month": m["month"], "code": ref["code"], "n": engine.cnum(ref["code"]),
            "title": (m.get("titles") or {}).get(ref["code"], ""), "v": v.get("v", 0),
            "type": "اسلاید" if ref["code"] in (m.get("summary") or {}).get("slides", []) else "ریل"}


def _fill_type(db, pick):
    if pick and "type" not in pick:
        m0 = next((x for x in (_proj(db, pick["pid"]) or {"months": []})["months"] if x["month"] == pick["month"]), None)
        pick["type"] = "اسلاید" if m0 and pick["code"] in (m0.get("summary") or {}).get("slides", []) else "ریل"
    return pick


def _mine_cands(db, cands, user):
    uid = str((user or {}).get("id") or "")
    mem = next((x for x in db["settings"].get("team") or [] if str(x.get("chat_id") or "") == uid), None)
    if not mem:
        return []
    out = []
    for c in cands:
        p = _proj(db, c["pid"])
        m = next((x for x in p["months"] if x["month"] == c["month"]), None)
        e = _event_of(db, p, m, f"edit.{c['n']}") if m else None
        if e and _mine(mem, e):
            out.append(c)
    return out


def _video_ask_dm(cfg, f, src, pids, cands, guess):
    """«Which content?» goes to the editor in private, never to the client's group. False if they can't be reached."""
    uid = f.get("by_id")
    if not uid:
        return False
    if guess:
        cands = [guess] + [c for c in cands if (c["pid"], c["month"], c["code"]) != (guess["pid"], guess["month"], guess["code"])]
    cands = cands[:10]
    many = len({c["pid"] for c in cands}) > 1
    tok = uuid.uuid4().hex[:8]
    labels = [("⭐ " if guess and i == 0 else "") + _cand_label(c, many) for i, c in enumerate(cands)]
    rows = [[(lab, f"vq|{tok}|{i}")] for i, lab in enumerate(labels)] + [[(T("btn.v_notc"), f"vq|{tok}|x")]]
    if cands:
        text = T("vid.q")
        if src["kind"] == "group":
            text += "\n" + T("vid.q_group")
    else:
        text = T("vid.q_none")
    try:
        r = tg.send_text(cfg, uid, None, text, tg.buttons(rows) if cands else None,
                         reply_to=src["msg"] if src["kind"] == "dm" else None)
    except tg.TgError as e:
        print("video ask (private):", e)
        return src["kind"] == "dm"
    if not cands:
        return True
    with _tg_lock:
        q = {k: x for k, x in (INBOX_STATE.get("vq") or {}).items() if x.get("exp", 0) > time.time()}
        q[tok] = {"f": f, "src": src, "pids": pids, "cands": [[c["pid"], c["month"], c["code"]] for c in cands],
                  "labels": labels, "by_id": uid, "ask": {"chat": uid, "msg": r.get("message_id"), "where": "dm"},
                  "exp": time.time() + 14 * 86400}
        INBOX_STATE["vq"] = q
        _save_tg_state()
    return True


def _video_meta(msg, f, who, thread):
    f.update(thread=thread, by=who, by_id=(msg.get("from") or {}).get("id"), at=datetime.now().isoformat(timespec="seconds"),
             note=re.sub(r"\s+", " ", msg.get("caption") or "").strip()[:300])


def _video_via_ritm(cfg, db, msg, chat_id, thread=None, in_group=False):
    """Round 39: edits come in through Ritm (original quality, posted by the bot). A video sent to the bot is not placed;
    the sender is told — in private if possible (with their page), else as a short-lived reply in the team's topic."""
    user = msg.get("from") or {}
    mem = _member_by_chat(db, user.get("id"))
    pub = remote.public_url()
    kb = None
    if mem and mem.get("me_token") and pub.startswith("https://"):
        kb = {"inline_keyboard": [[{"text": T("btn.vup_page"), "web_app": {"url": f"{pub}/me/{mem['me_token']}"}}]]}
    text = T("vid.via_ritm")
    try:
        if in_group:
            try:
                tg.send_text(cfg, user["id"], None, text, kb)
                return
            except tg.TgError:
                pass                     # never started the bot in private
            r = tg.send_text(cfg, chat_id, thread, text, reply_to=msg.get("message_id"))
            _ephemeral(cfg, chat_id, (r or {}).get("message_id"), after=90)
        else:
            tg.send_text(cfg, chat_id, None, text, kb, reply_to=msg.get("message_id"))
    except tg.TgError as e:
        print("via ritm:", e)


def video_in(cfg, msg, chat, thread, f):
    """A video in a project group. Round 39: a team member's video is no longer placed — edits are uploaded in Ritm."""
    db = load()
    ps, in_edit = _projects_for_video(db, chat["id"], thread)
    if not ps:
        return
    who = _video_sender(db, cfg, chat["id"], msg.get("from"))
    if not who and not in_edit:          # in the group itself only the team counts; the edit topic is for edits only
        return
    if not db["settings"].get("tg_video_intake"):
        return _video_via_ritm(cfg, db, msg, chat["id"], thread, in_group=True)
    _video_meta(msg, f, who or tg.user_name(msg.get("from")), thread)
    rt = (msg.get("reply_to_message") or {}).get("message_id")
    f["rt"] = rt
    with _tg_lock:
        vids = {k: x for k, x in (INBOX_STATE.get("vids") or {}).items() if x.get("exp", 0) > time.time()}
        vids[f"{chat['id']}:{msg['message_id']}"] = {**f, "pids": [p["id"] for p in ps], "exp": time.time() + 14 * 86400}
        INBOX_STATE["vids"] = vids
    cands = _cands_for(db, sorted((c for p in ps for c in _video_candidates(db, p)), key=lambda c: (c["date"], c["code"])), msg.get("from"))
    pick = _fill_type(db, _video_guess(db, chat["id"], rt) or _caption_pick(msg.get("caption") or "", cands))
    src = {"kind": "group", "chat": chat["id"], "msg": msg["message_id"], "thread": thread}
    if _video_ask_dm(cfg, f, src, [p["id"] for p in ps], cands, pick):
        return
    _video_ask(cfg, chat["id"], thread, msg["message_id"], cands, guess=pick)


def video_dm_in(cfg, msg, chat, f):
    """The tidiest way: the editor sends the edit to the bot in private. Nothing reaches the client's group until it is
    one clean post."""
    db = load()
    user = msg.get("from") or {}
    mem = _member_by_chat(db, user.get("id"))
    if not mem and not _is_mgr_user(db, user):
        return False
    if not db["settings"].get("tg_video_intake"):
        _video_via_ritm(cfg, db, msg, chat["id"])
        return True
    _video_meta(msg, f, mem["name"] if mem else "مدیر", None)
    f["rt"] = None
    ps = db["projects"]
    cands = _cands_for(db, sorted((c for p in ps for c in _video_candidates(db, p)), key=lambda c: (c["date"], c["code"])), user)
    cap = msg.get("caption") or ""
    pick = _video_guess(db, chat["id"], (msg.get("reply_to_message") or {}).get("message_id")) \
        or _caption_pick(cap, _mine_cands(db, cands, user)) or _caption_pick(cap, cands)
    src = {"kind": "dm", "chat": chat["id"], "msg": msg["message_id"], "thread": None}
    _video_ask_dm(cfg, f, src, [p["id"] for p in ps], cands, _fill_type(db, pick))
    return True


def video_q_callback(cfg, cb, parts, chat, msg):
    """In the editor's private chat: vq|tok|i — this content;  vq|tok|r — «wrong content», pick again;  vq|tok|x — not a content."""
    tok, arg = parts[1], parts[2]
    q = (INBOX_STATE.get("vq") or {}).get(tok)
    if not q or q.get("exp", 0) < time.time():
        tg.answer_callback(cfg, cb["id"], T("pop.v_old"), alert=True)
        return
    if str((cb.get("from") or {}).get("id")) != str(q["by_id"]):
        tg.answer_callback(cfg, cb["id"])
        return
    if arg == "r":
        tg.answer_callback(cfg, cb["id"])
        rows = [[(lab, f"vq|{tok}|{i}")] for i, lab in enumerate(q["labels"])] + [[(T("btn.v_notc"), f"vq|{tok}|x")]]
        tg.call(cfg, "editMessageText", {"chat_id": chat["id"], "message_id": msg["message_id"],
                                         "text": T("vid.q_again"),
                                         "reply_markup": tg.buttons(rows)}, timeout=15)
        return
    posted = q.get("posted")
    if arg == "x":
        tg.answer_callback(cfg, cb["id"], T("pop.ok"))
        if q.get("done") and posted:
            back = video_unlink(posted["chat"], posted["msg"])
            if posted.get("post"):
                tg.delete_message(cfg, posted["chat"], posted["msg"])        # the bot's own post leaves the client's group
            elif (posted.get("card") or {}).get("msg") and not posted["card"].get("cap"):
                tg.delete_message(cfg, posted["chat"], posted["card"]["msg"])
            if back:
                video_card_bg(*back)
        with _tg_lock:
            q.pop("done", None)
            q.pop("posted", None)
            _save_tg_state()
        tg.call(cfg, "editMessageText", {"chat_id": chat["id"], "message_id": msg["message_id"],
                                         "text": T("vid.q_notc")}, timeout=15)
        return
    if not arg.isdigit() or int(arg) >= len(q["cands"]):
        tg.answer_callback(cfg, cb["id"])
        return
    pid, month, code = q["cands"][int(arg)]
    if q.get("done") == [pid, month, code]:
        tg.answer_callback(cfg, cb["id"], T("pop.same"))
        return
    db = load()
    p = _proj(db, pid)
    m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
    if not m:
        tg.answer_callback(cfg, cb["id"], T("pop.month_gone"), alert=True)
        return
    tg.answer_callback(cfg, cb["id"], T("pop.saved"))
    f = dict(posted or q["f"])
    if q.get("done") and posted:
        back = video_unlink(posted["chat"], posted["msg"])
        if back:
            video_card_bg(*back)
        if posted.get("post") and str((p.get("telegram") or {}).get("chat_id")) != str(posted["chat"]):
            tg.delete_message(cfg, posted["chat"], posted["msg"])     # another project's group: the post moves there
            f = dict(q["f"])
        elif not posted.get("post"):           # a card (or the client's page only): it starts over for the new content
            cd = (posted.get("card") or {}).get("msg")
            if cd and not posted["card"].get("cap"):
                tg.delete_message(cfg, posted["chat"], cd)
            f.pop("card", None)
    f = {k: x for k, x in f.items() if k not in ("exp", "pids")}
    c = {"pid": pid, "project": p["name"], "month": month, "code": code, "n": engine.cnum(code),
         "title": (m.get("titles") or {}).get(code, ""), "v": ((m.get("videos") or {}).get(code) or {}).get("v", 0)}
    _video_place(cfg, c, f, f.get("by") or tg.user_name(cb.get("from")), q["src"], ask=q["ask"], tok=tok)


def video_callback(cfg, cb, parts, chat, msg):
    """Asked in the group (the editor couldn't be reached in private): vd|pid|month|code|video_msg; vc|video_msg."""
    db = load()
    vmsg = int(parts[-1])
    pend = (INBOX_STATE.get("vids") or {}).get(f"{chat['id']}:{vmsg}") or {}
    sender = pend.get("by_id") is not None and str(pend.get("by_id")) == str((cb.get("from") or {}).get("id"))
    if not sender and not _video_sender(db, cfg, chat.get("id"), cb.get("from")):
        tg.answer_callback(cfg, cb["id"], T("pop.v_sender"), alert=True)
        return
    thread = msg.get("message_thread_id") if msg.get("is_topic_message") else None
    if parts[0] == "vc":
        back = video_unlink(chat["id"], vmsg)
        f = pend or None
        d2 = load()
        ps = [p for p in (_proj(d2, x) for x in (pend.get("pids") or [])) if p] or _projects_for_video(d2, chat["id"], thread)[0]
        cands = _cands_for(d2, sorted((c for p in ps for c in _video_candidates(d2, p)),
                                      key=lambda c: (c["date"], c["code"])), cb.get("from"))
        tg.answer_callback(cfg, cb["id"])
        if back:
            video_card_bg(*back)
        if not f:
            _edit_any(cfg, msg, T("vid.q_old"))
            return
        if bool(msg.get("video") or msg.get("document")) and _video_ask_dm(cfg, f, {"kind": "group", "chat": chat["id"], "msg": vmsg, "thread": thread},
                                                                          [p["id"] for p in ps], cands, None):
            return
        return _video_ask(cfg, chat["id"], thread, vmsg, cands, edit_id=None if msg.get("video") or msg.get("document") else msg["message_id"],
                          reply_to=msg["message_id"])
    _, pid, month, code, _ = parts
    if pid == "x":
        tg.answer_callback(cfg, cb["id"], T("pop.ok"))
        tg.delete_message(cfg, chat["id"], msg["message_id"])
        return
    f = (INBOX_STATE.get("vids") or {}).get(f"{chat['id']}:{vmsg}")
    if not f:
        tg.answer_callback(cfg, cb["id"], T("pop.v_old_g"), alert=True)
        return
    f = {k: x for k, x in f.items() if k not in ("exp", "pids")}
    p = _proj(db, pid)
    m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
    if not m:
        tg.answer_callback(cfg, cb["id"], T("pop.month_gone"), alert=True)
        return
    tg.answer_callback(cfg, cb["id"], T("pop.saved"))
    c = {"pid": pid, "project": p["name"], "month": month, "code": code, "n": engine.cnum(code),
         "title": (m.get("titles") or {}).get(code, ""), "v": ((m.get("videos") or {}).get(code) or {}).get("v", 0)}
    _video_place(cfg, c, f, f.get("by") or tg.user_name(cb.get("from")),
                 {"kind": "group", "chat": chat["id"], "msg": vmsg, "thread": f.get("thread")},
                 ask={"chat": chat["id"], "msg": msg["message_id"], "where": "group"})


def video_client_callback(cfg, cb, parts, chat, msg):
    """vk|ok|pid|month|code|ver — the client approves;  vk|fx|… — the client wants a change (asked right here).
    Only the client: the team (the manager too) writes its notes in Ritm, next to the video."""
    _, act, pid, month, code, ver = parts
    db = load()
    user = cb.get("from") or {}
    if _team_user(db, user):
        tg.answer_callback(cfg, cb["id"], T("pop.client_only_v"), alert=True)
        return
    p = _proj(db, pid)
    v = _video_of(p, month, code) if p else None
    if not v or str((v.get("cur") or {}).get("chat")) != str(chat.get("id")):
        tg.answer_callback(cfg, cb["id"], T("pop.v_gone"), alert=True)
        return
    if str(v.get("v", 1)) != ver:
        tg.answer_callback(cfg, cb["id"], T("pop.v_newer"), alert=True)
        return
    who = tg.user_name(user)
    thread = msg.get("message_thread_id") if msg.get("is_topic_message") else None
    if act == "ok":
        if v.get("state") == "approved":
            tg.answer_callback(cfg, cb["id"], T("pop.v_already", who=(v.get("ok") or {}).get("by", "")))
            return
        try:
            _video_answer(pid, month, code, "approve", who, via="tg")
        except PlanError as e:
            tg.answer_callback(cfg, cb["id"], str(e), alert=True)
            return
        tg.answer_callback(cfg, cb["id"], T("pop.v_ok"))
        return
    if act != "fx":
        tg.answer_callback(cfg, cb["id"])
        return
    tg.answer_callback(cfg, cb["id"], T("pop.v_fix"))
    text = T("vid.fix_ask", who=who).translate(FA)
    params = {"chat_id": chat["id"], "message_thread_id": thread, "text": text,
              "reply_markup": {"force_reply": True, "selective": True, "input_field_placeholder": T("vid.fix_ph")[:64]},
              "reply_to_message_id": msg.get("message_id"), "allow_sending_without_reply": True}
    ent = _mention(text, who, user)
    if ent:                      # the reply box opens for the person who tapped, not for the whole group
        params["entities"] = ent
    try:
        r = tg.call(cfg, "sendMessage", params, timeout=15)
    except tg.TgError:
        params.pop("entities", None)
        params["reply_markup"].pop("selective", None)
        try:
            r = tg.call(cfg, "sendMessage", params, timeout=15)
        except tg.TgError as e:
            print("video fix ask:", e)
            return
    with _tg_lock:
        fx = {k: x for k, x in (INBOX_STATE.get("vfix") or {}).items() if x.get("exp", 0) > time.time()}
        fx[f"{chat['id']}:{r['message_id']}"] = {"pid": pid, "month": month, "code": code, "exp": time.time() + 3 * 86400}
        INBOX_STATE["vfix"] = fx
        _save_tg_state()


def _note_time(text, dur=0):
    """«0:12 متن رو بزرگ کنین» -> (12, «متن رو بزرگ کنین»); a time past the video's end is just words."""
    lat = (text or "").translate(_LATIN)
    mm = re.search(r"(?<![\d:])(\d{1,2})[:：٫](\d{2})(?![\d:])", lat)
    if not mm or int(mm[2]) > 59:
        return None, (text or "").strip()
    t = int(mm[1]) * 60 + int(mm[2])
    if dur and t > dur + 2:
        return None, (text or "").strip()
    rest = (text[:mm.start()] + " " + text[mm.end():]).strip(" \t\n-—–:،,؛")
    return t, re.sub(r"[ \t]{2,}", " ", rest)


def _voice_from_tg(cfg, au):
    """The client's voice note from the group, kept in Ritm like one recorded on their page."""
    try:
        if int(au.get("file_size") or 0) > VOICE_MAX_BYTES:
            return None
        data = tg.get_file_bytes(cfg, au["file_id"], VOICE_MAX_BYTES)
    except (tg.TgError, OSError, ValueError) as e:
        print("telegram voice:", e)
        return None
    ext = voice.sniff(data)
    if not ext:
        return None
    vid = uuid.uuid4().hex[:20]
    os.makedirs(VOICES, exist_ok=True)
    with open(os.path.join(VOICES, f"{vid}.{ext}"), "wb") as fh:
        fh.write(data)
    dur = int(au.get("duration") or 0)
    if not dur and ext == "ogg":
        try:
            dur = round(voice.ogg_seconds(data))
        except voice.VoiceError:
            dur = 0
    return {"id": vid, "dur": dur, **({"tg": au["file_id"]} if au.get("kind") == "voice" else {})}


def _video_fix_from_tg(cfg, msg, chat, thread, ref, text, au, prompt=None):
    """The client's change, said in the group. The answer is quiet: a 🙏 on their own message, the bot's question goes,
    and the post's caption shows what was asked. The editor hears it in private."""
    db = load()
    p = _proj(db, ref["pid"])
    v = _video_of(p, ref["month"], ref["code"]) if p else None
    reply = lambda t: tg.send_text(cfg, chat["id"], thread, t, reply_to=msg.get("message_id"))
    if not v or not v.get("cur"):
        reply(T("pop.v_gone"))
        return
    who = tg.user_name(msg.get("from") or {})
    t, note = _note_time(text, int((v.get("cur") or {}).get("dur") or 0))
    vo = _voice_from_tg(cfg, au) if au else None
    if au and not vo and not note:
        note = "🎙 پیام صوتی (در گروه تلگرام)"
    try:
        _video_answer(p["id"], ref["month"], ref["code"], "changes", who, note=note[:1500], t=t, vo=vo, via="tg",
                      src={"chat": chat["id"], "msg": msg.get("message_id")})
    except PlanError as e:
        reply(str(e))
        return
    if prompt:
        tg.delete_message(cfg, chat["id"], prompt)
    if not _react(cfg, chat["id"], msg.get("message_id")):
        try:
            reply(T("vid.thanks"))
        except tg.TgError as e:
            print("video fix thanks:", e)
    _remember_vreply(chat["id"], msg.get("message_id"), p["id"], ref["month"], ref["code"])


def video_reply_in(cfg, msg, chat, thread):
    """A reply in the group: to «what should change?» it IS the change; straight under the video it may be — ask.
    The team's replies are just talk (their notes go in Ritm)."""
    rt = (msg.get("reply_to_message") or {}).get("message_id")
    text = (msg.get("text") or msg.get("caption") or "").strip()
    au = None
    if msg.get("voice"):
        au = {**msg["voice"], "kind": "voice"}
    elif msg.get("audio"):
        au = {**msg["audio"], "kind": "audio"}
    if not rt or (not text and not au) or text.startswith("/"):
        return False
    db = load()
    user = msg.get("from") or {}
    team = _team_user(db, user)
    fx = (INBOX_STATE.get("vfix") or {}).get(f"{chat['id']}:{rt}")
    if fx and fx.get("exp", 0) > time.time():
        if not team:
            with _tg_lock:
                INBOX_STATE["vfix"].pop(f"{chat['id']}:{rt}", None)
                _save_tg_state()
            _video_fix_from_tg(cfg, msg, chat, thread, fx, text, au, prompt=rt)
        return True
    w = _video_where(db, chat["id"], rt)
    if not w or not w[3] or team:
        return False
    p, m, code, _ = w
    try:
        r = tg.send_text(cfg, chat["id"], thread, T("vid.maybe"),
                         tg.buttons([[(T("btn.v_yes"), f"vy|{msg['message_id']}"), (T("btn.v_no"), f"vn|{msg['message_id']}")]]),
                         reply_to=msg["message_id"])
    except tg.TgError as e:
        print("video maybe:", e)
        return True
    with _tg_lock:
        mb = {k: x for k, x in (INBOX_STATE.get("vmaybe") or {}).items() if x.get("exp", 0) > time.time()}
        mb[f"{chat['id']}:{msg['message_id']}"] = {
            "pid": p["id"], "month": m["month"], "code": code, "mid": msg["message_id"], "ask": r.get("message_id"),
            "from": {k: user.get(k) for k in ("id", "first_name", "last_name", "username") if user.get(k)},
            "text": text[:1500], "au": au, "exp": time.time() + 2 * 86400}
        INBOX_STATE["vmaybe"] = mb
        _save_tg_state()
    return True


def video_maybe_callback(cfg, cb, parts, chat, msg):
    """vy|msg — «yes, it is a change»;  vn|msg — «no». Only the person who wrote it answers."""
    key = f"{chat.get('id')}:{parts[1]}"
    user = cb.get("from") or {}
    mb = (INBOX_STATE.get("vmaybe") or {}).get(key)
    if not mb or mb.get("exp", 0) < time.time():
        tg.answer_callback(cfg, cb["id"], T("pop.v_old_q"))
        tg.delete_message(cfg, chat["id"], msg.get("message_id"))
        return
    if str(user.get("id")) != str((mb.get("from") or {}).get("id")):
        tg.answer_callback(cfg, cb["id"], T("pop.v_not_yours"), alert=True)
        return
    with _tg_lock:
        INBOX_STATE["vmaybe"].pop(key, None)
        _save_tg_state()
    tg.delete_message(cfg, chat["id"], msg.get("message_id"))
    if parts[0] == "vn":
        tg.answer_callback(cfg, cb["id"], T("pop.v_nope"))
        return
    tg.answer_callback(cfg, cb["id"], T("pop.saved"))
    thread = msg.get("message_thread_id") if msg.get("is_topic_message") else None
    _video_fix_from_tg(cfg, {"message_id": mb["mid"], "from": mb.get("from")}, chat, thread, mb, mb.get("text") or "", mb.get("au"))


@app.post("/api/video/<pid>/<month>/<code>/team-note")
def mgr_video_team_note(pid, month, code):
    """The team's own note on a video (an internal correction). It goes to the editor — never to the client."""
    b = request.get_json(force=True)
    note = re.sub(r"[ \t]+", " ", str(b.get("note") or "")).strip()[:1500]
    t = b.get("t")
    t = None if t in (None, "") else max(0, int(float(t)))
    if not note:
        raise PlanError("بنویسین چی در ویدیو عوض بشه.")
    now = datetime.now().isoformat(timespec="seconds")
    with _lock:
        db = load()
        p = _proj(db, pid) or abort(404)
        m = next((x for x in p["months"] if x["month"] == month), None)
        v = ((m or {}).get("videos") or {}).get(code)
        if not v or not v.get("cur"):
            raise PlanError("ویدیوی این محتوا هنوز نرسیده.")
        v.setdefault("tnotes", []).append({"id": uuid.uuid4().hex[:8], "note": note, "t": t, "by": "مدیر", "at": now,
                                           "v": v.get("v", 1), "done": False})
        v["tnotes"] = v["tnotes"][-20:]
        save(db)
    label = T("lbl.content", code=engine.clabel(code), title=(m.get("titles") or {}).get(code, ""))
    at = f"⏱ {_tclock(t)} — " if t is not None else ""
    ver = T("lbl.version", ver=v["v"]) if v.get("v", 1) > 1 else ""
    threading.Thread(target=_video_tell, args=(
        p, m, code, T("vid.ed_note", label=label, ver=ver, project=p["name"], at=at, note=note[:900])), daemon=True).start()
    db = load()
    return jsonify({"video": _video_view(db["settings"], _video_of(_proj(db, pid), month, code), f"/api/video/{pid}/{month}/{code}")})


def _video_view(settings, v, src, client=False):
    """One content's video for a page: what plays, which version, what the client said."""
    if not v or not v.get("cur"):
        return None
    f, req = v["cur"], _video_open_req(v)
    local = _local_ok(f)
    archived = v.get("state") == "approved" and not local
    out = {"v": v.get("v", 1), "state": v.get("state", "sent"), "at": f.get("at"), "dur": f.get("dur", 0),
           "w": f.get("w", 0), "h": f.get("h", 0), "src": f"{src}?v={v.get('v', 1)}",
           "poster": f"{src}/thumb?v={v.get('v', 1)}" if f.get("thumb") else "",
           "ok": v.get("ok"), "local": local, "archived": archived, "tg": tg_msg_link(f),
           "playable": not archived and (local or tgvideo.playable(settings, f.get("size", 0), f.get("alt"))),
           "q": 0 if local else min((f.get("alt") or {}).get("h", 0), (f.get("alt") or {}).get("w", 0) or 99999) if tgvideo.source(settings, f)[0] == "alt" else 0,
           "pending": not local and not archived and tgvideo.source(settings, f)[0] is None and time.time() - _iso_ts(f.get("at")) < 7 * 86400,
           "risky": f.get("mime") not in VIDEO_SAFE, "mb": round((f.get("size") or 0) / 1048576, 1),
           "req": {k: req.get(k) for k in ("note", "t", "by", "at", "voice")} if req else None}
    if not client:
        out.update(by=f.get("by", ""), reqs=[{k: r.get(k) for k in ("note", "t", "by", "at", "v", "done", "voice")} for r in (v.get("reqs") or [])[-6:]],
                   hist=len(v.get("hist") or []),
                   tnotes=[{k: r.get(k) for k in ("note", "t", "by", "at", "v", "done")} for r in (v.get("tnotes") or [])[-6:]])
    return out


_THUMBS = {}


def _video_send(settings, v, thumb=False):
    if not v or not v.get("cur"):
        abort(404)
    f = v["cur"]
    if thumb:
        if not f.get("thumb"):
            abort(404)
        data = _THUMBS.get(f["thumb"])
        if data is None:
            try:
                data = tgvideo.small_file(settings, f["thumb"])
            except tgvideo.VideoError:
                abort(404)
            if len(_THUMBS) > 150:
                _THUMBS.clear()
            _THUMBS[f["thumb"]] = data
        return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
    if v.get("state") == "approved" and not _local_ok(f):
        return jsonify({"error": "این ویدیو تأیید شده و فقط در گروه تلگرام پروژه‌ست.", "tg": tg_msg_link(f)}), 410
    if _local_ok(f):
        from flask import send_file
        r = send_file(_vpath(f["local"]), mimetype="video/mp4", conditional=True, max_age=3600)
        r.headers["Cache-Control"] = "private, max-age=3600"
        return r
    if tgvideo.source(settings, f)[0] is None and f.get("as") != "file":
        k = f"{f.get('chat')}:{f.get('msg')}"
        if time.time() - _ALT_TRIED.get(k, 0) > 120:
            _ALT_TRIED[k] = time.time()
            alt = video_fetch_alt(settings, f)
            if alt:
                f = {**f, "alt": alt}
                for pp in load()["projects"]:
                    for mm in pp["months"]:
                        for code, vv in (mm.get("videos") or {}).items():
                            if (vv.get("cur") or {}).get("msg") == f.get("msg") and str(vv["cur"].get("chat")) == str(f.get("chat")):
                                _store_alt(pp["id"], mm["month"], code, f["msg"], alt)
    try:
        status, head, body = tgvideo.stream(settings, f, request.headers.get("Range"))
    except tgvideo.VideoError as e:
        big = str(e) == "too_big"
        return jsonify({"error": "این ویدیو بیشتر از ۲۰ مگابایته و نسخه سبک‌تری در تلگرام نداره؛ از ادیتور بخواین خروجی سبک‌تر بفرسته."
                        if big else str(e)}), 409 if big else 502
    return Response(body, status=status, headers=head, direct_passthrough=True)


def _video_of(p, month, code):
    m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
    return ((m or {}).get("videos") or {}).get(code)


@app.get("/api/c/<token>/video/<month>/<code>")
def client_video(token, month, code):
    db = load()
    return _video_send(db["settings"], _video_of(_client_project(db, token) or abort(404), month, code))


@app.get("/api/c/<token>/video/<month>/<code>/thumb")
def client_video_thumb(token, month, code):
    db = load()
    return _video_send(db["settings"], _video_of(_client_project(db, token) or abort(404), month, code), thumb=True)


@app.get("/api/me/<token>/video/<pid>/<month>/<code>")
def me_video(token, pid, month, code):
    db = load()
    _me_member(db, token) or abort(404)
    return _video_send(db["settings"], _video_of(_proj(db, pid), month, code))


@app.get("/api/me/<token>/video/<pid>/<month>/<code>/thumb")
def me_video_thumb(token, pid, month, code):
    db = load()
    _me_member(db, token) or abort(404)
    return _video_send(db["settings"], _video_of(_proj(db, pid), month, code), thumb=True)


@app.get("/api/video/<pid>/<month>/<code>")
def mgr_video(pid, month, code):
    db = load()
    return _video_send(db["settings"], _video_of(_proj(db, pid), month, code))


@app.get("/api/video/<pid>/<month>/<code>/thumb")
def mgr_video_thumb(pid, month, code):
    db = load()
    return _video_send(db["settings"], _video_of(_proj(db, pid), month, code), thumb=True)


@app.get("/api/video/<pid>/<month>/<code>/info")
def mgr_video_info(pid, month, code):
    db = load()
    return jsonify({"video": _video_view(db["settings"], _video_of(_proj(db, pid) or abort(404), month, code),
                                         f"/api/video/{pid}/{month}/{code}")})


def _tclock(t):
    try:
        t = max(0, int(float(t)))
    except (TypeError, ValueError):
        return ""
    return f"{t // 60}:{t % 60:02d}"


def _video_tell(p, m, code, dm_text, vo=None):
    """The client's word (or the team's note) goes to the editor in private — never echoed in the client's group."""
    try:
        db = load()
        cfg = tg.config(db["settings"])
        if not cfg.get("token") or _moved() or not dm_text:
            return
        f = (((m.get("videos") or {}).get(code) or {}).get("cur")) or {}
        if not f.get("by_id"):
            return
        mem = next((x for x in db["settings"].get("team") or [] if str(x.get("chat_id") or "") == str(f["by_id"])), None)
        chat = mem["chat_id"] if mem else (str(f["by_id"]) if str(f["by_id"]) == _mgr_chat(db["settings"]) else None)
        if not chat:
            return
        try:
            r = tg.send_text(cfg, chat, None, dm_text.translate(FA))
            _remember_vreply(chat, (r or {}).get("message_id"), p["id"], m["month"], code)
            if vo:
                _tg_voice(cfg, chat, None, vo, T("voice.client_cap"), reply_to=(r or {}).get("message_id"))
        except tg.TgError as e:
            print("video dm:", e)
    except Exception as e:  # noqa: BLE001
        print("video tell:", type(e).__name__, e)


@app.post("/api/projects/<pid>/months/<month>/client-ok")
def client_ok_by_phone(pid, month):
    """The client said yes on the phone: the manager records it for a scenario or a video (same effect as their tap)."""
    b = request.get_json(force=True)
    code, what = str(b.get("code") or "").translate(engine._FA_DIGITS), b.get("what")
    if what not in ("scn", "vid"):
        raise PlanError("عملیات نامعتبره.")
    now = datetime.now().isoformat(timespec="seconds")
    with _lock:
        db = load()
        p = find(db, pid)
        m = _month(p, month)
        it = ((m.get("scenarios") if what == "scn" else m.get("videos")) or {}).get(code)
        if not it or not (it.get("pub") if what == "scn" else it.get("cur")):
            raise PlanError("سناریوی این محتوا هنوز برای کارفرما نرفته." if what == "scn" else "ویدیوی این محتوا هنوز نرسیده.")
        it["state"], it["ok"] = "approved", {"by": "تأیید تلفنی", "at": now, "v": it.get("v", 1)}
        _auto_ticks(m, "مدیر")
        title = (m.get("titles") or {}).get(code, "")
        save(db)
    if what == "vid":
        label = T("lbl.content", code=engine.clabel(code), title=title)
        threading.Thread(target=_video_tell, args=(p, m, code, T("vid.ed_phone", label=label, project=p["name"])), daemon=True).start()
        video_cleanup_bg()
        video_card_bg(pid, month, code)
    db = load()
    return jsonify(project_view(db, find(db, pid)))


@app.post("/api/c/<token>/video")
def client_video_answer(token):
    """The client approves a content's video, or asks for a change — optionally pinned to a moment in it."""
    b = request.get_json(force=True)
    month, code, action = str(b.get("month") or ""), str(b.get("code") or ""), b.get("action")
    who = re.sub(r"\s+", " ", str(b.get("name") or "")).strip()[:40] or "کارفرما"
    note = re.sub(r"[ \t]+", " ", str(b.get("note") or "")).strip()[:1500]
    t = b.get("t")
    t = None if t in (None, "") else max(0, int(float(t)))
    p = _client_project(load(), token) or abort(404)
    vo = _voice_take(p, b.get("voice")) if action == "changes" else None
    _video_answer(p["id"], month, code, action, who, note=note, t=t, vo=vo, via="web")
    return jsonify(_client_payload(load(), _client_project(load(), token)))


def _raise(e):
    raise e


def _video_answer(pid, month, code, action, who, note="", t=None, vo=None, via="web", src=None):
    """Record the client's word on a video and tell everyone it concerns. via="tg": it was said in the group itself,
    so the group needs no echo — the post's caption changes and the editor hears it in private."""
    now = datetime.now().isoformat(timespec="seconds")
    with _lock:
        db = load()
        p = _proj(db, pid) or _raise(PlanError("این پروژه دیگه نیست."))
        m = next((x for x in p["months"] if x["month"] == month), None)
        v = ((m or {}).get("videos") or {}).get(code)
        if not v or not v.get("cur"):
            raise PlanError("ویدیوی این محتوا هنوز نرسیده.")
        if action == "approve":
            v["state"], v["ok"] = "approved", {"by": who, "at": now, "v": v.get("v", 1)}
        elif action == "changes":
            if not note and not vo:
                raise PlanError("لطفاً بگین یا بنویسین چی در ویدیو عوض بشه.")
            v["state"] = "changes"
            v.pop("ok", None)
            v.setdefault("reqs", []).append({"id": uuid.uuid4().hex[:8], "note": note, "t": t, "by": who, "at": now,
                                             "v": v.get("v", 1), "done": False, **({"voice": vo} if vo else {}),
                                             **({"tg": src} if src else {})})
            v["reqs"] = v["reqs"][-20:]
        else:
            raise PlanError("عملیات نامعتبره.")
        title = (m.get("titles") or {}).get(code, "")
        save(db)
        st = db["settings"]
    label = T("lbl.content", code=engine.clabel(code), title=title)
    ver = T("lbl.version", ver=v["v"]) if v.get("v", 1) > 1 else ""
    if action == "approve":
        threading.Thread(target=_video_tell, args=(p, m, code, T("vid.ed_ok", who=who, label=label, ver=ver, project=p["name"])),
                         daemon=True).start()
        tt = T("mgr.v_ok_title", label=label)
        body = T("mgr.v_ok_body_tg" if via == "tg" else "mgr.v_ok_body", who=who, project=p["name"], month=int(month))
        video_cleanup_bg()
    else:
        at = f"⏱ {_tclock(t)} — " if t is not None else ""
        threading.Thread(target=_video_tell, args=(
            p, m, code, T("vid.ed_fix", who=who, label=label, ver=ver, project=p["name"], at=at, note=_voice_label(note[:900], vo)), vo),
            daemon=True).start()
        tt, body = T("mgr.v_fix_title", project=p["name"]), T("mgr.v_fix_body", who=who, label=label, at=at, note=_voice_label(note[:400], vo))
    threading.Thread(target=lambda: NOTIFIER.deliver(st, tt.translate(FA), body.translate(FA), NOTIFIER.url("")), daemon=True).start()
    video_card_bg(pid, month, code)
    return p


def _video_revisions_for(db, mem):
    """Open change requests on videos this member edits (or posted): the client's, and the team's own notes."""
    out = []
    for p in db["projects"]:
        for m in p["months"]:
            for code, v in (m.get("videos") or {}).items():
                r = _video_open_req(v)
                tn = next((x for x in reversed(v.get("tnotes") or []) if not x.get("done")), None)
                if not r and not tn:
                    continue
                e = _event_of(db, p, m, f"edit.{engine.cnum(code)}")
                mine = (e and _mine(mem, e)) or str((v.get("cur") or {}).get("by_id") or "") == str(mem.get("chat_id") or "-")
                if not mine:
                    continue
                view = _video_view(db["settings"], v, f"/api/me/{mem['me_token']}/video/{p['id']}/{m['month']}/{code}")
                for x, team in ((r, False), (tn, True)):
                    if x:
                        out.append({"kind": "video", "pid": p["id"], "project": p["name"], "month": m["month"], "key": f"edit.{engine.cnum(code)}",
                                    "code": code, "n": engine.cnum(code), "title": (m.get("titles") or {}).get(code, ""), "team": team,
                                    "note": x.get("note", ""), "t": x.get("t"), "by": "تیم" if team else x.get("by", ""), "at": x.get("at", ""),
                                    "voice": x.get("voice"), "video": view,
                                    "vup": ("ok" if (p.get("telegram") or {}).get("chat_id") or _arch_of(mem) else "nolink") if _can_vup(mem) else None,
                                    "chat": bool((p.get("telegram") or {}).get("chat_id"))})
    out.sort(key=lambda x: x["at"])
    return out


@app.post("/api/telegram/video")
def tg_video_setup():
    """Turn on big-video playback: save api_id/api_hash and log the bot in once to prove they work."""
    b = request.get_json(force=True)
    if b.get("off"):
        with _lock:
            db = load()
            db["settings"]["telegram"].pop("api_id", None)
            db["settings"]["telegram"].pop("api_hash", None)
            save(db)
        return jsonify({"ok": True, "video": tgvideo.status(load()["settings"])})
    api_id = re.sub(r"\D", "", str(b.get("api_id") or "").translate(_LATIN))
    api_hash = re.sub(r"[^0-9a-fA-F]", "", str(b.get("api_hash") or ""))
    if not api_id or len(api_hash) != 32:
        raise PlanError("api_id یک عدده و api_hash یک رشته ۳۲ حرفی؛ هر دو رو از my.telegram.org کپی کنین.")
    trial = json.loads(json.dumps(load()["settings"]))
    trial["telegram"].update(api_id=api_id, api_hash=api_hash.lower())
    try:
        me = tgvideo.mt_check(trial)
    except tgvideo.VideoError as e:
        raise PlanError(str(e))
    with _lock:
        db = load()
        db["settings"]["telegram"].update(api_id=api_id, api_hash=api_hash.lower())
        save(db)
    video_backfill(force=True)
    return jsonify({"ok": True, "me": me, "video": tgvideo.status(load()["settings"])})


@app.post("/api/telegram/video/code")
def tg_video_code():
    """Big videos, the easy way, step 1: Telegram sends a code to the manager's Telegram app."""
    b = request.get_json(force=True)
    try:
        phone = tgapp.send_code(b.get("phone"))
    except tgapp.AppError as e:
        raise PlanError(str(e))
    return jsonify({"ok": True, "phone": phone})


@app.post("/api/telegram/video/login")
def tg_video_login():
    """Step 2: the code → Ritm fetches its own key from my.telegram.org, tests it, turns big videos on."""
    b = request.get_json(force=True)
    try:
        keys = tgapp.login(b.get("phone"), b.get("code"))
    except tgapp.AppError as e:
        raise PlanError(str(e))
    trial = json.loads(json.dumps(load()["settings"]))
    trial["telegram"].update(keys)
    try:
        me = tgvideo.mt_check(trial)
    except tgvideo.VideoError as e:
        raise PlanError(str(e))
    with _lock:
        db = load()
        db["settings"]["telegram"].update(keys)
        save(db)
    video_backfill(force=True)
    return jsonify({"ok": True, "me": me, "video": tgvideo.status(load()["settings"])})


# ----------------------------------------------------------------- decisions: «not now» / «on purpose»
@app.post("/api/dismiss")
def dismiss():
    b = request.get_json(force=True)
    key = str(b.get("key") or "")[:120]
    if not key:
        raise PlanError("کلید نامعتبره.")
    days = max(0, min(60, to_int(b.get("days"), 0)))
    until = fmt(agenda.today() + timedelta(days=days)) if days else "always"
    with _lock:
        db = load()
        d = db["settings"].setdefault("dismissed", {})
        ts = fmt(agenda.today())
        for k in [k for k, v in d.items() if v != "always" and v <= ts]:
            d.pop(k)
        if b.get("undo"):
            d.pop(key, None)
        else:
            d[key] = until
        save(db)
        return jsonify(public_settings(db["settings"]))


# ----------------------------------------------------------------- what is actually used (stays on this computer)
USAGE = os.path.join(DATA_DIR, "data", "usage.json")
_use_lock = threading.Lock()


def _usage_load():
    try:
        with open(USAGE, encoding="utf-8") as f:
            u = json.load(f)
        if isinstance(u, dict) and isinstance(u.get("days"), dict):
            return u
    except (OSError, ValueError):
        pass
    return {"since": fmt(agenda.today()), "days": {}}


@app.get("/api/usage")
def usage_get():
    with _use_lock:
        return jsonify(_usage_load())


@app.post("/api/usage")
def usage_add():
    """Counts of screens opened and controls touched, per day. No content, no names: only which
    parts of Ritm are used, so the unused ones can be removed. Kept 90 days."""
    b = request.get_json(force=True) or {}
    days = b.get("days") if isinstance(b.get("days"), dict) else {}
    with _use_lock:
        u = _usage_load()
        for d, counts in list(days.items())[:10]:
            if not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}", str(d)) or not isinstance(counts, dict):
                continue
            day = u["days"].setdefault(d, {})
            for k, n in list(counts.items())[:300]:
                k = str(k)[:48]
                if k and (k in day or len(day) < 400):
                    day[k] = day.get(k, 0) + max(0, min(500, to_int(n, 0)))
        for d in sorted(u["days"])[:-90]:
            u["days"].pop(d, None)
        tmp = USAGE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(u, f, ensure_ascii=False)
        os.replace(tmp, USAGE)
        return jsonify({"ok": True})


@app.post("/api/fresh-start")
def fresh_start():
    """«شروع تازه»: what was left unticked before today stops being "late". Nothing is marked done;
    the old days are simply no longer watched. {undo: "<previous date>"} puts it back."""
    b = request.get_json(force=True) or {}
    with _lock:
        db = load()
        st = db["settings"]
        prev = st.get("tracking_since") or ""
        ts = fmt(agenda.today())
        undo = str(b.get("undo") or "")
        if undo:
            if not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}", undo) or undo > ts:
                raise PlanError("تاریخ نامعتبره.")
            st["tracking_since"] = undo
        else:
            st["tracking_since"] = ts
        st["fresh_start_at"] = "" if undo else ts
        save(db)
        return jsonify({"ok": True, "prev": prev, "settings": public_settings(st)})


# ----------------------------------------------------------------- backup (moving to the server)
_BACKUP_DATA = ("projects.json", "usage.json", "tg_state.json", "chat.json")


def _backup_members():
    """(path inside zip, file on disk) for everything that is the agency's data — never the code, never secrets
    of this machine (devices / admin password stay where they are)."""
    out = []
    d = os.path.join(DATA_DIR, "data")
    for n in _BACKUP_DATA:
        if os.path.exists(os.path.join(d, n)):
            out.append((f"data/{n}", os.path.join(d, n)))
    for n in sorted(os.listdir(os.path.join(BASE, "data"))):
        if re.fullmatch(r"logo_\d+\.(png|jpg|svg|webp)", n):
            out.append((f"data/{n}", os.path.join(BASE, "data", n)))
    for root, _dirs, files in os.walk(FILES):
        for n in files:
            full = os.path.join(root, n)
            out.append(("files/" + os.path.relpath(full, FILES).replace(os.sep, "/"), full))
    return out


def _backup_zip():
    import io
    import zipfile
    buf = io.BytesIO()
    with _lock:
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for arc, full in _backup_members():
                if arc == "data/projects.json":
                    db = load()
                    db["settings"]["devices"] = []           # devices belong to this machine
                    db["settings"]["moved_to"] = ""
                    z.writestr(arc, json.dumps(db, ensure_ascii=False, indent=1))
                else:
                    z.write(full, arc)
            z.writestr("RITM_BACKUP.txt", f"ریتم — پشتیبان {datetime.now().isoformat(timespec='seconds')}\n")
    return buf.getvalue()


TG_BACKUP_HOUR = 2


def tg_backup(now=None):
    """Every night (after 02:00) a copy of all data goes to the manager's own Telegram — so losing the server
    never means losing the work. Only when something changed since the last copy; files over 45 MB are skipped."""
    import hashlib
    now = now or datetime.now()
    if now.hour < TG_BACKUP_HOUR or _moved():
        return False
    db = load()
    chat, cfg = _mgr_chat(db["settings"]), tg.config(db["settings"])
    day = now.strftime("%Y-%m-%d")
    st = INBOX_STATE.get("tg_backup") or {}
    if not chat or not cfg["token"] or st.get("day") == day:
        return False
    with open(DATA, "rb") as f:
        h = hashlib.sha1(f.read()).hexdigest()
    if h == st.get("hash"):
        with _tg_lock:
            INBOX_STATE["tg_backup"] = {**st, "day": day}
            _save_tg_state()
        return False
    data = _backup_zip()
    if len(data) > 45 * 1024 * 1024:
        with _tg_lock:
            INBOX_STATE["tg_backup"] = {**st, "day": day, "error": "too big"}
            _save_tg_state()
        return False
    pw = backup_password()
    if pw:
        data = encrypt_backup(data, pw)
        name = f"ritm-backup-{now.strftime('%Y%m%d')}.ritm"
        cap = T("bk.locked", name=name)
    else:
        name = f"ritm-backup-{now.strftime('%Y%m%d')}.zip"
        cap = T("bk.open", name=name)
    try:
        tg.send_document(cfg, chat, None, name, data, cap)
    except tg.TgError as e:
        print("tg backup:", e)
        with _tg_lock:
            INBOX_STATE["tg_backup"] = {**st, "day": day, "error": str(e)[:200]}
            _save_tg_state()
        return False
    with _tg_lock:
        INBOX_STATE["tg_backup"] = {"day": day, "hash": h, "at": now.isoformat(timespec="seconds"), "size": len(data)}
        _save_tg_state()
    return True


@app.get("/api/security")
def security_view():
    st = load()["settings"]
    return jsonify({"log": sec_read(120), "twofa": twofa_ready(st), "server": SERVER,
                    "bot": bool(tg.config(st)["token"]), "mgr_chat": bool(_mgr_chat(st)),
                    "backup_lock": bool(backup_password()), "idle_days": DEVICE_IDLE_DAYS,
                    "tg_backup": INBOX_STATE.get("tg_backup") or {}})


@app.post("/api/security/backup-password")
def security_backup_password():
    _local_only()
    b = request.get_json(force=True)
    pw = str(b.get("password") or "")
    if len(pw) < 8:
        raise PlanError("رمز پشتیبان باید حداقل ۸ حرف باشه.")
    if pw != str(b.get("again") or ""):
        raise PlanError("دو رمز یکی نیستند.")
    had = bool(backup_password())
    set_backup_password(pw)
    sec_log("backup-lock", "رمز پشتیبان عوض شد" if had else "قفل پشتیبان روشن شد")
    sec_alert(T("sec.backup_changed" if had else "sec.backup_on", when=_when_fa()))
    return jsonify({"ok": True, "backup_lock": True})


@app.get("/api/backup")
def backup_download():
    _local_only()
    data = _backup_zip()
    name = f"ritm-backup-{datetime.now().strftime('%Y%m%d-%H%M')}.zip"
    pw = backup_password()
    if pw:
        data, name = encrypt_backup(data, pw), name[:-4] + ".ritm"
    sec_log("backup-download", "فایل پشتیبان دانلود شد" + (" (قفل‌شده)" if pw else " (بدون قفل)"))
    return data, 200, {"Content-Type": "application/zip" if not pw else "application/octet-stream", "Content-Disposition": f'attachment; filename="{name}"',
                                 "Cache-Control": "no-store"}


def restore_backup(path):
    """Command line (install.sh / restore): unpack a backup over this installation. Keeps a copy of what was there."""
    import io
    import zipfile
    ok = re.compile(r"^(data/(projects\.json|usage\.json|tg_state\.json|chat\.json|logo_\d+\.(png|jpg|svg|webp))|files/[^\0]+)$")
    with open(path, "rb") as f:
        blob = f.read()
    if blob.startswith(ENC_MAGIC):                       # a locked backup: this server's own password first, then ask
        pw, tried = backup_password() or os.environ.get("RITM_BACKUP_PW", ""), False
        while True:
            if pw:
                try:
                    blob = decrypt_backup(blob, pw)
                    break
                except ValueError as e:
                    if tried or not sys.stdin.isatty():
                        raise SystemExit("  " + str(e))
                    print("  " + str(e) if pw != backup_password() else "")
            if not sys.stdin.isatty():
                raise SystemExit("  This backup is locked. Run it in a terminal to type the backup password.")
            import getpass
            pw, tried = getpass.getpass("  Backup password (رمز پشتیبان): "), True
    path = io.BytesIO(blob)
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        if "data/projects.json" not in names:
            raise SystemExit("This is not a Ritm backup (no data/projects.json inside).")
        json.loads(z.read("data/projects.json").decode("utf-8"))          # must be valid before touching anything
        cur = os.path.join(DATA_DIR, "data", "projects.json")
        if os.path.exists(cur):
            keep = cur + ".before-restore-" + datetime.now().strftime("%Y%m%d-%H%M%S")
            shutil.copy2(cur, keep)
            print("  previous data kept:", keep)
        n = 0
        for name in names:
            if not ok.match(name) or ".." in name.split("/") or name.startswith("/"):
                continue
            if name.startswith("data/logo_"):
                target = os.path.join(BASE, name)
            elif name.startswith("files/"):
                target = os.path.join(FILES, name[6:])
            else:
                target = os.path.join(DATA_DIR, name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(name) as src, open(target + ".tmp", "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.replace(target + ".tmp", target)
            n += 1
    print(f"  restored {n} files")
    sec_log("restore", f"اطلاعات از فایل پشتیبان برگردانده شد ({n} فایل)", "server")


def _moved():
    """After the move this copy is only a signpost: no bot, no reminders — two copies would talk over each other."""
    if SERVER:
        return False
    try:
        return bool(load()["settings"].get("moved_to"))
    except Exception:  # noqa: BLE001
        return False


@app.post("/api/moved")
def moved_set():
    _local_only()
    if SERVER:
        raise PlanError("این گزینه برای نسخه دفتره.")
    url = str((request.get_json(force=True) or {}).get("url") or "").strip().rstrip("/")
    if url and not re.fullmatch(r"https?://[\w.\-]+(:\d+)?", url):
        raise PlanError("آدرس سرور درست نیست؛ مثل https://5.6.7.8")
    with _lock:
        db = load()
        db["settings"]["moved_to"] = url
        save(db)
    if url:
        remote.stop()
    elif load()["settings"]["remote"].get("enabled"):
        remote_start()                                  # back in the office: personal pages reachable again
    return jsonify(public_settings(load()["settings"]))


# ----------------------------------------------------------------- «از هر جا» (remote personal pages)
def _remote_on_url(url):
    """New tunnel address: every connected team member gets a «کارهای من» button inside Telegram."""
    with _lock:
        db = load()
        changed = False
        for mem in db["settings"].get("team") or []:
            if mem.get("chat_id") and not mem.get("me_token"):
                mem["me_token"] = _secrets.token_urlsafe(24)
                changed = True
        if changed:
            save(db)
    cfg = tg.config(db["settings"])
    if not cfg.get("token"):
        return
    for mem in db["settings"].get("team") or []:
        if not mem.get("chat_id"):
            continue
        try:
            tg.call(cfg, "setChatMenuButton", {"chat_id": mem["chat_id"], "menu_button": {
                "type": "web_app", "text": T("btn.menu"), "web_app": {"url": f"{url}/me/{mem['me_token']}"}}}, timeout=15)
        except tg.TgError:
            pass


def remote_start():
    if SERVER:
        return
    st = load()["settings"]
    remote.start(app, DATA_DIR, proxy=(st.get("telegram") or {}).get("proxy") or tg.AUTO.get("proxy") or "", on_url=_remote_on_url)


@app.get("/api/remote")
def remote_state():
    return jsonify({**remote.STATE, "enabled": bool(load()["settings"]["remote"].get("enabled"))})


@app.post("/api/remote")
def remote_set():
    _local_only()
    if SERVER:
        return jsonify({**remote.STATE, "enabled": True})
    on = bool((request.get_json(force=True) or {}).get("enabled"))
    with _lock:
        db = load()
        db["settings"]["remote"]["enabled"] = on
        save(db)
    if on:
        remote_start()
    else:
        remote.stop()
    return jsonify({**remote.STATE, "enabled": on})


@app.get("/api/reports")
def reports_list():
    db = load()
    return jsonify({"reports": (db["settings"].get("reports") or [])[:200]})


def _short_task(e):
    if e.get("code"):
        t = f"{agenda.KINDS[e['kind']][0]} {e['code']}"
    else:
        t = e["title"] if len(e["title"]) <= 26 else e["title"][:25] + "…"
    pn = re.sub(r"\(.*?\)", "", e["project"]).strip()
    return f"{t} · {pn}".translate(FA)


def team_message(db, mem, ds, slot):
    evs = agenda.all_events(db)
    tasks = agenda.member_tasks(evs, mem, ds, include_done=slot != "evening")
    d = parse_jdate(ds)
    tomorrow = agenda.member_tasks(evs, mem, fmt(d + timedelta(days=1))) if slot == "evening" else []
    if not tasks and not tomorrow:
        return None, []
    if not tasks:   # evening, everything ticked: just the preview of tomorrow
        lines = [T("daily.all_done_eve", name=mem["name"]), "", T("daily.tomorrow", day=engine.wd(d + timedelta(days=1)))]
        lines += [f"• {e['title']} · {e['project']}" for e in tomorrow[:15]]
        return "\n".join(lines).translate(FA), []
    head = T({"morning": "daily.morning", "now": "daily.now", "evening": "daily.evening"}[slot],
             name=mem["name"], date=f"{engine.wd(d)} {agenda.nice(d)}")
    lines = [head, ""]
    for i, e in enumerate(tasks[:20], 1):
        idea = f" — «{e['ctitle']}»" if e.get("ctitle") else ""
        lines.append(f"{i}. {e['title']}{idea} · {e['project']}")
    lines += ["", T("daily.hint")]
    if tomorrow:
        lines += ["", T("daily.tomorrow", day=engine.wd(d + timedelta(days=1)))] + [f"• {e['title']} · {e['project']}" for e in tomorrow[:15]]
    items = [[e["pid"], e["month"], e["key"], _short_task(e), bool(e["done"])] for e in tasks[:20]]
    return "\n".join(lines).translate(FA), items


def team_keyboard(items):
    rows = []
    for pid, month, key, label, done in items:
        if done:
            rows.append([(f"✔️ {label}", f"tk|{pid}|{month}|{key}|u")])
        else:
            rows.append([(f"✅ {label}", f"tk|{pid}|{month}|{key}|d"), ("⏰", f"tk|{pid}|{month}|{key}|l")])
    return tg.buttons(rows)


def send_team(cfg, db, mem, ds, slot):
    text, items = team_message(db, mem, ds, slot)
    if text and not items:
        tg.send_text(cfg, mem["chat_id"], None, text)
        return 0
    if not items:
        if slot == "now":
            tg.send_text(cfg, mem["chat_id"], None, T("daily.none", name=mem["name"]))
        return 0
    kb = team_keyboard(items)
    pub = remote.public_url()
    if pub and mem.get("me_token"):
        kb["inline_keyboard"].append([{"text": T("btn.my_page"), "web_app": {"url": f"{pub}/me/{mem['me_token']}"}}])
    r = tg.send_text(cfg, mem["chat_id"], None, text, kb)
    _remember_tasks_msg(mem["chat_id"], r, items, slot, kb["inline_keyboard"][len(items):])
    return len(items)


def _remember_tasks_msg(chat_id, r, items, slot, extra=None):
    with _tg_lock:
        msgs = {k: v for k, v in (INBOX_STATE.get("team_msgs") or {}).items() if v.get("exp", 0) > time.time()}
        msgs[f"{chat_id}:{r.get('message_id')}"] = {"items": items, "exp": time.time() + 4 * 86400, "slot": slot,
                                                   "extra": extra or []}
        INBOX_STATE["team_msgs"] = msgs
        _save_tg_state()


def _rec_keyboard(rec):
    kb = team_keyboard(rec["items"])
    kb["inline_keyboard"] += rec.get("extra") or []
    return kb


# ---- the manager's own tasks (roles nobody in the team holds) — same ✅ buttons as the team gets
def _mgr_chat(settings):
    bot = (settings.get("notify") or {}).get("bot") or {}
    if bot.get("enabled") and bot.get("provider") == "telegram" and str(bot.get("chat_id", "")).strip():
        return str(bot["chat_id"]).strip()
    return ""


def manager_tasks(db, ds, events=None, include_done=True):
    team = db["settings"].get("team") or []
    evs = agenda.all_events(db) if events is None else events
    return [e for e in evs if e["date"] == ds and e.get("key") and (include_done or not e.get("done"))
            and not any(agenda.is_mine(mem, e) for mem in team)]


def _mgr_items(tasks):
    return [[e["pid"], e["month"], e["key"], _short_task(e), bool(e["done"])] for e in tasks[:20]]


def _mgr_extra():
    return [[{"text": T("btn.open_ritm"), "url": SERVER_URL}]] if SERVER and SERVER_URL.startswith("https://") else []


def manager_digest(db, title, body):
    """Morning: the day's summary + «کارهای خودت» with ✅ buttons, in one message. False = send it the old way."""
    chat = _mgr_chat(db["settings"])
    cfg = tg.config(db["settings"])
    if not chat or not cfg["token"]:
        return False
    tasks = manager_tasks(db, fmt(agenda.today()))
    items = _mgr_items(tasks)
    text = f"{title}\n\n{body}"
    if items:
        text += "\n\n" + T("mgr.own_tasks")
    kb = team_keyboard(items) if items else {"inline_keyboard": []}
    extra = _mgr_extra()
    kb["inline_keyboard"] += extra
    try:
        r = tg.send_text(cfg, chat, None, text.translate(FA), kb if kb["inline_keyboard"] else None)
    except tg.TgError as e:
        print("manager digest:", e)
        return False
    if items:
        _remember_tasks_msg(chat, r, items, "mgr", extra)
    return True


def manager_evening(db, cfg, ds):
    chat = _mgr_chat(db["settings"])
    if not chat:
        return
    items = _mgr_items(manager_tasks(db, ds, include_done=False))
    if not items:
        return
    extra = _mgr_extra()
    kb = team_keyboard(items)
    kb["inline_keyboard"] += extra
    r = tg.send_text(cfg, chat, None, T("mgr.own_evening", n=len(items)).translate(FA), kb)
    _remember_tasks_msg(chat, r, items, "mgr-evening", extra)


def tg_sync_buttons():
    """A tick anywhere (web, a member's page, the bot) → every open «کارهای امروز» message in Telegram shows it."""
    with _tg_lock:
        msgs = {k: v for k, v in (INBOX_STATE.get("team_msgs") or {}).items() if v.get("exp", 0) > time.time()}
    if not msgs:
        return 0
    db = load()
    cfg = tg.config(db["settings"])
    if not cfg["token"]:
        return 0
    state = {}
    for rec in msgs.values():
        for pid, month, *_ in rec["items"]:
            if (pid, month) in state:
                continue
            p = _proj(db, pid)
            m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
            state[(pid, month)] = {e["key"]: bool(e.get("done")) for e in agenda.month_events(db, p, m)} if m else {}
    edits = []
    with _tg_lock:
        live = INBOX_STATE.get("team_msgs") or {}
        for k in msgs:
            rec = live.get(k)
            if not rec:
                continue
            dirty = False
            for it in rec["items"]:
                now = state.get((it[0], it[1]), {}).get(it[2])
                if now is not None and now != bool(it[4]):
                    it[4], dirty = now, True
            if dirty:
                edits.append((k, _rec_keyboard(rec)))
        if edits:
            _save_tg_state()
    for k, kb in edits:
        chat, mid = k.rsplit(":", 1)
        try:
            tg.edit_markup(cfg, chat, int(mid), kb)
        except (tg.TgError, ValueError) as e:
            print("tg sync:", e)
    return len(edits)


def _tg_sync_loop():
    while True:
        _TG_SYNC.wait()
        time.sleep(1.5)            # a burst of ticks → one round of edits
        _TG_SYNC.clear()
        try:
            tg_sync_buttons()
        except Exception as e:  # noqa: BLE001 — never let the loop die
            print("tg sync:", type(e).__name__, e)


def team_tick(now=None):
    """Morning: today's tasks to each member (with ✅ / ⏰ buttons). Evening: whatever is still unticked."""
    now = now or datetime.now()
    db = load()
    tn = db["settings"].get("team_notify") or {}
    team = [x for x in db["settings"].get("team") or [] if x.get("chat_id")]
    cfg = tg.config(db["settings"])
    if not tn.get("enabled", True) or not cfg["token"] or not (team or _mgr_chat(db["settings"])):
        return
    mo, ev = int(tn.get("morning", 9)), int(tn.get("evening", 18))
    slot = "evening" if now.hour >= ev else "morning" if now.hour >= mo else None
    if not slot:
        return
    ds = fmt(agenda.today())
    if slot == "evening" and _mgr_chat(db["settings"]):
        k = f"evening:__mgr:{ds}"
        with _tg_lock:
            done_before = k in (INBOX_STATE.get("team_sent") or {})
        if not done_before:
            try:
                manager_evening(db, cfg, ds)
            except tg.TgError as e:
                print("manager evening:", e)
            with _tg_lock:
                INBOX_STATE.setdefault("team_sent", {})[k] = datetime.now().isoformat(timespec="seconds")
                _save_tg_state()
    for mem in team:
        k = f"{slot}:{mem['id']}:{ds}"
        with _tg_lock:
            if k in (INBOX_STATE.get("team_sent") or {}):
                continue
        try:
            send_team(cfg, db, mem, ds, slot)
        except tg.TgError as e:
            print("team message:", mem.get("name"), e)
            continue
        with _tg_lock:
            sent = INBOX_STATE.setdefault("team_sent", {})
            sent[k] = datetime.now().isoformat(timespec="seconds")
            if len(sent) > 400:
                for old in sorted(sent, key=sent.get)[:100]:
                    sent.pop(old, None)
            _save_tg_state()


def _event_of(db, p, m, key):
    if p and p.get("id") == IN_PID:
        return next((e for e in agenda.internal_events(db) if e["key"] == key), None)
    return next((e for e in agenda.month_events(db, p, m) if e["key"] == key), None)


def team_callback(cfg, cb, parts, chat, msg):
    st = INBOX_STATE
    db = load()
    mem = _member_by_chat(db, chat.get("id"))
    is_mgr = str(chat.get("id")) == _mgr_chat(db["settings"])
    if not mem and not is_mgr:                       # only the team (in their own chat) and the manager tick work
        tg.answer_callback(cfg, cb["id"], T("pop.t_not_you"))
        return
    who = mem["name"] if mem else "مدیر"
    _, pid, month, key, act = parts
    p = _pj(db, pid)
    m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
    e = _event_of(db, p, m, key) if m else None
    if not e:
        tg.answer_callback(cfg, cb["id"], T("pop.t_gone"))
        return
    if mem and not is_mgr and not _is_sup(mem) and not agenda.is_mine(mem, e):
        tg.answer_callback(cfg, cb["id"], T("pop.t_not_yours"))
        return
    label = _short_task(e)
    if parts[0] == "tk" and act in ("d", "u"):
        with _lock:
            db = load()
            p = _pj(db, pid)
            m = next(x for x in p["months"] if x["month"] == month)
            _set_done(m, [key], act == "d", who)
            save(db)
        tg.answer_callback(cfg, cb["id"], T("pop.t_done") if act == "d" else T("pop.t_undone"))
        rec = (st.get("team_msgs") or {}).get(f"{chat['id']}:{msg.get('message_id')}")
        if rec:
            for it in rec["items"]:
                if it[0] == pid and it[1] == month and it[2] == key:
                    it[4] = act == "d"
            tg.edit_markup(cfg, chat["id"], msg.get("message_id"), _rec_keyboard(rec))
            if act == "d" and all(it[4] for it in rec["items"]) and not rec.get("cheered"):
                rec["cheered"] = True
                tg.send_text(cfg, chat["id"], None, T("daily.cheer"))
            _save_tg_state()
        return
    if parts[0] == "tk" and act == "l":
        tg.answer_callback(cfg, cb["id"])
        tg.send_text(cfg, chat["id"], None, T("late.ask", task=label),
                     tg.buttons([[(T("late.b1"), f"tl|{pid}|{month}|{key}|1"), (T("late.b2"), f"tl|{pid}|{month}|{key}|2"),
                                  (T("late.b3"), f"tl|{pid}|{month}|{key}|3")],
                                 [(T("late.b0"), f"tl|{pid}|{month}|{key}|7")]]))
        return
    if parts[0] == "tl":
        days = to_int(act, 0)
        d0 = parse_jdate(e["date"])
        to = ""
        if days:
            nd = d0 + timedelta(days=days)
            if reflow.no_friday(key) and engine.is_friday(nd):
                nd += timedelta(days=1)
            to = fmt(nd)
        with _lock:
            db = load()
            p = _pj(db, pid)
            m = next(x for x in p["months"] if x["month"] == month)
            m.setdefault("delays", {})[key] = {"by": who, "at": datetime.now().isoformat(timespec="seconds"),
                                              "days": days, "from": e["date"], "to": to, "title": e["title"],
                                              "resolved": False}
            if pid == IN_PID and to:
                _in_move(db, key, to, who)
            save(db)
        tg.answer_callback(cfg, cb["id"], T("pop.t_late"))
        when = {0: "زمانش هنوز معلوم نیست", 1: "یک روز", 2: "دو روز", 3: "سه روز"}.get(days, f"{days} روز")
        tg.edit_markup(cfg, chat["id"], msg.get("message_id"), tg.buttons([[(T("late.done_btn", when=when), "noop")]]))
        tg.send_text(cfg, chat["id"], None, T("late.moved") if pid == IN_PID and to else T("late.told"))
        NOTIFIER.deliver(load()["settings"], T("mgr.late_title", who=who, task=e["title"], when=when),
                         T("mgr.late_body", project=e["project"], month=month), NOTIFIER.url(""))
        return


_TITLE_RE = re.compile(r"^(?:/title(?:@\w+)?\s+)?([0-9۰-۹]{4})\s*[:：\-–—]?\s+(.{2,})$", re.S)


def _title_targets(db, code):
    today = fmt(agenda.today() - timedelta(days=10))
    out = []
    for p in db["projects"]:
        for m in p["months"]:
            if m["month"] == engine.cmonth(code) and 1 <= engine.cnum(code) <= int(m.get("contents") or p["contents"]) \
                    and m["summary"]["last_publish"]["date"] >= today:
                out.append((p, m))
    return out


def _save_title(pid, month, code, title):
    with _lock:
        db = load()
        p = _proj(db, pid)
        m = next((x for x in (p or {"months": []})["months"] if x["month"] == month), None)
        if not m:
            return None
        m.setdefault("titles", {})[code] = title[:140]
        save(db)
        return p


def team_private(cfg, chat, msg, text, reply):
    """Private chat with a team member: join code, /tasks, and content titles («0703: عنوان»)."""
    st = INBOX_STATE
    mm = re.match(r"^/start\s+(T\S+)", text)
    if mm:
        code = (st.get("codes") or {}).get(mm[1])
        if not code or code["kind"] != "team" or code["exp"] < time.time():
            reply(T("team.link_expired"))
            return True
        with _lock:
            db = load()
            mem = _member(db, code["pid"])
            if not mem:
                reply(T("team.gone"))
                return True
            mem.update(chat_id=str(chat["id"]), tg_name=tg.user_name(msg.get("from")),
                       joined_at=datetime.now().isoformat(timespec="seconds"))
            save(db)
            hour = db["settings"]["team_notify"].get("morning", 9)
            eve = db["settings"]["team_notify"].get("evening", 18)
        st["codes"].pop(mm[1], None)
        reply(T("team.welcome", name=mem["name"], hour=hour, eve=eve).translate(FA))
        send_team(cfg, load(), mem, fmt(agenda.today()), "now")
        return True
    db = load()
    mem = _member_by_chat(db, chat["id"])
    if not mem:
        return False
    if re.match(r"^/(tasks|today)\b|^/start$", text) or text in ("کارها", "کارهای امروز"):
        send_team(cfg, db, mem, fmt(agenda.today()), "now")
        return True
    t = _TITLE_RE.match(text)
    if t:
        code, title = t[1].translate(engine._FA_DIGITS), re.sub(r"\s+", " ", t[2]).strip()
        targets = _title_targets(db, code)
        if not targets:
            reply(T("title.not_found", code=code).translate(FA))
        elif len(targets) == 1:
            p, m = targets[0]
            _save_title(p["id"], m["month"], code, title)
            reply(T("title.saved", code=code, project=p["name"], title=title).translate(FA))
        else:
            with _tg_lock:
                st.setdefault("title_pending", {})[str(chat["id"])] = {"code": code, "title": title, "exp": time.time() + 3600}
                _save_tg_state()
            reply(T("title.which", code=code).translate(FA),
                  tg.buttons([[(p["name"], f"tt|{p['id']}|{m['month']}")] for p, m in targets[:8]]))
        return True
    if text.startswith("/"):
        reply(T("team.help").translate(FA))
        return True
    return False


def title_callback(cfg, cb, parts, chat, msg):
    pend = (INBOX_STATE.get("title_pending") or {}).pop(str(chat.get("id")), None)
    if not pend or pend.get("exp", 0) < time.time():
        tg.answer_callback(cfg, cb["id"], T("pop.title_again"))
        return
    p = _save_title(parts[1], parts[2], pend["code"], pend["title"])
    tg.answer_callback(cfg, cb["id"], T("pop.saved"))
    tg.edit_markup(cfg, chat["id"], msg.get("message_id"), None)
    if p:
        tg.send_text(cfg, chat["id"], None, T("title.saved", code=pend["code"], project=p["name"], title=pend["title"]).translate(FA))
    _save_tg_state()


@app.post("/api/projects/<pid>/telegram/code")
def tg_link_code(pid):
    db = load()
    p = find(db, pid)
    try:
        bot = INBOX_STATE.get("me") or tg.me(tg.config(db["settings"])).get("username", "")
    except tg.TgError as e:
        return jsonify({"ok": False, "error": str(e)})
    code = new_code("link", pid)
    short = re.sub(r"\(.*?\)", "", p["name"]).strip()
    return jsonify({"ok": True, "bot": bot, "code": code, "startgroup": f"https://t.me/{bot}?startgroup={code}",
                    "cmd": f"/link {short}"})


@app.post("/api/telegram/pair-notify")
def tg_pair_notify():
    db = load()
    try:
        bot = INBOX_STATE.get("me") or tg.me(tg.config(db["settings"])).get("username", "")
    except tg.TgError as e:
        return jsonify({"ok": False, "error": str(e)})
    return jsonify({"ok": True, "bot": bot, "url": f"https://t.me/{bot}?start={new_code('notify')}"})


@app.post("/api/projects/<pid>/months/<month>/approval")
def set_approval(pid, month):
    b = request.get_json(force=True)
    action = b.get("action")
    now = datetime.now().isoformat(timespec="seconds")
    if action == "approve":
        p, m = _set_approval(pid, month, status="approved", by="ثبت دستی", at=now)
    elif action == "resolve":
        p, m = _set_approval(pid, month, resolved=True, resolved_at=now)
    else:
        raise PlanError("عملیات نامعتبره.")
    if not p:
        raise PlanError("این ماه پیدا نشد.")
    return jsonify(project_view(load(), find(load(), pid)))


@app.get("/api/telegram/me")
def tg_me():
    st = load()["settings"]
    try:
        r = tg.me(tg.config(st))
        return jsonify({"ok": True, "username": r.get("username"), "name": r.get("first_name"),
                        "proxy": tg.effective_proxy(tg.config(st)), "auto_proxy": bool(tg.AUTO["proxy"])})
    except tg.TgError as e:
        return jsonify({"ok": False, "error": str(e)})


@app.get("/api/telegram/topics")
def tg_topics():
    st = load()["settings"]
    try:
        cfg = tg.config(st)
        bot = tg.me(cfg)
        with _tg_lock:
            topics = tg.known_topics(INBOX_STATE)
        return jsonify({"ok": True, "username": bot.get("username"), "topics": topics, "inbox": INBOX})
    except tg.TgError as e:
        return jsonify({"ok": False, "error": str(e), "topics": []})


@app.put("/api/projects/<pid>/telegram")
def tg_link(pid):
    b = request.get_json(force=True)
    with _lock:
        db = load()
        p = find(db, pid)
        cid = str(b.get("chat_id") or "").strip()
        if not re.fullmatch(r"-?\d+", cid):
            raise PlanError("شناسه گروه نامعتبره.")
        th = b.get("thread_id")
        th = to_int(th, 0) or None
        old_link = dict(p.get("telegram") or {})
        p["telegram"] = {
            "chat_id": cid, "chat_title": str(b.get("chat_title") or "").strip(),
            "thread_id": th, "topic_name": str(b.get("topic_name") or "").strip(),
            "auto": b.get("auto") if b.get("auto") in AUTO_MODES else "day0",
            "approval": bool(b.get("approval", (p.get("telegram") or {}).get("approval", False))),
            "include_reports": bool(b.get("include_reports", False)),
            "include_meetings": bool(b.get("include_meetings", True)),
            "linked_at": (p.get("telegram") or {}).get("linked_at") or datetime.now().isoformat(timespec="seconds"),
            "linked_day": (p.get("telegram") or {}).get("linked_day") or fmt(agenda.today()),
        }
        old = old_link
        if "edit_thread" not in b:                            # form didn't touch it -> keep (it may have been set via /edits)
            b = {**b, "edit_thread": old.get("edit_thread") if str(old.get("chat_id")) == cid else None,
                 "edit_topic": old.get("edit_topic", "")}
        et = to_int(b.get("edit_thread"), 0) or None          # the topic where finished edits are posted (None = off)
        if et:
            p["telegram"].update(edit_thread=et, edit_topic=str(b.get("edit_topic") or "").strip()[:80]
                                 or tg.topic_name(INBOX_STATE, cid, et))
        tp = _clean_topics(b["topics"]) if "topics" in b else \
            (old.get("topics") if str(old.get("chat_id")) == cid else None)    # form didn't send it -> keep
        if tp:
            p["telegram"]["topics"] = tp
        save(db)
        return jsonify(project_view(db, p))


def _clean_topics(raw):
    """{kind: thread} -> only known kinds; 0 = the group's General; a missing kind follows the main topic."""
    out = {}
    if isinstance(raw, dict):
        for k, _ in TOPIC_KINDS:
            v = raw.get(k)
            if v is None or v == "":
                continue
            n = to_int(v, -1)
            if n >= 0:
                out[k] = n
    return out


@app.delete("/api/projects/<pid>/telegram")
def tg_unlink(pid):
    with _lock:
        db = load()
        p = find(db, pid)
        p.pop("telegram", None)
        save(db)
        return jsonify(project_view(db, p))


@app.post("/api/projects/<pid>/telegram/test")
def tg_test(pid):
    db = load()
    p = find(db, pid)
    b = request.get_json(silent=True) or {}
    link = {**(p.get("telegram") or {}), **{k: v for k, v in b.items() if v not in (None, "")}}
    if not link.get("chat_id"):
        raise PlanError("اول گروه و تاپیک رو انتخاب کنین.")
    main = to_int(link.get("thread_id"), 0) or None
    tp = _clean_topics(b["topics"]) if isinstance(b.get("topics"), dict) else (link.get("topics") or {})
    if str(link.get("chat_id")) != str((p.get("telegram") or {}).get("chat_id")) and "topics" not in b:
        tp = {}
    where = {}                                              # thread -> the kinds that go there
    for k, lbl in TOPIC_KINDS:
        th = (int(tp[k]) or None) if k in tp else main
        where.setdefault(th, []).append(lbl)
    cfg = tg.config(db["settings"])
    bad = []
    for th, kinds in where.items():
        txt = T("setup.test", project=p["name"])
        if len(where) > 1:
            txt += "\n" + T("setup.test_here", kinds="، ".join(kinds))
        try:
            r = tg.send_text(cfg, link["chat_id"], th, txt)
            _ephemeral(cfg, link["chat_id"], (r or {}).get("message_id"), after=120)
        except tg.TgError as e:
            bad.append(f"{'، '.join(kinds)}: {e}")
    if bad:
        return jsonify({"ok": False, "error": " — ".join(bad)})
    return jsonify({"ok": True, "n": len(where)})


@app.post("/api/projects/<pid>/months/<month>/send-calendar")
def tg_send_calendar(pid, month):
    r = send_calendar(pid, month, "manual")
    return jsonify({"result": r, "project": project_view(load(), find(load(), pid))})


with _lock:
    migrate(load())

@app.post("/api/shutdown")
def shutdown():
    if SERVER:
        return jsonify(error="ریتم روی سرور همیشه روشن می‌مونه."), 403
    _local_only()
    """Quit the app (settings › «بستن برنامه», or Ritm.exe --stop). Local requests only."""
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return jsonify(error="فقط از روی همین کامپیوتر"), 403
    remote.stop()
    threading.Timer(0.4, lambda: os._exit(0)).start()
    return jsonify(ok=True)


def _cli():
    """python3 app.py --set-password | --restore backup.zip"""
    if "--set-password" in sys.argv:
        import getpass
        if sys.stdin.isatty():
            a = getpass.getpass("  Manager password (at least 8 characters): ")
            b = getpass.getpass("  Again: ")
        else:
            a = b = sys.stdin.readline().rstrip("\n")
        if a != b:
            raise SystemExit("  The two passwords were different. Try again.")
        if len(a) < 8:
            raise SystemExit("  The password must be at least 8 characters. Try again.")
        set_password(a)
        with _lock:
            db = load()
            db["settings"]["devices"] = []              # a new password signs every device out
            save(db)
        print("  Password saved. Every device must sign in again.")
        sec_log("password", "رمز مدیر روی سرور عوض شد؛ همه دستگاه‌ها خارج شدند", "server")
        sys.exit(0)
    if "--login-code" in sys.argv:
        code = make_rescue_code()
        sec_log("rescue-code", "کد ورود یک‌بار مصرف روی خود سرور ساخته شد", "server")
        print(f"\n  One-time sign-in code (10 minutes):   {code}\n  Type it on the sign-in page instead of the Telegram code.\n")
        sys.exit(0)
    if "--backup-password" in sys.argv:
        import getpass
        if sys.stdin.isatty():
            a = getpass.getpass("  Backup password (at least 8 characters; keep it somewhere safe): ")
            b = getpass.getpass("  Again: ")
        else:
            a = b = sys.stdin.readline().rstrip("\n")
        if a != b:
            raise SystemExit("  The two passwords were different. Try again.")
        if len(a) < 8:
            raise SystemExit("  The password must be at least 8 characters. Try again.")
        set_backup_password(a)
        sec_log("backup-lock", "رمز پشتیبان روی سرور تنظیم شد", "server")
        print("  Backup password saved. Backups sent to Telegram are locked with it from tonight.")
        sys.exit(0)
    if "--restore" in sys.argv:
        i = sys.argv.index("--restore")
        if i + 1 >= len(sys.argv):
            raise SystemExit("Give the backup file path.")
        restore_backup(sys.argv[i + 1])
        with _lock:
            migrate(load())
        sys.exit(0)


if __name__ == "__main__":
    import socket
    import webbrowser
    _cli()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", 8000))
    if sys.stdout is None or sys.stderr is None:          # started hidden (pythonw / autostart)
        _log = open(os.path.join(BASE, "data", "server.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or _log
        sys.stderr = sys.stderr or _log
    with socket.socket() as _s:                            # already running (e.g. autostart)? just open it
        _s.settimeout(0.5)
        if _s.connect_ex(("127.0.0.1", port)) == 0:
            print(f"Platform is already running: http://127.0.0.1:{port}")
            if os.environ.get("OPEN_BROWSER"):
                webbrowser.open(f"http://127.0.0.1:{port}")
            sys.exit(0)
    if os.environ.get("OPEN_BROWSER"):
        threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
        print(f"\n  Platform is running:  http://127.0.0.1:{port}\n  Keep this window open. Close it to stop.\n")
    NOTIFIER.run_forever()
    threading.Thread(target=_tg_sync_loop, daemon=True, name="tg-sync").start()
    start_inbox()
    import atexit
    import signal
    atexit.register(remote.stop)
    for _sig in ("SIGTERM", "SIGHUP", "SIGBREAK"):
        if hasattr(signal, _sig):
            try:
                signal.signal(getattr(signal, _sig), lambda *_: (remote.stop(), os._exit(0)))
            except (ValueError, OSError):
                pass
    if SERVER:
        if not has_password():
            print("\n  !! No manager password yet:  sudo ritm password\n")
        print(f"  Ritm server:  {SERVER_URL}")
        # Telegram «کارهای من» button for every connected member points at the permanent address
        threading.Timer(15, lambda: _remote_on_url(SERVER_URL)).start()
    elif load()["settings"]["remote"].get("enabled") and not _moved():
        remote_start()
    if SERVER:
        try:
            from waitress import serve                     # a real web server for the always-on VPS (bundled in vendor/)
            print(f"  waitress on {host}:{port}")
            serve(app, host=host, port=port, threads=32, ident=None, channel_timeout=120,
                  max_request_body_size=40 * 1024 * 1024)
            sys.exit(0)
        except ImportError:
            pass
    app.run(host=host, port=port, debug=False, threaded=True)
