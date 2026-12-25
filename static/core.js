/* ریتم — core: the helpers every page shares. Loaded before each page's inline script
   (and cached by every service worker, so offline keeps working):
   $/esc/fa, toast with actions, the token-page api (+keepalive/+hard, per-page
   messages), LIVE + typing + the 2s liveStart, the safety net, the install offer,
   the per-device theme engine (light/dark/auto).
   The manager's page keeps its own server api + pulse loop; the token pages share this. */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fa = s => String(s ?? "").replace(/\d/g, d => "۰۱۲۳۴۵۶۷۸۹"[d]);
let tt;
function toast(msg, action, fn) {
  const t = $("#toast");
  t.innerHTML = `<span>${esc(msg)}</span>` + (action ? `<button>${esc(action)}</button>` : "");
  if (action) t.querySelector("button").onclick = () => { t.classList.remove("on"); fn(); };
  t.classList.add("on");
  clearTimeout(tt); tt = setTimeout(() => t.classList.remove("on"), action ? 5200 : 2600);
}
/* the token pages talk to the office through this one door. A page that needs different
   words (the client's formal ones) defines const API_MSG = {off, link, err} itself. */
const API_MSG_DEF = {off: "اینترنت وصل نیست؛ وصل که شدی دوباره امتحان کن.",
  link: "این لینک دیگه معتبر نیست.", err: "ارتباط برقرار نشد؛ اینترنت رو بررسی کن و دوباره امتحان کن."};
async function api(path, body, o = {}) {
  const M = (typeof API_MSG !== "undefined" && API_MSG) || API_MSG_DEF;
  let r;
  try {
    r = await fetch(API + path, body ? {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body), ...(o.keep ? {keepalive: true} : {})} : {cache: "no-store"});
  } catch (_) {
    throw new Error(o.off || M.off);
  }
  let j = {};
  try { j = await r.json(); } catch (_) {}
  if (!r.ok) {
    const e = new Error(j.error || (r.status === 404 ? (o.link || M.link) : (o.err || M.err)));
    if (o.hard) e.hard = r.status === 404 || r.status === 400;
    throw e;
  }
  return j;
}
/* live: what anyone else does shows here within ~2 seconds, without refreshing.
   It never repaints under the fingers: while a sheet is open or something is being
   typed it waits — but a raised offline banner always earns one fresh try. */
const LIVE = {rev: null, run: false, dirty: false};
const typing = () => { const a = document.activeElement; return !!(a && a.matches && a.matches("input,textarea,select,[contenteditable=true]")); };
function liveStart(busy, reload) {
  const tick = async () => {
    if (LIVE.run || document.visibilityState !== "visible" || !D) return;
    LIVE.run = true;
    try {
      const r = await fetch("/api/pulse", {cache: "no-store"}); if (!r.ok) return;
      const v = (await r.json()).rev;
      if (LIVE.rev === null) { LIVE.rev = v; return; }
      if (v === LIVE.rev && !LIVE.dirty && !OFFLINE) return;   // a raised banner always earns one fresh try
      if (busy()) { LIVE.dirty = true; return; }
      LIVE.rev = v; LIVE.dirty = false;
      if ((await reload()) === false) LIVE.dirty = true;
    } catch (_) {} finally { LIVE.run = false; }
  };
  setInterval(tick, 2000);
  document.addEventListener("visibilitychange", tick);
  addEventListener("focus", tick);
}
/* safety net: a tap that fails anywhere still tells the user — aborted polls stay silent */
addEventListener("unhandledrejection",e=>{try{const r=e.reason||{};if(r&&r.name==="AbortError")return;e.preventDefault();const v=r&&r.message?r.message:(typeof r==="string"||typeof r==="number"?r:"خطایی پیش آمد.");const m=String(v);if(typeof toast==="function")toast(m)}catch(_){}});
/* PWA install: one quiet offer, on every page; gone once installed, dismissed, or already standalone */
(function(){let ev=null,el=null;const K="ritm-pwa-no",OK="ritm-installed";
const done=()=>{try{if(localStorage.getItem(OK)||localStorage.getItem(K))return true}catch(_){}return matchMedia("(display-mode: standalone)").matches||navigator.standalone===true};
const hide=()=>{try{localStorage.setItem(OK,"1")}catch(_){}if(el){el.remove();el=null}};
const show=()=>{if(el||done())return;el=document.createElement("div");el.className="pwa";
el.innerHTML=`<img src="/static/icons/icon-192.png?v=41" alt=""><div><b>ریتم روی گوشی</b><span>با یه لمس باز می‌شه و خبرت می‌کنه</span></div><button data-p="go">نصب</button><button data-p="x" aria-label="بستن">×</button>`;
document.body.prepend(el);
el.querySelector('[data-p="x"]').onclick=()=>{try{localStorage.setItem(K,"1")}catch(_){}el.remove();el=null};
el.querySelector('[data-p="go"]').onclick=async()=>{if(!ev){toast("از دکمه Share گزینه «Add to Home Screen» رو بزنین");return};
try{ev.prompt();const c=await ev.userChoice;if(c&&c.outcome==="accepted")hide();else ev=null}catch(_){ev=null}};};
addEventListener("beforeinstallprompt",e=>{e.preventDefault();ev=e;show()});
addEventListener("appinstalled",hide);
if(/iPhone|iPad|iPod/.test(navigator.userAgent))show();})();
/* theme: روشن/تیره/خودکار, per device — everyone gets their own. Auto = no attribute:
   the prefers-color-scheme queries decide, live. A forced theme rides data-theme, and the
   theme-color metas follow so the browser chrome matches too. */
