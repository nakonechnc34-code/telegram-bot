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
