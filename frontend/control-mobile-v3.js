(()=>{'use strict';
const $=id=>document.getElementById(id),view=$('view'),key='wokker_control_mobile_token';
const readonly=document.body.hasAttribute('data-portal-control-readonly');
const completedOnly=readonly&&document.body.hasAttribute('data-portal-control-completed-only');
const auditOnly=document.body.hasAttribute('data-portal-control-audit-only');
const sharedReports=auditOnly&&document.body.hasAttribute('data-portal-control-shared-reports');
const readonlyModes=completedOnly||sharedReports?['completed']:['pending','completed'];
let detailedIds=new Set();
const guestEntry=document.body.hasAttribute('data-control-guest-entry');
const portalContext=document.body.dataset.portalControlContext||'',portal=readonly||portalContext.length===32;
let readonlyLists=null;
// Keep the portal-provided destination, but surface it only in Profile.
const portalReturn=portal?$('portalReturn'):null;
if(portalReturn)portalReturn.remove();
const portalHeaders=portal?{'X-Wokker-Portal':'control-mobile','X-Wokker-Control-Context':portalContext}:null;
function storedToken(){try{return sessionStorage.getItem(key)||''}catch{return ''}}
function storeToken(value){if(portal||guestEntry)return;try{if(value)sessionStorage.setItem(key,value);else sessionStorage.removeItem(key)}catch{}}
let token=portal||guestEntry?'':storedToken(),me=null,page='overview',generation=0,active=null;
let restoring=false;
const labels={yes:'Да',no:'Нет',na:'Не применимо',new:'Новая',in_progress:'В работе',review:'На проверке',closed:'Закрыта'};
const errors={draft_conflict:'Черновик изменён в другом окне или устройстве. Ваши несохранённые ответы не перезаписали сервер. Вернитесь к списку и откройте проверку заново.',invalid_draft:'Некорректный черновик.',comment_required:'Добавьте обязательный комментарий.',invalid_comment:'Комментарий не должен превышать 4000 символов.',invalid_text:'Введите текст ответа.',invalid_number:'Введите число до 4 знаков после запятой.',required_answer:'Ответьте на обязательные вопросы.',photo_required:'Добавьте обязательное фото.',receipt_required:'Прикрепите чек перед завершением проверки.',invalid_receipt:'Выберите корректное изображение чека JPG или PNG до 5 МБ.',receipt_conflict:'Чек изменён в другом окне или устройстве. Откройте проверку заново.',critical_na:'Для критического вопроса нужен ответ «Да» или «Нет».',unsupported_answer:'Этот тип вопроса пока не поддерживается.',evidence_not_supported:'Этот шаблон пока не поддерживает обязательные комментарии.',not_found:'Запись недоступна или удалена.',already_completed:'Проверка уже завершена.',invalid_transition:'Статус задачи изменился. Обновите список.',forbidden:'Доступ запрещён.',invalid_assignment:'Проверьте ресторан, шаблон и срок.',unknown_question:'Вопрос недоступен.'};
const el=(tag,text='',cls='')=>{const x=document.createElement(tag);if(text!==null)x.textContent=text;if(cls)x.className=cls;return x};
function add(parent,tag,text='',cls=''){const x=el(tag,text,cls);parent.append(x);return x}
function btn(parent,title,fn,cls='primary'){const b=add(parent,'button',title,cls);b.type='button';b.addEventListener('click',()=>busy(b,fn));return b}
function message(text='',kind='error'){const node=$('status');node.textContent=text;node.dataset.kind=kind}
function describe(e){return errors[e.message]||e.message||'Не удалось выполнить запрос.'}
async function busy(button,fn){if(button.disabled)return;button.disabled=true;message();try{await fn()}catch(e){if(e.message!=='stale')message(describe(e))}finally{button.disabled=false}}
function binaryUploadHeaders(path,body){
 if(path==='checks/photo')return {'X-Control-Check-Id':String(body.id),'X-Control-Question-Key':body.question_key,'X-Control-Revision':String(body.revision),'X-Control-Gallery-Slot':String(body.gallery_slot),'X-Control-Request-Id':body.request_id};
 return {'X-Control-Check-Id':String(body.id),'X-Control-Expected-Key':body.expected_key||'','X-Control-Receipt-Key':body.receipt_key,...(body.chunk_offset!==undefined?{'X-Control-Chunk-Offset':String(body.chunk_offset),'X-Control-Upload-Length':String(body.upload_length),'X-Control-Replace-Upload':body.replace_upload?'1':'0',...(body.finalize_upload?{'X-Control-Finalize-Upload':'1'}:{})}:{})}
}
async function readonlyRead(operation, body){
 const r=await fetch('/api/portal/control/'+operation,{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify(body),cache:'no-store',credentials:'same-origin'});
 const data=await r.json();
 if(!r.ok){const error=Error(data.error||'Запрос не выполнен.');error.status=r.status;
   if(r.status===401||r.status===403)location.replace('/mobile');
   throw error;
 }
 return data;
}
async function readonlyPage(mode, offset){
 const data=await readonlyRead('registry',{mode,offset});
 return {more:data.more===true,offset:offset+data.checks.length,rows:data.checks.map(c=>({
   id:c.id,restaurant_name:c.restaurant,restaurant_key:c.restaurant,definition:{title:c.title},
   score:c.score,completed_at:c.completed_at,due_at:c.due_at,report_state:c.state
 }))};
}
async function readonlyStart(){
 readonlyLists=await Promise.all(readonlyModes.map(mode=>readonlyPage(mode,0)));
}
function readonlyRows(){return readonlyLists.flatMap(group=>group.rows)}
async function readonlyMore(){
 readonlyLists=await Promise.all(readonlyLists.map(async(group,i)=>{
   if(!group.more||group.offset>10000)return group;
   const page=await readonlyPage(readonlyModes[i],group.offset);
   return {...page,rows:[...group.rows,...page.rows]};
 }));
}
async function api(path,body={},timeoutMs=0,binaryFile=null){
 if(readonly){
   if(path==='me'){await readonlyStart();return {position:completedOnly?'Специалист по стандартам':'Территориальный управляющий',can_assign:false,can_self_start:false}}
   if(path==='checks'){if(!readonlyLists)await readonlyStart();return {checks:readonlyRows()}}
   if(path==='checks/report')return {report:await readonlyRead('report',{id:String(body.id)})};
   throw Error('forbidden');
 }
 const session=token;const controller=timeoutMs?new AbortController():null;const timeout=controller?setTimeout(()=>controller.abort(),timeoutMs):null;
 try{
  let r;try{r=await fetch('/api/control/'+path,{method:'POST',headers:{'Content-Type':binaryFile?'application/octet-stream':'application/json',...(portal?portalHeaders:{'Authorization':'Bearer '+session,'X-Control-Session':'mobile'}),...(binaryFile?binaryUploadHeaders(path,body):{})},body:binaryFile||JSON.stringify(body),cache:'no-store',credentials:'same-origin',...(controller?{signal:controller.signal}:{})})}catch{const e=Error(controller?.signal.aborted?'Сервер не успел ответить.':'Нет соединения. Повторите попытку.');e.uncertain=true;throw e}
  if(session!==token)throw Error('stale');let data;try{data=await r.json()}catch{const e=Error(controller?.signal.aborted?'Сервер не успел ответить.':'Сервис временно недоступен.');e.uncertain=true;throw e}
  if(session!==token)throw Error('stale');if(!r.ok){const e=Error(data.error||'Ошибка запроса');e.status=r.status;e.uncertain=r.status>=500;throw e}
  if(auditOnly&&path==='checks'){
   detailedIds=new Set(data.checks.filter(c=>c.completed_at).map(c=>String(c.id)));
   if(sharedReports){
    if(!readonlyLists){try{await readonlyStart()}catch(e){if(e.status===401||e.status===403)throw e;}}
    if(readonlyLists)data.checks=[...data.checks,...readonlyRows().filter(c=>!detailedIds.has(String(c.id)))];
   }
  }
  if(auditOnly&&path==='checks/complete'){readonlyLists=null;}
  return data
 }finally{clearTimeout(timeout)}
}
const draftPhotoUrls=new Set();
function clearDraftPhotoUrls(){for(const url of draftPhotoUrls)URL.revokeObjectURL(url);draftPhotoUrls.clear()}
function reset(){document.querySelector('.control-mobile-role')?.remove();archiveState={kind:'all',restaurant:'',territory:'',from:'',to:''};readonlyLists=null;detailedIds.clear();closePhotoSource();clearDraftPhotoUrls();generation++;if(active)clearTimeout(active.timer);active=null;me=null;token='';storeToken('');$('workspace').hidden=true;$('navigation').hidden=true;$('logout').hidden=true;$('login').hidden=portal||guestEntry;$('profile').textContent='';view.replaceChildren();if(!portal)$('loginPassword').value=''}
function title(h,sub){closePhotoSource();clearDraftPhotoUrls();view.classList.remove('audit-history-view','control-archive-view');view.replaceChildren();add(view,'h1',h);add(view,'p',sub,'muted')}
function card(){return add(view,'article','','card')}
function badge(parent,text,kind=''){return add(parent,'span',text,'tag '+kind)}
function dateText(v){return v?new Date(v).toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})+' МСК':'Без срока'}
function select(parent,label,items){const l=add(parent,'label',label),s=add(l,'select');for(const [v,t] of items){const o=add(s,'option',t);o.value=String(v)}return s}
function input(parent,label,type){const l=add(parent,'label',label),x=add(l,'input');x.type=type;return x}
// Do not delegate the camera/gallery decision to the OS file chooser.
let photoSourceDialog=null;
function closePhotoSource(){if(!photoSourceDialog)return;const dialog=photoSourceDialog;photoSourceDialog=null;if(dialog.open)dialog.close();dialog.remove()}
function photoPicker(parent,label,onSelect,{className='secondary',hiddenTrigger=false}={}){
 const group=add(parent,'div','','photo-picker');
 const trigger=add(group,'button',label,className);trigger.type='button';trigger.hidden=hiddenTrigger;trigger.setAttribute('aria-haspopup','dialog');
 const gallery=add(group,'input');gallery.type='file';gallery.accept='image/jpeg,image/png';gallery.hidden=true;gallery.className='photo-source-gallery';gallery.setAttribute('aria-label',label+' — галерея');
 const camera=add(group,'input');camera.type='file';camera.accept='image/*';camera.setAttribute('capture','environment');camera.hidden=true;camera.className='photo-source-camera';camera.setAttribute('aria-label',label+' — камера');
 const session=token,g=generation;
 const live=()=>session===token&&current(g)&&group.isConnected;
 for(const source of [gallery,camera])source.onchange=()=>{
  const file=source.files[0];source.value='';
  if(!file||!live()||trigger.disabled)return;
  onSelect(file);
 };
 function open(){
  if(!live()||trigger.disabled)return;
  closePhotoSource();
  const dialog=add(document.body,'dialog','','photo-source-dialog');photoSourceDialog=dialog;
  dialog.setAttribute('aria-label','Источник фотографии');
  add(dialog,'h2','Добавить фотографию');
  note(dialog,'Выберите источник');
  for(const [text,description,source,kind] of [['Сделать фото','Открыть камеру телефона',camera,'camera'],['Выбрать из галереи','Прикрепить готовое фото',gallery,'gallery']]){
   const b=add(dialog,'button','','photo-source-option');b.type='button';b.dataset.source=kind;
   add(b,'strong',text);add(b,'span',description,'muted');
   // The picker must open synchronously in the actual user gesture (iOS/Android).
   b.onclick=()=>{closePhotoSource();if(!live()||trigger.disabled)return;source.value='';source.click()};
  }
  const cancel=add(dialog,'button','Отмена','secondary');cancel.type='button';cancel.onclick=closePhotoSource;
  dialog.addEventListener('cancel',e=>{e.preventDefault();closePhotoSource()});
  dialog.showModal();
 }
 trigger.onclick=open;
 return {trigger,gallery,camera,open};
}
function note(parent,text){return add(parent,'p',text,'muted')}
function current(g){return g===generation&&!!me}
async function navigate(dest,{force=false,completion=null,archiveReturn=null}={}){if(!me||!['overview','profile','checks','reports','assign','corrections'].includes(dest))return;const session=token;const previous=active;if(dest==='assign'&&!me.can_assign||['corrections','overview'].includes(dest)&&me.mystery_guest||completedOnly&&dest==='checks'||auditOnly&&['assign','corrections'].includes(dest))return;if(active&&!force){if(active.finishing){message('Дождитесь подтверждения сохранения проверки.');return}if(photoPending(active)){message('Сначала завершите сохранение фотографий.');return}try{await saveDraft(active)}catch(e){if(!window.confirm(describe(e)+' Покинуть проверку без сохранения последних изменений?'))return}}if(!me||session!==token||active!==previous)return;if(active)clearTimeout(active.timer);active=null;$('navigation').hidden=false;page=dest;const g=++generation;message();for(const b of $('navigation').querySelectorAll('button')){if(b.dataset.page===dest||(b.dataset.page==='reports'&&['checks','assign'].includes(dest)))b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')}if(!(dest==='reports'&&mobileArchive()&&!completion))title({checks:'Проверки',assign:'Назначить проверку',reports:'Отчёты',corrections:'Задачи',overview:'Обзор',profile:'Профиль'}[dest],completion?'Проверка сохранена. Загружаем историю…':'Загрузка…');if(completion){message('Проверка завершена. Отчёт сохранён.','success');btn(card(),'Открыть сохранённый отчёт',()=>report(completion.id));window.scrollTo(0,0)}try{if(dest==='assign')await assignment(g);else if(dest==='corrections')await corrections(g);else if(dest==='overview')await overview(g);else if(dest==='profile')profilePage();else if(dest==='reports'&&mobileArchive())await archive(g,archiveReturn);else await checks(g,dest==='reports')}catch(e){if(current(g)){title('Не удалось загрузить раздел',describe(e));btn(card(),'Повторить',()=>navigate(dest,{force:true}))}}}
async function overview(g){const data=await api('checks');if(!current(g))return;title('Обзор',portal?'':'Рабочее пространство');if(portal)view.firstChild.nextSibling.hidden=true;const rows=data.checks;if(me.can_self_start===true){const entry=card();entry.classList.add('self-start-entry');if(portal){const b=btn(entry,'Начать проверку',()=>navigate('checks'));b.setAttribute('aria-label','Начать проверку');b.replaceChildren();const mark=add(b,'span','+','control-start-mark');mark.setAttribute('aria-hidden','true');const copy=add(b,'span','','control-entry-copy');add(copy,'b','Начать проверку');add(copy,'span','Ресторан и чек-лист','control-entry-caption')}else{add(entry,'h2','Новая проверка');note(entry,'Выберите ресторан и чек-лист для своего аудита.');btn(entry,'Начать аудит',()=>navigate('checks'))}}const filters=add(view,'details','','card mobile-compact-filters');add(filters,'summary','Период и ресторан');const period=select(filters,'Период',[[7,'7 дней'],[30,'30 дней'],[90,'90 дней']]);period.value='30';const restaurants=new Map(rows.map(c=>[String(c.restaurant_key),c.restaurant_name||c.restaurant_key]));const restaurant=select(filters,'Ресторан',[['','Все доступные рестораны'],...restaurants]);const metrics=card();metrics.classList.add('mobile-overview-results');const content=portal?add(metrics,'div'):metrics;
 if(portal){
  const summary=add(metrics,'div','','control-results-title');add(summary,'h2','Результаты');summary.append(filters);
  filters.className='control-results-filter';filters.querySelector('summary').textContent='Фильтры';period.setAttribute('aria-label','Период');restaurant.setAttribute('aria-label','Ресторан');
  const fields=add(filters,'div','','control-results-fields');for(const child of [...filters.children].slice(1,-1))fields.append(child);
  metrics.append(content);note(fields,'Период для завершённых проверок.');
 }
 function draw(){content.replaceChildren();const cutoff=Date.now()-Number(period.value)*86400000;const scoped=rows.filter(c=>!restaurant.value||String(c.restaurant_key)===restaurant.value);const done=scoped.filter(c=>c.completed_at&&new Date(c.completed_at).getTime()>=cutoff);const scores=done.filter(c=>c.score!==null&&c.score!==undefined&&Number.isFinite(Number(c.score))).map(c=>Number(c.score));const pending=scoped.filter(c=>!c.completed_at&&c.can_complete!==false);if(!portal)add(content,'h2','Результаты проверок');const grid=add(content,'div','','overview-metrics');const average=scores.length?scores.reduce((a,b)=>a+b,0)/scores.length:null;const averageText=average==null?'—':(portal?average.toLocaleString('ru-RU',{maximumFractionDigits:1,minimumFractionDigits:1}):average.toFixed(1))+'%';if(readonly)drawReadonlyStats(grid,average,averageText,done.length);else for(const [label,value] of [['Средняя оценка',averageText],['Завершено',done.length],['К выполнению',pending.length],['Просрочено',pending.filter(c=>c.due_at&&new Date(c.due_at).getTime()<Date.now()).length]]){const tile=add(grid,'div','','overview-metric');add(tile,'strong',String(value));note(tile,label)}const trend=add(content,'div','','overview-trend');if(!portal)add(trend,'h2','Последние 5 проверок');const recent=done.filter(c=>c.score!=null&&Number.isFinite(Number(c.score))).sort((a,b)=>new Date(b.completed_at)-new Date(a.completed_at)).slice(0,5).reverse();if(!recent.length)note(trend,portal?'За период нет оценок.':'Нет оценок за выбранный период.');else if(portal)add(trend,'h2','Последние проверки');for(const c of recent){const line=add(trend,'div','','overview-trend-row');note(line,dateText(c.completed_at)+' · '+(c.restaurant_name||c.restaurant_key));const meter=add(line,'progress');meter.max=100;meter.value=Math.max(0,Math.min(100,Number(c.score)));meter.setAttribute('aria-label','Оценка проверки');add(line,'strong',String(c.score)+'%')}const comparison=add(content,'div','','overview-comparison');add(comparison,'h2','Результаты ресторанов');for(const [key,name] of restaurants){if(restaurant.value&&restaurant.value!==key)continue;const values=done.filter(c=>String(c.restaurant_key)===key&&c.score!=null&&Number.isFinite(Number(c.score))).map(c=>Number(c.score));if(values.length){const line=add(comparison,'div','','row');note(line,name);const result=values.reduce((a,b)=>a+b,0)/values.length;add(line,'strong',(portal?result.toLocaleString('ru-RU',{maximumFractionDigits:1,minimumFractionDigits:1}):result.toFixed(1))+'%')}}if(portal)comparison.hidden=comparison.children.length<=1;else note(content,'Период применяется к завершённым проверкам; незавершённые показаны на текущий момент.')}period.addEventListener('change',draw);restaurant.addEventListener('change',draw);draw();const taskBox=card();if(portal)taskBox.classList.add('control-overview-tasks');if(readonly||auditOnly){
  add(taskBox,'h2','Проведённые проверки');btn(taskBox,'Все аудиты',()=>navigate('reports'),'secondary');
  if(readonlyLists?.some(group=>group.more))note(taskBox,'Обзор рассчитан по загруженным проверкам. Остальные доступны во вкладке «Аудиты».');
  return;
 }add(taskBox,'h2','Мои задачи');note(taskBox,'Загрузка…');async function drawTasks(){try{const data=await api('tasks');if(!current(g))return;const rows=data.tasks.filter(t=>t.assignee_id!=null&&String(t.assignee_id)===String(data.user_id));taskBox.replaceChildren();add(taskBox,'h2','Мои задачи');const grid=add(taskBox,'div','','overview-metrics');for(const [label,value] of [['Новые',rows.filter(t=>t.status==='new').length],['В работе',rows.filter(t=>t.status==='in_progress').length],['На проверке',rows.filter(t=>t.status==='review').length],['Просрочено',rows.filter(t=>['new','in_progress'].includes(t.status)&&t.due_at&&new Date(t.due_at).getTime()<Date.now()).length]]){const tile=add(grid,'div','','overview-metric');add(tile,'strong',String(value));note(tile,label)}if(!portal)btn(taskBox,'Открыть задачи',()=>navigate('corrections'),'secondary')}catch(e){if(!current(g))return;taskBox.replaceChildren();add(taskBox,'h2','Мои задачи');note(taskBox,'Не удалось загрузить задачи.');btn(taskBox,'Повторить',()=>drawTasks(),'secondary')}}drawTasks();if(!portal){const actions=card();btn(actions,'Мои проверки',()=>navigate('checks'),'secondary');btn(actions,'История аудитов',()=>navigate('reports'),'secondary');if(me.can_assign)btn(actions,'Назначить проверку',()=>navigate('assign'))}else if(me.can_assign){const block=add(view,'div','','control-overview-assign');btn(block,'Назначить проверку',()=>navigate('assign'),'secondary')}}
function drawReadonlyStats(grid,average,display,completed){
 grid.className='readonly-stats';
 const ring=add(grid,'div','','readonly-score-ring');
 ring.setAttribute('role','img');
 ring.setAttribute('aria-label','Средняя оценка: '+display);
 ring.style.setProperty('--score',String(average==null?0:Math.min(100,Math.max(0,average)))+'%');
 add(ring,'span',average==null?'—':Math.round(average)+'%').setAttribute('aria-hidden','true');
 const copy=add(grid,'div');
 add(copy,'strong','Средняя оценка');
 note(copy,'Завершено: '+completed);
}
function profilePage(){title('Профиль','Учётная запись');const box=card();box.classList.add('mobile-profile-card');if(guestEntry&&me.mystery_guest){const actions=add(box,'div','','row');btn(actions,'Перейти на портал',()=>location.assign('/'),'secondary');btn(actions,'Выйти',()=>$('logout').click(),'secondary');return}const name=me.mystery_guest?'Тайный гость':(me.full_name||'Рабочее место');const identity=add(box,'div','','mobile-profile-identity');const avatar=add(identity,'span',name.split(/\s+/).slice(0,2).map(x=>x[0]||'').join('').toUpperCase(),'mobile-profile-avatar');avatar.setAttribute('aria-hidden','true');const copy=add(identity,'div');add(copy,'h2',name);note(copy,me.mystery_guest?'Тайный гость':(me.position||'Пользователь CONTROL'));if(portalReturn){portalReturn.className='control-profile-portal-link';box.append(portalReturn)}const access=card();access.classList.add('mobile-profile-menu');add(access,'h2','Рабочие функции');if(readonly){note(access,'Обычные проверки сети · Только просмотр');btn(access,'История аудитов',()=>navigate('reports'),'secondary');return}btn(access,'Мои проверки',()=>navigate('checks'),'secondary');btn(access,'История аудитов',()=>navigate('reports'),'secondary');if(!me.mystery_guest)btn(access,'Задачи',()=>navigate('corrections'),'secondary');if(me.can_assign&&!me.mystery_guest)btn(access,'Назначить проверку',()=>navigate('assign'),'secondary');const info=card();add(info,'h2','Приложение');note(info,'Язык: русский');note(info,'WOKKER CONTROL · Mobile 5.0');const session=card();add(session,'h2','Сессия');btn(session,'Выйти',()=>$('logout').click(),'secondary')}
async function selfStartCatalog(g){
 const box=card();box.classList.add('self-start-catalog');const header=add(box,'div','','self-start-header');if(!portal)add(header,'span','НОВАЯ ПРОВЕРКА','self-start-kicker');add(header,'h2',portal?'Новая проверка':'Доступные аудиты');if(!portal)note(header,'Выберите ресторан и чек-лист.');
 const list=add(box,'div','','self-start-list');note(list,'Загрузка доступных чек-листов…');
 try{
  const catalog=await api('checks/self-catalog');if(!current(g)||!box.isConnected)return;
  list.replaceChildren();
  if(!catalog.restaurants.length){note(list,'Нет доступных ресторанов. Попросите администратора проверить назначение ресторана.');return}
  if(!catalog.templates.length){note(list,'Нет готовых чек-листов. Попросите администратора опубликовать чек-лист.');return}
  const restaurant=select(list,portal?'Ресторан':'01 · Ресторан',[...(catalog.restaurants.length>1?[['','Выберите ресторан']]:[]),...catalog.restaurants.map(r=>[r.key,r.name])]);restaurant.setAttribute('aria-label','Ресторан для аудита');if(!portal)note(list,'Доступно ресторанов: '+catalog.restaurants.length);add(list,'h3',portal?'Чек-лист':'02 · Выберите аудит','self-start-step');
  const templates=add(list,'div','','self-start-templates');let starting=false;
  for(const t of catalog.templates){
   const b=add(templates,'button','','self-start-template');b.type='button';
   const copy=add(b,'span','','self-start-copy');add(copy,'strong',t.title);add(copy,'span',t.question_count+' пунктов','muted');add(b,'span',portal?'Начать':'Начать →','self-start-arrow');
   b.setAttribute('aria-label','Начать аудит: '+t.title);
   b.onclick=()=>busy(b,async()=>{
    if(starting||!current(g))return;
    if(!restaurant.value){restaurant.focus();throw Error('Выберите ресторан.')}
    starting=true;restaurant.disabled=true;const buttons=[...templates.querySelectorAll('button')];buttons.forEach(x=>x.disabled=true);
    const session=token;let created=false;
    try{
     const result=await api('checks/self-start',{restaurant_key:restaurant.value,template_id:t.id,version:t.version});
     if(!current(g)||session!==token)return;
     created=true;await start(result.check);
    }catch(e){
     if(created&&session===token&&me&&!active&&generation===g+1){await navigate(page,{force:true});throw Error('Проверка сохранена. Откройте её в списке незавершённых.')}
     if(e.message==='template_changed'&&current(g)){await navigate(page,{force:true});throw Error('Чек-лист обновился. Выберите его повторно.')}
     throw e
    }finally{starting=false;restaurant.disabled=false;buttons.forEach(x=>x.disabled=false)}
   })
  }
 }catch(e){if(current(g)&&box.isConnected){list.replaceChildren();note(list,describe(e));btn(list,'Повторить',()=>navigate(page,{force:true}),'secondary')}}
}
// CONTROL mobile archive v2: separate read-only projection and native downloads.
let archiveState={kind:'all',restaurant:'',territory:'',from:'',to:''};
function mobileArchive(){return me?.mobile_archive===true&&!readonly}
function archiveSwitcher(parent,inArchive){
 if(!mobileArchive()||!(me.can_self_start===true||me.mystery_guest===true))return;
 const strip=add(parent,'div','','control-archive-switch');
 strip.setAttribute('role','group');strip.setAttribute('aria-label','Режим работы');
 const work=btn(strip,'В работе',()=>navigate('checks'),'');work.setAttribute('aria-pressed',String(!inArchive));
 const arc=btn(strip,'Архив',()=>navigate('reports'),'');arc.setAttribute('aria-pressed',String(inArchive));
}
const archiveKind=k=>k==='guest'?'Гостевой визит':'Операционное совершенствование';
const archiveScore=n=>n==null?'—':Number(n).toLocaleString('ru-RU',{maximumFractionDigits:2})+'%';
// Archive badges follow the displayed rounding, not the hidden precision.
const archiveCardScore=n=>{
 if(typeof n!=='number'&&(typeof n!=='string'||!n.trim()))return {text:'—',tier:'neutral'};
 const value=Number(n);if(!Number.isFinite(value)||value<0||value>100)return {text:'—',tier:'neutral'};
 const text=value.toLocaleString('ru-RU',{maximumFractionDigits:2,useGrouping:false});
 const shown=Number(text.replace(',','.'));
 return {text:text+'%',tier:shown>=90?'green':shown>=80?'yellow':shown>=70?'orange':'red'};
};
const archiveDate=v=>new Date(v).toLocaleDateString('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'long',year:'numeric'});
const archiveTime=v=>new Date(v).toLocaleTimeString('ru-RU',{timeZone:'Europe/Moscow',hour:'2-digit',minute:'2-digit'});
function archiveIcon(parent,name){
 const paths={filter:'M3 7h6m4 0h8M3 17h10m4 0h4',trash:'M4 7h16M8 7V4h8v3M6 7l1 14h10l1-14M10 10v7m4-7v7',
 download:'M12 3v11m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',arrow:'m9 6 6 6-6 6',camera:'M3 7h4l2-3h6l2 3h4v13H3z M16 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0z'};
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
 for(const [key,value] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':'1.8','stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'}))svg.setAttribute(key,value);
 const path=document.createElementNS('http://www.w3.org/2000/svg','path');path.setAttribute('d',paths[name]);svg.append(path);parent.prepend(svg);
}
function archiveFilter(directory,g,apply){
 if(!current(g))return;
 const saved={...archiveState};
 const dialog=add(view,'dialog','','control-archive-filter');
 dialog.setAttribute('aria-label','Фильтры');
 const head=add(dialog,'div','','control-archive-sheet-head');add(head,'h2','Фильтры');
 const close=btn(head,'×',()=>dialog.close(),'');close.setAttribute('aria-label','Закрыть');
 const territory=select(dialog,'Территория',[['','Вся территория'],...new Set(directory.map(x=>x.territory))].map(x=>Array.isArray(x)?x:[x,x]));
 territory.value=saved.territory;
 const restaurant=select(dialog,'Ресторан',[['','Все рестораны']]);
 function restOptions(value){
   restaurant.replaceChildren();
   for(const [key,name] of [['','Все рестораны'],...directory.filter(x=>!territory.value||x.territory===territory.value).map(x=>[x.key,x.name])]){
     const opt=add(restaurant,'option',name);opt.value=key;
   }
   restaurant.value=Array.from(restaurant.options).some(o=>o.value===value)?value:'';
 }
 restOptions(saved.restaurant);territory.addEventListener('change',()=>restOptions(''));
 const dates=add(dialog,'div','','control-archive-dates');
 const from=input(dates,'С даты','date'),to=input(dates,'По дату','date');
 from.value=saved.from;to.value=saved.to;
 const issue=note(dialog,'');issue.setAttribute('role','alert');
 btn(dialog,'Показать',async()=>{
   if(from.value&&to.value&&from.value>to.value){issue.textContent='Начальная дата позже конечной.';return}
   dialog.close();if(current(g))apply({territory:territory.value,restaurant:restaurant.value,from:from.value,to:to.value});
 });
 btn(dialog,'Сбросить фильтры',async()=>{
   dialog.close();if(current(g))apply({restaurant:'',territory:'',from:'',to:''});
 },'secondary');
 dialog.addEventListener('close',()=>dialog.remove(),{once:true});dialog.showModal();
}
async function archive(g,restore=null){
 if(!current(g))return;
 const session=token;
 title('','');view.replaceChildren();view.classList.add('control-archive-view');
 archiveSwitcher(view,true);
 const h=add(view,'div','','control-archive-toolbar');
 note(h,me.mobile_archive_network?'Завершённые визиты всей сети':'Завершённые визиты ресторана');
 let directory=restore?.directory||[],rows=restore?.rows||[],offset=restore?.offset||0,more=restore?.more===true;
 let request=0,stale=false,hasData=!!restore,loading=false;
 const live=()=>current(g)&&session===token&&list.isConnected;
 const filter=btn(h,'Фильтры',()=>archiveFilter(directory,g,apply),'control-archive-filter-btn');
 filter.setAttribute('aria-haspopup','dialog');archiveIcon(filter,'filter');
 const filterLabel=filter.lastChild; // SVG is prepended, text stays in place.
 const tabs=add(view,'div','','control-archive-tabs');tabs.setAttribute('role','group');tabs.setAttribute('aria-label','Вид проверки');
 const buttons=[];
 for(const [kind,text] of [['all','Все'],['guest','Гостевые'],['op','Операционные']]){
   const b=btn(tabs,text,()=>apply({kind}),'');buttons.push([kind,b]);
 }
 const filters=add(view,'div','','control-archive-applied');
 const summary=add(filters,'span','');
 btn(filters,'Очистить',()=>apply({territory:'',restaurant:'',from:'',to:''}),'');
 const progress=add(view,'div','','control-archive-progress');
 progress.setAttribute('role','status');progress.setAttribute('aria-live','polite');
 const progressText=add(progress,'span','');
 const retry=btn(progress,'Повторить',()=>{void refresh()},'');retry.hidden=true;
 const list=add(view,'div','','control-archive-list');
 function syncFilters(){
   const count=Object.entries(archiveState).filter(([k,v])=>k!=='kind'&&v).length;
   filterLabel.textContent='Фильтры'+(count?' · '+count:'');
   filter.disabled=!directory.length;
   for(const [kind,b] of buttons)b.setAttribute('aria-pressed',String(kind===archiveState.kind));
   filters.hidden=!count;
   const restaurant=directory.find(r=>r.key===archiveState.restaurant);
   summary.textContent=[archiveState.territory,restaurant?.name,archiveState.from,archiveState.to].filter(Boolean).join(' · ');
 }
 function status(text='',pending=false,failed=false){
   progressText.textContent=text;progress.dataset.pending=String(pending);retry.hidden=!failed;
   list.setAttribute('aria-busy',String(pending));
   list.dataset.stale=String(stale);
   for(const b of list.querySelectorAll('button'))b.disabled=stale;
 }
 function snapshot(){return {directory:directory.slice(),rows:rows.slice(),offset,more,scroll:window.scrollY,focus:document.activeElement?.dataset.archiveId}}
 function draw(animate=false){
  const scrollY=window.scrollY;
  const focused=document.activeElement?.dataset.archiveId;
  list.replaceChildren();let last='';
  if(!rows.length&&hasData)note(list,'По этим фильтрам проверок нет.');
  if(rows.length)note(list,'Сначала новые');
  for(const row of rows){
   const day=archiveDate(row.completed_at);
   if(day!==last){add(list,'div',day,'control-archive-date');last=day}
   const b=btn(list,'',()=>archiveDetail(row.id,snapshot()),'control-archive-entry');
   b.dataset.archiveId=String(row.id);b.setAttribute('aria-label','Открыть отчёт: '+row.restaurant_name);
   const copy=add(b,'span','','control-archive-copy');add(copy,'strong',row.restaurant_name);
   add(copy,'span',archiveKind(row.kind),'control-archive-kind '+row.kind);
   const score=archiveCardScore(row.score);
   add(b,'span',score.text,'control-archive-score').dataset.tier=score.tier;
   const arrow=add(b,'span','','control-archive-arrow');archiveIcon(arrow,'arrow');
  }
  if(more&&offset<=10000)btn(list,'Показать ещё',async()=>{
    if(loading||stale||!live())return;loading=true;
    const seq=request,selected={...archiveState};
    try{const next=await api('checks/archive/list',{...selected,offset},15000);
      if(!live()||seq!==request)return;offset+=next.items.length;rows=[...rows,...next.items.filter(r=>!rows.some(x=>x.id===r.id))];more=next.more&&next.items.length>0;draw();
    }catch(e){if(live()&&seq===request){if(e.status===401||e.status===403){rows=[];directory=[];hasData=false;more=false;draw();syncFilters()}status(describe(e),false,true)}}
    finally{if(seq===request)loading=false}
  },'secondary');
  if(animate&&typeof list.animate==='function'&&!window.matchMedia('(prefers-reduced-motion: reduce)').matches)
   list.animate([{opacity:0.65,transform:'translateY(3px)'},{opacity:1,transform:'none'}],{duration:170,easing:'ease-out'});
  if(focused)Array.from(list.querySelectorAll('[data-archive-id]')).find(x=>x.dataset.archiveId===focused)?.focus({preventScroll:true});
  if(window.scrollY!==scrollY)window.scrollTo(0,scrollY);
 }
 function apply(patch){
   if(!live())return;
   archiveState={...archiveState,...patch};
   syncFilters();void refresh();
 }
 async function refresh(){
   const seq=++request, selected={...archiveState};
   loading=false;stale=hasData;
   status(stale?'Обновляем список · показаны прежние результаты':'Загружаем отчёты…',true);
   try{
     const data=await api('checks/archive/list',{...selected,offset:0},15000);
     if(!live()||seq!==request)return;
     directory=data.restaurants;rows=data.items.slice();offset=rows.length;more=data.more===true;
     hasData=true;stale=false;syncFilters();draw(true);status();
   }catch(e){
     if(!live()||seq!==request)return;
     if(e.status===401||e.status===403){rows=[];directory=[];hasData=false;more=false;stale=false;draw();syncFilters()}
     status((hasData?'Не удалось обновить · показаны прежние результаты. ':'')+describe(e),false,true);
   }
 }
 syncFilters();
 if(restore){draw();status();Array.from(list.querySelectorAll('[data-archive-id]')).find(x=>x.dataset.archiveId===restore.focus)?.focus({preventScroll:true});window.scrollTo(0,restore.scroll||0)}
 else await refresh();
}
async function archiveDownloadFile(id,g,session,sourceAllowed,live){
 if(!live()||!current(g)||session!==token)return null;
 id=String(id);if(!/^[1-9][0-9]{0,18}$/.test(id)||BigInt(id)>=(1n<<63n))throw Error('Некорректный номер отчёта.');
 if(portal?!/^[a-f0-9]{32}$/.test(portalContext):!session||session.length<32)throw Error('Сессия завершена. Войдите повторно.');
 const endpoint=sourceAllowed?'/api/control/checks/operational/download':'/api/control/checks/archive/download';
 const body=new URLSearchParams({id,kind:portal?'control-mobile':'mobile',session_hint:portal?portalContext:session.slice(-16)});
 const response=await fetch(endpoint,{method:'POST',body,credentials:'same-origin',cache:'no-store',redirect:'error'});
 if(!live())return null;
 if(!response.ok)throw Error(response.status===401||response.status===403?'Доступ запрещён. Войдите повторно.':response.status===404?'Отчёт недоступен.':response.status===413?'Отчёт превышает допустимый объём.':'Не удалось сформировать PDF.');
 const disposition=response.headers.get('Content-Disposition')||'';
 if(!/^attachment(?:;|$)/i.test(disposition)||!/^application\/pdf(?:;|$)/i.test(response.headers.get('Content-Type')||''))throw Error('Сервер не вернул файл PDF.');
 const blob=await response.blob();if(!live())return null;
 if(await blob.slice(0,5).text()!=='%PDF-')throw Error('Сервер вернул повреждённый PDF.');
 if(!live())return null;
 let filename=(sourceAllowed?'WOKKER-Report-':'WOKKER-Control-')+id+'.pdf';
 const valid=name=>typeof name==='string'&&name.length<=240&&!/[\\/\x00-\x1f\x7f]/.test(name)&&/\.pdf$/i.test(name);
 try{
   const encoded=/filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1];
   const plain=/filename="([^"]+)"/i.exec(disposition)?.[1];
   const proposed=encoded?decodeURIComponent(encoded):plain;
   if(valid(proposed))filename=proposed;
 }catch{}
 return new File([blob],filename,{type:'application/pdf'});
}
// The server exposes fixed result enums only. Do not render arbitrary values
// received from storage as labels or numeric identifiers.
const archiveItemStatus={passed:'Соответствует',failed:'Нарушение',excluded:'Не применимо',evidence:'Подтверждение',unanswered:'Без ответа',unknown:'Нет оценки'};
const archiveStatusIcon={passed:'✓',failed:'✕',excluded:'–',evidence:'•',unanswered:'?',unknown:'?'};
const archiveEnum=(map,key)=>typeof key==='string'&&Object.prototype.hasOwnProperty.call(map,key)?map[key]:'';
// An archive projection never contains raw titles or pictures. Only a separate
// successful existing report read of the same, independently authorized audit
// can supply this optional detail. Never use an unsafe rounded numeric ID.
async function archiveOriginalDetails(r,g,session){
 const id=Number(r.id);
 if(r.source_pdf_available!==true||!Number.isSafeInteger(id)||id<1||String(id)!==String(r.id))return null;
 try{
   const {report}=await api('checks/report',{id});
   if(!current(g)||session!==token||!report||String(report.id)!==String(r.id)||
      report.restaurant_name!==r.restaurant_name||
      !Number.isFinite(Date.parse(report.completed_at))||Date.parse(report.completed_at)!==Date.parse(r.completed_at)||
      report.privacy_pending!==false||report.review_required!==false||!Array.isArray(report.sections))return null;
   // Validate against the already received safe projection before mapping items.
   if(report.sections.length!==r.sections.length||r.sections.some((section,i)=>!Array.isArray(report.sections[i]?.items)||report.sections[i].items.length!==section.items?.length))return null;
   return report;
 }catch{return null}
}
function archivePhotoPreview(parent,id,pid,g,session){
 if(typeof pid!=='string'||!/^[1-9][0-9]{0,18}$/.test(pid)||BigInt(pid)>=(1n<<63n))return;
 const box=add(parent,'div','','control-archive-photo');
 const live=()=>current(g)&&session===token&&box.isConnected;
 const b=btn(box,'Показать фото',async()=>{
   if(!live())return;
   const response=await fetch('/api/control/checks/report/photo',{method:'POST',
     headers:{'Content-Type':'application/json',...(portal?portalHeaders:{Authorization:'Bearer '+session,'X-Control-Session':'mobile'})},
     body:JSON.stringify({id,photo_id:pid}),credentials:'same-origin',cache:'no-store',redirect:'error'});
   if(!response.ok||!live())throw Error('Фото недоступно.');
   const blob=await response.blob();if(!live())return;
   if(!['image/jpeg','image/png'].includes(blob.type)||blob.size>5*1024*1024)throw Error('Формат фотографии не поддерживается.');
   const src=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('Не удалось прочитать фото.'));reader.readAsDataURL(blob)});
   if(!live())return;
   const image=add(box,'img','','control-archive-photo-thumb');image.alt='Фото пункта проверки';image.src=src;
   try{await image.decode()}catch{image.remove();throw Error('Не удалось открыть фото.')}
   if(live())b.hidden=true;
 },'secondary control-archive-photo-button');
}
function archiveItemList(parent,section,open,originalSection,id,g,session){
 if(!Array.isArray(section.items)||!section.items.length)return;
 const items=add(parent,'details','','control-archive-items');items.open=open;
 add(items,'summary','Пункты · '+section.items.length);
 for(const item of section.items){
   if(!Number.isInteger(item.number)||item.number<1||item.number>500)continue;
   const box=add(items,'div','','control-archive-item');
   const candidate=originalSection?.items?.[item.number-1];
   const original=candidate&&candidate.type===item.kind&&candidate.status===item.status?candidate:null;
   add(box,'strong',typeof original?.text==='string'&&original.text.trim()&&original.text.length<=4000?original.text:'Пункт '+section.number+'.'+item.number,'control-archive-item-title');
   const status=archiveEnum(archiveItemStatus,item.status)?item.status:'unknown';
   const mark=add(box,'span','','control-archive-item-status');mark.dataset.status=status;
   add(mark,'span',archiveStatusIcon[status],'control-archive-status-icon').setAttribute('aria-hidden','true');
   add(mark,'span',archiveItemStatus[status],'control-archive-status-label');
   if(original&&Array.isArray(original.photo_ids)&&original.photo_ids.length<=200){
     const gallery=add(box,'div','','control-archive-item-photos');
     for(const pid of original.photo_ids)archivePhotoPreview(gallery,id,pid,g,session);
   }
 }
}
async function archiveDetail(id,archiveReturn=null){
 const g=++generation,session=token;
 let r;try{({report:r}=await api('checks/archive/detail',{id:String(id)},15000))}catch(e){if(current(g)&&session===token&&archiveReturn){await navigate('reports',{force:true,archiveReturn:e.status===401||e.status===403?null:archiveReturn});message(describe(e));return}throw e}
 if(!current(g)||session!==token)return;
 title('','');view.replaceChildren();view.classList.add('control-archive-view');
 btn(view,'‹ Назад',()=>navigate('reports',{force:true,archiveReturn}),'control-archive-back');
 const top=add(view,'article','','control-archive-detail');
 add(top,'span',archiveKind(r.kind),'control-archive-kind '+r.kind);
 const line=add(top,'div','','control-archive-detail-title');
 add(line,'h2',r.restaurant_name);add(line,'span',archiveScore(r.score),'control-archive-score'+(r.score!=null&&r.score<90?' mid':''));
 const info=add(top,'div','','control-archive-info');
 for(const [label,value] of [['Дата проверки',archiveDate(r.completed_at)+' · '+archiveTime(r.completed_at)],['Проверку провёл',r.author||'Скрыто']]){
   const row=add(info,'div');add(row,'span',label);add(row,'strong',value);
 }
 const sourceAllowed=r.source_pdf_available===true;
 const live=()=>current(g)&&session===token&&top.isConnected;
 let prepared=null,preparing=false;
 const dl=btn(top,'Скачать аудит',async()=>{
   if(!live()||preparing)return;
   try{
     if(!prepared){
       preparing=true;dl.disabled=true;notice.textContent='Готовим файл PDF…';
       prepared=await archiveDownloadFile(r.id,g,session,sourceAllowed,live);
       if(!live()||!prepared)return;
     }
     if(!live())return;
     window.ControlReport.downloadFile(prepared);
     notice.textContent='PDF передан браузеру для скачивания. Если файл не сохранился, нажмите ещё раз.';
     share.hidden=!window.ControlReport.fileShareSupported(prepared);
   }catch(e){if(live())notice.textContent=e.message||'Не удалось скачать PDF.'}
   finally{preparing=false;if(live())dl.disabled=false}
 },'primary control-archive-download');archiveIcon(dl,'download');
 const notice=add(top,'p','','control-archive-download-note');notice.setAttribute('role','status');
 const share=btn(top,'Сохранить в «Файлы»',async()=>{
   if(!live()||!prepared||!window.ControlReport.fileShareSupported(prepared))return;
   try{await navigator.share({files:[prepared]})}catch(e){if(live()&&e.name!=='AbortError')notice.textContent='Не удалось открыть «Файлы». Повторите скачивание.'}
 },'control-archive-files-fallback');share.hidden=true;
 let originalReport=null;
 if(r.sections.length){
  originalReport=await archiveOriginalDetails(r,g,session);if(!live())return;
  const sections=add(view,'article','','control-archive-detail');
  add(sections,'h2','Результаты по разделам');
  r.sections.forEach((section,index)=>{
   const line=add(sections,'div','','control-archive-section');const originalSection=originalReport?.sections?.[index];add(line,'span',typeof originalSection?.title==='string'&&originalSection.title.trim()&&originalSection.title.length<=4000?originalSection.title:'Раздел '+section.number);add(line,'strong',archiveScore(section.score));
   const track=add(sections,'progress');track.max=100;track.value=section.score??0;
   track.setAttribute('aria-label','Раздел '+section.number+' · '+archiveScore(section.score));
   archiveItemList(sections,section,index===0,originalSection,Number(r.id),g,session);
  });
 }
 if(r.items_available!==true)note(view,'Детальные пункты недоступны для этой версии. Показана сохранённая оценка.');
 if(!originalReport)note(view,'Без подтверждённого доступа к исходному отчёту названия и фотографии скрыты.');window.scrollTo(0,0);
}
async function checks(g,reports){if(reports&&mobileArchive())return archive(g);const data=await api('checks');if(!current(g))return;title(reports?'Аудиты':'Мои проверки',reports?'История проведённых':'Откройте проверку, чтобы начать или продолжить');if(portal&&reports)view.children[1].hidden=true;if(!reports&&mobileArchive()){view.querySelector('h1')?.remove();archiveSwitcher(view,false);const strip=view.querySelector('.control-archive-switch');if(strip)view.prepend(strip);}if(me.can_self_start===true){if(reports){if(!portal)void selfStartCatalog(g)}else{await selfStartCatalog(g);if(!current(g))return}}let rows=data.checks.filter(c=>reports?(!!c.completed_at||c.can_complete!==false):!c.completed_at&&c.can_complete!==false);if(!reports&&rows.length)add(view,'p',rows.length+(reports?' завершено':' к выполнению'),'check-count');if(!reports&&!rows.length){note(card(),me.can_self_start?'Нет незавершённых проверок.':'Нет назначенных проверок.');return}if(reports){view.classList.add('audit-history-view');const toolbar=add(view,'div','','audit-history-tools');const toggle=btn(toolbar,'Фильтры',()=>{filters.hidden=!filters.hidden;toggle.setAttribute('aria-expanded',String(!filters.hidden))},'secondary');toggle.setAttribute('aria-expanded','false');if(me.can_assign)btn(toolbar,'Назначить',()=>navigate('assign'),'secondary');let mode='all';const tabs=add(view,'div','','row audit-sections');const tabButtons=[];for(const [key,label,count] of [['all','Все',rows.length],['ready','Готовы',rows.filter(c=>c.completed_at).length],['pending','В процессе',rows.filter(c=>!c.completed_at).length]].filter(([key])=>!completedOnly||key!=='pending')){const button=btn(tabs,label+' '+count,()=>{mode=key;for(const [k,b] of tabButtons)b.setAttribute('aria-pressed',String(k===mode));draw()},'');button.setAttribute('aria-pressed',String(key===mode));tabButtons.push([key,button])}const filters=add(view,'div','','card audit-history-filters');filters.hidden=true;const restaurant=select(filters,'Ресторан',[['','Все доступные рестораны'],...new Map(rows.map(c=>[String(c.restaurant_key),c.restaurant_name||c.restaurant_key]))]);const search=input(filters,'Поиск','search');const results=add(view,'div');function draw(){results.replaceChildren();const query=search.value.trim().toLocaleLowerCase('ru');const filtered=rows.filter(c=>(mode==='all'||(mode==='ready'?!!c.completed_at:!c.completed_at))&&(!restaurant.value||String(c.restaurant_key)===restaurant.value)&&(!query||[c.definition.title,c.restaurant_name,c.restaurant_key].some(v=>String(v||'').toLocaleLowerCase('ru').includes(query)))).sort((a,b)=>new Date(b.completed_at||b.due_at||0)-new Date(a.completed_at||a.due_at||0));if(!filtered.length){note(results,'Нет подходящих аудитов.');return}const groups=new Map();for(const c of filtered){const day=c.completed_at?new Date(c.completed_at).toLocaleDateString('ru-RU',{timeZone:'Europe/Moscow'}):'В процессе';if(!groups.has(day))groups.set(day,[]);groups.get(day).push(c)}for(const [day,items] of groups){const heading=add(results,'div','','audit-date row');add(heading,'strong',day);add(heading,'span',String(items.length));const list=add(results,'div','','audit-history');for(const c of items){const wrapper=add(list,'div','','audit-history-entry');const b=add(wrapper,readonly&&!c.completed_at?'div':'button','','audit-history-row');if(b.tagName==='BUTTON')b.type='button';if(!readonly||c.completed_at)b.addEventListener('click',()=>busy(b,()=>c.completed_at?report(c.id):start(c)));add(b,'span',c.score==null?(portal?'':'—'):(portal?String(c.score)+'%':String(c.score)),'audit-history-score');const copy=add(b,'span','','audit-history-copy');add(copy,'strong',c.definition.title);const meta=add(copy,'span','','audit-history-meta');badge(meta,c.completed_at?'Отчёт готов':c.report_state==='rework'?'На доработке':'В процессе',c.completed_at?'good':'scheduled');add(meta,'span',c.restaurant_name||c.restaurant_key);if(portal&&!c.completed_at)b.classList.add('audit-history-active');if(!portal)add(b,'span','›','audit-history-arrow');if(readonly||!c.completed_at||auditOnly&&!detailedIds.has(String(c.id)))continue;const pdf=btn(wrapper,'PDF',()=>{const session=token;(portal?ControlReport.downloadPortal(c.id,portalContext,()=>current(g)&&session===token&&wrapper.isConnected):ControlReport.downloadNative(c.id,session,'mobile',()=>current(g)&&session===token&&wrapper.isConnected))},'audit-history-pdf');pdf.setAttribute('aria-label','Скачать PDF: '+c.definition.title)}}}restaurant.addEventListener('change',draw);search.addEventListener('input',draw);draw();
 if((readonly||sharedReports)&&readonlyLists?.some(group=>group.more&&group.offset<=10000))btn(view,'Показать ещё',async()=>{
   await readonlyMore();if(current(g))await navigate('reports',{force:true});
 },'secondary');
 return}for(const c of rows){const box=card();box.classList.add('check-card');const row=add(box,'div','','row check-card-top');note(row,c.restaurant_name||c.restaurant_key);badge(row,reports?'Завершена':new Date(c.due_at)<new Date()?'Просрочена':'Назначена',reports?'good':new Date(c.due_at)<new Date()?'bad':'scheduled');add(box,'h2',c.definition.title);if(c.rework_reason)note(box,'Возврат: '+c.rework_reason);const count=c.definition.sections.reduce((sum,s)=>sum+s.questions.length,0);note(box,dateText(reports?c.completed_at:c.due_at)+' · '+count+' пунктов');if(reports){add(box,'div',c.score===null?'Без оценки':c.score+'%','score');btn(box,'Открыть отчёт',()=>report(c.id))}else btn(box,'Начать проверку',()=>start(c))}}
