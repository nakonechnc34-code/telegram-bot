const {test, expect}=require('@playwright/test');
const fs=require('node:fs/promises');
const path=require('node:path');
test.use({serviceWorkers:'block'});
const frontend=path.resolve(__dirname,'../../frontend');
const uid=n=>'00000000-0000-4000-8000-'+String(n).padStart(12,'0');

async function boot(page,{role='hr',scope=200,scopeBody=null,samePoint=null,runtimeRole=null}={}){
  const calls=[];
  await page.setViewportSize({width:1360,height:900});
  const html=(await fs.readFile(path.join(frontend,'admin.html'),'utf8'))
    .replace('<head>','<head><meta name="wokker-portal" content="admin">');
  await page.route(url=>url.pathname==='/admin',r=>r.fulfill({contentType:'text/html; charset=utf-8',body:html}));
  await page.route('**/api/admin/**',r=>{
    const route=new URL(r.request().url()).pathname;
    if(route==='/api/admin/me')return r.fulfill({json:{profile:{full_name:'Тестовый админ',login:'abc12',
      is_super_admin:role==='owner',is_hr:role==='hr',is_admin:true,position:role==='hr'?'HR-специалист':'Тест',
      workspace_permissions:{admin_access:'role'},permissions:{}}}});
    if(route==='/api/admin/users')return r.fulfill({json:{users:[]}});
    if(!route.includes('/iiko-identity-review/'))return r.fulfill({status:404,json:{}});
    calls.push({route:route.split('/').pop(),payload:r.request().postDataJSON(),headers:r.request().headers()});
    if(route.endsWith('/scope') && ['backend_role','dedicated_link_store'].includes(r.request().postDataJSON()?.check) && runtimeRole)
      return runtimeRole(r);
    if(route.endsWith('/scope')){
      return scope===200?r.fulfill({json:scopeBody??{restaurants:[{key:'alpha',name:'Альфа'},{key:'beta',name:'Бета'}]}})
        :r.fulfill({status:scope,json:{error:'forbidden'}});
    }
    if(route.includes('/same-point/') && samePoint) return samePoint(route,r);
    if(route.endsWith('/export'))return r.fulfill({json:{items:[
      {wokker_user_id:'41',restaurant_key:'alpha',personnel_number:'007',not_for_export:'fixture only'}
    ]}});
    return r.fulfill({json:{counts:{matched_employees:1,duplicate_groups_excluded:1},onboarding_verified:false}});
  });
  await page.goto('/admin');
  await expect(page.getByRole('heading',{name:'Сотрудники',exact:true}).first()).toBeVisible();
  return calls;
}

const file=(name,body)=>({name,mimeType:'text/csv',buffer:Buffer.from(body,'utf8')});
const maps='restaurant_key,organization_id,attendance_type_ids\r\nalpha,"'+uid(1)+'","'+uid(4)+'"\r\nbeta,'+uid(2)+','+uid(5)+'\r\n';
const base='organization_id,iiko_employee_id,personnel_number,is_fired\r\n';
const alpha=uid(1)+','+uid(11)+',"007",false\r\n';
const beta=uid(2)+','+uid(12)+',"123",false\r\n';
const inactive=uid(1)+','+uid(13)+',"098",true\r\n';

