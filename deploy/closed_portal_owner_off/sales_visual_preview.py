"""Original deployed WOKKER Sales light UI, isolated scoped revenue-only view (OFF).

No old Sales JS, login, APIs, provider, business writes, or history fallback.
Only already-authorized scoped daily point revenue is accepted. Original HTML
shell and CSS files are read from the exact staged public source and pinned.
"""
from datetime import datetime,timedelta
from decimal import Decimal
from hashlib import sha1,sha256
from pathlib import Path
from base64 import b64encode
from zoneinfo import ZoneInfo
import html,json,re
ROOT=Path(__file__).resolve().parents[2]/"frontend"
MSK=ZoneInfo("Europe/Moscow")
ASSETS={"sales.html":"52877364e6ab92dbd4d19747e66c0100e4a5186b","sales.css":"302ac2e5b5790eb8e686eb18f85d37164a2acec0",
 "sales-v47.css":"9a9ed615ce0c5ffa53bc33f637f31cadd4a1dfda","sales-mobile.html":"c9fbcbd666b126f983cf42de17fa1bf15a8d2020",
 "sales-mobile.css":"1b8888521300d35405142cc8ab563fb1655a2635"}
def need(ok):
    if not ok:raise ValueError("HOLD scoped Sales visual source")
def asset(name):
    need(name in ASSETS)
    p=ROOT/name;need(p.resolve()==p and p.is_file())
    b=p.read_bytes()
    need(sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()==ASSETS[name])
    return b.decode("utf8")
def esc(v):return html.escape(str(v),quote=True)
def checked(data):
    need(type(data)is dict and data["metrics_qualified"] is data["publication_allowed"] is False
         and data["checks"] is data["discounts"] is data["channels"] is None and type(data["stale"])is bool)
    stamp=datetime.fromisoformat(data["observed_at"]);need(stamp.utcoffset()==timedelta(hours=3))
    days=data["days"];need(type(days)is list and len(days)==2 and all(type(d)is dict for d in days))
    dates=[datetime.fromisoformat(d["day"]).date() for d in days]
    need(dates==[stamp.date()-timedelta(days=1),stamp.date()] and all(d["day"]==day.isoformat() for d,day in zip(days,dates)))
    names={}
    out=[]
    for d in days:
        need(type(d["points"])is list and 0<len(d["points"])<=50)
        points=[];seen=set();amounts=[]
        for p in d["points"]:
            need(type(p)is dict and set(p)=={"key","name","coverage","turnover"} and type(p["key"])is str
               and re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}",p["key"]) and p["key"] not in seen
               and type(p["name"])is str and 0<len(p["name"])<=150 and p["name"].strip()==p["name"] and p["name"].isprintable())
            seen.add(p["key"]);n=names.setdefault(p["key"],p["name"]);need(n==p["name"])
            if p["coverage"]=="UNKNOWN_NO_ROWS":need(p["turnover"] is None)
            else:
                need(p["coverage"]=="PRESENT" and type(p["turnover"])is str and re.fullmatch(r"-?[0-9]{1,20}\.[0-9]{2}",p["turnover"]))
                amounts.append(Decimal(p["turnover"]))
            points.append(dict(key=p["key"],name=n,coverage=p["coverage"],turnover=p["turnover"]))
        need(type(d["present"])is type(d["unknown"])is int and d["present"]==len(amounts) and d["unknown"]==len(points)-len(amounts)
            and (d["turnover"]==format(sum(amounts,Decimal(0)),".2f") if len(amounts)==len(points) else d["turnover"] is None))
        out.append(dict(day=d["day"],points=points))
    need({p["key"] for p in out[0]["points"]}=={p["key"] for p in out[1]["points"]}==set(names))
    return dict(observed_at=stamp.isoformat(),stale=data["stale"],days=out,today=datetime.now(MSK).date().isoformat())
def money(v):
    if v is None:return "Нет данных"
    return f"{v:,.2f}".replace(","," ").replace(".",",")+" ₽"
