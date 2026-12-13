const {test,expect}=require('@playwright/test');

test('Unified mobile manifest preserves legacy identity and uses available public PNG icons', async ({ request }) => {
 const old = await (await request.get('/manifest.json')).json();
 const mobile = await (await request.get('/portal-mobile.webmanifest')).json();
 expect([old.id, old.start_url]).toEqual(['/','/']);
 expect([mobile.id, mobile.start_url, mobile.display]).toEqual(['/mobile','/mobile','standalone']);
 for (const icon of mobile.icons) {
  const response = await request.get(icon.src);
  expect(response.ok()).toBe(true);
  const image = await response.body(), size = Number(icon.sizes.split('x')[0]);
  expect(image.subarray(0,8).toString('hex')).toBe('89504e470d0a1a0a');
  expect([image.readUInt32BE(16), image.readUInt32BE(20)]).toEqual([size,size]);
 }
});
const fs=require('node:fs');const path=require('node:path');const vm=require('node:vm');
const root=path.resolve(__dirname,'../../frontend');
test('CONTROL manifest has independent identity and PNG icons',()=>{
 const m=JSON.parse(fs.readFileSync(path.join(root,'control-mobile.webmanifest'),'utf8'));
 expect(m.id).toBe('/control/mobile');expect(m.start_url).toBe('/control/mobile');expect(m.scope).toBe('/control/mobile');expect(m.display).toBe('standalone');
 for(const icon of m.icons){const b=fs.readFileSync(path.join(root,icon.src.slice(1)));const n=Number(icon.sizes.split('x')[0]);expect(b.subarray(0,8).toString('hex')).toBe('89504e470d0a1a0a');expect(b.readUInt32BE(16)).toBe(n);expect(b.readUInt32BE(20)).toBe(n)}
});
test('CONTROL worker isolates public shell from APIs and other products',async()=>{
 const handlers={},deleted=[],cached=[];const cache={addAll:async requests=>cached.push(...requests.map(x=>x.url)),match:async p=>p};
 class Req{constructor(url,opts){this.url=url;this.opts=opts}}
 vm.runInNewContext(fs.readFileSync(path.join(root,'control-mobile-sw.js'),'utf8'),{URL,Request:Req,self:{location:{origin:'https://example.test'},addEventListener:(name,fn)=>handlers[name]=fn,clients:{claim:async()=>{}}},caches:{open:async()=>cache,keys:async()=>['wokker-cache-v5','wokker-control-shell-old','other'],delete:async k=>deleted.push(k)},fetch:async()=>{throw Error('offline')}});
 let promise;handlers.install({waitUntil:p=>promise=p});await promise;expect(cached).toContain('/control/mobile');expect(cached.every(p=>!p.startsWith('/api/'))).toBe(true);
 handlers.activate({waitUntil:p=>promise=p});await promise;expect(deleted).toEqual(['wokker-control-shell-old']);
 function request(p,method='GET',auth=false){let intercepted=false,response;handlers.fetch({request:{url:'https://example.test'+p,method,headers:{has:()=>auth}},respondWith:p=>{intercepted=true;response=p}});return{intercepted,response}}
 for(const p of ['/api/control/checks','/sales','/timesheet','/admin','/control/mobile?token=x','/uploads/photo.jpg'])expect(request(p).intercepted).toBe(false);
 expect(request('/control/mobile','POST').intercepted).toBe(false);expect(request('/control/mobile','GET',true).intercepted).toBe(false);expect(await request('/control/mobile/').response).toBe('/control/mobile');
});
test('Root portal worker caches public assets only and retires old document caches',async()=>{
 const handlers={},deleted=[],assets=[];const origin='https://example.test';
 const cache={addAll:async paths=>assets.push(...paths),match:async request=>request.url};
 vm.runInNewContext(fs.readFileSync(path.join(root,'sw.js'),'utf8'),{URL,
   self:{location:{origin},addEventListener:(n,f)=>handlers[n]=f,clients:{claim:async()=>{}},skipWaiting:async()=>{}},
   caches:{open:async()=>cache,keys:async()=>['wokker-cache-v4','wokker-cache-v5','wokker-cache-v6','wokker-cache-v7','wokker-cache-v9','wokker-control-shell-v1','other'],delete:async k=>deleted.push(k)}});
 let promise;handlers.install({waitUntil:p=>promise=p});await promise;
 expect(assets).toEqual(['/manifest.json','/static/icon-192.svg','/static/icon-512.svg',
   '/portal-mobile.webmanifest','/portal-icon-192.png','/portal-icon-512.png','/portal-icon-maskable-512.png']);
 handlers.activate({waitUntil:p=>promise=p});await promise;
 expect(deleted).toEqual(['wokker-cache-v4','wokker-cache-v5','wokker-cache-v6','wokker-cache-v7']);
 function intercept(path,method='GET',auth=false){
   let result;handlers.fetch({request:{url:new URL(path,origin).href,method,headers:{has:()=>auth}},
     respondWith:p=>result=p});return result;
 }
 for(const path of ['/','/admin','/academy','/timesheet','/portal-pilot','/portal-pilot/employee','/control/mobile',
     '/mobile','/sales/mobile','/api/portal/mobile/workspace','/api/portal/mobile/login',
     '/api/portal/workspace','/manifest.json?token=something','https://other.invalid/manifest.json']){
   expect(intercept(path)).toBeUndefined();
 }
 expect(intercept('/manifest.json','GET',true)).toBeUndefined();
 expect(intercept('/portal-mobile.webmanifest','GET',true)).toBeUndefined();
 expect(intercept('/manifest.json','POST')).toBeUndefined();
 expect(await intercept('/manifest.json')).toBe(origin+'/manifest.json');
});


