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

  test('bounded mobile requests: identical pending scope and dismissed detail', async ({page},testInfo)=>{
    const baseline=process.env.SALES_MOBILE_BASELINE;
    await page.emulateMedia({reducedMotion:"reduce"});
    await page.clock.setFixedTime(new Date('2026-12-10T12:15:00Z'));
    await mockSales(page);
    if(baseline) await page.route('**/sales/mobile/app.js?*',route=>route.fulfill({
      path:baseline,contentType:'application/javascript',headers:{'Content-Security-Policy':csp}
    }));
    const rows=Array.from({length:18},(_,i)=>({key:"point-"+i,name:"Ресторан "+String(i+1).padStart(2,"0"),turnover:950+i*10}));
    const calls=[], delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
    let releaseOverview,releaseClosedDetail;
    const overviewGate=new Promise(resolve=>{releaseOverview=resolve;}), closedDetailGate=new Promise(resolve=>{releaseClosedDetail=resolve;});
    await page.addInitScript(()=>{
      window.fixtureRequests=[];
      const original=window.fetch;
      window.fetch=function(url,options){
        if(typeof url==="string"&&url.startsWith("/api/portal/sales/")){
          const body=options?.body ? JSON.parse(options.body) : {};
          const item={url,body,aborted:false};
          window.fixtureRequests.push(item);
          options?.signal?.addEventListener("abort",()=>{item.aborted=true;},{once:true});
        }
        return original.call(this,url,options);
      };
      window.fixtureDocument=123;
    });
    const data=(body)=>{
      const scoped=rows.filter(row=>body.restaurant_key?row.key===body.restaurant_key:
        !body.restaurant_keys?.length||body.restaurant_keys.includes(row.key));
      const total=scoped.reduce((sum,row)=>sum+row.turnover,0);
      return {turnover:total,has_data:true,cutoff_hour:15,restaurants:scoped,previous_turnover:total,
        metrics:{checks:scoped.length,avg_check:950,discount_share:.04},previous_metrics:{checks:scoped.length,avg_check:950,discount_share:.03},
        channels:[{key:'hall',turnover:total,checks:scoped.length}],
        comparisons:scoped.map(row=>({...row,current:{sales:row.turnover,hall:row.turnover,checks:1},
          previous:{sales:row.turnover,hall:row.turnover,checks:1}})),
        timeline:Array.from({length:7},(_,i)=>({label:String(8+i).padStart(2,"0")+":00",
          actual:i===6?total:0,previous:i===6?total:0}))};
    };
    await page.route('**/api/portal/sales/*',async route=>{
      const view=route.request().url().split('/').pop();
      if(view==='restaurants') return route.fulfill({json:{restaurants:rows}});
      const body=route.request().postDataJSON();calls.push({view,body});
      if(view==='plans') return route.fulfill({json:{data:{days:1,hall_configured:true,
        restaurants:rows.map(row=>({...row,actual:row.turnover,plan:800,plan_days:1,actual_days:1}))}}});
      if(view!=='overview') return route.fallback();
      // Same finite fixture latency across both revisions; no mock data leaves localhost.
      await Promise.all([delay(1600),body.restaurant_key==='point-0'?closedDetailGate:body.restaurant_key?Promise.resolve():overviewGate]);
      await route.fulfill({json:data(body)}).catch(()=>{});
    });
    const start=performance.now();
    await page.goto('/sales/mobile');
    await expect.poll(()=>calls.length).toBe(1);
    // Keep the first response in flight while an unmodified directory selection is applied.
    await page.locator('#choose-restaurants').click();
    await expect(page.locator('#restaurant-count')).toHaveText('Все рестораны');
    await expect(page.locator('#restaurant-list input')).toHaveCount(18);
    await delay(250);
    await page.locator('#apply-restaurants').click();
    releaseOverview();
    await expect(page.locator('#live-amount')).toBeVisible();
    const firstReportMs=Math.round(performance.now()-start);
    const initialCount=calls.filter(x=>x.view==='overview').length;
    expect(initialCount).toBe(baseline?2:1);
    await expect(page.locator('#live-amount')).not.toHaveText('—');
    await expect(page.locator('.turnover-trigger')).toBeVisible();
    await page.locator('nav').getByRole('button',{name:'План',exact:true}).click();
    await expect(page.locator('#report .restaurant-card')).toHaveCount(19);
    await page.locator('#report').getByRole('button',{name:/^Ресторан 01/}).click();
    await expect.poll(()=>calls.some(x=>x.body.restaurant_key==="point-0")).toBe(true);
    await page.locator('#details').getByRole('button',{name:'Закрыть',exact:true}).click();
    await expect(page.locator('#details')).toBeHidden();
    releaseClosedDetail();
    await page.locator('#report').getByRole('button',{name:/^Ресторан 02/}).click();
    await expect(page.locator('#details').getByRole('heading',{name:'Ресторан 02'})).toBeVisible();
    await expect(page.locator('#details').getByText('Каналы продаж',{exact:true})).toBeVisible();
    const stats=await page.evaluate(()=>window.fixtureRequests);
    const details=stats.filter(x=>x.body.restaurant_key);
    expect(details.map(x=>x.body.restaurant_key)).toEqual(["point-0","point-1"]);
    expect(details.map(x=>x.aborted)).toEqual([!baseline,false]);
    expect(await page.evaluate(()=>window.fixtureDocument)).toBe(123);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    console.log("SALES_MOBILE_REQUEST_METRICS "+JSON.stringify({
      version:baseline?"baseline":"candidate",browser:testInfo.project.use.browserName,
      restaurants:18,fixtureLatencyMs:1600,firstReportMs,initialCount,
      detailRequests:details.length,dismissedDetailAborted:details[0].aborted
    }));
  });
  test('floating tabs hug the safe edge without covering the last report',async ({page})=>{
    await mockSales(page);
    await page.goto('/sales/mobile');
    const nav=page.getByRole('navigation',{name:'Разделы Sales'});
    const geometry=()=>nav.evaluate(el=>{
      const box=el.getBoundingClientRect();
      return { bottom:window.innerHeight-box.bottom, height:box.height,
        padding:parseFloat(getComputedStyle(document.body).paddingBottom) };
    });
    const check=async inset=>{
      await nav.evaluate((el,size)=>el.style.setProperty('--sales-safe-bottom',size+'px'),inset);
      const measured=await geometry();
      expect(measured.bottom).toBeCloseTo(inset+2,0);
      expect(measured.height).toBeGreaterThanOrEqual(44);
      await nav.evaluate(el=>el.style.removeProperty('--sales-safe-bottom'));
    };
    await check(0);
    await check(34);
    await page.locator('html').evaluate(el=>el.setAttribute('data-sales-native',''));
    await expect.poll(()=>page.locator('body').evaluate(el=>getComputedStyle(el).paddingTop)).toBe('0px');
    await page.getByText('К прошлой неделе',{exact:true}).click();
    const details=page.getByRole('dialog',{name:'Сравнение по ресторанам'});
    await expect(details).toBeVisible();
    const detailTop=()=>details.evaluate(el=>el.getBoundingClientRect().top);
    await expect.poll(detailTop).toBeGreaterThanOrEqual(12);
    await details.evaluate(el=>el.style.setProperty('--sales-safe-top','47px'));
    await expect.poll(detailTop).toBeGreaterThanOrEqual(47);
    await details.getByRole('button',{name:'Закрыть',exact:true}).click();
    await expect(details).toBeHidden();
    const native=await geometry();
    expect(native.bottom).toBeCloseTo(2,0);
    expect(native.padding).toBeGreaterThan(native.height+native.bottom);
    for(const name of ['План','Рейтинг','Ещё','Сводка']){
      const button=nav.getByRole('button',{name,exact:true});
      await button.click();
      await expect(button).toHaveAttribute('aria-current','page');
      expect((await geometry()).bottom).toBeCloseTo(2,0);
    }
  });

  test('date, channel and bottom capsules glide without delaying their action',async ({page})=>{
    await page.emulateMedia({reducedMotion:'no-preference'});
    const calls=await mockSales(page);
    await page.goto('/sales/mobile');
    const periods=page.locator('#filters .period'), nav=page.locator('nav.tabs .frame');
    const marker=(el,pseudo)=>el.evaluate((node,pseudo)=>({duration:getComputedStyle(node,pseudo).transitionDuration,index:node.style.getPropertyValue('--pill-index'),transform:getComputedStyle(node,pseudo).transform}),pseudo);
    const yesterday=periods.getByRole('button',{name:'Вчера',exact:true});
    await yesterday.tap();
    await expect(yesterday).toHaveAttribute('aria-pressed','true');
    await expect.poll(()=>calls.some(c=>c.body.period==='yesterday')).toBe(true);
    expect((await marker(periods,'::before')).duration).toContain('0.3s');
    expect((await marker(periods,'::before')).index).toBe('1');
    const group=page.getByRole('group',{name:'Показатель структуры продаж'});
    const counts=group.getByRole('button',{name:'По чекам',exact:true});
    const metricGroup=page.locator('.metrics');
    await expect(metricGroup.getByRole('button')).toHaveCount(3);
    expect(await metricGroup.locator('.metric').nth(1).evaluate(node=>getComputedStyle(node).borderInlineStartWidth)).toBe('1px');
    await counts.tap();
    await expect(counts).toHaveAttribute('aria-pressed','true');
    expect((await marker(group,'::after')).index).toBe('1');
    expect(await counts.evaluate(node=>node.getBoundingClientRect().height)).toBeGreaterThanOrEqual(44);
    const switchHeight=await group.evaluate(node=>getComputedStyle(node,'::before').top);
    expect(switchHeight).toBe('6px');
    for(const [index,name] of [[1,'План'],[2,'Рейтинг'],[3,'Ещё'],[0,'Сводка']]){
      await nav.getByRole('button',{name,exact:true}).tap();
      await expect(nav.getByRole('button',{name,exact:true})).toHaveAttribute('aria-current','page');
      expect((await marker(nav,'::before')).index).toBe(String(index));
    }
    await page.emulateMedia({reducedMotion:'reduce'});
    expect((await marker(nav,'::before')).duration).toBe('0s');
    expect((await marker(periods,'::before')).duration).toBe('0s');
  });

  test('shared Sales header stays aligned and Plan shows no duplicate title',async ({page})=>{
    await mockSales(page);
    await page.goto('/sales/mobile');
    await expect(page.locator('.sales-brand')).toHaveText(/W.*Sales/);
    await expect(page.locator('.sales-brand span').first()).toHaveCSS('color','rgb(147, 36, 53)');

    const nav=page.getByRole('navigation',{name:'Разделы Sales'});
    const shared=page.locator('.sales-brand, #filters > .period, #filters > .controls');
    const positions=()=>shared.evaluateAll(nodes => nodes.map(n=>[n.offsetLeft,n.offsetTop,n.offsetWidth,n.offsetHeight]));
    const original=await positions();
    expect(original).toHaveLength(3);
    for(const name of ['План','Рейтинг','Сводка']){
      await nav.getByRole('button',{name,exact:true}).click();
      await expect(nav.getByRole('button',{name,exact:true})).toHaveAttribute('aria-current','page');
      await expect(page.getByRole('button',{name:'Свои даты'})).toBeVisible();
      await expect(page.locator('.sales-brand')).toBeVisible();
      await expect(page.getByText('План-факт по ресторанам',{exact:true})).toHaveCount(0);
      expect(await positions()).toEqual(original);
      expect(await nav.getByRole('button',{name,exact:true}).evaluate(el=>el.offsetHeight)).toBeGreaterThanOrEqual(44);
    }
    await expect(nav.locator('use[href="#dock-plan"]')).toHaveCount(1);
    await nav.getByRole('button',{name:'Ещё',exact:true}).click();
    await expect(page.locator('.sales-brand')).toBeVisible();
    await expect(page.locator('#filters')).toBeHidden();
  });

  test('restaurant comparison colors gains and losses and leaves zero or unavailable neutral',async ({page})=>{
    await mockSales(page);
    await page.route('**/api/portal/sales/overview',route=>route.fulfill({json:{
      turnover:1000,previous_turnover:1000,has_data:true,metrics:{},restaurants:[],channels:[],
      comparisons:[
        {key:'one',name:'ЦДМ',current:{sales:300},previous:{sales:100}},
        {key:'two',name:'Беляево',current:{sales:100},previous:{sales:300}},
        {key:'three',name:'Океания',current:{sales:150},previous:{sales:150}},
        {key:'four',name:'Кузьминки',current:{sales:80},previous:null},
      ],
    }}));
    await page.goto('/sales/mobile');
    await page.getByRole('button',{name:'Вчера',exact:true}).click();
    await page.getByRole('button',{name:/К прошлой неделе/}).click();
    const dialog=page.getByRole('dialog');
    await expect(dialog.getByRole('row',{name:/ЦДМ/}).getByRole('cell').last()).toHaveClass('positive');
    await expect(dialog.getByRole('row',{name:/Беляево/}).getByRole('cell').last()).toHaveClass('negative');
    for(const name of ['Океания','Кузьминки']){
      await expect(dialog.getByRole('row',{name:new RegExp(name)}).getByRole('cell').last()).not.toHaveClass(/positive|negative/);
    }
  });

  test('today restaurants keep plan bars and point details without a duplicate plan heading',async ({page})=>{
    await mockSales(page);
    await page.route('**/api/portal/sales/plans',route=>route.fulfill({json:{data:{
      days:1,intraday:true,hall_configured:true,
      restaurants:[
        {key:'one',name:'Беляево',actual:950,plan:1500,pace:{actual:950,plan_to_now:800,as_of:'15:07',history_days:3}},
        {key:'two',name:'ЦДМ',actual:600,plan:1100,pace:{actual:600,plan_to_now:800,as_of:'15:07',history_days:3}},
      ],
    }}}));
    await page.goto('/sales/mobile');
    await page.locator('nav').getByRole('button',{name:'План',exact:true}).click();
    await expect(page.getByRole('button',{name:/^По компании/})).toBeVisible();
    await expect(page.getByRole('progressbar')).toHaveCount(3);
    await expect(page.getByText('Темп дневного плана',{exact:true})).toHaveCount(0);
    await expect(page.getByText('Факт и план на одну и ту же минуту · МСК',{exact:true})).toHaveCount(0);
    await page.getByRole('button',{name:/Беляево/}).click();
    await expect(page.getByRole('dialog').getByText('На 15:07 МСК',{exact:true})).toBeVisible();
    await expect(page.getByRole('dialog').getByText('План к этому времени',{exact:true})).toBeVisible();
  });

  test('portal opens PWA; only restaurants are shared while dates stay per tab',async ({page},testInfo)=>{
    const unexpected=[]; page.on('pageerror',e=>unexpected.push(e.message));
    await mockPortal(page);
    const calls=await mockSales(page);
    await page.goto('/');
    const link=page.getByRole('link',{name:'Sales',exact:true});
    await expect(link).toHaveAttribute('href','/sales/mobile');
    // This static Sales fixture has no portal server. Assert the real form
    // contract before simulating only the browser-navigation response.
    await page.route('**/api/portal/launch', async route => {
      expect(route.request().method()).toBe('POST');
      expect([...new URLSearchParams(route.request().postData() || '')]).toEqual([['destination','/sales/mobile']]);
      // WebKit's test router cannot fulfill an intercepted request with a 303.
      // Real HTTP 303 behavior is covered in the portal integration tests.
      await route.fulfill({contentType:'text/html',
        body:'<!doctype html><meta http-equiv="refresh" content="0;url=/sales/mobile">'});
    }, {times:1});
    await link.click();
    await expect(page).toHaveURL(/\/sales\/mobile$/);
    await expect(page.getByRole('link',{name:/Вернуться на портал/})).toBeVisible();
    await expect(page.getByRole('heading',{name:'Товарооборот сейчас'})).toHaveCount(0);
    await expect(page.getByRole('region',{name:'Товарооборот'}).locator('#live-amount')).toBeVisible();
    await expect(page.getByText('Последнее обновление: 15:07 МСК')).toBeVisible();
    await expect(page.getByRole('button',{name:/Скидки.*4\s*%/})).toBeVisible();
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
    await expect(page.getByRole('region',{name:'Товарооборот'}).locator('#live-amount')).toBeVisible();
    await page.getByRole('button',{name:'План',exact:true}).click();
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

  test('comparison and channels show one company card and sortable restaurant amounts',async ({page})=>{
    await mockSales(page);
    await page.goto('/sales/mobile');
    await page.getByRole('button',{name:/К прошлой неделе/}).click();
    const dialog=page.getByRole('dialog');
    await expect(dialog.getByRole('heading',{name:'По компании'})).toHaveCount(1);
    await expect(dialog.getByRole('table').getByText('По компании')).toHaveCount(0);
    await expect(dialog.getByRole('row').nth(1)).toContainText('Беляево');
    await dialog.getByRole('button',{name:/Сейчас/}).click();
    await expect(dialog.getByRole('row').nth(1)).toContainText('ЦДМ');
    await dialog.getByRole('button',{name:'Закрыть'}).click();
    await page.getByRole('button',{name:'Структура продаж',exact:true}).click();
    await expect(page.locator('#channels-dialog').getByRole('button',{name:/^Киоск/})).toBeVisible();
    await page.locator('#channels-dialog').getByRole('button',{name:/^Доставка/}).click();
    await expect(dialog.getByRole('heading',{level:2})).toHaveText('Доставка по ресторанам');
    await expect(dialog.getByRole('row',{name:/Беляево/})).toContainText(/950/);
    await dialog.getByRole('button',{name:'Закрыть'}).click();
    await page.getByRole('button',{name:/Скидки.*4/}).click();
    await dialog.getByRole("button",{name:"Скидки за месяц"}).click();
    await expect(dialog.getByText(/1 декабря.*9 декабря.*1 ноября.*9 ноября/)).toBeVisible();
    await expect(dialog.locator('.comparison-company')).toContainText(/1,2 п\. п\./);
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

  test('Moscow day rollover hides old data; Today distinguishes unknown, confirmed zero and monthly discounts',async ({page})=>{
    await page.clock.install({time:new Date("2026-12-13T20:59:40Z")});
    await mockSales(page);
    let responseKind="before";
    await page.route('**/api/portal/sales/overview',route=>{
      const before=responseKind==="before", confirmed=responseKind==="empty";
      const chosen=route.request().postDataJSON().period;
      const day=before?"2026-12-13":"2026-12-14";
      const value=before?1234:confirmed?0:null;
      const discount=before ? .02 : confirmed ? 0 : null;
      const old=chosen==="yesterday";
      const live_today={date:day,closed_revision:responseKind,turnover:value, ...(confirmed?{confirmed_empty:true}:{})};
      const response={date_from:day,date_to:day,turnover:value??0,has_data:value!=null,cutoff_hour:before?23:0,
        live_today,metrics:{checks:before?12:confirmed?0:null,discount_share:discount},
        restaurants:[],comparisons:[],channels:[],
        discount_month:{current:.048,previous:.04,start:"2026-12-01",end:"2026-12-12",
          previous_start:"2026-11-01",previous_end:"2026-11-12",restaurants:[]}};
      if (old) response.date_from=response.date_to="2026-12-13";
      return route.fulfill({json:route.request().postDataJSON().mobile_refresh?{live_today}:response});
    });
    const hero=page.locator("#live-amount"), discount=page.getByRole("button",{name:/^Скидки/});
    await page.goto('/sales/mobile');
    await expect(hero).toHaveText(/1\s*234/);
    await expect(discount).toContainText(/2\s*%/);
    responseKind="unknown";
    await page.clock.fastForward(61000);
    await expect(hero).toHaveText("—");
    await expect(discount).toContainText("—");
    await expect(discount).not.toContainText("4,8");
    await expect(page.getByText("За этот период данных нет.")).toBeVisible();
    responseKind="empty";
    await page.clock.fastForward(61000);
    await expect(hero).toHaveText(/0,00\s*₽/);
    await expect(discount).toContainText(/0\s*%/);
    await expect(page.getByRole("button",{name:/^Чеки/}).locator("strong")).toHaveText("0");
    await discount.click();
    await page.getByRole("button",{name:"Скидки за месяц"}).click();
    await expect(page.locator(".comparison-company")).toContainText(/4,8\s*%/);
    await page.getByRole("button",{name:"Закрыть"}).click();
    await page.getByRole("button",{name:"Вчера",exact:true}).click();
    await expect(discount).toContainText(/4,8\s*%/);
  });

  test('plan bands use exact boundaries and touch does not leave a focus outline',async ({page})=>{
    await mockSales(page);
    const amounts=[['Ниже',9799],['Граница 98',9800],['Почти',9999],['Граница 100',10000],['Сверх',10300],['Нет плана',0]];
    await page.route('**/api/portal/sales/plans',route=>route.fulfill({json:{data:{
      days:1,hall_configured:true,restaurants:amounts.map(([name,actual],i)=>({
        key:String(i),name,actual,plan:i===5 ? null : 10000,actual_days:1,plan_days:i===5 ? 0 : 1
      }))
    }}}));
    await page.goto('/sales/mobile');
    const tab=page.locator('nav').getByRole('button',{name:'План',exact:true});
    await tab.tap();
    await expect(page.locator('html')).toHaveAttribute('data-sales-touch','');
    expect(await tab.evaluate(el=>getComputedStyle(el).webkitTapHighlightColor)).toBe('rgba(0, 0, 0, 0)');
    const card=name=>page.locator('.restaurant-card').filter({has:page.getByRole('button',{name:new RegExp('^'+name+' ')})});
    for(const [name,band] of [['Ниже','red'],['Граница 98','amber'],['Почти','amber'],['Граница 100','green'],['Сверх','green']]){
      await expect(card(name).locator('progress')).toHaveClass('plan-'+band);
      await expect(card(name).locator('.chevron')).toHaveCount(0);
    }
    await expect(card('Почти')).toContainText('99,9');
    await expect(card('Нет плана').locator('progress')).toHaveCount(0);
    await page.locator('.plan-company button').tap();
    const modal=page.getByRole('dialog',{name:'По компании'});
    await expect(modal.getByText('Сравнение: 5 из 6 ресторанов')).toBeVisible();
    const close=modal.getByRole('button',{name:'Закрыть',exact:true});
    expect(await close.evaluate(el=>getComputedStyle(el).outlineStyle)).toBe('none');
    await page.keyboard.press('Tab');
    await expect(page.locator('html')).not.toHaveAttribute('data-sales-touch','');
    await close.focus();
    expect(await close.evaluate(el=>getComputedStyle(el).outlineStyle)).toBe('solid');
    await close.tap();
    await expect(modal).toBeHidden();
  });

  test('direct plan and rating controls, company breakdown, and sort in both directions',async ({page})=>{
    const calls=await mockSales(page);await page.goto('/sales/mobile');
    await page.locator('nav').getByRole('button',{name:'План',exact:true}).click();
    await expect(page.getByRole('button',{name:/^По компании/})).toBeVisible();
    await page.locator('.plan-company button').click();
    const company=page.getByRole('dialog',{name:'По компании'});
    await expect(company).toBeVisible();
    await expect(company.getByText('Сравнение: 2 из 2 ресторанов')).toBeVisible();
    await company.getByRole('button',{name:'Закрыть',exact:true}).click();
    await expect(company).toBeHidden();
    for(const [label,value] of [['Зал','hall'],['Все каналы','all']]) {
      await page.getByRole('button',{name:label,exact:true}).click();
      await expect.poll(()=>calls.at(-1)?.body.channel).toBe(value);
    }
    await page.locator('#report').getByRole('button',{name:/^Беляево/}).click();
    await expect(page.locator('#details').getByRole('heading',{name:'Беляево'})).toBeVisible();
    await expect(page.locator('#details').getByText('Каналы продаж',{exact:true})).toBeVisible();
    await page.goBack();
    await expect(page.locator('#details')).toBeHidden();
    await expect(page.locator('nav').getByRole('button',{name:'План',exact:true})).toHaveAttribute('aria-current','page');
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

  test('Sales dialogs share the restaurant picker surface and animate both directions',async ({page})=>{
    await page.emulateMedia({reducedMotion:'no-preference'});
    await mockSales(page);
    await page.goto('/sales/mobile');
    await page.evaluate(()=>{
      window.dialogMotion=[];
      document.addEventListener('animationstart',event=>{
        if(event.target instanceof HTMLDialogElement && !event.pseudoElement) {
          window.dialogMotion.push([event.target.id,event.animationName,event.target.open]);
        }
      });
    });
    const check=async(trigger,id,name,closeName)=>{
      await trigger.tap();
      const dialog=page.getByRole('dialog',{name,exact:true});
      await expect(dialog).toBeVisible();
      await expect.poll(()=>page.evaluate(id=>window.dialogMotion.some(([target,motion,open])=>target===id && motion==='sales-dialog-in' && open),id)).toBe(true);
      const surface=await dialog.evaluate(el=>{
        const css=getComputedStyle(el), box=el.getBoundingClientRect();
        return [css.backgroundColor,css.borderTopLeftRadius,box.width<window.innerWidth,box.height<window.innerHeight];
      });
      expect(surface).toEqual(['rgb(255, 255, 255)','24px',true,true]);
      if(closeName) await dialog.getByRole('button',{name:closeName,exact:true}).tap();
      else {
        // Reproduce a delayed first render after native WebKit history traversal.
        // Old timeout-based closing could remove the dialog before a frame.
        await page.evaluate(()=>window.addEventListener('popstate',()=>{
          const until=performance.now()+280;
          while(performance.now()<until) {}
        },{once:true}));
        await page.goBack();
      }
      await expect(dialog).toBeHidden();
      await expect.poll(()=>page.evaluate(id=>window.dialogMotion.some(([target,motion,open])=>target===id && motion==='sales-dialog-out' && open),id)).toBe(true);
      await page.evaluate(()=>window.dialogMotion=[]);
    };
    await check(page.locator('#choose-restaurants'),'restaurants','Рестораны','Отмена');
    await check(page.locator('#choose-dates'),'calendar-dialog','Свои даты',null);
    await check(page.locator('#report').getByRole('button',{name:/^Чеки/}),'details','Чеки по ресторанам','Закрыть');
    await check(page.locator('#report').getByRole('button',{name:/^Средний чек/}),'details','Средний чек по ресторанам','Закрыть');
    await check(page.locator('#report').getByRole('button',{name:/^Скидки/}),'details','Скидки по ресторанам','Закрыть');
    await check(page.getByRole('button',{name:'Структура продаж',exact:true}),'channels-dialog','Структура продаж','Закрыть');
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.locator('#choose-dates').tap();
    const calendar=page.getByRole('dialog',{name:'Свои даты',exact:true});
    await expect(calendar).toBeVisible();
    expect(await calendar.evaluate(el=>getComputedStyle(el).animationName)).toBe('none');
    await page.keyboard.press('Escape');
    await expect(calendar).toBeHidden();
    expect(await page.evaluate(()=>window.dialogMotion)).toEqual([]);
  });

  test('Checks grows from the actual card, returns on Back, and never replays for another metric',async ({page})=>{
    const calls=await mockSales(page);
    await page.emulateMedia({reducedMotion:'no-preference'});
    await page.goto('/sales/mobile');
    const card=page.locator('.metrics').getByRole('button',{name:/^Чеки/});
    const dialog=page.locator('#details');
    await card.focus();
    const before=await page.evaluate(()=>window.scrollY);
    // Inspect the actual CSS animation deterministically, without sleeping or
    // assuming CI can sample a particular display frame on a busy machine.
    const pose=await card.evaluate(button=>{
      const source=button.getBoundingClientRect();
      button.click();
      const dlg=document.getElementById('details');
      const animation=dlg.getAnimations().find(a=>a.animationName==='sales-dialog-in');
      animation.pause();
      const sample=ms=>{
        animation.currentTime=ms;
        const b=dlg.getBoundingClientRect();
        const css=getComputedStyle(dlg).clipPath;
        const inset=(css.split(' round')[0].match(/[.0-9]+%/g)||[]).map(x=>parseFloat(x)/100);
        const right=inset[1]??inset[0], left=inset[3]??right;
        return [b.x+b.width*(1+left-right)/2,dlg.querySelector('.table-sort').getBoundingClientRect().height,b.width*(1-left-right)];
      };
      const start=sample(0), mid=sample(120), end=sample(340);
      animation.finish();
      return {duration:animation.effect.getTiming().duration,source:[source.x+source.width/2,source.width],start,mid,end};
    });
    expect(pose.duration).toBe(340);
    for(const frame of [pose.start,pose.mid,pose.end])expect(frame[1]).toBeGreaterThanOrEqual(44);
    expect(Math.abs(pose.start[0]-pose.source[0])).toBeLessThan(3);
    expect(Math.abs(pose.start[2]-pose.source[1])).toBeLessThan(3);
    expect(pose.mid[2]).toBeGreaterThan(pose.start[2]);
    expect(pose.mid[2]).toBeLessThan(pose.end[2]);
    await expect(dialog.getByRole('row',{name:/Беляево/})).toContainText('10');
    await page.goBack();
    await expect(dialog).toBeHidden();
    expect(await page.evaluate(()=>window.scrollY)).toBe(before);
    await page.locator('.metrics').getByRole('button',{name:/^Средний чек/}).tap();
    await expect(dialog).not.toHaveAttribute('data-anchor','active');
    await expect(dialog.getByRole('heading',{level:2})).toHaveText('Средний чек по ресторанам');
    await page.goBack();await expect(dialog).toBeHidden();
    expect(calls).toHaveLength(1);
  });

  test('Checks reverses a partial reveal, tolerates repeated close and respects reduced motion',async ({page})=>{
    const calls=await mockSales(page);
    await page.emulateMedia({reducedMotion:'no-preference'});
    await page.goto('/sales/mobile');
    const card=page.locator('.metrics').getByRole('button',{name:/^Чеки/});
    const dialog=page.locator('#details');
    const partial=await card.evaluate(button=>{
      button.click();
      const dlg=document.getElementById('details');
      const animation=dlg.getAnimations().find(a=>a.animationName==='sales-dialog-in');
      animation.pause();animation.currentTime=70;
      const opacity=Number(getComputedStyle(dlg).opacity);
      // Read the state at traversal, before WebKit delivers its first frame.
      // It can postpone that frame past a short wall-clock timeout.
      window.addEventListener('popstate',()=>{
        window.checksExitStarted=dlg.hasAttribute('data-exiting') && dlg.open;
      },{once:true});
      const close=dlg.querySelector('[data-close]');
      close.click();close.click();
      return opacity;
    });
    expect(partial).toBeGreaterThan(0);
    expect(partial).toBeLessThan(1);
    await expect(dialog).toBeHidden();
    const exit=await dialog.evaluate(d=>[Number(d.style.getPropertyValue('--exit-alpha')),parseFloat(d.style.getPropertyValue('--exit-duration'))]);
    expect(await page.evaluate(()=>window.checksExitStarted)).toBe(true);
    expect(exit[0]).toBeCloseTo(partial,2);
    expect(exit[1]).toBe(Math.round(260*partial));
    await expect(page.locator('nav [aria-current=page]')).toHaveText('Сводка');
    await page.emulateMedia({reducedMotion:'reduce'});
    await card.tap();
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveCSS('animation-name','none');
    await expect(dialog).toHaveCSS('transform','none');
    await expect(dialog).toHaveCSS('opacity','1');
    await expect(dialog).toHaveCSS('clip-path','none');
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    expect(calls).toHaveLength(1);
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
    await page.setViewportSize({width:320,height:680});
    async function expectCompact(title){
      const table=dialog.getByRole('table',{name:title});
      await expect(table).toBeVisible();
      await expect(dialog.locator('.comparison-company')).toHaveCount(1);
      expect(await table.evaluate(node=>node.scrollWidth<=node.clientWidth)).toBe(true);
      expect((await table.getByRole('button',{name:'Разница',exact:true}).boundingBox()).height).toBeGreaterThanOrEqual(44);
      await expect(table.getByRole('button',{name:'Сейчас',exact:true})).toBeVisible();
    }
    for (const [label,title] of [[/^Чеки/,'Чеки по ресторанам'],[/^Средний чек/,'Средний чек по ресторанам'],[/^Скидки/,'Скидки по ресторанам']]) {
      await page.locator('#report').getByRole('button',{name:label}).click();
      await expectCompact(title);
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
      await expectCompact(title+' по ресторанам');
      await page.goBack();await expect(dialog).toBeHidden();
    }
  });

  test('check shares ignore prior-only channels and distinguish missing coverage from a mismatch',async ({page})=>{
    await mockSales(page);
    let response='complete';
    await page.route('**/api/portal/sales/overview',route=>route.fulfill({json:{
      turnover:1000,previous_turnover:900,has_data:true,restaurants:[],metrics:{checks:10},
      channels:[
        {key:'hall',turnover:700,checks:response==='missing'?null:7},
        {key:'delivery',turnover:300,checks:response==='complete'?3:response==='mismatch'?2:null},
        {key:'kiosk',turnover:null,checks:null,previous:20,previous_checks:1},
      ],
    }}));
    await page.goto('/sales/mobile');
    const checks=page.getByRole('button',{name:'По чекам',exact:true});
    await checks.click();
    const mix=page.locator('.sales-mix');
    await expect(mix.locator('.channel-mix')).toHaveCount(1);
    await expect(mix.getByText('Киоск',{exact:true})).toHaveCount(0);
    for(const [kind,hint] of [
      ['partial','Доли скрыты: не по всем каналам есть число чеков.'],
      ['missing','Нет данных о числе чеков по каналам.'],
      ['mismatch','Доли скрыты: чеки по каналам не сходятся с общим итогом.'],
    ]){
      response=kind;
      await page.reload();
      await checks.click();
      await expect(mix.getByText(hint,{exact:true})).toBeVisible();
      await expect(mix.locator('.channel-mix')).toHaveCount(0);
    }
  });

  test('active channels keep a confirmed zero separate from unknown checks',async ({page})=>{
    await mockSales(page);
    await page.route('**/api/portal/sales/overview',route=>route.fulfill({json:{
      turnover:1000,has_data:true,restaurants:[],metrics:{checks:555},
      channels:[
        {key:'hall',turnover:700,checks:0},
        {key:'delivery',turnover:300,checks:null,checks_coverage:{confirmed_checks:7,confirmed_points:1,points_with_rows:2,confirmed_partial_checks:2}},
        {key:'kiosk',turnover:0,checks:0},
      ],
    }}));
    await page.goto('/sales/mobile');
    await page.getByRole('button',{name:'По чекам',exact:true}).click();
    const mix=page.locator('.sales-mix');
    await expect(mix.locator('.mix-total strong')).toHaveText('555 шт.');
    await expect(mix.getByRole('button',{name:/Касса.*0 шт/})).toBeVisible();
    await expect(mix.getByRole('button',{name:/Доставка.*—/})).toBeVisible();
    await expect(mix.getByText('Подтверждено 9 шт. · полностью 1 из 2 точек',{exact:true})).toBeVisible();
    await expect(mix.getByRole('button',{name:/Киоск/})).toHaveCount(0);
    await expect(mix.locator('.channel-mix')).toHaveCount(0);
  });

  test('absent channel at an incomplete point stays unknown with honest lower bound',async ({page})=>{
    await mockSales(page);
    await page.route('**/api/portal/sales/overview',route=>route.fulfill({json:{
      turnover:410,has_data:true,restaurants:[],metrics:{checks:8},
      channels:[
        {key:'hall',turnover:150,checks:null,checks_coverage:{confirmed_checks:0,confirmed_points:1,points_with_rows:2,confirmed_partial_checks:1}},
        {key:'delivery',turnover:160,checks:null},
        {key:'kiosk',turnover:80,checks:null,checks_coverage:{confirmed_checks:2,confirmed_points:1,points_with_rows:1,unassessed_points:1}},
        {key:'other',turnover:20,checks:null,checks_coverage:{confirmed_checks:1,confirmed_points:1,points_with_rows:1,unassessed_points:1}},
      ],
    }}));
    await page.goto('/sales/mobile');
    await page.getByRole('button',{name:'По чекам',exact:true}).click();
    const mix=page.locator('.sales-mix');
    await expect(mix.locator('.mix-total strong')).toHaveText('8 шт.');
    await expect(mix.getByRole('button',{name:/Киоск.*—/})).toBeVisible();
    await expect(mix.getByText('Подтверждено 2 шт. · 1 из 1 точек с записями · ещё 1 точка без полной сверки канала',{exact:true})).toBeVisible();
    await expect(mix.getByRole('button',{name:/Не распределено.*—/})).toBeVisible();
    await expect(mix.getByText('Подтверждено 1 шт. · 1 из 1 точек с записями · ещё 1 точка без полной сверки канала',{exact:true})).toBeVisible();
    await expect(mix.locator('.channel-mix')).toHaveCount(0);
  });

  test('approved summary: paired turnover chart and channel counts stay in the same scope',async ({page},testInfo)=>{
    await page.clock.install({time:new Date("2026-12-10T12:00:00Z")});
    await mockSales(page);
    let aligned=true;
    await page.route('**/api/portal/sales/overview',route=>route.fulfill({json:{
      date_from:'2026-12-10',date_to:'2026-12-10',previous_date_from:'2026-12-03',previous_date_to:'2026-12-03',
      turnover:1000,previous_turnover:900,has_data:true,cutoff_hour:15,
      live_today:{date:'2026-12-10',loaded_at:'15:07',turnover:1100,
        channels:[{type:'Зал',sales:650},{type:'Доставка',sales:450}]},
      metrics:{checks:10},previous_metrics:{checks:9},restaurants:[],
      timeline:[{label:'13:00',actual:400,previous:450},{label:'14:00',actual:aligned?600:599,previous:450}],
      channels:[{key:'hall',turnover:600,previous:550,checks:7,previous_checks:5},
        {key:'delivery',turnover:400,previous:350,checks:aligned?3:null,previous_checks:4}],
      comparisons:[{name:'ЦДМ',current:{delivery:400,delivery_checks:3},previous:{delivery:350,delivery_checks:4}}],
    }}));
    await page.goto('/sales/mobile');
    const chart=page.getByRole('button',{name:'Открыть график товарооборота'});
    await expect(chart.locator('path')).toHaveCount(2);
    await expect(chart).not.toContainText('Неделю назад');
    await expect(chart.locator('.turnover-overview')).toBeVisible();
    const hero=page.getByRole('region',{name:'Товарооборот'});
    expect((await chart.boundingBox()).width).toBeGreaterThan((await hero.boundingBox()).width*.86);
    expect((await chart.boundingBox()).y).toBeGreaterThan((await hero.locator('#live-stamp').boundingBox()).y);
    const weekly=page.getByRole('button',{name:/К прошлой неделе/});
    await expect(weekly).toContainText(/900\s*₽ · до 15:00 МСК/);
    await expect(weekly).toContainText(/\+100\s*₽ · \+11,1/);
    await expect(weekly).not.toContainText(/1\s*000\s*₽|Сейчас|Было/);
    await expect(weekly).toHaveAttribute('aria-haspopup','dialog');
    await weekly.click();
    await expect(page.getByRole('dialog',{name:'Сравнение по ресторанам'}).getByRole('table')).toBeVisible();
    await page.goBack();
    await expect(page.getByRole('dialog',{name:'Сравнение по ресторанам'})).toBeHidden();
    await chart.click();
    const modal=page.getByRole('dialog');
    await expect(modal.getByRole('heading',{name:'Товарооборот',exact:true})).toBeVisible();
    await modal.getByRole('button',{name:'14:00',exact:true}).click();
    await expect(modal.getByRole('heading',{name:'К 14:00 МСК'})).toBeVisible();
    await expect(modal.getByText('400 ₽',{exact:true})).toBeVisible();
    await expect(modal.getByText(/−50\s*₽/)).toBeVisible();
    await page.goBack();await expect(modal).toBeHidden();
    const mix=page.locator('.sales-mix');
    await expect(mix.locator('.channel-mix rect')).toHaveCount(2);
    await expect(mix.locator('.channel .chevron,.channel-row .chevron')).toHaveCount(0);
    await mix.getByRole('button',{name:'По чекам',exact:true}).click();
    await expect(mix.locator('.mix-total')).toContainText('Итого');
    await expect(mix.locator('.mix-column-labels > span')).toHaveText(['Канал','Чеки','Доля']);
    await expect(mix.locator('.mix-total .channel-share')).toContainText(/100\s*%/);
    await expect(mix.locator('.mix-total')).toContainText('до 15:00 МСК');
    await expect(mix.locator('.mix-total strong')).toHaveText('10 шт.');
    await expect(mix.locator('#channel-amounts + .mix-total')).toHaveCount(1);
    await expect(mix.getByRole('button',{name:/Доставка.*3 шт.*30/})).toBeVisible();
    await page.screenshot({path:testInfo.outputPath('w-sales-pwa-approved-overview.png')});
    await mix.getByRole('button',{name:/Доставка/}).click();
    await expect(modal.locator('.channel-headline')).toContainText(/\+50\s*₽/);
    await expect(modal.locator('.channel-headline')).toContainText('−1 шт.');
    await expect(modal.getByRole('row',{name:/ЦДМ/})).toContainText('3 шт.');
    await modal.getByRole('button',{name:'По ТО',exact:true}).click();
    await expect(modal.getByRole('row',{name:/ЦДМ/})).toContainText('400 ₽');
    await page.goBack();await expect(modal).toBeHidden();
    aligned=false;await page.reload();
    await expect(chart).toHaveCount(0);
    await mix.getByRole('button',{name:'По чекам',exact:true}).click();
    await expect(mix.locator('.channel-mix')).toHaveCount(0);
    await expect(mix.getByText(/Доли скрыты/)).toBeVisible();
    await expect(mix.getByRole('button',{name:/Доставка.*—/})).toBeVisible();
  });

  test('today early graph shows verified dots only or an honest empty state',async ({page})=>{
    await page.clock.install({time:new Date("2026-12-22T08:38:00Z")});
    await mockSales(page);
    let incomplete=false;
    await page.route('**/api/portal/sales/overview',route=>route.fulfill({json:{
      date_from:'2026-12-22',date_to:'2026-12-22',previous_date_from:'2026-12-15',previous_date_to:'2026-12-15',
      turnover:18741,previous_turnover:7770,has_data:true,cutoff_hour:11,
      live_today:{date:'2026-12-22',loaded_at:'11:36',turnover:35374,channels:[]},
      metrics:{checks:17},previous_metrics:{checks:12},restaurants:[],channels:[],
      timeline:incomplete?[{label:'09:00',actual:null,previous:3000},{label:'10:00',actual:18741,previous:4770}]:
        [{label:'00:00',actual:0,previous:0},{label:'08:00',actual:null,previous:0},{label:'10:00',actual:18741,previous:7770}],
    }}));
    await page.goto('/sales/mobile');
    const chart=page.getByRole('button',{name:'Открыть график товарооборота'});
    const hero=page.getByRole('region',{name:'Товарооборот'});
    await expect(hero.locator('#live-amount')).toContainText(/35\s*374\s*₽/);
    await expect(page.getByRole('button',{name:/К прошлой неделе/})).toContainText(/\+10\s*971\s*₽/);
    await expect(chart.locator('circle')).toHaveCount(2);
    await expect(chart.locator('svg text')).toHaveText(['09:00','12:00','15:00','18:00','21:00','24:00']);
    const dotX=Number(await chart.locator('.turnover-dot-actual').getAttribute('cx'));
    const firstX=Number(await chart.locator('svg text').first().getAttribute('x'));
    const lastX=Number(await chart.locator('svg text').last().getAttribute('x'));
    expect((dotX-firstX)/(lastX-firstX)).toBeCloseTo(2/15,5);
    await expect(hero).toContainText('Сравнение до 11:00 МСК · одна часовая точка');
    await chart.click();
    await expect(page.getByRole('dialog').getByRole('heading',{name:'К 11:00 МСК'})).toBeVisible();
    await expect(page.getByRole('dialog').getByRole('group',{name:'Выбрать час'}).getByRole('button')).toHaveText(['11:00']);
    await expect(page.getByRole('dialog').getByText(/18\s*741\s*₽/)).toBeVisible();
    await page.goBack();
    incomplete=true;await page.reload();await expect(chart).toHaveCount(0);
    await expect(hero).toContainText('Почасовой график пока недоступен: не хватает сопоставимых данных.');
    await expect(hero.locator('#live-amount')).toContainText(/35\s*374\s*₽/);
  });

  test('summary keeps the fifth channel and does not normalize incomplete turnover',async ({page})=>{
    await page.setViewportSize({width:320,height:680});
    await mockSales(page);
    let aligned=true;
    await page.route('**/api/portal/sales/overview',route=>route.fulfill({json:{
      turnover:1000,previous_turnover:1100,has_data:true,cutoff_hour:15,restaurants:[],
      live_today:{date:'2026-12-10',turnover:1000,loaded_at:'15:07',channels:[
        {type:'Зал',sales:400},{type:'Доставка',sales:260},{type:'Приложение',sales:180},
        {type:'Киоск',sales:140},{type:'Не распределено',sales:aligned?20:19},
      ]},comparisons:[],metrics:{checks:15},
    }}));
    await page.goto('/sales/mobile');
    const mix=page.locator('.sales-mix'), bar=mix.locator('.channel-mix');
    await expect(bar.locator('rect')).toHaveCount(5);
    await expect(mix.locator('.mix-column-labels > span')).toHaveText(['Канал','Сумма','Доля']);
    await expect(mix.locator('.mix-total .channel-share')).toContainText(/100\s*%/);
    const expected=['rgb(229, 68, 97)','rgb(35, 124, 250)','rgb(22, 154, 115)','rgb(154, 87, 220)','rgb(96, 116, 155)'];
    expect(await bar.locator('rect').evaluateAll(nodes=>nodes.map(node=>getComputedStyle(node).fill))).toEqual(expected);
    const rest=mix.getByRole('button',{name:/Не распределено/});
    await expect(rest).toContainText(/20\s*₽/);
    await expect(rest.locator('.channel-share')).toContainText(/2\s*%/);
    expect(await page.locator('body').evaluate(el=>el.scrollWidth)).toBeLessThanOrEqual(320);
    const weekly=page.getByRole('button',{name:/К прошлой неделе/});
    await expect(weekly.locator('.weekly-change.negative')).toContainText(/−100\s*₽ · −9,1/);
    aligned=false;
    await page.reload();
    await expect(mix.getByRole('button',{name:/Не распределено/})).toContainText(/19\s*₽/);
    await expect(bar).toHaveCount(0);
    await expect(rest.locator('.channel-share')).toHaveText('');
    await expect(mix.locator('.mix-total .channel-share')).toHaveText('');
    await expect(mix.locator('.mix-total')).toContainText(/1\s*000\s*₽/);
  });

  test('historical month and year preserve exact dates and distinguish unavailable data from zero',async ({page})=>{
    await page.clock.setFixedTime(new Date('2026-01-15T12:15:00Z'));
    await mockSales(page);
    const periods=[];
    await page.route('**/api/portal/sales/overview',route=>{
      const body=route.request().postDataJSON();
      if(body.period!=='custom') return route.fallback();
      periods.push([body.date_from,body.date_to]);
      const year=body.date_from==='2025-01-01';
      const requested=year?365:31;
      return route.fulfill({json:{
        date_from:body.date_from,date_to:body.date_to,
        has_data:!year,turnover:year?null:950,previous_turnover:null,cutoff_hour:null,
        history_coverage:{requested_days:requested, selected_points:1,
          points_with_data:year?0:1, stored_point_days:year?0:1, requested_point_days:requested},
        restaurants:[{key:'one',name:'Беляево',turnover:year?null:950}],
        metrics:{},previous_metrics:{},comparisons:[],channels:[],timeline:[],
      }});
    });
    await page.goto('/sales/mobile');
    const calendar=page.locator('#calendar-dialog');
    await page.locator('#choose-dates').click();
    await calendar.locator('#prev-month').click();
    await calendar.locator('#days button').first().click();
    await calendar.locator('#days button').last().click();
    await calendar.locator('#apply-dates').click();
    await expect.poll(()=>periods.at(-1)).toEqual(['2025-12-01','2025-12-31']);
    await expect(page.locator('#live-amount')).toContainText('950');
    await expect(page.locator('.hero')).toContainText('Сохранено в WOKKER: 1 из 31');

    await page.locator('#choose-dates').click();
    await calendar.locator('#days button').last().click();
    for(let i=0;i<11;i++) await calendar.locator('#prev-month').click();
    await calendar.locator('#days button').first().click();
    await calendar.locator('#apply-dates').click();
    await expect.poll(()=>periods.at(-1)).toEqual(['2025-01-01','2025-12-31']);
    await expect(page.locator('#live-amount')).toHaveText('—');
    await expect(page.locator('.hero')).toContainText('Сохранено в WOKKER: 0 из 365');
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