function supported(q){if(q.type==='yes_no_na')return true;if(['number','temperature'].includes(q.type))return validNumber(q.lower)&&validNumber(q.upper)&&Number(q.lower)<=Number(q.upper);return ['text','photo'].includes(q.type)&&q.weight===0&&!q.critical&&!q.create_task}
function validNumber(v){return (typeof v==='string'||typeof v==='number')&&/^[-+]?\d+(?:\.\d{1,4})?$/.test(String(v))&&Math.abs(Number(v))<=1000000}
function valueOf(d,key){return d.answers[key]?.value}
function setAnswer(d,key,value){if(value===null||value==='')delete d.answers[key];else d.answers[key]={value,comment:d.comments[key]||''};changed(d)}
function draftStatus(d,text){if(active===d){const x=$('draftStatus');if(x)x.textContent=text}}
function changed(d){d.change++;draftStatus(d,'Сохранение…');clearTimeout(d.timer);d.timer=setTimeout(()=>saveDraft(d).catch(e=>{if(active===d)draftStatus(d,describe(e))}),1000)}
// JSONB may return keys in a different order than the submitted JSON.
function canonical(value){if(Array.isArray(value))return value.map(canonical);if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])]));return value}
function equalJSON(a,b){return JSON.stringify(canonical(a))===JSON.stringify(canonical(b))}
async function recoverUncertainSave(d){
 const attempt=d.uncertainSave;if(!attempt)return;
 const remote=await api('checks/draft',{id:d.check.id},10000);if(active!==d)throw Error('stale');
 if(remote.revision===attempt.revision){d.uncertainSave=null;return}
 if(remote.revision===attempt.revision+1&&equalJSON(remote.draft,attempt.snapshot)&&equalJSON([...remote.photo_keys].sort(),attempt.photos)){
  d.revision=remote.revision;d.saved=attempt.version;d.uncertainSave=null;return
 }
 d.conflict=true;throw Error('draft_conflict')
}
async function saveDraft(d){
 clearTimeout(d.timer);
 if(active!==d)throw Error('stale');
 if(d.conflict)throw Error('draft_conflict');
 if(d.uncertainPhoto)throw Error('Сначала повторите загрузку фотографии.');
 if(d.operation)await d.operation;
 if(active!==d)throw Error('stale');
 while(d.saving){await d.saving;if(active!==d)throw Error('stale');if(d.conflict)throw Error('draft_conflict');if(d.saved===d.change&&!d.uncertainSave)return;}
 if(d.saved===d.change)return;
 if(!navigator.onLine){draftStatus(d,'Нет сети. Изменения ожидают сохранения.');throw Error('Нет интернета. Не закрывайте приложение.');}
 const promise=(async()=>{try{
  await recoverUncertainSave(d);
  const version=d.change,snapshot=JSON.parse(JSON.stringify({answers:d.answers,comments:d.comments,index:d.index}));
  if(d.saved===version){draftStatus(d,d.saved===d.change?'Черновик сохранён':'Сохранение…');return}
  const attempt={revision:d.revision,version,snapshot,photos:Object.keys(d.photos).filter(k=>d.photos[k]).sort()};
  let result;
  try{result=await api('checks/draft/save',{id:d.check.id,revision:attempt.revision,draft:snapshot},15000)}
  catch(e){if(e.uncertain)d.uncertainSave=attempt;
   throw e}
  d.uncertainSave=null;d.revision=result.revision;d.saved=version;draftStatus(d,d.saved===d.change?'Черновик сохранён':'Сохранение…')
 }catch(e){if(e.message==='draft_conflict')d.conflict=true;draftStatus(d,describe(e));throw e}})();
 d.saving=promise;try{await promise}finally{d.saving=null}
 if(d.saved!==d.change)return saveDraft(d)
}
async function start(c){if(c.definition.sections.some(s=>s.questions.some(q=>!supported(q)))){message('Этот шаблон пока невозможно пройти. Обратитесь к администратору.');return}
 const g=++generation,result=await api('checks/draft',{id:c.id});if(!current(g))return;
 const draft=result.draft||{answers:{},comments:{},index:0};const photos=Object.fromEntries(result.photo_keys.map(k=>[k,true]));
 active={check:c,retainedReceipt:result.retained_receipt===true,receiptKey:result.receipt_key||null,receiptOperation:null,receiptIssue:'',finishing:false,questions:c.definition.sections.flatMap((s,i)=>s.questions.map((q,j)=>({q,key:i+':'+j,section:s.title}))),answers:draft.answers,comments:draft.comments,photos,photoMeta:result.photos||[],index:draft.index,revision:result.revision,change:0,saved:0,timer:null,saving:null,operation:null,conflict:false,uncertainSave:null};
 // A successful photo upload can outlive a network interruption before the next draft save.
 for(const item of active.questions)if(item.q.type==='photo'&&photos[item.key]&&!active.answers[item.key])setAnswer(active,item.key,'photo');
 renderQuestion()
}
function provisionalAuditScore(d){let earned=0,possible=0,violations=0;for(const {q,key} of d.questions){const value=valueOf(d,key);let passed;if(q.type==='yes_no_na'){if(!['yes','no'].includes(value))continue;passed=value==='yes'}else if(['number','temperature'].includes(q.type)){if(!validNumber(value))continue;passed=Number(value)>=Number(q.lower)&&Number(value)<=Number(q.upper)}else continue;const weight=Number(q.weight);if(!Number.isFinite(weight)||weight<0)continue;possible+=weight;if(passed)earned+=weight;else violations++}return {score:possible?(100*earned/possible).toFixed(2)+'%':'—',violations}}
const DRAFT_GALLERY_BATCH=12;
const draftPhotoCells=new WeakMap();
const localDraftPhotos=new WeakMap();
let pendingThumbnails=0;
const thumbnailQueue=[];
function runThumbnailQueue(){
 while(pendingThumbnails<3&&thumbnailQueue.length){
  const job=thumbnailQueue.shift();pendingThumbnails++;
  void job.run().then(job.resolve,job.reject).finally(()=>{pendingThumbnails--;runThumbnailQueue()})
 }
}
function queueThumbnail(run){return new Promise((resolve,reject)=>{thumbnailQueue.push({run,resolve,reject});runThumbnailQueue()})}
function releaseDraftPhoto(target){
 const url=target.dataset.url;if(!url)return;
 URL.revokeObjectURL(url);draftPhotoUrls.delete(url);delete target.dataset.url
}
function showLocalDraftPhoto(target,file,label){
 const img=add(target,'img','','audit-photo-local');img.alt='Выбранная фотография';
 const url=URL.createObjectURL(file);draftPhotoUrls.add(url);target.dataset.url=url;img.src=url;
 img.addEventListener('error',()=>{if(img.isConnected){releaseDraftPhoto(target);img.remove()}},{once:true});
 if(label)note(target,label).classList.add('audit-photo-local-label');
}
function renderDraftGallery(d,key,target,actions,limit){
 const photos=d.photoMeta.filter(p=>p.question_key===key).sort((a,b)=>a.gallery_slot-b.gallery_slot).slice(0,limit);
 const cells=new Map(Array.from(target.children,cell=>[draftPhotoCells.get(cell),cell]));
 for(const [meta,cell] of cells)if(!photos.includes(meta)){cell.querySelector('dialog[open]')?.close();releaseDraftPhoto(cell.querySelector('.audit-photo-body'));cell.remove();cells.delete(meta)}
 photos.forEach((meta,index)=>{
  let cell=cells.get(meta);
  if(!cell){cell=document.createElement('div');cell.className='audit-photo-cell';draftPhotoCells.set(cell,meta)}
  if(target.children[index]!==cell)target.insertBefore(cell,target.children[index]||null);
  if(!cells.has(meta)){
    const body=add(cell,'div','','audit-photo-body');
    const requestRemove=meta.can_delete===true?renderDraftDelete(d,cell,meta,actions):null;
    void renderDraftPhoto(d,body,meta,actions,requestRemove)
   }
 });
}
async function draftPhotoBlob(d,meta,session,thumbnail,signal){
 const response=await fetch('/api/control/checks/draft/photo',{method:'POST',headers:{'Content-Type':'application/json',...(portal?portalHeaders:{Authorization:'Bearer '+session})},body:JSON.stringify({id:d.check.id,photo_id:String(meta.id),thumbnail}),cache:'no-store',signal});
 if(!response.ok)throw Error('Не удалось открыть фото.');
 const blob=await response.blob();if(!['image/jpeg','image/png'].includes(blob.type))throw Error('Некорректное изображение.');
 return blob
}
function renderDraftDelete(d,cell,meta,actions){
 const confirmation=add(cell,'dialog','','audit-delete-dialog');
 confirmation.setAttribute('aria-label','Удалить фотографию?');
 add(confirmation,'h2','Удалить фотографию?');
 note(confirmation,'Будет удалено только выбранное фото. Остальные ответы и фотографии сохранятся.');
 const status=note(confirmation,'');status.setAttribute('role','status');
 let removing=false;
 const actionsRow=add(confirmation,'div','','audit-delete-actions');const cancel=btn(actionsRow,'Отмена',()=>confirmation.close(),'secondary');
 btn(actionsRow,'Удалить фото',async()=>{
  if(removing)return;
  removing=true;cancel.disabled=true;status.textContent='Удаляем…';
  try{await actions.remove(meta);if(confirmation.open)confirmation.close()}
  catch(e){status.textContent=d.conflict?'Результат не подтверждён. Закройте окно и откройте проверку заново.':describe(e)}
  finally{removing=false;cancel.disabled=false}
 },'primary');
 confirmation.addEventListener('cancel',e=>{if(removing)e.preventDefault()});
 function requestRemove(){
  if(active!==d||photoPending(d)||d.finishing)throw Error('Сначала завершите сохранение фотографий.');
  if(d.conflict)throw Error('draft_conflict');
  status.textContent='';confirmation.showModal();
 }
 const tools=add(cell,'div','','audit-photo-tools');add(tools,'span','Фото '+(meta.gallery_slot+1));
 const trigger=btn(tools,'',requestRemove,'audit-photo-delete');archiveIcon(trigger,'trash');
 trigger.setAttribute('aria-label','Удалить фото '+(meta.gallery_slot+1));trigger.title='Удалить фото';
 return requestRemove
}
async function renderDraftPhoto(d,target,meta,actions,requestRemove){
 releaseDraftPhoto(target);
 target.replaceChildren();if(!meta)return;
 const local=localDraftPhotos.get(meta);
 if(local)showLocalDraftPhoto(target,local,'');
 const loading=note(target,local?'Проверяем сохранённое фото…':'Загрузка миниатюры…');const session=token;
 try{
  const blob=await queueThumbnail(async()=>{
   if(active!==d||session!==token||!loading.isConnected)return null;
   const request=new AbortController();const timer=setTimeout(()=>request.abort(),15000);
   try{return await draftPhotoBlob(d,meta,session,true,request.signal)}finally{clearTimeout(timer)}
  });
  if(!blob||active!==d||session!==token||!loading.isConnected)return;
  const url=URL.createObjectURL(blob);draftPhotoUrls.add(url);
  const img=new Image();img.alt='';img.src=url;
  try{await img.decode()}catch(e){URL.revokeObjectURL(url);draftPhotoUrls.delete(url);throw e}
  if(active!==d||session!==token||!loading.isConnected){URL.revokeObjectURL(url);draftPhotoUrls.delete(url);return}
  releaseDraftPhoto(target);target.dataset.url=url;localDraftPhotos.delete(meta);
  target.replaceChildren();
  const thumb=add(target,'button','','audit-photo-thumb');thumb.type='button';thumb.setAttribute('aria-label','Открыть сохранённое фото');thumb.append(img);
  const savedMark=badge(thumb,'✓','good audit-photo-saved');savedMark.title='Сохранено на сервере';savedMark.setAttribute('aria-hidden','true');
  const dialog=add(target,'dialog','','audit-photo-dialog');dialog.setAttribute('aria-label','Фотография проверки');
  const full=add(dialog,'img');full.alt='Фотография проверки';
  const fullStatus=note(dialog,'');fullStatus.setAttribute('role','status');
  let fullRequest=null;
  const stopFull=()=>{fullRequest?.abort();fullRequest=null;releaseDraftPhoto(full);full.removeAttribute('src')};
  dialog.addEventListener('close',stopFull);
  async function loadFull(){
   stopFull();const request=new AbortController();fullRequest=request;full.src=url;fullStatus.textContent='Загружаем оригинал…';retryFull.hidden=true;
   try{
    const original=await draftPhotoBlob(d,meta,session,false,request.signal);
    if(request.signal.aborted||active!==d||session!==token||!dialog.open||!dialog.isConnected)return;
    const originalUrl=URL.createObjectURL(original);draftPhotoUrls.add(originalUrl);full.dataset.url=originalUrl;full.src=originalUrl;
    await full.decode();
    if(fullRequest===request)fullStatus.textContent='';
   }catch(e){if(!request.signal.aborted&&dialog.isConnected&&dialog.open){releaseDraftPhoto(full);full.src=url;fullStatus.textContent='Оригинал не загрузился';retryFull.hidden=false}}
  }
  const retryFull=btn(dialog,'Загрузить оригинал повторно',loadFull,'secondary');retryFull.hidden=true;
  if(requestRemove){
   btn(dialog,'Заменить фото',()=>{if(photoPending(d))throw Error('Сначала завершите сохранение фотографий.');dialog.close();actions.replace(meta)},'secondary');
   btn(dialog,'Удалить фото',()=>{dialog.close();requestRemove()},'secondary');
  }
  btn(dialog,'Закрыть',()=>dialog.close(),'secondary');thumb.onclick=()=>{dialog.showModal();void loadFull()};
 }catch(e){if(active===d&&session===token&&loading.isConnected){loading.textContent='Не удалось показать фото';btn(target,'Обновить фото',()=>renderDraftPhoto(d,target,meta,actions,requestRemove),'secondary')}}
}
function photoPending(d){return !!(d.photoBusy||d.receiptOperation||Object.keys(d.pendingPhotos||{}).length)}
window.addEventListener('beforeunload',event=>{if(active&&(photoPending(active)||active.finishing||active.receiptIssue)){event.preventDefault();event.returnValue=''}});
function receiptKey(){return Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')}
const RECEIPT_CHUNK_BYTES=512*1024;
async function receiptRetry(d,fn,refresh){
 for(let attempt=0;;attempt++){
  if(active!==d)throw Error('stale');
  try{return await fn(attempt)}catch(e){
   if(active!==d||attempt>=2||(!e.uncertain&&e.status!==408))throw e;
   d.receiptPhase='Связь прервана. Возобновляем загрузку…';refresh();
   await new Promise(resolve=>setTimeout(resolve,500*(attempt+1)));
  }
 }
}
async function commitReceipt(d,payload,body,file,refresh){
 return receiptRetry(d,async()=>{
  try{return await api('checks/draft/receipt',body,30000,file||null)}
  catch(e){
   if(!e.uncertain&&e.status!==408)throw e;
   // Check the durable key before retrying an entire small file or finalization.
   if(active!==d)throw Error('stale');
   const remote=await api('checks/draft',{id:d.check.id},10000);
   if(active!==d)throw Error('stale');
   const key=remote.receipt_key||null;
   if(key===payload.receipt_key)return{receipt_key:key};
   if(key!==payload.expected_key){const conflict=Error('receipt_conflict');conflict.status=409;throw conflict}
   throw e;
  }
 },refresh);
}
async function transferReceipt(d,payload,file,refresh){
 if(!file||file.size<=RECEIPT_CHUNK_BYTES){
  return commitReceipt(d,payload,payload,file,refresh);
 }
 let offset=0;
 while(offset<file.size){
  const start=offset,end=Math.min(file.size,start+RECEIPT_CHUNK_BYTES);
  const result=await receiptRetry(d,attempt=>api('checks/draft/receipt',{...payload,chunk_offset:start,upload_length:file.size,replace_upload:start===0&&attempt===0,finalize_upload:end===file.size},end===file.size?30000:20000,file.slice(start,end)),refresh);
  if(!Number.isInteger(result.offset)||result.offset<end||result.offset>file.size||(result.offset!==file.size&&result.offset%RECEIPT_CHUNK_BYTES))throw Error('Некорректное подтверждение загрузки.');
  offset=result.offset;
  d.receiptPhase='Чек: '+Math.floor(100*offset/file.size)+'% передано';refresh();
  if(result.receipt_key===payload.receipt_key)return result;
 }
 d.receiptPhase='100% передано. Проверяем и сохраняем чек…';refresh();
 return commitReceipt(d,payload,{...payload,upload_length:file.size},null,refresh);
}
async function prepareReceiptPhoto(file,keepSize){
 // Keep PNG, small files and narrow scans unchanged. Only high-resolution camera JPEGs benefit.
 if(keepSize||file.type!=='image/jpeg'||file.size<768*1024)return file;
 let bitmap;
 try{
  bitmap=await createImageBitmap(file,{imageOrientation:'from-image'});
  const short=Math.min(bitmap.width,bitmap.height),long=Math.max(bitmap.width,bitmap.height);
  if(short<=1800||long/short>=3||bitmap.width*bitmap.height>20000000)return file;
  const scale=1800/short;
  const canvas=document.createElement('canvas');
  canvas.width=Math.round(bitmap.width*scale);canvas.height=Math.round(bitmap.height*scale);
  const ctx=canvas.getContext('2d');if(!ctx)return file;
  ctx.imageSmoothingQuality='high';
  ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
  const candidate=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',0.93));
  return candidate?.type==='image/jpeg'&&candidate.size>0&&candidate.size<file.size*0.75?candidate:file
 }catch{return file}finally{bitmap?.close()}
}
async function stageReceipt(d,file,refresh,keepSize=false){
 if(active!==d||d.receiptOperation||d.finishing)return;
 const previous=d.receiptKey;let key=file?receiptKey():null;
 d.receiptIssue='';d.receiptLabel=file?.name||'';d.receiptPhase=file?'Подготавливаем изображение…':'Удаляем чек…';
 const started=performance.now();let encodeMs=0,transferMs=0,recoveryMs=0,encodedBytes=0,outcome='failed';
 const task=(async()=>{
  try{
   const payload={id:d.check.id,expected_key:previous,receipt_key:key};let prepared=file;
   if(file){if(!['image/jpeg','image/png'].includes(file.type)||file.size<=0||file.size>5*1024*1024)throw Error('Выберите JPG или PNG до 5 МБ.');prepared=await prepareReceiptPhoto(file,keepSize);encodedBytes=prepared.size;if(active!==d)throw Error('stale');
    if(prepared.size>RECEIPT_CHUNK_BYTES&&crypto.subtle){
     // Reselecting the same bytes after a refresh resumes the same private transfer.
     const prefix=new TextEncoder().encode(String(d.check.id)+':'+(previous||'')+':');
     const bytes=await new Blob([prefix,prepared]).arrayBuffer();
     const hash=await crypto.subtle.digest('SHA-256',bytes);
     key=Array.from(new Uint8Array(hash).slice(0,16),v=>v.toString(16).padStart(2,'0')).join('');
     payload.receipt_key=key;
    }
   }
   encodeMs=Math.round(performance.now()-started);
   d.receiptPhase=file?'Отправляем чек на сервер…':'Удаляем чек…';refresh();
   if(active!==d)throw Error('stale');
   const transferStarted=performance.now();
   try{await transferReceipt(d,payload,prepared,refresh)}
   catch(e){
    transferMs=Math.round(performance.now()-transferStarted);
    if(!e.uncertain&&e.status!==408&&e.message!=='receipt_conflict'&&e.message!=='upload_conflict')throw e;
    // A lost response must not cause another upload or overwrite another device.
    d.receiptPhase='Проверяем сохранение чека…';refresh();
    const recoveryStarted=performance.now();
    try{const remote=await api('checks/draft',{id:d.check.id},10000);
    if(active!==d)throw Error('stale');
    const remoteKey=remote.receipt_key||null;
    if(remoteKey!==key){if(e.message==='receipt_conflict'||e.message==='upload_conflict'){d.receiptKey=remoteKey;d.receiptLabel='';throw Error('Чек изменён в другой сессии. Проверьте и выберите изображение заново.')}throw e;}}finally{recoveryMs=Math.round(performance.now()-recoveryStarted)}
   }
   if(!transferMs)transferMs=Math.round(performance.now()-transferStarted);
   if(active!==d)return;
   d.receiptKey=key;d.receiptIssue='';outcome='saved';
  }catch(e){if(active===d)d.receiptIssue=describe(e)}finally{console.info('CONTROL receipt timing',{outcome,encodeMs,transferMs,recoveryMs,totalMs:Math.round(performance.now()-started),originalBytes:file?.size||0,encodedBytes})}
 })();
 d.receiptOperation=task;refresh();
 try{await task}finally{if(d.receiptOperation===task)d.receiptOperation=null;if(active===d)refresh()}
}
function renderReceiptPicker(d,parent){
 const box=add(parent,'div','','audit-compact-panel');
 add(box,'h2','Чек (обязательно)');
 note(box,'Прикрепите чек из галереи или камеры. Он доступен только пользователям с отдельным разрешением.');
 const picker=photoPicker(box,'Прикрепить чек',file=>{void stageReceipt(d,file,refresh,keep.checked)});
 const keepLabel=add(box,'label','','receipt-original-option');
 const keep=add(keepLabel,'input');keep.type='checkbox';keep.checked=!!d.keepReceiptSize;
 add(keepLabel,'span','Без уменьшения фото');
 keep.addEventListener('change',()=>{d.keepReceiptSize=keep.checked});
 const status=note(box,'');status.setAttribute('role','status');
 const remove=btn(box,'Удалить выбранный чек',()=>stageReceipt(d,null,refresh),'secondary');
 function refresh(){
  if(!box.isConnected)return;
  picker.trigger.disabled=keep.disabled=remove.disabled=!!d.receiptOperation||d.finishing;
  remove.hidden=!d.receiptKey&&!d.receiptIssue;
  status.textContent=d.receiptOperation?(d.receiptPhase||'Чек загружается…'):d.receiptIssue?'Не удалось сохранить чек. '+d.receiptIssue+' Выберите его повторно.':d.receiptKey?'Чек сохранён'+(d.receiptLabel?' · '+d.receiptLabel:''):'JPG или PNG до 5 МБ'
 }
 refresh()
}
function finishSaved(d){
 if(active!==d)return;
 clearTimeout(d.timer);active=null;view.removeAttribute('inert');
 // The server has committed. Show success before fetching any history or catalog.
 void navigate('reports',{force:true,completion:{id:d.check.id}});
}
function renderQuestion(){const d=active;if(!d)return;const item=d.questions[d.index];if(!item){message('В шаблоне нет вопросов.');return}$('navigation').hidden=true;const {q,key,section}=item;title(d.check.definition.title,(d.check.restaurant_name||d.check.restaurant_key)+' · Проверка №'+d.check.id);if(d.check.rework_reason)note(view,'Причина возврата: '+d.check.rework_reason);const toolbar=add(view,'div','','audit-toolbar');btn(toolbar,'Сохранить и выйти',()=>navigate('checks'),'secondary');const box=card();box.classList.add('audit-card');let count=d.questions.filter(x=>valueOf(d,x.key)!==undefined).length;const summary=add(box,'div','','row audit-summary');const answerCount=note(summary,'Ответы '+count+'/'+d.questions.length);if(portal)answerCount.hidden=true;const violationCount=note(summary,'Нарушения: '+provisionalAuditScore(d).violations);const scoreLabel=note(summary,'Предв. балл: '+provisionalAuditScore(d).score);const sections=add(box,'div','','audit-sections');const sectionNames=new Set(d.questions.map(x=>x.section));if(portal&&sectionNames.size===1){sections.hidden=true;add(box,'h2',section,'control-audit-section')}for(const name of sectionNames){const items=d.questions.filter(x=>x.section===name);const tab=btn(sections,name+' '+items.filter(x=>valueOf(d,x.key)!==undefined).length+'/'+items.length,async()=>{if(active!==d)return;if(photoPending(d))throw Error('Сначала сохраните фотографии.');await saveDraft(d);if(active!==d||photoPending(d))return;d.index=d.questions.findIndex(x=>x.section===name);changed(d);renderQuestion()},'');tab.dataset.section=name;tab.setAttribute('aria-pressed',String(name===section))}const progress=add(box,'div','','row audit-progress');const progressLabel=note(progress,portal?'Отвечено '+count+' из '+d.questions.length:'Вопрос '+(d.index+1)+' из '+d.questions.length);if(!portal&&q.critical)badge(progress,'Критический','bad');else if(!portal&&q.required)badge(progress,'Обязательный');const bar=add(box,'div','','bar');bar.setAttribute('role','progressbar');bar.setAttribute('aria-valuenow',String(count));bar.setAttribute('aria-valuemin','0');bar.setAttribute('aria-valuemax',String(d.questions.length));add(bar,'i').style.width=(count/d.questions.length*100)+'%';function refreshProgress(){count=d.questions.filter(x=>valueOf(d,x.key)!==undefined).length;answerCount.textContent='Ответы '+count+'/'+d.questions.length;if(portal)progressLabel.textContent='Отвечено '+count+' из '+d.questions.length;const estimate=provisionalAuditScore(d);violationCount.textContent='Нарушения: '+estimate.violations;scoreLabel.textContent='Предв. балл: '+estimate.score;bar.setAttribute('aria-valuenow',String(count));bar.firstElementChild.style.width=(count/d.questions.length*100)+'%';for(const tab of sections.querySelectorAll('button')){const name=tab.dataset.section;const items=d.questions.filter(x=>x.section===name);tab.textContent=name+' '+items.filter(x=>valueOf(d,x.key)!==undefined).length+'/'+items.length}}for(const entry of d.questions.filter(x=>x.section===section)){const {q,key,section}=entry;const box=card();box.classList.add('audit-card','audit-question-card');const heading=add(box,'div','','audit-question-heading');const number=add(heading,'span',String(d.questions.indexOf(entry)+1),'audit-question-number');number.setAttribute('aria-hidden','true');add(heading,'h2',q.text,'question');if(q.critical||q.required){const flags=add(box,'div','','audit-question-flags');if(q.critical)add(flags,'span','Критический','tag');if(q.required)add(flags,'span','Обязательный','tag');}if(valueOf(d,key)==='no')box.classList.add('audit-negative');if(q.type==='yes_no_na'){const answers=add(box,'div','','answers');for(const v of ['yes','no',...(!q.critical?['na']:[])]){const b=btn(answers,v==='na'?'Пропуск':labels[v],()=>{setAnswer(d,key,v);box.classList.toggle('audit-negative',v==='no');if(v==='no')commentPanel.open=true;for(const button of answers.querySelectorAll('button[data-value]'))button.setAttribute('aria-pressed',String(button.dataset.value===v));refreshProgress()},'');b.dataset.value=v;b.setAttribute('aria-pressed',String(valueOf(d,key)===v))}}else if(['number','temperature'].includes(q.type)){const n=input(box,q.type==='temperature'?'Температура, °C':'Значение','text');n.inputMode='decimal';n.value=valueOf(d,key)??'';n.oninput=()=>{setAnswer(d,key,n.value.trim().replace(',','.'));refreshProgress()};note(box,'Допустимый диапазон: '+q.lower+' … '+q.upper)}else if(q.type==='text'){const l=add(box,'label','Ответ'),t=add(l,'textarea');t.maxLength=4000;t.value=valueOf(d,key)??'';t.oninput=()=>{setAnswer(d,key,t.value);refreshProgress()}}
 const commentPanel=add(box,'details','','audit-compact-panel audit-photo-comment');add(commentPanel,'summary','Комментарий'+(q.comment_required?' *':''));commentPanel.open=!!(q.comment_required||d.comments[key]||valueOf(d,key)==='no');const cl=add(commentPanel,'label',q.comment_required?'Комментарий (обязательно)':'Комментарий (необязательно)'),ct=add(cl,'textarea');ct.maxLength=4000;ct.value=d.comments[key]||'';ct.oninput=()=>{d.comments[key]=ct.value;if(d.answers[key])d.answers[key].comment=ct.value;changed(d)};
 const evidence=add(box,'div','','audit-evidence audit-photo-inline');const picker=photoPicker(evidence,'Добавить фото',file=>selectAuditPhoto(file),{className:'audit-photo-add'});const photo=picker.trigger;archiveIcon(photo,'camera');photo.setAttribute('aria-label','Добавить фото');picker.trigger.parentElement.classList.add('audit-photo-action');if(q.photo_required||q.type==='photo')add(photo,'span',' *');const photoStatus=note(evidence,'');photoStatus.classList.add('audit-photo-status');const photoHeading=note(evidence,'');photoHeading.classList.add('audit-photo-count');const preview=add(evidence,'div','','audit-photo-preview');const localPending=add(evidence,'div','','audit-photo-pending');const countPhotos=()=>d.photoMeta.filter(p=>p.question_key===key).length;
const refreshPending=(file,label)=>{releaseDraftPhoto(localPending);localPending.replaceChildren();if(file)showLocalDraftPhoto(localPending,file,label)};
let photoLimit=DRAFT_GALLERY_BATCH;
const morePhotos=btn(evidence,'Показать ещё фото',()=>{photoLimit+=DRAFT_GALLERY_BATCH;refreshPhotos()},'secondary audit-photo-more');morePhotos.hidden=true;
const refreshPhotos=()=>{const count=countPhotos();photoHeading.textContent=count===1?'1 фото сохранено':count?count+' фото сохранено':'';photo.disabled=d.photoBusy||d.uncertainPhoto||!!d.pendingPhotos?.[key];renderDraftGallery(d,key,preview,actions,photoLimit);morePhotos.hidden=count<=photoLimit};
let replaceSlot=null;const replacement=photoPicker(evidence,'Заменить фото',file=>replaceAuditPhoto(file),{hiddenTrigger:true});const actions={replace(meta){replaceSlot=meta.gallery_slot;replacement.open()},async remove(meta){if(photoPending(d)||active!==d)throw Error('Сначала завершите сохранение фотографий.');d.photoBusy=true;photo.disabled=true;try{await saveDraft(d);if(active!==d)throw Error('stale');const op=api('checks/draft/photo/delete',{id:d.check.id,photo_id:String(meta.id),revision:d.revision},15000);d.operation=op;const result=await op;if(active!==d)throw Error('stale');d.revision=result.revision;d.photoMeta=d.photoMeta.filter(p=>String(p.id)!==String(meta.id));if(!countPhotos()){delete d.photos[key];if(q.type==='photo')setAnswer(d,key,null)}refreshPhotos();refreshProgress();photoStatus.textContent='';message('Фото удалено.','success')}catch(e){if(e.message==='draft_conflict'||e.uncertain)d.conflict=true;throw e}finally{d.operation=null;d.photoBusy=false;photo.disabled=!!d.uncertainPhoto}}};
refreshPhotos();const upload=async()=>{if(d.photoBusy)throw Error('Дождитесь завершения загрузки фотографии.');d.photoBusy=true;photo.disabled=true;photoStatus.textContent='Подготавливаем фото…';const pendingLabel=localPending.querySelector('.audit-photo-local-label');if(pendingLabel)pendingLabel.textContent='Ожидает сохранения';retry.hidden=true;cancelUpload.hidden=true;try{const pending=d.pendingPhotos?.[key];if(!pending)throw Error('Выберите фото.');const {file,slot}=pending;const prepared=pending.prepared??=await prepareAuditPhoto(file);if(active!==d)throw Error('stale');if(!pending.attempt){await saveDraft(d);if(active!==d)throw Error('stale');pending.attempt={revision:d.revision,request_id:Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')}}photoStatus.textContent='Отправляем фото…';
const payload={id:d.check.id,question_key:key,gallery_slot:slot,...pending.attempt};
const op=api('checks/photo',payload,90000,prepared).catch(async e=>{
 // Older server replicas only understand JSON. An explicit rejection guarantees no write.
 if(e.status!==400||e.message!=='invalid_photo'||active!==d)throw e;
 return api('checks/photo',{...payload,photo:await photoBase64(prepared)},90000)
});d.operation=op;try{const result=await op;d.revision=result.revision;d.uncertainPhoto=false;if(active===d){d.photos[key]=true;d.photoMeta=d.photoMeta.filter(p=>p.question_key!==key||p.gallery_slot!==slot);const meta={id:String(result.id),question_key:key,gallery_slot:slot,can_delete:true};localDraftPhotos.set(meta,file);d.photoMeta.push(meta);const position=d.photoMeta.filter(p=>p.question_key===key&&p.gallery_slot<slot).length;if(position>=photoLimit)photoLimit=Math.ceil((position+1)/DRAFT_GALLERY_BATCH)*DRAFT_GALLERY_BATCH;delete d.pendingPhotos[key];refreshPending(null);refreshPhotos();if(q.type==='photo')setAnswer(d,key,'photo');photoStatus.textContent='';refreshProgress();message('Фото сохранено.','success')}}catch(e){if(e.uncertain||e.status===408)d.uncertainPhoto=true;else if(e.message==='draft_conflict')d.conflict=true;else{delete pending.attempt;d.uncertainPhoto=false}throw e}finally{d.operation=null}}catch(e){photoStatus.textContent='Не удалось сохранить фото. Повторите загрузку.';if(pendingLabel)pendingLabel.textContent=d.uncertainPhoto||d.conflict?'Подтверждение не получено':'Не сохранено';retry.hidden=false;cancelUpload.hidden=!!(d.uncertainPhoto||d.conflict);throw e}finally{d.photoBusy=false;photo.disabled=!!d.uncertainPhoto||!!d.pendingPhotos?.[key]}};const retry=btn(evidence,'Повторить загрузку',upload,'secondary');retry.hidden=true;const cancelUpload=btn(evidence,'Отменить загрузку',()=>{if(d.photoBusy||d.uncertainPhoto||d.conflict)throw Error('Сначала уточните состояние загрузки.');delete d.pendingPhotos[key];refreshPending(null);retry.hidden=true;cancelUpload.hidden=true;photoStatus.textContent='';photo.disabled=false},'secondary');cancelUpload.hidden=true;photoStatus.setAttribute('role','status');function replaceAuditPhoto(file){if(active!==d||replaceSlot===null)return;const slot=replaceSlot;replaceSlot=null;if(photoPending(d)){message('Сначала завершите сохранение фотографий.');return}stageAuditPhoto(file,slot,'Не удалось заменить фото: ')}function selectAuditPhoto(file){if(active!==d)return;d.pendingPhotos??={};if(photoPending(d)||d.uncertainPhoto){message('Дождитесь сохранения текущего фото.');return}const used=new Set(d.photoMeta.filter(p=>p.question_key===key).map(p=>p.gallery_slot));let slot=0;while(used.has(slot))slot++;stageAuditPhoto(file,slot,'Не удалось сохранить фото: ')}function stageAuditPhoto(file,slot,errorPrefix){if(!file||!['image/jpeg','image/png'].includes(file.type)||file.size<=0||file.size>5*1024*1024){photoStatus.textContent='Выберите JPG или PNG до 5 МБ.';return}d.pendingPhotos??={};d.pendingPhotos[key]={file,slot};refreshPending(file,'Ожидает сохранения');upload().catch(e=>{photoStatus.textContent=errorPrefix+describe(e);retry.hidden=false})}}const controls=card();controls.classList.add('audit-controls');const row2=add(controls,'div','','row');const sectionStart=d.questions.findIndex(x=>x.section===section);const nextSection=d.questions.findIndex((x,i)=>i>sectionStart&&x.section!==section);if(nextSection<0&&d.check.definition.receipt_required===true&&d.retainedReceipt)note(controls,'Ранее прикреплённый чек сохранён. Повторно загружать его не требуется.');if(nextSection<0&&d.check.definition.receipt_required===true&&!d.retainedReceipt)renderReceiptPicker(d,controls);function moveTo(index){d.index=index;changed(d);renderQuestion();window.scrollTo(0,0)}if(sectionStart>0)btn(row2,'Назад',async()=>{if(photoPending(d))throw Error('Сначала сохраните фотографии.');const previous=d.questions[sectionStart-1].section;moveTo(d.questions.findIndex(x=>x.section===previous));await saveDraft(d)},'secondary');btn(controls,nextSection<0?'Завершить проверку':'Следующая группа',async()=>{if(photoPending(d))throw Error('Дождитесь сохранения всех фотографий или повторите загрузку.');const invalid=d.questions.findIndex(x=> (nextSection<0||x.section===section)&&!valid(d,x));if(invalid>=0){moveTo(invalid);const cards=view.querySelectorAll('.audit-question-card');const offset=d.questions.slice(0,invalid).filter(x=>x.section===d.questions[invalid].section).length;cards[offset]?.scrollIntoView({block:'center'});throw Error('Заполните обязательные поля вопроса.')}if(nextSection>=0){moveTo(nextSection);await saveDraft(d);return}if(d.check.definition.receipt_required===true&&!d.retainedReceipt&&(!d.receiptKey||d.receiptIssue))throw Error('receipt_required');if(d.finishing)return;d.finishing=true;view.setAttribute('inert','');const progress=note(controls,'Сохраняем последние ответы…');progress.setAttribute('role','status');try{
 await saveDraft(d);if(active!==d)return;
 progress.textContent='Закрываем аудит на сервере…';
 const payload={id:d.check.id,answers:d.answers,revision:d.revision};
 if(d.check.definition.receipt_required===true&&!d.retainedReceipt)payload.receipt_key=d.receiptKey;
 try{await api('checks/complete',payload,30000)}catch(e){
  if(e.message==='already_completed'){finishSaved(d);return}
  if(e.uncertain&&active===d){
   progress.textContent='Проверяем, сохранён ли отчёт…';
   try{await api('checks/draft',{id:d.check.id},10000)}catch(statusError){if(statusError.message==='already_completed'){finishSaved(d);return}}
   throw Error('Подтверждение сохранения не получено. Черновик сохранён. Повторите завершение проверки.');
  }
  throw e;
 }
 finishSaved(d)
 }finally{d.finishing=false;progress.remove();if(active===d)view.removeAttribute('inert')}});const footer=add(controls,'div','','audit-save-row');const status=note(footer,d.saved===d.change?'Черновик сохранён':'Сохранение…');status.id='draftStatus';status.setAttribute('role','status');btn(footer,'Сохранить сейчас',()=>saveDraft(d),'secondary')}
function valid(d,{q,key}){const a=valueOf(d,key);if(a===undefined)return !(q.required||q.critical);if(q.type==='yes_no_na'&&a==='na')return !q.critical;if(['number','temperature'].includes(q.type)&&!validNumber(a))return false;if(q.type==='text'&&!String(a).trim())return false;if((q.photo_required||q.type==='photo')&&!d.photos[key])return false;return !q.comment_required||!!d.comments[key]?.trim()}
function photoBase64(source){
 return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(Error('Не удалось прочитать фото.'));reader.readAsDataURL(source)})
}
async function prepareAuditPhoto(file){
 if(!file||!['image/jpeg','image/png'].includes(file.type)||file.size<=0||file.size>5*1024*1024)throw Error('Выберите JPG или PNG до 5 МБ.');
 // PNG evidence and receipts retain all pixels. Re-encode only large camera JPEGs.
 if(file.type!=='image/jpeg'||file.size<=384*1024)return file;
 let bitmap;
 try{
  bitmap=await createImageBitmap(file);
  const long=Math.max(bitmap.width,bitmap.height),short=Math.min(bitmap.width,bitmap.height);
  const limit=long>short*2.5?3000:1800;
  const scale=Math.min(1,limit/long);
  const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale));
  const ctx=canvas.getContext('2d');if(!ctx)return file;ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
  const compressed=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',0.85));
  return compressed?.type==='image/jpeg'&&compressed.size>0&&compressed.size<file.size*0.85?compressed:file
 }catch{return file}finally{bitmap?.close()}
}
async function encode(file,{preserveOriginal=false}={}){
 if(!file||!['image/jpeg','image/png'].includes(file.type)||file.size>5*1024*1024)throw Error('Выберите JPG или PNG до 5 МБ.');
 let source=file;
 // Keep PNG lossless and avoid downsampling long, narrow receipts.
 if(!preserveOriginal&&file.type==='image/jpeg'&&file.size>512*1024){
  let bitmap;
  try{
   bitmap=await createImageBitmap(file);
   const canvas=document.createElement('canvas');
   const scale=Math.min(1,Math.max(1800/Math.min(bitmap.width,bitmap.height),3600/Math.max(bitmap.width,bitmap.height)));
   canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale));
   if(canvas.width*canvas.height<=24000000){
    const ctx=canvas.getContext('2d');ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
    const compressed=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',0.88));
    if(compressed&&compressed.size>0&&compressed.size<file.size*0.85)source=compressed;
   }
  }catch{/* Preserve the original if the browser cannot safely compress it. */}
  finally{bitmap?.close()}
 }
 return photoBase64(source)
}
async function report(id){if(mobileArchive())return archiveDetail(id);const g=++generation,session=token;
 const redacted=readonly||sharedReports&&readonlyLists&&readonlyRows().some(c=>String(c.id)===String(id))&&!detailedIds.has(String(id));
 const r=redacted?(readonly?(await api('checks/report',{id})).report:await readonlyRead('report',{id:String(id)})):(await api('checks/report',{id})).report;
 if(!current(g))return;if(redacted){
 title('Итоговый отчёт',r.check.restaurant);window.scrollTo(0,0);
 const total=card();total.classList.add('readonly-report-hero');add(total,'h2',r.check.title);add(total,'div',r.check.score==null?'Без оценки':String(r.check.score)+'%','score');
 for(const section of r.sections){
   const box=card();add(box,'h2',section.title);const status=add(box,'div','','row');
   note(status,'Выполнено: '+section.passed+' · Нарушено: '+section.failed);
   if(section.score!=null)add(status,'strong',String(section.score)+'%');
 }
 btn(card(),'К отчётам',()=>navigate('reports',{force:true}),'secondary');return;
 }title('Итоговый отчёт',r.restaurant_name);window.scrollTo(0,0);const target=card();ControlReport.render(target,r,{mobile:true,token:session,...(portal?{headers:portalHeaders,kind:'control-mobile',portalContext}:{}),current:()=>current(g)&&session===token,onError:e=>message(describe(e))});btn(card(),'К отчётам',()=>navigate('reports',{force:true}),'secondary')}
