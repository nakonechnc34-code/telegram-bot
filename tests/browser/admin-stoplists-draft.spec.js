const { test,expect }=require('@playwright/test');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
test.use({serviceWorkers:'block'});
const shell=readFileSync(join(__dirname,'../../frontend/admin.html'),'utf8')
  .replace('<head>','<head><meta name="wokker-portal" content="admin">');
async function launch(page,{owner=true,enabled=true,persistence=false,storageMissing=false}={}){
 const calls=[],checks=[],saves=[],drafts=new Map();
 const points=[
  {key:'a',name:'Ресторан А',territory:'10',territory_name:'Территория А'},
  {key:'b',name:'Ресторан Б',territory:'20',territory_name:'Территория Б'}];
 await page.route('**/*',route=>new URL(route.request().url()).hostname==='127.0.0.1'?route.fallback():route.abort());
 await page.route('**/admin.html',route=>route.fulfill({contentType:'text/html',body:shell}));
 await page.route('**/api/admin/**',route=>{
  const url=new URL(route.request().url()).pathname;calls.push(url);
  if(url.endsWith('/me'))return route.fulfill({json:{profile:{user_id:91,full_name:'Тестовый',login:'tst91',
    position:owner?'Владелец':'HR',is_admin:true,is_super_admin:owner,is_hr:!owner}}});
  if(url.endsWith('/stoplists-draft/read'))return enabled?route.fulfill({json:{data:{draft:true,active:false,points,persistence}}}):
    route.fulfill({status:404,json:{error:'unavailable'}});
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
 return {calls,checks,saves,drafts};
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
});
test('OFF capability cannot expose navigation',async({page})=>{
 const {calls}=await launch(page,{enabled:false});
 await expect.poll(()=>calls.filter(p=>p.endsWith('/stoplists-draft/read')).length).toBe(1);
 await expect(page.getByRole('button',{name:'Стоп-листы',exact:true})).toHaveCount(0);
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
 const {saves}=await launch(page,{persistence:true});
 await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
 await expect(page.getByRole('button',{name:'Сохранить черновик'})).toBeVisible();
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
