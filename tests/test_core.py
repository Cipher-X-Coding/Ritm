#!/usr/bin/env python3
"""Shared core: one core.js + one tokens.css for all 5 pages.

Run:  python3 tests/test_core.py   (stdlib only, exit 0 = all green)

The split:
  core.js    $/esc/fa, toast (with actions), the token-page api (+keep/+hard,
             per-page messages), LIVE + typing + the 2s liveStart, the safety
             net, the install offer. index keeps its own server api + pulse.
  tokens.css the shared palette/type/time/motion :root (light + dark).
             Pages keep only their own tokens (k-*/tg/tx/blue, violet, fs,
             r, dw, shadow-lg, surface-2); shoot/studio alphas normalized.
  Every worker caches both files; both are PUBLIC so token pages load them
  on unpaired phones too.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["index", "c", "me", "shoot", "studio"]

passed, failed = 0, 0


def ok(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS  {name}")
    else:
        failed += 1
        print(f"FAIL  {name}  ← {str(extra)[:200]}")


def page_src(page):
    html = (ROOT / "static" / f"{page}.html").read_text(encoding="utf8")
    inlines = re.findall(r"<script>([\s\S]*?)</script>", html)
    return html, inlines[-1]


def roots_of(css):
    # the dark root yields to a forced light theme; forced-theme duplicates are parsed separately
    return [m.group(1) for m in re.finditer(r":root(?:\s*:not\([^)]*\))?\s*\{([^{}]*)\}", css)]


def tokdict(block):
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"(--[\w-]+):([^;}]+)", block)}


HTML, SRC, STYLE = {}, {}, {}
for _p in PAGES:
    _h, _s = page_src(_p)
    HTML[_p], SRC[_p] = _h, _s
    STYLE[_p] = "\n".join(re.findall(r"<style>([\s\S]*?)</style>", _h))
CORE = (ROOT / "static" / "core.js").read_text(encoding="utf8") \
    if (ROOT / "static" / "core.js").exists() else ""
TOK = (ROOT / "static" / "tokens.css").read_text(encoding="utf8") \
    if (ROOT / "static" / "tokens.css").exists() else ""

# ---------------------------------------------------------------- J: core.js
for _name, _pat in [("$", r"const \$ ="), ("esc", r"const esc ="), ("fa", r"const fa ="),
                    ("tt", r"let tt;"), ("toast", r"function toast\("),
                    ("API_MSG_DEF", r"const API_MSG_DEF ="), ("api", r"async function api\("),
                    ("LIVE", r"const LIVE ="), ("typing", r"const typing ="),
                    ("liveStart", r"function liveStart\("),
                    ("getTheme", r"function getTheme\("), ("themeDark", r"function themeDark\("),
                    ("applyTheme", r"function applyTheme\("), ("setTheme", r"function setTheme\(")]:
    ok(f"J1. core.js defines {_name} once", len(re.findall(_pat, CORE)) == 1,
       len(re.findall(_pat, CORE)))

GONE_ALL = ["function toast(", "const $", "const esc", "let tt;", "unhandledrejection", "PWA install",
            "function getTheme(", "function themeDark(", "function applyTheme(", "function setTheme("]
GONE_TOKEN = ["async function api(", "function liveStart(", "const LIVE =", "const typing =", "const fa ="]
for _p in PAGES:
    _bad = [g for g in GONE_ALL if g in SRC[_p]]
    if _p != "index":
        _bad += [g for g in GONE_TOKEN if g in SRC[_p]]
    ok(f"J2-{_p}. page shed its copies", not _bad, "; ".join(_bad[:4]))
ok("J3. index keeps its own api + faNum + pulse",
   "async function api(url,opt" in SRC["index"] and "faNum" in SRC["index"] and
   "/api/pulse" in SRC["index"])
ok("J4. core api: keepalive + hard flag + page messages",
   "keepalive" in CORE and "o.hard" in CORE and "API_MSG" in CORE)
ok("J5. core poller always retries a raised banner", "!OFFLINE" in CORE)
ok("J6. core toast supports actions", "5200" in CORE and "<button>" in CORE)
ok("J7. shoot speaks OFFLINE (no lowercase twin)",
   "OFFLINE = false" in SRC["shoot"] and "OFFLINE = !on" in SRC["shoot"] and
   "offline" not in SRC["shoot"])
for _p in PAGES:
    _tag = '<script src="/static/core.js?v=4"></script>'
    _main = HTML[_p].rfind("<script>")
    ok(f"J8-{_p}. core.js loads before the inline script",
       _tag in HTML[_p] and HTML[_p].find(_tag) < _main)
ok("J9. client keeps its formal messages, others use core defaults",
   "شدین" in SRC["c"] and "API_MSG" in SRC["c"] and
   all("API_MSG" not in SRC[_p] for _p in ["me", "shoot", "studio"]))
for _p in PAGES:
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf8") as _f:
        _f.write(CORE + chr(10) + SRC[_p])
        _tmp = _f.name
    _r = subprocess.run(["node", "--check", _tmp], capture_output=True, text=True)
    os.unlink(_tmp)
    ok(f"J10-{_p}. core + inline parse as one scope", _r.returncode == 0, _r.stderr[:150])
for _p in ["c", "me", "shoot", "studio"]:
    _first = next(l for l in SRC[_p].split(chr(10)) if l.strip())
    ok(f"J11-{_p}. strict directive still opens the script", _first == '"use strict";', _first[:40])

# ---------------------------------------------------------------- T: tokens.css
LIGHT_SHARED = ["--bg", "--surface", "--ink", "--ink-2", "--muted", "--line", "--line-2",
                "--accent", "--accent-ink", "--accent-soft", "--green", "--green-soft",
                "--orange", "--orange-soft", "--red", "--red-soft", "--shadow", "--font",
                "--sab", "--sat", "--g-brand", "--g-go", "--g-rec", "--g-cover",
                "--g-progress", "--g-rise", "--g-paper", "--m-out", "--m-spring", "--m-ios",
                "--t-tap", "--t-ui", "--t-soft", "--t-move", "--t-flow", "--t-enter",
                "--t-slow", "--t-hero"]
DARK_SHARED = ["--bg", "--surface", "--ink", "--ink-2", "--muted", "--line", "--line-2",
               "--accent", "--accent-soft", "--green", "--green-soft", "--orange",
               "--orange-soft", "--red", "--red-soft", "--shadow", "--g-brand", "--g-go",
               "--g-rec", "--g-cover", "--g-paper"]
# pinned against the pre-split palette (ce13068 index, modulo #fff spelling):
# a generator slip here once shipped light values into the dark block.
LIGHT_WANT = {
    '--bg': '#f2f6f3',
    '--surface': '#fff',
    '--ink': '#1d1d1f',
    '--ink-2': '#424245',
    '--muted': '#86868b',
    '--line': 'rgba(0,0,0,.08)',
    '--line-2': 'rgba(0,0,0,.05)',
    '--accent': '#0b7a52',
    '--accent-ink': '#fff',
    '--accent-soft': 'rgba(11,122,82,.09)',
    '--green': '#1d9a5b',
    '--green-soft': 'rgba(29,154,91,.10)',
    '--orange': '#c46a00',
    '--orange-soft': 'rgba(232,140,20,.12)',
    '--red': '#d70015',
    '--red-soft': 'rgba(215,0,21,.08)',
    '--shadow': '0 1px 2px rgba(0,0,0,.04),0 8px 28px rgba(0,0,0,.06)',
    '--font': '"Vazirmatn",-apple-system,BlinkMacSystemFont,"Segoe UI",Tahoma,sans-serif',
    '--sab': 'env(safe-area-inset-bottom,0px)',
    '--sat': 'env(safe-area-inset-top,0px)',
    '--g-brand': 'linear-gradient(135deg,#12a06a,#0b6b4c)',
    '--g-go': 'linear-gradient(135deg,#1d9a5b,#0b7d8c)',
    '--g-rec': 'linear-gradient(135deg,#e0313f,#ff7a45)',
    '--g-cover': 'radial-gradient(130% 160% at 100% 0,#1fb57a 0,#0b7a52 55%,#064e3b 100%)',
    '--g-progress': 'linear-gradient(90deg,var(--accent),var(--green))',
    '--g-rise': 'linear-gradient(to top,var(--accent),var(--green))',
    '--g-paper': 'linear-gradient(160deg,#d9e6c8,#b9d1a6)',
    '--m-out': 'cubic-bezier(.2,.8,.2,1)',
    '--m-spring': 'cubic-bezier(.34,1.42,.52,1)',
    '--m-ios': 'cubic-bezier(.32,.72,0,1)',
    '--t-tap': '.15s',
    '--t-ui': '.2s',
    '--t-soft': '.25s',
    '--t-move': '.3s',
    '--t-flow': '.4s',
    '--t-enter': '.45s',
    '--t-slow': '.6s',
    '--t-hero': '.8s',
}
DARK_WANT = {
    '--bg': '#000',
    '--surface': '#1c1c1e',
    '--ink': '#f5f5f7',
    '--ink-2': '#d1d1d6',
    '--muted': '#8e8e93',
    '--line': 'rgba(255,255,255,.10)',
    '--line-2': 'rgba(255,255,255,.06)',
    '--accent': '#2bab70',
    '--accent-soft': 'rgba(43,171,112,.14)',
    '--green': '#30d158',
    '--green-soft': 'rgba(48,209,88,.14)',
    '--orange': '#ff9f0a',
    '--orange-soft': 'rgba(255,159,10,.14)',
    '--red': '#ff453a',
    '--red-soft': 'rgba(255,69,58,.14)',
    '--shadow': '0 1px 0 rgba(255,255,255,.04)',
    '--g-brand': 'linear-gradient(135deg,#2bab70,#0d6b4c)',
    '--g-go': 'linear-gradient(135deg,#30d158,#0b7d8c)',
    '--g-rec': 'linear-gradient(135deg,#ff453a,#ff7a45)',
    '--g-cover': 'radial-gradient(130% 160% at 100% 0,#2bab70 0,#0e6b4b 55%,#04382a 100%)',
    '--g-paper': 'linear-gradient(160deg,#1f2b22,#14201a)',
}
_tl, _td = roots_of(TOK)[:1], roots_of(TOK)[1:2]
_tld = tokdict(_tl[0]) if _tl else {}
_tdd = tokdict(_td[0]) if _td else {}
ok("T1. tokens.css carries the shared set",
   all(t in _tld for t in LIGHT_SHARED) and all(t in _tdd for t in DARK_SHARED),
   [t for t in LIGHT_SHARED + DARK_SHARED if t not in _tld and t not in _tdd][:5])
_dis = []
for _p in PAGES:
    for _b in roots_of(STYLE[_p]):
        for _t in tokdict(_b):
            if _t in _tld or _t in _tdd:
                if _p in ("shoot", "studio") and _t == "--shadow":
                    continue  # their cards genuinely float higher; a kept override, not drift
                _dis.append(f"{_p}:{_t}")
ok("T2. page roots keep only their own tokens", not _dis, "; ".join(_dis[:6]))


def _dark_spans(css):
    spans = []
    q = "@media (prefers-color-scheme:dark)"
    pos = 0
    while True:
        di = css.find(q, pos)
        if di == -1:
            break
        depth, k = 0, css.find("{", di)
        while True:
            if css[k] == "{":
                depth += 1
            elif css[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        spans.append((di, k + 1))
        pos = k + 1
    return spans


def _proots(style):
    out = []
    pos = 0
    while True:
        i = style.find(":root", pos)
        if i == -1:
            break
        j = i + 5
        while style[j] in " " + chr(9) + chr(10):
            j += 1
        if style[j] == "[":  # forced-theme duplicate: never merged, parsed in H
            pos = style.find("}", j) + 1
            continue
        if style[j:j + 5] == ":not(":
            j = style.find("{", j)
        k = style.find("}", j)
        out.append((i, style[j + 1:k]))
        pos = k + 1
    return out


def merged(page, dark=False):
    d = dict(_tdd if dark else _tld)
    spans = _dark_spans(STYLE[page])
    for _off, _body in _proots(STYLE[page]):
        _is_dark = any(a <= _off < b for a, b in spans)
        if _is_dark != dark:
            continue
        d.update(tokdict(_body))
    return d


ok("T3. merged view: normalization + survivors",
   merged("shoot")["--green-soft"] == "rgba(29,154,91,.10)" and
   merged("index")["--tx-bg"] == "#fff" and
   merged("c").get("--accent-soft") == "rgba(11,122,82,.09)" and
   merged("me")["--blue"] == "#2563eb" and
   merged("studio", dark=True)["--violet"] == "#a594ff" and
   merged("shoot", dark=True)["--accent-soft"] == "rgba(43,171,112,.14)" and
   merged("studio", dark=True)["--line"] == "rgba(255,255,255,.10)" and
   merged("shoot")["--shadow"] == "0 1px 2px rgba(0,0,0,.04),0 10px 30px rgba(0,0,0,.06)")
_dangle = []
for _p in PAGES:
    _defined = set(re.findall(r"(--[\w-]+):", TOK)) | \
        set(re.findall(r"(--[\w-]+):", STYLE[_p]))
    _defined |= set(re.findall(r'style="[^"]*(--[\w-]+):', HTML[_p]))
    for _m in re.finditer(r"var\((--[\w-]+)(,[^)]*)?\)", STYLE[_p]):
        if _m.group(1) not in _defined and not _m.group(2):
            _dangle.append(f"{_p}:{_m.group(1)}")
ok("T4. no dangling var() on any page", not _dangle, "; ".join(_dangle[:6]))
for _p in PAGES:
    _tag = '<link rel="stylesheet" href="/static/tokens.css?v=3">'
    ok(f"T5-{_p}. tokens.css links before <style>",
       _tag in HTML[_p] and HTML[_p].find(_tag) < HTML[_p].find("<style>"))
for _p in PAGES:
    _pre = '<link rel="preload" href="/static/fonts/Vazirmatn.woff2" as="font" type="font/woff2" crossorigin>'
    ok(f"T5b-{_p}. the font preloads before the CSS needs it",
       _pre in HTML[_p] and HTML[_p].find(_pre) < HTML[_p].find("<style>"))
ok("T6. emptied roots are gone",
   not roots_of(STYLE["c"]) and len(roots_of(STYLE["index"])) == 2 and
   all("--ink" not in b or "#f5f5f7" not in b for b in roots_of(STYLE["me"])))

ok("T7. tokens.css values pinned (light + dark)",
   _tld == LIGHT_WANT and _tdd == DARK_WANT,
   [t for t in LIGHT_WANT if _tld.get(t) != LIGHT_WANT[t]][:3] +
   [t for t in DARK_WANT if _tdd.get(t) != DARK_WANT[t]][:3])
for _p in ["shoot", "studio"]:
    _ds = [tokdict(b) for o, b in _proots(STYLE[_p]) if any(a <= o < bb for a, bb in _dark_spans(STYLE[_p]))]
    _got = [d.get("--shadow") for d in _ds]
    ok(f"T8-{_p}. dark root re-asserts the shared shadow", _got == [_tdd["--shadow"]], _got)
# ---------------------------------------------------------------- H: theme (light/dark/auto, per device)
for _bit in ['localStorage.getItem("ritm.theme")', "delete ds.theme", "ds.theme=t",
             'meta[name="theme-color"]', '"all":"not all"', 'addEventListener("change"']:
    ok(f"H1. engine: {_bit[:32]}", _bit in CORE, _bit)
_fm = re.search(r':root\[data-theme="dark"\]\{color-scheme:dark;([^{}]*)\}', TOK)
_fd = tokdict(_fm.group(1)) if _fm else {}
ok("H2. forced dark == media dark",
   bool(_fm) and all(_fd.get(t) == v for t, v in _tdd.items()),
   [t for t in _tdd if _fd.get(t) != _tdd[t]][:3])
ok("H3. color-scheme forced both ways",
   ':root[data-theme="light"]{color-scheme:light}' in TOK and "color-scheme:dark" in TOK)
for _p in PAGES:
    _pre, _link = HTML[_p].find("ritm.theme"), HTML[_p].find("/static/tokens.css")
    ok(f"H4-{_p}. pre-paint theme before css", 0 <= _pre < _link, f"{_pre} vs {_link}")
ok("H5. pre-paint sets data-theme",
   all('setAttribute("data-theme",t)' in HTML[_p] for _p in PAGES))
for _bit in ['id="lookSec"', 'id="themeSeg"', 'data-th="auto"', 'data-th="light"',
             'data-th="dark"', "setTheme(b.dataset.th)", 'setAttribute("aria-checked"']:
    ok(f"H6. settings row: {_bit[:30]}", _bit in SRC["index"], _bit)
for _sel in ['html:not([data-theme="light"]) .island', 'html[data-theme="dark"] .island',
             'html:not([data-theme="light"]) .film', 'html[data-theme="dark"] .film',
             'html:not([data-theme="light"]) .txb', 'html[data-theme="dark"] .txb']:
    ok(f"H7. index override {_sel[-26:]}", _sel in STYLE["index"], _sel)
for _p in ["shoot", "studio"]:
    ok(f"H8-{_p}. root override pair",
       ':root:not([data-theme="light"])' in STYLE[_p] and ':root[data-theme="dark"]' in STYLE[_p])
ok("H9. forced palettes come after the queries they beat",
   TOK.find("@media (prefers-color-scheme:dark)") < TOK.find(':root[data-theme="dark"]')
   and STYLE["index"].find('html:not([data-theme="light"]) .film')
   < STYLE["index"].find('html[data-theme="dark"] .film'))

# ---------------------------------------------------------------- W: workers + server
_sw = (ROOT / "static" / "sw.js").read_text(encoding="utf8")
_csw = (ROOT / "static" / "csw.js").read_text(encoding="utf8")
_msw = (ROOT / "static" / "msw.js").read_text(encoding="utf8")
_ap = (ROOT / "app.py").read_text(encoding="utf8")
ok("W1. manager worker precaches both", '"/static/core.js"' in _sw and '"/static/tokens.css"' in _sw)
ok("W2. client worker serves both offline",
   "core.js" in _csw and "tokens.css" in _csw)
ok("W3. member worker serves both offline",
   "core.js" in _msw and "tokens.css" in _msw)
ok("W4. both files are PUBLIC", '"/static/core.js"' in _ap and '"/static/tokens.css"' in _ap)

# ---------------------------------------------------------------- V. cache-buster discipline (?v= must move with the file)
# Versioned statics are served immutable for a year (see _immutable in app.py):
# shipping a changed core.js/tokens.css under the same ?v= strands every
# returning browser on the old bytes (this exact bug once shipped a theme
# switch that tapped dead). So the hashes below are a tripwire: touch either
# file, then bump its ?v= on all 5 pages AND record the new hash here.
import hashlib as _hl
_V = {"core.js": ("031d84e5200b211f", "?v=4"), "tokens.css": ("87ad80cb42c5f96b", "?v=3")}
for _f, (_h, _v) in _V.items():
    _now = _hl.sha256((ROOT / "static" / _f).read_bytes()).hexdigest()[:16]
    ok(f"V. {_f} unchanged since {_v} (bump ?v= on all 5 pages, then re-pin)",
       _now == _h, f"{_f} now {_now}")

print(f"\ncore: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
