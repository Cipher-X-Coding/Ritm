// The support home, behaviorally: the me page boots for real, a support member +
// team payload is seeded, and the follow-up queue + today board + tick locks are
// proven like a finger would meet them.
// Run:  node tests/client/meteam.mjs   (no server, no deps — a hand-rolled DOM)
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const CORE = fs.readFileSync(path.join(ROOT, "static", "core.js"), "utf8");
const HTML = fs.readFileSync(path.join(ROOT, "static", "me.html"), "utf8");
const SRC = [...HTML.matchAll(/<script(?![^>]*src=)[^>]*>(.*?)<\/script>/gs)].map(m => m[1]).join("\n;\n");

let pass = 0, fail = 0;
const ok = (n, c, x = "") => { c ? pass++ : fail++; console.log(`${c ? "PASS" : "FAIL"}  ${n}${c ? "" : "  ← " + String(x).slice(0, 300)}`); };

function elStub() {
  return {
    innerHTML: "", textContent: "", value: "", disabled: false, hidden: false,
    dataset: {}, width: 0, clientWidth: 0, scrollTop: 0, scrollHeight: 0, files: [],
    style: { setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; } },
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    addEventListener() {}, removeEventListener() {}, appendChild() {}, remove() {},
    focus() {}, blur() {}, click() {}, scrollIntoView() {}, select() {},
    querySelector: () => null, querySelectorAll: () => [], closest: () => null,
    setAttribute() {}, getAttribute: () => null,
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 0, height: 0 }),
  };
}

const setTimeoutReal = setTimeout, clearTimeoutReal = clearTimeout;
const store = new Map(), els = new Map(), listeners = {};
let fetchImpl = async () => { throw new TypeError("no net"); };
const fetchLog = [];
const _loc = { pathname: "/me/abc", _hash: "", search: "", origin: "http://x", href: "http://x/me/abc" };
Object.defineProperty(_loc, "hash", { get() { return this._hash; }, set(v) { this._hash = v && !v.startsWith("#") ? "#" + v : v; } });
const world = {
  location: _loc,
  history: { state: null, pushState() {}, replaceState() {}, back() {}, go() {} },
  localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k) },
  sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  requestAnimationFrame: () => 0,
  setInterval: () => 0,
  setTimeout: (fn, ms, ...a) => setTimeoutReal(fn, Math.min(ms || 0, 50), ...a),
  clearTimeout: (...a) => clearTimeoutReal(...a),
  addEventListener: (t, f) => ((listeners[t] ||= []).push(f)),
  getComputedStyle: () => ({ getPropertyValue: () => "" }),
  fetch: (...a) => { fetchLog.push(a[0]); return fetchImpl(...a); },
  scrollTo() {}, scrollY: 0, scrollX: 0, innerHeight: 800, innerWidth: 1200,
  visualViewport: { height: 800, offsetTop: 0, addEventListener() {} },
};
Object.defineProperty(globalThis, "navigator", { value: { userAgent: "node" }, configurable: true });
for (const k of Object.keys(world))
  Object.defineProperty(globalThis, k, { value: world[k], writable: true, configurable: true });
globalThis.window = globalThis;
globalThis.self = globalThis;
globalThis.document = {
  title: "", visibilityState: "visible", activeElement: { tagName: "BODY" },
  documentElement: { style: { setProperty() {}, removeProperty() {} }, dataset: {} },
  head: { appendChild() {} },
  body: { innerHTML: "", style: { setProperty() {}, removeProperty() {} }, classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, appendChild() {} },
  createElement: () => elStub(),
  querySelector: s => { if (!els.has(s)) els.set(s, elStub()); return els.get(s); },
  getElementById: () => null,
  querySelectorAll: () => [],
  addEventListener: (t, f) => ((listeners["doc:" + t] ||= []).push(f)),
  contains: () => true,
};

eval(CORE + "\n;\n" + SRC + `
;globalThis.__page = { render, trow, supTick, supSheet, tickHint, tfind,
  setD(d){ D = d; }, setT(t){ T = t; },
  setVIEW(v){ VIEW = v; }, setTP(p){ Object.assign(TP, p); },
  app(){ return document.querySelector("#app").innerHTML; },
  sheet(){ return document.querySelector("#sheet").innerHTML; },
  toast(){ return document.querySelector("#toast").innerHTML; } };`);
await new Promise(r => setTimeoutReal(r, 60));
const page = globalThis.__page;

