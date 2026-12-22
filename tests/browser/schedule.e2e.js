const {test,expect}=require('@playwright/test');
const BASE = 'http://127.0.0.1:8766';
async function portalLogin(page, login) {
 await page.goto(BASE);
 await page.locator('#username').fill(login);
 await page.locator('#password').fill('schedule-ci-only');
 await page.locator('#login button[type=submit]').click();
 await expect(page.locator('#workspace')).toBeVisible();
}
async function openSchedule(page) {
 await page.getByRole('link',{name:'Расписание',exact:true}).click();
 await expect(page).toHaveURL(BASE+'/schedule');
 await expect(page.locator('meta[name=wokker-portal]')).toHaveAttribute('content','schedule');
 await expect(page.locator('#login')).toBeHidden();
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 await expect(page.locator('#message')).toBeHidden();
}
async function login(page,login) {
 await portalLogin(page,login);
 await openSchedule(page);
}
async function rpc(page,route,body){
 return page.evaluate(async({route,body})=>{
  const r=await fetch('/api/portal/schedule/'+route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  return {status:r.status,data:await r.json()};
 },{route,body});
}
test('real PostgreSQL: TU scope, HR and project lead can edit shifts but not settings',async({page,browser})=>{
 await login(page,'sch01');
 await expect(page.locator('.restaurant-select')).toHaveCount(1);
 await expect(page.locator('.restaurant-select')).toContainText('Тест А1');
 await page.locator('.day').first().click();
 await expect(page.locator('.day').first()).toHaveClass(/selected/);
 await expect(page.locator('.day').first().locator('small')).toHaveText(/^План: 100\s000 ₽$/);
 await expect(page.locator('.forecast-sum').first()).toHaveText(/9\s000 ₽/);
 await expect(page.locator('.forecast-sum').nth(1)).toBeEmpty();
 const monday=await page.locator('#period').inputValue();
 await page.locator('#nav-staff').click();
 await expect(page.locator('#staff-view')).toBeVisible();
 await page.reload();
 await expect(page).toHaveURL(BASE+'/schedule');
 await expect(page.locator('#staff-view')).toBeVisible();
 await expect(page.locator('#period')).toHaveValue(monday);
 await expect(page.locator('.restaurant.selected')).toContainText('Тест А1');
 await page.locator('#nav-schedule').click();
 await expect(page.locator('.day').first()).toHaveClass(/selected/);
 await expect(page.locator('.forecast-sum').first()).toHaveText(/9\s000 ₽$/);
 const forbidden=await rpc(page,'week',{monday,restaurant_key:'schedule-ci-b'});
 expect(forbidden.status).toBe(403);
 await page.locator('.gap-bar').click();
 await expect(page.locator('#shift-dialog')).toBeVisible();
 await page.locator('#shift-form button[type=submit]').click();
 await expect(page.locator('.shift-bar')).toHaveCount(1);
 await page.locator('#save').click();
 await expect(page.locator('#report-dialog')).toBeVisible();
 await expect(page.locator('#report-content')).toContainText(/3\s500 ₽/);
 await expect(page.locator('#report-content')).toContainText(/5\s200 ₽/);
 await expect(page.locator('#report-content')).toContainText(/1\s700 ₽/);
 await page.locator('[data-close=report-dialog]').click();
 await page.locator('#portal-home').click();
 await expect(page).toHaveURL(BASE+'/');
 await openSchedule(page);
 await page.locator('.day').first().click();
 await expect(page.locator('.shift-bar')).toHaveCount(1);
 const result=await rpc(page,'week',{monday,restaurant_key:'schedule-ci-a'});
 expect(result.status).toBe(200);
 expect(result.data.data.days[0].revision).toBe(1);
 const stale=await rpc(page,'day/save',{restaurant_key:'schedule-ci-a',date:monday,revision:0,shifts:[]});
 expect(stale.status).toBe(409);
 for (const [loginName, revision] of [['sch03', 1], ['sch05', 2]]) {
  const ops=await browser.newPage();
  try{
   await login(ops,loginName);
   await expect(ops.locator('.restaurant-select')).toHaveCount(2);
   await ops.locator('.restaurant-select').filter({hasText:'Тест А1'}).click();
   await expect(ops.locator('#workspace')).toHaveAttribute('aria-busy','false');
   await ops.locator('.day').first().click();
   if(revision===1)await expect(ops.locator('.shift-bar')).toHaveCount(1);
   await expect(ops.locator('#add')).toBeEnabled();
   await expect(ops.locator('#nav-settings')).toBeHidden();
   const work=await rpc(ops,'week',{monday,restaurant_key:'schedule-ci-a'});
   const previous=result.data.data.days[0].shifts;
   const update=await rpc(ops,'day/save',{restaurant_key:'schedule-ci-a',date:monday,revision,shifts:revision===1?[]:previous});
   expect(work.status).toBe(200);
   expect(update.status).toBe(200);
   const denied=await rpc(ops,'settings/company/save',{revision:0,roles:[]});
   expect(denied.status).toBe(403);
  }finally{await ops.close()}
 }
});

test('desktop owner configures; mobile owner cannot write schedule or rules', async({page,browser})=>{
 await login(page,'sch06');
 await expect(page.locator('#nav-settings')).toBeVisible();
 const desktop=await rpc(page,'settings',{restaurant_key:'schedule-ci-a'});
 expect(desktop.status).toBe(200);
 const mobile=await browser.newPage();
 try {
  await mobile.goto(BASE);
  const signed=await mobile.evaluate(async()=> {
    const response=await fetch('/api/portal/mobile/login',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({login:'sch06',password:'schedule-ci-only'})
    });
    return response.status;
  });
  expect(signed).toBe(200);
  const overview=await rpc(mobile,'overview',{monday:'2026-12-14'});
  expect(overview.status).toBe(200);
  expect(overview.data.data.can_configure).toBe(false);
  expect(overview.data.data.can_edit).toBe(false);
  for(const operation of ['day/save','settings','settings/company/save','settings/restaurant/save']){
   expect((await rpc(mobile,operation,{})).status).toBe(403);
  }
 } finally {await mobile.close()}
});
test('shift managers and employees cannot open or read the editor',async({browser})=>{
 for(const name of ['sch04','sch07']){
  const page=await browser.newPage();
  try{
   await portalLogin(page,name);
   await expect(page.getByRole('link',{name:'Расписание',exact:true})).toHaveCount(0);
   expect((await rpc(page,'overview',{monday:'2026-12-14'})).status).toBe(403);
   await page.goto(BASE+'/schedule');
   await expect(page).toHaveURL(BASE+'/');
  }finally{await page.close()}
 }
});

