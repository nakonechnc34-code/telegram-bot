const {openAttendanceNavigation}=require('./attendance-navigation');
const {test,expect} = require('@playwright/test');
for(const width of [1440,390]) {
  test('home monthly approval summary and zero-hour restaurants '+width,async({page})=>{
    await page.setViewportSize({width,height:900});
    await page.clock.setFixedTime(new Date('2026-11-29T09:00:00+03:00'));
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const restaurants=[{key:'a',name:'Ресторан А'},{key:'b',name:'Ресторан Б'},{key:'c',name:'Ресторан В'}];
    const employees=[{user_id:1,full_name:'Тестовый сотрудник',main_restaurant_key:'a',data_by_date:{},imported_by_date:{}}];
    let deny=false;
    const months=[];
    await page.route('**/api/timesheet/**',async route=>{
      const url=new URL(route.request().url()), key=url.pathname.split('/').pop();
      if(key==='overview'){
        months.push(url.searchParams.get('month'));
        if(deny)return route.fulfill({status:403,json:{error:'Forbidden'}});
        return route.fulfill({json:{restaurants:restaurants.map((r,i)=>({...r,status:['pending','approved','draft'][i]}))}});
      }
      const data={restaurants:{restaurants},matrix:{employees},accounts:{accounts:[]},status:{status:'draft',history:[]}};
      await route.fulfill({json:data[key]||{}});
    });
    await page.goto('/timesheet.html');
    await expect(page.locator('#home-employees')).toHaveText('1');
    await expect(page.locator('#home-chart .chart-row')).toHaveCount(3);
    await expect(page.locator('#home-review')).toHaveText('1');
    await expect(page.locator('#home-approved')).toHaveText('1');
    await expect(page.locator('#home-approval-queue')).toHaveText('2 из 3 ресторанов');
    await expect(page.locator('#home-month-label')).toContainText('11.2026');
    await expect(page.locator('#home-hours-label')).toContainText('месяц');
    await expect(page.locator('#period')).toHaveValue('month');
    await expect(page.locator('#matrix-head th')).toHaveCount(32);
    if(width===390){
      await expect(page.locator('#nav')).toBeHidden();
      await page.locator('#mobileMenu').click();
      await expect(page.locator('#nav')).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(page.locator('#nav')).toBeHidden();
      await expect(page.locator('#mobileMenu')).toBeFocused();
    }
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.locator('#home-approval-link').click();
    if(width===390)await expect(page.locator('#nav')).toBeHidden();
    await expect(page.locator('#approval-month')).toHaveValue('2026-11');
    expect(months).toContain('2026-11-01');
    deny=true;
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="0"]').click();
    await expect(page.locator('#home-approval-queue')).toHaveText('Нет доступных статусов');
    await expect(page.locator('#home-review-card')).toBeHidden();
    await expect(page.locator('#home-approved-card')).toBeHidden();
  });
}
