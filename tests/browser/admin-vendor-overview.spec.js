const { test, expect } = require('@playwright/test');
const { readFileSync }=require('node:fs');
const { join }=require('node:path');
test.use({serviceWorkers:'block'});
for(const enabled of [false,true]){
 test('independent review digest import '+enabled,async({page})=>{
   const calls=[];
   await page.route('**/vendor-overview-test.html',route=>route.fulfill({contentType:'text/html',
      body:readFileSync(join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')}));
   await page.route('**/api/admin/vendor-reviews/**',route=>{
     const op=new URL(route.request().url()).pathname.split('/').pop();
     calls.push(op);
     expect(route.request().headers()['x-wokker-portal']).toBe('admin');
     if(op==='read')return route.fulfill({json:{binding:null,points:[],cards:[],maps_registry_complete:false,
        aggregate_available:enabled}});
     if(op==='aggregate'){
        expect(route.request().postDataJSON()).toEqual({snapshot:{synthetic:true}});
        return route.fulfill({json:{accepted:true,restaurant_days:6,total_reviews:3}});
     }
     throw Error('unexpected send/operation');
   });
   await page.goto('/vendor-overview-test.html');
   await expect(page.locator('#status')).toContainText('Настройки доступны');
   if(enabled){
      await expect(page.locator('#aggregate-panel')).toBeVisible();
      await page.locator('#aggregate-snapshot').fill('{"synthetic":true}');
      await page.locator('#aggregate-ingest').click();
      await expect(page.locator('#aggregate-status')).toContainText('6 ресторанодней, 3 отзывов');
      await expect(page.locator('#aggregate-snapshot')).toHaveValue('');
      expect(calls).toEqual(['read','aggregate']);
   }else{
      await expect(page.locator('#aggregate-panel')).toBeHidden();
      expect(calls).toEqual(['read']);
   }
 });
}


test('unverified alert source cannot enable or dispatch but can be deselected independently',async({page})=>{
  const calls=[];
  const selected={vendor:true,maps:false};
  const source=(name)=>({selected:selected[name],enabled:false,baseline_ready:false,last_checked:null,last_count:null,counts:{}});
  function state(){return {binding:{revision:"11111111-1111-4111-8111-111111111111",topic_link:"https://t.me/c/1234567890/8/100",
    complaint_enabled:true,neutral_enabled:true,praise_enabled:true,interval_minutes:15,test_state:"sent",enabled:false,
    sources:{vendor:source("vendor"),maps:source("maps")}},points:[],cards:[],maps_registry_complete:true,
    aggregate_available:true,send_available:true,test_available:false,source_ids_verified:{vendor:false,maps:true}};}
  await page.route('**/vendor-overview-test.html',route=>route.fulfill({contentType:'text/html',
      body:readFileSync(join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')}));
  await page.route('**/api/admin/yandex-collectors/scope',route=>route.fulfill({status:404,json:{error:"unavailable"}}));
  await page.route('**/api/admin/vendor-reviews/**',route=>{
    const op=new URL(route.request().url()).pathname.split('/').pop();
    calls.push(op);
    if(op==='read')return route.fulfill({json:state()});
    if(op==='source'){
      const change=route.request().postDataJSON();selected[change.source]=change.enabled;
      return route.fulfill({json:state()});
    }
    throw Error('unexpected delivery operation');
  });
  await page.goto('/vendor-overview-test.html');
  await expect(page.locator('#status')).toContainText('Настройки доступны');
  await expect(page.locator('#id-state')).toContainText('Яндекс Еда — нет');
  await expect(page.locator('#enable')).toBeDisabled();
  await expect(page.locator('#dispatch')).toBeDisabled();
  await expect(page.locator('#aggregate-ingest')).toBeEnabled();
  await expect(page.locator('#vendor-toggle')).toBeEnabled();
  await page.locator('#vendor-toggle').uncheck();
  await expect(page.locator('#vendor-toggle')).toBeDisabled();
  await page.locator('#maps-toggle').check();
  await expect(page.locator('#enable')).toBeEnabled();
  expect(calls).toEqual(['read','source','source']);
});


test('observed proof change requires explicit re-arm before any review ingest or dispatch',async({page})=>{
  const calls=[];let armed=false;
  function state(){return {binding:{revision:"11111111-1111-4111-8111-111111111111",topic_link:"https://t.me/c/1234567890/8/100",
    complaint_enabled:true,neutral_enabled:true,praise_enabled:true,interval_minutes:15,test_state:"sent",enabled:true,
    sources:{vendor:{selected:true,enabled:true,armed,baseline_ready:!armed,last_checked:null,last_count:1,counts:armed?{}:{pending:1}},
      maps:{selected:false,enabled:false,armed:false,baseline_ready:false,last_checked:null,last_count:null,counts:{}}}},
    points:[],cards:[],maps_registry_complete:false,aggregate_available:true,send_available:true,test_available:false,
    source_ids_verified:{vendor:true,maps:false}};}
  await page.route('**/vendor-overview-test.html',route=>route.fulfill({contentType:'text/html',
      body:readFileSync(join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')}));
  await page.route('**/api/admin/yandex-collectors/scope',route=>route.fulfill({status:404,json:{error:"unavailable"}}));
  await page.route('**/api/admin/vendor-reviews/**',route=>{
    const op=new URL(route.request().url()).pathname.split('/').pop();calls.push(op);
    if(op==='read')return route.fulfill({json:state()});
    if(op==='rearm'){
      expect(route.request().postDataJSON()).toEqual({revision:"11111111-1111-4111-8111-111111111111",source:"vendor"});
      armed=true;return route.fulfill({json:state()});
    }
    throw Error('unexpected delivery operation');
  });
  await page.goto('/vendor-overview-test.html');
  await expect(page.locator('#status')).toContainText('Настройки доступны');
  await expect(page.locator('#ingest')).toBeDisabled();
  await expect(page.locator('#dispatch')).toBeDisabled();
  await expect(page.locator('#disable')).toBeEnabled();
  await expect(page.locator('#rearm-source')).toBeDisabled();
  await page.locator('#rearm-confirm').check();
  await page.locator('#rearm-source').click();
  await expect(page.locator('#ingest')).toBeEnabled();
  await expect(page.locator('#dispatch')).toBeDisabled();
  expect(calls).toEqual(['read','rearm']);
});
