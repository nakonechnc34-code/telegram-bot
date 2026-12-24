// Fixed synthetic fixture only. Never accept scripts, URLs, credentials or input.
import {getQuickJS} from 'quickjs-emscripten';
import {performance} from 'node:perf_hooks';
const execute = (wasm, source) => {
  const rt=wasm.newRuntime();
  rt.setMemoryLimit(8*1024*1024); rt.setMaxStackSize(256*1024);
  const ctx=rt.newContext(), start=performance.now();
  rt.setInterruptHandler(()=>performance.now()-start>250);
  try {
    const r=ctx.evalCode(source);
    if(r.error){const e=ctx.dump(r.error);r.error.dispose();return {error:e?.message};}
    const value=ctx.getString(r.value);r.value.dispose();return {value};
  } finally {ctx.dispose();rt.dispose();}
};
try {
  if(typeof process.getuid!=='function'||process.getuid()===0||process.argv.length!==2)process.exit(11);
  const wasm=await getQuickJS();
  const a=execute(wasm,`JSON.stringify([1,4,5].map(x=>x<=3?'complaint':x===4?'review':'praise'))`);
  if(a.value!=='["complaint","review","praise"]')process.exit(12);
  const b=execute(wasm,`JSON.stringify(['fetch','XMLHttpRequest','WebSocket','document','process','require','std','os'].every(k=>typeof globalThis[k]==='undefined'))`);
  if(b.value!=='true')process.exit(13);
  const c=execute(wasm,`new ArrayBuffer(16*1024*1024); JSON.stringify("unexpected")`);
  if(!/out of memory/i.test(c.error||''))process.exit(14);
  const d=execute(wasm,`while(true){}`);
  if(d.error!=='interrupted')process.exit(15);
  const e=execute(wasm,`JSON.stringify({recovered:true})`);
  if(e.value!=='{"recovered":true}')process.exit(16);
  process.exit(0);
} catch {process.exit(17);}
