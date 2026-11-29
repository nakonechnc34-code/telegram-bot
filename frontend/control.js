
const $=id=>document.getElementById(id);let token=sessionStorage.getItem('wokker_control_token')||'';
async function api(path,body={}){const session=token;let r,data;try{r=await fetch('/api/control/'+path,{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+session},body:JSON.stringify(body)});data=await r.json()}catch(e){if(session!==token)throw new Error('Сессия завершена');throw new Error('Не удалось получить подтверждение от сервера. Проверьте соединение и повторите действие.')};if(session!==token)throw new Error('Сессия завершена');if(!r.ok){const e=new Error(data.error||'Ошибка запроса');e.status=r.status;throw e}return data}
function clear(){$("analyticsPanel").hidden=true;$("analyticsResults").replaceChildren();$("analyticsRest").replaceChildren();$("analyticsStatus").textContent="";draft={title:"",sections:[]};savedTemplates=[];for(const id of ["templateList","sections","assignRest","assignTemplate","assignGuest"])$(id).replaceChildren();for(const id of ["templateTitle","assignDue","password"])$(id).value="";$("assignment").hidden=true;for(const id of ["builderStatus","checkStatus","taskStatus","haccpStatus","scheduleStatus","academyStatus","documentsStatus","status"])$(id).textContent="";$("documentsPanel").hidden=true;for(const id of ["documentsEditor","documentsList","documentsRead"])$(id).replaceChildren();$("academyPanel").hidden=true;$("academyResults").replaceChildren();$("academyRest").replaceChildren();$("schedulePanel").hidden=true;$("scheduleCreate").replaceChildren();$("scheduleList").replaceChildren();$("haccpPanel").hidden=true;for(const id of ["haccpCreate","haccpList","haccpHistory"])$(id).replaceChildren();$("tasksPanel").hidden=true;$("taskBoard").replaceChildren();$('checksPanel').hidden=true;$('checkForm').replaceChildren();$('checkForm').hidden=true;$('checkList').replaceChildren();$('builder').hidden=true;token='';sessionStorage.removeItem('wokker_control_token');$('app').hidden=true;$('login').hidden=false;$('list').replaceChildren();$('who').textContent=''}
async function load(){try{const me=await api('me');for(const b of document.querySelectorAll('aside button')){if(!['documents','academyStats'].includes(b.id))b.hidden=!!me.mystery_guest&&!['checks','logout'].includes(b.id)}$('templates').hidden=!me.template_editor||me.mystery_guest;if(me.mystery_guest){$('who').textContent=me.full_name||'';$('login').hidden=true;$('app').hidden=false;for(const sec of document.querySelectorAll('main > section'))sec.hidden=true;$('checks').textContent='Мои задания и чек-листы';await openChecks();return}$('checks').textContent='Проверки';for(const sec of document.querySelectorAll('main > section:not([id])'))sec.hidden=false;const data=await api('restaurants');$('who').textContent=me.full_name||'';$('list').replaceChildren();for(const r of data.restaurants){const li=document.createElement('li');li.textContent=r.name;$('list').append(li)}$('status').textContent='Доступно: '+data.restaurants.length;$('login').hidden=true;$('app').hidden=false}catch(e){clear();$('error').textContent=e.message}}
$('form').addEventListener('submit',async e=>{e.preventDefault();$('error').textContent='';const btn=e.target.querySelector('button');btn.disabled=true;try{const d=await api('login',{login:$('username').value,password:$('password').value});token=d.token;sessionStorage.setItem('wokker_control_token',token);await load()}catch(e){$('error').textContent=e.message}finally{$('password').value='';btn.disabled=false}});
$('logout').onclick=async()=>{try{await api('logout')}catch(e){$('error').textContent='Не удалось завершить серверную сессию'}finally{clear()}};
$('home').onclick=()=>{$('haccpPanel').hidden=true;$('tasksPanel').hidden=true;$('checksPanel').hidden=true;$('builder').hidden=true;$('title').textContent='Главная';load()};$('rests').onclick=()=>{$('haccpPanel').hidden=true;$('tasksPanel').hidden=true;$('checksPanel').hidden=true;$('builder').hidden=true;$('title').textContent='Рестораны';load()};if(token)load();

