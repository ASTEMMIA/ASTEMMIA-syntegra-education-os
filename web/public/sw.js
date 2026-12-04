// Push notifications for Syntegra (ADR-034). The server encrypts each message for this browser
// (RFC 8291); the browser decrypts it and hands us the JSON: {title, body, link, urgent}.
// Nothing is cached here: the app itself always comes from the network.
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
