const {openAttendanceNavigation}=require('./attendance-navigation');
const {test,expect}=require('@playwright/test');
for(const role of ['HR','TU']){
  test('staff card targets exact employee id '+role,async({page})=>{
    if(role==='TU')await page.setViewportSize({width:390,height:844});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const employees=[12,123].map((id,i)=>({user_id:id,full_name:'Тест Однофамилец',personnel_number:'00'+id,position:'Повар',restaurant_key:'a',restaurant_name:'Ресторан А',main_restaurant_key:'a',rate:i?500:400,data_by_date:{},imported_by_date:{}}));
    const exports=[];
    await page.route('**/api/timesheet/**',async route=>{
      const url=new URL(route.request().url()),key=url.pathname.split('/').pop();
      if(key==='export_excel'){exports.push(url.searchParams.get('search'));return route.fulfill({body:'workbook'});}
      const data={restaurants:{restaurants:[{key:'a',name:'Ресторан А'}]},matrix:{employees},accounts:{accounts:[]},overview:{restaurants:[]},'rate-employees':{employees,can_manage:role==='HR',can_request:role==='TU'},'rate-requests':{requests:[]},'rate-history':{history:[]}};
      await route.fulfill({json:data[key]||{}});
    });
    await page.goto('/timesheet.html');
    await expect(page.locator('#home-employees')).toHaveText('2');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="11"]').click();
    await expect(page.locator('#staff-rows tr')).toHaveCount(2);
    await page.locator('#staff-rows tr').first().getByRole('button',{name:'Карточка'}).click();
    await expect(page.locator('#staff-rate-link')).toHaveText(role==='HR'?'Изменить ставку':'Запросить изменение ставки');
    await page.locator('#staff-sheet-link').click();
    await expect(page.locator('#matrix-search')).toHaveValue('ID:12');
    await expect(page.locator('#employees .employee-row')).toHaveCount(1);
    await page.locator('#export').click();
    await expect.poll(()=>exports).toEqual(['ID:12']);
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="11"]').click();
    await page.locator('#staff-rows tr').first().getByRole('button',{name:'Карточка'}).click();
    await page.locator('#staff-rate-link').click();
    await expect(page.locator('#rates-search')).toHaveValue('ID:12');
    await expect(page.locator('#rates-rows tr')).toHaveCount(1);
    await expect(page.locator('#rates-rows tr')).toContainText('400');
    await expect(page.locator('#rates-rows tr').getByRole('button',{name:role==='HR'?'Изменить':'Запросить',exact:true})).toBeVisible();
  });
}
