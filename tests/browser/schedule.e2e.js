const {test,expect}=require('@playwright/test');
async function login(page,login){
 await page.goto('/schedule');
 await page.locator('[name=login]').fill(login);
 await page.locator('[name=password]').fill('schedule-ci-only');
 await page.locator('#login-form button[type=submit]').click();
 await expect(page.locator('#workspace')).toBeVisible();
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
}
async function rpc(page,route,body){
 return page.evaluate(async({route,body})=>{
  const token=sessionStorage.getItem('wokker_schedule_session');
  const r=await fetch('/api/schedule/'+route,{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:JSON.stringify(body)});
  return {status:r.status,data:await r.json()};
 },{route,body});
}
test('real PostgreSQL: TU saves shift and weekly FOT, HR reads, scope and conflict enforced',async({page,browser})=>{
 await login(page,'sch01');
 await expect(page.locator('.restaurant-select')).toHaveCount(1);
 await expect(page.locator('.restaurant-select')).toContainText('Тест А1');
 await page.locator('.day').first().click();
 await expect(page.locator('.forecast-sum').first()).toHaveText(/9\s000 ₽/);
 const monday=await page.locator('#period').inputValue();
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
 await page.reload();
 await expect(page.locator('#workspace')).toBeVisible();
 await expect(page.locator('#workspace')).toHaveAttribute('aria-busy','false');
 await page.locator('.day').first().click();
 await expect(page.locator('.shift-bar')).toHaveCount(1);
 const result=await rpc(page,'week',{monday,restaurant_key:'schedule-ci-a'});
 expect(result.status).toBe(200);
 expect(result.data.data.days[0].revision).toBe(1);
 const stale=await rpc(page,'day/save',{restaurant_key:'schedule-ci-a',date:monday,revision:0,shifts:[]});
 expect(stale.status).toBe(409);
 const hr=await browser.newPage();
 try{
  await login(hr,'sch03');
  await hr.locator('.restaurant-select').filter({hasText:'Тест А1'}).click();
  await expect(hr.locator('#workspace')).toHaveAttribute('aria-busy','false');
  await hr.locator('.day').first().click();
  await expect(hr.locator('.shift-bar')).toHaveCount(1);
  await expect(hr.locator('#add')).toBeDisabled();
  await expect(hr.locator('#save')).toBeDisabled();
  const denied=await rpc(hr,'day/save',{restaurant_key:'schedule-ci-a',date:monday,revision:1,shifts:[]});
  expect(denied.status).toBe(403);
 }finally{await hr.close()}
});
