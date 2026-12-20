#!/usr/bin/env node
// Offline-round tests: me / shoot / studio survive a dead signal like the client page.
// Seeds throwaway data, boots the real server, then:
//   S. server over HTTP: studio + shoot payloads, /shoot/sw.js + /studio/sw.js routes.
//   M. client: the REAL inline script of static/me.html in a fake browser with a killable
//      fetch — snapshot boot, banner, retry, mid-visit offline, poller failure + recovery.
//   H. client: the REAL inline script of static/shoot.html — cache paint, pill, tick queue,
//      flush on reconnect.
//   T. client: the REAL inline script of static/studio.html — snapshot, banner, pending
//      drafts queued across a reload, flush on reconnect.
//   W. worker: the REAL static/msw.js — shell caching incl. /shoot/… + /studio/… paths.
// Usage:  node tests/client/offline.mjs   (TEST_PORT=8234 to change the port)
import { spawn, spawnSync } from "child_process";
import fs from "fs";
import os from "os";
import path from "path";
import { fileURLToPath } from "url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const CORE = fs.readFileSync(path.join(ROOT, "static", "core.js"), "utf8");
const TOKEN = "metest-token-1234567890ab";
const PORT = process.env.TEST_PORT || "8123";
const BASE = `http://127.0.0.1:${PORT}`;
const API = `/api/me/${TOKEN}`;

let pass = 0, fail = 0;
const ok = (n, c, x = "") => { c ? pass++ : fail++; console.log(`${c ? "PASS" : "FAIL"}  ${n}${c ? "" : "  ← " + String(x).slice(0, 220)}`); };
const setTimeoutReal = setTimeout;
const sleep = ms => new Promise(r => setTimeoutReal(r, ms));
const fetchReal = fetch;

// ---------------------------------------------------------------- fake browser
function elStub() {
  return {
    innerHTML: "", textContent: "", value: "", disabled: false, hidden: false, dataset: {},
    style: { setProperty() {} }, scrollTop: 0,
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    addEventListener() {}, removeEventListener() {}, appendChild() {}, remove() {},
    focus() {}, blur() {}, click() {}, scrollIntoView() {},
    querySelector: () => elStub(), querySelectorAll: () => [], closest: () => null,
    setAttribute() {}, getAttribute: () => null,
  };
}
// selectors the pages use as open-state questions (must read "nothing open")
const NULL_SEL = new Set([".sheet.on, #sheet.on", "#ed.open", "#sheet.on"]);
function makeWorld({ path, store = new Map(), online = true } = {}) {
  const sstore = new Map(), els = new Map(), listeners = {};
  const world = {
    store, listeners, renders: 0, timers: [],
    OFF: !online, FAILAPI: false,
    location: { pathname: path, hash: "", search: "" },
    navigator: { userAgent: "node-test", onLine: online, standalone: false },
    history: { state: null, pushState() {}, replaceState() {}, back() {} },
    scrollTo() {}, innerHeight: 800,
    matchMedia: () => ({ matches: false }),
    requestAnimationFrame: fn => fn(),
    setInterval: (fn, ms) => { world.timers.push({ fn, ms }); return world.timers.length; },
    setTimeout: (fn, ms, ...a) => setTimeoutReal(() => { if (globalThis.__w === world) fn(...a); }, ms),
    localStorage: { getItem: k => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k) },
    sessionStorage: { getItem: k => (sstore.has(k) ? sstore.get(k) : null),
      setItem: (k, v) => sstore.set(k, String(v)), removeItem: k => sstore.delete(k) },
    addEventListener: (t, f) => ((listeners[t] ||= []).push(f)),
    fire: (t, ev) => (listeners[t] || []).forEach(f => f(ev || {})),
    fetch: async (url, opts) => {
      if (world.OFF) throw new TypeError("fetch failed (simulated offline)");
      if (world.FAILAPI && !String(url).includes("/api/pulse")) throw new TypeError("fetch failed (simulated offline)");
      return fetchReal(BASE + url, opts);
    },
  };
  const app = elStub();
  let html = "";
  Object.defineProperty(app, "innerHTML", { get: () => html,
    set: v => { html = String(v); world.renders++; }, configurable: true });
  const toastBtn = { onclick: null };
  const toast = elStub();
  toast.querySelector = () => toastBtn;
  els.set("#app", app); els.set("#toast", toast);
  world.app = app; world.toast = toast; world.toastBtn = toastBtn;
  world.window = {};
  world.el = sel => { if (!els.has(sel)) els.set(sel, elStub()); return els.get(sel); };
  world.document = {
    title: "", visibilityState: "visible", activeElement: null, fonts: undefined,
    documentElement: { style: { setProperty() {} } },
    head: { appendChild() {} },
    body: { classList: { add() {}, remove() {}, toggle() {} }, appendChild() {}, prepend() {} },
    createElement: () => elStub(),
    querySelector: s => (NULL_SEL.has(s) ? null : world.el(s)),
    querySelectorAll: () => [],
    addEventListener: (t, f) => ((listeners["doc:" + t] ||= []).push(f)),
  };
  return world;
}

