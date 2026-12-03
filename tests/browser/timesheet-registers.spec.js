const {openAttendanceNavigation}=require('./attendance-navigation');
const {test,expect} = require('@playwright/test');

for (const width of [1440,1024,768,390]) {
  test('register workspace, filters and drawer at ' + width, async ({page}) => {
    await page.setViewportSize({width,height:900});
    await page.addInitScript(() => sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const register = {id:27,planned_date:'2026-11-28',state:'confirmed',amount:'4200.00',
      lines:[{user_id:42,employee_name:'Работник',restaurant_key:'a',month_start:'2026-11-01',
        hourly_rate:'350.00',whole_hours:12,amount:'4200.00',debt_after:'75.00'}],
      events:[{occurred_at:'2026-11-28',action:'confirm',actor_id:1,note:'Перечисление подтверждено'}]};
    await page.route('**/api/timesheet/**',async route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith('/restaurants')) return route.fulfill({json:{restaurants:[{key:'a',name:'А'}]}});
      if (path.endsWith('/matrix')) return route.fulfill({json:{employees:[]}});
      if (path.endsWith('/payment-registers')) return route.fulfill({json:{policy:null,can_approve:true,registers:[register]}});
      if (path.endsWith('/accounts')) return route.fulfill({json:{accounts:[]}});
      if (path.endsWith('/companies')) return route.fulfill({json:{companies:[]}});
      if (path.endsWith('/supplements')) return route.fulfill({json:{supplements:[]}});
      if (path.endsWith('/27')) return route.fulfill({json:register});
      if (path.endsWith('/excel')) return route.fulfill({body:'test workbook'});
      await route.abort();
    });
    await page.goto('/timesheet.html');
    await openAttendanceNavigation(page);
    await page.getByRole('navigation').getByRole('button',{name:'Реестры',exact:true}).click();
    const create = page.locator('#register-create-details');
    await expect(create).toBeVisible();
    await expect(page.locator('#register-create-slot form')).toBeHidden();
    await create.locator('summary').click();
    await expect(page.locator('#register-create-slot form')).toBeVisible();
    await create.locator('summary').click();
    await expect(page.locator('#register-create-slot form')).toBeHidden();
    const entry = page.getByRole('button',{name:'Открыть №27'});
    await expect(entry).toBeVisible();
    await expect(page.locator('#payment-register-rows .badge.ok')).toHaveText('Выплачен');
    await page.locator('#register-search').fill('99');
    await expect(page.locator('#register-empty')).toBeVisible();
    await expect(entry).toHaveCount(0);
    await page.locator('#register-search').fill('№27');
    await page.locator('#register-state').selectOption('draft');
    await expect(entry).toHaveCount(0);
    await page.locator('#register-state').selectOption('confirmed');
    await page.locator('#register-from').fill('2026-11-29');
    await expect(entry).toHaveCount(0);
    await page.locator('#register-from').fill('2026-11-28');
    await page.locator('#register-month').fill('2026-10');
    await expect(entry).toHaveCount(0);
    await page.locator('#register-month').fill('2026-11');
    await entry.click();
    const drawer = page.getByRole('dialog',{name:/Реестр №27/});
    await expect(drawer).toBeVisible();
    await expect(drawer).toContainText('Часы выплаты: 12');
    await expect(drawer.locator('#payment-register-meta > div').filter({has:page.locator('dt',{hasText:'Плановая дата'})}).locator('dd')).toHaveText('28.11.2026');
    await expect(drawer.locator('#payment-line-rows tr td').nth(2)).toHaveText('11.2026');
    await expect(drawer.locator('#payment-line-rows tr td').nth(5)).toHaveText(/4\s200,00 ₽/);
    await expect(drawer.locator('#payment-events li')).toHaveCount(1);
    await expect(drawer.locator('#payment-events')).toContainText('28.11.2026');
    await expect(drawer.locator('#payment-events')).toContainText('Перечисление подтверждено');
    await expect(drawer.locator('#payment-events-empty')).toBeHidden();
    await drawer.locator('#payment-register-unit').selectOption('rubles');
    await expect(drawer.locator('#payment-line-rows tr td').nth(4)).toBeHidden();
    await expect(drawer.locator('#payment-line-rows tr td').nth(5)).toBeVisible();
    await drawer.locator('#payment-register-unit').selectOption('hours');
    await expect(drawer.locator('#payment-line-rows tr td').nth(4)).toBeVisible();
    await expect(drawer.locator('#payment-line-rows tr td').nth(5)).toBeHidden();
    await drawer.locator('#payment-register-unit').selectOption('all');
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const download = page.waitForEvent('download');
    await drawer.getByRole('button',{name:'Скачать «Выплаты часами»'}).click();
    expect((await download).suggestedFilename()).toBe('payment-register-27-hours.xlsx');
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();
    await openAttendanceNavigation(page);
    await page.getByRole('navigation').getByRole('button',{name:'Выплаты',exact:true}).click();
    await expect(page.locator('#payment-summary')).toBeVisible();
    await expect(page.locator('#payment-overview form')).toBeVisible();
    await expect(page.locator('#payment-account-empty')).toBeVisible();
    await expect(page.locator('#payment-account-table')).toBeHidden();
    await expect(page.locator('#payment-select-all')).toBeDisabled();
    expect(errors).toEqual([]);
  });
}

