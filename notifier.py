"""
Proactive notifications:
  • the planning day of every project (10 days before the last publish) -> "build next month"
  • the day the next month should already have started (late)
  • capacity conflicts in the coming weeks
  • an optional morning digest of the day
Channels: desktop notification (Windows toast / macOS / Linux) and a Telegram or Bale bot.
"""
import base64
import json
import os
import platform
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

import agenda
from texts import t as T
import engine
from engine import fmt, parse_jdate

BOT_API = {"telegram": "https://api.telegram.org", "bale": "https://tapi.bale.ai"}
BOT_LABEL = {"telegram": "تلگرام", "bale": "بله"}
APP_TITLE = "ریتم"


# ----------------------------------------------------------------- channels
def _xml(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def desktop(title, body, url=None):
    """Show a native notification. Returns (ok, error)."""
    system = platform.system()
    try:
        if system == "Windows":
            launch = f' activationType="protocol" launch="{_xml(url)}"' if url else ""
            action = (f'<actions><action content="باز کردن" activationType="protocol" arguments="{_xml(url)}"/></actions>'
                      if url else "")
            xml = (f'<toast{launch}><visual><binding template="ToastGeneric"><text>{_xml(title)}</text>'
                   f'<text>{_xml(body)}</text></binding></visual>{action}</toast>')
            ps = (
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null\n"
                "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null\n"
                "$x = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
                f"$x.LoadXml(@'\n{xml}\n'@)\n"
                "$t = New-Object Windows.UI.Notifications.ToastNotification $x\n"
                "$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'\n"
                "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show($t)\n"
            )
            enc = base64.b64encode(ps.encode("utf-16-le")).decode()
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                                "-EncodedCommand", enc], capture_output=True, timeout=25,
                               creationflags=0x08000000)
            if r.returncode != 0:
                return False, (r.stderr or b"").decode("utf-8", "ignore")[-300:] or "PowerShell error"
            return True, ""
        if system == "Darwin":
            q = lambda s: str(s).replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(["osascript", "-e", f'display notification "{q(body)}" with title "{q(title)}"'],
                           capture_output=True, timeout=15, check=True)
            return True, ""
        r = subprocess.run(["notify-send", "-a", APP_TITLE, title, body], capture_output=True, timeout=15)
        return (r.returncode == 0), ("" if r.returncode == 0 else "notify-send failed")
    except FileNotFoundError:
        return False, "اعلان دسکتاپ روی این سیستم پشتیبانی نمی‌شه."
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:300]


PROXY = {"telegram": ""}   # set from settings (telegram.proxy) before each use


