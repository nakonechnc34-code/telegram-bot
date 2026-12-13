(()=>{'use strict';
const $=id=>document.getElementById(id);
const portalMode=document.querySelector('meta[name="wokker-portal"]')?.content;
const portalGuest=portalMode==='control-guest',portal=portalGuest||portalMode==='control-mobile';
const portalHeaders=portal?{'X-Wokker-Portal':portalMode}:undefined;
const raw=/^#id=([1-9][0-9]{0,18})$/.exec(location.hash)?.[1];
const validId=value=>typeof value==='string'&&/^[1-9][0-9]{0,18}$/.test(value)&&BigInt(value)<(1n<<63n);
const id=raw||'';
const valid=validId(id);
function encodeBody(body){
 // PostgreSQL bigint IDs must not be rounded through JavaScript Number.
 if(!Object.hasOwn(body,'id'))return JSON.stringify(body);
 const {id:identifier,...rest}=body;
 if(!validId(identifier))throw Error('Некорректный идентификатор.');
 const json=JSON.stringify(rest);
 return '{"id":'+identifier+(json==='{}'?'}':','+json.slice(1));
}
const desktopKey='wokker_control_token',mobileKey='wokker_control_mobile_token';
const mobile=matchMedia('(max-width: 650px)').matches;
let key=mobile?mobileKey:desktopKey;
function stored(k){try{return sessionStorage.getItem(k)||''}catch{return ''}}
function store(k,value){try{if(value)sessionStorage.setItem(k,value);else sessionStorage.removeItem(k)}catch{}}
let token=portal?'portal':stored(key);
if(!portal&&!token){const other=key===mobileKey?desktopKey:mobileKey;if(stored(other)){key=other;token=stored(other)}}
let generation=0,controller=new AbortController(),urls=[],preparedPDF=null;
const labels={passed:'Соответствует',failed:'Нарушение',excluded:'Не применимо',evidence:'Доказательство',unanswered:'Нет ответа',unknown:'Требует проверки',new:'Новая',in_progress:'В работе',review:'На проверке',closed:'Закрыта'};
const add=(parent,tag,text='',cls='')=>{const el=document.createElement(tag);el.textContent=String(text);if(cls)el.className=cls;parent.append(el);return el};
const score=x=>x==null?'Нет данных':Number(x).toLocaleString('ru-RU',{maximumFractionDigits:2})+'%';
const date=x=>x?new Date(x).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК':'Не указан';
function status(text='',error=false){$('status').textContent=text;$('status').classList.toggle('error',error)}
function clear(){generation++;preparedPDF=null;$('share-pdf').hidden=true;$('share-pdf').textContent='Поделиться PDF';controller.abort();controller=new AbortController();for(const url of urls)URL.revokeObjectURL(url);urls=[];$('report').replaceChildren();$('workspace').hidden=true}
function loginNeeded(message){clear();if(!portal&&stored(key)===token)store(key,'');token=portal?'portal':'';$('login').hidden=portal||!valid;status(message,true)}
async function request(path,body,kind='json',authenticate=true){
 const epoch=generation,session=token;
 const headers={'Content-Type':'application/json',...(portalHeaders||{'X-Control-Session':key===mobileKey?'mobile':'desktop'})};
 if(authenticate&&!portal)headers.Authorization='Bearer '+session;
 const r=await fetch('/api/control/'+path,{method:'POST',headers,body:encodeBody(body),cache:'no-store',credentials:'same-origin',signal:controller.signal});
 if(epoch!==generation||session!==token)throw Error('stale');
 if(!r.ok){const e=Error(r.status===404?'Отчёт недоступен.':r.status===409?'Материалы изменились. Обновите отчёт и проверьте их повторно.':r.status===413?'Превышен допустимый объём материалов.':r.status===401||r.status===403?'Доступ запрещён. Войдите повторно.':'Не удалось выполнить запрос.');e.status=r.status;throw e}
 if(kind==='json')return r.json();
 const blob=await r.blob();
 if((kind==='pdf'&&blob.type!=='application/pdf')||(kind==='photo'&&!['image/png','image/jpeg'].includes(blob.type)))throw Error('Неверный формат ответа.');
 return blob;
}
function handle(e){if(e.name==='AbortError'||e.message==='stale')return;if(e.status===401||e.status===403){loginNeeded(e.message);return}status(e.message||'Нет соединения.',true)}
function action(parent,label,fn){const b=add(parent,'button',label);b.type='button';b.onclick=async()=>{if(b.disabled)return;b.disabled=true;const epoch=generation;try{await fn()}catch(e){if(epoch===generation)handle(e)}finally{if(b.isConnected)b.disabled=false}};return b}
function photo(parent,label,path,body,onLoaded){if(!body.photo_id)return;const box=add(parent,'div');action(box,label,async()=>{const epoch=generation;const blob=await request(path,body,'photo');if(epoch!==generation||!box.isConnected)return;const src=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('Не удалось открыть фото.'));reader.readAsDataURL(blob)});if(epoch!==generation||!box.isConnected)return;const img=add(box,'img','','photo');img.src=src;img.alt=label;if(onLoaded){try{await img.decode()}catch(e){img.remove();throw Error('Не удалось открыть фото.')}if(epoch!==generation||!box.isConnected)return;onLoaded()}box.querySelector('button').remove()})}
function render(r){
 const root=$('report');root.replaceChildren();
 const cover=add(root,'section');add(cover,'h2',r.title);add(cover,'p',r.restaurant_name+' · '+date(r.completed_at),'muted');
 const metrics=add(cover,'div','','metrics');
 for(const [label,value] of [['Итог',score(r.score)],['Нарушения',r.violations.length],['Критические',r.critical_count],['Фото',r.photo_count]]){const box=add(metrics,'div','','metric');add(box,'span',label);add(box,'strong',value)}
 add(cover,'h3','Управленческое резюме');add(cover,'p',r.management_summary);
 const history=add(root,'section');add(history,'h2','Динамика и сравнение');for(const h of r.history)add(history,'p',date(h.completed_at)+' · '+score(h.score));if(!r.history.length)add(history,'p','Нет данных');
 const network=r.network_comparison;add(history,'p',network?'Рейтинг: '+(network.rank??'—')+' из '+network.scored_restaurants+' · Среднее: '+score(network.average_score):'Сравнение с сетью недоступно.');
 const violations=add(root,'section');add(violations,'h2','Нарушения и устранение');
 if(!r.violations.length)add(violations,'p','Нарушений не выявлено.');
 for(const v of r.violations){
  const before=(v.before_photo_ids?.length?v.before_photo_ids:[v.before_photo_id]).filter(Boolean);
  const t=v.correction,after=t?.after_photo_ids||[];
  const compact=!before.length&&!after.length&&!v.comment;
  const box=add(violations,'div','','violation'+(compact?' compact-violation':''));
  const line=add(box,'div','','violation-line');
  const number=String(v.key||'').split(':').map(n=>/^\d+$/.test(n)?String(Number(n)+1):n).join('.');
  add(line,'strong',(number?number+' · ':'')+v.text+(v.critical?' · Критическое':''));
  if(v.comment)add(box,'p',v.comment);
  const meta=t?(labels[t.status]||'Нет данных')+' · Срок: '+date(t.due_at)+(t.overdue?' · Просрочено':''):'Сведения об исправлении недоступны.';
  add(box,'p',meta,t?.overdue?'overdue':'muted');
  if(v.repeat?.previous_failed)add(box,'p','Повтор: '+v.repeat.consecutive+' подряд');
  if(r.privacy_pending&&!before.length)add(box,'p','Материалы на согласовании','muted');
  if(before.length||after.length){
   const e=add(box,'div','','evidence');
   for(const pid of before)photo(e,'Фото до','checks/report/photo',{id,photo_id:pid});
   if(after.length)photo(e,'Последнее фото после','checks/operational/evidence',{id:t.id,kind:'after',photo_id:after[0]});
  }
 }
 const detail=add(root,'section');add(detail,'h2','Полный чек-лист');
 for(const s of r.sections){add(detail,'h3',s.title+' · '+score(s.score));for(const q of s.items){const box=add(detail,'div','','question');add(box,'strong',q.text);add(box,'p',labels[q.status]||'Нет оценки',q.status==='failed'?'failed':q.status==='passed'?'passed':'muted');if(q.value!=null)add(box,'p','Ответ: '+({yes:'Да',no:'Нет',na:'Не применимо',photo:'Фото'}[q.value]||String(q.value)));if(q.comment)add(box,'p',q.comment);for(const pid of q.photo_ids||(q.photo_id?[q.photo_id]:[]))photo(box,'Показать фото','checks/report/photo',{id,photo_id:pid})}}
 add(root,'p','Аудитор: личность скрыта · Сформировано '+date(r.generated_at),'muted');
}
async function load(){clear();$('login').hidden=true;status('Проверка доступа…');if(!valid){status('Некорректная ссылка на отчёт.',true);return}const epoch=generation;try{
 if(!token){
  let resumed;
  for(const candidate of [mobile?mobileKey:desktopKey,mobile?desktopKey:mobileKey]){
   key=candidate;
   try{resumed=await request('session/resume',{},'json',false)}catch(e){if(e.status!==401&&e.status!==403)throw e;continue}
   if(epoch!==generation)return;
   if(resumed.token&&resumed.client_kind===(key===mobileKey?'mobile':'desktop')){token=resumed.token;store(key,token);break}
  }
  if(epoch!==generation)return;
  if(!token){loginNeeded('Войдите для просмотра отчёта.');return}
 }
 const data=await request('checks/operational',{id});if(epoch!==generation)return;render(data.report);$('back-control').href=portal?(mobile||portalGuest?'/control/portal-mobile':'/control'):key===mobileKey?'/control/mobile':'/control';$('workspace').hidden=false;$('share-pdf').hidden=!mobile||typeof navigator.share!=='function'||typeof navigator.canShare!=='function';status('')}catch(e){if(epoch===generation)handle(e)}}
