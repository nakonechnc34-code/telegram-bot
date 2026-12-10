"use strict";
const node = id => document.getElementById(id);
const sections = [
  ["staff", "Личный кабинет", "/employer", "/portal-pilot/employee"],
  ["academy", "Академия", "/academy", "/portal-pilot/academy"],
  ["orders", "Заказы", "/orders", "/portal-pilot/orders"],
  ["sales", "Sales", "/sales", "/portal-pilot/sales"],
  ["time", "Табель", "/timesheet", "/portal-pilot/timesheet"],
  ["schedule", "Расписание", "/schedule", "/portal-pilot/schedule"],
  ["control", "Control", "/control", "/portal-pilot/control"],
  ["admin", "Админ-панель", "/admin", null],
];
const atHome = location.pathname === "/";
document.documentElement.classList.toggle("portal-primary", atHome);

const password = node("password"), passwordToggle = node("entry-password-toggle");
const desktopEntry = matchMedia("(min-width: 741px) and (hover: hover) and (pointer: fine)");
function setPasswordVisible(visible) {
  password.type = visible ? "text" : "password";
  passwordToggle?.setAttribute("aria-label", visible ? "Скрыть пароль" : "Показать пароль");
  passwordToggle?.setAttribute("aria-pressed", String(visible));
}
passwordToggle?.addEventListener("click", () => {
  if (atHome && desktopEntry.matches) setPasswordVisible(password.type === "password");
});
desktopEntry.addEventListener("change", () => setPasswordVisible(false));

async function request(path, body) {
  const options = {credentials: "same-origin", cache: "no-store"};
  if (body !== undefined) Object.assign(options, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
  });
  return fetch(path, options);
}

const plainBrand = document.querySelector(".bar .brand")?.cloneNode(true);
const icons = Object.fromEntries([...document.querySelectorAll(".entry-catalog li")]
  .map(el => [el.textContent.trim(), el.querySelector("svg")]));
