const { test, expect } = require('@playwright/test');
test.use({serviceWorkers:'block'});
for(const scenario of [
  {name:'default disabled',status:404,payload:{error:'unavailable'},allowed:false},
  {name:'generic unrelated success',status:200,payload:{users:[]},allowed:false},
  {name:'explicit owner capability',status:200,payload:{allowed:true},allowed:true},
]) {
  test('reviews admin nav '+scenario.name,async ({page})=>{
    let calls=0;
    await page.route('**/vendor-nav-test.html',route=>route.fulfill({
      contentType:'text/html',
      body:'<script>const PORTAL_ADMIN=true; function isSuperAdmin(){return true}</script><button id="nav-admins"></button><a id="vendor-review-nav" href="/admin/vendor-reviews" style="display:none;">Отзывы и жалобы</a><script src="/admin-vendor-reviews.js"></script>',
    }));
    await page.route('**/api/admin/vendor-reviews/scope',route=>{
      calls++;
      expect(route.request().headers()['x-wokker-portal']).toBe('admin');
      expect(route.request().postDataJSON()).toEqual({});
      return route.fulfill({status:scenario.status,json:scenario.payload});
    });
    await page.goto('/vendor-nav-test.html');
    await expect.poll(()=>calls).toBe(1);
    const link=page.locator('#vendor-review-nav');
    if(scenario.allowed){
      await expect(link).toBeVisible();
      await expect(link).toHaveClass('nav-item');
    }else{
      await expect(link).toBeHidden();
      await expect(page.locator('.nav-item')).toHaveCount(0);
    }
  });
}

test('reviews nav does not probe non-superadmin',async ({page})=>{
  let calls=0;
  await page.route('**/vendor-nav-test.html',route=>route.fulfill({contentType:'text/html',
    body:'<script>const PORTAL_ADMIN=true; function isSuperAdmin(){return false}</script><button id="nav-admins"></button><a id="vendor-review-nav" style="display:none;"></a><script src="/admin-vendor-reviews.js"></script>'}));
  await page.route('**/api/admin/vendor-reviews/scope',route=>{calls++;return route.fulfill({json:{allowed:true}})});
  await page.goto('/vendor-nav-test.html');
  await page.locator('#nav-admins').evaluate(element=>{element.style.display='none'});
  await page.waitForTimeout(100);
  expect(calls).toBe(0);
  await expect(page.locator('#vendor-review-nav')).toBeHidden();
});

test('review settings show the exact shared delivery territory and its editor',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let territory={ready:true,territory_id:'11',name:'Территория А',points:[{key:'alpha',name:'Альфа'},{key:'beta',name:'Бета'}]};
  await page.route('**/vendor-territory-test.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],observation_delivery_territory:territory,source_ids_verified:{}
  }}));
  await page.goto('/vendor-territory-test.html');
  await expect(page.locator('#delivery-territory')).toHaveText('Территория А · Ресторанов: 2 — Альфа, Бета');
  await expect(page.getByRole('link',{name:'Настроить территорию в рейтингах'})).toHaveAttribute('href','/admin/yandex-ratings');
  territory={ready:false,territory_id:null,name:null,points:[]};
  await page.locator('#refresh').click();
  await expect(page.locator('#delivery-territory')).toContainText('Новые оценки Vendor не отправляются');
});

