"use strict";

const $ = id => document.getElementById(id);
const formatDay = new Intl.DateTimeFormat("ru", {day:"numeric", month:"long", year:"numeric", timeZone:"UTC"});
const shortDate = new Intl.DateTimeFormat("ru", {day:"2-digit", month:"2-digit", year:"numeric", timeZone:"UTC"});
const formatMonth = new Intl.DateTimeFormat("ru", {month:"long", year:"numeric", timeZone:"UTC"});
const rub = new Intl.NumberFormat("ru", {style:"currency", currency:"RUB", minimumFractionDigits:0, maximumFractionDigits:0});
const number = new Intl.NumberFormat("ru", {maximumFractionDigits:1});
const percent = new Intl.NumberFormat("ru", {style:"percent", maximumFractionDigits:1});
const money = v => v == null ? "—" : rub.format(v);
const confirmedZeroMoney = new Intl.NumberFormat("ru", {style:"currency",currency:"RUB",minimumFractionDigits:2});
const asPercent = v => v == null ? "—" : percent.format(v);
const sign = v => v > 0 ? "+" : v < 0 ? "−" : "";
const signed = (v, formatter) => sign(v) + formatter(Math.abs(v));
const iso = date => date.toISOString().slice(0,10);
const utc = day => new Date(day + "T00:00:00Z");
const moveDays = (day, offset) => {const d = utc(day); d.setUTCDate(d.getUTCDate() + offset); return iso(d);};
const moscowDay = () => new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Moscow", year:"numeric", month:"2-digit", day:"2-digit"}).format(new Date());
const periodText = (a,b) => formatDay.format(utc(a)) + (a === b ? "" : " — " + formatDay.format(utc(b)));
const labels = {overview:"Сводка", plans:"План", rating:"Рейтинг", more:"Ещё"};
let mode = "overview", period = "1d", custom = null, selected = null, directory = new Map(), pending;
let draftStart, draftEnd, month, choosingEnd, reportData, reportMoscowDay, latestResultAt = 0;
let salesMixBasis = "turnover";
let planChannel = "all", category = "topping", ratingDescending = true, directoryRequest;
let pendingKey, pendingQuiet, breakdownRequest;
function abortBreakdown() {
  breakdownRequest?.abort();
  breakdownRequest = null;
}
const tabDates = {};
const channelNames = {hall:"Касса", delivery:"Доставка", app:"Приложение", kiosk:"Киоск", other:"Не распределено"};
const navState = (view = mode, modal = null) => ({salesView:view,salesModal:modal});
history.replaceState(navState(), "");
document.addEventListener("pointerdown", event=>{
  if (event.pointerType === "touch") document.documentElement.dataset.salesTouch = "";
  else delete document.documentElement.dataset.salesTouch;
}, {capture:true, passive:true});
document.addEventListener("keydown", event=>{
  if (event.key === "Tab" || event.key.startsWith("Arrow")) delete document.documentElement.dataset.salesTouch;
}, true);
const reducedMotion=matchMedia("(prefers-reduced-motion: reduce)");
const hasMotion=()=>!reducedMotion.matches;
function reveal(node, transient=false){
  if (!hasMotion()) return;
  node.getAnimations().forEach(animation=>animation.cancel());
  node.animate(transient ? [{opacity:.42},{opacity:1}] : [{opacity:.76,transform:"translateY(3px)"},{opacity:1,transform:"translateY(0)"}],
    {duration:transient ? 195 : 230,easing:"cubic-bezier(.22,.71,.24,1)"});
}
// Source-relative reveal. Measure the settled box before the first paint,
// never snapshot report data. Keep the transform inside the modal bounds.
function showFrom(dialog,source) {
  delete dialog.dataset.anchor;
  if (!source?.isConnected || !hasMotion()) {dialog.showModal();return;}
  const card=source.getBoundingClientRect();
  if (!card.width || !card.height) {dialog.showModal();return;}
  dialog.dataset.anchor="measure";
  dialog.showModal();
  const box=dialog.getBoundingClientRect();
  if (!box.width || !box.height) {delete dialog.dataset.anchor;return;}
  // Clip instead of scaling: text and 44px sorting controls keep their size.
  const inset=(start,end,size)=>[Math.max(0,Math.min(size-1,start))/size*100,
    Math.max(0,Math.min(size-1,size-end))/size*100];
  const [left,right]=inset(card.left-box.left,card.right-box.left,box.width);
  const [top,bottom]=inset(card.top-box.top,card.bottom-box.top,box.height);
  dialog.style.setProperty("--detail-clip","inset("+[top,right,bottom,left].map(n=>n+"%").join(" ")+" round 24px)");
  dialog.dataset.anchor="active";
}
function reverseFromCurrent(dialog) {
  // A fast Back must not jump to the fully opened frame before reversing.
  const pose=getComputedStyle(dialog), opacity=Number(pose.opacity), clip=pose.clipPath;
  dialog.style.setProperty("--exit-from",clip);
  dialog.style.setProperty("--exit-alpha",String(opacity));
  dialog.style.setProperty("--exit-duration",Math.max(1,Math.round(260*opacity))+"ms");
}
const dialogFinishes=new WeakMap();
reducedMotion.addEventListener("change",()=>{
  if (!hasMotion()) for(const dialog of document.querySelectorAll("dialog[data-closing]"))dialogFinishes.get(dialog)?.();
});
function closeModal(dialog, animate=false) {
  if (dialog.id === "details") abortBreakdown();
  const priorFinish=dialogFinishes.get(dialog);
  if (priorFinish) {
    if (!animate) priorFinish();
    return;
  }
  if (!animate || !hasMotion() || document.visibilityState!=="visible") {dialog.close();return;}
  const finish=()=>{
    if (dialogFinishes.get(dialog)!==finish) return;
    clearTimeout(watchdog);
    dialog.removeEventListener("animationend",onAnimation);
    dialogFinishes.delete(dialog);
    delete dialog.dataset.closing;
    delete dialog.dataset.exiting;
    if (dialog.open) dialog.close();
  };
  const onAnimation=event=>{
    if (event.target===dialog && event.animationName==="sales-dialog-out") finish();
  };
  // WebKit can defer the first animation frame after history traversal.
  // Begin the CSS transition in this task, never behind a frame callback.
  // animationend closes normally; the timeout only releases a stalled engine.
  const watchdog=setTimeout(finish,1500);
  dialogFinishes.set(dialog,finish);
  dialog.addEventListener("animationend",onAnimation);
  dialog.dataset.closing="";
  if (dialog.dataset.anchor==="active") reverseFromCurrent(dialog);
  dialog.dataset.exiting="";
}
function openModal(id,source) {
  const prior=document.querySelector("dialog[open]");
  if (prior) {
    closeModal(prior);
    history.replaceState(navState(mode,id),"");
  } else history.pushState(navState(mode,id),"");
  showFrom($(id),source);
}
function dismiss(id) {
  const dialog=$(id);
  if (!dialog.open || dialogFinishes.has(dialog) || dialog.dataset.dismissRequested!==undefined) return;
  if (id === "details") abortBreakdown();
  if (history.state?.salesModal===id) {dialog.dataset.dismissRequested="";history.back();}
  else closeModal(dialog,true);
}
function setMode(view) {
  if (view===mode) return;
  tabDates[mode]={period,custom};
  mode=view;
  ({period,custom}=tabDates[mode] || {period:"1d",custom:null});
  if (mode==="rating" && period==="custom" && (custom.date_from<earliestDay() || custom.date_to>moscowDay())) {
    period="yesterday"; custom=null;
  }
  window.scrollTo(0,0);
  void load();
}
window.addEventListener("popstate",event=>{
  const target=event.state?.salesView || "overview";
  for (const dialog of document.querySelectorAll("dialog[open]")) {
    delete dialog.dataset.dismissRequested;
    closeModal(dialog,target===mode && !event.state?.salesModal);
  }
  // Browser Forward must not reopen an old report dialog with stale data.
  if (event.state?.salesModal) history.replaceState(navState(target),"");
  setMode(target);
});
function navigate(view) {
  if (view===mode) return;
  if (view==="overview" && history.state?.salesView===mode) {history.back();return;}
  if (mode==="overview") history.pushState(navState(view),"");
  else history.replaceState(navState(view),"");
  setMode(view);
}


