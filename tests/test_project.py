#!/usr/bin/env python3
"""Month page: tap a project, land in its month, everything categorized.

Run:  python3 tests/test_project.py   (stdlib only, exit 0 = all green)

The design (the project page is gone; the month is the only project view):
  tap project     -> its current month, months one tap away (chips)
  top of month    -> one slim line (progress + client badge -> client sheet),
                     the next thing (tap to jump), the crew strip
  body of month   -> categorized rows (5 loud groups + everything else),
                     folding sticky headers with mini progress, an «امروز»
                     divider above late rows; each row ticks, moves and
                     opens like home
  per content     -> «مسیر محتوا» in the row's own menu (titles live there)

Pins: the redirect, chips, slim line, categories, journey item, the full
month menu, the retired heroes/cards/pager gone, and every kept behavior.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
CSS = "\n".join(re.findall(r"<style.*?>(.*?)</style>", SRC, re.S))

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


# ---------------------------------------------------------------- R1. a project IS its current month
V = fn("renderView")
ok("R1. project route redirects (replace, before anything else)",
   'ROUTE.v==="project"' in V and "curMonth(pp)" in V
   and 'go(`#/p/${pp.id}/${cm.month}`,{replace:true})' in V
   and V.find('ROUTE.v==="project"') < V.find('use("v:"'))
ok("R1. month-less projects bounce to the list, then offer the way out",
   'go("#/projects",{replace:true})' in V and "nokMonthSheet(pp)" in V)
ok("R1. renderProjectPage is gone", "function renderProjectPage(" not in SRC)
O = fn("openProject")
for bit in ["curMonth(p)", "`#/p/${pid}/${m.month}`", "nokMonthSheet(p)"]:
    ok(f"R1. openProject: {bit[:26]}", bit in O, bit)
ok("R1. the dead «هنوز ماهی نداره» toast is gone", "هنوز ماهی نداره" not in SRC)

# ---------------------------------------------------------------- R2. month chips
H = fn("mchipsHTML")
for bit in ["mchips", "role=\"tablist\"", "p.months.map", 'class="rchip',
            "monthSheet(", "ماه ${faNum", "aria-selected", "customNext(",
            "+ ماه ${faNum(p.next.month)}", "rchip add"]:
    ok(f"R2. chips: {bit[:26]}", bit in H, bit)

# ---------------------------------------------------------------- R3. slim status line
L = fn("mlineHTML")
for bit in ["mline", "approvalSheet(", "approvalBadge(p,m)", '<div class="prog">',
            '<i class="d"', '<i class="l"', "منتشر شد", "اولین انتشار",
            "انتشاری ثبت نشده", "role=\"link\"", "chev"]:
    ok(f"R3. slim line: {bit[:24]}", bit in L, bit)

# ---------------------------------------------------------------- R4. client sheet (was the client block)
A = fn("approvalSheet")
for bit in ["openSheet(", "کارفرما — ماه", "approved", "changes_requested", "pending",
            "sendCalendar(", "approvalAction(", "clientLink(", "client_changes",
            "'approve'", "'resolve'"]:
    ok(f"R4. sheet: {bit[:24]}", bit in A, bit)
ok("R4. titles note points at the journey (no film strip left)",
   "«مسیر محتوا»" in A and "نوار بالا" not in A)
ok("R4. approvalBlock is gone", "function approvalBlock(" not in SRC)

# ---------------------------------------------------------------- R5. categories
for bit in ['{id:"publish",t:"انتشارها"}', '{id:"trial",t:"تریال‌ها"}',
            '{id:"recording",t:"ضبط‌ها"}', '{id:"meeting",t:"جلسه‌ها"}',
            '{id:"report",t:"گزارش‌ها"}', '{id:"etc",t:"سایر کارها"}']:
    ok(f"R5. MCAT: {bit[6:20]}", bit in SRC, bit)
C = fn("catHTML")
for bit in ['class="cat', "data-fk=", "foldCat(", "aria-expanded",
            '<button type="button" class="section-t"', 'class="cbar"',
            '<i class="d"', '<i class="l"', 'class="n"',
            "از ${faNum(all.length)}", 'class="grow"', 'class="cat-b"',
            "e.d>=s&&e.d<TODAY", '<div class="tasks">', "late.map(mcatRow)",
            "rest.map(mcatRow)", 'class="tdiv"', ">امروز<",
            "donebox", "انجام‌شده", "کاری ثبت نشده",
            ".sort((a,b)=>a.d-b.d)", ".sort((a,b)=>b.d-a.d)"]:
    ok(f"R5. groups: {bit[:24]}", bit in C, bit)
ok("R5. divider only splits late from the rest",
   "late.length&&rest.length" in C)
ok("R5. folds remembered", "const FOLDED=new Set()" in SRC)
F = fn("foldCat")
for bit in ["FOLDED.add(fk)", "FOLDED.delete(fk)", 'toggle("fold",on)',
            'setAttribute("aria-expanded"']:
    ok(f"R5. fold: {bit[:24]}", bit in F, bit)
R = fn("mcatRow")
for bit in ["انتشار", "تریال", "محتوای ${cnum(e.code)}", "ctitle", "جلسه ضبط",
            "جلسه تحلیل", "گزارش عملکرد", "OTHER[e.kind]", "KIND[e.kind].t",
            "wname(e.d)", "nice(e.d)", '<b class="bad">', "عقب اعلام شد",
            "از جمعه منتقل شد", "محتواهای ${faNum(e.codes)}", "evRow(e,{title,sub,id:",
            'id:"mr-"', "esc(e.key)"]:
    ok(f"R5. row: {bit[:26]}", bit in R, bit)
ok("R5. evRow takes an optional id", '${o.id?` id="${o.id}"`:""}' in fn("evRow"))

# ---------------------------------------------------------------- R6. journey in the row menu
ok("R6. «مسیر محتوا» for publish/trial rows with a code",
   'id:"journey"' in SRC and 't:"مسیر محتوا"' in SRC
   and '(e.kind==="publish"||e.kind==="trial")&&e.code' in SRC)
ok("R6. journey opens the content sheet",
   "contentSheet(k[0],k[1],je.code)" in SRC)
ok("R6. titles stay editable in the journey",
   'id="csT"' in SRC and "editTitle(t,pid,month,code" in SRC)

# ---------------------------------------------------------------- R7. header + the full menu
MP = fn("renderMonthPage")
ok("R7. title is name + month, name morphs from the card",
   "document.title=`${p.name}، ماه ${m.month}`" in MP
   and "view-transition-name:${vtName(p.id)}" in MP
   and "view-transition-name:m-" not in MP)
ok("R7. crumbs go home only", '[["#/projects","پروژه‌ها"]]' in MP
   and "#/p/${p.id}" not in MP.split('$("#content")')[0])
ok("R7. subline is just the date range",
   "تا ${nice(parseJ(s.last_publish.date))}" in MP and "منتشر شد" not in MP.split('$("#content")')[0])
for bit in ["openClientPage(", "linkTelegram(", "crewSheet(", "monthDetails(",
            "download(", "Excel میزیتو", "Excel تغییرات", "editProject(",
            "delMonth(", "delProject("]:
    ok(f"R7. menu: {bit[:20]}", bit in MP, bit)
ok("R7. two danger items", MP.count('class="danger"') == 2, MP.count('class="danger"'))

# ---------------------------------------------------------------- R8. body order, no film, no river
ok("R8. order: chips < slim < next < crew < categories < changes",
   MP.find("mchipsHTML") < MP.find("mlineHTML") < MP.find("mnextHTML")
   < MP.find("mcrewHTML") < MP.find("catHTML")
   < MP.find("تغییر نسبت به برنامه اولیه"))
ok("R8. swipe bound for the rows", 'bindSwipe($("#content"))' in MP)
ok("R8. sticky headers measured after render", "stickCats()" in MP)
for gone in ["renderRiver(", "renderContents(", "RV_PM=", "RIVER_OPEN", 'id="film"',
             'id="river"', 'id="roots"', 'id="ccs"', "openRiver(", "mstatHTML",
             "monthPager", "approvalBlock("]:
    ok(f"R8. month has no {gone}", gone not in MP, gone)

# ---------------------------------------------------------------- R11. the next thing
N = fn("mnextHTML")
for bit in ["mnext", "بعدی:", "jumpRow(", "rel(nx.d)", "KIND[e.kind]",
            "e.d>=TODAY", '"recording","meeting","planning","calendar","report"',
            "mnext late", "کار عقب‌افتاده", "ببینیم", 'role="link"']:
    ok(f"R11. chip: {bit[:26]}", bit in N, bit)
NX = fn("nxLabel")
for bit in ['"انتشار"', '"تریال"', "محتوای ${cnum(e.code)}", "جلسه ضبط",
            "جلسه تحلیل", "گزارش عملکرد", "KIND[e.kind].t"]:
    ok(f"R11. label: {bit[:24]}", bit in NX, bit)
J = fn("jumpRow")
for bit in ['getElementById("mr-"+key)', 'closest(".cat")',
            "FOLDED.delete(cat.dataset.fk)", 'closest("details")',
            "scrollIntoView({block:\"center\"", 'behavior:RM()?"auto":"smooth"',
            'classList.add("flash")', "remove(\"flash\")"]:
    ok(f"R11. jump: {bit[:26]}", bit in J, bit)

# ---------------------------------------------------------------- R12. crew strip + sticky headers
W = fn("mcrewHTML")
for bit in ["mcrew", "crewRoles()", "crewSheet(", "نیروها",
            "هنوز ثبت نشده", 'role="link"', 'class="cw"', 'class="mh"',
            "names.join("]:
    ok(f"R12. crew: {bit[:24]}", bit in W, bit)
ok("R12. headers stick under the nav",
   ".cat>.section-t{position:sticky" in CSS)
ok("R12. stickiness measured, not guessed",
   'querySelector(".bar")' in SRC and "offsetHeight" in fn("stickCats")
   and 'querySelectorAll(".cat>.section-t")' in fn("stickCats"))
ok("R12. re-measured on resize (month only)",
   'addEventListener("resize"' in SRC and 'ROUTE.v==="month"' in SRC)
ok("R12. jump flash reuses srflash (no new keyframe)",
   ".ev.flash{animation:srflash 1.4s ease}" in CSS
   and "@keyframes rowflash" not in CSS)

# ---------------------------------------------------------------- R9. retired, gone everywhere
for gone in ["function pstatHTML(", "function nextMonthMini(", "function monthCard(",
             "function clientCard(", "function tgCard(", "function mstatHTML(",
             "function crewLine(", "function monthPager(", "function pulseHTML(",
             "mountPulse(!", 'ROUTE.v==="project")mountPulse',
             ".st ${h.cls}", "panel pstat", "panel mstat"]:
    ok(f"R9. js retired: {gone[:28]}", gone not in SRC, gone)
for gone in [".pstat{", ".ps-top{", ".ps-line{", ".ps-div{", ".ps-nm{", ".mlist{",
             ".mocard{", ".conns{", ".clic{", ".panel.mstat{", ".ms-crew{", ".pager{",
             ".panel{", ".panel .prog.big", ".prog.big", ".crewline{",
             ".crewline .cw{", ".crewline small"]:
    ok(f"R9. css retired: {gone}", gone not in CSS, gone)
for sel in [".mchips{", ".mchips .rchip{", ".mchips .rchip.add{", ".mline{",
            ".mline .chev{", ".cat{", ".cat>.section-t{",
            ".cat>.section-t .chev{", ".cat.fold>.section-t .chev{",
            ".cat.fold .cat-b{", ".cbar{", ".cbar .d{", ".cbar .l{",
            ".tdiv{", ".mnext{", ".mnext .dot{", ".mnext.late .dot{",
            ".mcrew{", ".mcrew .cw{", ".ev.flash{"]:
    ok(f"R9. css new: {sel}", sel in CSS, sel)

# ---------------------------------------------------------------- R10. kept behavior
ok("R10. month route + aliases", "monthSheet(pid,month)" in SRC
   and "const monthSummary=monthSheet" in SRC)
ok("R10. taskSheet links to the month",
   "صفحه ماه" in SRC and "صفحه پروژه" not in SRC)
ok("R10. changes block keeps its resets", "resetShift(" in MP and "resetAll(" in MP)
ok("R10. pulse still paints the result sheet",
   "mountPulse(true,$(\"#resPulse\"))" in SRC)
ok("R10. cards keep progress + focus + next",
   "progressHTML(p,m)" in SRC and "focusHTML(p,true)" in SRC and "nextHTML(p)" in SRC)
ok("R10. project decisions still live on Today",
   "decisionsHTML()" in SRC and "attentionHTML(pid" in SRC)
ok("R10. crew sheet reachable", "function crewSheet(" in SRC and "crewPicker(" in SRC)

# ---------------------------------------------------------------- R13. no month-less dead ends
S = fn("nokMonthSheet")
for bit in ["openSheet(", "هیچ ماهی نداره", 'id="nokDel"', "delProject(p.id)"]:
    ok(f"R13. way-out sheet: {bit[:26]}", bit in S, bit)
D = fn("delMonth")
ok("R13. deleting the last month deletes the project (no new shells)",
   "p.months.length<=1" in D and "delProject(pid)" in D)
ok("R13. month menu labels the cascade honestly",
   'p.months.length<=1?"حذف پروژه":"حذف این ماه"' in MP)

# ---------------------------------------------------------------- R14. day 1 IS the scenario day (lead is opt-in)
APP = (ROOT / "app.py").read_text(encoding="utf-8")
for bit in ['mode:"start",date:null,lead:0', 'tok("lead")', "بدون آماده‌سازی",
            "f.date-(META.first_publish_day-1)-f.lead", "lead_days:f.lead",
            'stepper("fLead",f.lead,()=>0,()=>14',
            "سناریونویسی از همون روز شروع پروژه شروع می‌شه"]:
    ok(f"R14. ui: {bit[:30]}", bit in SRC, bit)
ok("R14. preview and sheet follow the form's own lead",
   "preview({start:startOf(),pkg:f.pkg,n:f.n,lead:f.lead,recs:+f.recs})" in SRC
   and "META.new_project_lead" not in SRC)
ok("R14. server reads lead_days, 0 when absent, clamped",
   'to_int(b.get("lead_days"), 0)' in APP and "min(max(" in APP.split('b.get("lead_days")')[0][-40:])
ok("R14. later months never inherit the lead",
   'project.get("lead_days", 0) if project.get("first_month") == month else 0' in APP)
ok("R14. engine default still documented next to the math",
   "NEW_PROJECT_LEAD" in (ROOT / "engine.py").read_text(encoding="utf-8"))

print(f"\nproject: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
