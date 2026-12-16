const { test, expect } = require('@playwright/test');
const origin = 'https://localhost:8891';
const portal = '__Host-wokker_portal';
const workspace = '/sales/workspace';

async function signIn(context, value) {
  await context.addCookies([{ name: portal, value, url: origin, secure: true,
    httpOnly: true, sameSite: 'Strict' }]);
}

test('Sales remains open after browser Reload, but direct entry still goes to portal', async ({context,page,browser}) => {
  await context.route(/^https:\/\/fonts\.(?:googleapis|gstatic)\.com\//, route => route.abort());
  expect((await context.request.post('/__fixture_clock',{data:{minute:0}})).ok()).toBe(true);
  await signIn(context, 'a'.repeat(43));
  await page.goto('/sales');
  await expect(page).toHaveURL(origin+'/');
  await page.getByRole('button',{name:'Sales'}).click();
  await expect(page).toHaveURL(origin+workspace);
  const marker = page.locator('meta[name=wokker-portal]');
  await expect(marker).toHaveAttribute('content','sales');
  await expect(page.locator('#sales-app-shell')).toBeVisible();
  const secondTab = await context.newPage();
  await secondTab.goto('/');
  await expect(secondTab).toHaveURL(origin+'/');
  await secondTab.close();
  for (const minute of [29,31]) {
    expect((await context.request.post('/__fixture_clock',{data:{minute}})).ok()).toBe(true);
    const reload = await page.reload();
    expect(reload.status()).toBe(200);
    expect(reload.headers()['cache-control']).toBe('no-store');
    await expect(page).toHaveURL(origin+workspace);
    await expect(marker).toHaveAttribute('content','sales');
    await expect(page.locator('#sales-app-shell')).toBeVisible();
  }
  expect(await page.evaluate(() => document.cookie.includes('wokker_sales_workspace'))).toBe(false);

  const other = await browser.newContext({ignoreHTTPSErrors:true});
  const newBrowserPage = await other.newPage();
  await newBrowserPage.goto(origin+workspace);
  await expect(newBrowserPage).toHaveURL(origin+'/');
  await other.close();
  await page.getByRole('button',{name:'Вернуться на портал'}).click();
  await expect(page).toHaveURL(origin+'/');
  await page.goto('/sales/');
  await expect(page).toHaveURL(origin+'/');
  await page.goto(workspace);
  await expect(page).toHaveURL(origin+'/');
});

for (const [label, session] of [['mobile','m.'+'b'.repeat(43)], ['no Sales access','c'.repeat(43)]]) {
  test(label+' must not open the desktop workspace', async ({context,page}) => {
    await signIn(context,session);
    const landing = label === 'mobile' ? '/mobile' : '/';
    await page.goto('/');
    await expect(page).toHaveURL(origin+landing);
    await page.getByRole('button',{name:'Sales'}).click();
    await expect(page).toHaveURL(origin+landing);
    await page.goto(workspace);
    await expect(page).toHaveURL(origin+landing);
  });
}
