const {test,expect}=require('@playwright/test');
const {openAttendanceNavigation}=require('./attendance-navigation');
for(const width of [1440,390]){
  test('report preview, filters, consistent XLSX and print '+width,async({page})=>{
    await page.setViewportSize({width,height:900});
    await page.clock.setFixedTime(new Date('2026-11-29T10:00:00+03:00'));
    await page.addInitScript(()=>{sessionStorage.setItem('wokker_timesheet_token','test-token');window.print=()=>{window.printed=document.body.classList.contains('report-print');};});
    const restaurants=[{key:'a',name:'А',territory_key:'10'},{key:'b',name:'Б',territory_key:'20'}],queries=[];
    let stale=false,empty=false;
    await page.route('**/api/timesheet/**',async route=>{
      const url=new URL(route.request().url()),key=url.pathname.split('/').pop();
      if(key==='report-center'){
        queries.push(Object.fromEntries(url.searchParams));
        if(url.searchParams.get('format')==='xlsx')return stale?route.fulfill({status:409,json:{error:'Данные изменились. Сформируйте отчёт повторно.'}}):route.fulfill({body:'workbook'});
        return route.fulfill({json:{title:'Отработанное время',period:'2026-11-01 — 2026-11-30',headers:['Сотрудник','Ресторан','Часы'],numeric:[2],rows:empty?[]:[['Тест','Б',7.5]],notice:'',fingerprint:'abc'}});
      }
      await route.fulfill({json:({restaurants:{restaurants},matrix:{employees:[]},accounts:{accounts:[]},overview:{restaurants:[]},companies:{companies:[{id:1,name:'Компания'}]}})[key]||{}});
    });
    await page.goto('/timesheet.html');await expect(page.locator('#home-restaurants')).toHaveText('2');
    await openAttendanceNavigation(page);await page.locator('aside nav [data-page="3"]').click();
    await page.locator('#report-territory').selectOption('20');
    await page.locator('#report-restaurant').selectOption('b');
    await page.locator('#reports-form [name=search]').fill('Тест');
    await page.locator('#reports-form button[type=submit]').click();
    await expect(page.locator('#report-rows')).toContainText('7,50');
    await expect(page.locator('#report-row-count')).toHaveText('Строк: 1');
    await expect(page.locator('#report-period')).toHaveText('01.11.2026 — 30.11.2026');
    await expect(page.locator('#reports-hours > #report-filters')).toBeVisible();
    await expect(page.locator('#reports-hours > #report-preview')).toBeVisible();
    const filters=await page.locator('#report-filters').boundingBox(),preview=await page.locator('#report-preview').boundingBox();
    expect(preview.y).toBeGreaterThanOrEqual(filters.y+filters.height);
    if(width===390){
      const excel=await page.locator('#report-export').boundingBox(),print=await page.locator('#report-print').boundingBox();
      expect(Math.abs(excel.y-print.y)).toBeLessThanOrEqual(1);
      expect(print.x).toBeGreaterThanOrEqual(excel.x+excel.width);
    }
    await expect(page.locator('#report-rows td').last()).toHaveClass('numeric');
    await page.locator('#report-print').click();
    expect(await page.evaluate(()=>window.printed)).toBe(true);
    const download=page.waitForEvent('download');await page.locator('#report-export').click();await download;
    expect(queries[1]).toEqual({...queries[0],format:'xlsx',fingerprint:'abc'});
    stale=true;
    await page.locator('#report-export').click();
    await expect(page.locator('#reports-status')).toHaveText('Данные изменились. Сформируйте отчёт повторно.');
    await expect(page.locator('#report-preview')).toBeHidden();
    await expect(page.locator('#report-export')).toBeDisabled();
    await expect(page.locator('#report-print')).toBeDisabled();
    stale=false;
    await page.locator('#reports-form button[type=submit]').click();
    await expect(page.locator('#report-preview')).toBeVisible();
    await expect(page.locator('#report-print')).toBeEnabled();
    await page.locator('#reports-form [name=search]').fill('Иное');
    await expect(page.locator('#report-preview')).toBeHidden();
    await expect(page.locator('#report-export')).toBeDisabled();
    await page.locator('#reports-form [name=date_from]').fill('2026-11-15');
    await expect(page.locator('#reports-form [name=month]')).toHaveValue('');
    await page.locator('#reports-form [name=date_to]').fill('2026-11-14');
    const priorQueries=queries.length;
    await page.locator('#report-generate').click();
    await expect(page.locator('#reports-status')).toHaveText('Дата начала должна быть не позже даты окончания.');
    expect(queries.length).toBe(priorQueries);
    await page.locator('#reports-form [name=date_to]').fill('2026-11-30');
    empty=true;
    await page.locator('#report-generate').click();
    await expect(page.locator('#report-empty')).toBeVisible();
    await expect(page.locator('#report-table')).toBeHidden();
    await expect(page.locator('#report-row-count')).toHaveText('Строк: 0');
    await expect(page.locator('#report-export')).toBeDisabled();
    await expect(page.locator('#report-print')).toBeDisabled();
    await page.locator('#reports-form [name=report_type]').selectOption('balances');
    await expect(page.locator('#reports-form [name=month]')).toHaveValue('2026-11');
    await expect(page.locator('#reports-form [name=date_from]')).toHaveValue('2026-11-01');
    await page.locator('#reports-form [name=company]').selectOption('1');
    await expect(page.locator('#reports-form [name=date_to]')).toHaveValue('2026-11-30');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}
