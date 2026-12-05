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

test('Full iiko reconciliation uses only the selected server-side restaurant card', async ({ page }) => {
  const submitted = [];
  await settingsPage(page, (path, request) => {
    if (path === '/api/sales/iiko/configured-restaurants') return { json: { restaurants: [{ key: 'erevan', name: 'Ереван Плаза' }] } };
    if (path === '/api/sales/iiko/preview') {
      submitted.push(request.postDataJSON());
      const sum = { revenue: '1000.20', checks: 2, discount: '0.00' };
      return { json: { matches: true, excel: sum, iiko: sum } };
    }
  });
  const iiko = page.locator('#sales-settings-iiko');
  await iiko.locator('summary').first().click();
  const full = iiko.locator('#sales-iiko-card-full');
  await full.locator('summary').click();
  await full.getByLabel('Ресторан').selectOption('erevan');
  await full.getByLabel('Закрытый день').fill('2026-12-02');
  await full.getByRole('button', { name: 'Сверить iiko с Excel' }).click();
  await expect(full.getByRole('status')).toContainText('Сопоставление подтверждено');
  expect(submitted).toEqual([{ day: '2026-12-02', restaurant_key: 'erevan', by_card: true }]);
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
      after:index?'100.00':'80.25', status:applied?'imported':'ready'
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
