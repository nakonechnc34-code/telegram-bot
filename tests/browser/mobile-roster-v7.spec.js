
const {test,expect,devices}=require('@playwright/test');
const path=require('node:path');
const {defaultBrowserType,...phone}=devices['iPhone 13'];
test.use(phone);
const api='/api/portal/employee/mobile/team-schedule-v7';
for(const role of ['territory_manager','manager','owner'])test('V7: '+role+' roster and diagnostic grant' ,async({page})=>{
  const single=role==='manager', owner=role==='owner';
  const calls=[],reports=[];
  let stale=false;
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.resolve(__dirname,'../../frontend/portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{
    workdesk_role:role,connected_modules:{staff:'/employer',team_schedule_v7:api,
      ...(single?{team_schedule_v7_single_restaurant:true}:{})}
  }}));
  await page.route('**/api/portal/employee/**',r=>r.fulfill({json:{}}));
  await page.route('**/api/portal/employee/mobile/team-schedule',r=>{
    reports.push(r.request().postDataJSON());
    return r.fulfill({json:{state:"unavailable",mapping_window:{valid_from:"2026-12-20",valid_until:"2026-12-27",state:"current"}}});
  });
  await page.route('**'+api,r=>{
    const body=r.request().postDataJSON();calls.push(body);
    const summary={key:'alpha',name:'Альфа',planned_count:2,confirmed_count:single?null:1,
      attendance_state:single?'plan_only':'partial',observed_at:single?null:new Date(Date.now()-(stale?301000:0)).toISOString()};
    const result={date:body.date,today:new Date().toISOString().slice(0,10),...(owner?{attendance_cache_coverage_allowed:true}:{})};
    if(single||body.restaurant)return r.fulfill({json:{...result,restaurant_key:'alpha',
      ...(single?{scope:'own'}:{}),summary,shifts:[{employee:'Сотрудник А',position:'Повар',start:540,end:1260}],
      attendance:single?{state:'unavailable'}:{state:'ready',events:[{kind:'planned',shift_indexes:[0],arrived_minute:541}]}}});
    return r.fulfill({json:{...result,restaurants:[summary,{...summary,key:'beta',name:'Бета',confirmed_count:null,attendance_state:'unavailable',observed_at:null}]}});
  });
  await page.goto('/mobile');
  await page.locator('[data-module="team-schedule"]').click();
  const panel=page.getByRole('dialog',{name:'Wokker расписание'});
  await expect(panel).toBeVisible();
  const heading=panel.getByRole("heading",{name:"Wokker расписание"});
  await expect(heading).toBeVisible();
  await expect(heading).toHaveCSS("font-weight","700");
  await expect(heading).toHaveCSS('letter-spacing', /^(normal|0px)$/);
  const picker=panel.locator(".v7-picker");
  const calendarIcon=picker.locator("svg path");
  await expect(calendarIcon).toBeVisible();
  await expect(calendarIcon).toHaveCSS("fill","none");
  await expect(calendarIcon).toHaveCSS("stroke","rgb(177, 29, 53)");
  await expect(picker.locator(".v7-calendar-chevron")).toHaveCount(0);
  await expect(picker.getByLabel("Выбрать дату")).toHaveAttribute("type","date");
  await expect(panel.getByRole("button",{name:"Следующий день"})).toBeVisible();
  if(!single){
    await expect(panel.getByText('Бета')).toBeVisible();
    await expect(panel.getByText(/Не менее 1 подтверждено/)).toBeVisible();
    await expect(panel.getByText(/— \/ 2/)).toBeVisible();
    if(owner){
      await panel.getByText("Диагностика iiko",{exact:true}).click();
      await expect(panel.getByRole("button",{name:"Проверить сохранённые явки"})).toBeVisible();
    }else await expect(panel.getByText("Диагностика iiko",{exact:true})).toHaveCount(0);
    expect(reports).toEqual([]);
    await panel.getByRole('button',{name:/Альфа/}).click();
  }
  await expect(panel.getByText('Сотрудник А')).toBeVisible();
  await expect(panel.getByText('09:00–21:00')).toBeVisible();
  await expect(panel.getByText('Вне расписания')).toHaveCount(0);
  if(owner){
    expect(reports).toEqual([]);
    await panel.getByText("Диагностика iiko",{exact:true}).click();
    await panel.getByRole("button",{name:"Проверить сохранённые явки"}).click();
    await expect(panel.getByText(/Базовая карта: 2026-12-20 — 2026-12-27/)).toBeVisible();
    expect(reports).toEqual([{cache_coverage:true}]);
  }else await expect(panel.getByText("Диагностика iiko",{exact:true})).toHaveCount(0);
  if(single){
    await expect(panel.getByText(/Мой ресторан/)).toBeVisible();
    await expect(panel.getByText(/Приход/)).toHaveCount(0);
    expect(calls).toHaveLength(1);
    expect(calls[0].plan_only).toBe(true);
    expect(calls[0].restaurant).toBeUndefined();
  }else{
    await expect(panel.getByText('Приход 09:01')).toBeVisible();
    expect(calls).toHaveLength(2);
  }
  await panel.getByRole('button',{name:'Предыдущий день'}).click();
  await expect(panel.getByText('Сотрудник А')).toBeVisible();
  expect(calls).toHaveLength(single?2:3);
  const dateInput=picker.getByLabel("Выбрать дату");
  const initialDate=calls[0].date;
  await dateInput.fill(initialDate);
  await expect.poll(()=>calls.at(-1).date).toBe(initialDate);
  await expect(panel.getByText("Сотрудник А")).toBeVisible();
  await panel.getByRole('button',{name:'Назад',exact:true}).click();
  if(single)await expect(panel).toHaveCount(0);
  else await expect(panel.getByText('Бета')).toBeVisible();
  if(owner){
    stale=true;
    await panel.getByRole('button',{name:/Альфа/}).click();
    await expect(panel.getByText('Снимок явок устарел')).toBeVisible();
    await expect(panel.getByText('Диагностика iiko',{exact:true})).toBeVisible();
    expect(reports).toEqual([{cache_coverage:true}]);
  }
});