function getTheme(){try{return localStorage.getItem("ritm.theme")||"auto"}catch(e){return "auto"}}
function themeDark(){const t=getTheme();return t==="dark"||(t==="auto"&&matchMedia("(prefers-color-scheme: dark)").matches)}
function applyTheme(){const t=getTheme(),ds=document.documentElement&&document.documentElement.dataset;
  if(ds){if(t==="auto")delete ds.theme;else ds.theme=t}
  const dark=themeDark();
  document.querySelectorAll('meta[name="theme-color"]').forEach(m=>{
    const want=m.getAttribute("content")==="#000000"?"dark":"light";
    m.setAttribute("media",t==="auto"?`(prefers-color-scheme: ${want})`:(want===(dark?"dark":"light")?"all":"not all"))});
  return dark}
function setTheme(t){if(!["auto","light","dark"].includes(t))return;try{localStorage.setItem("ritm.theme",t)}catch(e){}applyTheme()}
applyTheme();
try{matchMedia("(prefers-color-scheme: dark)").addEventListener("change",()=>{if(getTheme()==="auto")applyTheme()})}catch(e){}
/* ICONS: the one line set every page shares (24 grid, 2 stroke, round caps).
   Unslop pass: emoji used as icons became these — one size per density (14 meta,
   18 controls, 22 tiles), always the color of their text. Credit for the method:
   unslop by Damir Sokolovsky (@heydamir), CC BY 4.0. flip=true mirrors a directional
   icon (send, undo) for RTL; chevrons are picked per-use instead (chevL/chevR). */
