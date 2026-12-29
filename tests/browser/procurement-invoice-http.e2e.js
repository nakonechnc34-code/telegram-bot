const {test,expect}=require('@playwright/test');
async function capture(page,name){
 if(process.env.INVOICE_SHOTS)await page.screenshot({path:process.env.INVOICE_SHOTS+'/'+name+'.png',fullPage:true});
}
const photos=require('../fixtures/procurement_invoice_http_png.json');
const PAGE='/portal-pilot/orders/invoices';
test('real authenticated invoice page connects to PostgreSQL queue, linked and manual',async({browser})=>{
 const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
 const page=await context.newPage();
 await page.goto('http://localhost:8770/_fixture_session/3');
 const link=page.getByRole('link',{name:'Накладные',exact:true});
 await expect(link).toHaveCount(1);await link.click();
 await expect(page.getByRole('tab',{name:'Ожидают · 1'})).toBeVisible();
 await expect(page.getByText('Чужая точка Б')).toHaveCount(0);
 await capture(page,'orders');
 await page.getByRole('button',{name:'Добавить фото к заказу'}).click();
 await page.getByLabel('Частичная поставка').check();
 await page.getByLabel('Прикрепить учебное фото').setInputFiles({name:'fixture.png',mimeType:'image/png',buffer:Buffer.from(photos[0].base64,'base64')});
 await page.getByRole('button',{name:'В очередь на сверку'}).click();
 await expect(page.getByRole('tab',{name:'Загружены · 1'})).toBeVisible();
 await expect(page.getByText('Учебный снимок помещён в очередь. Не проведено.')).toBeVisible();
 await expect(page.getByText('Частичная поставка',{exact:true})).toBeVisible();
 await page.getByRole('tab',{name:'Ожидают · 1'}).click();
 await expect(page.getByText('Есть частичная поставка',{exact:true})).toBeVisible();
 await expect(page.getByText('Чужая точка Б')).toHaveCount(0);
 await page.getByRole('button',{name:'Добавить фото к заказу'}).click();
 await expect(page.getByRole('heading',{name:/По заказу №/})).toBeVisible();
 await page.getByRole('button',{name:'← Назад'}).click();
 await page.reload();await page.getByRole('tab',{name:'Загружены · 1'}).click();
 await expect(page.getByText('В очереди OCR')).toBeVisible();
 await expect(page.getByText('Частичная поставка',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'+ Загрузить накладную'}).click();
 await expect(page.getByText('Без существующего заказа')).toBeVisible();
 await page.getByLabel('Прикрепить учебное фото').setInputFiles({name:'manual.png',mimeType:'image/png',buffer:Buffer.from(photos[1].base64,'base64')});
 await page.getByRole('button',{name:'В очередь на сверку'}).click();
 await expect(page.getByRole('tab',{name:'Загружены · 2'})).toBeVisible();
 await expect(page.getByText('Накладная без заказа',{exact:true})).toBeVisible();
 await expect(page.getByText('Не проведено в учёте.',{exact:true})).toHaveCount(2);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
 await context.close();
});
test('ungranted manager cannot open invoice page',async({browser})=>{
 const context=await browser.newContext();
 const page=await context.newPage();await page.goto('http://localhost:8770/_fixture_session/6');const response=await page.goto('http://localhost:8770'+PAGE);
 expect(response.status()).toBe(403);await context.close()
});

