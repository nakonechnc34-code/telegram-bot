const { test, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');
const FRONT = path.resolve(__dirname, '../../frontend');
const MARK = '/* WOKKER UI stage 1: center text in verified action controls; keep local visuals. */';
function css(name) {
  const src=fs.readFileSync(path.join(FRONT,name),'utf8');
  return name.endsWith('.html')?[...src.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/gi)].map(m=>m[1]).join('\n'):src;
}
const fixtures=[
  ['admin',['admin.css','admin-soft-depth.css'],'<button class="btn btn--primary">Сохранить</button>'],
  ['sales',['sales.css','sales-v47.css'],'<button class="btn btn-secondary">Экспорт CSV</button>'],
  ['schedule',['schedule.css'],'<button id="save" class="primary">Сохранить</button>'],
  ['control',['control.css'],'<button id="overviewRefresh" class="outline-button">Обновить</button>'],
  ['orders',['procurement.css'],'<button class="primary">Открыть заказы</button>'],
  ['medbooks',['portal-mobile.css','portal-staff-mobile.css','portal-medbooks.css'],'<div id="contents"><div class="medbook-filters"><button class="staff-action">Найти</button></div></div>'],
  ['staff',['portal-mobile.css','portal-staff-mobile.css'],'<button class="staff-action">Показать ещё</button>'],
  ['timesheet',['timesheet.html'],'<button class="primary">Загрузить табель</button>'],
  ['portal-timesheet',['portal-mobile.css','portal-module.css','portal-timesheet.css'],'<button id="export">Скачать Excel</button>'],
  ['portal-sales',['portal-mobile.css','portal-module.css','portal-sales.css'],'<div id="filters"><button class="primary">Показать</button></div>'],
  ['portal-control',['portal-mobile.css','portal-module.css','portal-control.css'],'<button id="more">Показать ещё</button>'],
  ['portal-personal',['portal-mobile.css'],'<div class="personal-week-v7"><div class="selector"><button>Эта неделя</button></div></div>'],
  ['yandex-ratings',['admin-yandex-ratings.html'],'<button id="save-schedule">Сохранить расписание</button>'],
  ['yandex-reviews',['admin-vendor-reviews.html'],'<button id="enable" disabled>Подтвердить и включить</button>'],
  ['reminders',['telegram-reminders.html'],'<button>Сохранить выключенным</button>']
];
function renderStyles(names, before) {
  return names.map(name=>{
    let s=css(name).replace(/@import[^;]*;/g,'').replace(/url\(\s*['"]?https?:[^)]+\)/g,'none');
    if(before){ const start=s.indexOf(MARK);if(start>=0){const end=s.indexOf('}',start);s=s.slice(0,start)+s.slice(end+1);} }
    return s;
  }).join('\n');
}
for(const viewport of [320,390,1440]) test('action label layout at '+viewport+'px; no live requests',async({page},info)=>{
  await page.setViewportSize({width:viewport,height:900});
  const requests=[];page.on('request',r=>requests.push(r.url()));
  await page.route('**/*',r=>r.abort());
  for(const [name,files,markup] of fixtures){
    for(const before of [true,false]){
      const size=viewport===1440?100:150;
      const style=renderStyles(files,before);
      await page.setContent('<!doctype html><meta charset="utf-8"><style>'+style+'\nhtml{font-size:100%;}body{margin:0;}#stage1-sample{box-sizing:border-box;max-width:'+Math.min(360,viewport-32)+'px;margin:16px;}#stage1-sample button{max-width:100%;width:100%;font-size:'+size+'%;}</style><main id="stage1-sample">'+markup+'</main>');
      const button=page.locator('#stage1-sample button');
      await expect(button).toBeVisible();
      if(!before){
        const m=await button.evaluate(b=>{
          const rect=b.getBoundingClientRect(), computed=getComputedStyle(b);
          const range=document.createRange();range.selectNodeContents(b);
          const lines=[...range.getClientRects()].filter(r=>r.width>0&&r.height>0);
          const center=(rect.left+rect.right)/2;
          const union=range.getBoundingClientRect();
          return {alignment:computed.textAlign,display:computed.display,dx:Math.max(...lines.map(r=>Math.abs((r.left+r.right)/2-center))),dy:Math.abs((union.top+union.bottom)/2-(rect.top+rect.bottom)/2),overflows:lines.some(r=>r.left<rect.left-1||r.right>rect.right+1||r.top<rect.top-1||r.bottom>rect.bottom+1),count:lines.length};
        });
        expect(m.alignment,name).toBe('center');
        expect(m.overflows,name).toBe(false);
        expect(m.dx,name).toBeLessThanOrEqual(3);
        // Browser text metrics include font ascender/descender; permit a few px, not asymmetric padding.
        expect(m.dy,name).toBeLessThanOrEqual(6);
      }
      if(viewport!==1440) await button.screenshot({path:info.outputPath(name+'-'+(before?'before':'after')+'.png')});
    }
  }
  expect(requests, 'isolated fixtures must not access the network').toEqual([]);
});