// ------------------------------------------------ seed (today = 1405.09.30, دوشنبه; me = m1 سارا, support)
const WEEK = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"];
const JM = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"];
const MLEN = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29];
const p2 = n => String(n).padStart(2, "0");
function addDays(base, o) {
  let [y, m, d] = base.split(".").map(Number); d += o;
  while (d > MLEN[m - 1]) { d -= MLEN[m - 1]; m++; } while (d < 1) { m--; d += MLEN[m - 1]; }
  return `${y}.${p2(m)}.${p2(d)}`;
}
const TODAY = "1405.09.30";
const days = [];
for (let i = -7; i <= 48; i++) {
  const d = addDays(TODAY, i), [y, m, dn] = d.split(".").map(Number);
  days.push({ d, wd: WEEK[(((2 + i) % 7) + 7) % 7], nice: `${dn} ${JM[m - 1]}`, fri: false, dn,
    rel: i === 0 ? "امروز" : i === 1 ? "فردا" : i === -1 ? "دیروز" : `${Math.abs(i)} روز ${i < 0 ? "پیش" : "بعد"}`,
    wi: (((2 + i) % 7) + 7) % 7 });
}
const D0 = i => days.find(x => x.d === addDays(TODAY, i));
const ev = o => Object.assign({ pid: "p1", project: "ویلای شمال", month: "10", owner: "", code: "", ctitle: "",
  done: false, notes: [], notes_n: 0, who: [], desc: "" }, o, (() => { const x = D0(o._i); return { date: x.d, wd: x.wd, nice: x.nice, rel: x.rel, when: o._i < 0 ? "late" : o._i === 0 ? "today" : "next" }; })());
const E0 = ev({ _i: 0, key: "pub.9", kind: "publish", label: "انتشار امروز", owner: "ادمین انتشار", who: ["سارا محمدی"], mine: true });
const E1 = ev({ _i: 2, key: "pub.1", kind: "publish", label: "انتشار محتوای ۱", owner: "ادمین انتشار", who: ["سارا محمدی"], mine: true });
const E3 = ev({ _i: 0, key: "r1", kind: "recording", label: "جلسه ضبط", owner: "فیلمبردار", who: ["علی رضایی"], mine: false });
const E4 = ev({ _i: -1, key: "ed.1", kind: "edit", label: "ادیت", owner: "ادیتور", who: ["سارا محمدی"], mine: true });
const E5 = ev({ _i: 0, pid: "_in", project: "دفتر", month: "", key: "in.9", kind: "internal", label: "خرید باطری", who: ["سارا محمدی"], mine: true });
const E10 = ev({ _i: -2, key: "ed.0", kind: "edit", label: "ادیت قدیمی", owner: "ادیتور", who: ["علی رضایی"], mine: false });
const E11 = ev({ _i: -4, pid: "_in", project: "دفتر", month: "", key: "in.5", kind: "internal", label: "قبض برق", who: ["علی رضایی"], mine: false });
const DSEED = { support: true, member: { id: "m1", name: "سارا محمدی", roles: ["پشتیبان"] },
  kinds: {}, today: TODAY, today_label: "دوشنبه ۳۰ آذر", events: [], projects: [], reports: [] };
const TSEED = { me: "m1", today: TODAY, today_label: "دوشنبه ۳۰ آذر",
  members: [
    { id: "m1", name: "سارا محمدی", roles: ["پشتیبان"], events: [E0, E1, E4, E5] },
    { id: "m2", name: "علی رضایی", roles: ["ادیتور"], events: [E3, E10, E11] },
    { id: "mgr", name: "مدیر", roles: [], mgr: true, events: [] },
  ],
  internal: [E5, E11],
  projects: [{ id: "p1", name: "ویلای شمال" }],
  people: [], days, office: {}, in_name: "کارهای داخلی" };
page.setD(DSEED); page.setT(TSEED); page.setVIEW("team");
const home = () => { location.hash = ""; page.setTP({ who: "all", pj: "", range: "today" }); page.render(); return page.app(); };

