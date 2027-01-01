"use strict";
// This selector is only a cosmetic choice for the unsigned iPhone layout.
if (/\b(?:iPhone|iPod)\b/i.test(navigator.userAgent)) {
  document.documentElement.dataset.portalIphoneEntry = "";
  for (const [field, title] of [["username", "Логин"], ["password", "Пароль"]]) {
    const label = document.querySelector('#entry label[for="' + field + '"]');
    if (label) label.textContent = title;
  }
}
// This affects layout only. The Android Wokker wrapper applies system insets in its native parent.
if (/\bAndroid\b[^)]*;\s*wv\b/i.test(navigator.userAgent)) {
  document.documentElement.dataset.portalNative = "";
}
const icons={medbooks:'M5 5a2 2 0 0 1 2-2h12v18H7a2 2 0 0 1-2-2zm0 12h14M9 3v14m3-7h4m-2-2v4',home:'M3 11 12 4l9 7v9h-6v-6H9v6H3z',profile:'M5 20v-1a7 7 0 0 1 14 0v1M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0',sales:'M4 4v15h16M8 16v-4m4 4V8m4 8v-6m4 6v-8',orders:'m3 7 9-4 9 4v10l-9 4-9-4zm0 0 9 4 9-4m-9 4v10',restaurants:'M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 0 1 16 0zm-5 0a3 3 0 1 0-6 0 3 3 0 0 0 6 0',schedule:'M4 6h16v15H4zM7 3v6m10-6v6M4 11h16',team_schedule:'M4 6h16v15H4zM8 3v6m8-6v6M4 11h16m-12 4h1m3 0h1m3 0h1m-9 3h1m3 0h1',control:'M12 3 21 7v5c0 3-2.6 6.7-9 10-6.4-3.3-9-7-9-10V7l9-4Zm-4 9 2.8 2.8 5-5',academy:'m3 9 9-5 9 5-9 5zM7 12v5c3 2 7 2 10 0v-5',standards:'M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1v15',team:'M4 20v-2a5 5 0 0 1 5-5h1a5 5 0 0 1 5 5v2m1-8a4 4 0 0 1 4 4v3M13 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0',time:'M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0',news:'M4 5h16v14H4zM8 9h8m-8 3h8m-8 3h5'};
const node = id => document.getElementById(id);
const byKey = {
  sales: ["Sales", "/sales", "/sales/mobile"], orders: ["Заказы", "/orders"],
  control: ["Wokker Control", "/control", "/control/mobile"], schedule: ["Расписание", "/schedule"],
  time: ["Табель", "/timesheet"], academy: ["Академия", "/academy"],
  medbooks: ["Медкнижки", "/mobile/medbooks"],
  team: ["Моя команда", "/mobile/team"], standards: ["Библиотека стандартов", "/mobile/standards"],
  restaurants: ["Рестораны", "/mobile/directory"], profile: ["Личный кабинет", "/mobile/profile"],
  news: ["Открыть новости", "/mobile/news"], home: ["Главная", "/mobile"],
};
const displayOrder = ["sales", "orders", "control", "medbooks", "schedule", "standards", "team", "time", "academy"];
const shortDate = new Intl.DateTimeFormat("ru", {timeZone:"Europe/Moscow",day:"numeric",month:"long"});
const teamRoles = new Set(["manager", "territory_manager", "hr", "project_lead", "owner"]);
const timeOut = 12000;
let revision = 0;
const workspace = node("workspace"), entry = node("entry"), status = node("status");
function request(path, body) {
  const post = body !== undefined;
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), timeOut);
  return fetch(path, {
    method: post ? "POST" : "GET", signal: abort.signal,
    credentials: "same-origin", cache: "no-store",
    ...(post ? {headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {}),
  }).finally(() => clearTimeout(timer));
}
function icon(key) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", icons[key] || icons.home);
  svg.append(path);
  return svg;
}
function link(key, url, kind, name = byKey[key][0]) {
  const a = document.createElement("a");
  a.href = url;
  a.className = kind;
  a.dataset.module = key;
  const glyph = document.createElement("span");
  if (kind) glyph.className = "glyph";
  glyph.append(icon(key));
  const title = document.createElement("b");
  title.textContent = name;
  a.append(glyph, title);
  if (key === "sales" && kind === "tile") {
    const hint = document.createElement("small");
    hint.textContent = "Сводка · План · Рейтинг";
    a.setAttribute("aria-label", name);
    a.append(hint);
  }
  return a;
}
function preview(key, kind = "tile", name = byKey[key][0]) {
  const button = document.createElement("button");
  button.type = "button";
  button.disabled = true;
  button.className = kind + " unavailable";
  button.dataset.module = key;
  button.setAttribute("aria-label", name + ", скоро");
  const glyph = document.createElement("span");
  glyph.className = "glyph";
  glyph.append(icon(key));
  const title = document.createElement("b");
  title.textContent = name;
  button.append(glyph, title);
  return button;
}
// Optional previews share the mobile session. No names or amounts survive logout,
// a page-cache return or a workspace change. A preview never creates a launch grant.
const previewReads = new Set();
const waiting = [];
let rollover;
const number = new Intl.NumberFormat("ru", {maximumFractionDigits:1});
const moscow = new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Moscow"});
function drain() {
  while (previewReads.size<2 && waiting.length) {
    const {current,card,path,body,paint,fallback} = waiting.shift();
    if (current!==revision || !card.isConnected) continue;
    const abort = new AbortController();
    previewReads.add(abort);
    const timeout=setTimeout(()=>abort.abort(),7000);
    const ready=()=>current===revision && card.isConnected;
    void fetch(path,{method:"POST", credentials:"same-origin", cache:"no-store",
      headers:{"Content-Type":"application/json"},body:JSON.stringify(body),signal:abort.signal})
      .then(async response=>{
        if (!ready()) return;
        if (response.status===401) {
          ++revision;showLogin("Войди в Wokker снова.");return;
        }
        if (response.status===403 && card.dataset.module==="team") {
          card.remove();updateEmpty();return;
        }
        if (!response.ok) throw new Error();
        const value=await response.json();
        if (ready()) paint(value);
      }).catch(()=>{if(ready() && fallback)fallback();})
      .finally(()=>{clearTimeout(timeout);previewReads.delete(abort);drain();});
  }
}
function readPreview(current,card,path,body,paint,fallback) {
  waiting.push({current,card,path,body,paint,fallback});drain();
}
function span(style,copy=""){
  const item=document.createElement("span");
  item.className=style;item.textContent=copy;return item;
}
function tileCaption(card,text,name=byKey[card.dataset.module][0]){
  let caption=card.querySelector("small");
  if(!caption){caption=document.createElement("small");card.append(caption);}
  caption.textContent=text;
  card.setAttribute("aria-label",name);
  caption.id="preview-"+card.dataset.module;
  card.setAttribute("aria-describedby",caption.id);
}
function crew(card,result){
  if (!Array.isArray(result?.names))return;
  const names=result.names.filter(n=>typeof n==="string" && /^[\p{L}-]{2,32} \p{L}\.$/u.test(n)).slice(0,3);
  if (!names.length)return;
  tileCaption(card,names.map(name=>name.replace(" ","\u00a0")).join(" · "));
  const dots=span("initials");
  dots.setAttribute("aria-hidden","true");
  for (const n of names)dots.append(span("",(n[0]+n.split(" ")[1][0]).toLocaleUpperCase("ru")));
  card.append(dots);
}
// Exactly the closed hourly buckets behind Sales. Do not join gaps or graph
// a pair of totals which fails to reconcile, even when live turnover is valid.
function trend(report){
  if (!Array.isArray(report.timeline)||report.timeline.length>24)return null;
  let now=0,prior=0,index=-1;
  const points=[];
  for(const row of report.timeline){
    if (!/^(?:[01]\d|2[0-3]):00$/.test(row?.label))return null;
    const slot=Number(row.label.slice(0,2));
    if(slot<=index)return null;
    index=slot;
    if (row.actual!=null&&!Number.isFinite(row.actual)||row.previous!=null&&!Number.isFinite(row.previous))return null;
    now+=row.actual??0;prior+=row.previous??0;
    if (row.actual!=null && row.previous!=null)points.push({slot,now,prior});
  }
  if(Math.abs(now-report.turnover)>.05||Math.abs(prior-report.previous_turnover)>.05||
    !points.some((p,i)=>i && p.slot===points[i-1].slot+1))return null;
  const values=points.flatMap(p=>[p.now,p.prior]);
  const top=Math.max(0,...values),bottom=Math.min(0,...values);
  if(top<=bottom)return null;
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 112 66");svg.setAttribute("aria-hidden","true");
  svg.setAttribute("preserveAspectRatio","none");
  const start=points[0].slot,range=points[points.length-1].slot-start;
  for(const field of ["prior","now"]){
    const path=document.createElementNS(svg.namespaceURI,"path");
    path.setAttribute("d",points.map((p,i)=>{
      const x=5+(p.slot-start)*102/range,y=5+(top-p[field])*56/(top-bottom);
      return (i&&points[i-1].slot+1===p.slot?"L":"M")+x.toFixed(2)+" "+y.toFixed(2);
    }).join(" "));
    path.setAttribute("vector-effect","non-scaling-stroke");
    svg.append(path);
  }
  const last=points[points.length-1],dot=document.createElementNS(svg.namespaceURI,"circle");
  dot.setAttribute("cx","107");dot.setAttribute("cy",String(5+(top-last.now)*56/(top-bottom)));
  dot.setAttribute("r","2.7");
  svg.append(dot);
  return svg;
}
function salesCard(current,card){
  const area=card.querySelector("small"), stamp=span("stamp","Сегодня");
  card.insertBefore(stamp,area);
  area.id="home-today";stamp.id="home-today-time";
  card.setAttribute("aria-describedby","home-today-time home-today");
  area.className="sales-preview pending";
  area.textContent="";area.setAttribute("aria-busy","true");
  function paint(data,failed=false){
    area.removeAttribute("aria-busy");area.className="sales-preview";
    area.replaceChildren();stamp.textContent="Сегодня";
    const day=moscow.format(new Date()),live=data?.live_today;
    const valid=data?.date_from===day&&data?.date_to===day&&
      (live==null||!Object.keys(live).length||live.date===day);
    const actual=valid&&data.has_data===true&&Number.isFinite(data.turnover)?data.turnover:null;
    const latest=valid&&Number.isFinite(live?.turnover)?live.turnover:null;
    if(actual===null&&(latest===null||latest===0)){
      area.append(span("missing",failed?"Не удалось обновить":"Нет данных"),span("secondary","Сводка · План · Рейтинг"));return;
    }
    const cutoff=Number.isInteger(data.cutoff_hour)&&data.cutoff_hour>=0&&data.cutoff_hour<=24?
      "до "+String(data.cutoff_hour).padStart(2,"0")+":00":"";
    if(latest!==null && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(live.loaded_at))stamp.textContent+=" к "+live.loaded_at;
    else if(cutoff&&actual!==null)stamp.textContent+=" "+cutoff;
    const total=latest??actual;
    const sum=span("turnover",(live?.confirmed_empty===true&&total===0?"0,00":number.format(total))+" ₽");
    const values=span("values");values.append(sum);area.append(values);
    const lastWeek=new Date(Date.parse(day+"T00:00:00Z")-7*86400000).toISOString().slice(0,10);
    const past=data.previous_turnover;
    if(actual===null||!Number.isFinite(past)||data.previous_date_from!==lastWeek||data.previous_date_to!==lastWeek){
      values.append(span("secondary","Нет сравнения"));return;
    }
    values.append(span("secondary","К прошлой неделе"+(cutoff?" · "+cutoff:"")));
    const diff=actual-past,sign=diff>0?"+":"";
    const change=span("change "+(diff>0?"gain":diff<0?"loss":"even"));
    if(past>0)change.append(span("percent",sign+number.format(100*diff/past)+"%"));
    change.append(span("",sign+number.format(diff)+" ₽"));values.append(change);
    const chart=trend(data);if(chart)area.append(chart);
  }
  const update=()=>readPreview(current,card,"/api/portal/sales/home-preview",
    {},data=>paint(data),()=>paint(null,true));
  function schedule(){
    // Hide yesterday before a delayed response can be reused on the new Moscow day.
    const ms=86400000-(Date.now()+10800000)%86400000;
    rollover=setTimeout(()=>{
      if(current!==revision||!card.isConnected)return;
      paint(null);update();schedule();
    },ms+25);
  }
  update();schedule();
}
function liveCards(current,user){
  const role=user.workdesk_role;
  const tile=key=>node("sections").querySelector('a[data-module="'+key+'"]');
  const sales=tile("sales"), orders=tile("orders"),control=tile("control");
  const guest=role==="secret_guest";
  if(sales&&!guest)salesCard(current,sales);
  if(orders&&!guest){
    if(role==="territory_manager"){
      tileCaption(orders,"Очередь заказов");
      readPreview(current,orders,"/api/portal/orders/territory_queue",{status:"review",offset:0},result=>{
        const stats=result?.data?.metrics,a=stats?.review_ready,b=stats?.review_waiting;
        if([a,b].every(n=>Number.isSafeInteger(n)&&n>=0))tileCaption(orders,a+b?(a+b)+" на согласовании":"Нет на согласовании");
      });
    }else if(role==="manager"){
      tileCaption(orders,"Мои заказы и новая заявка");
      readPreview(current,orders,"/api/portal/orders/history",{offset:0},result=>{
        const rows=result?.data?.orders;
        if(!Array.isArray(rows))return;
        const count=rows.filter(row=>row?.status==="submitted").length;
        if(count)tileCaption(orders,count+(result.data.next_offset!=null?"+":"")+" на согласовании");
        else if(!rows.length)tileCaption(orders,"Пока нет заказов");
      });
    }else tileCaption(orders,"Открыть заказы");
  }
  if(control){
    // Compact visible label; preserve the full module name in the accessible link.
    control.querySelector("b").textContent="Control";
    tileCaption(control,guest?"Проверка тайного гостя":"Проверки ресторанов");
    if(["territory_manager","hr","project_lead","owner"].includes(role)){
      readPreview(current,control,"/api/portal/control/registry",{mode:"pending"},data=>{
        if(!Array.isArray(data?.checks)||typeof data.more!=="boolean")return;
        const count=data.checks.length;
        tileCaption(control,"В работе: "+count+(data.more?"+":""));
      });
    }
  }
}
// Employee schedule stays in the mobile shell. No route to the planning editor.
const weekApi = "/api/portal/mobile/personal-week";
const teamScheduleApi = "/api/portal/employee/mobile/team-schedule";
let weekDialog, describeWeek, pendingWeek;
let pageParked = false, restoringWeek = false, rosterOnlyRevision = null;
// Preserve selection only; a hidden document must not retain private roster DOM.
function parkWeek() {
  pendingWeek = describeWeek?.() || pendingWeek;
  if (weekDialog || restoringWeek) {
    // Drop both private surfaces and invalidate old preview callbacks while
    // parked. Keep only the restaurant/date selection, never an old grant.
    ++revision; restoringWeek = false;
    clearWorkspace();
  }
}
function resumeWeek() {
  if (document.hidden || pageParked || restoringWeek || !pendingWeek) return;
  restoringWeek = true;
  workspace.hidden = true;
  status.textContent = "Восстанавливаем расписание…";
  void load(true);
}
function weekNode(kind, text, cls) {
  const item = document.createElement(kind);
  item.textContent = text;
  if (cls) item.className = cls;
  return item;
}
function weekButton(text, action) {
  const button = weekNode("button", text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}
function clearWeek() {
  describeWeek = null;
  if (!weekDialog) return;
  weekDialog.close();
  weekDialog.replaceChildren();
  weekDialog.remove();
  weekDialog = null;
}
function returnFromRoster() {
  const needsHome = rosterOnlyRevision === revision;
  clearWeek();
  if (!needsHome) return;
  // The restored dialog did not mount Home. Re-read grants before showing it:
  // a role or restaurant may have changed while the roster was open.
  rosterOnlyRevision = null;
  pendingWeek = null;
  status.textContent = "Открываем портал…";
  void load();
}
function pointNotice(notice) {
  if (notice?.capability !== "personal_schedule_point_v7" ||
      !["current","next"].includes(notice.week) || !/^\d{4}-\d{2}-\d{2}$/.test(notice.day) ||
      typeof notice.restaurant !== "string" || !notice.restaurant.trim() ||
      typeof notice.cancelled_at_point !== "boolean" ||
      !Array.isArray(notice.point_shifts) || !notice.point_shifts.length || notice.point_shifts.length > 16 ||
      !notice.point_shifts.every(s => s?.restaurant === notice.restaurant &&
        typeof s.position === "string" && s.position.trim() &&
        Number.isInteger(s.start) && Number.isInteger(s.end) && s.start >= 0 && s.start < s.end && s.end <= 1440)) return null;
  return {day: notice.day, restaurant: notice.restaurant, cancelled: notice.cancelled_at_point,
          shifts: notice.point_shifts};
}
function weekContent(data, area, selectedDate, onSelect, cancelledDay, pointEvent) {
  const dates = data.days;
  const validDate = iso => typeof iso === "string" && /^\d{4}-\d{2}-\d{2}$/.test(iso)
    && Number.isFinite(Date.parse(iso + "T12:00:00Z"));
  const label = value => typeof value === "string" && value.trim() ? value.trim() : "";
  if (!Array.isArray(dates) || dates.length !== 7 || !validDate(data.today) || !label(data.restaurant) ||
      !dates.every((day, i) => validDate(day?.date) &&
        Date.parse(day.date+"T12:00:00Z") === Date.parse(dates[0].date+"T12:00:00Z")+i*86400000)) throw new Error();
  const validShift = ({start,end,restaurant}) => Number.isInteger(start) && Number.isInteger(end) &&
    start >= 0 && start < end && end <= 1440 && !!restaurant;
  const published = dates.map(day => {
    if ((day.shifts !== null && !Array.isArray(day.shifts)) ||
        (day.assignments !== undefined && !Array.isArray(day.assignments))) throw new Error();
    const entries = (day.shifts || []).map(pair => {
      if (!Array.isArray(pair) || pair.length !== 2) throw new Error();
      return {start:pair[0], end:pair[1], restaurant:label(data.restaurant), position:label(data.position)};
    }).concat((day.assignments || []).map(assignment => ({
      start:assignment?.start, end:assignment?.end,
      restaurant:label(assignment?.restaurant), position:label(assignment?.position)
    })));
    if (!entries.every(validShift)) throw new Error();
    entries.sort((a,b) => a.start-b.start || a.end-b.end);
    return {day, entries};
  });
  const format = iso => shortDate.format(new Date(iso+"T12:00:00Z"));
  const time = minutes => String(Math.floor(minutes / 60)).padStart(2,"0") +
                          ":" + String(minutes % 60).padStart(2,"0");
  // Only identify the nearest remaining shift using a clock matching the
  // server's Moscow date. If the device date is inconsistent, omit the label.
  const parts = Object.fromEntries(rosterClock.formatToParts(new Date())
    .filter(part => part.type !== "literal").map(part => [part.type, part.value]));
  const clockMatches = [parts.year,parts.month,parts.day].join("-") === data.today;
  const minute = Number(parts.hour)*60+Number(parts.minute);
  const nearest = clockMatches && dates.some(day => day.date === data.today)
    ? published.find(({day,entries}) => day.date >= data.today &&
        entries.some(shift => day.date > data.today || shift.end > minute)) : undefined;
  const nearestShift = nearest?.entries.find(shift => nearest.day.date !== data.today || shift.end > minute);
  let picked = dates.some(day => day.date === selectedDate) ? selectedDate :
    nearest?.day.date || (dates.some(day => day.date === data.today) ? data.today :
      published.find(({entries}) => entries.length)?.day.date || dates[0].date);
  const period = weekNode("div", "", "personal-period");
  const first = dates[0].date, last = dates[6].date;
  const range = first.slice(0,7) === last.slice(0,7)
    ? Number(first.slice(-2))+"–"+format(last) : format(first)+" – "+format(last);
  period.append(weekNode("h3",range), weekNode("span","Московское время","personal-timezone"));
  const content = document.createDocumentFragment();
  content.append(period);
  if (pointEvent && dates.some(day => day.date === pointEvent.day)) {
    const event = weekNode("section","","personal-period");
    event.setAttribute("aria-label","Изменение личной смены");
    event.append(weekNode("strong", (pointEvent.cancelled ? "Отмена смены: " : "Изменение смены: ") +
      pointEvent.restaurant + ", " + format(pointEvent.day)));
    for (const shift of pointEvent.shifts)
      event.append(weekNode("p",time(shift.start)+"–"+time(shift.end)+", "+shift.position));
    content.append(event);
  }
  if (published.every(({day,entries}) => day.shifts === null && !entries.length)) {
    content.append(weekNode("strong", "Расписание ещё не опубликовано", "blank"),
                   weekNode("p", "Здесь появятся твои смены на выбранную неделю."));
  } else {
    const list = weekNode("ol", "", "personal-days");
    const rows = [];
    function applySelection(date) {
      picked = date;
      onSelect(date);
      for (const {day,row,button,details} of rows) {
        const expanded = day.date === date;
        row.classList.toggle("personal-selected",expanded);
        if (button) button.setAttribute("aria-expanded",String(expanded));
        for (const node of details) node.hidden = !expanded;
      }
    }
    for (const [i,{day,entries}] of published.entries()) {
      const row = weekNode("li", "", "personal-day");
      const today = data.today === day.date;
      if (today) row.setAttribute("aria-current","date");
      const dateBox = weekNode("span","","personal-day-date");
      dateBox.append(weekNode("small",["Пн","Вт","Ср","Чт","Пт","Сб","Вс"][i]),
                     weekNode("strong",String(Number(day.date.slice(-2)))));
      const body = weekNode("span","","personal-day-body");
      const details = [];
      let button = null;
      if (entries.length) {
        for (const [index,entry] of entries.entries()) {
          const shift = weekNode("span","","personal-shift");
          if (index === 0 || entry === nearestShift) {
            const caption = weekNode("small",entry === nearestShift ? "Ближайшая смена" : "Смена","personal-shift-caption");
            if (entry === nearestShift) caption.classList.add("personal-nearest");
            shift.append(caption);details.push(caption);
          }
          shift.append(weekNode("strong",time(entry.start)+"–"+time(entry.end),"personal-shift-time"),
                       weekNode("span",entry.restaurant,"personal-shift-restaurant"));
          if (entry.position) {
            const position = weekNode("small",entry.position,"personal-shift-role");
            shift.append(position);details.push(position);
          }
          body.append(shift);
        }
        button = weekButton("",() => applySelection(day.date));
        button.className = "personal-day-control";
        button.setAttribute("aria-label",format(day.date)+", "+entries.map(({start,end,restaurant,position}) =>
          [time(start)+"–"+time(end),restaurant,position].filter(Boolean).join(", ")).join("; "));
        const chevron = weekNode("span","›","personal-day-chevron");
        chevron.setAttribute("aria-hidden","true");
        button.append(dateBox,body,chevron);
        row.append(button);
      } else {
        const empty = weekNode("div","","personal-day-empty");
        const label = day.shifts === null ? "Не опубликовано" :
          day.date === cancelledDay ? "Смена отменена" : "Нет смены";
        body.append(weekNode("small",label,"personal-empty-label"));
        if (today) body.append(weekNode("small","Сегодня","personal-today-label"));
        empty.append(dateBox,body);
        row.append(empty);
      }
      rows.push({row,day,button,details});list.append(row);
    }
    applySelection(picked);
    content.append(list);
  }
  onSelect(picked);
  area.replaceChildren(content);
}
function showWeek(resume) {
  clearWeek();
  const dialog = weekDialog = document.createElement("dialog");
  dialog.className = "personal-week personal-week-v7";
  dialog.setAttribute("aria-label", "Моё расписание");
  dialog.addEventListener("cancel", e => { e.preventDefault(); returnFromRoster(); });
  const switcher = weekNode("div", "", "selector");
  const area = weekNode("section", "");
  area.setAttribute("aria-live","polite");
  let generation = 0, selectedOffset = resume?.offset === 1 ? 1 : 0;
  let selectedDate = typeof resume?.date === "string" ? resume.date : null;
  describeWeek = () => ({kind:"personal", offset:selectedOffset, date:selectedDate});
  async function display(which) {
    if (which !== selectedOffset) selectedDate = null;
    selectedOffset = which;
    const id = ++generation;
    for (const [i, button] of Array.from(switcher.children).entries())
      button.setAttribute("aria-pressed", String(i === which));
    area.replaceChildren(weekNode("p", "Загружаем смены…"));
    const live = () => dialog === weekDialog && id === generation && !document.hidden;
    try {
      const response = await request(weekApi + (which ? "/next" : "/current"));
      if (!live()) return;
      if (response.status === 401) { ++revision; return showLogin("Войди снова."); }
      if ([403,404].includes(response.status)) {
        clearWeek();
        return void load();
      }
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (live()) {
        weekContent(data,area,selectedDate,date => { selectedDate = date; },resume?.cancelledDay,resume?.pointEvent);
      }
    } catch {
      if (live()) area.replaceChildren(weekNode("p", "Не удалось загрузить расписание."),
                                     weekButton("Повторить", () => display(which)));
    }
  }
  switcher.append(weekButton("Эта неделя", () => display(0)), weekButton("Следующая", () => display(1)));
  const top = weekNode("header","");
  const back = weekButton("‹",returnFromRoster);
  back.className = "personal-back";
  back.setAttribute("aria-label","Назад");
  top.append(back, weekNode("h2", "Wokker расписание"));
  dialog.append(top, switcher, area);
  document.body.append(dialog);
  dialog.showModal();
  void display(selectedOffset);
}
const rosterDayDate = new Intl.DateTimeFormat("ru", {
  timeZone: "Europe/Moscow", weekday: "long", day: "numeric", month: "long",
});
const rosterDayFromIso = iso => new Date(iso + "T12:00:00Z");
const rosterClock = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
function rosterAttendance(data, day, restaurantKey, now, historical = false) {
  const fact = day.attendance;
  // No compatible server projection means the existing plan-only behavior.
  if (fact?.version !== 1 || (historical ? day.date >= data.today : day.date !== data.today)) return null;
  const unavailable = {state: "unavailable"};
  const noPlan = day.shifts === null;
  if ((!noPlan && !Array.isArray(day.shifts)) || fact.date !== day.date || fact.restaurant_key !== restaurantKey) return unavailable;
  if (historical && fact.state === "history_unmeasured")
    return {state:"history_unmeasured"};
  if (fact.state === "waiting") {
    const seconds = fact.retry_after_seconds;
    return Number.isInteger(seconds) && seconds >= 1 && seconds <= 30
      ? {state: "waiting", seconds} : unavailable;
  }
  const stale = fact.state === "stale";
  if ((stale && (fact.mapped_only !== true || fact.pilot_only === true)) ||
      !["ready", "empty", "stale"].includes(fact.state) ||
      typeof fact.as_of !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$/.test(fact.as_of)) return unavailable;
  const seenAt = Date.parse(fact.as_of), expires = seenAt + (stale ? 15 : 5) * 60 * 1000;
  if (!Number.isFinite(seenAt) || seenAt > now || expires <= now || (stale && now-seenAt < 5*60*1000)) return unavailable;
  const local = Object.fromEntries(rosterClock.formatToParts(seenAt)
    .filter(part => part.type !== "literal").map(part => [part.type, part.value]));
  const readDate = [local.year, local.month, local.day].join("-");
  if (readDate !== (historical ? data.today : day.date)) return unavailable;
  const observedMinute = Number(local.hour) * 60 + Number(local.minute);
  const latest = historical ? 1439 : observedMinute;
  const freshness = {expires, observedMinute, latest,
    networkMapped:fact.mapped_only === true && fact.pilot_only !== true,
    ...(stale && Number.isInteger(fact.retry_after_seconds) && fact.retry_after_seconds >= 1 && fact.retry_after_seconds <= 30
      ? {seconds:fact.retry_after_seconds}: {})};
  if (fact.state === "empty")
    return fact.pilot_only === true || fact.mapped_only === true
      ? {state:"empty", ...freshness, pilotOnly:fact.pilot_only === true} : unavailable;
  const isMinute = value => Number.isSafeInteger(value) && value >= 0 && value <= latest && value < 1440;
  const invalidClose = event => event.closed_minute !== undefined &&
    (!isMinute(event.closed_minute) || event.closed_minute < event.arrived_minute);
  const validActual = event => typeof event?.name === "string" && !!event.name.trim() &&
    event.name.length <= 150 && typeof event.position === "string" && !!event.position.trim() &&
    event.position.length <= 100 && isMinute(event.arrived_minute) && !invalidClose(event);
  if (noPlan) {
    if (fact.mapped_only !== true || "planned" in fact || "outside" in fact || "split_day" in fact || "unlinked" in fact ||
        !Array.isArray(fact.actual_only) || !fact.actual_only.length ||
        fact.actual_only.length > 200 || !fact.actual_only.every(validActual)) return unavailable;
    return {state: fact.state, actual: fact.actual_only, ...freshness};
  }
  if ("actual_only" in fact || !Array.isArray(fact.planned) || fact.planned.length > day.shifts.length ||
      !Array.isArray(fact.outside) || fact.outside.length > 200) return unavailable;
  const planned = new Map(), outside = [];
  for (const event of fact.planned) {
    if (!Number.isSafeInteger(event?.shift_index) || event.shift_index < 0 ||
        event.shift_index >= day.shifts.length || planned.has(event.shift_index) ||
        (!isMinute(event.arrived_minute) || invalidClose(event))) return unavailable;
    planned.set(event.shift_index, event);
  }
  for (const event of fact.outside) {
    if (!validActual(event)) return unavailable;
    outside.push(event);
  }
  const split = [], splitRows = new Set();
  if ("split_day" in fact) {
    if (!freshness.networkMapped || !Array.isArray(fact.split_day) || fact.split_day.length > 100) return unavailable;
    for (const event of fact.split_day) {
      const group = event?.shift_indexes;
      if (!Array.isArray(group) || group.length < 2 || group.length > day.shifts.length ||
          !isMinute(event.arrived_minute) || invalidClose(event)) return unavailable;
      let name, priorEnd = -1;
      for (const i of group) {
        if (!Number.isSafeInteger(i) || i < 0 || i >= day.shifts.length || planned.has(i) || splitRows.has(i))
          return unavailable;
        const row = day.shifts[i];
        if (!row || typeof row.employee !== "string" || !row.employee.trim() ||
            (name !== undefined && name !== row.employee) ||
            !Number.isInteger(row.start) || !Number.isInteger(row.end) ||
            row.start < 0 || row.end > 1440 || row.start >= row.end || row.start < priorEnd) return unavailable;
        name = row.employee; priorEnd = row.end; splitRows.add(i);
      }
      split.push({name, position:"Несколько плановых смен", arrived_minute:event.arrived_minute,
        ...(event.closed_minute !== undefined ? {closed_minute:event.closed_minute} : {})});
    }
  }
  const unlinked = fact.unlinked ?? [];
  if ("unlinked" in fact && (!freshness.networkMapped || !Array.isArray(fact.unlinked) ||
      !unlinked.length || unlinked.length > 100 || !unlinked.every(validActual))) return unavailable;
  if (stale && !planned.size && !outside.length && !split.length && !unlinked.length) return unavailable;
  return {state: fact.state, planned, outside, split, splitRows, unlinked, ...freshness};
}
const rosterTime = minutes => String(Math.floor(minutes / 60)).padStart(2, "0") +
                              ":" + String(minutes % 60).padStart(2, "0");
function rosterLedgerRow(shift, event, kind) {
  const row = weekNode("li", "", "roster-ledger-row");
  const missing = kind === "unconfirmed";
  if (missing || kind === "outside") row.className += " roster-ledger-attention";
  const who = weekNode("div", "", "roster-ledger-person");
  who.append(weekNode("b", shift ? shift.employee : event.name),
    weekNode("small", shift ? shift.position : event.position));
  if (event) {
    const tag = weekNode("small", event.closed_minute !== undefined ? "Явка закрыта" : "Приход отмечен", "roster-ledger-status");
    who.append(tag);
  }
  if (missing) who.append(weekNode("small", "Факт не подтверждён", "roster-ledger-pending"));
  if (kind === "splitPlan") who.append(weekNode("small", "Явка за день приведена ниже", "roster-ledger-status"));
  function column(label, start, end) {
    const col = weekNode("div", "", "roster-ledger-times");
    col.setAttribute("role", "group");
    col.setAttribute("aria-label", label);
    for (const [prefix, minute] of [["Приход", start], ["Уход", end]]) {
      const value = Number.isInteger(minute) ? rosterTime(minute) : "—";
      const part = weekNode("span", value);
      part.setAttribute("role", "img");
      part.setAttribute("aria-label", prefix + ": " + (value === "—" ? "нет данных" : value));
      col.append(part);
    }
    return col;
  }
  row.append(who, column("План", shift?.start, shift?.end),
    column("Факт", event?.arrived_minute, event?.closed_minute));
  if (missing || event?.closed_minute !== undefined || kind === "outside") {
    const details = weekNode("details", "", "roster-ledger-detail");
    const toggle = weekNode("summary", "Подробнее");
    toggle.setAttribute("aria-label", "Подробнее о явке: " + (shift?.employee ?? event.name));
    details.append(toggle);
    if (missing) details.append(weekNode("small", "Нет подтверждённой явки для этой смены. Возможно, сотрудник ещё не сопоставлен с iiko."));
    if (kind === "outside") details.append(weekNode("small", "Явка подтверждена без смены в опубликованном графике."));
    if (event?.closed_minute !== undefined) details.append(weekNode("small", "Способ закрытия не подтверждён."));
    who.append(details);
  }
  return row;
}
function withoutRosterDiagnostic(day) {
  const {attendance_coverage, attendance_core, attendance_cache_coverage_allowed, ...current}=day;return current;
}
function rosterCoverageReport() {
  const box = weekNode("div", ""), result = weekNode("div", "");
  result.setAttribute("aria-live","polite");
  const button = weekNode("button","Проверить сохранённые явки");
  button.type = "button";
  const states = {
    fresh_positive:"Свежий снимок", fresh_empty:"Свежий пустой снимок",
    stale_positive:"Сохранённые отметки старше 5 минут", stale_empty_unusable:"Пустой снимок устарел",
    expired:"Срок снимка истёк", no_snapshot:"Нет снимка для текущей карты",
    no_eligible:"Нет допущенных сотрудников", unmapped_restaurant:"Ресторан не сопоставлен",
    mapping_unavailable:"Карта недоступна на эту дату", unmeasured:"Не измерено"
  };
  const n = v => Number.isSafeInteger(v) && v >= 0 ? String(v) : "—";
  const mapStates={current:"в действующем периоде",expired:"срок истёк",not_yet_valid:"период ещё не наступил"};
  const mapReasons={map_missing:"Карта не настроена.",map_window_invalid:"Дата вне проверенного периода карты.",
    credentials_invalid:"Настройка доступа не прошла проверку.",point_unmapped:"В карте нет этой точки.",
    map_conflict:"Настройки карты конфликтуют.",map_invalid:"Карта не прошла проверку структуры.",unknown:"Причина не подтверждена."};
  button.addEventListener("click", async () => {
    button.disabled = true;
    result.textContent = "Проверяю сохранённые данные…";
    try {
      const res = await request(teamScheduleApi,{cache_coverage:true});
      if (!res.ok) throw Error();
      const body = await res.json();
      if (body.state === "busy") {
        result.textContent = "Проверка уже запрошена. Повторите через 30 секунд."; return;
      }
      let mapWindowNode=null;
      const window=body.mapping_window;
      if (window !== undefined) {
        const iso=value=>typeof value==="string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
        if (!window || !iso(window.valid_from) || !iso(window.valid_until) ||
            window.valid_from>window.valid_until || !Object.hasOwn(mapStates,window.state)) throw Error();
        mapWindowNode=weekNode("p","Базовая карта: "+window.valid_from+" — "+window.valid_until+
          " включительно · "+mapStates[window.state]+". Это срок карты, не факт получения явок.");
      }
      if (body.state === "unavailable" && mapWindowNode) {
        result.replaceChildren(mapWindowNode,weekNode("p","Охват сейчас не измерен."));
        return;
      }
      if (body.state !== "measured" || !Number.isInteger(body.gate_points) || body.gate_points < 0 ||
          body.gate_points > 15 || !Array.isArray(body.days) || body.days.length !== 2) throw Error();
      const excluded=body.excluded_inactive_points;
      if(excluded!==undefined&&(!Number.isInteger(excluded)||excluded<0||body.gate_points+excluded>15))throw Error();
      const nodes = [weekNode("p",(excluded===undefined?"Точек в проверке: ":"Активных точек в проверке: ") + body.gate_points),
        weekNode("small","Без нового запроса в iiko. Прочерк означает, что измерения нет, а не невыход.")];
      if(excluded>0)nodes.push(weekNode("p","Неактивных точек исключено: "+excluded));
      if (mapWindowNode) nodes.push(mapWindowNode);
      if(window?.state==="current"&&/^\d{4}-\d{2}-\d{2}$/.test(body.days[0]?.date)) {
        const left=(Date.parse(window.valid_until+"T00:00:00Z")-Date.parse(body.days[0].date+"T00:00:00Z"))/86400000;
        if(Number.isInteger(left)&&left>=0&&left<=3)
          nodes.push(weekNode("p","До конца проверенного периода карты: "+left+" дн. Требуется новая сверка."));
      }
      if (body.mapping_basis === "base_only") nodes.push(weekNode("p",
        "Важно: отчёт только по базовой карте. Дополнительные проверенные привязки и их снимки здесь не учтены."));
      for (const [i,day] of body.days.entries()) {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(day.date) || !Array.isArray(day.points) ||
            day.points.length !== body.gate_points) throw Error();
        const section = weekNode("details","");
        section.open = i === 0;
        section.append(weekNode("summary",(i===0?"Сегодня":"Вчера") + " · " + day.date));
        const fresh=day.points.filter(p=>["fresh_positive","fresh_empty"].includes(p?.state)).length;
        const staleCount=day.points.filter(p=>["stale_positive","stale_empty_unusable"].includes(p?.state)).length;
        section.append(weekNode("p","Свежие снимки: "+fresh+" · устаревшие: "+staleCount+
          " · без свежего или сохранённого снимка: "+(day.points.length-fresh-staleCount)));
        for (const p of day.points) {
          if (typeof p.restaurant !== "string" || !Object.hasOwn(states,p.state)) throw Error();
          const item = weekNode("details","");
          const snapshotLabel = body.mapping_basis === "base_only" && p.state === "no_snapshot"
            ? "Нет снимка для базовой карты" : states[p.state];
          const stateLabel=snapshotLabel+(Number.isSafeInteger(p.unmapped_active_cards)&&p.unmapped_active_cards>0
            ?" · базовая карта неполная":"");
          item.append(weekNode("summary",p.restaurant+": "+stateLabel),
            weekNode("p","В карте: "+n(p.mapped)+" · допущено: "+n(p.eligible)+" · активных без карты: "+n(p.unmapped_active_cards)));
          if (Object.hasOwn(mapReasons,p.mapping_reason) && ["mapping_unavailable","unmapped_restaurant"].includes(p.state))
            item.append(weekNode("p",mapReasons[p.mapping_reason]));
          const stale = ["stale_positive","stale_empty_unusable"].includes(p.state);
          let rows=p.upstream_rows, distinct=p.upstream_distinct, projected=p.projected;
          if (stale) {
            const observed=typeof p.observed_at==="string" &&
              /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})$/.test(p.observed_at)
              ? Date.parse(p.observed_at) : NaN;
            const sourceKnown=Number.isSafeInteger(rows) && rows>=0 && Number.isSafeInteger(distinct) && distinct>=0;
            if (Number.isFinite(observed)) {
              const {hour,minute}=Object.fromEntries(rosterClock.formatToParts(new Date(observed)).map(part=>[part.type,part.value]));
              const clock=hour+":"+minute+" МСК";
              item.append(weekNode("p",sourceKnown
                ? "Ответ iiko на "+clock+" (время сохранённого снимка), не текущие данные."
                : "Сохранённый снимок на "+clock+", не текущие данные."));
            }
            if (!Number.isFinite(observed) || !sourceKnown) {rows=null;distinct=null;}
            if (!Number.isFinite(observed) || p.state==="stale_empty_unusable") projected=null;
          }
          item.append(weekNode("p","Строк iiko: "+n(rows)+" · сотрудников iiko: "+n(distinct)+" · в снимке: "+n(projected)));
          if (p.reconciliation === "partial" && Number.isSafeInteger(p.projection_gap) && p.projection_gap > 0) {
            item.append(weekNode("p","Расхождение при обработке: число сотрудников, не вошедших в снимок из ответа iiko, — "+p.projection_gap+". Это не отсутствие на смене."));
          }
          section.append(item);
        }
        nodes.push(section);
      }
      result.replaceChildren(...nodes);
    } catch (_) {
      result.textContent = "Охват сейчас не измерен.";
    } finally { button.disabled = false; }
  });
  box.append(button,result);
  return box;
}

