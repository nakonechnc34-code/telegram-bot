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


for(const width of [1440,390]){
  test('denied attendance session returns to login without displaying workspace '+width,async({page})=>{
    await page.setViewportSize({width,height:844});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','revoked-token'));
    const requests=[];
    await page.route('**/api/timesheet/**',async route=>{
      requests.push(new URL(route.request().url()).pathname);
      await route.fulfill({status:403,json:{error:'Нет доступа к Табелю'}});
    });
    await page.goto('/timesheet.html');
    await expect(page.locator('#login-error')).toContainText('Нет доступа');
    await expect(page.locator('#login-panel')).toBeVisible();
    await expect(page.locator('#attendance-shell')).toBeHidden();
    await expect(page.locator('aside')).toBeHidden();
    expect(await page.evaluate(()=>sessionStorage.getItem('wokker_timesheet_token'))).toBeNull();
    expect(requests).toEqual(['/api/timesheet/restaurants']);
  });

  test('TU cannot edit workspace settings or select financial balance reports '+width,async({page})=>{
    await page.setViewportSize({width,height:844});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','tu-token'));
    const writes=[];
    await page.route('**/api/timesheet/**',async route=>{
      const req=route.request(),key=new URL(req.url()).pathname.split('/').pop();
      if(['POST','DELETE'].includes(req.method())&&['workspace','matching','rounding'].includes(key))writes.push(key);
      if(['accounts','companies','matching','rounding','audit','payment-registers','partial_reports'].includes(key)){
        return route.fulfill({status:403,json:{error:'Forbidden'}});
      }
      const data={workspace:{name:'WOKKER',default_month:'2026-11-01',suggestions:true,revision:0,can_manage:false},
        restaurants:{restaurants:[{key:'a',name:'Ресторан А'}]},matrix:{employees:[]},
        overview:{restaurants:[{key:'a',name:'Ресторан А',status:'draft'}]},
        supplements:{can_create:true,can_decide:false,supplements:[]}};
      await route.fulfill({json:data[key]||{}});
    });
    await page.goto('/timesheet.html');
    await expect(page.locator('#home-restaurants')).toHaveText('1');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="5"]').click();
    await page.locator('[data-settings=general]').click();
    await expect(page.locator('#workspace-general-status')).toContainText('Изменять настройки может только супер-администратор.');
    await expect(page.locator('#workspace-general-form')).toBeHidden();
    await page.locator('[data-settings=options]').click();
    await expect(page.locator('#workspace-options-status')).toContainText('Изменять настройки может только супер-администратор.');
    await expect(page.locator('#workspace-options-form')).toBeHidden();
    await expect(page.locator('#rounding-form')).toBeHidden();
    await openAttendanceNavigation(page);
    const deniedCompanies=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/timesheet/payment-registers/companies'&&r.status()===403);
    await page.locator('aside nav [data-page="3"]').click();
    await deniedCompanies;
    const balances=page.locator('#reports-form [name=report_type] option[value=balances]');
    await expect(balances).toHaveJSProperty('disabled',true);
    await expect(balances).toHaveJSProperty('hidden',true);
    await expect(page.locator('#report-company-field')).toBeHidden();
    expect(writes).toEqual([]);
  });
}
