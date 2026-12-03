const {test,expect}=require('@playwright/test');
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
test('Root portal worker preserves CONTROL caches',async()=>{
 const handlers={},deleted=[];vm.runInNewContext(fs.readFileSync(path.join(root,'sw.js'),'utf8'),{URL,self:{addEventListener:(n,f)=>handlers[n]=f,clients:{claim:()=>{}}},caches:{keys:async()=>['wokker-cache-v4','wokker-cache-v5','wokker-cache-v6','wokker-control-shell-v1','other'],delete:async k=>deleted.push(k)}});
 let promise;handlers.activate({waitUntil:p=>promise=p});await promise;expect(deleted).toEqual(['wokker-cache-v4','wokker-cache-v5']);
 let intercept=false;handlers.fetch({request:{url:'https://example.test/control/mobile'},respondWith:()=>intercept=true});expect(intercept).toBe(false);
});
