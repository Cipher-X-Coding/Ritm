/* ریتم — ctx: the rows' own right-click menu, on every page.
   Desktop: a small popup at the cursor (like the chat's popMenu).
   Phone: a bottom sheet (like the move sheet), after a long-press.
   Swipe right: the row's primary action, instantly. Swipe left: the sheet.
   One attach() call per row kind; the page only lists items + picks.
   Self-contained (no core.js needed); the CSS rides in and speaks tokens,
   so dark mode follows for free. */
"use strict";
(function () {
  if (window.CTX) return;
  var FINE = function () { try { return matchMedia("(pointer:fine)").matches; } catch (_) { return true; } };
  var RM = function () { try { return matchMedia("(prefers-reduced-motion:reduce)").matches; } catch (_) { return false; } };
  var buzz = function (ms) { try { if (navigator.vibrate) navigator.vibrate(ms); } catch (_) {} };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); };
  var HOLD_MS = 480, MOVE_PX = 10, SW_DX = 60, HELD_MS = 700;

  var CSS = ".rm-scrim{position:fixed;inset:0;z-index:80;background:rgba(0,0,0,.25);animation:rmFade var(--t-ui,.2s) ease-out}"
    + ".rm-scrim.clear{background:transparent;animation:none}"
    + ".rm-menu{position:fixed;z-index:81;min-width:190px;max-width:min(260px,86vw);background:var(--surface);color:var(--ink);border-radius:14px;box-shadow:var(--shadow),0 12px 40px rgba(0,0,0,.22);padding:6px;animation:rmPop var(--t-tap,.15s) var(--m-out,ease-out)}"
    + ".rm-menu button{display:flex;align-items:center;gap:12px;width:100%;min-height:44px;padding:6px 12px;border-radius:9px;font-size:15px;text-align:right;color:var(--ink);background:none;border:0;cursor:pointer;font-family:inherit}"
    + ".rm-menu button:hover{background:var(--line-2)}"
    + ".rm-menu button .ic{flex:none;width:22px;text-align:center;font-size:17px}"
    + ".rm-menu button.red{color:var(--red)}"
    + ".rm-sheet{position:fixed;z-index:81;left:0;right:0;bottom:0;margin:0 auto;max-width:560px;background:var(--surface);color:var(--ink);border-radius:20px 20px 0 0;box-shadow:0 -12px 44px rgba(0,0,0,.25);padding:8px 14px calc(14px + var(--sab,0px));animation:rmUp var(--t-move,.3s) var(--m-out,ease-out)}"
    + ".rm-grab{width:40px;height:5px;border-radius:99px;background:var(--line);margin:2px auto 10px}"
    + ".rm-ttl{font-size:14px;font-weight:700;color:var(--muted);padding:0 6px 8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}"
    + ".rm-sheet button{display:flex;align-items:center;gap:14px;width:100%;min-height:52px;padding:8px 10px;border-radius:12px;font-size:16px;font-weight:600;text-align:right;color:var(--ink);background:none;border:0;cursor:pointer;font-family:inherit}"
    + ".rm-sheet button:active{background:var(--line-2)}"
    + ".rm-sheet button .ic{flex:none;width:26px;text-align:center;font-size:20px}"
    + ".rm-sheet button.red{color:var(--red)}"
    + ".rm-menu button.dis,.rm-sheet button.dis{opacity:.42;pointer-events:none}"
    + ".rm-flash{animation:rmFlash .6s ease-out}"
    + "@keyframes rmPop{from{transform:scale(.92);opacity:0}}"
    + "@keyframes rmUp{from{transform:translateY(40px);opacity:0}}"
    + "@keyframes rmFade{from{opacity:0}}"
    + "@keyframes rmFlash{0%{background:var(--line-2)}100%{background:transparent}}"
    + "@media (prefers-reduced-motion:reduce){.rm-menu,.rm-sheet,.rm-scrim,.rm-flash{animation:none!important}}";
  function ensureCSS() {
    if (document.getElementById("rm-css")) return;
    var st = document.createElement("style"); st.id = "rm-css"; st.textContent = CSS;
    (document.head || document.documentElement).appendChild(st);
  }

  /* after a touch gesture fires, the click that follows it belongs to us, not the row */
  var heldUntil = 0, heldEl = null;
  document.addEventListener("click", function (e) {
    if (Date.now() < heldUntil && heldEl && heldEl.contains(e.target)) { e.stopPropagation(); e.preventDefault(); }
  }, true);
  function armHeld(el) { heldUntil = Date.now() + HELD_MS; heldEl = el; }
  function onKey(e) {
    if (e.key === "Escape") { dismiss(); return; }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    var mn = document.querySelector(".rm-menu"); if (!mn) return;
    var bs = Array.prototype.slice.call(mn.querySelectorAll("button:not(.dis)"));
    var i = bs.indexOf(document.activeElement);
    e.preventDefault();
    bs[(i + (e.key === "ArrowDown" ? 1 : -1) + bs.length) % bs.length].focus();
  }
  function dismiss() {
    document.querySelectorAll(".rm-scrim,.rm-menu,.rm-sheet").forEach(function (e) { e.remove(); });
    document.removeEventListener("keydown", onKey, true);
  }
  function btnHTML(it) {
    return '<button data-id="' + esc(it.id) + '" role="menuitem" class="' + (it.red ? "red" : "") + (it.dis ? " dis" : "") + '"' + (it.dis ? " disabled" : "") + ">"
      + '<span class="ic">' + (it.ic || "") + "</span><span>" + esc(it.t) + "</span></button>";
  }
  /* items: [{id, ic, t, red?, dis?}] — pt: {clientX, clientY} for the popup */
  function open(items, onPick, pt, title) {
    ensureCSS(); dismiss();
    if (!items || !items.length) return false;
    var sc = document.createElement("div"); sc.className = "rm-scrim" + (FINE() ? " clear" : "");
    sc.addEventListener("click", dismiss); document.body.appendChild(sc);
    document.addEventListener("keydown", onKey, true);
    var done = function (id) { dismiss(); if (onPick) onPick(id); };
    if (FINE()) {
      var mn = document.createElement("div"); mn.className = "rm-menu"; mn.setAttribute("role", "menu");
      mn.innerHTML = items.map(btnHTML).join("");
      mn.addEventListener("click", function (e) { var b = e.target.closest("[data-id]"); if (b && !b.disabled) done(b.dataset.id); });
      document.body.appendChild(mn);
      var w = mn.offsetWidth, h = mn.offsetHeight;
      var x = pt && pt.clientX != null ? pt.clientX : innerWidth / 2;
      var y = pt && pt.clientY != null ? pt.clientY : innerHeight / 2;
      mn.style.left = Math.max(8, Math.min(innerWidth - w - 8, x - w / 2)) + "px";
      var top = y + 10; if (top + h > innerHeight - 8) top = Math.max(8, y - h - 10);
      mn.style.top = top + "px";
      buzz(8);
      var f = mn.querySelector("button:not(.dis)"); if (f) f.focus({preventScroll: true});
    } else {
      var sh = document.createElement("div"); sh.className = "rm-sheet"; sh.setAttribute("role", "dialog");
      sh.innerHTML = '<div class="rm-grab"></div>' + (title ? '<div class="rm-ttl">' + esc(title) + "</div>" : "") + items.map(btnHTML).join("");
      sh.addEventListener("click", function (e) { var b = e.target.closest("[data-id]"); if (b && !b.disabled) done(b.dataset.id); });
      document.body.appendChild(sh);
      buzz(10);
    }
    return true;
  }

  /* root: scope (usually document). o: {items(el), title(el)?, onPick(el,id),
     primary(el)?, except? (selector skipped by hold+swipe, e.g. ".chk"),
     swipe? (default on), menu? (default on), onOpen(el,via)?} */
  function attach(root, sel, o) {
    o = o || {};
    if (!root || root._rm || typeof sel !== "string") return;
    root._rm = 1;
    var SWIPE = o.swipe !== false, MENU = o.menu !== false;
    var holdT = 0, holdEl = null, hx = 0, hy = 0, sw = null;
    var rowOf = function (t) { return t && t.closest ? t.closest(sel) : null; };
    var itemsFor = function (el) { try { return o.items(el) || []; } catch (_) { return []; } };
    var clearHold = function () { if (holdT) { clearTimeout(holdT); holdT = 0; } holdEl = null; };
    var snapBack = function (el) {
      el.style.transition = "transform .18s ease-out"; el.style.transform = "";
      setTimeout(function () { el.style.transition = ""; }, 200);
    };
    function fireMenu(el, pt, via) {
      var items = itemsFor(el);
      if (!items.length) return false;
      el.classList.add("rm-flash"); setTimeout(function () { el.classList.remove("rm-flash"); }, 620);
      if (o.onOpen) { try { o.onOpen(el, via); } catch (_) {} }
      return open(items, function (id) { if (o.onPick) o.onPick(el, id); }, pt, o.title ? o.title(el) : "");
    }
    root.addEventListener("contextmenu", function (e) {
      var el = rowOf(e.target); if (!el) return;
      if (Date.now() < heldUntil) { e.preventDefault(); return; }   // our sheet is already up
      if (!MENU || !itemsFor(el).length) return;                    // nothing of ours → the system menu stays
      e.preventDefault();                                           // ours instead of the system's
      fireMenu(el, {clientX: e.clientX, clientY: e.clientY}, "menu");
    });
    root.addEventListener("touchstart", function (e) {
      clearHold(); sw = null;
      if (e.touches.length !== 1 || (!MENU && !SWIPE)) return;
      var t = e.touches[0], el = rowOf(e.target);
      if (!el || (o.except && e.target.closest && e.target.closest(o.except))) return;
      if (SWIPE && !RM()) { try { el.style.touchAction = "pan-y"; } catch (_) {} }
      if (MENU) {
        holdEl = el; hx = t.clientX; hy = t.clientY;
        holdT = setTimeout(function () {
          holdT = 0; sw = null;
          if (fireMenu(holdEl, {clientX: hx, clientY: hy}, "hold")) armHeld(holdEl);
          holdEl = null;
        }, HOLD_MS);
      }
      if (SWIPE) sw = {el: el, x: t.clientX, y: t.clientY, mode: "", dx: 0, buzz: 0, t0: Date.now()};
    }, {passive: true});
    root.addEventListener("touchmove", function (e) {
      if (holdEl && Math.hypot(e.touches[0].clientX - hx, e.touches[0].clientY - hy) > MOVE_PX) clearHold();
      if (!sw) return;
      var t = e.touches[0], ddx = t.clientX - sw.x, dy = t.clientY - sw.y;
      if (!sw.mode) {
        if (Math.abs(ddx) < 10 && Math.abs(dy) < 10) return;
        clearHold();
        sw.mode = Math.abs(ddx) > Math.abs(dy) * 1.4 ? (ddx > 0 ? "right" : "left") : "none";
      }
      if (sw.mode === "right" || sw.mode === "left") {
        sw.dx = Math.max(-80, Math.min(80, ddx));
        if (!RM()) sw.el.style.transform = "translateX(" + sw.dx + "px)";
        if (Math.abs(sw.dx) >= SW_DX && !sw.buzz) { sw.buzz = 1; buzz(8); }
      }
    }, {passive: true});
    var end = function () {
      clearHold();
      if (!sw) return;
      var S = sw; sw = null;
      if (!RM() && (S.mode === "right" || S.mode === "left")) snapBack(S.el);
      if (S.mode === "right" && S.dx >= SW_DX) {
        var handled = false;
        if (o.primary) { try { handled = o.primary(S.el) !== false; } catch (_) { handled = true; } }
        if (handled) { armHeld(S.el); buzz(12); }
        else if (MENU) { armHeld(S.el); fireMenu(S.el, null, "swipe"); }
      } else if (S.mode === "left" && S.dx <= -SW_DX && MENU) {
        armHeld(S.el); fireMenu(S.el, null, "swipe");
      }
    };
    root.addEventListener("touchend", end, {passive: true});
    root.addEventListener("touchcancel", end, {passive: true});
  }

  window.CTX = {attach: attach, open: open, close: dismiss, held: function () { return Date.now() < heldUntil; }};
})();
