const {test,expect}=require('@playwright/test');
const photos=require('../fixtures/procurement_invoice_http_png.json');
const PAGE='/portal-pilot/orders/invoices';
test('real authenticated invoice page connects to PostgreSQL queue, linked and manual',async({browser})=>{
 const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
 await context.addCookies([{name:'__Host-wokker_portal',value:'a'.repeat(43),url:'http://localhost:8770/',secure:true,httpOnly:true,sameSite:'Lax'}]);
 const page=await context.newPage();
 await page.goto('http://localhost:8770/portal-pilot/orders');
 const link=page.getByRole('link',{name:'Накладные',exact:true});
 await expect(link).toHaveCount(1);await link.click();
 await expect(page.getByRole('tab',{name:'Ожидают · 1'})).toBeVisible();
 await expect(page.getByText('Чужая точка Б')).toHaveCount(0);
 await page.getByRole('button',{name:'Добавить фото к заказу'}).click();
 await page.getByLabel('Частичная поставка').check();
 await page.getByLabel('Прикрепить учебное фото').setInputFiles({name:'fixture.png',mimeType:'image/png',buffer:Buffer.from(photos[0].base64,'base64')});
 await page.getByRole('button',{name:'В очередь на сверку'}).click();
 await expect(page.getByRole('tab',{name:'Загружены · 1'})).toBeVisible();
 await expect(page.getByText('Учебный снимок помещён в очередь. Не проведено.')).toBeVisible();
 await page.reload();await page.getByRole('tab',{name:'Загружены · 1'}).click();
 await expect(page.getByText('В очереди OCR')).toBeVisible();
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
 await context.addCookies([{name:'__Host-wokker_portal',value:'d'.repeat(43),url:'http://localhost:8770/',secure:true,httpOnly:true,sameSite:'Lax'}]);
 const page=await context.newPage();const response=await page.goto('http://localhost:8770'+PAGE);
 expect(response.status()).toBe(403);await context.close()
});
