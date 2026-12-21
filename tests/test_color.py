#!/usr/bin/env python3
"""One color language: every paint comes from a token.

Run:  python3 tests/test_color.py   (stdlib only, exit 0 = all green)

The system:
  --tg/--tg-soft            telegram blue (was #2aabee x6 + rgba x2)
  --k-recording/edit/...    the 8 category pills (was 8 flat iOS hexes)
  --tx-bg/--tx-ink          chat bubble, light + dark (was #fff/#111 + #212d3b/#f2f2f2)
  --blue                    the "team note" blue (was a live var() fallback)
  --accent-ink              white text/strokes on saturated color, all 5 pages
  dead var(--x, <hex>) fallbacks are stripped: the tokens are always defined.
Deliberately hardcoded (each pinned to its selector in ALLOW below):
  always-dark media surfaces (island/film/video) and their accents,
  QR codes (scanners want real white), the fixed white+green week button,
  chat micro-tints, shadow/scrim rgba craft, the lux dot, JS data palettes.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

passed, failed = 0, 0


def ok(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS  {name}")
    else:
        failed += 1
        print(f"FAIL  {name}  ← {str(extra)[:200]}")


def css_of(page):
    html = (ROOT / "static" / f"{page}.html").read_text(encoding="utf8")
    style = "\n".join(re.findall(r"<style>([\s\S]*?)</style>", html))
    return html, style


def _tokdict(block):
    out = {}
    for piece in block.split(";"):
        if ":" not in piece:
            continue
        name, val = piece.split(":", 1)
        name = name.strip()
        if name.startswith("--"):
            out[name] = val.strip()
    return out


def _page_roots(style):
    """[(is_dark, body)] for every :root in a stylesheet."""
    spans = []
    q = "@media (prefers-color-scheme:dark)"
    pos = 0
    while True:
        di = style.find(q, pos)
        if di == -1:
            break
        depth, k = 0, style.find("{", di)
        while True:
            if style[k] == "{":
                depth += 1
            elif style[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        spans.append((di, k + 1))
        pos = k + 1
    out = []
    pos = 0
    while True:
        i = style.find(":root", pos)
        if i == -1:
            break
        j = i + 5
        while j < len(style) and style[j] in " " + chr(9) + chr(10):
            j += 1
        if style[j:j + 5] == ":not(":  # the dark root yields to a forced light theme
            j = style.find("{", j)
            if j == -1:
                break
        if j >= len(style) or style[j] != "{":  # forced-theme duplicates are parsed in core-H
            pos = j + 1
            continue
        k = style.find("}", j)
        out.append((any(a <= i < b for a, b in spans), style[j + 1:k]))
        pos = k + 1
    return out


TOKENS_CSS = (ROOT / "static" / "tokens.css").read_text(encoding="utf8")


def roots(style):
    """(light dict, dark dict) — the merged view: tokens.css + the page's own roots."""
    tl = [b for dark, b in _page_roots(TOKENS_CSS) if not dark]
    td = [b for dark, b in _page_roots(TOKENS_CSS) if dark]
    light = _tokdict(tl[0])
    dark = _tokdict(td[0])
    for is_dark, body in _page_roots(style):
        (dark if is_dark else light).update(_tokdict(body))
    return light, dark



def noroot_rules(style):
    """(selector, body) in file order, :root stripped, comments stripped."""
    css = re.sub(r":root(?:\s*:not\([^)]*\)|\s*\[[^\]]*\])?\s*\{[^{}]*\}", "", style)
    out = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel = re.sub(r"/\*[\s\S]*?\*/", "", m.group(1))
        sel = re.sub(r"\s+", " ", sel).strip()
        out.append((sel, m.group(2)))
    return out


def inline_styles(html):
    vals = re.findall(r'style="([^"]*)"', html)
    vals += [m.group(1) for m in re.finditer(r"style=\\+\"(.*?)\\+\"", html)]
    return vals


BW = re.compile(r"rgba?\(\s*(0\s*,\s*0\s*,\s*0|255\s*,\s*255\s*,\s*255)\s*,")
HEX = re.compile(r"#([0-9a-fA-F]{3,8})\b")
RGBA = re.compile(r"rgba?\(([^)]*)\)")

