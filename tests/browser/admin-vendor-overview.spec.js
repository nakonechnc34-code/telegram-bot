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
