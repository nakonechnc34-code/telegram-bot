const {test,expect}=require('@playwright/test');
async function login(page,privileged){
    await page.route('**/api/admin/**',route=>{
        const path=new URL(route.request().url()).pathname;
        if(path==='/api/admin/login')return route.fulfill({json:{token:'fixture-session'}});
        if(path==='/api/admin/me')return route.fulfill({json:{profile:{full_name:'Тест',login:'abc12',is_super_admin:privileged,position:privileged?'Админ':'Менеджер',permissions:{}}}});
        return route.fulfill({json:{}});
    });
}
async function signIn(page){
    await page.goto('/admin.html');
    await page.locator('#login-login').fill('abc12');
    await page.locator('#login-password').fill('fixture-password');
    await page.locator('#login-btn').click();
    await expect(page.locator('#app')).toBeVisible();
}
test('privileged security counter uses bearer and clears at logout',async({page})=>{
    await login(page,true);
    await page.route('**/api/admin/security/notifications',route=>{
        expect(route.request().headers().authorization).toBe('Bearer fixture-session');
        expect(new URL(route.request().url()).search).toBe('');
        return route.fulfill({json:{open:3,critical:1,overdue:2}});
    });
    await signIn(page);
    await expect(page.locator('#security-incident-count')).toHaveText('3');
    await expect(page.locator('#security-incident-count')).toBeVisible();
    await page.evaluate(()=>{clearToken();showLogin();});
    await expect(page.locator('#security-incident-count')).toBeHidden();
    await expect(page.locator('#security-incident-count')).toHaveText('');
});
test('regular admin does not poll security notifications',async({page})=>{
    await login(page,false);
    let requests=0;
    await page.route('**/api/admin/security/notifications',route=>{requests++;return route.fulfill({status:403,json:{error:'forbidden'}});});
    await signIn(page);
    await expect(page.locator('#nav-security')).toBeHidden();
    await page.evaluate(()=>refreshSecurityNotifications());
    expect(requests).toBe(0);
});
