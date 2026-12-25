const {test, expect, devices}=require('@playwright/test');
const fs=require('node:fs');
const path=require('node:path');
const frontend=path.resolve(__dirname,'../../frontend');
const {defaultBrowserType, ...phone}=devices['iPhone 13'];
test.use(phone);
test('five workspaces use the mobile shell, not the legacy employee app',async ({page})=>{
  const legacy=[];
  page.on('request',r=>{if(new URL(r.url()).pathname==='/employer')legacy.push(r.url());});
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.join(frontend,'portal-mobile.html')}));
  await page.route(url=>/^\/mobile\/(team|news|standards|directory|profile)$/.test(url.pathname),
    r=>r.fulfill({path:path.join(frontend,'portal-staff-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{workdesk_role:'hr',connected_modules:{staff:'/employer'}}}));
  await page.route('**/api/portal/employee/workdesk',r=>r.fulfill({json:{profile:true,can_see_team:true,personal:{approved_minutes:4320,shift:{date:'2026-12-15',start:600,end:1320,restaurant:'Точка А'}}}}));
  await page.route('**/api/portal/employee/mobile/*',r=>{
    const v=new URL(r.request().url()).pathname.split('/').pop(), body=r.request().postDataJSON();
    const data={
      team:body.id?{item:{user_id:1,full_name:'Тестовая запись',position:'Тестовая должность',
        restaurant_name:'Точка А',phone:'+70000000000'}}:{items:[
          {user_id:1,full_name:'Тестовая запись',position:'Тестовая должность',restaurant_name:'Точка А',restaurant_key:'a'},
          {user_id:2,full_name:'Другая запись',position:'Другой отдел',restaurant_name:'Точка Б',restaurant_key:'b'}]},
      news:body.id?{item:{id:1,title:'Новости теста',body:'<p>Тестовая публикация</p><script>window.__bad=1</script>',
        created_at:'2026-12-10'}}:{items:[{id:1,title:'Новости теста',created_at:'2026-12-10'}]},
      standards:body.id===2?{item:{id:2,title:'Текстовый стандарт',content_type:'text',body:'<p>Порядок действий</p>'}}
        :body.id?{item:{id:1,title:'Рабочая инструкция',file_url:'/api/portal/employee/media/standard-file/1',
          content_type:'table',content_data:{headers:['Пункт'],rows:[['Проверить']]}}}
        :{items:[{id:1,title:'Рабочая инструкция',number:'S-1',group_name:'Кухня'},
          {id:2,title:'Текстовый стандарт',number:'T-2',group_name:'Зал'}]},
      directory:{items:[{key:'a',name:'Точка А',address:'Тестовый адрес',phone:'+70000000000'}]},
      profile:{profile:{full_name:'Моя запись',position:'Тестовая должность',restaurant:'Точка А'}},
    };
    return r.fulfill({json:data[v]});
  });
  const dock=()=>page.getByRole('navigation');
  await page.goto('/mobile');
  await page.getByRole('link',{name:/Моя команда/}).click();
  await expect(page).toHaveURL(/\/mobile\/team$/);
  await page.getByRole('combobox',{name:'Ресторан',exact:true}).selectOption('a');
  await expect(page.getByText('Другая запись')).toHaveCount(0);
  await page.getByRole('button',{name:/Тестовая запись/}).click();
  const dialog=page.getByRole('dialog',{name:'Карточка сотрудника'});
  await expect(dialog.getByRole('link',{name:'+70000000000'})).toHaveAttribute('href','tel:+70000000000');
  const box=await dialog.boundingBox();
  expect(Math.abs(box.y+box.height/2-(await page.evaluate(()=>innerHeight))/2)).toBeLessThan(9);
  await dialog.getByRole('button',{name:'Закрыть'}).click();
  await dock().getByRole('link',{name:'Главная'}).click();
  await expect(page.getByRole('button',{name:/Новости теста/})).toBeDisabled();
  // Existing workspaces still preserve their own ACLs when reached separately.
  await page.goto('/mobile/news#record-1');
  await expect(page.getByText('Тестовая публикация',{exact:true})).toBeVisible();
  expect(await page.evaluate(()=>window.__bad)).toBeUndefined();
  await page.getByRole('link',{name:/К новостям/}).click();
  await expect(page.getByRole('heading',{name:/10 декабря 2026/})).toBeVisible();
  await dock().getByRole('link',{name:'Главная'}).click();
  await expect(page.getByRole('button',{name:/Библиотека стандартов/})).toBeDisabled();
  await page.goto('/mobile/standards');
  await page.getByRole('searchbox').fill('S-1');
  await page.getByRole('button',{name:/Рабочая инструкция/}).click();
  await expect(page.getByRole('table').getByText('Проверить')).toBeVisible();
  await expect(page.getByRole('link',{name:/Скачать документ/})).toHaveAttribute('href','/api/portal/employee/media/standard-file/1');
  await page.getByRole('link',{name:/К стандартам/}).click();
  await page.getByRole('searchbox').fill('T-2');
  await page.getByRole('button',{name:/Текстовый стандарт/}).click();
  await expect(page.getByText('Порядок действий',{exact:true})).toBeVisible();
  await dock().getByRole('link',{name:'Рестораны'}).click();
  await page.getByRole('searchbox').fill('Тестовый');
  await page.getByRole('button',{name:/Точка А/}).click();
  const sheet=page.getByRole('dialog',{name:'Точка А'});
  await expect(sheet.getByRole('link',{name:'Позвонить'})).toHaveAttribute('href','tel:+70000000000');
  await expect(sheet.getByRole('link',{name:'В Яндекс Картах'})).toBeVisible();
  await sheet.getByRole('button',{name:'Закрыть'}).click();
  await dock().getByRole('link',{name:'Профиль'}).click();
  await expect(page.getByRole('heading',{name:'Личный кабинет'})).toBeVisible();
  await expect(page.getByText('Моя запись',{exact:true})).toBeVisible();
  await expect(page.getByText('72 ч 0 мин',{exact:true})).toBeVisible();
  await expect(page.getByText(/10:00–22:00/)).toBeVisible();
  await expect(page.getByRole('button',{name:'Выйти из Wokker'})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(legacy).toEqual([]);
});


async function teamRosterFixture(page, allowed = true, attendance = null, longRosterName = null, history = null, today = '2026-12-25', denyPrevious = false, noPlan = [], splitDay = false, diagnostic = null) {
  const api='/api/portal/employee/mobile/team-schedule';
  const calls=[];
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.join(frontend,'portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{
    workdesk_role:allowed?'territory_manager':'employee', position:allowed?'Территориальный управляющий':'Повар',
    connected_modules:{staff:'/employer', ...(allowed?{team_schedule:api}:{})}
  }}));
  await page.route('**'+api,async r=>{
    const body=r.request().postDataJSON();calls.push(body);
    if(!body.restaurant) return r.fulfill({json:{restaurants:[
      {key:'alpha',name:'Метрополис'},{key:'beta',name:'Город Лефортово'}
    ]}});
    if(denyPrevious && body.week==='previous') return r.fulfill({status:403,json:{error:'forbidden'}});
    const first=body.week==='next'?28:body.week==='previous'?14:21;
    const currentAttendance = typeof attendance === "function" && !body.attendance_date && !body.plan_only && !body.snapshot_day_only
      ? await attendance(body) : attendance;
    const days=Array.from({length:7},(_,i)=>{
      const date=new Date(Date.UTC(2026,11,first+i)).toISOString().slice(0,10);
      let shifts=null;
      if(i===2)shifts=[];
      if(i===4||i===0||(history&&(i===3||i===6)))shifts=[
        {employee:longRosterName??'Анна К.',position:longRosterName?'Управляющий ресторанной сменой':'Управляющий смены',start:540,end:1260},
        {employee:'Никита М.',position:'Повар горячего цеха',start:540,end:1080},
        {employee:'Лена Р.',position:'Повар холодного цеха',start:600,end:1200},
        {employee:'Максим С.',position:'Кассир',start:720,end:1320},
      ];
      if(splitDay && shifts?.length) shifts.push({...shifts[1], start:1100, end:1200});
      if(noPlan.includes(date))shifts=null;
      return {date,shifts,...(currentAttendance&&!body.attendance_date&&!body.plan_only&&!body.snapshot_day_only?{attendance:currentAttendance}: {}),
        ...(diagnostic && date === today && !body.plan_only ? diagnostic : {})};
    });
    if(body.attendance_date && history){
      const day=days.find(day=>day.date===body.attendance_date);
      if(day) day.attendance=await history(body);
    }
    const restaurant=body.restaurant==='alpha'?'Метрополис':'Город Лефортово';
    if(body.snapshot_day_only) return r.fulfill({json:{restaurant,restaurant_key:body.restaurant,today,day:days.find(d=>d.date===today),
      ...(history?{history_available:true}:{}), ...(attendance?{attendance_refresh_available:true}:{})}});
    return r.fulfill({json:{restaurant,
      today,days,...(history&&body.week!=='next'&&!body.attendance_date?{history_available:true}:{}),
      ...(body.plan_only && attendance ? {attendance_available:true} : {})}});
  });
  return calls;
}

const ledgerFactTime = (scope, label) => scope.getByRole('group',{name:'Факт',exact:true})
  .getByRole('img',{name:label,exact:true});
const ledgerPlanRange = (scope, start, end) => scope.getByRole('group',{name:'План',exact:true})
  .filter({has:scope.page().getByRole('img',{name:'Приход: '+start,exact:true})})
  .filter({has:scope.page().getByRole('img',{name:'Уход: '+end,exact:true})}).first();

