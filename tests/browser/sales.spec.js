const { test, expect } = require('@playwright/test');

async function openSales(page) {
  await page.addInitScript(() => {
    sessionStorage.setItem('wokker_sales_token', 'test-only-token');
  });
  await page.route('**/api/sales/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/sales/me') {
      return route.fulfill({ json: { full_name: 'Тестовый администратор' } });
    }
    const data = path === '/api/sales/dashboard' ? { overview: {}, imports: [] } : [];
    return route.fulfill({ json: { success: true, data } });
  });
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
}

async function openAnalyticsReport(page, key) {
  const name={factors:'Факторы роста',channels:'Каналы продаж',deviations:'Отклонения'}[key];
  if(await page.locator('#menu-toggle').isVisible())await page.locator('#menu-toggle').click();
  await page.locator('#sales-sidebar [data-view="reports"]').click();
  await page.locator('.sales-report-hub .sales-report-catalog-row').filter({hasText:name}).click();
}
test('Sales desktop sidebar shows the current section and restores reports navigation', async ({ page }) => {
  await openSales(page);
  const sidebar = page.locator('#sales-sidebar');
  await expect(sidebar).toHaveCSS('width', '208px');
  await expect(sidebar.getByRole('button', { name: 'Обзор' })).toHaveAttribute('aria-current', 'page');
  expect(await sidebar.locator('[data-view]:not([hidden])').evaluateAll(nodes=>nodes.map(n=>n.dataset.view))).toEqual(['overview','restaurants','plans','ratings','reports','settings']);
  const reports = sidebar.getByRole('button', { name: 'Отчёты' });
  await expect(reports).toBeVisible();
  await reports.click();
  await expect(reports).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('#sales-turnover-chart')).toHaveCount(0);
  await expect(sidebar.getByRole('button',{name:'Импорт iiko'})).toHaveCount(0);
  await expect(page.locator('#upload-modal')).toHaveCount(0);
});

test('Only the Sales superadmin sees the manual iiko diagnostic', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  let superadmin=false, called=0, release;
  const gate=new Promise(resolve=>{release=resolve});
  await page.route('**/api/sales/**', async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/sales/me')return route.fulfill({json:{full_name:'Тест',can_check_iiko:superadmin}});
    if(path==='/api/sales/iiko/check'){
      called++;
      expect(route.request().method()).toBe('POST');
      expect(route.request().headers().authorization).toBe('Bearer test-only-token');
      await gate;
      return route.fulfill({json:{success:true,organizations:1,fields:21}});
    }
    const data=path==='/api/sales/dashboard'?{overview:{},imports:[]}:path==='/api/sales/order-type-settings'?{}:[];
    return route.fulfill({json:{success:true,data}});
  });
  const settings=page.locator('#sales-sidebar [data-view="settings"]');
  const check=page.getByRole('button',{name:'Проверить доступ к iiko',exact:true});
  await page.goto('/sales.html');
  await settings.click();
  await expect(page.locator('#sales-settings-payments > summary')).toBeVisible();
  await expect(check).toHaveCount(0);
  superadmin=true;
  await page.reload();
  await settings.click();
  await page.locator('#sales-settings-iiko > summary').click();
  await expect(check).toBeVisible();
  expect(called).toBe(0);
  await check.click();
  await expect(check).toBeDisabled();
  release();
  await expect(page.locator('#sales-iiko-check-status')).toContainText('Доступ подтверждён: организаций 1, полей отчёта продаж 21');
  expect(called).toBe(1);
});

test('Sales history check starts explicitly and supports stopping without starting imports', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  let superadmin=false, state='idle', posts=[];
  await page.route('**/api/sales/**', async route=>{
    const url=new URL(route.request().url()), request=route.request();
    if(url.pathname==='/api/sales/me')return route.fulfill({json:{full_name:'Тест',can_check_iiko:superadmin}});
    if(url.pathname==='/api/sales/iiko/configured-restaurants')return route.fulfill({json:{restaurants:[{key:'one',name:'Тестовая точка'}]}});
    if(url.pathname==='/api/sales/iiko/checks-history'){
      if(request.method()==='POST'){
        const data=request.postDataJSON();posts.push(data);
        state=data.action==='start'?'running':'stopped';
      }
      return route.fulfill({json:{state,candidates:32,filled:2,already:0,changed:1,unconfirmed:4}});
    }
    const data=url.pathname==='/api/sales/dashboard'?{overview:{},imports:[]}:url.pathname==='/api/sales/order-type-settings'?{}:[];
    return route.fulfill({json:{success:true,data}});
  });
  const settings=page.locator('#sales-sidebar [data-view="settings"]');
  const history=page.locator('#sales-iiko-check-history');
  await page.goto('/sales.html');
  await settings.click();
  await expect(page.locator('#sales-settings-payments')).toBeVisible();
  await expect(history).toHaveCount(0);
  superadmin=true;
  await page.reload();
  await settings.click();
  await page.locator('#sales-settings-iiko > summary').click();
  await history.locator('summary').click();
  await expect(history.getByRole('status')).toContainText('Загрузка ещё не запускалась');
  expect(posts).toEqual([]);
  await history.getByRole('button',{name:'Дозагрузить чеки',exact:true}).click();
  expect(posts).toEqual([]);
  await history.locator('#sales-check-history-restaurant').selectOption('one');
  await history.getByLabel('С даты').fill('2026-12-20');
  await history.getByLabel('По дату').fill('2026-12-20');
  await history.getByRole('button',{name:'Дозагрузить чеки',exact:true}).click();
  await expect(history.getByRole('status')).toContainText('Сверка и дозагрузка идут');
  await expect(history.getByRole('status')).toContainText('Дозагружено: 2');
  expect(posts).toEqual([{action:'start',start_day:'2026-12-20',end_day:'2026-12-20',restaurant_key:'one'}]);
  await history.getByRole('button',{name:'Остановить',exact:true}).click();
  await expect(history.getByRole('status')).toContainText('Загрузка остановлена');
  expect(posts[1]).toEqual({action:'stop'});
});

test('Source preview accepts the exact iikoChain code without importing Sales', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  let called=0;
  await page.route('**/api/sales/**', async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/sales/me')return route.fulfill({json:{full_name:'Тест',can_check_iiko:true}});
    if(path==='/api/sales/iiko/source-preview'){
      called++;
      expect(route.request().postDataJSON()).toEqual({day:'2026-12-02',name:'Беляево',code:'БЛ'});
      return route.fulfill({json:{success:true,department_id:null,revenue:'81941.00'}});
    }
    const data=path==='/api/sales/dashboard'?{overview:{},imports:[]}:path==='/api/sales/order-type-settings'?{}:[];
    return route.fulfill({json:{success:true,data}});
  });
  await page.goto('/sales.html');
  await page.locator('#sales-sidebar [data-view="settings"]').click();
  await page.locator('#sales-settings-iiko > summary').click();
  await page.getByText('Проверить выручку одной точки',{exact:true}).click();
  const form=page.locator('#sales-iiko-source-preview');
  expect(called).toBe(0);
  await form.getByLabel('Название').fill('Беляево');
  await form.getByLabel('Код').fill('БЛ');
  await form.getByLabel('Закрытый день').fill('2026-12-02');
  await form.getByRole('button',{name:'Получить выручку iiko'}).click();
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Точка найдена в справочнике iiko.');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Данные Sales не изменились.');
  expect(called).toBe(1);
});

test('Sales mobile drawer closes by backdrop, Escape and section selection', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openSales(page);
  const menu = page.locator('#menu-toggle');
  const sidebar = page.locator('#sales-sidebar');
  await expect(sidebar).toBeHidden();

  await menu.click();
  await expect(menu).toHaveAttribute('aria-expanded', 'true');
  await expect(sidebar.getByRole('button', { name: 'Закрыть меню' })).toBeFocused();
  await page.mouse.click(380, 200);
  await expect(sidebar).toBeHidden();
  await expect(menu).toBeFocused();

  await menu.click();
  await page.keyboard.press('Escape');
  await expect(sidebar).toBeHidden();
  await expect(menu).toBeFocused();

  await menu.click();
  await sidebar.getByRole('button', { name: 'Настройки' }).click();
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await expect(sidebar).toBeHidden();
  await expect(page.locator('#v47-page-title')).toHaveText('Настройки');
});

test('Executive dashboard preserves unknown metrics and remembers layout', async ({ page }) => {
  await openSales(page);
  const card = id => page.locator('[data-executive-card="' + id + '"]');
  await expect(page.locator('.sales-v2-kpis article')).toHaveCount(6);
  for (const id of ['average', 'checks', 'discounts']) {
    await expect(card(id).locator('strong')).toHaveText('—');
  }
  await page.getByRole('button', { name: 'Настроить дашборд' }).click();
  await page.locator('.executive-layout-options').getByRole('checkbox', { name: 'Скидки', exact: true }).uncheck();
  for(let i=0;i<4;i++) await page.getByRole('button', { name: 'Выше: Средний чек', exact: true }).click();
  await page.getByRole('button', { name: 'Готово', exact: true }).click();
  await expect(card('discounts')).toBeHidden();
  await expect(page.locator('.sales-v2-kpis article').first()).toHaveAttribute('data-executive-card', 'average');
  await page.reload();
  await expect(card('discounts')).toBeHidden();
  await expect(page.locator('.sales-v2-kpis article').first()).toHaveAttribute('data-executive-card', 'average');
  await page.getByRole('button', { name: 'Настроить дашборд' }).click();
  await page.getByRole('button', { name: 'Сбросить расположение' }).click();
  await page.getByRole('button', { name: 'Готово', exact: true }).click();
  await expect(card('discounts')).toBeVisible();
  await expect(page.locator('.sales-v2-kpis article').first()).toHaveAttribute('data-executive-card', 'sales');
});