test('payment selection follows the restaurant filter without submitting hidden employees', async ({page}) => {
  await page.addInitScript(() => sessionStorage.setItem('wokker_timesheet_token','test-token'));
  const account = {month_start:'2026-11-01',total_salary:'2000.00',extra:'0.00',reserved:'0.00',paid:'0.00',debt:'2000.00',available:'2000.00'};
  const issued = [];
  await page.route('**/api/timesheet/**',async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/restaurants')) return route.fulfill({json:{restaurants:[{key:'a',name:'А',territory_key:'10'},{key:'b',name:'Б',territory_key:'20'}]}});
    if (path.endsWith('/matrix')) return route.fulfill({json:{employees:[]}});
    if(path.endsWith('/preview')){
      const body=route.request().postDataJSON();
      return route.fulfill({json:{company_name:'Компания',planned_date:body.planned_date,coefficient:'1.00',policy:null,fingerprint:'a'.repeat(64),lines:body.lines.map(l=>({...l,employee_name:'Второй',requested:l.amount,hourly_rate:'500.00',whole_hours:2,amount:'1000.00',debt_after:'1000.00'}))}});
    }
    if (path.endsWith('/payment-registers')) {
      if (route.request().method() === 'POST') issued.push(route.request().postDataJSON());
      return route.fulfill({json:{policy:null,can_approve:true,registers:[]}});
    }
    if (path.endsWith('/accounts')) return route.fulfill({json:{accounts:[
      {...account,user_id:42,restaurant_key:'a',restaurant_name:'А',full_name:'Первый'},
      {...account,user_id:43,restaurant_key:'b',restaurant_name:'Б',full_name:'Второй',personnel_number:'00743'}
    ]}});
    if (path.endsWith('/companies')) return route.fulfill({json:{companies:[{id:1,name:'Компания',active:true,history:[]}]}});
    if (path.endsWith('/supplements')) return route.fulfill({json:{supplements:[]}});
    return route.abort();
  });
  await page.goto('/timesheet.html');
  await openAttendanceNavigation(page);
  await page.getByRole('navigation').getByRole('button',{name:'Выплаты',exact:true}).click();
  await expect(page.locator('#payment-account-rows tr')).toHaveCount(2);
  await expect(page.locator('#payment-available')).toHaveText(/4\s000,00 ₽/);
  await page.locator('#payment-select-all').check();
  await expect(page.locator('#payment-picked')).toHaveText('2');
  await expect(page.locator('#payment-selected-count')).toHaveText('2');
  await expect(page.locator('#payment-picked-total')).toHaveText(/4\s000,00 ₽/);
  await page.locator('#payment-account-territory').selectOption('20');
  await expect(page.locator('#payment-account-restaurant option')).toHaveCount(2);
  await page.locator('#payment-account-restaurant').selectOption('b');
  await expect(page.locator('#payment-picked')).toHaveText('1');
  await expect(page.locator('#payment-selected-count')).toHaveText('1');
  await expect(page.locator('#payment-available')).toHaveText(/2\s000,00 ₽/);
  await page.locator('#payment-account-search').fill('ID:43');
  await expect(page.locator('#payment-account-rows tr:visible')).toHaveCount(1);
  await expect(page.locator('#payment-account-rows tr:visible').locator('td').nth(3)).toHaveText('11.2026');
  await expect(page.locator('#payment-account-rows tr:visible').locator('td').nth(8)).toHaveText(/2\s000,00 ₽/);
  await page.locator('#payment-account-search').fill('00743');
  await expect(page.locator('#payment-account-rows tr:visible')).toHaveCount(1);
  await page.locator('#payment-account-search').fill('ID:42');
  await expect(page.locator('#payment-account-rows tr:visible')).toHaveCount(0);
  await page.locator('#payment-account-search').fill('Никого');
  await expect(page.locator('#payment-available')).toHaveText('0,00 ₽');
  await expect(page.locator('#payment-picked')).toHaveText('0');
  await expect(page.locator('#payment-selected-count')).toHaveText('0');
  await expect(page.locator('#payment-account-empty')).toBeVisible();
  await expect(page.locator('#payment-account-table')).toBeHidden();
  await expect(page.locator('#payment-select-all')).toBeDisabled();
  await page.locator('#payment-account-search').fill('');
  await expect(page.locator('#payment-account-empty')).toBeHidden();
  await expect(page.locator('#payment-account-table')).toBeVisible();
  await expect(page.locator('#payment-select-all')).toBeEnabled();
  await expect(page.locator('#payment-available')).toHaveText(/2\s000,00 ₽/);
  await expect(page.locator('#payment-picked')).toHaveText('1');
  await expect(page.locator('#payment-selected-count')).toHaveText('1');
  const partial=page.locator('#payment-account-rows tr:visible input[name^=amount]');
  await partial.fill('1250,25');
  await expect(page.locator('#payment-picked-total')).toHaveText(/1\s250,25 ₽/);
  await expect(page.locator('#payment-available')).toHaveText(/2\s000,00 ₽/);
  await partial.fill('1250,251');
  await expect(page.locator('#payment-picked-total')).toHaveText('Проверьте суммы');
  await partial.fill('1250,25');
  await expect(page.locator('#payment-picked-total')).toHaveText(/1\s250,25 ₽/);
  await page.locator('#payment-create [name=planned_date]').fill('2026-11-28');
  await page.locator('#payment-create button[type=submit]').click();
  await expect(page.locator('#payment-preview')).toBeVisible();
  expect(issued).toHaveLength(0);
  await expect(page.locator('#payment-preview-rows tr')).toHaveCount(1);
  await expect(page.locator('#payment-preview-rows')).toContainText('Второй');
  await expect(page.locator('#payment-preview-rows')).toContainText('1250.25');
  await expect(page.locator('#payment-preview-rows')).toContainText('1000.00');
  await page.locator('#payment-preview-confirm').click();
  await expect.poll(() => issued.length).toBe(1);
  expect(issued[0].preview_fingerprint).toBe('a'.repeat(64));
  expect(issued[0].lines).toEqual([{restaurant_key:'b',month_start:'2026-11-01',user_id:43,amount:'1250.25'}]);
});


