// Support projects, behaviorally: the me page boots for real, a support member +
// team payload is seeded, and the projects -> categories -> tasks drill-down is
// walked like a finger would: button, pages, cards, rows, gates.
// Run:  node tests/client/mespjs.mjs   (no server, no deps — a hand-rolled DOM)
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
  fetch: async () => { throw new TypeError("no net"); },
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
;globalThis.__page = { pageHTML, render, goPage, PAGE, openProjects, segHTML, pjCard,
  spEv, spKind, spCounts, spKindName, spName,
  setD(d){ D = d; }, setT(t){ T = t; },
  get VIEW(){ return VIEW; }, setVIEW(v){ VIEW = v; },
  app(){ return document.querySelector("#app").innerHTML; } };`);
await new Promise(r => setTimeoutReal(r, 60));
const page = globalThis.__page;

// ------------------------------------------------ seed (today = 1405.09.30, دوشنبه)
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
const E1 = ev({ _i: 2, key: "pub.1", kind: "publish", code: "1001", ctitle: "معرفی ویلا", label: "انتشار محتوای ۱", owner: "ادمین انتشار" });
const E2 = ev({ _i: 5, key: "pub.2", kind: "publish", code: "1002", label: "انتشار محتوای ۲", owner: "ادمین انتشار" });
const E3 = ev({ _i: 1, key: "r1", kind: "recording", label: "جلسه ضبط", owner: "فیلمبردار" });
const E4 = ev({ _i: -1, key: "ed.1", kind: "edit", label: "ادیت", owner: "ادیتور" });
const E5 = ev({ _i: 0, pid: "_in", project: "دفتر", month: "", key: "in.9", kind: "internal", label: "خرید باطری", who: ["سارا"] });
const E6 = ev({ _i: 9, key: "mt.1", kind: "meeting", label: "جلسه تحلیل", owner: "مدیر" });
const E8 = ev({ _i: 4, pid: "_in", project: "ویلای شمال", month: "", key: "in.3", kind: "internal", label: "چاپ بنر", link: "p1", who: ["علی"] });
const E9 = ev({ _i: -3, key: "pub.0", kind: "publish", label: "انتشار قدیمی", done: true, done_at: "1405-09-20T10:00:00" });
const DSEED = { support: true, member: { id: "m1", name: "سارا محمدی", roles: ["پشتیبان"] },
  kinds: { publish: "انتشار", recording: "جلسه ضبط", edit: "ادیت", meeting: "جلسه", internal: "کار داخلی" },
  today: TODAY, today_label: "دوشنبه ۳۰ آذر", events: [], projects: [], reports: [] };
const TSEED = { me: "m1", today: TODAY, today_label: "دوشنبه ۳۰ آذر",
  members: [
    { id: "m1", name: "سارا محمدی", roles: ["پشتیبان"], events: [E1, E2, E3, E4, E5, E9] },
    { id: "m2", name: "علی رضایی", roles: ["ادیتور"], events: [E3, E6, E8] },
    { id: "mgr", name: "مدیر", roles: [], mgr: true, events: [] },
  ],
  internal: [E5, E8],
  projects: [{ id: "p1", name: "ویلای شمال" }, { id: "p2", name: "کافه ری‌برند" }],
  people: [], days, office: {}, in_name: "کارهای داخلی" };
const NOSUP = { support: false, member: { id: "m2", name: "x", roles: [] }, kinds: {},
  today: TODAY, today_label: "", events: [], projects: [], reports: [] };
page.setD(DSEED); page.setT(TSEED);
const go = p => { location.hash = p ? "v=" + p : ""; page.render(); return page.app(); };

// ------------------------------------------------ the button sits next to search
{
  const seg = page.segHTML();
  ok("seg: projects button next to search", seg.includes('data-act="srch"') && seg.includes('data-act="spjs"')
    && seg.indexOf('data-act="srch"') < seg.indexOf('data-act="spjs"'), seg.slice(0, 160));
}
page.setD(NOSUP);
ok("seg: no buttons for non-support", page.segHTML() === "", page.segHTML().slice(0, 80));
page.setD(DSEED);

// ------------------------------------------------ pjCard keeps its old door, learns a new one
{
  const g = { pid: "p1", name: "ویلای شمال", done: 1, total: 4, late: 1, next: true, next_rel: "فردا" };
  ok("pjCard default still opens the member page", page.pjCard(g).includes('data-p="pj:p1"'), page.pjCard(g).slice(0, 150));
  ok("pjCard honours an explicit dest", page.pjCard(g, "spj:p1").includes('data-p="spj:p1"'), page.pjCard(g, "spj:p1").slice(0, 150));
}

// ------------------------------------------------ spjs: every project, plus the unlinked internals
{
  const h = go("spjs");
  const n = (h.match(/data-p="spj:/g) || []).length;
  ok("spjs: p1 + p2 + internals", n === 3 && h.includes("ویلای شمال") && h.includes("کافه ری‌برند") && h.includes("کارهای داخلی"),
    `cards=${n} ` + h.slice(0, 200));
}
{
  const T2 = JSON.parse(JSON.stringify(TSEED));
  T2.members.forEach(m => (m.events = m.events.filter(e => e.key !== "in.9")));
  T2.internal = T2.internal.filter(e => e.key !== "in.9");
  page.setT(T2);
  const h = go("spjs");
  ok("spjs: no internals door without unlinked work", (h.match(/data-p="spj:/g) || []).length === 2 && !h.includes("کارهای داخلی"),
    h.slice(0, 200));
  page.setT(TSEED);
}

// ------------------------------------------------ spj: categories as cards, never tasks
{
  const h = go("spj:p1");
  const cards = [...h.matchAll(/data-p="spc:p1:([^"]+)"/g)].map(m => m[1]);
  ok("spj: one card per category", cards.length === 5 && cards.includes("publish") && cards.includes("_in"), cards.join(","));
  ok("spj: pipeline order, internals last", cards[0] === "publish" && cards[cards.length - 1] === "_in", cards.join(","));
  ok("spj: no task ever expanded", !h.includes("انتشار محتوای ۱") && !h.includes("trow"), h.slice(0, 200));
  ok("spj: counts on the card", h.includes("باز") && h.includes("انجام شد"), h.slice(0, 260));
}
ok("spj: empty project says so", go("spj:p2").includes("کاری از این پروژه در برنامه نیست"), go("spj:p2").slice(0, 160));

// ------------------------------------------------ spc: the category's tasks, same rows as the team view
{
  const h = go("spc:p1:publish");
  const i1 = h.indexOf("انتشار محتوای ۱"), i2 = h.indexOf("انتشار محتوای ۲"), i9 = h.indexOf("انتشار قدیمی");
  ok("spc: its tasks, open first", i1 > 0 && i2 > 0 && i9 > 0 && i1 < i9 && i2 < i9, `i1=${i1} i2=${i2} i9=${i9}`);
  ok("spc: same tickable rows", h.includes("row trow") && h.includes('data-k="p1|10|pub.1"'), h.slice(0, 200));
}
{
  const h = go("spc:p1:_in");
  ok("spc: linked internals live with their project", h.includes("چاپ بنر") && !h.includes("خرید باطری"), h.slice(0, 240));
}
ok("slice: unlinked internals are not the project's", page.spEv("_in").every(e => e.key !== "in.3") && page.spEv("p1").some(e => e.key === "in.3"),
  page.spEv("_in").map(e => e.key).join(",") + " / " + page.spEv("p1").map(e => e.key).join(","));

// ------------------------------------------------ gates: who sees what
page.setD(NOSUP);
ok("gate: non-support stopped", go("spjs").includes("فقط برای پشتیبان"), go("spjs").slice(0, 140));
page.setD(DSEED); page.setT(null);
ok("gate: team still landing", go("spjs").includes("در راه‌ست"), go("spjs").slice(0, 140));
page.setT(TSEED);

// ------------------------------------------------ openProjects: the button's doing
location.hash = "";
page.openProjects();
ok("openProjects lands on spjs", page.PAGE() === "spjs", page.PAGE());
page.setD(NOSUP); location.hash = "";
page.openProjects();
ok("openProjects ignores non-support", page.PAGE() === "", page.PAGE());
page.setD(DSEED);

console.log(`\nmespjs: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
