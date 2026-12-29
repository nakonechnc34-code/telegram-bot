"use strict";
const $=id=>document.getElementById(id);
const PORTAL_ORIGINAL=!!document.querySelector('meta[name="wokker-portal"][content="orders"]');
const MOBILE_PORTAL=PORTAL_ORIGINAL && matchMedia("(pointer:coarse)").matches &&
  (matchMedia("(max-width:46rem)").matches || /iPhone|iPod|Android.*Mobile/i.test(navigator.userAgent));
const PILOT=PORTAL_ORIGINAL||location.pathname==="/portal-pilot/orders";
const PORTAL_HOME=PORTAL_ORIGINAL?"/":"/portal-pilot";
let token=PILOT?"":sessionStorage.getItem("wokker_orders_session")||"", model, mode, selection, pending=false, loginPending=false, loadSeq=0, historySelection=null, queueStatus="review", companiesArchive=false, companyFocus=null, routeTemplate=null;
const panel=$("panel");
const orderDesktop=matchMedia("(min-width: 62rem)");
const ordersReducedMotion=matchMedia("(prefers-reduced-motion: reduce)");
const desktopOrderAnimations=new Map();
ordersReducedMotion.addEventListener("change",()=>{
  if(ordersReducedMotion.matches)for(const animation of desktopOrderAnimations.values())animation.cancel();
});
function orderMotion(node,kind="view"){
  if((!orderDesktop.matches&&kind!=="status")||ordersReducedMotion.matches||!node.isConnected||!node.animate)return;
  desktopOrderAnimations.get(node)?.cancel();
  const amount=kind==="amount";
  const frames=amount?[{backgroundColor:"#f8dfe5"},{backgroundColor:getComputedStyle(node).backgroundColor}]:[{opacity:.8},{opacity:1}];
  const animation=node.animate(frames,{duration:amount?310:kind==="status"?175:145,easing:"cubic-bezier(.22,.62,.33,1)"});
  desktopOrderAnimations.set(node,animation);
  const clear=()=>{if(desktopOrderAnimations.get(node)===animation)desktopOrderAnimations.delete(node);};
  animation.addEventListener("finish",clear,{once:true});animation.addEventListener("cancel",clear,{once:true});
}
function updateOrderAmount(node,value,highlight){
  if(node.textContent===value)return;
  node.textContent=value;
  if(highlight)orderMotion(node,"amount");
}
function restoreOrderFeedback(){
  const error=$("error"),notice=$("notice");
  if(panel.contains(error))panel.before(error,notice);
}
let refreshMatrixUnits=null;
orderDesktop.addEventListener("change",()=>refreshMatrixUnits?.());
const workNav=el("nav",undefined,"order-work-nav");
workNav.setAttribute("aria-label","Закупки");
document.querySelector(".top .brand").after(workNav);
const tuSettingsKey="wokker-orders-tu-display-v1";
let shiftDraft=false, productSupplier=null;
window.addEventListener("beforeunload",e=>{if(shiftDraft){e.preventDefault();e.returnValue="";}});
let matrixSelection=null,matrixDirty=false,tuFilters={},tuDateFilters={},tuDefault="all",tuCompact=false;
try{
  const prefs=JSON.parse(localStorage.getItem(tuSettingsKey)||"{}");
  if(["all","review","approved","delivered"].includes(prefs.default))tuDefault=prefs.default;
  tuCompact=prefs.compact===true;
}catch{}
function allowMatrixLeave(){return !matrixDirty||confirm("Несохранённые правки будут потеряны. Продолжить?");}
const views=["history","manager","stocks"];
const tabs={history:["Мои заказы",""],manager:["Новый заказ",""],
  stocks:["Остатки",""],
  queue:["Заказы поставщикам","Нажми на поставщика, чтобы открыть общий бланк поставки."],
  dates:["Сводная по датам","Выбери дату поставки и открой бланк."],
  tu_settings:["Настройки",""],
  routing:["Поставщики по ресторанам","Назначь поставщика для новых заказов ресторанов своей территории."],
  supplier:["Заказы поставщика","Здесь только утверждённые заявки по твоему ключу."],
  setup:["Поставщики","Компании, которым рестораны отправляют заказы."],
  products:["Товары","Выбери компанию и настрой товары в её бланке."],
  templates:["Бланки","Шаблоны Excel отдельно от компаний, которые ими пользуются."]};
function el(tag, words, className){const n=document.createElement(tag);if(words!==undefined)n.textContent=words;if(className)n.className=className;return n}
const navLabels={history:"Мои заказы",manager:"Новый заказ",stocks:"Остатки",
  queue:"Заказы территории",territory:"Сводная территории",routing:"Поставщики по ресторанам",setup:"Поставщики",templates:"Бланки Excel"};
const opsTitles={queue:"Заказы",dates:"Сводная по датам",tu_settings:"Настройки",routing:"По ресторанам",setup:"Поставщики",templates:"Бланки Excel",products:"Товары"};
const navIcons={history:"M5 5h14v14H5z M8 9h8 M8 12h8 M8 15h5",
                queue:"M5 5h14v14H5z M8 10l2 2 4-4 M8 16h8",territory:"M5 5h14v14H5z M8 15v-3 M12 15v-6 M16 15v-8",
                routing:"M6 4v16 M18 4v16 M6 8h12 M6 16h12",setup:"M4 10v10h16V10 M3 10l2-6h14l2 6 M10 20v-6h4v6",
                edit:"M4 20l5-1 11-11-4-4L5 15z M13 7l4 4",templates:"M4 4h16v16H4z M4 10h16 M4 15h16 M10 4v16",
                approve:"M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18 M12 7v5l3 2",
                delivered:"M21 3 3 10l7 3 3 7 8-17 M10 13l11-10",
                search:"M10 4a6 6 0 1 0 0 12 6 6 0 0 0 0-12m5 11 5 5",
                close:"M6 6l12 12M18 6 6 18", back:"M19 12H5m7-7-7 7 7 7", tick:"M5 12l4 4L19 6",
                manager:"M12 5v14 M5 12h14",open:"M9 6l6 6-6 6",stocks:"M4 8l8 -4 8 4v9l-8 4 -8 -4z M4 8l8 4 8 -4 M12 12v9"};
