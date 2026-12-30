"use strict";
// Test-only local static entry profile. Every response is synthetic or the
// checked-in public asset; there is no provider, credential, or production URL.
const {chromium,webkit,devices}=require("../tests/browser/node_modules/playwright");
const {createServer}=require("node:http");
const {readFileSync}=require("node:fs");
const path=require("node:path");
const assert=require("node:assert/strict");
const {defaultBrowserType,...phone}=devices["iPhone 13"];
const engine=process.argv[2];
assert.ok(["chromium","webkit"].includes(engine));
const app=path.resolve(__dirname,"../frontend");
const assets={
  "/sales/mobile":["sales-mobile.html","text/html; charset=utf-8"],
  "/sales/mobile/app.js":["sales-mobile.js","application/javascript"],
  "/sales/mobile/app.css":["sales-mobile.css","text/css"],
  "/portal-module.js":["portal-module.js","application/javascript"],
  "/portal-module.css":["portal-module.css","text/css"],
  "/sales/mobile/manifest.webmanifest":["sales-mobile.webmanifest","application/manifest+json"],
  "/sales/mobile/icon-192.png":["sales-mobile-192.png","image/png"],
  "/sales/mobile/icon-512.png":["sales-mobile-512.png","image/png"]
};
const rows=Array.from({length:18},(_,i)=>({key:"point-"+i,name:"Ресторан "+String(i+1).padStart(2,"0"),turnover:950+i*10}));
const sum=rows.reduce((s,r)=>s+r.turnover,0);
const payload=JSON.stringify({turnover:sum,has_data:true,cutoff_hour:15,restaurants:rows,previous_turnover:sum,
  metrics:{checks:18,avg_check:950,discount_share:.04},previous_metrics:{checks:18,avg_check:950,discount_share:.03},
  channels:[{key:"hall",turnover:sum,checks:18}],
  comparisons:rows.map(row=>({...row,current:{sales:row.turnover,checks:1,hall:row.turnover},
    previous:{sales:row.turnover,checks:1,hall:row.turnover}})),
  timeline:Array.from({length:7},(_,i)=>({label:String(8+i).padStart(2,"0")+":00",
    actual:i===6?sum:0,previous:i===6?sum:0}))});