test('expired session cannot expose previous user payment supplements on re-login', async ({page}) => {
  await page.addInitScript(() => sessionStorage.setItem('wokker_timesheet_token','first-token'));
  let expire = false;
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  await page.route('**/api/timesheet/**',async route => {
    const path = new URL(route.request().url()).pathname;
    const second = route.request().headers().authorization === 'Bearer second-token';
    if (path.endsWith('/login')) return route.fulfill({json:{token:'second-token'}});
    if (path.endsWith('/restaurants')) return route.fulfill({json:{restaurants:[{key:'a',name:'А'}]}});
    if (path.endsWith('/matrix')) return route.fulfill({json:{employees:[]}});
    if (path.endsWith('/payment-registers')) {
      if (!second && expire) return route.fulfill({status:401,json:{error:'expired'}});
      if (second) await gate;
      return route.fulfill({json:{policy:null,can_approve:true,registers:[]}});
    }
    if (path.endsWith('/accounts')) return route.fulfill({json:{accounts:[]}});
    if (path.endsWith('/companies')) return route.fulfill({json:{companies:[]}});
    if (path.endsWith('/supplements')) return route.fulfill({json:{supplements:second?[]:[
      {id:123,restaurant_name:'А',user_id:42,month_start:'2026-11-01',amount:'500.00',comment:'PRIVATE-FIRST-SESSION',state:'pending'}
    ]}});
    return route.fulfill({json:{}});
  });
  const nav = page.getByRole('navigation');
  await page.goto('/timesheet.html');
  await openAttendanceNavigation(page);
  await nav.getByRole('button',{name:'Выплаты',exact:true}).click();
  await page.locator('[data-pay-section=extras]').click();
  await expect(page.locator('#payment-supplement-rows')).toContainText('ID ');
  await page.locator('#payment-supplement-rows button').click();
  await expect(page.locator('#payment-extra-fields')).toContainText('PRIVATE-FIRST-SESSION');
  await page.locator('#payment-extra-detail button').first().click();
  expire = true;
  await page.locator('#payment-register-link').click();
  await expect(page.locator('#login-panel')).toBeVisible();
  await expect(page.locator('#payment-supplement-rows tr')).toHaveCount(0);
  await page.locator('#login-form [name=login]').fill('second');
  await page.locator('#login-form [name=password]').fill('password');
  await page.locator('#login-form button[type=submit]').click();
  try {
    await openAttendanceNavigation(page);
    await nav.getByRole('button',{name:'Выплаты',exact:true}).click();
    await page.locator('[data-pay-section=extras]').click();
    await expect(page.locator('#payment-supplement-rows tr')).toHaveCount(0);
    await expect(page.locator('#payment-summary')).toBeHidden();
  } finally { release(); }
  await expect(page.locator('#payment-supplement-rows tr')).toHaveCount(0);
});


