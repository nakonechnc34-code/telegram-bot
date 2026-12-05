const { test, expect } = require('@playwright/test');
const path = require('node:path');
const fs = require('node:fs/promises');

// Render the actual application with deterministic, explicitly synthetic API fixtures.
// No production credentials, data or writes are used.
const restaurants=[
  {key:'a',name:'Ресторан Альфа',territory_manager_id:'10',territory_manager_name:'Территория 1'},
  {key:'b',name:'Ресторан Бета',territory_manager_id:'20',territory_manager_name:'Территория 2'},
  {key:'c',name:'Ресторан Гамма',territory_manager_id:'10',territory_manager_name:'Территория 1'}
];
const metrics=(sales,hall,delivery,checks,discounts)=>({sales,hall,delivery,other:sales-hall-delivery,checks,hall_checks:Math.round(checks*hall/sales),delivery_checks:checks-Math.round(checks*hall/sales),avg_check:sales/checks,discounts,discount_share:100*discounts/(sales+discounts)});
const rows=[
  {...restaurants[0],current:metrics(124000,81000,43000,310,7200),previous:metrics(110000,75000,35000,290,6200)},
  {...restaurants[1],current:metrics(84000,52000,32000,210,4800),previous:metrics(100000,65000,35000,250,4500)},
  {...restaurants[2],current:metrics(92000,57000,35000,230,5300),previous:metrics(86000,56000,30000,220,5000)}
];
const currentTotals=[36000,42000,51000,64000,57000,50000], previousTotals=[32000,44000,49000,62000,57000,52000];
const allocate=(totals,sum)=>{const total=totals.reduce((a,b)=>a+b,0);let used=0;return totals.map((v,i)=>{const n=i===totals.length-1?sum-used:Math.round(sum*v/total);used+=n;return n;});};
const hall=allocate(currentTotals,190000),previousHall=allocate(previousTotals,196000),checks=allocate(currentTotals,750),priorChecks=allocate(previousTotals,760),discounts=allocate(currentTotals,17300),priorDiscounts=allocate(previousTotals,15700);
const points=Array.from({length:24},(_,i)=>{
  const present=i>=10&&i<16,k=i-10,amount=currentTotals[k]||0,previous=previousTotals[k]||0;
  return {label:String(i).padStart(2,'0')+':00',has_data:present,previous_has_data:present,total:amount,hall:hall[k]||0,delivery:amount-(hall[k]||0),checks:present?checks[k]:null,discounts:present?discounts[k]:null,previous:{total:previous,hall:previousHall[k]||0,delivery:previous-(previousHall[k]||0),checks:present?priorChecks[k]:null,discounts:present?priorDiscounts[k]:null}};
});
const dashboard={overview:{channel:'all',total_sales:300000,checks:750,avg_check:400,discounts:17300,has_data:true,cutoff_hour:16,previous_metrics:{total_sales:296000,checks:760,avg_check:296000/760,discounts:15700,hall_sales:196000,delivery_sales:100000,date_from:'2026-11-21',date_to:'2026-11-21'}},by_order_type:[{type:'Зал',sales:190000},{type:'Доставка',sales:110000}],executive_restaurants:rows,turnover_chart:{granularity:'hour',cutoff_hour:16,previous_has_data:true,comparison_label:'Тот же день прошлой недели',points},imports:[{id:1,filename:'Тестовый отчёт iiko.xlsx',restaurant_key:'a',rows_count:120,upload_date:'2026-11-28',status:'completed',can_delete:true}]};

