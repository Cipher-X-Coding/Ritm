#!/usr/bin/env python3
"""The rows' own menu: right-click/long-press + both swipes, on all 5 pages.

Run:  python3 tests/test_ctx.py   (stdlib only + node, no server)

The contract:
  static/ctx.js      one self-contained helper (no core.js needed): popup on
                     desktop, bottom sheet on phone, swipe right = primary,
                     swipe left = the sheet. Token-styled, so dark is free.
  wiring             every page guards on `typeof CTX` (the client harnesses
                     eval CORE+inline only) and reuses its own actions —
                     no new server paths, no duplicated logic.
  infra              ctx.js rides the shells + PUBLIC like core.js/tokens.css.
Behavior is proven separately by tests/client/ctx.mjs (a hand-rolled DOM);
X-live below runs it and fails if it fails.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

passed, failed = 0, 0


def ok(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print(f"FAIL  {name}  ← {str(extra)[:200]}")


def src_of(page):
    html = (ROOT / "static" / f"{page}.html").read_text(encoding="utf8")
    inlines = re.findall(r"<script>([\s\S]*?)</script>", html)
    return html, inlines[-1]


CTX = (ROOT / "static" / "ctx.js").read_text(encoding="utf8")
HTML, SRC = {}, {}
for _p in ["index", "me", "shoot", "studio", "c"]:
    HTML[_p], SRC[_p] = src_of(_p)

# ---------------------------------------------------------------- the helper
r = subprocess.run(["node", "--check", str(ROOT / "static" / "ctx.js")],
                   capture_output=True, text=True)
ok("X1. ctx.js parses", r.returncode == 0, r.stderr[:120])
ok("X2. strict + single global", '"use strict";' in CTX and CTX.count("window.CTX") == 2,
   CTX.count("window.CTX"))                      # the guard read + the one assignment
for _m in ["attach: attach", "open: open", "close: dismiss", "held: function"]:
    ok(f"X3. CTX exposes {_m.split(':')[0]}", _m in CTX)
ok("X4. no global collisions", "const $ =" not in CTX and "const esc =" not in CTX
   and "function toast(" not in CTX and "async function api(" not in CTX)
for _name, _want in [("HOLD_MS", "480"), ("SW_DX", "60"), ("HELD_MS", "700"), ("MOVE_PX", "10")]:
    ok(f"X5. {_name} == {_want}", f"{_name} = {_want}" in CTX)
ok("X6. hold/swipe/menu all attach", "HOLD_MS" in CTX and '"touchstart"' in CTX
   and '"contextmenu"' in CTX and 'mode === "right"' in CTX and 'mode === "left"' in CTX)

# ---------------------------------------------------------------- token paint
ok("X7. no hex paint", not re.search(r"#[0-9a-fA-F]{3,8}\b", CTX),
   re.findall(r"#[0-9a-fA-F]{3,8}\b", CTX)[:3])
for _tok in ["var(--surface)", "var(--ink)", "var(--red)", "var(--line-2)",
             "var(--shadow)", "var(--sab", "var(--muted)"]:
    ok(f"X8. speaks {_tok}", _tok in CTX)
for _cls in ["rm-scrim", "rm-menu", "rm-sheet", "rm-grab", "rm-ttl"]:
    ok(f"X9. .{_cls} styled", ("." + _cls + "{") in CTX.replace(" ", ""))
ok("X10. popup above pages, below nothing", "z-index:80" in CTX and "z-index:81" in CTX)
ok("X11. reduced-motion respected", "prefers-reduced-motion:reduce" in CTX and "var RM = function" in CTX)
ok("X12. empty rows keep the system menu", "the system menu stays" in CTX)

# ---------------------------------------------------------------- page tags
for _p in HTML:
    _tag = '<script src="/static/ctx.js?v=1"></script>'
    _core = '<script src="/static/core.js?v=4"></script>'
    _main = HTML[_p].rfind("<script>")
    ok(f"X13-{_p}. ctx.js loads after core, before inline",
       HTML[_p].count(_tag) == 1 and HTML[_p].find(_core) < HTML[_p].find(_tag) < _main)

# ---------------------------------------------------------------- per-page wiring
WIRE = {
    "me": ([".trow", 'except: ".chk"', "supTick", "supSheet", "moveSheet", "taskForm",
            "انجام شد", "برگرداندن", "یادداشت", "جابه‌جا", "ویرایش", "حذف"], 1),
    "index": ([".ev", "swipe:false", "toggleDone", "quickTomorrow", "taskSheet",
               "انجام شد", "فردا", "جابه‌جا", "dx>60", ".qa"], 1),
    "shoot": ([".list .card", ".rd-h", "swipe: false", "mark(", "openAt(",
               "ضبط شد", "باز کردن", "قبلی", "بعدی", "بستن"], 1),
    "studio": ([".it[data-go]", "ready(c)", "send([c.code])", "go(c.code",
                "باز کردن", "ارسال برای کارفرما"], 1),
    "c": ([".qd-r[data-i]", '.row.tap[data-act="content"]', "دیدن", "باز کردن"], 1),
}
for _p, (_need, _n) in WIRE.items():
    _missing = [w for w in _need if w not in SRC[_p]]
    ok(f"X14-{_p}. wiring present", not _missing, "; ".join(_missing[:4]))
    _flat = SRC[_p].replace(" ", "")
    ok(f"X15-{_p}. harness-safe guard",
       _flat.count('typeofCTX==="undefined"') == _n,
       _flat.count('typeofCTX==="undefined"'))
ok("X16. me shed its old hold", "HOLD" not in SRC["me"] and "holdOff" not in SRC["me"]
   and "HELD" in SRC["me"])
ok("X17. reader swipe still turns pages", "openAt(cur + (dx > 0 ? 1 : -1))" in SRC["shoot"])

# ---------------------------------------------------------------- infra
SW = (ROOT / "static" / "sw.js").read_text(encoding="utf8")
ok("X18. main shell precaches ctx.js", '"/static/ctx.js"' in SW and '"ritm-shell-v10"' in SW)


def _rx_ok(path, name):
    s = (ROOT / "static" / path).read_text(encoding="utf8")
    m = re.search(name + r" = (/\^.*?/);", s)
    if not m:
        return False, "regex missing"
    r = subprocess.run(["node", "-e",
                        "const R=new RegExp(process.argv[1]);"
                        "console.log(R.test('/static/ctx.js')&&R.test('/static/core.js')?'OK':'BAD');",
                        m.group(1)[1:-1]], capture_output=True, text=True)
    return r.stdout.strip() == "OK", r.stdout.strip() + r.stderr[:80]


for _f, _n in [("msw.js", "SHELL_OK"), ("csw.js", "CORE_OK")]:
    _good, _why = _rx_ok(_f, _n)
    ok(f"X19-{_f}. worker regex serves ctx.js", _good, _why)
APP = (ROOT / "app.py").read_text(encoding="utf8")
ok("X20. PUBLIC lets ctx.js through", '"/static/ctx.js"' in APP)
_imm = APP[APP.find("def _immutable"):APP.find("def _immutable") + 900]
ok("X21. immutable stays version-generic (no allowlist)",
   'request.args.get("v")' in _imm and "tokens.css" not in _imm and "ctx.js" not in _imm)

# ---------------------------------------------------------------- behavior
r = subprocess.run(["node", str(ROOT / "tests" / "client" / "ctx.mjs")],
                   capture_output=True, text=True, cwd=ROOT)
_m = re.search(r"ctx: (\d+) passed, (\d+) failed", r.stdout)
ok("X22. ctx.mjs green", r.returncode == 0 and _m and _m.group(2) == "0",
   (r.stdout.strip().splitlines() or [""])[-1][:120] + r.stderr[:80])

print(f"\nctx-static: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
