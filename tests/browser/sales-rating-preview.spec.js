const {test, expect} = require('@playwright/test');

test('Sales user sees the cached ratings board with goals, filters and stable sorting', async ({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','synthetic-only'));
  const calls = [], upstream = [];
  await page.route('**/api/sales/**', route=>{
    const url=new URL(route.request().url()).pathname;
    if(url.endsWith('/me'))return route.fulfill({json:{full_name:'Тест',can_check_iiko:false}});
    if(url.endsWith('/restaurants'))return route.fulfill({json:{success:true,data:[
      {key:'a',name:'Беляево'},{key:'b',name:'Цветной'},
    ]}});
    if(url.endsWith('/rating')){
      const payload=route.request().postDataJSON();calls.push(payload);
      const rows=payload.restaurant_keys.length
        ?[{key:'a',name:'Беляево',quantity:62}]
        :[{key:'a',name:'Беляево',quantity:62},{key:'b',name:'Цветной',quantity:38},
          {key:'c',name:'Точка <тест>',quantity:null}];
      if(payload.category==='lemonades' && !payload.restaurant_keys.length){
        rows.push({key:'d',name:'Кузьминки',quantity:null,confirmed_quantity:55,partial:true});
        rows.push({key:'e',name:'Метрополис',quantity:null,last_known_quantity:45,stale_since:'2026-12-06T16:05:00Z'});
      }
      return route.fulfill({json:{success:true,category:payload.category,period_goal:50,configured:true,rows}});
    }
    if(url.includes('/iiko/'))upstream.push(url);
    const data=url.endsWith('/dashboard')?{overview:{},executive_restaurants:[]}: [];
    return route.fulfill({json:{success:true,data}});
  });
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  expect(calls).toHaveLength(0);
  await page.getByRole('button',{name:'Открыть меню'}).click();
  await page.locator('#sales-sidebar [data-view="ratings"]').click();
  const panel=page.locator('.sales-rating-board');
  const names=panel.locator('tbody th');
  await expect(panel.locator('[data-rating-goal]')).toHaveText('50 шт.');
  await expect(names).toHaveText(['Беляево','Цветной','Точка <тест>']);
  await expect(panel.getByRole('row').filter({hasText:'Точка <тест>'})).toContainText('Нет данных');
  expect(calls[0]).toMatchObject({category:'topping',restaurant_keys:[]});
  expect(calls[0].date_from).toBe(calls[0].date_to);
  await panel.getByRole('button',{name:'Продано'}).click();
  await expect(names).toHaveText(['Цветной','Беляево','Точка <тест>']);
  await panel.getByRole('button',{name:'Лимонады'}).click();
  await expect.poll(()=>calls.at(-1)?.category).toBe('lemonades');
  const partial=panel.getByRole('row').filter({hasText:'Кузьминки'});
  await expect(partial).toContainText('55 шт. · неполные данные');
  await expect(partial.locator('[class^="rating-quantity-"]')).toHaveCount(0);
  const stale=panel.getByRole('row').filter({hasText:'Метрополис'});
  await expect(stale).toContainText('45 шт. · данные от');
  await expect(stale).toContainText('19:05 МСК');
  await expect(stale.locator('[class^="rating-quantity-"]')).toHaveCount(0);
  await panel.getByLabel('Ресторан',{exact:true}).selectOption('a');
  await expect(names).toHaveText(['Беляево']);
  expect(calls.at(-1).restaurant_keys).toEqual(['a']);
  expect(upstream).toEqual([]);
  await expect(panel.getByRole('button',{name:'Сверить количество'})).toHaveCount(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
