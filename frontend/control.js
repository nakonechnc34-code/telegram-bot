
const $=id=>document.getElementById(id);const desktopWorkspace=()=>matchMedia("(min-width: 651px)").matches;const desktopTokenKey='wokker_control_token',mobileTokenKey='wokker_control_mobile_token';
function readControlToken(key){try{return sessionStorage.getItem(key)||''}catch{return ''}}
function storeControlToken(key,value){try{if(value)sessionStorage.setItem(key,value);else sessionStorage.removeItem(key)}catch{}}
const controlPortal=!!document.querySelector('meta[name="wokker-portal"][content="control"]');
function controlRequestHeaders(session,kind){
 if(controlPortal)return {'X-Wokker-Portal':'control'};
 return {Authorization:'Bearer '+session,...(kind?{'X-Control-Session':kind}:{})};
}
// The marker below is a local render generation, not an authentication token.
let token=controlPortal?'portal':readControlToken(desktopTokenKey),restoringSession=false;
if(controlPortal){
 const portalHome=$('portalHome'), mobileEntry=document.querySelector('.mobile-entry');
 if(portalHome)portalHome.hidden=false;
 if(mobileEntry)mobileEntry.hidden=true;
}
async function api(path,body={},kind='desktop'){const session=token;const r=await fetch('/api/control/'+path,{method:'POST',headers:{'Content-Type':'application/json',...controlRequestHeaders(session,kind)},body:JSON.stringify(body),cache:'no-store',credentials:'same-origin'});const data=await r.json();if(session!==token)throw new Error('Сессия завершена');if(!r.ok){const e=new Error(data.error||'Ошибка запроса');e.status=r.status;throw e}return data}
let canManageReports=false,canViewReceipts=false,canDeleteReceipts=false;
function clear(){closeReportWindow();canManageReports=false;canViewReceipts=false;canDeleteReceipts=false;$('receipts').hidden=true;$('receiptsPanel').hidden=true;$('receiptsList').replaceChildren();$('receiptPreview').replaceChildren();$('controlSettingsPanel').hidden=true;$('controlSettingsContent').replaceChildren();$('controlSettingsStatus').textContent='';builderDirty=false;selectedSection=selectedQuestion=0;$("analyticsPanel").hidden=true;$("analyticsResults").replaceChildren();$("analyticsRest").replaceChildren();$("analyticsStatus").textContent="";draft={title:"",sections:[]};savedTemplates=[];for(const id of ["templateList","sections"])$(id).replaceChildren();for(const id of ["templateTitle","password"])$(id).value="";for(const id of ["builderStatus","checkStatus","taskStatus","haccpStatus","scheduleStatus","academyStatus","documentsStatus","status"])$(id).textContent="";$("documentsPanel").hidden=true;for(const id of ["documentsEditor","documentsList","documentsRead"])$(id).replaceChildren();$("academyPanel").hidden=true;$("academyResults").replaceChildren();$("academyRest").replaceChildren();$("schedulePanel").hidden=true;$("scheduleCreate").replaceChildren();$("scheduleList").replaceChildren();$("haccpPanel").hidden=true;for(const id of ["haccpCreate","haccpList","haccpHistory"])$(id).replaceChildren();$("tasksPanel").hidden=true;$("taskBoard").replaceChildren();$('checksPanel').hidden=true;$('checkForm').replaceChildren();$('checkForm').hidden=true;$('checkList').replaceChildren();$('builder').hidden=true;token='';if(!controlPortal)storeControlToken(desktopTokenKey,'');$('app').hidden=true;$('login').hidden=controlPortal;$('list').replaceChildren();$('who').textContent=''}
async function load(){const session=token;let verified=false;try{const me=await api('me');if(session!==token)return;verified=true;canManageReports=me.can_manage_reports===true;if(me.client_kind==='mobile'){storeControlToken(mobileTokenKey,token);storeControlToken(desktopTokenKey,'');token='';location.replace('/control/mobile');return}for(const b of document.querySelectorAll('aside button')){if(!['documents','academyStats'].includes(b.id))b.hidden=!!me.mystery_guest&&!['checks','logout'].includes(b.id)}canViewReceipts=me.can_view_receipts===true;canDeleteReceipts=me.can_delete_receipts===true;$('receipts').hidden=!canViewReceipts||!desktopWorkspace();$('templates').hidden=!me.template_editor||me.mystery_guest;$('controlSettings').hidden=!desktopWorkspace()||!!me.mystery_guest;if(me.mystery_guest){$('who').textContent=me.full_name||'';$('login').hidden=true;$('app').hidden=false;for(const sec of document.querySelectorAll('main > section'))sec.hidden=true;$('checks').textContent='Мои задания и чек-листы';await openChecks();return}{const checks=$('checks'),symbol=checks.querySelector('svg');checks.textContent='Проверки';if(symbol)checks.prepend(symbol);}for(const sec of document.querySelectorAll('main > section:not([id])'))sec.hidden=false;const data=await api('restaurants');$('who').textContent=me.full_name||'';$('list').replaceChildren();for(const r of data.restaurants){const li=document.createElement('li');li.textContent=r.name;$('list').append(li)}$('status').textContent='Доступно: '+data.restaurants.length;$('login').hidden=true;$('app').hidden=false;document.dispatchEvent(new CustomEvent('control-profile',{detail:me}))}catch(e){if(session!==token)return;if(!verified&&(e.status===401||e.status===403)){clear();if(controlPortal){location.replace('/');return}$('error').textContent=e.message}else{const visible=!$('app').hidden;if(visible){$('status').textContent='Не удалось обновить данные. Повторите попытку.'}else{if(controlPortal){location.replace('/');return}$('login').hidden=false;$('error').textContent='Не удалось восстановить сессию. Проверьте соединение и обновите страницу без ввода пароля.'}}}}
$('form').addEventListener('submit',async e=>{e.preventDefault();if(controlPortal)return;$('error').textContent='';const btn=e.target.querySelector('button');btn.disabled=true;try{const d=await api('login',{login:$('username').value,password:$('password').value});if(d.client_kind==='mobile'){storeControlToken(mobileTokenKey,d.token);storeControlToken(desktopTokenKey,'');location.replace('/control/mobile');return}token=d.token;storeControlToken(desktopTokenKey,token);await load()}catch(e){if(e.status===409&&e.message==='first_login_required'){location.assign('https://wokkeruser.ru/first-login');return}$('error').textContent=e.message}finally{$('password').value='';btn.disabled=false}});
$('logout').onclick=async()=>{try{if(controlPortal){const response=await fetch('/api/portal/logout',{method:'POST',credentials:'same-origin',cache:'no-store'});if(!response.ok)throw Error('logout');clear();location.replace('/');return}await api('logout');clear()}catch(e){$('status').textContent='Не удалось выйти. Проверьте соединение и повторите выход.'}};
$('home').onclick=()=>{$('haccpPanel').hidden=true;$('tasksPanel').hidden=true;$('checksPanel').hidden=true;$('builder').hidden=true;$('title').textContent=desktopWorkspace()?'Операционный обзор':'Главная';load()};$('rests').onclick=()=>{$('haccpPanel').hidden=true;$('tasksPanel').hidden=true;$('checksPanel').hidden=true;$('builder').hidden=true;$('title').textContent='Рестораны';load()};async function restoreControlSession(){
 if(restoringSession)return;
 restoringSession=true;$('login').hidden=true;
 try{
  if(controlPortal){if(token)await load();return}
  if(!token){
   let data;
   try{data=await api('session/resume')}
   catch(e){if(e.status!==401&&e.status!==403)throw e}
   if(!data?.token||data.client_kind!=='desktop'){$('login').hidden=false;return}
   token=data.token;storeControlToken(desktopTokenKey,token);
  }
  await load();
 }catch(e){if(controlPortal){location.replace('/');return}$('login').hidden=false;$('error').textContent='Не удалось проверить сессию. Проверьте соединение и обновите страницу.'}
 finally{restoringSession=false}
}
window.addEventListener('online',()=>{if($('app').hidden)restoreControlSession()});
restoreControlSession();
if(controlPortal){
 window.addEventListener('pagehide',()=>{$('app').hidden=true;token=''});
 window.addEventListener('pageshow',event=>{if(event.persisted)location.reload()});
}

