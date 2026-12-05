const {test,expect}=require('@playwright/test');
async function open(page,{editable=true}={}){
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
