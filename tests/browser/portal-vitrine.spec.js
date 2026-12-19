const {test, expect, devices}=require('@playwright/test');
const path=require('node:path');
const frontend=path.resolve(__dirname,'../../frontend');
const {defaultBrowserType, ...phone}=devices['iPhone 13'];
test.use({...phone,timezoneId:'America/New_York',reducedMotion:'reduce'});
const start=Date.UTC(2026,11,19,18,55);
const tag=(page)=>page.locator('html');
async function wire(page,{broken=false}={}){
  await page.route('**/mobile',r=>r.fulfill({path:path.join(frontend,'portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({status:401,json:{}}));
  await page.route('**/api/portal/mobile/iphone-vitrine',r=>r.fulfill({json:{
    enabled:true,version:1,theme:'wokker-winter-2026-vitrine-v1',startsAtMs:start,
    endsAtMs:null,serverNowMs:start-1000,validUntilMs:start+59000
  }}));
  await page.route('**/portal-vitrine-v1/tree.webp',r=>r.fulfill({path:path.join(frontend,'workdesk-fir-cutout.webp')}));
  await page.route('**/portal-vitrine-v1/*.png',r=>broken?r.abort():
    r.fulfill({path:path.join(frontend,new URL(r.request().url()).pathname.split('/').pop())}));
}
test('opened login crosses UTC boundary and loses decoration offline',async({page})=>{
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.clock.install({time:new Date(start-2000)});
  await wire(page);
  await page.goto('/mobile');
  await expect(page.locator('#entry')).toBeVisible();
  await expect(tag(page)).not.toHaveAttribute('data-vitrine','login');
  await page.clock.runFor(2500);
  await expect(tag(page)).toHaveAttribute('data-vitrine','login');
  await expect(page.getByText('С наступающим Новым годом!')).toBeVisible();
  const snow=page.locator('#entry .holiday-snow');
  await expect(snow).toBeHidden();
  await page.emulateMedia({reducedMotion:'no-preference'});
  await expect(snow).toBeVisible();
  await expect(snow).toHaveCSS('pointer-events','none');
  await expect(snow).toHaveCSS('z-index','-1');
  await expect(snow.locator('i').first()).toHaveCSS('animation-name','wokkerSnow');
  const submit=page.getByRole('button',{name:'Войти'});
  await expect(submit).toBeEnabled();
  expect(await submit.evaluate(button=>{
    const rect=button.getBoundingClientRect();
    return button.contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2));
  })).toBe(true);
  await page.emulateMedia({reducedMotion:'reduce'});
  await expect(snow).toBeHidden();
  await page.evaluate(()=>window.dispatchEvent(new Event('pagehide')));
  await expect(tag(page)).not.toHaveAttribute('data-vitrine','login');
  await page.evaluate(()=>window.dispatchEvent(new Event('pageshow')));
  await page.clock.runFor(2500);
  await expect(tag(page)).toHaveAttribute('data-vitrine','login');
  await page.evaluate(()=>window.dispatchEvent(new Event('offline')));
  await expect(tag(page)).not.toHaveAttribute('data-vitrine','login');
});
test('320 compact and a broken main asset stay ordinary',async({page})=>{
  await page.setViewportSize({width:320,height:680});
  await page.clock.install({time:new Date(start)});
  await wire(page,{broken:true});
  await page.goto('/mobile');
  await expect(page.locator('#entry')).toBeVisible();
  await page.clock.runFor(2500);
  await expect(tag(page)).not.toHaveAttribute('data-vitrine','login');
  await expect(tag(page)).not.toHaveAttribute('data-vitrine-gifts','');
});

test('iPhone home shows the dedicated decoration, staff subpages do not',async({page})=>{
  await page.clock.install({time:new Date(start)});
  await wire(page);
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{workdesk_role:'other',connected_modules:{}}}));
  await page.goto('/mobile');
  await expect(page.locator('#workspace')).toBeVisible();
  await page.clock.runFor(2500);
  await expect(tag(page)).toHaveAttribute('data-vitrine','home');
  await expect(page.locator('#entry')).toBeHidden();
  await expect(page.locator('.holiday-mobile-scene')).toBeVisible();
  await page.emulateMedia({reducedMotion:'no-preference'});
  await expect(page.locator('#workspace > .holiday-snow')).toBeVisible();
  await expect(page.locator('#workspace > .holiday-snow')).toHaveCSS('pointer-events','none');
  await expect(page.locator('#workspace > .holiday-snow')).toHaveCSS('z-index','-1');
  await page.emulateMedia({reducedMotion:'reduce'});
  await expect(page.locator('#workspace > .holiday-snow')).toBeHidden();
  await page.route('**/mobile/profile', r=>r.fulfill({path:path.join(frontend,'portal-staff-mobile.html')}));
  await page.goto('/mobile/profile');
  await expect(tag(page)).not.toHaveAttribute('data-vitrine','home');
});

test('320 layout with 150% text keeps login usable and skips gifts',async({page})=>{
  await page.setViewportSize({width:320,height:680});
  await page.addInitScript(()=>document.documentElement.style.fontSize='150%');
  await page.clock.install({time:new Date(start)});
  await wire(page);
  await page.goto('/mobile');
  await page.clock.runFor(2500);
  await expect(tag(page)).toHaveAttribute('data-vitrine','login');
  await expect(page.getByText('С наступающим Новым годом!')).toBeVisible();
  await expect(tag(page)).not.toHaveAttribute('data-vitrine-gifts','');
  await expect(page.getByLabel('Логин')).toBeVisible();
  await expect(page.getByLabel('Пароль')).toBeVisible();
  const enter=page.getByRole('button',{name:'Войти'});
  await enter.scrollIntoViewIfNeeded();
  await expect(enter).toBeInViewport();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(320);
});