let draft={title:'',sections:[]}, savedTemplates=[];
function field(parent,label,value,change,type='text'){const wrap=document.createElement('label');wrap.textContent=label;const input=document.createElement('input');input.type=type;if(type==='checkbox'){input.checked=!!value;input.style.width='auto'}else input.value=value;input.oninput=()=>change(type==='checkbox'?input.checked:type==='number'?Number(input.value):input.value);wrap.append(input);parent.append(wrap);return input}
function labelledSelect(parent,label,select){const wrap=document.createElement('label');wrap.textContent=label;wrap.append(select);parent.append(wrap);return select}
function action(parent,label,fn){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=fn;parent.append(b)}
const BUILDER_TYPES={yes_no_na:'Да / Нет / НП',number:'Число',temperature:'Температура',text:'Текст',photo:'Фото'};
let selectedSection=0,selectedQuestion=0,builderDirty=false,builderSaving=false;
function builderElement(parent,tag,text='',cls=''){const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;parent.append(e);return e}
function builderButton(parent,label,fn,cls='outline-button'){const e=builderElement(parent,'button',label,cls);e.type='button';e.onclick=fn;return e}
function builderChanged(){builderDirty=true;updateBuilderPreview()}
function builderNumber(v){return (typeof v==='number'||typeof v==='string'&&v.trim()!=='')&&Number.isFinite(Number(v))&&Math.abs(Number(v))<=1000000&&/^[-+]?\d+(?:\.\d{1,4})?$/.test(String(v))}
function builderSupported(q){if(q.type==='yes_no_na')return true;if(['number','temperature'].includes(q.type))return builderNumber(q.lower)&&builderNumber(q.upper)&&Number(q.lower)<=Number(q.upper);return ['text','photo'].includes(q.type)&&q.weight===0&&!q.critical&&!q.create_task}
function updateBuilderPreview(){
 const sections=draft.sections||[],questions=sections.flatMap(s=>s.questions),unsupported=questions.filter(q=>!builderSupported(q)).length;
 $('builderSummary').textContent=sections.length+' разделов · '+questions.length+' вопросов · '+questions.reduce((sum,q)=>sum+(Number(q.weight)||0),0)+' баллов'+(unsupported?' · '+unsupported+' пока не поддерживаются':'');
 const box=$('builderPreview');box.replaceChildren();builderElement(box,'div','ВОККЕР / КОНТРОЛЬ','preview-top');builderElement(box,'h3',draft.title||'Новый чек-лист');
 const s=sections[selectedSection],q=s?.questions[selectedQuestion];if(!q){builderElement(box,'p','Добавьте вопрос для предпросмотра.','muted');return}
 builderElement(box,'p',(s.title||'Раздел')+' · '+(selectedQuestion+1)+' из '+s.questions.length,'muted');
 if(q.critical)builderElement(box,'span','Критический','state-pill alert');
 builderElement(box,'h3',q.text||'Текст вопроса');
 if(q.type==='yes_no_na'){const row=builderElement(box,'div','','preview-answers');for(const v of ['Да','Нет',...(!q.critical?['НП']:[])]){const e=builderElement(row,'span',v,'preview-answer');e.setAttribute('aria-hidden','true')}}else if(['number','temperature'].includes(q.type))builderElement(box,'p','Введите значение'+(q.type==='temperature'?' (°C)':'')+' · норма: '+(q.lower??'—')+' … '+(q.upper??'—'),'preview-evidence');else builderElement(box,'p',q.type==='photo'?'Загрузите фотографию':'Введите текст ответа','preview-evidence');
 if(q.photo_required)builderElement(box,'p','Необходимо прикрепить фото','preview-evidence');
 if(q.comment_required)builderElement(box,'p','Добавьте обязательный комментарий','preview-evidence');
 if(q.create_task||q.critical)builderElement(box,'p','При нарушении создаётся задача','preview-evidence');
 builderElement(box,'p','Вес: '+q.weight+' баллов','muted');
}
function syncTemplateDelete(){const b=$('deleteTemplate');b.hidden=!canManageReports;b.disabled=!canManageReports||!draft.id||builderSaving;}
function renderBuilder(){
 syncTemplateDelete();
 $('templateCategory').value=draft.category||'checklist';$('templateCategory').onchange=()=>{draft.category=$('templateCategory').value;builderChanged()};$('templateTitle').value=draft.title||'';$('templateReceiptRequired').value=String(draft.receipt_required===true);$('templateReceiptRequired').onchange=()=>{draft.receipt_required=$('templateReceiptRequired').value==='true';builderChanged()};
 const outline=$('builderOutline'),editor=$('sections');outline.replaceChildren();editor.replaceChildren();
 selectedSection=Math.max(0,Math.min(selectedSection,draft.sections.length-1));const current=draft.sections[selectedSection];selectedQuestion=Math.max(0,Math.min(selectedQuestion,(current?.questions.length||0)-1));
 draft.sections.forEach((s,i)=>{const b=builderButton(outline,(i+1)+'. '+(s.title||'Без названия')+' ('+s.questions.length+')',()=>{selectedSection=i;selectedQuestion=0;renderBuilder()},'builder-section-link');if(i===selectedSection)b.setAttribute('aria-current','true')});
 if(!current){builderElement(editor,'p','Добавьте первый раздел чек-листа.','desktop-empty');updateBuilderPreview();return}
 const bar=builderElement(editor,'div','','builder-row');builderElement(bar,'h3','Раздел '+(selectedSection+1));
 builderButton(bar,'↑',()=>moveSection(-1)).disabled=selectedSection===0;builderButton(bar,'↓',()=>moveSection(1)).disabled=selectedSection===draft.sections.length-1;
 builderButton(bar,'Удалить раздел',()=>{if(!confirm('Удалить раздел и его вопросы?'))return;draft.sections.splice(selectedSection,1);selectedQuestion=0;builderDirty=true;renderBuilder()},'builder-danger');
 const title=field(editor,'Название раздела',current.title,v=>{current.title=v;outline.children[selectedSection].textContent=(selectedSection+1)+'. '+(v||'Без названия')+' ('+current.questions.length+')';builderChanged()});title.maxLength=200;
 const list=builderElement(editor,'div','','builder-questions');current.questions.forEach((q,j)=>{const row=builderElement(list,'div','','builder-question-row');const button=builderButton(row,(j+1)+'. '+(q.text||'Новый вопрос'),()=>{selectedQuestion=j;renderBuilder()},'builder-question-link');if(j===selectedQuestion)button.setAttribute('aria-current','true');builderElement(row,'span',BUILDER_TYPES[q.type]||'Неизвестный тип','muted')});
 builderButton(editor,'＋ Добавить вопрос',()=>{current.questions.push({text:'',type:'yes_no_na',weight:1,required:true});selectedQuestion=current.questions.length-1;builderDirty=true;renderBuilder()});
 const q=current.questions[selectedQuestion];if(!q){updateBuilderPreview();return}
 const card=builderElement(editor,'div','','builder-question-settings'),head=builderElement(card,'div','','builder-row');builderElement(head,'h3','Вопрос '+(selectedQuestion+1));
 builderButton(head,'↑',()=>moveQuestion(-1)).disabled=selectedQuestion===0;builderButton(head,'↓',()=>moveQuestion(1)).disabled=selectedQuestion===current.questions.length-1;
 builderButton(head,'Копировать',()=>{current.questions.splice(selectedQuestion+1,0,structuredClone(q));selectedQuestion++;builderDirty=true;renderBuilder()});
 builderButton(head,'Удалить',()=>{if(!confirm('Удалить вопрос?'))return;current.questions.splice(selectedQuestion,1);builderDirty=true;renderBuilder()},'builder-danger');
 const label=builderElement(card,'label','Текст вопроса'),text=builderElement(label,'textarea');text.maxLength=1000;text.rows=3;text.value=q.text;text.oninput=()=>{q.text=text.value;list.children[selectedQuestion].querySelector('button').textContent=(selectedQuestion+1)+'. '+(q.text||'Новый вопрос');builderChanged()};
 const typeLabel=builderElement(card,'label','Тип ответа'),sel=builderElement(typeLabel,'select');sel.setAttribute('aria-label','Тип ответа');
 for(const [key,name] of Object.entries(BUILDER_TYPES)){const o=builderElement(sel,'option',name);o.value=key}sel.value=q.type;sel.onchange=()=>{q.type=sel.value;if(['text','photo'].includes(q.type)){q.weight=0;q.critical=false;q.create_task=false}if(['number','temperature'].includes(q.type)){q.lower??='';q.upper??=''}builderDirty=true;renderBuilder()};
 const evidenceOnly=['text','photo'].includes(q.type);
 if(['number','temperature'].includes(q.type)){for(const [key,name] of [['lower','Минимальное допустимое значение'],['upper','Максимальное допустимое значение']]){const x=field(card,name,q[key]??'',v=>{q[key]=v;builderChanged()});x.inputMode='decimal'}builderElement(card,'p','Значения вне диапазона считаются нарушением.','muted')}
 if(evidenceOnly)builderElement(card,'p','Доказательство без баллов. Не влияет на итоговую оценку.','muted');
 const weight=field(card,'Вес вопроса',q.weight,v=>{q.weight=v;builderChanged()},'number');weight.min=0;weight.max=100;weight.step=1;weight.disabled=evidenceOnly&&q.weight===0;
 const flags=builderElement(card,'div','','builder-flags');for(const [key,label] of [['required','Обязательный ответ'],['critical','Критический пункт'],['photo_required','Обязательное фото'],['create_task','Создавать задачу при нарушении'],['comment_required','Обязательный комментарий']]){const x=field(flags,label,q[key],v=>{q[key]=v;builderChanged()},'checkbox');if(evidenceOnly&&['critical','create_task'].includes(key)&&!q[key])x.disabled=true}
 if(!builderSupported(q))builderElement(card,'p','Укажите корректный диапазон либо установите для текста и фото вес 0 без критичности и автоматической задачи.','builder-warning');
 updateBuilderPreview();
}
function moveSection(delta){const i=selectedSection,j=i+delta;if(j<0||j>=draft.sections.length)return;[draft.sections[i],draft.sections[j]]=[draft.sections[j],draft.sections[i]];selectedSection=j;builderDirty=true;renderBuilder()}
function moveQuestion(delta){const qs=draft.sections[selectedSection].questions,i=selectedQuestion,j=i+delta;if(j<0||j>=qs.length)return;[qs[i],qs[j]]=[qs[j],qs[i]];selectedQuestion=j;builderDirty=true;renderBuilder()}
async function refreshTemplates(){const data=await api('templates');savedTemplates=data.templates;options($('templateList'),[['','Новый чек-лист'],...savedTemplates.map(t=>[t.id,t.title+' · v'+t.version])]);$('templateList').value=draft.id?String(draft.id):'';syncTemplateDelete()}
$('templates').onclick=async()=>{$('haccpPanel').hidden=true;$('tasksPanel').hidden=true;$('checksPanel').hidden=true;$('builder').hidden=false;$('title').textContent='Чек-листы';$('builderStatus').textContent='Загрузка…';try{await refreshTemplates();renderBuilder();$('builderStatus').textContent=''}catch(e){$('builderStatus').textContent=e.message}};
function canReplaceDraft(){return !builderSaving&&(!builderDirty||confirm('Несохранённые изменения будут потеряны. Продолжить?'))}
$('templateList').onchange=()=>{const t=savedTemplates.find(t=>String(t.id)===$('templateList').value);if(!canReplaceDraft()){$('templateList').value=draft.id?String(draft.id):'';return}draft=t?{...structuredClone(t.definition),id:t.id,version:t.version}:{title:'',sections:[]};selectedSection=selectedQuestion=0;builderDirty=false;renderBuilder()};
$('deleteTemplate').onclick=async()=>{if(!canManageReports||!draft.id||builderSaving)return;const t=savedTemplates.find(t=>t.id===draft.id);if(!t)return;if(!confirm('Удалить чек-лист «'+t.title+'»? Новые проверки по нему будут недоступны, регулярные назначения остановятся. Существующие проверки и отчёты сохранятся.'+(builderDirty?' Несохранённые изменения будут потеряны.':'')))return;const session=token;builderSaving=true;$('builder').setAttribute('inert','');syncTemplateDelete();$('builderStatus').textContent='Удаление…';try{await api('templates/delete',{id:t.id,version:draft.version});if(session!==token)return;draft={title:'',sections:[]};selectedSection=selectedQuestion=0;builderDirty=false;savedTemplates=savedTemplates.filter(x=>x.id!==t.id);options($('templateList'),[['','Новый чек-лист'],...savedTemplates.map(x=>[x.id,x.title+' · v'+x.version])]);$('templateList').value='';renderBuilder();$('builderStatus').textContent='Чек-лист удалён. История проверок сохранена.';try{await refreshTemplates()}catch(e){if(session===token)$('builderStatus').textContent='Чек-лист удалён. Не удалось обновить библиотеку.'}}catch(e){if(session===token)$('builderStatus').textContent=e.message==='version_conflict'?'Чек-лист изменён другим пользователем. Откройте актуальную версию перед удалением.':e.message==='forbidden'?'Недостаточно прав для удаления.':e.message}finally{builderSaving=false;$('builder').removeAttribute('inert');syncTemplateDelete()}};
$('newTemplate').onclick=()=>{if(!canReplaceDraft())return;draft={title:'',sections:[]};$('templateList').value='';selectedSection=selectedQuestion=0;builderDirty=false;renderBuilder()};
$('templateTitle').oninput=e=>{draft.title=e.target.value;builderChanged()};
$('addSection').onclick=()=>{if(draft.sections.length>=50){$('builderStatus').textContent='Не более 50 разделов.';return}draft.sections.push({title:'',questions:[]});selectedSection=draft.sections.length-1;selectedQuestion=0;builderDirty=true;renderBuilder()};
function validateBuilder(){if(!draft.title.trim())return 'Введите название чек-листа.';if(!draft.sections.length)return 'Добавьте раздел.';let count=0;for(const s of draft.sections){if(!s.title.trim()||!s.questions.length)return 'Укажите название каждого раздела и добавьте вопросы.';for(const q of s.questions){count++;if(!q.text.trim()||!Number.isInteger(q.weight)||q.weight<0||q.weight>100)return 'Заполните текст и вес каждого вопроса (0–100).';if(!builderSupported(q))return 'Проверьте диапазоны числовых вопросов и параметры вопросов-доказательств.'}}if(count>500)return 'Не более 500 вопросов.';return ''}
$('saveTemplate').onclick=async()=>{if(builderSaving)return;const validation=validateBuilder();if(validation){$('builderStatus').textContent=validation;return}const button=$('saveTemplate'),session=token,snapshot={...structuredClone(draft),receipt_required:draft.receipt_required===true};builderSaving=true;button.disabled=true;$('builder').setAttribute('inert','');$('builderStatus').textContent='Публикация…';try{const result=await api('templates/save',snapshot);if(session!==token)return;draft.id=result.id;draft.version=result.version;builderDirty=false;$('builderStatus').textContent='Опубликована версия '+result.version;await refreshTemplates()}catch(e){if(session===token)$('builderStatus').textContent=e.message==='version_conflict'?'Шаблон уже изменён другим пользователем. Ваши изменения сохранены в редакторе; сверните их с новой версией перед повторной публикацией.':e.message==='unsupported_template'?'Проверьте настройки типов вопросов.':e.message}finally{builderSaving=false;button.disabled=false;$('builder').removeAttribute('inert');syncTemplateDelete()}};
window.addEventListener('beforeunload',e=>{if(builderDirty){e.preventDefault();e.returnValue=''}});

function options(el,items){el.replaceChildren();for(const [value,label] of items){const o=document.createElement('option');o.value=value;o.textContent=label;el.append(o)}}
// CONTROL 5.4 — a single registry; no desktop assignment wizard.
let registryGeneration=0,registryMode='all',registryOffset=0,registrySearch='';
const registryLabels={all:'Все проверки',completed:'Проведённые',pending:'В процессе',trash:'Корзина',void:'Аннулированные'};
function closeRegistryDetail(){closeReportWindow();desktopReportGeneration++;reportManageGeneration++;const f=$('checkForm');f.replaceChildren();f.hidden=true}
async function openChecks(){
 $('haccpPanel').hidden=true;$('tasksPanel').hidden=true;$('builder').hidden=true;$('checksPanel').hidden=false;$('title').textContent='Проверки';$('checkStatus').textContent='';
 if(desktopWorkspace())return openCheckRegistry('all',0,'');
 closeRegistryDetail();const session=token,target=$('checkList');target.replaceChildren();
 try{const data=await api('checks');if(session!==token||$('checksPanel').hidden)return;for(const c of data.checks){const row=document.createElement('p');row.dataset.notificationSource=String(c.id);row.textContent=c.definition.title+' · '+(c.restaurant_name||c.restaurant_key)+' · '+(c.completed_at?rmScore(c.score):'В процессе');if(!c.completed_at&&c.can_complete!==false)action(row,'Открыть',()=>openCheck(c));else if(c.completed_at)action(row,'Фотографии',()=>showCheckPhotos(c));target.append(row)}}catch(e){if(session===token)$('checkStatus').textContent=e.message}
}
async function openCheckRegistry(mode=registryMode,offset=0,search=registrySearch){
 if(!desktopWorkspace()||$('checksPanel').hidden)return;
 if(!canManageReports&&['trash','void'].includes(mode))mode='all';
 registryMode=mode;registryOffset=offset;registrySearch=search;
 const generation=++registryGeneration,session=token,target=$('checkList');
 const current=()=>session===token&&generation===registryGeneration&&!$('checksPanel').hidden&&!$('app').hidden;
 closeRegistryDetail();target.replaceChildren();
 const root=rmNode(target,'section','','check-registry');
 const toolbar=rmNode(root,'div','','check-registry-toolbar'),tabs=rmNode(toolbar,'div','','check-registry-tabs');
 for(const [key,label] of Object.entries(registryLabels)){
  if(!canManageReports&&['trash','void'].includes(key))continue;
  const b=rmButton(tabs,label,()=>openCheckRegistry(key,0,search),$('checkStatus'));b.setAttribute('aria-pressed',String(key===mode))
 }
 const searchForm=rmNode(toolbar,'form','','check-registry-search'),field=rmNode(searchForm,'input');field.type='search';field.placeholder='Ресторан, аудит или номер';field.setAttribute('aria-label','Поиск проверок');field.maxLength=200;field.value=search;
 const find=rmNode(searchForm,'button','Найти');find.type='submit';searchForm.onsubmit=e=>{e.preventDefault();openCheckRegistry(mode,0,field.value.trim())};
 rmButton(toolbar,'Обновить',()=>openCheckRegistry(mode,offset,search),$('checkStatus'),'outline-button');
 const results=rmNode(root,'div','','check-registry-results');rmNode(results,'p','Загрузка проверок…','muted');
 const error=$('checkStatus');
 try{
  const data=await api('checks/registry',{mode,offset,search});if(!current())return;results.replaceChildren();
  if(!data.checks.length){rmNode(results,'p',mode==='trash'?'Корзина пуста.':'Нет проверок по выбранным условиям.','desktop-empty')}
  else{
   const wrap=rmNode(results,'div','','check-registry-table-wrap'),table=rmNode(wrap,'table','','check-registry-table'),head=rmNode(rmNode(table,'thead'),'tr');
   for(const name of ['Проверка','Ресторан','Дата / срок','Статус','Оценка','Действия']){const h=rmNode(head,'th',name);h.scope='col'}
   const tbody=rmNode(table,'tbody');
   for(const c of data.checks){
    const row=rmNode(tbody,'tr');row.dataset.notificationSource=String(c.id);
    const name=rmNode(row,'td');rmNode(name,'strong',c.title);rmNode(name,'small','№ '+c.id,'muted');
    rmNode(row,'td',c.restaurant_name);
    const date=rmNode(row,'td');rmNode(date,'span',rmDate(c.completed_at||c.due_at));rmNode(date,'small',c.completed_at?'Завершена':'Срок','muted');
    const status=rmNode(row,'td'),label=c.state==='trash'?'Удалена':c.state==='void'?'Аннулирована':c.state==='rework'?'На доработке':c.completed_at?'Проведена':'В процессе';
    rmNode(status,'span',label,'check-registry-badge '+(c.state==='active'&&c.completed_at?'done':c.state==='trash'||c.state==='void'?'archived':'pending'));
    rmNode(row,'td',rmScore(c.score),'check-registry-score');
    const actions=rmNode(rmNode(row,'td'),'div','','check-registry-actions');
    if(c.state==='active'&&c.completed_at){
     rmButton(actions,'Отчёт',()=>showDesktopReport(c),error,'outline-button');

    }
    if(canManageReports){
     if(c.completed_at||c.state==='rework')rmButton(actions,'История',()=>openManagedReport(c.id,mode),error,'outline-button');
     if(c.state==='trash'||c.state==='void')rmButton(actions,'Восстановить',()=>registryChange(c,'restore'),error,'outline-button');
     if(c.state!=='trash')rmButton(actions,'Удалить',()=>registryChange(c,'trash'),error,'check-registry-delete');
    }
    if(!actions.children.length)rmNode(actions,'span','—','muted');
   }
  }
  const pag=rmNode(results,'div','','check-registry-pagination');
  rmNode(pag,'span',data.checks.length?'Показано '+(offset+1)+'–'+(offset+data.checks.length):'0 проверок','muted');
  if(offset)rmButton(pag,'Назад',()=>openCheckRegistry(mode,Math.max(0,offset-100),search),error,'outline-button');
  if(data.more)rmButton(pag,'Далее',()=>openCheckRegistry(mode,offset+100,search),error,'outline-button');
  async function registryChange(c,action){
   if(!current())return;
   const remove=action==='trash';
   if(!window.confirm((remove?'Удалить проверку в корзину?':'Восстановить проверку?')+'\n'+c.title+' · '+c.restaurant_name+(remove?'\nЕё можно будет восстановить.':'')))return;
   if(!current())return;
   root.setAttribute('inert','');
   try{
    await api('reports/manage/change',{id:c.id,revision:c.revision,action,reason:remove?'Удаление из реестра проверок':'Восстановление из реестра проверок'});
    if(!current())return;
    await openCheckRegistry(mode,offset,search);
    if(session===token)$('checkStatus').textContent=remove?'Проверка удалена. Восстановление доступно в корзине.':'Проверка восстановлена.';
   }catch(e){if(current())error.textContent=e.message==='active_check_exists'?'У аудитора уже есть другая незавершённая проверка этого типа. Сначала завершите её или удалите.':e.message==='report_conflict'?'Проверка уже изменена. Обновите список.':e.message}
   finally{root.removeAttribute('inert')}
  }
 }catch(e){if(current()){results.replaceChildren();rmNode(results,'p','Не удалось загрузить проверки: '+e.message,'report-management-error')}}
}

