"""
Ritm project-plan engine (exports the Excel for Mizito).
Builds the 6-column operational Excel (عنوان | مسئول | تگ | تاریخ | لیست | توضیحات)
for an Instagram content project, following the agreed rules.
"""
import re
from datetime import timedelta

import jdatetime
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

# ----------------------------------------------------------------- constants
PACKAGES = {
    "economy": {
        "label": "اکونومی", "standard": 10, "slides": 2,
        "publish": [11, 14, 17, 20, 23, 26, 29, 32, 35, 38],
        "gap_after_last": 3,
    },
    "pro": {
        "label": "پرو", "standard": 16, "slides": 4,
        "publish": [11, 13, 15, 17, 19, 21, 23, 24, 26, 28, 30, 32, 34, 36, 38, 39],
        "gap_after_last": 2,
    },
    "premium": {
        "label": "پریمیوم", "standard": 20, "slides": 5,
        "publish": [11, 12, 14, 15, 17, 18, 20, 21, 23, 24, 26, 27, 29, 30, 32, 33, 35, 36, 38, 39],
        "gap_after_last": 2,
    },
}
NEXT_RULES = {
    "continuous": "بی‌وقفه: انتشار اول ماه بعد با ریتم پکیج ادامه پیدا می‌کنه (سناریونویسی ماه بعد = ۱۰ روز قبل از انتشار محتوای 01)",
    "formula8": "فرمول دستورالعمل: سناریونویسی ماه بعد = ۸ روز قبل از انتشار محتوای 01 ماه بعد",
}
WEEK = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"]
FIRST_PUBLISH_DAY = 11  # content 01 is published on day 11 counted from the first scenario-writing day
NEW_PROJECT_LEAD = 3    # classic lead, kept for /api/meta compat; new projects default to 0 (user-settable)

FRI_REC = ("جلسه ضبط طبق برنامه اولیه در روز جمعه قرار داشت و به دلیل عدم برگزاری جلسات در جمعه، "
           "به روز شنبه منتقل شد. کارفرما باید در جریان این تغییر قرار بگیرد.")
FRI_ANA = ("جلسه تحلیل طبق برنامه اولیه در روز جمعه قرار داشت و به دلیل عدم برگزاری جلسات در جمعه، "
           "به روز شنبه منتقل شد. کارفرما باید در جریان این تغییر قرار بگیرد.")


class PlanError(ValueError):
    """Input problem that must be resolved by the user (never guessed)."""


# ----------------------------------------------------------------- date helpers
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def parse_jdate(text):
    s = str(text or "").strip().translate(_FA_DIGITS)
    m = re.fullmatch(r"(\d{4})\s*[./\-]\s*(\d{1,2})\s*[./\-]\s*(\d{1,2})", s)
    if not m:
        raise PlanError(f"تاریخ «{text}» معتبر نیست. قالب درست: 1405.10.13")
    try:
        return jdatetime.date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        raise PlanError(f"تاریخ «{text}» در تقویم شمسی وجود نداره.")


def ccode(month, n):
    """Content code: 4 digits, the month first, then the content number — content 3 of month 7 is «0703»."""
    return f"{int(str(month).translate(_FA_DIGITS)):02d}{int(n):02d}"


def cnum(code):
    """«0703» -> 3"""
    return int(str(code).translate(_FA_DIGITS)[2:4])


def clabel(code):
    """What people see and say: the full 4-digit code, «0703» (month 07, content 03)."""
    return str(code).translate(_FA_DIGITS).strip()


def cmonth(code):
    """«0703» -> «07»"""
    return str(code).translate(_FA_DIGITS)[:2]


def fmt(d):
    return d.strftime("%Y.%m.%d")


def wd(d):
    return WEEK[d.weekday()]


def is_friday(d):
    return d.weekday() == 6


def date_info(d):
    return {"date": fmt(d), "weekday": wd(d), "gregorian": d.togregorian().isoformat()}


# ----------------------------------------------------------------- core
def _publish_days(package, n):
    table = PACKAGES[package]["publish"]
    if n > len(table):
        raise PlanError(
            f"برای پکیج {PACKAGES[package]['label']} فقط {len(table)} تاریخ انتشار در جدول استاندارد وجود داره؛ "
            f"تاریخ انتشار محتوای {len(table) + 1} به بعد تعریف نشده. تعداد محتوا رو اصلاح کنین.")
    return {i + 1: table[i] for i in range(n)}