test('second Vendor territory has separate confirmed controls and never saves primary settings',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let traffic=[],binding=null,available=false;
  await page.route('**/vendor-v2-test.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],observation_delivery_territory:{ready:true,name:'Территория А',points:[{name:'Альфа'}]},source_ids_verified:{},territories_v2_available:available
  }}));
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const data=route.request().postDataJSON();traffic.push(data);
    if(data.operation==="save")binding={revision:"separate-revision",territory_id:"12",name:"Территория Б",points:[{name:"Бета"}],valid:true,topic_link:data.topic_link,test_state:"untested",active:false,
      complaint_enabled:true,neutral_enabled:true,praise_enabled:true};
    else if(data.operation==="test")binding={...binding,test_state:"sent"};
    else if(data.operation==="activate")binding={...binding,active:true};
    else if(data.operation==="disable")binding={...binding,active:false};
    return route.fulfill({json:{available,territories:[{id:"12",name:"Территория Б"}],binding}});
  });
  await page.goto('/vendor-v2-test.html');
  await expect(page.locator('#status')).toContainText("Настройки доступны");
  expect(traffic.length).toBe(0);
  await expect(page.locator('#second-territory')).toBeHidden();
  available=true;await page.reload();
  await expect(page.locator('#second-territory')).toBeVisible();
  await expect(page.locator('#delivery-territory')).toContainText('Территория А');
  await page.locator('#second-topic').fill("https://t.me/c/9876543210/9/10");
  await expect(page.locator('#second-save')).toBeDisabled();
  await page.locator('#second-confirm').check();await page.locator('#second-save').click();
  await expect(page.locator('#second-status')).toContainText('Территория Б');
  expect(traffic.at(-1)).toMatchObject({operation:"save",revision:null,territory_id:"12",confirm:true});
  await expect(page.locator('#second-activate')).toBeDisabled();
  await page.locator('#second-confirm').check();await page.locator('#second-test').click();
  await expect(page.locator('#second-status')).toContainText('sent');
  await page.locator('#second-confirm').check();await page.locator('#second-activate').click();
  await expect(page.locator('#second-status')).toContainText('включена');
  await expect(page.locator('#second-topic')).toBeDisabled();
  await page.locator('#second-confirm').check();await page.locator('#second-disable').click();
  await expect(page.locator('#second-status')).toContainText('остановлена');
  await expect(page.locator('#delivery-territory')).toContainText('Территория А');
});

test('periodic Vendor owner health distinguishes stopped and last verified',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let capability=false,calls=0;
  await page.route('**/vendor-periodic-test.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>{
    if(route.request().postDataJSON().periodic_health===true){
      calls++;
      return route.fulfill({json:{periodic_health:{state:"stopped",reason:"heartbeat_stale",checked_at:"2026-12-26T10:15:00Z",last_success:"2026-12-26T10:00:00Z"}}});
    }
    return route.fulfill({json:{binding:null,points:[],cards:[],source_ids_verified:{},periodic_health_available:capability}});
  });
  await page.goto('/vendor-periodic-test.html');
  await expect(page.locator('#status')).toContainText('Настройки доступны');
  await expect(page.locator('#periodic-health')).toBeHidden();
  expect(calls).toBe(0);
  capability=true;await page.reload();
  await expect(page.locator('#periodic-health')).toBeVisible();
  await page.locator('#periodic-health-refresh').click();
  await expect(page.locator('#periodic-health-result')).toContainText('Сбор остановлен');
  await expect(page.locator('#periodic-health-result')).toContainText('нет свежего сигнала');
  await expect(page.locator('#periodic-health-result')).toContainText('Последнее подтверждённое чтение');
  expect(calls).toBe(1);
});

test('automatic Vendor intake shows pending proof separately from review send',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let capability=false,calls=0;
  await page.route('**/vendor-auto-intake-test.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>{
    if(route.request().postDataJSON().auto_intake_status===true){
      calls++;
      return route.fulfill({json:{auto_intake_status:{enabled:true,automatic_review_dispatch:false,pending:2,uncertain:0,state:"comment_attestation_pending",last_prepared:"2026-12-26T10:15:00Z",last_acknowledged:null}}});
    }
    return route.fulfill({json:{binding:null,points:[],cards:[],source_ids_verified:{},auto_intake_available:capability}});
  });
  await page.goto('/vendor-auto-intake-test.html');
  await expect(page.locator('#status')).toContainText('Настройки доступны');
  await expect(page.locator('#auto-intake')).toBeHidden();
  expect(calls).toBe(0);
  capability=true;await page.reload();
  await expect(page.locator('#auto-intake')).toBeVisible();
  await page.locator('#auto-intake-refresh').click();
  await expect(page.locator('#auto-intake-result')).toContainText('Нужно подтвердить комментарий');
  await expect(page.locator('#auto-intake-result')).toContainText('Ожидающие: 2');
  await expect(page.locator('#auto-intake-result')).toContainText('Автоматическая отправка отзывов выключена');
  expect(calls).toBe(1);
});
