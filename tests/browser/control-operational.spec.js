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
 await mount(page,(key,req)=>{
  calls.push({key,auth:req.headers().authorization,body:req.postDataJSON()});
  if(key==='login'||key==='mobile/login')return {json:{token,client_kind:width===390?'mobile':'desktop'}};
  if(req.headers().authorization!=='Bearer '+token||revoked)return {status:403,json:{error:'forbidden'}};
  if(key==='checks/operational')return {json:{report}};
  if(key==='checks/operational/pdf')return {contentType:'application/pdf',body:'%PDF-1.4\n%%EOF'};
  if(key==='checks/report/photo'||key==='checks/operational/evidence')return {contentType:'image/png',body:png};
  return {json:{ok:true}};
 });
 await page.goto(origin+'/control/operational#id=42');
 await expect(page.getByRole('heading',{name:'Вход в WOKKER CONTROL'})).toBeVisible();
 await expect(page.getByText('CI Restaurant')).toHaveCount(0);
 expect(calls).toHaveLength(0);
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
 expect((await downloaded).suggestedFilename()).toBe('WOKKER-Operational-42.pdf');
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


test('Desktop HR must inspect evidence and attest before publishing guest report',async({page})=>{
 await page.setViewportSize({width:1440,height:900});
 await page.addInitScript(t=>sessionStorage.setItem('wokker_control_token',t),token);
 let published=false,attempts=0;
 const review={revision:'5',published:false,complete:true,before:[{photo_id:'7'}],after:[],comments:[],answers:{'0:0':{value:'no',comment:'Synthetic review text'}}};
 await mount(page,(key,req)=>{
  if(key==='checks/operational')return{json:{report:{...report,review_required:!published,privacy_review:{...review,published}}}};
  if(key==='checks/report/photo')return{contentType:'image/png',body:png};
  if(key==='checks/operational/review'){
   expect(req.headers().authorization).toBe('Bearer '+token);
   expect(req.postDataJSON()).toEqual({id:42,revision:'5',approved:!published});
   attempts++;published=!published;return{json:{published}};
  }
  return{status:404,json:{error:'not_found'}};
 });
 await page.goto(origin+'/control/operational#id=42');
 const approve=page.getByRole('button',{name:'Согласовать публикацию'});
 await expect(approve).toBeDisabled();
 await page.getByLabel('Я проверил все материалы. Они не раскрывают личность тайного гостя.').check();
 await expect(approve).toBeDisabled();
 await page.getByRole('button',{name:'Проверить фото до · 7',exact:true}).click();
 await expect(page.getByText('Проверено фотографий: 1 из 1')).toBeVisible();
 await expect(approve).toBeEnabled();
 await approve.click();
 await expect(page.getByText('Материалы согласованы.',{exact:true})).toBeVisible();
 expect(attempts).toBe(1);
 await page.getByRole('button',{name:'Отозвать согласование'}).click();
 await expect(page.getByText('Материалы не опубликованы.',{exact:true})).toBeVisible();
 expect(attempts).toBe(2);
});
