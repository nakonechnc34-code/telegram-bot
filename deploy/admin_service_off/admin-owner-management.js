"use strict";
(() => {
  let checking=false;
  async function sync(){
    const nav=document.getElementById("nav"),old=document.getElementById("nav-owner-management-status");
    const owner=typeof ME!=="undefined"&&ME?.is_super_admin===true&&typeof PORTAL_ADMIN!=="undefined"&&PORTAL_ADMIN===true;
    if(!owner){old?.remove();return;}
    if(!nav||old||checking)return;
    checking=true;
    try{
      const r=await fetch("/api/portal/owner/management/status",{credentials:"same-origin",cache:"no-store"});
      if(!r.ok||!ME?.is_super_admin||document.getElementById("nav-owner-management-status"))return;
      const d=await r.json();if(d?.format!=="WOKKER_MANAGEMENT_STATUS_V1"||d.management_write_api!==false||d.provider_calls!==false)return;
      const b=document.createElement("a");b.className="nav-item";b.id="nav-owner-management-status";b.href="/management";b.textContent="Состояние сервера";nav.append(b);
    }catch{}finally{checking=false;}
  }
  const app=document.getElementById("app"),nav=document.getElementById("nav");
  if(app)new MutationObserver(sync).observe(app,{attributes:true,attributeFilter:["style"]});
  if(nav)new MutationObserver(sync).observe(nav,{childList:true});
  void sync();
})();