let apiMs, calls;
const staticMs=150, active=new Set();
const server=createServer((req,res)=>{
  const p=new URL(req.url,"http://127.0.0.1").pathname;
  const headers={"Cache-Control":"no-store","Content-Security-Policy":
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; img-src 'self'; manifest-src 'self'"};
  const reply=(status,type,body,wait=0)=>{
    calls.push({path:p,bytes:Buffer.byteLength(body),status});
    const timer=setTimeout(()=>{
      active.delete(timer);
      if(!res.destroyed){res.writeHead(status,{...headers,"Content-Type":type,"Content-Length":Buffer.byteLength(body)});res.end(body);}
    },wait);
    active.add(timer);
  };
  if(Object.hasOwn(assets,p)&&req.method==="GET"){
    const [file,type]=assets[p];return reply(200,type,readFileSync(path.join(app,file)),staticMs);
  }
  if(p==="/api/portal/sales/overview"&&req.method==="POST"){
    let data="";
    req.on("data",chunk=>{data+=chunk;if(data.length>10000)req.destroy();});
    req.on("end",()=>{
      let body;
      try{body=JSON.parse(data);}catch{return reply(400,"application/json","{}");}
      assert.deepEqual(body,{period:"1d",mobile_summary:true,channel:"all"});
      return reply(200,"application/json",payload,apiMs);
    });
    return;
  }
  reply(404,"text/plain","");
});
const round=x=>Math.round(x);
(async()=>{
  let browser;
  try{
    await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
    const base="http://127.0.0.1:"+server.address().port;
    browser=await ({chromium,webkit})[engine].launch();
    for(const latency of [0,1600]){
      const samples=[];
      for(let i=0;i<3;i++){
        apiMs=latency;calls=[];
        const context=await browser.newContext({...phone,serviceWorkers:"block"});
        const unexpected=[];
        await context.route("**/*",route=>{
          if(new URL(route.request().url()).origin!==base){unexpected.push("non-local");return route.abort();}
          return route.continue();
        });
        const page=await context.newPage();
        await page.addInitScript(()=>{
          window.entryMetrics={longTasks:null,firstReport:null};
          if(typeof PerformanceObserver==="function"&&PerformanceObserver.supportedEntryTypes?.includes("longtask")){
            window.entryMetrics.longTasks=[];
            new PerformanceObserver(list=>{for(const entry of list.getEntries())window.entryMetrics.longTasks.push(entry.duration);})
              .observe({type:"longtask",buffered:true});
          }
          // Observe the actual visible amount being inserted, then wait two frames
          // to avoid treating DOM mutation alone as a displayed frame.
          new MutationObserver(()=>{
            if(window.entryMetrics.firstReport!==null||!document.querySelector("#live-amount"))return;
            window.entryMetrics.firstReport=-1;
            requestAnimationFrame(()=>requestAnimationFrame(()=>{
              window.entryMetrics.firstReport=performance.now();
            }));
          }).observe(document,{subtree:true,childList:true});
        });
        const errors=[];page.on("pageerror",e=>errors.push(String(e)));
        await page.goto(base+"/sales/mobile",{waitUntil:"domcontentloaded"});
        await page.locator("#live-amount").waitFor();
        await page.waitForFunction(()=>window.entryMetrics?.firstReport>0);
        await page.locator(".turnover-trigger").waitFor();
        const value=await page.evaluate(()=>{
          const nav=performance.getEntriesByType("navigation")[0], paints=performance.getEntriesByType("paint");
          const api=performance.getEntriesByType("resource").find(r=>r.name.endsWith("/api/portal/sales/overview"));
          return {width:innerWidth,domReady:nav.domContentLoadedEventEnd,
            fcp:paints.find(r=>r.name==="first-contentful-paint")?.startTime??null,
            firstReport:window.entryMetrics.firstReport,apiStart:api?.startTime??null,
            apiEnd:api?.responseEnd??null,longTasks:window.entryMetrics.longTasks,
            resources:performance.getEntriesByType("resource").map(r=>({name:new URL(r.name).pathname,
              size:r.decodedBodySize??null,transfer:r.transferSize??null}))};
        });
        assert.equal(value.width,390);
        assert.equal(errors.length,0);
        assert.equal(unexpected.length,0);
        assert.equal(calls.filter(x=>x.path==="/api/portal/sales/overview").length,1);
        assert.equal((await page.locator("#live-amount").innerText()).replace(/[^0-9]/g,""),String(sum));
        samples.push({domReady:round(value.domReady),fcp:value.fcp===null?null:round(value.fcp),
          firstReport:round(value.firstReport),apiStart:value.apiStart===null?null:round(value.apiStart),
          apiEnd:value.apiEnd===null?null:round(value.apiEnd),longTaskCount:value.longTasks?.length??null,
          longTaskTotalMs:value.longTasks===null?null:round(value.longTasks.reduce((s,r)=>s+r,0)),
          criticalBytes:calls.filter(x=>x.status===200&&["/sales/mobile","/sales/mobile/app.js","/sales/mobile/app.css","/portal-module.js","/portal-module.css"].includes(x.path)).reduce((s,r)=>s+r.bytes,0),
          apiBytes:Buffer.byteLength(payload),resources:value.resources});
        await context.close();
      }
      console.log("SALES_ENTRY_PROFILE "+JSON.stringify({engine,staticMs,apiMs:latency,restaurants:18,samples}));
    }
  }finally{
    await browser?.close();
    for(const timer of active)clearTimeout(timer);
    server.closeAllConnections();server.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
