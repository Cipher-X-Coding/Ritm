#!/usr/bin/env node
// Client-page tests: seeds throwaway data, boots the real server, then runs the REAL
// inline script of static/c.html (and the REAL static/csw.js) in Node with stubbed
// browser APIs + the REAL /api/c payload.
//   A. calm state  B. sticky action bar  C. offline  D. unified queue  SW. service worker
// Usage:  node tests/client/run.mjs   (TEST_PORT=8234 to change the port)
import { spawn, spawnSync } from "child_process";
import fs from "fs";
import os from "os";
import path from "path";
import { fileURLToPath } from "url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const CORE = fs.readFileSync(path.join(ROOT, "static", "core.js"), "utf8");
const TOKEN = "test-token-1234567890abcd";
const PORT = process.env.TEST_PORT || "8123";
const BASE = `http://127.0.0.1:${PORT}`;

let pass = 0, fail = 0;
const ok = (n, c, x = "") => { c ? pass++ : fail++; console.log(`${c ? "PASS" : "FAIL"}  ${n}${c ? "" : "  ← " + String(x).slice(0, 220)}`); };
const count = (s, sub) => s.split(sub).length - 1;

// ---------------------------------------------------------------- fixtures
const SCN_SENT = { v: 1, hook: "قلاب تست", body: "نریشن: سلام دنیا", caption: "کپشن تست", at: "2026-12-19T10:00:00", state: "sent", ok: null, req: null };
const VID_SENT = { v: 1, at: "2026-12-19T11:00:00", state: "sent", ok: null, req: null, w: 720, h: 1280,
  playable: true, src: "https://x/v.mp4", poster: "", risky: false, archived: false, pending: false, tg: "" };
const DUE = { due: "1405.09.20", txt: "تا فردا ساعت ۱۲", late: false, soon: true };

// ---------------------------------------------------------------- fake browser
function makeWorld(PAYLOAD, { startOffline = false, mutate = null } = {}) {
  const store = new Map();
  const payload = JSON.parse(JSON.stringify(PAYLOAD));
  if (mutate) mutate(payload);
  const app = { innerHTML: "" };
  const sheet = { innerHTML: "", scrollTop: 0, dataset: {}, classList: { add() {}, remove() {}, contains: () => false } };
  const toast = { textContent: "", classList: { add() {}, remove() {}, contains: () => false },
    querySelector: () => ({ onclick: null }) };
  Object.defineProperty(toast, "innerHTML", { get() { return this._h || ""; },
    set(v) { this._h = String(v); this.textContent = String(v).replace(/<[^>]*>/g, ""); }, configurable: true });
  const els = {
    "#app": app, "#sheet": sheet, "#toast": toast,
    "#scrim": { classList: { add() {}, remove() {} } },
    "#cmtGo": { onclick: null, disabled: false },
    "#vd": null,
  };
  const listeners = {};
  const world = {
    OFF: startOffline, app, sheet, toast, store, payload, listeners,
    postFn: null,   // (url, body) => payload override for POSTs
    window: {},
    location: { pathname: `/c/${TOKEN}`, hash: "", search: "" },
    navigator: { onLine: !startOffline, userAgent: "node-test", standalone: false },
    document: {
      title: "", visibilityState: "visible", activeElement: null,
      documentElement: { style: { setProperty() {} } },
      head: { appendChild() {} },
      body: { classList: { add() {}, remove() {}, toggle() {} }, appendChild() {}, prepend() {} },
      createElement: () => ({ style: {}, dataset: {}, classList: { add() {}, remove() {}, contains: () => false },
        setAttribute() {}, appendChild() {}, remove() {}, querySelector: () => ({ onclick: null }) }),
      querySelector: s => (s in els ? els[s] : null),
      querySelectorAll: () => [],
      addEventListener: (t, f) => ((listeners["doc:" + t] ||= []).push(f)),
    },
    localStorage: {
      getItem: k => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: k => store.delete(k),
    },
    matchMedia: () => ({ matches: false }),
    scrollY: 0, scrollTo() {},
    addEventListener: (t, f) => ((listeners[t] ||= []).push(f)),
    history: { state: null, back() {}, replaceState() {}, pushState() {} },
    fire: t => (listeners[t] || []).forEach(f => f()),
    fetch: async (url, opts) => {
      if (world.OFF) throw new TypeError("fetch failed (simulated offline)");
      if (opts && opts.method === "POST" && world.postFn) {
        const over = world.postFn(String(url), JSON.parse(opts.body || "{}"));
        if (over) return { ok: true, json: async () => JSON.parse(JSON.stringify(over)) };
      }
      if (String(url).endsWith(`/api/c/${TOKEN}`))
        return { ok: true, json: async () => JSON.parse(JSON.stringify(world.payload)) };
      if (String(url).endsWith("/api/pulse")) return { ok: true, json: async () => ({ rev: "boot.1" }) };
      return { ok: false, status: 404, json: async () => ({}) };
    },
  };
  return world;
}