const mobileHome = fs.readFileSync(path.join(root,"portal-mobile.html"),"utf8");
const profileDoc = fs.readFileSync(path.join(root,"portal-staff-mobile.html"),"utf8");
const ownerHome = {
 name:"Администратор",position:"Администратор",workdesk_role:"owner",
 connected_modules:{sales:"/sales",orders:"/orders",schedule:"/schedule",time:"/timesheet",academy:"/academy",staff:"/employer"},
 control_mobile:"/control/mobile",
};
async function mockHome(page, user, workdesk) {
 await page.route(url=>url.pathname==="/mobile", r=>r.fulfill({contentType:"text/html",body:mobileHome}));
 await page.route("**/api/portal/mobile/workspace", r=>r.fulfill({json:user}));
 await page.route("**/api/portal/employee/workdesk", r=>r.fulfill({json:workdesk}));
 await page.route("**/api/portal/employee/mobile/news", r=>r.fulfill({json:{items:
   (workdesk.news||[]).filter(row=>row.status==="published").slice(0,1).map(row=>({...row,id:1}))}}));
}

for (const width of [320,390]) {
 test("Wokker home: approved groups, real news and low dock at "+width+"px",async ({page})=>{
   await page.setViewportSize({width,height:590});
   await mockHome(page,ownerHome,{profile:true,can_see_team:true,
     news:[{status:"draft",title:"Черновик"},{status:"published",title:"Обновили инструкцию по заказам"}]});
   await page.goto("/mobile");
   await expect(page.getByRole("heading",{name:"Разделы",exact:true})).toBeVisible();
   expect(await page.locator(".module-group h2").allTextContents()).toEqual(["Работа ресторана","Команда","Обучение"]);
   await expect(page.locator(".module-group .grid")).toHaveCount(3);
   await expect(page.locator(".module-group .grid").nth(0).locator("a")).toHaveText(["Sales","Заказы","Wokker Control"]);
   await expect(page.locator(".module-group .grid").nth(1).locator("a")).toHaveText(["Расписание","Табель","Моя команда"]);
   await expect(page.locator(".module-group .grid").nth(2).locator("a")).toHaveText(["Академия","Библиотека стандартов"]);
   await expect(page.getByText("Администратор",{exact:true})).toHaveCount(0);
   await expect(page.getByText("Под рукой",{exact:true})).toHaveCount(0);
   await expect(page.getByRole("button",{name:"Выйти",exact:true})).toHaveCount(0);
   await expect(page.getByRole("link",{name:/Обновили инструкцию/})).toHaveAttribute("href","/mobile/news#record-1");
   await expect(page.getByText("Черновик",{exact:true})).toHaveCount(0);
   await expect(page.getByRole("link",{name:"Рестораны",exact:true})).toHaveCount(1);
   await expect(page.getByRole("link",{name:"Профиль",exact:true})).toHaveAttribute("href","/mobile/profile");
   for(const [name,target] of [["Sales","/sales/mobile"],["Wokker Control","/control/mobile"],["Моя команда","/mobile/team"]]){
     await expect(page.getByRole("link",{name,exact:true})).toHaveAttribute("href",target);
   }
   const responsive=await page.locator("body").evaluate(el=>({width:el.scrollWidth,viewport:innerWidth}));
   expect(responsive.width).toBeLessThanOrEqual(responsive.viewport);
   const tile=page.getByRole("link",{name:"Библиотека стандартов",exact:true});
   const tileSize=await tile.boundingBox();expect(tileSize.width).toBeGreaterThanOrEqual(44);expect(tileSize.height).toBeGreaterThanOrEqual(44);
   await tile.focus();
   await expect(tile).toBeFocused();
   await expect(tile).not.toHaveAttribute("title", /.+/);
   await page.emulateMedia({reducedMotion:"reduce"});
   expect(await tile.evaluate(el=>getComputedStyle(el).transitionDuration)).toBe("0s");
   const geometry=()=>page.locator("#dock").evaluate(el=>({gap:innerHeight-el.getBoundingClientRect().bottom,top:el.getBoundingClientRect().top}));
   expect((await geometry()).gap).toBeCloseTo(3,0);
   await page.addStyleTag({content:":root:not([data-portal-native]){--safe-bottom:34px;--safe-top:30px}"});
   expect((await geometry()).gap).toBeCloseTo(37,0);
   await page.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));
   const last=await page.locator("#news").boundingBox();
   expect(last.y+last.height).toBeLessThan((await geometry()).top);
 });
}

