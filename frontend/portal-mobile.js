"use strict";
// This affects layout only. The Android Wokker wrapper applies system insets in its native parent.
if (/\bAndroid\b[^)]*;\s*wv\b/i.test(navigator.userAgent)) {
  document.documentElement.dataset.portalNative = "";
}
const icons={home:'M3 11 12 4l9 7v9h-6v-6H9v6H3z',profile:'M5 20v-1a7 7 0 0 1 14 0v1M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0',sales:'M4 4v15h16M8 16v-4m4 4V8m4 8v-6m4 6v-8',orders:'m3 7 9-4 9 4v10l-9 4-9-4zm0 0 9 4 9-4m-9 4v10',restaurants:'M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 0 1 16 0zm-5 0a3 3 0 1 0-6 0 3 3 0 0 0 6 0',schedule:'M4 6h16v15H4zM7 3v6m10-6v6M4 11h16',control:'M12 3 21 7v5c0 3-2.6 6.7-9 10-6.4-3.3-9-7-9-10V7l9-4Zm-4 9 2.8 2.8 5-5',academy:'m3 9 9-5 9 5-9 5zM7 12v5c3 2 7 2 10 0v-5',standards:'M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1v15',team:'M4 20v-2a5 5 0 0 1 5-5h1a5 5 0 0 1 5 5v2m1-8a4 4 0 0 1 4 4v3M13 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0',time:'M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0',news:'M4 5h16v14H4zM8 9h8m-8 3h8m-8 3h5'};
const node = id => document.getElementById(id);
const byKey = {
  sales: ["Sales", "/sales", "/sales/mobile"], orders: ["Заказы", "/orders"],
  control: ["Wokker Control", "/control", "/control/mobile"], schedule: ["Расписание", "/schedule"],
  time: ["Табель", "/timesheet"], academy: ["Академия", "/academy"],
  team: ["Моя команда", "/mobile/team"], standards: ["Библиотека стандартов", "/mobile/standards"],
  restaurants: ["Рестораны", "/mobile/directory"], profile: ["Личный кабинет", "/mobile/profile"],
  news: ["Открыть новости", "/mobile/news"], home: ["Главная", "/mobile"],
};
const displayOrder = ["sales", "orders", "control", "schedule", "standards", "team", "time", "academy"];
const shortDate = new Intl.DateTimeFormat("ru", {timeZone:"Europe/Moscow",day:"numeric",month:"long"});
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
  a.dataset.module = key;
  const glyph = document.createElement("span");
  if (kind) glyph.className = "glyph";
  glyph.append(icon(key));
  const title = document.createElement("b");
  title.textContent = name;
  a.append(glyph, title);
  if (key === "sales" && kind === "tile") {
    const hint = document.createElement("small");
    hint.textContent = "Сводка · План · Рейтинг";
    a.setAttribute("aria-label", name);
    a.append(hint);
  }
  return a;
}
function preview(key, kind = "tile", name = byKey[key][0]) {
  const button = document.createElement("button");
  button.type = "button";
  button.disabled = true;
  button.className = kind + " unavailable";
  button.dataset.module = key;
  button.setAttribute("aria-label", name + ", скоро");
  const glyph = document.createElement("span");
  glyph.className = "glyph";
  glyph.append(icon(key));
  const title = document.createElement("b");
  title.textContent = name;
  button.append(glyph, title);
  return button;
}
function clearWorkspace() {
  workspace.hidden = true;
  for (const id of ["sections", "news-preview", "dock"]) node(id).replaceChildren();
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
  if (key === "control") {
    if (user.control_mobile === "/mobile/control") return "/mobile/control";
    return user.control_mobile === mobile ? mobile : null;
  }
  if (key !== "sales" && key !== "orders") return null;
  return grants[key] === path ? mobile || path : null;
}
function updateEmpty() {
  node("empty").hidden = Boolean(node("sections").childElementCount);
}
async function loadStaffCards(current, showTeam) {
  try {
    const response = await request("/api/portal/employee/workdesk", {});
    if (!response.ok || current !== revision) return;
    const staff = await response.json();
    if (current !== revision || staff.profile !== true) return;
    if (showTeam && staff.can_see_team === true) {
      const cards = node("sections");
      cards.insertBefore(link("team", byKey.team[1], "tile"), cards.querySelector('[data-module="time"],[data-module="academy"]'));
      updateEmpty();
    }
    const responseNews = await request("/api/portal/employee/mobile/news", {preview:true});
    const result = responseNews.ok ? await responseNews.json() : null;
    if (current !== revision) return;
    const news = Array.isArray(result?.items) ? result.items[0] : null;
    if (typeof news?.title !== "string" || !news.title.trim()) return;
    const teaser = preview("news", "news-link", news.title.trim());
    const title = teaser.querySelector("b"), copy = document.createElement("div");
    copy.append(title);
    if (typeof news.created_at === "string") {
      const date = new Date(news.created_at);
      if (Number.isFinite(date.getTime())) {
        const caption = document.createElement("small");
        caption.textContent = shortDate.format(date);
        copy.append(caption);
      }
    }
    teaser.append(copy);
    node("news-preview").replaceChildren(teaser);
    node("news").hidden = false;
  } catch {
    // The existing authorized modules remain usable when preview data is unavailable.
  }
}
function draw(user, current) {
  const grants = user.connected_modules || {}, staff = grants.staff === "/employer";
  clearWorkspace();
  const closed = new Set();
  if (staff && user.workdesk_role !== "secret_guest") {
    closed.add("standards");
    for (const key of ["schedule", "time", "academy"]) {
      if (grants[key] === byKey[key][1]) closed.add(key);
    }
    const position = String(user.position || "").trim().toLowerCase().replace(/\s+/g," ");
    if (position === "повар холодного цеха" || position === "повар горячего цеха") closed.add("schedule");
    if (user.workdesk_role === "manager") {
      closed.add("sales");
      closed.add("time");
    }
  }
  for (const key of displayOrder) {
    const target = targetFor(key, user, grants);
    if (closed.has(key)) node("sections").append(preview(key));
    else if (target) {
      const tile = link(key, target, "tile");
      if (target === "/mobile/control") {
        const description = document.createElement("small");
        description.id = "control-mode";
        description.textContent = "Проверки и отчёты · Просмотр";
        tile.setAttribute("aria-label", byKey.control[0]);
        tile.setAttribute("aria-describedby", description.id);
        tile.append(description);
      }
      node("sections").append(tile);
    }
  }
  const firstPreview = node("sections").querySelector("button.unavailable");
  if (firstPreview) {
    const soon = document.createElement("h3");
    soon.className = "soon";
    soon.textContent = "Скоро";
    firstPreview.before(soon);
  }
  updateEmpty();
  const dock = node("dock");
  const home = link("home", byKey.home[1], "sel");
  home.querySelector("span").classList.remove("glyph");
  home.setAttribute("aria-current", "page");
  dock.append(home);
  if (staff) {
    for (const [key, name] of [["restaurants", "Рестораны"], ["profile", "Профиль"]]) {
      dock.append(link(key, byKey[key][1], "", name));
    }
    void loadStaffCards(current, teamRoles.has(user.workdesk_role));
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
