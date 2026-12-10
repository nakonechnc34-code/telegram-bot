"use strict";
const $=id=>document.getElementById(id);
const PORTAL_ORIGINAL=!!document.querySelector('meta[name="wokker-portal"][content="orders"]');
const PILOT=PORTAL_ORIGINAL||location.pathname==="/portal-pilot/orders";
const PORTAL_HOME=PORTAL_ORIGINAL?"/":"/portal-pilot";
let token=PILOT?"":sessionStorage.getItem("wokker_orders_session")||"", model, mode, selection, pending=false, loginPending=false, loadSeq=0, historySelection=null, queueStatus="review", companiesArchive=false, companyFocus=null, routeTemplate=null;
const panel=$("panel");
const views=["history","manager","stocks"];
const tabs={history:["Мои заказы",""],manager:["Новый заказ","Выбери поставщика и дату поставки."],
  stocks:["Остатки",""],
  queue:["Заказы территории","Посмотри, кто ответил, и открой нужную сводную."],
  routing:["Поставщики по ресторанам","Назначь поставщика для новых заказов ресторанов своей территории."],
  territory:["Сводная территории","Проверь, кто уже сдал заказ, и собери один файл по поставщику."],
  supplier:["Заказы поставщика","Здесь только утверждённые заявки по твоему ключу."],
  setup:["Поставщики","Компании, которым рестораны отправляют заказы."],
  templates:["Бланки","Шаблоны Excel отдельно от компаний, которые ими пользуются."]};
function el(tag, words, className){const n=document.createElement(tag);if(words!==undefined)n.textContent=words;if(className)n.className=className;return n}
const navLabels={history:"Мои заказы",manager:"Сделать заказ",stocks:"Остатки",
  queue:"Заказы территории",territory:"Сводная территории",routing:"Поставщики по ресторанам",setup:"Поставщики",templates:"Бланки Excel"};
const opsTitles={queue:"На согласование",territory:"Сводная",routing:"По ресторанам",setup:"Поставщики",templates:"Бланки Excel"};
const queueTabs={review:"На согласование",approved:"Одобренные",delivered:"Переданные",all:"Все заказы"};
const navIcons={history:"M5 5h14v14H5z M8 9h8 M8 12h8 M8 15h5",
                queue:"M5 5h14v14H5z M8 10l2 2 4-4 M8 16h8",territory:"M5 5h14v14H5z M8 15v-3 M12 15v-6 M16 15v-8",
                routing:"M6 4v16 M18 4v16 M6 8h12 M6 16h12",setup:"M4 10v10h16V10 M3 10l2-6h14l2 6 M10 20v-6h4v6",
                templates:"M4 4h16v16H4z M4 10h16 M4 15h16 M10 4v16",
                approve:"M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18 M12 7v5l3 2",
                delivered:"M21 3 3 10l7 3 3 7 8-17 M10 13l11-10",
                search:"M10 4a6 6 0 1 0 0 12 6 6 0 0 0 0-12m5 11 5 5",
                close:"M6 6l12 12M18 6 6 18", tick:"M5 12l4 4L19 6",
                manager:"M12 5v14 M5 12h14",open:"M9 6l6 6-6 6",stocks:"M4 8l8 -4 8 4v9l-8 4 -8 -4z M4 8l8 4 8 -4 M12 12v9"};
