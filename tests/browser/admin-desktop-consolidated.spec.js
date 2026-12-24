const { test, expect } = require('@playwright/test');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
test.use({serviceWorkers:'block'});

const shell = readFileSync(join(__dirname,'../../frontend/admin.html'),'utf8')
  .replace('<head>','<head><meta name="wokker-portal" content="admin">');
const owner = {user_id:91, full_name:'Владелец Тестовый', login:'own91', position:'Владелец', is_super_admin:true};
const admin = {user_id:92, full_name:'Руководитель Тестовый', login:'tst92',
  position:'Территориальный управляющий', is_admin:true, permissions:{control_access:true,sales_access:true},
  workspace_permissions:{control_access:'direct',control_view_all:'role',control_manage:'role',control_receipts_view:'none',sales_access:'role'}};
const permissions = Object.entries({control_access:'Вход в Control', control_view_all:'Просмотр сети',
  control_manage:'Управление',control_receipts_view:'Чеки',sales_access:'Доступ к Sales',
  academy_access:'Вход в Академию'}).map(([key,label])=>({key,label}));
const forbidden = new Set(['/api/admin/dashboard/summary','/api/admin/questions','/api/admin/news','/api/admin/standards']);
async function launch(page,{superadmin=true,yandexReviews=false,yandexRatings=false} = {}) {
  const calls = [], writes = [], errors = [];
  page.on('pageerror', e=>errors.push(e.message));
  // All responses are synthetic. Network to other sites is blocked, including font requests.
  await page.route('**/*', route=>new URL(route.request().url()).hostname==='127.0.0.1' ? route.fallback() : route.abort());
  await page.route('**/admin.html', route=>route.fulfill({contentType:'text/html',body:shell}));
  let stored = {...admin.permissions};
  await page.route('**/api/admin/**', route=>{
    const url = new URL(route.request().url()).pathname;
    calls.push(url);
    expect(route.request().headers()['x-wokker-portal']).toBe('admin');
    if (url.endsWith('/me')) return route.fulfill({json:{profile:superadmin?owner:{...admin,position:'HR',is_hr:true}}});
    if (url.endsWith('/admins')) return route.fulfill({json:{admins:[owner,{...admin,permissions:stored}]}});
    if (url.endsWith('/permissions-list')) return route.fulfill({json:{permissions}});
    if (url.endsWith('/set-permissions')) {
      const change = route.request().postDataJSON();writes.push(change);
      const canon = value=>JSON.stringify(value,Object.keys(value||{}).sort());
      if (canon(change.expected_permissions) !== canon(stored)) {
        return route.fulfill({status:409,json:{error:'permissions_changed'}});
      }
      stored={...change.permissions,
        ...Object.fromEntries(Object.entries(stored).filter(([key])=>['mobile_medbooks_network','mobile_medbooks_network_flagged'].includes(key)))};
      return route.fulfill({json:{ok:true}});
    }
    // This regression exercises the default-disabled reconciliation setup.
    if (url === '/api/admin/vendor-reviews/scope') return route.fulfill({json:{allowed:yandexReviews}});
    if (url === '/api/admin/yandex-ratings/scope') return route.fulfill({json:{allowed:yandexRatings}});
    if (url === '/api/admin/iiko-identity-review/scope') return route.fulfill({status:404,json:{error:'not_found'}});
    if (url.endsWith('/medbooks') && !superadmin) return route.fulfill({status:403,json:{error:'forbidden'}});
    return route.fulfill({json:{users:[],staff:[],restaurants:[],positions:[],citizenships:[],doctors:[],tests:[],vaccines:[],audit:[]}});
  });
  await page.goto('/admin.html');
  await expect(page.locator('#users-search')).toBeVisible();
  expect(calls.filter(url => forbidden.has(url))).toEqual([]);
  return {calls,writes,errors,replaceStored:value=>{stored={...value};},readStored:()=>({...stored})};
}
for (const width of [1440,1280]) {
  test('desktop portal rights preserve legacy grants and review changes at '+width,async ({page},testInfo)=>{
    await page.setViewportSize({width,height:900});
    const {calls,writes,errors}=await launch(page);
    const nav=page.locator('#nav');
    await expect(nav.locator('button[data-page]')).toHaveText(['Сотрудники','Медкнижки','Администраторы','Рестораны','Должности','Гражданство','История']);
    await expect(page.locator('#workspace-settings,#workspace-platforms,#workspace-search')).toHaveCount(0);
    await nav.getByRole('button',{name:'Медкнижки',exact:true}).click();
    await expect(page.locator('#med-content')).toBeVisible();
    expect(calls).toContain('/api/admin/medbooks');
    if(width===1440)await page.screenshot({path:testInfo.outputPath('04-medbooks.png'),animations:'disabled'});
    for (const section of ['restaurants','positions','citizenships']) {
      await nav.locator('[data-page="'+section+'"]').click();
      await expect(page.locator('#page-content')).toHaveAttribute('data-page',section);
      await expect.poll(()=>calls.includes('/api/admin/'+section)).toBe(true);
    }
    await nav.getByRole('button',{name:'Администраторы'}).click();
    await expect(page.getByText('Не редактируются')).toBeVisible();
    await expect(page.getByRole('button',{name:'Права: '+owner.full_name})).toHaveCount(0);
    await page.locator('.desktop-admin-filters input').fill(admin.login);
    await expect(page.locator('.desktop-admin-list tbody tr')).toHaveCount(1);
    await page.locator('.desktop-admin-filters input').fill('');
    await page.locator('.desktop-admin-filters input').blur();
    if(width===1440)await page.screenshot({path:testInfo.outputPath('01-admins.png'),animations:'disabled'});
    await page.getByRole('button',{name:'Права: '+admin.full_name}).click();
    await expect(page.getByText('Раздельная настройка пока недоступна.',{exact:false})).toBeVisible();
    await expect(page.getByRole('checkbox',{name:'Вход в Wokker Control',exact:true})).toBeChecked();
    await expect(page.locator('[data-studio-group]:visible').getByText('По роли',{exact:true})).toHaveCount(2);
    await expect(page.locator('#desktop-rights-review')).toHaveCSS('background-color','rgb(238, 241, 244)');
    const receipts=page.getByRole('checkbox',{name:'Просматривать и скачивать чеки'});
    await expect(receipts).not.toBeChecked();
    if(width===1440)await page.screenshot({path:testInfo.outputPath('02-rights.png'),animations:'disabled'});
    await receipts.press('Space');
    await page.getByRole('button',{name:'Проверить изменения'}).click();
    await expect(page.getByRole('dialog')).toBeFocused();
    await expect(page.getByRole('dialog')).toHaveCSS('animation-duration','0.2s');
    await expect(page.locator('#modal-title')).toHaveText('Проверка изменений');
    expect(writes).toEqual([]);
    if(width===1440)await page.screenshot({path:testInfo.outputPath('03-review.png'),animations:'disabled'});
    const closeAnimation = page.getByRole('dialog').evaluate(el=>new Promise(resolve=>{
      el.addEventListener('animationstart',e=>resolve(e.animationName),{once:true});
    }));
    await page.keyboard.press('Escape');
    expect(await closeAnimation).toBe('desktop-review-out');
    await expect(page.getByRole('button',{name:'Проверить изменения'})).toBeFocused();
    await page.getByRole('button',{name:'Проверить изменения'}).click();
    await page.getByRole('button',{name:'Подтвердить',exact:true}).click();
    await expect.poll(()=>writes.length).toBe(1);
    expect(writes[0]).toEqual({user_id:92,permissions:{control_access:true,sales_access:true,control_receipts_view:true},expected_permissions:admin.permissions});
    await expect(page.getByRole('button',{name:'Права: '+admin.full_name})).toBeVisible();
    await expect(page.locator('.desktop-admin-list')).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
    await expect(page.locator('#sidebar')).toHaveCSS('background-color','rgb(255, 255, 255)');
    const rail=await page.locator('#sidebar').boundingBox();
    const card=await page.locator('.desktop-admin-list').boundingBox();
    expect(card.x-(rail.x+rail.width)).toBeLessThan(42);
    expect(rail.width).toBe(214);
    expect(calls.filter(url => forbidden.has(url))).toEqual([]);
    expect(errors).toEqual([]);
  });
}
test('ordinary desktop admin does not get owner-only actions or diagnostics',async ({page})=>{
  const {calls,writes}=await launch(page,{superadmin:false});
  await expect(page.locator('#nav-admins')).toBeHidden();
  await expect(page.locator('#nav-medbook-grant-diagnostics')).toHaveCount(0);
  await page.locator('#nav [data-page="medbooks"]').click();
  await expect(page.locator('#page-content')).toContainText('Нет доступа к медицинским книжкам');
  expect(calls).not.toContain('/api/admin/permissions-list');
  expect(writes).toEqual([]);
});
test('reduced motion preference disables desktop rights animation',async ({page})=>{
  await page.emulateMedia({reducedMotion:'reduce'});
  await launch(page);
  await page.locator('#nav-admins').click();
  await page.getByRole('button',{name:'Права: '+admin.full_name}).click();
  await expect(page.locator('.desktop-rights')).toHaveCSS('animation-name','none');
  await page.getByRole('checkbox',{name:'Просматривать и скачивать чеки'}).press('Space');
  await page.getByRole('button',{name:'Проверить изменения'}).click();
  await expect(page.getByRole('dialog')).toHaveCSS('animation-name','none');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button',{name:'Проверить изменения'})).toBeFocused();
});
test('stale desktop permissions do not retry or discard independent medbook grants',async ({page})=>{
  const {writes,replaceStored,readStored,errors}=await launch(page);
  await page.locator('#nav-admins').click();
  await page.getByRole('button',{name:'Права: '+admin.full_name}).click();
  const receipts=page.getByRole('checkbox',{name:'Просматривать и скачивать чеки'});
  await expect(receipts).not.toBeChecked();
  const newer={...admin.permissions,control_manage:true,mobile_medbooks_network:true,mobile_medbooks_network_flagged:false};
  replaceStored(newer);
  await receipts.press('Space');
  await page.getByRole('button',{name:'Проверить изменения'}).click();
  const confirm=page.getByRole('button',{name:'Подтвердить',exact:true});
  await confirm.click();
  await expect(page.locator('#desktop-rights-error')).toContainText('Права уже изменили');
  await expect(confirm).toBeDisabled();
  expect(writes).toHaveLength(1);
  expect(writes[0].expected_permissions).toEqual(admin.permissions);
  expect(readStored()).toEqual(newer);
  await page.getByRole('button',{name:'Назад',exact:true}).click();
  await expect(page.getByRole('button',{name:'Проверить изменения'})).toBeDisabled();
  await page.getByRole('button',{name:'Отменить изменения'}).click();
  await page.locator('.desktop-rights-back').click();
  await page.getByRole('button',{name:'Права: '+admin.full_name}).click();
  await expect(page.getByRole('checkbox',{name:'Управлять проверками'})).toBeChecked();
  await page.getByRole('checkbox',{name:'Просматривать и скачивать чеки'}).press('Space');
  await page.getByRole('button',{name:'Проверить изменения'}).click();
  await page.getByRole('button',{name:'Подтвердить',exact:true}).click();
  await expect(page.getByRole('button',{name:'Права: '+admin.full_name})).toBeVisible();
  expect(writes).toHaveLength(2);
  expect(writes[1].expected_permissions).toEqual(newer);
  expect(readStored()).toEqual({...newer,control_receipts_view:true});
  expect(errors).toEqual([]);
});