let draft={title:'',sections:[]}, savedTemplates=[];
function field(parent,label,value,change,type='text'){const wrap=document.createElement('label');wrap.textContent=label;const input=document.createElement('input');input.type=type;if(type==='checkbox'){input.checked=!!value;input.style.width='auto'}else input.value=value;input.oninput=()=>change(type==='checkbox'?input.checked:type==='number'?Number(input.value):input.value);wrap.append(input);parent.append(wrap);return input}
function action(parent,label,fn){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=fn;parent.append(b)}
function renderBuilder(){$('templateCategory').value=draft.category||'checklist';$('templateCategory').onchange=()=>draft.category=$('templateCategory').value;$('templateTitle').value=draft.title;$('sections').replaceChildren();draft.sections.forEach((section,i)=>{const box=document.createElement('fieldset');field(box,'Раздел',section.title,v=>section.title=v);action(box,'Удалить раздел',()=>{draft.sections.splice(i,1);renderBuilder()});section.questions.forEach((q,j)=>{const block=document.createElement('fieldset');field(block,'Вопрос',q.text,v=>q.text=v);const sel=document.createElement('select');for(const [key,label] of [['yes_no_na','Да / Нет / НП'],['number','Число'],['temperature','Температура'],['text','Текст'],['photo','Фото']]){const opt=document.createElement('option');opt.value=key;opt.textContent=label;sel.append(opt)}sel.value=q.type;sel.onchange=()=>q.type=sel.value;block.append(sel);const w=field(block,'Вес',q.weight,v=>q.weight=v,'number');w.min=0;w.max=100;for(const [key,label] of [['required','Обязательный'],['critical','Критический'],['photo_required','Требовать фото'],['comment_required','Требовать комментарий'],['create_task','Создавать задачу']])field(block,label,q[key],v=>q[key]=v,'checkbox');action(block,'Удалить вопрос',()=>{section.questions.splice(j,1);renderBuilder()});box.append(block)});action(box,'Добавить вопрос',()=>{section.questions.push({text:'',type:'yes_no_na',weight:1,required:true});renderBuilder()});$('sections').append(box)})}
async function refreshTemplates(){const data=await api('templates');savedTemplates=data.templates;$('templateList').replaceChildren();const empty=document.createElement('option');empty.value='';empty.textContent='Выберите шаблон';$('templateList').append(empty);for(const t of savedTemplates){const o=document.createElement('option');o.value=t.id;o.textContent=t.title+' · v'+t.version;$('templateList').append(o)}}
$('templates').onclick=async()=>{$('haccpPanel').hidden=true;$('tasksPanel').hidden=true;$('checksPanel').hidden=true;try{await refreshTemplates();$('builder').hidden=false;$('title').textContent='Чек-листы';renderBuilder()}catch(e){$('status').textContent=e.message}};
$('templateList').onchange=()=>{const t=savedTemplates.find(t=>String(t.id)===$('templateList').value);if(t){draft={...structuredClone(t.definition),id:t.id,version:t.version};renderBuilder()}};
$('newTemplate').onclick=()=>{draft={title:'',sections:[]};renderBuilder()};
$('templateTitle').oninput=e=>draft.title=e.target.value;
$('addSection').onclick=()=>{draft.sections.push({title:'',questions:[]});renderBuilder()};
$('saveTemplate').onclick=async()=>{const b=$('saveTemplate');b.disabled=true;try{const result=await api('templates/save',draft);draft.id=result.id;draft.version=result.version;$('builderStatus').textContent='Сохранена версия '+result.version;await refreshTemplates()}catch(e){$('builderStatus').textContent=e.message}finally{b.disabled=false}};