function openCheck(c){const form=$('checkForm');form.replaceChildren();form.hidden=false;const answers={};const pending=new Set();for(const [i,sec] of c.definition.sections.entries()){const h=document.createElement('h3');h.textContent=sec.title;form.append(h);for(const [j,q] of sec.questions.entries()){const label=document.createElement('label');label.textContent=q.text;const select=document.createElement('select');options(select,[['','Выберите ответ'],['yes','Да'],['no','Нет'],...(!q.critical?[['na','Не применимо']]:[])]);select.required=!!(q.required||q.critical);select.onchange=()=>{if(select.value)answers[i+':'+j]=select.value;else delete answers[i+':'+j]};label.append(select);form.append(label);const photo=document.createElement('input');photo.type='file';photo.accept='image/jpeg,image/png';const note=document.createElement('p');note.textContent=q.photo_required?'Фото обязательно для ответа Да или Нет':'Фото по необходимости';form.append(note,photo);photo.onchange=async()=>{const file=photo.files[0];if(!file)return;if(file.size>5*1024*1024||!['image/jpeg','image/png'].includes(file.type)){note.textContent='Выберите JPG или PNG до 5 МБ';return}pending.add(photo);photo.disabled=true;const session=token;try{const encoded=await fileBase64(file);if(session!==token)throw new Error('Сессия завершена');await api('checks/photo',{id:c.id,question_key:i+':'+j,photo:encoded});note.textContent='Фото сохранено'}catch(e){note.textContent=e.message}finally{pending.delete(photo);photo.disabled=false}}}}const b=document.createElement('button');b.textContent='Завершить проверку';form.append(b);form.onsubmit=async e=>{e.preventDefault();if(pending.size){$('checkStatus').textContent='Дождитесь загрузки фотографий';return}b.disabled=true;try{const result=await api('checks/complete',{id:c.id,answers});await openChecks();$('checkStatus').textContent='Проверка сохранена. Оценка: '+(result.score===null?'без оценки':result.score+'%')+'; нарушения: '+result.violations}catch(e){$('checkStatus').textContent=e.message}finally{b.disabled=false}}}
$('checks').onclick=openChecks;


