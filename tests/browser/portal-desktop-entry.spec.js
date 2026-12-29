const { test, expect } = require('@playwright/test');
const path = require('node:path');
const http = require('node:http');
const fs = require('node:fs/promises');
const { once } = require('node:events');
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

test('phone entry uses the approved identity, legacy pilot remains unchanged', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await primaryPage(page, { allowLogin: true });
  await expect(page.getByRole('heading', { name: 'Вход для сотрудников' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Добро пожаловать в WOKKER' })).toHaveCount(0);
  await expect(page.locator('.entry-identity')).toBeVisible();
  await expect(page.locator('.entry-catalog')).toBeVisible();
  await expect(page.locator('.entry-dots:visible')).toHaveCount(0);
  await expect(page.locator('header')).toBeHidden();
  const toggle = page.getByRole('button', {name:'Показать пароль'});
  await toggle.click();
  await expect(page.locator('#password')).toHaveAttribute('type','text');
  await page.getByRole('button', {name:'Скрыть пароль'}).click();
  await expect(page.locator('#password')).toHaveAttribute('type','password');
  await expect(page.getByRole('link')).toHaveCount(0);
  await page.setViewportSize({ width: 320, height: 640 });
  await expect(page.getByRole('heading', { name: 'Вход для сотрудников' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await page.getByPlaceholder('Рабочий логин').fill('fixture-user');
  await page.getByPlaceholder('Рабочий пароль').fill('fixture-password');
  await page.getByRole('button',{name:'Войти',exact:true}).click();
  await expect(page.getByRole('link',{name:'Личный кабинет'})).toHaveAttribute('href','/employer');
  await page.getByRole('button',{name:'Выйти',exact:true}).click();
  await page.setViewportSize({ width: 1360, height: 900 });
  await page.goto('/portal-pilot.html');
  await expect(page.getByRole('heading', { name: 'Вход в систему' })).toBeVisible();
  await expect(page.locator('.entry-catalog')).not.toBeVisible();
});

// The browser uses a real POST/303/cookie round trip. Server role/cookie policy
// itself is covered through aiohttp in test_portal_launch.py.
async function controlNavigationFixture({touch, role, mobileGrant}) {
  const starts = [];
  let liveTicket = false;
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, 'http://fixture');
    const redirect = (dest, cookie) => {
      res.writeHead(303, { Location: dest, 'Cache-Control': 'no-store', ...(cookie ? {'Set-Cookie':cookie} : {}) });
      res.end();
    };
    if (url.pathname === '/api/portal/launch' && req.method === 'POST') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const fields = [...new URLSearchParams(body)];
      starts.push(fields);
      if (touch && mobileGrant && ['owner','territory_manager'].includes(role)
          && req.headers.origin === 'http://127.0.0.1:' + server.address().port
          && fields.length === 1 && fields[0][0] === 'destination' && fields[0][1] === '/control/mobile') {
        liveTicket = true;
        return redirect('/control/mobile', 'fixture-control-entry=ok; Path=/; HttpOnly; SameSite=Strict');
      }
      return redirect('/mobile');
    }
    if (url.pathname === '/control/mobile' || url.pathname === '/control/mobile/') {
      if (!liveTicket || url.pathname !== '/control/mobile' || url.search
          || !(req.headers.cookie || '').split(/;\s*/).includes('fixture-control-entry=ok')) return redirect('/mobile');
      liveTicket = false;
      res.setHeader('Set-Cookie', 'fixture-control-entry=; Path=/; Max-Age=0; HttpOnly');
      res.setHeader('Content-Type','text/html; charset=utf-8');
      return res.end(await fs.readFile(path.join(frontend,'control-mobile-v3.html')));
    }
    if (url.pathname === '/mobile') {
      res.setHeader('Content-Type','text/html; charset=utf-8');
      return res.end('<title>Мобильный портал</title>');
    }
    if (/^\/[a-z\d][a-z\d-]*\.(js|css)$/.test(url.pathname)) {
      try {
        const content = await fs.readFile(path.join(frontend,url.pathname.slice(1)));
        res.setHeader('Content-Type',url.pathname.endsWith('.js')?'application/javascript':'text/css');
        return res.end(content);
      } catch (error) {
        if (error.code !== 'ENOENT') throw error;
      }
    }
    res.writeHead(404);
    res.end();
  });
  const ready = once(server, 'listening');
  server.listen(0, '127.0.0.1');
  await ready;
  return { origin:'http://127.0.0.1:' + server.address().port, starts,
    close:() => new Promise(resolve=>server.close(resolve)) };
}

for (const [label, touch, role, desktopGrant, mobileGrant, expected] of [
  ['phone uses the existing mobile page',true,'territory_manager',false,true,'/control/mobile'],
  ['phone chooses mobile even for a desktop eligible account',true,'owner',true,true,'/control/mobile'],
  ['desktop keeps its existing document',false,'owner',true,true,'/control'],
  ['desktop does not receive a mobile-only grant',false,'territory_manager',false,true,null],
  ['mobile does not use a desktop grant as mobile permission',true,'owner',true,false,null],
  ['shift-manager staged rollout cannot gain an extra tile',true,'manager',false,true,null],
]) {
  test(label, async ({browser}) => {
    const context = await browser.newContext({hasTouch:touch,isMobile:touch,serviceWorkers:'block',
      viewport:touch?{width:390,height:844}:{width:1280,height:800}});
    const page = await context.newPage();
    const fixture = expected === '/control/mobile' ? await controlNavigationFixture({touch, role, mobileGrant}) : null;
    try {
    if (fixture) {
      await page.goto(fixture.origin + '/control/mobile');
      await expect(page).toHaveURL(/\/mobile$/);
      await expect(page).toHaveTitle('Мобильный портал');
    }
    await page.route(url => url.pathname==='/', route => route.fulfill({
      path:path.join(frontend,'portal-pilot.html'), contentType:'text/html; charset=utf-8',
      headers:{'Content-Security-Policy':csp},
    }));
    await page.route('**/api/portal/workspace', route => route.fulfill({
      json:{name:'Тест',workdesk_role:role,
        connected_modules:{staff:'/employer',...(desktopGrant?{control:'/control'}:{})},
        ...(mobileGrant?{control_mobile:'/control/mobile'}:{})},
    }));
    for (const [url, file] of [['/control','control.html']]) {
      await page.route(req => req.pathname===url, route => route.fulfill({
        path:path.join(frontend,file),contentType:'text/html; charset=utf-8',
      }));
    }
    await page.route('**/api/control/session/resume', route => route.fulfill({status:401,json:{error:'Сессия отсутствует'}}));
    await page.goto((fixture?.origin || 'http://127.0.0.1:8765') + '/');
    await expect(page.getByRole('heading',{name:'Рабочий стол'})).toBeVisible();
    const tile = page.getByRole('link',{name:'Control',exact:true});
    if(expected){
      await expect(tile).toHaveAttribute('href',expected);
      await tile.click();
      await expect(page).toHaveURL(new RegExp(expected+'$'));
      await expect(page).toHaveTitle(expected==='/control/mobile'?'WOKKER CONTROL — мобильное рабочее место':'WOKKER CONTROL');
      if (fixture) {
        expect(fixture.starts).toEqual([[['destination','/control/mobile']]]);
        await page.goto(fixture.origin + '/control/mobile');
        await expect(page).toHaveURL(/\/mobile$/);
      }
    }else await expect(tile).toHaveCount(0);
    } finally {
      await context.close();
      if (fixture) await fixture.close();
    }
  });
}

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

const readyModules = {
  employee:[], other:[], manager:["orders"], territory_manager:["sales","control","orders","schedule"],
  project_lead:["sales","control","orders","schedule","time","academy"],
};
for (const [role, title] of [
  ['employee','Сотрудник'], ['other','Повар холодного цеха'], ['manager','Управляющий сменой'],
  ['territory_manager','Территориальный управляющий'], ['hr','HR'],
  ['project_lead','Руководитель проекта'], ['owner','Администратор'],
]) {
  test(`staged home for ${role} only opens ready and authorized modules`, async ({ page }) => {
    await page.setViewportSize({width: role === 'manager' ? 390 : 1120, height: 800});
    const catalog = {schedule:['Расписание','/schedule'],orders:['Заказы','/orders'],academy:['Академия','/academy'],
      sales:['Sales','/sales'],control:['Control','/control'],time:['Табель','/timesheet']};
    const full = ['owner','hr'].includes(role);
    const connected = {staff:'/employer', ...Object.fromEntries(Object.entries(catalog).map(([k,[,v]]) => [k,v]))};
    if (['owner','hr','territory_manager'].includes(role)) connected.admin = '/admin';
    await page.route(url => url.pathname === '/', route => route.fulfill({
      path: path.join(frontend, 'portal-pilot.html'),
      headers: {'Content-Type':'text/html; charset=utf-8','Content-Security-Policy':csp},
    }));
    await page.route('**/api/portal/workspace', route => route.fulfill({
      json:{name:'Тестовый сотрудник', position:title, workdesk_role:role, connected_modules:connected},
    }));
    await page.route('**/api/portal/employee/workdesk', route => route.fulfill({
      json:{profile:true,can_see_team:false,personal:null,news:[]},
    }));
    const suspendedRequests = [];
    page.on('request', r => {if (/\/(employee\/workdesk|workdesk\/events)$/.test(new URL(r.url()).pathname)) suspendedRequests.push(r.url())});
    await page.goto('/');
    await expect(page.getByRole('heading', {name:'Рабочий стол'})).toBeVisible();
    await expect(page.locator('.bar .brand svg path')).toHaveAttribute('d', await page.locator('.entry-smile path').getAttribute('d'));
    await expect(page.getByRole('link',{name:/Личный кабинет/})).toHaveAttribute('href','/employer?view=profile');
    await expect(page.getByRole('link',{name:/Библиотека стандартов/})).toHaveAttribute('href','/employer?view=standards');
    await expect(page.getByRole('link',{name:'Открыть новости'})).toHaveAttribute('href','/employer?view=news');
    expect(new URL(page.url()).pathname).toBe('/');
    const allowed = full ? Object.keys(catalog) : readyModules[role];
    for (const [name,href] of allowed.map(k => catalog[k])) {
      await expect(page.locator('#sections').getByRole('link', {name,exact:true})).toHaveAttribute('href',href);
    }
    await expect(page.locator('#sections a')).toHaveCount(allowed.length);
    await expect(page.locator('#sections a svg')).toHaveCount(allowed.length);
    await expect(page.getByRole('button',{name:/Расписание/})).toHaveCount(0);
    if (!allowed.includes('schedule')) {
      await expect(page.locator('#sections').getByText('Расписание',{exact:true})).toHaveCount(0);
    }
    if (!full && role!=="project_lead") {
      await expect(page.getByRole('button',{name:/Академия/})).toContainText('Скоро здесь появятся данные');
    }
    if (role==='territory_manager') await expect(page.getByRole('button',{name:/Табель/})).toBeVisible();
    await expect(page.getByRole('link',{name:'Админ-панель'})).toHaveCount(connected.admin?1:0);
    await expect(page.getByRole('heading',{name:'На смене'})).toHaveCount(role==='manager'?1:0);
    await expect(page.getByRole('link',{name:/Рестораны/})).toHaveCount(full||['manager','employee','other','project_lead'].includes(role)?1:0);
    await expect(page.getByRole('heading',{name:'Новости Wokker'})).toBeVisible();
    await expect(page.getByRole('heading',{name:'Уведомления'})).toHaveCount(0);
    expect(suspendedRequests.every(path=>new URL(path).pathname==='/api/portal/employee/workdesk')).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}

test('restaurant directory entry does not expose paused sections', async ({page}) => {
  const {readFileSync} = require('node:fs');
  const html = readFileSync(path.join(frontend,'index.html'),'utf8').replace('<head>',
    '<head><meta name="wokker-portal" content="staff">');
  await page.route(url => url.pathname==='/employer', route => route.fulfill({body:html, contentType:'text/html; charset=utf-8'}));
  let bootCalls=0;
  await page.route('**/api/portal/employee/bootstrap', route => {
    bootCalls++;
    return route.fulfill({status:403,json:{}});
  });
  await page.route('**/api/portal/employee/directory', route => route.fulfill({
    json: {own_restaurant:'a',items:[
      {key:'a',name:'Беляево',address:'Москва, пример',phone:'+7 (000) 000-00-00',hours:'10:00–22:00'},
      {key:'b',name:'Другая территория',address:'Москва, ещё адрес',phone:'+7 (000) 000-00-01'}]},
  }));
  await page.goto('/employer?view=directory');
  await expect(page.locator('#main-tabs')).toBeHidden();
  await expect(page.getByRole('link',{name:/На рабочий стол/})).toHaveAttribute('href','/');
  await expect(page.getByText('Другая территория',{exact:true})).toBeVisible();
  expect(bootCalls).toBe(0);
  await page.getByText('Беляево',{exact:true}).click();
  await expect(page.getByRole('link',{name:'Позвонить',exact:true})).toHaveAttribute('href','tel:+70000000000');
  await expect(page.getByRole('link',{name:'+7 (000) 000-00-00'})).toHaveAttribute('href','tel:+70000000000');
  await expect(page.getByRole('link',{name:'Открыть в Яндекс Картах'})).toHaveAttribute('href', /https:\/\/yandex\.ru\/maps\//);
  await page.getByRole('button',{name:/Назад к списку/}).click();
  await expect(page.locator('#main-tabs')).toBeHidden();
});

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



test('desktop TU enters limited administration only with a server-advertised grant', async ({page})=>{
  await page.setViewportSize({width:1360,height:850});
  let grant=true;
  const calls=[], launches=[];
  // Playwright routing only handles the initial URL in a redirect chain.
  // Serve both the form POST and redirected document on a real HTTP fixture.
  const server=http.createServer(async (req,res)=>{
    const u=new URL(req.url,'http://fixture');
    if(u.pathname==='/api/portal/launch' && req.method==='POST'){
      let body='';
      for await(const part of req)body+=part;
      const fields=[...new URLSearchParams(body)];
      launches.push(fields);
      const valid=fields.length===1&&fields[0][0]==='destination'&&fields[0][1]==='/admin'
        && req.headers.origin==='http://127.0.0.1:'+server.address().port;
      res.writeHead(303,{Location:grant&&valid?'/admin':'/','Cache-Control':'no-store'});
      return res.end();
    }
    if(u.pathname==='/'){
      res.writeHead(200,{'Content-Type':'text/html; charset=utf-8','Content-Security-Policy':csp});
      return res.end(await fs.readFile(path.join(frontend,'portal-pilot.html')));
    }
    if(u.pathname==='/admin'){
      if(!grant){res.writeHead(303,{Location:'/'});return res.end();}
      const shell=(await fs.readFile(path.join(frontend,'admin.html'),'utf8')).replace('<head>','<head><meta name="wokker-portal" content="admin">');
      res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});
      return res.end(shell);
    }
    if(/^\/[a-z\d][a-z\d-]*\.(js|css)$/.test(u.pathname)){
      try{
        const data=await fs.readFile(path.join(frontend,u.pathname.slice(1)));
        res.writeHead(200,{'Content-Type':u.pathname.endsWith('.js')?'application/javascript':'text/css'});
        return res.end(data);
      }catch(error){if(error.code!=='ENOENT')throw error;}
    }
    res.writeHead(404);res.end();
  });
  server.listen(0,'127.0.0.1');
  await once(server,'listening');
  try{
    const origin='http://127.0.0.1:'+server.address().port;
    await page.route('**/*',route=>new URL(route.request().url()).origin===origin?route.fallback():route.abort());
    await page.route('**/api/portal/workspace',route=>route.fulfill({json:{
      name:'Тестовый ТУ',position:'Территориальный управляющий',workdesk_role:'territory_manager',
      connected_modules:grant?{staff:'/employer',admin:'/admin'}:{staff:'/employer'}
    }}));
    await page.route('**/api/portal/employee/workdesk',route=>route.fulfill({json:{profile:true,can_see_team:false,personal:null,news:[]}}));
    await page.route('**/api/admin/**',route=>{
      const p=new URL(route.request().url()).pathname;
      calls.push(p);
      if(!grant)return route.fulfill({status:403,json:{error:'forbidden'}});
      if(p==='/api/admin/me')return route.fulfill({json:{profile:{user_id:10,login:'tst10',full_name:'Тестовый ТУ',
        position:'Территориальный управляющий',territory_admin_limited:true,is_admin:true,
        permissions:{admin_access:true,users_edit:true,users_create:true,users_fire:true,restaurant_edit:true}}}});
      if(p==='/api/admin/users')return route.fulfill({json:{users:[{user_id:11,full_name:'Сотрудник своей точки',restaurant_name:'Моя точка',restaurant_key:'own',position:'Сотрудник'}]}});
      if(p==='/api/admin/restaurants')return route.fulfill({json:{restaurants:[{key:'own',name:'Моя точка'}],tu_candidates:[]}});
      return route.fulfill({status:403,json:{error:'forbidden'}});
    });
    await page.goto(origin+'/');
    const button=page.getByRole('link',{name:'Админ-панель'});
    await expect(button).toBeVisible();
    await button.click();
    await expect(page).toHaveURL(origin+'/admin');
    expect(launches).toEqual([[['destination','/admin']]]);
    await expect(page.getByText('Сотрудник своей точки',{exact:true})).toBeVisible();
    await expect(page.locator('#nav [data-page]:visible')).toHaveText(['Сотрудники','Рестораны']);
    await expect(page.getByRole('button',{name:'Уволить'})).toHaveCount(0);
    await expect(page.locator('#change-password-btn')).toBeHidden();
    await page.locator('#nav [data-page="restaurants"]').click();
    await expect(page.getByRole('button',{name:'Моя точка'})).toBeVisible();
    await expect(page.getByRole('button',{name:'Изменить'})).toHaveCount(0);
    expect([...new Set(calls)].sort()).toEqual(['/api/admin/me','/api/admin/restaurants','/api/admin/users']);
    grant=false;
    await page.locator('#nav [data-page="users"]').click();
    await expect(page).toHaveURL(origin+'/');
    await expect(button).toHaveCount(0);
  }finally{server.closeAllConnections();server.close();}
});

test('desktop password renewal uses only new password twice and opens workspace after one login', async ({page}) => {
  await page.setViewportSize({width:1440,height:900});
  let authed=false, pending=false, loginCount=0, submissions=0;
  await page.route(url=>url.pathname==='/', route=>route.fulfill({
    path:path.join(frontend,'portal-pilot.html'),
    headers:{'Content-Type':'text/html; charset=utf-8','Content-Security-Policy':csp}
  }));
  await page.route('**/first-login/change', route=>route.fulfill({
    path:path.join(frontend,'employee-first-login-browser.html'),
    headers:{'Content-Type':'text/html; charset=utf-8','Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self';"}
  }));
  await page.route('**/api/portal/workspace',route=>route.fulfill(authed
    ? {json:{name:'Тестовый сотрудник',position:'Сотрудник',connected_modules:{staff:'/employer',academy:'/academy'}}}
    : {status:401,json:{error:'unauthorized'}}));
  await page.route('**/api/portal/login',route=>{
    loginCount++;
    expect(route.request().postDataJSON()).toEqual({login:'emp01',password:'only synthetic old password'});
    pending=true;
    return route.fulfill({status:409,json:{error:'first_login_required',browser_challenge:true}});
  });
  await page.route('**/api/portal/first-login-challenge',route=>{
    if(route.request().method()==='GET') return route.fulfill(pending ? {json:{ok:true}} : {status:401,json:{}});
    submissions++;
    expect(route.request().postDataJSON()).toEqual({new_password:'synthetic new password'});
    expect(authed).toBe(false);expect(pending).toBe(true);
    pending=false;authed=true;
    return route.fulfill({json:{ok:true}});
  });
  await page.goto('/');
  await page.getByPlaceholder('Рабочий логин').fill('emp01');
  await page.getByPlaceholder('Рабочий пароль').fill('only synthetic old password');
  await page.getByRole('button',{name:'Войти',exact:true}).click();
  await expect(page).toHaveURL(/\/first-login\/change$/);
  await expect(page.getByRole('heading',{name:'Обновите пароль'})).toBeVisible();
  await expect(page.locator('#first-login input')).toHaveCount(2);
  await expect(page.locator('#first-login input[type="password"]')).toHaveCount(2);
  await expect(page.getByText('Пароль обновлён',{exact:true})).toBeHidden();
  await page.reload();
  await expect(page.locator('#first-login')).toBeVisible();
  await page.locator('#permanent').fill('synthetic new password');
  await page.locator('#confirm').fill('incorrect new password');
  await page.getByRole('button',{name:'Обновить пароль',exact:true}).click();
  await expect(page.getByRole('status')).toHaveText('Новые пароли не совпадают.');
  expect(submissions).toBe(0);
  await page.locator('#confirm').fill('synthetic new password');
  await page.getByRole('button',{name:'Обновить пароль',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Пароль обновлён'})).toBeVisible();
  await expect(page.locator('#first-login')).toBeHidden();
  await page.getByRole('link',{name:'Продолжить работу'}).click();
  await expect(page.getByRole('heading',{name:'Здравствуйте, Тестовый сотрудник'})).toBeVisible();
  expect(loginCount).toBe(1);expect(submissions).toBe(1);
  expect(await page.evaluate(()=>[localStorage.length,sessionStorage.length])).toEqual([0,0]);
  await page.goto('/first-login/change');
  await expect(page.getByRole('status')).toContainText('Время для обновления пароля истекло');
  await expect(page.getByRole('heading',{name:'Пароль обновлён'})).toBeHidden();
  await expect(page.locator('#first-login')).toBeHidden();
});


test("Project lead desktop displays only current server grants and confirms team before opening", async ({page})=>{
  await page.setViewportSize({width:1120,height:800});
  let grants={staff:"/employer",time:"/timesheet",academy:"/academy",schedule:"/schedule",sales:"/sales"},canSeeTeam=true;
  await page.route(url=>url.pathname==="/",route=>route.fulfill({path:path.join(frontend,"portal-pilot.html"),headers:{"Content-Type":"text/html; charset=utf-8","Content-Security-Policy":csp}}));
  await page.route("**/api/portal/workspace",route=>route.fulfill({json:{name:"Тест РП",position:"Руководитель проекта",workdesk_role:"project_lead",connected_modules:grants}}));
  await page.route("**/api/portal/employee/workdesk",route=>route.fulfill({json:{profile:true,can_see_team:canSeeTeam,news:[]}}));
  await page.goto("/");
  for (const [label,target] of [["Sales","/sales"],["Табель","/timesheet"],["Академия","/academy"],["Расписание","/schedule"]])
    await expect(page.locator("#sections").getByRole("link",{name:label,exact:true})).toHaveAttribute("href",target);
  await expect(page.getByRole("link",{name:/Моя команда/})).toHaveAttribute("href","/employer?view=team");
  await expect(page.getByRole("link",{name:/Рестораны/})).toHaveAttribute("href","/employer?view=directory");
  await expect(page.locator("#sections a[href='/control'],#sections a[href='/orders'],a[href='/admin']")).toHaveCount(0);
  grants={staff:"/employer"};canSeeTeam=false;
  await page.reload();
  await expect(page.getByRole("heading",{name:"Рабочий стол"})).toBeVisible();
  await expect(page.locator("#sections a")).toHaveCount(0);
  await expect(page.getByRole("link",{name:/Моя команда/})).toHaveCount(0);
  await expect(page.getByRole("button",{name:/Моя команда/})).toBeVisible();
  await expect(page.locator("a[href='/admin']")).toHaveCount(0);
});