function options(el,items){el.replaceChildren();for(const [value,label] of items){const o=document.createElement('option');o.value=value;o.textContent=label;el.append(o)}}
async function openChecks(){$('haccpPanel').hidden=true;$('tasksPanel').hidden=true; $('builder').hidden=true;$('checksPanel').hidden=false;$('title').textContent='Проверки';$('assignment').hidden=true;$('assignGuest').replaceChildren();$('checkForm').replaceChildren();$('checkList').replaceChildren();$('checkForm').hidden=true;try{const data=await api('checks');$('checkList').replaceChildren();for(const c of data.checks){const row=document.createElement('p');row.dataset.notificationSource=String(c.id);row.textContent=c.definition.title+' · '+c.restaurant_key+' · '+new Date(c.due_at).toLocaleString()+' · '+(c.completed_at?(c.score===null?'Без оценки':c.score+'%'):'Ожидает выполнения');if(!c.completed_at)action(row,'Открыть',()=>openCheck(c));else {action(row,'Результат',()=>showCheckReport(c));if($('checks').textContent!=='Мои задания и чек-листы')action(row,'Фотографии',()=>showCheckPhotos(c));}$('checkList').append(row)}if($('home').hidden)return;try{const t=await api('templates');const r=await api('restaurants');const g=await api('guests');options($('assignGuest'),[['','Выберите сотрудника'],...g.guests.map(x=>[x.id,x.name])]);options($('assignRest'),r.restaurants.map(x=>[x.key,x.name]));options($('assignTemplate'),t.templates.map(x=>[x.id+':'+x.version,x.title+' v'+x.version]));$('assignment').hidden=false}catch(e){if(e.status!==403)throw e}}catch(e){$('checkStatus').textContent=e.message}}
async function showCheckReport(c) {
 const form=$('checkForm'), session=token;
 form.replaceChildren();form.hidden=false;
 const panel=document.createElement('section');panel.className='check-report';form.append(panel);
 const status=document.createElement('p');status.setAttribute('role','status');status.textContent='Загрузка результата…';panel.append(status);
 const current=()=>session===token&&panel.isConnected&&!form.hidden&&!$('checksPanel').hidden;
 try{
  const result=await api('checks/report',{id:c.id});
  if(!current())return;
  panel.replaceChildren();
  const heading=document.createElement('h2');heading.textContent='Результат: '+c.definition.title;panel.append(heading);
  const meta=document.createElement('p');meta.textContent=c.restaurant_key+' · '+new Date(result.completed_at).toLocaleString('ru-RU');panel.append(meta);
  const score=document.createElement('h3');score.textContent='Оценка: '+(result.score==null?'без оценки':result.score+'%');panel.append(score);
  const questions=result.sections.flatMap(s=>s.questions);
  const total=document.createElement('p');total.textContent='Нарушения: '+questions.filter(q=>q.answer==='no').length+' · Критические: '+questions.filter(q=>q.answer==='no'&&q.critical).length;panel.append(total);
  const labels={yes:'Да',no:'Нет — нарушение',na:'Не применимо'};
  for(const section of result.sections){
   const h=document.createElement('h3');h.textContent=section.title;panel.append(h);
   for(const q of section.questions){
    const row=document.createElement('div');row.className='report-answer';row.dataset.answer=q.answer||'unanswered';
    const name=document.createElement('strong');name.textContent=q.text;
    const value=document.createElement('span');value.textContent=(labels[q.answer]||'Нет ответа')+(q.critical?' · Критический вопрос':'');
    row.append(name,value);panel.append(row);
   }
  }
  action(panel,'Закрыть результат',()=>{form.replaceChildren();form.hidden=true});
 }catch(e){if(current())status.textContent=e.message}
}
async function openCheck(c) {
 const form=$('checkForm'), session=token;
 form.replaceChildren();form.hidden=false;
 const answers={},pending=new Set(),failed=new Set();
 const marker=document.createElement('span');marker.hidden=true;form.append(marker);
 let submitting=false,revision=0,dirty=false,saving=false,conflict=false;
 const current=()=>session===token&&marker.isConnected&&!form.hidden&&!$('checksPanel').hidden;
 const draftStatus=document.createElement('p');draftStatus.setAttribute('role','status');draftStatus.textContent='Загрузка черновика…';form.append(draftStatus);
 const retryDraft=document.createElement('button');retryDraft.type='button';retryDraft.textContent='Повторить сохранение черновика';retryDraft.hidden=true;form.append(retryDraft);
 try{
  const draft=await api('checks/draft',{id:c.id});
  if(!current())return;
  Object.assign(answers,draft.answers);revision=draft.revision;
  draftStatus.textContent=revision?'Черновик восстановлен':'Ответы сохраняются автоматически';
 }catch(e){if(current()){draftStatus.textContent='Черновик недоступен: '+e.message;action(form,'Повторить загрузку черновика',()=>openCheck(c))}return}
 async function saveDraft(){
  if(!current()||saving||conflict||!dirty)return;
  saving=true;retryDraft.hidden=true;draftStatus.textContent='Сохранение черновика…';
  let snapshot;
  try{
   while(dirty&&current()){
    dirty=false;snapshot={...answers};
    const result=await api('checks/draft',{id:c.id,answers:snapshot,revision});
    if(!current())return;
    revision=result.revision;
   }
   if(current())draftStatus.textContent='Черновик сохранён';
  }catch(e){
   if(current()){
    dirty=true;
    if(e.status===409){
     conflict=true;
     draftStatus.textContent='Черновик изменён в другой сессии или предыдущая отправка уже сохранена. Откройте проверку заново, чтобы сверить ответы.';
    }else{
     draftStatus.textContent='Черновик не сохранён. Не закрывайте страницу; повторите сохранение.';
     retryDraft.hidden=false;
    }
   }
  }finally{saving=false}
 }
 retryDraft.onclick=saveDraft;
 for(const [i,sec] of c.definition.sections.entries()){
  const h=document.createElement('h3');h.textContent=sec.title;form.append(h);
  for(const [j,q] of sec.questions.entries()){
   const key=i+':'+j;
   const label=document.createElement('label');label.textContent=q.text;
   const select=document.createElement('select');
   options(select,[['','Выберите ответ'],['yes','Да'],['no','Нет'],...(!q.critical?[['na','Не применимо']]:[])]);
   select.required=!!(q.required||q.critical);
   select.value=answers[key]||'';
   select.onchange=()=>{if(select.value)answers[key]=select.value;else delete answers[key];dirty=true;saveDraft()};
   label.append(select);form.append(label);
   const photo=document.createElement('input');photo.type='file';photo.accept='image/jpeg,image/png';
   const note=document.createElement('p');note.setAttribute('role','status');
   note.textContent=q.photo_required?'Фото обязательно для ответа Да или Нет':'Фото по необходимости';
   const retry=document.createElement('button');retry.type='button';retry.textContent='Повторить загрузку фото';retry.hidden=true;
   form.append(note,photo,retry);
   async function upload(){
    if(!current()||submitting||pending.has(photo))return;
    const file=photo.files[0];if(!file)return;
    failed.add(photo);
    if(file.size>5*1024*1024||!['image/jpeg','image/png'].includes(file.type)){
     note.textContent='Выберите JPG или PNG до 5 МБ';retry.hidden=true;return;
    }
    pending.add(photo);photo.disabled=true;retry.hidden=true;note.textContent='Загрузка фото…';
    try{
     const encoded=await fileBase64(file);if(!current())return;
     await api('checks/photo',{id:c.id,question_key:key,photo:encoded});
     if(!current())return;
     failed.delete(photo);note.textContent='Фото сохранено';
    }catch(e){if(current()){note.textContent=e.message;retry.hidden=false}}
    finally{pending.delete(photo);photo.disabled=false}
   }
   photo.onchange=upload;retry.onclick=upload;
  }
 }
 const b=document.createElement('button');b.textContent='Завершить проверку';form.append(b);
 form.onsubmit=async e=>{
  e.preventDefault();if(!current()||submitting)return;
  if(conflict||saving||dirty){$('checkStatus').textContent='Дождитесь сохранения черновика или устраните конфликт';return}
  if(pending.size){$('checkStatus').textContent='Дождитесь загрузки фотографий';return}
  if(failed.size){$('checkStatus').textContent='Не все фотографии сохранены. Повторите загрузку или выберите другое фото.';return}
  submitting=true;b.disabled=true;
  const inputs=[...form.querySelectorAll('select,input,button')].filter(el=>el!==b&&!el.disabled);
  for(const el of inputs)el.disabled=true;
  try{
   const result=await api('checks/complete',{id:c.id,answers,revision});
   if(!current())return;
   await openChecks();
   if(session===token)$('checkStatus').textContent='Проверка сохранена. Оценка: '+(result.score===null?'без оценки':result.score+'%')+'; нарушения: '+result.violations;
  }catch(e){if(current()){if(e.status===409&&e.message==='draft_conflict'){conflict=true;draftStatus.textContent='Черновик изменён в другой сессии. Откройте проверку заново и проверьте ответы.'} $('checkStatus').textContent=e.status===409&&e.message!=='draft_conflict'?'Проверка уже завершена. Откройте список проверок и посмотрите результат.':e.message}}
  finally{submitting=false;b.disabled=false;for(const el of inputs)el.disabled=false}
 };
}
$('checks').onclick=openChecks;
$('assignCheck').onclick=async()=>{try{const [id,version]=$('assignTemplate').value.split(':').map(Number);await api('checks/assign',{restaurant_key:$('assignRest').value,template_id:id,version,guest_id:$('assignGuest').value||null,due_at:new Date($('assignDue').value).toISOString()});await openChecks();$('checkStatus').textContent='Проверка назначена'}catch(e){$('checkStatus').textContent=e.message}};

