const {test, expect} = require('@playwright/test');

test('Only permitted Sales users can open and save a separate actual turnover entry', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','synthetic-test'));
  let allowed=false, calls=0;
  let row={key:'one',name:'Первый',has_sales:true,amount:null,revision:'0',note:null};
  await page.route('**/api/sales/**', async route=>{
    const url=new URL(route.request().url());
    switch(url.pathname){
      case '/api/sales/me':
        return route.fulfill({json:{full_name:'Тест',can_enter_sales_turnover:allowed}});
      case '/api/sales/manual-turnover':
        calls++;
        if(route.request().method()==='POST'){
          const payload=route.request().postDataJSON();
          expect(payload).toEqual({day:'2025-12-01',restaurant_key:'one',amount:'52143,90',note:'Отчёт смены',revision:'0'});
          row={...row,amount:'52143.90',note:payload.note,revision:'1'};
          return route.fulfill({json:{success:true,revision:'1'}});
        }
        expect(url.searchParams.get('day')).toMatch(/^\d{4}-\d{2}-\d{2}$/);
        return route.fulfill({json:{success:true,restaurants:[row]}});
      case '/api/sales/dashboard':
        return route.fulfill({json:{success:true,data:{overview:{},imports:[]}}});
      default:
        return route.fulfill({json:{success:true,data:[]}});
    }
  });
  const button=page.locator('[data-view="manual-turnover"]');
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  await expect(button).toBeHidden();
  expect(calls).toBe(0);
  allowed=true;
  await page.reload();
  await button.click();
  const day=page.getByLabel('Учётный день (МСК)');
  await day.fill('2025-12-01');
  await page.getByRole('combobox',{name:'Ресторан',exact:true}).selectOption('one');
  await expect(page.getByText('В Sales уже есть выручка', {exact:false})).toBeVisible();
  await page.getByLabel('Чистый товарооборот, ₽').fill('52143,90');
  await page.getByLabel('Основание').fill('Отчёт смены');
  await page.getByRole('button',{name:'Сохранить сумму'}).click();
  await expect(page.getByRole('status')).toContainText('Ручная сумма сохранена. Данные iiko не изменились.');
  await expect(page.getByLabel('Чистый товарооборот, ₽')).toHaveValue('52143.90');
  expect(calls).toBeGreaterThanOrEqual(3);
});
