"use strict";
// This file has no HTTP/API calls. Only synthetic data and a read-only mock.
const mockFixtures = Object.freeze([
  {id:"mock-01",restaurant:"Ресторан А",order:"Пример 001",rating:3,state:"pending",route:"a",time:"22:18",proof:"verified",comment:"Комментарий подтверждён"},
  {id:"mock-02",restaurant:"Ресторан Б",order:"Пример 002",rating:5,state:"unknown",route:"b",time:"22:09",proof:"unknown",comment:"Результат попытки не подтверждён"},
  {id:"mock-03",restaurant:"Ресторан В",order:"Пример 003",rating:4,state:"pending",route:"a",time:"22:04",proof:"missing",comment:"Нужна свежая проверка"},
  {id:"mock-04",restaurant:"Ресторан Г",order:"Пример 004",rating:2,state:"pending",route:"b",time:"21:59",proof:"verified",comment:"Отсутствие комментария подтверждено"},
  {id:"mock-05",restaurant:"Ресторан Д",order:"Пример 005",rating:5,state:"unknown",route:"a",time:"21:47",proof:"unknown",comment:"Результат попытки не подтверждён"}
]);
const $=id=>document.getElementById(id);
// CI-only safe projection generated from the isolated PG17/mTLS fixture.
// The approved mock remains the default. No HTTP, real auth or API here.
const useProjection=new URLSearchParams(location.search).get("projection")==="1";
const projection=useProjection?window.V2ProjectionFixture:null;
const fixtures=Object.freeze(projection&&projection.staged_read_only===true&&projection.restaurant_order_data_available===false&&Array.isArray(projection.rows)?projection.rows.map((r,i)=>{
  const state=r.state==="unqualified_witness"?"unqualified":r.state==="pending_unclaimed"?"pending":"unknown";
  const value=r.first_seen||r.stored_observed_at;
  const time=value?new Date(value).toLocaleTimeString("ru-RU",{timeZone:"Europe/Moscow",hour:"2-digit",minute:"2-digit"}):"—";
  return {id:"projection-"+i,restaurant:r.restaurant_key?"Точка "+r.restaurant_key:"Ресторан не подтверждён",
    order:"Номер не подтверждён",rating:r.rating,state,route:r.route_key,time:(r.first_seen?"":"набл. ")+time,
    proof:"missing",comment:state==="unqualified"?"Нет подтверждённого первого наблюдения":state==="unknown"?"Результат попытки не подтверждён":"Ручная сверка недоступна без номера заказа"};
}):mockFixtures);
if(projection){
  $("total-count").textContent=String(fixtures.length);
  const pending=fixtures.filter(x=>x.state==="pending").length,unknown=fixtures.filter(x=>x.state==="unknown").length,unqualified=fixtures.filter(x=>x.state==="unqualified").length;
  $("pending-count").textContent=String(pending);$("unknown-count").textContent=String(unknown);
  document.querySelector('[data-filter="all"] span').textContent=String(fixtures.length);
  document.querySelector('[data-filter="pending"] span').textContent=String(pending);
  document.querySelector('[data-filter="unknown"] span').textContent=String(unknown);
  if(unqualified){
    const button=document.createElement("button");button.className="tab";button.type="button";button.dataset.filter="unqualified";button.setAttribute("aria-pressed","false");
    button.append(document.createTextNode("Требуют доказательства "),Object.assign(document.createElement("span"),{textContent:String(unqualified)}));document.querySelector(".tabs").append(button);
  }
  document.querySelector(".queue-foot span:last-child").textContent="Синтетическая проекция из изолированной PG17";
}

