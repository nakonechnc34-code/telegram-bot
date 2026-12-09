"use strict";
const node = id => document.getElementById(id);
const names = new Map([
  ["staff", "Портал сотрудника"], ["academy", "Академия"], ["orders", "Заказы"],
  ["sales", "Sales"], ["time", "Табель"], ["schedule", "Расписание"],
  ["control", "Control"], ["admin", "Админ-панель"],
]);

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
  for (const key of user.preview_modules) {
    if (!names.has(key)) continue;
    const tile = document.createElement("li"), detail = document.createElement("small");
    const sectionPath = {staff: "/portal-pilot/employee", academy: "/portal-pilot/academy", orders: "/portal-pilot/orders", sales: "/portal-pilot/sales", control: "/portal-pilot/control", schedule: "/portal-pilot/schedule", time: "/portal-pilot/timesheet"}[key];
    const connected = sectionPath && user.connected_modules?.[key] === sectionPath;
    if (connected) {
      const link = document.createElement("a");
      link.href = sectionPath;
      link.textContent = names.get(key);
      tile.append(link);
    } else tile.textContent = names.get(key);
    detail.textContent = connected ? "Открыть без повторного входа" : "Предпросмотр";
    tile.append(detail);
    node("sections").append(tile);
  }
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
    node("password").value = "";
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
