"""Ritm team chat: one-to-one and group conversations between the team and the manager.

Kept apart from projects.json (its own file, its own lock) so a busy chat never slows the planner.
Conversation ids:
  "g:all"        the whole team (+ the manager), always there
  "g:<8 hex>"    a group the manager made: {title, members}
  "d:<a>|<b>"    two people (ids sorted; a member id or "mgr")
Every change bumps one revision number; waiting pollers wake up on it (long-poll), so a message shows up at once.
A message: {id, from, name, at, v, text?, voice?: {id, dur}, reply?: {...}, fwd?: {name, from}, men?: [uid],
            re?: {emoji: [uid]}, heard?: [uid], edited?: at}
A deleted message stays as a tombstone {id, del: True, v} so open screens can drop it; its content is gone.
Per person: prefs[uid] = {pinned: [cid], muted: [cid]}; per conversation: pins[cid] = {id, by, at}.
"""
import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime

KEEP = 5000            # messages kept per conversation
TEXT_MAX = 4000
EDIT_HOURS = 48
ONLINE_S = 40          # «آنلاین» if heard from within this many seconds
TYPING_S = 6
VIEW_S = 24            # «looking at this conversation right now» → no push for it
PIN_MAX = 5
ALL = "g:all"
ALL_TITLE = "همه تیم"
REACTS = ("❤️", "👍", "😂", "🔥", "🙏", "👏", "😮", "😢")


def now_iso():
    return datetime.now().isoformat(timespec="milliseconds")


def dm_id(a, b):
    a, b = sorted([str(a), str(b)])
    return f"d:{a}|{b}"


class ChatError(ValueError):
    pass


