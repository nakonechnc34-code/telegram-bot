const {test, expect} = require('@playwright/test');
const path = require('node:path');
const frontend = path.resolve(__dirname, '../../frontend');
const fixture = {
  profile:{full_name:'Анна К.',birth_date:'18.04.2001',position:'Повар горячего цеха',restaurant_key:'b',restaurant:'Беляево'},
  medbook:{status:'invalid',doctors:[{name:'Медосмотр',required:true,status:'missing'}]},
  team:[{full_name:'Коллега скрыт'}],
  restaurants:[
    {key:'b',name:'Беляево',address:'ул. Миклухо-Маклая, 32А',phone:'+7 (000) 000-00-00',hours:'10:00–22:00',org:'wokker/1234'},
    {key:'a',name:'Тестовая точка',address:'Тестовый адрес'},
    {key:'office',name:'Офис',address:'Скрытый адрес'},
    {key:'off',name:'Закрытый тест',force_status:'temporarily_closed'},
  ],
  news:[
    {id:22,title:'Обновление смены',body:'Открывайте стандарт ОП-01.',status:'published',level:'important',created_at:'2026-12-10T07:25:00Z'},
    {id:23,title:'Черновик новости',status:'draft',created_at:'2026-12-10T08:25:00Z'},
  ],
  standards:[
    {id:10,number:'ОП-01',group_name:'Смена',title:'Открытие смены',body:'<p>Шаг 1</p><img src="https://invalid.example/example.png"><script>document.body.dataset.broken=1</script>'},
    {id:11,number:'КХ-02',group_name:'Кухня',title:'Таблица кухни',content_type:'table',content_data:{headers:['Проверка'],rows:[['Пункт А']]},file_url:'/api/portal/employee/media/standard-file/11'},
  ],
};
async function setup(page, screen, options={}) {
  await page.setViewportSize({width:options.width||390,height:844});
  await page.route(u=>u.pathname==='/employer',route=>route.fulfill({
    path:path.join(frontend,'employee-workspace.html'),contentType:'text/html; charset=utf-8',
  }));
  await page.route('**/api/portal/employee/bootstrap',route=>route.fulfill({
    status:options.unauthorized?401:200,json:options.unauthorized?{error:'unauthorized'}:fixture,
  }));
  await page.route('**/api/portal/employee/workdesk',route=>route.fulfill({
    json:{personal:{approved_minutes:3870,shift:{date:'2026-12-11',start:720,end:1260,restaurant:'Беляево'}}},
  }));
  await page.goto('/employer?view='+screen);
}
test('directory uses the original data, filters inactive points and keeps search', async({page})=>{
  await setup(page,'directory',{width:320});
  await expect(page.getByRole('heading',{name:'Рестораны',exact:true})).toBeVisible();
  await expect(page.locator('#view .row svg')).toHaveCount(0);
  await expect(page.getByText('Закрытый тест')).toHaveCount(0);
  await expect(page.getByText('Офис')).toHaveCount(0);
  await page.getByRole('searchbox').fill('Миклухо');
  await page.getByRole('button',{name:/Беляево/}).click();
  await expect(page.getByRole('link',{name:'Позвонить в ресторан'})).toHaveAttribute('href','tel:+70000000000');
  await expect(page.getByRole('link',{name:'Открыть в Яндекс Картах'})).toHaveAttribute('href','https://yandex.ru/maps/org/wokker/1234');
  await page.getByRole('link',{name:/К списку ресторанов/}).click();
  await expect(page.getByRole('searchbox')).toHaveValue('Миклухо');
  await expect(page.getByRole('button',{name:/Беляево/})).toBeFocused();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(320);
});
test('news only shows publications and links an explicit existing standard', async({page})=>{
  const external=[];
  page.on('request',req=>{if(req.url().includes('invalid.example'))external.push(req.url());});
  await setup(page,'news');
  await expect(page.getByText('Черновик новости')).toHaveCount(0);
  await page.getByRole('button',{name:/Обновление смены/}).click();
  await page.getByRole('button',{name:'Открыть стандарт'}).click();
  await expect(page.getByRole('heading',{name:'Открытие смены'})).toBeVisible();
  await expect(page.getByText('Шаг 1')).toBeVisible();
  expect(await page.evaluate(()=>document.body.dataset.broken)).toBeUndefined();
  expect(external).toEqual([]);
  await page.getByRole('link',{name:/К новости/}).click();
  await expect(page.getByRole('heading',{name:'Обновление смены'})).toBeVisible();
});
test('standards retain filters, table and protected attachment', async({page})=>{
  await setup(page,'standards',{width:1100});
  await page.getByRole('button',{name:'Кухня',exact:true}).click();
  await page.getByRole('searchbox').fill('КХ-02');
  await page.getByRole('button',{name:/Таблица кухни/}).click();
  await expect(page.getByRole('cell',{name:'Пункт А'})).toBeVisible();
  await expect(page.getByRole('link',{name:'Скачать документ'})).toHaveAttribute('href','/api/portal/employee/media/standard-file/11');
  await page.goBack();
  await expect(page.getByRole('searchbox')).toHaveValue('КХ-02');
  await expect(page.getByRole('button',{name:'Кухня',exact:true})).toHaveAttribute('aria-pressed','true');
});
test('personal page does not display the team and uses own work and health data', async({page})=>{
  await setup(page,'profile');
  await expect(page.getByRole('heading',{name:'Личный кабинет'})).toBeVisible();
  await expect(page.getByText('Коллега скрыт')).toHaveCount(0);
  await expect(page.getByText('18.04.2001')).toBeVisible();
  await expect(page.getByText('64 ч 30 мин')).toBeVisible();
  await page.getByText('Медкнижка: Не всё пройдено').click();
  await expect(page.getByText('Медосмотр · Не пройдено')).toBeVisible();
});
test('unauthorized browser returns to the portal without showing an empty profile', async({page})=>{
  await page.route(u=>u.pathname==='/',route=>route.fulfill({body:'<h1>Вход</h1>',contentType:'text/html; charset=utf-8'}));
  await setup(page,'profile',{unauthorized:true});
  await expect(page.getByRole('heading',{name:'Вход'})).toBeVisible();
  await expect(page.getByText('Анна К.')).toHaveCount(0);
});
