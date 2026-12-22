const {test,expect}=require('@playwright/test');
async function open(page,{editable=true,beforeRespond=async()=>{}}={}){
 await page.addInitScript(()=>sessionStorage.setItem('wokker_schedule_session','test-only-token'));
 let saves=[];
 await page.route('**/api/schedule/**',async route=>{
  const body=route.request().postDataJSON(),path=new URL(route.request().url()).pathname;
  expect(route.request().headers().authorization).toBe('Bearer test-only-token');
  const start=body.monday||'2026-12-07';
  const date=i=>{const d=new Date(start+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+i);return d.toISOString().slice(0,10)};
  const days=Array.from({length:7},(_,i)=>({date:date(i),revision:0,shifts:[],can_edit:editable,open:600,close:1380,forecast:{available:[1,2,3],hours:Array(24).fill(12500)}}));
  for(const s of saves){const d=days.find(d=>d.date===s.date);if(d){d.shifts=s.shifts;d.revision=1}}
  let data;
  if(path.endsWith('/overview'))data={can_edit:editable,restaurants:[{key:'a',name:'Астана A1',status:'in_progress',saved_days:saves.length,warning_count:0,days:days.map(d=>({date:d.date,saved:d.revision>0,has_warnings:false}))},{key:'b',name:'Астана A2',status:'not_created',saved_days:0,warning_count:0,days:[]}]};
  else if(path.endsWith('/week'))data={can_edit:editable,roles:[{id:1,name:'Холодный цех',minimum_present:1}],employees:[{user_id:5,role_id:1,full_name:'Тестовый сотрудник'}],days,warnings:[],summary:{budget:180000,scheduled_cost:5200,scheduled_percent:0.52,difference:-174800}};
  else if(path.endsWith('/day/save')){saves.push(body);data={revision:1,shifts:body.shifts}}
  else return route.fulfill({status:404,json:{error:'Unexpected API'}});
  const override=await beforeRespond(path,body,data);
  if(override)return route.fulfill(override);
  return route.fulfill({json:{success:true,data}});
 });
 await page.goto('/schedule.html');
 await expect(page.locator('#workspace')).toBeVisible();
 await expect(page.locator('#grid')).toContainText('Холодный цех');
 return saves;
}
test('manual required-role assignment, save and weekly payroll report',async({page})=>{
 await page.setViewportSize({width:1440,height:900});
 const saves=await open(page);
 await page.screenshot({path:test.info().outputPath('schedule-desktop.png'),fullPage:true});
 await expect(page.locator('.hour-value').first()).toHaveText(/12\s500 ₽/);
 await page.locator('.gap-bar').click();
 await expect(page.locator('#shift-dialog')).toBeVisible();
 await page.locator('#shift-form button[type=submit]').click();
 await expect(page.locator('.shift-bar')).toHaveCount(1);
 await expect(page.locator('.gap-bar')).toHaveCount(0);
 await page.locator('#save').click();
 await expect(page.locator('#report-dialog')).toBeVisible();
 await expect(page.locator('#report-title')).toContainText('ФОТ за неделю');
 await page.screenshot({path:test.info().outputPath('schedule-weekly-fot.png'),fullPage:true});
 expect(saves).toHaveLength(1);
 expect(saves[0].shifts).toEqual([{employee_id:5,role_id:1,start:600,end:1380,breaks:[]}]);
});
test('week selector, restaurant switch and read-only access',async({page})=>{
 await open(page,{editable:false});
 await expect(page.locator('#add')).toBeDisabled();
 await expect(page.locator('#save')).toBeDisabled();
 const before=await page.locator('#period').inputValue();
 await page.locator('#next').click();
 await expect.poll(()=>page.locator('#period').inputValue()).not.toBe(before);
 await page.locator('.restaurant-select').filter({hasText:'Астана A2'}).click();
 await expect(page.locator('.restaurant.selected')).toContainText('Астана A2');
 await page.locator('#nav-staff').click();
 await expect(page.locator('#staff-list')).toContainText('Тестовый сотрудник');
});
test('mobile layout keeps horizontal schedule scrolling inside workspace',async({page})=>{
 await page.setViewportSize({width:390,height:844});
 await open(page);
 const size=await page.locator('#grid-scroll').evaluate(e=>({width:e.clientWidth,scroll:e.scrollWidth}));
 expect(size.scroll).toBeGreaterThan(size.width);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});


