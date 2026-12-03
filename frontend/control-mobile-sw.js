/* Public shell only. Never cache API or authenticated responses. */
const CACHE = 'wokker-control-shell-v18';
const ASSETS = ['/control/mobile','/control-mobile-v3.css','/control-mobile-v3.js','/control-report-v3.css','/control-report-v3.js','/control-mobile-pwa.js','/control-mobile.webmanifest','/control-icon-192.png','/control-icon-512.png'];
self.addEventListener('install',event=>{
 event.waitUntil((async()=>{const cache=await caches.open(CACHE);await cache.addAll(ASSETS.map(path=>new Request(path,{cache:'reload',credentials:'omit'})));})());
});
self.addEventListener('activate',event=>{
 event.waitUntil((async()=>{for(const key of await caches.keys())if(key.startsWith('wokker-control-shell-')&&key!==CACHE)await caches.delete(key);await self.clients.claim();})());
});
self.addEventListener('fetch',event=>{
 const request=event.request,url=new URL(request.url);
 if(request.method!=='GET'||url.origin!==self.location.origin||url.search||request.headers.has('Authorization'))return;
 const path=url.pathname==='/control/mobile/'?'/control/mobile':url.pathname;
 if(!ASSETS.includes(path))return;
 event.respondWith((async()=>{try{return await fetch(request,{cache:'no-store'})}catch(error){const cache=await caches.open(CACHE),response=await cache.match(path);if(response)return response;throw error}})());
});