let taskGeneration=0;
const taskActions={assign:'Назначение',start:'Взято в работу',submit:'Отправлено на проверку',approve:'Принято',return:'Возвращено'};
async function openTasks(){
 $('haccpPanel').hidden=true;$('builder').hidden=true;$('checksPanel').hidden=true;$('tasksPanel').hidden=false;$('title').textContent='Задачи';$('taskBoard').replaceChildren();$('taskStatus').textContent='Загрузка…';
 const g=++taskGeneration,session=token,current=()=>g===taskGeneration&&session===token&&!$('tasksPanel').hidden;
 try{const data=await api('tasks');if(!current())return;const board=$('taskBoard');$('taskStatus').textContent='';board.classList.add('correction-board');
 for(const [status,label] of [['new','Новые'],['in_progress','В работе'],['review','На проверке'],['closed','Закрытые']]){
 const col=document.createElement('section');col.className='correction-column';const rows=data.tasks.filter(x=>x.status===status),h=document.createElement('h3');h.textContent=label+' · '+rows.length;col.append(h);
 for(const t of rows){const box=document.createElement('fieldset');box.dataset.notificationSource=String(t.id);box.className='correction-card';
 const p=document.createElement('strong');p.textContent=t.description;box.append(p);const meta=document.createElement('p');meta.className='muted';meta.textContent=(t.restaurant_name||t.restaurant_key)+' · '+(t.critical?'Критическое · ':'')+(t.overdue?'Просрочено · ':'')+(t.due_at?new Date(t.due_at).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК':'Без срока');box.append(meta);
 const assigned=document.createElement('p');assigned.className='muted';assigned.textContent=t.assignee_id?'Ответственный назначен':'Ответственный не назначен';box.append(assigned);
 const detail=document.createElement('div');box.append(detail);let loaded=false,loading=false;
 const run=async(action,extra={})=>{if(loading||!current())return;loading=true;box.setAttribute('inert','');try{await api('tasks/change',{id:t.id,action,...extra});if(current())await openTasks()}catch(e){if(current())$('taskStatus').textContent=e.message}finally{loading=false;box.removeAttribute('inert')}};
 action(box,'Открыть задачу',async()=>{if(loaded||loading||!current())return;loading=true;try{const evidence=await api('tasks/evidence',{id:t.id});if(!current())return;detail.replaceChildren();await renderCorrectionEvidence(t,evidence,detail,session,current);if(!current())return;
 if(data.manager&&['new','in_progress'].includes(status)){
 const catalog=await api('tasks/assignees',{id:t.id});if(!current())return;const l=document.createElement('label');l.textContent='Ответственный';const sel=document.createElement('select');options(sel,[['','Выберите сотрудника'],...catalog.assignees.map(r=>[r.id,r.name+(r.position?' · '+r.position:'')])]);if(t.assignee_id)sel.value=String(t.assignee_id);l.append(sel);detail.append(l);
 let due='';const input=field(detail,'Срок по местному времени устройства','',v=>due=v,'datetime-local');if(t.due_at){const d=new Date(t.due_at);d.setMinutes(d.getMinutes()-d.getTimezoneOffset());input.value=d.toISOString().slice(0,16);due=input.value}
 action(detail,'Сохранить назначение',()=>{if(!sel.value||!due){$('taskStatus').textContent='Укажите сотрудника и срок.';return}run('assign',{assignee_id:sel.value,due_at:new Date(due).toISOString()})});
 }
 if(data.manager&&String(t.assignee_id)!==String(data.user_id)&&status==='review'){let comment='';field(detail,'Комментарий к приёмке или причина возврата','',v=>comment=v);action(detail,'Принять исправление',()=>run('approve',{comment}));action(detail,'Вернуть на доработку',()=>{if(!comment.trim()){$('taskStatus').textContent='Укажите причину возврата.';return}run('return',{comment})})}
 if(String(t.assignee_id)===String(data.user_id)&&['new','in_progress'].includes(status)){const link=document.createElement('a');link.href='/control/mobile';link.textContent='Выполнить исправление на телефоне';detail.append(link)}
 loaded=true;}catch(e){if(current())$('taskStatus').textContent=e.message}finally{loading=false}});
 col.append(box)}if(!rows.length){const p=document.createElement('p');p.className='muted';p.textContent='Нет задач';col.append(p)}board.append(col)}
 }catch(e){if(current())$('taskStatus').textContent=e.message}
}
async function renderCorrectionEvidence(t,evidence,target,session,current){
 const h=document.createElement('h4');h.textContent='Фото до / после';target.append(h);
 const items=[...(evidence.before_photos||(evidence.before?[evidence.before]:[])).map(p=>({...p,kind:'before',label:'До исправления'})),...evidence.after.map(p=>({...p,kind:'after',label:'После исправления'}))];
 if(!evidence.before){const p=document.createElement('p');p.textContent='Исходное фото не приложено.';p.className='muted';target.append(p)}
 for(const item of items){const row=document.createElement('div');row.className='correction-photo';const label=document.createElement('p');label.textContent=item.label+' · '+new Date(item.created_at).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'});row.append(label);target.append(row);
 let done=false;action(row,'Показать фото',async()=>{if(done||!current())return;done=true;try{const r=await fetch('/api/control/tasks/evidence/photo',{method:'POST',headers:{...controlRequestHeaders(session),'Content-Type':'application/json'},body:JSON.stringify({id:t.id,kind:item.kind,photo_id:item.id}),cache:'no-store'});if(!r.ok)throw Error('Фото недоступно');const blob=await r.blob();const encoded=await fileBase64(blob);if(!current()||!row.isConnected)return;const img=document.createElement('img');img.alt=item.label;img.src='data:'+blob.type+';base64,'+encoded;row.append(img)}catch(e){done=false;if(current())$('taskStatus').textContent=e.message}})}
 const history=document.createElement('h4');history.textContent='История действий';target.append(history);for(const item of evidence.history){const p=document.createElement('p');p.className='correction-history';p.textContent=(taskActions[item.action]||'Действие')+' · '+new Date(item.created_at).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+(item.comment?' — '+item.comment:'');target.append(p)}
}
$('tasks').onclick=openTasks;

const kindLabels={fridge:'Холодильник',freezer:'Морозильник',food_temperature:'Температура продукции',fryer_oil:'Фритюрное масло',equipment:'Контроль оборудования'};
async function openHaccp(){
 for(const id of ['builder','checksPanel','tasksPanel'])$(id).hidden=true;
 $('haccpPanel').hidden=false;$('title').textContent='ХАССП';for(const id of ['haccpCreate','haccpList','haccpHistory'])$(id).replaceChildren();
 try{const data=await api('haccp/equipment');
 if(data.manager){const box=$('haccpCreate');const rest=document.createElement('select'),kind=document.createElement('select');const rs=await api('restaurants');options(rest,rs.restaurants.map(x=>[x.key,x.name]));options(kind,Object.entries(kindLabels));const fields=document.createElement('div');fields.className='management-field-grid';box.append(fields);labelledSelect(fields,'Ресторан',rest);labelledSelect(fields,'Тип точки контроля',kind);let name='',lower='',upper='';field(fields,'Название оборудования или точки контроля','',v=>name=v).closest('label').classList.add('management-wide');field(fields,'Нижняя граница','',v=>lower=v);field(fields,'Верхняя граница','',v=>upper=v);action(box,'Добавить точку контроля',async()=>{try{await api('haccp/equipment/save',{restaurant_key:rest.value,kind:kind.value,name,lower_limit:lower,upper_limit:upper});await openHaccp();$('haccpStatus').textContent='Точка добавлена'}catch(e){$('haccpStatus').textContent=e.message}})}
 for(const e of data.equipment){const box=document.createElement('fieldset');box.dataset.notificationSource=String(e.id);const h=document.createElement('legend');h.textContent=e.name+' · '+e.restaurant_key;box.append(h);const p=document.createElement('p');p.textContent=kindLabels[e.kind]+' · Норматив: '+e.lower_limit+' — '+e.upper_limit+' '+e.unit+' · Последнее: '+(e.last_value??'нет данных')+(e.last_deviation?' · Отклонение':'');box.append(p);let value='',comment='';field(box,'Показание ('+e.unit+')','',v=>value=v);field(box,'Комментарий','',v=>comment=v);action(box,'Записать',async()=>{try{const result=await api('haccp/readings/add',{equipment_id:e.id,value,comment});await openHaccp();$('haccpStatus').textContent=result.deviation?'Записано отклонение':'Показание сохранено'}catch(err){$('haccpStatus').textContent=err.message}});action(box,'История',()=>showReadings(e));$('haccpList').append(box)}
 }catch(e){$('haccpStatus').textContent=e.message}
}
function showReadings(e){const box=$('haccpHistory');box.replaceChildren();const h=document.createElement('h3');h.textContent='Журнал: '+e.name;box.append(h);const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'}).format(new Date());let start=today,end=today;field(box,'Начало',today,v=>start=v,'date');field(box,'Конец',today,v=>end=v,'date');const results=document.createElement('div');action(box,'Показать',async()=>{try{const data=await api('haccp/readings',{equipment_id:e.id,start,end});results.replaceChildren();for(const r of data.readings){const p=document.createElement('p');p.textContent=new Date(r.recorded_at).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' · '+r.value+' '+e.unit+' · '+(r.deviation?'Отклонение':'Норма')+' · ID сотрудника '+r.recorded_by+' · '+r.comment;results.append(p)}if(!data.readings.length)results.textContent='Нет записей';if(data.truncated)results.append('Показаны последние 1000 записей')}catch(err){results.textContent=err.message}});box.append(results)}
$('haccp').onclick=openHaccp;

for(const id of ['home','rests','templates','checks','tasks','haccp'])$(id).addEventListener('click',()=>{$('schedulePanel').hidden=true});
async function openSchedule(){
 for(const id of ['builder','checksPanel','tasksPanel','haccpPanel'])$(id).hidden=true;
 $('schedulePanel').hidden=false;$('title').textContent='Планировщик';$('scheduleCreate').replaceChildren();$('scheduleList').replaceChildren();
 try{const data=await api('schedules');for(const s of data.schedules){const box=document.createElement('fieldset');const p=document.createElement('p');p.textContent=s.title+' · '+s.restaurant_key+' · '+({daily:'Ежедневно',weekly:'Еженедельно',monthly:'Ежемесячно'}[s.frequency])+' · '+new Date(s.next_due).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК · '+(s.active?'Активно':'Остановлено');box.append(p);if(s.active)action(box,'Остановить',async()=>{try{await api('schedules/pause',{id:s.id});await openSchedule()}catch(e){$('scheduleStatus').textContent=e.message}});$('scheduleList').append(box)}
 try{const t=await api('templates'),r=await api('restaurants');const box=$('scheduleCreate'),rest=document.createElement('select'),tpl=document.createElement('select'),freq=document.createElement('select');options(rest,r.restaurants.map(x=>[x.key,x.name]));options(tpl,t.templates.map(x=>[x.id+':'+x.version,x.title+' v'+x.version]));options(freq,[['daily','Ежедневно'],['weekly','Еженедельно'],['monthly','Ежемесячно']]);const fields=document.createElement('div');fields.className='management-field-grid';box.append(fields);labelledSelect(fields,'Ресторан',rest);labelledSelect(fields,'Чек-лист',tpl);labelledSelect(fields,'Периодичность',freq);let due='';field(fields,'Первый срок (МСК)','',v=>due=v,'datetime-local');action(box,'Создать расписание',async()=>{try{const [id,version]=tpl.value.split(':').map(Number);await api('schedules/save',{restaurant_key:rest.value,template_id:id,version,frequency:freq.value,next_due:due+':00+03:00'});await openSchedule()}catch(e){$('scheduleStatus').textContent=e.message}})}catch(e){if(e.status!==403)throw e}
 }catch(e){$('scheduleStatus').textContent=e.message}
}
$('schedule').onclick=openSchedule;

for(const id of ['home','rests','templates','checks','tasks','haccp','schedule'])$(id).addEventListener('click',()=>{$('academyPanel').hidden=true});
async function refreshAcademy(){const results=$('academyResults');results.replaceChildren();try{const key=$('academyRest').value;const data=await api('academy/statistics',key?{restaurant_key:key}:{});$('academyStatus').textContent='Опубликованных курсов: '+data.published_courses+(data.truncated?' · Показаны первые 1000 сотрудников':'');for(const u of data.employees){const p=document.createElement('p');p.textContent=(u.full_name||'Сотрудник')+' · '+(u.restaurant_key||'Без ресторана')+' · Курсов с попытками: '+u.attempted_courses+' · Сдано: '+u.passed_courses+' · Попыток: '+u.attempts;results.append(p)}if(!data.employees.length)results.textContent='Нет сотрудников'}catch(e){$('academyStatus').textContent=e.message}}
$('academyStats').onclick=async()=>{for(const id of ['builder','checksPanel','tasksPanel','haccpPanel','schedulePanel'])$(id).hidden=true;$('academyPanel').hidden=false;$('title').textContent='Академия';try{const r=await api('restaurants');options($('academyRest'),[['','Все доступные рестораны'],...r.restaurants.map(x=>[x.key,x.name])]);await refreshAcademy()}catch(e){$('academyStatus').textContent=e.message}};
$('academyRefresh').onclick=refreshAcademy;

const docCategories={standards:'Стандарты',instructions:'Инструкции',technology:'Технологические регламенты',sanitation:'Санитарные требования',equipment:'Оборудование',other:'Прочее'};
for(const id of ['home','rests','templates','checks','tasks','haccp','schedule','academyStats'])$(id).addEventListener('click',()=>{$('documentsPanel').hidden=true});
async function editDocument(doc=null){
 const box=$('documentsEditor');box.replaceChildren();const rs=await api('restaurants');const category=document.createElement('select'),rest=document.createElement('select');options(category,Object.entries(docCategories));options(rest,[['','Вся сеть'],...rs.restaurants.map(r=>[r.key,r.name])]);box.append(category,rest);let title=doc?.title||'';field(box,'Название',title,v=>title=v);const content=document.createElement('textarea');content.rows=12;content.style.width='100%';content.value=doc?.content||'';content.setAttribute('aria-label','Текст документа');box.append(content);if(doc){category.value=doc.category;rest.value=doc.restaurant_key||'';category.disabled=rest.disabled=true}
 action(box,'Опубликовать редакцию',async()=>{try{await api('documents/save',{title,content:content.value,category:category.value,restaurant_key:rest.value||null,...(doc?{id:doc.document_id,version:doc.version}:{})});await openDocuments();$('documentsStatus').textContent='Редакция опубликована'}catch(e){$('documentsStatus').textContent=e.message}});
}
async function openDocuments(){
 for(const id of ['builder','checksPanel','tasksPanel','haccpPanel','schedulePanel','academyPanel'])$(id).hidden=true;
 $('documentsPanel').hidden=false;$('title').textContent='База знаний';for(const id of ['documentsEditor','documentsList','documentsRead'])$(id).replaceChildren();
 try{const data=await api('documents');if(data.editor)action($('documentsEditor'),'Новый документ',()=>editDocument().catch(e=>$('documentsStatus').textContent=e.message));for(const d of data.documents){const box=document.createElement('fieldset');const p=document.createElement('p');p.textContent=d.title+' · '+docCategories[d.category]+' · v'+d.version+' · '+(d.acknowledged_at?'Ознакомлен':'Не ознакомлен');box.append(p);action(box,'Читать',async()=>{try{const result=await api('documents/read',{version_id:d.version_id});const doc=result.document;const target=$('documentsRead');target.replaceChildren();const h=document.createElement('h3');h.textContent=doc.title;const body=document.createElement('div');body.style.whiteSpace='pre-wrap';body.textContent=doc.content;target.append(h,body);if(!d.acknowledged_at)action(target,'Подтверждаю ознакомление',async()=>{try{await api('documents/acknowledge',{version_id:d.version_id});await openDocuments()}catch(e){$('documentsStatus').textContent=e.message}});if(data.editor)action(target,'Новая редакция',()=>editDocument(doc).catch(e=>$('documentsStatus').textContent=e.message))}catch(e){$('documentsStatus').textContent=e.message}});$('documentsList').append(box)}if(data.truncated)$('documentsStatus').textContent='Показаны первые 500 документов'}catch(e){$('documentsStatus').textContent=e.message}
}
$('documents').onclick=openDocuments;

function fileBase64(file){return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(new Error('Ошибка чтения файла'));reader.readAsDataURL(file)})}
async function showCheckPhotos(c){const form=$('checkForm');form.replaceChildren();form.hidden=false;const session=token;try{const data=await api('checks/photos',{id:c.id});if(session!==token)return;if(!data.photos.length)form.textContent='Фотографий нет';for(const p of data.photos){const row=document.createElement('p');row.textContent='Вопрос '+p.question_key+' · '+new Date(p.created_at).toLocaleString();action(row,'Посмотреть',async()=>{try{if(session!==token)return;const r=await fetch('/api/control/photos/'+p.id,{headers:controlRequestHeaders(session)});if(!r.ok)throw new Error('Фото недоступно');const blob=await r.blob();if(session!==token||!row.isConnected)return;const encoded=await fileBase64(blob);if(session!==token||!row.isConnected)return;const img=document.createElement('img');img.style.maxWidth='100%';img.alt='Фото проверки';img.src='data:'+blob.type+';base64,'+encoded;row.append(img)}catch(e){$('checkStatus').textContent=e.message}});form.append(row)}}catch(e){$('checkStatus').textContent=e.message}}

async function showTaskPhotos(t,box){const session=token;try{const data=await api('tasks/photos',{id:t.id});if(session!==token||!box.isConnected)return;const panel=document.createElement('div');box.append(panel);const items=[...(data.before_photos||(data.before?[data.before]:[])).map(p=>({...p,label:'До устранения',path:'photos/'})),...data.after.map(p=>({...p,label:'После устранения',path:'task-photos/'}))];if(!items.length)panel.textContent='Фотографий нет';for(const p of items){const row=document.createElement('p');row.textContent=p.label+' · '+new Date(p.created_at).toLocaleString()+' · ID автора: '+p.uploaded_by;panel.append(row);action(row,'Посмотреть',async()=>{try{if(session!==token)return;const r=await fetch('/api/control/'+p.path+p.id,{headers:controlRequestHeaders(session)});if(!r.ok)throw new Error('Фото недоступно');const blob=await r.blob();const encoded=await fileBase64(blob);if(session!==token||!row.isConnected)return;const img=document.createElement('img');img.alt=p.label;img.style.maxWidth='100%';img.src='data:'+blob.type+';base64,'+encoded;row.append(img)}catch(e){$('taskStatus').textContent=e.message}})}}catch(e){$('taskStatus').textContent=e.message}}

const analyticsViews={
 overview:['Оперативный обзор','Оценки, проверки и то, что требует внимания.'],
 comparison:['Сравнение','Оценки ресторанов и территорий за одинаковые по длине периоды.'],
 corrections:['Устранение нарушений','Исправления по задачам, созданным за выбранный период.']
};
const analyticsTabs=[...document.querySelectorAll('#analyticsPanel [data-analytics-view]')];
const analyticsFormat=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2});
let analyticsGeneration=0,analyticsView='overview',analyticsData=null,analyticsSort='risk';
function analyticsElement(parent,tag,text='',cls=''){
 const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;parent.append(e);return e;
}
const analyticsNumber=v=>typeof v==='number'&&Number.isFinite(v);
const analyticsValue=(v,suffix='')=>analyticsNumber(v)?analyticsFormat.format(v)+suffix:'Нет данных';
function analyticsDelta(a,b,suffix=''){
 if(!analyticsNumber(a)||!analyticsNumber(b))return 'Нет сравнения';
 const n=Math.round((a-b)*100)/100;
 return (n>0?'+':n<0?'−':'')+analyticsFormat.format(Math.abs(n))+suffix;
}
function analyticsActive(session,generation){
 return !!session&&session===token&&generation===analyticsGeneration&&!$('analyticsPanel').hidden;
}
function selectAnalytics(view,focus=false){
 if(!Object.hasOwn(analyticsViews,view))return;
 analyticsView=view;
 $('analyticsHeading').textContent=analyticsViews[view][0];
 $('analyticsDescription').textContent=analyticsViews[view][1];
 for(const tab of analyticsTabs){
  const active=tab.dataset.analyticsView===view;
  tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;
  if(active){$('analyticsResults').setAttribute('aria-labelledby',tab.id);if(focus)tab.focus();}
 }
 renderAnalyticsView();
}
for(const [i,tab] of analyticsTabs.entries()){
 tab.addEventListener('click',()=>selectAnalytics(tab.dataset.analyticsView));
 tab.addEventListener('keydown',e=>{
  const last=analyticsTabs.length-1;
  const target={ArrowLeft:(i+last)%analyticsTabs.length,ArrowRight:(i+1)%analyticsTabs.length,Home:0,End:last}[e.key];
  if(target===undefined)return;e.preventDefault();selectAnalytics(analyticsTabs[target].dataset.analyticsView,true);
 });
}
$('analytics').onclick=async()=>{
 for(const element of document.querySelectorAll('main > section[id]'))element.hidden=true;
 $('analyticsPanel').hidden=false;$('title').textContent='Аналитика';
 const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'}).format(new Date());
 $('analyticsStart').value=today.slice(0,8)+'01';$('analyticsEnd').value=today;
 const session=token,generation=++analyticsGeneration;
 analyticsData=null;analyticsSort='risk';$('analyticsResults').removeAttribute('aria-busy');selectAnalytics('overview');
 $('analyticsStatus').textContent='Загрузка…';$('analyticsRest').disabled=true;$('analyticsRefresh').disabled=true;
 try{
  const catalog=await api('restaurants');
  if(!analyticsActive(session,generation))return;
  options($('analyticsRest'),[['','Все доступные рестораны'],...catalog.restaurants.map(x=>[x.key,x.name])]);
  $('analyticsRest').disabled=false;
  await refreshAnalytics();
 }catch(e){if(analyticsActive(session,generation)){$('analyticsStatus').textContent=e.message;$('analyticsRefresh').disabled=false;}}
};
for(const el of document.querySelectorAll('aside button:not(#analytics)'))el.addEventListener('click',()=>{
 analyticsGeneration++;analyticsData=null;$('analyticsPanel').hidden=true;$('analyticsResults').replaceChildren();
});
$('analyticsFilters').addEventListener('submit',e=>{e.preventDefault();refreshAnalytics();});
async function refreshAnalytics(){
 const session=token,generation=++analyticsGeneration;
 analyticsData=null;renderAnalyticsView();$('analyticsStatus').textContent='Загрузка…';
 $('analyticsRefresh').disabled=true;$('analyticsResults').setAttribute('aria-busy','true');
 const filter={start:$('analyticsStart').value,end:$('analyticsEnd').value,restaurant_key:$('analyticsRest').value||null};
 try{
  const [data,trends,rating,corrections]=await Promise.all([api('analytics',filter),api('analytics/trends',filter),api('analytics/rating',filter),api('analytics/corrections',filter)]);
  if(!analyticsActive(session,generation))return;
  const previousFilter={...filter,start:trends.previous_start,end:trends.previous_end};
  const prior={summary:null,trends:null};
  if(previousFilter.start&&previousFilter.end){
   const [summary,trend]=await Promise.allSettled([api('analytics',previousFilter),api('analytics/trends',previousFilter)]);
   if(!analyticsActive(session,generation))return;
   prior.summary=summary.status==='fulfilled'?summary.value:null;
   prior.trends=trend.status==='fulfilled'?trend.value:null;
  }
  analyticsData={data,trends,rating,corrections,prior};
  $('analyticsStatus').textContent='Проверки — за выбранный период. Просрочено сейчас — на текущий момент.';
  renderAnalyticsView();
 }catch(e){if(analyticsActive(session,generation))$('analyticsStatus').textContent=e.message;}
 finally{
  if(analyticsActive(session,generation)){$('analyticsRefresh').disabled=false;$('analyticsResults').removeAttribute('aria-busy');}
 }
}
function analyticsKpis(out,summary,trends){
 const grid=analyticsElement(out,'div','','analytics-metric-grid analytics-kpi-grid');
 const metrics=[
  ['Средняя оценка',analyticsValue(summary.average_score,'%'),analyticsNumber(trends.current.average_score)&&analyticsNumber(trends.previous.average_score)?analyticsDelta(trends.current.average_score,trends.previous.average_score,' п.п.')+' · к прошлому периоду':'Нет сравнения',''],
  ['Проверки за период',analyticsValue(summary.completed),analyticsDelta(trends.current.completed,trends.previous.completed)+' · к прошлому периоду',''],
  ['Критические задачи',analyticsValue(summary.critical_tasks),'Созданы за период',summary.critical_tasks>0?'analytics-risk':''],
  ['Просрочено сейчас',analyticsValue(summary.overdue_now),'Все незакрытые с истёкшим сроком',summary.overdue_now>0?'analytics-risk':'']
 ];
 for(const [name,value,note,tone] of metrics){
  const card=analyticsElement(grid,'div','','analytics-metric '+tone);
  analyticsElement(card,'span',name,'muted');
  analyticsElement(card,'strong',value);
  analyticsElement(card,'small',note,'muted');
 }
}
function analyticsPlot(parent,current,previous){
 analyticsElement(parent,'h3','Динамика оценок');
 const have=rows=>rows.some(row=>analyticsNumber(row.average_score));
 if(!have(current)&&!have(previous)){analyticsElement(parent,'p','Нет оценок за доступные периоды.','analytics-empty');return;}
 const legend=analyticsElement(parent,'div','','analytics-legend');
 analyticsElement(legend,'span','Этот период','analytics-key-current');
 if(have(previous))analyticsElement(legend,'span','Прошлый период','analytics-key-previous');
 const ns='http://www.w3.org/2000/svg';
 function add(tag,attrs={},label=''){
  const e=document.createElementNS(ns,tag);for(const [key,value] of Object.entries(attrs))e.setAttribute(key,String(value));
  if(label)e.textContent=label;svg.append(e);return e;
 }
 const svg=document.createElementNS(ns,'svg');
 svg.setAttribute('viewBox','0 0 640 230');svg.setAttribute('role','img');
 svg.setAttribute('aria-label','Динамика средней оценки в процентах по дням периода. Пропуски означают отсутствие оценок.');
 svg.classList.add('analytics-line-chart');parent.append(svg);
 const last=Math.max(current.length,previous.length)-1,x=i=>last>0?48+i*570/last:333,y=v=>188-Math.max(0,Math.min(100,v))*1.68;
 for(const v of [0,25,50,75,100]){
  add('line',{x1:48,x2:618,y1:y(v),y2:y(v),class:'analytics-chart-grid'});
  add('text',{x:40,y:y(v)+4,'text-anchor':'end',class:'analytics-chart-label'},v+'%');
 }
 for(const i of new Set([0,Math.floor(last/2),last])){
  const day=current[i]?.date;
  if(day)add('text',{x:x(i),y:217,'text-anchor':'middle',class:'analytics-chart-label'},day.slice(8)+'.'+day.slice(5,7));
 }
 function series(rows,cls){
  let run=[];
  function flush(){
   if(run.length===1){const [cx,cy]=run[0];add('circle',{cx,cy,r:3,class:cls});}
   if(run.length>1)add('polyline',{points:run.map(p=>p.join(',')).join(' '),class:cls});
   run=[];
  }
  rows.forEach((v,i)=>{if(analyticsNumber(v.average_score))run.push([x(i),y(v.average_score)]);else flush();});flush();
 }
 series(previous,'analytics-chart-previous');series(current,'analytics-chart-current');
 const summary=analyticsElement(parent,'p','','muted analytics-trend-summary');
 summary.textContent='Средняя оценка менялась в дни, когда были проверки. Пропуски не считаются нулём.';
}
function analyticsRestaurantButton(cell,row){
 const button=analyticsElement(cell,'button',row.name,'analytics-inline-action');button.type='button';
 button.addEventListener('click',()=>{
  const select=$('analyticsRest');
  if([...select.options].some(o=>o.value===row.restaurant_key)){
   select.value=row.restaurant_key;selectAnalytics('comparison');refreshAnalytics();
  }
 });
}
function analyticsAttention(parent,rows){
 analyticsElement(parent,'h3','Требует внимания');
 analyticsElement(parent,'p','Просроченные задачи по ресторанам сейчас','muted');
 const risky=rows.filter(r=>r.overdue_now>0).sort((a,b)=>b.overdue_now-a.overdue_now||a.name.localeCompare(b.name,'ru')).slice(0,5);
 if(!risky.length){analyticsElement(parent,'p','Нет просроченных задач.','analytics-empty');return;}
 const list=analyticsElement(parent,'ul','','analytics-attention-list');
 for(const row of risky){
  const li=analyticsElement(list,'li');
  analyticsRestaurantButton(li,row);
  analyticsElement(li,'strong',String(row.overdue_now),'analytics-danger');
 }
}
function analyticsRestaurants(parent,rows,priorRows,compact=false){
 analyticsElement(parent,'h3',compact?'Точки с проверками':'Рейтинг по средней оценке проверок');
 if(!rows.length){analyticsElement(parent,'p','Нет доступных ресторанов.','analytics-empty');return;}
 const prior=new Map(priorRows.map(r=>[r.restaurant_key,r.average_score]));
 let ordered=[...rows];
 if(compact)ordered=ordered.filter(r=>r.completed>0||r.overdue_now>0);
 const scoreSort=(a,b)=>Number(!analyticsNumber(a.average_score))-Number(!analyticsNumber(b.average_score))||
                         (b.average_score??0)-(a.average_score??0)||a.name.localeCompare(b.name,'ru');
 ordered.sort(analyticsSort==='score'&&!compact?scoreSort:(a,b)=>b.overdue_now-a.overdue_now||b.critical_tasks-a.critical_tasks||scoreSort(a,b));
 if(compact)ordered=ordered.slice(0,6);
 if(!ordered.length){analyticsElement(parent,'p','За период нет проверок и текущих просрочек.','analytics-empty');return;}
 if(!compact){
  const label=analyticsElement(parent,'label','Сортировка ','analytics-sort');
  const select=analyticsElement(label,'select');
  options(select,[['risk','Сначала просроченные'],['score','Сначала высокая оценка']]);select.value=analyticsSort;
  select.addEventListener('change',()=>{analyticsSort=select.value;renderAnalyticsView();$('analyticsResults').querySelector('.analytics-sort select')?.focus();});
 }
 const wrap=analyticsElement(parent,'div','','analytics-table-wrap');wrap.tabIndex=0;
 wrap.setAttribute('role','region');wrap.setAttribute('aria-label','Таблица ресторанов');
 const table=analyticsElement(wrap,'table','','analytics-table'),head=analyticsElement(analyticsElement(table,'thead'),'tr');
 for(const title of ['Ресторан','Оценка','К прошлому периоду','Проверки','Критические','Просрочено сейчас']){
  analyticsElement(head,'th',title).scope='col';
 }
 const body=analyticsElement(table,'tbody');
 for(const row of ordered){
  const tr=analyticsElement(body,'tr');const cell=analyticsElement(tr,'th');cell.scope='row';analyticsRestaurantButton(cell,row);
  analyticsElement(tr,'td',analyticsValue(row.average_score,'%'));
  analyticsElement(tr,'td',analyticsDelta(row.average_score,prior.get(row.restaurant_key),' п.п.'));
  analyticsElement(tr,'td',analyticsValue(row.completed));analyticsElement(tr,'td',analyticsValue(row.critical_tasks),row.critical_tasks>0?'analytics-danger':'');
  analyticsElement(tr,'td',analyticsValue(row.overdue_now),row.overdue_now>0?'analytics-danger':'');
 }
}
function analyticsDetail(out,title){
 const details=analyticsElement(out,'details','','analytics-surface analytics-details');analyticsElement(details,'summary',title);return details;
}
function renderAnalyticsView(){
 const out=$('analyticsResults');
 out.replaceChildren();
 if(!analyticsData||$('analyticsPanel').hidden)return;
 const {data,trends,rating,corrections,prior}=analyticsData;
 const priorRows=prior.summary?.restaurants??[];
 if(analyticsView==='overview'){
  analyticsKpis(out,data.summary,trends);
  const split=analyticsElement(out,'div','','analytics-split');
  analyticsPlot(analyticsElement(split,'section','','analytics-surface'),trends.daily??[],prior.trends?.daily??[]);
  analyticsAttention(analyticsElement(split,'section','','analytics-surface analytics-attention'),data.restaurants);
  analyticsRestaurants(analyticsElement(out,'section','','analytics-surface'),data.restaurants,priorRows,true);
 }else if(analyticsView==='comparison'){
  analyticsRestaurants(analyticsElement(out,'section','','analytics-surface'),data.restaurants,priorRows);
  renderTerritoryAnalytics(analyticsDetail(out,'Территории'),data);
  renderControlRating(analyticsDetail(out,'Комплексный рейтинг'),rating);
  const trendsDetail=analyticsDetail(out,'Показатели ХАССП');
  for(const [key,label] of [['readings','Записи ХАССП'],['deviations','Отклонения ХАССП']]){
   analyticsElement(trendsDetail,'p',label+': '+analyticsValue(trends.current[key])+' · ранее '+analyticsValue(trends.previous[key]));
  }
 }else{
  renderCorrectionAnalytics(analyticsElement(out,'section','','analytics-surface'),corrections);
  const overdue=analyticsElement(out,'section','','analytics-surface analytics-attention');
  analyticsAttention(overdue,data.restaurants);
  const tasks=analyticsElement(overdue,'button','Открыть задачи','analytics-inline-action');tasks.type='button';
  tasks.addEventListener('click',()=>$('tasks').click());
 }
}