// ------------------------------------------------ the follow-up queue
{
  const h = home();
  ok("queue: one flat list of every late", h.includes("عقب‌افتاده‌ها") && h.includes(">۳<"),
    h.slice(h.indexOf("عقب‌افتاده‌ها") - 60, h.indexOf("عقب‌افتاده‌ها") + 40));
  const i11 = h.indexOf("قبض برق"), i10 = h.indexOf("ادیت قدیمی"), i4 = h.indexOf(">ادیت<");
  ok("queue: oldest overdue first", i11 > 0 && i10 > 0 && i4 > 0 && i11 < i10 && i10 < i4, `i11=${i11} i10=${i10} i4=${i4}`);
  ok("queue: each late once (members + internals deduped)", (h.match(/قبض برق/g) || []).length === 1, (h.match(/قبض برق/g) || []).length);
  ok("queue: owner on every row", h.includes("علی") && h.includes("سارا"), h.slice(i10 - 200, i10 + 60));
}
{
  const T2 = JSON.parse(JSON.stringify(TSEED));
  T2.members.forEach(m => (m.events = m.events.filter(e => e.when !== "late")));
  T2.internal = T2.internal.filter(e => e.when !== "late");
  page.setT(T2);
  ok("queue: all clear says so", home().includes("عقب‌افتاده‌ای نیست"), home().slice(0, 200));
  page.setT(TSEED);
}

// ------------------------------------------------ the today board
{
  const h = home();
  const rows = [...h.matchAll(/data-m="(m\d)"/g)].map(m => m[1]);
  ok("board: one row per busy person", h.includes("امروز") && rows.includes("m1") && rows.includes("m2"), rows.join(","));
  ok("board: most to do first", rows.indexOf("m1") < rows.indexOf("m2"), rows.join(","));
  ok("board: rows enter the person", (h.match(/class="tmr[^"]*" data-act="t-who"/g) || []).length === 2);
  ok("board: counts on the row", h.includes("۱ عقب") && h.includes("انجام شد"), h.slice(h.indexOf("tmr"), h.indexOf("tmr") + 320));
  ok("board: nothing expanded", !h.includes("انتشار امروز") && !h.includes("خرید باطری") && !h.includes("جلسه ضبط") && !h.includes("tmem"));
}
{
  const T2 = JSON.parse(JSON.stringify(TSEED));
  T2.members.find(m => m.id === "m2").events = [];
  page.setT(T2);
  const h = home();
  ok("board: the free are one line", h.includes("امروز آزاد:") && h.includes("علی"), h.slice(h.indexOf("امروز آزاد") - 30, h.indexOf("امروز آزاد") + 120));
  page.setT(TSEED);
}

// ------------------------------------------------ the tick locks
ok("hint: names the ticker", page.tickHint(E3) === "فقط علی رضایی می‌تونه تیک بزنه", page.tickHint(E3));
ok("hint: owner when no names", page.tickHint({ ...E3, who: [] }) === "فقط فیلمبردار می‌تونه تیک بزنه", page.tickHint({ ...E3, who: [] }));
ok("hint: nobody to tick", page.tickHint({}) === "این کار مسئول نداره؛ از پنل اصلی مسئولش رو تعیین کن", page.tickHint({}));
ok("row: mine keeps its box", page.trow(E0).includes('class="chk"') && !page.trow(E0).includes("disabled"), page.trow(E0).slice(0, 200));
{
  const r = page.trow(E3);
  ok("row: others lock", r.includes('class="chk lock"') && r.includes("disabled") && r.includes("🔒"), r.slice(0, 260));
}
page.supSheet(page.tfind("p1|10|pub.9"));
ok("sheet: mine ticks", page.sheet().includes('data-act="t-done"'), page.sheet().slice(0, 200));
page.supSheet(page.tfind("p1|10|r1"));
ok("sheet: others get the hint, still move", !page.sheet().includes('data-act="t-done"') && !page.sheet().includes('data-act="t-undo"')
  && page.sheet().includes("فقط علی رضایی") && page.sheet().includes('data-act="t-move"'), page.sheet().slice(0, 300));
fetchLog.length = 0;
await page.supTick(page.tfind("p1|10|r1"), true);
ok("supTick: others toast, never fly", fetchLog.length === 0 && page.toast().includes("فقط علی رضایی"),
  fetchLog.join(",") + " / " + page.toast().slice(0, 120));
fetchImpl = async () => ({ ok: true, json: async () => JSON.parse(JSON.stringify(TSEED)) });
await page.supTick(page.tfind("p1|10|pub.9"), true);
ok("supTick: mine flies to /sup/done", fetchLog.some(u => String(u).endsWith("/sup/done")), fetchLog.join(","));

// ------------------------------------------------ the person page untouched
page.setTP({ who: "m2", pj: "", range: "today" }); page.render();
{
  const h = page.app();
  ok("person: late + today still listed", h.includes("جلسه ضبط") && h.includes("ادیت قدیمی") && h.includes("عقب‌افتاده"), h.slice(0, 200));
}

console.log(`\nmeteam: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
