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
if (!entry || !home) return;
const art={}, images=["login-fir","home-fir","login-gifts","home-gifts"];
for(const name of images) art[name]={url:"/portal-vitrine-v1/"+name+".png",ready:false};
const greeting=document.createElement("small");
greeting.className="vitrine-greeting";greeting.textContent="С наступающим Новым годом!";
entry.querySelector(".brand > div").append(greeting);
const gifts=document.createElement("img");gifts.alt="";gifts.className="vitrine-gifts";
gifts.setAttribute("aria-hidden","true");document.body.append(gifts);
let lease=null, timer=0, generation=0, abort=null, refreshAt=0;
function page(){return !entry.hidden?"login":!home.hidden?"home":"";}
function invalidate(){
  ++generation;abort?.abort();abort=null;clearTimeout(timer);lease=null;refreshAt=0;
  delete root.dataset.vitrine;delete root.dataset.vitrineGifts;
}
function bootArt(){
  for(const name of images) {
    const item=art[name]; if(item.loaded)continue;
    item.loaded=new Image();
    item.loaded.onload=()=>{item.ready=item.loaded.naturalWidth>0;paint()};
    item.loaded.onerror=()=>{item.ready=false;paint()};
    item.loaded.src=item.url;
  }
}
function paint(){
  clearTimeout(timer);
  const scene=page(), now=performance.now(), foreground=!document.hidden, online=navigator.onLine!==false;
  if(!scene||!foreground||!online){invalidate();return;}
  const vh=visualViewport?.height||innerHeight;
  const state=seasonalState({lease,now,platform:"iphone-pwa",page:scene,artReady:art[scene+"-fir"].ready,
    foreground,online,keyboard:vh<innerHeight-120 || document.activeElement?.matches("input"),
    viewportWidth:innerWidth,fontScale:parseFloat(getComputedStyle(root).fontSize)/16});
  if(state==="ordinary"){delete root.dataset.vitrine;delete root.dataset.vitrineGifts;}
  else {
    root.dataset.vitrine=scene;
    const support=art[scene+"-gifts"], content=scene==="login"?entry.querySelector("form"):home.querySelector(".news:not([hidden])")||home.querySelector(".home-grid");
    const dock=home.querySelector(".dock"), boundary=scene==="home"&&dock?dock.getBoundingClientRect().top-12:vh-18;
    const top=content?.getBoundingClientRect().bottom+12;
    if(state==="vitrine-gifts"&&support.ready&&top+82<=boundary){
      if(gifts.getAttribute("src")!==support.url)gifts.src=support.url;
      gifts.style.height="78px";gifts.style.width="210px";
      gifts.style.top=(top+(boundary-top-78)/2)+"px";gifts.style.zIndex="0";
      root.dataset.vitrineGifts="";
    }else delete root.dataset.vitrineGifts;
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
    if(data?.enabled===true && data?.theme===THEME)bootArt();
    lease=next;refreshAt=performance.now()+40000;
  }catch{if(epoch===generation){lease=null;refreshAt=performance.now()+15000;}}
  finally{clearTimeout(limit);if(epoch===generation){abort=null;paint();}}
}
const changed=()=>{invalidate();paint()};
new MutationObserver(paint).observe(entry,{attributes:true,attributeFilter:["hidden"]});
new MutationObserver(paint).observe(home,{attributes:true,attributeFilter:["hidden"]});
document.addEventListener("visibilitychange",changed);
window.addEventListener("pageshow",changed);
window.addEventListener("pagehide",invalidate);
window.addEventListener("online",changed);
window.addEventListener("offline",invalidate);
window.addEventListener("resize",paint);
window.addEventListener("scroll",paint,{passive:true});
visualViewport?.addEventListener("resize",paint);
document.addEventListener("focusin",paint);
document.addEventListener("focusout",()=>setTimeout(paint,0));
paint();
})();
