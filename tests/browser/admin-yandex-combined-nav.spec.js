const {test,expect}=require('@playwright/test');
test.use({serviceWorkers:'block'});
for(const scenario of [
  {name:'both disabled',superadmin:true,reviews:{error:'unavailable'},ratings:{users:[]},visible:0},
  {name:'only ratings',superadmin:true,reviews:{allowed:false},ratings:{allowed:true},visible:1},
  {name:'both exact owner capabilities',superadmin:true,reviews:{allowed:true},ratings:{allowed:true},visible:2},
  {name:'ordinary role no probes',superadmin:false,reviews:{allowed:true},ratings:{allowed:true},visible:0},
]){
  test('combined Yandex heading '+scenario.name,async({page})=>{
    const calls=[];
    await page.route('**/combined-yandex-nav.html',route=>route.fulfill({contentType:'text/html',
      body:'<script>const PORTAL_ADMIN=true; function isSuperAdmin(){return '+scenario.superadmin+'}</script><button id="nav-admins"></button><div id="yandex-nav-heading" style="display:none;">Яндекс</div><a id="vendor-review-nav" href="/admin/vendor-reviews" style="display:none;">Отзывы и жалобы</a><a id="yandex-ratings-nav" href="/admin/yandex-ratings" style="display:none;">Рейтинги Яндекса</a><script src="/admin-vendor-reviews.js"></script><script src="/admin-yandex-ratings.js"></script>'}));
    for(const [path,payload] of [['vendor-reviews',scenario.reviews],['yandex-ratings',scenario.ratings]]){
      await page.route('**/api/admin/'+path+'/scope',route=>{
        expect(route.request().headers()['x-wokker-portal']).toBe('admin');
        expect(route.request().postDataJSON()).toEqual({});
        calls.push(path);
        return route.fulfill({json:payload});
      });
    }
    await page.goto('/combined-yandex-nav.html');
    if(scenario.superadmin)await expect.poll(()=>calls.length).toBe(2);
    else await page.locator('#nav-admins').evaluate(element=>{element.style.display='none'});
    await expect(page.locator('.nav-item')).toHaveCount(scenario.visible);
    const heading=page.locator('#yandex-nav-heading');
    if(scenario.visible){await expect(heading).toBeVisible();await expect(page.locator('#yandex-nav-heading.sd-nav-heading')).toHaveCount(1);}
    else {await expect(heading).toBeHidden();await expect(page.locator('.sd-nav-heading')).toHaveCount(0);}
    if(!scenario.superadmin)expect(calls).toEqual([]);
  });
}
