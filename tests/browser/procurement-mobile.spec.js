const {test, expect, devices}=require('@playwright/test');
const fs=require('node:fs');
const path=require('node:path');
const frontend=path.resolve(__dirname,'../../frontend');
const today='2026-12-15',tomorrow='2026-12-16';
const points=[{key:'tsdm',name:'ЦДМ'},{key:'ocean',name:'Океания'},{key:'kuzi',name:'Кузьминки'}];
const vendors=[{id:1,name:'Лима'},{id:2,name:'Лидер'},{id:3,name:'Трисфуд'},{id:4,name:'Не назначен ресторану'}];
const mockHistory={date:today,supplier:1,supplier_name:'Лима',restaurant:'tsdm',restaurant_name:'ЦДМ',status:'sent',positions:1,batch:'active'};
const catalog=[{sku:'A-104',name:'Томаты',unit:'кг'},{sku:'A-203',name:'Салат айсберг',unit:'шт.'}];

async function app(page, {restaurants=points.slice(0,1),territory=[],holdChoices,holdSubmit,history=[mockHistory],matrix=null,beforeStage2=false,failReadAfterFinalize=false}={}){
 const html=fs.readFileSync(path.join(frontend,'procurement.html'),'utf8').replace('<head>','<head><meta name="wokker-portal" content="orders">')
   .replace('<section id="login" class="card entry">','<section id="login" class="card entry" hidden>');
 await page.route(url=>url.pathname==='/orders',r=>r.fulfill({contentType:'text/html; charset=utf-8',body:html}));
 for(const [suffix,filename,type] of [['css','procurement.css','text/css'],['js','procurement.js','application/javascript']]){
   await page.route(url=>url.pathname==='/orders.'+suffix,r=>r.fulfill(beforeStage2&&suffix==='css'?{
     body:fs.readFileSync(path.join(frontend,filename),'utf8').split('/* WOKKER UI stage 2 preview:')[0],contentType:type
   }:{path:path.join(frontend,filename),contentType:type}));
 }
 const calls=[],submitted=[];
 await page.route('**/api/**',async r=>{
   const pathname=new URL(r.request().url()).pathname;
   if(!pathname.startsWith('/api/portal/orders/'))return r.fulfill({status:404,json:{error:'Unexpected route'}});
   const action=pathname.split('/').pop(),body=r.request().postDataJSON();calls.push({action,body});
   let data;
   if(action==='setup')data={restaurants,territory,suppliers:vendors,supplier_access:[],configure:false,today};
   if(action==='history')data={orders:history,next_offset:null};
   if(action==='territory_queue')data={orders:matrix?[{...mockHistory,name:'Лима',expected_count:1,received:1,missing_count:0,review_ready:true}]:[],next_offset:null,metrics:{}};
   if(matrix&&action==='summary'){
     if(failReadAfterFinalize&&matrix.finalized){failReadAfterFinalize=false;return r.fulfill({status:503,json:{error:'Временно недоступно'}});}
     data=matrix;
   }
   if(matrix&&action==='finalize'){
     expect(body.revision).toBe(matrix.revision);
     matrix={...matrix,revision:matrix.revision+1,finalized:true};
     data={ok:true,revision:matrix.revision};
   }
   if(action==='supplier_choices'){
     expect(restaurants.some(r=>r.key===body.restaurant)).toBe(true);
     if(holdChoices)await holdChoices(body);
     const id=body.restaurant==='tsdm'?1:body.restaurant==='ocean'&&body.date===today?2:3;
     data={available:vendors.filter(v=>v.id===id),locked:[],ids:[id]};
   }
   if(action==='form'){
     expect(restaurants.some(r=>r.key===body.restaurant)).toBe(true);
     data={catalog,quantities:body.batch?{'A-104':'7'}:{},version:1,locked:!!body.batch,submitted:!!body.batch};
   }
   if(action==='submit'){
     submitted.push(body);
     if(holdSubmit&&await holdSubmit(r,body))return;
     const p=points.find(p=>p.key===body.restaurant),vendor=vendors.find(v=>v.id===body.supplier);
     history=[{date:body.date,supplier:vendor.id,supplier_name:vendor.name,restaurant:p.key,restaurant_name:p.name,
       status:'submitted',positions:Object.keys(body.quantities).length,batch:'saved'},...history];
     data={submitted:true};
   }
   if(data===undefined)return r.fulfill({status:404,json:{error:'Unexpected action'}});
   return r.fulfill({json:{data}});
 });
 await page.goto('/orders');
 return {calls,submitted};
}

