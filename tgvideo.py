"""Plays videos that live in Telegram inside Ritm, without keeping them on the server.

When someone presses play, the requested byte range is fetched from Telegram at that moment and handed straight to
the browser; nothing is written to disk. Two ways to reach the bytes:

* MTProto (the full Telegram protocol, via the bundled Telethon): any size, seeking reads only the needed part.
  Needs api_id/api_hash from my.telegram.org once (settings.telegram.api_id / api_hash). The bot logs in with its
  own token; the session is reused and the connection is dropped after a few idle minutes.
* Bot API getFile: no setup at all, but Telegram only serves files up to 20 MB this way.
* A bigger video sent *as a video* (not as a file) usually also exists in lighter qualities that Telegram made
  itself (Bot API ≥ 9.4, Video.qualities: 720p, 480p…). The best one under 20 MB is kept as f["alt"] and played
  instead — the original stays untouched in the group.

The viewer's browser never talks to Telegram (filtered in Iran) — the server in between does.
"""
import asyncio
import os
import threading
import time
import urllib.error
import urllib.request

import telegram_bot as tg

BOTAPI_MAX = 20 * 1024 * 1024        # Bot API getFile limit
PIECE = 512 * 1024                   # MTProto request size: offsets must sit on this grid
SERVE_MAX = 6 * 1024 * 1024          # bytes per HTTP response; the browser simply asks for the next range
IDLE = 240                           # seconds without playback before the MTProto connection is closed


class VideoError(Exception):
    """Something the viewer should read (Persian)."""


def telethon_ok():
    try:
        import telethon  # noqa: F401
        return True
    except Exception:  # noqa: BLE001 — a missing/broken optional library only disables big videos
        return False


def mt_config(settings):
    t = settings.get("telegram") or {}
    try:
        api_id = int(str(t.get("api_id") or "").strip() or 0)
    except ValueError:
        api_id = 0
    api_hash = str(t.get("api_hash") or "").strip()
    return {"api_id": api_id, "api_hash": api_hash, "token": tg.config(settings)["token"],
            "proxy": (t.get("proxy") or "").strip()}


def mt_ready(settings):
    """Can big (> 20 MB) videos be played? (credentials set, library present, no office proxy in the way)"""
    c = mt_config(settings)
    return bool(c["api_id"] and len(c["api_hash"]) >= 16 and c["token"] and not c["proxy"] and telethon_ok())


_CODEC_RANK = {"h264": 0, "avc": 0, "avc1": 0, "h265": 1, "hevc": 1, "av01": 2, "av1": 2}


def pick_quality(qualities, limit=BOTAPI_MAX):
    """The lighter copy Telegram made of a big video that the Bot API may download: h264 first (plays everywhere),
    then the sharpest that fits under 20 MB. -> {fid, size, w, h, codec} or None."""
    ok = [q for q in qualities or [] if q.get("file_id") and 0 < int(q.get("file_size") or 0) <= limit]
    if not ok:
        return None
    q = min(ok, key=lambda q: (_CODEC_RANK.get(str(q.get("codec") or "").lower(), 3), -int(q.get("height") or 0)))
    return {"fid": q["file_id"], "size": int(q["file_size"]), "w": int(q.get("width") or 0),
            "h": int(q.get("height") or 0), "codec": str(q.get("codec") or "")}


def playable(settings, size, alt=None):
    return (size or 0) <= BOTAPI_MAX or mt_ready(settings) or bool(alt and alt.get("fid"))


def source(settings, f):
    """What will actually play: ("orig"|"alt"|None, size)."""
    size = int(f.get("size") or 0)
    if size <= BOTAPI_MAX or mt_ready(settings):
        return "orig", size
    alt = f.get("alt") or {}
    if alt.get("fid") and int(alt.get("size") or 0) > 0:
        return "alt", int(alt["size"])
    return None, size


# ----------------------------------------------------------------- MTProto side (one asyncio loop in a thread)
_S = {"loop": None, "client": None, "key": None, "last": 0.0, "error": "", "me": "", "msgs": {}}
_L = threading.Lock()
SESSION_PATH = None                  # set by app.py: <data>/tg_video.session (a login, never shipped in backups)


