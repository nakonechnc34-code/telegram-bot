"use strict";
const $=id=>document.getElementById(id);
const weekdays=["Пн","Вт","Ср","Чт","Пт","Сб","Вс"];
const statusLabels={ready:"Расписание готово",in_progress:"В работе",needs_attention:"Требует внимания",not_created:"Не создано"};
const money=v=>v==null?"—":new Intl.NumberFormat("ru-RU",{maximumFractionDigits:2}).format(v)+" ₽";
const dateFmt=(v,options={day:"numeric",month:"short"})=>new Intl.DateTimeFormat("ru-RU",{...options,timeZone:"UTC"}).format(new Date(v+"T00:00:00Z"));
const addDays=(v,n)=>{const d=new Date(v+"T00:00:00Z");d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10)};
const monday=v=>addDays(v,-((new Date(v+"T00:00:00Z").getUTCDay()+6)%7));
const today=new Intl.DateTimeFormat("sv-SE",{timeZone:"Europe/Moscow",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
const time=v=>String(Math.floor(v/60)).padStart(2,"0")+":"+String(v%60).padStart(2,"0");
const minutes=v=>/^(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00)$/.test(v)?Number(v.slice(0,2))*60+Number(v.slice(3)):NaN;
const copy=v=>JSON.parse(JSON.stringify(v));
const originalPortal=!!document.querySelector('meta[name="wokker-portal"][content="schedule"]');
const portal=originalPortal||location.pathname==="/portal-pilot/schedule";
const portalHome=originalPortal?"/":"/portal-pilot";
let token=portal?"":sessionStorage.getItem("wokker_schedule_session")||"", weekStart=monday(today), selectedDay=today;
let key=null, overview=null, workspace=null, draft=[], dirty=false, busy=false, view="schedule", shiftIndex=-1;
let settings=null, settingsDirty=false, staleSavedState=false;
let loadGeneration=0,overviewTimer=null,overviewQueued=null,overviewInFlight=false;
function invalidateOverview(){clearTimeout(overviewTimer);overviewTimer=null;overviewQueued=null;return ++loadGeneration}
function queueOverview(monday,restaurant,live){
 clearTimeout(overviewTimer);overviewQueued=null;
 overviewTimer=setTimeout(()=>{overviewTimer=null;if(live()){overviewQueued={monday,restaurant,live};void drainOverview()}},300);
}
async function drainOverview(){
 if(overviewInFlight||!overviewQueued)return;
 const job=overviewQueued;overviewQueued=null;if(!job.live())return;
 overviewInFlight=true;try{await refreshOverview(job.monday,job.restaurant,job.live)}
 finally{overviewInFlight=false;void drainOverview()}
}
const keepLocation=originalPortal&&location.pathname==="/schedule";
function dateValue(value){
 if(typeof value!=="string"||!/^(?:20[0-9]{2}|2100)-[0-9]{2}-[0-9]{2}$/.test(value))return null;
 const parsed=new Date(value+"T00:00:00Z");
 return Number.isFinite(parsed.valueOf())&&parsed.toISOString().slice(0,10)===value?value:null;
}
function rememberView(){
 if(!keepLocation||!overview)return;
 try{history.replaceState({...history.state,wokkerSchedule:{key,weekStart,selectedDay,view}},"")}catch{}
}
function restoredView(){
 const navigation=performance.getEntriesByType?.("navigation")?.[0];
 const saved=keepLocation&&navigation?.type==="reload"?history.state?.wokkerSchedule:null;
 if(!saved||typeof saved!=="object")return {};
 const savedWeek=dateValue(saved.weekStart);
 return {
  key:typeof saved.key==="string"&&saved.key.length<=200?saved.key:null,
  week:savedWeek&&monday(savedWeek)===savedWeek?savedWeek:undefined,
  day:dateValue(saved.selectedDay)??undefined,
  view:["schedule","staff","settings"].includes(saved.view)?saved.view:"schedule",
 };
}
function el(tag,cls,value){const n=document.createElement(tag);if(cls)n.className=cls;if(value!=null)n.textContent=String(value);return n}
function button(label,fn,cls=""){const n=el("button",cls,label);n.type="button";n.addEventListener("click",fn);return n}
function message(value="",error=false){$("message").textContent=value;$("message").hidden=!value;$("message").className=error?"error":""}
function resetSession(){invalidateOverview();token="";sessionStorage.removeItem("wokker_schedule_session");overview=null;workspace=null;settings=null;draft=[];dirty=false;settingsDirty=false;key=null;view="schedule";$("workspace").hidden=true;$("login").hidden=false;for(const d of document.querySelectorAll("dialog[open]"))d.close();for(const id of ["grid","forecast","restaurants","days","staff-list","settings-content","report-content"])$(id).replaceChildren()}
const READ_TIMEOUT_MS=12000;
async function request(path,data,auth=true,bounded=false,isCurrent=()=>true){
 const headers={"Content-Type":"application/json"};if(auth&&!portal)headers.Authorization="Bearer "+token;
 const controller=bounded?new AbortController():null;
 const timeout=controller?setTimeout(()=>controller.abort(),READ_TIMEOUT_MS):null;
 try{
  const response=await fetch(path,{method:"POST",headers,body:JSON.stringify(data),cache:"no-store",signal:controller?.signal});
  let result;try{result=await response.json()}catch{if(controller?.signal.aborted)throw Error("Чтение отменено");throw Object.assign(Error("Сервер недоступен ("+response.status+")"),{status:response.status})}
  if(!isCurrent())throw Error("Устаревший ответ");
  if(portal&&response.status===401)location.replace(portalHome);else if(!portal&&(response.status===401||response.status===403&&!bounded)&&auth)resetSession();
  if(!response.ok)throw Object.assign(Error(result.error||"Ошибка сервера"),{status:response.status});return result;
 }catch(error){if(controller?.signal.aborted)throw Error("Сервер не ответил вовремя. Повторите попытку.");throw error}
 finally{if(timeout!==null)clearTimeout(timeout)}
}
async function api(path,data,isCurrent){const result=await request((portal?"/api/portal/schedule/":"/api/schedule/")+path,data,true,["overview","week","settings","restaurants"].includes(path),isCurrent);if(!result.success)throw Error("Не удалось получить данные");return result.data}

function allowed(){return !dirty&&!settingsDirty||window.confirm("Несохранённые изменения будут потеряны. Продолжить?")}
if (portal) {
  $("portal-home").hidden = false;
  $("portal-home").href = portalHome;
  $("portal-home").addEventListener("click", event => { if (!allowed()) event.preventDefault();else invalidateOverview(); });
}
function current(){return workspace?.days.find(d=>d.date===selectedDay)}
function canEdit(){const d=current();return !!(workspace?.can_edit&&d?.can_edit&&d.open!=null&&d.close!=null)}
function syncPublish(){const d=current(),b=$("publish");b.hidden=!(portal&&workspace?.publication_start&&d&&d.date>=workspace.publication_start&&canEdit());b.disabled=b.hidden||busy||dirty||!Number.isInteger(d?.revision)||d.revision<1;b.title=dirty||!d?.revision?"Сначала сохраните день":""}
function setBusy(value){busy=value;for(const id of ["previous","next","period","logout","nav-schedule","nav-staff","nav-settings","details"])$(id).disabled=value;$("add").disabled=value||!canEdit();$("save").disabled=value||!canEdit();syncPublish();$("workspace").setAttribute("aria-busy",String(value))}
async function run(fn){if(busy)return;setBusy(true);message();try{await fn()}catch(e){if(portal||token)message(e.message||"Не удалось выполнить операцию",true);else $("login-error").textContent=e.message}finally{setBusy(false)}}
function clearScopedWeek(fresh=null){
 invalidateOverview();overview=fresh;workspace=null;key=null;draft=[];dirty=false;settings=null;settingsDirty=false;staleSavedState=false;
 for(const dialog of document.querySelectorAll("dialog[open]"))dialog.close();
 for(const id of ["settings-content","report-content"])$(id).replaceChildren();
 setView("schedule");$("nav-settings").hidden=true;$("details").hidden=true;renderAll();
 $("grid").append(button("Обновить расписание",()=>run(()=>loadWeek()),"quiet"));
}
async function refreshOverview(monday,restaurant,live){
 try{
  const fresh=await api("overview",{monday},live);
  if(!live()||weekStart!==monday||key!==restaurant)return;
  if(!fresh.restaurants.some(r=>r.key===restaurant)){clearScopedWeek(fresh);message("Ресторан больше недоступен.",true);return}
  overview=fresh;const configure=fresh.can_configure??!fresh.can_edit;$("nav-settings").hidden=!configure;
  if(!configure&&view==="settings"){settings=null;settingsDirty=false;$("settings-content").replaceChildren();setView("schedule")}
  renderRestaurants();renderDays();
 }catch(error){
  if(!live()||weekStart!==monday||key!==restaurant)return;
  if([401,403,404].includes(error.status))clearScopedWeek();
  message(error.message||"Не удалось обновить сводку.",true);
 }
}
async function loadWeek(nextKey=key,nextWeek=weekStart,nextDay=selectedDay){
 const generation=invalidateOverview(),auth=token;
 const live=()=>generation===loadGeneration&&token===auth;
 const knownSwitch=nextWeek===weekStart&&nextKey!==key&&overview?.restaurants.some(r=>r.key===nextKey);
 let o,k,w,fast=false,legacyCandidate=false;
 try{
  if(knownSwitch){
   w=await api("week",{monday:nextWeek,restaurant_key:nextKey,navigation:true},live);
   if(!live())return;
   const nav=w?.navigation;legacyCandidate=nav==null;
   if(w.restaurant?.key===nextKey&&Array.isArray(nav?.restaurants)&&nav.restaurants.some(r=>r.key===nextKey)){
    k=nextKey;fast=true;
    o={can_configure:nav.can_configure===true,restaurants:nav.restaurants.map(r=>({...r,days:[],status:"loading"}))};
   }
  }
  if(!fast){
   o=await api("overview",{monday:nextWeek},live);if(!live())return;
   k=o.restaurants.some(r=>r.key===nextKey)?nextKey:o.restaurants[0]?.key??null;
   w=legacyCandidate&&k===nextKey?w:k?await api("week",{monday:nextWeek,restaurant_key:k},live):null;
   if(!live())return;
  }
 }catch(error){if(live()&&[401,403,404].includes(error.status))clearScopedWeek();throw error}
 staleSavedState=false;overview=o;workspace=w;key=k;weekStart=nextWeek;selectedDay=w?.days.some(d=>d.date===nextDay)?nextDay:nextWeek;
 draft=copy(current()?.shifts||[]);dirty=false;settingsDirty=false;settings=null;
 $("login").hidden=true;$("workspace").hidden=false;$("nav-settings").hidden=!(o.can_configure??!o.can_edit);$("details").hidden=!!w?.shift_manager_view;
 $("period").value=weekStart;$("period-label").textContent=weekStart.slice(8,10)+"."+weekStart.slice(5,7)+" – "+addDays(weekStart,6).slice(8,10)+"."+addDays(weekStart,6).slice(5,7)+"."+addDays(weekStart,6).slice(2,4);$("period").title=dateFmt(weekStart)+" – "+dateFmt(addDays(weekStart,6),{day:"numeric",month:"long",year:"numeric"});
 renderAll();rememberView();
 if(fast)queueOverview(nextWeek,k,live);
}
function navigateWeek(value){if(busy||!value||!allowed()){$("period").value=weekStart;return}const m=monday(value);run(async()=>{try{await loadWeek(key,m,m);await refreshView()}catch(e){$("period").value=weekStart;throw e}})}
function savedDayReady(r,d){const state=r?.days.find(x=>x.date===d);return state?.saved===true&&state.has_warnings===false&&!(r.key===key&&(staleSavedState||(dirty&&d===selectedDay)))}
function renderRestaurants(){const list=$("restaurants");list.replaceChildren();const q=$("search").value.trim().toLocaleLowerCase("ru");for(const r of overview?.restaurants||[]){if(!r.name.toLocaleLowerCase("ru").includes(q))continue;const weekSaved=Array.from({length:7},(_,i)=>addDays(weekStart,i)).every(d=>savedDayReady(r,d));const row=el("div","restaurant "+r.status+(weekSaved?" week-saved":"")+(r.key===key?" selected":""));const b=button("",()=>{if(busy||r.key===key||!allowed())return;run(async()=>{await loadWeek(r.key);await refreshView()})},"restaurant-select");const status=el("span","restaurant-status");status.append(el("span","",r.status==="loading"?"Сводка обновляется…":weekSaved?"Неделя сохранена":r.key===key&&staleSavedState?"Статус не обновлён":r.status==="ready"?"В работе":statusLabels[r.status]||"Не создано"),el("span","restaurant-progress",(r.saved_days||0)+"/7"));b.append(el("span","restaurant-name",r.name),status);b.setAttribute("aria-pressed",String(r.key===key));row.append(b);if(r.warning_count&&r.saved_days){const w=button(String(r.warning_count),()=>showReport(r),"warning-count");w.setAttribute("aria-label","Замечания: "+r.name);row.append(w)}list.append(row)}if(!list.childElementCount)list.append(el("p","empty","Нет ресторанов"))}
function renderDays(){const root=$("days");root.replaceChildren();const rest=overview?.restaurants.find(r=>r.key===key);for(let i=0;i<7;i++){const d=addDays(weekStart,i),state=rest?.days.find(x=>x.date===d);const plan=workspace?.days.find(x=>x.date===d)?.plan;const b=button(dateFmt(d),()=>{if(busy||d===selectedDay||!allowed())return;selectedDay=d;draft=copy(current()?.shifts||[]);dirty=false;renderAll();rememberView()},"day"+(savedDayReady(rest,d)?" ready":state?.saved&&state.has_warnings?" attention":"")+(d===selectedDay?" selected":""));if(plan!=null)b.append(el("small","","План: "+money(plan)));b.setAttribute("aria-pressed",String(d===selectedDay));root.append(b)}}
function gaps(role,d){const minimum=role.minimum_present||0;if(d.hours_conflict||d.has_transfers||!minimum||d.open==null)return[];const intervals=[];for(const s of draft.filter(s=>s.role_id===role.id)){let a=s.start;for(const [x,y] of s.breaks||[]){if(a<x)intervals.push([a,x]);a=y}if(a<s.end)intervals.push([a,s.end])}const edges=[...new Set([d.open,d.close,...intervals.flat().filter(x=>x>d.open&&x<d.close)])].sort((a,b)=>a-b);const result=[];for(let i=0;i<edges.length-1;i++){const a=edges[i],b=edges[i+1],n=minimum-intervals.filter(([x,y])=>x<=a&&a<y).length;if(n>0){const prev=result.at(-1);if(prev&&prev.end===a&&prev.n===n)prev.end=b;else result.push({start:a,end:b,n})}}return result}
function renderGrid(){syncPublish();const root=$("grid"),d=current();root.replaceChildren();$("forecast").replaceChildren();$("forecast-scroll").hidden=true;if(!d){root.append(el("div","empty","Выберите ресторан"));return}if(d.open==null||d.close==null){if(d.hours_source==="directory_closed"){root.append(el("div","empty","Выходной по режиму работы ресторана."));return}const notice=el("div","empty","Без часов работы на этот день нельзя добавить смену.");notice.append(el("p","","Проверьте часы в Админ-панели → Рестораны."));root.append(notice);return}if(d.hours_conflict)root.append(el("p","attention","Режим работы не подтверждён для сохранённых смен. День доступен для просмотра; изменения временно недоступны."));if(d.hours_source==="directory")root.append(el("p","quiet","Часы работы взяты из Админ-панели → Рестораны"));else if(d.hours_source==="directory_history")root.append(el("p","quiet","Для прошедшего дня используется текущий режим работы из Админ-панели."));const first=Math.floor((d.shift_open??d.open)/60)*60,last=Math.ceil((d.shift_close??d.close)/60)*60,hours=(last-first)/60;const grid=el("div","schedule-grid");grid.style.setProperty("--hours",hours);root.append(grid);
 const cell=(cls,value)=>{const n=el("div","cell "+cls,value);grid.append(n);return n};
 if(!workspace.shift_manager_view&&!d.hours_conflict){
 const prediction=el("div","schedule-grid");prediction.style.setProperty("--hours",hours);$("forecast").append(prediction);
 const forecast=el("div","cell forecast-label","Прогноз товарооборота (в час)");prediction.append(forecast);forecast.title="Средний фактический товарооборот за этот час в тот же день недели.";
 for(let h=first;h<last;h+=60){const c=el("div","cell hour-value");const v=h+60<=d.open||h>=d.close?null:d.forecast.hours[h/60];c.append(el("span","forecast-hour",time(h)),el("span","forecast-sum",v==null?"":new Intl.NumberFormat("ru-RU",{maximumFractionDigits:0}).format(v)+" ₽"));if(v!=null)c.title=time(h)+" — "+money(v);prediction.append(c)}prediction.append(el("div","cell forecast-tail"));$("forecast-scroll").hidden=false;$("forecast-scroll").scrollLeft=$("grid-scroll").scrollLeft;
 }
 cell("header-label","Сотрудник");cell("header-label","Должность");for(let h=first;h<last;h+=60)cell("hour-label",time(h));cell("","");
 const scale=(node,start,end)=>{node.style.left=((Math.max(first,start)-first)/(last-first)*100)+"%";node.style.width=((Math.min(last,end)-Math.max(first,start))/(last-first)*100)+"%"};
 const timeline=()=>{const n=el("div","timeline");n.style.gridColumn="span "+hours;grid.append(n);return n};
 const roles=workspace.roles.filter(r=>r.minimum_present>0||draft.some(s=>s.role_id===r.id)||workspace.employees.some(e=>e.role_id===r.id));
 for(const role of roles){const shifts=draft.map((s,i)=>({s,i})).filter(x=>x.s.role_id===role.id);const missing=gaps(role,d);if(!shifts.length&&!missing.length)continue;
 const group=el("div","group"+(missing.length?" alert":""),role.name+" ("+new Set(shifts.map(x=>x.s.employee_id)).size+")");grid.append(group);
 for(const {s,i} of shifts){const employee=workspace.assignment_staff?.find(e=>e.user_id===s.employee_id)??workspace.employees.find(e=>e.user_id===s.employee_id&&e.role_id===s.role_id);cell("person",employee?.full_name||"Сотрудник недоступен");cell("position",role.name);const tl=timeline();const worked=s.end-s.start-(s.breaks||[]).reduce((sum,[a,b])=>sum+b-a,0);const bar=button(time(s.start)+" – "+time(s.end)+" ("+new Intl.NumberFormat("ru-RU",{maximumFractionDigits:2}).format(worked/60)+" ч)",()=>openShift(i),"shift-bar");bar.disabled=!canEdit();bar.title=bar.textContent;scale(bar,s.start,s.end);tl.append(bar);for(const [a,b] of s.breaks||[]){const mark=el("span","break-marker");scale(mark,a,b);tl.append(mark)}const edit=cell("edit-cell");if(canEdit()){const b=button("✎",()=>openShift(i));b.setAttribute("aria-label","Редактировать смену "+(employee?.full_name||""));edit.append(b)}}
 for(const gap of missing){cell("person danger","Не назначен сотрудник");cell("position",role.name);const tl=timeline();const description="Назначить сотрудника: "+role.name+" "+time(gap.start)+"–"+time(gap.end)+(gap.n>1?" · "+gap.n+" чел.":"");const short=gap.end-gap.start<=60;const label=short?(gap.start%60===0&&gap.end%60===0?String(gap.start/60)+"–"+String(gap.end/60):"+"):"+ "+(gap.n>1?gap.n+" чел. · ":"")+time(gap.start)+" – "+time(gap.end);const b=button(label,()=>openShift(-1,role.id,gap),"gap-bar"+(short?" narrow":""));b.disabled=!canEdit();b.title=description;b.setAttribute("aria-label",description);scale(b,gap.start,gap.end);tl.append(b);cell("","")}
 }
 if(!roles.some(r=>r.minimum_present>0||draft.some(s=>s.role_id===r.id))){const n=el("div","group","Нет назначенных смен");grid.append(n)}
}
function warnText(w,roles=workspace?.roles||[]){const role=roles.find(r=>(r.id??r.position_id)===w.role_id)?.name||"Должность";const prefix=w.date?dateFmt(w.date)+": ":"";const labels={required_coverage:"Не назначен сотрудник — "+role+" "+time(w.start??0)+"–"+time(w.end??0),shift_duration:"Продолжительность смены вне норматива — "+role,missing_rate:"Не задана ставка — "+role,missing_sales_plan:"Нет плана SALES",missing_fot_target:"Не задан норматив ФОТ",missing_working_hours:"Не настроен режим работы",incomplete_sales_history:"Недостаточно данных SALES",transferred_schedule_data:"Смены переведённых сотрудников сохранены. Можно менять только текущую команду. ФОТ и покрытие не рассчитаны.",protected_schedule_data:"Часть смен назначена из другой территории и защищена от изменений.",unavailable_schedule_data:"Есть недоступные записи расписания",schedule_configuration_conflict:"Расписание не соответствует текущим настройкам",weekly_fot_overrun:"ФОТ за неделю выше плана: "+money(w.amount)};return prefix+(labels[w.code]||"Требуется проверка")}
$("grid-scroll").addEventListener("scroll",()=>{$("forecast-scroll").scrollLeft=$("grid-scroll").scrollLeft});
$("forecast-scroll").addEventListener("scroll",()=>{if($("grid-scroll").scrollLeft!==$("forecast-scroll").scrollLeft)$("grid-scroll").scrollLeft=$("forecast-scroll").scrollLeft});
function renderWarnings(){const warnings=workspace?.warnings||[];const relevant=warnings.filter(w=>["required_coverage","weekly_fot_overrun","shift_duration","transferred_schedule_data","protected_schedule_data","unavailable_schedule_data"].includes(w.code));const daily=relevant.find(w=>w.date===selectedDay)||relevant.find(w=>w.date);const weekly=relevant.find(w=>w.code==="weekly_fot_overrun");const shown=[daily,weekly].filter(Boolean);if(!shown.length&&relevant.length)shown.push(relevant[0]);$("warning-strip").hidden=!shown.length;$("warning-text").textContent=shown.map(w=>warnText(w)).join(" · ")}
function renderStaff(){const list=$("staff-list");list.replaceChildren();for(const e of workspace?.employees||[]){const row=el("div","staff-row");row.append(el("span","",e.full_name),el("span","",workspace.roles.find(r=>r.id===e.role_id)?.name||"—"));list.append(row)}if(!list.childElementCount)list.append(el("div","empty","Нет сотрудников"))}
function renderAll(){renderRestaurants();renderDays();renderGrid();renderWarnings();renderStaff();$("add").disabled=busy||!canEdit();$("save").disabled=busy||!canEdit()}
function showReport(rest=null,afterSave=false){const root=$("report-content");root.replaceChildren();$("report-title").textContent=afterSave?"Расписание сохранено · ФОТ за неделю":(rest?.name?rest.name+" · замечания за неделю":"Замечания за неделю");const summary=rest?.fot??(rest?null:workspace?.summary);if(summary){const card=el("div","report-money");for(const [name,value] of [["Плановый бюджет",money(summary.budget)],["ФОТ по расписанию",money(summary.scheduled_cost)],["Доля ФОТ",summary.scheduled_percent==null?"—":summary.scheduled_percent+"%"],["Отклонение",money(summary.difference)]]){const row=el("div");row.append(el("span","",name),el("strong","",value));card.append(row)}const complete=rest?summary.complete:workspace.days.every(d=>d.revision>0);if(!complete)card.append(el("p","","Неделя заполнена не полностью. Расчёт предварительный."));root.append(card)}else root.append(el("p","","ФОТ пока не рассчитан: проверьте настройки и данные."));
 const warnings=rest?.warnings??workspace?.warnings??[];for(const w of warnings){const row=el("div","report-line",warnText(w,workspace?.roles||[]));root.append(row)}if(!warnings.length)root.append(el("p","","Замечаний нет"));$("report-dialog").showModal()}
function addBreak(a=720,b=750){const row=el("div","break-row");for(const [label,v] of [["С",a],["До",b]]){const l=el("label","",label),i=el("input");i.type="text";i.inputMode="numeric";i.pattern="(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00";i.placeholder="ЧЧ:ММ";i.required=true;i.value=time(v);l.append(i);row.append(l)}row.append(button("×",()=>row.remove()));$("breaks").append(row)}
let shiftEmployeeOptions=[], shiftEmployeePicked="";
const employeeSearchText=value=>value.normalize("NFC").toLocaleLowerCase("ru").replace(/ё/g,"е");
function filterShiftEmployees(){
 const search=$("employee-search"),person=$("employee"),status=$("employee-search-status");
 const parts=employeeSearchText(search.value).trim().split(/\s+/).filter(Boolean);
 const matches=shiftEmployeeOptions.filter(o=>parts.every(part=>o.search.includes(part)));
 const keep=matches.some(o=>o.value===shiftEmployeePicked);
 person.replaceChildren();
 if(!keep){
  const prompt=el("option","",matches.length?"Выберите сотрудника":"Никого не найдено");
  prompt.value="";prompt.disabled=true;person.append(prompt);
 }
 for(const item of matches)person.append(item.node.cloneNode(true));
 person.value=keep?shiftEmployeePicked:"";
 status.hidden=!parts.length;
 status.textContent=matches.length?"Найдено: "+matches.length:"Никого не найдено. Проверьте запрос.";
}
$("employee-search").addEventListener("input",filterShiftEmployees);
$("employee-search").addEventListener("keydown",event=>{
 if(event.key==="Enter"&&!event.isComposing){event.preventDefault();$("employee").focus()}
});
$("employee").addEventListener("change",()=>{shiftEmployeePicked=$("employee").value});
function openShift(index=-1,roleId=null,gap=null){if(busy||!canEdit())return;shiftIndex=index;const d=current(),s=draft[index];$("shift-title").textContent=s?"Редактировать смену":"Добавить сотрудника";$("shift-error").textContent="";const person=$("employee"),position=$("shift-role"),staff=workspace.assignment_staff;person.replaceChildren();position.replaceChildren();$("shift-role-wrap").hidden=!staff;position.disabled=!staff;
  if(staff){
    for(const e of staff){const o=el("option","",e.full_name+" · "+e.home_name);o.value=String(e.user_id);person.append(o)}
    for(const role of workspace.roles.filter(r=>workspace.assignment_role_ids.includes(r.id))){const o=el("option","",role.name);o.value=String(role.id);position.append(o)}
    if(s)person.value=String(s.employee_id);
    const suggested=s?.role_id??roleId??staff.find(e=>String(e.user_id)===person.value)?.role_id;
    if(suggested!=null&&workspace.assignment_role_ids.includes(suggested))position.value=String(suggested);
  }else{
    for(const e of workspace.employees.filter(e=>roleId==null||e.role_id===roleId)){const o=el("option","",e.full_name+" · "+(workspace.roles.find(r=>r.id===e.role_id)?.name||""));o.value=String(e.user_id)+":"+String(e.role_id);person.append(o)}
    if(s)person.value=s.employee_id+":"+s.role_id;
  }
  shiftEmployeeOptions=Array.from(person.options,node=>({node,value:node.value,search:employeeSearchText(node.textContent)}));
  shiftEmployeePicked=person.value;
  $("employee-search").value="";filterShiftEmployees();
  const start=s?.start??gap?.start??d.shift_open??d.open,end=s?.end??gap?.end??d.shift_close??d.close;$("start").value=time(start);$("end").value=time(end===1440?0:end);$("midnight").checked=end===1440;$("end").disabled=end===1440;$("breaks").replaceChildren();for(const [a,b] of s?.breaks||[])addBreak(a,b);$("delete-shift").hidden=!s;$("shift-dialog").showModal()}
$("shift-form").addEventListener("submit",e=>{e.preventDefault();try{if(!canEdit())throw Error("Редактирование недоступно");const staff=workspace.assignment_staff,[employee_id,role_id]=staff?[Number($("employee").value),Number($("shift-role").value)]:$("employee").value.split(":").map(Number),start=minutes($("start").value),end=$("midnight").checked?1440:minutes($("end").value);const d=current();if(!Number.isSafeInteger(employee_id)||!(staff?staff.some(x=>x.user_id===employee_id)&&workspace.assignment_role_ids.includes(role_id):workspace.employees.some(x=>x.user_id===employee_id&&x.role_id===role_id))||!Number.isInteger(start)||!Number.isInteger(end)||start>=end)throw Error("Проверьте сотрудника и время смены");const first=d.shift_open??d.open,last=d.shift_close??d.close;if(start<first||end>last)throw Error("Допустимое время смены: "+time(first)+"–"+time(last));const breaks=[...$("breaks").children].map(r=>[...r.querySelectorAll("input")].map(i=>minutes(i.value))).sort((a,b)=>a[0]-b[0]);let prev=start;for(const [a,b] of breaks){if(!Number.isInteger(a)||!Number.isInteger(b)||a<prev||a>=b||b>end)throw Error("Проверьте время перерывов");prev=b}if(draft.some((s,i)=>i!==shiftIndex&&s.employee_id===employee_id&&s.start<end&&start<s.end))throw Error("Смены сотрудника пересекаются");const s={employee_id,role_id,start,end,breaks};if(shiftIndex<0)draft.push(s);else draft[shiftIndex]=s;dirty=true;$("shift-dialog").close();renderAll()}catch(err){$("shift-error").textContent=err.message}});
$("delete-shift").onclick=()=>{if(shiftIndex>=0&&canEdit()){draft.splice(shiftIndex,1);dirty=true;$("shift-dialog").close();renderAll()}};
$("midnight").onchange=()=>{$("end").disabled=$("midnight").checked};$("add-break").onclick=()=>addBreak();
$("publish").onclick=()=>{syncPublish();if($("publish").disabled)return;const d=current();if(!window.confirm("Опубликовать сохранённые смены на "+dateFmt(d.date)+"?"))return;run(async()=>{invalidateOverview();const r=await api("day/publish",{restaurant_key:key,date:d.date,revision:d.revision});message(r.published?"День опубликован.":"Эта версия уже опубликована.");if(overview?.restaurants.some(x=>x.status==="loading")){const gen=loadGeneration,auth=token;queueOverview(weekStart,key,()=>loadGeneration===gen&&token===auth)}})};
$("add").onclick=()=>openShift();$("save").onclick=()=>run(async()=>{if(!canEdit())return;invalidateOverview();const d=current();let result;try{result=await api("day/save",{restaurant_key:key,date:d.date,revision:d.revision,shifts:draft,visible_before:d.has_transfers?d.shifts.map(s=>s.employee_id):undefined})}catch(e){staleSavedState=true;renderAll();throw e}d.revision=result.revision;d.shifts=copy(result.shifts);draft=copy(result.shifts);dirty=false;try{await loadWeek();showReport(null,true)}catch(e){staleSavedState=true;renderAll();message("День сохранён. Не удалось обновить расчёт: "+e.message,true)}});
$("details").onclick=()=>showReport();$("previous").onclick=()=>navigateWeek(addDays(weekStart,-7));$("next").onclick=()=>navigateWeek(addDays(weekStart,7));$("period").onchange=()=>navigateWeek($("period").value);$("search").oninput=renderRestaurants;$("period").addEventListener("click",()=>{try{$("period").showPicker?.()}catch{}});
for(const b of document.querySelectorAll("[data-close]"))b.onclick=()=>$(b.dataset.close).close();
function setView(name){view=name;for(const n of ["schedule","staff","settings"]){$(n+"-view").hidden=n!==name;$("nav-"+n).classList.toggle("active",n===name)}rememberView()}
async function refreshView(){if(view==="settings"){if(!(overview.can_configure??!overview.can_edit)){setView("schedule");return}await loadSettings()}else if(view==="staff")renderStaff()}
for(const n of ["schedule","staff","settings"]){$("nav-"+n).onclick=()=>{if(busy||(view===n&&(n!=="settings"||settings))||!allowed())return;dirty=false;settingsDirty=false;draft=copy(current()?.shifts||[]);setView(n);if(n==="settings")run(loadSettings);else renderAll()}}
async function loadSettings(){
 const root=$("settings-content");if(!(overview?.can_configure??(overview&&!overview.can_edit))){settings=null;root.replaceChildren();setView("schedule");return}
 const gen=loadGeneration,auth=token,point=key,live=()=>gen===loadGeneration&&token===auth&&key===point&&view==="settings";
 settings=null;root.replaceChildren(el("p","quiet","Загружаем настройки…"));
 try{const fresh=await api("settings",key&&workspace?.can_edit?{restaurant_key:key}:{},live);if(!live())return;settings=fresh;renderSettings()}
 catch(error){if(!live())return;root.replaceChildren(button("Повторить загрузку",()=>run(loadSettings),"quiet"));throw error}
}
function renderSettings(){const root=$("settings-content");root.replaceChildren();const company=el("form","settings-card");company.append(el("h2","","Общие настройки компании"));const scroll=el("div","settings-scroll"),table=el("table","settings-table"),head=el("tr");for(const t of ["Должность","Ставка ₽/ч","Мин. смена, мин","Макс. смена, мин","Обязательно, чел."])head.append(el("th","",t));table.append(head);const refs=[];for(const r of settings.roles){const tr=el("tr");tr.append(el("td","",r.name));const inputs=[];for(const [v,min,max,step] of [[r.hourly_rate,0,9999999999.99,.01],[r.min_shift_minutes??0,0,1440,1],[r.max_shift_minutes??1440,1,1440,1],[r.minimum_present??0,0,100,1]]){const td=el("td"),i=el("input");i.type="number";i.min=min;i.max=max;i.step=step;i.value=v??"";td.append(i);tr.append(td);inputs.push(i)}refs.push({r,inputs});table.append(tr)}scroll.append(table);company.append(scroll);const save=el("button","primary","Сохранить нормативы");save.type="submit";company.append(save);company.oninput=()=>{settingsDirty=true;company.dataset.dirty="true"};company.onsubmit=e=>{e.preventDefault();if(root.querySelector("form:nth-of-type(2)")?.dataset.dirty==="true"&&!window.confirm("Несохранённые настройки ресторана будут потеряны. Продолжить?"))return;run(async()=>{const roles=refs.filter(({r,inputs})=>r.minimum_present!=null||inputs[0].value!==""||inputs[1].value!=="0"||inputs[2].value!=="1440"||inputs[3].value!=="0").map(({r,inputs})=>({position_id:r.position_id,hourly_rate:inputs[0].value===""?null:inputs[0].value,min_shift_minutes:Number(inputs[1].value),max_shift_minutes:Number(inputs[2].value),minimum_present:Number(inputs[3].value)}));invalidateOverview();await api("settings/company/save",{revision:settings.company_revision,roles});await loadWeek();await loadSettings();message("Нормативы сохранены")})};root.append(company);
 if(!settings.restaurant)return;const restaurant=el("form","settings-card");restaurant.append(el("h2","",overview.restaurants.find(r=>r.key===key)?.name||"Ресторан"));const label=el("label","","Недельный норматив ФОТ, %"),percent=el("input");percent.type="number";percent.min=0;percent.max=100;percent.step=.01;percent.value=settings.restaurant.fot_percent??"";label.append(percent);restaurant.append(label);restaurant.append(el("p","quiet","Режим работы берётся из Админ-панели → Рестораны."));const b=el("button","primary","Сохранить ресторан");b.type="submit";restaurant.append(b);restaurant.oninput=()=>{settingsDirty=true;restaurant.dataset.dirty="true"};restaurant.onsubmit=e=>{e.preventDefault();if(company.dataset.dirty==="true"&&!window.confirm("Несохранённые общие нормативы будут потеряны. Продолжить?"))return;run(async()=>{invalidateOverview();await api("settings/restaurant/save",{restaurant_key:key,revision:settings.restaurant.revision,fot_percent:percent.value===""?null:percent.value});await loadWeek();await loadSettings();message("Настройки ресторана сохранены")})};root.append(restaurant)}
$("login-form").onsubmit=async e=>{e.preventDefault();if(portal)return;const form=e.currentTarget,submit=form.querySelector("button");if(submit.disabled)return;submit.disabled=true;$("login-error").textContent="";try{const data=Object.fromEntries(new FormData(form));const result=await request("/api/auth/login",data,false);if(!result.token)throw Error("Ошибка авторизации");token=result.token;sessionStorage.setItem("wokker_schedule_session",token);form.reset();await loadWeek();setView("schedule")}catch(err){if(token){try{await request("/api/auth/logout",{})}catch{}resetSession()}$("login-error").textContent=err.message==="invalid_credentials"?"Неверный логин или пароль":err.message}finally{submit.disabled=false;setBusy(false)}};
$("logout").onclick=()=>{if(!allowed()||busy)return;run(async()=>{invalidateOverview();await request(portal?"/api/portal/logout":"/api/auth/logout",{});if(portal)location.replace(portalHome);else resetSession()})};window.addEventListener("beforeunload",e=>{if(dirty||settingsDirty){e.preventDefault();e.returnValue=""}});
if(portal){$("workspace").hidden=false;run(async()=>{
 const saved=restoredView();
 await loadWeek(saved.key,saved.week,saved.day);
 const savedView=saved.view==="settings"&&!overview.can_configure?"schedule":saved.view;
 setView(savedView??"schedule");await refreshView();
})}
else if(token){run(async()=>{try{await loadWeek();setView("schedule")}catch(e){resetSession();throw e}})}else $("login").hidden=false;
if(portal)window.addEventListener("pageshow",e=>{if(e.persisted)location.reload()});
