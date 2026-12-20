#!/usr/bin/env python3
"""Motion system: one easing language + one time scale + one keyframe per motion.

Run:  python3 tests/test_motion.py   (stdlib only, exit 0 = all green)

The system (same :root block on all 5 pages; motion is mode-independent):
  easings  --m-out --m-spring --m-ios        (each bezier used once: in its token)
  time     --t-tap .15  --t-ui .2  --t-soft .25  --t-move .3
           --t-flow .4  --t-enter .45  --t-slow .6  --t-hero .8
Deliberately literal: press/delay craft under .12s, ambient loops at/over 1s,
and the 0s visibility trick. Named CSS keywords (ease, linear, ease-out,
ease-in-out) are shared language too — only hardcoded beziers are banned.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["index", "me", "c", "studio", "shoot"]

EASE = {
    "m-out": "cubic-bezier(.2,.8,.2,1)",
    "m-spring": "cubic-bezier(.34,1.42,.52,1)",
    "m-ios": "cubic-bezier(.32,.72,0,1)",
}
TIME = {
    "t-tap": ".15s", "t-ui": ".2s", "t-soft": ".25s", "t-move": ".3s",
    "t-flow": ".4s", "t-enter": ".45s", "t-slow": ".6s", "t-hero": ".8s",
}
# every UI time in [.12s, 1s) must come from the scale
SCALE_OK = {".12", ".15", ".16", ".18", ".2", ".22", ".25", ".26", ".28",
            ".3", ".32", ".35", ".38", ".4", ".42", ".45", ".46", ".5",
            ".52", ".55", ".6", ".7", ".75", ".8", ".9"}

KEYFRAMES = {
    "index": {"rise", "pulse", "pop", "draw", "beatring", "pulse2", "pulseR",
              "settle", "slideIn", "rvpulse", "rvshake", "cjflash", "rvblink",
              "vtInF", "vtOutF", "vtInB", "vtOutB", "vtFade", "vtRise",
              "barGrow", "bump", "rpLand", "shimmer", "lnDot", "isIn", "scan", "ubar",
              "tokShake", "srflash", "luxBreathe", "ring",
              "lnRing", "lnBar", "lnRise", "beatThump"},
    "me": {"skm", "fade", "cfTip", "mqGo", "luxBreathe"},
    "c": {"skm", "fade", "cfTip", "cfPop", "barShine", "nPulse", "luxBreathe"},
    "studio": {"pulse", "fade", "luxBreathe"},
    "shoot": {"fade", "luxBreathe"},
}
RETIRED_DUPS = ["beatdraw", "tIn", "tabPop", "chkPop", "chkRing", "ptRing",
                "sheetIn", "rpIn", "lnPop", "pgCard"]

# layout-driven transitions that earn their keep (drag physics, size morphs,
# progress fills). Everything else must stay composited (transform/opacity/
# paint only). `right` in scan is gone — it travels on transform now.
LAYOUT_ALLOW = {
    "index": {".prog .bar i", ".rv-ll", ".rv-body", ".rv-lane", ".rp",
              ".rp.drag", ".cj-rail span", "body", ".rv-vl", ".rv-vbody",
              "#river.vert .rv-lane", "#river.vert .rp.drag", ".nav::before",
              ".island", ".fr-dev", ".tray", ".tbar i"},
    "me": {".m41-bar .d", ".m41-bar .l"},
    "c": {".c-bar i"},
    "studio": set(),
    "shoot": set(),
}
LAYOUT_PROPS = {"width", "height", "top", "right", "left", "bottom",
                "margin", "padding", "flex"}
KILL = "@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}"

passed, failed = 0, 0


def ok(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print(f"FAIL  {name}" + (f"  ←  {extra}" if extra else ""))


def css_of(page):
    s = (ROOT / "static" / f"{page}.html").read_text(encoding="utf-8")
    return "\n".join(re.findall(r"<style.*?>(.*?)</style>", s, re.S))


def rules(css):
    out = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel = m.group(1).strip().split("\n")[-1].strip()
        if sel.startswith("@"):
            continue
        out.append((sel, m.group(2)))
    return out


def keyframes(css):
    """name -> body (brace-matched; bodies hold nested frames)."""
    out, counts = {}, {}
    for m in re.finditer(r"@keyframes ([\w-]+)\{", css):
        d, i = 1, m.end()
        while i < len(css) and d:
            d += (css[i] == "{") - (css[i] == "}")
            i += 1
        counts[m.group(1)] = counts.get(m.group(1), 0) + 1
        out[m.group(1)] = re.sub(r"\s+", " ", css[m.end():i - 1]).strip()
    return out, counts


def main():
    css, full, kfs = {}, {}, {}
    for page in PAGES:
        full[page] = (ROOT / "static" / f"{page}.html").read_text(encoding="utf-8")
        css[page] = css_of(page)
        mcss = (ROOT / "static" / "tokens.css").read_text(encoding="utf-8") + chr(10) + css[page]
        kfs[page], counts = keyframes(css[page])

        # 1. token block in the light :root (dark must not redefine motion)
        m = re.search(r":root\{([^{}]*--bg:[^{}]*)\}", mcss.replace("\n", " "))
        light_root = m.group(1) if m else ""
        defs = dict(re.findall(r"--([\w-]+):([^;}]*);?", light_root))
        for tok, want in {**EASE, **TIME}.items():
            ok(f"{page}: --{tok} == {want}", defs.get(tok) == want,
               defs.get(tok, "—missing—")[:50])
        dark_has_motion = False
        for m in re.finditer(r"@media\s*\(prefers-color-scheme\s*:\s*dark\)\s*\{", css[page]):
            d, i = 1, m.end()
            while i < len(css[page]) and d:
                d += (css[page][i] == "{") - (css[page][i] == "}")
                i += 1
            if re.search(r"--[mt]-", css[page][m.start():i]):
                dark_has_motion = True
        ok(f"{page}: dark redefines no motion token", not dark_has_motion)

        # 2. old easing names are gone
        ok(f"{page}: no var(--spring|--out|--ios)",
           not re.search(r"var\(--(spring|out|ios)\)", full[page]))

        # 3. no hardcoded bezier in CSS outside the token defs
        nocss = re.sub(r"--[mt]-[\w-]+:[^;}]+[;}]", "", css[page])
        ok(f"{page}: no hardcoded cubic-bezier in CSS",
           "cubic-bezier(" not in nocss, re.findall(r".{0,30}cubic-bezier.{0,20}", nocss)[:1])

        # 4. the time rule: [.12s, 1s) only via var(--t-*)
        bad = []
        for decl in re.findall(r"(?:transition|animation)[a-z-]*:([^;}]+)", nocss):
            bare = re.sub(r"var\(--t-[\w-]+\)", "", decl)
            for t in re.findall(r"(?<![\d.])(\d*\.?\d+)s(?![a-zA-Z])", bare):
                v = float(t)
                if v != 0 and not (v < 0.12 or v >= 1.0):
                    bad.append(f"{t}s in `{decl.strip()[:60]}`")
        ok(f"{page}: UI times come from --t-*", not bad, "; ".join(bad[:3]))

        # 5. keyframe inventory: exact set, each defined once
        ok(f"{page}: keyframe set == expected",
           set(kfs[page]) == KEYFRAMES[page],
           f"extra={set(kfs[page]) - KEYFRAMES[page]} missing={KEYFRAMES[page] - set(kfs[page])}")
        dup = [k for k, n in counts.items() if n > 1]
        ok(f"{page}: no keyframe defined twice", not dup, str(dup))
        for dead in RETIRED_DUPS:
            ok(f"{page}: @{dead} retired", f"@keyframes {dead}" not in css[page])

        # 7. no transition:all, 8. layout transitions only where allowlisted
        ok(f"{page}: no transition:all",
           not re.search(r"transition\s*:\s*all\b", css[page]))
        seen_allow = set()
        for sel, body in rules(css[page]):
            tm = re.search(r"transition:([^;}]+)", body)
            if not tm:
                continue
            props = set()
            for item in tm.group(1).split(","):
                w = item.strip().split()
                if w and re.fullmatch(r"[a-z-]+", w[0]):
                    props.add(w[0].split("-")[0] if w[0] in
                              ("margin-top", "margin-bottom", "padding-top") else w[0])
            bad_props = {p.split("-")[0] if p.startswith(("margin", "padding")) else p
                         for p in props} & LAYOUT_PROPS
            if bad_props:
                ok(f"{page}: `{sel}` layout transition allowlisted",
                   sel in LAYOUT_ALLOW[page], str(bad_props))
                seen_allow.add(sel)
        for sel in LAYOUT_ALLOW[page]:
            ok(f"{page}: allowlist `{sel}` still exists", sel in seen_allow)

        # 9. reduced-motion kill-switch + 13. braces
        # (index keeps the fancier variant: .01ms keeps animationend firing,
        #  pseudo-elements + view-transitions covered)
        if page == "index":
            flat = re.sub(r"\s+", "", full[page])
            ok("index: reduced-motion kill-switch",
               "prefers-reduced-motion:reduce" in flat
               and "transition-duration:.01ms!important" in flat
               and "::view-transition-group(*)" in flat)
        else:
            ok(f"{page}: reduced-motion kill-switch", KILL in full[page])
        ok(f"{page}: braces balanced",
           full[page].count("{") == full[page].count("}"))

    # 6. cross-page identity: shared air, same breath
    for name, pages in [("fade", ["me", "c", "studio", "shoot"]),
                        ("luxBreathe", PAGES),
                        ("cfTip", ["me", "c"]), ("skm", ["me", "c"])]:
        bodies = {kfs[p].get(name) for p in pages}
        ok(f"shared: @{name} identical on {','.join(pages)}",
           len(bodies) == 1, str(bodies)[:80])

    # merge pins: one name per motion, used everywhere it should be
    idx = css["index"]
    ok("index: draw x4 (tile + tick + check + beat)", idx.count("animation:draw ") == 4, idx.count("animation:draw "))
    ok("index: pop x5 (one + 4 retargets)", idx.count("animation:pop ") == 5, idx.count("animation:pop "))
    ok("index: rise x6 (five + sheet)", len(re.findall(r"animation:rise[ .]", idx)) == 6)
    ok("index: ring carries var(--ring", "scale(var(--ring,2))" in kfs["index"].get("ring", ""))
    ok("index: 3 ring usages set --ring", idx.count("--ring:") == 3, idx.count("--ring:"))
    ok("me: pgCard usages became fade", css["me"].count("animation:fade") >= 2)
    ok("index: scan travels on transform",
       "translateX" in kfs["index"].get("scan", "") and "right:" not in kfs["index"]["scan"])
    ok("index: .first .mon is a size container",
       re.search(r"\.first \.mon\{[^}]*container-type\s*:\s*inline-size", idx) is not None)

    # launch: every entry tunes in (index only)
    ln = full["index"]
    for bit in ['<div class="ln-aurora">', '<div class="ln-rings"><i></i><i></i><i></i></div>',
                '<div class="ln-word">ریتم</div>',
                '<div class="ln-eq"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>',
                'id="lnStatus"', 'id="lnFill"', 'class="ln-track"']:
        ok(f"index: launch markup {bit[5:30]}", bit in ln, bit)
    ok("index: launch shows every time (no once-per-session gate)",
       "ritm.l" not in ln)
    ok("index: reduced motion still skips launch",
       'getElementById("launch").remove()' in ln)
    for ph in ['lnPhase("در حال اتصال…",.15)', 'lnPhase("خواندن برنامه…",.55)',
               'lnPhase("آماده‌سازی…",.85)', 'st.textContent="آماده شد ✓"']:
        ok(f"index: launch phase {ph[9:32]}", ph in ln, ph)
    ok("index: launch progress rides --p",
       'setProperty("--p"' in ln and "scaleX(var(--p,0))" in idx)
    ok("index: launch min time",
       "LN_MIN=1050" in ln and "Math.max(0,LN_MIN-performance.now())" in ln)
    ok("index: tap or key skips launch",
       '["pointerdown","keydown"]' in ln)
    ok("index: launch exit fades the core, flies the tile",
       '".ln-word,.ln-eq,.ln-status,.ln-track"' in ln
       and "translate(${dx}px,${dy}px) scale(${s})" in ln)
    ok("index: launch entrance staggers hero + content",
       '"main .hero"' in ln and "delay:i*70" in ln)
    for kf in ["lnRing", "lnBar", "lnRise"]:
        ok(f"index: @{kf} used", f"animation:{kf} " in idx)
    ok("index: ring delays on the scale",
       "animation-delay:var(--t-flow)" in idx and "animation-delay:var(--t-hero)" in idx)
    ok("index: 7 eq bars desynced on the scale",
       idx.count("animation-delay:calc(var(--t-") == 7,
       idx.count("animation-delay:calc(var(--t-"))
    ok("index: aurora reuses luxBreathe",
       "animation:luxBreathe 3.2s ease-in-out infinite alternate" in idx)
    ok("index: fill reuses shimmer",
       ".ln-track i{" in idx and "animation:shimmer 1.4s linear infinite" in idx)

    # beat: the wave itself moves — every segment breathes, no travelers (index only)
    bt = full["index"]
    ok("index: beat morphs its own shape", 'attributeName="d"' in bt)
    ok("index: beat breathes in a cardiac rhythm",
       'keyTimes="0;.14;.3;.45;1"' in bt and 'calcMode="spline"' in bt)
    ok("index: beat ripple runs with time", '"-${((14-i)*.14).toFixed(2)}s"' in bt)
    ok("index: beat rests exactly on the old geometry",
       "[0,0,-.28*a,.22*a,-a,.38*a,0,0]" in bt)
    ok("index: beat flats breathe too", "[0,-1.5,-3,-4.5,-4.5,-3,-1.5,0]" in bt)
    ok("index: beat morph only when motion is on", 'const an=RM()?"":`<animate' in bt)
    ok("index: beat races while work is late",
       '${racing?" racing":""}' in bt and "const racing=late.length>0" in bt
       and "racing?2.1:3" in bt)
    ok("index: no travelers on the beat",
       "beatTrace" not in bt and "animateMotion" not in bt and "mpath" not in bt)
    ok("index: today thumps lub-dub",
       "animation:beatThump 1s ease-in-out infinite" in idx
       and "scale(1.45)" in kfs["index"].get("beatThump", ""))
    ok("index: racing heart beats faster + red",
       ".beat.racing .now{fill:var(--red);animation-duration:var(--t-hero)}" in idx
       and ".beat.racing .now-r{stroke:var(--red)}" in idx)
    ok("index: reduced motion stills the thump", ".beat .now{animation:none}" in idx)

    # 10. WAAPI speaks through the tokens (index is the only WAAPI page)
    js = re.sub(r"<style.*?</style>", "", full["index"], flags=re.S)
    ok("index: no easing:\"cubic-bezier", 'easing:"cubic-bezier' not in js)
    ok("index: ME/MT helpers exist", "ME=n=>" in js and "MT=n=>" in js)
    for lit in re.findall(r"duration:(\d+)", js):
        ok(f"index: no numeric duration:{lit}", False)
    else:
        ok("index: no numeric WAAPI duration", not re.search(r"duration:\d", js))
    for tok in set(re.findall(r"MT\(\"--([^\"]+)\"\)", js)):
        ok(f"index: MT token --{tok} exists", tok in TIME)
    for tok in set(re.findall(r"ME\(\"--([^\"]+)\"\)", js)):
        ok(f"index: ME token --{tok} exists", tok in EASE)
    for e in set(re.findall(r"easing:\"([^\"]+)\"", js)):
        ok(f"index: quoted easing `{e}` is standard", e in ("ease-out", "ease-in-out", "linear", "ease"))
    for page in ["me", "c", "studio", "shoot"]:
        js_p = re.sub(r"<style.*?</style>", "", full[page], flags=re.S)
        ok(f"{page}: no WAAPI", ".animate(" not in js_p)

    # 11+12. smooth scrolling respects reduced motion; RM where needed
    for page in PAGES:
        skaps = re.findall(r"(?<!scroll-)(?<!overscroll-)behavior\s*:\s*(.{0,32})",
                            full[page].replace("scroll-behavior", ""))
        gated = [b for b in skaps if "RM()" in b]
        ok(f"{page}: smooth scrolls RM-gated ({len(gated)}/{len(skaps)})",
           len(gated) == len(skaps) and all('"smooth"' in b or "'smooth'" in b for b in gated),
           str([b for b in skaps if "RM()" not in b][:2])[:70])
    for page in ["index", "me", "c"]:
        ok(f"{page}: RM() helper exists", "const RM=" in full[page])
    for page in ["studio", "shoot"]:
        ok(f"{page}: no smooth scrolls (no RM needed)",
           "behavior" not in full[page].replace("scroll-behavior", ""))

    print(f"\nmotion: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
