const {test,expect}=require('@playwright/test');
const fs=require('node:fs');
const path=require('node:path');
const root=path.resolve(__dirname,'../../frontend');
async function setup(page,{width=390,guest=false}={}){
  await page.setViewportSize({width,height:844});
  const calls=[];
  let completed=false,submitted=false,draft={answers:{},revision:0};
  await page.route('http://control.test/**',async route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/control/')){
      const key=url.pathname.slice('/api/control/'.length);
      calls.push(key);
      const check={id:'101',definition:{title:'Контроль кухни',sections:[{title:'Кухня',questions:[{text:'Чистота',required:true}]}]},restaurant_key:'a',due_at:'2026-11-25T08:00:00Z',completed_at:completed?'2026-11-25T08:01:00Z':null,score:completed?100:null};
      if(key==='checks/draft'){
        const body=route.request().postDataJSON();
        if(!('answers' in body))return route.fulfill({json:draft});
        if(body.revision!==draft.revision)return route.fulfill({status:409,json:{error:'draft_conflict'}});
        draft={answers:body.answers,revision:draft.revision+1};
        return route.fulfill({json:{revision:draft.revision}});
      }
      if(key==='checks/complete'){
        const body=route.request().postDataJSON();
        if(body.revision!==draft.revision||JSON.stringify(body.answers)!==JSON.stringify(draft.answers))
          return route.fulfill({status:409,json:{error:'draft_conflict'}});
        completed=true;return route.fulfill({json:{score:100,violations:0}});
      }
      if(key==='checks/photo')return route.fulfill({json:{id:1}});
      if(key==='checks/report')return route.fulfill({json:{completed_at:'2026-11-25T08:01:00Z',score:100,sections:[{title:'Кухня',questions:[{text:'Чистота',answer:'yes',critical:false}]}]}});
      if(key==='tasks/change'){submitted=true;return route.fulfill({json:{ok:true}})}
      const data=key==='me'?{full_name:guest?'Тайный гость':'Test',template_editor:!guest,mystery_guest:guest}:
        key==='checks'?{checks:[check]}:
        key==='logout'?{ok:true}:
        guest?null:
        key==='restaurants'?{restaurants:[{key:'a',name:'Ресторан A'}]}:
        key==='templates'?{templates:[{id:1,version:1,title:'Контроль кухни'}]}:
        key==='guests'?{guests:[]}:
        key==='tasks'?{tasks:[{id:'202',status:submitted?'review':'in_progress',description:'Устранить нарушение',restaurant_key:'a',assignee_id:'7'}],manager:true,user_id:'7'}:
        null;
      return data?route.fulfill({json:data}):route.fulfill({status:403,json:{error:'Нет доступа'}});
    }
    const name=url.pathname==='/'?'control.html':url.pathname.slice(1);
    return route.fulfill({body:fs.readFileSync(path.join(root,name)),contentType:name.endsWith('.js')?'application/javascript':name.endsWith('.css')?'text/css':'text/html'});
  });
  await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
  await page.goto('http://control.test/');
  return calls;
}
for(const width of [320,375,390,430]){
  test('Mobile operational scope '+width,async({page})=>{
    const calls=await setup(page,{width});
    await expect(page.locator('#checksPanel')).toBeVisible();
    await expect(page.locator('#assignment')).toBeVisible();
    await expect(page.locator('.mobile-nav [data-target="checks"]')).toHaveAttribute('aria-current','page');
    await expect(page.locator('.mobile-nav [data-target="tasks"]')).toBeVisible();
    for(const id of ['home','haccp'])await expect(page.locator('.mobile-nav [data-target="'+id+'"]')).toBeHidden();
    await page.locator('#mobileMore').click();
    await expect(page.locator('#logout')).toBeVisible();
    for(const id of ['home','analytics','rests','templates','schedule','haccp','academyStats','documents'])await expect(page.locator('#'+id)).toBeHidden();
    await page.keyboard.press('Escape');
    await expect(page.locator('aside')).toBeHidden();
    await page.evaluate(()=>document.getElementById('templates').click());
    await expect(page.locator('#builder')).toBeHidden();
    await expect(page.locator('#checksPanel')).toBeVisible();
    expect(calls).not.toContain('analytics/rating');
    expect(calls).not.toContain('haccp/equipment');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}
test('Mobile completes audit and displays result',async({page})=>{
  const calls=await setup(page);
  await page.getByRole('button',{name:'Открыть',exact:true}).click();
  await page.locator('#checkForm select').selectOption('yes');
  await expect(page.locator('#checkForm')).toContainText('Черновик сохранён');
  await page.getByRole('button',{name:'Завершить проверку'}).click();
  await expect(page.locator('#checkStatus')).toContainText('100%');
  await expect(page.locator('#checkList')).toContainText('100%');
  expect(calls).toContain('checks/complete');
  await page.getByRole('button',{name:'Результат',exact:true}).click();
  await expect(page.locator('.check-report')).toContainText('Оценка: 100%');
  await expect(page.locator('.check-report .report-answer')).toContainText('Чистота');
  await expect(page.locator('.check-report .report-answer')).toContainText('Да');
  await expect(page.locator('.check-report')).toContainText('Нарушения: 0');
  await page.getByRole('button',{name:'Закрыть результат'}).click();
  await expect(page.locator('#checkForm')).toBeHidden();
  expect(calls).toContain('checks/report');
});
test('Mobile submits correction photo',async({page})=>{
  const calls=await setup(page);
  await page.locator('.mobile-nav [data-target="tasks"]').click();
  await expect(page.locator('#tasksPanel')).toBeVisible();
  await expect(page.locator('.desktop-task-management')).toBeHidden();
  await page.setViewportSize({width:1280,height:844});
  await expect(page.locator('.desktop-task-management')).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  await expect(page.locator('.desktop-task-management')).toBeHidden();
  await page.locator('#taskBoard input[type=file]').setInputFiles({name:'correction.jpg',mimeType:'image/jpeg',buffer:Buffer.from([255,216,255,217])});
  await page.getByRole('button',{name:'На проверку',exact:true}).click();
  await expect(page.locator('#taskBoard')).toContainText('Устранить нарушение');
  await expect(page.locator('#taskBoard input[type=file]')).toHaveCount(0);
  expect(calls).toContain('tasks/change');
});
test('Mystery guest sees only checks and logout',async({page})=>{
  const calls=await setup(page,{guest:true});
  await expect(page.locator('#checksPanel')).toBeVisible();
  await expect(page.locator('#who')).toHaveText('Тайный гость');
  await expect(page.locator('.mobile-nav [data-target="tasks"]')).toBeHidden();
  await expect(page.locator('#assignment')).toBeHidden();
  await page.locator('#mobileMore').click();
  await expect(page.locator('#logout')).toBeVisible();
  await expect(page.locator('#templates')).toBeHidden();
  await page.locator('#logout').click();
  await expect(page.locator('#login')).toBeVisible();
  expect(await page.evaluate(()=>sessionStorage.getItem('wokker_control_token'))).toBeNull();
  expect(calls).not.toContain('analytics/rating');
});
test('Desktop management remains available and resize restores audits',async({page})=>{
  await setup(page,{width:1280});
  await expect(page.locator('#templates')).toBeVisible();
  await expect(page.locator('#analytics')).toBeVisible();
  await expect(page.locator('#schedule')).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  await expect(page.locator('#checksPanel')).toBeVisible();
  await expect(page.locator('#templates')).toBeHidden();
  await page.setViewportSize({width:1280,height:844});
  await expect(page.locator('#templates')).toBeVisible();
});

test('Mobile retries audit photo and completion after connection failure',async({page})=>{
  await setup(page);
  await page.getByRole('button',{name:'Открыть',exact:true}).click();
  await page.locator('#checkForm select').selectOption('yes');
  await expect(page.locator('#checkForm')).toContainText('Черновик сохранён');
  let photoAttempts=0,completeAttempts=0;
  await page.route('**/api/control/checks/photo',async route=>{
    if(++photoAttempts===1)return route.abort('internetdisconnected');
    return route.fallback();
  });
  await page.route('**/api/control/checks/complete',async route=>{
    if(++completeAttempts===1)return route.abort('internetdisconnected');
    expect(route.request().postDataJSON().answers).toEqual({'0:0':'yes'});
    return route.fallback();
  });
  await page.locator('#checkForm input[type=file]').setInputFiles({name:'audit.jpg',mimeType:'image/jpeg',buffer:Buffer.from([255,216,255,217])});
  await expect(page.getByRole('button',{name:'Повторить загрузку фото'})).toBeVisible();
  await page.getByRole('button',{name:'Завершить проверку'}).click();
  await expect(page.locator('#checkStatus')).toContainText('Не все фотографии сохранены');
  expect(completeAttempts).toBe(0);
  await page.getByRole('button',{name:'Повторить загрузку фото'}).click();
  await expect(page.locator('#checkForm')).toContainText('Фото сохранено');
  await page.getByRole('button',{name:'Завершить проверку'}).click();
  await expect(page.locator('#checkStatus')).toContainText('Не удалось получить подтверждение');
  await expect(page.locator('#checkForm select')).toHaveValue('yes');
  await page.getByRole('button',{name:'Завершить проверку'}).click();
  await expect(page.locator('#checkStatus')).toContainText('100%');
  expect(photoAttempts).toBe(2);
  expect(completeAttempts).toBe(2);
});
test('Mobile retries correction after connection failure without selecting photo again',async({page})=>{
  await setup(page);
  await page.locator('.mobile-nav [data-target="tasks"]').click();
  let attempts=0;
  await page.route('**/api/control/tasks/change',async route=>{
    if(++attempts===1)return route.abort('internetdisconnected');
    expect(route.request().postDataJSON().photo).toBeTruthy();
    return route.fallback();
  });
  await page.locator('#taskBoard input[type=file]').setInputFiles({name:'correction.jpg',mimeType:'image/jpeg',buffer:Buffer.from([255,216,255,217])});
  await page.getByRole('button',{name:'На проверку',exact:true}).click();
  await expect(page.locator('#taskStatus')).toContainText('Не удалось получить подтверждение');
  await expect(page.locator('#taskBoard input[type=file]')).toHaveValue(/correction.jpg/);
  await page.getByRole('button',{name:'На проверку',exact:true}).click();
  await expect(page.locator('#taskBoard input[type=file]')).toHaveCount(0);
  expect(attempts).toBe(2);
});

test('Mobile restores server draft after reload without storing answers in browser',async({page})=>{
  await setup(page);
  await page.getByRole('button',{name:'Открыть',exact:true}).click();
  await page.locator('#checkForm select').selectOption('no');
  await expect(page.locator('#checkForm')).toContainText('Черновик сохранён');
  expect(await page.evaluate(()=>Object.keys(localStorage))).toEqual([]);
  expect(await page.evaluate(()=>Object.keys(sessionStorage))).toEqual(['wokker_control_token']);
  await page.reload();
  await page.getByRole('button',{name:'Открыть',exact:true}).click();
  await expect(page.locator('#checkForm')).toContainText('Черновик восстановлен');
  await expect(page.locator('#checkForm select')).toHaveValue('no');
});
test('Mobile draft retry after network interruption',async({page})=>{
  await setup(page);
  await page.getByRole('button',{name:'Открыть',exact:true}).click();
  await expect(page.locator('#checkForm select')).toBeVisible();
  let attempts=0;
  await page.route('**/api/control/checks/draft',async route=>{
    if(++attempts===1)return route.abort('internetdisconnected');
    return route.fallback();
  });
  await page.locator('#checkForm select').selectOption('yes');
  await expect(page.locator('#checkForm')).toContainText('Черновик не сохранён');
  await page.getByRole('button',{name:'Завершить проверку'}).click();
  await expect(page.locator('#checkStatus')).toContainText('Дождитесь сохранения черновика');
  await page.getByRole('button',{name:'Повторить сохранение черновика'}).click();
  await expect(page.locator('#checkForm')).toContainText('Черновик сохранён');
  expect(attempts).toBe(2);
});

test('Mobile refuses completion of a stale audit draft',async({page})=>{
  await setup(page);
  await page.getByRole('button',{name:'Открыть',exact:true}).click();
  await page.locator('#checkForm select').selectOption('yes');
  await expect(page.locator('#checkForm')).toContainText('Черновик сохранён');
  let submitted=0;
  await page.route('**/api/control/checks/complete',async route=>{
    submitted++;
    expect(route.request().postDataJSON().revision).toBe(1);
    return route.fulfill({status:409,json:{error:'draft_conflict'}});
  });
  await page.getByRole('button',{name:'Завершить проверку'}).click();
  await expect(page.locator('#checkForm')).toContainText('Черновик изменён в другой сессии');
  await expect(page.locator('#checkForm select')).toHaveValue('yes');
  await page.getByRole('button',{name:'Завершить проверку'}).click();
  await expect(page.locator('#checkStatus')).toContainText('Дождитесь сохранения черновика или устраните конфликт');
  expect(submitted).toBe(1);
});
