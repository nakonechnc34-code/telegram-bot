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


test('portal mobile Control opens the working audit without a second password or a legacy bearer',async({page})=>{
 const frontend=path.resolve(__dirname,'../../frontend');
 const context='1'.repeat(32);
 const calls=[];
 let launched=false;
 const definition={title:'Проверка смены CI',sections:[{title:'Проверка',questions:[
   {type:'yes_no_na',text:'Зона готова к работе?',weight:1,required:true}
 ]}]};
 await page.setViewportSize({width:390,height:844});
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
   if(p.startsWith('/api/control/')){
     const action=p.slice(13);calls.push(action);
     expect(request.headers()['x-wokker-portal']).toBe('control-mobile');
     expect(request.headers()['x-wokker-control-context']).toBe(context);
     expect(request.headers().authorization).toBeUndefined();
     if(action==='me')return route.fulfill({json:{full_name:'Тестовый владелец',client_kind:'mobile',
       mystery_guest:false,can_assign:true,can_self_start:true}});
     if(action==='checks')return route.fulfill({json:{checks:[]}});
     if(action==='tasks')return route.fulfill({json:{tasks:[],user_id:1}});
     if(action==='checks/self-catalog')return route.fulfill({json:{
       restaurants:[{key:'test',name:'Тестовый ресторан'}],
       templates:[{id:2,version:1,title:definition.title,question_count:1}]
     }});
     if(action==='checks/self-start'){
       expect(request.postDataJSON()).toEqual({restaurant_key:'test',template_id:2,version:1});
       return route.fulfill({status:201,json:{resumed:false,check:{id:99,definition,
         restaurant_key:'test',restaurant_name:'Тестовый ресторан',can_complete:true}}});
     }
     if(action==='checks/draft')return route.fulfill({json:{revision:0,photo_keys:[],
       draft:{answers:{},comments:{},index:0}}});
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
 await capture(page,'mobile-control-from-portal');
 await page.getByRole('button',{name:'Начать аудит',exact:true}).click();
 await page.getByRole('button',{name:'Начать аудит: Проверка смены CI'}).click();
 await expect(page.getByText('Зона готова к работе?',{exact:true})).toBeVisible();
 await capture(page,'mobile-control-portal-audit');
 await page.getByRole('link',{name:'На портал',exact:true}).click();
 await expect(page).toHaveURL(/\/mobile$/);
 expect(calls.filter(action=>action==='checks/self-start')).toHaveLength(1);
 expect(calls).not.toContain('session/resume');
 expect(calls).not.toContain('mobile/login');
});
