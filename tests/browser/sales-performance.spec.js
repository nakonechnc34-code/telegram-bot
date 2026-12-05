const { test, expect } = require('@playwright/test');

test('Sales date changes use a lean directory and cancel outdated dashboard loads', async ({page}) => {
  await page.addInitScript(() => sessionStorage.setItem('wokker_sales_token', 'test-only-token'));
  let releasePrevious;
  const previous = new Promise(resolve => { releasePrevious = resolve; });
  const slowPeriod = '7d', nextPeriod = '30d';
  const directoryBodies = [];
  await page.route('**/api/sales/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/sales/me') return route.fulfill({ json:{full_name:'Тест'} });
    if (path === '/api/sales/restaurants') {
      directoryBodies.push(route.request().postDataJSON());
      return route.fulfill({ json:{success:true,data:[]} });
    }
    if (path === '/api/sales/dashboard') {
      const {period} = route.request().postDataJSON();
      if (period === slowPeriod) {
        await previous;
        return route.abort().catch(() => {});
      }
      return route.fulfill({ json:{success:true,data:{overview:{total_sales:period === nextPeriod ? 12345 : 1},imports:[]}} });
    }
    return route.fulfill({ json:{success:true,data:[]} });
  });
  const isSlowDashboard = req => req.url().endsWith('/api/sales/dashboard') && req.postDataJSON().period === slowPeriod;
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  expect(directoryBodies[0]).toEqual({directory_only:true});
  const slowStarted = page.waitForRequest(isSlowDashboard);
  const slowCanceled = page.waitForEvent('requestfailed',{predicate:isSlowDashboard});
  await page.locator('[data-rest-period="7d"]').click();
  await slowStarted;
  try {
    await expect(page.getByRole('status').filter({hasText:'Обновляем · на экране предыдущие данные'})).toBeVisible();
    await expect(page.locator('.v47-overview')).toHaveAttribute('inert','');
    await expect(page.locator('#sales-turnover-chart')).toBeVisible();
    await expect(page.locator('#btn-export')).toBeDisabled();
    await expect(page.locator('#btn-export')).toHaveCSS('background-color','rgb(237, 241, 245)');
    await page.locator('[data-rest-period="30d"]').click();
    await slowCanceled;
    await expect(page.getByRole('strong').filter({ hasText: /12\s345\s*₽/ })).toBeVisible();
    await expect(page.locator('#retry-sales')).toHaveCount(0);
    await expect(page.locator('.v47-overview-refresh,[inert].v47-overview')).toHaveCount(0);
    await expect(page.locator('#btn-export')).toBeEnabled();
    expect(directoryBodies).toHaveLength(4);
    for (const body of directoryBodies.slice(1)) {
      expect(body).toMatchObject({directory_only:true,date_from:expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
        date_to:expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/)});
    }
  } finally { releasePrevious(); }
});

test('Sales clears the previous overview after a failed refresh or leaving the page', async ({page}) => {
  await page.addInitScript(() => sessionStorage.setItem('wokker_sales_token', 'test-only-token'));
  let failRefresh, cancelRefresh;
  const fail = new Promise(resolve => { failRefresh = resolve; });
  const cancel = new Promise(resolve => { cancelRefresh = resolve; });
  await page.route('**/api/sales/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/sales/me') return route.fulfill({ json:{full_name:'Тест'} });
    if (path === '/api/sales/dashboard') {
      const {period} = route.request().postDataJSON();
      if (period === '7d') {
        await fail;
        return route.fulfill({ status:503,json:{error:'Временно недоступно'} });
      }
      if (period === '30d') {
        await cancel;
        return route.abort().catch(() => {});
      }
      return route.fulfill({ json:{success:true,data:{overview:{total_sales:1000},imports:[]}} });
    }
    return route.fulfill({ json:{success:true,data:[]} });
  });
  const previous = page.locator('.v47-overview-refresh,[inert].v47-overview');
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  try {
    await page.locator('[data-rest-period="7d"]').click();
    await expect(page.locator('.v47-overview-refresh')).toBeVisible();
    failRefresh();
    await expect(page.getByText('Временно недоступно',{exact:false})).toBeVisible();
    await expect(previous).toHaveCount(0);
    await page.locator('[data-rest-period="1d"]').click();
    await expect(page.locator('#sales-turnover-chart')).toBeVisible();
    await page.locator('[data-rest-period="30d"]').click();
    await expect(page.locator('.v47-overview-refresh')).toBeVisible();
    await page.locator('.side-nav [data-view="reports"]').click();
    await expect(page.locator('#v47-page-title')).toHaveText('Отчёты');
    await expect(previous).toHaveCount(0);
    await expect(page.locator('#btn-export')).toBeEnabled();
  } finally { failRefresh(); cancelRefresh(); }
});

