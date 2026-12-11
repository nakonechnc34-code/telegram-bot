const { test, expect } = require('@playwright/test');

async function settingsPage(page, api, isAdmin = true) {
  await page.addInitScript(() => sessionStorage.setItem('wokker_sales_token', 'test-only-token'));
  await page.route('**/api/sales/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/sales/me') return route.fulfill({ json: { full_name: 'Тест', can_check_iiko: isAdmin } });
    if (path === '/api/sales/dashboard') return route.fulfill({ json: { success: true, data: { overview: {}, imports: [] } } });
    const answer = api(path, route.request());
    return route.fulfill(await answer || { json: { success: true, data: [] } });
  });
  await page.goto('/sales.html');
  await page.locator('#sales-sidebar [data-view="settings"]').click();
}

test('Settings cards open with the keyboard and isolate a failed payment request', async ({ page }) => {
  const calls = [];
  await settingsPage(page, path => {
    calls.push(path);
    if (path === '/api/sales/order-type-settings') return { status: 500, json: { error: 'Ошибка' } };
    if (path === '/api/sales/iiko/check') return { json: { organizations: 2, fields: 21 } };
  });
  const iiko = page.locator('#sales-settings-iiko');
  const payments = page.locator('#sales-settings-payments');
  const mail = page.locator('#sales-settings-daily-report');
  for (const card of [iiko, payments, mail]) {
    await expect(card.locator('summary').first()).toBeVisible();
    await expect(card).toHaveJSProperty('open', false);
  }
  expect(calls).not.toContain('/api/sales/order-type-settings');
  expect(calls).not.toContain('/api/sales/settings/daily-report');
  await payments.locator('summary').press('Enter');
  await expect(payments.getByRole('status')).toHaveText('Не удалось загрузить способы оплаты.');
  await expect(payments.getByRole('button', { name: 'Повторить загрузку' })).toBeVisible();
  await iiko.locator('summary').first().press('Space');
  await expect(iiko.getByRole('button', { name: 'Проверить доступ к iiko' })).toBeVisible();
  await iiko.getByRole('button', { name: 'Проверить доступ к iiko' }).click();
  await expect(iiko.locator('#sales-iiko-check-status')).toContainText('Доступ подтверждён');
  await iiko.locator('summary').first().press('Space');
  await expect(iiko.getByRole('button', { name: 'Проверить доступ к iiko' })).toBeHidden();
  await expect(payments).toHaveJSProperty('open', true);
});

test('Daily report card lazily loads and saves recipients, but cannot send', async ({ page }) => {
  const methods = [];
  let recipients = ['report@example.invalid'];
  const response = () => ({ json: { ok: true, recipients, delivery_enabled: false, schedule: '10:00', timezone: 'Europe/Moscow' } });
  await settingsPage(page, (path, request) => {
    if (path !== '/api/sales/settings/daily-report') return;
    methods.push(request.method());
    if (request.method() === 'PUT') recipients = request.postDataJSON().recipients;
    return response();
  });
  const card = page.locator('#sales-settings-daily-report');
  const input = card.getByLabel('Получатели');
  expect(methods).toEqual([]);
  await card.locator('summary').click();
  await expect(input).toHaveValue('report@example.invalid');
  await expect(card).toContainText('Рассылка выключена');
  await expect(card).toContainText('10:00 МСК');
  await input.fill('  second@example.invalid  \n\n third@example.invalid ');
  await card.getByRole('button', { name: 'Сохранить получателей' }).click();
  await expect(card.getByRole('status')).toHaveText('Получатели сохранены. Письмо не отправлено.');
  await expect(input).toHaveValue('second@example.invalid\nthird@example.invalid');
  expect(methods).toEqual(['GET', 'PUT']);
  await expect(card.getByRole('button', { name: 'Отправить', exact: true })).toHaveCount(0);
});

