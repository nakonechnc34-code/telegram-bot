const {openAttendanceNavigation}=require('./attendance-navigation');
const {test,expect}=require('@playwright/test');
for(const role of ['HR','TU']){
  test('staff card targets exact employee id '+role,async({page})=>{
    if(role==='TU')await page.setViewportSize({width:390,height:844});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const employees=[12,123].map((id,i)=>({user_id:id,full_name:'Тест Однофамилец',personnel_number:'00'+id,position:'Повар',restaurant_key:'a',restaurant_name:'Ресторан А',main_restaurant_key:'a',rate:i?500:400,data_by_date:{},imported_by_date:{}}));
    const exports=[],writes=[];
    await page.route('**/api/timesheet/**',async route=>{
      const url=new URL(route.request().url()),key=url.pathname.split('/').pop();
      if(key==='individual-rate'||(key==='rate-requests'&&route.request().method()==='POST'))writes.push(route.request().postDataJSON());
      if(key==='export_excel'){exports.push(url.searchParams.get('search'));return route.fulfill({body:'workbook'});}
      const data={restaurants:{restaurants:[{key:'a',name:'Ресторан А'}]},matrix:{employees},accounts:{accounts:[]},overview:{restaurants:[]},'rate-employees':{employees,can_manage:role==='HR',can_request:role==='TU'},'rate-requests':{requests:[]},'rate-history':{history:[]}};
      await route.fulfill({json:data[key]||{}});
    });
    await page.goto('/timesheet.html');
    await expect(page.locator('#home-employees')).toHaveText('2');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="11"]').click();
    await expect(page.locator('#staff-rows tr')).toHaveCount(2);
    await expect(page.locator('#staff-rows tr').first().locator('td strong')).toHaveText('Тест Однофамилец');
    await page.locator('#staff-search').fill('Нет такого сотрудника');
    await expect(page.locator('#staff-list-empty')).toBeVisible();
    await expect(page.locator('#staff-list-table')).toBeHidden();
    await page.locator('#staff-search').fill('0012');
    await expect(page.locator('#staff-list-empty')).toBeHidden();
    await expect(page.locator('#staff-list-table')).toBeVisible();
    await page.locator('#staff-search').fill('');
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
    const dialog=page.locator('dialog[data-rate-dialog]');
    await expect(dialog).toBeVisible();
    await dialog.locator('input').fill('450.50');
    if(role==='TU')await dialog.locator('textarea').fill('Повышение');
    await dialog.getByRole('button',{name:'Подтвердить'}).click();
    await expect.poll(()=>writes.length).toBe(1);
    expect(writes[0]).toEqual(role==='HR'?{user_id:12,hourly_rate:'450.50'}:{user_id:12,proposed_rate:'450.50',reason:'Повышение'});
    await expect(page.locator('#staff-panel')).toBeVisible();
    await expect(page.locator('#staff-rate-requests')).toBeVisible();
    await expect(page.locator('#staff-request-empty')).toBeVisible();
    await expect(page.locator('#staff-request-status')).toBeEmpty();
    if(role==='HR'){
      await expect(page.locator('#staff-rate-history')).toBeVisible();
      await expect(page.locator('#staff-history-empty')).toBeVisible();
    }else{
      await expect(page.locator('#staff-rate-history')).toBeHidden();
      await expect(page.locator('#staff-history-empty')).toBeHidden();
    }
    await expect(page.locator('#staff-rows tr')).toHaveCount(2);
    await page.locator('#staff-rows tr').last().getByRole('button',{name:role==='HR'?'Изменить ставку':'Запросить ставку',exact:true}).click();
    await expect(dialog).toBeVisible();
    await dialog.getByRole('button',{name:'Отмена'}).click();
    expect(writes).toHaveLength(1);
    if(role==='TU')expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  });
}