const {defaultBrowserType, ...phone}=devices['iPhone 13'];
test.describe('iPhone portal Orders',()=>{
 test.use(phone);
 test('single restaurant skips the chooser; history details stay read-only',async ({page})=>{
   const {calls,submitted}=await app(page,{history:[mockHistory,{...mockHistory,date:'2025-12-15',supplier:3,supplier_name:'Трисфуд',status:'cancelled'}]});
   await expect(page.getByRole('listitem').filter({hasText:'Трисфуд'})).toContainText('15 декабря 2025');
   await expect(page.getByRole('listitem').filter({hasText:'Трисфуд'})).toContainText('Отменён ТУ');
   await expect(page.getByRole('heading',{name:'Мои заказы',exact:true})).toBeVisible();
   const row=page.getByRole('listitem').filter({hasText:'Лима'});
   await expect(row).toContainText('15 декабря · ЦДМ');
   await expect(row).toContainText('Отправлен');
   await row.getByRole('button',{name:/Открыть заказ/}).click();
   await expect(page.getByLabel('Томаты, кг')).toHaveValue('7');
   await expect(page.getByLabel('Томаты, кг')).toHaveAttribute('readonly','');
   await expect(page.getByRole('button',{name:'Передать заказ',exact:true})).toHaveCount(0);
   await page.getByRole('button',{name:'Назад',exact:true}).click();
   await page.getByRole('button',{name:'Создать заказ',exact:true}).click();
   const modal=page.getByRole('dialog',{name:'Новый заказ'});
   await expect(modal.getByText('ЦДМ',{exact:true})).toBeVisible();
   await expect(modal.getByRole('button',{name:'Изменить',exact:true})).toHaveCount(0);
   await expect(modal.getByRole('combobox',{name:'Поставщик'}).locator('option')).toHaveText(['Выбрать поставщика','Лима']);
   await modal.getByRole('combobox',{name:'Поставщик'}).selectOption('1');
   await modal.getByRole('button',{name:'Открыть бланк',exact:true}).click();
   await expect(page.getByRole('heading',{name:'Новый заказ',exact:true})).toBeVisible();
   await expect(page.getByLabel('Томаты, кг')).toHaveValue('');
   expect(calls.filter(x=>x.action==='form').at(-1).body).toEqual({restaurant:'tsdm',date:today,supplier:1});
   expect(submitted).toEqual([]);
 });

 test('assigned points only; racing suppliers and date changes cannot reuse a stale selection or quantities',async ({page})=>{
   let resolveOld;
   const oldChoices=new Promise(r=>{resolveOld=r});
   let first=true;
   const {calls,submitted}=await app(page,{restaurants:points,holdChoices:async b=>{
     if(b.restaurant==='tsdm'&&first){first=false;await oldChoices;}
   }});
   await page.getByRole('button',{name:'Создать заказ',exact:true}).click();
   const pick=page.getByRole('dialog',{name:'Выбрать ресторан'});
   await expect(pick.locator('.mobile-shift-restaurant-list button')).toHaveText(points.map(p=>p.name));
   await expect(pick.getByRole('combobox',{name:'Поставщик'})).toHaveCount(0);
   expect(calls.some(x=>x.action==='supplier_choices')).toBe(false);
   await pick.getByRole('button',{name:'ЦДМ',exact:true}).click();
   const form=page.getByRole('dialog',{name:'Новый заказ'});
   await expect(form.getByRole('combobox',{name:'Поставщик'})).toBeDisabled();
   await expect.poll(()=>calls.some(c=>c.action==='supplier_choices'&&c.body.restaurant==='tsdm')).toBe(true);
   await form.getByRole('button',{name:'Изменить',exact:true}).click();
   await pick.getByRole('button',{name:'Океания',exact:true}).click();
   const supplier=form.getByRole('combobox',{name:'Поставщик'});
   await expect(form.locator('.mobile-shift-place').getByText('Океания',{exact:true})).toBeVisible();
   await expect(form.locator('.mobile-shift-date-face')).toHaveText('15 декабря');
   await expect(supplier.locator('option')).toHaveText(['Выбрать поставщика','Лидер']);
   resolveOld();
   await expect(supplier.locator('option')).toHaveText(['Выбрать поставщика','Лидер']);
   await supplier.selectOption('2');
   await expect(form.getByRole('button',{name:'Открыть бланк',exact:true})).toBeEnabled();
   await form.getByLabel('Дата поставки').fill(tomorrow);
   await expect(form.locator('.mobile-shift-date-face')).toHaveText('16 декабря');
   await expect(supplier.locator('option')).toHaveText(['Выбрать поставщика','Трисфуд']);
   await expect(supplier).toHaveValue('');
   await expect(form.getByRole('button',{name:'Открыть бланк',exact:true})).toBeDisabled();
   await supplier.selectOption('3');
   await form.getByRole('button',{name:'Открыть бланк',exact:true}).click();
   await expect(page.locator('.shift-context')).toContainText('Океания · поставка 16 декабря');
   const search=page.getByRole('searchbox',{name:'Поиск по названию или коду'});
   await search.fill('A-104');
   await expect(page.getByLabel('Томаты, кг')).toBeVisible();
   await expect(page.getByLabel('Салат айсберг, шт.')).toBeHidden();
   await search.fill('');
   await page.getByLabel('Томаты, кг').fill('2,5');
   await expect(page.locator('.shift-position-count')).toHaveText('1');
   for(const width of [390,320]){
     await page.setViewportSize({width,height:720});
     const item=page.locator('.shift-item').filter({hasText:'Томаты'});
     const unit=await item.getByText('кг',{exact:true}).boundingBox();
     const qty=await page.getByLabel('Томаты, кг').boundingBox();
     expect(unit.x+unit.width).toBeLessThan(qty.x);
     expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
     expect((await page.getByRole('button',{name:'Передать заказ'}).boundingBox()).height).toBeGreaterThanOrEqual(44);
   }
   await page.getByRole('button',{name:'Изменить выбор',exact:true}).click();
   await form.getByRole('button',{name:'Изменить',exact:true}).click();
   await pick.getByRole('button',{name:'Кузьминки',exact:true}).click();
   await expect(supplier).toHaveValue('');
   await expect(supplier.locator('option')).toHaveText(['Выбрать поставщика','Трисфуд']);
   await supplier.selectOption('3');
   page.once('dialog',async d=>{expect(d.message()).toContain('не сохранены');await d.accept();});
   await form.getByRole('button',{name:'Открыть бланк',exact:true}).click();
   await expect(page.getByLabel('Томаты, кг')).toHaveValue('');
   expect(submitted).toEqual([]);
   await page.getByLabel('Томаты, кг').fill('1');
   await page.getByRole('button',{name:'Передать заказ',exact:true}).click();
   const review=page.getByRole('dialog',{name:'Передать заказ ТУ?'});
   await expect(review).toContainText('Поставщику он напрямую не отправляется.');
   await review.getByRole('button',{name:'Передать заказ',exact:true}).click();
   await expect(page.getByRole('heading',{name:'Мои заказы'})).toBeVisible();
   expect(submitted).toHaveLength(1);
   expect(submitted[0]).toMatchObject({restaurant:'kuzi',date:tomorrow,supplier:3,quantities:{'A-104':'1'}});
   await expect(page.getByRole('listitem').filter({hasText:'Кузьминки'})).toContainText('На согласовании');
 });

 test('review prevents duplicate sends, preserves the draft after rejecting a value, and sends no order via the existing action',async ({page})=>{
   let release;
   const hold=new Promise(r=>{release=r});
   let attempts=0;
   const {submitted}=await app(page,{holdSubmit:async r=>{
     attempts++;
     if(attempts===1){await r.fulfill({status:400,json:{error:'Проверь количество'}});return true;}
     if(attempts===2)await hold;
     return false;
   }});
   await page.getByRole('button',{name:'Создать заказ',exact:true}).click();
   const picker=page.getByRole('dialog',{name:'Новый заказ'});
   await picker.getByRole('combobox',{name:'Поставщик'}).selectOption('1');
   await picker.getByRole('button',{name:'Открыть бланк'}).click();
   const amount=page.getByLabel('Томаты, кг');
   await amount.fill('10');
   const originalInput=await amount.elementHandle();
   const box=await amount.boundingBox();
   let navigations=0;
   page.on('framenavigated',frame=>{if(frame===page.mainFrame())navigations++;});
   await amount.press('ControlOrMeta+a');
   await amount.press('5');
   await expect(amount).toHaveValue('5');
   await expect(amount).toBeFocused();
   expect(await originalInput.evaluate(el=>el.isConnected)).toBe(true);
   expect(await amount.boundingBox()).toEqual(box);
   expect(navigations).toBe(0);
   await amount.fill('3');
   await page.getByRole('button',{name:'Передать заказ',exact:true}).click();
   const review=page.getByRole('dialog',{name:'Передать заказ ТУ?'});
   await expect(review).toContainText('Томаты');await expect(review).toContainText('3 кг');
   await review.getByRole('button',{name:'Передать заказ',exact:true}).click();
   await expect(review.getByRole('alert')).toHaveText('Проверь количество');
   await review.getByRole('button',{name:'Вернуться к бланку'}).click();
   await expect(amount).toHaveValue('3');
   await page.getByRole('button',{name:'Заказ не нужен',exact:true}).click();
   const none=page.getByRole('dialog',{name:'Заказ не нужен?'});
   try{
     const primary=none.getByRole('button',{name:'Передать отметку',exact:true});
     await primary.evaluate(b=>{b.click();b.click()});
     await expect.poll(()=>attempts).toBe(2);
     await expect(primary).toBeDisabled();
     expect(submitted[1].quantities).toEqual({});
     await page.keyboard.press('Escape');
     await expect(none).toBeVisible();
   }finally{release();}
   await expect(page.locator('#notice')).toHaveText('Отметка передана.');
   expect(attempts).toBe(2);
 });

 test('lost connection after pressing confirm requires a history check instead of resending',async ({page})=>{
   const {submitted}=await app(page,{holdSubmit:async r=>{await r.abort('failed');return true;}});
   await page.getByRole('button',{name:'Создать заказ',exact:true}).click();
   const picker=page.getByRole('dialog',{name:'Новый заказ'});
   await picker.getByRole('combobox',{name:'Поставщик'}).selectOption('1');
   await picker.getByRole('button',{name:'Открыть бланк'}).click();
   await page.getByLabel('Томаты, кг').fill('4');
   await page.getByRole('button',{name:'Передать заказ',exact:true}).click();
   const review=page.getByRole('dialog',{name:'Передать заказ ТУ?'});
   await review.getByRole('button',{name:'Передать заказ',exact:true}).click();
   await expect(review.getByRole('alert')).toContainText('Не удалось подтвердить передачу');
   const history=review.getByRole('button',{name:'Проверить «Мои заказы»'});
   await expect(history).toBeVisible();
   await history.click();
   await expect(page.getByRole('heading',{name:'Мои заказы'})).toBeVisible();
   expect(submitted).toHaveLength(1);
 });

 test('territory-only setup receives the unchanged operations view',async ({page})=>{
   const {calls}=await app(page,{restaurants:[],territory:[{key:'tsdm',name:'ЦДМ'}],history:[]});
   await expect(page.getByRole('heading',{name:'Заказы поставщикам',exact:true})).toBeVisible();
   await expect(page.getByRole('form',{name:'Фильтры заказов'})).toBeVisible();
   await expect(page.getByRole('button',{name:'Создать заказ',exact:true})).toHaveCount(0);
   expect(calls.map(c=>c.action)).toEqual(['setup','territory_queue']);
 });
});

