"use strict";
// This affects layout only. The Android Wokker wrapper applies system insets in its native parent.
if (/\bAndroid\b[^)]*;\s*wv\b/i.test(navigator.userAgent)) {
  document.documentElement.dataset.portalNative = "";
}
const icons={home:'M3 11 12 4l9 7v9h-6v-6H9v6H3z',profile:'M5 20v-1a7 7 0 0 1 14 0v1M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0',sales:'M4 4v15h16M8 16v-4m4 4V8m4 8v-6m4 6v-8',orders:'m3 7 9-4 9 4v10l-9 4-9-4zm0 0 9 4 9-4m-9 4v10',restaurants:'M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 0 1 16 0zm-5 0a3 3 0 1 0-6 0 3 3 0 0 0 6 0',schedule:'M4 6h16v15H4zM7 3v6m10-6v6M4 11h16',control:'M5 4h14v16H5zM8 12l3 3 5-6',academy:'m3 9 9-5 9 5-9 5zM7 12v5c3 2 7 2 10 0v-5',standards:'M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1v15',team:'M4 20v-2a5 5 0 0 1 5-5h1a5 5 0 0 1 5 5v2m1-8a4 4 0 0 1 4 4v3M13 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0',time:'M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0',news:'M4 5h16v14H4zM8 9h8m-8 3h8m-8 3h5'};
const node = id => document.getElementById(id);
const byKey = {
  sales: ["Sales", "/sales", "/sales/mobile"], orders: ["Заказы", "/orders"],
  control: ["Wokker Control", "/control", "/control/mobile"], schedule: ["Расписание", "/schedule"],
  time: ["Табель", "/timesheet"], academy: ["Академия", "/academy"],
  team: ["Моя команда", "/mobile/team"], standards: ["Библиотека стандартов", "/mobile/standards"],
  restaurants: ["Рестораны", "/mobile/directory"], profile: ["Личный кабинет", "/mobile/profile"],
  news: ["Открыть новости", "/mobile/news"], home: ["Главная", "/mobile"],
};
const groups = [
  ["Работа ресторана", ["sales", "orders", "control"]],
  ["Команда", ["schedule", "time", "team"]],
  ["Обучение", ["academy", "standards"]],
];
const teamRoles = new Set(["manager", "territory_manager", "hr", "project_lead", "owner"]);
const timeOut = 12000;
let revision = 0;
const workspace = node("workspace"), entry = node("entry"), status = node("status");
function request(path, body) {
  const post = body !== undefined;
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), timeOut);
  return fetch(path, {
    method: post ? "POST" : "GET", signal: abort.signal,
    credentials: "same-origin", cache: "no-store",
    ...(post ? {headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {}),
  }).finally(() => clearTimeout(timer));
}
function icon(key) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", icons[key] || icons.home);
  svg.append(path);
  return svg;
}
function link(key, url, kind, name = byKey[key][0]) {
  const a = document.createElement("a");
  a.href = url;
  a.className = kind;
  const glyph = document.createElement("span");
  if (kind) glyph.className = "glyph";
  glyph.append(icon(key));
  const title = document.createElement("b");
  title.textContent = name;
  a.append(glyph, title);
  return a;
}
function clearWorkspace() {
  workspace.hidden = true;
  for (const id of ["sections", "news", "dock"]) node(id).replaceChildren();
  node("news").hidden = true;
}
function showLogin(message = "") {
  clearWorkspace();
  node("password").value = "";
  entry.hidden = false;
  status.textContent = message;
}
function targetFor(key, user, grants) {
  const [, path, mobile] = byKey[key];
  if (key === "control") return [mobile, "/control/portal-mobile"].includes(user.control_mobile) ? user.control_mobile : null;
  if (key === "standards") return grants.staff === "/employer" ? path : null;
  if (key === "team") return null;
  return grants[key] === path ? mobile || path : null;
}
function updateGroup(group, cards) {
  cards.dataset.count = String(cards.childElementCount);
  group.hidden = !cards.childElementCount;
  node("empty").hidden = Boolean(node("sections").querySelector(".module-group:not([hidden])"));
}
async function loadStaffCards(current, showTeam, teamGroup, teamCards) {
  try {
    const response = await request("/api/portal/employee/workdesk", {});
    if (!response.ok || current !== revision) return;
    const staff = await response.json();
    if (current !== revision || staff.profile !== true) return;
    if (showTeam && staff.can_see_team === true) {
      teamCards.append(link("team", byKey.team[1], "tile"));
      updateGroup(teamGroup, teamCards);
    }
    const responseNews = await request("/api/portal/employee/mobile/news", {preview:true});
    const result = responseNews.ok ? await responseNews.json() : null;
    if (current !== revision) return;
    const news = Array.isArray(result?.items) ? result.items[0] : null;
    if (typeof news?.title !== "string" || !news.title.trim()) return;
    const target = byKey.news[1] + (Number.isSafeInteger(news.id) && news.id > 0 ? "#record-"+news.id : "");
    const preview = link("news", target, "news-link", news.title.trim());
    const caption = document.createElement("small");
    caption.textContent = "Новости Wokker";
    const title = preview.querySelector("b"), copy = document.createElement("div");
    copy.append(caption, title);
    preview.append(copy);
    node("news").append(preview);
    node("news").hidden = false;
  } catch {
    // The existing authorized modules remain usable when preview data is unavailable.
  }
}
function guestText(parent, tag, value) {
  const element = document.createElement(tag);
  element.textContent = value; parent.append(element); return element;
}
function guestDock(view) {
  const dock = node("dock");
  for (const [key, label, href] of [
    ["home", "Главная", "/mobile"], ["restaurants", "Рестораны", "/mobile?guest=restaurants"],
    ["profile", "Профиль", "/mobile?guest=profile"],
  ]) {
    const item = link(key, href, key === view ? "sel" : "", label);
    if (key === view) item.setAttribute("aria-current", "page");
    dock.append(item);
  }
}
async function guestContent(view, current, container) {
  try {
    const response = await request("/api/portal/guest/control/" + view);
    if (current !== revision) return;
    if (response.status === 401 || response.status === 403) { showLogin("Войдите снова."); return; }
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (current !== revision) return;
    container.replaceChildren();
    if (view === "profile") {
      const account = guestText(container, "div", "");
      account.className = "card";
      guestText(account, "strong", String(data.full_name || ""));
      guestText(account, "p", "Тайный гость").className = "notice";
      const leave = guestText(account, "button", "Выйти из Wokker");
      leave.className = "primary"; leave.type = "button";
      const logoutStatus = guestText(account, "p", "");
      logoutStatus.setAttribute("role", "status");
      leave.onclick = async () => {
        leave.disabled = true;
        try {
          if (!(await request("/api/portal/logout", {})).ok) throw new Error();
          ++revision; history.replaceState(null, "", "/mobile"); showLogin();
          node("username").focus();
        } catch { logoutStatus.textContent = "Не удалось выйти. Попробуйте ещё раз."; leave.disabled = false; }
      };
    } else {
      const list = Array.isArray(data.restaurants) ? data.restaurants : [];
      if (!list.length) guestText(container, "p", "Нет доступных ресторанов.");
      for (const restaurant of list) {
        const card = guestText(container, "details", "");
        card.className = "card";
        guestText(card, "summary", String(restaurant.name || ""));
        const address = String(restaurant.address || "");
        if (address) guestText(card, "p", address);
        const phone = String(restaurant.phone || ""), digits = phone.replace(/[^+0-9]/g, "");
        if (/^\+?\d{6,16}$/.test(digits)) guestText(card, "a", phone).href = "tel:" + digits;
        const org = String(restaurant.org || "").replace(/^\/+|\/+$/g, "");
        const map = /^(?:[\w-]+\/)?\d{3,}$/.test(org) ? "https://yandex.ru/maps/org/" + org :
          address ? "https://yandex.ru/maps/?text=" + encodeURIComponent(address) : "";
        if (map) {
          const anchor = guestText(card, "a", "Открыть в Яндекс Картах");
          anchor.href = map; anchor.target = "_blank"; anchor.rel = "noopener noreferrer";
        }
      }
    }
  } catch {
    if (current === revision) container.textContent = "Не удалось загрузить. Попробуйте обновить страницу.";
  }
}
function drawGuest(user, current) {
  clearWorkspace();
  const raw = new URLSearchParams(location.search).get("guest");
  const view = ["restaurants", "profile"].includes(raw) ? raw : "home";
  node("sections-heading").textContent = {home: "Разделы", restaurants: "Рестораны", profile: "Профиль"}[view];
  node("empty").hidden = true;
  if (view === "home" && user.control_mobile === "/control/portal-mobile") {
    node("sections").append(link("control", user.control_mobile, "tile", "Проверки"));
  } else if (view !== "home") {
    const box = guestText(node("sections"), "div", "Загружаем…");
    box.className = "guest-content";
    void guestContent(view, current, box);
  }
  guestDock(view); entry.hidden = true; status.textContent = ""; workspace.hidden = false;
}
function draw(user, current) {
  if (user.control_guest === true) { drawGuest(user, current); return; }
  node("sections-heading").textContent = "Разделы";
  const grants = user.connected_modules || {}, staff = grants.staff === "/employer";
  clearWorkspace();
  let teamGroup, teamCards;
  for (const [label, keys] of groups) {
    const group = document.createElement("section"), heading = document.createElement("h2");
    const cards = document.createElement("div");
    group.className = "module-group"; heading.textContent = label;
    cards.className = "grid";
    for (const key of keys) {
      const target = targetFor(key, user, grants);
      if (target) cards.append(link(key, target, "tile"));
    }
    if (keys.includes("team")) { teamGroup = group; teamCards = cards; }
    group.append(heading, cards);
    node("sections").append(group);
    updateGroup(group, cards);
  }
  const dock = node("dock");
  const home = link("home", byKey.home[1], "sel");
  home.querySelector("span").classList.remove("glyph");
  home.setAttribute("aria-current", "page");
  dock.append(home);
  if (staff) {
    for (const [key, name] of [["restaurants", "Рестораны"], ["profile", "Профиль"]]) {
      dock.append(link(key, byKey[key][1], "", name));
    }
    void loadStaffCards(current, teamRoles.has(user.workdesk_role), teamGroup, teamCards);
  }
  entry.hidden = true;
  status.textContent = "";
  workspace.hidden = false;
}
async function load() {
  const current = ++revision;
  try {
    const response = await request("/api/portal/mobile/workspace");
    if (current !== revision) return;
    if (response.status === 401) return showLogin();
    if (!response.ok) throw new Error();
    const user = await response.json();
    if (current === revision) draw(user, current);
  } catch {
    if (current === revision) showLogin("Портал временно недоступен. Проверьте подключение.");
  }
}
node("login").addEventListener("submit", async event => {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button");
  if (button.disabled) return;
  button.disabled = true;
  status.textContent = "Входим…";
  try {
    const response = await request("/api/portal/mobile/login", {
      login: node("username").value.trim(), password: node("password").value,
    });
    if (response.ok) {
      node("username").value = "";
      await load();
    } else {
      status.textContent = ({400: "Проверьте логин и пароль.", 401: "Неверный логин или пароль.",
        403: "Этот вход доступен сотрудникам.", 429: "Слишком много попыток. Попробуйте позже."})[response.status]
        || "Вход временно недоступен.";
    }
  } catch {
    status.textContent = "Не удалось связаться с порталом. Попробуйте ещё раз.";
  } finally {
    node("password").value = "";
    button.disabled = false;
  }
});
window.addEventListener("pagehide", () => { ++revision; clearWorkspace(); });
window.addEventListener("pageshow", event => { if (event.persisted) void load(); });
void load();
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js", {updateViaCache: "none"}).catch(() => {});
}
