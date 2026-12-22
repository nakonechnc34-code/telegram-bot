const {test, expect, devices}=require('@playwright/test');
const path=require('node:path');
const frontend=path.resolve(__dirname,'../../frontend');
test.use({serviceWorkers:'block'});

test('standards desktop advertises only the three restricted work modules',async({page})=>{
  await page.setViewportSize({width:1360,height:900});
  await page.route(url=>url.pathname==='/',r=>r.fulfill({path:path.join(frontend,'portal-pilot.html')}));
  await page.route('**/api/portal/workspace',r=>r.fulfill({json:{
    name:'Тестовый специалист',position:'Специалист по стандартам',workdesk_role:'other',
    connected_modules:{sales:'/sales/mobile',control:'/control/reports',medbooks:'/medbooks'}
  }}));
  await page.goto('/');
  const tiles=page.locator('#sections');
  await expect(tiles.getByRole('link',{name:'Sales',exact:true})).toHaveAttribute('href','/sales/mobile');
  await expect(tiles.getByRole('link',{name:'Control',exact:true})).toHaveAttribute('href','/control/reports');
  await expect(tiles.getByRole('link',{name:'Медкнижки',exact:true})).toHaveAttribute('href','/medbooks');
  await expect(tiles.getByRole('link')).toHaveCount(3);
  await expect(page.locator('#workdesk-admin')).toBeHidden();
});

test('standards mobile grants do not advertise legacy Sales or schedule',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.join(frontend,'portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{
    name:'Тестовый специалист',position:'Специалист по стандартам',workdesk_role:'other',
    connected_modules:{sales:'/sales',control:'/mobile/control',medbooks:'/mobile/medbooks'},
    control_mobile:'/mobile/control'
  }}));
  await page.route('**/api/portal/sales/home-preview',r=>r.fulfill({json:{has_data:false}}));
  await page.route('**/api/portal/control/registry',r=>r.fulfill({status:403,json:{}}));
  await page.goto('/mobile');
  const tiles=page.locator('#sections');
  await expect(tiles.getByRole('link',{name:'Sales',exact:true})).toHaveAttribute('href','/sales/mobile');
  await expect(tiles.getByRole('link',{name:'Wokker Control',exact:true})).toHaveAttribute('href','/mobile/control');
  await expect(tiles.getByRole('link',{name:'Медкнижки',exact:true})).toHaveAttribute('href','/mobile/medbooks');
  await expect(tiles.getByRole('link')).toHaveCount(3);
  await expect(tiles.getByRole('button',{name:'Расписание команды',exact:true})).toHaveCount(0);
});
