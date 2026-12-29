const { test,expect }=require('@playwright/test');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
test.use({serviceWorkers:'block'});
const shell=readFileSync(join(__dirname,'../../frontend/admin.html'),'utf8')
  .replace('<head>','<head><meta name="wokker-portal" content="admin">');
const readinessProof={status:'identity_confirmed',identity_confirmed:true,active:false,runtime_role:'fixture_app',postgres_version_num:170011,
 role:{can_login:true,superuser:false,bypass_rls:false,create_role:false,create_database:false,replication:false,
   database_create:false,database_create_grantable:false,database_owner:false,has_direct_memberships:false}};
async function launch(page,{owner=true,enabled=true,persistence=false,storageMissing=false,readiness=readinessProof,readinessError=false,readinessGate=null,sourceIdentity=false}={}){
 const calls=[],checks=[],saves=[],readinessCalls=[],identityCalls=[],drafts=new Map();
 const points=[
  {key:'a',name:'Ресторан А',territory:'10',territory_name:'Территория А'},
  {key:'b',name:'Ресторан Б',territory:'20',territory_name:'Территория Б'}];
 await page.route('**/*',route=>new URL(route.request().url()).hostname==='127.0.0.1'?route.fallback():route.abort());
 await page.route('**/admin.html',route=>route.fulfill({contentType:'text/html',body:shell}));
 await page.route('**/api/admin/**',async route=>{
  const url=new URL(route.request().url()).pathname;calls.push(url);
  if(url.endsWith('/me'))return route.fulfill({json:{profile:{user_id:91,full_name:'Тестовый',login:'tst91',
    position:owner?'Владелец':'HR',is_admin:true,is_super_admin:owner,is_hr:!owner}}});
  if(url.endsWith('/stoplists-draft/read'))return enabled?route.fulfill({json:{data:{draft:true,active:false,points,persistence,...(sourceIdentity?{source_identity_diagnostic:true}:{})}}}):
    route.fulfill({status:404,json:{error:'unavailable'}});
  if(url.endsWith('/stoplists-draft/source-identity')){
    identityCalls.push(route.request().postDataJSON());
    return route.fulfill({json:{data:{sales_configured:true,roster_configured:true,
       same_company_key:true,same_full_credential:false,
       stoplist_permission_verified:false,provider_calls:0,publication_allowed:false}}});
  }
  if(url.endsWith('/stoplists-draft/readiness')){
    readinessCalls.push(route.request().postDataJSON());
    if(readinessGate)await readinessGate;
    return readinessError?route.fulfill({status:503,json:{error:'SYNTHETIC_PRIVATE_ERROR'}}):
      route.fulfill({json:{data:readiness}});
  }
  if(url.endsWith('/stoplists-draft/list'))return storageMissing?route.fulfill({status:503,json:{error:'unavailable'}}):route.fulfill({json:{data:{active:false,drafts:Array.from(drafts.values())}}});
  if(url.endsWith('/stoplists-draft/save')){
    const input=route.request().postDataJSON();saves.push(input);
    const prior=drafts.get(input.id);
    if((prior?.revision||0)!==input.revision)return route.fulfill({status:409,json:{error:'revision_conflict'}});
    const result={id:input.id,revision:input.revision+1,plan:input.plan,needs_recheck:false};
    drafts.set(input.id,result);
    return route.fulfill({json:{data:{id:input.id,revision:result.revision,saved:true,active:false}}});
  }
  if(url.endsWith('/stoplists-draft/validate')){checks.push(route.request().postDataJSON());
    return route.fulfill({json:{data:{valid:true,saved:false,active:false,restaurants:1}}});}
  return route.fulfill({json:{users:[],staff:[],restaurants:[],positions:[]}});
 });
 await page.goto('/admin.html');
 await expect(page.locator('#users-search')).toBeVisible();
 return {calls,checks,saves,drafts,readinessCalls,identityCalls};
}
test('owner plans restricted restaurants, schedule and monitoring without persistence',async({page},testInfo)=>{
 const {checks}=await launch(page);
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await expect(page.getByText('В разработке · выключено',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'Сохранить черновик'})).toBeHidden();
 await page.getByLabel('Территория',{exact:true}).selectOption('t:10');
 await page.getByLabel('Ресторан А').check();
 await expect(page.getByLabel('Ресторан Б')).toHaveCount(0);
 await page.getByLabel('ID группы Telegram').fill('-1001234567890');
 await page.getByLabel('ID темы (необязательно)').fill('42');
 await page.getByLabel('Сводный стоп-лист по расписанию (план)').check();
 await page.getByLabel('Время отчёта, МСК').fill('15:30');
 await page.getByLabel('Пн',{exact:true}).check();
 await page.getByLabel('Мгновенные уведомления (план)').check();
 await page.getByRole('button',{name:'Проверить черновик'}).click();
 await expect(page.locator('#sl-status')).toContainText('Черновик проверен · не сохранён');
 expect(checks).toEqual([{territory:'10',restaurants:['a'],chat:'-1001234567890',topic:'42',
   time:'15:30',days:[1],report:true,monitor:true}]);
 await page.screenshot({path:testInfo.outputPath('visual','stoplists-desktop.png'),fullPage:true,animations:'disabled'});
 await page.getByLabel('Территория',{exact:true}).selectOption('t:20');
 await expect(page.getByLabel('Ресторан А')).toHaveCount(0);
 await expect(page.getByLabel('Ресторан Б')).not.toBeChecked();
 await page.setViewportSize({width:390,height:844});
 const overflow=await page.evaluate(()=>({width:document.documentElement.scrollWidth,offenders:Array.from(document.querySelectorAll('body *')).filter(el=>{const box=el.getBoundingClientRect();return box.width>0&&box.right>window.innerWidth+1&&getComputedStyle(el).position!=='fixed'}).slice(0,12).map(el=>({tag:el.tagName,id:el.id,cls:String(el.className),right:Math.round(el.getBoundingClientRect().right)}))}));
 expect(overflow.width,JSON.stringify(overflow.offenders)).toBeLessThanOrEqual(390);
 await page.screenshot({path:testInfo.outputPath('visual','stoplists-390.png'),fullPage:true,animations:'disabled'});
 await page.reload();
 await expect(page.locator('#users-search')).toBeVisible();
 // The compact portal starts with the existing off-canvas menu closed.
 if(await page.getByRole('button',{name:'Меню',exact:true}).isVisible()){
   await page.getByRole('button',{name:'Меню',exact:true}).click();
 }
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await expect(page.getByLabel('ID группы Telegram')).toHaveValue('');
 await expect(page.locator('#stoplists-draft-form')).toBeVisible();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
test('non-owner cannot probe draft route',async({page})=>{
 const {calls}=await launch(page,{owner:false});
 await expect(page.getByRole('button',{name:'Стоп-листы',exact:true})).toHaveCount(0);
 expect(calls.some(p=>p.includes('/stoplists-draft/'))).toBe(false);
 await expect(page.getByRole('button',{name:'Проверить подключение БД'})).toHaveCount(0);
});
test('OFF capability cannot expose navigation',async({page})=>{
 const {calls}=await launch(page,{enabled:false});
 await expect.poll(()=>calls.filter(p=>p.endsWith('/stoplists-draft/read')).length).toBe(1);
 await expect(page.getByRole('button',{name:'Стоп-листы',exact:true})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'Проверить подключение БД'})).toHaveCount(0);
 expect(calls.some(p=>p.endsWith('/stoplists-draft/readiness'))).toBe(false);
});

