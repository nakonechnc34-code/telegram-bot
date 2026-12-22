const fs=require('node:fs');
const path=require('node:path');
const {test,expect,devices}=require('@playwright/test');
const iphone=devices['iPhone 13'];
test.use({isMobile:iphone.isMobile,hasTouch:iphone.hasTouch,userAgent:iphone.userAgent});

for(const width of [390,320])test('Territorial manager sees the authorized Journal on mobile '+width,async({page},info)=>{
 const frontend=path.resolve(__dirname,'../../frontend');
 const calls=[];
 let launched=false;
 const done={id:'17',restaurant:'Другая территория',title:'Проверка смены',category:'audit',
   state:'active',score:92,due_at:null,completed_at:'2026-12-14T06:35:00Z'};
 const active={...done,id:'18',title:'Проверка открытия',score:null,completed_at:null};
 await page.clock.setFixedTime(new Date('2026-12-14T09:00:00Z'));
 await page.setViewportSize({width,height:width===320?720:844});
 if(width===320)await page.addInitScript(()=>document.addEventListener('DOMContentLoaded',()=>{
   document.documentElement.style.fontSize='150%';
 },{once:true}));
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','unrelated-legacy-fixture'));
 await page.route('http://control.test/**',async route=>{
   const request=route.request(),p=new URL(request.url()).pathname;
   if(p==='/api/portal/launch'){
     expect(request.method()).toBe('POST');
     expect(new URLSearchParams(request.postData()).get('destination')).toBe('/mobile/control');
     launched=true;return route.fulfill({contentType:'text/html',body:"<script>location.replace('/mobile/control')</script>"});
   }
   if(p==='/api/portal/mobile/workspace')return route.fulfill({json:{
     connected_modules:{control:'/mobile/control'},workdesk_role:'territory_manager',control_mobile:'/mobile/control'}});
   if(p.startsWith('/api/control/')){calls.push(p);return route.fulfill({status:403});}
   if(p==='/api/portal/control/registry'){
     const {mode,offset=0}=request.postDataJSON();
     expect(['pending','completed']).toContain(mode);expect(offset).toBe(0);
     expect(request.headers().authorization).toBeUndefined();
     return route.fulfill({json:{checks:[mode==='completed'?done:active],more:false}});
   }
   if(p==='/api/portal/control/report'){
     expect(request.postDataJSON()).toEqual({id:'17'});
     return route.fulfill({json:{check:done,sections:[{title:'Готовность ресторана',passed:4,failed:1,score:80}]}});
   }
   if(p==='/mobile/control'){
     expect(launched).toBe(true);
     const raw=fs.readFileSync(path.join(frontend,'control-mobile-v3.html'),'utf8')
       .replace('<body>','<body data-portal-control-context="" data-portal-control-readonly="">')
       .replace('</header>','<a id="portalReturn" class="quiet" href="/mobile">На портал</a></header>')
       .replace(/<section id="login">[\s\S]*?<\/section>/,'<section id="login" hidden></section>')
       .replace(/<script defer src="\/control-report-v3\.js[^"]*"><\/script>/,'')
       .replace('<script defer src="/control-mobile-pwa.js"></script>','');
     return route.fulfill({contentType:'text/html; charset=utf-8',body:raw});
   }
   const name=p==='/mobile'?'portal-mobile.html':p.slice(1);
   const asset=path.join(frontend,name);
   return fs.existsSync(asset)?route.fulfill({path:asset}):route.fulfill({status:404});
 });
 await page.goto('http://control.test/mobile');
 await page.getByRole('link',{name:'Wokker Control',exact:true}).click();
 await expect(page.locator('#view h1')).toHaveText('Обзор');
 await expect(page.locator('.control-portal-mark')).toBeVisible();
 await expect(page.locator('input[type=password]')).toHaveCount(0);
 await expect(page.locator('.overview-trend').getByText(/Другая территория/).first()).toBeVisible();
 await expect(page.getByRole('button',{name:'Начать проверку'})).toHaveCount(0);
 await expect(page.getByRole('img',{name:/Средняя оценка: 92/})).toBeVisible();
 await expect(page.getByRole('button',{name:'Все аудиты',exact:true})).toBeVisible();
 await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);

 const folder=path.join(__dirname,'control-visual-review',info.project.name||'default');
 fs.mkdirSync(folder,{recursive:true});
 await page.screenshot({path:folder+'/control-tu-overview-'+width+'.png'});
 await page.getByRole('button',{name:'Аудиты',exact:true}).click();
 await expect(page.getByText('Проверка открытия')).toBeVisible();
 await page.getByRole('button',{name:/Проверка смены/}).click();
 await expect(page.locator('#view h1')).toHaveText('Итоговый отчёт');
 await expect(page.getByText('Готовность ресторана')).toBeVisible();
 await expect(page.locator('.readonly-report-hero')).toHaveCSS('background-color','rgb(32, 37, 50)');
 await expect(page.getByText(/Автор|Доказательства/)).toHaveCount(0);
 await expect(page.getByRole('button',{name:/PDF/})).toHaveCount(0);
 await page.screenshot({path:folder+'/control-tu-report-'+width+'.png'});
 await expect(page.getByRole('button',{name:'Задачи',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'Профиль',exact:true}).click();
 await expect(page.locator('#view').getByRole('link',{name:'На портал'})).toBeVisible();
 await page.getByRole('link',{name:'На портал'}).click();
 await expect(page).toHaveURL(/\/mobile$/);
 expect(calls).toEqual([]);
});