test('Today turnover refreshes alone, preserving the completed-hour comparison and other periods', async ({page}) => {
  await page.addInitScript(() => sessionStorage.setItem('wokker_sales_token', 'test-only-token'));
  await page.clock.install({time: new Date('2026-12-04T13:30:00Z')});
  let refreshes = 0, full = 0;
  await page.route('**/api/sales/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if(path === '/api/sales/me') return route.fulfill({json:{full_name:'Тест'}});
    if(path === '/api/sales/dashboard'){
      const input = route.request().postDataJSON();
      if(input.live_turnover === 'only'){
        refreshes++;
        return route.fulfill({json:{success:true,data:{live_today:{date:'2026-12-04',turnover:1400,loaded_at:'16:30',closed_revision:'closed-1',channels:[{type:'Зал',sales:1300,has_activity:true},{type:'Приложение',sales:70,has_activity:true},{type:'Киоск',sales:30,has_activity:true}]}}}});
      }
      full++;
      const overview = {total_sales:1000,previous_metrics:{total_sales:900},cutoff_hour:16};
      if(input.live_turnover === 'include') overview.live_today = {date:'2026-12-04',turnover:1300,loaded_at:'16:20',closed_revision:'closed-1',channels:[{type:'Зал',sales:1300,has_activity:true}]};
      return route.fulfill({json:{success:true,data:{overview,imports:[]}}});
    }
    return route.fulfill({json:{success:true,data:[]}});
  });
  await page.goto('/sales.html');
  const live = page.locator('#v47-live-turnover');
  await expect(live).toContainText(/1\s300\s*₽/);
  await expect(live).toContainText('Обновлено в 16:20 МСК');
  await expect(page.locator('[data-executive-card="sales"] > strong')).toHaveText(/1\s300\s*₽/);
  await expect(live.getByText('Прошлый период')).toBeVisible();
  await expect(live.getByText('Разница')).toHaveCount(0);
  await expect(page.locator('[data-executive-card="app"]')).toHaveCount(0);
  await expect(page.locator('[data-v47-channel="kiosk"]')).toHaveCount(0);
  await page.clock.fastForward(61_000);
  await expect(live).toContainText(/1\s400\s*₽/);
  await expect(live).toContainText('16:30 МСК');
  await expect(page.locator('[data-executive-card="app"] > strong')).toHaveText(/70\s*₽/);
  await expect(page.locator('[data-v47-channel="app"]')).toContainText('Приложение');
  await expect(page.locator('[data-v47-channel="kiosk"]')).toContainText('Киоск');
  await expect(page.locator('.v47-structure')).toContainText('С начала дня, включая текущий час');
  await expect(page.locator('[data-executive-card="sales"] > strong')).toHaveText(/1\s400\s*₽/);
  expect([full,refreshes]).toEqual([1,1]);
  await page.locator('[data-rest-period="7d"]').click();
  await expect(live).toHaveCount(0);
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  await page.clock.fastForward(61_000);
  expect([full,refreshes]).toEqual([2,1]);
});

