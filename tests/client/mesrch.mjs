// Support search, behaviorally: the me page boots for real, a support member +
// team payload is seeded, and the box is proven to search like the main panel.
// Run:  node tests/client/mesrch.mjs   (no server, no deps — a hand-rolled DOM)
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
const headScripts = [];
let fetchImpl = async () => { throw new TypeError("no net"); };
const fetchLog = [];
const world = {
  location: { pathname: "/me/abc", hash: "", search: "", origin: "http://x", href: "http://x/me/abc" },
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
  fetch: (...a) => fetchImpl(...a),
  scrollTo() {}, scrollY: 0, scrollX: 0, innerHeight: 800, innerWidth: 1200,
  visualViewport: { height: 800, offsetTop: 0, _ls: {},
    addEventListener(t, f) { (this._ls[t] ||= []).push(f); },
    fire(t) { (this._ls[t] || []).forEach(f => f()); } },
};
Object.defineProperty(globalThis, "navigator", { value: { userAgent: "node" }, configurable: true });
for (const k of Object.keys(world))
  Object.defineProperty(globalThis, k, { value: world[k], writable: true, configurable: true });
globalThis.window = globalThis;
globalThis.self = globalThis;
globalThis.document = {
  title: "", visibilityState: "visible", activeElement: { tagName: "BODY" },
  documentElement: { style: { setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; } }, dataset: {} },
  head: { appendChild(e) { headScripts.push(e.src || e.href || ""); } },
  body: { innerHTML: "", style: { setProperty() {}, removeProperty() {} }, classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, appendChild() {} },
  createElement: tag => { const e = elStub(); if (tag === "script") setTimeoutReal(() => { if (e.onload) e.onload(); }, 5); return e; },
  querySelector: s => { if (!els.has(s)) els.set(s, elStub()); return els.get(s); },
  getElementById: () => null,
  querySelectorAll: () => [],
  addEventListener: (t, f) => ((listeners["doc:" + t] ||= []).push(f)),
  contains: () => true,
};

eval(CORE + "\n;\n" + SRC + `
;globalThis.__page = { srIndex, srSearch, srDay, srNorm, srHi, srGo, srPaint, openSupSearch, vvFit,
  get VV(){ return visualViewport; },
  sheetVar(k){ return document.querySelector("#sheet").style[k]; },
  rootVar(k){ return document.documentElement.style[k]; },
  setD(d){ D = d; }, setT(t){ T = t; },
  get VIEW(){ return VIEW; }, setVIEW(v){ VIEW = v; },
  get TP(){ return TP; }, get RES(){ return SRRES; }, get FIX(){ return SR.fixed; },
  loadTeam, load, get T(){ return T; },
  sheet(){ return document.querySelector("#sheet").innerHTML; } };`);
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
const TODAY = "1405.09.30"; // دوشنبه, wi 2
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
const E3 = ev({ _i: 1, key: "r1", kind: "recording", label: "جلسه ضبط", owner: "فیلمبردار", notes: [{ text: "لنز اضافه بیار" }], notes_n: 1 });
const E4 = ev({ _i: -1, key: "ed.1", kind: "edit", label: "ادیت", owner: "ادیتور", delay: { by: "ادیتور", reason: "منتظر رافکات", days: 2 } });
const E5 = ev({ _i: 0, pid: "_in", project: "دفتر", month: "", key: "in.9", kind: "internal", label: "خرید باطری", desc: "قلمی و نیم‌قلمی", who: ["سارا"] });
const E6 = ev({ _i: 9, key: "mt.1", kind: "meeting", label: "جلسه تحلیل", owner: "مدیر" });
const E7 = ev({ _i: 3, key: "rv.1", kind: "edit", label: "بررسی ۱۷ کلیپ", owner: "ادیتور" });
const DSEED = { support: true, member: { id: "m1", name: "سارا محمدی", roles: ["پشتیبان"] },
  kinds: { publish: "انتشار", recording: "جلسه ضبط", edit: "ادیت", meeting: "جلسه", internal: "کار داخلی" },
  today: TODAY, today_label: "دوشنبه ۳۰ آذر", events: [], projects: [], reports: [] };
page.setD(DSEED);
const TSEED = { me: "m1", today: TODAY, today_label: "دوشنبه ۳۰ آذر",
  members: [
    { id: "m1", name: "سارا محمدی", roles: ["پشتیبان"], events: [E1, E2, E3, E4, E5, E7] },
    { id: "m2", name: "علی رضایی", roles: ["ادیتور"], events: [E3, E6] },
    { id: "mgr", name: "مدیر", roles: [], mgr: true, events: [] },
  ],
  internal: [E5],
  projects: [{ id: "p1", name: "ویلای شمال" }, { id: "p2", name: "کافه ری‌برند" }],
  people: [], days, office: {}, in_name: "کارهای داخلی" };
