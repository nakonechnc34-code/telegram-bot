const { test, expect } = require('@playwright/test');
const path = require('node:path');
test.use({ serviceWorkers: 'block' });
const frontend = path.resolve(__dirname, '../../frontend');
const csp = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; worker-src 'self'";

async function primaryPage(page, { allowLogin = false } = {}) {
  let authenticated = false;
  const attempts = [];
  await page.route(url => url.pathname === '/', route => route.fulfill({
    path: path.join(frontend, 'portal-pilot.html'),
    headers: { 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': csp },
  }));
  await page.route('**/api/portal/workspace', route => authenticated
    ? route.fulfill({ json: { name: 'Тестовый сотрудник', position: 'Сотрудник', connected_modules: { staff: '/employer', academy: '/academy' } } })
    : route.fulfill({ status: 401, json: { error: 'unauthorized' } }));
  await page.route('**/api/portal/login', route => {
    attempts.push(route.request().postDataJSON());
    authenticated = allowLogin && attempts.at(-1).password === 'fixture-password';
    return route.fulfill({ status: authenticated ? 200 : 401, json: {} });
  });
  await page.route('**/api/portal/logout', route => {
    authenticated = false;
    return route.fulfill({ json: {} });
  });
  await page.goto('/');
  return attempts;
}

test('compact desktop entry follows the approved design without publishing work links before sign-in', async ({ page }) => {
  await page.setViewportSize({ width: 1360, height: 900 });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const attempts = await primaryPage(page, { allowLogin: true });
  await expect(page.getByRole('heading', { name: 'Вход для сотрудников' })).toBeVisible();
  await expect(page.locator('html')).toHaveCSS('background-color', 'rgb(255, 253, 253)');
  await expect(page.locator('.entry-dots:visible')).toHaveCount(2);
  await expect(page.locator('.entry-dots--right')).toHaveCSS('pointer-events', 'none');
  await expect(page.getByText('сети ресторанов Wokker', { exact: true })).toBeVisible();
  const identity = await page.locator('.entry-identity').boundingBox();
  const form = await page.locator('#login').boundingBox();
  const catalog = await page.locator('.entry-catalog').boundingBox();
  expect(form.width).toBe(264);
  await expect(page.locator('#username')).toHaveCSS('min-height', '54px');
  await expect(page.locator('#submit')).toHaveCSS('min-height', '56px');
  expect(catalog.width).toBe(588);
  expect(Math.abs(form.x + form.width / 2 - 680)).toBeLessThan(2);
  expect(catalog.y).toBeGreaterThan(form.y + form.height);
  expect(identity.x).toBeLessThan(form.x);
  expect(identity.y).toBeLessThan(form.y);
  await expect(page.locator('.entry-catalog li')).toHaveText(['Кабинет', 'Sales', 'Control', 'Расписание', 'Заказы', 'Академия']);
  await expect(page.getByRole('link')).toHaveCount(0);
  await expect(page.getByText('Подставить демоданные', { exact: true })).toHaveCount(0);

  const username = page.getByPlaceholder('Рабочий логин');
  const password = page.getByPlaceholder('Рабочий пароль');
  await username.fill('fixture-user');
  await password.fill('wrong');
  await page.getByRole('button', { name: 'Показать пароль' }).click();
  await expect(password).toHaveAttribute('type', 'text');
  await page.getByRole('button', { name: 'Войти', exact: true }).click();
  await expect(page.getByRole('status')).toHaveText('Неверный логин или пароль.');
  await expect(password).toHaveAttribute('type', 'password');
  await expect(password).toHaveValue('');

  await password.fill('fixture-password');
  await page.getByRole('button', { name: 'Войти', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Здравствуйте, Тестовый сотрудник' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Личный кабинет' })).toHaveAttribute('href', '/employer');
  await expect(page.getByRole('link', { name: 'Академия' })).toHaveAttribute('href', '/academy');
  await expect(page.getByRole('link')).toHaveCount(2);
  await expect(page.locator('.entry-catalog')).not.toBeVisible();
  await expect(page.locator('.entry-dots:visible')).toHaveCount(0);
  await page.getByRole('button', { name: 'Выйти' }).click();
  await expect(page.getByRole('heading', { name: 'Вход для сотрудников' })).toBeVisible();
  await expect(password).toHaveValue('');
  expect(attempts.map(({ login, password: value }) => [login, value])).toEqual([
    ['fixture-user', 'wrong'], ['fixture-user', 'fixture-password'],
  ]);
  expect(errors).toEqual([]);
});