test('representative desktop matches the approved schedule structure',async({page})=>{
 await page.setViewportSize({width:1440,height:900});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_schedule_session','test-only-token'));
 const roles=[{id:1,name:'Управление',minimum_present:1},{id:2,name:'Горячий цех',minimum_present:1},{id:3,name:'Холодный цех',minimum_present:1},{id:4,name:'Касса',minimum_present:0},{id:5,name:'Сборка заказов',minimum_present:0}];
 const employees=[{user_id:11,role_id:1,full_name:'Иванов А.'},{user_id:12,role_id:2,full_name:'Петров К.'},{user_id:14,role_id:4,full_name:'Никитина Е.'},{user_id:15,role_id:5,full_name:'Орлов А.'}];
 const shifts=[{employee_id:11,role_id:1,start:600,end:1380,breaks:[]},{employee_id:12,role_id:2,start:600,end:1320,breaks:[]},{employee_id:14,role_id:4,start:720,end:1260,breaks:[]},{employee_id:15,role_id:5,start:720,end:960,breaks:[]}];
 await page.route('**/api/schedule/**',async route=>{
  const body=route.request().postDataJSON(),path=new URL(route.request().url()).pathname;
  const monday=body.monday;
  const dates=Array.from({length:7},(_,i)=>{const d=new Date(monday+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+i);return d.toISOString().slice(0,10)});
  const days=dates.map((date,i)=>({date,revision:i<3?1:0,shifts,can_edit:true,open:600,close:1380,forecast:{available:[1,2,3],hours:Array.from({length:24},(_,j)=>[52000,68000,84000,97000,112000,118000,124000,136000,134000,118000,96000,92000,82000][j-10]??null)}}));
  const warnings=[{code:'required_coverage',date:dates[3],role_id:3,start:600,end:1380,missing:1},{code:'weekly_fot_overrun',amount:5400}];
  const fot={budget:162000,scheduled_cost:167400,difference:5400,scheduled_percent:18.6,complete:false};
  const restaurants=Array.from({length:6},(_,i)=>({key:String(i+1),name:'Астана A'+(i+1),status:i<2||i===3?'ready':i===2?'needs_attention':i===4?'in_progress':'not_created',saved_days:i<2||i===3?7:i===2?3:i===4?2:0,days:days.map(d=>({date:d.date,saved:d.revision>0,has_warnings:false})),warning_count:i===2?2:0,warnings:i===2?warnings:[],fot}));
  return route.fulfill({json:{success:true,data:path.endsWith('/overview')?{can_edit:true,restaurants}:{can_edit:true,roles,employees,days,warnings,summary:fot}}});
 });
 await page.goto('/schedule.html');
 await expect(page.locator('#grid')).toContainText('Холодный цех');
 await page.locator('.restaurant-select').filter({hasText:'Астана A3'}).click();
 await expect(page.locator('.restaurant.selected')).toContainText('Астана A3');
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 await page.locator('.day').nth(3).click();
 await expect(page.locator('.shift-bar')).toHaveCount(4);
 await expect(page.locator('.gap-bar')).toHaveCount(2);
 const forecast=await page.locator('.forecast-scroll').boundingBox(),toolbar=await page.locator('.toolbar').boundingBox();
 expect(forecast.y+forecast.height).toBeLessThanOrEqual(toolbar.y);
 const first=await page.locator('.hour-value').first().boundingBox(),header=await page.locator('.hour-label').first().boundingBox();
 expect(Math.abs(first.x-header.x)).toBeLessThan(1.5);
 expect(Math.abs(first.width-header.width)).toBeLessThan(1.5);
 await expect(page.locator('.forecast-sum').first()).toHaveText(/52\s000 ₽/);
 await expect(page.locator('.forecast-sum').nth(7)).toHaveText(/136\s000 ₽/);
 await expect(page.locator('#period-label')).toHaveText(/^\d{2}\.\d{2} – \d{2}\.\d{2}\.\d{2}$/);
 await expect(page.locator('.restaurant.selected .restaurant-progress')).toHaveText('3/7');
 const sizes=await page.locator('#grid-scroll').evaluate(e=>({width:e.clientWidth,scroll:e.scrollWidth}));
 expect(sizes.scroll).toBeLessThanOrEqual(sizes.width+1);
 const clipped=await page.locator('.forecast-sum').evaluateAll(nodes=>nodes.some(n=>n.getBoundingClientRect().width>n.parentElement.clientWidth));
 expect(clipped).toBe(false);
 await page.screenshot({path:test.info().outputPath('schedule-representative-desktop.png'),fullPage:true});
 await page.getByRole('button',{name:'Замечания: Астана A3'}).click();
 await expect(page.locator('#report-dialog')).toContainText('Холодный цех');
 await expect(page.locator('#report-dialog')).toContainText(/5\s400 ₽/);
 await page.screenshot({path:test.info().outputPath('schedule-representative-warnings.png'),fullPage:true});
});