test('Channel settings show scoped turnover and preview changes before saving', async ({ page }) => {
  await openSales(page);
  let saved=null;
  await page.route('**/api/sales/order-type-settings', async route=>{
    const body=route.request().postDataJSON();
    if(body.action==='save') saved=body.mapping;
    const data={mapping:saved||{'Наличные':'Зал','Агрегатор':'Доставка'},methods:['Наличные','Агрегатор','Нет продаж'],can_edit:true,turnover:{has_data:true,methods:{'Наличные':1000,'Агрегатор':500},unidentified_sales:100}};
    if(body.action==='get'){expect(body.date_from).toMatch(/^\d{4}-\d{2}-\d{2}$/);expect(body.date_to).toMatch(/^\d{4}-\d{2}-\d{2}$/);}
    await route.fulfill({json:{success:true,data}});
  });
  await page.locator('#sales-sidebar').getByRole('button',{name:'Настройки'}).click();
  await page.locator('#sales-settings-payments > summary').click();
  const tiles=page.locator('.executive-channel-tile strong');
  await expect(tiles.nth(0)).toHaveText(/1\s?000/);
  await expect(tiles.nth(1)).toHaveText(/500/);
  await expect(tiles.nth(2)).toHaveText(/100/);
  const cash=page.locator('select[data-method="Наличные"]');
  await cash.selectOption('Доставка');
  await expect(tiles.nth(0)).toHaveText(/^0/);
  await expect(tiles.nth(1)).toHaveText(/1\s?500/);
  expect(saved).toBeNull();
  await page.locator('#executive-method-search').fill('Наличные');
  await expect(page.locator('[data-payment-row]:visible')).toHaveCount(1);
  await page.locator('#save-order-types').click();
  await expect.poll(()=>saved?.['Наличные']).toBe('Доставка');
  await expect.poll(()=>saved?.['Агрегатор']).toBe('Доставка');
  await expect(page.locator('select[data-method="Наличные"]')).toHaveValue('Доставка');
});

test('Executive restaurant analytics show real API metrics and distinguish missing data', async ({ page }) => {
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  const current={sales:1200,hall:700,delivery:400,other:100,checks:12,avg_check:100,discounts:100,discount_share:100/13};
  const previous={sales:1000,hall:600,delivery:400,other:0,checks:10,avg_check:100,discounts:0,discount_share:0};
  await page.route('**/api/sales/**', route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/sales/me')return route.fulfill({json:{full_name:'Тест'}});
    const data=path==='/api/sales/dashboard'?{overview:{},imports:[],executive_restaurants:[
      {key:'a',name:'Ресторан А',current,previous},
      {key:'b',name:'Ресторан Б',current:{...current,sales:800,checks:null,avg_check:null,discounts:null,discount_share:null},previous},
      {key:'c',name:'Ресторан В',current:null,previous}
    ]}:[];
    return route.fulfill({json:{success:true,data}});
  });
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  const nav=page.locator('#sales-sidebar');
  const result=page.locator('#exec-analytics-result');
  await nav.getByRole('button',{name:'Рестораны',exact:true}).click();
  await expect(result.getByRole('row').filter({hasText:'Ресторан А'})).toContainText(/1\s?200/);
  await expect(page.locator('#exec-compare-result')).toContainText('Средний чек');
  await expect(page.getByRole('heading',{name:'Паспорт эффективности',level:3})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Сравнение среднего чека'})).toBeVisible();
  await expect(page.locator('.v47-analytics-visual .v47-meter')).toHaveCount(1);
  await result.getByRole('button',{name:'Ресторан А →',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'Ресторан А',exact:true})).toBeVisible();
  await page.keyboard.press('Escape');

  await page.locator('#exec-compare-b').selectOption('a');
  await expect(page.locator('#exec-compare-result')).toContainText('Выберите два разных ресторана');
  await openAnalyticsReport(page,'factors');
  await expect(page.getByRole('heading',{name:'Из чего сложилось изменение'})).toBeVisible();
  await expect(result.getByRole('row').filter({hasText:'Ресторан А'}).locator('td').nth(3)).toContainText('200');
  await expect(result.getByRole('row').filter({hasText:'Ресторан Б'}).locator('td').nth(3)).toHaveText('—');
  await page.locator('#v47-discount-detail').click();
  await expect(result.getByRole('row').filter({hasText:'Ресторан Б'}).locator('td').nth(1)).toHaveText('—');
  await openAnalyticsReport(page,'deviations');
  await expect(result.getByRole('row').filter({hasText:'Ресторан Б'})).toHaveCount(1);
  await expect(result.getByRole('row').filter({hasText:'Ресторан В'})).toHaveCount(0);
  await page.locator('#exec-threshold').selectOption('15');
  await expect(result.getByRole('row').filter({hasText:'Ресторан Б'})).toHaveCount(1);
});

test('Plan-fact edits a daily plan and does not fabricate partial or absent values', async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/restaurants', route=>route.fulfill({json:{success:true,data:[{key:'a',name:'Ресторан А'},{key:'b',name:'Ресторан Б'}]}}));
  let amount=null;
  await page.route('**/api/sales/plans',async route=>{
    const body=route.request().postDataJSON();
    if(body.action==='save'){expect(body.restaurant_key).toBe('a');amount=Number(body.amount);}
    const data={date_from:body.date_from,date_to:body.date_to,days:1,can_edit:true,restaurants:[
      {key:'a',name:'Ресторан А',plan:amount,plan_days:amount==null?0:1,actual:500,actual_days:1},
      {key:'b',name:'Ресторан Б',plan:1000,plan_days:1,actual:null,actual_days:0}
    ]};
    await route.fulfill({json:{success:true,data}});
  });
  await page.locator('#sales-sidebar').getByRole('button',{name:'План и факт',exact:true}).click();
  const a=page.locator('#exec-plan-table tbody tr').filter({hasText:'Ресторан А'});
  const b=page.locator('#exec-plan-table tbody tr').filter({hasText:'Ресторан Б'});
  await expect(a.locator('td').nth(0)).toHaveText('—');
  await expect(b.locator('td').nth(1)).toHaveText('—');
  await expect(b.locator('td').nth(2)).toHaveText('—');
  await page.locator('#exec-plan-amount').fill('1000');
  await page.getByRole('button',{name:'Сохранить план',exact:true}).click();
  await expect(a.locator('td').nth(2)).toHaveText('50.0%');
  expect(amount).toBe(1000);
});

test('Personal workspaces retain separate card orders and survive reload',async ({page})=>{
  await openSales(page);
  const first=page.locator('.sales-v2-kpis article').first();
  const select=page.locator('#executive-profile-select');
  await page.getByRole('button',{name:'Настроить дашборд',exact:true}).click();
  await select.selectOption('operations');
  await expect(first).toHaveAttribute('data-executive-card','sales');
  await expect(page.locator('.executive-layout-options').getByRole('checkbox',{name:'Скидки',exact:true})).not.toBeChecked();
  await select.selectOption('personal');
  await expect(first).toHaveAttribute('data-executive-card','sales');
  await page.getByRole('textbox',{name:'Название рабочего пространства'}).fill('Моя аналитика');
  await page.getByRole('button',{name:'Создать пространство',exact:true}).click();
  for(let i=0;i<4;i++) await page.getByRole('button',{name:'Выше: Средний чек',exact:true}).click();
  await page.getByRole('button',{name:'Готово',exact:true}).click();
  await expect(first).toHaveAttribute('data-executive-card','average');
  await page.reload();
  await expect(first).toHaveAttribute('data-executive-card','average');
  await page.getByRole('button',{name:'Настроить дашборд',exact:true}).click();
  await expect(select.locator('option:checked')).toHaveText('Моя аналитика');
  await select.selectOption('personal');
  await page.getByRole('button',{name:'Готово',exact:true}).click();
  await expect(first).toHaveAttribute('data-executive-card','sales');
});

test('Executive quick search and favorite reports persist across reloads', async ({page})=>{
  await openSales(page);
  await page.keyboard.press('Control+k');
  const dialog=page.getByRole('dialog',{name:'Быстрый поиск'});
  await expect(dialog).toBeVisible();
  await dialog.getByRole('searchbox').fill('План и факт');
  await dialog.getByRole('searchbox').press('Enter');
  await expect(dialog).toHaveCount(0);
  await expect(page.locator('#view-title')).toHaveText('План и факт');
  await page.locator('#sales-sidebar [data-view="reports"]').click();
  await page.getByRole('button',{name:'В избранное: Почасовая выручка',exact:true}).click();
  const favorites=page.locator('.executive-report-shortcuts').filter({hasText:'Избранные отчёты'});
  await expect(favorites.getByRole('button',{name:'Почасовая выручка',exact:true})).toBeVisible();
  await page.reload();
  await page.locator('#sales-sidebar [data-view="reports"]').click();
  await expect(favorites.getByRole('button',{name:'Почасовая выручка',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Убрать из избранного: Почасовая выручка',exact:true}).click();
  await expect(favorites.getByRole('button',{name:'Почасовая выручка',exact:true})).toHaveCount(0);
});

test('Executive chart reveals comparative values and persists its dimensions', async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{total_sales:1200},imports:[],turnover_chart:{granularity:'hour',previous_has_data:true,comparison_label:'Прошлая неделя',points:[
    {label:'10:00',total:1200,hall:700,delivery:500,has_data:true,previous:{total:1000,hall:600,delivery:400},previous_has_data:true},
    {label:'11:00',total:0,hall:0,delivery:0,has_data:false,previous:{total:800,hall:400,delivery:400},previous_has_data:true}
  ]}}}}));
  await page.reload();
  const canvas=page.locator('#sales-turnover-chart'), reading=page.locator('#executive-chart-reading');
  await expect(canvas).toBeVisible();
  await page.locator('[data-sales-chart-series="previous"]').check();
  await canvas.focus();
  await canvas.press('Home');
  await expect(reading).toContainText('10:00');
  await expect(reading).toContainText(/1\s?200/);
  await expect(reading).toContainText(/1\s?000/);
  const tooltip=page.locator('#executive-chart-tooltip');
  await expect(tooltip.locator('[data-tip-kind="current"]')).toContainText(/1\s?200/);
  await expect(tooltip.locator('[data-tip-kind="prior"]')).toContainText(/1\s?000/);
  await expect(tooltip.locator('[data-tip-kind="gain"] b')).toHaveText(/\+200\s*₽\s*\(\+20\s*%\)/);
  await canvas.press('ArrowRight');
  await expect(reading).toContainText('11:00');
  await expect(reading).toContainText('Нет данных');
  await expect(tooltip.locator('[data-tip-kind="current"] b')).toHaveText('Нет данных');
  await expect(tooltip.locator('[data-tip-kind="gain"], [data-tip-kind="loss"], [data-tip-kind="delta"]')).toHaveCount(0);
  await canvas.press('Escape');
  await expect(page.locator('#executive-chart-tooltip')).toBeHidden();
  await page.getByRole('button',{name:'Настроить дашборд',exact:true}).click();
  await page.getByLabel('Высота графика',{exact:true}).selectOption('large');
  await page.getByLabel('Ширина графика',{exact:true}).selectOption('wide');
  await page.getByRole('button',{name:'Готово',exact:true}).click();
  const layout=page.locator('.sales-chart-filter-layout');
  await expect(layout).toHaveAttribute('data-chart-size','large');
  await expect(layout).toHaveAttribute('data-chart-width','wide');
  await page.reload();
  await expect(layout).toHaveAttribute('data-chart-size','large');
  await expect(layout).toHaveAttribute('data-chart-width','wide');
});