function renderCorrectionAnalytics(out,data){
 const el=(parent,tag,text='',cls='')=>{const x=document.createElement(tag);x.textContent=text;if(cls)x.className=cls;parent.append(x);return x};
 const panel=el(out,'section','','analytics-corrections');el(panel,'h3','Устранение нарушений');el(panel,'p','Задачи, созданные за период. Текущее состояние сравнивается с задачами предыдущего равного периода: '+data.previous_start+' — '+data.previous_end+'.','muted');
 const grid=el(panel,'div','','analytics-metric-grid'),fmt=(v,unit='')=>v==null?'Нет данных':Number(v).toLocaleString('ru-RU',{maximumFractionDigits:2})+unit;
 for(const [key,name,unit] of [['created','Создано задач',''],['closed','Принято исправлений',''],['closure_rate','Доля закрытых','%'],['on_time_rate','В срок (из задач с наступившим сроком)','%'],['average_hours','Среднее время до приёмки',' ч'],['overdue','Просрочено сейчас','']]){
  const box=el(grid,'div','','analytics-metric');el(box,'span',name,'muted');el(box,'strong',fmt(data.current[key],unit));el(box,'small','Ранее: '+fmt(data.previous[key],unit),'muted');
 }
 el(panel,'p','В работе или новые: '+data.current.open+' · На проверке: '+data.current.review+' · С наступившим сроком: '+data.current.due_matured+' · Принято в срок: '+data.current.on_time+' · Закрытые с известным временем приёмки: '+data.current.timed_closed,'muted');
 el(panel,'h3','Повторяющиеся нарушения');el(panel,'p','Одинаковый текст задач (без учёта регистра и крайних пробелов) в разных проверках одного ресторана. До '+data.repeat_limit+' строк. Нарушения без созданных задач не входят в расчёт.','muted');
 if(!data.repeated.length){el(panel,'p','Повторяющихся нарушений по этому правилу нет.','analytics-empty');return}
 const wrap=el(panel,'div','','analytics-table-wrap'),table=el(wrap,'table','','analytics-table'),head=el(el(table,'thead'),'tr');
 for(const name of ['Ресторан','Нарушение','Проверок','Критических задач','Не закрыто'])el(head,'th',name);
 const tbody=el(table,'tbody');for(const r of data.repeated){const row=el(tbody,'tr');for(const v of [r.name,r.description,r.checks,r.critical,r.unclosed])el(row,'td',String(v))}
}

function renderControlRating(out,data){const h=document.createElement('h3');h.textContent='Комплексный рейтинг ресторанов';out.append(h);const notice=document.createElement('p');notice.textContent='Академия — в разработке. Вес обучения 5% временно не учитывается; итоговый рейтинг недоступен до подключения всех направлений.';out.append(notice);const labels={audits:'Аудиты',checklists:'Чек-листы',haccp:'ХАССП',tasks:'Задачи в срок',learning:'Обучение — в разработке',mystery_guest:'Тайный гость'};for(const r of data.restaurants){const box=document.createElement('fieldset');const title=document.createElement('legend');title.textContent=r.name;box.append(title);const p=document.createElement('p');p.textContent=r.rating!==null?'Итоговый рейтинг: '+r.rating+'%':r.provisional===null?'Нет данных':'Предварительная оценка: '+r.provisional+'% (не итоговый рейтинг)';box.append(p);const coverage=document.createElement('p');coverage.textContent='Покрытие показателей: '+r.coverage+'%';box.append(coverage);for(const [key,weight] of Object.entries(data.weights)){const line=document.createElement('p');line.textContent=labels[key]+' (вес '+weight+'%): '+(r.components[key]===null?'Нет данных':r.components[key]+'%');box.append(line)}out.append(box)}}