test('offline outbox, ordered originals, explicit Windows result, scoped order comparison',async({browser})=>{
 const {execFileSync}=require('node:child_process');
 const path=require('node:path');
 const ctx=await browser.newContext({viewport:{width:320,height:780}});
 const page=await ctx.newPage();
 const go=async name=>page.getByRole('button',{name,exact:true}).click();
 await page.goto('http://localhost:8770/_fixture_session/3');
 await page.getByRole('link',{name:'Накладные',exact:true}).click();
 const uploaded=page.getByRole('tab',{name:/Загружены/});
 const before=Number((await uploaded.textContent()).split('·')[1]);
 if((await page.getByRole('tab',{name:/Ожидают/}).textContent()).endsWith('1')){
  await go('Добавить фото к заказу');
 }else{
  await uploaded.click();
  await page.getByRole('button',{name:'Добавить ещё учебное фото'}).first().click();
 }
 const images=path.resolve(__dirname,'../fixtures/invoice-pages');
 await page.getByLabel('Прикрепить учебное фото').setInputFiles(path.join(images,'single.png'));
 const submit=page.getByRole('button',{name:'В очередь на сверку'});
 await expect(submit).toBeEnabled();
 await ctx.setOffline(true);
 await submit.click();
 await expect(page.getByText('Нет подтверждения сервера',{exact:true})).toBeVisible();
 await capture(page,'offline');
 await ctx.setOffline(false);
 const broken=await page.evaluate(()=>{
  const key=Object.keys(localStorage).find(k=>k.startsWith('invoice.lab.'));
  const extra=key.slice(0,key.lastIndexOf('.')+1)+'bad';
  localStorage.setItem(extra,'{');
  return extra;
 });
 await page.reload();
 await expect(page.getByText(/Одна локальная запись повреждена/)).toBeVisible();
 await page.evaluate(key=>localStorage.removeItem(key),broken);
 await go('Повторить отправку');
 await expect(page.getByRole('tab',{name:'Загружены · '+(before+1)})).toBeVisible();
 const desktop=()=>execFileSync('python',['-B','-m','tests.invoice_desktop_smoke','--loopback'],
     {cwd:path.resolve(__dirname,'../..'),timeout:22000,stdio:'inherit'});
 desktop();
 await go('Обновить статусы');
 await expect(page.getByText('Позиции и количество совпали с заказом')).toBeVisible();
 await page.getByText(/№ Т-902/).click();
 await expect(page.getByText(/Рис учебный/)).toBeVisible();
 await expect(page.getByText('DocsInBox · совпало')).toHaveCount(1);
 await expect(page.getByText('iiko · совпало')).toHaveCount(1);
 await capture(page,'linked');
 await go('+ Загрузить накладную');
 const select=names=>page.getByLabel('Прикрепить учебное фото').setInputFiles(names.map(x=>path.join(images,x+'.png')));
 await select(['02','01','03']);
 await expect(page.getByText(/Проверьте порядок/)).toBeVisible();
 await expect(submit).toBeDisabled();
 await go('Лист 2 выше');
 await expect(submit).toBeEnabled();
 await page.route('**/order-invoices/bundle',async route=>{
  await route.fetch();await route.abort();
 },{times:1});
 await submit.click();
 // The server already committed the exact request. A 200 with an invalid
 // receipt shape must not delete the durable offline copy.
 await page.route('**/order-invoices/bundle',async route=>{
  const response=await route.fetch();
  const payload=await response.json();payload.data.created="false";
  await route.fulfill({response,json:payload});
 },{times:1});
 await go('Повторить отправку');
 await expect(page.getByText('Нет подтверждения сервера',{exact:true})).toBeVisible();
 await go('Повторить отправку');
 await expect(page.getByRole('tab',{name:'Загружены · '+(before+2)})).toBeVisible();
 await expect(page.getByText(/повтор не создан/)).toBeVisible();
 desktop();
 await go('Обновить статусы');
 await expect(page.getByText('Сверено вручную')).toHaveCount(2);
 await page.getByText(/№ УЧ-00081/).click();
 await expect(page.getByText(/0007 · Сахар/)).toBeVisible();
 await expect(page.getByText(/192.19 ₽/)).toBeVisible();
 await expect(page.getByText('DocsInBox · совпало')).toHaveCount(2);
 await expect(page.getByText('iiko · расхождение · итог')).toBeVisible();
 await expect(page.getByText('Проверьте данные поставки · поставщик')).toBeVisible();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
 await page.setViewportSize({width:390,height:844});
 const card=page.locator('article').filter({hasText:'УЧ-00081'});
 if(process.env.INVOICE_SHOTS)await card.screenshot({path:process.env.INVOICE_SHOTS+'/comparison.png'});
 await go('+ Загрузить накладную');
 await select(['01','01','03']);
 await expect(page.getByText(/Проверьте порядок/)).toBeVisible();
 await expect(submit).toBeDisabled();
 await go('← Назад');
 await page.getByRole('tab',{name:/Ожидают/}).click();
 await go('Добавить фото к заказу');
 await select(['blank']);
 await submit.click();
 await expect(page.getByRole('tab',{name:'Загружены · '+(before+3)})).toBeVisible();
 desktop();
 await go('Обновить статусы');
 const bad=page.locator('article').filter({hasText:'Нужен новый снимок'});
 await expect(bad).toHaveCount(1);
 await expect(bad.locator('details')).toHaveCount(0);
 await expect(page.getByText('Сверено вручную')).toHaveCount(2);
 if(process.env.INVOICE_SHOTS)await bad.screenshot({path:process.env.INVOICE_SHOTS+'/rescan.png'});
 await page.getByRole('tab',{name:/Ожидают/}).click();
 await expect(page.getByText('Есть запрос пересъёмки',{exact:true})).toBeVisible();
 await expect(page.getByText('Чужая точка Б')).toHaveCount(0);
 await go('Добавить фото к заказу');
 await expect(page.getByRole('heading',{name:/По заказу №/})).toBeVisible();
 await go('← Назад');
 await uploaded.click();
 await go('Загрузить новый комплект');
 await expect(page.getByRole('heading',{name:/По заказу №/})).toBeVisible();
 await ctx.close();
});
