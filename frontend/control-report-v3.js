(()=>{'use strict';
const statusLabels={passed:'Соответствует',failed:'Нарушение',excluded:'Не применимо',evidence:'Доказательство',unanswered:'Нет ответа',unknown:'Требует проверки'};
const add=(parent,tag,text='',cls='')=>{const el=document.createElement(tag);el.textContent=text;if(cls)el.className=cls;parent.append(el);return el};
const score=v=>v==null?'Без оценки':Number(v).toLocaleString('ru-RU',{maximumFractionDigits:2})+'%';
const date=v=>v?new Date(v).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК':'—';
const val=q=>q.value==null?'Нет ответа':q.type==='yes_no_na'?({yes:'Да',no:'Нет',na:'Не применимо'}[q.value]||'—'):q.type==='photo'?'Фото приложено':String(q.value)+(q.type==='temperature'?' °C':'');
function button(parent,text,fn){const b=add(parent,'button',text,'report-action');b.type='button';b.onclick=async()=>{if(b.disabled)return;b.disabled=true;try{await fn()}finally{b.disabled=false}};return b}
function readBlob(blob){return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('Не удалось прочитать фото.'));reader.readAsDataURL(blob)})}
function operationalActions(root,report,opts){
 // The report locator is not a credential. Never put a session in a link.
 const raw=report.id;
 if(typeof raw==='number'&&!Number.isSafeInteger(raw))return;
 const id=String(raw);
 if(!/^[1-9][0-9]{0,18}$/.test(id)||BigInt(id)>=(1n<<63n))return;
 const local='/control/operational#id='+id;
 const canonical='https://wokkeruser.ru'+local;
 const bar=add(root,'section','','operational-actions');
 add(bar,'strong','Operational 3.0','operational-title');
 add(bar,'p','Актуальный отчёт · фотографии и статусы устранения','report-muted');
 const controls=add(bar,'div','','operational-controls');
 const link=add(controls,'a','Открыть Operational 3.0','operational-primary');
 link.href=local;
 const notice=add(bar,'p','','report-muted');
 notice.setAttribute('role','status');
 const current=()=>opts.current()&&root.isConnected;
 async function download(){
  if(!current())return;
  notice.textContent='Формирование PDF…';
  let url;
  try{
   const response=await fetch('/api/control/checks/operational/pdf',{
    method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+opts.token},
    body:'{"id":'+id+'}',cache:'no-store'});
   if(!current())return;
   if(!response.ok)throw Error(response.status===413?'Отчёт превышает допустимый объём фотографий.':response.status===401||response.status===403?'Доступ запрещён. Войдите повторно.':response.status===404?'Отчёт недоступен.':'Не удалось сформировать PDF.');
   const blob=await response.blob();
   if(!current())return;
   if(blob.type!=='application/pdf')throw Error('Сервер не вернул PDF.');
   url=URL.createObjectURL(blob);
   const a=document.createElement('a');a.href=url;a.download='WOKKER-Operational-'+id+'.pdf';
   document.body.append(a);try{a.click()}finally{a.remove()}
   notice.textContent='PDF передан браузеру для скачивания.';
  }catch(e){if(current()){notice.textContent=e.message;opts.onError(e)}}
  finally{if(url)setTimeout(()=>URL.revokeObjectURL(url),30000)}
 }
 button(controls,'Скачать PDF',download);
 const shared=add(bar,'div','','operational-share');shared.hidden=true;
 const label=add(shared,'label','Защищённая ссылка');
 const input=add(label,'input');input.type='text';input.readOnly=true;input.value=canonical;
 button(controls,'Поделиться ссылкой',async()=>{
  if(!current())return;
  // Copy is the predictable fallback on desktop, mobile and installed PWA.
  shared.hidden=false;
  try{
   if(navigator.clipboard&&navigator.clipboard.writeText){
    await navigator.clipboard.writeText(canonical);
    if(current())notice.textContent='Ссылка скопирована. Получателю потребуется собственный доступ.';
    return;
   }
  }catch{}
  if(current()){input.focus();input.select();notice.textContent='Скопируйте выделенную ссылку. Получателю потребуется собственный доступ.'}
 });
 add(bar,'p','Для печати используйте скачанный PDF. Ссылка не предоставляет права доступа.','report-muted');
}
function render(target,r,opts){
 const root=add(target,'article','','control-report'),header=add(root,'div','','report-header');add(header,'span','ВОККЕР / КОНТРОЛЬ','report-brand');add(header,'h2',r.definition.title);add(header,'p',r.restaurant_name+' · Отчёт №'+r.id);add(header,'p','Версия '+r.version+' · Завершено: '+date(r.completed_at));add(header,'p','Срок: '+date(r.due_at));
 const s=r.summary,metrics=add(root,'div','','report-metrics');
 for(const [name,value] of [['Итоговая оценка',score(r.score)],['Нарушения',s.failed],['Соответствует',s.passed],['Баллы',s.earned+' / '+s.possible]]){const box=add(metrics,'div','','report-metric');add(box,'span',name);add(box,'strong',String(value))}
 add(root,'p','Не применимо: '+s.excluded+' · Доказательства: '+s.evidence+' · Без ответа: '+s.unanswered,'report-muted');if(s.unknown)add(root,'p','Некоторые исторические ответы требуют проверки. Итоговая оценка сохранена без пересчёта.','report-warning');
 if(r.review_required)add(root,'p','Материалы гостевого аудита ожидают проверки конфиденциальности. Для согласования откройте Operational 3.0 на компьютере.','report-warning');
 operationalActions(root,r,opts);
 const actions=add(root,'div','','report-actions'),photos=[];
 async function loadPhoto(item){if(item.loaded)return;if(!opts.current()||!root.isConnected)throw Error('Отчёт закрыт.');if(item.pending)return item.pending;item.pending=(async()=>{const response=await fetch('/api/control/checks/report/photo',{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+opts.token},body:JSON.stringify({id:r.id,photo_id:item.id}),cache:'no-store'});if(!response.ok)throw Error('Фото недоступно.');const blob=await response.blob();if(!['image/jpeg','image/png'].includes(blob.type))throw Error('Формат фотографии не поддерживается.');const src=await readBlob(blob);if(!opts.current()||!root.isConnected)throw Error('Отчёт закрыт.');const image=add(item.box,'img','','report-photo');image.alt='Фото пункта проверки';image.src=src;try{await image.decode()}catch(e){image.remove();throw Error('Не удалось открыть фото.')}item.loaded=true;item.button.hidden=true})();try{await item.pending}finally{item.pending=null}}
 const printBtn=button(actions,'Печать базового отчёта',async()=>{try{for(const photo of photos)await loadPhoto(photo);if(!opts.current()||!root.isConnected)return;const copy=root.cloneNode(true);copy.className='control-report control-print';copy.querySelectorAll('button,.report-actions,.operational-actions').forEach(x=>x.remove());document.body.append(copy);document.body.classList.add('control-printing');try{window.print()}finally{document.body.classList.remove('control-printing');copy.remove()}}catch(e){opts.onError(e)}}); 
 for(const section of r.sections){const block=add(root,'section','','report-section'),top=add(block,'div','','report-section-top');add(top,'h3',section.title);add(top,'strong',score(section.score));add(block,'p',section.earned+' / '+section.possible+' баллов · Нарушения: '+section.failed,'report-muted');
 for(const q of section.items){const row=add(block,'div','','report-question'),line=add(row,'div','','report-question-head');add(line,'strong',q.text);add(line,'span',statusLabels[q.status]||'—','report-state '+q.status);if(q.critical)add(row,'span','Критический пункт','report-critical');add(row,'p','Ответ: '+val(q));if(['number','temperature'].includes(q.type))add(row,'p','Допустимый диапазон: '+q.lower+' … '+q.upper,'report-muted');if(q.comment)add(row,'p','Комментарий: '+q.comment,'report-comment');if(q.photo_id){const box=add(row,'div','','report-photo-box'),item={id:q.photo_id,box,loaded:false,pending:null};item.button=button(box,'Показать фото',async()=>{try{await loadPhoto(item)}catch(e){opts.onError(e)}});photos.push(item)}}}
 if(r.review_required)printBtn.disabled=true;
 if(photos.length)add(actions,'span','В базовый отчёт включаются фотографии проверки ('+photos.length+').','report-muted');
}
window.ControlReport={render};
})();