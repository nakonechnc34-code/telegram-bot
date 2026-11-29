const {openAttendanceNavigation}=require('./attendance-navigation');
const { test, expect } = require('@playwright/test');

async function openRegistry(page, allowed = true, mixed = false) {
  const entries = [{kind:'employees',source:'old',target:'99',stale:true}];
  if (mixed) entries.push({kind:'restaurants',source:'old-restaurant',target:'a',stale:false});
  const history = [];
  const employees = [{id:'1',full_name:'Test Alpha',personnel_number:'021'},{id:'2',full_name:'Test Beta',personnel_number:'042'}];
  const restaurants = [{id:'a',name:'Test Restaurant'}];
  await page.addInitScript(() => sessionStorage.setItem('wokker_timesheet_token','test-token'));
  await page.route('**/api/timesheet/**', async route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    let data = {};
    if (path.endsWith('/restaurants')) data = {restaurants:[{key:'a',name:'Test Restaurant'}]};
    else if (path.endsWith('/matching')) {
      if (!allowed) return route.fulfill({status:403,json:{error:'Forbidden'}});
      if (req.method() !== 'GET') {
        const value = req.postDataJSON();
        const index = entries.findIndex(e => e.kind === value.kind && e.source === value.source);
        const previous = index < 0 ? null : entries[index].target;
        if (index >= 0) entries.splice(index,1);
        if (req.method() === 'POST') entries.push({...value,stale:false});
        history.unshift({...value,previous_target:previous,new_target:req.method()==='POST'?value.target:null,actor_id:1,created_at:'2026-11-28'});
      }
      data = {entries,history,employees,restaurants};
    } else data = {employees:[],restaurants:[],imports:[],history:[],records:[]};
    await route.fulfill({json:data});
  });
  await page.goto('/timesheet.html');
  await openAttendanceNavigation(page);
  await page.locator('nav [data-page="6"]').click();
}

test('matching registry search, create, update, delete and history', async ({page}) => {
  await openRegistry(page);
  await page.locator('#upload-matching-link').click();
  const registry = page.locator('#matching-registry');
  await expect(registry).toBeVisible();
  await expect(registry).toContainText('Устарело');
  await expect(page.locator('#registry-history-empty')).toBeVisible();
  await expect(page.locator('#registry-editor')).not.toHaveAttribute('open','');
  await page.locator('#registry-add').click();
  const search = page.locator('#registry-search');
  const target = registry.locator('select[name="target"]');
  await search.fill('Alpha');
  await expect(target.locator('option')).toHaveCount(2);
  await search.fill('042');
  await expect(target.locator('option')).toHaveCount(2);
  await target.selectOption('2');
  await registry.locator('input[name="source"]').fill('new');
  await registry.getByRole('button',{name:'Сохранить соответствие'}).click();
  const row = page.locator('#registry-rows tr').filter({hasText:'new'});
  await expect(row).toContainText('Активно');
  await expect(row.locator('td').nth(3)).toHaveText('Test Beta · 042');
  const listSearch = page.locator('#registry-list-search');
  await listSearch.fill('042');
  await expect(page.locator('#registry-rows tr:visible')).toHaveCount(1);
  await expect(row).toBeVisible();
  await listSearch.fill('missing');
  await expect(page.locator('#registry-rows tr:visible')).toHaveCount(0);
  await expect(page.locator('#registry-list-empty')).toBeVisible();
  await listSearch.fill('');
  await expect(page.locator('#registry-list-empty')).toBeHidden();
  await row.getByRole('button',{name:'Изменить'}).click();
  await target.selectOption('1');
  await registry.getByRole('button',{name:'Сохранить соответствие'}).click();
  await expect(row.locator('td').nth(2)).toHaveText('1');
  page.once('dialog', dialog => dialog.accept());
  await row.getByRole('button',{name:'Удалить'}).click();
  await expect(row).toHaveCount(0);
  await expect(page.locator('#registry-history tr')).toHaveCount(3);
  await expect(page.locator('#registry-history-empty')).toBeHidden();
  await expect(page.locator('#registry-history tr').first().locator('td').nth(5)).toHaveText('28.11.2026');
  await page.locator('#registry-add').click();
  await registry.locator('select[name="kind"]').selectOption('restaurants');
  await expect(target.locator('option[value="a"]')).toHaveText('Test Restaurant');
});

test('matching registry remains hidden on forbidden response', async ({page}) => {
  const response = page.waitForResponse(r => r.url().endsWith('/matching'));
  await openRegistry(page,false);
  expect((await response).status()).toBe(403);
  await expect(page.locator('#matching-registry')).toBeHidden();
});


