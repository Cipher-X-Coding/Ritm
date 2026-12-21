/* ریتم — صفحه کارفرما روی گوشی: فقط اعلان. وقتی چیزی آماده تأیید شد، یک اعلان؛ با لمسش همون صفحه باز می‌شه.
   (scope: /c/ — the manager's app has its own worker at /sw.js) */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));

/* offline shell: the client page itself is kept here (network first, cache when offline),
   so the calendar opens without internet; its data comes from the phone's own snapshot. */
const SHELL = "ritm-c-shell-v1";
/* the shared code + palette + product layer (/static/core.js, /static/tokens.css, /static/design.css, /static/design.js, /static/ctx.js) ride with the shell:
   without them an offline page cannot run at all */
const CORE_OK = /^\/static\/(core\.js|tokens\.css|design\.css|design\.js|ctx\.js)$/;
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET") return;
  const u = new URL(e.request.url);
  if (u.origin !== self.location.origin ||
      (!/^\/c\/[\w-]+\/?$/.test(u.pathname) && !CORE_OK.test(u.pathname))) return;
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

/* the browser may replace this phone's push address on its own: tell Ritm, so nothing is missed */
self.addEventListener("pushsubscriptionchange", e => {
  const old = e.oldSubscription, opts = old && old.options;
  if (!opts) return;
  e.waitUntil(self.registration.pushManager.subscribe(opts).then(sub =>
    fetch("/api/c/push/renew", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({old: old.endpoint, sub: sub.toJSON()})})).catch(() => {}));
});
