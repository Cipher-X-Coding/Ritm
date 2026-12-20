// ctx menus, behaviorally: popup on desktop, sheet on phone, both swipes.
// Run:  node tests/client/ctx.mjs   (no server, no deps — a hand-rolled DOM)
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const SRC = fs.readFileSync(path.join(ROOT, "static", "ctx.js"), "utf8");

let passed = 0, failed = 0;
const ok = (n, c, x = "") => { c ? passed++ : (failed++, console.log(`FAIL  ${n}` + (x ? `  ←  ${x}` : ""))); };
const sleep = ms => new Promise(r => setTimeout(r, ms));

function makeEnv({ fine }) {
  const registry = [];                       // every created node, for querySelectorAll/dismiss
  const listeners = {};                      // document-level, by type
  const mkEl = (tag, row) => {
    const el = {
      tag, row: !!row, removed: false, parent: null,
      className: "", _cls: new Set(), dataset: {}, style: {},
      textContent: "", _html: "", children: [], handlers: {},
      offsetWidth: 200, offsetHeight: 150,
      classList: {
        add: c => el._cls.add(c), remove: c => el._cls.delete(c),
        toggle: (c, f) => (f === undefined ? (el._cls.has(c) ? el._cls.delete(c) : el._cls.add(c)) : (f ? el._cls.add(c) : el._cls.delete(c))),
        contains: c => el._cls.has(c),
      },
      setAttribute: () => {}, focus: () => {}, click: () => el.handlers.click && el.handlers.click({ target: el }),
      appendChild: c => { c.parent = el; el.children.push(c); return c; },
      remove: () => { el.removed = true; },
      contains: t => t === el || (t && t.row && el === rowHost.row) || (t && t.inside === el),
      closest: sel => {
        if (el.row) return null;              // the row itself: closest(sel) below decides
        return null;
      },
      querySelector: sel => {
        if (sel === "button:not(.dis)") return { focus: () => {} };
        if (sel === "[data-open]") return el.row ? { dataset: { open: "2" } } : null;
        if (sel === ".tx b" || sel === ".ttl") return { textContent: "  یک ردیف آزمایشی  " };
        return null;
      },
      querySelectorAll: () => [],
      addEventListener: (t, f) => { (el.handlers[t] = el.handlers[t] || []).push(f); },
    };
    Object.defineProperty(el, "innerHTML", { get: () => el._html, set: v => { el._html = v; } });
    registry.push(el);
    return el;
  };
  const rowHost = {};
  const row = mkEl("div", true);
  row.dataset = { k: "p1|m1|k1", go: "c7", i: "0" };
  row.closest = sel => (sel === ".chk" || sel === "button,a" ? null : row);   // target hits the row…
  rowHost.row = row;
  const target = { closest: sel => row.closest(sel) };                          // …through the event target
  const btnTarget = id => ({ closest: s => (s === "[data-id]" ? { dataset: { id }, disabled: false } : null) });
  const doc = {
    _css: null,
    getElementById: id => (id === "rm-css" ? doc._css : null),
    createElement: t => mkEl(t),
    head: { appendChild: el => { if (el.tag === "style") doc._css = el; } },
    body: { appendChild: () => {} },
    documentElement: {},
    querySelector: sel => registry.find(e => !e.removed && e.className.split(" ").includes(sel.slice(1))) || null,
    querySelectorAll: sel => {
      const names = sel.split(",").map(s => s.trim().slice(1));
      return registry.filter(e => !e.removed && names.some(n => e.className.split(" ").includes(n)));
    },
    addEventListener: (t, f) => { (listeners[t] = listeners[t] || []).push(f); },
    removeEventListener: (t, f) => { listeners[t] = (listeners[t] || []).filter(g => g !== f); },
  };
  const win = {
    CTX: undefined, innerWidth: 390, innerHeight: 844,
    matchMedia: q => ({ matches: q.includes("pointer:fine") ? fine : q.includes("reduced-motion") ? false : false }),
  };
  const nav = { vibrate: () => true };
  const fn = new Function("window", "document", "navigator", "innerWidth", "innerHeight",
    "matchMedia", "setTimeout", "clearTimeout", "Date", SRC + "\nreturn window.CTX;");
  const CTX = fn(win, doc, nav, win.innerWidth, win.innerHeight, win.matchMedia, setTimeout, clearTimeout, Date);
  const byClass = cls => registry.filter(e => !e.removed && e.className.split(" ").includes(cls));
  const fire = (t, e) => (listeners[t] || []).forEach(f => f(e));
  // document.open pick helper: click the menu/sheet button with data-id=id
  const pick = (box, id) => (box.handlers.click || []).forEach(f => f({ target: btnTarget(id) }));
  return { CTX, doc, row, target, fire, byClass, pick, listeners };
}
const ctxEv = target => ({ target, clientX: 100, clientY: 200, prevented: false, preventDefault() { this.prevented = true; } });
const tch = (target, x, y) => ({ target, touches: [{ clientX: x, clientY: y }] });
const tchEnd = (x, y) => ({ changedTouches: [{ clientX: x, clientY: y }] });

