const {test, expect, devices} = require('@playwright/test');
const path = require('node:path');
const {defaultBrowserType, ...phone} = devices['iPhone 13'];
test.use(phone);
const base = 'http://localhost:32187';
for (const [mode, enabled, installed, status] of [
  ['off', false, true, 204], ['Safari', true, false, 204],
  ['saved', true, true, 204], ['failed', true, true, 503],
]) {
  test('iPhone news opt-in: ' + mode, async ({page}) => {
    await page.addInitScript(flag => {
      window.mockSubscriptions = [];
      Object.defineProperty(navigator,'standalone',{value:flag});
      Object.defineProperty(window,'PushManager',{value:class {}});
      Object.defineProperty(window,'Notification',{value:{permission:'default'}});
      const pushManager={subscribe(options) {
        window.mockSubscriptions.push({visible:options.userVisibleOnly, size:options.applicationServerKey.length});
        return Promise.resolve({toJSON(){return {endpoint:'https://mock.push.apple.com/test',
          keys:{auth:'mock-auth',p256dh:'mock-key'},expirationTime:null};}});
      }};
      Object.defineProperty(navigator,'serviceWorker',{value:{ready:Promise.resolve({
        scope:new URL('/',location.href).href,pushManager}),register:async()=>({})}});
    }, installed);
    const requests=[];
    const key=Buffer.concat([Buffer.from([4]),Buffer.alloc(64)]).toString('base64url');
    const root=path.resolve(__dirname,'../../frontend');
    await page.route('**/*',r => {
      const url = new URL(r.request().url()), pathname = url.pathname;
      if (url.origin !== base) return r.abort();
      if (pathname === '/mobile') return r.fulfill({path:path.join(root,'portal-mobile.html')});
      if (['/portal-mobile.js','/portal-mobile.css'].includes(pathname))
        return r.fulfill({path:path.join(root,pathname.slice(1))});
      if (pathname === '/api/portal/mobile/workspace')
        return r.fulfill({json:{workdesk_role:'employee',connected_modules:{
          staff:'/employer',...(enabled?{ios_news_push:{public_key:key}}:{})}}});
      if (pathname === '/api/portal/mobile/ios-news/subscription') {
        requests.push(r.request().postDataJSON());
        return r.fulfill({status});
      }
      if (pathname.startsWith('/api/')) return r.fulfill({json:{}});
      return r.fulfill({status:404});
    });
    await page.goto(base+'/mobile');
    await expect(page.locator('#workspace')).toBeVisible();
    const yes=page.getByRole('button',{name:'Включить уведомления о новостях'});
    const no=page.getByRole('button',{name:'Выключить уведомления о новостях'});
    const notice=page.locator('.ios-news-settings [role=status]');
    expect(await page.evaluate(()=>window.mockSubscriptions)).toEqual([]);
    expect(requests).toEqual([]);
    if (!enabled || !installed) {
      await expect(yes).toHaveCount(0);
      await expect(no).toHaveCount(0);
      return;
    }
    await yes.click();
    const error='Не удалось сохранить настройку';
    await expect(notice).toContainText(status===204?'Подписка на новости сохранена.':error);
    expect(await page.evaluate(()=>window.mockSubscriptions)).toEqual([{visible:true,size:65}]);
    expect(requests).toEqual([{action:'subscribe',consent:true,subscription:{
      endpoint:'https://mock.push.apple.com/test',keys:{auth:'mock-auth',p256dh:'mock-key'}}}]);
    await no.click();
    await expect(notice).toContainText(status===204?'Подписка на новости удалена.':error);
    expect(requests[1]).toEqual({action:'unsubscribe'});
  });
}

