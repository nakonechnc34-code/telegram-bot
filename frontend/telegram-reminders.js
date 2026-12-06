'use strict';

const $ = id => document.getElementById(id);
const app = window.Telegram?.WebApp;
const dayNames = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const form = $('rule');
let data, editing = null, busy = false;

function el(tag, label, cls) {
    const n = document.createElement(tag);
    if (label) n.textContent = label;
    if (cls) n.className = cls;
    return n;
}
function button(label, action) {
    const node = el('button', label);
    node.type = 'button';
    node.addEventListener('click', action);
    return node;
}
for (const [i, name] of dayNames.entries()) {
    const label = el('label');
    const box = el('input');
    box.type = 'checkbox';
    box.name = 'weekday';
    box.value = String(i + 1);
    label.append(box, document.createTextNode(name));
    $('days').append(label);
}

async function request(body) {
    const response = await fetch('/api/telegram/reminders', {
        method: body ? 'POST' : 'GET',
        headers: {'Authorization': 'tma ' + app.initData, ...(body ? {'Content-Type': 'application/json'} : {})},
        cache: 'no-store', credentials: 'omit', body: body && JSON.stringify(body),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || 'Не удалось открыть настройки.');
    return result;
}

function edit(rule) {
    editing = rule?.id ?? null;
    form.reset();
    if (rule) {
        form.elements.title.value = rule.title;
        form.elements.body.value = rule.body;
        form.elements.time.value = rule.at_time;
        form.elements.topic.value = rule.topic_link;
        for (const box of $('days').querySelectorAll('input')) box.checked = rule.weekdays.includes(Number(box.value));
    }
    $('preview').textContent = form.elements.body.value || 'Здесь появится твой текст.';
    $('editor').hidden = false;
    form.elements.title.focus();
}

async function mutate(body) {
    if (busy) return;
    busy = true;
    try {
        await request(body);
        if (body.action === 'save') $('editor').hidden = true;
        await load();
        $('status').textContent = 'Готово.';
    } catch (e) {
        $('status').textContent = e.message;
    } finally {
        busy = false;
    }
}

async function load() {
    data = await request();
    $('workspace').hidden = false;
    $('access').hidden = !data.owner;
    $('new').disabled = !data.connected;
    $('status').textContent = data.connected ? '' : 'Рабочая группа пока не подтверждена в Sales.';
    $('rules').replaceChildren(...data.rules.map(rule => {
        const card = el('article');
        card.append(el('h2', rule.title), el('p',
            rule.weekdays.map(day => dayNames[day - 1]).join(', ') +
            ' · ' + rule.at_time + ' МСК · тема ' + rule.topic_id +
            (rule.enabled ? ' · Включено' : ' · Выключено'), 'detail'),
            el('p', rule.body, 'example'));
        const actions = el('div', '', 'actions');
        actions.append(button('Изменить', () => edit(rule)), button(rule.enabled ? 'Выключить' : 'Включить',
            () => mutate({action: rule.enabled ? 'disable' : 'enable', id: rule.id})));
        card.append(actions);
        return card;
    }));
    $('editors').replaceChildren(...data.editors.map(id => {
        const row = el('p', 'Telegram ID ' + id + ' ');
        row.append(button('Отозвать', () => mutate({action: 'revoke', telegram_id: id})));
        return row;
    }));
}

$('new').addEventListener('click', () => edit(null));
$('cancel').addEventListener('click', () => { $('editor').hidden = true; });
form.elements.body.addEventListener('input', () => { $('preview').textContent = form.elements.body.value; });
form.addEventListener('submit', event => {
    event.preventDefault();
    const fields = new FormData(form);
    mutate({action: 'save', id: editing, rule: {
        title: fields.get('title'), body: fields.get('body'), topic: fields.get('topic'),
        time: fields.get('time'), weekdays: fields.getAll('weekday').map(Number),
    }});
});
$('grant').addEventListener('submit', event => {
    event.preventDefault();
    mutate({action: 'grant', telegram_id: new FormData(event.currentTarget).get('telegram_id')});
});
if (!app?.initData) {
    $('status').textContent = 'Открой напоминания в личке с @Wok_kerbot.';
} else {
    app.ready();
    load().catch(e => { $('status').textContent = e.message; });
}
