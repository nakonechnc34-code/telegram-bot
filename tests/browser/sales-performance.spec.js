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
        return route.fulfill({json:{success:true,data:{live_today:{date:'2026-12-04',turnover:1400,loaded_at:'16:30',channels:[{type:'Зал',sales:1300,has_activity:true},{type:'Приложение',sales:70,has_activity:true},{type:'Киоск',sales:30,has_activity:true}]}}}});
      }
      full++;
      const overview = {total_sales:1000,previous_metrics:{total_sales:900},cutoff_hour:16};
      if(input.live_turnover === 'include') overview.live_today = {date:'2026-12-04',turnover:1300,loaded_at:'16:20',channels:[{type:'Зал',sales:1300,has_activity:true}]};
      return route.fulfill({json:{success:true,data:{overview,imports:[]}}});
    }
    return route.fulfill({json:{success:true,data:[]}});
  });
  await page.goto('/sales.html');
  const live = page.locator('#v47-live-turnover');
  await expect(live).toContainText(/1\s300\s*₽/);
  await expect(live).toContainText('Последняя загрузка данных: 16:20 МСК');
  await expect(page.locator('[data-executive-card="sales"] > strong')).toHaveText(/1\s000\s*₽/);
  await expect(page.locator('[data-executive-card="app"]')).toHaveCount(0);
  await expect(page.locator('[data-v47-channel="kiosk"]')).toHaveCount(0);
  await page.clock.fastForward(61_000);
  await expect(live).toContainText(/1\s400\s*₽/);
  await expect(live).toContainText('16:30 МСК');
  await expect(page.locator('[data-executive-card="app"] > strong')).toHaveText(/70\s*₽/);
  await expect(page.locator('[data-v47-channel="app"]')).toContainText('Приложение');
  await expect(page.locator('[data-v47-channel="kiosk"]')).toContainText('Киоск');
  await expect(page.locator('.v47-structure')).toContainText('С начала дня, включая текущий час');
  await expect(page.locator('[data-executive-card="sales"] > strong')).toHaveText(/1\s000\s*₽/);
  expect([full,refreshes]).toEqual([1,1]);
  await page.locator('[data-rest-period="7d"]').click();
  await expect(live).toHaveCount(0);
  await expect(page.locator('#sales-turnover-chart')).toBeVisible();
  await page.clock.fastForward(61_000);
  expect([full,refreshes]).toEqual([2,1]);
});
