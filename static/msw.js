/* ریتم — صفحه شخصی هر نفر روی گوشی: اعلان پیام‌های تازه و کارهایی که کسی جابه‌جا کرد یا داد. با لمس اعلان، همون گفتگو یا همون کار باز می‌شه.
   (scope: /me/ — the manager's app has its own worker at /sw.js, clients at /c/sw.js) */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));

/* offline shell: the member's pages are kept here (network first, cache when offline) — and a fetch
   handler is what makes the page installable at all. Served at /me/sw.js, /shoot/sw.js and
   /studio/sw.js: the same file, one registration per scope, one shared cache. */
const SHELL = "ritm-m-shell-v3";
/* + /static/core.js, /static/tokens.css, /static/design.css, /static/design.js and /static/ctx.js below: the shared code + palette + product layer ride with the shell */
const SHELL_OK = /^\/me\/[\w-]+(\/[rs]\/[^\/]+\/[^\/]+\/[^\/]+)?\/?$|^\/shoot\/[^\/]+\/[^\/]+\/[^\/]+\/?$|^\/studio\/[^\/]+\/[^\/]+\/[^\/]+\/?$|^\/static\/(core\.js|tokens\.css|design\.css|design\.js|ctx\.js)$/;
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET") return;
  const u = new URL(e.request.url);
  if (u.origin !== self.location.origin || !SHELL_OK.test(u.pathname)) return;
  const key = u.pathname.replace(/\/+$/, "");   // one copy per page: ?open=… links share it
  e.respondWith((async () => {
    try {
      const r = await fetch(e.request);
      if (r && r.ok) (await caches.open(SHELL)).put(key, r.clone());
      return r;
    } catch (err) {
      const hit = await (await caches.open(SHELL)).match(key);
      if (hit) return hit;
      throw err;
    }
  })());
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
