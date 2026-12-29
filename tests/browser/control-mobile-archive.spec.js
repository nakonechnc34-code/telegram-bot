const {test,expect}=require('@playwright/test');
const fs=require('node:fs');
const path=require('node:path');
const FRONT=path.resolve(__dirname,'../../frontend');
const context='a'.repeat(32);
const longAuditTitles=["Проверка рабочего пространства: все поверхности должны быть чистыми, исправными и готовыми к безопасной работе.","Проверяется соответствие всех элементов оформления, хранения и маркировки действующим стандартам качества."];
async function assertItemLayout(page){
 const sizes=await page.locator('.control-archive-item').evaluateAll(nodes=>nodes.map(el=>{
  const title=el.querySelector('.control-archive-item-title'),status=el.querySelector('.control-archive-item-status'),label=status.querySelector('.control-archive-status-label'),icon=status.querySelector('.control-archive-status-icon');
  const t=title.getBoundingClientRect(),s=status.getBoundingClientRect(),box=el.getBoundingClientRect(),photos=el.querySelector('.control-archive-item-photos'),p=photos&&!photos.matches(':empty')?photos.getBoundingClientRect():null;
  const textRects=node=>{const r=document.createRange();r.selectNodeContents(node);return [...r.getClientRects()].filter(x=>x.width>0&&x.height>0)};
  const titleRects=textRects(title),labelRects=textRects(label),i=icon.getBoundingClientRect();
  const inside=(r,b)=>r.left>=b.left-2&&r.right<=b.right+2;
  const levels=new Set(labelRects.map(r=>Math.round(r.top)));
  return {label:label.textContent, checks:{
   titleWithin:inside(t,box)&&titleRects.length>0&&titleRects.every(r=>inside(r,t)),
   statusWithin:inside(s,box)&&inside(i,s)&&labelRects.every(r=>inside(r,s)),
   labelSingleLine:labelRects.length>0&&levels.size===1,
   labelAfterIcon:labelRects.every(r=>r.left>=i.right-1),
   statusBelow:s.top>=t.bottom-1,photosBelow:!p||p.top>=s.bottom-1,
   fullText:title.scrollHeight<=title.clientHeight+1&&title.scrollWidth<=title.clientWidth+1&&label.scrollWidth<=label.clientWidth+1&&label.scrollHeight<=label.clientHeight+1,
   visibleIcon:icon.getAttribute('aria-hidden')==='true'&&i.width>0&&i.height>0},
   geometry:{box:[box.width,box.height],title:[t.width,t.height],label:labelRects.map(r=>[r.x,r.y,r.width,r.height]),status:[s.width,s.height],icon:[i.width,i.height],font:getComputedStyle(label).fontSize}};
 }));
 expect(sizes.length).toBeGreaterThan(0);
 for(const item of sizes)for(const [key,value] of Object.entries(item.checks))expect(value,`${key}: ${item.label} ${JSON.stringify(item.geometry)}`).toBe(true);
 await noOverflow(page);
}
const rows=[
 {id:'128',restaurant_name:'Северный бульвар',restaurant_key:'north',territory:'Территория · Северный бульвар',kind:'guest',completed_at:'2026-12-28T15:10:00Z',score:94},
 {id:'127',restaurant_name:'Речной квартал',restaurant_key:'west',territory:'Территория · Речной квартал',kind:'op',completed_at:'2026-12-28T13:25:00Z',score:88},
 {id:'126',restaurant_name:'Южная площадь',restaurant_key:'south',territory:'Территория · Южная площадь',kind:'op',completed_at:'2026-12-28T07:40:00Z',score:76},
 {id:'125',restaurant_name:'Речной квартал',restaurant_key:'west',territory:'Территория · Речной квартал',kind:'guest',completed_at:'2026-12-27T12:20:00Z',score:62}
];
const boundaryCases=[
 [100,'100%','green'],[90,'90%','green'],[89.999,'90%','green'],[89.99,'89,99%','yellow'],[80,'80%','yellow'],[79.999,'80%','yellow'],[79.99,'79,99%','orange'],[70,'70%','orange'],[69.999,'70%','orange'],[69.99,'69,99%','red'],[0,'0%','red'],['85.5','85,5%','yellow'],[null,'—','neutral'],['','—','neutral'],['bad','—','neutral'],[-1,'—','neutral'],[100.01,'—','neutral']
];
const structuredSection={number:1,score:94,passed:1,failed:2,items:[
 {number:1,kind:'yes_no_na',status:'passed',answer:'yes'},
 {number:2,kind:'yes_no_na',status:'failed',answer:'no'},
 {number:3,kind:'yes_no_na',status:'excluded',answer:'na'},
 {number:4,kind:'number',status:'failed',numeric_result:'above'},
 {number:5,kind:'temperature',status:'passed',numeric_result:'within'},
 {number:6,kind:'text',status:'evidence'},
 {number:7,kind:'photo',status:'evidence'}
]};