def _loop():
    with _L:
        if _S["loop"] is None:
            loop = asyncio.new_event_loop()
            threading.Thread(target=loop.run_forever, daemon=True, name="tg-video").start()
            threading.Thread(target=_reaper, daemon=True, name="tg-video-idle").start()
            _S["loop"] = loop
        return _S["loop"]


def _run(coro, timeout=60):
    return asyncio.run_coroutine_threadsafe(coro, _loop()).result(timeout)


def _reaper():
    while True:
        time.sleep(30)
        c = _S["client"]
        if c is not None and time.time() - _S["last"] > IDLE:
            try:
                _run(c.disconnect(), 20)
            except Exception:  # noqa: BLE001
                pass


def _read_session(token):
    try:
        with open(SESSION_PATH, encoding="utf-8") as f:
            tail, _, sess = f.read().partition("\n")
        return sess.strip() if tail == token[-10:] else ""
    except (OSError, TypeError):
        return ""


def _write_session(token, sess):
    if not SESSION_PATH:
        return
    tmp = SESSION_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(token[-10:] + "\n" + sess)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, SESSION_PATH)


async def _client(cfg):
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    key = (cfg["api_id"], cfg["api_hash"], cfg["token"])
    c = _S["client"]
    if c is not None and _S["key"] == key:
        if not c.is_connected():
            await c.connect()
        return c
    if c is not None:
        try:
            await c.disconnect()
        except Exception:  # noqa: BLE001
            pass
        _S.update(client=None, key=None)
    # receive_updates=False: this login only downloads; messages and buttons keep arriving through the Bot API
    c = TelegramClient(StringSession(_read_session(cfg["token"])), cfg["api_id"], cfg["api_hash"],
                       receive_updates=False, device_model="Ritm server", app_version="ritm",
                       connection_retries=2, request_retries=2, timeout=15)
    await c.start(bot_token=cfg["token"])
    _write_session(cfg["token"], c.session.save())
    me = await c.get_me()
    _S.update(client=c, key=key, me=getattr(me, "username", "") or "", msgs={})
    return c


async def _media(cfg, chat_id, msg_id):
    """The message's document, cached ~20 min (its file reference stays valid well beyond that)."""
    k = (int(chat_id), int(msg_id))
    hit = _S["msgs"].get(k)
    if hit and time.time() - hit[1] < 1200:
        return hit[0]
    c = await _client(cfg)
    m = await c.get_messages(int(chat_id), ids=int(msg_id))
    if not m or not m.media:
        raise VideoError("این ویدیو در تلگرام پیدا نشد؛ شاید پیامش پاک شده.")
    if len(_S["msgs"]) > 200:
        _S["msgs"].clear()
    _S["msgs"][k] = (m.media, time.time())
    return m.media


def _mt_chunks(cfg, chat_id, msg_id, start, end):
    """Bytes [start, end] of the file, as a plain iterator (the async download runs on the loop thread)."""
    base = start - start % PIECE
    state = {"agen": None}

    async def opener():
        media = await _media(cfg, chat_id, msg_id)
        c = _S["client"]
        state["agen"] = c.iter_download(media, offset=base, request_size=PIECE, chunk_size=PIECE).__aiter__()

    _S["last"] = time.time()
    try:                                                   # opened before any header goes out: errors stay clean
        _run(opener(), 45)
    except VideoError:
        raise
    except Exception as e:  # noqa: BLE001
        _S["error"] = f"{type(e).__name__}: {e}"
        _S["msgs"].clear()
        raise VideoError("اتصال به تلگرام برای پخش ویدیو برقرار نشد.") from e

    def gen():
        pos, agen = base, state["agen"]
        try:
            while pos <= end:
                try:
                    chunk = _run(agen.__anext__(), 60)
                except StopAsyncIteration:
                    return
                _S["last"] = time.time()
                lo, hi = max(start - pos, 0), min(len(chunk), end - pos + 1)
                if hi > lo:
                    yield bytes(chunk[lo:hi])
                pos += len(chunk)
        finally:
            closer = getattr(agen, "close", None) or getattr(agen, "aclose", None)
            if closer:                                     # frees the exported DC sender of a half-read download
                try:
                    asyncio.run_coroutine_threadsafe(closer(), _loop())
                except Exception:  # noqa: BLE001
                    pass
    return gen()


