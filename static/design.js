/* Progressive accessibility polish for the shared product layer.
   It does not render application data or replace any page behavior. */
(function () {
  "use strict";
  if (typeof document === "undefined") return;

  const text = el => (el.textContent || "").trim();
  const hasTemplate = value => typeof value === "string" && value.includes("${");
  const FOCUSABLE = "a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]";
  const ACTIVATABLE = '[role="link"][onclick],[role="button"][onclick],[role="link"][data-act],[role="button"][data-act]';
  let activeModal = null;
  let returnFocus = null;
  let dockedPanel = null;
  let dockedReturnFocus = null;

  function visible(el) {
    if (!el || !el.isConnected) return false;
    const style = getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") return false;
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  }

  function focusables(root) {
    return [...root.querySelectorAll(FOCUSABLE)].filter(el => {
      if (el.tabIndex < 0 || el.closest("[aria-hidden=true]")) return false;
      return visible(el);
    });
  }

  function dockedSheet(el) {
    return el.id === "sheet" && document.body.classList.contains("sheet-open") &&
      !document.body.classList.contains("sheet-center") &&
      typeof matchMedia === "function" && matchMedia("(min-width:1000px)").matches;
  }

  function syncDialog(el) {
    if (el.matches(".sheet")) {
      if (!el.hasAttribute("role")) el.setAttribute("role", "dialog");
      const open = el.classList.contains("on") || !!el.closest(".scrim.on");
      el.setAttribute("aria-modal", open && !dockedSheet(el) ? "true" : "false");
    } else if (el.id === "rd") {
      el.setAttribute("aria-modal", el.classList.contains("open") ? "true" : "false");
    } else if (el.id === "ed") {
      const phone = typeof matchMedia === "function" && matchMedia("(max-width:900px)").matches;
      el.setAttribute("aria-modal", phone && el.classList.contains("open") ? "true" : "false");
    } else if (el.classList.contains("cmdk")) {
      el.setAttribute("aria-modal", !!el.closest(".cmdk-scrim.on") ? "true" : "false");
    }
  }

  function currentModal() {
    return [...document.querySelectorAll('[role="dialog"][aria-modal="true"]')].find(visible) || null;
  }

  function restoreFocus() {
    let target = returnFocus;
    returnFocus = null;
    // Studio can refresh its list while the editor is open. Reuse the same
    // content row rather than losing keyboard focus when that row is replaced.
    if (target && !target.isConnected) {
      const go = target.getAttribute("data-go");
      if (go) target = [...document.querySelectorAll("[data-go]")].find(el => el.getAttribute("data-go") === go) || null;
    }
    if (target && target.isConnected && visible(target) && typeof target.focus === "function") {
      try { target.focus({preventScroll:true}); } catch (_) { target.focus(); }
    }
  }

  function syncDockedSheet() {
    // Desktop sheets are deliberately docked, not modal: the page remains
    // usable beside them. They still need focus entry and focus restoration.
    const next = [...document.querySelectorAll(".sheet")].find(el => visible(el) && dockedSheet(el)) || null;
    if (next === dockedPanel) return;
    if (!next && dockedPanel) {
      const target = dockedReturnFocus;
      dockedPanel = null;
      dockedReturnFocus = null;
      if (target && target.isConnected && visible(target) && typeof target.focus === "function") {
        try { target.focus({preventScroll:true}); } catch (_) { target.focus(); }
      }
    }
    dockedPanel = next;
    dockedReturnFocus = null;
    if (!next) return;
    const current = document.activeElement;
    if (current && current !== document.body && !next.contains(current)) dockedReturnFocus = current;
    const panel = next;
    let attempts = 0;
    const focusPanel = () => {
      if (dockedPanel !== panel || panel.contains(document.activeElement)) return;
      const target = panel.querySelector("[autofocus]") ||
        panel.querySelector("input:not([type=hidden]),textarea,select") || focusables(panel)[0] || panel;
      if (!visible(target) && attempts++ < 20) {
        requestAnimationFrame(focusPanel);
        return;
      }
      if (target === panel && !panel.hasAttribute("tabindex")) panel.setAttribute("tabindex", "-1");
      try { target.focus({preventScroll:true}); } catch (_) { target.focus(); }
    };
    requestAnimationFrame(focusPanel);
  }

  function syncDialogs() {
    document.querySelectorAll(".sheet,#rd,#ed,.cmdk").forEach(syncDialog);
    syncDockedSheet();
    const next = currentModal();
    if (next === activeModal) return;
    if (!next && activeModal) restoreFocus();
    activeModal = next;
    returnFocus = null;
    if (!next) return;
    const current = document.activeElement;
    if (current && current !== document.body && !next.contains(current)) returnFocus = current;
    // Let the page's own autofocus handler win when it is already present.
    setTimeout(() => {
      if (activeModal !== next || next.contains(document.activeElement)) return;
      const target = next.querySelector("[autofocus]") || focusables(next)[0] || next;
      if (target === next && !next.hasAttribute("tabindex")) next.setAttribute("tabindex", "-1");
      try { target.focus({preventScroll:true}); } catch (_) { target.focus(); }
    }, 0);
  }

  function enhance() {
    document.querySelectorAll("button").forEach(el => {
      if (text(el) || el.hasAttribute("aria-label")) return;
      const name = el.getAttribute("title") || el.getAttribute("data-label");
      if (name && !hasTemplate(name)) el.setAttribute("aria-label", name);
    });

    document.querySelectorAll("input,textarea,select").forEach(el => {
      if (el.type === "hidden" || el.hasAttribute("aria-label") || el.hasAttribute("aria-labelledby")) return;
      if (el.labels && el.labels.length) return;
      const name = el.getAttribute("placeholder") || el.getAttribute("title");
      if (name && !hasTemplate(name)) el.setAttribute("aria-label", name);
    });

    document.querySelectorAll(".sheet").forEach(el => {
      const generated = el.getAttribute("data-design-label") === "true";
      if (!el.hasAttribute("aria-labelledby") && (!el.hasAttribute("aria-label") || generated)) {
        const title = el.querySelector("h1,h2,h3,h4");
        const name = title && text(title) ? text(title) : "پنل";
        if (el.getAttribute("aria-label") !== name) el.setAttribute("aria-label", name);
        el.setAttribute("data-design-label", "true");
      }
    });

    document.querySelectorAll(".nav button,.tabbar button").forEach(el => {
      if (el.classList.contains("on")) el.setAttribute("aria-current", "page");
      else el.removeAttribute("aria-current");
    });

    // These rows were clickable divs; make the same action available by keyboard.
    document.querySelectorAll("[data-act],[onclick]").forEach(el => {
      if (el.matches("button,a[href],input,select,textarea,summary")) return;
      if (el.querySelector("button,a[href],input,select,textarea,summary")) return;
      if (!el.hasAttribute("role")) el.setAttribute("role", "button");
      if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "0");
    });
    document.querySelectorAll(ACTIVATABLE).forEach(el => {
      if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "0");
    });

    document.querySelectorAll(".tick").forEach(el => {
      const row = el.closest(".card");
      if (row) el.setAttribute("aria-pressed", row.classList.contains("shot") ? "true" : "false");
    });
    document.querySelectorAll(".done").forEach(el => el.setAttribute("aria-pressed", el.classList.contains("on") ? "true" : "false"));

    const toast = document.getElementById("toast");
    if (toast) {
      toast.setAttribute("role", "status");
      toast.setAttribute("aria-live", "polite");
      toast.setAttribute("aria-atomic", "true");
    }
    syncDialogs();
  }

  document.addEventListener("keydown", event => {
    if (event.key === "Enter" || event.key === " ") {
      const el = event.target.closest && event.target.closest(ACTIVATABLE);
      if (el && event.target === el) {
        event.preventDefault();
        el.click();
        return;
      }
    }
    if (event.key !== "Tab") return;
    const modal = currentModal();
    if (!modal) return;
    const items = focusables(modal);
    if (!items.length) {
      event.preventDefault();
      if (!modal.hasAttribute("tabindex")) modal.setAttribute("tabindex", "-1");
      modal.focus();
      return;
    }
    const first = items[0], last = items[items.length - 1], current = document.activeElement;
    if (!modal.contains(current) || !items.includes(current)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
    } else if (event.shiftKey && current === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && current === last) {
      event.preventDefault();
      first.focus();
    }
  });

  document.addEventListener("focusin", event => {
    const modal = currentModal();
    if (!modal || modal.contains(event.target)) return;
    const target = focusables(modal)[0] || modal;
    if (target === modal && !modal.hasAttribute("tabindex")) modal.setAttribute("tabindex", "-1");
    try { target.focus({preventScroll:true}); } catch (_) { target.focus(); }
  });

  function start() {
    enhance();
    if (typeof window === "undefined" || !("MutationObserver" in window)) return;
    const observer = new MutationObserver(enhance);
    observer.observe(document.body, {childList:true, subtree:true, attributes:true, attributeFilter:["class"]});
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, {once:true});
  else start();
})();