test('late JSON, binary and error bodies cannot cross a re-login boundary',async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','first-token'));
  await page.route('**/api/timesheet/**',async route=>{
    const key=new URL(route.request().url()).pathname.split('/').pop();
    if(key==='expire')return route.fulfill({status:401,json:{error:'expired'}});
    const data={login:{token:'second-token'},restaurants:{restaurants:[]},matrix:{employees:[]},accounts:{accounts:[]},overview:{restaurants:[]}};
    await route.fulfill({json:data[key]||{}});
  });
  await page.goto('/timesheet.html');
  await expect(page.locator('#home-employees')).toHaveText('0');
  await page.evaluate(()=>{
    const realFetch=window.fetch.bind(window);
    const pending=[];
    window.fetch=async(path,options)=>{
      if(!String(path).includes('/late-'))return realFetch(path,options);
      const mode=String(path).split('/late-')[1];
      const read=()=>new Promise(resolve=>pending.push(()=>resolve(mode==='binary'?new Blob(['PRIVATE']):{error:'PRIVATE',secret:'PRIVATE'})));
      return {ok:mode!=='error',status:mode==='error'?401:200,json:read,blob:read};
    };
    window.lateResults=Promise.all(['json','binary','error'].map(mode=>api('/api/timesheet/late-'+mode,{binary:mode==='binary'}).then(()=> 'unexpected success',error=>error.message)));
    window.latePendingCount=()=>pending.length;
    window.releaseLateBodies=()=>pending.forEach(release=>release());
  });
  await expect.poll(()=>page.evaluate(()=>window.latePendingCount())).toBe(3);
  await page.evaluate(()=>api('/api/timesheet/expire').catch(()=>{}));
  await expect(page.locator('#login-panel')).toBeVisible();
  await page.locator('#login-form [name=login]').fill('second');
  await page.locator('#login-form [name=password]').fill('password');
  await page.locator('#login-form button[type=submit]').click();
  await expect(page.locator('#home-employees')).toHaveText('0');
  const results=await page.evaluate(()=>{window.releaseLateBodies();return window.lateResults;});
  expect(results).toEqual(['Сессия изменилась','Сессия изменилась','Сессия изменилась']);
  await expect(page.locator('#login-panel')).toBeHidden();
  expect(await page.evaluate(()=>sessionStorage.getItem('wokker_timesheet_token'))).toBe('second-token');
});


