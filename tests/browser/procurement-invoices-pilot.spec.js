const { test, expect } = require('@playwright/test');
const path = require('path');
const { pathToFileURL } = require('url');
const file = pathToFileURL(path.resolve(__dirname, '../../docs/procurement-invoices-pilot/index.html')).href;

for (const width of [320, 390]) {
  test("invoice offline mock: one tile, linked and manual upload, "+width, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    const outside = [];
    page.on('request', request => { if (/^https?:/i.test(request.url())) outside.push(request.url()); });
    await page.route('**/*', route => {
      if (/^https?:/i.test(route.request().url())) return route.abort();
      return route.continue();
    });
    await page.goto(file);
    await expect(page.getByRole('button', { name: /^Накладные/ })).toHaveCount(1);
    await expect(page.getByRole('button', { name: /Загрузить накладную/ })).toHaveCount(0);
    await page.getByRole('button', { name: /^Накладные/ }).click();
    await expect(page.getByRole('tab', { name: 'Ожидают · 2' })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('button', { name: /Добавить фото к заказу/ })).toHaveCount(2);
    await page.getByRole('button', { name: /Добавить фото к заказу/ }).first().click();
    await expect(page.getByText('По заказу DEMO-101', { exact:true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'В очередь на сверку' })).toBeDisabled();
    await page.getByRole('button', { name: 'Выбрать учебный снимок' }).click();
    await page.getByRole('checkbox').check();
    await page.getByRole('button', { name: 'В очередь на сверку' }).click();
    await expect(page.getByRole('tab', { name: 'Загружены · 3' })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByText('Заказ DEMO-101 · 27 декабря')).toBeVisible();
    await page.getByRole('button', { name: /Загрузить накладную/ }).click();
    await expect(page.getByText('Без существующего заказа', { exact:true })).toBeVisible();
    await expect(page.getByText('Без заказа · нужно сопоставление')).toBeVisible();
    await expect(page.getByRole('combobox').nth(0)).toBeDisabled();
    await expect(page.getByRole('button', { name: 'В очередь на сверку' })).toBeDisabled();
    await page.getByRole('button', { name: 'Выбрать учебный снимок' }).click();
    await page.getByRole('button', { name: 'В очередь на сверку' }).click();
    await expect(page.getByRole('tab', { name: 'Загружены · 4' })).toHaveAttribute('aria-selected','true');
    await expect(page.getByText('Накладная без заказа', { exact:true })).toHaveCount(2);
    await expect(page.getByText('Ничего не проведено в iiko. Все статусы учебные.')).toBeVisible();
    await expect(page.locator('input[type=file]')).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    expect(outside).toEqual([]);
  });
}

