"use strict";
const node = id => document.getElementById(id);
const money = new Intl.NumberFormat("ru-RU", {style: "currency", currency: "RUB"});
const displayDate = new Intl.DateTimeFormat("ru-RU", {day: "numeric", month: "long", year: "numeric", timeZone: "UTC"});
const percent = new Intl.NumberFormat("ru-RU", {style: "percent", maximumFractionDigits: 1});
let mode = "overview";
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
  node("details").hidden = true;
  node("details-title").textContent = "";
  node("details-meta").textContent = "";
  node("details-rows").replaceChildren();
}

function dates() {
  const period = node("period").value;
  if (period === "custom") return {date_from: node("date-from").value, date_to: node("date-to").value};
  const day = moscowDay(period === "yesterday" ? -1 : 0);
  const days = {"7d": 7, "30d": 30}[period] || 1;
  return {date_from: days === 1 ? day : moscowDay(1 - days), date_to: day};
}

function labelDates(first, last) {
  const label = displayDate.format(new Date(first));
  return first === last ? label : label + " – " + displayDate.format(new Date(last));
}

function showOverview(report) {
  const period = labelDates(report.date_from, report.date_to);
  const through = report.cutoff_hour == null ? "" : " · завершённые часы до " +
    String(report.cutoff_hour).padStart(2, "0") + ":00 МСК";
  node("as-of").textContent = period + through;
  node("total").textContent = report.has_data && report.turnover != null ? money.format(report.turnover) : "—";
  for (const row of report.restaurants) {
    const tr = node("rows").insertRow();
    tr.insertCell().textContent = row.name;
    tr.insertCell().textContent = row.turnover != null && report.has_data ? money.format(row.turnover) : "—";
  }
  node("restaurants").hidden = !report.restaurants.length;
  node("report").hidden = !report.restaurants.length;
  const c = report.history_coverage;
  const partial = c && c.requested_point_days > c.stored_point_days;
  node("status").textContent = !report.restaurants.length ? "Нет доступных ресторанов." :
    !report.has_data ? "За этот период данных нет. Показаны открытые рестораны." :
    partial ? "Итог только по сохранённым записям: " + c.stored_point_days +
      " из " + c.requested_point_days + " пар «ресторан × день»." : "";
}

function detail(name, value, note) {
  const li = document.createElement("li"), group = document.createElement("div");
  const title = document.createElement("strong"), amount = document.createElement("strong");
  title.textContent = name;
  amount.textContent = value;
  group.append(title);
  if (note) {
    const line = document.createElement("p");
    line.textContent = note;
    group.append(line);
  }
  li.append(group, amount);
  node("details-rows").append(li);
}

function showPlans(data, isHall) {
  node("details-title").textContent = "План-факт";
  node("details-meta").textContent = labelDates(data.date_from, data.date_to) +
    (data.intraday ? " · темп на время последней выгрузки" : "");
  const configured = !isHall || data.hall_configured;
  const rows = data.restaurants.map(row => {
    const pace = row.pace || {};
    const plan = data.intraday ? pace.plan_to_now : row.plan;
    const fact = data.intraday ? pace.actual : (row.actual ?? 0);
    const complete = data.intraday ? plan != null && fact != null :
      row.plan_days === data.days && (row.actual_days === 0 || row.actual_days === data.days);
    const ratio = configured && complete && plan > 0 ? fact / plan : null;
    return {row, pace, ratio, fact, plan};
  }).sort((a,b) => (b.ratio ?? -Infinity) - (a.ratio ?? -Infinity) || a.row.name.localeCompare(b.row.name, "ru"));
  for (const {row, pace, ratio, fact, plan} of rows) {
    const shownFact = data.intraday && pace.actual != null ? pace.actual : (row.actual ?? 0);
    const factLabel = configured ? money.format(shownFact) : "—";
    const budget = row.plan == null ? "План не задан" : "План " + money.format(row.plan);
    const compare = ratio != null ? (data.intraday ? " · на " + pace.as_of + " МСК: " : " · Δ ") +
      ((fact - plan) > 0 ? "+" : "") + money.format(fact - plan) :
      (row.plan != null && data.intraday ? " · нет сравнения к этому часу" :
      (row.plan != null && row.plan_days < data.days ? " · план задан не на все дни" :
      (row.actual_days > 0 && row.actual_days < data.days ? " · неполные данные" : "")));
    detail(row.name, ratio == null ? factLabel : percent.format(ratio),
      "Факт " + factLabel + " · " + budget + (configured ? compare : ""));
  }
  showDetails(rows, isHall && !data.hall_configured ? "Канал «Зал» не настроен в Sales." : "");
}

