"use strict";
(() => {
  const $=id=>document.getElementById(id);
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};
  const names={portal:"Портал WOKKER",sales_web:"Sales · Интерфейс",sales_reader:"Sales · Данные",core:"Общее ядро iiko"};
  const states={active:"Работает",inactive:"Остановлен",activating:"Запускается",deactivating:"Останавливается",failed:"Ошибка",reloading:"Обновляется",maintenance:"Обслуживание",unknown:"Неизвестно"};
  const phases={OFF:"Выключен",HOLD:"Ожидает проверки",STAGED:"Подготовлен",REVIEWED:"Проверен",APPLY_IN_PROGRESS:"Выпускается",APPLIED:"Выпущен",ROLLED_BACK:"Откат выполнен",HELD:"Удержан",UNCERTAIN:"Требует проверки"};
  const markers={CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE:"Обновление данных завершено",PRIVATE_COMBINED_METRICS_STAGED:"Данные подготовлены",WAIT_DURABLE_COOLDOWN:"Ожидание лимита запросов",STOP_APPROVED_UPDATE_DRAIN:"Сбор остановлен безопасно",SALES_STATIC_ASSETS_HOTFIX_HTTPS_READY_PRIMARY_WORKER_PRESERVED:"Интерфейс Sales обновлён",SALES_STATIC_ASSETS_HOTFIX_ROLLBACK_OLD_SIDECAR_READY_PRIMARY_WORKER_PRESERVED:"Интерфейс Sales восстановлен",HOLD_SALES_STATIC_ASSETS_PORTAL_HOTFIX:"Обновление Sales удержано"};
  const fmt=t=>t?new Intl.DateTimeFormat("ru-RU",{timeZone:"Europe/Moscow",day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"}).format(new Date(t)):"—";
  const gb=n=>typeof n==="number"?new Intl.NumberFormat("ru-RU",{maximumFractionDigits:1}).format(n/1073741824)+" ГБ":"—";
  const percent=(used,total)=>Math.round(used/total*100);
  function message(node,text){node.replaceChildren(el("p",text));}
  function line(label,value){const row=el("div",null,"line");row.append(el("span",label),el("b",value));return row}
  function resource(label,value,total,subtitle){
    const c=el("article",null,"resource");c.append(el("h3",label),el("strong",value==null?"—":new Intl.NumberFormat("ru-RU",{maximumFractionDigits:1}).format(value)+"%"));
    if(value!=null){const p=el("progress",null,"meter");p.max=100;p.value=Math.min(100,Math.max(0,value));p.setAttribute("aria-label",label);c.append(p)}
    c.append(el("small",subtitle||"Нет свежих данных"));return c;
  }
  function showResources(m){
    const s=m?.server;const r=$("resources");
    const disk=(label,d)=>resource(label,d?percent(d.used,d.total):null,null,d?gb(d.used)+" из "+gb(d.total):null);
    r.replaceChildren(resource("CPU",s?s.cpu_tenths/10:null,null,s?"Текущая загрузка":null),resource("RAM",s?percent(s.ram.used,s.ram.total):null,null,s?gb(s.ram.used)+" из "+gb(s.ram.total):null),disk("Системный диск",s?.disk.system),disk("Хранилище данных",s?.disk.data));
  }
  function pillFor(kind){
    return el("span",states[kind]|| (kind==="partial"?"Частично":"Неизвестно"),"pill "+(kind==="active"?"good":kind==="failed"?"bad":["activating","reloading","maintenance","partial"].includes(kind)?"wait":""));
  }
  function moduleInfo(parent,m){
    parent.append(line("Версия",m?.version?m.version.slice(0,12):"Не подтверждена"),line("Последний запуск",fmt(m?.last_started_at)),line("Версия проверена",fmt(m?.verified_at)));
  }
  function standalone(root,key,status,metrics){
    const u=status?.units?.[key],m=metrics?.modules?.[key],card=el("article",null,"module"),head=el("div",null,"module-head");
    head.append(el("h3",names[key]),pillFor(u?.active||"unknown"));card.append(head);moduleInfo(card,m);root.append(card);
  }
  function salesState(status){
    const a=status?.units?.sales_web?.active,b=status?.units?.sales_reader?.active;
    if(a==="failed"||b==="failed")return "failed";
    if(a==="active"&&b==="active")return "active";
    if(!a||!b)return "unknown";
    if(a==="inactive"&&b==="inactive")return "inactive";
    return "partial";
  }
  function showModules(status,metrics){
    const root=$("modules"),expanded=root.querySelector("details")?.open===true;root.replaceChildren();
    standalone(root,"portal",status,metrics);
    const sale=el("article",null,"module module-sales"),head=el("div",null,"module-head");
    head.append(el("h3","Sales"),pillFor(salesState(status)));sale.append(head);
    sale.append(el("small","Интерфейс и данные — внутренние компоненты"));
    const details=el("details"),summary=el("summary","2 компонента");details.open=expanded;details.append(summary);
    for(const key of ["sales_web","sales_reader"]){
      const part=el("div",null,"component"),top=el("div",null,"module-head");
      top.append(el("h4",key==="sales_web"?"Интерфейс":"Данные"),pillFor(status?.units?.[key]?.active||"unknown"));part.append(top);moduleInfo(part,metrics?.modules?.[key]);details.append(part);
    }
    sale.append(details);root.append(sale);standalone(root,"core",status,metrics);
    const active=(status?.units?.portal?.active==="active"?1:0)+(salesState(status)==="active"?1:0)+(status?.units?.core?.active==="active"?1:0);
    $("active-count").textContent=status?String(active)+" / 3":"—";$("active-count").previousElementSibling.classList.toggle("good",active>0);
  }
  function showEnvironment(metrics){
    const root=$("environment");root.replaceChildren();
    if(!metrics?.environment){message(root,"Метаданные переменных пока не подтверждены. Значения не предоставляются.");return;}
    const groups=[["Портал WOKKER",["portal"]],["Sales",["sales_web","sales_reader"]],["Общее ядро iiko",["core"]]];
    for(const [label,keys] of groups){
      root.append(el("p",label,"env-group"));
      const rows=keys.flatMap(k=>metrics.environment[k]||[]);
      if(!rows.length){root.append(el("p","Подтверждённых названий пока нет."));continue;}
      for(const row of rows){
        const value=row.configured===true?(row.secret?"Настроено · скрыто":"Настроено"):row.configured===false?"Не настроено":"Не подтверждено";
        root.append(line(row.name,value));
      }
    }
  }
  function showRelease(status){
    const r=$("release");if(!status){message(r,"Нет свежего подтверждения выпуска.");return;}
    r.replaceChildren(line("Sales · Интерфейс",phases[status.releases["sales-static-assets-v1"]]||"Неизвестно"),line("Обновление",fmt(status.observed_at)),line("Управление","Только чтение"));
  }
  function showEvents(status,metrics){
    const r=$("events");r.replaceChildren();
    if(metrics?.events&&metrics.events.length){
      for(const x of metrics.events){const row=el("div",null,"event");row.append(el("b",markers[x.marker]||"Системная метка"),el("small",names[x.unit]||"Модуль"),el("time",fmt(x.at),""));r.append(row);}return;
    }
    if(status){
      let any=false;
      for(const [unit,values] of Object.entries(status.recent_marker_counts||{})){
        if(values===null)continue;
        for(const [key,n] of Object.entries(values)){if(!n)continue;any=true;const row=el("div",null,"event");row.append(el("b",markers[key]||"Системная метка"),el("small",names[unit]||"Модуль"),el("time",n+"×"));r.append(row);}
      }
      if(any)return;
    }
    message(r,metrics?.events?.length===0?"Нет новых разрешённых меток.":"Нет свежего подтверждённого журнала.");
  }
  let busy=false;
  async function get(url,format){
    const r=await fetch(url,{credentials:"same-origin",cache:"no-store"});
    if(r.status===401){location.replace("/");throw Error("auth");}
    if(r.status===403)throw Error("forbidden");
    if(!r.ok)throw Error("unavailable");
    const d=await r.json();if(d.format!==format||d.management_write_api!==false||d.provider_calls!==false)throw Error("invalid");return d;
  }
  async function refresh(){
    if(busy)return;busy=true;$("refresh").disabled=true;
    const [a,b]=await Promise.allSettled([get("/api/portal/owner/management/status","WOKKER_MANAGEMENT_STATUS_V1"),get("/api/portal/owner/management/metrics","WOKKER_MANAGEMENT_METRICS_V2")]);
    const status=a.status==="fulfilled"?a.value:null,metrics=b.status==="fulfilled"?b.value:null;
    const notice=$("notice");notice.hidden=!!(status&&metrics);
    notice.textContent=a.reason?.message==="forbidden"?"Доступ предоставляется только владельцу.":!status?"Нет свежего статуса модулей.":!metrics?"Нагрузка, версии и время событий пока не подтверждены.":"";
    $("snapshot").textContent=status||metrics?"Обновлено: "+fmt(status?.observed_at||metrics?.observed_at)+" МСК":"Последняя проверка недоступна";
    showResources(metrics);showModules(status,metrics);showEnvironment(metrics);showRelease(status);showEvents(status,metrics);
    $("refresh").disabled=false;busy=false;
  }
  $("refresh").addEventListener("click",refresh);void refresh();
  setInterval(()=>{if(!document.hidden)void refresh()},30000);
})();
