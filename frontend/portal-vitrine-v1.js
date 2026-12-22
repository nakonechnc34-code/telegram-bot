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
function make(tag, className, parent, text) {
  const node=document.createElement(tag);
  node.className=className;
  if(text) node.textContent=text;
  parent.append(node);
  return node;
}
const message="С наступающим Новым годом!";
make("span","holiday-mobile-corners",entry).setAttribute("aria-hidden","true");
const greeting=make("small","vitrine-greeting",entry.querySelector(".brand > div"),message);
make("span","holiday-mobile-entry-gift",entry).setAttribute("aria-hidden","true");
let homeScene;
function buildHomeScene() {
  if(homeScene)return;
  homeScene=make("aside","holiday-mobile-scene",home);
  homeScene.setAttribute("aria-label","Новогоднее оформление Wokker");
  home.querySelector(".dock").before(homeScene);
  make("p","",homeScene,"Спасибо за вашу работу!");
  const tree=make("span","scene-tree",homeScene);
  tree.setAttribute("aria-hidden","true");
  make("i","scene-star",tree);
  const position=(node,x,y)=>{
    node.style.setProperty("--x",x+"%");
    node.style.setProperty("--y",y+"%");
  };
  [[50,14],[42,23],[55,26],[61,28],[39,32],[48,34],[59,37],[34,39],[45,42],[54,45],[66,43],[30,46],[39,48],[66,62],[77,64],[24,68],[34,69],[48,70],[60,72],[69,74],[80,76],[22,80],[31,82],[43,81],[54,84],[66,84],[75,86],[49,89]].forEach(([x,y],i)=>{
    const light=make("i","scene-light",tree);
    position(light,x,y);
    light.style.setProperty("--phase",(-i*.37)+"s");
    light.style.setProperty("--tempo",(3.2+i%4*.34)+"s");
  });
  [[56,34],[62,44],[36,67],[53,76],[72,83]].forEach(([x,y])=>position(make("i","scene-icicle",tree),x,y));
  const svgNS="http://www.w3.org/2000/svg";
  const wire=document.createElementNS(svgNS,"svg");
  wire.setAttribute("class","scene-word-wire");
  wire.setAttribute("viewBox","0 0 100 100");
  wire.setAttribute("preserveAspectRatio","none");
  [["M22 48 Q50 62 79 48","#674624",".58"],["M22 47.8 Q50 61.8 79 47.8","#e4b976",".27"]].forEach(([d,stroke,width])=>{
    const line=document.createElementNS(svgNS,"path");
    for(const [key,val] of Object.entries({d,stroke,"stroke-width":width,fill:"none"}))line.setAttribute(key,val);
    wire.append(line);
  });
  tree.append(wire);
  [[24,52,-10],[34.5,55,-7],[45,57,-3],[55.5,57,3],[66,55,7],[76.5,52,10]].forEach(([x,y,angle],i)=>{
    const lantern=make("b","scene-lantern",tree,"WOKKER"[i]);
    position(lantern,x,y);
    lantern.style.setProperty("--angle",angle+"deg");
    lantern.style.setProperty("--phase",(-i*.53)+"s");
  });
  [[38,42],[51,25],[65,72]].forEach(([x,y],i)=>{
    const ornament=make("i","scene-wokker-bauble",tree);
    position(ornament,x,y);
    ornament.style.setProperty("--phase",(-i*.92)+"s");
    const logo=home.querySelector(".home-mark").cloneNode(true);
    logo.removeAttribute("class");
    ornament.append(logo);
  });
  make("span","scene-boxes",homeScene).setAttribute("aria-hidden","true");
}
let lease=null, timer=0, generation=0, abort=null, refreshAt=0;
function page(){return document.querySelector("body > dialog[open]")?"":!entry.hidden?"login":!home.hidden?"home":"";}
function invalidate(){
  ++generation;abort?.abort();abort=null;clearTimeout(timer);lease=null;refreshAt=0;
  delete root.dataset.vitrine;delete root.dataset.vitrineGifts;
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
function addHolidaySnow(parent, count) {
  if(!parent || parent.querySelector(".holiday-snow"))return;
  const layer=make("span","holiday-snow",parent);
  layer.setAttribute("aria-hidden","true");
  for(let i=0;i<count;i++){
    const mote=make("i",i%7===0?"holiday-crystal":"",layer,i%7===0?"❄":null);
    const vars={x:(3+i*37.7%93)+"%",size:(i%7===0?12+i%4:3.6+i*7%6/1.6)+"px",
      time:(9+i*3%12)+"s",delay:-(1+i*7.37%23)+"s",drift:(i%2?1:-1)*(5+i*11%9)+"px"};
    for(const [k,v] of Object.entries(vars))mote.style.setProperty("--"+k,v);
  }
  parent.prepend(layer);
}
function paint(){
  clearTimeout(timer);
  const scene=page(), now=performance.now(), foreground=!document.hidden, online=navigator.onLine!==false;
  if(!scene||!foreground||!online){invalidate();return;}
  if(lease && now<lease.expire)bootArt(scene);
  const vh=visualViewport?.height||innerHeight;
  const state=seasonalState({lease,now,platform:"iphone-pwa",page:scene,artReady:art[scene+"-fir"].ready,
    foreground,online,keyboard:vh<innerHeight-120 || document.activeElement?.matches("input"),
    viewportWidth:innerWidth,fontScale:parseFloat(getComputedStyle(root).fontSize)/16});
  if(state==="ordinary"){delete root.dataset.vitrine;delete root.dataset.vitrineGifts;}
  else {
    root.dataset.vitrine=scene;
    const target=scene==="login"?entry.querySelector(".brand > div"):home.querySelector(".top");
    if(greeting.parentNode!==target){
      greeting.className=scene==="login"?"vitrine-greeting":"holiday-mobile-home-copy";
      target.append(greeting);
    }
    if(scene==="home"&&art.tree.ready)buildHomeScene();
    addHolidaySnow(scene==="login"?entry:home,scene==="login"?34:36);
    const content=entry.querySelector("form");
    const enoughSpace=content.getBoundingClientRect().bottom+30+Math.min(entry.clientWidth*.79,208)*204/488<=vh-18;
    root.toggleAttribute("data-vitrine-gifts",scene==="login"&&state==="vitrine-gifts"&&art["login-gifts"].ready&&enoughSpace);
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
const changed=()=>{invalidate();paint()};
new MutationObserver(paint).observe(entry,{attributes:true,attributeFilter:["hidden"]});
new MutationObserver(paint).observe(home,{attributes:true,attributeFilter:["hidden"]});
// Work panels are top-level modal dialogs. Never start decor for the Home beneath one.
new MutationObserver(records=>{if(records.some(r=>[...r.addedNodes,...r.removedNodes].some(n=>n.nodeName==="DIALOG")))paint()})
  .observe(document.body,{childList:true});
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