for(const viewport of [{name:'desktop',width:1440,height:1000},{name:'tablet-landscape',width:1024,height:768},{name:'tablet-portrait',width:768,height:1024},{name:'mobile',width:390,height:844}]){
  test('Sales visual audit '+viewport.name,async ({page},testInfo)=>{
    test.setTimeout(90000);
    await page.setViewportSize({width:viewport.width,height:viewport.height});
    // Capture settled visual states rather than a partially transparent entrance frame.
    await page.emulateMedia({reducedMotion:'reduce'});
    // Freeze only Date; animations and network waits continue normally.
    await page.clock.setFixedTime(new Date('2026-11-28T13:10:00Z'));
    const errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','synthetic-test-only'));
    let noApp=false;
    await page.route('**/api/sales/**',route=>{
      const endpoint=new URL(route.request().url()).pathname;
      if(endpoint==='/api/sales/me')return route.fulfill({json:{full_name:'Тестовый администратор',layout_scope:'999999',can_check_iiko:true}});
      let data=[];
      if(endpoint==='/api/sales/restaurants')data=restaurants;
      if(endpoint==='/api/sales/dashboard'){
        const request=route.request().postDataJSON();
        const live={date:'2026-11-28',turnover:317450,loaded_at:'16:07'};
        if(request.live_turnover==='only')data={live_today:live};
        else {
          const orderTypes=[
            {type:'Зал',sales:190000,checks:460},{type:'Доставка',sales:70000,checks:170},
            {type:'Приложение',sales:noApp?0:15000,checks:noApp?0:40},{type:'Киоск',sales:noApp?40000:25000,checks:noApp?120:80}
          ];
          data={...dashboard,by_order_type:orderTypes,executive_restaurants:rows.map(r=>({...r,current:{...r.current,app:0,app_checks:0,kiosk:3000,hall:r.current.hall-3000}}))};
          if(request.live_turnover==='include')data.overview={...dashboard.overview,live_today:live};
        }
      }
      if(endpoint==='/api/sales/plans')data={days:1,can_edit:true,restaurants:rows.map((r,i)=>({key:r.key,name:r.name,plan:[120000,100000,95000][i],plan_days:1,actual:r.current.sales,actual_days:1}))};
      if(endpoint==='/api/sales/hourly-comparison')data=rows.map(r=>({...r,current:{total:r.current.sales,hall:r.current.hall,delivery:r.current.delivery},previous:{total:r.previous.sales,hall:r.previous.hall,delivery:r.previous.delivery}}));
      if(endpoint==='/api/sales/restaurant-turnover')data=rows.map(r=>({...r,turnover:{total:r.current.sales,hall:r.current.hall,delivery:r.current.delivery}}));
      if(endpoint==='/api/sales/order-type-report')data=rows.map(r=>{const period=route.request().postDataJSON();const m=period.date_from==='2026-11-28'?r.current:r.previous;return {...r,metrics:{total:{sales:m.sales,checks:m.checks},hall:{sales:m.hall,checks:m.hall_checks},delivery:{sales:m.delivery,checks:m.delivery_checks}}};});
      if(endpoint==='/api/sales/hourly-average')return route.fulfill({json:{success:true,restaurants,restaurant_key:'a',days:Array.from({length:7},()=>({dates:['2026-11-07','2026-11-14','2026-11-21'],available:['2026-11-21'],hours:Array.from({length:24},(_,i)=>i>=10&&i<16?10000+i*500:0)}))}});
      if(endpoint==='/api/sales/order-type-settings')data={mapping:{'Наличные':'Зал','Карта':'Зал','Агрегатор':'Доставка'},methods:['Наличные','Карта','Агрегатор'],can_edit:true,turnover:{has_data:true,methods:{'Наличные':40000,'Карта':150000,'Агрегатор':110000}}};
      return route.fulfill({json:{success:true,data}});
    });
    await page.goto('/sales.html');
    await expect(page.locator('#sales-turnover-chart')).toBeVisible();
    const out=path.join(__dirname,'visual-results',viewport.name);
    await fs.mkdir(out,{recursive:true});
    const sections=[['overview','#sales-turnover-chart'],['restaurants','#exec-analytics-result table'],['channels','#exec-analytics-result table'],['plans','#exec-plan-table'],['factors','#exec-analytics-result table'],['deviations','#exec-analytics-result table'],['discounts','#exec-analytics-result table'],['reports','.sales-report-catalog'],['settings','#sales-settings-payments > summary']];
    for(const [section,ready] of sections){
      if(section!=='overview'){
        if(await page.locator('#menu-toggle').isVisible())await page.locator('#menu-toggle').click();
        const moved={factors:'Факторы роста',channels:'Каналы продаж',deviations:'Отклонения',discounts:'Факторы роста'};
        await page.locator('#sales-sidebar [data-view="'+(moved[section]?'reports':section)+'"]').click();
        if(moved[section])await page.locator('.sales-report-hub .sales-report-catalog-row').filter({hasText:moved[section]}).click();
        if(section==='discounts')await page.locator('#v47-discount-detail').click();
        await expect(page.locator(ready)).toBeVisible();
      }
      await page.evaluate(()=>document.fonts.ready);
      await page.evaluate(()=>window.scrollTo(0,0));
      const screenshot=path.join(out,section+'.png');
      await page.screenshot({path:screenshot,fullPage:true,animations:'disabled'});
      await testInfo.attach(section,{path:screenshot,contentType:'image/png'});
      const overflow=await page.evaluate(()=>({viewport:document.documentElement.clientWidth,document:document.documentElement.scrollWidth}));
      expect.soft(overflow.document,section+' page horizontal overflow').toBeLessThanOrEqual(overflow.viewport+2);
      if(section==='settings'){
        await expect(page.locator('#btn-export')).toBeHidden();
        await expect(page.locator('#sales-settings-payments')).toHaveJSProperty('open',false);
        await page.locator(ready).click();
        await expect(page.locator('#executive-method-search')).toBeVisible();
        const expanded=path.join(out,'settings-payments.png');
        await page.screenshot({path:expanded,fullPage:true,animations:'disabled'});
        await testInfo.attach('settings-payments',{path:expanded,contentType:'image/png'});
      }else{
        await expect(page.locator('#btn-export')).toBeVisible();
        await expect(page.getByRole('button',{name:'Экспорт CSV',exact:true})).toHaveCount(1);
      }
      if(viewport.width<=600&&section==='settings'){
        const controls=page.locator('.order-type-select');
        expect(await controls.count()).toBeGreaterThan(0);
        for(const control of await controls.all()){
          await expect(control).toBeVisible();
          const rect=await control.boundingBox();
          expect(rect.x).toBeGreaterThanOrEqual(0);
          expect(rect.x+rect.width).toBeLessThanOrEqual(viewport.width);
          expect(rect.height).toBeGreaterThanOrEqual(44);
        }
        const table=page.locator('#sales-page-content .table');
        const size=await table.evaluate(el=>({width:el.clientWidth,scroll:el.scrollWidth}));
        expect(size.scroll).toBeLessThanOrEqual(size.width+2);
      }
      if(section==='overview'){
        if(viewport.name==='desktop'||viewport.name==='mobile'){
          const coords=await page.locator('.sales-compact-kpis, .sales-leading-chart').evaluateAll(nodes=>nodes.map(el=>({
            y:el.getBoundingClientRect().top+window.scrollY, height:el.getBoundingClientRect().height
          })));
          console.log('COMPACT_MEASURE '+viewport.name+' '+JSON.stringify(coords));
        }
        await expect(page.locator('.sales-chart-filter-layout > [data-widget]')).toHaveCount(4);
        const live=page.locator('#v47-live-turnover');
        await expect(live).toContainText(/317\s*450/);
        await expect(live).toContainText('Обновлено в 16:07 МСК');
        const kpis=page.locator('.sales-compact-kpis');
        let saleChannels=kpis.getByRole('region',{name:'Продажи по каналам'});
        await expect(saleChannels.locator('article')).toHaveCount(4);
        for(const label of ['Касса','Доставка','Приложение','Киоск'])await expect(saleChannels).toContainText(label);
        await expect(kpis.getByRole('region',{name:'Чеки и скидки'}).locator('article')).toHaveCount(3);
        if(viewport.name==='desktop'){
          await saleChannels.screenshot({path:path.join(out,'channels-all-active.png'),animations:'disabled'});
        }
        const turnover=kpis.locator('[data-executive-card="sales"]');
        await expect(turnover).toContainText(/317\s*450/);
        await expect(turnover).toContainText(/296\s*000/);
        await expect(turnover.getByText('Разница до 16:00 МСК')).toBeVisible();
        await expect(turnover).toContainText(/\+4\s*000/);
        await expect(page.locator('#v47-ranking-body')).toContainText('Ресторан Альфа');
        await expect(turnover.getByRole('button',{name:'Товарооборот по ресторанам'})).toBeVisible();
        await expect(page.locator('[data-v47-mode="cumulative"]')).toHaveAttribute('aria-pressed','true');
        await expect(page.locator('#executive-chart-reading')).toContainText(/296\s?000/);
        await expect(page.locator('#restaurant-select')).toBeVisible();
        await expect(page.locator('.v47-page-actions #executive-customize')).toBeVisible();
        await expect(page.locator('.v47-page-actions #executive-profile-select')).toBeVisible();
        expect(await page.locator('.v47-page-actions').evaluate(el=>Array.from(el.querySelectorAll('select,button')).map(node=>node.id))).toEqual(['executive-profile-select','executive-customize','btn-export']);
        await expect(page.locator('.executive-layout-toolbar')).toBeHidden();
        await expect(page.locator('#v47-multi-select')).not.toHaveAttribute('open','');
        if(viewport.name==='desktop'){
          const graph=page.locator('#sales-turnover-chart');
          const rect=await graph.boundingBox();
          await page.mouse.move(rect.x+rect.width*.65,rect.y+rect.height*.44);
          await expect(page.locator('#executive-chart-tooltip')).toBeVisible();
          await expect(page.locator('#executive-chart-tooltip')).toContainText('Этот период');
          await expect(page.locator('#executive-chart-tooltip')).toContainText('Период сравнения');
          await expect(page.locator('#executive-chart-tooltip')).toContainText('Разница');
          await expect(page.locator('.v47-chart-guide')).toBeVisible();
          await page.screenshot({path:path.join(out,'overview-interaction.png'),fullPage:true,animations:'disabled'});
          await graph.focus();
          await graph.press('Escape');
          await expect(page.locator('.v47-chart-guide')).toBeHidden();
          await graph.press('End');
          await expect(page.locator('.v47-chart-guide')).toBeVisible();
          await expect(page.locator('#executive-chart-tooltip')).toContainText('15:00');
          await graph.press('Escape');
          const ranking=page.locator('.v47-ranking');
          const restaurants=ranking.locator('tbody tr');
          await expect(restaurants).toHaveCount(3);
          await expect(restaurants.first()).toContainText('Ресторан Альфа');
          await expect(restaurants.last()).toContainText('Ресторан Бета');
          await ranking.screenshot({path:path.join(out,'ranking-all.png'),animations:'disabled'});
          const loss=ranking.getByRole('button',{name:'Снижение ТО'});
          await loss.click();
          await expect(loss).toHaveAttribute('aria-pressed','true');
          await expect(restaurants).toHaveCount(1);
          await expect(restaurants.first()).toContainText('Ресторан Бета');
          await expect(ranking.locator('tfoot')).toBeHidden();
          await ranking.screenshot({path:path.join(out,'ranking-loss.png'),animations:'disabled'});
          await ranking.getByRole('button',{name:/Ресторан Бета/}).click();
          const detail=page.getByRole('dialog',{name:'Ресторан Бета'});
          await expect(detail).toBeVisible();
          await expect(detail.getByRole('region',{name:'Сводка товарооборота'})).toContainText(/84\s*000/);
          await expect(detail).toContainText(/-16\s*000/);
          await expect(detail.getByRole('rowheader',{name:'Средний чек'})).toBeVisible();
          await expect(detail.getByRole('rowheader',{name:'Касса'})).toBeVisible();
          await expect(detail.getByRole('rowheader',{name:'Киоск'})).toBeVisible();
          await expect(detail.getByRole('rowheader',{name:'Приложение'})).toHaveCount(0);
          await detail.screenshot({path:path.join(out,'restaurant-drawer.png'),animations:'disabled'});
          const rowButton=ranking.getByRole('button',{name:/Ресторан Бета/});
          await detail.getByRole('button',{name:'Закрыть'}).click();
          await expect(rowButton).toBeFocused();
          await rowButton.click();
          const scoped=page.waitForRequest(req=>req.url().includes('/api/sales/dashboard')&&req.postDataJSON()?.restaurant_key==='b');
          await detail.getByRole('button',{name:'Показать только этот ресторан'}).click();
          await scoped;
          await expect(page.locator('#restaurant-select')).toHaveText(/Ресторан Бета/);
          noApp=true;
          await page.reload();
          saleChannels=page.getByRole('region',{name:'Продажи по каналам'});
          await expect(saleChannels.locator('article')).toHaveCount(3);
          await expect(saleChannels).not.toContainText('Приложение');
          await expect(page.locator('.v47-structure')).not.toContainText('Приложение');
          await expect(page.locator('[data-executive-card="sales"]')).toContainText(/317\s*450/);
          await saleChannels.screenshot({path:path.join(out,'channels-zero-hidden.png'),animations:'disabled'});

        }
        if(viewport.name==='mobile'){
          const graph=await page.locator('.sales-leading-chart').boundingBox();
          const ranking=await page.locator('.v47-ranking').boundingBox();
          expect(graph.y).toBeLessThan(ranking.y);
          await page.locator('.v47-ranking').getByRole('button',{name:/Ресторан Бета/}).click();
          const detail=page.getByRole('dialog',{name:'Ресторан Бета'});
          await expect(detail).toBeVisible();
          expect(await detail.evaluate(el=>el.scrollWidth)).toBeLessThanOrEqual(viewport.width+2);
          await expect(detail.getByRole('button',{name:'Показать только этот ресторан'})).toBeVisible();
          await detail.screenshot({path:path.join(out,'restaurant-drawer.png'),animations:'disabled'});
          await detail.getByRole('button',{name:'Закрыть'}).click();
        }
      }

    }
    if(await page.locator('#menu-toggle').isVisible())await page.locator('#menu-toggle').click();
    await page.locator('#sales-sidebar [data-view="reports"]').click();
    const reports=[
      ['hourly-comparison','#hourly-result .hourly-company-top','#sales-report-back'],
      ['restaurant-turnover','#turnover-result table','#turnover-back'],
      ['order-type','#order-type-result table','#order-type-back'],
      ['growth','#growth-result table','#growth-back'],
      ['hourly-average','#avg-result table','#avg-back']
    ];
    for(const [index,[name,ready,back]] of reports.entries()){
      await page.locator('.sales-report-catalog-row[data-report-index="'+index+'"]').click();
      await expect(page.locator(ready)).toBeVisible();
      const title=await page.locator('#v47-page-title').textContent();
      await expect(page.getByRole('heading',{name:title,exact:true})).toHaveCount(1);
      await page.evaluate(()=>window.scrollTo(0,0));
      await expect(page.locator('#sales-page-content > .panel')).toHaveCSS('opacity','1');
      const screenshot=path.join(out,'report-'+name+'.png');
      await page.screenshot({path:screenshot,fullPage:true,animations:'disabled'});
      await testInfo.attach('report-'+name,{path:screenshot,contentType:'image/png'});
      const overflow=await page.evaluate(()=>({viewport:document.documentElement.clientWidth,document:document.documentElement.scrollWidth}));
      expect.soft(overflow.document,name+' page horizontal overflow').toBeLessThanOrEqual(overflow.viewport+2);
      await page.locator(back).click();
      await expect(page.locator('.sales-report-catalog-row')).toHaveCount(8);
    }
    expect(errors).toEqual([]);
  });
}
