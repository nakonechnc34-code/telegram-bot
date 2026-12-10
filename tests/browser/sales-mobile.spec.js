const {test, expect, devices} = require('@playwright/test');
const path = require('node:path');
const frontend = path.resolve(__dirname,'../../frontend');
const csp = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; manifest-src 'self'; frame-ancestors 'none'";
const supported = {name:'Тестовый ТУ',workdesk_role:'territory_manager',connected_modules:{sales:'/sales'}};

async function mockPortal(page, workspace = supported) {
  await page.route(url => url.pathname === '/', route => route.fulfill({
    path:path.join(frontend,'portal-pilot.html'),headers:{'Content-Type':'text/html; charset=utf-8','Content-Security-Policy':csp},
  }));
  await page.route('**/api/portal/workspace',route => route.fulfill({json:workspace}));
}
async function mockSales(page) {
  const files = {'':'sales-mobile.html','/app.js':'sales-mobile.js','/app.css':'sales-mobile.css','/manifest.webmanifest':'sales-mobile.webmanifest'};
  await page.route(url => Object.hasOwn(files,url.pathname.replace(/^\/sales\/mobile(?=\/|$)/,'')) && url.pathname.startsWith('/sales/mobile'), route => {
    const suffix=new URL(route.request().url()).pathname.slice('/sales/mobile'.length);
    const type={'':'text/html; charset=utf-8','/app.js':'application/javascript','/app.css':'text/css','/manifest.webmanifest':'application/manifest+json'}[suffix];
    return route.fulfill({path:path.join(frontend,files[suffix]),headers:{'Content-Type':type,'Content-Security-Policy':csp}});
  });
  const calls=[];
  await page.route('**/api/portal/sales/*',route => {
    const body=route.request().postDataJSON(), view=route.request().url().split('/').pop();
    calls.push({body,view});
    const rows=[{key:'one',name:'Беляево',turnover:950},{key:'two',name:'ЦДМ',turnover:0}]
      .filter(row => !body.restaurant_keys?.length || body.restaurant_keys.includes(row.key));
    if (view==='plans') return route.fulfill({json:{data:{days:1,hall_configured:true,restaurants:rows.map(row=>({...row,actual:row.turnover,plan:800,plan_days:1,actual_days:1}))}}});
    if (view==='rating') return route.fulfill({json:{configured:true,period_goal:8,rows:rows.map(row=>({...row,confirmed_quantity:4,partial:true}))}});
    const comparisons=rows.map(row=>({...row,current:{sales:row.turnover,checks:row.turnover ? 10 : 0,delivery:row.turnover},
      previous:{sales:row.turnover ? 900 : 0,checks:row.turnover ? 9 : 0,delivery:row.turnover ? 900 : 0}}));
    if (body.mobile_refresh) return route.fulfill({json:{live_today:{date:'2026-12-10',closed_revision:'unchanged',turnover:1100,loaded_at:'15:08'}}});
    return route.fulfill({json:{turnover:950,has_data:true,cutoff_hour:15,restaurants:rows,
      live_today:{date:'2026-12-10',closed_revision:'unchanged',turnover:1000,loaded_at:'15:07'},previous_turnover:900,
      metrics:{checks:10,avg_check:95,discount_share:.04},previous_metrics:{checks:9,avg_check:100,discount_share:.03},
      channels:[{name:'Доставка',key:'delivery',turnover:950,previous:900}],comparisons,
      discount_month:{start:'2026-12-01',end:'2026-12-09',previous_start:'2026-11-01',previous_end:'2026-11-09',
        current:.052,previous:.04,restaurants:rows.map(row=>({...row,current:{discount_share:.05},previous:{discount_share:.04}}))}}});
  });
  return calls;
}

test('mouse desktop keeps the original Sales document, even in a narrow window',async ({page})=>{
  await page.setViewportSize({width:480,height:800});
  await mockPortal(page);
  await page.goto('/');
  await expect(page.getByRole('link',{name:'Sales',exact:true})).toHaveAttribute('href','/sales');
});

