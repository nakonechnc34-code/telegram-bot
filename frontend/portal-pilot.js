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
let workspaceVersion = 0;
const iconFor = (name, fallback = "Кабинет") => {
  const box = document.createElement("span");
  box.className = "desk-icon";
  box.setAttribute("aria-hidden", "true");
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
  for (const id of ["workdesk-admin", "workdesk-profile", "workdesk-resources", "workdesk-side", "workdesk-shift", "workdesk-news"]) {
    node(id).hidden = true;
  }
  for (const id of ["resources", "news-links"]) node(id).replaceChildren();
  for (const id of ["workdesk-admin", "workdesk-profile", "order-shortcut", "all-news"]) node(id).removeAttribute("href");
  node("workdesk-name").textContent = "";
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
async function loadWorkdeskStaff(version, role) {
  try {
    const response = await request("/api/portal/employee/workdesk", {});
    if (!response.ok || version !== workspaceVersion) return;
    const staff = await response.json();
    if (version !== workspaceVersion || !staff.profile) return;
    const shortcuts = node("resources");
    if (staff.can_see_team === true && ["manager", "territory_manager", "hr", "project_lead", "owner"].includes(role)) {
      appendTile(shortcuts, "Моя команда", "/employer?view=team",
        role === "manager" ? "Сотрудники моего ресторана" : "Сотрудники", "Кабинет");
    }
    appendTile(shortcuts, "Библиотека стандартов", "/employer?view=standards", "Регламенты и инструкции", "Академия");
    if (role !== "manager") appendTile(shortcuts, "Рестораны", "/employer?view=restaurants", "Адреса и телефоны", "Заказы");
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
  for (const [key, name, original, prior] of sections) {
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