async function boot(SRC, world, expose) {
  for (const k of ["window", "location", "navigator", "document", "localStorage", "sessionStorage",
      "matchMedia", "requestAnimationFrame", "setInterval", "setTimeout", "addEventListener",
      "history", "fetch", "scrollTo", "innerHeight"])
    Object.defineProperty(globalThis, k, { value: world[k], writable: true, configurable: true });
  globalThis.__w = world;
  eval(CORE + SRC + `;globalThis.__page = { ${expose} };`);
  return globalThis.__page;
}

// a tap through the REAL document click dispatcher(s) of the page
async function tapAct(world, act) {
  const node = { dataset: { act }, disabled: false };
  const t = { closest: sel => (sel === "[data-act]" ? node : null) };
  for (const f of world.listeners["doc:click"] || []) await f({ target: t });
  return node;
}

const getMe = async () => (await fetchReal(`${BASE}${API}`, { cache: "no-store" })).json();
const post = (u, b) => fetchReal(`${BASE}${u}`,
  { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });
const inlineOf = f => {
  const html = fs.readFileSync(path.join(ROOT, "static", f), "utf8");
  const inlines = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  return inlines[inlines.length - 1][1];
};

// ---------------------------------------------------------------- suite S: server
async function suiteS(ctx) {
  const p0 = await getMe();
  const scn = p0.events.find(e => e.pid !== "_in" && e.kind === "scenario" && !e.done);
  const rec = p0.events.find(e => e.pid !== "_in" && e.kind === "recording" && !e.done);
  ok("S1. seed has a scenario + a recording task", !!(scn && rec));
  if (!scn || !rec) throw new Error("seed lacks scenario/recording events");
  ctx.scn = scn; ctx.rec = rec;
  ctx.studioAPI = `/api/me/${TOKEN}/scn/${scn.pid}/${scn.month}/${scn.key}`;
  ctx.shootAPI = `/api/me/${TOKEN}/shoot/${rec.pid}/${rec.month}/${rec.key}`;

  const st = await (await fetchReal(BASE + ctx.studioAPI, { cache: "no-store" })).json();
  ok("S2. studio payload has contents", Array.isArray(st.contents) && st.contents.length > 0, JSON.stringify(st).slice(0, 100));
  const sh = await (await fetchReal(BASE + ctx.shootAPI, { cache: "no-store" })).json();
  ok("S3. shoot payload has items", Array.isArray(sh.items) && sh.items.length > 0, JSON.stringify(sh).slice(0, 100));

  for (const [u, scope] of [["/shoot/sw.js", "/shoot/"], ["/studio/sw.js", "/studio/"]]) {
    const r = await fetchReal(BASE + u, { cache: "no-store" });
    const t = await r.text();
    ok(`S4. ${u} serves the worker for ${scope}`,
      r.ok && r.headers.get("service-worker-allowed") === scope && t.includes("SHELL_OK"), r.status);
  }
  for (const u of [`/shoot/${rec.pid}/${rec.month}/${rec.key}`, `/studio/${scn.pid}/${scn.month}/${scn.key}`]) {
    const r = await fetchReal(BASE + u, { cache: "no-store" });
    ok(`S5. ${u.split("/")[1]} page served no-store`, r.ok && (r.headers.get("cache-control") || "").includes("no-store"), r.status);
  }
}