async function openTasks(){$('haccpPanel').hidden=true;
 $('builder').hidden=true;$('checksPanel').hidden=true;$('tasksPanel').hidden=false;$('title').textContent='Задачи';$('taskBoard').replaceChildren();
 try{const data=await api('tasks');for(const [status,label] of [['new','Новые'],['in_progress','В работе'],['review','На проверке'],['closed','Закрытые']]){
 const col=document.createElement('div');const h=document.createElement('h3');h.textContent=label;col.append(h);
 for(const t of data.tasks.filter(x=>x.status===status)){const box=document.createElement('fieldset');box.dataset.notificationSource=String(t.id);const p=document.createElement('p');p.textContent=t.description+' · '+t.restaurant_key+(t.critical?' · Критическое':'')+(t.overdue?' · Просрочено':'');box.append(p);
 const meta=document.createElement('p');meta.textContent='Ответственный: '+(t.assignee_id||'не назначен')+'; срок: '+(t.due_at?new Date(t.due_at).toLocaleString():'не назначен');box.append(meta);
 let comment='';field(box,'Комментарий','',v=>comment=v);
 let changing=false;const taskSession=token;
 async function change(action,extra={}){
  if(changing||taskSession!==token||!box.isConnected||$('tasksPanel').hidden)return;
  changing=true;const enabled=[...box.querySelectorAll('button,input')].filter(el=>!el.disabled);enabled.forEach(el=>el.disabled=true);
  try{
   await api('tasks/change',{id:t.id,action,comment,...extra});
   if(taskSession===token&&box.isConnected&&!$('tasksPanel').hidden)await openTasks();
  }catch(e){if(taskSession===token&&box.isConnected)$('taskStatus').textContent=e.status===409?'Статус задачи изменился. Откройте список задач заново и проверьте результат.':e.message}
  finally{changing=false;enabled.forEach(el=>el.disabled=false)}
 }
 if(data.manager&&['new','in_progress'].includes(status)){const management=document.createElement('div');management.className='desktop-task-management';box.append(management);let assignee='',due='';field(management,'ID сотрудника',t.assignee_id||'',v=>assignee=v,'number');assignee=t.assignee_id||'';field(management,'Срок','',v=>due=v,'datetime-local');action(management,'Назначить',()=>{if(!assignee||!due){$('taskStatus').textContent='Укажите сотрудника и срок';return}change('assign',{assignee_id:Number(assignee),due_at:new Date(due).toISOString()})})}
 if(t.assignee_id===data.user_id&&status==='new')action(box,'В работу',()=>change('start'));
 if(t.assignee_id===data.user_id&&status==='in_progress'){const photo=document.createElement('input');photo.type='file';photo.accept='image/jpeg,image/png';const label=document.createElement('label');label.textContent='Фото устранения (обязательно)';label.append(photo);box.append(label);action(box,'На проверку',async()=>{const file=photo.files[0];if(!file||file.size>5*1024*1024||!['image/jpeg','image/png'].includes(file.type)){$('taskStatus').textContent='Прикрепите JPG или PNG до 5 МБ';return}const session=token;try{const encoded=await fileBase64(file);if(session===token)await change('submit',{photo:encoded})}catch(e){$('taskStatus').textContent=e.message}})}
 action(box,'Фото до / после',()=>showTaskPhotos(t,box));
 if(data.manager&&t.assignee_id!==data.user_id&&status==='review'){const management=document.createElement('div');management.className='desktop-task-management';box.append(management);action(management,'Подтвердить',()=>change('approve'));action(management,'Вернуть',()=>change('return'))}
 action(box,'История',async()=>{try{const result=await api('tasks/history',{id:t.id});const pre=document.createElement('pre');pre.style.whiteSpace='pre-wrap';pre.textContent=result.history.map(x=>new Date(x.created_at).toLocaleString()+' · '+x.action+' · '+(x.details.comment||'')).join('\n')||'Нет изменений';box.append(pre)}catch(e){$('taskStatus').textContent=e.message}});col.append(box)}$('taskBoard').append(col)}
 }catch(e){$('taskStatus').textContent=e.message}
}
$('tasks').onclick=openTasks;