function renderTerritoryAnalytics(out,data){const h=document.createElement('h3');h.textContent='Аналитика по ТУ';out.append(h);for(const t of data.territories){const box=document.createElement('fieldset');const title=document.createElement('legend');title.textContent=t.name;box.append(title);const p=document.createElement('p');p.textContent='Ресторанов: '+t.restaurants+' · Средняя оценка: '+(t.average_score===null?'Нет оценок':t.average_score+'%')+' · Проверок: '+t.completed+' · Задач: '+t.tasks_created+' · Критических: '+t.critical_tasks+' · Просрочено сейчас: '+t.overdue_now;box.append(p);for(const r of data.restaurants.filter(r=>r.territory_manager_id===t.manager_id)){action(box,r.name+' — '+(r.average_score===null?'нет оценок':r.average_score+'%'),()=>{$('analyticsRest').value=r.restaurant_key;refreshAnalytics()})}out.append(box)}}

let desktopReportGeneration=0;
let reportDialog=null;
function closeReportWindow(){
 if(!reportDialog)return;
 const dialog=reportDialog;reportDialog=null;
 desktopReportGeneration++;reportManageGeneration++;
 if(dialog.open)dialog.close();
 dialog.replaceChildren();dialog.remove();
}
function openReportWindow(label='Отчёт'){
 closeReportWindow();
 const dialog=document.createElement('dialog');dialog.className='control-report-window';dialog.setAttribute('aria-label',label);
 const top=rmNode(dialog,'div','','report-window-top');
 rmNode(top,'strong',label);
 const close=rmNode(top,'button','Закрыть','outline-button');close.type='button';close.onclick=closeReportWindow;
 const target=rmNode(dialog,'div','','report-window-content');document.body.append(dialog);reportDialog=dialog;
 dialog.addEventListener('cancel',e=>{e.preventDefault();closeReportWindow()});
 dialog.showModal();close.focus();
 return{dialog,target};
}
function returnAuditControls(target,c,current){
 const box=rmNode(target,'section','','report-return-controls'),error=rmNode(box,'p','','report-management-error');
 const form=rmNode(box,'div','','report-return-form');form.hidden=true;
 const trigger=rmButton(box,'Вернуть аудитору',()=>{form.hidden=false;trigger.hidden=true;reason.focus()},error,'outline-button');
 const label=rmNode(form,'label','Причина возврата'),reason=rmNode(label,'textarea');reason.maxLength=4000;reason.required=true;reason.placeholder='Что нужно исправить в визите?';
 rmButton(form,'Отправить на доработку',async()=>{
  if(!current())return;
  if(!reason.value.trim()){error.textContent='Укажите, что нужно исправить.';reason.focus();return}
  await api('reports/manage/change',{id:c.id,revision:c.revision,action:'rework',reason:reason.value.trim()});
  if(!current())return;
  closeReportWindow();await openCheckRegistry(registryMode,registryOffset,registrySearch);
  $('checkStatus').textContent='Визит возвращён аудитору на доработку.';
 },error);
 rmButton(form,'Отмена',()=>{form.hidden=true;trigger.hidden=false;reason.value='';error.textContent='';trigger.focus()},error,'outline-button');
}
async function showDesktopReport(c){
 const {dialog,target}=openReportWindow('Отчёт о визите'),session=token,generation=++desktopReportGeneration;
 const current=()=>session===token&&generation===desktopReportGeneration&&reportDialog===dialog&&dialog.open&&!$('checksPanel').hidden&&!$('app').hidden;
 target.textContent='Загрузка отчёта…';
 try{
  const {report}=await api('checks/report',{id:c.id});if(!current())return;
  target.replaceChildren();
  if(canManageReports&&c.state==='active'&&c.completed_at)returnAuditControls(target,c,current);
  const error=rmNode(target,'p','','report-management-error');error.setAttribute('role','alert');
  ControlReport.render(target,report,{token:controlPortal?'':session,headers:controlPortal?controlRequestHeaders(session):undefined,current,onError:e=>{if(current())error.textContent=e.message}});
 }catch(e){if(current())target.textContent=e.message}
}
new MutationObserver(()=>{if($('checksPanel').hidden||$('app').hidden)closeReportWindow()}).observe($('checksPanel'),{attributes:true,attributeFilter:['hidden']});
new MutationObserver(()=>{if($('app').hidden)closeReportWindow()}).observe($('app'),{attributes:true,attributeFilter:['hidden']});

(()=>{if(!desktopWorkspace())return;
const root=$('app'), panel=$('desktopOverview'), title=$('title');if(title.textContent==='Главная')title.textContent='Операционный обзор';const directory=document.querySelector('.restaurant-directory'), legacy=document.querySelector('.legacy-placeholder');
let generation=0, profile=null, queued=false,lastView='';
const icons={home:'⌘',checks:'☑',receipts:'▤',templates:'☰',schedule:'▦',tasks:'⚑',haccp:'♨',analytics:'⌁',rests:'⌂',controlSettings:'⚙',logout:'↪'};
const navSvg={"home":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><rect x=\"3\" y=\"3\" width=\"7\" height=\"7\" rx=\"1\"/><rect x=\"14\" y=\"3\" width=\"7\" height=\"7\" rx=\"1\"/><rect x=\"3\" y=\"14\" width=\"7\" height=\"7\" rx=\"1\"/><rect x=\"14\" y=\"14\" width=\"7\" height=\"7\" rx=\"1\"/></svg>","checks":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><rect x=\"5\" y=\"4\" width=\"14\" height=\"17\" rx=\"2\"/><path d=\"M9 4V2h6v2M8 12l3 3 5-6\"/></svg>","templates":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M4 5h16M4 12h16M4 19h16\"/></svg>","schedule":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><rect x=\"3\" y=\"5\" width=\"18\" height=\"16\" rx=\"2\"/><path d=\"M7 3v4M17 3v4M3 10h18\"/></svg>","tasks":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M5 21V4h14l-4 5 4 5H5\"/></svg>","haccp":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M10 14V5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0Z\"/><path d=\"M12 10v7\"/></svg>","analytics":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M3 3v18h18M6 15l4-5 4 3 6-7\"/></svg>","rests":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M3 10l2-6h14l2 6M3 10v2a3 3 0 0 0 6 0 3 3 0 0 0 6 0 3 3 0 0 0 6 0v-2M5 15v6h14v-6M10 21v-6h4v6\"/></svg>","logout":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M10 17l5-5-5-5M15 12H3M14 3h7v18h-7\"/></svg>"};navSvg.controlSettings='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/></svg>';navSvg.receipts='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 3h14v18l-3-2-4 2-4-2-3 2zM8 8h8M8 12h8M8 16h5"/></svg>';for(const id of Object.keys(icons))$(id).insertAdjacentHTML('afterbegin',navSvg[id]);
const names={'Главная':'Обзор','Операционный обзор':'Обзор','Проверки':'Проверки','Чеки':'Чеки','Чек-листы':'Чек-листы','Задачи':'Задачи','ХАССП':'ХАССП','Планировщик':'Планировщик','Аналитика':'Аналитика','Рестораны':'Рестораны','Настройки':'Настройки'};
const navIds={'Главная':'home','Операционный обзор':'home','Проверки':'checks','Чеки':'receipts','Чек-листы':'templates','Задачи':'tasks','ХАССП':'haccp','Планировщик':'schedule','Аналитика':'analytics','Рестораны':'rests','Настройки':'controlSettings'};
const add=(parent,tag,text='',cls='')=>{const x=document.createElement(tag);x.textContent=text;if(cls)x.className=cls;parent.append(x);return x};
const empty=(parent,text)=>{parent.replaceChildren();add(parent,'div',text,'desktop-empty')};
const num=n=>n===null||n===undefined?'—':Number(n).toLocaleString('ru-RU',{maximumFractionDigits:1});
const score=n=>n===null||n===undefined?'Нет оценок':num(n)+'%';
const date=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'});
function sync(){queued=false;const name=title.textContent,home=!root.hidden&&['Главная','Операционный обзор'].includes(name)&&!$('home').hidden;
    panel.hidden=!home;directory.hidden=root.hidden||name!=='Рестораны';legacy.hidden=true;$('desktopAssign').hidden=!home;$('desktopBreadcrumb').textContent=names[name]||name;$('desktopSubtitle').textContent=home?'Контроль качества, безопасности и стандартов ресторанов':'Управление операционными стандартами';
    title.dataset.overview=home?'true':'false';for(const id of Object.keys(icons)){if(navIds[name]===id)$(id).setAttribute('aria-current','page');else $(id).removeAttribute('aria-current')}
    const now=root.hidden?'hidden':name;if(now!==lastView){lastView=now;generation++;if(home)refresh()}
}
function queue(){if(!queued){queued=true;queueMicrotask(sync)}}
const metricIcons={"analytics":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M3 3v18h18M6 15l4-5 4 3 6-7\"/></svg>","checks":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><rect x=\"5\" y=\"4\" width=\"14\" height=\"17\" rx=\"2\"/><path d=\"M9 4V2h6v2M8 12l3 3 5-6\"/></svg>","tasks":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M12 3 2 21h20L12 3ZM12 9v5M12 17v.1\"/></svg>","overdue":"<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 7v5l3 2\"/></svg>"};
function metric(label,value,detail,dest,tone){const box=add($('desktopMetrics'),'button','','metric-card');box.type='button';const header=add(box,'span','','metric-card-header');add(header,'span',label,'metric-label');const kind=label==='Просрочено задач'?'overdue':dest;const icon=add(header,'span','','metric-icon '+kind);icon.innerHTML=metricIcons[kind]||metricIcons.analytics;add(box,'strong',value);add(box,'span',detail,'metric-note '+(tone||''));box.onclick=()=>$(dest).click()}
function trend(rows){const out=$('desktopTrend');out.replaceChildren();const values=rows.filter(x=>x.average_score!==null&&Number.isFinite(Number(x.average_score)));if(!values.length){empty(out,'За выбранный период нет оценок.');return}
    const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 640 230');svg.setAttribute('role','img');svg.setAttribute('aria-label','Динамика средней оценки проверок');out.append(svg);
    const make=(tag,attrs,text)=>{const x=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))x.setAttribute(k,String(v));if(text!==undefined)x.textContent=text;svg.append(x);return x};
    const px=i=>rows.length===1?334:52+i*568/(rows.length-1),py=v=>188-Math.max(0,Math.min(100,v))*1.65;
    for(const v of [0,25,50,75,100]){make('line',{x1:52,y1:py(v),x2:620,y2:py(v),stroke:'#e1e6ed'});make('text',{x:40,y:py(v)+4,'text-anchor':'end',fill:'#667085','font-size':11},v+'%')}
    let segment=[];const flush=()=>{if(segment.length>1)make('polyline',{points:segment.map(([x,y])=>x+','+y).join(' '),fill:'none',stroke:'#c91e2b','stroke-width':3,'stroke-linecap':'round','stroke-linejoin':'round'});segment=[]};
    rows.forEach((r,i)=>{if(r.average_score===null){flush();return}const v=Number(r.average_score);if(!Number.isFinite(v)){flush();return}segment.push([px(i),py(v)])});flush();
    rows.forEach((r,i)=>{if(r.average_score!==null&&Number.isFinite(Number(r.average_score))){const dot=make('circle',{cx:px(i),cy:py(Number(r.average_score)),r:4,fill:'#fff',stroke:'#c91e2b','stroke-width':2});const t=document.createElementNS(ns,'title');t.textContent=r.date+': '+score(r.average_score);dot.append(t)}if(i===0||i===rows.length-1||i%Math.max(1,Math.ceil(rows.length/7))===0)make('text',{x:px(i),y:214,'text-anchor':'middle',fill:'#667085','font-size':11},r.date.slice(8)+'.'+r.date.slice(5,7))});
}
function ranking(rows){const target=$('desktopRanking');target.replaceChildren();if(!rows.length){empty(target,'Нет доступных ресторанов.');return}const table=add(target,'table','','rating-table'),head=add(add(table,'thead'),'tr');for(const h of ['Ресторан','Оценка качества','Проверки','Нарушения','Просрочено'])add(head,'th',h);const body=add(table,'tbody');for(const r of rows){const tr=add(body,'tr');add(add(tr,'td'),'strong',r.name);const cell=add(add(tr,'td'),'div','','score-cell');add(cell,'strong',score(r.average_score));if(r.average_score!==null){const bar=add(cell,'div','','score-track');add(bar,'i').style.width=Math.max(0,Math.min(100,Number(r.average_score)))+'%'}add(tr,'td',num(r.completed));add(tr,'td',num(r.tasks_created));add(add(tr,'td'),'span',num(r.overdue_now),'state-pill '+(r.overdue_now>0?'alert':'ok'))}}
function attention(rows){const target=$('desktopAttention');target.replaceChildren();const items=rows.filter(x=>x.critical_tasks>0||x.overdue_now>0).sort((a,b)=>(b.overdue_now+b.critical_tasks)-(a.overdue_now+a.critical_tasks));if(!items.length){empty(target,'Критических или просроченных задач нет.');return}for(const r of items.slice(0,6)){const row=add(target,'div','','attention-row'),content=add(row,'div');add(content,'strong',r.name);add(content,'small','Критических: '+num(r.critical_tasks));add(row,'span',r.overdue_now?num(r.overdue_now)+' просрочено':'Критично','state-pill '+(r.overdue_now?'alert':'warn'))}}
async function refresh(){if(root.hidden||panel.hidden)return;const g=++generation,session=token;const isCurrent=()=>g===generation&&session===token&&!root.hidden&&!panel.hidden;
    $('overviewStatus').textContent='Загрузка…';for(const id of ['desktopMetrics','desktopTrend','desktopAttention','desktopRanking'])empty($(id),'Загрузка…');
    try{const restaurants=await api('restaurants');if(!isCurrent())return;const selected=$('overviewRestaurant').value;options($('overviewRestaurant'),[['','Все доступные рестораны'],...restaurants.restaurants.map(r=>[r.key,r.name])]);if(restaurants.restaurants.some(r=>r.key===selected))$('overviewRestaurant').value=selected;
        const end=date.format(new Date()),d=new Date(end+'T00:00:00Z');d.setUTCDate(d.getUTCDate()-Number($('overviewPeriod').value)+1);const filter={start:d.toISOString().slice(0,10),end,restaurant_key:$('overviewRestaurant').value||null};
        const [summary,trends]=await Promise.all([api('analytics',filter),api('analytics/trends',filter)]);if(!isCurrent())return;
        $('desktopMetrics').replaceChildren();const s=summary.summary;const a=trends.current.average_score,b=trends.previous.average_score;metric('Средняя оценка',score(s.average_score),a!=null&&b!=null?(a-b>=0?'+':'')+num(a-b)+' п.п. к прошлому периоду':'За выбранный период','analytics',a!=null&&b!=null&&a>=b?'good':'');metric('Выполнено проверок',num(s.completed),'Завершено за период','checks');metric('Критические нарушения',num(s.critical_tasks),'Создано за период','tasks',s.critical_tasks?'alert':'');metric('Просрочено задач',num(s.overdue_now),'На текущий момент','tasks',s.overdue_now?'alert':'');
        trend(trends.daily);attention(summary.restaurants);ranking(summary.restaurants);$('overviewStatus').textContent=filter.start+' — '+filter.end+' · МСК';
    }catch(e){if(isCurrent()){ $('overviewStatus').textContent='Не удалось загрузить показатели: '+e.message;for(const id of ['desktopMetrics','desktopTrend','desktopAttention','desktopRanking'])empty($(id),'Данные недоступны. Обновите страницу или повторите запрос.')}}}
