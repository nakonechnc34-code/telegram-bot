const {test,expect}=require('@playwright/test');

for (const mode of ['missing','same','rotated']) {
  test('push key '+mode+' respects configured key and user action',async({page})=>{
    const submissions=[];
    await page.route('**/api/**',route=>{
      if(new URL(route.request().url()).pathname==='/api/push/subscribe')
        submissions.push(route.request().postDataJSON().subscription);
      return route.fulfill({json:{ok:true}});
    });
    await page.goto('/index.html');
    await page.waitForFunction(()=>typeof initPushNotifications==='function');
    await page.evaluate(async mode=>{
      const expected=Uint8Array.from({length:65},(_,i)=>i===0?4:i);
      const old=expected.slice();old[64]=99;
      const stats=window.pushFixture={unsubscribe:0,subscribe:0};
      let current={options:{applicationServerKey:(mode==='same'?expected:old).buffer},
        toJSON:()=>({endpoint:'https://fixture.invalid/old'}),
        unsubscribe:async()=>{stats.unsubscribe++;current=null;return true;}};
      const registration={pushManager:{
        getSubscription:async()=>current,
        subscribe:async options=>{
          stats.subscribe++;
          if(!options.applicationServerKey.every((v,i)=>v===expected[i]))throw Error('wrong public key');
          current={options:{applicationServerKey:expected.buffer},toJSON:()=>({endpoint:'https://fixture.invalid/new'})};
          return current;
        }
      }};
      Object.defineProperty(navigator.serviceWorker,'ready',{configurable:true,value:Promise.resolve(registration)});
      Object.defineProperty(window,'Notification',{configurable:true,value:{permission:'granted',requestPermission:async()=>'granted'}});
      setToken('browser-fixture-session');
      document.getElementById('login-screen').style.display='none';
      const loader=document.getElementById('global-loader');if(loader)loader.style.display='none';
      BOOT={push_public_key:mode==='missing'?null:btoa(String.fromCharCode(...expected)).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'')};
      let btn=document.getElementById('enable-push-btn');
      if(!btn){btn=document.createElement('button');btn.id='enable-push-btn';document.body.appendChild(btn);}
      else{document.body.appendChild(btn);}
      btn.textContent='Включить уведомления';
      await initPushNotifications();
    },mode);
    if(mode==='missing'){
      await expect(page.locator('#enable-push-btn')).toBeHidden();
      expect(submissions).toHaveLength(0);
    }else if(mode==='same'){
      await expect.poll(()=>submissions.length).toBe(1);
      expect(submissions[0].endpoint).toBe('https://fixture.invalid/old');
    }else{
      await expect(page.locator('#enable-push-btn')).toHaveText('Обновить подписку на уведомления');
      expect(submissions).toHaveLength(0);
      expect(await page.evaluate(()=>window.pushFixture)).toEqual({unsubscribe:0,subscribe:0});
      await page.locator('#enable-push-btn').click();
      await expect.poll(()=>submissions.length).toBe(1);
      expect(submissions[0].endpoint).toBe('https://fixture.invalid/new');
    }
    expect(await page.evaluate(()=>window.pushFixture)).toEqual(mode==='rotated'?{unsubscribe:1,subscribe:1}:{unsubscribe:0,subscribe:0});
  });
}
