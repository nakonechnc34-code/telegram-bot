const { test, expect } = require('@playwright/test');
const fs = require('fs'), path = require('path');
const root = path.resolve(__dirname, '../../frontend');
const host='https://wokkeruser.ru';
test.use({serviceWorkers:'block'});

async function workdesk(page,{mobile=false,allowed=true}={}){
  const payload={name:'Fixture',position:'Территориальный управляющий',
    workdesk_role:'territory_manager',
    connected_modules:{sales:'/sales',...(allowed?{control:'/portal-pilot/control'}:{})},
    held_modules:allowed?[]:['control']};
  const assets={'/':'portal-pilot.html','/mobile':'portal-mobile.html',
    '/portal-pilot.js':'portal-pilot.js','/portal-mobile.js':'portal-mobile.js',
    '/portal-module-launch.js':'portal-module-launch.js','/portal-pilot.css':'portal-pilot.css',
    '/portal-mobile.css':'portal-mobile.css','/portal-pilot/control':'portal-control.html',
    '/portal-pilot/control.js':'portal-control.js','/portal-pilot/control.css':'portal-control.css'};
  await page.route(host+'/**',async route=>{
    const p=new URL(route.request().url()).pathname;
    if(p==='/api/portal/workspace'||p==='/api/portal/mobile/workspace')
      return route.fulfill({status:200,json:payload});
    if(p==='/api/portal/control/registry')return route.fulfill({status:200,json:{checks:[],more:false}});
    if(p==='/api/portal/sales/home-preview')return route.fulfill({status:200,json:{has_data:false}});
    if(assets[p]){
      const f=assets[p],ext=path.extname(f);
      return route.fulfill({status:200,body:fs.readFileSync(path.join(root,f)),
        contentType:ext==='.html'?'text/html; charset=utf-8':ext==='.css'?'text/css':'application/javascript'});
    }
    return route.fulfill({status:404,body:''});
  });
  await page.goto(host+(mobile?'/mobile':'/'));
  await expect(page.locator('#workspace')).toBeVisible();
  const link=page.locator('a[href="/portal-pilot/control"]');
  if(allowed){
    await expect(link).toBeVisible();
    await expect(page.locator('a[href="'+(mobile?'/sales/mobile':'/sales')+'"]')).toBeVisible();
  } else {
    await expect(link).toHaveCount(0);
  }
  await expect(page.locator('a[href="/control"],a[href="/control/mobile"],a[href="/mobile/control"]')).toHaveCount(0);
}
test('desktop and mobile ordinary native Control tiles, same Sales link',async({browser})=>{
  for(const mobile of [false,true]){
    const context=await browser.newContext({viewport:mobile?{width:390,height:844}:{width:1440,height:900},isMobile:mobile,hasTouch:mobile,serviceWorkers:'block'});
    const page=await context.newPage();
    await workdesk(page,{mobile,allowed:true});
    await context.close();
  }
});
test('held ordinary Control never makes an active link',async({page})=>{
  await workdesk(page,{allowed:false});
});
