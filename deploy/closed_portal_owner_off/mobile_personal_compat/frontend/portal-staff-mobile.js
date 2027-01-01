"use strict";
if (/\bAndroid\b[^)]*;\s*wv\b/i.test(navigator.userAgent)) document.documentElement.dataset.portalNative = "";
const $ = id => document.getElementById(id);
const view = location.pathname.split("/").at(-1);
const guestPortal = document.body.hasAttribute("data-portal-guest");
const conf = {
  team: ["Моя команда","Имя или должность","Список сотрудников пока пуст."],
  news: ["Новости Wokker",null,"Опубликованных новостей пока нет."],
  standards: ["Библиотека стандартов","Название, номер или раздел","Опубликованных стандартов пока нет."],
  directory: ["Рестораны","Название или адрес","Доступных ресторанов пока нет."],
  profile: ["Личный кабинет",null,"Профиль недоступен."],
}[view];
const content=$("staff-content"), heading=$("staff-title"), status=$("staff-status"), search=$("staff-search");
const dialog=$("staff-dialog"), dialogContent=$("staff-dialog-content"), choose=$("staff-place");
const back=$("staff-back"), more=$("staff-more");
const rows=new Map();
const dates=new Intl.DateTimeFormat("ru-RU",{timeZone:"Europe/Moscow",day:"numeric",month:"long",year:"numeric"});
const medals={ok:"В порядке",expiring:"Скоро истекает",invalid:"Недействительна"};
const issues={missing:"Нет записи",invalid_date:"Проверьте дату",expired:"Срок истёк",expiring:"Скоро истекает"};
const text = v => v == null ? "" : String(v);
const norm = v => text(v).trim().toLocaleLowerCase("ru").replaceAll("ё","е");
let next=null, epoch=0, controller, personController;
function el(tag, label, cls){
  const n=document.createElement(tag);
  if(label!=null)n.textContent=text(label);
  if(cls)n.className=cls;
  return n;
}
function initials(name){
  return text(name).trim().split(/\s+/).slice(0,2).map(p=>[...p][0]||"").join("").toLocaleUpperCase("ru")||"·";
}
function stamp(raw){
  const d=new Date(raw||"");
  return Number.isNaN(d.getTime())?"Без даты":dates.format(d);
}
function report(message){status.textContent=message;}
function title(value){heading.textContent=value;document.title="Wokker · "+value;}
function operation(){
  if(controller)controller.abort();
  controller=new AbortController();
  return {signal:controller.signal,id:++epoch};
}
async function query(payload,signal){
  const r=guestPortal
    ? await fetch("/api/control/guest/data/"+view,{credentials:"same-origin",cache:"no-store",signal})
    : await fetch("/api/portal/employee/mobile/"+view,{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json"},referrerPolicy:"same-origin",body:JSON.stringify(payload),signal});
  if(r.status===401){location.replace(guestPortal ? "/" : "/mobile");return null;}
  if(!r.ok)throw Error(r.status===403?"У этой учётной записи нет доступа к разделу.":r.status===404?
    "Запись недоступна или больше не опубликована.":"Не удалось загрузить данные. Попробуйте ещё раз.");
  return r.json();
}
function row(item){
  const b=el("button",null,"staff-row"), copy=el("span",null,"staff-row-copy");
  b.type="button";
  copy.append(el("strong",item.full_name||item.title||item.name||"Без названия"));
  const caption=view==="team"?item.position:view==="directory"?item.address:[item.number,item.group_name].filter(Boolean).join(" · ");
  if(caption)copy.append(el("small",caption));
  if(view==="team"){
    const badge=el("span",initials(item.full_name),"staff-initials");
    badge.setAttribute("aria-hidden","true");b.append(badge);
  }
  b.append(copy);
  b.addEventListener("click",()=>{
    if(view==="team"){void openPerson(item.user_id);return;}
    if(view==="directory"){openRestaurant(item);return;}
    history.pushState({staffArticle:true},"","#record-"+item.id);
    void openArticle(item.id);
  });
  return b;
}
function drawList(){
  content.replaceChildren(); title(conf[0]);back.hidden=true;
  $("staff-search-box").hidden=!conf[1]; $("staff-place-box").hidden=view!=="team"||!rows.size;
  more.hidden=view!=="news"||next===null;
  const found=[...rows.values()].filter(item=>{
    if(view==="team" && choose.value && text(item.restaurant_key||"__none")!==choose.value)return false;
    const searchText=view==="team"?[item.full_name,item.position]:view==="directory"?[item.name,item.address]:[item.title,item.number,item.group_name];
    return !conf[1]||norm(searchText.filter(Boolean).join(" ")).includes(norm(search.value));
  });
  const grouped=new Map();
  for(const item of found){
    const label=view==="team"?item.restaurant_name||"Без ресторана":view==="news"?stamp(item.created_at):view==="directory"?"Рестораны":item.group_name||"Стандарты";
    const list=grouped.get(label)||[];list.push(item);grouped.set(label,list);
  }
  const groups=[...grouped];
  if(view!=="news")groups.sort(([a],[b])=>a.localeCompare(b,"ru"));
  for(const [label,items] of groups){
    const section=el("section",null,"staff-group"), list=el("div",null,"staff-rows");
    if(view!=="directory")section.append(el("h2",label));
    for(const item of items)list.append(row(item));
    section.append(list);content.append(section);
  }
  report(found.length?"":norm(search.value)||choose.value?"Ничего не найдено.":conf[2]);
}
async function openList(append=false){
  const op=operation();
  if(!append){rows.clear();next=null;}
  more.disabled=true;report("Загружаем…");
  try{
    const data=await query(append?{offset:next}:{},op.signal);
    if(!data||op.id!==epoch)return;
    for(const item of Array.isArray(data.items)?data.items:[])rows.set(item.id??item.user_id??item.key,item);
    next=Number.isInteger(data.next_offset)?data.next_offset:null;
    if(view==="team"){
      const selected=choose.value, items=new Map([...rows.values()].map(item=>[text(item.restaurant_key||"__none"),item.restaurant_name||"Без ресторана"]));
      choose.replaceChildren(new Option("Все рестораны",""));
      for(const [key,name] of [...items].sort((a,b)=>a[1].localeCompare(b[1],"ru")))choose.append(new Option(name,key));
      if(items.has(selected))choose.value=selected;
    }
    drawList();
  }catch(e){if(!op.signal.aborted&&op.id===epoch)report(e.message);}
  finally{if(op.id===epoch)more.disabled=false;}
}
function rich(target,value){
  if(!value)return;
  if(!value.includes("<")){target.append(el("p",value));return;}
  const allow=new Set("P BR B STRONG I EM U UL OL LI H2 H3 H4 TABLE THEAD TBODY TR TH TD BLOCKQUOTE DIV SPAN".split(" "));
  const drop=new Set("SCRIPT STYLE IFRAME OBJECT EMBED SVG MATH NOSCRIPT TEMPLATE".split(" "));
  const t=document.createElement("template");t.innerHTML=value;
  function walk(parent,child,depth){
    if(depth>32)return;
    if(child.nodeType===Node.TEXT_NODE){parent.append(document.createTextNode(child.textContent));return;}
    const tag=text(child.tagName).toUpperCase();
    if(child.nodeType!==Node.ELEMENT_NODE||drop.has(tag))return;
    if(tag==="TABLE"){const box=el("div",null,"staff-table-scroll");parent.append(box);parent=box;}
    if(allow.has(tag)){const safe=el(tag.toLowerCase());parent.append(safe);parent=safe;}
    for(const node of child.childNodes)walk(parent,node,depth+1);
  }
  for(const node of t.content.childNodes)walk(target,node,0);
}
function table(container,grid){
  if(!Array.isArray(grid?.headers)||!grid.headers.length||!Array.isArray(grid?.rows))return false;
  const box=el("div",null,"staff-table-scroll"), tab=el("table"), head=el("thead"), tr=el("tr"), body=el("tbody");
  box.tabIndex=0;box.setAttribute("aria-label","Таблица стандарта");
  grid.headers.forEach(v=>{const cell=el("th",v);cell.scope="col";tr.append(cell);});
  head.append(tr); tab.append(head,body);box.append(tab);container.append(box);
  for(const values of grid.rows.filter(Array.isArray)){
    const row=el("tr");grid.headers.forEach((_,n)=>row.append(el("td",values[n])));body.append(row);
  }
  return true;
}
function safeMedia(kind,item,value){
  const expected="/api/portal/employee/media/"+kind+"/"+item.id;
  return Number.isSafeInteger(item.id)&&item.id>0&&value===expected?expected:null;
}
async function openArticle(id){
  const op=operation();
  more.hidden=true;$("staff-search-box").hidden=true;back.hidden=false;back.href=location.pathname;
  $("staff-back-text").textContent=view==="news"?"К новостям":"К стандартам";
  content.replaceChildren();title(conf[0]);report("Загружаем…");
  try{
    const payload=await query({id},op.signal);
    if(!payload||op.id!==epoch)return;
    const item=payload.item, card=el("article",null,"staff-reading");
    title(item.title||conf[0]);report(view==="news"?stamp(item.created_at):[item.number,item.group_name].filter(Boolean).join(" · "));
    const image=safeMedia(view==="news"?"news-image":"standard-image",item,item.image_url);
    if(image){
      const img=el("img");img.src=image;img.alt="";img.loading="lazy";
      img.addEventListener("error",()=>img.remove(),{once:true});card.append(img);
    }
    if(!(item.content_type==="table"&&table(card,item.content_data)))rich(card,text(item.body));
    const file=view==="standards"?safeMedia("standard-file",item,item.file_url):null;
    if(file){const a=el("a","Скачать документ"+(item.file_name?" · "+item.file_name:""),"staff-action");a.href=file;a.download="";card.append(a);}
    if(!card.textContent.trim())card.append(el("p","Дополнительного текста нет.","notice"));
    content.append(card);heading.focus({preventScroll:true});window.scrollTo(0,0);
  }catch(e){if(!op.signal.aborted&&op.id===epoch)report(e.message);}
}
function field(dl,label,value){
  if(!value||value==="—")return;
  const pair=el("div"), dd=el("dd");
  if(value instanceof Node)dd.append(value);else dd.textContent=text(value);
  pair.append(el("dt",label),dd);dl.append(pair);
}
function phone(value){
  const clean=text(value).replace(/[^+0-9]/g,"");
  if(!/^\+?\d{6,16}$/.test(clean))return value;
  const link=el("a",value);link.href="tel:"+clean;return link;
}
function medalInfo(status,items,own=false){
  if(!medals[status])return null;
  const details=el("details"), summary=el("summary",null,"staff-profile-medbook"), list=el("ul");
  summary.append(el("strong","Медкнижка"),el("span",medals[status],status==="ok"?"staff-good":""));
  details.append(summary);
  for(const item of items){
    if(item.name&&issues[item.status]&&(!own||item.required))list.append(el("li",item.name+" · "+issues[item.status]));
  }
  if(list.children.length)details.append(list);else details.append(el("p","Нет пунктов, требующих внимания.","notice"));
  return details;
}
async function openPerson(id){
  if(!Number.isSafeInteger(id)||id<1)return;
  personController?.abort();
  const ctrl=new AbortController();personController=ctrl;
  dialog.dataset.view="team";$("staff-dialog-title").textContent="Карточка сотрудника";
  dialogContent.replaceChildren(el("p","Загружаем карточку…","notice"));
  if(!dialog.open)dialog.showModal();
  try{
    const data=await query({id},ctrl.signal);
    if(!data||ctrl.signal.aborted||personController!==ctrl||!dialog.open)return;
    const item=data.item, dl=el("dl",null,"staff-fields");
    field(dl,"Ресторан",item.restaurant_name);field(dl,"Телефон",phone(item.phone));
    field(dl,"Дата трудоустройства",item.hire_date);field(dl,"Дата рождения",item.birth_date);
    dialogContent.replaceChildren(el("h3",item.full_name||"Имя не указано"),el("p",item.position,"notice"),dl);
    const med=medalInfo(item.medbook_status,Array.isArray(item.medbook_issues)?item.medbook_issues:[]);
    if(med)dialogContent.append(med);
  }catch(e){if(!ctrl.signal.aborted&&personController===ctrl)dialogContent.replaceChildren(el("p",e.message,"notice"));}
}
function openRestaurant(item){
  dialog.dataset.view="directory";$("staff-dialog-title").textContent=item.name||"Ресторан";
  const dl=el("dl",null,"staff-fields"), actions=el("div",null,"staff-contacts");
  field(dl,"Адрес",item.address);field(dl,"Часы работы",item.hours);field(dl,"Телефон ресторана",item.phone);
  dialogContent.replaceChildren(dl);
  const number=phone(item.phone);
  if(number instanceof HTMLAnchorElement){number.className="staff-action";number.textContent="Позвонить";actions.append(number);}
  const org=text(item.org).replace(/^\/+|\/+$/g,"");
  const map=/^(?:[\w-]+\/)?\d{3,}$/.test(org) ? "https://yandex.ru/maps/org/"+org : item.address?"https://yandex.ru/maps/?text="+encodeURIComponent(item.address):"";
  if(map){const a=el("a","В Яндекс Картах","staff-action");a.href=map;a.target="_blank";a.rel="noopener noreferrer";actions.append(a);}
  if(actions.children.length)dialogContent.append(actions);
  if(!dl.children.length&&!actions.children.length)dialogContent.append(el("p","Контактные данные пока не указаны.","notice"));
  if(!dialog.open)dialog.showModal();
}
function profileExit(){
  const leave=el("button",guestPortal ? "Выйти" : "Выйти из Wokker","staff-action");
  leave.type="button";
  leave.addEventListener("click",async()=>{
    leave.disabled=true;
    try{
      const r=await fetch(guestPortal ? "/api/control/guest/logout" : "/api/portal/logout",
        {method:"POST",credentials:"same-origin",cache:"no-store",referrerPolicy:"same-origin"});
      if(!r.ok)throw Error();
      content.replaceChildren();location.replace(guestPortal ? "/" : "/mobile");
    }catch{report("Не удалось выйти. Попробуйте ещё раз.");leave.disabled=false;}
  });
  return leave;
}
async function openProfile(){
  const op=operation();
  report("Загружаем…");
  try{
    const data=await query({},op.signal);
    if(!data||op.id!==epoch)return;
    const p=data.profile, hero=el("section",null,"staff-reading staff-profile-hero"), who=el("div"), badge=el("span",initials(p.full_name),"staff-initials");
    badge.setAttribute("aria-hidden","true");who.append(el("h2",p.full_name||(guestPortal?"Тайный гость":"Сотрудник")),el("p",p.position,"notice"));
    hero.append(badge,who);
    if(guestPortal){
      content.replaceChildren(hero,profileExit());
      report("");
      return;
    }
    if(data.identity_only === true){
      const card=el("section",null,"staff-reading"), dl=el("dl",null,"staff-fields");
      field(dl,"Место работы",p.restaurant);
      if(dl.children.length){card.append(el("h2","Мои данные"),dl);content.replaceChildren(hero,card);}
      else content.replaceChildren(hero);
      content.append(el("p","Дополнительные данные профиля пока недоступны.","notice"),profileExit());report("");return;
    }
    const card=el("section",null,"staff-reading"), dl=el("dl",null,"staff-fields");
    field(dl,"Телефон",phone(p.phone));field(dl,"Дата рождения",p.birth_date);
    field(dl,"Место работы",Array.isArray(p.work_restaurants)?p.work_restaurants.join(" · "):p.restaurant);
    field(dl,"Дата трудоустройства",p.hire_date);card.append(el("h2","Мои данные"),dl);
    const work=el("div");work.hidden=true;
    content.replaceChildren(hero,card,work);
    if(data.medbook){
      const mb=data.medbook, items=["doctors","tests","vaccines"].flatMap(k=>Array.isArray(mb[k])?mb[k]:[]);
      const med=medalInfo(mb.status,items,true);
      if(med){const box=el("section",null,"staff-reading");box.append(med);content.append(box);}
    }
    if(data.personal_fields_only === true){
      content.append(el("p","Медкнижка и данные работы пока недоступны.","notice"),profileExit());report("");return;
    }
    content.append(profileExit());report("");
    void fetch("/api/portal/employee/workdesk",{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json"},body:"{}",signal:op.signal}).then(r=>r.ok?r.json():null).then(data=>{
      if(!data?.personal||op.id!==epoch)return;
      const {shift,approved_minutes:minutes}=data.personal, box=el("section",null,"staff-reading"), fields=el("dl",null,"staff-fields");
      const clock=n=>String(Math.floor(n/60)).padStart(2,"0")+":"+String(n%60).padStart(2,"0");
      field(fields,"Утверждённые часы",Number.isInteger(minutes)&&minutes>=0?Math.floor(minutes/60)+" ч "+minutes%60+" мин":"Нет утверждённых часов");
      field(fields,"Следующая смена",shift&&Number.isInteger(shift.start)&&Number.isInteger(shift.end)?
        [stamp(shift.date),clock(shift.start)+"–"+clock(shift.end),shift.restaurant].filter(Boolean).join(" · "):"Смена не назначена");
      box.append(el("h2","Моя работа"),fields);work.append(box);work.hidden=false;
    }).catch(()=>{});
  }catch(e){if(!op.signal.aborted&&op.id===epoch)report(e.message);}
}
function article(){
  return (view==="news"||view==="standards") && /^#record-(\d{1,10})$/.exec(location.hash)?.[1];
}
function route(){
  const selected=view==="profile"?"profile":view==="directory"?"restaurants":"home";
  [...document.querySelectorAll(".dock a")].forEach(a=>{
    a.classList.toggle("sel",a.dataset.module===selected);
    if(a.dataset.module===selected)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");
  });
  if(view==="profile"){void openProfile();return;}
  const id=article();
  if(id){void openArticle(Number(id));return;}
  if(rows.size){operation();drawList();}else void openList();
}
title(conf[0]);$("staff-search-label").textContent=conf[1]||"";search.placeholder=conf[1]||"";
search.addEventListener("input",drawList);choose.addEventListener("change",drawList);
more.addEventListener("click",()=>void openList(true));
$("staff-close").addEventListener("click",()=>dialog.close());
dialog.addEventListener("close",()=>{personController?.abort();dialogContent.replaceChildren();});
back.addEventListener("click",event=>{
  if(!article())return;
  event.preventDefault();
  if(history.state?.staffArticle)history.back();
  else{history.replaceState(null,"",location.pathname);route();}
});
addEventListener("popstate",route);
addEventListener("pagehide",()=>{
  ++epoch;controller?.abort();personController?.abort();
  if(dialog.open)dialog.close();rows.clear();content.replaceChildren();dialogContent.replaceChildren();
});
addEventListener("pageshow",event=>{if(event.persisted)route();});
route();
