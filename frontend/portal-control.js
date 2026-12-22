"use strict";
const node = id => document.getElementById(id);
const datetime = new Intl.DateTimeFormat("ru-RU", {
  dateStyle:"short", timeStyle:"short", timeZone:"Europe/Moscow",
});
const percent = new Intl.NumberFormat("ru-RU", {style:"percent", maximumFractionDigits:2});
const completedOnly = document.body.hasAttribute("data-completed-only");
let view = completedOnly ? "completed" : "pending", offset = 0, search = "", pending = null, returnFocus = null;
if (completedOnly) {
  document.querySelector('[data-view="pending"]')?.remove();
  document.querySelector('[data-view="completed"]')?.setAttribute("aria-pressed", "true");
  node("leave").textContent = "На портал";
}

function clearReport() {
  node("report").hidden = true;
  node("report-title").textContent = node("report-total").textContent = "";
  node("sections").replaceChildren();
}
function score(value) {
  return value == null ? "Оценки нет" : percent.format(value / 100);
}
async function request(path, body) {
  pending?.abort();
  const controller = new AbortController();
  pending = controller;
  try {
    const response = await fetch(path, {method:"POST", credentials:"same-origin", cache:"no-store",
      headers:{"Content-Type":"application/json"}, body:JSON.stringify(body), signal:controller.signal});
    if (pending !== controller) return null;
    if (response.status === 401 || response.status === 403) {
      window.location.replace(document.querySelector("header a.brand")?.getAttribute("href") === "/mobile" ? "/mobile" : "/portal-pilot");
      return null;
    }
    const payload = await response.json();
    if (pending !== controller) return null;
    if (!response.ok) {
      node("status").textContent = payload.error || "Данные недоступны.";
      return null;
    }
    return payload;
  } catch (error) {
    if (pending === controller && error.name !== "AbortError") {
      node("status").textContent = "Не удалось загрузить данные. Попробуй ещё раз.";
    }
    return null;
  }
}
function checkRow(check) {
  const li = document.createElement("li"), group = document.createElement("div");
  const title = document.createElement("strong"), meta = document.createElement("p");
  title.textContent = check.title || "Проверка";
  const date = check.completed_at || check.due_at;
  meta.textContent = check.restaurant + (date ? " · " + datetime.format(new Date(date)) + " МСК" : "") +
    (check.completed_at ? " · " + score(check.score) : (check.state === "rework" ? " · Доработка" : ""));
  group.append(title, meta);
  li.append(group);
  if (check.completed_at) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Открыть отчёт";
    button.setAttribute("aria-label", "Открыть отчёт: " + title.textContent);
    button.addEventListener("click", () => openReport(check.id, button));
    li.append(button);
  }
  return li;
}
async function load(reset = true) {
  clearReport();
  if (reset) {
    offset = 0;
    node("checks").replaceChildren();
  }
  node("more").hidden = true;
  node("status").textContent = "Загружаем проверки…";
  const data = await request("/api/portal/control/registry", {mode:view, search, offset});
  if (!data) return;
  for (const check of data.checks) node("checks").append(checkRow(check));
  offset += data.checks.length;
  node("status").textContent = offset ? "" : "Проверок не найдено.";
  node("more").hidden = !data.more;
}
async function openReport(id, button) {
  clearReport();
  node("status").textContent = "Загружаем отчёт…";
  const data = await request("/api/portal/control/report", {id});
  if (!data) return;
  returnFocus = button;
  node("report-title").textContent = data.check.title || "Проверка";
  node("report-total").textContent = data.check.restaurant + " · Итог: " + score(data.check.score);
  for (const section of data.sections) {
    const li = document.createElement("li"), label = document.createElement("strong"), meta = document.createElement("p");
    label.textContent = section.title + " · " + score(section.score);
    meta.textContent = "Пройдено: " + section.passed + " · Замечания: " + section.failed +
      " · Без ответа: " + section.unanswered;
    li.append(label, meta);
    node("sections").append(li);
  }
  node("status").textContent = "";
  node("report").hidden = false;
  node("report-title").focus();
}
for (const button of node("views").querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => {
    view = button.dataset.view;
    for (const option of node("views").querySelectorAll("[data-view]")) {
      option.setAttribute("aria-pressed", String(option === button));
    }
    load();
  });
}
node("filters").addEventListener("submit", event => {
  event.preventDefault();
  search = node("search").value.trim();
  load();
});
node("more").addEventListener("click", () => load(false));
node("close").addEventListener("click", () => { clearReport(); returnFocus?.focus(); });
function clearPage() {
  pending?.abort();
  pending = null;
  clearReport();
  node("checks").replaceChildren();
  node("more").hidden = true;
}
node("leave").addEventListener("click", async () => {
  if (completedOnly) { clearPage(); window.location.replace("/"); return; }
  const button = node("leave");
  button.disabled = true;
  clearPage();
  const result = await request("/api/portal/logout", {});
  if (result) window.location.replace(document.querySelector("header a.brand")?.getAttribute("href") === "/mobile" ? "/mobile" : "/portal-pilot");
  else button.disabled = false;
});
window.addEventListener("pagehide", clearPage);
window.addEventListener("pageshow", event => { if (event.persisted) load(); });
load();