function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function card(title, cls = "") {
  const node = el("section", null, ("card " + cls).trim());
  if (title) node.append(el("h2", title));
  return node;
}
function line(parent, label, value, cls) {
  const row = el("div", null, "line");
  row.append(el("span", label), el("strong", value, cls));
  parent.append(row);
}
function details(title, build, source) {
  abortBreakdown();
  $("detail-title").textContent = title;
  $("detail-content").replaceChildren();
  build($("detail-content"));
  if (!$("details").open) openModal("details",source);
}
function rowButton(title, value, note, action, showChevron = true) {
  const button = el("button", null, "row-button"), label = el("span", null, "row-label");
  button.type = "button";
  label.append(el("strong", title));
  if (note) label.append(el("small", note));
  button.append(label, el("strong", value));
  if (showChevron) {
    const chevron=el("span","›","chevron"); chevron.setAttribute("aria-hidden","true"); button.append(chevron);
  }
  button.addEventListener("click", action);
  return button;
}
function periodDates() {
  const today = moscowDay();
  if (period === "custom") return custom;
  if (period === "yesterday") {
    const yesterday = moveDays(today, -1);
    return {date_from:yesterday, date_to:yesterday};
  }
  return {date_from:moveDays(today, {"7d":-6,"30d":-29}[period] || 0), date_to:today};
}
function sync() {
  document.body.dataset.view=mode;
  $("heading").textContent = labels[mode];
  $("filters").hidden = mode === "more";

  $("plan-wrap").hidden = mode !== "plans";
  $("category-wrap").hidden = mode !== "rating";
  for (const b of document.querySelectorAll("[data-view]")) {
    if (b.dataset.view === mode) b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");
  }
  for (const b of document.querySelectorAll("[data-period]")) b.setAttribute("aria-pressed", String(b.dataset.period === period));
  document.querySelector("nav.tabs .frame").style.setProperty("--pill-index",Object.keys(labels).indexOf(mode));
  const periodIndex=["1d","yesterday","7d","30d"].indexOf(period);
  const presetBar=$("filters").querySelector(".period");
  presetBar.dataset.hasPreset=String(periodIndex>=0);
  if(periodIndex>=0) presetBar.style.setProperty("--pill-index",periodIndex);
  $("choose-dates").setAttribute("aria-pressed", String(period === "custom"));
  const d = periodDates();
  $("date-label").textContent = period === "custom" ? shortDate.format(utc(d.date_from)) + (d.date_from===d.date_to ? "" : " — " + shortDate.format(utc(d.date_to))) : "";
  for (const button of document.querySelectorAll("[data-plan]")) button.setAttribute("aria-pressed",String(button.dataset.plan===planChannel));
  for (const button of document.querySelectorAll("[data-category]")) button.setAttribute("aria-pressed",String(button.dataset.category===category));
  $("choose-restaurants").disabled = false;
  $("restaurant-label").textContent = !selected ? "Все рестораны" :
    selected.length===1 ? (directory.get(selected[0]) || "1 ресторан") : "Выбрано: " + selected.length;
}
function comparisonDetails(title, metric, rows, current, previous, formatter, diffFormatter, subtitle, decorate, source) {
  details(title, target => {
    if (subtitle) target.append(el("p",subtitle,"muted comparison-period"));
    if (decorate) decorate(target);
    const valueText = value => value == null ? "—" : formatter(value);
    function changeCells(change, now, prior) {
      const delta=now == null || prior == null ? null : now-prior;
      change.append(el("strong",delta == null ? "—" : signed(delta,diffFormatter)));
      if (delta > 0) change.classList.add("positive");
      if (delta < 0) change.classList.add("negative");
      const relative=prior>0 && delta != null ? delta/prior : null;
      if (metric!=="discount_share" && Number.isFinite(relative)) {
        change.append(el("small",signed(relative,asPercent),"comparison-percent"));
      }
    }
    const company=el("section",null,"comparison-company");
    company.append(el("h3",selected ? "По выбранным ресторанам" : "По компании"));
    const totals=el("div",null,"comparison-totals");
    for (const [label,value] of [["Сейчас",current],["Было",previous],["Разница",null]]) {
      const group=el("div"); group.append(el("small",label,"comparison-label"));
      const item=el("div",null,"comparison-value");
      if (label==="Разница") changeCells(item,current,previous);
      else item.append(el("strong",valueText(value)));
      group.append(item); totals.append(group);
    }
    company.append(totals);target.append(company);
    const table = el("table",null,"timeline comparison-table");
    table.setAttribute("aria-label", title);
    const headers = table.createTHead().insertRow(), body = table.createTBody();
    let sort = "current", descending = true;
    const sortButtons = {};
    for (const [label,key] of [["Ресторан",null],["Сейчас","current"],["Было",null],["Разница","delta"]]) {
      const th=el("th"); th.scope="col"; headers.append(th);
      if (!key) th.textContent=label;
      else {
        const button=el("button",label,"table-sort"); th.append(button); sortButtons[key]={th,button,label};
        button.addEventListener("click",() => {descending=sort===key ? !descending : key==="current"; sort=key; draw();});
      }
    }
    function append(name, now, prior) {
      const row=body.insertRow(), label=el("th",name); label.scope="row"; row.append(label);
      for (const value of [now,prior]) row.insertCell().textContent=valueText(value);
      changeCells(row.insertCell(),now,prior);
    }
    function draw() {
      body.replaceChildren();
      for (const [key,{th,button,label}] of Object.entries(sortButtons)) {
        th.setAttribute("aria-sort",key===sort ? (descending ? "descending" : "ascending") : "none");
        button.textContent=label;
      }
      const value = row => sort==="current" ? row.current?.[metric] :
        row.current?.[metric] == null || row.previous?.[metric] == null ? null : row.current[metric]-row.previous[metric];
      for (const row of [...(rows || [])].sort((a,b) => {
        const x=value(a),y=value(b);
        return (x==null)-(y==null) || (x!=null && y!=null ? (descending ? y-x : x-y) : 0) || a.name.localeCompare(b.name,"ru");
      })) append(row.name,row.current?.[metric],row.previous?.[metric]);
    }
    draw(); target.append(table);
  }, source);
}
function historyCoverageText(data) {
  const c=data.history_coverage;
  if (!c || !Number.isSafeInteger(c.stored_point_days) ||
      !Number.isSafeInteger(c.requested_point_days) || c.stored_point_days<0 ||
      c.requested_point_days<=0 || c.stored_point_days>=c.requested_point_days) return "";
  return "Сохранено в WOKKER: "+c.stored_point_days+" из "+c.requested_point_days+
    " пар «ресторан × день». Итог только по сохранённым данным.";
}
function liveText(data) {
  const d=periodDates(), live=period === "1d" ? data.live_today : null;
  const isLive=live?.turnover != null;
  return {amount:!isLive&&!data.has_data ? "—" : live?.confirmed_empty === true
      ? confirmedZeroMoney.format(0) : money(isLive ? live.turnover : data.turnover),
    stamp:isLive && live.loaded_at ? "Последнее обновление: " + live.loaded_at + " МСК" :
      !isLive && !data.has_data ? "Нет данных за выбранный период." :
        data.cutoff_hour == null ? periodText(d.date_from,d.date_to) :
        "Завершённые часы до " + String(data.cutoff_hour).padStart(2,"0") + ":00 МСК"};
}
const svgNS="http://www.w3.org/2000/svg";
const finite=v=>typeof v==="number"&&Number.isFinite(v);
const knownCheck=v=>Number.isSafeInteger(v)&&v>=0;
const checksText=v=>knownCheck(v)?number.format(v)+" шт.":"—";
const matchKopecks=(a,b)=>finite(a)&&finite(b)&&Math.abs(a-b)<=.05;
function makeSvg(tag,attrs={}){
  const n=document.createElementNS(svgNS,tag);
  for(const [key,value] of Object.entries(attrs)) n.setAttribute(key,String(value));
  return n;
}
function pairedTurnover(data){
  if (!Array.isArray(data.timeline)||!data.has_data||!finite(data.previous_turnover)) return [];
  let actual=0, previous=0, unpaired=false;
  const points=[];
  for(const [index,row] of data.timeline.slice(0,367).entries()){
    if(!row||row.actual!=null&&!finite(row.actual)||row.previous!=null&&!finite(row.previous)) return [];
    actual+=row.actual??0; previous+=row.previous??0;
    // Reconcile all source totals, but display only the 09:00–24:00 working window.
    const hour=/^(\d{2}):00$/.exec(row.label);
    if(hour&&Number(hour[1])<9)continue;
    // Do not turn a missing working-hour bucket into an observed point.
    if(!finite(row.actual)||!finite(row.previous)){unpaired=true;continue;}
    const label=hour&&Number(hour[1])<=23 ? String(Number(hour[1])+1).padStart(2,"0")+":00" :
      /^\d{4}-\d{2}-\d{2}$/.test(row.label) ? row.label.slice(8)+"."+row.label.slice(5,7) : "";
    const priorLabel=/^\d{4}-\d{2}-\d{2}$/.test(row.previous_label||"") ? row.previous_label.slice(8)+"."+row.previous_label.slice(5,7) : null;
    if(!label) return [];
    const slot=hour?Number(hour[1]):Math.round((utc(row.label)-utc(data.date_from))/86400000);
    points.push({label,priorLabel,actual,previous,index:Number.isInteger(slot)?slot:index});
  }
  if(!matchKopecks(actual,data.turnover)||!matchKopecks(previous,data.previous_turnover)) return [];
  const connected=points.some((p,i)=>i>0&&p.index===points[i-1].index+1);
  const single=points.length===1&&!unpaired&&Number.isInteger(data.cutoff_hour)&&
    points[0].label===String(data.cutoff_hour).padStart(2,"0")+":00";
  return connected||single?points:[];
}
function turnoverPicture(points,index,overview=false){
  const w=330,h=overview?110:172,left=overview?4:57,right=w-9,top=9,bottom=h-22;
  const a=points.flatMap(p=>[p.actual,p.previous]),max=Math.max(0,...a),min=Math.min(0,...a);
  const hourly=points.every(p=>/^\d{2}:00$/.test(p.label));
  const start=hourly?8:points[0].index,end=hourly?23:points.at(-1).index;
  const scale=Math.max(1,max-min),extent=end-start||1;
  // Hour bucket index denotes the beginning; its point is shown at the closing boundary.
  const x=p=>!hourly&&points.length===1?(left+right)/2:left+(right-left)*(p.index-start)/extent;
  const y=v=>bottom-(bottom-top)*(v-min)/scale;
  const s=makeSvg("svg",{viewBox:"0 0 "+w+" "+h,"aria-hidden":"true"});
  s.classList.add("turnover-picture");
  if(overview)s.classList.add("turnover-overview");
  if(overview){
    for(const v of new Set([max,min+(max-min)*.5,min])){
      s.append(makeSvg("line",{x1:left,x2:right,y1:y(v),y2:y(v),class:"turnover-grid"}));
    }
  } else {
    const labels=[max,min+(max-min)*.5,min];
    if(max===min)labels.splice(1);
    const axis=new Intl.NumberFormat("ru",{notation:"compact",maximumFractionDigits:1});
    for(const v of new Set(labels)){
      const line=makeSvg("line",{x1:left,x2:right,y1:y(v),y2:y(v),class:"turnover-grid"}),t=makeSvg("text",{x:left-6,y:y(v)+3,"text-anchor":"end"});
      t.textContent=axis.format(v);s.append(line,t);
    }
    const p=points[index];
    s.append(makeSvg("line",{x1:x(p),x2:x(p),y1:top,y2:bottom,class:"turnover-grid turnover-cursor"}));
  }
  const ticks=hourly?[9,12,15,18,21,24].map(hour=>({index:hour-1,label:String(hour).padStart(2,"0")+":00"})):
    [...new Set([0,Math.floor(points.length/2),points.length-1])].map(k=>points[k]);
  for(const [k,a] of ticks.entries()){
    const text=makeSvg("text",{x:x(a),y:h-5,"text-anchor":ticks.length===1?"middle":k===0?"start":k===ticks.length-1?"end":"middle"});
    text.textContent=a.label;s.append(text);
  }
  if(overview){
    const fill=makeSvg("linearGradient",{id:"turnover-overview-fill",x2:"0",y2:"1"});
    fill.append(makeSvg("stop",{offset:"0","stop-color":"#9b3047","stop-opacity":".2"}),
      makeSvg("stop",{offset:"1","stop-color":"#9b3047","stop-opacity":"0"}));
    const defs=makeSvg("defs");defs.append(fill);s.append(defs);
    const segments=[];
    for(const [i,p] of points.entries()){
      if(!i||p.index!==points[i-1].index+1)segments.push([]);
      segments.at(-1).push(p);
    }
    for(const part of segments){
      if(part.length<2)continue;
      s.append(makeSvg("polygon",{points:[x(part[0])+","+bottom,
        ...part.map(p=>x(p)+","+y(p.actual)),x(part.at(-1))+","+bottom].join(" "),
        fill:"url(#turnover-overview-fill)",stroke:"none"}));
    }
  }
  for(const key of ["previous","actual"]){
    let d="";
    for(const [i,p] of points.entries())d+=(i&&p.index===points[i-1].index+1?" L":" M")+x(p)+" "+y(p[key]);
    s.append(makeSvg("path",{d:d.trim(),class:"turnover-"+key}));
    const p=points[index];
    if(!overview||key==="actual"||points.length===1)s.append(makeSvg("circle",{cx:x(p),cy:y(p[key]),r:4,class:"turnover-dot-"+key}));
  }
  return s;
}
function showTurnoverDialog(data,points,d){
  details("Товарооборот", box=>{
    const prior=data.previous_date_from?periodText(data.previous_date_from,data.previous_date_to):null;
    box.append(el("p",periodText(d.date_from,d.date_to)+(prior?" / "+prior:"")+
      (data.cutoff_hour==null?"":" · до "+String(data.cutoff_hour).padStart(2,"0")+":00 МСК"),"muted"));
    const panel=card("Оборот нарастающим итогом","turnover-panel");
    const picture=el("div"),picker=el("select"),label=el("label","Время или дата","turnover-picker"),values=el("div");
    const hourButtons=el("div",null,"turnover-hours");
    hourButtons.setAttribute("role","group");hourButtons.setAttribute("aria-label","Выбрать час");
    const useButtons=points.length<=24&&points.every(p=>p.label.includes(":"));
    for(const [i,p] of points.entries()){
      const opt=el("option",p.label);opt.value=String(i);picker.append(opt);
      if(useButtons){
        const button=el("button",p.label);button.type="button";
        button.addEventListener("click",()=>{picker.value=String(i);draw()});
        hourButtons.append(button);
      }
    }
    label.append(picker);panel.append(picture,useButtons?hourButtons:label);box.append(panel,values);
    const draw=()=>{
      const i=Number(picker.value),p=points[i];
      picture.replaceChildren(turnoverPicture(points,i));
      [...hourButtons.children].forEach((b,j)=>b.setAttribute("aria-pressed",String(j===i)));
      const block=card("К "+p.label+(p.label.includes(":")?" МСК":p.priorLabel?" / "+p.priorLabel:""),"turnover-panel");
      line(block,"Сейчас",money(p.actual));line(block,"Было",money(p.previous));
      const delta=p.actual-p.previous;
      line(block,"Разница",signed(delta,money)+(p.previous>0?" · "+signed(delta/p.previous,asPercent):""),delta<0?"negative":delta>0?"positive":"");
      values.replaceChildren(block);
    };
    picker.value=String(points.length-1);picker.addEventListener("change",draw);draw();
  });
}
function basisSwitch(selected,change){
  const wrap=el("div",null,"mix-switch");
  wrap.setAttribute("role","group");wrap.setAttribute("aria-label","Показатель структуры продаж");
  for(const [key,label] of [["turnover","По ТО"],["checks","По чекам"]]){
    const b=el("button",label);b.type="button";b.dataset.basis=key;b.setAttribute("aria-pressed",String(key===selected));
    b.addEventListener("click",()=>change(key));wrap.append(b);
  }
  wrap.style.setProperty("--pill-index",selected==="checks"?1:0);
  return wrap;
}