page.setT(TSEED);
const IX = page.srIndex();
const top = q => { const r = page.srSearch(q, IX).sort((a, b) => b.score - a.score); return r[0]; };
const ids = q => page.srSearch(q, IX).map(o => o.id);

// ------------------------------------------------ normalize (incl. the ZWNJ regression)
ok("norm: ZWNJ == space", page.srNorm("می‌شود") === page.srNorm("می شود"), page.srNorm("می‌شود"));
ok("norm: fa digits", page.srNorm("۱۷ کلیپ") === "17 کلیپ", page.srNorm("۱۷ کلیپ"));
ok("norm: ي/ك", page.srNorm("علي براي") === "علی برای", page.srNorm("علي براي"));

// ------------------------------------------------ index shape
{
  const secs = {};
  IX.it.forEach(o => (secs[o.sec] = (secs[o.sec] || 0) + 1));
  ok("index: people+projects+contents+tasks", secs.team === 3 && secs.proj === 3 && secs.content === 2 && secs.task === 5, JSON.stringify(secs));
}

// ------------------------------------------------ people / projects / contents
ok("person by family name", top("رضایی").id === "m:m2", top("رضایی").id);
ok("project by name", top("ویلا").id === "j:p1", top("ویلا").id);
ok("project with ZWNJ, spaced query", ids("ری برند").includes("j:p2"), ids("ری برند").join(","));
ok("project with ZWNJ, joined query", ids("ریبرند").includes("j:p2"), ids("ریبرند").join(","));
ok("content by title word", top("معرفی").id === "e:p1|10|pub.1", top("معرفی").id);
ok("content by 4-digit code", top("1002").id === "e:p1|10|pub.2", top("1002").id);
ok("content number without title", ids("1002").includes("e:p1|10|pub.2"));

// ------------------------------------------------ tasks: labels, notes, delays, descs, numbers
ok("task by label", top("تحلیل").id === "e:p1|10|mt.1", top("تحلیل").id);
ok("deep: note text", top("لنز").id === "e:p1|10|r1", top("لنز").id);
ok("deep: delay reason", top("رافکات").id === "e:p1|10|ed.1", top("رافکات").id);
ok("deep: internal desc", top("قلمی").id === "e:_in||in.9", top("قلمی").id);
ok("whole number 17", ids("17").includes("e:p1|10|rv.1"), ids("17").join(","));
ok("7 is not 17", !ids("7").includes("e:p1|10|rv.1"), ids("7").join(","));

// ------------------------------------------------ days
{
  const d = addDays(TODAY, 1);
  const r = page.srSearch("فردا", IX).sort((a, b) => b.score - a.score);
  ok("فردا: day card first", r[0].id === `d:${d}`, r.map(o => o.id).join(","));
  ok("فردا: that day's task pooled", r.some(o => o.id === "e:p1|10|r1"), r.map(o => o.id).join(","));
}
ok("srDay weekday", page.srDay("شنبه", "") && page.srDay("شنبه", "").d === addDays(TODAY, 5), JSON.stringify(page.srDay("شنبه", "")));
ok("srDay «26 آذر»", page.srDay("26", page.srNorm("آذر")) && page.srDay("26", page.srNorm("آذر")).d === "1405.09.26", JSON.stringify(page.srDay("26", page.srNorm("آذر"))));
ok("srDay full date", page.srDay("1405/10/02", "") && page.srDay("1405/10/02", "").d === "1405.10.02", JSON.stringify(page.srDay("1405/10/02", "")));
ok("out-of-grid day: no card, pool only", !ids("26 آذر").some(id => id.startsWith("d:")), ids("26 آذر").join(","));

// ------------------------------------------------ forgiveness
{
  const r = page.srSearch("akfi", IX); // «شنبه» on the English layout (same as the panel: fixed + rescored, no day re-pull)
  ok("layout fix finds + says so", page.FIX === "شنبه" && r.some(o => o.id === "e:p1|10|pub.2"), page.FIX + " / " + r.map(o => o.id).join(","));
}
ok("one typo still hits", ids("مرفی").includes("e:p1|10|pub.1"), ids("مرفی").join(","));
ok("highlight marks", page.srHi("معرفی ویلا", ["معرفی"]).includes("<mark>معرفی</mark>"), page.srHi("معرفی ویلا", ["معرفی"]));
ok("home: projects listed", page.srSearch("", IX).some(o => o.id === "j:p1"));

