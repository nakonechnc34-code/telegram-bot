"use strict";
const $=id=>document.getElementById(id);
let token=sessionStorage.getItem("wokker_orders_session")||"", model, mode, selection, pending=false, loadSeq=0;
const panel=$("panel");
const tabs={manager:["Новый заказ","Выбери ресторан и поставщика. После передачи заказ нельзя изменить."],
  territory:["Сводная территории","Проверь, кто уже сдал заказ, и собери один файл по поставщику."],
  supplier:["Заказы поставщика","Здесь только утверждённые заявки по твоему ключу."],
  setup:["Поставщики и бланки","Добавь справочник товаров и выдай поставщику отдельный доступ."]};
function el(tag, words, className){const n=document.createElement(tag);if(words!==undefined)n.textContent=words;if(className)n.className=className;return n}
function err(e){$("error").textContent=e.message||String(e)}
function msg(s){$("notice").textContent=s}
function option(v,t){const n=el("option",t);n.value=v;return n}
function button(s,fn,style="outline"){const b=el("button",s,style);b.type="button";b.onclick=fn;return b}
function field(name,node){const n=el("label",name);n.append(node);return n}
async function request(path,data,{auth=true,file=false}={}){
  const headers={"Content-Type":"application/json"};if(auth)headers.Authorization="Bearer "+token;
  const r=await fetch(path,{method:"POST",headers,body:JSON.stringify(data),cache:"no-store"});
  if(r.ok&&file)return r.blob();
  let body;try{body=await r.json()}catch{throw Error("Сервер недоступен ("+r.status+").")}
  if(!r.ok){const friendly={invalid_credentials:"Неверный логин или пароль.",invalid_login_format:"Проверь корпоративный логин.",
    too_many_attempts:"Слишком много попыток. Попробуй через минуту.",fired:"Учётная запись отключена."};
    const e=Error(friendly[body.error]||body.error||"Ошибка сервера.");e.status=r.status;throw e}
  return body;
}
async function api(action,data={},file=false){
  const r=await request("/api/orders/"+action,data,{file});return file?r:r.data;
}
function reset(){
  loadSeq++; token=""; model=null; mode=null; selection=null;
  sessionStorage.removeItem("wokker_orders_session");$("workspace").hidden=true;$("logout").hidden=true;$("login").hidden=false;
  $("role").textContent="";panel.replaceChildren();$("modes").replaceChildren();
}
function loginTab(v){
  $("staff-login").hidden=v;$("vendor-login").hidden=!v;$("login-error").textContent="";
  for(const [id,on] of [["staff-tab",!v],["vendor-tab",v]]){$(id).classList.toggle("selected",on);$(id).setAttribute("aria-pressed",on)}
}
$("staff-tab").onclick=()=>loginTab(false);$("vendor-tab").onclick=()=>loginTab(true);
$("logout").onclick=async()=>{if(pending)return;try{if(!token.startsWith("order_"))await request("/api/auth/logout",{})}catch{}reset()};
async function login(form,v){
  if(pending)return;pending=true;$("login-error").textContent="";const b=form.querySelector("button");b.disabled=true;
  try{
    const data=Object.fromEntries(new FormData(form));token=v?data.key.trim():(await request("/api/auth/login",data,{auth:false})).token;
    if(!token)throw Error("Не удалось войти.");
    await enter();form.reset();
  }catch(e){if(token&&!token.startsWith("order_")){try{await request("/api/auth/logout",{})}catch{}}reset();$("login-error").textContent=e.message}
  finally{pending=false;b.disabled=false}
}
$("staff-login").onsubmit=e=>{e.preventDefault();login(e.currentTarget,false)};
$("vendor-login").onsubmit=e=>{e.preventDefault();login(e.currentTarget,true)};
async function enter(){
  model=await api("setup");
  sessionStorage.setItem("wokker_orders_session",token);$("date").value=model.today;
  $("login").hidden=true;$("workspace").hidden=false;$("logout").hidden=false;
  $("restaurant").replaceChildren(...model.restaurants.map(x=>option(x.key,x.name)));
  suppliers();
  const available=[...(model.restaurants.length?["manager"]:[]),...(model.territory.length?["territory"]:[]),
    ...(model.supplier_access.length?["supplier"]:[]),...(model.configure?["setup"]:[])];
  const btns=available.map(m=>button(tabs[m][0],()=>switchMode(m),"tab"));
  btns.forEach((b,i)=>b.dataset.mode=available[i]);$("modes").replaceChildren(...btns);
  $("modes").hidden=available.length<2;
  await switchMode(available[0]);
}
function suppliers(){
  const old=$("supplier").value;
  $("supplier").replaceChildren(...model.suppliers.map(x=>option(x.id,x.name)));
  if([...$("supplier").options].some(o=>o.value===old))$("supplier").value=old;
}
async function switchMode(next){
  if(pending&&mode)return;
  mode=next;
  $("role").textContent={manager:"Управляющий",territory:"Территория",supplier:"Поставщик",setup:"Настройки"}[next];
  $("heading").textContent=tabs[next][0];$("lead").textContent=tabs[next][1];
  $("filters").hidden=next==="setup";$("restaurant-field").hidden=next!=="manager";
  for(const b of $("modes").children){const on=b.dataset.mode===next;b.classList.toggle("selected",on);b.setAttribute("aria-pressed",on)}
  await load();
}
function statusCard(s){const c=el("div",undefined,"card");c.append(el("p",s,"muted"));return c}
function empty(s){panel.append(statusCard(s))}
function current(){
  const d={supplier:Number($("supplier").value),date:$("date").value};
  if(mode==="manager")d.restaurant=$("restaurant").value;
  return d;
}
$("filters").onsubmit=e=>{e.preventDefault();if(!pending)load()};
for(const id of ["supplier","date","restaurant"])$(id).onchange=()=>{
  if(pending){for(const [id,key] of [["supplier","supplier"],["date","date"],["restaurant","restaurant"]])if(selection?.[key])$(id).value=selection[key];return;}
  if($("filters").reportValidity())load();else{loadSeq++;panel.replaceChildren()}
};
async function load(clear=true){
  const seq=++loadSeq;selection=current();const selected=selection;const view=mode;
  $("error").textContent="";if(clear)msg("");panel.replaceChildren();
  if(view==="setup"){setupPanel();return}
  if(!selected.supplier){empty("Пока нет поставщиков с бланками.");return}
  if(!selected.date)return;
  panel.append(statusCard("Загружаем…"));
  try{
    const data=await api({manager:"form",territory:"summary",supplier:"supplier"}[view],selected);
    if(seq!==loadSeq)return;panel.replaceChildren();
    if(view==="manager")managerPanel(data,selected);
    else if(view==="territory")territoryPanel(data,selected);
    else supplierPanel(data,selected);
  }catch(e){if(seq!==loadSeq)return;panel.replaceChildren();err(e)}
}
function items(catalog,values,locked){
  const holder=el("div"), inputs=new Map();
  for(const item of catalog){
    const row=el("label",undefined,"li qty"), desc=el("span",item.name);
    desc.append(el("small",item.unit+" · "+item.sku));
    const input=el("input");input.inputMode="decimal";input.maxLength=10;input.pattern="[0-9]{1,6}([.,][0-9]{1,3})?";input.placeholder="0";
    input.value=Object.hasOwn(values,item.sku)?values[item.sku]:"";input.readOnly=locked;input.setAttribute("aria-label",item.name+", "+item.unit);
    row.append(desc,input);holder.append(row);inputs.set(item.sku,input);
  }
  return {holder, values:()=>Object.fromEntries([...inputs].filter(([,n])=>n.value.trim()).map(([sku,n])=>[sku,n.value.trim()])),
          valid:()=>[...inputs.values()].every(n=>n.reportValidity())};
}
async function mutate(b,fn,s,refresh=true){
  if(pending)return;pending=true;b.disabled=true;$("error").textContent="";
  try{await fn();if(refresh)await load(false);msg(s)}
  catch(e){err(e)}
  finally{b.disabled=false;pending=false}
}
function managerPanel(model,selected){
  const c=el("div",undefined,"card");c.append(el("h2","Позиции заказа"));
  if(model.locked)c.append(el("p",model.submitted?"Передано · изменения недоступны":model.past?"Приём за прошлую дату закрыт":"Территория уже утвердила сводную","badge lock"));
  const grid=items(model.catalog,model.quantities,model.locked);c.append(grid.holder);
  if(!model.locked){
    const actions=el("div",undefined,"actions");
    const submit=button("Передать заказ",()=>{if(!grid.valid())return;const q=grid.values();
      if(!Object.values(q).some(v=>Number(v.replace(",","."))>0)){err(Error("Введи количество или выбери «Заказ не нужен»."));return}
      if(confirm("Передать заказ в территорию? После передачи изменить его нельзя."))mutate(submit,()=>api("submit",{...selected,quantities:q}),"Заказ передан.");
    },"primary");
    const skip=button("Заказ не нужен",()=>{if(confirm("Передать, что ресторану ничего не нужно на эту дату?"))
      mutate(skip,()=>api("submit",{...selected,quantities:{}}),"Отметка передана.");});
    actions.append(submit,skip);c.append(actions);
  }
  panel.append(c);
}
function totalCard(catalog, values, heading){
  const c=el("div",undefined,"card");c.append(el("h2",heading));
  const nonempty=catalog.filter(i=>Object.hasOwn(values,i.sku));
  for(const i of nonempty){const r=el("div",undefined,"li");r.append(el("span",i.name),el("strong",values[i.sku].replace(".",",")+" "+i.unit));c.append(r)}
  if(!nonempty.length)c.append(el("p","Нет заказанных позиций.","muted"));
  return c;
}
async function exportFile(action,data){
  const blob=await api(action,data,true);const url=URL.createObjectURL(blob), a=el("a");
  a.href=url;a.download="WOKKER-заказ-"+data.date+".xlsx";document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
}
function territoryPanel(s,selected){
  const grid=el("div",undefined,"grid"), left=el("div"), right=el("div"), calls=el("div",undefined,"card");
  calls.append(el("h2","Ответы ресторанов"),el("p","Ответили: "+s.orders.length+" · ждём: "+s.missing.length,"muted"));
  for(const missing of s.missing){const r=el("div",undefined,"li");r.append(el("span",missing.name),el("span","Не сдал","badge lock"));calls.append(r)}
  for(const o of s.orders){
    const d=el("details"), sum=el("summary",o.name);
    sum.append(el("span",Object.keys(o.quantities).length?"Передан":Object.keys(o.original).length?"Обнулён при проверке":"Заказ не нужен","sub"));
    d.append(sum);
    if(o.note)d.append(el("p","Последняя правка: "+o.note,"muted"));
    const form=items(s.catalog,o.quantities,s.finalized);
    d.append(form.holder);
    if(!s.finalized){
      const note=el("input");note.maxLength=300;
      const save=button("Сохранить правку",()=>{if(!form.valid()||!note.value.trim()){err(Error("Проверь количества и укажи причину правки."));return}
        mutate(save,()=>api("adjust",{...selected,restaurant:o.key,revision:s.revision,quantities:form.values(),note:note.value}),"Правка сохранена.");});
      d.append(field("Причина правки",note),el("div",undefined,"actions"));d.lastChild.append(save);
    }
    const original=el("details"); original.append(el("summary","Исходный заказ"),totalCard(s.catalog,o.original,"При отправке"));d.append(original);
    const wrap=el("div",undefined,"li");wrap.append(d);calls.append(wrap);
  }
  left.append(calls);right.append(totalCard(s.catalog,s.totals,"Итого по территории"));
  const process=el("div",undefined,"card");process.append(el("h2",s.finalized?"Сводная утверждена":"Подготовить файл"));
  if(s.finalized){
    process.append(el("p","Скачай Excel и отправь его своим письмом. Система письма не отправляет.","muted"));
    const b=button("Скачать Excel",()=>mutate(b,()=>exportFile("export",selected),"Excel подготовлен.",false),"primary");process.append(b);
    if(s.shared)process.append(el("p","Доступна поставщику","badge"));
    else{
      const share=button("Открыть поставщику",()=>{if(confirm("Открыть поставщику готовую сводную? Письмо не отправится."))
        mutate(share,()=>api("share",selected),"Сводная доступна поставщику.");});
      const actions=el("div",undefined,"actions");actions.append(share);process.append(actions);
    }
  }else if(s.orders.length){
    const allow=el("input");allow.type="checkbox";
    if(s.missing.length){const l=el("label",undefined,"check");l.append(allow,el("span","Утвердить без ответов от всех ресторанов"));process.append(l)}
    const approve=button("Утвердить сводную",()=>{
      if(s.missing.length&&!allow.checked){err(Error("Есть рестораны без ответа. Подтверди неполную сводную."));return}
      if(confirm("Утвердить сводную? После утверждения правки закрываются. Поставщик её пока не увидит."))
        mutate(approve,()=>api("finalize",{...selected,revision:s.revision,allow_incomplete:allow.checked}),"Сводная утверждена.");
    },"primary");
    const a=el("div",undefined,"actions");a.append(approve);process.append(a);
  }else process.append(el("p","Файл появится после первого ответа ресторана.","muted"));
  right.append(process);grid.append(left,right);panel.append(grid);
}
function supplierPanel(rows,selected){
  if(!rows.length){empty("На эту дату утверждённых заказов пока нет.");return}
  for(const row of rows){
    const c=totalCard(row.catalog,row.totals,"Утверждённый заказ №"+row.id);
    c.append(el("p","Ресторанов в заявке: "+row.orders.length,"muted"));
    const b=button("Скачать Excel",()=>mutate(b,()=>exportFile("supplier_export",{...selected,batch:row.id}),"Excel подготовлен.",false),"primary");
    c.append(b);panel.append(c);
  }
}
function setupPanel(){
  const card=el("div",undefined,"card setup");card.append(el("h2","Новый поставщик"));
  const name=el("input");name.maxLength=120;
  const catalog=el("textarea");catalog.rows=5;catalog.placeholder="RICE | Рис жасмин | кг";
  card.append(field("Название",name),field("Бланк: артикул | товар | ед. измерения",catalog));
  const add=button("Создать поставщика",()=>mutate(add,async()=>{
    const items=catalog.value.split("\n").filter(x=>x.trim()).map(x=>{const [sku,name,unit,...extra]=x.split("|").map(x=>x.trim());
      if(!sku||!name||!unit||extra.length)throw Error("Заполни каждую строку в формате «артикул | товар | ед.»");return {sku,name,unit}});
    await api("configure",{action:"create",name:name.value,items});
    model=await api("setup");suppliers();
  },"Поставщик и бланк созданы."),"primary");card.append(add);panel.append(card);
  if(!model.suppliers.length)return;
  const access=el("div",undefined,"card setup"), select=el("select"), label=el("input"), list=el("div"), code=el("p",undefined,"download-key");
  select.append(...model.suppliers.map(x=>option(x.id,x.name)));label.maxLength=120;
  access.append(el("h2","Доступ поставщика"),field("Поставщик",select),field("Для кого выдаётся ключ",label));
  async function accounts(){
    const sid=Number(select.value), rows=await api("configure",{action:"accounts",supplier:sid});if(sid!==Number(select.value))return;
    list.replaceChildren();
    for(const a of rows){const r=el("div",undefined,"li");r.append(el("span",a.label));
      if(a.revoked) r.append(el("span","Отозван","badge lock"));
      else{const b=button("Отозвать",()=>{if(confirm("Отозвать ключ?"))mutate(b,async()=>{
        await api("configure",{action:"revoke",supplier:sid,id:a.id});code.textContent="";await accounts();
      },"Ключ отозван.",false)});r.append(b)}
      list.append(r);
    }
  }
  select.onchange=()=>{code.textContent="";accounts().catch(err)};
  const issue=button("Выдать ключ",()=>mutate(issue,async()=>{
    const result=await api("configure",{action:"grant",supplier:Number(select.value),label:label.value});
    code.textContent=result.token;label.value="";await accounts();
  },"Ключ показывается один раз. Передай его поставщику лично.",false),"primary");
  access.append(issue,code,list);panel.append(access);accounts().catch(err);
}
if(token)enter().catch(e=>{reset();$("login-error").textContent=e.message});