test('reopened restaurant recovers after a stuck read, and saves FOT with only directory hours',async({page})=>{
 await page.addInitScript(()=>sessionStorage.setItem('wokker_schedule_session','test-only-token'));
 const restaurants=[{key:'a',name:'А1'},{key:'b',name:'Белая Дача тест'}].map(r=>({...r,status:'not_created',saved_days:0,warning_count:0,days:[]}));
 let delayed=false,unblock,started,settingsBody;
 const blocked=new Promise(resolve=>unblock=resolve);
 const requestStarted=new Promise(resolve=>started=resolve);
 await page.route('**/api/schedule/**',async route=>{
  const body=route.request().postDataJSON(), path=new URL(route.request().url()).pathname;
  let data;
  if(path.endsWith('/overview'))data={can_edit:true,can_configure:true,restaurants};
  else if(path.endsWith('/week')){
   if(body.restaurant_key==='b'&&!delayed){delayed=true;started();await blocked;return route.abort().catch(()=>{});}
   const days=Array.from({length:7},(_,i)=>{
    const d=new Date(body.monday+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+i);
    return {date:d.toISOString().slice(0,10),revision:0,shifts:[],can_edit:true,open:660,close:1260,hours_source:'directory',forecast:{available:[],hours:Array(24).fill(null)}};
   });
   data={can_edit:true,roles:[{id:1,name:'Управляющий смены',minimum_present:1}],employees:[{user_id:5,role_id:1,full_name:'Тестовый сотрудник'}],days,warnings:[]};
  }
  else if(path.endsWith('/settings'))data={company_revision:0,roles:[{position_id:1,name:'Управляющий смены',hourly_rate:'450.00',min_shift_minutes:360,max_shift_minutes:720,minimum_present:1}],restaurant:{revision:0,fot_percent:18,hours:[]}};
  else if(path.endsWith('/settings/restaurant/save')){settingsBody=body;data={revision:1}}
  else return route.fulfill({status:404,json:{error:'Unexpected API'}});
  return route.fulfill({json:{success:true,data}});
 });
 try{
  await page.goto('/schedule.html');
  await expect(page.locator('#grid')).toContainText('Часы работы взяты');
  await page.clock.install();
  const restaurant=page.getByRole('button',{name:/Белая Дача тест/});
  await restaurant.click();
  await requestStarted;
  await page.clock.fastForward(12001);
  await expect(page.locator('#message')).toHaveText('Сервер не ответил вовремя. Повторите попытку.');
  await expect(page.locator('#nav-staff')).toBeEnabled();
  await expect(page.locator('.restaurant.selected')).toContainText('А1');
  await restaurant.click();
  await expect(page.locator('.restaurant.selected')).toContainText('Белая Дача тест');
  await page.locator('#nav-staff').click();
  await expect(page.locator('#staff-list')).toContainText('Тестовый сотрудник');
  await page.locator('#nav-settings').click();
  await expect(page.locator('#settings-content form').first().locator('input').first()).toHaveValue('450.00');
  await expect(page.locator('#settings-content form').nth(1).locator('input')).toHaveCount(1);
  await page.getByRole('button',{name:'Сохранить ресторан'}).click();
  await expect(page.locator('#message')).toHaveText('Настройки ресторана сохранены');
  expect(settingsBody).toEqual({restaurant_key:'b',revision:0,fot_percent:'18'});
 }finally{unblock();}
});


