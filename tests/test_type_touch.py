#!/usr/bin/env python3
"""Readable fa type + 44px touch targets.

Run:  python3 tests/test_type_touch.py   (stdlib only, exit 0 = all green)

The rules:
  type   no font under 12px anywhere (fa glyphs read small; 12px is the floor).
         Covers <style> blocks and inline style="..." on all 5 pages.
  touch  every tappable control in index is 44px or taller:
         - segmented/quick/command controls grew to height:44px
         - menu rows, week button, task select, reply chips, palette cancel
           grew through padding (14px text + 24px padding = ~44px+)
         - calendar days (38px circles) and the toast undo (32px) keep their
           look but carry an invisible ::before that stretches the hit area
           to 44px; the color well grew to 44px.
Deliberately untouched: the iOS-standard switch (.sw, its label row is the
target), static labels (.chip), inline text links, and the 4px calendar dot
(.cal-g button.mark::after is paint, not a target).
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["index", "me", "c", "studio", "shoot"]

passed, failed = 0, 0


def ok(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS  {name}")
    else:
        failed += 1
        print(f"FAIL  {name}  ← {str(extra)[:200]}")


def style_of(page):
    html = (ROOT / "static" / f"{page}.html").read_text(encoding="utf8")
    blocks = re.findall(r"<style>([\s\S]*?)</style>", html)
    inlines = re.findall(r'style="([^"]*)"', html)
    return "\n".join(blocks), inlines, html


def rules(style):
    """Top-level selector -> list of bodies in file order (last wins)."""
    style = re.sub(r"/\*[\s\S]*?\*/", "", style)
    out = {}
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", style):
        sel = m.group(1).strip().replace("\n", " ")
        out.setdefault(sel, []).append(m.group(2))
    return out


def effective(rs, sel, prop):
    """Last declared value of prop on sel (None if never declared)."""
    v = None
    for body in rs.get(sel, []):
        for m in re.finditer(r"(?<![a-z-])" + prop + r":([^;}]+)", body):
            v = m.group(1).strip()
    return v


# ---------------------------------------------------------------- type: 12px floor
SMALL_FONT = re.compile(r"font(?:-size)?:([^;}]+)")
for page in PAGES:
    style, inlines, _ = style_of(page)
    small = []
    for where, css in [("style", style)] + [("inline", c) for c in inlines]:
        for fm in SMALL_FONT.finditer(css):
            v = fm.group(1).strip()
            if "calc" in v or "var(" in v:
                continue  # reader-relative sizes; floored separately (F7)
            for px in re.findall(r"(\d+(?:\.\d+)?)px", v):
                if float(px) < 12:
                    small.append(f"{where}:{v}")
    ok(f"F1. {page}: no font under 12px", not small, "; ".join(small[:4]))

# the deepest offenders landed exactly on the floor
_rs = {p: rules(style_of(p)[0]) for p in PAGES}
ok("F2. index review meta sits on 12px",
   effective(_rs["index"], ".rv-d small", "font-size") == "12px",
   effective(_rs["index"], ".rv-d small", "font-size"))
ok("F3. c calendar label sits on 12px",
   effective(_rs["c"], ".cg-n small", "font-size") == "12px",
   effective(_rs["c"], ".cg-n small", "font-size"))
ok("F4. me calendar sub-label sits on 12px",
   effective(_rs["me"], ".m41-cal button small", "font-size") == "12px",
   effective(_rs["me"], ".m41-cal button small", "font-size"))
ok("F5. index event tag (cascade winner) is 12px",
   effective(_rs["index"], ".ev .tag", "font-size") == "12px",
   effective(_rs["index"], ".ev .tag", "font-size"))
ok("F6. kbd hints are 12px",
   effective(_rs["index"], ".cmdbtn kbd", "font") == "600 12px/1 inherit",
   effective(_rs["index"], ".cmdbtn kbd", "font"))
_shoot = (ROOT / "static" / "shoot.html").read_text(encoding="utf8")
_sizes = [int(x) for x in re.search(r"SIZES\s*=\s*\[([^\]]+)\]", _shoot).group(1).split(",")]
_caps = [int(x) for x in re.findall(r"font-size:calc\(var\(--fs\)\s*-\s*(\d+)px\)", style_of("shoot")[0])]
ok("F7. reader-relative sizes stay 12px+ at smallest text",
   min(_sizes) - max(_caps, default=0) >= 12, f"sizes={_sizes} cuts={_caps}")

# ---------------------------------------------------------------- touch: 44px targets
ri = _rs["index"]
for sel in [".seg button", ".nav button", ".qbtn", ".cmdbtn"]:
    v = effective(ri, sel, "height")
    ok(f"T1. {sel} is 44px tall", v == "44px", v)

# padded rows: 14px text (~20px line) + 24px vertical padding
for sel in [".menu .pop button", ".wk button", ".tprow select"]:
    v = effective(ri, sel, "padding")
    top = v.split()[0] if v else ""
    ok(f"T2. {sel} pads 12px vertically", top == "12px", v)
ok("T3. reply chip: 14px text + 12px padding",
   effective(ri, ".rchip", "font-size") == "14px" and
   (effective(ri, ".rchip", "padding") or "").split()[0] == "12px",
   f"{effective(ri, '.rchip', 'font-size')} / {effective(ri, '.rchip', 'padding')}")
v = effective(ri, ".cmdk-in .x", "padding")
ok("T4. palette cancel pads 12px vertically", (v or "-").split()[0] == "12px", v)
v = effective(ri, ".stepper button", "width")
ok("T5. stepper key is 44px wide", v == "44px", v)
v = effective(ri, "input[type=color]", "height")
ok("T6. color well is 44px tall", v == "44px", v)


def tap_before(sel):
    """Invisible hit-area expansion: ::before rule + its negative inset."""
    bodies = ri.get(sel + "::before", [])
    if not bodies:
        return None
    m = re.search(r"inset:([^;}]+)", bodies[-1])
    return m.group(1).strip() if m else None


v = tap_before(".cal-g button")
ok("T7. calendar day keeps 38px look, 44px tap (inset -3 vertical)",
   effective(ri, ".cal-g button", "height") == "38px" and v == "-3px 0", f"h={effective(ri, '.cal-g button', 'height')} inset={v}")
v = tap_before(".undo button")
ok("T8. toast undo keeps 32px look, 44px tap (inset -6)",
   effective(ri, ".undo button", "height") == "32px" and (v or "-").split()[0] == "-6px",
   f"h={effective(ri, '.undo button', 'height')} inset={v}")

# no regressions on the controls that were already big enough
for sel, prop in [(".pill", "height"), (".icon-btn", "height"), (".tabbar button", "height")]:
    v = effective(ri, sel, prop)
    ok(f"T9. {sel} still 44px+", v is not None and float(v.replace("px", "")) >= 44, v)

print(f"\ntype+touch: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
