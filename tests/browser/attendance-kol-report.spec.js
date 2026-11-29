const {openAttendanceNavigation}=require('./attendance-navigation');
const {test,expect}=require('@playwright/test');
for(const width of [1440,390]){
  test('KOL comparison and export preserve report; filter invalidates '+width,async({page})=>{
    await page.setViewportSize({width,height:900});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const requests=[];
    const total=(turnover,paid,percentage)=>({turnover,paid,percentage,planned_percentage:'10',difference_pp:null,difference_rubles:null});
    const periods=[
      {start:'2026-11-01',end:'2026-11-15',total:total('2000','200','10'),restaurants:[],territories:[],unattributed:{count:0,amount:'0'}},
      {start:'2026-10-01',end:'2026-10-15',total:total('1000','80',null),restaurants:[],territories:[],unattributed:{count:1,amount:'80'}}
    ];
    await page.route('**/api/timesheet/**',async route=>{
      const url=new URL(route.request().url()),key=url.pathname.split('/').pop();
      if(key==='kol'||key==='excel')requests.push(route.request().postDataJSON());
      if(key==='excel'||key==='export_excel')return route.fulfill({body:'workbook'});
      const data={restaurants:{restaurants:[{key:'a',name:'Ресторан А'}]},matrix:{employees:[]},accounts:{accounts:[]},overview:{restaurants:[]},kol:{periods}};
      await route.fulfill({json:data[key]||{}});
    });
    await page.goto('/timesheet.html');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="12"]').click();
    const form=page.locator('#kol-form');
    for(const [key,value] of Object.entries({date_from:'2026-11-01',date_to:'2026-11-15',comparison_from:'2026-10-01',comparison_to:'2026-10-15'}))await form.locator('[name='+key+']').fill(value);
    await form.getByRole('button',{name:'Рассчитать КОЛ'}).click();
    await expect(page.locator('#kol-result .kol-period')).toHaveCount(2);
    await expect(page.locator('#kol-result .summaryband').first()).toContainText(/1\s000,00 ₽/);
    await expect(page.locator('#kol-result .summaryband').first()).toContainText('—');
    await expect(page.locator('#kol-result .dashboardnote:visible')).toContainText('Выплат без привязки');
    const dl=page.waitForEvent('download');
    await page.locator('#kol-export').click();
    expect((await dl).suggestedFilename()).toBe('WOKKER_KOL.xlsx');
    await expect(page.locator('#kol-result .kol-period')).toHaveCount(2);
    expect(requests[0]).toEqual(requests[1]);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await form.locator('[name=restaurant_key]').selectOption('a');
    await expect(page.locator('#kol-result .kol-period')).toHaveCount(0);
    await expect(page.locator('#kol-status')).toContainText('Параметры изменены');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="3"]').click();
    const report=page.locator('#reports-form');
    const download=page.waitForEvent('download');
    await report.getByRole('button',{name:'Скачать Excel'}).click();
    expect((await download).suggestedFilename()).toMatch(/^timesheet-/);
    await report.locator('[name=report_type]').selectOption('accruals');
    const second=page.waitForEvent('download');
    await report.getByRole('button',{name:'Скачать Excel'}).click();
    expect((await second).suggestedFilename()).toMatch(/^accruals-/);
  });
}
