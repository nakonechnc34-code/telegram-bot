"use strict";
(() => {
  const page=document.getElementById("vendor-reviews-page"), link=document.getElementById("vendor-review-nav");
  const url="/api/admin/vendor-reviews/";
  async function post(name,data) {
    const response=await fetch(url+name,{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json","X-Wokker-Portal":"admin"},body:JSON.stringify(data)});
    if(!response.ok){
      const error=Error("HTTP "+response.status);
      if(response.status===409){try{const body=await response.json();if(body?.receipt_created_by_attempt===false)error.recoveryReason=body.error;if(body?.check_completed===false)error.checkReason=body.error;}catch{}}
      throw error;
    }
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
  let current=null,busy=false,rollover=null,second=null,cutover=null,recoveryRead=null,recoverySend=null,quarantineDecision=null,ordinaryDecision=null,holdDecision=null,disposeDecision=null,rolloverQueue=null,startingBaseline=null,refreshSecond=()=>{};
  const readinessButton=$("observation-readiness"),readinessResult=$("observation-readiness-result");
  const quietReady=data=>data?.rollover_ready===true&&
    !((current?.rollover_queue_available===true||current?.rollover_protect_current===true)&&data?.day_transition===true&&data?.unseen_current_potentially_eligible>0);
  function paint(value,fill=true) {
    current=value;
    if($("auto-intake"))$("auto-intake").hidden=value.auto_intake_available!==true;
    if($("periodic-health"))$("periodic-health").hidden=value.periodic_health_available!==true;
    if($("cutover-recovery"))$("cutover-recovery").hidden=value.cutover_recovery_available!==true;
    if($("cutover-quarantine"))$("cutover-quarantine").hidden=value.cutover_quarantine_available!==true;
    if($("ordinary-quarantine"))$("ordinary-quarantine").hidden=value.ordinary_quarantine_available!==true;
    if($("attempt-hold"))$("attempt-hold").hidden=value.attempt_hold_available!==true;
    if($("prior-day"))$("prior-day").hidden=value.prior_day_available!==true;
    if($("exception-view-link"))$("exception-view-link").hidden=value.exception_view_available!==true;
    if($("cutover-dispose"))$("cutover-dispose").hidden=value.cutover_dispose_available!==true;
    if($("rollover-queue"))$("rollover-queue").hidden=value.rollover_queue_available!==true;
    if($("starting-baseline"))$("starting-baseline").hidden=value.starting_baseline_available!==true;
    if($("second-territory")){
      if(value.territories_v2_available===true)refreshSecond();
      else{$("second-territory").hidden=true;second=null;}
    }
    $("aggregate-panel").hidden=value.aggregate_available!==true;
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
  let priorButtons=()=>{};
  function buttons(){
    priorButtons();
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
    if(readinessButton)readinessButton.disabled=busy;
    const confirm=$("rollover-confirm"),preview=$("rollover-preview");
    if(preview&&confirm){
      preview.disabled=busy;confirm.disabled=busy||!rollover;
      const state=$("rollover-comment-state").value,comment=$("rollover-comment").value;
      const checkedComment=confirm.checked&&rollover?.candidate&&(state==="absent"||(state==="visible"&&comment.trim()&&comment.length<=8000));
      $("rollover-recover").disabled=busy||!checkedComment||rollover?.recover_ready!==true;
      $("current-send").disabled=busy||!checkedComment||rollover?.current_send_ready!==true;
      $("current-stage").disabled=busy||!confirm.checked||rollover?.current_intake_ready!==true;
      $("rollover-commit").textContent=rollover?.exact_replay===true?"Подтвердить точный снимок без повторной отправки":"Принять тихую базу нового дня";
      $("rollover-dispose").disabled=busy||!confirm.checked||rollover?.disposition_ready!==true;
      $("rollover-commit").disabled=busy||!confirm.checked||!quietReady(rollover);
    }
    $("aggregate-ingest").disabled=busy||current?.aggregate_available!==true;
    if($("cutover-dispose")&&!$("cutover-dispose").hidden){
      $("dispose-preview").disabled=busy||!$("dispose-receipt").value.trim();
      $("dispose-commit").disabled=busy||!disposeDecision||!$("dispose-confirm").checked;
    }
    if($("starting-baseline")&&!$("starting-baseline").hidden){
      $("starting-baseline-preview").disabled=busy||!/^\d{1,3}$/.test($("starting-baseline-approved-count").value)||Number($("starting-baseline-approved-count").value)>199||!/^[a-f0-9]{64}$/.test($("starting-baseline-approved-set").value.trim());
      $("starting-baseline-commit").disabled=busy||startingBaseline?.ready!==true||!$("starting-baseline-confirm").checked;
    }
    if($("rollover-queue")&&!$("rollover-queue").hidden){
      $("rollover-queue-preview").disabled=busy;
      $("rollover-queue-commit").disabled=busy||rolloverQueue?.ready!==true||!$("rollover-queue-confirm").checked;
    }
    if($("attempt-hold")&&!$("attempt-hold").hidden){
      $("hold-preview").disabled=busy;
      $("hold-commit").disabled=busy||!holdDecision||!$("hold-confirm").checked;
    }
    if($("ordinary-quarantine")&&!$("ordinary-quarantine").hidden){
      $("ordinary-preview").disabled=busy;
      $("ordinary-commit").disabled=busy||!ordinaryDecision||!$("ordinary-confirm").checked;
    }
    if($("cutover-quarantine")&&!$("cutover-quarantine").hidden){
      $("quarantine-preview").disabled=busy;
      $("quarantine-commit").disabled=busy||!quarantineDecision||!$("quarantine-confirm").checked;
    }
    if($("cutover-recovery")&&!$("cutover-recovery").hidden){
      $("cutover-recovery-preview").disabled=busy;
      $("cutover-recovery-check").disabled=busy||!$("cutover-recovery-receipt").value;
      $("cutover-recovery-authorize").disabled=busy||recoveryRead?.ready!==true||!$("cutover-recovery-read-confirm").checked;
      $("cutover-recovery-send").disabled=busy||current?.cutover_recovery_send_allowed!==true||recoverySend?.ready!==true||!$("cutover-recovery-send-confirm").checked;
    }
    if($("second-territory")&&!$("second-territory").hidden){
      const b=second?.binding,confirmed=$("second-confirm").checked;
      $("second-save").disabled=busy||!confirmed||!!b?.active||["attempted","unconfirmed"].includes(b?.test_state);
      $("second-test").disabled=busy||!confirmed||!b?.valid||b.test_state!=="untested";
      const reviewed=second?.reviewed_cutover_available===true;
      $("second-activate").hidden=reviewed;
      $("second-activate").disabled=reviewed||busy||!confirmed||!b?.valid||b.active||b.test_state!=="sent";
      $("second-cutover-preview").hidden=!reviewed;
      $("second-cutover-commit").hidden=!reviewed;
      $("second-cutover-result").hidden=!reviewed;
      $("second-cutover-preview").disabled=!reviewed||busy||!b?.valid||b.active||b.test_state!=="sent";
      $("second-cutover-commit").disabled=!reviewed||busy||!confirmed||!b?.valid||b.active||b.test_state!=="sent"||cutover?.activation_ready!==true;
      $("second-disable").disabled=busy||!confirmed||!b?.active;
      $("second-refresh").disabled=busy;
      for(const field of ["second-select","second-topic","second-complaint","second-neutral","second-praise"])$(field).disabled=busy||!!b?.active;
    }
  }
  async function run(name,data,fill=true){
    if(busy)return;
    busy=true;buttons();
    try {paint(await post(name,data),fill);if(name==="snapshot")$("snapshot").value=""}
    catch(e){if($("exception-view-link"))$("exception-view-link").hidden=true;$("status").textContent="Операция недоступна или не подтверждена ("+e.message+"). Не повторяйте отправку вслепую. Обновите статус."}
    finally{busy=false;buttons()}
  }
  if($("cutover-dispose")){
    const notice=$("dispose-status");
    const reset=()=>{disposeDecision=null;$("dispose-confirm").checked=false;};
    const load=async(op,body,done)=>{if(busy)return;busy=true;buttons();notice.textContent="Проверяем…";try{done(await post("territories",{operation:op,...body}));}catch{notice.textContent="Закрытие не подтверждено. Проверьте статус; не повторяйте действие вслепую.";}finally{busy=false;buttons();}};
    $("dispose-receipt").oninput=()=>{reset();buttons();};
    $("dispose-preview").onclick=()=>{reset();const receipt=$("dispose-receipt").value.trim();load("recovery_dispose_preview",{receipt},r=>{if(r.ready!==true)throw Error();disposeDecision={...r,receipt};notice.textContent="Дата "+r.day+". Ожидающие: "+r.pending+" · первая территория: "+r.primary+" · вторая: "+r.secondary+". Ни одной попытки. История сохраняется.";});};
    $("dispose-commit").onclick=()=>{if(!disposeDecision||!$("dispose-confirm").checked)return;const {receipt,decision_digest}=disposeDecision;reset();load("recovery_dispose_commit",{receipt,decision_digest,confirm:true},r=>{if(r.state!=="closed_without_send")throw Error();notice.textContent="Закрыто без отправки: "+r.closed+". История сохранена.";});};
    $("dispose-confirm").onchange=buttons;
  }
  if($("starting-baseline")){
    const notice=$("starting-baseline-status"),finger=$("starting-baseline-set");
    const reset=()=>{startingBaseline=null;$("starting-baseline-confirm").checked=false;finger.textContent="";};
    const load=async(op,body,done)=>{if(busy)return;busy=true;buttons();notice.textContent="Проверяем…";try{done(await post("territories",{operation:op,...body}));}catch{notice.textContent="Не подтверждено. Убедитесь, что есть следующий свежий неизменный снимок; если список изменился, согласуйте новую точную базу. Не повторяйте действие вслепую.";}finally{busy=false;buttons();}};
    $("starting-baseline-preview").onclick=()=>{reset();const expected_count=Number($("starting-baseline-approved-count").value),set_sha256=$("starting-baseline-approved-set").value.trim();load("preview_start_baseline",{expected_count,set_sha256},r=>{
      if(typeof r.ready!=="boolean"||!Number.isInteger(r.visible)||!/^[a-f0-9]{64}$/.test(r.set_sha256))throw Error();
      if(r.approved_count!==expected_count||r.approved_set_sha256!==set_sha256||!Number.isInteger(r.pending_new)||r.pending_new<0||r.pending_new>10||!Number.isInteger(r.closed_without_send)||r.closed_without_send<0||r.closed_without_send>2)throw Error();
      startingBaseline=r;finger.textContent=r.set_sha256;
      notice.textContent="Видимых оценок: "+r.visible+" · прежних новых закрыто без отправки: "+r.closed_without_send+" · новых отдельно в очередь: "+r.pending_new+" · ранее не встречались: "+r.unseen+" · ранее учтены: "+r.already_seen+" · изменена только группа даты: "+r.group_only_changed+" · другая оценка/точка: "+r.rating_or_restaurant_changed+" · сохранены отправленные: "+r.sent_preserved+" · закрытые: "+r.suppressed_preserved+" · без повтора: "+r.quarantined_preserved+". "+(r.ready?"Дождитесь следующего полного неизменного снимка и подтвердите точное количество.":r.anchor_matches===false?"Зафиксировать нельзя: список отличается от согласованной базы. Новые наблюдения не закрыты.":"Зафиксировать нельзя: есть неоднозначное изменение оценки или точки.");
    });};
    $("starting-baseline-commit").onclick=()=>{if(!startingBaseline?.ready||!$("starting-baseline-confirm").checked)return;
      const {decision_digest,first_observed_at,first_snapshot_sha256,approved_set_sha256,approved_count,visible,pending_new,closed_without_send}=startingBaseline;reset();
      load("commit_start_baseline",{decision_digest,first_observed_at,first_snapshot_sha256,set_sha256:approved_set_sha256,expected_count:approved_count,confirm:true},r=>{
        if(r.state!=="starting_baseline_without_send"||r.visible!==visible||(r.pending_new??0)!==pending_new||(r.closed_without_send??0)!==closed_without_send)throw Error();
        notice.textContent=(pending_new||closed_without_send?"Тихая база: "+approved_count+" · новых в очереди без отправки: "+pending_new+" · закрыто без отправки: "+closed_without_send+". ":"Зафиксировано без отправки: "+r.visible+". ")+"История сохранена. Начало наблюдения: "+new Date(r.cutoff_at).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК.";
      });
    };
    for(const id of ["starting-baseline-approved-count","starting-baseline-approved-set"])$(id).oninput=()=>{reset();buttons();};
    $("starting-baseline-confirm").onchange=buttons;
  }
  if($("rollover-queue")){
    const notice=$("rollover-queue-status");
    const reset=()=>{rolloverQueue=null;$("rollover-queue-confirm").checked=false;};
    const load=async(op,body,done)=>{if(busy)return;busy=true;buttons();notice.textContent="Проверяем…";try{done(await post("territories",{operation:op,...body}));}catch{notice.textContent="Не подтверждено. Обновите сверку; не повторяйте действие вслепую.";}finally{busy=false;buttons();}};
    $("rollover-queue-preview").onclick=()=>{reset();load("preview_rollover_queue",{},r=>{if(typeof r.ready!=="boolean")throw Error();rolloverQueue=r;const p=r.ordinary_proof;if(p&&p.missing>0){notice.textContent="Дата "+r.day+". Новых наблюдений: "+p.eligible+" · доказано с текстом: "+p.visible+" · без текста: "+p.absent+" · явно не проверено: "+p.unverified+" · нет точного доказательства: "+p.missing+". Сохранение и отправка запрещены.";return;}notice.textContent=r.ready?"Дата "+r.day+". Новые наблюдения: "+r.pending+" · первая территория: "+r.primary+" · вторая: "+r.secondary+". Отсутствующих прежних: "+(r.missing_prior??0)+" (отправлено "+(r.missing_prior_counts?.sent??0)+", закрыто "+(r.missing_prior_counts?.terminal??0)+", отложено "+(r.missing_prior_counts?.deferred??0)+", без повтора "+(r.missing_prior_counts?.held??0)+"). История сохранится."+(p?" Точные доказательства: с текстом "+p.visible+", без текста "+p.absent+", явно не проверено "+p.unverified+".":"")+" Отправка не разрешена.":"Новых подходящих наблюдений нет. Можно выполнить штатную сверку тихой базы.";});};
    $("rollover-queue-commit").onclick=()=>{if(!rolloverQueue?.ready||!$("rollover-queue-confirm").checked)return;const {decision_digest}=rolloverQueue;reset();load("commit_rollover_queue",{decision_digest,confirm:true},r=>{if(r.state!=="new_day_staged_without_send")throw Error();notice.textContent="Сохранено ожидающими: "+r.pending+". Отправка не выполнялась. Необходим отдельный точный proof комментариев.";});};
    $("rollover-queue-confirm").onchange=buttons;
  }
  if($("attempt-hold")){
    const notice=$("hold-status");
    const reset=()=>{holdDecision=null;$("hold-confirm").checked=false;};
    const load=async(op,body,done)=>{if(busy)return;busy=true;buttons();notice.textContent="Проверяем…";try{done(await post("territories",{operation:op,...body}));}catch{notice.textContent="Не подтверждено. Выключите новые отправщики и повторите свежую сверку.";}finally{busy=false;buttons();}};
    $("hold-preview").onclick=()=>{reset();load("attempt_hold_preview",{},r=>{if(r.ready!==true||r.uncertain!==1||r.original_state!=="attempted")throw Error();holdDecision=r;notice.textContent=r.restaurant+" · "+r.rating+"/5 · попытка "+new Date(r.claimed_at).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК. Доставка неизвестна; исходная попытка могла завершиться. Новая система не будет повторять её."});};
    $("hold-commit").onclick=()=>{if(!holdDecision||!$("hold-confirm").checked)return;const {decision_digest,checked_at}=holdDecision;reset();load("attempt_hold_commit",{decision_digest,checked_at,confirm:true},r=>{if(r.state!=="attempt_isolated_unknown")throw Error();notice.textContent="Попытка выделена из очереди. Доставка не подтверждена; можно проверить остальные."});};
    $("hold-confirm").onchange=buttons;
  }
  if($("ordinary-quarantine")){
    const notice=$("ordinary-status");
    const reset=()=>{ordinaryDecision=null;$("ordinary-confirm").checked=false;};
    const load=async(op,body,done)=>{if(busy)return;busy=true;buttons();notice.textContent="Проверяем…";try{done(await post("territories",{operation:op,...body}));}catch{notice.textContent="Не подтверждено. Выключите отправщики и повторите свежую сверку, не отправку.";}finally{busy=false;buttons();}};
    $("ordinary-preview").onclick=()=>{reset();load("ordinary_quarantine_preview",{},r=>{if(r.ready!==true||r.uncertain!==1)throw Error();ordinaryDecision=r;notice.textContent=r.restaurant+" · "+r.rating+"/5 · попытка "+new Date(r.claimed_at).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК. Доставка неизвестна; подтверждение запретит повтор.";});};
    $("ordinary-commit").onclick=()=>{if(!ordinaryDecision||!$("ordinary-confirm").checked)return;const {decision_digest,checked_at}=ordinaryDecision;reset();load("ordinary_quarantine_commit",{decision_digest,checked_at,confirm:true},r=>{if(r.state!=="ordinary_quarantined_no_retry")throw Error();notice.textContent="Запрет повтора зафиксирован. Доставка не подтверждена.";});};
    $("ordinary-confirm").onchange=buttons;
  }
  if($("cutover-quarantine")){
    const notice=$("quarantine-status");
    const load=async(op,body,done)=>{if(busy)return;busy=true;buttons();notice.textContent="Проверяем…";try{done(await post("territories",{operation:op,...body}));}catch{notice.textContent="Не подтверждено. Убедитесь, что отправка выключена и прежнее разрешение истекло.";}finally{busy=false;buttons();}};
    const reset=()=>{quarantineDecision=null;$("quarantine-confirm").checked=false;};
    $("quarantine-preview").onclick=()=>{reset();load("recovery_quarantine_preview",{},r=>{if(r.ready!==true)throw Error();quarantineDecision=r;notice.textContent="Неопределённых попыток: "+r.uncertain+". Повтор запрещается только после подтверждения.";});};
    $("quarantine-commit").onclick=()=>{if(!quarantineDecision||!$("quarantine-confirm").checked)return;const d=quarantineDecision.decision_digest;reset();load("recovery_quarantine_commit",{decision_digest:d,confirm:true},r=>{if(r.state!=="quarantined_no_retry")throw Error();notice.textContent="Запрет повтора зафиксирован: "+r.uncertain+". Доставка не подтверждена.";});};
    $("quarantine-confirm").onchange=buttons;
  }

  if($("prior-day")){
    let decision=null,approval=null,priorBusy=false,active=false;
    const notice=$("prior-status");
    const id=()=>$("prior-approval-id").value.trim();
    const valid=()=>/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id());
    priorButtons=()=>{
      const disabled=busy||priorBusy||current?.prior_day_available!==true;
      $("prior-preview").disabled=disabled;
      $("prior-confirm").disabled=disabled||!decision;
      $("prior-approve").disabled=disabled||!decision||!$("prior-confirm").checked;
      for(const x of ["prior-refresh","prior-policy","prior-issue"])$(x).disabled=disabled||!valid();
      $("prior-send-confirm").disabled=disabled||!valid()||!active;
      $("prior-send-ready").disabled=disabled||!valid()||!active||!$("prior-send-confirm").checked;
    };
    const reset=()=>{decision=null;$("prior-confirm").checked=false;$("prior-count").textContent="0";priorButtons();};
    const request=(operation,extra={})=>post("territories",{operation,...extra});
    async function perform(fn){
      if(priorBusy||busy||current?.prior_day_available!==true)return;
      priorBusy=true;priorButtons();
      try{await fn();}catch{notice.textContent="Действие не подтверждено. Повтор доставки неизвестных попыток запрещён. Обновите статус.";
      }finally{priorBusy=false;priorButtons();}
    }
    const showStatus=async()=>{
      const result=await request("prior_status",{approval_id:id()});
      if(!Number.isInteger(result.requested)||!Number.isInteger(result.sent)||!Number.isInteger(result.pending)||!Number.isInteger(result.attempted)||!Number.isInteger(result.unconfirmed))throw Error();
      active=result.active===true;
      notice.textContent="Сверено: "+result.requested+" · доставлено: "+result.sent+" · ожидают: "+result.pending+" · начато/неизвестно: "+(result.attempted+result.unconfirmed)+". Повтор запрещён. Срок разрешения: "+new Date(result.until).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК.";
      return result;
    };
    $("prior-preview").onclick=()=>perform(async()=>{
      reset();const result=await request("prior_preview");
      if(!Number.isInteger(result.count)||result.count<1||result.count>35||!/^[a-f0-9]{64}$/.test(result.decision_digest)||typeof result.checked_at!=="string")throw Error();
      decision=result;$("prior-count").textContent=String(result.count);notice.textContent="Точно совпали: "+result.count+". Отправка не начата. Подтвердите список в течение двух минут.";
    });
    $("prior-confirm").onchange=priorButtons;
    $("prior-approve").onclick=()=>perform(async()=>{
      if(!decision||!$("prior-confirm").checked)return;
      const d=decision;reset();const result=await request("prior_approve",{count:d.count,decision_digest:d.decision_digest,checked_at:d.checked_at,confirm:true});
      if(result.count!==d.count||typeof result.approval_id!=="string")throw Error();
      approval=result;$("prior-approval-id").value=result.approval_id;active=true;
      $("prior-send-confirm").checked=false;
      notice.textContent="Список из "+result.count+" подтверждён. Сообщения ещё не отправлены. Передайте подписанное задание источнику.";
    });
    $("prior-approval-id").oninput=()=>{approval=null;active=false;$("prior-send-confirm").checked=false;$("prior-policy-details").hidden=true;$("prior-policy-value").value="";priorButtons();};
    $("prior-refresh").onclick=()=>perform(showStatus);
    $("prior-policy").onclick=()=>perform(async()=>{
      const result=await request("prior_policy",{approval_id:id()});
      if(!result.source_policy||typeof result.sha256!=="string")throw Error();
      $("prior-policy-value").value=JSON.stringify(result.source_policy,null,2);$("prior-policy-details").hidden=false;
      notice.textContent="Служебное разрешение сформировано. Подписанный список заказов в интерфейс не выведен.";
    });
    $("prior-issue").onclick=()=>perform(async()=>{
      const result=await request("prior_issue",{approval_id:id(),confirm:true});
      if(result.handoff!=="installed")throw Error();
      notice.textContent="Подписанное задание передано защищённому источнику. Ожидается свежая сверка; доставка ещё не подтверждена.";
      active=true;
    });
    $("prior-send-confirm").onchange=priorButtons;
    $("prior-send-ready").onclick=()=>perform(async()=>{
      if(!active||!$("prior-send-confirm").checked)return;
      $("prior-send-confirm").checked=false;
      for(const start of [0,8,16,24,32])await request("prior_send_ready",{approval_id:id(),start,confirm:true});
      await showStatus();
    });
  }
  if($("cutover-recovery")){
    const notice=$("cutover-recovery-status");
    const resetRead=()=>{recoveryRead=null;$("cutover-recovery-read-confirm").checked=false;};
    const resetSend=()=>{recoverySend=null;$("cutover-recovery-send-confirm").checked=false;};
    const readReasons={recovery_authorization_unconfigured:"Режим разрешения чтения не готов",
      recovery_source_not_ready:"Нет свежего подтверждённого снимка источника",
      recovery_decision_not_ready:"Текущая сверка больше не подтверждает точный список",
      recovery_decision_changed:"Снимок или условия сверки изменились",
      recovery_window_too_short:"Недостаточно времени до окончания разрешения"};
    const checkReasons={recovery_check_context_not_ready:"Контекст территории или действующее разрешение не подтверждены",
      recovery_check_snapshot_unavailable:"Свежий снимок источника сейчас недоступен",
      recovery_check_proof_unavailable:"Защищённое доказательство комментариев недоступно для текущего снимка",
      recovery_check_receipt_mismatch:"Квитанция не совпадает с текущей сверкой или её срок истёк",
      recovery_check_proof_mismatch:"Доказательство не совпадает с точной квитанцией и снимком",
      recovery_check_pending_mismatch:"Список ожидающих больше не совпадает с квитанцией",
      recovery_check_already_started_or_empty:"Отправка уже начата или ожидающих нет"};
    const load=async(op,body,done)=>{if(busy)return;busy=true;buttons();notice.textContent="Проверяем…";try{done(await post("territories",{operation:op,...body}));}catch(e){
      if(op==="recovery_authorize"){
        const reason=typeof e.recoveryReason==="string"&&Object.hasOwn(readReasons,e.recoveryReason)?readReasons[e.recoveryReason]:null;
        notice.textContent=reason?reason+". Эта попытка не создала квитанцию. Обновите статус и выполните свежую сверку.":"Создание квитанции не подтверждено. Проверьте её наличие и обновите статус; не повторяйте подтверждение вслепую.";
      }else if(op==="recovery_check"){
        const reason=typeof e.checkReason==="string"&&Object.hasOwn(checkReasons,e.checkReason)?checkReasons[e.checkReason]:null;
        notice.textContent=reason?reason+". Сверка не завершена; эта проверка не отправляла сообщения. Обновите статус.":"Сверка комментариев не подтверждена. Эта проверка не отправляла сообщения; обновите статус.";
      }else notice.textContent="Действие не подтверждено. Не повторяйте отправку вслепую; обновите статус.";
    }finally{busy=false;buttons();}};
    const summary=r=>(r.origin==="auto_current"?"Текущий пропуск между подготовкой и передачей. ":"")+"Ожидающие: "+r.pending+" · первая территория: "+r.primary+" · вторая: "+r.secondary;
    $("cutover-recovery-preview").onclick=()=>{resetRead();resetSend();load("recovery_preview",{},r=>{if(r.ready!==true)throw Error();recoveryRead=r;notice.textContent=summary(r)+". Сообщения не отправлены.";});};
    $("cutover-recovery-authorize").onclick=()=>{if(!recoveryRead||!$("cutover-recovery-read-confirm").checked)return;const d=recoveryRead.decision_digest;resetRead();load("recovery_authorize",{decision_digest:d,confirm:true},r=>{if(!r.receipt)throw Error();$("cutover-recovery-receipt").value=r.receipt;if(r.manifest_transfer){if(typeof r.until!=="string")throw Error();$("cutover-recovery-manifest").value="";$("cutover-recovery-manifest-details").hidden=true;notice.textContent="Чтение разрешено до "+r.until+(r.manifest_transfer==="installed"?". Защищённый перенос выполнен. Дождитесь очередного чтения; отправка не разрешена.":". Квитанция создана; передача не подтверждена. Не повторять до истечения; проверка квитанции безопасна.");}else{if(!r.manifest||typeof r.manifest_json!=="string")throw Error();$("cutover-recovery-manifest").value=r.manifest_json;$("cutover-recovery-manifest-details").hidden=false;notice.textContent="Чтение разрешено до "+r.manifest.until+". Передать манифест через закрытый канал.";}});};
    $("cutover-recovery-receipt").oninput=()=>{resetSend();buttons();};
    $("cutover-recovery-check").onclick=()=>{resetSend();const receipt=$("cutover-recovery-receipt").value.trim();load("recovery_check",{receipt},r=>{if(r.ready!==true)throw Error();recoverySend={...r,receipt};notice.textContent=summary(r)+" · с комментарием: "+r.visible+" · без: "+r.absent+". Данные сверены, сообщений нет.";});};
    $("cutover-recovery-send").onclick=async()=>{if(busy||!recoverySend||!$("cutover-recovery-send-confirm").checked)return;const {receipt,decision_digest,pending}=recoverySend;resetSend();
      if(current?.cutover_quarantine_available!==true){load("recovery_send",{receipt,decision_digest,confirm:true},r=>{notice.textContent=r.state==="sent"?"Подтверждена отправка: "+r.sent+".":("Есть неопределённая попытка. До неё отправлено: "+(r.sent_before_failure??0)+". Не повторять.");});return;}
      if(!Number.isInteger(pending)||pending<1||pending>199)return;
      busy=true;buttons();let sent=0;
      try{for(let i=0;i<pending;i++){notice.textContent="Подтверждено: "+sent+" из "+pending+". Проверяем следующую запись…";
        const r=await post("territories",{operation:i===0?"recovery_send":"recovery_continue",receipt,decision_digest,confirm:true});
        if(r.state!=="continue"||r.sent!==1)throw Error();sent++;
      }notice.textContent="Подтверждена отправка: "+sent+".";
      }catch{notice.textContent="Подтверждено в этой операции: "+sent+". Следующая попытка не подтверждена; остановлено. Не повторять вслепую.";}finally{busy=false;buttons();}
    };
    $("cutover-recovery-read-confirm").onchange=buttons;$("cutover-recovery-send-confirm").onchange=buttons;
  }
  if($("auto-intake-refresh"))$("auto-intake-refresh").onclick=async()=>{
    const result=$("auto-intake-result");result.textContent="Проверяем…";
    try{
      const a=(await post("read",{auto_intake_status:true})).auto_intake_status;
      if(!a||typeof a.enabled!=="boolean")throw Error("unexpected");
      const labels={off:"Приём выключен",waiting_for_fresh_snapshot:"Ожидаем свежий снимок",comment_attestation_pending:"Нужно подтвердить комментарий",comment_deferred:"Сбор продолжается; отдельные комментарии требуют подтверждения",delivery_uncertain:"Есть неподтверждённая попытка",rollover_check_required:"Требуется проверка смены даты",context_not_ready:"Контекст не подтверждён",review_identity_and_comment_contract_unverified:"Идентичность отзыва и комментарий не подтверждены",source_permission_required:"Нет разрешения источника",periodic_transport_not_ready:"Защищённый канал не готов",owner_binding_not_ready:"Привязка не подтверждена",review_mode_not_ready:"Контролируемый режим не готов",territory_coverage_incomplete:"Территории не покрывают точный реестр",auto_receipt_schema_missing:"Таблица подтверждений не установлена",initial_silent_baseline_required:"Требуется исходная тихая база",configuration_changed:"Настройки изменились",prepared_waiting_comment:"Наблюдения подготовлены, ожидают комментария",observation_changed:"Наблюдаемые данные изменились",rollover_requires_owner_review:"Смена даты требует проверки",source_not_healthy:"Источник не подтверждён",source_checking:"Источник проверяется",order_alert_permission_required:"Нет разрешения на передачу комментариев",order_alert_exact_receipt_required:"Нет точного автоматического снимка",order_alert_schema_missing:"Таблица доказательств не установлена",order_alert_proof_unverified:"Комментарий заказа не подтверждён",order_alert_route_unverified:"Маршрут заказа не подтверждён",worker_status_stale:"Нет свежего сигнала обработчика",snapshot_acknowledged:"Снимок подтверждён",ack_unconfirmed:"Подтверждение передачи не получено",exact_receipt_mismatch:"Точный снимок не совпадает",manual_snapshot_wait:"Ожидается новый автоматический снимок",empty:"Нет нового снимка",unavailable_or_unconfirmed:"Канал не подтверждён"};
      const date=x=>x?new Date(x).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК":"нет";
      result.textContent=(labels[a.state]||"Требуется проверка")+". Ожидающие: "+(a.pending??"—")+", неопределённые: "+(a.uncertain??"—")+(Number.isInteger(a.quarantined)?", без повтора: "+a.quarantined:"")+(Number.isInteger(a.held_unknown)?", отдельно неизвестны: "+a.held_unknown:"")+(Number.isInteger(a.deferred)?", отложены до доказательства: "+a.deferred+" (прошлый день: "+a.deferred_expired+")":"")+". Последняя проверка: "+date(a.last_attempt)+(a.last_result?" · "+(labels[a.last_result]||"Требуется проверка"):"")+". Последняя подготовка: "+date(a.last_prepared)+". Подтверждённая передача: "+date(a.last_acknowledged)+(a.automatic_order_alerts===true?". Включён отдельный режим уведомлений по наблюдаемому заказу; не идентификатор отзыва.":". Автоматическая отправка отзывов выключена.");
    }catch{result.textContent="Приём не подтверждён. Данные не изменялись."}
  };
  if($("periodic-health-refresh"))$("periodic-health-refresh").onclick=async()=>{
    const result=$("periodic-health-result");result.textContent="Проверяем…";
    try{
      const h=(await post("read",{periodic_health:true})).periodic_health;
      if(h?.available===false){result.textContent="Канал сбора не включён.";return;}
      if(!h||!["healthy","checking","stopped"].includes(h.state))throw Error("unexpected");
      const labels={healthy:"Чтение подтверждено",checking:"Проверяется",stopped:"Сбор остановлен"};
      const reasons={healthy:"полный снимок",checking:"в процессе",permission_required:"нет разрешения",permission_expired:"срок разрешения истёк",permission_changed:"разрешение изменилось",auth_or_origin_changed:"потеря авторизации",activity_blocked:"ограничение доступа",source_unavailable:"источник или канал недоступны",source_incomplete:"неполный снимок",comment_unverified:"комментарий не подтверждён",observation_changed:"данные изменились",cycle_timeout:"истёк лимит проверки",operator_stopped:"остановлен оператором",heartbeat_stale:"нет свежего сигнала",heartbeat_invalid:"сигнал не подтверждён",stage_unavailable:"снимок недоступен"};
      const date=x=>x?new Date(x).toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК":"не подтверждено";
      result.textContent=labels[h.state]+" · "+(reasons[h.reason]||"требуется проверка")+". Последняя попытка: "+date(h.checked_at)+". Последнее подтверждённое чтение: "+date(h.last_success)+(Number.isInteger(h.comment_states?.unverified)?". Неподтверждённые комментарии: "+h.comment_states.unverified+". Это не отсутствие текста":"")+". Статус чтения не подтверждает доставку уведомлений.";
    }catch{result.textContent="Сбор не подтверждён. Проверьте защищённый канал."}
  };
  if($("second-territory")){
    function paintSecond(value){
      second=value;cutover=null;
      $("second-cutover-result").textContent="Сначала сверка свежего снимка. Никаких сообщений.";
      $("second-territory").hidden=value?.available!==true;
      if(!value?.available)return;
      const b=value.binding;
      $("second-select").replaceChildren(...value.territories.map(t=>{const o=document.createElement("option");o.value=t.id;o.textContent=t.name;return o;}));
      if(b){
        $("second-select").value=b.territory_id;$("second-topic").value=b.topic_link;
        for(const c of ["complaint","neutral","praise"])$("second-"+c).checked=b[c+"_enabled"]===true;
        $("second-status").textContent=(b.name||"Территория требует проверки")+" · "+(b.active?"включена":"остановлена")+" · тест "+b.test_state+" · "+b.points.map(p=>p.name).join(", ");
      }else{$("second-status").textContent="Не настроено.";}
      $("second-confirm").checked=false;buttons();
    }
    refreshSecond=()=>post("territories",{operation:"read"}).then(paintSecond).catch(()=>{});
    const secondAction=async(operation)=>{
      if(busy||!$("second-confirm").checked)return;
      const body={operation,revision:second?.binding?.revision||null,confirm:true};
      if(operation==="save")Object.assign(body,{territory_id:$("second-select").value,topic_link:$("second-topic").value,
        complaint_enabled:$("second-complaint").checked,neutral_enabled:$("second-neutral").checked,praise_enabled:$("second-praise").checked});
      busy=true;buttons();
      try{paintSecond(await post("territories",body));}
      catch(e){$("second-status").textContent="Действие не подтверждено. "+e.message+". Обновите статус; не повторяйте тест вслепую.";}
      finally{busy=false;$("second-confirm").checked=false;buttons();}
    };
    $("second-cutover-preview").onclick=async()=>{
      if(busy||second?.reviewed_cutover_available!==true)return;
      cutover=null;$("second-confirm").checked=false;busy=true;buttons();
      const p=$("second-cutover-result");p.textContent="Сверяем…";
      try{
        const r=await post("territories",{operation:"preview_activation"});
        if(r?.activation_ready!==true||typeof r.decision_digest!=="string")throw Error("unexpected");
        cutover=r;p.textContent="Видимых оценок: "+r.visible+" · уже учтено: "+r.already_seen+
          ". Новые наблюдения сегодня: "+r.unseen_current+". Ожидающие после включения: первая территория — "+r.primary+
          ", вторая — "+r.secondary+". Вне выбранных категорий: "+r.current_outside_filter+
          ", предыдущий день (без отправки): "+r.previous_day_baseline+
          ". Ранее отправленные сохранены: "+r.sent_preserved+". Новые сообщения не отправляются.";
      }catch{p.textContent="Сверка недоступна: необходим свежий полный снимок без изменений и подтверждённые непересекающиеся территории. Ничего не изменилось."}
      finally{busy=false;buttons();}
    };
    $("second-cutover-commit").onclick=async()=>{
      if(busy||!$("second-confirm").checked||cutover?.activation_ready!==true)return;
      const digest=cutover.decision_digest;cutover=null;busy=true;buttons();
      const p=$("second-cutover-result");
      try{
        const r=await post("territories",{operation:"activate_current",decision_digest:digest,confirm:true});
        if(r?.state!=="territory_activated_current_staged")throw Error("unexpected");
        await refreshSecond();
        p.textContent="Вторая территория включена. Ожидающие: первая — "+r.primary+", вторая — "+r.secondary+". Сообщения не отправлены. Проверьте комментарии в защищённой сверке.";
      }catch{p.textContent="Включение не подтверждено. Обновите статус и выполните свежую сверку; не повторяйте действие вслепую."}
      finally{busy=false;$("second-confirm").checked=false;buttons();}
    };
    $("second-confirm").onchange=buttons;
    for(const op of ["save","test","activate","disable"])$("second-"+op).onclick=()=>secondAction(op);
    $("second-refresh").onclick=refreshSecond;
  }
  const revision=()=>({revision:current?.binding?.revision||null});
  $("save").onclick=()=>run("save",{...revision(),topic_link:$("topic").value,complaint_enabled:$("complaint").checked,neutral_enabled:$("neutral").checked,praise_enabled:$("praise").checked,interval_minutes:Number($("interval").value)});
  $("test").onclick=()=>run("test",revision());
  $("enable").onclick=()=>run("enable",revision());
  $("disable").onclick=()=>run("disable",revision());
  $("refresh").onclick=()=>run("read",{});
  if(readinessButton&&readinessResult)readinessButton.onclick=async()=>{
    if(busy)return;
    const target=readinessResult;
    busy=true;buttons();target.textContent="Проверяем…";
    try{
      const data=await post("read",{observation_readiness:true});
      const v=data?.observation_readiness;
      if(!v||typeof v.schema_ready!=="boolean")throw Error("unexpected");
      const yn=x=>x===true?"да":x===false?"нет":"не определено";
      const n=x=>Number.isSafeInteger(x)&&x>=0?String(x):"—";
      target.textContent=[
        "Таблицы готовы: "+yn(v.schema_ready)+". База уже есть: "+yn(v.feed_present)+".",
        "Владелец, тема и реестр: "+yn(v.context_ready)+". Совпадение базы: "+yn(v.pins_match)+".",
        "Флаги источника включены: "+yn(v.source_flags_enabled)+". Отправка оценок выключена: "+yn(v.send_off)+".",
        "Заказные оценки: "+n(v.seen)+" · ждут "+n(v.pending)+" · неопределённые "+n(v.uncertain)+" · отправлены "+n(v.sent),
        "Старый поток текущей привязки: "+n(v.legacy_seen)+" · ждут "+n(v.legacy_pending)+" · неопределённые "+n(v.legacy_uncertain)+" · отправлены "+n(v.legacy_sent),
        "Текущий день базы: "+yn(v.feed_current_day)+". Свежая: "+yn(v.feed_fresh)+".",
        "Первая тихая база: "+yn(v.baseline_candidate)+". Точный повтор базы: "+yn(v.baseline_replay_candidate)+".",
        "Продолжение существующей базы: "+yn(v.monotonic_candidate)+". Смена дня требует решения: "+yn(v.rollover_review_required)+".",
        "Это оценка конфигурации, не разрешение на запуск. Существующая очередь не изменялась."
      ].join("\n");
    }catch{target.textContent="Диагностика недоступна. Ни данные, ни настройки не изменялись."}
    finally{busy=false;buttons()}
  };
  if($("rollover-preview")){
    const result=$("rollover-result"),confirm=$("rollover-confirm");
    const state=$("rollover-comment-state"),comment=$("rollover-comment"),detail=$("rollover-candidate");
    const reset=()=>{rollover=null;confirm.checked=false;state.value="unknown";comment.value="";detail.textContent="";buttons();};
    state.onchange=()=>{confirm.checked=false;if(state.value!=="visible")comment.value="";buttons();};
    comment.oninput=()=>{confirm.checked=false;buttons();};
    confirm.onchange=buttons;
    $("rollover-preview").onclick=async()=>{
      if(busy)return;
      reset();busy=true;buttons();result.textContent="Сверяем…";
      try{
        const data=(await post("read",{rollover_preview:true}))?.rollover_preview;
        if(!data||typeof data.rollover_ready!=="boolean"||!/^[a-f0-9]{64}$/.test(data.decision_digest))throw Error("unexpected");
        const n=x=>Number.isSafeInteger(x)&&x>=0?String(x):"—";
        rollover=data;
        if(data.candidate)detail.textContent=(data.candidate_name||data.candidate.restaurant_key)+" · заказ № "+data.candidate.order_number+" · "+data.candidate.rating+"/5 · группа "+data.candidate.display_day;
        result.textContent=[
          "База: "+data.previous_day+" → "+data.snapshot_day,
          "Видимых оценок "+n(data.visible)+" · были учтены "+n(data.already_seen)+" · изменены "+n(data.changed)+" · не видны "+n(data.not_visible_now),
          "Не встречались ранее: сегодня "+n(data.unseen_current)+" (подходят по фильтру "+n(data.unseen_current_potentially_eligible)+"), предыдущий день "+n(data.unseen_previous),
          "Дата публикации не доказана. Новая тихая база "+n(data.new_silent_baseline)+"; новых подходящих оценок для очереди "+n(data.new_to_send)+".",
          "Текущий день: зафиксировать новую сверку "+(data.current_intake_ready?"можно":"нельзя")+"; точных текущих ожидающих "+n(data.pending_current_recoverable)+"; отправить одну "+(data.current_send_ready?"после сверки комментария":"нельзя")+".",
          "Отправленные сохранены: "+n(data.sent_preserved)+". Неопределённые: "+n(data.uncertain)+".",
          "Ожидающие "+n(data.pending_total)+": точно совпали "+n(data.pending_recoverable)+" · исчезли "+n(data.pending_missing)+" · изменены "+n(data.pending_changed)+" · просрочены "+n(data.pending_expired)+" · вне территории/категории "+n(data.pending_outside_scope)+" · не подтверждён прежний день "+n(data.pending_not_previous_day),
          "Старше 24 ч (включая исчезнувшие): "+n(data.pending_age_expired)+". Доступно закрытие без отправки: "+(data.disposition_ready?n(data.disposition_count):"нет")+".",
          "Отправка остановлена: "+(data.send_off?"да":"нет")+". Восстановить одну: "+(data.recover_ready?"после сверки комментария":"нельзя")+". Принять тихую базу: "+(quietReady(data)?"можно":"нельзя")+".",
          "Для любого действия требуется эта свежая сверка и явное подтверждение."
        ].join("\n");
      }catch{result.textContent="Сверка недоступна. Данные не изменялись. Проверьте временное разрешение и свежесть снимка."}
      finally{busy=false;buttons()}
    };
    async function reviewed(op,action,allowed){
      if(busy||!confirm.checked||rollover?.[allowed]!==true)return;
      const decision=rollover.decision_digest,exact=rollover.exact_replay;
      const body={rollover_decision:decision,confirm:action};
      if(op==="dispatch"){
        if(!rollover.candidate||!(state.value==="absent"||(state.value==="visible"&&comment.value.trim())))return;
        body.comment_proof={decision_digest:decision,candidate:rollover.candidate,state:state.value,comment:state.value==="visible"?comment.value:null};
      }
      reset();busy=true;buttons();result.textContent="Выполняется подтверждённое действие…";
      try{
        const data=await post(op,body);
        result.textContent=data?.state==="baseline_acknowledged"?
          (exact?"Точный снимок подтверждён. Повторной рассылки не было.":"Тихая база принята и подтверждена. История не отправлялась."): 
          data?.state==="current_snapshot_staged"?"Свежий снимок зафиксирован. Telegram не отправлялся. Снова выполните сверку для одной текущей оценки.":
          data?.state==="expired_closed_without_send"?"Закрыто без отправки: "+data.closed+". История сохранена. Для тихой базы снова выполните сверку.":
          data?.state==="sent"?(action==="send_current_one_visible_comment"?"Одна текущая оценка отправлена. Для следующего действия снова выполните сверку.":"Одна прежняя оценка отправлена. Для следующего действия снова выполните сверку."):
          "Результат не подтверждён. Не повторять отправку; сначала выполнить сверку.";
      }catch{result.textContent="Результат не подтверждён. Не повторяйте действие без новой сверки: запись или попытка отправки могла сохраниться."}
      finally{busy=false;buttons()}
    }
    $("rollover-recover").onclick=()=>reviewed("dispatch","recover_one_pending_visible_comment","recover_ready");
    $("current-stage").onclick=()=>reviewed("snapshot","stage_current_without_send","current_intake_ready");
    $("current-send").onclick=()=>reviewed("dispatch","send_current_one_visible_comment","current_send_ready");
    $("rollover-dispose").onclick=()=>reviewed("snapshot","close_expired_without_send","disposition_ready");
    $("rollover-commit").onclick=()=>{if(quietReady(rollover))reviewed("snapshot","transfer_silent_baseline","rollover_ready");};
  }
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
  void run("read",{});
})();
