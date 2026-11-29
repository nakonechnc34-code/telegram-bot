// Review artifacts: actual branch UI, synthetic data only. No external API or production traffic.
const {test,expect}=require('@playwright/test');
const fs=require('node:fs/promises');
const path=require('node:path');
const permissions=[{"key":"users_create","label":"Добавлять сотрудников"},{"key":"users_edit","label":"Редактировать сотрудников"},{"key":"users_fire","label":"Увольнять сотрудников"},{"key":"citizenships_edit","label":"Управлять гражданствами"},{"key":"medbook_edit","label":"Заполнять медкнижки"},{"key":"medbook_doctors_manage","label":"Врачи: добавление и сроки"},{"key":"medbook_tests_manage","label":"Анализы: добавление и сроки"},{"key":"medbook_vaccines_manage","label":"Прививки: добавление и сроки"},{"key":"restaurant_tu","label":"Менять ТУ у ресторанов"},{"key":"restaurant_create","label":"Добавлять рестораны"},{"key":"restaurant_edit","label":"Редактировать рестораны"},{"key":"standards_edit","label":"Предлагать стандарты"},{"key":"checklist_create","label":"Создавать чек-листы"},{"key":"checklist_edit","label":"Редактировать чек-листы"},{"key":"news_write","label":"Писать новости"},{"key":"news_edit","label":"Редактировать новости"},{"key":"news_suggest","label":"Предлагать новости"},{"key":"faq_edit","label":"Редактировать FAQ"},{"key":"positions_edit","label":"Управлять должностями"},{"key":"questions_reply","label":"Отвечать на вопросы"},{"key":"certification_edit","label":"Управлять вопросами сертификации"},{"key":"academy_edit","label":"Управлять Академией"},{"key":"timesheet_access","label":"Доступ к Табелю"},{"key":"sales_access","label":"Доступ к WOKKER Sales"},{"key":"control_access","label":"Доступ к WOKKER CONTROL"},{"key":"control_view_all","label":"CONTROL: просмотр всех ресторанов"},{"key":"control_manage","label":"CONTROL: управление в пределах своих ресторанов"}];
const superRights=Object.fromEntries(permissions.map(p=>[p.key,'role']));
const hrRights=Object.fromEntries(permissions.map(p=>[p.key,['sales_access','control_access','control_view_all','control_manage'].includes(p.key)?'none':'role']));
const tuRights=Object.fromEntries(permissions.map(p=>[p.key,['users_edit','control_access','timesheet_access'].includes(p.key)?'direct':['control_view_all','control_manage'].includes(p.key)?'role':'none']));
const pages=['dashboard','users','medbooks','news','standards','certification','faq','restaurants','positions','citizenships','questions','admins','reports','audit'];
for(const theme of ['light','dark']){
 test('workspace visual review '+theme,async({page},testInfo)=>{
    test.setTimeout(120000);
    await page.setViewportSize({width:1440,height:1000});
    await page.route('**/*',route=>{
      const u=new URL(route.request().url());
      return u.hostname==='127.0.0.1'?route.continue():route.abort();
    });
    await page.route('**/api/admin/**',route=>{
      const p=new URL(route.request().url()).pathname;
      let json={users:[],restaurants:[],tu_candidates:[],questions:[],news:[],standards:[],doctors:[],tests:[],vaccines:[],items:[],positions:[],citizenships:[],admins:[],audit:[],report:{}};
      if(p.endsWith('/login'))json={token:'visual-review-test-token'};
      else if(p.endsWith('/me'))json={profile:{user_id:1,login:'abc12',full_name:'Тестовый администратор',is_super_admin:true,permissions:{},workspace_permissions:superRights}};
      else if(p.endsWith('/dashboard/summary'))json={stats:{active:16,medbooks_alert:7,news_pending:2,standards_pending:1,questions_open:3},medbook_breakdown:{ok:9,expiring:5,invalid:2},medbook_alerts:[{user_id:11,full_name:'Тестовый сотрудник',status:'invalid'}],questions:[{full_name:'Тестовый сотрудник',text:'Вопрос по обучению'}],users:[{full_name:'Тестовый повар',position:'Повар'}]};
      else if(p.endsWith('/users'))json={users:[{user_id:11,full_name:'Тестовый сотрудник',login:'abc11',position:'Повар',restaurant_key:'r1',restaurant_name:'Ресторан Тест',personnel_number:'123',payment_type:'hourly',medbook_status:'invalid'}]};
      else if(p.endsWith('/medbooks'))json={users:[{user_id:11,full_name:'Тестовый сотрудник',position:'Повар',restaurant_name:'Ресторан Тест',medbook_status:'invalid'}],doctors:[],tests:[],vaccines:[]};
      else if(p.endsWith('/restaurants'))json={restaurants:[{key:'r1',name:'Ресторан Тест',address:'Тестовый адрес',force_status:'open'}],tu_candidates:[]};
      else if(p.endsWith('/admins'))json={admins:[
        {user_id:1,full_name:'Тестовый администратор',login:'abc12',is_super_admin:true,permissions:{},workspace_permissions:superRights},
        {user_id:2,full_name:'Тестовый менеджер',login:'abc22',position:'Территориальный управляющий',is_super_admin:false,permissions:{users_edit:true,control_access:true,timesheet_access:true},workspace_permissions:tuRights},
        {user_id:3,full_name:'Тест HR',login:'abc33',position:'HR',is_super_admin:false,permissions:{},workspace_permissions:hrRights}
      ]};
      else if(p.endsWith('/permissions-list'))json={permissions};
      else if(p.endsWith('/news'))json={news:[{id:21,title:'Обновление меню',body:'Тестовый материал',status:'pending'},{id:22,title:'Новости команды',status:'published'}]};
      else if(p.endsWith('/standards'))json={standards:[{id:31,title:'Контроль кухни',number:'1',group_name:'Кухня',status:'pending'},{id:32,title:'Приёмка товара',number:'2',group_name:'Склад',status:'published'}]};
      else if(p.endsWith('/audit'))json={audit:[{action:'set_permissions',created_at:'2026-11-28T10:00:00',target_type:'user',target_id:'11',details:'users_edit'},{action:'moderate_batch_approve',created_at:'2026-11-28T09:00:00',target_type:'news',target_id:'21',details:'published'}]};
      return route.fulfill({json});
    });
    await page.addInitScript(t=>localStorage.setItem('wokker_workspace_appearance_v1',JSON.stringify({theme:t})),theme);
    await page.goto('/admin.html');
    await page.locator('#login-login').fill('abc12');
    await page.locator('#login-password').fill('test-password');
    await page.locator('#login-btn').click();
    await expect(page.locator('#app')).toBeVisible();
    const dir=path.join(process.cwd(),'visual-review',theme);
    await fs.mkdir(dir,{recursive:true});
    for(const name of pages){
      await page.locator('.nav-item[data-page="'+name+'"]').click();
      await expect(page.locator('#page-content')).toHaveAttribute('data-page',name);
      await page.waitForLoadState('networkidle');
      await expect(page.locator('#page-content > .loading')).toHaveCount(0);
      if(name==='dashboard'){
        await expect(page.locator('#wk-network-rows')).toContainText('Ресторан Тест');
        await expect(page.locator('#wk-recent-rows')).toContainText('Изменение прав');
      }
      if(theme==='dark'&&['users','medbooks'].includes(name)){
        await expect(page.locator('#page-content .table-wrap')).toHaveCSS('background-color','rgb(25, 38, 54)');
        await expect(page.locator('#page-content table.t tbody tr').first()).toHaveCSS('background-color','rgb(25, 38, 54)');
      }
      await page.screenshot({path:path.join(dir,name+'.png'),animations:'disabled',fullPage:true});
    }
    const go=async name=>{
      await page.locator('.nav-item[data-page="'+name+'"]').click();
      await expect(page.locator('#page-content')).toHaveAttribute('data-page',name);
    };
    const shot=async name=>page.screenshot({path:path.join(dir,name+'.png'),animations:'disabled',fullPage:true});
    const close=async()=>{await page.locator('#modal-close').click();await expect(page.locator('#modal-overlay')).not.toBeVisible();};
    await go('users');
    await page.getByRole('button',{name:'Тестовый сотрудник',exact:true}).click();
    await expect(page.locator('.workspace-record-drawer')).toBeVisible();
    await shot('employee-drawer');await close();
    await go('restaurants');
    await page.getByRole('button',{name:'Ресторан Тест',exact:true}).click();
    await expect(page.locator('.workspace-record-drawer')).toBeVisible();
    await shot('restaurant-drawer');await close();
    await go('admins');
    await page.locator('#workspace-permission-matrix').click();
    await expect(page.locator('.workspace-matrix tbody tr')).toHaveCount(27);
    await shot('permission-matrix');await close();
    await page.getByRole('button',{name:'Права',exact:true}).first().click();
    await expect(page.locator('.perm-checkbox')).toHaveCount(27);
    await shot('permission-editor');await close();
    await go('news');
    await page.getByRole('button',{name:'Создать',exact:true}).click();
    await page.locator('#n-title').fill('Обновление стандартов работы');
    await page.locator('#n-body').fill('Тестовый материал для визуальной проверки.');
    await expect(page.locator('#wk-preview-title')).toHaveText('Обновление стандартов работы');
    await shot('news-editor');
    page.once('dialog',d=>d.accept());await close();
    await go('standards');
    await page.getByRole('button',{name:'Создать',exact:true}).click();
    await page.locator('#std-title').fill('Контроль кухни');
    await page.locator('#std-content-type').selectOption('table');
    await page.locator('#paste-table-area').fill('Продукт\tВес\nРис\t100');
    await expect(page.locator('#wk-preview-content table')).toContainText('Рис');
    await shot('standard-editor');
    page.once('dialog',d=>d.accept());await close();
    await page.locator('#workspace-platforms').click();
    await expect(page.getByRole('dialog',{name:'Платформы WOKKER'})).toBeVisible();
    await shot('platforms');await page.keyboard.press('Escape');
    await page.locator('#workspace-settings').click();
    await expect(page.getByRole('dialog',{name:'Рабочее пространство'})).toBeVisible();
    await shot('settings');await page.keyboard.press('Escape');
 });
}
