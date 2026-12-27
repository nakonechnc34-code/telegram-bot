const { test, expect } = require("@playwright/test");
const http=require("node:http"),fs=require("node:fs"),path=require("node:path");
const root=path.resolve(__dirname,"../../routes/vendor_v2_assets");
const out=path.join(__dirname,"preview-artifacts");fs.mkdirSync(out,{recursive:true});
const fixture=JSON.parse(fs.readFileSync(path.join(__dirname,"projection-data.js"),"utf8").replace(/^window\.V2ProjectionFixture=/,"").replace(/;\s*$/,""));
let server,base,fail=false,requests=[];
test.beforeAll(async()=>{
  server=http.createServer((req,res)=>{
    const files={"/admin/vendor-exceptions-v2":["index.html","text/html"],"/admin/vendor-exceptions-v2.css":["page.css","text/css"],"/admin/vendor-exceptions-v2.js":["page.js","application/javascript"]};
    if(req.method==="GET"&&files[req.url]){const [file,mime]=files[req.url];res.writeHead(200,{"Content-Type":mime,"Cache-Control":"no-store"});return res.end(fs.readFileSync(path.join(root,file)));}
    if(req.method==="POST"&&req.url==="/api/admin/vendor-exceptions-v2/read"){
      let raw="";req.on("data",b=>raw+=b);req.on("end",()=>{
        requests.push(req.url);res.setHeader("Content-Type","application/json");
        if(fail){res.statusCode=503;return res.end('{"error":"unavailable"}');}
        const q=JSON.parse(raw);
        const rows=fixture.rows.filter(x=>(q.route===null||q.route===x.route_key)&&(q.state===null||q.state===x.state||
          (q.state==="unknown_result"&&["attempted","unconfirmed","inconsistent"].includes(x.state))));
        return res.end(JSON.stringify({...fixture,rows:rows.slice(0,q.limit),total:rows.length,truncated:rows.length>q.limit}));
      });return;
    }
    res.writeHead(404);res.end();
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));base="http://127.0.0.1:"+server.address().port;
});
test.afterAll(async()=>{await new Promise(resolve=>server.close(resolve));});

test("OFF-gated runtime asset wiring uses server result only, approved desktop layout",async({page})=>{
  await page.setViewportSize({width:1440,height:900});await page.goto(base+"/admin/vendor-exceptions-v2");
  await expect(page.getByText("Показано 5 из 5",{exact:true})).toBeVisible();
  await expect(page.getByText("Номер не подтверждён",{exact:true})).toHaveCount(5);
  await expect(page.getByText("МАКЕТ · ТЕСТОВЫЕ ДАННЫЕ",{exact:true})).toHaveCount(0);
  await expect(page.locator("#total-count")).toHaveText("5");
  await page.screenshot({path:path.join(out,"runtime-read-only-desktop.png"),fullPage:true});
  await page.getByRole("button",{name:"Неизвестный результат 1"}).click();
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await page.locator("tbody tr button").click();
  await expect(page.getByText("Повтор запрещён.",{exact:false})).toBeVisible();
  await expect(page.getByRole("button",{name:/Отправить/})).toHaveCount(0);
  await page.keyboard.press("Escape");
  fail=true;await page.getByRole("button",{name:"Обновить"}).click();
  await expect(page.getByText("Сверка недоступна. Данные не подтверждены.",{exact:true})).toBeVisible();
  await expect(page.locator("#total-count")).toHaveText("—");
  await expect(page.locator("tbody tr")).toHaveCount(0);
  fail=false;
  await page.getByRole("button",{name:"Обновить"}).click();
  await expect(page.locator("tbody tr")).toHaveCount(1);
  expect(requests.every(x=>x==="/api/admin/vendor-exceptions-v2/read")).toBeTruthy();
});
test("390px runtime UI preserves layout, unqualified cannot open a send action",async({page})=>{
  await page.setViewportSize({width:390,height:844});await page.goto(base+"/admin/vendor-exceptions-v2");
  await expect(page.locator("tbody tr")).toHaveCount(5);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({path:path.join(out,"runtime-read-only-mobile.png"),fullPage:true});
  await page.getByRole("button",{name:"Требуют доказательства 2"}).click();
  await expect(page.locator("tbody tr")).toHaveCount(2);
  await page.locator("tbody tr button").first().click();
  await expect(page.getByText("Первое наблюдение не подтверждено",{exact:false})).toBeVisible();
  await expect(page.getByRole("button",{name:/Отправить/})).toHaveCount(0);
});
