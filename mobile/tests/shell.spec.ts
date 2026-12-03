import { expect, test } from '@playwright/test';

test('browser loads the local shell without exposing working credentials', async ({ page }) => {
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

test('direct navigation cannot expose modules or the profile without a session', async ({ page }) => {
  for (const route of ['#workspace', '#profile', '#unknown']) {
    await page.goto('/' + route);
    await expect(page.getByRole('heading', { name: 'Вход в WOKKER ONE' })).toBeVisible();
    await expect(page.getByRole('navigation')).toBeHidden();
    await expect(page.getByRole('listitem')).toHaveCount(0);
    await expect(page.getByRole('heading', { name: 'Профиль' })).toBeHidden();
  }
});

test('320px fits the sign-in form', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 645 });
  await page.goto('/');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await expect(page.getByRole('button', { name: 'Войти' })).toBeVisible();
});