def initial(data):
    d=data["days"][-1]
    nums=[Decimal(p["turnover"]) for p in d["points"] if p["coverage"]=="PRESENT"]
    subtotal=sum(nums,Decimal(0)) if nums else None
    full=len(nums)==len(d["points"])
    return dict(day=d["day"],headline=money(subtotal) if full else "Нет полного итога",
      coverage=("Подтверждено "+money(subtotal)+" · "+str(len(nums))+" из "+str(len(d["points"]))+" ресторанов") if nums else "Нет подтверждённых данных",
      rows="".join("<tr><th scope='row'>"+esc(p["name"])+"</th><td>"+esc(money(Decimal(p["turnover"])) if p["turnover"] is not None else "Нет данных")+"</td><td>"+("Подтверждено" if p["turnover"] is not None else "Неизвестно")+"</td><td>—</td><td>—</td></tr>" for p in d["points"]))
def kpi(key,icon,title,value="Нет данных",footer="Не подтверждено"):
    return ('<article class="sales-v2-kpi" data-executive-card="'+key+'"><div class="sales-v2-kpi-heading"><span class="sales-v2-icon" aria-hidden="true">'+icon+'</span><span>'+title+'</span></div><strong'+(' id="preview-total"' if key=="sales" else '')+'>'+esc(value)+'</strong><div class="sales-v2-kpi-footer"><span'+(' id="preview-coverage"' if key=="sales" else '')+'>'+esc(footer)+'</span></div></article>')
def panelhead(title,note):return '<div class="v47-panelhead"><div><h3>'+title+'</h3><p>'+note+'</p></div></div>'
def desktop_report(data):
    d=initial(data)
    groups='<section class="v47-kpi-group" aria-label="Продажи по каналам"><h3>Продажи по каналам</h3>'+''.join(kpi(k,"₽",n) for k,n in (("hall","Касса"),("delivery","Доставка"),("app","Приложение"),("kiosk","Киоск")))+'</section>'
    groups+='<section class="v47-kpi-group" aria-label="Чеки и скидки"><h3>Чеки и скидки</h3>'+kpi("checks","▣","Количество чеков")+kpi("average","▤","Средний чек")+kpi("discounts","%","Скидки")+'</section>'
    ranking='<section class="sales-v2-panel v47-widget v47-ranking" id="preview-ranking">'+panelhead("Товарооборот по ресторанам","Только подтверждённые суммы; неизвестные значения не равны нулю")+'<div class="v47-ranking-toolbar"><div role="group" aria-label="Строки ресторанов"><button type="button" id="rank-all" aria-pressed="true">Все рестораны</button><button type="button" id="rank-loss" aria-pressed="false">Снижение ТО</button></div><span class="v47-rank-count" id="preview-count"></span></div><div class="table-wrap"><table class="table v47-ranking-table"><thead><tr><th>Ресторан</th><th>ТО, ₽</th><th>Покрытие</th><th>Было</th><th>Разница</th></tr></thead><tbody id="preview-rows">'+d["rows"]+'</tbody><tfoot><tr><th>Итого</th><td id="preview-table-total">'+esc(d["headline"])+'</td><td colspan="3" id="preview-table-coverage">'+esc(d["coverage"])+'</td></tr></tfoot></table></div></section>'
    structure='<section class="sales-v2-panel v47-widget v47-structure">'+panelhead("Структура продаж","Доля каналов в товарообороте")+'<div class="v47-donut-wrap"><div class="v47-donut" style="background:#e5e9ef" aria-hidden="true"><div><b>—</b></div></div><div class="v47-channel-list">'+''.join('<div class="v47-channel-row"><span>'+n+'</span><strong>Нет данных</strong></div>' for n in ("Касса","Доставка","Приложение","Киоск"))+'</div></div><div class="v47-insight-note"><b>Структура недоступна</b><p>Каналы продаж пока не подтверждены.</p></div></section>'
    chart='<section class="sales-v2-panel sales-leading-chart v47-widget">'+panelhead("Динамика товарооборота","Только дневные суммы снимка iiko")+'<div class="executive-chart-mode v47-chart-tools"><div class="v47-chart-segments" role="group" aria-label="Показатель графика"><span>Показатель:</span><button aria-pressed="true">ТО</button><button disabled>Чеки</button><button disabled>Скидки</button></div><div class="v47-chart-segments"><button aria-pressed="true">По дням</button><button disabled>По часам</button></div></div><div class="sales-chart-switches"><label><input type="checkbox" checked disabled> Подтверждённый ТО</label><label><input type="checkbox" disabled> Касса</label><label><input type="checkbox" disabled> Доставка</label><label><input type="checkbox" disabled> Сравнение</label></div><div class="rest-graph-area sales-leading-chart-area" id="preview-chart" aria-label="Дневные суммы"><p>Только дневные суммы, почасовых данных нет.</p></div><div class="executive-chart-reading" id="preview-chart-reading">Отсутствующие значения не заменяются нулём.</div></section>'
    insights='<section class="sales-v2-panel v47-widget v47-insights">'+panelhead("WOKKER Insights","Ограниченный снимок")+'<div class="v47-insight-item"><span class="v47-insight-icon neutral">◎</span><div><h4>Покрытие данных</h4><p id="preview-insight">'+esc(d["coverage"])+'</p></div></div><div class="v47-insight-item"><span class="v47-insight-icon">◷</span><div><h4>История и план</h4><p>Исторический отчёт, планы, чеки, скидки и каналы не подключены.</p></div></div></section>'
    return '<div class="sales-v2-dashboard v47-overview"><div class="executive-comparison-note v47-comparison"><strong id="preview-period">Снимок: '+esc(d["day"])+'</strong><span id="preview-stamp">'+esc("Данные на "+data["observed_at"]+(" · устаревшие" if data["stale"] else " · частичный источник"))+'</span></div><div class="sales-v2-kpis sales-v4-kpis sales-compact-kpis v47-kpis-grouped">'+kpi("sales","₽","Товарооборот",d["headline"],d["coverage"])+groups+'</div><div class="sales-chart-filter-layout" data-chart-size="standard">'+chart+structure+ranking+insights+'</div></div>'
