/* ریتم — «پیام‌ها»: گفتگوی تیم، مثل تلگرام، داخل خود ریتم.
   RitmChat.init({base, mgr, sw, swScope, onUnread(n), arm(), disarm()})
   RitmChat.open(cid?) · .close() · .back() → still open? · .isOpen()
   Needs voice.js (RitmVoice.player) on the page. Talks only to Ritm itself. */
(function () {
  "use strict";
  const FA = s => String(s).replace(/\d/g, d => "۰۱۲۳۴۵۶۷۸۹"[d]);
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const linkify = s => esc(s).replace(/\bhttps?:\/\/[^\s<]+[^\s<.,:;!?،؛)\]}"'»]/g, u => `<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`)
    .replace(/(^|[\s(«])@([\p{L}\p{N}_\u200c]{2,30})/gu, '$1<span class="rc-at">@$2</span>');
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const $ = (s, r) => (r || document).querySelector(s);
  const FINE = () => matchMedia("(pointer:fine)").matches;
  const WIDE = () => matchMedia("(min-width:900px)").matches;
  const PAL = ["#e17076", "#7bc862", "#e5ca77", "#65aadd", "#a695e7", "#ee7aae", "#6ec9cb", "#faa774"];
  const hue = id => { let h = 0; for (const c of String(id)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return PAL[h % PAL.length]; };
  const ini = n => { const p = String(n || "؟").trim().split(/\s+/); return (p[0] || "؟").charAt(0) + (p[1] ? "\u200c" + p[1].charAt(0) : ""); };
  const pd = s => new Date(String(s).slice(0, 23));
  const hm = s => FA(String(s).slice(11, 16));
  const dayKey = s => String(s).slice(0, 10);
  const todayKey = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
  const shiftKey = k => { const d = new Date(k + "T12:00"); d.setDate(d.getDate() - 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
  let FMT_D, FMT_W, FMT_S;
  try {
    FMT_D = new Intl.DateTimeFormat("fa-IR-u-ca-persian", {weekday: "long", day: "numeric", month: "long"});
    FMT_W = new Intl.DateTimeFormat("fa-IR-u-ca-persian", {weekday: "short"});
    FMT_S = new Intl.DateTimeFormat("fa-IR-u-ca-persian", {day: "numeric", month: "short"});
  } catch (_) { FMT_D = FMT_W = FMT_S = {format: d => FA(d.toISOString().slice(0, 10))}; }
  function dayLabel(k) {
    if (k === todayKey()) return "امروز";
    if (k === shiftKey(todayKey())) return "دیروز";
    return FMT_D.format(new Date(k + "T12:00"));
  }
  function listTime(s) {
    if (!s) return "";
    const k = dayKey(s);
    if (k === todayKey()) return hm(s);
    const days = (Date.now() - pd(s).getTime()) / 864e5;
    return days < 6 ? FMT_W.format(pd(s)) : FMT_S.format(pd(s));
  }

  const I = {
    back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5l7 7-7 7"/></svg>',
    x: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>',
    pen: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M14 6l4 4"/></svg>',
    send: '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M3.4 20.4l17.4-7.5c.8-.4.8-1.5 0-1.8L3.4 3.6c-.7-.3-1.4.3-1.2 1l1.6 6.2 9 1.2-9 1.2-1.6 6.2c-.2.7.5 1.3 1.2 1z"/></svg>',
    mic: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>',
    trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
    reply: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 9V5l-7 7 7 7v-4.1c5 0 8.5 1.6 11 5.1-1-5-4-10-11-11z"/></svg>',
    copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a1 1 0 0 1 1-1h9"/></svg>',
    group: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="8" r="3.2"/><path d="M3 20c.6-3.4 3-5.2 6-5.2s5.4 1.8 6 5.2"/><path d="M16 4.8a3 3 0 0 1 0 6M18 14.6c1.7.6 2.8 2.3 3 5.4"/></svg>',
    search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>',
    down: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>',
    t1: '<svg class="tk" viewBox="0 0 16 11"><path d="M1.5 6l3.2 3.2L11 2.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    t2: '<svg class="tk" viewBox="0 0 20 11"><path d="M1.5 6l3.2 3.2L11 2.6M8 8.6l.8.6L15.2 2.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    clock: '<svg class="tk" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M8 4.5V8l2.2 1.6" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
    bang: '<svg class="tk" viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="#e5342b"/><path d="M8 4v5M8 11.4v.2" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/></svg>',
    bell: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/></svg>',
    mute: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8a6 6 0 0 1 9.6-4.8M18 9.5c.3 5.6 3 6.5 3 6.5H8"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0M3 3l18 18"/></svg>',
    pin: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4h6l-1 6 3 3v2H7v-2l3-3z"/><path d="M12 15v6"/></svg>',
    unpin: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4h6l-1 6 3 3v2H7v-2l3-3z"/><path d="M12 15v6M3 3l18 18"/></svg>',
    fwd: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 9V5l7 7-7 7v-4.1c-5 0-8.5 1.6-11 5.1 1-5 4-10 11-11z"/></svg>',
    eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
    up: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M6 15l6-6 6 6"/></svg>',
    play: '<svg viewBox="0 0 16 16"><path fill="currentColor" d="M4 2.5v11l9-5.5z"/></svg>',
    pause: '<svg viewBox="0 0 16 16"><path fill="currentColor" d="M3.5 2h3v12h-3zM9.5 2h3v12h-3z"/></svg>',
    lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
  };

  const STYLE = `
.rc{position:fixed;inset:0;z-index:50;display:none;font-family:var(--font);color:var(--ink);--rc-h:100dvh;--rc-top:0px;
  --rc-bg:#e7ebf0;--rc-in:#fff;--rc-out:#e3f7d4;--rc-meta:#8a96a3;--rc-outmeta:#5aa65a;--rc-tick:#4fae4e;--rc-acc:var(--accent);--rc-head:color-mix(in srgb,var(--surface) 86%,transparent);
  --rc-sel:color-mix(in srgb,var(--accent) 10%,transparent)}
@media (prefers-color-scheme:dark){.rc{--rc-bg:#0e1621;--rc-in:#182533;--rc-out:#2b5278;--rc-meta:#6d7f8f;--rc-outmeta:#7da8d3;--rc-tick:#6ab3f3;--rc-head:color-mix(in srgb,#17212b 90%,transparent)}}
.rc.on{display:block}
.rc *{box-sizing:border-box}
:where(.rc) button{font:inherit;color:inherit;cursor:pointer;border:0;background:none;padding:0}
.rc-wrap{position:absolute;left:0;right:0;top:var(--rc-top);height:var(--rc-h);display:flex;background:var(--surface);overflow:hidden}
.rc.anim .rc-wrap{animation:rcIn .28s cubic-bezier(.2,.9,.2,1)}
@keyframes rcIn{from{transform:translateY(24px);opacity:0}to{transform:none;opacity:1}}
.rc-pane{position:relative;display:flex;flex-direction:column;min-width:0;height:100%}
.rc-list{flex:1 1 0;background:var(--surface)}
.rc-conv{flex:1 1 0;display:none;background:var(--rc-bg)}
.rc[data-v=conv] .rc-list,.rc[data-v=info] .rc-list{display:none}
.rc[data-v=conv] .rc-conv,.rc[data-v=info] .rc-conv{display:flex}
@media (min-width:900px){
  .rc{background:rgba(0,0,0,.35)}
  .rc-wrap{left:50%;right:auto;top:calc(var(--rc-top) + 3vh);height:calc(var(--rc-h) - 6vh);width:min(1180px,94vw);transform:translateX(-50%);border-radius:18px;box-shadow:0 30px 80px rgba(0,0,0,.3)}
  .rc.anim .rc-wrap{animation:none}
  .rc-list{flex:0 0 360px;display:flex!important;border-inline-end:1px solid var(--line)}
  .rc-hd{padding-top:0!important;min-height:56px!important}
  .rc-conv{display:flex!important}
  .rc-list{order:0}.rc-conv{order:1}
}
.rc-hd{flex:none;display:flex;align-items:center;gap:6px;min-height:calc(56px + env(safe-area-inset-top,0px));padding:env(safe-area-inset-top,0px) 8px 0;background:var(--rc-head);
  backdrop-filter:saturate(180%) blur(18px);-webkit-backdrop-filter:saturate(180%) blur(18px);border-bottom:1px solid var(--line-2);position:relative;z-index:3}
.rc-hb{flex:none;width:44px;height:44px;border-radius:50%;display:grid;place-items:center;color:var(--ink-2)}
.rc-hb:hover{background:var(--line-2)}
.rc-hb svg{width:22px;height:22px}
.rc-ht{flex:1;min-width:0;font-weight:750;font-size:18px;padding:0 6px}
.rc-seg{display:flex;gap:2px;margin:8px 12px 2px;padding:3px;border-radius:11px;background:var(--line-2)}
.rc-seg button{flex:1;height:32px;border-radius:9px;font-size:13.5px;color:var(--muted);font-weight:600}
.rc-seg button.on{background:var(--surface);color:var(--ink);box-shadow:0 1px 3px rgba(0,0,0,.08)}
.rc-sr{flex:none;margin:8px 12px 6px;position:relative}
.rc-sr input{width:100%;height:38px;border-radius:12px;border:0;background:var(--line-2);padding:0 38px 0 12px;font:inherit;font-size:15px;color:var(--ink);outline:none}
.rc-sr svg{position:absolute;right:11px;top:10px;width:18px;height:18px;color:var(--muted)}
.rc-sc{flex:1;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}
.rc-row{display:flex;align-items:center;gap:12px;width:100%;padding:8px 12px;text-align:right;min-height:72px;position:relative}
.rc-row:hover{background:var(--line-2)}
.rc-row.sel{background:var(--rc-sel)}
.rc-row+.rc-row::before{content:"";position:absolute;top:0;left:12px;right:76px;border-top:1px solid var(--line-2)}
.rc-av{flex:none;width:52px;height:52px;border-radius:50%;display:grid;place-items:center;color:#fff;font-weight:700;font-size:18px;position:relative;letter-spacing:-.5px}
.rc-av svg{width:26px;height:26px}
.rc-av.s{width:40px;height:40px;font-size:15px}.rc-av.s svg{width:20px;height:20px}
.rc-av.xs{width:32px;height:32px;font-size:13px}
.rc-av img{position:absolute;inset:0;width:100%;height:100%;border-radius:50%;object-fit:cover;background:var(--surface)}
.rc-me{flex:none;width:44px;height:44px;border-radius:50%;display:grid;place-items:center}
.rc-me .rc-av.xs{width:34px;height:34px}
.rc-prof{display:flex;flex-direction:column;align-items:center;text-align:center;gap:4px;padding:4px 0 14px}
/* photo editor (round 39) — like Telegram: drag, pinch / wheel / slider to zoom, rotate, mirror, light & colour */
.rc-pe{position:fixed;inset:0;z-index:80;background:#000;color:#fff;display:flex;flex-direction:column;touch-action:none;user-select:none;-webkit-user-select:none;animation:rcFade .18s ease-out}
@keyframes rcFade{from{opacity:0}to{opacity:1}}
.rc-pe-top{flex:none;display:flex;align-items:center;justify-content:space-between;gap:8px;padding:calc(10px + env(safe-area-inset-top,0px)) 12px 8px}
.rc-pe-top b{font-size:16px;font-weight:700}
.rc-pe button{font:inherit;color:inherit;background:none;border:0;cursor:pointer;-webkit-tap-highlight-color:transparent}
.rc-pe-top button{padding:8px 10px;border-radius:10px;font-size:15px;color:#9fd2ff}
.rc-pe-top button:disabled{opacity:.35;cursor:default}
.rc-pe-stage{flex:1;position:relative;min-height:0;overflow:hidden;cursor:grab;background:#000}
.rc-pe-stage.drag{cursor:grabbing}
.rc-pe-stage canvas{position:absolute;inset:0;width:100%;height:100%;display:block}
.rc-pe-ring{position:absolute;left:50%;top:50%;border-radius:50%;pointer-events:none;box-shadow:0 0 0 9999px rgba(0,0,0,.62),inset 0 0 0 1.5px rgba(255,255,255,.85)}
.rc-pe-grid{position:absolute;inset:0;border-radius:50%;overflow:hidden;opacity:0;transition:opacity .2s;
  background:linear-gradient(90deg,transparent calc(33.33% - .5px),rgba(255,255,255,.35) calc(33.33% - .5px),rgba(255,255,255,.35) calc(33.33% + .5px),transparent calc(33.33% + .5px),transparent calc(66.66% - .5px),rgba(255,255,255,.35) calc(66.66% - .5px),rgba(255,255,255,.35) calc(66.66% + .5px),transparent calc(66.66% + .5px)),
  linear-gradient(0deg,transparent calc(33.33% - .5px),rgba(255,255,255,.35) calc(33.33% - .5px),rgba(255,255,255,.35) calc(33.33% + .5px),transparent calc(33.33% + .5px),transparent calc(66.66% - .5px),rgba(255,255,255,.35) calc(66.66% - .5px),rgba(255,255,255,.35) calc(66.66% + .5px),transparent calc(66.66% + .5px))}
.rc-pe-stage.drag .rc-pe-grid{opacity:1}
.rc-pe-tools{flex:none;padding:10px 16px calc(12px + env(safe-area-inset-bottom,0px));background:#111;display:grid;gap:12px}
.rc-pe-tabs{display:flex;justify-content:center;gap:6px}
.rc-pe-tabs button{padding:7px 16px;border-radius:999px;font-size:14px;color:rgba(255,255,255,.7)}
.rc-pe-tabs button.on{background:rgba(255,255,255,.14);color:#fff;font-weight:700}
.rc-pe-pane{display:grid;gap:10px;max-width:460px;width:100%;margin:0 auto}
.rc-pe-pane[hidden]{display:none}
.rc-pe-row{display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:10px}
.rc-pe-row>span{font-size:13px;color:rgba(255,255,255,.75);min-width:64px}
.rc-pe-row>em{font-style:normal;font-size:12.5px;color:rgba(255,255,255,.6);min-width:30px;text-align:center;font-variant-numeric:tabular-nums}
.rc-pe input[type=range]{-webkit-appearance:none;appearance:none;width:100%;height:28px;background:transparent;direction:ltr;margin:0}
.rc-pe input[type=range]::-webkit-slider-runnable-track{height:3px;border-radius:2px;background:rgba(255,255,255,.28)}
.rc-pe input[type=range]::-moz-range-track{height:3px;border-radius:2px;background:rgba(255,255,255,.28)}
.rc-pe input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:20px;height:20px;border-radius:50%;background:#fff;margin-top:-8.5px;box-shadow:0 1px 4px rgba(0,0,0,.5)}
.rc-pe input[type=range]::-moz-range-thumb{width:20px;height:20px;border:0;border-radius:50%;background:#fff}
.rc-pe-ic{width:40px;height:40px;border-radius:50%;display:grid;place-items:center;flex:none}
.rc-pe-ic:hover,.rc-pe-ic:focus-visible{background:rgba(255,255,255,.1)}
.rc-pe-ic svg{width:22px;height:22px;stroke:#fff;stroke-width:2;fill:none;stroke-linecap:round;stroke-linejoin:round}
.rc-pe-acts{display:flex;justify-content:center;gap:18px}
.rc-pe-acts button{display:flex;flex-direction:column;align-items:center;gap:3px;font-size:12px;color:rgba(255,255,255,.8);padding:2px 6px}
.rc-pe-bot{display:flex;justify-content:center}
.rc-pe-ok{min-width:min(320px,100%);padding:13px 20px!important;border-radius:14px;background:var(--rc-acc,#2aabee)!important;color:#fff;font-size:16px!important;font-weight:700}
.rc-pe-ok:disabled{opacity:.6}
.rc-prof .rc-av{width:96px;height:96px;font-size:34px;margin-bottom:8px}
.rc-prof b{margin:0;font-size:17px;overflow-wrap:anywhere}
.rc-prof small{color:var(--ink-2);font-size:13.5px;line-height:1.7}
.rc-prb{flex-wrap:wrap;justify-content:center!important}
.rc-av i{z-index:1;position:absolute;bottom:1px;left:1px;width:14px;height:14px;border-radius:50%;background:#4cd964;border:2.5px solid var(--surface)}
.rc-rb{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px}
.rc-r1,.rc-r2{display:flex;align-items:center;gap:6px;min-width:0}
.rc-r1 b{flex:1;min-width:0;font-weight:650;font-size:15.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rc-r1 time{flex:none;font-size:12.5px;color:var(--muted);display:flex;align-items:center;gap:3px}
.rc-r1 time .tk{width:16px;height:11px;color:var(--rc-tick)}
.rc-r2 span{flex:1;min-width:0;font-size:14px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rc-r2 span em{font-style:normal;color:var(--ink-2)}
.rc-r2 span.ty{color:var(--rc-acc)}
.rc-ub{flex:none;min-width:22px;height:22px;border-radius:11px;background:var(--rc-acc);color:#fff;font-size:12.5px;font-weight:700;display:grid;place-items:center;padding:0 6px}
.rc-empty{padding:48px 28px;text-align:center;color:var(--muted);font-size:14.5px;line-height:1.9}
.rc-empty b{display:block;color:var(--ink);font-size:17px;margin-bottom:4px}
.rc-fab{position:absolute;left:18px;bottom:calc(18px + env(safe-area-inset-bottom,0px));width:56px;height:56px;border-radius:50%;background:var(--rc-acc);color:#fff;
  display:grid;place-items:center;box-shadow:0 6px 18px color-mix(in srgb,var(--rc-acc) 40%,transparent);z-index:4}
.rc-fab svg{width:24px;height:24px}
.rc-push{display:flex;gap:10px;align-items:center;margin:8px 12px 4px;padding:10px 12px;border-radius:14px;background:var(--rc-sel);font-size:13.5px;line-height:1.7;color:var(--ink-2)}
.rc-push svg{flex:none;width:22px;height:22px;color:var(--rc-acc)}
.rc-push span{flex:1;min-width:0}
.rc-push .go{flex:none;height:34px;padding:0 14px;border-radius:999px;background:var(--rc-acc);color:#fff;font-weight:650;font-size:13.5px}
.rc-push .no{flex:none;width:30px;height:30px;border-radius:50%;display:grid;place-items:center;color:var(--muted)}.rc-push .no svg{width:14px;height:14px;color:inherit}
/* conversation */
.rc-ch{cursor:pointer;flex:1;min-width:0;display:flex;align-items:center;gap:10px;padding:4px 2px;border-radius:10px;text-align:right}
.rc-ch div{min-width:0;display:flex;flex-direction:column}
.rc-ch b{font-size:16px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.35}
.rc-ch small{font-size:12.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.35}
.rc-ch small.on,.rc-ch small.ty{color:var(--rc-acc)}
.rc-msgs{flex:1;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;padding:8px 10px 10px;display:flex;flex-direction:column}
.rc-msgs::before{content:"";flex:1}
.rc-in{width:100%;max-width:760px;margin:0 auto;display:flex;flex-direction:column}
.rc-day{align-self:center;margin:10px 0 6px;padding:3px 11px;border-radius:999px;background:color-mix(in srgb,#000 22%,transparent);color:#fff;font-size:12.5px;font-weight:600;position:sticky;top:4px;z-index:2}
@media (prefers-color-scheme:dark){.rc-day{background:color-mix(in srgb,#000 40%,transparent)}}
.rc-hint{align-self:center;margin:30px 20px;padding:14px 18px;border-radius:16px;background:color-mix(in srgb,#000 18%,transparent);color:#fff;font-size:14px;text-align:center;line-height:1.8}
.rc-more{align-self:center;margin:6px 0;padding:4px 12px;border-radius:999px;background:color-mix(in srgb,#000 14%,transparent);color:#fff;font-size:12.5px}
.rc-m{display:flex;align-items:flex-end;gap:6px;margin-top:2px;max-width:100%}
.rc-m.mf{margin-top:8px}
.rc-m.mo{flex-direction:row;justify-content:flex-start}
.rc-m.mi{flex-direction:row-reverse;justify-content:flex-start}
.rc-avs{flex:none;width:34px}
.rc-b{position:relative;max-width:min(78%,520px);min-width:64px;padding:6px 10px 6px;border-radius:16px;background:var(--rc-in);box-shadow:0 1px 1px rgba(0,0,0,.08);
  word-wrap:break-word;overflow-wrap:anywhere;font-size:15.5px;line-height:1.6;cursor:default;-webkit-user-select:text;user-select:text}
.rc-m.mo .rc-b{background:var(--rc-out)}
.rc-m.mi.ml .rc-b{border-bottom-left-radius:5px}
.rc-m.mo.ml .rc-b{border-bottom-right-radius:5px}
.rc-m.flash .rc-b{animation:rcFlash 1.2s}
@keyframes rcFlash{0%,40%{box-shadow:0 0 0 3px color-mix(in srgb,var(--rc-acc) 60%,transparent)}100%{box-shadow:0 1px 1px rgba(0,0,0,.08)}}
.rc-n{font-size:13.5px;font-weight:700;line-height:1.5;margin-bottom:1px}
.rc-t{white-space:pre-wrap}
.rc-t a{color:var(--rc-acc);text-decoration:none;word-break:normal;overflow-wrap:anywhere}
.rc-m.mo .rc-t a{color:color-mix(in srgb,var(--rc-acc) 80%,#000)}
@media (prefers-color-scheme:dark){.rc-m.mo .rc-t a{color:#9fd0ff}}
.rc-sp{display:inline-block;width:46px;height:1px}
.rc-m.mo .rc-sp{width:62px}
.rc-b.ed .rc-sp{width:104px}.rc-m.mo .rc-b.ed .rc-sp{width:120px}
.rc-meta{position:absolute;left:9px;bottom:4px;display:flex;align-items:center;gap:3px;font-size:11.5px;line-height:1;color:var(--rc-meta);direction:ltr;white-space:nowrap}
.rc-m.mo .rc-meta{color:var(--rc-outmeta)}
.rc-meta .tk{width:16px;height:11px}
.rc-meta .tk[viewBox="0 0 16 16"]{width:13px;height:13px}
.rc-m.mo .rc-meta.seen{color:var(--rc-tick)}
.rc-m.mo .rc-meta.seen>span{color:var(--rc-outmeta)}
.rc-q{display:block;width:100%;text-align:right;margin:2px 0 4px;padding:3px 9px;border-radius:6px;border-right:3px solid var(--rc-acc);background:color-mix(in srgb,var(--rc-acc) 9%,transparent);font-size:13.5px;line-height:1.55;cursor:pointer}
.rc-m.mo .rc-q{border-right-color:var(--rc-outmeta);background:color-mix(in srgb,var(--rc-outmeta) 14%,transparent)}
.rc-q b{display:block;font-size:13px;color:var(--rc-acc)}
.rc-m.mo .rc-q b{color:var(--rc-outmeta)}
.rc-q span{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--ink-2)}
.rc-b .vn{margin:3px 0 2px;padding:0;background:transparent;min-height:44px;width:230px;max-width:100%;color:var(--rc-acc)}
.rc-m.mo .rc-b .vn{color:var(--rc-tick)}
.rc-m.mo .rc-b .vn .vn-b{background:var(--rc-tick)}
.rc-b .vn .vn-b{width:42px;height:42px}
.rc-b.vo{min-width:250px}
.rc-b.vo .rc-meta{bottom:6px}
.rc-b.vo:not(.tx){padding-bottom:20px}
.rc-fail{color:#e5342b;font-size:12.5px;margin-top:2px;display:block;text-align:right}
.rc-down{position:absolute;left:14px;bottom:76px;width:44px;height:44px;border-radius:50%;background:var(--surface);color:var(--ink-2);box-shadow:0 2px 10px rgba(0,0,0,.18);display:none;place-items:center;z-index:4}
.rc-down.on{display:grid}.rc-down svg{width:22px;height:22px}
.rc-down i{position:absolute;top:-6px;left:50%;transform:translateX(-50%);min-width:20px;height:20px;border-radius:10px;background:var(--rc-acc);color:#fff;font-size:11.5px;font-style:normal;font-weight:700;display:grid;place-items:center;padding:0 5px}
.rc-down i:empty{display:none}
/* composer */
.rc-cp{flex:none;position:relative;background:var(--rc-head);border-top:1px solid var(--line-2);padding:6px 8px calc(6px + env(safe-area-inset-bottom,0px));
  backdrop-filter:saturate(180%) blur(18px);-webkit-backdrop-filter:saturate(180%) blur(18px)}
.rc-kb .rc-cp{padding-bottom:6px}
.rc-cpi{width:100%;max-width:760px;margin:0 auto}
.rc-ctx{display:flex;align-items:center;gap:10px;padding:4px 6px 6px}
.rc-ctx svg{flex:none;width:20px;height:20px;color:var(--rc-acc)}
.rc-ctx div{flex:1;min-width:0;border-right:2px solid var(--rc-acc);padding-right:8px;line-height:1.45}
.rc-ctx b{display:block;color:var(--rc-acc);font-size:13px}
.rc-ctx span{display:block;font-size:13.5px;color:var(--ink-2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rc-ctx button{flex:none;width:32px;height:32px;border-radius:50%;display:grid;place-items:center;color:var(--muted)}.rc-ctx button svg{width:16px;height:16px;color:inherit}
.rc-row2{display:flex;align-items:flex-end;gap:6px}
.rc-ta{flex:1;min-width:0;min-height:42px;max-height:150px;resize:none;border:0;outline:none;border-radius:21px;background:var(--surface);padding:9px 14px;font:inherit;font-size:16px;line-height:1.5;color:var(--ink);
  box-shadow:inset 0 0 0 1px var(--line)}
.rc-sb{flex:none;width:44px;height:44px;border-radius:50%;display:grid;place-items:center;color:var(--rc-acc);transition:transform .15s}
.rc-sb:active{transform:scale(.9)}
.rc-sb svg{width:26px;height:26px}
.rc-sb.send svg{transform:scaleX(-1)}
.rc-ro{text-align:center;color:var(--muted);font-size:13.5px;padding:10px}
.rc-rec{display:flex;align-items:center;gap:8px;min-height:44px}
.rc-rec .dot{flex:none;width:10px;height:10px;border-radius:50%;background:#e5342b;animation:rcBlink 1s infinite}
@keyframes rcBlink{50%{opacity:.25}}
.rc-rec .tm{flex:none;font-weight:700;font-variant-numeric:tabular-nums;min-width:44px}
.rc-rec .lv{flex:1;min-width:0;display:flex;align-items:center;gap:3px;height:30px;direction:ltr;color:#e5342b;overflow:hidden}
.rc-rec .lv i{flex:1;max-width:4px;min-width:2px;height:12%;border-radius:2px;background:currentColor}
.rc-rec .del{flex:none;width:44px;height:44px;border-radius:50%;display:grid;place-items:center;color:var(--muted)}.rc-rec .del svg{width:22px;height:22px}
.rc-rec .ok{flex:none;width:44px;height:44px;border-radius:50%;display:grid;place-items:center;background:var(--rc-acc);color:#fff}
.rc-rec .ok svg{width:22px;height:22px;transform:scaleX(-1)}
/* popup menu, dialogs, toasts */
.rc-scrim{position:absolute;inset:0;z-index:20;background:rgba(0,0,0,.18)}
.rc-menu{position:absolute;z-index:21;min-width:180px;max-width:240px;background:var(--surface);border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.25);padding:6px;animation:rcPop .16s ease-out}
@keyframes rcPop{from{transform:scale(.92);opacity:0}}
.rc-menu button{display:flex;align-items:center;gap:12px;width:100%;height:44px;padding:0 12px;border-radius:9px;font-size:15px;text-align:right}
.rc-menu button:hover{background:var(--line-2)}
.rc-menu button svg{width:20px;height:20px;color:var(--muted)}
.rc-menu button.red{color:#e5342b}.rc-menu button.red svg{color:#e5342b}
.rc-dlg{position:absolute;z-index:21;left:50%;top:50%;transform:translate(-50%,-50%);width:min(340px,88vw);background:var(--surface);border-radius:18px;padding:20px 18px 12px;box-shadow:0 20px 60px rgba(0,0,0,.3)}
.rc-dlg b{display:block;font-size:17px;margin-bottom:6px}
.rc-dlg p{margin:0 0 14px;color:var(--ink-2);font-size:14.5px;line-height:1.8}
.rc-dlg .bt{display:flex;gap:8px;justify-content:flex-start}
.rc-dlg .bt button{height:40px;padding:0 16px;border-radius:999px;font-weight:650;font-size:14.5px;color:var(--rc-acc)}
.rc-dlg .bt button.red{color:#e5342b}
.rc-toast{position:absolute;left:50%;bottom:calc(84px + env(safe-area-inset-bottom,0px));transform:translate(-50%,20px);opacity:0;z-index:30;background:var(--ink);color:var(--bg);padding:10px 16px;border-radius:14px;font-size:14px;
  transition:.25s;pointer-events:none;max-width:88%;text-align:center;line-height:1.7}
.rc-toast.on{opacity:1;transform:translate(-50%,0)}
/* info / new / group */
.rc-info .rc-hd{padding-top:env(safe-area-inset-top,0px)}
.rc-info{position:absolute;inset:0;z-index:5;background:var(--surface);display:flex;flex-direction:column}
.rc-ih{display:flex;flex-direction:column;align-items:center;gap:6px;padding:20px 16px 14px;border-bottom:8px solid var(--line-2)}
.rc-ih .rc-av{width:84px;height:84px;font-size:30px}.rc-ih .rc-av svg{width:40px;height:40px}
.rc-ih b{font-size:19px}.rc-ih small{color:var(--muted);font-size:13.5px}
.rc-lbl{padding:12px 16px 4px;color:var(--rc-acc);font-size:13.5px;font-weight:700}
.rc-pr{display:flex;align-items:center;gap:12px;width:100%;padding:8px 16px;text-align:right;min-height:58px}
.rc-pr:hover{background:var(--line-2)}
.rc-pr div{flex:1;min-width:0;display:flex;flex-direction:column;line-height:1.45}
.rc-pr b{font-weight:600;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rc-pr small{color:var(--muted);font-size:13px}.rc-pr small.on{color:var(--rc-acc)}
.rc-pr .ck{flex:none;width:24px;height:24px;border-radius:50%;box-shadow:inset 0 0 0 2px var(--line);display:grid;place-items:center;color:#fff}
.rc-pr.on .ck{background:var(--rc-acc);box-shadow:none}
.rc-pr .ck svg{width:14px;height:14px;display:none}.rc-pr.on .ck svg{display:block}
.rc-pr.act b{color:var(--rc-acc)}
.rc-pr.act .rc-av{background:var(--rc-sel)!important;color:var(--rc-acc)}
.rc-fld{margin:14px 16px 4px}
.rc-fld input{width:100%;height:46px;border-radius:12px;border:0;background:var(--line-2);padding:0 14px;font:inherit;font-size:16px;color:var(--ink);outline:none}
.rc-btn{display:block;margin:16px;height:48px;border-radius:14px;background:var(--rc-acc);color:#fff!important;font-weight:700;font-size:16px;width:calc(100% - 32px)}
.rc-btn[disabled]{opacity:.45}
.rc-btn.ghost{background:transparent;color:#e5342b!important;margin-top:0}
.rc-blank{flex:1;display:grid;place-items:center;color:var(--muted)}
.rc-blank span{padding:6px 14px;border-radius:999px;background:color-mix(in srgb,#000 14%,transparent);color:#fff;font-size:14px}
/* round 30 — the polish */
.rc-conv.slide{animation:rcSlide .27s cubic-bezier(.2,.9,.2,1)}
@keyframes rcSlide{from{transform:translateX(-26%);opacity:.35}to{transform:none;opacity:1}}
.rc-list.slide{animation:rcSlideB .24s cubic-bezier(.2,.9,.2,1)}
@keyframes rcSlideB{from{transform:translateX(14%);opacity:.55}to{transform:none;opacity:1}}
@media (min-width:900px){.rc-conv.slide,.rc-list.slide{animation:none}}
.rc-m.rc-new .rc-b{animation:rcNew .24s cubic-bezier(.2,.9,.3,1.2)}
@keyframes rcNew{from{transform:translateY(12px) scale(.94);opacity:0}}
.rc-b.rc-swg{transition:none}
.rc-b.rc-swb{transition:transform .2s ease-out}
.rc-m.mo,.rc-m.mo:active{padding:0;border:0;border-radius:0;cursor:auto;align-items:flex-end;gap:6px;transform:none;transition:none}
.rc-swr{position:absolute;right:calc(100% + 12px);top:50%;width:32px;height:32px;margin-top:-16px;border-radius:50%;background:color-mix(in srgb,#000 22%,transparent);color:#fff;display:grid;place-items:center;opacity:0;transition:transform .15s}
.rc-swr svg{width:18px;height:18px}.rc-swr.go{transform:scale(1.15)}
.rc-unr{align-self:stretch;margin:10px -10px 6px;padding:5px;text-align:center;background:color-mix(in srgb,var(--surface) 75%,transparent);color:var(--rc-acc);font-size:13px;font-weight:650}
.rc-rxs{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin:5px 0 1px}
.rc-rx{height:26px;padding:0 8px;border-radius:13px;background:color-mix(in srgb,var(--rc-acc) 12%,transparent);font-size:13.5px;display:inline-flex;align-items:center;gap:4px;color:var(--rc-acc)!important;font-weight:650;transition:transform .12s}
.rc-rx:active{transform:scale(.9)}
.rc-rx.me{background:var(--rc-acc);color:#fff!important}
.rc-m.mo .rc-rx{background:color-mix(in srgb,var(--rc-outmeta) 18%,transparent);color:var(--rc-outmeta)!important}
.rc-m.mo .rc-rx.me{background:var(--rc-outmeta);color:#fff!important}
.rc-rx.pop{animation:rcRx .35s cubic-bezier(.2,.9,.3,1.4)}
@keyframes rcRx{from{transform:scale(.3)}}
.rc-menu.wide{max-width:calc(100% - 16px)}
.rc-rbar{display:flex;gap:2px;padding:2px 2px 6px;margin-bottom:4px;border-bottom:1px solid var(--line-2);direction:ltr}
.rc-rbar button{width:36px;height:36px;border-radius:50%;font-size:21px;line-height:1;display:grid;place-items:center;padding:0;transition:transform .12s}
.rc-rbar button:hover,.rc-rbar button:focus-visible{transform:scale(1.18);background:var(--line-2)}
.rc-rbar button.me{background:var(--rc-sel)}
.rc-strip{flex:none;display:flex;align-items:center;gap:10px;width:100%;min-height:48px;padding:5px 10px 5px 6px;background:var(--rc-head);border-bottom:1px solid var(--line-2);text-align:right;position:relative;z-index:2;
  backdrop-filter:saturate(180%) blur(18px);-webkit-backdrop-filter:saturate(180%) blur(18px)}
.rc-strip .tx{flex:1;min-width:0;border-right:2px solid var(--rc-acc);padding-right:8px;line-height:1.4;cursor:pointer}
.rc-strip .tx b{display:block;color:var(--rc-acc);font-size:12.5px}
.rc-strip .tx span{display:block;font-size:13.5px;color:var(--ink-2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rc-strip .ic{flex:none;width:36px;height:36px;border-radius:50%;display:grid;place-items:center;color:var(--rc-acc)}
.rc-strip .ic svg{width:18px;height:18px}
.rc-strip .x{flex:none;width:34px;height:34px;border-radius:50%;display:grid;place-items:center;color:var(--muted)}.rc-strip .x svg{width:16px;height:16px}
.rc-strip .spd{flex:none;height:26px;min-width:44px;padding:0 8px;border-radius:13px;box-shadow:inset 0 0 0 1.5px var(--rc-acc);color:var(--rc-acc);font-weight:750;font-size:13px}
.rc-strip .spd.on{background:var(--rc-acc);color:#fff}
.rc-np .ic{background:var(--rc-acc);color:#fff}
.rc-cs{flex:1;display:flex;align-items:center;gap:4px;min-width:0}
.rc-cs input{flex:1;min-width:0;height:38px;border-radius:12px;border:0;background:var(--line-2);padding:0 12px;font:inherit;font-size:16px;color:var(--ink);outline:none}
.rc-cs small{flex:none;color:var(--muted);font-size:12.5px;min-width:44px;text-align:center}
.rc-cs .rc-hb{width:38px;height:38px}
.rc-hit{display:flex;align-items:center;gap:12px;width:100%;padding:8px 12px;text-align:right;min-height:64px}
.rc-hit:hover{background:var(--line-2)}
.rc-hit div{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}
.rc-hit .h1{display:flex;gap:6px;align-items:center}
.rc-hit .h1 b{flex:1;min-width:0;font-weight:650;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rc-hit .h1 time{flex:none;font-size:12.5px;color:var(--muted)}
.rc-hit span{font-size:14px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rc mark{background:color-mix(in srgb,var(--rc-acc) 24%,transparent);color:inherit;border-radius:3px;padding:0 1px}
.rc-atp{position:absolute;bottom:100%;left:8px;right:8px;max-width:420px;margin:0 auto 6px;max-height:228px;overflow-y:auto;background:var(--surface);border-radius:14px;box-shadow:0 10px 34px rgba(0,0,0,.22);padding:4px;z-index:6;animation:rcPop .14s ease-out}
.rc-atp button{display:flex;align-items:center;gap:10px;width:100%;padding:6px 8px;border-radius:10px;text-align:right;font-size:15px}
.rc-atp button.on,.rc-atp button:hover{background:var(--line-2)}
.rc-t .rc-at{color:var(--rc-acc);font-weight:650}
.rc-m.mo .rc-t .rc-at{color:inherit;text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:3px}
.rc-fw{display:flex;align-items:center;gap:4px;font-size:13px;color:var(--rc-acc);font-weight:600;line-height:1.5;margin-bottom:1px}
.rc-m.mo .rc-fw{color:var(--rc-outmeta)}
.rc-fw svg{width:14px;height:14px}
.rc-b.uh .vn .vn-t::after{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;background:currentColor;margin-right:4px;vertical-align:middle}
.rc-b .vn.vn-on .vn-b{box-shadow:0 0 0 4px color-mix(in srgb,currentColor 18%,transparent)}
.rc-r1 .pi,.rc-r1 .mu{flex:none;width:15px;height:15px;color:var(--muted);display:inline-grid}
.rc-r1 .pi svg,.rc-r1 .mu svg{width:15px;height:15px}
.rc-r2 .pi{flex:none;width:18px;height:18px;color:var(--muted)}.rc-r2 .pi svg{width:18px;height:18px}
.rc-ub.mu{background:color-mix(in srgb,var(--muted) 70%,transparent)}
.rc-ub.at{min-width:22px;padding:0;font-size:13px}
.rc-r2 span .dr{color:#e5342b;font-style:normal}
.rc-row.pinned{background:color-mix(in srgb,var(--line-2) 55%,transparent)}
.rc-row.pinned:hover{background:var(--line-2)}
.rc-row.sel{background:var(--rc-sel)}
.rc-spin{display:inline-block;width:13px;height:13px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:rcSpin .8s linear infinite;vertical-align:-1px;margin-left:6px;opacity:.75}
@keyframes rcSpin{to{transform:rotate(360deg)}}
.rc-ht small{font-weight:500;font-size:13px;color:var(--muted)}
.rc-sw-row{display:flex;align-items:center;gap:12px;width:100%;padding:10px 16px;min-height:56px;text-align:right}
.rc-sw-row:hover{background:var(--line-2)}
.rc-sw-row>svg{flex:none;width:22px;height:22px;color:var(--muted)}
.rc-sw-row span{flex:1;font-size:15px}
.rc-tg{flex:none;width:44px;height:26px;border-radius:13px;background:var(--line);position:relative;transition:background .2s}
.rc-tg::after{content:"";position:absolute;top:3px;right:3px;width:20px;height:20px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.25);transition:transform .2s}
.rc-tg.on{background:var(--rc-acc)}.rc-tg.on::after{transform:translateX(-18px)}
.rc-dlg .ls{max-height:50vh;overflow-y:auto;margin:0 -8px 10px}
.rc-dlg .ls .rc-pr{min-height:50px;padding:6px 8px}
.rc-rec .hold,.rc-rec .lk,.rc-rec .hm{display:none}
.rc-rec.held .hold{display:block;flex:1;min-width:0;text-align:center;color:var(--muted);font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rc-rec.held .lv,.rc-rec.held .del,.rc-rec.held .ok{display:none}
.rc-rec.held .lk{display:grid;flex:none;width:34px;height:34px;place-items:center;color:var(--muted);animation:rcLk 1.4s ease-in-out infinite}.rc-rec .lk svg{width:18px;height:18px}
@keyframes rcLk{50%{transform:translateY(-5px)}}
.rc-rec.held .hm{display:grid;flex:none;width:52px;height:52px;margin:-4px 0;border-radius:50%;place-items:center;background:#e5342b;color:#fff;box-shadow:0 0 0 8px color-mix(in srgb,#e5342b 22%,transparent)}
.rc-rec .hm svg{width:24px;height:24px}
.rc-sb.rec{background:#e5342b;color:#fff;transform:scale(1.25);box-shadow:0 0 0 8px color-mix(in srgb,#e5342b 22%,transparent)}
.rc-sr .x{position:absolute;left:6px;top:5px;width:28px;height:28px;border-radius:50%;display:grid;place-items:center;color:var(--muted)}.rc-sr .x svg{position:static;width:14px;height:14px}
.rc-sr input::-webkit-search-cancel-button,.rc-cs input::-webkit-search-cancel-button{display:none;-webkit-appearance:none}
.rc-sk{display:flex;align-items:center;gap:12px;padding:8px 12px;min-height:72px}
.rc-sk i{flex:none;width:52px;height:52px;border-radius:50%;background:var(--line-2)}
.rc-sk span{flex:1;display:flex;flex-direction:column;gap:8px}.rc-sk b,.rc-sk em{display:block;height:12px;border-radius:6px;background:var(--line-2)}.rc-sk b{width:40%}.rc-sk em{width:70%}
.rc-sk i,.rc-sk b,.rc-sk em{animation:rcSk 1.2s ease-in-out infinite}
@keyframes rcSk{50%{opacity:.45}}
.rc-live{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
@media (prefers-reduced-motion:reduce){.rc.anim .rc-wrap,.rc-menu,.rc-conv.slide,.rc-list.slide,.rc-m.rc-new .rc-b,.rc-rx.pop,.rc-atp{animation:none}}
`;

  /* ---------------------------------------------------------------- state */
  let O = null, root = null;
  const S = {open: false, v: "list", convs: [], people: {}, plist: [], presence: {}, rev: 0, me: "", unread: 0, mgr: false, all: false, q: "",
             cur: null, reply: null, edit: null, info: null, pushKey: "", loaded: false, net: true, reacts: ["❤️", "👍", "😂", "🔥", "🙏", "👏", "😮", "😢"],
             hits: [], hitsQ: "", cs: null, np: null};
  const pend = new Map();          // temp id → optimistic message (still sending / failed)
  const name = id => (S.people[id] || {}).name || (id === "mgr" ? "مدیر" : "؟");
  const label = id => { const p = S.people[id]; return p ? (p.label || p.name) : name(id); };   // «پشتیبان - مریم ره‌انجام»
  const nameOf = x => S.people[x.from] ? label(x.from) : (x.name || "؟");                       // always today's name and title
  const shortOf = x => (S.people[x.from] ? S.people[x.from].name : (x.name || "؟")).split(" ")[0];
  const photo = id => { const p = S.people[id]; return p && p.photo ? `${O.base}/av/${encodeURIComponent(id)}?v=${p.photo}` : ""; };
  const avatar = (id, nm, cls, online, kind) => { const ph = kind === "all" || kind === "group" ? "" : photo(id);
    return `<span class="rc-av ${cls || ""}${ph ? " ph" : ""}" style="background:${hue(id)}">${kind === "all" || kind === "group" ? I.group : esc(ini(S.people[id] ? S.people[id].name : nm))}${ph ? `<img src="${esc(ph)}" alt="" decoding="async">` : ""}${online ? "<i></i>" : ""}</span>`; };
  const online = id => !!(S.presence[id] && S.presence[id].on);
  function seenText(id) {
    const p = S.presence[id];
    if (!p) return "";
    if (p.on) return "آنلاین";
    const k = dayKey(p.at);
    return k === todayKey() ? `آخرین بازدید ساعت ${hm(p.at)}` : k === shiftKey(todayKey()) ? `آخرین بازدید دیروز ${hm(p.at)}` : `آخرین بازدید ${FMT_S.format(pd(p.at))}`;
  }
  const dmId = (a, b) => "d:" + [a, b].sort().join("|");
  const conv = cid => S.convs.find(c => c.id === cid);
  const roleTxt = p => (p.roles || []).map(r => ({editor: "تدوین", script: "سناریو", shoot: "فیلمبردار", design: "طراح", admin: "ادمین", support: "پشتیبانی", social: "ادمین"}[r] || (/[a-z]/.test(r) ? "" : r))).filter(Boolean).join("، ");

  /* ---------------------------------------------------------------- network */
  const NETMSG = "اینترنت وصل نیست؛ وصل که شد، خودش می‌فرستد.";
  async function api(path, body, opt) {
    let r;
    try {
      r = await fetch(O.base + path, Object.assign({method: body !== undefined ? "POST" : "GET", headers: body !== undefined ? {"Content-Type": "application/json"} : {},
        body: body !== undefined ? JSON.stringify(body) : undefined, credentials: "same-origin", cache: "no-store"}, opt || {}));
    } catch (e) {
      if (e && e.name === "AbortError") throw e;
      const er = new Error(NETMSG); er.net = true; throw er;
    }
    let d = {};
    try { d = await r.json(); } catch (_) {}
    if (!r.ok) throw new Error(d.error || "اتصال برقرار نشد؛ دوباره امتحان کنین.");
    return d;
  }
  let polling = false, pollCtl = null, kicked = false;
  async function loop() {
    if (polling) return;
    polling = true;
    let fails = 0;
    while (polling && !document.hidden) {
      const t = Date.now(), rev = S.rev;
      const q = new URLSearchParams({rev, wait: "1", vis: S.open && S.cur ? "1" : "0"});
      if (S.cur) { q.set("open", S.cur.cid); q.set("v", S.cur.v); }
      if (S.all) q.set("scope", "1");
      kicked = false;
      try {
        pollCtl = new AbortController();
        const r = await api("/poll?" + q, undefined, {signal: pollCtl.signal});
        fails = 0;
        if (!S.net) { S.net = true; netPaint(); setTimeout(retryNet, 300); }
        apply(r);
        if (!kicked && r.rev === rev && Date.now() - t < 2000) await sleep(4000);    // server busy: do not hammer it
      } catch (e) {
        if (kicked || (e && e.name === "AbortError")) continue;
        fails++;
        if (S.net && (fails > 1 || e.net)) { S.net = false; netPaint(); }
        await sleep(Math.min(navigator.onLine === false ? 4000 : 30000, 2500 * fails));
      }
    }
    polling = false;
  }
  function kick() { kicked = true; if (pollCtl) try { pollCtl.abort(); } catch (_) {} if (!polling) loop(); }
  addEventListener("online", () => { kick(); setTimeout(retryNet, 600); });
  addEventListener("offline", () => { if (S.net) { S.net = false; netPaint(); } });
  function netPaint() {
    if (!S.open) return;
    const t = $(".rc-list .rc-ht", root); if (t) t.innerHTML = listTitle();
    paintHead();
  }
  const listTitle = () => S.net ? "پیام‌ها" : `<small><span class="rc-spin"></span>در حال اتصال…</small>`;
  /* messages that failed only because the phone was offline go out by themselves once it is back */
  function retryNet() { for (const [tid, t] of [...pend]) if (t.failed && t.net) retry(tid); }
  /* screen off, app switched, page frozen: say so at once, so the next message rings the lock screen */
  let goneAt = 0;
  function away() {
    polling = false; if (pollCtl) try { pollCtl.abort(); } catch (_) {}
    if (!O || Date.now() - goneAt < 800) return;
    goneAt = Date.now();
    try { if (!(navigator.sendBeacon && navigator.sendBeacon(O.base + "/away"))) fetch(O.base + "/poll?vis=0", {keepalive: true, credentials: "same-origin"}); } catch (_) {}
  }
  document.addEventListener("visibilitychange", () => { if (document.hidden) away(); else { kick(); markRead(); } });
  addEventListener("pagehide", away);
  document.addEventListener("freeze", away);

  function apply(r) {
    let pchg = false;
    if (r.people) {
      const sig = JSON.stringify(r.people.map(p => [p.id, p.label, p.photo]));
      pchg = !!S.psig && sig !== S.psig; S.psig = sig;
      S.plist = r.people; S.people = Object.fromEntries(r.people.map(p => [p.id, p]));
      if (pchg && S.cur && S.cur.cid.startsWith("d:") && S.cur.cid.slice(2).split("|").includes(S.me)) S.cur.title = label(S.cur.cid.slice(2).split("|").find(x => x !== S.me) || S.me);
    }
    if ("can_group" in r) { S.canGroup = !!r.can_group; S.lockedText = r.locked_text || ""; }
    if (r.presence) S.presence = r.presence;
    if (r.reacts) S.reacts = r.reacts;
    if (r.convs) {
      if (S.loaded && !document.hidden) {      // a soft tick for a new message somewhere else (never for a muted one)
        const old = Object.fromEntries(S.convs.map(c => [c.id, c.unread]));
        if (r.convs.some(c => c.mine && !c.muted && c.unread > (old[c.id] || 0) && !(S.open && S.cur && S.cur.cid === c.id))) ding();
      }
      S.convs = r.convs;
      if (S.cur) { const c = conv(S.cur.cid); if (c) { c.typing = S.cur.typing; c.rec = S.cur.rec;
        if (!!c.locked !== !!S.cur.locked && !S.cur.loading) { S.cur.locked = !!c.locked; if (S.open && S.v === "conv") paintConvShell(); } } }
    }
    if (typeof r.rev === "number") S.rev = r.rev;
    if (typeof r.unread === "number" && r.unread !== S.unread) { S.unread = r.unread; badge(); }
    if (r.open && S.cur && r.open.cid === S.cur.cid) {
      const o = r.open, rd = JSON.stringify(o.reads || {}) !== JSON.stringify(S.cur.reads || {});
      if (o.delta && o.delta.length) announce(o.delta);
      merge(o.delta);
      S.cur.v = Math.max(S.cur.v, o.v || 0);
      S.cur.reads = o.reads || S.cur.reads;
      setTyping(o.typing || [], o.rec || []);
      if (JSON.stringify(o.pin || null) !== JSON.stringify(S.cur.pin || null)) { S.cur.pin = o.pin || null; if (S.open) paintStrips(); }
      if (S.open && ((o.delta && o.delta.length) || rd)) paintConv(); else if (S.open && pchg) paintConv();
    } else if (pchg && S.open && S.cur && !S.cur.loading) paintConv();      // a new photo or title: bubbles show it at once
    if (S.open) { paintList(); if (S.cur) paintHead(); }
  }
  let AC = null;
  addEventListener("pointerdown", () => { if (!AC) try { AC = new (window.AudioContext || window.webkitAudioContext)(); } catch (_) {} }, {once: true, capture: true});
  let dingT = 0;
  function ding() {
    if (!AC || Date.now() - dingT < 1500) return;
    dingT = Date.now();
    try {
      AC.resume && AC.resume();
      const t = AC.currentTime;
      [[880, 0], [1320, .09]].forEach(([f, d]) => {
        const o = AC.createOscillator(), g = AC.createGain();
        o.type = "sine"; o.frequency.value = f; g.gain.setValueAtTime(0, t + d); g.gain.linearRampToValueAtTime(.06, t + d + .015); g.gain.exponentialRampToValueAtTime(.0001, t + d + .22);
        o.connect(g).connect(AC.destination); o.start(t + d); o.stop(t + d + .25);
      });
    } catch (_) {}
  }
  function announce(list) {      // for screen readers: who just wrote what
    const el = $(".rc-live", root); if (!el) return;
    const m = list.filter(x => !x.del && x.from !== S.me && !(S.cur.msgs || []).some(y => y.id === x.id)).pop();
    if (m) el.textContent = `${nameOf(m)}: ${m.text || "پیام صوتی"}`;
  }
  function badge() {
    try { O.onUnread && O.onUnread(S.unread); } catch (_) {}
    try { if (navigator.setAppBadge) S.unread ? navigator.setAppBadge(S.unread) : navigator.clearAppBadge(); } catch (_) {}
  }

  /* ---------------------------------------------------------------- overlay */
  function build() {
    const st = document.createElement("style"); st.textContent = STYLE; document.head.appendChild(st);
    root = document.createElement("div");
    root.className = "rc"; root.dir = "rtl"; root.setAttribute("role", "dialog"); root.setAttribute("aria-label", "پیام‌ها");
    root.innerHTML = `<div class="rc-wrap"><section class="rc-pane rc-list"></section><section class="rc-pane rc-conv"></section><div class="rc-toast" role="status"></div></div><div class="rc-live" aria-live="polite"></div>`;
    document.body.appendChild(root);
    root.addEventListener("click", onClick);
    root.addEventListener("contextmenu", e => {
      const b = e.target.closest(".rc-b"), row = e.target.closest(".rc-row");
      if (b && !e.target.closest("a")) { e.preventDefault(); menuFor(b.closest(".rc-m"), e); }
      else if (row) { e.preventDefault(); rowMenu(row, e); }
    });
    root.addEventListener("dblclick", e => {       // desktop: double-click = ❤️, like Telegram
      const b = e.target.closest(".rc-b"); if (!b || e.target.closest("a,.vn,button") || !FINE()) return;
      try { getSelection().removeAllRanges(); } catch (_) {}
      quickReact(b.closest(".rc-m"));
    });
    gestures();
    root.addEventListener("vn-play", e => { if (root.contains(e.target)) nowPlaying(e.target, true); });
    root.addEventListener("vn-stop", e => { if (root.contains(e.target)) setTimeout(() => { if (!RitmVoice.current()) nowPlaying(null); }, 60); });
    root.addEventListener("vn-end", e => { if (root.contains(e.target)) playNext(e.target); });
    const vv = window.visualViewport;
    const fit = () => {
      if (!vv) return;
      root.style.setProperty("--rc-h", vv.height + "px"); root.style.setProperty("--rc-top", vv.offsetTop + "px");
      root.classList.toggle("rc-kb", window.innerHeight - vv.height > 120);
      const m = $(".rc-msgs", root); if (m && m._stick) m.scrollTop = m.scrollHeight;
    };
    if (vv) { vv.addEventListener("resize", fit); vv.addEventListener("scroll", fit); fit(); }
    document.addEventListener("keydown", e => {
      if (!S.open || e.defaultPrevented) return;
      if (e.key === "Escape") { e.preventDefault(); back(); return; }
      const mod = e.ctrlKey || e.metaKey;
      if (mod && (e.key === "k" || e.key === "K" || e.code === "KeyK")) { e.preventDefault(); if (S.v !== "list") { setV("list"); paintList(); } const i = $(".rc-q-in", root); if (i) { i.focus(); i.select(); } return; }
      if (mod && S.cur && (e.code === "KeyF")) { e.preventDefault(); convSearch(); return; }
      if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {      // Alt+↑/↓: the conversation above / below
        e.preventDefault();
        const ids = S.convs.map(c => c.id), i = S.cur ? ids.indexOf(S.cur.cid) : -1;
        const nx = ids[e.key === "ArrowUp" ? Math.max(0, i - 1) : Math.min(ids.length - 1, i + 1)];
        if (nx && (!S.cur || nx !== S.cur.cid)) openConv(nx);
      }
    });
  }
  function setV(v) {
    const was = S.v; S.v = v; root.dataset.v = v;
    const pane = v === "conv" && was === "list" ? $(".rc-conv", root) : v === "list" && (was === "conv" || was === "info") ? $(".rc-list", root) : null;
    if (pane && S.open && !WIDE()) { pane.classList.remove("slide"); void pane.offsetWidth; pane.classList.add("slide"); setTimeout(() => pane.classList.remove("slide"), 300); }
  }
  function toast(t) {
    const el = $(".rc-toast", root); el.textContent = t; el.classList.add("on");
    clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove("on"), 2600);
  }

  async function open(cid, msg) {
    if (!O) return;
    if (!S.open) {
      S.open = true; root.classList.add("on", "anim"); setTimeout(() => root.classList.remove("anim"), 320);
      document.documentElement.style.overflow = "hidden";
      O.arm && O.arm();
      setV("list"); paintList();
      if (!S.loaded) await refresh();
      try { localStorage.setItem("rc-seen-fab", "1"); } catch (_) {}
      document.dispatchEvent(new CustomEvent("ritmchat", {detail: {open: true}}));
    }
    if (cid) await openConv(cid, msg || undefined);
    else if (S.cur && !WIDE()) closeConv();
    else paintList();
    kick();
  }
  function close() {
    if (!S.open) return;
    stopRec(true); dismiss();
    if (S.cur) saveDraft();
    S.cs = null; nowPlaying(null);
    S.open = false; S.cur = null; S.info = null; S.reply = S.edit = null;
    root.classList.remove("on"); document.documentElement.style.overflow = "";
    try { window.RitmVoice && RitmVoice.stop(); } catch (_) {}
    O.disarm && O.disarm();
    document.dispatchEvent(new CustomEvent("ritmchat", {detail: {open: false}}));
    kick();
  }
  /* the phone's Back: one step (menu → info → conversation → list → closed) */
  function back() {
    if ($(".rc-scrim", root) || $(".rc-atp", root)) { dismiss(); atClose(); return true; }
    if (REC) { stopRec(true); return true; }
    if (S.cs) { csClose(); return true; }
    if (S.info) { S.info = null; const el = $(".rc-info", root); if (el) el.remove(); if (S.v === "info") setV(S.cur ? "conv" : "list"); paintList(); return true; }
    if (S.cur) { closeConv(); return !WIDE() || S.open; }
    close(); return false;
  }
  async function refresh() {
    try { const h = await api(S.all ? "?scope=1" : ""); S.pushKey = h.push_key; S.me = h.me; S.mgr = !!h.mgr; apply(h); S.loaded = true; } catch (e) { toast(e.message); }
    if (S.open) paintList();
  }

  /* ---------------------------------------------------------------- list */
  const draftOf = cid => { try { return localStorage.getItem(draftKey(cid)) || ""; } catch (_) { return ""; } };
  function doing(c, ty, rc) {      // «در حال نوشتن…» / «در حال ضبط صدا…» (in a group: who)
    const ids = (rc && rc.length ? rc : ty) || [];
    if (!ids.length) return "";
    const what = rc && rc.length ? "در حال ضبط صدا…" : "در حال نوشتن…";
    return c && !String(c.id || c.cid).startsWith("d:") ? `${name(ids[0]).split(" ")[0]} ${what}` : what;
  }
  function preview(c) {
    const dt = doing(c, c.typing, c.rec);
    if (dt) return `<span class="ty">${esc(dt)}</span>`;
    const dr = c.mine && !(S.cur && S.cur.cid === c.id) ? draftOf(c.id).trim() : "";
    if (dr) return `<span><em class="dr">پیش‌نویس: </em>${esc(dr.replace(/\s+/g, " "))}</span>`;
    if (!c.last) return `<span>${c.fixed ? "همه اعضای تیم این‌جا هستند" : c.kind === "group" ? "گروه تازه" : "هنوز پیامی نیست"}</span>`;
    const who = c.last.from === S.me ? "تو: " : c.kind === "group" || (S.mgr && !c.mine) ? shortOf(c.last) + ": " : "";
    const body = c.last.voice && !c.last.text ? "🎤 پیام صوتی" : (c.last.voice ? "🎤 " : "") + c.last.text.replace(/\s+/g, " ");
    return `<span>${who ? `<em>${esc(who)}</em>` : ""}${esc(body)}</span>`;
  }
  function rowHTML(c) {
    const kind = c.fixed ? "all" : c.kind === "group" ? "group" : "dm";
    const avId = c.kind === "dm" ? (c.other || c.id) : c.id;
    const mineLast = c.last && c.last.from === S.me;
    const badgeH = (c.men ? `<i class="rc-ub at" aria-label="اشاره به تو">@</i>` : "") + (c.unread ? `<i class="rc-ub${c.muted ? " mu" : ""}">${FA(c.unread > 99 ? "99+" : c.unread)}</i>` : c.pinned ? `<span class="pi" aria-label="سنجاق‌شده">${I.pin}</span>` : "");
    const lbl = `${c.title}${c.unread ? `، ${FA(c.unread)} پیام تازه` : ""}${c.muted ? "، بی‌صدا" : ""}`;
    return `<button class="rc-row${S.cur && S.cur.cid === c.id ? " sel" : ""}${c.pinned ? " pinned" : ""}" data-open="${esc(c.id)}" aria-label="${esc(lbl)}">${avatar(avId, c.title, "", c.kind === "dm" && c.other && online(c.other), kind)}
      <span class="rc-rb"><span class="rc-r1"><b>${esc(c.title)}</b>${c.muted ? `<span class="mu">${I.mute}</span>` : ""}<time>${mineLast && c.mine ? (c.seen ? I.t2 : I.t1) : ""}${esc(listTime(c.last && c.last.at))}</time></span>
      <span class="rc-r2">${preview(c)}${badgeH}</span></span></button>`;
  }
  function snip(text, q) {
    const t = String(text || "").replace(/\s+/g, " "), i = t.toLowerCase().indexOf(q.toLowerCase());
    if (i < 0) return esc(t);
    const st = Math.max(0, i - 18);
    return (st ? "…" : "") + esc(t.slice(st, i)) + "<mark>" + esc(t.slice(i, i + q.length)) + "</mark>" + esc(t.slice(i + q.length));
  }
  function hitHTML(h, withTitle) {
    const c = conv(h.cid), title = c ? c.title : "";
    const kind = h.cid === "g:all" ? "all" : h.cid.startsWith("g:") ? "group" : "dm";
    const av = kind === "dm" ? (c && c.other) || h.from : h.cid;
    return `<button class="rc-hit" data-hit="${esc(h.cid)}" data-id="${esc(h.id)}">${avatar(av, kind === "dm" ? title : title, "s", false, kind)}
      <div><span class="h1"><b>${esc(withTitle ? title : (h.from === S.me ? "تو" : nameOf(h)))}</b><time>${esc(listTime(h.at))}</time></span>
      <span>${withTitle && kind !== "dm" ? `<em style="font-style:normal;color:var(--ink-2)">${esc((h.from === S.me ? "تو" : shortOf(h)) + ": ")}</em>` : ""}${snip(h.text, S.hitsQ)}</span></div></button>`;
  }
  let hitT = 0;
  function searchMsgs(q) {
    clearTimeout(hitT);
    if (q.length < 2) { S.hits = []; S.hitsQ = ""; return; }
    hitT = setTimeout(async () => {
      try {
        const r = await api(`/search?q=${encodeURIComponent(q)}${S.all ? "&scope=1" : ""}`);
        if (S.q.trim() !== q) return;
        S.hits = r.hits; S.hitsQ = q; paintList();
      } catch (_) {}
    }, 260);
  }
  function pushBanner() {
    const ok = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window && window.isSecureContext;
    const ios = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
    let no = false; try { no = !!localStorage.getItem("rc-push-no"); } catch (_) {}
    if (no) return "";
    if (ios && !standalone) return `<div class="rc-push">${I.bell}<span>برای این‌که پیام تازه روی گوشی خبرت کنه، این صفحه رو به صفحه اصلی اضافه کن: Share ← Add to Home Screen</span><button class="no" data-act="push-no" aria-label="بستن">${I.x}</button></div>`;
    if (!ok || !S.pushKey || Notification.permission !== "default") return "";
    return `<div class="rc-push">${I.bell}<span>پیام تازه که آمد، گوشی خبرت کنه؟</span><button class="go" data-act="push-on">روشن کن</button><button class="no" data-act="push-no" aria-label="نه">${I.x}</button></div>`;
  }
  function paintList() {
    const el = $(".rc-list", root);
    if (S.v === "new" || S.v === "group") return;
    const q = S.q.trim();
    let list = S.convs;
    if (q) list = list.filter(c => c.title.includes(q));
    const keep = $(".rc-sc", el), top = keep ? keep.scrollTop : 0, focus = document.activeElement && document.activeElement.classList.contains("rc-q-in");
    const extra = S.plist.filter(p => p.id !== S.me && p.dm !== false && !S.convs.some(c => c.other === p.id && c.mine) && (!q || p.name.includes(q)));
    const hits = q && S.hitsQ === q ? S.hits : [];
    const skel = !S.loaded ? `<div class="rc-sk"><i></i><span><b></b><em></em></span></div>`.repeat(6) : "";
    el.innerHTML = `<header class="rc-hd"><button class="rc-hb" data-act="close" aria-label="بستن">${I.x}</button><div class="rc-ht">${listTitle()}</div><button class="rc-me" data-act="prof" aria-label="عکس پروفایل من">${avatar(S.me, name(S.me), "xs")}</button></header>
      ${O.tabs ? `<div class="rc-seg">${O.tabs.map((t, i) => `<button class="${+S.all === i ? "on" : ""}" data-act="seg" data-all="${i}">${esc(t)}</button>`).join("")}</div>` : ""}
      <div class="rc-sr">${I.search}<input class="rc-q-in" type="search" placeholder="جستجو در گفتگوها و پیام‌ها" value="${esc(S.q)}" aria-label="جستجو" enterkeyhint="search">${q ? `<button class="x" data-act="q-x" aria-label="پاک کردن">${I.x}</button>` : ""}</div>
      <div class="rc-sc">${q ? "" : pushBanner()}${skel}${list.map(rowHTML).join("")}
        ${hits.length ? `<div class="rc-lbl">پیام‌ها</div>${hits.map(h => hitHTML(h, true)).join("")}` : ""}
        ${q && !list.length && !hits.length && !extra.length && (q.length < 2 || S.hitsQ === q) ? `<div class="rc-empty">چیزی پیدا نشد</div>` : ""}
        ${extra.length ? `<div class="rc-lbl">${q ? "افراد" : "شروع گفتگو"}</div>${extra.map(p => `<button class="rc-pr" data-dm="${esc(p.id)}">${avatar(p.id, p.name, "s", online(p.id))}<div><b>${esc(p.label || p.name)}</b><small${online(p.id) ? ' class="on"' : ""}>${esc(online(p.id) ? "آنلاین" : p.title ? "" : roleTxt(p) || (p.id === "mgr" ? "مدیر کل" : ""))}</small></div></button>`).join("")}` : ""}
        <div style="height:90px"></div></div>
      <button class="rc-fab" data-act="new" aria-label="پیام تازه">${I.pen}</button>`;
    const inp = $(".rc-q-in", el);
    inp.oninput = () => { S.q = inp.value; searchMsgs(S.q.trim()); paintList(); const i2 = $(".rc-q-in", root); i2.focus(); i2.setSelectionRange(i2.value.length, i2.value.length); };
    inp.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); const f = $(".rc-list .rc-row, .rc-list .rc-hit", root); if (f) f.click(); } };
    if (focus) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
    $(".rc-sc", el).scrollTop = top;
    if (WIDE() && !S.cur && !$(".rc-conv .rc-blank", root)) $(".rc-conv", root).innerHTML = `<div class="rc-blank"><span>یک گفتگو رو انتخاب کن</span></div>`;
  }
  function newChat(group, edit) {
    setV(group ? "group" : "new");
    const el = $(".rc-list", root);
    const sel = new Set(edit ? edit.members.filter(m => m !== (edit.by || "mgr")) : []);
    const ppl = S.plist.filter(p => p.id !== S.me && (group ? !edit || p.id !== (edit.by || "mgr") : p.dm !== false));
    const draw = () => {
      el.innerHTML = `<header class="rc-hd"><button class="rc-hb" data-act="list" aria-label="برگشت">${I.back}</button><div class="rc-ht">${group ? (edit ? "ویرایش گروه" : "گروه تازه") : "پیام تازه"}</div></header>
        <div class="rc-sc">${group ? `<div class="rc-fld"><input class="rc-gt" maxlength="60" placeholder="اسم گروه" value="${esc(edit ? edit.title : "")}"></div><div class="rc-lbl">اعضا</div>` :
          (S.mgr || S.canGroup ? `<button class="rc-pr act" data-act="group-new">${avatar("g", "", "s", false, "group")}<div><b>گروه تازه</b></div></button>` : "")}
        ${!group ? `<div class="rc-lbl">${S.mgr || S.canGroup ? "همه" : "مدیرپروژه و پشتیبان"}</div>` : ""}
        ${!group && !ppl.length ? `<div class="rc-hint">هنوز مدیرپروژه یا پشتیبانی در تیم نیست.</div>` : ""}
        ${ppl.map(p => `<button class="rc-pr${sel.has(p.id) ? " on" : ""}" ${group ? `data-pick="${esc(p.id)}"` : `data-dm="${esc(p.id)}"`}>${avatar(p.id, p.name, "s", online(p.id))}<div><b>${esc(p.label || p.name)}</b><small${online(p.id) ? ' class="on"' : ""}>${esc(online(p.id) ? "آنلاین" : p.title ? "" : roleTxt(p) || (p.id === "mgr" ? "مدیر کل" : ""))}</small></div>${group ? `<span class="ck"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5 9-10"/></svg></span>` : ""}</button>`).join("")}
        ${group ? `<button class="rc-btn" data-act="group-save" ${sel.size ? "" : "disabled"}>${edit ? "ذخیره" : `ساختن گروه${sel.size ? ` با ${FA(sel.size)} نفر` : ""}`}</button>` : ""}
        <div style="height:40px"></div></div>`;
      if (group) {
        const t = $(".rc-gt", el), keepT = t.value;
        el.querySelectorAll("[data-pick]").forEach(b => b.onclick = () => { const id = b.dataset.pick; sel.has(id) ? sel.delete(id) : sel.add(id); const v = $(".rc-gt", el).value; draw(); $(".rc-gt", el).value = v; });
        $('[data-act="group-save"]', el).onclick = async ev => {
          const title = $(".rc-gt", el).value.trim();
          if (!title) { toast("اسم گروه رو بنویس"); $(".rc-gt", el).focus(); return; }
          ev.currentTarget.disabled = true;
          try {
            const r = await api("/group", {id: edit ? edit.id : "", title, members: [...sel]});
            await refresh(); setV("list"); paintList(); openConv(r.id);
          } catch (e) { toast(e.message); ev.currentTarget.disabled = false; }
        };
        if (!keepT && !edit) setTimeout(() => t.focus(), 50);
      }
    };
    draw();
  }

  /* ---------------------------------------------------------------- conversation */
  function draftKey(cid) { return "rc-d-" + O.base + "-" + cid; }
  function saveDraft() { const ta = $(".rc-ta", root); if (!S.cur || !ta || S.edit) return; try { ta.value.trim() ? localStorage.setItem(draftKey(S.cur.cid), ta.value) : localStorage.removeItem(draftKey(S.cur.cid)); } catch (_) {} }
  async function openConv(cid, jump) {
    if (S.cur && S.cur.cid === cid && jump) { jumpTo(jump); return; }
    if (S.cur && S.cur.cid !== cid) { saveDraft(); stopRec(true); }
    const c = conv(cid);
    S.reply = S.edit = null; S.info = null; S.cs = null; atClose();
    S.cur = {cid, msgs: [], v: 0, reads: {}, members: c ? c.members : [], member: c ? c.mine : true, locked: !!(c && c.locked), by: c && c.by, title: c ? c.title : "", typing: [], rec: [], more: false, loading: true, fresh: true, newBelow: 0,
             pin: null, win: 200, shown: new Set(), unrId: null};
    if (cid.startsWith("d:") && !c) {
      const other = cid.slice(2).split("|").find(x => x !== S.me);
      S.cur.title = label(other); S.cur.members = cid.slice(2).split("|");
    }
    setV("conv");
    paintConvShell(); paintList();
    try {
      const lim = c && c.unread > 40 ? Math.min(200, c.unread + 20) : 60;
      const r = await api(`/conv?cid=${encodeURIComponent(cid)}&limit=${lim}${jump ? "&around=" + encodeURIComponent(jump) : ""}`);
      if (!S.cur || S.cur.cid !== cid) return;
      const wasMember = S.cur.member, wasLocked = !!S.cur.locked;
      Object.assign(S.cur, {msgs: r.msgs, more: r.more, v: r.v, reads: r.reads, members: r.members, member: r.member, locked: !!r.locked, by: r.by, title: r.title || S.cur.title, loading: false, myRead: r.my_read, pin: r.pin || null});
      if (r.presence) Object.assign(S.presence, r.presence);
      setTyping(r.typing || [], r.rec || []);
      if (wasMember !== r.member || wasLocked !== !!r.locked) paintConvShell(); else paintHead();      // never wipe what is already being typed
      paintStrips();
      const fu = r.member ? r.msgs.find(m => m.from !== S.me && m.at > (r.my_read || "")) : null;
      S.cur.unrId = fu && !jump ? fu.id : null;
      const m0 = $(".rc-msgs", root);
      if (jump) { if (m0) m0._stick = false; paintConv(); jumpTo(jump); }
      else if (S.cur.unrId && r.msgs.indexOf(fu) < r.msgs.length - 3) {          // many new ones: start where reading stopped
        if (m0) m0._stick = false;
        paintConv(); const m = $(".rc-msgs", root), u = $(".rc-unr", root);
        if (m && u) { m.scrollTop = Math.max(0, u.offsetTop - 60); m._stick = m.scrollHeight - m.scrollTop - m.clientHeight < 80; m.dispatchEvent(new Event("scroll")); }
      } else paintConv(true);
      if (m0 && m0._stick) markRead();
      closeNotes(cid);
    } catch (e) { toast(e.message); if (S.cur && S.cur.cid === cid) { S.cur.loading = false; paintConv(); } }
    kick();
  }
  function closeConv() {
    saveDraft(); stopRec(true); atClose();
    try { window.RitmVoice && RitmVoice.stop(); } catch (_) {}
    nowPlaying(null);
    S.cur = null; S.reply = S.edit = null; S.info = null; S.cs = null;
    setV("list");
    $(".rc-conv", root).innerHTML = "";
    paintList(); kick();
  }
  let typT = 0;
  function setTyping(t, rc) {
    if (!S.cur) return;
    S.cur.typing = t; S.cur.rec = rc || [];
    const c = conv(S.cur.cid); if (c) { c.typing = t; c.rec = S.cur.rec; }
    clearTimeout(typT);
    if (t.length || S.cur.rec.length) typT = setTimeout(() => { if (S.cur) { S.cur.typing = []; S.cur.rec = []; const c2 = conv(S.cur.cid); if (c2) { c2.typing = []; c2.rec = []; } paintHead(); paintList(); } }, 6500);
  }
  function convSub() {
    const c = S.cur;
    if (!S.net) return {t: "در حال اتصال…", k: "cn"};
    const dt = doing(c, c.typing, c.rec);
    if (dt) return {t: dt, k: "ty"};
    if (c.cid.startsWith("d:")) {
      const other = c.members.find(x => x !== S.me);
      if (!c.member) return {t: "", k: ""};
      const s = seenText(other);
      return {t: s, k: s === "آنلاین" ? "on" : ""};
    }
    const n = (c.members || []).length, on = (c.members || []).filter(x => x !== S.me && online(x)).length;
    return {t: `${FA(n)} عضو${on ? `، ${FA(on)} آنلاین` : ""}`, k: ""};
  }
  function headHTML() {
    const c = S.cur, kind = c.cid === "g:all" ? "all" : c.cid.startsWith("g:") ? "group" : "dm";
    const other = kind === "dm" ? (c.members.find(x => x !== S.me) || c.cid) : c.cid;
    const sub = convSub();
    if (S.cs) return `<button class="rc-hb" data-act="cs-x" aria-label="بستن جستجو">${I.back}</button>
      <div class="rc-cs"><input class="rc-cs-in" type="search" placeholder="جستجو در این گفتگو" value="${esc(S.cs.q)}" enterkeyhint="search" aria-label="جستجو در این گفتگو">
      <small>${S.cs.q.trim().length > 1 && S.cs.done ? (S.cs.hits.length ? FA(`${S.cs.i + 1}/${S.cs.hits.length}`) : "نیست") : ""}</small>
      <button class="rc-hb" data-act="cs-up" aria-label="قبلی" ${S.cs.i < S.cs.hits.length - 1 ? "" : "disabled"}>${I.up}</button><button class="rc-hb" data-act="cs-dn" aria-label="بعدی" ${S.cs.i > 0 ? "" : "disabled"}>${I.down}</button></div>`;
    return `<button class="rc-hb rc-bk" data-act="back" aria-label="برگشت">${I.back}</button>
      <button class="rc-ch" data-act="info">${avatar(c.member || kind !== "dm" ? other : c.cid, c.title, "s", false, kind)}<div><b>${esc(c.title)}</b><small class="${sub.k}">${sub.k === "cn" ? '<span class="rc-spin"></span>' : ""}${esc(sub.t)}</small></div></button>
      <button class="rc-hb" data-act="csearch" aria-label="جستجو در گفتگو">${I.search}</button>`;
  }
  function paintHead() {
    const h = $(".rc-conv .rc-hd", root); if (!h || !S.cur) return;
    if (S.cs && $(".rc-cs-in", h)) {         // keep the search box (and the keyboard) alive: only the counter changes
      const tmp = document.createElement("div"); tmp.innerHTML = headHTML();
      $(".rc-cs small", h).replaceWith($(".rc-cs small", tmp));
      h.querySelectorAll("[data-act=cs-up],[data-act=cs-dn]").forEach((b, i) => b.disabled = tmp.querySelectorAll("[data-act=cs-up],[data-act=cs-dn]")[i].disabled);
      return;
    }
    h.innerHTML = headHTML();
    const ci = $(".rc-cs-in", h);
    if (ci) {
      ci.focus();
      ci.oninput = () => { S.cs.q = ci.value; csRun(); };
      ci.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); csStep(e.shiftKey ? -1 : 1); } };
    }
  }
  function paintConvShell() {
    const c = S.cur, el = $(".rc-conv", root);
    let draft = ""; try { draft = localStorage.getItem(draftKey(c.cid)) || ""; } catch (_) {}
    el.innerHTML = `<header class="rc-hd">${headHTML()}</header><div class="rc-strips"></div>
      <div class="rc-msgs"><div class="rc-in"></div></div>
      <button class="rc-down" data-act="down" aria-label="پایین">${I.down}<i></i></button>
      <footer class="rc-cp"><div class="rc-cpi">${c.member && !c.locked ? composerHTML(draft) : `<div class="rc-ro">${esc(c.locked ? S.lockedText || "" : O.roText || "")}</div>`}</div></footer>`;
    const m = $(".rc-msgs", el);
    m._stick = true;
    m.addEventListener("scroll", () => {
      const near = m.scrollHeight - m.scrollTop - m.clientHeight < 80;
      m._stick = near;
      if (near && S.cur) { S.cur.newBelow = 0; markRead(); }
      const d = $(".rc-down", root); d.classList.toggle("on", m.scrollHeight - m.scrollTop - m.clientHeight > 300 || (!near && S.cur && S.cur.newBelow > 0));
      $("i", d).textContent = S.cur && S.cur.newBelow ? FA(S.cur.newBelow) : "";
      if (m.scrollTop < 160 && S.cur && !S.cur.loadingMore) {
        if (S.cur.hiddenAbove) { S.cur.win += 120; S.cur.prepended = true; paintConv(); }      // already here, just not drawn yet
        else if (S.cur.more) older();
      }
    }, {passive: true});
    wireComposer();
  }
  function composerHTML(draft) {
    const ctx = S.edit ? {ic: I.pen, t: "ویرایش پیام", s: S.edit.text || ""} : S.reply ? {ic: I.reply, t: `پاسخ به ${S.reply.from === S.me ? "خودت" : name(S.reply.from)}`, s: S.reply.text || (S.reply.voice ? "🎤 پیام صوتی" : "")} : null;
    const val = S.edit ? S.edit.text || "" : draft || "";
    return `${ctx ? `<div class="rc-ctx">${ctx.ic}<div><b>${esc(ctx.t)}</b><span>${esc(ctx.s)}</span></div><button data-act="ctx-x" aria-label="لغو">${I.x}</button></div>` : ""}
      <div class="rc-row2"><textarea class="rc-ta" rows="1" placeholder="پیام" dir="auto" enterkeyhint="${FINE() ? "send" : "enter"}">${esc(val)}</textarea>
      <button class="rc-sb${val.trim() || S.edit ? " send" : ""}" data-act="${val.trim() || S.edit ? "send" : "mic"}" aria-label="${val.trim() || S.edit ? "فرستادن" : "ضبط صدا"}">${val.trim() || S.edit ? I.send : I.mic}</button></div>`;
  }
  function repaintComposer(keepFocus) {
    const box = $(".rc-cpi", root); if (!box || !S.cur || !S.cur.member || S.cur.locked) return;
    const ta0 = $(".rc-ta", root), draft = ta0 ? ta0.value : "";
    box.innerHTML = composerHTML(S.edit ? "" : draft);
    wireComposer();
    if (keepFocus) { const ta = $(".rc-ta", root); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }
  }
  let lastTyping = 0;
  function wireComposer() {
    const ta = $(".rc-ta", root); if (!ta) return;
    const grow = () => { ta.style.height = "auto"; ta.style.height = Math.min(150, ta.scrollHeight + 2) + "px"; };
    grow();
    ta.addEventListener("input", () => {
      grow(); atCheck(ta);
      if (!ta.value.trim() && lastTyping && Date.now() - lastTyping < 6000 && S.cur) { lastTyping = 0; api("/typing", {cid: S.cur.cid, stop: true}).catch(() => {}); }
      const b = $(".rc-sb", root), has = !!ta.value.trim() || !!S.edit;
      if (b.classList.contains("send") !== has) { b.classList.toggle("send", has); b.dataset.act = has ? "send" : "mic"; b.innerHTML = has ? I.send : I.mic; b.setAttribute("aria-label", has ? "فرستادن" : "ضبط صدا"); }
      if (ta.value.trim() && Date.now() - lastTyping > 3000 && S.cur && !S.edit) { lastTyping = Date.now(); api("/typing", {cid: S.cur.cid}).catch(() => {}); }
      const m = $(".rc-msgs", root); if (m && m._stick) m.scrollTop = m.scrollHeight;
    });
    ta.addEventListener("keydown", e => {
      if (AT) {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); AT.i = (AT.i + (e.key === "ArrowDown" ? 1 : -1) + AT.list.length) % AT.list.length; paintAt(); return; }
        if ((e.key === "Enter" || e.key === "Tab") && !e.isComposing) { e.preventDefault(); atPick(AT.i); return; }
        if (e.key === "Escape") { e.preventDefault(); atClose(); return; }
      }
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing && FINE()) { e.preventDefault(); send(); }
      if (e.key === "Escape" && (S.reply || S.edit)) { e.preventDefault(); S.reply = S.edit = null; repaintComposer(true); }
      if (e.key === "ArrowUp" && !ta.value) {           // like Telegram desktop: ↑ edits your last message
        const mine = S.cur && [...S.cur.msgs].reverse().find(m => m.from === S.me && m.text);
        if (mine) { e.preventDefault(); startEdit(mine); }
      }
    });
    ta.addEventListener("focus", () => setTimeout(() => { const m = $(".rc-msgs", root); if (m && m._stick) m.scrollTop = m.scrollHeight; }, 250));
    ta.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== ta) atClose(); }, 150));
    const sb = $(".rc-sb", root);
    if (sb) sb.addEventListener("pointerdown", e => { if (sb.dataset.act === "mic") holdStart(e); });
  }

  function merge(list) {
    if (!S.cur || !list || !list.length) return 0;
    let added = 0;
    for (const m of list) {
      const i = S.cur.msgs.findIndex(x => x.id === m.id);
      if (m.del) { if (i >= 0) S.cur.msgs.splice(i, 1); continue; }
      if (i >= 0) S.cur.msgs[i] = m;
      else { S.cur.msgs.push(m); if (m.from !== S.me) added++; }
    }
    S.cur.msgs.sort((a, b) => a.at < b.at ? -1 : a.at > b.at ? 1 : 0);
    const m = $(".rc-msgs", root);
    if (added && m && !m._stick) S.cur.newBelow += added;
    return added;
  }
  function seenBy(m) {
    const r = S.cur.reads || {};
    return Object.keys(r).some(u => u !== S.me && r[u] >= m.at);
  }
  function rxHTML(m) {
    const re = m.re || {}, ks = Object.keys(re).filter(k => re[k] && re[k].length);
    if (!ks.length) return "";
    return `<div class="rc-rxs">${ks.map(k => `<button class="rc-rx${re[k].includes(S.me) ? " me" : ""}${S.cur.popRx === m.id + k ? " pop" : ""}" data-rx="${esc(k)}" title="${esc(re[k].map(u => u === S.me ? "تو" : name(u)).join("، "))}" aria-label="${esc(k)} ${FA(re[k].length)}">${k}${re[k].length > 1 || S.cur.cid.startsWith("g:") ? ` ${FA(re[k].length)}` : ""}</button>`).join("")}<span class="rc-sp"></span></div>`;
  }
  function bubble(m, prev, next, group, fresh) {
    const out = m.from === S.me, p = pend.get(m.id);
    const uh = m.voice && !p && (out ? !(m.heard || []).length : S.cur.member && !(m.heard || []).includes(S.me));
    const first = !prev || prev.from !== m.from || dayKey(prev.at) !== dayKey(m.at) || pd(m.at) - pd(prev.at) > 6e5;
    const last = !next || next.from !== m.from || dayKey(next.at) !== dayKey(m.at) || pd(next.at) - pd(m.at) > 6e5;
    const showName = group && !out && first;
    const vo = m.voice ? (window.RitmVoice ? RitmVoice.player(m.voice, p && p.url ? p.url : O.base + "/voice/" + m.voice.id) : "") : "";
    const tick = out ? (p ? (p.failed && !p.net ? I.bang : I.clock) : seenBy(m) ? I.t2 : I.t1) : "";
    const seen = out && !p && seenBy(m);
    const q = m.reply ? `<button class="rc-q" data-goto="${esc(m.reply.id)}"><b>${esc(m.reply.from === S.me ? "خودت" : nameOf(m.reply))}</b><span>${esc(m.reply.text || (m.reply.voice ? "🎤 پیام صوتی" : ""))}</span></button>` : "";
    const fw = m.fwd ? `<div class="rc-fw">${I.fwd}<span>هدایت‌شده از ${esc(m.fwd.from === S.me ? "تو" : nameOf(m.fwd))}</span></div>` : "";
    const rx = rxHTML(m);
    const fl = S.cur.flash && S.cur.flash.id === m.id && Date.now() < S.cur.flash.until;
    return `<div class="rc-m ${out ? "mo" : "mi"}${first ? " mf" : ""}${last ? " ml" : ""}${fresh ? " rc-new" : ""}${fl ? " flash" : ""}" data-id="${esc(m.id)}">
      ${group && !out ? `<span class="rc-avs">${last ? avatar(m.from, nameOf(m), "xs") : ""}</span>` : ""}
      <div class="rc-b${m.edited ? " ed" : ""}${vo ? " vo" : ""}${m.text ? " tx" : ""}${uh ? " uh" : ""}${rx ? " rx" : ""}">${showName ? `<div class="rc-n" style="color:${hue(m.from)}">${esc(nameOf(m))}</div>` : ""}${fw}${q}${vo}
        ${m.text ? `<div class="rc-t" dir="auto">${linkify(m.text)}<span class="rc-sp"></span></div>` : ""}${rx}
        <span class="rc-meta${seen ? " seen" : ""}"><span>${m.edited ? "ویرایش‌شده " : ""}${hm(m.at)}</span>${tick}</span>
        ${p && p.failed ? (p.net ? `<span class="rc-fail" style="color:var(--muted)">منتظر اینترنت…</span>` : `<button class="rc-fail" data-retry="${esc(m.id)}">فرستاده نشد — دوباره</button>`) : ""}</div></div>`;
  }
  function paintConv(toBottom) {
    if (!S.cur) return;
    const box = $(".rc-conv .rc-in", root), m = $(".rc-msgs", root); if (!box || !m) return;
    const stick = toBottom || m._stick, oldH = m.scrollHeight, oldTop = m.scrollTop;
    const group = !S.cur.cid.startsWith("d:") || !S.cur.member;
    const full = S.cur.msgs.concat([...pend.values()].filter(p => p.cid === S.cur.cid && !S.cur.msgs.some(x => x.id === p.id)));
    const start = Math.max(0, full.length - S.cur.win), all = start ? full.slice(start) : full;     // long histories: draw only what is near
    S.cur.hiddenAbove = start;
    const firstPaint = !S.cur.shown.size;
    let h = S.cur.more || start ? `<button class="rc-more" data-act="older">پیام‌های قبلی</button>` : "";
    if (S.cur.loading) h += "";
    else if (!all.length) h += `<div class="rc-hint">${S.cur.member && !S.cur.locked ? "هنوز پیامی این‌جا نیست.<br>اولین پیام رو بفرست 👋" : S.cur.locked ? "هنوز پیامی این‌جا نیست." : "پیامی نیست."}</div>`;
    let lastDay = "", unreadMark = S.cur.fresh && S.cur.myRead !== undefined;
    all.forEach((x, i) => {
      if (dayKey(x.at) !== lastDay) { lastDay = dayKey(x.at); h += `<div class="rc-day">${esc(dayLabel(lastDay))}</div>`; }
      if (x.id === S.cur.unrId) h += `<div class="rc-unr">پیام‌های تازه</div>`;
      h += bubble(x, all[i - 1], all[i + 1], group, !firstPaint && !S.cur.shown.has(x.id) && !S.cur.prepended);
      S.cur.shown.add(x.id);
    });
    S.cur.popRx = null;
    if (S.cur.prepended && !S.cur.anchor) {
      const first = [...box.querySelectorAll(".rc-m")].find(e => e.offsetTop + e.offsetHeight > m.scrollTop);
      if (first) S.cur.anchor = {id: first.dataset.id, off: first.offsetTop - m.scrollTop};
    }
    const keep = new Map([...box.querySelectorAll(".vn[data-vn]")].filter(v => v._a).map(v => [v.dataset.vn, v]));
    box.innerHTML = h;
    keep.forEach((old, url) => { const n = box.querySelector(`.vn[data-vn="${CSS.escape ? CSS.escape(url) : url}"]`); if (n) n.replaceWith(old); });
    if (stick) { m.scrollTop = m.scrollHeight; m._stick = true; }
    else if (S.cur.prepended && S.cur.anchor) {        // keep the message under the eye exactly where it was
      const el = box.querySelector(`.rc-m[data-id="${CSS.escape(S.cur.anchor.id)}"]`);
      if (el) m.scrollTop = el.offsetTop - S.cur.anchor.off;
      S.cur.prepended = false; S.cur.anchor = null;
    }
    else if (S.cur.prepended) { m.scrollTop = oldTop + (m.scrollHeight - oldH); S.cur.prepended = false; }
    const d = $(".rc-down", root);
    if (d) { $("i", d).textContent = S.cur.newBelow ? FA(S.cur.newBelow) : ""; if (S.cur.newBelow) d.classList.add("on"); }
    if (unreadMark) S.cur.fresh = false;
    if (stick) markRead();
  }
  /* ---------------------------------------------------------------- strips: pinned message · now playing */
  function paintStrips() {
    const box = $(".rc-conv .rc-strips", root); if (!box || !S.cur) return;
    const p = S.cur.pin, np = S.np;
    let h = "";
    if (np) {
      const pl = window.RitmVoice && RitmVoice.current() === np.el, r = window.RitmVoice ? RitmVoice.rate() : 1;
      h += `<div class="rc-strip rc-np"><button class="ic" data-act="np-pp" aria-label="${pl ? "توقف" : "پخش"}">${pl ? I.pause : I.play}</button>
        <div class="tx" data-goto="${esc(np.id)}"><b>${esc(np.who)}</b><span>🎤 پیام صوتی</span></div>
        <button class="spd${r !== 1 ? " on" : ""}" data-act="np-rate" dir="ltr" aria-label="سرعت پخش">${FA(String(r))}×</button>
        <button class="x" data-act="np-x" aria-label="بستن">${I.x}</button></div>`;
    }
    if (p) {
      h += `<div class="rc-strip rc-pin"><span class="ic">${I.pin}</span><div class="tx" data-goto="${esc(p.id)}"><b>پیام سنجاق‌شده</b><span>${esc(p.text || (p.voice ? "🎤 پیام صوتی" : ""))}</span></div>
        ${S.cur.member ? `<button class="x" data-act="unpin" aria-label="برداشتن سنجاق">${I.x}</button>` : ""}</div>`;
    }
    if (box._h !== h) { box._h = h; box.innerHTML = h; }       // same content → leave it (a tap in flight still lands)
  }
  function nowPlaying(el, on) {
    if (!el) { if (S.np) { S.np = null; paintStrips(); } return; }
    const row = el.closest(".rc-m"), m = row && findMsg(row.dataset.id);
    if (!m) return;
    S.np = {el, id: m.id, who: m.from === S.me ? "تو" : nameOf(m)};
    paintStrips();
    if (on && S.cur && S.cur.member && m.from !== S.me && !(m.heard || []).includes(S.me) && !pend.has(m.id)) {      // «heard»: the dot goes away for both sides
      m.heard = (m.heard || []).concat(S.me);
      const b = row.querySelector(".rc-b"); if (b) b.classList.remove("uh");
      api("/heard", {cid: S.cur.cid, id: m.id}).catch(() => {});
    }
  }
  function playNext(el) {       // one voice ends → the next voice below starts, like Telegram
    const rows = [...root.querySelectorAll(".rc-conv .rc-m")], i = rows.indexOf(el.closest(".rc-m"));
    const nx = rows.slice(i + 1).map(r => r.querySelector(".vn[data-vn]")).find(Boolean);
    if (nx && window.RitmVoice) { RitmVoice.play(nx); const r = nx.closest(".rc-m"); if (r && r.getBoundingClientRect) r.scrollIntoView({block: "nearest", behavior: "smooth"}); }
    else nowPlaying(null);
  }
  /* ---------------------------------------------------------------- jump to a message (reply, pin, search) */
  async function jumpTo(id) {
    if (!S.cur) return;
    const c = S.cur, find = () => root.querySelector(`.rc-conv .rc-m[data-id="${CSS.escape(id)}"]`);
    let el = find();
    if (!el) {
      const i = c.msgs.findIndex(m => m.id === id);
      if (i >= 0) { c.win = Math.max(c.win, c.msgs.length - i + 30); paintConv(); el = find(); }
      else {
        try {
          const r = await api(`/conv?cid=${encodeURIComponent(c.cid)}&around=${encodeURIComponent(id)}`);
          if (S.cur !== c) return;
          if (r.msgs.some(m => m.id === id)) {
            const keep = c.msgs.filter(m => !r.msgs.some(x => x.id === m.id) && m.at > (r.msgs[r.msgs.length - 1] || {}).at);
            c.msgs = r.msgs.concat(keep); c.more = r.more; c.win = Math.max(200, c.msgs.length);
            const mm = $(".rc-msgs", root); if (mm) mm._stick = false;
            paintConv(); el = find();
          }
        } catch (_) {}
      }
    }
    if (!el) { toast("این پیام دیگه نیست"); return; }
    const m = $(".rc-msgs", root); if (m) m._stick = false;
    el.scrollIntoView({block: "center", behavior: "smooth"});
    c.flash = {id, until: Date.now() + 1300};       // survives a repaint that lands meanwhile
    el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash");
    setTimeout(() => { const e2 = find(); if (e2) e2.classList.remove("flash"); }, 1300);
  }
  /* ---------------------------------------------------------------- search inside one conversation */
  function convSearch() { if (!S.cur) return; S.cs = {q: "", hits: [], i: 0, done: false}; paintHead(); }
  function csClose() { S.cs = null; paintHead(); }
  let csT = 0;
  function csRun() {
    clearTimeout(csT);
    const cs = S.cs, q = cs.q.trim(); cs.done = false;
    if (q.length < 2) { cs.hits = []; paintHead(); return; }
    csT = setTimeout(async () => {
      try {
        const r = await api(`/search?cid=${encodeURIComponent(S.cur.cid)}&q=${encodeURIComponent(q)}`);
        if (S.cs !== cs || cs.q.trim() !== q) return;
        cs.hits = r.hits; cs.i = 0; cs.done = true; S.hitsQ = q; paintHead();
        if (cs.hits.length) jumpTo(cs.hits[0].id);
      } catch (_) {}
    }, 280);
  }
  function csStep(d) {
    const cs = S.cs; if (!cs || !cs.hits.length) return;
    cs.i = Math.max(0, Math.min(cs.hits.length - 1, cs.i + d));    // hits are newest first: «up» = older
    paintHead(); jumpTo(cs.hits[cs.i].id);
  }
  async function closeNotes(cid) {      // opening a conversation clears its notifications on this phone
    try {
      if (!("serviceWorker" in navigator)) return;
      const reg = O.sw ? await navigator.serviceWorker.getRegistration(O.swScope) : await navigator.serviceWorker.getRegistration();
      if (!reg || !reg.getNotifications) return;
      (await reg.getNotifications({tag: "chat:" + cid})).forEach(n => n.close());
    } catch (_) {}
  }
  let readT = 0;
  function markRead() {
    if (!S.cur || !S.cur.member || document.hidden || !S.open) return;
    const last = [...S.cur.msgs].reverse().find(m => m.from !== S.me);
    if (!last || (S.cur.myRead && S.cur.myRead >= last.at)) return;
    clearTimeout(readT);
    readT = setTimeout(() => {
      if (!S.cur) return;
      S.cur.myRead = last.at;
      const c = conv(S.cur.cid); if (c && c.unread) { S.unread = Math.max(0, S.unread - c.unread); c.unread = 0; badge(); paintList(); }
      api("/read", {cid: S.cur.cid, at: last.at}).catch(() => {});
    }, 250);
  }
  async function older() {
    const c = S.cur; if (!c || !c.msgs.length) return;
    c.loadingMore = true;
    try {
      const r = await api(`/conv?cid=${encodeURIComponent(c.cid)}&before=${encodeURIComponent(c.msgs[0].id)}`);
      if (S.cur !== c) return;
      c.msgs = r.msgs.filter(x => !c.msgs.some(y => y.id === x.id)).concat(c.msgs); c.more = r.more; c.prepended = true;
      const m = $(".rc-msgs", root); if (m) m._stick = false;
      paintConv();
    } catch (_) {}
    c.loadingMore = false;
  }

  /* ---------------------------------------------------------------- sending */
  async function send() {
    const ta = $(".rc-ta", root); if (!ta || !S.cur) return;
    const text = ta.value.trim();
    if (S.edit) {
      const ed = S.edit;
      if (!text && !ed.voice) return;
      S.edit = null; ta.value = ""; repaintComposer(true);
      try { const r = await api("/edit", {cid: S.cur.cid, id: ed.id, text}); merge([r.msg]); paintConv(); } catch (e) { toast(e.message); }
      return;
    }
    if (!text) return;
    lastTyping = 0;
    const rep = S.reply; S.reply = null;
    ta.value = ""; try { localStorage.removeItem(draftKey(S.cur.cid)); } catch (_) {}
    repaintComposer(true);
    await post({text, reply_to: rep && rep.id, _rep: rep, mentions: mentionsIn(text)});
  }
  async function post(o) {
    const cid = S.cur.cid, tid = "tmp" + Math.random().toString(36).slice(2, 10);
    const now = new Date(), iso = new Date(now - now.getTimezoneOffset() * 6e4).toISOString().slice(0, 23);
    const tmp = {id: tid, cid, from: S.me, name: name(S.me), at: iso, text: o.text || undefined, voice: o.voiceTmp || undefined, url: o.url,
                 reply: o._rep ? {id: o._rep.id, from: o._rep.from, name: o._rep.name, text: (o._rep.text || "").slice(0, 140), voice: !!o._rep.voice} : undefined, body: o};
    pend.set(tid, tmp);
    const m = $(".rc-msgs", root); if (m) m._stick = true;
    paintConv(true);
    try {
      if (o.blob) {
        const up = await fetch(O.base + "/voice?dur=" + encodeURIComponent(o.dur.toFixed(1)), {method: "POST", body: o.blob, headers: {"Content-Type": o.blob.type || "audio/webm"}, credentials: "same-origin"});
        const ud = await up.json().catch(() => ({}));
        if (!up.ok) throw new Error(ud.error || "صدا فرستاده نشد؛ دوباره امتحان کنین.");
        o.voice = {id: ud.id, dur: ud.dur}; delete o.blob;
      }
      const r = await api("/send", {cid, text: o.text || "", voice: o.voice || null, reply_to: o.reply_to || null, mentions: o.mentions || []});
      pend.delete(tid);
      if (S.cur && S.cur.cid === cid) S.cur.shown.add(r.msg.id);
      setTimeout(maybeAskPush, 900);
      if (S.cur && S.cur.cid === cid) {
        if (o.url) {     // keep playing from the local copy: no second download
          const el = root.querySelector(`.rc-m[data-id="${tid}"] .vn`); if (el) el.dataset.vn = O.base + "/voice/" + r.msg.voice.id;
        }
        merge([r.msg]); S.cur.v = Math.max(S.cur.v, r.msg.v || 0); paintConv();
      }
      const c = conv(cid);
      if (c) { c.last = {id: r.msg.id, from: S.me, at: r.msg.at, text: r.msg.text || "", voice: !!r.msg.voice}; c.seen = false; }
      else S.convs.unshift({id: cid, kind: cid.startsWith("d:") ? "dm" : "group", members: S.cur ? S.cur.members : [], mine: true, unread: 0, title: S.cur ? S.cur.title : "",
                            other: cid.startsWith("d:") ? cid.slice(2).split("|").find(x => x !== S.me) : undefined, last: {id: r.msg.id, from: S.me, at: r.msg.at, text: r.msg.text || "", voice: !!r.msg.voice}});
      S.convs.sort((a, b) => ((b.last || {}).at || "").localeCompare((a.last || {}).at || ""));
      paintList();
    } catch (e) {
      tmp.failed = true; tmp.err = e.message; tmp.net = !!e.net;
      if (S.cur && S.cur.cid === cid) paintConv();
      if (e.net) { if (S.net) { S.net = false; netPaint(); } kick(); } else toast(e.message);
    }
  }
  function retry(tid) {
    const t = pend.get(tid); if (!t) return;
    pend.delete(tid);
    post(t.body);
  }

  /* ---------------------------------------------------------------- voice */
  let REC = null;
  function pickMime() {
    if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) return "";
    return ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"].find(m => { try { return MediaRecorder.isTypeSupported(m); } catch (_) { return false; } }) || "";
  }
  let RSTART = false, HOLD = null;
  /* the mic like Telegram: hold to talk and let go to send (slide toward the text to cancel, up to lock) — or just tap it for hands-free */
  function holdStart(e) {
    if (REC || HOLD || RSTART || (e.pointerType === "mouse" && e.button !== 0)) return;
    const H = HOLD = {x: e.clientX, y: e.clientY, t: Date.now(), up: false};
    const mv = ev => {
      if (!REC || !REC.held || HOLD !== H) return;
      const dx = ev.clientX - H.x, dy = ev.clientY - H.y, hint = $(".rc-rec .hold", root);
      if (hint) hint.style.transform = `translateX(${Math.max(0, Math.min(60, dx * .5))}px)`;
      if (dx > 110) { off(); HOLD = null; stopRec(true); try { navigator.vibrate && navigator.vibrate(15); } catch (_) {} }
      else if (dy < -80) { off(); HOLD = null; REC.held = false; const r = $(".rc-rec", root); if (r) r.classList.remove("held"); try { navigator.vibrate && navigator.vibrate(8); } catch (_) {} }
    };
    const up = () => {
      off(); H.up = true;
      if (HOLD !== H) return;
      HOLD = null;
      if (REC && REC.held) {
        if (Date.now() - H.t > 450) stopRec(false);
        else { REC.held = false; const r = $(".rc-rec", root); if (r) r.classList.remove("held"); }     // it was a tap: stay recording, hands-free
      }
    };
    const off = () => { removeEventListener("pointermove", mv); removeEventListener("pointerup", up); removeEventListener("pointercancel", up); };
    addEventListener("pointermove", mv); addEventListener("pointerup", up); addEventListener("pointercancel", up);
    startRec().then(() => {
      if (HOLD !== H) return;
      if (!REC) { HOLD = null; off(); return; }
      if (!H.up && Date.now() - H.t < 1500) { REC.held = true; const r = $(".rc-rec", root); if (r) r.classList.add("held"); }
    });
  }
  async function startRec() {
    if (REC || RSTART) return;
    RSTART = true;
    try { await startRec2(); } finally { RSTART = false; }
  }
  async function startRec2() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) { toast("ضبط صدا در این مرورگر ممکن نیست؛ بنویس."); return; }
    let stream;
    try { stream = window.RitmVoice && RitmVoice.mic ? await RitmVoice.mic() : await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1}}); }
    catch (e) { toast(e && e.name === "NotAllowedError" ? "اجازه میکروفون داده نشد؛ از تنظیمات مرورگر روشنش کن." : "میکروفون پیدا نشد."); return; }
    try { window.RitmVoice && RitmVoice.stop(); } catch (_) {}
    const mime = pickMime();
    if (AC && AC.state === "running") try { AC.suspend(); } catch (_) {}     // no second audio engine while the mic is open (iPhone)
    let mr; try { mr = new MediaRecorder(stream, window.RitmVoice && RitmVoice.recOpts ? RitmVoice.recOpts(mime) : {...(mime ? {mimeType: mime} : {}), audioBitsPerSecond: /mp4/.test(mime) ? 96000 : 64000}); } catch (_) { mr = new MediaRecorder(stream); }
    const chunks = [];
    mr.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
    mr.start(1000);
    if (!S.cur) { stream.getTracks().forEach(t => t.stop()); return; }
    REC = {mr, stream, chunks, t0: Date.now(), timer: 0, raf: 0, ac: null, cid: S.cur.cid, rep: S.reply, held: false};
    const box = $(".rc-cpi", root);
    box.innerHTML = `<div class="rc-rec"><button class="del" data-act="rec-x" aria-label="حذف">${I.trash}</button><span class="dot"></span><span class="tm">${FA("0:00")}</span>
      <span class="lv" aria-hidden="true">${"<i></i>".repeat(30)}</span><span class="hold">برای لغو به راست بکش →</span>
      <span class="lk">${I.lock}</span><span class="hm">${I.mic}</span><button class="ok" data-act="rec-send" aria-label="فرستادن">${I.send}</button></div>`;
    const recTell = () => { if (REC && S.cur && S.cur.member) api("/typing", {cid: REC.cid, kind: "v"}).catch(() => {}); };
    recTell(); REC.tell = setInterval(recTell, 3500);
    try { navigator.vibrate && navigator.vibrate(12); } catch (_) {}
    const tm = $(".rc-rec .tm", box);
    REC.timer = setInterval(() => { const s = (Date.now() - REC.t0) / 1000; tm.textContent = RitmVoice ? RitmVoice.clock(s) : FA(Math.round(s)); if (s >= 300) stopRec(false); }, 250);
    try {
      const ac = REC.ac = window.RitmVoice && RitmVoice.meterCtx ? RitmVoice.meterCtx(stream) : new (window.AudioContext || window.webkitAudioContext)(), an = ac.createAnalyser(); ac.createMediaStreamSource(stream).connect(an); an.fftSize = 64;
      const buf = new Uint8Array(an.frequencyBinCount), lv = [...box.querySelectorAll(".lv i")], hist = new Array(lv.length).fill(.12); let last = 0;
      const step = t => { if (!REC) return; REC.raf = requestAnimationFrame(step); if (t - last < 70) return; last = t; an.getByteTimeDomainData(buf);
        let pk = 0; for (const v of buf) pk = Math.max(pk, Math.abs(v - 128)); hist.push(Math.min(1, .12 + pk / 70)); hist.shift(); lv.forEach((b, i) => b.style.height = Math.round(hist[i] * 100) + "%"); };
      REC.raf = requestAnimationFrame(step);
    } catch (_) {}
  }
  function stopRec(cancel) {
    const R = REC; if (!R) return;
    REC = null;
    clearInterval(R.timer); clearInterval(R.tell); cancelAnimationFrame(R.raf);
    api("/typing", {cid: R.cid, stop: true}).catch(() => {});
    const fin = () => { R.stream.getTracks().forEach(t => t.stop()); if (R.ac) try { R.ac.close(); } catch (_) {} if (AC && AC.state === "suspended") try { AC.resume(); } catch (_) {} };
    if (cancel) { try { R.mr.onstop = fin; R.mr.stop(); } catch (_) { fin(); } if (S.cur) repaintComposer(); return; }
    R.mr.onstop = () => {
      fin();
      const dur = Math.min(300, (Date.now() - R.t0) / 1000), blob = new Blob(R.chunks, {type: R.mr.mimeType || "audio/webm"});
      if (S.cur) repaintComposer();
      if (dur < 1 || blob.size < 600) { toast("خیلی کوتاه بود"); return; }
      if (!S.cur || S.cur.cid !== R.cid) return;
      const url = URL.createObjectURL(blob);
      S.reply = null; if (S.cur) repaintComposer();
      post({blob, dur, url, voiceTmp: {id: url, dur: Math.round(dur)}, reply_to: R.rep && R.rep.id, _rep: R.rep});
    };
    try { R.mr.stop(); } catch (_) { fin(); }
  }

  /* ---------------------------------------------------------------- menus */
  function dismiss() { root.querySelectorAll(".rc-scrim,.rc-menu,.rc-dlg").forEach(e => e.remove()); }
  function findMsg(id) { return S.cur && (S.cur.msgs.find(m => m.id === id) || pend.get(id)); }
  function popMenu(items, pt, anchor, onPick, top) {
    dismiss();
    const wrap = $(".rc-wrap", root), R = wrap.getBoundingClientRect();
    const sc = document.createElement("div"); sc.className = "rc-scrim"; sc.onclick = dismiss; wrap.appendChild(sc);
    const mn = document.createElement("div"); mn.className = "rc-menu" + (top ? " wide" : ""); mn.setAttribute("role", "menu");
    mn.innerHTML = (top || "") + items.map(([a, ic, t, cls]) => `<button data-m="${a}" class="${cls || ""}" role="menuitem">${ic}<span>${t}</span></button>`).join("");
    wrap.appendChild(mn);
    const ar = anchor.getBoundingClientRect();
    const x = (pt && pt.clientX != null ? pt.clientX : ar.left + 40) - R.left, y = (pt && pt.clientY != null ? pt.clientY : ar.top) - R.top;
    const w = mn.offsetWidth, h = mn.offsetHeight;
    mn.style.left = Math.max(8, Math.min(R.width - w - 8, x - w / 2)) + "px";
    mn.style.top = Math.max(8, Math.min(R.height - h - 8, y - 10)) + "px";
    try { navigator.vibrate && navigator.vibrate(8); } catch (_) {}
    const f = mn.querySelector("[data-m]"); if (f && FINE()) f.focus({preventScroll: true});
    mn.onkeydown = e => {
      const bs = [...mn.querySelectorAll("button")], i = bs.indexOf(document.activeElement);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); bs[(i + (e.key === "ArrowDown" ? 1 : -1) + bs.length) % bs.length].focus(); }
    };
    mn.onclick = e => { const b = e.target.closest("[data-m],[data-r]"); if (!b) return; dismiss(); onPick(b.dataset.m || "", b.dataset.r); };
  }
  function menuFor(row, pt) {
    if (!row || !S.cur) return;
    const m = findMsg(row.dataset.id); if (!m || pend.has(m.id)) return;
    const mine = m.from === S.me && S.cur.member, editable = mine && !m.fwd && (Date.now() - pd(m.at)) < 48 * 3600e3;
    const pinned = S.cur.pin && S.cur.pin.id === m.id, grp = !S.cur.cid.startsWith("d:");
    const items = [];
    if (S.cur.member) items.push(["reply", I.reply, "پاسخ"]);
    if (m.text) items.push(["copy", I.copy, "کپی متن"]);
    if (S.cur.member) items.push(["fwd", I.fwd, "هدایت"]);
    if (S.cur.member) items.push(pinned ? ["unpin", I.unpin, "برداشتن سنجاق"] : ["pin", I.pin, "سنجاق"]);
    if (editable && (m.text || m.voice)) items.push(["edit", I.pen, "ویرایش"]);
    if (mine && grp) items.push(["seen", I.eye, "دیده‌شده"]);
    if (mine) items.push(["del", I.trash, "حذف", "red"]);
    if (!items.length) return;
    const myR = Object.keys(m.re || {}).find(k => (m.re[k] || []).includes(S.me));
    const top = S.cur.member && !S.cur.locked ? `<div class="rc-rbar" role="group" aria-label="واکنش">${S.reacts.map(e => `<button data-r="${e}" class="${e === myR ? "me" : ""}" aria-label="${e}">${e}</button>`).join("")}</div>` : "";
    row.classList.add("flash"); setTimeout(() => row.classList.remove("flash"), 900);
    popMenu(items, pt, row, async (a, r) => {
      if (r) return react(m, r);
      if (a === "reply") { S.edit = null; S.reply = m; repaintComposer(true); }
      else if (a === "copy") { try { await navigator.clipboard.writeText(m.text); toast("کپی شد"); } catch (_) { toast("کپی نشد"); } }
      else if (a === "edit") startEdit(m);
      else if (a === "del") confirmDel(m);
      else if (a === "fwd") forward(m);
      else if (a === "pin" || a === "unpin") pinMsg(a === "pin" ? m : null);
      else if (a === "seen") seenList(m);
    }, top);
  }
  function rowMenu(row, pt) {
    const c = conv(row.dataset.open); if (!c || !c.mine) return;
    popMenu([c.pinned ? ["unpin", I.unpin, "برداشتن از بالای فهرست"] : ["pin", I.pin, "سنجاق بالای فهرست"],
             c.muted ? ["unmute", I.bell, "روشن کردن اعلان"] : ["mute", I.mute, "بی‌صدا"]], pt, row,
      a => setPref(c, a === "pin" ? {pin: true} : a === "unpin" ? {pin: false} : {mute: a === "mute"}));
  }
  async function setPref(c, ch) {
    const old = {pinned: c.pinned, muted: c.muted};
    if ("pin" in ch) c.pinned = ch.pin;
    if ("mute" in ch) c.muted = ch.mute;
    paintList(); if (S.info) refreshInfo();
    try {
      await api("/prefs", Object.assign({cid: c.id}, ch));
      toast("pin" in ch ? (ch.pin ? "بالای فهرست ماند" : "از بالای فهرست برداشته شد") : (ch.mute ? "بی‌صدا شد؛ اعلانی نمیاد مگر اسمت رو بیاورند" : "اعلان روشن شد"));
      await refresh();
    } catch (e) { Object.assign(c, old); paintList(); toast(e.message); }
  }
  async function react(m, e) {
    if (!S.cur || !S.cur.member) return;
    const re = JSON.parse(JSON.stringify(m.re || {})), had = Object.keys(re).find(k => re[k].includes(S.me));
    Object.keys(re).forEach(k => { re[k] = re[k].filter(u => u !== S.me); if (!re[k].length) delete re[k]; });
    if (e !== had) (re[e] = re[e] || []).push(S.me);
    const old = m.re; m.re = re; S.cur.popRx = e !== had ? m.id + e : null; paintConv();
    try { navigator.vibrate && navigator.vibrate(6); } catch (_) {}
    try { const r = await api("/react", {cid: S.cur.cid, id: m.id, e}); merge([r.msg]); }
    catch (er) { m.re = old; paintConv(); toast(er.message); }
  }
  function quickReact(row) { const m = row && findMsg(row.dataset.id); if (m && !pend.has(m.id)) react(m, "❤️"); }
  async function pinMsg(m) {
    const c = S.cur, old = c.pin;
    c.pin = m ? {id: m.id, from: m.from, name: m.name, text: (m.text || "").slice(0, 200), voice: !!m.voice} : null; paintStrips();
    try { await api("/pin", {cid: c.cid, id: m ? m.id : ""}); toast(m ? "سنجاق شد؛ بالای گفتگو می‌مونه" : "سنجاق برداشته شد"); }
    catch (e) { c.pin = old; paintStrips(); toast(e.message); }
  }
  function sheet(html, cls) {
    dismiss();
    const wrap = $(".rc-wrap", root);
    const sc = document.createElement("div"); sc.className = "rc-scrim"; sc.onclick = dismiss; wrap.appendChild(sc);
    const d = document.createElement("div"); d.className = "rc-dlg " + (cls || ""); d.setAttribute("role", "dialog"); d.innerHTML = html;
    wrap.appendChild(d);
    return d;
  }
  /* my profile: everyone puts up their own photo; the title next to the name is the manager's to set */
  /* ---- photo editor: what you see in the circle is exactly what gets saved (square 512 JPEG) */
  function editPhoto(file) {
    return new Promise(resolve => {
      const img = new Image(), url = URL.createObjectURL(file);
      img.onerror = () => { URL.revokeObjectURL(url); toast("این فایل عکس نیست؛ یک عکس دیگه انتخاب کن."); resolve(null); };
      img.onload = () => { if (!img.naturalWidth) { img.onerror(); return; } open(); };
      img.src = url;
      const SV = (d, w) => `<svg viewBox="0 0 24 24"${w ? ` style="stroke-width:${w}"` : ""}><path d="${d}"/></svg>`;
      const ADJ = [["b", "روشنایی"], ["c", "کنتراست"], ["s", "رنگ"], ["w", "گرما"]];
      let el, cv, g, ring, st, D = 0, W0 = 0, H0 = 0, raf = 0;
      const A = {k: 1, x: 0, y: 0, rot: 0, flip: 1, b: 0, c: 0, s: 0, w: 0};
      const dims = () => A.rot % 180 ? [img.naturalHeight, img.naturalWidth] : [img.naturalWidth, img.naturalHeight];
      const base = () => { const [w, h] = dims(); return D / Math.min(w, h); };
      function clamp() {
        A.k = Math.min(8, Math.max(1, A.k));
        const [w, h] = dims(), f = base() * A.k, mx = Math.max(0, (w * f - D) / 2), my = Math.max(0, (h * f - D) / 2);
        A.x = Math.min(mx, Math.max(-mx, A.x)); A.y = Math.min(my, Math.max(-my, A.y));
      }
      function paint() { if (!raf) raf = requestAnimationFrame(draw); }
      function place(ctx, cx, cy, q) {               // q: output px per screen px
        ctx.save();
        ctx.translate(cx + A.x * q, cy + A.y * q);
        ctx.scale(A.flip, 1);                        // the mirror is left↔right on the screen, whatever the rotation
        ctx.rotate(A.rot * Math.PI / 180);
        const f = base() * A.k * q;
        ctx.scale(f, f);
        ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = "high";
        ctx.drawImage(img, -img.naturalWidth / 2, -img.naturalHeight / 2);
        ctx.restore();
      }
      function tone(ctx, w, h) {                     // light & colour, pixel by pixel (same math for preview and save)
        if (!(A.b || A.c || A.s || A.w)) return;
        const id = ctx.getImageData(0, 0, w, h), d = id.data;
        const br = A.b * 0.7, ct = 1 + A.c * 0.6, sa = 1 + A.s, wa = A.w * 28;
        for (let i = 0; i < d.length; i += 4) {
          if (!d[i + 3]) continue;                   // outside the photo (the stage's own black) stays as it is
          let r = d[i], gg = d[i + 1], b = d[i + 2];
          if (br) { const t = br > 0 ? 255 : 0, a = Math.abs(br) * 0.55; r += (t - r) * a; gg += (t - gg) * a; b += (t - b) * a; }
          if (ct !== 1) { r = (r - 128) * ct + 128; gg = (gg - 128) * ct + 128; b = (b - 128) * ct + 128; }
          if (sa !== 1) { const y = 0.299 * r + 0.587 * gg + 0.114 * b; r = y + (r - y) * sa; gg = y + (gg - y) * sa; b = y + (b - y) * sa; }
          if (wa) { r += wa; b -= wa; gg += wa * 0.15; }
          d[i] = r; d[i + 1] = gg; d[i + 2] = b;
        }
        ctx.putImageData(id, 0, 0);
      }
      function draw() {
        raf = 0;
        const dpr = Math.min(2, window.devicePixelRatio || 1);
        g.setTransform(1, 0, 0, 1, 0, 0);
        g.clearRect(0, 0, cv.width, cv.height);
        place(g, cv.width / 2, cv.height / 2, dpr);
        tone(g, cv.width, cv.height);
        const z = $(".rc-pe-zoom", el); if (z && document.activeElement !== z) z.value = String(Math.round(Math.log(A.k) / Math.log(8) * 100));
        $("[data-e=reset]", el).disabled = A.k === 1 && !A.x && !A.y && !A.rot && A.flip === 1 && !A.b && !A.c && !A.s && !A.w;
      }
      function layout() {
        const r = st.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
        if (!r.width || !r.height) return;
        const oldD = D;
        cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.height * dpr);
        W0 = r.width; H0 = r.height;
        D = Math.max(120, Math.min(r.width, r.height) - 36);
        if (oldD) { A.x *= D / oldD; A.y *= D / oldD; }
        Object.assign(ring.style, {width: D + "px", height: D + "px", marginLeft: -D / 2 + "px", marginTop: -D / 2 + "px"});
        clamp(); paint();
      }
      function zoomAt(k, px, py) {                    // keep the point under (px, py) — relative to the stage centre — still
        const r = Math.min(8, Math.max(1, k)) / A.k;
        A.x = px - (px - A.x) * r; A.y = py - (py - A.y) * r; A.k *= r; clamp(); paint();
      }
      function close(blob) {
        cancelAnimationFrame(raf); removeEventListener("resize", layout); removeEventListener("keydown", key, true);
        el.remove(); URL.revokeObjectURL(url); resolve(blob);
      }
      function save() {
        const N = 512, oc = document.createElement("canvas"); oc.width = oc.height = N;
        const o = oc.getContext("2d");
        o.fillStyle = "#fff"; o.fillRect(0, 0, N, N);
        place(o, N / 2, N / 2, N / D);
        tone(o, N, N);
        const btn = $(".rc-pe-ok", el); btn.disabled = true;
        oc.toBlob(b => b ? close(b) : (btn.disabled = false, toast("این عکس ذخیره نشد.")), "image/jpeg", 0.88);
      }
      function key(e) {
        if (!el.isConnected) return;
        const t = e.target, inRange = t && t.type === "range";
        let hit = true;
        if (e.key === "Escape") close(null);
        else if (e.key === "Enter" && !(t && t.tagName === "BUTTON")) save();
        else if ((e.key === "+" || e.key === "=") && !inRange) zoomAt(A.k * 1.15, 0, 0);
        else if (e.key === "-" && !inRange) zoomAt(A.k / 1.15, 0, 0);
        else if (e.key.startsWith("Arrow") && !inRange) { const s = e.shiftKey ? 40 : 10;
          A.x += e.key === "ArrowLeft" ? s : e.key === "ArrowRight" ? -s : 0; A.y += e.key === "ArrowUp" ? s : e.key === "ArrowDown" ? -s : 0; clamp(); paint(); }
        else hit = false;
        if (hit || e.key === "Escape") { e.preventDefault(); e.stopPropagation(); }
      }
      function open() {
        el = document.createElement("div");
        el.className = "rc-pe"; el.dir = "rtl"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "ویرایش عکس");
        el.innerHTML = `<div class="rc-pe-top"><button data-e="x">انصراف</button><b>ویرایش عکس</b><button data-e="reset" disabled>بازنشانی</button></div>
          <div class="rc-pe-stage" aria-label="عکس رو بکشین تا جابه‌جا بشه؛ با دو انگشت یا چرخ موس بزرگ و کوچک کنین"><canvas></canvas><div class="rc-pe-ring"><div class="rc-pe-grid"></div></div></div>
          <div class="rc-pe-tools">
            <div class="rc-pe-tabs" role="tablist"><button class="on" data-tab="crop" role="tab">برش</button><button data-tab="adj" role="tab">نور و رنگ</button></div>
            <div class="rc-pe-pane" data-pane="crop">
              <div class="rc-pe-row" dir="ltr"><button class="rc-pe-ic" data-e="out" aria-label="کوچک‌تر">${SV("M5 12h14")}</button>
                <input type="range" class="rc-pe-zoom" min="0" max="100" value="0" aria-label="بزرگ‌نمایی"><button class="rc-pe-ic" data-e="in" aria-label="بزرگ‌تر">${SV("M12 5v14M5 12h14")}</button></div>
              <div class="rc-pe-acts"><button data-e="rot" aria-label="چرخاندن"><span class="rc-pe-ic">${SV("M4 4v6h6M4.6 15a8 8 0 1 0 1.9-8.3L4 10")}</span>چرخاندن</button>
                <button data-e="flip" aria-label="آینه"><span class="rc-pe-ic">${SV("M12 3v18M8 7 3 12l5 5V7zM16 7l5 5-5 5V7z")}</span>آینه</button></div>
            </div>
            <div class="rc-pe-pane" data-pane="adj" hidden>${ADJ.map(([k, n]) => `<label class="rc-pe-row"><span>${n}</span><input type="range" min="-100" max="100" value="0" data-a="${k}" aria-label="${n}"><em data-v="${k}" dir="ltr">۰</em></label>`).join("")}</div>
            <div class="rc-pe-bot"><button class="rc-pe-ok" data-e="ok">گذاشتن عکس</button></div>
          </div>`;
        root.appendChild(el);
        cv = $("canvas", el); g = cv.getContext("2d", {willReadFrequently: true}); ring = $(".rc-pe-ring", el); st = $(".rc-pe-stage", el);
        el.addEventListener("click", e => {
          e.stopPropagation();
          const b = e.target.closest("[data-e],[data-tab]"); if (!b) return;
          if (b.dataset.tab) {
            el.querySelectorAll("[data-tab]").forEach(x => x.classList.toggle("on", x === b));
            el.querySelectorAll("[data-pane]").forEach(p => { p.hidden = p.dataset.pane !== b.dataset.tab; });
            return;
          }
          const a = b.dataset.e;
          if (a === "x") close(null);
          else if (a === "ok") save();
          else if (a === "in") zoomAt(A.k * 1.25, 0, 0);
          else if (a === "out") zoomAt(A.k / 1.25, 0, 0);
          else if (a === "rot") { A.rot = (A.rot + (A.flip < 0 ? 90 : 270)) % 360; /* a quarter turn to the left, as seen */ [A.x, A.y] = [A.y, -A.x]; clamp(); paint(); }
          else if (a === "flip") { A.flip = -A.flip; A.x = -A.x; paint(); }
          else if (a === "reset") { Object.assign(A, {k: 1, x: 0, y: 0, rot: 0, flip: 1, b: 0, c: 0, s: 0, w: 0});
            el.querySelectorAll("[data-a]").forEach(r => { r.value = "0"; }); el.querySelectorAll("[data-v]").forEach(v => { v.textContent = "۰"; }); paint(); }
        });
        $(".rc-pe-zoom", el).addEventListener("input", e => zoomAt(Math.pow(8, +e.target.value / 100), 0, 0));
        el.querySelectorAll("[data-a]").forEach(r => r.addEventListener("input", () => {
          A[r.dataset.a] = +r.value / 100; $(`[data-v="${r.dataset.a}"]`, el).textContent = FA(r.value > 0 ? "+" + r.value : r.value); paint();
        }));
        // drag with one finger / the mouse, pinch with two; wheel and double-tap zoom where you point
        const pts = new Map(); let last = null, tap = 0;
        const rel = e => { const r = st.getBoundingClientRect(); return [e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2]; };
        const pinch = () => { const [a, b] = [...pts.values()]; return {d: Math.hypot(a[0] - b[0], a[1] - b[1]), m: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]}; };
        st.addEventListener("pointerdown", e => {
          st.setPointerCapture(e.pointerId); pts.set(e.pointerId, rel(e)); st.classList.add("drag");
          last = pts.size === 2 ? pinch() : null;
          if (pts.size === 1) { const now = Date.now(); if (now - tap < 300) { const [px, py] = rel(e); zoomAt(A.k > 1.5 ? 1 : 2.5, px, py); tap = 0; } else tap = now; }
        });
        st.addEventListener("pointermove", e => {
          if (!pts.has(e.pointerId)) return;
          const prev = pts.get(e.pointerId), cur = rel(e); pts.set(e.pointerId, cur);
          if (pts.size === 1) { A.x += cur[0] - prev[0]; A.y += cur[1] - prev[1]; clamp(); paint(); }
          else if (pts.size === 2 && last) { const p = pinch();
            A.x += p.m[0] - last.m[0]; A.y += p.m[1] - last.m[1];
            zoomAt(A.k * p.d / (last.d || 1), p.m[0], p.m[1]); last = p; }
        });
        const up = e => { pts.delete(e.pointerId); last = pts.size === 2 ? pinch() : null; if (!pts.size) st.classList.remove("drag"); };
        st.addEventListener("pointerup", up); st.addEventListener("pointercancel", up);
        st.addEventListener("wheel", e => { e.preventDefault(); const [px, py] = rel(e); zoomAt(A.k * Math.exp(-e.deltaY * 0.0022), px, py); }, {passive: false});
        addEventListener("resize", layout); addEventListener("keydown", key, true);
        if (window.ResizeObserver) new ResizeObserver(() => layout()).observe(st);     // the tools pane changes height
        layout(); requestAnimationFrame(layout);
        $(".rc-pe-ok", el).focus({preventScroll: true});
      }
    });
  }
  function profile() {
    const p = S.people[S.me] || {name: ""};
    const d = sheet(`<div class="rc-prof">${avatar(S.me, p.name, "", false)}<b>${esc(p.label || p.name)}</b>
        <small>${p.title ? "عنوان کنار اسم رو مدیر تعیین می‌کنه." : "همه تیم این عکس رو کنار اسمت می‌بینند."}</small></div>
      <div class="bt rc-prb"><button data-p="pick">${p.photo ? "عوض کردن عکس" : "گذاشتن عکس"}</button>${p.photo ? `<button class="red" data-p="rm">برداشتن عکس</button>` : ""}<button data-p="n">بستن</button></div>
      <input type="file" accept="image/*" hidden>`, "rc-profd");
    const inp = $("input[type=file]", d);
    const busy = on => d.querySelectorAll("[data-p]").forEach(b => { if (b.dataset.p !== "n") b.disabled = on; });
    const done = async ph => { S.people[S.me] = Object.assign({}, S.people[S.me], {photo: ph}); dismiss(); paintList(); if (S.cur) { paintHead(); paintConv(); } toast(ph ? "عکست گذاشته شد" : "عکس برداشته شد"); };
    inp.onchange = async () => {
      const f = inp.files && inp.files[0]; if (!f) return;
      busy(true);
      try {
        inp.value = "";
        const b = await editPhoto(f);
        if (!b) { busy(false); return; }
        const r = await fetch(O.base + "/profile", {method: "POST", body: b, headers: {"Content-Type": "image/jpeg"}, credentials: "same-origin"});
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.error || NETMSG);
        done(j.photo);
      } catch (e) { busy(false); toast(e.message || NETMSG); }
    };
    d.onclick = async e => {
      const b = e.target.closest("[data-p]"); if (!b) return;
      if (b.dataset.p === "n") return dismiss();
      if (b.dataset.p === "pick") return inp.click();
      busy(true);
      try { await api("/profile", {remove: true}); done(0); } catch (er) { busy(false); toast(er.message); }
    };
  }
  function seenList(m) {
    const r = S.cur.reads || {}, who = Object.keys(r).filter(u => u !== S.me && r[u] >= m.at);
    sheet(`<b>دیده‌شده</b>${who.length ? `<div class="ls">${who.map(u => `<div class="rc-pr">${avatar(u, name(u), "s")}<div><b>${esc(label(u))}</b></div></div>`).join("")}</div>` : `<p>هنوز کسی ندیده.</p>`}
      <div class="bt"><button data-d="n">باشه</button></div>`).onclick = e => { if (e.target.closest("[data-d]")) dismiss(); };
  }
  function forward(m) {
    const src = S.cur.cid;
    const targets = S.convs.filter(c => c.mine && !c.locked);
    const ppl = S.plist.filter(p => p.id !== S.me && p.dm !== false && !S.convs.some(c => c.mine && c.other === p.id));
    const d = sheet(`<b>هدایت به…</b><div class="ls">${targets.map(c => `<button class="rc-pr" data-to="${esc(c.id)}">${avatar(c.kind === "dm" ? c.other : c.id, c.title, "s", false, c.fixed ? "all" : c.kind === "group" ? "group" : "dm")}<div><b>${esc(c.title)}</b></div></button>`).join("")}
      ${ppl.map(p => `<button class="rc-pr" data-to="${esc(dmId(S.me, p.id))}">${avatar(p.id, p.name, "s")}<div><b>${esc(p.label || p.name)}</b></div></button>`).join("")}</div>
      <div class="bt"><button data-d="n">انصراف</button></div>`);
    d.onclick = async e => {
      if (e.target.closest("[data-d]")) { dismiss(); return; }
      const b = e.target.closest("[data-to]"); if (!b) return;
      dismiss();
      try {
        await api("/send", {cid: b.dataset.to, fwd: {cid: src, id: m.id}});
        await refresh(); await openConv(b.dataset.to); toast("هدایت شد");
      } catch (er) { toast(er.message); }
    };
  }
  function startEdit(m) { S.reply = null; S.edit = m; repaintComposer(true); }
  function confirmDel(m) {
    const wrap = $(".rc-wrap", root);
    const sc = document.createElement("div"); sc.className = "rc-scrim"; sc.onclick = dismiss; wrap.appendChild(sc);
    const d = document.createElement("div"); d.className = "rc-dlg"; d.setAttribute("role", "alertdialog");
    d.innerHTML = `<b>حذف پیام</b><p>این پیام برای همه پاک بشه؟</p><div class="bt"><button class="red" data-d="y">حذف</button><button data-d="n">انصراف</button></div>`;
    wrap.appendChild(d);
    d.onclick = async e => {
      const b = e.target.closest("[data-d]"); if (!b) return;
      dismiss();
      if (b.dataset.d !== "y") return;
      try { await api("/edit", {cid: S.cur.cid, id: m.id, delete: true}); merge([{id: m.id, del: true}]); paintConv(); } catch (er) { toast(er.message); }
    };
  }
  function refreshInfo() {
    const box = $(".rc-info .rc-pf", root), cv = S.cur && conv(S.cur.cid); if (!box || !cv) return;
    const [mu, pi] = box.querySelectorAll(".rc-tg");
    mu.classList.toggle("on", !cv.muted); pi.classList.toggle("on", !!cv.pinned);
    box.children[0].setAttribute("aria-checked", String(!cv.muted)); box.children[1].setAttribute("aria-checked", String(!!cv.pinned));
  }
  function info() {
    const c = S.cur; if (!c) return;
    S.info = true;
    const kind = c.cid === "g:all" ? "all" : c.cid.startsWith("g:") ? "group" : "dm";
    const el = document.createElement("div"); el.className = "rc-info";
    const other = kind === "dm" ? c.members.find(x => x !== S.me) : null;
    const pp = (c.members || []).map(id => S.people[id] || {id, name: name(id)});
    const sub = convSub();
    const cv = conv(c.cid);
    el.innerHTML = `<header class="rc-hd"><button class="rc-hb" data-act="info-x" aria-label="برگشت">${I.back}</button><div class="rc-ht">${kind === "dm" ? "اطلاعات" : "گروه"}</div></header>
      <div class="rc-sc"><div class="rc-ih">${avatar(kind === "dm" && c.member ? other : c.cid, c.title, "", false, kind)}<b>${esc(c.title)}</b><small>${esc(sub.t)}</small></div>
      ${c.member && cv ? `<div class="rc-pf"><button class="rc-sw-row" data-act="pf-mute" role="switch" aria-checked="${!cv.muted}">${I.bell}<span>اعلان</span><i class="rc-tg${cv.muted ? "" : " on"}"></i></button>
        <button class="rc-sw-row" data-act="pf-pin" role="switch" aria-checked="${!!cv.pinned}">${I.pin}<span>بالای فهرست</span><i class="rc-tg${cv.pinned ? " on" : ""}"></i></button></div>` : ""}
      ${kind === "dm" && c.member ? `<div class="rc-lbl">نقش</div><div class="rc-pr"><div><b>${esc(roleTxt(S.people[other] || {}) || (other === "mgr" ? "مدیر کل" : "—"))}</b></div></div>` :
        `<div class="rc-lbl">${FA(pp.length)} عضو</div>${pp.map(p => `<button class="rc-pr" ${p.id !== S.me && (S.people[p.id] || {}).dm !== false ? `data-dm="${esc(p.id)}"` : ""}>${avatar(p.id, p.name, "s", online(p.id))}<div><b>${esc(p.label || p.name)}${p.id === S.me ? " (تو)" : ""}</b><small${online(p.id) ? ' class="on"' : ""}>${esc(online(p.id) ? "آنلاین" : seenText(p.id) || (p.title ? "" : roleTxt(p)))}</small></div></button>`).join("")}`}
      ${kind === "group" && (S.mgr || (c.by && c.by === S.me)) ? `<button class="rc-btn" data-act="group-edit">ویرایش گروه</button><button class="rc-btn ghost" data-act="group-del">حذف گروه</button>` : ""}
      <div style="height:30px"></div></div>`;
    $(".rc-conv", root).appendChild(el);
    if (!WIDE()) setV("info");
  }

  /* ---------------------------------------------------------------- touch: swipe a message → reply · swipe the conversation → back · hold → menu */
  function gestures() {
    let g = null, lp = 0;
    root.addEventListener("touchstart", e => {
      if (e.touches.length !== 1) { g = null; clearTimeout(lp); return; }
      const t = e.touches[0], b = e.target.closest(".rc-b"), row = e.target.closest(".rc-row");
      clearTimeout(lp);
      if (b) lp = setTimeout(() => { lp = -1; g = null; clearTimeout(tapAt.timer); tapAt = {}; menuFor(b.closest(".rc-m"), t); }, 480);
      else if (row) lp = setTimeout(() => { lp = -1; rowLP = Date.now(); rowMenu(row, t); }, 480);
      g = {x: t.clientX, y: t.clientY, b: b && !e.target.closest(".vn,a") ? b : null, conv: !!e.target.closest(".rc-msgs") && !WIDE() && S.v === "conv", mode: "", dx: 0, t0: Date.now()};
    }, {passive: true});
    root.addEventListener("touchmove", e => {
      if (!g) return;
      const t = e.touches[0], dx = t.clientX - g.x, dy = t.clientY - g.y;
      if (!g.mode) {
        if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
        clearTimeout(lp);
        g.mode = "none";
        if (Math.abs(dx) > Math.abs(dy) * 1.4) {
          if (dx > 0 && g.b && S.cur && S.cur.member && !pend.has(g.b.closest(".rc-m").dataset.id)) g.mode = "reply";
          else if (dx < 0 && g.conv) g.mode = "back";
        }
        if (g.mode === "reply") { g.b.classList.add("rc-swg"); g.ic = document.createElement("span"); g.ic.className = "rc-swr"; g.ic.innerHTML = I.reply; g.b.appendChild(g.ic); }
        if (g.mode === "back") { g.pane = $(".rc-conv", root); g.pane.style.transition = "none"; }
      }
      if (g.mode === "reply") {
        const d = Math.max(0, Math.min(90, dx)); g.dx = d;
        g.b.style.transform = `translateX(${d}px)`; g.ic.style.opacity = Math.min(1, d / 60); g.ic.classList.toggle("go", d >= 60);
        if (d >= 60 && !g.buzz) { g.buzz = 1; try { navigator.vibrate && navigator.vibrate(8); } catch (_) {} }
      } else if (g.mode === "back") {
        g.dx = Math.min(0, dx); g.pane.style.transform = `translateX(${g.dx}px)`; g.pane.style.opacity = String(1 - Math.min(.6, -g.dx / g.pane.offsetWidth));
      }
    }, {passive: true});
    const end = e => {
      clearTimeout(lp);
      if (lp === -1) { if (e.cancelable) e.preventDefault(); lp = 0; }
      if (!g) return;
      const G = g; g = null;
      if (G.mode === "reply") {
        const b = G.b, ic = G.ic;
        b.classList.remove("rc-swg"); b.classList.add("rc-swb"); b.style.transform = "";
        setTimeout(() => { b.classList.remove("rc-swb"); ic.remove(); }, 220);
        if (G.dx >= 60) { const m = findMsg(b.closest(".rc-m").dataset.id); if (m) { S.edit = null; S.reply = m; repaintComposer(true); } }
      } else if (G.mode === "back") {
        const p = G.pane, w = p.offsetWidth, v = G.dx / Math.max(1, Date.now() - G.t0);
        p.style.transition = "transform .2s ease-out, opacity .2s";
        if (-G.dx > w * .33 || v < -.6) { p.style.transform = `translateX(${-w}px)`; p.style.opacity = "0"; setTimeout(() => { p.style.transition = p.style.transform = p.style.opacity = ""; back(); }, 190); }
        else { p.style.transform = ""; p.style.opacity = ""; setTimeout(() => { p.style.transition = ""; }, 210); }
      }
    };
    root.addEventListener("touchend", end);
    root.addEventListener("touchcancel", end);
  }
  /* ---------------------------------------------------------------- @mentions (groups) */
  let AT = null;
  function atCheck(ta) {
    if (!S.cur || S.cur.cid.startsWith("d:") || !S.cur.member || S.edit) return atClose();
    const v = ta.value.slice(0, ta.selectionStart), mt = /(^|\s)@([^\s@]{0,20})$/.exec(v);
    if (!mt) return atClose();
    const q = mt[2], list = (S.cur.members || []).filter(u => u !== S.me).map(u => ({u, n: name(u)})).filter(x => !q || x.n.includes(q)).slice(0, 8);
    if (!list.length) return atClose();
    AT = {start: v.length - q.length - 1, end: ta.selectionStart, list, i: 0};
    paintAt();
  }
  function paintAt() {
    let el = $(".rc-atp", root);
    if (!el) {
      el = document.createElement("div"); el.className = "rc-atp"; el.setAttribute("role", "listbox");
      $(".rc-cp", root).appendChild(el);
      el.onmousedown = e => e.preventDefault();
      el.onclick = e => { const b = e.target.closest("[data-at]"); if (b) atPick(+b.dataset.at); };
    }
    el.innerHTML = AT.list.map((x, i) => `<button data-at="${i}" class="${i === AT.i ? "on" : ""}" role="option" aria-selected="${i === AT.i}">${avatar(x.u, x.n, "xs")}<span>${esc(x.n)}</span></button>`).join("");
  }
  function atClose() { AT = null; const el = root && $(".rc-atp", root); if (el) el.remove(); }
  function atPick(i) {
    const ta = $(".rc-ta", root), x = AT && AT.list[i]; if (!ta || !x) return;
    const tag = "@" + x.n.split(" ")[0] + " ";
    ta.value = ta.value.slice(0, AT.start) + tag + ta.value.slice(AT.end);
    const pos = AT.start + tag.length;
    atClose(); ta.focus(); ta.setSelectionRange(pos, pos); ta.dispatchEvent(new Event("input"));
  }
  const reEsc = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  function mentionsIn(text) {
    if (!S.cur || S.cur.cid.startsWith("d:")) return [];
    return (S.cur.members || []).filter(u => u !== S.me && new RegExp("(^|[\\s(«])@" + reEsc(name(u).split(" ")[0]) + "(?![\\p{L}\\p{N}_])", "u").test(text));
  }

  /* ---------------------------------------------------------------- clicks */
  let tapAt = {}, rowLP = 0;
  async function onClick(e) {
    const t = e.target;
    const a = t.closest("[data-act]"), op = t.closest("[data-open]"), dm = t.closest("[data-dm]"), go = t.closest("[data-goto]"), rt = t.closest("[data-retry]");
    const rx = t.closest("[data-rx]"), hit = t.closest("[data-hit]");
    if (rt) { retry(rt.dataset.retry); return; }
    if (rx) { const m = findMsg(rx.closest(".rc-m").dataset.id); if (m && S.cur.member) react(m, rx.dataset.rx); return; }
    if (hit) { if (S.v !== "list") setV("list"); openConv(hit.dataset.hit, hit.dataset.id); return; }
    if (op) { if (Date.now() - rowLP < 600) return; if (S.v !== "list") setV("list"); openConv(op.dataset.open); return; }
    if (dm) { const cid = dmId(S.me, dm.dataset.dm); S.info = null; setV("list"); paintList(); openConv(cid); return; }
    if (go) { jumpTo(go.dataset.goto); return; }
    if (!a) {
      const b = t.closest(".rc-b");       // like Telegram on the phone: a tap opens the menu, a double tap = ❤️
      if (b && !t.closest("a,.vn,button") && !FINE() && !(window.getSelection && String(window.getSelection()))) {
        const row = b.closest(".rc-m"), now = Date.now();
        if (tapAt.row === row && now - tapAt.t < 320) { clearTimeout(tapAt.timer); tapAt = {}; quickReact(row); return; }
        clearTimeout(tapAt.timer);
        const pt = {clientX: e.clientX, clientY: e.clientY};
        tapAt = {row, t: now, timer: setTimeout(() => { tapAt = {}; menuFor(row, pt); }, S.cur && S.cur.member ? 280 : 0)};
      }
      return;
    }
    const act = a.dataset.act;
    if (act === "close") close();
    else if (act === "back") back();
    else if (act === "new") newChat(false);
    else if (act === "prof") profile();
    else if (act === "group-new") newChat(true);
    else if (act === "list") { setV("list"); paintList(); }
    else if (act === "seg") { S.all = a.dataset.all === "1"; S.cur && !S.cur.member && closeConv(); paintList(); await refresh(); kick(); }
    else if (act === "send") send();
    else if (act === "mic") { if (!HOLD && !REC && !RSTART) startRec(); }
    else if (act === "rec-x") stopRec(true);
    else if (act === "rec-send") stopRec(false);
    else if (act === "ctx-x") { S.reply = S.edit = null; repaintComposer(true); }
    else if (act === "down") { const m = $(".rc-msgs", root); m.scrollTo({top: m.scrollHeight, behavior: "smooth"}); S.cur.newBelow = 0; }
    else if (act === "older") { if (S.cur.hiddenAbove) { S.cur.win += 120; S.cur.prepended = true; paintConv(); } else older(); }
    else if (act === "q-x") { S.q = ""; S.hits = []; S.hitsQ = ""; paintList(); $(".rc-q-in", root).focus(); }
    else if (act === "csearch") convSearch();
    else if (act === "cs-x") csClose();
    else if (act === "cs-up") csStep(1);
    else if (act === "cs-dn") csStep(-1);
    else if (act === "unpin") pinMsg(null);
    else if (act === "np-x") { try { RitmVoice.stop(); } catch (_) {} nowPlaying(null); }
    else if (act === "np-pp") { if (S.np) { RitmVoice.toggle(S.np.el); setTimeout(paintStrips, 120); } }
    else if (act === "np-rate") { const r = RitmVoice.rate(), nx = r === 1 ? 1.5 : r === 1.5 ? 2 : 1; RitmVoice.setRate(nx); paintStrips(); }
    else if (act === "pf-mute") { const c = conv(S.cur.cid); if (c) setPref(c, {mute: !c.muted}); }
    else if (act === "pf-pin") { const c = conv(S.cur.cid); if (c) setPref(c, {pin: !c.pinned}); }
    else if (act === "info") info();
    else if (act === "info-x") back();
    else if (act === "push-no") { try { localStorage.setItem("rc-push-no", "1"); } catch (_) {} paintList(); }
    else if (act === "push-on") pushOn(a);
    else if (act === "group-edit") { const g = S.cur; S.info = null; const keep = {id: g.cid, title: g.title, members: g.members, by: g.by}; closeConv(); newChat(true, keep); }
    else if (act === "group-del") {
      const g = S.cur;
      const wrap = $(".rc-wrap", root), sc = document.createElement("div"); sc.className = "rc-scrim"; sc.onclick = dismiss; wrap.appendChild(sc);
      const d = document.createElement("div"); d.className = "rc-dlg";
      d.innerHTML = `<b>حذف «${esc(g.title)}»</b><p>گروه و همه پیام‌هایش برای همه پاک می‌شه.</p><div class="bt"><button class="red" data-d="y">حذف</button><button data-d="n">انصراف</button></div>`;
      wrap.appendChild(d);
      d.onclick = async ev => { const b = ev.target.closest("[data-d]"); if (!b) return; dismiss(); if (b.dataset.d !== "y") return;
        try { await api("/group", {id: g.cid, delete: true}); S.info = null; closeConv(); await refresh(); toast("گروه حذف شد"); } catch (er) { toast(er.message); } };
    }
  }

  /* ---------------------------------------------------------------- push */
  function maybeAskPush() {     // right after the first message: the moment the question makes sense
    if (S.asked || !S.open) return; S.asked = true;
    let no = false; try { no = !!localStorage.getItem("rc-push-no") || !!localStorage.getItem("rc-push-asked"); } catch (_) {}
    const ok = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window && window.isSecureContext && S.pushKey;
    if (no || !ok || Notification.permission !== "default" || $(".rc-scrim", root)) return;
    try { localStorage.setItem("rc-push-asked", "1"); } catch (_) {}
    const d = sheet(`<b>جواب که آمد، خبرت کنیم؟</b><p>اعلان رو روشن کن تا پیام تازه مثل تلگرام روی گوشی‌ات بیاد؛ حتی وقتی ریتم بسته‌ست.</p>
      <div class="bt"><button data-d="y">روشن کن</button><button data-d="n">فعلاً نه</button></div>`, "rc-ask");
    d.onclick = e => { const b = e.target.closest("[data-d]"); if (!b) return; dismiss(); if (b.dataset.d === "y") pushOn(b); };
  }
  const b64key = s => { const p = "=".repeat((4 - s.length % 4) % 4), b = atob((s + p).replace(/-/g, "+").replace(/_/g, "/")); return Uint8Array.from(b, c => c.charCodeAt(0)); };
  async function swReg() {
    if (!("serviceWorker" in navigator) || !window.isSecureContext) return null;
    try { return O.sw ? await navigator.serviceWorker.register(O.sw, {scope: O.swScope}) : await navigator.serviceWorker.ready; } catch (_) { return null; }
  }
  async function pushOn(btn) {
    btn.disabled = true;
    try {
      if (await Notification.requestPermission() !== "granted") { toast("اجازه اعلان داده نشد؛ هر وقت خواستی از تنظیمات گوشی روشنش کن."); paintList(); return; }
      const reg = await swReg(); if (!reg) throw new Error("");
      const sub = await reg.pushManager.getSubscription() || await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64key(S.pushKey)});
      await api("/push", {sub: sub.toJSON(), test: true});
      toast("روشن شد ✓");
    } catch (e) { toast(e.message && /[\u0600-\u06FF]/.test(e.message) ? e.message : "این گوشی فعلاً اعلان رو قبول نکرد؛ کمی بعد دوباره امتحان کن."); }
    paintList();
  }
  async function pushSync() {        // keep this phone's address fresh on the server
    if (!("Notification" in window) || Notification.permission !== "granted" || !("PushManager" in window)) return;
    const reg = await swReg(); if (!reg) return;
    try {
      let sub = await reg.pushManager.getSubscription();
      if (!sub && S.pushKey) sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64key(S.pushKey)});
      if (sub) api("/push", {sub: sub.toJSON()}).catch(() => {});
    } catch (_) {}
  }

  /* ---------------------------------------------------------------- start */
  async function init(o) {
    O = o; S.mgr = !!o.mgr;
    build();
    try {
      const h = await api("");
      S.pushKey = h.push_key; S.me = h.me; S.mgr = !!h.mgr; apply(h); S.loaded = true;
    } catch (_) {}
    badge();
    if (o.sw) swReg();
    pushSync();
    if ("serviceWorker" in navigator) navigator.serviceWorker.addEventListener("message", e => { const c = e.data && e.data.ritmChat; if (c != null) open(c || undefined, e.data.ritmMsg); });
    const u = new URL(location.href);
    if (u.searchParams.has("chat")) {
      const c = u.searchParams.get("chat"), mid = u.searchParams.get("msg"); u.searchParams.delete("chat"); u.searchParams.delete("msg");
      history.replaceState(history.state, "", u.pathname + (u.search || "") + u.hash);
      setTimeout(() => open(c || undefined, mid), 30);
    }
    loop();
  }
  window.RitmChat = {init, open, close, back, isOpen: () => S.open, unread: () => S.unread};
})();
