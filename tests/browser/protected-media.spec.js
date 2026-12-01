const { test, expect } = require('@playwright/test');

const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII=', 'base64');

for (const path of ['/admin.html', '/index.html']) {
  test(path + ' renders protected media without URL credentials and clears on logout', async ({ page }) => {
    await page.route('**/api/**', route => route.fulfill({ json: {} }));
    const requests = [];
    await page.route('**/uploads/media-fixture.png*', route => {
      requests.push({ url: route.request().url(), authorization: route.request().headers().authorization });
      return route.fulfill({ contentType: 'image/png', body: png });
    });
    await page.goto(path);
    await page.waitForFunction(() => typeof syncProtectedMedia === 'function');
    await page.evaluate(() => {
      setToken('browser-fixture-session');
      const img = document.createElement('img');
      img.id = 'protected-media-fixture';
      img.dataset.protectedMedia = '/uploads/media-fixture.png?token=obsolete&webToken=obsolete';
      document.body.appendChild(img);
    });
    const img = page.locator('#protected-media-fixture');
    await expect(img).toHaveAttribute('src', /^blob:/);
    await expect.poll(() => requests.length).toBe(1);
    expect(new URL(requests[0].url).search).toBe('');
    expect(requests[0].authorization).toBe('Bearer browser-fixture-session');
    await page.evaluate(() => clearToken());
    await expect(img).not.toHaveAttribute('src', /.+/);
    await page.evaluate(() => document.body.appendChild(document.createElement('span')));
    await expect(img).not.toHaveAttribute('src', /.+/);
    expect(requests.length).toBe(1);
  });

  test(path + ' never attaches session header to third-party media', async ({ page }) => {
    await page.route('**/api/**', route => route.fulfill({ json: {} }));
    await page.goto(path);
    await page.waitForFunction(() => typeof syncProtectedMedia === 'function');
    const requests = [];
    await page.route('https://images.unsplash.com/media-fixture.png*', route => {
      requests.push({ url: route.request().url(), authorization: route.request().headers().authorization });
      return route.fulfill({ contentType: 'image/png', body: png });
    });
    await page.evaluate(() => {
      setToken('browser-fixture-session');
      const img = document.createElement('img');
      img.dataset.protectedMedia = 'https://images.unsplash.com/media-fixture.png?token=obsolete&webToken=obsolete';
      document.body.appendChild(img);
    });
    await expect.poll(() => requests.length).toBe(1);
    expect(requests[0].authorization).toBeUndefined();
    expect(new URL(requests[0].url).search).toBe('');
  });
}
