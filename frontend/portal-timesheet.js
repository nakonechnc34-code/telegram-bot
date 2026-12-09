"use strict";

const byId = id => document.getElementById(id);
const inputMonth = byId("month"), restaurant = byId("restaurant"), status = byId("status");
const table = byId("matrix"), wrap = byId("matrix-wrap"), load = byId("load");
const localeMonth = new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Moscow", year:"numeric", month:"2-digit"});
inputMonth.value = localeMonth.format(new Date());
const labels = new Map([["vacation","О"],["sick","Б"],["absent","Н"]]);
const duration = minutes => `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
let pending = false;

async function post(operation, body = {}, prefix = "/api/portal/timesheet/") {
  const res = await fetch(prefix + operation, {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify(body), cache:"no-store",
  });
  if (res.status === 401) {
    location.replace("/portal-pilot");
    return null;
  }
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Данные недоступны.");
  return data;
}

function cell(row, tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  row.append(node);
  return node;
}

function draw(data) {
  if (!data.employees.length) {
    status.textContent = "Нет сотрудников за выбранный период.";
    return;
  }
  const days = [];
  for (let d = new Date(data.first + "T12:00Z"); d.toISOString().slice(0,10) <= data.last; d.setUTCDate(d.getUTCDate() + 1)) {
    days.push(d.toISOString().slice(0,10));
  }
  const head = table.createTHead().insertRow();
  for (const [label, title] of [["Сотрудник","Сотрудник"],["Всего","Всего часов"],...days.map(day => [day.slice(8),day])]) {
    const th = cell(head, "th", label);
    th.scope = "col";
    th.setAttribute("aria-label", title);
  }
  const body = table.createTBody();
  for (const person of data.employees) {
    const row = body.insertRow(), name = cell(row, "th", person.name);
    name.scope = "row";
    cell(name, "small", person.position || "");
    const total = cell(row, "td", "");
    let minutes = 0;
    for (const day of days) {
      const record = person.days[day];
      const td = cell(row, "td", record ? labels.get(record.status) ?? duration(record.minutes) : "—");
      td.className = record ? "has-hours" : "no-entry";
      if (record?.status === "work") minutes += record.minutes;
      if (record?.imported) td.title = "Из отчёта iiko";
    }
    total.textContent = duration(minutes);
  }
  status.textContent = "";
  wrap.hidden = false;
}

async function refresh() {
  if (pending || !restaurant.value || !inputMonth.value) return;
  pending = inputMonth.disabled = restaurant.disabled = load.disabled = true;
  table.replaceChildren();
  wrap.hidden = true;
  status.textContent = "Загружаем часы…";
  try {
    const data = await post("matrix", {month:inputMonth.value, restaurant:restaurant.value});
    if (data) draw(data);
  } catch (error) {
    status.textContent = error.message || "Не удалось загрузить часы.";
  } finally {
    pending = inputMonth.disabled = restaurant.disabled = load.disabled = false;
  }
}

byId("filters").addEventListener("submit", event => {event.preventDefault(); void refresh();});
byId("leave").addEventListener("click", async event => {
  const leave = event.currentTarget;
  leave.disabled = true;
  try {
    await post("logout", {}, "/api/portal/");
    location.replace("/portal-pilot");
  } catch {
    status.textContent = "Не удалось выйти. Попробуй ещё раз.";
    leave.disabled = false;
  }
});
(async () => {
  try {
    const data = await post("restaurants");
    if (!data) return;
    if (!data.restaurants.length) {
      status.textContent = "Нет доступных ресторанов.";
      return;
    }
    for (const row of data.restaurants) restaurant.add(new Option(row.name, row.key));
    await refresh();
  } catch {
    status.textContent = "Не удалось загрузить рестораны.";
  }
})();
window.addEventListener("pageshow", event => {if (event.persisted) location.reload();});
