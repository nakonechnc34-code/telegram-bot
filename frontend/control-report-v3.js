(()=>{'use strict';
const statusLabels={passed:'Соответствует',failed:'Нарушение',excluded:'Не применимо',evidence:'Доказательство',unanswered:'Нет ответа',unknown:'Требует проверки'};
const add=(parent,tag,text='',cls='')=>{const el=document.createElement(tag);el.textContent=text;if(cls)el.className=cls;parent.append(el);return el};
const score=v=>v==null?'Без оценки':Number(v).toLocaleString('ru-RU',{maximumFractionDigits:2})+'%';
const date=v=>v?new Date(v).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК':'—';
const val=q=>q.value==null?'Нет ответа':q.type==='yes_no_na'?({yes:'Да',no:'Нет',na:'Не применимо'}[q.value]||'—'):q.type==='photo'?'Фото приложено':String(q.value)+(q.type==='temperature'?' °C':'');
function button(parent,text,fn){const b=add(parent,'button',text,'report-action');b.type='button';b.onclick=async()=>{if(b.disabled)return;b.disabled=true;try{await fn()}finally{b.disabled=false}};return b}
function readBlob(blob){return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('Не удалось прочитать фото.'));reader.readAsDataURL(blob)})}
// Download actual PDF bytes; native file sharing is explicitly file-only.
async function pdfFile(raw,token,current){
 const id=String(raw);
 if(typeof raw==='number'&&!Number.isSafeInteger(raw)||!/^[1-9][0-9]{0,18}$/.test(id)||BigInt(id)>=(1n<<63n))throw Error('Некорректный номер отчёта.');
 const response=await fetch('/api/control/checks/operational/pdf',{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+token},body:'{"id":'+id+'}',cache:'no-store'});
 if(!current())return null;
 if(!response.ok)throw Error(response.status===413?'Отчёт превышает допустимый объём фотографий.':response.status===401||response.status===403?'Доступ запрещён. Войдите повторно.':response.status===404?'Отчёт недоступен.':'Не удалось сформировать PDF.');
 const blob=await response.blob();
 if(!current())return null;
 if(blob.type!=='application/pdf')throw Error('Сервер не вернул PDF.');
 return new File([blob],'WOKKER-Отчёт-'+id+'.pdf',{type:'application/pdf'});
}
function downloadFile(file){
 const url=URL.createObjectURL(file),a=document.createElement('a');
 a.href=url;a.download=file.name;document.body.append(a);
 try{a.click()}finally{a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000)}
}
function fileShareSupported(file){
 try{return typeof navigator.share==='function'&&typeof navigator.canShare==='function'&&navigator.canShare({files:[file]})}catch{return false}
}
function reportActions(root,report,opts){
 const bar=add(root,'section','','operational-actions'),controls=add(bar,'div','','operational-controls');
 const notice=add(bar,'p','','report-muted');notice.setAttribute('role','status');
 const current=()=>opts.current()&&root.isConnected;
 let prepared=null,shareFileButton=null;
 button(controls,'Скачать PDF',async()=>{
  if(!current())return;
  notice.textContent='Формирование PDF…';
  try{
   const file=await pdfFile(report.id,opts.token,current);if(!file||!current())return;
   prepared=opts.mobile?file:null;
   if(shareFileButton)shareFileButton.hidden=!fileShareSupported(file);
   downloadFile(file);
   notice.textContent='PDF передан браузеру для скачивания.';
  }catch(e){if(current()){notice.textContent=e.message;opts.onError(e)}}
 });
 if(opts.mobile){
  // Separate tap keeps iOS transient user activation for the native file share.
  shareFileButton=button(controls,'Поделиться PDF',async()=>{
   if(!current()||!prepared||!fileShareSupported(prepared))return;
   try{await navigator.share({files:[prepared]})}catch(e){if(current()&&e.name!=='AbortError'){notice.textContent='Не удалось поделиться файлом. Откройте скачанный PDF в приложении «Файлы».'}}
  });
  shareFileButton.hidden=true;
  return;
 }
 const shared=add(bar,'div','','operational-share');shared.hidden=true;
 const label=add(shared,'label','Защищённая ссылка'),input=add(label,'input');input.type='text';input.readOnly=true;
 input.value='https://wokkeruser.ru/control/operational#id='+String(report.id);
 button(controls,'Поделиться ссылкой',async()=>{
  if(!current())return;
  shared.hidden=false;
  try{if(navigator.clipboard&&navigator.clipboard.writeText){await navigator.clipboard.writeText(input.value);if(current())notice.textContent='Ссылка скопирована. Получателю потребуется собственный доступ.';return}}catch{}
  if(current()){input.focus();input.select();notice.textContent='Скопируйте выделенную ссылку. Получателю потребуется собственный доступ.'}
 });
}
function render(target,r,opts){
 const root=add(target,'article','','control-report'),header=add(root,'div','','report-header');add(header,'span','ВОККЕР / КОНТРОЛЬ','report-brand');add(header,'h2',r.definition.title);add(header,'p',r.restaurant_name+' · Отчёт №'+r.id);add(header,'p','Версия шаблона '+r.version+' · Завершено: '+date(r.completed_at));if(r.report_revision)add(header,'p','Редакция отчёта №'+r.report_revision,'report-muted');add(header,'p','Срок: '+date(r.due_at));
 const s=r.summary,metrics=add(root,'div','','report-metrics');
 for(const [name,value] of [['Итоговая оценка',score(r.score)],['Нарушения',s.failed],['Соответствует',s.passed],['Баллы',s.earned+' / '+s.possible]]){const box=add(metrics,'div','','report-metric');add(box,'span',name);add(box,'strong',String(value))}
 add(root,'p','Не применимо: '+s.excluded+' · Доказательства: '+s.evidence+' · Без ответа: '+s.unanswered,'report-muted');if(s.unknown)add(root,'p','Некоторые исторические ответы требуют проверки. Итоговая оценка сохранена без пересчёта.','report-warning');
 reportActions(root,r,opts);
 async function loadPhoto(item){if(item.loaded)return;if(!opts.current()||!root.isConnected)throw Error('Отчёт закрыт.');if(item.pending)return item.pending;item.pending=(async()=>{const response=await fetch('/api/control/checks/report/photo',{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+opts.token},body:JSON.stringify({id:r.id,photo_id:item.id}),cache:'no-store'});if(!response.ok)throw Error('Фото недоступно.');const blob=await response.blob();if(!['image/jpeg','image/png'].includes(blob.type))throw Error('Формат фотографии не поддерживается.');const src=await readBlob(blob);if(!opts.current()||!root.isConnected)throw Error('Отчёт закрыт.');const image=add(item.box,'img','','report-photo');image.alt='Фото пункта проверки';image.src=src;try{await image.decode()}catch(e){image.remove();throw Error('Не удалось открыть фото.')}item.loaded=true;item.button.hidden=true})();try{await item.pending}finally{item.pending=null}}

 for(const section of r.sections){const block=add(root,'section','','report-section'),top=add(block,'div','','report-section-top');add(top,'h3',section.title);add(top,'strong',score(section.score));add(block,'p',section.earned+' / '+section.possible+' баллов · Нарушения: '+section.failed,'report-muted');
 for(const q of section.items){const row=add(block,'div','','report-question'),line=add(row,'div','','report-question-head');add(line,'strong',q.text);add(line,'span',statusLabels[q.status]||'—','report-state '+q.status);if(q.critical)add(row,'span','Критический пункт','report-critical');add(row,'p','Ответ: '+val(q));if(['number','temperature'].includes(q.type))add(row,'p','Допустимый диапазон: '+q.lower+' … '+q.upper,'report-muted');if(q.comment)add(row,'p','Комментарий: '+q.comment,'report-comment');for(const pid of q.photo_ids||(q.photo_id?[q.photo_id]:[])){const box=add(row,'div','','report-photo-box'),item={id:pid,box,loaded:false,pending:null};item.button=button(box,'Показать фото',async()=>{try{await loadPhoto(item)}catch(e){opts.onError(e)}})}}}
}
window.ControlReport={render,pdfFile,downloadFile,fileShareSupported};
})();