const routeName=route=>route==="a"?"Территория 1":"Территория 2";
const statusName=state=>state==="pending"?"Не отправлялся":state==="unqualified"?"Требует доказательства":"Результат неизвестен";
let filter="all",route="all";
const params=new URLSearchParams(location.search);
// Demonstration role switch only; a real service must enforce server session/owner/scope.
const owner=params.get("demoRole")!=="not-owner";
function el(tag,cls,txt){const node=document.createElement(tag);if(cls)node.className=cls;if(txt!==undefined)node.textContent=txt;return node;}
function update(){
  if(!owner){$("workspace").hidden=true;$("forbidden").hidden=false;return;}
  const rows=fixtures.filter(x=>(filter==="all"||x.state===filter)&&(route==="all"||x.route===route));
  $("rows").replaceChildren();
  rows.forEach(x=>{
    const tr=el("tr");tr.dataset.record=x.id;
    let cell=el("td");cell.append(el("span","point",x.restaurant),el("span","sub",x.order));tr.append(cell);
    cell=el("td");const rating=el("span","rating");rating.append(el("span","star","★"),document.createTextNode(x.rating+"/5"));cell.append(rating);tr.append(cell);
    cell=el("td");cell.append(el("span","badge "+x.state,statusName(x.state)),el("span","sub",x.comment));tr.append(cell);
    cell=el("td","route",routeName(x.route));tr.append(cell);
    cell=el("td","time",x.time+" МСК");tr.append(cell);
    cell=el("td");const button=el("button","action",x.state==="pending"&&x.proof==="verified"?"Сверить":"Посмотреть");button.type="button";button.addEventListener("click",()=>detail(x));cell.append(button);tr.append(cell);
    $("rows").append(tr);
  });
  $("empty").hidden=rows.length!==0;
  $("shown").textContent="Показано "+rows.length+" из "+fixtures.length;
}
function detail(x){
  if(!owner)return;
  $("detail-title").textContent=x.restaurant;
  const body=$("detail-body");body.replaceChildren();
  const top=el("div","detail-top");top.append(el("span","badge "+x.state,statusName(x.state)),el("span","rating","★ "+x.rating+"/5"));body.append(top);
  const dl=el("dl","detail-list");
  [["Заказ",x.order],["Маршрут",routeName(x.route)+" · отдельная тема"],["Время",x.time+" МСК"],["Состояние проверки",x.comment]].forEach(([k,v])=>{const d=el("div");d.append(el("dt",null,k),el("dd",null,v));dl.append(d);});
  body.append(dl);
  const action=$("future-action");action.hidden=true;action.disabled=true;
  if(x.state==="unknown"){
    const note=el("div","dialog-info warning");note.append(el("strong",null,"Повтор запрещён. "),document.createTextNode("Была попытка доставки, но подтверждённого результата нет. Нельзя считать отзыв отправленным или нажать «Отправить ещё раз». В рабочей системе доступно отдельное решение владельца без повтора."));body.append(note);
  }else if(x.state==="unqualified"){
    body.append(el("div","dialog-info warning","Первое наблюдение не подтверждено точным источником. Это не готовая к отправке запись; ручная попытка запрещена."));
  }else if(x.proof!=="verified"){
    body.append(el("div","dialog-info warning","Ручная отправка недоступна: нужна свежая точная сверка источника и маршрута."));
  }else{
    body.append(el("div","dialog-info","Пробный сценарий: предыдущих попыток нет. В рабочей версии сервер заново проверит источник, маршрут и отсутствие claim. Без этих доказательств отправка запрещена."));
    const label=el("label","confirm-label");const check=el("input");check.type="checkbox";check.id="preview-confirm";label.append(check,document.createTextNode("Подтверждаю одну точную попытку только после свежей сверки. Это демонстрация — сообщения не отправляются."));body.append(label);
    action.hidden=false;action.disabled=true; // Always disabled in this preview.
  }
  $("detail").showModal();$("close").focus();
}
document.querySelectorAll(".tab").forEach(button=>button.addEventListener("click",()=>{
  filter=button.dataset.filter;document.querySelectorAll(".tab").forEach(b=>{b.classList.toggle("active",b===button);b.setAttribute("aria-pressed",String(b===button));});update();
}));
$("route-filter").addEventListener("change",()=>{route=$("route-filter").value;update();});
$("close").addEventListener("click",()=>{$("detail").close();});
$("back").addEventListener("click",()=>{$("detail").close();});
update();