document.addEventListener('control-profile',e=>{profile=e.detail;queue()});
new MutationObserver(queue).observe(root,{attributes:true,attributeFilter:['hidden']});
new MutationObserver(queue).observe(title,{childList:true,characterData:true,subtree:true});
root.querySelector('aside').addEventListener('click',e=>{const b=e.target.closest('button');if(!b||b.id==='logout'||b.disabled)return;generation++;for(const sec of document.querySelectorAll('main > section'))sec.hidden=true;},true);
$('overviewRefresh').onclick=refresh;$('overviewPeriod').onchange=refresh;$('overviewRestaurant').onchange=refresh;$('overviewTasks').onclick=()=>$('tasks').click();$('overviewRestaurants').onclick=()=>$('rests').click();$('desktopAssign').onclick=()=>$('checks').click();queue();
})();

(()=>{if(!desktopWorkspace())return;const bell=$('desktopBell'),panel=$('desktopNotifications'),list=$('desktopNotificationList'),badge=$('desktopUnread'),status=$('desktopNotificationStatus'),role=$('desktopRole');let generation=0,session='',allowed=false;
const labels={check_assigned:'Назначена проверка',check_overdue:'Просрочена проверка',task_assigned:'Назначена задача',task_overdue:'Просрочена задача',task_critical:'Критическая задача',haccp_deviation:'Отклонение ХАССП'};
const hide=()=>{panel.hidden=true;bell.setAttribute('aria-expanded','false')};
function count(value){badge.textContent=value>99?'99+':String(value||0);badge.hidden=!value}
function valid(g){return allowed&&g===generation&&session===token&&!$('app').hidden}
async function refresh(){if(!allowed)return;const g=++generation;status.textContent='Загрузка…';try{const data=await api('notifications');if(!valid(g))return;count(data.unread);list.replaceChildren();if(!data.notifications.length){const p=document.createElement('p');p.textContent='Уведомлений пока нет.';list.append(p)}
 for(const n of data.notifications){const row=document.createElement('article');row.className='notification-item'+(n.read_at?'':' unread');const title=document.createElement('strong');title.textContent=labels[n.event_kind]||'Уведомление';row.append(title);const text=document.createElement('p');text.textContent=n.restaurant_name+' · '+new Date(n.created_at).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК';row.append(text);if(!n.read_at){const b=document.createElement('button');b.type='button';b.className='outline-button';b.textContent='Прочитано';b.onclick=()=>read({id:n.id});row.append(b)}list.append(row)}$('desktopReadAll').disabled=!data.unread;status.textContent=''}catch(e){if(valid(g))status.textContent='Не удалось загрузить уведомления.'}}
 async function read(body){const g=generation;try{await api('notifications/read',body);if(valid(g))await refresh()}catch(e){if(valid(g))status.textContent=e.message}}
 bell.onclick=()=>{if(panel.hidden){panel.hidden=false;bell.setAttribute('aria-expanded','true');refresh()}else hide()};$('desktopReadAll').onclick=()=>read({all:true});
 document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!panel.hidden){hide();bell.focus()}});
 document.addEventListener('click',e=>{if(!panel.hidden&&!e.target.closest('.desktop-notification-wrap'))hide()});
 document.addEventListener('control-profile',e=>{generation++;session=token;allowed=!e.detail.mystery_guest;bell.hidden=!allowed;role.textContent=e.detail.position||'';hide();list.replaceChildren();count(0);if(allowed)refresh()});
 new MutationObserver(()=>{if($('app').hidden){generation++;allowed=false;session='';hide();bell.hidden=true;list.replaceChildren();role.textContent='';count(0)}}).observe($('app'),{attributes:true,attributeFilter:['hidden']});
})();

(()=>{if(!desktopWorkspace())return;const panel=$('controlSettingsPanel'),out=$('controlSettingsContent'),status=$('controlSettingsStatus');let revision=0;
const add=(parent,tag,text='',cls='')=>{const el=document.createElement(tag);el.textContent=text;if(cls)el.className=cls;parent.append(el);return el};
function line(parent,label,value){const row=add(parent,'div','','settings-line');add(row,'strong',label);add(row,'span',value,'muted');return row}
function group(parent,title){const x=add(parent,'section','','settings-group');add(x,'h3',title);return x}
async function emailSettings(box,current){
 const loading=add(box,'p','Загрузка настроек рассылки…','muted');
 try{
  let data=await api('email/settings');if(!current())return;loading.remove();
  const status=add(box,'p',data.smtp_configured?'Почтовый сервис настроен (доставка проверяется при отправке).':'Почтовый сервис не настроен. Письма не отправляются.','settings-notice');
  function checkbox(parent,label,checked){const wrap=add(parent,'label','','email-toggle'),input=add(wrap,'input');input.type='checkbox';input.checked=checked;add(wrap,'span',label);return input}
  const enabled=checkbox(box,'Автоматическая отправка завершённых отчётов',data.enabled);
  const resubmit=checkbox(box,'Отправлять новую редакцию после доработки',data.resubmit);
  const rows=add(box,'div','','email-rules');
  const controls=add(box,'div','','row');
  const plus=add(controls,'button','Добавить получателя','secondary');plus.type='button';
  const empty=add(box,'p','Укажите адреса доверенных получателей и область рассылки.','muted');
  function selectField(parent,label,options,selected){const wrap=add(parent,'label',label),select=add(wrap,'select');select.setAttribute('aria-label',label);for(const [v,t] of options){const o=add(select,'option',t);o.value=v}select.value=selected;return select}
  function ruleRow(rule){
   const item=add(rows,'div','','email-rule');
   const field=add(item,'label','Электронная почта'),email=add(field,'input');email.type='email';email.maxLength=254;email.placeholder='audit@example.com';email.value=rule.email||'';
   const scope=selectField(item,'Область',[['all','Вся сеть'],['restaurant','Один ресторан'],['territory','Территория ТУ']],rule.scope||'restaurant');
   const rest=selectField(item,'Ресторан',[['','Выберите ресторан'],...data.restaurants.map(r=>[r.key,r.name])],rule.restaurant_key||'');
   const territory=selectField(item,'Территория',[['','Выберите ТУ'],...data.managers.map(r=>[r.id,r.name])],rule.manager_id||'');
   const category=selectField(item,'Тип проверки',[['all','Все типы'],['audit','Аудит'],['checklist','Чек-лист'],['mystery_guest','Гостевой визит']],rule.category||'all');
   function change(){rest.parentElement.hidden=scope.value!=='restaurant';territory.parentElement.hidden=scope.value!=='territory'}
   scope.onchange=change;change();
   const remove=add(item,'button','Удалить получателя','secondary');remove.type='button';remove.onclick=()=>item.remove();
   item.readRule=()=>({email:email.value.trim(),scope:scope.value,restaurant_key:scope.value==='restaurant'?rest.value:'',manager_id:scope.value==='territory'?territory.value:'',category:category.value});
  }
  for(const rule of data.rules)ruleRow(rule);
  plus.onclick=()=>{if(rows.children.length<100)ruleRow({scope:'restaurant',category:'all'})};
  const ack=checkbox(box,'Подтверждаю, что получатели уполномочены получать PDF. Вложение можно сохранить и переслать вне системы.',false);
  const save=add(box,'button','Сохранить настройки рассылки','primary');save.type='button';
  const notice=add(box,'p','','muted');notice.setAttribute('role','status');
  save.onclick=async()=>{if(!current()||save.disabled)return;if(!ack.checked){notice.textContent='Подтвердите полномочия получателей.';return}const rules=[...rows.children].map(r=>r.readRule());if(rules.some(r=>!r.email||r.scope==='restaurant'&&!r.restaurant_key||r.scope==='territory'&&!r.manager_id)||enabled.checked&&!rules.length){notice.textContent='Заполните адреса и области рассылки.';return}
   save.disabled=true;rows.inert=true;try{const result=await api('email/settings/save',{enabled:enabled.checked,resubmit:resubmit.checked,revision:data.revision,rules,acknowledged:true});if(!current())return;data={...data,...result};notice.textContent='Настройки сохранены.';ack.checked=false;rows.replaceChildren();for(const rule of data.rules)ruleRow(rule)}catch(e){if(current())notice.textContent=e.message==='settings_conflict'?'Настройки изменились. Откройте раздел заново.':'Не удалось сохранить. Проверьте адреса и выбранные области.'}finally{save.disabled=false;rows.inert=false}};
  add(box,'h3','Последние 100 отправлений');
  const history=add(box,'div','','email-history');
  const states={pending:'В очереди',sending:'Отправляется',retry:'Повторная попытка',sent:'Принято почтовым сервером',failed:'Ошибка',cancelled:'Отменено',unknown:'Доставка не подтверждена'};
  function renderHistory(){history.replaceChildren();if(!data.history.length){add(history,'p','Отправлений пока нет.','muted');return}for(const job of data.history){const item=add(history,'div','','email-history-row');add(item,'strong',job.restaurant_name+' · '+job.title);add(item,'span',job.recipient,'muted');add(item,'span',states[job.status]||job.status);add(item,'span',new Date(job.created_at).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' · попыток: '+job.attempts,'muted');if(job.error_code)add(item,'span',({smtp_connection:'Почтовый сервер недоступен',smtp_rejected:'Сервер отклонил письмо',attempt_limit:'Лимит попыток',pdf_generation:'Не удалось сформировать вложение',scope_or_revision_changed:'Изменились права, настройки или редакция',smtp_acceptance_unknown:'Результат SMTP неизвестен',worker_interrupted:'Отправка прервана'})[job.error_code]||'Ошибка доставки','muted')}}
  renderHistory();const refresh=add(box,'button','Обновить журнал','secondary');refresh.type='button';refresh.onclick=async()=>{refresh.disabled=true;try{const result=await api('email/settings');if(current()){data.history=result.history;renderHistory();status.textContent=result.smtp_configured?'Почтовый сервис настроен (доставка проверяется при отправке).':'Почтовый сервис не настроен. Письма не отправляются.'}}catch(e){if(current())notice.textContent='Не удалось обновить журнал.'}finally{refresh.disabled=false}};
  add(box,'p','Отправляются только новые завершённые проверки. Кассовые чеки не включаются. При неопределённом результате доставки письмо не отправляется повторно автоматически.','settings-notice');
 }catch(e){if(current())loading.textContent='Не удалось загрузить настройки рассылки.'}
}

$('controlSettings').onclick=async()=>{if($('controlSettings').hidden)return;const session=token,g=++revision;const current=()=>session===token&&g===revision&&!panel.hidden&&!$('app').hidden;
 for(const sec of document.querySelectorAll('main > section'))sec.hidden=true;panel.hidden=false;$('title').textContent='Настройки';out.replaceChildren();status.textContent='Загрузка…';
 try{const data=await api('settings');if(!current())return;status.textContent='';
 if(canManageReports)await emailSettings(group(out,'Рассылка отчётов на почту'),current);if(!current())return;
 const rights=group(out,'Ваши права доступа');line(rights,'Должность',data.position||'Не указана');line(rights,'Область доступа',({network:'Все рестораны',restaurant:'Свой ресторан',none:'Нет назначенного ресторана'})[data.scope]||'—');
 for(const [key,label] of [['network_view','Просмотр всей сети'],['template_edit','Редактирование чек-листов'],['assign_checks','Назначение проверок'],['review_corrections','Приёмка исправлений (кроме собственных)']])line(rights,label,data.capabilities[key]?'Разрешено':'Недоступно');
 const roles=group(out,'Разграничение доступа');for(const [name,desc] of [['Супер-администратор','Полные права в пределах рабочего пространства'],['HR','Назначенные права; доступ к личности тайного гостя'],['ТУ','Контроль сети при наличии доступа к CONTROL'],['УС','Свой ресторан; назначение по выданному праву'],['Тайный гость','Только собственные задания и отчёты'],['Сотрудник','Без специальных прав доступа нет']])line(roles,name,desc);
 add(roles,'p','Права изменяются в общей админ-панели. Эта страница показывает действующие правила и не изменяет учётные записи.','settings-notice');
 const rating=group(out,'Вес компонентов рейтинга');const names={audits:'Аудиты',checklists:'Чек-листы',haccp:'ХАССП',tasks:'Устранение нарушений',learning:'Обучение',mystery_guest:'Тайный гость'};
 for(const [key,weight] of Object.entries(data.rating_weights))line(rating,names[key]||key,weight+'%');
 add(rating,'p','Рейтинг предварительный при неполном наборе данных. Академия пока не подключена. Веса отображаются из серверных правил, изменение здесь недоступно.','settings-notice');
 const system=group(out,'Рабочие пространства');line(system,'Часовой пояс',data.timezone==='Europe/Moscow'?'Москва (МСК)':data.timezone);line(system,'Компьютер','Управление, настройки, отчёты, приёмка');line(system,'Телефон','Проверки, назначение по правам, отчёты, исправления');const link=add(system,'a','Открыть мобильное рабочее место');link.href='/control/mobile';
 }catch(e){if(current())status.textContent=e.message}
};
})();


