"use strict";
const $ = id => document.getElementById(id);
const money = new Intl.NumberFormat("ru-RU", {style:"currency",currency:"RUB"});
const moscow = new Intl.DateTimeFormat("sv", {timeZone:"Europe/Moscow",year:"numeric",month:"2-digit",day:"2-digit"});
const today = moscow.format(new Date());
$("start").value = $("end").value = $("start").max = $("end").max = today;
let active;
function clear() {
  $("report").hidden = true;
  $("restaurants").replaceChildren();
  $("total").textContent = "";
}
async function load() {
  active?.abort();
  const query = new URLSearchParams({date_from:$("start").value,date_to:$("end").value});
  const request = active = new AbortController();
  clear();
  $("status").textContent = "Загружаем товарооборот…";
  try {
    const response = await fetch("/api/portal/sales/network-turnover?" + query, {
      credentials:"same-origin",cache:"no-store",signal:request.signal,
    });
    if (request !== active) return;
    if (response.status === 401 || response.status === 403) {
      location.replace("/");
      return;
    }
    const result = await response.json();
    if (request !== active) return;
    if (!response.ok) {
      $("status").textContent = response.status === 400 ? result.error : "Не удалось загрузить. Попробуй ещё раз.";
      return;
    }
    for (const restaurant of result.restaurants) {
      const row = $("restaurants").insertRow();
      row.insertCell().textContent = restaurant.name;
      row.insertCell().textContent = restaurant.has_data ? money.format(restaurant.turnover) : "—";
    }
    $("total").textContent = result.has_data ? money.format(result.total) : "—";
    $("status").textContent = result.has_data ? "" : "За этот период данных нет.";
    $("report").hidden = false;
  } catch {
    if (request === active) $("status").textContent = "Не удалось загрузить. Попробуй ещё раз.";
  }
}
$("filters").addEventListener("submit", event => {event.preventDefault(); void load();});
addEventListener("pagehide", () => {active?.abort(); active = null; clear();});
void load();