for(const width of [320,390])test('team roster displays only the selected day at '+width,async({page})=>{
  await page.setViewportSize({width,height:820});
  const calls=await teamRosterFixture(page);
  await page.goto('/mobile');
  const tile=page.getByRole('button',{name:'Расписание команды',exact:true});
  await expect(tile).toBeVisible();
  expect(calls).toEqual([]);
  await tile.focus();
  await tile.press('Enter');
  const dialog=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
  const title=dialog.getByRole('heading',{name:'Wokker Расписание',exact:true});
  const back=dialog.getByRole('button',{name:'На портал',exact:true});
  await expect(title).toBeVisible();
  await expect(back).toBeFocused();
  await expect(dialog.getByText('Рабочий портал',{exact:true})).toHaveCount(0);
  const [titleBox,backBox]=await Promise.all([title.boundingBox(),back.boundingBox()]);
  expect(titleBox.x+titleBox.width).toBeLessThan(backBox.x);
  expect(Math.abs(titleBox.y+titleBox.height/2-backBox.y-backBox.height/2)).toBeLessThan(2);
  const dates=dialog.getByRole('group',{name:'Дни недели'});
  const day=dates.getByRole('button');
  await expect(day).toHaveCount(7);
  await expect(day.nth(4)).toHaveAttribute('aria-pressed','true');
  await expect(day.nth(4)).toHaveAttribute('aria-current','date');
  const card=dialog.locator('.team-roster-card');
  await expect(dialog.getByRole('region',{name:/^Метрополис,/})).toBeVisible();
  const restaurant=dialog.getByRole('combobox',{name:'Ресторан',exact:true});
  await expect(restaurant).toBeVisible();
  const [weekBox,dateBox,restaurantBox,cardBox]=await Promise.all([
    dialog.locator('.team-roster-week').boundingBox(), dates.boundingBox(),
    restaurant.boundingBox(), card.boundingBox(),
  ]);
  expect(weekBox.y+weekBox.height).toBeLessThan(dateBox.y);
  expect(dateBox.y+dateBox.height).toBeLessThan(restaurantBox.y);
  expect(restaurantBox.y+restaurantBox.height).toBeLessThan(cardBox.y);
  expect(await restaurant.evaluate(el=>Boolean(
    el.closest('dialog').querySelector('.team-roster-strip')
      .compareDocumentPosition(el)&Node.DOCUMENT_POSITION_FOLLOWING
  ))).toBe(true);
  await expect(card.locator('li')).toHaveCount(4);
  await expect(card.getByText('Повар горячего цеха',{exact:true})).toBeVisible();
  await expect(ledgerPlanRange(card,'09:00','21:00')).toBeVisible();
  expect(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
  expect(await dates.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);

  await day.nth(4).focus();
  await page.keyboard.press('ArrowLeft');
  await expect(day.nth(3)).toBeFocused();
  await expect(day.nth(3)).toHaveAttribute('aria-pressed','true');
  await expect(card.getByText('Расписание на этот день пока недоступно.')).toBeVisible();
  await page.keyboard.press('ArrowLeft');
  await expect(card.getByText('На этот день смен нет.')).toBeVisible();
  await page.keyboard.press('End');
  await expect(day.nth(6)).toBeFocused();
  await page.keyboard.press('Home');
  await expect(day.first()).toBeFocused();
  await expect(card.locator('li')).toHaveCount(4);
  expect(calls.filter(call=>!call.attendance_date)).toEqual([{}, {restaurant:'alpha',week:'current',plan_only:true}]);

  await day.nth(4).click();
  await restaurant.selectOption('beta');
  await expect(dialog.getByRole('region',{name:/^Город Лефортово,/})).toBeVisible();
  await expect(day.nth(4)).toHaveAttribute('aria-pressed','true');
  const next=dialog.getByRole('button',{name:'Следующая неделя'});
  const prev=dialog.getByRole('button',{name:'Предыдущая неделя'});
  await expect(prev).toBeHidden();
  await next.click();
  await expect(next).toBeDisabled();
  await expect(day.first()).toHaveAttribute('aria-pressed','true');
  await expect(day.first()).toHaveAccessibleName(/28 декабря/);
  await expect(day.last()).toHaveAccessibleName(/3 января/);
  await prev.click();
  await expect(day.nth(4)).toHaveAttribute('aria-pressed','true');
  expect(calls.filter(call=>!call.attendance_date).slice(2)).toEqual([
    {restaurant:'beta',week:'current',plan_only:true},
    {restaurant:'beta',week:'next'},
    {restaurant:'beta',week:'current',plan_only:true},
  ]);
  await back.click();
  await expect(dialog).toHaveCount(0);
  await expect(page).toHaveURL(/\/mobile$/);
  await expect(tile).toBeFocused();
});


const rosterFixtureNow=Date.parse("2026-12-25T09:01:00Z");
const rosterFixtureFact={
  version:1,state:'ready',restaurant_key:'alpha',date:'2026-12-25',as_of:'2026-12-25T09:00:00Z',
  planned:[{shift_index:0,arrived_minute:542,closed_minute:600}],
  outside:[{name:'Рита С.',position:'Кассир',arrived_minute:603}],
};
for(const width of [320,390])test('team roster displays positive iiko facts only for today at '+width,async({page})=>{
  await page.setViewportSize({width,height:820});
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  await teamRosterFixture(page,true,rosterFixtureFact);
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
  const card=dialog.locator('.team-roster-card');
  await expect(ledgerPlanRange(card,'09:00','21:00')).toBeVisible();
  await expect(ledgerFactTime(card,'Приход: 09:02')).toBeVisible();
  await expect(ledgerFactTime(card,'Уход: 10:00')).toBeVisible();
  await expect(card.getByRole('heading',{name:'Вне графика'})).toBeVisible();
  await expect(card.getByText('Рита С.',{exact:true})).toBeVisible();
  await expect(ledgerFactTime(card,'Приход: 10:03')).toBeVisible();
  const attention=dialog.getByRole('button',{name:'Требуют внимания · 1'});
  await attention.focus(); await page.keyboard.press('Enter');
  await expect(attention).toHaveAttribute('aria-pressed','true');
  await expect(card.getByText('Анна К.',{exact:true})).toBeHidden();
  await expect(card.getByText('Рита С.',{exact:true})).toBeVisible();
  await dialog.getByRole('button',{name:'Все',exact:true}).click();
  await expect(card.getByText('Анна К.',{exact:true})).toBeVisible();
  await expect(card.getByText(/не пришёл|ушёл|опоздал/i)).toHaveCount(0);
  expect(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
  await dialog.getByRole('group',{name:'Дни недели'}).getByRole('button').first().click();
  await expect(card.getByRole('heading',{name:'Вне графика'})).toHaveCount(0);
  await expect(card.getByText('Данные о приходе пока недоступны.')).toHaveCount(0);
  await expect(ledgerFactTime(card,'Приход: 09:02')).toHaveCount(0);
  await expect(ledgerPlanRange(card,'09:00','21:00')).toBeVisible();
});

test('approved mobile ledger preserves a neutral filter when no exception was confirmed',async({page})=>{
  await page.setViewportSize({width:320,height:740});
  await page.addInitScript(ts=>{Date.now=()=>ts;},rosterFixtureNow);
  await teamRosterFixture(page,true,{...rosterFixtureFact,outside:[]});
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
  await expect(dialog.locator('header .roster-brand-emblem')).toBeVisible();
  await expect(dialog.getByRole('combobox',{name:'Ресторан',exact:true})).toBeVisible();
  await expect(dialog.locator('.roster-ledger-meta')).toContainText('Расписание и явки');
  await expect(dialog.locator('.roster-ledger-meta')).toContainText('iiko · 12:00');
  await expect(dialog.locator('.roster-ledger-metric b')).toHaveText(['4','1','0']);
  await expect(dialog.getByRole('button',{name:'Требуют внимания',exact:true})).toBeDisabled();
  await expect(dialog.getByRole('button',{name:'Все',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(dialog.getByText('Факт не подтверждён',{exact:true})).toHaveCount(0);
  expect(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
});

test('confirmed same-home attendance with an obsolete planned role stays separate from every shift',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.addInitScript(ts=>{Date.now=()=>ts;},rosterFixtureNow);
  await teamRosterFixture(page,true,{...rosterFixtureFact,mapped_only:true,planned:[],outside:[],
    unlinked:[{name:'Дежурный Пример',position:'Повар',arrived_minute:541,closed_minute:700}]});
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const card=page.locator('.team-roster-card');
  await expect(card.getByRole('heading',{name:'Явки без привязки к смене',exact:true})).toBeVisible();
  const loose=card.locator('li').filter({hasText:'Дежурный Пример'});
  await expect(loose).toHaveCount(1);
  await expect(ledgerFactTime(loose,'Приход: 09:01')).toBeVisible();
  await expect(ledgerFactTime(loose,'Уход: 11:40')).toBeVisible();
  await expect(loose.getByRole('group',{name:'План'}).getByRole('img',{name:'Приход: нет данных'})).toBeVisible();
  await expect(card.getByRole('heading',{name:'Вне графика'})).toHaveCount(0);
  await expect(ledgerFactTime(card,'Приход: 09:01')).toHaveCount(1);
});

test('two disjoint shifts show one confirmed daily attendance, not outside or unconfirmed',async({page})=>{
  const now=Date.parse('2026-12-25T18:01:00Z');
  await page.addInitScript(ts=>{Date.now=()=>ts;},now);
  await teamRosterFixture(page,true,{...rosterFixtureFact,mapped_only:true,
    as_of:'2026-12-25T18:00:00Z',planned:[],outside:[],
    split_day:[{shift_indexes:[1,4],arrived_minute:541,closed_minute:1190}]},
    null,null,'2026-12-25',false,[],true);
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const card=page.locator('.team-roster-card');
  const title=card.getByRole('heading',{name:'Явки за день · несколько смен',exact:true});
  await expect(title).toBeVisible();
  await expect(card.getByText('Явка за день приведена ниже',{exact:true})).toHaveCount(2);
  await expect(card.getByText('Факт не подтверждён',{exact:true})).toHaveCount(3);
  const daily=card.locator('li').filter({hasText:'Несколько плановых смен'});
  await expect(daily).toHaveCount(1);
  await expect(ledgerFactTime(daily,'Приход: 09:01')).toBeVisible();
  await expect(ledgerFactTime(daily,'Уход: 19:50')).toBeVisible();
  await card.getByRole('button',{name:'Требуют внимания · 3'}).click();
  await expect(title).toBeHidden();
  await expect(daily).toBeHidden();
  await card.getByRole('button',{name:'Все',exact:true}).click();
  await expect(title).toBeVisible();
});

for (const source of ['upstream','local_cache','shared_cache','waiting',null]) test('iiko details: '+source,async({page})=>{
  const now=Date.parse('2026-12-25T08:01:00Z');
  await page.addInitScript(ts=>{Date.now=()=>ts;},now);
  const c={source,configured:3,eligible:3,upstream_distinct:source==='waiting'?null:2,upstream_rows:source==='waiting'?null:4,
    projected:source==='waiting'?null:2};
  const f={shared:true,gate:true,hold:true,warm:false,allowed_points:15,fresh_points:null};
  const fact=source==='waiting'?{...rosterFixtureFact,state:'waiting',retry_after_seconds:30}:
    {...rosterFixtureFact,mapped_only:true,as_of:'2026-12-25T08:00:00Z'};
  await teamRosterFixture(page,true,fact,null,null,'2026-12-25',false,[],false,
    source?{attendance_coverage:c,attendance_core:f}:null);
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const summary=page.locator('summary').filter({hasText:'Диагностика iiko'});
  if(!source){await expect(page.locator('.team-roster-card').getByText('iiko · 11:00',{exact:true})).toBeVisible();
    await expect(summary).toHaveCount(0);return;}
  await expect(summary).toBeVisible();
  const items=summary.locator('..');
  await expect(items.getByText('Фоновый прогрев: Выключен',{exact:true})).toBeHidden();
  await summary.click();
  await expect(items.getByText('Фоновый прогрев: Выключен',{exact:true})).toBeVisible();
  await expect(items.getByText('Точек в разрешённой группе: 15',{exact:true})).toBeVisible();
  await expect(items.getByText('Точек со свежими данными по сети: Не измерено',{exact:true})).toBeVisible();
  if (source==='upstream') {
    let calls=0;
    await page.route('**/api/portal/employee/mobile/team-schedule',async route=>{
      if(route.request().postDataJSON().cache_coverage!==true)return route.fallback();
      calls++;
      const head={restaurant:'Тестовая точка',mapped:3,unmapped_active_cards:1,eligible:3};
      return route.fulfill({json:{state:'measured',gate_points:1,days:[
        {date:'2026-12-25',points:[{...head,state:'fresh_empty',upstream_rows:0,upstream_distinct:0,projected:0}]},
        {date:'2026-12-24',points:[{...head,state:'no_snapshot',upstream_rows:null,upstream_distinct:null,projected:null}]}
      ]}});
    });
    const check=items.getByRole('button',{name:'Проверить сохранённые явки'});
    await expect(check).toBeVisible(); expect(calls).toBe(0);
    await check.click();
    await items.getByText('Тестовая точка: Свежий пустой снимок · базовая карта неполная',{exact:true}).click();
    await expect(items.getByText('Строк iiko: 0 · сотрудников iiko: 0 · в снимке: 0',{exact:true})).toBeVisible();
    await items.getByText('Вчера · 2026-12-24',{exact:true}).click();
    await items.getByText('Тестовая точка: Нет снимка для текущей карты · базовая карта неполная',{exact:true}).click();
    await expect(items.getByText('Строк iiko: — · сотрудников iiko: — · в снимке: —',{exact:true})).toBeVisible();
    expect(calls).toBe(1);
  }
  await expect(items.getByText('Записей в ответе iiko: '+(source==='waiting'?'Не измерено':'4'),{exact:true})).toBeVisible();
  await expect(items.getByText('Сотрудников в ответе iiko: '+(source==='waiting'?'Не измерено':'2'),{exact:true})).toBeVisible();
});

test('mapped attendance filters elapsed unmatched shifts, not future or confirmed shifts',async({page})=>{
  // 11:00 MSK: three shifts have started, one verified, one future, one verified outside plan.
  const now=Date.parse('2026-12-25T08:01:00Z');
  await page.addInitScript(ts=>{Date.now=()=>ts;},now);
  await teamRosterFixture(page,true,{...rosterFixtureFact,mapped_only:true,as_of:'2026-12-25T08:00:00Z'});
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const card=page.locator('.team-roster-card');
  await expect(card.getByText('iiko · 11:00',{exact:true})).toBeVisible();
  await expect(card.getByText('Факт не подтверждён',{exact:true})).toHaveCount(2);
  await card.getByRole('button',{name:'Требуют внимания · 3'}).click();
  await expect(card.getByText('Анна К.',{exact:true})).toBeHidden();
  await expect(card.getByText('Максим С.',{exact:true})).toBeHidden();
  await expect(card.getByText('Лена Р.',{exact:true})).toBeVisible();
  await expect(card.getByText('Рита С.',{exact:true})).toBeVisible();
  await card.locator('summary[aria-label="Подробнее о явке: Лена Р."]').click();
  await expect(card.locator('li').filter({hasText:'Лена Р.'}).getByText(/Возможно, сотрудник ещё не сопоставлен/)).toBeVisible();
});

for(const width of [320,390,430])test('team roster full closing fact leaves name and plan room at '+width,async({page})=>{
  const employee='Константин Александрович Длиннофамилин';
  const now=Date.parse('2026-12-25T20:20:00Z');
  await page.setViewportSize({width,height:820});
  await page.addInitScript(now=>{Date.now=()=>now;},now);
  await teamRosterFixture(page,true,{...rosterFixtureFact,as_of:'2026-12-25T20:19:00Z',
    planned:[{shift_index:0,arrived_minute:542,closed_minute:1396}]},employee);
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
  const row=dialog.locator('.team-roster-card li').filter({hasText:employee});
  await expect(row.getByText('Управляющий ресторанной сменой',{exact:true})).toBeVisible();
  await expect(ledgerFactTime(row,'Уход: 23:16')).toBeVisible();
  await row.locator('summary').focus();
  await page.keyboard.press('Enter');
  await expect(row.getByText('Способ закрытия не подтверждён.',{exact:true})).toBeVisible();
  const boxes=await row.evaluate(el=>Array.from(el.children,x=>x.getBoundingClientRect().toJSON()));
  const [info,plan,fact]=boxes;
  expect(plan.x).toBeGreaterThanOrEqual(info.right);
  expect(fact.x).toBeGreaterThanOrEqual(plan.right);
  expect(Math.abs(plan.y-fact.y)).toBeLessThan(1);
  expect(await row.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
  await expect(ledgerPlanRange(row,'09:00','21:00')).toBeVisible();
  expect(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
});

test('team roster distinguishes a fresh explicitly empty attendance pilot',async({page})=>{
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  await teamRosterFixture(page,true,{...rosterFixtureFact,state:'empty',pilot_only:true});
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const card=page.getByRole('dialog',{name:'Wokker Расписание',exact:true}).locator('.team-roster-card');
  await expect(card.getByText('Отметок пока нет · Проверка одного сотрудника.',{exact:true})).toBeVisible();
  await expect(card.getByText('Факт не подтверждён',{exact:true})).toHaveCount(0);
  await expect(ledgerPlanRange(card,'09:00','21:00')).toBeVisible();
  await expect(card.getByText(/Вне графика|Рита С\.|Пришёл в|не пришёл/i)).toHaveCount(0);
});


test('team roster scopes a verified empty network response to mapped people',async({page})=>{
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  await teamRosterFixture(page,true,{...rosterFixtureFact,state:'empty',mapped_only:true});
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const card=page.getByRole('dialog',{name:'Wokker Расписание',exact:true}).locator('.team-roster-card');
  await expect(card.getByText('Отметок пока нет · По сопоставленным сотрудникам.',{exact:true})).toBeVisible();
  await expect(card.getByText(/не пришёл|Проверка одного сотрудника/i)).toHaveCount(0);
});

for (const [label, change] of [
  ['stale',{as_of:'2026-12-25T08:55:00Z'}],
  ['wrong-restaurant',{restaurant_key:'beta'}],
  ['partial',{state:'unavailable'}],
  ['invalid-minutes',{planned:[{shift_index:0,arrived_minute:1450}]}],
]) test('team roster keeps plan without inferred iiko facts when '+label,async({page})=>{
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  await teamRosterFixture(page,true,{...rosterFixtureFact,...change});
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const card=page.getByRole('dialog',{name:'Wokker Расписание',exact:true}).locator('.team-roster-card');
  await expect(card.getByText('Данные о приходе пока недоступны.')).toBeVisible();
  await expect(card.getByText('Факт не подтверждён',{exact:true})).toHaveCount(0);
  await expect(card.getByText(/^iiko ·/)).toHaveCount(0);
  await expect(card.getByRole('button',{name:/Требуют внимания/})).toHaveCount(0);
  await expect(ledgerFactTime(card,'Приход: 09:02')).toHaveCount(0);
  await expect(ledgerPlanRange(card,'09:00','21:00')).toBeVisible();
  await expect(card.getByText(/Вне графика|Рита С\.|Пришёл в|не пришёл|ушёл|опоздал/i)).toHaveCount(0);
});

test('team roster needs the existing server grant',async({page})=>{
  const calls=await teamRosterFixture(page,false);
  await page.goto('/mobile');
  await expect(page.locator('#workspace')).toBeVisible();
  await expect(page.getByRole('button',{name:'Расписание команды',exact:true})).toHaveCount(0);
  expect(calls).toEqual([]);
});

async function liveHome(page, role='territory_manager', {medbooks=false,tuMobile=false,teamSchedule=false}={}){
  const paths=[];
  let mode='full';
  const date=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'});
  const day=date.format(new Date()),prior=date.format(new Date(Date.now()-7*86400000));
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.join(frontend,'portal-mobile.html')}));
  await page.route('**/api/portal/**',async r=>{
    const route=new URL(r.request().url()).pathname.split('/api/portal/')[1];
    paths.push(route);
    const send=json=>r.fulfill({json});
    if(route==='mobile/workspace'){
      const grants={staff:'/employer'};
      if(['owner','territory_manager','manager'].includes(role))grants.orders='/orders';
      if(role==='owner')grants.admin='/admin';
      if(medbooks)grants.medbooks='/mobile/medbooks';
      if(teamSchedule)grants.team_schedule='/api/portal/employee/mobile/team-schedule';
      if(role==='territory_manager')Object.assign(grants,{schedule:'/schedule',time:'/timesheet',academy:'/academy'});
      if(role!=='secret_guest'&&role!=='manager')grants.sales='/sales';
      if(tuMobile)grants.control='/mobile/control';
      return send({connected_modules:grants,workdesk_role:role,control_mobile:tuMobile?grants.control:'/control/mobile'});
    }
    if(route==='launch')return r.fulfill({body:'ok'});
    const body=r.request().postDataJSON();
    if(route==='employee/mobile/team-schedule')return send({restaurants:[]});
    if(route==='employee/workdesk')return send({profile:true,can_see_team:role!=='secret_guest'});
    if(route==='employee/mobile/news')return send({items:[]});
    if(route==='employee/mobile/directory')return send({items:[{key:'alpha',name:'Тестовая точка А',address:'Тестовый адрес'}]});
    if(route==='employee/mobile/profile')return send({profile:{full_name:'Тестовый управляющий',position:'Территориальный управляющий'}});
    if(route==='employee/mobile/team'){
      if(tuMobile&&!body.preview)return send({items:[{
        user_id:31,full_name:'Свой повар',position:'Жарщик',restaurant_name:'Мой',restaurant_key:'my'
      }]});
      expect(body).toEqual({preview:true});
      if(mode==='denied')return r.fulfill({status:403,json:{}});
      return send({names:['Лена В.','Максим Д.','Анна К.']});
    }
    if(route==='control/registry')return send({checks:[{},{},{},{}],more:false});
    if(route==='orders/territory_queue')return send({data:{orders:[], next_offset:null, metrics:{review_ready:1,review_waiting:1}}});
    if(route==='orders/setup'&&['owner','territory_manager'].includes(role))return send({data:{today:day,restaurants:[],
      territory:role==='territory_manager'?[{key:'test',name:'Тестовая точка'}]:[],
      supplier_access:[],suppliers:[],configure:role==='owner',can_route:true}});
    if(route==='orders/history')return send({data:{orders:[{status:'submitted'}],next_offset:25}});
    if(route==='sales/home-preview'){
      expect(body).toEqual({});
      if(mode==='slow')await new Promise(resolve=>setTimeout(resolve,2000));
      if(mode==='offline')return r.fulfill({status:503,json:{}});
      if(mode==='empty'||mode==='unknown'){
        const known=mode==='empty';
        return send({has_data:known,date_from:day,date_to:day,turnover:known?0:null,
          live_today:{date:day,turnover:known?0:null,confirmed_empty:known}});
      }
      return send({date_from:day,date_to:day,has_data:true,previous_date_from:prior,previous_date_to:prior,
        turnover:62000,previous_turnover:53000,cutoff_hour:15,
        live_today:{date:mode==='stale'?prior:day,turnover:63000,loaded_at:'15:20'},
        timeline:[8000,10000,12000,16000,16000].map((actual,i)=>({label:(10+i)+':00',actual,previous:[6000,8000,11000,14000,14000][i]}))});
    }
    return r.fulfill({status:404,json:{}});
  });
  return {paths,setMode:value=>{mode=value;}};
}
for(const width of [320,390])test('live portal amount, closed comparison and permitted actions '+width,async({page})=>{
  await page.setViewportSize({width,height:width===320?640:844});
  const fixture=await liveHome(page);
  await page.goto('/mobile');
  if(width===320)await page.addStyleTag({content:'html:root{font-size:22.5px}'});
  const sales=page.getByRole('link',{name:'Sales',exact:true});
  await expect(sales).toContainText('Сегодня к 15:20');
  await expect(sales).toContainText('63 000 ₽');
  await expect(sales).toContainText('до 15:00');
  await expect(sales).toContainText('+17%');
  await expect(sales).toContainText('+9 000 ₽');
  await expect(sales.locator('small svg path')).toHaveCount(2);
  await expect(page.getByText('2 на согласовании')).toBeVisible();
  await expect(page.getByText('В работе: 4')).toBeVisible();
  await expect(page.getByRole('link',{name:'Wokker Control'}).locator('b')).toHaveText('Control');
  await expect(page.getByText('Лена В. · Максим Д. · Анна К.')).toBeVisible();
  await expect(page.locator('button[data-module=standards]')).toBeDisabled();
  await expect(page.locator('a[data-module=team] .initials span')).toHaveText(['ЛВ','МД','АК']);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
  const orders=page.getByRole('link',{name:'Заказы',exact:true});
  const control=page.getByRole('link',{name:'Wokker Control',exact:true});
  await page.locator('#sections').evaluate(async el=>{
    await Promise.all(el.closest('section').getAnimations().map(anim=>anim.finished));
  });
  const positions=await page.evaluate(()=>{
    const rect=q=>document.querySelector(q).getBoundingClientRect().toJSON();
    return {hero:rect('#home-today'),sales:rect('a[data-module=sales]'),chart:rect('#home-today svg'),
      shelf:rect('.dock'),small:rect('[data-module=schedule]'),time:rect('[data-module=time]'),
      dockLabels:[...document.querySelectorAll('.dock b')].map(e=>{
        const css=getComputedStyle(e);
        return {name:e.textContent,font:css.fontSize,available:e.getBoundingClientRect().width,actual:e.scrollWidth,
          height:e.getBoundingClientRect().height,line:parseFloat(css.lineHeight)};
      })};
  });
  expect(positions.shelf.height).toBeGreaterThanOrEqual(56);
  for(const label of positions.dockLabels){
    expect(label.height,JSON.stringify(label)).toBeLessThanOrEqual(label.line+1);
    expect(label.actual,JSON.stringify(label)).toBeLessThanOrEqual(label.available+1);
  }
  expect(positions.shelf.x).toBeGreaterThanOrEqual(12);
  expect(positions.shelf.right).toBeLessThanOrEqual(width-12);
  expect(positions.small.height).toBeGreaterThanOrEqual(48);
  const [a,b]=await Promise.all([orders.boundingBox(),control.boundingBox()]);
  if(width===390){
    expect(positions.sales.x).toBe(16);
    expect(positions.sales.width).toBe(358);
    expect(positions.sales.height).toBeGreaterThanOrEqual(156);
    expect(positions.sales.height).toBeLessThanOrEqual(172);
    expect(positions.chart.width).toBeGreaterThanOrEqual(125);
    expect(positions.chart.height).toBe(64);
    expect(Math.abs(a.y-b.y)).toBeLessThan(2);
    expect(Math.abs(positions.small.y-positions.time.y)).toBeLessThan(2);
  }else{
    expect(positions.chart.height).toBe(45);
    expect(positions.chart.width).toBeGreaterThan(240);
    expect(b.y).toBeGreaterThan(a.y);
  }
  expect(fixture.paths.filter(p=>p==='sales/home-preview')).toHaveLength(1);
  const opening=page.waitForRequest(r=>r.url().endsWith('/api/portal/launch'));
  await sales.click();
  const request=await opening;
  expect(request.method()).toBe('POST');
  expect(new URLSearchParams(request.postData()).get('destination')).toBe('/sales/mobile');
});
test('home distinguishes no activity, unknown, older date and offline; denied crew is removed',async({page})=>{
  const fixture=await liveHome(page,'hr');
  for(const [state,title] of [['empty','0,00 ₽'],['unknown','Нет данных'],['stale','Нет данных'],['offline','Не удалось обновить'],['denied','63 000 ₽']]){
    fixture.setMode(state);
    await page.goto('/mobile');
    const card=page.locator('a[data-module=sales]');
    await expect(card).toContainText(title);
    if(['unknown','stale','offline'].includes(state))await expect(card).not.toContainText('₽');
    if(state==='denied')await expect(page.locator('a[data-module=team]')).toHaveCount(0);
  }
  expect(fixture.paths.some(p=>p.startsWith('orders/'))).toBe(false);
});
test('no home request for disabled manager Sales or guest team and ordinary checks',async({page})=>{
  const staff=await liveHome(page,'manager');
  await page.goto('/mobile');
  await expect(page.locator('button[data-module=sales]')).toBeDisabled();
  await expect(page.getByText('1+ на согласовании')).toBeVisible();
  expect(staff.paths.some(p=>p.startsWith('sales/'))).toBe(false);
  await page.unrouteAll({behavior:'wait'});
  const guest=await liveHome(page,'secret_guest');
  await page.goto('/mobile');
  await expect(page.getByRole('link',{name:'Wokker Control',exact:true}))
    .toHaveAttribute('href','/api/control/guest/workspace');
  await expect(page.locator('#sections .tile')).toHaveCount(1);
  await expect(page.locator('a[data-module=team]')).toHaveCount(0);
  expect(guest.paths.some(p=>/sales|team|orders|registry/.test(p))).toBe(false);
});


for(const role of ['owner','territory_manager'])test('authorized iPhone opens the existing Orders workspace from the portal: '+role,async({page})=>{
  const fixture=await liveHome(page,role);
  const html=fs.readFileSync(path.join(frontend,'procurement.html'),'utf8')
    .replace('<head>','<head><meta name="wokker-portal" content="orders">')
    .replace('<section id="login" class="card entry">','<section id="login" class="card entry" hidden>');
  await page.route(url=>url.pathname==='/orders',r=>r.fulfill({contentType:'text/html; charset=utf-8',body:html}));
  for(const [suffix,contentType] of [['js','application/javascript'],['css','text/css']])
    await page.route(url=>url.pathname==='/orders.'+suffix,
      r=>r.fulfill({path:path.join(frontend,'procurement.'+suffix),contentType}));
  await page.goto('/mobile');
  const orders=page.getByRole('link',{name:'Заказы',exact:true});
  await expect(orders).toHaveAttribute('href','/orders');
  if(role==='territory_manager')await expect(orders).toContainText('2 на согласовании');
  await expect(page.locator('a[href="/admin"]')).toHaveCount(0);
  await orders.click();
  await expect(page).toHaveURL(/\/orders$/);
  await expect(page.locator('#workspace')).toBeVisible();
  await expect(page.locator('#login')).toBeHidden();
  await expect(page.locator('#portal-home')).toBeVisible();
  await expect(page.locator('#portal-home')).toHaveAttribute('href','/');
  if(role==='territory_manager')await expect(page.locator('button[data-mode="queue"]')).toHaveAttribute('aria-current','page');
  else await expect(page.locator('button[data-mode="setup"]')).toHaveAttribute('aria-current','page');
  expect(fixture.paths.filter(p=>p==='orders/setup')).toHaveLength(1);
});

test('HR mobile home never shows an Orders link or requests Orders without the server grant',async({page})=>{
  const fixture=await liveHome(page,'hr');
  await page.goto('/mobile');
  await expect(page.locator('a[data-module=sales]')).toBeVisible();
  await expect(page.locator('[data-module=orders]')).toHaveCount(0);
  expect(fixture.paths.some(p=>p.startsWith('orders/'))).toBe(false);
});

test('a slow Sales preview does not delay portal navigation',async({page})=>{
  const fixture=await liveHome(page,'hr');
  fixture.setMode('slow');
  await page.goto('/mobile');
  await expect(page.getByRole('link',{name:'Рестораны',exact:true})).toBeVisible();
  await expect(page.getByRole('link',{name:'Wokker Control',exact:true})).toBeVisible();
  await expect(page.locator('#home-today')).toHaveAttribute('aria-busy','true');
  await expect(page.locator('#home-today')).toContainText('63 000 ₽');
  expect(fixture.paths.filter(p=>p==='sales/home-preview')).toHaveLength(1);
  expect(fixture.paths.includes('sales/overview')).toBe(false);
});

test('home consumes the one-time server bootstrap and revalidates on return',async({page})=>{
  const shell=fs.readFileSync(path.join(frontend,'portal-mobile.html'),'utf8');
  const grants=JSON.stringify({workdesk_role:'owner',connected_modules:{sales:'/sales',orders:'/orders'},kitchen_schedule_preview:false})
    .replaceAll('"','&quot;');
  let workspaceRequests=0;
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({contentType:'text/html',
    body:shell.replace('name="wokker-mobile-boot" content=""','name="wokker-mobile-boot" content="'+grants+'"')}));
  await page.route('**/api/portal/sales/home-preview',r=>r.fulfill({json:{has_data:false}}));
  await page.route('**/api/portal/mobile/workspace',r=>{
    workspaceRequests++;
    return r.fulfill({status:401,json:{}});
  });
  await page.goto('/mobile');
  await expect(page.getByRole('link',{name:'Заказы',exact:true})).toBeVisible();
  expect(workspaceRequests).toBe(0);
  await expect(page.locator('meta[name="wokker-mobile-boot"]')).toHaveCount(0);
  await page.evaluate(()=>{
    window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));
    window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));
  });
  await expect(page.getByRole('heading',{name:'Вход для сотрудников'})).toBeVisible();
  await expect(page.getByRole('link',{name:'Заказы',exact:true})).toHaveCount(0);
  expect(workspaceRequests).toBe(1);
});