def mobile_report(data):
    d=initial(data)
    rows="".join('<div class="line"><span>'+esc(p["name"])+'</span><strong>'+esc(money(Decimal(p["turnover"])) if p["turnover"] is not None else "Нет данных")+'</strong></div>' for p in data["days"][-1]["points"])
    return ('<section class="card hero" aria-label="Товарооборот"><strong class="amount" id="preview-total">'+esc(d["headline"])+'</strong><p class="muted" id="preview-stamp">'+esc("Снимок "+data["observed_at"]+(" · устаревший" if data["stale"] else ""))+'</p><small class="muted" id="preview-coverage">'+esc(d["coverage"])+'</small><div class="turnover-trigger" id="preview-chart"><p>Почасовых данных нет.</p></div><small class="muted" id="preview-chart-reading">Только дневные суммы.</small></section>'
      '<section class="card weekly-comparison"><div class="comparison-open"><span class="weekly-summary"><strong class="comparison-title">Сравнение периода</strong><small class="muted" id="preview-comparison">Нет полного сравнения</small></span><strong class="weekly-change" id="preview-delta">—</strong></div></section>'
      '<div class="metrics">'+''.join('<button class="metric" disabled><span>'+n+'</span><strong>—</strong><small class="metric-change">Нет данных</small></button>' for n in ("Чеки","Средний чек","Скидки"))+'</div>'
      '<section class="card sales-mix"><div class="sales-mix-heading"><h2>Структура продаж</h2></div><p class="muted mix-caption">Каналы не подтверждены.</p>'+''.join('<div class="line"><span>'+n+'</span><strong>Нет данных</strong></div>' for n in ("Касса","Доставка","Приложение","Киоск"))+'</section>'
      '<section class="card" id="preview-ranking"><h2>Товарооборот по ресторанам</h2><p class="muted" id="preview-count"></p><div id="preview-rows">'+rows+'</div><p class="muted" id="preview-table-coverage">'+esc(d["coverage"])+'</p></section>')
