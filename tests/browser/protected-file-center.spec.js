const { test, expect } = require('@playwright/test');

async function login(page, profile) {
    await page.route('**/api/admin/**', route => {
        const path = new URL(route.request().url()).pathname;
        if (path === '/api/admin/login') return route.fulfill({json:{token:'fixture-session'}});
        if (path === '/api/admin/me') return route.fulfill({json:{profile:{full_name:'Тест',login:'abc12',permissions:{},...profile}}});
        return route.fulfill({json:{}});
    });
    await page.goto('/admin.html');
    await page.locator('#login-login').fill('abc12');
    await page.locator('#login-password').fill('fixture-password');
    await page.locator('#login-btn').click();
    await expect(page.locator('#app')).toBeVisible();
}

test('territory manager cannot open protected file center', async ({page}) => {
    await login(page,{is_super_admin:false,is_hr:false,position:'Территориальный управляющий'});
    await expect(page.locator('#nav-protected-files')).toBeHidden();
    await page.evaluate(()=>navigate('protectedFiles'));
    await expect(page.locator('#page-content')).not.toHaveAttribute('data-page','protectedFiles');
});

test('HR can inspect and confirm legacy file approval', async ({page}) => {
    await login(page,{is_super_admin:false,is_hr:true,position:'HR'});
    let approved = false;
    let payload;
    await page.route('**/api/admin/protected-files/inspect', route => route.fulfill({json:{
        filename:'legacy.pdf',exists:true,registered:false,
        references:[{kind:'standard',material_id:'41',status:'published',has_grant:approved,approved_by:approved?'3':null}],
        history:approved?[{actor_id:'3',kind:'standard',material_id:'41',action:'approve',created_at:'2026-12-01T10:00:00Z'}]:[]
    }}));
    await page.route('**/api/admin/protected-files/legacy-grant', route => {
        payload = route.request().postDataJSON();
        approved = true;
        return route.fulfill({json:{ok:true,changed:true}});
    });
    await page.locator('#nav-protected-files').click();
    await page.locator('#pf-name').fill('legacy.pdf');
    await page.getByRole('button',{name:'Проверить',exact:true}).click();
    const approve = page.getByRole('button',{name:'Согласовать',exact:true});
    await expect(approve).toBeVisible();
    page.once('dialog', d=>d.dismiss());
    await approve.click();
    expect(approved).toBe(false);
    page.once('dialog', d=>d.accept());
    await approve.click();
    await expect(page.getByRole('button',{name:'Отозвать',exact:true})).toBeVisible();
    expect(payload).toEqual({filename:'legacy.pdf',kind:'standard',material_id:41,action:'approve',confirmed:true});
});
