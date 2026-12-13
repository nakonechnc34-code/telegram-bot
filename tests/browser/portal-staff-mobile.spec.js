const {test, expect, devices}=require('@playwright/test');
const path=require('node:path');
const frontend=path.resolve(__dirname,'../../frontend');
const {defaultBrowserType, ...phone}=devices['iPhone 13'];
test.use(phone);
test('five workspaces use the mobile shell, not the legacy employee app',async ({page})=>{
  const legacy=[];
  page.on('request',r=>{if(new URL(r.url()).pathname==='/employer')legacy.push(r.url());});
  await page.route(url=>url.pathname==='/mobile',r=>r.fulfill({path:path.join(frontend,'portal-mobile.html')}));
  await page.route(url=>/^\/mobile\/(team|news|standards|directory|profile)$/.test(url.pathname),
    r=>r.fulfill({path:path.join(frontend,'portal-staff-mobile.html')}));
  await page.route('**/api/portal/mobile/workspace',r=>r.fulfill({json:{workdesk_role:'hr',connected_modules:{staff:'/employer'}}}));
  await page.route('**/api/portal/employee/workdesk',r=>r.fulfill({json:{profile:true,can_see_team:true,personal:{approved_minutes:4320,shift:{date:'2026-12-15',start:600,end:1320,restaurant:'Точка А'}}}}));
  await page.route('**/api/portal/employee/mobile/*',r=>{
    const v=new URL(r.request().url()).pathname.split('/').pop(), body=r.request().postDataJSON();
    const data={
      team:body.id?{item:{user_id:1,full_name:'Тестовая запись',position:'Тестовая должность',
        restaurant_name:'Точка А',phone:'+70000000000'}}:{items:[
          {user_id:1,full_name:'Тестовая запись',position:'Тестовая должность',restaurant_name:'Точка А',restaurant_key:'a'},
          {user_id:2,full_name:'Другая запись',position:'Другой отдел',restaurant_name:'Точка Б',restaurant_key:'b'}]},
      news:body.id?{item:{id:1,title:'Новости теста',body:'<p>Тестовая публикация</p><script>window.__bad=1</script>',
        created_at:'2026-12-10'}}:{items:[{id:1,title:'Новости теста',created_at:'2026-12-10'}]},
      standards:body.id===2?{item:{id:2,title:'Текстовый стандарт',content_type:'text',body:'<p>Порядок действий</p>'}}
        :body.id?{item:{id:1,title:'Рабочая инструкция',file_url:'/api/portal/employee/media/standard-file/1',
          content_type:'table',content_data:{headers:['Пункт'],rows:[['Проверить']]}}}
        :{items:[{id:1,title:'Рабочая инструкция',number:'S-1',group_name:'Кухня'},
          {id:2,title:'Текстовый стандарт',number:'T-2',group_name:'Зал'}]},
      directory:{items:[{key:'a',name:'Точка А',address:'Тестовый адрес',phone:'+70000000000'}]},
      profile:{profile:{full_name:'Моя запись',position:'Тестовая должность',restaurant:'Точка А'}},
    };
    return r.fulfill({json:data[v]});
  });
  const dock=()=>page.getByRole('navigation');
  await page.goto('/mobile');
  await page.getByRole('link',{name:/Моя команда/}).click();
  await expect(page).toHaveURL(/\/mobile\/team$/);
  await page.getByRole('combobox',{name:'Ресторан',exact:true}).selectOption('a');
  await expect(page.getByText('Другая запись')).toHaveCount(0);
  await page.getByRole('button',{name:/Тестовая запись/}).click();
  const dialog=page.getByRole('dialog',{name:'Карточка сотрудника'});
  await expect(dialog.getByRole('link',{name:'+70000000000'})).toHaveAttribute('href','tel:+70000000000');
  const box=await dialog.boundingBox();
  expect(Math.abs(box.y+box.height/2-(await page.evaluate(()=>innerHeight))/2)).toBeLessThan(9);
  await dialog.getByRole('button',{name:'Закрыть'}).click();
  await dock().getByRole('link',{name:'Главная'}).click();
  await expect(page.getByRole('button',{name:/Новости теста/})).toBeDisabled();
  // Existing workspaces still preserve their own ACLs when reached separately.
  await page.goto('/mobile/news#record-1');
  await expect(page.getByText('Тестовая публикация',{exact:true})).toBeVisible();
  expect(await page.evaluate(()=>window.__bad)).toBeUndefined();
  await page.getByRole('link',{name:/К новостям/}).click();
  await expect(page.getByRole('heading',{name:/10 декабря 2026/})).toBeVisible();
  await dock().getByRole('link',{name:'Главная'}).click();
  await expect(page.getByRole('button',{name:/Библиотека стандартов/})).toBeDisabled();
  await page.goto('/mobile/standards');
  await page.getByRole('searchbox').fill('S-1');
  await page.getByRole('button',{name:/Рабочая инструкция/}).click();
  await expect(page.getByRole('table').getByText('Проверить')).toBeVisible();
  await expect(page.getByRole('link',{name:/Скачать документ/})).toHaveAttribute('href','/api/portal/employee/media/standard-file/1');
  await page.getByRole('link',{name:/К стандартам/}).click();
  await page.getByRole('searchbox').fill('T-2');
  await page.getByRole('button',{name:/Текстовый стандарт/}).click();
  await expect(page.getByText('Порядок действий',{exact:true})).toBeVisible();
  await dock().getByRole('link',{name:'Рестораны'}).click();
  await page.getByRole('searchbox').fill('Тестовый');
  await page.getByRole('button',{name:/Точка А/}).click();
  const sheet=page.getByRole('dialog',{name:'Точка А'});
  await expect(sheet.getByRole('link',{name:'Позвонить'})).toHaveAttribute('href','tel:+70000000000');
  await expect(sheet.getByRole('link',{name:'В Яндекс Картах'})).toBeVisible();
  await sheet.getByRole('button',{name:'Закрыть'}).click();
  await dock().getByRole('link',{name:'Профиль'}).click();
  await expect(page.getByRole('heading',{name:'Личный кабинет'})).toBeVisible();
  await expect(page.getByText('Моя запись',{exact:true})).toBeVisible();
  await expect(page.getByText('72 ч 0 мин',{exact:true})).toBeVisible();
  await expect(page.getByText(/10:00–22:00/)).toBeVisible();
  await expect(page.getByRole('button',{name:'Выйти из Wokker'})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(legacy).toEqual([]);
});