test("Wokker home hides missing grants, groups and unavailable published news",async ({page})=>{
 await mockHome(page,{...ownerHome,workdesk_role:"employee",
   connected_modules:{staff:"/employer",sales:"https://other.invalid/sales"},control_mobile:"/admin"},
   {profile:true,can_see_team:true,news:[{status:"draft",title:"Неопубликованное"}]});
 await page.goto("/mobile");
 await expect(page.locator(".module-group:visible h2")).toHaveText(["Обучение"]);
 await expect(page.getByRole("link",{name:"Библиотека стандартов"})).toHaveCount(1);
 await expect(page.getByRole("link",{name:"Моя команда"})).toHaveCount(0);
 await expect(page.getByRole("link",{name:"Sales"})).toHaveCount(0);
 await expect(page.getByRole("link",{name:"Wokker Control"})).toHaveCount(0);
 await expect(page.locator("#news")).toBeHidden();
});

test.describe("Wokker Android wrapper geometry",()=>{
 test.use({userAgent:"Mozilla/5.0 (Linux; Android 15; Pixel 7 Build/AP3A; wv) AppleWebKit/537.36 Version/4.0 Chrome/131.0.0.0 Mobile Safari/537.36"});
 test("native system inset and web env are not added together",async ({page})=>{
   await page.setViewportSize({width:390,height:702});
   await mockHome(page,ownerHome,{profile:true,can_see_team:true});
   await page.goto("/mobile");
   await expect(page.locator("html")).toHaveAttribute("data-portal-native","");
   await page.addStyleTag({content:":root:not([data-portal-native]){--safe-bottom:34px;--safe-top:30px}"});
   await expect(page.getByRole("heading",{name:"Разделы"})).toBeVisible();
   expect(await page.locator("#dock").evaluate(el=>innerHeight-el.getBoundingClientRect().bottom)).toBeCloseTo(3,0);
   expect(await page.locator(".wrap").evaluate(el=>parseFloat(getComputedStyle(el).paddingTop))).toBeCloseTo(10,0);
 });
});

test("mobile logout is on the real profile and ends the common session",async ({page})=>{
 await page.setViewportSize({width:390,height:710});
 await mockHome(page,ownerHome,{profile:true,can_see_team:true,news:[]});
 await page.route(url=>url.pathname==="/mobile/profile",r=>r.fulfill({contentType:"text/html",body:profileDoc}));
 await page.route("**/api/portal/employee/mobile/profile",r=>r.fulfill({json:{profile:{full_name:"Тестовый пользователь",position:"HR"}}}));
 let logout=false;
 await page.route("**/api/portal/mobile/workspace",r=>logout?r.fulfill({status:401,json:{error:"unauthorized"}}):r.fulfill({json:ownerHome}));
 await page.route("**/api/portal/logout",r=>{
   expect(r.request().method()).toBe("POST");
   logout=true;
   return r.fulfill({json:{ok:true}});
 });
 await page.goto("/mobile");
 await page.getByRole("link",{name:"Профиль",exact:true}).click();
 await expect(page).toHaveURL(/\/mobile\/profile$/);
 await expect(page.getByRole("heading",{name:"Личный кабинет",exact:true})).toBeVisible();
 await page.getByRole("button",{name:"Выйти из Wokker",exact:true}).click();
 await expect(page).toHaveURL(/\/mobile$/);
 await expect(page.getByRole("heading",{name:"Вход для сотрудников"})).toBeVisible();
 expect(logout).toBe(true);
});

