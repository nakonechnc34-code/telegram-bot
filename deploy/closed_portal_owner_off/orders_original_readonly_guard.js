"use strict";
// Existing UI stays exact. This guard prevents held writes before network;
// native server independently enforces every path/body and live actor scope.
(() => {
  const request=window.fetch.bind(window);
  const allowed=new Set(["setup","history","form","territory_queue","summary","supplier_choices","supplier_routes","configure"]);
  const reject=()=>Promise.resolve(new Response(JSON.stringify({error:"Заказы пока доступны только для просмотра. Изменения не сохранены."}),{status:403,headers:{"Content-Type":"application/json"}}));
  window.fetch=(input,options={})=>{
    if(typeof input!=="string"||!input.startsWith("/api/portal/orders/")||(options.method||"GET").toUpperCase()!=="POST")return reject();
    const action=input.slice("/api/portal/orders/".length);
    if(!allowed.has(action))return reject();
    let body;
    try{body=JSON.parse(options.body);}catch(_){return reject();}
    if(!body||typeof body!=="object"||Array.isArray(body))return reject();
    if(action==="configure" && !["catalog","templates"].includes(body.action))return reject();
    if(action!=="configure"&&"action" in body)return reject();
    const headers=new Headers(options.headers||{});headers.delete("Authorization");
    return request(input,{...options,headers,credentials:"same-origin",cache:"no-store",redirect:"error"});
  };
})();