for (const scenario of [
  {name:'owner both',superadmin:true,yandexReviews:true,yandexRatings:true,visible:2},
  {name:'owner only reviews',superadmin:true,yandexReviews:true,yandexRatings:false,visible:1},
  {name:'owner only ratings',superadmin:true,yandexReviews:false,yandexRatings:true,visible:1},
  {name:'owner neither',superadmin:true,yandexReviews:false,yandexRatings:false,visible:0},
  {name:'ordinary role',superadmin:false,yandexReviews:true,yandexRatings:true,visible:0}
]) {
  test('actual desktop sidebar preserves gated Yandex navigation: '+scenario.name,async ({page})=>{
    const {calls,errors}=await launch(page,scenario);
    const heading=page.locator('#nav #yandex-nav-heading');
    const reviews=page.locator('#nav #vendor-review-nav');
    const ratings=page.locator('#nav #yandex-ratings-nav');
    await expect(heading).toHaveCount(1);
    await expect(reviews).toHaveAttribute('href','/admin/vendor-reviews');
    await expect(ratings).toHaveAttribute('href','/admin/yandex-ratings');
    if(scenario.superadmin) await expect.poll(()=>calls.filter(url=>url==='/api/admin/vendor-reviews/scope'||url==='/api/admin/yandex-ratings/scope').length).toBe(2);
    else expect(calls.filter(url=>url==='/api/admin/vendor-reviews/scope'||url==='/api/admin/yandex-ratings/scope')).toEqual([]);
    if(scenario.visible) await expect(heading).toBeVisible();
    else await expect(heading).toBeHidden();
    if(scenario.superadmin&&scenario.yandexReviews) await expect(reviews).toBeVisible();
    else await expect(reviews).toBeHidden();
    if(scenario.superadmin&&scenario.yandexRatings) await expect(ratings).toBeVisible();
    else await expect(ratings).toBeHidden();
    expect(errors).toEqual([]);
    if(scenario.superadmin&&scenario.yandexReviews) {
      await page.route('**/admin/vendor-reviews',route=>route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><html lang="ru"><head><meta charset="utf-8"></head><body><h1>Отзывы и жалобы</h1></body></html>'}));
      await reviews.click();
      await expect(page).toHaveURL(/\/admin\/vendor-reviews$/);
      await expect(page.getByRole('heading',{name:'Отзывы и жалобы'})).toBeVisible();
    } else if(scenario.superadmin&&scenario.yandexRatings) {
      await page.route('**/admin/yandex-ratings',route=>route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><html lang="ru"><head><meta charset="utf-8"></head><body><h1>Рейтинги Яндекса</h1></body></html>'}));
      await ratings.click();
      await expect(page).toHaveURL(/\/admin\/yandex-ratings$/);
      await expect(page.getByRole('heading',{name:'Рейтинги Яндекса'})).toBeVisible();
    }
  });
}
