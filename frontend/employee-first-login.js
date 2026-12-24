'use strict';

const byId = id => document.getElementById(id);
const form = byId('first-login');
const open = byId('open');
if (new URL(location.href).searchParams.get('mobile') === '1') open.href = '/mobile';
form.addEventListener('submit', async event => {
    event.preventDefault();
    const button = byId('submit');
    if (button.disabled) return;
    const status = byId('status');
    const old = byId('temporary'), next = byId('permanent'), confirm = byId('confirm');
    if (next.value !== confirm.value) {
        status.textContent = 'Новые пароли не совпадают.';
        confirm.focus();
        return;
    }
    button.disabled = true;
    status.textContent = 'Сохраняем…';
    try {
        const response = await fetch('/api/portal/first-login', {
            method: 'POST', credentials: 'same-origin', cache: 'no-store',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({login: byId('login').value, password: old.value, new_password: next.value})
        });
        if (response.ok && (await response.json()).ok === true) {
            form.reset();
            form.hidden = true;
            status.textContent = 'Пароль установлен. Теперь можно войти в Wokker с новым паролем.';
            open.textContent = 'Войти в Wokker';
            open.focus();
            return;
        }
        status.textContent = ({
            400: 'Проверьте, что новый пароль содержит минимум 12 символов и отличается от текущего.',
            401: 'Логин или пароль неверный, смена уже выполнена либо временный пароль истёк. Обратитесь к управляющему.',
            429: 'Слишком много попыток. Попробуйте чуть позже.'
        })[response.status] || 'Не удалось сохранить пароль. Попробуйте позже.';
    } catch {
        status.textContent = 'Не удалось связаться с порталом. Попробуйте ещё раз.';
    } finally {
        old.value = next.value = confirm.value = '';
        button.disabled = false;
    }
});
window.addEventListener('pagehide', () => form.reset());