function rosterDiagnostic(day) {
  const c = day.attendance_coverage, f = day.attendance_core;
  const source = {upstream:"Ответ iiko", local_cache:"Локальный кеш", shared_cache:"Общий кеш",
    waiting:"Ожидание", unavailable:"Данные недоступны", not_requested:"Запрос не выполнялся"};
  const known = c && Object.hasOwn(source,c.source);
  const allowReport=day.attendance_cache_coverage_allowed===true;
  if (!known && !allowReport) return null;
  const detail = weekNode("details", "", "roster-ledger-detail");
  detail.append(weekNode("summary", "Диагностика iiko"));
  if (!known) {
    // Fast cache DTO has no measured figures. Only the server-authorized action.
    detail.append(rosterCoverageReport());
    return detail;
  }
  const count = v => Number.isSafeInteger(v) && v >= 0 ? String(v) : "Не измерено";
  const line = (k,v) => detail.append(weekNode("p", k + ": " + v));
  line("Источник",source[c.source]);
  line("Сопоставлено в этой точке",count(c.configured));
  line("Допущено к проверке",count(c.eligible));
  line("Записей в ответе iiko",count(c.upstream_rows));
  line("Сотрудников в ответе iiko",count(c.upstream_distinct));
  detail.append(weekNode("small", "Ответ iiko уже ограничен точкой, сотрудниками, датой и выбранными типами явок."));
  line("Показано в расписании",count(c.projected));
  if (f && ["shared","gate","hold","warm"].every(k => typeof f[k] === "boolean")) {
    line("Общий кеш", f.shared ? "Включён" : "Выключен");
    line("Лимит запросов", f.gate ? "Включён" : "Выключен");
    line("Защита при ограничении iiko", f.hold ? "Включена" : "Выключена");
    line("Фоновый прогрев", f.warm ? "Включён" : "Выключен");
    line("Точек в разрешённой группе",count(f.allowed_points));
    line("Точек со свежими данными по сети",count(f.fresh_points));
    detail.append(rosterCoverageReport());
    detail.append(weekNode("small", "Настройки на момент загрузки. Включённый прогрев не подтверждает свежесть всех точек."));
  } else if (allowReport) detail.append(rosterCoverageReport());
  return detail;
}
function rosterShiftMapping(day, area, panel, planned, context) {
  const token=day.mapping_plan;
  if (!context || typeof token!=="string" || !/^[0-9a-f]{64}$/.test(token) ||
      !Array.isArray(day.shifts) || !day.shifts.length || day.shifts.length>200) return null;
  const labels={mapped:"сопоставлен", unmapped:"нет в карте", ineligible:"не допущен", unchecked:"не проверено"};
  const box=weekNode("div",""), result=weekNode("p","");
  result.setAttribute("aria-live","polite");
  const button=weekButton("Проверить сопоставление смен",async()=>{
    if (button.disabled || !context.live() || !area.contains(panel)) return;
    button.disabled=true;
    for (const old of planned.querySelectorAll(".roster-mapping-state")) old.remove();
    result.textContent="Проверяю сопоставление…";
    const live=()=>context.live() && area.contains(panel) && area.contains(planned);
    try {
      const response=await request(teamScheduleApi,{check_shift_mapping:true,restaurant:context.key,
        work_date:day.date,mapping_plan:token});
      if (!live()) return;
      if ([401,403,404].includes(response.status)) { context.denied(response.status);return; }
      if (response.status===409) {
        result.textContent="Расписание изменилось. Открой этот день заново.";return;
      }
      if (!response.ok) throw Error();
      const body=await response.json();
      if (!live()) return;
      if (body.mapping_plan!==token || !Array.isArray(body.statuses) ||
          body.statuses.length!==day.shifts.length || body.statuses.length!==planned.children.length ||
          !body.statuses.every(v=>typeof v==="string" && Object.hasOwn(labels,v))) throw Error();
      const spots=Array.from(planned.children).map(row=>row.querySelector(".roster-ledger-person"));
      if (spots.some(spot=>!spot)) throw Error();
      spots.forEach((spot,i)=>spot.append(weekNode("small","iiko: "+labels[body.statuses[i]],"roster-mapping-state")));
      result.textContent="Только сопоставление смен в плане. Оно не подтверждает приход или уход.";
    } catch {
      if (live()) result.textContent="Сопоставление сейчас не проверено.";
    } finally { if (live()) button.disabled=false; }
  });
  box.append(button,result);
  return box;
}
function teamScheduleDay(data, day, area, attendance, mappingContext=null) {
  const panel = weekNode("div", "", "team-roster-card roster-ledger");
  panel.setAttribute("role", "region");
  panel.setAttribute("aria-label", data.restaurant + ", " + rosterDayDate.format(rosterDayFromIso(day.date)));
  const ready = attendance?.state === "ready";
  const stale = attendance?.state === "stale", hasFacts = ready || stale;
  const extras = hasFacts ? (attendance.actual ?? attendance.outside ?? []) : [];
  const withoutPlan = day.shifts === null;
  const summary = weekNode("div", "", "roster-ledger-metrics");
  const meta = weekNode("div", "", "roster-ledger-meta");
  meta.append(weekNode("span", "Расписание и явки"));
  const metric = (label, value) => {
    const item = weekNode("span", "", "roster-ledger-metric");
    item.append(weekNode("b", String(value)), " " + label);
    summary.append(item);
  };
  if (Array.isArray(day.shifts)) metric("по плану", day.shifts.length);
  if (ready) {
    if (attendance.planned) metric("подтверждено", attendance.planned.size + attendance.split.length);
    if (attendance.outside) metric("вне графика", attendance.outside.length);
    if (attendance.actual) metric("явок iiko", attendance.actual.length);
    if (attendance.unlinked?.length) metric("без привязки", attendance.unlinked.length);
  }
  if (attendance?.state === "empty" && attendance.networkMapped && !withoutPlan)
    metric("подтверждено", 0);
  if ((hasFacts || attendance?.state === "empty") && Number.isInteger(attendance.observedMinute)) {
    const stamp = weekNode("small", (stale ? "Последние данные iiko · " : "iiko · ") + rosterTime(attendance.observedMinute), "roster-ledger-asof");
    stamp.title = "Время получения данных, Москва";
    meta.append(stamp);
  }
  panel.append(meta);
  if (summary.childNodes.length) panel.append(summary);
  const notices = {loading:"Загружаем явки…", waiting:"Ожидаем данные iiko…", unavailable:"Данные о приходе пока недоступны.",
    history_unmeasured:"Исторические явки этой даты пока не измерены по актуальной карте. Показан только план.",
    stale:attendance?.refreshing ? "Обновляем явки. Пока показаны последние сохранённые отметки." :
      attendance?.seconds ? "Ожидаем обновления iiko. Пока показаны последние отметки." :
      "Последние сохранённые отметки. Актуальные данные пока не подтверждены."};
  if (attendance && Object.hasOwn(notices, attendance.state))
    panel.append(weekNode("p", notices[attendance.state], "team-roster-fact-note"));
  if (attendance?.state === "empty") {
    if (withoutPlan) panel.append(weekNode("h4", "Фактические явки iiko"));
    const note = weekNode("p", "Отметок пока нет", "team-roster-fact-note");
    note.append(weekNode("span", attendance.pilotOnly ? " · Проверка одного сотрудника." : " · По сопоставленным сотрудникам."));
    panel.append(note);
  }
  const unlinked = hasFacts ? attendance.unlinked ?? [] : [];
  if (!day.shifts?.length && !unlinked.length)
    panel.append(weekNode("p", withoutPlan ? "Расписание на этот день пока недоступно." : "На этот день смен нет.", "team-roster-empty"));
  const hasOutside = !!attendance?.outside?.length && hasFacts && !withoutPlan;
  const planned = weekNode("ul", "", "team-roster-shifts");
  const unconfirmed = new Set();
  for (const [i, shift] of (day.shifts ?? []).entries()) {
    // The global mapped network is not proof this individual was eligible.
    const review = (ready || attendance?.state === "empty") && attendance.networkMapped &&
      Number.isInteger(shift.start) && shift.start >= 0 && shift.start <= attendance.latest &&
      !attendance.planned?.has(i) && !attendance.splitRows?.has(i);
    if (review) unconfirmed.add(i);
    planned.append(rosterLedgerRow(shift, hasFacts ? attendance.planned?.get(i) : null,
      review ? "unconfirmed" : attendance?.splitRows?.has(i) ? "splitPlan" : "planned"));
  }
  let splitHeading, splitList, detachedHeading, detachedList;
  const attentionCount = unconfirmed.size + (hasOutside ? attendance.outside.length : 0);
  if (day.shifts?.length && (ready || (attendance?.state === "empty" && attendance.networkMapped))) {
    const filter = weekNode("div", "", "roster-ledger-filter");
    filter.setAttribute("role", "group"); filter.setAttribute("aria-label", "Фильтр ведомости");
    const set = attention => {
      Array.from(planned.childNodes).forEach((row, i) => { row.hidden = attention && !unconfirmed.has(i); });
      if (splitHeading) splitHeading.hidden = splitList.hidden = attention;
      if (detachedHeading) detachedHeading.hidden = detachedList.hidden = attention;
      all.setAttribute("aria-pressed", String(!attention));
      check.setAttribute("aria-pressed", String(attention));
    };
    const all = weekButton("Все", () => set(false));
    const check = weekButton(attentionCount ? "Требуют внимания · " + attentionCount : "Требуют внимания", () => set(true));
    check.disabled = attentionCount === 0;
    filter.append(all, check); set(false); panel.append(filter);
  }
  if (day.shifts?.length || extras.length || unlinked.length) {
    const header = weekNode("div", "", "roster-ledger-head");
    for (const label of ["Сотрудник", "План", "Факт"]) header.append(weekNode("span", label));
    panel.append(header);
  }
  if (planned.childNodes.length) panel.append(planned);
  const mappingCheck=rosterShiftMapping(day,area,panel,planned,mappingContext);
  if (mappingCheck) panel.append(mappingCheck);
  if (hasFacts && attendance.split?.length) {
    splitList = weekNode("ul", "", "team-roster-shifts");
    for (const event of attendance.split) splitList.append(rosterLedgerRow(null, event, "actual"));
    splitHeading = weekNode("h4", "Явки за день · несколько смен");
    panel.append(splitHeading, splitList);
  }
  if (unlinked.length) {
    detachedHeading = weekNode("h4", "Явки без привязки к смене");
    detachedList = weekNode("ul", "", "team-roster-shifts");
    for (const event of unlinked) detachedList.append(rosterLedgerRow(null, event, "actual"));
    panel.append(detachedHeading, detachedList);
  }
  if (extras.length) {
    const rows = weekNode("ul", "", "team-roster-shifts");
    for (const event of extras) rows.append(rosterLedgerRow(null, event, hasOutside ? "outside" : "actual"));
    panel.append(weekNode("h4", withoutPlan ? "Фактические явки iiko" : "Вне графика"), rows);
  }
  if (day.shifts?.length || extras.length || unlinked.length)
    panel.append(weekNode("p", "Верхнее время — приход, нижнее — уход. Прочерк — нет данных.", "roster-ledger-key"));
  const diagnostic = rosterDiagnostic(day);
  if (diagnostic) panel.append(diagnostic);
  area.replaceChildren(panel);
}