const historyStatus={
  submitted:["На согласовании","Ожидает утверждения ТУ","waiting"],
  approved:["Одобрен","Ещё не отправлен поставщику","approved"],
  sent:["Отправлен поставщику","Отправка подтверждена ТУ","sent"],
  shared:["Доступен поставщику","Опубликован в кабинете поставщика","sent"],
  not_needed:["Заказ не нужен","","neutral"],
  adjusted_empty:["Обнулён при проверке","Не включён в заказ поставщику","neutral"],
};
function icon(kind){
  const ns="http://www.w3.org/2000/svg", svg=document.createElementNS(ns,"svg"), path=document.createElementNS(ns,"path");
  svg.setAttribute("viewBox","0 0 24 24");svg.setAttribute("aria-hidden","true");path.setAttribute("d",navIcons[kind]);
  svg.append(path);return svg;
}
function err(e){$("error").textContent=e.message||String(e)}
function msg(s){$("notice").textContent=s}
function option(v,t){const n=el("option",t);n.value=v;return n}
function button(s,fn,style="outline"){const b=el("button",s,style);b.type="button";b.onclick=fn;return b}
function field(name,node){const n=el("label",name);n.append(node);return n}
async function request(path,data,{auth=true,file=false}={}){
  const headers={"Content-Type":"application/json"};if(auth&&!PILOT)headers.Authorization="Bearer "+token;
  const r=await fetch(path,{method:"POST",headers,body:JSON.stringify(data),cache:"no-store"});
  if(PILOT&&r.status===401){location.replace(PORTAL_HOME);throw Error("Сессия истекла.");}
  if(r.ok&&file)return r.blob();
  let body;try{body=await r.json()}catch{throw Error("Сервер недоступен ("+r.status+").")}
  if(!r.ok){const friendly={invalid_credentials:"Неверный логин или пароль.",invalid_login_format:"Проверь корпоративный логин.",
    too_many_attempts:"Слишком много попыток. Попробуй через минуту.",fired:"Учётная запись отключена."};
    const e=Error(friendly[body.error]||body.error||"Ошибка сервера.");e.status=r.status;throw e}
  return body;
}
async function api(action,data={},file=false){
  const r=await request((PILOT?"/api/portal/orders/":"/api/orders/")+action,data,{file});return file?r:r.data;
}
function reset(){
  loadSeq++; token=""; model=null; mode=null; selection=null; historySelection=null;queueStatus="review";companiesArchive=false;companyFocus=null;routeTemplate=null;
  document.body.classList.remove("ops-shell");if($("orders-dialog").open)$("orders-dialog").close();
  sessionStorage.removeItem("wokker_orders_session");$("workspace").hidden=true;$("logout").hidden=true;$("login").hidden=false;
  $("role").textContent="";panel.replaceChildren();$("modes").replaceChildren();$("restaurant-nav").replaceChildren();
}
function loginTab(v){
  $("staff-login").hidden=v;$("vendor-login").hidden=!v;$("login-error").textContent="";
  for(const [id,on] of [["staff-tab",!v],["vendor-tab",v]]){$(id).classList.toggle("selected",on);$(id).setAttribute("aria-pressed",on)}
}
$("staff-tab").onclick=()=>loginTab(false);$("vendor-tab").onclick=()=>loginTab(true);
$("logout").onclick=async()=>{if(pending||loginPending)return;try{if(!token.startsWith("order_"))await request("/api/auth/logout",{})}catch{}reset()};
async function login(form,v){
  if(pending||loginPending)return;loginPending=true;$("login-error").textContent="";const b=form.querySelector("button");b.disabled=true;
  try{
    const data=Object.fromEntries(new FormData(form));token=v?data.key.trim():(await request("/api/auth/login",data,{auth:false})).token;
    if(!token)throw Error("Не удалось войти.");
    await enter();form.reset();
  }catch(e){if(token&&!token.startsWith("order_")){try{await request("/api/auth/logout",{})}catch{}}reset();$("login-error").textContent=e.message}
  finally{loginPending=false;b.disabled=false}
}
$("staff-login").onsubmit=e=>{e.preventDefault();login(e.currentTarget,false)};
$("vendor-login").onsubmit=e=>{e.preventDefault();login(e.currentTarget,true)};
async function enter(){
  model=await api("setup");
  if(!PILOT)sessionStorage.setItem("wokker_orders_session",token);$("date").value=model.today;
  $("login").hidden=true;$("workspace").hidden=false;$("logout").hidden=PILOT;
  $("restaurant").replaceChildren(...model.restaurants.map(x=>option(x.key,x.name)));
  suppliers();
  const available=[...(model.restaurants.length?["history"]:[]),...(model.territory.length?["queue","territory"]:[]),
    ...(model.supplier_access.length?["supplier"]:[]),...(model.configure?["setup","templates"]:[]),
    ...(model.can_route||model.territory.length?["routing"]:[])];
  const btns=[];
  function nav(m, status, label, glyph){
    const b=button("",()=>{
      if(pending)return;
      if(status)queueStatus=status;
      if(m==="routing")routeTemplate=null;
      switchMode(m);
    },"side-link");
    b.dataset.mode=m;if(status)b.dataset.queue=status;
    b.append(icon(glyph||m),el("span",label||opsTitles[m]));btns.push(b);
  }
  if(model.territory.length){
    btns.push(el("p","Территория","ops-navcap"));
    for(const [status,label] of Object.entries(queueTabs))
      nav("queue",status,label,{review:"queue",approved:"approve",delivered:"delivered",all:"history"}[status]);
    nav("territory",null,"Сводная по дате");
  }
  if(model.configure){
    btns.push(el("p","Настройки","ops-navcap"));
    nav("setup");nav("templates");
  }
  if(model.can_route||model.territory.length)nav("routing");
  $("restaurant-nav").replaceChildren(...views.map(m=>{
    const b=button("",()=>{if(mode!==m){if(m==="manager"){newOrder();return}switchMode(m)}},"side-link");
    b.dataset.view=m;b.append(icon(m),el("span",navLabels[m]));return b;
  }));
  $("sidebar-place").textContent=model.restaurants.map(x=>x.name).join(", ");
  $("modes").replaceChildren(...btns);
  $("modes").hidden=!btns.length;
  await switchMode(available[0]);
}
function suppliers(){
  const old=$("supplier").value;
  $("supplier").replaceChildren(...model.suppliers.map(x=>option(x.id,x.name+(x.archived?" · архив":""))));
  if([...$("supplier").options].some(o=>o.value===old))$("supplier").value=old;
}
async function switchMode(next,afterSave=false){
  if(pending&&mode&&!afterSave)return;
  if(next!=="manager"){historySelection=null;suppliers();}
  mode=next;
  const restaurantView=views.includes(next), operational=!restaurantView&&next!=="supplier";
  document.body.classList.toggle("ops-shell",operational);
  $("workspace").classList.toggle("ops-workspace",operational);
  $("heading-action").replaceChildren();
  $("order-side").hidden=next==="supplier";
  $("restaurant-nav").hidden=!restaurantView && !model.restaurants.length;
  $("sidebar-place").hidden=!restaurantView;
  $("workspace").classList.toggle("restaurant-workspace",next!=="supplier");
  $("role").textContent={history:"Заказы ресторана",manager:"Заказы ресторана",stocks:"Заказы ресторана",territory:"Территория",
    queue:"Согласование",supplier:"Поставщик",setup:"Настройки заказов",templates:"Настройки заказов",routing:"Настройки заказов"}[next];
  $("heading").textContent=next==="queue"?queueTabs[queueStatus]:tabs[next][0];
  $("lead").textContent=next==="routing"&&model.configure?"Назначь поставщика для новых заказов выбранных ресторанов.":tabs[next][1];
  $("lead").hidden=!tabs[next][1];
  $("filters").hidden=["setup","templates","queue","routing","history","stocks"].includes(next);
  $("restaurant-field").hidden=next!=="manager";
  for(const b of $("restaurant-nav").children){if(b.dataset.view===next)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");}
  for(const b of $("modes").children){const on=b.dataset.mode===next&&(!b.dataset.queue||b.dataset.queue===queueStatus);if(on)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");}
  await load();
}
function statusCard(s){const c=el("div",undefined,"card");c.append(el("p",s,"muted"));return c}
function empty(s){panel.append(statusCard(s))}
function current(){
  const d={supplier:Number($("supplier").value),date:$("date").value};
  if(mode==="manager")d.restaurant=$("restaurant").value;
  return d;
}
$("filters").onsubmit=e=>{e.preventDefault();if(!pending)load()};
for(const id of ["supplier","date","restaurant"])$(id).onchange=()=>{
  if(pending){for(const [id,key] of [["supplier","supplier"],["date","date"],["restaurant","restaurant"]])if(selection?.[key])$(id).value=selection[key];return;}
  if(id!=="supplier")historySelection=null;
  if(mode==="manager"?$("date").reportValidity():$("filters").reportValidity())load();else{loadSeq++;panel.replaceChildren()}
};
async function load(clear=true){
  const seq=++loadSeq;selection=current();const selected=selection;const view=mode;
  $("heading-action").replaceChildren();
  $("error").textContent="";if(clear)msg("");panel.replaceChildren();
  if(view==="setup"){setupPanel();return}
  if(view==="templates"){templateControls(seq);return}
  if(view==="queue"){await queuePanel(seq);return}
  if(view==="routing"){await routePanel(seq);return}
  if(view==="history"){await historyPanel(seq);return}
  if(view==="stocks"){
    const c=el("div",undefined,"card orders-empty");c.append(icon("stocks"),el("h2","Остатки появятся позже"));
    panel.append(c);return;
  }
  if(!selected.date)return;
  panel.append(statusCard("Загружаем…"));
  try{
    if(view==="manager"){
      const availability=await api("supplier_choices",{restaurant:selected.restaurant,date:selected.date,detail:true});
      if(seq!==loadSeq)return;
      const ids=Array.isArray(availability)?availability:[...availability.ids];
      selected.assignedHistory=Array.isArray(availability)?[]:availability.locked;
      if(historySelection&&!ids.includes(historySelection))ids.push(historySelection);
      const known=model.suppliers.filter(x=>ids.includes(x.id));
      for(const row of selected.assignedHistory)if(!known.some(x=>x.id===row.supplier))known.push({id:row.supplier,name:row.name,archived:true});
      $("supplier").replaceChildren(...known.map(x=>option(x.id,x.name+(x.archived?" · ранее переданный заказ":""))));
      if(ids.includes(selected.supplier))$("supplier").value=selected.supplier;
      selected.supplier=Number($("supplier").value);
    }
    if(!selected.supplier){panel.replaceChildren();empty("Пока нет доступных поставщиков.");return}
    const data=await api({manager:"form",territory:"summary",supplier:"supplier"}[view],selected);
    if(seq!==loadSeq)return;panel.replaceChildren();
    if(view==="manager")managerPanel(data,selected);
    else if(view==="territory")territoryPanel(data,selected);
    else supplierPanel(data,selected);
  }catch(e){if(seq!==loadSeq)return;panel.replaceChildren();err(e)}
}
const deliveryFormat=new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"});
function newOrder(){
  if(pending)return;
  historySelection=null;
  $("date").value=model.today;switchMode("manager");
}
async function historyPanel(seq){
  const intro=el("div",undefined,"history-toolbar");
  intro.append(el("p",model.restaurants.map(x=>x.name).join(", "),"history-place"),button("+ Сделать заказ",newOrder,"primary"));
  const body=el("div",undefined,"card history-card");
  body.append(el("p","Загружаем заказы…","muted history-loading"));panel.append(intro,body);
  async function page(offset,more){
    if(more)more.disabled=true;
    try{
      const data=await api("history",{offset});
      if(seq!==loadSeq)return;
      if(!offset)body.replaceChildren();
      if(more)more.remove();
      if(!offset&&!data.orders.length){
        const blank=el("div",undefined,"orders-empty");
        blank.append(icon("history"),el("h2","Пока нет заказов"),el("p","Когда передашь первый заказ, здесь появятся его статус и дата поставки.","muted"));
        body.append(blank);return;
      }
      const list=offset?body.querySelector("ul"):el("ul",undefined,"history-list");
      if(!offset){
        const header=el("div",undefined,"history-header");
        header.append(el("h2","История заказов"));
        const columns=el("div",undefined,"history-columns");
        columns.append(el("span","Дата поставки"),el("span","Поставщик"),el("span","Статус"));
        body.append(header,columns,list);
      }
      for(const row of data.orders){
        const item=el("li",undefined,"history-row");
        const description=el("div",undefined,"history-description");
        const date=el("time",deliveryFormat.format(new Date(row.date+"T00:00:00Z")),"history-date");date.dateTime=row.date;
        description.append(el("strong",row.supplier_name),el("span","Позиций: "+row.positions,"sub"));
        const [label,detail,tone]=historyStatus[row.status];
        const state=el("div",undefined,"history-state");
        state.append(el("span",label,"state-chip "+tone));if(detail)state.append(el("span",detail,"sub"));
        const open=button("",()=>{
          if(pending)return;
          if(!model.suppliers.some(x=>x.id===row.supplier)){err(Error("Поставщик недоступен."));return}
          suppliers();historySelection=row.supplier;$("supplier").value=row.supplier;$("restaurant").value=row.restaurant;$("date").value=row.date;
          switchMode("manager");
        });
        open.classList.add("history-open");open.append(icon("open"));
        open.setAttribute("aria-label","Открыть заказ: "+row.supplier_name+", "+row.date);
        item.append(date,description,state,open);list.append(item);
      }
      if(data.next_offset!==null){
        const next=button("Показать ещё",()=>page(data.next_offset,next));body.append(next);
      }
    }catch(e){if(seq===loadSeq){if(!offset)body.replaceChildren();err(e);if(more)more.disabled=false;}}
  }
  await page(0);
}
const compactDate=new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"long",timeZone:"UTC"});

