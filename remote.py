"""
«از هر جا»: personal pages (team /me/… and client /c/…) reachable outside the office.

How it stays safe:
  * Only a tiny second server is exposed. It listens on 127.0.0.1 (random port) and answers
    ONLY the personal-page paths below; everything else is a 404. The full app is never reachable.
  * The tunnel is Cloudflare's free «quick tunnel» (cloudflared). It gives an https address that
    changes each time the app restarts. Off by default; the manager turns it on in settings.
  * cloudflared is downloaded once on first use (≈20–40 MB) into data/tools/, or can be put there by hand.
"""
import io
import os
import platform
import re
import stat
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from datetime import datetime

PUBLIC_PREFIXES = ("/api/pulse", "/me/", "/api/me/", "/c/", "/api/c/", "/up/", "/api/up/", "/static/fonts/", "/static/icons/", "/favicon.ico")
STATE = {"status": "off", "url": "", "error": "", "since": "", "progress": 0}
_lock = threading.RLock()
_proc = None
_server = None
_port = 0
_want = False
_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
RELEASE = "https://github.com/cloudflare/cloudflared/releases/latest/download/"


class PublicOnly:
    """WSGI wrapper: the outside world sees only the personal pages."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "") or ""
        if path.startswith(PUBLIC_PREFIXES) and ".." not in path:
            environ["ritm.public"] = "1"
            return self.app(environ, start_response)
        start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8"), ("Cache-Control", "no-store")])
        return [b"Not found"]


def _asset():
    sysname, mach = platform.system().lower(), platform.machine().lower()
    arm = mach in ("arm64", "aarch64")
    if sysname == "windows":
        return ("cloudflared-windows-amd64.exe" if sys.maxsize > 2 ** 32 else "cloudflared-windows-386.exe"), "cloudflared.exe"
    if sysname == "darwin":
        return ("cloudflared-darwin-arm64.tgz" if arm else "cloudflared-darwin-amd64.tgz"), "cloudflared"
    return ("cloudflared-linux-arm64" if arm else "cloudflared-linux-amd64"), "cloudflared"


def binary_path(data_dir):
    return os.path.join(data_dir, "data", "tools", _asset()[1])


def _download(data_dir, proxy=""):
    asset, name = _asset()
    dest = binary_path(data_dir)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    handlers = []
    if proxy:
        p = proxy if "://" in proxy else "http://" + proxy
        handlers.append(urllib.request.ProxyHandler({"http": p, "https": p}))
    opener = urllib.request.build_opener(*handlers)
    with opener.open(RELEASE + asset, timeout=60) as r:
        total = int(r.headers.get("Content-Length") or 0)
        buf = io.BytesIO()
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            buf.write(chunk)
            if total:
                STATE["progress"] = int(100 * buf.tell() / total)
    data = buf.getvalue()
    if asset.endswith(".tgz"):
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            member = next(m for m in t.getmembers() if m.name.endswith("cloudflared"))
            data = t.extractfile(member).read()
    tmp = dest + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)
    os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return dest


def _serve(app):
    """Start the public-only server once; returns its port."""
    global _server, _port
    if _server:
        return _port
    from werkzeug.serving import make_server
    _server = make_server("127.0.0.1", 0, PublicOnly(app), threaded=True)
    _port = _server.server_port
    threading.Thread(target=_server.serve_forever, daemon=True, name="public-pages").start()
    return _port


def _set(**kw):
    with _lock:
        STATE.update(kw)


_thread = None
_wake = threading.Event()


def start(app, data_dir, proxy="", on_url=None):
    """Idempotent. Runs in the background; STATE tells the UI what is happening."""
    global _want, _thread
    with _lock:
        _want = True
        _wake.set()
        if _thread and _thread.is_alive():
            return
        _set(status="starting", error="", progress=0)
        _thread = threading.Thread(target=_supervise, args=(app, data_dir, proxy, on_url), daemon=True, name="tunnel")
        _thread.start()


def _supervise(app, data_dir, proxy, on_url):
    global _proc
    backoff = 5
    while _want:
        try:
            exe = binary_path(data_dir)
            if not os.path.exists(exe):
                _set(status="downloading", progress=0)
                try:
                    _download(data_dir, proxy)
                except Exception as e:  # noqa: BLE001
                    _set(status="error", url="", error="دانلود ابزار تونل (cloudflared) ممکن نشد. اینترنت/فیلترشکن رو بررسی کنین، "
                                                      f"یا فایل {_asset()[0]} رو دستی در پوشه data/tools با نام {_asset()[1]} بذارین. ({type(e).__name__})")
                    return
            if os.name != "nt" and not os.access(exe, os.X_OK):
                try:
                    os.chmod(exe, 0o755)
                except OSError:
                    pass
            port = _serve(app)
            _set(status="starting", progress=100)
            kw = {}
            if os.name == "nt":
                kw["creationflags"] = 0x08000000          # CREATE_NO_WINDOW
            with _lock:
                if not _want:
                    return
                _proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kw)
            tail = []
            for raw in iter(_proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                tail = (tail + [line])[-8:]
                m = _URL_RE.search(line)
                if m and STATE.get("url") != m.group(0):
                    _set(status="on", url=m.group(0), error="", since=datetime.now().isoformat(timespec="seconds"))
                    backoff = 5
                    if on_url:
                        threading.Thread(target=on_url, args=(m.group(0),), daemon=True).start()
            _proc.wait()
            if not _want:
                break
            print("[remote] tunnel exited:", tail[-1][-300:] if tail else "")
            _set(status="error", url="", error="تونل قطع شد؛ دوباره وصل می‌شه…")
        except Exception as e:  # noqa: BLE001
            print(f"[remote] tunnel failed: {type(e).__name__}: {e}")
            _set(status="error", url="", error=(
                "ابزار تونل اجازه اجرا نداره. برنامه رو ببندین و دوباره باز کنین؛ اگه باز هم نشد، آنتی‌ویروس جلویش رو گرفته."
                if isinstance(e, PermissionError) else
                "تونل راه نیفتاد. اینترنت رو بررسی کنین و سوییچ رو یک بار خاموش و روشن کنین."))
        _wake.clear()
        _wake.wait(backoff)
        backoff = min(backoff * 2, 300)
    _set(status="off", url="", error="")


def stop():
    global _want, _proc
    with _lock:
        _want = False
        _wake.set()
        p, _proc = _proc, None
    if p and p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                p.kill()
            except Exception:  # noqa: BLE001
                pass
    _set(status="off", url="", error="", progress=0)


def public_url():
    return STATE["url"] if STATE["status"] == "on" else ""