function simplePdf(){
 // Minimal real PDF with correct xref, no source content or personal data.
 const objects=['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R] /Count 1 >>','<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 841] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>','<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
 const stream='BT /F1 18 Tf 40 780 Td (WOKKER CONTROL - Synthetic archive) Tj ET';
 objects.push('<< /Length '+stream.length+' >>\nstream\n'+stream+'\nendstream');
 let pdf='%PDF-1.4\n',offset=[0];for(let i=0;i<objects.length;i++){offset.push(Buffer.byteLength(pdf));pdf+=(i+1)+' 0 obj\n'+objects[i]+'\nendobj\n'}
 const xref=Buffer.byteLength(pdf);pdf+='xref\n0 6\n0000000000 65535 f \n'+offset.slice(1).map(o=>String(o).padStart(10,'0')+' 00000 n \n').join('')+'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'+xref+'\n%%EOF\n';return Buffer.from(pdf);
}
async function capture(page,file){
 const out=process.env.CONTROL_ARCHIVE_EVIDENCE;if(out){fs.mkdirSync(out,{recursive:true});await page.screenshot({path:path.join(out,file+'.png'),animations:'disabled'})}
}
async function noOverflow(page){expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize().width)}
for(const width of [320,390])test('mobile archive through current portal, native file, filters on '+width,async({page,browserName})=>{
 await page.setViewportSize({width,height:width===320?720:844});
 await page.clock.setFixedTime(new Date('2026-12-28T15:00:00Z'));
 const calls=[];let launch=false,boundaryPreview=false,transitionPreview=false,failNext=false;
 await page.route('http://control.test/**',async route=>{
  const request=route.request(),p=new URL(request.url()).pathname;
  if(p==='/api/portal/launch'){
   expect(new URLSearchParams(request.postData()).get('destination')).toBe('/mobile/control');
   launch=true;return route.fulfill({contentType:'text/html',body:"<script>location.replace('/mobile/control')</script>"});
  }
  if(p==='/api/portal/mobile/workspace')return route.fulfill({json:{workdesk_role:'territory_manager',position:'Территориальный управляющий',connected_modules:{staff:'/employer',sales:'/sales',orders:'/orders',control:'/mobile/control',schedule:'/schedule',team_schedule:'/api/portal/employee/mobile/team-schedule'},control_mobile:'/mobile/control'}});
  if(p==='/api/portal/sales/home-preview')return route.fulfill({json:{date_from:'2026-12-28',date_to:'2026-12-28',has_data:true,turnover:120000,cutoff_hour:18,previous_turnover:112500,previous_date_from:'2026-12-21',previous_date_to:'2026-12-21'}});
  if(p==='/api/portal/employee/workdesk')return route.fulfill({json:{profile:true,can_see_team:true}});
  if(p==='/api/portal/employee/mobile/news')return route.fulfill({json:{items:[]}});
  if(p==='/api/portal/employee/mobile/team')return route.fulfill({json:{items:[]}});
  if(p==='/api/control/checks/archive/download'){
    const form=new URLSearchParams(request.postData());expect(form.get('id')).toBe('128');expect(form.get('kind')).toBe('control-mobile');expect(form.get('session_hint')).toBe(context);
    calls.push('download');
    return route.fulfill({headers:{'Content-Type':'application/pdf','Content-Disposition':'attachment; filename="WOKKER-Control-128.pdf"'},body:simplePdf()});
  }
  if(p.startsWith('/api/control/')){
    const action=p.slice(13);calls.push(action);expect(request.headers()['x-wokker-portal']).toBe('control-mobile');
    expect(request.headers()['x-wokker-control-context']).toBe(context);
    expect(request.headers().authorization).toBeUndefined();
    if(action==='me')return route.fulfill({json:{full_name:'Тестовый ТУ',position:'Территориальный управляющий',client_kind:'mobile',mystery_guest:false,can_assign:false,can_self_start:true,mobile_archive:true,mobile_archive_network:true}});
    if(action==='checks/archive/list'){
      const b=request.postDataJSON();
      if(transitionPreview){
        await new Promise(resolve=>setTimeout(resolve,b.kind==='guest'?950:200));
        if(failNext&&b.kind==='all'){failNext=false;return route.fulfill({status:503,json:{error:'Временная ошибка'}})}
      }
      const source=boundaryPreview?boundaryCases.map(([score],i)=>({...rows[0],id:String(300+i),restaurant_name:'Учебный ресторан '+(i+1),score,author:'Скрытый автор',territory:'Не показывать',completed_at:'2026-12-28T15:10:00Z'})):rows;
      const items=source.filter(r=>(b.kind==='all'||r.kind===b.kind)&&(!b.territory||r.territory===b.territory)&&(!b.restaurant||r.restaurant_key===b.restaurant)&&(!b.from||r.completed_at.slice(0,10)>=b.from)&&(!b.to||r.completed_at.slice(0,10)<=b.to));
      return route.fulfill({json:{items,restaurants:[...new Map(rows.map(r=>[r.restaurant_key,{key:r.restaurant_key,name:r.restaurant_name,territory:r.territory}])).values()],more:false}});
    }
    if(action==='checks/archive/detail'){
      expect(request.postDataJSON()).toEqual({id:'128'});
      return route.fulfill({json:{report:{...rows[0],items_available:true,source_pdf_available:false,sections:[structuredSection]}}});
    }
    if(action==='checks')return route.fulfill({json:{checks:[{id:201,restaurant_key:'north',restaurant_name:'Северный бульвар',definition:{title:'Контроль чистоты',sections:[{title:'Гостевая зона',questions:[{type:'yes_no_na',text:'Чистота гостевой зоны',weight:1}]}]},due_at:'2026-12-28T19:00:00Z',can_complete:true}]}});
    if(action==='checks/self-catalog')return route.fulfill({json:{restaurants:[{key:'north',name:'Северный бульвар'}],templates:[{id:2,version:1,title:'Новая учебная проверка',question_count:1}]}});
    return route.fulfill({status:403,json:{error:'forbidden'}});
  }
  if(p==='/mobile/control'){
    expect(launch).toBe(true);
    const raw=fs.readFileSync(path.join(FRONT,'control-mobile-v3.html'),'utf8').replace('<body>','<body data-portal-control-context="'+context+'" data-portal-control-audit-only="" data-portal-control-shared-reports="">')
      .replace('</header>','<a id="portalReturn" class="quiet" href="/mobile">На портал</a></header>')
      .replace(/<section id="login">[\s\S]*?<\/section>/,'<section id="login" hidden></section>').replace('<script defer src="/control-mobile-pwa.js"></script>','');
    return route.fulfill({contentType:'text/html; charset=utf-8',body:raw});
  }
  if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'fixture'}});
  const file=path.join(FRONT,p==='/mobile'?'portal-mobile.html':p.slice(1));
  if(!fs.existsSync(file))return route.fulfill({status:404});
  return route.fulfill({path:file});
 });
 await page.goto('http://control.test/mobile');
 const tile=page.getByRole('link',{name:'Wokker Control',exact:true});await expect(tile).toBeVisible();await noOverflow(page);await capture(page,width+'-portal');await tile.click();
 await expect(page.locator('.control-archive-entry')).toHaveCount(4);await expect(page.locator('#view h1')).toHaveCount(0);await noOverflow(page);
 await expect(page.locator('.control-archive-entry .control-archive-copy small')).toHaveCount(0);
 await expect(page.locator('.control-archive-entry .control-archive-score')).toHaveText(['94%','88%','76%','62%']);
 for(const [i,tier] of ['green','yellow','orange','red'].entries())await expect(page.locator('.control-archive-entry .control-archive-score').nth(i)).toHaveAttribute('data-tier',tier);
 await expect(page.locator('.control-archive-date')).toHaveCount(2);await capture(page,width+'-archive');
 // Slow and out-of-order fixture responses must never remove the shell.
 transitionPreview=true;
 await page.evaluate(()=>window.archiveTabIdentity=document.querySelector('.control-archive-tabs'));
 await page.getByRole('button',{name:'Гостевые',exact:true}).click();
 await expect(page.getByRole('button',{name:'Гостевые',exact:true})).toHaveAttribute('aria-pressed','true');
 await expect(page.locator('.control-archive-entry')).toHaveCount(4);
 await expect(page.locator('.control-archive-progress')).toContainText('показаны прежние результаты');
 await capture(page,width+'-transition-pending');
 await page.getByRole('button',{name:'Операционные',exact:true}).click();
 await expect(page.getByRole('button',{name:'Операционные',exact:true})).toHaveAttribute('aria-pressed','true');
 await expect(page.locator('.control-archive-entry')).toHaveCount(2);
 await expect(page.locator('.control-archive-kind.guest')).toHaveCount(0);
 await page.waitForTimeout(1000);
 await expect(page.locator('.control-archive-kind.guest')).toHaveCount(0);
 expect(await page.evaluate(()=>window.archiveTabIdentity===document.querySelector('.control-archive-tabs'))).toBe(true);
 failNext=true;await page.getByRole('button',{name:'Все',exact:true}).click();
 await expect(page.locator('.control-archive-progress')).toContainText('Не удалось обновить');
 await expect(page.locator('.control-archive-entry')).toHaveCount(2);
 await page.locator('.control-archive-progress').getByRole('button',{name:'Повторить'}).click();
 await expect(page.locator('.control-archive-entry')).toHaveCount(4);
 await expect(page.locator('.control-archive-list')).toHaveAttribute('aria-busy','false');
 expect(await page.evaluate(()=>window.archiveTabIdentity===document.querySelector('.control-archive-tabs'))).toBe(true);
 await capture(page,width+'-transition-complete');
 transitionPreview=false;
 await page.getByRole('button',{name:'Гостевые',exact:true}).click();
 await expect(page.locator('.control-archive-entry')).toHaveCount(2);
 await page.getByRole('button',{name:'Фильтры',exact:true}).click();
 const dlg=page.getByRole('dialog',{name:'Фильтры'});await dlg.getByLabel('Территория').selectOption({label:rows[0].territory});
 await dlg.getByLabel('Ресторан').selectOption('north');await dlg.getByLabel('С даты').fill('2026-12-28');await dlg.getByLabel('По дату').fill('2026-12-28');
 await noOverflow(page);await capture(page,width+'-filter');await dlg.getByRole('button',{name:'Показать',exact:true}).click();
 await expect(page.locator('.control-archive-entry')).toHaveCount(1);await capture(page,width+'-result');
 await page.getByRole('button',{name:'Открыть отчёт: Северный бульвар',exact:true}).click();
 await expect(page.getByText('Скрыто',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'Скачать аудит'})).toBeVisible();
 await expect(page.locator('.control-archive-download')).toHaveCount(1);
 await expect(page.locator('.control-archive-detail').first()).not.toContainText(rows[0].territory);
 await expect(page.getByText('Дата проверки',{exact:true})).toBeVisible();
 await expect(page.locator('.control-archive-item')).toHaveCount(7);
 await expect(page.getByText('Пункт 1.4',{exact:true})).toBeVisible();
 await expect(page.locator('.control-archive-item .muted')).toHaveCount(0);
 await expect(page.locator('.control-archive-item-status')).toHaveCount(7);
 await expect(page.locator('.control-archive-item-status[data-status=failed]')).toHaveCount(2);
 await noOverflow(page);await capture(page,width+'-detail-points');
 const originalUrl=page.url();const [download]=await Promise.all([page.waitForEvent('download'),page.getByRole('button',{name:'Скачать аудит'}).click()]);
 expect(download.suggestedFilename()).toBe('WOKKER-Control-128.pdf');
 expect(fs.readFileSync(await download.path())).toEqual(simplePdf());expect(page.url()).toBe(originalUrl);
 await expect.poll(()=>calls.filter(x=>x==='download').length).toBe(1);
 await page.getByRole('button',{name:'‹ Назад'}).click();await expect(page.locator('.control-archive-entry')).toHaveCount(1);
 await page.getByRole('button',{name:'Очистить',exact:true}).click();await expect(page.locator('.control-archive-entry')).toHaveCount(2);
 // Existing work mode remains independent and uses only the existing execution API.
 await page.getByRole('button',{name:'В работе',exact:true}).click();await expect(page.getByText('Новая учебная проверка',{exact:true})).toBeVisible();await noOverflow(page);await capture(page,width+'-work');
 await page.getByRole('button',{name:'Архив',exact:true}).click();await expect(page.locator('.control-archive-entry')).toHaveCount(2);
 expect(calls).not.toContain('checks/assign');expect(calls).not.toContain('checks/report');
 boundaryPreview=true;await page.getByRole('button',{name:'Все',exact:true}).click();
 const badges=page.locator('.control-archive-entry .control-archive-score');await expect(badges).toHaveCount(boundaryCases.length);
 for(const [i,[,label,tier]] of boundaryCases.entries()){await expect(badges.nth(i)).toHaveText(label);await expect(badges.nth(i)).toHaveAttribute('data-tier',tier)}
 await expect(page.locator('.control-archive-list')).not.toContainText('Не показывать');
 await expect(page.locator('.control-archive-list')).not.toContainText('Скрытый автор');
 await expect(page.locator('.control-archive-entry .control-archive-copy small')).toHaveCount(0);
 await expect(page.locator('.control-archive-date')).toHaveCount(1);
 const colors=await badges.evaluateAll(nodes=>Object.fromEntries(nodes.map(el=>[el.dataset.tier,[getComputedStyle(el).color,getComputedStyle(el).backgroundColor].join('|')])));expect(new Set(Object.values(colors)).size).toBe(5);await noOverflow(page);
});

