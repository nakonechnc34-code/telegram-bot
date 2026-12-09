"use strict";

const byId = id => document.getElementById(id);
const inputMonth = byId("month"), restaurant = byId("restaurant"), status = byId("status");
const table = byId("matrix"), wrap = byId("matrix-wrap"), load = byId("load");
const localeMonth = new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Moscow", year:"numeric", month:"2-digit"});
inputMonth.value = localeMonth.format(new Date());
const labels = new Map([["vacation","О"],["sick","Б"],["absent","Н"]]);
const duration = minutes => `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
let pending = false, current = null, editing = null, transition = null, writing = false;
const editDialog = byId("edit-dialog"), approvalDialog = byId("approval-dialog");
const states = {draft:"Черновик",tu_approved:"Подтверждён ТУ",pending:"На согласовании",
                approved:"Утверждён",returned:"Возвращён на доработку"};
const actions = {tu_confirm:"Подтвердить у ТУ",submit:"Отправить в HR",approve:"Утвердить",
                 return:"Вернуть на доработку",reopen:"Открыть для исправления"};

async function post(operation, body = {}, prefix = "/api/portal/timesheet/") {
  const res = await fetch(prefix + operation, {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify(body), cache:"no-store",
  });
  if (res.status === 401) {
    location.replace("/portal-pilot");
    return null;
  }
  if (operation === "export" && res.ok) return res.blob();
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

function openEdit(person, day, record) {
  editing = {base:current.base, employee:person.employee, day, expected:record?.expected ?? null};
  byId("edit-title").textContent = person.name + " · " + day;
  byId("day-status").value = record?.status || "work";
  byId("minutes").value = record?.input_minutes ?? 0;
  byId("start").value = record?.start ?? "";
  byId("end").value = record?.end ?? "";
  byId("edit-reason").value = "";
  byId("edit-status").textContent = "";
  editDialog.showModal();
}
function drawApproval(approval) {
  byId("approval").hidden = false;
  byId("approval-status").textContent = states[approval.status] || "Статус недоступен";
  const list = byId("approval-actions");
  list.replaceChildren();
  for (const action of approval.actions) {
    const button = cell(list, "button", actions[action]);
    button.type = "button";
    button.onclick = () => {
      transition = {base:current.base, action, revision:approval.revision};
      byId("approval-title").textContent = actions[action] + " · " + current.base.month;
      byId("approval-comment").value = "";
      byId("approval-comment").required = ["return","reopen"].includes(action);
      byId("approval-error").textContent = "";
      approvalDialog.showModal();
    };
  }
}
function draw(data) {
  drawApproval(data.approval);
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
      if (data.approval.can_edit && !record?.imported && (person.home || record)) {
        const label = td.textContent;
        td.replaceChildren();
        const button = cell(td, "button", label);
        button.type = "button";
        button.className = "matrix-edit";
        button.setAttribute("aria-label", person.name + " " + day + " " + label);
        button.onclick = () => openEdit(person, day, record);
      }
      if (record?.status === "work") minutes += record.minutes;
      if (record?.imported) td.title = "Из отчёта iiko";
    }
    total.textContent = duration(minutes);
  }
  status.textContent = "";
  wrap.hidden = false;
}

async function refresh(base = {month:inputMonth.value, restaurant:restaurant.value}) {
  if (pending || !base.restaurant || !base.month) return;
  pending = inputMonth.disabled = restaurant.disabled = load.disabled = true;
  table.replaceChildren();
  current = null;
  byId("approval").hidden = true;
  wrap.hidden = true;
  status.textContent = "Загружаем часы…";
  try {
    const data = await post("matrix", base);
    if (data) {current = {base}; draw(data);}
  } catch (error) {
    status.textContent = error.message || "Не удалось загрузить часы.";
  } finally {
    pending = inputMonth.disabled = restaurant.disabled = load.disabled = false;
  }
}

byId("filters").addEventListener("submit", event => {event.preventDefault(); void refresh();});
for (const dialog of [editDialog, approvalDialog]) {
  dialog.querySelector(".dismiss").onclick = () => {if (!writing) dialog.close();};
  dialog.addEventListener("cancel", event => {if (writing) event.preventDefault();});
}
async function write(event, dialog, operation, base, extra, statusId) {
  event.preventDefault();
  if (writing) return;
  writing = true;
  const submit = event.currentTarget.querySelector("button[type=submit]");
  submit.disabled = true;
  byId(statusId).textContent = "";
  try {
    if (await post(operation, {...base, ...extra})) {
      dialog.close();
      await refresh(base);
      if (current) status.textContent = "Изменения сохранены.";
    }
  } catch (error) {
    byId(statusId).textContent = error.message || "Не удалось сохранить.";
  } finally {
    writing = submit.disabled = false;
  }
}
byId("edit-form").addEventListener("submit", event => {
  const {base, ...context} = editing;
  const status = byId("day-status").value;
  void write(event, editDialog, "edit", base, {...context, status,
    minutes:status === "work" ? Number(byId("minutes").value) : 0,
    start:status === "work" ? byId("start").value : "",
    end:status === "work" ? byId("end").value : "",
    reason:byId("edit-reason").value}, "edit-status");
});
byId("approval-form").addEventListener("submit", event => {
  const {base, ...context} = transition;
  void write(event, approvalDialog, "transition", base,
             {...context, comment:byId("approval-comment").value}, "approval-error");
});
byId("export").onclick = async () => {
  if (!current) return;
  const button = byId("export");
  button.disabled = true;
  try {
    const blob = await post("export", current.base);
    if (!blob) return;
    const url = URL.createObjectURL(blob), link = document.createElement("a");
    link.href = url;
    link.download = "Табель.xlsx";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    status.textContent = error.message || "Не удалось скачать табель.";
  } finally {button.disabled = false;}
};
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