const ICONS={
check:'<path d="M5 12.5l4.5 4.5L19 7.5"/>',
x:'<path d="M6 6l12 12M18 6L6 18"/>',
plus:'<path d="M12 5v14M5 12h14"/>',
search:'<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
bell:'<path d="M6 9a6 6 0 1 1 12 0c0 5 2 6 2 6H4s2-1 2-6"/><path d="M10 20a2 2 0 0 0 4 0"/>',
calendar:'<rect x="3.5" y="5" width="17" height="16" rx="2"/><path d="M8 3v4M16 3v4M3.5 10h17"/>',
clock:'<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>',
chat:'<path d="M4 6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H9l-5 4V6z"/>',
mic:'<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
phone:'<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z"/>',
video:'<rect x="2.5" y="6" width="13" height="12" rx="2"/><path d="M15.5 10.5l6-3.5v10l-6-3.5"/>',
clapper:'<rect x="3" y="9" width="18" height="11" rx="2"/><path d="M3.5 9L5 4l16 2.5L20 9M8.5 4.7L7.7 8M13 5.3l-.8 3.2M17.5 6l-.8 3"/>',
file:'<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
fileText:'<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/>',
chart:'<path d="M5 20v-7M12 20V5M19 20v-11M3 20h18"/>',
users:'<circle cx="9" cy="8" r="3.5"/><path d="M3.5 20a5.5 5.5 0 0 1 11 0M16 4.7a3.5 3.5 0 0 1 0 6.6M17.5 14.4A5.5 5.5 0 0 1 21 20"/>',
user:'<circle cx="12" cy="8" r="4"/><path d="M4.5 20a7.5 7.5 0 0 1 15 0"/>',
eye:'<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
lock:'<rect x="4.5" y="10.5" width="15" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
key:'<circle cx="8" cy="15" r="4"/><path d="M11 12l8-8M17 5l2.5 2.5M14.5 7.5L17 10"/>',
shield:'<path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z"/>',
trash:'<path d="M4 7h16M9 7V5h6v2M6.5 7l1 13h9l1-13M10 11v6M14 11v6"/>',
pencil:'<path d="M4 20l1-4L16.5 4.5a2.1 2.1 0 0 1 3 3L8 19z"/><path d="M14.5 6.5l3 3"/>',
pin:'<path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.3"/>',
link:'<path d="M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1.5 1.5M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1.5-1.5"/>',
upload:'<path d="M12 16V4M7 9l5-5 5 5M4 20h16"/>',
download:'<path d="M12 4v12M7 11l5 5 5-5M4 20h16"/>',
refresh:'<path d="M21 12a9 9 0 1 1-2.6-6.4M21 3v6h-6"/>',
undo:'<path d="M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-4"/>',
archive:'<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v11h14V9M10 13h4"/>',
moon:'<path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z"/>',
sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M19.1 4.9l-1.8 1.8M6.7 17.3l-1.8 1.8"/>',
cloud:'<path d="M7 18a4.5 4.5 0 0 1-.5-9A6 6 0 0 1 18 10.5 3.8 3.8 0 0 1 17.5 18z"/>',
cloudOff:'<path d="M7 18a4.5 4.5 0 0 1-.5-9A6 6 0 0 1 18 10.5 3.8 3.8 0 0 1 17.5 18zM4 4l16 16"/>',
warn:'<path d="M12 4L2.5 20h19z"/><path d="M12 10v4M12 17.5v.5"/>',
star4:'<path d="M12 3l1.8 7.2L21 12l-7.2 1.8L12 21l-1.8-7.2L3 12l7.2-1.8z"/>',
send:'<path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/>',
external:'<path d="M18 13v7H4V6h7M14 4h6v6M20 4L11 13"/>',
chevL:'<path d="M14.5 6L8.5 12l6 6"/>',
chevR:'<path d="M9.5 6l6 6-6 6"/>',
logout:'<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.5"/>',
sprout:'<path d="M12 21v-8"/><path d="M12 13c0-4 3-7 8-7 0 5-3 8-8 8zM12 13c0-4-3-7-8-7 0 5 3 8 8 8z"/>'};
const ic=(n,s=18,flip=false)=>`<svg class="icsvg" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${flip?' style="transform:scaleX(-1)"':""}>${ICONS[n]||""}</svg>`;
const bdi=s=>`<bdi>${esc(s)}</bdi>`;

/* Optional task clocks. The native input stays in the page (same id and HH:MM value);
   this small control only replaces its browser chrome. No timezone or default hour is
   inferred: an empty input stays empty until both hour and minute are chosen. */
function ritmTimeParts(value) {
  const raw = String(value ?? "").replace(/[۰-۹]/g, d => "۰۱۲۳۴۵۶۷۸۹".indexOf(d))
    .replace(/[٠-٩]/g, d => "٠١٢٣٤٥٦٧٨٩".indexOf(d));
  const m = raw.match(/^(\d{1,2}):(\d{2})$/);
  if (!m) return null;
  const hour = +m[1], minute = +m[2];
  if (hour > 23 || minute > 59) return null;
  return {hour, minute, value: `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`};
}
function taskClockBadge(value, extraClass = "") {
  const t = ritmTimeParts(value);
  if (!t) return "";
  const label = `ساعت ${fa(t.value)}`;
  return `<span class="task-clock${extraClass ? " " + esc(extraClass) : ""}" title="${esc(label)}" aria-label="${esc(label)}">${ic("clock",14)}<bdi dir="ltr">${esc(fa(t.value))}</bdi></span>`;
}

