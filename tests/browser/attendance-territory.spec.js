const {test,expect}=require('@playwright/test');
const {openAttendanceNavigation}=require('./attendance-navigation');
for(const width of [1440,390]){
  test('territory filters preserve restaurant scope and Excel selection '+width,async({page})=>{
    await page.setViewportSize({width,height:900});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const restaurants=[{key:'a',name:'А',territory_key:'10'},{key:'b',name:'Б',territory_key:'20'},{key:'c',name:'В',territory_key:'10'}];
    const employees=restaurants.map((r,i)=>({user_id:i+1,full_name:'Сотрудник '+r.name,restaurant_key:r.key,main_restaurant_key:r.key,restaurant_name:r.name,rate:400,data_by_date:{},imported_by_date:{}}));
    const exports=[];
    await page.route('**/api/timesheet/**',async route=>{
      const url=new URL(route.request().url()),key=url.pathname.split('/').pop();
      if(key==='export_excel'){exports.push(Object.fromEntries(url.searchParams));return route.fulfill({body:'workbook'});}
      const data={restaurants:{restaurants},matrix:{employees},accounts:{accounts:[]},overview:{restaurants:restaurants.map(r=>({...r,status:'draft'}))},'rate-employees':{employees,can_manage:true,can_request:false}};
      await route.fulfill({json:data[key]||{}});
    });
    await page.goto('/timesheet.html');
    await expect(page.locator('#home-employees')).toHaveText('3');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="1"]').click();
    await page.locator('#restaurant-filter').selectOption('b');
    await page.locator('#matrix-territory').selectOption('10');
    await expect(page.locator('#restaurant-filter')).toHaveValue('');
    await expect(page.locator('#restaurant-filter option')).toHaveCount(3);
    await expect(page.locator('#employees .employee-row')).toHaveCount(2);
    const download=page.waitForEvent('download');
    await page.locator('#export').click();
    await download;
    expect(exports[0].territory).toBe('10');
    await page.locator('#matrix-approval-link').click();
    await expect(page.locator('#approval-territory')).toHaveValue('10');
    await expect(page.locator('#approval-cards article')).toHaveCount(2);
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="11"]').click();
    await page.locator('#staff-territory').selectOption('20');
    await expect(page.locator('#staff-rows tr')).toHaveCount(1);
    await expect(page.locator('#staff-rows')).toContainText('Сотрудник Б');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}
