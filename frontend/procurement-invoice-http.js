"use strict";
const panel=document.getElementById("panel"),endpoint="/api/portal/order-invoices/";
let scope="";
let restaurants=[],restaurant=null,model=null,tab="waiting",notice="",busy=false;
const states={queued:"В очереди OCR",leased:"Передано на распознавание",read_for_review:"Требует сверки",manual_review:"Ручная проверка",failed:"Ошибка распознавания",expired:"Истёк срок",scope_changed:"Доступ изменился",order_changed:"Заказ изменился"};
function el(tag,txt="",cls=""){const e=document.createElement(tag);e.className=cls;e.textContent=txt;return e}
function button(txt,fn,cls=""){const e=el("button",txt,cls);e.type="button";e.addEventListener("click",fn);return e}
function labeled(label,field){const l=el("label",label);l.append(field);return l}
function select(rows,selected,change){const e=el("select");for(const [v,label] of rows){const o=el("option",label);o.value=String(v);o.selected=String(v)===String(selected);e.append(o)}if(change)e.addEventListener("change",()=>change(e.value));return e}
function title(title,back){panel.replaceChildren();if(back)panel.append(button("← Назад",()=>{if(!busy)back()},"back"));else{const a=el("a","← Заказы","back");a.href="/portal-pilot/orders";panel.append(a)}panel.append(el("h1",title),el("p","Учебная очередь · только тестовые PNG","demo"))}
async function rpc(action,data){
 const headers={"Content-Type":"application/json"};
 if(scope)headers["X-Invoice-Scope"]=scope;
 const res=await fetch(endpoint+action,{method:"POST",signal:AbortSignal.timeout(15000),credentials:"same-origin",cache:"no-store",headers,body:JSON.stringify(data)});
 const payload=await res.json();
 if(!res.ok||!payload.data){
  const error=Error(payload.error||"Очередь недоступна.");
  error.status=res.status;throw error;
 }
 if(action==="setup"){
  scope=res.headers.get("X-Invoice-Scope");
  if(!/^[a-f0-9]{64}$/.test(scope))throw Error("Не удалось проверить доступ.");
 }
 return payload.data;
}
function error(msg){panel.append(el("p",msg,"note red error"))}
async function load(){if(busy)return;busy=true;try{model=await rpc("list",{restaurant});notice="";screen()}catch(e){title("Накладные");error(e.message)}finally{busy=false}}
function screen(){
 title("Накладные");if(!model)return;
 panel.append(labeled("Ресторан",select(restaurants.map(x=>[x.key,x.name]),restaurant,v=>{if(!busy){restaurant=v;load()}})),el("p","Фото относятся к заказу или требуют ручной связи.","muted"));
 const refresh=button("Обновить статусы",load,"refresh");
 panel.append(refresh);
 pendingCards();
 // A photo or a manual review is not an authoritative receiving/closure event.
 const waiting=model.orders.map(order=>{
  const docs=model.documents.filter(d=>d.batch===order.batch);
  return {order,partial:docs.some(d=>d.declared_partial===true),
   rescan:docs.some(d=>d.review?.source==="rescan"||["failed","expired"].includes(d.state))};
 }).filter(row=>!row.order.photos||row.partial||row.rescan),tabs=el("div","","tabs");tabs.setAttribute("role","tablist");
 for(const [key,caption] of [["waiting","Ожидают · "+waiting.length],["uploaded","Загружены · "+model.documents.length]]){const b=button(caption,()=>{if(!busy){tab=key;notice="";screen()}});b.setAttribute("role","tab");b.setAttribute("aria-selected",key===tab);tabs.append(b)}
 panel.append(tabs,button("+ Загрузить накладную",()=>openForm(null),"primary"));if(notice)panel.append(el("p",notice,"notice"));
 if(tab==="waiting"){
  for(const {order:o,partial,rescan} of waiting){const c=el("article","","card"),head=el("div","","head");
   head.append(el("b",o.supplier_name),el("span",!o.photos?"Ожидает фото":rescan?"Есть запрос пересъёмки":"Есть частичная поставка","pill"));
   c.append(head,el("p","Поставка "+o.date,"muted"),el("p","Заказ №"+o.batch+" · Позиций "+o.positions,"muted"));
   if(partial)c.append(el("p","Есть частичная поставка. Можно добавить ещё накладную.","note"));
   if(rescan)c.append(el("p","Есть фото, требующее замены. Проверьте прежнюю запись.","note red"));
   c.append(button("Добавить фото к заказу",()=>openForm(o)));panel.append(c)
  }
  if(!waiting.length)panel.append(el("p","Нет заказов без фото или с отмеченной частичной поставкой/пересъёмкой.","card"))
 }else{
  for(const d of model.documents){
   const c=el("article","","card"),head=el("div","","head");
   const rescan=d.review?.source==="rescan";
   const status=rescan?"Нужен новый снимок":d.review?.source==="human"?"Сверено вручную":states[d.state]||"Статус не подтверждён";
   head.append(el("b",d.batch?d.supplier_name:"Накладная без заказа"),el("span",status,"pill"));
   c.append(head,el("p",d.batch?"Заказ №"+d.batch:d.supplier_name+" · нужна ручная связь","muted"),el("p","Не проведено в учёте.","muted"));
   if(d.declared_partial===true)c.append(el("p","Частичная поставка","note"));
   const o=model.orders.find(o=>o.batch===d.batch);
   if(rescan){
    c.append(el("p","Фото не читается. Загрузите весь комплект заново. Прежняя запись останется в списке.","note red"));
    if(o||!d.batch)c.append(button("Загрузить новый комплект",()=>openForm(o||null)));
   }else{
    if(d.review)showReview(c,d.review);
    if(o)c.append(button("Добавить ещё учебное фото",()=>openForm(o)));
   }
   panel.append(c);
  }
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
 const file=el("input");
 file.type="file";file.accept="image/png";file.multiple=true;
 c.append(labeled("Прикрепить учебное фото",file),
    el("p","Один PNG или три страницы в печатном порядке. Рабочие документы не принимаются.","muted"));
 panel.append(c);
 const msg=el("p","","error"),orderList=el("ol","","pages");
 let chosen=[],selection=0;
 function arrange(){
  orderList.replaceChildren();
  chosen.forEach((v,i)=>{
   const li=el("li");li.append(el("span","Лист "+(i+1)+" · "+v.name));
   for(const [text,delta] of [["↑",-1],["↓",1]]){
    const ctl=button(text,()=>{
     if(busy)return;
     [chosen[i],chosen[i+delta]]=[chosen[i+delta],chosen[i]];arrange();
    });
    ctl.disabled=!chosen[i+delta];ctl.setAttribute("aria-label","Лист "+(i+1)+(delta<0?" выше":" ниже"));li.append(ctl);
   }
   orderList.append(li);
  });
  const key=chosen.map(v=>v.sha).join(",");
  submit.disabled=!allowed.has(key);
  msg.textContent=submit.disabled?"Проверьте порядок, состав и повторы учебных листов.":"";
 }
 async function stage(){
  if(busy||submit.disabled)return;
  submit.disabled=true;
  const body={restaurant,supplier:Number(supplier.value),request_id:crypto.randomUUID()};
  if(order)Object.assign(body,{batch:order.batch,revision:order.revision,partial:partial.checked});
  const pages=chosen.map(x=>x.data),op=allowed.get(chosen.map(x=>x.sha).join(","));
  if(op==="attach")body.photo=pages[0];else body.pages=pages;
  const entry={body,op};
  try{
   const key=prefix()+body.request_id;
   const raw=JSON.stringify(entry);
   localStorage.setItem(key,raw);
   if(localStorage.getItem(key)!==raw)throw Error();
  }catch{
   msg.textContent="Не удалось сохранить локальную копию. Запрос не отправлен.";submit.disabled=false;return;
  }
  file.disabled=supplier.disabled=partial.disabled=true;
  await deliver(entry);
 }
 const submit=button("В очередь на сверку",stage,"primary");
 submit.disabled=true;
 file.addEventListener("change",async()=>{
  const ticket=++selection;
  chosen=[];submit.disabled=true;orderList.replaceChildren();msg.textContent="";
  try{
   const files=Array.from(file.files);
   if(![1,3].includes(files.length)||files.some(f=>!f.size||f.size>50000))throw Error();
   const values=await Promise.all(files.map(async f=>{
    const bytes=new Uint8Array(await f.arrayBuffer());
    const sha=await digest(bytes);
    if(!known.has(sha))throw Error();
    return {name:f.name,sha,data:btoa(String.fromCharCode(...bytes))};
   }));
   if(selection===ticket){chosen=values;arrange()}
  }catch{if(selection===ticket)msg.textContent="Выберите выданный учебный PNG или набор из трёх листов."}
 });
 panel.append(orderList,msg,submit,el("p","Если сеть пропадёт, вернитесь к списку и повторите сохранённую отправку. Проведение отключено.","note"));
}
const allowed=new Map([
 ["39d7602ab64725842022fdcaec1e9f23966c79d3dd4880f8a12d28786fa60e9e","bundle"],
 ["670aee3375201f67758b38bf7dfa03e3f7fac169ab0436b53d2a20df2235f3d3","attach"],
 ["540e603bd21bc9be2f64fac1178b13baf1b6e83bc545ad8e1a33716b97554a56","attach"],
 ["ba3feb27324ba2f900e54ae729651e303ca3772fd2c68a2492b2fe7291c5552d","attach"],
 ["93f06adf928cdc60e413b4b74ad56df3183e3e3bcc9a336c7b6db57c39401c55","bundle"],
 ["f635b86123145614639eac9bf70e2372f5ac141c4e240200cbaa10e467d65513,7f0648ed00a651c12a704f724710d897ea5461e94a4c1ee78c8796d3aeb06d79,f55c996d50fa64476cd7194204446daa32074065535475851f83cd9d501c9f83","bundle"]
]);
const known=new Set([...allowed.keys()].flatMap(x=>x.split(",")));
async function digest(bytes){
 return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),x=>x.toString(16).padStart(2,"0")).join("");
}
function prefix(){return "invoice.lab.091."+scope+"."+restaurant+"."}
function pendingCards(){
 try{
  for(const key of Object.keys(localStorage).filter(k=>k.startsWith(prefix()))){
   let entry;
   try{
    entry=JSON.parse(localStorage.getItem(key));
    if(key!==prefix()+entry.body.request_id||entry.body.restaurant!==restaurant||!["attach","bundle"].includes(entry.op))throw Error();
   }catch{
    error("Одна локальная запись повреждена. Она сохранена без отправки.");
    continue;
   }
   const b=entry.body;
   const card=el("article","","card pending");
   card.append(el("b","Нет подтверждения сервера"),
    el("p",b.batch?"Заказ №"+b.batch:"Без заказа","muted"),
    button("Повторить отправку",()=>deliver(entry),"primary"),
    button("Убрать локальную копию",()=>{
     if(!busy&&confirm("Убрать только эту локальную копию? Проверьте сначала список загруженных.")){
      localStorage.removeItem(key);screen();
     }
    }));
   panel.append(card);
  }
 }catch{error("Локальная очередь недоступна. Проверьте список загруженных.")}
}
async function deliver(entry){
 if(busy)return;
 busy=true;
 const {op,body}=entry;
 const key=prefix()+body.request_id;
 let accepted=false;
 try{
  const pages=op==="bundle"?body.pages:[body.photo];
  if(body.restaurant!==restaurant||![1,3].includes(pages.length)||pages.some(v=>typeof v!=="string"||v.length>66668))throw Error();
  const hashes=await Promise.all(pages.map(v=>digest(Uint8Array.from(atob(v),x=>x.charCodeAt(0)))));
  if(!["attach","bundle"].includes(op)||allowed.get(hashes.join(","))!==op)throw Error();
  const result=await rpc(op,body);
  if(!result||Object.keys(result).sort().join(",")!=="created,document_id,fixture,posted"||result.posted!==false||result.fixture!==true||typeof result.created!=="boolean"||typeof result.document_id!=="string"||!/^([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})$/.test(result.document_id))throw Error();
  accepted=true;localStorage.removeItem(key);
  model=await rpc("list",{restaurant});
  tab="uploaded";
  notice=result.created?"Учебный снимок помещён в очередь. Не проведено.":"Учебная накладная уже в очереди; повтор не создан.";
 }catch(err){
  const tip={400:"Проверьте учебные снимки.",401:"Требуется новая сессия.",403:"Проверьте доступ к точке.",409:"Обновите список и проверьте заказ."};
  notice=accepted?"Сервер подтвердил приём. Обновите список.":(tip[err.status]||"Нет подтверждения.")+" Сохранено на этом устройстве.";
 }finally{busy=false;screen()}
}
function showReview(card,r){
 if(r.source!=="human"||r.accounting!=="off"||!Array.isArray(r.items)){
  card.append(el("p","Не удалось проверить результат.","note red"));return;
 }
 const detail=el("details"),summary=el("summary","№ "+r.number+" · "+r.date+" · "+r.total+" ₽");
 detail.append(summary,el("p",r.supplier+" · "+r.pages+" л."),el("p",r.warehouse,"muted"));
 for(const row of r.items){
  detail.append(el("p",row.sku+" · "+row.name+" · "+row.pack),
    el("p",row.qty+" "+row.unit+" × "+row.price+" ₽ = "+row.amount+" ₽","muted"));
 }
 const comparison={items_equal:"Позиции и количество совпали с заказом",different:"Расхождение с заказом",unlinked:"Нужна привязка к заказу"};
 const labels={sku:"артикул",supplier:"поставщик",date:"дата",number:"номер",warehouse:"склад",total:"итог",name:"товар",
  pack:"фасовка",unit:"единица",qty:"количество",price:"цена",amount:"сумма строки",items:"состав",pages:"листы"};
 const list=keys=>keys.map(k=>labels[k]||"неизвестное поле").join(", ");
 card.append(el("p",comparison[r.comparison]||"Сверьте заказ вручную","note"));
 if(r.order_issues?.length)card.append(el("p","Проверьте данные поставки · "+list(r.order_issues),"note red"));
 card.append(el("p","Сравнение с учебными копиями","muted"));
 for(const source of ["DocsInBox","iiko"]){
  const check=r.checks?.[source];
  const ok=check?.state==="equal"&&check.fields?.length===0;
  const text=ok?"совпало":check?.state==="different"&&check.fields?.length?"расхождение · "+list(check.fields):"нет данных";
  card.append(el("p",source+" · "+text,ok?"check":"check warning"));
 }
 card.append(detail);
}
(async()=>{try{const result=await rpc("setup",{});if(result.fixture!==true||!result.restaurants.length)throw Error("Раздел недоступен.");restaurants=result.restaurants;restaurant=restaurants[0].key;await load()}catch(e){title("Накладные");error(e.message)}})();