test('Executive CSV export contains the displayed metrics and omits unavailable chart data',async ({page})=>{
  const fs=require('node:fs/promises');
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{
    overview:{total_sales:1200,has_data:true,cutoff_hour:12},imports:[],
    turnover_chart:{granularity:'hour',previous_has_data:true,points:[
      {label:'10:00',total:1200,hall:700,delivery:500,has_data:true,previous:{total:1000,hall:600,delivery:400},previous_has_data:true},
      {label:'11:00',total:0,hall:0,delivery:0,has_data:false,previous:{total:800,hall:400,delivery:400},previous_has_data:true}
    ]}
  }}}));
  await page.reload();
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  await page.locator('[data-v47-mode="interval"]').click();
  const downloadPromise=page.waitForEvent('download');
  await page.locator('#btn-export').click();
  const download=await downloadPromise;
  expect(download.suggestedFilename()).toBe('sales-overview.csv');
  const csv=await fs.readFile(await download.path(),'utf8');
  expect(csv).toContain('"Товарооборот"');
  expect(csv).toContain('"10:00";"1200";"700";"500";"";"";"1000";"600";"400"');
  expect(csv).toContain('"11:00";"";"";"";"";"";"800";"400";"400"');
});

test('KPI drill-down displays authorized restaurant values and restores focus',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{
    overview:{total_sales:1500,has_data:true,cutoff_hour:16,previous_metrics:{total_sales:1000,date_from:'2026-11-22',date_to:'2026-11-22'}},imports:[],
    executive_restaurants:[
      {key:'a',name:'Ресторан А',current:{sales:1500,checks:10},previous:{sales:1000,checks:8}},
      {key:'b',name:'Ресторан Б',current:null,previous:{sales:0,checks:0}}
    ]
  }}}));
  await page.reload();
  const button=page.getByRole('button',{name:'Товарооборот по ресторанам',exact:true});
  await expect(button).toBeVisible();
  await button.click();
  const dialog=page.getByRole('dialog',{name:'Товарооборот по ресторанам'});
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('До 16:00 МСК');
  const a=dialog.getByRole('row').filter({hasText:'Ресторан А'});
  await expect(a.locator('td').nth(0)).toContainText(/1\s?500/);
  await expect(a.locator('td').nth(2)).toContainText('500');
  const b=dialog.getByRole('row').filter({hasText:'Ресторан Б'});
  await expect(b.locator('td').nth(0)).toHaveText('—');
  await expect(b.locator('td').nth(2)).toHaveText('—');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(button).toBeFocused();
  await page.locator('#sales-sidebar [data-view="restaurants"]').click();
  await expect(page.locator('#period-select')).toBeVisible();
  await expect(page.locator('#restaurant-select')).toBeVisible();
});

test('Restaurant filters batch selections, preserve search and apply the exact selected scope',async ({page})=>{
  await openSales(page);
  const requests=[];
  await page.route('**/api/sales/restaurants',route=>route.fulfill({json:{success:true,data:[
    {key:'a',name:'Альфа'},{key:'b',name:'Бета'},{key:'c',name:'Гамма'}
  ]}}));
  await page.route('**/api/sales/dashboard',route=>{
    requests.push(route.request().postDataJSON());
    return route.fulfill({json:{success:true,data:{overview:{total_sales:100,has_data:true},imports:[]}}});
  });
  await page.reload();
  await expect(page.locator('.rest-restaurant-check')).toHaveCount(3);
  // The restaurant list is populated before the initial dashboard request finishes.
  await expect(page.locator('.v47-overview')).toBeVisible();
  const count=()=>requests.length, initial=count();
  await page.locator('#v47-multi-select summary').click();
  const search=page.locator('#rest-search');
  await search.fill('Бета');
  await page.locator('.rest-restaurant-check[value="b"]').uncheck();
  await expect(search).toHaveValue('Бета');
  expect(count()).toBe(initial);
  await expect(page.locator('#exec-rest-count')).toHaveText('Выбрано 2 из 3');
  await search.clear();
  await page.locator('.rest-restaurant-check[value="c"]').uncheck();
  expect(count()).toBe(initial);
  await page.locator('#exec-rest-reset').click();
  await expect(page.locator('#exec-rest-count')).toHaveText('Выбрано 3 из 3');
  await page.locator('.rest-restaurant-check[value="b"]').uncheck();
  await page.locator('.rest-restaurant-check[value="c"]').uncheck();
  await page.locator('#exec-rest-apply').click();
  await expect.poll(()=>requests.at(-1)?.restaurant_keys).toEqual(['a']);
  await expect(page.locator('#exec-rest-count')).toHaveText('Выбрано 1 из 3');
  await expect(page.locator('#restaurant-select')).toHaveText(/Альфа/);
  expect(requests.at(-1)).toMatchObject({restaurant_key:'a'});
  await page.locator('#restaurant-select').click();
  await expect(page.locator('#exec-rest-apply')).toBeDisabled();
  await page.locator('.rest-restaurant-check[value="b"]').check();
  await page.locator('#exec-rest-apply').click();
  await expect.poll(()=>requests.at(-1)).toMatchObject({restaurant_key:null,restaurant_keys:['a','b']});
  await expect(page.locator('#restaurant-select')).toHaveText(/Выбрано: 2/);
  await page.locator('#restaurant-select').press('Enter');
  await expect(page.locator('.sales-picker-row button')).toHaveCount(0);
  await page.locator('.rest-restaurant-check[value="a"]').uncheck();
  await page.locator('.rest-restaurant-check[value="b"]').uncheck();
  await expect(page.locator('#exec-rest-apply')).toBeDisabled();
  await page.getByRole('checkbox',{name:'Гамма',exact:true}).check();
  await page.locator('#exec-rest-apply').click();
  await expect.poll(()=>requests.at(-1)).toMatchObject({restaurant_key:'c',restaurant_keys:['c']});
  await expect(page.locator('#restaurant-select')).toHaveText(/Гамма/);
  await page.locator('#restaurant-select').click();
  await page.locator('#rest-all').check();
  await page.locator('#exec-rest-apply').click();
  await expect.poll(()=>requests.at(-1)).toMatchObject({restaurant_key:null,restaurant_keys:null});
  await expect(page.locator('#restaurant-select')).toHaveText(/Все рестораны/);
  await expect(page.locator('#sales-restaurant-field summary')).toHaveCount(1);
  await expect(page.locator('#sales-restaurant-field select')).toHaveCount(0);
});

test('Channel filter reloads authorized analytics and does not change full daily plans', async ({page})=>{
  await openSales(page);
  const requests=[];
  await page.route('**/api/sales/dashboard',route=>{
    const params=route.request().postDataJSON();requests.push(params);
    return route.fulfill({json:{success:true,data:{overview:{channel:params.channel,total_sales:params.channel==='delivery'?200:1000,has_data:true},imports:[]}}});
  });
  const channel=page.locator('#sales-channel-select');
  const channelMenu=page.locator('#sales-channel-field .sales-choice-filter');
  await channelMenu.locator('summary').click();
  await channelMenu.getByRole('button',{name:'Доставка',exact:true}).click();
  await expect.poll(()=>requests.at(-1)?.channel).toBe('delivery');
  await expect(page.locator('[data-executive-card="sales"] strong')).toHaveText(/200/);
  await page.locator('#sales-sidebar [data-view="restaurants"]').click();
  await expect(channel).toBeVisible();
  await expect(channel).toHaveValue('delivery');
  await page.locator('#sales-sidebar [data-view="plans"]').click();
  await expect(channel).toBeHidden();
  await page.locator('#sales-sidebar [data-view="overview"]').click();
  await expect(channel).toHaveValue('delivery');
  await expect(page.locator('[data-executive-card="sales"] strong')).toHaveText(/200/);
});

test('Cumulative chart uses uploaded intervals, preserves gaps and exports matching values',async ({page})=>{
  const fs=require('node:fs/promises');
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{total_sales:1500,has_data:true},imports:[],turnover_chart:{granularity:'hour',previous_has_data:true,points:[
    {label:'10:00',total:1200,hall:700,delivery:500,has_data:true,previous:{total:1000,hall:600,delivery:400},previous_has_data:true},
    {label:'11:00',total:0,hall:0,delivery:0,has_data:false,previous:{total:800,hall:400,delivery:400},previous_has_data:true},
    {label:'12:00',total:300,hall:200,delivery:100,has_data:true,previous:{total:200,hall:100,delivery:100},previous_has_data:true}
  ]}}}}));
  await page.reload();
  const mode=page.locator('#exec-chart-mode'),canvas=page.locator('#sales-turnover-chart'),reading=page.locator('#executive-chart-reading');
  await page.locator('[data-v47-mode="cumulative"]').click();
  await page.locator('[data-sales-chart-series="previous"]').check();
  await canvas.focus();
  await canvas.press('End');
  await expect(reading).toContainText(/1\s?500/);
  await expect(reading).toContainText(/2\s?000/);
  await canvas.press('ArrowLeft');
  await expect(reading).toContainText('Нет данных');
  await expect(reading).toContainText(/1\s?800/);
  const event=page.waitForEvent('download');
  await page.locator('#btn-export').click();
  const file=await event;
  const csv=await fs.readFile(await file.path(),'utf8');
  expect(csv).toContain('"12:00";"1500";"900";"600";"";"";"2000";"1100";"900"');
  expect(csv).toContain('"11:00";"";"";"";"";"";"1800";"1000";"800"');
  await page.locator('[data-v47-mode="interval"]').click();
  await canvas.focus();
  await canvas.press('End');
  await expect(reading).toContainText('300');
});

test('Discount detail compares gross discount shares without fabricating missing data',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{total_sales:1000,discounts:100,has_data:true},imports:[],executive_restaurants:[
    {key:'a',name:'Альфа',current:{discounts:100,discount_share:10},previous:{discounts:50,discount_share:5}},
    {key:'b',name:'Бета',current:{discounts:null,discount_share:null},previous:null}
  ]}}}));
  await page.reload();
  await page.getByRole('button',{name:'Скидки по ресторанам',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Скидки по ресторанам'});
  const a=dialog.getByRole('row').filter({hasText:'Альфа'});
  await expect(a.locator('td').nth(3)).toHaveText('10.0%');
  await expect(a.locator('td').nth(4)).toHaveText('5.0%');
  await expect(a.locator('td').nth(5)).toHaveText('+5.0');
  await expect(dialog.getByRole('row').filter({hasText:'Бета'}).locator('td').nth(3)).toHaveText('—');
});

