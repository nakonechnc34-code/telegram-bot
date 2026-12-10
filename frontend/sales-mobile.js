"use strict";

const $ = id => document.getElementById(id);
const formatDay = new Intl.DateTimeFormat("ru", {day:"numeric", month:"long", year:"numeric", timeZone:"UTC"});
const formatMonth = new Intl.DateTimeFormat("ru", {month:"long", year:"numeric", timeZone:"UTC"});
const rub = new Intl.NumberFormat("ru", {style:"currency", currency:"RUB", minimumFractionDigits:0, maximumFractionDigits:2});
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
function details(title, build) {
  $("detail-title").textContent = title;
  $("detail-content").replaceChildren();
  build($("detail-content"));
  $("details").showModal();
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
  $("date-label").textContent = periodText(d.date_from,d.date_to);
  $("choose-restaurants").disabled = !directory.size;
  $("restaurant-label").textContent = !selected ? "Все рестораны" :
    selected.length === 1 ? directory.get(selected[0]) || "1 ресторан" : "Рестораны: " + selected.length;
}
function comparisonDetails(title, metric, rows, current, previous, formatter, diffFormatter, subtitle, timeline) {
  details(title, target => {
    if (subtitle) target.append(el("p",subtitle,"muted"));
    const table = el("table",null,"timeline comparison-table");
    const headers = table.createTHead().insertRow(), body = table.createTBody();
    let sort = "current", descending = true;
    const sortButtons = {};
    for (const [label,key] of [["Ресторан",null],["Сейчас","current"],["Было",null],["Разница","delta"]]) {
      const th=el("th"); th.scope="col"; headers.append(th);
      if (!key) th.textContent=label;
      else {
        const button=el("button",label,"table-sort"); th.append(button); sortButtons[key]={th,button,label};
        button.addEventListener("click",() => {descending=sort===key ? !descending : true; sort=key; draw();});
      }
    }
    function append(name, now, prior, featured) {
      const row=body.insertRow(), label=el("th",name); label.scope="row"; row.append(label);
      if (featured) row.className="company-row";
      for (const value of [now,prior]) row.insertCell().textContent=value == null ? "—" : formatter(value);
      row.insertCell().textContent=now == null || prior == null ? "—" : signed(now-prior,diffFormatter);
    }
    function draw() {
      body.replaceChildren();
      for (const [key,{th,button,label}] of Object.entries(sortButtons)) {
        th.setAttribute("aria-sort",key===sort ? (descending ? "descending" : "ascending") : "none");
        button.textContent=label + (key===sort ? (descending ? " ↓" : " ↑") : "");
      }
      append(selected ? "По выбранным" : "По компании",current,previous,true);
      const value = row => sort==="current" ? row.current?.[metric] :
        row.current?.[metric] == null || row.previous?.[metric] == null ? null : row.current[metric]-row.previous[metric];
      for (const row of [...(rows || [])].sort((a,b) => {
        const x=value(a),y=value(b);
        return (x==null)-(y==null) || (x!=null && y!=null ? (descending ? y-x : x-y) : 0) || a.name.localeCompare(b.name,"ru");
      })) append(row.name,row.current?.[metric],row.previous?.[metric]);
    }
    draw(); target.append(table);
    if (timeline?.length) {
      const fold=el("details"), summary=el("summary",timeline[0].label.includes(":") ? "По часам" : "По дням");
      const series=el("table",null,"timeline");
      const headings=series.createTHead().insertRow();
      for (const title of ["Период","Сейчас","Было"]) {const th=el("th",title); th.scope="col"; headings.append(th);}
      const values=series.createTBody();
      for (const {label,actual,previous} of timeline) {
        const row=values.insertRow(), th=el("th",label.includes("-") ? label.slice(8)+"."+label.slice(5,7) : label);
        th.scope="row"; row.append(th);
        for (const value of [actual,previous]) row.insertCell().textContent=money(value);
      }
      fold.append(summary,series); target.append(fold);
    }
  });
}
function liveText(data) {
  const d=periodDates(), live=period === "1d" ? data.live_today : null;
  const isLive=live?.turnover != null;
  return {amount:!isLive&&!data.has_data ? "—" : money(isLive ? live.turnover : data.turnover),
    stamp:isLive && live.loaded_at ? "Обновлено в " + live.loaded_at + " МСК" :
      data.cutoff_hour == null ? periodText(d.date_from,d.date_to) :
        "Завершённые часы до " + String(data.cutoff_hour).padStart(2,"0") + ":00 МСК"};
}
function showOverview(data) {
  const report = $("report"), d = periodDates(), live = period === "1d" ? data.live_today : null;
  const hero = card(period === "1d" ? "Товарооборот сейчас" : "Товарооборот", "hero");
  const isLive = live?.turnover != null, headline=liveText(data);
  const amount=el("strong",headline.amount,"amount"), stamp=el("p",headline.stamp,"muted");
  amount.id="live-amount"; stamp.id="live-stamp";
  hero.append(amount,stamp);
  report.append(hero);
  if (!data.has_data && !isLive) $("status").textContent = "За этот период данных нет.";
  const prior = data.previous_turnover;
  const delta = data.has_data && prior > 0 ? (data.turnover - prior) / prior : null;
  const comparison = card(d.date_from === d.date_to ? "Сравнение с прошлой неделей" : "Сравнение с предыдущим периодом");
  if (data.cutoff_hour != null) comparison.append(el("p","Оба дня до " + String(data.cutoff_hour).padStart(2,"0") + ":00 МСК", "muted"));
  const grid = el("div",null,"compare");
  for (const [label,value] of [["Сейчас", data.has_data ? money(data.turnover) : "—"],["Было", money(prior)],["Разница", delta == null ? "—" : signed(delta,percent.format)]]) {
    const item = el("div"); item.append(el("small",label),el("strong",value,label === "Разница" && delta ? (delta > 0 ? "positive" : "negative") : "")); grid.append(item);
  }
  comparison.append(grid);
  const baseline = data.previous_date_from ?
    periodText(d.date_from,d.date_to) + " / " + periodText(data.previous_date_from,data.previous_date_to) : "";
  const open = el("button","По ресторанам","link");
  open.addEventListener("click",() => comparisonDetails("Сравнение по ресторанам","sales",data.comparisons,
    data.has_data ? data.turnover : null,prior,money,money,baseline,data.timeline));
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
        periodText(monthly.previous_start,monthly.previous_end) : "Нет завершённых дней для сравнения" : baseline));
    metrics.append(button);
  }
  report.append(metrics);
  if (data.channels?.length) {
    const block = card("Структура продаж");
    for (const item of data.channels) {
      const note=data.cutoff_hour == null ? "" : "Завершённые часы";
      block.append(rowButton(item.name,money(item.turnover),note,() => comparisonDetails(
        item.name + " по ресторанам",item.key,data.comparisons,item.turnover,item.previous,money,money,baseline)));
    }
    report.append(block);
  }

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
function planCard(title, value, note, action) {
  const node = card(null,"restaurant-card");
  node.append(rowButton(title,money(value.shown),null,action));
  if (value.ratio != null) {
    const progress = el("progress"); progress.max=1; progress.value=Math.max(0,Math.min(value.ratio,1));
    progress.setAttribute("aria-label", "Выполнение плана: " + asPercent(value.ratio));
    const cls = value.ratio >= 1 ? "positive" : "negative";
    progress.className=cls;
    node.append(progress);
    line(node,asPercent(value.ratio) + " плана",signed(value.fact - value.plan,money),cls);
  } else node.append(el("p",note,"muted"));
  $("report").append(node);
}
function showPlans(data) {
  const isHall = $("plan-channel").value === "hall", configured = !isHall || data.hall_configured;
  const items = data.restaurants.map(row => ({row,value:planValues(row,data,configured)}))
    .sort((a,b) => (b.value.ratio ?? -Infinity) - (a.value.ratio ?? -Infinity) || a.row.name.localeCompare(b.row.name,"ru"));
  if (!configured) $("status").textContent = "Канал «Зал» не настроен в Sales.";
  if (!items.length) { $("status").textContent = "Нет доступных ресторанов."; return; }
  const note = configured ? "Недостаточно данных для сравнения" : "Канал «Зал» не настроен";
  const sum = key => items.every(item => item.value[key] != null) ? items.reduce((a,item) => a + item.value[key],0) : null;
  const plan = sum("plan"), fact = sum("fact");
  const sameCutoff = !data.intraday || (items.every(x => x.row.pace?.as_of) && new Set(items.map(x => x.row.pace.as_of)).size === 1);
  planCard(selected ? "По выбранным ресторанам" : "По компании", {shown:sum("shown"),plan,fact,
    ratio:sameCutoff && plan > 0 && items.every(item => item.value.ratio != null) ? fact/plan : null},
    note,() => details(selected ? "По выбранным ресторанам" : "По компании", box => {
      line(box,"Факт",money(sum("shown"))); line(box,data.intraday ? "План к этому времени" : "План",money(plan));
    }));
  for (const {row,value} of items) {
    planCard(row.name,value,row.plan == null ? "План не задан" : note,() => details(row.name, box => {
      line(box,"Факт",money(value.shown)); line(box,"План на период",money(row.plan));
      if (data.intraday && row.pace?.as_of) line(box,"План на " + row.pace.as_of + " МСК",money(value.plan));
      if (value.ratio != null) line(box,"Выполнение",asPercent(value.ratio));
      if (row.pace?.hourly_plan?.some(amount => amount > 0)) {
        const hours=el("details"), label=el("summary","План по часам");
        hours.append(label);
        row.pace.hourly_plan.forEach((amount,h) => {
          if (amount > 0) line(hours,String(h).padStart(2,"0") + ":00",money(amount));
        });
        box.append(hours);
      }
    }));
  }
}
function showRating(data) {
  const block = card("Рейтинг продаж");
  block.append(el("p","Только касса" + (data.period_goal == null ? "" : " · план на ресторан: " + data.period_goal),"muted"));
  for (const row of data.rows) {
    const value = row.quantity ?? row.last_known_quantity ?? row.confirmed_quantity;
    const note = row.last_known_quantity != null ? (row.partial ? "Неполные данные · не обновились" : "Последние данные, не обновились") :
      row.confirmed_quantity != null ? "Подтверждённая часть · неполные данные" : value == null ? "Нет данных" : "";
    const shown = value == null ? "—" : number.format(value) + " шт.";
    block.append(rowButton(row.name,shown,note,() => details(row.name, box => {
      line(box,"Количество",shown);
      if (note) box.append(el("p",note,"muted"));
      if (data.period_goal != null) line(box,"План",number.format(data.period_goal) + " шт.");
    })));
  }
  $("report").append(block);
  if (!data.configured) $("status").textContent = "Категория не настроена в Sales.";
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
    const block = card("W|Sales");
    const back = el("a","На рабочий стол WOKKER","action"); back.href = "/";
    block.append(back, el("p","В Safari можно добавить W|Sales на экран «Домой» через меню «Поделиться».","muted"));
    $("report").append(block); return;
  }
  const controller = new AbortController();
  pending = controller;
  const view = mode, d = periodDates();
  const body = view === "overview" ? {period,mobile_summary:true,channel:"all",...(liveOnly ? {mobile_refresh:true} : {}),
    ...(period === "custom" ? d : {}), ...(selected ? {restaurant_keys:selected} : {})} :
    view === "plans" ? {...d,channel:$("plan-channel").value,...(selected ? {restaurant_keys:selected} : {})} :
    {...d,category:$("category").value,restaurant_keys:selected || []};
  if (!quiet) $("status").textContent = "Загружаем отчёт…";
  try {
    const r = await fetch("/api/portal/sales/" + view,{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json"},body:JSON.stringify(body),signal:controller.signal});
    if (controller.signal.aborted) return;
    if (r.status === 401) {window.location.replace("/"); return;}
    if (r.status === 403 && selected) {selected = null; directory.clear(); void load(); return;}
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
    latestResultAt=Date.now();
    const rows = view === "overview" ? res.restaurants : view === "plans" ? res.data.restaurants : res.rows;
    if (!selected) directory = new Map(rows.map(row => [row.key,row.name]));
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
for (const b of document.querySelectorAll("[data-view]")) b.addEventListener("click",() => {
  if (mode === b.dataset.view) return;
  mode = b.dataset.view; window.scrollTo(0,0); void load();
});
for (const b of document.querySelectorAll("[data-period]")) b.addEventListener("click",() => {period=b.dataset.period; void load();});
for (const id of ["plan-channel","category"]) $(id).addEventListener("change",() => load());
for (const b of document.querySelectorAll("[data-close]")) b.addEventListener("click",() => $(b.dataset.close).close());
$("choose-restaurants").addEventListener("click",() => {
  const list = $("restaurant-list"); list.replaceChildren();
  for (const [key,name] of [...directory].sort((a,b) => a[1].localeCompare(b[1],"ru"))) {
    const label=el("label"), input=el("input");
    input.type="checkbox"; input.value=key; input.checked=!selected || selected.includes(key);
    label.append(input,el("span",name)); list.append(label);
  }
  $("restaurant-search").value="";
  $("restaurant-no-match").hidden=true;
  $("restaurants").showModal();
});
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
$("select-all").addEventListener("click",() => { for (const input of $("restaurant-list").querySelectorAll("input")) {input.checked=true; input.setCustomValidity("");} });
$("restaurant-list").addEventListener("change",() => $("restaurant-list").querySelector("input")?.setCustomValidity(""));
$("restaurant-form").addEventListener("submit",event => {
  event.preventDefault();
  const list = [...$("restaurant-list").querySelectorAll("input")], next = list.filter(input => input.checked).map(input => input.value);
  if (!next.length) {
    $("restaurant-search").value="";
    $("restaurant-search").dispatchEvent(new Event("input"));
    list[0].setCustomValidity("Выбери хотя бы один ресторан."); list[0].reportValidity(); return;
  }
  selected = next.length === directory.size ? null : next;
  $("restaurants").close(); void load();
});
function renderMonth() {
  const first = utc(month), today = moscowDay(), grid = $("days");
  $("month-label").textContent = formatMonth.format(first);
  $("next-month").disabled = month === today.slice(0,7) + "-01";
  grid.replaceChildren();
  for (let i=0;i<(first.getUTCDay()+6)%7;i++) grid.append(el("span"));
  for (const d = new Date(first); d.getUTCMonth() === first.getUTCMonth(); d.setUTCDate(d.getUTCDate()+1)) {
    const day = iso(d), b = el("button",String(d.getUTCDate()));
    b.type = "button"; b.disabled = day > today;
    b.setAttribute("aria-label",formatDay.format(d));
    b.setAttribute("aria-pressed",String(Boolean(draftStart && day >= draftStart && day <= (draftEnd || draftStart))));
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
  draftStart=period==="custom" ? custom.date_from : null;
  draftEnd=period==="custom" ? custom.date_to : null;
  choosingEnd=false; month=(draftStart || moscowDay()).slice(0,7) + "-01";
  renderMonth(); $("calendar-dialog").showModal();
});
$("prev-month").addEventListener("click",() => jumpMonth(-1));
$("next-month").addEventListener("click",() => jumpMonth(1));
$("date-form").addEventListener("submit",event => {
  event.preventDefault();
  if ($("apply-dates").disabled) return;
  custom={date_from:draftStart,date_to:draftEnd}; period="custom";
  $("calendar-dialog").close(); void load();
});
window.addEventListener("pagehide",() => {pending?.abort(); pending=null; reportData=null; clearReport(); directory.clear(); $("restaurant-list").replaceChildren(); for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();});
window.addEventListener("pageshow",event => {if (event.persisted) void load();});
void load();
