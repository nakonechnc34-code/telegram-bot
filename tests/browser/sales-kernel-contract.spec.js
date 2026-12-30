"use strict";
const {test,expect,devices}=require("@playwright/test");
const path=require("node:path");
const app=path.resolve(__dirname,"../../frontend");
const {defaultBrowserType,...phone}=devices["iPhone 13"];
test.use(phone);
const csp="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; manifest-src 'self'; frame-ancestors 'none'";
const today="2026-12-10", yesterday="2026-12-09";
const directory=Array.from({length:18},(_,i)=>({key:"fixture_"+i,name:"Ресторан "+String(i+1).padStart(2,"0")}));
const channelKey={"Касса":"hall","Доставка":"delivery","Приложение":"app","Киоск":"kiosk","Не распределено":"other"};
// This is an intentionally incomplete *test-only* adapter of the exact #917
// output shape. It proves neither backend authorization nor legacy parity.
function totals(cents,checks){
  return {turnover:(cents/100).toFixed(2),checks,discounts:null,
    channels:[{channel:"Касса",turnover:(cents/100).toFixed(2),checks:null,discounts:null}]};
}
function sampleKernel(keys,day,state){
  const points=keys.map((restaurant,i)=>{
    const metrics=totals(15000,null),closed=totals(10000,null);
    const freshness=state==="fresh"?"fresh":i===0?state==="incomplete"?"unknown":"stale":"fresh";
    return {restaurant,freshness,generation:freshness==="unknown"?null:1,
      observed_at:freshness==="unknown"?null:"2026-12-10T12:15:00+00:00",
      live:freshness==="fresh"?(day===today?metrics:closed):null,
      closed:freshness==="fresh"?closed:null,last_good:freshness==="unknown"?null:metrics};
  });
  return {state:"qualified",days:[{business_day:day,cutoff_hour:day===today?15:null,state,
    live:state==="fresh"?totals((day===today?15000:10000)*keys.length,null):null,
    closed:state==="fresh"?totals(10000*keys.length,null):null,
    last_good:state==="incomplete"?null:totals(15000*keys.length,null),restaurants:points}]};
}
function amount(value){
  if(value===null)return null;
  if(typeof value!=="string"||!/^[-]?\d+\.\d{2}$/.test(value))throw Error("unqualified fixture amount");
  const number=Number(value);
  if(!Number.isFinite(number)||Math.abs(number)>Number.MAX_SAFE_INTEGER/100)throw Error("unqualified fixture amount");
  return number;
}
function metrics(total){
  const sales=total?amount(total.turnover):null, discount=total?amount(total.discounts):null, checks=total?.checks??null;
  return {checks,avg_check:checks>0&&sales!==null?sales/checks:null,
    discount_share:discount!==null&&sales+discount>0?discount/(sales+discount):null};
}
function partialPreview(kernel,keys,day){
  const data=kernel.state==="qualified"&&kernel.days.length===1?kernel.days[0]:null;
  if(!data||data.business_day!==day||data.state!=="fresh"||!data.live||!data.closed||
    data.restaurants.length!==keys.length||data.restaurants.some((p,i)=>p.restaurant!==keys[i]||
      p.freshness!=="fresh"||!p.closed||!p.live))return null;
  const name=key=>directory.find(r=>r.key===key).name;
  const rows=data.restaurants.map(p=>({key:p.restaurant,name:name(p.restaurant),turnover:amount(p.closed.turnover)}));
  const channels=data.closed.channels.map(c=>({key:channelKey[c.channel],name:c.channel,
    turnover:amount(c.turnover),previous:null,checks:c.checks,previous_checks:null,checks_coverage:null}));
  const current=p=>({sales:amount(p.closed.turnover),...metrics(p.closed),
    ...Object.fromEntries(p.closed.channels.flatMap(c=>[[channelKey[c.channel],amount(c.turnover)],[channelKey[c.channel]+"_checks",c.checks]]))});
  // No invented prior-week values, historical buckets, coverage, empty
  // markers, matched-month discounts, or closed revision. Historical
  // discounts and refresh are not provisioned by this fixture.
  return {date_from:day,date_to:day,has_data:true,turnover:amount(data.closed.turnover),
    cutoff_hour:data.cutoff_hour,restaurants:rows,metrics:metrics(data.closed),previous_metrics:null,
    previous_turnover:null,previous_date_from:null,previous_date_to:null,
    timeline:[],comparisons:data.restaurants.map(p=>({key:p.restaurant,name:name(p.restaurant),current:current(p),previous:null})),
    channels,discount_month:null,live_today:day!==today?null:{
      date:day,turnover:amount(data.live.turnover),loaded_at:"15:15",
      channels:data.live.channels.map(c=>({type:c.channel,sales:amount(c.turnover),has_activity:true}))
    }};
}
async function setup(page,{role="tu",state="fresh"}={}){
  await page.clock.setFixedTime(new Date("2026-12-10T12:15:00Z"));
  const calls=[],scope=role==="owner"?directory.map(r=>r.key):role==="tu"?directory.slice(0,2).map(r=>r.key):[];
  // Mock only a same-origin already-authorized central boundary. The actual
  // server roles and private peer admission are separately tested; nothing
  // here establishes a real session, backend authorization or provider access.
  const assets={"": ["sales-mobile.html","text/html; charset=utf-8"],"/app.js":["sales-mobile.js","application/javascript"],
    "/app.css":["sales-mobile.css","text/css"],"/manifest.webmanifest":["sales-mobile.webmanifest","application/manifest+json"]};
  await page.route(url=>url.pathname.startsWith("/sales/mobile")&&Object.hasOwn(assets,url.pathname.slice("/sales/mobile".length)),route=>{
    const f=assets[new URL(route.request().url()).pathname.slice("/sales/mobile".length)];
    return route.fulfill({path:path.join(app,f[0]),headers:{"Content-Type":f[1],"Content-Security-Policy":csp,"Cache-Control":"no-store"}});
  });
  await page.route("**/api/portal/sales/*",route=>{
    const operation=route.request().url().split("/").pop();
    const status=role==="expired"?401:scope.length?200:403;
    if(status!==200)return route.fulfill({status,json:{}});
    if(operation==="restaurants")return route.fulfill({json:{restaurants:directory.filter(r=>scope.includes(r.key))}});
    const body=route.request().postDataJSON();calls.push({operation,body});
    if(operation!=="overview"||body.mobile_refresh||!["1d","yesterday"].includes(body.period))
      return route.fulfill({status:503,json:{error:"fixture_hold"}});
    const keys=body.restaurant_keys??scope;
    if(!Array.isArray(keys)||!keys.length||keys.some(k=>!scope.includes(k)))return route.fulfill({status:403,json:{}});
    const day=body.period==="1d"?today:yesterday;
    const projection=partialPreview(sampleKernel(keys,day,state),keys,day);
    return projection?route.fulfill({json:projection}):route.fulfill({status:503,json:{error:"fixture_hold"}});
  });
  await page.route(url=>url.pathname==="/",route=>route.fulfill({body:"<!doctype html><html lang='ru'><title>Mock portal</title><p>Портал (синтетический)</p></html>",contentType:"text/html; charset=utf-8"}));
  const external=[];
  await page.route(url=>url.origin!=="http://127.0.0.1:8765",route=>{external.push("non-local");return route.abort();});
  return {scope,calls,external};
}
test("qualified fixture only: existing mobile overview, scoped picker, null metrics and unsupported period HOLD",async({page})=>{
  const {calls,external}=await setup(page);
  await page.goto("/sales/mobile");
  await expect(page.locator("#live-amount")).toContainText("300");
  await expect(page.locator("#live-stamp")).toHaveText("Последнее обновление: 15:15 МСК");
  await expect(page.locator(".turnover-trigger")).toHaveCount(0);
  await expect(page.locator(".weekly-summary")).toContainText("Нет базы сравнения");
  for(const name of ["Чеки","Средний чек","Скидки"]){
    await expect(page.locator(".metric").filter({hasText:name}).locator("strong")).toHaveText("—");
  }
  await expect(page.locator("input[type=password]")).toHaveCount(0);
  await page.getByRole("button",{name:"По чекам",exact:true}).click();
  await expect(page.locator(".sales-mix")).toContainText("Общее число чеков не подтверждено");
  await expect(page.locator(".sales-mix .channel-mix")).toHaveCount(0);
  await page.locator(".weekly-comparison button").click();
  await expect(page.locator("#details .comparison-table tbody tr")).toHaveCount(2);
  await expect(page.locator("#details .comparison-table tbody tr").first().locator("td").nth(1)).toHaveText("—");
  await page.locator("#details").getByRole("button",{name:"Закрыть",exact:true}).click();
  await expect(page.locator("#details")).toBeHidden();
  expect(calls[0].body).toEqual({period:"1d",mobile_summary:true,channel:"all"});
  await page.locator("#choose-restaurants").click();
  await expect(page.locator("#restaurant-list input")).toHaveCount(2);
  await page.getByLabel("Ресторан 01",{exact:true}).uncheck();
  await page.locator("#apply-restaurants").click();
  await expect.poll(()=>calls.at(-1)?.body.restaurant_keys).toEqual(["fixture_1"]);
  await expect(page.locator("#live-amount")).toContainText("150");
  const forbidden=await page.evaluate(async()=>{const r=await fetch("/api/portal/sales/overview",{
    method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({period:"1d",mobile_summary:true,channel:"all",restaurant_keys:["fixture_2"]})});return r.status;});
  expect(forbidden).toBe(403);
  await page.getByRole("button",{name:"Вчера",exact:true}).click();
  await expect(page.locator("#live-amount")).toContainText("100");
  await expect(page.locator("#live-stamp")).not.toContainText("Последнее обновление");
  await page.getByRole("button",{name:"7 дней",exact:true}).click();
  await expect(page.locator("#status")).toHaveText("Отчёт временно недоступен.");
  await expect(page.locator("#live-amount")).toHaveCount(0);
  await expect(page.locator("#retry")).toBeVisible();
  expect(external).toEqual([]);
  await expect(page).toHaveURL(/\/sales\/mobile$/);
});
for(const state of ["stale","incomplete"]){
  test("HOLD "+state+": new kernel last-good cannot become live",async({page})=>{
    const {external}=await setup(page,{state});
    await page.goto("/sales/mobile");
    await expect(page.locator("#status")).toHaveText("Отчёт временно недоступен.");
    await expect(page.locator("#live-amount")).toHaveCount(0);
    await expect(page.locator("#live-stamp")).toHaveCount(0);
    expect(external).toEqual([]);
  });
}
test("central owner fixture sees 18 points; guest and expired session do not get data",async({browser})=>{
  for(const role of ["owner","guest","expired"]){
    const context=await browser.newContext(phone),page=await context.newPage();
    try{
      const {external}=await setup(page,{role});
      await page.goto("http://127.0.0.1:8765/sales/mobile");
      if(role==="owner"){
        await expect(page.locator("#live-amount")).toContainText(/2\s*700/);
        await page.locator("#choose-restaurants").click();
        await expect(page.locator("#restaurant-list input")).toHaveCount(18);
      }else if(role==="guest"){
        await expect(page.locator("#status")).toHaveText("Нет доступа к Sales.");
        await expect(page.locator("#live-amount")).toHaveCount(0);
      }else await expect(page).toHaveURL("http://127.0.0.1:8765/");
      expect(external).toEqual([]);
    }finally{await context.close();}
  }
});
