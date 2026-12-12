const {test,expect}=require('@playwright/test');

test('Unified mobile manifest preserves legacy identity and uses available public PNG icons', async ({ request }) => {
 const old = await (await request.get('/manifest.json')).json();
 const mobile = await (await request.get('/portal-mobile.webmanifest')).json();
 expect([old.id, old.start_url]).toEqual(['/','/']);
 expect([mobile.id, mobile.start_url, mobile.display]).toEqual(['/mobile','/mobile','standalone']);
 for (const icon of mobile.icons) {
  const response = await request.get(icon.src);
  expect(response.ok()).toBe(true);
  const image = await response.body(), size = Number(icon.sizes.split('x')[0]);
  expect(image.subarray(0,8).toString('hex')).toBe('89504e470d0a1a0a');
  expect([image.readUInt32BE(16), image.readUInt32BE(20)]).toEqual([size,size]);
 }
});
const fs=require('node:fs');const path=require('node:path');const vm=require('node:vm');
const root=path.resolve(__dirname,'../../frontend');
test('CONTROL manifest has independent identity and PNG icons',()=>{
 const m=JSON.parse(fs.readFileSync(path.join(root,'control-mobile.webmanifest'),'utf8'));
 expect(m.id).toBe('/control/mobile');expect(m.start_url).toBe('/control/mobile');expect(m.scope).toBe('/control/mobile');expect(m.display).toBe('standalone');
 for(const icon of m.icons){const b=fs.readFileSync(path.join(root,icon.src.slice(1)));const n=Number(icon.sizes.split('x')[0]);expect(b.subarray(0,8).toString('hex')).toBe('89504e470d0a1a0a');expect(b.readUInt32BE(16)).toBe(n);expect(b.readUInt32BE(20)).toBe(n)}
});
test('CONTROL worker isolates public shell from APIs and other products',async()=>{
 const handlers={},deleted=[],cached=[];const cache={addAll:async requests=>cached.push(...requests.map(x=>x.url)),match:async p=>p};
 class Req{constructor(url,opts){this.url=url;this.opts=opts}}
 vm.runInNewContext(fs.readFileSync(path.join(root,'control-mobile-sw.js'),'utf8'),{URL,Request:Req,self:{location:{origin:'https://example.test'},addEventListener:(name,fn)=>handlers[name]=fn,clients:{claim:async()=>{}}},caches:{open:async()=>cache,keys:async()=>['wokker-cache-v5','wokker-control-shell-old','other'],delete:async k=>deleted.push(k)},fetch:async()=>{throw Error('offline')}});
 let promise;handlers.install({waitUntil:p=>promise=p});await promise;expect(cached).toContain('/control/mobile');expect(cached.every(p=>!p.startsWith('/api/'))).toBe(true);
 handlers.activate({waitUntil:p=>promise=p});await promise;expect(deleted).toEqual(['wokker-control-shell-old']);
 function request(p,method='GET',auth=false){let intercepted=false,response;handlers.fetch({request:{url:'https://example.test'+p,method,headers:{has:()=>auth}},respondWith:p=>{intercepted=true;response=p}});return{intercepted,response}}
 for(const p of ['/api/control/checks','/sales','/timesheet','/admin','/control/mobile?token=x','/uploads/photo.jpg'])expect(request(p).intercepted).toBe(false);
 expect(request('/control/mobile','POST').intercepted).toBe(false);expect(request('/control/mobile','GET',true).intercepted).toBe(false);expect(await request('/control/mobile/').response).toBe('/control/mobile');
});
test('Root portal worker caches public assets only and retires old document caches',async()=>{
 const handlers={},deleted=[],assets=[];const origin='https://example.test';
 const cache={addAll:async paths=>assets.push(...paths),match:async request=>request.url};
 vm.runInNewContext(fs.readFileSync(path.join(root,'sw.js'),'utf8'),{URL,
   self:{location:{origin},addEventListener:(n,f)=>handlers[n]=f,clients:{claim:async()=>{}},skipWaiting:async()=>{}},
   caches:{open:async()=>cache,keys:async()=>['wokker-cache-v4','wokker-cache-v5','wokker-cache-v6','wokker-cache-v7','wokker-cache-v9','wokker-control-shell-v1','other'],delete:async k=>deleted.push(k)}});
 let promise;handlers.install({waitUntil:p=>promise=p});await promise;
 expect(assets).toEqual(['/manifest.json','/static/icon-192.svg','/static/icon-512.svg',
   '/portal-mobile.webmanifest','/portal-icon-192.png','/portal-icon-512.png','/portal-icon-maskable-512.png']);
 handlers.activate({waitUntil:p=>promise=p});await promise;
 expect(deleted).toEqual(['wokker-cache-v4','wokker-cache-v5','wokker-cache-v6','wokker-cache-v7']);
 function intercept(path,method='GET',auth=false){
   let result;handlers.fetch({request:{url:new URL(path,origin).href,method,headers:{has:()=>auth}},
     respondWith:p=>result=p});return result;
 }
 for(const path of ['/','/admin','/academy','/timesheet','/portal-pilot','/portal-pilot/employee','/control/mobile',
     '/mobile','/sales/mobile','/api/portal/mobile/workspace','/api/portal/mobile/login',
     '/api/portal/workspace','/manifest.json?token=something','https://other.invalid/manifest.json']){
   expect(intercept(path)).toBeUndefined();
 }
 expect(intercept('/manifest.json','GET',true)).toBeUndefined();
 expect(intercept('/portal-mobile.webmanifest','GET',true)).toBeUndefined();
 expect(intercept('/manifest.json','POST')).toBeUndefined();
 expect(await intercept('/manifest.json')).toBe(origin+'/manifest.json');
});
