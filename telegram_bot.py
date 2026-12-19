"""
Telegram integration: each project can be linked to a group (and a forum topic inside it);
the month's content calendar is posted there as a message, with a button to the client's page.
"""
import json
import mimetypes
import os
import socket
import time
import urllib.error
import urllib.request
import uuid

API = os.environ.get("TELEGRAM_API", "https://api.telegram.org")   # override only for testing


# ----------------------------------------------------------------- config
def config(settings):
    """Token + proxy. Falls back to the notification bot token when that bot is a Telegram bot."""
    tg = settings.get("telegram") or {}
    token = (tg.get("token") or "").strip()
    nb = (settings.get("notify") or {}).get("bot") or {}
    if not token and nb.get("provider") == "telegram":
        token = (nb.get("token") or "").strip()
    return {"token": token, "proxy": (tg.get("proxy") or "").strip()}


def _opener(proxy):
    if proxy:
        if "://" not in proxy:
            proxy = "http://" + proxy
        return urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener()        # uses system / environment proxy settings


class TgError(Exception):
    pass


# ----------------------------------------------------------------- automatic proxy
# Telegram is filtered in Iran. Most VPN clients either set the system proxy (urllib picks that up)
# or open a local HTTP/mixed port. If a direct call fails and no proxy is configured, we look for
# such a port and use it — the user never has to know what a proxy is.
PROXY_PORTS = [10809, 2080, 2081, 7890, 12334, 10811, 1087, 8118, 8080, 8889, 9090, 20171, 7897]
AUTO = {"proxy": "", "checked": 0.0}


def _port_open(port):
    with socket.socket() as s:
        s.settimeout(0.25)
        return s.connect_ex(("127.0.0.1", port)) == 0


def detect_proxy(token):
    for port in PROXY_PORTS:
        if not _port_open(port):
            continue
        url = f"http://127.0.0.1:{port}"
        try:
            req = urllib.request.Request(f"{API}/bot{token}/getMe")
            with _opener(url).open(req, timeout=6) as r:
                if json.loads(r.read().decode()).get("ok") is not None:
                    return url
        except urllib.error.HTTPError:
            return url                      # Telegram answered (e.g. 401) -> the route works
        except Exception:  # noqa: BLE001
            continue
    return ""


def effective_proxy(cfg):
    return cfg.get("proxy") or AUTO["proxy"]