test('narrow desktop keeps the original one-step restaurant select and history columns',async ({page})=>{
 await page.setViewportSize({width:480,height:800});
 await app(page,{restaurants:points});
 await expect(page.locator('.history-columns')).toHaveCount(1);
 await page.getByRole('button',{name:'Создать заказ',exact:true}).click();
 const form=page.getByRole('dialog',{name:'Новый заказ'});
 await expect(form.getByRole('combobox',{name:'Ресторан',exact:true})).toBeVisible();
 await expect(form.getByRole('combobox',{name:'Поставщик'}).locator('option')).toHaveText(['Выбрать поставщика','Лима']);
 await expect(page.getByRole('dialog',{name:'Выбрать ресторан'})).toHaveCount(0);
});


test('desktop Orders keep the original form and input while typing and after approval',async({page})=>{
 await page.setViewportSize({width:1440,height:900});
 const [restaurant]=points;
 const {calls}=await app(page,{restaurants:[],territory:[restaurant],matrix:{
   catalog,orders:[{...restaurant,quantities:{'A-104':'10'}}],missing:[],unmapped:[],
   editable:true,has_batch:true,revision:3,finalized:false,shared:false,sent:false
 }});
 await page.getByRole('button',{name:'Заказы',exact:true}).click();
 await page.getByRole('button',{name:/Открыть бланк: Лима/}).dblclick();
 const amount=page.getByLabel('Томаты — ЦДМ',{exact:true});
 await expect(amount).toHaveValue('10');
 const node=await amount.elementHandle();
 await amount.focus();
 const box=await amount.boundingBox();
 const callCount=calls.length;
 let navigations=0;
 page.on('framenavigated',frame=>{if(frame===page.mainFrame())navigations++;});
 await amount.press('ControlOrMeta+a');
 await amount.press('5');
 await expect(amount).toHaveValue('5');
 await expect(amount).toBeFocused();
 expect(await amount.boundingBox()).toEqual(box);
 expect(await node.evaluate(el=>el.isConnected)).toBe(true);
 expect(calls).toHaveLength(callCount);
 await amount.press('ControlOrMeta+a');
 await amount.press('1');
 await amount.press('0');
 await page.getByRole('button',{name:'Согласовать',exact:true}).click();
 await page.getByRole('dialog',{name:'Согласовать бланк?'}).getByRole('button',{name:'Согласовать',exact:true}).click();
 await expect(page.locator('.tu-context .state-chip')).toHaveText('К отправке');
 await expect(page.getByRole('button',{name:'Скачать Excel'})).toBeFocused();
 expect(await node.evaluate(el=>el.isConnected)).toBe(true);
 expect(calls.slice(callCount).map(call=>call.action)).toEqual(['finalize','summary']);
 expect(navigations).toBe(0);
});