async function boot(SRC, world) {
  for (const k of ["window", "location", "navigator", "document", "localStorage", "matchMedia",
      "scrollY", "scrollTo", "addEventListener", "history", "fetch"])
    Object.defineProperty(globalThis, k, { value: world[k], writable: true, configurable: true });
  eval(CORE + SRC + `;globalThis.__page = { load, render, api, loadCache, openContent, uqueue, byWhen,
    get D(){ return D; }, get OFFLINE(){ return OFFLINE; }, get PG(){ return PG_MONTH; } };`);
  await globalThis.__page.load();
  return globalThis.__page;
}

// a tap through the REAL document click dispatcher of the page
async function tap(world, act, dataset = {}) {
  const node = { dataset: { act, ...dataset }, disabled: false, closest: () => null, style: {} };
  const ev = { target: { closest: sel => (sel === "[data-act]" ? node : null) } };
  await world.listeners["doc:click"][0](ev);
  return node;
}

const firstX = p => { const m = p.months[0]; const x = m.contents.find(c => !c.published && !c.past); if (!x) throw new Error("no live content"); return { m: m.month, x }; };

// ---------------------------------------------------------------- suites A–D
async function suitesABCD(SRC, PAYLOAD) {
  // A. calm empty state
  {
    const w = makeWorld(PAYLOAD);
    await boot(SRC, w);
    ok("A1. calm card when nothing waits", w.app.innerHTML.includes("همه‌چیز به‌روزه"));
    ok("A2. no queue card when nothing waits", !w.app.innerHTML.includes("card qd"));
  }
  {
    const w = makeWorld(PAYLOAD, { mutate: p => { const { x } = firstX(p); x.scenario = { ...SCN_SENT }; } });
    await boot(SRC, w);
    ok("A3. queue replaces calm when something waits", w.app.innerHTML.includes("card qd") && !w.app.innerHTML.includes("همه‌چیز به‌روزه"));
  }
  {
    const w = makeWorld(PAYLOAD, { mutate: p => { p.months[0].approval = { ...p.months[0].approval, status: "changes_requested", resolved: null, at: "2026-12-18T10:00:00", note: "x" }; } });
    await boot(SRC, w);
    ok("A4. info-only month is not an action (calm stays)", w.app.innerHTML.includes("همه‌چیز به‌روزه") && !w.app.innerHTML.includes("رو تأیید می‌کنین"));
  }

  // B. sticky action bar
  async function sheetFor(mut) {
    const w = makeWorld(PAYLOAD, { mutate: p => { const { x } = firstX(p); mut(x, p); } });
    const pg = await boot(SRC, w);
    const { m, x } = firstX(w.payload);
    pg.openContent(m, x.code);
    return w.sheet.innerHTML;
  }
  {
    const s = await sheetFor(x => { x.scenario = { ...SCN_SENT }; x.scn_due = { ...DUE }; });
    ok("B1. scenario wait → bar with one approve pair", s.includes('class="actbar"') && count(s, "تأیید سناریو") === 1);
    ok("B2. due tag moved into the bar", s.includes("تا فردا ساعت ۱۲") && !s.includes('style="margin-top:14px"><button class="btn green"'));
  }
  {
    const s = await sheetFor(x => { x.video = { ...VID_SENT }; x.vid_due = { ...DUE, txt: "تا شنبه" }; });
    ok("B3. video wait → bar with one video pair", s.includes('class="actbar"') && count(s, "تأیید ویدیو") === 1 && s.includes("تا شنبه"));
  }
  {
    const s = await sheetFor(x => { x.scenario = { ...SCN_SENT }; x.video = { ...VID_SENT }; });
    ok("B4. both wait → one bar, two pairs", count(s, 'class="actbar"') === 1 && s.includes("تأیید ویدیو") && s.includes("تأیید سناریو"));
  }
  {
    const s = await sheetFor(x => { x.scenario = { ...SCN_SENT, state: "approved", ok: { by: "کارفرما", at: "2026-12-18T10:00:00" } }; });
    ok("B5. approved → no bar, status + change link kept", !s.includes('class="actbar"') && s.includes("تأیید کردین") && s.includes("اصلاحیه لازمه؟"));
  }
  {
    const s = await sheetFor(x => { x.scenario = { ...SCN_SENT, state: "changes", req: { note: "قلاب عوض بشه", voice: null } }; });
    ok("B6. changes-requested → no bar, wait banner kept", !s.includes('class="actbar"') && s.includes("نظرتون رسید"));
  }
  {
    const s = await sheetFor(x => { x.scenario = { ...SCN_SENT }; x.published = true; });
    ok("B7. published → no bar", !s.includes('class="actbar"'));
  }
  {
    const s = await sheetFor(() => {});
    ok("B8. plain content → no bar, placeholder kept", !s.includes('class="actbar"') && s.includes("هنوز آماده نشده"));
  }

  // C. offline
  {
    const w = makeWorld(PAYLOAD);
    await boot(SRC, w);
    const snap = JSON.parse(w.store.get(`c-cache-${TOKEN}`) || "null");
    ok("C1. snapshot saved with months + time", !!(snap && snap.d && snap.d.months && snap.d.months.length === 2 && snap.at));
    w.OFF = true; w.navigator.onLine = false; w.fire("offline");
    ok("C2. offline event raises banner, data kept", w.app.innerHTML.includes("offbar") && w.app.innerHTML.includes("محتواها"));
    await globalThis.__page.load(true);
    ok("C3. background refresh failure keeps page", !w.app.innerHTML.includes("کمی بعد دوباره باز کنین") && w.app.innerHTML.includes("offbar"));
    try { await globalThis.__page.api(""); ok("C4. api() throws Persian message offline", false, "did not throw"); }
    catch (e) { ok("C4. api() throws Persian message offline", /اینترنت وصل نیست/.test(e.message), e.message); }
    w.OFF = false; w.navigator.onLine = true; w.fire("online");
    await new Promise(r => setTimeout(r, 50));
    ok("C5. back online clears banner", !w.app.innerHTML.includes("offbar"));
  }
  {
    const w = makeWorld(PAYLOAD);
    await boot(SRC, w);
    const w2 = makeWorld(PAYLOAD, { startOffline: true });
    w2.store.set(`c-cache-${TOKEN}`, w.store.get(`c-cache-${TOKEN}`));
    await boot(SRC, w2);
    ok("C6. cold offline boot shows cached calendar", w2.app.innerHTML.includes("offbar") && w2.app.innerHTML.includes("محتواها"));
  }

  // D. unified queue
  {
    const w = makeWorld(PAYLOAD, { mutate: p => { p.months[0].asks = true; } });
    const pg = await boot(SRC, w);
    ok("D1. calendar ask joins the queue card", w.app.innerHTML.includes("card qd") && w.app.innerHTML.includes("برنامه ماه ۱"));
    ok("D2. no separate ask card on home", !w.app.innerHTML.includes("رو تأیید می‌کنین"));
    ok("D3. uqueue puts calendar first", pg.uqueue()[0].t === "cal" && pg.uqueue()[0].m.month === "01");
  }
  {
    const w = makeWorld(PAYLOAD, { mutate: p => { p.months[0].asks = true; const { x } = firstX(p); x.scenario = { ...SCN_SENT }; } });
    const pg = await boot(SRC, w);
    const h = w.app.innerHTML;
    ok("D4. mixed queue: calendar row before content row",
      h.indexOf("برنامه ماه ۱") !== -1 && h.indexOf("سناریوی") !== -1 && h.indexOf("برنامه ماه ۱") < h.indexOf("سناریوی"));
    ok("D5. count covers both", h.includes("۲ چیز منتظر شماست"));
    ok("D6. uqueue order", pg.uqueue().map(i => i.t).join(",") === "cal,scn");
  }
  {
    const w = makeWorld(PAYLOAD, { mutate: p => { p.months[1].asks = true; } });
    const pg = await boot(SRC, w);
    await tap(w, "q-open", { i: "0" });
    ok("D7. cal row tap → contents page of the right month", w.location.hash === "v=contents" && pg.PG === "02", `${w.location.hash} PG=${pg.PG}`);
    w.location.hash = "#" + w.location.hash.replace(/^#/, "");   // what the browser would hold
    pg.render();
    ok("D8. contents page shows the ask card with buttons", w.app.innerHTML.includes("رو تأیید می‌کنین") && w.app.innerHTML.includes('data-act="approve"'));
  }
  {
    const w = makeWorld(PAYLOAD, { mutate: p => { p.months[0].asks = true; } });
    await boot(SRC, w);
    ok("D9. calendar row reads «تأیید تقویم»", w.app.innerHTML.includes("تأیید تقویم"));
  }
  {
    const w = makeWorld(PAYLOAD, { mutate: p => { p.months[0].approval = { ...p.months[0].approval, status: "changes_requested", resolved: null, at: "2026-12-18T10:00:00", note: "لطفا جابه‌جا بشه" }; } });
    const pg = await boot(SRC, w);
    w.location.hash = "#v=contents";
    pg.render();
    ok("D10. contents page keeps the request-received banner", w.app.innerHTML.includes("درخواست تغییرتان"));
  }
  {
    const w = makeWorld(PAYLOAD, { mutate: p => { p.months[0].asks = true; const { x } = firstX(p); x.video = { ...VID_SENT }; } });
    const pg = await boot(SRC, w);
    const { m, x } = firstX(w.payload);
    pg.openContent(m, x.code);
    w.postFn = () => { const d = JSON.parse(JSON.stringify(w.payload));
      const c = d.months[0].contents.find(c => c.code === x.code);
      c.video = { ...c.video, state: "approved", ok: { by: "کارفرما", at: "2026-12-19T12:00:00" } };
      return d; };
    await tap(w, "vid-ok");
    ok("D11. approve-last-video advances to calendar", w.location.hash === "v=contents" && pg.PG === "01", `${w.location.hash} PG=${pg.PG}`);
    ok("D12. toast names the next item", w.toast.textContent.includes("بعدی: برنامه"), w.toast.textContent);
  }
  {
    const w = makeWorld(PAYLOAD, { mutate: p => { const m = p.months[0];
      const xs = m.contents.filter(c => !c.published && !c.past);
      xs[0].video = { ...VID_SENT }; xs[1].video = { ...VID_SENT }; } });
    const pg = await boot(SRC, w);
    const { m, x } = firstX(w.payload);
    pg.openContent(m, x.code);
    w.postFn = () => { const d = JSON.parse(JSON.stringify(w.payload));
      d.months[0].contents.find(c => c.code === x.code).video.state = "approved";
      return d; };
    await tap(w, "vid-ok");
    ok("D13. approve advances to next content sheet", w.location.hash === "" && w.sheet.innerHTML.includes("actbar"), "hash=" + w.location.hash);
  }
}

// ---------------------------------------------------------------- custom sections (read-only, including empty projects)
async function suiteCustom(SRC) {
  const payload = (sections, custom = true) => ({
    project: "پروژهٔ سفارشی", brand: {name: "", color: "#0b7a52", contact: "", logo: false},
    months: [], sections, custom, push: {key: "", ask: ""},
  });
  const section = (id, tasks = []) => ({id, name: id === "empty" ? "بخش خالی" : "بخش کار",
    categories: [{id: "general", name: "عمومی"}], tasks});
  const task = {id: "ct1", title: "وظیفه <خطر>", date: "1405.10.02", wd: "چهارشنبه", nice: "۲ دی",
    past: false, today: true, desc: "توضیح <خطر>", category: "general", category_name: "عمومی",
    owner: "علی", done: false, done_by: "", done_at: ""};
  {
    const w = makeWorld(payload([section("empty"), section("one", [task])]));
    await boot(SRC, w);
    ok("CU1. custom hero and both sections render", w.app.innerHTML.includes("پروژه سفارشی") && w.app.innerHTML.includes("بخش خالی") && w.app.innerHTML.includes("بخش کار"));
    ok("CU2. empty section has its own calm state", w.app.innerHTML.includes("هنوز وظیفه‌ای در این بخش نیست."));
    ok("CU3. title/date/assignee/description/category are visible", ["وظیفه", "چهارشنبه", "علی", "توضیح", "عمومی"].every(x => w.app.innerHTML.includes(x)));
    ok("CU4. custom markup is escaped", !w.app.innerHTML.includes("<خطر>") && w.app.innerHTML.includes("&lt;خطر&gt;"));
    ok("CU5. no client mutation actions in custom view", !w.app.innerHTML.includes('data-act="approve"') && !w.app.innerHTML.includes('data-act="delete"') && !w.app.innerHTML.includes('data-act="tick"'));
  }
  {
    const w = makeWorld(payload([section("empty")]));
    await boot(SRC, w);
    ok("CU6. empty custom project is not the month empty state", w.app.innerHTML.includes("هنوز بخش سفارشی‌ای ساخته نشده") === false && w.app.innerHTML.includes("بخش خالی") && !w.app.innerHTML.includes("هنوز برنامه‌ای نیست"));
  }
  {
    const w = makeWorld(payload([]));
    await boot(SRC, w);
    ok("CU7. custom project with no sections has an empty state", w.app.innerHTML.includes("هنوز بخش سفارشی‌ای ساخته نشده") && !w.app.innerHTML.includes("هنوز برنامه‌ای نیست"));
  }
  {
    const ordinary = payload([section("one", [task])]); ordinary.custom = false;
    const w = makeWorld(ordinary);
    await boot(SRC, w);
    ok("CU8. ordinary monthless project keeps old empty state", w.app.innerHTML.includes("هنوز برنامه‌ای نیست") && !w.app.innerHTML.includes("پروژه سفارشی"));
  }
  {
    const w = makeWorld(payload([section("empty")])); w.location.hash = "#v=sections";
    await boot(SRC, w);
    ok("CU9. sections hash route works without months", w.app.innerHTML.includes("بخش‌های سفارشی") && w.app.innerHTML.includes("بخش خالی"));
  }
  {
    const missingDate = {...task, nice: "", wd: ""};
    const w = makeWorld(payload([section("one", [missingDate])]));
    await boot(SRC, w);
    ok("CU10. missing legacy date does not print undefined", !w.app.innerHTML.includes("undefined") && w.app.innerHTML.includes("—"));
  }
}

// ---------------------------------------------------------------- optional clock times
async function suiteHours(SRC, PAYLOAD) {
  const w = makeWorld(PAYLOAD, { mutate: p => { firstX(p).x.time = "08:05"; } });
  const pg = await boot(SRC, w);
  const { m, x } = firstX(w.payload);
  pg.openContent(m, x.code);
  ok("H1. client content sheet shows optional clock time", w.sheet.innerHTML.includes("ساعت ۰۸:۰۵"), w.sheet.innerHTML.slice(0, 240));

  const ordered = [
    {date: "1405.10.02", time: "10:00"},
    {date: "1405.10.02", time: "06:00"},
    {date: "1405.10.02", time: "08:05"},
  ].sort(pg.byWhen).map(x => x.time).join(",");
  ok("H2. client sorts same-day items by clock", ordered === "06:00,08:05,10:00", ordered);

  const base = {date: "1405.10.02", wd: "چهارشنبه", nice: "۲ دی", past: false, today: true,
    desc: "", category: "general", category_name: "عمومی", owner: "علی", done: false, done_by: "", done_at: ""};
  const customPayload = {
    project: "پروژهٔ ساعت", brand: {name: "", color: "#0b7a52", contact: "", logo: false},
    months: [], custom: true, push: {key: "", ask: ""},
    sections: [{id: "one", name: "بخش ساعت", categories: [{id: "general", name: "عمومی"}], tasks: [
      {...base, id: "late", title: "دیر", time: "07:05"},
      {...base, id: "early", title: "زود", time: "06:00"},
    ]}],
  };
  const cw = makeWorld(customPayload);
  await boot(SRC, cw);
  const html = cw.app.innerHTML;
  ok("H3. custom rows show clock times", html.includes("۰۷:۰۵") && html.includes("۰۶:۰۰"), html.slice(0, 300));
  ok("H4. custom sections order same-day tasks by clock", html.indexOf("زود") >= 0 && html.indexOf("زود") < html.indexOf("دیر"), html.slice(0, 500));
}

// ---------------------------------------------------------------- suite SW
function suiteSW(SRC_SW) {
  const listeners = {};
  const cacheStore = new Map();
  let NET_UP = true;
  Object.defineProperty(globalThis, "self", { value: {
    location: { origin: "https://ritm.test" },
    addEventListener: (t, f) => ((listeners[t] ||= []).push(f)),
    skipWaiting: () => {}, clients: { claim: async () => {} },
  }, writable: true, configurable: true });
  Object.defineProperty(globalThis, "caches", { value: { open: async () => ({
    put: async (k, v) => cacheStore.set(String(k), v),
    match: async k => cacheStore.get(String(k)) || null,
  }) }, writable: true, configurable: true });
  Object.defineProperty(globalThis, "fetch", { value: async req => {
    if (!NET_UP) throw new TypeError("offline");
    return { ok: true, url: req.url || req, clone() { return { ...this }; } };
  }, writable: true, configurable: true });
  eval(SRC_SW);

  const fireFetch = (method, url) => {
    let promise = null;
    const e = { request: { method, url }, respondWith: p => (promise = p) };
    listeners.fetch.forEach(f => f(e));
    return promise;
  };
  return (async () => {
    let r = await fireFetch("GET", "https://ritm.test/c/TOKEN123?open=05:0503");
    ok("SW1. online: responds + caches shell", !!r && r.ok && cacheStore.has("/c/TOKEN123"), [...cacheStore.keys()].join(","));
    NET_UP = false;
    r = await fireFetch("GET", "https://ritm.test/c/TOKEN123");
    ok("SW2. offline: serves cached shell", !!(r && r.ok));
    cacheStore.clear();
    try { await fireFetch("GET", "https://ritm.test/c/OTHER"); ok("SW3. offline uncached: throws", false, "resolved"); }
    catch (_) { ok("SW3. offline uncached: throws", true); }
    ok("SW4. API calls ignored", fireFetch("GET", "https://ritm.test/api/c/TOKEN123") === null);
    ok("SW5. POST ignored", fireFetch("POST", "https://ritm.test/c/TOKEN123") === null);
    ok("SW6. push handlers intact", (listeners.push || []).length === 1 && (listeners.notificationclick || []).length === 1);
    NET_UP = true;
    r = await fireFetch("GET", "https://ritm.test/static/core.js?v=3");
    const cachedCore = !!r && r.ok && cacheStore.has("/static/core.js");
    NET_UP = false;
    r = await fireFetch("GET", "https://ritm.test/static/core.js?v=3");
    ok("SW7. shared core cached online + served offline", cachedCore && !!r && r.ok);
  })();
}

// ---------------------------------------------------------------- orchestrator
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function main() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ritm-test-"));
  let server = null, serverErr = "";
  const stopServer = async () => {
    if (!server || server.exitCode !== null) return;
    server.kill("SIGTERM");
    for (let i = 0; i < 30 && server.exitCode === null; i++) await sleep(100);
    if (server.exitCode === null) server.kill("SIGKILL");
  };
  try {
    console.log("— seed:", tmp);
    const seed = spawnSync("python3", ["tests/client/seed.py"], {
      cwd: ROOT, encoding: "utf8",
      env: { ...process.env, MIZITO_DATA_DIR: tmp },
    });
    if (seed.status !== 0) throw new Error("seed failed: " + (seed.stderr || seed.stdout || seed.status));

    console.log("— server: " + BASE);
    server = spawn("python3", ["app.py"], {
      cwd: ROOT, env: { ...process.env, MIZITO_DATA_DIR: tmp, PORT, HOST: "127.0.0.1" },
      stdio: ["ignore", "pipe", "pipe"],
    });
    server.stderr.on("data", d => { serverErr = (serverErr + d).slice(-3000); });
    let ready = false;
    for (let i = 0; i < 150; i++) {
      if (server.exitCode !== null) throw new Error("server exited early: " + serverErr.slice(-500));
      try { const r = await fetch(`${BASE}/api/pulse`, { cache: "no-store" }); if (r.ok) { ready = true; break; } }
      catch (_) {}
      await sleep(200);
    }
    if (!ready) throw new Error("server never came up: " + serverErr.slice(-500));

    const pr = await fetch(`${BASE}/api/c/${TOKEN}`, { cache: "no-store" });
    if (!pr.ok) throw new Error("client API returned " + pr.status);
    const PAYLOAD = await pr.json();

    const html = fs.readFileSync(path.join(ROOT, "static", "c.html"), "utf8");
    const inlines = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
    const SRC = inlines[inlines.length - 1][1];
    const SRC_SW = fs.readFileSync(path.join(ROOT, "static", "csw.js"), "utf8");

    console.log("— suites:");
    await suitesABCD(SRC, PAYLOAD);
    await suiteCustom(SRC);
    await suiteHours(SRC, PAYLOAD);
    await suiteSW(SRC_SW);
  } catch (e) {
    fail++;
    console.log("FATAL  " + (e && e.message ? e.message : e));
    if (serverErr) console.log("--- server log (tail) ---\n" + serverErr);
  } finally {
    await stopServer();
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
}

await main();