def _gap_after(package, n):
    table = PACKAGES[package]["publish"]
    if n < len(table):
        return table[n] - table[n - 1]
    return PACKAGES[package]["gap_after_last"]


def _reports(package, n):
    """[(content_no, title, from, to, has_meeting)] — follows the package rules, trimmed to n contents."""
    if package == "economy":
        return [(n, f"گزارش عملکرد {n} محتوا", 1, n, True)]
    if package == "pro":
        out = []
        if n > 8:
            out.append((8, "گزارش عملکرد 8 محتوا", 1, 8, True))
        out.append((n, f"گزارش عملکرد {n} محتوا", 1, n, True))
        return out
    # premium: every 5 contents, final one covers all; meetings after 2nd and last report
    points = list(range(5, n, 5)) + [n]
    out = []
    for k, c in enumerate(points):
        last = c == n
        frm = 1 if last else c - 4
        title = f"گزارش عملکرد {n} محتوا" if last else "گزارش عملکرد 5 محتوا"
        has_meet = last or k == 1
        out.append((c, title, frm, c, has_meet))
    return out


def next_month_start(start, package, n, rule="continuous", lead=0):
    """Project start date of the next month, continuing the package publishing rhythm."""
    pub = _publish_days(package, n)
    next01 = pub[n] + _gap_after(package, n)            # counted from this month's scenario day 1
    offset = FIRST_PUBLISH_DAY - 1 if rule == "continuous" else 8
    scenario_next = start + timedelta(days=lead + next01 - 1 - offset)
    return scenario_next          # following months have no lead: start == scenario day 1


def start_from_first_publish(first_publish, lead=0):
    return first_publish - timedelta(days=FIRST_PUBLISH_DAY - 1 + lead)


