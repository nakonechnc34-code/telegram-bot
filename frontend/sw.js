const CACHE_NAME = 'wokker-cache-v9';
// HTML, API data and authenticated resources must always reach the server.
// Keep only immutable, public installation metadata in the root worker.
const ASSETS = [
    '/manifest.json',
    '/static/icon-192.svg',
    '/static/icon-512.svg',
    '/portal-mobile.webmanifest',
    '/static/portal-icon-192.png',
    '/static/portal-icon-512.png',
    '/static/portal-icon-maskable-512.png'
];

self.addEventListener('install', (event) => {
    event.waitUntil(caches.open(CACHE_NAME)
        .then((cache) => cache.addAll(ASSETS))
        .then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
    event.waitUntil(caches.keys().then((cacheNames) => Promise.all(
        cacheNames.filter((key) => key.startsWith('wokker-cache-') && key !== CACHE_NAME)
            .map((key) => caches.delete(key))
    )).then(() => self.clients.claim()));
});

self.addEventListener('fetch', (event) => {
    const { request } = event;
    const url = new URL(request.url);
    if (request.method !== 'GET' || url.origin !== self.location.origin ||
        url.search || request.headers.has('Authorization') || !ASSETS.includes(url.pathname)) {
        return;
    }
    event.respondWith(caches.open(CACHE_NAME).then(async (cache) =>
        (await cache.match(request)) || fetch(request)
    ));
});
