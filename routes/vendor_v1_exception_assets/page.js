"use strict";
// Real owner view is read-only. No synthetic fixtures, sender, claim, or action API.
const $=id=>document.getElementById(id);
let filter="all",route="all",sequence=0;
const filterState={all:null,pending:"pending_unclaimed",unknown:"unknown_result",unqualified:"unqualified_witness"};
const reasonText={
  previous_delivery_unknown_never_retry:"Результат попытки не подтверждён",
  owner_hold_unknown:"Остановлена владельцем; результат неизвестен",
  owner_quarantine_unknown:"Закрыта без повтора; результат неизвестен",
  auto_terminal_unknown:"Автоматически отложена без повтора; доставка не подтверждена",
  inconsistent_evidence_stop:"Состояние не подтверждено",
  first_seen_evidence_unqualified:"Нет подтверждённого первого наблюдения",
  legacy_lane_unresolved_or_untransferred:"Есть прежние записи, ожидающие отдельной сверки",
  route_lane_unresolved:"Есть неопределённая попытка по маршруту",
  source_permission_inactive:"Разрешение источника не действует",
  date_not_current:"Дата не подходит для новой отправки",
  current_presence_missing:"Нет свежего подтверждения присутствия",
  comment_proof_unverified:"Комментарий не подтверждён",
  source_lease_or_proof_stale:"Нужна свежая проверка источника",
  restaurant_order_evidence_missing:"Номер заказа не подтверждён"
};
function el(tag,cls,txt){const node=document.createElement(tag);if(cls)node.className=cls;if(txt!==undefined)node.textContent=txt;return node;}
function routeLabel(key){return key==="primary"?"Территория 1":key==="secondary"?"Территория 2":"Маршрут";}
function status(row){
  if(row.state==="pending_unclaimed")return ["pending","Не отправлялся"];
  if(row.state==="unqualified_witness")return ["unqualified","Требует доказательства"];
  if(row.state==="inconsistent")return ["unknown","Состояние не подтверждено"];
  return ["unknown","Результат неизвестен"];
}
function time(row){
  const value=row.first_seen||row.stored_observed_at;
  if(!value)return "—";
  const d=new Date(value);
  if(Number.isNaN(d.getTime()))return "—";
  return (row.first_seen?"":"набл. ")+d.toLocaleString("ru-RU",{timeZone:"Europe/Moscow",day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"})+" МСК";
}
function restaurant(row){return row.restaurant_key||"Ресторан не подтверждён";}
function detail(row){
  const [kind,label]=status(row),body=$("detail-body");
  $("detail-title").textContent=restaurant(row);body.replaceChildren();
  const top=el("div","detail-top");top.append(el("span","badge "+kind,label),el("span","rating","★ "+row.rating+"/5"));body.append(top);
  const dl=el("dl","detail-list");
  [["Заказ","Номер не подтверждён"],["Маршрут",routeLabel(row.route_key)],["Время",time(row)],
   ["Состояние проверки",reasonText[row.reason]||"Требуется отдельная сверка"]].forEach(([k,v])=>{const d=el("div");d.append(el("dt",null,k),el("dd",null,v));dl.append(d);});
  body.append(dl);
  const warning=kind==="unknown"?"Повтор запрещён. Подтверждённого результата доставки нет. В этом разделе нет повторной отправки.":kind==="unqualified"?"Первое наблюдение не подтверждено точным источником. Это не готовая к отправке запись.":"Ручная отправка недоступна без свежего точного источника, номера заказа, подтверждённого маршрута и отдельного решения владельца.";
  body.append(el("div","dialog-info warning",warning));
  $("detail").showModal();$("close").focus();
}
function render(result){
  if(!result||result.staged_read_only!==true||result.manual_claim_allowed!==false||result.short_order_available!==false
      ||!Number.isInteger(result.outside_scope_count)||result.outside_scope_count<0||!Array.isArray(result.rows)||!Array.isArray(result.lanes)||!Number.isInteger(result.total)||result.total<0)throw Error();
  const laneKeys=new Set(result.lanes.map(x=>x.route_key));
  if(result.lanes.some(x=>typeof x.route_key!=="string"||!["pending_unclaimed","attempted","unconfirmed","unqualified_witness","inconsistent"].every(k=>Number.isInteger(x[k])&&x[k]>=0)))throw Error();
  if(result.rows.some(x=>!laneKeys.has(x.route_key)||!Number.isInteger(x.rating)||x.rating<1||x.rating>5||x.manual_claim_allowed!==false||
     !["pending_unclaimed","attempted","unconfirmed","unqualified_witness","inconsistent"].includes(x.state)))throw Error();
  const sums=k=>result.lanes.reduce((n,x)=>n+x[k],0);
  const pending=sums("pending_unclaimed"),unknown=sums("attempted")+sums("unconfirmed")+sums("inconsistent"),unqualified=sums("unqualified_witness"),total=pending+unknown+unqualified;
  $("total-count").textContent=String(total);$("pending-count").textContent=String(pending);$("unknown-count").textContent=String(unknown);
  for(const [k,n] of Object.entries({all:total,pending,unknown}))document.querySelector('[data-filter="'+k+'"] span').textContent=String(n);
  const select=$("route-filter");select.replaceChildren(new Option("Все территории","all"));
  for(const key of laneKeys)select.add(new Option(routeLabel(key),key));
  select.value=route;
  document.querySelector(".read-only").classList.remove("error");
  document.querySelector(".read-only").lastChild.textContent=" Только просмотр";
  $("rows").replaceChildren();
  result.rows.forEach(x=>{
    const tr=el("tr");
    let cell=el("td");cell.append(el("span","point",restaurant(x)),el("span","sub","Номер не подтверждён"));tr.append(cell);
    cell=el("td");const rating=el("span","rating");rating.append(el("span","star","★"),document.createTextNode(x.rating+"/5"));cell.append(rating);tr.append(cell);
    cell=el("td");const [kind,label]=status(x);cell.append(el("span","badge "+kind,label),el("span","sub",reasonText[x.reason]||"Требуется сверка"));tr.append(cell);
    tr.append(el("td","route",routeLabel(x.route_key)),el("td","time",time(x)));
    cell=el("td");const button=el("button","action","Посмотреть");button.type="button";button.addEventListener("click",()=>detail(x));cell.append(button);tr.append(cell);
    $("rows").append(tr);
  });
  $("empty").hidden=result.rows.length!==0;$("empty").textContent="По выбранным условиям нет записей.";
  $("shown").textContent="Показано "+result.rows.length+" из "+result.total+(result.truncated?" · ограничено":"")+(result.outside_scope_count?" · вне подтверждённого маршрута: "+result.outside_scope_count:"");
}
function unavailable(){
  $("rows").replaceChildren();$("empty").hidden=false;$("empty").textContent="Сверка недоступна. Данные не подтверждены.";
  for(const id of ["total-count","pending-count","unknown-count"])$(id).textContent="—";
  for(const span of document.querySelectorAll(".tab span"))span.textContent="—";
  $("shown").textContent="Данные недоступны";
  document.querySelector(".read-only").classList.add("error");
  document.querySelector(".read-only").lastChild.textContent=" Сверка недоступна";
}
async function load(){
  const stamp=++sequence;$("refresh").disabled=true;
  try{
    const response=await fetch("/api/admin/vendor-exceptions/read",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","Accept":"application/json"},body:JSON.stringify({route:route==="all"?null:route,state:filterState[filter],limit:100})});
    if(!response.ok)throw Error();
    const data=await response.json();if(stamp===sequence)render(data);
  }catch{if(stamp===sequence)unavailable();}
  finally{if(stamp===sequence)$("refresh").disabled=false;}
}
document.querySelectorAll(".tab:not(:disabled)").forEach(button=>button.addEventListener("click",()=>{
  filter=button.dataset.filter;document.querySelectorAll(".tab").forEach(b=>{b.classList.toggle("active",b===button);b.setAttribute("aria-pressed",String(b===button));});load();
}));
$("route-filter").addEventListener("change",()=>{route=$("route-filter").value;load();});
$("refresh").addEventListener("click",load);
$("close").addEventListener("click",()=>$("detail").close());
$("back").addEventListener("click",()=>$("detail").close());
load();
