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