test('immediate and scheduled stop-list modes can be planned independently',async({page})=>{
 const {checks}=await launch(page);
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await page.getByLabel('Территория',{exact:true}).selectOption('t:10');
 await page.getByLabel('Ресторан А').check();
 await page.getByLabel('ID группы Telegram').fill('-1001234567890');
 await page.getByLabel('Мгновенные уведомления (план)').check();
 await expect(page.getByLabel('Сводный стоп-лист по расписанию (план)')).not.toBeChecked();
 await page.getByRole('button',{name:'Проверить черновик'}).click();
 await expect(page.locator('#sl-status')).toContainText('Черновик проверен');
 expect(checks[0]).toMatchObject({monitor:true,report:false,days:[]});
 await page.getByLabel('Мгновенные уведомления (план)').uncheck();
 await page.getByLabel('Сводный стоп-лист по расписанию (план)').check();
 await page.getByRole('button',{name:'Проверить черновик'}).click();
 await expect(page.locator('#sl-status')).toContainText('Для сводки выберите дни и время');
 expect(checks).toHaveLength(1);
 await page.getByLabel('Пн',{exact:true}).check();
 await page.getByRole('button',{name:'Проверить черновик'}).click();
 await expect(page.locator('#sl-status')).toContainText('Черновик проверен');
 expect(checks[1]).toMatchObject({monitor:false,report:true,days:[1]});
});