function showRating(data, requestedDates) {
  node("details-title").textContent = "Рейтинг продаж";
  node("details-meta").textContent = labelDates(requestedDates.date_from, requestedDates.date_to) +
    " · только касса" + (data.period_goal == null ? "" : " · план на ресторан: " + data.period_goal);
  for (const row of data.rows) {
    if (row.quantity != null) detail(row.name, String(row.quantity), "");
    else if (row.last_known_quantity != null) detail(row.name, String(row.last_known_quantity), row.partial ? "Неполные данные · не обновились" : "Последние данные, не обновились");
    else if (row.confirmed_quantity != null) detail(row.name, String(row.confirmed_quantity), "Подтверждённая часть · неполные данные");
    else detail(row.name, "—", "Нет данных");
  }
  showDetails(data.rows, data.configured ? "" : "Категория не настроена в Sales.");
}

function showDetails(rows, warning) {
  node("details").hidden = !rows.length;
  node("status").textContent = rows.length ? warning : "Нет доступных ресторанов.";
}

async function load() {
  pending?.abort();
  const controller = new AbortController();
  pending = controller;
  clearReport();
  node("status").textContent = "Загружаем отчёт…";
  const view = mode;
  const period = node("period").value, selectedDates = dates();
  const body = view === "plans" ? {...selectedDates, channel: node("plan-channel").value} :
    view === "rating" ? {...selectedDates, category: node("category").value, restaurant_keys: []} :
    {period, channel: node("channel").value, ...(period === "custom" ? selectedDates : {})};
  try {
    const response = await post("/api/portal/sales/" + view, body, controller.signal);
    if (pending !== controller) return;
    if (response.status === 401 || response.status === 403) {
      window.location.replace("/portal-pilot");
      return;
    }
    const report = await response.json();
    if (pending !== controller) return;
    if (response.status === 400 || response.status === 503) {
      node("status").textContent = report.error || "Проверь выбранный период.";
      return;
    }
    if (!response.ok) throw new Error();
    if (view === "overview") showOverview(report);
    else if (view === "plans") showPlans(report.data, body.channel === "hall");
    else showRating(report, selectedDates);
  } catch (error) {
    if (pending === controller && error.name !== "AbortError") {
      node("status").textContent = "Не удалось загрузить отчёт. Попробуй ещё раз.";
    }
  }
}

node("period").addEventListener("change", () => {
  const custom = node("period").value === "custom";
  node("dates").hidden = !custom;
  node("date-from").disabled = node("date-to").disabled = !custom;
});
for (const button of node("views").querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => {
    mode = button.dataset.view;
    for (const item of node("views").querySelectorAll("[data-view]")) {
      item.setAttribute("aria-pressed", String(item === button));
    }
    node("channel-label").hidden = mode !== "overview";
    node("plan-channel-label").hidden = mode !== "plans";
    node("category-label").hidden = mode !== "rating";
    if (node("filters").checkValidity()) load();
    else {
      pending?.abort();
      pending = null;
      clearReport();
      node("status").textContent = "Укажи даты начала и окончания.";
    }
  });
}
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
