(()=>{'use strict';
const statusLabels={passed:'Соответствует',failed:'Нарушение',excluded:'Не применимо',evidence:'Доказательство',unanswered:'Нет ответа',unknown:'Требует проверки'};
const add=(parent,tag,text='',cls='')=>{const el=document.createElement(tag);el.textContent=text;if(cls)el.className=cls;parent.append(el);return el};
const score=v=>v==null?'Без оценки':Number(v).toLocaleString('ru-RU',{maximumFractionDigits:2})+'%';
const date=v=>v?new Date(v).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК':'—';
const val=q=>q.value==null?'Нет ответа':q.type==='yes_no_na'?({yes:'Да',no:'Нет',na:'Не применимо'}[q.value]||'—'):q.type==='photo'?'Фото приложено':String(q.value)+(q.type==='temperature'?' °C':'');
function button(parent,text,fn){const b=add(parent,'button',text,'report-action');b.type='button';b.onclick=async()=>{if(b.disabled)return;b.disabled=true;try{await fn()}finally{b.disabled=false}};return b}
function readBlob(blob){return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('Не удалось прочитать фото.'));reader.readAsDataURL(blob)})}
// Download actual PDF bytes; native file sharing is explicitly file-only.
function reportId(raw){
 const id=String(raw);
 if(typeof raw==='number'&&!Number.isSafeInteger(raw)||!/^[1-9][0-9]{0,18}$/.test(id)||BigInt(id)>=(1n<<63n))throw Error('Некорректный номер отчёта.');
 return id;
}
function pdfFilename(response,id){
 const header=response.headers.get('Content-Disposition')||'';
 try{
  const encoded=/filename\*=UTF-8''([^;]+)/i.exec(header)?.[1];
  if(encoded){
   const name=decodeURIComponent(encoded);
   if(name.length<=240&&!/[\\/\x00-\x1f\x7f]/.test(name)&&/\.pdf$/i.test(name))return name;
  }
 }catch{}
 return 'WOKKER-Отчёт-'+id+'.pdf';
}
function downloadNative(raw,token,kind,current){
 const id=reportId(raw);
 if(!current())return;
 if(!token||!['mobile','desktop'].includes(kind))throw Error('Сессия завершена. Войдите повторно.');
 // Top-level native HTTP attachment. No Blob URL, iframe, URL credentials, or auto-share.
 const form=document.createElement('form');form.method='POST';form.action='/api/control/checks/operational/download';form.hidden=true;form.autocomplete='off';
 for(const [name,value] of Object.entries({id,kind,session_hint:token.slice(-16)})){
  const field=document.createElement('input');field.type='hidden';field.name=name;field.value=value;form.append(field);
 }
 document.body.append(form);
 try{form.submit()}finally{setTimeout(()=>form.remove(),1000)}
}
function downloadPortal(raw,context,current){
 const id=reportId(raw);
 if(!current())return;
 if(typeof context!=='string'||!/^[a-f0-9]{32}$/.test(context))
  throw Error('Сессия завершена. Войди через портал снова.');
 const form=document.createElement('form');
 form.method='POST';form.action='/api/control/checks/operational/download';form.hidden=true;
 for(const [name,value] of Object.entries({id,kind:'control-mobile',session_hint:context})){
  const field=document.createElement('input');field.type='hidden';field.name=name;field.value=value;form.append(field);
 }
 document.body.append(form);try{form.submit()}finally{setTimeout(()=>form.remove(),1000)}
}
async function pdfFile(raw,token,current,headers){
 const id=reportId(raw);
 const response=await fetch('/api/control/checks/operational/pdf',{method:'POST',headers:{'Content-Type':'application/json',...(headers||{Authorization:'Bearer '+token})},body:'{"id":'+id+'}',cache:'no-store'});
 if(!current())return null;
 if(!response.ok)throw Error(response.status===413?'Отчёт превышает допустимый объём фотографий.':response.status===401||response.status===403?'Доступ запрещён. Войдите повторно.':response.status===404?'Отчёт недоступен.':'Не удалось сформировать PDF.');
 const blob=await response.blob();
 if(!current())return null;
 if(blob.type!=='application/pdf')throw Error('Сервер не вернул PDF.');
 const signature=await blob.slice(0,5).text();
 if(!current())return null;
 if(signature!=='%PDF-')throw Error('Сервер вернул повреждённый PDF.');
 return new File([blob],pdfFilename(response,id),{type:'application/pdf'});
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
 button(controls,'Скачать PDF',async()=>{
  if(!current())return;
  try{
   if(opts.mobile){
    if(opts.portalContext)downloadPortal(report.id,opts.portalContext,current);
    else downloadNative(report.id,opts.token,opts.kind||'mobile',current);
    notice.textContent='Запрошено скачивание PDF.';
   }else{
    notice.textContent='Формирование PDF…';
    const file=await pdfFile(report.id,opts.token,current,opts.headers);if(!file||!current())return;
    downloadFile(file);notice.textContent='PDF передан браузеру для скачивания.';
   }
  }catch(e){if(current()){notice.textContent=e.message;opts.onError(e)}}
 });
 if(opts.mobile){
  // Fetch only for sharing, not as a second download. A fresh tap is needed for iOS.
  if(typeof navigator.share==='function'&&typeof navigator.canShare==='function'){
   let prepared=null;
   const share=button(controls,'Поделиться PDF',async()=>{
    if(!current())return;
    if(!prepared){
     notice.textContent='Подготовка PDF…';
     try{
      const file=await pdfFile(report.id,opts.token,current,opts.headers);if(!file||!current())return;
      if(!fileShareSupported(file)){notice.textContent='Отправка файлов не поддерживается. Скачайте PDF и отправьте его из «Файлов».';return}
      prepared=file;share.textContent='Отправить PDF';notice.textContent='PDF готов. Нажмите «Отправить PDF».';
     }catch(e){if(current()){notice.textContent=e.message;opts.onError(e)}}
     return;
    }
    const file=prepared;
    try{await navigator.share({files:[file]});if(current()){prepared=null;share.textContent='Поделиться PDF';notice.textContent=''}}
    catch(e){if(current()&&e.name!=='AbortError')notice.textContent='Не удалось поделиться файлом. Скачайте PDF и отправьте его из «Файлов».'}
   });
  }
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
 const root=add(target,'article','','control-report'),header=add(root,'div','','report-header');if(opts.portalContext)root.classList.add('control-review-report');if(!opts.portalContext)add(header,'span','ВОККЕР / КОНТРОЛЬ','report-brand');add(header,'h2',r.definition.title);add(header,'p',r.restaurant_name+' · Отчёт №'+r.id);
 if(opts.portalContext){
  add(header,'p','Завершено '+date(r.completed_at),'report-muted');
  const details=add(header,'details','','control-report-meta');add(details,'summary','Детали отчёта');
  add(details,'p','Версия шаблона '+r.version,'report-muted');
  if(r.report_revision)add(details,'p','Редакция отчёта №'+r.report_revision,'report-muted');
  add(details,'p','Срок: '+date(r.due_at),'report-muted');
 }else{
  add(header,'p','Версия шаблона '+r.version+' · Завершено: '+date(r.completed_at));if(r.report_revision)add(header,'p','Редакция отчёта №'+r.report_revision,'report-muted');add(header,'p','Срок: '+date(r.due_at));
 }
 const s=r.summary,metrics=add(root,'div','','report-metrics');
 for(const [name,value] of [['Итоговая оценка',score(r.score)],['Нарушения',s.failed],['Соответствует',s.passed],['Баллы',s.earned+' / '+s.possible]]){const box=add(metrics,'div','','report-metric');add(box,'span',name);add(box,'strong',String(value))}
 if(opts.portalContext)reportActions(root,r,opts);
 const notes=opts.portalContext?header.querySelector('.control-report-meta'):root;
 add(notes,'p','Не применимо: '+s.excluded+' · Доказательства: '+s.evidence+' · Без ответа: '+s.unanswered,'report-muted');if(s.unknown)add(root,'p','Некоторые исторические ответы требуют проверки. Итоговая оценка сохранена без пересчёта.','report-warning');
 if(!opts.portalContext)reportActions(root,r,opts);
 async function loadPhoto(item){if(item.loaded)return;if(!opts.current()||!root.isConnected)throw Error('Отчёт закрыт.');if(item.pending)return item.pending;item.pending=(async()=>{const response=await fetch('/api/control/checks/report/photo',{method:'POST',headers:{'Content-Type':'application/json',...(opts.headers||{Authorization:'Bearer '+opts.token})},body:JSON.stringify({id:r.id,photo_id:item.id}),cache:'no-store'});if(!response.ok)throw Error('Фото недоступно.');const blob=await response.blob();if(!['image/jpeg','image/png'].includes(blob.type))throw Error('Формат фотографии не поддерживается.');const src=await readBlob(blob);if(!opts.current()||!root.isConnected)throw Error('Отчёт закрыт.');const image=add(item.box,'img','','report-photo');image.alt='Фото пункта проверки';image.src=src;try{await image.decode()}catch(e){image.remove();throw Error('Не удалось открыть фото.')}item.loaded=true;item.button.hidden=true})();try{await item.pending}finally{item.pending=null}}

 for(const section of r.sections){const block=add(root,'section','','report-section'),top=add(block,'div','','report-section-top');add(top,'h3',section.title);add(top,'strong',score(section.score));add(block,'p',section.earned+' / '+section.possible+' баллов · Нарушения: '+section.failed,'report-muted');
 for(const q of section.items){const row=add(block,'div','','report-question'),line=add(row,'div','','report-question-head');add(line,'strong',q.text);add(line,'span',statusLabels[q.status]||'—','report-state '+q.status);if(q.critical)add(row,'span','Критический пункт','report-critical');add(row,'p','Ответ: '+val(q));if(['number','temperature'].includes(q.type))add(row,'p','Допустимый диапазон: '+q.lower+' … '+q.upper,'report-muted');if(q.comment)add(row,'p','Комментарий: '+q.comment,'report-comment');for(const pid of q.photo_ids||(q.photo_id?[q.photo_id]:[])){const box=add(row,'div','','report-photo-box'),item={id:pid,box,loaded:false,pending:null};item.button=button(box,'Показать фото',async()=>{try{await loadPhoto(item)}catch(e){opts.onError(e)}})}}}
}
window.ControlReport={render,pdfFile,downloadFile,downloadNative,downloadPortal,fileShareSupported};
})();