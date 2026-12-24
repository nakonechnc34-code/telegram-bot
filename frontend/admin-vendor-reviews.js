"use strict";
(() => {
  const page=document.getElementById("vendor-reviews-page"), link=document.getElementById("vendor-review-nav");
  const url="/api/admin/vendor-reviews/";
  async function post(name,data) {
    const response=await fetch(url+name,{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json","X-Wokker-Portal":"admin"},body:JSON.stringify(data)});
    if(!response.ok)throw Error("HTTP "+response.status);
    return response.json();
  }
  if(link&&!page) {
    const marker=document.getElementById("nav-admins");
    if(!marker)return;
    let tried=false;
    const reveal=()=>{
      if(tried||typeof PORTAL_ADMIN==="undefined"||PORTAL_ADMIN!==true||typeof isSuperAdmin!=="function"||!isSuperAdmin())return;
      tried=true;observer.disconnect();
      post("scope",{}).then(value=>{
        if(value?.allowed===true&&Object.keys(value).length===1){link.classList.add("nav-item");link.style.display="";}
      }).catch(()=>{});
    };
    const observer=new MutationObserver(reveal);
    observer.observe(marker,{attributes:true,attributeFilter:["style"]});
    reveal();
    return;
  }
  if(!page)return;
  const $=id=>document.getElementById(id);
  let current=null,busy=false;
  function paint(value,fill=true) {
    current=value;
    const b=value.binding;
    if(fill&&b) {$("topic").value=b.topic_link;$("complaint").checked=b.complaint_enabled;$("neutral").checked=b.neutral_enabled;$("praise").checked=b.praise_enabled;$("interval").value=String(b.interval_minutes)}
    $("state").textContent=b?
      ("Тест: "+({sent:"подтверждён",untested:"не выполнен",attempted:"не подтверждён",unconfirmed:"не подтверждён"}[b.test_state]||"неизвестно")+
       ". Доставка: "+(b.enabled?"включена, "+(b.baseline_ready?"база сравнения готова":"ждём первый полный снимок"):"выключена")+
       ". Последняя проверка: "+(b.last_checked?new Date(b.last_checked).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК, "+b.last_count+" отзывов":"нет данных")):"Не настроено.";
    $("result").textContent=b?JSON.stringify(b.counts,null,2):"";
    $("points").textContent=value.points.map(p=>p.key+" — "+p.name).join("\n");
    $("status").textContent="Настройки доступны. Автоматический сбор здесь не запущен.";
    buttons();
  }
  function buttons(){
    const b=current&&current.binding, pending=b&&b.counts.pending>0;
    $("save").disabled=busy||!current;
    $("test").disabled=busy||!b||!current.test_available||b.test_state!=="untested"||b.enabled;
    $("enable").disabled=busy||!b||!current.send_available||b.test_state!=="sent"||b.enabled;
    $("disable").disabled=busy||!b||!b.enabled;
    $("ingest").disabled=busy||!b||!b.enabled||!current.send_available;
    $("dispatch").disabled=busy||!b||!b.enabled||!current.send_available||!pending;
    $("refresh").disabled=busy;
  }
  async function run(name,data,fill=true){
    if(busy)return;
    busy=true;buttons();
    try {paint(await post(name,data),fill);if(name==="snapshot")$("snapshot").value=""}
    catch(e){$("status").textContent="Операция недоступна или не подтверждена ("+e.message+"). Не повторяйте отправку вслепую. Обновите статус."}
    finally{busy=false;buttons()}
  }
  const revision=()=>({revision:current?.binding?.revision||null});
  $("save").onclick=()=>run("save",{...revision(),topic_link:$("topic").value,complaint_enabled:$("complaint").checked,neutral_enabled:$("neutral").checked,praise_enabled:$("praise").checked,interval_minutes:Number($("interval").value)});
  $("test").onclick=()=>run("test",revision());
  $("enable").onclick=()=>run("enable",revision());
  $("disable").onclick=()=>run("disable",revision());
  $("refresh").onclick=()=>run("read",{});
  $("dispatch").onclick=()=>run("dispatch",revision(),false);
  $("ingest").onclick=()=>{try{const snapshot=JSON.parse($("snapshot").value);void run("snapshot",{...revision(),snapshot},false)}catch{$("status").textContent="Некорректный JSON"}};
  void run("read",{});
})();
