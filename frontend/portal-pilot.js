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
  ["medbooks", "Медкнижки", "/medbooks", null],
  ["admin", "Админ-панель", "/admin", null],
];
const atHome = location.pathname === "/";
document.documentElement.classList.toggle("portal-primary", atHome);

const password = node("password"), passwordToggle = node("entry-password-toggle");
const desktopEntry = matchMedia("(min-width: 741px) and (hover: hover) and (pointer: fine)");
const mobileEntry = matchMedia("(max-width: 740px), (pointer: coarse) and (hover: none)");
const touchControl = matchMedia("(pointer: coarse) and (hover: none)");
function setPasswordVisible(visible) {
  password.type = visible ? "text" : "password";
  passwordToggle?.setAttribute("aria-label", visible ? "Скрыть пароль" : "Показать пароль");
  passwordToggle?.setAttribute("aria-pressed", String(visible));
}
passwordToggle?.addEventListener("click", () => {
  if (atHome && (desktopEntry.matches || mobileEntry.matches)) setPasswordVisible(password.type === "password");
});
desktopEntry.addEventListener("change", () => setPasswordVisible(false));
mobileEntry.addEventListener("change", () => setPasswordVisible(false));
touchControl.addEventListener("change", () => {
  if (atHome && !node("workspace").hidden) loadWorkspace().catch(() => showLogin("Портал временно недоступен."));
});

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
  "Медкнижки": "M6 3h12v18H6zM9 10h6m-3-3v6",
  "Моя команда": "M16 20v-1a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v1M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm13 9v-1a4 4 0 0 0-3-4m-2-12a4 4 0 0 1 0 8",
  "Библиотека стандартов": "M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1v15",
  "Рестораны": "M20 10c0 5-8 11-8 11s-8-6-8-11a8 8 0 1 1 16 0Zm-5 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z",
  "Табель": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-14v5l3 2",
};
// Availability of tiles on the home screen. Real access is always checked by the server.
const stagedModules = {
  employee: ["academy"],
  other: ["academy"],
  manager: ["orders", "academy"],
  territory_manager: ["sales", "control", "orders", "schedule", "time", "academy"],
  project_lead: ["sales", "control", "orders", "schedule", "time", "academy"],
};
const liveForRole = {
  manager: new Set(["orders"]),
  territory_manager: new Set(["sales", "control", "orders"]),
  project_lead: new Set(["sales", "control", "orders"]),
};
const releasePilot = {
  profile: true,
  personalSummary: false,
  team: false,
  standards: true,
  news: true,
  events: false,
};
const soon = "Скоро здесь появятся данные";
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
function appendTile(list, name, path, subtitle, iconName = name, action) {
  const tile = document.createElement("li"), link = document.createElement(path ? "a" : "button");
  if (path) link.href = path;
  else {
    link.type = "button";
    if (action) link.addEventListener("click", action);
    else {
      link.classList.add("desk-soon");
      link.addEventListener("click", () => {
        node("workdesk-status").textContent = name + ": " + soon.toLocaleLowerCase("ru") + ".";
      });
    }
  }
  if (name === "Библиотека стандартов") link.classList.add("standards-link");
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
  return tile;
}
const deskWeekApi = "/api/portal/desktop/personal-week";
let deskWeek;
function closeDeskWeek() {
  if (!deskWeek) return;
  const dialog = deskWeek;
  deskWeek = null;
  dialog.close();
  dialog.remove();
}
function showDeskWeek() {
  closeDeskWeek();
  const part = (tag, text) => Object.assign(document.createElement(tag), {textContent:text});
  const button = (text, action) => {
    const n = part("button", text); n.type = "button";
    n.addEventListener("click", action); return n;
  };
  const dialog = deskWeek = part("dialog", "");
  dialog.className = "desk-personal-week";
  dialog.setAttribute("aria-label", "Моё расписание");
  dialog.addEventListener("cancel", e => {e.preventDefault(); closeDeskWeek();});
  const head = part("header", "");
  head.append(part("h2", "Моё расписание"), button("Закрыть", closeDeskWeek));
  const controls = part("nav", ""), area = part("section", "");
  area.setAttribute("aria-live", "polite");
  const date = new Intl.DateTimeFormat("ru-RU", {weekday:"short",day:"numeric",month:"short",timeZone:"UTC"});
  const time = n => String(Math.floor(n/60)).padStart(2,"0") + ":" + String(n%60).padStart(2,"0");
  let generation = 0;
  async function load(which) {
    const id = ++generation, live = () => deskWeek === dialog && id === generation && !document.hidden;
    for (const [i, control] of Array.from(controls.children).entries())
      control.setAttribute("aria-pressed", String(i === which));
    area.replaceChildren(part("p", "Загружаем смены…"));
    try {
      const response = await request(deskWeekApi + (which ? "/next" : "/current"));
      if (!live()) return;
      if (response.status === 401) return showLogin("Войди снова.");
      if (response.status === 403 || response.status === 404) {
        area.replaceChildren(part("p", "Расписание сейчас недоступно."));
        return;
      }
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (!live()) return;
      if (!Array.isArray(data.days) || data.days.length !== 7) throw new Error();
      const list = part("ul", "");
      for (const day of data.days) {
        const row = part("li", "");
        const entries = (day.shifts||[]).map(([start,end]) => ({start,end})).concat(day.assignments||[]);
        entries.sort((a,b) => a.start-b.start);
        const label = entries.length ? entries.map(({start,end,restaurant,position}) =>
            [time(start)+"–"+time(end),restaurant,position].filter(Boolean).join(" · ")).join(", ") :
            day.shifts === null ? "Не опубликовано" : "Нет смены";
        row.append(part("span", date.format(new Date(day.date + "T12:00:00Z"))), part("strong",label));
        list.append(row);
      }
      area.replaceChildren(part("p", data.restaurant + " · Время московское"), list);
    } catch {
      if (live()) area.replaceChildren(part("p", "Не удалось загрузить расписание."),
                                      button("Повторить", () => load(which)));
    }
  }
  controls.append(button("Эта неделя", () => load(0)), button("Следующая", () => load(1)));
  dialog.append(head, controls, area); document.body.append(dialog); dialog.showModal();
  void load(0);
}
document.addEventListener("visibilitychange", () => {if (document.hidden) closeDeskWeek();});
function clearWorkdesk() {
  closeDeskWeek();
  node("workdesk-actions").hidden = true;
  for (const id of ["workdesk-admin", "workdesk-profile", "workdesk-personal", "workdesk-resources", "workdesk-side", "workdesk-shift", "workdesk-tasks", "workdesk-events", "workdesk-news"]) {
    node(id).hidden = true;
  }
  for (const id of ["resources", "news-links", "personal-cards", "event-links"]) node(id).replaceChildren();
  for (const id of ["workdesk-admin", "workdesk-profile", "order-shortcut", "all-news"]) node(id).removeAttribute("href");
  node("workdesk-name").textContent = "";
  node("workdesk-status").textContent = "";
  node("workdesk-profile").removeAttribute("aria-disabled");
  node("workdesk-profile-caption").textContent = "Личный кабинет";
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
    // The project lead's staff link is live only when the authenticated staff
    // response confirms the existing network team capability. A title alone
    // does not activate this link or any admin route.
    if (role === "project_lead" && staff.can_see_team === true) {
      const prior = node("resources").querySelector("[data-project-team]");
      if (prior) {
        const updated = appendTile(node("resources"), "Моя команда", "/employer?view=team", "Сотрудники");
        updated.dataset.projectTeam = "";
        prior.replaceWith(updated);
      }
    }
    if (releasePilot.personalSummary && staff.personal && ["employee", "other"].includes(role)) {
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
    if (!releasePilot.news) return;
    const list = node("news-links");
    list.replaceChildren();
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
let guestWorkspace = false;
async function loadWorkspace() {
  const version = ++workspaceVersion;
  let response = await request("/api/portal/workspace");
  if (version !== workspaceVersion) return;
  if (response.status === 401 && atHome) response = await request("/api/control/guest/home");
  if (version !== workspaceVersion) return;
  if (response.status === 401) return showLogin();
  if (!response.ok) throw new Error("workspace");
  const user = await response.json();
  if (version !== workspaceVersion) return;
  const role = user.workdesk_role;
  guestWorkspace = atHome && role === "secret_guest";
  const redesigned = atHome && typeof role === "string";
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
  const full = ["owner", "hr"].includes(role);
  if (redesigned && guestWorkspace) {
    appendTile(node("sections"), "Wokker Control", "/api/control/guest/workspace");
    appendTile(node("resources"), "Рестораны", "/api/control/guest/directory", "Адреса и телефоны");
    node("workdesk-resources").hidden = false;
    const profile = node("workdesk-profile");
    node("workdesk-name").textContent = "Профиль";
    profile.querySelector(".desk-icon").replaceChildren(...iconFor("Кабинет").childNodes);
    profile.href = "/api/control/guest/profile";
    profile.hidden = false;
  } else if (redesigned) {
    const maybe = user.connected_modules || {};
    const held = new Set(Array.isArray(user.held_modules) ? user.held_modules : []);
    const standardsTargets = {sales: "/sales/mobile", control: "/control/reports", medbooks: "/medbooks"};
    const standards = !full && maybe.control === standardsTargets.control;
    const roleModules = standards ? Object.keys(standardsTargets)
      : full ? sections.filter(([key]) => !["staff", "admin"].includes(key)).map(([key]) => key)
      : [...(stagedModules[role] || stagedModules.other), "medbooks"];
    for (const key of roleModules) {
      const [, name, originalTarget] = sections.find(item => item[0] === key);
      const target = standards ? standardsTargets[key] : originalTarget;
      const hasAccess = maybe[key] === target;
      const projectReady = role === "project_lead" && ["time", "academy"].includes(key);
      const ready = standards || full || projectReady || key === "schedule" || key === "medbooks" || liveForRole[role]?.has(key);
      // Explicit native ordinary reader, never substitute legacy mobile execution.
      if (!standards && key === "control" && maybe.control === "/portal-pilot/control") {
        if (ready) appendTile(node("sections"), name, "/portal-pilot/control");
        continue;
      }
      if (!standards && key === "control" && touchControl.matches) {
        if (ready && user.control_mobile === "/control/mobile") appendTile(node("sections"), name, "/control/mobile");
        else if (held.has(key)) appendTile(node("sections"), name, null, soon);
        continue;
      }
      if (ready && hasAccess) appendTile(node("sections"), name,
        key === "sales" && touchControl.matches ? "/sales/mobile" : target);
      else if (held.has(key) || ["time", "academy"].includes(key)) appendTile(node("sections"), name, null, soon);
    }
    if (maybe.personal_week === deskWeekApi) {
      appendTile(node("sections"), "Расписание", null, "Мои смены на неделю", "Расписание", showDeskWeek);
    }
    const profile = node("workdesk-profile");
    if (maybe.staff === "/employer" || held.has("staff")) {
      node("workdesk-name").textContent = user.name || "Мой профиль";
      profile.querySelector(".desk-icon").replaceChildren(...iconFor("Кабинет").childNodes);
      profile.hidden = false;
      if (maybe.staff === "/employer" && (full || releasePilot.profile)) profile.href = "/employer?view=profile";
      else {
        profile.setAttribute("aria-disabled", "true");
        node("workdesk-profile-caption").textContent = "Личный кабинет · Скоро";
      }
    }
    if (maybe.admin === "/admin" && (full || role === "territory_manager")) {
      node("workdesk-admin").href = "/admin";
      node("workdesk-admin").hidden = false;
    }
    const resources = node("resources");
    if (maybe.staff === "/employer") {
      if (["manager", "territory_manager", "hr", "project_lead", "owner"].includes(role)) {
        const team = appendTile(resources, "Моя команда", full || releasePilot.team ? "/employer?view=team" : null,
          full || releasePilot.team ? "Сотрудники" : soon);
        if (role === "project_lead") team.dataset.projectTeam = "";
      }
      appendTile(resources, "Библиотека стандартов", releasePilot.standards ? "/employer?view=standards" : null, releasePilot.standards ? "Инструкции для работы" : soon);
      if (full || ["employee", "other", "manager", "project_lead"].includes(role)) {
        appendTile(resources, "Рестораны", "/employer?view=directory", "Адреса и телефоны");
      }
      node("workdesk-resources").hidden = false;
    } else if (held.has("staff")) {
      if (["manager", "territory_manager", "hr", "project_lead", "owner"].includes(role)) appendTile(resources, "Моя команда", null, soon);
      appendTile(resources, "Библиотека стандартов", null, soon);
      if (full || ["employee", "other", "manager", "project_lead"].includes(role)) appendTile(resources, "Рестораны", null, soon);
      node("workdesk-resources").hidden = false;
    }
    if (!releasePilot.news || maybe.staff === "/employer" || held.has("staff")) {
      const row = document.createElement("li");
      const activeNews = releasePilot.news && maybe.staff === "/employer";
      row.textContent = activeNews ? "Открыть ленту опубликованных новостей" : "Скоро здесь появятся новости";
      if (activeNews) {
        node("all-news").href = "/employer?view=news";
        node("all-news").textContent = "Открыть новости";
      }
      node("news-links").append(row);
      node("workdesk-news").hidden = false;
      node("workdesk-side").hidden = false;
    }
  } else {
    for (const [key, name, original, prior] of sections) {
      const target = key === "control" && user.connected_modules?.control === "/portal-pilot/control" ? "/portal-pilot/control" : atHome ? original : prior;
      if (target && user.connected_modules?.[key] === target) appendTile(node("sections"), name, target);
    }
  }
  node("empty-sections").hidden = node("sections").childElementCount > 0;
  node("entry").hidden = true;
  node("workspace").hidden = false;
  node("workdesk-actions").hidden = false;
  node("leave").hidden = guestWorkspace;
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
  if (releasePilot.events && redesigned && ["territory_manager", "hr"].includes(role)) void loadWorkdeskEvents(version, user.connected_modules);
  if (releasePilot.news && redesigned && user.connected_modules?.staff === "/employer") void loadWorkdeskStaff(version, role);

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
    } else if (response.status === 409) {
      const result = await response.json();
      if (result.error === "first_login_required") {
        location.assign(result.browser_challenge === true ? "/first-login/change" : "/first-login");
      } else {
        node("status").textContent = "Вход временно недоступен.";
      }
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
    if (!(await request(guestWorkspace ? "/api/control/guest/logout" : "/api/portal/logout", {})).ok) throw new Error("logout");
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
