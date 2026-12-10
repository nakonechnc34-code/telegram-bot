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
    await page.route('**/api/portal/workdesk/events', route => route.fulfill({
      json:{events:[
        {module:'schedule',restaurant:'Беляево',title:'Расписание обновлено',time:'2026-12-10T07:25:00Z',action:false},
        {module:'time',restaurant:'Беляево',title:'Табель утверждён',time:'2026-12-10T07:14:00Z',action:true},
      ]},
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
    const getsEvents = ['territory_manager','hr'].includes(role);
    await expect(page.getByRole('heading',{name:'Уведомления'})).toHaveCount(getsEvents?1:0);
    if (getsEvents) {
      await expect(page.getByText('Табель утверждён')).toHaveCount(0); // Not authorized in this fixture.
      await page.getByRole('button',{name:'К действию'}).click();
      await expect(page.getByText('Нет срочных событий')).toBeVisible();
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}

test('team employee opens a centered card with scoped medbook statuses', async ({page}) => {
  const {readFileSync} = require('node:fs');
  await page.setViewportSize({width:390,height:785});
  const html = readFileSync(path.join(frontend,'index.html'),'utf8').replace('<head>',
    '<head><meta name="wokker-portal" content="staff">');
  await page.route(url => url.pathname==='/employer', route => route.fulfill({body:html, contentType:'text/html; charset=utf-8'}));
  await page.route('**/api/portal/employee/bootstrap', route => route.fulfill({
    json: {profile:{user_id:1,full_name:'Тест УС',first_name:'Ирина',position:'Управляющий сменой'},
      can_see_team:true,news:[],restaurants:[],standards:[],
      team:[{user_id:2,full_name:'Анна К.',position:'Повар холодного цеха',restaurant_name:'Беляево',
        phone:'+7 (000) 000-00-00',birth_date:'18.04.2001',medbook_status:'invalid',
        medbook_issues:[{name:'Гигиеническая аттестация',status:'missing'}]}]},
  }));
  await page.goto('/employer?view=team');
  const employee = page.getByRole('button',{name:'Анна К.',exact:true});
  await employee.click();
  const dialog = page.getByRole('dialog',{name:'Карточка сотрудника'});
  await expect(dialog.getByText('18.04.2001')).toBeVisible();
  const rect = await dialog.boundingBox();
  expect(Math.abs(rect.x+rect.width/2-195)).toBeLessThan(3);
  await dialog.getByText('Медкнижка: Не всё пройдено').click();
  await expect(dialog.getByText('Гигиеническая аттестация: Не пройдено')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(employee).toBeFocused();
});