const historyStatus={
  submitted:["На согласовании","Ожидает утверждения ТУ","waiting"],
  approved:["Одобрен","Ещё не отправлен поставщику","approved"],
  sent:["Отправлен поставщику","Отправка подтверждена ТУ","sent"],
  shared:["Доступен поставщику","Опубликован в кабинете поставщика","sent"],
  not_needed:["Заказ не нужен","","neutral"],
  cancelled:["Отменён ТУ","Не входит в актуальный заказ","neutral"],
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
  restoreOrderFeedback();
  loadSeq++;shiftDraft=false;productSupplier=null; token=""; model=null; mode=null; selection=null; historySelection=null;queueStatus=tuDefault;matrixSelection=null;matrixDirty=false;tuFilters={};tuDateFilters={};companiesArchive=false;companyFocus=null;routeTemplate=null;
  document.body.classList.remove("ops-shell","mobile-shift-shell","mobile-shift-form","desktop-orders-work");if($("orders-dialog").open)$("orders-dialog").close();
  sessionStorage.removeItem("wokker_orders_session");$("workspace").hidden=true;$("logout").hidden=true;$("login").hidden=false;
  $("role").textContent="";panel.replaceChildren();$("modes").replaceChildren();$("restaurant-nav").replaceChildren();
}
function loginTab(v){
  $("staff-login").hidden=v;$("vendor-login").hidden=!v;$("login-error").textContent="";
  for(const [id,on] of [["staff-tab",!v],["vendor-tab",v]]){$(id).classList.toggle("selected",on);$(id).setAttribute("aria-pressed",on)}
}
$("staff-tab").onclick=()=>loginTab(false);$("vendor-tab").onclick=()=>loginTab(true);
$("logout").onclick=async()=>{if(pending||loginPending||!allowDraftLeave())return;try{if(!token.startsWith("order_"))await request("/api/auth/logout",{})}catch{}reset()};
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
  model=await api("setup");queueStatus=tuDefault;
  if(!PILOT)sessionStorage.setItem("wokker_orders_session",token);$("date").value=model.today;
  $("login").hidden=true;$("workspace").hidden=false;$("logout").hidden=PILOT;
  $("restaurant").replaceChildren(...model.restaurants.map(x=>option(x.key,x.name)));
  suppliers();
  const available=[...(model.restaurants.length?["history"]:[]),...(model.territory.length?["queue","dates","tu_settings"]:[]),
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
    btns.push(el("p","Рабочее место ТУ","ops-navcap"));
    nav("queue");nav("dates",null,null,"territory");nav("tu_settings",null,null,"templates");
  }
  if(model.configure){
    btns.push(el("p","Настройки","ops-navcap"));
    nav("setup");nav("templates");nav("products",null,null,"stocks");
  }
  if(model.configure)nav("routing");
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
  if(!allowMatrixLeave()||!allowDraftLeave())return;
  shiftDraft=false;matrixSelection=null;matrixDirty=false;
  if(next!=="manager"){historySelection=null;suppliers();}
  mode=next;
  const restaurantView=views.includes(next), operational=!restaurantView&&next!=="supplier";
  document.body.classList.toggle("ops-shell",operational);
  document.body.classList.toggle("desktop-orders-work",next==="queue"||next==="dates");
  document.body.classList.toggle("mobile-shift-shell",MOBILE_PORTAL&&restaurantView);
  document.body.classList.toggle("mobile-shift-form",MOBILE_PORTAL&&next==="manager");
  $("workspace").classList.toggle("ops-workspace",operational);
  $("workspace").classList.toggle("products-mode",next==="products");
  $("workspace").classList.toggle("shift-workspace",restaurantView);
  $("heading-action").replaceChildren();
  $("order-side").hidden=next==="supplier";
  $("restaurant-nav").hidden=!restaurantView && !model.restaurants.length;
  $("sidebar-place").hidden=!restaurantView;
  $("workspace").classList.toggle("restaurant-workspace",next!=="supplier");
  $("role").textContent={history:MOBILE_PORTAL?"Управляющий смены":"Заказы ресторана",manager:"Заказы ресторана",stocks:"Заказы ресторана",dates:"Закупки территории",tu_settings:"Закупки территории",
    queue:"Закупки территории",supplier:"Поставщик",setup:"Настройки заказов",templates:"Настройки заказов",products:"Администрирование заказов",routing:"Настройки заказов"}[next];
  $("heading").textContent=tabs[next][0];
  $("lead").textContent=next==="routing"&&model.configure?"Назначь поставщика для новых заказов выбранных ресторанов.":tabs[next][1];
  $("lead").hidden=!tabs[next][1];
  $("filters").hidden=next!=="supplier";
  $("restaurant-field").hidden=true;
  for(const b of $("restaurant-nav").children){if(b.dataset.view===next)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");}
  for(const b of $("modes").children){const on=b.dataset.mode===next&&(!b.dataset.queue||b.dataset.queue===queueStatus);if(on)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");}
  if(next==="queue"||next==="dates")renderDesktopOrderNav(next);
  if(MOBILE_PORTAL&&restaurantView){
    window.scrollTo(0,0);
    $("heading").tabIndex=-1;$("heading").focus({preventScroll:true});
  }
  await load();
}
function renderDesktopOrderNav(view){
  const advanced=el("details",undefined,"order-work-more"), controls=el("div");
  advanced.append(el("summary","Другие разделы"),controls);
  const primary=[];
  const legacyRestaurantNav=$("restaurant-nav");
  const restaurantEntries=legacyRestaurantNav.hidden?[]:[...legacyRestaurantNav.querySelectorAll("button[data-view]")];
  for(const entry of [...$("modes").querySelectorAll("button[data-mode]"),...restaurantEntries]){
    const next=entry.dataset.mode;
    const clone=entry.cloneNode(true);
    delete clone.dataset.mode;delete clone.dataset.view;
    clone.onclick=()=>{advanced.open=false;entry.click();};
    if(next===view)clone.setAttribute("aria-current","page");
    if(["queue","dates","tu_settings"].includes(next))primary.push(clone);else controls.append(clone);
  }
  workNav.replaceChildren(...primary);
  if(controls.children.length)workNav.append(advanced);
}
function statusCard(s){const c=el("div",undefined,"card");c.append(el("p",s,"muted"));return c}
function empty(s){panel.append(statusCard(s))}
function current(){
  const d={supplier:Number($("supplier").value),date:$("date").value};
  if(mode==="manager"){
    d.restaurant=$("restaurant").value;
    if(historySelection?.batch)d.batch=historySelection.batch;
  }
  return d;
}
$("filters").onsubmit=e=>{e.preventDefault();if(!pending)load()};
for(const id of ["supplier","date","restaurant"])$(id).onchange=()=>{
  if(pending){for(const [id,key] of [["supplier","supplier"],["date","date"],["restaurant","restaurant"]])if(selection?.[key])$(id).value=selection[key];return;}
  if(id!=="supplier")historySelection=null;
  if($("filters").reportValidity())load();else{loadSeq++;panel.replaceChildren()}
};
async function load(clear=true){
  restoreOrderFeedback();
  refreshMatrixUnits=null;
  const seq=++loadSeq;selection=current();const selected=selection;const view=mode;
  $("heading-action").replaceChildren();
  $("error").textContent="";if(clear)msg("");panel.replaceChildren();
  if(view==="setup"){setupPanel();return}
  if(view==="templates"){templateControls(seq);return}
  if(view==="products"){await productsPanel(seq);return}
  if(view==="queue"||view==="dates"){
    $("heading").textContent=tabs[view][0];$("role").textContent="Закупки территории";$("lead").hidden=false;
    await queuePanel(seq,view==="dates");return;
  }
  if(view==="tu_settings"){tuSettings();return}
  if(view==="routing"){await routePanel(seq);return}
  if(view==="history"){await historyPanel(seq);return}
  if(view==="stocks"){
    const c=el("div",undefined,"card orders-empty");c.append(icon("stocks"),el("h2","Остатки появятся позже"));
    panel.append(c);return;
  }
  if(!selected.date)return;
  panel.append(statusCard("Загружаем…"));
  try{
    if(!selected.supplier){panel.replaceChildren();empty("Пока нет доступных поставщиков.");return}
    const data=await api({manager:"form",supplier:"supplier"}[view],selected);
    if(seq!==loadSeq)return;panel.replaceChildren();
    if(view==="manager")managerPanel(data,selected);
    else supplierPanel(data,selected);
  }catch(e){if(seq!==loadSeq)return;panel.replaceChildren();err(e)}
}
const deliveryFormat=new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"});
function allowDraftLeave(){return !shiftDraft||confirm("Количества в этом бланке не сохранены. Выйти без сохранения?");}
function newOrder(){
  if(pending||!model.restaurants.length)return;
  const mobile=MOBILE_PORTAL, multi=model.restaurants.length>1;
  const {dialog,body,footer,heading}=dialogOpen("Новый заказ",null,mobile?"shift":null);
  const restaurant=labeled("select","Ресторан"), supplier=labeled("select","Поставщик"), date=labeled("input","Дата поставки");
  restaurant.append(...model.restaurants.map(x=>option(x.key,x.name)));
  if(model.restaurants.some(x=>x.key===$("restaurant").value))restaurant.value=$("restaurant").value;
  date.type="date";date.required=true;date.min=model.today;date.value=mode==="manager"&&selection?.date>=model.today?selection.date:model.today;
  supplier.required=true;
  const form=el("form",undefined,"shift-picker-fields"), note=el("p",undefined,"muted shift-picker-note");
  note.setAttribute("role","status");
  const placeName=el("strong"), placeRow=el("div",undefined,"mobile-shift-place");
  const picker=el("div",undefined,"mobile-shift-restaurant-picker");
  if(mobile){
    const placeCopy=el("div",undefined,"mobile-shift-place-copy");
    placeCopy.append(el("span","Ресторан","muted"),placeName);
    placeRow.append(placeCopy);
    if(multi)placeRow.append(button("Изменить",showRestaurants,"bare"));
    form.append(placeRow);
    const list=el("div",undefined,"mobile-shift-restaurant-list");
    for(const entry of model.restaurants){
      const choice=button(entry.name,()=>showFields(entry.key),"mobile-shift-restaurant-choice");
      choice.append(el("span",undefined,"mobile-shift-radio"));choice.lastElementChild.setAttribute("aria-hidden","true");list.append(choice);
    }
    picker.append(el("p","Только закреплённые за тобой точки","muted"),list,
      el("p","После выбора откроются дата и поставщик.","muted"));
    picker.hidden=true;if(multi)body.append(picker);
    footer.replaceChildren();
  }else{
    form.append(multi?field("Ресторан",restaurant):el("p",model.restaurants[0].name,"shift-picker-place"));
  }
  let dateControl=date, dateFace=null;
  if(mobile){
    date.lang="ru";
    dateControl=el("span",undefined,"mobile-shift-date-control");
    dateFace=el("span",undefined,"mobile-shift-date-face");dateFace.setAttribute("aria-hidden","true");
    dateControl.append(date,dateFace);
  }
  form.append(field("Дата поставки",dateControl),field("Поставщик",supplier),note);
  body.append(form);
  const create=button(mobile?"Открыть бланк":"Создать",()=>form.requestSubmit(),"primary");footer.append(create);
  let requestID=0, eligibleIds=new Set(), allowedPair=null;
  function resetSupplier(){
    requestID++;eligibleIds=new Set();allowedPair=null;
    supplier.replaceChildren(option("","Выбрать поставщика"));supplier.disabled=true;create.disabled=true;note.textContent="";
  }
  function showRestaurants(){
    resetSupplier();
    heading.textContent="Выбрать ресторан";
    form.hidden=true;footer.hidden=true;picker.hidden=false;
    heading.tabIndex=-1;heading.focus({preventScroll:true});
  }
  function showFields(key){
    const entry=model.restaurants.find(r=>r.key===key);
    if(!entry)return;
    restaurant.value=entry.key;placeName.textContent=entry.name;
    heading.textContent="Новый заказ";
    picker.hidden=true;form.hidden=false;footer.hidden=false;
    heading.tabIndex=-1;heading.focus({preventScroll:true});
    void refresh();
  }
  async function refresh(){
    resetSupplier();
    const seq=requestID, pair={restaurant:restaurant.value,date:date.value};
    if(dateFace)dateFace.textContent=pair.date?(pair.date.slice(0,4)===model.today.slice(0,4)?compactDate:deliveryFormat).format(new Date(pair.date+"T00:00:00Z")):"Выбрать дату";
    if(form.hidden||!pair.restaurant||!pair.date||!date.validity.valid)return;
    note.textContent="Загружаем поставщиков…";
    try{
      const data=await api("supplier_choices",{...pair,detail:true});
      if(!dialog.open||!form.isConnected||form.hidden||seq!==requestID)return;
      const eligible=data.available??model.suppliers.filter(x=>!x.archived&&data.ids.includes(x.id)
        &&!data.locked.some(row=>row.supplier===x.id));
      eligibleIds=new Set(eligible.map(x=>String(x.id)));allowedPair=pair;
      supplier.append(...eligible.map(x=>option(x.id,x.name)));supplier.disabled=!eligible.length;
      note.textContent=eligible.length?(mobile&&multi?"Показаны поставщики для выбранного ресторана.":""):
        data.locked.length?"На эту дату нет новых бланков. Переданные заказы есть в «Моих заказах».":"Нет доступных поставщиков на эту дату.";
    }catch(e){if(dialog.open&&form.isConnected&&!form.hidden&&seq===requestID)note.textContent=e.message;}
  }
  restaurant.onchange=date.onchange=refresh;
  supplier.onchange=()=>{create.disabled=!eligibleIds.has(supplier.value);};
  form.onsubmit=e=>{
    e.preventDefault();
    if(form.hidden||create.disabled||supplier.disabled||!form.reportValidity()||!eligibleIds.has(supplier.value)
       ||allowedPair?.restaurant!==restaurant.value||allowedPair?.date!==date.value||!allowDraftLeave())return;
    historySelection=null;shiftDraft=false;
    const id=Number(supplier.value), fresh={id,name:supplier.selectedOptions[0].textContent,archived:false};
    const known=model.suppliers.find(x=>x.id===id);
    if(known)Object.assign(known,fresh);else model.suppliers.push(fresh);
    suppliers();$("supplier").value=supplier.value;$("restaurant").value=restaurant.value;$("date").value=date.value;
    dialog.close();switchMode("manager");
  };
  if(mobile&&multi&&mode!=="manager")showRestaurants();
  else if(mobile)showFields(restaurant.value);
  else void refresh();
}
async function historyPanel(seq){
  const cta=button("Создать заказ",newOrder,"primary shift-create");
  cta.prepend(icon("manager"));$("heading-action").replaceChildren(cta);
  const assigned=model.restaurants.length;
  $("lead").textContent=MOBILE_PORTAL?(assigned===1?model.restaurants[0].name:"Закреплённые рестораны: "+assigned):
    assigned===1?"Ресторан · "+model.restaurants[0].name:"Заказы закреплённых ресторанов";
  $("lead").hidden=false;
  const body=el("div",undefined,"card history-card");
  body.append(el("p","Загружаем заказы…","muted history-loading"));panel.append(body);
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
        if(MOBILE_PORTAL)body.append(header,list);else body.append(header,columns,list);
      }
      for(const row of data.orders){
        const item=el("li",undefined,"history-row");
        const description=el("div",undefined,"history-description");
        const dateLabel=MOBILE_PORTAL&&row.date.slice(0,4)===model.today.slice(0,4)?compactDate:deliveryFormat;
        const date=el("time",dateLabel.format(new Date(row.date+"T00:00:00Z")),"history-date");date.dateTime=row.date;
        description.append(el("strong",row.supplier_name));
        if(MOBILE_PORTAL){
          const meta=el("span",undefined,"mobile-shift-order-meta");meta.append(date,document.createTextNode(" · "+(row.restaurant_name||model.restaurants.find(r=>r.key===row.restaurant)?.name||"Ресторан")));
          description.append(meta);
        }else description.append(el("span",(model.restaurants.length>1?row.restaurant_name+" · ":"")+"Позиций: "+row.positions,"sub"));
        const [label,detail,tone]=historyStatus[row.status];
        const state=el("div",undefined,"history-state");
        const compactLabel=({sent:"Отправлен"})[row.status]||label;
        state.append(el("span",MOBILE_PORTAL?compactLabel:label,"state-chip "+tone));if(row.created_by_territory)state.append(el("span","Заказ от ТУ","sub"));if(detail&&!MOBILE_PORTAL)state.append(el("span",detail,"sub"));
        const open=button("",()=>{
          if(pending)return;
          if(!allowDraftLeave())return;
          if(!model.suppliers.some(x=>x.id===row.supplier)){err(Error("Поставщик недоступен."));return}
          shiftDraft=false;suppliers();historySelection=row;$("supplier").value=row.supplier;$("restaurant").value=row.restaurant;$("date").value=row.date;
          switchMode("manager");
        });
        open.classList.add("history-open");open.append(icon("open"));
        open.setAttribute("aria-label","Открыть заказ: "+row.supplier_name+", "+row.date+(model.restaurants.length>1?", "+row.restaurant_name:""));
        if(!MOBILE_PORTAL)item.append(date);item.append(description,state,open);list.append(item);
      }
      if(data.next_offset!==null){
        const next=button("Показать ещё",()=>page(data.next_offset,next));body.append(next);
      }
    }catch(e){if(seq===loadSeq){if(!offset)body.replaceChildren();err(e);if(more)more.disabled=false;}}
  }
  await page(0);
}
const compactDate=new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"long",timeZone:"UTC"});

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
function tuChoice(items, initial, name){
  const n=labeled("select",name);n.append(option("",initial),...items.map(([v,t])=>option(v,t)));return n;
}
const tuTabs={all:"Все",review:"К согласованию",approved:"К отправке",delivered:"Отправлено"};
function tuBadge(row){
  if(row.status==="cancelled")return statusChip("Отменено","neutral");
  if(row.status==="submitted"){
    if(row.archived)return statusChip("Поставщик в архиве","neutral");
    return row.missing_count?statusChip("Ждём рестораны","waiting"):statusChip("К согласованию","approved");
  }
  return row.status==="approved"?statusChip("К отправке","ready approved"):statusChip(row.status==="sent"?"Отправлен":"Передано","sent");
}
function tuSettings(){
  const card=opsCard("Настройки рабочего места","Меняются только твои фильтры и вид бланка.");
  const queue=labeled("select","Фильтр при открытии заказов");
  queue.append(...Object.entries(tuTabs).map(([v,n])=>option(v,n)));
  queue.value=tuDefault;
  const compact=labeled("input","Компактные строки в бланке");compact.type="checkbox";compact.checked=tuCompact;
  const act=button("Сохранить настройки",()=>{
    tuDefault=queueStatus=queue.value;tuCompact=compact.checked;
    localStorage.setItem(tuSettingsKey,JSON.stringify({default:tuDefault,compact:tuCompact}));
    msg("Настройки сохранены.");
  },"primary");
  const check=el("label",undefined,"check");check.append(compact,el("span","Компактные строки в бланке"));
  const body=el("div",undefined,"tu-settings");body.append(field("Фильтр при открытии заказов",queue),check,act);
  if(model.can_route&&!model.configure)body.append(button("Назначения поставщиков",()=>switchMode("routing")));
  card.append(body);panel.append(card);
}
async function queuePanel(seq,datesView=false){
  if(matrixSelection){await openTerritoryMatrix(seq);return;}
  const layout=el("div",undefined,"tu-desktop-layout");
  const card=el("section",undefined,"ops-card tu-list"),content=el("div",undefined,"ops-list");
  const detail=el("aside",undefined,"ops-card tu-order-detail");
  detail.setAttribute("aria-label","Выбранный бланк");
  let activeKey, previewStamp=0, previewRequest;
  const rowKey=row=>[row.batch,row.supplier,row.date].join(":");
  function open(row){
    if(pending)return;
    matrixSelection={batch:row.batch,supplier:row.supplier,date:row.date,name:row.name,template:row.template_name};
    load();
  }
  async function showSummary(row){
    const stamp=++previewStamp;
    const title=el("h2",row.name), underline=el("p",row.template_name||row.name,"sub");
    const place=el("div",undefined,"tu-detail-date");
    place.append(el("span","Поставка"),el("strong",quickDate(row.date)));
    const replies=el("div",undefined,"tu-detail-replies");
    replies.setAttribute("aria-live","polite");replies.textContent="Загружаем ответы ресторанов…";
    const view=button("Открыть сводную",()=>open(row),"primary");
    const heading=el("div",undefined,"tu-detail-heading");heading.append(title,tuBadge(row));
    detail.replaceChildren(heading,underline,place,replies,view);
    orderMotion(detail);
    try{
      const key=rowKey(row);
      if(previewRequest?.key!==key)previewRequest={key,promise:api("summary",{batch:row.batch,supplier:row.supplier,date:row.date})};
      const data=await previewRequest.promise;
      if(seq!==loadSeq||stamp!==previewStamp)return;
      replies.replaceChildren();
      function group(label,rows,tone){
        if(!rows.length)return;
        const ordered=[...rows].sort((a,b)=>a.name.localeCompare(b.name,"ru"));
        const list=el("ul",undefined,"tu-reply-list "+tone);
        for(const item of ordered){
          const li=el("li");li.append(icon(tone==="waiting"?"approve":tone==="cancelled"?"close":"tick"),el("span",item.name));list.append(li);
        }
        replies.append(el("h3",label+"  "+rows.length,"tu-reply-title "+tone),list);
      }
      group("Не ответили",data.missing,"waiting");
      group("Ответили",data.orders.filter(order=>!order.cancelled),"received");
      group("Отменены",data.orders.filter(order=>order.cancelled),"cancelled");
      if(!replies.children.length)replies.textContent="Ответов пока нет.";
    }catch{
      if(seq===loadSeq&&stamp===previewStamp){previewRequest=null;replies.textContent="Не удалось показать ответы. Открой сводную или выбери бланк повторно.";}
    }
  }
  const filter=labeled("form","Фильтры заказов","tu-filters");
  const search=labeled("input","Поиск поставщика");search.type="search";search.maxLength=100;
  search.placeholder="Поставщик или бланк";
  const supplier=tuChoice(model.suppliers.map(x=>[x.id,x.name]),"Все поставщики","Поставщик");
  const unique=[...new Map(model.suppliers.filter(x=>x.template_id&&x.template_name).map(x=>[x.template_id,x.template_name]))];
  const template=tuChoice(unique,"Все бланки","Бланк");
  const restaurant=tuChoice(model.territory.map(x=>[x.key,x.name]),"Все рестораны","Ресторан");
  const [day,from,to]=["Дата поставки","Поставка с","Поставка по"].map(k=>{const n=labeled("input",k);n.type="date";n.lang="ru";return n;});
  let state=datesView?"all":queueStatus;
  let criteria={...(datesView?tuDateFilters:tuFilters)}, requestNo=0, loading=false, offset=null, list=[];
  search.value=criteria.search||"";supplier.value=criteria.supplier||"";template.value=criteria.template||"";
  restaurant.value=criteria.restaurant||"";from.value=criteria.from_date||"";to.value=criteria.to_date||"";
  day.value=criteria.date||(datesView?model.today:"");
  if(datesView&&!criteria.date)criteria.date=day.value;
  const filterrow=el("div",undefined,"tu-filter-row"), extra=el("div",undefined,"tu-filter-extra");extra.hidden=true;
  const toggle=button("Фильтры",()=>{extra.hidden=!extra.hidden;toggle.setAttribute("aria-expanded",String(!extra.hidden));},"outline tu-filter-toggle");
  toggle.setAttribute("aria-expanded","false");
  const apply=el("button","Найти","outline tu-filter-apply");apply.type="submit";
  const reset=button("Сбросить",()=>{
    for(const n of [search,supplier,template,restaurant,from,to])n.value="";
    if(datesView)day.value=model.today;else{queueStatus=state="all";}
    filter.requestSubmit();
  },"outline tu-filter-reset");
  const statusholder=el("div",undefined,"tu-tabs");
  if(datesView)filterrow.append(field("Дата поставки",day));
  const storeField=field("Ресторан",restaurant);storeField.className="tu-restaurant-field";
  filterrow.append(field("Поиск",search),field("Поставщик",supplier),storeField,toggle,apply,reset);
  extra.append(field("Бланк",template),field("Поставка с",from),field("Поставка по",to));
  filter.append(filterrow,extra);card.append(filter,statusholder,content);
  layout.append(card,detail);panel.append(layout);
  const thumb=el("div",undefined,"tu-queue-footer");card.append(thumb);
  // Keep the existing explicit-search interaction; restaurant selection works like supplier selection.
  restaurant.onchange=()=>filter.requestSubmit();
  function paintTabs(metrics){
    statusholder.hidden=datesView;statusholder.replaceChildren();
    for(const [k,n] of Object.entries(tuTabs)){
      const b=button(n,()=>{if(loading||state===k)return;state=queueStatus=k;page(0);},"tu-tab");
      if(k==="delivered"){b.replaceChildren(el("span","Отправлено","tu-mobile-status-label"),el("span","Передано","tu-desktop-status-label"));}
      b.setAttribute("aria-pressed",String(state===k));
      const count=k==="review"?(metrics?.review_ready??0)+(metrics?.review_waiting??0):k==="approved"?metrics?.approved:null;
      if(Number.isInteger(count))b.append(el("small",count));
      statusholder.append(b);
    }
  }
  function draw(){
    content.replaceChildren();
    detail.hidden=!list.length;thumb.hidden=!list.length;
    if(!list.length){content.append(el("p","По фильтру ничего не найдено.","tu-empty muted"));return;}
    if(!list.some(row=>rowKey(row)===activeKey))activeKey=rowKey(list[0]);
    const picks=[];
    const cols=el("div",undefined,"ops-row-head ops-queue-row");
    for(const [t,css] of [["Поставщик / бланк",""],["Поставка",""],["Ответили","ops-answered"],["Статус",""]])cols.append(el("span",t,css));
    content.append(cols);
    for(const row of list){
      const pick=button("",()=>{
        if(!orderDesktop.matches){open(row);return;}
        activeKey=rowKey(row);
        for(const [b,r] of picks)b.setAttribute("aria-pressed",String(rowKey(r)===activeKey));
        showSummary(row);
      },"ops-row ops-queue-row tu-row");
      pick.ondblclick=()=>{if(orderDesktop.matches)open(row);};
      pick.setAttribute("aria-label","Открыть бланк: "+row.name+", "+row.date+(row.replacement?", повторный заказ":""));
      pick.setAttribute("aria-pressed",String(rowKey(row)===activeKey));picks.push([pick,row]);
      const n=el("div");n.append(el("strong",row.name),el("small",row.replacement?"Повторный заказ":row.template_name||row.name,"sub"));
      const time=el("time",quickDate(row.date),"ops-date");time.dateTime=row.date;
      if(row.date.slice(0,4)!==model.today.slice(0,4))time.textContent=numberDate.format(new Date(row.date+"T00:00:00Z"));
      const answered=el("span",row.archived?row.received:row.received+" из "+row.expected_count,"ops-answered");
      if(row.expected_count>0){
        const meter=el("progress",undefined,"tu-answers-meter");meter.max=row.expected_count;meter.value=row.received;
        meter.classList.toggle("partial",row.missing_count>0);meter.setAttribute("aria-hidden","true");answered.append(meter);
      }
      pick.append(n,time,answered,tuBadge(row),icon("open"));
      content.append(pick);
    }
    if(offset!==null)content.append(button("Показать ещё",()=>page(offset),"outline ops-load-more"));
    thumb.replaceChildren(el("span","Бланков в списке: "+list.length),el("span","Двойной щелчок по строке открывает сводную"));
    if(orderDesktop.matches){const active=list.find(row=>rowKey(row)===activeKey);showSummary(active);orderMotion(content);}
  }
  async function page(start){
    const req=++requestNo;loading=true;apply.disabled=true;
    if(!start){list=[];previewStamp++;previewRequest=null;detail.hidden=true;thumb.hidden=true;content.replaceChildren(el("p","Загружаем заказы…","tu-empty muted"));}
    try{
      const data=await api("territory_queue",{status:state,offset:start,...criteria});
      if(seq!==loadSeq||req!==requestNo)return;
      list.push(...data.orders);offset=data.next_offset;paintTabs(data.metrics);draw();
    }catch(e){if(seq===loadSeq&&req===requestNo){content.replaceChildren();err(e);}}
    finally{if(seq===loadSeq&&req===requestNo){loading=false;apply.disabled=false;}}
  }
  filter.onsubmit=e=>{
    e.preventDefault();$("error").textContent="";
    criteria={search:search.value.trim(),supplier:supplier.value?Number(supplier.value):null,template:template.value?Number(template.value):null,
      restaurant:restaurant.value,from_date:from.value,to_date:to.value,...(datesView?{date:day.value}:{})};
    if(datesView)tuDateFilters=criteria;else tuFilters=criteria;
    page(0);
  };
  if(datesView)day.onchange=()=>filter.requestSubmit();
  supplier.onchange=()=>filter.requestSubmit();
  await page(0);
}
async function openTerritoryMatrix(seq){
  const pick=matrixSelection, args={supplier:pick.supplier,date:pick.date,batch:pick.batch};
  const loading=statusCard("Загружаем общий бланк…");
  loading.classList.add("tu-order-loading");loading.setAttribute("aria-busy","true");
  const skeleton=el("div",undefined,"tu-order-skeleton");
  skeleton.setAttribute("aria-hidden","true");
  for(const count of [6,8]){
    const column=el("div");
    for(let i=0;i<count;i++)column.append(el("span"));
    skeleton.append(column);
  }
  loading.append(skeleton);panel.append(loading);
  try{
    const s=await api("summary",args);if(seq!==loadSeq)return;
    panel.replaceChildren();
    $("heading").textContent=pick.name;
    $("role").textContent=s.replacement?"Повторный заказ":"Общий бланк";
    $("lead").hidden=true;
    territoryMatrix(s,pick,args);
  }catch(e){if(seq===loadSeq){panel.replaceChildren();err(e);panel.append(button("К заказам",()=>{matrixSelection=null;load()}));}}
}
const tuMoney=new Intl.NumberFormat("ru-RU",{style:"currency",currency:"RUB",minimumFractionDigits:0,maximumFractionDigits:2});
const tuNumber=new Intl.NumberFormat("ru-RU",{maximumFractionDigits:3});
function tuParse(v){const [qty,unit=""]=String(v??"").split(" ");return [Number(qty.replace(",","."))||0,unit];}
function tuPrice(value){
  if(value===undefined||value===null||value==="")return null;
  const n=String(value).replace(/[\s\u00a0]/g,"").replace(",",".");
  return /^\d{1,9}(\.\d{1,2})?$/.test(n)?Math.round(Number(n)*100):null;
}
function territoryMatrix(s,pick,args,viewState=null){
  const original=new Map(s.orders.map(o=>[o.key,o]));
  const scope=new Set(model.territory.map(r=>r.key));
  const restaurants=[...s.orders,...s.missing].sort((a,b)=>a.name.localeCompare(b.name,"ru"));
  const memory=new Map(restaurants.map(r=>[r.key,new Map()]));
  const dirty=new Set(), manual=new Set();
  const addable=new Map((s.addable_restaurants||[]).map(r=>[r.key,r]));
  const catalog=s.catalog;
  let editable=!!s.editable;
  const rowsByRestaurant=new Map(),restHeader=new Map();
  let selectedRestaurant=null,onlyWaiting=!!viewState?.onlyWaiting;
  let refreshRequired=false;
  const layout=el("div",undefined,"tu-branch-layout");
  const feedback=el("div",undefined,"tu-order-feedback");
  function syncMatrixViewport(){
    renderUnitColumn();
    if(!table.isConnected)return;
    const error=$("error"),notice=$("notice");
    if(orderDesktop.matches){
      if(error.parentElement!==feedback)feedback.append(error,notice);
    }else restoreOrderFeedback();
  }
  const side=el("aside",undefined,"ops-card tu-branch-side");
  side.setAttribute("aria-label","Рестораны бланка");
  const sideTop=el("div",undefined,"tu-branch-side-head");
  const sideRows=el("div",undefined,"tu-branch-rows");sideRows.tabIndex=0;
  sideRows.setAttribute("aria-label","Список ресторанов");
  const sideFooter=el("p","Выбери ресторан, чтобы открыть его бланк.","tu-branch-footer");
  const sideTitle=el("div");
  const sideCount=el("small",undefined,"muted");
  sideTitle.append(el("h2","Рестораны"),sideCount);
  const scopeTabs=el("div",undefined,"tu-branch-tabs");
  const allSites=button("Все",()=>filterRestaurants(false));
  const waitingSites=button("Ждём",()=>filterRestaurants(true));
  scopeTabs.append(allSites,waitingSites);
  sideTop.append(sideTitle,scopeTabs);side.append(sideTop,sideRows,sideFooter);
  const detailTitle=el("div",undefined,"tu-branch-detail-head");
  const branchName=el("h2"),branchStatus=el("small",undefined,"muted");
  detailTitle.append(branchName,branchStatus);
  const detailTotal=el("div",undefined,"tu-branch-total");
  const pointMoney=el("strong");detailTotal.append(el("span","Итого по точке:"),pointMoney);
  const ledger=el("div",undefined,"tu-branch-ledger");
  ledger.setAttribute("aria-label","Итоги заказа");
  const netMoney=el("strong"), responses=el("strong"), noResponse=el("strong",undefined,"tu-branch-unanswered");
  function metric(label,value){
    const col=el("div");col.append(el("small",label),typeof value==="string"?el("strong",value):value);return col;
  }
  ledger.append(metric("Сумма заказа",netMoney),metric("Товарных позиций",String(catalog.length)),
      metric("Ответили",responses),metric("Не ответили",noResponse));

  const top=el("div",undefined,"tu-matrix-head");
  const info=el("div",undefined,"tu-context"), actions=el("div",undefined,"tu-actions");
  const title=el("strong",pick.name,"tu-matrix-title");title.setAttribute("aria-hidden","true");
  const back=button("← К заказам",()=>{if(pending||!allowMatrixLeave())return;matrixSelection=null;matrixDirty=false;load()},"plain tu-back");
  let onlyCancelled=s.orders.length>0&&s.orders.every(r=>r.cancelled);
  const state=s.sent?"Отправлен":s.shared?"Передано":onlyCancelled?"Заказы отменены":s.finalized?"К отправке":s.missing.length?"Ждём рестораны":"К согласованию";
  const dateLabel="Поставка "+quickDate(pick.date);
  const date=editable&&(s.movable??s.has_batch)?button(dateLabel,()=>moveDialog(),"outline tu-date"):el("span",dateLabel);
  if(date.tagName==="BUTTON")date.setAttribute("aria-label","Изменить дату поставки: "+quickDate(pick.date));
  const responded=s.orders.filter(order=>!order.cancelled).length;
  const templateName=el("span",pick.template||pick.name);
  if(!pick.template||pick.template===pick.name)templateName.classList.add("tu-branch-mobile-only");
  const stateChip=statusChip(state,s.sent||s.shared?"sent":s.missing.length?"waiting":s.finalized?"ready approved":"approved");
  info.append(templateName,date,
    el("span","Ответили "+responded+" из "+restaurants.length,"tu-branch-mobile-only"),stateChip);
  const label=el("div",undefined,"tu-matrix-label");label.append(title,info);
  top.append(back,label,actions);
  const card=el("section",undefined,"ops-card tu-matrix-card");
  const banner=el("div",undefined,"tu-banner");
  banner.append(el("span",editable?"Количество правится в колонке ресторана. Пусто или 0 убирает позицию.":"Бланк доступен только для просмотра.","muted"));
  const lookup=labeled("input","Найти товар");lookup.type="search";lookup.placeholder="Найти товар";
  const tools=el("div",undefined,"tu-banner-tools");
  if(addable.size&&editable)tools.append(button("+ Добавить ресторан",()=>addRestaurantDialog(),"outline tu-add-restaurant"));
  let cancellable=s.orders.filter(r=>!r.cancelled&&scope.has(r.key));
  const cancel=cancellable.length?button("Отменить заказ",()=>cancelOrderDialog(),"outline tu-cancel-order"):null;
  if(cancel)tools.append(cancel);
  if(catalog.length<=12)lookup.classList.add("tu-branch-desktop-only");
  tools.append(lookup);
  const missingText=el("span","Не ответили: "+s.missing.map(r=>r.name).join(", "),"tu-matrix-missing");missingText.hidden=!s.missing.length;
  tools.prepend(missingText);
  const density=button(tuCompact?"Обычные строки":"Компактные строки",()=>{
    tuCompact=!tuCompact;
    table.classList.toggle("tu-compact",tuCompact);
    density.textContent=tuCompact?"Обычные строки":"Компактные строки";
    density.setAttribute("aria-pressed",String(tuCompact));
    localStorage.setItem(tuSettingsKey,JSON.stringify({default:tuDefault,compact:tuCompact}));
  },"outline tu-density");
  density.setAttribute("aria-pressed",String(tuCompact));tools.append(density);
  banner.append(detailTitle,detailTotal,tools);
  const scroller=labeled("div","Общий бланк: товары и количества по ресторанам","tu-scroller");scroller.tabIndex=0;
  const table=el("table",undefined,"tu-table"+(tuCompact?" tu-compact":""));
  const thead=el("thead"), tr=el("tr");
  const header=(t,css)=>{const n=el("th",t,css);n.scope="col";return n;};
  tr.append(header("Товар","tu-product"),header("Ед.","tu-unit"),header("Цена","tu-price"));
  function restaurantHeader(r){
    const th=header(r.name,"tu-restaurant"), actual=original.get(r.key);
    if(!actual)th.classList.add("tu-no-response");
    th.append(el("small",actual?.cancelled?"Отменён ТУ":actual?(actual.created_by_territory?"Заказ от ТУ":actual.adjusted_at?"Изменено ТУ":"Заказ ресторана"):
      manual.has(r.key)?"Добавлен вручную":"Нет заказа","sub"));
    restHeader.set(r.key,th);
    return th;
  }
  for(const r of restaurants)tr.append(restaurantHeader(r));
  const lastHeader=header("Всего","tu-qty-total");
  const amountHeader=header("Сумма","tu-branch-amount tu-branch-desktop-only");
  tr.append(lastHeader,amountHeader);thead.append(tr);table.append(thead);
  const tb=el("tbody"), foot=el("tfoot"), footerRow=el("tr"), totals=new Map(), rendered=[];
  const totalTitle=el("th","Итого, ₽","tu-product");totalTitle.scope="row";
  const gap=el("td",undefined,"tu-sum-spacer");gap.colSpan=2;
  footerRow.append(totalTitle,gap);
  for(const r of restaurants){const n=el("td");totals.set(r.key,n);footerRow.append(n);}
  const grand=el("td");footerRow.append(grand);foot.append(footerRow);
  const saveBar=el("div",undefined,"tu-save"), summaryText=el("span",undefined,"muted");
  const grandInline=el("strong",undefined,"tu-grand-inline"), totalSummary=el("div",undefined,"tu-total-summary");
  totalSummary.append(el("span","Сумма заказа"),grandInline);
  const amountExists=()=>[...memory.values()].some(m=>[...m.values()].some(x=>tuParse(x.input.value)[0]>0));
  const save=button("Сохранить правки",()=>saveChanges(),"primary"); save.hidden=true;
  const saveTop=button("Проверить правки",()=>reviewChanges(),"primary tu-branch-desktop-only");saveTop.hidden=true;
  const statusText=el("div",undefined,"tu-branch-hint");
  statusText.append(el("span",catalog.length+" позиций"),el("span","Нажми на товар, чтобы увидеть количество по всем ресторанам."));
  saveBar.append(summaryText,totalSummary,save);
  function replyState(r){
    const order=original.get(r.key);
    if(order?.cancelled)return ["Отменён","neutral"];
    if(!order&&!manual.has(r.key))return ["Нет ответа","waiting"];
    if(!order)return ["Не сохранён","neutral"];
    if(order.created_by_territory)return ["Внесено ТУ","neutral"];
    return ["Ответил","received"];
  }
  function filterRestaurants(waiting){
    onlyWaiting=waiting;
    drawRestaurants();
    if(!selectedRestaurant)return;
    const listed=rowsByRestaurant.get(selectedRestaurant.key);
    (listed||rowsByRestaurant.values().next().value||allSites).focus({preventScroll:true});
  }
  function drawRestaurants(){
    const n=restaurants.filter(r=>replyState(r)[1]==="received").length;
    const outstanding=restaurants.filter(r=>replyState(r)[1]==="waiting");
    responses.textContent=n+" из "+restaurants.length+" ресторанов";
    sideCount.textContent="Ответили "+n+" из "+restaurants.length;
    noResponse.textContent=outstanding.map(r=>r.name).join(", ")||"Все ответили";
    noResponse.classList.toggle("has-missing",!!outstanding.length);
    allSites.setAttribute("aria-pressed",String(!onlyWaiting));
    waitingSites.setAttribute("aria-pressed",String(onlyWaiting));
    rowsByRestaurant.clear();sideRows.replaceChildren();
    for(const r of onlyWaiting?outstanding:restaurants){
      const [text,tone]=replyState(r);
      const b=button("",()=>{if(!pending)selectRestaurant(r);},"tu-branch-site");
      b.setAttribute("aria-label",r.name+" · "+text);
      b.append(el("strong",r.name),el("small",text,"tu-branch-reply "+tone));
      rowsByRestaurant.set(r.key,b);sideRows.append(b);
    }
    const shown=onlyWaiting?outstanding:restaurants;
    if(!shown.length)sideRows.append(el("p",onlyWaiting?"Ожидающих ответа нет.":"В бланке пока нет ресторанов.","tu-branch-footer"));
    if(!selectedRestaurant||!shown.some(r=>r.key===selectedRestaurant.key)){
      if(shown.length)selectRestaurant(shown.find(r=>r.key===pick.branchKey)||shown.find(r=>replyState(r)[1]==="received")||shown[0]);
    }else selectRestaurant(selectedRestaurant,false);
  }
  function selectRestaurant(r,resetScroll=true){
    if(!memory.has(r.key))return;
    const changed=selectedRestaurant&&selectedRestaurant.key!==r.key;
    selectedRestaurant=r;pick.branchKey=r.key;
    for(const [key,b] of rowsByRestaurant)b.setAttribute("aria-pressed",String(key===r.key));
    for(const [key,head] of restHeader)head.classList.toggle("tu-branch-active",key===r.key);
    for(const entry of rendered)for(const rec of entry.records)rec.cell.classList.toggle("tu-branch-active",rec.key===r.key);
    const [text,tone]=replyState(r);
    branchName.textContent=r.name;
    branchStatus.textContent=(!scope.has(r.key)?"Вне текущей территории · только просмотр":tone==="waiting"?"Ресторан ещё не ответил":tone==="neutral"?text:editable?"Бланк ресторана · количество можно изменить":"Бланк ресторана · только просмотр");
    if(resetScroll&&orderDesktop.matches)scroller.scrollTop=0;
    renderUnitColumn();
    if(changed){
      desktopOrderAnimations.get(pointMoney)?.cancel();
      for(const entry of rendered)desktopOrderAnimations.get(entry.amount)?.cancel();
    }
    showBranchSums();
    if(changed)orderMotion(tb);
  }
  function renderUnitColumn(){
    if(!table.isConnected)return;
    for(const entry of rendered){
      const next=orderDesktop.matches&&selectedRestaurant
        ?memory.get(selectedRestaurant.key)?.get(entry.item.sku):null;
      // Move the existing control, so switching restaurant or viewport keeps edits.
      const current=entry.unitControl;
      if(current&&current!==next)current.cell.append(current.select);
      if(next?.select&&current!==next)entry.unitCell.append(next.select);
      entry.unitControl=next?.select?next:null;
      entry.unitLabel.hidden=!!entry.unitControl;
    }
  }
  function lineSum(rec){
    const q=tuParse(rec.input.value)[0];
    if(!q)return 0;
    return rec.price===null||rec.select?.value&&rec.select.value!==rec.item.unit?null:Math.round(q*rec.price);
  }
  function showBranchSums(highlight=false){
    updateOrderAmount(netMoney,grand.textContent,highlight);
    if(!selectedRestaurant)return;
    const key=selectedRestaurant.key,order=original.get(key);
    updateOrderAmount(pointMoney,!order&&!manual.has(key)&&!dirty.has(key)?"Нет ответа":totals.get(key).textContent,highlight);
    for(const entry of rendered){
      const rec=memory.get(key).get(entry.item.sku), amount=lineSum(rec);
      updateOrderAmount(entry.amount,(!order&&!manual.has(key)&&!rec.input.value)||order?.cancelled?"—":amount===null?"Нет цены":tuMoney.format(amount/100),highlight);
    }
  }
  function showProduct(visible){
    if(pending)return;
    const {dialog,body,footer}=dialogOpen(visible.item.name,"По всем ресторанам бланка");
    const box=el("div",undefined,"tu-product-breakdown");
    box.append(el("p","Всего: "+visible.rowTotal.textContent+(visible.item.unit?" · "+visible.item.unit:""),"muted"));
    const list=el("table"),head=el("thead"),row=el("tr");
    row.append(header("Ресторан",""),header("Ед.",""),header("Кол-во",""));head.append(row);
    const data=el("tbody");
    for(const r of restaurants){
      const rec=memory.get(r.key).get(visible.item.sku), current=original.get(r.key);
      const tr=el("tr"), waiting=!current&&!manual.has(r.key)&&!rec.input.value;
      tr.append(el("td",r.name),el("td",rec.select?.value||visible.item.unit||"—"),
        el("td",current?.cancelled?"Отменён":waiting?"Нет ответа":rec.input.value||"0"));
      data.append(tr);
    }
    list.append(head,data);box.append(list);body.append(box);
    footer.append(button("Закрыть",()=>dialog.close()));
  }
  function read(record){
    return record.input.value.trim()+(record.select?.value&&record.input.value.trim()?" "+record.select.value:"");
  }
  function valuesFor(key){
    const m=memory.get(key), obj=Object.create(null);
    for(const [sku,rec] of m){if(tuParse(rec.input.value)[0]>0)obj[sku]=read(rec);}
    return obj;
  }
  function updateDirty(key){
    const now=valuesFor(key), before=original.get(key)?.quantities||{};
    const keys=new Set([...Object.keys(now),...Object.keys(before)]);
    if([...keys].some(k=>{
      const a=tuParse(now[k]),b=tuParse(before[k]);return a[0]!==b[0]||a[1]!==b[1];
    })||[...memory.get(key).values()].some(({input})=>!input.validity.valid))dirty.add(key);else dirty.delete(key);
    matrixDirty=!!dirty.size;
    save.hidden=!matrixDirty;saveTop.hidden=!matrixDirty;
    summaryText.textContent=matrixDirty?"Есть несохранённые правки.":editable?(s.finalized?"Правка вернёт бланк на согласование.":"Заказы ресторанов сохранены."):"";
    approve.disabled=refreshRequired||!editable||s.finalized||matrixDirty||!amountExists();
    send.disabled=refreshRequired||!s.finalized||s.sent||s.shared||!editable||matrixDirty;
    excel.disabled=refreshRequired||!s.finalized||matrixDirty;
    if(cancel){cancel.disabled=refreshRequired||matrixDirty;cancel.title=matrixDirty?"Сначала сохрани правки":"";}
  }
  function updateTotals(highlight=false){
    let all=0, unknown=0;
    for(const r of restaurants){
      let sum=0, missing=0;
      for(const rec of memory.get(r.key).values()){
        const [q]=tuParse(rec.input.value);if(!q)continue;
        if(rec.price===null||rec.select?.value&&rec.select.value!==rec.item.unit){missing++;continue;}
        sum+=Math.round(q*rec.price);
      }
      totals.get(r.key).textContent=missing&&!sum?"Нет цены":tuMoney.format(sum/100)+(missing?" + н/д":"");
      unknown+=missing;all+=sum;
    }
    grand.textContent=unknown&&!all?"Нет цены":tuMoney.format(all/100)+(unknown?" + н/д":"");
    grandInline.textContent=grand.textContent;
    grand.title=unknown?"Без позиций с неизвестной ценой или другой единицей":"Общая сумма";
    for(const {rowTotal,records,item} of rendered){
      const groups=new Map();
      for(const rec of records){const [q]=tuParse(rec.input.value);const u=rec.select?.value||item.unit;if(q)groups.set(u,(groups.get(u)||0)+q);}
      rowTotal.textContent=[...groups].map(([u,n])=>tuNumber.format(n)+(groups.size>1&&u?" "+u:"")).join(" + ")||"—";
    }
    showBranchSums(highlight);
  }
  for(const item of catalog){
    const row=el("tr"), name=el("th",undefined,"tu-product"), value=tuPrice(item.price);name.scope="row";
    const plainName=el("span",item.name,"tu-branch-mobile-only");
    const productLink=button(item.name,()=>showProduct(entry),"tu-product-link tu-branch-desktop-only");
    productLink.setAttribute("aria-label",item.name+" — по ресторанам");
    name.append(plainName,productLink);
    name.append(el("small",value===null?(item.unit||"Ед. не указана"):tuMoney.format(value/100)+(item.unit?" / "+item.unit:""),"tu-mobile-price sub"));
    if(item.blocked)name.append(el("small","Временно заблокирован","blocked-label"));
    const unitCell=el("td",undefined,"tu-unit"),unitLabel=el("span",item.unit||"—");
    unitCell.append(unitLabel);
    row.append(name,unitCell,el("td",value===null?"—":tuMoney.format(value/100),"tu-price"));
    const records=[];
    for(const r of restaurants)row.append(restaurantCell(r,item,value,records));
    const rowTotal=el("td",undefined,"tu-qty-total"),amount=el("td",undefined,"tu-branch-amount tu-branch-desktop-only");
    row.append(rowTotal,amount);tb.append(row);
    const entry={row,records,rowTotal,item,value,amount,unitCell,unitLabel};rendered.push(entry);
  }
  function restaurantCell(r,item,value,records){
    const prior=original.get(r.key)?.quantities[item.sku]||"";
    const [quantity,suffix]=prior.split(" "), cell=el("td",undefined,"tu-quantity");
    const input=labeled("input",item.name+" — "+r.name);
    cell.classList.toggle("tu-no-response",!original.has(r.key)&&!manual.has(r.key));
    input.inputMode="decimal";input.maxLength=10;input.pattern="[0-9]{1,6}([.,][0-9]{1,3})?";input.placeholder="—";input.value=quantity;
    input.readOnly=!editable||!scope.has(r.key)||!!original.get(r.key)?.cancelled||!!item.blocked&&!quantity;
    cell.append(input);
    let select=null;
    if(item.suffixes?.length){
      select=labeled("select","Единица: "+item.name+" — "+r.name);
      select.append(option("",item.unit||"Ед."),...item.suffixes.map(u=>option(u,u)));
      select.value=suffix||"";select.disabled=input.readOnly||!!item.blocked;cell.append(select);
    }
    const rec={input,select,item,price:value,cell,key:r.key};records.push(rec);memory.get(r.key).set(item.sku,rec);
    input.oninput=()=>{updateDirty(r.key);updateTotals(true);};
    if(select)select.onchange=input.oninput;
    return cell;
  }
  function addRestaurantDialog(){
    if(pending||refreshRequired)return;
    const {dialog,body,footer}=dialogOpen("Добавить ресторан",
      "Только в этот бланк и на эту дату. Поставщик в настройках ресторана не изменится.");
    const select=labeled("select","Ресторан");
    select.append(option("","Выбери ресторан"),...[...addable.values()].map(r=>option(r.key,r.name)));
    body.append(field("Ресторан",select),el("p","Заказ появится у ресторана после того, как ты укажешь количество и сохранишь правки.","muted"));
    const add=button("Добавить",()=>{
      const r=addable.get(select.value);
      if(!r)return;
      addable.delete(r.key);manual.add(r.key);restaurants.push(r);memory.set(r.key,new Map());
      tr.insertBefore(restaurantHeader(r),lastHeader);
      const total=el("td");totals.set(r.key,total);footerRow.insertBefore(total,grand);
      for(const {row,records,rowTotal,item,value} of rendered)row.insertBefore(restaurantCell(r,item,value,records),rowTotal);
      onlyWaiting=false;drawRestaurants();selectRestaurant(r);updateTotals();
      dialog.close();
      if(!addable.size)tools.querySelector(".tu-add-restaurant").disabled=true;
      const first=rendered.find(v=>!v.row.hidden&&!memory.get(r.key).get(v.item.sku).input.readOnly);
      first&&memory.get(r.key).get(first.item.sku).input.focus({preventScroll:true});
      if(!orderDesktop.matches)scroller.scrollLeft=scroller.scrollWidth;
    },"primary");
    add.disabled=true;select.onchange=()=>{add.disabled=!select.value;};footer.append(add);select.focus();
  }
  lookup.oninput=()=>{const q=lookup.value.trim().toLocaleLowerCase("ru");for(const v of rendered)v.row.hidden=!!q&&![v.item.name,v.item.article,v.item.sku].some(s=>s?.toLocaleLowerCase("ru").includes(q));};
  function valid(){
    for(const key of dirty)for(const {input,select,item} of memory.get(key).values()){
      input.setCustomValidity(!item.unit&&tuParse(input.value)[0]>0&&!select?.value?"Выбери единицу заказа.":"");
      if(!input.validity.valid){
        const restaurant=restaurants.find(r=>r.key===key);
        if(restaurant&&orderDesktop.matches){onlyWaiting=false;drawRestaurants();selectRestaurant(restaurant);}
        if(input.closest("tr")?.hidden){lookup.value="";lookup.oninput();}
        input.reportValidity();return false;
      }
    }
    return true;
  }
  function reviewChanges(){
    if(pending||refreshRequired||!matrixDirty||!orderDesktop.matches)return;
    const {dialog,body,footer}=dialogOpen("Проверить правки","Изменения по ресторанам. До сохранения можно отменить отдельную правку.");
    const table=el("table"), head=el("thead"), headings=el("tr"), rows=el("tbody");
    for(const label of ["Ресторан и товар","Было","Стало","Действие"])headings.append(header(label,""));
    head.append(headings);table.append(head,rows);body.append(table);
    const commit=button("Сохранить правки",()=>{dialog.close();saveChanges();},"primary");
    footer.append(commit);
    function amountText(quantity,suffix,item){
      return (quantity||"0")+(suffix||item.unit?" "+(suffix||item.unit):"");
    }
    function draw(focusIndex){
      rows.replaceChildren();
      const revertButtons=[];
      for(const r of restaurants){
        if(!dirty.has(r.key))continue;
        for(const [sku,rec] of memory.get(r.key)){
          if(rec.input.readOnly)continue;
          const before=original.get(r.key)?.quantities?.[sku]||"";
          const after=read(rec), a=tuParse(after), b=tuParse(before);
          const invalid=!rec.input.validity.valid;
          if(!invalid&&a[0]===b[0]&&a[1]===b[1])continue;
          const [oldQty,oldSuffix]=String(before).split(" ");
          const row=el("tr"),action=el("td");
          const revert=button("Отменить",()=>{
            const index=revertButtons.indexOf(revert);
            rec.input.value=oldQty;
            rec.input.setCustomValidity("");
            if(rec.select)rec.select.value=oldSuffix||"";
            updateDirty(r.key);updateTotals();
            if(matrixDirty)draw(index);else dialog.close();
          });
          revert.setAttribute("aria-label","Отменить правку: "+r.name+" — "+rec.item.name);
          revertButtons.push(revert);action.append(revert);
          row.append(el("td",r.name+" — "+rec.item.name),el("td",amountText(oldQty,oldSuffix,rec.item)),
            el("td",invalid?"Некорректное количество":amountText(rec.input.value,rec.select?.value,rec.item)),action);
          rows.append(row);
        }
      }
      commit.disabled=!revertButtons.length;
      if(focusIndex!==undefined)(revertButtons[Math.min(focusIndex,revertButtons.length-1)]||commit).focus();
    }
    draw();
  }
  async function saveChanges(){
    if(pending||refreshRequired||!matrixDirty||!valid())return;
    const changes=Object.fromEntries([...dirty].map(key=>[key,valuesFor(key)]));
    const manual_restaurants=[...dirty].filter(key=>manual.has(key));
    await matrixWrite(save,()=>api("matrix_save",{...args,revision:s.revision,changes,manual_restaurants}),
      "Правки сохранены.",result=>result?.ok===true&&Number.isInteger(result.revision));
  }
  function cancelOrderDialog(){
    if(pending||refreshRequired||matrixDirty)return;
    const transmitted=s.sent||s.shared;
    const {dialog,body,footer}=dialogOpen("Отменить заказ ресторана",
      transmitted?"Бланк уже передали. Отмена будет только в WOKKER. Чтобы остановить поставку, свяжись с поставщиком отдельно.":
        "Позиции выбранного ресторана уберутся из сводной. Если ты уже отправил Excel вручную, сообщи поставщику об отмене.");
    const select=tuChoice(cancellable.map(r=>[r.key,r.name]),"Выбери ресторан","Ресторан");
    const warning=el("p",undefined,"error");warning.setAttribute("role","alert");
    body.append(field("Ресторан",select),warning);
    const commit=button(transmitted?"Отменить только в WOKKER":"Подтвердить отмену",()=>dialogSave(commit,warning,dialog,
      ()=>api("cancel_restaurant_order",{...args,restaurant:select.value,revision:s.revision,confirm_dispatched:transmitted}),
      transmitted?"Заказ отменён в WOKKER. Поставщик не уведомлён.":"Заказ ресторана отменён."),"primary");
    commit.disabled=true;select.onchange=()=>{commit.disabled=!select.value;};footer.append(commit);select.focus();
  }
  function moveDialog(){
    if(pending||refreshRequired||!editable||!allowMatrixLeave())return;
    const {dialog,body,footer}=dialogOpen("Изменить дату поставки",
      "Дата изменится во всём бланке. "+(s.finalized?"После этого бланк потребуется согласовать заново.":"Состав заказа не изменится."));
    const input=labeled("input","Новая дата поставки");input.type="date";input.lang="ru";input.required=true;
    input.min=model.today;input.value=pick.date;
    const warning=el("p",undefined,"error");warning.setAttribute("role","alert");body.append(field("Новая дата поставки",input),warning);
    const submit=button("Сохранить дату",()=>{
      if(!input.reportValidity())return;
      dialogSave(submit,warning,dialog,async()=>{
        const result=await api("move_delivery",{...args,revision:s.revision,new_date:input.value});
        matrixSelection={...pick,date:result.date};
        if(mode==="dates")tuDateFilters={...tuDateFilters,date:result.date};
        matrixDirty=false;
      },"Дата поставки сохранена.");
    },"primary");footer.append(submit);input.focus();
  }
  const approve=button("Согласовать",()=>{
    if(pending||refreshRequired||matrixDirty||s.finalized)return;
    const {dialog,body,footer}=dialogOpen("Согласовать бланк?","Поставщик пока не получит этот заказ.");
    const warning=el("p",undefined,"error");warning.setAttribute("role","alert");
    if(s.missing.length)body.append(el("p","Не ответили: "+s.missing.map(r=>r.name).join(", ")+"."));
    if(s.unmapped?.length)body.append(el("p","Рестораны без настроенной колонки будут выгружены отдельно: "+s.unmapped.join(", ")+"."));
    body.append(warning);
    const commit=button("Согласовать",()=>matrixWrite(commit,
      ()=>api("finalize",{...args,revision:s.revision,allow_incomplete:true,allow_unmapped:true,matrix:true}),
      "Бланк согласован.",result=>result?.ok===true&&Number.isInteger(result.revision),{dialog,warning}),"primary");
    footer.append(commit);
  },"primary");
  const send=button("Отметить отправку",()=>matrixWrite(send,()=>api("mark_sent",args),
    "Заказ отмечен как отправленный. WOKKER не отправляет письмо.",result=>result?.ok===true));
  const sendHelp=el("small","Отправь Excel по почте вручную. Кнопка только отмечает отправку в WOKKER.","muted tu-send-help");
  sendHelp.id="manual-dispatch-help";
  top.append(sendHelp);
  send.setAttribute("aria-describedby",sendHelp.id);
  const excel=button("Скачать Excel",()=>mutate(excel,()=>exportFile("export",args),"Excel скачан. Статус не изменился.",false));
  actions.append(saveTop,excel,send,approve);
  function renderApprovalState(){
    sendHelp.hidden=!s.finalized||s.sent||s.shared||!editable;
    send.classList.toggle("tu-action-desktop-hidden",!s.finalized||s.sent||s.shared);
    approve.classList.toggle("tu-action-desktop-hidden",s.finalized);
    approve.disabled=refreshRequired||!editable||s.finalized||matrixDirty||!amountExists();
    send.disabled=refreshRequired||!s.finalized||s.sent||s.shared||!editable||matrixDirty;
    excel.disabled=refreshRequired||!s.finalized||matrixDirty;
    summaryText.textContent=matrixDirty?"Есть несохранённые правки.":(s.sent||s.shared)&&s.orders.some(r=>r.cancelled)?
      "Excel содержит исходный переданный бланк. Поставщик не получает отмену автоматически.":
      s.finalized?"Excel по бланку поставщика, без сумм заказа.":onlyCancelled?"Отменённые заказы остались в истории.":"Excel станет доступен после согласования.";
  }
  // Keep the open form visible and stable while mutations and their read-back run.
  // Never resend an uncertain request until the authoritative revision has been checked.
  const retryRefresh=button("Проверить состояние",()=>refreshAfterWrite());
  retryRefresh.hidden=true;actions.append(retryRefresh);
  let outstandingNotice="", confirmedWrite=false, uncertainState=null, expectedRead=null;
  function readMatches(next){
    return next&&(!expectedRead||(!Number.isInteger(expectedRead.revision)||next.revision>=expectedRead.revision)&&
      (!expectedRead.sent||next.sent===true)&&(!expectedRead.finalized||next.finalized===true));
  }
  function viewSnapshot(){
    return {onlyWaiting,search:lookup.value,scrollTop:scroller.scrollTop,scrollLeft:scroller.scrollLeft,
      listScroll:sideRows.scrollTop,x:window.scrollX,y:window.scrollY,focus:document.activeElement?.getAttribute("aria-label")};
  }
  function blockMatrix(on){
    layout.inert=on;actions.setAttribute("aria-busy",String(on));
    if(date.tagName==="BUTTON")date.disabled=on||!editable;
    back.disabled=on;saveTop.disabled=on||refreshRequired;save.disabled=on||refreshRequired;
    if(on){approve.disabled=send.disabled=excel.disabled=true;}
    else renderApprovalState();
  }
  function reconcile(next,view){
    if(!next||!Array.isArray(next.orders)||!Array.isArray(next.missing)||!Array.isArray(next.catalog)||!Number.isInteger(next.revision))throw Error("Не удалось проверить состояние бланка.");
    const keys=new Set([...next.orders,...next.missing].map(r=>r.key));
    const same=keys.size===restaurants.length&&restaurants.every(r=>keys.has(r.key))&&
      (!!cancel===next.orders.some(o=>!o.cancelled&&scope.has(o.key)))&&
      JSON.stringify(next.catalog)===JSON.stringify(catalog);
    matrixDirty=false;
    if(!same){
      // A server-side catalog or membership change needs a new matrix, but not a
      // new screen: replace only the already-loaded order content once, atomically.
      restoreOrderFeedback();panel.replaceChildren();
      territoryMatrix(next,pick,args,view);return;
    }
    Object.assign(s,next);editable=!!s.editable;onlyCancelled=s.orders.length>0&&s.orders.every(r=>r.cancelled);
    original.clear();for(const o of s.orders)original.set(o.key,o);
    cancellable=s.orders.filter(r=>!r.cancelled&&scope.has(r.key));
    dirty.clear();manual.clear();addable.clear();for(const r of s.addable_restaurants||[])addable.set(r.key,r);
    for(const r of restaurants){
      const o=original.get(r.key),h=restHeader.get(r.key);
      h.classList.toggle("tu-no-response",!o);
      h.querySelector("small").textContent=o?.cancelled?"Отменён ТУ":o?(o.created_by_territory?"Заказ от ТУ":o.adjusted_at?"Изменено ТУ":"Заказ ресторана"):"Нет заказа";
      for(const rec of memory.get(r.key).values()){
        const [q,u]=String(o?.quantities?.[rec.item.sku]||"").split(" ");
        rec.input.value=q;rec.input.setCustomValidity("");rec.cell.classList.toggle("tu-no-response",!o);
        rec.input.readOnly=!editable||!scope.has(r.key)||!!o?.cancelled||!!rec.item.blocked&&!q;
        if(rec.select){rec.select.value=u||"";rec.select.disabled=rec.input.readOnly||!!rec.item.blocked;}
      }
    }
    banner.firstElementChild.textContent=editable?"Количество правится в колонке ресторана. Пусто или 0 убирает позицию.":"Бланк доступен только для просмотра.";
    missingText.textContent="Не ответили: "+s.missing.map(r=>r.name).join(", ");missingText.hidden=!s.missing.length;
    const add=tools.querySelector(".tu-add-restaurant");if(add)add.hidden=!editable||!addable.size;
    if(cancel){cancel.disabled=false;cancel.title="";cancel.hidden=!s.orders.some(o=>!o.cancelled&&scope.has(o.key));}
    stateChip.textContent=s.sent?"Отправлен":s.shared?"Передано":onlyCancelled?"Заказы отменены":s.finalized?"К отправке":s.missing.length?"Ждём рестораны":"К согласованию";
    stateChip.className="state-chip ops-chip "+(s.sent||s.shared?"sent":s.missing.length?"waiting":s.finalized?"ready approved":"approved");
    save.hidden=saveTop.hidden=true;
    drawRestaurants();syncMatrixViewport();updateTotals(true);renderApprovalState();
    scroller.scrollTop=view.scrollTop;scroller.scrollLeft=view.scrollLeft;sideRows.scrollTop=view.listScroll;
    window.scrollTo(view.x,view.y);
    orderMotion(stateChip,"status");
    if(view.focus){const target=[...layout.querySelectorAll("[aria-label]")].find(n=>n.getAttribute("aria-label")===view.focus);target?.focus({preventScroll:true});}
    if(!document.activeElement||document.activeElement===document.body)excel.disabled?back.focus({preventScroll:true}):excel.focus({preventScroll:true});
  }
  async function refreshAfterWrite(){
    if(pending)return;
    pending=true;blockMatrix(true);
    try{
      const next=await api("summary",args);
      if(!readMatches(next))throw Error("Состояние ещё не подтверждено.");
      refreshRequired=false;retryRefresh.hidden=true;
      const unchanged=!confirmedWrite&&uncertainState&&next.revision===uncertainState.revision&&next.sent===uncertainState.sent&&next.finalized===uncertainState.finalized;
      if(!unchanged)reconcile(next,viewSnapshot());
      msg(confirmedWrite?outstandingNotice:"Состояние бланка проверено.");$("error").textContent="";
      confirmedWrite=false;outstandingNotice="";uncertainState=null;expectedRead=null;
    }catch(e){refreshRequired=true;retryRefresh.hidden=false;err(e);}
    finally{pending=false;blockMatrix(false);if(refreshRequired)layout.inert=true;}
  }
  async function matrixWrite(b,write,notice,validResult,{dialog,warning}={}){
    if(pending||refreshRequired)return;
    const view=viewSnapshot(),beforeRevision=s.revision;
    uncertainState={revision:beforeRevision,sent:s.sent,finalized:s.finalized};
    pending=true;b.disabled=true;blockMatrix(true);$("error").textContent="";if(warning)warning.textContent="";
    let acknowledged=false;
    try{
      const result=await write();
      if(!validResult(result))throw Error("Ответ сервера не подтверждает действие.");
      acknowledged=true;confirmedWrite=true;outstandingNotice=notice;
      expectedRead={revision:result.revision,sent:b===send,finalized:!!dialog};
      if(dialog?.open)dialog.close();
      const next=await api("summary",args);
      if(!readMatches(next))throw Error("Состояние ещё не подтверждено.");
      reconcile(next,view);msg(notice);if(dialog&&excel.isConnected)excel.focus({preventScroll:true});confirmedWrite=false;outstandingNotice="";expectedRead=null;
    }catch(e){
      if(!acknowledged){
        // A transport failure can happen after commit. Read only; retry is safe
        // solely if the saved revision and dispatch state have not changed.
        try{
          const next=await api("summary",args);
          if(next.revision===beforeRevision&&next.sent===s.sent&&next.finalized===s.finalized){
            uncertainState=null;if(warning)warning.textContent=e.message;else err(e);
          }else{
            refreshRequired=true;retryRefresh.hidden=false;if(dialog?.open)dialog.close();
            err(Error("Состояние заказа изменилось. Проверь бланк перед повторным действием."));
          }
        }catch{refreshRequired=true;retryRefresh.hidden=false;if(dialog?.open)dialog.close();err(Error("Не удалось проверить результат. Повторная отправка заблокирована."));}
      }else{
        refreshRequired=true;retryRefresh.hidden=false;err(Error("Действие подтверждено сервером, но бланк не обновился. Проверь состояние без повторной отправки."));
      }
    }finally{
      pending=false;b.disabled=false;blockMatrix(false);
      if(refreshRequired){layout.inert=true;retryRefresh.focus({preventScroll:true});}
    }
  }
  renderApprovalState();
  table.append(tb,foot);scroller.append(table);card.append(banner,scroller,statusText,saveBar);
  layout.append(side,card);panel.append(top,ledger,feedback,layout);
  refreshMatrixUnits=syncMatrixViewport;drawRestaurants();syncMatrixViewport();updateTotals();
  if(viewState){
    lookup.value=viewState.search;lookup.oninput();scroller.scrollTop=viewState.scrollTop;scroller.scrollLeft=viewState.scrollLeft;
    sideRows.scrollTop=viewState.listScroll;window.scrollTo(viewState.x,viewState.y);
    const target=[...layout.querySelectorAll("[aria-label]")].find(n=>n.getAttribute("aria-label")===viewState.focus);
    (target||back).focus({preventScroll:true});
  }else orderMotion(layout);
}
const unitLabels={
  к:"коробка",п:"пачка",б:"б · из бланка",шт:"штука",уп:"упаковка",
  "шт.":"штука","штуки":"штука","кг.":"кг","кор":"коробка","кор.":"коробка","короб":"коробка","каробка":"коробка",
  "уп.":"упаковка","упак":"упаковка","упак.":"упаковка","пач":"пачка","пач.":"пачка","пак":"пакет","пак.":"пакет","л.":"литр","л":"литр"
};
function unitName(unit){return unitLabels[unit.trim().toLowerCase()]||unit||"Не указана";}
function items(catalog,values,locked){
  const holder=el("div",undefined,"shift-items"), inputs=new Map();
  for(const item of catalog){
    const row=el("div",undefined,"shift-item"), desc=el("div",undefined,"shift-product");
    const unit=item.unit||"", alt=item.suffixes||[];
    desc.append(el("strong",item.name));
    const meta=[item.article||item.sku,item.price?item.price.replace(".",",")+" ₽":""].filter(Boolean).join(" · ");
    if(meta)desc.append(el("small",meta,"muted"));
    const noUnit=!unit&&!alt.length;
    if(!locked&&(item.blocked||noUnit))desc.append(el("small",item.blocked?"Временно заблокирован":"В бланке не указана единица","shift-blocked"));
    const input=el("input");input.inputMode="decimal";input.maxLength=10;input.pattern="[0-9]{1,6}([.,][0-9]{1,3})?";input.placeholder="0";
    const raw=Object.hasOwn(values,item.sku)?values[item.sku]:"";
    const [amount,suffix=""]=raw.split(" ");
    input.value=amount;input.readOnly=locked||!!item.blocked||noUnit;
    input.setAttribute("aria-label",item.name+(unit?", "+unit:""));
    const controls=el("div",undefined,"shift-quantity");
    let select=null;
    if(alt.length&&!locked){
      select=el("select");select.setAttribute("aria-label","Единица заказа: "+item.name);
      select.append(option("",unit?unitName(unit):"Выбрать"),...alt.map(v=>option(v,unitName(v))));
      select.value=suffix;select.disabled=input.readOnly;controls.append(select);
    }else controls.append(el("span",unitName(suffix||unit),"shift-unit"));
    controls.append(input);
    row.append(desc,controls);holder.append(row);inputs.set(item.sku,{input,select,item,row});
  }
  return {holder, values:()=>Object.fromEntries([...inputs].filter(([,n])=>!n.input.readOnly&&n.input.value.trim()).map(([sku,n])=>
       [sku,n.input.value.trim()+(n.select?.value?" "+n.select.value:"")])),
          valid:()=>{
            for(const {input,select,item,row} of inputs.values()){
              if(input.readOnly)continue;
              input.setCustomValidity(!item.unit&&Number(input.value.replace(",","."))>0&&!select?.value?
                "Выбери единицу для этой позиции.":"");
              if(!input.checkValidity()){row.hidden=false;input.reportValidity();return false;}
            }
            return true;
          }};
}
function searchableCatalog(grid){
  const search=labeled("input","Поиск по названию или коду");search.type="search";search.placeholder="Название или код товара";
  const empty=el("p","Ничего не найдено","muted shift-no-results");empty.hidden=true;
  search.addEventListener("input",()=>{
    const q=search.value.trim().toLocaleLowerCase("ru");let found=false;
    for(const row of grid.holder.children){
      row.hidden=!!q&&!row.firstChild.textContent.toLocaleLowerCase("ru").includes(q);
      found||=!row.hidden;
    }
    empty.hidden=found;
  });
  return {search,empty};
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
function managerPanel(formData,selected){
  const restaurant=model.restaurants.find(r=>r.key===selected.restaurant)?.name||"Ресторан";
  const supplier=model.suppliers.find(r=>r.id===selected.supplier)?.name||"Поставщик";
  const date=deliveryFormat.format(new Date(selected.date+"T00:00:00Z"));
  $("heading").textContent=formData.submitted?"Заказ": "Новый заказ";
  if(MOBILE_PORTAL)$("role").textContent="Управляющий смены";
  $("heading-action").replaceChildren(button("← Мои заказы",()=>switchMode("history")));
  const context=el("section",undefined,"card shift-context");
  if(MOBILE_PORTAL){
    const copy=el("div",undefined,"mobile-shift-context-copy");
    copy.append(el("strong",supplier),el("span",restaurant+" · поставка "+compactDate.format(new Date(selected.date+"T00:00:00Z")),"muted"));
    context.append(copy);
  }else{
    for(const [label,value] of [["Ресторан",restaurant],["Поставщик",supplier],["Дата поставки",date]]){
      const node=el("div");node.append(el("span",label,"muted"),el("strong",value));context.append(node);
    }
  }
  if(!formData.locked)context.append(button("Изменить выбор",newOrder,MOBILE_PORTAL?"bare":"outline"));
  panel.append(context);
  const c=el("section",undefined,"card shift-catalog"),head=el("div",undefined,"shift-catalog-head");
  head.append(el("h2","Позиции заказа"));
  if(MOBILE_PORTAL&&!formData.locked)head.append(el("p","Пусто или 0: позиция не попадёт в заказ.","muted shift-count-hint"));
  if(formData.locked){
    const row=historySelection;
    if(formData.cancelled)head.append(statusChip("Отменён ТУ","neutral"));
    else if(row){const [label,,tone]=historyStatus[row.status];head.append(statusChip(label,tone));}
    else if(formData.submitted)head.append(statusChip("Передан","neutral"));
    else head.append(statusChip(formData.past?"Приём закрыт":"Сводная утверждена","neutral"));
  }
  c.append(head);
  const info=formData.created_by_territory?"Заказ оформил территориальный управляющий":
    formData.adjusted_by_territory?"Заказ скорректировал территориальный управляющий":"";
  if(info)c.append(el("p",info,"muted shift-order-note"));
  if(formData.replacement_of&&!formData.locked)c.append(el("p","Предыдущий заказ отменён. Этот заказ уйдёт на новое согласование.","muted shift-order-note"));
  const catalog=formData.submitted?formData.catalog.filter(i=>Object.hasOwn(formData.quantities,i.sku)):formData.catalog;
  const grid=items(catalog,formData.quantities,formData.locked);
  if(!catalog.length)c.append(el("p",formData.locked?"Нет заказанных позиций.":"Нет доступных позиций. Можно передать «Заказ не нужен».","muted shift-order-note"));
  else{
    if(!formData.locked&&(MOBILE_PORTAL||catalog.length>1)){
      const {search,empty}=searchableCatalog(grid);
      if(MOBILE_PORTAL){search.classList.add("mobile-shift-search");head.append(search);c.append(empty);}
      else c.append(search,empty);
    }
    const cols=el("div",undefined,"shift-col-head"), units=el("div",undefined,"shift-quantity");
    units.append(el("span",MOBILE_PORTAL?"Ед.":"Единица"),el("abbr","Кол-во","shift-amount-label"));units.lastChild.title="Количество";
    cols.append(el("span","Товар"),units);c.append(cols,grid.holder);
  }
  const layout=el("div",undefined,"shift-form-layout");layout.append(c);panel.append(layout);
  if(!formData.locked){
    const actions=el("aside",undefined,"card shift-order-actions"),count=el("strong", "0","shift-position-count");
    if(MOBILE_PORTAL)count.setAttribute("aria-live","polite");
    const tally=el("div",undefined,"shift-tally");tally.append(el("span","Позиций в заказе"),count);
    const prompt=el("p",MOBILE_PORTAL?"Заказ уйдёт на согласование территориальному управляющему.":"После передачи заказ уйдёт на согласование ТУ. Изменить его будет нельзя.","muted");
    const hasQuantity=v=>Number(v.split(" ")[0].replace(",","."))>0;
    const update=e=>{
      if(!e.target.matches("input:not([type=search]),select"))return;
      const q=Object.values(grid.values());shiftDraft=q.some(Boolean);
      if(MOBILE_PORTAL&&e.target.matches("input"))e.target.classList.toggle("shift-filled",e.target.validity.valid&&hasQuantity(e.target.value));
      count.textContent=String(q.filter(hasQuantity).length);
    };
    grid.holder.addEventListener("input",update);grid.holder.addEventListener("change",update);
    const send=async q=>{
      await api("submit",{...selected,version:formData.version,replacement_of:formData.replacement_of,quantities:q});
      shiftDraft=false;await switchMode("history",true);
    };

    let checkBeforeRetry=false;
    function mobileReview(q,noOrder){
      const {dialog,body,footer,heading}=dialogOpen(noOrder?"Заказ не нужен?":"Передать заказ ТУ?",
        restaurant+" · "+supplier+" · "+compactDate.format(new Date(selected.date+"T00:00:00Z")),"shift");
      if(noOrder){
        body.append(el("p",shiftDraft?"Введённые количества не сохранятся.":"Ресторану ничего не нужно на эту дату.","shift-review-note"));
      }else{
        const list=el("ul",undefined,"shift-review-lines");
        for(const item of catalog){
          const raw=q[item.sku];if(!raw||!hasQuantity(raw))continue;
          const [number,suffix]=raw.split(" ",2),row=el("li");
          row.append(el("span",item.name),el("strong",number+" "+(suffix||item.unit||"")));list.append(row);
        }
        body.append(list);
      }
      body.append(el("p",noOrder?"Территориальный управляющий увидит отметку.":
        "После передачи изменить заказ нельзя. Поставщику он напрямую не отправляется.","muted shift-review-note"));
      const feedback=el("p",undefined,"error");feedback.setAttribute("role","alert");body.append(feedback);
      const back=button(noOrder?"Назад":"Вернуться к бланку",()=>{if(!pending)dialog.close()});
      const go=button(noOrder?"Передать отметку":"Передать заказ",async()=>{
        if(pending||checkBeforeRetry||!dialog.open)return;
        pending=true;go.disabled=true;feedback.textContent="";
        try{
          const reply=await api("submit",{...selected,version:formData.version,replacement_of:formData.replacement_of,quantities:q});
          if(!reply?.submitted)throw Error("Не удалось подтвердить передачу заказа.");
          dialog.close();shiftDraft=false;await switchMode("history",true);
          msg(noOrder?"Отметка передана.":"Заказ передан на согласование.");
        }catch(e){
          if(!e.status||e.status===409||e.status>=500){
            checkBeforeRetry=true;submit.textContent="Проверить «Мои заказы»";skip.disabled=true;
            feedback.textContent="Не удалось подтвердить передачу. Проверь «Мои заказы» перед повторной попыткой.";
            go.textContent="Проверить «Мои заказы»";
            go.onclick=checkHistory;
          }else feedback.textContent=e.message;
        }finally{pending=false;go.disabled=false;}
      },"primary");
      footer.replaceChildren(back,go);heading.tabIndex=-1;heading.focus({preventScroll:true});
    }
    function checkHistory(){
      if(pending)return;
      if($("orders-dialog").open)$("orders-dialog").close();
      shiftDraft=false;void switchMode("history",true);
    }
    const submit=button("Передать заказ",()=>{
      if(checkBeforeRetry){checkHistory();return;}
      if(pending||!grid.valid())return;
      const q=grid.values();
      if(!Object.values(q).some(hasQuantity)){err(Error("Введи количество или выбери «Заказ не нужен»."));return;}
      if(MOBILE_PORTAL){mobileReview(q,false);return;}
      if(confirm("Передать заказ территориальному управляющему? После передачи изменить его нельзя."))
        mutate(submit,()=>send(q),"Заказ передан на согласование.",false);
    },"primary");
    const skip=button("Заказ не нужен",()=>{
      if(pending)return;
      if(MOBILE_PORTAL){mobileReview({},true);return;}
      if(confirm(shiftDraft?"Убрать введённые количества и передать, что заказ не нужен?":"Передать, что ресторану ничего не нужно на эту дату?"))
        mutate(skip,()=>send({}),"Отметка передана.",false);
    });
    actions.append(tally,submit,skip,prompt);layout.append(actions);
  }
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
function supplierPanel(rows,selected){
  if(!rows.length){empty("На эту дату утверждённых заказов пока нет.");return}
  for(const row of rows){
    const c=totalCard(row.catalog,row.totals,(row.replacement?"Повторный заказ №":"Утверждённый заказ №")+row.id);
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
function dialogOpen(title,description,kind=null){
  const dialog=$("orders-dialog");
  if(dialog.open)dialog.close();
  dialog.onclose=null;
  if(kind)dialog.dataset.ui=kind;else delete dialog.dataset.ui;
  const head=el("header",undefined,"ops-dialog-head"), heading=el("h2",title);heading.id="orders-dialog-title";
  const x=button("",()=>{if(!pending)dialog.close()},"bare ops-dialog-close");x.setAttribute("aria-label","Закрыть");x.append(icon("close"));
  head.append(heading,x);if(description)head.append(el("p",description,"muted"));
  const body=el("div",undefined,"ops-dialog-body"), footer=el("div",undefined,"ops-dialog-footer");
  dialog.setAttribute("aria-labelledby",heading.id);dialog.replaceChildren(head,body,footer);
  dialog.oncancel=e=>{if(pending)e.preventDefault();};
  footer.append(button("Отмена",()=>{if(!pending)dialog.close()}));
  dialog.showModal();
  if(panel.querySelector(".tu-branch-layout"))orderMotion(dialog);
  return {dialog,body,footer,heading};
}
async function dialogSave(button,error,dialog,fn,notice,refresh=true,onSuccess=null){
  if(pending)return;
  pending=true;button.disabled=true;error.textContent="";
  try{const result=await fn();dialog.close();onSuccess?.(result);if(refresh)await load(false);msg(notice);}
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
      const c=button("Бланк и рестораны",()=>companyEditor(company));c.prepend(icon("templates"));actions.append(c);
      const products=button("Товары компании",()=>{productSupplier=company.id;switchMode("products");});
      products.prepend(icon("stocks"));actions.append(products);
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
async function productsPanel(seq){
  if(!model.configure){empty("Настройка товаров доступна суперадминистратору.");return;}
  const companies=model.suppliers.filter(s=>!s.archived);
  if(!companies.length){empty("Сначала добавь поставщика в разделе «Поставщики».");return;}
  let active=companies.find(c=>c.id===productSupplier)||companies[0], state="all", catalog=null, revision=0;
  productSupplier=active.id;
  const picker=el("section",undefined,"card products-companies");
  picker.append(el("p","Компания","muted"));
  const companiesList=el("div",undefined,"products-pills");picker.append(companiesList);
  const card=el("section",undefined,"card products-catalog");
  const heading=el("div",undefined,"products-head"), captions=el("div");
  const title=el("h2"), subtitle=el("p",undefined,"muted");captions.append(title,subtitle);
  const add=button("Добавить товар",()=>openCard(),"primary");add.prepend(icon("manager"));heading.append(captions,add);
  const tools=el("div",undefined,"products-tools"), search=labeled("input","Поиск товаров"), filters=el("div",undefined,"products-pills");
  search.type="search";search.placeholder="Название, артикул или строка";
  tools.append(search,filters);
  const result=el("div"), foot=el("p",undefined,"muted products-foot");
  card.append(heading,tools,result,foot);panel.append(picker,card);
  const preview=button("Как видит ресторан",()=>{
    if(!catalog||pending)return;
    const {body,footer}=dialogOpen("Новый заказ",active.name+(catalog.excel?" · "+catalog.excel.sheet:""));
    body.append(el("p","Предпросмотр нового бланка. Заблокированные и скрытые товары здесь не показываются.","muted"));
    const visible=catalog.items.filter(row=>!row.blocked&&!row.hidden);
    if(!visible.length)body.append(el("p","Нет доступных товаров.","muted"));
    for(const row of visible){
      const line=el("div",undefined,"products-preview-row"), amount=labeled("input","Количество: "+row.name);
      amount.inputMode="decimal";amount.placeholder="0";
      line.append(el("strong",row.name),el("span",row.unit||"Выбор единицы","state-chip neutral"),amount);body.append(line);
    }
    footer.firstChild.textContent="Назад к товарам";
  });
  preview.prepend(icon("open"));$("heading-action").replaceChildren(preview);
  function paintCompanies(){
    companiesList.replaceChildren(...companies.map(c=>{
      const pick=button(c.name,()=>{if(pending||active.id===c.id)return;active=c;productSupplier=c.id;state="all";search.value="";msg("");refresh();},"outline");
      pick.setAttribute("aria-pressed",String(c.id===active.id));return pick;
    }));
  }
  async function refresh(){
    if(seq!==loadSeq)return;
    const requestId=++revision, id=active.id;
    catalog=null;preview.disabled=add.disabled=true;paintCompanies();
    title.textContent=active.name;subtitle.textContent="";foot.textContent="";filters.replaceChildren();
    result.replaceChildren(el("p","Загружаем товары…","muted products-empty"));
    try{
      const data=await api("configure",{action:"catalog",supplier:id});
      if(requestId!==revision||seq!==loadSeq)return;
      catalog=data;preview.disabled=add.disabled=false;
      subtitle.textContent=catalog.excel?"Бланк «"+catalog.excel.sheet+"»":"Excel-бланк не назначен";
      draw();
    }catch(e){if(requestId===revision&&seq===loadSeq){result.replaceChildren(button("Повторить",refresh));err(e);}}
  }
  const allowed=row=>!row.blocked&&!row.hidden;
  function matches(row,q){
    return (state==="all"||(state==="live"&&allowed(row))||(state==="blocked"&&row.blocked)||(state==="hidden"&&row.hidden&&!row.blocked))
      &&(!q||(row.name+" "+(row.article??row.sku)).toLocaleLowerCase("ru").includes(q)||String(row.row)===q);
  }
  function updateCounts(){
    const total=catalog.items.length, visible=catalog.items.filter(allowed).length;
    const blocked=catalog.items.filter(x=>x.blocked).length, hidden=total-visible-blocked;
    for(const [k,label,n] of [["all","Все",total],["live","В бланке",visible],["blocked","Заблокированы",blocked],["hidden","Скрытые",hidden]]){
      let b=filters.querySelector('[data-filter="'+k+'"]');
      if(!b){
        b=button(label,()=>{state=k;draw();});
        b.dataset.filter=k;b.append(el("small"));filters.append(b);
      }
      b.hidden=k==="hidden"&&!hidden&&state!=="hidden";
      b.querySelector("small").textContent=String(n);
      b.setAttribute("aria-pressed",String(state===k));
    }
    foot.textContent="В новом бланке: "+visible+" из "+total+". Блокировка действует для всех ресторанов этого поставщика.";
  }
  function productTable(){
    const table=el("table",undefined,"products-table");
    const cols=el("colgroup");
    for(const k of ["name","article","unit","row","state","actions"])cols.append(el("col",undefined,"products-col-"+k));
    const head=el("thead"), hr=el("tr");
    for(const label of ["Товар","Артикул","Единица","Строка Excel","В бланке","Действия"]){const th=el("th",label);th.scope="col";hr.append(th);}
    head.append(hr);table.append(cols,head,el("tbody"));
    const blank=el("p","Ничего не найдено.","muted products-empty");
    result.replaceChildren(table,blank);
    return table;
  }
  function setRowState(line,row){
    const status=line.querySelector("[data-product-state]"), toggle=line.querySelector("[data-sku-action]");
    status.replaceChildren(statusChip(row.blocked?"Заблокирован":row.hidden?"Скрыт":"Доступен",row.blocked?"waiting":row.hidden?"neutral":"sent"));
    const verb=row.blocked?"Разблокировать":"Заблокировать";
    toggle.textContent=verb;toggle.setAttribute("aria-label",verb+": "+row.name);
  }
  function makeProductRow(row){
    const line=el("tr"), name=el("td"), edit=button(row.name,()=>openCard(row),"bare products-name");
    name.append(edit);line.dataset.sku=row.sku;
    const attr=(label,value)=>{const td=el("td");td.dataset.title=label;if(typeof value==="string")td.textContent=value;else td.append(value);return td;};
    const status=el("td");status.dataset.productState="";
    const actions=el("td"), group=el("div",undefined,"products-actions");
    const pencil=button("",()=>openCard(row),"outline");pencil.setAttribute("aria-label","Редактировать: "+row.name);pencil.append(icon("edit"));
    const toggle=button("",()=>{
      if(pending||!catalog)return;
      const focus=document.activeElement===toggle;
      const adjacent=(line.nextElementSibling||line.previousElementSibling)?.querySelector("[data-sku-action]");
      mutate(toggle,async()=>{
        const saved=await api("configure",{action:"set_block",supplier:active.id,version:catalog.version,sku:row.sku,blocked:!row.blocked});
        applySaved(saved,false);
        if(focus)requestAnimationFrame(()=>{
          if(!catalog||seq!==loadSeq||!(document.activeElement===document.body||document.activeElement===toggle))return;
          const target=toggle.isConnected?toggle:(adjacent?.isConnected?adjacent:filters.querySelector('[aria-pressed=true]'));
          target?.focus({preventScroll:true});
        });
      },row.blocked?(row.hidden?"Блокировка снята. Товар по-прежнему скрыт в карточке.":"Товар снова доступен ресторанам поставщика."):"Товар скрыт из новых бланков поставщика.",false);
    },"outline products-toggle");
    toggle.dataset.skuAction=row.sku;group.append(pencil,toggle);actions.append(group);
    line.append(name,attr("Артикул",row.article??row.sku),attr("Единица",statusChip(row.unit||"Выбор единицы","neutral")),
      attr("Строка Excel",String(row.row??"—")),status,actions);
    setRowState(line,row);return line;
  }
  function draw(changed=null, replace=false){
    if(!catalog)return;
    const q=search.value.trim().toLocaleLowerCase("ru");
    updateCounts();
    const rows=catalog.items.filter(r=>matches(r,q));
    const table=result.querySelector("table")||productTable(), body=table.tBodies[0];
    const previous=new Map([...body.rows].map(line=>[line.dataset.sku,line]));
    const needed=new Set(rows.map(r=>r.sku));
    for(const line of previous.values())if(!needed.has(line.dataset.sku))line.remove();
    let cursor=body.firstElementChild;
    for(const row of rows){
      const old=previous.get(row.sku);
      let line=old||makeProductRow(row);
      if(old&&row.sku===changed){
        if(replace){line=makeProductRow(row);old.replaceWith(line);if(cursor===old)cursor=line;}
        else setRowState(line,row);
      }
      if(line!==cursor)body.insertBefore(line,cursor);
      cursor=line.nextElementSibling;
    }
    table.hidden=!rows.length;result.querySelector(".products-empty").hidden=!!rows.length;
  }
  function applySaved(saved,replace){
    if(!saved?.item||!saved.version)throw Error("Не удалось получить подтверждение сохранения. Открой каталог заново.");
    const existing=catalog.items.find(r=>r.sku===saved.item.sku);
    if(existing)Object.assign(existing,saved.item);
    else catalog.items.push(saved.item);
    if(replace&&catalog.excel)catalog.items.sort((a,b)=>a.row-b.row);
    catalog.version=saved.version;
    draw(saved.item.sku,replace);
  }
  function openCard(row=null){
    if(!catalog||pending)return;
    const snapshot=catalog, id=active.id;
    const {dialog,body,footer}=dialogOpen(row?"Карточка товара":"Добавить товар",active.name+(snapshot.excel?" · бланк «"+snapshot.excel.sheet+"»":""));
    const f=el("form",undefined,"products-form");
    const title=el("input"), article=el("input"), unit=el("input"), datalist=el("datalist");datalist.id="products-unit-options";
    title.value=row?.name||"";title.maxLength=160;title.required=true;
    article.value=row?.article??row?.sku??"";article.maxLength=40;
    unit.value=row?.unit||"";unit.maxLength=32;unit.setAttribute("list",datalist.id);unit.required=!row;
    for(const v of ["кг","шт","л","коробка","упаковка","пачка","г"])datalist.append(option(v,v));
    const entry=field("Название товара",title);entry.classList.add("products-full");
    f.append(entry,field("Артикул",article),field("Единица измерения",unit),datalist);
    let excel=null, price=null, hidden=null;
    if(snapshot.excel){
      const {min_row,max_row}=snapshot.excel, occupied=new Set(snapshot.items.map(i=>i.row));
      let free=min_row;while(free<=max_row&&occupied.has(free))free++;
      excel=el("input");excel.type="number";excel.min=min_row;excel.max=max_row;excel.step=1;excel.required=true;
      excel.value=row?.row??(free<=max_row?free:"");f.append(field("Строка Excel",excel));
      if(snapshot.excel.has_price){
        price=el("input");price.value=(row?.price||"").replace(".",",");price.defaultValue=price.value;
        price.inputMode="decimal";price.maxLength=16;f.append(field("Цена за единицу, ₽",price));
      }
    }
    if(row){
      hidden=el("input");hidden.type="checkbox";hidden.checked=row.hidden;
      const label=el("label",undefined,"check products-full");label.append(hidden,el("span","Скрыть из новых заказов"));f.append(label);
    }
    const error=el("p",undefined,"error");error.setAttribute("role","alert");
    body.append(f,el("p","Новые настройки применятся к ещё не начатым сводным. Переданные заказы не изменятся.","muted products-edit-note"),error);
    const save=button(row?"Сохранить":"Добавить в бланк",()=>f.requestSubmit(),"primary");footer.append(save);
    f.onsubmit=e=>{
      e.preventDefault();if(!f.reportValidity())return;
      const payload={action:row?"edit_item":"add_item",supplier:id,version:snapshot.version,
        name:title.value,article:article.value,unit:unit.value,...(row?{sku:row.sku,hidden:hidden.checked}:{})};
      if(excel&&(!row||excel.valueAsNumber!==row.row))payload.row=excel.valueAsNumber;
      if(price&&price.value!==price.defaultValue)payload.price=price.value;
      dialogSave(save,error,dialog,async()=>{
        const saved=await api("configure",payload);
        applySaved(saved,true);
      },row?(payload.row?"Строка Excel изменена для новых заказов.":"Карточка сохранена для новых заказов."):"Товар добавлен в бланк.",false);
    };
  }
  search.oninput=()=>draw();
  await refresh();
}

function companyEditor(company){
  if(pending)return;
  const {dialog,body:detail,footer}=dialogOpen(company.name,"Настройки бланка и колонок ресторанов.");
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
  }
  loadEditor().catch(e=>{if(detail.isConnected)detail.replaceChildren(el("p",e.message,"error"));});
}
if(PILOT){
  $("portal-home").href=PORTAL_HOME;
  $("portal-home").hidden=false;
  if(MOBILE_PORTAL){
    const shiftBack=button("",()=>{
      if(mode==="manager"){void switchMode("history");return;}
      if(pending||!allowDraftLeave())return;
      location.assign(PORTAL_HOME);
    },"bare mobile-shift-back");
    shiftBack.setAttribute("aria-label","Назад");shiftBack.append(icon("back"));
    $("portal-home").before(shiftBack);
  }
  $("login").hidden=true;
  enter().catch(e=>{$("portal-error").hidden=false;$("portal-error").textContent=e.message;});
}else if(token)enter().catch(e=>{reset();$("login-error").textContent=e.message});