test('optional OFF storage keeps revisions and never activates the planned route',async({page})=>{
 const {saves,readinessCalls}=await launch(page,{persistence:true});
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await expect(page.getByRole('button',{name:'Сохранить черновик'})).toBeVisible();
 await expect(page.getByRole('button',{name:'Проверить подключение БД',includeHidden:true})).toBeHidden();
 expect(readinessCalls).toEqual([]);
 await page.getByLabel('Территория',{exact:true}).selectOption('t:10');
 await page.getByLabel('Ресторан А').check();
 await page.getByLabel('ID группы Telegram').fill('-1001234567890');
 await page.getByLabel('Мгновенные уведомления (план)').check();
 await page.getByRole('button',{name:'Сохранить черновик'}).click();
 await expect(page.locator('#sl-status')).toContainText('Черновик сохранён · мониторинг и отправка выключены');
 expect(saves[0]).toMatchObject({revision:0,plan:{monitor:true,report:false}});
 const id=saves[0].id;
 await page.reload();
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await page.getByLabel('Сохранённые черновики').selectOption(id);
 await expect(page.getByLabel('ID группы Telegram')).toHaveValue('-1001234567890');
 await expect(page.getByLabel('Мгновенные уведомления (план)')).toBeChecked();
 await page.getByLabel('ID темы (необязательно)').fill('42');
 await page.getByRole('button',{name:'Сохранить черновик'}).click();
 await expect(page.locator('#sl-status')).toContainText('Черновик сохранён · мониторинг и отправка выключены');
 expect(saves[1]).toMatchObject({id,revision:1,plan:{topic:'42'}});
});
test('missing optional storage does not claim save or block read-only validation',async({page})=>{
 await launch(page,{persistence:true,storageMissing:true});
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await expect(page.locator('#sl-storage-note')).toContainText('Хранилище черновиков недоступно');
 await expect(page.getByRole('button',{name:'Сохранить черновик'})).toBeHidden();
 await expect(page.getByRole('button',{name:'Проверить черновик'})).toBeVisible();
});

test('Telegram route parsing is offline and ambiguous message links require explicit confirmation',async({page})=>{
 const {checks}=await launch(page);
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await page.getByLabel('Территория',{exact:true}).selectOption('t:10');
 await page.getByLabel('Ресторан А').check();
 await page.getByLabel('Мгновенные уведомления (план)').check();
 await page.getByLabel('Ссылка Telegram (необязательно)').fill('https://t.me/c/1234567890/42');
 await page.getByRole('button',{name:'Разобрать ссылку'}).click();
 await expect(page.getByLabel('ID группы Telegram')).toHaveValue('-1001234567890');
 await expect(page.getByLabel('ID темы (необязательно)')).toHaveValue('');
 await expect(page.locator('#sl-link-status')).toContainText('может быть сообщением или темой');
 await page.getByRole('button',{name:'Проверить черновик'}).click();
 await expect(page.locator('#sl-status')).toContainText('Подтвердите ID темы или только группу');
 expect(checks).toHaveLength(0);
 await page.getByRole('button',{name:'Подтвердить ID темы'}).click();
 await expect(page.getByLabel('ID темы (необязательно)')).toHaveValue('42');
 await page.getByRole('button',{name:'Проверить черновик'}).click();
 await expect(page.locator('#sl-status')).toContainText('Черновик проверен');
 expect(checks[0]).toMatchObject({chat:'-1001234567890',topic:'42'});
 await page.getByLabel('Ссылка Telegram (необязательно)').fill('https://t.me/c/1234567890/52/68');
 await page.getByRole('button',{name:'Разобрать ссылку'}).click();
 await expect(page.getByLabel('ID темы (необязательно)')).toHaveValue('52');
 await page.getByLabel('Ссылка Telegram (необязательно)').fill('https://t.me/public_group');
 await page.getByRole('button',{name:'Разобрать ссылку'}).click();
 await expect(page.locator('#sl-link-status')).toContainText('нет однозначного ID группы');
 await expect(page.getByLabel('ID группы Telegram')).toHaveValue('');
 await expect(page.getByLabel('ID темы (необязательно)')).toHaveValue('');
 await page.getByRole('button',{name:'Проверить черновик'}).click();
 expect(checks).toHaveLength(1);
});