for(const [width,height] of [[390,844],[320,720]])test('approved iPhone entry: accessible fields and one portal login at '+width,async({page},info)=>{
  await page.setViewportSize({width,height});
  let workspace=0,signedIn=false;
  const attempts=[];

  if(width===320)await page.addInitScript(()=>document.addEventListener('DOMContentLoaded',()=>{
    document.documentElement.style.fontSize='22.5px';
  }));
  const shell=fs.readFileSync(path.join(frontend,'portal-mobile.html'),'utf8');
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({contentType:'text/html; charset=utf-8',
    body:shell.replace('name="wokker-mobile-boot" content=""','name="wokker-mobile-boot" content="null"')}));
  await page.route('**/api/control/guest/home', r=>r.fulfill({status:401,json:{}}));
  await page.route('**/api/portal/mobile/login',r=>{
    const data=r.request().postDataJSON();attempts.push(data);
    expect(r.request().method()).toBe('POST');
    if(data.login==='entry-test'&&data.password==='synthetic-good'){signedIn=true;return r.fulfill({json:{ok:true}})}
    return r.fulfill({status:401,json:{error:'invalid_credentials'}});
  });
  await page.route('**/api/portal/mobile/workspace',r=>{
    workspace++;
    return r.fulfill(signedIn?{json:{workdesk_role:'employee',connected_modules:{}}}:{status:401,json:{}});
  });
  await page.goto('/mobile');
  const box=page.locator('#entry');
  const username=page.getByLabel('Логин',{exact:true}),password=page.getByLabel('Пароль',{exact:true});
  const submit=box.getByRole('button',{name:'Войти'});
  await expect(box.getByRole('heading',{name:'Вход для сотрудников',exact:true})).toBeVisible();
  expect(workspace).toBe(0);
  await expect(box.locator('.entry-emblem')).toBeVisible();
  await expect(box.locator('.brand img')).toBeHidden();
  await expect(box.locator('form')).toHaveCSS('background-color','rgba(0, 0, 0, 0)');
  await expect(username).toHaveAttribute('autocomplete','username');
  await expect(password).toHaveAttribute('autocomplete','current-password');
  await expect(password).toHaveAttribute('type','password');
  await expect(username).toHaveCSS('font-size',width===390?'16px':'22.5px');
  expect(await submit.evaluate(el=>el.offsetHeight)).toBeGreaterThanOrEqual(48);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
  expect(await page.evaluate(()=>document.documentElement.clientWidth)).toBe(width);

  async function capture(name){
    if(info.project.use.browserName!=='webkit')return;
    const directory=path.resolve(__dirname,'control-visual-review');
    fs.mkdirSync(directory,{recursive:true});
    await page.screenshot({path:path.join(directory,'wokker-iphone-entry-'+width+'-'+name+'.png'),animations:'disabled'});
  }
  await capture('entry');
  await username.fill('entry-test');
  await password.fill('synthetic-wrong');
  await submit.click();
  await expect(page.getByRole('status')).toHaveText('Неверный логин или пароль.');
  await expect(password).toHaveValue('');
  await expect(username).toHaveValue('entry-test');
  await expect(submit).toBeEnabled();
  expect(workspace).toBe(0);
  await capture('error');
  if(width===320){
    // Reduced visual viewport under a keyboard, not an actual system keyboard or Keychain test.
    await page.setViewportSize({width,height:430});
    await password.focus();
    await expect(password).toBeFocused();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
    expect(await page.evaluate(()=>visualViewport.scale)).toBe(1);
    await password.fill('synthetic-good');
    await submit.scrollIntoViewIfNeeded();
    await expect(submit).toBeInViewport();
  }else await password.fill('synthetic-good');

  await submit.click();
  await expect(page.locator('#workspace')).toBeVisible();
  await expect(box).toBeHidden();
  await expect(page.locator('#workspace .home-mark')).toBeVisible();
  await expect(page.locator('html')).toHaveCSS('background-color','rgb(243, 244, 247)');
  expect(attempts.map(({login,password})=>[login,password])).toEqual([
    ['entry-test','synthetic-wrong'],['entry-test','synthetic-good'],
  ]);
  expect(workspace).toBe(1);
});