test('Territory filter intersects restaurant selection and groups authorized analytics',async ({page})=>{
  await openSales(page);
  const requests=[];
  const restaurants=[
    {key:'a',name:'Альфа',territory_manager_id:'10',territory_manager_name:'Территория А'},
    {key:'b',name:'Бета',territory_manager_id:'20',territory_manager_name:'Территория Б'},
    {key:'c',name:'Гамма',territory_manager_id:'10',territory_manager_name:'Территория А'}
  ];
  await page.route('**/api/sales/restaurants',route=>route.fulfill({json:{success:true,data:restaurants}}));
  await page.route('**/api/sales/dashboard',route=>{
    const params=route.request().postDataJSON();requests.push(params);
    const rows=restaurants.filter(r=>!params.restaurant_keys||params.restaurant_keys.includes(r.key)).map(r=>({key:r.key,name:r.name,current:{sales:100,checks:1,avg_check:100,discounts:0},previous:{sales:80,checks:1,avg_check:80,discounts:0}}));
    return route.fulfill({json:{success:true,data:{overview:{total_sales:rows.length*100,has_data:true},imports:[],executive_restaurants:rows}}});
  });
  await page.reload();
  const territory=page.locator('#sales-territory-select');
  const territoryMenu=page.locator('#sales-territory-field .sales-choice-filter');
  await territoryMenu.locator('summary').click();
  await territoryMenu.getByRole('button',{name:'Территория А',exact:true}).click();
  await expect.poll(()=>requests.at(-1)?.restaurant_keys).toEqual(['a','c']);
  await expect(page.locator('.rest-restaurant-check')).toHaveCount(2);
  await page.locator('#v47-multi-select summary').click();
  await page.locator('.rest-restaurant-check[value="c"]').uncheck();
  await page.locator('#exec-rest-apply').click();
  await expect.poll(()=>requests.at(-1)?.restaurant_keys).toEqual(['a']);
  await page.locator('#sales-sidebar [data-view="restaurants"]').click();
  const summary=page.locator('.executive-territory-summary');
  await expect(summary).toContainText('Территория А');
  await expect(summary).not.toContainText('Территория Б');
  await territory.selectOption('all');
  await expect.poll(()=>requests.at(-1)?.restaurant_keys).toBeNull();
  await expect(summary).toContainText('Территория Б');
});

test('Deviation queue flags each declining channel and remembers reviews within the session',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{channel:'all'},imports:[],executive_restaurants:[
    {key:'a',name:'Альфа',current:{sales:700,hall:400,delivery:300},previous:{sales:1000,hall:600,delivery:400}},
    {key:'b',name:'Бета',current:null,previous:{sales:1000,hall:600,delivery:400}}
  ]}}}));
  await openAnalyticsReport(page,'deviations');
  const result=page.locator('#exec-analytics-result'),metrics=page.locator('.executive-section-metrics');
  await expect(result.locator('tbody tr')).toHaveCount(3);
  await expect(result).not.toContainText('Бета');
  await expect(metrics).toContainText('Отклонений');
  const first=result.getByRole('row').filter({hasText:'Общий ТО'});
  await first.getByRole('button',{name:'Отметить',exact:true}).click();
  await expect(first).toContainText('Проверено');
  await expect(first.getByRole('button')).toHaveAttribute('aria-pressed','true');
  await page.locator('#exec-threshold').selectOption('15');
  await expect(first).toContainText('Проверено');
  await first.getByRole('button',{name:'Отменить отметку'}).click();
  await expect(first).toContainText('Требует внимания');
  await openAnalyticsReport(page,'factors');
  await expect(metrics).toContainText('Эффект чеков');
  await expect(metrics.locator('article').first().locator('strong')).toHaveText('—');
});


test('Approved V4.7 overview restores four widgets, default card order and clickable ranking',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{total_sales:1500,has_data:true,previous_metrics:{total_sales:1200,hall_sales:800,delivery_sales:400}},by_order_type:[{type:'Зал',sales:1000},{type:'Доставка',sales:500}],imports:[],executive_restaurants:[{key:'a',name:'Альфа',current:{sales:1000},previous:{sales:800}},{key:'b',name:'Бета',current:{sales:500},previous:{sales:400}}]}}}));
  await page.reload();
  await expect(page.getByRole('heading',{name:'Обзор продаж',exact:true})).toBeVisible();
  await expect(page.locator('.sales-v2-kpis article')).toHaveCount(6);
  expect(await page.locator('.sales-v2-kpis article').evaluateAll(nodes=>nodes.map(n=>n.dataset.executiveCard))).toEqual(['sales','hall','delivery','checks','average','discounts']);
  expect(await page.locator('.sales-chart-filter-layout > [data-widget]').evaluateAll(nodes=>nodes.map(n=>n.dataset.widget))).toEqual(['trend','structure','ranking','insights']);
  await expect(page.locator('#exec-chart-mode')).toHaveValue('cumulative');
  await expect(page.locator('.v47-structure')).toContainText('66.7%');
  await expect(page.locator('.v47-insights')).toContainText('Положительная динамика');
  await page.locator('[data-v47-sort="sales"]').click();
  await expect(page.locator('#v47-ranking-body tr').first()).toContainText('Бета');
  await page.getByRole('button',{name:'01 Бета'}).click();
  await expect(page.getByRole('dialog',{name:'Бета',exact:true})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog',{name:'Бета',exact:true})).toHaveCount(0);
});

test('V4.7 widgets can be rearranged, resized and hidden independently in a saved workspace',async ({page})=>{
  await openSales(page);
  await page.getByRole('button',{name:'Настроить дашборд',exact:true}).click();
  const options=page.locator('.executive-layout-options');
  await options.getByRole('button',{name:'Выше: Структура продаж',exact:true}).click();
  await options.getByRole('button',{name:'На всю ширину: Структура продаж',exact:true}).click();
  await options.getByRole('checkbox',{name:'WOKKER Insights',exact:true}).uncheck();
  await options.getByRole('checkbox',{name:'Компактная плотность',exact:true}).check();
  await page.getByRole('button',{name:'Готово',exact:true}).click();
  const layout=page.locator('.sales-chart-filter-layout');
  await expect(layout.locator('[data-widget]').first()).toHaveAttribute('data-widget','structure');
  await expect(layout.locator('[data-widget="structure"]')).toHaveClass(/v47-wide/);
  await expect(layout.locator('[data-widget="insights"]')).toBeHidden();
  await expect(page.locator('.v47-overview')).toHaveClass(/v47-compact/);
  await page.reload();
  await expect(layout.locator('[data-widget]').first()).toHaveAttribute('data-widget','structure');
  await expect(layout.locator('[data-widget="insights"]')).toBeHidden();
});
test('V4.7 chart zoom shows only the selected interval range and resets',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{total_sales:1500,has_data:true},imports:[],turnover_chart:{granularity:'hour',previous_has_data:true,points:Array.from({length:6},(_,i)=>({label:(10+i)+':00',total:250,has_data:true,previous:{total:200},previous_has_data:true}))}}}}));
  await page.reload();
  const slider=page.locator('#v47-chart-zoom'),canvas=page.locator('#sales-turnover-chart'),reading=page.locator('#executive-chart-reading');
  await slider.fill('2');
  await canvas.focus();await canvas.press('Home');
  await expect(reading).toContainText('12:00');
  await expect(reading).toContainText('750');
  await page.locator('#v47-chart-reset').click();
  await canvas.focus();await canvas.press('Home');
  await expect(reading).toContainText('10:00');
});

test('V4.7 chart switches to real receipts and discounts without fabricating unavailable intervals',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{total_sales:1500,has_data:true,has_iiko_revenue:true,checks:null,avg_check:null,discounts:null},imports:[],turnover_chart:{granularity:'hour',previous_has_data:true,points:[
    {label:'10:00',total:1000,checks:8,discounts:0,has_data:true,previous:{total:800,checks:6,discounts:25},previous_has_data:true},
    {label:'11:00',total:500,checks:null,discounts:null,has_data:true,previous:{total:400,checks:4,discounts:20},previous_has_data:true}
  ]}}}}));
  await page.reload();
  for(const name of ['checks','average','discounts']){
    await expect(page.locator('[data-executive-card="'+name+'"] > strong')).toHaveText('Нет данных');
  }
  const metric=page.locator('#v47-chart-metric'),canvas=page.locator('#sales-turnover-chart'),reading=page.locator('#executive-chart-reading');
  await page.locator('[data-v47-metric="checks"]').click();
  await canvas.focus();await canvas.press('Home');
  await expect(reading).toContainText('Чеки: 8');
  await expect(reading).toContainText('Сравнение · Чеки: 6');
  await canvas.press('End');
  await expect(reading).toContainText('Нет данных');
  await page.locator('[data-v47-metric="discounts"]').click();
  await canvas.focus();await canvas.press('Home');
  await expect(reading).toContainText(/Скидки: 0/);
  await expect(reading).toContainText(/Сравнение · Скидки: 25/);
});

test('V4.7 title controls, single restaurant filter and Moscow cutoff stay visible and consistent',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{total_sales:1500,has_data:true,cutoff_hour:16},imports:[],turnover_chart:{granularity:'hour',cutoff_hour:16,previous_has_data:true,points:Array.from({length:24},(_,i)=>({label:String(i).padStart(2,'0')+':00',total:i>=10&&i<16?250:0,has_data:i>=10&&i<16,previous:{total:i>=10&&i<16?200:0},previous_has_data:i>=10&&i<16}))}}}}));
  await page.reload();
  await expect(page.locator('#restaurant-select')).toBeVisible();
  await expect(page.locator('.v47-page-actions #executive-customize')).toBeVisible();
  await expect(page.locator('.v47-page-actions #executive-profile-select')).toBeVisible();
  const canvas=page.locator('#sales-turnover-chart'),reading=page.locator('#executive-chart-reading');
  await canvas.focus();await canvas.press('End');
  await expect(reading).toContainText('15:00');
  await expect(reading).toContainText(/1\s?500/);
  await canvas.press('Home');await expect(reading).toContainText('10:00');
  await page.locator('[data-sales-chart-series="total"]').uncheck();
  await expect(reading).toHaveText('Выберите показатель графика.');
  await page.locator('[data-sales-chart-series="total"]').check();
  await expect(reading).toContainText('15:00');
});