def call(cfg, method, params=None, files=None, timeout=30, _retry=True):
    if not cfg.get("token"):
        raise TgError("توکن ربات تلگرام تنظیم نشده. از تنظیمات > تلگرام وارد کنین.")
    url = f"{API}/bot{cfg['token']}/{method}"
    params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    if files:
        boundary = uuid.uuid4().hex
        body = bytearray()
        for k, v in params.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n").encode()
            body += str(v).encode("utf-8") + b"\r\n"
        for field, (fname, data) in files.items():
            ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{fname}\"\r\n"
                     f"Content-Type: {ctype}\r\n\r\n").encode()
            body += data + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(url, data=bytes(body),
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        req = urllib.request.Request(url, data=json.dumps(params).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with _opener(effective_proxy(cfg)).open(req, timeout=timeout) as r:
            j = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode())
        except Exception:  # noqa: BLE001
            raise TgError(f"خطای تلگرام (HTTP {e.code}).")
    except Exception as e:  # noqa: BLE001
        if _retry and not cfg.get("proxy") and time.time() - AUTO["checked"] > 45:
            AUTO["checked"] = time.time()
            before, AUTO["proxy"] = AUTO["proxy"], ""
            found = detect_proxy(cfg["token"])
            AUTO["proxy"] = found
            if found or before:                       # retry through the new route (or directly)
                return call(cfg, method, params, files, timeout, _retry=False)
        if cfg.get("proxy"):
            raise TgError(f"پراکسی تنظیم‌شده ({cfg['proxy']}) جواب نمی‌دهد. اون رو از تنظیمات › تلگرام › پیشرفته "
                          f"پاک کنین تا برنامه خودش راه اتصال رو پیدا کنه. ({type(e).__name__})")
        raise TgError("اتصال به تلگرام برقرار نشد. فیلترشکن رو روشن کنین؛ برنامه خودش راه اتصال رو پیدا می‌کنه. "
                      f"({type(e).__name__})")
    if not j.get("ok"):
        raise TgError(_fa_error(j.get("description") or "درخواست تلگرام ناموفق بود."))
    return j["result"]


def _fa_error(desc):
    d = desc.lower()
    if "unauthorized" in d:
        return "توکن ربات نامعتبره."
    if "chat not found" in d:
        return "گروه پیدا نشد؛ مطمئن بشین ربات عضو گروه‌ست."
    if "thread not found" in d or "topic" in d and "not found" in d:
        return "تاپیک پیدا نشد؛ شاید حذف یا بسته شده باشه. دوباره اتصال رو انجام بدین."
    if "not enough rights" in d or "have no rights" in d:
        return "ربات اجازه ارسال پیام در این گروه/تاپیک رو نداره. ربات رو ادمین کنین."
    if "bot was kicked" in d or "not a member" in d:
        return "ربات از گروه حذف شده."
    if "conflict" in d and "webhook" in d:
        return "برای این ربات webhook فعاله؛ از یک ربات جداگانه استفاده کنین."
    return desc


def me(cfg):
    return call(cfg, "getMe", timeout=15)


def discover_topics(cfg):
    """Groups/topics seen in recent updates (Telegram has no 'list topics' API)."""
    updates = call(cfg, "getUpdates", {"limit": 100, "allowed_updates": None}, timeout=20)
    found, names = {}, {}

    def remember(chat, thread_id, name=None):
        if chat.get("type") not in ("group", "supergroup"):
            return
        key = (str(chat["id"]), thread_id)
        item = found.setdefault(key, {
            "chat_id": str(chat["id"]), "chat_title": chat.get("title") or "",
            "is_forum": bool(chat.get("is_forum")), "thread_id": thread_id, "topic_name": ""})
        if name:
            item["topic_name"] = name
        item["chat_title"] = chat.get("title") or item["chat_title"]

    for u in updates:
        if u.get("my_chat_member"):
            remember(u["my_chat_member"]["chat"], None)
        msg = u.get("message") or u.get("edited_message")
        if not msg:
            continue
        chat = msg.get("chat") or {}
        thread = msg.get("message_thread_id") if msg.get("is_topic_message") else None
        name = None
        if msg.get("forum_topic_created"):
            name = msg["forum_topic_created"].get("name")
        elif msg.get("forum_topic_edited", {}).get("name"):
            name = msg["forum_topic_edited"]["name"]
        else:
            rt = msg.get("reply_to_message") or {}
            if rt.get("forum_topic_created"):
                name = rt["forum_topic_created"].get("name")
        if thread is not None and name:
            names[(str(chat.get("id")), thread)] = name
        remember(chat, thread, name)
    out = []
    for (cid, th), item in found.items():
        if th is not None and not item["topic_name"]:
            item["topic_name"] = names.get((cid, th)) or f"تاپیک #{th}"
        if th is None:
            item["topic_name"] = "General (عمومی)" if item["is_forum"] else ""
        out.append(item)
    out.sort(key=lambda x: (x["chat_title"], x["thread_id"] or 0))
    return out


def send_text(cfg, chat_id, thread_id, text, markup=None, reply_to=None):
    return call(cfg, "sendMessage", {"chat_id": chat_id, "message_thread_id": thread_id, "text": text,
                                     "reply_markup": markup, "reply_to_message_id": reply_to,
                                     "allow_sending_without_reply": True if reply_to else None})


def send_document(cfg, chat_id, thread_id, filename, data, caption="", markup=None):
    params = {"chat_id": chat_id, "message_thread_id": thread_id, "caption": caption[:1024]}
    if markup:
        params["reply_markup"] = json.dumps(markup, ensure_ascii=False)
    return call(cfg, "sendDocument", params, files={"document": (filename, data)}, timeout=90)


def send_voice(cfg, chat_id, thread_id, filename, data, caption="", duration=None, reply_to=None):
    """A real voice bubble (Ogg/Opus, MP3 or M4A)."""
    params = {"chat_id": chat_id, "message_thread_id": thread_id, "caption": caption[:1024],
              "duration": int(duration) if duration else None, "reply_to_message_id": reply_to,
              "allow_sending_without_reply": "true" if reply_to else None}
    return call(cfg, "sendVoice", params, files={"voice": (filename, data)}, timeout=90)


def answer_callback(cfg, cb_id, text="", alert=False):
    try:
        call(cfg, "answerCallbackQuery", {"callback_query_id": cb_id, "text": text, "show_alert": alert or None},
             timeout=10)
    except TgError:
        pass


def edit_markup(cfg, chat_id, message_id, markup):
    try:
        call(cfg, "editMessageReplyMarkup", {"chat_id": chat_id, "message_id": message_id,
                                             "reply_markup": markup or {"inline_keyboard": []}}, timeout=10)
    except TgError:
        pass


def is_admin(cfg, chat_id, user_id):
    try:
        r = call(cfg, "getChatMember", {"chat_id": chat_id, "user_id": user_id}, timeout=10)
        return r.get("status") in ("creator", "administrator")
    except TgError:
        return False


def delete_message(cfg, chat_id, message_id):
    try:
        call(cfg, "deleteMessage", {"chat_id": chat_id, "message_id": message_id}, timeout=15)
        return True
    except TgError as e:
        print("telegram delete:", e)
        return False


def bot_id(cfg):
    head = str(cfg.get("token") or "").split(":")[0]
    return int(head) if head.isdigit() else 0


_CAN_DELETE = {}


def can_delete(cfg, chat_id):
    """May the bot take other people's messages away in this group (admin with «Delete messages»)? Cached 10 min."""
    hit = _CAN_DELETE.get(str(chat_id))
    if hit and time.time() - hit[1] < 600:
        return hit[0]
    try:
        r = call(cfg, "getChatMember", {"chat_id": chat_id, "user_id": bot_id(cfg)}, timeout=10)
        ok = r.get("status") == "creator" or (r.get("status") == "administrator" and bool(r.get("can_delete_messages")))
    except TgError:
        ok = False
    _CAN_DELETE[str(chat_id)] = (ok, time.time())
    return ok


def get_file_bytes(cfg, file_id, limit):
    """A small file (a voice note) from Telegram, at most `limit` bytes."""
    r = call(cfg, "getFile", {"file_id": file_id}, timeout=20)
    if int(r.get("file_size") or 0) > limit or not r.get("file_path"):
        raise TgError("فایل بزرگه.")
    req = urllib.request.Request(f"{API}/file/bot{cfg['token']}/{r['file_path']}")
    with _opener(effective_proxy(cfg)).open(req, timeout=60) as resp:
        data = resp.read(limit + 1)
    if len(data) > limit:
        raise TgError("فایل بزرگه.")
    return data


def utf16_len(s):
    return len(str(s).encode("utf-16-le")) // 2


def buttons(rows):
    """[[(text, callback_data), ...], ...] -> inline keyboard"""
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


# ----------------------------------------------------------------- inbox state (groups/topics seen by the bot)
def user_name(u):
    u = u or {}
    return " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or u.get("username") or "کاربر"


def topic_of(msg):
    """(thread_id, topic_name|None) for a group message."""
    thread = msg.get("message_thread_id") if msg.get("is_topic_message") else None
    name = None
    if msg.get("forum_topic_created"):
        name = msg["forum_topic_created"].get("name")
    elif (msg.get("forum_topic_edited") or {}).get("name"):
        name = msg["forum_topic_edited"]["name"]
    else:
        rt = msg.get("reply_to_message") or {}
        if rt.get("forum_topic_created"):
            name = rt["forum_topic_created"].get("name")
    return thread, name


def remember(state, msg_or_chat, thread_id=None, topic_name=None):
    chat = msg_or_chat.get("chat", msg_or_chat)
    if chat.get("type") not in ("group", "supergroup"):
        return
    c = state.setdefault("chats", {}).setdefault(str(chat["id"]), {"title": "", "is_forum": False, "topics": {}})
    c["title"] = chat.get("title") or c["title"]
    c["is_forum"] = bool(chat.get("is_forum")) or c["is_forum"]
    if thread_id is not None:
        old = c["topics"].get(str(thread_id))
        c["topics"][str(thread_id)] = topic_name or old or f"تاپیک #{thread_id}"


def known_topics(state):
    out = []
    for cid, c in (state.get("chats") or {}).items():
        out.append({"chat_id": cid, "chat_title": c["title"], "is_forum": c["is_forum"], "thread_id": None,
                    "topic_name": "General (عمومی)" if c["is_forum"] else ""})
        for th, name in c["topics"].items():
            out.append({"chat_id": cid, "chat_title": c["title"], "is_forum": True, "thread_id": int(th),
                        "topic_name": name})
    out.sort(key=lambda x: (x["chat_title"], x["thread_id"] or 0))
    return out


def topic_name(state, chat_id, thread_id):
    c = (state.get("chats") or {}).get(str(chat_id)) or {}
    if thread_id is None:
        return "General (عمومی)" if c.get("is_forum") else ""
    return (c.get("topics") or {}).get(str(thread_id)) or f"تاپیک #{thread_id}"