test('V7: confirmed actual arrivals stay visible without a published plan',async({page})=>{
  const calls=[];
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.resolve(__dirname,'../../frontend/portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{
    workdesk_role:'territory_manager',connected_modules:{staff:'/employer',team_schedule_v7:api}
  }}));
  await page.route('**/api/portal/employee/**',r=>r.fulfill({json:{}}));
  await page.route('**'+api,r=>{
    const body=r.request().postDataJSON();calls.push(body);
    const fresh=body.date===calls[0].date;
    const summary={key:'alpha',name:'Альфа',planned_count:null,confirmed_count:null,
      attendance_state:fresh?'partial':'unavailable',observed_at:fresh?new Date().toISOString():null,
      ...(fresh?{confirmed_actual_count:2}:{})};
    const result={date:body.date,today:calls[0].date};
    if(body.restaurant)return r.fulfill({json:{...result,restaurant_key:'alpha',summary,shifts:null,
      attendance:fresh?{state:'ready',mapped_only:true,events:[
        {kind:'actual_only',name:'Сотрудник А',position:'Повар',arrived_minute:541},
        {kind:'actual_only',name:'Сотрудник Б',position:'Кассир',arrived_minute:550}
      ]}:{state:'unavailable'}}});
    return r.fulfill({json:{...result,restaurants:[summary,{key:'beta',name:'Бета',planned_count:null,
      confirmed_count:null,attendance_state:'unavailable',observed_at:null}]}});
  });
  await page.goto('/mobile');
  await page.locator('[data-module="team-schedule"]').click();
  const panel=page.getByRole('dialog',{name:'Wokker расписание'});
  const alpha=panel.getByRole('button',{name:/Альфа/});
  await expect(alpha.getByText(/2 \/ —/)).toBeVisible();
  await expect(alpha.getByText(/Не менее 2 подтверждено без расписания/)).toBeVisible();
  await expect(alpha.locator('progress')).toHaveCount(0);
  await expect(panel.getByRole('button',{name:/Бета/}).getByText(/— \/ —/)).toBeVisible();
  await alpha.click();
  await expect(panel.getByText('2 с подтверждённой явкой')).toBeVisible();
  await expect(panel.getByText('Расписание не опубликовано')).toBeVisible();
  const actual=panel.locator('details').filter({hasText:'Подтверждённые явки без расписания'});
  await expect(actual).toHaveAttribute('open','');
  await expect(actual.getByText('Сотрудник А')).toBeVisible();
  await expect(actual.getByText('Приход 09:01')).toBeVisible();
  await expect(actual.getByText('Сотрудник Б')).toBeVisible();
  await expect(actual.getByText('Приход 09:10')).toBeVisible();
  await expect(panel.getByText('Диагностика iiko',{exact:true})).toHaveCount(0);
  await panel.getByRole('button',{name:'Предыдущий день'}).click();
  await expect(panel.getByText('Сотрудник А')).toHaveCount(0);
  await expect(panel.getByText('Сотрудник Б')).toHaveCount(0);
  await expect(panel.getByText(/2 с подтверждённой явкой/)).toHaveCount(0);
  await expect(panel.getByText('Явки пока недоступны')).toBeVisible();
  expect(calls).toHaveLength(3);
});
