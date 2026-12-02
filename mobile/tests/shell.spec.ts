import { expect, test } from '@playwright/test';

test('local entry point shows login and never submits credentials', async ({ page }) => {
  const others: string[] = [];
  page.on('request', request => {
    if (new URL(request.url()).origin !== 'http://127.0.0.1:4173') others.push(request.url());
  });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Вход в WOKKER ONE' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Войти' })).toBeDisabled();
  await expect(page.getByLabel('Логин', { exact: true })).toBeDisabled();
  await expect(page.getByLabel('Пароль', { exact: true })).toBeDisabled();
  expect(await page.locator('.brand-mark').evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  expect(others).toEqual([]);
});

test('navigation switches views and supports history', async ({ page }) => {
  await page.goto('/');
  const work = page.getByRole('link', { name: 'Работа' });
  await work.click();
  const heading = page.getByRole('heading', { name: 'Рабочее пространство' });
  await expect(heading).toBeFocused();
  await expect(work).toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('listitem')).toHaveText(['CONTROL', 'SALES', 'Табель']);
  await page.getByRole('link', { name: 'Профиль' }).click();
  await expect(page.getByText('Вход не выполнен')).toBeVisible();
  await page.goBack();
  await expect(heading).toBeVisible();
  await page.goto('/#unknown');
  await expect(page.getByRole('heading', { name: 'Вход в WOKKER ONE' })).toBeVisible();
});

test('320px fits navigation and main content', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 645 });
  await page.goto('/');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await expect(page.getByRole('navigation')).toBeVisible();
});