async function assignment(g){const data=await api('assignment-catalog');if(!current(g))return;title('Назначить проверку','Готовые шаблоны · только доступные рестораны');const box=card();box.classList.add('mobile-assignment-form');add(box,'h2','Параметры проверки');if(!data.restaurants.length||!data.templates.length){note(box,'Нет доступных ресторанов или готовых шаблонов.');return}const rest=select(box,'Ресторан',data.restaurants.map(x=>[x.key,x.name])),templ=select(box,'Чек-лист',data.templates.map(x=>[x.id+':'+x.version,x.title+' · '+x.question_count+' вопр.'])),due=input(box,'Срок по местному времени устройства','datetime-local');due.required=true;const guestBox=add(box,'div');let guest=null,guestGeneration=0;async function guestField(){const revision=++guestGeneration;guest=null;guestBox.replaceChildren();const t=data.templates.find(x=>x.id+':'+x.version===templ.value);if(t.category!=='mystery_guest')return;const guests=await api('guests');if(!current(g)||revision!==guestGeneration)return;guest=select(guestBox,'Тайный гость',[['','Выберите тайного гостя'],...guests.guests.map(x=>[x.id,x.name])]);if(!guests.guests.length){guest.disabled=true;note(guestBox,'Нет доступных тайных гостей. HR или супер-администратор должен включить доступ к WOKKER CONTROL в карточке сотрудника.')}btn(guestBox,'Обновить список',guestField,'secondary')}templ.addEventListener('change',()=>guestField().catch(e=>{if(current(g))message(describe(e))}));await guestField();if(!current(g))return;btn(box,'Назначить',async()=>{const t=data.templates.find(x=>x.id+':'+x.version===templ.value);if(!due.value)throw Error('Укажите срок проверки.');if(t.category==='mystery_guest'&&!guest?.value)throw Error(guest?.disabled?'Нет доступных тайных гостей. Проверьте права в карточке сотрудника.':'Выберите тайного гостя.');await api('checks/assign',{restaurant_key:rest.value,template_id:t.id,version:t.version,due_at:new Date(due.value).toISOString(),guest_id:guest?.value||null});if(current(g)){await navigate('checks',{force:true});message('Проверка назначена.','success')}})}
async function corrections(g){if(readonly){title('Задачи','');note(card(),'В этом режиме доступны только проверки и итоги.');return}const data=await api('tasks');if(!current(g))return;title('Задачи','Устраните нарушение и отправьте подтверждение');if(portal)view.children[1].hidden=true;const rows=data.tasks.filter(t=>String(t.assignee_id)===String(data.user_id)&&t.assignee_id!==null);if(!rows.length){note(card(),'Нет назначенных исправлений.');return}const filters=add(view,'details','','card mobile-compact-filters');add(filters,'summary','Фильтры задач');const status=select(filters,'Статус',[['','Все'],['new','Новые'],['in_progress','В работе'],['review','На проверке'],['closed','Закрытые']]);const search=input(filters,'Поиск задачи','search');const cards=[];let taskMode='active',ledger=view;const modeButtons=[];
 function setMode(key){taskMode=key;for(const [mode,b] of modeButtons)b.setAttribute('aria-pressed',String(mode===key))}
 if(portal){
  filters.className='control-task-filter';status.setAttribute('aria-label','Статус');search.setAttribute('aria-label','Поиск задачи');
  const toolbar=add(view,'div','','control-task-toolbar');const modes=add(toolbar,'div','','control-task-modes');
  for(const [key,title,count] of [['active','Активные',rows.filter(t=>t.status!=='closed').length],['closed','Готовые',rows.filter(t=>t.status==='closed').length]]){
   const b=btn(modes,title+' '+count,()=>{setMode(key);status.value='';filter()},'');
   modeButtons.push([key,b]);
  }
  setMode('active');toolbar.append(filters);ledger=add(view,'section','','control-task-ledger')
 }
 function filter(){const query=search.value.trim().toLocaleLowerCase('ru');let count=0;for(const {t,box} of cards){box.hidden=!!((portal&&(taskMode==='closed')!==(t.status==='closed'))||(status.value&&t.status!==status.value)||(query&&![t.description,t.restaurant_name,t.restaurant_key].some(v=>String(v||'').toLocaleLowerCase('ru').includes(query))));if(!box.hidden)count++}empty.hidden=count!==0}const empty=note(ledger,'Нет подходящих задач.');empty.hidden=true;status.addEventListener('change',()=>{if(portal&&status.value)setMode(status.value==='closed'?'closed':'active');filter()});search.addEventListener('input',filter);for(const t of rows){const box=portal?add(ledger,'article'):card();cards.push({t,box});box.classList.add('correction-mobile-card');const top=add(box,'div','','row check-card-top');note(top,t.restaurant_name||t.restaurant_key);badge(top,labels[t.status]||'Неизвестный статус',t.status==='closed'?'good':t.status==='review'?'scheduled':t.critical?'bad':'wait');add(box,'h2',t.description);const overdue=!!(t.due_at&&new Date(t.due_at).getTime()<Date.now()&&['new','in_progress'].includes(t.status));if(overdue)box.classList.add('task-overdue');note(box,(overdue?'Просрочено · ':'Срок · ')+dateText(t.due_at));const evidencePanel=portal?add(box,'details','','control-task-evidence'):box;const evidenceBox=add(evidencePanel,'div');if(portal){const trigger=add(evidencePanel,'summary','Фото и история');evidencePanel.prepend(trigger)}let evidenceLoaded=false,evidenceBusy=false;async function loadEvidence(){if(evidenceLoaded||evidenceBusy)return;evidenceBusy=true;try{const data=await api('tasks/evidence',{id:t.id});if(!current(g))return;evidenceBox.replaceChildren();for(const item of [...(data.before_photos||(data.before?[data.before]:[])).map(p=>({...p,kind:'before',label:'До исправления'})),...data.after.map(p=>({...p,kind:'after',label:'После исправления'}))]){const row=add(evidenceBox,'div','','divider');note(row,item.label+' · '+dateText(item.created_at));btn(row,'Показать фото',async()=>{const r=await fetch('/api/control/tasks/evidence/photo',{method:'POST',headers:{'Content-Type':'application/json',...(portal?portalHeaders:{Authorization:'Bearer '+token})},body:JSON.stringify({id:t.id,kind:item.kind,photo_id:item.id}),cache:'no-store'});if(!r.ok)throw Error('Фото недоступно.');const blob=await r.blob(),encoded=await encode(blob);if(!current(g))return;const image=add(row,'img');image.alt=item.label;image.src='data:'+blob.type+';base64,'+encoded;image.style.maxWidth='100%'},'secondary')}for(const h of data.history){note(evidenceBox,({assign:'Назначение',start:'В работе',submit:'Отправлено',approve:'Принято',return:'Возврат на доработку'}[h.action]||'Действие')+' · '+dateText(h.created_at)+(h.comment?' — '+h.comment:''))}evidenceLoaded=true;if(portal&&!evidenceBox.childElementCount)note(evidenceBox,'Фото и действий пока нет.')}finally{evidenceBusy=false}}if(portal)evidencePanel.addEventListener('toggle',()=>{if(evidencePanel.open)loadEvidence().catch(e=>{if(current(g)){evidenceBox.replaceChildren();note(evidenceBox,describe(e));}});});else btn(box,'Фото и история',loadEvidence,'secondary');if(t.status==='new')btn(box,'Взять в работу',async()=>{await api('tasks/change',{id:t.id,action:'start'});if(current(g))await navigate('corrections',{force:true})});if(t.status==='in_progress'){const form=portal?add(box,'details','','control-task-submit'):box;if(portal)add(form,'summary','Подтвердить исправление');const l=add(form,'label','Что исправлено?'),comment=add(l,'textarea');let selectedPhoto=null;photoPicker(form,'Фото устранения',file=>{selectedPhoto=file;photoName.textContent='Выбрано: '+file.name});const photoName=note(form,'Выберите фото из галереи или камеры · JPG/PNG до 5 МБ');btn(form,'Отправить на проверку',async()=>{if(!comment.value.trim())throw Error('Опишите, что исправлено.');const encoded=await encode(selectedPhoto);if(!current(g))throw Error('stale');await api('tasks/change',{id:t.id,action:'submit',comment:comment.value.trim(),photo:encoded});if(current(g)){await navigate('corrections',{force:true});message('Исправление отправлено на проверку.','success')}})}else if(t.status==='review')note(box,'Ожидает подтверждения на сайте.');else if(t.status==='closed'&&!portal)note(box,'Исправление принято.')}if(portal)filter()} 