test('V4.7 channel cards show scoped receipts and average checks without inventing unknown values',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{channel:'all'},imports:[],executive_restaurants:[
    {key:'a',name:'Альфа',current:{sales:1000,hall:800,delivery:200,other:0,hall_checks:8,delivery_checks:null},previous:{sales:800,hall:500,delivery:300,other:0,hall_checks:5,delivery_checks:3}}
  ]}}}));
  await openAnalyticsReport(page,'channels');
  const hall=page.locator('.v47-channel-card').filter({has:page.getByRole('heading',{name:'Зал',exact:true})});
  const delivery=page.locator('.v47-channel-card').filter({has:page.getByRole('heading',{name:'Доставка',exact:true})});
  await expect(hall.locator('.v47-channel-mini strong').nth(0)).toHaveText('8');
  await expect(hall.locator('.v47-channel-mini strong').nth(1)).toContainText('100');
  await expect(delivery.locator('.v47-channel-mini strong').nth(0)).toHaveText('—');
  await expect(delivery.locator('.v47-channel-mini strong').nth(1)).toHaveText('—');
  await expect(page.locator('#exec-analytics-result')).toContainText('Доставка ↓ / зал ↑');
});

test('channel cards label confirmed checks as partial without a fabricated average',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{channel:'all'},imports:[],executive_restaurants:[
    {key:'a',name:'Альфа',current:{sales:700,hall:700,hall_checks:7,hall_has_activity:true}},
    {key:'b',name:'Бета',current:{sales:200,hall:200,hall_checks:null,hall_has_activity:true}},
  ]}}}));
  await openAnalyticsReport(page,'channels');
  const hall=page.locator('.v47-channel-card').filter({has:page.getByRole('heading',{name:'Зал',exact:true})});
  await expect(hall.locator('.v47-channel-mini strong').nth(0)).toHaveText('—');
  await expect(hall.locator('.v47-channel-mini strong').nth(1)).toHaveText('—');
  await expect(hall.getByText('Подтверждено 7 шт. · 1 из 2 точек с активностью',{exact:true})).toBeVisible();
});

test('channel card cannot call absent activity at an incomplete point a confirmed zero',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{channel:'all'},imports:[],executive_restaurants:[
    {key:'a',name:'Альфа',current:{sales:700,hall:700,hall_checks:7,hall_has_activity:true}},
    {key:'b',name:'Бета',current:{sales:200,hall:0,hall_checks:null,iiko_check_coverage_incomplete:true}},
  ]}}}));
  await openAnalyticsReport(page,'channels');
  const hall=page.locator('.v47-channel-card').filter({has:page.getByRole('heading',{name:'Зал',exact:true})});
  await expect(hall.locator('.v47-channel-mini strong').nth(0)).toHaveText('—');
  await expect(hall.locator('.v47-channel-mini strong').nth(1)).toHaveText('—');
  await expect(hall.getByText('Подтверждено 7 шт. · 1 из 1 точек с активностью · ещё 1 точка без полной сверки канала',{exact:true})).toBeVisible();
});

test('Management pages expose only relevant filters',async ({page})=>{
  await openSales(page);
  const requests=[];
  await page.route('**/api/sales/dashboard',route=>{requests.push(route.request().postDataJSON());return route.fulfill({json:{success:true,data:{overview:{total_sales:0,has_data:false},imports:[]}}});});
  await page.locator('#sales-sidebar [data-view="reports"]').click();
  await expect(page.locator('#v47-page-title')).toHaveText('Отчёты');
  await expect(page.locator('#sales-topbar-filters')).toBeHidden();
  await expect(page.locator('#sales-sidebar [data-view="imports"]')).toHaveCount(0);
  await page.locator('#sales-sidebar [data-view="overview"]').click();
  await expect(page.locator('#restaurant-select')).toBeVisible();
  await expect(page.locator('#v47-page-title')).toHaveText('Обзор продаж');
});


test('V4.7 report catalog keeps responsive cards and independent accessible actions', async ({page}) => {
  await page.setViewportSize({width:1440,height:900});
  await openSales(page);
  await page.locator('#sales-sidebar [data-view="reports"]').click();
  const catalog=page.locator('.sales-report-hub');
  const cards=catalog.locator('.executive-report-row');
  await expect(cards).toHaveCount(8);
  for (const [width,columns] of [[1440,3],[900,2],[390,1]]) {
    await page.setViewportSize({width,height:900});
    await expect(catalog).toBeVisible();
    await expect.poll(async()=>catalog.evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(columns);
    await expect(catalog.locator('.sales-report-catalog-header')).toBeHidden();
    for (const card of await cards.all()) {
      await expect(card.locator('.sales-report-description')).toBeVisible();
      await expect(card.locator('.sales-report-catalog-row')).toBeVisible();
      await expect(card.locator('.executive-report-star')).toBeVisible();
      const bounds=await card.boundingBox();
      expect(bounds.x).toBeGreaterThanOrEqual(-1);
      expect(bounds.x+bounds.width).toBeLessThanOrEqual(width+1);
    }
    const positions=await catalog.locator('.sales-report-group').evaluateAll(nodes=>nodes.map(el=>({x:el.getBoundingClientRect().x,y:el.getBoundingClientRect().y})));
    for(let i=1;i<columns;i++){
      expect(Math.abs(positions[i].y-positions[0].y)).toBeLessThan(2);
      expect(positions[i].x).toBeGreaterThan(positions[i-1].x);
    }
    if(columns<positions.length)expect(positions[columns].y).toBeGreaterThan(positions[0].y);
  }
  const turnoverReport=cards.filter({has:page.locator('[data-report-index="1"]')});
  const favorite=turnoverReport.locator('.executive-report-star');
  await favorite.focus();
  await favorite.press('Enter');
  await expect(favorite).toHaveAttribute('aria-pressed','true');
  await expect(favorite).toBeFocused();
  await expect(favorite).toHaveCSS('background-color','rgb(255, 243, 217)');
  await expect(favorite).toHaveCSS('outline-style','solid');
  expect((await favorite.boundingBox()).height).toBeGreaterThanOrEqual(44);
  await expect(catalog).toBeVisible();
  await turnoverReport.locator('.sales-report-catalog-row').click();
  await expect(page.locator('#v47-page-title')).toHaveText('Товарооборот по ресторанам');
  await expect(page.locator('#turnover-from')).toBeVisible();
  await expect(page.locator('#turnover-to')).toBeVisible();
  await page.locator('#turnover-back').click();
  await expect(favorite).toHaveAttribute('aria-pressed','true');
});


test('SSSG and SSTG use paired weighted totals and preserve missing metrics',async ({page})=>{
  await openSales(page);
  const metric=(sales,checks)=>({sales,checks});
  const restaurant=(key,name,total,hall,delivery)=>({key,name,territory_manager_id:'2',territory_manager_name:'Территория А',metrics:total?{total,hall,delivery}:null});
  const current=[
    restaurant('a','Альфа',metric(1000,10),metric(800,8),metric(200,2)),
    restaurant('b','Бета',metric(900,null),metric(600,6),metric(300,null)),
    restaurant('c','Гамма',metric(500,5),metric(500,5),metric(0,0)),
    restaurant('d','Дельта',metric(100,1),metric(100,1),metric(0,0))
  ];
  const prior=[
    restaurant('a','Альфа',metric(500,5),metric(400,4),metric(100,1)),
    restaurant('b','Бета',metric(1000,10),metric(800,8),metric(200,2)),
    restaurant('c','Гамма',null,null,null),
    restaurant('d','Дельта',metric(0,0),metric(0,0),metric(0,0))
  ];
  await page.route('**/api/sales/order-type-report',route=>{
    const {date_from}=route.request().postDataJSON();
    return route.fulfill({json:{success:true,data:date_from==='2026-11-21'?prior:current}});
  });
  await page.locator('#sales-sidebar [data-view="reports"]').click();
  await page.locator('.sales-report-catalog-row').filter({hasText:'SSSG и SSTG'}).click();
  await page.locator('#growth-mode').selectOption('custom');
  await page.locator('#growth-from').fill('2026-11-28');
  await page.locator('#growth-to').fill('2026-11-28');
  await page.locator('#growth-prior-from').fill('2026-11-21');
  await page.locator('#growth-prior-to').fill('2026-11-21');
  await page.locator('#growth-load').click();
  const result=page.locator('#growth-result');
  const row=name=>result.locator('tbody tr').filter({has:page.getByRole('rowheader',{name,exact:true})});
  await expect(row('Альфа').locator('td')).toHaveText(['+100%','+100%','+100%','+100%','+100%','+100%']);
  await expect(row('Бета').locator('td')).toHaveText(['-10%','—','-25%','-25%','+50%','—']);
  await expect(row('Гамма').locator('td')).toHaveText(Array(6).fill('—'));
  await expect(row('Дельта').locator('td')).toHaveText(Array(6).fill('—'));
  const company=row('Итого компания (доступные рестораны)').locator('td');
  // 2000 / 1500 (not a mean of restaurant percentages).
  await expect(company.nth(0)).toHaveText('+33,3%');
  // Only restaurants with check counts in both periods contribute to SSTG.
  await expect(company.nth(1)).toHaveText('+120%');
  await expect(result).toContainText('Сопоставимые рестораны: 3/4');
  await page.locator('#growth-prior-to').fill('2026-11-22');
  await page.locator('#growth-load').click();
  await expect(result).toHaveText('Выберите периоды одинаковой продолжительности');
});


test('V4.7 prioritizes the restaurant passport',async ({page})=>{
  await openSales(page);
  await page.locator('#sales-sidebar [data-view="restaurants"]').click();
  const content=page.locator('#sales-page-content');
  const metrics=content.locator('.executive-section-metrics');
  const passport=content.locator('.v47-analytics-panel');
  const chart=content.locator('.v47-analytics-visual');
  const summary=content.locator('.executive-territory-summary');
  const compare=content.locator('.v47-restaurant-compare');
  for(const item of [metrics,passport,chart,summary,compare])await expect(item).toBeVisible();
  expect(await content.locator(':scope > section').evaluateAll(nodes=>nodes.map(el=>el.className))).toEqual([
    expect.stringContaining('executive-section-metrics'),
    expect.stringContaining('v47-analytics-panel'),
    expect.stringContaining('v47-analytics-visual'),
    expect.stringContaining('executive-territory-summary'),
    expect.stringContaining('v47-restaurant-compare')
  ]);

});


test('V4.7 factor and channel pages prioritize their analytical tables',async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{channel:'all'},imports:[],executive_restaurants:[
    {key:'a',name:'Альфа',territory_manager_name:'Территория А',current:{sales:1200,checks:12,avg_check:100,hall:800,delivery:400},previous:{sales:800,checks:10,avg_check:80,hall:300,delivery:500}}
  ]}}}));
  const content=page.locator('#sales-page-content');
  await openAnalyticsReport(page,'factors');
  await expect(content.locator('.v47-analytics-visual + .v47-analytics-panel')).toBeVisible();
  await expect(content.locator('.v47-analytics-panel + .executive-territory-summary')).toBeVisible();
  const result=page.locator('#exec-analytics-result');
  await expect(result.locator('thead th')).toHaveText(['Ресторан','Δ ТО, %','Δ чеков, %','Δ ср. чека, %','Эффект чеков, ₽','Эффект ср. чека, ₽','Итого Δ, ₽']);
  const cells=result.locator('tbody td');
  await expect(cells.nth(0)).toHaveText('+50.0%');
  await expect(cells.nth(1)).toHaveText('+20.0%');
  await expect(cells.nth(2)).toHaveText('+25.0%');
  await expect(cells.nth(3)).toContainText('160');
  await expect(cells.nth(4)).toContainText('240');
  await expect(cells.nth(5)).toContainText('400');
  await openAnalyticsReport(page,'channels');
  await expect(content.locator('.v47-channel-summary')).toBeVisible();
  await expect(content.locator('.v47-analytics-panel + .executive-territory-summary')).toBeVisible();
  await expect(result).toContainText('Доставка ↓ / зал ↑');
  await openAnalyticsReport(page,'deviations');
  await expect(result).toContainText('Территория А');
  await expect(result).toContainText('Доставка');
});


