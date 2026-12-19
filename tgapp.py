"""Get the app key (api_id / api_hash) from my.telegram.org for the manager, in two steps inside Ritm:
the phone number, then the code Telegram sends inside the Telegram app. Ritm then reads videos of any size with
its own bot and copies them to the server by itself.

Only my.telegram.org's own web form is used (the same requests a browser makes). Nothing here can read or send
the manager's messages: that site only manages developer keys. If Telegram refuses (rare, e.g. a very new account),
the manual way (copying the two values by hand) stays available.
"""
import http.cookiejar
import json
import re
import secrets
import time
import urllib.parse
import urllib.request

BASE = "https://my.telegram.org"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
_PENDING = {}                       # phone -> {"hash", "jar", "at"} for ~10 minutes


class AppError(Exception):
    """Persian, for the manager."""


def _phone(raw):
    fa = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    p = re.sub(r"[^\d+]", "", str(raw or "").translate(fa))
    if p.startswith("00"):
        p = "+" + p[2:]
    elif p.startswith("09") and len(p) == 11:            # an Iranian mobile written the local way
        p = "+98" + p[1:]
    elif not p.startswith("+"):
        p = "+" + p
    if not re.fullmatch(r"\+\d{8,15}", p):
        raise AppError("شماره را با کد کشور بنویسید؛ مثلاً ‎+989121234567‎")
    return p


def _opener(jar):
    o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    o.addheaders = [("User-Agent", UA), ("Origin", BASE), ("Referer", BASE + "/auth"),
                    ("X-Requested-With", "XMLHttpRequest")]
    return o


def _req(o, path, data=None, timeout=20):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    try:
        with o.open(BASE + path, body, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except OSError as e:
        raise AppError("به my.telegram.org وصل نشد؛ اینترنت سرور را بررسی کنید و دوباره امتحان کنید.") from e


def _too_many(text):
    if "too many tries" in text.lower():
        raise AppError("تلگرام فعلاً اجازه تلاش دوباره نمی‌دهد (چند بار پشت هم امتحان شده). چند ساعت بعد دوباره بزنید.")


def send_code(raw_phone):
    """Step 1: Telegram sends a code inside the Telegram app of that number."""
    phone = _phone(raw_phone)
    jar = http.cookiejar.CookieJar()
    text = _req(_opener(jar), "/auth/send_password", {"phone": phone})
    _too_many(text)
    try:
        h = json.loads(text).get("random_hash")
    except ValueError:
        h = None
    if not h:
        raise AppError("تلگرام کد را نفرستاد؛ شماره را دوباره بررسی کنید (همان شماره‌ای که با آن در تلگرام هستید).")
    for k in [k for k, v in _PENDING.items() if time.time() - v["at"] > 600]:
        _PENDING.pop(k, None)
    _PENDING[phone] = {"hash": h, "jar": jar, "at": time.time()}
    return phone


_SPAN = re.compile(r'<span[^>]*uneditable-input[^>]*>(.*?)</span>', re.S | re.I)


def _read_keys(html):
    vals = [re.sub(r"<[^>]+>", "", v).strip() for v in _SPAN.findall(html)]
    api_id = next((v for v in vals if re.fullmatch(r"\d{3,12}", v)), "")
    api_hash = next((v for v in vals if re.fullmatch(r"[0-9a-f]{32}", v)), "")
    return (api_id, api_hash) if api_id and api_hash else None


def login(raw_phone, code):
    """Step 2: the code → the two values (an app is created once if the account has none)."""
    phone = _phone(raw_phone)
    pend = _PENDING.get(phone)
    if not pend or time.time() - pend["at"] > 600:
        raise AppError("کد منقضی شد؛ دوباره «فرستادن کد» را بزنید.")
    code = re.sub(r"\s", "", str(code or "")).strip()
    if not code:
        raise AppError("کدی که تلگرام فرستاد را بنویسید.")
    o = _opener(pend["jar"])
    text = _req(o, "/auth/login", {"phone": phone, "random_hash": pend["hash"], "password": code})
    _too_many(text)
    if text.strip().lower() != "true":
        raise AppError("کد درست نبود؛ همان کدی را بنویسید که «Telegram» در خود تلگرام فرستاد (نه پیامک).")
    _PENDING.pop(phone, None)
    html = _req(o, "/apps")
    keys = _read_keys(html)
    if not keys:
        m = re.search(r'name="hash"\s+value="([^"]+)"', html) or re.search(r'value="([^"]+)"\s+name="hash"', html)
        if not m:
            raise AppError("تلگرام صفحه ساخت کلید را نشان نداد؛ یک بار دستی از my.telegram.org بگیرید.")
        short = "ritm" + secrets.token_hex(3)
        res = _req(o, "/apps/create", {"hash": m.group(1), "app_title": "Ritm studio", "app_shortname": short,
                                       "app_url": "", "app_platform": "other", "app_desc": "Studio planner"})
        _too_many(res)
        keys = _read_keys(_req(o, "/apps"))
        if not keys:
            raise AppError("تلگرام ساختن کلید را برای این حساب نپذیرفت (برای حساب‌های خیلی تازه پیش می‌آید). "
                           "با حساب دیگری امتحان کنید یا دستی از my.telegram.org بگیرید.")
    try:
        _req(o, "/logout")                              # leave nothing open on that site
    except AppError:
        pass
    return {"api_id": keys[0], "api_hash": keys[1]}
