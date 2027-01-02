const {test:base,expect}=require('@playwright/test');
const http=require('node:http');
// WebKit's intercepted navigation responses do not reliably emit download events.
// Exercise the actual HTTP attachment transport on a loopback server instead.
// WebKit route interception also omits Blob request bodies; receive upload bytes here.
const test=base.extend({
 nativePDF:async({},use)=>{
  const calls=[];let uploadHandler;
  const name='WOKKER — Тестовый ресторан — Аудит кухни — 2090-01-01 — 7.pdf';
  const server=http.createServer((req,res)=>{
   if(['/api/control/checks/draft/receipt','/api/control/checks/photo'].includes(req.url)&&req.method==='POST'&&uploadHandler){
    const chunks=[];req.on('data',chunk=>chunks.push(chunk));req.on('end',async()=>{
     const bytes=Buffer.concat(chunks);
     try{
      const result=await uploadHandler(req.url.slice(13),{headers:()=>req.headers,postDataBuffer:()=>bytes,postDataJSON:()=>JSON.parse(bytes.toString('utf8'))});
      if(result?.__abort){res.destroy();return}
      const response=result?.__response;
      res.writeHead(response?.status||200,{'Content-Type':'application/json','Cache-Control':'no-store'});
      res.end(JSON.stringify(response?.json??result));
     }catch {res.writeHead(500,{'Content-Type':'application/json'});res.end(JSON.stringify({error:'Upload failed'}));}
    });return;
   }
   if(req.url!=='/api/control/checks/operational/download'||req.method!=='POST'){res.writeHead(404,{'Content-Type':'text/plain'});res.end('Not found');return}
   let body='';req.on('data',chunk=>body+=chunk);req.on('end',()=>{
    calls.push({path:req.url,method:req.method,body:Object.fromEntries(new URLSearchParams(body)),auth:req.headers.authorization});
    res.writeHead(200,{'Content-Type':'application/pdf','Content-Disposition':`attachment; filename="WOKKER-Report-7.pdf"; filename*=UTF-8''${encodeURIComponent(name)}`,'Cache-Control':'no-store'});
    res.end('%PDF-1.4\n%%EOF');
   });
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  try{await use({origin:'http://127.0.0.1:'+server.address().port,calls,name,setUploadHandler:handler=>{uploadHandler=handler}})}finally{server.closeAllConnections?.();await new Promise(resolve=>server.close(resolve))}
 }
});
const fs=require('node:fs');const path=require('node:path');
const root=path.resolve(__dirname,'../../frontend');
const captures=path.resolve(__dirname,'control-visual-review');
function auditUploadBody(key,request){
 const h=request.headers();
 if(key!=='checks/photo'||h['content-type']!=='application/octet-stream')return request.postDataJSON();
 return {id:Number(h['x-control-check-id']),question_key:h['x-control-question-key'],gallery_slot:Number(h['x-control-gallery-slot']),revision:Number(h['x-control-revision']),request_id:h['x-control-request-id'],photo:request.postDataBuffer()}
}
async function choosePhoto(page,trigger,file,source){
 await trigger.click();
 const menu=page.getByRole('dialog',{name:'Источник фотографии'});
 await expect(menu).toBeVisible();
 await expect(menu.getByRole('button',{name:/Сделать фото/})).toBeVisible();
 await expect(menu.getByRole('button',{name:/Выбрать из галереи/})).toBeVisible();
 const pending=page.waitForEvent('filechooser');
 await menu.locator('[data-source="'+source+'"]').click();
 const chooser=await pending;
 expect(await chooser.element().getAttribute('accept')).toBe(source==='camera'?'image/*':'image/jpeg,image/png');
 expect(await chooser.element().getAttribute('capture')).toBe(source==='camera'?'environment':null);
 await chooser.setFiles(file);
 await expect(menu).toHaveCount(0);
}
async function fitsViewport(page){
 const width=page.viewportSize().width;
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
}
async function capture(page,name){
 fs.mkdirSync(captures,{recursive:true});
 // Review the actual viewport, not a stitched full page with fixed navigation in its middle.
 const viewport=page.viewportSize();
 await fitsViewport(page);
 const original=await page.evaluate(()=>window.scrollY);
 await page.evaluate(()=>window.scrollTo(0,0));
 await page.screenshot({path:path.join(captures,name+'.png'),animations:'disabled'});
 const total=await page.evaluate(()=>document.documentElement.scrollHeight);
 if(total>viewport.height+5){
  await page.evaluate(()=>window.scrollTo(0,document.documentElement.scrollHeight));
  await page.screenshot({path:path.join(captures,name+'-scrolled.png'),animations:'disabled'});
 }
 await page.evaluate(y=>window.scrollTo(0,y),original);
}
async function mount(page,handler,origin='http://control-v3.test'){await page.route(origin+'/**',async route=>{
 const pathname=new URL(route.request().url()).pathname;
 if(origin!=='http://control-v3.test'&&['/api/control/checks/operational/download','/api/control/checks/draft/receipt','/api/control/checks/photo'].includes(pathname))return route.continue();
 if(pathname.startsWith('/api/control/')){const result=await handler(pathname.slice(13),route.request());if(result?.__abort)return route.abort('failed');return route.fulfill(result&&result.__response?result.__response:{json:result});}
 const name=pathname==='/control'?'control.html':pathname==='/control/mobile'?'control-mobile-v3.html':pathname==='/control/operational'?'control-operational.html':pathname.slice(1);
 const headers=name==='control-mobile-v3.html'?{'Content-Security-Policy':"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'"}:{};
 return route.fulfill({headers,body:fs.readFileSync(path.join(root,name)),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'application/javascript':'text/html'});
});}
test('Desktop dashboard uses API data and opens checks without execution controls',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 const restaurant={key:'a',name:'Тестовый ресторан'};
 const data={summary:{average_score:93,completed:8,tasks_created:2,critical_tasks:1,overdue_now:1},restaurants:[{restaurant_key:'a',name:restaurant.name,average_score:93,completed:8,tasks_created:2,critical_tasks:1,overdue_now:1}]};
 const calls=[];
 await mount(page,(key,req)=>{calls.push(key);if(key==='me')return{full_name:'Тест',template_editor:true,can_assign:true};if(key==='restaurants')return{restaurants:[restaurant]};if(key==='analytics')return data;if(key==='analytics/trends')return{current:{average_score:93},previous:{average_score:90},daily:[{date:'2026-11-29',average_score:93}]};if(key==='checks/registry')return{checks:[{id:1,revision:0,state:'active',restaurant_name:restaurant.name,due_at:'2026-11-30T12:00:00Z',completed_at:null,title:'Аудит',score:null}],more:false};if(key==='assignment-catalog')return{restaurants:[restaurant],templates:[]};if(key==='guests')return{guests:[]};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await expect(page.locator('#desktopOverview')).toBeVisible();
 await expect(page.getByRole('heading',{name:'Операционный обзор',exact:true})).toBeVisible();
 await expect(page.locator('.metric-icon svg')).toHaveCount(4);
 await expect(page.locator('#desktopMetrics')).toContainText('93%');
 await expect(page.locator('#desktopRanking')).toContainText(restaurant.name);
 await expect(page.locator('#desktopTrend svg')).toBeVisible();
 await expect(page.locator('#desktopAssign')).toBeVisible();
 await capture(page,'01-desktop-overview');
 await page.locator('#desktopAssign').click();
 await expect(page.locator('#checksPanel')).toBeVisible();
 await expect(page.locator('#desktopOverview')).toBeHidden();
 await expect(page.locator('.check-registry-table')).toContainText('В процессе');
 await expect(page.locator('#checkList').getByRole('button',{name:'Открыть',exact:true})).toHaveCount(0);
 await expect(page.locator('.restaurant-directory')).toBeHidden();
 await expect(page.locator('#assignment')).toHaveCount(0);
 expect(calls).not.toContain('assignment-catalog');
 expect(calls).toContain('checks/registry');
});
test('Phone redirects to restricted mobile workspace with four sections',async({page})=>{
 await page.setViewportSize({width:390,height:844});
 const calls=[];
 await mount(page,key=>{calls.push(key);if(key==='me')return{full_name:'Тест',can_assign:true};if(key==='checks')return{checks:[]};if(key==='assignment-catalog')return{restaurants:[{key:'a',name:'Тестовый ресторан'}],templates:[{id:1,title:'Аудит кухни',category:'audit',version:1,question_count:2}]};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','test'));
 await page.goto('http://control-v3.test/control');
 await expect(page).toHaveURL('http://control-v3.test/control/mobile');
 await expect(page.locator('#navigation button:visible')).toHaveCount(4);
 await expect(page.getByRole('heading',{name:'Обзор',exact:true})).toBeVisible();
 expect(calls).not.toContain('templates');
 expect(calls).not.toContain('analytics');
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
 await page.getByRole('button',{name:'Назначить проверку',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Назначить проверку',exact:true})).toBeVisible();
 await expect(page.getByText('Тестовый ресторан',{exact:true})).toBeAttached();
 await capture(page,'10-mobile-assignment');
});

test('Builder publishes only executable template and previews the selected question',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 let payload=null;
 await mount(page,(key,req)=>{if(key==='me')return{full_name:'Тест',template_editor:true,can_assign:true};if(key==='restaurants')return{restaurants:[]};if(key==='templates')return{templates:[]};if(key==='templates/save'){payload=req.postDataJSON();return{id:1,version:1}};if(key==='analytics')return{summary:{average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};if(key==='analytics/trends')return{current:{average_score:null},previous:{average_score:null},daily:[]};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await page.locator('#templates').click();
 await expect(page.locator('#builder')).toBeVisible();
 await page.locator('#templateTitle').fill('Аудит кухни');
 await expect(page.locator('#templateReceiptRequired')).toHaveValue('false');
 await page.locator('#templateReceiptRequired').selectOption('true');
 await page.locator('#addSection').click();
 await page.getByLabel('Название раздела',{exact:true}).fill('Санитария');
 await page.getByRole('button',{name:'＋ Добавить вопрос',exact:true}).click();
 await page.getByLabel('Текст вопроса',{exact:true}).fill('Чистые столы?');
 await page.getByLabel('Вес вопроса',{exact:true}).fill('5');
 await page.getByLabel('Критический пункт',{exact:true}).check();
 await expect(page.locator('#builderPreview')).toContainText('Чистые столы?');
 await expect(page.locator('#builderPreview')).toContainText('Критический');
 await capture(page,'02-desktop-builder');
 await expect(page.getByLabel('Тип ответа',{exact:true}).locator('option[value=temperature]')).toBeEnabled();
 await page.getByLabel('Тип ответа',{exact:true}).selectOption('temperature');
 await page.getByLabel('Минимальное допустимое значение',{exact:true}).fill('0');
 await page.getByLabel('Максимальное допустимое значение',{exact:true}).fill('5');
 await expect(page.locator('#builderPreview')).toContainText('0 … 5');
 await page.getByLabel('Тип ответа',{exact:true}).selectOption('yes_no_na');
 await page.locator('#saveTemplate').click();
 await expect(page.locator('#builderStatus')).toContainText('Опубликована версия 1');
 expect(payload.receipt_required).toBe(true);
 expect(payload.sections[0].questions[0]).toMatchObject({text:'Чистые столы?',weight:5,type:'yes_no_na',critical:true});
});

test('Desktop analytics shows correction cohorts and recurring tasks for chosen period',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 const restaurant={key:'a',name:'Тестовый ресторан'}, calls=[];
 const metrics={created:4,closed:2,review:1,open:1,overdue:1,critical:1,due_matured:3,on_time:1,timed_closed:2,closure_rate:50,on_time_rate:33.33,average_hours:12};
 await mount(page,(key,req)=>{calls.push([key,req.postDataJSON()]);if(key==='me')return{full_name:'Тест',template_editor:true,can_assign:true};if(key==='restaurants')return{restaurants:[restaurant]};if(key==='analytics')return{summary:{average_score:90,completed:3,tasks_created:4,critical_tasks:1,overdue_now:1},restaurants:[],territories:[]};if(key==='analytics/trends')return{current:{average_score:90,completed:3,readings:0,deviations:0},previous:{average_score:null,completed:0,readings:0,deviations:0},previous_start:'2026-10-25',previous_end:'2026-10-31',daily:[]};if(key==='analytics/rating')return{weights:{},restaurants:[]};if(key==='analytics/corrections')return{current:metrics,previous:{...metrics,closure_rate:null},previous_start:'2026-10-25',previous_end:'2026-10-31',repeat_limit:100,repeated:[{name:restaurant.name,description:'Маркировка',checks:2,critical:1,unclosed:1}]};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await page.locator('#analytics').click();
 await page.getByRole('tab',{name:'Устранение'}).click();
 await expect(page.getByRole('heading',{level:1,name:'Устранение нарушений',exact:true})).toBeVisible();
 await expect(page.locator('.analytics-corrections')).toContainText('50%');
 await expect(page.locator('.analytics-table')).toContainText('Маркировка');
 await capture(page,'03-desktop-analytics');
 await page.locator('#analyticsStart').fill('2026-11-01');
 await page.locator('#analyticsEnd').fill('2026-11-07');
 await page.locator('#analyticsRest').selectOption('a');
 await page.locator('#analyticsRefresh').click();
 await expect.poll(()=>calls.filter(x=>x[0]==='analytics/corrections').at(-1)?.[1]).toEqual({start:'2026-11-01',end:'2026-11-07',restaurant_key:'a'});
});

for(const mobileWidth of [320,390,430]){
test('Mobile audit saves, restores, reports and submits correction '+mobileWidth,async({page,nativePDF})=>{
 await page.setViewportSize({width:mobileWidth,height:844});
 await page.addInitScript(()=>{
  Object.defineProperty(navigator,'canShare',{configurable:true,value:data=>data.files?.length===1&&data.files[0] instanceof File});
  Object.defineProperty(navigator,'share',{configurable:true,value:async data=>{window.sharedPDF={keys:Object.keys(data),name:data.files[0].name,type:data.files[0].type,bytes:await data.files[0].text()}}});
 });
 const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0uUAAAAASUVORK5CYII=','base64');
 // Valid, noisy RGB PNG whose original bytes are larger than one transport chunk.
 const largeReceipt=(()=>{
  if(mobileWidth!==320)return png;
  const {createHash}=require('node:crypto'),{deflateSync}=require('node:zlib');
  const pixels=createHash('shake256',{outputLength:512*512*3}).update('receipt-test').digest();
  const scan=Buffer.alloc(512*(512*3+1));
  for(let y=0;y<512;y++)pixels.copy(scan,y*1537+1,y*1536,(y+1)*1536);
  function chunk(type,data){
   const content=Buffer.concat([Buffer.from(type),data]);
   let crc=0xffffffff;
   for(const byte of content){crc^=byte;for(let i=0;i<8;i++)crc=(crc>>>1)^((crc&1)?0xedb88320:0)}
   const head=Buffer.alloc(4),tail=Buffer.alloc(4);
   head.writeUInt32BE(data.length);tail.writeUInt32BE((crc^0xffffffff)>>>0);
   return Buffer.concat([head,content,tail]);
  }
  const ihdr=Buffer.alloc(13);ihdr.writeUInt32BE(512,0);ihdr.writeUInt32BE(512,4);ihdr[8]=8;ihdr[9]=2;
  return Buffer.concat([png.subarray(0,8),chunk('IHDR',ihdr),chunk('IDAT',deflateSync(scan)),chunk('IEND',Buffer.alloc(0))]);
 })();
 const definition={title:'Аудит кухни',receipt_required:true,sections:[{title:'Кухня',questions:[
  {text:'Маркировка',type:'yes_no_na',weight:5,required:true}
 ]},{title:'Температура',questions:[
  {text:'Температура холодильника',type:'temperature',weight:5,required:true,critical:true,photo_required:true,comment_required:true,lower:0,upper:5}
 ]}]};
 const check={id:7,definition,restaurant_name:'Тестовый ресторан',restaurant_key:'a',due_at:'2090-01-01T12:00:00Z',completed_at:null,can_complete:true,score:null};
 let draft=null,revision=0,photos=[],completed=false,taskStatus='new',stagedReceipt=null;const requests=[];
 let releaseHistory;const historyGate=new Promise(resolve=>{releaseHistory=resolve});
 const pdfName='WOKKER — Тестовый ресторан — Аудит кухни — 2090-01-01 — 7.pdf';
 const pdfHeaders={'Content-Type':'application/pdf','Content-Disposition':`attachment; filename="WOKKER-Report-7.pdf"; filename*=UTF-8''${encodeURIComponent(pdfName)}`};
 let pdfDownloads=0;page.on('download',()=>pdfDownloads++);
 const error=(status,error)=>({__response:{status,json:{error}}});
 let receiptAttempts=0,chunkKey=null,received=0;const chunkOffsets=[];let lostChunkAck=false;
 const handler=(key,req)=>{
  const headers=req.headers();
  const binary=key==='checks/draft/receipt'&&headers['content-type']==='application/octet-stream';
  const body=binary?{id:Number(headers['x-control-check-id']),expected_key:headers['x-control-expected-key']||null,receipt_key:headers['x-control-receipt-key'],receipt:req.postDataBuffer()}:auditUploadBody(key,req);requests.push([key,body]);
  if(key==='me')return{full_name:'Тест',can_assign:false,client_kind:'mobile'};
  if(key==='checks'){const result={checks:[{...check,completed_at:completed?'2090-01-01T11:00:00Z':null,score:completed?50:null}]};return completed?historyGate.then(()=>result):result}
  if(key==='checks/draft')return completed?error(409,'already_completed'):{draft,revision,photo_keys:photos,...(stagedReceipt?{receipt_key:stagedReceipt}:{})};
  if(key==='checks/draft/receipt'){
   if(mobileWidth===320&&binary&&headers['x-control-chunk-offset']!==undefined){
    const offset=Number(headers['x-control-chunk-offset']);chunkOffsets.push(offset);
    expect(body.expected_key).toBe(null);expect(body.id).toBe(check.id);
    expect(Number(headers['x-control-upload-length'])).toBe(largeReceipt.length);
    if(chunkKey===null)chunkKey=body.receipt_key;
    expect(body.receipt_key).toBe(chunkKey);
    expect(body.receipt).toEqual(largeReceipt.subarray(offset,Math.min(offset+512*1024,largeReceipt.length)));
    if(offset===received)received+=body.receipt.length;
    expect(headers['x-control-finalize-upload']).toBe(offset>0?'1':undefined);
    if(offset>0){
     stagedReceipt=chunkKey;
     if(!lostChunkAck){lostChunkAck=true;return error(503,'response_unavailable')}
     return{offset:received,receipt_key:stagedReceipt}
    }
    return{offset:received};
   }
   if(mobileWidth===320&&!binary&&body.upload_length){
    expect(body.upload_length).toBe(received);expect(body.receipt_key).toBe(chunkKey);expect(body.expected_key).toBe(null);
    stagedReceipt=chunkKey;return{receipt_key:stagedReceipt};
   }
   expect(body.expected_key).toBe(stagedReceipt);
   if(body.receipt_key){expect(binary).toBe(true);expect(body.id).toBe(check.id);expect(body.receipt).toEqual(png);expect(body.receipt_key).toMatch(/^[a-f0-9]{32}$/)}else expect(body.receipt).toBeUndefined();
   receiptAttempts++;
   if(mobileWidth===430&&receiptAttempts===1){stagedReceipt='f'.repeat(32);return error(409,'receipt_conflict')}
   stagedReceipt=body.receipt_key;
   if(mobileWidth===390&&receiptAttempts===1)return error(503,'response_unavailable');
   return{receipt_key:stagedReceipt}
  }
  if(key==='checks/draft/save'){if(body.revision!==revision)return error(409,'draft_conflict');draft=body.draft;return{revision:++revision}}
  if(key==='checks/photo'){expect(body.revision).toBe(revision);expect(body.question_key).toBe('1:0');expect(body.photo).toEqual(png);photos=['1:0'];return{id:12,revision:++revision}}
  if(key==='checks/complete'){expect(body.revision).toBe(revision);expect(body.answers).toEqual({'0:0':{value:'yes',comment:''},'1:0':{value:'7',comment:'Выше нормы'}});expect(photos).toEqual(['1:0']);expect(body.receipt).toBeUndefined();expect(body.receipt_key).toBe(stagedReceipt);expect(stagedReceipt).toBeTruthy();completed=true;return{score:50,violations:1}}
  if(key==='checks/report')return{report:{id:7,definition,restaurant_name:check.restaurant_name,version:1,due_at:check.due_at,completed_at:'2090-01-01T11:00:00Z',score:50,summary:{earned:5,possible:10,passed:1,failed:1,excluded:0,evidence:0,unanswered:0,unknown:0},sections:[{title:'Кухня',earned:5,possible:10,score:50,failed:1,items:[{...definition.sections[0].questions[0],value:'yes',status:'passed'},{...definition.sections[0].questions[1],value:'7',comment:'Выше нормы',status:'failed',photo_id:'12'}]}]}};
  if(key==='checks/report/photo'||key==='checks/draft/photo')return{__response:{contentType:'image/png',body:png}};
  if(key==='checks/operational/pdf'){expect(body).toEqual({id:7});expect(req.headers().authorization).toBe('Bearer test');return{__response:{headers:pdfHeaders,body:'%PDF-1.4\n%%EOF'}};}
  if(key==='tasks')return{user_id:2,tasks:[{id:21,assignee_id:2,status:taskStatus,description:'Температура холодильника',restaurant_key:'a',restaurant_name:'Тестовый ресторан',critical:true}]};
  if(key==='tasks/change'){if(body.action==='start')taskStatus='in_progress';else if(body.action==='submit'){expect(body.comment).toBe('Исправлено');expect(body.photo).toBeTruthy();taskStatus='review'}return{ok:true}}
  if(key==='tasks/evidence')return{before:null,after:[],history:[]};
  return error(403,'forbidden');
 };
 nativePDF.setUploadHandler(handler);
 await mount(page,handler,nativePDF.origin);
 await page.addInitScript(()=>{sessionStorage.setItem('wokker_control_mobile_token','test');if(navigator.serviceWorker)Object.defineProperty(navigator.serviceWorker,'register',{configurable:true,value:()=>Promise.reject(new Error('Service worker disabled in HTTP attachment fixture'))});});
 await page.goto(nativePDF.origin+'/control/mobile');
 await page.getByRole('button',{name:'Мои проверки',exact:true}).click();
 await expect(page.getByRole('button',{name:'Начать проверку'})).toBeVisible();
 await fitsViewport(page);
 if(mobileWidth===390)await capture(page,'04-mobile-checks');
 await page.getByRole('button',{name:'Начать проверку'}).click();
 await page.getByRole('button',{name:'Да',exact:true}).click();
 await page.getByRole('button',{name:'Следующая группа'}).click();
 await expect(page.getByRole('heading',{name:'Температура холодильника'})).toBeVisible();
 await expect(page.getByRole('heading',{name:'Маркировка',exact:true})).toHaveCount(0);
 await page.getByLabel('Температура, °C',{exact:true}).fill('7');
 await page.getByLabel('Комментарий (обязательно)',{exact:true}).fill('Выше нормы');
 await page.getByRole('button',{name:'Сохранить сейчас'}).click();
 await expect(page.locator('#draftStatus')).toHaveText('Черновик сохранён');
 await page.reload();
 await page.getByRole('button',{name:'Мои проверки',exact:true}).click();
 await page.getByRole('button',{name:'Начать проверку'}).click();
 await expect(page.getByLabel('Температура, °C',{exact:true})).toHaveValue('7');
 await expect(page.getByLabel('Комментарий (обязательно)',{exact:true})).toHaveValue('Выше нормы');
 await fitsViewport(page);
 if(mobileWidth===390)await capture(page,'05-mobile-audit');
 await page.getByRole('button',{name:'Завершить проверку'}).click();
 await expect(page.locator('#status')).toContainText('Заполните обязательные поля');
 expect(completed).toBe(false);
 const temperatureCard=page.locator('.audit-question-card').filter({has:page.getByRole('heading',{name:'Температура холодильника'})});
 await choosePhoto(page,temperatureCard.getByRole('button',{name:'Добавить фото',exact:true}),{name:'evidence.png',mimeType:'image/png',buffer:png},mobileWidth===390?'camera':'gallery');

 await expect(page.locator('#view')).toContainText('1 фото сохранено');
 await page.getByRole('button',{name:'Завершить проверку'}).click();
 await expect(page.locator('#status')).toContainText('Прикрепите чек');
 expect(completed).toBe(false);
 const receiptButton=page.getByRole('button',{name:'Прикрепить чек',exact:true});
 await receiptButton.click();
 await page.getByRole('dialog',{name:'Источник фотографии'}).getByRole('button',{name:'Отмена',exact:true}).click();
 await expect(page.getByRole('dialog',{name:'Источник фотографии'})).toHaveCount(0);
 await choosePhoto(page,receiptButton,{name:'receipt.png',mimeType:'image/png',buffer:largeReceipt},mobileWidth===390?'gallery':'camera');
 if(mobileWidth===430){
  await expect(page.locator('#view')).toContainText('Чек изменён в другой сессии');
  expect(requests.filter(x=>x[0]==='checks/draft/receipt')).toHaveLength(1);
  await choosePhoto(page,receiptButton,{name:'receipt.png',mimeType:'image/png',buffer:png},'gallery');
 }
 await expect(page.locator('#view')).toContainText('Чек сохранён');
 expect(requests.filter(x=>x[0]==='checks/draft/receipt')).toHaveLength(mobileWidth===320?3:mobileWidth===430?2:1);
 if(mobileWidth===320)expect(chunkOffsets).toEqual([0,512*1024,512*1024]);
 expect(completed).toBe(false);
 await page.getByRole('button',{name:'Завершить проверку'}).click();
 try{
  await expect(page.locator('#status')).toContainText('Проверка завершена. Отчёт сохранён.');
  await expect(page.getByRole('button',{name:'Открыть сохранённый отчёт'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Завершить проверку'})).toHaveCount(0);
 }finally{releaseHistory()}
 await page.locator('.audit-history-row').click();
 await expect(page.locator('.control-report')).toContainText('50%');
 await expect(page.locator('.control-report')).toContainText('Выше нормы');
 await expect(page.locator('.control-report')).toContainText('Нарушение');
 await expect(page.getByRole('link',{name:'Открыть Operational 3.0'})).toHaveCount(0);
 const download=page.waitForEvent('download');
 await page.getByRole('button',{name:'Скачать PDF',exact:true}).click();
 const nativeDownload=await download;
 expect(nativeDownload.suggestedFilename()).toBe(pdfName);
 expect(nativeDownload.url()).toBe(nativePDF.origin+'/api/control/checks/operational/download');
 expect(nativePDF.calls).toEqual([{path:'/api/control/checks/operational/download',method:'POST',body:{id:'7',kind:'mobile',session_hint:'test'},auth:undefined}]);
 expect(requests.filter(([key])=>key==='checks/operational/pdf')).toHaveLength(0);
 await page.getByRole('button',{name:'Поделиться PDF',exact:true}).click();
 await expect(page.getByRole('button',{name:'Отправить PDF',exact:true})).toBeVisible();
 expect(await page.evaluate(()=>window.sharedPDF)).toBeUndefined();
 await page.getByRole('button',{name:'Отправить PDF',exact:true}).click();
 await expect.poll(()=>page.evaluate(()=>window.sharedPDF)).toEqual({keys:['files'],name:pdfName,type:'application/pdf',bytes:'%PDF-1.4\n%%EOF'});
 expect(requests.filter(([key])=>key==='checks/operational/pdf')).toHaveLength(1);
 expect(nativePDF.calls).toEqual([{path:'/api/control/checks/operational/download',method:'POST',body:{id:'7',kind:'mobile',session_hint:'test'},auth:undefined}]);
 expect(pdfDownloads).toBe(1);
 await expect(page).toHaveURL(nativePDF.origin+'/control/mobile');
 await expect(page.getByRole('button',{name:'Поделиться ссылкой'})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'Печать базового отчёта'})).toHaveCount(0);
 await fitsViewport(page);
 if(mobileWidth===390)await capture(page,'06-mobile-report');
 await page.locator('#navigation button[data-page=corrections]').click();
 await page.getByRole('button',{name:'Взять в работу'}).click();
 await page.getByLabel('Что исправлено?',{exact:true}).fill('Исправлено');
 await choosePhoto(page,page.getByRole('button',{name:'Фото устранения',exact:true}),{name:'after.png',mimeType:'image/png',buffer:png},mobileWidth===390?'camera':'gallery');
 await page.getByRole('button',{name:'Отправить на проверку'}).click();
 await expect(page.locator('#view')).toContainText('Ожидает подтверждения на сайте');
 await expect(page.locator('#status')).toHaveAttribute('data-kind','success');
 await expect(page.locator('.correction-mobile-card')).toContainText('Тестовый ресторан');
 await fitsViewport(page);
 if(mobileWidth===390)await capture(page,'07-mobile-corrections');
 expect(requests.filter(x=>x[0]==='checks/complete')).toHaveLength(1);
 expect(requests.some(x=>x[0]==='templates/save'||x[0]==='analytics')).toBe(false);
 await fitsViewport(page);
});
}

test('Guest mobile navigation has only own checks and reports',async({page})=>{
 await page.setViewportSize({width:320,height:700});
 const calls=[];
 await mount(page,key=>{calls.push(key);if(key==='me')return{full_name:'Тайный гость',mystery_guest:true,can_assign:false,client_kind:'mobile'};if(key==='checks')return{checks:[]};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','guest-test'));
 await page.goto('http://control-v3.test/control/mobile');
 await expect(page.locator('#navigation button:visible')).toHaveCount(2);
 await expect(page.locator('#navigation button[data-page=overview]')).toBeHidden();
 await expect(page.locator('#navigation button[data-page=corrections]')).toBeHidden();
 await page.locator('#navigation button[data-page=reports]').click();
 await expect(page.getByRole('heading',{name:'Аудиты',exact:true})).toBeVisible();
 expect(calls.every(x=>['me','checks'].includes(x))).toBe(true);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

test('Desktop notifications and unified registry use scoped APIs without assignment',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 const restaurant={key:'a',name:'Тестовый ресторан'}, calls=[];let read=false;
 await mount(page,(key,req)=>{calls.push(key);if(key==='me')return{full_name:'Тест',position:'ТУ',can_assign:true,template_editor:true};if(key==='restaurants')return{restaurants:[restaurant]};if(key==='notifications')return{unread:read?0:1,notifications:[{id:'4',event_kind:'task_overdue',restaurant_name:restaurant.name,created_at:'2026-11-29T10:00:00Z',read_at:read?'2026-11-29T11:00:00Z':null}]};if(key==='notifications/read'){read=true;return{updated:1,unread:0}}if(key==='analytics')return{summary:{average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};if(key==='analytics/trends')return{current:{average_score:null},previous:{average_score:null},daily:[]};if(key==='checks/registry')return{checks:[],more:false};if(key==='assignment-catalog')return{restaurants:[restaurant],templates:[{id:1,title:'Аудит',category:'audit',version:1,question_count:2},{id:2,title:'Тайный гость',category:'mystery_guest',version:1,question_count:3}]};if(key==='guests')return{guests:[{id:'anon',name:'Тайный гость 1'}]};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await expect(page.locator('#desktopUnread')).toHaveText('1');
 await page.getByRole('button',{name:'Уведомления',exact:true}).click();
 await expect(page.locator('#desktopNotificationList')).toContainText('Просрочена задача');
 await page.locator('#desktopReadAll').click();
 await expect(page.locator('#desktopUnread')).toBeHidden();
 await page.keyboard.press('Escape');
 await expect(page.locator('#desktopNotifications')).toBeHidden();
 await page.locator('#desktopAssign').click();
 await expect(page.getByRole('button',{name:'В процессе',exact:true})).toBeVisible();
 await expect(page.locator('#assignment')).toHaveCount(0);
 expect(calls).not.toContain('guests');
 expect(calls).not.toContain('assignment-catalog');
 await capture(page,'08-desktop-registry');
});

test('Desktop settings displays server capabilities without editing accounts',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 const calls=[];
 await mount(page,(key)=>{calls.push(key);if(key==='me')return{full_name:'Тест',position:'УС',template_editor:false,can_assign:false};if(key==='restaurants')return{restaurants:[{key:'a',name:'Ресторан А'}]};if(key==='notifications')return{notifications:[],unread:0};if(key==='analytics')return{summary:{average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};if(key==='analytics/trends')return{current:{average_score:null},previous:{average_score:null},daily:[]};if(key==='settings')return{position:'УС',scope:'restaurant',capabilities:{network_view:false,template_edit:false,assign_checks:false,review_corrections:false},rating_weights:{audits:35,checklists:20,haccp:20,tasks:15,learning:5,mystery_guest:5},timezone:'Europe/Moscow'};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await page.getByRole('button',{name:'Настройки',exact:true}).click();
 await expect(page.locator('#controlSettingsPanel')).toBeVisible();
 await expect(page.locator('#controlSettingsContent')).toContainText('Свой ресторан');
 await expect(page.locator('#controlSettingsContent')).toContainText('35%');
 await expect(page.locator('#controlSettingsContent input,#controlSettingsContent select')).toHaveCount(0);
 await expect(page.locator('#desktopOverview')).toBeHidden();
 await capture(page,'09-desktop-settings');
 await page.locator('#home').click();
 await expect(page.locator('#controlSettingsPanel')).toBeHidden();
 expect(calls).toContain('settings');
});

for(const scenario of ['offline','lost-ack','conflict']){
test('Mobile draft reconnect: '+scenario,async({page})=>{
 await page.setViewportSize({width:390,height:844});
 const check={id:88,restaurant_name:'Ресторан А',restaurant_key:'a',due_at:'2090-01-01T12:00:00Z',completed_at:null,can_complete:true,definition:{title:'Контроль',sections:[{title:'Кухня',questions:[{text:'Температура',type:'temperature',lower:0,upper:5,weight:1,required:true}]}]}};
 let draft=null,revision=0,writes=0,loseAck=scenario!=='offline';
 await mount(page,(key,req)=>{const body=req.postDataJSON();
 if(key==='me')return{full_name:'Тест',client_kind:'mobile',can_assign:false};
 if(key==='checks')return{checks:[check]};
 if(key==='checks/draft')return{draft,revision,photo_keys:[]};
 if(key==='checks/draft/save'){if(body.revision!==revision)return{__response:{status:409,json:{error:'draft_conflict'}}};writes++;draft=body.draft;revision++;
 if(loseAck){loseAck=false;if(scenario==='conflict')draft={...draft,answers:{'0:0':{value:'9',comment:''}}};return{__abort:true}}return{revision}}
 return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','test'));
 await page.goto('http://control-v3.test/control/mobile');
 await page.getByRole('button',{name:'Мои проверки',exact:true}).click();
 await page.getByRole('button',{name:'Начать проверку'}).click();
 const value=page.getByLabel('Температура, °C',{exact:true});await expect(value).toBeVisible();
 if(scenario==='offline'){await page.evaluate(()=>{Object.defineProperty(navigator,'onLine',{configurable:true,get:()=>false});window.dispatchEvent(new Event('offline'))});await expect(page.locator('#connectionNotice')).toBeVisible()}
 await value.fill('3');
 await page.getByRole('button',{name:'Сохранить сейчас'}).click();
 if(scenario==='offline'){await expect(page.locator('#draftStatus')).toHaveText('Нет сети. Изменения ожидают сохранения.');expect(writes).toBe(0)}
 else{await expect(page.locator('#draftStatus')).toContainText('Нет соединения');expect(writes).toBe(1)}
 if(scenario==='conflict'){
 await page.getByRole('button',{name:'Сохранить сейчас'}).click();
 await expect(page.locator('#draftStatus')).toContainText('Черновик изменён');
 expect(writes).toBe(1);expect(draft.answers['0:0'].value).toBe('9');await expect(value).toHaveValue('3');return;
 }
 if(scenario==='offline')await page.evaluate(()=>{Object.defineProperty(navigator,'onLine',{configurable:true,get:()=>true});window.dispatchEvent(new Event('online'))});
 else await page.getByRole('button',{name:'Сохранить сейчас'}).click();
 await expect(page.locator('#draftStatus')).toHaveText('Черновик сохранён');
 expect(writes).toBe(1);expect(revision).toBe(1);expect(draft.answers['0:0'].value).toBe('3');
 await page.reload();await page.getByRole('button',{name:'Мои проверки',exact:true}).click();await page.getByRole('button',{name:'Начать проверку'}).click();await expect(page.getByLabel('Температура, °C',{exact:true})).toHaveValue('3');
});
}

for(const desktopWidth of [768,1024,1440]){
test('Desktop management sections fit viewport '+desktopWidth,async({page})=>{
 await page.setViewportSize({width:desktopWidth,height:960});
 const restaurant={key:'a',name:'Тестовый ресторан'};
 await mount(page,key=>{
  if(key==='me')return{full_name:'Тест',position:'ТУ',template_editor:true,can_assign:true};
  if(key==='restaurants')return{restaurants:[restaurant]};
  if(key==='analytics')return{summary:{average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};
  if(key==='analytics/trends')return{current:{average_score:null},previous:{average_score:null},daily:[]};
  if(key==='notifications')return{notifications:[],unread:0};
  if(key==='templates')return{templates:[{id:1,title:'Аудит кухни',version:1}]};
  if(key==='schedules')return{schedules:[{id:1,title:'Аудит кухни',restaurant_key:'a',frequency:'weekly',next_due:'2090-01-01T12:00:00Z',active:true}]};
  if(key==='haccp/equipment')return{manager:true,equipment:[{id:1,name:'Холодильник',restaurant_key:'a',kind:'temperature',lower_limit:0,upper_limit:5,unit:'°C',last_value:7,last_deviation:true}]};
  if(key==='tasks')return{manager:true,user_id:'1',tasks:[{id:'4',restaurant_key:'a',restaurant_name:restaurant.name,description:'Проверить холодильник',critical:true,overdue:true,status:'review',assignee_id:'2',due_at:'2026-11-29T12:00:00Z'}]};
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await expect(page.locator('#desktopOverview')).toBeVisible();
 await fitsViewport(page);
 await expect(page.locator('aside')).toBeVisible();
 if(desktopWidth===768)await capture(page,'15-compact-desktop-overview');
 for(const [button,panel,content,name] of [
  ['schedule','schedulePanel','Аудит кухни','11-desktop-schedule'],
  ['haccp','haccpPanel','Холодильник','12-desktop-haccp'],
  ['tasks','tasksPanel','Тестовый ресторан','13-desktop-tasks'],
 ]){
  await page.locator('#'+button).click();
  await expect(page.locator('#'+panel)).toBeVisible();
  await expect(page.locator('#'+panel)).toContainText(content);
  if(button==='schedule'){await expect(page.locator('#scheduleCreate').getByRole('combobox',{name:'Ресторан',exact:true})).toBeVisible();await expect(page.locator('#scheduleCreate').getByRole('combobox',{name:'Периодичность',exact:true})).toBeVisible()}
  if(button==='haccp'){await expect(page.locator('#haccpCreate').getByRole('combobox',{name:'Тип точки контроля',exact:true})).toBeVisible()}
  await page.evaluate(()=>window.scrollTo(0,0));
  await fitsViewport(page);
  if(desktopWidth===1440)await capture(page,name);
 }
 await page.locator('#rests').click();
 await expect(page.locator('#title')).toHaveText('Рестораны');
 await expect(page.locator('.restaurant-directory')).toContainText(restaurant.name);
 await page.evaluate(()=>window.scrollTo(0,0));
 await fitsViewport(page);
 if(desktopWidth===1440)await capture(page,'14-desktop-restaurants');
});
}


test('Mobile assignment explains empty guest directory and refreshes after access is granted',async({page})=>{
 await page.setViewportSize({width:390,height:844});
 let guests=[], assigned=null;
 await mount(page,(key,req)=>{
  if(key==='me')return{full_name:'Тест',can_assign:true,client_kind:'mobile'};
  if(key==='checks')return{checks:[]};
  if(key==='assignment-catalog')return{restaurants:[{key:'a',name:'Тестовый ресторан'}],templates:[{id:1,title:'Гостевой аудит',category:'mystery_guest',version:1,question_count:3}]};
  if(key==='guests')return{guests};
  if(key==='checks/assign'){assigned=req.postDataJSON();return{id:2}};
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','test'));
 await page.goto('http://control-v3.test/control/mobile');
 await page.getByRole('button',{name:'Назначить проверку',exact:true}).click();
 await expect(page.getByText('Нет доступных тайных гостей.',{exact:false})).toBeVisible();
 const guest=page.locator('#view select').nth(2);
 await expect(guest).toBeDisabled();
 await page.locator('#view input[type=datetime-local]').fill('2090-01-01T12:00');
 await page.locator('#view').getByRole('button',{name:'Назначить',exact:true}).click();
 await expect(page.locator('#status')).toContainText('Нет доступных тайных гостей');
 expect(assigned).toBeNull();
 guests=[{id:'a'.repeat(64),name:'Тайный гость aaaaaaaaaa'}];
 await page.getByRole('button',{name:'Обновить список',exact:true}).click();
 await expect(guest).toBeEnabled();
 await guest.selectOption('a'.repeat(64));
 await expect(page.locator('#view input[type=datetime-local]')).toHaveValue('2090-01-01T12:00');
 await page.locator('#view').getByRole('button',{name:'Назначить',exact:true}).click();
 await expect.poll(()=>assigned?.guest_id).toBe('a'.repeat(64));
});


test('Desktop report integrates Operational download, share and authorized online reader',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 const restaurant={key:'a',name:'CI Restaurant'};
 const definition={title:'Гостевой визит',sections:[]};
 const at='2026-11-29T12:00:00Z';
 const check={id:42,restaurant_key:'a',restaurant_name:restaurant.name,due_at:at,completed_at:at,score:80,definition};
 const legacy={...check,version:1,summary:{earned:8,possible:10,passed:1,failed:0,excluded:0,evidence:0,unanswered:0,unknown:0},sections:[]};
 const operational={id:'42',title:definition.title,restaurant_name:restaurant.name,completed_at:at,generated_at:at,score:80,critical_count:0,photo_count:0,management_summary:'CI summary',history:[],network_comparison:null,violations:[],sections:[]};
 let mode='deny',release,started;const pending=new Promise(resolve=>{started=resolve});
 let downloads=0;page.on('download',()=>downloads++);
 await mount(page,async(key,req)=>{
  if(key==='me')return{full_name:'Тест',template_editor:true,can_assign:true,client_kind:'desktop'};
  if(key==='restaurants')return{restaurants:[restaurant]};
  if(key==='analytics')return{summary:{average_score:80,completed:1,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};
  if(key==='analytics/trends')return{current:{average_score:80},previous:{average_score:null},daily:[]};
  if(key==='notifications')return{notifications:[],unread:0};
  if(key==='checks/registry')return{checks:[{...check,title:definition.title,revision:0,state:'active'}],more:false};
  if(key==='assignment-catalog')return{restaurants:[restaurant],templates:[]};
  if(key==='checks/report')return{report:legacy};
  if(key==='checks/operational/pdf'){
   expect(req.postDataJSON()).toEqual({id:42});
   expect(req.headers().authorization).toBe('Bearer test');
   if(mode==='deny')return{__response:{status:403,json:{error:'forbidden'}}};
   if(mode==='late'){started();await new Promise(resolve=>{release=resolve})}
   return{__response:{contentType:'application/pdf',body:'%PDF-1.4\n%%EOF'}};
  }
  if(key==='checks/operational'){
   expect(req.postDataJSON()).toEqual({id:42});
   expect(req.headers().authorization).toBe('Bearer test');
   return{report:operational};
  }
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await expect(page.locator('#desktopOverview')).toBeVisible();
 await page.locator('#checks').click();
 await page.locator('#checkList').getByRole('button',{name:'Отчёт',exact:true}).click();
 await expect(page.getByRole('dialog',{name:'Отчёт о визите'})).toBeVisible();
 await expect(page.getByRole('link',{name:'Открыть Operational 3.0'})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'Печать базового отчёта'})).toHaveCount(0);
 await expect(page.locator('#checkForm')).toBeHidden();
 await page.getByRole('button',{name:'Скачать PDF',exact:true}).click();
 await expect(page.locator('.operational-actions [role=status]')).toContainText('Доступ запрещён');
 expect(downloads).toBe(0);
 mode='success';
 const downloaded=page.waitForEvent('download');
 await page.getByRole('button',{name:'Скачать PDF',exact:true}).click();
 expect((await downloaded).suggestedFilename()).toBe('WOKKER-Отчёт-42.pdf');
 await page.getByRole('button',{name:'Поделиться ссылкой'}).click();
 await expect(page.getByLabel('Защищённая ссылка')).toHaveValue('https://wokkeruser.ru/control/operational#id=42');
 await capture(page,'16-desktop-operational-actions');
 mode='late';
 await page.getByRole('button',{name:'Скачать PDF',exact:true}).click();
 await pending;
 await page.getByRole('dialog').getByRole('button',{name:'Закрыть',exact:true}).click();
 await expect(page.getByRole('dialog')).toHaveCount(0);
 await page.locator('#home').click();
 await expect(page.locator('#checksPanel')).toBeHidden();
 const finished=page.waitForResponse(response=>response.url().endsWith('/api/control/checks/operational/pdf'));
 release();await finished;
 await page.locator('#checks').click();
 await page.locator('#checkList').getByRole('button',{name:'Отчёт',exact:true}).click();
 await page.getByRole('dialog').getByRole('button',{name:'Закрыть',exact:true}).click();
 await page.goto('http://control-v3.test/control/operational#id=42');
 await expect(page).toHaveURL('http://control-v3.test/control/operational#id=42');
 await expect(page.getByText('CI summary')).toBeVisible();
 expect(downloads).toBe(1);
});


test('Mobile serializes evidence uploads across question cards',async({page,nativePDF})=>{
 await page.setViewportSize({width:390,height:844});
 const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0uUAAAAASUVORK5CYII=','base64');
 const definition={title:'Фотоаудит',sections:[{title:'Кухня',questions:[{text:'Фото первое',type:'yes_no_na',weight:1,photo_required:true},{text:'Фото второе',type:'yes_no_na',weight:1,photo_required:true}]}]};
 let revision=0,draft=null;const photos=[];let release,entered,rejectedBinary=false;
 const gate=new Promise(r=>release=r),pending=new Promise(r=>entered=r);
 const handler=async(key,req)=>{
 const body=auditUploadBody(key,req);
 if(key==='me')return{full_name:'Тест',can_assign:false};
 if(key==='checks')return{checks:[{id:7,definition,restaurant_name:'Ресторан',restaurant_key:'a',can_complete:true,completed_at:null}]};
 if(key==='tasks')return{tasks:[],user_id:2};
 if(key==='checks/draft')return{draft,revision,photo_keys:photos};
 if(key==='checks/draft/save'){expect(body.revision).toBe(revision);draft=body.draft;return{revision:++revision}}
 if(key==='checks/photo'){if(body.question_key==='0:1'&&!rejectedBinary){expect(req.headers()['content-type']).toBe('application/octet-stream');rejectedBinary=true;return{__response:{status:400,json:{error:'invalid_photo'}}}}if(body.question_key==='0:1'){expect(req.headers()['content-type']).toBe('application/json');expect(Buffer.from(body.photo,'base64')).toEqual(png)}expect(body.revision).toBe(revision);photos.push(body.question_key);if(photos.length===1){entered();await gate}return{revision:++revision,id:photos.length}}
 return{__response:{status:403,json:{error:'forbidden'}}};
 };
 nativePDF.setUploadHandler(handler);
 await mount(page,handler,nativePDF.origin);
 await page.addInitScript(()=>{sessionStorage.setItem('wokker_control_mobile_token','test');if(navigator.serviceWorker)Object.defineProperty(navigator.serviceWorker,'register',{configurable:true,value:()=>Promise.reject(new Error('Service worker disabled in HTTP attachment fixture'))});});
 await page.goto(nativePDF.origin+'/control/mobile');
 await page.getByRole('button',{name:'Мои проверки',exact:true}).click();
 await page.getByRole('button',{name:'Начать проверку'}).click();
 const first=page.locator('.audit-question-card').filter({has:page.getByRole('heading',{name:'Фото первое',exact:true})});
 const second=page.locator('.audit-question-card').filter({has:page.getByRole('heading',{name:'Фото второе',exact:true})});
 const selectPhoto=card=>card.locator('.photo-source-gallery').first().setInputFiles({name:'evidence.png',mimeType:'image/png',buffer:png});
 await selectPhoto(first);
 await pending;
 try{
 await expect(first.locator('.audit-photo-pending')).toContainText('Ожидает сохранения');
 await expect.poll(()=>first.locator('.audit-photo-pending img').evaluate(img=>img.complete&&img.naturalWidth>0)).toBe(true);
 await expect(first.locator('.audit-photo-saved')).toHaveCount(0);
 await expect(first.locator('.audit-photo-count')).toHaveText('');
 await selectPhoto(second);
 await expect(page.locator('#status')).toContainText('Дождитесь сохранения текущего фото');
 expect(photos).toEqual(['0:0']);
 }finally{release()}
 await expect(first).toContainText('1 фото сохранено');
 await selectPhoto(second);
 await expect(second).toContainText('1 фото сохранено');
 expect(photos).toEqual(['0:0','0:1']);
});


test('Mobile camera upload sends substantially fewer bytes than the legacy JSON payload',async({page,nativePDF})=>{
 await page.setViewportSize({width:390,height:844});
 const definition={title:'Фотоаудит',sections:[{title:'Кухня',questions:[{text:'Камера',type:'yes_no_na',weight:1,photo_required:true}]}]};
 let sent;
 const handler=(key,req)=>{
  if(key==='me')return{full_name:'Тест',can_assign:false};
  if(key==='checks')return{checks:[{id:7,definition,restaurant_name:'Ресторан',restaurant_key:'a',can_complete:true}]};
  if(key==='checks/draft')return{draft:null,revision:0,photo_keys:[]};
  if(key==='checks/photo'){
   expect(req.headers()['content-type']).toBe('application/octet-stream');
   const body=auditUploadBody(key,req);
   expect(body.question_key).toBe('0:0');expect(body.revision).toBe(0);
   sent=body.photo;return{id:12,revision:1}
  }
  return{__response:{status:404,json:{error:'not_found'}}};
 };
 nativePDF.setUploadHandler(handler);
 await mount(page,handler,nativePDF.origin);
 await page.addInitScript(()=>{sessionStorage.setItem('wokker_control_mobile_token','test');if(navigator.serviceWorker)Object.defineProperty(navigator.serviceWorker,'register',{configurable:true,value:()=>Promise.reject(new Error('Service worker disabled in HTTP attachment fixture'))});});
 await page.goto(nativePDF.origin+'/control/mobile');
 await page.getByRole('button',{name:'Мои проверки',exact:true}).click();
 await page.getByRole('button',{name:'Начать проверку'}).click();
 const example=await page.evaluate(async()=>{
  const canvas=document.createElement('canvas');canvas.width=2800;canvas.height=1800;
  const g=canvas.getContext('2d');const image=g.createImageData(canvas.width,canvas.height);let seed=17;
  for(let i=0;i<image.data.length;i+=4){seed=(Math.imul(seed,1664525)+1013904223)|0;image.data[i]=seed>>>24;image.data[i+1]=seed>>>16;image.data[i+2]=seed>>>8;image.data[i+3]=255}
  g.putImageData(image,0,0);
  const original=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',0.92));
  const decoded=await createImageBitmap(original);
  g.drawImage(decoded,0,0);decoded.close();
  const old=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',0.88));
  const oldImageSize=old.size<original.size*0.85?old.size:original.size;
  const data=await new Promise(resolve=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.readAsDataURL(original)});
  return {data,legacyBodyBytes:4*Math.ceil(oldImageSize/3),originalBytes:original.size}
 });
 expect(example.originalBytes).toBeLessThan(5*1024*1024);
 await choosePhoto(page,page.getByRole('button',{name:'Добавить фото',exact:true}),{name:'camera.jpg',mimeType:'image/jpeg',buffer:Buffer.from(example.data,'base64')},'camera');
 await expect(page.getByText('1 фото сохранено',{exact:true})).toBeVisible();
 expect(sent.length).toBeLessThan(example.legacyBodyBytes*0.67);
 const size=await page.evaluate(async base64=>{
  const blob=new Blob([Uint8Array.from(atob(base64),c=>c.charCodeAt(0))],{type:'image/jpeg'});
  const bitmap=await createImageBitmap(blob);const dimensions=[bitmap.width,bitmap.height];bitmap.close();return dimensions
 },sent.toString('base64'));
 expect(size).toEqual([1800,1157]);
 console.log('CONTROL JPEG benchmark bytes',JSON.stringify({original:example.originalBytes,legacyBase64:example.legacyBodyBytes,binary:sent.length}));
});


test('Mobile receipt optimizes a camera JPEG and can still send exactly the original bytes',async({page,nativePDF},testInfo)=>{
 await page.setViewportSize({width:390,height:844});
 const definition={title:'Проверка чека',receipt_required:true,sections:[{title:'Касса',questions:[{text:'Чек выдан',type:'yes_no_na',weight:1}]}]};
 let staged=null;const chunks=[];const transfers=[];
 const handler=(key,req)=>{
  if(key==='me')return{full_name:'Тест',can_assign:false};
  if(key==='checks')return{checks:[{id:7,definition,restaurant_name:'Ресторан',restaurant_key:'a',can_complete:true}]};
  if(key==='checks/draft')return{draft:null,revision:0,photo_keys:[],receipt_key:staged};
  if(key==='checks/draft/receipt'){
   const h=req.headers();
   expect(h['content-type']).toBe('application/octet-stream');
   expect(h.authorization).toBe('Bearer test');
   expect(h['x-control-expected-key']).toBe(staged||'');
   const bytes=req.postDataBuffer(),key=h['x-control-receipt-key'];
   if(h['x-control-chunk-offset']===undefined){transfers.push(bytes);staged=key;return{receipt_key:key}}
   expect(Number(h['x-control-chunk-offset'])).toBe(chunks.reduce((sum,c)=>sum+c.length,0));
   chunks.push(bytes);const offset=chunks.reduce((sum,c)=>sum+c.length,0);
   if(h['x-control-finalize-upload']==='1'){
    expect(offset).toBe(Number(h['x-control-upload-length']));
    transfers.push(Buffer.concat(chunks.splice(0)));staged=key;return{offset,receipt_key:key}
   }
   return{offset}
  }
  return{__response:{status:404,json:{error:'not_found'}}};
 };
 nativePDF.setUploadHandler(handler);
 await mount(page,handler,nativePDF.origin);
 await page.addInitScript(()=>{sessionStorage.setItem('wokker_control_mobile_token','test');if(navigator.serviceWorker)Object.defineProperty(navigator.serviceWorker,'register',{configurable:true,value:()=>Promise.reject(new Error('Service worker disabled in HTTP attachment fixture'))});});
 await page.goto(nativePDF.origin+'/control/mobile');
 await page.getByRole('button',{name:'Мои проверки',exact:true}).click();
 await page.getByRole('button',{name:'Начать проверку'}).click();
 const qrRows=["000000000000000000000000000000000", "000000000000000000000000000000000", "000000000000000000000000000000000", "000000000000000000000000000000000", "000011111110110011110011111110000", "000010000010001100010010000010000", "000010111010110011000010111010000", "000010111010010110010010111010000", "000010111010010000011010111010000", "000010000010100111100010000010000", "000011111110101010101011111110000", "000000000000011101000000000000000", "000010100011000101011001001010000", "000011101101100010000110100110000", "000010000010010011111011111110000", "000011100100111010100100101110000", "000011110011111001111011110010000", "000000110100010001100001010000000", "000011100110111100011111111100000", "000000001100101001001100110110000", "000011001011000111011111100100000", "000000000000111010001000101100000", "000011111110101011101010110010000", "000010000010001110111000101110000", "000010111010010001111111101100000", "000010111010001001100000100000000", "000010111010101100011001010110000", "000010000010000001010010101010000", "000011111110111111000101101110000", "000000000000000000000000000000000", "000000000000000000000000000000000", "000000000000000000000000000000000", "000000000000000000000000000000000"];
 const jpeg=Buffer.from(await page.evaluate(async rows=>{
  const c=document.createElement('canvas');c.width=2400;c.height=3200;
  const g=c.getContext('2d'),image=g.createImageData(c.width,c.height);let seed=19;
  for(let i=0;i<image.data.length;i+=4){seed=(Math.imul(seed,1664525)+1013904223)|0;const shade=136+(seed>>>25);image.data[i]=shade;image.data[i+1]=shade-18;image.data[i+2]=shade-40;image.data[i+3]=255}
  g.putImageData(image,0,0);
  g.fillStyle='#fffcf6';g.fillRect(800,200,1120,3150);
  g.fillStyle='#191919';g.font='23px monospace';
  for(let i=0;i<85;i++)g.fillText('WOKKER  TEST  12:45   1 500.00',920,360+i*29);
  for(let y=0;y<rows.length;y++)for(let x=0;x<rows[y].length;x++)if(rows[y][x]==='1')g.fillRect(1150+x*5,2980+y*5,5,5);
  const b=await new Promise(r=>c.toBlob(r,'image/jpeg',0.95));
  return await new Promise(resolve=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.readAsDataURL(b)})
 },qrRows),'base64');
 expect(jpeg.length).toBeGreaterThan(768*1024);
 expect(jpeg.length).toBeLessThan(5*1024*1024);
 const trigger=page.getByRole('button',{name:'Прикрепить чек',exact:true});
 const file={name:'receipt-camera.jpg',mimeType:'image/jpeg',buffer:jpeg};
 await choosePhoto(page,trigger,file,'camera');
 await expect(page.getByText('Чек сохранён · receipt-camera.jpg',{exact:true})).toBeVisible();
 expect(transfers).toHaveLength(1);
 expect(transfers[0].length).toBeLessThan(jpeg.length*.75);
 const quality=await page.evaluate(async ({base64,rows})=>{
  const blob=new Blob([Uint8Array.from(atob(base64),c=>c.charCodeAt(0))],{type:'image/jpeg'});
  const bitmap=await createImageBitmap(blob),canvas=document.createElement('canvas');
  canvas.width=bitmap.width;canvas.height=bitmap.height;
  const ctx=canvas.getContext('2d');ctx.drawImage(bitmap,0,0);bitmap.close();
  const scale=canvas.width/2400;
  const {data}=ctx.getImageData(0,0,canvas.width,canvas.height);
  let correct=0,total=0;
  for(let y=0;y<rows.length;y++)for(let x=0;x<rows[y].length;x++){
   const ix=Math.floor((1150+x*5+2.5)*scale),iy=Math.floor((2980+y*5+2.5)*scale);
   const v=data[(iy*canvas.width+ix)*4];
   if((v<125)===(rows[y][x]==='1'))correct++;
   total++;
  }
  return{width:canvas.width,height:canvas.height,correct,total}
 },{base64:transfers[0].toString('base64'),rows:qrRows});
 expect(quality).toEqual({width:1800,height:2400,correct:1089,total:1089});
 fs.writeFileSync(testInfo.outputPath('receipt-original.jpg'),jpeg);
 fs.writeFileSync(testInfo.outputPath('receipt-optimized.jpg'),transfers[0]);
 console.log('CONTROL receipt benchmark bytes',JSON.stringify({original:jpeg.length,binary:transfers[0].length}));
 await page.getByRole('checkbox',{name:'Без уменьшения фото'}).check();
 await choosePhoto(page,trigger,file,'gallery');
 await expect(page.getByText('Чек сохранён · receipt-camera.jpg',{exact:true})).toBeVisible();
 expect(transfers).toHaveLength(2);expect(transfers[1]).toEqual(jpeg);
});


test('Mobile gallery confirms uncertain upload, restores thirteen photos and replaces or deletes individual slots',async({page,nativePDF})=>{
 await page.setViewportSize({width:390,height:844});
 const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAGAAAABICAIAAACGBWc0AAABF0lEQVR4nO3csUnEYBiAYU8cxwUcwgmsT7DWQhzgsNBa8GoncAgXEARbF7E7gpx5vCK5Q96nCkkgPy8ff/WTxcfX51F+d7zvBRy6AkGBoEBQICgQFAgKBAWCAkGBoEBwsvXu4/PTzOs4ENeXVz/uNEFQICgQFAi2b9JDD8uLGdaxRzfrl5GnTRAUCAoE3oOG3taridaxcba821zfv75P8Ynb89O/v9wEQYGgQFAgKBAUCAoEBYICQYGgQFAgKBAUCAoEBYICQYGgQFAgKBAUCAoEBYICQYGgQFAg2O3wwvBkwQx2OmUwkSYICgQFAu9B42cc/70mCAoEBYJFv6YY1wRBgaBAUCAoEBQICgQFggJBgaBAUCD4BjrUFX6JSjaZAAAAAElFTkSuQmCC','base64');
 const definition={title:'Галерея аудита',sections:[{title:'Кухня',questions:[{text:'Фото нарушения',type:'yes_no_na',weight:1,photo_required:true,required:true}]}]};
 let revision=0,draft=null,nextId=1,loseResponse=true,last=null,failPreview=false;const photos=[],attempts=[],previewRequests=[],originalRequests=[];
 const handler=(key,req)=>{
  const body=auditUploadBody(key,req);
  if(key==='me')return{full_name:'Тест',can_assign:false};
  if(key==='checks')return{checks:[{id:7,definition,restaurant_name:'Ресторан',restaurant_key:'a',can_complete:true,completed_at:null}]};
  if(key==='tasks')return{tasks:[],user_id:2};
  if(key==='checks/draft')return{draft,revision,photo_keys:photos.length?['0:0']:[],photos:[...photos].sort((a,b)=>a.gallery_slot-b.gallery_slot)};
  if(key==='checks/draft/save'){expect(body.revision).toBe(revision);draft=body.draft;return{revision:++revision}}
  if(key==='checks/photo'){
   attempts.push(body);
   if(last&&body.request_id===last.request_id){expect(body).toEqual(last.body);return last.result}
   expect(body.revision).toBe(revision);expect(body.request_id).toMatch(/^[a-f0-9]{32}$/);
   const slot=body.gallery_slot;let item=photos.find(p=>p.gallery_slot===slot);
   if(!item){item={id:String(nextId++),question_key:body.question_key,gallery_slot:slot,can_delete:true};photos.push(item)}
   const result={id:item.id,revision:++revision};last={request_id:body.request_id,body,result};
   if(loseResponse){loseResponse=false;return{__abort:true}}return result;
  }
  if(key==='checks/draft/photo'){
   expect(photos.some(p=>p.id===body.photo_id)).toBeTruthy();
   expect(req.headers().authorization).toBe('Bearer test');
   expect(typeof body.thumbnail).toBe('boolean');
   (body.thumbnail?previewRequests:originalRequests).push(body.photo_id);
   if(body.thumbnail&&failPreview&&body.photo_id===photos[12].id){failPreview=false;return{__response:{contentType:'image/png',body:Buffer.from('not a decodable image')}}}
   return{__response:{contentType:'image/png',body:png}}}
  if(key==='checks/draft/photo/delete'){expect(body.revision).toBe(revision);const i=photos.findIndex(p=>p.id===body.photo_id);expect(i).toBeGreaterThanOrEqual(0);photos.splice(i,1);return{revision:++revision,question_key:'0:0',remaining:photos.length}}
  return{__response:{status:403,json:{error:'forbidden'}}};
 };
 nativePDF.setUploadHandler(handler);
 await mount(page,handler,nativePDF.origin);
 await page.addInitScript(()=>{sessionStorage.setItem('wokker_control_mobile_token','test');if(navigator.serviceWorker)Object.defineProperty(navigator.serviceWorker,'register',{configurable:true,value:()=>Promise.reject(new Error('Service worker disabled in HTTP attachment fixture'))});});
 await page.goto(nativePDF.origin+'/control/mobile');
 const start=async()=>{await page.getByRole('button',{name:'Мои проверки',exact:true}).click();await page.getByRole('button',{name:'Начать проверку'}).click()};
 await start();
 const evidence=page.locator('.audit-evidence');
 const file={name:'evidence.png',mimeType:'image/png',buffer:png};
 await expect(evidence.locator('.audit-photo-add')).toContainText('Добавить фото');
 await expect(evidence.locator('.audit-photo-add svg')).toHaveCount(1);
 await expect(evidence.locator('input[type=file]')).toHaveCount(4);
 await expect(evidence.locator('input[type=file][capture=environment]')).toHaveCount(2);
 const choose=()=>choosePhoto(page,evidence.getByRole('button',{name:'Добавить фото',exact:true}),file,'gallery');
 await choose();
 await expect(evidence.getByRole('button',{name:'Повторить загрузку'})).toBeVisible();
 expect(photos).toHaveLength(1);
 await page.getByRole('button',{name:'Завершить проверку'}).click();
 await expect(page.locator('#status')).toContainText('Дождитесь сохранения');
 await evidence.getByRole('button',{name:'Повторить загрузку'}).click();
 await expect(evidence.locator('.audit-photo-count')).toHaveText('1 фото сохранено');
 expect(attempts[1]).toEqual(attempts[0]);
 for(let i=2;i<=13;i++){await choose();await expect(evidence.locator('.audit-photo-count')).toHaveText(i+' фото сохранено')}
 // The just-added image stays visible even when it crosses a gallery page boundary.
 await expect(evidence.locator('.audit-photo-thumb')).toHaveCount(13);
 await expect(evidence.locator('button.audit-photo-add')).toBeEnabled();
 expect(photos.map(p=>p.gallery_slot)).toEqual(Array.from({length:13},(_,i)=>i));
 await expect.poll(()=>evidence.locator('.audit-photo-thumb img').evaluateAll(imgs=>imgs.every(img=>img.complete&&img.naturalWidth===96))).toBe(true);
 expect(previewRequests).toEqual(photos.map(p=>p.id));
 expect(originalRequests).toHaveLength(0);
 await fitsViewport(page);
 failPreview=true;
 await page.reload();await start();

 await expect(evidence.locator('.audit-photo-thumb')).toHaveCount(12);
 await evidence.getByRole('button',{name:'Показать ещё фото'}).click();
 await expect(evidence.getByText('Не удалось показать фото')).toBeVisible();
 await expect(evidence.locator('.audit-photo-thumb')).toHaveCount(12);
 await evidence.getByRole('button',{name:'Обновить фото'}).click();
 await expect(evidence.locator('.audit-photo-thumb')).toHaveCount(13);
 const before=photos.map(p=>p.id);
 await evidence.locator('.audit-photo-thumb').nth(12).click();
 const dialog=page.locator('dialog[open]');
 await expect(dialog).toBeVisible();
 await expect.poll(()=>originalRequests.slice()).toEqual([photos[12].id]);
 await expect(dialog.getByRole('status')).toHaveText('');
 await dialog.getByRole('button',{name:'Заменить фото'}).click();
 const sourceMenu=page.getByRole('dialog',{name:'Источник фотографии'});
 await expect(sourceMenu).toBeVisible();
 const chooser=page.waitForEvent('filechooser');
 await sourceMenu.locator('[data-source=camera]').click();
 const replacement=await chooser;
 expect(await replacement.element().getAttribute('capture')).toBe('environment');
 expect(await replacement.element().getAttribute('aria-label')).toBe('Заменить фото — камера');
 await replacement.setFiles(file);
 await expect(page.locator('#status')).toContainText('Фото сохранено');
 expect(photos.map(p=>p.id)).toEqual(before);
 expect(attempts.at(-1).gallery_slot).toBe(12);
 await evidence.locator('.audit-photo-thumb').nth(12).click();
 await dialog.getByRole('button',{name:'Удалить фото'}).click();
 const confirmation=page.getByRole('dialog',{name:'Удалить фотографию?'});
 await expect(confirmation).toBeVisible();
 await confirmation.getByRole('button',{name:'Отмена'}).click();
 await expect(evidence.locator('.audit-photo-thumb')).toHaveCount(13);
 await evidence.getByRole('button',{name:'Удалить фото 13',exact:true}).click();
 await confirmation.getByRole('button',{name:'Удалить фото',exact:true}).click();
 await expect(evidence.locator('.audit-photo-count')).toHaveText('12 фото сохранено');
 await expect(evidence.locator('.audit-photo-thumb')).toHaveCount(12);
 await expect.poll(()=>evidence.locator('.audit-photo-thumb img').evaluateAll(imgs=>imgs.every(img=>img.complete&&img.naturalWidth===96))).toBe(true);
 await expect(evidence.locator('.audit-photo-saved')).toHaveCount(12);
 expect(photos.map(p=>p.id)).toEqual(before.filter((_,i)=>i!==12));
 await expect(evidence.locator('button.audit-photo-add')).toBeEnabled();
 await fitsViewport(page);
 if(process.env.CI)await capture(page,'mobile-51-gallery');
});


test('Desktop HR history is read-only, registry archives and restores; unprivileged user sees no actions',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 const definition={title:'Гостевой визит',sections:[{title:'Сервис',questions:[{type:'yes_no_na',text:'Приветствие',weight:1,required:true}]}]};
 let state='active',revision=1,answers={'0:0':{value:'yes',comment:'Исправлено'}},score=100,privileged=true;const calls=[],history=[{id:'1',revision:1,action:'edit',reason:'Ошибка аудитора',before_state:'active',after_state:'active',before_score:0,after_score:100,created_at:'2026-12-01T12:00:00Z',actor:'Тест HR'}];
 const item=()=>({id:42,revision,state,score,completed_at:'2026-12-01T10:00:00Z',restaurant_name:'Океания',title:definition.title});
 await mount(page,(key,req)=>{
  const body=req.postDataJSON();calls.push([key,body]);
  if(key==='me')return{full_name:'Тест HR',can_manage_reports:privileged,can_assign:false,client_kind:'desktop'};
  if(key==='restaurants')return{restaurants:[{key:'a',name:'Океания'}]};
  if(key==='checks/registry')return{checks:(body.mode==='all'&&state==='active'||body.mode==='trash'&&state==='trash')?[{...item(),due_at:'2026-12-01T12:00:00Z'}]:[],more:false};
  if(key==='analytics')return{summary:{average_score:score,completed:1,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};
  if(key==='analytics/trends')return{current:{average_score:score},previous:{average_score:null},daily:[]};
  if(key==='assignment-catalog')return{restaurants:[],templates:[]};
  if(key==='guests')return{guests:[]};
  if(key==='reports/manage/list')return{reports:body.state===state?[item()]:[],more:false};
  if(key==='reports/manage/get')return{...item(),definition,answers,photos:[],history};
  if(key==='reports/manage/version')return{before_answers:{'0:0':{value:'no',comment:'Ошибка'}},before_score:0,photos:[]};
  if(key==='reports/manage/change'){
   expect(privileged).toBe(true);expect(body.id).toBe(42);expect(body.revision).toBe(revision);expect(body.reason).toBeTruthy();
   const previousScore=score,previousState=state;
   expect(['trash','restore']).toContain(body.action);state=body.action==='trash'?'trash':'active';
   history.unshift({id:String(++revision),revision,action:body.action,reason:body.reason,before_state:previousState,after_state:state,before_score:previousScore,after_score:score,created_at:'2026-12-01T12:00:00Z',actor:'Тест HR'});
   return{id:42,revision,state,score};
  }
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await page.locator('#checks').click();
 await expect(page.getByRole('button',{name:'Редактировать',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'История',exact:true}).click();
 const panel=page.locator('.report-management');
 await expect(panel.getByRole('heading',{name:'Гостевой визит · Океания'})).toBeVisible();
 await expect(panel.getByLabel('Ответ: Приветствие',{exact:true})).toBeDisabled();
 await expect(panel.getByLabel('Комментарий: Приветствие',{exact:true})).toBeDisabled();
 for(const name of ['Сохранить изменения','Вернуть аудитору','Аннулировать','Добавить фото','Заменить','Удалить']){
  await expect(panel.getByRole('button',{name,exact:true})).toHaveCount(0);
 }
 await expect(panel).toContainText('Редакция 1 · Оценка 100%');
 await panel.getByRole('button',{name:'Версия до изменения'}).click();
 await expect(panel).toContainText('Исходная оценка: 0%');
 await expect(panel).toContainText('Приветствие — no · Ошибка');
 expect(calls.filter(([key])=>key==='reports/manage/change')).toHaveLength(0);
 await panel.getByRole('button',{name:'← К проверкам'}).click();
 const registry=page.locator('.check-registry');
 await expect(registry.getByRole('row').filter({hasText:'Гостевой визит'})).toContainText('100%');
 page.once('dialog',d=>d.accept());
 await registry.getByRole('button',{name:'Удалить',exact:true}).click();
 await expect(registry).toContainText('Нет проверок');
 await registry.getByRole('button',{name:'Корзина',exact:true}).click();
 await expect(registry.getByRole('row').filter({hasText:'Гостевой визит'})).toContainText('Удалена');
 page.once('dialog',d=>d.accept());
 await registry.getByRole('button',{name:'Восстановить',exact:true}).click();
 await expect(registry).toContainText('Корзина пуста.');
 await registry.getByRole('button',{name:'Все проверки',exact:true}).click();
 await expect(registry).toContainText('100%');
 expect(state).toBe('active');expect(revision).toBe(3);
 privileged=false;await page.reload();await page.locator('#checks').click();
 await expect(page.getByRole('button',{name:'Отчёт',exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'Редактировать',exact:true})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'Удалить',exact:true})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'Корзина',exact:true})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'История',exact:true})).toHaveCount(0);
});


test('Auditor chooses published checklist directly, resumes existing visit and never uses assignment wizard',async({page})=>{
 await page.setViewportSize({width:390,height:844});
 const definition={title:'Гостевой визит',category:'mystery_guest',sections:[{title:'Сервис',questions:[{type:'yes_no_na',text:'Вас поприветствовали?',weight:1,required:true}]}]};
 const template={id:71,version:2,title:definition.title,category:'mystery_guest',question_count:1};
 const check={id:92,definition,restaurant_key:'a',restaurant_name:'Океания',due_at:'2026-12-01T18:00:00Z',completed_at:null,score:null,can_complete:true,report_state:'active'};
 const requests=[];let created=false,allowed=true;
 await mount(page,(key,req)=>{
  const body=req.postDataJSON();requests.push([key,body]);
  if(key==='me')return{full_name:'Тайный гость',position:'Тайный гость',mystery_guest:true,can_assign:false,can_self_start:allowed,client_kind:'mobile'};
  if(key==='checks')return{checks:created?[check]:[]};
  if(key==='checks/self-catalog')return{restaurants:[{key:'a',name:'Океания'},{key:'b',name:'Авиапарк'}],templates:[template]};
  if(key==='checks/self-start'){expect(body).toEqual({restaurant_key:'a',template_id:71,version:2});const resumed=created;created=true;return{check,resumed}}
  if(key==='checks/draft')return{revision:0,draft:null,photo_keys:[],photos:[]};
  if(key==='checks/draft/save')return{revision:1};
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','test'));
 await page.goto('http://control-v3.test/control/mobile');
 const catalog=page.locator('.self-start-catalog');
 await expect(catalog.getByRole('heading',{name:'Доступные аудиты'})).toBeVisible();
 await expect(catalog.getByText('Доступно ресторанов: 2')).toBeVisible();
 await expect(catalog.getByLabel('Ресторан для аудита').locator('option')).toHaveCount(3);
 await expect(catalog.getByRole('button',{name:'Начать аудит: Гостевой визит'})).toBeVisible();
 await expect(page.getByRole('button',{name:'Создать аудит',exact:true})).toHaveCount(0);
 await catalog.getByRole('button',{name:'Начать аудит: Гостевой визит'}).click();
 await expect(page.locator('#status')).toContainText('Выберите ресторан');
 expect(requests.filter(([k])=>k==='checks/self-start')).toHaveLength(0);
 await catalog.getByLabel('Ресторан для аудита').selectOption('a');
 await capture(page,'35-mobile-self-start-catalog');
 await catalog.getByRole('button',{name:'Начать аудит: Гостевой визит'}).click();
 await expect(page.getByText('Вас поприветствовали?',{exact:true})).toBeVisible();
 expect(requests.filter(([k])=>k==='checks/self-start')).toHaveLength(1);
 expect(requests.some(([k])=>k==='checks/draft')).toBe(true);
 await page.getByRole('button',{name:'Сохранить и выйти',exact:true}).click();
 await expect(catalog.getByRole('button',{name:'Начать аудит: Гостевой визит'})).toBeVisible();
 await catalog.getByLabel('Ресторан для аудита').selectOption('a');
 await catalog.getByRole('button',{name:'Начать аудит: Гостевой визит'}).click();
 await expect(page.getByText('Вас поприветствовали?',{exact:true})).toBeVisible();
 expect(requests.filter(([k])=>k==='checks/self-start')).toHaveLength(2);
 expect(requests.some(([k])=>k==='checks/assign'||k==='assignment-catalog')).toBe(false);
 allowed=false;await page.reload();
 await expect(page.getByRole('heading',{name:'Мои проверки',exact:true})).toBeVisible();
 await expect(catalog).toHaveCount(0);
});


test('Desktop registry groups unfinished audits and deletes them directly without an assignment form',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 const due_at='2026-12-01T12:00:00Z',completed_at='2026-12-01T10:00:00Z';
 let rows=[{id:1,title:'Гостевой визит',restaurant_name:'Океания',revision:0,state:'active',score:92,due_at,completed_at},{id:2,title:'Аудит кухни',restaurant_name:'Авиапарк',revision:0,state:'active',score:null,due_at,completed_at:null},{id:3,title:'Операционный аудит',restaurant_name:'Океания',revision:0,state:'rework',score:null,due_at,completed_at:null}];
 const calls=[];
 await mount(page,(key,req)=>{const body=req.postDataJSON();calls.push([key,body]);
  if(key==='me')return{full_name:'Тест HR',can_manage_reports:true,can_assign:true,client_kind:'desktop'};
  if(key==='restaurants')return{restaurants:[]};
  if(key==='analytics')return{summary:{average_score:92,completed:1,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};
  if(key==='analytics/trends')return{current:{average_score:92},previous:{average_score:null},daily:[]};
  if(key==='notifications')return{notifications:[],unread:0};
  if(key==='checks/registry')return{checks:rows.filter(r=>(body.mode==='all'?['active','rework'].includes(r.state):body.mode==='pending'?!r.completed_at&&['active','rework'].includes(r.state):body.mode==='completed'?r.state==='active'&&r.completed_at:r.state===body.mode)&&(!body.search||r.restaurant_name.includes(body.search)||r.title.includes(body.search))),more:false};
  if(key==='reports/manage/change'){const row=rows.find(r=>r.id===body.id);expect(row.revision).toBe(body.revision);expect(body.reason).toBeTruthy();row.state=body.action==='trash'?'trash':'active';row.revision++;return{id:row.id,revision:row.revision,state:row.state,score:row.score}}
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await page.locator('#checks').click();
 const list=page.locator('.check-registry');
 await expect(list.getByRole('row')).toHaveCount(4);
 await expect(list.getByRole('button',{name:'Удалить',exact:true})).toHaveCount(3);
 await expect(page.locator('#assignment')).toHaveCount(0);
 await expect(page.getByRole('button',{name:'Назначить',exact:true})).toHaveCount(0);
 await capture(page,'36-desktop-check-registry');
 await list.getByRole('button',{name:'В процессе',exact:true}).click();
 await expect(list.getByRole('row')).toHaveCount(3);
 const pending=list.getByRole('row').filter({hasText:'Аудит кухни'});
 page.once('dialog',d=>d.dismiss());await pending.getByRole('button',{name:'Удалить',exact:true}).click();
 await expect(pending).toBeVisible();
 expect(calls.filter(([key])=>key==='reports/manage/change')).toHaveLength(0);
 page.once('dialog',d=>d.accept());await pending.getByRole('button',{name:'Удалить',exact:true}).click();
 await expect(pending).toHaveCount(0);
 await list.getByRole('button',{name:'Корзина',exact:true}).click();
 await expect(pending).toContainText('Удалена');
 page.once('dialog',d=>d.accept());await pending.getByRole('button',{name:'Восстановить',exact:true}).click();
 await expect(list).toContainText('Корзина пуста.');
 await list.getByRole('button',{name:'В процессе',exact:true}).click();
 await expect(pending).toBeVisible();
 await list.getByLabel('Поиск проверок').fill('Авиапарк');await list.getByRole('button',{name:'Найти',exact:true}).click();
 await expect(list.getByRole('row')).toHaveCount(2);
 expect(calls.some(([key])=>key==='assignment-catalog'||key==='checks/assign')).toBe(false);
});


for(const kind of ['desktop','mobile']){
 test('CONTROL '+kind+' restores session after storage loss and temporary profile failure',async({page})=>{
  const mobile=kind==='mobile',tokenKey=mobile?'wokker_control_mobile_token':'wokker_control_token';
  const base='http://control-v3.test/control'+(mobile?'/mobile':'');
  await page.setViewportSize(mobile?{width:390,height:844}:{width:1440,height:960});
  let loggedIn=false,profileUnavailable=false,logins=0,resumes=0;
  await mount(page,(key,req)=>{
   if(key==='session/resume'){
    expect(req.headers()['x-control-session']).toBe(kind);
    resumes++;
    return loggedIn?{token:'test-session',client_kind:kind}:{__response:{status:401,json:{error:'expired'}}};
   }
   if(key==='login'||key==='mobile/login'){
    expect(req.headers()['x-control-session']).toBe(kind);
    loggedIn=true;logins++;return{token:'test-session',client_kind:kind};
   }
   if(key==='me'){
    expect(req.headers().authorization).toBe('Bearer test-session');
    if(profileUnavailable)return{__response:{status:503,json:{error:'temporary'}}};
    return{full_name:'Тест сессии',client_kind:kind,mystery_guest:mobile,can_assign:false};
   }
   if(key==='logout'){loggedIn=false;return{ok:true}}
   if(key==='restaurants')return{restaurants:[]};
   if(key==='checks')return{checks:[]};
   if(key==='analytics')return{summary:{average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};
   if(key==='analytics/trends')return{current:{average_score:null},previous:{average_score:null},daily:[]};
   return{};
  });
  const workspace=page.locator(mobile?'#workspace':'#app');
  await page.goto(base);
  await expect(page.locator('#login')).toBeVisible();
  await page.locator(mobile?'#loginName':'#username').fill('tester');
  await page.locator(mobile?'#loginPassword':'#password').fill('test-password');
  await page.locator(mobile?'#loginForm button[type=submit]':'#form button[type=submit]').click();
  await expect(workspace).toBeVisible();
  await page.reload();
  await expect(workspace).toBeVisible();
  const before=resumes;
  await page.evaluate(key=>sessionStorage.removeItem(key),tokenKey);
  await page.reload();
  await expect(workspace).toBeVisible();
  expect(resumes).toBeGreaterThan(before);
  profileUnavailable=true;
  await page.reload();
  await expect(page.locator('#login')).toBeVisible();
  expect(await page.evaluate(key=>sessionStorage.getItem(key),tokenKey)).toBe('test-session');
  profileUnavailable=false;
  await page.reload();
  await expect(workspace).toBeVisible();
  expect(logins).toBe(1);
  await page.locator('#logout').click();
  await expect(page.locator('#login')).toBeVisible();
  await page.reload();
  await expect(page.locator('#login')).toBeVisible();
  await expect(workspace).toBeHidden();
  expect(logins).toBe(1);
 });
}


test('Private receipt registry shows audit and restaurant, previews and downloads only with access',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0uUAAAAASUVORK5CYII=','base64');
 let allowed=false,manage=false,deleted=false;const calls=[];const created_at='2026-12-01T10:01:00Z';
 await mount(page,(key,req)=>{
  calls.push(key);
  if(key==='me')return{full_name:'Тест',client_kind:'desktop',can_view_receipts:allowed,can_delete_receipts:manage};
  if(key==='restaurants')return{restaurants:[]};
  if(key==='analytics')return{summary:{average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};
  if(key==='analytics/trends')return{current:{average_score:null},previous:{average_score:null},daily:[]};
  if(key==='receipts'){expect(allowed).toBe(true);return{receipts:deleted?[]:[{id:'42',title:'Аудит сервиса',restaurant_name:'Ресторан А3',completed_at:'2026-12-01T10:00:00Z',created_at,auditor_name:'Тестовый аудитор'}],more:false}}
  if(key==='receipts/file'){expect(allowed).toBe(true);expect(req.postDataJSON()).toEqual({id:'42'});expect(req.headers().authorization).toBe('Bearer test');return{__response:{contentType:'image/png',body:png}}}
  if(key==='receipts/delete'){expect(manage).toBe(true);expect(req.postDataJSON()).toEqual({id:'42',created_at});deleted=true;return{ok:true}}
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await expect(page.locator('#app')).toBeVisible();
 await expect(page.locator('#receipts')).toBeHidden();
 expect(calls).not.toContain('receipts');
 allowed=true;await page.reload();
 await page.locator('#receipts').click();
 await expect(page.locator('#receiptsList')).toContainText('Аудит сервиса');
 await expect(page.locator('#receiptsList')).toContainText('Ресторан А3');
 await page.locator('#receiptsList tbody tr').click();
 const modal=page.getByRole('dialog',{name:'Кассовый чек №42'});
 await expect(modal).toContainText('Тестовый аудитор');
 await expect(modal).toContainText('13:00');
 await expect(modal.getByRole('button',{name:'Удалить чек'})).toHaveCount(0);
 await expect(page.getByAltText('Чек аудита №42')).toBeVisible();
 const download=page.waitForEvent('download');
 await page.getByRole('button',{name:'Скачать чек',exact:true}).click();
 expect((await download).suggestedFilename()).toBe('WOKKER-чек-42.png');
 await page.keyboard.press('Escape');
 await expect(modal).toHaveCount(0);
 await page.locator('#home').click();
 await expect(page.locator('#receiptPreview img')).toHaveCount(0);
 manage=true;await page.reload();await page.locator('#receipts').click();
 await page.getByRole('button',{name:'Открыть чек'}).click();
 page.once('dialog',d=>d.dismiss());await modal.getByRole('button',{name:'Удалить чек'}).click();
 expect(deleted).toBe(false);await expect(modal).toBeVisible();
 page.once('dialog',d=>d.accept());await modal.getByRole('button',{name:'Удалить чек'}).click();
 await expect(modal).toHaveCount(0);await expect(page.locator('#receiptsStatus')).toContainText('Чек удалён');
 await expect(page.locator('#receiptsList tbody tr')).toHaveCount(0);
 allowed=false;await page.reload();
 await expect(page.locator('#receipts')).toBeHidden();
});


test('Desktop sidebar keeps receipt navigation and brand aligned at both desktop widths',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 await mount(page,key=>{
  if(key==='me')return{full_name:'Тест',client_kind:'desktop',template_editor:true,can_assign:true,can_view_receipts:true};
  if(key==='restaurants')return{restaurants:[]};
  if(key==='analytics')return{summary:{average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};
  if(key==='analytics/trends')return{current:{average_score:null},previous:{average_score:null},daily:[]};
  if(key==='receipts')return{receipts:[],more:false};
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await expect(page.locator('#desktopOverview')).toBeVisible();
 await expect(page.locator('#receipts')).toBeVisible();
 async function geometry(){
  const data=await page.locator('#app aside').evaluate(aside=>{
   const buttons=[...aside.querySelectorAll('button:not([hidden])')].filter(b=>b.getClientRects().length).map(button=>{
    const rect=button.getBoundingClientRect(),icon=button.querySelector('svg'),style=getComputedStyle(button);
    const ir=icon?.getBoundingClientRect();
    return {id:button.id,width:rect.width,height:rect.height,x:rect.x,iconWidth:ir?.width,iconHeight:ir?.height,iconX:ir?.x,iconCenter:ir?ir.y+ir.height/2-rect.y-rect.height/2:null,font:style.fontSize,weight:style.fontWeight,background:style.backgroundColor};
   });
   const mark=aside.querySelector('.brand-mark'),brand=aside.querySelector('.desktop-brand'),mr=mark.getBoundingClientRect(),text=brand.querySelector('div').getBoundingClientRect();
   return{buttons,mark:{width:mr.width,height:mr.height,transform:getComputedStyle(mark).transform,centerOffset:mr.y+mr.height/2-text.y-text.height/2},scrollWidth:aside.scrollWidth,clientWidth:aside.clientWidth};
  });
  const first=data.buttons.find(b=>b.id==='home'),receipt=data.buttons.find(b=>b.id==='receipts');
  expect(receipt).toBeDefined();
  for(const item of data.buttons){
   expect(item.height).toBeCloseTo(44,0);
   expect(item.width).toBeCloseTo(first.width,0);
   expect(item.x).toBeCloseTo(first.x,0);
   expect(item.iconWidth).toBeCloseTo(19,0);
   expect(item.iconHeight).toBeCloseTo(19,0);
   expect(item.iconX).toBeCloseTo(first.iconX,0);
   expect(item.iconCenter).toBeCloseTo(0,0);
   expect(item.font).toBe(first.font);
   expect(item.weight).toBe(first.weight);
  }
  expect(data.mark.width).toBeCloseTo(41,0);
  expect(data.mark.height).toBeCloseTo(41,0);
  expect(data.mark.transform).toBe('none');
  expect(data.mark.centerOffset).toBeCloseTo(0,0);
  expect(data.scrollWidth).toBeLessThanOrEqual(data.clientWidth);
  return data;
 }
 let initial=await geometry();
 expect(initial.buttons.find(b=>b.id==='receipts').background).toBe('rgba(0, 0, 0, 0)');
 await page.locator('#receipts').click();
 await expect(page.locator('#receipts')).toHaveAttribute('aria-current','page');
 await expect(page.locator('#receiptsPanel')).toBeVisible();
 await geometry();
 await capture(page,'14-desktop-sidebar-receipts');
 await page.setViewportSize({width:900,height:700});
 await geometry();
 await expect(page.locator('#receipts')).toHaveAttribute('aria-current','page');
});


test('Authorized manager returns a visit to its original auditor from a separate report window',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 let state='active',revision=0,reason='',privileged=true;const calls=[];
 const at='2026-12-01T10:00:00Z',definition={title:'Гостевой визит',sections:[]};
 const check=()=>({id:42,title:definition.title,definition,restaurant_name:'Океания',restaurant_key:'a',due_at:at,completed_at:state==='active'?at:null,state,revision,score:state==='active'?90:null});
 await mount(page,(key,req)=>{
  if(key==='me')return{full_name:'Тест',can_manage_reports:privileged,client_kind:'desktop'};
  if(key==='restaurants')return{restaurants:[{key:'a',name:'Океания'}]};
  if(key==='analytics')return{summary:{average_score:90,completed:1,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};
  if(key==='analytics/trends')return{current:{average_score:90},previous:{average_score:null},daily:[]};
  if(key==='checks/registry')return{checks:[check()],more:false};
  if(key==='checks/report')return{report:{...check(),version:1,summary:{earned:9,possible:10,passed:1,failed:0,excluded:0,evidence:0,unanswered:0,unknown:0},sections:[]}};
  if(key==='reports/manage/change'){
   const body=req.postDataJSON();calls.push(body);
   expect(privileged).toBe(true);expect(body).toEqual({id:42,revision:0,action:'rework',reason:'Уточните приветствие'});
   state='rework';revision++;reason=body.reason;return{id:42,revision,state,score:null};
  }
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await page.locator('#checks').click();
 await page.locator('#checkList').getByRole('button',{name:'Отчёт',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'Отчёт о визите'});
 await expect(dialog).toBeVisible();
 await dialog.getByRole('button',{name:'Вернуть аудитору'}).click();
 await dialog.getByRole('button',{name:'Отправить на доработку'}).click();
 await expect(dialog).toContainText('Укажите, что нужно исправить.');
 expect(calls).toHaveLength(0);
 await dialog.getByLabel('Причина возврата').fill('Уточните приветствие');
 await dialog.getByRole('button',{name:'Отправить на доработку'}).click();
 await expect(dialog).toHaveCount(0);
 await expect(page.locator('#checkList')).toContainText('На доработке');
 expect(reason).toBe('Уточните приветствие');
 expect(calls).toHaveLength(1);
 state='active';privileged=false;await page.reload();
 await page.locator('#checks').click();
 await page.locator('#checkList').getByRole('button',{name:'Отчёт',exact:true}).click();
 await expect(dialog).toBeVisible();
 await expect(dialog.getByRole('button',{name:'Вернуть аудитору'})).toHaveCount(0);
 await dialog.getByRole('button',{name:'Закрыть',exact:true}).click();
 await expect(dialog).toHaveCount(0);
});


test('CONTROL email routing is visible only to authorized managers and requires explicit recipient confirmation',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 let privileged=true,saved=null;const requests=[];
 const settings={enabled:false,resubmit:true,revision:0,rules:[],smtp_configured:false,restaurants:[{key:'a',name:'Океания'}],managers:[{id:'12',name:'ТУ тест'}],history:[]};
 await mount(page,(key,req)=>{
  if(key==='me')return{full_name:'CI',client_kind:'desktop',can_manage_reports:privileged};
  if(key==='restaurants')return{restaurants:settings.restaurants};
  if(key==='analytics')return{summary:{average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};
  if(key==='analytics/trends')return{current:{average_score:null},previous:{average_score:null},daily:[]};
  if(key==='settings')return{position:'HR',scope:'network',capabilities:{},rating_weights:{},timezone:'Europe/Moscow'};
  if(key==='email/settings'){requests.push(key);return settings}
  if(key==='email/settings/save'){saved=req.postDataJSON();return{...settings,...saved,revision:1}}
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await page.locator('#controlSettings').click();
 const panel=page.locator('.settings-group').filter({has:page.getByRole('heading',{name:'Рассылка отчётов на почту',exact:true})});
 await expect(panel).toBeVisible();
 await expect(panel).toContainText('Почтовый сервис не настроен');
 await panel.getByRole('button',{name:'Добавить получателя'}).click();
 await panel.getByLabel('Электронная почта').fill('audit@example.com');
 await panel.getByLabel('Ресторан',{exact:true}).selectOption('a');
 await panel.getByLabel('Автоматическая отправка завершённых отчётов').check();
 await panel.getByRole('button',{name:'Сохранить настройки рассылки'}).click();
 await expect(panel).toContainText('Подтвердите полномочия');
 expect(saved).toBeNull();
 await panel.getByLabel('Подтверждаю, что получатели уполномочены',{exact:false}).check();
 await panel.getByRole('button',{name:'Сохранить настройки рассылки'}).click();
 await expect(panel).toContainText('Настройки сохранены.');
 expect(saved).toEqual({enabled:true,resubmit:true,revision:0,rules:[{email:'audit@example.com',scope:'restaurant',restaurant_key:'a',manager_id:'',category:'all'}],acknowledged:true});
 await fitsViewport(page);await capture(page,'control-email-settings');
 privileged=false;await page.reload();await page.locator('#controlSettings').click();
 await expect(page.getByRole('heading',{name:'Ваши права доступа'})).toBeVisible();
 await expect(panel).toHaveCount(0);
 expect(requests).toHaveLength(1);
});

test('Mobile CONTROL employee starts their own audit from the overview without assignment permissions', async({page})=>{
 await page.setViewportSize({width:390,height:844});
 const definition={title:'Аудит кухни',category:'audit',sections:[{title:'Кухня',questions:[{type:'yes_no_na',text:'Зона убрана?',weight:1,required:true}]}]};
 const check={id:93,definition,restaurant_key:'a',restaurant_name:'Океания',due_at:'2026-12-01T18:00:00Z',completed_at:null,score:null,can_complete:true,report_state:'active'};
 const requests=[];
 await mount(page,(key,req)=>{
  requests.push(key);
  if(key==='me')return{full_name:'Тестовый сотрудник',position:'Управляющий сменой',mystery_guest:false,can_assign:false,can_self_start:true,client_kind:'mobile'};
  if(key==='checks')return{checks:[]};
  if(key==='tasks')return{tasks:[],user_id:11};
  if(key==='checks/self-catalog')return{restaurants:[{key:'a',name:'Океания'}],templates:[{id:71,version:2,title:definition.title,category:'audit',question_count:1}]};
  if(key==='checks/self-start'){expect(req.postDataJSON()).toEqual({restaurant_key:'a',template_id:71,version:2});return{check,resumed:false}}
  if(key==='checks/draft')return{revision:0,draft:null,photo_keys:[],photos:[]};
  if(key==='checks/draft/save')return{revision:1};
  return{};
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','test'));
 await page.goto('http://control-v3.test/control/mobile');
 await expect(page.getByRole('heading',{name:'Обзор',exact:true})).toBeVisible();
 const start=page.getByRole('button',{name:'Начать аудит',exact:true});
 await expect(start).toBeInViewport();
 expect(requests).not.toContain('checks/self-catalog');
 await start.click();
 await expect(page.getByLabel('Ресторан для аудита')).toHaveValue('a');
 await expect(page.getByRole('button',{name:'Назначить',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'Начать аудит: Аудит кухни',exact:true}).click();
 await expect(page.getByText('Зона убрана?',{exact:true})).toBeVisible();
 expect(requests.filter(k=>k==='checks/self-start')).toHaveLength(1);
 expect(requests).not.toContain('checks/assign');
});

for (const mobile of [false, true]) {
  test(`guest sees only one Control tile on the ${mobile ? 'mobile' : 'desktop'} portal before opening checks`, async ({page}) => {
    const fs = require('node:fs/promises');
    const path = require('node:path');
    const entry = mobile ? '/mobile' : '/';
    const filename = mobile ? 'portal-mobile.html' : 'portal-pilot.html';
    const doc = await fs.readFile(path.join(__dirname, '../../frontend', filename), 'utf8');
    const guestHome = '/api/control/guest/home';
    const checks = '/api/control/guest/workspace';
    let signedIn = false;
    await page.setViewportSize(mobile ? {width: 390, height: 844} : {width: 1440, height: 960});
    await page.route(url => url.pathname === entry, route => route.fulfill({
      contentType: 'text/html; charset=utf-8',
      body: doc.replace('name="wokker-mobile-boot" content=""', 'name="wokker-mobile-boot" content="null"'),
    }));
    await page.route(url => /^\/api\/portal\/(mobile\/)?workspace$/.test(url.pathname),
      route => route.fulfill({status: 401, json: {error: 'unauthorized'}}));
    await page.route(url => /^\/api\/portal\/(mobile\/)?login$/.test(url.pathname), route => {
      signedIn = true;
      return route.fulfill({json: {ok: true, control_guest: true}});
    });
    await page.route(url => url.pathname === guestHome, route => signedIn
      ? route.fulfill({json: {workdesk_role: 'secret_guest'}})
      : route.fulfill({status: 401, json: {error: 'unauthorized'}}));
    await page.route(url => url.pathname === checks, route => route.fulfill({body: 'CONTROL · Проверки'}));
    await page.goto(entry);
    await page.locator('#username').fill('gst01');
    await page.locator('#password').fill('guest fixture test only');
    await page.locator('#login button[type="submit"], #submit').first().click();
    const tile = page.locator('#sections').getByRole('link', {name: 'Wokker Control', exact: true});
    await expect(tile).toBeVisible();
    await expect(page.locator('#sections').getByRole('link')).toHaveCount(1);
    expect(new URL(page.url()).pathname).toBe(entry);
    await page.reload();
    await expect(tile).toBeVisible();
    const guestRoot='/api/control/guest/';
    const guestDoc=(await fs.readFile(path.join(__dirname,'../../frontend','portal-staff-mobile.html'),'utf8'))
      .replace('<body>','<body data-portal-guest>').replaceAll('href="/mobile"','href="'+entry+'"')
      .replace('href="/mobile/directory"','href="'+guestRoot+'directory"')
      .replace('href="/mobile/profile"','href="'+guestRoot+'profile"');
    for(const view of ['directory','profile']){
      await page.route(url=>url.pathname===guestRoot+view,r=>r.fulfill({contentType:'text/html; charset=utf-8',body:guestDoc}));
    }
    await page.route(url=>url.pathname===guestRoot+'data/directory',r=>r.fulfill({json:{items:[
      {key:'test',name:'Тестовый ресторан',address:'Москва, Тестовая 1',phone:'+70000000000',hours:'10:00–22:00',org:'123456'}
    ]}}));
    await page.route(url=>url.pathname===guestRoot+'data/profile',r=>r.fulfill({json:{
      profile:{full_name:'Тестов Иван Иванович',position:'Тайный гость'}
    }}));
    const directory=page.locator('a[href="'+guestRoot+'directory"]').filter({hasText:'Рестораны'});
    await directory.click();
    await expect(page.getByRole('heading',{name:'Рестораны',exact:true})).toBeVisible();
    await page.getByRole('button',{name:/Тестовый ресторан/}).click();
    await expect(page.getByRole('dialog')).toContainText('Москва, Тестовая 1');
    await expect(page.getByRole('link',{name:'В Яндекс Картах'})).toHaveAttribute('href','https://yandex.ru/maps/org/123456');
    await page.getByRole('button',{name:'Закрыть',exact:true}).click();
    await page.getByRole('link',{name:'Профиль',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Тестов Иван Иванович',exact:true})).toBeVisible();
    await expect(page.getByText('Тайный гость',{exact:true})).toBeVisible();
    await expect(page.getByRole('button',{name:'Выйти',exact:true})).toBeVisible();
    await expect(page.getByText('Мои данные',{exact:true})).toHaveCount(0);
    await page.getByRole('link',{name:'Главная',exact:true}).click();
    await tile.click();
    await expect(page).toHaveURL(new RegExp(checks + '\u0024'));
  });
}


test('guest Control Profile returns to the portal without logging out and offers explicit exit', async ({page}) => {
  const origin='http://control-v3.test', workspace='/api/control/guest/workspace';
  let loggedIn=true, logoutCalls=0, resumes=0;
  await mount(page,(key,request)=>{
    if(key==='session/resume'){
      resumes++;
      return loggedIn ? {token:'guest-fixture-token',client_kind:'mobile'} :
        {__response:{status:401,json:{error:'unauthorized'}}};
    }
    if(key==='me')return{full_name:'Тайный гость',position:'Тайный гость',mystery_guest:true,can_assign:false,client_kind:'mobile'};
    if(key==='checks')return{checks:[]};
    if(key==='logout'){expect(request.method()).toBe('POST');logoutCalls++;loggedIn=false;return{ok:true}}
    return {};
  });
  const doc=fs.readFileSync(path.join(root,'control-mobile-v3.html'),'utf8').replace('<body>','<body data-control-guest-entry>');
  await page.route(origin+workspace,r=>loggedIn ?
    r.fulfill({contentType:'text/html; charset=utf-8',body:doc}) :
    r.fulfill({status:303,headers:{Location:origin+'/'}}));
  await page.route(origin+'/',r=>r.fulfill({contentType:'text/html; charset=utf-8',
    body:loggedIn ? '<a href="'+workspace+'">Wokker Control</a>' : '<h1>Вход в Wokker</h1>'}));
  const openProfile=()=>page.getByRole('button',{name:'Профиль',exact:true}).click();
  await page.goto(origin+workspace);
  await openProfile();
  const view=page.locator('#view');
  await expect(view.getByRole('button')).toHaveText(['Перейти на портал','Выйти']);
  await expect(page.locator('#logout')).toBeHidden();
  await view.getByRole('button',{name:'Перейти на портал',exact:true}).click();
  await expect(page).toHaveURL(origin+'/');
  await expect(page.getByRole('link',{name:'Wokker Control',exact:true})).toBeVisible();
  expect(logoutCalls).toBe(0);
  await page.getByRole('link',{name:'Wokker Control',exact:true}).click();
  await openProfile();
  expect(resumes).toBe(2);
  await view.getByRole('button',{name:'Выйти',exact:true}).click();
  await expect.poll(()=>logoutCalls).toBe(1);
  await expect(page).toHaveURL(origin+'/');
  // The actual revoked-cookie redirect is exercised by test_portal_guest_entry.py.
  // This synthetic origin verifies only the click, not browser caching of mock redirects.
});

test.describe('Synthetic photo deletion evidence',()=>{
for(const [role,width] of [['Аудитор',1280],['Тайный гость',390]]){
test('Draft photo direct removal and confirmation — '+role,async({browser,nativePDF},testInfo)=>{
 const context=await browser.newContext({viewport:{width,height:844},recordVideo:{dir:testInfo.outputPath('recording'),size:{width,height:844}}});
 const page=await context.newPage();
 try{
 const guest=role==='Тайный гость';
 const definition={title:'Учебный визит · '+role,category:guest?'mystery_guest':'audit',sections:[{title:'Проверка зала',questions:[{text:'Фотография состояния зала',type:'yes_no_na',weight:1,photo_required:true,required:true}]}]};
 let revision=0,draft=null,nextId=1,removed=0;
 const photos=[];
 const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAGAAAABICAIAAACGBWc0AAABF0lEQVR4nO3csUnEYBiAYU8cxwUcwgmsT7DWQhzgsNBa8GoncAgXEARbF7E7gpx5vCK5Q96nCkkgPy8ff/WTxcfX51F+d7zvBRy6AkGBoEBQICgQFAgKBAWCAkGBoEBwsvXu4/PTzOs4ENeXVz/uNEFQICgQFAi2b9JDD8uLGdaxRzfrl5GnTRAUCAoE3oOG3taridaxcba821zfv75P8Ynb89O/v9wEQYGgQFAgKBAUCAoEBYICQYGgQFAgKBAUCAoEBYICQYGgQFAgKBAUCAoEBYICQYGgQFAg2O3wwvBkwQx2OmUwkSYICgQFAu9B42cc/70mCAoEBYJFv6YY1wRBgaBAUCAoEBQICgQFggJBgaBAUCD4BjrUFX6JSjaZAAAAAElFTkSuQmCC','base64');
 const handler=(key,req)=>{
  const body=auditUploadBody(key,req);
  if(key==='me')return{full_name:role,position:role,mystery_guest:guest,can_assign:false,client_kind:'mobile'};
  if(key==='checks')return{checks:[{id:7,definition,restaurant_name:'Учебный ресторан',restaurant_key:'a',can_complete:true,completed_at:null,due_at:'2090-01-01T10:00:00Z'}]};
  if(key==='tasks')return{tasks:[],user_id:2};
  if(key==='checks/draft')return{draft,revision,photo_keys:photos.length?['0:0']:[],photos:photos.slice()};
  if(key==='checks/draft/save'){expect(body.revision).toBe(revision);draft=body.draft;return{revision:++revision}}
  if(key==='checks/photo'){expect(body.revision).toBe(revision);const item={id:String(nextId++),question_key:body.question_key,gallery_slot:body.gallery_slot,can_delete:true};photos.push(item);return{id:item.id,revision:++revision}}
  if(key==='checks/draft/photo'){
   expect(photos.some(p=>p.id===body.photo_id)).toBeTruthy();
   const bytes=body.photo_id==='2'&&guest?Buffer.from('bad thumbnail'):png;
   return{__response:{contentType:'image/png',body:bytes}}
  }
  if(key==='checks/draft/photo/delete'){expect(body.revision).toBe(revision);expect(body.photo_id).toBe('2');removed++;photos.splice(1,1);return{revision:++revision,question_key:'0:0',remaining:1}}
  return {};
 };
 nativePDF.setUploadHandler(handler);
 await mount(page,handler,nativePDF.origin);
 await page.addInitScript(()=>{sessionStorage.setItem('wokker_control_mobile_token','test');if(navigator.serviceWorker)Object.defineProperty(navigator.serviceWorker,'register',{configurable:true,value:()=>Promise.reject(new Error('Fixture'))});});
 await page.goto(nativePDF.origin+'/control/mobile');
 if(!guest)await page.getByRole('button',{name:'Мои проверки',exact:true}).click();
 await page.getByRole('button',{name:'Начать проверку'}).click();
 const evidence=page.locator('.audit-evidence');
 await page.getByRole('button',{name:'Да',exact:true}).click();
 const choose=()=>choosePhoto(page,evidence.getByRole('button',{name:'Добавить фото',exact:true}),{name:'учебное-фото.png',mimeType:'image/png',buffer:png},'gallery');
 await choose();await expect(evidence.locator('.audit-photo-count')).toHaveText('1 фото сохранено');
 await page.waitForTimeout(1000);
 await choose();await expect(evidence.locator('.audit-photo-count')).toHaveText('2 фото сохранено');
 await page.waitForTimeout(1400);
 if(guest){await expect(evidence.getByText('Не удалось показать фото')).toBeVisible();await expect(evidence.locator('.audit-photo-body .audit-photo-local')).toBeVisible()}else await expect(evidence.locator('.audit-photo-thumb')).toHaveCount(2);
 const trigger=evidence.getByRole('button',{name:'Удалить фото 2',exact:true});
 await expect(trigger).toBeVisible();
 await trigger.click();
 const confirmation=page.getByRole('dialog',{name:'Удалить фотографию?'});
 await expect(confirmation).toBeVisible();
 await page.waitForTimeout(1400);
 await confirmation.getByRole('button',{name:'Отмена',exact:true}).click();
 expect(removed).toBe(0);
 await trigger.click();
 await page.waitForTimeout(1800);
 await confirmation.getByRole('button',{name:'Удалить фото',exact:true}).click();
 await expect(evidence.locator('.audit-photo-count')).toHaveText('1 фото сохранено');
 await expect(evidence.locator('.audit-photo-thumb')).toHaveCount(1);
 expect(removed).toBe(1);
 await expect(page.getByRole('button',{name:'Да',exact:true})).toHaveAttribute('aria-pressed','true');
 await page.getByRole('button',{name:'Сохранить и выйти',exact:true}).click();
 await page.getByRole('button',{name:'Начать проверку'}).click();

 await expect(evidence.locator('.audit-photo-count')).toHaveText('1 фото сохранено');
 await expect(page.getByRole('button',{name:'Да',exact:true})).toHaveAttribute('aria-pressed','true');
 expect(photos.map(p=>p.id)).toEqual(['1']);
 await fitsViewport(page);
 await page.waitForTimeout(1600);
 }finally{
  const video=page.video();await context.close();if(video)await video.saveAs(testInfo.outputPath('video.webm'));
 }
});
}
});

test('Portal mobile approved photo row keeps real local image until authorized read, without duplicate upload or navigation',async({page,nativePDF},testInfo)=>{
 await page.setViewportSize({width:390,height:844});
 const context='1'.repeat(32), origin=nativePDF.origin;
 const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAGAAAABICAIAAACGBWc0AAABF0lEQVR4nO3csUnEYBiAYU8cxwUcwgmsT7DWQhzgsNBa8GoncAgXEARbF7E7gpx5vCK5Q96nCkkgPy8ff/WTxcfX51F+d7zvBRy6AkGBoEBQICgQFAgKBAWCAkGBoEBwsvXu4/PTzOs4ENeXVz/uNEFQICgQFAi2b9JDD8uLGdaxRzfrl5GnTRAUCAoE3oOG3taridaxcba821zfv75P8Ynb89O/v9wEQYGgQFAgKBAUCAoEBYICQYGgQFAgKBAUCAoEBYICQYGgQFAgKBAUCAoEBYICQYGgQFAg2O3wwvBkwQx2OmUwkSYICgQFAu9B42cc/70mCAoEBYJFv6YY1wRBgaBAUCAoEBQICgQFggJBgaBAUCD4BjrUFX6JSjaZAAAAAElFTkSuQmCC','base64');
 const definition={title:'Проверка зала',sections:[{title:'Чистота',questions:[{text:'Рабочие поверхности чистые и безопасны',type:'yes_no_na',weight:1,required:true}]}]};
 let revision=0,draft=null,uploaded=false,uploads=0,reads=0,allowUpload,enteredUpload,allowRead,enteredRead;
 const uploadGate=new Promise(r=>allowUpload=r),uploadEntered=new Promise(r=>enteredUpload=r),readGate=new Promise(r=>allowRead=r),readEntered=new Promise(r=>enteredRead=r);
 const handler=async(key,req)=>{
  expect(req.headers()['x-wokker-control-context']).toBe(context);
  expect(req.headers()['x-wokker-portal']).toBe('control-mobile');
  if(key==='me')return{full_name:'Тест',position:'Тайный гость',mystery_guest:true,can_assign:false};
  if(key==='checks')return{checks:[{id:7,definition,restaurant_name:'Учебный ресторан',restaurant_key:'a',can_complete:true}]};
  if(key==='checks/draft')return{draft,revision,photo_keys:uploaded?['0:0']:[],photos:uploaded?[{id:'1',question_key:'0:0',gallery_slot:0,can_delete:true}]:[]};
  const b=auditUploadBody(key,req);
  if(key==='checks/draft/save'){expect(b.revision).toBe(revision);draft=b.draft;return{revision:++revision}}
  if(key==='checks/photo'){uploads++;expect(b.photo).toEqual(png);enteredUpload();await uploadGate;uploaded=true;return{id:'1',revision:++revision}}
  if(key==='checks/draft/photo'){reads++;expect(b).toEqual({id:7,photo_id:'1',thumbnail:true});if(reads===1){enteredRead();await readGate;return{__response:{status:403,json:{error:'forbidden'}}}}return{__response:{contentType:'image/png',body:png}}}
  return{__response:{status:404,json:{error:'not_found'}}};
 };
 nativePDF.setUploadHandler(handler);
 await mount(page,handler,origin);
 await page.route(origin+'/mobile/control',route=>route.fulfill({contentType:'text/html',headers:{'Content-Security-Policy':"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'"},body:fs.readFileSync(path.join(root,'control-mobile-v3.html'),'utf8').replace('<body>','<body data-portal-control-context="'+context+'">').replace('<script defer src="/control-mobile-pwa.js"></script>','')}));
 await page.addInitScript(()=>{window.photoUrls={created:[],revoked:[]};const create=URL.createObjectURL,revoke=URL.revokeObjectURL;URL.createObjectURL=function(b){const u=create.call(URL,b);photoUrls.created.push(u);return u};URL.revokeObjectURL=function(u){photoUrls.revoked.push(u);return revoke.call(URL,u)}});
 await page.goto(origin+'/mobile/control');let navigations=0;page.on('framenavigated',frame=>{if(frame===page.mainFrame())navigations++});
 await page.getByRole('button',{name:'Начать проверку'}).click();
 const card=page.locator('.audit-question-card'),evidence=card.locator('.audit-evidence'),trigger=evidence.getByRole('button',{name:'Добавить фото',exact:true});
 await page.getByRole('button',{name:'Да',exact:true}).click();
 const comment=await card.locator('.audit-photo-comment summary').boundingBox(),button=await trigger.boundingBox();
 expect(Math.abs(comment.y-button.y)).toBeLessThan(8);
 await choosePhoto(page,trigger,{name:'too-large.png',mimeType:'image/png',buffer:Buffer.alloc(5*1024*1024+1)},'gallery');
 await expect(evidence.getByText('Выберите JPG или PNG до 5 МБ.',{exact:true})).toBeVisible();
 expect(uploads).toBe(0);
 await choosePhoto(page,trigger,{name:'fixture.png',mimeType:'image/png',buffer:png},'gallery');
 try{
  await uploadEntered;
  await expect(evidence.locator('.audit-photo-pending')).toContainText('Ожидает сохранения');
  await expect.poll(()=>evidence.locator('.audit-photo-pending img').evaluate(img=>img.complete&&img.naturalWidth===96)).toBe(true);
  await expect(evidence.locator('.audit-photo-count')).toHaveText('');
  await expect(evidence.locator('.audit-photo-saved')).toHaveCount(0);
  await fitsViewport(page);await page.screenshot({path:testInfo.outputPath('photo-pending-390.png')});
 }finally{allowUpload()}
 try{
  await readEntered;
  await expect(evidence.locator('.audit-photo-count')).toHaveText('1 фото сохранено');
  await expect(evidence.locator('.audit-photo-body .audit-photo-local')).toBeVisible();
  await expect(evidence.getByText('Проверяем сохранённое фото…')).toBeVisible();
  await expect(evidence.locator('.audit-photo-saved')).toHaveCount(0);
 }finally{allowRead()}
 await expect(evidence.getByText('Не удалось показать фото')).toBeVisible();
 await expect(evidence.locator('.audit-photo-body .audit-photo-local')).toBeVisible();
 await evidence.getByRole('button',{name:'Обновить фото'}).click();
 await expect(evidence.locator('.audit-photo-saved')).toHaveCount(1);
 await expect.poll(()=>evidence.locator('.audit-photo-thumb img').evaluate(img=>img.complete&&img.naturalWidth===96)).toBe(true);
 expect(uploads).toBe(1);expect(reads).toBe(2);expect(navigations).toBe(0);
 await fitsViewport(page);await page.screenshot({path:testInfo.outputPath('photo-saved-390.png')});
 await page.getByRole('button',{name:'Сохранить и выйти',exact:true}).click();
 await expect(page.getByRole('button',{name:'Начать проверку'})).toBeVisible();
 expect(await page.evaluate(()=>photoUrls.created.every(u=>photoUrls.revoked.includes(u)))).toBe(true);
 expect(navigations).toBe(0);
});