test('standards specialist launches completed-only Control without pending request or portal bounce',async({page})=>{
 const frontend=path.resolve(__dirname,'../../frontend');
 const calls=[], legacy=[];
 const done={id:'17',restaurant:'Другая территория',title:'Проверка смены',category:'audit',
   state:'active',score:92,due_at:null,completed_at:'2026-12-14T06:35:00Z'};
 await page.clock.setFixedTime(new Date('2026-12-14T09:00:00Z'));
 await page.setViewportSize({width:390,height:844});
 await page.route('http://control.test/**',async route=>{
   const request=route.request(),p=new URL(request.url()).pathname;
   if(p==='/api/portal/launch'){
     expect(new URLSearchParams(request.postData()).get('destination')).toBe('/mobile/control');
     return route.fulfill({contentType:'text/html',body:"<script>location.replace('/mobile/control')</script>"});
   }
   if(p==='/api/portal/mobile/workspace')return route.fulfill({json:{
     connected_modules:{control:'/mobile/control'},workdesk_role:'standards_specialist',control_mobile:'/mobile/control'}});
   if(p.startsWith('/api/control/')){legacy.push(p);return route.fulfill({status:403});}
   if(p==='/api/portal/control/registry'){
     const {mode,offset=0}=request.postDataJSON();calls.push([mode,offset]);
     if(mode!=='completed')return route.fulfill({status:403,json:{error:'Доступны только завершённые проверки.'}});
     return route.fulfill({json:{checks:[offset?{...done,id:'18',title:'Проверка кухни'}:done],more:offset===0}});
   }
   if(p==='/api/portal/control/report'){
     expect(request.postDataJSON()).toEqual({id:'17'});
     return route.fulfill({json:{check:done,sections:[{title:'Готовность ресторана',passed:4,failed:1,score:80}]}});
   }
   if(p==='/mobile/control'){
     const raw=fs.readFileSync(path.join(frontend,'control-mobile-v3.html'),'utf8')
       .replace('<body>','<body data-portal-control-context="" data-portal-control-readonly="" data-portal-control-completed-only="">')
       .replace('</header>','<a id="portalReturn" class="quiet" href="/mobile">На портал</a></header>')
       .replace(/<section id="login">[\s\S]*?<\/section>/,'<section id="login" hidden></section>')
       .replace(/<script defer src="\/control-report-v3\.js[^"]*"><\/script>/,'')
       .replace('<script defer src="/control-mobile-pwa.js"></script>','');
     return route.fulfill({contentType:'text/html; charset=utf-8',body:raw});
   }
   const name=p==='/mobile'?'portal-mobile.html':p.slice(1);
   const asset=path.join(frontend,name);
   return fs.existsSync(asset)?route.fulfill({path:asset}):route.fulfill({status:404});
 });
 await page.goto('http://control.test/mobile');
 await page.getByRole('link',{name:'Wokker Control',exact:true}).click();
 await expect(page).toHaveURL(/\/mobile\/control$/);
 await expect(page.locator('#view h1')).toHaveText('Обзор');
 await expect(page.getByRole('button',{name:'Начать проверку'})).toHaveCount(0);
 await page.getByRole('button',{name:'Аудиты',exact:true}).click();
 await expect(page.getByText('Проверка смены')).toBeVisible();
 await expect(page.getByRole('button',{name:/В процессе/})).toHaveCount(0);
 await page.getByRole('button',{name:'Показать ещё'}).click();
 await expect(page.getByText('Проверка кухни')).toBeVisible();
 await page.getByRole('button',{name:/Проверка смены/}).click();
 await expect(page.locator('#view h1')).toHaveText('Итоговый отчёт');
 await page.getByRole('button',{name:'Профиль',exact:true}).click();
 await expect(page.getByText('Специалист по стандартам',{exact:true})).toBeVisible();
 expect(calls).toEqual([['completed',0],['completed',1]]);
 expect(legacy).toEqual([]);
 await page.getByRole('link',{name:'На портал'}).click();
 await expect(page).toHaveURL(/\/mobile$/);
});
