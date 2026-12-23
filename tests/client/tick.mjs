#!/usr/bin/env node
// Tick-round tests: rapid ticks never lose, and the system answers fast.
// Seeds throwaway data, boots the real server, then:
//   S. server over HTTP: the light tick reply carries exactly the ticked task (== the full
//      payload's copy), the old full reply still works, the report lines are right.
//   T. client: the REAL inline script of static/me.html in a fake browser, with a gated fetch
//      that delivers tick replies out of order — every tick must survive, with no repaint storm.
// Usage:  node tests/client/tick.mjs   (TEST_PORT=8234 to change the port)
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
    querySelector: () => null, querySelectorAll: () => [], closest: () => null,
    setAttribute() {}, getAttribute: () => null,
  };
}
function rowStub(key) {
  const cls = new Set();
  const chk = { attrs: {}, setAttribute(k, v) { chk.attrs[k] = v; } };
  return {
    dataset: { k: key }, _cls: cls, _chk: chk,
    classList: { add: c => cls.add(c), remove: c => cls.delete(c),
      toggle: (c, v) => (v ? cls.add(c) : cls.delete(c)), contains: c => cls.has(c) },
    querySelector: s => (s === ".chk" ? chk : null),
  };
}
function makeWorld() {
  const store = new Map(), sstore = new Map(), els = new Map(), listeners = {};
  const world = {
    store, listeners, rows: [], renders: 0,
    gateOn: false, held: [], failPost: false,
    location: { pathname: `/me/${TOKEN}`, hash: "", search: "" },
    navigator: { userAgent: "node-test", onLine: true, standalone: false },
    history: { state: null, pushState() {}, replaceState() {}, back() {} },
    scrollTo() {}, innerHeight: 800,
    matchMedia: () => ({ matches: false }),
    requestAnimationFrame: fn => fn(),
    setInterval: (fn, ms) => { (world.timers ||= []).push({ fn, ms }); return world.timers.length; },
    setTimeout: (fn, ms, ...a) => setTimeoutReal(() => { if (globalThis.__w === world) fn(...a); }, ms),
    localStorage: { getItem: k => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k) },
    sessionStorage: { getItem: k => (sstore.has(k) ? sstore.get(k) : null),
      setItem: (k, v) => sstore.set(k, String(v)), removeItem: k => sstore.delete(k) },
    addEventListener: (t, f) => ((listeners[t] ||= []).push(f)),
    fire: (t, ev) => (listeners[t] || []).forEach(f => f(ev || {})),
    release(i) {
      const h = world.held.splice(i, 1)[0];
      if (h) h.res(fetchReal(BASE + h.url, h.opts));
    },
    fetch: async (url, opts) => {
      if (opts && opts.method === "POST" && world.failPost) throw new TypeError("fetch failed (simulated offline)");
      if (world.gateOn && opts && opts.method === "POST" && String(url).includes("/done"))
        return new Promise(res => world.held.push({ url: String(url), opts, res }));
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
  world.document = {
    title: "", visibilityState: "visible", activeElement: null, fonts: undefined,
    documentElement: { style: { setProperty() {} } },
    head: { appendChild() {} },
    body: { classList: { add() {}, remove() {}, toggle() {} }, appendChild() {}, prepend() {} },
    createElement: () => elStub(),
    querySelector: s => { if (!els.has(s)) els.set(s, elStub()); return els.get(s); },
    querySelectorAll: s => (s === ".row[data-k]" ? world.rows : []),
    addEventListener: (t, f) => ((listeners["doc:" + t] ||= []).push(f)),
  };
  return world;
}

async function boot(SRC, world) {
  for (const k of ["window", "location", "navigator", "document", "localStorage", "sessionStorage",
      "matchMedia", "requestAnimationFrame", "setInterval", "setTimeout", "addEventListener",
      "history", "fetch"])
    Object.defineProperty(globalThis, k, { value: world[k], writable: true, configurable: true });
  globalThis.__w = world;
  eval(CORE + SRC + `;globalThis.__page = { load, render, api, tick, find, ekey, adoptD, adoptT, paintTick, sortEv, trow,
    get D(){ return D; }, get T(){ return T; }, get PENDN(){ return PEND.size; },
    get PDIRTY(){ return PDIRTY; }, get TOUCH(){ return TOUCH; } };`);
  await globalThis.__page.load();
  return globalThis.__page;
}

// a tap on a task checkbox through the REAL document click dispatcher of the page
async function tapChk(world, key) {
  const row = { dataset: { k: key } };
  const chk = { closest: sel => (sel === ".row" ? row : null) };
  await world.listeners["doc:click"][0]({ target: { closest: sel => (sel === ".chk" ? chk : null) } });
}

const getPayload = async () => (await fetchReal(`${BASE}${API}`, { cache: "no-store" })).json();
const evOf = (p, k) => p.events.find(e => e.pid + "|" + e.month + "|" + e.key === k);

// ---------------------------------------------------------------- suite S: server
async function suiteS(ctx) {
  const p0 = await getPayload();
  const openIn = p0.events.filter(e => e.pid === "_in" && !e.done);
  ok("S1. seed has open tasks", openIn.length >= 2, openIn.length);
  const KA = openIn[0].pid + "|" + openIn[0].month + "|" + openIn[0].key;
  const KP = (() => { const e = p0.events.find(e => e.pid !== "_in" && !e.done); return e.pid + "|" + e.month + "|" + e.key; })();
  ctx.KA = KA;
  const post = (u, b) => fetchReal(`${BASE}${API}${u}`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });

  const rl = await post("/done?light=1", { pid: "_in", month: "_in", key: KA.split("|")[2], done: true, note: "گردن گرفتم" });
  const lightTxt = await rl.text();
  const light = JSON.parse(lightTxt);
  const p1 = await getPayload();
  ok("S2. light reply shape {ok,rev,event}", light.ok === true && typeof light.rev === "string" && light.event && light.event.done === true, lightTxt.slice(0, 120));
  ok("S3. light task == full payload copy", JSON.stringify(light.event) === JSON.stringify(evOf(p1, KA)));
  ok("S4. light reply is tiny", lightTxt.length < 4096, lightTxt.length + "B");

  const [pp, pm, pk] = KP.split("|");
  const rl2 = await post("/done?light=1", { pid: pp, month: pm, key: pk, done: true });
  const light2 = await rl2.json();
  const p2 = await getPayload();
  ok("S5. project task: light == full copy", JSON.stringify(light2.event) === JSON.stringify(evOf(p2, KP)));

  const rf = await post("/done", { pid: "_in", month: "_in", key: KA.split("|")[2], done: false });
  const full = await rf.json();
  ok("S6. old full reply intact (events, no event)", Array.isArray(full.events) && full.event === undefined && evOf(full, KA).done === false);

  const fullTxt = JSON.stringify(await getPayload());
  ok("S7. light < full/5", lightTxt.length * 5 < fullTxt.length, `${lightTxt.length}B vs ${fullTxt.length}B`);

  await post("/done?light=1", { pid: "_in", month: "_in", key: KA.split("|")[2], done: true });
  const rr = await post("/report", { text: "گزارش تست" });
  const rep = await rr.json();
  const lbl = evOf(await getPayload(), KA).label;
  ok("S8. report lines list the ticked task", rep.sent && rep.sent.done.some(x => String(x).includes(lbl.split("،")[0].slice(0, 12))), JSON.stringify((rep.sent || {}).done).slice(0, 160));
}