test('desktop HR identity review reads CSV locally and sends only the selected organization',async({page})=>{
  const requests=await boot(page);
  await page.getByRole('button',{name:'Сверка с iiko',exact:true}).click();
  await expect(page.getByText('Учётные записи не создаются',{exact:false})).toBeVisible();
  const confirm=page.getByRole('button',{name:'Проверить',exact:true});
  await expect(confirm).toBeDisabled();
  await page.getByLabel('Ресторан',{exact:true}).selectOption('alpha');
  await page.getByLabel('Карта ресторанов и типов явки (CSV)').setInputFiles(file('locations.csv','\uFEFF'+maps));
  await page.getByLabel('Сотрудники iiko (CSV)').setInputFiles(file('employees.csv',base+alpha+beta+inactive));
  expect(requests.map(call=>call.route)).toEqual(['scope']);
  await expect(confirm).toBeEnabled();
  await confirm.click();
  await expect(page.getByRole('status')).toHaveText('Сверка готова. Данные не изменены.');
  expect(requests[1].payload).toEqual({locations:[{restaurant_key:'alpha',organization_id:uid(1),attendance_type_ids:[uid(4)]}],
    employees:[{organization_id:uid(1),iiko_employee_id:uid(11),personnel_number:'007',is_fired:false}]});
  expect(requests[1].headers['x-wokker-portal']).toBe('admin');
  await expect(page.getByText('Совпали по табельному номеру',{exact:true})).toBeVisible();
  await expect(page.getByText('Дубли и неоднозначные соответствия',{exact:true})).toBeVisible();
  await expect(page.getByText('007',{exact:true})).toHaveCount(0);

  const downloaded=page.waitForEvent('download');
  await page.getByRole('button',{name:'Скачать поля Wokker для сверки'}).click();
  const download=await downloaded;
  expect(download.suggestedFilename()).toBe('wokker-identity-review.private.json');
  expect(JSON.parse(await fs.readFile(await download.path(),'utf8'))).toEqual({
    items:[{wokker_user_id:'41',restaurant_key:'alpha',personnel_number:'007'}]
  });
  expect(requests[2].payload).toEqual({restaurants:['alpha']});
  await page.getByRole('button',{name:'Сотрудники',exact:true}).first().click();
  await page.getByRole('button',{name:'Сверка с iiko',exact:true}).click();
  await expect(confirm).toBeDisabled();
  await expect(page.getByLabel('Ресторан',{exact:true})).toHaveValue('');
});

test('desktop owner review declines empty selected rows and extra CSV columns without posting data',async({page})=>{
  const requests=await boot(page,{role:'owner'});
  await page.getByRole('button',{name:'Сверка с iiko',exact:true}).click();
  await page.getByLabel('Ресторан',{exact:true}).selectOption('alpha');
  await page.getByLabel('Карта ресторанов и типов явки (CSV)').setInputFiles(file('locations.csv',maps));
  const employees=page.getByLabel('Сотрудники iiko (CSV)');
  const confirm=page.getByRole('button',{name:'Проверить',exact:true});
  await employees.setInputFiles(file('employees.csv',base+beta+inactive));
  await confirm.click();
  await expect(page.getByRole('status')).toContainText('Сверку не запускали.');
  await employees.setInputFiles(file('bad.csv',base.replace('is_fired','is_fired,name')+alpha.trimEnd()+',Private Fixture'));
  await confirm.click();
  await expect(page.getByRole('status')).toContainText('Колонки CSV не совпадают');
  expect(requests.map(call=>call.route)).toEqual(['scope']);
});