// ---------------------------------------------------------------- suite M: me offline
async function suiteM(SRC, ctx) {
  const store = new Map();
  // M1: online boot saves the snapshot
  const w1 = makeWorld({ path: `/me/${TOKEN}`, store });
  const pg1 = await boot(SRC, w1, `load, render, api, find, ekey, adoptD, get D(){ return D; }, get OFFLINE(){ return OFFLINE; }`);
  await pg1.load();
  await sleep(950);
  ok("M1. online boot saves the snapshot", !!(pg1.D && store.get("me-snap-" + TOKEN)));

  // M2: cold offline boot paints the snapshot with a banner
  const w2 = makeWorld({ path: `/me/${TOKEN}`, store, online: false });
  const pg2 = await boot(SRC, w2, `load, render, api, find, get D(){ return D; }, get OFFLINE(){ return OFFLINE; }`);
  await pg2.load();
  ok("M2. cold offline boot shows cached tasks + banner",
    !!(pg2.D && pg2.OFFLINE && w2.app.innerHTML.includes("offbar") && w2.app.innerHTML.includes("تلاش دوباره")),
    `D=${!!pg2.D} OFFLINE=${pg2.OFFLINE}`);

  // M3–M5: mid-visit offline, failed retry, recovery
  const w3 = makeWorld({ path: `/me/${TOKEN}`, store });
  const pg3 = await boot(SRC, w3, `load, render, api, get D(){ return D; }, get OFFLINE(){ return OFFLINE; }`);
  await pg3.load();
  const hasTasks = w3.app.innerHTML.length > 500 && !w3.app.innerHTML.includes("offbar");
  w3.OFF = true; w3.navigator.onLine = false; w3.fire("offline");
  ok("M3. going offline mid-visit raises the banner, keeps the tasks",
    hasTasks && !!pg3.OFFLINE && w3.app.innerHTML.includes("offbar"));
  await tapAct(w3, "retry");
  ok("M4. retry while offline stays offline with a message",
    !!pg3.OFFLINE && w3.toast.innerHTML.includes("اینترنت وصل نیست"), w3.toast.innerHTML.slice(0, 60));
  w3.OFF = false; w3.navigator.onLine = true;
  await tapAct(w3, "retry");
  await sleep(950);
  ok("M5. retry online clears the banner",
    !pg3.OFFLINE && !w3.app.innerHTML.includes("offbar") && w3.toast.innerHTML.includes("وصل شد"));

  // M6–M7: the 2s poller fails and recovers (real server mutation bumps the rev)
  const w4 = makeWorld({ path: `/me/${TOKEN}`, store });
  const pg4 = await boot(SRC, w4, `load, render, api, get D(){ return D; }, get OFFLINE(){ return OFFLINE; }`);
  await pg4.load();
  const poll = w4.timers.find(t => t.ms === 2000).fn;
  await poll();
  const p0 = await getMe();
  const t1 = p0.events.find(e => e.pid === "_in" && !e.done);
  await post(`${API}/done`, { pid: "_in", month: "_in", key: t1.key, done: true });
  w4.FAILAPI = true;
  await poll();
  ok("M6. poller failure raises the banner (never under the fingers)",
    !!pg4.OFFLINE && w4.app.innerHTML.includes("offbar"));
  w4.FAILAPI = false;
  await post(`${API}/done`, { pid: "_in", month: "_in", key: t1.key, done: false });
  await poll();
  ok("M7. poller recovery clears the banner", !pg4.OFFLINE && !w4.app.innerHTML.includes("offbar"));
}

