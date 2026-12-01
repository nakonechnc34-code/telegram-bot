const {test,expect}=require('@playwright/test');
const fs=require('node:fs');
const path=require('node:path');
const root=path.resolve(__dirname,'../../frontend');
const origin='http://operational.test';
const token='a'.repeat(64);
const now='2026-11-29T12:00:00Z';
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0voAAAAASUVORK5CYII=','base64');
const report={id:'42',title:'Гостевой визит',restaurant_name:'CI Restaurant',completed_at:now,generated_at:now,
 score:50,critical_count:1,photo_count:1,management_summary:'<img src=x onerror=alert(1)>',
 history:[{completed_at:now,score:50}],network_comparison:null,
 violations:[{text:'Униформа',critical:true,comment:'Проверить',before_photo_id:'7',correction:{id:'8',status:'review',due_at:now,overdue:true,after_photo_ids:['9']}}],
 sections:[{title:'Сервис',score:50,items:[{text:'Униформа',status:'failed',value:'no',comment:'Проверить',photo_id:'7'}]}]};
async function mount(page,handler){
 await page.route(origin+'/**',async route=>{
  const request=route.request(),pathname=new URL(request.url()).pathname;
  if(pathname.startsWith('/api/control/'))return route.fulfill(await handler(pathname.slice(13),request));
  const name=pathname==='/control/operational'?'control-operational.html':pathname.slice(1);
  return route.fulfill({body:fs.readFileSync(path.join(root,name)),contentType:name.endsWith('.js')?'application/javascript':name.endsWith('.css')?'text/css':'text/html',
   headers:name.endsWith('.html')?{'Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self';"}:{}});
 });
}
for(const width of [390,1440])test('QR report requires login and offers protected download '+width,async({page})=>{
 await page.setViewportSize({width,height:844});
 const calls=[];let revoked=false;
 await page.addInitScript(()=>{
  Object.defineProperty(navigator,'canShare',{configurable:true,value:data=>data.files?.length===1&&data.files[0] instanceof File});
  Object.defineProperty(navigator,'share',{configurable:true,value:async data=>{window.sharedPDF={keys:Object.keys(data),name:data.files[0].name,type:data.files[0].type,bytes:await data.files[0].text()}}});
 });
 await mount(page,(key,req)=>{
  calls.push({key,auth:req.headers().authorization,body:req.postDataJSON()});
  if(key==='login'||key==='mobile/login')return {json:{token,client_kind:width===390?'mobile':'desktop'}};
  if(key==='checks/operational/download'){expect(width).toBe(390);expect(req.postDataJSON()).toEqual({id:'42',kind:'mobile',session_hint:token.slice(-16)});expect(req.headers().authorization).toBeUndefined();expect(req.isNavigationRequest()).toBe(true);return revoked?{status:403,json:{error:'forbidden'}}:{headers:{'Content-Type':'application/pdf','Content-Disposition':'attachment; filename="WOKKER-Report-42.pdf"'},body:'%PDF-1.4\n%%EOF'}};
  if(req.headers().authorization!=='Bearer '+token||revoked)return {status:403,json:{error:'forbidden'}};
  if(key==='checks/operational')return {json:{report}};
  if(key==='checks/operational/pdf')return {contentType:'application/pdf',body:'%PDF-1.4\n%%EOF'};
  if(key==='checks/report/photo'||key==='checks/operational/evidence')return {contentType:'image/png',body:png};
  return {json:{ok:true}};
 });
 await page.goto(origin+'/control/operational#id=42');
 await expect(page.getByRole('heading',{name:'Вход в WOKKER CONTROL'})).toBeVisible();
 await expect(page.getByText('CI Restaurant')).toHaveCount(0);
 expect(calls).toEqual([{key:'session/resume',auth:undefined,body:{}},{key:'session/resume',auth:undefined,body:{}}]);
 calls.length=0;
 await page.getByLabel('Логин').fill('ci-user');
 await page.getByLabel('Пароль').fill('ci-password');
 await page.getByRole('button',{name:'Войти',exact:true}).click();
 await expect(page.getByText('CI Restaurant',{exact:false})).toBeVisible();
 await expect(page.getByText(report.management_summary,{exact:true})).toBeVisible();
 expect(calls[0].key).toBe(width===390?'mobile/login':'login');
 expect(calls[1].body).toEqual({id:42});
 expect(calls[1].auth).toBe('Bearer '+token);
 expect(page.url()).not.toContain(token);
 await expect(page.getByRole('link',{name:'Вернуться в CONTROL'})).toHaveAttribute('href',width===390?'/control/mobile':'/control');
 await page.getByRole('button',{name:'Фото до',exact:true}).click();
 await expect(page.getByAltText('Фото до')).toBeVisible();
 await expect(page.getByAltText('Фото до')).toHaveAttribute('src',/^data:image\/png/);
 await page.getByRole('button',{name:'Последнее фото после',exact:true}).click();
 await expect(page.getByAltText('Последнее фото после')).toBeVisible();
 expect(calls.find(x=>x.key==='checks/operational/evidence').body).toEqual({id:8,kind:'after',photo_id:'9'});
 const downloaded=page.waitForEvent('download');
 await page.getByRole('button',{name:'Скачать PDF'}).click();
 expect((await downloaded).suggestedFilename()).toBe(width===390?'WOKKER-Report-42.pdf':'WOKKER-Отчёт-42.pdf');
 if(width===390){
  expect(calls.filter(x=>x.key==='checks/operational/download')).toHaveLength(1);
  expect(calls.filter(x=>x.key==='checks/operational/pdf')).toHaveLength(0);
  await page.getByRole('button',{name:'Поделиться PDF'}).click();
  await page.getByRole('button',{name:'Отправить PDF'}).click();
  await expect.poll(()=>page.evaluate(()=>window.sharedPDF)).toEqual({keys:['files'],name:'WOKKER-Отчёт-42.pdf',type:'application/pdf',bytes:'%PDF-1.4\n%%EOF'});
  expect(calls.filter(x=>x.key==='checks/operational/pdf')).toHaveLength(1);
 }else await expect(page.getByRole('button',{name:'Поделиться PDF'})).toHaveCount(0);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
 revoked=true;
 await page.getByRole('button',{name:'Обновить'}).click();
 await expect(page.getByRole('heading',{name:'Вход в WOKKER CONTROL'})).toBeVisible();
 await expect(page.getByText('CI Restaurant',{exact:false})).toHaveCount(0);
});
test('foreign report and malformed fragment never display data',async({page})=>{
 let calls=0;
 await page.addInitScript(t=>sessionStorage.setItem('wokker_control_token',t),token);
 await mount(page,(key,req)=>{calls++;expect(req.postDataJSON()).toEqual({id:99});return{status:404,json:{error:'not_found'}}});
 await page.goto(origin+'/control/operational#id=99');
 await expect(page.locator('#status')).toHaveText('Отчёт недоступен.');
 await expect(page.locator('#workspace')).toBeHidden();
 await page.goto(origin+'/control/operational#id=42&token=bad');
 await expect(page.locator('#status')).toHaveText('Некорректная ссылка на отчёт.');
 expect(calls).toBe(1);
});
test('large PostgreSQL bigint report identifier is transmitted exactly',async({page})=>{
 await page.addInitScript(t=>sessionStorage.setItem('wokker_control_token',t),token);
 await mount(page,(key,req)=>{
  expect(req.postData()).toBe('{"id":9223372036854775807}');
  return {status:404,json:{error:'not_found'}};
 });
 await page.goto(origin+'/control/operational#id=9223372036854775807');
 await expect(page.locator('#status')).toHaveText('Отчёт недоступен.');
});


for(const width of [390,1440])test('Completed guest report needs no review '+width,async({page})=>{
 await page.setViewportSize({width,height:900});
 await page.addInitScript(t=>sessionStorage.setItem('wokker_control_token',t),token);
 const calls=[];
 await mount(page,(key,req)=>{
  calls.push(key);
  if(key==='checks/operational')return{json:{report:{...report,review_required:false,privacy_pending:false}}};
  if(key==='checks/operational/download'){expect(req.postDataJSON()).toEqual({id:'42',kind:'desktop',session_hint:token.slice(-16)});return{headers:{'Content-Type':'application/pdf','Content-Disposition':'attachment; filename="WOKKER-Report-42.pdf"'},body:'%PDF-1.4\n%%EOF'}};
  if(key==='checks/report/photo'||key==='checks/operational/evidence')return{contentType:'image/png',body:png};
  if(key==='checks/operational/pdf')return{contentType:'application/pdf',body:'%PDF-1.4\n%%EOF'};
  return{status:404,json:{error:'not_found'}};
 });
 await page.goto(origin+'/control/operational#id=42');
 await expect(page.getByText('CI Restaurant',{exact:false})).toBeVisible();
 await expect(page.getByRole('button',{name:'Согласовать публикацию'})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'Отозвать согласование'})).toHaveCount(0);
 await expect(page.getByText('Проверка конфиденциальности',{exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'Фото до',exact:true}).click();
 await expect(page.getByAltText('Фото до')).toBeVisible();
 const downloaded=page.waitForEvent('download');
 await page.getByRole('button',{name:'Скачать PDF'}).click();
 expect((await downloaded).suggestedFilename()).toBe(width===390?'WOKKER-Report-42.pdf':'WOKKER-Отчёт-42.pdf');
 expect(calls).not.toContain('checks/operational/review');
});
