const { test, expect } = require('@playwright/test');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');

const specialist = {user_id: 17, login:'syn17', full_name:'Тестовый специалист',
                    position:'Специалист по стандартам', restaurant_key:'demo',
                    is_admin:false, is_super_admin:false, is_fired:false, permissions:{}};
const staff = {user_id:18, login:'syn18', full_name:'Тестовый сотрудник',
               position:'Повар', restaurant_key:'demo', is_admin:false, is_fired:false};
const shell = readFileSync(join(__dirname,'../../frontend/admin.html'),'utf8')
  .replace('<head>','<head><meta name="wokker-portal" content="admin">');

async function desktopOwner(page,{owner=true,gate=true,flagged=false}={}) {
  const target = {...specialist, is_admin:flagged};
  const calls = [];
  const updateCalls = [];
  const server = {enabled:false,revision:'0',...(flagged ? {admin_flagged:true} : {})};
  await page.route('**/admin.html',r=>r.fulfill({contentType:'text/html', body:shell}));
  await page.route('**/api/admin/**',async r=>{
    const route=new URL(r.request().url()).pathname;
    const body=r.request().postDataJSON();
    if (route==='/api/admin/me') return r.fulfill({json:{profile:{full_name:'Тест',
      login:'own00',is_super_admin:owner,is_admin:true,position:owner?'Владелец':'HR',
      permissions:{users_edit:true}}}});
    if (route==='/api/admin/users') return r.fulfill({json:{users:[target,staff]}});
    if (route==='/api/admin/user/get') return r.fulfill({json:{user:body.user_id===17?target:staff}});
    if (route==='/api/admin/positions') return r.fulfill({json:{positions:[{id:1,name:specialist.position},{id:2,name:staff.position}]}});
    if (route==='/api/admin/restaurants') return r.fulfill({json:{restaurants:[{key:'demo',name:'Тестовый ресторан'}]}});
    if (route==='/api/admin/user/update') {updateCalls.push(body);return r.fulfill({json:{ok:true}});}
    if (route.startsWith('/api/admin/mobile-medbook-grant/')) {
      expect(r.request().headers()['x-wokker-portal']).toBe('admin');
      calls.push({route,body});
      if(!owner || !gate) return r.fulfill({status:404,json:{error:'unavailable'}});
      if(route.endsWith('/diagnostics')) return r.fulfill({json:{keys:2,enabled:1}});
      if(route.endsWith('/save')) {
        if(body.revision!==server.revision) return r.fulfill({status:409,json:{error:'medbook_grant_reload_required'}});
        server.enabled=body.enabled; server.revision=String(Number(server.revision)+1);
      }
      return r.fulfill({json:server});
    }
    return r.fulfill({json:{items:[], users:[], citizenships:[], stats:{}, audit:[], data:[]}});
  });
  await page.goto('/admin.html');
  await expect(page.locator('#app')).toBeVisible();
  await page.locator('.nav-item[data-page="users"]').click();
  await expect(page.getByRole('row').filter({hasText:specialist.full_name})).toBeVisible();
  async function edit(name=specialist.full_name) {
    await page.getByRole('row').filter({hasText:name}).getByRole('button',{name:'Изменить',exact:true}).click();
    await expect(page.locator('#ed-position')).toBeVisible();
  }
  return {calls, updateCalls, server, edit};
}

test('owner grants and revokes separately, updates a stale card without replay',async ({page})=>{
  const {calls,updateCalls,server,edit}=await desktopOwner(page);
  await edit();
  const panel=page.locator('#ed-mobile-medbook-grant');
  await expect(panel).toBeVisible();
  await expect(panel).toContainText('Без сканов и доступа в админ-панель.');
  await page.locator('#ed-position').selectOption(staff.position);
  await expect(panel).toBeHidden();
  await page.locator('#ed-position').selectOption(specialist.position);
  await page.getByRole('button',{name:'Выдать доступ',exact:true}).click();
  await expect(panel).toContainText('Мобильные «Медкнижки»: доступ выдан');
  expect(calls.at(-1).body).toEqual({user_id:17,enabled:true,revision:'0'});
  server.enabled=false;server.revision='2';  // an independent owner revoked meanwhile
  await page.getByRole('button',{name:'Отозвать доступ',exact:true}).click();
  await expect(panel).toContainText('Доступ уже изменился.');
  expect(calls.map(x=>x.route.split('/').pop())).toEqual(['read','save','save','read']);
  await page.getByRole('button',{name:'Выдать доступ',exact:true}).click();
  await expect(panel).toContainText('Мобильные «Медкнижки»: доступ выдан');
  await page.getByRole('button',{name:'Отозвать доступ',exact:true}).click();
  await expect(panel).toContainText('Мобильные «Медкнижки»: доступ не выдан');
  expect(calls.at(-1).body).toEqual({user_id:17,enabled:false,revision:'3'});
  expect(updateCalls).toEqual([]);
});

test('disabled management, HR and unrelated roles never see grant control',async ({page})=>{
  const off=await desktopOwner(page,{gate:false});
  await off.edit();
  await expect.poll(()=>off.calls.length).toBe(1);
  await expect(page.locator('#ed-mobile-medbook-grant')).toBeHidden();
  await page.getByRole('button',{name:'Отмена',exact:true}).click();
  await off.edit(staff.full_name);
  await expect(page.locator('#ed-mobile-medbook-grant')).toHaveCount(0);
  expect(off.calls).toHaveLength(1);
});

test('desktop HR gets no grant control or request, even with employee update rights',async ({page})=>{
  const hr=await desktopOwner(page,{owner:false});
  await hr.edit();
  await expect(page.locator('#ed-mobile-medbook-grant')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Проверить права на медкнижки'})).toHaveCount(0);
  expect(hr.calls).toEqual([]);
});


test('desktop owner opens aggregate without sending employee identifiers',async ({page})=>{
  const {calls}=await desktopOwner(page);
  await page.getByRole('button',{name:'Проверить права на медкнижки',exact:true}).click();
  await expect(page.locator('#modal-body')).toContainText('Записей с ключом: 2');
  await expect(page.locator('#modal-body')).toContainText('Активных прав: 1');
  expect(calls).toEqual([{route:'/api/admin/mobile-medbook-grant/diagnostics',body:{}}]);
});

test('already flagged specialist uses separate grant without changing employee role',async ({page})=>{
  const {calls,updateCalls,edit}=await desktopOwner(page,{flagged:true});
  await edit();
  await expect(page.locator('#ed-isadmin')).toBeChecked();
  const panel=page.locator('#ed-mobile-medbook-grant');
  await expect(panel).toBeVisible();
  await panel.getByRole('button',{name:'Выдать доступ',exact:true}).click();
  await expect(panel).toContainText('доступ выдан');
  await expect(page.locator('#ed-isadmin')).toBeChecked();
  expect(calls.at(-1).body).toEqual({user_id:17,enabled:true,revision:'0'});
  expect(updateCalls).toEqual([]);
});
