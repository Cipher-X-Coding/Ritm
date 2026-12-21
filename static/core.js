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