class Chat:
    def __init__(self, path, voice_dir):
        self.path, self.voice_dir = path, voice_dir
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.d = None
        self.rev = 0
        self.seen = {}        # uid → last time we heard from them (presence)
        self.viewing = {}     # uid → (cid, time): the conversation open on a visible screen
        self.typing = {}      # (cid, uid) → (time, kind)  kind: "t" typing, "v" recording a voice
        self.waiters = 0
        self._rate = {}
        self._seen_saved = 0
        # who may write to whom is the app's business: rule(uid, cid, people) -> "open" | "locked" (read, can't write
        # yet) | "hidden" (not in this person's list at all). None: everything open.
        self.rule = None

    def state(self, uid, cid, people):
        return self.rule(uid, cid, people) if self.rule else "open"

    def has_from(self, cid, uid):
        return any(m.get("from") == uid for m in self._alive(cid))

    # ---------------------------------------------------------------- storage
    def _data(self):
        if self.d is None:
            try:
                with open(self.path, encoding="utf-8") as f:
                    self.d = json.load(f)
            except (OSError, ValueError):
                self.d = {}
            for k in ("groups", "msgs", "read", "voices", "pins", "prefs", "seen"):
                self.d.setdefault(k, {})
            self.seen.update({u: float(t) for u, t in self.d["seen"].items()})
            self.rev = max([int(self.d.get("rev") or 0)] + [m.get("v", 0) for L in self.d["msgs"].values() for m in L])
        return self.d

    def _save(self):
        d = self._data()
        d["rev"] = self.rev
        d["seen"] = {u: int(t) for u, t in self.seen.items()}
        self._seen_saved = time.time()
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, self.path)

    def _bump(self, save=True):
        self.rev += 1
        if save:
            self._save()
        self.cond.notify_all()
        return self.rev

    # ---------------------------------------------------------------- who is in what
    def members(self, cid, people_ids):
        """Who belongs to a conversation (None: no such conversation)."""
        d = self._data()
        if cid == ALL:
            return list(people_ids)
        if cid.startswith("g:"):
            g = d["groups"].get(cid)
            return [x for x in g["members"] if x in people_ids] if g else None
        if cid.startswith("d:"):
            ab = cid[2:].split("|")
            if len(ab) == 2 and ab[0] != ab[1] and dm_id(*ab) == cid and all(x in people_ids for x in ab):
                return ab
        return None

    def can(self, uid, cid, people_ids, spy=False):
        m = self.members(cid, people_ids)
        if m is None:
            return False
        if uid in m:
            return True
        # the manager can open any conversation (read only when not a member)
        return bool(spy and uid == "mgr" and (cid in self._data()["msgs"] or cid in self._data()["groups"]))

    def _member(self, uid, cid, people_ids):
        if uid not in (self.members(cid, people_ids) or []):
            raise ChatError("به این گفتگو دسترسی ندارین.")

    # ---------------------------------------------------------------- presence
    def touch(self, uid, cid=None, visible=False):
        t = time.time()
        self.seen[uid] = t
        if cid and visible:
            self.viewing[uid] = (cid, t)
        elif uid in self.viewing and not visible:
            self.viewing.pop(uid, None)
        if t - self._seen_saved > 300 and self.d is not None:      # «last seen» survives a restart
            with self.lock:
                self._save()

    def presence(self, ids):
        t = time.time()
        return {i: {"on": t - self.seen[i] < ONLINE_S, "at": datetime.fromtimestamp(self.seen[i]).isoformat(timespec="seconds")}
                for i in ids if i in self.seen}

    def alive(self, uid):
        """Heard from them (a long poll just ended) — «last seen» only; whether they look at a conversation is
        decided by the poll that starts next, never by one that may have been left behind by a locked phone."""
        self.seen[uid] = time.time()

    def looking(self, uid, cid):
        v = self.viewing.get(uid)
        return bool(v and v[0] == cid and time.time() - v[1] < VIEW_S)

    def set_typing(self, uid, cid, kind="t"):
        kind = "v" if kind == "v" else "t"
        with self.lock:
            k = (cid, uid)
            old = self.typing.get(k)
            fresh = not old or time.time() - old[0] > 2.5 or old[1] != kind
            self.typing[k] = (time.time(), kind)
            if fresh:
                self._bump(save=False)

    def stop_typing(self, uid, cid):
        with self.lock:
            if self.typing.pop((cid, uid), None):
                self._bump(save=False)

    def typers(self, cid, uid):
        t = time.time()
        return [u for (c, u), v in self.typing.items() if c == cid and u != uid and t - v[0] < TYPING_S and v[1] == "t"]

    def recorders(self, cid, uid):
        t = time.time()
        return [u for (c, u), v in self.typing.items() if c == cid and u != uid and t - v[0] < TYPING_S and v[1] == "v"]

    # ---------------------------------------------------------------- reading
    def _alive(self, cid):
        return [m for m in self._data()["msgs"].get(cid) or [] if not m.get("del")]

    def _find(self, cid, mid):
        return next((m for m in self._alive(cid) if m["id"] == mid), None)

    def unread(self, uid, cid):
        r = (self._data()["read"].get(uid) or {}).get(cid, "")
        return sum(1 for m in self._alive(cid) if m["from"] != uid and m["at"] > r)

    def mentioned(self, uid, cid):
        r = (self._data()["read"].get(uid) or {}).get(cid, "")
        return any(uid in (m.get("men") or []) for m in self._alive(cid) if m["at"] > r)

    def reads(self, cid, people_ids):
        rd = self._data()["read"]
        return {u: (rd.get(u) or {}).get(cid) for u in (self.members(cid, people_ids) or []) if (rd.get(u) or {}).get(cid)}

    def mark_read(self, uid, cid, at=None):
        with self.lock:
            alive = self._alive(cid)
            if not alive:
                return False
            last = at if at and at <= alive[-1]["at"] else alive[-1]["at"]
            mine = self._data()["read"].setdefault(uid, {})
            if mine.get(cid, "") >= last:
                return False
            mine[cid] = last
            self._bump()
            return True

    def history(self, cid, before=None, limit=60, around=None):
        alive = self._alive(cid)
        if around:
            i = next((k for k, m in enumerate(alive) if m["id"] == around), None)
            if i is not None:                     # from a little before it to the newest (a jump from search / a pin)
                start = max(0, min(i - 25, len(alive) - limit))
                return alive[start:], start > 0
        if before:
            i = next((k for k, m in enumerate(alive) if m["id"] == before), len(alive))
            alive = alive[:i]
        return alive[-limit:], len(alive) > limit

    def delta(self, cid, since_v):
        return [m for m in self._data()["msgs"].get(cid) or [] if m.get("v", 0) > since_v]

    def last_v(self, cid):
        L = self._data()["msgs"].get(cid) or []
        return max((m.get("v", 0) for m in L), default=0)

    def pin_of(self, cid):
        p = self._data()["pins"].get(cid)
        m = p and self._find(cid, p["id"])
        if not m:
            return None
        return {"id": m["id"], "from": m["from"], "name": m.get("name", ""), "text": (m.get("text") or "")[:200], "voice": bool(m.get("voice"))}

    def prefs(self, uid):
        p = self._data()["prefs"].get(uid) or {}
        return {"pinned": list(p.get("pinned") or []), "muted": list(p.get("muted") or [])}

    def summary(self, uid, people, spy_all=False):
        """The chat list: every conversation this person is in (the manager: optionally all of them)."""
        d = self._data()
        ids = [p["id"] for p in people]
        names = {p["id"]: p.get("label") or p["name"] for p in people}
        pf = self.prefs(uid)
        cids = {ALL} | {c for c in d["groups"] if uid in (self.members(c, ids) or [])}
        for c in d["msgs"]:
            if c.startswith("d:") and (uid in c[2:].split("|") or (spy_all and uid == "mgr")) and self._alive(c):
                if uid in c[2:].split("|") and self.state(uid, c, people) == "hidden":
                    continue
                cids.add(c)
        if spy_all and uid == "mgr":
            cids |= set(d["groups"])
        out = []
        for c in cids:
            mem = self.members(c, ids)
            if mem is None:
                continue
            alive = self._alive(c)
            last = alive[-1] if alive else None
            mine = uid in mem
            item = {"id": c, "kind": "dm" if c.startswith("d:") else "group", "members": mem, "mine": mine,
                    "unread": self.unread(uid, c) if mine else 0, "men": mine and self.mentioned(uid, c),
                    "pinned": c in pf["pinned"] and mine, "muted": c in pf["muted"] and mine,
                    "last": ({"id": last["id"], "from": last["from"], "name": last.get("name", ""), "at": last["at"],
                              "text": (last.get("text") or "")[:120], "voice": bool(last.get("voice"))} if last else None)}
            if mine and self.state(uid, c, people) == "locked":
                item["locked"] = True
            if c.startswith("g:") and c != ALL:
                item["by"] = d["groups"][c].get("by", "mgr")
            if c.startswith("d:"):
                a, b = c[2:].split("|")
                other = b if a == uid else a if b == uid else None
                item["other"] = other
                item["title"] = names.get(other, "") if other else f"{names.get(a, '؟')} و {names.get(b, '؟')}"
            elif c == ALL:
                item["title"] = ALL_TITLE
                item["fixed"] = True
            else:
                item["title"] = d["groups"][c]["title"]
            if last and last["from"] == uid:
                rd = self.reads(c, ids)
                item["seen"] = any(u != uid and at >= last["at"] for u, at in rd.items())
            out.append(item)
        out.sort(key=lambda x: (x["last"] or {}).get("at") or ("0" if not x.get("fixed") else "1"), reverse=True)
        pins = [c for c in pf["pinned"]]
        out.sort(key=lambda x: pins.index(x["id"]) if x["pinned"] and x["id"] in pins else 99)
        return out

    def search(self, cids, q, limit=60):
        q = re.sub(r"\s+", " ", str(q or "")).strip().lower()
        if len(q) < 2:
            return []
        hits = []
        for c in cids:
            for m in self._alive(c):
                if q in (m.get("text") or "").lower():
                    hits.append({"cid": c, "id": m["id"], "at": m["at"], "from": m["from"], "name": m.get("name", ""),
                                 "text": m["text"][:300]})
        hits.sort(key=lambda h: h["at"], reverse=True)
        return hits[:limit]

    # ---------------------------------------------------------------- writing
    def _rate_ok(self, uid, n=40, per=60):
        t = time.time()
        hits = [x for x in self._rate.get(uid, []) if t - x < per]
        if len(hits) >= n:
            return False
        self._rate[uid] = hits + [t]
        return True

    def send(self, uid, name, cid, people_ids, text="", voice=None, reply_to=None, mentions=None, fwd=None):
        """fwd: (source cid, message id) — the caller has already checked the sender may read the source."""
        text = re.sub(r"[ \t]+\n", "\n", str(text or "").replace("\r", "")).strip()[:TEXT_MAX]
        with self.lock:
            d = self._data()
            mem = self.members(cid, people_ids)
            if mem is None or uid not in mem:
                raise ChatError("به این گفتگو دسترسی ندارین.")
            if not self._rate_ok(uid):
                raise ChatError("کمی آهسته‌تر؛ چند ثانیه دیگه بفرستین.")
            vo, fw = None, None
            if fwd:
                src = self._find(fwd[0], fwd[1])
                if not src:
                    raise ChatError("این پیام دیگه نیست.")
                text = src.get("text") or ""
                fw = src.get("fwd") or {"name": src.get("name", ""), "from": src["from"]}
                if src.get("voice"):
                    up = d["voices"].get(src["voice"]["id"]) or {}
                    old = os.path.join(self.voice_dir, f"{src['voice']['id']}.{up.get('ext', 'x')}")
                    if os.path.exists(old):
                        vid = uuid.uuid4().hex[:20]
                        shutil.copyfile(old, os.path.join(self.voice_dir, f"{vid}.{up['ext']}"))
                        d["voices"][vid] = {"by": uid, "ext": up["ext"], "dur": up.get("dur", 0), "t": time.time()}
                        voice = {"id": vid}
            if voice:
                up = d["voices"].get(str(voice.get("id") or ""))
                if not up or up.get("by") != uid or up.get("cid"):
                    raise ChatError("صدای ضبط‌شده پیدا نشد؛ دوباره ضبط کنین.")
                vo = {"id": str(voice["id"]), "dur": int(up.get("dur") or 0)}
            if not text and not vo:
                raise ChatError("پیام خالیه.")
            rep = None
            if reply_to and not fwd:
                r = self._find(cid, reply_to)
                if r:
                    rep = {"id": r["id"], "name": r.get("name", ""), "from": r["from"],
                           "text": (r.get("text") or "")[:140], "voice": bool(r.get("voice"))}
            m = {"id": uuid.uuid4().hex[:12], "from": uid, "name": name, "at": now_iso(), "v": self.rev + 1}
            if text:
                m["text"] = text
            if vo:
                m["voice"] = vo
                d["voices"][vo["id"]]["cid"] = cid
            if rep:
                m["reply"] = rep
            if fw:
                m["fwd"] = fw
            men = [x for x in dict.fromkeys(mentions or []) if x in mem and x != uid] if text and not fwd else []
            if men:
                m["men"] = men
            L = d["msgs"].setdefault(cid, [])
            L.append(m)
            drop = L[:-KEEP] if len(L) > KEEP else []
            del L[:-KEEP]
            for x in drop:
                self._drop_voice(x)
            d["read"].setdefault(uid, {})[cid] = m["at"]        # what I write, I have read
            self.typing.pop((cid, uid), None)
            self._bump()
            return m, mem

    def _touch_msg(self, m):
        m["v"] = self.rev + 1
        self._bump()

    def edit(self, uid, cid, mid, text):
        text = str(text or "").replace("\r", "").strip()[:TEXT_MAX]
        with self.lock:
            m = self._find(cid, mid)
            if not m or m["from"] != uid or m.get("fwd"):
                raise ChatError("این پیام رو نمی‌شه ویرایش کرد.")
            if not text and not m.get("voice"):
                raise ChatError("پیام خالیه.")
            if (datetime.now() - datetime.fromisoformat(m["at"])).total_seconds() > EDIT_HOURS * 3600:
                raise ChatError("پیام‌های قدیمی‌تر از دو روز ویرایش نمی‌شوند.")
            if text:
                m["text"] = text
            else:
                m.pop("text", None)
            m["edited"] = now_iso()
            self._touch_msg(m)
            return m

    def delete(self, uid, cid, mid):
        with self.lock:
            L = self._data()["msgs"].get(cid) or []
            i = next((k for k, x in enumerate(L) if x["id"] == mid and not x.get("del")), None)
            if i is None or L[i]["from"] != uid:
                raise ChatError("این پیام رو نمی‌شه حذف کرد.")
            self._drop_voice(L[i])
            L[i] = {"id": mid, "del": True, "v": self.rev + 1, "at": L[i]["at"], "from": uid}
            p = self._data()["pins"].get(cid)
            if p and p["id"] == mid:
                self._data()["pins"].pop(cid, None)
            self._bump()

    def react(self, uid, cid, mid, emoji, people_ids):
        if emoji and emoji not in REACTS:
            raise ChatError("این واکنش پشتیبانی نمی‌شه.")
        with self.lock:
            self._member(uid, cid, people_ids)
            m = self._find(cid, mid)
            if not m:
                raise ChatError("این پیام دیگه نیست.")
            re_ = m.get("re") or {}
            had = next((e for e, us in re_.items() if uid in us), None)
            for e in list(re_):
                re_[e] = [u for u in re_[e] if u != uid]
                if not re_[e]:
                    re_.pop(e)
            if emoji and emoji != had:                 # one reaction per person; the same one again takes it back
                re_.setdefault(emoji, []).append(uid)
            if re_:
                m["re"] = re_
            else:
                m.pop("re", None)
            self._touch_msg(m)
            return m

    def heard(self, uid, cid, mid, people_ids):
        with self.lock:
            self._member(uid, cid, people_ids)
            m = self._find(cid, mid)
            if not m or not m.get("voice") or m["from"] == uid or uid in (m.get("heard") or []):
                return None
            m.setdefault("heard", []).append(uid)
            self._touch_msg(m)
            return m

    def pin(self, uid, cid, mid, people_ids):
        with self.lock:
            self._member(uid, cid, people_ids)
            pins = self._data()["pins"]
            if mid:
                if not self._find(cid, mid):
                    raise ChatError("این پیام دیگه نیست.")
                pins[cid] = {"id": mid, "by": uid, "at": now_iso()}
            else:
                pins.pop(cid, None)
            self._bump()

    def set_pref(self, uid, cid, people_ids, pin=None, mute=None):
        with self.lock:
            self._member(uid, cid, people_ids)
            p = self._data()["prefs"].setdefault(uid, {"pinned": [], "muted": []})
            p.setdefault("pinned", []); p.setdefault("muted", [])
            if pin is not None:
                p["pinned"] = [c for c in p["pinned"] if c != cid]
                if pin:
                    if len(p["pinned"]) >= PIN_MAX:
                        raise ChatError(f"حداکثر {PIN_MAX} گفتگو بالای فهرست می‌مونه.")
                    p["pinned"].insert(0, cid)
            if mute is not None:
                p["muted"] = [c for c in p["muted"] if c != cid] + ([cid] if mute else [])
            self._bump()
            return self.prefs(uid)

    def _drop_voice(self, m):
        vo = m.get("voice") or {}
        if vo.get("id"):
            up = self._data()["voices"].pop(vo["id"], None) or {}
            f = os.path.join(self.voice_dir, f"{vo['id']}.{up.get('ext', 'x')}")
            try:
                os.remove(f)
            except OSError:
                pass

    # ---------------------------------------------------------------- voices
    def voice_new(self, uid, data, ext, dur):
        with self.lock:
            d = self._data()
            t = time.time()
            for k, u in list(d["voices"].items()):         # recorded but never sent: gone after a day
                if not u.get("cid") and t - u.get("t", 0) > 86400:
                    d["voices"].pop(k, None)
                    try:
                        os.remove(os.path.join(self.voice_dir, f"{k}.{u.get('ext')}"))
                    except OSError:
                        pass
            vid = uuid.uuid4().hex[:20]
            os.makedirs(self.voice_dir, exist_ok=True)
            with open(os.path.join(self.voice_dir, f"{vid}.{ext}"), "wb") as f:
                f.write(data)
            d["voices"][vid] = {"by": uid, "ext": ext, "dur": round(max(0.0, dur)), "t": t}
            self._save()
            return {"id": vid, "dur": round(max(0.0, dur))}

    def voice_file(self, uid, vid, people_ids, spy=False):
        if not re.fullmatch(r"[0-9a-f]{20}", str(vid or "")):
            return None
        u = self._data()["voices"].get(vid)
        if not u:
            return None
        if u.get("cid"):
            if not self.can(uid, u["cid"], people_ids, spy):
                return None
        elif u.get("by") != uid:
            return None
        f = os.path.join(self.voice_dir, f"{vid}.{u['ext']}")
        return (f, u["ext"]) if os.path.exists(f) else None

    # ---------------------------------------------------------------- groups (made by the manager, support or a PM)
    def group_by(self, gid):
        g = self._data()["groups"].get(gid)
        return g.get("by", "mgr") if g else None

    def group_save(self, gid, title, members, people_ids, by="mgr"):
        """The maker is always in it (groups from before had the manager as maker)."""
        title = re.sub(r"\s+", " ", str(title or "")).strip()[:60]
        if not title:
            raise ChatError("اسم گروه رو بنویسین.")
        with self.lock:
            d = self._data()
            if gid:
                g = d["groups"].get(gid)
                if not g:
                    raise ChatError("این گروه دیگه نیست.")
                maker = g.get("by", "mgr")
            else:
                g, maker = None, by
            mem = [m for m in dict.fromkeys(members or []) if m in people_ids and m != maker]
            if not mem:
                raise ChatError("دست‌کم یک نفر رو انتخاب کنین.")
            if not g:
                gid = "g:" + uuid.uuid4().hex[:8]
                g = d["groups"][gid] = {"at": now_iso(), "by": maker}
            g["title"], g["members"] = title, [maker] + mem
            self._bump()
            return gid

    def group_delete(self, gid):
        with self.lock:
            d = self._data()
            if gid not in d["groups"]:
                raise ChatError("این گروه دیگه نیست.")
            for m in d["msgs"].pop(gid, []):
                self._drop_voice(m)
            d["groups"].pop(gid, None)
            d["pins"].pop(gid, None)
            for r in d["read"].values():
                r.pop(gid, None)
            for p in d["prefs"].values():
                for k in ("pinned", "muted"):
                    p[k] = [c for c in p.get(k) or [] if c != gid]
            self._bump()

    # ---------------------------------------------------------------- waiting
    def wait(self, since, timeout=25, max_waiters=20):
        """Long-poll: return as soon as anything changed after `since` (or at the timeout)."""
        with self.lock:
            self._data()
            if self.rev > since or timeout <= 0 or self.waiters >= max_waiters:
                return self.rev
            self.waiters += 1
            try:
                end = time.time() + timeout
                while self.rev <= since:
                    left = end - time.time()
                    if left <= 0:
                        break
                    self.cond.wait(left)
            finally:
                self.waiters -= 1
            return self.rev