test('historical day retains saved shifts and distinguishes unknown hours from absence',async({page})=>{
 await open(page,{beforeRespond:async(path,body,data)=>{
  if(!path.endsWith('/week'))return;
  const monday=data.days[0],tuesday=data.days[1];
  Object.assign(monday,{revision:1,shifts:[{employee_id:5,role_id:1,start:570,end:1350,breaks:[]}],open:600,close:1320,shift_open:570,shift_close:1350,hours_source:'directory_history'});
  Object.assign(tuesday,{revision:1,shifts:[{employee_id:5,role_id:1,start:570,end:1350,breaks:[]}],open:570,close:1350,shift_open:570,shift_close:1350,hours_source:'review',hours_conflict:true,can_edit:false});
 }});
 await page.locator('.day').first().click();
 await expect(page.locator('#grid')).toContainText('Для прошедшего дня используется текущий режим работы');
 await expect(page.locator('.shift-bar')).toHaveText(/09:30.*22:30/);
 await expect(page.locator('#save')).toBeEnabled();
 await page.locator('.day').nth(1).click();
 await expect(page.locator('.shift-bar')).toHaveText(/09:30.*22:30/);
 await expect(page.locator('#grid')).toContainText('День доступен для просмотра');
 await expect(page.locator('#save')).toBeDisabled();
 await expect(page.locator('.gap-bar')).toHaveCount(0);
 await expect(page.locator('#forecast-scroll')).toBeHidden();
});


test('restaurant switches paint before full overview and ignore old session errors',async({page})=>{
 let switching=false,summaries=0,releaseOld;
 const oldGate=new Promise(r=>releaseOld=r);
 await open(page,{beforeRespond:async(path,body,data)=>{
  if(!switching)return;
  if(path.endsWith('/week')&&body.navigation){
   data.restaurant={key:body.restaurant_key};
   data.navigation={can_configure:true,restaurants:[{key:'a',name:'Астана A1',saved_days:0},{key:'b',name:'Астана A2',saved_days:0}]};
   data.roles[0].name='Результат '+body.restaurant_key;
  }
  if(path.endsWith('/overview')&&++summaries===1){await oldGate;return {status:401,json:{error:'Истёк старый ответ'}}}
 }});
 await page.locator('.day').nth(1).click();
 const date=await page.locator('.day.selected').textContent();
 switching=true;
 try{
  await page.locator('.restaurant-select').filter({hasText:'Астана A2'}).click();
  await expect(page.locator('.restaurant.selected')).toContainText('Астана A2');
  await expect(page.locator('#grid')).toContainText('Результат b');
  await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
  await expect(page.locator('.restaurant.selected')).toContainText('Сводка обновляется');
  await expect(page.locator('.day.selected')).toHaveText(date);
  await expect.poll(()=>summaries).toBe(1);
  await page.locator('.restaurant-select').filter({hasText:'Астана A1'}).click();
  await expect(page.locator('.restaurant.selected')).toContainText('Астана A1');
  await expect(page.locator('#grid')).toContainText('Результат a');
  await expect(page.locator('#grid')).not.toContainText('Результат b');
  await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
  expect(summaries).toBe(1);
 }finally{releaseOld();}
 await expect.poll(()=>summaries).toBe(2);
 await expect(page.locator('.restaurant.selected')).toContainText('Астана A1');
 await expect(page.locator('.restaurant.selected')).not.toContainText('Сводка обновляется');
 await expect(page.locator('#grid')).toContainText('Результат a');
 await expect(page.locator('#message')).toBeHidden();
 await expect(page.locator('#login')).toBeHidden();
});