test.describe('iPhone Sales',()=>{
  const {defaultBrowserType, ...phone}=devices['iPhone 13'];
  test.use(phone);
  test('portal opens PWA; filters, restaurants, calendar and ratings share one selection',async ({page},testInfo)=>{
    const unexpected=[]; page.on('pageerror',e=>unexpected.push(e.message));
    await mockPortal(page);
    const calls=await mockSales(page);
    await page.goto('/');
    const link=page.getByRole('link',{name:'Sales',exact:true});
    await expect(link).toHaveAttribute('href','/sales/mobile');
    await link.click();
    await expect(page).toHaveURL(/\/sales\/mobile$/);
    await expect(page.getByRole('heading',{name:'Товарооборот сейчас'})).toBeVisible();
    await expect(page.getByText('Обновлено в 15:07 МСК')).toBeVisible();
    await expect(page.getByRole('button',{name:/Скидки.*5,2\s*%/})).toBeVisible();
    await page.screenshot({path:testInfo.outputPath('w-sales-pwa-overview.png')});
    await page.getByRole('button',{name:'Все рестораны'}).click();
    const search=page.getByRole('searchbox',{name:'Поиск ресторана'});
    await search.fill('Беля');
    await expect(page.getByLabel('ЦДМ',{exact:true})).toBeHidden();
    await page.getByLabel('Беляево',{exact:true}).uncheck();
    await search.fill('ЦДМ');
    await expect(page.getByLabel('ЦДМ',{exact:true})).toBeChecked();
    await page.getByRole('button',{name:'Применить'}).click();
    await expect.poll(()=>calls.at(-1)?.body.restaurant_keys).toEqual(['two']);
    await page.getByRole('button',{name:'Вчера'}).click();
    await expect(page.getByRole('heading',{name:'Товарооборот',exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Рестораны',exact:true}).click();
    await expect(page.locator('#report').getByRole('button',{name:/^ЦДМ/})).toBeVisible();
    await expect.poll(()=>calls.at(-1)?.view).toBe('plans');
    await expect(page.getByText(/^0\s*% плана$/)).toHaveCount(2);
    await page.screenshot({path:testInfo.outputPath('w-sales-pwa-restaurants.png')});
    await page.getByRole('button',{name:'Свои даты'}).click();
    const day=page.locator('#days button:enabled').first();
    await day.click(); await day.click();
    await page.getByRole('button',{name:'Применить'}).click();
    await expect.poll(()=>calls.at(-1)?.body.date_from?.endsWith('-01')).toBe(true);
    await page.getByRole('button',{name:'Рейтинг',exact:true}).click();
    await expect(page.getByText('Подтверждённая часть · неполные данные')).toBeVisible();
    expect(calls.at(-1)?.body.restaurant_keys).toEqual(['two']);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(unexpected).toEqual([]);
  });

  test('comparison and channels show one company row and sortable restaurant amounts',async ({page})=>{
    await mockSales(page);
    await page.goto('/sales/mobile');
    await page.getByRole('button',{name:'По ресторанам',exact:true}).click();
    const dialog=page.getByRole('dialog');
    await expect(dialog.getByRole('row').nth(1)).toContainText('По компании');
    await expect(dialog.getByRole('row').nth(2)).toContainText('Беляево');
    await dialog.getByRole('button',{name:/Сейчас/}).click();
    await expect(dialog.getByRole('row').nth(2)).toContainText('ЦДМ');
    await dialog.getByRole('button',{name:'Готово'}).click();
    await page.getByRole('button',{name:/^Доставка/}).click();
    await expect(dialog.getByRole('heading')).toHaveText('Доставка по ресторанам');
    await expect(dialog.getByRole('row',{name:/Беляево/})).toContainText(/950/);
    await dialog.getByRole('button',{name:'Готово'}).click();
    await page.getByRole('button',{name:/Скидки.*5,2/}).click();
    await expect(dialog.getByText(/1 декабря.*9 декабря.*1 ноября.*9 ноября/)).toBeVisible();
    await expect(dialog.getByRole('row').nth(1)).toContainText(/1,2 п\. п\./);
  });

  test('today updates automatically without switching the filter or clearing the summary',async ({page})=>{
    await page.clock.install();
    const calls=await mockSales(page);
    await page.goto('/sales/mobile');
    await expect(page.getByText('Обновлено в 15:07 МСК')).toBeVisible();
    await expect(page.getByRole('button',{name:'Обновить отчёт'})).toHaveCount(0);
    await page.clock.fastForward(61000);
    await expect(page.getByText('Обновлено в 15:08 МСК')).toBeVisible();
    expect(calls.at(-1)?.body.mobile_refresh).toBe(true);
    await expect(page.getByRole('button',{name:'Сегодня'})).toHaveAttribute('aria-pressed','true');
    await expect(page.getByRole('button',{name:'По ресторанам',exact:true})).toBeVisible();
  });

  test('no Sales grant means no tile on iPhone',async ({page})=>{
    await mockPortal(page,{...supported,connected_modules:{}});
    await page.goto('/');
    await expect(page.getByRole('heading',{name:'Рабочий стол'})).toBeVisible();
    await expect(page.getByRole('link',{name:'Sales',exact:true})).toHaveCount(0);
  });

  test('expired session sends the app back to the corporate portal',async ({page})=>{
    await mockPortal(page,{...supported,connected_modules:{}});
    await mockSales(page);
    await page.route('**/api/portal/sales/overview',route=>route.fulfill({status:401,json:{}}));
    await page.goto('/sales/mobile');
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole('heading',{name:'Рабочий стол'})).toBeVisible();
  });
});