let activeTimePicker = null;
function timePickerUnbind(state) {
  if (typeof document !== "undefined") {
    if (state.onDocClick) document.removeEventListener("click", state.onDocClick);
    if (state.onDocKey) document.removeEventListener("keydown", state.onDocKey);
  }
  if (state.onResize && typeof removeEventListener === "function") removeEventListener("resize", state.onResize);
}
function timePickerBind(state) {
  state.onDocClick = ev => {
    if (activeTimePicker !== state) return;
    const t = ev.target;
    if (t.closest && (t.closest(".time-popover") || t.closest("[data-time-trigger]"))) return;
    timePickerClose(false);
  };
  state.onDocKey = ev => {
    if (activeTimePicker !== state || ev.key !== "Escape") return;
    ev.preventDefault(); ev.stopImmediatePropagation(); timePickerClose(true);
  };
  state.onResize = () => { if (activeTimePicker === state) timePickerPosition(state); };
  document.addEventListener("click", state.onDocClick);
  document.addEventListener("keydown", state.onDocKey);
  if (typeof addEventListener === "function") addEventListener("resize", state.onResize);
}
function timePickerClose(restoreFocus) {
  const state = activeTimePicker;
  if (!state) return;
  timePickerUnbind(state);
  activeTimePicker = null;
  if (state.pop && state.pop.parentNode) state.pop.parentNode.removeChild(state.pop);
  if (state.trigger) {
    state.trigger.setAttribute("aria-expanded", "false");
    if (restoreFocus && state.trigger.isConnected) {
      try { state.trigger.focus({preventScroll:true}); } catch (_) { state.trigger.focus(); }
    }
  }
  if (typeof document !== "undefined" && document.body) document.body.classList.remove("time-picker-open");
}
function timePickerTriggerPaint(state) {
  if (!state.trigger) return;
  const current = ritmTimeParts(state.input.value);
  const out = state.trigger.querySelector("[data-time-trigger-value]");
  if (out) out.textContent = current ? fa(current.value) : "انتخاب ساعت";
  state.trigger.classList.toggle("has-value", !!current);
}
function timePickerPaint(state) {
  timePickerTriggerPaint(state);
  if (!state.pop) return;
  const complete = state.hour !== null && state.minute !== null;
  const value = complete ? `${String(state.hour).padStart(2, "0")}:${String(state.minute).padStart(2, "0")}` : "--:--";
  const out = state.pop.querySelector("[data-time-value]");
  if (out) out.textContent = fa(value);
  state.pop.querySelectorAll("[data-time-hour]").forEach(b => {
    const on = +b.dataset.timeHour === state.hour;
    b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on));
  });
  state.pop.querySelectorAll("[data-time-minute]").forEach(b => {
    const on = +b.dataset.timeMinute === state.minute;
    b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on));
  });
  const done = state.pop.querySelector("[data-time-done]");
  if (done) done.disabled = !complete;
  const hint = state.pop.querySelector("[data-time-hint]");
  if (hint) hint.textContent = complete ? "ساعت و دقیقه انتخاب شدند" : "ساعت و دقیقه را انتخاب کنین";
}
function timePickerCommit(state) {
  if (state.hour === null || state.minute === null) { timePickerPaint(state); return; }
  const value = `${String(state.hour).padStart(2, "0")}:${String(state.minute).padStart(2, "0")}`;
  if (state.input.value !== value) {
    state.input.value = value;
    try {
      state.input.dispatchEvent(new Event("input", {bubbles:true}));
      state.input.dispatchEvent(new Event("change", {bubbles:true}));
    } catch (_) {}
  }
  timePickerPaint(state);
}
function timePickerPosition(state) {
  if (!state.pop || !state.trigger || !state.pop.isConnected) return;
  const wide = typeof matchMedia === "function" && matchMedia("(min-width:700px)").matches;
  if (!wide) {
    state.pop.style.removeProperty("left"); state.pop.style.removeProperty("top");
    return;
  }
  const r = state.trigger.getBoundingClientRect(), w = state.pop.offsetWidth || 340, h = state.pop.offsetHeight || 380;
  const left = Math.max(8, Math.min(r.left, innerWidth - w - 8));
  let top = r.bottom + 8;
  if (top + h > innerHeight - 8) top = Math.max(8, r.top - h - 8);
  state.pop.style.left = `${left}px`; state.pop.style.top = `${top}px`;
}
function timePickerOpen(input) {
  if (activeTimePicker) timePickerClose(false);
  const trigger = input.parentNode && input.parentNode.querySelector("[data-time-trigger]");
  if (!trigger || !document.body) return;
  const current = ritmTimeParts(input.value);
  const state = {input, trigger, pop:null, hour:current ? current.hour : null, minute:current ? current.minute : null};
  activeTimePicker = state;
  timePickerBind(state);
  const pop = document.createElement("div");
  pop.className = "time-popover";
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", "انتخاب ساعت");
  const choices = (n, kind) => Array.from({length:n}, (_, i) => {
    const value = String(i).padStart(2, "0");
    return `<button type="button" class="time-choice" data-time-${kind}="${i}" aria-pressed="false" aria-label="${kind === "hour" ? "ساعت" : "دقیقه"} ${fa(value)}">${fa(value)}</button>`;
  }).join("");
  pop.innerHTML = `<div class="time-pop-head"><div><small>ساعت کار</small><strong data-time-value dir="ltr">--:--</strong></div><span class="time-pop-icon">${ic("clock",22)}</span></div>
    <div class="time-pop-hint" data-time-hint>ساعت و دقیقه را انتخاب کنین</div>
    <div class="time-pop-grid"><section><h3>ساعت</h3><div class="time-choices time-hours">${choices(24, "hour")}</div></section>
      <section><h3>دقیقه</h3><div class="time-choices time-minutes">${choices(60, "minute")}</div></section></div>
    <div class="time-pop-foot"><button type="button" class="time-clear" data-time-clear>حذف ساعت</button><button type="button" class="time-done" data-time-done>تأیید</button></div>`;
  document.body.appendChild(pop);
  state.pop = pop;
  trigger.setAttribute("aria-expanded", "true");
  document.body.classList.add("time-picker-open");
  pop.addEventListener("click", ev => {
    ev.stopPropagation();
    const b = ev.target.closest && ev.target.closest("button");
    if (!b || !pop.contains(b)) return;
    if (b.matches("[data-time-hour]")) { state.hour = +b.dataset.timeHour; timePickerCommit(state); }
    else if (b.matches("[data-time-minute]")) { state.minute = +b.dataset.timeMinute; timePickerCommit(state); }
    else if (b.matches("[data-time-clear]")) {
      state.hour = null; state.minute = null; state.input.value = "";
      try { state.input.dispatchEvent(new Event("input", {bubbles:true})); state.input.dispatchEvent(new Event("change", {bubbles:true})); } catch (_) {}
      timePickerClose(true);
    } else if (b.matches("[data-time-done]")) timePickerClose(true);
  });
  pop.addEventListener("keydown", ev => {
    if (ev.key !== "Escape") return;
    ev.preventDefault(); ev.stopImmediatePropagation(); timePickerClose(true);
  });
  timePickerPaint(state);
  timePickerPosition(state);
  setTimeout(() => {
    if (activeTimePicker !== state || !pop.isConnected) return;
    const selected = pop.querySelector(".time-choice.on") || pop.querySelector(".time-choice");
    if (selected) { try { selected.focus({preventScroll:true}); } catch (_) { selected.focus(); } }
  }, 0);
}
function enhanceTimeInputs(root) {
  if (typeof document === "undefined") return;
  const scope = root || document, selector = 'input[type="time"][data-time-picker]';
  const inputs = [];
  if (scope.matches && scope.matches(selector)) inputs.push(scope);
  if (scope.querySelectorAll) inputs.push(...scope.querySelectorAll(selector));
  inputs.forEach(input => {
    if (input.getAttribute("data-time-enhanced") === "1" || !input.parentNode) return;
    input.setAttribute("data-time-enhanced", "1");
    const control = document.createElement("div");
    control.className = "time-control";
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "time-trigger";
    trigger.setAttribute("data-time-trigger", "");
    trigger.setAttribute("aria-haspopup", "dialog");
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-label", input.getAttribute("aria-label") || "انتخاب ساعت");
    trigger.innerHTML = `${ic("clock",18)}<span data-time-trigger-value>انتخاب ساعت</span><span class="time-trigger-hint">تغییر</span>`;
    input.parentNode.insertBefore(control, input);
    control.appendChild(input); control.appendChild(trigger);
    input.hidden = true; input.setAttribute("tabindex", "-1"); input.setAttribute("aria-hidden", "true");
    trigger.addEventListener("click", ev => { ev.preventDefault(); ev.stopPropagation(); timePickerOpen(input); });
    trigger.addEventListener("keydown", ev => {
      if (ev.key === "ArrowDown") { ev.preventDefault(); timePickerOpen(input); }
    });
    timePickerTriggerPaint({input, trigger});
  });
}