const kindLabels={fridge:'Холодильник',freezer:'Морозильник',food_temperature:'Температура продукции',fryer_oil:'Фритюрное масло',equipment:'Контроль оборудования'};
async function openHaccp(){
 for(const id of ['builder','checksPanel','tasksPanel'])$(id).hidden=true;
 $('haccpPanel').hidden=false;$('title').textContent='ХАССП';for(const id of ['haccpCreate','haccpList','haccpHistory'])$(id).replaceChildren();
 try{const data=await api('haccp/equipment');
 if(data.manager){const box=$('haccpCreate');const rest=document.createElement('select'),kind=document.createElement('select');const rs=await api('restaurants');options(rest,rs.restaurants.map(x=>[x.key,x.name]));options(kind,Object.entries(kindLabels));box.append(rest,kind);let name='',lower='',upper='';field(box,'Название оборудования или точки контроля','',v=>name=v);field(box,'Нижняя граница','',v=>lower=v);field(box,'Верхняя граница','',v=>upper=v);action(box,'Добавить точку контроля',async()=>{try{await api('haccp/equipment/save',{restaurant_key:rest.value,kind:kind.value,name,lower_limit:lower,upper_limit:upper});await openHaccp();$('haccpStatus').textContent='Точка добавлена'}catch(e){$('haccpStatus').textContent=e.message}})}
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
 try{const t=await api('templates'),r=await api('restaurants');const box=$('scheduleCreate'),rest=document.createElement('select'),tpl=document.createElement('select'),freq=document.createElement('select');options(rest,r.restaurants.map(x=>[x.key,x.name]));options(tpl,t.templates.map(x=>[x.id+':'+x.version,x.title+' v'+x.version]));options(freq,[['daily','Ежедневно'],['weekly','Еженедельно'],['monthly','Ежемесячно']]);box.append(rest,tpl,freq);let due='';field(box,'Первый срок (МСК)','',v=>due=v,'datetime-local');action(box,'Создать расписание',async()=>{try{const [id,version]=tpl.value.split(':').map(Number);await api('schedules/save',{restaurant_key:rest.value,template_id:id,version,frequency:freq.value,next_due:due+':00+03:00'});await openSchedule()}catch(e){$('scheduleStatus').textContent=e.message}})}catch(e){if(e.status!==403)throw e}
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
async function showCheckPhotos(c){const form=$('checkForm');form.replaceChildren();form.hidden=false;const session=token;try{const data=await api('checks/photos',{id:c.id});if(session!==token)return;if(!data.photos.length)form.textContent='Фотографий нет';for(const p of data.photos){const row=document.createElement('p');row.textContent='Вопрос '+p.question_key+' · '+new Date(p.created_at).toLocaleString();action(row,'Посмотреть',async()=>{try{if(session!==token)return;const r=await fetch('/api/control/photos/'+p.id,{headers:{Authorization:'Bearer '+session}});if(!r.ok)throw new Error('Фото недоступно');const blob=await r.blob();if(session!==token||!row.isConnected)return;const encoded=await fileBase64(blob);if(session!==token||!row.isConnected)return;const img=document.createElement('img');img.style.maxWidth='100%';img.alt='Фото проверки';img.src='data:'+blob.type+';base64,'+encoded;row.append(img)}catch(e){$('checkStatus').textContent=e.message}});form.append(row)}}catch(e){$('checkStatus').textContent=e.message}}

async function showTaskPhotos(t,box){const session=token;try{const data=await api('tasks/photos',{id:t.id});if(session!==token||!box.isConnected)return;const panel=document.createElement('div');box.append(panel);const items=[...(data.before?[{...data.before,label:'До устранения',path:'photos/'}]:[]),...data.after.map(p=>({...p,label:'После устранения',path:'task-photos/'}))];if(!items.length)panel.textContent='Фотографий нет';for(const p of items){const row=document.createElement('p');row.textContent=p.label+' · '+new Date(p.created_at).toLocaleString()+' · ID автора: '+p.uploaded_by;panel.append(row);action(row,'Посмотреть',async()=>{try{if(session!==token)return;const r=await fetch('/api/control/'+p.path+p.id,{headers:{Authorization:'Bearer '+session}});if(!r.ok)throw new Error('Фото недоступно');const blob=await r.blob();const encoded=await fileBase64(blob);if(session!==token||!row.isConnected)return;const img=document.createElement('img');img.alt=p.label;img.style.maxWidth='100%';img.src='data:'+blob.type+';base64,'+encoded;row.append(img)}catch(e){$('taskStatus').textContent=e.message}})}}catch(e){$('taskStatus').textContent=e.message}}

$('analytics').onclick=async()=>{for(const el of document.querySelectorAll('main > section[id]'))el.hidden=true;$('analyticsPanel').hidden=false;$('title').textContent='Аналитика';$('analyticsResults').replaceChildren();const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'}).format(new Date());$('analyticsStart').value=today.slice(0,8)+'01';$('analyticsEnd').value=today;const session=token;try{const r=await api('restaurants');if(session!==token)return;options($('analyticsRest'),[['','Все доступные рестораны'],...r.restaurants.map(x=>[x.key,x.name])]);await refreshAnalytics()}catch(e){$('analyticsStatus').textContent=e.message}};
for(const el of document.querySelectorAll('aside button:not(#analytics)'))el.addEventListener('click',()=>{$('analyticsPanel').hidden=true;$('analyticsResults').replaceChildren()});
$('analyticsRefresh').onclick=refreshAnalytics;
async function refreshAnalytics(){const session=token;const out=$('analyticsResults');out.replaceChildren();$('analyticsStatus').textContent='Загрузка…';try{const filter={start:$('analyticsStart').value,end:$('analyticsEnd').value,restaurant_key:$('analyticsRest').value||null};const [data,trends,rating]=await Promise.all([api('analytics',filter),api('analytics/trends',filter),api('analytics/rating',filter)]);if(session!==token||$('analyticsPanel').hidden)return;const score=v=>v===null?'Нет оценок':v+'%';const cards=document.createElement('div');cards.style.cssText='display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px';for(const [label,value] of [['Средняя оценка',score(data.summary.average_score)],['Завершённые проверки',data.summary.completed],['Созданные задачи',data.summary.tasks_created],['Критические задачи',data.summary.critical_tasks],['Просрочено сейчас',data.summary.overdue_now]]){const card=document.createElement('fieldset');const h=document.createElement('legend');h.textContent=label;const v=document.createElement('h2');v.textContent=value;card.append(h,v);cards.append(card)}out.append(cards);const h=document.createElement('h3');h.textContent='Рейтинг по средней оценке проверок';out.append(h);for(const r of data.restaurants){const p=document.createElement('p');p.textContent=r.name+' · '+score(r.average_score)+' · проверок: '+r.completed+' · задач: '+r.tasks_created+' · просрочено сейчас: '+r.overdue_now;out.append(p);if(r.average_score!==null){const bar=document.createElement('progress');bar.max=100;bar.value=r.average_score;bar.style.width='100%';out.append(bar)}}renderTerritoryAnalytics(out,data);renderAnalyticsTrends(out,trends);renderControlRating(out,rating);$('analyticsStatus').textContent='Просроченные задачи показаны на текущий момент, остальные показатели — за выбранный период.'}catch(e){$('analyticsStatus').textContent=e.message}}

function renderAnalyticsTrends(out,data){const h=document.createElement('h3');h.textContent='Сравнение с '+data.previous_start+' — '+data.previous_end;out.append(h);for(const [key,label,suffix] of [['average_score','Средняя оценка','%'],['completed','Проверки',''],['readings','Записи ХАССП',''],['deviations','Отклонения ХАССП','']]){const p=document.createElement('p');const a=data.current[key],b=data.previous[key];const delta=a===null||b===null?null:Math.round((a-b)*100)/100;p.textContent=label+': '+(a===null?'нет данных':a+suffix)+' / ранее '+(b===null?'нет данных':b+suffix)+(delta===null?'':' · изменение '+(delta>0?'+':'')+delta+(suffix?' п.п.':''));out.append(p)}const title=document.createElement('h3');title.textContent='Динамика оценок по дням';out.append(title);const wrap=document.createElement('div');wrap.style.overflowX='auto';const chart=document.createElement('div');chart.style.cssText='display:flex;align-items:flex-end;gap:4px;min-height:170px;width:max-content';for(const d of data.daily){const col=document.createElement('div');col.style.cssText='width:42px;text-align:center;font-size:11px';const val=document.createElement('div');val.textContent=d.average_score===null?'—':d.average_score+'%';const bar=document.createElement('div');bar.style.cssText='margin:3px auto;width:22px;border-radius:4px;background:#d71920;height:'+(d.average_score===null?0:Math.max(2,d.average_score*1.2))+'px';const date=document.createElement('div');date.textContent=d.date.slice(8)+'.'+d.date.slice(5,7);col.append(val,bar,date);chart.append(col)}wrap.append(chart);out.append(wrap)}

function renderControlRating(out,data){const h=document.createElement('h3');h.textContent='Комплексный рейтинг ресторанов';out.append(h);const notice=document.createElement('p');notice.textContent='Академия — в разработке. Вес обучения 5% временно не учитывается; итоговый рейтинг недоступен до подключения всех направлений.';out.append(notice);const labels={audits:'Аудиты',checklists:'Чек-листы',haccp:'ХАССП',tasks:'Задачи в срок',learning:'Обучение — в разработке',mystery_guest:'Тайный гость'};for(const r of data.restaurants){const box=document.createElement('fieldset');const title=document.createElement('legend');title.textContent=r.name;box.append(title);const p=document.createElement('p');p.textContent=r.rating!==null?'Итоговый рейтинг: '+r.rating+'%':r.provisional===null?'Нет данных':'Предварительная оценка: '+r.provisional+'% (не итоговый рейтинг)';box.append(p);const coverage=document.createElement('p');coverage.textContent='Покрытие показателей: '+r.coverage+'%';box.append(coverage);for(const [key,weight] of Object.entries(data.weights)){const line=document.createElement('p');line.textContent=labels[key]+' (вес '+weight+'%): '+(r.components[key]===null?'Нет данных':r.components[key]+'%');box.append(line)}out.append(box)}}

function renderTerritoryAnalytics(out,data){const h=document.createElement('h3');h.textContent='Аналитика по ТУ';out.append(h);for(const t of data.territories){const box=document.createElement('fieldset');const title=document.createElement('legend');title.textContent=t.name;box.append(title);const p=document.createElement('p');p.textContent='Ресторанов: '+t.restaurants+' · Средняя оценка: '+(t.average_score===null?'Нет оценок':t.average_score+'%')+' · Проверок: '+t.completed+' · Задач: '+t.tasks_created+' · Критических: '+t.critical_tasks+' · Просрочено сейчас: '+t.overdue_now;box.append(p);for(const r of data.restaurants.filter(r=>r.territory_manager_id===t.manager_id)){action(box,r.name+' — '+(r.average_score===null?'нет оценок':r.average_score+'%'),()=>{$('analyticsRest').value=r.restaurant_key;refreshAnalytics()})}out.append(box)}}
