import '../ui/shell.css';
import { nativeSession, sessionErrorCode } from '../platform/session.ts';
import type { MobileIdentity, SessionAccess } from '../platform/session.ts';

import { createWorkspace } from '../ui/workspace.ts';

const form = document.querySelector<HTMLFormElement>('#login-form')!;
const login = document.querySelector<HTMLInputElement>('#username')!;
const password = document.querySelector<HTMLInputElement>('#password')!;
const loginButton = form.querySelector<HTMLButtonElement>('button')!;
const status = document.querySelector<HTMLElement>('#login-note')!;
const retry = document.querySelector<HTMLButtonElement>('#retry')!;
const forget = document.querySelector<HTMLButtonElement>('#forget')!;
const errors: Record<string, string> = {
  invalid_credentials: 'Проверьте логин и пароль. Доступ также мог быть отозван.',
  invalid_session: 'Сессия завершена. Войдите снова.',
  too_many_attempts: 'Слишком много попыток. Повторите вход через минуту.',
  network: 'Нет связи с сервером. Проверьте подключение и повторите попытку.',
  tls: 'Защищённое соединение с сервером не установлено.',
  mobile_unavailable: 'Мобильный вход временно недоступен.',
  secure_storage: 'Не удалось сохранить или очистить сессию устройства.',
  server_error: 'Сервер временно недоступен. Повторите попытку.',
};

let access: SessionAccess | null = null;
let identity: MobileIdentity | null = null;
let busy = false;
let reconnect = false;

const workspace = createWorkspace(() => void logout(), () => void restoreStatus());

function controls() {
  const disabled = !nativeSession || busy || reconnect;
  form.hidden = reconnect;
  login.disabled = disabled;
  password.disabled = disabled;
  loginButton.disabled = disabled;
  retry.hidden = !reconnect;
  forget.hidden = !reconnect;
  retry.disabled = forget.disabled = busy;
}

function renderIdentity(current: MobileIdentity | null, focus = false) {
  identity = current;
  workspace.setIdentity(current, access, focus);
}

function showError(error: unknown, savedSession: boolean) {
  const code = sessionErrorCode(error);
  if (code === 'invalid_session' || code === 'secure_storage') access = null;
  reconnect = savedSession && code !== 'invalid_session' && code !== 'secure_storage';
  renderIdentity(null);
  status.textContent = errors[code] ?? errors.server_error;
}

async function restoreStatus() {
  if (!nativeSession || busy) return;
  const previous = access;
  busy = true;
  controls();
  try {
    let current: MobileIdentity | null = null;
    if (access) {
      try {
        current = await nativeSession.me({ access_token: access.access_token });
      } catch (error) {
        if (sessionErrorCode(error) !== 'invalid_session') throw error;
        access = null;
      }
    }
    if (!current) {
      const session = await nativeSession.refresh();
      if ('signed_out' in session) {
        reconnect = false;
        renderIdentity(null);
        status.textContent = '';
        return;
      }
      access = session;
      current = await nativeSession.me({ access_token: session.access_token });
    }
    reconnect = false;
    renderIdentity(current);
  } catch (error) {
    if (identity && ['network', 'tls', 'server_error', 'mobile_unavailable'].includes(sessionErrorCode(error))) {
      access = previous;
      return;
    }
    showError(error, true);
  } finally {
    busy = false;
    controls();
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (!nativeSession || busy || reconnect || identity) return;
  busy = true;
  const credentials = { login: login.value.trim(), password: password.value };
  password.value = '';
  status.textContent = 'Проверяем учётную запись…';
  controls();
  try {
    access = await nativeSession.login(credentials);
    const current = await nativeSession.me({ access_token: access.access_token });
    login.value = '';
    status.textContent = '';
    history.replaceState(null, '', current.role === 'guest' ? '#control' : '#home');
    renderIdentity(current, true);
  } catch (error) {
    showError(error, access !== null);
  } finally {
    credentials.password = '';
    busy = false;
    controls();
  }
});

async function logout() {
  if (!nativeSession || busy) return;
  if (workspace.hasPendingControlChanges() && !window.confirm('Выйти и удалить несохранённые изменения CONTROL на этом устройстве?')) return;
  busy = true;
  access = null;
  reconnect = false;
  form.reset();
  history.replaceState(null, '', '#login');
  renderIdentity(null);
  status.textContent = 'Завершаем сессию…';
  controls();
  try {
    const { server_revoked } = await nativeSession.logout();
    status.textContent = server_revoked
      ? 'Вы вышли из аккаунта.'
      : 'Данные на устройстве очищены. Серверный выход не подтверждён.';
  } catch (error) {
    showError(error, true);
  } finally {
    busy = false;
    controls();
  }
}

forget.addEventListener('click', () => void logout());
retry.addEventListener('click', () => void restoreStatus());
window.addEventListener('hashchange', () => workspace.show(true));
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && (identity || reconnect)) void restoreStatus();
});
window.setInterval(() => {
  if (!document.hidden && identity) void restoreStatus();
}, 30_000);
controls();
workspace.show();
void restoreStatus();
