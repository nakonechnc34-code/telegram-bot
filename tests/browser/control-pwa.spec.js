const {test,expect,devices}=require('@playwright/test');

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
 const handlers={},deleted=[],cached=[];let skippedWaiting=false;
 const cache={addAll:async requests=>cached.push(...requests.map(x=>x.url)),match:async p=>p};
 class Req{constructor(url,opts){this.url=url;this.opts=opts}}
 vm.runInNewContext(fs.readFileSync(path.join(root,'control-mobile-sw.js'),'utf8'),{URL,Request:Req,self:{location:{origin:'https://example.test'},addEventListener:(name,fn)=>handlers[name]=fn,clients:{claim:async()=>{}},skipWaiting:async()=>{skippedWaiting=true}},caches:{open:async()=>cache,keys:async()=>['wokker-cache-v5','wokker-control-shell-old','other'],delete:async k=>deleted.push(k)},fetch:async()=>{throw Error('offline')}});
 let promise;handlers.install({waitUntil:p=>promise=p});await promise;expect(skippedWaiting).toBe(true);expect(cached).not.toContain('/control/mobile');expect(cached.every(p=>!p.startsWith('/api/'))).toBe(true);
 handlers.activate({waitUntil:p=>promise=p});await promise;expect(deleted).toEqual(['wokker-control-shell-old']);
 function request(p,method='GET',auth=false){let intercepted=false,response;handlers.fetch({request:{url:'https://example.test'+p,method,headers:{has:()=>auth}},respondWith:p=>{intercepted=true;response=p}});return{intercepted,response}}
 for(const p of ['/api/control/checks','/sales','/timesheet','/admin','/control/mobile?token=x','/uploads/photo.jpg'])expect(request(p).intercepted).toBe(false);
 expect(request('/control/mobile','POST').intercepted).toBe(false);expect(request('/control/mobile','GET',true).intercepted).toBe(false);expect(request('/control/mobile').intercepted).toBe(false);expect(request('/control/mobile/').intercepted).toBe(false);
 expect(await request('/control-mobile-v3.css').response).toBe('/control-mobile-v3.css');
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
 name:"Тестова Ирина Петровна",position:"Администратор",workdesk_role:"owner",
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
 test("Wokker home: compact authorized cards, real news and low dock at "+width+"px",async ({page})=>{
   await page.setViewportSize({width,height:590});
   await mockHome(page,ownerHome,{profile:true,can_see_team:true,
     news:[{status:"draft",title:"Черновик"},{status:"published",title:"Обновили инструкцию по заказам"}]});
   await page.goto("/mobile");
   await expect(page.getByRole("heading",{name:"Разделы",exact:true})).toBeVisible();
   await expect(page.getByRole("heading",{name:"Wokker",exact:true})).toBeVisible();
   await expect(page.locator("#workspace .wordmark").getByText("Корпоративная система сети ресторанов",{exact:true})).toBeVisible();
   await expect(page.getByText(/Ирина|Тестова/)).toHaveCount(0);
   await expect(page.locator("#sections .tile")).toHaveCount(8);
   expect(await page.locator("#sections .tile").evaluateAll(tiles=>tiles.map(tile=>tile.querySelector('b').textContent))).toEqual([
     "Sales","Заказы","Control","Расписание","Библиотека стандартов","Моя команда","Табель","Академия"]);
   // A translated ancestor can quantize fractional DOMRect coordinates independently.
   // Wait only in the test. The actual controls remain immediately interactive.
   await page.locator("#sections").evaluate(async el=>{
     const entrance=el.closest("section").getAnimations().filter(a=>a.animationName==="portal-in");
     await Promise.all(entrance.map(a=>a.finished));
   });
   const bounds=await page.locator("#sections .tile").evaluateAll(tiles=>tiles.map(tile=>{
     const {x,y,width,height}=tile.getBoundingClientRect();
     return {x,y,width,height,disabled:tile.disabled===true,role:tile.dataset.module};
   }));
   const activeTiles=bounds.filter(b=>!b.disabled);
   expect(bounds.every(b=>b.height>=48)).toBe(true);
   expect(Math.min(...bounds.filter(b=>b.disabled).map(b=>b.y)))
     .toBeGreaterThan(Math.max(...activeTiles.map(b=>b.y+b.height)));
   expect(activeTiles.find(b=>b.role==="sales").width).toBeCloseTo((await page.locator("#sections").boundingBox()).width,0);
   const current=page.locator("#dock [aria-current=page]");
   await expect(current).toHaveText("Главная");
   await expect(current).toHaveCSS("background-color","rgba(0, 0, 0, 0)");
   expect((await current.boundingBox()).height).toBeGreaterThanOrEqual(56);
   await expect(page.getByText(/Продажи и план|Заказы ресторанов/)).toHaveCount(0);
   await expect(page.locator("#workspace .top a")).toHaveCount(0);
   await expect(page.locator("#news a")).toHaveCount(0);
   await expect(page.getByText("Администратор",{exact:true})).toHaveCount(0);
   await expect(page.getByText("Под рукой",{exact:true})).toHaveCount(0);
   await expect(page.getByRole("button",{name:"Выйти",exact:true})).toHaveCount(0);
   await expect(page.getByRole("button",{name:/Обновили инструкцию/})).toBeDisabled();
   await expect(page.getByText("Черновик",{exact:true})).toHaveCount(0);
   await expect(page.getByRole("link",{name:"Рестораны",exact:true})).toHaveCount(1);
   await expect(page.getByRole("link",{name:"Профиль",exact:true})).toHaveAttribute("href","/mobile/profile");
   for(const [name,target] of [["Sales","/sales/mobile"],["Wokker Control","/control/mobile"],["Моя команда","/mobile/team"]]){
     await expect(page.getByRole("link",{name,exact:true})).toHaveAttribute("href",target);
   }
   const responsive=await page.locator("body").evaluate(el=>({width:el.scrollWidth,viewport:innerWidth}));
   expect(responsive.width).toBeLessThanOrEqual(responsive.viewport);
   const tile=page.getByRole("button",{name:/Библиотека стандартов/});
   const tileSize=await tile.boundingBox();expect(tileSize.width).toBeGreaterThanOrEqual(44);expect(tileSize.height).toBeGreaterThanOrEqual(44);
   await expect(tile).toBeDisabled();
   await expect(tile).not.toHaveAttribute("href");
   await tile.evaluate(el=>el.click());
   await expect(page).toHaveURL(/\/mobile$/);
   await expect(tile).toHaveCSS("background-color","rgb(231, 233, 239)");
   const active=page.getByRole("link",{name:"Sales",exact:true});
   await active.focus();
   await expect(active).toBeFocused();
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

test("Wokker home hides missing grants and unavailable published news",async ({page})=>{
 await mockHome(page,{...ownerHome,workdesk_role:"employee",
   connected_modules:{staff:"/employer",sales:"https://other.invalid/sales"},control_mobile:"/admin"},
   {profile:true,can_see_team:true,news:[{status:"draft",title:"Неопубликованное"}]});
 await page.goto("/mobile");
 await expect(page.locator("#sections .tile")).toHaveCount(1);
 await expect(page.getByRole("button",{name:/Библиотека стандартов/})).toBeDisabled();
 await expect(page.getByRole("link",{name:"Моя команда"})).toHaveCount(0);
 await expect(page.getByRole("link",{name:"Sales"})).toHaveCount(0);
 await expect(page.getByRole("link",{name:"Wokker Control"})).toHaveCount(0);
 await expect(page.locator("#news")).toBeHidden();
});

const {defaultBrowserType: phoneEngine, ...phone}=devices["iPhone 13"];
test.describe("Wokker iPhone role scoping and mobile-only titles",()=>{
 test.use(phone);
 const roleCases=[
   ["hr",{staff:"/employer",sales:"/sales",orders:"/orders",time:"/timesheet",admin:"/admin"},true,["Sales","Заказы","Control","Библиотека стандартов","Моя команда","Табель"]],
   ["project_lead",{staff:"/employer",sales:"/sales",control:"/mobile/control",time:"/timesheet",academy:"/academy",schedule:"/schedule",medbooks:"/mobile/medbooks"},true,["Sales","Control","Медкнижки","Расписание","Библиотека стандартов","Моя команда","Табель","Академия"]],
   ["territory_manager",{staff:"/employer",sales:"/sales",orders:"/orders",schedule:"/schedule"},true,["Sales","Заказы","Control","Расписание","Библиотека стандартов","Моя команда"]],
   ["manager",{staff:"/employer",orders:"/orders",schedule:"/schedule",academy:"/academy"},false,["Sales","Заказы","Расписание","Библиотека стандартов","Моя команда","Табель","Академия"]],
   ["employee",{staff:"/employer"},false,["Библиотека стандартов"]],
   ["other",{},true,["Control"]],
   ["secret_guest",{},false,["Wokker Control"]],
 ];
 for (const [role,grants,allowControl,tiles] of roleCases) {
   test("preserves authorized modules and portal destinations for "+role,async ({page})=>{
     await mockHome(page,{...ownerHome,workdesk_role:role,connected_modules:grants,preview_modules:role==="secret_guest"?["control_guest"]:[],
       control_mobile:allowControl?(role==="project_lead"?"/mobile/control":"/control/mobile"):undefined},{profile:true,can_see_team:true});
     await page.goto("/mobile");
     await expect(page.locator("#sections .tile")).toHaveCount(tiles.length);
     expect(await page.locator("#sections .tile").evaluateAll(cards=>cards.map(card=>card.querySelector('b').textContent))).toEqual(tiles);
     await expect(page.locator("a[href='/admin'],a[href='/employer']")).toHaveCount(0);
     await expect(page.locator("#dock a")).toHaveCount(role==="secret_guest"||grants.staff?3:1);
     await expect(page.locator("#workspace .top a")).toHaveCount(0);
     if (role==="project_lead"){
       await expect(page.getByRole("link",{name:"Sales",exact:true})).toHaveAttribute("href","/sales/mobile");
       await expect(page.getByRole("link",{name:"Wokker Control",exact:true})).toHaveAttribute("href","/mobile/control");
       await expect(page.getByRole("link",{name:/Медкнижки/})).toHaveAttribute("href","/mobile/medbooks");
       await expect(page.getByRole("link",{name:/Моя команда/})).toHaveAttribute("href","/mobile/team");
     }
     if (role==="manager"){
       await expect(page.getByRole("button",{name:/^Sales/})).toBeDisabled();
       await expect(page.getByRole("button",{name:/^Табель/})).toBeDisabled();
       await expect(page.getByRole("link",{name:"Заказы",exact:true})).toHaveAttribute("href","/orders");
     }
     if (role==="secret_guest") {
       await expect(page.locator("#empty")).toBeHidden();
       await expect(page.getByRole("link",{name:"Wokker Control",exact:true})).toHaveAttribute("href","/api/control/guest/workspace");
       await expect(page.locator("#dock").getByRole("link",{name:"Рестораны",exact:true})).toHaveAttribute("href","/api/control/guest/directory");
       await expect(page.locator("#dock").getByRole("link",{name:"Профиль",exact:true})).toHaveAttribute("href","/api/control/guest/profile");
       await expect(page.getByRole("button",{name:"Выйти",exact:true})).toHaveCount(0);
     }
   });
 }
 for (const position of ["Повар холодного цеха","Повар горячего цеха"]){
   test("future personal schedule stays disabled for "+position,async ({page})=>{
     await mockHome(page,{position,workdesk_role:"other",connected_modules:{staff:"/employer",academy:"/academy"}},
       {profile:true,can_see_team:false});
     await page.goto("/mobile");
     await expect(page.getByRole("button",{name:/^Расписание/})).toBeDisabled();
     await expect(page.getByRole("button",{name:/^Академия/})).toBeDisabled();
     await expect(page.locator("#sections a")).toHaveCount(0);
     await expect(page.getByRole("link",{name:"Рестораны",exact:true})).toHaveAttribute("href","/mobile/directory");
   });
 }
for (const width of [320,390]) {
  test("Portal B: dock, legibility, safe area and motion at "+width+"px",async ({page})=>{
    await page.setViewportSize({width,height:width===320?720:844});
    await page.emulateMedia({reducedMotion:width===320?'reduce':'no-preference'});
    await mockHome(page,ownerHome,{profile:true,can_see_team:true,
      news:[{status:"published",title:"Отгрузки в выходные"}]});
    await page.goto("/mobile");
    if (width===320) await page.addStyleTag({content:":root{font-size:22.5px;--safe-bottom:34px}"});
    await expect(page.getByRole("link",{name:"Моя команда"})).toBeVisible();
    await expect(page.getByText("Отгрузки в выходные")).toBeVisible();
    await expect(page.locator('.dock .sel')).toHaveAttribute('aria-current','page');
    const metrics=await page.evaluate(()=>{
      const dock=document.querySelector('.dock');
      const labels=[...document.querySelectorAll('.tile b,.dock b')];
      const links=[...dock.querySelectorAll('a')];
      const sizes=links.map(el=>el.getBoundingClientRect());
      return {
        outside:labels.filter(el=>el.scrollWidth>el.clientWidth+1||el.scrollHeight>el.clientHeight+1).map(el=>el.textContent),
        geometry:sizes.every(b=>b.height>=48&&b.width>=48&&b.x>=0&&b.right<=innerWidth),
        fit:document.documentElement.scrollWidth<=innerWidth,
        activeColor:getComputedStyle(links[0]).color,inactiveColor:getComputedStyle(links[1]).color,
        delay:getComputedStyle(links[0]).transitionDuration,
        allClosed:[...document.querySelectorAll('.tile.unavailable')].every(el=>el.disabled&&!el.hasAttribute('href'))
      };
    });
    expect(metrics.outside).toEqual([]);expect(metrics.fit).toBe(true);
    expect(metrics.geometry).toBe(true);expect(metrics.allClosed).toBe(true);
    expect(metrics.activeColor).not.toEqual(metrics.inactiveColor);
    if(width===320)expect(metrics.delay).toBe("0s");
    await page.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));
    const last=await page.locator("#news").boundingBox(),dock=await page.locator(".dock").boundingBox();
    expect(last.y+last.height).toBeLessThan(dock.y);
    // Rotate the same session, preserving both the selected tab and touch targets.
    const landscapeWidth=width===320?720:844;
    await page.setViewportSize({width:landscapeWidth,height:width});
    await page.locator("#sections").evaluate(async el=>{
      await Promise.all(el.closest("section").getAnimations().map(a=>a.finished));
    });
    const rotated=await page.locator("#sections .tile,.dock a").evaluateAll(items=>items.map(el=>{
      const b=el.getBoundingClientRect();
      return {width:b.width,height:b.height,left:b.left,right:b.right};
    }));
    expect(rotated).toHaveLength(11);
    for(const box of rotated){
      expect(box.width).toBeGreaterThanOrEqual(48);expect(box.height).toBeGreaterThanOrEqual(48);
      expect(box.left).toBeGreaterThanOrEqual(0);expect(box.right).toBeLessThanOrEqual(landscapeWidth);
    }
    await expect(page.locator('.dock .sel')).toHaveAttribute('aria-current','page');
  });
}
 test("mobile Orders uses compact title only on the canonical portal document",async ({page})=>{
   const orders=fs.readFileSync(path.join(root,"procurement.html"),"utf8");
   await page.route(url=>url.pathname==="/orders.css",r=>r.fulfill({path:path.join(root,"procurement.css")}));
   await page.route(url=>url.pathname==="/orders.js",r=>r.fulfill({path:path.join(root,"procurement.js")}));
   await page.route(url=>url.pathname==="/orders",r=>r.fulfill({contentType:"text/html",body:orders.replace("<head>",'<head><meta name="wokker-portal" content="orders">')}));
   await page.goto("/orders");
   await expect(page.locator(".brand-initial")).toBeVisible();
   await expect(page.locator(".brand-initial")).toHaveCSS("color","rgb(147, 36, 53)");
   await expect(page.locator(".brand-word")).toBeHidden();
   await expect(page.locator(".brand-module")).toHaveText("Заказы");
 });
});

