"use strict";
(() => {
  const page=document.getElementById("yandex-ratings-page"),nav=document.getElementById("yandex-ratings-nav");
  const url="/api/admin/yandex-ratings/";
  async function post(name,data) {
    const response=await fetch(url+name,{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
    if(!response.ok)throw Error("HTTP "+response.status);
    return response.json();
  }
  if(nav&&!page) {
    post("read",{}).then(()=>{nav.style.display="";}).catch(()=>{});
    return;
  }
  if(!page)return;
  const $=id=>document.getElementById(id);
  let current=null,busy=false,inputs=[],imageURL=null;
  function renderPoints(value){
    const wrapper=$("points");wrapper.replaceChildren();inputs=[];
    for(const p of value.points){
      const section=document.createElement("div");section.className="point";
      const title=document.createElement("strong");title.textContent=p.name+" · "+p.key;section.append(title);
      const fields=document.createElement("div");fields.className="point-fields";
      const item={restaurant_key:p.key};
      for(const src of ["vendor","maps"]){
        const label=document.createElement("label");
        label.textContent=src==="vendor"?"Яндекс Еда — видимый адрес":"Яндекс Карты — номер карточки";
        const input=document.createElement("input");input.autocomplete="off";input.maxLength=src==="vendor"?180:20;
        if(src==="maps")input.inputMode="numeric";
        input.value=value.binding?.mapping?.[p.key]?.[src]||"";
        label.append(input);fields.append(label);item[src]=input;
      }
      inputs.push(item);section.append(fields);wrapper.append(section);
    }
    $("verified").checked=false;
  }
  function paint(value,fill=true){
    current=value;
    const b=value.binding;
    if(fill){
      if(b){$("time").value=b.daily_time;$("topic").value=b.topic_link;}
      renderPoints(value);
    }
    const source=(id,label)=>{const s=value.sources[id];return label+": "+(!s?"нет снимка":(s.fresh?"актуальный":"устарел")+", "+s.count+" точек, "+new Date(s.observed_at).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"}));};
    $("state").textContent=(b?"Тест: "+({sent:"подтверждён",untested:"не выполнен",attempted:"не подтверждён",unconfirmed:"не подтверждён"}[b.test_state])+". Доставка: "+(b.enabled?"включена":"выключена"):"Не настроено.")+" "+source("vendor","Еда")+". "+source("maps","Карты")+". "+(value.last_dispatch?"Последняя сводка: "+value.last_dispatch.date+" · "+({sent:"отправлена",attempted:"исход неизвестен",skipped:"пропущена",unconfirmed:"не подтверждена"}[value.last_dispatch.state])+".":"Сводок ещё нет.");
    $("preview").textContent=value.preview;
    if(imageURL){URL.revokeObjectURL(imageURL);imageURL=null;}
    $("image").hidden=true;$("image").removeAttribute("src");
    $("status").textContent="Настройки доступны. "+(value.scheduler_enabled?"Планировщик разрешён.":"Планировщик выключен.")+" Автосбор источников не подключён.";
    buttons();
  }
  function buttons(){
    const b=current?.binding,ready=b&&current.points.length>0&&current.points.every(p=>b.mapping?.[p.key]?.vendor&&b.mapping?.[p.key]?.maps);
    $("save").disabled=busy||!current||!$("verified").checked;
    $("test").disabled=busy||!b||!current.test_available||b.test_state!=="untested"||b.enabled;
    $("enable").disabled=busy||!ready||!current?.send_available||!current.scheduler_enabled||b.test_state!=="sent"||b.enabled;
    $("disable").disabled=busy||!b||!b.enabled;
    $("ingest").disabled=busy||!b;
    $("refresh").disabled=busy;
    $("show-image").disabled=busy||!current||!current.points.length;
  }
  async function run(name,data,fill=true){
    if(busy)return;
    busy=true;buttons();
    try {paint(await post(name,data),fill);if(name==="snapshot")$("snapshot").value="";}
    catch(e){$("status").textContent="Операция недоступна или не подтверждена ("+e.message+"). Обновите статус.";}
    finally{busy=false;buttons();}
  }
  const revision=()=>({revision:current?.binding?.revision||null});
  $("verified").onchange=buttons;
  $("save").onclick=()=>run("save",{...revision(),daily_time:$("time").value,topic_link:$("topic").value,mapping:inputs.map(p=>({restaurant_key:p.restaurant_key,vendor:p.vendor.value,maps:p.maps.value}))});
  $("test").onclick=()=>run("test",revision());
  $("enable").onclick=()=>run("enable",revision());
  $("disable").onclick=()=>run("disable",revision());
  $("refresh").onclick=()=>run("read",{});
  $("show-image").onclick=async()=>{
    if(busy)return;
    busy=true;buttons();
    try{
      const response=await fetch(url+"preview",{method:"POST",credentials:"same-origin",cache:"no-store",headers:{"Content-Type":"application/json"},body:"{}"});
      if(!response.ok||!response.headers.get("Content-Type")?.startsWith("image/png"))throw Error("HTTP "+response.status);
      if(imageURL)URL.revokeObjectURL(imageURL);
      imageURL=URL.createObjectURL(await response.blob());$("image").src=imageURL;$("image").hidden=false;
    }catch(e){$("status").textContent="Карточка недоступна ("+e.message+")."; }
    finally{busy=false;buttons();}
  };
  $("ingest").onclick=()=>{try{run("snapshot",{...revision(),snapshot:JSON.parse($("snapshot").value)},false)}catch{$("status").textContent="Неверный формат JSON.";}};
  run("read",{});
})();
