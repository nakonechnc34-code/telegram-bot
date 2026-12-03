const {test,expect}=require('@playwright/test');
const fs=require('node:fs');
const path=require('node:path');
const frontend=path.resolve(__dirname,'../../frontend');
const origin='http://control-analytics.test';
const names=['Обзор','Проверки','Чеки','Чек-листы','Планировщик','Задачи','ХАССП','Аналитика','Рестораны','Настройки','Выйти'];
const alpha={restaurant_key:'a',name:'Тестовая точка А',territory_manager_id:7,average_score:80,completed:3,tasks_created:4,critical_tasks:2,overdue_now:3};
const beta={restaurant_key:'b',name:'Тестовая точка Б',territory_manager_id:7,average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0};
const fmt=v=>String(v||'').slice(0,10);
async function open(page,{receipt=false,editor=false,delayPrior=false,empty=false}={}){
 const requests=[];
 let releasePrior;
 const hold=new Promise(resolve=>{releasePrior=resolve});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','analytics-fixture'));
 await page.route(origin+'/**',async route=>{
  const u=new URL(route.request().url()), requestPath=u.pathname;
  if(!requestPath.startsWith('/api/control/')){
   const name=requestPath==='/control'?'control.html':path.basename(requestPath);
   const asset=path.join(frontend,name);
   if(!fs.existsSync(asset)||!fs.statSync(asset).isFile())return route.fulfill({status:404});
   return route.fulfill({path:asset,contentType:name.endsWith('.html')?'text/html':name.endsWith('.js')?'application/javascript':name.endsWith('.css')?'text/css':undefined});
  }
  const action=requestPath.slice('/api/control/'.length);
  const input=route.request().postDataJSON()||{};
  requests.push({action,...input});
  const isPrior=fmt(input.start)==='2026-10-02';
  if(isPrior&&delayPrior)await hold;
  const rows=empty?[]:[alpha,beta].filter(r=>!input.restaurant_key||r.restaurant_key===input.restaurant_key);
  const response={
   me:{client_kind:'desktop',full_name:'Тестовый ТУ',template_editor:editor,can_view_receipts:receipt,can_delete_receipts:false,can_manage_reports:false},
   restaurants:{restaurants:[{key:'a',name:alpha.name},{key:'b',name:beta.name}]},
   analytics:{summary:{average_score:empty?null:80,completed:empty?0:3,critical_tasks:empty?0:2,overdue_now:empty?0:3},restaurants:isPrior?rows.map(r=>({...r,average_score:r.restaurant_key==='a'?75:null})):rows,territories:rows.length?[{name:'Тестовая территория',manager_id:7,restaurants:2,average_score:80,completed:3,tasks_created:4,critical_tasks:2,overdue_now:3}]:[]},
   'analytics/trends':{current:{average_score:empty?null:80,completed:empty?0:3,readings:6,deviations:1},previous:{average_score:empty?null:75,completed:2,readings:3,deviations:0},previous_start:'2026-10-02',previous_end:'2026-10-31',daily:empty?[]:[{date:'2026-11-01',average_score:isPrior?75:80},{date:'2026-11-02',average_score:null},{date:'2026-11-03',average_score:isPrior?79:88}]},
   'analytics/rating':{restaurants:[],weights:{}},
   'analytics/corrections':{previous_start:'2026-10-02',previous_end:'2026-10-31',current:{created:4,closed:1,closure_rate:25,on_time_rate:50,average_hours:12,overdue:3,open:2,review:1,due_matured:2,on_time:1,timed_closed:1},previous:{},repeated:empty?[]:[{name:alpha.name,description:'Проверить маркировку',checks:2,critical:1,unclosed:1}],repeat_limit:10},
   notifications:{notifications:[],unread:0},
  }[action]||{};
  return route.fulfill({json:response});
 });
 await page.goto(origin+'/control');
 return {requests,releasePrior};
}
test.use({viewport:{width:1440,height:940}});
test('analytics has one local switcher, preserves the real desktop menu and reads filters',async({page})=>{
 const {requests}=await open(page,{receipt:true,editor:true});
 await page.locator('aside #analytics').click();
 await expect(page.getByRole('heading',{name:'Оперативный обзор',exact:true})).toBeVisible();
 await expect(page.locator('aside button:visible')).toHaveText(names);
 await expect(page.getByRole('tablist',{name:'Виды аналитики'})).toHaveCount(1);
 await expect(page.getByRole('tab')).toHaveText(['Обзор','Сравнение','Устранение']);
 await expect(page.getByRole('img',{name:/Динамика/})).toBeVisible();
 await expect(page.getByRole('heading',{name:'Требует внимания'})).toBeVisible();
 await page.getByRole('tab',{name:'Обзор',exact:true}).focus();
 await page.keyboard.press('ArrowRight');
 await expect(page.getByRole('tab',{name:'Сравнение'})).toHaveAttribute('aria-selected','true');
 await expect(page.getByRole('cell',{name:'+5 п.п.',exact:true})).toBeVisible();
 await expect(page.getByRole('columnheader',{name:'Просрочено сейчас'})).toBeVisible();
 await page.getByLabel('Сортировка').selectOption('score');
 await expect(page.getByLabel('Сортировка')).toHaveValue('score');
 await page.getByRole('tab',{name:'Устранение'}).click();
 await expect(page.getByText('Проверить маркировку',{exact:true})).toBeVisible();
 await page.locator('#analyticsStart').fill('2026-11-01');
 await page.locator('#analyticsEnd').fill('2026-11-30');
 await page.locator('#analyticsRest').selectOption('a');
 await page.locator('#analyticsRefresh').click();
 await expect.poll(()=>requests.some(r=>r.action==='analytics/corrections'&&r.restaurant_key==='a'&&r.start==='2026-11-01')).toBe(true);
 await expect(page.getByRole('tab',{name:'Устранение'})).toHaveAttribute('aria-selected','true');
 await expect(page.getByText('Проверить маркировку',{exact:true})).toBeVisible();
});
test('analytics keeps restricted menu entries hidden and represents missing data explicitly',async({page})=>{
 await open(page,{empty:true});await page.locator('aside #analytics').click();
 await expect(page.locator('aside #receipts')).toBeHidden();await expect(page.locator('aside #templates')).toBeHidden();
 await expect(page.getByText('Нет оценок за доступные периоды.',{exact:true})).toBeVisible();
 await page.getByRole('tab',{name:'Сравнение'}).click();
 await expect(page.getByRole('tabpanel',{name:'Сравнение'}).getByText('Нет доступных ресторанов.',{exact:true})).toBeVisible();
});

test('leaving analytics discards a pending previous-period response',async({page})=>{
 const {requests,releasePrior}=await open(page,{delayPrior:true});
 await page.locator('aside #analytics').click();
 await expect.poll(()=>requests.some(r=>r.action==='analytics/trends'&&r.start==='2026-10-02')).toBe(true);
 await page.locator('aside #home').click();
 releasePrior();
 await expect(page.locator('#analyticsPanel')).toBeHidden();
 await expect(page.locator('#analyticsResults')).toBeEmpty();
 await page.locator('aside #analytics').click();
 await expect(page.getByRole('img',{name:/Динамика/})).toBeVisible();
});
