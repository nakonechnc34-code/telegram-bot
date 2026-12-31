"use strict";

(() => {
  // This script is served only by the explicit, private current-only
  // gateway profile at the EXISTING mobile Sales asset route. It is not
  // an environment/browser feature toggle and never falls back to legacy.
  const ENDPOINT="/api/portal/closed/sales-current";
  const ACTUAL="IIKO_CURRENT_QUALIFIED_V1", REHEARSAL="SYNTHETIC_PROJECTION_V1";
  const exact=(value,keys)=>value!==null && typeof value==="object" && !Array.isArray(value) &&
    Object.keys(value).sort().join("|")===keys.slice().sort().join("|");
  const amount=v=>typeof v==="string" && /^-?(?:0|[1-9]\d{0,14})\.\d{2}$/.test(v);
  const count=v=>v===null || Number.isSafeInteger(v) && v>=0;
  const channelNames=new Set(["Касса","Доставка","Приложение","Киоск","Не распределено"]);
  const rubles=v=>{
    if(v===null)return "—";
    if(!amount(v))throw new Error("invalid money");
    const [integer,fraction]=v.split(".");
    const negative=integer.startsWith("-");
    const digits=(negative?integer.slice(1):integer).replace(/\B(?=(\d{3})+(?!\d))/g,"\u00a0");
    return (negative?"−":"")+digits+","+fraction+"\u00a0₽";
  };
  const moscowDay=now=>new Intl.DateTimeFormat("sv-SE",{timeZone:"Europe/Moscow",year:"numeric",month:"2-digit",day:"2-digit"}).format(now);
  const previousDay=day=>{const d=new Date(day+"T00:00:00Z");d.setUTCDate(d.getUTCDate()-1);return d.toISOString().slice(0,10)};
  const metrics=value=>{
    if(!exact(value,["turnover","checks","discounts","channels"]) || !amount(value.turnover) ||
       !count(value.checks) || !(value.discounts===null || amount(value.discounts)) ||
       !Array.isArray(value.channels) || value.channels.length>5)return false;
    const seen=new Set();
    for(const c of value.channels){
      if(!exact(c,["channel","turnover","checks","discounts"]) || !channelNames.has(c.channel) ||
         seen.has(c.channel) || !amount(c.turnover) || !count(c.checks) ||
         !(c.discounts===null || amount(c.discounts)))return false;
      seen.add(c.channel);
    }
    return true;
  };
  const missing=()=>({state:"unavailable"});
  function classify(data,index,now=new Date()){
    // Treat actual and fixture classes as different data products, not a
    // "live" toggle. Unit tests use generated shapes; no actual source is
    // supplied by the UI. Never show fixture money in the user-facing card.
    try{
      if(!exact(data,["source_kind","restaurant","days"]) ||
         ![ACTUAL,REHEARSAL].includes(data.source_kind) ||
         typeof data.restaurant!=="string" || !/^[A-Za-z0-9А-Яа-яЁё_-]{1,100}$/.test(data.restaurant) ||
         !Array.isArray(data.days) || data.days.length!==2 || ![0,1].includes(index))return missing();
      const today=moscowDay(now),dates=[previousDay(today),today];
      const verified=[];
      for(let i=0;i<2;i++){
        const d=data.days[i];
        if(!exact(d,["day","generation","observed_at","freshness","live","completed_hours","last_good","rehearsal","rehearsal_completed_hours"]) ||
           d.day!==dates[i] || !Number.isInteger(d.generation) || d.generation<1 || d.generation>2048 ||
           !["fresh","refreshing","stale"].includes(d.freshness) ||
           typeof d.observed_at!=="string" || !/(?:Z|\+00:00)$/.test(d.observed_at))return missing();
        const observed=new Date(d.observed_at),age=now.getTime()-observed.getTime();
        if(!Number.isFinite(age) || age<0)return missing();
        // Browser can demote a fresh server result for time passage; never
        // promote stale/refreshing or synthesize a missing result.
        const freshness=d.freshness==="fresh" && age>600000?"stale":d.freshness;
        if(data.source_kind===REHEARSAL){
          if(d.live!==null || d.completed_hours!==null || d.last_good!==null ||
             !metrics(d.rehearsal) || !(d.rehearsal_completed_hours===null || metrics(d.rehearsal_completed_hours)))return missing();
          verified.push({state:"rehearsal",freshness,day:d.day,observed:d.observed_at,key:data.restaurant});
        }else{
          if(d.rehearsal!==null || d.rehearsal_completed_hours!==null || !metrics(d.last_good))return missing();
          if(d.freshness==="fresh"){
            if(!metrics(d.live) || !(d.completed_hours===null || metrics(d.completed_hours)))return missing();
          }else if(d.live!==null || d.completed_hours!==null)return missing();
          verified.push({state:freshness==="fresh"?"fresh":"last-good",freshness,
            day:d.day,observed:d.observed_at,key:data.restaurant,
            metrics:freshness==="fresh"?d.live:d.last_good,
            completed:freshness==="fresh"?d.completed_hours:null});
        }
      }
      return verified[index];
    }catch(_){return missing()}
  }

  if(typeof module!=="undefined" && module.exports){
    module.exports={classify,rubles,ACTUAL,REHEARSAL};
    return;
  }
  if(document.body.dataset.salesCurrentOnly!=="1")return;
  const $=id=>document.getElementById(id);
  const report=$("report"),status=$("status"),retry=$("retry");
  const periodButtons=[...document.querySelectorAll("[data-period]")];
  const formatDay=new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"});
  const formatTime=new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit",timeZone:"Europe/Moscow"});
  const formatCount=new Intl.NumberFormat("ru-RU",{maximumFractionDigits:0});
  let data=null,index=1,revision=0,pending=null;
  function el(tag,text,cls){
    const node=document.createElement(tag);
    if(text!==null)node.textContent=text;
    if(cls)node.className=cls;
    return node;
  }
  function note(){
    const node=el("section",null,"card current-pilot-notice");
    node.append(el("h2","Закрытый просмотр"),el("p","Доступны только текущие продажи одного ресторана: сегодня и вчера. История, план и рейтинг пока недоступны.","muted"));
    return node;
  }
  function line(label,value){
    const node=el("div",null,"line");
    node.append(el("span",label),el("strong",value));
    return node;
  }
  function clear(){
    report.replaceChildren(note());$("restaurant-label").textContent="Ресторан пилота";$("date-label").textContent="";
  }
  function state(name,message){
    document.body.dataset.currentState=name;
    status.textContent=message;
  }
  function unavailable(message="Данные временно недоступны."){
    data=null;clear();state("unavailable",message);
  }
  function render(){
    clear();
    const m=classify(data,index);
    if(m.state==="unavailable"){
      unavailable();return;
    }
    $("restaurant-label").textContent="Код: "+m.key;
    $("date-label").textContent=formatDay.format(new Date(m.day+"T00:00:00Z"))+" · МСК";
    const timeLabel=formatTime.format(new Date(m.observed))+" МСК";
    if(m.state==="rehearsal"){
      state("rehearsal",m.freshness==="fresh"?
        "Тестовый контур. Фактические продажи не доступны.":
        "Тестовый контур · источник неактуален. Это не фактические продажи.");
      const box=el("section",null,"card current-rehearsal");
      box.append(el("h2","Проверка соединения"),el("p","Тестовые показатели не отображаются как продажи.","muted"));
      report.prepend(box);
      return;
    }
    const last=m.state==="last-good";
    state(m.state,last?
      (m.freshness==="refreshing"?"Источник обновляется. ":"Данные устарели. ")+"Последние подтверждённые данные: "+timeLabel:
      "Подтверждённые данные · "+timeLabel);
    const hero=el("section",null,"card hero"+(last?" current-last-good":""));
    hero.append(el("h2",last?"Последний подтверждённый товарооборот":"Товарооборот"),
        el("strong",rubles(m.metrics.turnover),"amount"),el("p",last?"Не текущие данные":"Из подтверждённой проекции iiko","muted"));
    const quick=el("section",null,"card");
    quick.append(line("Чеки",m.metrics.checks===null?"—":formatCount.format(m.metrics.checks)),
                 line("Скидки",rubles(m.metrics.discounts)));
    if(index===1 && m.completed!==null){
      quick.append(line("За завершённые часы",rubles(m.completed.turnover)));
    }
    report.prepend(hero,quick);
    if(m.metrics.channels.length){
      const channels=el("section",null,"card");
      channels.append(el("h2","Каналы продаж"));
      for(const row of m.metrics.channels)channels.append(line(row.channel,rubles(row.turnover)));
      report.insertBefore(channels,report.lastElementChild);
    }
  }
  function cancel(){
    revision++;if(pending){pending.abort();pending=null}
  }
  async function load(){
    cancel();const generation=revision;
    const controller=new AbortController();pending=controller;
    data=null;clear();state("loading","Проверяем текущие продажи…");
    retry.hidden=false;retry.disabled=true;
    const timeout=setTimeout(()=>controller.abort(),8000);
    try{
      const response=await fetch(ENDPOINT,{method:"POST",credentials:"same-origin",cache:"no-store",
        headers:{"Content-Type":"application/json"},body:"{}",signal:controller.signal});
      if(generation!==revision)return;
      if(response.status===401 || response.status===403){unavailable("Доступ закрыт. Вернись на рабочий портал.");return}
      if(!response.ok){unavailable();return}
      const content=await response.json();
      if(generation!==revision)return;
      data=content;render();
    }catch(_){
      if(generation===revision)unavailable();
    }finally{
      clearTimeout(timeout);
      if(generation===revision){pending=null;retry.disabled=false}
    }
  }
  for(const button of periodButtons){
    if(!["1d","yesterday"].includes(button.dataset.period)){button.disabled=true;continue}
    button.addEventListener("click",()=>{
      index=button.dataset.period==="1d"?1:0;
      for(const candidate of periodButtons)candidate.setAttribute("aria-pressed",String(candidate===button));
      if(data!==null)render();
    });
  }
  for(const b of document.querySelectorAll('[data-view]:not([data-view="overview"]),#choose-restaurants,#choose-dates'))b.disabled=true;
  retry.textContent="Обновить";retry.hidden=false;retry.addEventListener("click",()=>void load());
  // If the tab is hidden or restored, discard prior financial content.
  // Returning triggers at most one native projection read, never iiko.
  document.addEventListener("visibilitychange",()=>{
    if(document.hidden){cancel();data=null;clear();state("unavailable","Повтори проверку после возвращения.");retry.disabled=false}
    else void load();
  });
  addEventListener("pagehide",()=>{cancel();data=null;clear()},true);
  void load();
})();