test('V4.7 analytics share the reference filter surface and section headings',async ({page})=>{
  await openSales(page);
  const title=page.locator('#v47-page-title');
  const toolbar=page.locator('#sales-topbar-filters');
  for(const [section,name] of [['restaurants','Паспорт эффективности'],['plans','Выполнение плана'],['factors','Факторы изменения ТО'],['channels','Эффективность каналов'],['deviations','Контроль отклонений']]){
    if(['factors','channels','deviations'].includes(section))await openAnalyticsReport(page,section);
    else await page.locator('#sales-sidebar [data-view="'+section+'"]').click();
    await expect(title).toHaveText(name);
    await expect(toolbar).toHaveCSS('background-color','rgb(255, 255, 255)');
    await expect(toolbar).toHaveCSS('border-radius','12px');
    // Chromium versions serialize the same start alignment differently.
    await expect(toolbar).toHaveCSS('flex-direction','row');
    await expect(toolbar).toHaveCSS('justify-content',/^(flex|flow)-start$/);
    await expect(page.locator('#period-select')).toBeVisible();
    await expect(page.locator('#restaurant-select')).toBeVisible();
    await expect(page.locator('#sales-territory-select')).toBeVisible();
    if(section==='plans')await expect(page.locator('#sales-channel-select')).toBeHidden();
    else await expect(page.locator('#sales-channel-select')).toBeVisible();
  }
});


test('V4.7 passport groups restaurants by territory and calculates weighted totals',async ({page})=>{
  await openSales(page);
  const restaurant=(key,name,id,territory,current,previous)=>({key,name,territory_manager_id:id,territory_manager_name:territory,current,previous});
  const m=(sales,checks)=>({sales,checks,avg_check:sales/checks});
  const rows=[
    restaurant('a','Альфа','1','Север',m(1000,10),m(600,6)),
    restaurant('b','Бета','1','Север',m(500,2),m(400,4)),
    restaurant('c','Гамма','2','Юг',m(500,8),m(500,10))
  ];
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{overview:{channel:'all'},imports:[],executive_restaurants:rows}}}));
  await page.locator('#sales-sidebar [data-view="restaurants"]').click();
  const result=page.locator('#exec-analytics-result');
  await expect(result.locator('.v47-passport-group')).toHaveText(['Север · 2','Юг · 1']);
  const totals=result.locator('.v47-passport-total');
  await expect(totals).toHaveCount(3);
  await expect(totals.first().locator('td').nth(0)).toContainText(/2\s?000/);
  await expect(totals.first().locator('td').nth(1)).toHaveText('20');
  await expect(totals.first().locator('td').nth(2)).toContainText('100');
  await expect(totals.nth(1).locator('td').nth(2)).toContainText('125');
  await expect(totals.nth(1).locator('td').nth(5)).toHaveText('75.0%');
  await expect(result.locator('.v47-passport-link')).toHaveCount(3);
  await result.getByRole('button',{name:'Бета →',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'Бета',exact:true})).toBeVisible();
  await page.keyboard.press('Escape');
  await page.locator('#exec-rest-search').fill('Гамма');
  await expect(result.locator('.v47-passport-group')).toHaveText(['Юг · 1']);
  await expect(result.locator('.v47-passport-link')).toHaveCount(1);
  await expect(totals.first().locator('td').nth(5)).toHaveText('100.0%');
});

test('Saved OLAP reports list names only after an authorized click', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  let superadmin=false, called=0;
  await page.route('**/api/sales/**', async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/sales/me')return route.fulfill({json:{full_name:'Тест',can_check_iiko:superadmin}});
    if(path==='/api/sales/iiko/saved-olap'){
      called++;
      expect(route.request().method()).toBe('POST');
      expect(route.request().postDataJSON()).toEqual({});
      return route.fulfill({json:{success:true,count:2,names:['Беляево','<b>Шаблон</b>']}});
    }
    const data=path==='/api/sales/dashboard'?{overview:{},imports:[]}:path==='/api/sales/order-type-settings'?{}:[];
    return route.fulfill({json:{success:true,data}});
  });
  const settings=page.locator('#sales-sidebar [data-view="settings"]');
  const section=page.getByText('Сохранённые OLAP-отчёты',{exact:true});
  await page.goto('/sales.html');
  await settings.click();
  await expect(page.locator('#sales-settings-payments > summary')).toBeVisible();
  await expect(section).toHaveCount(0);
  superadmin=true;
  await page.reload();
  await settings.click();
  await page.locator('#sales-settings-iiko > summary').click();
  await section.click();
  expect(called).toBe(0);
  await page.getByRole('button',{name:'Показать сохранённые отчёты'}).click();
  const list=page.locator('#sales-iiko-saved-olap-list');
  await expect(list.getByRole('listitem')).toHaveText(['Беляево','<b>Шаблон</b>']);
  await expect(list.locator('b')).toHaveCount(0);
  expect(called).toBe(1);
});

test('Direct iiko payment preview renders the payment label and opening hour without importing', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  let called=0;
  await page.route('**/api/sales/**', async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/sales/me')return route.fulfill({json:{full_name:'Тест',can_check_iiko:true}});
    if(path==='/api/sales/iiko/source-preview'){
      called++;
      expect(route.request().postDataJSON()).toEqual({day:'2026-12-02',name:'Беляево',code:'БЛ',breakdown:true});
      return route.fulfill({json:{success:true,day:'2026-12-02',revenue:'81941',
        rows:[{hour:9,payment_method:'Карта <b>тест</b>',revenue:'81941'}]}});
    }
    const data=path==='/api/sales/dashboard'?{overview:{},imports:[]}:path==='/api/sales/order-type-settings'?{}:[];
    return route.fulfill({json:{success:true,data}});
  });
  await page.goto('/sales.html');
  await page.locator('#sales-sidebar [data-view="settings"]').click();
  await page.locator('#sales-settings-iiko > summary').click();
  await page.getByText('Проверить выручку одной точки',{exact:true}).click();
  const form=page.locator('#sales-iiko-source-preview');
  await form.getByLabel('Название').fill('Беляево');
  await form.getByLabel('Код').fill('БЛ');
  await form.getByLabel('Закрытый день').fill('2026-12-02');
  expect(called).toBe(0);
  await form.getByRole('button',{name:'Показать по часам и оплатам'}).click();
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Данные Sales не изменились.');
  await expect(form.getByRole('cell',{name:'09:00'})).toBeVisible();
  await expect(form.getByRole('cell',{name:'Карта <b>тест</b>',exact:true})).toBeVisible();
  await expect(form.locator('tbody b')).toHaveCount(0);
  expect(called).toBe(1);
});


