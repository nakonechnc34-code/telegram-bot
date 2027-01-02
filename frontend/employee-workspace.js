"use strict";

const id = key => document.getElementById(key);
const config = {
  profile: ["Личный кабинет", ""],
  directory: ["Рестораны", "Адреса, телефоны и часы работы"],
  news: ["Новости Wokker", "Что изменилось и что важно знать на смене"],
  standards: ["Библиотека стандартов", "Инструкции для работы в ресторане"],
};
const icons = {
  pin: '<path d="M19 10c0 3.9-7 10-7 10s-7-6.1-7-10a7 7 0 1 1 14 0Z"/><circle cx="12" cy="10" r="2.3"/>',
  search: '<circle cx="10.5" cy="10.5" r="5.6"/><path d="m15 15 4 4"/>',
  book: '<path d="M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1v15"/>',
};
const $ = (tag, cls, value) => {
  const x = document.createElement(tag);
  if (cls) x.className = cls;
  if (value !== undefined) x.textContent = String(value ?? "");
  return x;
};
const create = (parent, tag, cls, value) => {
  const child = $(tag, cls, value);
  parent.append(child);
  return child;
};
const icon = name => {
  const box = $("span", "doc-icon");
  box.setAttribute("aria-hidden", "true");
  box.innerHTML = '<svg class="glyph" viewBox="0 0 24 24">' + icons[name] + "</svg>";
  return box;
};
const rows = value => Array.isArray(value) ? value.filter(x => x && typeof x === "object") : [];
const text = value => typeof value === "string" || typeof value === "number" ? String(value).trim() : "";
const norm = value => text(value).toLocaleLowerCase("ru").replaceAll("ё", "е");
const rowId = item => text(item.id ?? item.key);
const active = r => !["closed","temporarily_closed","temporary_closed"].includes(norm(r.force_status)) &&
  norm(r.key) !== "office" && norm(r.name) !== "офис";
const declared = new URLSearchParams(location.search);
const requested = declared.get("view") === "restaurants" ? "directory" : declared.get("view");
const first = Object.hasOwn(config, requested) ? requested : "profile";
const detailId = declared.get("id") || "";
const filters = {directory: {q: ""}, standards: {q: "", group: ""}};
const scrollPositions = {};
let data;
let personal;
let profileRequest;
let renderEpoch = 0;
let lastState;
const mobileDate = new Intl.DateTimeFormat("ru-RU", {timeZone:"Europe/Moscow", day:"numeric", month:"long"});