# (page, value) -> set of selectors allowed to carry it; "ANY" = any selector.
# Every entry is a deliberate, documented hardcode (see module docstring).
ALLOW = {
    ("index", "#fff"): {".sw span::after", ".wk button", ".aln .qr.sm", ".qr", ".fr-pips i.d"},
    ("index", "#000"): {".film", "body.sheet-open:not(.sheet-center)", ".island", ".vmgr .vp",
                        'html:not([data-theme="light"]) .film', 'html[data-theme="dark"] .film'},
    ("index", "#ff453a"): {".island .dot.red", ".fr.late .fr-face"},
    ("index", "#30d158"): {".island .dot.green", ".island .ir .f", ".island .ok"},
    ("index", "#ff9f0a"): {".fr.wait .fr-face"},
    ("index", "#ff6961"): {".island .is-row .ic.red", ".fr-pips i.l"},
    ("index", "#ffb340"): {".island .is-row .ic.orange", ".fr.wait .fr-pips i.l"},
    ("index", "#0b6b55"): {".wk button"},
    ("index", "#a1a1a6"): {".fr-d"},
    ("index", "#2a2a2e"): {".fr-face"},
    ("index", "#111113"): {".film"},
    ("index", "#8a9"): {".txtime"},
    ("index", "#4f7a5a"): {".txk.solo"},
    ("index", "#6fe0a6"): {".island .is-row .ic.blue"},
    ("index", "#ccf254"): {".ln-tile .ln-dot"},
    ("index", "#ff3b30"): {".sr-it .ic.k-recording"},
    ("index", "#d8b45c"): {".lux i:nth-child(3)"},
    ("index", "rgba(18,160,106,.25)"): {".island .is-row .ic.blue"},
    ("index", "rgba(255,69,58,.22)"): {".island .is-row .ic.red"},
    ("index", "rgba(255,159,10,.22)"): {".island .is-row .ic.orange"},
    ("index", "rgba(20,130,110,.25)"): {".wk"},
    ("index", "rgba(255,59,48,.35)"): {"50%"},
    ("index", "rgba(18,160,106,.35)"): {".ln-tile"},
    ("index", "rgba(30,30,32,.88)"): {".txtoast"},
    ("index", "#e5342b"): {".ctPh input"},
    ("c", "#111"): {".qd-r .ic.vid", ".scn-ask.vd .ic"},
    ("c", "#e0313f"): {".cg-i.ses"},
    ("c", "#d8b45c"): {".lux i:nth-child(3)"},
    ("c", "#000"): {".vid-box", ".vid-box .tgbtn"},
    ("c", "#fff"): {".vid-box .tgbtn"},
    ("c", "rgba(127,127,127,.09)"): {".cmt"},
    ("c", "rgba(127,127,127,.14)"): {".cg-i.rep"},
    ("me", "#fff"): {".studio .dots i.sent"},
    ("me", "#000"): {".vplay"},
    ("me", "#5ef0a0"): {".studio .dots i.approved"},
    ("me", "#ffb547"): {".studio .dots i.changes"},
    ("me", "#d8b45c"): {".lux i:nth-child(3)"},
    ("me", "rgba(224,49,63,.25)"): {".studio.rec"},
    ("shoot", "#d8b45c"): {".lux i:nth-child(3)"},
    ("studio", "#d8b45c"): {".lux i:nth-child(3)"},
}
# inline style="..." hex that must stay absolute (JS crash shell pre-CSS).
INLINE_ALLOW = {("index", "#86868b")}

KMAP = {"recording": "#ff375f", "edit": "#8e8e93", "send": "#5e5ce6",
        "publish": "#0a84ff", "report": "#30b0c7", "meeting": "#ff9f0a",
        "planning": "#34c759", "calendar": "#bf5af2"}

# ---------------------------------------------------------------- index tokens
_html = {}
for _p in ["index", "c", "me", "shoot", "studio"]:
    _h, _s = css_of(_p)
    _html[_p] = (_h, _s)
_light, _dark = {}, {}
for _p in _html:
    _light[_p], _dark[_p] = roots(_html[_p][1])

ok("I1. telegram tokens defined", _light["index"].get("--tg") == "#2aabee" and
   _light["index"].get("--tg-soft") == "color-mix(in srgb,var(--tg) 8%,transparent)",
   f"{_light['index'].get('--tg')} / {_light['index'].get('--tg-soft')}")
ok("I2. category palette tokenized (8 kinds)",
   all(_light["index"].get(f"--k-{k}") == v for k, v in KMAP.items()),
   [k for k in KMAP if _light["index"].get(f"--k-{k}") != KMAP[k]])
ok("I3. chat bubble tokens, light + dark",
   (_light["index"].get("--tx-bg"), _light["index"].get("--tx-ink"),
    _dark["index"].get("--tx-bg"), _dark["index"].get("--tx-ink")) ==
   ("#fff", "#111", "#212d3b", "#f2f2f2"))