function showOverview(data) {
  const report = $("report"), d = periodDates(), live = period === "1d" ? data.live_today : null;
  const hero = card(null, "hero");
  hero.setAttribute("aria-label","Товарооборот");
  const isLive = live?.turnover != null, headline=liveText(data);
  const amount=el("strong",headline.amount,"amount"), stamp=el("p",headline.stamp,"muted");
  amount.id="live-amount"; stamp.id="live-stamp";
  hero.append(amount,stamp);
  const coverageText=historyCoverageText(data);
  if(coverageText) hero.append(el("small",coverageText,"muted"));
  const points=pairedTurnover(data);
  if(points.length){
    const graph=el("button",null,"turnover-trigger");
    graph.type="button";graph.setAttribute("aria-label","Открыть график товарооборота");
    graph.setAttribute("aria-description",points.length===1?"Одна сопоставимая часовая точка; линии пока нет":"Сплошная линия показывает выбранный период, пунктир – период сравнения");
    graph.append(turnoverPicture(points,points.length-1,true));
    graph.addEventListener("click",()=>showTurnoverDialog(data,points,d));hero.append(graph);
    if(points.length===1) hero.append(el("small","Сравнение до "+points[0].label+" МСК · одна часовая точка","muted"));
  } else if(isLive && data.has_data && Number.isInteger(data.cutoff_hour)) {
    hero.append(el("small","Почасовой график пока недоступен: не хватает сопоставимых данных.","muted"));
  }
  report.append(hero);
  if (!data.has_data && !isLive) $("status").textContent = "За этот период данных нет.";
  const prior = data.previous_turnover;
  const comparison = card(null,"weekly-comparison");
  const title=d.date_from===d.date_to ? "К прошлой неделе" : "Сравнение периодов";
  const open=el("button",null,"comparison-open");
  open.type="button";open.setAttribute("aria-haspopup","dialog");
  const summary=el("span",null,"weekly-summary");
  const cutoff=data.cutoff_hour == null ? "" : " · до " + String(data.cutoff_hour).padStart(2,"0") + ":00 МСК";
  summary.append(el("strong",title,"comparison-title"),el("small",(finite(prior)?money(prior):"Нет базы сравнения")+cutoff,"muted"));
  const difference=data.has_data && finite(data.turnover) && finite(prior) ? data.turnover-prior : null;
  const delta=difference!=null && prior>0 ? difference/prior : null;
  const change=el("strong",difference==null ? "—" : signed(difference,money) +
    (delta==null ? "" : " · " + signed(delta,percent.format)),
    "weekly-change"+(difference>0?" positive":difference<0?" negative":""));
  open.append(summary,change);
  const baseline = data.previous_date_from ?
    periodText(d.date_from,d.date_to) + " / " + periodText(data.previous_date_from,data.previous_date_to) : "";
  open.addEventListener("click",() => comparisonDetails("Сравнение по ресторанам","sales",data.comparisons,
    data.has_data ? data.turnover : null,prior,money,money,baseline));
  comparison.append(open);
  report.append(comparison);
  const metrics = el("div",null,"metrics");
  for (const [key,label,formatter,diffFormatter] of [
    ["checks","Чеки",number.format,v => number.format(v) + " шт."],
    ["avg_check","Средний чек",money,money],
    ["discount_share","Скидки",asPercent,v => number.format(v*100) + " п. п."],
  ]) {
    const isDiscount = key === "discount_share", monthly = data.discount_month;
    const monthlyTile = isDiscount && period !== "1d";
    const value = monthlyTile ? monthly?.current : data.metrics?.[key];
    const previous = monthlyTile ? monthly?.previous : data.previous_metrics?.[key];
    const change = value == null || previous == null ? null : value-previous;
    const shown = value == null ? "—" : formatter(value);
    const caption = change == null ? "Нет сравнения" : change === 0 ? "Без изменений" : signed(change,diffFormatter);
    const button = el("button",null,"metric");
    const tone=isDiscount ? "" : change > 0 ? "positive" : change < 0 ? "negative" : "";
    button.append(el("span",label),el("strong",shown),el("small",caption,"metric-change "+tone));
    const monthSubtitle = monthly ? periodText(monthly.start,monthly.end) + " / " +
      periodText(monthly.previous_start,monthly.previous_end) + " · Сравнение: " +
      (monthly.matched ?? 0) + " из " + (monthly.total ?? 0) + " ресторанов" : "Нет завершённых дней для сравнения";
    const monthLink = isDiscount && !monthlyTile && monthly ? target => {
      const openMonth = el("button","Скидки за месяц","link");
      openMonth.type = "button";
      openMonth.addEventListener("click", () => comparisonDetails("Скидки за месяц",key,monthly.restaurants,
        monthly.current,monthly.previous,formatter,diffFormatter,monthSubtitle,undefined,button));
      target.append(openMonth);
    } : undefined;
    button.addEventListener("click", () => comparisonDetails(label + " по ресторанам",key,
      monthlyTile ? monthly?.restaurants : data.comparisons,value,previous,formatter,diffFormatter,
      monthlyTile ? monthSubtitle : baseline,monthLink,key==="checks"||isDiscount?button:null));
    metrics.append(button);
  }
  report.append(metrics);
  const block=card(null,"sales-mix");
  const heading=el("button","Структура продаж","section-button"), banner=el("div",null,"sales-mix-heading");
  const amountRows=el("div");amountRows.id="channel-amounts";
  const caption=el("p",null,"muted mix-caption");
  function channelDetail(key,basis=salesMixBasis){
    const item=data.channels?.find(x=>x.key===key), counts=basis==="checks";
    const metric=key+(counts?"_checks":"");
    const headline=top=>{
      const cards=el("div",null,"channel-headline");
      for(const [title,now,before,format] of [
        ["Товарооборот",item?.turnover,item?.previous,money],["Чеки",item?.checks,item?.previous_checks,checksText],
      ]){
        const panel=el("div",null,"channel-metric");
        panel.append(el("small",title),el("strong",format(now)));
        if(finite(now)&&finite(before)){
          const delta=now-before;
          panel.append(el("small",signed(delta,format)+(before>0?" · "+signed(delta/before,asPercent):""),
            "metric-change "+(delta<0?"negative":delta>0?"positive":"")));
        }
        cards.append(panel);
      }
      top.append(cards,basisSwitch(basis,next=>{if(next!==basis){
        channelDetail(key,next);
        $("detail-content").querySelector('.mix-switch [aria-pressed=true]')?.focus({preventScroll:true});
      }}));
    };
    comparisonDetails(channelNames[key]+" по ресторанам",metric,data.comparisons,
      counts?item?.checks:item?.turnover,counts?item?.previous_checks:item?.previous,
      counts?checksText:money,counts?checksText:money,
      (data.cutoff_hour==null?"":"Оба дня до "+String(data.cutoff_hour).padStart(2,"0")+":00 МСК · ")+baseline,
      headline);
  }
  heading.addEventListener("click",()=>{
    $("channel-choices").replaceChildren(...Object.entries(channelNames).map(([key,name])=>rowButton(name,"",null,()=>channelDetail(key))));
    openModal("channels-dialog");
  });
  const switcher=basisSwitch(salesMixBasis,key=>{
    if (salesMixBasis===key) return;
    salesMixBasis=key;
    switcher.style.setProperty("--pill-index",key==="checks"?1:0);
    for(const button of switcher.children) button.setAttribute("aria-pressed",String(button.dataset.basis===key));
    paintChannels();
    reveal(amountRows,true);
    reveal(caption,true);
  });
  banner.append(heading,switcher);
  block.append(banner,amountRows,caption);
  function paintChannels() {
    const counts=salesMixBasis==="checks", current=data.live_today?.channels;
    const useLive=!counts&&period==="1d"&&Array.isArray(current);
    const source=useLive ? current.map(item=>({
      key:item.type==="Зал"?"hall":Object.keys(channelNames).find(k=>channelNames[k]===item.type)||"other",
      amount:item.sales,
    })) : (data.channels||[]).filter(item=>!counts||item.turnover!=null||item.checks!=null)
      .map(item=>({key:item.key,amount:counts?item.checks:item.turnover,
        hadTurnover:finite(item.turnover)&&item.turnover!==0,coverage:item.checks_coverage}));
    const total=counts?data.metrics?.checks:useLive?data.live_today.turnover:data.turnover, format=counts?checksText:money;
    const channelOrder=Object.keys(channelNames);
    const visible=source.filter(item=>Object.hasOwn(channelNames,item.key)&&(counts
        ? (knownCheck(item.amount) ? item.amount!==0||item.hadTurnover : true)
        : finite(item.amount)&&item.amount!==0))
      .sort((a,b)=>channelOrder.indexOf(a.key)-channelOrder.indexOf(b.key));
    amountRows.replaceChildren();
    const cut=counts&&data.cutoff_hour!=null?" · до "+String(data.cutoff_hour).padStart(2,"0")+":00 МСК":"";
    const totalKnown=counts?knownCheck(total):finite(total);
    caption.classList.toggle("mix-total",totalKnown);
    caption.hidden=!totalKnown&&!counts;
    const totalShare=el("small",null,"channel-share");
    if (totalKnown) {
      const label=el("span","Итого");
      if (cut) label.append(el("small",cut.slice(3),"mix-cutoff"));
      caption.replaceChildren(label,el("strong",format(total)),totalShare);
    } else caption.textContent=counts?"Общее число чеков не подтверждено"+cut:"";
    if(!visible.length){
      amountRows.append(el("p",counts?"Нет данных о чеках по каналам":"Нет продаж в каналах за период","muted"));
      return;
    }
    const sum=visible.reduce((acc,item)=>acc+(finite(item.amount)?item.amount:0),0);
    const shares=totalKnown&&sum>0&&(counts?sum===total:matchKopecks(sum,total))&&
      visible.every(item=>counts?knownCheck(item.amount):finite(item.amount)&&item.amount>=0);
    if(shares){
      const bar=makeSvg("svg",{viewBox:"0 0 1000 7",preserveAspectRatio:"none","aria-hidden":"true"});
      bar.classList.add("channel-mix");
      let edge=0;
      for(const [i,item] of visible.entries()){
        const end=i===visible.length-1?1000:edge+1000*item.amount/sum;
        const segment=makeSvg("rect",{x:edge,width:end-edge,height:7});
        segment.dataset.channel=item.key;bar.append(segment);edge=end;
      }
      amountRows.append(bar);
      totalShare.textContent=asPercent(1);
    } else if(counts&&totalKnown){
      const known=visible.filter(item=>knownCheck(item.amount)).length;
      const explanation=known===0 ? "Нет данных о числе чеков по каналам."
        : known<visible.length ? "Доли скрыты: не по всем каналам есть число чеков."
        : "Доли скрыты: чеки по каналам не сходятся с общим итогом.";
      amountRows.append(el("p",explanation,"muted mix-caption"));
    }
    const columnLabels=el("div",null,"mix-column-labels");
    columnLabels.append(el("span","Канал"),el("span",counts?"Чеки":"Сумма"),el("span","Доля"));
    amountRows.append(columnLabels);
    for(const item of visible){
      const c=item.coverage;
      const confirmed=c?.confirmed_checks;
      const partialChecks=c?.confirmed_partial_checks;
      const hasPartial=Number.isSafeInteger(partialChecks)&&partialChecks>=0;
      const hasConfirmed=Number.isSafeInteger(confirmed)&&confirmed>=0;
      const unassessed=Number.isSafeInteger(c?.unassessed_points)&&c.unassessed_points>0?c.unassessed_points:0;
      const partial=counts&&!knownCheck(item.amount)&&c&&Number.isSafeInteger(c.confirmed_points)&&
        Number.isSafeInteger(c.points_with_rows)&&c.confirmed_points>=0&&c.confirmed_points<=c.points_with_rows&&
        (c.confirmed_points<c.points_with_rows||unassessed>0)&&
        ((hasConfirmed&&c.confirmed_points>0)||hasPartial);
      const pointWord=unassessed%10===1&&unassessed%100!==11?"точка":
        [2,3,4].includes(unassessed%10)&&![12,13,14].includes(unassessed%100)?"точки":"точек";
      const extra=unassessed?" · ещё "+unassessed+" "+pointWord+" без полной сверки канала":"";
      const note=partial?"Подтверждено "+checksText((hasConfirmed?confirmed:0)+(hasPartial?partialChecks:0))+
        (hasPartial?" · полностью "+c.confirmed_points+" из "+c.points_with_rows+" точек":" · "+c.confirmed_points+" из "+c.points_with_rows+" точек с записями")+extra:
        counts&&!knownCheck(item.amount)&&unassessed?"Без полной сверки канала: ещё "+unassessed+" "+pointWord:null;
      const b=rowButton(channelNames[item.key],format(item.amount),note,()=>channelDetail(item.key),false);
      b.classList.add("channel-row");b.dataset.channel=item.key;
      b.setAttribute("aria-haspopup","dialog");
      b.append(el("small",shares?asPercent(item.amount/sum):"","channel-share"));
      amountRows.append(b);
    }
  }
  paintChannels(); data.repaintChannels=paintChannels;
  report.append(block);

}
function planValues(row,data,configured) {
  const pace = row.pace || {};
  const plan = data.intraday ? pace.plan_to_now : row.plan;
  const fact = data.intraday ? pace.actual : row.actual;
  const complete = data.intraday ? plan != null && fact != null :
    row.plan_days === data.days && row.actual_days === data.days && fact != null;
  return {plan,fact,ratio:configured && complete && plan > 0 ? fact/plan : null,
    shown:configured ? (data.intraday && pace.actual != null ? pace.actual : row.actual) : null};
}
function planTone(ratio) {
  return ratio>=1 ? "plan-green" : ratio>=.98 ? "plan-amber" : "plan-red";
}
function planPercent(ratio) {
  // Avoid displaying 98% or 100% in the lower band due to decimal rounding.
  if (ratio<1 && ratio>=.9995) return asPercent(.999);
  if (ratio<.98 && ratio>=.9795) return asPercent(.979);
  return asPercent(ratio);
}
function planCard(title, value, note, action, company = false) {
  const node=card(null,company ? "restaurant-card plan-company" : "restaurant-card");
  const button=rowButton(title,money(value.shown),company ? "Подробнее" : null,action,false);
  button.setAttribute("aria-haspopup","dialog");
  node.append(button);
  if (value.ratio != null) {
    const progress = el("progress"); progress.max=1; progress.value=Math.max(0,Math.min(value.ratio,1));
    const pct=planPercent(value.ratio), cls=planTone(value.ratio);
    progress.setAttribute("aria-label","Выполнение плана: "+pct);
    progress.className=cls;
    node.append(progress);
    const summary=el("div",null,"line plan-summary");
    summary.append(el("strong",pct+" плана",cls),el("strong",signed(value.fact-value.plan,money),cls));
    node.append(summary);
  } else node.append(el("p",note,"muted"));
  $("report").append(node);
}
function showPlans(data) {
  const isHall = planChannel === "hall", configured = !isHall || data.hall_configured;
  const items = data.restaurants.map(row => ({row,value:planValues(row,data,configured)}))
    .sort((a,b) => (b.value.ratio ?? -Infinity) - (a.value.ratio ?? -Infinity) || a.row.name.localeCompare(b.row.name,"ru"));
  if (!configured) $("status").textContent = "Состав зала ещё не задан в Sales.";
  if (!items.length) { $("status").textContent = "Нет данных по ресторанам за выбранный период."; return; }
  const comparable=items.filter(({row,value})=>configured && value.plan!=null && value.plan>=0 && value.fact!=null &&
    (data.intraday ? /^([01]\d|2[0-3]):[0-5]\d$/.test(row.pace?.as_of || "") && (row.plan===0 || row.pace?.history_days>=2) :
      row.actual_days===data.days && row.plan_days===data.days));
  const observed=items.filter(({value})=>value.shown!=null);
  const sum=(rows,key)=>rows.reduce((total,row)=>total+row.value[key],0);
  const plan=sum(comparable,"plan"), fact=sum(comparable,"fact"), hasPair=plan>0 && comparable.length>0;
  const title=selected ? "По выбранным ресторанам" : "По компании";
  const ratio=hasPair ? fact/plan : null, shown=hasPair ? fact : observed.length ? sum(observed,"shown") : null;
  const coverage="Сравнение: "+comparable.length+" из "+items.length+" ресторанов";
  const noPlan=configured ? "Нет сопоставимого плана" : "Канал «Зал» не настроен";
  planCard(title,{shown,plan,fact,ratio},noPlan,()=>details(title,box=>{
    const d=periodDates();
    box.append(el("p",periodText(d.date_from,d.date_to)+" · "+(isHall?"Зал":"Все каналы"),"muted"));
    line(box,"Факт",money(shown));
    line(box,data.intraday ? "План к этому времени" : "План",money(hasPair ? plan : null));
    if (hasPair) {
      line(box,"Выполнение",planPercent(ratio),planTone(ratio));
      line(box,"Разница",signed(fact-plan,money),planTone(ratio));
    } else box.append(el("p",noPlan,"muted"));
    box.append(el("p",coverage,"muted"));
    const list=el("section",null,"plan-company-points");
    list.append(el("h3","Рестораны"));
    for (const {row,value} of items) line(list,row.name,planPercent(value.ratio),value.ratio==null ? "muted" : planTone(value.ratio));
    box.append(list);
  }),true);
  if (hasPair && comparable.length<items.length) document.querySelector(".plan-company").append(el("p",coverage,"muted"));
  for (const {row,value} of items) {
    const note=!configured ? "Канал «Зал» не настроен" : row.plan==null ? "План не задан" : row.plan===0 ? "План равен нулю" :
      data.intraday && (row.pace?.history_days ?? 0)<2 ? "История: "+(row.pace?.history_days ?? 0)+" из 3 · нужно 2" :
      data.intraday && !row.pace?.as_of ? "Нет снимка iiko на сегодня" : "Нет данных по выручке";
    planCard(row.name,value,note,() => details(row.name, box => {
      const d=periodDates(), pace=row.pace;
      box.append(el("p",periodText(d.date_from,d.date_to) + " · " + (isHall ? "Зал" : "Все каналы"),"muted"));
      if (data.intraday && pace?.as_of) box.append(el("h3","На "+pace.as_of+" МСК"));
      line(box,"Факт",money(value.shown));
      line(box,data.intraday ? "План к этому времени" : "План",money(value.plan));
      if (value.ratio != null) line(box,"Выполнение",planPercent(value.ratio),planTone(value.ratio));
      else box.append(el("p",note,"muted"));
      if (data.intraday) line(box,"План на день",money(row.plan));
      if (data.intraday && pace?.hourly_plan?.some(amount=>amount>0)) hourlyPlan(box,pace);
      const detail=el("section");
      box.append(detail);
      detail.append(el("p","Загружаем чеки и каналы…","muted"));
      void restaurantBreakdown(detail,row.key,d,isHall);
    }));
  }
}
function hourlyPlan(box,pace) {
  const h=el("h3","План по часам"), graph=document.createElementNS("http://www.w3.org/2000/svg","svg");
  const values=pace.hourly_plan, max=Math.max(...values), start=values.findIndex(v=>v>0);
  const end=values.length-1-[...values].reverse().findIndex(v=>v>0), step=280/(end-start+1);
  graph.setAttribute("viewBox","0 0 280 90"); graph.setAttribute("role","img");
  graph.setAttribute("aria-label","Распределение плана по часам");
  graph.classList.add("hourly-chart");
  const active=parseInt(pace.as_of,10);
  for (let i=start;i<=end;i++) {
    const bar=document.createElementNS(graph.namespaceURI,"rect"), x=(i-start)*step, height=70*values[i]/max;
    for (const [attr,val] of Object.entries({x:x+step*.18,y:72-height,width:step*.64,height,rx:3,
      fill:i===active ? "#932435" : i<active ? "#dcaeb9" : "#e3eaf1"})) bar.setAttribute(attr,val);
    graph.append(bar);
    if (i===start || i===end || i===active && i>start+1 && i<end-1) {
      const text=document.createElementNS(graph.namespaceURI,"text");
      text.setAttribute("x",Math.max(14,Math.min(266,x+step/2)));text.setAttribute("y",87);
      text.setAttribute("text-anchor","middle");text.textContent=String(i).padStart(2,"0")+":00";graph.append(text);
    }
  }
  box.append(h,el("p","Тот же день недели · "+pace.history_days+" из 3 недель","muted"),graph);
  if (Number.isInteger(active) && active>=0 && active<=23 && pace.plan_to_now!=null) {
    const preceding=values.slice(0,active).reduce((a,b)=>a+b,0);
    line(box,"До "+String(active).padStart(2,"0")+":00 · накопительно",money(preceding));
    line(box,"Текущий час целиком",money(values[active]));
    line(box,"Из них к "+pace.as_of,money(Math.max(0,pace.plan_to_now-preceding)));
  }
}
async function restaurantBreakdown(target,key,d,isHall) {
  abortBreakdown();
  const controller = new AbortController();
  breakdownRequest = controller;
  try {
    const isToday=d.date_from===moscowDay() && d.date_to===d.date_from;
    const r=await fetch("/api/portal/sales/overview",{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json"},body:JSON.stringify({mobile_summary:true,channel:"all",restaurant_key:key,
        ...(isToday ? {period:"1d"} : {period:"custom",...d})}),signal:controller.signal});
    if (controller.signal.aborted || !target.isConnected || !$("details").open) return;
    if (r.status===401) {window.location.replace("/"); return;}
    if (!r.ok) throw new Error();
    const res=await r.json();
    if (controller.signal.aborted || !target.isConnected || !$("details").open) return;
    target.replaceChildren();
    if (res.cutoff_hour!=null) target.append(el("p","Чеки и каналы до "+String(res.cutoff_hour).padStart(2,"0")+":00 МСК","muted"));
    line(target,isHall ? "Чеки по всем каналам" : "Чеки",res.metrics?.checks==null ? "Нет данных" : number.format(res.metrics.checks));
    target.append(el("h3",isHall ? "Каналы продаж · все" : "Каналы продаж"));
    const stats=res.comparisons?.[0]?.current;
    if (!stats) target.append(el("p","Разбивка пока недоступна","muted"));
    else for (const [key,label] of Object.entries(channelNames)) {
      if (key==="other" && !stats[key]) continue;
      line(target,label,money(stats[key]));
    }
  } catch {
    if (!controller.signal.aborted && target.isConnected && $("details").open) target.replaceChildren(el("p","Не удалось загрузить чеки и каналы.","muted"));
  } finally {if (breakdownRequest === controller) breakdownRequest=null;}
}
function showRating(data) {
  const block=card("Цель на ресторан","rating-goal");
  block.append(el("strong",data.period_goal == null ? "—" : number.format(data.period_goal) + " шт."));
  const table=card(null,"rating-board"), header=el("div",null,"line");
  const sort=el("button",null,"table-sort"), list=el("div");
  sort.disabled=!data.rows.length;
  header.append(el("span","Ресторан"),sort);
  table.append(header,list);
  function paint() {
    sort.textContent=ratingDescending ? "Продано ↓" : "Продано ↑";
    sort.setAttribute("aria-label",ratingDescending ? "Продано, от большего к меньшему" : "Продано, от меньшего к большему");
    list.replaceChildren();
    for (const row of [...data.rows].sort((a,b)=>
      (a.quantity==null)-(b.quantity==null) || (a.quantity!=null && b.quantity!=null ?
        (ratingDescending ? b.quantity-a.quantity : a.quantity-b.quantity) : 0) || a.name.localeCompare(b.name,"ru"))) {
      line(list,row.name,row.quantity == null ? "Нет данных" : number.format(row.quantity)+" шт.",
        row.quantity != null && data.period_goal != null ? (row.quantity >= data.period_goal ? "positive" : "negative") : "");
    }
    if (!data.rows.length) list.append(el("p",data.configured ? "Нет доступных ресторанов." : "Категория не настроена в Sales.","muted"));
  }
  sort.addEventListener("click",()=>{ratingDescending=!ratingDescending;paint();});
  paint();
  $("report").append(block,table);
  if (!data.configured) $("status").textContent = "Товары категории или кассовый канал ещё не настроены.";
  else if (data.rows.some(row=>row.quantity == null)) $("status").textContent = "Данные за выбранный период ещё не полные.";
}
function clearReport() {
  abortBreakdown();
  $("report").replaceChildren();
  $("detail-content").replaceChildren();
  $("detail-title").textContent = "";
  if ($("details").open) closeModal($("details"));
}
async function load(quiet = false, liveOnly = false) {
  if (quiet && (pending || mode === "more" || document.visibilityState !== "visible" || document.querySelector("dialog[open]"))) return;
  const view = mode, d = periodDates(), requestedDay = moscowDay();
  const body = view === "overview" ? {period,mobile_summary:true,channel:"all",...(liveOnly ? {mobile_refresh:true} : {}),
    ...(period === "custom" ? d : {}), ...(selected ? {restaurant_keys:selected} : {})} :
    view === "plans" ? {...d,channel:planChannel,...(selected ? {restaurant_keys:selected} : {})} :
    {...d,category,restaurant_keys:selected || []};
  const key = JSON.stringify([view,requestedDay,body]);
  // Coalesce only identical requests still in flight; never reuse an old response.
  if (!quiet && pending && !pendingQuiet && !pending.signal.aborted && pendingKey === key) {sync();return;}
  pending?.abort();
  pending = null;
  if (!quiet) {
    clearReport();
    reportData = null;
    reportMoscowDay = null;
  }
  $("retry").hidden = true;
  sync();
  if (mode === "more") {
    $("status").textContent = "";
    const block = card("Аккаунт");
    const leave=el("button","Выйти из Sales","link");
    leave.addEventListener("click",()=>openModal("leave-dialog"));
    block.append(el("p","Права и рестораны назначает администратор WOKKER.","muted"),leave);
    $("report").append(block); if(!quiet) reveal($("report")); return;
  }
  const controller = new AbortController();
  pending = controller;
  pendingKey = key;
  pendingQuiet = quiet;
  if (!quiet) $("status").textContent = "Загружаем отчёт…";
  try {
    const r = await fetch("/api/portal/sales/" + view,{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json"},body:JSON.stringify(body),signal:controller.signal});
    if (controller.signal.aborted) return;
    if (r.status === 401) {window.location.replace("/"); return;}
    if (r.status === 403 && selected) {
      clearReport(); reportData=null;
      $("status").textContent="Один из выбранных ресторанов больше недоступен. Выбери рестораны заново.";
      return;
    }
    if (r.status === 403) {clearReport(); reportData=null; directory.clear(); sync(); $("status").textContent = "Нет доступа к Sales."; return;}
    const res = await r.json();
    if (controller.signal.aborted) return;
    if (period !== "custom" && requestedDay !== moscowDay()) {
      pending=null; void load(); return;
    }
    if (!r.ok) {
      $("status").textContent = r.status === 400 && res.error ? res.error : "Отчёт временно недоступен.";
      $("retry").hidden = r.status === 400;
      return;
    }
    if (view === "overview" && period === "1d" && !liveOnly &&
        ((res.date_from && res.date_from !== requestedDay) || (res.date_to && res.date_to !== requestedDay))) {
      clearReport(); reportData=null; reportMoscowDay=null;
      $("status").textContent="Нет данных за сегодня.";
      $("retry").hidden=false;
      return;
    }
    if (liveOnly) {
      const before=reportData?.live_today, updated=res.live_today;
      if (!before || !updated || before.date !== updated.date || before.closed_revision !== updated.closed_revision) {
        pending=null; void load(true); return;
      }
      reportData.live_today=updated;
      reportData.repaintChannels?.();
      const headline=liveText(reportData);
      $("live-amount").textContent=headline.amount;
      $("live-stamp").textContent=headline.stamp;
      $("status").textContent=updated.turnover == null && !reportData.has_data ? "За этот период данных нет." : "";
      latestResultAt=Date.now();
      return;
    }
    if (quiet && document.querySelector("dialog[open]")) return;
    clearReport();
    reportData=res;
    reportMoscowDay=requestedDay;
    latestResultAt=Date.now();
    const rows = view === "overview" ? res.restaurants : view === "plans" ? res.data.restaurants : res.rows;
    if (!selected && !directory.size) directory = new Map(rows.map(row => [row.key,row.name]));
    sync();
    $("status").textContent = "";
    if (view === "overview") showOverview(res);
    else if (view === "plans") showPlans(res.data);
    else showRating(res);
    if(!quiet) reveal($("report"));
  } catch (e) {
    if (!controller.signal.aborted) {
      $("status").textContent = "Не удалось обновить отчёт.";
      $("retry").hidden = false;
    }
  } finally {if (pending===controller) pending=null;}
}
$("retry").addEventListener("click",() => load());
function refreshIfVisible() {
  if (document.visibilityState !== "visible") return;
  if (mode === "overview" && period === "1d" && reportMoscowDay && reportMoscowDay !== moscowDay()) {
    for (const dialog of document.querySelectorAll("dialog[open]")) closeModal(dialog);
    void load();
    return;
  }
  if (Date.now()-latestResultAt >= 55000) void load(true, mode==="overview" && period==="1d" && Boolean(reportData?.live_today));
}
setInterval(refreshIfVisible,60000);
document.addEventListener("visibilitychange",refreshIfVisible);
for (const b of document.querySelectorAll("[data-view]")) b.addEventListener("click",()=>navigate(b.dataset.view));
for (const b of document.querySelectorAll("[data-period]")) b.addEventListener("click",() => {
  if (period!==b.dataset.period) {period=b.dataset.period; void load();}
});
for (const b of document.querySelectorAll("[data-plan]")) b.addEventListener("click",()=>{
  if (planChannel!==b.dataset.plan) {planChannel=b.dataset.plan;void load();}
});
for (const b of document.querySelectorAll("[data-category]")) b.addEventListener("click",()=>{
  if (category!==b.dataset.category) {category=b.dataset.category;void load();}
});
for (const b of document.querySelectorAll("[data-close]")) b.addEventListener("click",()=>dismiss(b.dataset.close));
for (const dialog of document.querySelectorAll("dialog")) dialog.addEventListener("cancel",e=>{e.preventDefault();dismiss(dialog.id);});
function pickerCount() {
  const inputs=[...$("restaurant-list").querySelectorAll("input")];
  const count=inputs.filter(input=>input.checked).length;
  $("restaurant-count").textContent=inputs.length ? (count===inputs.length ? "Все рестораны" : count + " из " + inputs.length) : "";
  $("apply-restaurants").disabled=count===0;
  $("select-all").disabled=!inputs.length;
  $("clear-all").disabled=!inputs.length;
}
function renderPicker() {
  const list=$("restaurant-list"); list.replaceChildren();
  for (const [key,name] of [...directory].sort((a,b) => a[1].localeCompare(b[1],"ru"))) {
    const label=el("label"), input=el("input");
    input.type="checkbox"; input.value=key; input.checked=!selected || selected.includes(key);
    label.append(input,el("span",name)); list.append(label);
  }
  $("restaurant-search").value="";
  $("restaurant-no-match").hidden=true;
  pickerCount();
}
$("choose-restaurants").addEventListener("click",async()=>{
  directoryRequest?.abort();
  const controller=new AbortController(); directoryRequest=controller;
  $("restaurant-list").replaceChildren();
  $("restaurant-count").textContent="Загружаем рестораны…";
  $("restaurant-search").value="";$("restaurant-search").disabled=true;
  $("apply-restaurants").disabled=$("select-all").disabled=$("clear-all").disabled=true;
  $("restaurant-no-match").hidden=true;
  openModal("restaurants");
  try {
    const r=await fetch("/api/portal/sales/restaurants",{credentials:"same-origin",cache:"no-store",signal:controller.signal});
    if (controller.signal.aborted || !$("restaurants").open) return;
    if (r.status===401) {window.location.replace("/");return;}
    if (!r.ok) throw new Error();
    const res=await r.json();
    if (controller.signal.aborted || !$("restaurants").open) return;
    directory=new Map(res.restaurants.map(row=>[row.key,row.name]));
    renderPicker();
    $("restaurant-search").disabled=!directory.size;
    if (!directory.size) $("restaurant-count").textContent="Нет доступных ресторанов.";
  } catch {
    if (!controller.signal.aborted && $("restaurants").open) $("restaurant-count").textContent="Не удалось загрузить рестораны. Закрой список и попробуй снова.";
  }
});
$("restaurants").addEventListener("close",()=>directoryRequest?.abort());
$("restaurant-search").addEventListener("input",() => {
  const normalize = s => s.trim().toLocaleLowerCase("ru").replace(/ё/g,"е");
  const needle=normalize($("restaurant-search").value);
  let visible=0;
  for (const label of $("restaurant-list").children) {
    label.hidden=!normalize(label.textContent).includes(needle);
    if (!label.hidden) visible++;
  }
  $("restaurant-no-match").hidden=visible>0;
});
for (const id of ["select-all","clear-all"]) $(id).addEventListener("click",() => {
  for (const input of $("restaurant-list").querySelectorAll("input")) input.checked=id==="select-all";
  pickerCount();
});
$("restaurant-list").addEventListener("change",pickerCount);
$("restaurant-form").addEventListener("submit",event => {
  event.preventDefault();
  const next=[...$("restaurant-list").querySelectorAll("input:checked")].map(input=>input.value);
  if (!next.length || $("apply-restaurants").disabled) return;
  selected=next.length===directory.size ? null : next;
  dismiss("restaurants"); void load();
});
function earliestDay() {
  return mode==="rating" ? moveDays(moscowDay(),-29) : "1900-01-01";
}
function renderMonth() {
  const first = utc(month), today = moscowDay(), grid = $("days");
  $("month-label").textContent = formatMonth.format(first);
  const min=earliestDay();
  $("next-month").disabled = month >= today.slice(0,7) + "-01";
  $("prev-month").disabled = month <= min.slice(0,7) + "-01";
  grid.replaceChildren();
  for (let i=0;i<(first.getUTCDay()+6)%7;i++) grid.append(el("span"));
  for (const d = new Date(first); d.getUTCMonth() === first.getUTCMonth(); d.setUTCDate(d.getUTCDate()+1)) {
    const day = iso(d), b = el("button",String(d.getUTCDate()));
    b.type = "button"; b.disabled = day > today || day < min;
    b.setAttribute("aria-label",formatDay.format(d));
    b.setAttribute("aria-pressed",String(Boolean(draftStart && day >= draftStart && day <= (draftEnd || draftStart))));
    if (day===draftStart || day===draftEnd) b.classList.add("date-edge");
    b.addEventListener("click",() => {
      if (!choosingEnd) {draftStart=day; draftEnd=null; choosingEnd=true;}
      else {draftEnd=day; if (draftEnd<draftStart) [draftStart,draftEnd]=[draftEnd,draftStart]; choosingEnd=false;}
      renderMonth();
      grid.querySelector('[aria-label="' + formatDay.format(utc(day)) + '"]')?.focus();
    });
    grid.append(b);
  }
  const valid = draftStart && draftEnd && (utc(draftEnd)-utc(draftStart))/86400000 <= 366;
  $("date-preview").textContent = !draftEnd ? "Выбери начало и конец периода (для одного дня нажми его дважды)." :
    valid ? periodText(draftStart,draftEnd) : "Выбери период не длиннее 367 дней.";
  $("apply-dates").disabled = !valid;
}
function jumpMonth(delta) {
  const date = utc(month); date.setUTCMonth(date.getUTCMonth()+delta); month=iso(date); renderMonth();
}
$("choose-dates").addEventListener("click",() => {
  const d=periodDates(), min=earliestDay(), today=moscowDay();
  draftStart=d.date_from<min ? min : d.date_from;
  draftEnd=d.date_to>today ? today : d.date_to;
  if (draftEnd<draftStart) draftStart=draftEnd=today;
  choosingEnd=false; month=draftEnd.slice(0,7) + "-01";
  renderMonth(); openModal("calendar-dialog");

});
$("prev-month").addEventListener("click",() => jumpMonth(-1));
$("next-month").addEventListener("click",() => jumpMonth(1));
$("date-form").addEventListener("submit",event => {
  event.preventDefault();
  if ($("apply-dates").disabled) return;
  custom={date_from:draftStart,date_to:draftEnd}; period="custom";
  dismiss("calendar-dialog"); void load();
});
window.addEventListener("pagehide",() => {pending?.abort(); pending=null; reportData=null; clearReport(); directory.clear(); $("restaurant-list").replaceChildren(); for (const dialog of document.querySelectorAll("dialog[open]")) {delete dialog.dataset.dismissRequested;closeModal(dialog);}});
window.addEventListener("pageshow",event => {if (event.persisted) void load();});
void load();
