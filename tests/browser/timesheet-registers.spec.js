const {test,expect} = require('@playwright/test');

for (const width of [1440,1024,768,390]) {
  test('register workspace, filters and drawer at ' + width, async ({page}) => {
    await page.setViewportSize({width,height:900});
    await page.addInitScript(() => sessionStorage.setItem('wokker_timesheet_token','test-token'));
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const register = {id:27,planned_date:'2026-11-28',state:'confirmed',amount:'4200.00',
      lines:[{user_id:42,employee_name:'Работник',restaurant_key:'a',month_start:'2026-11-01',
        hourly_rate:'350.00',whole_hours:12,amount:'4200.00',debt_after:'75.00'}],
      events:[{occurred_at:'2026-11-28',action:'confirm',actor_id:1}]};
    await page.route('**/api/timesheet/**',async route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith('/restaurants')) return route.fulfill({json:{restaurants:[{key:'a',name:'А'}]}});
      if (path.endsWith('/matrix')) return route.fulfill({json:{employees:[]}});
      if (path.endsWith('/payment-registers')) return route.fulfill({json:{policy:null,can_approve:true,registers:[register]}});
      if (path.endsWith('/accounts')) return route.fulfill({json:{accounts:[]}});
      if (path.endsWith('/companies')) return route.fulfill({json:{companies:[]}});
      if (path.endsWith('/supplements')) return route.fulfill({json:{supplements:[]}});
      if (path.endsWith('/27')) return route.fulfill({json:register});
      if (path.endsWith('/excel')) return route.fulfill({body:'test workbook'});
      await route.abort();
    });
    await page.goto('/timesheet.html');
    await page.getByRole('navigation').getByRole('button',{name:'Реестры',exact:true}).click();
    await expect(page.locator('#register-create-slot form')).toBeVisible();
    const entry = page.getByRole('button',{name:'Открыть №27'});
    await expect(entry).toBeVisible();
    await page.locator('#register-search').fill('99');
    await expect(entry).toHaveCount(0);
    await page.locator('#register-search').fill('№27');
    await page.locator('#register-state').selectOption('draft');
    await expect(entry).toHaveCount(0);
    await page.locator('#register-state').selectOption('confirmed');
    await page.locator('#register-from').fill('2026-11-29');
    await expect(entry).toHaveCount(0);
    await page.locator('#register-from').fill('2026-11-28');
    await entry.click();
    const drawer = page.getByRole('dialog',{name:/Реестр №27/});
    await expect(drawer).toBeVisible();
    await expect(drawer).toContainText('Часы выплаты: 12');
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const download = page.waitForEvent('download');
    await drawer.getByRole('button',{name:'Скачать «Выплаты часами»'}).click();
    expect((await download).suggestedFilename()).toBe('payment-register-27-hours.xlsx');
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();
    await page.getByRole('navigation').getByRole('button',{name:'Выплаты',exact:true}).click();
    await expect(page.locator('#payment-summary')).toBeVisible();
    await expect(page.locator('#payment-overview form')).toBeVisible();
    expect(errors).toEqual([]);
  });
}
