const {openAttendanceNavigation}=require('./attendance-navigation');
const {test, expect} = require('@playwright/test');
const fs = require('node:fs');
test.use({locale:'ru-RU',timezoneId:'Europe/Moscow'});
const crypto = require('node:crypto');

// The approved prototype is deliberately isolated from the working application.
// These screenshots are review evidence, not a pixel-equality assertion.
const referencePath = require('node:path').join(__dirname,'fixtures','attendance-approved.html');
const referenceBlob = '533ebbf8ce277878d95220ea55f6c7e32c038063';
const restaurants = [{key:'r-1',name:'Метрополис',territory_key:'10'},{key:'r-2',name:'Город',territory_key:'10'},{key:'r-3',name:'Город Север',territory_key:'20'}];
const employees = [
  ['Альфа','0101','Повар','r-1'],['Бета','0102','Кассир','r-2'],
  ['Гамма','0103','Повар','r-1'],['Гамма','0104','Кассир','r-2'],
  ['Дельта','0105','Старший смены','r-2'],['Эпсилон','0106','Повар','r-3'],
  ['Дзета','0107','Кассир','r-3']
].map(([name,personnel_number,position,restaurant_key],i)=>({
  user_id:i+1, full_name:'Сотрудник '+name, personnel_number, position,
  restaurant_key, main_restaurant_key:restaurant_key,
  restaurant_name:restaurants.find(r=>r.key===restaurant_key).name, rate:450+i*25,
  data_by_date:Object.fromEntries((restaurant_key==='r-3'?[2,3,4,5,6,9,10,11,12,13,16,17,18,19,20,23,24,25]:[2,3,5,6,9,10,11,16,17,19,20,23,24,25]).map(d=>['2026-11-'+String(d).padStart(2,'0'),{h:personnel_number==='0103'?7:8,s:personnel_number==='0103'&&d===18?'vacation':'work',rk:restaurant_key}])),
  imported_by_date:{}
}));
employees.find(e=>e.personnel_number==='0103').data_by_date['2026-11-18']={h:0,s:'vacation',rk:'r-1'};
const accounts = employees.filter(e=>e.restaurant_key==='r-3').map(e=>({
  user_id:e.user_id,full_name:e.full_name,restaurant_key:e.restaurant_key,worked_minutes:8640,rate:e.rate,
  territory_key:'20',personnel_number:e.personnel_number,
  restaurant_name:e.restaurant_name,month_start:'2026-11-01',
  total_salary:(144*e.rate).toFixed(2),extra:'0.00',reserved:'0.00',paid:'0.00',debt:(144*e.rate).toFixed(2),available:(144*e.rate).toFixed(2)
}));
accounts.push({user_id:2,full_name:employees[1].full_name,personnel_number:'0102',restaurant_key:'r-2',restaurant_name:'Город',territory_key:'10',month_start:'2026-10-01',worked_minutes:360,rate:475,total_salary:'2850.00',extra:'0.00',reserved:'0.00',paid:'0.00',debt:'2850.00',available:'2850.00'});
const fixtures = {
  restaurants:{restaurants},matrix:{employees},accruals:{report:employees.slice(-2).map(e=>({...e,total_hours:144,total_salary:144*e.rate}))},
  kol:{periods:[{start:'2026-11-01',end:'2026-11-29',restaurants:[{name:'Метрополис',turnover:'100000',paid:'10000',percentage:'10',planned_percentage:'12',difference_pp:'-2',difference_rubles:'-2000'}],territories:[],total:{turnover:'100000',paid:'10000',percentage:'10',planned_percentage:'12',difference_pp:'-2',difference_rubles:'-2000'},unattributed:{count:0,amount:'0'}}]},
  overview:{restaurants:restaurants.map(r=>({
    ...r,status:r.key==='r-3'?'approved':'draft',
    worked_minutes:r.key==='r-3'
      ? accounts.filter(a=>a.restaurant_key===r.key&&a.month_start==='2026-11-01').reduce((n,a)=>n+a.worked_minutes,0)
      : employees.filter(e=>e.restaurant_key===r.key).reduce((n,e)=>n+Object.values(e.data_by_date).filter(c=>c.s==='work').reduce((sum,c)=>sum+Math.round(c.h*60),0),0),
    can_review:true,can_approve:true,can_confirm_tu:false,can_submit:false
  }))},
  status:{status:'draft',revision:1,history:[]},
  rounding:{step_minutes:5,revision:1,history:[]},
  'rate-employees':{employees,can_manage:true,can_request:false},
  'rate-requests':{requests:[]},'rate-history':{history:[]},
  'payment-registers':{policy:null,can_approve:true,registers:[]},
  'account-history':{entries:[]},
  'report-center':{title:'Отработанное время',period:'2026-11-01 — 2026-11-30',headers:['Сотрудник','Ресторан','Часы'],numeric:[2],rows:employees.map(e=>[e.full_name,e.restaurant_name,Object.values(e.data_by_date).filter(cell=>cell.s==='work').reduce((n,cell)=>n+cell.h,0)]),notice:'',fingerprint:'fixture'},
  workspace:{name:'WOKKER',default_month:'2026-11-01',suggestions:true,revision:0,can_manage:true},
  accounts:{accounts},companies:{companies:[
    {id:1,name:'ООО «Городская кухня»',active:true,history:[{coefficient:'1.00',from:'2026-10-01',created_by:1,created_at:'2026-10-01T08:00:00Z'}]},
    {id:2,name:'ООО «Ресторанный союз»',active:true,history:[{coefficient:'1.08',from:'2026-10-01',created_by:1,created_at:'2026-10-01T08:00:00Z'}]}
  ]},
  'supplement-kinds':{kinds:['Премия','Дополнительное вознаграждение','Компенсация','Доплата','Прочая выплата'].map((name,i)=>({id:'kind-'+i,name,active:true,revision:0}))},
  supplements:{can_decide:true,can_create:false,supplements:[]},
  history:{records:[{id:42,restaurant_key:'r-2',date_from:'2026-10-31',date_to:'2026-10-31',created_at:'2026-11-02T08:30:00Z',record_count:1,total_minutes:360}]},partial_reports:{records:[]},
  matching:{entries:[{kind:'employees',source:'0101',target:'1',stale:false}],
    history:[],employees:employees.map(e=>({id:String(e.user_id),full_name:e.full_name,personnel_number:e.personnel_number})),
    restaurants:restaurants.map(r=>({id:r.key,name:r.name}))}
};
const screens = [
  ['01-home',0,'home','home-panel'],
  ['02-timesheets',1,'sheets','timesheet-panel'],
  ['03-approval',4,'approval','approval-panel'],
  ['04-accruals',2,'accrual','accruals-panel'],
  ['05-staff',11,'staff','staff-panel'],
  ['06-payments',8,'payments','payment-panel'],
  ['07-registers',8,'payments','register-panel'],
  ['08-upload',6,'upload','upload-file-panel'],
  ['09-history',10,'history','upload-history-panel'],
  ['10-settings',5,'settings','settings-work'],
  ['11-matching',5,'settings','matching-registry'],
  ['12-reports',3,'reports','reports-panel']
];

