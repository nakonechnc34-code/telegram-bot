const { test, expect } = require("@playwright/test");
const { pathToFileURL } = require("node:url");
const path=require("node:path"),fs=require("node:fs");
const base=pathToFileURL(path.join(__dirname,"index.html")).href;
const out=path.join(__dirname,"preview-artifacts");fs.mkdirSync(out,{recursive:true});

for(const size of [{width:1440,height:900,name:"desktop"},{width:390,height:844,name:"mobile"}]){
  test("actual isolated PG17/mTLS projection "+size.name,async({page})=>{
    const unexpected=[];await page.context().route(/^https?:/,r=>{unexpected.push(r.request().url());return r.abort();});
    await page.setViewportSize({width:size.width,height:size.height});
    await page.goto(base+"?projection=1");
    await expect(page.getByText("Синтетическая проекция из изолированной PG17",{exact:true})).toBeVisible();
    await expect(page.locator("tbody tr")).toHaveCount(5);
    await expect(page.locator("#pending-count")).toHaveText("2");
    await expect(page.locator("#unknown-count")).toHaveText("1");
    await expect(page.getByText("Номер не подтверждён",{exact:true})).toHaveCount(5);
    await expect(page.getByText("Точка point12",{exact:true})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(size.width);
    await page.screenshot({path:path.join(out,"v2-projection-"+size.name+".png"),fullPage:true});
    await page.getByRole("button",{name:"Требуют доказательства 2"}).click();
    await expect(page.locator("tbody tr")).toHaveCount(2);
    await page.locator("tbody tr button").first().click();
    await expect(page.getByText("Первое наблюдение не подтверждено",{exact:false})).toBeVisible();
    await expect(page.getByRole("button",{name:"Отправить один раз"})).toHaveCount(0);
    await page.keyboard.press("Escape");
    await page.getByRole("button",{name:"Неизвестный результат 1"}).click();
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await page.locator("tbody tr button").click();
    await expect(page.getByText("Повтор запрещён.",{exact:true})).toBeVisible();
    await expect(page.getByRole("button",{name:"Отправить один раз"})).toHaveCount(0);
    await page.screenshot({path:path.join(out,"v2-projection-unknown-"+size.name+".png"),fullPage:true});
    await page.keyboard.press("Escape");
    await page.getByRole("button",{name:"Не отправлялись 2"}).click();
    await page.locator("tbody tr button").first().click();
    await expect(page.getByText("Ручная отправка недоступна:",{exact:false})).toBeVisible();
    await expect(page.getByRole("button",{name:"Отправить один раз"})).toHaveCount(0);
    expect(unexpected).toEqual([]);
  });
}
