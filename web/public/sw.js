// Push notifications for Syntegra (ADR-034). The server encrypts each message for this browser
// (RFC 8291); the browser decrypts it and hands us the JSON: {title, body, link, urgent}.
// The app itself always comes from the network. Only a plain offline page and the app icons are
// cached, so an installed app opened without a connection says so instead of failing (ADR-039).
// No record, message or result is ever kept on the device.
const CACHE = "syntegra-offline-v1";
const OFFLINE = "/app/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((c) => c.addAll([OFFLINE, "/app/offline.css", "/app/icons/icon-192.png"]))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET" || req.mode !== "navigate") return; // the API and assets: straight to the network
  event.respondWith(fetch(req).catch(() => caches.match(OFFLINE)));
});

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { title: event.data ? event.data.text() : "Syntegra" };
  }
  const title = data.title || "Syntegra";
  event.waitUntil(
    self.registration.showNotification(title, {
      body: data.body || "",
      icon: "/app/brand/ng-ab.webp",
      tag: data.link || undefined,
      renotify: !!data.link,
      requireInteraction: !!data.urgent,
      data: { link: data.link || "/app/notifications" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const link = (event.notification.data && event.notification.data.link) || "/app/notifications";
  const target = new URL(link, self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((tabs) => {
      for (const tab of tabs) {
        if (tab.url.startsWith(self.location.origin + "/app/") && "focus" in tab) {
          return tab.navigate(target).then((t) => (t || tab).focus());
        }
      }
      return self.clients.openWindow(target);
    }),
  );
});
