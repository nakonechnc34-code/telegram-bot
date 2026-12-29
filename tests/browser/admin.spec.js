const { test, expect } = require('@playwright/test');

const admin = {
  full_name: 'Тестовый администратор', login: 'abc12',
  is_super_admin: true, permissions: {},
  workspace_permissions:{admin_access:'role',academy_access:'role',sales_access:'role',timesheet_access:'role',control_access:'role'},
};
async function mockBackend(page) {
  await page.route('**/api/admin/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/admin/login') {
      return route.fulfill({ json: { token: 'test-only-token' } });
    }
    if (path === '/api/admin/me') {
      return route.fulfill({ json: { profile: admin } });
    }
    // No production data is fetched. Each endpoint receives an empty fixture.
    return route.fulfill({ json: {
      users: [], doctors: [], tests: [], vaccines: [], news: [],
      standards: [], questions: [], restaurants: [], positions: [],
      citizenships: [], admins: [], reports: [], audit: [],
      items: [], data: [], summary: {},
    } });
  });
}
async function login(page) {
  await mockBackend(page);
  await page.goto('/admin.html');
  await page.locator('#login-login').fill('abc12');
  await page.locator('#login-password').fill('test-password');
  await page.locator('#login-btn').click();
  await expect(page.locator('#app')).toBeVisible();
}

test('login and employee tabs work with mocked API', async ({ page }) => {
  await login(page);
  await page.locator('.nav-item[data-page="users"]').click();
  await expect(page.locator('#users-search')).toBeVisible();
  await page.locator('#users-search').fill('Иванов');
  await page.locator('[data-tab="fired"]').click();
  await expect(page.locator('[data-tab="fired"]')).toHaveClass(/active/);
  await expect(page.locator('#page-content')).toHaveAttribute('data-page', 'users');
});

test('medbook test rules support no expiry and selected citizenships', async ({ page }) => {
  await login(page);
  const employees = [
    { user_id: 11, full_name: 'Тест Первый', position: 'Повар', medbook_status: 'invalid', medbook_issue_reasons: ['missing'] },
  ];
  const analysis = { id: 8, name: "Анализ «Тест»", validity_months: 12, requirement_scope: 'legacy', required: false };
  let saved;
  await page.route('**/api/admin/medbooks', r => r.fulfill({ json: { users: employees, tests: [analysis] } }));
  await page.route('**/api/admin/citizenships', r => r.fulfill({ json: { citizenships: [
    { id: 2, name: 'Тестовое гражданство 1' }, { id: 4, name: 'Тестовое гражданство 2' },
  ] } }));
  await page.route('**/api/admin/medbook/reference/update', r => {
    saved = r.request().postDataJSON();
    Object.assign(analysis, saved);
    return r.fulfill({ json: { ok: true } });
  });
  await page.route('**/api/admin/medbook/get', r => r.fulfill({ json: {
    user: employees[0], medbook: {}, tests: [{ ...analysis, required: true, status: 'missing' }],
  } }));
  await page.locator('.nav-item[data-page="medbooks"]').click();
  await page.getByRole('button', { name: 'Анализы', exact: true }).click();
  await page.getByRole('button', { name: 'Изменить', exact: true }).click();
  await expect(page.getByLabel('Кому обязателен')).toHaveValue('all');
  await page.getByLabel('Кому обязателен').selectOption('selected');
  await page.getByLabel('Без срока действия').check();
  await expect(page.getByLabel('Срок действия (месяцев)')).toBeDisabled();
  await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
  await expect(page.locator('#med-dir-error')).toHaveText('Выберите хотя бы одно гражданство');
  expect(saved).toBeUndefined();
  await page.getByRole('checkbox', { name: 'Тестовое гражданство 2' }).check();
  await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
  await expect(page.locator('#med-content')).toContainText('По гражданству (1)');
  await expect(page.locator('#med-content')).toContainText('Без срока');
  expect(saved).toEqual({ type: 'test', id: 8, name: 'Анализ «Тест»', validity_months: null, requirement_scope: 'selected', citizenship_ids: [4] });
  await page.locator('[data-mt="staff"]').click();
  await page.getByRole('button', { name: 'Изменить', exact: true }).click();
  await expect(page.getByLabel('Анализ «Тест» *', { exact: true })).toBeVisible();
  await expect(page.locator('#modal-body')).toContainText('Обязательный анализ не внесён');
  await expect(page.locator('#modal-body')).toContainText('Без срока действия');
});

test('medical book tabs and empty states render', async ({ page }) => {
  await login(page);
  await page.locator('.nav-item[data-page="medbooks"]').click();
  for (const tab of ['staff', 'doctors', 'tests', 'vaccines']) {
    await page.locator('[data-mt="' + tab + '"]').click();
    await expect(page.locator('[data-mt="' + tab + '"]')).toHaveClass(/active/);
  }
});

test('mobile navigation opens, switches page and closes', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  await page.locator('#hamburger').click();
  await expect(page.locator('#sidebar')).toHaveClass(/sidebar--open/);
  await page.locator('.nav-item[data-page="users"]').click();
  await expect(page.locator('#page-content')).toHaveAttribute('data-page', 'users');
  await expect(page.locator('#sidebar')).not.toHaveClass(/sidebar--open/);
});

test('restricted admin cannot see administrator navigation', async ({ page }) => {
  await mockBackend(page);
  await page.route('**/api/admin/me', route => route.fulfill({
    json: { profile: { ...admin, is_super_admin: false, is_hr: false, position: 'Менеджер' } },
  }));
  await page.goto('/admin.html');
  await page.locator('#login-login').fill('abc12');
  await page.locator('#login-password').fill('test-password');
  await page.locator('#login-btn').click();
  await expect(page.locator('#app')).toBeVisible();
  await expect(page.locator('#nav-admins')).toBeHidden();
});