test('owner explicitly checks actual pool identity in preview without saving or changing the form',async({page})=>{
 const {checks,saves,readinessCalls}=await launch(page);
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 const button=page.getByRole('button',{name:'Проверить подключение БД'});
 await expect(button).toBeVisible();
 expect(readinessCalls).toEqual([]);
 await page.getByLabel('Территория',{exact:true}).selectOption('t:10');
 await page.getByLabel('Ресторан А').check();
 await page.getByLabel('ID группы Telegram').fill('-100123');
 await button.click();
 const result=page.locator('#sl-readiness-status');
 await expect(result).toContainText('Роль приложения подтверждена: fixture_app');
 await expect(result).toContainText('PostgreSQL 17.11');
 await expect(result).toContainText('Совпадает в sync/async.');
 await expect(result).toContainText('Сохранение и отправка по-прежнему выключены.');
 await expect(page.getByLabel('ID группы Telegram')).toHaveValue('-100123');
 await expect(page.getByLabel('Ресторан А')).toBeChecked();
 await expect(page.getByRole('button',{name:'Сохранить черновик'})).toBeHidden();
 expect(readinessCalls).toEqual([{}]);expect(checks).toEqual([]);expect(saves).toEqual([]);
 await page.setViewportSize({width:390,height:844});
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

for(const item of [
 {name:'identity mismatch',readiness:{status:'identity_unverified',identity_confirmed:false,active:false,runtime_role:'SYNTHETIC_PRIVATE_ERROR'},message:'Роль не подтверждена'},
 {name:'invalid role',readiness:{...readinessProof,runtime_role:'SYNTHETIC PRIVATE ERROR'},message:'Проверка недоступна'},
 {name:'invalid flags',readiness:{...readinessProof,role:{...readinessProof.role,credential:'SYNTHETIC_PRIVATE_ERROR'}},message:'Проверка недоступна'},
 {name:'transport error',readinessError:true,message:'Проверка недоступна'},
]){
 test('readiness safely refuses '+item.name,async({page})=>{
   const {checks,saves,readinessCalls}=await launch(page,item);
   await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
   await page.getByRole('button',{name:'Проверить подключение БД'}).click();
   const result=page.locator('#sl-readiness-status');
   await expect(result).toContainText(item.message);
   await expect(result).not.toContainText('SYNTHETIC');
   expect(readinessCalls).toEqual([{}]);expect(checks).toEqual([]);expect(saves).toEqual([]);
   await expect(page.getByRole('button',{name:'Проверить подключение БД'})).toBeEnabled();
 });
}

test('late readiness reply cannot alter a different or reopened admin page',async({page})=>{
 let finish;
 const gate=new Promise(resolve=>{finish=resolve;});
 const {readinessCalls}=await launch(page,{readinessGate:gate});
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 const button=page.getByRole('button',{name:'Проверить подключение БД'});
 await button.click();
 await expect(button).toBeDisabled();
 await expect.poll(()=>readinessCalls.length).toBe(1);
 await page.locator('button[data-page="users"]').click();
 await expect(page.locator('#users-search')).toBeVisible();
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 const response=page.waitForResponse(r=>r.url().endsWith('/stoplists-draft/readiness'));
 finish();
 await (await response).finished();
 await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
 await expect(page.locator('#sl-readiness-status')).toContainText('Только сверка роли');
 await expect(page.locator('#sl-readiness-status')).not.toContainText('fixture_app');
 expect(readinessCalls).toEqual([{}]);
});


test('source identity stays hidden by default and explicit owner check never saves',async({page})=>{
 const result=await launch(page,{persistence:true,sourceIdentity:true});
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await expect(page.getByRole('button',{name:'Сверить источник iiko'})).toBeVisible();
 expect(result.identityCalls).toEqual([]);
 await page.getByRole('button',{name:'Сверить источник iiko'}).click();
 await expect(page.locator('#sl-source-identity-status')).toContainText('Ключ компании совпадает: да');
 await expect(page.locator('#sl-source-identity-status')).toContainText('Приложение и ключ полностью совпадают: нет');
 await expect(page.locator('#sl-source-identity-status')).toContainText('Право чтения стоп-листов ещё не проверено');
 expect(result.identityCalls).toEqual([{}]);
 expect(result.saves).toEqual([]);
});
test('source identity button absent when diagnostic not advertised',async({page})=>{
 const result=await launch(page,{persistence:true});
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await expect(page.getByRole('button',{name:'Сверить источник iiko'})).toBeHidden();
 expect(result.identityCalls).toEqual([]);
});
