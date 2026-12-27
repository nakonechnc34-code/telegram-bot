const {test,expect}=require('@playwright/test');
test.use({serviceWorkers:'block'});

test('Yandex schedules keep exact territory day ranges and save without sending',async({page})=>{
  const writes=[];
  const state={mapping_revision:"synthetic",mapping:{a:{vendor:"Улица А,1",maps:"123"}},
    schedules:[],territories:[{id:"21",name:"Территория А"}],points:[{key:"a",name:"Альфа"}],
    sources:{vendor:null,maps:null},preview:"Нет данных",test_available:false,send_available:false,
    scheduler_enabled:false,overview_available:true,collector_connected:false};
  await page.route('**/api/admin/yandex-ratings/**',route=>{
    expect(route.request().headers()['x-wokker-portal']).toBe('admin');
    const op=new URL(route.request().url()).pathname.split('/').pop();
    if(op==='read')return route.fulfill({json:state});
    if(op==='save_schedule'){
      const body=route.request().postDataJSON();writes.push({op,body});
      state.schedules=[{...body,schedule_id:"00000000-0000-4000-8000-000000000001",revision:"00000000-0000-4000-8000-000000000002",
        test_state:"untested",enabled:false,scope_count:1,mapping_ready:true,last_dispatch:{ratings:null,overview:null},missed_previous_day:{}}];
      return route.fulfill({json:state});
    }
    writes.push({op});return route.fulfill({status:403,json:{error:"not_allowed"}});
  });
  await page.goto('/admin-yandex-ratings.html');
  await expect(page.locator('#status')).toContainText('Настройки доступны');
  await expect(page.locator('#time')).toHaveValue('10:00');
  await page.locator('#territory').selectOption('21');
  await page.locator('#topic').fill('https://t.me/c/1234567890/8/100');
  await page.locator('#overview').check();
  for(const d of [1,3,5,6])await page.locator('#days input[value="'+d+'"]').uncheck();
  const monday=page.locator('#periods .point-fields').nth(0);
  await expect(monday.locator('input').nth(0)).toHaveValue('3');
  await monday.locator('input').nth(0).fill('4');
  await monday.locator('input').nth(1).fill('2');
  await expect(page.locator('#periods .point-fields').nth(1)).toBeHidden();
  await page.locator('#save-schedule').click();
  await expect(page.locator('#schedules')).toContainText('Территория А');
  expect(writes).toEqual([{op:'save_schedule',body:{schedule_id:null,revision:null,daily_time:'10:00',
    topic_link:'https://t.me/c/1234567890/8/100',territory_id:'21',weekdays:[0,2,4],
    include_overview:true,overview_periods:{'0':[4,2],'2':[2,1],'4':[2,1]}}}]);
  await expect(page.locator('#enable')).toBeDisabled();
  await expect(page.locator('#test')).toBeDisabled();
});

test('bulk mapping fills all exact keys without saving or approving automatically',async({page})=>{
  const writes=[];
  const state={mapping_revision:"synthetic",mapping:{a:{vendor:"Старый адрес А",maps:"123"}},
    schedules:[],territories:[],points:[{key:"a",name:"Альфа"},{key:"b",name:"Бета"}],
    sources:{vendor:null,maps:null},preview:"Нет данных",test_available:false,scheduler_enabled:false,overview_available:false};
  await page.route('**/api/admin/yandex-ratings/**',route=>{
    const op=new URL(route.request().url()).pathname.split('/').pop();
    if(op==='read')return route.fulfill({json:state});
    writes.push({op,body:route.request().postDataJSON()});
    return route.fulfill({json:state});
  });
  await page.goto('/admin-yandex-ratings.html');
  await expect(page.locator('#status')).toContainText('Настройки доступны');
  await page.getByText('Заполнить все рестораны из JSON',{exact:true}).click();
  const valid=[{restaurant_key:"b",vendor:"Новый адрес Б",maps:"456"},{restaurant_key:"a",vendor:"Новый адрес А",maps:"789"}];
  const fields=page.locator('#points input');
  for(const rows of [[valid[0]], [valid[0],{...valid[1],maps:"456"}], [valid[0],{...valid[1],restaurant_key:"closed"}]]){
    await page.locator('#mapping-json').fill(JSON.stringify(rows));
    await page.locator('#mapping-import').click();
    await expect(page.locator('#mapping-import-status')).toContainText('Поля не изменены');
    await expect(fields.nth(0)).toHaveValue("Старый адрес А");
    await expect(fields.nth(2)).toHaveValue("");
  }
  await page.locator('#verified').check();
  await page.locator('#mapping-json').fill(JSON.stringify(valid));
  await page.locator('#mapping-import').click();
  await expect(fields.nth(0)).toHaveValue("Новый адрес А");
  await expect(fields.nth(1)).toHaveValue("789");
  await expect(fields.nth(2)).toHaveValue("Новый адрес Б");
  await expect(fields.nth(3)).toHaveValue("456");
  await expect(page.locator('#verified')).not.toBeChecked();
  await expect(page.locator('#save-mapping')).toBeDisabled();
  expect(writes).toEqual([]);
  await page.locator('#verified').check();
  await page.locator('#save-mapping').click();
  await expect.poll(()=>writes.length).toBe(1);
  expect(writes[0]).toEqual({op:"save_mapping",body:{mapping_revision:"synthetic",mapping:[valid[1],valid[0]]}});
});