for(const platform of ['android','desktop'])test('iPhone sign-in presentation does not change '+platform,async({browser})=>{
  const userAgent=platform==='android'
    ? devices['Pixel 7'].userAgent
    : 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36';
  const context=await browser.newContext({userAgent,viewport:{width:platform==='android'?390:1280,height:844},baseURL:'http://127.0.0.1:8765'});
  try{
    const page=await context.newPage();
    const shell=fs.readFileSync(path.join(frontend,'portal-mobile.html'),'utf8');
    await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({contentType:'text/html; charset=utf-8',
      body:shell.replace('name="wokker-mobile-boot" content=""','name="wokker-mobile-boot" content="null"')}));
    await page.route('**/api/control/guest/home', r=>r.fulfill({status:401,json:{}}));
    await page.goto('/mobile');
    await expect(page.getByLabel('Рабочий логин',{exact:true})).toBeVisible();
    await expect(page.getByLabel('Рабочий пароль',{exact:true})).toBeVisible();
    await expect(page.locator('#entry .entry-emblem')).toBeHidden();
    await expect(page.locator('#entry form')).toHaveCSS('background-color','rgb(255, 255, 255)');
  }finally{await context.close()}
});


for(const width of [390,320])test('Wokker compact menus keep dock B stable across real mobile routes '+width,async({page,browserName},info)=>{
  await page.setViewportSize({width,height:width===320?720:844});
  if(width===320)await page.addInitScript(()=>document.addEventListener('DOMContentLoaded',()=>{
    document.documentElement.style.fontSize='22.5px';
  }));
  const fixture=await liveHome(page,'territory_manager',{medbooks:true});
  await page.route(url=>/^\/mobile\/(directory|profile)$/.test(url.pathname),
    r=>r.fulfill({path:path.join(frontend,'portal-staff-mobile.html')}));
  const tabNames=['Главная','Рестораны','Профиль'];
  const nav=page.getByRole('navigation',{name:'Навигация'});
  async function capture(name){
    if(browserName!=='webkit')return;
    const directory=path.resolve(__dirname,'control-visual-review');
    fs.mkdirSync(directory,{recursive:true});
    await page.screenshot({path:path.join(directory,'wokker-compact-menu-'+width+'-'+name+'.png'),animations:'disabled'});
  }
  async function dock(selected){
    await expect(nav.getByRole('link')).toHaveText(tabNames);
    await expect(nav.locator('a[aria-current=page]')).toHaveText(selected);
    await expect(nav.locator('a[aria-current=page]')).toHaveCSS('color','rgb(179, 15, 49)');
    await expect(nav.locator('a[aria-current=page]')).toHaveCSS('background-color','rgba(0, 0, 0, 0)');
    await expect(nav).toHaveCSS('border-top-left-radius','24px');
    return nav.evaluate(el=>{
      const links=[...el.querySelectorAll('a')], rect=el.getBoundingClientRect();
      return {x:rect.x,y:rect.y,height:rect.height,bottom:innerHeight-rect.bottom,
        marks:links.map(link=>{
          const xy=link.querySelector('svg').getBoundingClientRect();
          const title=link.querySelector('b'), b=title.getBoundingClientRect(), l=link.getBoundingClientRect();
          return {center:xy.x+xy.width/2,width:l.width,height:l.height,labelHeight:b.height,
            lineHeight:parseFloat(getComputedStyle(title).lineHeight),labelFits:title.scrollWidth<=b.width+1};
        }),decorations:[el,...links].flatMap(n=>['::before','::after'].map(p=>getComputedStyle(n,p).content))};
    });
  }
  await page.goto('/mobile');
  await expect(page.getByRole('link',{name:'Sales',exact:true})).toContainText('63 000 ₽');
  await expect(page.getByText('2 на согласовании')).toBeVisible();
  await expect(page.getByText('В работе: 4')).toBeVisible();
  await expect(page.getByText('Лена В. · Максим Д. · Анна К.')).toBeVisible();
  const medbooks=page.getByRole('link',{name:'Медкнижки',exact:true});
  await expect(medbooks).toHaveAttribute('href','/mobile/medbooks');
  const grid=page.locator('#sections');
  const [tile,row]=await Promise.all([medbooks.boundingBox(),grid.boundingBox()]);
  expect(Math.abs(tile.width-row.width)).toBeLessThan(1.1);
  for(const key of ['schedule','time','standards','academy']){
    const soon=grid.locator('button[data-module="'+key+'"]');
    await expect(soon).toBeDisabled();
    await expect(soon).toHaveCSS('background-color','rgb(231, 233, 239)');
  }
  await expect(page.getByRole('link',{name:'На портал',exact:true})).toHaveCount(0);
  const base=await dock('Главная');
  expect(base.height).toBeGreaterThanOrEqual(58);
  expect(base.bottom).toBeGreaterThanOrEqual(3);
  expect(base.decorations.every(x=>x==='none'||x==='normal')).toBe(true);
  await capture('home');

  await nav.getByRole('link',{name:'Рестораны',exact:true}).click();
  await expect(page).toHaveURL(/\/mobile\/directory$/);
  await expect(page.getByText('Тестовая точка А',{exact:true})).toBeVisible();
  await expect(page.getByRole('link',{name:'На портал',exact:true})).toHaveCount(0);
  const directory=await dock('Рестораны');
  await capture('directory');

  await nav.getByRole('link',{name:'Профиль',exact:true}).click();
  await expect(page).toHaveURL(/\/mobile\/profile$/);
  await expect(page.getByText('Тестовый управляющий',{exact:true})).toBeVisible();
  const profile=await dock('Профиль');
  await capture('profile');
  for(const state of [base,directory,profile]){
    expect(Math.abs(state.x-base.x)).toBeLessThan(1.1);
    expect(Math.abs(state.y-base.y)).toBeLessThan(1.1);
    expect(Math.abs(state.bottom-base.bottom)).toBeLessThan(1.1);
    expect(state.decorations.every(x=>x==='none'||x==='normal')).toBe(true);
    for(const [i,x] of state.marks.entries()){
      expect(Math.abs(x.center-base.marks[i].center)).toBeLessThan(1.1);
      expect(x.height).toBeGreaterThanOrEqual(48);
      expect(x.width).toBeGreaterThanOrEqual(48);
      expect(x.labelHeight).toBeLessThanOrEqual(x.lineHeight+1.1);
      expect(x.labelFits).toBe(true);
    }
  }
  await nav.getByRole('link',{name:'Главная',exact:true}).click();
  await expect(page).toHaveURL(/\/mobile$/);
  await expect(nav.locator('a[aria-current=page]')).toHaveText('Главная');
  expect(fixture.paths.some(p=>/^(schedule|attendance|timesheet|medbooks|logout)(\/|$)/.test(p))).toBe(false);
});

test('iPhone TU: assigned Orders, network Control and scoped Team from one session',async({page})=>{
  const fixture=await liveHome(page,'territory_manager',{tuMobile:true});
  await page.route(url=>url.pathname==='/mobile/team',
    r=>r.fulfill({path:path.join(frontend,'portal-staff-mobile.html')}));
  await page.goto('/mobile');
  for(const [name,href] of [['Заказы','/orders'],['Wokker Control','/mobile/control'],['Моя команда','/mobile/team']])
    await expect(page.getByRole('link',{name,exact:true})).toHaveAttribute('href',href);
  await expect(page.locator('a[href="/admin"]')).toHaveCount(0);
  await page.getByRole('link',{name:'Моя команда',exact:true}).click();
  await expect(page).toHaveURL(/\/mobile\/team$/);
  await expect(page.getByRole('button',{name:/Свой повар/})).toBeVisible();
  expect(fixture.paths).toContain('employee/mobile/team');
  expect(fixture.paths.some(p=>p.includes('login'))).toBe(false);
});

for (const state of ["guest", "signed-out", "unavailable"]) {
  test("Guest mobile entry waits for the scoped session result: " + state, async ({page}) => {
    await page.setViewportSize({width:390,height:844});
    const shell = fs.readFileSync(path.join(frontend, "portal-mobile.html"), "utf8");
    await page.route(url => url.pathname === "/mobile", r => r.fulfill({
      contentType:"text/html; charset=utf-8",
      body:shell.replace('name="wokker-mobile-boot" content=""','name="wokker-mobile-boot" content="null"'),
    }));
    let staffRequests = 0, guestRequests = 0, release, releaseRefresh;
    const delayed = new Promise(resolve => { release = resolve; });
    const refreshDelayed = new Promise(resolve => { releaseRefresh = resolve; });
    await page.route("**/api/portal/mobile/workspace", r => {
      staffRequests++;
      return r.fulfill({status:401,json:{}});
    });
    await page.route("**/api/control/guest/home", async r => {
      guestRequests++;
      if (guestRequests === 1) {
        await delayed;
        if (state === "signed-out") return r.fulfill({status:401,json:{}});
        if (state === "unavailable") return r.fulfill({status:503,json:{}});
      }
      if (state === "guest" && guestRequests === 2) await refreshDelayed;
      return r.fulfill({json:{workdesk_role:"secret_guest"}});
    });
    await page.addInitScript(() => {
      window.entryFlashed = false;
      new MutationObserver(records => {
        for (const record of records) {
          if (record.target.id === "entry" && (!record.target.hidden || record.oldValue === null)) {
            window.entryFlashed = true;
          }
        }
      }).observe(document, {subtree:true,attributes:true,attributeFilter:["hidden"],attributeOldValue:true});
    });
    try {
      await page.goto("/mobile");
      await expect.poll(() => guestRequests).toBe(1);
      await expect(page.locator("#entry")).toBeHidden();
      await expect(page.locator("#workspace")).toBeHidden();
      await expect(page.locator("#status")).toHaveText("Проверяем вход…");
    } finally { release(); }
    if (state === "signed-out") {
      await expect(page.locator("#entry")).toBeVisible();
      await expect(page.locator("#workspace")).toBeHidden();
      await expect(page.locator("#status")).toHaveText("");
    } else {
      if (state === "unavailable") {
        await expect(page.locator("#status")).toContainText("Не удалось проверить вход");
        await expect(page.locator("#entry")).toBeHidden();
        await page.getByRole("button",{name:"Повторить",exact:true}).click();
        await expect.poll(() => guestRequests).toBe(2);
      }
      const tile = page.locator("#sections").getByRole("link",{name:"Wokker Control",exact:true});
      await expect(tile).toBeVisible();
      await expect(page.locator("#sections .tile")).toHaveCount(1);
      await expect(page.locator("#dock").getByRole("link")).toHaveText(["Главная","Рестораны","Профиль"]);
      await expect(page.locator("#entry")).toBeHidden();
      if (state === "guest") {
        try {
          await page.reload();
          await expect.poll(() => guestRequests).toBe(2);
          await expect(page.locator("#entry")).toBeHidden();
          await expect(page.locator("#workspace")).toBeHidden();
        } finally { releaseRefresh(); }
        await expect(tile).toBeVisible();
      }
      expect(await page.evaluate(() => window.entryFlashed)).toBe(false);
    }
    expect(staffRequests).toBe(0);
  });
}


test('published historical network plan keeps just the one unconfirmed row in review',async({page})=>{
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  await teamRosterFixture(page,true,null,null,async body=>({
    ...rosterFixtureFact,date:body.attendance_date,restaurant_key:body.restaurant,mapped_only:true,
    planned:[0,1,2].map(shift_index=>({shift_index,arrived_minute:541+shift_index})),outside:[],
  }));
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
  await dialog.getByRole('group',{name:'Дни недели'}).getByRole('button').nth(3).click();
  const card=dialog.locator('.team-roster-card');
  await expect(card.getByText('Факт не подтверждён',{exact:true})).toHaveCount(1);
  const review=card.getByRole('button',{name:'Требуют внимания · 1',exact:true});
  await expect(review).toBeEnabled(); await review.click();
  const row=card.locator('li:visible'); await expect(row).toHaveCount(1);
  await expect(row.getByText('Максим С.',{exact:true})).toBeVisible();
  await row.locator('summary').click();
  await expect(row.getByText(/Возможно, сотрудник ещё не сопоставлен/)).toBeVisible();
  await expect(card.getByText(/не вышел|автозакрытие/i)).toHaveCount(0);
});

