/* ریتم — keeps the app shell so an installed copy opens even when the server is off,
   and then tells the user why instead of showing a browser error. Network first, always. */
const C = "ritm-shell-v10";
const SHELL = ["/", "/static/fonts/Vazirmatn.woff2", "/static/icons/icon-192.png?v=41",
  "/static/core.js", "/static/tokens.css", "/static/design.css", "/static/design.js", "/static/ctx.js"];
self.addEventListener("install", e => { e.waitUntil(caches.open(C).then(c => c.addAll(SHELL)).catch(() => {})); self.skipWaiting(); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== C).map(k => caches.delete(k))))); self.clients.claim(); });
self.addEventListener("fetch", e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/api/")) return;
  const shell = r.mode === "navigate" || SHELL.includes(u.pathname);
  if (!shell) return;
  /* Version query strings are cache busters, not separate offline shells. */
  const key = r.mode === "navigate" ? "/" : u.pathname;
  e.respondWith(fetch(r).then(res => {
    if (res.ok) { const copy = res.clone(); caches.open(C).then(c => c.put(key, copy)); }
    return res;
  }).catch(async err => {
    const hit = await (await caches.open(C)).match(key);
    if (hit) return hit;
    throw err;
  }));
});

/* اعلان: با صدا و لرزش، روی صفحه قفل هم؛ عکس همون کسی که پیام داد یا کار رو گذاشت */
self.addEventListener("push", e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = {body: e.data ? e.data.text() : ""}; }
  const badge = typeof d.n === "number" && self.navigator && self.navigator.setAppBadge ? self.navigator.setAppBadge(d.n).catch(() => {}) : Promise.resolve();
  const opts = {body: d.body || "", icon: d.icon || "/static/icons/icon-192.png?v=41", badge: "/static/icons/badge-96.png", timestamp: Date.now(),
    tag: d.tag || undefined, renotify: true, silent: false, vibrate: [200, 90, 200], requireInteraction: false, lang: "fa", dir: "rtl",
    data: {url: d.url || "/"}};
  const show = self.registration.showNotification(d.title || "ریتم", opts)
    .catch(() => self.registration.showNotification(d.title || "ریتم", {...opts, icon: "/static/icons/icon-192.png?v=41"}));
  e.waitUntil(Promise.all([badge, show]));
});

/* لمس اعلان: همون پیام یا همون کار باز می‌شه — صفحه باز باشه به اون خبر می‌دیم، نباشه با همون نشانی باز می‌شه */
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const url = new URL((e.notification.data || {}).url || "/", self.location.origin);
  const q = url.searchParams, msg = {ritmOpen: url.href, ritmChat: q.get("chat"), ritmMsg: q.get("msg"), ritmTask: q.get("task"), ritmItem: q.get("open")};
  e.waitUntil(self.clients.matchAll({type: "window", includeUncontrolled: true}).then(ws => {
    const same = ws.find(w => new URL(w.url).pathname === url.pathname && "focus" in w);
    if (same) { same.postMessage(msg); return same.focus(); }
    const any = ws.find(w => "navigate" in w && new URL(w.url).pathname.split("/")[1] === url.pathname.split("/")[1]);
    if (any) return any.navigate(url.href).then(w => w && w.focus()).catch(() => self.clients.openWindow(url.href));
    return self.clients.openWindow(url.href);
  }));
});
self.addEventListener("pushsubscriptionchange", e => {
  const old = e.oldSubscription, opts = old && old.options;
  if (!opts) return;
  e.waitUntil(self.registration.pushManager.subscribe(opts).then(sub =>
    fetch("/api/c/push/renew", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({old: old.endpoint, sub: sub.toJSON()})})).catch(() => {}));
});
