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