for(const viewport of [{width:1440,height:900},{width:390,height:844}]) {
  test('attendance visual evidence '+viewport.width,async({page,browser},testInfo)=>{
    test.setTimeout(120000);
    const html = fs.readFileSync(referencePath);
    const actualBlob = crypto.createHash('sha1').update('blob '+html.length+'\0').update(html).digest('hex');
    expect(actualBlob).toBe(referenceBlob);
    const referenceContext = await browser.newContext({viewport,locale:'ru-RU',timezoneId:'Europe/Moscow'});
    const reference = await referenceContext.newPage();
    const errors = [];
    let populatedHistory=false;
    const movements=[
      {kind:'register',id:27,state:'confirmed',company:'ООО «Городская кухня»',planned_date:'2026-11-25',actual_date:'2026-11-25',amount:'2300.00',whole_hours:4},
      {kind:'legacy',id:9,state:'confirmed',actual_date:'2026-11-10',amount:'500.25',whole_hours:null},
      {kind:'register',id:28,state:'approved',company:'ООО «Ресторанный союз»',planned_date:'2026-11-30',amount:'1150.00',whole_hours:2},
      {kind:'register',id:29,state:'cancelled',company:'ООО «Ресторанный союз»',planned_date:'2026-11-26',amount:'575.00',whole_hours:1}
    ];
    const workingOrigin = new URL(testInfo.project.use.baseURL).origin;
    try {
      await page.setViewportSize(viewport);
      await page.clock.setFixedTime(new Date('2026-11-29T09:00:00+03:00'));
      await reference.clock.setFixedTime(new Date('2026-11-29T09:00:00+03:00'));
      page.on('pageerror',error=>errors.push('working: '+error.message));
      reference.on('pageerror',error=>errors.push('reference: '+error.message));
      await page.addInitScript(()=>sessionStorage.setItem('wokker_timesheet_token','visual-test-token'));
      await page.route('**/*',async route=>{
        const url=new URL(route.request().url());
        if(url.origin!==workingOrigin)return route.abort();
        if(!url.pathname.startsWith('/api/'))return route.continue();
        const key=url.pathname.split('/').pop();
        if(key==='account-history'&&populatedHistory){
          expect(Object.fromEntries(url.searchParams)).toEqual({user_id:'6',restaurant:'r-3',month:'2026-11-01'});
          return route.fulfill({json:{entries:movements}});
        }
        if(key==='accounts'&&url.searchParams.has('month')){
          const rows=accounts.filter(a=>a.month_start===url.searchParams.get('month')).map(a=>
            populatedHistory&&a.user_id===6&&a.month_start==='2026-11-01'?
              {...a,paid:'2800.25',reserved:'1150.00',debt:'79999.75',available:'78849.75'}:a);
          return route.fulfill({json:{accounts:rows}});
        }
        return route.fulfill({json:fixtures[key]||{}});
      });
      await reference.route('**/*',route=>route.request().url()===workingOrigin+'/attendance-reference.html'
        ? route.fulfill({contentType:'text/html; charset=utf-8',body:html}) : route.abort());
      await page.goto('/timesheet.html');
      await expect(page.locator('#home-employees')).toHaveText('7');
      await expect(page.locator('#period')).toHaveValue('month');
      await expect(page.locator('#matrix-head th')).toHaveCount(32);
      await expect(page.locator('#matrix-month')).toHaveValue('2026-11');
      await reference.goto(workingOrigin+'/attendance-reference.html');
      await reference.locator('#role').selectOption('hr');
      for(const [name,index,refPage,panel] of screens){
        await openAttendanceNavigation(page);
        await page.locator('aside nav [data-page="'+index+'"]').click();
        if(viewport.width<=850)await expect(page.locator('#nav')).toBeHidden();
        await reference.locator('#nav [data-value="'+refPage+'"]').evaluate(el=>el.click());
        await expect(page.locator('#workspace-heading')).toHaveCSS('display','flex');
        if(viewport.width===1440){
          const actionId={'01-home':'home-heading-actions','02-timesheets':'matrix-heading-actions','03-approval':'approval-heading-actions','04-accruals':'accrual-heading-actions'}[name];
          if(actionId){
            const heading=await page.locator('#workspace-heading .header').boundingBox();
            const action=await page.locator('#'+actionId).boundingBox();
            expect(action.x).toBeGreaterThanOrEqual(heading.x+heading.width);
            expect(action.y).toBeLessThan(heading.y+heading.height);
          }
        }
        await expect(page.locator('#home-heading-actions')).toHaveCount(1);
        await expect(page.locator('#matrix-heading-actions')).toHaveCount(1);
        if(name==='01-home'){
          await expect(page.locator('#workspace-heading #home-heading-actions')).toBeVisible();
        }else await expect(page.locator('#home-heading-actions')).toBeHidden();
        if(name==='02-timesheets'){
          await expect(page.locator('#workspace-heading #matrix-heading-actions')).toBeVisible();
        }else await expect(page.locator('#matrix-heading-actions')).toBeHidden();
        if(name==='03-approval'){
          await expect(page.locator('#workspace-heading #approval-heading-actions')).toBeVisible();
          await expect(page.locator('#approval-cards article')).toHaveCount(3);
          await expect(page.locator('#approval-cards article').filter({hasText:'Метрополис'})).toContainText('210 ч');
          await expect(page.locator('#approval-cards article').filter({hasText:'Город Север'})).toContainText('288 ч');
          await expect(page.locator('#approval-cards').getByRole('button',{name:'История согласования',exact:true})).toHaveCount(3);
          await expect(page.locator('#approval-cards').getByRole('button',{name:'Открыть повторно',exact:true})).toHaveCount(1);
        }else await expect(page.locator('#approval-heading-actions')).toBeHidden();
        if(name==='04-accruals'){
          await expect(page.locator('#workspace-heading #monthly-accrual-export')).toBeVisible();
          await expect(page.locator('#monthly-accrual-mode')).toHaveAttribute('aria-pressed','true');
        }else await expect(page.locator('#accrual-heading-actions')).toBeHidden();
        if(name==='02-timesheets'){
          await expect(page.locator('#employees .restaurant-row')).toHaveCount(0);
          await expect(page.locator('#matrix-restaurant-summary')).toContainText('Утверждён HR');
        }
        if(name==='06-payments'){
          await page.locator('#payment-account-month').fill('2026-11');
          await expect(page.locator('#payment-account-rows tr:visible')).toHaveCount(2);
        }
        if(name==='07-registers'){await page.locator('#payment-register-link').click();await reference.locator('[data-action="pay-tab"][data-value="registers"]').evaluate(el=>el.click());}
        if(name==='10-settings'){
          await reference.locator('[data-action="tab"][data-value="rounding"]').evaluate(el=>el.click());
          await expect(page.locator('#settings-work > section.panel')).toHaveCount(2);
          await expect(page.locator('#rounding-settings-card')).toBeVisible();
          await expect(page.locator('#rounding-history')).toBeVisible();
          await expect(page.locator('#rounding-empty')).toBeVisible();
          if(viewport.width===390){
            await expect(page.locator('#settings-navigation')).toHaveCSS('display','grid');
            await expect(page.locator('#settings-navigation > div').first()).toBeVisible();
          }
        }
        if(name==='11-matching'){
          await page.locator('[data-settings=employees]').evaluate(el=>el.click());
          await reference.locator('[data-action="tab"][data-value="employees"]').evaluate(el=>el.click());
        }
        await page.waitForLoadState('networkidle');
        await expect(page.locator('#'+panel)).toBeVisible();
        await expect(reference.locator('#main')).toBeVisible();
        await page.evaluate(()=>window.scrollTo(0,0));
        await reference.evaluate(()=>window.scrollTo(0,0));
        await page.screenshot({path:testInfo.outputPath('visual',name+'-working.png'),fullPage:true,animations:'disabled'});
        await reference.screenshot({path:testInfo.outputPath('visual',name+'-reference.png'),fullPage:true,animations:'disabled'});
        expect.soft(await page.evaluate(()=>document.documentElement.scrollWidth),name+' working overflow').toBeLessThanOrEqual(viewport.width);
        expect.soft(await reference.evaluate(()=>document.documentElement.scrollWidth),name+' reference overflow').toBeLessThanOrEqual(viewport.width);
      }
      // Review actual generated reports and matching employee details, not only initial screens.
      await page.locator('#report-generate').click();
      await reference.locator('[data-action="report-run"]').evaluate(el=>el.click());
      await expect(page.locator('#report-preview')).toBeVisible();
      await expect(page.locator('#report-rows tr')).toHaveCount(7);
      await expect(page.locator('#report-row-count')).toHaveText('Строк: 7');
      await expect(page.locator('#report-export')).toBeEnabled();
      await expect(reference.locator('#reportResult table tbody tr').first()).toBeVisible();
      await page.evaluate(()=>{window.scrollTo(0,0);document.querySelector('#report-table').scrollLeft=0;});
      await reference.evaluate(()=>window.scrollTo(0,0));
      await page.screenshot({path:testInfo.outputPath('visual','19-report-preview-working.png'),fullPage:true,animations:'disabled'});
      await reference.screenshot({path:testInfo.outputPath('visual','19-report-preview-reference.png'),fullPage:true,animations:'disabled'});
      expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(viewport.width);
      await openAttendanceNavigation(page);
      await page.locator('aside nav [data-page="2"]').click();
      await reference.locator('#nav [data-value="accrual"]').evaluate(el=>el.click());
      await page.locator('#monthly-accrual-rows tr').filter({hasText:'Сотрудник Эпсилон'}).getByRole('button',{name:'Подробнее'}).click();
      await reference.locator('tr').filter({hasText:'Сотрудник Эпсилон'}).locator('[data-action="account"]').evaluate(el=>el.click());
      await expect(page.locator('#monthly-accrual-detail')).toBeVisible();
      await expect(page.locator('#monthly-accrual-title')).toContainText('Сотрудник Эпсилон');
      await expect(page.locator('#monthly-accrual-metrics')).toContainText('Зарезервировано');
      await expect(page.locator('#monthly-accrual-metrics > div').filter({has:page.locator('dt',{hasText:'Часы HR'})}).locator('dd')).toHaveText('144 ч');
      expect(await page.locator('#monthly-accrual-metrics dd.amount').evaluateAll(nodes=>nodes.length>0&&nodes.every(el=>el.scrollWidth<=el.clientWidth+1))).toBe(true);
      await expect(page.locator('#monthly-payment-history-status')).toHaveText('Движений по этому счёту пока нет');
      await expect(reference.locator('#dialog')).toBeVisible();
      await expect(reference.locator('#dialog-title')).toContainText('Сотрудник Эпсилон');
      // A modal lives in the viewport, not at a document-relative scroll offset.
      for(const [target,selector] of [[page,'#monthly-accrual-detail'],[reference,'#dialog']]){
        await target.evaluate(()=>window.scrollTo(0,0));
        await target.locator(selector).evaluate(el=>el.scrollTop=0);
        const bounds=await target.locator(selector).boundingBox();
        expect(bounds.y).toBeGreaterThanOrEqual(-1);
        expect(bounds.y+bounds.height).toBeLessThanOrEqual(viewport.height+1);
        expect(bounds.x+bounds.width).toBeLessThanOrEqual(viewport.width+1);
      }
      await page.screenshot({path:testInfo.outputPath('visual','20-accrual-detail-working.png'),animations:'disabled'});
      await reference.screenshot({path:testInfo.outputPath('visual','20-accrual-detail-reference.png'),animations:'disabled'});
      await page.locator('#monthly-accrual-detail').getByRole('button',{name:'Закрыть'}).click();
      await reference.locator('#dialog [data-action="close"]').evaluate(el=>el.click());
      expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(viewport.width);
      // Additional working evidence: real financial states represented by coherent synthetic data.
      populatedHistory=true;
      await page.locator('#monthly-accrual-mode').click();
      const employee=page.locator('#monthly-accrual-rows tr').filter({hasText:'Сотрудник Эпсилон'});
      await expect(employee).toContainText(/2\s800,25 ₽/);
      await employee.getByRole('button',{name:'Подробнее'}).click();
      const drawer=page.locator('#monthly-accrual-detail');
      const history=page.locator('#monthly-payment-history');
      await expect(history.locator('.movement')).toHaveCount(4);
      await expect(history).toContainText('Реестр №27');
      await expect(history).toContainText('Историческая выплата №9');
      await expect(history).toContainText('Согласовано');
      await expect(history).toContainText('Отменено');
      await expect(page.locator('#monthly-accrual-metrics')).toContainText(/78\s849,75 ₽/);
      await drawer.evaluate(el=>el.scrollTop=0);
      await page.screenshot({path:testInfo.outputPath('visual','21-accrual-history-working.png'),animations:'disabled'});
      await drawer.evaluate(el=>el.scrollTop=el.scrollHeight);
      await expect(history.locator('.movement').last()).toBeInViewport();
      await page.screenshot({path:testInfo.outputPath('visual','22-accrual-history-bottom-working.png'),animations:'disabled'});
      await drawer.getByRole('button',{name:'Закрыть'}).click();
      await expect(history).toBeEmpty();
      populatedHistory=false;
      // Compare settings subsections that were not covered by the original review.
      await openAttendanceNavigation(page);
      await page.locator('aside nav [data-page="5"]').click();
      await reference.locator('#nav [data-value="settings"]').evaluate(el=>el.click());
      for(const [name,workingTab,referenceTab,ready] of [
        ['14-general','general','general','#workspace-general-form'],
        ['15-companies','companies','companies','#payment-company-rows tr'],
        ['16-coefficients','coefficients','coefficients','#payment-company-rows tr'],
        ['17-kinds','kinds','kinds','#kind-rows tr'],
        ['18-import-options','options','options','#workspace-options-form']
      ]){
        await page.locator('[data-settings="'+workingTab+'"]').click();
        await reference.locator('[data-action="tab"][data-value="'+referenceTab+'"]').evaluate(el=>el.click());
        await expect(page.locator(ready).first()).toBeVisible();
        if(workingTab==='general')await expect(page.locator('#workspace-general-form [name=name]')).toHaveValue('WOKKER');
        if(workingTab==='companies'||workingTab==='coefficients'){
          await expect(page.locator('#payment-company-rows tr')).toHaveCount(2);
          const kind=workingTab==='companies'?'company':'coefficient';
          const form=page.locator('#payment-'+kind+'-form'),button=page.locator('#payment-'+kind+'-add');
          await expect(form).toBeHidden();
          await expect(button).toBeVisible();
          await button.click();
          await expect(form).toBeVisible();
          await expect(button).toHaveAttribute('aria-expanded','true');
          await button.click();
          await expect(form).toBeHidden();
          await expect(button).toHaveAttribute('aria-expanded','false');
          if(workingTab==='coefficients'){
            await page.locator('#payment-company-rows tr').last().getByRole('button',{name:'Добавить версию'}).click();
            await expect(form.locator('[name=company_id]')).toHaveValue('2');
            const table=page.locator('#payment-company-history .tablebox');
            if(viewport.width===390)await table.evaluate(el=>el.scrollLeft=el.scrollWidth);
            await button.click();
            await expect(form).toBeHidden();
            await expect.poll(()=>table.evaluate(el=>el.scrollLeft)).toBe(0);
          }
          if(viewport.width===1440){
            const table=page.locator('#payment-company-history .tablebox');
            expect(await table.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
          }
        }
        if(workingTab==='companies'||workingTab==='coefficients'){
          await expect(page.locator('#payment-company-rows tr').last().locator('td').nth(workingTab==='coefficients'?1:2)).toHaveText('1,08');
          if(workingTab==='coefficients')await expect(page.locator('#payment-company-rows tr').last().locator('td').nth(2)).toHaveText('01.10.2026');
          await page.locator('#payment-company-history .tablebox').evaluate(el=>el.scrollLeft=0);
        }
        if(workingTab==='kinds')await expect(page.locator('#kind-rows tr')).toHaveCount(5);
        if(workingTab==='options'){
          await expect(page.locator('#workspace-options-form [name=suggestions]')).toBeChecked();
          await expect(page.locator('#rounding-form')).toBeVisible();
          await expect(page.locator('#rounding-history')).toBeHidden();
          await page.locator('#rounding-history-link').click();
          await expect(page.locator('#rounding-history')).toBeVisible();
          await expect(page.locator('[data-settings=work]')).toHaveAttribute('aria-current','true');
          await page.locator('[data-settings=options]').click();
          await expect(page.locator('#workspace-options-form')).toBeVisible();
          await expect(page.locator('#rounding-history')).toBeHidden();
        }
        await page.waitForLoadState('networkidle');
        await page.evaluate(()=>window.scrollTo(0,0));
        await reference.evaluate(()=>window.scrollTo(0,0));
        await page.screenshot({path:testInfo.outputPath('visual',name+'-working.png'),fullPage:true,animations:'disabled'});
        await reference.screenshot({path:testInfo.outputPath('visual',name+'-reference.png'),fullPage:true,animations:'disabled'});
        expect.soft(await page.evaluate(()=>document.documentElement.scrollWidth),name+' working overflow').toBeLessThanOrEqual(viewport.width);
        expect.soft(await reference.evaluate(()=>document.documentElement.scrollWidth),name+' reference overflow').toBeLessThanOrEqual(viewport.width);
      }
      // KOL is a separate working workspace; the approved prototype has no equivalent standalone screen.
      await openAttendanceNavigation(page);
      await page.locator('aside nav [data-page="12"]').click();
      if(viewport.width<=850)await expect(page.locator('#nav')).toBeHidden();
      await page.locator('#kol-form button[type=submit]').click();
      await expect(page.locator('#kol-result .kol-period')).toHaveCount(1);
      const kolTotals=page.locator('#kol-result .summaryband strong');
      await expect(kolTotals).toHaveCount(4);
      await expect(kolTotals.first()).toContainText(/100\s000/);
      expect(await kolTotals.evaluateAll(nodes=>nodes.every(el=>getComputedStyle(el).whiteSpace==='nowrap'&&el.scrollWidth<=el.clientWidth+1))).toBe(true);
      if(viewport.width===390){
        const cards=page.locator('#kol-result .summaryband>div');
        const [turnover,paid,percentage,plan]=await cards.evaluateAll(nodes=>nodes.map(el=>({width:el.getBoundingClientRect().width,top:el.getBoundingClientRect().top})));
        expect(turnover.width).toBeGreaterThan(percentage.width);
        expect(paid.width).toBeGreaterThan(plan.width);
        expect(percentage.top).toBe(plan.top);
      }
      await page.evaluate(()=>window.scrollTo(0,0));
      await page.screenshot({path:testInfo.outputPath('visual','13-kol-working.png'),fullPage:true,animations:'disabled'});
      expect.soft(await page.evaluate(()=>document.documentElement.scrollWidth),'KOL working overflow').toBeLessThanOrEqual(viewport.width);
      expect(errors).toEqual([]);
    } finally { await referenceContext.close(); }
  });
}