// ---------------------------------------------------------------- suite H: shoot offline
async function suiteH(SRC, ctx) {
  const { rec } = ctx;
  const hut = `/me/${TOKEN}/r/${rec.pid}/${rec.month}/${rec.key}`;
  const store = new Map();
  const exp = `refresh, paint, mark, flushQueue, get D(){ return D; }, get OFFLINE(){ return OFFLINE; }`;

  // H1: online boot caches the list
  const w1 = makeWorld({ path: hut, store });
  const pg1 = await boot(SRC, w1, exp);
  await sleep(250);
  const ck = "shoot:" + ctx.shootAPI;
  ok("H1. online boot caches the shoot list", !!(pg1.D && pg1.D.items && store.get(ck)), `D=${!!pg1.D}`);

  // H2: cold offline boot paints the cache with the pill
  const w2 = makeWorld({ path: hut, store, online: false });
  const pg2 = await boot(SRC, w2, exp);
  await sleep(250);
  const pill = w2.el("#net");
  ok("H2. cold offline boot shows cached list + pill",
    !!(pg2.D && pg2.D.items && pg2.OFFLINE === true && pill.hidden === false && pill.textContent.includes("آفلاین")),
    `D=${!!pg2.D} off=${pg2.OFFLINE} hidden=${pill.hidden}`);

  // H3–H4: a tick offline is queued, then sent on reconnect
  const code = pg2.D.items[0].code;
  await pg2.mark(0, true);
  const qk = "shootq:" + ctx.shootAPI;
  const q = JSON.parse(store.get(qk) || "{}");
  ok("H3. offline tick is queued on the phone", q[code] === true && !!(pg2.D.items[0].shot && pill.hidden === false));
  w2.OFF = false; w2.navigator.onLine = true;
  await pg2.flushQueue();
  const sh = await (await fetchReal(BASE + ctx.shootAPI, { cache: "no-store" })).json();
  const q2 = JSON.parse(store.get(qk) || "{}");
  ok("H4. reconnect flushes the queue to the server",
    sh.items[0].shot && q2[code] === undefined && pill.hidden === true, `shot=${!!sh.items[0].shot} hidden=${pill.hidden}`);

  // H5: the pill retries
  w2.OFF = true; w2.navigator.onLine = false;
  await tapAct(w2, "retry");
  await sleep(120);
  const stillOff = pg2.OFFLINE === true;
  w2.OFF = false; w2.navigator.onLine = true;
  await tapAct(w2, "retry");
  await sleep(250);
  ok("H5. pill tap retries (offline stays, online clears)", stillOff && pg2.OFFLINE === false && pill.hidden === true);
}