test('Sales checks a saved restaurant card without re-entering the iiko name or code', async ({page})=>{
  await page.clock.setFixedTime(new Date('2026-12-04T15:00:00Z'));
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  let received;
  await page.route('**/api/sales/**', async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/sales/me')return route.fulfill({json:{full_name:'Тест',can_check_iiko:true}});
    if(path==='/api/sales/iiko/configured-restaurants')return route.fulfill({json:{restaurants:[{key:'a',name:'Беляево'}]}});
    if(path==='/api/sales/iiko/source-preview'){
      received=route.request().postDataJSON();
      if(received.receipt_channel_checks)return route.fulfill({json:{success:true,day:received.day,receipt_channel_checks:{
        channel_checks:'matched',verified_checks:93,verified_payment_rows:21}}});
      if(received.receipt_order_evidence)return route.fulfill({json:{success:true,restaurant_name:'Беляево',day:received.day,receipt_order_evidence:{
        state:'reconciled',covered_hours:2,independent_checks:5,order_groups:3,
        confirmed_channels:{'Зал':3,'Доставка':1,'Приложение':0,'Киоск':0},
        unresolved:{returns_or_deleted:0,negative_amount:0,missing_mapping:0,multiple_channels:1},
        same_channel_multiple_payment_checks:2,order_payment_group_checks:7,
        stored_comparison:{state:'compared',covered_hours:1,observed_hours:2,confirmed_checks:1}}}});
      if(received.receipt_evidence)return route.fulfill({json:{success:true,restaurant_name:'Беляево',day:received.day,receipt_attribution:{
        receipt_overlap:'baseline_mismatch',receipt_evidence:{state:'partial',covered_hours:1,observed_hours:2,
          day_unique_receipts:null,covered_receipts:3,covered_turnover:'150.00',overlap_in_covered_hours:1,
          channels_in_covered_hours:{'Зал':2,'Доставка':0,'Приложение':0,'Киоск':0},
          unknown_in_covered_hours:{missing_mapping:1,multiple_channels:0}},web_filter_check:{state:'fields_unavailable'}}}});
      if(received.receipt_attribution)return route.fulfill({json:{success:true,day:received.day,receipt_attribution:{
        receipt_overlap:'identity_unavailable',order_source:'verified_coverage',
        hourly_receipt_total:55,source_unknown_receipts:7}}});
      if(received.receipt_import)return route.fulfill({json:{success:true,day:received.day,receipt_import:{
        enabled:true,result:'matched',channel_checks:'matched',
        channel_checks_by_day:{'2026-12-03':'matched','2026-12-04':'hourly_check_mismatch'},
        days:{'2026-12-04':{revenue_hours:10,metrics_hours:10,
          missing_hours:0,extra_hours:0,different_turnover_hours:0}}}}});
      if(received.receipt_metrics)return route.fulfill({json:{success:true,day:received.day,
        receipt_metrics:{revenue:'81.41',checks:1,discount:'3.50'},
        excel_reference:{revenue:'81.41',checks:2,discount:'3.50'}}});
      return route.fulfill({json:{success:true,day:received.day,restaurant_name:'Беляево',revenue:'81.41',
        excel_comparison:{status:'matched',excel_revenue:'81.41',different_groups:0,ignored_zero_rows:1},
        rows:[{hour:10,payment_method:'Карта',revenue:'81.41'},{hour:13,payment_method:'Без оплаты',revenue:'0.00'}]}});
    }
    return route.fulfill({json:{success:true,data:path==='/api/sales/order-type-settings'?{}:[]}});
  });
  await page.goto('/sales.html');
  await page.locator('#sales-sidebar [data-view="settings"]').click();
  await page.locator('#sales-settings-iiko > summary').click();
  await page.getByText('Проверить выручку одной точки',{exact:true}).click();
  const form=page.locator('#sales-iiko-source-preview');
  await form.getByLabel('Название').fill('Не отправлять');
  await form.getByLabel('Код').fill('XX');
  await form.getByLabel('Ресторан из карточки').selectOption({label:'Беляево'});
  await expect(form.getByLabel('Код')).toBeHidden();
  await form.getByLabel('Закрытый день').fill('2026-12-02');
  await form.getByRole('button',{name:'Показать по часам и оплатам'}).click();
  await expect(form).toContainText('Данные Sales не изменились.');
  await expect(form).not.toContainText('Excel');
  await expect(form.getByRole('caption')).toContainText('Беляево');
  await expect(form.getByRole('cell',{name:'Без оплаты',exact:true})).toBeVisible();
  expect(received).toEqual({restaurant_key:'a',day:'2026-12-02',breakdown:true});
  await form.getByRole('button',{name:'Проверить чеки и скидки'}).click();
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Уникальность чеков при смешанной оплате сверяется отдельно. Импорт не запускался.');
  await expect(form).toContainText('чеки 1');
  await expect(form.getByRole('table')).toHaveCount(0);
  expect(received).toEqual({restaurant_key:'a',day:'2026-12-02',receipt_metrics:true});
  await form.getByRole('button',{name:'Сверить чеки по каналам',exact:true}).click();
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Сверка прошла: чеков 93. Импорт не запускался.');
  await expect(form.getByRole('table')).toHaveCount(0);
  expect(received).toEqual({restaurant_key:'a',day:'2026-12-02',receipt_channel_checks:true});
  await form.getByLabel('Закрытый день').fill('');
  await form.getByRole('button',{name:'Проверить автоимпорт чеков за сегодня'}).click();
  await expect(form.locator('#sales-iiko-source-result')).toContainText('с разной выручкой 0. Разбивка за сегодня: число чеков по оплатам не сошлось с общим числом чеков по часам. Данные не записывались.');
  expect(received).toEqual({restaurant_key:'a',day:'2026-12-04',receipt_import:true});
  await form.getByRole('button',{name:'Проверить источники и пересечения чеков за сегодня'}).click();
  await expect(form.locator('#sales-iiko-source-result')).toContainText('iiko не подтвердил доступность идентификатора именно чека');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('из 55 чеков без однозначного источника 7');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Каналы WOKKER не назначались. Данные не записывались.');
  expect(received).toEqual({restaurant_key:'a',day:'2026-12-04',receipt_attribution:true});
  await form.getByLabel('Закрытый день').fill('2026-12-02');
  await form.getByRole('button',{name:'Сверить уникальные чеки за выбранный день'}).click();
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Подтверждено часов: 1 из 2.');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Полный итог не подтверждён.');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Касса 2');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Без правила оплаты: 1');
  expect(received).toEqual({restaurant_key:'a',day:'2026-12-02',receipt_evidence:true});
  await form.getByRole('button',{name:'Сверить чеки по заказам и оплатам (без записи)'}).click();
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Независимый счётчик iiko: 5; групп заказов: 3');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Касса 3, Доставка 1');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('смешанные каналы 1');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('В сохранённой разбивке на том же основании: 1');
  await expect(form.locator('#sales-iiko-source-result')).toContainText('Ничего не импортировано и не записано.');
  expect(received).toEqual({restaurant_key:'a',day:'2026-12-02',receipt_order_evidence:true});
});

test('Sales diagnostic labels the detailed measurement separately from its normal connection', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  let useProxy=false, calls=0;
  await page.route('**/api/sales/**', async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/sales/me')return route.fulfill({json:{full_name:'Тест',can_check_iiko:true}});
    if(path==='/api/sales/iiko/transport-check'){
      calls++;
      expect(route.request().postDataJSON()).toEqual({});
      return route.fulfill({json:useProxy?{success:true,mode:'shared_proxy',
        standard:{result:'http',status:407,elapsed_ms:100,timings_ms:{}},sales:null}:
        {success:true,mode:'direct',standard:{result:'timeout',phase:'tcp_connect',elapsed_ms:8000,timings_ms:{dns_lookup:80,tcp_connect:7920}},
          sales:{result:'timeout',phase:'connect',elapsed_ms:8000,timings_ms:{}}}});
    }
    const data=path==='/api/sales/dashboard'?{overview:{},imports:[]}:path==='/api/sales/order-type-settings'?{}:[];
    return route.fulfill({json:{success:true,data}});
  });
  await page.goto('/sales.html');
  await page.locator('#sales-sidebar [data-view="settings"]').click();
  await page.locator('#sales-settings-iiko > summary').click();
  await page.getByText('Диагностика соединения',{exact:true}).click();
  const button=page.getByRole('button',{name:'Сравнить соединения'});
  const result=page.locator('#sales-iiko-transport-status');
  expect(calls).toBe(0);
  await button.click();
  await expect(result).toContainText('Отдельный замер DNS/TCP/TLS: истекло время ожидания (TCP)');
  await expect(result).toContainText('Штатное подключение Sales: истекло время ожидания (соединение: DNS, TCP или TLS)');
  useProxy=true;
  await button.click();
  await expect(result).toContainText('Общий прокси: HTTP 407');
  await expect(result).not.toContainText('Штатное подключение Sales');
  expect(calls).toBe(2);
});

test('Monthly hall plan previews read-only and requires explicit replacement', async ({page})=>{
  await openSales(page);
  await page.route('**/api/sales/restaurants', route=>route.fulfill({json:{success:true,data:[{key:'a',name:'Ресторан А'},{key:'b',name:'Ресторан Б'}]}}));
  let writes=0;
  await page.route('**/api/sales/plans',async route=>{
    const body=route.request().postDataJSON();
    if(body.action==='get')return route.fulfill({json:{success:true,data:{days:1,can_edit:true,restaurants:[{key:'a',name:'Ресторан А',plan:null,plan_days:0,actual:null,actual_days:0}]}}});
    expect(body.channel).toBe('hall');
    expect(body.date_from).toBe('2028-02-01');
    expect(body.date_to).toBe('2028-02-29');
    expect(body.amount).toBe('100.01');
    if(body.action==='save_month'){
      writes++;
      expect(body.replace).toBe(true);
      expect(body.version).toBe('test-version');
    }
    await route.fulfill({json:{success:true,data:{total:'100.01',history_days:0,existing_days:2,version:'test-version',
      days:[{date:'2028-02-01',amount:'100.01'}]}}});
  });
  await page.getByRole('button',{name:'План и факт',exact:true}).click();
  await page.locator('#exec-plan-channel').selectOption('hall');
  await page.locator('#exec-plan-month-date').fill('2028-02');
  await page.locator('#exec-plan-month-amount').fill('100.01');
  await page.getByRole('button',{name:'Рассчитать по дням'}).click();
  await expect(page.getByText('Истории недостаточно: сумма распределена равномерно.')).toBeVisible();
  expect(writes).toBe(0);
  const save=page.getByRole('button',{name:'Сохранить месячный план'});
  await expect(save).toBeDisabled();
  await page.getByLabel(/Заменить существующие планы/).check();
  await save.click();
  await expect.poll(()=>writes).toBe(1);
});

test('Unified restaurant picker is usable on a narrow phone', async ({page})=>{
  await page.setViewportSize({width:390,height:844});
  await openSales(page);
  await page.route('**/api/sales/restaurants', route=>route.fulfill({json:{success:true,data:[
    {key:'a',name:'Беляево'},{key:'b',name:'Ереван Плаза'},{key:'c',name:'Мега Тёплый стан'},
  ]}}));
  await page.reload();
  await expect(page.locator('.rest-restaurant-check')).toHaveCount(3);
  const filters=page.getByRole('button',{name:'Фильтры',exact:false});
  if(await filters.isVisible() && !(await page.locator('#restaurant-select').isVisible())) await filters.click();
  const picker=page.locator('#restaurant-select');
  await picker.click();
  const panel=page.locator('#v47-multi-select .v47-multi-body');
  await expect(panel).toBeVisible();
  expect(await panel.evaluate(el=>el.getBoundingClientRect().right)).toBeLessThanOrEqual(390);
  const panelBox=await panel.boundingBox(), territoryBox=await page.locator('#sales-territory-field').boundingBox();
  expect(territoryBox.y).toBeGreaterThanOrEqual(panelBox.y+panelBox.height);
  await expect(page.locator('.sales-picker-row button')).toHaveCount(0);
  await page.locator('#rest-all').uncheck();
  await page.getByRole('checkbox',{name:'Беляево',exact:true}).check();
  await page.locator('#exec-rest-apply').click();
  await expect(picker).toHaveText(/Беляево/);
  await expect(panel).toBeHidden();
  await expect(picker).toBeFocused();
});