def shell(data,mobile):
    if mobile:
        doc=asset("sales-mobile.html");css=asset("sales-mobile.css")
        doc=re.sub(r"<link\b[^>]*>","",doc);doc=re.sub(r"<script\b[^>]*></script>","",doc)
        doc=doc.replace('<div id="report"></div>','<div id="report">'+mobile_report(data)+'</div>')
        doc=doc.replace('Загружаем отчёт…','Данные из сохранённого снимка iiko; не полный отчёт.')
        doc=doc.replace('aria-haspopup="dialog" disabled','aria-haspopup="dialog"')
        for k in ("plans","rating","more"):doc=doc.replace('data-view="'+k+'"','data-view="'+k+'" disabled aria-disabled="true"')
        doc=doc.replace('<button type="button" id="prev-month"','<button disabled type="button" id="prev-month"').replace('<button type="button" id="next-month"','<button disabled type="button" id="next-month"')
        doc=doc.replace('<div id="days" class="week"></div>','<div id="days" class="week"></div><label>С даты <input type="date" id="preview-date-from"></label><label>По дату <input type="date" id="preview-date-to"></label>')
    else:
        doc=asset("sales.html");css=asset("sales.css")+"\n"+asset("sales-v47.css")
        doc=re.sub(r"<link\b[^>]*>","",doc);doc=re.sub(r"<script\b[^>]*></script>","",doc)
        a=doc.index('<div id="sales-login-screen"');b=doc.index('<div class="app-shell"',a);doc=doc[:a]+doc[b:]
        doc=doc.replace('id="sales-app-shell" hidden','id="sales-app-shell"').replace('<div class="workspace">','<div class="workspace" data-sales-view="overview">')
        doc=doc.replace('id="sales-portal-home" href="/" hidden','id="sales-portal-home" href="/"').replace('id="sales-logout"','id="sales-logout" hidden')
        for k in ("plans","ratings","reports","manual-turnover","settings"):doc=doc.replace('data-view="'+k+'"','data-view="'+k+'" disabled aria-disabled="true"')
        for k in ("executive-search-trigger","btn-export","sales-territory-select","sales-channel-select"):doc=doc.replace('id="'+k+'"','id="'+k+'" disabled title="Не подключено в текущем снимке"')
        old='<main class="content" id="sales-page-content" aria-live="polite"><div class="loading">Загрузка аналитики…</div></main>'
        need(old in doc);doc=doc.replace(old,'<main class="content" id="sales-page-content" aria-live="polite">'+desktop_report(data)+'</main>')
        mark=doc.index("<!-- Модальное окно детализации -->");doc=doc[:mark]+"</body></html>"
    need("</style>" not in css.lower())
    # Public original source styles only; no external font/network URL loading.
    add='<style>'+css+'\n'+ADAPTER_STYLE+'</style><meta name="wokker-sales-preview" content="'+esc(json.dumps(data,ensure_ascii=False,separators=(",",":")))+'">'
    doc=doc.replace("</head>",add+"</head>",1)
    return doc.replace("</body>","<script>"+SCRIPT+"</script></body>",1)
def render(data,mobile=False):
    need(type(mobile)is bool)
    return shell(checked(data),mobile)