const teamV7Api = teamScheduleApi + "-v7";
function showTeamV7(resume=null,single=false) {
  clearWeek();
  const dialog=weekDialog=document.createElement("dialog");
  dialog.className="personal-week roster-v7"+(single?" v7-own":"");
  dialog.setAttribute("aria-label","Wokker расписание");
  const area=weekNode("section","");
  area.setAttribute("aria-live","polite");
  const top=weekNode("header","");
  const back=weekButton("‹",()=>restaurant&&!single ? open(null) : returnFromRoster());
  back.setAttribute("aria-label","Назад");
  const title=weekNode("h2","Wokker расписание");
  top.append(back,title);
  const dateRow=weekNode("div","","v7-date");
  const calendar=document.createElement("input");
  calendar.type="date"; calendar.setAttribute("aria-label","Выбрать дату");
  const label=weekNode("span","");
  const prev=weekButton("‹",()=>move(-1)), next=weekButton("›",()=>move(1));
  prev.setAttribute("aria-label","Предыдущий день");
  next.setAttribute("aria-label","Следующий день");
  const datePicker=weekNode("label","","v7-picker");
  datePicker.append(icon("schedule"),label,calendar);
  dateRow.append(prev,datePicker,next);
  const point=weekNode("div","","v7-point");
  const pointButton=weekButton("Все рестораны",()=>open(null)); pointButton.disabled=single;point.append(pointButton);
  const diagnosticArea=weekNode("section","");
  dialog.append(top,dateRow,point,area,diagnosticArea);
  let restaurant=resume?.restaurant||null, day=resume?.date||moscowDay(), serial=0, axisStart=480, factAvailable=false;
  let explicit=resume ? resume.explicit===true : true, today=moscowDay(), expiryTimer;
  dialog.addEventListener("close",()=>clearTimeout(expiryTimer),{once:true});
  function moscowDay() {
    return new Intl.DateTimeFormat("sv-SE",{timeZone:"Europe/Moscow",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
  }
  function offset(iso,n) {const d=new Date(iso+"T12:00:00Z");d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10);}
  function maxDate() {const d=new Date(today+"T12:00:00Z");return offset(today,13-((d.getUTCDay()+6)%7));}
  function updateDate() {
    calendar.min=offset(today,-7);calendar.max=maxDate();calendar.value=day;
    label.textContent=new Intl.DateTimeFormat("ru-RU",{weekday:"long",day:"numeric",month:"long",timeZone:"UTC"}).format(new Date(day+"T12:00:00Z"));
    prev.disabled=day<=calendar.min;next.disabled=day>=calendar.max;
  }
  function changeDay(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)||value<calendar.min||value>calendar.max)return;
    day=value;explicit=true;void fetchView();
  }
  function move(n){changeDay(offset(day,n));}
  calendar.addEventListener("change",()=>changeDay(calendar.value));
  function open(key){restaurant=key;explicit=true;void fetchView();}
  describeWeek=()=>({kind:"team-v7",restaurant,date:day,explicit});
  dialog.addEventListener("cancel",e=>{e.preventDefault();if(restaurant&&!single)open(null);else returnFromRoster();});
  const fmt=n=>Number.isSafeInteger(n)&&n>=0&&n<=1440?String(Math.floor(n/60)).padStart(2,"0")+":"+String(n%60).padStart(2,"0"):"—";
  const count=n=>Number.isSafeInteger(n)&&n>=0?n:"—";
  function actualCount(s) {
    return s.planned_count===null&&s.attendance_state==="partial"&&Number.isSafeInteger(s.confirmed_actual_count)&&s.confirmed_actual_count>0
      ?s.confirmed_actual_count:null;
  }
  function status(s) {
    const actual=actualCount(s);
    if(actual!==null)return "Не менее "+actual+" подтверждено без расписания · неполные данные";
    if(s.attendance_state==="partial")return s.confirmed_count===null?"Покрытие явок неполное":"Не менее "+s.confirmed_count+" подтверждено · неполные данные";
    if(s.attendance_state==="ready"||s.attendance_state==="empty")
      return s.planned_count-s.confirmed_count+" не подтверждено";
    if(s.attendance_state==="plan_only")return "Только план";
    return "Явки пока недоступны";
  }
  function progress(s) {
    if(s.planned_count===null)return null;
    const bar=document.createElement("progress");
    bar.className="v7-progress";
    bar.max=Math.max(1,s.planned_count||0);
    bar.value=Math.max(0,Math.min(bar.max,s.confirmed_count||0));
    if(s.confirmed_count===null)bar.classList.add("unknown");
    bar.setAttribute("aria-label","Подтверждённые явки");
    return bar;
  }
  function territory(data) {
    if(!Array.isArray(data.restaurants))throw new Error();
    const h=weekNode("div","","v7-list-head");
    h.append(weekNode("b","Рестораны"),weekNode("small","Есть факт / в плане"));
    const list=weekNode("div","","v7-card v7-restaurants");
    for(const s of data.restaurants) {
      const row=weekButton("",()=>open(s.key));row.className="v7-restaurant-row";
      const head=weekNode("div","","v7-row-head");
      head.append(weekNode("strong",s.name),weekNode("b",count(actualCount(s)??s.confirmed_count)+" / "+count(s.planned_count)+"  ›"));
      row.append(head);
      const bar=progress(s);if(bar)row.append(bar);
      row.append(weekNode("small",status(s)));
      list.append(row);
    }
    if(!data.restaurants.length)list.append(weekNode("p","Нет доступных ресторанов"));
    area.replaceChildren(h,list);
  }
  function svg(name,attrs) {
    const n=document.createElementNS("http://www.w3.org/2000/svg",name);
    for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));
    return n;
  }
  function timeline(shift,fact) {
    const view=svg("svg",{viewBox:axisStart+" 0 "+(1440-axisStart)+" 60",preserveAspectRatio:"none",class:"v7-timeline","aria-hidden":"true"});
    for(let i=0;i<5;i++){const x=axisStart+(1440-axisStart)*i/4;view.append(svg("line",{x1:x,x2:x,y1:6,y2:54,class:"v7-grid"}));}
    if(!single)view.append(svg("line",{x1:axisStart,x2:1440,y1:30,y2:30,class:"v7-track"}));
    if(shift)view.append(svg("line",{x1:shift.start,x2:shift.end,y1:single?30:22,y2:single?30:22,class:"v7-plan"}));
    if(fact) {
      const a=fact.arrived_minute,b=fact.closed_minute;
      if(Number.isSafeInteger(b))view.append(svg("line",{x1:a,x2:b,y1:43,y2:43,class:"v7-fact"}));
      view.append(svg("line",{x1:a,x2:a,y1:35,y2:53,class:"v7-mark"}));
      if(Number.isSafeInteger(b))view.append(svg("line",{x1:b,x2:b,y1:35,y2:53,class:"v7-end"}));
    }
    return view;
  }
  function shiftRow(shift,fact,extra) {
    const row=weekNode("div","","v7-shift");
    const head=weekNode("div","","v7-row-head");
    head.append(weekNode("strong",shift?.employee||fact?.name||"Сотрудник"),
      single ? weekNode("b",shift?fmt(shift.start)+"–"+fmt(shift.end):"") : weekNode("small",fact?"Подтверждено":extra?"Вне расписания":factAvailable?"Не подтверждено":"Нет данных",fact?"v7-confirmed":"v7-neutral"));
    const role=weekNode("div","","v7-row-head");
    role.append(weekNode("small",shift?.position||fact?.position||""),weekNode("b",shift&&!single?fmt(shift.start)+"–"+fmt(shift.end):""));
    const actual=weekNode("div","","v7-row-head");
    actual.append(weekNode("small","Приход "+fmt(fact?.arrived_minute)),weekNode("small","Уход "+fmt(fact?.closed_minute)));
    row.append(head,role,timeline(shift,fact));if(!single)row.append(actual);
    if(fact&&Number.isSafeInteger(fact.closed_minute))row.append(weekNode("small","Способ закрытия явки не подтверждён"));
    return row;
  }
  function detail(data) {
    if(data.restaurant_key!==restaurant||!data.summary||!(data.shifts===null||Array.isArray(data.shifts)))throw new Error();
    const s=data.summary;
    pointButton.textContent=s.name+(single?" · Мой ресторан":"  ▾");
    const card=weekNode("div","","v7-card v7-summary");
    const heading=weekNode("div","","v7-row-head");
    const actual=actualCount(s);
    heading.append(weekNode("strong",count(s.planned_count)+" в плане"),
      weekNode("strong",actual===null?count(s.confirmed_count)+" с явкой":actual+" с подтверждённой явкой"));
    card.append(heading);
    const bar=progress(s);if(bar)card.append(bar);
    card.append(weekNode("small",status(s)));
    if(s.observed_at)card.append(weekNode("small","Снимок "+new Intl.DateTimeFormat("ru-RU",{timeZone:"Europe/Moscow",hour:"2-digit",minute:"2-digit"}).format(new Date(s.observed_at))));
    const shiftHead=weekNode("div","","v7-list-head");shiftHead.append(weekNode("b","Смены"),weekNode("small",single?count(s.planned_count)+" сотрудников":"План · Факт"));
    const list=weekNode("div","","v7-card");
    const events=Array.isArray(data.attendance?.events)?data.attendance.events:[];
    factAvailable=s.attendance_state==="ready"||s.attendance_state==="empty";
    axisStart=(data.shifts||[]).some(x=>x.start<480)||events.some(x=>x.arrived_minute<480)?0:480;
    const scale=weekNode("div","","v7-row-head v7-scale");scale.append(...(axisStart?["08","12","16","20","24"]:["00","06","12","18","24"]).map(x=>weekNode("small",x)));list.append(scale);
    const byShift=new Map();
    for(const e of events)if(e.kind==="planned"&&e.shift_indexes?.length===1)byShift.set(e.shift_indexes[0],e);
    for(const [i,shift] of (data.shifts||[]).entries())list.append(shiftRow(shift,byShift.get(i)));
    if(!data.shifts?.length)list.append(weekNode("p",data.shifts===null?"Расписание не опубликовано":"Нет смен"));
    const detached=events.filter(e=>e.kind==="actual_only"||e.kind==="split_day");
    const outside=events.filter(e=>e.kind==="outside");
    area.replaceChildren(...(single?[]:[card]),shiftHead,list);
    if(single){area.append(weekNode("p","Только опубликованные смены"));return;}
    if(detached.length){const d=weekNode("details","","v7-card");
      const noPlan=data.shifts===null;d.open=noPlan;
      d.append(weekNode("summary",noPlan?"Подтверждённые явки без расписания":"Явки без привязки к смене"));
      for(const e of detached){const linked=e.kind==="split_day"?data.shifts?.[e.shift_indexes?.[0]]:null;d.append(shiftRow(null,linked?{...e,name:linked.employee,position:"Раздельные смены"}:e));}
      area.append(d);
    }
    if(outside.length){const d=weekNode("details","","v7-card");d.append(weekNode("summary","Вне расписания · "+outside.length));for(const e of outside)d.append(shiftRow(null,e,true));area.append(d);}
  }
  async function fetchView() {
    clearTimeout(expiryTimer);
    const my=++serial, live=()=>dialog===weekDialog&&!document.hidden&&my===serial;
    updateDate();pointButton.textContent=restaurant?"Ресторан":"Все рестораны";
    diagnosticArea.replaceChildren();
    area.replaceChildren(weekNode("p","Загружаем расписание…"));
    try {
      const response=await request(teamV7Api,{date:day,...(restaurant&&!single?{restaurant}:{}),...(!explicit||single?{plan_only:true}:{})});
      if(!live())return;
      if(response.status===401){returnFromRoster();showLogin();return;}
      if(response.status===403){area.replaceChildren(weekNode("p","Доступ изменился"));return;}
      if(!response.ok)throw new Error();
      const data=await response.json();if(!live()||data.date!==day)return;
      today=data.today;updateDate();
      if(data.scope==="own"&&single){restaurant=data.restaurant_key;detail(data);}else if(restaurant)detail(data);else territory(data);
      // V7 only exposes this action when this response carries the locked
      // server-side superadmin grant. No automatic report request.
      if(!single&&data.attendance_cache_coverage_allowed===true) {
        const diagnostic=rosterDiagnostic(data);
        if(diagnostic){diagnostic.classList.add("v7-card");diagnosticArea.append(diagnostic);}
      }
      const times=(data.restaurants||[data.summary]).map(p=>Date.parse(p?.observed_at)).filter(Number.isFinite);
      if(times.length){const expires=Math.min(...times)+300000-Date.now();expiryTimer=setTimeout(()=>{if(live()){
        area.replaceChildren(weekNode("p","Снимок явок устарел"),weekButton("Обновить расписание",fetchView));
      }},Math.max(0,expires));}
    }catch{if(live())area.replaceChildren(weekNode("p","Данные временно недоступны"),weekButton("Повторить",fetchView));}
  }
  document.body.append(dialog);
  dialog.showModal();void fetchView();
}

