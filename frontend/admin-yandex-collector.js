"use strict";
(()=>{
 const panel=document.getElementById("collector-panel");
 if(!panel)return;
 const $=id=>document.getElementById(id);
 let busy=false;
 async function post(op,body){
   const res=await fetch("/api/admin/yandex-collectors/"+op,{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json","X-Wokker-Portal":"admin"},body:JSON.stringify(body)});
   if(!res.ok)throw Error("unavailable");
   return res.json();
 }
 function clearSecret(){$("collector-secret").value="";$("collector-manifest").textContent="";}
 function setBusy(value){busy=value;$("collector-mint").disabled=value;$("collector-refresh").disabled=value;}
 async function list(){
   const data=await post("list",{});
   if(!Array.isArray(data.credentials))throw Error("invalid");
   const host=$("collector-list");host.replaceChildren();
   for(const item of data.credentials){
     const line=document.createElement("p");
     const label=document.createElement("span");
     label.textContent=item.scope+" · "+item.restaurant_count+" ресторанов · "+(item.revoked_at?"отозван":"до "+new Date(item.expires_at).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК");
     line.append(label);
     if(!item.revoked_at){
       const del=document.createElement("button");del.textContent="Отозвать";
       del.onclick=async()=>{if(busy)return;setBusy(true);clearSecret();
         try{await post("revoke",{credential_id:item.credential_id});await list();$("collector-status").textContent="Доступ отозван."}
         catch{$("collector-status").textContent="Не подтверждено; обновите список."}finally{setBusy(false)}
       };line.append(del);
     }
     host.append(line);
   }
 }
 $("collector-refresh").onclick=async()=>{if(busy)return;clearSecret();setBusy(true);try{await list()}catch{$("collector-status").textContent="Список недоступен."}finally{setBusy(false)}};
 $("collector-mint").onclick=async()=>{
   if(busy||!$("collector-confirm").checked)return;
   setBusy(true);clearSecret();
   try{
      const data=await post("mint",{scope:$("collector-scope").value,ttl_days:Number($("collector-ttl").value)});
      if(typeof data.authorization!=="string"||!data.authorization.startsWith("WokkerCollector "))throw Error("invalid");
      $("collector-secret").value=data.authorization;
      $("collector-manifest").textContent=JSON.stringify(data.manifest,null,2);
      $("collector-status").textContent="Новый доступ выдан один раз; прежний доступ этого назначения отозван. Сохраните только в доверенном хранилище.";
      $("collector-confirm").checked=false;
      await list();
   }catch{clearSecret();$("collector-status").textContent="Выдача не подтверждена. Проверьте список; не повторяйте вслепую."}
   finally{setBusy(false)}
 };
 $("collector-clear").onclick=clearSecret;
 window.addEventListener("pagehide",clearSecret);
 document.addEventListener("visibilitychange",()=>{if(document.hidden)clearSecret()});
 post("scope",{}).then(async data=>{
   if(data?.allowed===true&&Object.keys(data).length===1){panel.hidden=false;await list();}
 }).catch(()=>{});
})();
