const CACHE_NAME = 'wokker-cache-v9';
// HTML, API data and authenticated resources must always reach the server.
// Keep only immutable, public installation metadata in the root worker.
const ASSETS = [
    '/manifest.json',
    '/static/icon-192.svg',
    '/static/icon-512.svg',
    '/portal-mobile.webmanifest',
    '/portal-icon-192.png',
    '/portal-icon-512.png',
    '/portal-icon-maskable-512.png'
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

// Служебный маркер только для подписок iPhone. Содержимое новости
// загружается уже после открытия, с обычной проверкой доступа.
const IOS_NEWS_PUSH_KIND = 'wokker.ios.news.v1';

function workPush(payload) {
    return payload && Object.keys(payload).length === 2 &&
        ['wokker.ios.news.v2', 'wokker.ios.schedule.v2'].includes(payload.kind) &&
        typeof payload.handle === 'string' &&
        /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(payload.handle);
}

self.addEventListener('push', (event) => {
    let payload;
    try {
        payload = event.data?.json();
    } catch {
        return;
    }
    if (workPush(payload)) {
        const shift = payload.kind === 'wokker.ios.schedule.v2';
        event.waitUntil(self.registration.showNotification('Wokker', {
            body: shift ? 'Обновлено ваше расписание.' : 'Новая новость в Wokker.',
            tag: payload.handle, data: payload
        }));
        return;
    }
    if (payload?.kind !== IOS_NEWS_PUSH_KIND || Object.keys(payload).length !== 1) return;
    event.waitUntil(self.registration.showNotification('Wokker', {
        body: 'Новая новость в Wokker.',
        data: {kind: IOS_NEWS_PUSH_KIND}
    }));
});

self.addEventListener('notificationclick', (event) => {
    const data = event.notification.data;
    if (workPush(data)) {
        event.notification.close();
        event.waitUntil(self.clients.openWindow(new URL('/mobile#work-' + data.handle, self.location.origin).href));
        return;
    }
    if (data?.kind !== IOS_NEWS_PUSH_KIND) return;
    event.notification.close();
    event.waitUntil(self.clients.openWindow(new URL('/mobile/news', self.location.origin).href));
});
