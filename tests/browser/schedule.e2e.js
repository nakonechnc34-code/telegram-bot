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
test('real PostgreSQL: TU scope, HR and project lead can edit shifts but not settings',async({page,browser})=>{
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
 for (const [loginName, revision] of [['sch03', 1], ['sch05', 2]]) {
  const ops=await browser.newPage();
  try{
   await login(ops,loginName);
   await expect(ops.locator('.restaurant-select')).toHaveCount(2);
   await ops.locator('.restaurant-select').filter({hasText:'Тест А1'}).click();
   await expect(ops.locator('#workspace')).toHaveAttribute('aria-busy','false');
   await ops.locator('.day').first().click();
   if(revision===1)await expect(ops.locator('.shift-bar')).toHaveCount(1);
   await expect(ops.locator('#add')).toBeEnabled();
   await expect(ops.locator('#nav-settings')).toBeHidden();
   const work=await rpc(ops,'week',{monday,restaurant_key:'schedule-ci-a'});
   const previous=result.data.data.days[0].shifts;
   const update=await rpc(ops,'day/save',{restaurant_key:'schedule-ci-a',date:monday,revision,shifts:revision===1?[]:previous});
   expect(work.status).toBe(200);
   expect(update.status).toBe(200);
   const denied=await rpc(ops,'settings/company/save',{revision:0,roles:[]});
   expect(denied.status).toBe(403);
  }finally{await ops.close()}
 }
});