test('supplement and company history filters use real returned records',async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
  await page.route('**/api/timesheet/**',async route=>{
    const key=new URL(route.request().url()).pathname.split('/').pop();
    const data={restaurants:{restaurants:[{key:'a',name:'А',territory_key:'10'},{key:'b',name:'Б',territory_key:'20'}]},matrix:{employees:[]},accounts:{accounts:[]},'payment-registers':{policy:null,can_approve:true,registers:[]},companies:{companies:[{id:1,name:'Альфа',active:true,history:[{coefficient:'9.9',from:'2099-01-01',created_by:1},{coefficient:'1.2345',from:'2020-11-01',created_by:1},{coefficient:'1.1',from:'2019-10-01',created_by:1}]},{id:2,name:'Бета',active:false,history:[{coefficient:'1.5',from:'2026-10-01',created_by:1}]}]},supplements:{supplements:[{id:21,user_id:42,restaurant_key:'a',restaurant_name:'А',month_start:'2026-11-01',amount:'100.00',state:'pending'},{id:22,user_id:43,restaurant_key:'b',restaurant_name:'Б',month_start:'2026-10-01',amount:'200.00',state:'approved'}]}};
    await route.fulfill({json:data[key]||{}});
  });
  await page.goto('/timesheet.html');
  await openAttendanceNavigation(page);
  await page.locator('aside nav [data-page="8"]').click();
  await page.locator('[data-pay-section=extras]').click();
  await expect(page.locator('#payment-supplement-rows tr')).toHaveCount(2);
  await page.locator('#payment-extra-territory').selectOption('20');
  await expect(page.locator('#payment-supplement-rows tr')).toHaveCount(1);
  await expect(page.locator('#payment-supplement-rows')).toContainText('200,00 ₽');
  await page.locator('[data-pay-section=pending]').click();
  await expect(page.locator('#payment-extra-empty')).toBeVisible();
  await page.locator('#payment-extra-territory').selectOption('');
  await expect(page.locator('#payment-supplement-rows tr')).toHaveCount(1);
  await expect(page.locator('#payment-supplement-rows')).toContainText('100,00 ₽');
  await expect(page.locator('#payment-supplement-rows .badge')).toHaveText('На согласовании HR');
  await expect(page.locator('#payment-supplement-rows td.numeric')).toHaveText('100,00 ₽');
  await openAttendanceNavigation(page);
  await page.locator('aside nav [data-page="5"]').click();
  await page.locator('[data-settings=companies]').click();
  await expect(page.locator('#payment-company-rows tr')).toHaveCount(2);
  await expect(page.locator('#payment-company-rows tr').filter({hasText:'Альфа'}).locator('td').nth(2)).toHaveText('1,2345');
  await expect(page.locator('#payment-company-history thead th')).toHaveText(['Компания','ИНН','Коэффициент','Статус','Изменил (ID)','Действия']);
  await page.locator('[data-settings=coefficients]').click();
  await expect(page.locator('#payment-company-rows tr')).toHaveCount(4);
  await expect(page.locator('#payment-company-history thead th')).toHaveText(['Компания','Коэффициент','Действует с','Дата записи','Автор (ID)','Действия']);
  await expect(page.locator('#payment-company-rows tr').filter({hasText:'Альфа'}).first()).toContainText('9,90');
  await expect(page.locator('#payment-company-rows tr').filter({hasText:'Альфа'}).first().locator('td').nth(2)).toHaveText('01.01.2099');
  await expect(page.locator('#payment-company-rows tr').filter({hasText:'Альфа'}).nth(1).locator('td').nth(1)).toHaveText('1,2345');
  await page.locator('[data-settings=companies]').click();
  await expect(page.locator('#payment-company-rows tr')).toHaveCount(2);
  await page.locator('#payment-company-state').selectOption('inactive');
  await expect(page.locator('#payment-company-rows tr:visible')).toHaveCount(1);
  await expect(page.locator('#payment-company-rows tr:visible')).toContainText('Бета');
  await page.locator('#payment-company-search').fill('Альфа');
  await expect(page.locator('#payment-company-empty')).toBeVisible();
});


