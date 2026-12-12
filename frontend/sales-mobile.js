"use strict";

const $ = id => document.getElementById(id);
const formatDay = new Intl.DateTimeFormat("ru", {day:"numeric", month:"long", year:"numeric", timeZone:"UTC"});
const shortDate = new Intl.DateTimeFormat("ru", {day:"2-digit", month:"2-digit", year:"numeric", timeZone:"UTC"});
const formatMonth = new Intl.DateTimeFormat("ru", {month:"long", year:"numeric", timeZone:"UTC"});
const rub = new Intl.NumberFormat("ru", {style:"currency", currency:"RUB", minimumFractionDigits:0, maximumFractionDigits:0});
const number = new Intl.NumberFormat("ru", {maximumFractionDigits:1});
const percent = new Intl.NumberFormat("ru", {style:"percent", maximumFractionDigits:1});
const money = v => v == null ? "—" : rub.format(v);
const asPercent = v => v == null ? "—" : percent.format(v);
const sign = v => v > 0 ? "+" : v < 0 ? "−" : "";
const signed = (v, formatter) => sign(v) + formatter(Math.abs(v));
const iso = date => date.toISOString().slice(0,10);
const utc = day => new Date(day + "T00:00:00Z");
const moveDays = (day, offset) => {const d = utc(day); d.setUTCDate(d.getUTCDate() + offset); return iso(d);};
const moscowDay = () => new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Moscow", year:"numeric", month:"2-digit", day:"2-digit"}).format(new Date());
const periodText = (a,b) => formatDay.format(utc(a)) + (a === b ? "" : " — " + formatDay.format(utc(b)));
const labels = {overview:"Сводка", plans:"Рестораны", rating:"Рейтинг", more:"Ещё"};
let mode = "overview", period = "1d", custom = null, selected = null, directory = new Map(), pending;
let draftStart, draftEnd, month, choosingEnd, reportData, latestResultAt = 0;
let planChannel = "all", category = "topping", ratingDescending = true, directoryRequest;
const tabDates = {};
const channelNames = {hall:"Касса", delivery:"Доставка", app:"Приложение", kiosk:"Киоск", other:"Не распределено"};
const svgNamespace = "http://www.w3.org/2000/svg";
const paceTime = value => /^([01]\d|2[0-3]):[0-5]\d$/.test(value || "");
const navState = (view = mode, modal = null) => ({salesView:view,salesModal:modal});
history.replaceState(navState(), "");
function openModal(id) {
  const prior=document.querySelector("dialog[open]");
  if (prior) {
    prior.close();
    history.replaceState(navState(mode,id),"");
  } else history.pushState(navState(mode,id),"");
  $(id).showModal();
}
function dismiss(id) {
  if (history.state?.salesModal===id) history.back();
  else if ($(id).open) $(id).close();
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
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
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
function details(title, build, restaurant = false) {
  $("detail-title").textContent = title;
  $("detail-content").replaceChildren();
  build($("detail-content"));
  $("details").classList.toggle("restaurant-detail",restaurant);
  $("details").querySelector("[data-close]").textContent=restaurant ? "‹" : "Закрыть";
  openModal("details");
}
function rowButton(title, value, note, action) {
  const button = el("button", null, "row-button"), label = el("span", null, "row-label");
  button.type = "button";
  label.append(el("strong", title));
  if (note) label.append(el("small", note));
  button.append(label, el("strong", value), el("span", "›", "chevron"));
  button.querySelector(".chevron").setAttribute("aria-hidden", "true");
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
  $("choose-dates").setAttribute("aria-pressed", String(period === "custom"));
  const d = periodDates();
  $("date-label").textContent = period === "custom" ? shortDate.format(utc(d.date_from)) + (d.date_from===d.date_to ? "" : " — " + shortDate.format(utc(d.date_to))) : "";
  for (const button of document.querySelectorAll("[data-plan]")) button.setAttribute("aria-pressed",String(button.dataset.plan===planChannel));
  for (const button of document.querySelectorAll("[data-category]")) button.setAttribute("aria-pressed",String(button.dataset.category===category));
  $("choose-restaurants").disabled = false;
  $("restaurant-label").textContent = !selected ? "Все рестораны" :
    selected.length===1 ? (directory.get(selected[0]) || "1 ресторан") : "Выбрано: " + selected.length;
}
function comparisonDetails(title, metric, rows, current, previous, formatter, diffFormatter, subtitle) {
  details(title, target => {
    if (subtitle) target.append(el("p",subtitle,"muted"));
    const table = el("table",null,"timeline comparison-table");
    table.setAttribute("role","table");
    const headers = table.createTHead().insertRow(), body = table.createTBody();
    for (const group of [table.tHead,body]) group.setAttribute("role","rowgroup");
    headers.setAttribute("role","row");
    let sort = "current", descending = true;
    const sortButtons = {};
    for (const [label,key] of [["Ресторан",null],["Сейчас","current"],["Было",null],["Разница","delta"]]) {
      const th=el("th"); th.scope="col"; th.setAttribute("role","columnheader"); headers.append(th);
      if (!key) th.textContent=label;
      else {
        const button=el("button",label,"table-sort"); th.append(button); sortButtons[key]={th,button,label};
        button.addEventListener("click",() => {descending=sort===key ? !descending : key==="current"; sort=key; draw();});
      }
    }
    function append(name, now, prior, featured) {
      const row=body.insertRow(), label=el("th",name); label.scope="row";
      row.setAttribute("role","row"); label.setAttribute("role","rowheader"); row.append(label);
      if (featured) row.className="company-row";
      for (const [heading,value] of [
        ["Сейчас",now == null ? "—" : formatter(now)],["Было",prior == null ? "—" : formatter(prior)],
        ["Разница",now == null || prior == null ? "—" : signed(now-prior,diffFormatter)],
      ]) {
        const cell=row.insertCell(); cell.setAttribute("role","cell"); cell.dataset.label=heading; cell.textContent=value;
      }
    }
    function draw() {
      body.replaceChildren();
      for (const [key,{th,button,label}] of Object.entries(sortButtons)) {
        th.setAttribute("aria-sort",key===sort ? (descending ? "descending" : "ascending") : "none");
        button.textContent=label + (key===sort ? (descending ? " ↓" : " ↑") : "");
      }
      append(selected ? "По выбранным ресторанам" : "По компании",current,previous,true);
      const value = row => sort==="current" ? row.current?.[metric] :
        row.current?.[metric] == null || row.previous?.[metric] == null ? null : row.current[metric]-row.previous[metric];
      for (const row of [...(rows || [])].sort((a,b) => {
        const x=value(a),y=value(b);
        const aNow=a.current?.[metric], bNow=b.current?.[metric];
        return (x==null)-(y==null) || (x!=null && y!=null ? (descending ? y-x : x-y) : 0) ||
          (aNow==null)-(bNow==null) || (bNow??0)-(aNow??0) || a.name.localeCompare(b.name,"ru");
      })) append(row.name,row.current?.[metric],row.previous?.[metric]);
    }
    draw(); target.append(table);
    if (!rows?.length) target.append(el("p","Нет данных по ресторанам за выбранный период","muted"));
    else if (rows.some(row=>row.current?.[metric]==null || row.previous?.[metric]==null)) {
      target.append(el("p","— Нет данных для сравнения","muted"));
    }
  });
}
function liveText(data) {
  const d=periodDates(), live=period === "1d" ? data.live_today : null;
  const isLive=live?.turnover != null;
  return {amount:!isLive&&!data.has_data ? "—" : money(isLive ? live.turnover : data.turnover),
    stamp:live?.date ? (live.loaded_at ? "Последнее обновление: " + live.loaded_at + " МСК" :
      "Нет отметки о загрузке") : periodText(d.date_from,d.date_to)};
}
function showOverview(data) {
  const report = $("report"), d = periodDates(), live = period === "1d" ? data.live_today : null;
  const hero = card(live?.date ? "Товарооборот сейчас" : "Товарооборот", "hero");
  const isLive = live?.turnover != null, headline=liveText(data);
  const amount=el("strong",headline.amount,"amount"), stamp=el("p",headline.stamp,"muted");
  amount.id="live-amount"; stamp.id="live-stamp"; hero.querySelector("h2").id="live-title";
  hero.append(amount,stamp);
  report.append(hero);
  if (!data.has_data && !isLive) $("status").textContent = "За этот период данных нет.";
  const prior = data.previous_turnover;
  const delta = data.has_data && prior > 0 ? (data.turnover - prior) / prior : null;
  const comparison = card(null);
  const title=d.date_from===d.date_to ? "К прошлой неделе" : "Сравнение периодов";
  const open=el("button",null,"comparison-open");
  open.append(el("strong",title,"comparison-title"));
  open.append(el("p",data.cutoff_hour != null ? "Оба дня до " + String(data.cutoff_hour).padStart(2,"0") + ":00 МСК" : "За выбранный период","muted"));
  const grid = el("div",null,"compare");
  for (const [label,value] of [["Сейчас",data.has_data ? money(data.turnover) : "—"],["Было",money(prior)]]) {
    const item=el("div"); item.append(el("small",label),el("strong",value)); grid.append(item);
  }
  const difference=data.has_data && prior != null ? data.turnover-prior : null;
  const badge=el("span",null,"compare-badge");
  badge.append(el("small","Разница"),el("strong",difference == null ? "—" :
    signed(difference,money) + (delta == null ? "" : " · " + signed(delta,percent.format)),
    difference > 0 ? "positive" : difference < 0 ? "negative" : ""));
  open.append(badge);
  const baseline = data.previous_date_from ?
    periodText(d.date_from,d.date_to) + " / " + periodText(data.previous_date_from,data.previous_date_to) : "";
  open.append(grid);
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
    const value = isDiscount ? monthly?.current : data.metrics?.[key];
    const previous = isDiscount ? monthly?.previous : data.previous_metrics?.[key];
    const change = value == null || previous == null ? null : value-previous;
    const shown = value == null ? "—" : formatter(value);
    const caption = change == null ? "Нет сравнения" : change === 0 ? "Без изменений" : signed(change,diffFormatter);
    const button = el("button",null,"metric");
    const tone=isDiscount ? "" : change > 0 ? "positive" : change < 0 ? "negative" : "";
    button.append(el("span",label),el("strong",shown),el("small",caption,tone));
    button.addEventListener("click", () => comparisonDetails(label + " по ресторанам",key,
      isDiscount ? monthly?.restaurants : data.comparisons,value,previous,formatter,diffFormatter,
      isDiscount ? monthly ? periodText(monthly.start,monthly.end) + " / " +
        periodText(monthly.previous_start,monthly.previous_end) + " · Сравнение: " + (monthly.matched ?? 0) + " из " + (monthly.total ?? 0) + " ресторанов" : "Нет завершённых дней для сравнения" : baseline));
    metrics.append(button);
  }
  report.append(metrics);
  const block = card(null);
  const heading=el("button","Структура продаж","section-button");
  const amountRows=el("div"); amountRows.id="channel-amounts";
  const channelDetail=key => {
    const item=data.channels?.find(x=>x.key===key);
    comparisonDetails(channelNames[key] + " по ресторанам",key,data.comparisons,item?.turnover,item?.previous,money,money,baseline);
  };
  heading.addEventListener("click",()=>{
    $("channel-choices").replaceChildren(...Object.entries(channelNames).map(([key,name])=>rowButton(name,"",null,()=>channelDetail(key))));
    openModal("channels-dialog");
  });
  block.append(heading,amountRows);
  function paintChannels() {
    const current=data.live_today?.channels;
    const items=period==="1d" && Array.isArray(current) ? current.map(item=>({
      key:item.type==="Зал" ? "hall" : Object.keys(channelNames).find(k=>channelNames[k]===item.type) || "other",
      amount:item.sales,
    })) : (data.channels || []).map(item=>({key:item.key,amount:item.turnover}));
    const visible=items.filter(item=>Number.isFinite(item.amount) && item.amount!==0 && Object.hasOwn(channelNames,item.key));
    amountRows.replaceChildren();
    if (!visible.length) {
      amountRows.append(el("p","Нет продаж в каналах за период","muted"));
      return;
    }
    const total=period==="1d" && Array.isArray(current) ? data.live_today.turnover : data.turnover;
    const sum=visible.reduce((acc,item)=>acc+item.amount,0);
    const shares=Number.isFinite(total) && sum>0 && Math.abs(sum-total)<=.05 && visible.every(item=>item.amount>=0);
    if (shares) {
      const bar=document.createElementNS(svgNamespace,"svg");
      bar.setAttribute("viewBox","0 0 1000 7");
      bar.setAttribute("preserveAspectRatio","none");
      bar.setAttribute("aria-hidden","true");
      bar.classList.add("channel-mix");
      let edge=0;
      for (const [i,item] of visible.entries()) {
        const segment=document.createElementNS(svgNamespace,"rect");
        const end=i===visible.length-1 ? 1000 : edge+1000*item.amount/sum;
        segment.setAttribute("x",String(edge)); segment.setAttribute("width",String(end-edge));
        segment.setAttribute("height","7"); segment.dataset.channel=item.key;
        bar.append(segment); edge=end;
      }
      amountRows.append(bar);
    }
    for (const item of visible) {
      const name=channelNames[item.key], button=rowButton(name,money(item.amount),null,()=>channelDetail(item.key));
      button.classList.add("channel-row"); button.dataset.channel=item.key;
      if (shares) {
        const value=button.children[1], values=el("span",null,"channel-values");
        value.replaceWith(values); values.append(value,el("small",asPercent(item.amount/sum)));
      }
      amountRows.append(button);
    }
  }
  paintChannels(); data.repaintChannels=paintChannels;
  report.append(block);

}
function planValues(row,data,configured) {
  const pace = row.pace || {};
  const plan = data.intraday ? pace.plan_to_now : row.plan;
  const fact = data.intraday ? pace.actual : row.actual;
  const complete = data.intraday ? paceTime(pace.as_of) && pace.history_days>=2 && plan != null && fact != null :
    row.plan_days === data.days && row.actual_days === data.days && fact != null;
  return {plan,fact,ratio:configured && complete && plan > 0 ? fact/plan : null,
    shown:configured ? (data.intraday && pace.actual != null ? pace.actual : row.actual) : null};
}
function planCard(title, value, note, action, intraday = false, stamp = null) {
  const node=card(null,"restaurant-card");
  let content=node;
  if (action) {
    content=el("button",null,"restaurant-tile");
    content.type="button"; content.addEventListener("click",action);
    const header=el("span",null,"restaurant-tile-heading");
    header.append(el("strong",title),el("strong",money(value.shown)));
    content.append(header); node.append(content);
  } else {
    node.classList.add("plan-company");
    node.append(el("h2",title),el("strong",money(value.shown),"company-amount"));
  }
  if (value.ratio != null) {
    const progress=el("progress"); progress.max=1; progress.value=Math.max(0,Math.min(value.ratio,1));
    progress.setAttribute("aria-label","Выполнение плана: " + asPercent(value.ratio));
    const delta=value.fact-value.plan, tone=value.ratio>=1 ? "positive" : intraday ? "warning" : "negative";
    progress.className=tone; content.append(progress);
    const summary=el("span",null,"restaurant-tile-summary");
    if (intraday) summary.append(el("strong",asPercent(value.ratio) + " · " + signed(delta,money),tone));
    else summary.append(el("span",asPercent(value.ratio) + " плана"),el("strong",signed(delta,money),tone));
    if (intraday && stamp) {
      summary.append(el("small","План " + money(value.plan) + " · " + stamp + " МСК","muted"));
    }
    content.append(summary);
  } else if (note) content.append(el("span",note,"restaurant-tile-note muted"));
  $("report").append(node);
}
function showPlans(data) {
  const isHall = planChannel === "hall", configured = !isHall || data.hall_configured;
  const items = data.restaurants.map(row => ({row,value:planValues(row,data,configured)}))
    .sort((a,b) => (b.value.ratio ?? -Infinity) - (a.value.ratio ?? -Infinity) || a.row.name.localeCompare(b.row.name,"ru"));
  if (!configured) $("status").textContent = "Состав зала ещё не задан в Sales.";
  if (!items.length) { $("status").textContent = "Нет данных по ресторанам за выбранный период."; return; }
  const comparable=items.filter(({row,value})=>configured && value.plan!=null && value.plan>=0 && value.fact!=null &&
    (data.intraday ? paceTime(row.pace?.as_of) && (row.plan===0 || row.pace?.history_days>=2) :
      row.actual_days===data.days && row.plan_days===data.days));
  const observed=items.filter(({value})=>value.shown!=null);
  const sum=(rows,key)=>rows.reduce((total,row)=>total+row.value[key],0);
  const plan=sum(comparable,"plan"), fact=sum(comparable,"fact"), hasPair=plan>0 && comparable.length>0;
  planCard(selected ? "По выбранным ресторанам" : "По компании",
    {shown:hasPair ? fact : observed.length ? sum(observed,"shown") : null,plan,fact,ratio:hasPair ? fact/plan : null},
    hasPair && comparable.length<items.length ? "Сравнение: "+comparable.length+" из "+items.length+" ресторанов" : "Нет сопоставимого плана");
  if (hasPair && comparable.length<items.length) {
    document.querySelector(".plan-company").append(el("p","Сравнение: "+comparable.length+" из "+items.length+" ресторанов","muted"));
  }
  if (data.intraday) {
    const heading=card("Темп дневного плана");
    heading.append(el("p","Факт и план на одну и ту же минуту · МСК","muted")); $("report").append(heading);
  }
  for (const {row,value} of items) {
    const note=!configured ? "Канал «Зал» не настроен" : row.plan==null ? "План не задан" : row.plan===0 ? "План равен нулю" :
      data.intraday && (row.pace?.history_days ?? 0)<2 ? "История: "+(row.pace?.history_days ?? 0)+" из 3 · нужно 2" :
      data.intraday && !paceTime(row.pace?.as_of) ? "Нет снимка iiko на сегодня" :
      data.intraday && row.pace?.plan_to_now===0 ? "План к этому времени равен нулю" : "Нет данных по выручке";
    planCard(row.name,value,note,() => details(row.name, box => {
      const d=periodDates(), pace=row.pace;
      box.append(el("p",periodText(d.date_from,d.date_to) + " · " + (isHall ? "Зал" : "Все каналы"),"muted"));
      if (data.intraday && pace?.as_of) box.append(el("h3","На "+pace.as_of+" МСК"));
      line(box,"Факт",money(value.shown));
      line(box,data.intraday ? "План к этому времени" : "План",money(value.plan));
      if (value.ratio != null) line(box,"Выполнение",asPercent(value.ratio));
      else box.append(el("p",note,"muted"));
      if (data.intraday) line(box,"План на день",money(row.plan));
      if (data.intraday && pace?.hourly_plan?.some(amount=>amount>0)) hourlyPlan(box,pace);
      const detail=el("section");
      box.append(detail);
      detail.append(el("p","Загружаем чеки и каналы…","muted"));
      void restaurantBreakdown(detail,row.key,d,isHall);
    },true),data.intraday,row.pace?.as_of);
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
  try {
    const isToday=d.date_from===moscowDay() && d.date_to===d.date_from;
    const r=await fetch("/api/portal/sales/overview",{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json"},body:JSON.stringify({mobile_summary:true,channel:"all",restaurant_key:key,
        ...(isToday ? {period:"1d"} : {period:"custom",...d})})});
    if (!target.isConnected || !$("details").open) return;
    if (r.status===401) {window.location.replace("/"); return;}
    if (!r.ok) throw new Error();
    const res=await r.json();
    if (!target.isConnected || !$("details").open) return;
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
    if (target.isConnected && $("details").open) target.replaceChildren(el("p","Не удалось загрузить чеки и каналы.","muted"));
  }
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
  $("report").replaceChildren();
  $("detail-content").replaceChildren();
  $("detail-title").textContent = "";
  if ($("details").open) $("details").close();
}
async function load(quiet = false, liveOnly = false) {
  if (quiet && (pending || mode === "more" || document.visibilityState !== "visible" || document.querySelector("dialog[open]"))) return;
  pending?.abort();
  pending = null;
  if (!quiet) {
    clearReport();
    reportData = null;
  }
  $("retry").hidden = true;
  sync();
  if (mode === "more") {
    $("status").textContent = "";
    const block = card("Аккаунт");
    const leave=el("button","Выйти из Sales","link");
    leave.addEventListener("click",()=>openModal("leave-dialog"));
    block.append(el("p","Права и рестораны назначает администратор WOKKER.","muted"),leave);
    $("report").append(block); return;
  }
  const controller = new AbortController();
  pending = controller;
  const view = mode, d = periodDates();
  const body = view === "overview" ? {period,mobile_summary:true,channel:"all",...(liveOnly ? {mobile_refresh:true} : {}),
    ...(period === "custom" ? d : {}), ...(selected ? {restaurant_keys:selected} : {})} :
    view === "plans" ? {...d,channel:planChannel,...(selected ? {restaurant_keys:selected} : {})} :
    {...d,category,restaurant_keys:selected || []};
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
    if (!r.ok) {
      $("status").textContent = r.status === 400 && res.error ? res.error : "Отчёт временно недоступен.";
      $("retry").hidden = r.status === 400;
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
      $("live-title").textContent=updated.date ? "Товарооборот сейчас" : "Товарооборот";
      $("live-amount").textContent=headline.amount;
      $("live-stamp").textContent=headline.stamp;
      $("status").textContent=updated.turnover == null && !reportData.has_data ? "За этот период данных нет." : "";
      latestResultAt=Date.now();
      return;
    }
    if (quiet && document.querySelector("dialog[open]")) return;
    clearReport();
    reportData=res;
    latestResultAt=Date.now();
    const rows = view === "overview" ? res.restaurants : view === "plans" ? res.data.restaurants : res.rows;
    if (!selected && !directory.size) directory = new Map(rows.map(row => [row.key,row.name]));
    sync();
    $("status").textContent = "";
    if (view === "overview") showOverview(res);
    else if (view === "plans") showPlans(res.data);
    else showRating(res);
  } catch (e) {
    if (!controller.signal.aborted) {
      $("status").textContent = "Не удалось обновить отчёт.";
      $("retry").hidden = false;
    }
  } finally {if (pending===controller) pending=null;}
}
$("retry").addEventListener("click",() => load());
function refreshIfVisible() {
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
window.addEventListener("pagehide",() => {pending?.abort(); pending=null; reportData=null; clearReport(); directory.clear(); $("restaurant-list").replaceChildren(); for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();});
window.addEventListener("pageshow",event => {if (event.persisted) void load();});
void load();