// ---------------------------------------------------------------- suite T: studio offline
async function suiteT(SRC, ctx) {
  const { scn } = ctx;
  const sut = `/me/${TOKEN}/s/${scn.pid}/${scn.month}/${scn.key}`;
  const store = new Map();
  const exp = `load, render, flush, edit, C, restorePend, get D(){ return D; }, get OFFLINE(){ return OFFLINE; }, get pending(){ return pending; }`;

  // T1: online boot caches the contents
  const w1 = makeWorld({ path: sut, store });
  const pg1 = await boot(SRC, w1, exp);
  await sleep(250);
  const ck = "studio:" + ctx.studioAPI;
  ok("T1. online boot caches the contents", !!(pg1.D && pg1.D.contents && store.get(ck)), `D=${!!pg1.D}`);

  // T2: cold offline boot paints the cache with a banner
  const w2 = makeWorld({ path: sut, store, online: false });
  const pg2 = await boot(SRC, w2, exp);
  await sleep(250);
  ok("T2. cold offline boot shows cached contents + banner",
    !!(pg2.D && pg2.D.contents && pg2.OFFLINE && w2.app.innerHTML.includes("offbar")), `D=${!!pg2.D} OFF=${pg2.OFFLINE}`);

  // T3–T5: a draft offline is queued across a reload, then sent on reconnect
  const code = pg2.D.contents[0].code;
  pg2.edit(pg2.C(code), "body", "متن آفلاین وسط بیابان");
  const qk = "studioq:" + ctx.studioAPI;
  const q = JSON.parse(store.get(qk) || "null");
  ok("T3. offline draft is queued on the phone", !!(q && q.code === code && q.f && q.f.body), JSON.stringify(q).slice(0, 80));
  const w3 = makeWorld({ path: sut, store, online: false });
  const pg3 = await boot(SRC, w3, exp);
  await sleep(250);
  const back = pg3.C(code).scn.draft.body;
  ok("T4. reload offline restores the queued draft", back === "متن آفلاین وسط بیابان", String(back).slice(0, 40));
  w3.OFF = false; w3.navigator.onLine = true;
  await pg3.flush();
  const st = await (await fetchReal(BASE + ctx.studioAPI, { cache: "no-store" })).json();
  const got = st.contents[0].scn.draft.body;
  ok("T5. reconnect sends the queued draft", got === "متن آفلاین وسط بیابان" && store.get(qk) === "null", String(got).slice(0, 40));

  // T6–T7: the 2s poller fails and recovers
  const w4 = makeWorld({ path: sut, store });
  const pg4 = await boot(SRC, w4, exp);
  await sleep(250);
  const poll = w4.timers.find(t => t.ms === 2000).fn;
  await poll();
  await post(ctx.studioAPI + "/save", { code, title: st.contents[0].title || "t" });
  w4.FAILAPI = true;
  await poll();
  ok("T6. poller failure raises the banner", !!pg4.OFFLINE && w4.app.innerHTML.includes("offbar"));
  w4.FAILAPI = false;
  await post(ctx.studioAPI + "/save", { code, title: (st.contents[0].title || "t") + "!" });
  await poll();
  ok("T7. poller recovery clears the banner", !pg4.OFFLINE && !w4.app.innerHTML.includes("offbar"));
}

// ---------------------------------------------------------------- suite W: the worker
function suiteW() {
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
  eval(fs.readFileSync(path.join(ROOT, "static", "msw.js"), "utf8"));

  const fireFetch = (method, url) => {
    let promise = null;
    const e = { request: { method, url }, respondWith: p => (promise = p) };
    listeners.fetch.forEach(f => f(e));
    return promise;
  };
  return (async () => {
    let r = await fireFetch("GET", "https://ritm.test/me/TOK?open=x");
    ok("W1. online: member shell cached (?open= shares one copy)", !!r && r.ok && cacheStore.has("/me/TOK"), [...cacheStore.keys()].join(","));
    for (const u of ["https://ritm.test/shoot/p1/05/k.scen1", "https://ritm.test/studio/p1/05/k.scen1",
        "https://ritm.test/me/TOK/r/p1/05/k.rec1", "https://ritm.test/me/TOK/s/p1/05/k.scen1"]) {
      r = await fireFetch("GET", u);
      const key = new URL(u).pathname;
      if (!(r && r.ok && cacheStore.has(key))) { ok("W2. shoot/studio shells cached online", false, u); return; }
    }
    ok("W2. shoot/studio shells cached online", true);
    NET_UP = false;
    r = await fireFetch("GET", "https://ritm.test/shoot/p1/05/k.scen1");
    const r2 = await fireFetch("GET", "https://ritm.test/studio/p1/05/k.scen1");
    ok("W3. offline: shoot + studio shells served", !!(r && r.ok && r2 && r2.ok));
    cacheStore.clear();
    try { await fireFetch("GET", "https://ritm.test/shoot/p1/05/k.scen1"); ok("W4. offline uncached: throws", false, "resolved"); }
    catch (_) { ok("W4. offline uncached: throws", true); }
    ok("W5. API calls ignored", fireFetch("GET", "https://ritm.test/api/me/TOK") === null);
    ok("W6. POST ignored", fireFetch("POST", "https://ritm.test/shoot/p1/05/k.scen1") === null);
    ok("W7. push handlers intact", (listeners.push || []).length === 1 && (listeners.notificationclick || []).length === 1 &&
      (listeners.pushsubscriptionchange || []).length === 1);
    NET_UP = true;
    r = await fireFetch("GET", "https://ritm.test/static/tokens.css?v=2");
    const cachedTok = !!r && r.ok && cacheStore.has("/static/tokens.css");
    NET_UP = false;
    r = await fireFetch("GET", "https://ritm.test/static/tokens.css?v=2");
    ok("W8. shared tokens cached online + served offline", cachedTok && !!r && r.ok);
  })();
}

