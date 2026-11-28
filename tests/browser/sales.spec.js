const { test, expect } = require('@playwright/test');

async function openSales(page) {
  await page.addInitScript(() => {
    sessionStorage.setItem('wokker_sales_token', 'test-only-token');
  });
  await page.route('**/api/sales/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/sales/me') {
      return route.fulfill({ json: { full_name: 'Тестовый администратор' } });
    }
    const data = path === '/api/sales/dashboard' ? { overview: {}, imports: [] } : [];
    return route.fulfill({ json: { success: true, data } });
  });
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
}

test('Sales desktop sidebar shows the current section and restores reports navigation', async ({ page }) => {
  await openSales(page);
  const sidebar = page.locator('#sales-sidebar');
  await expect(sidebar).toHaveCSS('width', '208px');
  await expect(sidebar.getByRole('button', { name: 'Дашборд' })).toHaveAttribute('aria-current', 'page');
  const reports = sidebar.getByRole('button', { name: 'Отчёты' });
  await expect(reports).toBeVisible();
  await reports.click();
  await expect(reports).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('#sales-turnover-chart')).toHaveCount(0);

  const imports = sidebar.getByRole('button', { name: 'Импорт iiko' });
  await imports.click();
  await expect(imports).toHaveAttribute('aria-current', 'page');
  await expect(page.getByText('История загрузок', { exact: true })).toBeVisible();
});

test('Sales mobile drawer closes by backdrop, Escape and section selection', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openSales(page);
  const menu = page.locator('#menu-toggle');
  const sidebar = page.locator('#sales-sidebar');
  await expect(sidebar).toBeHidden();

  await menu.click();
  await expect(menu).toHaveAttribute('aria-expanded', 'true');
  await expect(sidebar.getByRole('button', { name: 'Закрыть меню' })).toBeFocused();
  await page.mouse.click(380, 200);
  await expect(sidebar).toBeHidden();
  await expect(menu).toBeFocused();

  await menu.click();
  await page.keyboard.press('Escape');
  await expect(sidebar).toBeHidden();
  await expect(menu).toBeFocused();

  await menu.click();
  await sidebar.getByRole('button', { name: 'Импорт iiko' }).click();
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await expect(sidebar).toBeHidden();
  await expect(page.getByText('История загрузок', { exact: true })).toBeVisible();
});

test('Executive dashboard preserves unknown metrics and remembers layout', async ({ page }) => {
  await openSales(page);
  const card = id => page.locator('[data-executive-card="' + id + '"]');
  await expect(page.locator('.sales-v2-kpis > article')).toHaveCount(7);
  for (const id of ['average', 'checks', 'discounts', 'change']) {
    await expect(card(id).locator('strong')).toHaveText('—');
  }
  await page.getByRole('button', { name: 'Настроить дашборд' }).click();
  await page.locator('.executive-layout-options').getByRole('checkbox', { name: 'Скидки', exact: true }).uncheck();
  await page.getByRole('button', { name: 'Выше: Средний чек', exact: true }).click();
  await page.getByRole('button', { name: 'Готово', exact: true }).click();
  await expect(card('discounts')).toBeHidden();
  await expect(page.locator('.sales-v2-kpis > article').first()).toHaveAttribute('data-executive-card', 'average');
  await page.reload();
  await expect(card('discounts')).toBeHidden();
  await expect(page.locator('.sales-v2-kpis > article').first()).toHaveAttribute('data-executive-card', 'average');
  await page.getByRole('button', { name: 'Настроить дашборд' }).click();
  await page.getByRole('button', { name: 'Сбросить расположение' }).click();
  await page.getByRole('button', { name: 'Готово', exact: true }).click();
  await expect(card('discounts')).toBeVisible();
  await expect(page.locator('.sales-v2-kpis > article').first()).toHaveAttribute('data-executive-card', 'sales');
});

test('Channel settings show scoped turnover and preview changes before saving', async ({ page }) => {
  await openSales(page);
  let saved=null;
  await page.route('**/api/sales/order-type-settings', async route=>{
    const body=route.request().postDataJSON();
    if(body.action==='save') saved=body.mapping;
    const data={mapping:saved||{'Наличные':'Зал','Агрегатор':'Доставка'},methods:['Наличные','Агрегатор','Нет продаж'],can_edit:true,turnover:{has_data:true,methods:{'Наличные':1000,'Агрегатор':500},unidentified_sales:100}};
    if(body.action==='get'){expect(body.date_from).toMatch(/^\d{4}-\d{2}-\d{2}$/);expect(body.date_to).toMatch(/^\d{4}-\d{2}-\d{2}$/);}
    await route.fulfill({json:{success:true,data}});
  });
  await page.locator('#sales-sidebar').getByRole('button',{name:'Настройки'}).click();
  const tiles=page.locator('.executive-channel-tile strong');
  await expect(tiles.nth(0)).toHaveText(/1\s?000/);
  await expect(tiles.nth(1)).toHaveText(/500/);
  await expect(tiles.nth(2)).toHaveText(/100/);
  const cash=page.locator('select[data-method="Наличные"]');
  await cash.selectOption('Доставка');
  await expect(tiles.nth(0)).toHaveText(/^0/);
  await expect(tiles.nth(1)).toHaveText(/1\s?500/);
  expect(saved).toBeNull();
  await page.locator('#executive-method-search').fill('Наличные');
  await expect(page.locator('[data-payment-row]:visible')).toHaveCount(1);
  await page.locator('#save-order-types').click();
  await expect.poll(()=>saved?.['Наличные']).toBe('Доставка');
  await expect.poll(()=>saved?.['Агрегатор']).toBe('Доставка');
  await expect(page.locator('select[data-method="Наличные"]')).toHaveValue('Доставка');
});
