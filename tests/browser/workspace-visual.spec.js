// Review artifacts: actual branch UI, synthetic data only. No external API or production traffic.
const {test,expect}=require('@playwright/test');
const fs=require('node:fs/promises');
const path=require('node:path');
const pages=['dashboard','users','medbooks','news','standards','certification','faq','restaurants','positions','citizenships','questions','admins','reports','audit'];
for(const theme of ['light','dark']){
 test('workspace visual review '+theme,async({page},testInfo)=>{
    test.setTimeout(90000);
    await page.setViewportSize({width:1440,height:1000});
    await page.route('**/*',route=>{
      const u=new URL(route.request().url());
      return u.hostname==='127.0.0.1'?route.continue():route.abort();
    });
    await page.route('**/api/admin/**',route=>{
      const p=new URL(route.request().url()).pathname;
      let json={users:[],restaurants:[],tu_candidates:[],questions:[],news:[],standards:[],doctors:[],tests:[],vaccines:[],items:[],positions:[],citizenships:[],admins:[],audit:[],report:{}};
      if(p.endsWith('/login'))json={token:'visual-review-test-token'};
      else if(p.endsWith('/me'))json={profile:{user_id:1,login:'abc12',full_name:'Тестовый администратор',is_super_admin:true,permissions:{}}};
      else if(p.endsWith('/dashboard/summary'))json={stats:{active:16,medbooks_alert:7,news_pending:2,standards_pending:1,questions_open:3},medbook_breakdown:{ok:9,expiring:5,invalid:2},questions:[{full_name:'Тестовый сотрудник',text:'Вопрос по обучению'}],users:[{full_name:'Тестовый повар',position:'Повар'}]};
      else if(p.endsWith('/users'))json={users:[{user_id:11,full_name:'Тестовый сотрудник',login:'abc11',position:'Повар',restaurant_key:'r1',restaurant_name:'Ресторан Тест',personnel_number:'123',payment_type:'hourly',medbook_status:'invalid'}]};
      else if(p.endsWith('/medbooks'))json={users:[{user_id:11,full_name:'Тестовый сотрудник',position:'Повар',restaurant_name:'Ресторан Тест',medbook_status:'invalid'}],doctors:[],tests:[],vaccines:[]};
      else if(p.endsWith('/restaurants'))json={restaurants:[{key:'r1',name:'Ресторан Тест',address:'Тестовый адрес',force_status:'open'}],tu_candidates:[]};
      else if(p.endsWith('/admins'))json={admins:[{user_id:2,full_name:'Тестовый менеджер',login:'abc22',is_super_admin:false,permissions:{users_edit:true}}]};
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
      await page.screenshot({path:path.join(dir,name+'.png'),animations:'disabled',fullPage:true});
    }
 });
}