def _bot_call(provider, token, method, payload=None, timeout=15):
    url = f"{BOT_API[provider]}/bot{token}/{method}"
    data = json.dumps(payload or {}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    import telegram_bot
    opener = telegram_bot._opener(PROXY["telegram"] if provider == "telegram" else "")
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def bot_send(cfg, text):
    provider, token, chat = cfg.get("provider", "bale"), cfg.get("token", ""), str(cfg.get("chat_id", "")).strip()
    if provider not in BOT_API or not token or not chat:
        return False, "توکن ربات یا شناسه چت تنظیم نشده."
    try:
        j = _bot_call(provider, token, "sendMessage", {"chat_id": chat, "text": text})
        return (True, "") if j.get("ok") else (False, j.get("description") or "ارسال ناموفق بود")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("description")
        except Exception:  # noqa: BLE001
            msg = None
        return False, msg or f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return False, f"اتصال به {BOT_LABEL.get(provider, provider)} برقرار نشد ({type(e).__name__})."


def send_bot(settings, bot, text):
    """Telegram goes through the one shared Telegram bot (auto proxy included); Bale uses its own token."""
    if bot.get("provider") == "telegram":
        import telegram_bot
        if not str(bot.get("chat_id", "")).strip():
            return False, "حساب تلگرام هنوز وصل نشده."
        try:
            telegram_bot.send_text(telegram_bot.config(settings), bot["chat_id"], None, text)
            return True, ""
        except telegram_bot.TgError as e:
            return False, str(e)
    return bot_send(bot, text)


def bot_detect_chats(provider, token):
    """Return chats that recently messaged the bot (to find the chat id without guessing)."""
    if provider not in BOT_API or not token:
        return False, "توکن ربات رو وارد کنین.", []
    try:
        j = _bot_call(provider, token, "getUpdates", {"limit": 50})
    except Exception as e:  # noqa: BLE001
        return False, f"اتصال به {BOT_LABEL.get(provider, provider)} برقرار نشد ({type(e).__name__}).", []
    if not j.get("ok"):
        return False, j.get("description") or "توکن نامعتبره.", []
    chats = {}
    for u in j.get("result", []):
        msg = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        c = msg.get("chat") or {}
        if c.get("id") is not None:
            name = c.get("title") or " ".join(x for x in [c.get("first_name"), c.get("last_name")] if x) or c.get("username") or ""
            chats[str(c["id"])] = name
    return True, "", [{"id": k, "name": v} for k, v in chats.items()]


# ----------------------------------------------------------------- state
class Notifier:
    def __init__(self, base_dir, load_db, port_getter, extra=None):
        self.extra = extra
        self.digest_hook = None   # app: the morning summary as one Telegram message with ✅ buttons
        self.path = os.path.join(base_dir, "data", "notify_state.json")
        self.load_db = load_db
        self.port = port_getter
        self._lock = threading.Lock()

    def state(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, ValueError):
            return {"sent": {}, "log": []}

    def _save(self, st):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def url(self, path=""):
        return f"http://127.0.0.1:{self.port()}/{path}"

    def deliver(self, settings, title, body, url=None, record=True):
        fa = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
        title, body = title.translate(fa), body.translate(fa)
        n = settings.get("notify") or {}
        results = {}
        if n.get("desktop", True):
            results["desktop"] = desktop(title, body, url)
        bot = n.get("bot") or {}
        PROXY["telegram"] = (settings.get("telegram") or {}).get("proxy", "")
        if bot.get("enabled"):
            results["bot"] = send_bot(settings, bot, f"{title}\n\n{body}")
        if record:
            with self._lock:
                st = self.state()
                st.setdefault("log", []).insert(0, {
                    "at": datetime.now().isoformat(timespec="seconds"), "title": title, "body": body,
                    "results": {k: {"ok": v[0], "error": v[1]} for k, v in results.items()}})
                st["log"] = st["log"][:30]
                self._save(st)
        return results

    # ------------------------------------------------------------- what is due
    def due(self, db, now=None):
        """List of (key, title, body, url) that should be sent now."""
        now = now or datetime.now()
        n = db["settings"].get("notify") or {}
        today = agenda.today()
        ts = fmt(today)
        out = []
        for p in db["projects"]:
            if not p["months"]:
                continue
            last = p["months"][-1]
            nm = f"{int(last['month']) + 1:02d}"
            plan = last["summary"]["planning"]["date"]
            nstart = last["summary"]["next_start"]["date"]
            if ts >= nstart:
                out.append((f"late:{p['id']}:{nm}", T("mgr.late_month_title", month=nm, project=p["name"]),
                            T("mgr.late_month_body", date=agenda.nice(parse_jdate(nstart))),
                            self.url(f"?make={p['id']}")))
            elif ts >= plan:
                out.append((f"plan:{p['id']}:{nm}", T("mgr.plan_title", month=nm, project=p["name"]),
                            T("mgr.plan_body", date=agenda.nice(parse_jdate(nstart))),
                            self.url(f"?make={p['id']}")))
        events = agenda.all_events(db)
        horizon = fmt(today + timedelta(days=21))
        for c in agenda.conflicts(db, events):
            if ts <= c["date"] <= horizon:
                key = f"conflict:{c['date']}:{c['kind']}:{'|'.join(sorted(i['pid'] for i in c['items']))}"
                out.append((key, T("mgr.conflict_title"),
                            f"{agenda.nice(parse_jdate(c['date']))} ({c['weekday']}): {c['text']}",
                            self.url(f"?day={c['date']}")))
        if n.get("digest", True) and now.hour >= int(n.get("digest_hour", 8)):
            lines = agenda.day_digest(db, today, events)
            if lines:
                out.append((f"digest:{ts}", T("mgr.digest_title", date=f"{engine.wd(today)} {agenda.nice(today)}"),
                            "\n".join(lines), self.url("")))
        return out

    def tick(self):
        db = self.load_db()
        with self._lock:
            st = self.state()
        pending = [d for d in self.due(db) if d[0] not in st.get("sent", {})]
        for key, title, body, url in pending:
            hooked = False
            if key.startswith("digest:") and self.digest_hook:
                try:
                    hooked = self.digest_hook(db, title, body)
                except Exception as e:  # noqa: BLE001
                    print("digest hook:", e)
            if hooked:
                with self._lock:
                    st = self.state()
                    st.setdefault("log", []).insert(0, {"at": datetime.now().isoformat(timespec="seconds"),
                                                        "title": title, "body": body,
                                                        "results": {"bot": {"ok": True, "error": ""}}})
                    st["log"] = st["log"][:30]
                    self._save(st)
            else:
                self.deliver(db["settings"], title, body, url)   # failures stay visible in the log
            if True:
                with self._lock:
                    st = self.state()
                    st.setdefault("sent", {})[key] = datetime.now().isoformat(timespec="seconds")
                    cutoff = (datetime.now() - timedelta(days=120)).isoformat()
                    st["sent"] = {k: v for k, v in st["sent"].items() if v >= cutoff}
                    self._save(st)

    def run_forever(self, interval=120):
        def loop():
            time.sleep(8)
            while True:
                try:
                    self.tick()
                except Exception as e:  # noqa: BLE001
                    print("notifier:", e)
                if self.extra:
                    try:
                        self.extra()
                    except Exception as e:  # noqa: BLE001
                        print("auto-send:", e)
                time.sleep(interval)
        threading.Thread(target=loop, daemon=True, name="notifier").start()