test('Sales settings assign app and kiosk without losing cash; overview omits idle channels', async ({page})=>{
  await openSales(page);
  let mapping={Cash:'Зал',Courier:'Доставка'};
  await page.route('**/api/sales/order-type-settings',route=>{
    const params=route.request().postDataJSON();
    if(params.action==='save')mapping=params.mapping;
    return route.fulfill({json:{success:true,data:{mapping,methods:['Cash','Courier','AppPay','KioskPay'],can_edit:true,
      turnover:{has_data:true,methods:{Cash:800,Courier:200,AppPay:100,KioskPay:0}}}}});
  });
  await page.route('**/api/sales/dashboard',route=>route.fulfill({json:{success:true,data:{
    overview:{total_sales:1100,has_data:true},imports:[],
    by_order_type:[
      {type:'Зал',sales:800,has_activity:true},{type:'Доставка',sales:200,has_activity:true},
      {type:'Приложение',sales:mapping.AppPay==='Приложение'?100:0,has_activity:mapping.AppPay==='Приложение'},
      {type:'Киоск',sales:0,checks:0,has_activity:false},
    ]
  }}}));
  await page.locator('#sales-sidebar [data-view="settings"]').click();
  await page.locator('#sales-settings-payments > summary').click();
  const cash=page.locator('select[data-method="Cash"]'), app=page.locator('select[data-method="AppPay"]'), kiosk=page.locator('select[data-method="KioskPay"]');
  await expect(cash).toHaveValue('Зал');
  await expect(cash.locator('option:checked')).toHaveText('Касса');
  await app.selectOption({label:'Приложение'});
  await kiosk.selectOption({label:'Киоск'});
  await page.locator('#save-order-types').click();
  await expect.poll(()=>mapping).toEqual({Cash:'Зал',Courier:'Доставка',AppPay:'Приложение',KioskPay:'Киоск'});
  await expect(kiosk).toHaveValue('Киоск');
  await page.locator('#sales-sidebar [data-view="overview"]').click();
  const kpis=page.locator('.sales-compact-kpis');
  await expect(kpis.locator('[data-executive-card="hall"]')).toContainText('Касса');
  await expect(kpis.locator('[data-executive-card="app"]')).toContainText(/100\s*₽/);
  await expect(kpis.locator('[data-executive-card="kiosk"]')).toHaveCount(0);
  await expect(page.locator('.v47-structure')).not.toContainText('Киоск');
  await expect(kpis.locator('[data-executive-card="sales"]')).toContainText(/1\s*100/);
});

test('Yesterday selects one closed Moscow day without starting live refresh', async ({page})=>{
  await page.clock.setFixedTime(new Date('2026-12-31T21:15:00Z')); // 1 January in Moscow, 31 December in UTC.
  await openSales(page);
  const requests=[];
  await page.route('**/api/sales/dashboard',route=>{
    requests.push(route.request().postDataJSON());
    return route.fulfill({json:{success:true,data:{overview:{total_sales:100,has_data:true},imports:[]}}});
  });
  const yesterday=page.getByRole('button',{name:'Вчера',exact:true});
  await yesterday.click();
  await expect(yesterday).toHaveAttribute('aria-pressed','true');
  await expect.poll(()=>requests.at(-1)).toMatchObject({period:'custom',date_from:'2026-12-31',date_to:'2026-12-31'});
  expect(requests.at(-1)).not.toHaveProperty('live_turnover');
  await expect(page.locator('#sales-date-from')).toBeHidden();
  await page.getByRole('button',{name:'Сегодня',exact:true}).click();
  await expect.poll(()=>requests.at(-1)).toMatchObject({period:'1d',date_from:'2027-01-01',live_turnover:'include'});
});

test('Overview filter menus support keyboard, keep one menu open and fit phone screens', async ({page})=>{
  await openSales(page);
  const channel=page.locator('#sales-channel-field .sales-choice-filter');
  const territory=page.locator('#sales-territory-field .sales-choice-filter');
  const trigger=channel.locator('summary');
  await trigger.focus();
  await trigger.press('ArrowDown');
  const allChannels=channel.getByRole('button',{name:'Все каналы',exact:true});
  await expect(allChannels).toBeFocused();
  await expect(allChannels).toHaveClass(/sales-choice-global/);
  expect((await allChannels.boundingBox()).height).toBeGreaterThanOrEqual(56);
  await page.keyboard.press('End');
  await expect(channel.getByRole('button',{name:'Не распределено',exact:true})).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(trigger).toBeFocused();
  await expect(channel).toHaveJSProperty('open',false);
  await territory.locator('summary').click();
  await trigger.click();
  await expect(territory).toHaveJSProperty('open',false);
  await page.locator('#restaurant-select').click();
  await expect(channel).toHaveJSProperty('open',false);
  await page.keyboard.press('Escape');
  await page.setViewportSize({width:390,height:844});
  const toggle=page.locator('#sales-mobile-filter-toggle');
  if(await toggle.isVisible() && await toggle.getAttribute('aria-expanded')==='false') await toggle.click();
  await trigger.click();
  const bounds=await channel.locator('.sales-choice-menu').boundingBox();
  expect(bounds.x).toBeGreaterThanOrEqual(0);
  expect(bounds.x+bounds.width).toBeLessThanOrEqual(390);
});

test('Sales rating check runs on demand and displays the fresh result separately', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  let superadmin=false, calls=0;
  await page.route('**/api/sales/**', async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/sales/me')return route.fulfill({json:{full_name:'Тест',can_check_iiko:superadmin}});
    if(path==='/api/sales/iiko/configured-restaurants')return route.fulfill({json:{restaurants:[{name:'Тестовый ресторан',key:'fixture'}]}});
    if(path==='/api/sales/iiko/rating-cash-check'){
      expect(route.request().postDataJSON()).toEqual({restaurant_key:'fixture',day:'2026-12-06',category:'extras'});
      calls++;
      if(calls===1)return route.fulfill({status:429,json:{error:'Запросы к iiko на паузе до 12:00 МСК.'}});
      return route.fulfill({json:{outcome:'preview',quantity:10,breakdown:[
        {product_id:'fixture-product',product_label:'Креветки',opening_hour:16,payment_types:['Карта','Наличные'],quantity:'10',status:{Storned:'Да',OrderDeleted:'Нет'}}
      ]}});
    }
    const data=path==='/api/sales/dashboard'?{overview:{},imports:[]}:path==='/api/sales/order-type-settings'?{}:[];
    return route.fulfill({json:{success:true,data}});
  });
  const settings=page.locator('#sales-sidebar [data-view="settings"]');
  const panel=page.locator('#sales-iiko-rating-check');
  await page.goto('/sales.html');
  await settings.click();
  await expect(page.locator('#sales-settings-payments > summary')).toBeVisible();
  await expect(panel).toHaveCount(0);
  superadmin=true;
  await page.reload();
  await settings.click();
  await page.locator('#sales-settings-iiko > summary').click();
  await panel.locator('summary').click();
  const submit=panel.getByRole('button',{name:'Сверить рейтинг'});
  await expect(submit).toBeEnabled();
  await panel.getByLabel('Ресторан').selectOption('fixture');
  await panel.getByLabel('Закрытый день').fill('2026-12-06');
  await panel.getByLabel('Категория').selectOption('extras');
  expect(calls).toBe(0);
  await submit.click();
  await expect(panel.getByRole('status')).toContainText('на паузе');
  await submit.click();
  await expect(panel.getByRole('status')).toHaveText('Свежий расчёт: 10 шт. Сохранённый рейтинг не изменён.');
  await expect(panel.getByRole('row',{name:'Креветки 16:00 Карта + Наличные 10 Возврат: да · Заказ удалён: нет'})).toBeVisible();
  expect(calls).toBe(2);
});

test('Today uses matching pace and snapshot in both plan modes', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','test-only-token'));
  await page.clock.install({time:new Date('2026-12-08T11:37:00Z')});
  let calls=0;
  await page.route('**/api/sales/**', route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/sales/me')return route.fulfill({json:{full_name:'Тест'}});
    if(path==='/api/sales/plans'){
      calls++;
      const request=route.request().postDataJSON();
      expect(request).toMatchObject({date_from:'2026-12-08',date_to:'2026-12-08'});
      const all=request.channel==='all';
      const plan=[...Array(24)].map((_,h)=>h===13?210000:0);
      return route.fulfill({json:{success:true,data:{intraday:true,hall_configured:true,pace_ready:true,days:1,restaurants:[
        {key:'a',name:'Беляево',plan:all?800000:500000,plan_days:1,actual:all?300000:218000,actual_days:1,
          pace:{history_days:3,actual:all?300000:218000,plan_to_now:all?375000:210000,as_of:calls>1?'14:32':'14:31',hourly_plan:plan}},
        {key:'b',name:'ЦДМ',plan:500000,plan_days:1,actual:0,actual_days:1,
          pace:{history_days:1,as_of:'14:30',actual:0,plan_to_now:null}},
        {key:'unknown',name:'Не загрузился',plan:500000,plan_days:1,actual:null,actual_days:0,pace:null}
      ]}}});
    }
    const data=path==='/api/sales/dashboard'?{overview:{},imports:[]}:[];
    return route.fulfill({json:{success:true,data}});
  });
  await page.goto('/sales.html');
  if(await page.locator('#menu-toggle').isVisible())await page.locator('#menu-toggle').click();
  await page.locator('#sales-sidebar [data-view="plans"]').click();
  const result=page.getByRole('row').filter({hasText:'Беляево'});
  await expect(result).toContainText('Опережает · 103.8%');
  await expect(result).toContainText('на 14:31 МСК');
  await expect(page.getByRole('row').filter({hasText:'ЦДМ'})).toContainText('1 из 3 полных дней · нужно 2');
  const planTable=page.locator('#exec-plan-table');
  await expect(planTable.getByRole('row').filter({hasText:'ЦДМ'}).getByRole('cell').nth(2)).toHaveText(/0(?:,00)?\s*₽/);
  await expect(planTable.getByRole('row').filter({hasText:'Не загрузился'}).getByRole('cell').nth(2)).not.toHaveText(/0\s*₽/);
  await result.getByText('План по часам').click();
  await page.clock.fastForward(61000);
  await expect(result).toContainText('на 14:32 МСК');
  await expect(result.locator('details[open]')).toBeVisible();
  await page.locator('#exec-plan-channel').selectOption('all');
  await expect(page.getByRole('heading',{name:'Темп дневного плана · все каналы'})).toBeVisible();
  await expect(result).toContainText('Отстаёт · 80.0%');
});
