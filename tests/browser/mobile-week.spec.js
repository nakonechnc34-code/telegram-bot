const {test, expect, devices} = require('@playwright/test');
const path = require('node:path');
const {defaultBrowserType, ...phone} = devices['iPhone 13'];
test.use(phone);
const base = '/api/portal/mobile/personal-week';
const days = Array.from({length:7}, (_,i) => ({
  date: '2026-12-' + (14+i),
  shifts: [[[600,1200]], [], [[660,1260]], [[600,1080]], [[720,1200]], [], null][i],
}));

test('Моё расписание: личная неделя, ещё нет публикации, отзыв доступа', async ({page}) => {
  let allowed = true;
  await page.route(url => url.pathname === '/mobile',
    r => r.fulfill({path:path.resolve(__dirname,'../../frontend/portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace', r => r.fulfill({json:{
    workdesk_role:'manager', connected_modules: {staff:'/employer', ...(allowed ? {personal_week:base} : {})}
  }}));
  await page.route('**/api/portal/employee/**', r => r.fulfill({json:{}}));
  await page.route('**/personal-week/*', r => {
    const next = r.request().url().endsWith('/next');
    return allowed ? r.fulfill({json:{
      restaurant:'Беляево', today:'2026-12-17',
      days: next ? days.map((d,i)=>({date:'2026-12-'+(21+i), shifts:null})) : days,
    }}) : r.fulfill({status:403,json:{}});
  });
  await page.goto('/mobile');
  const tile = page.getByRole('button',{name:'Моё расписание'});
  await tile.click();
  const panel = page.getByRole('dialog');
  await expect(panel.getByRole('listitem')).toHaveCount(7);
  await expect(panel.locator('[aria-current=date]')).toContainText('10:00–18:00');
  await expect(panel.getByText('Нет смены')).toHaveCount(2);
  await expect(panel.getByText('Не опубликовано')).toHaveCount(1);
  await expect(page).toHaveURL(/\/mobile$/);
  await expect(panel.locator('a,input,form')).toHaveCount(0);
  await panel.getByText('Следующая').click();
  await expect(panel.getByText('Расписание ещё не опубликовано')).toBeVisible();
  await expect(panel.getByRole('listitem')).toHaveCount(0);
  await expect(panel.getByText('21 декабря – 27 декабря')).toBeVisible();
  await panel.getByText('Назад',{exact:false}).click();
  await expect(panel).toHaveCount(0);
  allowed = false;
  await tile.click();
  await expect(tile).toHaveCount(0);
  await expect(panel).toHaveCount(0);
});
