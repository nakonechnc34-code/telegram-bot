// Own synthetic renderer; no foreign scripts, URLs, credentials or host APIs.
import {getQuickJS} from 'quickjs-emscripten';
import {readFileSync} from 'node:fs';
import {performance} from 'node:perf_hooks';
const raw=readFileSync(0,'utf8');
if(Buffer.byteLength(raw)>16384)process.exit(2);
const rows=JSON.parse(raw);
const wasm=await getQuickJS(),rt=wasm.newRuntime();
rt.setMemoryLimit(8*1024*1024);rt.setMaxStackSize(256*1024);
const ctx=rt.newContext(),start=performance.now();
rt.setInterruptHandler(()=>performance.now()-start>250);
try{
 const script=`
 const input={textContent:${JSON.stringify(JSON.stringify(rows))}};
 const root={children:[],appendChild(v){this.children.push(v)}};
 const document={getElementById(id){if(id==='data')return input;if(id==='reviews')return root;throw Error('fixture only')},createElement(tag){if(tag!=='article')throw Error('fixture only');return {tag,dataset:{},textContent:''}}};
 for(const r of JSON.parse(document.getElementById('data').textContent)){
  const e=document.createElement('article');
  e.dataset={id:r.id,point:r.point,rating:String(r.rating),hasComment:r.comment===null?'0':'1'};
  e.textContent=r.comment??'';
  document.getElementById('reviews').appendChild(e);
 }
 JSON.stringify(root.children);
 `;
 const result=ctx.evalCode(script);
 if(result.error){result.error.dispose();process.exitCode=3;}
 else{const out=ctx.getString(result.value);result.value.dispose();if(Buffer.byteLength(out)>16384)process.exitCode=4;else console.log(out);}
}finally{ctx.dispose();rt.dispose();}