function showTeamSchedule(resume, compactEnabled=false) {
  clearWeek();
  const dialog = weekDialog = document.createElement("dialog");
  dialog.className = "personal-week team-roster";
  dialog.setAttribute("aria-labelledby", "team-roster-title");
  dialog.addEventListener("cancel", e => { e.preventDefault(); returnFromRoster(); });
  const top = weekNode("header", "");
  const back = weekButton("На портал", returnFromRoster);
  back.autofocus = true;
  const title = weekNode("h2", "");
  // Reuse the portal’s own vector, not a font approximation or a second image request.
  const logo = document.querySelector("#entry .entry-emblem")?.cloneNode(true);
  if (logo) { logo.setAttribute("class","roster-brand-emblem"); logo.setAttribute("aria-hidden","true"); title.append(logo); }
  title.append(weekNode("b","Wokker"), " Расписание");
  title.id = "team-roster-title";
  top.append(title, back);
  const field = weekNode("div", "", "team-roster-point");
  const label = weekNode("label", "Ресторан");
  const selector = weekNode("select", "");
  selector.id = "team-roster-restaurant";
  label.htmlFor = selector.id;
  field.append(label, selector);
  field.hidden = true;
  const switcher = weekNode("div", "", "team-roster-week");
  const range = weekNode("p", "", "team-roster-range");
  range.setAttribute("aria-live", "polite");
  const year = weekNode("small", "", "roster-ledger-year");
  const previous = weekButton("‹", () => { if (selectedWeek !== "previous" && (selectedWeek === "next" || (historyRestaurant === selector.value && deniedPreviousRestaurant !== selector.value)))
    void display(selectedWeek === "next" ? "current" : "previous"); });
  previous.setAttribute("aria-label", "Предыдущая неделя");
  const next = weekButton("›", () => { if (selectedWeek !== "next") void display(selectedWeek === "previous" ? "current" : "next"); });
  next.setAttribute("aria-label", "Следующая неделя");
  switcher.append(range, year, previous, next);
  switcher.hidden = true;
  const strip = weekNode("div", "", "team-roster-strip");
  strip.setAttribute("role", "group");
  strip.setAttribute("aria-label", "Дни недели");
  strip.hidden = true;
  const area = weekNode("section", "");
  area.setAttribute("aria-live", "polite");
  let generation = 0, selectedWeek = "current", selectedDay = null;
  let roster = null, attendanceTimer = null, deniedPreviousRestaurant = null, historyRestaurant = null;
  dialog.addEventListener("close", () => clearTimeout(attendanceTimer), {once:true});
  let attendanceSelection = 0, explicitAttendanceDate = null;
  const completedCurrentFact = new WeakSet();
  let resumeSelection = resume;
  describeWeek = () => resumeSelection || {kind:"team", restaurant:selector.value,
    week:selectedWeek, index:selectedDay, historical:explicitAttendanceDate,
    wasToday:roster?.days[selectedDay]?.date === roster?.today && !!roster,
    viewDate:roster?.today};
  function paintDay(currentRoster, day, attendance, now, live) {
    clearTimeout(attendanceTimer);
    const mappingContext={key:selector.value,live,denied:status=>{
      roster=null; ++generation; ++attendanceSelection; clearTimeout(attendanceTimer); denied(status);
    }};
    teamScheduleDay(currentRoster, day, area, attendance, mappingContext);
    if (attendance?.expires) {
      attendanceTimer = setTimeout(() => {
        if (live()) teamScheduleDay(currentRoster, withoutRosterDiagnostic(day), area, {state: "unavailable"}, mappingContext);
      }, attendance.expires - now);
    }
  }
  function showFact(selectedRoster, day, index, key, week, live, attendance, historical, retries = 0) {
    if (attendance?.state === "waiting" && retries >= 2) attendance = {state: "unavailable"};
    paintDay(selectedRoster, day, attendance, Date.now(), live);
    if (attendance?.state === "waiting" || (attendance?.state === "stale" && attendance.seconds && retries < 2 &&
        Date.now() + attendance.seconds*1000 < attendance.expires)) {
      clearTimeout(attendanceTimer);
      attendanceTimer = setTimeout(() => {
        if (live()) void loadFact(selectedRoster, day, index, key, week, live, historical, retries + 1, historical ? "normal" : "refresh");
      }, attendance.seconds * 1000);
    }
  }
  async function loadFact(selectedRoster, selected, index, key, week, live, historical, retries = 0, phase = historical ? "normal" : "cache") {
    try {
      const query = {restaurant: key, week};
      if (historical) query.attendance_date = selected.date;
      else if (phase === "cache") query.snapshot_day_only = true;
      else if (phase === "refresh" && selectedRoster.refreshTodayOnly===true) {
        query.refresh_today_only=true;query.work_date=selected.date;
      } else if (phase === "refresh") query.refresh_snapshot = true;
      const response = await request(teamScheduleApi, query);
      if (!live()) return;
      if ([401, 403, 404].includes(response.status)) {
        roster = null;
        ++attendanceSelection;
        clearTimeout(attendanceTimer);
        denied(response.status);
        return;
      }
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (!live()) return;
      const oneDay=phase==="cache" || query.refresh_today_only===true;
      const day = oneDay ? result.day : result.days?.[index];
      if (result.today !== selectedRoster.today || result.restaurant !== selectedRoster.restaurant ||
          (oneDay && result.restaurant_key !== key) || day?.date !== selected.date ||
          (day.shifts !== null && !Array.isArray(day.shifts))) throw new Error();
      const attendance = rosterAttendance(result, day, key, Date.now(), historical);
      if (phase === "cache" && result.attendance_refresh_available === true &&
          (!attendance || attendance.state === "unavailable" || attendance.state === "stale")) {
        selectedRoster.days[index] = day;
        selectedRoster.refreshTodayOnly=result.attendance_refresh_day_available===true;
        paintDay(selectedRoster, day, attendance?.state === "stale" ? {...attendance,refreshing:true} : {state:"loading"}, Date.now(), live);
        void loadFact(selectedRoster, day, index, key, week, live, false, 0, "refresh");
        return;
      }
      if (!historical) {
        completedCurrentFact.add(selectedRoster);
        selectedRoster.days[index] = day;
      }
      if (!attendance) {
        if (!historical && result.history_available !== true) {
          historyRestaurant = null;
          previous.hidden = true;
          previous.setAttribute("aria-disabled", "true");
          selectedRoster.history_available = false;
        }
        paintDay(selectedRoster, day, null, Date.now(), live);
        return;
      }
      showFact(selectedRoster, day, index, key, week, live, attendance, historical, retries);
    } catch {
      if (live()) {
        // A technical failure is not an auth response. Retain only the plan
        // authorized for this exact still-live view; discard all cached facts.
        const {attendance, ...plan} = withoutRosterDiagnostic(selected);
        selectedRoster.days[index] = plan;
        if (!historical) completedCurrentFact.delete(selectedRoster);
        paintDay(selectedRoster, plan, {state: "unavailable"}, Date.now(), live);
      }
    }
  }
  function selectDay(index, focus = false, explicit = false) {
    if (!roster || index < 0 || index >= roster.days.length) return;
    selectedDay = index;
    [...strip.children].forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
    const day = roster.days[index], key = selector.value, now = Date.now();
    const selectedRoster = roster, week = selectedWeek, selection = ++attendanceSelection;
    const live = () => dialog === weekDialog && !document.hidden && roster === selectedRoster &&
      selectedWeek === week && selector.value === key && selectedDay === index && selection === attendanceSelection;
    // Clear the previous history selection before compact today can return early.
    if (explicit) explicitAttendanceDate = null;
    if (day.unloaded) {
      // Only calendar labels exist for these days. Never turn "not read" into
      // "unpublished", an empty shift, or an attendance read for an adjacent day.
      void display(week,day.date);
      return;
    }
    const initialFact = rosterAttendance(selectedRoster, day, key, now);
    if (selectedRoster.cacheUnavailable && !explicit && day.date===selectedRoster.today) {
      paintDay(selectedRoster,day,selectedRoster.attendance_available ? {state:"unavailable"} : null,now,live);
      return;
    }
    if (selectedRoster.compactToday && !explicit && day.date===selectedRoster.today) {
      const needsRefresh = selectedRoster.attendance_available &&
        (!initialFact || initialFact.state==="unavailable" || initialFact.state==="stale");
      if (needsRefresh) {
        paintDay(selectedRoster,day,initialFact?.state==="stale" ? {...initialFact,refreshing:true} : {state:"loading"},now,live);
        void loadFact(selectedRoster,day,index,key,week,live,false,0,"refresh");
      } else {
        completedCurrentFact.add(selectedRoster);
        showFact(selectedRoster,day,index,key,week,live,initialFact,false);
      }
      return;
    }
    if (compactEnabled && explicit && day.date===selectedRoster.today && selectedRoster.attendance_available) {
      paintDay(selectedRoster,day,{state:"loading"},now,live);
      void loadFact(selectedRoster,day,index,key,week,live,false);
      return;
    }
    // Re-entering a day never replays retained positives without a new private read.
    showFact(selectedRoster, day, index, key, week, live, initialFact?.state === "stale" ? {state:"loading"} : initialFact, false);
    if (focus) strip.children[index].focus();
    if (explicit && historyRestaurant === key && week !== "next" && /^\d{4}-\d{2}-\d{2}$/.test(day.date) &&
        /^\d{4}-\d{2}-\d{2}$/.test(roster.today) && day.date < roster.today && rosterDayFromIso(roster.today) - rosterDayFromIso(day.date) <= 7 * 86400000 &&
        (day.shifts === null || Array.isArray(day.shifts))) {
      explicitAttendanceDate = day.date;
      paintDay(selectedRoster, day, {state: "loading"}, now, live);
      void loadFact(selectedRoster, day, index, key, week, live, true);
    } else if (week === "current" && day.date === selectedRoster.today &&
        selectedRoster.attendance_available === true && (!day.attendance && !completedCurrentFact.has(selectedRoster) ||
          rosterAttendance(selectedRoster, day, key, now)?.state === "stale")) {
      paintDay(selectedRoster, day, {state: "loading"}, now, live);
      void loadFact(selectedRoster, day, index, key, week, live, false);
    }
  }
  strip.addEventListener("keydown", event => {
    const index = [...strip.children].indexOf(event.target);
    if (index < 0) return;
    const target = {ArrowLeft: Math.max(0, index - 1), ArrowRight: Math.min(6, index + 1), Home: 0, End: 6}[event.key];
    if (target === undefined) return;
    event.preventDefault();
    selectDay(target, true, true);
  });
  function renderWeek(data, carryDate = null) {
    if (!Array.isArray(data.days) || data.days.length !== 7) throw new Error();
    const first = data.days[0].date, last = data.days[6].date;
    range.textContent = first.slice(0, 7) === last.slice(0, 7)
      ? Number(first.slice(-2)) + "–" + shortDate.format(rosterDayFromIso(last))
      : shortDate.format(rosterDayFromIso(first)) + " – " + shortDate.format(rosterDayFromIso(last));
    year.textContent = first.slice(0,4) === last.slice(0,4) ? first.slice(0,4) : first.slice(0,4) + " / " + last.slice(0,4);
    const days = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
    strip.replaceChildren(...data.days.map((day, index) => {
      const button = weekButton("", () => selectDay(index, false, true));
      button.setAttribute("aria-label", rosterDayDate.format(rosterDayFromIso(day.date)));
      if (day.date === data.today) button.setAttribute("aria-current", "date");
      button.append(weekNode("small", days[index]), weekNode("b", String(Number(day.date.slice(-2)))));
      return button;
    }));
    roster = data;
    if (selectedWeek === "current" || selectedWeek === "previous")
      historyRestaurant = data.history_available === true ? selector.value : null;
    previous.hidden = selectedWeek === "current" &&
      (historyRestaurant !== selector.value || deniedPreviousRestaurant === selector.value);
    previous.setAttribute("aria-disabled", String(selectedWeek === "previous" || previous.hidden));
    const today = selectedWeek === "current" ? data.days.findIndex(day => day.date === data.today) : -1;
    const carry = carryDate === null ? -1 : data.days.findIndex(day => day.date === carryDate);
    selectDay(carry >= 0 ? carry : selectedDay ?? Math.max(0, today), false, carry >= 0);
    strip.hidden = false;
  }
  function denied(statusCode) {
    if (statusCode === 401) { ++revision; showLogin("Войди снова."); return true; }
    if ([403, 404].includes(statusCode)) {
      if (rosterOnlyRevision === revision) { returnFromRoster(); return true; }
      field.hidden = switcher.hidden = strip.hidden = true;
      area.replaceChildren(weekNode("p", "Расписание команды недоступно."));
      return true;
    }
    return false;
  }
  async function display(which, carryDate = null, cacheUnavailable=false) {
    const priorRoster = roster, priorWeek = selectedWeek, priorDay = selectedDay;
    if (selectedWeek !== which) {
      selectedDay = null;
      explicitAttendanceDate = null;
      carryDate = null;
    }
    selectedWeek = which;
    roster = null;
    clearTimeout(attendanceTimer);
    const id = ++generation;
    const live = () => dialog === weekDialog && id === generation && !document.hidden;
    previous.setAttribute("aria-disabled", String(which === "previous" ||
      (which === "current" && deniedPreviousRestaurant === selector.value)));
    next.setAttribute("aria-disabled", String(which === "next"));
    year.textContent = "";
    range.textContent = {previous:"Предыдущая неделя", current:"Эта неделя", next:"Следующая неделя"}[which];
    strip.hidden = true;
    area.replaceChildren(weekNode("p", "Загружаем смены…"));
    try {
      const query = {restaurant: selector.value, week: which};
      // Paint authorized published shifts before making any provider request.
      // The selected day starts attendance separately, including carried history.
      if (which === "current") query.plan_only = true;
      const response = await request(teamScheduleApi, query);
      if (!live()) return;
      if (which === "previous" && response.status === 403) {
        deniedPreviousRestaurant = selector.value;
        selectedWeek = "current";
        previous.setAttribute("aria-disabled", "true");
        next.setAttribute("aria-disabled", "false");
        if (priorWeek === "current" && priorRoster) {
          selectedDay = priorDay;
          renderWeek(priorRoster);
        } else void display("current");
        return;
      }
      if (denied(response.status)) return;
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (live()) { if(cacheUnavailable===true) data.cacheUnavailable=true; renderWeek(data, carryDate); }
    } catch {
      if (live()) area.replaceChildren(weekNode("p", "Не удалось загрузить смены."),
                                       weekButton("Повторить", () => display(which)));
    }
  }
  async function compactToday(entry,saved=null) {
    const key=entry ? saved?.restaurant : selector.value;
    const id=++generation;
    ++attendanceSelection;
    roster=null; selectedWeek="current"; selectedDay=null; explicitAttendanceDate=null;
    clearTimeout(attendanceTimer);
    strip.hidden=true;
    range.textContent="Эта неделя"; year.textContent="";
    area.replaceChildren(weekNode("p","Загружаем смены…"));
    const live=()=>dialog===weekDialog && !document.hidden && id===generation &&
      (entry || selector.value===key);
    try {
      const params=entry ? {open_today:true,...(key?{restaurant:key}:{})} :
        {restaurant:key,week:"current",snapshot_day_only:true};
      const response=await request(teamScheduleApi,params);
      if (!live() || denied(response.status)) return;
      if (!response.ok) throw new Error();
      const data=await response.json();
      if (!live()) return;
      if (entry && data.entry_fallback===true) { void fillRestaurants();return; }
      if (entry) {
        const points=data.restaurants;
        if (!Array.isArray(points) || points.length>100) throw new Error();
        if (!points.length) {
          field.hidden=switcher.hidden=true;
          area.replaceChildren(weekNode("p","Нет доступных ресторанов."));return;
        }
        const chosen=points.find(p=>p.key===key) || points[0];
        if (data.restaurant_key!==chosen.key || data.restaurant!==chosen.name) throw new Error();
        selector.replaceChildren(...points.map(p=>{
          const option=weekNode("option",p.name);option.value=p.key;return option;
        }));
        selector.value=chosen.key;
      }
      if (data.restaurant_key!==selector.value ||
          !/^\d{4}-\d{2}-\d{2}$/.test(data.today) || data.day?.date!==data.today ||
          (data.day.shifts!==null && !Array.isArray(data.day.shifts))) throw new Error();
      const d=rosterDayFromIso(data.today), dayIndex=(d.getUTCDay()+6)%7;
      if (!Number.isFinite(d.getTime()) || d.toISOString().slice(0,10)!==data.today) throw new Error();
      field.hidden=switcher.hidden=false;
      resumeSelection=null;
      const days=Array.from({length:7},(_,i)=>i===dayIndex ? data.day :
        {date:new Date(d.getTime()+(i-dayIndex)*86400000).toISOString().slice(0,10),unloaded:true});
      renderWeek({restaurant:data.restaurant,today:data.today,days,compactToday:true,
        history_available:data.history_available===true,attendance_available:data.attendance_refresh_available===true,
        refreshTodayOnly:data.attendance_refresh_day_available===true});
    } catch {
      // Temporary snapshot/schema/old-server failure: one existing authorized
      // plan-first flow, never a loop and never data from the previous selection.
      if (live()) {
        if (entry) void fillRestaurants(true); else void display("current",null,true);
      }
    }
  }
  async function fillRestaurants(cacheUnavailable=false) {
    const id = ++generation;
    const live = () => dialog === weekDialog && id === generation && !document.hidden;
    area.replaceChildren(weekNode("p", "Загружаем рестораны…"));
    try {
      const response = await request(teamScheduleApi, {});
      if (!live() || denied(response.status)) return;
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (!live()) return;
      const restaurants = data.restaurants;
      if (!Array.isArray(restaurants)) throw new Error();
      if (!restaurants.length) {
        area.replaceChildren(weekNode("p", "Нет доступных ресторанов."));
        return;
      }
      selector.replaceChildren(...restaurants.map(point => {
        const option = weekNode("option", point.name);
        option.value = point.key;
        return option;
      }));
      field.hidden = switcher.hidden = false;
      const saved = resumeSelection;
      resumeSelection = null;
      if (saved && restaurants.some(point => point.key === saved.restaurant)) {
        selector.value = saved.restaurant;
        selectedWeek = saved.week;
        selectedDay = saved.index;
        explicitAttendanceDate = saved.historical;
        void display(selectedWeek, explicitAttendanceDate, cacheUnavailable);
      } else void display(selectedWeek,null,cacheUnavailable);
    } catch {
      if (live()) area.replaceChildren(weekNode("p", "Не удалось загрузить рестораны."),
                                       weekButton("Повторить", fillRestaurants));
    }
  }
  selector.addEventListener("change", () => {
    if (compactEnabled && selectedWeek==="current" && !explicitAttendanceDate &&
        (selectedDay===null || roster?.days[selectedDay]?.date===roster?.today))
      void compactToday(false);
    else void display(selectedWeek,explicitAttendanceDate);
  });
  dialog.append(top, switcher, strip, field, area);
  document.body.append(dialog);
  dialog.showModal();
  if (compactEnabled && (!resume || (resume.week==="current" && !resume.historical && resume.wasToday &&
        resume.viewDate===moscow.format(new Date()))))
    void compactToday(true,resume);
  else void fillRestaurants();
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) parkWeek();
  else resumeWeek();
});
function mountIosNewsPush(grant, parent, live, schedule = false) {
  if (!grant || !window.isSecureContext || !/\biPhone\b/i.test(navigator.userAgent) ||
      !(navigator.standalone || matchMedia("(display-mode: standalone)").matches) ||
      !("PushManager" in window) || !("Notification" in window) || !navigator.serviceWorker ||
      !/^[A-Za-z0-9_-]{87}$/.test(grant.public_key || "")) return;
  let key;
  try {
    key = Uint8Array.from(atob(grant.public_key.replace(/-/g,"+").replace(/_/g,"/") + "="), c => c.charCodeAt(0));
    if (key.length !== 65 || key[0] !== 4) return;
  } catch { return; }
  const panel = weekNode("section", "", "ios-news-settings");
  const notice = weekNode("p", "Подготовка уведомлений…");
  notice.setAttribute("role", "status");
  const endpoint = schedule ? "/api/portal/mobile/ios-schedule/subscription" : "/api/portal/mobile/ios-news/subscription";
  const active = () => live() && panel.isConnected;
  let busy = false, registration, workerNotice = true, workerSettled = false;
  function setBusy(value) {
    busy = value;
    enable.disabled = value || !registration;
    disable.disabled = value;
  }
  async function save(body, success) {
    try {
      if (!active()) return;
      const response = await request(endpoint, body);
      if (active()) notice.textContent = response.status === 204 ? success :
        (response.status === 401 ? "Войди снова, чтобы изменить уведомления." :
          response.status === 409 ? "Не удалось подключить этот iPhone к аккаунту. Выйди из предыдущего аккаунта и повтори." :
          "Не удалось сохранить настройку. Попробуй ещё раз.");
    } catch { if (active()) notice.textContent = "Не удалось сохранить настройку. Проверь подключение."; }
    finally { if (active()) setBusy(false); }
  }
  const enable = weekButton(schedule ? "Включить уведомления о моих сменах" : "Включить уведомления о новостях", () => {
    if (!active() || busy || !registration) return;
    if (Notification.permission === "denied") {
      notice.textContent = "Уведомления запрещены. Разреши их в настройках iPhone.";
      return;
    }
    setBusy(true);
    let pending;
    try {
      pending = registration.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: key});
    } catch (error) { pending = Promise.reject(error); }
    void Promise.resolve(pending).then(subscription => {
      if (!active()) return;
      const {endpoint, keys} = subscription.toJSON();
      return save({action: "subscribe", consent: true, subscription: {endpoint, keys},
        ...(schedule && grant.point_capability === "personal_schedule_point_v7" ? {capability:grant.point_capability}: {})},
        schedule ? "Подписка на свои смены сохранена." : "Подписка на новости сохранена.");
    }).catch(() => {
      if (!active()) return;
      notice.textContent = Notification.permission === "granted" ?
        "Не удалось включить уведомления. Попробуй ещё раз." : "Без разрешения iPhone уведомления не включены.";
      setBusy(false);
    });
  });
  const disable = weekButton(schedule ? "Выключить уведомления о моих сменах" : "Выключить уведомления о новостях", () => {
    if (!active() || busy) return;
    workerNotice = false;
    setBusy(true);
    void save({action: "unsubscribe"}, schedule ? "Подписка на свои смены удалена." : "Подписка на новости удалена.");
  });
  panel.append(enable, disable, notice);
  setBusy(false);
  parent.append(panel);
  function finishWorker(reg) {
    if (workerSettled) return;
    workerSettled = true;
    clearTimeout(workerTimer);
    if (!active()) return;
    try {
      if (reg && new URL(reg.scope).href === new URL("/", location.href).href &&
          typeof reg.pushManager?.subscribe === "function") registration = reg;
    } catch { /* Invalid worker registration is not ready. */ }
    if (workerNotice) notice.textContent = registration ? "" :
      "Не удалось подготовить уведомления. Открой приложение заново и попробуй ещё раз.";
    if (!busy) setBusy(false);
  }
  const workerTimer = setTimeout(() => {
    if (!workerSettled && active() && workerNotice) notice.textContent =
      "Уведомления пока не готовы. Если ожидание продолжается, открой приложение заново.";
  }, 5000);
  void navigator.serviceWorker.ready.then(finishWorker).catch(() => finishWorker(null));
}

