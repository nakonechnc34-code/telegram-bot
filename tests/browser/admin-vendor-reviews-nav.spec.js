const { test, expect } = require('@playwright/test');
test.use({serviceWorkers:'block'});
for(const scenario of [
  {name:'default disabled',status:404,payload:{error:'unavailable'},allowed:false},
  {name:'generic unrelated success',status:200,payload:{users:[]},allowed:false},
  {name:'explicit owner capability',status:200,payload:{allowed:true},allowed:true},
]) {
  test('reviews admin nav '+scenario.name,async ({page})=>{
    let calls=0;
    await page.route('**/vendor-nav-test.html',route=>route.fulfill({
      contentType:'text/html',
      body:'<a id="vendor-review-nav" href="/admin/vendor-reviews" style="display:none;">Отзывы и жалобы</a><script src="/admin-vendor-reviews.js"></script>',
    }));
    await page.route('**/api/admin/vendor-reviews/scope',route=>{
      calls++;
      expect(route.request().headers()['x-wokker-portal']).toBe('admin');
      expect(route.request().postDataJSON()).toEqual({});
      return route.fulfill({status:scenario.status,json:scenario.payload});
    });
    await page.goto('/vendor-nav-test.html');
    await expect.poll(()=>calls).toBe(1);
    const link=page.locator('#vendor-review-nav');
    if(scenario.allowed){
      await expect(link).toBeVisible();
      await expect(link).toHaveClass('nav-item');
    }else{
      await expect(link).toBeHidden();
      await expect(page.locator('.nav-item')).toHaveCount(0);
    }
  });
}
