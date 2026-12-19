"use strict";
const sections = {doctors:"Врачебный осмотр", tests:"Анализ", vaccines:"Прививка"};
const printDate = value => value ? value.split("-").reverse().join(".") : "Дата не внесена";
const statuses = {invalid:"Нужно обновить", expired:"Истекла", expiring:"Скоро истекает", missing:"Не заполнена", invalid_date:"Уточнить дату", ok:"Актуальна"};
const box = document.getElementById("contents"), notice = document.getElementById("status");
const api = location.pathname === "/medbooks" ? "/api/portal/employee/medbooks/" :
  "/api/portal/employee/mobile/medbooks/";
let generation = 0, filters = {query:"", restaurant:""}, offsetCurrent = 0;
const el = (tag, text, parent) => {
  const x = document.createElement(tag);
  if (text) x.textContent = text;
  if (parent) parent.append(x);
  return x;
};
function button(label, fn, parent) {
  const b = el("button", label, parent);
  b.type = "button"; b.className = "staff-action";
  b.addEventListener("click", fn);
  return b;
}
async function request(action, body, run) {
  try {
    const reply = await fetch(api + action, {
      method:"POST", credentials:"same-origin", cache:"no-store",
      headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
    });
    if (run !== generation) return null;
    if (reply.status === 401 || reply.status === 403 || reply.status === 404) {
      box.replaceChildren(); notice.textContent = "Нет доступа или запись больше недоступна.";
    } else if (reply.status === 409) notice.textContent = "Дата уже изменена. Откройте карточку заново.";
    else if (!reply.ok) notice.textContent = "Не удалось выполнить действие.";
    else return await reply.json();
  } catch {
    if (run === generation) notice.textContent = "Нет соединения. Повторите попытку.";
  }
  return null;
}
async function list(offset=0) {
  const run=++generation;
  offsetCurrent=offset;
  const chosen={...filters};
  box.replaceChildren(); notice.textContent = "Загружаем список…";
  const data = await request("list", {offset,...chosen}, run);
  if (run!==generation) return;
  if (!data) {
    button("Обновить список",()=>void list(offset),box);
    return;
  }
  notice.textContent = data.items.length ? "" : "По выбранным условиям ничего не найдено.";
  const controls=el("form",null,box);
  controls.className="medbook-filters";
  const searchField=el("div",null,controls);searchField.className="medbook-filter-field";
  const searchLabel=el("label","Поиск сотрудника",searchField);searchLabel.htmlFor="medbook-query";
  const search=el("input",null,searchField);search.id="medbook-query";
  search.type="search";search.maxLength=80;search.value=chosen.query;search.autocomplete="off";
  search.spellcheck=false;search.setAttribute("autocorrect","off");
  search.placeholder="Имя или фамилия";
  const submit=el("button","Найти",controls);submit.type="submit";submit.className="staff-action";
  const siteField=el("div",null,controls);siteField.className="medbook-filter-field";
  const siteLabel=el("label","Ресторан",siteField);siteLabel.htmlFor="medbook-site";
  const select=el("select",null,siteField);select.id="medbook-site";
  el("option","Все доступные рестораны",select).value="";
  for(const site of data.restaurants || [])el("option",site.name,select).value=site.key;
  select.value=chosen.restaurant;
  function apply(){
    filters={query:search.value.trim(),restaurant:select.value};
    void list();
  }
  controls.addEventListener("submit",event=>{event.preventDefault();apply();});
  select.addEventListener("change",apply);
  if(chosen.query || chosen.restaurant)button("Сбросить",()=>{
    filters={query:"",restaurant:""};void list();
  },box);
  for(const row of data.items){
    const item=button("",()=>void detail(row.id),box);
    item.className="medbook-person";
    el("strong",row.name,item);
    el("span",row.restaurant,item).className="medbook-place";
    const state=el("span",statuses[row.status]||"Неизвестно",item);
    state.className="medbook-state";
    if(row.status==="ok"||row.status==="expiring")state.dataset.state=row.status;
  }
  if (offset>0) button("Назад",()=>void list(Math.max(0,offset-30)),box);
  if (data.next_offset!==null) button("Дальше",()=>void list(data.next_offset),box);
  button("Обновить список",()=>void list(offset),box);
}
async function detail(id,saved=false) {
  const run=++generation;
  box.replaceChildren(); button("‹ К списку",()=>void list(offsetCurrent),box);
  notice.textContent="Открываем карточку…";
  const data=await request("get",{id},run);
  if (run!==generation || !data) return;
  notice.textContent=saved?"Дата сохранена.":"";
  el("h2",data.name,box); el("p",data.restaurant,box);
  data.entries.forEach(i=>{
    const row=el("article",null,box);
    el("h3",(sections[i.section]||"Запись")+": "+i.label,row);
    el("p",statuses[i.status]||"Неизвестно",row);
    if(!data.editable) {el("p",printDate(i.date),row); return;}
    const label=el("label","Дата прохождения",row);
    const input=el("input",null,label);
    input.type="date"; input.required=true; input.value=i.date||"";
    const save=button("Сохранить дату",async()=>{
      if (!input.reportValidity()) return;
      save.disabled=true;
      const result=await request("date",{id,section:i.section,reference:i.reference,date:input.value,expected:i.date},run);
      if (run!==generation) return;
      save.disabled=false;
      if(result?.ok) void detail(id, true);
    },row);
  });
  el("p","Здесь только даты. Сканы не загружаются и не открываются.",box);
}
function clear(){
  generation++;filters={query:"",restaurant:""};offsetCurrent=0;
  box.replaceChildren();notice.textContent="";
}
document.addEventListener("visibilitychange",()=>{
  if(document.hidden)clear();else void list();
});
window.addEventListener("pagehide",clear);
window.addEventListener("pageshow",e=>{if(e.persisted&&!document.hidden)void list();});
void list();