test('Sales settings are usable on narrow screens and privilege-gated cards stay hidden', async ({ page }) => {
  await settingsPage(page, () => {}, false);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator('#sales-settings-iiko')).toHaveCount(0);
  await expect(page.locator('#sales-settings-daily-report')).toHaveCount(0);
  const summary = page.locator('#sales-settings-payments > summary');
  await expect(summary).toBeVisible();
  await summary.click();
  await expect(page.getByRole('heading', { name: 'Распределение способов оплаты' })).toBeVisible();
  const bounds = await summary.boundingBox();
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(390);
  expect(bounds.height).toBeGreaterThanOrEqual(44);
});

test('iiko settings do not expose legacy Excel import or reconciliation', async ({page})=>{
  await settingsPage(page,()=>{});
  const iiko=page.locator('#sales-settings-iiko');
  await iiko.locator('summary').first().click();
  await expect(iiko.getByText('Экстренная синхронизация',{exact:true})).toBeVisible();
  await expect(iiko.getByRole('button',{name:/Сверить iiko с Excel/})).toHaveCount(0);
  await expect(page.locator('#btn-import-iiko, #upload-modal')).toHaveCount(0);
});

test('Transport comparison never starts automatically and shows each path separately', async ({ page }) => {
  const submitted = [];
  await settingsPage(page, (path, request) => {
    if (path !== '/api/sales/iiko/transport-check') return;
    submitted.push([request.method(), request.postDataJSON()]);
    return { json: { success: true, mode: 'direct',
      standard: { result: 'http', status: 405, elapsed_ms: 90, phase: 'headers_received', timings_ms: { dns_lookup: 19, tcp_connect: 30, tls_handshake: 38 } },
      sales: { result: 'timeout', status: null, elapsed_ms: 8000, phase: 'connect', timings_ms: {} } } };
  });
  const iiko = page.locator('#sales-settings-iiko');
  await iiko.locator('summary').first().click();
  await iiko.getByText('Диагностика соединения', { exact: true }).click();
  expect(submitted).toEqual([]);
  await iiko.getByRole('button', { name: 'Сравнить соединения' }).click();
  await expect(iiko.locator('#sales-iiko-transport-status')).toContainText('Отдельный замер DNS/TCP/TLS: HTTP 405');
  await expect(iiko.locator('#sales-iiko-transport-status')).toContainText('Штатное подключение Sales: истекло время ожидания (соединение: DNS, TCP или TLS)');
  await expect(iiko.locator('#sales-iiko-transport-status')).toContainText('DNS: 19 мс, TCP: 30 мс, TLS: 38 мс');
  expect(submitted).toEqual([['POST', {}]]);
});

test('Emergency sync previews both restaurants before confirmed replacement', async ({ page }) => {
  const sent = [];
  const version = 'f'.repeat(64);
  const items = [{key:'color', name:'Цветной'}, {key:'shch', name:'Щёлковская'}];
  await settingsPage(page, (path, request) => {
    if (path.endsWith('/configured-restaurants')) return {json:{restaurants:items}};
    if (!path.endsWith('/emergency-sync')) return;
    const body = request.postDataJSON();
    sent.push(body);
    const applied = body.action === 'apply';
    return {json:{rows:items.map(({key,name}, index)=>({
      name, restaurant_key:key, iiko_name:name, iiko_code:'Т'+index, before:'100.00',
      after:index?'100.00':'80.25', status:applied?'imported':index?'ready':'replace_file'
    })), version:applied?null:version, applied}};
  });
  await page.locator('#sales-settings-iiko > summary').click();
  const panel = page.locator('#sales-iiko-emergency');
  await panel.locator('summary').click();
  await panel.getByLabel('Дата для пересчёта').fill('2026-12-04');
  await panel.getByLabel('Первый ресторан').selectOption('color');
  await panel.getByLabel('Второй ресторан').selectOption('shch');
  expect(sent).toEqual([]);
  const compare = panel.getByRole('button',{name:'Сравнить до и после'});
  const apply = panel.getByRole('button',{name:'Подтвердить замену'});
  await compare.click();
  await expect(panel.getByRole('row').filter({hasText:'Цветной'})).toContainText('80,25');
  await expect(panel.getByRole('row').filter({hasText:'Цветной'})).toContainText('Старые данные будут сохранены в архиве');
  await expect(apply).toBeDisabled();
  await panel.getByLabel('Дата для пересчёта').fill('2026-12-03');
  await expect(apply).toBeHidden();
  await panel.getByLabel('Дата для пересчёта').fill('2026-12-04');
  await compare.click();
  await panel.getByRole('checkbox').check();
  await apply.click();
  await expect(panel.getByRole('status')).toContainText('Синхронизация завершена');
  expect(sent).toEqual([
    {action:'preview',restaurant_keys:['color','shch'],day:'2026-12-04'},
    {action:'preview',restaurant_keys:['color','shch'],day:'2026-12-04'},
    {action:'apply',restaurant_keys:['color','shch'],day:'2026-12-04',version},
  ]);
});