test('historical roster facts follow an explicit past choice and ignore a late response',async({page})=>{
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  let unblock, first=true;
  const wait=new Promise(resolve=>{unblock=resolve;});
  const calls=await teamRosterFixture(page,true,null,null,async body=>{
    if(first){first=false;await wait;}
    return {...rosterFixtureFact,date:body.attendance_date,restaurant_key:body.restaurant,
      planned:[{shift_index:0,arrived_minute:542,closed_minute:1396}],outside:[]};
  });
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
  const days=dialog.getByRole('group',{name:'Дни недели'}).getByRole('button');
  const closure=ledgerFactTime(dialog,'Уход: 23:16');
  await expect(days.nth(4)).toHaveAttribute('aria-pressed','true');
  expect(calls.filter(x=>x.attendance_date)).toEqual([]);
  await days.nth(3).click();
  await expect.poll(()=>calls.filter(x=>x.attendance_date)).toEqual([
    {restaurant:'alpha',week:'current',attendance_date:'2026-12-24'},
  ]);
  await expect(ledgerPlanRange(dialog,'09:00','21:00')).toBeVisible();
  await days.nth(4).click();
  const response=page.waitForResponse(r=>r.request().method()==='POST' &&
    r.request().postDataJSON()?.attendance_date==='2026-12-24');
  unblock();
  await (await response).finished();
  await expect(days.nth(4)).toHaveAttribute('aria-pressed','true');
  await expect(closure).toHaveCount(0);
  await days.nth(3).click();
  await expect(closure).toBeVisible();
  await dialog.getByRole('combobox',{name:'Ресторан',exact:true}).selectOption('beta');
  await expect(dialog.getByRole('region',{name:/^Город Лефортово,/})).toBeVisible();
  await expect(days.nth(3)).toHaveAttribute('aria-pressed','true');
  await expect(closure).toBeVisible();
  expect(calls.filter(x=>x.attendance_date).at(-1)).toEqual({
    restaurant:'beta',week:'current',attendance_date:'2026-12-24',
  });
  await days.nth(6).click();
  await expect(closure).toHaveCount(0);
  expect(calls.filter(x=>x.attendance_date).length).toBe(3);
});

test('Monday yesterday is reached through previous week without prefetch',async({page})=>{
  await page.addInitScript(now=>{Date.now=()=>now;},Date.parse('2026-12-21T09:01:00Z'));
  const calls=await teamRosterFixture(page,true,null,null,async body=>({
    ...rosterFixtureFact,date:body.attendance_date,restaurant_key:body.restaurant,as_of:'2026-12-21T09:00:00Z',
    planned:[{shift_index:0,arrived_minute:542}],outside:[],
  }),'2026-12-21');
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
  const dates=dialog.getByRole('group',{name:'Дни недели'}).getByRole('button');
  await expect(dates.first()).toHaveAttribute('aria-current','date');
  await dialog.getByRole('button',{name:'Предыдущая неделя'}).click();
  await expect(dates.last()).toHaveAccessibleName(/20 декабря/);
  await expect(dates.first()).toHaveAttribute('aria-pressed','true');
  expect(calls.filter(x=>x.attendance_date)).toEqual([]);
  await dates.last().click();
  await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
  expect(calls.filter(x=>x.attendance_date)).toEqual([
    {restaurant:'alpha',week:'previous',attendance_date:'2026-12-20'},
  ]);
  await dialog.getByRole('combobox',{name:'Ресторан',exact:true}).selectOption('beta');
  await expect(dialog.getByRole('region',{name:/^Город Лефортово,/})).toBeVisible();
  await expect(dates.last()).toHaveAttribute('aria-pressed','true');
  await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
  expect(calls.filter(x=>x.attendance_date)).toEqual([
    {restaurant:'alpha',week:'previous',attendance_date:'2026-12-20'},
    {restaurant:'beta',week:'previous',attendance_date:'2026-12-20'},
  ]);
});


test('legacy history rejection preserves the authorized current roster',async({page})=>{
  const calls=await teamRosterFixture(page,true,null,null,async()=>null,'2026-12-25',true);
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
  const dates=dialog.getByRole('group',{name:'Дни недели'}).getByRole('button');
  const previous=dialog.getByRole('button',{name:'Предыдущая неделя'});
  await expect(dates.nth(4)).toHaveAttribute('aria-pressed','true');
  await previous.click();
  await expect(previous).toBeHidden();
  await expect(dates.nth(4)).toHaveAttribute('aria-pressed','true');
  await expect(dialog.getByRole('region',{name:/^Метрополис,/})).toBeVisible();
  expect(calls.at(-1)).toEqual({restaurant:'alpha',week:'previous'});
  expect(calls.filter(x=>x.attendance_date)).toEqual([]);
});


const actualOnlyRosterFact={
  version:1,state:'ready',restaurant_key:'alpha',date:'2026-12-25',as_of:'2026-12-25T09:00:00Z',
  mapped_only:true,actual_only:[{name:'Работник Тестовый',position:'Кассир',arrived_minute:542}],
};
for(const [state,payload] of [
  ['ready',actualOnlyRosterFact],
  ['empty',{...actualOnlyRosterFact,state:'empty',actual_only:undefined}],
  ['unavailable',{...actualOnlyRosterFact,state:'unavailable',actual_only:undefined}],
])test('no-plan roster separates confirmed actuals, verified empty and unavailable: '+state,async({page})=>{
  await page.setViewportSize({width:320,height:820});
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  const calls=await teamRosterFixture(page,true,payload,null,async body=>({
    ...actualOnlyRosterFact,date:body.attendance_date,restaurant_key:body.restaurant,
  }),'2026-12-25',false,['2026-12-24','2026-12-25']);
  await page.goto('/mobile');
  await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
  await expect(dialog.getByText('Расписание на этот день пока недоступно.')).toBeVisible();
  expect(calls.filter(x=>x.attendance_date)).toEqual([]);
  await expect(dialog.getByText('Вне графика',{exact:true})).toHaveCount(0);
  if(state==='unavailable'){
    await expect(dialog.getByText('Данные о приходе пока недоступны.')).toBeVisible();
    await expect(dialog.getByText('Фактические явки iiko',{exact:true})).toHaveCount(0);
  }else{
    await expect(dialog.getByRole('heading',{name:'Фактические явки iiko'})).toBeVisible();
    if(state==='empty') await expect(dialog.getByText('Отметок пока нет · По сопоставленным сотрудникам.',{exact:true})).toBeVisible();
    else await expect(dialog.getByText('Работник Тестовый',{exact:true})).toBeVisible();
  }
  if(state==='ready'){
    await dialog.getByRole('group',{name:'Дни недели'}).getByRole('button').nth(3).click();
    await expect(dialog.getByRole('heading',{name:'Фактические явки iiko'})).toBeVisible();
    await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
    expect(calls.filter(x=>x.attendance_date)).toEqual([
      {restaurant:'alpha',week:'current',attendance_date:'2026-12-24'},
    ]);
    await dialog.getByRole('combobox',{name:'Ресторан',exact:true}).selectOption('beta');
    await expect(dialog.getByRole('region',{name:/^Город Лефортово,/})).toBeVisible();
    await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
    expect(calls.slice(-2)).toEqual([
      {restaurant:'beta',week:'current',plan_only:true},
      {restaurant:'beta',week:'current',attendance_date:'2026-12-24'},
    ]);
    await expect(dialog.getByText('Вне графика',{exact:true})).toHaveCount(0);
  }
});

for (const scenario of ['retry', 'switch', 'close', 'unavailable']) {
  test('past attendance retries only a still selected local wait: ' + scenario, async ({page}) => {
    await page.addInitScript(now => { Date.now = () => now; }, rosterFixtureNow);
    let attempts = 0;
    const calls = await teamRosterFixture(page, true, null, null, async body => {
      const bound = {version: 1, date: body.attendance_date, restaurant_key: body.restaurant};
      if (++attempts === 1) return scenario === 'unavailable'
        ? {...bound, state: 'unavailable'}
        : {...bound, state: 'waiting', retry_after_seconds: 1};
      return {...rosterFixtureFact, ...bound, planned: [{shift_index: 0, arrived_minute: 542}], outside: []};
    });
    await page.goto('/mobile');
    await page.getByRole('button', {name:'Расписание команды', exact:true}).click();
    const dialog = page.getByRole('dialog', {name:'Wokker Расписание', exact:true});
    const days = dialog.getByRole('group', {name:'Дни недели'}).getByRole('button');
    await days.nth(3).click();
    if (scenario === 'unavailable') {
      await expect(dialog.getByText('Данные о приходе пока недоступны.')).toBeVisible();
    } else {
      await expect(dialog.getByText('Ожидаем данные iiko…')).toBeVisible();
      if (scenario === 'retry') {
        await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
        const history = calls.filter(x => x.attendance_date);
        expect(history).toHaveLength(2);
        expect(history[1]).toEqual(history[0]);
        return;
      }
      if (scenario === 'close') await dialog.getByRole('button', {name:'На портал'}).click();
      if (scenario === 'switch') await days.nth(4).click();
    }
    await page.waitForTimeout(1250);
    expect(calls.filter(x => x.attendance_date)).toHaveLength(1);
    await expect(ledgerFactTime(dialog,'Приход: 09:02')).toHaveCount(0);
  });
}

for (const scenario of ['retry', 'bounded']) {
  test('today attendance uses a bounded exact-point retry: ' + scenario, async ({page}) => {
    await page.addInitScript(now => { Date.now = () => now; }, rosterFixtureNow);
    let attempts = 0;
    const calls = await teamRosterFixture(page, true, async body => {
      const bound = {version: 1, date: '2026-12-25', restaurant_key: body.restaurant};
      if (++attempts === 1 || scenario === 'bounded')
        return {...bound, state: 'waiting', retry_after_seconds: 1};
      return {...rosterFixtureFact, ...bound, planned: [{shift_index: 0, arrived_minute: 542}], outside: []};
    });
    await page.goto('/mobile');
    await page.getByRole('button', {name:'Расписание команды', exact:true}).click();
    const dialog = page.getByRole('dialog', {name:'Wokker Расписание', exact:true});
    await expect(dialog.getByText('Ожидаем данные iiko…')).toBeVisible();
    if (scenario === 'retry') {
      await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
      expect(calls.filter(x=>x.restaurant)).toEqual([
        {restaurant:'alpha',week:'current',plan_only:true},
        {restaurant:'alpha',week:'current',snapshot_day_only:true},
        {restaurant:'alpha',week:'current',refresh_snapshot:true}, {restaurant:'alpha',week:'current',refresh_snapshot:true},
      ]);
    } else {
      await expect(dialog.getByText('Данные о приходе пока недоступны.')).toBeVisible();
      await page.waitForTimeout(1250);
      expect(attempts).toBe(3);
    }
  });
}

async function scheduleVisibility(page, hidden) {
  await page.evaluate(value => {
    Object.defineProperty(document, 'hidden', {configurable:true, value});
    document.dispatchEvent(new Event('visibilitychange'));
  }, hidden);
}

// bfcache/visibility restoration must reauthorize the work screen without
// racing its own request against unrelated, hidden Home previews.
for (const mode of ['return','workspace-revoked','roster-denied','session-ended']) {
  test('restored roster never reads behind-the-dialog Home previews: '+mode,async({page})=>{
    const f=await liveHome(page,'territory_manager',{tuMobile:true,teamSchedule:true});
    const optional=['employee/workdesk','employee/mobile/news','employee/mobile/team','sales/home-preview',
      'control/registry','orders/territory_queue'].sort();
    const optionalReads=()=>f.paths.filter(p=>optional.includes(p)).sort();
    let restoring=false, rosterReads=0, workspaceReads=0;
    await page.route('**/api/portal/mobile/workspace',r=>{
      workspaceReads++;
      if(restoring && (mode==='workspace-revoked' || mode==='roster-denied' && workspaceReads>2))
        return r.fulfill({json:{workdesk_role:'secret_guest',connected_modules:{}}});
      return r.fallback();
    });
    await page.route('**/api/portal/employee/mobile/team-schedule',r=>{
      rosterReads++;
      if(restoring && ['roster-denied','session-ended'].includes(mode))
        return r.fulfill({status:mode==='session-ended'?401:403,json:{}});
      return r.fallback();
    });
    await page.goto('/mobile');
    await expect.poll(optionalReads).toEqual(optional);
    await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
    const dialog=page.getByRole('dialog',{name:'Wokker Расписание'});
    await expect(dialog.getByText('Нет доступных ресторанов.')).toBeVisible();
    await scheduleVisibility(page,true);
    await expect(dialog).toHaveCount(0);
    await expect(page.locator('#sections > *')).toHaveCount(0);
    restoring=true;f.paths.length=0;
    await scheduleVisibility(page,false);
    if(mode==='return'){
      await expect(dialog.getByText('Нет доступных ресторанов.')).toBeVisible();
      expect(workspaceReads).toBe(2);expect(rosterReads).toBe(2);
      expect(optionalReads()).toEqual([]);
      await expect(page.locator('#sections > *')).toHaveCount(0);
      await dialog.getByRole('button',{name:'На портал'}).click();
      await expect.poll(optionalReads).toEqual(optional);
      expect(workspaceReads).toBe(3);
      await expect(page.getByRole('button',{name:'Расписание команды',exact:true})).toBeVisible();
    }else if(mode==='session-ended'){
      await expect(page.locator('#entry')).toBeVisible();
      await expect(page.locator('#status')).toContainText('Войди снова');
      expect(workspaceReads).toBe(2);expect(rosterReads).toBe(2);
      expect(optionalReads()).toEqual([]);
    }else{
      await expect(page.locator('a[href="/api/control/guest/workspace"]')).toBeVisible();
      await expect(page.getByRole('button',{name:'Расписание команды',exact:true})).toHaveCount(0);
      expect(workspaceReads).toBe(mode==='workspace-revoked'?2:3);
      expect(rosterReads).toBe(mode==='workspace-revoked'?1:2);
      expect(optionalReads()).toEqual([]);
    }
    await expect(dialog).toHaveCount(0);
  });
}

for (const scenario of ['restore', 'revoke', 'bfcache']) {
  test('mobile resumes the selected team date after background with fresh authorization: ' + scenario, async ({page}) => {
    await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
    const calls = await teamRosterFixture(page,true,null,null,async body=>({...rosterFixtureFact,
      date:body.attendance_date,restaurant_key:body.restaurant,
      planned:[{shift_index:0,arrived_minute:542}],outside:[]}));
    let grant = true, workspaceReads = 0;
    await page.route('**/api/portal/mobile/workspace',r=>{
      workspaceReads++;
      return r.fulfill({json:{workdesk_role:'territory_manager',position:'Территориальный управляющий',
        connected_modules:{staff:'/employer',...(grant?{team_schedule:'/api/portal/employee/mobile/team-schedule'}:{})}}});
    });
    await page.goto('/mobile');
    await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
    const dialog = page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
    const selector = dialog.getByRole('combobox',{name:'Ресторан',exact:true});
    const days = dialog.getByRole('group',{name:'Дни недели'}).getByRole('button');
    await selector.selectOption('beta');
    await expect(dialog.getByRole('region',{name:/^Город Лефортово,/})).toBeVisible();
    await days.nth(3).click();
    await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
    const before = calls.length, beforeReads = workspaceReads;
    await scheduleVisibility(page,true);
    await expect(page.locator('dialog')).toHaveCount(0);
    if (scenario === 'revoke') grant=false;
    if (scenario === 'bfcache') await page.evaluate(()=>{
      window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));
      window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));
    });
    await scheduleVisibility(page,false);
    if (scenario === 'revoke') {
      await expect(page.getByRole('button',{name:'Расписание команды',exact:true})).toHaveCount(0);
      await expect(dialog).toHaveCount(0);
      expect(calls.length).toBe(before);
      expect(workspaceReads).toBe(beforeReads+1);
      return;
    }
    await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
    await expect(selector).toHaveValue('beta');
    await expect(days.nth(3)).toHaveAttribute('aria-pressed','true');
    expect(workspaceReads).toBe(beforeReads+1);
    expect(calls.slice(-2)).toEqual([
      {restaurant:'beta',week:'current',plan_only:true},
      {restaurant:'beta',week:'current',attendance_date:'2026-12-24'},
    ]);
    await dialog.getByRole('button',{name:'На портал',exact:true}).click();
    const after = calls.length;
    await scheduleVisibility(page,true);
    await scheduleVisibility(page,false);
    await expect(dialog).toHaveCount(0);
    expect(calls.length).toBe(after);
  });
}