// 1. desktop right-click → popup at the cursor, pick runs
{
  const t = makeEnv({ fine: true });
  let picked = null;
  t.CTX.attach(t.doc, ".trow", {
    items: () => [{ id: "done", ic: "x", t: "انجام شد" }, { id: "del", ic: "y", t: "حذف", red: 1 }],
    onPick: (el, id) => { picked = [el === t.row, id]; },
  });
  const e = ctxEv(t.target);
  t.fire("contextmenu", e);
  ok("x-desktop.popup opens", t.byClass("rm-menu").length === 1 && t.byClass("rm-scrim").length === 1, t.byClass("rm-menu").length);
  const mn = t.byClass("rm-menu")[0];
  ok("x-desktop.popup items", (mn.innerHTML.match(/data-id=/g) || []).length === 2, mn.innerHTML.slice(0, 60));
  ok("x-desktop.popup placed", mn.style.left === "8px" || mn.style.left.endsWith("px"), mn.style.left);
  ok("x-desktop.native suppressed", e.prevented === true);
  t.pick(mn, "done");
  ok("x-desktop.pick runs", picked && picked[0] === true && picked[1] === "done", JSON.stringify(picked));
  ok("x-desktop.pick dismisses", t.byClass("rm-menu").length === 0 && t.byClass("rm-scrim").length === 0);
}
// 2. phone right-click event → bottom sheet instead
{
  const t = makeEnv({ fine: false });
  t.CTX.attach(t.doc, ".trow", { items: () => [{ id: "a", t: "الف" }], title: () => "سربرگ" });
  t.fire("contextmenu", ctxEv(t.target));
  ok("x-phone.sheet opens", t.byClass("rm-sheet").length === 1 && t.byClass("rm-menu").length === 0);
  const sh = t.byClass("rm-sheet")[0];
  ok("x-phone.sheet title+grab", sh.innerHTML.includes("rm-grab") && sh.innerHTML.includes("سربرگ"));
}
// 3. empty items → the system menu stays
{
  const t = makeEnv({ fine: true });
  t.CTX.attach(t.doc, ".trow", { items: () => [] });
  const e = ctxEv(t.target);
  t.fire("contextmenu", e);
  ok("x-empty.system menu stays", e.prevented === false && t.byClass("rm-menu").length === 0);
}
// 4. long-press → sheet, and the click after it dies on the row
{
  const t = makeEnv({ fine: false });
  let opened = 0;
  t.CTX.attach(t.doc, ".trow", { items: () => [{ id: "a", t: "الف" }], onOpen: () => opened++ });
  t.fire("touchstart", tch(t.target, 50, 50));
  await sleep(560);
  ok("x-hold.sheet opens", t.byClass("rm-sheet").length === 1 && opened === 1, opened);
  t.fire("touchend", tchEnd(50, 50));
  let stopped = false, prevented = false;
  const rowClick = { target: { inside: t.row }, stopPropagation: () => { stopped = true; }, preventDefault: () => { prevented = true; } };
  t.fire("click", rowClick);
  ok("x-hold.row click swallowed", stopped && prevented);
}
// 5. moving the finger cancels the hold
{
  const t = makeEnv({ fine: false });
  let opened = 0;
  t.CTX.attach(t.doc, ".trow", { items: () => [{ id: "a", t: "الف" }], onOpen: () => opened++ });
  t.fire("touchstart", tch(t.target, 50, 50));
  t.fire("touchmove", tch(t.target, 50, 90));
  await sleep(560);
  ok("x-hold.move cancels", opened === 0 && t.byClass("rm-sheet").length === 0, opened);
  t.fire("touchend", tchEnd(50, 90));
}
// 6. swipe right → primary, instantly; row snaps back
{
  const t = makeEnv({ fine: false });
  let prim = 0;
  t.CTX.attach(t.doc, ".trow", { items: () => [{ id: "a", t: "الف" }], primary: el => { prim += el === t.row ? 1 : 0; return true; } });
  t.fire("touchstart", tch(t.target, 50, 100));
  t.fire("touchmove", tch(t.target, 130, 102));
  ok("x-swipe.row follows", t.row.style.transform === "translateX(80px)", t.row.style.transform);
  t.fire("touchend", tchEnd(130, 102));
  ok("x-swipe.primary fires", prim === 1, prim);
  ok("x-swipe.snaps back", t.row.style.transform === "", t.row.style.transform);
}
// 7. swipe left → the sheet; short swipes do nothing
{
  const t = makeEnv({ fine: false });
  let prim = 0;
  t.CTX.attach(t.doc, ".trow", { items: () => [{ id: "a", t: "الف" }], primary: () => { prim++; return true; } });
  t.fire("touchstart", tch(t.target, 200, 100));
  t.fire("touchmove", tch(t.target, 100, 102));
  t.fire("touchend", tchEnd(100, 102));
  ok("x-swipe.left opens sheet", t.byClass("rm-sheet").length === 1 && prim === 0, prim);
  const t2 = makeEnv({ fine: false });
  let prim2 = 0;
  t2.CTX.attach(t2.doc, ".trow", { items: () => [{ id: "a", t: "الف" }], primary: () => { prim2++; return true; } });
  t2.fire("touchstart", tch(t2.target, 50, 100));
  t2.fire("touchmove", tch(t2.target, 90, 102));
  t2.fire("touchend", tchEnd(90, 102));
  ok("x-swipe.short ignored", prim2 === 0 && t2.byClass("rm-sheet").length === 0, prim2);
}
// 8. except: the checkbox keeps its tap (no hold, no swipe)
{
  const t = makeEnv({ fine: false });
  let opened = 0, prim = 0;
  t.CTX.attach(t.doc, ".trow", { except: ".chk", items: () => [{ id: "a", t: "الف" }],
    onOpen: () => opened++, primary: () => { prim++; return true; } });
  const chkTarget = { closest: () => ({}) };   // closest(".trow") would hit, but…
  chkTarget.closest = sel => (sel === ".chk" ? {} : sel === ".trow" ? t.row : null);
  t.fire("touchstart", tch(chkTarget, 50, 50));
  t.fire("touchmove", tch(chkTarget, 140, 52));
  t.fire("touchend", tchEnd(140, 52));
  await sleep(560);
  ok("x-except.chk untouched", opened === 0 && prim === 0, `${opened}/${prim}`);
}
// 9. Escape closes; scrim click closes
{
  const t = makeEnv({ fine: true });
  t.CTX.attach(t.doc, ".trow", { items: () => [{ id: "a", t: "الف" }] });
  t.fire("contextmenu", ctxEv(t.target));
  ok("x-close.esc", (t.fire("keydown", { key: "Escape" }), t.byClass("rm-menu").length === 0));
  t.fire("contextmenu", ctxEv(t.target));
  const sc = t.byClass("rm-scrim")[0];
  (sc.handlers.click || []).forEach(f => f({}));
  ok("x-close.scrim", t.byClass("rm-menu").length === 0);
}
// 10. disabled items render unclickable
{
  const t = makeEnv({ fine: true });
  t.CTX.attach(t.doc, ".trow", { items: () => [{ id: "s", t: "ارسال", dis: 1 }] });
  t.fire("contextmenu", ctxEv(t.target));
  const mn = t.byClass("rm-menu")[0];
  ok("x-dis.disabled renders", mn.innerHTML.includes('class=" dis"') && mn.innerHTML.includes("disabled"), mn.innerHTML.slice(0, 120));
}

console.log(`\nctx: ${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