test('partial archive requires successful preview before recovery', async ({page}) => {
  await openRegistry(page);
  let ready = false, resolved = false, saves = 0, rejectSave = true;
  await page.route('**/api/timesheet/import_attendance/partial_reports**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/preview')) return route.fulfill({json:{ok:ready,errors:ready?[]:['Не найден сотрудник']}});
    if (path.endsWith('/stage')) {
      saves++;
      if(rejectSave)return route.fulfill({status:409,json:{error:'Данные изменились'}});
      resolved = true;
      return route.fulfill({json:{ok:true,success_count:1}});
    }
    return route.fulfill({json:{records:[{id:7,created_at:'2026-11-28',resolved_at:resolved?'2026-11-28':null,diagnostics:{error_count:1,errors:['Не найден сотрудник'],matching:{employees:['external'],restaurants:[]}}}]}});
  });
  await page.locator('[data-upload=history]').click();
  await page.getByText('Отчёты с ошибками',{exact:true}).click();
  const panel = page.locator('#partial-report-list');
  await expect(panel).toContainText('Отчёт №7');
  await expect(panel.locator('.archive-card .badge.warn')).toHaveText('Ошибок: 1');
  await expect(panel).toContainText('28.11.2026');
  await panel.getByRole('button',{name:'Сопоставить сотрудника external'}).click();
  await expect(page.locator('#registry-form input[name="source"]')).toHaveValue('external');
  await openAttendanceNavigation(page);
  await page.locator('nav [data-page="10"]').click();
  const save = panel.getByRole('button',{name:'Сохранить исправленные часы'});
  await expect(save).toBeDisabled();
  await panel.getByRole('button',{name:'Повторная проверка'}).click();
  await expect(save).toBeDisabled();
  ready = true;
  await panel.getByRole('button',{name:'Повторная проверка'}).click();
  await expect(save).toBeEnabled();
  await save.click();
  await expect(panel).toContainText('Данные изменились');
  await expect(save).toBeDisabled();
  rejectSave=false;
  await panel.getByRole('button',{name:'Повторная проверка'}).click();
  await expect(save).toBeEnabled();
  await save.click();
  await expect(panel.locator('.archive-card .badge.ok')).toHaveText('Обработан');
  await expect(save).toHaveCount(0);
  await expect(panel.getByRole('button',{name:'Сопоставить сотрудника external'})).toHaveCount(0);
  expect(saves).toBe(2);
});

test('partial archive does not expose records on forbidden response', async ({page}) => {
  await openRegistry(page,false);
  await page.route('**/api/timesheet/import_attendance/partial_reports', route => route.fulfill({status:403,json:{error:'Forbidden'}}));
  await expect(page.getByText('Отчёты с ошибками',{exact:true})).toBeHidden();
});


test('upload persists selected restaurant ID even when names are equivalent', async ({page}) => {
  await page.addInitScript(() => sessionStorage.setItem('wokker_timesheet_token','test-token'));
  let target = null;
  await page.route('**/api/timesheet/**',async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/matching')) {
      if (route.request().method() === 'POST') {
        expect(route.request().postDataJSON()).toEqual({kind:'restaurants',source:'Белая Дача',target:'city-b'});
        target = 'city-b';
      }
      return route.fulfill({json:{entries:[],history:[],employees:[],restaurants:[
        {id:'city-a',name:'Москва Сити'},{id:'city-b',name:'МОСКВА  СИТИ'}
      ]}});
    }
    if (path.endsWith('/preview')) return route.fulfill({json:target ? {
      ok:true,matching:{employees:[],restaurants:[]},errors:[],total_minutes:240,
      records:[{personnel_number:'021',date:'2026-07-07',restaurant_key:target,shifts:['08:00-12:00'],minutes:240}]
    } : {ok:false,partial_allowed:true,records:[],matching:{employees:[],restaurants:['Белая Дача']},errors:['Неизвестный ресторан'],error_count:1,total_minutes:0}});
    return route.fulfill({json:{restaurants:[],employees:[],records:[]}});
  });
  await page.goto('/timesheet.html');
  await page.locator('aside [data-page="6"]').click();
  await page.locator('#import-form input[type=file]').setInputFiles({name:'attendance.xlsx',mimeType:'application/octet-stream',buffer:Buffer.from('xlsx')});
  await page.locator('#import-form button[type=submit]').click();
  await page.locator('#matching-fields select').selectOption('city-b');
  await page.locator('#matching-fields button').click();
  await expect(page.locator('#preview-summary')).toContainText('4 ч 0 мин');
  await expect(page.locator('#confirm-attendance')).toBeEnabled();
});


test('employee and restaurant registry sections show only their own kind', async ({page}) => {
  await openRegistry(page,true,true);
  await page.locator('#upload-matching-link').click();
  const rows = page.locator('#registry-rows tr');
  await expect(rows).toHaveCount(2);
  await page.locator('[data-settings=employees]').click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first().locator('td').first()).toHaveText('Сотрудник');
  await page.locator('[data-settings=restaurants]').click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first().locator('td').first()).toHaveText('Ресторан');
  await openAttendanceNavigation(page);
  await page.locator('nav [data-page="6"]').click();
  await page.locator('#upload-matching-link').click();
  await expect(rows).toHaveCount(2);
});