test('confirmed approval with interrupted read-back can only be checked, never resent',async({page})=>{
 await page.setViewportSize({width:1440,height:900});
 const [restaurant]=points;
 const {calls}=await app(page,{restaurants:[],territory:[restaurant],failReadAfterFinalize:true,matrix:{
   catalog,orders:[{...restaurant,quantities:{'A-104':'10'}}],missing:[],unmapped:[],
   editable:true,has_batch:true,revision:3,finalized:false,shared:false,sent:false
 }});
 await page.getByRole('button',{name:'Заказы',exact:true}).click();
 await page.getByRole('button',{name:/Открыть бланк: Лима/}).dblclick();
 const amount=page.getByLabel('Томаты — ЦДМ',{exact:true});
 const node=await amount.elementHandle();
 const approve=page.getByRole('button',{name:'Согласовать',exact:true});
 await approve.click();
 await page.getByRole('dialog',{name:'Согласовать бланк?'}).getByRole('button',{name:'Согласовать',exact:true}).click();
 await expect(page.getByRole('button',{name:'Проверить состояние'})).toBeVisible();
 await expect(approve).toBeDisabled();
 await expect(page.locator('.tu-order-loading')).toHaveCount(0);
 expect(await node.evaluate(n=>n.isConnected)).toBe(true);
 expect(calls.filter(c=>c.action==='finalize')).toHaveLength(1);
 await page.getByRole('button',{name:'Проверить состояние'}).click();
 await expect(page.locator('.tu-context .state-chip')).toHaveText('К отправке');
 expect(calls.filter(c=>c.action==='finalize')).toHaveLength(1);
 expect(await node.evaluate(n=>n.isConnected)).toBe(true);
});