// ---------------------------------------------------------------- suite T: client race
async function suiteT(SRC) {
  const w = makeWorld();
  const p0 = await getPayload();
  const open = p0.events.filter(e => !e.done);
  const [XA, XB] = [open[0], open[1]].map(e => e.pid + "|" + e.month + "|" + e.key);
  w.rows = [rowStub(XA), rowStub(XB)];
  const pg = await boot(SRC, w);
  ok("T1. page loads with the tasks open", pg.find(XA) && !pg.find(XA).done && pg.find(XB) && !pg.find(XB).done);
  const r0 = w.renders;

  // T2: two rapid ticks; replies land OUT OF ORDER — nothing may un-tick, nothing may repaint yet
  w.gateOn = true;
  const t1 = pg.tick(pg.find(XA), true), t2 = pg.tick(pg.find(XB), true);
  await sleep(30);
  ok("T2. optimistic: both ticked, pending", pg.find(XA).done && pg.find(XB).done && pg.PENDN === 2, "pend=" + pg.PENDN);
  ok("T3. optimistic paint is surgical (no repaint)", w.renders === r0 && w.rows[0]._cls.has("done") && w.rows[1]._cls.has("done"), `renders=${w.renders - r0}`);
  w.release(1); w.release(0);   // second reply first
  await Promise.all([t1, t2]);
  ok("T4. out-of-order replies: both stay ticked", pg.find(XA).done && pg.find(XB).done && pg.PENDN === 0);
  const ps = await getPayload();
  ok("T5. server recorded both", evOf(ps, XA).done && evOf(ps, XB).done);
  ok("T6. still no repaint during the burst", w.renders === r0, `renders=${w.renders - r0}`);
  await sleep(900);             // the one settle paint
  ok("T7. exactly one settle repaint follows", w.renders === r0 + 1, `renders=${w.renders - r0}`);
  ok("T8. success toast shown", w.toast.innerHTML.includes("ثبت شد"), w.toast.innerHTML.slice(0, 80));
  const r1 = w.renders;

  // T3: a STALE full snapshot (poller-style) must not wipe a pending tick; the paint waits
  const stale = JSON.parse(JSON.stringify(await getPayload()));
  (stale.events.find(e => e.pid + "|" + e.month + "|" + e.key === XB).notes ||= []).push(
    { id: "ext", by: "مدیر", who: "mgr", at: "2026-12-20T00:00:01", text: "دیر نکن", kind: "note" });
  const t3 = pg.tick(pg.find(XA), false);
  await sleep(30);
  pg.adoptD(JSON.parse(JSON.stringify(stale)));   // pre-untick snapshot lands mid-flight
  ok("T9. stale snapshot keeps the pending untick", !pg.find(XA).done && pg.PDIRTY === true && w.renders === r1,
    `done=${pg.find(XA).done} renders=${w.renders - r1}`);
  w.release(0);
  await t3;
  await sleep(900);
  ok("T10. settle adopts the outside change too", pg.find(XB).notes.some(n => n.id === "ext") && !pg.find(XA).done, `renders=${w.renders - r1}`);
  ok("T11. one repaint for the whole episode", w.renders === r1 + 1, `renders=${w.renders - r1}`);
  const r2 = w.renders;

  // T4: a failed tick reverts, politely
  w.gateOn = false; w.failPost = true;
  await pg.tick(pg.find(XB), false);
  ok("T12. failed tick reverts to ticked", pg.find(XB).done && pg.PENDN === 0);
  ok("T13. failure toasts", w.toast.innerHTML.length > 0);
  await sleep(900);
  w.failPost = false;
  const r3 = w.renders;

  // T5: repaints wait for the fingers
  w.gateOn = true;
  w.fire("pointerdown");
  const t5 = pg.tick(pg.find(XB), false);
  await sleep(30);
  w.release(0);
  await t5;
  await sleep(900);
  ok("T14. no repaint while a finger is down", w.renders === r3 && pg.TOUCH === 1, `renders=${w.renders - r3}`);
  w.fire("pointerup");
  await sleep(800);
  ok("T15. paint follows the lift", w.renders === r3 + 1 && !pg.find(XB).done, `renders=${w.renders - r3}`);
  w.gateOn = false;

  // T6: the real tap path, through the document dispatcher
  await tapChk(w, XB);
  await sleep(900);
  ok("T16. dispatcher tap ticks + settles", pg.find(XB).done && w.renders === r3 + 2, `renders=${w.renders - r3}`);
  const pe = await getPayload();
  ok("T17. server agrees in the end", evOf(pe, XA).done === false && evOf(pe, XB).done === true);

  const hourOrder = [
    {date: "1405.10.02", time: "10:00", done: false},
    {date: "1405.10.02", time: "06:00", done: false},
    {date: "1405.10.02", time: "08:05", done: false},
  ].sort(pg.sortEv).map(e => e.time).join(",");
  ok("H1. member sorts same-day tasks by clock", hourOrder === "06:00,08:05,10:00", hourOrder);
  const hourRow = pg.trow({...pg.find(XA), time: "09:30"}, {});
  ok("H2. member row shows optional clock time", hourRow.includes("ساعت ۰۹:۳۰"), hourRow.slice(0, 300));
}