def build_plan(p, rule="continuous"):
    """
    p = {name, start(jdate|str), month, package, contents, reels_between, recordings, lead}
    edit = "daily" (one edit every day from day 8 until all are done; every month built from round 32 on)
           | "cycle" (legacy: edit, edit, rest; months built before keep their dates)
    lead = days between project start and the first scenario-writing day
           (0 = the default: scenario starts on the project start date and day-0 tasks are the day before;
            3 = classic: day-0 tasks on the project start date, scenario writing 3 days later)
    returns (tasks, summary, warnings)
    """
    name = str(p["name"]).strip()
    if not name:
        raise PlanError("نام پروژه خالیه.")
    start = p["start"] if isinstance(p["start"], jdatetime.date) else parse_jdate(p["start"])
    month = f"{int(str(p['month']).translate(_FA_DIGITS)):02d}"
    package = p["package"]
    if package not in PACKAGES:
        raise PlanError("نوع پکیج نامعتبره.")
    n = int(p["contents"])
    nb = int(p["reels_between"])
    n_rec = int(p["recordings"])
    if n < 2:
        raise PlanError("تعداد محتوا باید حداقل ۲ باشه.")
    if nb < 0:
        raise PlanError("تعداد ریل بین اسلایدها نامعتبره.")
    if n_rec not in (1, 2):
        raise PlanError("تعداد ضبط باید ۱ یا ۲ باشه.")
    lead = int(p.get("lead") or 0)
    if lead < 0:
        raise PlanError("فاصله شروع پروژه تا سناریونویسی نامعتبره.")
    warnings = []

    PUBLISH = _publish_days(package, n)
    anchor = start + timedelta(days=lead)          # first scenario-writing day ("day 1" of the rules)
    day = lambda d: anchor + timedelta(days=d - 1)
    day0 = start if lead > 0 else day(0)

    slides = set(range(2, n + 1, nb + 1))
    code = lambda i: ccode(month, i)
    ctype = lambda i: "اسلایدی" if i in slides else "ریل"
    std_slides = PACKAGES[package]["slides"]
    if n == PACKAGES[package]["standard"] and len(slides) != std_slides:
        warnings.append(f"با {nb} ریل بین هر اسلاید، تعداد اسلایدها {len(slides)} می‌شه؛ "
                        f"تعداد استاندارد پکیج {PACKAGES[package]['label']} {std_slides} اسلایده.")

    half = (n + 1) // 2 if n_rec == 2 else n
    groups = [list(range(1, half + 1))] + ([list(range(half + 1, n + 1))] if n_rec == 2 else [])

    def group_desc(g, label):
        reels = [code(i) for i in g if i not in slides]
        sls = [code(i) for i in g if i in slides]
        return (f"کدهای محتوای {label}: {'، '.join(code(i) for i in g)}\n"
                f"محتوا های ریل: {'، '.join(reels) if reels else '-'}\n"
                f"محتوا های اسلایدی: {'، '.join(sls) if sls else '-'}")

    tasks = []

    def add(date, title, owner, tag, desc="", key=""):
        tasks.append({"date": date, "seq": len(tasks), "title": f"{title} | {name}",
                      "owner": owner, "tag": tag, "desc": desc, "key": key})

    def meeting(d):
        dt = day(d)
        return (dt + timedelta(days=1), True) if is_friday(dt) else (dt, False)

    # ---- recordings (second one exactly 14 days after the first)
    labels = ["ضبط اول", "ضبط دوم"]
    rec = []
    for r, g in enumerate(groups):
        b = 14 * r
        desc = group_desc(g, labels[r])
        R = f"r{r + 1}."
        add(day(1 + b), "سناریونویسی", "سناریونویس", "سناریونویسی", desc, R + "scen1")
        add(day(2 + b), "سناریونویسی روز دوم", "سناریونویس", "سناریونویسی", desc, R + "scen2")
        add(day(3 + b), "طراحی و ارسال فایل سناریو", "گرافیست", "ارسال فایل", "", R + "design")
        add(day(3 + b), "هماهنگی لوکیشن و تجهیزات جلسه ضبط", "پشتیبان", "تماس", "", R + "loc")
        add(day(4 + b), "پیگیری تاییدیه سناریو", "پشتیبان", "تماس", "", R + "approve")
        add(day(4 + b), "یادآوری جلسه ضبط", "پشتیبان", "تماس", "", R + "remind")
        md, mv = meeting(5 + b)
        rec.append({"orig": day(5 + b), "final": md, "moved": mv})
        add(md, "جلسه ضبط", "فیلمبردار، دستیار فیلمبردار، سناریونویس", "ضبط", FRI_REC if mv else "", R + "rec")
        add(day(6 + b), "فیدبک جلسه ضبط", "پشتیبان", "تماس", "", R + "feedback")
        add(day(6 + b), "رافکات و تحویل محتوا ها به ادیتور", "مسئول رافکات", "رافکات", desc, R + "rough1")
        add(day(7 + b), "رافکات و تحویل محتوا ها به ادیتور روز دوم", "مسئول رافکات", "رافکات", desc, R + "rough2")

    # ---- day 0
    if n_rec == 1:
        rec_txt = f"جلسه ضبط در تاریخ {fmt(rec[0]['final'])} ({wd(rec[0]['final'])}) انجام می‌شه."
    else:
        rec_txt = (f"جلسات ضبط در تاریخ‌های {fmt(rec[0]['final'])} ({wd(rec[0]['final'])}) و "
                   f"{fmt(rec[1]['final'])} ({wd(rec[1]['final'])}) انجام می‌شن.")
    rec_txt += " پشتیبان می‌تونه زمان ضبط رو با توجه به برنامه میزیتو یک یا دو روز جابه‌جا کنه."
    add(day0, "هماهنگی تایم ضبط با کارفرما و فیلمبردار", "پشتیبان", "تماس", rec_txt, "d0.call")
    add(day0, "طراحی و ارسال تقویم محتوایی", "گرافیست", "ارسال فایل", "", "d0.calendar")

    # ---- edit: one a day from day 8 until done ("daily"), or the legacy (edit, edit, rest) cycle;
    #      never before the recording's roughcut
    if p.get("edit", "cycle") == "daily":
        cycle = list(range(8, 400))
    else:
        cycle = [d for d in range(8, 400) if (d - 8) % 3 != 2]
    avail = {i: (8 if i <= half else 22) for i in range(1, n + 1)}
    edit_day = {}
    pos = 0
    for i in range(1, n + 1):
        while cycle[pos] < avail[i]:
            pos += 1
        edit_day[i] = cycle[pos]
        pos += 1
    for i in range(1, n + 1):
        add(day(edit_day[i]), f"ادیت محتوای {code(i)} {ctype(i)}",
            "ادیتور اسلایدی، مدیرپروژه" if i in slides else "ادیتور، مدیرپروژه", "ادیت", "", f"edit.{i}")

    # ---- send / publish / trial
    for i in range(1, n + 1):
        D = PUBLISH[i]
        if not edit_day[i] < D - 2:
            warnings.append(f"ادیت محتوای {code(i)} ({fmt(day(edit_day[i]))}) دیرتر از ارسال فایل اون "
                            f"({fmt(day(D - 2))}) تموم می‌شه.")
        add(day(D - 2), f"ارسال فایل ادیت محتوای {code(i)} {ctype(i)}", "مدیرپروژه", "ارسال فایل", "", f"send.{i}")
        add(day(D), f"انتشار محتوای {code(i)} {ctype(i)}", "ادمین انتشار", "انتشار", "", f"pub.{i}")
        add(day(D + 1), f"تریال محتوای {code(i)} {ctype(i)}", "ادمین انتشار", "انتشار", "", f"trial.{i}")

    # ---- reports & analysis meetings
    meetings = []
    for c, title, a, z, has_meet in _reports(package, n):
        rd = PUBLISH[c] + 1
        add(day(rd), title, "گرافیست, سناریونویس", "گزارش", f"گزارش عملکرد محتوا های {code(a)} تا {code(z)}", f"rep.{c}")
        if has_meet:
            add(day(rd), "یادآوری جلسه تحلیل", "پشتیبان", "تماس", "", f"rep.{c}.remind")
            md, mv = meeting(rd + 1)
            meetings.append({"orig": day(rd + 1), "final": md, "moved": mv})
            add(md, "جلسه تحلیل", "مسئول جلسات", "جلسه", FRI_ANA if mv else "", f"meet.{c}")

    # ---- next month / planning
    last_pub_day = PUBLISH[n]
    last_pub = day(last_pub_day)
    next01_day = last_pub_day + _gap_after(package, n)
    offset = FIRST_PUBLISH_DAY - 1 if rule == "continuous" else 8
    next_scenario = day(next01_day - offset)
    next_start = next_scenario                     # lead only applies to a project's first month
    plan_day = last_pub_day - 10
    proj_day = lambda d: d + lead                  # rule-day -> project-day number
    add(day(plan_day), "برنامه ریزی ماه جدید پروژه", "مدیرپروژه", "برنامه‌ریزی",
        f"آخرین انتشار پروژه جاری: روز {proj_day(last_pub_day)} پروژه، تاریخ {fmt(last_pub)}. "
        f"برنامه‌ریزی ماه جدید باید 10 روز قبل از آخرین انتشار انجام بشه.", "planning")

    tasks.sort(key=lambda t: (t["date"].togregorian(), t["seq"]))

    summary = {
        "name": name,
        "month": month,
        "package": PACKAGES[package]["label"],
        "contents": n,
        "reels": n - len(slides),
        "slides": [code(i) for i in sorted(slides)],
        "recordings": n_rec,
        "start": date_info(start),
        "lead": lead,
        "scenario_start": date_info(anchor),
        "first_publish": date_info(day(PUBLISH[1])),
        "last_publish": {**date_info(last_pub), "day": proj_day(last_pub_day)},
        "next01_publish": date_info(day(next01_day)),
        "next_start": date_info(next_start),
        "end": date_info(next_start - timedelta(days=1)),
        "planning": date_info(day(plan_day)),
        "recording_sessions": [{**date_info(r["final"]), "moved": r["moved"],
                                "codes": f"{code(groups[k][0])} تا {code(groups[k][-1])}"}
                               for k, r in enumerate(rec)],
        "analysis_meetings": [{**date_info(m["final"]), "moved": m["moved"]} for m in meetings],
        "rows": len(tasks),
        "rule": rule,
    }
    return tasks, summary, warnings


def write_excel(tasks, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "برنامه پروژه"
    ws.sheet_view.rightToLeft = True
    ws.append(["عنوان", "مسئول", "تگ", "تاریخ", "لیست", "توضیحات"])
    for t in tasks:
        ws.append([t["title"], t["owner"], t["tag"], fmt(t["date"]), "در حال انجام", t["desc"] or None])
    thin = Side(style="thin", color="BFBFBF")
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF", name="Tahoma")
        c.fill = PatternFill("solid", fgColor="305496")
        c.alignment = Alignment(horizontal="center", vertical="center")
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.font = Font(name="Tahoma", size=10)
            c.alignment = Alignment(vertical="center", wrap_text=True, horizontal="right")
            c.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        row[3].alignment = Alignment(horizontal="center", vertical="center")
    for col, w in zip("ABCDEF", [58, 34, 14, 13, 14, 70]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    wb.save(path)
