(()=>{'use strict';
const $=id=>document.getElementById(id);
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
let token=sessionStorage.getItem(key)||'';
if(!token){key=key===mobileKey?desktopKey:mobileKey;token=sessionStorage.getItem(key)||''}
let generation=0,controller=new AbortController(),urls=[];
const labels={passed:'Соответствует',failed:'Нарушение',excluded:'Не применимо',evidence:'Доказательство',unanswered:'Нет ответа',unknown:'Требует проверки',new:'Новая',in_progress:'В работе',review:'На проверке',closed:'Закрыта'};
const add=(parent,tag,text='',cls='')=>{const el=document.createElement(tag);el.textContent=String(text);if(cls)el.className=cls;parent.append(el);return el};
const score=x=>x==null?'Нет данных':Number(x).toLocaleString('ru-RU',{maximumFractionDigits:2})+'%';
const date=x=>x?new Date(x).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК':'Не указан';
function status(text='',error=false){$('status').textContent=text;$('status').classList.toggle('error',error)}
function clear(){generation++;controller.abort();controller=new AbortController();for(const url of urls)URL.revokeObjectURL(url);urls=[];$('report').replaceChildren();$('workspace').hidden=true}
function loginNeeded(message){clear();if(sessionStorage.getItem(key)===token)sessionStorage.removeItem(key);token='';$('login').hidden=!valid;status(message,true)}
async function request(path,body,kind='json',authenticate=true){
 const epoch=generation,session=token;
 const headers={'Content-Type':'application/json'};
 if(authenticate)headers.Authorization='Bearer '+session;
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
function privacyReview(root,review){
 const box=add(root,'section','','privacy-review');
 add(box,'h2','Проверка конфиденциальности');
 add(box,'p',review.published?'Материалы согласованы.':'Материалы не опубликованы.');
 add(box,'p','Доступно только HR и супер-администратору. Проверьте, что ответы, комментарии и фотографии не позволяют установить личность тайного гостя. Не публикуйте материалы при наличии таких сведений.','muted');
 const raw=add(box,'details');add(raw,'summary','Исходные ответы');add(raw,'pre',JSON.stringify(review.answers,null,2));
 if(review.comments.length){add(box,'h3','Комментарии к устранению');for(const comment of review.comments)add(box,'p',comment)}
 const total=review.before.length+review.after.length;let opened=0;
 const progress=add(box,'p','Проверено фотографий: 0 из '+total,'muted');
 const confirm=add(box,'label');const cb=add(confirm,'input');cb.type='checkbox';add(confirm,'span','Я проверил все материалы. Они не раскрывают личность тайного гостя.');
 const publish=action(box,'Согласовать публикацию',async()=>{
   if(!review.complete||opened!==total||!cb.checked)return;
   await request('checks/operational/review',{id,revision:review.revision,approved:true});await load()
 });
 const update=()=>{publish.disabled=!review.complete||opened!==total||!cb.checked;progress.textContent='Проверено фотографий: '+opened+' из '+total};
 cb.onchange=update;update();
 const viewed=()=>{opened++;update()};
 if(!review.complete)add(box,'p','Материалы превышают предел проверки. Публикация недоступна.','muted');
 for(const p of review.before)photo(box,'Проверить фото до · '+p.photo_id,'checks/report/photo',{id,photo_id:p.photo_id},viewed);
 for(const p of review.after)photo(box,'Проверить фото после · '+p.photo_id,'checks/operational/evidence',{id:p.task_id,kind:'after',photo_id:p.photo_id},viewed);
 if(review.published)action(box,'Отозвать согласование',async()=>{await request('checks/operational/review',{id,revision:review.revision,approved:false});await load()});
}
function render(r){
 const root=$('report');root.replaceChildren();
 if(r.review_required)add(root,'p','Материалы гостевого аудита ожидают проверки конфиденциальности. В PDF до согласования доступны только оценка и структурированные результаты.','privacy-notice');
 const cover=add(root,'section');add(cover,'h2',r.title);add(cover,'p',r.restaurant_name+' · '+date(r.completed_at),'muted');
 const metrics=add(cover,'div','','metrics');
 for(const [label,value] of [['Итог',score(r.score)],['Нарушения',r.violations.length],['Критические',r.critical_count],['Фото',r.photo_count]]){const box=add(metrics,'div','','metric');add(box,'span',label);add(box,'strong',value)}
 add(cover,'h3','Управленческое резюме');add(cover,'p',r.management_summary);
 const history=add(root,'section');add(history,'h2','Динамика и сравнение');for(const h of r.history)add(history,'p',date(h.completed_at)+' · '+score(h.score));if(!r.history.length)add(history,'p','Нет данных');
 const network=r.network_comparison;add(history,'p',network?'Рейтинг: '+(network.rank??'—')+' из '+network.scored_restaurants+' · Среднее: '+score(network.average_score):'Сравнение с сетью недоступно.');
 const violations=add(root,'section');add(violations,'h2','Нарушения и устранение');
 if(!r.violations.length)add(violations,'p','Нарушений не выявлено.');
 for(const v of r.violations){const box=add(violations,'div','','violation');add(box,'strong',v.text+(v.critical?' · Критическое':''));if(v.comment)add(box,'p',v.comment);const t=v.correction;add(box,'p',t?(labels[t.status]||'Нет данных')+' · Срок: '+date(t.due_at)+(t.overdue?' · Просрочено':''):'Сведения об исправлении недоступны.',t?.overdue?'overdue':'muted');if(v.repeat?.previous_failed)add(box,'p','Повтор: '+v.repeat.consecutive+' подряд');const e=add(box,'div','','evidence');photo(e,'Фото до','checks/report/photo',{id,photo_id:v.before_photo_id});if(t?.after_photo_ids?.length)photo(e,'Последнее фото после','checks/operational/evidence',{id:t.id,kind:'after',photo_id:t.after_photo_ids[0]})}
 const detail=add(root,'section');add(detail,'h2','Полный чек-лист');
 for(const s of r.sections){add(detail,'h3',s.title+' · '+score(s.score));for(const q of s.items){const box=add(detail,'div','','question');add(box,'strong',q.text);add(box,'p',labels[q.status]||'Нет оценки',q.status==='failed'?'failed':q.status==='passed'?'passed':'muted');if(q.value!=null)add(box,'p','Ответ: '+({yes:'Да',no:'Нет',na:'Не применимо',photo:'Фото'}[q.value]||String(q.value)));if(q.comment)add(box,'p',q.comment);photo(box,'Показать фото','checks/report/photo',{id,photo_id:q.photo_id})}}
 if(r.privacy_review)privacyReview(root,r.privacy_review);
 add(root,'p','Аудитор: личность скрыта · Сформировано '+date(r.generated_at),'muted');
}
async function load(){clear();$('login').hidden=true;status('Проверка доступа…');if(!valid){status('Некорректная ссылка на отчёт.',true);return}if(!token){loginNeeded('Войдите для просмотра отчёта.');return}const epoch=generation;try{const data=await request('checks/operational',{id});if(epoch!==generation)return;render(data.report);$('back-control').href=key===mobileKey?'/control/mobile':'/control';$('workspace').hidden=false;status('')}catch(e){if(epoch===generation)handle(e)}}
$('login').onsubmit=async e=>{e.preventDefault();const form=e.currentTarget,button=form.querySelector('button'),epoch=generation;button.disabled=true;try{const data=await request(mobile?'mobile/login':'login',{login:form.elements.login.value,password:form.elements.password.value},'json',false);if(epoch!==generation)return;key=data.client_kind==='mobile'?mobileKey:desktopKey;token=data.token;sessionStorage.setItem(key,token);form.reset();await load()}catch(e){if(epoch===generation)handle(e)}finally{form.elements.password.value='';button.disabled=false}};
$('refresh').onclick=load;
$('download').onclick=async()=>{const epoch=generation,b=$('download');b.disabled=true;try{const blob=await request('checks/operational/pdf',{id},'pdf');if(epoch!==generation)return;const url=URL.createObjectURL(blob);urls.push(url);const a=document.createElement('a');a.href=url;a.download='WOKKER-Operational-'+id+'.pdf';document.body.append(a);a.click();a.remove()}catch(e){if(epoch===generation)handle(e)}finally{b.disabled=false}};
$('logout').onclick=async()=>{const epoch=generation;try{await request('logout',{})}catch(e){if(epoch===generation)status('Не удалось подтвердить завершение сессии на сервере.',true)}finally{if(epoch===generation)loginNeeded('Вы вышли из отчёта.')}};
window.addEventListener('pagehide',clear);
window.addEventListener('pageshow',e=>{if(e.persisted)load()});
window.addEventListener('hashchange',()=>location.reload());
load();
})();