test('supplement draft uses scoped employee and separate submit transition',async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
  let item=null;const writes=[];
  const restaurants=[{key:'a',name:'А'},{key:'b',name:'Б'}];
  await page.route('**/api/timesheet/**',async route=>{
    const url=new URL(route.request().url()),key=url.pathname.split('/').pop();
    if(route.request().method()==='POST'&&key==='supplements'){
      const body=route.request().postDataJSON();writes.push(body);
      item={...body,id:21,revision:0,state:'draft',full_name:'Альфа',restaurant_name:'А',kind_name:'Премия',comment:body.reason,history:[]};
      return route.fulfill({json:{id:21}});
    }
    if(key==='submit'){writes.push(route.request().postDataJSON());item={...item,state:'pending',revision:1};return route.fulfill({json:{ok:true}});}
    if(['payment-registers','accounts','companies'].includes(key))return route.fulfill({status:403,json:{error:'Forbidden'}});
    await route.fulfill({json:({restaurants:{restaurants},matrix:{employees:[]},overview:{restaurants:[]},supplements:{can_create:true,can_decide:false,kinds:[{id:'bonus',name:'Премия',active:true}],employees:[{user_id:7,full_name:'Альфа',restaurant_key:'a'},{user_id:8,full_name:'Бета',restaurant_key:'b'}],supplements:item?[item]:[]}})[key]||{}});
  });
  await page.goto('/timesheet.html');await openAttendanceNavigation(page);await page.locator('aside nav [data-page="8"]').click();
  await page.locator('#payment-extra-new').click();
  const form=page.locator('#payment-supplement');
  await form.locator('[name=restaurant_key]').selectOption('a');
  await expect(form.locator('[name=user_id] option')).toHaveCount(2);
  await form.locator('[name=user_id]').selectOption('7');
  await form.locator('[name=kind_id]').selectOption('bonus');
  await form.locator('[name=month]').fill('2026-11');
  await form.locator('[name=amount]').fill('100,01');
  await form.locator('[name=reason]').fill('Премия');
  await form.locator('button[type=submit]').click();
  await expect(page.locator('#payment-supplement-rows')).toContainText('Черновик');
  await page.locator('#payment-supplement-rows button').click();
  await page.locator('#payment-extra-actions').getByRole('button',{name:'Отправить HR'}).click();
  await page.locator('#payment-supplement-decision button[type=submit]').click();
  await expect(page.locator('#payment-supplement-rows')).toContainText('На согласовании HR');
  expect(writes[0].user_id).toBe(7);expect(writes[0].amount).toBe('100.01');expect(writes[1].revision).toBe(0);
});


test('finance settings kind editor uses server revision',async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
  let kind={id:'bonus',name:'Премия',active:true,revision:0};const writes=[];
  await page.route('**/api/timesheet/**',async route=>{
    const url=new URL(route.request().url()),key=url.pathname.split('/').pop();
    if(url.pathname.endsWith('/supplement-kinds/bonus/edit')){
      const body=route.request().postDataJSON();writes.push(body);kind={...kind,...body,revision:1};return route.fulfill({json:{id:'bonus'}});
    }
    const data={restaurants:{restaurants:[]},matrix:{employees:[]},accounts:{accounts:[]},'payment-registers':{policy:null,can_approve:true,registers:[]},companies:{companies:[]},supplements:{supplements:[]},'supplement-kinds':{kinds:[kind]}};
    await route.fulfill({json:data[key]||{}});
  });
  await page.goto('/timesheet.html');await openAttendanceNavigation(page);
  await page.locator('aside nav [data-page="5"]').click();
  await page.locator('[data-settings=kinds]').click();
  await page.locator('#kind-rows button').click();
  await page.locator('#directory-form [name=name]').fill('Премия за качество');
  await page.locator('#directory-form [name=active]').uncheck();
  await page.locator('#directory-form button[type=submit]').click();
  await expect(page.locator('#kind-rows')).toContainText('Премия за качество');
  await expect(page.locator('#kind-rows')).toContainText('Деактивирован');
  expect(writes).toEqual([{name:'Премия за качество',active:false,revision:0}]);
});

