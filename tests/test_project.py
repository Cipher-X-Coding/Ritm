#!/usr/bin/env python3
"""Project + month pages: status-first heroes, months as cards, pager.

Run:  python3 tests/test_project.py   (stdlib only, exit 0 = all green)

The rewrite (both pages rebuilt from scratch):
  project  hero (health + bottleneck + progress + next + next-month),
           decisions, months as detailed cards, connections row
  month    hero (progress + pulse + tiles + crew), client, contents,
           plan, changes, prev/next pager

Pins: composition + order of both pages, the retired markup gone
(.mo/.nm rows, crewBlock section, the dead animateRhythm call), and the
headers, menus, film/river ids and actions untouched.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "static" / "index.html").read_text(encoding="utf-8")

passed, failed = 0, 0


def ok(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print(f"FAIL  {name}" + (f"  ←  {extra}" if extra else ""))


def fn(name):
    """Source of `function name(` … its closing brace at column 0."""
    i = SRC.find(f"function {name}(")
    assert i >= 0, name
    j = SRC.find("\n}\n", i)
    return SRC[i:j]


# ---------------------------------------------------------------- P1. project page composition + order
P = fn("renderProjectPage")
for bit in ["${pstatHTML(p,h,m)}", "attentionHTML(p.id,true)", "monthCard(",
            "${tgCard(p)}", "${clientCard(p)}"]:
    ok(f"P1. project page has {bit[:22]}", bit in P, bit)
ok("P1. order: hero < decisions < months < connections",
   P.find("${pstatHTML(p,h,m)}") < P.find("${attn?") < P.find("monthCard(") < P.find("${clientCard(p)}"))
for gone in ["focusHTML(", "nextMonthHTML", "pulseHTML", 'class="mo"', "panel months",
             "stateOf(p)"]:
    ok(f"P1. retired `{gone}` gone from project page", gone not in P, gone)

# ---------------------------------------------------------------- P2. project hero
H = fn("pstatHTML")
for bit in ["status ${h.cls}", "focusOf(p)", "progressHTML(p,m,true)", "nextHTML(p)",
            "nextMonthMini(p)", "ps-div", 'aria-label="وضعیت پروژه"', "ps-line", "ps-top"]:
    ok(f"P2. hero has {bit[:22]}", bit in H, bit)
ok("P2. hero links to the bottleneck", 'onclick="go(\'${f.go}\')" role="link"' in H)

# ---------------------------------------------------------------- P3. next-month row
N = fn("nextMonthMini")
ok("P3. build actions kept", N.count("customNext(") == 2, N.count("customNext("))
for bit in ["ساخت ماه", "ساخت زودتر", "ps-nm", '"red"', '"hot"']:
    ok(f"P3. row has {bit}", bit in N, bit)
for gone in ["nextMonthHTML", 'class="nm', ".nm{"]:
    ok(f"P3. retired `{gone}` gone everywhere", gone not in SRC, gone)

# ---------------------------------------------------------------- P4. month card
C = fn("monthCard")
for bit in ["monthSheet(", "approvalBadge(p,m)", '<div class="prog">', '<i class="d"',
            '<i class="l"', "mc-meta", "جاری", "mc-num", "جابه‌جایی", "ضبط"]:
    ok(f"P4. card has {bit[:20]}", bit in C, bit)

# ---------------------------------------------------------------- P5. client card
L = fn("clientCard")
for bit in ["clientLink(", "صفحه کارفرما", "clic", "tgcard", "has_client_link"]:
    ok(f"P5. client card has {bit}", bit in L, bit)

# ---------------------------------------------------------------- P6. month hero
M = fn("mstatHTML")
for bit in ["progressHTML(p,m,true)", "pulseHTML(p,m)", "crewLine(p,m)",
            "ضبط</small>", "جابه‌جایی</small>", "عنوان‌ها</small>", "ماه بعد از</small>",
            'aria-label="وضعیت ماه"', '<div class="dates">']:
    ok(f"P6. month hero has {bit[:22]}", bit in M, bit)
ok("P6. pulse moved into the month hero", "pulseHTML" in M and "pulseHTML" not in P)

# ---------------------------------------------------------------- P7. crew row
W = fn("crewLine")
for bit in ["crewRoles(", "crewSheet(", "ms-crew", 'class="cw"', "نیروها", "تغییر"]:
    ok(f"P7. crew row has {bit}", bit in W, bit)
ok("P7. crewBlock retired", "crewBlock" not in SRC)

# ---------------------------------------------------------------- P8. month pager
G = fn("monthPager")
for bit in ["monthSheet(", "openProject(", "همه ماه‌ها", "pager", "pg-p", "pg-n",
            "if(!prev&&!next)"]:
    ok(f"P8. pager has {bit}", bit in G, bit)

# ---------------------------------------------------------------- P9. month page composition + order
MP = fn("renderMonthPage")
ok("P9. order: hero < client < film < river < pager",
   MP.find("mstatHTML") < MP.find("approvalBlock") < MP.find('id="film"')
   < MP.find('id="river"') < MP.find("monthPager"))
for bit in ['id="roots"', 'id="ccs"', 'id="ccSum"', 'id="fcap"', 'id="filmK"',
            "RV_PM={p,m}", "renderRiver(p,m)", "renderContents(p,m)", "resetShift(",
            "resetAll(", "openRiver("]:
    ok(f"P9. month keeps {bit}", bit in MP, bit)

# ---------------------------------------------------------------- P10. pulse mounts on the month page
ok("P10. pulse mounts on project + month",
   'if(ROUTE.v==="project"||ROUTE.v==="month")mountPulse(' in SRC)
ok("P10. dead animateRhythm call gone", "animateRhythm" not in SRC)

# ---------------------------------------------------------------- P11. CSS: new in, retired out
CSS = "\n".join(re.findall(r"<style.*?>(.*?)</style>", SRC, re.S))
for sel in [".pstat{", ".ps-top{", ".ps-line{", ".ps-div{", ".ps-nm{", ".mlist{",
            ".mocard{", ".mc-top{", ".mc-num{", ".mocard .prog{", ".mc-meta{",
            ".conns{", ".clic{", ".panel.mstat{", ".ms-crew{", ".pager{"]:
    ok(f"P11. css has {sel}", sel in CSS, sel)
for sel in [".months{", ".mo{", "a.mo{", ".panel.months", ".nm{"]:
    ok(f"P11. css retired {sel}", sel not in CSS, sel)

# ---------------------------------------------------------------- P12. headers, menus, addresses intact
ok("P12. project crumbs", 'crumbs([["#/projects","پروژه‌ها"]])' in P)
ok("P12. project menu", 'id="pm"' in P and "editProject(" in P and "delProject(" in P)
ok("P12. month menu",
   all(b in MP for b in ['id="mm"', "openClientPage(", "download(", "monthDetails(",
                                "delMonth(", "Excel میزیتو"]))
ok("P12. view-transition names kept",
   "vtName(p.id)" in P and "view-transition-name:m-" in MP)
ok("P12. project subline keeps the package meta",
   all(b in P for b in ["package_label", "reels_between", "recordings"]))
ok("P12. month subline kept",
   "last_publish.date" in MP and "next_start.date" in MP)
ok("P12. routes unchanged",
   '#/p/${p.id}/${m.month}' in SRC and "monthSheet(pid,month)" in SRC)

print(f"\nproject: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