test('TU edits the current team after transfer, temporary closure blocks direct writes',async({page})=>{
 await login(page,'sch01');
 await expect(page.locator('.restaurant-select')).toHaveCount(1);
 const current=await page.locator('#period').inputValue();
 expect((await rpc(page,'day/save',{restaurant_key:'schedule-ci-temp',date:current,revision:0,shifts:[]})).status).toBe(403);
 await page.locator('#next').click();
 await expect(page.locator('#period')).not.toHaveValue(current);
 await expect(page.locator('#warning-text')).toContainText('Смены переведённых сотрудников сохранены');
 await expect(page.locator('.gap-bar')).toHaveCount(0);
 await page.locator('#add').click();
 await expect(page.locator('#employee')).not.toContainText('Переведённый сотрудник');
 await page.locator('#shift-form button[type=submit]').click();
 const saved=page.waitForResponse(r=>r.url().endsWith('/api/portal/schedule/day/save'));
 await page.locator('#save').click();
 const result=await (await saved).json();
 expect(result.data.revision).toBe(2);
 expect(result.data.shifts).toHaveLength(1);
 await expect(page.locator('#report-dialog')).toBeVisible();
 await page.locator('[data-close=report-dialog]').click();
 await expect(page.locator('.shift-bar')).toHaveCount(1);
 const monday=await page.locator('#period').inputValue();
 const week=await rpc(page,'week',{restaurant_key:'schedule-ci-a',monday});
 expect(week.data.data.days[0].shifts).toEqual(result.data.shifts);
 expect(week.data.data.summary).toBeNull();
});


