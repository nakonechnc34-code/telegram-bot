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
    await page.locator('[data-rest-period="30d"]').click();
    await slowCanceled;
    await expect(page.getByRole('strong').filter({ hasText: /12\s345\s*₽/ })).toBeVisible();
    await expect(page.locator('#retry-sales')).toHaveCount(0);
    expect(directoryBodies).toHaveLength(4);
    for (const body of directoryBodies.slice(1)) {
      expect(body).toMatchObject({directory_only:true,date_from:expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
        date_to:expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/)});
    }
  } finally { releasePrevious(); }
});
