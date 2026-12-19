"""Every word the Telegram bot says, in one place — and the manager's own wording on top («متن پیام‌ها» in Settings).

Each message is registered once with its original text. Variables are written in braces with a Persian name, e.g.
{کد} or {پروژه}. The code passes the values by their English names; the registry maps them.

Two small rules make editing safe:
  • a line whose variables are all empty disappears (so «از طرف {فرستنده}» goes away when nobody sent it);
  • an override that is blank, or that breaks (unknown variable is fine — it is left as written), falls back to the original.
"""
import re

OVR = {}            # key -> the manager's text (from settings["texts"]); set by app.load()
REG = {}            # key -> entry
GROUPS = []         # (id, title, note)
FAMILIES = {}       # family id -> {"title", "group", "when", "who", "parts": [keys], "compose": [...], "buttons": [[key]]}

_ZW = re.compile(r"[\u200c\u200d\s_]")
_PH = re.compile(r"\{([^{}\n]{1,40})\}")


def norm(name):
    return _ZW.sub("", str(name)).replace("ي", "ی").replace("ك", "ک")


def group(gid, title, note=""):
    GROUPS.append((gid, title, note))


def family(fid, gid, title, when, who, compose=None, buttons=None):
    FAMILIES[fid] = {"id": fid, "group": gid, "title": title, "when": when, "who": who, "parts": [],
                     "compose": compose, "buttons": buttons or []}
    return fid


def M(key, fam, label, text, v=None, kind="msg"):
    """v: {english_name: (persian_name, sample_value)}"""
    v = v or {}
    REG[key] = {"key": key, "family": fam, "label": label, "text": text, "kind": kind,
                "vars": {en: fa for en, (fa, _) in v.items()}, "sample": {fa: s for _, (fa, s) in v.items()}}
    FAMILIES[fam]["parts"].append(key)


def R(key, text, v=None, label=None):
    """Revise an entry's original wording (and, if given, its variables) — later rounds rewrite, they don't duplicate."""
    e = REG[key]
    e["text"] = text
    if v is not None:
        e["vars"] = {en: fa for en, (fa, _) in v.items()}
        e["sample"] = {fa: s for _, (fa, s) in v.items()}
    if label:
        e["label"] = label


def D(key):
    """Drop an entry nobody sends any more."""
    e = REG.pop(key, None)
    if e:
        f = FAMILIES[e["family"]]
        f["parts"] = [k for k in f["parts"] if k != key]
        f["compose"] = [c for c in (f["compose"] or []) if c != key] or None
        f["buttons"] = [r2 for r2 in ([k for k in r if k != key] for r in f["buttons"]) if r2]


def raw(key):
    s = OVR.get(key)
    return s if isinstance(s, str) and s.strip() else REG[key]["text"]


def fill(template, values, keep=False):
    """values: {persian_name: str}. Unknown variables stay as written; a line whose variables are all empty is dropped
    (unless keep — for messages where an empty value is a normal case, like a voice without a known length)."""
    vals = {norm(k): ("" if v is None else str(v)) for k, v in values.items()}
    out = []
    for line in template.split("\n"):
        names = _PH.findall(line)
        known = [n for n in names if norm(n) in vals]
        if known and not keep and all(not vals[norm(n)].strip() for n in known):
            continue
        line = _PH.sub(lambda m: (vals[norm(m.group(1))] or "\x00") if norm(m.group(1)) in vals else m.group(0), line)
        if "\x00" in line:            # tidy only around the empty values: «» / () / doubled spaces they leave behind
            line = re.sub(r"\x00+", "\x00", line)
            line = re.sub(r"«[ \t]*\x00[ \t]*»|\([ \t]*\x00[ \t]*\)", "\x00", line)
            line = re.sub(r"[ \t]*\x00[ \t]*", lambda m: " " if m.group(0)[:1] in " \t" and m.group(0)[-1:] in " \t" else "", line)
            line = line.rstrip()
        out.append(line)
    s = "\n".join(out)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip("\n")


def t(key, _keep=False, **kw):
    e = REG[key]
    vals = {e["vars"].get(k, k): v for k, v in kw.items()}
    try:
        return fill(raw(key), vals, _keep)
    except Exception:  # noqa: BLE001 — a broken override never silences the bot
        return fill(e["text"], vals, _keep)


def unknown_vars(key, text):
    e = REG[key]
    known = {norm(x) for x in e["vars"].values()}
    return sorted({n for n in _PH.findall(text) if norm(n) not in known})


def catalog():
    fams = []
    for f in FAMILIES.values():
        parts = [{**REG[k], "custom": OVR.get(k) if isinstance(OVR.get(k), str) and OVR.get(k).strip() else None,
                  "vars": list(REG[k]["vars"].values())} for k in f["parts"]]
        fams.append({**f, "parts": parts})
    return {"groups": [{"id": g, "title": t_, "note": n} for g, t_, n in GROUPS], "families": fams}


# ======================================================================================= the registry
from texts_registry import *  # noqa: E402,F401,F403  (fills GROUPS / FAMILIES / REG)
