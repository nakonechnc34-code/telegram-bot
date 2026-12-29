const {test, expect} = require('@playwright/test');
const fs = require('node:fs/promises');
const path = require('node:path');
const frontend = path.resolve(__dirname, '../../frontend');
const origin = 'https://medbooks-fixture.invalid';
const prefix = '/api/portal/employee/mobile/medbooks/';
const photos = process.env.MEDBOOKS_SCREENSHOT_DIR;
const clients = [
  {role:'specialist', width:390, editable:true, siteB:true, position:'Специалист по стандартам'},
  {role:'territory', width:320, editable:false, siteB:false, position:'Территориальный управляющий'},
];

for(const actor of clients) test('Мобильные медкнижки: ' + actor.role, async ({browser}) => {
  const ctx=await browser.newContext({viewport:{width:actor.width,height:844},serviceWorkers:'block',
    isMobile:true,hasTouch:true,deviceScaleFactor:1,locale:"ru-RU"});
  const page=await ctx.newPage(), requests=[], homeReads=[];
  let date='2026-06-07', workspaceReads=0, releaseReadback, denyReadback=false;
  const readbackGate=new Promise(resolve=>{releaseReadback=resolve;});
  const grants={...(!actor.editable?{staff:'/employer'}:{}),medbooks:'/mobile/medbooks'};
  const persons=[{id:1,name:'Сотрудник 01',restaurant:'Демо А',status:'expiring'}];
  if(actor.siteB)persons.push({id:2,name:'Сотрудник 02',restaurant:'Демо Б',status:'ok'});
  await page.route('**/*',async r=>{
    const url=new URL(r.request().url()), pathname=url.pathname;
    if(url.origin!==origin) return r.abort();
    if(pathname.startsWith('/api/'))homeReads.push(pathname);
    const json=data=>r.fulfill({json:data,headers:{'Cache-Control':'no-store'}});
    if(pathname==='/api/portal/mobile/workspace'){
      workspaceReads++;
      return json({name:'Демо вход',position:actor.position,workdesk_role:actor.role,connected_modules:grants});
    }
    if(pathname==='/api/portal/employee/workdesk')return json({profile:true});
    if(pathname==='/api/portal/employee/mobile/news')return json({items:[]});
    if(pathname===prefix+'list'){
      requests.push('list');
      const body=r.request().postDataJSON();
      const sites=[{key:'a',name:'Демо А'},...(actor.siteB?[{key:'b',name:'Демо Б'}]:[])];
      const items=persons.filter(row=>(!body.restaurant||row.id===(body.restaurant==='a'?1:2)) &&
        (!body.query||row.name.toLowerCase().includes(body.query.toLowerCase())));
      return json({items,restaurants:sites,next_offset:null});
    }
    if(pathname===prefix+'get'){
      requests.push('get');let who=persons.find(item=>item.id===r.request().postDataJSON().id);
      if(!who)return r.fulfill({status:404,json:{error:'not_found'}});
      if(requests.includes('date')){
        await readbackGate;
        if(denyReadback)return r.fulfill({status:403,json:{error:'forbidden'}});
      }
      return json({id:who.id,name:who.name,restaurant:who.restaurant,editable:actor.editable,entries:[
        {section:'doctors',reference:10,label:'Синтетический осмотр',status:'expiring',date},
      ]});
    }
    if(pathname===prefix+'date'){
      requests.push('date');
      expect(actor.editable).toBe(true);
      const body=r.request().postDataJSON();
      expect(body).toEqual({id:1,section:'doctors',reference:10,expected:date,date:date==='2026-06-07'?'2026-06-08':'2026-06-09'});
      date=body.date;return json({ok:true});
    }
    if(pathname.startsWith('/api/'))return r.fulfill({status:404,json:{error:'not_found'}});
    const names={'/mobile':'portal-mobile.html','/mobile/medbooks':'portal-medbooks.html',
      '/portal-mobile.css':'portal-mobile.css','/portal-mobile.js':'portal-mobile.js',
      '/portal-staff-mobile.css':'portal-staff-mobile.css',
      '/portal-medbooks.css':'portal-medbooks.css','/portal-medbooks.js':'portal-medbooks.js'};
    const file=names[pathname];if(!file)return r.fulfill({status:404,body:''});
    const ext=path.extname(file), contentType={'.html':'text/html','.js':'application/javascript','.css':'text/css'}[ext];
    let body=await fs.readFile(path.join(frontend,file),'utf8');
    // Fresh document grants on iPhone, with no identity, date or medical data.
    // Keep the territory scenario on the original workspace API fallback.
    if(pathname==='/mobile' && actor.editable){
      const boot=JSON.stringify({workdesk_role:'other',connected_modules:grants,kitchen_schedule_preview:false})
        .replace(/&/g,'&amp;').replace(/"/g,'&quot;');
      body=body.replace('<meta name="wokker-mobile-boot" content="">',
        '<meta name="wokker-mobile-boot" content="'+boot+'">');
    }
    return r.fulfill({contentType,body,headers:{'Cache-Control':'no-store'}});
  });
  const shot=async label=>{if(photos){await fs.mkdir(photos,{recursive:true});await page.screenshot({path:path.join(photos,actor.role+'-'+label+'.png'),fullPage:true});}};
  try{
    await page.goto(origin+'/mobile');
    const tile=page.getByRole('link',{name:'Медкнижки',exact:true});
    await expect(tile).toBeVisible();
    await expect(tile.locator('b')).toHaveText('Медкнижки');
    await expect(tile).toHaveAccessibleDescription('Документы сотрудников');
    expect(workspaceReads).toBe(actor.editable?0:1);
    if(actor.editable)expect(homeReads).toEqual([]);
    await expect(page.getByText('Сотрудник 01',{exact:true})).toHaveCount(0);
    await expect(page.getByText('07.06.2026',{exact:true})).toHaveCount(0);
    expect(requests).toEqual([]);
    await shot('home');
    await tile.click();
    await expect(page.getByRole('button',{name:'Сотрудник 01'})).toBeVisible();
    await expect(page.getByRole('button',{name:'Сотрудник 02'})).toHaveCount(actor.siteB?1:0);
    await shot('list');
    const filter=page.getByLabel("Ресторан",{exact:true});
    await expect(filter.locator("option")).toHaveCount(actor.siteB?3:2);
    await filter.selectOption("a");
    await expect(page.getByRole("button",{name:"Сотрудник 01"})).toBeVisible();
    await expect(page.getByRole("button",{name:"Сотрудник 02"})).toHaveCount(0);
    const search=page.getByRole("searchbox",{name:"Поиск сотрудника"});
    await search.fill("02");
    await page.getByRole("button",{name:"Найти",exact:true}).click();
    await expect(page.getByText("По выбранным условиям ничего не найдено.")).toBeVisible();
    await page.getByRole("button",{name:"Сбросить",exact:true}).click();
    await expect(page.getByRole("button",{name:"Сотрудник 01"})).toBeVisible();
    await page.getByRole("searchbox",{name:"Поиск сотрудника"}).fill("02");
    await page.getByRole("button",{name:"Найти",exact:true}).click();
    if(actor.siteB) await expect(page.getByRole("button",{name:"Сотрудник 02"})).toBeVisible();
    else await expect(page.getByText("По выбранным условиям ничего не найдено.")).toBeVisible();
    await page.getByRole("button",{name:"Сбросить",exact:true}).click();
    await page.getByRole('button',{name:'Сотрудник 01'}).click();
    await expect(page.locator('#medbooks')).toHaveClass(/medbooks-detail/);
    await expect(page.getByRole('heading',{name:'Даты прохождения',exact:true})).toBeVisible();
    if(actor.editable){
      await expect(page.getByText('Врачебный осмотр: Синтетический осмотр')).toBeVisible();
      await expect(page.getByText('Здесь только даты. Сканы не загружаются и не открываются.')).toBeVisible();
    }else{
      await expect(page.getByRole('heading',{name:'Синтетический осмотр',exact:true})).toBeVisible();
      await expect(page.locator('.medbook-overall')).toHaveText('Скоро истекает');
      await expect(page.getByText('Только просмотр',{exact:true})).toBeVisible();
      await expect(page.getByText('Здесь показываются даты, без сканов.')).toBeVisible();
    }
    await expect(page.locator('input[type=file]')).toHaveCount(0);
    await expect(page.getByRole('button',{name:'Сохранить дату'})).toHaveCount(actor.editable?1:0);
    await shot('card');
    if(actor.editable){
      await page.locator('input[type=date]').fill('2026-06-08');
      const navigations=[];
      page.on('framenavigated',frame=>{if(frame===page.mainFrame())navigations.push(frame.url());});
      await page.getByRole('button',{name:'Сохранить дату'}).click();
      await expect(page.locator('#contents')).toHaveAttribute('aria-busy','true');
      await expect(page.locator('.medbook-record-name')).toHaveText('Сотрудник 01');
      await expect(page.locator('input[type=date]')).toHaveValue('2026-06-08');
      await expect(page.getByRole('status')).toContainText('Проверяем обновлённую карточку');
      await expect(page.locator('#contents article')).toHaveAttribute('inert','');
      expect(navigations).toEqual([]);
      releaseReadback();
      await expect(page.getByText('Дата сохранена.')).toBeVisible();
      await expect(page.locator('input[type=date]')).toHaveValue('2026-06-08');
      expect(navigations).toEqual([]);
      denyReadback=true; // access revoked before the next card read; must not retain old dates
      await page.locator('input[type=date]').fill('2026-06-09');
      await page.getByRole('button',{name:'Сохранить дату'}).click();
      await expect(page.getByRole('status')).toHaveText('Нет доступа или запись больше недоступна.');
      await expect(page.locator('.medbook-record-name,input[type=date]')).toHaveCount(0);
      denyReadback=false;
      await page.getByRole('button',{name:'К списку'}).click();
      await page.getByRole('button',{name:'Сотрудник 01'}).click();
      await expect(page.locator('input[type=date]')).toHaveValue('2026-06-09');
    }else{
      await expect(page.getByText('07.06.2026',{exact:true})).toBeVisible();
      expect(requests.at(-1)).toBe('get');
      expect(requests.includes('date')).toBe(false);
    }
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(actor.width);
    await page.getByRole("button",{name:"К списку"}).click();
    await expect(page.getByRole("heading",{name:"Сотрудники",exact:true})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(actor.width);
  } finally {releaseReadback();await ctx.close();}
});

test('ПК: «Медкнижки» открываются с портала ТУ без админки', async ({page}) => {
  const calls = [];
  let enabled = false;
  await page.route('**/*', async r => {
    const url = new URL(r.request().url()), pathname = url.pathname;
    if (url.origin !== origin) return r.abort();
    const json = body => r.fulfill({json:body});
    if (pathname === '/api/portal/workspace')
      return json({workdesk_role:'territory_manager', connected_modules:enabled?{medbooks:'/medbooks'}:{}});
    if (pathname === '/api/portal/employee/medbooks/list') {
      calls.push(pathname);
      return json({items:[{id:1,name:'Сотрудник 01',restaurant:'Демо А',status:'ok'}],next_offset:null});
    }
    if (pathname === '/api/portal/employee/medbooks/get') {
      calls.push(pathname);
      return json({name:'Сотрудник 01',restaurant:'Демо А',editable:false,entries:[]});
    }
    if (pathname.startsWith('/api/')) return r.fulfill({status:404,json:{error:'not_found'}});
    const names = {'/':'portal-pilot.html','/medbooks':'portal-medbooks.html',
      '/portal-pilot/portal-pilot.js':'portal-pilot.js','/portal-pilot/portal-pilot.css':'portal-pilot.css',
      '/portal-pilot.js':'portal-pilot.js','/portal-pilot.css':'portal-pilot.css',
      '/portal-mobile.css':'portal-mobile.css','/portal-staff-mobile.css':'portal-staff-mobile.css',
      '/portal-medbooks.css':'portal-medbooks.css','/portal-medbooks.js':'portal-medbooks.js'};
    const file = names[pathname];
    if (!file) return r.fulfill({status:404,body:''});
    const ext = path.extname(file), contentType = {'.html':'text/html','.js':'application/javascript','.css':'text/css'}[ext];
    let body = await fs.readFile(path.join(frontend, file), 'utf8');
    if (pathname === '/medbooks') body = body.replace('href="/mobile"', 'href="/"');
    return r.fulfill({contentType, body});
  });
  await page.goto(origin+'/');
  await expect(page.getByText('Рабочий стол',{exact:true})).toBeVisible();
  const tile = page.getByRole('link',{name:'Медкнижки',exact:true});
  await expect(tile).toHaveCount(0);
  enabled = true;
  await page.reload();
  await expect(tile).toHaveAttribute('href','/medbooks');
  await expect(page.getByRole('link',{name:'Админ-панель'})).toHaveCount(0);
  expect(calls).toEqual([]);
  await tile.click();
  await page.getByRole('button',{name:/Сотрудник 01/}).click();
  await expect(page.getByText('Здесь только даты. Сканы не загружаются и не открываются.')).toBeVisible();
  await expect(page.getByRole('button',{name:'Сохранить дату'})).toHaveCount(0);
  expect(calls).toEqual(['/api/portal/employee/medbooks/list','/api/portal/employee/medbooks/get']);
  await page.getByRole('link',{name:/На главную/}).click();
  await expect(tile).toBeVisible();
});

test('iPhone: отказ API не показывает чужие данные медкнижек', async ({browser})=>{
  const ctx=await browser.newContext({viewport:{width:375,height:812},isMobile:true,hasTouch:true,serviceWorkers:'block'});
  const page=await ctx.newPage();
  let denied=0;
  try {
    await page.route('**/*',async r=>{
      const url=new URL(r.request().url()), pathname=url.pathname;
      if(url.origin!==origin) return r.abort();
      if(pathname===prefix+'list'){denied++;return r.fulfill({status:403,json:{error:'forbidden'}});}
      const files={'/mobile/medbooks':'portal-medbooks.html','/portal-mobile.css':'portal-mobile.css',
        '/portal-staff-mobile.css':'portal-staff-mobile.css','/portal-medbooks.css':'portal-medbooks.css',
        '/portal-medbooks.js':'portal-medbooks.js'};
      if(!files[pathname])return r.fulfill({status:404});
      const ext=path.extname(files[pathname]), contentType={'.html':'text/html','.js':'application/javascript','.css':'text/css'}[ext];
      return r.fulfill({contentType,body:await fs.readFile(path.join(frontend,files[pathname]),'utf8')});
    });
    await page.goto(origin+'/mobile/medbooks');
    await expect(page.getByRole('status')).toHaveText('Нет доступа или запись больше недоступна.');
    expect(denied).toBe(1);
    await expect(page.locator('.medbook-person, .medbook-entry, input')).toHaveCount(0);
  } finally {await ctx.close();}
});
