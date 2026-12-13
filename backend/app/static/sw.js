// Service worker: shows reminder notifications that wake the phone, and opens the app when tapped.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));

self.addEventListener("push", event => {
  let data = { title: "Elder Companion", body: "You have a reminder.", url: "/app/#/elder" };
  try { data = { ...data, ...event.data.json() }; } catch { /* plain text or empty */ }
  const emergency = data.kind === "emergency";  // SOS or fall: never replaced by a reminder, long vibration
  event.waitUntil(self.registration.showNotification(data.title, {
    body: data.body,
    icon: "icon-192.png",
    badge: "icon-192.png",
    tag: emergency ? `emergency-${Date.now()}` : (data.kind || "reminder"),  // a new reminder replaces the old one...
    renotify: true,             // ...but still rings and vibrates again
    requireInteraction: true,   // stays on screen until tapped
    vibrate: emergency ? [800, 200, 800, 200, 800, 200, 800, 200, 800] : [400, 150, 400, 150, 400],
    data: { url: data.url },
  }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  const url = new URL(event.notification.data?.url || "/app/#/elder", self.location.origin).href;
  event.waitUntil((async () => {
    const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const existing = open.find(c => c.url.startsWith(self.location.origin + "/app"));
    if (existing) { await existing.focus(); return existing.navigate(url).catch(() => {}); }
    return self.clients.openWindow(url);
  })());
});
