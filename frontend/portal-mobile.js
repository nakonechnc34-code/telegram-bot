"use strict";
const icons={home:'M3 11 12 4l9 7v9h-6v-6H9v6H3z',profile:'M5 20v-1a7 7 0 0 1 14 0v1M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0',sales:'M4 4v15h16M8 16v-4m4 4V8m4 8v-6m4 6v-8',orders:'m3 7 9-4 9 4v10l-9 4-9-4zm0 0 9 4 9-4m-9 4v10',restaurants:'M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 0 1 16 0zm-5 0a3 3 0 1 0-6 0 3 3 0 0 0 6 0',schedule:'M4 6h16v15H4zM7 3v6m10-6v6M4 11h16',control:'M5 4h14v16H5zM8 12l3 3 5-6',academy:'m3 9 9-5 9 5-9 5zM7 12v5c3 2 7 2 10 0v-5',standards:'M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1v15',team:'M4 20v-2a5 5 0 0 1 5-5h1a5 5 0 0 1 5 5v2m1-8a4 4 0 0 1 4 4v3M13 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0',time:'M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0',news:'M4 5h16v14H4zM8 9h8m-8 3h8m-8 3h5'};
const node = id => document.getElementById(id);
const byKey = {
  sales: ["Sales", "/sales", "/sales/mobile"], orders: ["Заказы", "/orders"],
  control: ["Wokker Control", "/control", "/control/mobile"], schedule: ["Расписание", "/schedule"],
  time: ["Табель", "/timesheet"], academy: ["Академия", "/academy"],
  team: ["Моя команда", "/employer?view=team"], standards: ["Библиотека стандартов", "/employer?view=standards"],
  restaurants: ["Рестораны", "/employer?view=directory"], profile: ["Личный кабинет", "/employer?view=profile"],
  news: ["Открыть новости", "/employer?view=news"], home: ["Главная", "/mobile"],
};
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
  for (const id of ["sections", "links", "news-link", "dock", "position", "welcome"]) node(id).replaceChildren();
}
function showLogin(message = "") {
  clearWorkspace();
  node("password").value = "";
  entry.hidden = false;
  status.textContent = message;
}
function draw(user) {
  const grants = user.connected_modules || {};
  clearWorkspace();
  node("welcome").textContent = user.name || "Рабочий стол";
  node("position").textContent = user.position || "Рабочий стол";
  for (const key of ["sales", "orders", "control", "schedule", "time", "academy"]) {
    const [, path, mobile] = byKey[key];
    const target = key === "control" ?
      [mobile, "/control/portal-mobile"].includes(user.control_mobile) && user.control_mobile :
      grants[key] === path && (mobile || path);
    if (target) node("sections").append(link(key, target, "tile"));
  }
  node("empty").hidden = node("sections").childElementCount > 0;
  const staff = grants.staff === "/employer";
  node("resources").hidden = !staff;
  node("news").hidden = !staff;
  const dock = node("dock");
  const home = link("home", byKey.home[1], "sel");
  home.querySelector("span").classList.remove("glyph");
  home.setAttribute("aria-current", "page");
  dock.append(home);
  if (staff) {
    const keys = ["standards", "restaurants", "profile"];
    if (["manager", "territory_manager", "hr", "project_lead", "owner"].includes(user.workdesk_role)) keys.unshift("team");
    for (const key of keys) node("links").append(link(key, byKey[key][1], "row"));
    node("news-link").append(link("news", byKey.news[1], "row"));
    for (const [key, name] of [["restaurants","Рестораны"], ["profile","Профиль"]]) {
      dock.append(link(key, byKey[key][1], "", name));
    }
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
    if (current === revision) draw(user);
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
node("leave").addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    if (!(await request("/api/portal/logout", {})).ok) throw new Error();
    ++revision;
    showLogin();
    node("username").focus();
  } catch {
    status.textContent = "Не удалось выйти. Попробуйте ещё раз.";
  } finally {
    button.disabled = false;
  }
});
window.addEventListener("pagehide", () => { ++revision; clearWorkspace(); });
window.addEventListener("pageshow", event => { if (event.persisted) void load(); });
void load();
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js", {updateViaCache: "none"}).catch(() => {});
}
