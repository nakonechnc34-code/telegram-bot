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

function showLogin(message = "") {
  node("workspace").hidden = true;
  node("leave").hidden = true;
  node("entry").hidden = false;
  node("welcome").textContent = "";
  node("position").textContent = "";
  node("sections").replaceChildren();
  node("status").textContent = message;
}
async function loadWorkspace() {
  const response = await request("/api/portal/workspace");
  if (response.status === 401) return showLogin();
  if (!response.ok) throw new Error("workspace");
  const user = await response.json();
  node("welcome").textContent = user.name ? "Здравствуйте, " + user.name : "Добро пожаловать";
  node("position").textContent = user.position;
  node("sections").replaceChildren();
  for (const [key, name, original, prior] of sections) {
    const path = atHome ? original : prior;
    if (!path || user.connected_modules?.[key] !== path) continue;
    const tile = document.createElement("li"), link = document.createElement("a");
    link.href = path;
    link.textContent = name;
    tile.append(link);
    node("sections").append(tile);
  }
  node("empty-sections").hidden = node("sections").childElementCount > 0;
  node("entry").hidden = true;
  node("workspace").hidden = false;
  node("leave").hidden = false;
  node("status").textContent = "";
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