ADAPTER_STYLE = r"""/* Only data-unavailable notes and exact-scope chart adapter; original CSS above. */
.preview-svg{display:block;width:100%;height:auto;max-height:265px}
.preview-axis{stroke:#dbe4ef;stroke-width:1}
.preview-axis-label{fill:#66748a;font:13px Inter,Arial,sans-serif}
.preview-line{stroke:#4c79b6;stroke-width:3}
.preview-point{fill:#4c79b6;stroke:#fff;stroke-width:2}
.preview-partial-line{stroke:#9b7854;stroke-width:2;stroke-dasharray:4 4}
.preview-partial{fill:#fff;stroke:#9b7854;stroke-width:2;stroke-dasharray:3 2}
.preview-missing{fill:#9b7854;font:12px Inter,Arial,sans-serif}
.preview-empty{color:#66748a;text-align:center;padding:35px 12px}
#preview-total{overflow-wrap:anywhere}
button[disabled],select[disabled]{opacity:.55;cursor:not-allowed}
#preview-rows strong{overflow-wrap:anywhere}
#preview-rows .line small{font-size:11px}
#calendar-dialog input[type=date]{display:block;width:100%;margin:8px 0}
#preview-chart-reading{display:block!important;line-height:1.55}
#preview-chart{min-width:0}
#preview-stamp{overflow-wrap:anywhere}
#preview-ranking .table-wrap{overflow:auto}
[hidden]{display:none!important}
"""
SCRIPT = r"""(() => {
"use strict";
const $=id=>document.getElementById(id);
const source=JSON.parse(document.querySelector('meta[name="wokker-sales-preview"]').content);
const mobile=!!$("report"), all=source.days, byDay=new Map(all.map(d=>[d.day,d]));
const names=new Map(all[0].points.map(p=>[p.key,p.name]));
let selected=new Set(names.keys()), pending=new Set(selected), chosen=[all[1].day], loss=false;
const fmtDay=d=>d.slice(8,10)+"."+d.slice(5,7)+"."+d.slice(0,4);
const today=source.today, yesterday=new Date(Date.parse(today+"T00:00:00Z")-86400000).toISOString().slice(0,10);
const cents=v=>{if(v===null)return null;const neg=v.startsWith("-");const [a,b]=(neg?v.slice(1):v).split(".");const n=BigInt(a)*100n+BigInt(b);return neg?-n:n;};
const money=v=>{if(v===null)return "Нет данных";const sign=v<0n?"−":"",n=v<0n?-v:v;
 return sign+(n/100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g," ")+","+(n%100n).toString().padStart(2,"0")+" ₽";};
function summarize(points) {
 let n=0,sum=0n;for(const p of points){if(p.turnover!==null){sum+=cents(p.turnover);n++;}}
 return {sum:n?sum:null,n,missing:points.length-n,full:points.length>0&&n===points.length,total:points.length};
}
function dayPoints(day,keys=selected){return byDay.get(day).points.filter(p=>keys.has(p.key));}
function selectedPoints(){return chosen.flatMap(day=>dayPoints(day));}
const coverage=s=>s.n?"Подтверждено "+money(s.sum)+" · "+s.n+" из "+s.total+" пар «ресторан × день»":"Нет подтверждённых данных";
const display=s=>s.full?money(s.sum):s.n?"Нет полного итога":"Нет данных";
function set(id,s){const e=$(id);if(e)e.textContent=s}
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined&&text!==null)e.textContent=text;if(cls)e.className=cls;return e}
function svg(tag,attrs){const e=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs||{}))e.setAttribute(k,String(v));return e}
function plot() {
 const host=$("preview-chart");if(!host)return;host.replaceChildren();
 const results=chosen.map(day=>({day,...summarize(dayPoints(day))}));
 const valid=results.filter(d=>d.n);
 if(!valid.length){host.append(node("p","Нет подтверждённых дневных сумм","preview-empty"));set("preview-chart-reading","Пропуски не заменяются нулём.");return}
 const vals=valid.map(d=>d.sum),max=vals.reduce((a,b)=>a>b?a:b,0n),min=vals.reduce((a,b)=>a<b?a:b,0n);
 const denom=max-min||1n,y=v=>20+Number((max-v)*1400n/denom)/10;
 const xs=results.length===1?[310]:[120,500],zero=y(0n);
 const g=svg("svg",{viewBox:"0 0 620 216",role:"img","aria-label":"Дневные подтверждённые суммы; пустые значения не равны нулю"});
 g.classList.add("preview-svg");g.append(svg("line",{x1:55,x2:575,y1:zero,y2:zero,class:"preview-axis"}));
 if(results.length===2&&results.every(d=>d.full)){
  g.append(svg("line",{x1:xs[0],x2:xs[1],y1:y(results[0].sum),y2:y(results[1].sum),class:"preview-line"}));
 }
 results.forEach((v,i)=>{
  const x=xs[i],t=svg("text",{x,y:196,"text-anchor":"middle",class:"preview-axis-label"});t.textContent=fmtDay(v.day);g.append(t);
  if(!v.n){const u=svg("text",{x,y:125,"text-anchor":"middle",class:"preview-missing"});u.textContent="Нет данных";g.append(u);return}
  const yy=y(v.sum);
  if(v.full){g.append(svg("circle",{cx:x,cy:yy,r:7,class:"preview-point"}))}
  else{g.append(svg("line",{x1:x,x2:x,y1:zero,y2:yy,class:"preview-partial-line"}),svg("circle",{cx:x,cy:yy,r:7,class:"preview-partial"}))}
  const amount=svg("text",{x,y:Math.max(14,yy-13),"text-anchor":"middle",class:"preview-axis-label"});amount.textContent=money(v.sum);g.append(amount);
  if(!v.full){const note=svg("text",{x,y:Math.min(177,yy+22),"text-anchor":"middle",class:"preview-missing"});note.textContent="Неполное покрытие";g.append(note)}
 });
 host.append(g);
 set("preview-chart-reading",results.map(v=>fmtDay(v.day)+": "+(v.n?money(v.sum)+(v.full?"":" · неполные данные"):"нет данных")).join(" · ")+" · Почасовой график не подключён.");
}
function rows(){
 const body=$("preview-rows"),prior=chosen.length===1&&chosen[0]===all[1].day?all[0].day:null;
 const values=[...selected].map(k=>{
  const cells=chosen.flatMap(day=>dayPoints(day,new Set([k]))),v=summarize(cells);
  const old=prior?summarize(dayPoints(prior,new Set([k]))):null;
  return {key:k,name:names.get(k),v,old,delta:v.full&&old?.full?v.sum-old.sum:null};
 });
 const order=(a,b)=>a.v.full!==b.v.full?(a.v.full?-1:1):a.v.sum===null?(b.v.sum===null?a.name.localeCompare(b.name,"ru"):1):b.v.sum===null?-1:a.v.sum>b.v.sum?-1:a.v.sum<b.v.sum?1:a.name.localeCompare(b.name,"ru");
 let items=values.sort(order);
 if(loss)items=items.filter(x=>x.delta!==null&&x.delta<0n);
 body.replaceChildren();
 for(const x of items){
  const value=x.v.sum===null?"Нет данных":money(x.v.sum)+(x.v.full?"":" (частично)");
  if(mobile){
   const line=node("div",null,"line"),label=node("span",x.name);if(!x.v.full)label.append(node("small",x.v.n?" · неполное покрытие":" · неизвестно","muted"));line.append(label,node("strong",value));body.append(line);
  }else{
   const tr=node("tr"),th=node("th");th.scope="row";const button=node("button",x.name,"v47-restaurant-link");
   button.type="button";button.addEventListener("click",()=>{selected=new Set([x.key]);pending=new Set(selected);syncOptions();render()});th.append(button);tr.append(th,
    node("td",value),node("td",x.v.full?"Подтверждено":x.v.n?x.v.n+" из "+x.v.total:"Неизвестно"),
    node("td",x.old?.full?money(x.old.sum):"—"),node("td",x.delta===null?"—":money(x.delta),x.delta===null?"":x.delta<0n?"negative":x.delta>0n?"positive":""));body.append(tr)
  }
 }
 if(!items.length){const empty=node(mobile?"p":"tr");if(mobile)empty.textContent="Нет сопоставимых ресторанов";else{const td=node("td","Нет сопоставимых ресторанов");td.colSpan=5;empty.append(td)}body.append(empty)}
 set("preview-count","Доступно "+items.length+" из "+selected.size+" ресторанов");
 if($("rank-loss"))$("rank-loss").disabled=prior===null||!values.some(x=>x.delta!==null);
}
function render(){
 const s=summarize(selectedPoints()),prior=chosen.length===1&&chosen[0]===all[1].day?summarize(dayPoints(all[0].day)):null;
 set("preview-total",display(s));set("preview-coverage",coverage(s));set("preview-table-total",display(s));set("preview-table-coverage",coverage(s));set("preview-insight",coverage(s));
 set("preview-period","Период снимка: "+chosen.map(fmtDay).join(" — "));
 set("date-label",chosen.map(fmtDay).join(" — ")+" · сохранённый снимок");
 set("preview-comparison",prior?.full?"Предыдущий день снимка: "+money(prior.sum):"Нет полного сравнения");
 set("preview-delta",prior?.full&&s.full?money(s.sum-prior.sum):"—");
 const label=selected.size===names.size?"Все рестораны":selected.size===1?names.get([...selected][0]):"Выбрано: "+selected.size;
 set("sales-restaurant-selection",label);set("restaurant-label",label);plot();rows();syncPeriod();
}
function syncPeriod(){
 let val=chosen.length===1&&chosen[0]===today?"1d":chosen.length===1&&chosen[0]===yesterday?"yesterday":"custom";
 document.querySelectorAll("[data-period],[data-rest-period]").forEach(b=>{const key=b.dataset.period||b.dataset.restPeriod;b.setAttribute("aria-pressed",String(key===val));});
 const p=$("period-select");if(p)p.value=val;
 if($("custom-from-field"))$("custom-from-field").hidden=val!=="custom";
 if($("custom-to-field"))$("custom-to-field").hidden=val!=="custom";
 for(const id of ["sales-date-from","preview-date-from"]){if($(id))$(id).value=chosen[0]}
 for(const id of ["sales-date-to","preview-date-to"]){if($(id))$(id).value=chosen[chosen.length-1]}
}
function range(from,to){const values=all.map(d=>d.day).filter(d=>d>=from&&d<=to);
 if(!byDay.has(from)||!byDay.has(to)||!values.length||from>to)return false;
 chosen=values;loss=false;render();return true;
}
function period(key){
 if(key==="1d"&&byDay.has(today))range(today,today);
 else if(key==="yesterday"&&byDay.has(yesterday))range(yesterday,yesterday);
 else if(key==="custom"){
  if(mobile){$("calendar-dialog").showModal();return}
  $("custom-from-field").hidden=false;$("custom-to-field").hidden=false;return
 }
}
document.querySelectorAll("[data-period],[data-rest-period]").forEach(b=>{
 const k=b.dataset.period||b.dataset.restPeriod;
 if(!["1d","yesterday","custom"].includes(k)||(k==="1d"&&!byDay.has(today))||(k==="yesterday"&&!byDay.has(yesterday))){b.disabled=true;b.title="За этот период данных нет";}
 else b.addEventListener("click",()=>period(k));
});
if($("period-select")){
 [...$("period-select").options].forEach(o=>{if(!["1d","yesterday","custom"].includes(o.value)||(o.value==="1d"&&!byDay.has(today))||(o.value==="yesterday"&&!byDay.has(yesterday)))o.disabled=true});
 $("period-select").addEventListener("change",()=>period($("period-select").value));
}
for(const id of ["sales-date-from","sales-date-to","preview-date-from","preview-date-to"]){const e=$(id);if(e){e.min=all[0].day;e.max=all[1].day;}}
for(const id of ["sales-date-from","sales-date-to"]){if($(id))$(id).addEventListener("change",()=>{if(!range($("sales-date-from").value,$("sales-date-to").value))syncPeriod()})}
if($("choose-dates"))$("choose-dates").addEventListener("click",()=>period("custom"));
if($("date-form"))$("date-form").addEventListener("submit",e=>{e.preventDefault();if(range($("preview-date-from").value,$("preview-date-to").value))$("calendar-dialog").close()});
set("month-label","Доступны только даты снимка");
function options(){
 const list=mobile?$("restaurant-list"):$("sales-restaurant-options");list.replaceChildren();
 for(const [k,name] of names){
  const label=node("label",null,mobile?"restaurant-option":"rest-restaurant-option"),c=node("input"),text=node("span",name);
  c.type="checkbox";c.value=k;c.checked=pending.has(k);c.addEventListener("change",()=>{if(c.checked)pending.add(k);else pending.delete(k);syncOptions()});
  label.append(c,text);list.append(label);
 }
}
function syncOptions(){
 const list=mobile?$("restaurant-list"):$("sales-restaurant-options");
 for(const c of list.querySelectorAll('input[type="checkbox"]'))c.checked=pending.has(c.value);
 const q=(mobile?$("restaurant-search"):$("rest-search")).value.toLocaleLowerCase("ru").trim();
 let shown=0;for(const label of list.children){label.hidden=!label.textContent.toLocaleLowerCase("ru").includes(q);if(!label.hidden)shown++;}
 const empty=mobile?$("restaurant-no-match"):$("sales-restaurant-empty");if(empty)empty.hidden=shown>0;
 const a=mobile?$("apply-restaurants"):$("exec-rest-apply");a.disabled=pending.size===0;
 if($("rest-all")){$("rest-all").checked=pending.size===names.size;$("rest-all").indeterminate=pending.size>0&&pending.size<names.size}
 const c=mobile?$("restaurant-count"):$("exec-rest-count");c.textContent="Выбрано "+pending.size+" из "+names.size;
 if($("exec-rest-reset"))$("exec-rest-reset").disabled=false;
}
function apply(){if(!pending.size)return;selected=new Set(pending);loss=false;render();if(mobile)$("restaurants").close();else $("v47-multi-select").open=false}
options();syncOptions();
if(mobile){
 $("choose-restaurants").addEventListener("click",()=>{pending=new Set(selected);syncOptions();$("restaurants").showModal()});
 $("restaurant-search").addEventListener("input",syncOptions);$("select-all").addEventListener("click",()=>{pending=new Set(names.keys());syncOptions()});$("clear-all").addEventListener("click",()=>{pending.clear();syncOptions()});
 $("restaurant-form").addEventListener("submit",e=>{e.preventDefault();apply()});
 document.querySelectorAll("[data-close]").forEach(b=>b.addEventListener("click",()=>{const dialog=$(b.dataset.close);if(dialog?.open)dialog.close()}));
}else{
 $("v47-multi-select").addEventListener("toggle",()=>{if($("v47-multi-select").open){pending=new Set(selected);syncOptions()}});
 $("rest-search").addEventListener("input",syncOptions);$("rest-all").addEventListener("change",()=>{pending=$("rest-all").checked?new Set(names.keys()):new Set();syncOptions()});
 $("exec-rest-apply").addEventListener("click",apply);$("exec-rest-reset").addEventListener("click",()=>{pending=new Set(selected);syncOptions();$("v47-multi-select").open=false});
 const setMenu=open=>{$("sales-sidebar").classList.toggle("open",open);$("menu-toggle").setAttribute("aria-expanded",String(open));document.querySelector(".workspace").inert=open};
 $("menu-toggle").addEventListener("click",()=>setMenu(true));$("sales-sidebar-close").addEventListener("click",()=>setMenu(false));$("sales-sidebar-backdrop").addEventListener("click",()=>setMenu(false));
 matchMedia("(max-width: 850px)").addEventListener("change",()=>setMenu(false));
 $("sales-mobile-filter-toggle").addEventListener("click",()=>{const open=document.querySelector(".topbar").classList.toggle("mobile-filters-open");$("sales-mobile-filter-toggle").setAttribute("aria-expanded",String(open))});
 document.querySelectorAll('.side-nav [data-view="restaurants"],.side-nav [data-view="overview"]').forEach(b=>b.addEventListener("click",()=>{
  setMenu(false);document.querySelectorAll(".side-nav [data-view]").forEach(n=>{n.classList.toggle("active",n===b);if(n===b)n.setAttribute("aria-current","page");else n.removeAttribute("aria-current")});
  if(b.dataset.view==="restaurants")$("preview-ranking").scrollIntoView({block:"start"});else window.scrollTo({top:0});
 }));
 $("rank-all").addEventListener("click",()=>{loss=false;$("rank-all").setAttribute("aria-pressed","true");$("rank-loss").setAttribute("aria-pressed","false");rows()});
 $("rank-loss").addEventListener("click",()=>{loss=true;$("rank-all").setAttribute("aria-pressed","false");$("rank-loss").setAttribute("aria-pressed","true");rows()});
}
render();
})();"""
HEADERS={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY",
 "Content-Security-Policy":"default-src 'none'; script-src 'sha256-"+b64encode(sha256(SCRIPT.encode("utf8")).digest()).decode("ascii")+"'; style-src 'unsafe-inline'; connect-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'"}