const resourceIconPaths = {
  "Моя команда": "M16 20v-1a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v1M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm13 9v-1a4 4 0 0 0-3-4m-2-12a4 4 0 0 1 0 8",
  "Библиотека стандартов": "M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1v15",
  "Рестораны": "M20 10c0 5-8 11-8 11s-8-6-8-11a8 8 0 1 1 16 0Zm-5 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z",
  "Табель": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-14v5l3 2",
};
let workspaceVersion = 0;
let workdeskEvents = [];
const iconFor = (name, fallback = "Кабинет") => {
  const box = document.createElement("span");
  box.className = "desk-icon";
  box.setAttribute("aria-hidden", "true");
  if (resourceIconPaths[name]) {
    const ns = "http://www.w3.org/2000/svg";
    const icon = document.createElementNS(ns, "svg"), path = document.createElementNS(ns, "path");
    icon.setAttribute("viewBox", "0 0 24 24");
    path.setAttribute("d", resourceIconPaths[name]);
    icon.append(path);
    box.append(icon);
    return box;
  }
  const source = icons[name] || icons[fallback];
  if (source) box.append(source.cloneNode(true));
  return box;
};
function brandFor(working) {
  const target = document.querySelector(".bar .brand");
  if (!target || !plainBrand) return;
  if (!working) { target.replaceWith(plainBrand.cloneNode(true)); return; }
  const smile = document.querySelector(".entry-smile")?.cloneNode(true);
  if (!smile) return;
  smile.removeAttribute("class");
  const identity = document.createElement("span");
  const title = document.createElement("strong"), subtitle = document.createElement("small");
  title.textContent = "Корпоративная система";
  subtitle.textContent = "сети ресторанов Wokker";
  identity.append(title, subtitle);
  target.replaceChildren(smile, identity);
}
function appendTile(list, name, path, subtitle, iconName = name) {
  const tile = document.createElement("li"), link = document.createElement("a");
  link.href = path;
  if (name === "Библиотека стандартов") link.className = "standards-link";
  const text = document.createElement("span");
  text.textContent = name;
  if (subtitle) {
    const small = document.createElement("small");
    small.textContent = subtitle;
    text.append(small);
  }
  link.append(iconFor(iconName), text);
  tile.append(link);
  list.append(tile);
}
function clearWorkdesk() {
  node("workdesk-actions").hidden = true;
  for (const id of ["workdesk-admin", "workdesk-profile", "workdesk-personal", "workdesk-resources", "workdesk-side", "workdesk-shift", "workdesk-tasks", "workdesk-events", "workdesk-news"]) {
    node(id).hidden = true;
  }
  for (const id of ["resources", "news-links", "personal-cards", "event-links"]) node(id).replaceChildren();
  for (const id of ["workdesk-admin", "workdesk-profile", "order-shortcut", "all-news"]) node(id).removeAttribute("href");
  node("workdesk-name").textContent = "";
  workdeskEvents = [];
  document.documentElement.classList.remove("workdesk");
  brandFor(false);
}
function showLogin(message = "") {
  workspaceVersion++;
  clearWorkdesk();
  node("workspace").hidden = true;
  node("leave").hidden = true;
  node("entry").hidden = false;
  node("welcome").textContent = "";
  node("position").textContent = "";
  node("sections").replaceChildren();
  node("status").textContent = message;
}
function renderWorkdeskEvents(actionOnly = false) {
  node("events-all").setAttribute("aria-pressed", String(!actionOnly));
  node("events-action").setAttribute("aria-pressed", String(actionOnly));
  const list = node("event-links");
  list.replaceChildren();
  const events = workdeskEvents.filter(e => !actionOnly || e.action === true);
  for (const event of events) {
    const row = document.createElement("li"), link = document.createElement("a");
    const [, label, target] = sections.find(s => s[0] === event.module);
    link.href = target;
    link.textContent = event.title;
    const small = document.createElement("small");
    const when = new Date(event.time);
    small.textContent = [event.restaurant, label, Number.isNaN(when.getTime()) ? "" :
      when.toLocaleString("ru-RU", {timeZone:"Europe/Moscow", day:"numeric", month:"short", hour:"2-digit", minute:"2-digit"})]
      .filter(Boolean).join(" · ");
    row.append(link, small);
    list.append(row);
  }
  if (!list.children.length) {
    const row = document.createElement("li");
    row.textContent = actionOnly ? "Нет срочных событий" : "Нет новых событий";
    list.append(row);
  }
}
node("events-all").addEventListener("click", () => renderWorkdeskEvents());
node("events-action").addEventListener("click", () => renderWorkdeskEvents(true));
async function loadWorkdeskEvents(version, attached) {
  try {
    const response = await request("/api/portal/workdesk/events");
    if (!response.ok || version !== workspaceVersion) return;
    const data = await response.json();
    if (version !== workspaceVersion || !Array.isArray(data.events)) return;
    workdeskEvents = data.events.filter(e => sections.some(([key,,url]) => key === e.module && attached?.[key] === url));
    renderWorkdeskEvents();
    node("workdesk-events").hidden = false;
    node("workdesk-side").hidden = false;
  } catch {
    // Events must not block opening authorized modules.
  }
}
async function loadWorkdeskStaff(version, role) {
  try {
    const response = await request("/api/portal/employee/workdesk", {});
    if (!response.ok || version !== workspaceVersion) return;
    const staff = await response.json();
    if (version !== workspaceVersion || !staff.profile) return;
    if (staff.personal && ["employee", "other"].includes(role)) {
      const {shift, approved_minutes} = staff.personal;
      const clock = n => String(Math.floor(n / 60)).padStart(2, "0") + ":" + String(n % 60).padStart(2, "0");
      const items = [
        ["Следующая смена", shift ? clock(shift.start) + "–" + clock(shift.end) : "Нет назначенных смен",
          shift ? shift.date.split("-").reverse().join(".") + " · " + shift.restaurant : ""],
        ["Мои часы", Number.isInteger(approved_minutes)
          ? Math.floor(approved_minutes / 60) + " ч " + (approved_minutes % 60) + " мин" : "Нет утверждённых часов",
          "По утверждённому табелю за текущий месяц"],
      ];
      for (const [label, value, note] of items) {
        const card = document.createElement("li"), strong = document.createElement("strong"), small = document.createElement("small");
        card.textContent = label;
        strong.textContent = value;
        small.textContent = note;
        card.append(strong, small);
        node("personal-cards").append(card);
      }
      node("workdesk-personal").hidden = false;
    }
    const shortcuts = node("resources");
    if (staff.can_see_team === true && ["manager", "territory_manager", "hr", "project_lead", "owner"].includes(role)) {
      appendTile(shortcuts, "Моя команда", "/employer?view=team",
        role === "manager" ? "Сотрудники моего ресторана" : "Сотрудники");
    }
    appendTile(shortcuts, "Библиотека стандартов", "/employer?view=standards", "Регламенты и инструкции");
    if (role !== "manager") appendTile(shortcuts, "Рестораны", "/employer?view=restaurants", "Адреса и телефоны");
    node("workdesk-resources").hidden = false;
    const list = node("news-links");
    for (const news of (Array.isArray(staff.news) ? staff.news : []).filter(n => n.status === "published").slice(0, 3)) {
      const row = document.createElement("li");
      row.textContent = news.title || "Новость Wokker";
      list.append(row);
    }
    if (!list.children.length) {
      const row = document.createElement("li");
      row.textContent = "Пока нет новостей";
      list.append(row);
    }
    node("all-news").href = "/employer?view=news";
    node("workdesk-news").hidden = false;
    node("workdesk-side").hidden = false;
  } catch {
    // Primary navigation remains available if this optional employee section fails to load.
  }
}
async function loadWorkspace() {
  const version = ++workspaceVersion;
  const response = await request("/api/portal/workspace");
  if (version !== workspaceVersion) return;
  if (response.status === 401) return showLogin();
  if (!response.ok) throw new Error("workspace");
  const user = await response.json();
  if (version !== workspaceVersion) return;
  const role = user.workdesk_role;
  const redesigned = atHome && typeof role === "string" && role !== "secret_guest";
  clearWorkdesk();
  node("welcome").textContent = redesigned ? "Рабочий стол" : user.name ? "Здравствуйте, " + user.name : "Добро пожаловать";
  node("position").textContent = redesigned ? "" : user.position;
  node("module-title").textContent = redesigned ? "Системы Wokker" : "Доступные разделы";
  node("sections").replaceChildren();
  if (redesigned) {
    document.documentElement.classList.add("workdesk");
    brandFor(true);
    node("workdesk-actions").hidden = false;
  }
  const ordered = redesigned && role === "manager"
    ? ["schedule", "orders", "academy", "staff", "admin"].map(key => sections.find(item => item[0] === key))
    : sections;
  for (const [key, name, original, prior] of ordered) {
    const target = atHome ? original : prior;
    if (!target || user.connected_modules?.[key] !== target) continue;
    if (redesigned && (key === "staff" || key === "admin")) {
      const link = node(key === "staff" ? "workdesk-profile" : "workdesk-admin");
      link.href = target;
      link.hidden = false;
      if (key === "staff") {
        node("workdesk-name").textContent = user.name || "Мой профиль";
        link.querySelector(".desk-icon").replaceChildren(...iconFor("Кабинет").childNodes);
      }
      continue;
    }
    if (redesigned && role === "manager" && !["academy", "schedule", "orders"].includes(key)) continue;
    appendTile(node("sections"), name, target);
  }
  node("empty-sections").hidden = node("sections").childElementCount > 0;
  node("entry").hidden = true;
  node("workspace").hidden = false;
  node("workdesk-actions").hidden = false;
  node("leave").hidden = false;
  node("status").textContent = "";
  if (redesigned && role === "manager" && user.connected_modules?.orders === "/orders") {
    node("order-shortcut").href = "/orders";
    node("workdesk-shift").hidden = false;
    node("workdesk-side").hidden = false;
  }
  if (redesigned && ["territory_manager", "hr", "project_lead", "owner"].includes(role)) {
    node("workdesk-tasks").hidden = false;
    node("workdesk-side").hidden = false;
  }
  if (redesigned && ["territory_manager", "hr"].includes(role)) void loadWorkdeskEvents(version, user.connected_modules);
  if (redesigned && user.connected_modules?.staff === "/employer") void loadWorkdeskStaff(version, role);
}

