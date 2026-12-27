const { test, expect } = require('@playwright/test');
const path = require('node:path');
const winterShell = require("./winter-shell");
test.use({ serviceWorkers: 'block' });

const frontend = path.resolve(__dirname, '../../frontend');
const start = Date.parse('2026-12-19T18:55:00Z');
const csp = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'";
const gift = '.desk-season-gifts';
const headline = '.wokker-winter-greeting';
const mode = 'html.desktop-holiday';
async function portal(page, { now = start, end = 0, enabled = true } = {}) {
  let authenticated = false;
  let policy = { serverNowMs: now, window: enabled ? [start, end || null] : null };
  let requests = 0;
  let navigations = 0;
  const violations = [];
  const cspListener = message => {
    if (message.text().includes('Content Security Policy')) violations.push(message.text());
  };
  page.on('console', cspListener);
  page.on('framenavigated', frame => { if (frame === page.mainFrame()) navigations++; });
  const doc = await winterShell(page,false);
  const template = enabled ? doc.replace('<!-- wokker-desktop-holiday -->',
    `<meta name="wokker-desktop-holiday" content="${now},${start},${end}">
    <link rel="stylesheet" href="/portal-desktop-holiday-v1.css">
    <script defer src="/portal-desktop-holiday-v1.js"></script>`) : doc;
  await page.route(url => url.pathname === '/', route => route.fulfill({
    body: template, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': csp },
  }));
  await page.route(url=>/^\/portal-vitrine-v1\/(?:login|home)-(?:fir|gifts)\.png$/.test(url.pathname), route =>
    route.fulfill({ path: path.join(frontend, new URL(route.request().url()).pathname.split('/').pop()), contentType: 'image/png' }));
  await page.route(url=>url.pathname==='/portal-vitrine-v1/tree.webp', route =>
    route.fulfill({ path: path.join(frontend, 'workdesk-fir-cutout.webp'), contentType: 'image/webp' }));
  await page.route('**/api/portal/desktop/vitrine', route => {
    requests++;
    return route.fulfill({ json: policy });
  });
  await page.route('**/api/portal/workspace', route => authenticated
    ? route.fulfill({ json: { workdesk_role: 'territory_manager', name: 'ТУ (тест)',
      connected_modules: { staff: '/employer', sales: '/sales', orders: '/orders' } } })
    : route.fulfill({ status: 401, json: { error: 'unauthorized' } }));
  await page.route('**/api/portal/employee/workdesk', route =>
    route.fulfill({ json: { profile:true, news:[{status:'published', title:'Тестовая новость'}] } }));
  await page.route('**/api/portal/login', route => {
    expect(route.request().postDataJSON()).toEqual({login:'demo', password:'fixture-password'});
    authenticated = true;
    return route.fulfill({ json: {} });
  });
  await page.route('**/api/portal/logout', route => {
    authenticated = false;
    return route.fulfill({ json: {} });
  });
  await page.goto('/');
  return {
    off() { policy = { serverNowMs: start, window: null }; },
    requests: () => requests, navigations: () => navigations, violations,
  };
}

test('approved decoration stays separate from login, news and actions under strict CSP', async ({page}) => {
  await page.setViewportSize({width:1363,height:936});
  await page.emulateMedia({reducedMotion:'reduce'});
  const runtime = await portal(page);
  await expect(page.locator(headline)).toBeVisible();
  await expect(page.locator('.entry-desktop-title')).toHaveCSS('opacity','0');
  await expect(page.locator('.entry-catalog li')).toHaveCount(6);
  await expect(page.locator('.desk-snow-entry')).toBeHidden();
  await page.emulateMedia({reducedMotion:'no-preference'});
  await expect(page.locator('.desk-snow-entry')).toBeVisible();
  await expect(page.locator('.desk-snow-entry')).toHaveCSS('pointer-events','none');
  await expect(page.locator('.desk-snow-entry')).toHaveCSS('z-index','-1');
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.getByLabel('Логин').fill('demo');
  await page.getByLabel('Пароль', {exact:true}).fill('fixture-password');
  await page.getByRole('button',{name:'Показать пароль'}).click();
  await expect(page.locator('#password')).toHaveAttribute('type','text');
  await page.getByRole('button',{name:'Войти'}).click();
  await expect(page.getByRole('heading',{name:'Рабочий стол'})).toBeVisible();
  await expect(page.getByText('Тестовая новость')).toBeVisible();
  await expect(page.getByRole('link',{name:'Заказы', exact:true})).toHaveAttribute('href','/orders');
  await page.getByRole('link',{name:'Открыть новости'}).click({trial:true});
  await expect(page.locator(gift)).toBeVisible();
  await expect(page.locator('.scene-lantern')).toHaveText([... 'WOKKER']);
  await expect(page.locator('.scene-wokker-bauble svg')).toHaveCount(3);
  await expect(page.locator('.scene-light').first()).toHaveCSS('animation-name','none');
  await expect(page.locator('.scene-lantern').first()).toHaveCSS('--x','24%');
  await page.emulateMedia({reducedMotion:'no-preference'});
  await expect(page.locator('.scene-light').first()).toHaveCSS('animation-name','deskWarmLight');
  await expect(page.locator('.desk-snow-home')).toBeVisible();
  await expect(page.locator('.desk-snow-home .desk-flake').first()).toHaveCSS('animation-name','deskGentleSnow');
  await expect(page.locator('.desk-snow-entry')).toBeHidden();
  await page.getByRole('button',{name:'Выйти'}).click();
  await expect(page.locator(headline)).toBeVisible();
  await expect(page.locator(gift)).toBeHidden();
  expect(runtime.navigations()).toBe(1);
  expect(runtime.violations).toEqual([]);
});

test('server starts, expires and revokes an already-open desktop without reload', async ({page}) => {
  await page.setViewportSize({width:1024,height:728});
  await page.clock.install();
  const runtime = await portal(page,{now:start-2500,end:start+11000});
  await expect(page.getByRole('button',{name:'Войти'})).toBeVisible();
  await expect(page.locator(mode)).toHaveCount(0);
  await page.clock.runFor(2800);
  await expect(page.locator(headline)).toBeVisible();
  await page.clock.runFor(11200);
  await expect(page.locator(mode)).toHaveCount(0);
  await expect(page.locator('.entry-desktop-title')).toHaveCSS('opacity','1');
  runtime.off();
  await page.clock.runFor(45000);
  await expect.poll(runtime.requests).toBeGreaterThan(0);
  await expect(page.locator(mode)).toHaveCount(0);
  expect(runtime.navigations()).toBe(1);
});

test('live OFF removes an active scene and touch/narrow desktop remains normal', async ({page}) => {
  await page.setViewportSize({width:1363,height:936});
  await page.clock.install();
  const runtime = await portal(page);
  await expect(page.locator(headline)).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  await expect(page.locator(mode)).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Войти'})).toBeVisible();
  await page.setViewportSize({width:1363,height:936});
  await expect(page.locator(headline)).toBeVisible();
  runtime.off();
  await page.clock.runFor(46000);
  await expect.poll(runtime.requests).toBeGreaterThan(0);
  await expect(page.locator(mode)).toHaveCount(0);
  await expect(page.locator('.entry-desktop-title')).toHaveCSS('opacity','1');
});