test('missed reports show the prior planned day without initiating a replay',async({page})=>{
  const writes=[];
  const state={mapping_revision:"synthetic",mapping:{a:{vendor:"Улица А,1",maps:"123"}},
    schedules:[{schedule_id:"00000000-0000-4000-8000-000000000001",revision:"00000000-0000-4000-8000-000000000002",
      territory_id:"21",daily_time:"15:00",topic_link:"https://t.me/c/1234567890/8/100",weekdays:[0,2,4],
      overview_periods:{"0":[3,1],"2":[2,1],"4":[2,1]},include_overview:true,test_state:"sent",enabled:true,
      scope_count:1,mapping_ready:true,last_dispatch:{ratings:{date:"2026-12-16",state:"sent"},overview:{date:"2026-12-18",state:"sent"}},
      previous_scheduled_day:"2026-12-18",missed_previous_day:{ratings:true,overview:false}}],
    territories:[{id:"21",name:"Территория А"}],points:[{key:"a",name:"Альфа"}],
    sources:{vendor:null,maps:null},preview:"Нет данных",test_available:false,send_available:false,
    scheduler_enabled:false,overview_available:true,collector_connected:false};
  await page.route('**/api/admin/yandex-ratings/**',route=>{
    const op=new URL(route.request().url()).pathname.split('/').pop();
    if(op==='read')return route.fulfill({json:state});
    writes.push(op);return route.fulfill({status:403,json:{error:"not_allowed"}});
  });
  await page.goto('/admin-yandex-ratings.html');
  await expect(page.locator('#schedules')).toContainText('пропущен запланированный день 2026-12-18, нет попытки отправки');
  await expect(page.locator('#schedules p').filter({hasText:'Жалобы и пятёрки'})).not.toContainText('пропущен');
  expect(writes).toEqual([]);
});


test('only selected Vendor schedule omits Maps and keeps Monday three-day period',async({page})=>{
  const writes=[];
  const base={revision:"00000000-0000-4000-8000-000000000002",daily_time:"15:30",weekdays:[0,2,4],
    overview_periods:{"0":[3,1],"2":[2,1],"4":[2,1]},include_overview:true,test_state:"sent",enabled:true,
    scope_count:6,mapping_ready:true,last_dispatch:{ratings:{date:"2026-12-25",state:"sent"},overview:null}};
  const state={mapping_revision:"synthetic",mapping:{a:{vendor:"Адрес А",maps:"123"}},
    schedules:[{...base,schedule_id:"00000000-0000-4000-8000-000000000001",territory_id:"21",include_maps:false,vendor_readiness:{scope_ready:true,service_ready:true,period:["2026-12-25","2026-12-27"],
        aggregate_ready:false,network_points:14,territory_points:6,ratings:6,forecasts:0,rating_snapshot_complete:true},topic_link:"https://t.me/c/1234567890/8/100"},
      {...base,schedule_id:"00000000-0000-4000-8000-000000000003",territory_id:"22",include_maps:true,topic_link:"https://t.me/c/1234567890/9/100"}],
    territories:[{id:"21",name:"Территория А"},{id:"22",name:"Территория Б"}],points:[{key:"a",name:"Альфа"}],
    sources:{vendor:null,maps:null},preview:"Нет данных",test_available:false,scheduler_enabled:true,overview_available:true,correction_available:true};
  await page.route('**/api/admin/yandex-ratings/**',route=>{
    const op=new URL(route.request().url()).pathname.split('/').pop();
    if(op==='read')return route.fulfill({json:state});
    writes.push(op);return route.fulfill({status:403,json:{error:"not_allowed"}});
  });
  await page.goto('/admin-yandex-ratings.html');
  await expect(page.locator('#schedules')).toContainText('Рейтинги: только Яндекс Еда');
  await page.locator('#schedules .schedule').nth(0).getByRole('button',{name:'Настроить'}).click();
  await expect(page.locator('#rating-source-help')).toContainText('Карты выключены для этого расписания');
  await expect(page.locator('#territory')).toBeDisabled();
  await expect(page.locator('#vendor-report-readiness')).toContainText('полного агрегата нет');
  await expect(page.locator('#vendor-report-readiness')).toContainText('рейтинг 6/6, прогноз 0/6');
  await expect(page.locator('#vendor-report-readiness')).toContainText('2026-12-25 — 2026-12-27');
  await expect(page.locator('#show-image')).toBeDisabled();
  await expect(page.locator('#show-overview')).toBeDisabled();
  Object.assign(state.schedules[0].vendor_readiness,{aggregate_ready:true,forecasts:6});
  await page.locator('#refresh').click();
  await page.locator('#schedules .schedule').first().getByRole('button',{name:'Настроить'}).click();
  await expect(page.locator('#show-image')).toBeEnabled();
  await expect(page.locator('#show-overview')).toBeEnabled();
  await expect(page.locator('#time')).toHaveValue('15:30');
  await expect(page.locator('#periods .point-fields').nth(0).locator('input').nth(0)).toHaveValue('3');
  await expect(page.locator('#periods .point-fields').nth(0).locator('input').nth(1)).toHaveValue('1');
  await expect(page.locator('#correction-panel')).toBeHidden();
  await page.locator('#schedules .schedule').nth(1).getByRole('button',{name:'Настроить'}).click();
  await expect(page.locator('#rating-source-help')).toContainText('Яндекс.Карты');
  await expect(page.locator('#territory')).toBeEnabled();
  await expect(page.locator('#vendor-report-readiness')).toBeHidden();
  await expect(page.locator('#correction-panel')).toBeVisible();
  expect(writes).toEqual([]);
});