test('mobile personal next week resumes after foreground with a fresh request',async({page})=>{
  const calls=[],home=[];
  let workspaces=0;
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.join(frontend,'portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>{
    workspaces++;return r.fulfill({json:{workdesk_role:'employee',position:'Повар',
      connected_modules:{staff:'/employer',personal_week:'/api/portal/mobile/personal-week'}}});
  });
  await page.route('**/api/portal/employee/workdesk',r=>{home.push('staff');return r.fulfill({json:{profile:true}})});
  await page.route('**/api/portal/employee/mobile/news',r=>{home.push('news');return r.fulfill({json:{items:[]}})});
  await page.route('**/api/portal/mobile/personal-week/*',r=>{
    const which = new URL(r.request().url()).pathname.split('/').pop(); calls.push(which);
    const first = which==='next'?28:21;
    return r.fulfill({json:{restaurant:'Тестовый ресторан',today:'2026-12-25',days:Array.from({length:7},(_,i)=>({
      date:new Date(Date.UTC(2026,11,first+i)).toISOString().slice(0,10),shifts:[[600,1200]]}))}});
  });
  await page.goto('/mobile');
  await expect.poll(()=>home.length).toBe(2);
  await page.getByRole('button',{name:'Моё расписание',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Моё расписание',exact:true});
  await dialog.getByRole('button',{name:'Следующая',exact:true}).click();
  await expect(dialog.locator('.personal-shift-restaurant').first()).toHaveText('Тестовый ресторан');
  await scheduleVisibility(page,true);
  await expect(dialog).toHaveCount(0);
  await scheduleVisibility(page,false);
  await expect(dialog.getByRole('button',{name:'Следующая',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(dialog.locator('.personal-shift-restaurant').first()).toHaveText('Тестовый ресторан');
  expect(calls).toEqual(['current','next','next']);
  expect(home).toEqual(['staff','news']);expect(workspaces).toBe(2);
  await dialog.getByRole('button',{name:'Назад',exact:true}).click();
  await expect.poll(()=>home.length).toBe(4);
  expect(home).toEqual(['staff','news','staff','news']);expect(workspaces).toBe(3);
});


for(const [width,medbooks,teamSchedule,role] of [[390,true,true,'territory_manager'],[320,true,true,'territory_manager'],[390,false,true,'territory_manager'],[390,true,false,'territory_manager'],[390,true,true,'owner'],[390,false,false,'territory_manager']]){
  test(`mobile workdesk tile layout and grants: ${width}/${medbooks}/${teamSchedule}/${role}`,async({page})=>{
    await page.setViewportSize({width,height:844});
    const fixture=await liveHome(page,role,{medbooks,teamSchedule,tuMobile:true});
    await page.goto('/mobile');
    const grid=page.locator('#sections');
    await expect(grid.getByRole('link',{name:'Заказы',exact:true})).toBeVisible();
    const books=grid.getByRole('link',{name:'Медкнижки',exact:true});
    const roster=grid.getByRole('button',{name:'Расписание команды',exact:true});
    await expect(books).toHaveCount(medbooks?1:0);
    await expect(roster).toHaveCount(teamSchedule?1:0);
    expect(fixture.paths.filter(p=>/medbook|team-schedule/.test(p))).toEqual([]);
    if(medbooks){
      await expect(books).toHaveAttribute('href','/mobile/medbooks');
      await expect(books).toHaveAccessibleDescription('Документы сотрудников');
      await expect(books.locator('.glyph')).toHaveCSS('color','rgb(16, 87, 104)');
      if(!teamSchedule){
        const box=await books.boundingBox(), gridBox=await grid.boundingBox();
        expect(Math.abs(box.width-gridBox.width)).toBeLessThan(1.1);
      }
    }
    if(teamSchedule){
      await expect(roster).toHaveAccessibleDescription('Смены ресторанов');
      await expect(roster.locator('.glyph')).toHaveCSS('color','rgb(128, 75, 13)');
      const rosterBox=await roster.boundingBox(), gridBox=await grid.boundingBox();
      if(width>350&&medbooks){
        const booksBox=await books.boundingBox();
        expect(Math.abs(rosterBox.y-booksBox.y)).toBeLessThan(1);
        expect(Math.abs(rosterBox.width-booksBox.width)).toBeLessThan(1);
        expect(Math.abs(rosterBox.height-booksBox.height)).toBeLessThan(1);
        expect(rosterBox.x).toBeGreaterThan(booksBox.x + booksBox.width);
        expect(await roster.locator('.glyph path').getAttribute('d')).not.toBe(await books.locator('.glyph path').getAttribute('d'));
      }else{
        expect(Math.abs(rosterBox.width-gridBox.width)).toBeLessThan(1.1);
        if(medbooks)expect(rosterBox.y).toBeGreaterThan((await books.boundingBox()).y);
      }
      expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
      await roster.click();
      const dialog=page.getByRole('dialog',{name:'Wokker Расписание'});
      await expect(dialog.getByText('Нет доступных ресторанов.')).toBeVisible();
      expect(fixture.paths.filter(p=>p==='employee/mobile/team-schedule')).toHaveLength(1);
      await dialog.getByRole('button',{name:'На портал'}).click();
      await expect(dialog).toHaveCount(0);
    }
  });
}


// A slow upstream attendance response must never hold the published plan.
for (const deniedStatus of [403, 401]) test('Team roster: paint plan before iiko; ignore switched response; revoke '+deniedStatus, async ({page}) => {
  const endpoint = '/api/portal/employee/mobile/team-schedule';
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  const today = '2026-12-25';
  const start = new Date(today+'T12:00:00Z');
  start.setUTCDate(start.getUTCDate()-(start.getUTCDay()+6)%7);
  const dates = Array.from({length:7},(_,i)=>new Date(start.getTime()+i*86400000).toISOString().slice(0,10));
  const plan = key => ({restaurant:key==='a'?'Ресторан А':'Ресторан Б',today,history_available:true,attendance_available:true,days:dates.map(date=>({date,shifts:[{employee:key==='a'?'Сотрудник А':'Сотрудник Б',position:'Повар',start:600,end:1200}]}))});
  let releaseA, releaseB, aRequests=0, bRequests=0, aCompleted=false;
  const gateA=new Promise(resolve=>releaseA=resolve), gateB=new Promise(resolve=>releaseB=resolve);
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.resolve(__dirname,'../../frontend/portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{workdesk_role:'manager',connected_modules:{staff:'/employer',team_schedule:endpoint}}}));
  await page.route('**/api/portal/employee/**',r=>r.fulfill({json:{}}));
  await page.route('**'+endpoint,async r=>{
    const q=r.request().postDataJSON();
    if (!q.restaurant) return r.fulfill({json:{restaurants:[{key:'a',name:'Ресторан А'},{key:'b',name:'Ресторан Б'}]}});
    if(q.plan_only===true) return r.fulfill({json:plan(q.restaurant)});
    if(q.snapshot_day_only===true) {const p=plan(q.restaurant);return r.fulfill({json:{restaurant:p.restaurant,restaurant_key:q.restaurant,today,day:p.days.find(d=>d.date===today),attendance_refresh_available:true,history_available:true}});}
    if(q.restaurant==='a') {
      ++aRequests; await gateA;
      const p=plan('a'); p.days.find(d=>d.date===today).attendance={version:1,date:today,restaurant_key:'a',state:'ready',as_of:'2026-12-25T09:00:00Z',mapped_only:true,planned:[{shift_index:0,arrived_minute:0}],outside:[]};
      await r.fulfill({json:p}); aCompleted=true; return;
    }
    ++bRequests; await gateB;
    return r.fulfill({status:deniedStatus,json:{}});
  });
  try {
    await page.goto('/mobile');
    await page.getByRole('button',{name:'Расписание команды'}).click();
    const panel=page.getByRole('dialog');
    await expect(panel.getByText('Сотрудник А')).toBeVisible();
    await expect(panel.getByText('Загружаем явки…')).toBeVisible();
    await expect.poll(()=>aRequests).toBe(1);
    await expect(panel.getByText('подтверждено')).toHaveCount(0);
    await panel.locator('#team-roster-restaurant').selectOption('b');
    await expect(panel.getByText('Сотрудник Б')).toBeVisible();
    await expect.poll(()=>bRequests).toBe(1);
    releaseA(); await expect.poll(()=>aCompleted).toBe(true);
    await expect(panel.getByText('Сотрудник А')).toHaveCount(0);
    await expect(panel.getByText('подтверждено')).toHaveCount(0);
    releaseB();
    if(deniedStatus===403) await expect(panel.getByText('Расписание команды недоступно.')).toBeVisible();
    else await expect(panel).toHaveCount(0);
    await expect(page.getByText('Сотрудник Б')).toHaveCount(0);
  } finally { releaseA(); releaseB(); }
});


for (const state of ['ready','stale','empty_stale','wrong_scope','new_plan','technical_unavailable']) test('Snapshot-only: '+state+' avoids upstream unless required',async({page})=>{
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  const api='/api/portal/employee/mobile/team-schedule';
  const calls=[];
  let releaseRefresh;
  const gate=new Promise(resolve=>releaseRefresh=resolve);
  const base={restaurant:'Метрополис',today:'2026-12-25',history_available:true,attendance_available:true,
    days:Array.from({length:7},(_,i)=>({date:'2026-12-'+(21+i),shifts:[
      {employee:'Тестовый А',position:'Кассир',start:540,end:1260},
      {employee:'Тестовый Б',position:'Повар',start:540,end:1260}]}))};
  function result(fact){const data=JSON.parse(JSON.stringify(base));data.days[4].attendance=fact;return data;}
  const fresh={version:1,date:'2026-12-25',restaurant_key:'alpha',state:'ready',mapped_only:true,as_of:'2026-12-25T09:00:00Z',planned:[{shift_index:0,arrived_minute:542}],outside:[]};
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.join(frontend,'portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{workdesk_role:'territory_manager',position:'Территориальный управляющий',connected_modules:{staff:'/employer',team_schedule:api}}}));
  await page.route('**'+api,async r=>{
    const body=r.request().postDataJSON();calls.push(body);
    if(!body.restaurant) return r.fulfill({json:{restaurants:[{key:'alpha',name:'Метрополис'}]}});
    if(body.plan_only) return r.fulfill({json:base});
    if(body.snapshot_day_only) {const p=['ready','wrong_scope','new_plan'].includes(state)?result(fresh):['stale','technical_unavailable'].includes(state)?result({...fresh,state:'stale',as_of:'2026-12-25T08:54:00Z'}):base;
      if(state==='new_plan') {p.days[4].shifts.reverse();p.days[4].attendance.planned=[{shift_index:1,arrived_minute:542}];}
      return r.fulfill({json:{restaurant:p.restaurant,restaurant_key:state==='wrong_scope'?'beta':body.restaurant,today:p.today,day:p.days[4],attendance_refresh_available:true,history_available:true}});}
    await gate;
    if(state==="technical_unavailable") return r.fulfill({status:503,json:{error:"temporarily_unavailable"}});
    return r.fulfill({json:result({...fresh,planned:[...fresh.planned,{shift_index:1,arrived_minute:551}]})});
  });
  try {
    await page.goto('/mobile'); await page.getByRole('button',{name:'Расписание команды',exact:true}).click();
    const panel=page.getByRole('dialog',{name:'Wokker Расписание',exact:true});
    await expect(panel.getByText('Тестовый А')).toBeVisible();
    if(state==='wrong_scope') {
      await expect(panel.getByText('Данные о приходе пока недоступны.')).toBeVisible();
      await expect(ledgerFactTime(panel,'Приход: 09:02')).toHaveCount(0);
      expect(calls.filter(c=>c.refresh_snapshot)).toHaveLength(0);
      return;
    }
    if(state==='ready'||state==='new_plan') {
      await expect(ledgerFactTime(panel.locator('li').filter({hasText:'Тестовый А'}),'Приход: 09:02')).toBeVisible();
      await expect(ledgerFactTime(panel.locator('li').filter({hasText:'Тестовый Б'}),'Приход: 09:02')).toHaveCount(0);
      expect(calls.filter(c=>c.restaurant)).toEqual([{restaurant:'alpha',week:'current',plan_only:true},{restaurant:'alpha',week:'current',snapshot_day_only:true}]);
      return;
    }
    await expect.poll(()=>calls.filter(c=>c.refresh_snapshot)).toHaveLength(1);
    if(state==='stale'||state==='technical_unavailable') {
      await expect(panel.getByText('Последние данные iiko · 11:54')).toBeVisible();
      await expect(panel.getByText('Обновляем явки. Пока показаны последние сохранённые отметки.')).toBeVisible();
      await expect(ledgerFactTime(panel,'Приход: 09:02')).toBeVisible();
    } else await expect(ledgerFactTime(panel,'Приход: 09:02')).toHaveCount(0);
    await expect(panel.getByText('Факт не подтверждён',{exact:true})).toHaveCount(0);
    await expect(panel.getByText(/подтверждено|Отметок пока нет/)).toHaveCount(0);
    releaseRefresh();
    if(state==='technical_unavailable') {
      await expect(panel.getByText('Данные о приходе пока недоступны.')).toBeVisible();
      await expect(panel.getByText('Тестовый А')).toBeVisible();
      await expect(ledgerFactTime(panel,'Приход: 09:02')).toHaveCount(0);
      await expect(panel.getByText('Последние данные iiko · 11:54')).toHaveCount(0);
      // Re-entering the same day asks the server again instead of replaying the old retained observation.
      await panel.getByRole('group',{name:'Дни недели'}).getByRole('button').nth(4).click();
      await expect.poll(()=>calls.filter(c=>c.snapshot_day_only)).toHaveLength(2);
      await expect(panel.getByText('Данные о приходе пока недоступны.')).toBeVisible();
      await expect(ledgerFactTime(panel,'Приход: 09:02')).toHaveCount(0);
      return;
    }
    await expect(ledgerFactTime(panel,'Приход: 09:11')).toBeVisible();
    await expect(panel.getByText('Последние данные iiko · 11:54')).toHaveCount(0);
    expect(calls.filter(c=>c.refresh_snapshot)).toHaveLength(1);
  } finally {releaseRefresh();}
});

for (const mode of ["fresh","no_plan","miss","denied","race","date_race","history_today_switch","history_today_resume"]) test("One trip roster today: "+mode,async({page})=>{
  const api="/api/portal/employee/mobile/team-schedule", today="2026-12-25";
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  const pts=[{key:"a",name:"Точка А"},{key:"b",name:"Точка Б"}], calls=[];
  if (mode==="history_today_resume") await page.clock.setFixedTime(new Date(rosterFixtureNow));
  const gate={}; gate.wait=new Promise(resolve=>gate.release=resolve);
  function day(key,date,withFact=true) {
    const arrived=["date_race","history_today_switch","history_today_resume"].includes(mode) && date!==today ? 607 : 542;
    const name=key==="a"?"Запись А":"Запись Б";
    const emptyPlan=mode==="no_plan" && date===today;
    return {date,shifts:emptyPlan?null:[{employee:name,position:"Повар",start:540,end:1080}],
      ...(withFact?{attendance:{version:1,date,restaurant_key:key,state:"ready",as_of:"2026-12-25T09:00:00Z",mapped_only:true,
        ...(emptyPlan?{actual_only:[{name,position:"Повар",arrived_minute:arrived}]}:{planned:[{shift_index:0,arrived_minute:arrived}],outside:[]})}}:{})};
  }
  await page.route(url=>url.pathname==="/mobile",r=>r.fulfill({path:path.join(frontend,"portal-mobile.html")}));
  await page.route("**/api/portal/mobile/workspace",r=>r.fulfill({json:{workdesk_role:"owner",position:"Руководитель проекта",
    connected_modules:{staff:"/employer",team_schedule:api,team_schedule_today:true}}}));
  await page.route("**"+api,async r=>{
    const q=r.request().postDataJSON();calls.push(q);
    const key=q.restaurant||"a",restaurant=pts.find(p=>p.key===key).name;
    if(q.open_today||q.snapshot_day_only) {
      if(mode==="race" && key==="b") await gate.wait;
      if(mode==="denied" && key==="b") return r.fulfill({status:403,json:{}});
      return r.fulfill({json:{...(q.open_today?{restaurants:pts}:{}),restaurant,restaurant_key:key,today,
        day:day(key,today,!["miss","date_race"].includes(mode)),attendance_refresh_available:true,history_available:true}});
    }
    if(q.refresh_snapshot) await gate.wait;
    // The full week and history are never prerequisites for opening today.
    return r.fulfill({json:{restaurant,today,history_available:true,attendance_available:true,days:Array.from({length:7},(_,i)=>
      day(key,"2026-12-"+(21+i),(q.refresh_snapshot===true && i===4) || q.attendance_date==="2026-12-"+(21+i)))}});
  });
  const switchB={restaurant:"b",week:"current",snapshot_day_only:true};
  try {
    await page.goto("/mobile");
    await page.getByRole("button",{name:"Расписание команды",exact:true}).click();
    const d=page.getByRole("dialog"),sel=d.locator("#team-roster-restaurant");
    await expect(d.getByText("Запись А",{exact:true})).toBeVisible();
    if(mode==="miss"||mode==="date_race"){
      await expect.poll(()=>calls.length).toBe(2);
      expect(calls).toEqual([{open_today:true},{restaurant:"a",week:"current",refresh_snapshot:true}]);
      if(mode==="date_race"){
        await d.getByRole("group",{name:"Дни недели"}).getByRole("button").nth(3).click();
        await expect.poll(()=>calls.length).toBe(4);
        expect(calls.slice(2)).toEqual([{restaurant:"a",week:"current",plan_only:true},
          {restaurant:"a",week:"current",attendance_date:"2026-12-24"}]);
        await expect(ledgerFactTime(d,"Приход: 10:07")).toBeVisible();
        const finished=page.waitForResponse(resp=>new URL(resp.url()).pathname===api && resp.request().postDataJSON()?.refresh_snapshot===true);
        gate.release();await (await finished).finished();
        await expect(ledgerFactTime(d,"Приход: 10:07")).toBeVisible();
        await expect(d.getByRole("group",{name:"Дни недели"}).getByRole("button").nth(3)).toHaveAttribute("aria-pressed","true");
        await expect(ledgerFactTime(d,"Приход: 09:02")).toHaveCount(0);
        return;
      }
      gate.release();await expect(ledgerFactTime(d,"Приход: 09:02")).toBeVisible();return;
    }
    await expect(ledgerFactTime(d,"Приход: 09:02")).toBeVisible();
    expect(calls).toEqual([{open_today:true}]);
    if(mode==="history_today_switch" || mode==="history_today_resume"){
      const days=d.getByRole("group",{name:"Дни недели"}).getByRole("button");
      await days.nth(3).click();
      await expect.poll(()=>calls.filter(q=>q.attendance_date)).toHaveLength(1);
      await expect(days.nth(3)).toHaveAttribute("aria-pressed","true");
      await expect(ledgerFactTime(d,"Приход: 10:07")).toBeVisible();
      await days.nth(4).click();
      await expect.poll(()=>calls.filter(q=>q.restaurant==="a" && q.snapshot_day_only)).toHaveLength(1);
      await expect(ledgerFactTime(d,"Приход: 09:02")).toBeVisible();
      if(mode==="history_today_resume"){
        const before=calls.length;
        await scheduleVisibility(page,true);
        await expect(d).toHaveCount(0);
        await scheduleVisibility(page,false);
        await expect(ledgerFactTime(d,"Приход: 09:02")).toBeVisible();
        await expect(days.nth(4)).toHaveAttribute("aria-pressed","true");
        await expect(sel).toHaveValue("a");
        expect(calls.slice(before)).toEqual([{open_today:true,restaurant:"a"}]);
        return;
      }
      await sel.selectOption("b");
      await expect(d.getByText("Запись Б",{exact:true})).toBeVisible();
      await expect(days.nth(4)).toHaveAttribute("aria-pressed","true");
      expect(calls.filter(q=>q.restaurant==="b")).toEqual([switchB]);
      return;
    }
    await sel.selectOption("b");
    if(mode==="denied"){
      await expect(d.getByText("Расписание команды недоступно.")).toBeVisible();
      await expect(d.getByText("Запись А")).toHaveCount(0);
    }else if(mode==="race"){
      await expect.poll(()=>calls.length).toBe(2);
      await sel.selectOption("a");gate.release();
      await expect(d.getByText("Запись А",{exact:true})).toBeVisible();
      await expect(d.getByText("Запись Б")).toHaveCount(0);
      expect(calls).toEqual([{open_today:true},switchB,{...switchB,restaurant:"a"}]);return;
    }else{
      await expect(d.getByText("Запись Б",{exact:true})).toBeVisible();
      await expect(ledgerFactTime(d,"Приход: 09:02")).toBeVisible();
    }
    expect(calls).toEqual([{open_today:true},switchB]);
  } finally { gate.release(); }
});


test('fast roster diagnostics use the server grant and measured stale source only on explicit click',async({page})=>{
  const api="/api/portal/employee/mobile/team-schedule",today="2026-12-25";
  const points=[{key:"a",name:"Точка А"},{key:"b",name:"Точка Б"}], calls=[];
  let granted=true, reportAllowed=true;
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  await page.route(url=>url.pathname==="/mobile",r=>r.fulfill({path:path.join(frontend,"portal-mobile.html")}));
  await page.route("**/api/portal/mobile/workspace",r=>r.fulfill({json:{workdesk_role:"owner",position:"Руководитель проекта",
    connected_modules:{staff:"/employer",team_schedule:api,team_schedule_today:true}}}));
  await page.route("**"+api,r=>{
    const q=r.request().postDataJSON();calls.push(q);
    if(q.cache_coverage===true){
      expect(q).toEqual({cache_coverage:true});
      if(reportAllowed==="windowOnly")return r.fulfill({json:{state:"unavailable",
        mapping_window:{valid_from:"2026-12-20",valid_until:"2026-12-24",state:"expired"}}});
      if(!reportAllowed)return r.fulfill({status:403,json:{error:"forbidden"}});
      const header={restaurant:"Тестовая точка",mapped:3,unmapped_active_cards:1,eligible:3};
      const missing={restaurant:"Точка без карты",state:"unmapped_restaurant",mapping_reason:"point_unmapped"};
      return r.fulfill({json:{state:"measured",mapping_basis:"base_only",gate_points:2,excluded_inactive_points:1,
        mapping_window:{valid_from:"2026-12-20",valid_until:"2026-12-27",state:"current"},days:[
        {date:today,points:[{...header,state:"stale_positive",observed_at:today+"T08:54:00Z",upstream_rows:4,upstream_distinct:3,projected:2,reconciliation:"partial",projection_gap:1},missing]},
        {date:"2026-12-24",points:[{...header,state:"stale_empty_unusable",observed_at:today+"T08:53:00+00:00",upstream_rows:0,upstream_distinct:0,projected:null},missing]}
      ]}});
    }
    const key=q.restaurant||"a",restaurant=points.find(p=>p.key===key).name;
    expect(q.open_today===true || q.snapshot_day_only===true).toBe(true);
    const day={date:today,shifts:[{employee:key==="a"?"Запись А":"Запись Б",position:"Повар",start:540,end:1080}]};
    if(granted) {
      day.attendance_cache_coverage_allowed=true;
      day.attendance={version:1,date:today,restaurant_key:key,state:"ready",as_of:today+"T09:00:00Z",mapped_only:true,planned:[{shift_index:0,arrived_minute:542}],outside:[]};
    }
    return r.fulfill({json:{...(q.open_today?{restaurants:points}:{}),restaurant,restaurant_key:key,today,day,
      ...(granted?{attendance_refresh_available:true,history_available:true}:{})}});
  });
  await page.goto("/mobile");
  await page.getByRole("button",{name:"Расписание команды",exact:true}).click();
  const dialog=page.getByRole("dialog"),selector=dialog.locator("#team-roster-restaurant");
  const summary=dialog.locator("summary").filter({hasText:"Диагностика iiko"});
  await expect(dialog.getByText("Запись А",{exact:true})).toBeVisible();
  expect(calls).toEqual([{open_today:true}]);
  await summary.click();
  const diagnostics=summary.locator(".."),button=diagnostics.getByRole("button",{name:"Проверить сохранённые явки"});
  await expect(button).toBeVisible();
  await expect(diagnostics.getByText("Сопоставлено в этой точке", {exact:false})).toHaveCount(0);
  expect(calls).toEqual([{open_today:true}]);
  await button.click();
  await expect(diagnostics.getByText("Важно: отчёт только по базовой карте. Дополнительные проверенные привязки и их снимки здесь не учтены.",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Базовая карта: 2026-12-20 — 2026-12-27 включительно · в действующем периоде. Это срок карты, не факт получения явок.",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Активных точек в проверке: 2",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Неактивных точек исключено: 1",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("До конца проверенного периода карты: 2 дн. Требуется новая сверка.",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Свежие снимки: 0 · устаревшие: 1 · без свежего или сохранённого снимка: 1",{exact:true}).first()).toBeVisible();
  const missingToday=diagnostics.getByText("Точка без карты: Ресторан не сопоставлен",{exact:true}).first();
  await missingToday.click();
  await expect(missingToday.locator("..").getByText("В карте нет этой точки.",{exact:true})).toBeVisible();
  await diagnostics.getByText("Тестовая точка: Сохранённые отметки старше 5 минут · базовая карта неполная",{exact:true}).click();
  await expect(diagnostics.getByText("Ответ iiko на 11:54 МСК (время сохранённого снимка), не текущие данные.",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Строк iiko: 4 · сотрудников iiko: 3 · в снимке: 2",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Расхождение при обработке: число сотрудников, не вошедших в снимок из ответа iiko, — 1. Это не отсутствие на смене.",{exact:true})).toBeVisible();
  await diagnostics.getByText("Вчера · 2026-12-24",{exact:true}).click();
  await diagnostics.getByText("Тестовая точка: Пустой снимок устарел · базовая карта неполная",{exact:true}).click();
  await expect(diagnostics.getByText("Ответ iiko на 11:53 МСК (время сохранённого снимка), не текущие данные.",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Строк iiko: 0 · сотрудников iiko: 0 · в снимке: —",{exact:true})).toBeVisible();
  await selector.selectOption("b");
  await expect(dialog.getByText("Запись Б",{exact:true})).toBeVisible();
  expect(calls).toEqual([{open_today:true},{cache_coverage:true},{restaurant:"b",week:"current",snapshot_day_only:true}]);
  await summary.click();
  await expect(button).toBeVisible();
  reportAllowed="windowOnly";
  await button.click();
  await expect(diagnostics.getByText("Базовая карта: 2026-12-20 — 2026-12-24 включительно · срок истёк. Это срок карты, не факт получения явок.",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Охват сейчас не измерен.",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Строк iiko:",{exact:false})).toHaveCount(0);
  reportAllowed=false;
  await button.click();
  await expect(diagnostics.getByText("Охват сейчас не измерен.",{exact:true})).toBeVisible();
  await expect(diagnostics.getByText("Базовая карта:",{exact:false})).toHaveCount(0);
  await expect(diagnostics.getByText("Строк iiko:",{exact:false})).toHaveCount(0);
  granted=false;
  await selector.selectOption("a");
  await expect(dialog.getByText("Запись А",{exact:true})).toBeVisible();
  await expect(summary).toHaveCount(0);
  await expect(dialog.getByRole("button",{name:"Проверить сохранённые явки"})).toHaveCount(0);
  expect(calls).toEqual([{open_today:true},{cache_coverage:true},{restaurant:"b",week:"current",snapshot_day_only:true},
    {cache_coverage:true},{cache_coverage:true},{restaurant:"a",week:"current",snapshot_day_only:true}]);
});

test('current-day attendance refresh shows the authorized plan first and discards late/denied/foreign facts',async({page})=>{
  const api='/api/portal/employee/mobile/team-schedule';
  const date='2026-12-25',points=[{key:'alpha',name:'Альфа'},{key:'beta',name:'Бета'}];let mode='delay',calls=[],slots=[];
  await page.addInitScript(ts=>{Date.now=()=>ts},Date.parse(date+'T09:01:00Z'));
  const apiResult=(k,ready=false,waiting=false)=>({date,
    shifts:[{employee:k==='alpha'?'Сотрудник А':'Сотрудник Б',position:'Повар',start:540,end:1080}],
    ...(ready||waiting?{attendance:waiting?{version:1,state:'waiting',date,restaurant_key:k,retry_after_seconds:20}:
      {version:1,state:'ready',date,restaurant_key:k,as_of:date+'T09:00:00Z',mapped_only:true,planned:[{shift_index:0,arrived_minute:542}],outside:[]}}:{})});
  const who={workdesk_role:'super_admin',connected_modules:{staff:'/employer',team_schedule:api,team_schedule_today:true}};
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({contentType:'text/html',
    body:fs.readFileSync(path.join(frontend,'portal-mobile.html'),'utf8').replace('wokker-mobile-boot" content=""','wokker-mobile-boot" content="'+JSON.stringify(who).replaceAll('"','&quot;')+'"')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:who}));

  await page.route('**'+api,async r=>{
    const q=r.request().postDataJSON(), k=q.restaurant||'alpha', tag=q.open_today?'entry':q.snapshot_day_only?'cache':q.refresh_today_only?'day':q.refresh_snapshot?'week':'unexpected';
    const restaurant=points.find(p=>p.key===k).name;
    calls.push([k,tag]);const ok=json=>r.fulfill({headers:{'cache-control':'private, no-store'},json});
    if(tag==='entry'||tag==='cache')return ok({...(tag==='entry'?{restaurants:points}:{}),restaurant,restaurant_key:k,today:date,
      day:apiResult(k,mode==='hit'),attendance_refresh_available:true,attendance_refresh_day_available:mode!=='legacy'});
    if(tag==='day') {
      expect(q.work_date).toBe(date);expect(q.week).toBe('current');
      if(mode==='delay' && k==='alpha')await new Promise(resolve=>slots.push(resolve));
      if(mode==='denied')return r.fulfill({status:403,json:{error:'deny'}});
      return ok({restaurant,restaurant_key:mode==='wrong-key'?'foreign':k,today:date,
        day:{...apiResult(k,true),...(mode==='wrong-date'?{date:'2026-12-24'}:{})},history_available:true});
    }
    expect(tag).toBe('week');
    return ok({restaurant,today:date,days:Array.from({length:7},(_,i)=>({...apiResult(k,true),date:'2026-12-'+(21+i)}))});
  });
  const tile=page.locator('[data-module="team-schedule"]'), dialog=page.getByRole('dialog',{name:'Wokker Расписание'}), pick=dialog.getByRole('combobox',{name:'Ресторан'});
  await page.goto('/mobile');await tile.click();
  await expect(dialog.getByText('Сотрудник А',{exact:true})).toBeVisible();
  await expect.poll(()=>slots.length).toBe(1);
  expect(calls).toEqual([['alpha','entry'],['alpha','day']]);
  // Selected restaurant changes while alpha's provider response is still withheld.
  mode='hit';await pick.selectOption('beta');await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
  expect(calls.at(-1)).toEqual(['beta','cache']);
  slots[0]();await expect(dialog.getByText('Сотрудник Б',{exact:true})).toBeVisible();
  await expect(dialog.getByText('Сотрудник А',{exact:true})).toHaveCount(0);
  mode='good';calls=[];await pick.selectOption('alpha');await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
  expect(calls).toEqual([['alpha','cache'],['alpha','day']]);
  mode='legacy';calls=[];await pick.selectOption('beta');await expect(ledgerFactTime(dialog,'Приход: 09:02')).toBeVisible();
  expect(calls).toEqual([['beta','cache'],['beta','week']]);
  mode='wrong-key';await pick.selectOption('alpha');await expect(dialog.getByText('Данные о приходе пока недоступны.')).toBeVisible();
  await expect(ledgerFactTime(dialog,'Приход: 09:02')).toHaveCount(0);
  mode='wrong-date';await pick.selectOption('beta');await expect(dialog.getByText('Данные о приходе пока недоступны.')).toBeVisible();
  await expect(ledgerFactTime(dialog,'Приход: 09:02')).toHaveCount(0);
  mode='denied';await pick.selectOption('alpha');await expect(dialog.getByText('Расписание команды недоступно.')).toBeVisible();
  await expect(dialog.getByText('Сотрудник А',{exact:true})).toHaveCount(0);
});


for (const mode of ["fresh","ordinary","bad_token","point_switch","date_switch","plan_refresh","denied","stale"]) test("Explicit shift mapping: "+mode,async({page})=>{
  const api="/api/portal/employee/mobile/team-schedule",today="2026-12-25",points=[{key:"a",name:"Точка А"},{key:"b",name:"Точка Б"}],calls=[];
  let releaseDiagnostic,releaseRefresh;
  const diagnosticGate=new Promise(resolve=>releaseDiagnostic=resolve);
  const refreshGate=new Promise(resolve=>releaseRefresh=resolve);
  const token=(k,d,fresh=false)=>(fresh?"f":k==="b"?"b":d===today?"a":"c").repeat(64);
  const day=(key,date,fresh=false)=>({date,
    ...(mode==="fresh"?{attendance:{...rosterFixtureFact,date,restaurant_key:key,mapped_only:true,planned:[],outside:[],
      unlinked:[{name:"Факт без строки плана",position:"Повар",arrived_minute:541}]}}:{}),
    shifts:[
      {employee:fresh?"Новая запись":key==="b"?"Запись Б":"Одинаковая запись",position:"Повар",start:540,end:1080},
      {employee:"Одинаковая запись",position:"Повар",start:540,end:1080},
      {employee:"Третья запись",position:"Повар",start:550,end:1080},
      {employee:"Четвёртая запись",position:"Повар",start:560,end:1080}],
    ...(mode==="ordinary"?{}:{mapping_plan:token(key,date,fresh)})});
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  await page.route(url=>url.pathname==="/mobile",r=>r.fulfill({path:path.join(frontend,"portal-mobile.html")}));
  await page.route("**/api/portal/mobile/workspace",r=>r.fulfill({json:{
    workdesk_role:mode==="ordinary"?"territory_manager":"owner",position:"Повар",
    connected_modules:{staff:"/employer",team_schedule:api,team_schedule_today:true}}}));
  await page.route("**"+api,async r=>{
    const q=r.request().postDataJSON();calls.push(q);
    const key=q.restaurant||"a",restaurant=points.find(p=>p.key===key).name;
    if(q.check_shift_mapping){
      await diagnosticGate;
      if(mode==="denied") return r.fulfill({status:403,json:{}});
      if(mode==="stale") return r.fulfill({status:409,json:{error:"plan_changed"}});
      return r.fulfill({json:{mapping_plan:mode==="bad_token"?"d".repeat(64):q.mapping_plan,
        statuses:["mapped","unmapped","ineligible","unchecked"]}});
    }
    if(q.refresh_snapshot){
      await refreshGate;
      return r.fulfill({json:{restaurant,today,days:Array.from({length:7},(_,i)=>day(key,"2026-12-"+(21+i),true))}});
    }
    if(q.open_today||q.snapshot_day_only){
      return r.fulfill({json:{...(q.open_today?{restaurants:points}:{}),restaurant,restaurant_key:key,today,day:day(key,today),
        ...(mode==="plan_refresh"?{attendance_refresh_available:true}:{})}});
    }
    return r.fulfill({json:{restaurant,today,days:Array.from({length:7},(_,i)=>day(key,"2026-12-"+(21+i)))}});
  });
  const done=()=>page.waitForResponse(r=>new URL(r.url()).pathname===api &&
       r.request().postDataJSON()?.check_shift_mapping===true);
  try{
    await page.goto("/mobile");
    await page.getByRole("button",{name:"Расписание команды",exact:true}).click();
    const d=page.getByRole("dialog",{name:"Wokker Расписание",exact:true});
    const button=d.getByRole("button",{name:"Проверить сопоставление смен",exact:true});
    await expect(d.getByText("Одинаковая запись",{exact:true})).toHaveCount(2);
    expect(calls.filter(q=>q.check_shift_mapping)).toHaveLength(0);
    if(mode==="ordinary") { await expect(button).toHaveCount(0);expect(calls).toEqual([{open_today:true}]);return; }
    await button.click();
    await expect(button).toBeDisabled();
    await expect.poll(()=>calls.filter(q=>q.check_shift_mapping)).toEqual([
      {check_shift_mapping:true,restaurant:"a",work_date:today,mapping_plan:token("a",today)}]);
    if (mode==="point_switch") {
      await d.getByRole("combobox",{name:"Ресторан",exact:true}).selectOption("b");
      await expect(d.getByText("Запись Б",{exact:true})).toBeVisible();
    }
    if (mode==="date_switch") {
      await d.getByRole("group",{name:"Дни недели"}).getByRole("button").nth(3).click();
      await expect(d.getByRole("group",{name:"Дни недели"}).getByRole("button").nth(3)).toHaveAttribute("aria-pressed","true");
      await expect(button).toBeEnabled();
    }
    if (mode==="plan_refresh") {
      await expect.poll(()=>calls.filter(q=>q.refresh_snapshot)).toHaveLength(1);
      releaseRefresh();
      await expect(d.getByText("Новая запись",{exact:true})).toBeVisible();
    }
    const completed=done();
    releaseDiagnostic();
    await (await completed).finished();
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    if(mode==="fresh"){
      const rows=d.locator(".team-roster-shifts").first().locator("li");
      for(const [i,label] of ["сопоставлен","нет в карте","не допущен","не проверено"].entries())
        await expect(rows.nth(i).locator(".roster-mapping-state")).toHaveText("iiko: "+label);
      await expect(d.getByText(/Оно не подтверждает приход или уход/)).toBeVisible();
      const detached=d.locator("li").filter({hasText:"Факт без строки плана"});
      await expect(detached).toHaveCount(1);
      await expect(detached.locator(".roster-mapping-state")).toHaveCount(0);
      expect(calls).toHaveLength(2);
    }else if(mode==="denied"){
      await expect(d.getByText("Расписание команды недоступно.")).toBeVisible();
      await expect(d.getByText("Одинаковая запись",{exact:true})).toHaveCount(0);
    }else if(mode==="stale"){
      await expect(d.getByText("Расписание изменилось. Открой этот день заново.")).toBeVisible();
    }else if(mode==="bad_token"){
      await expect(d.getByText("Сопоставление сейчас не проверено.")).toBeVisible();
    }
    if(mode!=="fresh")await expect(d.locator(".roster-mapping-state")).toHaveCount(0);
  }finally{releaseDiagnostic();releaseRefresh();}
});

test("approved same-home facts remain selected-point only across date and portal navigation",async({page})=>{
  const api="/api/portal/employee/mobile/team-schedule",today="2026-12-25",yesterday="2026-12-24";
  const points=[{key:"a",name:"Точка А"},{key:"b",name:"Точка Б"}],calls=[];
  const token=(k,d)=>(k==="b"?"b":d===today?"a":"c").repeat(64);
  const day=(k,d,measured=false)=>({date:d,mapping_plan:token(k,d),
    shifts:[{employee:k==="a"?"Новая привязка плана":"Другой ресторан",position:"Повар",start:540,end:1080}],
    ...(measured&&k==="a"&&d===today?{attendance:{...rosterFixtureFact,date:d,restaurant_key:k,mapped_only:true,
      planned:[{shift_index:0,arrived_minute:542,closed_minute:600}],
      outside:[{name:"Новая привязка вне графика",position:"Повар",arrived_minute:603}]}}:{})});
  await page.addInitScript(now=>{Date.now=()=>now;},rosterFixtureNow);
  await page.route(url=>url.pathname==="/mobile",r=>r.fulfill({path:path.join(frontend,"portal-mobile.html")}));
  await page.route("**/api/portal/mobile/workspace",r=>r.fulfill({json:{
    workdesk_role:"owner",position:"Повар",
    connected_modules:{staff:"/employer",team_schedule:api,team_schedule_today:true}}}));
  await page.route("**"+api,async r=>{
    const q=r.request().postDataJSON();calls.push(q);
    const key=q.restaurant||"a",restaurant=points.find(p=>p.key===key).name;
    if(q.check_shift_mapping){
      expect(q).toEqual({check_shift_mapping:true,restaurant:"a",work_date:today,mapping_plan:token("a",today)});
      return r.fulfill({json:{mapping_plan:q.mapping_plan,statuses:["mapped"]}});
    }
    if(q.open_today||q.snapshot_day_only)
      return r.fulfill({json:{...(q.open_today?{restaurants:points}:{}),restaurant,restaurant_key:key,today,
        day:day(key,today,true),history_available:true}});
    return r.fulfill({json:{restaurant,today,history_available:true,attendance_available:true,days:Array.from({length:7},(_,i)=>{
      const date="2026-12-"+(21+i),item=day(key,date);
      if(q.attendance_date===date && key==="a" && date===yesterday)
        item.attendance={version:1,date,restaurant_key:key,state:"history_unmeasured",retry_after_seconds:1};
      return item;
    })}});
  });
  const tile=page.getByRole("button",{name:"Расписание команды",exact:true});
  await page.goto("/mobile");
  await tile.click();
  const d=page.getByRole("dialog",{name:"Wokker Расписание",exact:true}),days=d.getByRole("group",{name:"Дни недели"}).getByRole("button");
  const planned=d.locator("li").filter({hasText:"Новая привязка плана"});
  const outside=d.locator("li").filter({hasText:"Новая привязка вне графика"});
  await expect(planned).toHaveCount(1);await expect(outside).toHaveCount(1);
  await expect(ledgerFactTime(planned,"Приход: 09:02")).toBeVisible();
  await expect(ledgerFactTime(planned,"Уход: 10:00")).toBeVisible();
  await expect(ledgerFactTime(outside,"Приход: 10:03")).toBeVisible();
  expect(calls).toEqual([{open_today:true}]);
  await d.getByRole("button",{name:"Проверить сопоставление смен",exact:true}).click();
  await expect(planned.locator(".roster-mapping-state")).toHaveText("iiko: сопоставлен");
  await expect(outside.locator(".roster-mapping-state")).toHaveCount(0);
  await days.nth(3).click();
  await expect(d.getByText("Исторические явки этой даты пока не измерены по актуальной карте. Показан только план.",{exact:true})).toBeVisible();
  await expect(planned).toHaveCount(1);await expect(outside).toHaveCount(0);
  await expect(d.locator(".roster-mapping-state")).toHaveCount(0);
  await expect(ledgerFactTime(d,"Приход: 09:02")).toHaveCount(0);
  await expect(d.getByText("Отметок пока нет",{exact:false})).toHaveCount(0);
  // Even an adversarial retry field on the explicit unknown state must not
  // schedule a follow-up; waiting responses are the only retryable state.
  await page.waitForTimeout(1300);
  expect(calls.filter(q=>q.attendance_date)).toEqual([{restaurant:"a",week:"current",attendance_date:yesterday}]);
  await days.nth(4).click();
  await expect(ledgerFactTime(planned,"Приход: 09:02")).toBeVisible();
  await expect(outside).toHaveCount(1);
  const pick=d.getByRole("combobox",{name:"Ресторан",exact:true});
  await pick.selectOption("b");
  await expect(d.getByText("Другой ресторан",{exact:true})).toBeVisible();
  await expect(planned).toHaveCount(0);await expect(outside).toHaveCount(0);
  await expect(d.locator(".roster-mapping-state")).toHaveCount(0);
  await expect(ledgerFactTime(d,"Приход: 09:02")).toHaveCount(0);
  await d.getByRole("button",{name:"На портал",exact:true}).click();
  await expect(d).toHaveCount(0);
  await tile.click();
  await expect(d).toBeVisible();
  await expect(d.locator(".team-roster-shifts").first()).toBeVisible();
  await expect(d.locator(".roster-mapping-state")).toHaveCount(0);
  expect(calls.filter(q=>q.check_shift_mapping)).toHaveLength(1);
});
