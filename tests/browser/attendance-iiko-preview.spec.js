const fs = require('node:fs');
const { test, expect } = require('@playwright/test');
const { openAttendanceNavigation } = require('./attendance-navigation');

for (const status of [200, 403, 404]) {
  test('Timesheet → Upload → iiko reconciliation: '+status, async ({page}, testInfo) => {
    await page.setViewportSize({width:1440,height:900});
    await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const calls=[];
    await page.route('**/api/timesheet/**', async route=>{
      const key=new URL(route.request().url()).pathname.split('/').pop();
      if(key==='iiko_preview'){
        calls.push(route.request().method());
        return route.fulfill({status,json:status===200
          ? {test_fixture:true,preview:true,records:[{minutes:243,rounded_minutes:245}],issues:{open:1,unmapped:1}}
          : {error:'Недоступно'}});
      }
      const defaults={workspace:{name:'WOKKER Test',can_manage:status===200},restaurants:{restaurants:[]},matrix:{employees:[]}};
      return route.fulfill({json:defaults[key]||{}});
    });
    await page.goto('/timesheet.html');
    await openAttendanceNavigation(page);
    const requested=page.waitForResponse(r=>r.url().endsWith('/api/timesheet/iiko_preview'));
    await page.locator('nav [data-page="6"]').click();
    await requested;
    const panel=page.locator('#iiko-preview-panel');
    if(status===200){
      await expect(panel).toBeVisible();
      await expect(panel.getByText('Тестовые данные')).toBeVisible();
      await panel.getByRole('button',{name:'Показать пример сверки'}).click();
      await expect(panel).toContainText('243 мин. фактически, 245 мин. после округления. Пропущено: 2.');
      const dir=testInfo.outputPath('visual');
      fs.mkdirSync(dir,{recursive:true});
      await panel.screenshot({path:dir+'/timesheet-iiko-preview-hr.png'});
    }else{
      await expect(panel).toBeHidden();
    }
    expect(calls).toEqual(['GET']);
  });
}
