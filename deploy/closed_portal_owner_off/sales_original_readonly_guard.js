"use strict";
// This convenience guard avoids even requesting held operations. It is not
// authorization: the native server must independently check cookie, grants,
// current restaurant scope, method, body and every response. No legacy login.
(() => {
  const request = window.fetch.bind(window);
  const post = new Set([
    "/api/sales/me","/api/sales/restaurants","/api/sales/dashboard",
    "/api/sales/restaurant-turnover","/api/sales/order-type-report",
    "/api/sales/hourly-average","/api/sales/hourly-comparison",
    "/api/sales/plans","/api/sales/rating","/api/sales/products","/api/sales/records",
    "/api/sales/order-type-settings",
    "/api/portal/sales/overview","/api/portal/sales/plans","/api/portal/sales/rating",
    "/api/portal/sales/home-preview","/api/portal/logout"
  ]);
  const rejected = () => Promise.resolve(new Response(JSON.stringify({
    error:"Действие пока недоступно: продажи работают в режиме чтения."
  }),{status:403,headers:{"Content-Type":"application/json"}}));
  window.fetch = function(input,options={}) {
    if(typeof input!=="string"||!input.startsWith("/")||input.startsWith("//"))return rejected();
    let url;try{url=new URL(input,location.origin);}catch(_){return rejected();}
    if(url.origin!==location.origin||url.search||url.hash||url.pathname!==input)return rejected();
    const method=(options.method||"GET").toUpperCase();
    if(method==="GET"&&input==="/api/portal/sales/restaurants") {
      if(options.body!=null)return rejected();
    } else if(method==="POST"&&post.has(input)) {
      let body;try{body=JSON.parse(options.body);}catch(_){return rejected();}
      if(!body||typeof body!=="object"||Array.isArray(body))return rejected();
      if(input==="/api/sales/plans") {
        if("action" in body&&body.action!=="get")return rejected();
      } else if(input==="/api/sales/order-type-settings") {
        if(body.action!=="get")return rejected();
      } else if("action" in body)return rejected();
      if(input==="/api/portal/logout"&&Object.keys(body).length)return rejected();
    } else return rejected();
    const headers=new Headers(options.headers||{});
    headers.delete("Authorization");
    // Native session is the authority; the legacy feature marker is not a trusted request header.
    headers.delete("X-Wokker-Portal");
    return request(input,{...options,method,headers,credentials:"same-origin",cache:"no-store",redirect:"error"});
  };
})();