test("narrow pointer desktop Orders retains its original portal brand",async ({page})=>{
 const orders=fs.readFileSync(path.join(root,"procurement.html"),"utf8");
 await page.setViewportSize({width:480,height:800});
 await page.route(url=>url.pathname==="/orders.css",r=>r.fulfill({path:path.join(root,"procurement.css")}));
 await page.route(url=>url.pathname==="/orders.js",r=>r.fulfill({path:path.join(root,"procurement.js")}));
 await page.route(url=>url.pathname==="/orders",r=>r.fulfill({contentType:"text/html",body:orders.replace("<head>",'<head><meta name="wokker-portal" content="orders">')}));
 await page.goto("/orders");
 await expect(page.locator(".brand-initial")).toBeHidden();
 await expect(page.locator(".brand-word")).toBeVisible();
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


test("Authorized legacy Control tile submits the portal launch instead of following a direct URL", async ({page})=>{
 const asset=fs.readFileSync(path.join(root,"portal-module-launch.js"),"utf8");
 await page.route("**/portal-module-launch.js",r=>r.fulfill({contentType:"application/javascript",body:asset}));
 await mockHome(page,{...ownerHome,workdesk_role:"hr",control_mobile:"/control/mobile"},{profile:true,can_see_team:false});
 let posted;
 await page.route("**/api/portal/launch",async r=>{
   posted={method:r.request().method(),body:r.request().postData()};
   await r.fulfill({contentType:"text/html",body:"Portal launch fixture"});
 });
 await page.goto("/mobile");
 const tile=page.getByRole("link",{name:"Wokker Control",exact:true});
 await expect(tile).toHaveAttribute("href","/control/mobile");
 await tile.click();
 await expect(page.getByText("Portal launch fixture")).toBeVisible();
 expect(posted).toEqual({method:"POST",body:"destination=%2Fcontrol%2Fmobile"});
});
