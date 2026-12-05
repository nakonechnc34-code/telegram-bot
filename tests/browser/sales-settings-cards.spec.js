const { test, expect } = require('@playwright/test');

async function settingsPage(page, api, isAdmin = true) {
  await page.addInitScript(() => {
    if (window === window.top) sessionStorage.setItem('wokker_sales_token', 'test-only-token');
  });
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

test('Super-admin previews the daily email with the Sales token, without sending', async ({page}) => {
  const calls = [], errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/sales.html', async route => {
    const response = await route.fetch();
    await route.fulfill({ response, headers: { ...response.headers(),
      'content-security-policy': "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https://images.unsplash.com; connect-src 'self' https://fonts.googleapis.com; frame-ancestors 'none'; child-src 'none'; frame-src 'self';"
    } });
  });
  await settingsPage(page, (path, req) => {
    if (path === '/api/sales/settings/daily-report') return {
      json:{ok:true,recipients:[],delivery_enabled:false,schedule:'10:00',timezone:'Europe/Moscow'},
    };
    if (path !== '/api/sales/settings/daily-report/preview') return;
    calls.push([req.method(), req.headers().authorization]);
    return {contentType:'text/html',body:'<!doctype html><h1>Письмо за вчера</h1><p>Демо: 100 ₽</p>'};
  });
  const card = page.locator('#sales-settings-daily-report');
  await card.locator('summary').click();
  await expect(page.locator('#sales-daily-report-frame')).toHaveCount(0);
  await card.getByRole('button', {name:'Посмотреть письмо за вчера'}).click();
  await expect(page.locator('#sales-daily-report-frame')).toHaveAttribute('sandbox', '');
  await expect(card.getByRole('status')).toHaveText('Письмо не отправлено.');
  await expect(page.frameLocator('#sales-daily-report-frame').getByRole('heading', {name:'Письмо за вчера'})).toBeVisible();
  expect(calls).toEqual([['GET','Bearer test-only-token']]);
  expect(errors).toEqual([]);
});