test('Emergency sync shows the recorded pause in Moscow time without querying iiko', async ({ page }) => {
  const calls = [];
  let pausedUntil = '2026-12-06T08:38:42Z';
  await settingsPage(page, (path, request) => {
    if (!path.startsWith('/api/sales/iiko/')) return;
    calls.push([path.split('/').pop(), request.method()]);
    if (path.endsWith('/pause-status')) return {json:{paused_until:pausedUntil}};
    if (path.endsWith('/configured-restaurants')) return {json:{restaurants:[{key:'a',name:'Тест'}]}};
    if (path.endsWith('/emergency-sync')) throw new Error('Viewing the pause must not start a sync');
  });
  await page.setViewportSize({width:390,height:844});
  await page.locator('#sales-settings-iiko > summary').click();
  const panel = page.locator('#sales-iiko-emergency');
  await panel.locator('summary').click();
  const pause = panel.locator('[data-resync-pause]');
  await expect(pause).toContainText('06.12.2026');
  await expect(pause).toContainText('11:38:42 МСК');
  pausedUntil = null;
  await panel.getByRole('button',{name:'Проверить паузу'}).click();
  await expect(pause).toHaveText('Пауза в Sales не активна.');
  expect(calls.filter(([name])=>name==='pause-status')).toEqual([['pause-status','GET'],['pause-status','GET']]);
  expect(calls.every(([name])=>name==='pause-status'||name==='configured-restaurants')).toBe(true);
});


test('Settings diagnose the saved hourly snapshot without starting iiko import', async ({ page }) => {
  const calls = [];
  await settingsPage(page, (path, request) => {
    calls.push(path);
    if (path === '/api/sales/iiko/configured-restaurants') return { json: { restaurants: [{ key: 'm', name: 'Метрополис' }] } };
    if (path !== '/api/sales/iiko/snapshot-diagnostic') return;
    expect(request.postDataJSON()).toEqual({ restaurant_key: 'm', day: '2026-12-11' });
    return { json: { restaurant_name: 'Метрополис', day: '2026-12-11', snapshot_moscow: '11.12.2026 18:43:01', historical: true,
      channels: { all: { reason: 'nonzero_later_hour', invalid_hours: 0, later_hours: [19] },
        hall: { reason: 'accepted', invalid_hours: 0, later_hours: [] } } } };
  });
  const iiko = page.locator('#sales-settings-iiko');
  await iiko.locator('summary').first().click();
  const panel = iiko.locator('#sales-iiko-source');
  await panel.locator('summary').click();
  const button = panel.getByRole('button', { name: 'Проверить снимок почасового плана' });
  await button.click();
  const result = panel.locator('#sales-iiko-source-result');
  await expect(result).toHaveText('Для проверки снимка выбери ресторан из карточек.');
  await panel.getByLabel('Ресторан из карточки').selectOption('m');
  await panel.locator('input[name=day]').fill('2026-12-11');
  await button.click();
  await expect(result).toContainText('Метрополис');
  await expect(result).toContainText('Все каналы: есть ненулевая выручка позже часа снимка (часы: 19:00)');
  await expect(result).toContainText('Зал: снимок проходит проверку');
  await expect(result).toContainText('не его состояние в момент ошибки');
  expect(calls.filter(path => path.includes('/api/sales/iiko/'))).toEqual([
    '/api/sales/iiko/configured-restaurants', '/api/sales/iiko/snapshot-diagnostic',
  ]);
});