test('явная публикация сохранённого дня, отмена и конфликт ревизии',async({page})=>{
 await login(page,'sch01');
 const publish=page.getByRole('button',{name:'Опубликовать день',exact:true});
 await expect(publish).toBeHidden();
 await page.locator('#next').click();
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 await page.locator('#next').click();
 await expect(publish).toBeEnabled();
 // Cancel explicitly, then confirm and verify that no prior hidden click fired.
 page.once('dialog', d=>d.dismiss());
 await publish.click();
 const sent=page.waitForResponse(r=>r.url().endsWith('/api/portal/schedule/day/publish'));
 page.once('dialog',d=>d.accept());
 await publish.click();
 const response=await sent;
 expect(response.request().postDataJSON().revision).toBe(1);
 expect((await response.json()).data.published).toBe(true);
 await expect(page.locator('#message')).toHaveText('День опубликован.');
 const day=await page.locator('#period').inputValue();
 const draft=(await rpc(page,'week',{monday:day,restaurant_key:'schedule-ci-a'})).data.data.days[0];
 expect((await rpc(page,'day/save',{date:day,restaurant_key:'schedule-ci-a',revision:1,shifts:draft.shifts.map(s=>({...s,end:720}))})).status).toBe(200);
 page.once('dialog',d=>d.accept());
 await publish.click();
 await expect(page.locator('#message')).toContainText('Расписание изменилось');
});

test('ТУ видит зелёный ресторан только после сохранения всех семи дней',async({page})=>{
 // All portal tests share the same loopback IP and its server rate-limit window.
 test.setTimeout(115000);
 await new Promise(resolve=>setTimeout(resolve,61000));
 await login(page,'sch01');
 for(let i=0;i<3;i++){
  const before=await page.locator('#period').inputValue();
  await page.locator('#next').click();
  await expect(page.locator('#period')).not.toHaveValue(before);
  await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 }
 const monday=await page.locator('#period').inputValue(), restaurant_key='schedule-ci-a';
 const data=(await rpc(page,'week',{monday,restaurant_key})).data.data;
 const person=data.employees.find(e=>e.role_id===data.roles.find(r=>r.minimum_present===1).id);
 const shift={employee_id:person.user_id,role_id:person.role_id,start:600,end:1380,breaks:[]};
 for(const day of data.days.slice(0,6)){
  expect((await rpc(page,'day/save',{restaurant_key,date:day.date,revision:0,shifts:[shift]})).status).toBe(200);
 }
 await page.locator('#previous').click();
 await expect(page.locator('#period')).not.toHaveValue(monday);
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 await page.locator('#next').click();
 await expect(page.locator('#period')).toHaveValue(monday);
 await expect(page.locator('.restaurant-progress')).toHaveText('6/7');
 await expect(page.locator('.restaurant.week-saved')).toHaveCount(0);
 await page.locator('.day').last().click();
 await page.locator('.gap-bar').click();
 await page.locator('#employee').selectOption(String(person.user_id));
 await page.locator('#shift-role').selectOption(String(person.role_id));
 await page.locator('#shift-form button[type=submit]').click();
 await page.locator('#save').click();
 await expect(page.locator('.restaurant.week-saved.selected')).toContainText('Неделя сохранена');
 await page.locator('[data-close=report-dialog]').click();
 await page.locator('.shift-bar').click();
 await page.locator('#shift-form button[type=submit]').click();
 await expect(page.locator('.restaurant.week-saved')).toHaveCount(0);
 page.once('dialog', d=>d.accept());
 await page.locator('#next').click();
 await expect(page.locator('.restaurant-progress')).toHaveText('0/7');
 await expect(page.locator('.restaurant.week-saved')).toHaveCount(0);
 await page.locator('#previous').click();
 await expect(page.locator('.restaurant.week-saved.selected')).toContainText('Неделя сохранена');
 await page.screenshot({path:test.info().outputPath('schedule-week-saved.png'),fullPage:true});
});

test("ordinary desktop staff see only their own published week, not the planning editor",async({page})=>{
 await portalLogin(page,"sch04");
 await page.getByRole("button",{name:/^Расписание/}).click();
 const schedule=page.getByRole("dialog",{name:"Моё расписание"});
 await expect(schedule).toBeVisible();
 await expect(schedule).toContainText("Тест А1");
 await expect(schedule).toContainText("Не опубликовано");
 await expect(schedule).not.toContainText(/ФОТ|Тестовый ТУ|Тест А2|Тестовый сотрудник/);
 await schedule.getByRole("button",{name:"Следующая"}).click();
 await expect(schedule.getByRole("button",{name:"Следующая"})).toHaveAttribute("aria-pressed","true");
 await expect(schedule).toContainText("Не опубликовано");
 expect((await rpc(page,"overview",{monday:"2026-12-14"})).status).toBe(403);
 await schedule.getByRole("button",{name:"Закрыть"}).click();
 await expect(schedule).toHaveCount(0);
});