function stamp(value) {
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "" : mobileDate.format(d);
}
async function request(path) {
  const response = await fetch(path, {method:"POST", credentials:"same-origin", cache:"no-store",
    headers:{"Content-Type":"application/json"}, body:"{}"});
  if (response.status === 401 || response.status === 403) throw new Error("session");
  if (!response.ok) throw new Error("unavailable");
  return response.json();
}
function attached(kind, row) {
  if (!/^\d+$/.test(rowId(row))) return "";
  const endpoint = "/api/portal/employee/media/" + kind + "/" + rowId(row);
  return (kind === "standard-file" ? row.file_url : row.image_url) === endpoint ? endpoint : "";
}
function picture(parent, row, kind) {
  const path = attached(kind, row);
  if (!path) return;
  const x = create(parent,"img","detail-img");
  x.alt = "";
  x.loading = "lazy";
  x.src = path;
  x.addEventListener("error", () => x.remove(), {once:true});
}
function action(parent, title, href, primary=false, external=false) {
  const a = create(parent,"a","action"+(primary?" primary":""),title);
  a.href = href;
  if (external) { a.target="_blank"; a.rel="noopener noreferrer"; }
  return a;
}
function listFor(view) {
  if (view === "directory") return rows(data.restaurants).filter(active);
  if (view === "news") return rows(data.news).filter(x=>x.status==="published").sort((a,b)=>
    (Date.parse(b.created_at)||0)-(Date.parse(a.created_at)||0));
  if (view === "standards") return rows(data.standards);
  return [];
}
function stateUrl(s) {
  const q = new URLSearchParams({view:s.view});
  if (s.item) q.set("id",s.item);
  return "/employer?" + q.toString();
}
function enter(view, item) {
  const prior = history.state || {view:first};
  if (!prior.item) scrollPositions[prior.view] = window.scrollY;
  const next = {view, item:rowId(item), depth:(prior.depth||0)+1, from:prior.view,
    focus:rowId(item)};
  history.pushState(next,"",stateUrl(next));
  lastState=next;
  render({moveFocus:true});
}
function search(parent, view, title, hint, refresh) {
  const label=create(parent,"label","search");
  label.append(icon("search"));
  const field=create(label,"input");
  field.type="search";
  field.setAttribute("aria-label",title);
  field.placeholder=hint;
  field.value=filters[view].q;
  field.addEventListener("input",()=>{filters[view].q=field.value;refresh()});
}
function results(container, items, view, {own=false}={}) {
  const list=create(container,"ul",own?"rows mine":"rows");
  if(!items.length){create(list,"li","empty","Ничего не нашли. Попробуйте изменить поиск.");return}
  for(const item of items){
    const row=create(list,"li");
    const button=create(row,"button","row");
    button.type="button";
    button.dataset.record=rowId(item);
    if(view==="standards")button.append(icon("book"));
    const copy=create(button,"span");
    create(copy,"strong",null,text(item.title||item.name)||"Без названия");
    const sub = view==="directory" ? text(item.address) :
      view==="news" ? stamp(item.created_at) : [text(item.number),text(item.group_name)].filter(Boolean).join(" · ");
    if(sub)create(copy,"small",null,sub);
    create(button,"span","chev","›").setAttribute("aria-hidden","true");
    button.addEventListener("click",()=>enter(view,item));
  }
}
function directory(container) {
  const box=$("div");
  function refresh(){
    box.replaceChildren();
    const q=norm(filters.directory.q), all=listFor("directory").filter(r=>norm(text(r.name)+" "+text(r.address)).includes(q));
    const own=all.find(r=>rowId(r)===text(data.profile.restaurant_key));
    if(own){create(box,"h2",null,"Мой ресторан");results(box,[own],"directory",{own:true});}
    const other=all.filter(r=>r!==own);
    if(other.length||!own){
      create(box,"h2",null,q?"Результаты поиска":own?"Остальные рестораны":"Все рестораны");
      if(!other.length&&!q)create(box,"p","empty","Нет доступных ресторанов.");
      else results(box,other,"directory");
    }
  }
  search(container,"directory","Поиск ресторана","Название или адрес",refresh);
  container.append(box);refresh();
}
function news(container) {
  const all=listFor("news");
  if(!all.length){create(container,"p","empty","Пока нет опубликованных новостей.");return;}
  const lead=all.find(x=>x.level==="urgent")||all.find(x=>x.level==="important");
  if(lead){
    const card=create(container,"button","feature");card.type="button";card.dataset.record=rowId(lead);
    const top=create(card,"span","eyebrow");
    create(top,"span","chip-label",lead.level==="urgent"?"Срочно":"Важно");
    create(top,"span",null,stamp(lead.created_at));
    create(card,"strong",null,text(lead.title));
    create(card,"p",null,"Открыть объявление");
    const art=create(card,"span","art");
    art.setAttribute("aria-hidden","true");
    art.innerHTML='<svg viewBox="0 0 80 110" width="100%" height="100%"><rect x="13" y="12" width="56" height="84" rx="12" fill="#fdf1f6" stroke="currentColor" stroke-width="2"/><rect x="28" y="6" width="26" height="14" rx="5" fill="#f5d7e5" stroke="currentColor" stroke-width="2"/><path d="m24 37 4 4 7-9m4 7h17m-32 15 4 4 7-9m4 7h17m-32 15 4 4 7-9m4 7h17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    card.addEventListener("click",()=>enter("news",lead));
  }
  const rest=all.filter(x=>x!==lead);
  if(rest.length){create(container,"h2",null,"Последние новости");results(container,rest,"news");}
}
function standards(container) {
  const all=listFor("standards"), box=$("div"), buttons=$("div","filters");
  buttons.setAttribute("role","group");buttons.setAttribute("aria-label","Категории стандартов");
  const groups=["",...new Set(all.map(x=>text(x.group_name)).filter(Boolean))];
  function label(name){return name||"Все";}
  function refresh(){
    const q=norm(filters.standards.q), group=filters.standards.group;
    const visible=all.filter(x=>(!group||text(x.group_name)===group)&&norm([x.title,x.number,x.group_name].map(text).join(" ")).includes(q));
    box.replaceChildren();
    create(box,"h2",null,q?"Результаты поиска":group||"Все документы");
    if(!all.length)create(box,"p","empty","Пока нет опубликованных стандартов.");
    else results(box,visible,"standards");
  }
  search(container,"standards","Поиск стандарта","Название или номер стандарта",refresh);
  for(const group of groups){
    const b=create(buttons,"button",null,label(group));b.type="button";b.setAttribute("aria-pressed",String(group===filters.standards.group));
    b.addEventListener("click",()=>{filters.standards.group=group;for(const x of buttons.children)x.setAttribute("aria-pressed",String(x===b));refresh()});
  }
  if(groups.length>1)container.append(buttons);
  container.append(box);refresh();
}
function fields(container, entries, cls="contact") {
  const dl=create(container,"dl",cls);
  for(const [name,value] of entries){
    const pair=create(dl,"div");
    create(pair,"dt",null,name);
    const body=create(pair,"dd");
    if(value instanceof Node)body.append(value);
    else body.textContent=text(value)||"Не указано";
  }
}
function phoneNode(value) {
  const displayed=text(value), number=displayed.replace(/[^+0-9]/g,"");
  if(!/^\+?\d{6,16}$/.test(number))return displayed;
  const a=$("a",null,displayed);a.href="tel:"+number;return a;
}
function restaurantDetail(container, row) {
  const address=text(row.address), phone=phoneNode(row.phone);
  if(rowId(row)===text(data.profile.restaurant_key))create(container,"p","chip-label","Мой ресторан");
  fields(container,[["Адрес",address],["Часы работы",row.hours],["Телефон",phone]]);
  const buttons=create(container,"div","actions");
  // Use only an established Yandex organization identifier; otherwise open the specific address.
  const org=text(row.org).replace(/^\/+|\/+$/g,"");
  const map=/^(?:[\w-]+\/)?\d{3,}$/.test(org) ? "https://yandex.ru/maps/org/"+org :
    address ? "https://yandex.ru/maps/?text="+encodeURIComponent(address) : "";
  if(map)action(buttons,"Открыть в Яндекс Картах",map,true,true);
  if(phone instanceof HTMLAnchorElement)action(buttons,"Позвонить в ресторан",phone.href);
}
function richText(container, value) {
  const raw=text(value);
  if(!raw)return;
  if(!raw.includes("<")){create(container,"p","pre-line",raw);return;}
  const allowed=new Set(["P","BR","B","STRONG","I","EM","U","UL","OL","LI","H2","H3","H4","TABLE","THEAD","TBODY","TR","TH","TD","BLOCKQUOTE","DIV","SPAN"]);
  const drop=new Set(["SCRIPT","STYLE","IFRAME","OBJECT","EMBED","SVG","MATH","NOSCRIPT","TEMPLATE"]);
  const parsed=document.createElement("template");
  parsed.innerHTML=raw;
  function walk(parent, it) {
    if(it.nodeType===Node.TEXT_NODE){parent.append(document.createTextNode(it.textContent));return;}
    if(it.nodeType!==Node.ELEMENT_NODE||drop.has(it.tagName))return;
    if(it.tagName==="TABLE")parent=create(parent,"div","table-scroll");
    const next=allowed.has(it.tagName)?create(parent,it.tagName.toLowerCase()):parent;
    for(const child of it.childNodes)walk(next,child);
  }
  for(const it of parsed.content.childNodes)walk(container,it);
}
function readNews(container,item) {
  picture(container,item,"news-image");
  const card=create(container,"article","reading");
  richText(card,item.body);
  if(!card.textContent.trim())create(card,"p","empty","У этой новости нет дополнительного текста.");
  // A published standard can be linked with its exact number written by the news author.
  const available=listFor("standards");
  const words=new Set((norm(text(item.body)+" "+text(item.title)).match(/[\p{L}\p{N}]+(?:[-–][\p{L}\p{N}]+)*/gu)||[]).map(x=>x.replaceAll("–","-")));
  const found=available.filter(x=>text(x.number)&&words.has(norm(x.number).replaceAll("–","-")));
  if(found.length===1){
    const b=create(card,"button","action primary","Открыть стандарт");b.type="button";
    b.addEventListener("click",()=>enter("standards",found[0]));
  }
}
function readStandard(container,item) {
  picture(container,item,"standard-image");
  const card=create(container,"article","reading");
  const grid=item.content_type==="table" ? item.content_data : null;
  if(grid&&Array.isArray(grid.headers)&&Array.isArray(grid.rows)&&grid.headers.length){
    const wrap=create(card,"div","table-scroll");
    wrap.tabIndex=0;
    wrap.setAttribute("aria-label","Таблица стандарта");
    const table=create(wrap,"table");
    const head=create(create(table,"thead"),"tr");
    grid.headers.forEach(h=>create(head,"th",null,text(h)).scope="col");
    const body=create(table,"tbody");
    for(const record of grid.rows.filter(Array.isArray)){
      const tr=create(body,"tr");grid.headers.forEach((_,n)=>create(tr,"td",null,text(record[n])));
    }
  }else richText(card,item.body);
  const download=attached("standard-file",item);
  if(download)action(container,"Скачать документ"+(text(item.file_name)?" · "+text(item.file_name):""),download,true);
  if(!download&&!card.textContent.trim())create(card,"p","empty","У этого стандарта пока нет текста.");
}
function workSummary(container) {
  if(!personal)return;
  const card=create(container,"section","profile-card");
  create(card,"h2",null,"Моя работа");
  const mins=personal.approved_minutes;
  const hrs=Number.isInteger(mins)&&mins>=0?Math.floor(mins/60)+" ч "+(mins%60)+" мин":"Нет утверждённых часов";
  const shift=personal.shift;
  const clock=n=>String(Math.floor(n/60)).padStart(2,"0")+":"+String(n%60).padStart(2,"0");
  const when=shift&&Number.isInteger(shift.start)&&Number.isInteger(shift.end)?
    [stamp(shift.date),clock(shift.start)+"–"+clock(shift.end),text(shift.restaurant)].filter(Boolean).join(" · "):"Нет назначенных смен";
  fields(card,[["Утверждённые часы за месяц",hrs],["Следующая смена",when]],"fields");
}
function profileLogout(container) {
  const box=create(container,"section","profile-card profile-account");
  const button=create(box,"button","action","Выйти");
  button.type="button";
  const status=create(box,"p","meta");
  status.setAttribute("role","status");
  button.addEventListener("click",async()=>{
    button.disabled=true;
    status.textContent="";
    try {
      await request("/api/portal/logout");
      ++renderEpoch;
      data=null; personal=null;
      id("view").replaceChildren();
      location.replace("/");
    } catch (error) {
      if(error.message==="session"){location.replace("/");return;}
      status.textContent="Не удалось выйти. Попробуйте ещё раз.";
      button.disabled=false;
    }
  });
}
function profile(container,epoch) {
  const p=data.profile, card=create(container,"section","profile-card");
  const person=create(card,"div","person");
  create(person,"span","icon",text(p.full_name).slice(0,1)||"•").setAttribute("aria-hidden","true");
  const name=create(person,"div");
  create(name,"strong",null,p.full_name||"Сотрудник");
  create(name,"p",null,text(p.position));
  create(card,"h2",null,"Мои данные");
  fields(card,[["Телефон",phoneNode(p.phone)],["Дата рождения",p.birth_date],[p.work_restaurants?.length ? "Места работы" : "Ресторан",p.work_restaurants?.length ? p.work_restaurants.join(" · ") : p.restaurant],["Дата трудоустройства",p.hire_date]],"fields");
  const mb=data.medbook;
  if(mb&&!p.is_admin){
    const docs=create(container,"section","profile-card");
    create(docs,"h2",null,"Мои документы");
    const details=create(docs,"details");
    const stat={ok:"В порядке",expiring:"Скоро истекает",invalid:"Не всё пройдено"};
    create(details,"summary",null,"Медкнижка: "+(stat[mb.status]||"Нет сведений"));
    const reasons={missing:"Не пройдено",expired:"Просрочено",invalid_date:"Проверьте дату",expiring:"Скоро истекает"};
    const items=["doctors","tests","vaccines"].flatMap(k=>rows(mb[k])).filter(x=>x.required&&Object.hasOwn(reasons,x.status));
    if(items.length){
      const ul=create(details,"ul");
      for(const x of items)create(ul,"li",null,text(x.name)+" · "+reasons[x.status]);
    }else create(details,"p","meta","Нет пунктов, требующих внимания.");
  }
  const summary=create(container,"div");
  if (matchMedia("(max-width: 740px), (pointer: coarse) and (hover: none)").matches) profileLogout(container);
  if(personal!==undefined){workSummary(summary);return;}
  profileRequest ??= request("/api/portal/employee/workdesk").then(x=>x.personal||null).catch(()=>null);
  void profileRequest.then(value=>{personal=value;if(renderEpoch===epoch)workSummary(summary);});
}
function render({moveFocus=false, restore=null}={}) {
  const epoch=++renderEpoch;
  const state=history.state||{view:first}, view=Object.hasOwn(config,state.view)?state.view:first;
  const item=state.item&&listFor(view).find(x=>rowId(x)===state.item);
  const container=id("view");
  container.replaceChildren();
  id("heading").textContent=item?text(item.title||item.name):config[view][0];
  const info=item?(view==="news"?stamp(item.created_at):view==="standards"?[text(item.number),text(item.group_name)].filter(Boolean).join(" · "):""):config[view][1];
  id("intro").textContent=info;id("intro").hidden=!info;
  id("home-link").querySelector("span").textContent=item?(state.from==="news"&&view==="standards"?"К новости":
      view==="news"?"К новостям":view==="standards"?"К библиотеке стандартов":"К списку ресторанов"):"Рабочий стол";
  id("home-link").href=item?stateUrl({view}):"/";
  id("home-link").onclick=item?event=>{
    if(event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
    event.preventDefault();
    if(state.depth){history.back();}
    else{history.replaceState({view},"",stateUrl({view}));lastState=history.state;render({moveFocus:true,restore:rowId(item)});}
  }:null;
  switch(view){
    case "directory": item ? restaurantDetail(container,item) : directory(container); break;
    case "news": item ? readNews(container,item) : news(container); break;
    case "standards": item ? readStandard(container,item) : standards(container); break;
    case "profile": profile(container,epoch); break;
    default: return;
  }
  document.title=(id("heading").textContent||"Wokker")+" · Wokker";
  id("workspace-view").hidden=false;
  if(moveFocus){
    const restoreEl=restore&&Array.from(container.querySelectorAll("[data-record]")).find(x=>x.dataset.record===restore);
    (restoreEl||id("heading")).focus({preventScroll:true});
    window.scrollTo(0,item?0:scrollPositions[view]||0);
  }
}
async function start(){
  try{
    data=await request("/api/portal/employee/bootstrap");
    if(!data.profile)throw new Error("unavailable");
    history.replaceState({view:first,...(detailId?{item:detailId}:{})},"");
    id("status").hidden=true;
    render();
    lastState=history.state;
    // Keep focus on the original list row on return, including the browser Back button.
    window.addEventListener("popstate",()=>{
      const previous=lastState;
      lastState=history.state;
      render({moveFocus:true,restore:previous?.focus});
    });
  }catch(error){
    if(error.message==="session"){location.replace("/");return;}
    id("status").textContent="Не удалось загрузить раздел. Обновите страницу или вернитесь на рабочий стол.";
  }
}
void start();
