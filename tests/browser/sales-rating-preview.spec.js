const {test, expect} = require('@playwright/test');
test('Rating pilot is only for superadmins and labels source rows as unconfirmed', async ({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','synthetic-only'));
  let superadmin=false, calls=0;
  await page.route('**/api/sales/**', route=>{
    const url=new URL(route.request().url()).pathname;
    if(url.endsWith('/me'))return route.fulfill({json:{full_name:'Тест',can_check_iiko:superadmin}});
    if(url.endsWith('/configured-restaurants'))return route.fulfill({json:{restaurants:[{key:'a',name:'Демо ресторан'}]}});
    if(url.endsWith('/product-preview')){
      calls++;
      expect(route.request().postDataJSON()).toEqual({restaurant_key:'a',day:'2026-12-02'});
      return route.fulfill({json:{outcome:'preview',restaurant_name:'Демо ресторан',day:'2026-12-02',
        source_label:'Источник заказа',rows:[{name:'Соус <тест>',quantity:'3.5',source:'POS'}]}});
    }
    const data=url.endsWith('/dashboard')?{overview:{},executive_restaurants:[]}: [];
    return route.fulfill({json:{success:true,data}});
  });
  const button=page.locator('#sales-sidebar [data-view="ratings"]');
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  await expect(button).toBeHidden();
  superadmin=true; await page.reload();
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  await page.getByRole('button',{name:'Открыть меню'}).click();await button.click();
  const panel=page.locator('.sales-rating-preview');
  expect(calls).toBe(0);
  await panel.getByLabel('Ресторан').selectOption('a');
  await panel.getByLabel('Дата').fill('2026-12-02');
  await panel.getByRole('button',{name:'Показать товары'}).click();
  await expect(panel.getByRole('row').filter({hasText:'Соус <тест>'})).toContainText('3.5');
  await expect(panel.getByRole('status')).toContainText('Каналы ещё не сопоставлены');
  await expect(panel.getByRole('status')).toContainText('Данные не записаны');
  expect(calls).toBe(1);
});
