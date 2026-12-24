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
  await expect(panel.getByText('21–27 декабря')).toBeVisible();
  await panel.getByRole('button',{name:'Назад',exact:true}).click();
  await expect(panel).toHaveCount(0);
  allowed = false;
  await tile.click();
  await expect(tile).toHaveCount(0);
  await expect(panel).toHaveCount(0);
});

for (const [width, fontScale] of [[390,100],[320,150]]) {
  test(`Личное расписание V7: ${width}px / ${fontScale}%, две смены и выбор дня без запроса`, async ({page}) => {
    await page.setViewportSize({width,height:844});
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.clock.setFixedTime(new Date('2026-12-23T21:04:00+03:00'));
    let reads = [];
    await page.route(url => url.pathname === '/mobile',
      r => r.fulfill({path:path.resolve(__dirname,'../../frontend/portal-mobile.html')}));
    await page.route('**/api/portal/mobile/workspace',r => r.fulfill({json:{
      workdesk_role:'employee',connected_modules:{staff:'/employer',personal_week:base}
    }}));
    await page.route('**/api/portal/employee/**',r => r.fulfill({json:{}}));
    const week = Array.from({length:7},(_,i) => ({
      date:'2026-12-'+(21+i),
      shifts:[[[540,1260]],[[540,1020]],[],[[540,780]],[],[],null][i],
      ...(i===3 ? {assignments:[{restaurant:'Беляево',position:'Повар холодного цеха',start:900,end:1260}]} :
          i===4 ? {assignments:[{restaurant:'Кузьминки',position:'Повар горячего цеха',start:720,end:1320}]} : {})
    }));
    await page.route('**/personal-week/*',r => {
      const which=r.request().url().endsWith('/next')?'next':'current';
      reads.push(which);
      return r.fulfill({json:{restaurant:'Метрополис',position:'Повар горячего цеха',today:'2026-12-23',
        days:which==='current'?week:week.map((_,i)=>({date:new Date(Date.UTC(2026,11,28+i)).toISOString().slice(0,10),shifts:null}))}});
    });
    await page.goto('/mobile');
    await page.evaluate(scale => { document.documentElement.style.fontSize=scale+'%'; },fontScale);
    await page.getByRole('button',{name:'Моё расписание',exact:true}).click();
    const panel=page.getByRole('dialog',{name:'Моё расписание'});
    const heading=panel.getByRole('heading',{name:'Wokker расписание'});
    await expect(heading).toBeVisible();
    await expect(heading).toHaveCSS('font-weight','700');
    await expect(heading).toHaveCSS('letter-spacing', /^(normal|0px)$/);
    await expect(panel.getByRole('listitem')).toHaveCount(7);
    const nearest=panel.locator('.personal-selected');
    await expect(nearest.getByText('Ближайшая смена',{exact:true})).toBeVisible();
    await expect(nearest.getByText('09:00–13:00')).toBeVisible();
    await expect(nearest.getByText('Метрополис')).toBeVisible();
    await expect(nearest.getByText('Повар горячего цеха')).toBeVisible();
    await expect(nearest.getByText('15:00–21:00')).toBeVisible();
    await expect(nearest.getByText('Беляево')).toBeVisible();
    await expect(nearest.getByText('Повар холодного цеха')).toBeVisible();
    await expect(panel.getByText('Кузьминки')).toBeVisible();
    await expect(panel.getByText('Нет смены',{exact:true})).toHaveCount(2);
    await expect(panel.getByText('Не опубликовано',{exact:true})).toHaveCount(1);
    // No attendance, other employee names, or restaurant selector for an employee.
    await expect(panel.getByText(/Приход|Уход|Явки|Факт|Сотрудник/)).toHaveCount(0);
    const boxes=await nearest.locator('.personal-shift').evaluateAll(nodes=>nodes.map(node=>{
      const r=node.getBoundingClientRect();return {top:r.top,bottom:r.bottom};
    }));
    expect(boxes).toHaveLength(2);expect(boxes[0].bottom).toBeLessThan(boxes[1].top);
    const metrics=await panel.evaluate(node=>({
      viewport:node.clientWidth,scrollWidth:node.scrollWidth,
      buttons:[...node.querySelectorAll('button')].map(b=>b.getBoundingClientRect().height),
      transition: getComputedStyle(node.querySelector('.personal-day-control')).transitionDuration
    }));
    expect(metrics.scrollWidth).toBeLessThanOrEqual(metrics.viewport+1);
    expect(metrics.buttons.every(h=>h>=44)).toBe(true);
    expect(metrics.transition).toBe('0s');
    const oldDay=panel.getByRole('button',{name:/22 декабря/});
    await oldDay.click();
    await expect(oldDay).toHaveAttribute('aria-expanded','true');
    await expect(panel.locator('.personal-selected')).toContainText('09:00–17:00');
    expect(reads).toEqual(['current']);
    await panel.getByRole('button',{name:'Следующая',exact:true}).click();
    await expect(panel.getByText('Расписание ещё не опубликовано')).toBeVisible();
    await panel.getByRole('button',{name:'Эта неделя',exact:true}).click();
    await expect(panel.getByText('Ближайшая смена')).toBeVisible();
    expect(reads).toEqual(['current','next','current']);
    await panel.getByRole('button',{name:'Назад',exact:true}).click();
    await expect(panel).toHaveCount(0);
    await expect(page.getByRole('button',{name:'Моё расписание'})).toBeVisible();
  });
}