test('Late data refreshes the closed graph and restaurant ranking without resetting the chosen filters', async ({page})=>{
  await page.addInitScript(()=>sessionStorage.setItem('wokker_sales_token','synthetic-only'));
  await page.clock.install({time:new Date('2026-12-04T13:30:00Z')});
  let late=false, rejected=false;
  const calls=[];
  await page.route('**/api/sales/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/me'))return route.fulfill({json:{full_name:'Тест'}});
    if(path.endsWith('/restaurants'))return route.fulfill({json:{success:true,data:[{key:'a',name:'Альфа'}]}});
    if(path.endsWith('/dashboard')){
      const payload=route.request().postDataJSON();calls.push(payload);
      const total=late?1450:1000, live_today={date:'2026-12-04',turnover:1600,loaded_at:'16:31',closed_revision:late?'new':'old'};
      if(payload.live_turnover==='only')return route.fulfill({json:{success:true,data:{live_today}}});
      if(rejected)return route.fulfill({status:503,json:{error:'Временная ошибка'}});
      return route.fulfill({json:{success:true,data:{overview:{total_sales:total,cutoff_hour:16,live_today},
        executive_restaurants:[{key:'a',name:'Альфа',current:{sales:total},previous:{sales:800}}],
        turnover_chart:{granularity:'hour',cutoff_hour:16,previous_has_data:true,points:[
          {label:'15:00',has_data:true,total,hall:total-90,delivery:0,app:70,kiosk:20,previous_has_data:true,previous:{total:800,hall:800,delivery:0,app:0,kiosk:0}}
        ]}}}});
    }
    return route.fulfill({json:{success:true,data:[]}});
  });
  await page.goto('/sales.html');
  await expect(page.getByRole('row').filter({hasText:'Альфа'})).toContainText(/1\s000/);
  const channel=page.locator('#sales-channel-field .sales-choice-filter');
  await channel.locator('summary').click();
  await channel.getByRole('button',{name:'Касса',exact:true}).click();
  await expect(channel.locator('summary')).toContainText('Касса');
  await expect(page.getByRole('row').filter({hasText:'Альфа'})).toContainText(/1\s000/);
  await page.getByRole('button',{name:'По часам',exact:true}).click();
  await page.locator('[data-sales-chart-series="hall"]').check();
  await page.locator('[data-sales-chart-series="app"]').check();
  await page.locator('[data-sales-chart-series="kiosk"]').check();
  await expect(page.locator('#executive-chart-reading')).toContainText(/Приложение.*70/);
  await expect(page.locator('#executive-chart-reading')).toContainText(/Киоск.*20/);
  late=true; rejected=true;
  await page.clock.fastForward(61_000);
  await expect(page.locator('#v47-live-turnover')).toContainText('не удалось обновить');
  await expect(page.getByRole('row').filter({hasText:'Альфа'})).toContainText(/1\s000/);
  rejected=false;
  await page.clock.fastForward(61_000);
  await expect(page.getByRole('row').filter({hasText:'Альфа'})).toContainText(/1\s450/);
  await expect(page.locator('#executive-chart-reading')).toContainText(/1\s450/);
  await expect(page.locator('[data-sales-chart-series="hall"]')).toBeChecked();
  await expect(page.getByRole('button',{name:'По часам',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(channel.locator('summary')).toContainText('Касса');
  await expect(page.locator('[data-sales-chart-series="app"]')).toBeChecked();
  await expect(page.locator('[data-sales-chart-series="kiosk"]')).toBeChecked();
  expect(calls.at(-1)).toMatchObject({channel:'hall',period:'1d',live_turnover:'include'});
});

test('Unfiltered Sales overlaps both requests, but filtered views wait for their authorized directory', async ({page}) => {
  await page.addInitScript(() => sessionStorage.setItem('wokker_sales_token', 'test-only-token'));
  let openDirectory = () => {}, markDirectoryStarted;
  let directoryStarted = new Promise(resolve => { markDirectoryStarted = resolve; });
  let blocked = false;
  const dashboards = [];
  const directoryRows = [{key:'a',name:'Альфа',territory_manager_id:1,territory_manager_name:'Север'},
    {key:'b',name:'Бета',territory_manager_id:2,territory_manager_name:'Юг'}];
  await page.route('**/api/sales/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if(path.endsWith('/me'))return route.fulfill({json:{full_name:'Тест'}});
    if(path.endsWith('/restaurants')){
      if(blocked)await new Promise(resolve => { openDirectory=resolve;markDirectoryStarted(); });
      return route.fulfill({json:{success:true,data:directoryRows}});
    }
    if(path.endsWith('/dashboard')){
      const payload=route.request().postDataJSON();dashboards.push(payload);
      return route.fulfill({json:{success:true,data:{overview:{total_sales:payload.period==='7d'?2100:1000}}}});
    }
    return route.fulfill({json:{success:true,data:[]}});
  });
  await page.goto('/sales.html');
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  blocked=true;
  try {
    await page.locator('[data-rest-period="7d"]').click();
    await directoryStarted;
    // The test will fail if the dashboard is sent only after the directory resolves.
    await expect.poll(()=>dashboards.find(x=>x.period==='7d')).toMatchObject({
      restaurant_key:null, restaurant_keys:null,
    });
    openDirectory();blocked=false;
    await expect(page.getByRole('strong').filter({hasText:/2\s100\s*₽/})).toBeVisible();
    directoryStarted = new Promise(resolve=>{markDirectoryStarted=resolve;});
    blocked=true;
    const filter=page.locator('#sales-territory-field .sales-choice-filter');
    await filter.locator('summary').click();
    await filter.getByRole('button',{name:'Север',exact:true}).click();
    await directoryStarted;
    expect(dashboards.filter(x=>x.period==='7d')).toHaveLength(1);
    expect(dashboards.some(x=>x.restaurant_keys?.includes('a'))).toBe(false);
    openDirectory();blocked=false;
    await expect.poll(()=>dashboards.at(-1)).toMatchObject({period:'7d',restaurant_keys:['a'],restaurant_key:null});
    await expect(page.locator('.v47-overview-refresh,[inert].v47-overview')).toHaveCount(0);
  } finally {blocked=false;openDirectory();}
});
