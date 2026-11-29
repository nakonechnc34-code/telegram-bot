const {test,expect}=require('@playwright/test');
const {openAttendanceNavigation}=require('./attendance-navigation');
test('workspace settings and audit use server data',async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
  let current={name:'WOKKER Test',default_month:'2026-10-01',suggestions:true,revision:0,can_manage:true};
  const writes=[];
  await page.route('**/api/timesheet/**',async route=>{
    const url=new URL(route.request().url()),key=url.pathname.split('/').pop();
    if(key==='workspace'&&route.request().method()==='POST'){
      const body=route.request().postDataJSON();writes.push(body);
      if(body.revision!==current.revision)return route.fulfill({status:409,json:{error:'Настройки уже изменены. Обновите страницу.'}});
      current={...current,...body,revision:current.revision+1};
    }
    const data={workspace:current,restaurants:{restaurants:[]},matrix:{employees:[]},accounts:{accounts:[]},overview:{restaurants:[]},'payment-registers':{policy:null,registers:[]},companies:{companies:[]},supplements:{supplements:[]},audit:{events:[{created_at:'2026-11-29',actor_id:30,category:'settings',action:'Рабочее пространство',detail:'Изменено название'},{created_at:'2026-11-28',actor_id:30,category:'import',action:'Загрузка табеля',detail:'№12'}]},rounding:{revision:0,step_minutes:5,history:[]}};
    await route.fulfill({json:data[key]||{}});
  });
  await page.goto('/timesheet.html');await expect(page.locator('#workspace-name')).toHaveText('WOKKER Test');await expect(page.locator('#date')).toHaveValue('2026-10-01');
  await openAttendanceNavigation(page);await page.locator('aside nav [data-page="5"]').click();
  await page.locator('[data-settings=general]').click();
  await page.locator('#workspace-general-form [name=name]').fill('WOKKER New');
  await page.locator('#workspace-general-form button').click();
  await expect(page.locator('#workspace-name')).toHaveText('WOKKER New');
  await page.locator('[data-settings=options]').click();
  await page.locator('#workspace-options-form [name=suggestions]').uncheck();
  await page.locator('#workspace-options-form button').click();
  await expect(page.locator('#workspace-options-status')).toHaveText('Настройки сохранены');
  expect(writes.map(x=>[x.name,x.suggestions,x.revision])).toEqual([['WOKKER New',true,0],['WOKKER New',false,1]]);
  current={...current,name:'WOKKER Updated by HR',revision:current.revision+1};
  await page.locator('#workspace-options-form [name=suggestions]').check();
  await page.locator('#workspace-options-form button').click();
  await expect(page.locator('#workspace-options-status')).toContainText('Загружены актуальные значения');
  await expect(page.locator('#workspace-name')).toHaveText('WOKKER Updated by HR');
  await expect(page.locator('#workspace-options-form [name=suggestions]')).not.toBeChecked();
  await page.locator('#workspace-options-form [name=suggestions]').check();
  await page.locator('#workspace-options-form button').click();
  await expect(page.locator('#workspace-options-status')).toHaveText('Настройки сохранены');
  expect(writes.at(-1)).toMatchObject({name:'WOKKER Updated by HR',suggestions:true,revision:3});
  await page.locator('[data-settings=operations]').click();
  await expect(page.locator('#workspace-audit-rows tr')).toHaveCount(2);
  await page.locator('#workspace-audit-category').selectOption('import');
  await expect(page.locator('#workspace-audit-rows tr')).toHaveCount(1);
  await expect(page.locator('#workspace-audit-rows')).toContainText('Загрузка табеля');
});
