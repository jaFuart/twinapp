// Only the public interface is available offline. Account data stays on the server.
const version = "twin-shell-v7";
self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(version);
      const page = await fetch("/", { cache: "reload" });
      if (!page.ok) throw new Error("Shell unavailable");
      const html = await page.clone().text();
      const assets = [
        ...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g),
      ].map((match) => match[1]);
      await cache.addAll([
        ...new Set([
          ...assets,
          "/mark.svg",
          "/private-shield.webp",
          "/manifest.webmanifest",
          "/icon-192.png",
          "/icon-512.png",
        ]),
      ]);
      await cache.put("/", page);
      await self.skipWaiting();
    })(),
  );
});
self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      await Promise.all(
        (await caches.keys())
          .filter((key) => (key.startsWith("ukrytie-shell-") || key.startsWith("twin-shell-")) && key !== version)
          .map((key) => caches.delete(key)),
      );
      await self.clients.claim();
    })(),
  );
});
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (
    event.request.method !== "GET" ||
    url.origin !== self.location.origin ||
    url.pathname.startsWith("/api/") ||
    url.search
  )
    return;
  if (event.request.mode === "navigate") {
    event.respondWith(fetch(event.request).catch(() => caches.match("/")));
  } else if (
    url.pathname.startsWith("/assets/") ||
    [
      "/private-shield.webp",
      "/mark.svg",
      "/icon-192.png",
      "/icon-512.png",
      "/manifest.webmanifest",
    ].includes(url.pathname)
  ) {
    event.respondWith(
      caches.match(event.request).then((hit) => hit || fetch(event.request)),
    );
  }
});
