"use strict";
const panel=document.getElementById("panel"),endpoint="/api/portal/order-invoices/";
let restaurants=[],restaurant=null,model=null,tab="waiting",notice="",busy=false;
const states={queued:"В очереди OCR",leased:"Передано на распознавание",read_for_review:"Требует сверки",manual_review:"Ручная проверка",failed:"Ошибка распознавания",expired:"Истёк срок",scope_changed:"Доступ изменился",order_changed:"Заказ изменился"};
function el(tag,txt="",cls=""){const e=document.createElement(tag);e.className=cls;e.textContent=txt;return e}
function button(txt,fn,cls=""){const e=el("button",txt,cls);e.type="button";e.addEventListener("click",fn);return e}
function labeled(label,field){const l=el("label",label);l.append(field);return l}
function select(rows,selected,change){const e=el("select");for(const [v,label] of rows){const o=el("option",label);o.value=String(v);o.selected=String(v)===String(selected);e.append(o)}if(change)e.addEventListener("change",()=>change(e.value));return e}
function title(title,back){panel.replaceChildren();if(back)panel.append(button("← Назад",()=>{if(!busy)back()},"back"));else{const a=el("a","← Заказы","back");a.href="/portal-pilot/orders";panel.append(a)}panel.append(el("h1",title),el("p","Учебная очередь · только тестовые PNG","demo"))}
async function rpc(action,data){const res=await fetch(endpoint+action,{method:"POST",credentials:"same-origin",cache:"no-store",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});const payload=await res.json();if(!res.ok||!payload.data)throw Error(payload.error||"Очередь недоступна.");return payload.data}
function error(msg){panel.append(el("p",msg,"note red error"))}
async function load(){if(busy)return;busy=true;try{model=await rpc("list",{restaurant});notice="";screen()}catch(e){title("Накладные");error(e.message)}finally{busy=false}}
function screen(){
 title("Накладные");if(!model)return;
 panel.append(labeled("Ресторан",select(restaurants.map(x=>[x.key,x.name]),restaurant,v=>{if(!busy){restaurant=v;load()}})),el("p","Фото относятся к заказу или требуют ручной связи.","muted"));
 const waiting=model.orders.filter(x=>!x.photos),tabs=el("div","","tabs");tabs.setAttribute("role","tablist");
 for(const [key,caption] of [["waiting","Ожидают · "+waiting.length],["uploaded","Загружены · "+model.documents.length]]){const b=button(caption,()=>{if(!busy){tab=key;notice="";screen()}});b.setAttribute("role","tab");b.setAttribute("aria-selected",key===tab);tabs.append(b)}
 panel.append(tabs,button("+ Загрузить накладную",()=>openForm(null),"primary"));if(notice)panel.append(el("p",notice,"notice"));
 if(tab==="waiting"){
  for(const o of waiting){const c=el("article","","card"),head=el("div","","head");head.append(el("b",o.supplier_name),el("span","Ожидает фото","pill"));c.append(head,el("p","Поставка "+o.date,"muted"),el("p","Заказ №"+o.batch+" · "+o.positions+" позиции","muted"),button("Добавить фото к заказу",()=>openForm(o)));panel.append(c)}
  if(!waiting.length)panel.append(el("p","Нет заказов, ожидающих первое учебное фото.","card"))
 }else{
  for(const d of model.documents){const c=el("article","","card"),head=el("div","","head");head.append(el("b",d.batch?d.supplier_name:"Накладная без заказа"),el("span",states[d.state]||"Статус не подтверждён","pill"));c.append(head,el("p",d.batch?"Заказ №"+d.batch:d.supplier_name+" · нужна ручная связь","muted"),el("p","Не проведено в учёте.","muted"));const o=model.orders.find(o=>o.batch===d.batch);if(o)c.append(button("Добавить ещё учебное фото",()=>openForm(o)));panel.append(c)}
  if(!model.documents.length)panel.append(el("p","Нет учебных накладных.","card"))
 }
 panel.append(el("p","Заказ не подтверждает приёмку. Автоматическое проведение выключено.","note"))
}
function openForm(order){
 if(busy)return;
 title("Загрузка накладной",screen);const c=el("div","","card");c.append(el("h2",order?"По заказу №"+order.batch:"Без существующего заказа"));
 const selected=select([[restaurant,restaurants.find(r=>r.key===restaurant).name]],restaurant);selected.disabled=true;c.append(labeled("Ресторан",selected));
 const opts=order?[[order.supplier,order.supplier_name]]:model.suppliers.map(x=>[x.id,x.name]);
 if(!opts.length){panel.append(c);error("Нет подтверждённого поставщика.");return}
 const supplier=select(opts,opts[0][0]);supplier.disabled=!!order;c.append(labeled("Поставщик",supplier),el("p",order?"Связь с замороженной версией заказа":"Документ попадёт на ручную сверку.","note"));
 const partial=el("input");partial.type="checkbox";if(order)c.append(labeled("Частичная поставка",partial));
 const file=el("input");file.type="file";file.accept="image/png";c.append(labeled("Прикрепить учебное фото",file),el("p","Разрешён только выданный тестовый PNG. Рабочие документы не принимаются.","muted"));panel.append(c);
 const current={id:crypto.randomUUID(),restaurant};const msg=el("p","","error");
 const submit=button("В очередь на сверку",async()=>{
  if(busy||!file.files.length||file.files[0].size!==1024)return;
  busy=true;submit.disabled=true;file.disabled=true;supplier.disabled=true;partial.disabled=true;msg.textContent="";
  try{const photo=btoa(String.fromCharCode(...new Uint8Array(await file.files[0].arrayBuffer())));const body={restaurant:current.restaurant,supplier:Number(supplier.value),request_id:current.id,photo};if(order)Object.assign(body,{batch:order.batch,revision:order.revision,partial:partial.checked});const result=await rpc("attach",body);if(result.posted!==false||result.fixture!==true)throw Error("Статус не подтверждён.");model=await rpc("list",{restaurant:current.restaurant});tab="uploaded";notice=result.created?"Учебный снимок помещён в очередь. Не проведено.":"Учебная накладная уже в очереди; повтор не создан.";screen()}catch(e){msg.textContent=e.message+" Повторите тот же запрос либо вернитесь к списку.";submit.disabled=false}finally{busy=false}
 },"primary");
 submit.disabled=true;file.addEventListener("change",()=>{submit.disabled=!file.files.length||file.files[0].size!==1024;msg.textContent=submit.disabled?"Выберите точный учебный PNG.":""});panel.append(msg,submit,el("p","После ответа сервера запись сохранена в очереди. Без ответа проверьте список или повторите; ничего не проведено.","note"))
}
(async()=>{try{const result=await rpc("setup",{});if(result.fixture!==true||!result.restaurants.length)throw Error("Раздел недоступен.");restaurants=result.restaurants;restaurant=restaurants[0].key;await load()}catch(e){title("Накладные");error(e.message)}})();