// ---------------------------------------------------------------- orchestrator
async function main() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ritm-tick-"));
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
    globalThis.__tickSrv = server; globalThis.__tickTmp = tmp;
    server.stderr.on("data", d => { serverErr = (serverErr + d).slice(-3000); });
    let ready = false;
    for (let i = 0; i < 150; i++) {
      if (server.exitCode !== null) throw new Error("server exited early: " + serverErr.slice(-500));
      try { const r = await fetchReal(`${BASE}/api/pulse`, { cache: "no-store" }); if (r.ok) { ready = true; break; } }
      catch (_) {}
      await sleep(200);
    }
    if (!ready) throw new Error("server never came up: " + serverErr.slice(-500));

    const html = fs.readFileSync(path.join(ROOT, "static", "me.html"), "utf8");
    const inlines = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
    const SRC = inlines[inlines.length - 1][1];
    if (!SRC.includes("async function tick(")) throw new Error("me.html inline script not found");

    console.log("— suites:");
    await suiteS({});
    await suiteT(SRC);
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

// an uncaught crash must still bury the server and the temp data (no stale port/data for the next run)
process.on("uncaughtException", e => {
  fail++;
  console.log("FATAL  " + (e && e.message ? e.message : e));
  try { globalThis.__tickSrv && globalThis.__tickSrv.kill("SIGKILL"); } catch (_) {}
  try { globalThis.__tickTmp && fs.rmSync(globalThis.__tickTmp, { recursive: true, force: true }); } catch (_) {}
  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(1);
});

await main();
