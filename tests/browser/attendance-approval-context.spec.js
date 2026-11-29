const {openAttendanceNavigation}=require('./attendance-navigation');
const {test,expect}=require('@playwright/test');
for(const width of [1440,390]){
  test('matrix approval context and real server stages '+width,async({page})=>{
    await page.setViewportSize({width,height:900});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const restaurants=[{key:'a',name:'Ресторан А'},{key:'b',name:'Ресторан Б'}];
    const requests=[];
    let current='pending';
    await page.route('**/api/timesheet/**',async route=>{
      const url=new URL(route.request().url()), key=url.pathname.split('/').pop();
      if(key==='status'){
        requests.push(route.request().postDataJSON());
        return route.fulfill({json:{status:current,revision:1,history:current==='returned'?[{created_at:'2026-10-28T12:30:00Z',actor_name:'HR',previous_status:'pending',new_status:'returned',comment:'Проверить часы'}]:[],can_review:true,can_approve:true}});
      }
      const data={restaurants:{restaurants},matrix:{employees:[{user_id:1,full_name:'Test Cook',main_restaurant_key:'b',data_by_date:{},imported_by_date:{}}]},accounts:{accounts:[]},overview:{restaurants:[{...restaurants[0],status:'draft'},{...restaurants[1],status:current}]}};
      await route.fulfill({json:data[key]||{}});
    });
    await page.goto('/timesheet.html');
    await expect(page.locator('#home-restaurants')).toHaveText('2');
    await openAttendanceNavigation(page);
    await page.locator('aside nav [data-page="1"]').click();
    await page.locator('#matrix-month').fill('2026-10');
    await page.locator('#matrix-month').dispatchEvent('change');
    await page.locator('#restaurant-filter').selectOption('b');
    await expect(page.locator('#matrix-restaurant-summary')).toContainText('Ресторан Б');
    await expect(page.locator('#matrix-restaurant-summary')).toContainText('На согласовании HR');
    await expect(page.locator('#matrix-restaurant-summary')).not.toContainText('Ресторан А');
    await page.locator('#matrix-approval-link').click();
    await expect(page.locator('#approval-month')).toHaveValue('2026-10');
    await expect(page.locator('#approval-restaurant')).toHaveValue('b');
    await expect(page.locator('#approval-cards article')).toHaveCount(1);
    await expect(page.locator('#approval-cards [aria-current=step]')).toHaveText('На согласовании HR');
    await expect(page.locator('#approval-detail-flow [aria-current=step]')).toHaveText('На согласовании HR');
    await expect(page.locator('#approval-detail-flow .complete')).toHaveCount(2);
    await expect(page.locator('#approval-detail-context')).toContainText('10.2026');
    await expect(page.locator('#approval-history-empty')).toBeVisible();
    await expect(page.locator('#approval-comment-field')).toBeVisible();
    expect(requests).toContainEqual({restaurant_key:'b',month_start:'2026-10-01'});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    current='returned';
    await page.locator('#approval-form button[type=submit]').click();
    await expect(page.locator('#approval-detail-flow [aria-current=step]')).toHaveText('Возвращён на доработку');
    await expect(page.locator('#approval-cards [aria-current=step]')).toHaveText('Возвращён на доработку');
    await expect(page.locator('#approval-history-empty')).toBeHidden();
    await expect(page.locator('#approval-history .approval-event')).toHaveCount(1);
    await expect(page.locator('#approval-history')).toContainText('28.10.2026');
    await expect(page.locator('#approval-history')).toContainText('Проверить часы');
    await expect(page.locator('#approval-comment-field')).toBeHidden();
    await expect(page.locator('#approval-actions button')).toHaveCount(0);
  });
}


test('TU confirmation and HR submission are separate server transitions',async({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
  let current='draft',revision=0;
  const transitions=[];
  const restaurants=[{key:'a',name:'Ресторан А'}];
  await page.route('**/api/timesheet/**',async route=>{
    const key=new URL(route.request().url()).pathname.split('/').pop();
    if(key==='transition'){
      const payload=route.request().postDataJSON();transitions.push(payload);
      if(payload.action==='tu_confirm'&&current==='draft')current='tu_approved';
      else if(payload.action==='submit'&&current==='tu_approved')current='pending';
      else return route.fulfill({status:409,json:{error:'approval_conflict'}});
      revision++;
      return route.fulfill({json:{status:current,revision}});
    }
    const data={restaurants:{restaurants},matrix:{employees:[]},accounts:{accounts:[]},overview:{restaurants:[{...restaurants[0],status:current}]},status:{status:current,revision,history:[],can_review:false,can_approve:false,can_confirm_tu:current==='draft',can_submit:current==='tu_approved'}};
    await route.fulfill({json:data[key]||{}});
  });
  await page.goto('/timesheet.html');
  await expect(page.locator('#home-restaurants')).toHaveText('1');
  await openAttendanceNavigation(page);
  await page.locator('aside nav [data-page="4"]').click();
  await page.locator('#approval-restaurant').selectOption('a');
  const actions=page.locator('#approval-actions');
  await expect(actions.getByRole('button',{name:'Утвердить от имени ТУ'})).toBeVisible();
  await expect(actions.getByRole('button',{name:'Отправить HR'})).toHaveCount(0);
  page.once('dialog',d=>d.accept());
  await actions.getByRole('button',{name:'Утвердить от имени ТУ'}).click();
  await expect(page.locator('#approval-detail-flow [aria-current=step]')).toHaveText('Утверждён ТУ');
  await actions.getByRole('button',{name:'Отправить HR'}).click();
  await expect(page.locator('#approval-detail-flow [aria-current=step]')).toHaveText('На согласовании HR');
  expect(transitions.map(x=>[x.action,x.revision])).toEqual([['tu_confirm',0],['submit',1]]);
  await expect(actions.getByRole('button')).toHaveCount(0);
});