node("login").addEventListener("submit", async event => {
  event.preventDefault();
  const button = node("submit");
  if (button.disabled) return;
  button.disabled = true;
  node("status").textContent = "Входим…";
  try {
    const response = await request("/api/portal/login", {
      login: node("username").value.trim(), password: node("password").value,
    });
    if (response.ok) {
      node("username").value = "";
      await loadWorkspace();
    } else {
      node("status").textContent = ({
        400: "Проверьте логин и пароль.", 401: "Неверный логин или пароль.",
        403: "Этот вход доступен сотрудникам.", 429: "Слишком много попыток. Попробуйте позже.",
      })[response.status] || "Вход временно недоступен.";
    }
  } catch {
    node("status").textContent = "Не удалось связаться с порталом. Попробуйте ещё раз.";
  } finally {
    password.value = "";
    setPasswordVisible(false);
    button.disabled = false;
  }
});
node("leave").addEventListener("click", async () => {
  const button = node("leave");
  button.disabled = true;
  try {
    if (!(await request("/api/portal/logout", {})).ok) throw new Error("logout");
    showLogin();
    node("username").focus();
  } catch {
    node("status").textContent = "Не удалось выйти. Попробуйте ещё раз.";
  } finally {
    button.disabled = false;
  }
});
loadWorkspace().catch(() => showLogin("Портал временно недоступен."));
window.addEventListener("pageshow", event => {
  if (event.persisted) {
    showLogin("Проверяем вход…");
    loadWorkspace().catch(() => showLogin("Портал временно недоступен."));
  }
});

// The primary page upgrades the old worker without caching login or work pages.
if (location.pathname === "/" && "serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js", {updateViaCache: "none"}).catch(() => {});
}