const queueEmpty={review:"Нет заказов на согласование",approved:"Нет одобренных заказов, ожидающих отправки",
  delivered:"Переданных заказов пока нет",all:"На территории ещё нет заказов"};
function labeled(tag, textValue, css){const n=el(tag,undefined,css);n.setAttribute("aria-label",textValue);return n;}
function opsCard(title,hint){
  const card=el("section",undefined,"ops-card"), head=el("div",undefined,"ops-card-head");
  head.append(el("h2",title));if(hint)head.append(el("p",hint,"muted"));card.append(head);return card;
}
function stat(label,value){
  const row=el("div",undefined,"ops-stat");row.append(el("span",label,"muted"),el("strong",String(value)));return row;
}
function statusChip(name,tone){return el("span",name,"state-chip ops-chip "+tone);}
function revealSelection(detail){
  if(window.matchMedia("(max-width: 58rem)").matches)detail.scrollIntoView({block:"start"});
}
const numberDate=new Intl.DateTimeFormat("ru-RU",{day:"2-digit",month:"2-digit",year:"numeric",timeZone:"UTC"});
function quickDate(key){return compactDate.format(new Date(key+"T00:00:00Z"));}
async function queuePanel(seq){
  const metrics=el("div",undefined,"ops-metrics"), work=el("div",undefined,"ops-grid");
  const card=opsCard("Сводные по поставщикам","Одна строка на поставщика и дату поставки");
  const detail=el("aside",undefined,"ops-card ops-selection");
  const filter=labeled("form","Фильтр сводных","ops-filter"), search=labeled("input","Поиск поставщика"), date=labeled("input","Дата поставки");
  search.type="search";search.maxLength=100;search.placeholder="Поиск поставщика";date.type="date";date.lang="ru";
  const apply=el("button","Найти","outline");apply.type="submit";filter.append(search,field("Дата поставки",date),apply);
  const content=el("div",undefined,"ops-list");
  card.append(filter,content);work.append(card,detail);panel.append(metrics,work);
  const state=queueStatus;
  let requestNo=0, previewNo=0, list=[], activeKey="", nextOffset=null, criteria={};
  const keyOf=r=>r.supplier+":"+r.date;
  function showMetrics(values){
    const items=[["Можно согласовать",values?.review_ready],["Ждём рестораны",values?.review_waiting],["К отправке",values?.approved]];
    if(!items.every(([,v])=>Number.isInteger(v))){metrics.hidden=true;return;}
    metrics.hidden=false;metrics.replaceChildren(...items.map(([name,value])=>{
      const c=el("div",undefined,"ops-metric");c.append(el("strong",value),el("span",name));return c;
    }));
  }
  metrics.hidden=true;
  function showSummary(row){
    if(pending)return;
    const rev=++previewNo;activeKey=keyOf(row);
    for(const b of content.querySelectorAll(".ops-row"))b.setAttribute("aria-pressed",b.dataset.key===activeKey?"true":"false");
    detail.hidden=false;
    const heading=el("div",undefined,"ops-selection-head");
    heading.append(el("p","Сводная поставщика","ops-overline"),el("h2",row.name),el("p","Поставка "+quickDate(row.date),"muted"));
    const status=el("div",undefined,"ops-selection-body");
    const open=button("Открыть сводную",()=>{
      if(pending)return;
      $("supplier").value=String(row.supplier);$("date").value=row.date;switchMode("territory");
    },"primary");
    open.setAttribute("aria-label","Открыть сводную: "+row.name+", "+row.date);
    const footer=el("div",undefined,"ops-selection-footer");footer.append(open);
    const total=row.expected_count;
    status.append(stat("Ответили",Number.isInteger(total)?row.received+" из "+total+" ресторанов":row.received));
    if(Number.isInteger(total)&&total>0){
      const progress=el("progress");progress.max=total;progress.value=row.received;progress.setAttribute("aria-label","Ответы ресторанов");status.append(progress);
    }
    const names=el("ul",undefined,"ops-mini-list");
    status.append(names);detail.replaceChildren(heading,status,footer);
    api("summary",{supplier:row.supplier,date:row.date}).then(result=>{
      if(seq!==loadSeq||rev!==previewNo)return;
      const entries=[...result.missing.map(r=>[r.name,false]),...result.orders.map(r=>[r.name,true])];
      for(const [name,done] of entries.slice(0,7)){
        const li=el("li");li.append(el("span",name),done?icon("tick"):statusChip("Не сдал","waiting"));names.append(li);
      }
      if(entries.length>7)names.append(el("li","Ещё "+(entries.length-7)+" в сводной","muted"));
    }).catch(()=>{if(seq===loadSeq&&rev===previewNo)names.append(el("li","Список ресторанов доступен в сводной.","muted"));});
  }
  function draw(){
    content.replaceChildren();
    if(!list.length){const b=el("div",undefined,"orders-empty");b.append(icon("queue"),el("h2",criteria.search||criteria.date?"По фильтру ничего не найдено":queueEmpty[state]));content.append(b);detail.hidden=true;return;}
    const cols=el("div",undefined,"ops-row-head ops-queue-row");
    for(const [txt,css] of [["Поставщик",""],["Поставка",""],["Ответили","ops-answered"],["Статус",""]])cols.append(el("span",txt,css));
    content.append(cols);
    for(const row of list){
      const pick=button("",()=>{if(!pending){showSummary(row);revealSelection(detail);}},"ops-row ops-queue-row");
      pick.dataset.key=keyOf(row);
      pick.setAttribute("aria-label","Выбрать сводную: "+row.name+", "+row.date);
      pick.setAttribute("aria-pressed",pick.dataset.key===activeKey?"true":"false");
      const [word,,tone]=row.status==="submitted"&&Number.isInteger(row.missing_count)?
        (row.missing_count===0?["Готов к согласованию","","sent"]:["Ждём рестораны","","waiting"]):historyStatus[row.status];
      const time=el("time",compactDate.format(new Date(row.date+"T00:00:00Z")),"ops-date");time.dateTime=row.date;
      if(row.date.slice(0,4)!==model.today.slice(0,4))time.title=numberDate.format(new Date(row.date+"T00:00:00Z"));
      pick.append(el("strong",row.name),time,el("span",Number.isInteger(row.expected_count)?row.received+" из "+row.expected_count:row.received,"ops-answered"),statusChip(word,tone),icon("open"));
      content.append(pick);
    }
    if(nextOffset!==null)content.append(button("Показать ещё",()=>page(nextOffset),"outline ops-load-more"));
    if(!list.some(row=>keyOf(row)===activeKey))showSummary(list[0]);
  }
  async function page(offset){
    const rev=++requestNo;
    if(!offset){previewNo++;activeKey="";list=[];detail.hidden=true;content.replaceChildren(el("p","Загружаем заказы…","ops-empty muted"));}
    apply.disabled=true;
    try{
      const data=await api("territory_queue",{status:state,offset,...criteria});
      if(seq!==loadSeq||rev!==requestNo)return;
      list.push(...data.orders);nextOffset=data.next_offset;
      showMetrics(data.metrics);draw();
    }catch(e){if(seq===loadSeq&&rev===requestNo){if(!offset)content.replaceChildren();err(e);}}
    finally{if(seq===loadSeq&&rev===requestNo)apply.disabled=false;}
  }
  filter.onsubmit=e=>{e.preventDefault();criteria={search:search.value.trim(),date:date.value};page(0);};
  detail.hidden=true;await page(0);
}
function items(catalog,values,locked,allowReduce=false){
  const holder=el("div"), inputs=new Map();
  for(const item of catalog){
    const row=el("div",undefined,"li qty"), desc=el("span",item.name);
    desc.append(el("small",[item.unit||"Единица не указана в бланке",
      Object.hasOwn(item,"article")?item.article:item.sku,item.price?item.price.replace(".",",")+" ₽":""].filter(Boolean).join(" · ")));
    if(item.blocked)desc.append(el("small","Временно заблокирован","blocked-label"));
    const input=el("input");input.inputMode="decimal";input.maxLength=10;input.pattern="[0-9]{1,6}([.,][0-9]{1,3})?";input.placeholder="0";
    const raw=Object.hasOwn(values,item.sku)?values[item.sku]:"";
    const [amount,suffix=""]=raw.split(" ");
    input.value=amount;input.readOnly=locked||(item.blocked&&(!allowReduce||!amount));input.setAttribute("aria-label",item.name+", "+item.unit);
    const controls=el("div",undefined,"qty-controls");controls.append(input);
    let select=null;
    if(item.suffixes?.length){
      select=el("select");
      select.setAttribute("aria-label","Единица заказа: "+item.name);
      const labels={к:"к · коробка",п:"п · пачка",б:"б · из бланка",шт:"шт",уп:"уп"};
      select.append(option("",item.unit||"Выбрать единицу"),...item.suffixes.map(v=>option(v,labels[v]||v)));
      select.value=suffix;select.disabled=locked||!!item.blocked;controls.append(select);
    }
    row.append(desc,controls);holder.append(row);inputs.set(item.sku,{input,select,item});
  }
  return {holder, values:()=>Object.fromEntries([...inputs].filter(([,n])=>n.input.value.trim()).map(([sku,n])=>
       [sku,n.input.value.trim()+(n.select?.value?" "+n.select.value:"")])),
          valid:()=>[...inputs.values()].every(({input,select,item})=>{
            input.setCustomValidity(!item.unit&&Number(input.value.replace(",","."))>0&&!select?.value?
              "Выбери единицу для этой позиции.":"");
            return input.reportValidity();
          })};
}
function searchableCatalog(grid){
  const search=el("input");search.type="search";search.placeholder="Название или артикул";
  const update=()=>{const q=search.value.trim().toLocaleLowerCase("ru");for(const row of grid.holder.children)
       row.hidden=!!q&&!row.firstChild.textContent.toLocaleLowerCase("ru").includes(q);};
  search.addEventListener("input", update);
  return search;
}
async function mutate(b,fn,s,refresh=true){
  if(pending)return;
  const dialog=b.closest("dialog");
  const localError=dialog?.querySelector("[data-editor-error]"), localStatus=dialog?.querySelector("[data-editor-status]");
  pending=true;b.disabled=true;$("error").textContent="";
  if(localError)localError.textContent="";if(localStatus)localStatus.textContent="";
  try{await fn();if(refresh)await load(false);if(localStatus)localStatus.textContent=s;else msg(s)}
  catch(e){if(localError)localError.textContent=e.message||String(e);else err(e)}
  finally{b.disabled=false;pending=false}
}
function managerPanel(model,selected){
  const c=el("div",undefined,"card");c.append(el("h2","Позиции заказа"));
  if(model.locked)c.append(el("p",model.submitted?"Передано · исходный заказ, изменения недоступны":model.past?"Приём за прошлую дату закрыт":"Территория уже утвердила сводную","badge lock"));
  if(model.submitted&&selected.assignedHistory?.some(r=>r.supplier===selected.supplier)){
    c.append(el("p","Этот заказ уже передан. Если поставщик был заменён, новое назначение действует только для новых заказов.","muted"));
  }
  const grid=items(model.catalog,model.quantities,model.locked);
  if(model.catalog.length>12)c.append(field("Найти товар",searchableCatalog(grid)));
  c.append(grid.holder);
  if(!model.locked){
    const actions=el("div",undefined,"actions");
    const submit=button("Передать заказ",()=>{if(!grid.valid())return;const q=grid.values();
      if(!Object.values(q).some(v=>Number(v.split(" ")[0].replace(",","."))>0)){err(Error("Введи количество или выбери «Заказ не нужен»."));return}
      if(confirm("Передать заказ в территорию? После передачи изменить его нельзя."))mutate(submit,async()=>{await api("submit",{...selected,version:model.version,quantities:q});await switchMode("history",true)},"Заказ передан.",false);
    },"primary");
    const skip=button("Заказ не нужен",()=>{if(confirm("Передать, что ресторану ничего не нужно на эту дату?"))
      mutate(skip,async()=>{await api("submit",{...selected,version:model.version,quantities:{}});await switchMode("history",true)},"Отметка передана.",false);});
    actions.append(submit,skip);c.append(actions);
  }
  panel.append(c);
}
function totalCard(catalog, values, heading){
  const c=el("div",undefined,"card");c.append(el("h2",heading));
  const nonempty=catalog.filter(i=>Object.hasOwn(values,i.sku));
  for(const i of nonempty){const r=el("div",undefined,"li");r.append(el("span",i.name),el("strong",values[i.sku].split(" + ").map(v=>v.replace(".",",")+(v.includes(" ")?"":(i.unit?" "+i.unit:""))).join(" + ")));c.append(r)}
  if(!nonempty.length)c.append(el("p","Нет заказанных позиций.","muted"));
  return c;
}
async function exportFile(action,data){
  const blob=await api(action,data,true);const url=URL.createObjectURL(blob), a=el("a");
  a.href=url;a.download="WOKKER-заказ-"+data.date+".xlsx";document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
}
function territoryPanel(s,selected){
  const grid=el("div",undefined,"grid"), left=el("div"), right=el("div"), calls=el("div",undefined,"card");
  calls.append(el("h2","Ответы ресторанов"));
  const counts=el("div",undefined,"summary-counts");
  counts.append(el("span","Ответили: "+s.orders.length,"state-chip approved"),el("span","Ждём: "+s.missing.length,"state-chip neutral"));calls.append(counts);
  for(const missing of s.missing){const r=el("div",undefined,"li");r.append(el("span",missing.name),el("span","Не сдал","badge lock"));calls.append(r)}
  for(const o of s.orders){
    const d=el("details"), sum=el("summary",o.name);
    const count=Object.keys(o.quantities).length;
    sum.append(el("span",count?"Позиций: "+count:Object.keys(o.original).length?"Обнулён при проверке":"Заказ не нужен","sub"));
    d.append(sum);
    if(o.note)d.append(el("p","Последняя правка: "+o.note,"muted"));
    const form=items(s.catalog,o.quantities,s.finalized,true);
    if(s.catalog.length>12)d.append(field("Найти товар",searchableCatalog(form)));
    d.append(form.holder);
    if(!s.finalized){
      const note=el("input");note.maxLength=300;
      const save=button("Сохранить правку",()=>{if(!form.valid()||!note.value.trim()){err(Error("Проверь количества и укажи причину правки."));return}
        mutate(save,()=>api("adjust",{...selected,restaurant:o.key,revision:s.revision,quantities:form.values(),note:note.value}),"Правка сохранена.");});
      d.append(field("Причина правки",note),el("div",undefined,"actions"));d.lastChild.append(save);
    }
    const original=el("details"); original.append(el("summary","Исходный заказ"),totalCard(s.catalog,o.original,"При отправке"));d.append(original);
    const wrap=el("div",undefined,"li");wrap.append(d);calls.append(wrap);
  }
  left.append(calls);
  const process=el("div",undefined,"card");process.append(el("h2",s.finalized?"Передача поставщику":"Согласование"));
  if(s.finalized){
    process.append(el("p","Скачай Excel и отправь его своим письмом. Система письма не отправляет.","muted"));
    const b=button("Скачать Excel",()=>mutate(b,()=>exportFile("export",selected),
      s.sent?"Excel скачан.":"Excel скачан. После отправки отметь её здесь.",false),"primary");
    process.append(b);
    if(s.sent)process.append(el("p","Отправлен поставщику","badge"));
    else if(Object.keys(s.totals).length){
      const mark=button("Отметить отправку поставщику",()=>{
        if(confirm("Подтвердить, что Excel уже отправлен поставщику? Система ничего не отправит."))
          mutate(mark,()=>api("mark_sent",selected),"Отправка отмечена.");
      });
      const actions=el("div",undefined,"actions");actions.append(mark);process.append(actions);
    }
    if(s.shared)process.append(el("p","Доступна поставщику","badge"));
    else{
      const share=button("Открыть поставщику",()=>{if(confirm("Открыть поставщику готовую сводную? Письмо не отправится."))
        mutate(share,()=>api("share",selected),"Сводная доступна поставщику.");});
      const actions=el("div",undefined,"actions");actions.append(share);process.append(actions);
    }
  }else if(s.orders.length){
    const allow=el("input"), unmatched=el("input");allow.type=unmatched.type="checkbox";
    if(s.missing.length){const l=el("label",undefined,"check");l.append(allow,el("span","Утвердить без ответов от всех ресторанов"));process.append(l)}
    if(s.unmapped?.length){
      process.append(el("p","Без настройки колонки: "+s.unmapped.join(", ")+". Адреса и телефоны не подставляются.","muted"));
      const l=el("label",undefined,"check");l.append(unmatched,el("span","Выгрузить эти рестораны отдельными колонками"));process.append(l);
    }
    const approve=button("Утвердить сводную",()=>{
      if(s.missing.length&&!allow.checked){err(Error("Есть рестораны без ответа. Подтверди неполную сводную."));return}
      if(s.unmapped?.length&&!unmatched.checked){err(Error("Подтверди отдельные колонки или настрой бланк."));return}
      if(confirm("Утвердить сводную? После утверждения правки закрываются. Поставщик её пока не увидит."))
        mutate(approve,()=>api("finalize",{...selected,revision:s.revision,allow_incomplete:allow.checked,allow_unmapped:unmatched.checked}),"Сводная утверждена.");
    },"primary");
    const a=el("div",undefined,"actions");a.append(approve);process.append(a);
  }else process.append(el("p","Файл появится после первого ответа ресторана.","muted"));
  right.append(process,totalCard(s.catalog,s.totals,"Итого по территории"));grid.append(left,right);panel.append(grid);
}
function supplierPanel(rows,selected){
  if(!rows.length){empty("На эту дату утверждённых заказов пока нет.");return}
  for(const row of rows){
    const c=totalCard(row.catalog,row.totals,"Утверждённый заказ №"+row.id);
    c.append(el("p","Ресторанов в заявке: "+row.orders.length,"muted"));
    const b=button("Скачать Excel",()=>mutate(b,()=>exportFile("supplier_export",{...selected,batch:row.id}),"Excel подготовлен.",false),"primary");
    c.append(b);panel.append(c);
  }
}
async function routePanel(seq){
  panel.append(statusCard("Загружаем поставщиков…"));
  try{
    const groups=await api("supplier_routes");
    if(seq!==loadSeq)return;
    panel.replaceChildren();
    if(!groups.length){empty("Пока нет двух поставщиков с общим бланком. Суперадмин может добавить вторую компанию в «Поставщики и бланки».");return}
    const tab=el("select");tab.append(...groups.map(x=>option(x.id,x.name)));
    if(groups.some(g=>g.id===routeTemplate))tab.value=String(routeTemplate);
    const holder=el("div",undefined,"card");
    panel.append(field("Общий бланк",tab),holder);
    function show(){
      const group=groups.find(g=>String(g.id)===tab.value);routeTemplate=group.id;
      const select=(empty)=>{const n=el("select");const none=option("",empty);none.disabled=true;
        n.append(none,...group.companies.map(x=>option(x.id,x.name)));return n;};
      const bulk=select("Выбрать компанию"), rows=[];
      bulk.value=group.companies.length?String(group.companies[0].id):"";
      bulk.setAttribute("aria-label","Поставщик для выбранных ресторанов");
      const apply=button("Назначить выбранным",()=>{if(bulk.value)for(const r of rows)if(r.check.checked&&!r.line.hidden)r.pick.value=bulk.value;});
      bulk.disabled=apply.disabled=!group.companies.length;
      const actions=el("div",undefined,"route-tools");actions.append(bulk,apply);
      const search=labeled("input","Поиск ресторана");search.type="search";search.placeholder="Поиск ресторана";
      search.oninput=()=>{const q=search.value.trim().toLocaleLowerCase("ru");for(const r of rows)r.line.hidden=!!q&&!r.row.name.toLocaleLowerCase("ru").includes(q);};
      holder.replaceChildren(el("h2",model.configure?"Рестораны сети":"Рестораны территории"),search,actions);
      if(!group.companies.length)holder.append(el("p","На этом бланке нет действующих компаний. Добавь или восстанови поставщика.","muted"));
      for(const row of group.restaurants){
        const line=el("div",undefined,"route-row"), name=el("label",undefined,"check");
        const check=el("input");check.type="checkbox";
        name.append(check,el("span",row.name));const pick=select("Не назначен");pick.value=row.supplier==null?"":String(row.supplier);
        check.disabled=pick.disabled=!group.companies.length;
        pick.setAttribute("aria-label","Поставщик: "+row.name);
        rows.push({row,check,pick,line});line.append(name,pick);holder.append(line);
      }
      const save=button("Сохранить",()=>{
        const changes=Object.fromEntries(rows.filter(r=>r.pick.value&&Number(r.pick.value)!==r.row.supplier).map(r=>[r.row.key,Number(r.pick.value)]));
        if(!Object.keys(changes).length){msg("Нет изменений.");return;}
        mutate(save,async()=>{
          await api("save_supplier_routes",{template:group.id,restaurants:changes});
          for(const r of rows)if(Object.hasOwn(changes,r.row.key))r.row.supplier=changes[r.row.key];
        },"Поставщики назначены. Уже сделанные заказы не изменились.",false);
      },"primary");
      const footer=el("div",undefined,"actions");footer.append(save);holder.append(footer);
    }
    tab.onchange=show;show();
  }catch(e){if(seq===loadSeq){panel.replaceChildren();err(e)}}
}
function dialogOpen(title,description){
  const dialog=$("orders-dialog");
  if(dialog.open)dialog.close();
  dialog.onclose=null;
  const head=el("header",undefined,"ops-dialog-head"), heading=el("h2",title);heading.id="orders-dialog-title";
  const x=button("",()=>{if(!pending)dialog.close()},"bare ops-dialog-close");x.setAttribute("aria-label","Закрыть");x.append(icon("close"));
  head.append(heading,x);if(description)head.append(el("p",description,"muted"));
  const body=el("div",undefined,"ops-dialog-body"), footer=el("div",undefined,"ops-dialog-footer");
  dialog.setAttribute("aria-labelledby",heading.id);dialog.replaceChildren(head,body,footer);
  dialog.oncancel=e=>{if(pending)e.preventDefault();};
  footer.append(button("Отмена",()=>{if(!pending)dialog.close()}));
  dialog.showModal();
  return {dialog,body,footer};
}
async function dialogSave(button,error,dialog,fn,notice){
  if(pending)return;
  pending=true;button.disabled=true;error.textContent="";
  try{await fn();dialog.close();await load(false);msg(notice);}
  catch(e){error.textContent=e.message||String(e);}
  finally{pending=false;button.disabled=false;}
}
async function createCompany(seq){
  if(pending)return;
  const {dialog,body,footer}=dialogOpen("Добавить компанию","Один бланк можно назначить нескольким поставщикам.");
  const name=el("input");name.maxLength=120;
  const choose=el("select"), error=el("p",undefined,"error");error.setAttribute("role","alert");
  body.append(field("Название компании",name),field("Общий бланк",choose),error);
  choose.append(option("","Загружаем бланки…"));
  const b=button("Добавить компанию",()=>dialogSave(b,error,dialog,async()=>{
    if(!name.value.trim()||!choose.value)throw Error("Укажи название компании и выбери бланк.");
    const created=await api("configure",{action:"create_from_template",name:name.value,template_id:Number(choose.value)});
    companyFocus=created.id;companiesArchive=false;model=await api("setup");suppliers();
  },"Компания добавлена. Бланк уже назначен."),"primary");
  b.disabled=true;footer.append(b);
  const manual=el("details",undefined,"subpanel");manual.append(el("summary","Создать поставщика вручную"));
  const manualName=el("input"), items=el("textarea");manualName.maxLength=120;items.rows=4;items.placeholder="Артикул | Товар | кг";manual.append(field("Название",manualName),field("Бланк: артикул | товар | ед. измерения",items));
  const manualSave=button("Создать поставщика",()=>dialogSave(manualSave,error,dialog,async()=>{
    const parsed=items.value.split("\n").filter(x=>x.trim()).map(x=>{const [sku,name,unit,...extra]=x.split("|").map(x=>x.trim());
      if(!sku||!name||!unit||extra.length)throw Error("Заполни каждую строку: артикул | товар | единица.");
      return {sku,name,unit};
    });
    const created=await api("configure",{action:"create",name:manualName.value,items:parsed});
    companyFocus=created.id;companiesArchive=false;model=await api("setup");suppliers();
  },"Поставщик и бланк созданы."),"primary");
  manual.append(manualSave);body.append(manual);
  try{
    const templates=await api("configure",{action:"templates"});
    if(seq!==loadSeq||!dialog.open||!choose.isConnected)return;
    choose.replaceChildren(option("",templates.length?"Выбрать бланк":"Нет сохранённых бланков"),...templates.map(t=>option(t.id,t.name)));
    if(templates.length===1)choose.value=templates[0].id;
    b.disabled=!templates.length;
  }catch(e){if(choose.isConnected)error.textContent=e.message;}
}
async function archiveCompany(company){
  if(pending)return;
  const {dialog,body,footer}=dialogOpen("Удалить компанию «"+company.name+"»?",
    "Компания уйдёт из новых заказов. Бланк, старые заказы и сводные останутся; компанию можно вернуть из архива.");
  const status=el("p","Проверяем назначения…","muted"), replacement=el("select");
  replacement.append(option("","Выбрать действие"));replacement.disabled=true;
  const label=field("Что сделать с новыми заказами",replacement), error=el("p",undefined,"error"), hint=el("p",undefined,"ops-dialog-hint");
  error.setAttribute("role","alert");body.append(status,label,hint,error);
  const none="no-replacement";
  const b=button("Удалить компанию",()=>dialogSave(b,error,dialog,async()=>{
    if(!replacement.value)throw Error("Выбери замену или удаление без замены.");
    const removeOnly=replacement.value===none;
    await api("configure",{action:"archive_supplier",supplier:company.id,
      replacement:removeOnly?null:Number(replacement.value),...(removeOnly?{without_replacement:true}:{})});
    model=await api("setup");suppliers();companyFocus=removeOnly?null:Number(replacement.value);
  },"Компания удалена из действующих. Старые заказы сохранены."),"primary");
  b.disabled=true;footer.append(b);
  let affected=0;
  replacement.onchange=()=>{
    b.disabled=!replacement.value;error.textContent="";
    if(replacement.value===none){
      hint.textContent=affected?"Без замены эти рестораны не смогут оформить новый заказ у этого поставщика. Другую компанию можно назначить позже.":"Активных ресторанов, которым нужна замена, нет.";
    }else if(replacement.value){
      hint.textContent="Будущие назначения этой компании перейдут выбранному поставщику. Назначения остальных компаний не изменятся.";
    }else hint.textContent="";
  };
  try{
    const info=await api("configure",{action:"archive_preview",supplier:company.id});
    if(!dialog.open||!replacement.isConnected)return;
    affected=info.affected_count;
    replacement.append(option(none,"Удалить без замены"),...info.replacement_options.map(x=>option(x.id,x.name)));
    replacement.disabled=false;
    status.textContent="Ресторанов, для которых поменяется поставщик новых заказов: "+affected+".";
    if(!info.replacement_options.length){replacement.value=none;replacement.onchange();}
  }catch(e){if(replacement.isConnected){status.hidden=true;error.textContent=e.message;}}
}
function restoreCompany(company){
  const {dialog,body,footer}=dialogOpen("Вернуть «"+company.name+"»","Компания снова будет доступна для новых заказов.");
  const error=el("p",undefined,"error");error.setAttribute("role","alert");
  body.append(el("p","Если назначения этой компании не заменяли, они снова будут действовать. Назначения других компаний сохранятся.","muted"),error);
  const b=button("Вернуть в работу",()=>dialogSave(b,error,dialog,async()=>{
    await api("configure",{action:"restore_supplier",supplier:company.id});model=await api("setup");suppliers();
    companiesArchive=false;companyFocus=company.id;
  },"Компания восстановлена."),"primary");footer.append(b);
}
async function setupPanel(){
  const view=loadSeq, add=button("+ Добавить компанию",()=>createCompany(view),"primary");$("heading-action").replaceChildren(add);
  const work=el("div",undefined,"ops-grid"), roster=opsCard("Компании","Здесь только получатели заказов");
  const detail=el("aside",undefined,"ops-card ops-selection"), tools=el("div",undefined,"ops-company-tools"), table=el("div");
  work.append(roster,detail);roster.append(tools,table);panel.append(work);
  let tpl=[], query="", detailReq=0;
  const templateName=id=>tpl.find(t=>t.id===id)?.name??"Без бланка Excel";
  const find=labeled("input","Поиск компании");find.type="search";find.placeholder="Поиск компании";
  function toolbar(){
    const tabs=el("div",undefined,"ops-company-tabs");
    for(const [flag,label] of [[false,"Действующие"],[true,"Архив"]]){
      const b=button(label,()=>{if(!pending){companiesArchive=flag;companyFocus=null;draw();}},"tab");
      const count=model.suppliers.filter(x=>!!x.archived===flag).length;
      b.append(el("span",count,"ops-count"));b.setAttribute("aria-pressed",flag===companiesArchive?"true":"false");
      if(flag===companiesArchive)b.classList.add("selected");tabs.append(b);
    }
    tools.replaceChildren(tabs,find);
  }
  async function pick(company){
    const req=++detailReq;companyFocus=company.id;
    for(const b of table.querySelectorAll(".ops-row"))b.setAttribute("aria-pressed",Number(b.dataset.id)===company.id?"true":"false");
    detail.hidden=false;
    const head=el("div",undefined,"ops-selection-head"), badge=statusChip(company.archived?"В архиве":"Действующая",company.archived?"neutral":"sent");
    head.append(el("p","Карточка поставщика","ops-overline"),el("h2",company.name),badge);
    const info=el("div",undefined,"ops-selection-body");
    info.append(stat("Бланк Excel",templateName(company.template_id)),stat("Ресторанов",company.restaurant_count??"—"));
    const items=stat("Товарных позиций","—");info.append(items);
    const actions=el("div",undefined,"ops-selection-footer"), end=el("div",undefined,"ops-selection-end");
    if(company.archived){
      actions.append(button("Вернуть компанию",()=>restoreCompany(company),"primary"));
      end.append(el("p","Старые заказы доступны. Для новых заказов компания скрыта.","muted"));
    }else{
      if(company.template_id&&model.can_route){
        const route=button("Назначения ресторанов",()=>{routeTemplate=company.template_id;switchMode("routing");},"primary");
        route.prepend(icon("open"));actions.append(route);
      }
      const c=button("Бланк и товары",()=>companyEditor(company));c.prepend(icon("templates"));actions.append(c);
      end.append(button("Удалить компанию",()=>archiveCompany(company),"bare ops-danger-link"),
        el("p","Старые заказы и бланк сохранятся.","muted"));
    }
    detail.replaceChildren(head,info,actions,end);
    try{
      const data=await api("configure",{action:"catalog",supplier:company.id});
      if(view===loadSeq&&req===detailReq)items.querySelector("strong").textContent=String(data.items.length);
    }catch{if(view===loadSeq&&req===detailReq)items.querySelector("strong").textContent="—";}
  }
  function draw(){
    if(view!==loadSeq)return;
    toolbar();
    const rows=model.suppliers.filter(s=>!!s.archived===companiesArchive&&s.name.toLocaleLowerCase("ru").includes(query));
    table.replaceChildren();
    if(!rows.length){detailReq++;detail.hidden=true;table.append(el("p",query?"Компании не найдены":companiesArchive?"В архиве пока нет компаний":"Пока нет действующих компаний","ops-empty muted"));return;}
    const header=el("div",undefined,"ops-row-head ops-company-row");
    header.append(el("span","Компания"),el("span","Бланк Excel"),el("span","Ресторанов","ops-company-count"));table.append(header);
    const current=rows.find(x=>x.id===companyFocus)??rows[0];
    for(const row of rows){
      const b=button("",()=>{if(!pending){pick(row);revealSelection(detail);}},"ops-row ops-company-row");b.dataset.id=row.id;
      b.setAttribute("aria-label","Выбрать компанию: "+row.name);b.setAttribute("aria-pressed",current.id===row.id?"true":"false");
      b.append(el("strong",row.name),el("span",templateName(row.template_id)),el("span",row.restaurant_count??"—","ops-company-count"),icon("open"));
      table.append(b);
    }
    if(detail.hidden||companyFocus!==current.id||!detail.firstElementChild)pick(current);
  }
  find.oninput=()=>{query=find.value.toLocaleLowerCase("ru").trim();
    // Update only rows; leave the active search element attached and focused.
    const cursor=find.selectionStart;draw();find.focus();if(cursor!==null)find.setSelectionRange(cursor,cursor);
  };
  detail.hidden=true;toolbar();table.append(el("p","Загружаем компании…","ops-empty muted"));
  companyAccess();
  try{tpl=await api("configure",{action:"templates"});draw();}
  catch(e){if(view===loadSeq){table.replaceChildren();err(e);}}
}
function companyAccess(){
  const suppliersList=model.suppliers.filter(x=>!x.archived);
  if(!suppliersList.length)return;
  const access=el("details",undefined,"card setup company-access"), select=el("select"), label=el("input"), list=el("div"), code=el("p",undefined,"download-key");
  select.append(...suppliersList.map(x=>option(x.id,x.name)));label.maxLength=120;
  access.append(el("summary","Доступ поставщика"),field("Поставщик",select),field("Для кого выдаётся ключ",label));
  async function accounts(){
    const sid=Number(select.value), rows=await api("configure",{action:"accounts",supplier:sid});if(sid!==Number(select.value))return;
    list.replaceChildren();
    for(const a of rows){const r=el("div",undefined,"li");r.append(el("span",a.label));
      if(a.revoked) r.append(el("span","Отозван","badge lock"));
      else{const b=button("Отозвать",()=>{if(confirm("Отозвать ключ?"))mutate(b,async()=>{
        await api("configure",{action:"revoke",supplier:sid,id:a.id});code.textContent="";await accounts();
      },"Ключ отозван.",false)});r.append(b)}
      list.append(r);
    }
  }
  select.onchange=()=>{code.textContent="";accounts().catch(err)};
  const issue=button("Выдать ключ",()=>mutate(issue,async()=>{
    const result=await api("configure",{action:"grant",supplier:Number(select.value),label:label.value});
    code.textContent=result.token;label.value="";await accounts();
  },"Ключ показывается один раз. Передай его поставщику лично.",false),"primary");
  access.append(issue,code,list);panel.append(access);
  access.ontoggle=()=>{if(access.open)accounts().catch(err)};
}
function templateControls(seq){
  const previewList=el("div",undefined,"card templates-list");
  previewList.append(el("h2","Сохранённые бланки"));panel.append(previewList);
  api("configure",{action:"templates"}).then(rows=>{
    if(seq!==loadSeq)return;
    const items=el("ul",undefined,"history-list");
    for(const row of rows){
      const li=el("li",undefined,"li");const linked=model.suppliers.filter(s=>s.template_id===row.id&&!s.archived);
      li.append(el("strong",row.name),el("span",linked.length?"Компаний: "+linked.length:"Нет компаний","state-chip neutral"));items.append(li);
    }
    previewList.append(rows.length?items:el("p","Пока нет сохранённых бланков.","muted"));
  }).catch(e=>{if(seq===loadSeq)err(e)});
  const imp=el("div",undefined,"card setup");imp.append(el("h2","Загрузить пакет бланков"),
    el("p","Импортируй подготовленный JSON. Уже настроенные бланки и карточки не будут перезаписаны.","muted"));
  const file=el("input");file.type="file";file.accept=".json,application/json";
  imp.append(field("Файл бланков",file));
  const withCompanies=el("input");withCompanies.type="checkbox";
  const addCompanies=el("label",undefined,"check");addCompanies.append(withCompanies,el("span","Также создать компании с названиями из бланков"));imp.append(addCompanies);
  const result=el("div"), a=el("div",undefined,"actions");let payload=null;
  const apply=button("Добавить бланки",()=>{
    if(!payload||!confirm(withCompanies.checked?"Добавить новые бланки и компании?":"Добавить только новые бланки?"))return;
    mutate(apply,async()=>{await api("configure",{action:"import",package:payload,templates_only:!withCompanies.checked});model=await api("setup");suppliers()},
    "Новые бланки добавлены. Ранее настроенные данные сохранены.");
  },"primary");apply.hidden=true;
  const preview=button("Проверить файл",()=>mutate(preview,async()=>{
    payload=null;apply.hidden=true;result.replaceChildren();
    const f=file.files[0];if(!f||f.size>500000)throw Error("Выбери подготовленный JSON-файл до 500 КБ.");
    const parsed=JSON.parse(await f.text());
    const rows=await api("configure",{action:"preview_import",package:parsed});
    for(const row of rows){const line=el("div",undefined,"li");line.append(el("strong",row.name),
      el("span","В заказе: "+row.active+" · скрыто: "+row.hidden+(row.without_unit?" · без единицы: "+row.without_unit:"")));
      result.append(line);}
    payload=parsed;apply.hidden=false;
  },"Пакет проверен.",false));
  file.onchange=()=>{payload=null;apply.hidden=true;result.replaceChildren()};
  a.append(preview,apply);imp.append(a,result);panel.append(imp);
}
function companyEditor(company){
  if(pending)return;
  const {dialog,body:detail,footer}=dialogOpen(company.name,"Бланк, товары и колонки для Excel.");
  const editorError=el("p",undefined,"error"),editorStatus=el("p",undefined,"notice");
  editorError.dataset.editorError="";editorError.setAttribute("role","alert");
  editorStatus.dataset.editorStatus="";editorStatus.setAttribute("role","status");
  footer.prepend(editorError,editorStatus);detail.classList.add("setup");
  const id=company.id;
  let editorRequest=0,dirty=false;
  dialog.onclose=()=>{if(dirty&&mode==="setup"&&!pending)load(false);};
  async function loadEditor(){
    const token=++editorRequest;detail.replaceChildren(el("p","Загружаем карточку…","muted"));
    const [s,templates]=await Promise.all([api("configure",{action:"catalog",supplier:id}),api("configure",{action:"templates"})]);
    if(token!==editorRequest||!dialog.open||!detail.isConnected)return;
    detail.replaceChildren();
    if(s.archived){detail.append(el("p","Компания в архиве.","muted"));return;}
    const base={supplier:id,version:s.version};
    const name=el("input");name.maxLength=120;name.value=s.name;
    const rename=button("Сохранить название",()=>mutate(rename,async()=>{
      await api("configure",{action:"rename",...base,name:name.value});model=await api("setup");suppliers();dirty=true;
      dialog.querySelector("h2").textContent=name.value.trim();await loadEditor();
    },"Название поставщика сохранено.",false));
    const settings=el("div",undefined,"settings-fields"), identity=el("div");
    identity.append(field("Название поставщика",name),rename);settings.append(identity);detail.append(settings);
    if(templates.length){
      const choose=el("select");choose.append(option("","Выбрать бланк"),...templates.map(x=>option(x.id,x.name)));
      choose.value=s.template_id?String(s.template_id):"";
      const save=button("Назначить бланк",()=>{if(!choose.value){err(Error("Выбери бланк."));return;}
        if(confirm("Для новых заказов заменятся каталог и настройки колонок. Уже начатые сводные не изменятся. Назначить бланк?"))
          mutate(save,async()=>{await api("configure",{action:"bind",...base,template_id:Number(choose.value)});model=await api("setup");dirty=true;await loadEditor()},
                 "Бланк назначен.",false);
      },"outline");
      const block=el("div");block.append(field("Бланк поставщика",choose),save);settings.append(block);
    }
    if(s.sites.length){
      const section=el("details",undefined,"subpanel"), inputs=[];
      section.append(el("summary","Рестораны в Excel"),
        el("p","Слева название из исходного бланка. Справа ресторан из справочника. Если не выбрано, применяется точное совпадение названия или указанного варианта.","muted"));
      for(const row of s.sites){
        const norm=v=>v.normalize("NFKC").toLocaleLowerCase("ru").replace(/ё/g,"е").replace(/[^\p{L}\p{N}_]+/gu," ").trim().replace(/ +/g," ");
        const hits=s.directory.filter(x=>row.aliases.includes(norm(x.name)));
        const auto=hits.length===1?"Авто: "+hits[0].name:"Не найдено автоматически";
        const dropdown=el("select");dropdown.append(option("",auto),...s.directory.map(x=>option(x.key,x.name)));
        if(row.key&&!s.directory.some(x=>x.key===row.key))dropdown.append(option(row.key,"Ресторан больше недоступен"));
        dropdown.value=row.key||"";
        section.append(field(row.name,dropdown));inputs.push(dropdown);
      }
      const save=button("Сохранить рестораны",()=>mutate(save,async()=>{
        await api("configure",{action:"map_restaurants",...base,restaurants:inputs.map(n=>n.value||null)});await loadEditor();
      },"Колонки ресторанов настроены.",false),"primary");
      section.append(save);detail.append(section);
    }
    const products=el("details",undefined,"subpanel");products.append(el("summary","Карточки товаров · "+s.items.length),
      el("p","Открой товар, чтобы изменить его карточку. Уже начатые заказы сохранят прежние данные.","muted"));
    const search=el("input");search.type="search";search.placeholder="Найти по названию или артикулу";
    products.append(field("Поиск по каталогу",search));detail.append(products);
    const list=el("div");products.append(list);
    function showItems(){
      const q=search.value.trim().toLocaleLowerCase("ru");
      list.replaceChildren();
      for(const row of s.items.filter(r=>(r.name+" "+(r.article??r.sku)).toLocaleLowerCase("ru").includes(q))){
        const rowBox=el("details",undefined,"product-edit");
        rowBox.append(el("summary",row.name+(row.hidden?" · скрыт":"")+(row.blocked?" · заблокирован":"")));
        const title=el("input");title.value=row.name;title.maxLength=160;
        const article=el("input");article.value=row.article??row.sku;article.maxLength=40;
        const unit=el("input");unit.value=row.unit;unit.maxLength=32;
        const price=Object.hasOwn(row,"price")?el("input"):null;
        if(price){price.defaultValue=row.price.replace(".",",");price.inputMode="decimal";price.maxLength=12;price.placeholder="Не указана";}
        const check=el("input");check.type="checkbox";check.checked=!!row.hidden;
        const hide=el("label",undefined,"check");hide.append(check,el("span","Скрыть из новых заказов"));
        const b=button("Сохранить карточку",()=>mutate(b,async()=>{
          await api("configure",{action:"edit_item",...base,sku:row.sku,name:title.value,article:article.value,unit:unit.value,hidden:check.checked,
            ...(price&&price.value!==price.defaultValue?{price:price.value}:{})});
          await loadEditor();
        },"Карточка сохранена для новых заказов.",false),"primary");
        const stop=button(row.blocked?"Разблокировать позицию":"Временно заблокировать",()=>{
          mutate(stop,async()=>{
            await api("configure",{action:"set_block",...base,sku:row.sku,blocked:!row.blocked});
            await loadEditor();
          },row.blocked?"Позиция снова доступна.":"Позиция заблокирована. Отправленные заказы сохранены.",false);
        },"outline");
        const actions=el("div",undefined,"actions");actions.append(b,stop);
        rowBox.append(field("Название товара",title),field("Артикул",article),field("Единица",unit));
        if(price)rowBox.append(field("Цена, ₽",price));
        rowBox.append(hide,actions);
        list.append(rowBox);
      }
    }
    search.oninput=showItems;showItems();
  }
  loadEditor().catch(e=>{if(detail.isConnected)detail.replaceChildren(el("p",e.message,"error"));});
}
if(PILOT){
  $("portal-home").href=PORTAL_HOME;
  $("portal-home").hidden=false;
  $("login").hidden=true;
  enter().catch(e=>{$("portal-error").hidden=false;$("portal-error").textContent=e.message;});
}else if(token)enter().catch(e=>{reset();$("login-error").textContent=e.message});