test('fresh summary revocation clears a previously opened restaurant safely',async({page})=>{
 let switching=false,release,started=false;
 const gate=new Promise(r=>release=r);
 await open(page,{beforeRespond:async(path,body,data)=>{
  if(!switching)return;
  if(path.endsWith('/week')&&body.navigation){
   data.restaurant={key:body.restaurant_key};
   data.navigation={can_configure:true,restaurants:[{key:'a',name:'Астана A1',saved_days:0},{key:'b',name:'Астана A2',saved_days:0}]};
   data.roles[0].name='Результат b';
  }
  if(path.endsWith('/overview')){started=true;await gate;data.restaurants=data.restaurants.filter(r=>r.key!=='b')}
 }});
 switching=true;
 try{
  await page.locator('.restaurant-select').filter({hasText:'Астана A2'}).click();
  await expect(page.locator('#grid')).toContainText('Результат b');
  await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
  await expect.poll(()=>started).toBe(true);
 }finally{release();}
 await expect(page.locator('.restaurant.selected')).toHaveCount(0);
 await expect(page.locator('#grid')).not.toContainText('Результат b');
 await expect(page.locator('#add')).toBeDisabled();
 await expect(page.locator('#save')).toBeDisabled();
 await expect(page.getByRole('button',{name:'Обновить расписание'})).toBeVisible();
 await expect(page.locator('#message')).toHaveText('Ресторан больше недоступен.');
});

for(const scenario of ['removed','week-error'])test('restaurant switch respects fresh access: '+scenario,async({page})=>{
 let switching=false;const weekKeys=[];
 await open(page,{beforeRespond:async(path,body,data)=>{
  if(!switching)return;
  if(path.endsWith('/overview')&&scenario==='removed')
   data.restaurants=data.restaurants.filter(r=>r.key!=='b');
  if(path.endsWith('/week')){
   weekKeys.push(body.restaurant_key);
   if(body.restaurant_key==='b'){
    if(scenario==='week-error')return {status:403,json:{error:'Ресторан недоступен'}};
    data.roles[0].name='Чужой результат B';
   }
  }
 }});
 switching=true;
 await page.locator('.restaurant-select').filter({hasText:'Астана A2'}).click();
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 await expect(page.locator('#grid')).not.toContainText('Чужой результат B');
 if(scenario==='removed'){
  await expect(page.locator('.restaurant.selected')).toContainText('Астана A1');
  await expect(page.locator('.restaurant-select').filter({hasText:'Астана A2'})).toHaveCount(0);
  await expect(page.locator('#message')).toBeHidden();
  expect(weekKeys).toEqual(['b','a']);
 }else{
  await expect(page.locator('.restaurant.selected')).toHaveCount(0);
  await expect(page.locator('#grid')).not.toContainText('Холодный цех');
  await expect(page.getByRole('button',{name:'Обновить расписание'})).toBeVisible();
  await expect(page.locator('#message')).toHaveText('Ресторан недоступен');
  expect(weekKeys).toEqual(['b']);
 }
});