async function load(){const session=token;try{const profile=await api('me');if(session!==token)return;if(guestEntry&&profile.mystery_guest!==true){location.replace('/');return}me=profile;document.querySelector('.control-mobile-role')?.remove();if(mobileArchive()){const role=add(document.querySelector('header'),'span',String(profile.position||'').trim().toLocaleLowerCase('ru')==='территориальный управляющий'?'ТУ':(profile.position||'CONTROL'),'control-mobile-role');role.title=profile.position||'CONTROL'}$('profile').textContent=profile.full_name||'Рабочее место';$('login').hidden=true;$('workspace').hidden=false;$('logout').hidden=portal||guestEntry;$('navigation').hidden=false;for(const b of $('navigation').querySelectorAll('button'))b.hidden=b.dataset.page==='assign'&&!me.can_assign||['corrections','overview'].includes(b.dataset.page)&&me.mystery_guest||(readonly||auditOnly)&&b.dataset.page==='corrections'||completedOnly&&b.dataset.page==='checks';await navigate(me.mystery_guest||me.can_self_start===true&&String(me.position||'').trim().toLocaleLowerCase('ru')==='аудитор'?'checks':mobileArchive()?'reports':'overview',{force:true})}catch(e){if(session===token){if(e.status===401||e.status===403){reset();if(guestEntry){location.replace('/');return}message(describe(e))}else{$('login').hidden=portal||guestEntry;message('Не удалось восстановить сессию. Проверьте соединение; повторите обновление страницы без ввода пароля.');}}}}
if(!portal&&!guestEntry)$('loginForm').addEventListener('submit',async e=>{e.preventDefault();await busy(e.submitter||$('loginForm').querySelector('button'),async()=>{let data;try{data=await api('mobile/login',{login:$('loginName').value,password:$('loginPassword').value})}catch(err){if(err.status===409&&err.message==='first_login_required'){location.assign('https://wokkeruser.ru/first-login?mobile=1');return}throw err}token=data.token;storeToken(token);$('loginPassword').value='';await load()})});
if(!portal)$('logout').addEventListener('click',async()=>{if(active){if(active.finishing||photoPending(active)){message('Дождитесь завершения сохранения.');return}try{await saveDraft(active)}catch(e){if(!window.confirm(describe(e)+' Выйти без сохранения последних изменений?'))return}clearTimeout(active.timer)}try{await api('logout')}catch(e){message('Не удалось выйти. Проверьте соединение и повторите выход.');return}reset();if(guestEntry){location.replace('/');return}message()});$('navigation').addEventListener('click',e=>{const b=e.target.closest('button[data-page]');if(b&&!b.hidden)navigate(b.dataset.page)});window.addEventListener('beforeunload',e=>{if(active&&(active.saved!==active.change||active.operation)){e.preventDefault();e.returnValue=''}});window.addEventListener('online',()=>{if(active){const d=active;saveDraft(d).catch(e=>{if(active===d)draftStatus(d,describe(e))})}else if(!me)restore()});
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden'&&active){const d=active;saveDraft(d).catch(()=>{})}});
async function restore(){
 if(restoring||me)return;
 restoring=true;$('login').hidden=true;
 try{
  if(!portal&&!token){
   const data=await api('session/resume');
   if(!data.token||data.client_kind!=='mobile'){if(guestEntry){location.replace('/');return}$('login').hidden=portal;return}
   token=data.token;storeToken(token);
  }
  await load();
 }catch(e){
  if(guestEntry&&(e.status===401||e.status===403)){location.replace('/');return}
  $('login').hidden=portal||guestEntry;
  if(e.status!==401&&e.status!==403)message('Не удалось проверить сессию. Проверьте соединение и обновите страницу.');
 }finally{restoring=false}
}
if(portal){
 portalReturn?.addEventListener('click',async e=>{
  if(!active)return;
  e.preventDefault();
  if(active.finishing||photoPending(active)){message('Дождитесь сохранения.');return}
  try{await saveDraft(active)}catch(error){message(describe(error));return}
  if(active)clearTimeout(active.timer);
  active=null;location.assign('/mobile');
 });
}
if(portal||guestEntry){
 window.addEventListener('pagehide',reset);
 window.addEventListener('pageshow',e=>{if(e.persisted&&!me)restore()});
}
restore();
})();