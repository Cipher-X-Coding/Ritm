#!/usr/bin/env python3
"""Gradient system: 7 semantic tokens, tuned for light + dark, used everywhere color speaks.

Run:  python3 tests/test_gradients.py   (stdlib only, exit 0 = all green)

The system (same block on all 5 pages):
  --g-brand     identity + mission-complete actions (logo, avatars, primary buttons, FAB)
  --g-go        vivid success voice (hero card, green buttons, medallions, finished fills)
  --g-rec       recording / live heat (rec cards)
  --g-cover     cover wash (profile + client covers)
  --g-progress  horizontal progress (bars, hairlines) — auto-adapts via --accent/--green
  --g-rise      vertical fills — auto-adapts the same way
  --g-paper     tinted paper wash (message preview)

Deliberately NOT gradients (asserted flat): selection, dots, badges, alarm fills,
composer sends, secondary buttons. Danger indicators stay flat and instant.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["index", "me", "c", "studio", "shoot"]

LIGHT = {
    "brand": "linear-gradient(135deg,#12a06a,#0b6b4c)",
    "go": "linear-gradient(135deg,#1d9a5b,#0b7d8c)",
    "rec": "linear-gradient(135deg,#e0313f,#ff7a45)",
    "cover": "radial-gradient(130% 160% at 100% 0,#1fb57a 0,#0b7a52 55%,#064e3b 100%)",
    "progress": "linear-gradient(90deg,var(--accent),var(--green))",
    "rise": "linear-gradient(to top,var(--accent),var(--green))",
    "paper": "linear-gradient(160deg,#d9e6c8,#b9d1a6)",
}
DARK = {
    "brand": "linear-gradient(135deg,#2bab70,#0d6b4c)",
    "go": "linear-gradient(135deg,#30d158,#0b7d8c)",
    "rec": "linear-gradient(135deg,#ff453a,#ff7a45)",
    "cover": "radial-gradient(130% 160% at 100% 0,#2bab70 0,#0e6b4b 55%,#04382a 100%)",
    "paper": "linear-gradient(160deg,#1f2b22,#14201a)",
}
DARK_SINGLE_SOURCE = ("progress", "rise")  # auto-adapt; must NOT be redefined in dark

# functional gradients that are craft, not color voice — each must match one entry
FUNCTIONAL = [
    "to left,transparent,var(--surface)",            # edge fade
    "var(--line-2) 25%,var(--line) 50%",             # skeleton shimmer (.sk)
    "100deg,var(--line-2) 40%",                      # skeleton shimmer (.skel)
    "100deg,transparent 25%,rgba(255,255,255,.55)",  # progress shine sweep
    "to top,rgba(0,0,0,.55),transparent",            # media caption scrim
    "repeating-linear-gradient(135deg,color-mix(in srgb,var(--red)",  # friday hatch
    "color-mix(in srgb,var(--accent) 20%,transparent)",  # door chip: neutral
    "color-mix(in srgb,var(--red) 17%,transparent)",     # door chip: danger
    "color-mix(in srgb,var(--orange) 19%,transparent)",  # door chip: warning
    "var(--green) 11%,var(--surface)",               # ok-state wash
    "linear-gradient(var(--accent),var(--green))",   # h2 marker (vertical by design)
    "to top,var(--surface) 78%",                     # sticky-foot fade
    "linear-gradient(currentColor,currentColor)",    # animated underline trick
    "linear-gradient(90deg,transparent,#000 9%,#000 91%,transparent)",  # film edge mask
    "52% 42% at 50% 46%,color-mix(in srgb,var(--accent) 16%,transparent)",  # launch aurora
    "100deg,var(--accent) 40%,color-mix(in srgb,var(--accent) 45%,var(--accent-ink)) 50%",  # launch fill sweep
]

# selector -> token every color-voice surface must use (all rules with that selector)
USES = {
    "index": [(".logo i", "brand"), (".tdy-av", "brand"), (".tm .av", "brand"),
              (".tcard .av", "brand"), (".ln-tile", "brand"), (".wk", "go"),
              (".scnc", "brand"), (".scnc.rec", "rec"), (".pill", "brand"),
              (".pill.green", "go"), (".check", "go"), (".prog .bar i.d", "progress"),
              (".fr-dev", "rise"), (".fr.fin .fr-dev", "go"), (".txprev", "paper")],
    "me": [(".hero::after", "progress"), (".studio", "brand"), (".studio.rec", "rec"),
           (".tnew", "brand"), (".m41-pf .cov", "cover"), (".m41-av", "brand"),
           (".btn", "brand"), (".btn.green", "go"),
           (".cfab", "brand"), (".dd .c", "go"), (".cal-foot .ok", "brand"),
           (".m41-bar .d", "progress")],
    "c": [(".c-cov", "cover"), (".c-bar i", "progress"), (".brand .dot", "brand"),
          (".btn", "brand"), (".btn.green", "go"), (".cfab", "brand")],
    "studio": [(".send", "brand")],
    "shoot": [(".done", "brand"), (".done.on", "go")],
}

# things that must stay flat — the restraint list
FLAT = [
    ("index", ".prog .bar i.l{background:var(--red)}"),
    ("index", ".day.sel{background:var(--accent)"),
    ("index", ".chk.on{background:var(--green)"),
    ("me", ".m41-bar .l{background:var(--red)"),
    ("me", ".thw .send{"),
    ("me", ".row.done .chk{background:var(--green)"),
    ("c", ".st.today{background:var(--accent)"),
    ("studio", ".bulk{"),
    ("shoot", ".pwa [data-p=\"go\"]{"),
]
FLAT_ACCENT = [("me", ".thw .send{"), ("studio", ".bulk{")]  # checked for flat accent bg
FLAT_GREEN = []  # (placeholder: green-flat rules are asserted verbatim above)

# retired: old gloss language + hardcoded gradient pairs must be gone
RETIRED = [
    "86%,#fff),var(--accent) 58%", "78%,#fff),var(--accent) 55%",
    "86%,#fff),var(--green) 58%", "inset 0 1px 0 rgba(255,255,255,.25)",
    "135deg,#12a06a", "135deg,#16a06a", "135deg,#0e8f63", "135deg,#e0313f",
    "135deg,#1d9a5b", "150deg,#30d158", "to top,#12a06a",
    "#1fb57a 0,#0b7a52", "160deg,#d9e6c8", "160deg,#1f2b22",
    "(var(--accent) 68%,#fff) 0",
    "rgba(215,0,21,.045)", "rgba(215,0,21,.12)", "rgba(215,0,21,.05)", "rgba(215,0,21,.13)",
    "rgba(224,49,63,.17)", "rgba(224,49,63,.06)", "rgba(194,120,3,.19)",
    "rgba(194,120,3,.07)", "1px rgba(224,49,63,.10)", "1px rgba(194,120,3,.10)",
]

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


def dark_spans(css):
    """(start, end) offsets of every `@media (prefers-color-scheme:dark){...}` block."""
    spans = []
    for m in re.finditer(r"@media\s*\(prefers-color-scheme\s*:\s*dark\)\s*\{", css):
        depth, i = 1, m.end()
        while i < len(css) and depth:
            if css[i] == "{":
                depth += 1
            elif css[i] == "}":
                depth -= 1
            i += 1
        spans.append((m.start(), i))
    return spans


def rules(css):
    """innermost `selector{body}` rules with their offset (media wrappers excluded)."""
    out = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel = m.group(1).strip().split("\n")[-1].strip()
        if sel.startswith("@"):
            continue
        out.append((m.start(), sel, m.group(2)))
    return out


def main():
    token_use = {t: 0 for t in LIGHT}
    for page in PAGES:
        css = css_of(page)
        # the tokens live in tokens.css now; the browser sees the merged view
        mcss = (ROOT / "static" / "tokens.css").read_text(encoding="utf-8") + "\n" + css
        spans = dark_spans(css)
        mspans = dark_spans(mcss)
        in_dark = lambda off: any(a <= off < b for a, b in spans)
        in_mdark = lambda off: any(a <= off < b for a, b in mspans)
        light_root = dark_root = None
        by_sel = {}
        for off, sel, body in rules(css):
            by_sel.setdefault(sel, []).append(body)
        for off, sel, body in rules(mcss):
            if sel not in (":root", ':root:not([data-theme="light"])') or "--bg:" not in body:
                continue
            if in_mdark(off):
                dark_root = body
            else:
                light_root = body
        ok(f"{page}: one light :root with tokens", light_root is not None)
        ok(f"{page}: one dark :root with tokens", dark_root is not None)
        if light_root is None or dark_root is None:
            continue
        defs = dict(re.findall(r"--g-([\w-]+):([^;}]*);?", light_root))
        ddefs = dict(re.findall(r"--g-([\w-]+):([^;}]*);?", dark_root))
        for tok, want in LIGHT.items():
            ok(f"{page}: light --g-{tok}", defs.get(tok) == want, defs.get(tok, "—missing—")[:60])
        for tok, want in DARK.items():
            ok(f"{page}: dark --g-{tok}", ddefs.get(tok) == want, ddefs.get(tok, "—missing—")[:60])
        for tok in DARK_SINGLE_SOURCE:
            ok(f"{page}: dark has no --g-{tok} (single source)", tok not in ddefs)

        # every gradient rule: token def, token use, lux ambient, or known functional craft
        for off, sel, body in rules(css):
            if "gradient(" not in body and "var(--g-" not in body:
                continue
            if sel == ":root":
                ok(f"{page}: stray gradient in {sel}", "--g-" in body, body[:70])
                continue
            if "var(--g-" in body:
                for t in re.findall(r"var\(--g-([\w-]+)\)", body):
                    token_use[t] = token_use.get(t, 0) + 1
                continue
            if ".lux" in sel:
                continue
            known = [f for f in FUNCTIONAL if f in body]
            ok(f"{page}: functional gradient `{sel}`", bool(known), body[:80])

        # color-voice surfaces use their token
        for sel, tok in USES[page]:
            bodies = by_sel.get(sel, [])
            ok(f"{page}: `{sel}` exists", bool(bodies))
            ok(f"{page}: `{sel}` uses --g-{tok}",
               any(f"var(--g-{tok})" in b for b in bodies), str(bodies)[:80])
            comp = [b for b in bodies
                    if re.search(r"background\s*:", b) and f"var(--g-{tok})" not in b]
            ok(f"{page}: `{sel}` has no competing background", not comp, str(comp)[:80])

        # braces
        full = (ROOT / "static" / f"{page}.html").read_text(encoding="utf-8")
        ok(f"{page}: braces balanced", full.count("{") == full.count("}"),
           f"{full.count('{')} vs {full.count('}')}")

    for tok, n in token_use.items():
        ok(f"token --g-{tok} is used", n >= 1, f"{n} uses")
    for page, needle in FLAT:
        full = (ROOT / "static" / f"{page}.html").read_text(encoding="utf-8")
        if (page, needle) in FLAT_ACCENT:
            m = re.search(re.escape(needle) + r"[^{}]*\}", full)
            ok(f"{page}: `{needle}` stays flat accent",
               bool(m) and "background:var(--accent)" in m.group(0) and "var(--g-" not in m.group(0))
        else:
            ok(f"{page}: stays flat `{needle[:42]}`", needle in full)
    for page in PAGES:
        full = (ROOT / "static" / f"{page}.html").read_text(encoding="utf-8")
        full = re.sub(r"--g-[\w-]+:[^;}]+[;}]", "", full)  # token defs legitimately hold the pairs
        for dead in RETIRED:
            if dead in full:
                ok(f"{page}: retired `{dead[:40]}` gone", False, "still present")
                break
        else:
            ok(f"{page}: retired gradients gone", True)

    print(f"\ngradients: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
