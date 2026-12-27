const { test, expect } = require('@playwright/test');

test('Vendor attempted no-repeat preview requires exact explicit owner decision', async ({page}) => {
  const calls=[];
  let state='attempted';
  const checked_at='2026-12-27T20:30:00+00:00', decision_digest='a'.repeat(64);
  await page.route('**/api/**', async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/admin/vendor-reviews/read'){
      return route.fulfill({json:{ordinary_quarantine_available:true,binding:null,cards:[],points:[]}});
    }
    if(path==='/api/admin/vendor-reviews/territories'){
      const body=route.request().postDataJSON();calls.push(body);
      if(body.operation==='ordinary_quarantine_preview'){
        return route.fulfill({json:{ready:true,uncertain:1,restaurant:'Synthetic restaurant',rating:5,
          claimed_at:checked_at,proof_state:'visible',original_state:state,decision_digest,checked_at}});
      }
      if(body.operation==='ordinary_quarantine_commit'){
        return route.fulfill({json:{state:'ordinary_quarantined_no_retry',uncertain:1}});
      }
    }
    return route.fulfill({json:{}});
  });
  await page.goto('/admin-vendor-reviews.html');
  const box=page.locator('#ordinary-quarantine'),status=page.locator('#ordinary-status'),
        preview=page.locator('#ordinary-preview'),confirm=page.locator('#ordinary-confirm'),commit=page.locator('#ordinary-commit');
  await expect(box).toBeVisible();
  await expect(commit).toBeDisabled();
  await preview.click();
  await expect(status).toContainText('Допуск нового поколения подтверждён оператором');
  await expect(status).toContainText('Доставка неизвестна');
  await expect(commit).toBeDisabled();
  expect(calls).toEqual([{operation:'ordinary_quarantine_preview'}]);
  await confirm.check();
  await expect(commit).toBeEnabled();
  await commit.click();
  await expect(status).toContainText('Запрет повтора зафиксирован');
  await expect(status).toContainText('Доставка не подтверждена');
  expect(calls[1]).toEqual({operation:'ordinary_quarantine_commit',decision_digest,checked_at,confirm:true});
  await expect(commit).toBeDisabled();
  state='unconfirmed';
  await preview.click();
  await expect(status).toContainText('Доставка неизвестна');
  await expect(status).not.toContainText('Допуск нового поколения');
  await expect(commit).toBeDisabled();
  state='invalid';
  await preview.click();
  await expect(status).toContainText('Не подтверждено');
  await expect(commit).toBeDisabled();
  expect(calls.map(x=>x.operation)).toEqual([
    'ordinary_quarantine_preview','ordinary_quarantine_commit','ordinary_quarantine_preview','ordinary_quarantine_preview'
  ]);
});
