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


// A slow upstream attendance response must never hold the published plan.
for (const deniedStatus of [403, 401]) test('Team roster: paint plan before iiko; ignore switched response; revoke '+deniedStatus, async ({page}) => {
  const endpoint = '/api/portal/employee/mobile/team-schedule';
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date()).map(x=>[x.type,x.value]));
  const today = [parts.year,parts.month,parts.day].join('-');
  const start = new Date(today+'T12:00:00Z');
  start.setUTCDate(start.getUTCDate()-(start.getUTCDay()+6)%7);
  const dates = Array.from({length:7},(_,i)=>new Date(start.getTime()+i*86400000).toISOString().slice(0,10));
  const plan = key => ({restaurant:key==='a'?'Ресторан А':'Ресторан Б',today,history_available:true,attendance_available:true,days:dates.map(date=>({date,shifts:[{employee:key==='a'?'Сотрудник А':'Сотрудник Б',position:'Повар',start:600,end:1200}]}))});
  let releaseA, releaseB, aRequests=0, bRequests=0, aCompleted=false;
  const gateA=new Promise(resolve=>releaseA=resolve), gateB=new Promise(resolve=>releaseB=resolve);
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.resolve(__dirname,'../../frontend/portal-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{workdesk_role:'manager',connected_modules:{staff:'/employer',team_schedule:endpoint}}}));
  await page.route('**/api/portal/employee/**',r=>r.fulfill({json:{}}));
  await page.route('**'+endpoint,async r=>{
    const q=r.request().postDataJSON();
    if (!q.restaurant) return r.fulfill({json:{restaurants:[{key:'a',name:'Ресторан А'},{key:'b',name:'Ресторан Б'}]}});
    if(q.plan_only===true) return r.fulfill({json:plan(q.restaurant)});
    if(q.restaurant==='a') {
      ++aRequests; await gateA;
      const p=plan('a'); p.days.find(d=>d.date===today).attendance={version:1,date:today,restaurant_key:'a',state:'ready',as_of:new Date().toISOString(),mapped_only:true,planned:[{shift_index:0,arrived_minute:0}],outside:[]};
      await r.fulfill({json:p}); aCompleted=true; return;
    }
    ++bRequests; await gateB;
    return r.fulfill({status:deniedStatus,json:{}});
  });
  try {
    await page.goto('/mobile');
    await page.getByRole('button',{name:'Расписание команды'}).click();
    const panel=page.getByRole('dialog');
    await expect(panel.getByText('Сотрудник А')).toBeVisible();
    await expect(panel.getByText('Загружаем явки…')).toBeVisible();
    await expect.poll(()=>aRequests).toBe(1);
    await expect(panel.getByText('подтверждено')).toHaveCount(0);
    await panel.locator('#team-roster-restaurant').selectOption('b');
    await expect(panel.getByText('Сотрудник Б')).toBeVisible();
    await expect.poll(()=>bRequests).toBe(1);
    releaseA(); await expect.poll(()=>aCompleted).toBe(true);
    await expect(panel.getByText('Сотрудник А')).toHaveCount(0);
    await expect(panel.getByText('подтверждено')).toHaveCount(0);
    releaseB();
    if(deniedStatus===403) await expect(panel.getByText('Расписание команды недоступно.')).toBeVisible();
    else await expect(panel).toHaveCount(0);
    await expect(page.getByText('Сотрудник Б')).toHaveCount(0);
  } finally { releaseA(); releaseB(); }
});
