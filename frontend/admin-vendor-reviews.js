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
        if(value?.allowed===true&&Object.keys(value).length===1){const heading=document.getElementById("yandex-nav-heading");if(heading){heading.classList.add("sd-nav-heading");heading.style.display="";}link.classList.add("nav-item");link.style.display="";}
      }).catch(()=>{});
    };
    const observer=new MutationObserver(reveal);
    observer.observe(marker,{attributes:true,attributeFilter:["style"]});
    reveal();
    return;
  }
  if(!page)return;
  const $=id=>document.getElementById(id);
  let current=null,busy=false,observation=null;
  function paint(value,fill=true) {
    current=value;
    $("aggregate-panel").hidden=value.aggregate_available!==true;
    $("observation-panel").hidden=value.observation_manual_available!==true;
    const b=value.binding;
    const delivery=value.observation_delivery_territory;
    $("delivery-territory").textContent=delivery?.ready===true?
      (delivery.name+" · Ресторанов: "+delivery.points.length+" — "+delivery.points.map(p=>p.name).join(", ")):
      "Территория не выбрана или настройки темы различаются. Новые оценки Vendor не отправляются.";
    if(fill&&b) {$("topic").value=b.topic_link;$("complaint").checked=b.complaint_enabled;$("neutral").checked=b.neutral_enabled;$("praise").checked=b.praise_enabled;$("interval").value=String(b.interval_minutes)}
    for(const source of ["vendor","maps"]){$(source+"-toggle").checked=!!b?.sources[source]?.selected;}
    $("id-state").textContent="Подтверждённые ID отзывов: Яндекс Еда — "+(value.source_ids_verified?.vendor===true?"да":"нет")+"; Яндекс Карты — "+(value.source_ids_verified?.maps===true?"да":"нет")+". Неподтверждённый источник нельзя включить.";
    $("maps-state").textContent=value.maps_registry_complete?"Реестр соответствует всем активным ресторанам. Полный первый снимок нужен для подключения.":"Нет подтверждённого полного реестра.";
    if(fill)$("cards").value=JSON.stringify(value.cards.map(card=>({...card,verified:true})),null,2);
    $("state").textContent=b?
      ("Тест: "+({sent:"подтверждён",untested:"не выполнен",attempted:"не подтверждён",unconfirmed:"не подтверждён"}[b.test_state]||"неизвестно")+
       ". Доставка: "+(b.enabled?"включена":"выключена")+"."):
       "Не настроено.";
    $("result").textContent=b?["vendor","maps"].map(source=>{
      const s=b.sources[source];
      return (source==="vendor"?"Яндекс Еда":"Яндекс Карты")+": "+(s.enabled?(s.armed!==true?"требуется новая база после проверки источника":s.baseline_ready?"сравнение готово":"ждём полную базу"):"выключено")+
        ". Последняя проверка: "+(s.last_checked?new Date(s.last_checked).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК, "+s.last_count+" отзывов":"нет данных")+
        "\n"+JSON.stringify(s.counts,null,2)
    }).join("\n\n"):"";
    $("points").textContent=value.points.map(p=>p.key+" — "+p.name).join("\n");
    $("status").textContent="Настройки доступны. Автоматический сбор здесь не запущен.";
    buttons();
  }
  function buttons(){
    const b=current&&current.binding, source=$("snapshot-source").value, selected=b?.sources[source], pending=selected?.counts.pending>0;
    $("vendor-toggle").disabled=busy||!b||(!b.sources.vendor.selected&&current?.source_ids_verified?.vendor!==true);
    $("maps-toggle").disabled=busy||!b||(!b.sources.maps.selected&&(!current?.maps_registry_complete||current?.source_ids_verified?.maps!==true));
    $("save-cards").disabled=busy||!b||b.sources.maps.enabled;
    $("save").disabled=busy||!current;
    $("test").disabled=busy||!b||!current.test_available||b.test_state!=="untested"||b.enabled;
    const chosen=b?["vendor","maps"].filter(s=>b.sources[s].selected):[];
    $("enable").disabled=busy||!b||!current.send_available||b.test_state!=="sent"||b.enabled||!chosen.length||chosen.some(s=>current?.source_ids_verified?.[s]!==true);
    $("disable").disabled=busy||!b||!b.enabled;
    $("ingest").disabled=busy||!selected||!selected.enabled||selected.armed!==true||!current.send_available||current?.source_ids_verified?.[source]!==true;
    $("dispatch").disabled=busy||!selected||!selected.enabled||selected.armed!==true||!current.send_available||!pending||current?.source_ids_verified?.[source]!==true;
    $("rearm-source").disabled=busy||!b||!b.enabled||!selected?.selected||!current.send_available||current?.source_ids_verified?.[source]!==true||!$("rearm-confirm").checked;
    $("refresh").disabled=busy;
    $("aggregate-ingest").disabled=busy||current?.aggregate_available!==true;
    const manual=current?.observation_manual_available===true;
    $("observation-ingest").disabled=busy||!manual;
    $("observation-next").disabled=busy||!manual;
    $("observation-dispatch").disabled=busy||!manual||!observation||!$("observation-confirm").checked;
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
  $("dispatch").onclick=()=>run("dispatch",{...revision(),source:$("snapshot-source").value},false);
  $("snapshot-source").onchange=()=>{$("rearm-confirm").checked=false;buttons();};
  $("rearm-confirm").onchange=buttons;
  $("rearm-source").onclick=()=>{if(!$("rearm-confirm").checked)return;void run("rearm",{...revision(),source:$("snapshot-source").value},false);$("rearm-confirm").checked=false;};
  for(const source of ["vendor","maps"])$(source+"-toggle").onchange=()=>run("source",{...revision(),source,enabled:$(source+"-toggle").checked},false);
  $("save-cards").onclick=()=>{try{void run("cards",{...revision(),cards:JSON.parse($("cards").value)})}catch{$("status").textContent="Некорректный реестр JSON"}};
  $("ingest").onclick=()=>{try{const snapshot=JSON.parse($("snapshot").value);void run("snapshot",{...revision(),source:$("snapshot-source").value,snapshot},false)}catch{$("status").textContent="Некорректный JSON"}};
  $("aggregate-ingest").onclick=async()=>{
    if(busy||current?.aggregate_available!==true)return;
    let snapshot;try{snapshot=JSON.parse($("aggregate-snapshot").value)}catch{$("aggregate-status").textContent="Некорректный JSON";return}
    busy=true;buttons();
    try{
      const data=await post("aggregate",{snapshot});
      if(data?.accepted!==true)throw Error("unexpected");
      $("aggregate-snapshot").value="";
      $("aggregate-status").textContent="Подтверждённый снимок принят: "+data.restaurant_days+" ресторанодней, "+data.total_reviews+" отзывов.";
    }catch{
      $("aggregate-status").textContent="Снимок не принят. Проверьте полноту, фильтр, даты и доступ; нули не сохранены.";
    }finally{busy=false;buttons()}
  };
  function clearObservation(){
    observation=null;$("observation-item").textContent="";
    $("observation-comment").value="";$("observation-confirm").checked=false;
  }
  async function observationRun(name,payload){
    if(busy||current?.observation_manual_available!==true)return;
    clearObservation();busy=true;buttons();
    try{
      const data=await post("observation-"+name,payload);
      if(name==="snapshot"){
        $("observation-json").value="";
        $("observation-status").textContent="Принято: "+data.visible+". Новых в очереди: "+data.queued+(data.baseline?". База без отправки истории.":".");
      }else if(name==="next"&&data.state==="ready"){
        const {observation_id,restaurant_key,order_number,rating,observed_at}=data;
        observation={observation_id,restaurant_key,order_number,rating,observed_at};
        $("observation-item").textContent=restaurant_key+" · "+order_number+" · "+rating+"/5";
        $("observation-status").textContent="Сверьте карточку Vendor и комментарий перед отправкой.";
      }else if(data.state==="empty")$("observation-status").textContent="Новых оценок в очереди нет.";
      else $("observation-status").textContent="Статус: "+({sent:"отправлено",unconfirmed:"не подтверждено; не повторять",suppressed:"подавлено"}[data.state]||"неизвестно; обновите снимок");
    }catch(e){$("observation-status").textContent="Операция недоступна ("+e.message+"). Не повторяйте отправку вслепую."}
    finally{busy=false;buttons()}
  }
  $("observation-confirm").onchange=buttons;
  $("observation-ingest").onclick=()=>{try{void observationRun("snapshot",JSON.parse($("observation-json").value))}catch{$("observation-status").textContent="Некорректный JSON"}};
  $("observation-next").onclick=()=>void observationRun("next",{});
  $("observation-dispatch").onclick=()=>{if(observation&&$("observation-confirm").checked)void observationRun("dispatch",{...observation,comment:$("observation-comment").value||null})};
  void run("read",{});
})();