ok("I4. team-note blue defined", _light["index"].get("--blue") == "#2563eb",
   _light["index"].get("--blue"))
_noroot = _html["index"][1]
_noroot = re.sub(r":root\s*\{[^{}]*\}", "", _noroot)
ok("I5. no raw telegram paint left",
   "#2aabee" not in _noroot and "rgba(42,171,238" not in _noroot and
   "#2aabee" not in " ".join(inline_styles(_html["index"][0])))
_rules = {p: noroot_rules(_html[p][1]) for p in _html}


def bodies(page, sel):
    return [b for s, b in _rules[page] if s == sel]


ok("I6. category pills use the palette",
   all(any(f"var(--k-{k})" in b for b in bodies("index", f".rp.k-{k}")) for k in KMAP),
   [k for k in KMAP if not any(f"var(--k-{k})" in b for b in bodies("index", f".rp.k-{k}"))])
ok("I7. chat bubble uses chat tokens",
   any("var(--tx-bg)" in b and "var(--tx-ink)" in b for b in bodies("index", ".txb")))
_badfb = []
for _p in _html:
    for _sel, _b in _rules[_p]:
        for _vm in re.finditer(r"var\(--[\w-]+,([^)]*)\)", _b):
            if re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)", _vm.group(1)):
                if "var(--" not in _vm.group(1):  # nested var() defaults are fine
                    _badfb.append(f"{_p}:{_sel}")
    for _inl in inline_styles(_html[_p][0]):
        for _vm in re.finditer(r"var\(--[\w-]+,([^)]*)\)", _inl):
            if re.search(r"#[0-9a-fA-F]{3,8}\b", _vm.group(1)) and "var(--" not in _vm.group(1):
                _badfb.append(f"{_p}:inline")
ok("I8. no dead hex/rgba var() fallbacks", not _badfb, "; ".join(_badfb[:5]))
_n = _html["index"][0].count("var(--accent-ink)")
ok("I9. white-on-color speaks one token", _n >= 35, f"uses={_n}")

# ---------------------------------------------------------------- per-page allowlists
for _p in ["index", "c", "me", "shoot", "studio"]:
    _viol, _found = [], set()
    for _sel, _b in _rules[_p]:
        for _h in HEX.finditer(_b):
            _v = "#" + _h.group(1).lower()
            _found.add((_p, _v))
            if _sel not in ALLOW.get((_p, _v), set()):
                _viol.append(f"{_v}@{_sel}")
        for _rm in RGBA.finditer(_b):
            _v = "rgba(" + _rm.group(1) + ")"
            if "var(--" in _v or BW.match(_v):
                continue
            _found.add((_p, _v))
            if _sel not in ALLOW.get((_p, _v), set()):
                _viol.append(f"{_v}@{_sel}")
    ok(f"A-{_p}. only documented hardcodes left", not _viol, "; ".join(_viol[:5]))

_iv = []
for _p in ["index", "c", "me", "shoot", "studio"]:
    for _inl in inline_styles(_html[_p][0]):
        for _h in HEX.finditer(_inl):
            _v = "#" + _h.group(1).lower()
            if (_p, _v) not in INLINE_ALLOW:
                _iv.append(f"{_p}:{_v}")
ok("A-inline. inline styles carry no hex (except the crash shell)", not _iv, "; ".join(_iv[:5]))

# ---------------------------------------------------------------- c / me / shoot / studio
for _p in ["c", "me", "shoot", "studio"]:
    ok(f"D-{_p}. --accent-ink defined", _light[_p].get("--accent-ink") == "#fff",
       _light[_p].get("--accent-ink"))
ok("C2. client dead fallbacks stripped",
   any("color:var(--red)" in b for b in bodies("c", ".due.late")) and
   any("background:var(--green)" in b for b in bodies("c", ".ctabs .now")))
ok("M2. member blue defined + team note uses it bare",
   _light["me"].get("--blue") == "#2563eb" and
   'style="color:var(--blue)"' in _html["me"][0])
ok("M3. kind default is the muted token",
   any("var(--c,var(--muted))" in b for b in bodies("me", ".m41-k")))
ok("M4. video-box rule parses (stray quote gone)",
   '".vplay' not in _html["me"][0] and any(bodies("me", ".vplay")))
ok("M5. accent glows track the token",
   all("rgba(11,122,82" not in b for _, b in _rules["me"]) and
   any("color-mix(in srgb,var(--accent) 25%,transparent)" in b for b in bodies("me", ".studio")) and
   any("color-mix(in srgb,var(--accent) 22%,transparent)" in b for b in bodies("me", ".tnew")))

print(f"\ncolor: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
