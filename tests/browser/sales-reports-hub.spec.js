const {test, expect} = require('@playwright/test');
test('Reports group three analytics views without duplicating sidebar routes', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','synthetic-only'));
  await page.route('**/api/sales/**', route=>{
    const url=new URL(route.request().url()).pathname;
    const data=url.endsWith('/dashboard')?{overview:{},executive_restaurants:[]}: [];
    return route.fulfill({json:url.endsWith('/me')?{full_name:'Тест'}:{success:true,data}});
  });
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  const nav=page.locator('#sales-sidebar');
  const reports=nav.getByRole('button',{name:'Отчёты',exact:true});
  const hub=page.getByRole('region',{name:'Список отчётов'});
  await expect(nav.locator('[data-view="channels"],[data-view="factors"],[data-view="deviations"]')).toHaveCount(0);
  await reports.click();
  await expect(hub.getByRole('heading')).toHaveText(['Товарооборот','Динамика','Каналы и заказы']);
  await expect(hub.locator('[data-report-index]')).toHaveCount(8);
  if(process.env.REPORTS_HUB_IMG) await page.screenshot({path:process.env.REPORTS_HUB_IMG,animations:'disabled'});
  for(const name of ['Факторы роста','Каналы продаж','Отклонения']){
    await hub.getByRole('button',{name:new RegExp('^'+name)}).click();
    await expect(page.locator('#exec-analytics-result table')).toBeVisible();
    await expect(reports).toHaveAttribute('aria-current','page');
    await expect(page.locator('#period-select')).toBeVisible();
    if(name==='Факторы роста'){
      await page.getByRole('button',{name:'Скидки',exact:true}).click();
      await page.getByRole('button',{name:'К факторам роста',exact:true}).click();
      await expect(page.locator('#exec-analytics-result table')).toBeVisible();
    }
    await page.getByRole('button',{name:'К списку отчётов'}).click();
    await expect(hub).toBeVisible();
  }
  await hub.getByRole('button',{name:'В избранное: Каналы продаж'}).click();
  await expect(page.locator('.executive-report-shortcuts').filter({hasText:'Избранные'}).getByRole('button',{name:'Каналы продаж'})).toBeVisible();
  await hub.getByRole('button',{name:/^Каналы продаж/}).click();
  await expect(page.locator('#exec-analytics-result table')).toBeVisible();
  await page.reload();
  await expect(page.locator('#exec-analytics-result table')).toBeVisible();
  await expect(reports).toHaveAttribute('aria-current','page');
});
test('Reports remain reachable from the phone menu without horizontal clipping', async ({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','synthetic-only'));
  await page.route('**/api/sales/**', route=>{
    const url=new URL(route.request().url()).pathname;
    return route.fulfill({json:url.endsWith('/me')?{full_name:'Тест'}:{success:true,data:url.endsWith('/dashboard')?{overview:{},executive_restaurants:[]}:[]}});
  });
  await page.goto('/sales.html');
  await page.getByRole('button',{name:'Открыть меню'}).click();
  await page.locator('#sales-sidebar [data-view="reports"]').click();
  const hub=page.getByRole('region',{name:'Список отчётов'});
  await expect(hub.locator('[data-report-index]')).toHaveCount(8);
  expect(await hub.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThan(2);
  await hub.getByRole('button',{name:/^Отклонения/}).click();
  await expect(page.getByRole('button',{name:'К списку отчётов'})).toBeVisible();
  await page.getByRole('button',{name:'К списку отчётов'}).click();
  await expect(hub).toBeVisible();
});
