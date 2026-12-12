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
    const view=route.request().url().split('/').pop();
    const directory=[{key:'one',name:'Беляево',turnover:950},{key:'two',name:'ЦДМ',turnover:0}];
    if (view==='restaurants') return route.fulfill({json:{restaurants:directory}});
    const body=route.request().postDataJSON();
    calls.push({body,view});
    const rows=directory
      .filter(row => !body.restaurant_keys?.length || body.restaurant_keys.includes(row.key));
    if (view==='plans') return route.fulfill({json:{data:{days:1,hall_configured:true,restaurants:rows.map(row=>({...row,actual:row.turnover,plan:800,plan_days:1,actual_days:1}))}}});
    if (view==='rating') return route.fulfill({json:{configured:true,period_goal:8,rows:rows.map(row=>({...row,quantity:row.key==="one" ? 9 : 4}))}});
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
  test('portal opens PWA; only restaurants are shared while dates stay per tab',async ({page},testInfo)=>{
    const unexpected=[]; page.on('pageerror',e=>unexpected.push(e.message));
    await mockPortal(page);
    const calls=await mockSales(page);
    await page.goto('/');
    const link=page.getByRole('link',{name:'Sales',exact:true});
    await expect(link).toHaveAttribute('href','/sales/mobile');
    await link.click();
    await expect(page).toHaveURL(/\/sales\/mobile$/);
    await expect(page.getByRole('heading',{name:'Товарооборот сейчас'})).toBeVisible();
    await expect(page.getByText('Последнее обновление: 15:07 МСК')).toBeVisible();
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
    await expect(page.getByText('4 шт.',{exact:true})).toBeVisible();
    expect(calls.at(-1)?.body.restaurant_keys).toEqual(['two']);
    await expect(page.getByRole('button',{name:'Сегодня',exact:true})).toHaveAttribute('aria-pressed','true');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(unexpected).toEqual([]);
  });

  test('comparison and channels show one company row and sortable restaurant amounts',async ({page})=>{
    await mockSales(page);
    await page.goto('/sales/mobile');
    await page.getByRole('button',{name:/К прошлой неделе/}).click();
    const dialog=page.getByRole('dialog');
    await expect(dialog.getByRole('row').nth(1)).toContainText('По компании');
    await expect(dialog.getByRole('row').nth(2)).toContainText('Беляево');
    await dialog.getByRole('button',{name:/Сейчас/}).click();
    await expect(dialog.getByRole('row').nth(2)).toContainText('ЦДМ');
    await dialog.getByRole('button',{name:'Закрыть'}).click();
    await page.getByRole('button',{name:'Структура продаж',exact:true}).click();
    await expect(page.locator('#channels-dialog').getByRole('button',{name:/^Киоск/})).toBeVisible();
    await page.locator('#channels-dialog').getByRole('button',{name:/^Доставка/}).click();
    await expect(dialog.getByRole('heading')).toHaveText('Доставка по ресторанам');
    await expect(dialog.getByRole('row',{name:/Беляево/})).toContainText(/950/);
    await dialog.getByRole('button',{name:'Закрыть'}).click();
    await page.getByRole('button',{name:/Скидки.*5,2/}).click();
    await expect(dialog.getByText(/1 декабря.*9 декабря.*1 ноября.*9 ноября/)).toBeVisible();
    await expect(dialog.getByRole('row').nth(1)).toContainText(/1,2 п\. п\./);
  });

  test('today updates automatically without switching the filter or clearing the summary',async ({page})=>{
    await page.clock.install();
    const calls=await mockSales(page);
    await page.goto('/sales/mobile');
    await expect(page.getByText('Последнее обновление: 15:07 МСК')).toBeVisible();
    await expect(page.getByRole('button',{name:'Обновить отчёт'})).toHaveCount(0);
    await page.clock.fastForward(61000);
    await expect(page.getByText('Последнее обновление: 15:08 МСК')).toBeVisible();
    expect(calls.at(-1)?.body.mobile_refresh).toBe(true);
    await expect(page.getByRole('button',{name:'Сегодня'})).toHaveAttribute('aria-pressed','true');
    await expect(page.getByRole('button',{name:/К прошлой неделе/})).toBeVisible();
  });

  test('direct plan and rating controls, company not clickable, and sort in both directions',async ({page})=>{
    const calls=await mockSales(page);await page.goto('/sales/mobile');
    await page.locator('nav').getByRole('button',{name:'Рестораны',exact:true}).click();
    await expect(page.getByRole('heading',{name:'По компании'})).toBeVisible();
    await expect(page.locator('.plan-company button')).toHaveCount(0);
    for(const [label,value] of [['Зал','hall'],['Все каналы','all']]) {
      await page.getByRole('button',{name:label,exact:true}).click();
      await expect.poll(()=>calls.at(-1)?.body.channel).toBe(value);
    }
    await page.locator('#report').getByRole('button',{name:/^Беляево/}).click();
    await expect(page.locator('#details').getByRole('heading',{name:'Беляево'})).toBeVisible();
    await expect(page.locator('#details').getByText('Каналы продаж',{exact:true})).toBeVisible();
    await page.goBack();
    await expect(page.locator('#details')).toBeHidden();
    await expect(page.locator('nav').getByRole('button',{name:'Рестораны',exact:true})).toHaveAttribute('aria-current','page');
    await page.locator('nav').getByRole('button',{name:'Рейтинг',exact:true}).click();
    for(const [label,value] of [['Закуски','starters'],['Допы','extras'],['Лимонады','lemonades'],['Топпинг','topping']]) {
      await page.getByRole('button',{name:label,exact:true}).click();
      await expect.poll(()=>calls.at(-1)?.body.category).toBe(value);
    }
    const board=page.locator('.rating-board');
    await expect(board.locator('.line').nth(1)).toContainText('Беляево');
    await board.getByRole('button',{name:/Продано/}).click();
    await expect(board.locator('.line').nth(1)).toContainText('ЦДМ');
    await page.goBack();
    await expect(page.locator('nav').getByRole('button',{name:'Сводка',exact:true})).toHaveAttribute('aria-current','page');
  });

  test('calendar and picker: preset, rating boundaries, reset count and browser Back',async ({page})=>{
    await page.clock.setFixedTime(new Date('2026-12-10T12:15:00Z'));
    const calls=await mockSales(page);await page.goto('/sales/mobile');
    for(const [label,value] of [['Вчера','yesterday'],['7 дней','7d'],['30 дней','30d'],['Сегодня','1d']]) {
      await page.getByRole('button',{name:label,exact:true}).click();
      await expect.poll(()=>calls.at(-1)?.body.period).toBe(value);
    }
    await page.locator('#choose-restaurants').click();
    const picker=page.locator('#restaurants');
    await expect(picker.locator('#restaurant-count')).toHaveText('Все рестораны');
    await picker.getByRole('button',{name:'Снять все'}).click();
    await expect(picker.locator('#apply-restaurants')).toBeDisabled();
    await expect(picker.locator('#restaurant-count')).toHaveText('0 из 2');
    await picker.getByRole('button',{name:'Выбрать все'}).click();
    await expect(picker.locator('#apply-restaurants')).toBeEnabled();
    await page.goBack();await expect(picker).toBeHidden();await expect(page).toHaveURL(/sales\/mobile$/);
    await page.locator('nav').getByRole('button',{name:'Рейтинг',exact:true}).click();
    const cal=page.locator('#calendar-dialog');await page.locator('#choose-dates').click();
    await expect(cal.locator('#apply-dates')).toBeEnabled();
    await expect(cal.locator('#days [aria-pressed=true]')).toHaveCount(1);
    await expect(cal.locator('#next-month')).toBeDisabled();
    await cal.locator('#prev-month').click();
    await expect(cal.locator('#prev-month')).toBeDisabled();
    await expect(cal.locator('#days button').first()).toBeDisabled();
    await cal.locator('#next-month').click();
    const days=cal.locator('#days button');await days.nth(6).click();
    await expect(cal.locator('#apply-dates')).toBeDisabled();await days.nth(2).click();
    await expect(cal.locator('#days [aria-pressed=true]')).toHaveCount(5);
    await cal.locator('#apply-dates').click();
    await expect.poll(()=>calls.at(-1)?.body.date_from).toBe('2026-12-03');
    await expect.poll(()=>calls.at(-1)?.body.date_to).toBe('2026-12-07');
  });

  test('a rejected point never silently widens the report, account exit asks first',async ({page})=>{
    await mockPortal(page); const calls=await mockSales(page);
    await page.route('**/api/portal/sales/overview',route=>route.request().postDataJSON().restaurant_keys ?
      route.fulfill({status:403,json:{}}) : route.fallback());
    await page.goto('/sales/mobile');
    await page.locator('#choose-restaurants').click();
    await page.getByLabel('Беляево',{exact:true}).uncheck();
    await page.locator('#apply-restaurants').click();
    await expect(page.locator('#status')).toContainText('больше недоступен');
    expect(calls).toHaveLength(1);
    await page.locator('nav').getByRole('button',{name:'Ещё',exact:true}).click();
    await page.getByRole('button',{name:'Выйти из Sales',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Выйти из Sales?'})).toBeVisible();
    await page.locator('#leave-dialog').getByRole('button',{name:'Отмена'}).click();
    await expect(page.getByRole('heading',{name:'Аккаунт'})).toBeVisible();
    await page.getByRole('button',{name:'Выйти из Sales',exact:true}).click();
    await page.getByRole('link',{name:'Выйти',exact:true}).click();
    await expect(page).toHaveURL(/\/$/);
  });

  test('each comparison action, channel with no data, close, and retry',async ({page})=>{
    const calls=await mockSales(page);let fail=true;
    await page.route('**/api/portal/sales/overview',route=>{
      if(fail){fail=false;return route.fulfill({status:503,json:{error:'fixture'}});}
      return route.fallback();
    });
    await page.goto('/sales/mobile');await expect(page.locator('#status')).toHaveText('Отчёт временно недоступен.');
    await page.locator('#retry').click();
    await expect(page.locator('#live-amount')).toBeVisible();
    await expect(page.locator('#retry')).toBeHidden();
    expect(calls).toHaveLength(1);
    const dialog=page.locator('#details');
    for (const [label,title] of [[/^Чеки/,'Чеки по ресторанам'],[/^Средний чек/,'Средний чек по ресторанам'],[/^Скидки/,'Скидки по ресторанам']]) {
      await page.locator('#report').getByRole('button',{name:label}).click();
      await expect(dialog.getByRole('heading')).toHaveText(title);
      await dialog.getByRole('button',{name:/Разница/}).click();
      await expect(dialog.locator('[aria-sort=ascending]')).toHaveText(/Разница/);
      await dialog.getByRole('button',{name:/Разница/}).click();
      await expect(dialog.locator('[aria-sort=descending]')).toHaveText(/Разница/);
      await dialog.getByRole('button',{name:'Закрыть'}).click();await expect(dialog).toBeHidden();
    }
    const chooser=page.locator('#channels-dialog');
    for (const title of ['Касса','Доставка','Приложение','Киоск','Не распределено']) {
      await page.getByRole('button',{name:'Структура продаж',exact:true}).click();
      await chooser.getByRole('button',{name:title,exact:false}).click();
      await expect(dialog.getByRole('heading')).toHaveText(title+' по ресторанам');
      await page.goBack();await expect(dialog).toBeHidden();
    }
  });

  test('Android channel shares appear only for reconciled amounts and every row opens comparison',async ({page},testInfo)=>{
    await mockSales(page);
    let live={date:'2026-12-10',turnover:1000,channels:[
      {type:'Зал',sales:600},{type:'Доставка',sales:250},{type:'Приложение',sales:100},
      {type:'Киоск',sales:50},{type:'Не распределено',sales:0},
    ]};
    await page.route('**/api/portal/sales/overview',route=>route.fulfill({json:{
      turnover:1000,has_data:true,live_today:live,previous_turnover:900,restaurants:[],
      channels:[{key:'hall',turnover:600,previous:550}],comparisons:[],
    }}));
    await page.goto('/sales/mobile');
    await expect(page.locator('#live-stamp')).toHaveText('Нет отметки о загрузке');
    const amounts=page.locator('#channel-amounts');
    await expect(amounts.locator('.channel-mix rect')).toHaveCount(4);
    await expect(amounts.locator('[data-channel=hall]').first()).toHaveAttribute('width','600');
    await expect(amounts.getByRole('button',{name:/Касса.*60\s*%/})).toBeVisible();
    await expect(amounts.getByRole('button',{name:/Не распределено/})).toHaveCount(0);
    for(const [name,share] of [['Касса',60],['Доставка',25],['Приложение',10],['Киоск',5]]) {
      await amounts.getByRole('button',{name:new RegExp(name+'.*'+share+'\\s*%')}).click();
      await expect(page.locator('#detail-title')).toHaveText(name+' по ресторанам');
      await expect(page.getByText('Нет данных по ресторанам за выбранный период')).toBeVisible();
      await page.getByRole('button',{name:'Закрыть',exact:true}).click();
      await expect(page.locator('#details')).toBeHidden();
    }
    await page.screenshot({path:testInfo.outputPath('w-sales-pwa-channels.png')});
    live={...live,turnover:950}; await page.reload();
    await expect(amounts.getByRole('button',{name:/Касса/})).toBeVisible();
    await expect(amounts.locator('.channel-mix, .channel-values small')).toHaveCount(0);
    live={...live,turnover:600,channels:[{type:'Касса',sales:650},{type:'Доставка',sales:-50}]};
    await page.reload();
    await expect(amounts.getByRole('button',{name:/Доставка/})).toBeVisible();
    await expect(amounts.locator('.channel-mix')).toHaveCount(0);
    live={...live,turnover:0,channels:[]}; await page.reload();
    await expect(amounts).toHaveText('Нет продаж в каналах за период');
  });

  test('compact comparison fits the viewport and restaurant progress is inside the touch target',async ({page},testInfo)=>{
    await page.setViewportSize({width:320,height:690});
    await mockSales(page);
    await page.route('**/api/portal/sales/plans',route=>route.fulfill({json:{data:{
      days:1,intraday:true,hall_configured:true,restaurants:[
        {key:'one',name:'Беляево',actual:950,plan:1200,pace:{actual:950,as_of:'15:07',history_days:3,plan_to_now:1000}},
        {key:'two',name:'ЦДМ',actual:400,plan:900,pace:{actual:400,history_days:2,plan_to_now:500}},
      ],
    }}}));
    await page.goto('/sales/mobile');
    await page.getByRole('button',{name:/К прошлой неделе/}).click();
    const dialog=page.locator('#details'), body=dialog.locator('.comparison-table tbody');
    await expect(body.getByRole('row').first()).toHaveCSS('display','grid');
    await expect(body.getByRole('row').nth(1).locator('td').first()).toHaveAttribute('data-label','Сейчас');
    await expect.poll(()=>dialog.locator('.detail-content').evaluate(e=>e.scrollWidth<=e.clientWidth)).toBe(true);
    await dialog.getByRole('button',{name:/Разница/}).click();
    await expect(dialog.locator('[aria-sort=ascending]')).toHaveText(/Разница/);
    await page.screenshot({path:testInfo.outputPath('w-sales-pwa-comparison-320.png')});
    await page.goBack();
    await page.locator('nav').getByRole('button',{name:'Рестораны',exact:true}).click();
    const tile=page.locator('button.restaurant-tile').filter({hasText:'Беляево'});
    await expect(tile).toContainText('План 1');
    await expect(tile).toContainText('15:07 МСК');
    await expect(tile.locator('progress')).toBeVisible();
    await expect(page.locator('button.restaurant-tile').filter({hasText:'ЦДМ'})).toContainText('Нет снимка iiko на сегодня');
    await tile.locator('progress').click();
    await expect(dialog.getByRole('heading',{name:'Беляево'})).toBeVisible();
    await expect(dialog.getByText('Чеки',{exact:true})).toBeVisible();
    await dialog.getByRole('button',{name:'Закрыть',exact:true}).click();
    await expect(dialog).toBeHidden();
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
