const {openAttendanceNavigation}=require('./attendance-navigation');
const {test,expect}=require('@playwright/test');
for(const width of [1440,390]){
  test('approved accruals summary sorting and stale period '+width,async({page})=>{
    await page.setViewportSize({width,height:900});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    let denied=false;
    const report=[
      {full_name:'Альфа',restaurant_name:'Ресторан А',total_hours:8.25,rate:400,total_salary:3300.01},
      {full_name:'Бета',restaurant_name:'Ресторан Б',total_hours:10,rate:400,total_salary:4000.02}
    ];
    await page.route('**/api/timesheet/**',async route=>{
      const key=new URL(route.request().url()).pathname.split('/').pop();
      if(key==='accruals'&&denied)return route.fulfill({status:403,json:{error:'Forbidden'}});
      const data={restaurants:{restaurants:[]},matrix:{employees:[]},accounts:{accounts:[]},overview:{restaurants:[]},accruals:{report}};
      await route.fulfill({json:data[key]||{}});
    });
    await page.goto('/timesheet.html');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="2"]').click();
    await page.locator('#period-accrual-mode').click();
    await expect(page.locator('#accruals-hours')).toHaveText('18:15');
    await expect(page.locator('#accruals-amount')).toHaveText(/7\s300,03 ₽/);
    await page.locator('#accruals-sort').selectOption('amount');
    await expect(page.locator('#accruals-rows tr').first()).toContainText('Бета');
    await page.locator('#accruals-restaurant').selectOption('Ресторан А');
    await expect(page.locator('#accruals-amount')).toHaveText(/3\s300,01 ₽/);
    await page.locator('#accruals-search').fill('Никого');
    await expect(page.locator('#accruals-amount')).toHaveText('0,00 ₽');
    await expect(page.locator('#accruals-rows')).toContainText('Начисления не найдены');
    await page.locator('#accruals-from').fill('2026-10-01');
    await expect(page.locator('#accruals-summary')).toBeHidden();
    await expect(page.locator('#accruals-rows tr')).toHaveCount(0);
    denied=true;
    await page.locator('#accruals-form button[type=submit]').click();
    await expect(page.locator('#accruals-status')).not.toHaveText('Загрузка…');
    await expect(page.locator('#accruals-summary')).toBeHidden();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

for(const width of [1440,390]){
  test('monthly financial accruals filters and export '+width,async({page})=>{
    await page.setViewportSize({width,height:900});
    await page.clock.setFixedTime(new Date('2026-11-29T09:00:00+03:00'));
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const restaurants=[{key:'a',name:'А',territory_key:'10'},{key:'b',name:'Б',territory_key:'20'}];
    const accounts=restaurants.map((r,i)=>({user_id:i+1,full_name:i?'Бета':'Альфа',restaurant_key:r.key,restaurant_name:r.name,territory_key:r.territory_key,month_start:'2026-11-01',worked_minutes:480,rate:'400',total_salary:'3200.00',extra:'100.01',paid:'1000.00',reserved:'0.00',debt:'2300.01',available:'2300.01'}));
    const exports=[];
    const historyQueries=[];
    let historyMode='normal';
    await page.route('**/api/timesheet/**',async route=>{
      const url=new URL(route.request().url()),key=url.pathname.split('/').pop();
      if(key==='account-history'){
        historyQueries.push(Object.fromEntries(url.searchParams));
        if(historyMode==='denied')return route.fulfill({status:403,json:{error:'Forbidden'}});
        if(historyMode==='empty')return route.fulfill({json:{entries:[]}});
        return route.fulfill({json:{entries:[
          {kind:'register',id:27,state:'confirmed',company:'Компания Б',actual_date:'2026-11-25',amount:'800.00',whole_hours:2},
          {kind:'legacy',id:9,state:'confirmed',actual_date:'2026-11-10',amount:'200.00',whole_hours:null}
        ]}});
      }
      if(key==='accounts'&&url.searchParams.has('month')){
        if(url.searchParams.get('format')==='xlsx'){exports.push(Object.fromEntries(url.searchParams));return route.fulfill({body:'xlsx'});}
        const rows=accounts.filter(r=>r.month_start===url.searchParams.get('month')&&(!url.searchParams.get('territory')||r.territory_key===url.searchParams.get('territory')));
        return route.fulfill({json:{accounts:rows}});
      }
      await route.fulfill({json:({restaurants:{restaurants},matrix:{employees:[]},accounts:{accounts},overview:{restaurants:[]}})[key]||{}});
    });
    await page.goto('/timesheet.html');
    await expect(page.locator('#home-restaurants')).toHaveText('2');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="2"]').click();
    await expect(page.locator('#monthly-accrual-rows tr')).toHaveCount(2);
    await expect(page.locator('#monthly-accrual-month-label')).toHaveText(/ноябрь 2026/);
    if(width===390){
      await expect(page.locator('#monthly-accrual-month-field')).toHaveCSS('grid-column-start','1');
      await expect(page.locator('#monthly-accrual-month-field')).toHaveCSS('grid-column-end','-1');
    }
    await expect(page.locator('#monthly-accrual-table')).toBeVisible();
    const table=page.locator('#monthly-accrual-table');
    await expect(table).toHaveAttribute('tabindex','0');
    await expect(table).toHaveAttribute('aria-label','Начисления сотрудников');
    await expect(page.locator('#monthly-accrual-rows tr').first().locator('td').first()).toHaveCSS('position','sticky');
    if(width===390){
      await table.focus();
      await expect(table).toBeFocused();
      const bounds=await table.evaluate(el=>{el.scrollLeft=el.scrollWidth;const row=el.querySelector('tbody tr');return {scroll:el.scrollLeft,left:el.getBoundingClientRect().left,cell:row.cells[0].getBoundingClientRect().left};});
      expect(bounds.scroll).toBeGreaterThan(0);
      expect(Math.abs(bounds.cell-bounds.left)).toBeLessThanOrEqual(2);
      await table.evaluate(el=>el.scrollLeft=0);
    }
    await expect(page.locator('#monthly-accrual-empty')).toBeHidden();
    await expect(page.locator('#monthly-accrual-rows tr').first().locator('td').nth(2)).toHaveText('11.2026');
    await expect(page.locator('#monthly-accrual-rows .badge.info')).toHaveCount(2);
    await expect(page.locator('#monthly-accrual-rows tr').first().locator('td').nth(1)).toContainText('Территория ТУ №10');
    await expect(page.locator('#monthly-accrual-rows tr').first().locator('td').nth(7)).toHaveCSS('white-space','nowrap');
    await expect(page.locator('#monthly-total')).toHaveText(/6\s600,02 ₽/);
    // Preserve the full financial totals without wrapping at desktop sizes.
    const totals=page.locator('#monthly-accrual-summary strong');
    await expect(totals).toHaveCount(3);
    if(width===1440){
      for(const total of await totals.all()){
        await expect(total).toHaveCSS('white-space','nowrap');
        await expect(total).toHaveCSS('overflow-x','auto');
        expect(await total.evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true);
      }
    }
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.locator('#monthly-accrual-territory').selectOption('20');
    await expect(page.locator('#monthly-accrual-rows tr')).toHaveCount(1);
    await expect(page.locator('#monthly-total')).toHaveText(/3\s300,01 ₽/);
    await expect(page.locator('#monthly-accrual-rows tr').first().locator('td').nth(3)).toHaveText('8 ч');
    await page.locator('#monthly-accrual-rows button').click();
    await expect(page.locator('#monthly-accrual-detail')).toBeVisible();
    await expect(page.locator('#monthly-accrual-metrics')).toContainText('Зарезервировано');
    await expect(page.locator('#monthly-accrual-metrics > div').filter({has:page.locator('dt',{hasText:'Часы HR'})}).locator('dd')).toHaveText('8 ч');
    await expect(page.locator('#monthly-accrual-metrics')).toContainText('Ставка за час');
    await expect(page.locator('#monthly-accrual-title')).toHaveText('Бета');
    await expect(page.locator('#monthly-accrual-context')).toContainText('ID 2 · Б · 11.2026');
    const columns=await page.locator('#monthly-accrual-metrics').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length);
    expect(columns).toBe(width===1440?3:2);
    expect(await page.locator('#monthly-accrual-metrics dd.amount').evaluateAll(nodes=>nodes.every(el=>el.scrollWidth<=el.clientWidth+1))).toBe(true);
    if(width===390){
      await page.setViewportSize({width:320,height:900});
      const narrowColumns=await page.locator('#monthly-accrual-metrics').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length);
      expect(narrowColumns).toBe(1);
      expect(await page.locator('#monthly-accrual-metrics dd.amount').evaluateAll(nodes=>nodes.every(el=>el.scrollWidth<=el.clientWidth+1))).toBe(true);
      expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
      await page.setViewportSize({width,height:900});
      await expect.poll(()=>page.locator('#monthly-accrual-metrics').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(2);
    }
    await expect(page.locator('#monthly-accrual-metrics > div')).toHaveCount(10);
    await expect(page.locator('#monthly-accrual-metrics dd.amount')).toHaveCount(8);
    await expect(page.locator('#monthly-accrual-metrics dd.amount').first()).toHaveCSS('white-space','nowrap');
    await expect(page.locator('#monthly-payment-history .movement')).toHaveCount(2);
    await expect(page.locator('#monthly-payment-history')).toContainText('Реестр №27');
    await expect(page.locator('#monthly-payment-history')).toContainText('Историческая выплата №9');
    expect(historyQueries[0]).toEqual({user_id:'2',restaurant:'b',month:'2026-11-01'});

    await expect(page.locator('#monthly-accrual-metrics > div').filter({has:page.locator('dt',{hasText:'Зарезервировано'})}).locator('dd')).toHaveText('0,00 ₽');
    await page.locator('#monthly-accrual-detail button').first().click();
    // A denied history request must not expose the movements from the preceding visit.
    historyMode='denied';
    await page.locator('#monthly-accrual-rows button').click();
    await expect(page.locator('#monthly-payment-history-status')).toHaveText('Нет доступа к этой операции');
    await expect(page.locator('#monthly-payment-history-icon')).toBeHidden();
    await expect(page.locator('#monthly-payment-history-hint')).toBeHidden();
    await expect(page.locator('#monthly-payment-history')).toBeEmpty();
    await page.locator('#monthly-accrual-detail button').first().click();
    historyMode='empty';
    await page.locator('#monthly-accrual-rows button').click();
    await expect(page.locator('#monthly-payment-history-status')).toHaveText('Движений по этому счёту пока нет');
    await expect(page.locator('#monthly-payment-history-icon')).toBeVisible();
    await expect(page.locator('#monthly-payment-history-hint')).toBeVisible();
    await expect(page.locator('#monthly-payment-history')).toBeEmpty();
    await page.locator('#monthly-accrual-detail button').first().click();
    historyMode='normal';
    await page.locator('#monthly-accrual-rows button').click();
    await expect(page.locator('#monthly-payment-history .movement')).toHaveCount(2);
    await expect(page.locator('#monthly-payment-history-status')).toBeEmpty();
    await expect(page.locator('#monthly-payment-history-icon')).toBeHidden();
    await expect(page.locator('#monthly-payment-history-hint')).toBeHidden();
    await expect(page.locator('#monthly-payment-history .movement .badge i')).toHaveCount(2);
    await page.locator('#monthly-accrual-detail button').first().click();
    const download=page.waitForEvent('download');await page.locator('#monthly-accrual-export').click();await download;
    expect(exports[0].territory).toBe('20');
    await page.locator('#monthly-accrual-rows button').click();
    await expect(page.locator('#monthly-accrual-detail')).toBeVisible();
    await page.locator('#monthly-accrual-month').evaluate(el=>{el.value='2026-10';el.dispatchEvent(new Event('change',{bubbles:true}));});
    await expect(page.locator('#monthly-accrual-detail')).toBeHidden();
    await expect(page.locator('#monthly-accrual-metrics')).toBeEmpty();
    await expect(page.locator('#monthly-accrual-context')).toBeEmpty();
    await expect(page.locator('#monthly-payment-history')).toBeEmpty();
    await expect(page.locator('#monthly-accrual-month-label')).toHaveText(/октябрь 2026/);
    await expect(page.locator('#monthly-accrual-status')).toHaveText('Начисления не найдены');
    await expect(page.locator('#monthly-accrual-empty')).toBeVisible();
    await expect(page.locator('#monthly-accrual-table')).toBeHidden();
    await expect(page.locator('#monthly-accrual-export')).toBeDisabled();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}
