const {test,expect}=require('@playwright/test');
const fs=require('node:fs');
const path=require('node:path');
const captures=path.resolve(__dirname,'control-visual-review');
async function capture(page,name){fs.mkdirSync(captures,{recursive:true});expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize().width);await page.screenshot({path:path.join(captures,name+'.png'),animations:'disabled'});}
for(const guest of [false,true]){
test('Mobile 5 session and navigation guest='+guest,async({page})=>{
 const calls=[];
 await page.setViewportSize({width:390,height:844});
 await page.route('http://control.test/**',async route=>{
 const p=new URL(route.request().url()).pathname;
 if(p.startsWith('/api/control/')){
 const key=p.slice(13);calls.push(key);
 expect(route.request().headers().authorization).toBe('Bearer test-mobile');
 if(key==='me')return route.fulfill({json:{full_name:'Test',mystery_guest:guest,can_assign:false}});
 if(key==='checks')return route.fulfill({json:{checks:[]}});
 if(key==='tasks'&&!guest)return route.fulfill({json:{tasks:[],user_id:1}});
 if(key==='logout')return route.fulfill({json:{ok:true}});
 return route.fulfill({status:403,json:{error:'forbidden'}});
 }
 const name=p==='/'?'control-mobile-v3.html':p.slice(1);
 const file=path.resolve(__dirname,'../../frontend',name);
 if(!fs.existsSync(file))return route.fulfill({status:404});
 return route.fulfill({body:fs.readFileSync(file),contentType:name.endsWith('.js')?'application/javascript':name.endsWith('.css')?'text/css':'text/html'});
 });
 await page.addInitScript(()=>sessionStorage.setItem('wokker_control_mobile_token','test-mobile'));
 await page.goto('http://control.test/');
 await expect(page.locator('#navigation')).toBeVisible();
 await expect(page.locator('#view h1')).toHaveText(guest?'Мои проверки':'Обзор');
 if(guest){await expect(page.locator('[data-page=overview]')).toBeHidden();await expect(page.locator('[data-page=corrections]')).toBeHidden();}
 if(!guest){await capture(page,'mobile-5-overview');await page.locator('[data-page=reports]').click();await expect(page.locator('#view h1')).toHaveText('Аудиты');await capture(page,'mobile-5-audits-empty');await page.locator('[data-page=corrections]').click();await expect(page.locator('#view h1')).toHaveText('Задачи');await capture(page,'mobile-5-tasks-empty');}
 await page.locator('[data-page=profile]').click();
 await expect(page.locator('#view h1')).toHaveText('Профиль');
 await expect(page.getByRole('button',{name:'Назначить проверку'})).toHaveCount(0);
 await capture(page,guest?'mobile-5-guest-profile':'mobile-5-profile');
 await page.locator('#logout').click();
 await expect(page.locator('#login')).toBeVisible();
 await expect(page.locator('#navigation')).toBeHidden();
 expect(await page.evaluate(()=>sessionStorage.getItem('wokker_control_mobile_token'))).toBeNull();
 if(guest)expect(calls).not.toContain('tasks');else expect(calls).toContain('tasks');
});
}
