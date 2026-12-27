const {test,expect}=require('@playwright/test');
const fs=require('node:fs');
const path=require('node:path');
const captures=path.resolve(__dirname,'control-visual-review');
async function capture(page,name){fs.mkdirSync(captures,{recursive:true});expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize().width);await page.screenshot({path:path.join(captures,name+'.png'),animations:'disabled'});}
for(const guest of [false,true]){
test('Mobile 5 session and navigation guest='+guest,async({page})=>{
 const calls=[];
 await page.setViewportSize({width:390,height:844});
 await page.route('http://control.test/**',async route=>{
 const p=new URL(route.request().url()).pathname;
 if(p.startsWith('/api/control/')){
 const key=p.slice(13);calls.push(key);
 expect(route.request().headers().authorization).toBe('Bearer test-mobile');
 if(key==='me')return route.fulfill({json:{full_name:'Test',mystery_guest:guest,can_assign:false}});
 if(key==='checks')return route.fulfill({json:{checks:guest?[]:Array.from({length:10},(_,i)=>({id:i+1,definition:{title:'Аудит ресторана',sections:[]},restaurant_name:['Океания','Вернадка','ЦДМ'][i%3],restaurant_key:String(i%3),completed_at:new Date(Date.now()-Math.floor(i/3)*86400000).toISOString(),score:82-i,can_complete:true}))}});
 if(key==='tasks'&&!guest)return route.fulfill({json:{tasks:[{id:1,assignee_id:1,status:'new',description:'Проверить маркировку продукции',restaurant_name:'Океания',restaurant_key:'0',due_at:'2020-01-01T12:00:00Z'},{id:2,assignee_id:1,status:'review',description:'Устранить нарушение чистоты',restaurant_name:'ЦДМ',restaurant_key:'2'}],user_id:1}});
 if(key==='logout')return route.fulfill({json:{ok:true}});
 return route.fulfill({status:403,json:{error:'forbidden'}});
 }
 const name=p==='/'?'control-mobile-v3.html':p.slice(1);
 const file=path.resolve(__dirname,'../../frontend',name);
 if(!fs.existsSync(file))return route.fulfill({status:404});
 return route.fulfill({body:fs.readFileSync(file),contentType:name.endsWith('.js')?'application/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','test-mobile'));
 await page.goto('http://control.test/');
 await expect(page.locator('#navigation')).toBeVisible();
 await expect(page.locator('#view h1')).toHaveText(guest?'Мои проверки':'Обзор');
 if(guest){await expect(page.locator('[data-page=overview]')).toBeHidden();await expect(page.locator('[data-page=corrections]')).toBeHidden();}
 if(!guest){await capture(page,'mobile-5-overview');await page.locator('[data-page=reports]').click();await expect(page.locator('#view h1')).toHaveText('Аудиты');await capture(page,'mobile-5-audits-populated');await page.locator('[data-page=corrections]').click();await expect(page.locator('#view h1')).toHaveText('Задачи');await capture(page,'mobile-5-tasks-populated');}
 await page.locator('[data-page=profile]').click();
 await expect(page.locator('#view h1')).toHaveText('Профиль');
 await expect(page.getByRole('button',{name:'Назначить проверку'})).toHaveCount(0);
 await capture(page,guest?'mobile-5-guest-profile':'mobile-5-profile');
 await page.locator('#logout').click();
 await expect(page.locator('#login')).toBeVisible();
 await expect(page.locator('#navigation')).toBeHidden();
 expect(await page.evaluate(()=>sessionStorage.getItem('wokker_control_mobile_token'))).toBeNull();
 if(guest)expect(calls).not.toContain('tasks');else expect(calls).toContain('tasks');
});
}


for(const width of [390,320])test('Wokker iPhone portal Control: pick, conduct, report and return at '+width,async({page})=>{
 const frontend=path.resolve(__dirname,'../../frontend');
 const context='1'.repeat(32);
 const calls=[];
 const compact=process.env.CONTROL_VISUAL_BASELINE==='compact';
 const longTitle='Полная проверка соблюдения стандартов обслуживания и безопасности пищевой продукции';
 let launched=false,started=false,completed=false,revision=0;
 let draft={answers:{},comments:{},index:0};
 const definition={title:'Проверка смены',sections:[{title:'Готовность ресторана',questions:[
   {type:'yes_no_na',text:'Зона готова к работе?',weight:4,required:true},
   {type:'yes_no_na',text:'Маркировка на заготовках на месте?',weight:1,required:true}
 ]}]};
 const stamp='2026-12-14T07:15:00Z';
 const inspections=[
  {id:50,title:'Контроль открытия',restaurant_name:'Точка А',restaurant_key:'alpha',score:94,completed_at:'2026-12-14T06:35:00Z'},
  {id:51,title:'Соблюдение стандартов',restaurant_name:'Точка Б',restaurant_key:'beta',score:88,completed_at:'2026-12-13T16:10:00Z'},
  {id:52,title:'Чистота и хранение',restaurant_name:'Точка В',restaurant_key:'gamma',score:76,completed_at:'2026-12-12T10:20:00Z'},
  {id:53,title:'Приёмка смены',restaurant_name:'Точка А',restaurant_key:'alpha',score:null,due_at:'2026-12-14T16:00:00Z'},
  {id:54,title:'Температурный контроль',restaurant_name:'Точка Б',restaurant_key:'beta',score:null,due_at:'2026-12-13T19:00:00Z'}
 ].map(({title,...row})=>({...row,definition:{title,sections:[]},can_complete:true}));
 const tasks=[
  {id:1,assignee_id:1,status:'new',description:'Обновить маркировку заготовок',restaurant_name:'Точка А',restaurant_key:'alpha',due_at:'2026-12-13T10:00:00Z'},
  {id:2,assignee_id:1,status:'in_progress',description:'Заменить лист журнала температур',restaurant_name:'Точка Б',restaurant_key:'beta',due_at:'2026-12-14T16:00:00Z'},
  {id:3,assignee_id:1,status:'review',description:'Проверить освещение склада',restaurant_name:'Точка В',restaurant_key:'gamma',due_at:'2026-12-14T11:00:00Z'},
  {id:4,assignee_id:1,status:'closed',description:'Очистить зону выдачи заказов',restaurant_name:'Точка А',restaurant_key:'alpha',due_at:'2026-12-12T09:00:00Z'}
 ];
 const check={id:99,definition,restaurant_key:'test',restaurant_name:'Тестовый ресторан',
   can_complete:true,completed_at:stamp,due_at:stamp,score:80,version:1,report_revision:1};
 await page.clock.setFixedTime(new Date('2026-12-14T09:00:00Z'));
 await page.setViewportSize({width,height:width===320?720:844});
 await page.emulateMedia({reducedMotion:width===320?'reduce':'no-preference'});
 if(width===320)await page.addInitScript(()=>document.addEventListener('DOMContentLoaded',()=>{
   document.documentElement.style.fontSize='24px';
 }));
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','unrelated-legacy-fixture'));
 await page.route('http://control.test/**',async route=>{
   const request=route.request(),p=new URL(request.url()).pathname;
   if(p==='/api/portal/launch'){
     expect(request.method()).toBe('POST');
     expect(new URLSearchParams(request.postData()).get('destination')).toBe('/mobile/control');
     launched=true;
     // WebKit route.fulfill cannot render HTTP redirects; the aiohttp/PG test
     // independently verifies the actual ticketed HTTP 303 and cookie contract.
     return route.fulfill({contentType:'text/html',body:"<script>location.replace('/mobile/control')</script>"});
   }
   if(p==='/api/portal/mobile/workspace')return route.fulfill({json:{
     connected_modules:{},workdesk_role:'owner',control_mobile:'/mobile/control'}});
   if(p==='/api/control/checks/operational/download'){
     calls.push('download');
     const form=new URLSearchParams(request.postData());
     expect(form.get('id')).toBe('99');
     expect(form.get('kind')).toBe('control-mobile');
     expect(form.get('session_hint')).toBe(context);
     return route.fulfill({status:204});
   }
   if(p.startsWith('/api/control/')){
     const action=p.slice(13);calls.push(action);
     expect(request.headers()['x-wokker-portal']).toBe('control-mobile');
     expect(request.headers()['x-wokker-control-context']).toBe(context);
     expect(request.headers().authorization).toBeUndefined();
     if(action==='me')return route.fulfill({json:{full_name:'Тестовый владелец',client_kind:'mobile',
       mystery_guest:false,can_assign:true,can_self_start:true}});
     if(action==='checks')return route.fulfill({json:{checks:[...inspections,...(completed?[check]:
       started?[{...check,completed_at:undefined,score:null}]:[])]}});
     if(action==='tasks')return route.fulfill({json:{tasks,user_id:1}});
     if(action==='tasks/evidence'){
       expect(request.postDataJSON()).toEqual({id:3});
       return route.fulfill({json:{after:[],history:[{action:'submit',created_at:'2026-12-14T06:40:00Z'}]}});
     }
     if(action==='tasks/change'){
       expect(request.postDataJSON()).toEqual({id:1,action:'start'});
       tasks[0].status='in_progress';return route.fulfill({json:{ok:true}});
     }
     if(action==='checks/self-catalog')return route.fulfill({json:{
       restaurants:[{key:'test',name:'Тестовый ресторан'}],
       templates:[{id:2,version:1,title:definition.title,question_count:2},
         {id:3,version:3,title:'Соблюдение стандартов',question_count:8},
         {id:4,version:1,title:longTitle,question_count:24}]
     }});
     if(action==='checks/self-start'){
       expect(request.postDataJSON()).toEqual({restaurant_key:'test',template_id:2,version:1});
       started=true;
       return route.fulfill({status:201,json:{resumed:false,check:{id:99,definition,
         restaurant_key:'test',restaurant_name:'Тестовый ресторан',can_complete:true}}});
     }
     if(action==='checks/draft')return route.fulfill({json:{revision,photo_keys:[],draft}});
     if(action==='checks/draft/save'){
       const body=request.postDataJSON();
       expect(body.revision).toBe(revision);
       draft=body.draft;
       return route.fulfill({json:{revision:++revision}});
     }
     if(action==='checks/complete'){
       const body=request.postDataJSON();
       expect(body.revision).toBe(revision);
       expect(body.answers['0:0'].value).toBe('yes');
       expect(body.answers['0:1'].value).toBe('no');
       completed=true;return route.fulfill({json:{ok:true}});
     }
     if(action==='checks/report')return route.fulfill({json:{report:{...check,summary:{
       earned:4,possible:5,passed:1,failed:1,excluded:0,evidence:0,unanswered:0,unknown:0
     },sections:[{title:'Готовность ресторана',score:80,earned:4,possible:5,failed:1,items:[
       {...definition.sections[0].questions[0],status:'passed',value:'yes'},
       {...definition.sections[0].questions[1],status:'failed',value:'no'}
     ]}]}}});
     return route.fulfill({status:400,json:{error:'Unexpected fixture route: '+action}});
   }
   if(p==='/mobile/control'){
     expect(launched).toBe(true);
     const raw=fs.readFileSync(path.join(frontend,'control-mobile-v3.html'),'utf8')
       .replace('<body>','<body data-portal-control-context="'+context+'">')
       .replace('</header>','<a id="portalReturn" class="quiet" href="/mobile">На портал</a></header>')
       .replace(/<section id="login">[\s\S]*?<\/section>/,'<section id="login" hidden></section>')
       .replace('<script defer src="/control-mobile-pwa.js"></script>','');
     return route.fulfill({contentType:'text/html; charset=utf-8',body:raw});
   }
   const name=p==='/mobile'?'portal-mobile.html':p.slice(1);
   const asset=path.join(frontend,name);
   if(!fs.existsSync(asset))return route.fulfill({status:404});
   if(name.endsWith('.html'))return route.fulfill({path:asset,contentType:'text/html; charset=utf-8'});
   return route.fulfill({path:asset});
 });
 await page.goto('http://control.test/mobile');
 await page.getByRole('link',{name:'Wokker Control',exact:true}).click();
 await expect(page).toHaveURL(/\/mobile\/control$/);
 await expect(page.locator('input[type=password]')).toHaveCount(0);
 await expect(page.locator('#view h1')).toHaveText('Обзор');
 await expect(page.locator('.control-portal-mark')).toBeVisible();
 await expect(page.locator('.control-legacy-brand')).toBeHidden();
 await expect(page.locator('header #portalReturn')).toHaveCount(0);
 await expect(page.getByRole('link',{name:'На портал',exact:true})).toHaveCount(0);
 await expect(page.locator('#navigation')).toHaveCSS('border-top-left-radius','23px');
 await expect(page.locator('#navigation [aria-current=page]')).toHaveCSS('background-color','rgba(0, 0, 0, 0)');
 expect(await page.locator('#navigation button').evaluateAll(nodes=>nodes.every(n=>n.getBoundingClientRect().height>=48))).toBe(true);
 if(width===320)await expect(page.locator('#view .self-start-entry')).toHaveCSS('animation-name','none');
 await capture(page,'control-wokker-'+width+'-overview');
 await expect(page.locator('.mobile-overview-results .overview-metric')).toHaveCount(4);
 if(!compact){
   await expect(page.locator('.mobile-overview-results .overview-metric').first()).toContainText('86,0%');
   await expect(page.getByRole('button',{name:'Открыть задачи'})).toHaveCount(0);
 }
 const dock=page.locator('#navigation');
 await dock.getByRole('button',{name:'Задачи'}).click();
 await expect(page.getByRole('heading',{name:'Обновить маркировку заготовок'})).toBeVisible();
 await page.evaluate(()=>window.scrollTo(0,0));
 await capture(page,'control-wokker-'+width+'-tasks');
 if(!compact){
   await expect(page.getByRole('heading',{name:'Очистить зону выдачи заказов'})).toBeHidden();
   await page.getByRole('button',{name:'Готовые 1',exact:true}).click();
   await expect(page.getByRole('heading',{name:'Очистить зону выдачи заказов'})).toBeVisible();
   await expect(page.getByRole('heading',{name:'Обновить маркировку заготовок'})).toBeHidden();
   await capture(page,'control-wokker-'+width+'-tasks-done');
   await page.getByRole('button',{name:'Активные 3',exact:true}).click();
   const reviewed=page.locator('article').filter({has:page.getByRole('heading',{name:'Проверить освещение склада'})});
   await reviewed.getByText('Фото и история',{exact:true}).click();
   await expect(reviewed.getByText(/Отправлено ·/)).toBeVisible();
   await page.getByRole('button',{name:'Взять в работу',exact:true}).click();
   const startedTask=page.locator('article').filter({has:page.getByRole('heading',{name:'Обновить маркировку заготовок'})});
   await startedTask.getByText('Подтвердить исправление',{exact:true}).click();
   await expect(startedTask.getByRole('button',{name:'Отправить на проверку',exact:true})).toBeVisible();
 }
 await dock.getByRole('button',{name:'Аудиты'}).click();
 await expect(page.getByRole('button',{name:/Контроль открытия.*Отчёт готов/})).toBeVisible();
 await page.evaluate(()=>window.scrollTo(0,0));
 await capture(page,'control-wokker-'+width+'-history');
 if(!compact){
   await page.getByRole('button',{name:'В процессе 2',exact:true}).click();
   await expect(page.getByRole('button',{name:/Приёмка смены.*В процессе/})).toBeVisible();
   await expect(page.getByRole('button',{name:/Контроль открытия.*Отчёт готов/})).toHaveCount(0);
   await capture(page,'control-wokker-'+width+'-history-active');
 }
 await dock.getByRole('button',{name:'Обзор'}).click();
 await expect(page.getByRole('heading',{name:'Обзор',exact:true})).toBeVisible();
 await expect(page.locator('.mobile-overview-results .overview-metric').first()).toHaveCSS('background-color','rgba(0, 0, 0, 0)');
 const filter=page.locator('.control-results-filter summary');
 await filter.click();
 await expect(page.getByLabel('Период',{exact:true})).toBeVisible();
 await filter.click();
 await page.getByRole('button',{name:'Начать проверку',exact:true}).click();
 await expect(page.getByRole('button',{name:'Начать аудит: Соблюдение стандартов'})).toBeVisible();
 await expect(page.locator('.self-start-arrow').first()).toHaveText('Начать');
 const catalogPanel=page.locator('.self-start-catalog');
 await expect(catalogPanel.getByRole('button',{name:'Начать аудит: '+longTitle})).toBeVisible();
 const baseline=fs.readFileSync(path.join(frontend,'control-mobile-v3.css'),'utf8').split('/* Unified checklist catalog — approved v3.')[0];
 const captureCatalog=async (label)=>{
   // The old CSS is the unmodified prefix of the shipped stylesheet. Keep the
   // same real screen/DOM, fixture and viewport for before/after comparison.
   await page.evaluate(()=>[...document.styleSheets].find(s=>s.href?.includes('control-mobile-v3.css')).disabled=true);
   const style=await page.addStyleTag({content:baseline});
   fs.mkdirSync(captures,{recursive:true});
   await catalogPanel.screenshot({path:path.join(captures,'control-catalog-'+label+'-before.png'),animations:'disabled'});
   await style.evaluate(el=>el.remove());
   await page.evaluate(()=>[...document.styleSheets].find(s=>s.href?.includes('control-mobile-v3.css')).disabled=false);
   await expect(catalogPanel).toHaveCSS('background-color','rgb(255, 255, 255)');
   await expect(catalogPanel).toHaveCSS('box-shadow','none');
   const rows=catalogPanel.locator('.self-start-template');
   await expect(rows).toHaveCount(3);
   await expect(rows.nth(0)).toHaveCSS('border-top-width','0px');
   await expect(rows.nth(1)).toHaveCSS('border-top-width','1px');
   await expect(rows.nth(1)).toHaveCSS('border-right-width','0px');
   await expect(rows.nth(1)).toHaveCSS('border-bottom-width','0px');
   await expect(rows.nth(1)).toHaveCSS('border-left-width','0px');
   expect(await rows.evaluateAll(items=>items.every(row=>{
     const title=row.querySelector('strong'), action=row.querySelector('.self-start-arrow');
     const range=document.createRange();range.selectNodeContents(title);
     const rb=row.getBoundingClientRect(), tb=title.getBoundingClientRect(), ab=action.getBoundingClientRect();
     const rects=[...range.getClientRects()];
     range.selectNodeContents(action);const text=range.getBoundingClientRect();
     const fits=r=>r.left>=rb.left-1&&r.right<=rb.right+1&&r.top>=rb.top-1&&r.bottom<=rb.bottom+1;
     return row.offsetHeight>=44&&fits(tb)&&fits(ab)&&rects.every(fits)&&
       rects.every(r=>r.right<=ab.left+1||r.bottom<=ab.top+1||r.top>=ab.bottom-1)&&
       Math.abs((ab.left+ab.right-text.left-text.right)/2)<2&&
       Math.abs((ab.top+ab.bottom-text.top-text.bottom)/2)<3&&
       getComputedStyle(title).whiteSpace==='normal'&&title.scrollWidth<=title.clientWidth+1;
   }))).toBe(true);
   expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize().width);
   await catalogPanel.screenshot({path:path.join(captures,'control-catalog-'+label+'-after.png'),animations:'disabled'});
 };
 if(!compact){
   await captureCatalog(width===320?'320-large-font':'390');
   if(width===390){
     await page.setViewportSize({width:1440,height:1000});
     await captureCatalog('desktop-1440');
     await page.setViewportSize({width,height:844});
   }
 }
 await capture(page,'control-wokker-'+width+'-catalog');
 // Clicking the title (not merely the red action) still invokes the real row handler exactly once.
 await page.getByRole('button',{name:'Начать аудит: Проверка смены'}).locator('strong').click();
 await expect(page.getByText('Зона готова к работе?',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Да',exact:true}).first().click();
 await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow','1');
 await expect(page.getByText('Отвечено 1 из 2',{exact:true})).toBeVisible();
 await page.evaluate(()=>window.scrollTo(0,0));
 await capture(page,'control-wokker-'+width+'-audit');
 await expect(page.locator('#navigation')).toBeHidden();
 await expect(page.getByRole('link',{name:'На портал',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'Сохранить и выйти',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Мои проверки',exact:true})).toBeVisible();
 expect(draft.answers['0:0'].value).toBe('yes');
 await page.locator('.check-card').filter({has:page.getByRole('heading',{name:'Проверка смены'})}).getByRole('button',{name:'Начать проверку',exact:true}).click();
 await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow','1');
 await page.getByRole('button',{name:'Нет',exact:true}).last().click();
 await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow','2');
 await page.getByRole('button',{name:'Завершить проверку'}).click();
 await expect(page.getByRole('heading',{name:'Аудиты',exact:true})).toBeVisible();
 const audit=page.getByRole('button',{name:/Проверка смены.*Отчёт готов/});
 await expect(audit).toBeVisible();
 if(width===390){
   const listDownload=page.waitForRequest(r=>r.url().endsWith('/api/control/checks/operational/download'));
   await page.getByRole('button',{name:'Скачать PDF: Проверка смены'}).click();
   await listDownload;
 }
 await audit.click();
 await expect(page.getByRole('heading',{name:'Итоговый отчёт'})).toBeVisible();
 await expect(page.getByText('80%',{exact:true}).first()).toBeVisible();
 if(!compact&&width===320){
   const metricsFit=await page.locator('.control-review-report .report-metrics').evaluate(node=>{
     const lines=[...node.querySelectorAll('.report-metric')];
     return lines.length===4&&lines.every(line=>{
       const label=line.querySelector('span'),number=line.querySelector('strong');
       const range=document.createRange();range.selectNodeContents(number);
       return label.getBoundingClientRect().right+3<=number.getBoundingClientRect().left&&range.getClientRects().length===1;
     });
   });
   expect(metricsFit).toBe(true);
 }
 await expect(page.getByText(/Проверяющий|Провёл проверку/)).toHaveCount(0);
 await capture(page,'control-wokker-'+width+'-report');
 if(width===390){
   const download=page.waitForRequest(r=>r.url().endsWith('/api/control/checks/operational/download'));
   await page.getByRole('button',{name:'Скачать PDF'}).click();
   await download;
 }
 await expect(page.getByRole('link',{name:'На портал',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'Профиль',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Профиль',exact:true})).toBeVisible();
 const portalLink=page.getByRole('link',{name:'На портал',exact:true});
 await expect(portalLink).toHaveAttribute('href','/mobile');
 await expect(page.locator('.mobile-profile-card').getByRole('link',{name:'На портал',exact:true})).toBeVisible();
 await expect(page.locator('#view').getByRole('button',{name:'Выйти',exact:true})).toBeVisible();
 await page.evaluate(()=>window.scrollTo(0,0));
 const hit=await portalLink.boundingBox();
 // Verify the layout target; a translated ancestor can produce a fractional DOMRect.
 expect(await portalLink.evaluate(el=>el.offsetHeight)).toBeGreaterThanOrEqual(48);
 expect(hit.y+hit.height).toBeLessThan(page.viewportSize().height-58);
 await capture(page,'control-wokker-'+width+'-profile');
 await portalLink.click();
 await expect(page).toHaveURL(/\/mobile$/);
 await expect(page.getByRole('link',{name:'Wokker Control',exact:true})).toBeVisible();
 await page.goBack();
 await expect(page).toHaveURL(/\/mobile\/control$/);
 await expect(page.locator('input[type=password]')).toHaveCount(0);
 await expect(page.getByRole('heading',{name:'Обзор',exact:true})).toBeVisible();
 expect(calls.filter(action=>action==='checks/self-start')).toHaveLength(1);
 expect(calls).not.toContain('session/logout');
 expect(calls).not.toContain('session/resume');
 expect(calls).not.toContain('mobile/login');
});