def mt_check(settings):
    """Log in once and report the bot's username (the «test» button in settings)."""
    cfg = mt_config(settings)
    if not telethon_ok():
        raise VideoError("کتابخانه پخش ویدیو (vendor/telethon) پیدا نشد؛ نسخه کامل ریتم رو دوباره کپی کنین.")
    if cfg["proxy"]:
        raise VideoError("وقتی پروکسی تلگرام تنظیم شده، پخش ویدیوهای بزرگ ممکن نیست؛ این قابلیت برای نسخه سروره.")
    if not (cfg["api_id"] and len(cfg["api_hash"]) >= 16):
        raise VideoError("api_id و api_hash رو کامل وارد کنین.")
    if not cfg["token"]:
        raise VideoError("اول توکن ربات تلگرام رو وارد کنین.")

    async def go():
        c = await _client(cfg)
        return _S["me"] or "", c

    try:
        me, _ = _run(go(), 45)
    except Exception as e:  # noqa: BLE001
        _S.update(client=None, key=None, error=f"{type(e).__name__}: {e}")
        name = type(e).__name__
        if "ApiId" in name or "API_ID" in str(e):
            raise VideoError("api_id یا api_hash درست نیست؛ دوباره از my.telegram.org کپی کنین.") from e
        if "Token" in name or "TOKEN" in str(e):
            raise VideoError("توکن ربات رو تلگرام قبول نکرد.") from e
        raise VideoError(f"اتصال به تلگرام برقرار نشد ({name}).") from e
    _S["last"] = time.time()
    _S["error"] = ""
    return me


def mt_send_video(settings, chat_id, path, caption="", w=0, h=0, dur=0, reply_to=None, progress=None, document=False,
                  filename=""):
    """Upload a video from the server to a group as the bot itself, in its original quality (up to 2 GB — the Bot API
    stops at 50 MB). reply_to: a message id, or a forum topic's id (its first message) to post inside that topic.
    document: a plain file (the archive's copy) instead of a streamable video; filename names it.
    -> the new message id. Buttons are added afterwards through the Bot API (editMessageCaption)."""
    cfg = mt_config(settings)
    if not mt_ready(settings):
        raise VideoError("برای ویدیوی بیشتر از ۵۰ مگ، «ویدیوهای بزرگ» باید در تنظیمات ← تلگرام روشن باشه.")

    def tick(done, total):
        _S["last"] = time.time()                           # a long upload is not «idle»
        if progress:
            try:
                progress(done, total)
            except Exception:  # noqa: BLE001
                pass

    async def go():
        from telethon.tl.types import DocumentAttributeFilename, DocumentAttributeVideo
        c = await _client(cfg)
        if document:
            attrs = [DocumentAttributeFilename(filename or os.path.basename(path))]
        else:
            attrs = [DocumentAttributeVideo(duration=int(dur or 0), w=int(w or 0), h=int(h or 0), supports_streaming=True)]
        m = await c.send_file(int(chat_id), path, caption=None if document else (caption or None), attributes=attrs,
                              supports_streaming=not document, force_document=document,
                              reply_to=int(reply_to) if reply_to else None, part_size_kb=512, progress_callback=tick)
        return m.id

    _S["last"] = time.time()
    try:
        return _run(go(), 3 * 3600)
    except VideoError:
        raise
    except Exception as e:  # noqa: BLE001
        _S["error"] = f"{type(e).__name__}: {e}"
        raise VideoError(f"فرستادن ویدیو به تلگرام نشد ({type(e).__name__}).") from e
    finally:
        _S["last"] = time.time()


# ----------------------------------------------------------------- Bot API side (≤ 20 MB, nothing to set up)
_PATHS = {}                           # file_id -> (file_path, fetched_at); Telegram keeps a path valid ≥ 1 h


