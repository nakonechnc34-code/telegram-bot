"use strict";
(() => {
  const page=document.getElementById("yandex-ratings-page"),nav=document.getElementById("yandex-ratings-nav");
  const url="/api/admin/yandex-ratings/";
  async function post(name,data) {
    const response=await fetch(url+name,{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json","X-Wokker-Portal":"admin"},body:JSON.stringify(data)});
    if(!response.ok)throw Error("HTTP "+response.status);
    return response.json();
  }
  if(nav&&!page) {
    // Admin bootstrap reveals its existing superadmin item only after a real profile response.
    // Avoid even probing the feature for ordinary admin/HR or legacy/mobile surfaces.
    const marker=document.getElementById("nav-admins");
    if(!marker)return;
    let tried=false;
    const reveal=()=>{
      if(tried||typeof PORTAL_ADMIN==="undefined"||PORTAL_ADMIN!==true||typeof isSuperAdmin!=="function"||!isSuperAdmin())return;
      tried=true;observer.disconnect();
      post("scope",{}).then(value=>{if(value?.allowed===true&&Object.keys(value).length===1){const heading=document.getElementById("yandex-nav-heading");if(heading){heading.classList.add("sd-nav-heading");heading.style.display="";}nav.classList.add("nav-item");nav.style.display="";}}).catch(()=>{});
    };
    const observer=new MutationObserver(reveal);
    observer.observe(marker,{attributes:true,attributeFilter:["style"]});reveal();
    return;
  }
  if(!page)return;
  const $=id=>document.getElementById(id);
  const weekdays=["Пн","Вт","Ср","Чт","Пт","Сб","Вс"];
  const outcomes={sent:"отправлена",attempted:"исход неизвестен",skipped:"пропущена",unconfirmed:"не подтверждена"};
  let current=null,busy=false,inputs=[],imageURL=null,selected=null,periodInputs={};
  let correction=null,recovery=null;
  const selectedSchedule=()=>current?.schedules.find(s=>s.schedule_id===selected)||null;
  const scopeName=id=>id===null?"Вся сеть":current?.territories.find(t=>t.id===id)?.name||"Территория недоступна";
  const days=()=>Array.from($("days").querySelectorAll("input"));
  function resetImage(){if(imageURL){URL.revokeObjectURL(imageURL);imageURL=null;}$("image").hidden=true;$("image").removeAttribute("src");}
  function renderPoints(value){
    const wrapper=$("points");wrapper.replaceChildren();inputs=[];
    for(const p of value.points){
      const section=document.createElement("div");section.className="point";
      const title=document.createElement("strong");title.textContent=p.name+" · "+p.key;section.append(title);
      const fields=document.createElement("div");fields.className="point-fields";
      const item={restaurant_key:p.key};
      for(const src of ["vendor","maps"]){
        const label=document.createElement("label");
        label.textContent=src==="vendor"?"Яндекс.Доставка — видимый адрес":"Яндекс.Карты — номер карточки";
        const input=document.createElement("input");input.autocomplete="off";input.maxLength=src==="vendor"?180:20;
        if(src==="maps")input.inputMode="numeric";
        input.value=value.mapping?.[p.key]?.[src]||"";
        label.append(input);fields.append(label);item[src]=input;
      }
      inputs.push(item);section.append(fields);wrapper.append(section);
    }
    $("verified").checked=false;
    $("mapping-json").value="";$("mapping-import-status").textContent="";
  }
  function periodDefault(day){return [day===2||day===4?2:3,1];}
  function moscowDay(){
    const parts=Object.fromEntries(new Intl.DateTimeFormat("en-CA",{timeZone:"Europe/Moscow",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date()).map(x=>[x.type,x.value]));
    return new Date(Date.UTC(Number(parts.year),Number(parts.month)-1,Number(parts.day)));
  }
  function periodHint(day,a,b){
    const today=moscowDay(),weekday=(today.getUTCDay()+6)%7,slot=new Date(today);
    slot.setUTCDate(slot.getUTCDate()+(day-weekday+7)%7);
    function offset(n){const d=new Date(slot);d.setUTCDate(d.getUTCDate()-n);return d.toLocaleDateString("ru-RU",{timeZone:"UTC"});}
    return 1<=b&&b<=a&&a<=7?offset(a)+" — "+offset(b):"Неверный период";
  }
  function buildPeriods(b){
    const area=$("periods");area.replaceChildren();periodInputs={};
    for(let d=0;d<7;d++){
      const values=b?.overview_periods?.[String(d)]||periodDefault(d);
      const row=document.createElement("div");row.className="point-fields";row.style.padding="6px 0";
      const from=document.createElement("input"),through=document.createElement("input");
      from.type=through.type="number";from.min=through.min="1";from.max=through.max="7";from.step=through.step="1";from.value=String(values[0]);through.value=String(values[1]);
      const first=document.createElement("label");first.textContent=weekdays[d]+" · с N дней назад";first.append(from);
      const last=document.createElement("label");last.textContent="по M дней назад";last.append(through);
      const hint=document.createElement("small");hint.textContent=periodHint(d,Number(from.value),Number(through.value));
      row.append(first,last,hint);area.append(row);periodInputs[d]={from,through,row,hint};
      from.oninput=through.oninput=()=>{hint.textContent=periodHint(d,Number(from.value),Number(through.value));};
    }
    refreshPeriods();
  }
  function refreshPeriods(){
    for(const d of days()){
      const p=periodInputs[Number(d.value)];if(p)p.row.hidden=!d.checked||!$("overview").checked;
    }
  }
  function collectPeriods(){
    return Object.fromEntries(days().filter(d=>d.checked).map(d=>{const p=periodInputs[Number(d.value)];return [d.value,[Number(p.from.value),Number(p.through.value)]];}));
  }
  function fillEditor(){
    const b=selectedSchedule();
    $("editor-title").textContent=b?"Редактирование расписания":"Новое расписание";
    $("territory").replaceChildren();
    for(const t of [{id:"",name:"Вся сеть"},...(current?.territories||[])]){
      const opt=document.createElement("option");opt.value=t.id;opt.textContent=t.name;$("territory").append(opt);
    }
    if(b?.territory_id&&!current.territories.some(t=>t.id===b.territory_id)){
      const opt=document.createElement("option");opt.value=b.territory_id;opt.textContent="Территория недоступна";$("territory").append(opt);
    }
    $("territory").value=b?.territory_id||"";
    $("territory").disabled=b?.include_maps===false;
    $("rating-source-help").textContent=b?.include_maps===false?"Источники рейтинга: только Яндекс Еда. Карты выключены для этого расписания.":"Источники рейтинга: Яндекс.Доставка и Яндекс.Карты.";
    const d=b?.vendor_readiness;
    $("vendor-report-readiness").hidden=!d;
    $("vendor-report-readiness").textContent=d?"Готовность отчёта: "+(d.scope_ready?"территория и график подтверждены":"проверьте 6 точек, 14 в сети, Пн/Ср/Пт 15:30")+
      " · "+(d.service_ready?"Еда и Деливери":"оба сервиса не подтверждены")+
      " · "+(d.period?d.period.join(" — "):"сегодня не день отчёта")+
      " · "+(d.aggregate_ready?"агрегат полный":"полного агрегата нет")+
      " · рейтинг "+d.ratings+"/"+d.territory_points+", прогноз "+d.forecasts+"/"+d.territory_points+
      (d.rating_snapshot_complete?" · снимок сети полный":" · снимок сети не подтверждён"):"";
    $("topic").value=b?.topic_link||"";$("time").value=b?.daily_time||"10:00";
    for(const d of days())d.checked=b?b.weekdays.includes(Number(d.value)):true;
    $("overview").checked=b?.include_overview||false;
    buildPeriods(b);
    $("overview-help").textContent=current?.overview_available?"Отправляется отдельной карточкой, без повторов.":"Дополнительный источник пока не подключён.";
    resetImage();resetCorrection();resetRecovery();renderRecovery();buttons();
  }
  function renderSchedules(){
    $("schedules").replaceChildren();
    for(const b of current.schedules){
      const item=document.createElement("div");item.className="schedule";
      const title=document.createElement("strong");title.textContent=scopeName(b.territory_id)+" · "+b.daily_time+" МСК · "+b.weekdays.map(d=>weekdays[d]).join(", ");item.append(title);
      const info=document.createElement("p");info.textContent=(b.enabled?"Включено":"Выключено")+" · "+b.scope_count+" точек · "+(b.mapping_ready?"соответствия готовы":"нужна сверка")+" · тест "+({sent:"подтверждён",untested:"не выполнен",attempted:"не подтверждён",unconfirmed:"не подтверждён"}[b.test_state]);item.append(info);
      if(b.include_maps===false){const source=document.createElement("p");source.textContent="Рейтинги: только Яндекс Еда";item.append(source);}
      for(const kind of ["ratings","overview"]){
        if(kind==="overview"&&!b.include_overview)continue;
        const line=document.createElement("p");const d=b.last_dispatch?.[kind];
        line.textContent=(kind==="ratings"?"Рейтинги":"Жалобы и пятёрки")+": "+(d?d.date+" · "+outcomes[d.state]:"пока нет отправок")+(b.missed_previous_day?.[kind]?" · пропущен запланированный день"+(b.previous_scheduled_day?" "+b.previous_scheduled_day:"")+", нет попытки отправки":"");
        item.append(line);
      }
      const edit=document.createElement("button");edit.type="button";edit.textContent="Настроить";edit.onclick=()=>{selected=b.schedule_id;fillEditor();};item.append(edit);$("schedules").append(item);
    }
  }
  function paint(value,fill=true){
    resetCorrection();resetRecovery();$("correction-panel").hidden=value.correction_available!==true;
    current=value;
    if(selected&&!selectedSchedule())selected=null;
    if(fill){renderPoints(value);fillEditor();}
    renderSchedules();renderRecovery();
    const source=(id,label)=>{const s=value.sources[id];return label+": "+(!s?"нет снимка":(s.fresh?"актуальный":"устарел")+", "+s.count+" точек, "+new Date(s.observed_at).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"}));};
    $("state").textContent=source("vendor","Доставка")+". "+source("maps","Карты")+".";
    $("preview").textContent=value.preview;resetImage();
    $("status").textContent="Настройки доступны. "+(value.scheduler_enabled?"Планировщик разрешён.":"Планировщик выключен.")+" Автосбор источников не подключён.";
    buttons();
  }
  function buttons(){
    const b=selectedSchedule();
    $("new").disabled=busy||!current;
    $("save-mapping").disabled=busy||!current||!$("verified").checked;
    $("mapping-import").disabled=busy||!current||!inputs.length;
    $("save-schedule").disabled=busy||!current;
    $("test").disabled=busy||!b||!current.test_available||b.test_state!=="untested"||b.enabled;
    $("enable").disabled=busy||!b||!b.mapping_ready||!current?.scheduler_enabled||(b.include_overview&&!current.overview_available)||b.test_state!=="sent"||b.enabled;
    $("disable").disabled=busy||!b||!b.enabled;
    $("overview").disabled=busy||(!current?.overview_available&&!b?.include_overview);
    $("ingest").disabled=busy||!current?.mapping_revision;
    $("refresh").disabled=busy;
    const d=b?.vendor_readiness;
    const invalid=b?.include_maps===false&&(!d?.scope_ready||!d.period);
    $("show-image").disabled=invalid||!!d&&(!d.rating_snapshot_complete||d.ratings!==6||d.forecasts!==6)||busy||!current||!(b?b.scope_count:current.points.length);
    $("show-overview").disabled=invalid||!!d&&!d.aggregate_ready||busy||!current?.overview_available||!(b?b.scope_count:current.points.length);
    $("correction-panel").hidden=current?.correction_available!==true||b?.include_maps===false;
    $("prepare-correction").disabled=busy||!current?.correction_available||b?.include_maps===false||!b?.enabled||b.last_dispatch?.ratings?.state!=="sent";
    $("send-correction").disabled=busy||!current?.correction_available||b?.include_maps===false||!correction||!$("confirm-correction").checked;
    $("recovery-kind").disabled=busy;
    $("prepare-recovery").disabled=busy||!recoveryScope();
    $("send-recovery").disabled=busy||!recoveryScope()||!recovery||!$("confirm-recovery").checked;
  }
  async function run(name,data,fill=true){
    if(busy)return;
    busy=true;buttons();
    try {
      const after=await post(name,data);
      if(name==="save_schedule"&&!selected){const known=new Set(current.schedules.map(s=>s.schedule_id));selected=after.schedules.find(s=>!known.has(s.schedule_id))?.schedule_id||null;}
      paint(after,fill);if(name==="snapshot")$("snapshot").value="";
    }catch(e){$("status").textContent="Операция недоступна или не подтверждена ("+e.message+"). Обновите статус.";}
    finally{busy=false;buttons();}
  }
  const scheduleRef=()=>({schedule_id:selected,revision:selectedSchedule()?.revision||null});
  $("verified").onchange=buttons;
  $("mapping-import").onclick=()=>{
    const status=$("mapping-import-status");
    if(busy||!current||!inputs.length)return;
    try{
      const rows=JSON.parse($("mapping-json").value);
      if(!Array.isArray(rows)||rows.length!==inputs.length)throw Error();
      const byKey=new Map(),addresses=new Set(),cards=new Set(),keys=new Set(inputs.map(p=>p.restaurant_key));
      for(const row of rows){
        if(!row||typeof row!=="object"||Array.isArray(row)||Object.keys(row).sort().join(",")!=="maps,restaurant_key,vendor"||!keys.has(row.restaurant_key)||byKey.has(row.restaurant_key))throw Error();
        const {vendor,maps}=row;
        if(typeof vendor!=="string"||vendor.length<5||vendor.length>180||vendor!==vendor.trim()||/[@<>\x00-\x1f\x7f]|https?:/i.test(vendor)||typeof maps!=="string"||!(/^[1-9][0-9]{0,19}$/).test(maps)||addresses.has(vendor)||cards.has(maps))throw Error();
        byKey.set(row.restaurant_key,row);addresses.add(vendor);cards.add(maps);
      }
      for(const p of inputs){const row=byKey.get(p.restaurant_key);p.vendor.value=row.vendor;p.maps.value=row.maps;}
      $("verified").checked=false;buttons();status.textContent="Заполнено: "+rows.length+" ресторанов. Проверьте соответствия и сохраните.";
    }catch{status.textContent="Некорректный или неполный реестр. Поля не изменены.";}
  };
  $("overview").onchange=refreshPeriods;
  for(const d of days())d.onchange=refreshPeriods;
  $("new").onclick=()=>{selected=null;fillEditor();};
  $("save-mapping").onclick=()=>run("save_mapping",{mapping_revision:current?.mapping_revision||null,mapping:inputs.map(p=>({restaurant_key:p.restaurant_key,vendor:p.vendor.value,maps:p.maps.value}))});
  $("save-schedule").onclick=()=>run("save_schedule",{...scheduleRef(),daily_time:$("time").value,topic_link:$("topic").value,territory_id:$("territory").value||null,weekdays:days().filter(d=>d.checked).map(d=>Number(d.value)),include_overview:$("overview").checked,overview_periods:collectPeriods()});
  $("test").onclick=()=>run("test",scheduleRef());
  $("enable").onclick=()=>run("enable",scheduleRef());
  $("disable").onclick=()=>run("disable",scheduleRef());
  $("refresh").onclick=()=>run("read",{});
  async function preview(kind){
    if(busy)return;
    resetImage();busy=true;buttons();
    try{
      const response=await fetch(url+"preview",{method:"POST",credentials:"same-origin",cache:"no-store",headers:{"Content-Type":"application/json","X-Wokker-Portal":"admin"},body:JSON.stringify({schedule_id:selected,kind})});
      if(!response.ok||!response.headers.get("Content-Type")?.startsWith("image/png"))throw Error("HTTP "+response.status);
      if(imageURL)URL.revokeObjectURL(imageURL);
      imageURL=URL.createObjectURL(await response.blob());$("image").src=imageURL;$("image").hidden=false;
    }catch(e){$("status").textContent="Карточка недоступна ("+e.message+")."; }
    finally{busy=false;buttons();}
  }
  $("show-image").onclick=()=>preview("ratings");
  $("show-overview").onclick=()=>preview("overview");
  $("ingest").onclick=()=>{try{run("snapshot",{mapping_revision:current.mapping_revision,snapshot:JSON.parse($("snapshot").value)},false)}catch{$("status").textContent="Неверный формат JSON.";}};
  function resetCorrection(){correction=null;$("confirm-correction").checked=false;$("correction-status").textContent="Не проверено.";}
  $("confirm-correction").onchange=buttons;
  $("prepare-correction").onclick=async()=>{
    if(busy||!selectedSchedule())return;
    resetCorrection();busy=true;buttons();
    try{
      const target={...scheduleRef(),report_date:selectedSchedule().last_dispatch.ratings.date};
      const data=await post("correction_preview",target);
      $("correction-status").textContent="К отчёту "+data.report_date+" · данные на "+data.observed_date+". Ресторанов: "+data.restaurants+" · Доставка: "+data.vendor+" · Карты: "+data.maps+" · Подтверждённые пятёрки для роста: "+data.five_star_counts+". "+(data.available?"Можно отправить уточнение.":"Эта версия уже обработана.");
      if(data.available===true)correction={...target,version:data.version};
    }catch(e){$("correction-status").textContent="Уточнение недоступно ("+e.message+"). Проверьте дату отправленной карточки, расписание и свежие снимки.";}
    finally{busy=false;buttons();}
  };
  $("send-correction").onclick=async()=>{
    if(busy||!correction||!$("confirm-correction").checked)return;
    const payload={...correction,confirmed:true};resetCorrection();busy=true;buttons();
    try{
      const data=await post("correct_ratings",payload);
      $("correction-status").textContent=({sent:"Уточнённая сводка доставлена.",unconfirmed:"Отправка не подтверждена; не повторяйте.",skipped:"Отправка остановлена."}[data.state]||"Статус неизвестен; не повторяйте.");
    }catch(e){$("correction-status").textContent="Отправка недоступна ("+e.message+"). Не повторяйте вслепую.";}
    finally{busy=false;buttons();}
  };

  function recoveryScope(){
    const scope=current?.recovery_available,b=selectedSchedule();
    return scope&&b?.schedule_id===scope.schedule_id&&b?.revision===scope.revision&&b.include_maps===false?scope:null;
  }
  function resetRecovery(){
    recovery=null;$("confirm-recovery").checked=false;
    $("recovery-status").textContent="Не проверено.";
    $("recovery-image").hidden=true;$("recovery-image").removeAttribute("src");
  }
  function renderRecovery(){
    const scope=recoveryScope(),select=$("recovery-kind");
    $("recovery-panel").hidden=!scope;
    select.replaceChildren();
    if(scope)for(const kind of scope.kinds){
      const option=document.createElement("option");option.value=kind;
      option.textContent=kind==="overview"?"Жалобы и пятёрки":"Рейтинг ресторанов";select.append(option);
    }
  }
  $("recovery-kind").onchange=()=>{resetRecovery();buttons();};
  $("confirm-recovery").onchange=buttons;
  $("prepare-recovery").onclick=async()=>{
    const scope=recoveryScope();if(busy||!scope)return;
    const target={...scheduleRef(),report_date:scope.report_date,kind:$("recovery-kind").value};
    resetRecovery();busy=true;buttons();
    try{
      const data=await post("recovery_preview",target);
      if(data.available!==true){
        $("recovery-status").textContent=data.state==="sent"?"Восстановленная карточка доставлена.":"Исход новой попытки не подтверждён. Не повторяйте.";
        return;
      }
      if(data.kind!==target.kind||data.report_date!==target.report_date||typeof data.version!=="string"
          ||typeof data.image!=="string"||data.image.length>6700000||!/^[A-Za-z0-9+/]+={0,2}$/.test(data.image))throw Error("Некорректная карточка");
      const img=$("recovery-image");img.src="data:image/png;base64,"+data.image;
      await img.decode();if(!img.naturalWidth)throw Error("Изображение недоступно");
      img.hidden=false;
      const time=v=>new Date(v).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"});
      $("recovery-status").textContent="Исходный срок: "+time(data.scheduled_at)+"; данные: "+time(data.observed_at)+". Проверьте карточку.";
      recovery={...target,version:data.version};
    }catch(e){resetRecovery();$("recovery-status").textContent="Восстановление недоступно ("+e.message+"). Проверьте свежий снимок и разрешённый срок.";}
    finally{busy=false;buttons();}
  };
  $("send-recovery").onclick=async()=>{
    if(busy||!recovery||!$("confirm-recovery").checked||!recoveryScope())return;
    const payload={...recovery,confirmed:true};resetRecovery();busy=true;buttons();
    try{
      const data=await post("recover_report",payload);
      $("recovery-status").textContent=data.state==="sent"?"Восстановленная карточка доставлена.":"Отправка не подтверждена. Не повторяйте.";
    }catch(e){$("recovery-status").textContent="Отправка не подтверждена ("+e.message+"). Не повторяйте вслепую.";}
    finally{busy=false;buttons();}
  };
  run("read",{});
})();