// The two previously rejected action groups only. Uses the real page/stylesheet
// and mocked API fixture; never a live order, supplier or production request.
async function assertActionLabels(scope, viewport){
  const controls=await scope.locator('button:visible').evaluateAll(buttons=>buttons.map(b=>{
    const rect=b.getBoundingClientRect(), computed=getComputedStyle(b);
    const range=document.createRange();range.selectNodeContents(b);
    const lines=[...range.getClientRects()].filter(r=>r.width>0&&r.height>0);
    const union=range.getBoundingClientRect();
    return {name:b.textContent.trim(),alignment:computed.textAlign,height:rect.height,
      dx:Math.max(...lines.map(r=>Math.abs((r.left+r.right-rect.left-rect.right)/2))),
      dy:Math.abs((union.top+union.bottom-rect.top-rect.bottom)/2),
      contained:lines.length>0&&lines.every(r=>r.left>=rect.left-1&&r.right<=rect.right+1&&r.top>=rect.top-1&&r.bottom<=rect.bottom+1)};
  }));
  expect(controls.length).toBeGreaterThan(0);
  for(const c of controls){
    expect(c.alignment,c.name).toBe('center');
    expect(c.contained,c.name).toBe(true);
    expect(c.dx,c.name).toBeLessThanOrEqual(4);
    expect(c.dy,c.name).toBeLessThanOrEqual(7);
    if(viewport<=680)expect(c.height,c.name).toBeGreaterThanOrEqual(44);
  }
}