$('login').onsubmit=async e=>{e.preventDefault();if(portal)return;const form=e.currentTarget,button=form.querySelector('button'),epoch=generation;button.disabled=true;try{const data=await request(mobile?'mobile/login':'login',{login:form.elements.login.value,password:form.elements.password.value},'json',false);if(epoch!==generation)return;key=data.client_kind==='mobile'?mobileKey:desktopKey;token=data.token;store(key,token);form.reset();await load()}catch(e){if(epoch===generation)handle(e)}finally{form.elements.password.value='';button.disabled=false}};
$('refresh').onclick=load;
$('download').onclick=async()=>{const epoch=generation,session=token,b=$('download');b.disabled=true;const current=()=>epoch===generation&&session===token&&!$('workspace').hidden;try{
 if(mobile&&!portal){ControlReport.downloadNative(id,session,key===mobileKey?'mobile':'desktop',current);status('Запрошено скачивание PDF.')}
 else{const file=await ControlReport.pdfFile(id,portal?'':session,current,portalHeaders);if(file&&current())ControlReport.downloadFile(file)}
}catch(e){if(current())handle(e)}finally{b.disabled=false}};
$('share-pdf').onclick=async()=>{const epoch=generation,session=token,b=$('share-pdf');const current=()=>epoch===generation&&session===token&&!$('workspace').hidden;if(!current()||b.disabled)return;b.disabled=true;
 try{
  if(!preparedPDF){
   status('Подготовка PDF…');
   const file=await ControlReport.pdfFile(id,portal?'':session,current,portalHeaders);if(!file||!current())return;
   if(!ControlReport.fileShareSupported(file)){status('Отправка файлов не поддерживается. Скачайте PDF и отправьте его из «Файлов».',true);return}
   preparedPDF=file;b.textContent='Отправить PDF';status('PDF готов. Нажмите «Отправить PDF».');return;
  }
  await navigator.share({files:[preparedPDF]});
  if(current()){preparedPDF=null;b.textContent='Поделиться PDF';status('')}
 }catch(e){if(current()&&e.name!=='AbortError')status(e.message||'Не удалось поделиться PDF.',true)}finally{b.disabled=false}
};
$('logout').onclick=async()=>{const epoch=generation;try{if(portal){const response=await fetch('/api/portal/logout',{method:'POST',credentials:'same-origin',cache:'no-store'});if(!response.ok)throw Error('logout');if(epoch===generation){clear();location.replace('/')}return}await request('logout',{});if(epoch===generation)loginNeeded('Вы вышли из отчёта.')}catch(e){if(epoch===generation)status('Не удалось подтвердить выход. Проверьте соединение и повторите.',true)}};
window.addEventListener('pagehide',clear);
window.addEventListener('pageshow',e=>{if(e.persisted)load()});
window.addEventListener('hashchange',()=>location.reload());
load();
})();