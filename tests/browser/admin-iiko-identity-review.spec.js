const {test, expect}=require('@playwright/test');
const fs=require('node:fs/promises');
const path=require('node:path');
test.use({serviceWorkers:'block'});
const frontend=path.resolve(__dirname,'../../frontend');

for(const role of ['owner','hr']){
  test('retired attendance identity review is absent but admin remains usable: '+role,async({page})=>{
    const calls=[],scripts=[];
    await page.setViewportSize({width:1360,height:900});
    const html=(await fs.readFile(path.join(frontend,'admin.html'),'utf8'))
      .replace('<head>','<head><meta name="wokker-portal" content="admin">');
    await page.route(url=>url.pathname==='/admin',r=>r.fulfill({contentType:'text/html; charset=utf-8',body:html}));
    page.on('request',req=>{
      const url=new URL(req.url()).pathname;
      if(url.includes('admin-iiko-'))scripts.push(url);
    });
    await page.route('**/api/admin/**',r=>{
      const route=new URL(r.request().url()).pathname;
      calls.push(route);
      if(route==='/api/admin/me')return r.fulfill({json:{profile:{user_id:91,full_name:'Тестовый админ',login:'abc12',
        is_super_admin:role==='owner',is_hr:role==='hr',is_admin:true,position:role==='hr'?'HR-специалист':'Тест',
        workspace_permissions:{admin_access:'role'},permissions:{}}}});
      if(route==='/api/admin/users')return r.fulfill({json:{users:[]}});
      // Even if a stale server advertised an old capability, no probe or menu
      // must be made by this client. No real data is requested.
      if(route.includes('/iiko-identity-review/'))return r.fulfill({json:{restaurants:[{key:'alpha',name:'Альфа'}],same_point_review:true}});
      if(route.endsWith('/stoplists-draft/read'))return r.fulfill({json:{data:{draft:true,active:false,
        persistence:true,source_identity_diagnostic:true,points:[{key:'alpha',name:'Альфа',territory:'1',territory_name:'Территория'}]}}});
      if(route.endsWith('/stoplists-draft/list'))return r.fulfill({json:{data:{active:false,drafts:[]}}});
      if(route.endsWith('/stoplists-draft/source-identity'))return r.fulfill({json:{data:{sales_configured:true,
        roster_configured:true,same_company_key:true,same_full_credential:false,
        stoplist_permission_verified:false,provider_calls:0,publication_allowed:false}}});
      return r.fulfill({status:404,json:{}});
    });
    await page.goto('/admin');
    await expect(page.getByRole('heading',{name:'Сотрудники',exact:true}).first()).toBeVisible();
    await expect(page.getByRole('button',{name:'Сверка с iiko',exact:true})).toHaveCount(0);
    if(role==='owner'){
      await page.getByRole('button',{name:'Стоп-листы',exact:true}).click();
      await page.getByRole('button',{name:'Сверить источник iiko',exact:true}).click();
      await expect.poll(()=>calls.filter(p=>p.endsWith('/stoplists-draft/source-identity')).length).toBe(1);
    }
    await expect(page.getByRole('button',{name:'Сверка с iiko',exact:true})).toHaveCount(0);
    expect(calls.filter(p=>p.includes('/iiko-identity-review/'))).toEqual([]);
    expect(scripts).toEqual([]);
  });
}