// ---------------------------------------------------------------- orchestrator
async function main() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ritm-offline-"));
  let server = null, serverErr = "";
  const stopServer = async () => {
    if (!server || server.exitCode !== null) return;
    server.kill("SIGTERM");
    for (let i = 0; i < 30 && server.exitCode === null; i++) await sleep(100);
    if (server.exitCode === null) server.kill("SIGKILL");
  };
  try {
    console.log("— seed:", tmp);
    const seed = spawnSync("python3", ["tests/client/seed_me.py"], {
      cwd: ROOT, encoding: "utf8", env: { ...process.env, MIZITO_DATA_DIR: tmp },
    });
    if (seed.status !== 0) throw new Error("seed failed: " + (seed.stderr || seed.stdout || seed.status));

    console.log("— server: " + BASE);
    server = spawn("python3", ["app.py"], {
      cwd: ROOT, env: { ...process.env, MIZITO_DATA_DIR: tmp, PORT, HOST: "127.0.0.1" },
      stdio: ["ignore", "pipe", "pipe"],
    });
    globalThis.__offSrv = server; globalThis.__offTmp = tmp;
    server.stderr.on("data", d => { serverErr = (serverErr + d).slice(-3000); });
    let ready = false;
    for (let i = 0; i < 150; i++) {
      if (server.exitCode !== null) throw new Error("server exited early: " + serverErr.slice(-500));
      try { const r = await fetchReal(`${BASE}/api/pulse`, { cache: "no-store" }); if (r.ok) { ready = true; break; } }
      catch (_) {}
      await sleep(200);
    }
    if (!ready) throw new Error("server never came up: " + serverErr.slice(-500));

    const SRC_ME = inlineOf("me.html"), SRC_SH = inlineOf("shoot.html"), SRC_ST = inlineOf("studio.html");
    if (!SRC_ME.includes("async function tick(")) throw new Error("me.html inline script not found");
    if (!SRC_SH.includes("async function refresh(")) throw new Error("shoot.html inline script not found");
    if (!SRC_ST.includes("async function flush(")) throw new Error("studio.html inline script not found");

    console.log("— suites:");
    const ctx = {};
    await suiteS(ctx);
    await suiteM(SRC_ME, ctx);
    await suiteH(SRC_SH, ctx);
    await suiteT(SRC_ST, ctx);
    await suiteW();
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

process.on("uncaughtException", e => {
  console.log("FATAL  " + (e && e.message ? e.message : e));
  try { globalThis.__offSrv && globalThis.__offSrv.kill("SIGKILL"); } catch (_) {}
  try { globalThis.__offTmp && fs.rmSync(globalThis.__offTmp, { recursive: true, force: true }); } catch (_) {}
  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(1);
});

await main();