for(const entry of [{role:'hr',scope:403},{role:'owner',scope:404},{role:'other',scope:200},{role:'owner',scope:200,scopeBody:{users:[],restaurants:[]}}]){
  test(`desktop identity review hidden without verified capability ${entry.role}/${entry.scope}`,async({page})=>{
    const calls=await boot(page,entry);
    if(entry.role!=='other')await expect.poll(()=>calls.length).toBe(1);
    await expect(page.getByRole('button',{name:'Сверка с iiko',exact:true})).toHaveCount(0);
    expect(calls.map(x=>x.route)).toEqual(entry.role==='other'?[]:['scope']);
  });
}
for(const mode of ['success','waiting','late','off','hr']){
  test('same point manual reconciliation '+mode,async({page})=>{
    const manual=[];
    let release;
    const gate=new Promise(r=>release=r);
    const handle='test-seal-x12345678901234567890';
    const calls=await boot(page,{role:mode==='hr'?'hr':'owner',scopeBody:{
      restaurants:[{key:'alpha',name:'Альфа'},{key:'beta',name:'Бета'}],
      ...(['hr','off'].includes(mode)?{}:{same_point_review:true})},
      samePoint:async(route,r)=>{
        const kind=route.split('/').pop();manual.push([kind,r.request().postDataJSON()]);
        if(kind==='staff')return r.fulfill({json:{items:[{wokker_user_id:'41',display_name:'Сотрудник А'}]}});
        if(kind==='verify'){
          if(mode==='waiting')return r.fulfill({json:{status:'waiting'}});
          await gate;
          return r.fulfill({json:{status:'verified',review_handle:handle,expires_at:new Date(Date.now()+120000).toISOString()}});
        }
        return r.fulfill({json:{status:'approved'}});
      }});
    try{
      await page.getByRole('button',{name:'Сверка с iiko',exact:true}).click();
      const load=page.getByRole('button',{name:'Показать сотрудников без привязки'});
      if(['hr','off'].includes(mode)){await expect(load).toHaveCount(0);expect(calls.map(c=>c.route)).toEqual(['scope']);return;}
      await page.getByLabel('Ресторан',{exact:true}).selectOption('alpha');
      expect(manual).toHaveLength(0);
      await load.click();
      await page.getByLabel('Сотрудник без привязки').selectOption('41');
      expect(manual).toEqual([['staff',{restaurant:'alpha'}]]);
      const approval=page.getByRole('button',{name:'Подтвердить привязку'});
      await expect(approval).toBeHidden();
      await page.getByRole('button',{name:'Проверить одного в iiko'}).click();
      await expect.poll(()=>manual.length).toBe(2);
      expect(manual[1]).toEqual(['verify',{restaurant:'alpha',wokker_user_id:'41'}]);
      if(mode==='late'){
        await page.getByLabel('Ресторан',{exact:true}).selectOption('beta');
        release();
        await expect(approval).toBeHidden();expect(manual).toHaveLength(2);return;
      }
      release();
      if(mode==='waiting'){await expect(page.locator('#iiko-same-point-status')).toContainText('Лимит iiko занят');await expect(approval).toBeHidden();return;}
      await expect(approval).toBeEnabled();
      expect(manual).toHaveLength(2);
      await approval.click();
      await expect(page.locator('#iiko-same-point-status')).toContainText('Проверенная привязка сохранена');
      expect(manual[2]).toEqual(['approve',{restaurant:'alpha',wokker_user_id:'41',review_handle:handle}]);
    }finally{release();}
  });
}

for(const mode of ["restricted_candidate","privileged_or_shared","operator_review","403","429","503","late","off","hr","ordinary"]){
  test("runtime role diagnostic "+mode,async({page})=>{
    const manual=[];
    let release;
    const gate=new Promise(r=>release=r);
    const messages={
      restricted_candidate:"По ограниченному тесту подключение подходит для дальнейшей проверки.",
      privileged_or_shared:"Подключение с повышенными или общими правами. Нужна проверка администратором базы.",
      operator_review:"Недостаточно данных. Нужна проверка администратором базы.",
      "403":"Проверка недоступна с текущими правами.",
      "429":"Лимит проверки занят. Повтори вручную позже.",
      "503":"Проверка недоступна. Заключение не получено."
    };
    const calls=await boot(page,{role:mode==="hr"?"hr":mode==="ordinary"?"other":"owner",scopeBody:{
      restaurants:[],...(mode==="off"?{}:{runtime_role_check:true})},
      runtimeRole:async r=>{
        manual.push(r.request().postDataJSON());
        await gate;
        if(["403","429","503"].includes(mode))
          return r.fulfill({status:Number(mode),json:{detail:"PRIVATE ERROR FIXTURE",error:"PRIVATE ERROR FIXTURE"}});
        return r.fulfill({json:{verdict:mode==="late"?"restricted_candidate":mode}});
      }});
    try{
      const nav=page.getByRole("button",{name:"Сверка с iiko",exact:true});
      const button=page.getByRole("button",{name:"Проверить подключение к базе",exact:true});
      const status=page.locator("#iiko-runtime-role-status");
      if(mode==="ordinary"){
        await expect(nav).toHaveCount(0);expect(calls).toHaveLength(0);return;
      }
      await nav.click();
      if(["hr","off"].includes(mode)){
        await expect(button).toHaveCount(0);expect(calls.map(x=>x.payload)).toEqual([{}]);return;
      }
      await expect(button).toBeVisible();
      await expect(page.getByText("Нет активных ресторанов для сверки.",{exact:true})).toBeVisible();
      await expect(page.getByText(/это не разрешение на миграцию/)).toBeVisible();
      expect(calls.map(x=>x.payload)).toEqual([{}]);
      await button.click();
      await expect(button).toBeDisabled();
      await expect(status).toHaveText("Проверяю подключение…");
      await expect.poll(()=>manual).toEqual([{check:"backend_role"}]);
      if(mode==="late"){
        await page.getByRole("button",{name:"Сотрудники",exact:true}).first().click();
        await nav.click();
        await expect(button).toBeEnabled();
        const completed=page.waitForResponse(resp=>resp.request().postDataJSON()?.check==="backend_role");
        release();await(await completed).finished();
        await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
        await expect(status).toHaveText("");
      } else {
        release();
        await expect(status).toHaveText(messages[mode]);
        await expect(button).toBeEnabled();
        await expect(page.getByText("PRIVATE ERROR FIXTURE",{exact:true})).toHaveCount(0);
        await page.getByRole("button",{name:"Сотрудники",exact:true}).first().click();
        await nav.click();
        await expect(status).toHaveText("");
      }
      expect(manual).toHaveLength(1);
    }finally{release();}
  });
}

