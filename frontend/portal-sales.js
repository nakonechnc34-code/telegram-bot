"use strict";
const node = id => document.getElementById(id);
const money = new Intl.NumberFormat("ru-RU", {style: "currency", currency: "RUB"});
const displayDate = new Intl.DateTimeFormat("ru-RU", {day: "numeric", month: "long", timeZone: "UTC"});
let pending = null;

function moscowDay(offset = 0) {
  const parts = new Intl.DateTimeFormat("en", {
    timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(new Date());
  const get = type => Number(parts.find(part => part.type === type).value);
  return new Date(Date.UTC(get("year"), get("month") - 1, get("day") + offset)).toISOString().slice(0, 10);
}

function post(url, body, signal) {
  return fetch(url, {method: "POST", credentials: "same-origin", cache: "no-store",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(body), signal});
}

function clearReport() {
  node("report").hidden = true;
  node("rows").replaceChildren();
  node("total").textContent = "";
  node("as-of").textContent = "";
}

async function load() {
  pending?.abort();
  const controller = new AbortController();
  pending = controller;
  clearReport();
  node("status").textContent = "Загружаем выручку…";
  const body = {period: node("period").value, channel: node("channel").value};
  if (body.period === "yesterday") {
    Object.assign(body, {period: "custom", date_from: moscowDay(-1), date_to: moscowDay(-1)});
  } else if (body.period === "custom") {
    Object.assign(body, {date_from: node("date-from").value, date_to: node("date-to").value});
  }
  try {
    const response = await post("/api/portal/sales/overview", body, controller.signal);
    if (pending !== controller) return;
    if (response.status === 401 || response.status === 403) {
      window.location.replace("/portal-pilot");
      return;
    }
    const report = await response.json();
    if (pending !== controller) return;
    if (response.status === 400) {
      node("status").textContent = report.error || "Проверь выбранный период.";
      return;
    }
    if (!response.ok) throw new Error();
    const start = displayDate.format(new Date(report.date_from));
    const end = displayDate.format(new Date(report.date_to));
    const period = start === end ? start : start + " – " + end;
    const through = report.cutoff_hour == null ? "" : " · завершённые часы до " +
      String(report.cutoff_hour).padStart(2, "0") + ":00 МСК";
    node("as-of").textContent = period + through;
    node("total").textContent = money.format(report.turnover);
    for (const row of report.restaurants) {
      const tr = node("rows").insertRow();
      tr.insertCell().textContent = row.name;
      tr.insertCell().textContent = money.format(row.turnover);
    }
    node("restaurants").hidden = !report.restaurants.length;
    node("report").hidden = !report.restaurants.length;
    node("status").textContent = !report.restaurants.length ? "Нет доступных ресторанов." :
      (report.has_data ? "" : "За этот период данных нет. Показаны открытые рестораны.");
  } catch (error) {
    if (pending === controller && error.name !== "AbortError") {
      node("status").textContent = "Не удалось загрузить выручку. Попробуй ещё раз.";
    }
  }
}

node("period").addEventListener("change", () => {
  const custom = node("period").value === "custom";
  node("dates").hidden = !custom;
  node("date-from").disabled = node("date-to").disabled = !custom;
});
node("filters").addEventListener("submit", event => { event.preventDefault(); load(); });
node("leave").addEventListener("click", async () => {
  const button = node("leave");
  button.disabled = true;
  pending?.abort();
  pending = null;
  clearReport();
  try {
    if (!(await post("/api/portal/logout", {})).ok) throw new Error();
    window.location.replace("/portal-pilot");
  } catch {
    node("status").textContent = "Не удалось выйти. Попробуй ещё раз.";
    button.disabled = false;
  }
});
window.addEventListener("pagehide", () => {
  pending?.abort();
  pending = null;
  clearReport();
});
window.addEventListener("pageshow", event => { if (event.persisted) load(); });
node("date-from").value = node("date-to").value = moscowDay();
load();