def _bot_path(cfg, file_id):
    hit = _PATHS.get(file_id)
    if hit and time.time() - hit[1] < 2400:
        return hit[0]
    try:
        r = tg.call(cfg, "getFile", {"file_id": file_id}, timeout=20)
    except tg.TgError as e:
        if "too big" in str(e).lower() or "بزرگ" in str(e):
            raise VideoError("too_big") from e
        raise VideoError("اتصال به تلگرام برای پخش ویدیو برقرار نشد.") from e
    path = r.get("file_path") or ""
    if not path:
        raise VideoError("این ویدیو در تلگرام پیدا نشد؛ شاید پیامش پاک شده.")
    if len(_PATHS) > 500:
        _PATHS.clear()
    _PATHS[file_id] = (path, time.time())
    return path


def _bot_chunks(cfg, file_id, start, end):
    path = _bot_path(cfg, file_id)
    req = urllib.request.Request(f"{tg.API}/file/bot{cfg['token']}/{path}", headers={"Range": f"bytes={start}-{end}"})
    try:
        resp = tg._opener(tg.effective_proxy(cfg)).open(req, timeout=30)
    except urllib.error.HTTPError as e:
        _PATHS.pop(file_id, None)
        raise VideoError("این ویدیو در تلگرام پیدا نشد؛ شاید پیامش پاک شده.") from e
    except OSError as e:
        raise VideoError("اتصال به تلگرام برای پخش ویدیو برقرار نشد.") from e

    def gen():
        with resp:
            skip = start if resp.status == 200 else 0        # the server ignored Range: drop the head ourselves
            left = end - start + 1
            while left > 0:
                b = resp.read(min(256 * 1024, skip + left) if skip else min(256 * 1024, left))
                if not b:
                    return
                if skip:
                    cut = min(skip, len(b))
                    b, skip = b[cut:], skip - cut
                    if not b:
                        continue
                b = b[:left]
                left -= len(b)
                yield b
    return gen()


def small_file(settings, file_id, limit=2 * 1024 * 1024):
    """A small file (the video's thumbnail) fully, through the Bot API."""
    cfg = tg.config(settings)
    data = b"".join(_bot_chunks(cfg, file_id, 0, limit - 1))
    return data


# ----------------------------------------------------------------- the one entry point
def stream(settings, f, range_header):
    """-> (status, headers, iterator). f is the stored file: chat, msg, fid, size, mime."""
    which, size = source(settings, f)
    if which is None:
        raise VideoError("too_big")
    if size <= 0:
        raise VideoError("حجم این ویدیو معلوم نیست.")
    start, end = 0, size - 1
    rh = (range_header or "").strip()
    if rh.startswith("bytes="):
        a, _, b = rh[6:].split(",")[0].strip().partition("-")
        try:
            if a == "":                                       # suffix: the last N bytes
                start = max(size - int(b), 0)
            else:
                start = int(a)
                end = min(int(b), size - 1) if b else size - 1
        except ValueError:
            start, end = 0, size - 1
        if start >= size or start > end:
            return 416, {"Content-Range": f"bytes */{size}"}, iter(())
    end = min(end, start + SERVE_MAX - 1)
    if which == "alt":
        body = _bot_chunks(tg.config(settings), f["alt"]["fid"], start, end)
    elif size <= BOTAPI_MAX and not mt_ready(settings):
        body = _bot_chunks(tg.config(settings), f["fid"], start, end)
    else:
        body = _mt_chunks(mt_config(settings), f["chat"], f["msg"], start, end)
    head = {"Content-Type": "video/mp4" if which == "alt" else f.get("mime") or "video/mp4", "Accept-Ranges": "bytes",
            "Content-Length": str(end - start + 1), "Content-Range": f"bytes {start}-{end}/{size}",
            "Cache-Control": "private, max-age=3600"}
    return 206, head, body


def status(settings):
    return {"library": telethon_ok(), "configured": bool(mt_config(settings)["api_id"]), "ready": mt_ready(settings),
            "connected": bool(_S["client"] is not None and _S["client"].is_connected()),
            "error": _S["error"], "me": _S["me"]}