test('payment history does not leave a confirmed-only filter in the register workspace', async ({page}) => {
  await page.setViewportSize({width:1440,height:900});
  await page.addInitScript(() => sessionStorage.setItem('wokker_timesheet_token','test-token'));
  let reads = 0;
  const registers = [
    {id:27,planned_date:'2026-11-28',state:'confirmed',amount:'4200.00'},
    {id:28,planned_date:'2026-11-29',state:'draft',requested_total:'500.00'}
  ];
  await page.route('**/api/timesheet/**', async route => {
    const key = new URL(route.request().url()).pathname.split('/').pop();
    if (key === 'payment-registers') {
      reads++;
      return route.fulfill({json:{policy:null,can_approve:true,registers}});
    }
    const data = {restaurants:{restaurants:[]},matrix:{employees:[]},overview:{restaurants:[]},
      accounts:{accounts:[]},companies:{companies:[]},supplements:{supplements:[]}};
    return route.fulfill({json:data[key] || {}});
  });
  await page.goto('/timesheet.html');
  const nav = page.getByRole('navigation');
  const payments = nav.getByRole('button',{name:'Выплаты',exact:true});
  const standalone = nav.getByRole('button',{name:'Реестры',exact:true});
  const state = page.locator('#register-state');
  const draft = page.getByRole('button',{name:'Открыть №28'});
  const confirmed = page.getByRole('button',{name:'Открыть №27'});
  await openAttendanceNavigation(page);
  await payments.click();
  const before = reads;
  await page.locator('[data-pay-section=history]').click();
  await expect.poll(() => reads).toBeGreaterThan(before);
  await expect(confirmed).toBeVisible();
  await expect(draft).toHaveCount(0);
  await expect(state).toHaveValue('confirmed');
  await expect(state).toBeDisabled();
  await standalone.click();
  await expect(state).toBeEnabled();
  await expect(state).toHaveValue('');
  await expect(draft).toBeVisible();
  await expect(confirmed).toBeVisible();

  await payments.click();
  await page.locator('[data-pay-section=history]').click();
  await expect(state).toHaveValue('confirmed');
  await page.locator('[data-pay-section=due]').click();
  await standalone.click();
  await expect(state).toHaveValue('');
  await expect(draft).toBeVisible();

  await state.selectOption('draft');
  await page.locator('#register-refresh').click();
  await expect(draft).toBeVisible();
  await expect(confirmed).toHaveCount(0);
  await expect(state).toHaveValue('draft');
});


test('register operation retry keys are scoped to the register',async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
  await page.route('**/api/timesheet/**',async route=>{
    const key=new URL(route.request().url()).pathname.split('/').pop();
    await route.fulfill({json:({restaurants:{restaurants:[]},matrix:{employees:[]},accounts:{accounts:[]},overview:{restaurants:[]}})[key]||{}});
  });
  await page.goto('/timesheet.html');
  await expect(page.locator('#home-employees')).toHaveText('0');
  const keys=await page.evaluate(()=>{
    const form=document.getElementById('payment-transition');
    const body={action:'cancel',reason:'Test'};
    const key=scope=>rememberPaymentRequest(form,body,'operation_id',scope).operation_id;
    return [key('/registers/27/transition'),key('/registers/27/transition'),key('/registers/28/transition'),key('/registers/28/transition')];
  });
  expect(keys[0]).toBe(keys[1]);
  expect(keys[2]).toBe(keys[3]);
  expect(keys[0]).not.toBe(keys[2]);
});
