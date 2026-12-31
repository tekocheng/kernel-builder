// KerneLab PWA Service Worker (Network-First shell caching; never serves stale JS/HTML when online).
const CACHE_NAME = "kb-hub-pwa-v20261218a";
const SHELL_ASSETS = [
  "./",
  "./index.html",
  "./style.css",
  "./qr.js?v=20261218a",
  "./js/tools_directory.js?v=20261218a",
  "./js/metrics.js?v=20261218a",
  "./js/wizard_compare.js?v=20261218a",
  "./js/composer_catalog.js?v=20261218a",
  "./app.js?v=20261218a",
  "./manifest.webmanifest",
  "./icons/icon.svg",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(SHELL_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith("kb-hub-pwa-") && k !== CACHE_NAME)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (!req || req.method !== "GET") return;
  let url;
  try {
    url = new URL(req.url);
  } catch {
    return;
  }
  // Never intercept cross-origin requests (GitHub API, raw configs, fonts, release downloads).
  if (url.origin !== self.location.origin) return;

  // Network-first strategy: always prefer fresh HTML/JS/CSS from GitHub Pages, falling back to cache offline.
  event.respondWith(
    fetch(req)
      .then((resp) => {
        if (resp && resp.ok && resp.type === "basic") {
          const copy = resp.clone();
          const cacheKey = req.mode === "navigate" ? url.pathname : req;
          caches.open(CACHE_NAME).then((cache) => cache.put(cacheKey, copy)).catch(() => {});
        }
        return resp;
      })
      .catch(() =>
        caches.match(req).then((cached) => {
          if (cached) return cached;
          if (req.mode === "navigate") {
            return caches.match("./index.html").then(
              (fallback) => fallback || new Response("Offline", { status: 503, statusText: "Service Unavailable" })
            );
          }
          return typeof Response.error === "function"
            ? Response.error()
            : new Response("", { status: 503, statusText: "Service Unavailable" });
        })
      )
  );
});
