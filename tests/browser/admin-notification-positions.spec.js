const { test, expect } = require('@playwright/test');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
test.use({serviceWorkers:'block'});

const shell = readFileSync(join(__dirname,'../../frontend/admin.html'),'utf8')
  .replace('<head>','<head><meta name="wokker-portal" content="admin">');

async function launch(page, {owner=true, enabled=true, policyActive=false, unified=false}={}) {
  const calls = [], writes = [];
  let revision = 0, denied = [];
  const doc = () => ({unified,draft:!policyActive&&!unified, news_policy_active:policyActive, revision, denied,
    positions:[
      {key:'cold_shop',label:'Холодный цех',aliases:['Повар холодного цеха'],kinds:['news.published','schedule.published']},
      {key:'territory_manager',label:'Территориальный управляющий',aliases:[],kinds:['news.published']},
    ],
    kinds:[
      {key:'news.published',label:'Общесетевые новости',status:'Рассылка Android работает независимо от черновика'},
      {key:'schedule.published',label:'Расписание',status:'Штатная рассылка ещё не подключена'},
    ]});
  await page.route('**/*', route => new URL(route.request().url()).hostname==='127.0.0.1' ? route.fallback() : route.abort());
  await page.route('**/admin.html', route=>route.fulfill({contentType:'text/html',body:shell}));
  await page.route('**/api/admin/**', route=>{
    const url = new URL(route.request().url()).pathname;
    calls.push(url);
    if(url.endsWith('/me'))return route.fulfill({json:{profile:{user_id:91,full_name:'Тестовый',login:'tst91',
      position:owner?'Владелец':'HR',is_admin:true,is_super_admin:owner,is_hr:!owner}}});
    if(url.endsWith('/notification-positions/read'))return enabled ?
      route.fulfill({json:{data:doc()}}) : route.fulfill({status:404,json:{error:'notification_matrix_unavailable'}});
    if(url.endsWith('/notification-positions/save')){
      const update = route.request().postDataJSON();
      writes.push(update);
      if(update.revision!==revision)return route.fulfill({status:409,json:{error:'matrix_conflict'}});
      revision++;
      denied = update.denied;
      return route.fulfill({json:{data:doc()}});
    }
    return route.fulfill({json:{users:[],staff:[],restaurants:[],positions:[]}});
  });
  await page.goto('/admin.html');
  await expect(page.locator('#users-search')).toBeVisible();
  return {calls,writes,simulateOtherEditor:()=>{revision++;}};
}

test('superadmin saves a position-only draft without changing current delivery',async ({page})=>{
  const {writes,simulateOtherEditor}=await launch(page);
  await page.getByRole('button',{name:'Уведомления',exact:true}).click();
  await expect(page.getByText('Сохранение не влияет на действующую рассылку.',{exact:false})).toBeVisible();
  await expect(page.getByRole('checkbox',{name:'Получать: Территориальный управляющий, Расписание'})).toHaveCount(0);
  const cell=page.getByRole('checkbox',{name:'Получать: Холодный цех, Расписание'});
  await expect(page.getByRole('button',{name:'Уведомления',exact:true})).toHaveAttribute('aria-current','page');
  await expect(cell).toBeChecked();
  await cell.uncheck();
  await page.getByRole('button',{name:'Сохранить черновик'}).click();
  await expect(page.locator('#notification-positions-status')).toContainText('Черновик сохранён');
  expect(writes).toEqual([{revision:0,denied:[{position:'cold_shop',kind:'schedule.published'}]}]);
  simulateOtherEditor();
  await cell.check();
  await page.getByRole('button',{name:'Сохранить черновик'}).click();
  await expect(page.locator('#notification-positions-status')).toContainText('Другой администратор');
  await expect(cell).toBeChecked();
});

test('disabled deployment has no menu, non-owner does not request matrix',async ({page})=>{
  const {calls}=await launch(page,{owner:false,enabled:true});
  await expect(page.locator('#nav-notification-positions')).toHaveCount(0);
  expect(calls).not.toContain('/api/admin/notification-positions/read');
});

test('feature unavailable hides the menu for the owner',async ({page})=>{
  const {calls}=await launch(page,{enabled:false});
  await expect.poll(()=>calls.includes('/api/admin/notification-positions/read')).toBe(true);
  await expect(page.locator('#nav-notification-positions')).toHaveCount(0);
});

test('staged rollout labels only News as active',async ({page})=>{
  const {writes}=await launch(page,{policyActive:true});
  await page.getByRole('button',{name:'Уведомления',exact:true}).click();
  await expect(page.getByText('Правила новостей действуют на Android.',{exact:false})).toBeVisible();
  await expect(page.getByText('Остальные столбцы пока черновик.',{exact:false})).toBeVisible();
  await page.getByRole('checkbox',{name:'Получать: Холодный цех, Общесетевые новости'}).uncheck();
  await page.getByRole('button',{name:'Сохранить правила'}).click();
  await expect(page.locator('#notification-positions-status')).toContainText('Сохранено');
  expect(writes).toEqual([{revision:0,denied:[{position:'cold_shop',kind:'news.published'}]}]);
});

test('one restrict-only policy applies to both channels',async ({page})=>{
  const {writes}=await launch(page,{unified:true});
  await page.getByRole('button',{name:'Уведомления',exact:true}).click();
  await expect(page.getByText('Общие правила для Android и iPhone.')).toBeVisible();
  await expect(page.getByText(/Обновления APK доступны только на Android/)).toBeVisible();
  await page.getByRole('checkbox',{name:'Получать: Холодный цех, Расписание'}).uncheck();
  await page.getByRole('button',{name:'Сохранить правила'}).click();
  await expect(page.locator('#notification-positions-status')).toContainText('обоим каналам');
  expect(writes).toEqual([{revision:0,denied:[{position:'cold_shop',kind:'schedule.published'}]}]);
});