// CONTROL 5.2 — privileged desktop report editor. The API independently checks every action.
const reportStateLabels={active:'Действующие',void:'Аннулированные',trash:'Корзина',rework:'На доработке'};
const reportActionLabels={edit:'Редактирование',void:'Аннулирование',trash:'В корзину',restore:'Восстановление',rework:'Возврат на доработку',resubmit:'Повторное завершение'};
let reportManageGeneration=0;
function rmNode(parent,tag,text='',cls=''){const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;parent.append(e);return e}
function rmButton(parent,label,fn,error,cls=''){const e=rmNode(parent,'button',label,cls);e.type='button';e.onclick=async()=>{if(e.disabled)return;e.disabled=true;try{await fn()}catch(err){error.textContent=({report_conflict:'Отчёт уже изменён. Откройте его заново.',required_answer:'Заполните обязательные ответы.',photo_required:'Добавьте обязательное фото.',comment_required:'Заполните обязательный комментарий.',invalid_transition:'Действие недоступно для текущего статуса.',auditor_unavailable:'Аудитор больше не имеет необходимого доступа.',forbidden:'Доступ запрещён.'})[err.message]||err.message}finally{e.disabled=false}};return e}
function rmContext(){const {dialog,target}=openReportWindow('История отчёта'),session=token,generation=++reportManageGeneration,desktopGeneration=++desktopReportGeneration;return{target,session,current:()=>canManageReports&&session===token&&generation===reportManageGeneration&&desktopGeneration===desktopReportGeneration&&reportDialog===dialog&&dialog.open&&!$('checksPanel').hidden&&!$('app').hidden}}
function rmDate(v){return v?new Date(v).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'}):'—'}
function rmScore(v){return v===null||v===undefined?'—':v+'%'}
async function openReportManagerList(state='active',offset=0){return openCheckRegistry(state==='active'?'all':state==='rework'?'pending':state,offset,registrySearch)}
async function openManagedReport(id,returnState=registryMode){
 if(!canManageReports||!desktopWorkspace())return;
 const ctx=rmContext(),{target,current,session}=ctx,root=rmNode(target,'section','','report-management'),error=rmNode(root,'p','','report-management-error');
 rmButton(root,'← К проверкам',()=>closeReportWindow(),error);
 try{
  const data=await api('reports/manage/get',{id});if(!current())return;
  rmNode(root,'h2',data.definition.title+' · '+data.restaurant_name);
  rmNode(root,'p',reportStateLabels[data.state]+' · Редакция '+data.revision+' · Оценка '+rmScore(data.score),'muted');
  rmNode(root,'p','Только просмотр. Редактирование завершённых отчётов отключено.','muted');
  async function showPhoto(parent,pid,revision){
   const res=await fetch('/api/control/reports/manage/photo',{method:'POST',headers:{...controlRequestHeaders(session),'Content-Type':'application/json'},body:JSON.stringify({id,photo_id:pid,...(revision?{revision}:{})}),cache:'no-store'});
   if(!res.ok)throw Error('Фото недоступно.');
   const blob=await res.blob();if(!['image/jpeg','image/png'].includes(blob.type))throw Error('Неверный формат фото.');
   const encoded=await fileBase64(blob);if(!current()||!parent.isConnected)return;
   const img=rmNode(parent,'img','','report-management-photo');img.src='data:'+blob.type+';base64,'+encoded;img.alt='Фотография отчёта';
  }
  for(const [i,section] of data.definition.sections.entries()){
   const group=rmNode(root,'section','','report-management-section');rmNode(group,'h3',section.title);
   for(const [j,q] of section.questions.entries()){
    const key=i+':'+j,raw=data.answers[key],value=raw&&typeof raw==='object'?raw.value:raw,comment=raw&&typeof raw==='object'?raw.comment||'':'';
    const row=rmNode(group,'div','','report-management-question');rmNode(row,'strong',q.text);
    const answerLabel=rmNode(row,'label','Ответ');let field;
    if(q.type==='yes_no_na'||q.type==='photo'){field=rmNode(answerLabel,'select');options(field,q.type==='photo'?[['','Без ответа'],['photo','Фото']]:[['','Без ответа'],['yes','Да'],['no','Нет'],...(!q.critical?[['na','Не применимо']]:[])])}
    else{field=rmNode(answerLabel,q.type==='text'?'textarea':'input');field.maxLength=q.type==='text'?4000:64}
    field.setAttribute('aria-label','Ответ: '+q.text);field.value=value===undefined||value===null?'':String(value);field.disabled=true;
    const commentLabel=rmNode(row,'label','Комментарий'),commentField=rmNode(commentLabel,'textarea');commentField.setAttribute('aria-label','Комментарий: '+q.text);commentField.maxLength=4000;commentField.value=comment;commentField.disabled=true;
    const gallery=rmNode(row,'div','','report-management-gallery');
    const photos=data.photos.filter(p=>p.question_key===key);
    for(const p of photos){
     const cell=rmNode(gallery,'div','','report-management-photo-cell');rmNode(cell,'span','Фото '+(p.gallery_slot+1));
     rmButton(cell,'Посмотреть',()=>showPhoto(cell,p.id),error);
    }

   }
  }
  const history=rmNode(root,'section','','report-management-section');rmNode(history,'h3','История изменений');
  if(!data.history.length)rmNode(history,'p','Изменений не было.','muted');
  for(const h of data.history){
   const row=rmNode(history,'div','','report-management-row');
   rmNode(row,'strong',reportActionLabels[h.action]||h.action);rmNode(row,'span',rmDate(h.created_at)+' · '+h.actor+' · '+rmScore(h.before_score)+' → '+rmScore(h.after_score),'muted');rmNode(row,'p',h.reason);
   const detail=rmNode(row,'div');
   rmButton(row,'Версия до изменения',async()=>{
    const version=await api('reports/manage/version',{id,revision:h.revision});if(!current()||!detail.isConnected)return;
    detail.replaceChildren();rmNode(detail,'h4','Исходная оценка: '+rmScore(version.before_score));
    for(const [i,sec] of data.definition.sections.entries())for(const [j,q] of sec.questions.entries()){
     const key=i+':'+j,v=version.before_answers[key];if(v===undefined)continue;
     const line=rmNode(detail,'p',q.text+' — '+(typeof v==='object'?String(v.value)+(v.comment?' · '+v.comment:''):String(v)));
     for(const p of version.photos.filter(p=>p.question_key===key))rmButton(line,'Фото '+(p.gallery_slot+1),()=>showPhoto(line,p.id,h.revision),error);
    }
   },error);
  }
 }catch(e){if(current())error.textContent=e.message}
}


// Private receipts never enter report renderers, galleries or browser storage.
(()=>{
 const panel=$('receiptsPanel'),list=$('receiptsList'),preview=$('receiptPreview'),status=$('receiptsStatus'),more=$('receiptsMore');
 let generation=0,cursor=null,table=null,dialog=null,imageUrl=null,controller=null,modalGeneration=0;
 const node=(parent,tag,value='',cls='')=>{const el=document.createElement(tag);el.textContent=value;if(cls)el.className=cls;parent.append(el);return el};
 const button=(parent,label,fn,cls='outline-button')=>{const b=node(parent,'button',label,cls);b.type='button';b.onclick=fn;return b};
 const formatDate=value=>value?new Date(value).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК':'Не указана';
 function close(){
  modalGeneration++;controller?.abort();controller=null;
  if(dialog?.open)dialog.close();dialog?.remove();dialog=null;
  if(imageUrl)URL.revokeObjectURL(imageUrl);imageUrl=null;preview.replaceChildren();
 }
 const wipe=()=>{generation++;close();cursor=null;table=null;list.replaceChildren();more.hidden=true;status.textContent=''};
 new MutationObserver(()=>{if(panel.hidden||$('app').hidden)wipe()}).observe(panel,{attributes:true,attributeFilter:['hidden']});
 new MutationObserver(()=>{if($('app').hidden)wipe()}).observe($('app'),{attributes:true,attributeFilter:['hidden']});
 window.addEventListener('pagehide',close);
 const current=(g,session)=>g===generation&&session===token&&canViewReceipts&&!panel.hidden&&!$('app').hidden;
 async function open(item){
  close();const g=generation,m=modalGeneration,session=token;
  const live=()=>current(g,session)&&m===modalGeneration&&dialog?.open;
  dialog=node(preview,'dialog','','receipt-dialog');
  dialog.setAttribute('aria-labelledby','receipt-dialog-title');
  const top=node(dialog,'header','','receipt-dialog-header');
  const heading=node(top,'h2','Кассовый чек №'+item.id);heading.id='receipt-dialog-title';
  const x=button(top,'Закрыть',close);x.setAttribute('aria-label','Закрыть чек');
  dialog.addEventListener('cancel',e=>{e.preventDefault();close()});
  const body=node(dialog,'div','','receipt-dialog-body');
  const image=node(body,'div','','receipt-image-area');const loading=node(image,'p','Загрузка чека…');
  const details=node(body,'div','','receipt-dialog-details');node(details,'h3','Информация о проверке');
  const dl=node(details,'dl');
  for(const [label,value] of [['Ресторан',item.restaurant_name],['Проверка',item.title],['Аудитор',item.auditor_name||'Не указан'],['Дата проверки',formatDate(item.completed_at)],['Дата загрузки чека',formatDate(item.created_at)]]){
   node(dl,'dt',label);node(dl,'dd',value||'—');
  }
  const actions=node(details,'div','','receipt-dialog-actions');
  let blob=null;
  const download=button(actions,'Скачать чек',()=>{
   if(!live()||!blob)return;
   const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='WOKKER-чек-'+item.id+(blob.type==='image/png'?'.png':'.jpg');document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  });download.disabled=true;
  const notice=node(details,'p','','receipt-dialog-status');notice.setAttribute('role','status');
  if(canDeleteReceipts){
   const remove=button(actions,'Удалить чек',async()=>{
    if(!live()||!canDeleteReceipts||remove.disabled)return;
    if(!confirm('Удалить кассовый чек №'+item.id+'? Проверка и её отчёт останутся. Сам чек восстановить через панель будет нельзя.'))return;
    remove.disabled=true;notice.textContent='Удаление…';
    try{
     await api('receipts/delete',{id:item.id,created_at:item.created_at});
     if(!current(g,session))return;
     wipe();await load();if(current(generation,session))status.textContent='Чек удалён. Проверка сохранена.';
    }catch(e){if(live())notice.textContent=e.message==='receipt_changed'?'Чек уже изменён или удалён. Обновите список.':e.status===403?'Недостаточно прав для удаления.':e.message}
    finally{if(live())remove.disabled=false}
   },'outline-button receipt-delete');
  }
  dialog.showModal();controller=new AbortController();
  try{
   const response=await fetch('/api/control/receipts/file',{method:'POST',headers:{'Content-Type':'application/json',...controlRequestHeaders(session,'desktop')},body:JSON.stringify({id:item.id}),cache:'no-store',credentials:'same-origin',signal:controller.signal});
   if(!live())return;
   if(!response.ok)throw Error(response.status===403?'Доступ запрещён':'Чек недоступен');
   const data=await response.blob();if(!live())return;
   if(!['image/jpeg','image/png'].includes(data.type))throw Error('Неверный формат чека');
   blob=data;imageUrl=URL.createObjectURL(data);image.replaceChildren();
   const img=node(image,'img');img.src=imageUrl;img.alt='Чек аудита №'+item.id;
   img.onerror=()=>{if(live()){image.textContent='Не удалось отобразить чек.'}};
   download.disabled=false;
  }catch(e){if(live())loading.textContent=e.message||'Не удалось открыть чек'}
 }
 async function load(){
  const g=generation,session=token;more.disabled=true;status.textContent='Загрузка…';
  try{
   const data=await api('receipts',{before:cursor});
   if(!current(g,session))return;
   if(!table){
    const t=node(list,'table','','rating-table receipt-table');const head=node(node(t,'thead'),'tr');
    for(const label of ['Аудит','Ресторан','Дата проверки','Чек'])node(head,'th',label);
    table=node(t,'tbody');
   }
   for(const item of data.receipts){
    const tr=node(table,'tr');tr.onclick=()=>open(item);
    node(tr,'td',item.title+' · №'+item.id);node(tr,'td',item.restaurant_name);node(tr,'td',formatDate(item.completed_at));
    const td=node(tr,'td');button(td,'Открыть чек',e=>{e.stopPropagation();open(item)});cursor=item.id;
   }
   status.textContent=table.children.length?'':'Чеков пока нет.';
   more.hidden=!data.more;
  }catch(e){if(current(g,session)){wipe();status.textContent=e.message}}
  finally{more.disabled=false}
 }
 $('receipts').onclick=()=>{if(!canViewReceipts)return;wipe();for(const section of document.querySelectorAll('main > section'))section.hidden=true;panel.hidden=false;$('title').textContent='Чеки';load()};
 more.onclick=load;
})();