for(const [mode,needle] of [
  ["not_configured","не настроено"],["dedicated_candidate","оператор должен подготовить"],
  ["dedicated_ready","автоматически не включены"],["operator_review","не прошло проверку"],
  ["403","с текущими правами"],["429","Повтори вручную позже"],["503","Заключение не получено"],
  ["unexpected","Заключение не получено"],["hr",null],["old_server",null],["late",null]
]){
  test("separate attendance storage manual preflight "+mode,async({page})=>{
    const manual=[];
    let release; const gate=new Promise(r=>release=r);
    const calls=await boot(page,{role:mode==="hr"?"hr":"owner",scopeBody:{restaurants:[],
      runtime_role_check:true,...(mode==="old_server"?{}:{dedicated_link_check:true})},
      runtimeRole:async r=>{
        manual.push(r.request().postDataJSON());
        await gate;
        if(["403","429","503"].includes(mode))
          return r.fulfill({status:Number(mode),json:{detail:"PRIVATE ERROR FIXTURE"}});
        return r.fulfill({json:mode==="unexpected"?{verdict:"dedicated_ready",secret:"PRIVATE ERROR FIXTURE"}:
                           {verdict:mode==="late"?"dedicated_ready":mode}});
      }});
    const nav=page.getByRole("button",{name:"Сверка с iiko",exact:true});
    const btn=page.getByRole("button",{name:"Проверить отдельное подключение",exact:true});
    const result=page.locator("#iiko-dedicated-link-status");
    try{
      await nav.click();
      expect(calls.map(x=>x.payload)).toEqual([{}]);
      if(["hr","old_server"].includes(mode)){await expect(btn).toHaveCount(0);return;}
      await expect(btn).toBeEnabled();await btn.click();await expect(btn).toBeDisabled();
      await expect.poll(()=>manual).toEqual([{check:"dedicated_link_store"}]);
      if(mode==="late"){
        await page.getByRole("button",{name:"Сотрудники",exact:true}).first().click();await nav.click();
        const finished=page.waitForResponse(resp=>resp.request().postDataJSON()?.check==="dedicated_link_store");
        release();await(await finished).finished();
        await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
        await expect(result).toHaveText("");
      } else {
        release();await expect(result).toContainText(needle);
        await expect(page.getByText("PRIVATE ERROR FIXTURE",{exact:true})).toHaveCount(0);
      }
      expect(manual).toHaveLength(1);
    }finally{release();}
  });
}
