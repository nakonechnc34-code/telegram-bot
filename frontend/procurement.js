"use strict";
const $=id=>document.getElementById(id);
const PORTAL_ORIGINAL=!!document.querySelector('meta[name="wokker-portal"][content="orders"]');
const PILOT=PORTAL_ORIGINAL||location.pathname==="/portal-pilot/orders";
const PORTAL_HOME=PORTAL_ORIGINAL?"/":"/portal-pilot";
let token=PILOT?"":sessionStorage.getItem("wokker_orders_session")||"", model, mode, selection, pending=false, loginPending=false, loadSeq=0;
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
  const headers={"Content-Type":"application/json"};if(auth&&!PILOT)headers.Authorization="Bearer "+token;
  const r=await fetch(path,{method:"POST",headers,body:JSON.stringify(data),cache:"no-store"});
  if(PILOT&&r.status===401){location.replace(PORTAL_HOME);throw Error("Сессия истекла.");}
  if(r.ok&&file)return r.blob();
  let body;try{body=await r.json()}catch{throw Error("Сервер недоступен ("+r.status+").")}
  if(!r.ok){const friendly={invalid_credentials:"Неверный логин или пароль.",invalid_login_format:"Проверь корпоративный логин.",
    too_many_attempts:"Слишком много попыток. Попробуй через минуту.",fired:"Учётная запись отключена."};
    const e=Error(friendly[body.error]||body.error||"Ошибка сервера.");e.status=r.status;throw e}
  return body;
}
async function api(action,data={},file=false){
  const r=await request((PILOT?"/api/portal/orders/":"/api/orders/")+action,data,{file});return file?r:r.data;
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
$("logout").onclick=async()=>{if(pending||loginPending)return;try{if(!token.startsWith("order_"))await request("/api/auth/logout",{})}catch{}reset()};
async function login(form,v){
  if(pending||loginPending)return;loginPending=true;$("login-error").textContent="";const b=form.querySelector("button");b.disabled=true;
  try{
    const data=Object.fromEntries(new FormData(form));token=v?data.key.trim():(await request("/api/auth/login",data,{auth:false})).token;
    if(!token)throw Error("Не удалось войти.");
    await enter();form.reset();
  }catch(e){if(token&&!token.startsWith("order_")){try{await request("/api/auth/logout",{})}catch{}}reset();$("login-error").textContent=e.message}
  finally{loginPending=false;b.disabled=false}
}
$("staff-login").onsubmit=e=>{e.preventDefault();login(e.currentTarget,false)};
$("vendor-login").onsubmit=e=>{e.preventDefault();login(e.currentTarget,true)};
async function enter(){
  model=await api("setup");
  if(!PILOT)sessionStorage.setItem("wokker_orders_session",token);$("date").value=model.today;
  $("login").hidden=true;$("workspace").hidden=false;$("logout").hidden=PILOT;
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
function items(catalog,values,locked,allowReduce=false){
  const holder=el("div"), inputs=new Map();
  for(const item of catalog){
    const row=el("div",undefined,"li qty"), desc=el("span",item.name);
    desc.append(el("small",[item.unit||"Единица не указана в бланке",
      Object.hasOwn(item,"article")?item.article:item.sku,item.price?item.price.replace(".",",")+" ₽":""].filter(Boolean).join(" · ")));
    if(item.blocked)desc.append(el("small","Временно заблокирован","blocked-label"));
    const input=el("input");input.inputMode="decimal";input.maxLength=10;input.pattern="[0-9]{1,6}([.,][0-9]{1,3})?";input.placeholder="0";
    const raw=Object.hasOwn(values,item.sku)?values[item.sku]:"";
    const [amount,suffix=""]=raw.split(" ");
    input.value=amount;input.readOnly=locked||(item.blocked&&(!allowReduce||!amount));input.setAttribute("aria-label",item.name+", "+item.unit);
    const controls=el("div",undefined,"qty-controls");controls.append(input);
    let select=null;
    if(item.suffixes?.length){
      select=el("select");
      select.setAttribute("aria-label","Единица заказа: "+item.name);
      const labels={к:"к · коробка",п:"п · пачка",б:"б · из бланка",шт:"шт",уп:"уп"};
      select.append(option("",item.unit||"Выбрать единицу"),...item.suffixes.map(v=>option(v,labels[v]||v)));
      select.value=suffix;select.disabled=locked||!!item.blocked;controls.append(select);
    }
    row.append(desc,controls);holder.append(row);inputs.set(item.sku,{input,select,item});
  }
  return {holder, values:()=>Object.fromEntries([...inputs].filter(([,n])=>n.input.value.trim()).map(([sku,n])=>
       [sku,n.input.value.trim()+(n.select?.value?" "+n.select.value:"")])),
          valid:()=>[...inputs.values()].every(({input,select,item})=>{
            input.setCustomValidity(!item.unit&&Number(input.value.replace(",","."))>0&&!select?.value?
              "Выбери единицу для этой позиции.":"");
            return input.reportValidity();
          })};
}
function searchableCatalog(grid){
  const search=el("input");search.type="search";search.placeholder="Название или артикул";
  const update=()=>{const q=search.value.trim().toLocaleLowerCase("ru");for(const row of grid.holder.children)
       row.hidden=!!q&&!row.firstChild.textContent.toLocaleLowerCase("ru").includes(q);};
  search.addEventListener("input", update);
  return search;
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
  const grid=items(model.catalog,model.quantities,model.locked);
  if(model.catalog.length>12)c.append(field("Найти товар",searchableCatalog(grid)));
  c.append(grid.holder);
  if(!model.locked){
    const actions=el("div",undefined,"actions");
    const submit=button("Передать заказ",()=>{if(!grid.valid())return;const q=grid.values();
      if(!Object.values(q).some(v=>Number(v.split(" ")[0].replace(",","."))>0)){err(Error("Введи количество или выбери «Заказ не нужен»."));return}
      if(confirm("Передать заказ в территорию? После передачи изменить его нельзя."))mutate(submit,()=>api("submit",{...selected,version:model.version,quantities:q}),"Заказ передан.");
    },"primary");
    const skip=button("Заказ не нужен",()=>{if(confirm("Передать, что ресторану ничего не нужно на эту дату?"))
      mutate(skip,()=>api("submit",{...selected,version:model.version,quantities:{}}),"Отметка передана.");});
    actions.append(submit,skip);c.append(actions);
  }
  panel.append(c);
}
function totalCard(catalog, values, heading){
  const c=el("div",undefined,"card");c.append(el("h2",heading));
  const nonempty=catalog.filter(i=>Object.hasOwn(values,i.sku));
  for(const i of nonempty){const r=el("div",undefined,"li");r.append(el("span",i.name),el("strong",values[i.sku].split(" + ").map(v=>v.replace(".",",")+(v.includes(" ")?"":(i.unit?" "+i.unit:""))).join(" + ")));c.append(r)}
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
    const form=items(s.catalog,o.quantities,s.finalized,true);
    if(s.catalog.length>12)d.append(field("Найти товар",searchableCatalog(form)));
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
    const allow=el("input"), unmatched=el("input");allow.type=unmatched.type="checkbox";
    if(s.missing.length){const l=el("label",undefined,"check");l.append(allow,el("span","Утвердить без ответов от всех ресторанов"));process.append(l)}
    if(s.unmapped?.length){
      process.append(el("p","Без настройки колонки: "+s.unmapped.join(", ")+". Адреса и телефоны не подставляются.","muted"));
      const l=el("label",undefined,"check");l.append(unmatched,el("span","Выгрузить эти рестораны отдельными колонками"));process.append(l);
    }
    const approve=button("Утвердить сводную",()=>{
      if(s.missing.length&&!allow.checked){err(Error("Есть рестораны без ответа. Подтверди неполную сводную."));return}
      if(s.unmapped?.length&&!unmatched.checked){err(Error("Подтверди отдельные колонки или настрой бланк."));return}
      if(confirm("Утвердить сводную? После утверждения правки закрываются. Поставщик её пока не увидит."))
        mutate(approve,()=>api("finalize",{...selected,revision:s.revision,allow_incomplete:allow.checked,allow_unmapped:unmatched.checked}),"Сводная утверждена.");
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
  templateControls();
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
function templateControls(){
  const imp=el("div",undefined,"card setup");imp.append(el("h2","Загрузить пакет бланков"),
    el("p","Импортируй подготовленный JSON. Уже настроенные бланки и карточки не будут перезаписаны.","muted"));
  const file=el("input");file.type="file";file.accept=".json,application/json";
  imp.append(field("Файл бланков",file));
  const result=el("div"), a=el("div",undefined,"actions");let payload=null;
  const apply=button("Добавить бланки",()=>{
    if(!payload||!confirm("Добавить новые бланки и поставщиков?"))return;
    mutate(apply,async()=>{await api("configure",{action:"import",package:payload});model=await api("setup");suppliers()},
    "Новые бланки добавлены. Ранее настроенные данные сохранены.");
  },"primary");apply.hidden=true;
  const preview=button("Проверить файл",()=>mutate(preview,async()=>{
    payload=null;apply.hidden=true;result.replaceChildren();
    const f=file.files[0];if(!f||f.size>500000)throw Error("Выбери подготовленный JSON-файл до 500 КБ.");
    const parsed=JSON.parse(await f.text());
    const rows=await api("configure",{action:"preview_import",package:parsed});
    for(const row of rows){const line=el("div",undefined,"li");line.append(el("strong",row.name),
      el("span","В заказе: "+row.active+" · скрыто: "+row.hidden+(row.without_unit?" · без единицы: "+row.without_unit:"")));
      result.append(line);}
    payload=parsed;apply.hidden=false;
  },"Пакет проверен.",false));
  file.onchange=()=>{payload=null;apply.hidden=true;result.replaceChildren()};
  a.append(preview,apply);imp.append(a,result);panel.append(imp);
  if(!model.suppliers.length)return;
  const edit=el("div",undefined,"card setup"), select=el("select"), detail=el("div");
  select.append(...model.suppliers.map(x=>option(x.id,x.name)));
  edit.append(el("h2","Бланк, товары и рестораны"),field("Настроить поставщика",select),detail);panel.append(edit);
  let seq=0;
  async function loadEditor(){
    const id=Number(select.value), token=++seq;detail.replaceChildren();
    const [s,templates]=await Promise.all([api("configure",{action:"catalog",supplier:id}),api("configure",{action:"templates"})]);
    if(token!==seq||!detail.isConnected)return;
    const base={supplier:id,version:s.version};
    const name=el("input");name.maxLength=120;name.value=s.name;
    const rename=button("Сохранить название",()=>mutate(rename,async()=>{
      await api("configure",{action:"rename",...base,name:name.value});model=await api("setup");suppliers();
      select.replaceChildren(...model.suppliers.map(x=>option(x.id,x.name)));select.value=String(id);await loadEditor();
    },"Название поставщика сохранено.",false));
    detail.append(field("Название поставщика",name),rename);
    if(templates.length){
      const choose=el("select");choose.append(option("","Выбрать бланк"),...templates.map(x=>option(x.id,x.name)));
      choose.value=s.template_id?String(s.template_id):"";
      const save=button("Назначить бланк",()=>{if(!choose.value){err(Error("Выбери бланк."));return;}
        if(confirm("Для новых заказов заменятся каталог и настройки колонок. Уже начатые сводные не изменятся. Назначить бланк?"))
          mutate(save,async()=>{await api("configure",{action:"bind",...base,template_id:Number(choose.value)});await loadEditor()},
                 "Бланк назначен.",false);
      },"outline");
      const block=el("div",undefined,"actions");block.append(save);
      detail.append(field("Бланк поставщика",choose),block);
    }
    if(s.sites.length){
      const section=el("details",undefined,"subpanel"), inputs=[];
      section.append(el("summary","Рестораны в Excel"),
        el("p","Слева название из исходного бланка. Справа ресторан из справочника. Если не выбрано, применяется точное совпадение названия или указанного варианта.","muted"));
      for(const row of s.sites){
        const norm=v=>v.normalize("NFKC").toLocaleLowerCase("ru").replace(/ё/g,"е").replace(/[^\p{L}\p{N}_]+/gu," ").trim().replace(/ +/g," ");
        const hits=s.directory.filter(x=>row.aliases.includes(norm(x.name)));
        const auto=hits.length===1?"Авто: "+hits[0].name:"Не найдено автоматически";
        const dropdown=el("select");dropdown.append(option("",auto),...s.directory.map(x=>option(x.key,x.name)));
        if(row.key&&!s.directory.some(x=>x.key===row.key))dropdown.append(option(row.key,"Ресторан больше недоступен"));
        dropdown.value=row.key||"";
        section.append(field(row.name,dropdown));inputs.push(dropdown);
      }
      const save=button("Сохранить рестораны",()=>mutate(save,async()=>{
        await api("configure",{action:"map_restaurants",...base,restaurants:inputs.map(n=>n.value||null)});await loadEditor();
      },"Колонки ресторанов настроены.",false),"primary");
      section.append(save);detail.append(section);
    }
    const products=el("details",undefined,"subpanel");products.append(el("summary","Карточки товаров · "+s.items.length),
      el("p","Открой товар, чтобы изменить его карточку. Уже начатые заказы сохранят прежние данные.","muted"));
    const search=el("input");search.type="search";search.placeholder="Найти по названию или артикулу";
    products.append(field("Поиск по каталогу",search));detail.append(products);
    const list=el("div");products.append(list);
    function showItems(){
      const q=search.value.trim().toLocaleLowerCase("ru");
      list.replaceChildren();
      for(const row of s.items.filter(r=>(r.name+" "+(r.article??r.sku)).toLocaleLowerCase("ru").includes(q))){
        const rowBox=el("details",undefined,"product-edit");
        rowBox.append(el("summary",row.name+(row.hidden?" · скрыт":"")+(row.blocked?" · заблокирован":"")));
        const title=el("input");title.value=row.name;title.maxLength=160;
        const article=el("input");article.value=row.article??row.sku;article.maxLength=40;
        const unit=el("input");unit.value=row.unit;unit.maxLength=32;
        const price=Object.hasOwn(row,"price")?el("input"):null;
        if(price){price.defaultValue=row.price.replace(".",",");price.inputMode="decimal";price.maxLength=12;price.placeholder="Не указана";}
        const check=el("input");check.type="checkbox";check.checked=!!row.hidden;
        const hide=el("label",undefined,"check");hide.append(check,el("span","Скрыть из новых заказов"));
        const b=button("Сохранить карточку",()=>mutate(b,async()=>{
          await api("configure",{action:"edit_item",...base,sku:row.sku,name:title.value,article:article.value,unit:unit.value,hidden:check.checked,
            ...(price&&price.value!==price.defaultValue?{price:price.value}:{})});
          await loadEditor();
        },"Карточка сохранена для новых заказов.",false),"primary");
        const stop=button(row.blocked?"Разблокировать позицию":"Временно заблокировать",()=>{
          mutate(stop,async()=>{
            await api("configure",{action:"set_block",...base,sku:row.sku,blocked:!row.blocked});
            await loadEditor();
          },row.blocked?"Позиция снова доступна.":"Позиция заблокирована. Отправленные заказы сохранены.",false);
        },"outline");
        const actions=el("div",undefined,"actions");actions.append(b,stop);
        rowBox.append(field("Название товара",title),field("Артикул",article),field("Единица",unit));
        if(price)rowBox.append(field("Цена, ₽",price));
        rowBox.append(hide,actions);
        list.append(rowBox);
      }
    }
    search.oninput=showItems;showItems();
  }
  select.onchange=()=>loadEditor().catch(err);
  loadEditor().catch(err);
}
if(PILOT){
  $("portal-home").href=PORTAL_HOME;
  $("portal-home").hidden=false;
  $("login").hidden=true;
  enter().catch(e=>{$("portal-error").hidden=false;$("portal-error").textContent=e.message;});
}else if(token)enter().catch(e=>{reset();$("login-error").textContent=e.message});
