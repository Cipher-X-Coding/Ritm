#!/usr/bin/env python3
"""Support search: پشتیبان/مدیرپروژه get the main panel's search on their /me page.

Run:  python3 tests/test_mesrch.py   (stdlib only + node, no server)

The contract:
  button    a search button next to the me/team toggle — support only, never
            in the manager's read-only preview.
  same box  the search core is the panel's: normalization (ZWNJ, ي/ك, digits),
            day words («فردا»، «شنبه»، «۲۶ آذر»), people, projects, contents
            (code/title), tasks (labels + notes + delay reasons + descs),
            wrong-layout fix, one-typo forgiveness, whole-number matches.
  landings  a tap lands where the thing lives: the task's sheet, the person's
            filter, the project's filter, or the day on the month grid.
Behavior is proven separately by tests/client/mesrch.mjs (a hand-rolled DOM);
S-live below runs it and fails if it fails.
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


ME = (ROOT / "static" / "me.html").read_text(encoding="utf8")
INLINES = re.findall(r"<script>([\s\S]*?)</script>", ME)
SRC = INLINES[-1]
CSS = "\n".join(re.findall(r"<style.*?>(.*?)</style>", ME, re.S))


def fn(name):
    i = SRC.find(f"function {name}(")
    if i < 0:
        i = SRC.find(f"const {name} =")
    assert i >= 0, name
    j = SRC.find("\n}\n", i)
    return SRC[i:j]


# ---------------------------------------------------------------- S0. it parses
for _i, _t in enumerate(INLINES):
    _p = ROOT / f".tmp-me-s{_i}.js"
    _p.write_text(_t, encoding="utf8")
    _r = subprocess.run(["node", "--check", str(_p)], capture_output=True, text=True)
    ok(f"S0. me inline #{_i} parses", _r.returncode == 0, _r.stderr[:120])
    _p.unlink()

# ---------------------------------------------------------------- S1. the button, support only
SEG = fn("segHTML")
ok("S1. toggle row carries a search button",
   'data-act="srch"' in SEG and "tsegw" in SEG and 'aria-label="جستجو"' in SEG)
ok("S1. nobody else sees it", 'if (!D.support || RO) return "";' in SEG)

# ---------------------------------------------------------------- S2. opening is gated too
OP = fn("openSupSearch")
ok("S2. openSupSearch re-checks support", "if (!D || !D.support || RO) return;" in OP)
ok("S2. team data loads on demand", "await loadTeam(true)" in OP)

# ---------------------------------------------------------------- S3. the panel's core, ported
for _bit in ["srEnNum", "srNorm", "SRLAYOUT", "srToFa", "srFuzzy", "srHi",
             "srScore", "srDay", "srIndex", "srSearch", "srHome", "srRemember"]:
    ok(f"S3. core: {_bit}", _bit in SRC, _bit)
ok("S3. ZWNJ is an escape, not a pasted byte (the nbsp bug)",
   "[\\u200c\\u200f\\u200e]" in SRC)
ok("S3. recency is per member link", '"me.sr." + TOKEN' in SRC)

# ---------------------------------------------------------------- S4. the index
IX = fn("srIndex")
for _sec in ['day: "روز"', 'content: "محتوا"', 'task: "کارها"', 'team: "نفرات"', 'proj: "پروژه‌ها"']:
    ok(f"S4. section {_sec[:12]}", _sec in SRC, _sec)
ok("S4. people carry their today", "کار مونده" in IX and "همه انجام شد" in IX)
ok("S4. projects + the internal pseudo-project",
   "T.projects.forEach" in IX and "T.in_name" in IX and "کارهای داخلی" in IX)
ok("S4. contents by code or title words", 'e.ctitle ? `' in IX and "محتوای ${fa(" in IX)
ok("S4. tasks search notes, delays and descs",
   "x.text" in IX and "delay.reason" in IX and "e.desc" in IX)
ok("S4. every task knows its day", "date: e.date, dn: srOff(e.date)" in IX)

# ---------------------------------------------------------------- S5. days in plain words
DY = fn("srDay")
for _w in ['"امروز"', '"فردا"', '"پسفردا"', '"دیروز"', '"سه"']:
    ok(f"S5. {_w} parses", _w in DY, _w)
ok("S5. weekdays + full dates + «۲۶ آذر» + MM/DD",
   "WDFA" in DY and "1[34]" in DY and "JM.findIndex" in DY and "(\\d{1,2})[./](\\d{1,2})" in DY)
ok("S5. the month grid decides which days get a card",
   "slice(s, s + 42)" in SRC and "srCells().has(day)" in SRC)

# ---------------------------------------------------------------- S6. the same forgiveness
SC = fn("srScore")
ok("S6. whole numbers only", "(^|\\\\D)0*" in SC)
ok("S6. the exact name wins", "toks.join(\" \")) sc += 3" in SC)
ok("S6. near days float, done sinks", "Math.exp(-Math.abs(x)" in SC and "o.done) sc -= .4" in SC)
ok("S6. layout fix rescues English keys", "srToFa(raw)" in SRC and "SR.fixed = fq" in SRC)
ok("S6. one typo, titles before details",
   "srFuzzy(o.T, t) || t.length >= 4 && srFuzzy(o.S, t)" in SC)

# ---------------------------------------------------------------- S7. every tap lands somewhere
GO = fn("srGo")
ok("S7. taps are remembered", "srRemember(o.id)" in GO)
ok("S7. task/content opens its sheet", "supSheet(e)" in GO)
ok("S7. person filters to them", "TP.who = o.mid" in GO)
ok("S7. project filters to it, everyone", "TP.pj = o.pid" in GO and 'TP.who = "all"' in GO)
ok("S7. day lands on the month grid + scrolls",
   'TP.range = "month"' in GO and "TP.day = o.day" in GO and "#tmday" in GO)

# ---------------------------------------------------------------- S8. the sheet
ok("S8. box + results host", 'id="srQ"' in OP and 'id="srR"' in OP)
ok("S8. live on input, Enter takes the first",
   '"input", () => srPaint' in OP and 'srGo(0)' in OP)
ok("S8. no stale task key rides along",
   'delete $("#sheet").dataset.k' in OP)
ok("S8. «/» opens it on desktop", 'e.key === "/"' in SRC and "openSupSearch()" in SRC)
ok("S8. results are tappable rows with tags",
   'data-act="sr-go"' in SRC and "srHi(o.t, SR.toks)" in SRC)

# ---------------------------------------------------------------- S9. the paint (tokens only, thumb-sized)
for _sel in [".tsegw{", ".tsrch{", ".srch{", ".srbox{", ".srsec{", ".srow{", "#sheetmark{"]:
    ok(f"S9. css {_sel}", _sel in CSS.replace(" ", ""), _sel)
ok("S9. the box sticks while results scroll", "position:sticky" in CSS)
ok("S9. 44px targets", "min-height:44px" in CSS.replace(" ", ""))

# ---------------------------------------------------------------- S10. delegation
ok("S10. srch + sr-go actions wired",
   'act === "srch"' in SRC and 'act === "sr-go"' in SRC)

# ---------------------------------------------------------------- S11. the keyboard never covers the sheet
ok("S11. Android resizes the layout for the keyboard",
   "interactive-widget=resizes-content" in ME)
VV = fn("vvFit")
ok("S11. visible height tracked", '"--vvh"' in VV and "vv.height" in VV)
ok("S11. iOS glides the sheet up the keyboard's height",
   '"--vvy"' in VV and "kb > 120" in VV and "innerHeight - vv.height - vv.offsetTop" in VV)
ok("S11. resize + scroll both refit",
   'addEventListener("resize", vvFit)' in SRC and 'addEventListener("scroll", vvFit)' in SRC)
ok("S11. open rides transform (composited, motion-clean)",
   ".sheet.on{transform:translateY(var(--vvy,0px));" in CSS.replace(" ", ""))
ok("S11. height capped to the visible area, vh fallback kept",
   "max-height:88vh" in CSS.replace(" ", "")
   and "min(88dvh,calc(var(--vvh,100dvh)-16px))" in CSS.replace(" ", ""))

# ---------------------------------------------------------------- S12. slow-net boot order
ME_C = (ROOT / "static" / "c.html").read_text(encoding="utf8")
LT = fn("loadTeam")
ok("S12. one /team flight, shared", "TFLY" in LT and 'api("/team").then' in LT and "await TFLY" in LT)
ok("S12. support prefetches /team next to the fresh load, not after",
   "if (D && D.support && !RO) loadTeam(true);" in SRC)
ok("S12. the box opens before the team lands",
   OP.find("openSheet(`") < OP.find("await loadTeam(true)"))
ok("S12. skeleton now, retry on failure",
   "در راه‌ست" in OP and 'data-act="sr-retry"' in OP and 'act === "sr-retry"' in SRC)
ok("S12. me chat waits for the first data",
   "chatLazy();" in fn("load") and "\nchatLazy();\n" not in SRC)
ok("S12. c chat waits for the first data",
   "pushInit(); chatLazy();" in ME_C and "\nchatLazy();\n" not in ME_C)
ok("S12. the face flies first class",
   'fetchpriority="high"' in SRC and 'decoding="async"' in SRC)
APP = (ROOT / "app.py").read_text(encoding="utf-8")
ok("S12. /api/me preloads the avatar while the page parses",
   'rel=preload; as=image' in APP and "chat/av/" in APP)

# ---------------------------------------------------------------- S13. support projects browser
SEG = fn("segHTML")
ok("S13. projects button rides next to search",
   SEG.index('data-act="srch"') < SEG.index('data-act="spjs"') and 'aria-label="پروژه‌ها"' in SEG)
PG = fn("pageHTML")
ok("S13. three pages: projects, one project, one category",
   'p === "spjs"' in PG and 'p.startsWith("spj:")' in PG and 'p.startsWith("spc:")' in PG)
ok("S13. support-only, never read-only",
   '!D.support || RO' in PG and "فقط برای پشتیبان" in PG)
ok("S13. pjCard keeps its door, learns an override",
   "function pjCard(g, to)" in SRC and 'to || `pj:${esc(g.pid)}`' in SRC)
ok("S13. project page shows category cards, never rows",
   "spcCard(pid, k" in PG and PG.count("trow(") == 1)
ok("S13. category page reuses the team rows",
   "trow(e, own)" in PG and "tOwners()" in PG)
ok("S13. linked internals fold into their project",
   'e.link === pid' in SRC and '!e.link' in SRC)
RN = fn("render")
ok("S13. browsing projects is not the team view",
   '!PAGE().startsWith("sp")' in RN)
AD = fn("adoptT")
ok("S13. live team data repaints the browser",
   '!PAGE().startsWith("sp")' in AD)
ok("S13. live poll keeps fetching while browsing",
   '(VIEW === "team" || PAGE().startsWith("sp"))' in SRC)
OP = fn("openProjects")
ok("S13. the button lands on projects, fetching first",
   'goPage("spjs")' in OP and "!T" in OP and "loadTeam(true)" in OP)
ok("S13. one category per card, count first, bar under",
   ".spc{" in CSS and ".spc .f{" in CSS and ".spc .n{" in CSS)

# ---------------------------------------------------------------- S-live. behavior
r = subprocess.run(["node", str(ROOT / "tests" / "client" / "mesrch.mjs")],
                   capture_output=True, text=True, cwd=ROOT)
m = re.search(r"mesrch: (\d+) passed, (\d+) failed", r.stdout)
ok("S-live. mesrch.mjs green", r.returncode == 0 and m and m.group(2) == "0",
   (r.stdout.strip().splitlines() or [""])[-1][:120] + r.stderr[:80])
r = subprocess.run(["node", str(ROOT / "tests" / "client" / "mespjs.mjs")],
                   capture_output=True, text=True, cwd=ROOT)
m = re.search(r"mespjs: (\d+) passed, (\d+) failed", r.stdout)
ok("S-live. mespjs.mjs green", r.returncode == 0 and m and m.group(2) == "0",
   (r.stdout.strip().splitlines() or [""])[-1][:120] + r.stderr[:80])

print(f"\nmesrch: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