for(const width of [1440,390,320])test('territory order action review '+width+'px',async({browser},info)=>{
  test.setTimeout(40000);
  const restaurant=points[0];
  const output=info.outputPath('visual');
  fs.mkdirSync(output,{recursive:true});
  let baselineWidth=width;
  for(const beforeStage2 of [true,false]){
    // Same exact application JS and data, before/after stylesheet only.
    const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce'});
    try{
      const {calls}=await app(page,{restaurants:[],territory:[restaurant],beforeStage2,matrix:{
        catalog,orders:[{...restaurant,quantities:{'A-104':'10'}}],missing:[],unmapped:[],
        editable:true,has_batch:true,revision:3,finalized:false,shared:false,sent:false
      }});
      const filter=page.getByRole('form',{name:'Фильтры заказов'});
      await expect(filter).toBeVisible();
      const find=filter.getByRole('button',{name:'Найти',exact:true});
      await expect(find).toBeEnabled();
      const queue=page.getByRole('button',{name:/Открыть бланк: Лима/});
      await expect(queue).toBeVisible();
      if(width>=992)await expect(page.getByRole('complementary',{name:'Выбранный бланк'})).toContainText('ЦДМ');
      const toggle=filter.getByRole('button',{name:'Фильтры',exact:true});
      const countBeforeToggle=calls.length;
      await toggle.click();
      await expect(toggle).toHaveAttribute('aria-expanded','true');
      await toggle.click();
      await expect(toggle).toHaveAttribute('aria-expanded','false');
      expect(calls.length).toBe(countBeforeToggle);
      const variant=beforeStage2?'before-styles':'proposal';
      const scrollWidth=await page.evaluate(()=>document.documentElement.scrollWidth);
      if(beforeStage2)baselineWidth=Math.max(width,scrollWidth);
      else expect(scrollWidth).toBeLessThanOrEqual(baselineWidth);
      if(!beforeStage2){
        await assertActionLabels(filter.locator('.tu-filter-row'),width);
        expect(await find.evaluate(b=>getComputedStyle(b).backgroundColor)).not.toBe('rgb(255, 255, 255)');
        await find.focus();
        await page.keyboard.press('Shift+Tab');
        await expect(toggle).toBeFocused();
        expect(await toggle.evaluate(b=>getComputedStyle(b).outlineStyle)).toBe('solid');
        await toggle.evaluate(b=>b.blur());
      }
      await page.screenshot({path:path.join(output,'orders-'+width+'-filters-'+variant+'.png')});
      if(width>=992)await queue.dblclick();else await queue.click();
      const approve=page.getByRole('button',{name:'Согласовать',exact:true});
      await expect(approve).toBeEnabled();
      const amount=page.getByLabel('Томаты — ЦДМ',{exact:true});
      await expect(amount).toHaveValue('10');
      const actions=page.locator('.tu-matrix-head .tu-actions');
      if(!beforeStage2)await assertActionLabels(actions,width);
      await page.screenshot({path:path.join(output,'orders-'+width+'-actions-'+variant+'.png')});
      if(!beforeStage2){
        // CSS changes cannot create an additional business request; a click on
        // approve still performs only a synthetic explicit finalize.
        const count=calls.length;
        await approve.click();
        await page.getByRole('dialog',{name:'Согласовать бланк?'}).getByRole('button',{name:'Согласовать',exact:true}).click();
        await expect(page.locator('.tu-context .state-chip')).toHaveText('К отправке');
        expect(calls.slice(count).map(c=>c.action)).toEqual(['finalize','summary']);
        const mark=page.getByRole('button',{name:'Отметить отправку',exact:true});
        await expect(mark).toBeEnabled();
        await expect(mark).toHaveAccessibleDescription(/Кнопка только отмечает отправку/);
        await expect(page.getByRole('button',{name:'Отправить поставщику',exact:true})).toHaveCount(0);
        await expect(amount).toHaveValue('10');
        await assertActionLabels(actions,width);
        await page.screenshot({path:path.join(output,'orders-'+width+'-dispatch-proposal.png')});
      }
    }finally{await page.close();}
  }
});
