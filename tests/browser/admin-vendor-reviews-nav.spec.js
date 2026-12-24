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
