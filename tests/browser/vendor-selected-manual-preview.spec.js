const {test,expect}=require('@playwright/test');
const fs=require('node:fs'),path=require('node:path');
for(const width of [1440,390])test('isolated one-item approval UX '+width,async ({page})=>{
  await page.setViewportSize({width,height:900});
  let requests=0;
  await page.route('**/vendor-selected-manual-fixture.html',r=>r.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../labs/vendor-selected-manual-preview.html'),'utf8')}));
  await page.route('**/api/**',r=>{requests++;return r.abort()});
  await page.goto('/vendor-selected-manual-fixture.html');
  const submit=page.locator('#submit'),confirm=page.locator('#confirm'),state=page.locator('#state');
  await expect(submit).toBeDisabled();
  await confirm.check();await expect(submit).toBeEnabled();
  await submit.click();await expect(page.locator('#result')).toContainText('Отправки и записи в базу не было');
  await expect(submit).toBeDisabled();
  for(const s of ['hold','old','unverified']){
    await state.selectOption(s);await expect(submit).toBeHidden();await expect(confirm).not.toBeChecked();
  }
  await state.selectOption('eligible');await expect(submit).toBeDisabled();
  expect(requests).toBe(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});