const ref='00000000-0000-4000-8000-000000000033';
for (const mode of ['current','next','revoked','no-grant','news','consent','cancelled','restored','point','point-cancel','point-invalid']) {
  test('iPhone work notification '+mode,async ({page})=>{
    const requests=[], root=path.resolve(__dirname,'../../frontend');
    const key=Buffer.concat([Buffer.from([4]),Buffer.alloc(64)]).toString('base64url');
    await page.addInitScript(()=>{
      Object.defineProperty(navigator,'standalone',{value:true});
      Object.defineProperty(window,'PushManager',{value:class {}});
      Object.defineProperty(window,'Notification',{value:{permission:'granted'}});
      const pushManager={subscribe:async()=>({toJSON:()=>({endpoint:'https://mock.push.apple.com/test',
        keys:{auth:'mock-auth',p256dh:'mock-key'}})})};
      Object.defineProperty(navigator,'serviceWorker',{value:{ready:Promise.resolve({
        scope:new URL('/',location.href).href,pushManager}),register:async()=>({})}});
    });
    await page.route('**/*',async r=>{
      const url=new URL(r.request().url()), pathname=url.pathname;
      if(url.origin!==base) return r.abort();
      if(pathname==='/mobile')return r.fulfill({path:path.join(root,'portal-mobile.html')});
      if(pathname==='/mobile/news')return r.fulfill({body:'Новости',contentType:'text/html; charset=utf-8'});
      if(['/portal-mobile.js','/portal-mobile.css'].includes(pathname))
        return r.fulfill({path:path.join(root,pathname.slice(1))});
      if(!pathname.startsWith('/api/'))return r.fulfill({status:404});
      requests.push([pathname,r.request().postDataJSON()]);
      if(pathname.endsWith('/workspace'))return r.fulfill({json:{workdesk_role:'employee',connected_modules:{
        staff:'/employer',ios_news_push:{public_key:key,schedule:true,...(mode.startsWith('point')?{point_capability:'personal_schedule_point_v7'}:{})},
        personal_week:mode==='no-grant'?null:'/api/portal/mobile/personal-week'}}});
      if(pathname.endsWith('/ios-work/open'))return r.fulfill({status:mode==='revoked'?403:200,
        json:{target:mode==='news'?'news':'personal_schedule',week:mode==='next'?'next':'current',
          cancelled_day:['cancelled','restored'].includes(mode)?'2026-12-23':undefined,
          ...(['point','point-cancel','point-invalid'].includes(mode)?{capability:'personal_schedule_point_v7',day:'2026-12-23',
            restaurant:'Вторая точка',cancelled_at_point:mode==='point-cancel',point_shifts:[{restaurant:mode==='point-invalid'?'Чужая точка':'Вторая точка',position:'Горячий цех',start:900,end:1020}]}:{})}});
      if(pathname.includes('/personal-week/'))return r.fulfill({json:{restaurant:'Тест',today:'2026-12-21',
        days:Array.from({length:7},(_,i)=>({date:'2026-12-'+(21+i),
          shifts:mode==='cancelled' && i===2?[]:[[600,840]],
          ...(mode==='point'&&i===2?{assignments:[{restaurant:'Вторая точка',position:'Горячий цех',start:900,end:1020}]}:{})}))}});
      if(pathname.endsWith('/subscription'))return r.fulfill({status:204});
      return r.fulfill({json:{}});
    });
    await page.goto(base+'/mobile'+(mode==='consent'?'':'#work-'+ref));
    if(mode==='consent'){
      const enable=page.getByRole('button',{name:'Включить уведомления о моих сменах'});
      await expect(enable).toBeVisible();
      expect(requests.filter(([url])=>url.endsWith('subscription'))).toHaveLength(0);
      await enable.click();
      await expect(page.getByText('Подписка на свои смены сохранена.')).toBeVisible();
      await page.getByRole('button',{name:'Выключить уведомления о моих сменах'}).click();
      await expect(page.getByText('Подписка на свои смены удалена.')).toBeVisible();
      const changes=requests.filter(([url])=>url.endsWith('subscription'));
      expect(changes.map(([url])=>url)).toEqual(Array(2).fill('/api/portal/mobile/ios-schedule/subscription'));
      expect(changes[0][1].consent).toBe(true);
      expect(changes[1][1]).toEqual({action:'unsubscribe'});
      return;
    }
    if(mode==='news')await expect(page).toHaveURL(base+'/mobile/news');
    else if(['current','next','cancelled','restored','point','point-cancel'].includes(mode)){
      const dialog=page.getByRole('dialog',{name:'Моё расписание'});
      await expect(dialog).toContainText('10:00–14:00');
      expect(requests[2][0]).toBe('/api/portal/mobile/personal-week/'+(mode==='next'?'next':'current'));
      if(['point','point-cancel'].includes(mode)){
        const event=dialog.getByRole('region',{name:'Изменение личной смены'});
        await expect(event).toContainText((mode==='point-cancel'?'Отмена смены: ':'Изменение смены: ')+'Вторая точка');
        await expect(event).toContainText('15:00–17:00, Горячий цех');
        await expect(dialog.locator('li.personal-selected')).toContainText('23');
        await expect(dialog.locator('li.personal-selected')).toContainText('10:00–14:00');
      }
      if(mode==='cancelled'){
        await expect(dialog.getByText('Смена отменена')).toHaveCount(1);
        await expect(dialog.locator('li').nth(2)).toContainText('Смена отменена');
      }else await expect(dialog).not.toContainText('Смена отменена');
    }else{
      await expect(page.locator('#workspace')).toBeVisible();
      expect(requests.some(([url])=>url.includes('personal-week'))).toBe(false);
    }
    expect(requests[0][0]).toBe('/api/portal/mobile/workspace');
    expect(requests[1]).toEqual(['/api/portal/mobile/ios-work/open',{handle:ref,...(mode.startsWith('point')?{capability:'personal_schedule_point_v7'}:{})}]);
    expect(page.url()).not.toContain(ref);
  });
}