test('Workspace search routes through existing navigation and closes', async ({ page }) => {
  await login(page);
  await page.keyboard.press('Control+k');
  const dialog = page.getByRole('dialog', { name: 'Поиск разделов' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('searchbox').fill('Сотрудники');
  await expect(dialog.getByRole('button', { name: 'Сотрудники', exact: true })).toBeVisible();
  await dialog.getByRole('searchbox').press('Enter');
  await expect(dialog).not.toBeVisible();
  await expect(page.locator('#users-search')).toBeVisible();
  await expect(page.locator('#page-content')).toHaveAttribute('data-page', 'users');
});

test('Workspace search cannot expose hidden administrator navigation', async ({ page }) => {
  await mockBackend(page);
  await page.route('**/api/admin/me', route => route.fulfill({
    json: { profile: { ...admin, is_super_admin: false, is_hr: false, position: 'Менеджер' } },
  }));
  await page.goto('/admin.html');
  await page.locator('#login-login').fill('abc12');
  await page.locator('#login-password').fill('test-password');
  await page.locator('#login-btn').click();
  await expect(page.locator('#app')).toBeVisible();
  await page.locator('#workspace-search').click();
  const dialog = page.getByRole('dialog', { name: 'Поиск разделов' });
  await dialog.getByRole('searchbox').fill('Администраторы');
  await expect(dialog.getByText('Раздел не найден')).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Администраторы', exact: true })).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
});

test('Workspace navigation does not open on login screen', async ({ page }) => {
  await page.goto('/admin.html');
  await page.keyboard.press('Control+k');
  await expect(page.getByRole('dialog', { name: 'Поиск разделов' })).not.toBeVisible();
});

const workspacePermissions = [{"key":"users_create","label":"Добавлять сотрудников"},{"key":"users_edit","label":"Редактировать сотрудников"},{"key":"users_fire","label":"Увольнять сотрудников"},{"key":"citizenships_edit","label":"Управлять гражданствами"},{"key":"medbook_edit","label":"Заполнять медкнижки"},{"key":"medbook_doctors_manage","label":"Врачи: добавление и сроки"},{"key":"medbook_tests_manage","label":"Анализы: добавление и сроки"},{"key":"medbook_vaccines_manage","label":"Прививки: добавление и сроки"},{"key":"restaurant_tu","label":"Менять ТУ у ресторанов"},{"key":"restaurant_create","label":"Добавлять рестораны"},{"key":"restaurant_edit","label":"Редактировать рестораны"},{"key":"standards_edit","label":"Предлагать стандарты"},{"key":"checklist_create","label":"Создавать чек-листы"},{"key":"checklist_edit","label":"Редактировать чек-листы"},{"key":"news_write","label":"Писать новости"},{"key":"news_edit","label":"Редактировать новости"},{"key":"news_suggest","label":"Предлагать новости"},{"key":"faq_edit","label":"Редактировать FAQ"},{"key":"positions_edit","label":"Управлять должностями"},{"key":"questions_reply","label":"Отвечать на вопросы"},{"key":"certification_edit","label":"Управлять вопросами сертификации"},{"key":"academy_edit","label":"Управлять Академией"},{"key":"timesheet_access","label":"Доступ к Табелю"},{"key":"sales_access","label":"Доступ к WOKKER Sales"},{"key":"control_access","label":"Доступ к WOKKER CONTROL"},{"key":"control_view_all","label":"CONTROL: просмотр всех ресторанов"},{"key":"control_manage","label":"CONTROL: управление в пределах своих ресторанов"}].concat([
  {key:'admin_access',label:'Вход в WOKKER User Admin'},
  {key:'academy_access',label:'Вход в WOKKER Academy'},
  {key:'control_receipts_view',label:'CONTROL: просмотр и скачивание чеков'}
]);
test('permission editor keeps hidden selections and submits existing server keys only', async ({ page }) => {
  await login(page);
  await page.route('**/api/admin/admins', route => route.fulfill({ json: { admins: [
    { user_id: 17, full_name:'Тестовый менеджер', login:'def34', is_super_admin:false, permissions:{users_create:true,news_write:true} },
    { user_id: 1, full_name:'Супер', login:'abc12', is_super_admin:true, permissions:{} }
  ] }}));
  await page.route('**/api/admin/permissions-list', route => route.fulfill({json:{permissions:workspacePermissions}}));
  let saved;
  await page.route('**/api/admin/set-permissions', route => { saved=route.request().postDataJSON(); return route.fulfill({json:{ok:true}}); });
  await page.locator('.nav-item[data-page="admins"]').click();
  await expect(page.getByRole('button',{name:'Права',exact:true})).toHaveCount(1);
  await page.getByRole('button',{name:'Права',exact:true}).click();
  await expect(page.locator('.perm-checkbox')).toHaveCount(30);
  await expect(page.locator('#perm-count')).toHaveText('Назначено 2 из 30');
  await expect(page.locator('#perm-save')).toBeDisabled();
  await page.locator('#perm-search').fill('доступ к wokker sales');
  await page.locator('.perm-checkbox[value="sales_access"]').check();
  await expect(page.locator('#perm-count')).toHaveText('Назначено 3 из 30');
  await page.locator('#perm-search').clear();
  await page.locator('#perm-assigned').check();
  await page.locator('.perm-checkbox[value="users_create"]').uncheck();
  await expect(page.locator('#perm-count')).toHaveText('Назначено 2 из 30');
  page.once('dialog', d=>d.accept());
  await page.locator('#perm-save').click();
  await expect.poll(()=>saved).toEqual({user_id:17,permissions:{news_write:true,sales_access:true}});
  await expect(page.locator('#modal-overlay')).not.toBeVisible();
});
test('dashboard quick links respect existing hidden administrator navigation', async ({page}) => {
  await mockBackend(page);
  await page.route('**/api/admin/me', route=>route.fulfill({json:{profile:{...admin,is_super_admin:false,is_hr:false,position:'Менеджер'}}}));
  await page.goto('/admin.html');
  await page.locator('#login-login').fill('abc12');
  await page.locator('#login-password').fill('test-password');
  await page.locator('#login-btn').click();
  await expect(page.locator('.workspace-quick')).toBeVisible();
  await expect(page.locator('.workspace-quick [data-sd-page="admins"]')).toBeHidden();
  await page.locator('.workspace-quick [data-sd-page="users"]').click();
  await expect(page.locator('#users-search')).toBeVisible();
});

const workspaceRestaurants = [
  {key:'r1',name:'Ресторан Тест 1',address:'Тестовый адрес',phone:'123',hours:'10–22',org:'Тест',territory_manager_name:'Тест ТУ',territory_manager_id:7,force_status:'open'},
  {key:'r2',name:'Ресторан Тест 2',force_status:'closed'}
];
const workspaceUsers = [
  {user_id:11,login:'aaa11',full_name:'Тест Первый',position:'Повар',restaurant_key:'r1',restaurant_name:'Ресторан Тест 1',personnel_number:'123',payment_type:'hourly'},
  {user_id:12,login:'bbb12',full_name:'Тест Второй',position:'Кассир',restaurant_key:'r2',restaurant_name:'Ресторан Тест 2'}
];
async function workspaceRecordFixtures(page, restaurants=workspaceRestaurants){
  await page.route('**/api/admin/restaurants', route=>route.fulfill({json:{restaurants,tu_candidates:[]}}));
  await page.route('**/api/admin/users', route=>route.fulfill({json:{users:workspaceUsers}}));
}
test('linked cards use server records and restaurant key filter',async({page})=>{
  await login(page);
  await workspaceRecordFixtures(page);
  await page.locator('.nav-item[data-page="users"]').click();
  await page.getByRole('button',{name:'Тест Первый',exact:true}).click();
  await expect(page.locator('#modal-title')).toHaveText('Карточка сотрудника');
  await expect(page.locator('#modal-body')).toContainText('123');
  await page.locator('#workspace-user-restaurant').click();
  await expect(page.locator('#modal-title')).toHaveText('Карточка ресторана');
  await expect(page.locator('#modal-body')).toContainText('Тестовый адрес');
  await page.locator('#workspace-restaurant-team').click();
  await expect(page.getByRole('combobox',{name:'Ресторан',exact:true})).toHaveValue('r1');
  await expect(page.getByRole('button',{name:'Тест Первый',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Тест Второй',exact:true})).toHaveCount(0);
  await page.locator('#users-reset-filters').click();
  await expect(page.getByRole('button',{name:'Тест Второй',exact:true})).toBeVisible();
});
test('linked cards never fabricate missing restaurants or grant edit rights',async({page})=>{
  await mockBackend(page);
  await page.route('**/api/admin/me',route=>route.fulfill({json:{profile:{...admin,is_super_admin:false,is_hr:false,permissions:{},position:'Менеджер'}}}));
  await workspaceRecordFixtures(page,[workspaceRestaurants[0]]);
  await page.goto('/admin.html');
  await page.locator('#login-login').fill('abc12');
  await page.locator('#login-password').fill('test-password');
  await page.locator('#login-btn').click();
  await expect(page.locator('#app')).toBeVisible();
  await page.locator('.nav-item[data-page="users"]').click();
  await page.getByRole('button',{name:'Тест Второй',exact:true}).click();
  await expect(page.locator('#workspace-user-edit')).toHaveCount(0);
  await page.locator('#workspace-user-restaurant').click();
  await expect(page.locator('#page-content')).toHaveAttribute('data-page','restaurants');
  await expect(page.getByText('Ресторан недоступен или не найден',{exact:true})).toBeVisible();
  await expect(page.locator('#modal-overlay')).not.toBeVisible();
  await page.getByRole('button',{name:'Ресторан Тест 1',exact:true}).click();
  await expect(page.locator('#workspace-restaurant-edit')).toHaveCount(0);
  await expect(page.locator('#workspace-restaurant-tu')).toHaveCount(0);
});

const workspaceMedUsers=[
 {user_id:11,full_name:'Тест Первый',position:'Повар',restaurant_name:'Ресторан Тест 1',medbook_status:'invalid'},
 {user_id:12,full_name:'Тест Второй',position:'Кассир',restaurant_name:'Ресторан Тест 2',medbook_status:'ok'},
 {user_id:13,full_name:'Тест Третий',position:'Повар',restaurant_name:'Ресторан Тест 1',medbook_status:'expiring'}
];
test('document center filters by server status and restaurant, with reset',async({page})=>{
 await login(page);
 await page.route('**/api/admin/medbooks',route=>route.fulfill({json:{users:workspaceMedUsers,doctors:[],tests:[],vaccines:[]}}));
 await page.locator('.nav-item[data-page="medbooks"]').click();
 await expect(page.locator('#med-count')).toHaveText('Показано 3 из 3');
 await page.locator('[data-med-status="invalid"]').click();
 await expect(page.locator('#med-count')).toHaveText('Показано 1 из 3');
 await expect(page.locator('#med-users-table')).toContainText('Тест Первый');
 await expect(page.locator('#med-users-table')).not.toContainText('Тест Второй');
 await page.locator('#med-reset').click();
 await page.locator('#med-restaurant').selectOption('Ресторан Тест 1');
 await page.locator('#med-priority').check();
 await expect(page.locator('#med-users-table tr').first()).toContainText('Тест Первый');
 await expect(page.locator('#med-count')).toHaveText('Показано 2 из 3');
 await page.locator('#med-search').fill('Третий');
 await expect(page.locator('#med-count')).toHaveText('Показано 1 из 3');
});
test('document center refresh keeps filtered rows visible and fails closed on revoked access',async({page})=>{
 await login(page);
 let release,gate=null,denied=false,users=workspaceMedUsers;
 await page.route('**/api/admin/medbooks',async route=>{
   if(gate)await gate;
   if(denied)return route.fulfill({status:403,json:{error:'forbidden'}});
   return route.fulfill({json:{users,doctors:[],tests:[],vaccines:[]}});
 });
 await page.locator('.nav-item[data-page="medbooks"]').click();
 await page.locator('#med-search').fill('Первый');
 await page.locator('#med-restaurant').selectOption('Ресторан Тест 1');
 await expect(page.locator('#med-users-table')).toContainText('Тест Первый');
 gate=new Promise(resolve=>{release=resolve;});
 const navigations=[];page.on('framenavigated',frame=>{if(frame===page.mainFrame())navigations.push(frame.url());});
 try{
   await page.locator('#med-refresh').click();
   await expect(page.locator('#med-refresh-status')).toContainText('показаны предыдущие данные');
   await expect(page.locator('#med-users-table')).toContainText('Тест Первый');
   await expect(page.locator('#med-search')).toHaveValue('Первый');
   await expect(page.locator('#med-restaurant')).toHaveValue('Ресторан Тест 1');
   await expect(page.locator('#med-content .table-wrap')).toHaveAttribute('inert','');
   expect(navigations).toEqual([]);
   users=workspaceMedUsers.map(u=>u.user_id===11?{...u,medbook_status:'ok'}:u);
 }finally{release();gate=null;}
 await expect(page.locator('#med-refresh-status')).toHaveText('Список обновлён');
 await expect(page.locator('#med-users-table')).toContainText('Действительна');
 await expect(page.locator('#med-search')).toHaveValue('Первый');
 await expect(page.locator('#med-restaurant')).toHaveValue('Ресторан Тест 1');
 denied=true;await page.locator('#med-refresh').click();
 await expect(page.locator('#page-content')).toContainText('Нет доступа к медицинским книжкам');
 await expect(page.locator('#med-users-table')).toHaveCount(0);
 expect(navigations).toEqual([]);
});
test('employee link uses fresh authorized document list and never opens missing record',async({page})=>{
 await login(page);
 await page.route('**/api/admin/users',route=>route.fulfill({json:{users:[{...workspaceUsers[0],medbook_status:'invalid'}]}}));
 await page.route('**/api/admin/medbooks',route=>route.fulfill({json:{users:[workspaceMedUsers[1]],doctors:[],tests:[],vaccines:[]}}));
 await page.locator('.nav-item[data-page="users"]').click();
 await page.getByRole('button',{name:'Тест Первый',exact:true}).click();
 await page.locator('#workspace-user-medbook').click();
 await expect(page.locator('#med-count')).toHaveText('Показано 0 из 1');
 await expect(page.locator('#med-users-table')).not.toContainText('Тест Второй');
 await page.locator('#med-reset').click();
 await expect(page.locator('#med-count')).toHaveText('Показано 1 из 1');
});
test('document center respects server rejection and does not display fixture data',async({page})=>{
 await login(page);
 await page.route('**/api/admin/medbooks',route=>route.fulfill({status:403,json:{error:'forbidden'}}));
 await page.locator('.nav-item[data-page="medbooks"]').click();
 await expect(page.getByText('Нет доступа к медицинским книжкам',{exact:true})).toBeVisible();
 await expect(page.locator('#med-users-table')).toHaveCount(0);
});

test('workspace appearance persists across reload without changing navigation or data permissions', async({page})=>{
    await login(page);
    await page.locator('#workspace-settings').click();
    const settings=page.getByRole('dialog',{name:'Рабочее пространство'});
    await expect(settings).toBeVisible();
    await settings.getByRole('radio',{name:'Тёмная'}).check();
    await settings.getByRole('radio',{name:'Компактная'}).check();
    await settings.getByRole('checkbox',{name:'Открытые вопросы'}).uncheck();
    await settings.getByRole('button',{name:'Сохранить'}).click();
    await expect(page.locator('html')).toHaveAttribute('data-workspace-theme','dark');
    await expect(page.locator('[data-workspace-block="questions"]')).toBeHidden();
    await expect(page.locator('#stat-active')).toBeVisible();
    const prefs=await page.evaluate(()=>JSON.parse(localStorage.getItem('wokker_workspace_appearance_v1')));
    expect(prefs).toEqual({theme:'dark',density:'compact',quick:true,questions:false,employees:true});
    await page.reload();
    await expect(page.locator('#app')).toBeVisible();
    await expect(page.locator('html')).toHaveAttribute('data-workspace-density','compact');
    await expect(page.locator('html')).toHaveAttribute('data-workspace-theme','dark');
    await expect(page.locator('[data-workspace-block="questions"]')).toBeHidden();
    await page.locator('#workspace-settings').click();
    await settings.getByRole('button',{name:'Сбросить'}).click();
    await settings.getByRole('button',{name:'Сохранить'}).click();
    await expect(page.locator('html')).toHaveAttribute('data-workspace-theme','light');
    await expect(page.locator('[data-workspace-block="questions"]')).toBeVisible();
});
test('workspace appearance cancel does not persist draft settings',async({page})=>{
    await login(page);
    await page.locator('#workspace-settings').click();
    const settings=page.getByRole('dialog',{name:'Рабочее пространство'});
    await settings.getByRole('radio',{name:'Тёмная'}).check();
    await page.keyboard.press('Escape');
    await expect(settings).not.toBeVisible();
    await expect(page.locator('html')).toHaveAttribute('data-workspace-theme','light');
    await page.locator('#workspace-settings').click();
    await expect(settings.getByRole('radio',{name:'Светлая'})).toBeChecked();
});

test('workspace session rejection clears old sensitive modal and page content',async({page})=>{
    await login(page);
    await page.route('**/api/admin/users',route=>route.fulfill({json:{users:[{user_id:11,login:'aaa11',full_name:'Тест Первый',position:'Повар'}]}}));
    await page.locator('.nav-item[data-page="users"]').click();
    await page.getByRole('button',{name:'Тест Первый',exact:true}).click();
    await expect(page.locator('#modal-overlay')).toBeVisible();
    await page.route('**/api/admin/me',route=>route.fulfill({status:401,json:{error:'unauthorized'}}));
    await page.evaluate(async()=>{try{await api('/api/admin/me',{});}catch(_){}});
    await expect(page.locator('#login-screen')).toBeVisible();
    await expect(page.locator('#modal-overlay')).not.toBeVisible();
    await expect(page.locator('#modal-body')).toBeEmpty();
    await expect(page.locator('#page-content')).toBeEmpty();
});

test('overview priority tabs use summary counts and existing navigation',async({page})=>{
    await login(page);
    await page.route('**/api/admin/dashboard/summary',route=>route.fulfill({json:{stats:{active:16,medbooks_alert:7,news_pending:2,standards_pending:1,questions_open:3},questions:[],users:[]}}));
    await page.locator('#sd-refresh').click();
    await expect(page.locator('#wk-doc-alerts')).toHaveText('7');
    await page.locator('[data-attention="news"]').click();
    await expect(page.locator('#wk-attention-list')).toContainText('На модерации: 2');
    await expect(page.locator('#wk-attention-list')).not.toContainText('Медицинские книжки');
    await page.locator('#wk-attention-list').getByRole('button',{name:/Новости/}).click();
    await expect(page.locator('#page-content')).toHaveAttribute('data-page','news');
});

test('overview document distribution is based on server counts, including empty populations',async({page})=>{
    await login(page);
    let breakdown={ok:9,expiring:5,invalid:2};
    await page.route('**/api/admin/dashboard/summary',route=>route.fulfill({json:{stats:{active:16,medbooks_alert:breakdown.expiring+breakdown.invalid},medbook_breakdown:breakdown,questions:[],users:[]}}));
    await page.locator('#sd-refresh').click();
    await expect(page.locator('#wk-doc-chart')).toBeVisible();
    await expect(page.locator('#wk-doc-ring')).toBeVisible();
    await expect(page.locator('#wk-doc-valid-total')).toHaveText('9 из 16');
    await expect(page.locator('#wk-doc-inv')).toHaveText('2');
    breakdown={ok:0,expiring:0,invalid:0};
    await page.locator('#sd-refresh').click();
    await expect(page.locator('#wk-doc-valid-total')).toHaveText('0 из 0');
    await expect(page.locator('#wk-doc-ring')).toHaveClass(/wk-doc-empty/);
});

test('workspace news preview is inert and retains the original save payload',async({page})=>{
    await login(page);
    let payload;
    await page.route('**/api/admin/news/add',route=>{payload=route.request().postDataJSON();return route.fulfill({json:{ok:true}});});
    await page.locator('.nav-item[data-page="news"]').click();
    await page.getByRole('button',{name:'Создать',exact:true}).click();
    await page.locator('#n-title').fill('Тест новости');
    await page.locator('#n-body').fill('<img src=x onerror=alert(1)>');
    await expect(page.locator('#wk-preview-title')).toHaveText('Тест новости');
    await expect(page.locator('#wk-preview-content')).toContainText('<img src=x onerror=alert(1)>');
    await expect(page.locator('#wk-preview-content img')).toHaveCount(0);
    await page.locator('#create-news-btn').click();
    await expect.poll(()=>payload?.title).toBe('Тест новости');
    expect(payload.body).toBe('<img src=x onerror=alert(1)>');
});
test('workspace standard table preview follows pasted data and cell edits',async({page})=>{
    await login(page);
    await page.locator('.nav-item[data-page="standards"]').click();
    await page.getByRole('button',{name:'Создать',exact:true}).click();
    await page.locator('#std-title').fill('Тест стандарта');
    await page.locator('#std-content-type').selectOption('table');
    await page.locator('#paste-table-area').fill('Продукт\tВес\nРис\t100');
    await expect(page.locator('#wk-preview-content table')).toContainText('Рис');
    await page.locator('#table-editor-rows tr input').last().fill('150');
    await expect(page.locator('#wk-preview-content table')).toContainText('150');
});
test('workspace employee directory search forwards query to existing server list',async({page})=>{
    await login(page);
    const searches = [];
    await page.route('**/api/admin/users',route=>{searches.push(route.request().postDataJSON().search);return route.fulfill({json:{users:[]}});});
    await page.keyboard.press('Control+k');
    await page.locator('[data-wk-search-mode="users"]').click();
    await page.getByRole('searchbox').fill('Иванов');
    await page.getByRole('button',{name:'Найти сотрудников: Иванов'}).click();
    await expect(page.locator('#users-search')).toHaveValue('Иванов');
    await expect.poll(()=>searches).toContain('Иванов');
});

test('workspace matrix distinguishes HR inherited rights from explicit Sales access',async({page})=>{
    await login(page);
    await page.route('**/api/admin/admins',route=>route.fulfill({json:{admins:[
        {user_id:1,full_name:'Тест Супер',is_super_admin:true,permissions:{},workspace_permissions:{sales_access:'role',timesheet_access:'role'}},
        {user_id:2,full_name:'Тест HR',position:'HR',permissions:{},workspace_permissions:{sales_access:'none',timesheet_access:'none'}},
        {user_id:3,full_name:'Тест Менеджер',position:'Менеджер',permissions:{sales_access:true,timesheet_access:true},workspace_permissions:{sales_access:'direct',timesheet_access:'direct'}}
    ]}}));
    await page.route('**/api/admin/permissions-list',route=>route.fulfill({json:{permissions:workspacePermissions}}));
    await page.locator('.nav-item[data-page="admins"]').click();
    await page.locator('#workspace-permission-matrix').click();
    await expect(page.locator('.workspace-matrix tbody tr')).toHaveCount(30);
    await expect(page.locator('[data-wk-perm="sales_access"] td')).toHaveText(['По роли','Нет','Назначено']);
    await expect(page.locator('[data-wk-perm="timesheet_access"] td')).toHaveText(['По роли','Нет','Назначено']);
    await page.locator('#wk-matrix-filter').fill('sales_access');
    await expect(page.locator('.workspace-matrix tbody tr:visible')).toHaveCount(1);
});
test('workspace platform launcher uses independent URLs without transferring tokens',async({page})=>{
    await login(page);
    await page.locator('#workspace-platforms').click();
    const dialog=page.getByRole('dialog',{name:'Платформы WOKKER'});
    await expect(dialog.getByRole('link',{name:/WOKKER Sales/})).toHaveAttribute('href','/sales');
    await expect(dialog.getByRole('link',{name:/WOKKER Табель/})).toHaveAttribute('href','/timesheet');
    await expect(dialog.getByRole('link',{name:/WOKKER Control/})).toHaveAttribute('href','/control');
    await expect(dialog.getByRole('link',{name:/WOKKER Sales/})).toHaveAttribute('rel','noopener noreferrer');
});
test('workspace platform launcher does not inherit Sales access for HR',async({page})=>{
    await mockBackend(page);
    await page.route('**/api/admin/me',route=>route.fulfill({json:{profile:{...admin,is_super_admin:false,position:'HR',is_hr:true,permissions:{},workspace_permissions:{admin_access:'direct',academy_access:'none',sales_access:'none',timesheet_access:'direct',control_access:'none'}}}}));
    await page.goto('/admin.html');
    await page.locator('#login-login').fill('abc12');await page.locator('#login-password').fill('test-password');await page.locator('#login-btn').click();
    await expect(page.locator('#app')).toBeVisible();
    await page.locator('#workspace-platforms').click();
    const dialog=page.getByRole('dialog',{name:'Платформы WOKKER'});
    await expect(dialog.getByRole('link',{name:/WOKKER Sales/})).toHaveCount(0);
    await expect(dialog.getByRole('link',{name:/WOKKER Табель/})).toHaveAttribute('href','/timesheet');
});

test('workspace columns persist independently of retired saved views',async({page})=>{
    await page.addInitScript(()=>{
        if(!localStorage.getItem('workspace-test-seeded')){
            localStorage.setItem('workspace-test-seeded','1');
            localStorage.setItem('wokker_workspace_views_v1',JSON.stringify({columns:[2],employees:'fired',med:{status:'invalid',priority:true}}));
            localStorage.setItem('wokker_workspace_views_extra_v1',JSON.stringify({employees:{2:'fired'}}));
        }
    });
    await login(page);
    await workspaceRecordFixtures(page);
    await page.locator('.nav-item[data-page="users"]').click();
    await expect(page.getByRole('button',{name:'Тест Первый',exact:true})).toBeVisible();
    await expect(page.locator('#users-table tr').first().locator('td').nth(2)).toBeHidden();
    await expect(page.locator('[data-tab="active"]')).toHaveClass(/active/);
    await expect(page.locator('#wk-users-view-slot,#wk-users-view-save,#wk-users-view-load,#wk-users-view-reset')).toHaveCount(0);
    await page.locator('#wk-users-columns summary').click();
    await page.locator('[data-wk-column="2"]').check();
    await page.locator('[data-wk-column="3"]').uncheck();
    await expect(page.locator('#users-table tr').first().locator('td').nth(3)).toBeHidden();
    const prefs=await page.evaluate(()=>[JSON.parse(localStorage.getItem('wokker_workspace_columns_v1')),localStorage.getItem('wokker_workspace_views_v1'),localStorage.getItem('wokker_workspace_views_extra_v1')]);
    expect(prefs).toEqual([[3],null,null]);
    await page.locator('.nav-item[data-page="dashboard"]').click();
    await page.locator('.nav-item[data-page="users"]').click();
    await expect(page.locator('#users-table tr').first().locator('td').nth(3)).toBeHidden();
});
test('workspace medical filters work without saved-view controls',async({page})=>{
    await login(page);
    await page.route('**/api/admin/medbooks',route=>route.fulfill({json:{users:workspaceMedUsers,doctors:[],tests:[],vaccines:[]}}));
    await page.locator('.nav-item[data-page="medbooks"]').click();
    await expect(page.locator('#wk-med-view-slot,#wk-med-view-save,#wk-med-view-load,#wk-med-view-reset')).toHaveCount(0);
    await page.locator('[data-med-status="invalid"]').click();
    await page.locator('#med-priority').check();
    await expect(page.locator('#med-count')).toHaveText('Показано 1 из 3');
    await page.locator('#med-search').fill('Тест Первый');
    await page.locator('#med-reset').click();
    await expect(page.locator('#med-count')).toHaveText('Показано 3 из 3');
    await expect(page.locator('#med-priority')).not.toBeChecked();
    for(const tab of ['doctors','tests','vaccines','staff']){
        await page.locator('[data-mt="'+tab+'"]').click();
        await expect(page.locator('.workspace-view-slot,[id^="wk-med-view-"]')).toHaveCount(0);
    }
});
test('workspace unsaved editor dismissal requires confirmation but successful save closes',async({page})=>{
    await login(page);
    await page.locator('.nav-item[data-page="news"]').click();
    await page.getByRole('button',{name:'Создать',exact:true}).click();
    await page.locator('#n-title').fill('Несохранённая новость');
    page.once('dialog',d=>d.dismiss());
    await page.locator('#modal-close').click();
    await expect(page.locator('#n-title')).toHaveValue('Несохранённая новость');
    await page.locator('#n-body').fill('Текст новости');
    await page.locator('#create-news-btn').click();
    await expect(page.locator('#modal-overlay')).not.toBeVisible();
    await page.getByRole('button',{name:'Создать',exact:true}).click();
    await page.locator('#n-title').fill('Черновик');
    page.once('dialog',d=>d.accept());
    await page.keyboard.press('Escape');
    await expect(page.locator('#modal-overlay')).not.toBeVisible();
});
test('workspace audit filters operate on returned entries',async({page})=>{
    await login(page);
    await page.route('**/api/admin/audit',route=>route.fulfill({json:{audit:[{action:'set_permissions',target_type:'user',target_id:'2',details:'users_edit'},{action:'change_password',target_type:'user',target_id:'3',details:''}]}}));
    await page.locator('.nav-item[data-page="audit"]').click();
    await expect(page.locator('#wk-audit-count')).toContainText('2 из 2');
    await page.locator('#wk-audit-action').selectOption('set_permissions');
    await expect(page.locator('#wk-audit-count')).toContainText('1 из 2');
    await page.locator('#wk-audit-search').fill('нет совпадений');
    await expect(page.locator('#wk-audit-count')).toContainText('0 из 2');
    await page.locator('#wk-audit-reset').click();
    await expect(page.locator('#wk-audit-count')).toContainText('2 из 2');
});

test('workspace permission cells use server values rather than trusting client grants',async({page})=>{
    await login(page);
    const results=await page.evaluate(()=>{
        const user={is_super_admin:true,permissions:{control_access:true},workspace_permissions:{control_access:'none',control_view_all:'direct',control_manage:'bad'}};
        return ['control_access','control_view_all','control_manage','sales_access'].map(k=>workspacePermissionCell(user,k));
    });
    expect(results).toEqual(['none','direct','unknown','unknown']);
});
test('workspace launcher fails closed if the server permission summary is absent',async({page})=>{
    await mockBackend(page);
    await page.route('**/api/admin/me',route=>route.fulfill({json:{profile:{full_name:'Тест',login:'abc12',is_super_admin:true,permissions:{}}}}));
    await page.goto('/admin.html');
    await page.locator('#login-login').fill('abc12');await page.locator('#login-password').fill('test-password');await page.locator('#login-btn').click();
    await expect(page.locator('#app')).toBeVisible();
    await page.locator('#workspace-platforms').click();
    const dialog=page.getByRole('dialog',{name:'Платформы WOKKER'});
    await expect(dialog.getByRole('link',{name:/WOKKER (Sales|Табель|Control)/})).toHaveCount(0);
    await expect(dialog.getByText('Доступ не подтверждён')).toHaveCount(4);
});

test('workspace batch moderation sends only selected pending items',async({page})=>{
    await login(page);
    let submitted,release;const gate=new Promise(resolve=>{release=resolve;});
    await page.route('**/api/admin/news',async route=>{
        if(submitted)await gate;
        return route.fulfill({json:{news:submitted?[]:[{id:1,title:'Новость A',status:'pending'},{id:2,title:'Новость B',status:'pending'},{id:3,title:'Опубликованная',status:'published'}]}});
    });
    await page.route('**/api/admin/content/moderate-batch',route=>{
        submitted=route.request().postDataJSON();return route.fulfill({json:{ok:true,updated:1}});
    });
    await page.locator('.nav-item[data-page="news"]').click();
    await expect(page.locator('[data-wk-batch-id]')).toHaveCount(2);
    await page.locator('[data-wk-batch-id="2"]').check();
    page.once('dialog',d=>d.accept());
    await page.locator('[data-wk-batch-action="approve"]').click();
    try{
        await expect.poll(()=>submitted).toEqual({kind:'news',action:'approve',ids:[2]});
        await expect(page.locator('#wk-batch-status')).toContainText('показаны предыдущие данные');
        await expect(page.locator('#news-table')).toContainText('Опубликованная');
        await expect(page.locator('[data-wk-batch-id]')).toHaveCount(2);
        await expect(page.locator('[data-wk-batch-action="approve"]')).toBeDisabled();
    }finally{release();}
    await expect(page.locator('[data-wk-batch-id]')).toHaveCount(0);
});
test('workspace batch conflict requires refresh and does not retry',async({page})=>{
    await login(page);
    let calls=0;
    await page.route('**/api/admin/standards',route=>route.fulfill({json:{standards:[{id:1,title:'Стандарт A',status:'pending'}]}}));
    await page.route('**/api/admin/content/moderate-batch',route=>{calls++;return route.fulfill({status:409,json:{error:'moderation_conflict'}});});
    await page.locator('.nav-item[data-page="standards"]').click();
    await page.locator('#wk-batch-all').check();
    page.once('dialog',d=>d.accept());
    await page.locator('[data-wk-batch-action="reject"]').click();
    await expect(page.locator('#wk-batch-status')).toContainText('Обновите список');
    await expect(page.locator('[data-wk-batch-action="reject"]')).toBeDisabled();
    expect(calls).toBe(1);
});

test('workspace overview opens the exact medical status and keeps account exit visible',async({page})=>{
    await login(page);
    await page.route('**/api/admin/dashboard/summary',route=>route.fulfill({json:{stats:{active:3,medbooks_alert:2,news_pending:0,standards_pending:0,questions_open:0},medbook_breakdown:{ok:1,expiring:1,invalid:1},questions:[],users:[]}}));
    await page.route('**/api/admin/medbooks',route=>route.fulfill({json:{users:workspaceMedUsers,doctors:[],tests:[],vaccines:[]}}));
    await page.locator('#sd-refresh').click();
    await expect(page.locator('#wk-overview-role')).toHaveText('Суперадминистратор');
    await expect(page.locator('#wk-overview-new-user')).toBeVisible();
    await page.getByRole('button',{name:/Недействительные медкнижки/}).click();
    await expect(page.locator('[data-med-status="invalid"]')).toHaveAttribute('aria-pressed','true');
    await expect(page.locator('#med-count')).toHaveText('Показано 1 из 3');
    const exit=await page.locator('#logout-btn').boundingBox();
    expect(exit.y+exit.height).toBeLessThanOrEqual(await page.evaluate(()=>innerHeight));
});

test('desktop menu keeps all existing sections and account actions visible at 1440 × 900', async ({page}) => {
    await page.setViewportSize({width:1440,height:900});
    await login(page);
    const menu=page.locator('#nav');
    await expect(menu.locator('.nav-item')).toHaveCount(14);
    await expect.poll(()=>menu.evaluate(nav=>{
        const items=[...nav.querySelectorAll('.nav-item')];
        return items.every(item=>item.getBoundingClientRect().bottom<=nav.getBoundingClientRect().bottom);
    })).toBe(true);
    await expect(page.locator('#logout-btn')).toBeInViewport();
    await expect(page.locator('#change-password-btn')).toBeInViewport();
});

test('workspace network overview opens authorized restaurant and omits audit details',async({page})=>{
    await login(page);
    await workspaceRecordFixtures(page);
    await page.route('**/api/admin/audit',route=>route.fulfill({json:{audit:[{action:'set_permissions',target_id:'98765',details:'Скрытые детали',created_at:'2026-11-28T10:00:00'}]}}));
    await page.locator('#sd-refresh').click();
    await expect(page.locator('#wk-network-caption')).toHaveText('Доступно ресторанов: 2');
    await expect(page.locator('#wk-recent-rows')).toContainText('Изменение прав');
    await expect(page.locator('#wk-recent-rows')).not.toContainText('Скрытые детали');
    await expect(page.locator('#wk-recent-rows')).not.toContainText('98765');
    await page.locator('#wk-network-rows').getByRole('button',{name:/Ресторан Тест 2/}).click();
    await expect(page.locator('#modal-title')).toHaveText('Карточка ресторана');
    await expect(page.locator('#modal-body')).toContainText('Ресторан Тест 2');
});
test('workspace restricted overview does not request optional network or audit data',async({page})=>{
    await mockBackend(page);
    let extra=0;
    await page.route('**/api/admin/restaurants',route=>{extra++;return route.fulfill({json:{restaurants:[]}});});
    await page.route('**/api/admin/audit',route=>{extra++;return route.fulfill({json:{audit:[]}});});
    await page.route('**/api/admin/me',route=>route.fulfill({json:{profile:{...admin,is_super_admin:false,is_hr:false,position:'Менеджер'}}}));
    await page.goto('/admin.html');
    await page.locator('#login-login').fill('abc12');await page.locator('#login-password').fill('test-password');await page.locator('#login-btn').click();
    await expect(page.locator('#stat-active')).toHaveText('0');
    await expect(page.locator('#wk-network-grid')).toBeHidden();
    await expect(page.locator('.sd-focus-side')).toBeHidden();
    await expect(page.locator('#wk-med-metric-card')).toBeHidden();
    expect(extra).toBe(0);
});

test('workspace focus groups urgent tasks and still opens the exact scoped employee record',async({page})=>{
    await login(page);
    await page.route('**/api/admin/dashboard/summary',route=>route.fulfill({json:{
      stats:{active:3,medbooks_alert:2,news_pending:1,standards_pending:1,questions_open:1},
      medbook_breakdown:{ok:1,expiring:1,invalid:1},
      medbook_alerts:[{user_id:11,full_name:'Тест Первый',status:'invalid'},{user_id:12,full_name:'Тест Второй',status:'expiring'}],questions:[],users:[]
    }}));
    await page.route('**/api/admin/medbooks',route=>route.fulfill({json:{users:[
      {user_id:11,full_name:'Тест Первый',position:'Повар',medbook_status:'invalid'},
      {user_id:12,full_name:'Тест Второй',position:'Повар',medbook_status:'expiring'}
    ],doctors:[],tests:[],vaccines:[]}}));
    await page.locator('#sd-refresh').click();
    const list = page.locator('#wk-attention-list');
    await expect(list.getByRole('button')).toHaveCount(5);
    await expect(list.locator('strong')).toHaveText([
        'Недействительные медкнижки', 'Документы скоро истекают',
        'Новости на согласовании', 'Стандарты на проверке', 'Вопросы без ответа',
    ]);
    await expect(list).not.toContainText('Тест Первый');
    await expect(page.locator('#wk-attention-total')).toHaveText('Задач: 5');
    await expect(page.locator('[data-attention="medbooks"]')).toHaveText('Медкнижки · 2');
    const order = await page.locator('.sd-dashboard').evaluate(dash =>
        dash.querySelector('.workspace-attention').getBoundingClientRect().top <
        dash.querySelector('#sd-summary-title').getBoundingClientRect().top);
    expect(order).toBe(true);
    await page.locator('#wk-attention-details').click();
    await expect(list.getByRole('button')).toHaveCount(2);
    await page.locator('[data-attention="critical"]').click();
    await expect(page.locator('#wk-attention-list button')).toHaveCount(1);
    await page.locator('#wk-attention-list').getByRole('button',{name:/Тест Первый/}).click();
    await expect(page.locator('#page-content')).toHaveAttribute('data-page','medbooks');
    await expect(page.locator('#med-count')).toHaveText('Показано 1 из 2');
    await expect(page.locator('#page-content table')).not.toContainText('Тест Второй');
});

test('workspace medical reasons overlap and reset independently',async({page})=>{
    await login(page);
    await page.route('**/api/admin/medbooks',route=>route.fulfill({json:{users:[
        {user_id:11,full_name:'Тест Первый',medbook_status:'invalid',medbook_issue_reasons:['missing','expired']},
        {user_id:12,full_name:'Тест Второй',medbook_status:'invalid',medbook_issue_reasons:['expired']},
        {user_id:13,full_name:'Тест Третий',medbook_status:'ok',medbook_issue_reasons:[]}
    ],doctors:[],tests:[],vaccines:[]}}));
    await page.locator('.nav-item[data-page="medbooks"]').click();
    await page.locator('#med-reason').selectOption('missing');
    await expect(page.locator('#med-count')).toHaveText('Показано 1 из 3');
    await page.locator('#med-reason').selectOption('expired');
    await expect(page.locator('#med-count')).toHaveText('Показано 2 из 3');
    await page.locator('#med-reset').click();
    await expect(page.locator('#med-reason')).toHaveValue('');
    await expect(page.locator('#med-count')).toHaveText('Показано 3 из 3');
});

test('workspace permission editor never converts false or nonboolean platform grants into true',async({page})=>{
    await login(page);
    await page.route('**/api/admin/admins',route=>route.fulfill({json:{admins:[
      {user_id:17,full_name:'Тест',is_super_admin:false,permissions:JSON.stringify({users_create:'false',users_edit:'1',news_write:'TRUE',sales_access:'true',control_access:1,control_manage:true})}
    ]}}));
    await page.route('**/api/admin/permissions-list',route=>route.fulfill({json:{permissions:workspacePermissions}}));
    let payload;
    await page.route('**/api/admin/set-permissions',route=>{payload=route.request().postDataJSON();return route.fulfill({json:{ok:true}});});
    await page.locator('.nav-item[data-page="admins"]').click();
    await page.getByRole('button',{name:'Права',exact:true}).click();
    await expect(page.locator('.perm-checkbox[value="users_create"]')).not.toBeChecked();
    await expect(page.locator('.perm-checkbox[value="sales_access"]')).not.toBeChecked();
    await expect(page.locator('.perm-checkbox[value="control_access"]')).not.toBeChecked();
    await expect(page.locator('.perm-checkbox[value="users_edit"]')).toBeChecked();
    await expect(page.locator('.perm-checkbox[value="news_write"]')).toBeChecked();
    await expect(page.locator('.perm-checkbox[value="control_manage"]')).toBeChecked();
    await page.locator('.perm-checkbox[value="faq_edit"]').check();
    page.once('dialog',d=>d.accept());
    await page.locator('#perm-save').click();
    await expect.poll(()=>payload).toEqual({user_id:17,permissions:{users_edit:true,news_write:true,control_manage:true,faq_edit:true}});
});
test('workspace permission controls respect legacy server values',async({page})=>{
    await mockBackend(page);
    await page.route('**/api/admin/me',route=>route.fulfill({json:{profile:{full_name:'Тест',login:'abc12',is_super_admin:false,position:'Менеджер',permissions:'{"users_create":"false","users_edit":"1","medbook_edit":"false"}'}}}));
    await page.goto('/admin.html');
    await page.locator('#login-login').fill('abc12');await page.locator('#login-password').fill('test-password');await page.locator('#login-btn').click();
    await expect(page.locator('#app')).toBeVisible();
    await expect(page.locator('#wk-overview-new-user')).toBeHidden();
    await expect(page.locator('.workspace-doc-summary')).toBeHidden();
    expect(await page.evaluate(()=>hasPerm('users_edit'))).toBe(true);
});

test('employee card grants only the role; the administrator editor assigns each platform and receipt access', async ({page}) => {
  await login(page);
  const employee={user_id:17,full_name:'Тестовый сотрудник',login:'test17',position:'Повар',is_admin:false,permissions:{}};
  await page.route('**/api/admin/users',r=>r.fulfill({json:{users:[employee]}}));
  await page.route('**/api/admin/user/get',r=>r.fulfill({json:{user:employee}}));
  await page.route('**/api/admin/positions',r=>r.fulfill({json:{positions:[{name:'Повар'}]}}));
  let employeeUpdate;
  await page.route('**/api/admin/user/update',r=>{
    employeeUpdate=r.request().postDataJSON().updates;
    employee.is_admin=employeeUpdate.is_admin;
    return r.fulfill({json:{ok:true,user:employee}});
  });
  await page.route('**/api/admin/admins',r=>r.fulfill({json:{admins:employee.is_admin?[employee]:[]}}));
  await page.route('**/api/admin/permissions-list',r=>r.fulfill({json:{permissions:workspacePermissions}}));
  let saved;
  await page.route('**/api/admin/set-permissions',r=>{
    saved=r.request().postDataJSON();
    employee.permissions=saved.permissions;
    return r.fulfill({json:{ok:true}});
  });
  await page.locator('.nav-item[data-page="users"]').click();
  await expect(page.getByText('Тестовый сотрудник',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Изменить',exact:true}).click();
  await expect(page.locator('#ed-isadmin')).toBeVisible();
  await expect(page.locator('#modal-body')).not.toContainText('просмотр и скачивание чеков');
  await page.locator('#ed-isadmin').check();
  await page.locator('#ed-save').click();
  await expect.poll(()=>employeeUpdate?.is_admin).toBe(true);
  expect(employeeUpdate).not.toHaveProperty('control_receipts_view');
  await expect(page.locator('#modal-overlay')).toBeHidden();
  await page.locator('.nav-item[data-page="admins"]').click();
  await page.getByRole('button',{name:'Права',exact:true}).click();
  for(const name of ['WOKKER User Admin','WOKKER Sales','WOKKER Табель','WOKKER CONTROL','WOKKER Academy']){
    await expect(page.getByRole('group',{name,exact:true})).toBeVisible();
  }
  const access=page.locator('.perm-checkbox[value="control_access"]');
  const receipts=page.getByRole('checkbox',{name:'CONTROL: просмотр и скачивание чеков'});
  await access.check();
  await expect(receipts).not.toBeChecked();
  page.once('dialog',d=>d.accept());
  await page.locator('#perm-save').click();
  await expect.poll(()=>saved?.permissions).toEqual({control_access:true});
  await expect(page.locator('#modal-overlay')).toBeHidden();
  await page.getByRole('button',{name:'Права',exact:true}).click();
  await expect(access).toBeChecked();
  await receipts.check();
  page.once('dialog',d=>d.accept());
  await page.locator('#perm-save').click();
  await expect.poll(()=>saved?.permissions).toEqual({control_access:true,control_receipts_view:true});
});

test('employee table filters compose with search, open the correct record and reset', async ({ page }) => {
  await login(page);
  const employees = [
    ...workspaceUsers,
    { ...workspaceUsers[0], user_id: 13, login: 'ccc13', full_name: 'Тест Третий', restaurant_key: 'r2', restaurant_name: 'Ресторан Тест 2' },
    { ...workspaceUsers[1], user_id: 14, login: 'ddd14', full_name: 'Тест Четвёртый', position: 'Кассир <тест>', is_fired: true },
  ];
  await page.route('**/api/admin/users', route => {
    const { search, fired } = route.request().postDataJSON();
    return route.fulfill({ json: { users: employees.filter(user => !!user.is_fired === fired
      && [user.full_name, user.login].some(text => text.toLowerCase().includes(search.toLowerCase()))) } });
  });
  await page.locator('.nav-item[data-page="users"]').click();
  const positions = page.getByRole('combobox', { name: 'Должность', exact: true });
  const restaurants = page.getByRole('combobox', { name: 'Ресторан', exact: true });
  const count = page.locator('#users-result-count');
  const search = page.getByRole('textbox', { name: 'Поиск сотрудников' });
  const reset = page.getByRole('button', { name: 'Сбросить фильтры' });
  await expect(count).toHaveText('Показано: 3 из 3');
  await expect(positions.locator('option')).toHaveText(['Все должности', 'Кассир', 'Повар']);
  await expect(reset).toBeDisabled();

  await positions.selectOption('Повар');
  await expect(count).toHaveText('Показано: 2 из 3');
  await restaurants.selectOption('r2');
  await expect(count).toHaveText('Показано: 1 из 3');
  await page.getByRole('button', { name: 'Тест Третий', exact: true }).click();
  await expect(page.locator('#modal-body')).toContainText('Тест Третий');
  await page.getByRole('button', { name: 'Закрыть', exact: true }).last().click();

  await search.fill('bbb12');
  await expect(page.locator('#users-table')).toContainText('По заданным условиям сотрудники не найдены');
  await expect(positions.locator('option')).toHaveText(['Все должности', 'Кассир', 'Повар']);
  await positions.selectOption('Кассир');
  await expect(page.getByRole('button', { name: 'Тест Второй', exact: true })).toBeVisible();

  await reset.click();
  await expect(search).toHaveValue('');
  await expect(positions).toHaveValue('');
  await expect(restaurants).toHaveValue('');
  await expect(count).toHaveText('Показано: 3 из 3');

  await page.getByRole('button', { name: 'Уволенные', exact: true }).click();
  await expect(positions.locator('option')).toHaveText(['Все должности', 'Кассир <тест>']);
  await positions.selectOption('Кассир <тест>');
  await expect(page.getByRole('button', { name: 'Тест Четвёртый', exact: true })).toBeVisible();
  await reset.click();
  await expect(page.getByRole('button', { name: 'Уволенные', exact: true })).toHaveClass(/active/);
  await expect(count).toHaveText('Показано: 1 из 1');
});


test('restaurant iiko and email tabs save separately and check the saved iiko pair', async ({page}) => {
  await login(page);
  await workspaceRecordFixtures(page);
  const settings = {};
  const actions = [];
  await page.route('**/api/admin/restaurant/integrations', route => {
    const data = route.request().postDataJSON();
    expect(data.key).toBe('r1');
    actions.push(data);
    if(data.action === 'save_iiko') Object.assign(settings,{iiko_name:data.iiko_name,iiko_code:data.iiko_code});
    if(data.action === 'save_email') Object.assign(settings,{restaurant_email:data.restaurant_email});
    return route.fulfill({json:data.action === 'check_iiko' ? {ok:true,matched:true} : {ok:true,settings}});
  });
  await page.locator('.nav-item[data-page="restaurants"]').click();
  await page.getByRole('button',{name:'Ресторан Тест 1',exact:true}).click();
  await page.getByRole('button',{name:'iiko и почта',exact:true}).click();
  await expect(page.getByRole('tab',{name:'iiko',exact:true})).toHaveAttribute('aria-selected','true');
  await page.getByLabel('Название точки в iiko').fill('Беляево');
  await page.getByLabel('Код точки в iiko').fill('БЛ');
  const save = page.getByRole('button',{name:'Сохранить раздел',exact:true});
  await save.click();
  await expect(page.locator('#ri-status')).toHaveText('Настройки сохранены.');
  await page.getByRole('button',{name:'Проверить точку в iiko'}).click();
  await expect(page.locator('#ri-status')).toContainText('совпали со справочником');
  await page.getByRole('tab',{name:'Почта ресторана'}).click();
  await expect(page.getByLabel('Код точки в iiko')).toBeHidden();
  await page.getByLabel('Электронная почта ресторана').fill('branch@example.test');
  await save.click();
  await expect(page.locator('#ri-status')).toHaveText('Настройки сохранены.');
  await page.getByRole('button',{name:'Закрыть',exact:true}).last().click();
  await page.getByRole('button',{name:'Ресторан Тест 1',exact:true}).click();
  await page.getByRole('button',{name:'iiko и почта',exact:true}).click();
  await expect(page.getByLabel('Код точки в iiko')).toHaveValue('БЛ');
  await page.getByRole('tab',{name:'Почта ресторана'}).click();
  await expect(page.getByLabel('Электронная почта ресторана')).toHaveValue('branch@example.test');
  expect(actions).toEqual([
    {key:'r1',action:'read'},
    {key:'r1',action:'save_iiko',iiko_name:'Беляево',iiko_code:'БЛ'},
    {key:'r1',action:'check_iiko'},
    {key:'r1',action:'save_email',restaurant_email:'branch@example.test'},
    {key:'r1',action:'read'},
  ]);
});

test('Create employee uses one accessible form and keeps values on a failed save', async ({page})=>{
  await page.setViewportSize({width:1440,height:950});
  await login(page);
  await page.route('**/api/admin/restaurants', r=>r.fulfill({json:{restaurants:[
    {key:'demo',name:'Беляево',territory_manager_id:1}, {key:'same',name:'Тёплый Стан',territory_manager_id:1}, {key:'second',name:'ЦДМ',territory_manager_id:1}, {key:'old',name:'Закрытая точка',force_status:'closed'}, {key:'office',name:'Офис'},
  ]}}));
  await page.route('**/api/admin/positions', r=>r.fulfill({json:{positions:[{name:'Повар'},{name:'Тайный гость'},{name:'Архив',is_archived:true}]}}));
  await page.route('**/api/admin/citizenships', r=>r.fulfill({json:{citizenships:[{id:7,name:'Россия'}]}}));
  const attempts=[];
  let release;
  const gate=new Promise(resolve=>{release=resolve;});
  await page.route('**/api/admin/user/create', async r=>{
    attempts.push(r.request().postDataJSON());
    if(attempts.length===1){await gate;return r.fulfill({status:409,json:{error:'Табельный номер уже используется'}});}
    await r.fulfill({json:{success:true}});
  });
  await page.locator('.nav-item[data-page="users"]').click();
  await page.getByRole('button',{name:'Добавить',exact:true}).click();
  const form=page.locator('#user-create-form'), modal=page.locator('#modal-box');
  await expect(modal.getByRole('heading',{name:'Добавить сотрудника'})).toBeVisible();
  await expect(form.getByLabel('ФИО')).toBeFocused();
  await expect(form.locator('#user-restaurant').locator('option')).toHaveCount(5);
  await expect(form.getByLabel('Должность').locator('option')).toHaveCount(2);
  const button=modal.getByRole('button',{name:'Создать сотрудника'});
  await button.click();
  await expect(form.getByText('Введите ФИО сотрудника')).toBeVisible();
  await expect(form.getByText('Задайте пароль сотрудника')).toBeVisible();
  expect(attempts).toEqual([]);
  await form.getByLabel('ФИО').fill('Тестов Алексей Петрович');
  await form.getByLabel('Телефон').fill('+7 900 000 00 00');
  await form.getByLabel('Дата рождения').fill('01.02.2000');
  await form.getByLabel('Должность').selectOption({label:'Тайный гость'});
  await expect(form.getByText(/получит доступ только к WOKKER CONTROL/)).toBeVisible();
  await form.getByLabel('Должность').selectOption({label:'Повар'});
  await expect(form.getByText(/получит доступ только к WOKKER CONTROL/)).toBeHidden();
  await form.locator('#user-restaurant').selectOption('demo');
  await form.getByRole('checkbox',{name:'Мобильный сотрудник'}).check();
  await form.getByRole('checkbox',{name:'Тёплый Стан'}).check();
  await form.getByRole('checkbox',{name:'ЦДМ'}).check();
  await form.getByLabel('Дата трудоустройства').fill('2026-12-05');
  await form.getByLabel('Табельный номер').fill('1024');
  await form.getByLabel('Пароль').fill('sample-only-not-a-real-password');
  await expect(modal.getByText('✓ Обязательные поля заполнены',{exact:true})).toBeVisible();
  await form.getByLabel('Пароль').press('Enter');
  await expect(modal.getByRole('button',{name:'Создаю…'})).toBeDisabled();
  await form.getByLabel('Пароль').press('Enter');
  expect(attempts).toHaveLength(1);
  release();
  await expect(form.getByRole('alert')).toContainText('Табельный номер уже используется');
  await expect(form.getByLabel('ФИО')).toHaveValue('Тестов Алексей Петрович');
  await expect(form.locator('#user-restaurant')).toHaveValue('demo');
  await expect(form.getByRole('checkbox',{name:'Тёплый Стан'})).toBeChecked();
  await expect(form.getByRole('checkbox',{name:'ЦДМ'})).toBeChecked();
  await form.getByLabel('Табельный номер').fill('1025');
  await button.click();
  await expect(form).toBeHidden();
  await expect(page.getByText('Сотрудник создан',{exact:true})).toBeVisible();
  expect(attempts).toHaveLength(2);
  expect(attempts[1]).toEqual({full_name:'Тестов Алексей Петрович',password:'sample-only-not-a-real-password',
    phone:'+7 900 000 00 00',birth_date:'01.02.2000',position:'Повар',restaurant_key:'demo',
    citizenship_id:'7',hire_date:'2026-12-05',personnel_number:'1025',payment_type:'hourly',additional_restaurant_keys:['same','second']});
});

test('Medical book sections retain dates during error and prevent duplicate saves', async ({page})=>{
  await page.setViewportSize({width:1440,height:950});
  await login(page);
  const employee={user_id:11,full_name:'Тестовый сотрудник',position:'Повар',restaurant_name:'Беляево',medbook_status:'invalid'};
  await page.route('**/api/admin/medbooks', r=>r.fulfill({json:{users:[employee],doctors:[],tests:[],vaccines:[]}}));
  await page.route('**/api/admin/medbook/get', r=>r.fulfill({json:{
    user:employee,medbook:{doctors:{1:'02.12.2026'}},doctors:[{id:1,name:'Терапевт'}],
    tests:[{id:2,name:'Тестовый анализ',validity_months:null,status:'missing',required:true}],
    vaccines:[{id:3,name:'Прививка'}],
  }}));
  const attempts=[];let release;
  const gate=new Promise(resolve=>{release=resolve;});
  await page.route('**/api/admin/medbook/save',async r=>{
    attempts.push(r.request().postDataJSON());
    if(attempts.length===1){await gate;return r.fulfill({status:409,json:{error:'Временная ошибка'}});}
    await r.fulfill({json:{success:true}});
  });
  await page.locator('.nav-item[data-page="medbooks"]').click();
  await page.getByRole('button',{name:'Изменить',exact:true}).click();
  const modal=page.locator('#modal-box');
  await expect(modal.locator('.admin-med-section')).toHaveCount(3);
  const field=modal.getByLabel('Тестовый анализ');
  await field.fill('04.12.2026');
  await expect(modal.locator('.admin-med-unsaved:not([hidden])')).toBeVisible();
  await expect(modal.getByText('Обязательный анализ не внесён',{exact:true})).toBeHidden();
  await modal.getByRole('button',{name:'Сохранить',exact:true}).click();
  const pending=modal.getByRole('button',{name:'Сохраняю…',exact:true});
  await expect(pending).toBeDisabled();
  await expect(pending).toHaveAttribute('aria-busy','true');
  await expect.poll(()=>attempts.length).toBe(1);
  release();
  await expect(modal.getByRole('alert')).toContainText('Временная ошибка');
  await expect(field).toHaveValue('04.12.2026');
  await modal.getByRole('button',{name:'Сохранить',exact:true}).click();
  await expect(modal).toBeHidden();
  await expect(page.getByText('Медкнижка сохранена',{exact:true})).toBeVisible();
  expect(attempts).toEqual(Array(2).fill({user_id:11,medbook:{doctors:{1:'02.12.2026'},tests:{2:'04.12.2026'},vaccines:{}}}));
});

test('Shared admin dialogs animate only when motion is allowed', async ({page})=>{
  await login(page);
  await page.locator('.nav-item[data-page="medbooks"]').click();
  await page.getByRole('button',{name:'Врачи',exact:true}).click();
  const add=page.getByRole('button',{name:'Добавить врач',exact:true});
  await add.click();
  const modal=page.locator('#modal-box');
  await expect(modal).toHaveCSS('animation-name','admin-modal-in');
  await modal.getByRole('button',{name:'Отмена',exact:true}).click();
  await page.emulateMedia({reducedMotion:'reduce'});
  await add.click();
  await expect(modal).toHaveCSS('animation-name','none');
});

test('Office is available in employee create and edit but not sent as a restaurant key', async ({page})=>{
  await login(page);
  const employee={user_id:11,full_name:'Тестовый сотрудник',login:'test11',position:'Повар',
    restaurant_key:'demo',restaurant_name:'Беляево',office_employee:false};
  const calls=[];
  await page.route('**/api/admin/users', r=>r.fulfill({json:{users:[employee]}}));
  await page.route('**/api/admin/user/get', r=>r.fulfill({json:{user:employee}}));
  await page.route('**/api/admin/restaurants', r=>r.fulfill({json:{restaurants:[
    {key:'demo',name:'Беляево'},{key:'hq',name:'Офис'},{key:'old',name:'Закрытый',force_status:'closed'},
  ]}}));
  await page.route('**/api/admin/positions', r=>r.fulfill({json:{positions:[{name:'Повар'}]}}));
  await page.route('**/api/admin/citizenships', r=>r.fulfill({json:{citizenships:[{id:7,name:'Россия'}]}}));
  await page.route('**/api/admin/user/create', r=>{
    calls.push(r.request().postDataJSON());
    return r.fulfill({json:{ok:true}});
  });
  await page.route('**/api/admin/user/update', r=>{
    const {updates}=r.request().postDataJSON();
    calls.push(updates);
    Object.assign(employee,updates,{restaurant_name:updates.restaurant_key?'Беляево':null});
    return r.fulfill({json:{ok:true,user:employee}});
  });

  await page.locator('.nav-item[data-page="users"]').click();
  await page.getByRole('button',{name:'Добавить',exact:true}).click();
  const create=page.locator('#user-create-form');
  const place=create.locator('#user-restaurant');
  expect(await place.locator('option').allTextContents()).toEqual(['Не выбрано','Офис','Беляево']);
  await place.selectOption({label:'Офис'});
  await create.getByLabel('ФИО').fill('Работник офиса тестовый');
  await create.getByLabel('Пароль').fill('fixture-password');
  await page.getByRole('button',{name:'Создать сотрудника'}).click();
  await expect(create).toBeHidden();
  expect(calls[0]).toMatchObject({office_employee:true,restaurant_key:''});

  await page.getByRole('button',{name:'Изменить',exact:true}).click();
  await page.locator('#ed-restaurant').selectOption({label:'Офис'});
  await page.locator('#ed-save').click();
  await expect(page.locator('#ed-save')).toBeHidden();
  expect(calls[1]).toMatchObject({office_employee:true,restaurant_key:''});
  await expect(page.getByRole('cell',{name:'Офис',exact:true})).toBeVisible();

  await page.getByRole('button',{name:'Изменить',exact:true}).click();
  await expect(page.locator('#ed-restaurant option:checked')).toHaveText('Офис');
  await page.locator('#ed-restaurant').selectOption({label:'Беляево'});
  await page.locator('#ed-save').click();
  await expect(page.locator('#ed-save')).toBeHidden();
  expect(calls[2]).toMatchObject({office_employee:false,restaurant_key:'demo'});
});

test('Mobile employee keeps the current position and selects only local open restaurants', async ({page})=>{
  await login(page);
  const employee={user_id:11,full_name:'Тестовый повар',login:'test11',position:'Повар',
    restaurant_key:'demo',restaurant_name:'Беляево',office_employee:false};
  const calls=[];
  await page.route('**/api/admin/users',r=>r.fulfill({json:{users:[employee]}}));
  await page.route('**/api/admin/user/get',r=>r.fulfill({json:{user:employee}}));
  await page.route('**/api/admin/restaurants',r=>r.fulfill({json:{restaurants:[
    {key:'demo',name:'Беляево',territory_manager_id:1},
    {key:'same',name:'Тёплый Стан',territory_manager_id:1},
    {key:'other',name:'Другой район',territory_manager_id:2},
    {key:'temp',name:'Перерыв',territory_manager_id:1,force_status:'temporarily_closed'},
  ]}}));
  await page.route('**/api/admin/positions',r=>r.fulfill({json:{positions:[{name:'Повар'}]}}));
  await page.route('**/api/admin/citizenships',r=>r.fulfill({json:{citizenships:[{id:7,name:'Россия'}]}}));
  await page.route('**/api/admin/user/update',r=>{
    const {updates}=r.request().postDataJSON();calls.push(updates);
    Object.assign(employee,updates,{additional_restaurant_names:updates.additional_restaurant_keys?.map(()=> 'Тёплый Стан')});
    return r.fulfill({json:{ok:true,user:employee}});
  });
  await page.locator('.nav-item[data-page="users"]').click();
  await page.getByRole('button',{name:'Изменить',exact:true}).click();
  await page.getByRole('checkbox',{name:'Мобильный сотрудник'}).check();
  await expect(page.getByRole('checkbox',{name:'Другой район'})).toHaveCount(0);
  await expect(page.getByRole('checkbox',{name:'Перерыв'})).toHaveCount(0);
  await page.locator('#ed-save').click();
  await expect(page.locator('#ed-error')).toContainText('Выберите хотя бы один');
  await page.getByRole('checkbox',{name:'Тёплый Стан'}).check();
  await page.locator('#ed-save').click();
  await expect(page.getByRole('cell',{name:'Мобильный: Беляево, Тёплый Стан'})).toBeVisible();
  expect(calls[0]).toMatchObject({position:'Повар',additional_restaurant_keys:['same']});
  expect(calls[0].restaurant_key).toBeUndefined();
  await page.getByRole('button',{name:'Изменить',exact:true}).click();
  await expect(page.getByRole('checkbox',{name:'Тёплый Стан'})).toBeChecked();
  await page.getByRole('checkbox',{name:'Мобильный сотрудник'}).uncheck();
  await page.locator('#ed-save').click();
  await expect(page.getByRole('cell',{name:'Беляево',exact:true})).toBeVisible();
  expect(calls[1].additional_restaurant_keys).toEqual([]);
});

test('Create employee issues an individual starter password once when the mode is enabled', async ({page})=>{
  await page.setViewportSize({width:1440,height:950});
  await login(page);
  await page.route('**/api/admin/user/first-login-mode',r=>r.fulfill({json:{enabled:true}}));
  await page.route('**/api/admin/restaurants',r=>r.fulfill({json:{restaurants:[{key:'demo',name:'Тестовая точка'}]}}));
  await page.route('**/api/admin/positions',r=>r.fulfill({json:{positions:[{name:'Повар'},{name:'Тайный гость'}]}}));
  await page.route('**/api/admin/citizenships',r=>r.fulfill({json:{citizenships:[{id:7,name:'Россия'}]}}));
  let created;
  const temporary='synthetic-code-only-xxxx';
  await page.route('**/api/admin/user/create', r=>{
    created=r.request().postDataJSON();
    return r.fulfill({json:{ok:true,user:{login:'emp01'},first_login:{temporary_password:temporary,hours:72}}});
  });
  await page.locator('.nav-item[data-page="users"]').click();
  await page.getByRole('button',{name:'Добавить',exact:true}).click();
  const form=page.locator('#user-create-form');
  await expect(form.locator('#user-password')).toBeHidden();
  await form.getByLabel('ФИО').fill('Тестов Алексей Петрович');
  await form.getByLabel('Должность').selectOption({label:'Тайный гость'});
  await expect(form.locator('#user-password')).toBeHidden();
  await form.getByLabel('Должность').selectOption({label:'Повар'});
  await page.getByRole('button',{name:'Создать сотрудника'}).click();
  await expect(page.locator('#first-login-new-user')).toHaveText('emp01');
  await expect(page.locator('#first-login-new-password')).toHaveText(temporary);
  expect(created.first_login).toBe(true);
  expect(created).not.toHaveProperty('password');
  await page.getByRole('button',{name:'Готово',exact:true}).click();
  await expect(page.locator('#first-login-new-password')).toHaveText('');
});

test('First login requires confirmation and clears all entered passwords after activation', async ({page})=>{
  const sent=[];
  await page.route('**/api/portal/first-login',r=>{
    sent.push(r.request().postDataJSON());
    return r.fulfill({ json:{ok:true} });
  });
  await page.goto('/employee-first-login.html?mobile=1');
  await page.getByLabel('Логин').fill('emp01');
  await page.getByLabel('Временный пароль').fill('synthetic-code-only-xxxx');
  await page.getByLabel('Новый пароль, от 12 символов').fill('test chosen password');
  await page.getByLabel('Повторите новый пароль').fill('different test password');
  await page.getByRole('button',{name:'Сохранить пароль'}).click();
  await expect(page.getByRole('status')).toHaveText('Новые пароли не совпадают.');
  expect(sent).toHaveLength(0);
  await page.getByLabel('Повторите новый пароль').fill('test chosen password');
  await page.getByRole('button',{name:'Сохранить пароль'}).click();
  await expect(page.getByRole('link',{name:'Войти в Wokker'})).toHaveAttribute('href','/mobile');
  for(const id of ['temporary','permanent','confirm']) await expect(page.locator('#'+id)).toHaveValue('');
  expect(sent).toHaveLength(1);
  expect(sent[0].login).toBe('emp01');
});

async function resetFixture(page,{capability=true,territorial=false,outcome='success'}={}) {
  const shell=require('node:fs').readFileSync(require('node:path').join(__dirname,'../../frontend/admin.html'),'utf8')
    .replace('<head>','<head><meta name="wokker-portal" content="admin">');
  const employee={user_id:11,full_name:'Тестовый повар',login:'emp11',position:'Повар',
    restaurant_key:'demo',restaurant_name:'Учебный ресторан',office_employee:false};
  const calls=[];
  let complete;
  const gate=new Promise(resolve=>{complete=resolve;});
  await page.route('**/*',r=>new URL(r.request().url()).hostname==='127.0.0.1'?r.fallback():r.abort());
  await page.route('**/admin.html',r=>r.fulfill({contentType:'text/html',body:shell}));
  await page.route('**/api/admin/**',r=>{
    const path=new URL(r.request().url()).pathname;
    expect(r.request().headers()['x-wokker-portal']).toBe('admin');
    if(path==='/api/admin/me')return r.fulfill({json:{profile:territorial?
      {...admin,is_super_admin:false,position:'Территориальный управляющий',territory_admin_limited:true,permissions:{users_edit:true}}:admin}});
    if(path==='/api/admin/users')return r.fulfill({json:{users:[employee]}});
    if(path==='/api/admin/user/get')return r.fulfill({json:{user:employee,password_reset_enabled:capability,legacy_password_edit_allowed:false}});
    if(path==='/api/admin/restaurants')return r.fulfill({json:{restaurants:[{key:'demo',name:'Учебный ресторан'}]}});
    if(path==='/api/admin/positions')return r.fulfill({json:{positions:[{name:'Повар'}]}});
    if(path==='/api/admin/citizenships')return r.fulfill({json:{citizenships:[{id:7,name:'Тест'}]}});
    if(path==='/api/admin/user/password-reset'){
      calls.push(r.request().postDataJSON());
      return gate.then(()=>outcome==='unknown'?r.fulfill({status:503,json:{error:'password_reset_unavailable'}}):
        r.fulfill({json:{ok:true,login:employee.login,first_login:{temporary_password:'synthetic-next-code-xxxx',hours:72}}}));
    }
    return r.fulfill({status:404,json:{error:'not_found'}});
  });
  await page.goto('/admin.html');
  await page.getByRole('button',{name:employee.full_name,exact:true}).click();
  await page.locator('#workspace-user-edit').click();
  await expect(page.locator('#ed-full-name')).toBeVisible();
  return {calls,complete,employee};
}

test('Employee card confirms reset, sends only one request and clears one-time credential',async ({page},testInfo)=>{
  test.setTimeout(40000); // Multiple screenshots and keyboard interactions under parallel CI load.
  await page.setViewportSize({width:1440,height:900});
  const {calls,complete}=await resetFixture(page);
  await expect(page.locator('#ed-password')).toHaveCount(0);
  const button=page.locator('#ed-password-reset');
  await expect(button).toBeVisible();
  await page.screenshot({path:testInfo.outputPath('admin-reset-button.png'),animations:'disabled'});
  await button.click();
  const dialog=page.getByRole('dialog',{name:'Сбросить пароль?'});
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button',{name:'Отмена'})).toBeFocused();
  await expect(dialog).toContainText('72 часа');
  await expect(dialog).toContainText('Все активные сеансы сотрудника завершатся');
  await page.screenshot({path:testInfo.outputPath('admin-reset-confirm.png'),animations:'disabled'});
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(button).toBeFocused();
  expect(calls).toEqual([]);
  await button.click();
  await dialog.getByRole('button',{name:'Отмена'}).click();
  expect(calls).toEqual([]);
  await button.click();
  await dialog.getByRole('button',{name:'Сбросить пароль',exact:true}).dblclick({force:true});
  await expect.poll(()=>calls.length).toBe(1);
  await expect(dialog.getByRole('button',{name:'Сбрасываем…'})).toBeDisabled();
  await page.keyboard.press('Escape');
  await expect(dialog).toBeVisible();
  complete();
  const success=page.getByRole('dialog',{name:'Пароль сброшен'});
  await expect(success).toBeVisible();
  expect(calls).toEqual([{user_id:11}]);
  await expect(success).toContainText('При следующем входе сотрудник задаст новый пароль');
  await expect(success.locator('#first-login-new-user')).toHaveText('emp11');
  const secret=success.locator('#employee-reset-password');
  await expect(secret).toHaveAttribute('type','password');
  await expect(secret).toHaveValue('synthetic-next-code-xxxx');
  await page.screenshot({path:testInfo.outputPath('admin-reset-success.png'),animations:'disabled'});
  await success.getByRole('button',{name:'Показать'}).click();
  await expect(secret).toHaveAttribute('type','text');
  await success.getByRole('button',{name:'Скрыть'}).click();
  await expect(secret).toHaveAttribute('type','password');
  // A deliberately retained input reference must also be scrubbed on dismissal.
  await secret.evaluate(el=>window.resetTestField=el);
  await success.getByRole('button',{name:'Готово'}).click();
  await expect(success).toHaveCount(0);
  expect(await page.evaluate(()=>window.resetTestField.value)).toBe('');
  await expect(button).toBeDisabled();
  await expect(page.locator('#ed-password-reset-status')).toContainText('При следующем входе');
});

test('Employee reset is compact at phone width and uncertain outcome cannot be retried',async ({page},testInfo)=>{
  await page.setViewportSize({width:390,height:844});
  const {calls,complete}=await resetFixture(page,{outcome:'unknown'});
  await page.locator('#ed-password-reset').click();
  const dialog=page.getByRole('dialog',{name:'Сбросить пароль?'});
  await expect(dialog).toBeVisible();
  const box=await dialog.boundingBox();
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x+box.width).toBeLessThanOrEqual(390);
  await page.screenshot({path:testInfo.outputPath('admin-reset-mobile.png'),animations:'disabled'});
  await dialog.getByRole('button',{name:'Сбросить пароль',exact:true}).click();
  complete();
  const failure=page.getByRole('dialog',{name:'Результат не подтверждён'});
  await expect(failure).toContainText('не повторяйте сброс');
  await failure.getByRole('button',{name:'Закрыть'}).click();
  await expect(page.locator('#ed-password-reset')).toBeDisabled();
  await page.locator('#modal-close').click();
  await page.getByRole('button',{name:'Тестовый повар',exact:true}).click();
  await page.locator('#workspace-user-edit').click();
  await expect(page.locator('#ed-password-reset')).toBeDisabled();
  await expect(page.locator('#ed-password-reset-status')).toContainText('Результат сброса не подтверждён');
  expect(calls).toEqual([{user_id:11}]);
});

for (const options of [{capability:false},{territorial:true}]) {
  test('Employee reset cannot be exposed without capability or in territorial admin '+JSON.stringify(options),async ({page})=>{
    const {calls}=await resetFixture(page,options);
    await expect(page.locator('#ed-password-reset')).toHaveCount(0);
    expect(calls).toEqual([]);
  });
}

test('Employee reset discards late results after page suspension',async ({page})=>{
  const {calls,complete}=await resetFixture(page);
  await page.locator('#ed-password-reset').click();
  await page.locator('#employee-reset-confirm').click();
  await expect.poll(()=>calls.length).toBe(1);
  await page.evaluate(()=>window.dispatchEvent(new Event('pagehide')));
  complete();
  await expect(page.locator('.employee-reset-dialog')).toHaveCount(0);
  await expect(page.locator('#employee-reset-password')).toHaveCount(0);
});

test('restaurant editor keeps receiving hours separate and submits seven work days', async ({page}) => {
  await login(page);
  await workspaceRecordFixtures(page,[{...workspaceRestaurants[0],hours:'Пн–Вс: 10:00–22:00',receiving_window:'10:00–18:00'}]);
  let body;
  await page.route('**/api/admin/restaurant/update',route=>{
    body=route.request().postDataJSON();
    return route.fulfill({json:{ok:true}});
  });
  await page.locator('.nav-item[data-page="restaurants"]').click();
  await page.getByRole('button',{name:'Ресторан Тест 1',exact:true}).click();
  await page.locator('#workspace-restaurant-edit').click();
  await expect(page.getByLabel('Пн открытие')).toHaveValue('10:00');
  await page.getByLabel('Пт закрытие').fill('23:00');
  await page.locator('#er-work-week .work-week-row').last().getByRole('checkbox').check();
  await expect(page.getByLabel('Вс закрытие')).toBeDisabled();
  await page.locator('#er-save').click();
  await expect.poll(()=>body?.updates?.work_hours_week).toEqual([
    ['10:00','22:00'],['10:00','22:00'],['10:00','22:00'],['10:00','22:00'],
    ['10:00','23:00'],['10:00','22:00'],null
  ]);
  expect(body.updates.receiving_window).toBe('10:00–18:00');
  expect(body.updates).not.toHaveProperty('hours');
});


for (const legacyAllowed of [false,true]) {
  test(`Employee password editor respects server capability: ${legacyAllowed}`, async ({page})=>{
    await login(page);
    const employee={user_id:11,full_name:'Тестовый повар',login:'emp11',position:'Повар',
      restaurant_key:'demo',restaurant_name:'Беляево',office_employee:false};
    const saves=[];
    await page.route('**/api/admin/users',r=>r.fulfill({json:{users:[employee]}}));
    await page.route('**/api/admin/user/get',r=>r.fulfill({json:{user:employee,
      password_reset_enabled:false,legacy_password_edit_allowed:legacyAllowed}}));
    await page.route('**/api/admin/restaurants',r=>r.fulfill({json:{restaurants:[{key:'demo',name:'Беляево'}]}}));
    await page.route('**/api/admin/positions',r=>r.fulfill({json:{positions:[{name:'Повар'}]}}));
    await page.route('**/api/admin/citizenships',r=>r.fulfill({json:{citizenships:[{id:7,name:'Россия'}]}}));
    await page.route('**/api/admin/user/update',r=>{
      saves.push(r.request().postDataJSON());
      return r.fulfill({json:{ok:true}});
    });
    await page.locator('.nav-item[data-page="users"]').click();
    await page.getByRole('button',{name:'Изменить',exact:true}).click();
    await expect(page.locator('#ed-password-reset')).toHaveCount(0);
    if(legacyAllowed) {
      await expect(page.locator('#ed-password')).toBeVisible();
      await expect(page.locator('#ed-password-unavailable')).toHaveCount(0);
      await page.locator('#ed-password').fill('synthetic-test-password');
    } else {
      await expect(page.locator('#ed-password')).toHaveCount(0);
      await expect(page.locator('#ed-password-unavailable')).toBeVisible();
    }
    await page.locator('#ed-full-name').fill('Тестовый повар обновлён');
    await page.locator('#ed-save').click();
    await expect.poll(()=>saves.length).toBe(1);
    expect(saves[0].updates.full_name).toBe('Тестовый повар обновлён');
    if(legacyAllowed) expect(saves[0].updates.password).toBe('synthetic-test-password');
    else expect(saves[0].updates).not.toHaveProperty('password');
  });
}