// ------------------------------------------------ landings
page.srGo(0); // SRRES empty -> no-op, must not throw
ok("srGo out of range is a no-op", true);
await page.openSupSearch();
ok("sheet opened with a search box", page.sheet().includes('id="srQ"'), page.sheet().slice(0, 140));
page.srPaint("لنز"); page.srGo(0);
ok("task tap opens its sheet", page.sheet().includes("جلسه ضبط"), page.sheet().slice(0, 200));
page.srPaint("رضایی"); page.srGo(0);
ok("person tap filters to them", page.VIEW === "team" && page.TP.who === "m2", page.VIEW + "/" + page.TP.who);
page.srPaint("کافه"); page.srGo(0);
ok("project tap filters to it", page.TP.who === "all" && page.TP.pj === "p2", page.TP.who + "/" + page.TP.pj);
page.srPaint("فردا"); page.srGo(0);
ok("day tap lands on the month grid", page.TP.range === "month" && page.TP.day === addDays(TODAY, 1), page.TP.range + "/" + page.TP.day);
page.setD({ support: false, member: { id: "m2", name: "x", roles: [] }, kinds: {}, events: [], projects: [], reports: [] });
{
  const before = page.sheet();
  await page.openSupSearch();
  ok("non-support gets no search", page.sheet() === before, page.sheet().slice(0, 100));
}
// ------------------------------------------------ keyboard: the sheet rides above it
ok("vv: boot tracks the visible height", page.rootVar("--vvh") === "800px" && page.sheetVar("--vvy") === "0px",
  page.rootVar("--vvh") + " / " + page.sheetVar("--vvy"));
ok("vv: resize + scroll wired", !!page.VV._ls.resize && !!page.VV._ls.scroll, Object.keys(page.VV._ls).join(","));
page.VV.height = 380; page.VV.fire("resize"); // the keyboard eats 420px
ok("vv: sheet glides up exactly the keyboard", page.rootVar("--vvh") === "380px" && page.sheetVar("--vvy") === "-420px",
  page.rootVar("--vvh") + " / " + page.sheetVar("--vvy"));
page.VV.height = 740; page.VV.fire("resize"); // a hiding URL bar is not a keyboard
ok("vv: small shrinks ignored", page.sheetVar("--vvy") === "0px", page.sheetVar("--vvy"));
page.VV.height = 800; page.VV.fire("resize");
ok("vv: keyboard away, sheet home", page.sheetVar("--vvy") === "0px", page.sheetVar("--vvy"));

// ------------------------------------------------ boot: data first, one flight, instant box
ok("boot: no chat scripts race the first paint", !headScripts.some(x => x && x.endsWith(".js")), headScripts.join(","));
fetchImpl = async url => { fetchLog.push(url);
  const j = String(url).endsWith("/team") ? TSEED : DSEED;
  return { ok: true, json: async () => JSON.parse(JSON.stringify(j)) }; };
page.setD(DSEED); page.setT(null); page.setVIEW("me");
await Promise.all([page.loadTeam(true), page.loadTeam(true), page.openSupSearch()]);
ok("single flight: three callers, one /team", fetchLog.filter(u => String(u).endsWith("/team")).length === 1, fetchLog.join(","));
page.setT(null); fetchLog.length = 0;
{
  const p = page.openSupSearch(); // not awaited: the box must be up before the team lands
  ok("search opens instantly, skeleton first", page.sheet().includes('id="srQ"') && els.get("#srR").innerHTML.includes("در راه‌ست"),
    page.sheet().slice(0, 120) + " / " + els.get("#srR").innerHTML.slice(0, 80));
  await p;
  const painted = els.get("#srR").innerHTML;
  ok("team fills the open box", page.T && painted.includes("srow"), painted.slice(0, 120));
}
headScripts.length = 0; fetchLog.length = 0; page.setT(null);
await page.load(true);
await new Promise(r => setTimeoutReal(r, 30)); // voice onload chains chat
ok("data lands before chat flies", fetchLog.length && !String(fetchLog[0]).includes("voice.js")
  && headScripts.some(x => x.includes("voice.js")) && headScripts.some(x => x.includes("chat.js")),
  fetchLog.join(",") + " / " + headScripts.join(","));

console.log(`\nmesrch: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
