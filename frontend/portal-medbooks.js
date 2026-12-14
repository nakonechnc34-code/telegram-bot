"use strict";
const sections = {doctors:"Врачебный осмотр", tests:"Анализ", vaccines:"Прививка"};
const printDate = value => value ? value.split("-").reverse().join(".") : "Дата не внесена";
const statuses = {invalid:"Нужно обновить", expired:"Истекла", expiring:"Скоро истекает", missing:"Не заполнена", invalid_date:"Уточнить дату", ok:"Актуальна"};
const box = document.getElementById("contents"), notice = document.getElementById("status");
let generation = 0;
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
    const reply = await fetch("/api/portal/employee/mobile/medbooks/" + action, {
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
  box.replaceChildren(); notice.textContent = "Загружаем список…";
  const data = await request("list", {offset}, run);
  if (run!==generation || !data) return;
  notice.textContent = data.items.length ? "" : "Нет сотрудников в доступных ресторанах.";
  data.items.forEach(row => {
    const item = el("article",null,box);
    button(row.name,()=>void detail(row.id),item);
    el("p",row.restaurant+" · "+(statuses[row.status]||"Неизвестно"),item);
  });
  if (offset>0) button("Назад",()=>void list(Math.max(0,offset-30)),box);
  if (data.next_offset!==null) button("Дальше",()=>void list(data.next_offset),box);
  button("Обновить список",()=>void list(offset),box);
}
async function detail(id,saved=false) {
  const run=++generation;
  box.replaceChildren(); button("‹ К списку",()=>void list(),box);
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
  el("p","Загрузка документов пока недоступна.",box);
}
function clear(){
  generation++;box.replaceChildren();notice.textContent="";
}
document.addEventListener("visibilitychange",()=>{
  if(document.hidden)clear();else void list();
});
window.addEventListener("pagehide",clear);
window.addEventListener("pageshow",e=>{if(e.persisted&&!document.hidden)void list();});
void list();