for (const mode of ['delayed','rejected','wrong-scope','missing-manager','timeout','unsubscribe']) {
  test('iPhone worker preparation: '+mode, async ({page}) => {
    const calls=[], root=path.resolve(__dirname,'../../frontend');
    const key=Buffer.concat([Buffer.from([4]),Buffer.alloc(64)]).toString('base64url');
    await page.addInitScript(mode => {
      Object.defineProperty(navigator,'standalone',{value:true});
      Object.defineProperty(window,'PushManager',{value:class {}});
      Object.defineProperty(window,'Notification',{value:{permission:'granted'}});
      const reg={scope:new URL(mode==='wrong-scope'?'/wrong/':'/',location.href).href,
        pushManager:mode==='missing-manager'?null:{subscribe:async()=>({toJSON:()=>({
          endpoint:'https://mock.push.apple.com/test',keys:{auth:'mock-auth',p256dh:'mock-key'}})})}};
      const ready=new Promise((resolve,reject)=>{
        window.resolveWorker=()=>mode==='rejected'?reject(new Error('worker')):resolve(reg);
      });
      Object.defineProperty(navigator,'serviceWorker',{value:{ready,register:async()=>({})}});
    }, mode);
    await page.route('**/*',r=>{
      const url=new URL(r.request().url()), pathname=url.pathname;
      if(url.origin!==base)return r.abort();
      if(pathname==='/mobile')return r.fulfill({path:path.join(root,'portal-mobile.html')});
      if(['/portal-mobile.js','/portal-mobile.css'].includes(pathname))
        return r.fulfill({path:path.join(root,pathname.slice(1))});
      if(pathname==='/api/portal/mobile/workspace')return r.fulfill({json:{
        workdesk_role:'employee',connected_modules:{staff:'/employer',ios_news_push:{public_key:key}}}});
      if(pathname.endsWith('/ios-news/subscription')){
        calls.push(r.request().postDataJSON());return r.fulfill({status:204});
      }
      if(pathname.startsWith('/api/'))return r.fulfill({json:{}});
      return r.fulfill({status:404});
    });
    await page.goto(base+'/mobile');
    const yes=page.getByRole('button',{name:'Включить уведомления о новостях'});
    const no=page.getByRole('button',{name:'Выключить уведомления о новостях'});
    const notice=page.locator('.ios-news-settings [role=status]');
    await expect(notice).toHaveText('Подготовка уведомлений…');
    await expect(yes).toBeDisabled();
    await expect(no).toBeEnabled();
    expect(calls).toEqual([]);
    if(mode==='unsubscribe'){
      await no.click();
      await expect(notice).toHaveText('Подписка на новости удалена.');
      await page.evaluate(()=>window.resolveWorker());
      await expect(yes).toBeEnabled();
      await expect(notice).toHaveText('Подписка на новости удалена.');
      expect(calls).toEqual([{action:'unsubscribe'}]);
    }else if(mode==='delayed'){
      await page.evaluate(()=>window.resolveWorker());
      await expect(yes).toBeEnabled();
      await expect(notice).toHaveText('');
      expect(calls).toEqual([]);
    }else{
      if(mode!=='timeout')await page.evaluate(()=>window.resolveWorker());
      await expect(notice).toContainText(mode==='timeout'?'Уведомления пока не готовы.':'Не удалось подготовить уведомления.',{timeout:8000});
      await expect(yes).toBeDisabled();
      await expect(no).toBeEnabled();
      if(mode==='timeout'){
        await page.evaluate(async()=>{window.resolveWorker();await new Promise(resolve=>setTimeout(resolve,30));});
        await expect(yes).toBeEnabled();
        await expect(notice).toHaveText('');
      }
      expect(calls).toEqual([]);
    }
  });
}