test('CONTROL portal mobile uses the common session and has a visible return link', async ({page}) => {
 const source=fs.readFileSync(path.join(root,'control-mobile-v3.html'),'utf8');
 const portal=source.replace('<head>', '<head><meta name="wokker-portal" content="control-mobile">')
   .replace('<link rel="manifest" href="/control-mobile.webmanifest">','')
   .replace('<script defer src="/control-mobile-pwa.js"></script>','')
   .replace('<section id="login">','<section id="login" hidden>');
 await page.route('**/control/portal-mobile',r=>r.fulfill({contentType:'text/html',body:portal}));
 const requests=[];
 await page.route(url=>url.pathname.startsWith('/api/control/'),r=> {
   const req=r.request(), endpoint=new URL(req.url()).pathname;
   requests.push([endpoint,req.headers()['x-wokker-portal'],req.headers().authorization]);
   if(endpoint==='/api/control/me')return r.fulfill({json:{full_name:'Тестовый HR',position:'HR'}});
   if(endpoint==='/api/control/checks')return r.fulfill({json:{checks:[]}});
   if(endpoint==='/api/control/tasks')return r.fulfill({json:{tasks:[],user_id:1}});
   return r.fulfill({status:403,json:{}});
 });
 await page.goto('/control/portal-mobile');
 await expect(page.getByRole('heading',{name:'Результаты проверок'})).toBeVisible();
 await expect(page.getByRole('link',{name:'Вернуться на портал'})).toHaveAttribute('href','/');
 await expect(page.locator('#login')).toBeHidden();
 await expect(page.getByRole('button',{name:'Открыть задачи'})).toBeVisible();
 expect(requests).toEqual([
   ['/api/control/me','control-mobile',undefined],['/api/control/checks','control-mobile',undefined],
   ['/api/control/tasks','control-mobile',undefined],
 ]);
});

test('CONTROL emailed report keeps the full ID and falls back to no legacy login for a denied portal session', async ({page}) => {
 const source=fs.readFileSync(path.join(root,'control-operational.html'),'utf8');
 const portal=source.replace('<head>', '<head><meta name="wokker-portal" content="control-mobile">');
 await page.route('**/control/operational',r=>r.fulfill({contentType:'text/html',body:portal}));
 const requests=[];
 await page.route(url=>url.pathname.startsWith('/api/control/'),r=> {
   const req=r.request();
   requests.push([new URL(req.url()).pathname,req.postData(),req.headers()['x-wokker-portal'],req.headers().authorization]);
   return r.fulfill({status:403,json:{}});
 });
 await page.goto('/control/operational#id=9007199254740993');
 await expect(page.getByRole('status')).toContainText('Доступ запрещён');
 await expect(page.getByRole('link',{name:'Вернуться на портал'})).toHaveAttribute('href','/');
 await expect(page.locator('#login')).toBeHidden();
 expect(requests).toEqual([['/api/control/checks/operational','{"id":9007199254740993}','control-mobile',undefined]]);
});


test("Wokker guest home and dock never use the staff profile or workdesk",async ({page})=>{
 await page.setViewportSize({width:390,height:710});
 const targets=[];
 await page.route(url=>url.pathname==="/mobile",r=>r.fulfill({contentType:"text/html",body:mobileHome}));
 await page.route("**/api/portal/**",r=>{
   const path=new URL(r.request().url()).pathname;
   targets.push(path);
   if(path==="/api/portal/mobile/workspace")return r.fulfill({json:{control_guest:true,control_mobile:"/control/portal-mobile"}});
   if(path==="/api/portal/guest/control/profile")return r.fulfill({json:{full_name:"Гостевое Полное Имя",position:"Тайный гость"}});
   if(path==="/api/portal/guest/control/restaurants")return r.fulfill({json:{restaurants:[{
     name:"Ресторан гостевой проверки",address:"Москва, улица Примерная",phone:"+74950000000",org:"1234",
   }]}});
   return r.fulfill({status:403,json:{}});
 });
 await page.goto("/mobile");
 await expect(page.locator("#sections").getByRole("link")).toHaveText(["Проверки"]);
 await expect(page.getByRole("link",{name:"Проверки",exact:true})).toHaveAttribute("href","/control/portal-mobile");
 await expect(page.getByRole("link",{name:"Рестораны",exact:true})).toHaveAttribute("href","/mobile?guest=restaurants");
 await page.getByRole("link",{name:"Рестораны",exact:true}).click();
 await expect(page.getByText("Ресторан гостевой проверки",{exact:true})).toBeVisible();
 await page.getByText("Ресторан гостевой проверки",{exact:true}).click();
 await expect(page.getByRole("link",{name:"Открыть в Яндекс Картах",exact:true})).toHaveAttribute("href","https://yandex.ru/maps/org/1234");
 await expect(page.getByRole("link",{name:"+74950000000",exact:true})).toHaveAttribute("href","tel:+74950000000");
 await page.getByRole("link",{name:"Профиль",exact:true}).click();
 await expect(page.getByText("Гостевое Полное Имя",{exact:true})).toBeVisible();
 await expect(page.getByText("Тайный гость",{exact:true})).toBeVisible();
 await expect(page.getByRole("button",{name:"Выйти из Wokker",exact:true})).toBeVisible();
 expect(targets.every(x=>x.startsWith("/api/portal/mobile/")||x.startsWith("/api/portal/guest/control/"))).toBe(true);
});
