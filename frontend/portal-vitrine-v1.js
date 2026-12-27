(function () {
 "use strict";
const THEME = 'wokker-winter-2026-vitrine-v1';
const START = Date.UTC(2026, 11, 19, 18, 55);
const MAX_LEASE_MS = 60_000;
const MAX_REQUEST_MS = 5_000;

// Monotonic inputs only; use performance.now() or Android elapsedRealtime().
// Use response receipt to bound earliest start and request departure to bound latest expiry.
function leaseFrom(data, requested, received) {
  if (!data || data.version !== 1 || data.theme !== THEME || data.enabled !== true ||
      ![data.serverNowMs, data.startsAtMs, data.validUntilMs].every(Number.isSafeInteger) ||
      ![requested, received].every(Number.isFinite) || requested < 0 ||
      received < requested || received - requested > MAX_REQUEST_MS ||
      data.startsAtMs !== START ||
      data.validUntilMs <= data.serverNowMs || data.validUntilMs - data.serverNowMs > MAX_LEASE_MS ||
      (data.endsAtMs !== null && (!Number.isSafeInteger(data.endsAtMs) ||
      data.endsAtMs <= START || data.validUntilMs > data.endsAtMs))) return null;
  const activate = received + Math.max(0, START - data.serverNowMs);
  const expire = requested + (data.validUntilMs - data.serverNowMs);
  return activate < expire ? {activate, expire} : null;
}

function seasonalState({lease, now, platform, page, artReady, foreground,
                               online, keyboard, viewportWidth, fontScale}) {
  const applies = (platform === 'android-native' || platform === 'iphone-pwa') &&
    (page === 'login' || page === 'home') && artReady === true && foreground === true &&
    online === true && lease && Number.isFinite(now) && now >= lease.activate && now < lease.expire;
  if (!applies) return 'ordinary';
  return keyboard === false && viewportWidth >= 360 && fontScale < 1.3 ? 'vitrine-gifts' : 'vitrine';
}
if (location.pathname !== "/mobile" || !/iPhone|iPod/.test(navigator.userAgent)) return;
const root=document.documentElement, entry=document.getElementById("entry"), home=document.getElementById("workspace");
if (!entry || !home || !home.querySelector(".holiday-mobile-scene")) return;
// Public, content-versioned decorations only; never preload the hidden scene.
const art={};
for(const [file,revision] of Object.entries({
  "home-fir.png":"dc9765938eb84cd8",
  "home-gifts.png":"0817353d6989bd62",
  "login-fir.png":"b7605008057be923",
  "login-gifts.png":"7a79c99a3cfcbade",
  "tree.webp":"6a7b52a35d922cd5"
})) art[file.split(".")[0]]={url:"/portal-vitrine-v1/"+file+"?v="+revision,ready:false};
const sceneArt={login:["login-fir","login-gifts"],home:["home-fir","tree","home-gifts"]};
let pageHidden=false, lease=null, timer=0, generation=0, abort=null, refreshAt=0;
// The no-store HTML carries the first server lease. Artwork already has
// reserved geometry; no policy request or image onload gates the first frame.
const stamp=Number(root.dataset.winterNow);
if(Number.isSafeInteger(stamp)&&stamp>=START&&performance.now()<MAX_LEASE_MS){
  lease={activate:0,expire:MAX_LEASE_MS};
  refreshAt=40000;
}
function page(){return document.querySelector("body > dialog[open]")?"":!entry.hidden?"login":!home.hidden?"home":"";}
function suspend(){
  ++generation;abort?.abort();abort=null;clearTimeout(timer);
  delete root.dataset.vitrine;delete root.dataset.vitrineGifts;
}
function invalidate(){
  suspend();lease=null;refreshAt=0;
}
function bootArt(scene){
  for(const name of sceneArt[scene]) {
    const item=art[name]; if(item.loaded)continue;
    item.loaded=new Image();
    item.loaded.decoding="async";item.loaded.fetchPriority="low";
    item.loaded.onload=()=>{item.ready=item.loaded.naturalWidth>0;paint()};
    item.loaded.onerror=()=>{item.ready=false;paint()};
    item.loaded.src=item.url;
  }
}
function paint(){
  clearTimeout(timer);
  const scene=page(), now=performance.now(), foreground=!pageHidden&&!document.hidden, online=navigator.onLine!==false;
  if(!online){invalidate();return;}
  if(!foreground){suspend();return;}
  if(!scene){
    delete root.dataset.vitrine;delete root.dataset.vitrineGifts;
    return;
  }
  if(!stamp && lease && now<lease.expire)bootArt(scene);
  const vh=visualViewport?.height||innerHeight;
  const state=seasonalState({lease,now,platform:"iphone-pwa",page:scene,artReady:!!stamp||art[scene+"-fir"].ready,
    foreground,online,keyboard:vh<innerHeight-120 || document.activeElement?.matches("input"),
    viewportWidth:innerWidth,fontScale:parseFloat(getComputedStyle(root).fontSize)/16});
  if(state==="ordinary"){delete root.dataset.vitrine;delete root.dataset.vitrineGifts;}
  else {
    root.dataset.vitrine=scene;
    const content=entry.querySelector("form");
    const enoughSpace=content.getBoundingClientRect().bottom+30+Math.min(entry.clientWidth*.79,208)*204/488<=vh-18;
    root.toggleAttribute("data-vitrine-gifts",scene==="login"&&state==="vitrine-gifts"&&(stamp||art["login-gifts"].ready)&&enoughSpace);
  }
  const next=lease?[lease.activate,lease.expire,refreshAt].filter(t=>t>now):[refreshAt].filter(t=>t>now);
  if(!abort && now>=refreshAt) void refresh();
  else if(next.length)timer=setTimeout(paint,Math.max(1,Math.min(...next)-now));
}
async function refresh(){
  if(abort || !page() || document.hidden || !navigator.onLine)return;
  const epoch=generation, requested=performance.now(), controller=new AbortController();abort=controller;
  const limit=setTimeout(()=>controller.abort(),4900);
  try{
    const response=await fetch("/api/portal/mobile/iphone-vitrine",{credentials:"omit",cache:"no-store",redirect:"error",signal:controller.signal});
    if(!response.ok)throw Error();
    const data=await response.json();
    if(epoch!==generation)return;
    const next=leaseFrom(data,requested,performance.now());
    lease=next;refreshAt=performance.now()+40000;
  }catch{if(epoch===generation){lease=null;refreshAt=performance.now()+15000;}}
  finally{clearTimeout(limit);if(epoch===generation){abort=null;paint();}}
}
// Do not discard an unexpired server decision on a short background/Back
// transition. Revalidate in parallel. No time is added to the lease.
function resume(){
  refreshAt=0;
  paint();
}
new MutationObserver(paint).observe(entry,{attributes:true,attributeFilter:["hidden"]});
new MutationObserver(paint).observe(home,{attributes:true,attributeFilter:["hidden"]});
// Work panels are top-level modal dialogs. Never start decor for the Home beneath one.
new MutationObserver(records=>{if(records.some(r=>[...r.addedNodes,...r.removedNodes].some(n=>n.nodeName==="DIALOG")))paint()})
  .observe(document.body,{childList:true});
document.addEventListener("visibilitychange",()=>document.hidden?suspend():resume());
window.addEventListener("pageshow",event=>{pageHidden=false;if(event.persisted)resume();else paint()});
window.addEventListener("pagehide",()=>{pageHidden=true;suspend()});
window.addEventListener("online",resume);
window.addEventListener("offline",invalidate);
window.addEventListener("resize",paint);
window.addEventListener("scroll",paint,{passive:true});
visualViewport?.addEventListener("resize",paint);
document.addEventListener("focusin",paint);
document.addEventListener("focusout",()=>setTimeout(paint,0));
paint();
})();