for(const legacy of [false,true])test('archive original PDF is offered only for server-authorized concrete report, '+(legacy?'legacy mobile':'portal mobile'),async({page,browserName})=>{
 await page.setViewportSize(legacy?{width:320,height:720}:{width:390,height:844});const tok='b'.repeat(64),calls=[];
 if(legacy)await page.addInitScript(t=>{sessionStorage.setItem('wokker_control_mobile_token',t);if(navigator.serviceWorker)Object.defineProperty(navigator.serviceWorker,'register',{configurable:true,value:()=>Promise.reject(new Error('Synthetic fixture'))});},tok);
 await page.route('http://control.test/**',async route=>{
  const req=route.request(),p=new URL(req.url()).pathname;
  if(p==='/api/control/checks/operational/download'){
    const form=new URLSearchParams(req.postData());expect(form.get('id')).toBe('127');expect(form.get('kind')).toBe(legacy?'mobile':'control-mobile');expect(form.get('session_hint')).toBe(legacy?tok.slice(-16):context);
    expect([...form.keys()].sort()).toEqual(['id','kind','session_hint']);calls.push('original');
    return route.fulfill({headers:{'Content-Type':'application/pdf','Content-Disposition':'attachment; filename="WOKKER-Report-127.pdf"'},body:simplePdf()});
  }
  if(p.startsWith('/api/control/')){
    const action=p.slice(13);calls.push(action);
    if(legacy)expect(req.headers().authorization).toBe('Bearer '+tok);
    else{expect(req.headers()['x-wokker-portal']).toBe('control-mobile');expect(req.headers()['x-wokker-control-context']).toBe(context);}
    if(action==='me')return route.fulfill({json:{full_name:'Тестовый HR',position:'HR',client_kind:'mobile',mystery_guest:false,can_assign:false,can_self_start:false,mobile_archive:true,mobile_archive_network:true}});
    if(action==='checks/archive/list')return route.fulfill({json:{items:rows.slice(0,2),restaurants:[],more:false}});
    if(action==='checks/report'){
      expect(req.postDataJSON()).toEqual({id:127});
      return route.fulfill({json:{report:{id:127,restaurant_name:rows[1].restaurant_name,completed_at:rows[1].completed_at,privacy_pending:false,review_required:false,sections:[{title:'Чистота и порядок',items:structuredSection.items.map((item,i)=>({type:item.kind,status:item.status,text:i<2?longAuditTitles[i]:'Проверяемый пункт '+(i+1),comment:'Скрытый комментарий',photo_ids:i===0?['777']:[]}))}]}}});
    }
    if(action==='checks/report/photo'){
      expect(req.postDataJSON()).toEqual({id:127,photo_id:'777'});
      return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAALQAAAB4CAIAAADUhU+qAAAFNklEQVR4nO3df0iUdxzA8c+d16F/5EZa5q8ZZac5iU2bSawR1H6w/KO5FE8wZiuXyVpYsiycRLWtHbWFs99hbE23iogViwXB2I/KNYc0swikHPthsI2tBsLu1P3xxOHWfa57rru8u96v/zy+z4/z3vd9nhOf5yyXrt8QwBfrWO8AIhdxQEUcUBEHVMQBFXFARRxQEQdUxAEVcUBFHFARB1TEAZUtiGX6rl3/oP2wxzMUF2ddVbt8cHDQ9V7rDtcWi8UiIvWNb7y2smZtY7NjevaW5kZjEWf1io623ee/7Tpx6nMR6b1yNS/XISILn326Zc+Bjrbd3pUbI0WkrGqZI3uq8WBRYUHKpIl+lj195otTp88kJMTHx8evXF6dnDThHn4nuC2YOFp27W96vT4pacLZzgttH3Y0rK57JDPj63Odc+cUf/d9d2pKSlZmhm3cuOHhoZ7ey/l5M7wLFhcVFhcVioizesWW5vW317bngO89s9m8Y7yL+1y2+2LPl9+c27qpyW63d3Vf3LFz76amdUE8L/xPMIeVP2/e/MftFpHZswoWPrdARCoWLzpy7NORkZGjx09ULF5kDHOWlbYfPha6XVUdP/FZlbPMbreLSOFjMyenTBoaGroP2415wcRRVVHW2Ly5Zff+3itX83JzRCQjPS0rK7N1b9vE5OTMjHRj2Mz8PBH54dLlEO6uTz/+9PPUKVO8P9bVLI2Liwv3Rh8EwRxW5s+bO/uJgs4LXfsPHioumuUse0FEKl5cVFe/rnX726NHVpaXfvTJsbc2bvCzNo/Hs2Hjm6N/vPPxKmd5riNbW8Pw8HAQzwJ3ZTqOv27e+nVgINcxff68p2YVPL5q7XojjvS01ISEhPS01NGD8/NmWK3Wiz29/vbgv+cWzuoVPh/3Iy118rX+fkf2NBEZGRnZsXPf6roas88LdzJ9WLFY5J133//t9z9E5NatvycmJ/kfX1le2nEkvGcezz+z4NDHR91uj4h8dfa82+MO6+YeHKZnjsTx4+tqlm7d3mK32+Os1ldrl/kf/+iMHJvN5nGbfsFGH1ZyHNlLnOXayCfnzP5lYKB+XVNiYuLDDyW+8vISs9uCTxb++xwa/kIKFXFARRxQEQdUxAEVcUBFHFARB1TEARVxQEUcUBEHVMQBFXFARRxQEQdUxAEVcUBFHFARB1TEARVxQEUcUBEHVMQBlc3Vum+s9wERipkDKuKAijigIg6oiAMq4oCKOKAiDqiIAyrigIo4oArmDsYicqO/L7T7gXBLyZpmdhHTcZBFlDJeOFOJmIvDW0ZDwxpTC2LMuVzbRORGf1/gfVheatgc4FCjDLKIakYiAfYR6AkpZcQG4xUM8NyATytQBRQH00YsCXzyYOaAijigCvKPYA8g4zw/0oT1WE8cd2dkcbJ911jviA8llbUStkQ4rAQkMsuQMO9YiGeOyJx75R7eWy7Xtogtw3CyfVdJZW04Jo/QH1Yi8FdpzL0wi8MKVMQBFXFARRxQEQdUxAEVcUBFHFARB1TEARVxQEUcUBEHVMQBFXFARRxQEQdUxAEVcUBFHFARB1TEAVXoL02IsesAGhrWlFTWRuD1Fl5humhFQh5HrN6mIWL7COtbkWtl784oPjJnRC6kjgixOin6wQkpVMQBFXFAFVAcxm0rI/b2CjAl8FuRMnNAFWgcTB6xwdQdjE3c3lq493k0876xw3LvcwPfmhDVwvitCd61k0jUuR/ftxL0lhB1+LQCFXFARRxQEQdUxAEVcUBFHFARB1TEARVxQPUvAthsnwDY5GMAAAAASUVORK5CYII=','base64')});
    }
    if(action==='checks/archive/detail'){
      const id=req.postDataJSON().id,row=rows.find(x=>x.id===id);
      expect(row).toBeTruthy();return route.fulfill({json:{report:{...row,author:'Учебный автор',items_available:true,
        source_pdf_available:id==='127',sections:[structuredSection]}}});
    }
    return route.fulfill({status:403,json:{error:'forbidden'}});
  }
  if(p==='/mobile/control'||p==='/control/mobile'){
    let raw=fs.readFileSync(path.join(FRONT,'control-mobile-v3.html'),'utf8');
    if(!legacy)raw=raw.replace('<body>','<body data-portal-control-context="'+context+'" data-portal-control-audit-only="" data-portal-control-shared-reports="">')
      .replace('</header>','<a id="portalReturn" class="quiet" href="/mobile">На портал</a></header>')
      .replace(/<section id="login">[\s\S]*?<\/section>/,'<section id="login" hidden></section>').replace('<script defer src="/control-mobile-pwa.js"></script>','');
    return route.fulfill({contentType:'text/html; charset=utf-8',body:raw});
  }
  const file=path.join(FRONT,p.slice(1));if(!fs.existsSync(file))return route.fulfill({status:404});
  return route.fulfill({path:file});
 });
 await page.goto(legacy?'http://control.test/control/mobile':'http://control.test/mobile/control');
 await expect(page.locator('.control-archive-entry')).toHaveCount(2);
 await page.getByRole('button',{name:'Открыть отчёт: Северный бульвар',exact:true}).click();
 await expect(page.getByText('Учебный автор',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'Скачать аудит'})).toHaveCount(1);
 await expect(page.locator('.control-archive-detail').first()).not.toContainText(rows[0].territory);
 expect(calls).not.toContain('original');expect(calls).not.toContain('checks/report');expect(calls).not.toContain('checks/report/photo');
 await page.getByRole('button',{name:'‹ Назад'}).click();
 await page.getByRole('button',{name:'Открыть отчёт: Речной квартал',exact:true}).click();
 await expect(page.getByRole('button',{name:'Скачать аудит'})).toHaveCount(1);
 await expect(page.getByText(longAuditTitles[0],{exact:true})).toBeVisible();
 await expect(page.getByText(longAuditTitles[1],{exact:true})).toBeVisible();await assertItemLayout(page);
 await expect(page.getByText('Чистота и порядок',{exact:true})).toBeVisible();
 await expect(page.getByText('Скрытый комментарий',{exact:true})).toHaveCount(0);
 expect(calls).not.toContain('checks/report/photo');
 await page.getByRole('button',{name:'Показать фото',exact:true}).click();
 await expect(page.getByRole('img',{name:'Фото пункта проверки'})).toBeVisible();
 await expect.poll(()=>calls.filter(x=>x==='checks/report/photo').length).toBe(1);
 await assertItemLayout(page);await capture(page,legacy?'320-hr-legacy-original':'390-hr-portal-own-original');
 await page.locator('.control-archive-items').scrollIntoViewIfNeeded();await capture(page,legacy?'320-status-list':'390-status-list');
 await page.evaluate(()=>document.documentElement.style.fontSize='32px');await assertItemLayout(page);
 await capture(page,legacy?'320-status-zoom':'390-status-zoom');await page.evaluate(()=>document.documentElement.style.fontSize='');
 const originalUrl=page.url();const [file]=await Promise.all([page.waitForEvent('download'),page.getByRole('button',{name:'Скачать аудит'}).click()]);
 expect(file.suggestedFilename()).toBe('WOKKER-Report-127.pdf');
 expect(fs.readFileSync(await file.path())).toEqual(simplePdf());expect(page.url()).toBe(originalUrl);
 await expect.poll(()=>calls.filter(x=>x==='original').length).toBe(1);
 expect(calls).not.toContain('checks/assign');expect(calls).not.toContain('checks/draft');
});