function clearWorkspace() {
  rosterOnlyRevision = null;
  clearWeek();
  node("ios-news-push").replaceChildren();
  clearTimeout(rollover);
  waiting.length=0;
  for(const abort of previewReads)abort.abort();
  workspace.hidden = true;
  for (const id of ["sections", "news-preview", "dock"]) node(id).replaceChildren();
  node("news").hidden = true;
}
function showLogin(message = "") {
  pendingWeek = null; restoringWeek = false;
  clearWorkspace();
  node("password").value = "";
  entry.hidden = false;
  status.textContent = message;
}
function targetFor(key, user, grants) {
  const [, path, mobile] = byKey[key];
  if (key === "control") {
    if (user.control_mobile === "/mobile/control") return "/mobile/control";
    return user.control_mobile === mobile ? mobile : null;
  }
  if (key !== "sales" && key !== "orders" && key !== "medbooks") return null;
  return grants[key] === path ? mobile || path : null;
}
function updateEmpty() {
  node("empty").hidden = Boolean(node("sections").childElementCount);
}
async function loadStaffCards(current, showTeam) {
  try {
    const response = await request("/api/portal/employee/workdesk", {});
    if (!response.ok || current !== revision) return;
    const staff = await response.json();
    if (current !== revision || staff.profile !== true) return;
    if (showTeam && staff.can_see_team === true) {
      const cards = node("sections");
      const team=link("team", byKey.team[1], "tile");
      cards.insertBefore(team,cards.querySelector('[data-module="time"],[data-module="academy"]'));
      tileCaption(team,"Сотрудники");
      readPreview(current,team,"/api/portal/employee/mobile/team",{preview:true},data=>crew(team,data));
      updateEmpty();
    }
    const responseNews = await request("/api/portal/employee/mobile/news", {preview:true});
    const result = responseNews.ok ? await responseNews.json() : null;
    if (current !== revision) return;
    const news = Array.isArray(result?.items) ? result.items[0] : null;
    if (typeof news?.title !== "string" || !news.title.trim()) return;
    const teaser = preview("news", "news-link", news.title.trim());
    const title = teaser.querySelector("b"), copy = document.createElement("div");
    copy.append(title);
    if (typeof news.created_at === "string") {
      const date = new Date(news.created_at);
      if (Number.isFinite(date.getTime())) {
        const caption = document.createElement("small");
        caption.textContent = shortDate.format(date);
        copy.append(caption);
      }
    }
    teaser.append(copy);
    node("news-preview").replaceChildren(teaser);
    node("news").hidden = false;
  } catch {
    // The existing authorized modules remain usable when preview data is unavailable.
  }
}
function draw(user, current) {
  const grants = user.connected_modules || {}, staff = grants.staff === "/employer";
  clearWorkspace();
  if (user.workdesk_role === "secret_guest") {
    node("sections").append(link("control", "/api/control/guest/workspace", "tile"));
    node("dock").append(
      link("home", "/", "", "Главная"),
      link("restaurants", "/api/control/guest/directory", "", "Рестораны"),
      link("profile", "/api/control/guest/profile", "", "Профиль")
    );
    const home = node("dock").querySelector('[data-module="home"]');
    home.classList.add("sel");
    home.setAttribute("aria-current", "page");
    updateEmpty();
    entry.hidden = true;
    status.textContent = "";
    workspace.hidden = false;
    return;
  }
  const held = new Set(Array.isArray(user.held_modules) ? user.held_modules : []);
  const closed = new Set(displayOrder.filter(key => held.has(key) && !grants[key]));
  if (held.has("staff") && !staff) {
    closed.add("standards");
    if (teamRoles.has(user.workdesk_role)) closed.add("team");
  }
  if (staff && user.workdesk_role !== "secret_guest") {
    closed.add("standards");
    for (const key of ["schedule", "time", "academy"]) {
      if (grants[key] === byKey[key][1]) closed.add(key);
    }
    const position = String(user.position || "").trim().toLowerCase().replace(/\s+/g," ");
    if (user.kitchen_schedule_preview === true ||
        position === "повар холодного цеха" || position === "повар горячего цеха") closed.add("schedule");
    if (user.workdesk_role === "manager") {
      closed.add("sales");
      closed.add("time");
    }
  }
  for (const key of displayOrder) {
    const target = targetFor(key, user, grants);
    if (key === "schedule" && staff && (grants.team_schedule === teamScheduleApi || grants.team_schedule_v7 === teamV7Api)) {
      const button = weekButton("", () => grants.team_schedule_v7 === teamV7Api ? showTeamV7(null,grants.team_schedule_v7_single_restaurant===true) : showTeamSchedule(null,grants.team_schedule_today===true));
      button.className = "tile week-open";
      button.dataset.module = "team-schedule";
      const glyph = weekNode("span", "", "glyph");
      glyph.append(icon("team_schedule"));
      button.append(glyph, weekNode("b", "Расписание команды"));
      tileCaption(button, "Смены ресторанов", "Расписание команды");
      node("sections").append(button);
      closed.delete(key);
    }
    if (key === "schedule" && grants.personal_week === weekApi) {
      const button = weekButton("", () => showWeek());
      button.className = "tile week-open";
      button.dataset.module = "schedule";
      const glyph = weekNode("span", "", "glyph");
      glyph.append(icon("schedule"));
      button.append(glyph, weekNode("b", "Моё расписание"));
      node("sections").append(button);
    } else if (closed.has(key)) node("sections").append(preview(key));
    else if (target) {
      const card = link(key, target, "tile");
      if (key === "medbooks") tileCaption(card, "Документы сотрудников");
      node("sections").append(card);
    }
  }
  const firstPreview = node("sections").querySelector("button.unavailable");
  if (firstPreview) {
    const soon = document.createElement("h3");
    soon.className = "soon";
    soon.textContent = "Скоро";
    firstPreview.before(soon);
  }
  updateEmpty();
  const dock = node("dock");
  const home = link("home", byKey.home[1], "sel");
  home.querySelector("span").classList.remove("glyph");
  home.setAttribute("aria-current", "page");
  dock.append(home);
  if (staff || user.personal_navigation?.directory === true)
    dock.append(link("restaurants", byKey.restaurants[1], "", "Рестораны"));
  if (staff || user.personal_navigation?.profile === true)
    dock.append(link("profile", byKey.profile[1], "", "Профиль"));
  if (staff) void loadStaffCards(current, teamRoles.has(user.workdesk_role));
  entry.hidden = true;
  status.textContent = "";
  workspace.hidden = false;
  if (staff) {
    mountIosNewsPush(grants.ios_news_push, node("ios-news-push"), () => current === revision);
    if (grants.ios_news_push?.schedule === true && grants.personal_week === weekApi)
      mountIosNewsPush(grants.ios_news_push, node("ios-news-push"), () => current === revision, true);
  }
  liveCards(current,user);
}
async function load(resuming = false, workHandle = null) {
  const current = ++revision;
  try {
    let response = await request("/api/portal/mobile/workspace");
    if (current !== revision) return;
    let guestHeld = false;
    if (response.status === 401) {
      response = await request("/api/control/guest/home");
      guestHeld = response.status === 404;
    }
    if (current !== revision) return;
    if (response.status === 401 || guestHeld) return showLogin();
    if (!response.ok) throw new Error();
    const user = await response.json();
    if (current === revision) {
      let saved = resuming ? pendingWeek : null;
      if (workHandle && user.workdesk_role !== "secret_guest" && user.connected_modules?.staff === "/employer") {
        const checked = await request("/api/portal/mobile/ios-work/open", {handle: workHandle,
          ...(user.connected_modules?.ios_news_push?.point_capability === "personal_schedule_point_v7" ?
            {capability:"personal_schedule_point_v7"}: {})});
        const notice = checked.ok ? await checked.json() : null;
        if (current !== revision || document.hidden) return;
        if (notice?.target === "news") return location.replace("/mobile/news");
        if (notice?.target === "personal_schedule" && ["current","next"].includes(notice.week)) {
          if (notice.capability === "personal_schedule_point_v7") {
            const pointEvent=pointNotice(notice);
            if (pointEvent) saved={kind:"personal",offset:notice.week === "next" ? 1 : 0,
              date:pointEvent.day,pointEvent};
          } else if (notice.capability === undefined) {
            saved = {kind:"personal", offset:notice.week === "next" ? 1 : 0,
                     cancelledDay:notice.cancelled_day};
          }
        }
      }
      pendingWeek = null; restoringWeek = false;
      // Revalidate workspace AND the roster endpoint. Do not mount or read
      // unrelated Home previews behind a resumed schedule dialog.
      const grants = user.connected_modules;
      const permitted = !!saved && !document.hidden && user.workdesk_role !== "secret_guest";
      const team = permitted && saved.kind === "team" && grants?.staff === "/employer" && grants.team_schedule === teamScheduleApi;
      const v7 = permitted && saved.kind === "team-v7" && grants?.staff === "/employer" && grants.team_schedule_v7 === teamV7Api;
      const personal = permitted && saved.kind === "personal" && grants?.personal_week === weekApi;
      if (team || personal || v7) {
        clearWorkspace();
        entry.hidden = true;
        status.textContent = "";
        rosterOnlyRevision = current;
        if (v7) showTeamV7(saved,grants.team_schedule_v7_single_restaurant===true);
        else if (team) showTeamSchedule(saved,grants.team_schedule_today===true);
        else showWeek(saved);
      } else draw(user, current);
    }
  } catch {
    if (current === revision) showLogin("Портал временно недоступен. Проверьте подключение.");
  }
}
node("login").addEventListener("submit", async event => {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button");
  if (button.disabled) return;
  button.disabled = true;
  status.textContent = "Входим…";
  try {
    const response = await request("/api/portal/mobile/login", {
      login: node("username").value.trim(), password: node("password").value,
    });
    if (response.ok) {
      node("username").value = "";
      await load();
    } else if (response.status === 409 && (await response.json()).error === "first_login_required") {
      location.assign("/first-login?mobile=1");
    } else {
      status.textContent = ({400: "Проверьте логин и пароль.", 401: "Неверный логин или пароль.",
        403: "Этот вход доступен сотрудникам.", 429: "Слишком много попыток. Попробуйте позже."})[response.status]
        || "Вход временно недоступен.";
    }
  } catch {
    status.textContent = "Не удалось связаться с порталом. Попробуйте ещё раз.";
  } finally {
    node("password").value = "";
    button.disabled = false;
  }
});
// A null mobile bootstrap rules out staff, not the path-scoped guest session.
let guestRetry = null;
async function restoreGuest() {
  const current = ++revision;
  guestRetry?.remove();
  guestRetry = null;
  entry.hidden = true;
  status.textContent = "Проверяем вход…";
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), 5000);
  try {
    const response = await fetch("/api/control/guest/home", {
      credentials: "same-origin", cache: "no-store", signal: abort.signal,
    });
    if (current !== revision) return;
    // This is the optional guest route only. Held (404) is not a
    // connection failure and must not hide the existing staff login.
    if (response.status === 401 || response.status === 404) return showLogin();
    if (!response.ok) throw new Error();
    const user = await response.json();
    if (current !== revision) return;
    if (user?.workdesk_role !== "secret_guest") throw new Error();
    draw(user, current);
  } catch {
    if (current !== revision) return;
    status.textContent = "Не удалось проверить вход. Проверьте подключение.";
    guestRetry = document.createElement("button");
    guestRetry.type = "button";
    guestRetry.className = "secondary";
    guestRetry.textContent = "Повторить";
    status.after(guestRetry);
    guestRetry.addEventListener("click", restoreGuest, {once:true});
  } finally {
    clearTimeout(timer);
  }
}
window.addEventListener("pagehide", () => {
  pageParked = true; parkWeek();
  ++revision;
  guestRetry?.remove();
  guestRetry = null;
  clearWorkspace();
});
window.addEventListener("pageshow", event => {
  pageParked = false;
  if (!event.persisted) return;
  if (pendingWeek) resumeWeek();
  else if (!restoringWeek && !weekDialog) void load();
});
function boot(){
  const meta = document.querySelector('meta[name="wokker-mobile-boot"]');
  const raw = meta?.content;
  meta?.remove();
  const work = /^#work-([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/.exec(location.hash);
  if (work) {
    history.replaceState(null, "", "/mobile");
    return void load(false, work[1]);
  }
  if (raw) {
    try {
      const current = JSON.parse(raw);
      if (current === null) { void restoreGuest(); return; }
      if (typeof current?.workdesk_role === "string" && current.connected_modules &&
          typeof current.connected_modules === "object" && !Array.isArray(current.connected_modules)) {
        return draw(current, ++revision);
      }
    } catch {
      // Older/malformed shell: the authenticated reader remains the fallback.
    }
  }
  void load();
}
boot();
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js", {updateViaCache: "none"}).catch(() => {});
}
