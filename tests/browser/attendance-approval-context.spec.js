const {openAttendanceNavigation}=require('./attendance-navigation');
const {test,expect}=require('@playwright/test');
for(const width of [1440,390]){
  test('matrix approval context and real server stages '+width,async({page})=>{
    await page.setViewportSize({width,height:900});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const restaurants=[{key:'a',name:'Ресторан А'},{key:'b',name:'Ресторан Б'}];
    const requests=[];
    let current='pending';
    await page.route('**/api/timesheet/**',async route=>{
      const url=new URL(route.request().url()), key=url.pathname.split('/').pop();
      if(key==='status'){
        requests.push(route.request().postDataJSON());
        return route.fulfill({json:{status:current,revision:1,history:[],can_review:true,can_approve:true}});
      }
      const data={restaurants:{restaurants},matrix:{employees:[]},accounts:{accounts:[]},overview:{restaurants:[{...restaurants[0],status:'draft'},{...restaurants[1],status:current}]}};
      await route.fulfill({json:data[key]||{}});
    });
    await page.goto('/timesheet.html');
    await expect(page.locator('#home-restaurants')).toHaveText('2');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="1"]').click();
    await page.locator('#date').fill('2026-10-15');
    await page.locator('#date').dispatchEvent('change');
    await page.locator('#restaurant-filter').selectOption('b');
    await page.locator('#matrix-approval-link').click();
    await expect(page.locator('#approval-month')).toHaveValue('2026-10');
    await expect(page.locator('#approval-restaurant')).toHaveValue('b');
    await expect(page.locator('#approval-cards article')).toHaveCount(1);
    await expect(page.locator('#approval-cards [aria-current=step]')).toHaveText('На согласовании HR');
    await expect(page.locator('#approval-detail-flow [aria-current=step]')).toHaveText('На согласовании HR');
    expect(requests).toContainEqual({restaurant_key:'b',month_start:'2026-10-01'});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    current='returned';
    await page.locator('#approval-form button[type=submit]').click();
    await expect(page.locator('#approval-detail-flow [aria-current=step]')).toHaveText('Возвращён на доработку');
    await expect(page.locator('#approval-cards [aria-current=step]')).toHaveText('Возвращён на доработку');
  });
}
