const { test, expect } = require('@playwright/test');

const documentId = '12345678-1234-4234-8234-123456789abc';
const base = '/api/admin/medbook/documents/42';

async function login(page) {
    await page.route('**/api/admin/**', route=>{
        const path = new URL(route.request().url()).pathname;
        if(path==='/api/admin/login')return route.fulfill({json:{token:'fixture-session'}});
        if(path==='/api/admin/me')return route.fulfill({json:{profile:{full_name:'Тест',login:'abc12',is_super_admin:true,permissions:{}}}});
        if(path==='/api/admin/medbook/get')return route.fulfill({json:{user:{user_id:42,full_name:'Тестовый сотрудник',position:'Повар'},medbook:{},doctors:[],tests:[],vaccines:[]}});
        return route.fulfill({json:{}});
    });
    await page.goto('/admin.html');
    await page.locator('#login-login').fill('abc12');
    await page.locator('#login-password').fill('fixture-password');
    await page.locator('#login-btn').click();
    await expect(page.locator('#app')).toBeVisible();
}

test('medical scan uses separate authenticated API and attachment download', async ({page})=>{
    await login(page);
    let uploaded=false;
    const calls=[];
    await page.route('**/api/admin/medbook/documents/42**',route=>{
        const req=route.request(), url=new URL(req.url());
        calls.push({path:url.pathname,query:url.search,auth:req.headers().authorization,method:req.method()});
        if(req.method()==='POST'){
            expect(req.headers()['content-type']).toBe('application/pdf');
            expect(req.postDataBuffer().toString()).toBe('%PDF-1.7 fixture');
            uploaded=true;
            return route.fulfill({status:201,json:{ok:true,id:documentId}});
        }
        if(url.pathname===base+'/'+documentId)return route.fulfill({contentType:'application/octet-stream',body:'%PDF-1.7 fixture'});
        return route.fulfill({json:{documents:uploaded?[{id:documentId,media_type:'application/pdf',size:16,created_at:'2026-12-01T10:00:00Z'}]:[]}});
    });
    await page.evaluate(()=>openEditMedbook(42));
    await expect(page.locator('#medical-scan-list')).toHaveText('Документы не загружены');
    await page.locator('#medical-scan-file').setInputFiles({name:'fixture.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-1.7 fixture')});
    await page.locator('#medical-scan-upload').click();
    await expect(page.locator('#medical-scan-status')).toHaveText('Документ сохранён.');
    const downloadPromise=page.waitForEvent('download');
    await page.locator('#medical-scan-list').getByRole('button',{name:'Скачать'}).click();
    const download=await downloadPromise;
    expect(download.suggestedFilename()).toBe('medical-document.pdf');
    expect(calls.some(c=>c.method==='POST')).toBe(true);
    expect(calls.some(c=>c.path===base+'/'+documentId)).toBe(true);
    expect(calls.every(c=>c.query===''&&c.auth==='Bearer fixture-session')).toBe(true);
    await page.evaluate(()=>closeModal());
    await expect(page.locator('#medical-scan-list')).toBeEmpty();
});

test('closing medical card prevents late list from populating another modal',async({page})=>{
    await login(page);
    let release;
    const gate=new Promise(resolve=>{release=resolve;});
    let started;
    const requested=new Promise(resolve=>{started=resolve;});
    await page.route('**/api/admin/medbook/documents/42',async route=>{
        started();
        await gate;
        await route.fulfill({json:{documents:[{id:documentId,media_type:'application/pdf',size:16,created_at:'2026-12-01T10:00:00Z'}]}}).catch(()=>{});
    });
    await page.evaluate(()=>openEditMedbook(42));
    await requested;
    await page.evaluate(()=>{closeModal();openModal('Другая карточка','<p id="other-card">Другой сотрудник</p>','');});
    release();
    await expect(page.locator('#other-card')).toBeVisible();
    await expect(page.locator('#medical-scan-list')).toHaveCount(0);
});
