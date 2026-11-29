const {test,expect}=require('@playwright/test');
const fs=require('node:fs');const path=require('node:path');
const root=path.resolve(__dirname,'../../frontend');
async function mount(page,handler){await page.route('http://control-v3.test/**',async route=>{
 const pathname=new URL(route.request().url()).pathname;
 if(pathname.startsWith('/api/control/'))return route.fulfill({json:handler(pathname.slice(13),route.request())});
 const name=pathname==='/control'?'control.html':pathname==='/control/mobile'?'control-mobile-v3.html':pathname.slice(1);
 return route.fulfill({body:fs.readFileSync(path.join(root,name)),contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'application/javascript':'text/html'});
});}
test('Desktop dashboard uses API data and opens checks without execution controls',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 const restaurant={key:'a',name:'Тестовый ресторан'};
 const data={summary:{average_score:93,completed:8,tasks_created:2,critical_tasks:1,overdue_now:1},restaurants:[{restaurant_key:'a',name:restaurant.name,average_score:93,completed:8,tasks_created:2,critical_tasks:1,overdue_now:1}]};
 const calls=[];
 await mount(page,(key,req)=>{calls.push(key);if(key==='me')return{full_name:'Тест',template_editor:true,can_assign:true};if(key==='restaurants')return{restaurants:[restaurant]};if(key==='analytics')return data;if(key==='analytics/trends')return{current:{average_score:93},previous:{average_score:90},daily:[{date:'2026-11-29',average_score:93}]};if(key==='checks')return{checks:[{id:1,restaurant_key:'a',restaurant_name:restaurant.name,due_at:'2026-11-30T12:00:00Z',completed_at:null,definition:{title:'Аудит',sections:[]}}]};if(key==='assignment-catalog')return{restaurants:[restaurant],templates:[]};if(key==='guests')return{guests:[]};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await expect(page.locator('#desktopOverview')).toBeVisible();
 await expect(page.locator('#desktopMetrics')).toContainText('93%');
 await expect(page.locator('#desktopRanking')).toContainText(restaurant.name);
 await expect(page.locator('#desktopTrend svg')).toBeVisible();
 await expect(page.locator('#desktopAssign')).toBeVisible();
 await page.locator('#desktopAssign').click();
 await expect(page.locator('#checksPanel')).toBeVisible();
 await expect(page.locator('#desktopOverview')).toBeHidden();
 await expect(page.getByRole('link',{name:'Провести на мобильном'})).toBeVisible();
 await expect(page.locator('#checkList').getByRole('button',{name:'Открыть',exact:true})).toHaveCount(0);
 await expect(page.locator('.restaurant-directory')).toBeHidden();
 await expect(page.locator('#assignment')).toBeVisible();
 expect(calls).toContain('assignment-catalog');
});
test('Phone redirects to restricted mobile workspace with four sections',async({page})=>{
 await page.setViewportSize({width:390,height:844});
 const calls=[];
 await mount(page,key=>{calls.push(key);if(key==='me')return{full_name:'Тест',can_assign:true};if(key==='checks')return{checks:[]};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','test'));
 await page.goto('http://control-v3.test/control');
 await expect(page).toHaveURL('http://control-v3.test/control/mobile');
 await expect(page.locator('#navigation button:visible')).toHaveCount(4);
 await expect(page.getByRole('heading',{name:'Проверки',exact:true})).toBeVisible();
 expect(calls).not.toContain('templates');
 expect(calls).not.toContain('analytics');
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test('Builder publishes only executable template and previews the selected question',async({page})=>{
 await page.setViewportSize({width:1440,height:960});
 let payload=null;
 await mount(page,(key,req)=>{if(key==='me')return{full_name:'Тест',template_editor:true,can_assign:true};if(key==='restaurants')return{restaurants:[]};if(key==='templates')return{templates:[]};if(key==='templates/save'){payload=req.postDataJSON();return{id:1,version:1}};if(key==='analytics')return{summary:{average_score:null,completed:0,tasks_created:0,critical_tasks:0,overdue_now:0},restaurants:[]};if(key==='analytics/trends')return{current:{average_score:null},previous:{average_score:null},daily:[]};return{}});
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_token','test'));
 await page.goto('http://control-v3.test/control');
 await page.locator('#templates').click();
 await expect(page.locator('#builder')).toBeVisible();
 await page.locator('#templateTitle').fill('Аудит кухни');
 await page.locator('#addSection').click();
 await page.getByLabel('Название раздела',{exact:true}).fill('Санитария');
 await page.getByRole('button',{name:'＋ Добавить вопрос',exact:true}).click();
 await page.getByLabel('Текст вопроса',{exact:true}).fill('Чистые столы?');
 await page.getByLabel('Вес вопроса',{exact:true}).fill('5');
 await page.getByLabel('Критический пункт',{exact:true}).check();
 await expect(page.locator('#builderPreview')).toContainText('Чистые столы?');
 await expect(page.locator('#builderPreview')).toContainText('Критический');
 await expect(page.getByLabel('Тип ответа',{exact:true}).locator('option[value=temperature]')).toBeDisabled();
 await page.locator('#saveTemplate').click();
 await expect(page.locator('#builderStatus')).toContainText('Опубликована версия 1');
 expect(payload.sections[0].questions[0]).toMatchObject({text:'Чистые столы?',weight:5,type:'yes_no_na',critical:true});
});