test('phone entry and legacy desktop pilot keep the original form', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await primaryPage(page);
  await expect(page.getByRole('heading', { name: 'Вход в систему' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Добро пожаловать в WOKKER' })).toBeVisible();
  await expect(page.locator('.entry-identity')).not.toBeVisible();
  await expect(page.locator('.entry-catalog')).not.toBeVisible();
  await expect(page.locator('.entry-dots:visible')).toHaveCount(0);
  await expect(page.locator('#entry-password-toggle')).not.toBeVisible();
  await expect(page.locator('header')).toBeVisible();

  await page.setViewportSize({ width: 1360, height: 900 });
  await page.goto('/portal-pilot.html');
  await expect(page.getByRole('heading', { name: 'Вход в систему' })).toBeVisible();
  await expect(page.locator('.entry-catalog')).not.toBeVisible();
});

test('compact desktop login fits a short viewport without wrapping the title', async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 540 });
  await primaryPage(page);
  const title = await page.getByRole('heading', { name: 'Вход для сотрудников' }).boundingBox();
  const identity = await page.locator('.entry-identity').boundingBox();
  const catalog = await page.locator('.entry-catalog').boundingBox();
  expect(title.height).toBeLessThan(40);
  expect(identity.y + identity.height).toBeLessThan(title.y);
  expect(catalog.y + catalog.height).toBeLessThanOrEqual(540);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(768);
});

for (const [role, title, allowed, team] of [
  ['employee', 'Сотрудник', ['Расписание', 'Академия'], false],
  ['manager', 'Управляющий сменой', ['Расписание', 'Заказы', 'Академия'], true],
  ['territory_manager', 'Территориальный управляющий', ['Расписание', 'Заказы', 'Академия', 'Sales'], true],
  ['hr', 'HR', ['Академия', 'Sales'], true],
  ['project_lead', 'Руководитель проекта', ['Академия', 'Sales'], true],
  ['owner', 'Администратор', ['Академия', 'Sales'], true],
]) {
  test(`one workdesk design for ${role}, with authorized navigation`, async ({ page }) => {
    await page.setViewportSize({width: role === 'manager' ? 390 : 1120, height: 800});
    const catalog = {'Расписание':'/schedule','Заказы':'/orders','Академия':'/academy','Sales':'/sales'};
    const connected = {staff:'/employer'};
    for (const [key,label] of [['schedule','Расписание'],['orders','Заказы'],['academy','Академия'],['sales','Sales']]) {
      if (allowed.includes(label)) connected[key] = catalog[label];
    }
    if (role === 'manager') connected.control = '/control';
    if (role === 'owner') connected.admin = '/admin';
    await page.route(url => url.pathname === '/', route => route.fulfill({
      path: path.join(frontend, 'portal-pilot.html'),
      headers: {'Content-Type':'text/html; charset=utf-8','Content-Security-Policy':csp},
    }));
    await page.route('**/api/portal/workspace', route => route.fulfill({
      json:{name:'Тестовый сотрудник', position:title, workdesk_role:role, connected_modules:connected},
    }));
    await page.route('**/api/portal/employee/workdesk', route => route.fulfill({
      json:{profile:true,can_see_team:team,personal:role==='employee'?{shift:{date:'2026-12-10',start:720,end:1260,restaurant:'Беляево'},approved_minutes:3870}:null,news:[{title:'Проверочная новость',status:'published'}]},
    }));
    await page.goto('/');
    await expect(page.getByRole('heading', {name:'Рабочий стол'})).toBeVisible();
    await expect(page.locator('.bar .brand svg path')).toHaveAttribute('d', await page.locator('.entry-smile path').getAttribute('d'));
    await expect(page.getByRole('link',{name:/Личный кабинет/})).toHaveAttribute('href','/employer');
    await expect(page.getByRole('link',{name:/Библиотека стандартов/})).toHaveAttribute('href','/employer?view=standards');
    for (const name of allowed) await expect(page.getByRole('link', {name,exact:true})).toHaveAttribute('href',catalog[name]);
    await expect(page.locator('#sections li')).toHaveCount(allowed.length);
    await expect(page.locator('#sections a svg')).toHaveCount(allowed.length);
    await expect(page.getByRole('link',{name:/Моя команда/})).toHaveCount(team?1:0);
    await expect(page.getByRole('link',{name:'Админ-панель'})).toHaveCount(role==='owner'?1:0);
    await expect(page.getByRole('heading',{name:'На смене'})).toHaveCount(role==='manager'?1:0);
    await expect(page.getByRole('link',{name:/Рестораны/})).toHaveCount(role==='manager'?0:1);
    await expect(page.getByText('Проверочная новость')).toBeVisible();
    if (role === 'employee') {
      await expect(page.getByText('12:00–21:00')).toBeVisible();
      await expect(page.getByText('64 ч 30 мин')).toBeVisible();
    }
    await expect(page.getByRole('heading',{name:'Уведомления'})).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}