test('реальные API и PostgreSQL: смена с подготовкой и закрытием по часам ресторана',async({page})=>{
 await login(page,'sch02');
 await expect(page.locator('.restaurant-select')).toHaveCount(1);
 await expect(page.locator('.restaurant-select')).toContainText('Тест А2');
 const oldMonday=await page.locator('#period').inputValue();
 await page.locator('#next').click();
 await expect(page.locator('#period')).not.toHaveValue(oldMonday);
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 await page.locator('.day').nth(1).click();
 await expect(page.locator('#grid')).toContainText('Часы работы взяты из Админ-панели');
 await page.locator('#add').click();
 await expect(page.locator('#shift-dialog')).toBeVisible();
 const start=page.locator('#start'), end=page.locator('#end');
 const add=page.locator('#shift-form button[type=submit]');
 await expect(start).toHaveValue('09:30');
 await expect(end).toHaveValue('22:30');

 await start.fill('09:29');
 await add.click();
 await expect(page.locator('#shift-error')).toHaveText('Допустимое время смены: 09:30–22:30');
 await start.fill('09:30');
 await end.fill('22:31');
 await add.click();
 await expect(page.locator('#shift-error')).toHaveText('Допустимое время смены: 09:30–22:30');
 await end.fill('22:30');
 await add.click();
 await expect(page.locator('.shift-bar')).toHaveCount(1);
 const saved=page.waitForResponse(r=>r.url().endsWith('/api/portal/schedule/day/save'));
 await page.locator('#save').click();
 const response=await saved;
 expect(response.status()).toBe(200);
 expect((await response.json()).data.shifts).toEqual([
  expect.objectContaining({start:570,end:1350,breaks:[]}),
 ]);
 await expect(page.locator('#report-dialog')).toBeVisible();

 await page.reload();
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 await page.locator('.day').nth(1).click();
 await expect(page.locator('.shift-bar')).toHaveCount(1);
 await page.locator('.shift-bar').click();
 await expect(start).toHaveValue('09:30');
 await expect(end).toHaveValue('22:30');
 await page.screenshot({path:test.info().outputPath('schedule-shift-buffer.png'),fullPage:true});
});


test('реальные API и PostgreSQL: сотрудник другой точки и отдельная должность смены',async({page})=>{
 await login(page,'sch06');
 await page.locator('.restaurant-select').filter({hasText:'Тест А2'}).click();
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 for(let i=0;i<2;i++){
  const before=await page.locator('#period').inputValue();
  await page.locator('#next').click();
  await expect(page.locator('#period')).not.toHaveValue(before);
  await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 }
 await page.locator('.day').nth(1).click();
 await page.locator('#add').click();
 const search=page.getByRole('searchbox',{name:'Поиск сотрудника'});
 await search.fill('несуществующий человек');
 await expect(page.locator('#employee-search-status')).toContainText('Никого не найдено');
 await expect(page.locator('#employee')).toHaveValue('');
 await search.press('Enter');
 await expect(page.locator('#shift-dialog')).toBeVisible();
 await expect(page.locator('.shift-bar')).toHaveCount(0);
 await search.fill('СОТР тёстовый А1');
 await expect(page.locator('#employee option:not([disabled])')).toHaveCount(1);
 await page.locator('#employee').selectOption({label:'Тестовый сотрудник · Тест А1'});
 await search.fill('');
 await expect(page.locator('#employee option:checked')).toHaveText('Тестовый сотрудник · Тест А1');
 await page.getByLabel('Должность на смене').selectOption({label:'Тестовый горячий цех'});
 await page.locator('#start').fill('09:30');
 await page.locator('#end').fill('22:30');
 await page.locator('#shift-form button[type=submit]').click();
 await expect(page.locator('.shift-bar')).toHaveCount(1);
 const saved=page.waitForResponse(r=>r.url().endsWith('/api/portal/schedule/day/save'));
 await page.locator('#save').click();
 expect((await saved).status()).toBe(200);
 await expect(page.locator('#report-dialog')).toBeVisible();
 await page.reload();
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 await expect(page.locator('.restaurant.selected')).toContainText('Тест А2');
 await page.locator('.day').nth(1).click();
 await page.locator('.shift-bar').click();
 await expect(search).toHaveValue('');
 await expect(page.locator('#employee option:checked')).toHaveText('Тестовый сотрудник · Тест А1');
 await expect(page.locator('#shift-role option:checked')).toHaveText('Тестовый горячий цех');
 await expect(page.locator('#start')).toHaveValue('09:30');
 await expect(page.locator('#end')).toHaveValue('22:30');
 await page.screenshot({path:test.info().outputPath('schedule-cross-assignment.png'),fullPage:true});
});
