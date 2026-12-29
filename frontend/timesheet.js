'use strict';

const byId = id => document.getElementById(id);
const dateInput = byId('date');
const table = byId('employees');
const editor = byId('editor');
const editForm = byId('edit-form');
const statusLine = byId('status');
const labels = { work: 'Работа', vacation: 'Отпуск', sick: 'Больничный', absent: 'Неявка' };
const portalTimesheet = document.querySelector('meta[name="wokker-portal"][content="timesheet"]') !== null;
// A local session marker only. Portal requests never send or store a bearer token.
let token = portalTimesheet ? true : sessionStorage.getItem('wokker_timesheet_token');
let sessionRevision = 0;
let selected;
let loadVersion = 0;



async function api(path, { body, method = 'POST', binary = false } = {}) {
    if (!token) throw new Error('Войдите в аккаунт, чтобы открыть табель');
    const requestToken = token, revision = sessionRevision;
    const ensureSession = () => {
        if (token !== requestToken || revision !== sessionRevision) throw new Error('Сессия изменилась');
    };
    const headers = portalTimesheet ? { 'X-Wokker-Portal': 'timesheet' } : { Authorization: 'Bearer ' + requestToken };
    if (typeof body === 'string') headers['Content-Type'] = 'application/json';
    const response = await fetch(path, { method, headers, body, credentials: 'same-origin', ...(portalTimesheet ? { cache: 'no-store' } : {}) });
    ensureSession();
    if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        ensureSession();
        if (response.status === 403) throw new Error('Нет доступа к этой операции');
        if (response.status === 401) {
            if (token === requestToken) {
                clearSession();
                if (portalTimesheet) location.replace('/');
            }
            throw new Error('Сессия завершилась. Войдите снова');
        }
        const failure = new Error(error.error || 'Запрос не выполнен');
        failure.details = error;
        failure.status = response.status;
        throw failure;
    }
    const data = await (binary ? response.blob() : response.json());
    ensureSession();
    return data;
}

function fillRestaurants(select, restaurants) {
    select.add(new Option('По умолчанию', ''));
    for (const restaurant of restaurants) select.add(new Option(restaurant.name, restaurant.key));
}

const editHistory = byId('cell-edit-history');
let editHistoryVersion = 0;
let editHistoryCursor = null;
function editDescription(entry) {
    const label = value => value ? [value.hours + ' ч',labels[value.status],value.start && value.end ? value.start.slice(0,5) + '–' + value.end.slice(0,5) : '',
        restaurantNames.get(value.restaurant) || value.restaurant].filter(Boolean).join(', ') : 'нет записи';
    const hours = new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2,signDisplay:'exceptZero'});
    const difference = (entry.after_cell?.hours ?? 0) - (entry.before_cell?.hours ?? 0);
    return [entry.actor_name,new Date(entry.created_at).toLocaleString('ru-RU'),
        label(entry.before_cell) + ' → ' + label(entry.after_cell), 'Разница: ' + hours.format(difference) + ' ч',
        entry.reason].filter(Boolean).join(' · ');
}
async function loadCellEditHistory(before) {
    if (!selected || !editor.open) return;
    const version = ++editHistoryVersion;
    const entries = byId('cell-edit-entries'), status = byId('cell-history-status'), next = byId('cell-history-next');
    if (!before) entries.replaceChildren();
    next.hidden = true;
    status.textContent = 'Загрузка…';
    const params = new URLSearchParams({user_id:selected.employee.user_id,date:selected.date});
    if (before) params.set('before',before);
    try {
        const data = await api('/api/timesheet/cell-edits?' + params,{method:'GET'});
        if (version !== editHistoryVersion || !editor.open) return;
        for (const entry of data.entries) {
            const row = document.createElement('li');
            row.textContent = editDescription(entry);
            entries.append(row);
        }
        editHistoryCursor = data.next_before;
        next.hidden = !editHistoryCursor;
        status.textContent = entries.children.length ? '' : 'За этот день изменений нет';
    } catch (error) {
        if (version === editHistoryVersion) status.textContent = error.message;
    }
}
editHistory.addEventListener('toggle',() => {if (editHistory.open) loadCellEditHistory();});
byId('cell-history-next').addEventListener('click',() => loadCellEditHistory(editHistoryCursor));

function openEditor(employee, cell, date) {
    selected = { employee, date };
    editHistoryVersion++;
    editHistory.open = false;
    byId('cell-edit-entries').replaceChildren();
    byId('cell-history-status').textContent = '';
    byId('cell-history-next').hidden = true;
    byId('cell-edit-date').textContent = date;
    editForm.elements.reason.value = '';
    byId('employee-name').textContent = employee.full_name;
    byId('edit-status').textContent = '';
    editForm.elements.status.value = cell.s || 'work';
    editForm.elements.hours.value = cell.h || 0;
    editForm.elements.start_time.value = cell.st || '';
    editForm.elements.end_time.value = cell.et || '';
    editForm.elements.restaurant_key.value = cell.rk || cell.edit?.restaurant || employee.main_restaurant_key || '';
    editor.showModal();
}

const period = byId('period');
const restaurantFilter = byId('restaurant-filter');
let employeesData = [];
let restaurantNames = new Map();
let restaurantTerritories = new Map();
const territoryPairs = [['matrix-territory','restaurant-filter'],['staff-territory','staff-restaurant'],['approval-territory','approval-restaurant'],['payment-account-territory','payment-account-restaurant'],['payment-extra-territory','payment-extra-restaurant'],['monthly-accrual-territory','monthly-accrual-restaurant'],['report-territory','report-restaurant']];
function territoryMatches(key,id){
    const value=byId(id).value;
    return !value || restaurantTerritories.get(key)===value;
}
function refreshTerritoryRestaurants(territoryId,restaurantId){
    const picker=byId(restaurantId),previous=picker.value;
    picker.replaceChildren(new Option('Все рестораны',''),...[...restaurantNames].filter(([key])=>key&&territoryMatches(key,territoryId)).map(([key,name])=>new Option(name,key)));
    if([...picker.options].some(o=>o.value===previous))picker.value=previous;
}
function initTerritories(restaurants){
    restaurantTerritories=new Map(restaurants.filter(r=>typeof r.territory_key==='string').map(r=>[r.key,r.territory_key]));
    const territories=[...new Set(restaurantTerritories.values())].sort((a,b)=>a.localeCompare(b,'ru',{numeric:true}));
    for(const [id,restaurant] of territoryPairs){
        byId(id).replaceChildren(new Option('Все территории',''),...territories.map(key=>new Option(key==='unassigned'?'Без территории':'Территория ТУ №'+key,key)));
        byId(id+'-field').hidden=territories.length<2;
        refreshTerritoryRestaurants(id,restaurant);
    }
}
let loadedRange = null;
let matrixApprovalVersion=0,matrixApprovalMonth='',matrixApprovalRows=[],matrixRestaurantTotals=new Map();
function iso(d){return d.toISOString().slice(0,10);}
function periodDates(){
    const anchor = new Date(dateInput.value+'T12:00:00Z');
    const start = new Date(anchor), end = new Date(anchor);
    if(period.value==='week'){
        start.setUTCDate(start.getUTCDate()-(start.getUTCDay()+6)%7);
        end.setTime(start.getTime());end.setUTCDate(end.getUTCDate()+6);
    }else{
        start.setUTCDate(1);end.setUTCMonth(end.getUTCMonth()+1,0);
    }
    const dates=[];
    for(const d=new Date(start);d<=end;d.setUTCDate(d.getUTCDate()+1))dates.push(iso(d));
    return dates;
}
function matchesEmployeeSearch(employee,search,fields){
    const id = /^id:([0-9]+)$/.exec(search);
    return id ? String(employee.user_id)===id[1] : fields.filter(x=>x!=null).join(' ').toLocaleLowerCase('ru').includes(search);
}
function renderMatrix(){
    if(!loadedRange)return;
    const dates=loadedRange;
    const scroll=byId('matrix-scroll'), left=scroll.scrollLeft, top=scroll.scrollTop;
    table.replaceChildren();
    const head=byId('matrix-head');head.replaceChildren();
    const header=head.insertRow();
    function th(text,cls=''){const el=document.createElement('th');el.textContent=text;el.className=cls;header.append(el);}
    th('Сотрудник','employee-col');
    th('Всего');
    for(const date of dates){const d=new Date(date+'T12:00:00Z');th(String(d.getUTCDate()),d.getUTCDay()%6===0?'weekend':'');header.lastElementChild.title=date;header.lastElementChild.setAttribute('aria-label',date);}
    const groups=new Map();
    const search = byId('matrix-search').value.trim().toLocaleLowerCase('ru');
    for(const employee of employeesData){
        if (!matchesEmployeeSearch(employee,search,[employee.full_name,employee.position,employee.personnel_number])) continue;
        const home=employee.main_restaurant_key||'';
        const keys=new Set([home]);
        for(const date of dates){const cell=employee.data_by_date?.[date];if(cell?.rk)keys.add(cell.rk);if(cell?.edit?.restaurant)keys.add(cell.edit.restaurant);for(const key of Object.keys(employee.imported_by_date?.[date]||{}))keys.add(key);}
        for(const key of keys){
            if(!territoryMatches(key,'matrix-territory')||(restaurantFilter.value&&key!==restaurantFilter.value))continue;
            if(key&&!restaurantNames.has(key))continue;
            if(!groups.has(key))groups.set(key,[]);
            groups.get(key).push(employee);
        }
    }
    matrixRestaurantTotals=new Map();
    for(const [key,employees] of groups){
        let total=0;
        for(const employee of employees){
            const row=table.insertRow(),name=row.insertCell();name.className='employee-col';row.className='employee-row';
            const fullName=document.createElement('span');fullName.className='employee-name';fullName.textContent=employee.full_name;
            const position=document.createElement('span');position.className='employee-position';position.textContent=[employee.personnel_number?'№ '+employee.personnel_number:'',employee.position,restaurantNames.get(key)].filter(Boolean).join(' · ');name.append(fullName,position);
            const totalCell=row.insertCell();totalCell.className='hours-total';
            let hours=0;
            for(const date of dates){
                const legacy=employee.data_by_date?.[date]||{};
                const imports=employee.imported_by_date?.[date]||{};
                const cell=imports[key]||(Object.keys(imports).length?{}:legacy);
                if(Object.keys(imports).length&&!imports[key]){row.insertCell().textContent='—';continue;}
                const actual=cell.rk||cell.edit?.restaurant||employee.main_restaurant_key||'';
                const td=row.insertCell();
                if(actual!==key){td.textContent='—';continue;}
                const button=document.createElement('button');button.type='button';button.className='cell-button';
                button.textContent=({vacation:'О',sick:'Б',absent:'Н'})[cell.s]??(cell.imported?`${Math.floor(cell.minutes/60)}:${String(cell.minutes%60).padStart(2,'0')}`:(cell.h||'·'));
                if(cell.s&&cell.s!=='work')button.classList.add('has-status');else if((cell.imported?Number(cell.minutes):Number(cell.h))>0)button.classList.add('has-hours');
                button.setAttribute('aria-label',employee.full_name+' '+date+' '+button.textContent);
                if(cell.edit){
                    button.classList.add('is-edited');
                    button.title = editDescription(cell.edit);
                    button.setAttribute('aria-label',button.getAttribute('aria-label') + ' · Изменено');
                }
                if(cell.imported){button.disabled=true;button.title='Из отчёта iiko';}else button.addEventListener('click',()=>openEditor(employee,cell,date));td.append(button);
                if(cell.s==='work')hours+=cell.imported?cell.minutes:Math.round((Number(cell.h)||0)*60);
            }
            totalCell.textContent=`${Math.floor(hours/60)}:${String(hours%60).padStart(2,'0')}`;total+=hours;
        }
        matrixRestaurantTotals.set(key,total);
    }
    scroll.hidden=!table.rows.length;
    byId('matrix-empty').hidden=!!table.rows.length;
    renderMatrixRestaurantSummary();
    scroll.scrollLeft=left;scroll.scrollTop=top;
}
function renderMatrixRestaurantSummary(){
    const node=byId('matrix-restaurant-summary');node.replaceChildren();
    for(const [key,minutes] of matrixRestaurantTotals){
        const item=matrixApprovalMonth===dateInput.value.slice(0,7)?matrixApprovalRows.find(r=>r.key===key):null;
        const badge=document.createElement('span');badge.className='badge '+({approved:'ok',pending:'warn',returned:'err'}[item?.status]||'info');
        badge.textContent=(restaurantNames.get(key)||'Без ресторана')+' · '+accrualHours(minutes/60)+(item?' · '+(approvalLabels[item.status]||item.status):' · Статус недоступен');
        node.append(badge);
    }
}
async function loadMatrixApprovalStatuses(){
    const version=++matrixApprovalVersion,session=sessionRevision,month=dateInput.value.slice(0,7);
    matrixApprovalRows=[];matrixApprovalMonth='';renderMatrixRestaurantSummary();
    if(!token||!month||byId('timesheet-panel').hidden)return;
    try{
        const data=await api('/api/timesheet/approval/overview?'+new URLSearchParams({month:month+'-01'}),{method:'GET'});
        if(version!==matrixApprovalVersion||session!==sessionRevision||month!==dateInput.value.slice(0,7)||!token||byId('timesheet-panel').hidden)return;
        matrixApprovalRows=data.restaurants||[];matrixApprovalMonth=month;renderMatrixRestaurantSummary();
    }catch(error){/* Calendar is usable without approval overview. */}
}
function renderHomeOverview(dates,employees) {
    const byRestaurant = new Map([...restaurantNames.keys()].map(key=>[key,0]));
    const count = minutes => (minutes / 60).toLocaleString('ru-RU',{maximumFractionDigits:2}) + ' ч';
    const add = (key,cell) => {
        if (cell.s !== 'work') return;
        const n = cell.imported ? cell.minutes : Math.round((Number(cell.h) || 0) * 60);
        if (n > 0) byRestaurant.set(key,(byRestaurant.get(key) || 0) + n);
    };
    for (const employee of employees) for (const day of dates) {
        const imports = Object.entries(employee.imported_by_date?.[day] || {});
        if (imports.length) imports.forEach(([key,cell]) => add(key,cell));
        else {
            const cell = employee.data_by_date?.[day];
            if (cell) add(cell.rk || employee.main_restaurant_key || '',cell);
        }
    }
    const minutes = [...byRestaurant.values()];
    byId('home-employees').textContent = employees.length;
    byId('home-restaurants').textContent = restaurantNames.size;
    byId('home-hours').textContent = count(minutes.reduce((a,b) => a + b,0));
    byId('home-period').textContent = byId('period-title').textContent;
    byId('home-hours-label').textContent = period.value === 'month' ? 'Часы за месяц табеля' : 'Часы за неделю табеля';
    const chart = byId('home-chart');
    chart.replaceChildren();
    if (!minutes.length) chart.textContent = 'Нет рабочих часов за период';
    for (const [key,value] of byRestaurant) {
        const row = document.createElement('div');
        row.className = 'chart-row';
        const name = document.createElement('button');
        name.type = 'button';
        name.textContent = restaurantNames.get(key) || 'Без ресторана';
        name.onclick = () => {
            byId('matrix-territory').value='';
            refreshTerritoryRestaurants('matrix-territory','restaurant-filter');
            restaurantFilter.value = restaurantNames.has(key) ? key : '';
            renderMatrix();
            showPage(1);
        };
        const meter = document.createElement('div');
        meter.className = 'meter';
        const maximum = Math.max(1,...minutes);
        const percent = Math.max(0, Math.min(100, Math.round(value / maximum * 100)));
        meter.setAttribute('role','progressbar');
        meter.setAttribute('aria-label',name.textContent);
        meter.setAttribute('aria-valuemin','0');
        meter.setAttribute('aria-valuemax',String(maximum));
        meter.setAttribute('aria-valuenow',String(value));
        const fill = document.createElement('i');
        fill.style.background = '#538c75';
        fill.style.width = percent + '%';
        meter.append(fill);
        const total = document.createElement('strong');
        total.textContent = count(value);
        row.append(name,meter,total);
        chart.append(row);
    }
}

async function loadDay(){
    const version=++loadVersion;
    if(!dateInput.value)return;
    const dates=periodDates();
    byId('matrix-month').value=dateInput.value.slice(0,7);
    byId('matrix-day-field').hidden=period.value!=='week';
    const formatDate=d=>d.split('-').reverse().join('.');
    byId('period-title').textContent=period.value==='month'?new Date(dates[0]+'T12:00:00Z').toLocaleDateString('ru-RU',{month:'long',year:'numeric',timeZone:'UTC'}):formatDate(dates[0])+' — '+formatDate(dates[dates.length-1]);
    statusLine.textContent='Загрузка…';
    try{
        const {employees}=await api('/api/timesheet/matrix',{body:JSON.stringify({date_from:dates[0],date_to:dates[dates.length-1],period:period.value,include_edits:true})});
        if(version!==loadVersion)return;
        employeesData=employees;loadedRange=dates;renderMatrix();renderHomeOverview(dates,employees);
        if(!byId('timesheet-panel').hidden)loadMatrixApprovalStatuses();
        statusLine.textContent=employees.length?'':'Нет доступных сотрудников';
    }catch(error){if(version===loadVersion){table.replaceChildren();loadedRange=null;statusLine.textContent=error.message;}}
}
dateInput.addEventListener('change',loadDay);
byId('matrix-month').addEventListener('change',()=>{if(byId('matrix-month').value){dateInput.value=byId('matrix-month').value+'-01';loadDay();}});
byId('matrix-history-link').addEventListener('click',()=>byId('matrix-approval-link').click());
period.addEventListener('change',loadDay);
restaurantFilter.addEventListener('change',renderMatrix);
byId('matrix-territory').addEventListener('change',()=>{refreshTerritoryRestaurants('matrix-territory','restaurant-filter');renderMatrix();});
byId('matrix-search').addEventListener('input',renderMatrix);
function shiftPeriod(delta){
    const d=new Date(dateInput.value+'T12:00:00Z');
    if(period.value==='week')d.setUTCDate(d.getUTCDate()+delta*7);
    else{d.setUTCDate(1);d.setUTCMonth(d.getUTCMonth()+delta);}
    dateInput.value=iso(d);loadDay();
}
byId('prev').addEventListener('click',()=>shiftPeriod(-1));
byId('next').addEventListener('click',()=>shiftPeriod(1));
byId('cancel').addEventListener('click', () => editor.close());
editForm.addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.submitter;
    if (!editForm.elements.reason.value.trim()) {
        byId('edit-status').textContent = 'Укажите причину изменения';
        return;
    }
    button.disabled = true;
    try {
        const values = Object.fromEntries(new FormData(editForm));
        await api('/api/timesheet/save_cell', {
            body: JSON.stringify({ ...values, user_id: selected.employee.user_id, work_date: selected.date })
        });
        editor.close();
        await loadDay();
    } catch (error) {
        byId('edit-status').textContent = error.message;
    } finally {
        button.disabled = false;
    }
});

let historyVersion = 0, attendanceHistoryReady=false;
let deletingAttendance = false;
async function deleteAttendance(record, button) {
    if (deletingAttendance || !token) return;
    const restaurant = restaurantNames.get(record.restaurant_key) || record.restaurant_key;
    if (!window.confirm('Удалить отчёт №' + record.id + '?\nРесторан: ' + restaurant +
        '\nПериод: ' + record.date_from + ' — ' + record.date_to +
        '\nБудут удалены только записи этого отчёта для указанного ресторана. Недельный и месячный табели обновятся. Расчёт начислений может измениться.')) return;
    deletingAttendance = true;
    button.disabled = true;
    const status = byId('attendance-history-status');
    status.textContent = 'Удаление отчёта…';
    try {
        await api('/api/timesheet/import_attendance/delete', {
            body: JSON.stringify({import_id: record.id, restaurant_key: record.restaurant_key})
        });
        await loadAttendanceHistory();
        await loadDay();
    } catch (error) {
        status.textContent = error.message + ' Обновите историю перед повторной попыткой.';
    } finally {
        deletingAttendance = false;
        button.disabled = false;
    }
}
let archiveVersion = 0;
async function loadPartialReports() {
    const version = ++archiveVersion;
    const panel = byId('partial-report-list');
    panel.textContent='Загрузка архива…';
    try {
        const result = await api('/api/timesheet/import_attendance/partial_reports', {method:'GET'});
        if (version !== archiveVersion || !token) return;
        panel.replaceChildren();
        for (const report of result.records) {
            const item=document.createElement('article'),head=document.createElement('div'),identity=document.createElement('div'),title=document.createElement('h3'),date=document.createElement('small'),badge=document.createElement('span');
            item.className='archive-card';head.className='panelhead';
            title.textContent='Отчёт №'+report.id;date.className='muted';date.textContent=attendanceHistoryDate(report.created_at);
            badge.className='badge '+(report.resolved_at?'ok':'warn');badge.textContent=report.resolved_at?'Обработан':'Ошибок: '+report.diagnostics.error_count;
            identity.append(title,date);head.append(identity,badge);
            const status=document.createElement('p');status.setAttribute('role','status');
            status.textContent=report.resolved_at?'Обработан '+attendanceHistoryDate(report.resolved_at):(report.diagnostics.errors||[]).join(' · ');
            item.append(head,status);
            const matching=document.createElement('div'),actions=document.createElement('div');
            matching.className='actions';actions.className='actions';item.append(matching,actions);
            const showMatching = sources => {
                matching.replaceChildren();
                for (const [kind, values] of Object.entries(sources || {})) {
                    for (const source of values) {
                        const button = document.createElement('button');
                        button.type = 'button';
                        button.textContent = (kind === 'employees' ? 'Сопоставить сотрудника ' : 'Сопоставить ресторан ') + source;
                        button.onclick = () => openRegistryEntry(kind, source);
                        matching.append(button);
                    }
                }
            };
            if(!report.resolved_at)showMatching(report.diagnostics.matching);
            const base = '/api/timesheet/import_attendance/partial_reports/' + report.id;
            const action = (label, fn) => {
                const button = document.createElement('button');
                button.type = 'button';
                button.textContent = label;
                button.addEventListener('click', async () => {
                    button.disabled = true;
                    try { await fn(); } catch (error) { status.textContent = error.message; }
                    finally { button.disabled = button.dataset.requiresPreview==='true'; }
                });
                actions.append(button);
                return button;
            };
            action('Скачать Excel', async () => {
                const blob = await api(base + '/file', {method:'GET', binary:true});
                const url = URL.createObjectURL(blob);
                const link = document.createElement('a');
                link.href = url; link.download = 'attendance-' + report.id + '.xlsx';
                link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
            });
            if (!report.resolved_at) {
                let ready=false,busy=false;
                const save=action('Сохранить исправленные часы',async()=>{
                    if(!ready||busy||version!==archiveVersion)return;
                    ready=false;busy=true;preview.disabled=true;
                    try{
                        const data=await api(base+'/stage');
                        if(version!==archiveVersion)return;
                        status.textContent=data.ok?'Сохранено: '+data.success_count:(data.errors||[]).join(' · ');
                        if(data.ok){await loadPartialReports();await loadDay();}
                    }finally{busy=false;preview.disabled=false;}
                });
                save.disabled=true;save.dataset.requiresPreview='true';
                const preview=action('Повторная проверка',async()=>{
                    if(busy||version!==archiveVersion)return;
                    ready=false;busy=true;save.disabled=true;
                    try{
                        const data=await api(base+'/preview');
                        if(version!==archiveVersion)return;
                        status.textContent=data.ok?'Проверка пройдена':(data.errors||[]).join(' · ');
                        showMatching(data.matching);
                        ready=!!(data.ok||(data.partial_allowed&&data.records?.length));
                    }finally{busy=false;save.disabled=!ready;}
                });

            }
            panel.append(item);
        }
        if (!result.records.length) panel.textContent = 'Нет отчётов с ошибками';
    } catch (error) { if (version === archiveVersion) panel.textContent = error.message; }
}
const partialPanel = document.createElement('details');
const partialTitle = document.createElement('summary');
partialTitle.textContent = 'Отчёты с ошибками';
const partialList = document.createElement('div');
partialList.id = 'partial-report-list';
partialPanel.append(partialTitle, partialList);
byId('attendance-history-status').before(partialPanel);
partialPanel.hidden = true;
partialPanel.addEventListener('toggle', () => {
    if (partialPanel.open && !partialPanel.hidden) loadPartialReports();
    else {
        archiveVersion++;
        partialList.replaceChildren();
    }
});

function clearAttendanceReportDetail(){
    const dialog=byId('attendance-report-detail');if(dialog.open)dialog.close();
    byId('attendance-report-title').textContent='';byId('attendance-report-fields').replaceChildren();
}
function attendanceHistoryDate(value){
    const text=String(value??'');
    return text.replace(/^(\d{4})-(\d{2})-(\d{2})/,'$3.$2.$1').replace('T',' ');
}
function attendanceHistoryPeriod(record){
    const from=attendanceHistoryDate(record.date_from),to=attendanceHistoryDate(record.date_to);
    return from===to?from:from+' — '+to;
}
function showAttendanceReportDetail(record){
    if(!token)return;
    const node=byId('attendance-report-fields');node.replaceChildren();
    byId('attendance-report-title').textContent='Отчёт №'+record.id;
    for(const [label,value] of [['Загружен',attendanceHistoryDate(record.created_at)],['Ресторан',restaurantNames.get(record.restaurant_key)||record.restaurant_key],['Период',attendanceHistoryPeriod(record)],['Записей',record.record_count],['Отработано',Math.floor(Number(record.total_minutes)/60)+' ч '+(Number(record.total_minutes)%60)+' мин']]){
        const block=document.createElement('div'),dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent=value??'—';block.append(dt,dd);node.append(block);
    }
    byId('attendance-report-detail').showModal();
}
async function loadAttendanceHistory() {
    attendanceHistoryReady=false;clearAttendanceReportDetail();byId('attendance-history-empty').hidden=true;byId('attendance-history-table').hidden=true;
    const version = ++historyVersion;
    const status = byId('attendance-history-status');
    const rows = byId('attendance-history-rows');
    rows.replaceChildren();
    byId('attendance-history-filter-status').hidden=true;
    byId('upload-recent').textContent = 'Загрузка истории…';
    status.textContent = 'Загрузка истории…';
    try {
        const result = await api('/api/timesheet/import_attendance/history', {method: 'GET'});
        if (version !== historyVersion) return;
        const fragment = document.createDocumentFragment();
        for (const record of result.records) {
            const row = document.createElement('tr');
            const minutes = Number(record.total_minutes);
            row.dataset.restaurant=record.restaurant_key;row.dataset.from=record.date_from;row.dataset.to=record.date_to;
            const values = ['№' + record.id, record.created_at,
                restaurantNames.get(record.restaurant_key) || record.restaurant_key,
                record.date_from + ' — ' + record.date_to, record.record_count,
                Math.floor(minutes / 60) + ' ч ' + (minutes % 60) + ' мин'];
            row.dataset.search=values.join(' ');
            values[1]=attendanceHistoryDate(record.created_at);
            values[3]=attendanceHistoryPeriod(record);
            for (const [index,value] of values.entries()) {
                const cell = document.createElement('td');
                cell.textContent = value;
                if(index===4||index===5)cell.classList.add('numeric');
                row.append(cell);
            }
            const actions = document.createElement('td');
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.textContent = 'Удалить';
            remove.setAttribute('aria-label', 'Удалить отчёт №' + record.id + ' — ' + (restaurantNames.get(record.restaurant_key) || record.restaurant_key));
            remove.addEventListener('click', () => deleteAttendance(record, remove));
            const detail=document.createElement('button');detail.type='button';detail.textContent='Подробнее';detail.onclick=()=>showAttendanceReportDetail(record);actions.append(detail,remove);
            row.append(actions);
            fragment.append(row);
        }
        rows.replaceChildren(fragment);
        const picker=byId('attendance-history-restaurant'),previous=picker.value;
        picker.replaceChildren(new Option('Все рестораны',''),...[...new Set(result.records.map(r=>r.restaurant_key))].map(key=>new Option(restaurantNames.get(key)||key,key)));
        if([...picker.options].some(o=>o.value===previous))picker.value=previous;
        attendanceHistoryReady=true;filterAttendanceHistory();
        const recent = byId('upload-recent');
        recent.replaceChildren();
        for (const record of result.records.slice(0,2)) {
            const row = document.createElement('div'), name = document.createElement('strong'), details = document.createElement('small');
            row.className = 'row';
            name.textContent = 'Отчёт №'+record.id;
            details.textContent = [restaurantNames.get(record.restaurant_key)||record.restaurant_key,record.date_from+' — '+record.date_to].join(' · ');
            const info=document.createElement('div');info.className='file-name';info.append(name,details);
            const open=document.createElement('button');open.type='button';open.className='quiet';open.textContent='Открыть';open.setAttribute('aria-label','Открыть отчёт №'+record.id+' — '+(restaurantNames.get(record.restaurant_key)||record.restaurant_key));open.onclick=()=>showAttendanceReportDetail(record);
            row.append(info,open);
            recent.append(row);
        }
        if (!recent.children.length) recent.textContent = 'Отчётов пока нет';
        status.textContent = result.records.length ? 'Последние записи: ' + result.records.length : 'Нет загруженных отчётов';
    } catch (error) {
        if (version === historyVersion) {
            status.textContent = error.message;
            byId('upload-recent').textContent = 'История недоступна';
        }
    }
}
function filterAttendanceHistory(){
    if(!attendanceHistoryReady)return;
    const search=byId('attendance-history-search').value.trim().toLocaleLowerCase('ru').replace(/^№\s*/,'');
    const restaurant=byId('attendance-history-restaurant').value,month=byId('attendance-history-month').value;
    const rows=[...byId('attendance-history-rows').rows];
    let visible=0;
    for(const row of rows){
        row.hidden=!!(restaurant&&row.dataset.restaurant!==restaurant)||!!(month&&(row.dataset.from.slice(0,7)>month||row.dataset.to.slice(0,7)<month))||![row.dataset.search,row.textContent].join(' ').toLocaleLowerCase('ru').includes(search);
        if(!row.hidden)visible++;
    }
    const message=byId('attendance-history-filter-status');
    byId('attendance-history-table').hidden=!visible;byId('attendance-history-empty').hidden=!!visible;
    message.hidden=!rows.length||(!search&&!restaurant&&!month);
    message.textContent=visible?'Найдено: '+visible+' из '+rows.length:'Нет отчётов по выбранным условиям';
}
byId('attendance-history-search').addEventListener('input',filterAttendanceHistory);
byId('attendance-history-restaurant').addEventListener('change',filterAttendanceHistory);
byId('attendance-history-month').addEventListener('change',filterAttendanceHistory);
byId('refresh-attendance-history').addEventListener('click', loadAttendanceHistory);
async function renderAttendanceMatching(matching) {
    const fields = byId('matching-fields');
    fields.replaceChildren();
    const panel = byId('attendance-matching');
    panel.hidden = !matching || !(matching.employees.length || matching.restaurants.length);
    if (panel.hidden) return;
    const version = previewVersion;
    fields.textContent = 'Загрузка справочников…';
    let directory;
    try {
        directory = await api('/api/timesheet/matching',{method:'GET'});
    } catch (error) {
        if (version === previewVersion) fields.textContent = error.message;
        return;
    }
    if (version !== previewVersion) return;
    fields.replaceChildren();
    for (const [kind,sources] of Object.entries(matching)) {
        for (const source of sources) {
            const employee = kind === 'employees';
            const item = document.createElement('div');
            item.className = 'matching-choice';
            const label = document.createElement('label');
            label.textContent = (employee ? 'Табельный номер ' : 'Ресторан ') + source;
            const select = document.createElement('select');
            select.add(new Option(employee ? 'Выберите сотрудника' : 'Выберите ресторан',''));
            for (const target of directory[kind]) {
                const name = employee ? [target.full_name,target.personnel_number].filter(Boolean).join(' · ') : target.name;
                select.add(new Option(name + ' (' + target.id + ')', target.id));
            }
            if(workspaceSettings?.suggestions===true){
                const normalize=value=>String(value??'').trim().toLocaleLowerCase('ru').replace(/ё/g,'е').replace(/\s+/g,' ');
                const number=value=>normalize(value).replace(/^0+(?=\d)/,'');
                const candidates=directory[kind].filter(target=>employee?number(target.personnel_number)===number(source):
                    normalize(source).length>=3&&(normalize(target.name).includes(normalize(source))||normalize(source).includes(normalize(target.name))));
                if(candidates.length){
                    const hint=document.createElement('p');hint.className='sub';
                    hint.textContent='Возможные соответствия: '+candidates.slice(0,5).map(t=>employee?t.full_name:t.name).join(' · ');
                    item.append(hint);
                }
            }
            const save = document.createElement('button');
            save.type = 'button';
            save.textContent = 'Сохранить сопоставление';
            save.disabled = true;
            const status = document.createElement('p');
            status.setAttribute('role','status');
            select.addEventListener('change', () => {
                save.disabled = !select.value;
                status.textContent = '';
            });
            save.addEventListener('click',async () => {
                const session = token;
                save.disabled = select.disabled = true;
                try {
                    await api('/api/timesheet/matching',{body:JSON.stringify({kind,source,target:select.value})});
                    if (session !== token || version !== previewVersion) return;
                    clearAttendancePreview();
                    byId('import-form').requestSubmit(byId('import-form').querySelector('button[type=submit]'));
                } catch (error) {
                    if (session === token && version === previewVersion) status.textContent = source + ' · ' + error.message;
                } finally {
                    select.disabled = false;
                    save.disabled = !select.value;
                }
            });
            label.append(select);
            item.append(label,save,status);
            fields.append(item);
        }
    }
}
let previewVersion = 0;
let verifiedAttendance = null;
let stagingAttendance = false;
function clearAttendancePreview() {
    previewVersion++;
    verifiedAttendance = null;
    renderAttendanceMatching(null);
    byId('confirm-attendance').disabled = true;
    byId('attendance-preview').hidden = true;
    byId('preview-rows').replaceChildren();
    byId('preview-summary').textContent = '';
    byId('preview-metrics').replaceChildren();
    byId('upload-status').textContent = '';
    attendanceStep(0);
}
function attendanceStep(index) {
    const busy = index === 1 || index === 3;
    byId('upload-processing').hidden = !busy;
    byId('upload-processing-title').textContent = index === 1 ? 'Анализ Excel' : 'Сохранение отчёта';
    byId('import-form').hidden = busy || index === 4;
    byId('upload-result-actions').hidden = index !== 4;
    byId('attendance-preview').hidden = index !== 2 || !byId('preview-metrics').children.length;
    byId('attendance-matching').hidden = index !== 2 || !byId('matching-fields').hasChildNodes();
    byId('upload-notice').hidden = index === 0 || busy;
    byId('upload-card-title').textContent = ({2:'Предварительная проверка',4:'Результат загрузки'})[index] || 'Файл отчёта';
    byId('attendance-steps').querySelectorAll('li').forEach((item, i) => {
        item.classList.toggle('done',i < index);
        if (i === index) item.setAttribute('aria-current','step');
        else item.removeAttribute('aria-current');
    });
}
const attendanceDrop = byId('attendance-drop');
const attendanceFile = byId('import-form').elements.file;
function showAttendanceFile() {
    const file = attendanceFile.files[0];
    byId('upload-pick').textContent = file ? 'Заменить файл' : 'Выбрать файл';
    byId('upload-verify').hidden = !file;
    byId('attendance-file-name').textContent = file ? file.name + ' · ' + Math.max(1,Math.ceil(file.size / 1024)) + ' КБ' : '';
}
byId('upload-pick').addEventListener('click',() => attendanceFile.click());
byId('upload-reset').addEventListener('click',() => {
    attendanceFile.value = '';
    showAttendanceFile();
    renderAttendanceMatching(null);
    clearAttendancePreview();
    byId('upload-pick').focus();
});
attendanceFile.addEventListener('change',showAttendanceFile);
attendanceDrop.addEventListener('dragover',event => {
    event.preventDefault();
    if (!attendanceFile.disabled) attendanceDrop.classList.add('over');
});
attendanceDrop.addEventListener('dragleave',() => attendanceDrop.classList.remove('over'));
attendanceDrop.addEventListener('drop',event => {
    event.preventDefault();
    attendanceDrop.classList.remove('over');
    if (attendanceFile.disabled) return;
    const files = event.dataTransfer.files;
    if (files.length !== 1 || !/\.xlsx$/i.test(files[0].name)) {
        byId('upload-notice').hidden = false;
        byId('upload-status').textContent = 'Перетащите один файл Excel (.xlsx)';
        return;
    }
    attendanceFile.files = files;
    attendanceFile.dispatchEvent(new Event('change',{bubbles:true}));
});

byId('import-form').addEventListener('change', () => {
    renderAttendanceMatching(null);
    clearAttendancePreview();
});
byId('import-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (stagingAttendance) return;
    clearAttendancePreview();
    const version = previewVersion;
    const button = event.submitter;
    button.disabled = true;
    byId('upload-status').textContent = 'Проверка файла…';
    attendanceStep(1);
    try {
        const data = new FormData(event.currentTarget);
        const params = new URLSearchParams({restaurant_key: data.get('restaurant_key')});
        data.delete('restaurant_key');
        const result = await api('/api/timesheet/import_attendance/preview?' + params, {body: data});
        if (version !== previewVersion) return;
        renderAttendanceMatching(result.matching);
        const records = result.records;
        byId("confirm-attendance").textContent = result.partial_allowed ? "Сохранить отчёт с ошибками" : "Сохранить проверенный отчёт";
        if (result.partial_allowed || (result.ok && records.length)) {
            if (!result.ok) params.set("partial", "1");
            verifiedAttendance = {data, params, version};
            byId('confirm-attendance').disabled = false;
        }
        const duration = n => Math.floor(n / 60) + ' ч ' + (n % 60) + ' мин';
        byId('preview-summary').textContent = [
            'Сотрудников: ' + new Set(records.map(r => r.user_id ?? r.personnel_number)).size,
            'Ресторанов: ' + new Set(records.map(r => r.restaurant_key)).size,
            'Интервалов: ' + records.reduce((n,r) => n + r.shifts.length, 0),
            'Итого: ' + (result.total_minutes === null ? 'не рассчитано' : duration(result.total_minutes))
        ].join(' · ');
        const metrics = [
            ['Сотрудники',new Set(records.map(r => r.user_id ?? r.personnel_number)).size],
            ['Рестораны',new Set(records.map(r => r.restaurant_key)).size],
            ['Смены',records.reduce((n,r) => n + r.shifts.length,0)],
            ['Рабочие часы',result.total_minutes == null ? '—' : duration(result.total_minutes)],
            ['Ошибки',result.error_count ?? result.errors.length]
        ];
        for (const [label,value] of metrics) {
            const tile = document.createElement('div'), figure = document.createElement('strong'), caption = document.createElement('small');
            tile.className = 'stat';
            figure.textContent = value;
            caption.textContent = label;
            tile.append(figure,caption);
            byId('preview-metrics').append(tile);
        }
        const fragment = document.createDocumentFragment();
        for (const record of records) {
            const row = document.createElement('tr');
            for (const value of [record.personnel_number, record.date, restaurantNames.get(record.restaurant_key) || record.restaurant_key,
                record.shifts.join(', ') || labels[record.status] || record.status, duration(record.minutes)]) {
                const cell = document.createElement('td');
                cell.textContent = value;
                row.append(cell);
            }
            fragment.append(row);
        }
        byId('preview-rows').replaceChildren(fragment);
        byId('attendance-preview').hidden = false;
        attendanceStep(2);
        byId('upload-status').textContent = [result.ok ? 'Проверка завершена. Данные не сохранены.' : 'Ошибок: ' + result.error_count, ...result.errors].join('\n');
    } catch (error) {
        if (version === previewVersion) { attendanceStep(2); byId('upload-status').textContent = error.message; }
    } finally {
        button.disabled = false;
    }
});

byId('confirm-attendance').addEventListener('click', async () => {
    const verified = verifiedAttendance;
    if (!verified || stagingAttendance || verified.version !== previewVersion) return;
    stagingAttendance = true;
    verifiedAttendance = null;
    const form = byId('import-form');
    const controls = [...form.querySelectorAll('input, select, button')];
    const previous = controls.map(control => control.disabled);
    controls.forEach(control => control.disabled = true);
    byId('confirm-attendance').disabled = true;
    byId('upload-status').textContent = 'Сохранение отчёта…';
    attendanceStep(3);
    try {
        const result = await api('/api/timesheet/import_attendance/stage?' + verified.params, {body: verified.data});
        if (verified.version !== previewVersion) return;
        byId('upload-status').textContent = result.ok
            ? (result.partial ? 'Отчёт с ошибками №' + result.report_id + ' сохранён. Корректных записей: ' + result.success_count + '. Ошибок: ' + result.error_count : 'Отчёт №' + result.import_id + ' сохранён. Записей: ' + result.success_count) + '. Начисления после утверждения HR.'
            : (result.errors || ['Отчёт не сохранён']).join('\n');
        attendanceStep(result.ok ? 4 : 2);
        if (result.ok) {
            byId('attendance-preview').hidden = true;
            renderAttendanceMatching(null);
            loadAttendanceHistory();
            loadDay();
        }
    } catch (error) {
        if (verified.version === previewVersion) {
            attendanceStep(2);
            byId('upload-status').textContent = error.message + ' Проверьте историю загрузок перед повторной отправкой.';
        }
    } finally {
        stagingAttendance = false;
        controls.forEach((control, i) => control.disabled = previous[i]);
    }
});

byId('export').addEventListener('click', async () => {
    if (!dateInput.reportValidity()) return;
    try {
        const dates=periodDates();
        const params = new URLSearchParams({ date_from: dates[0], date_to: dates[dates.length-1], format:'matrix',
            restaurant:restaurantFilter.value, search:byId('matrix-search').value, territory:byId('matrix-territory').value });
        const file = await api('/api/timesheet/export_excel?' + params, { method: 'GET', binary: true });
        const url = URL.createObjectURL(file);
        const link = document.createElement('a');
        link.href = url;
        link.download = 'timesheet-' + dateInput.value + '.xlsx';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
        statusLine.textContent = error.message;
    }
});

const today = new Date();
dateInput.value = [today.getFullYear(), String(today.getMonth() + 1).padStart(2, '0'),
    String(today.getDate()).padStart(2, '0')].join('-');
for (const [key, label] of Object.entries(labels)) editForm.elements.status.add(new Option(label, key));
function clearSession(){
    byId('mobileMenu').setAttribute('aria-expanded','false');
    sessionRevision++;
    resetWorkspaceSettings();
    resetReportCenter();
    matrixApprovalVersion++;matrixApprovalRows=[];matrixApprovalMonth='';matrixRestaurantTotals.clear();byId('matrix-restaurant-summary').replaceChildren();
    resetStaff();
    byId('staff-search').value='';
    byId('staff-restaurant').replaceChildren(new Option('Все рестораны',''));
    byId('matrix-search').value='';
    restaurantNames=new Map();
    initTerritories([]);
    resetApproval();
    byId('home-finance').hidden = true;
    resetPayments();
    kolVersion++;
    kolReportVersion++;
    kolPayoutVersion++;
    nextKolPayout = null;
    byId('kol-payouts-rows').replaceChildren();
    byId('kol-payouts').hidden = true;
    byId('kol-payouts-next').hidden = true;
    byId('kol-attribution-form').reset();
    byId('kol-result').replaceChildren();
    byId('kol-status').textContent = '';
    byId('kol-settings-status').textContent = '';
    byId('kol-plan-result').replaceChildren();
    homeMonthVersion++;
    for (const id of ['home-employees','home-restaurants','home-hours','home-review','home-approved','home-total','home-paid','home-debt','home-available']) byId(id).textContent = '—';
    for (const id of ['home-review-card','home-approved-card']) byId(id).hidden = true;
    byId('home-month-label').textContent = '';
    byId('home-approval-queue').textContent = 'Статусы за месяц';
    resetHomeQueue();
    byId('home-chart').replaceChildren();
    byId('home-period').textContent = '';
    byId('import-form').reset();
    showAttendanceFile();
    resetMatchingRegistry();
    resetRates();
    resetRounding();
    historyVersion++;attendanceHistoryReady=false;
    byId('attendance-history-search').value='';byId('attendance-history-month').value='';clearAttendanceReportDetail();byId('attendance-history-empty').hidden=true;
    byId('attendance-history-restaurant').replaceChildren(new Option('Все рестораны',''));
    byId('attendance-history-filter-status').hidden=true;
    byId('attendance-history-filter-status').textContent='';
    byId('attendance-history-rows').replaceChildren();
    byId('upload-recent').replaceChildren();
    byId('attendance-history-status').textContent = '';
    clearAttendancePreview();
    if (!portalTimesheet) sessionStorage.removeItem('wokker_timesheet_token');
    resetMonthlyAccruals();
    token=null;accrualVersion++;accrualRows=[];accrualReady=false;byId('accruals-summary').hidden=true;for(const id of ['accruals-hours','accruals-count','accruals-amount'])byId(id).textContent='—';byId('accruals-rows').replaceChildren();byId('accruals-total').textContent='';byId('accruals-status').textContent='';loadVersion++;employeesData=[];loadedRange=null;table.replaceChildren();
    if(editor.open)editor.close();
    byId('attendance-shell').hidden=true;
    document.querySelector('aside').hidden=true;
    document.querySelector('main').hidden=true;
    byId('login-panel').hidden=portalTimesheet;
}
async function startTimesheet(){
    if(!token){clearSession();return;}
    const revision=sessionRevision;
    try {
        const {restaurants}=await api('/api/timesheet/restaurants');
        restaurantFilter.replaceChildren(new Option('Все рестораны',''));
        byId('edit-restaurant').replaceChildren();
        byId('import-restaurant').replaceChildren();
        restaurantNames=new Map(restaurants.map(r=>[r.key,r.name]));
        initTerritories(restaurants);
        fillRestaurants(byId('edit-restaurant'),restaurants);
        fillRestaurants(byId('import-restaurant'),restaurants);
        byId('login-panel').hidden=true;
        byId('attendance-shell').hidden=false;
        document.querySelector('aside').hidden=false;
        document.querySelector('main').hidden=false;
        await loadWorkspaceSettings(true);
        if(!token||revision!==sessionRevision)return;
        await loadDay();
        if (token && revision===sessionRevision) loadHomeMonth();
    }catch(error){if(revision===sessionRevision){
        clearSession();
        if (portalTimesheet) {
            byId('portal-timesheet-error').hidden = false;
            byId('portal-timesheet-error-message').textContent = error.message;
        } else byId('login-error').textContent=error.message;
    }}
}
byId('login-form').addEventListener('submit',async event=>{
    event.preventDefault();
    if (portalTimesheet) return;
    const button=event.submitter;button.disabled=true;
    try{
        const response=await fetch('/api/timesheet/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(new FormData(event.currentTarget)))});
        const result=await response.json();
        if(response.status===409&&result.error==='first_login_required'){location.assign('https://wokkeruser.ru/first-login');return;}
        if(!response.ok)throw new Error(result.error||'Ошибка входа');
        sessionRevision++;
        token=result.token;sessionStorage.setItem('wokker_timesheet_token',token);
        byId('login-form').reset();byId('login-error').textContent='';
        await startTimesheet();
    }catch(error){byId('login-error').textContent=error.message;}finally{button.disabled=false;}
});
byId('logout').addEventListener('click',async()=>{
    if (portalTimesheet) {
        const button = byId('logout');
        button.disabled = true;
        try {
            const response = await fetch('/api/portal/logout', {
                method: 'POST', credentials: 'same-origin', cache: 'no-store'
            });
            if (!response.ok) throw new Error();
            clearSession();
            location.replace('/');
        } catch {
            statusLine.textContent = 'Не удалось выйти. Попробуйте ещё раз.';
        } finally { button.disabled = false; }
        return;
    }
    try{await api('/api/timesheet/logout');}finally{clearSession();location.reload();}
});
if (portalTimesheet) {
    byId('portal-timesheet-home').hidden = false;
    window.addEventListener('pagehide', () => {
        sessionRevision++;
        byId('attendance-shell').hidden = true;
    });
    window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
}


let accrualRows = [], accrualVersion = 0, accrualReady = false;
const rub = new Intl.NumberFormat('ru-RU', {style:'currency',currency:'RUB'});
function accrualHours(hours) {
    const minutes = Math.round(Number(hours)*60);
    return Math.floor(minutes/60)+':'+String(minutes%60).padStart(2,'0');
}
function renderAccruals() {
    const restaurant = byId('accruals-restaurant').value;
    const search = byId('accruals-search').value.trim().toLocaleLowerCase('ru');
    const rows = accrualRows.filter(r => (!restaurant || r.restaurant_name===restaurant) &&
        String(r.full_name||'').toLocaleLowerCase('ru').includes(search));
    const sort = byId('accruals-sort').value;
    rows.sort((a,b)=>(sort==='amount'?Number(b.total_salary)-Number(a.total_salary):sort==='hours'?Number(b.total_hours)-Number(a.total_hours):0) || String(a.full_name||'').localeCompare(String(b.full_name||''),'ru'));
    const tbody = byId('accruals-rows');
    tbody.replaceChildren();
    for (const r of rows) {
        const tr = document.createElement('tr');
        for (const value of [r.full_name,r.position,r.restaurant_name,accrualHours(r.total_hours),
            (rub.format(r.rate)+(r.payment_type==='fixed'?' · Оклад':'')),rub.format(r.total_salary)]) {
            const td=document.createElement('td');td.textContent=value??'—';tr.append(td);
        }
        tbody.append(tr);
    }
    const amount = rows.reduce((sum,r)=>sum+paymentCents(Number(r.total_salary).toFixed(2)),0n);
    const minutes = rows.reduce((sum,r)=>sum+Math.round(Number(r.total_hours)*60),0);
    byId('accruals-summary').hidden = !accrualReady;
    byId('accruals-hours').textContent = accrualReady ? accrualHours(minutes/60) : '—';
    byId('accruals-count').textContent = accrualReady ? rows.length : '—';
    byId('accruals-amount').textContent = accrualReady ? formatPaymentCents(amount) : '—';
    byId('accruals-total').textContent = accrualReady ? 'Итого по выборке: '+formatPaymentCents(amount) : '';
    if(accrualReady && !rows.length){const cell=tbody.insertRow().insertCell();cell.colSpan=6;cell.textContent='Начисления не найдены по выбранным условиям';}
}
async function loadAccruals() {
    const version=++accrualVersion;
    accrualRows=[];accrualReady=false;renderAccruals();
    const from=byId('accruals-from').value,to=byId('accruals-to').value;
    if(!from||!to||from>to){byId('accruals-status').textContent='Укажите корректный период';return;}
    byId('accruals-status').textContent='Загрузка…';
    try {
        const result=await api('/api/timesheet/accruals',{body:JSON.stringify({
            date_from:from,date_to:to})});
        if(version!==accrualVersion || !token)return;
        accrualRows=result.report;
        accrualReady=true;
        const select=byId('accruals-restaurant'), previous=select.value;
        select.replaceChildren(new Option('Все рестораны',''));
        for(const name of [...new Set(accrualRows.map(r=>r.restaurant_name).filter(Boolean))].sort())select.add(new Option(name,name));
        if([...select.options].some(o=>o.value===previous))select.value=previous;
        renderAccruals();
        byId('accruals-status').textContent=result.legacy_partial_months?.length
            ? 'Внимание: отчёт неполный. Для исторических табелей выберите полный месяц: '+result.legacy_partial_months.join(', ')
            : (accrualRows.length?'':'Нет данных за период');
    } catch(error) {
        if(version===accrualVersion){accrualRows=[];accrualReady=false;renderAccruals();byId('accruals-status').textContent=error.message;}
    }
}
byId('accruals-form').addEventListener('submit',e=>{e.preventDefault();loadAccruals();});
byId('accruals-search').addEventListener('input',renderAccruals);
byId('accruals-restaurant').addEventListener('change',renderAccruals);
byId('accruals-sort').addEventListener('change',renderAccruals);
for(const id of ['accruals-from','accruals-to'])byId(id).addEventListener('input',()=>{
    accrualVersion++;accrualRows=[];accrualReady=false;renderAccruals();
    byId('accruals-status').textContent='Период изменён. Нажмите «Рассчитать».';
});
function openPeriodAccruals(){
    if(!byId('accruals-from').value){
        const today=new Date();
        const localDate=d=>d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');
        byId('accruals-from').value=localDate(new Date(today.getFullYear(),today.getMonth(),1));
        byId('accruals-to').value=localDate(today);
    }
    loadAccruals();
}

let monthlyAccrualVersion=0, monthlyAccrualRows=[], monthlyAccrualReady=false;
let monthlyHistoryVersion=0;
const monthlyMoney=(row,key)=>paymentCents(row[key]);
const monthlyTotal=row=>monthlyMoney(row,'total_salary')+monthlyMoney(row,'extra');
function updateMonthlyAccrualMonthLabel(){
    const label=byId('monthly-accrual-month-label');
    if(!label)return;
    const value=byId('monthly-accrual-month').value;
    const date=new Date(value+'-01T00:00:00Z');
    label.textContent=value&&Number.isFinite(date.getTime())?new Intl.DateTimeFormat('ru-RU',{month:'long',year:'numeric',timeZone:'UTC'}).format(date):'';
}
function resetMonthlyAccruals(){
    monthlyAccrualVersion++;monthlyAccrualRows=[];monthlyAccrualReady=false;
    byId('monthly-accrual-summary').hidden=true;byId('monthly-accrual-rows').replaceChildren();
    byId('monthly-accrual-table').hidden=true;byId('monthly-accrual-empty').hidden=true;
    byId('monthly-accrual-export').disabled=true;byId('monthly-accrual-status').textContent='';
    byId('monthly-accrual-search').value='';byId('monthly-accrual-month').value='';updateMonthlyAccrualMonthLabel();
    byId('monthly-accrual-metrics').replaceChildren();byId('monthly-accrual-title').textContent='';byId('monthly-accrual-context').textContent='';
    resetMonthlyPaymentHistory();
    if(byId('monthly-accrual-detail').open)byId('monthly-accrual-detail').close();
}
function monthlyStatus(row){
    return row.needs_reconciliation||monthlyMoney(row,'debt')<0n?'Требуется сверка':monthlyMoney(row,'debt')===0n?'Выплачено':monthlyMoney(row,'reserved')>0n?'Есть резерв':'Готово к выплате';
}
function setMonthlyPaymentHistoryMessage(message,empty=false){
    byId('monthly-payment-history-message').classList.toggle('empty',empty);
    byId('monthly-payment-history-icon').hidden=!empty;
    byId('monthly-payment-history-hint').hidden=!empty;
    byId('monthly-payment-history-status').textContent=message;
}
function resetMonthlyPaymentHistory(){
    monthlyHistoryVersion++;
    byId('monthly-payment-history').replaceChildren();
    setMonthlyPaymentHistoryMessage('');
}
byId('monthly-accrual-detail').addEventListener('close',resetMonthlyPaymentHistory);
async function loadMonthlyPaymentHistory(row){
    resetMonthlyPaymentHistory();
    const version=monthlyHistoryVersion,session=sessionRevision;
    const list=byId('monthly-payment-history');
    const current=()=>version===monthlyHistoryVersion&&session===sessionRevision&&!!token&&byId('monthly-accrual-detail').open;
    setMonthlyPaymentHistoryMessage('Загрузка истории…');
    try{
        const params=new URLSearchParams({user_id:String(row.user_id),restaurant:row.restaurant_key,month:row.month_start});
        const data=await api('/api/timesheet/payment-registers/account-history?'+params,{method:'GET'});
        if(!current())return;
        if(!Array.isArray(data.entries))throw Error('История выплат недоступна');
        setMonthlyPaymentHistoryMessage(data.entries.length?'':'Движений по этому счёту пока нет',!data.entries.length);
        for(const entry of data.entries){
            const card=document.createElement('article'),head=document.createElement('div'),title=document.createElement('strong'),badge=document.createElement('span'),amount=document.createElement('p'),meta=document.createElement('p');
            card.className='movement';head.className='row';
            title.textContent=entry.kind==='legacy'?'Историческая выплата №'+entry.id:'Реестр №'+entry.id;
            badge.className='badge '+({confirmed:'ok',reserved:'warn',cancelled:'err'}[entry.state]||'info');
            const dot=document.createElement('i');dot.setAttribute('aria-hidden','true');badge.append(dot,document.createTextNode(({confirmed:'Выплачено',reserved:'В резерве',approved:'Согласовано',cancelled:'Отменено'})[entry.state]||entry.state));
            amount.className='movement-amount';
            amount.textContent=registerDisplayMoney(entry.amount)+(entry.whole_hours==null?'':' · '+entry.whole_hours+' ч');
            meta.className='muted mini';meta.textContent=[entry.company,entry.actual_date?'Факт: '+registerDisplayDate(entry.actual_date):entry.planned_date?'План: '+registerDisplayDate(entry.planned_date):null].filter(Boolean).join(' · ');
            head.append(title,badge);card.append(head,amount,meta);list.append(card);
        }
    }catch(error){if(current()){list.replaceChildren();setMonthlyPaymentHistoryMessage(error.message);}}
}
function monthlyWorkedTime(value){
    const minutes=Number(value);
    if(value==null||value===''||!Number.isSafeInteger(minutes)||minutes<0)return '—';
    const hours=Math.floor(minutes/60),remainder=minutes%60;
    return hours.toLocaleString('ru-RU')+' ч'+(remainder?' '+remainder+' мин':'');
}
function showMonthlyDetail(row){
    byId('monthly-accrual-title').textContent=row.full_name;
    byId('monthly-accrual-context').textContent=[row.personnel_number?'№ '+row.personnel_number:null,'ID '+row.user_id,row.restaurant_name,row.month_start.slice(5,7)+'.'+row.month_start.slice(0,4)].filter(Boolean).join(' · ');
    const items=[['Часы HR',monthlyWorkedTime(row.worked_minutes)],['Ставка за час',registerDisplayMoney(row.rate)],['За часы',formatPaymentCents(monthlyMoney(row,'total_salary'))],['Доплаты',formatPaymentCents(monthlyMoney(row,'extra'))],['Начислено',formatPaymentCents(monthlyTotal(row))],...['paid','reserved','available','debt'].map((key,i)=>[['Выплачено','Зарезервировано','Доступно','Долг'][i],formatPaymentCents(monthlyMoney(row,key))]),['Статус',monthlyStatus(row)]];
    const metrics=byId('monthly-accrual-metrics');metrics.replaceChildren();
    for(const [label,value] of items){const block=document.createElement('div'),dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent=value;if(label!=='Часы HR'&&label!=='Статус'){dd.classList.add('amount');if(value.length>11)dd.classList.add('amount-long');}block.append(dt,dd);metrics.append(block);}
    byId('monthly-accrual-detail').showModal();
    loadMonthlyPaymentHistory(row);
}
function monthlyParams(){
    return new URLSearchParams({month:byId('monthly-accrual-month').value+'-01',territory:byId('monthly-accrual-territory').value,restaurant:byId('monthly-accrual-restaurant').value,search:byId('monthly-accrual-search').value.trim(),sort:byId('monthly-accrual-sort').value});
}
function renderMonthlyAccruals(){
    const body=byId('monthly-accrual-rows');body.replaceChildren();
    for(const r of monthlyAccrualRows){
        const row=fillPaymentRow(body,[r.full_name,r.restaurant_name,r.month_start.slice(5,7)+'.'+r.month_start.slice(0,4),monthlyWorkedTime(r.worked_minutes),registerDisplayMoney(r.rate),formatPaymentCents(monthlyMoney(r,'total_salary')),formatPaymentCents(monthlyMoney(r,'extra')),formatPaymentCents(monthlyTotal(r)),formatPaymentCents(monthlyMoney(r,'paid')),formatPaymentCents(monthlyMoney(r,'debt')),monthlyStatus(r),null]);
        const name=document.createElement('strong');name.textContent=r.full_name;row.cells[0].replaceChildren(name);
        if(r.personnel_number){const number=document.createElement('small');number.textContent='№ '+r.personnel_number;row.cells[0].append(number);}
        if(r.territory_key){const territory=document.createElement('small');territory.textContent=r.territory_key==='unassigned'?'Без территории':'Территория ТУ №'+r.territory_key;row.cells[1].append(territory);}
        for(let i=3;i<=9;i++)row.cells[i].classList.add('numeric');
        const status=monthlyStatus(r),badge=document.createElement('span');
        badge.className='badge '+({'Требуется сверка':'err','Выплачено':'ok','Есть резерв':'warn'}[status]||'info');const dot=document.createElement('i');dot.setAttribute('aria-hidden','true');badge.append(dot,document.createTextNode(status));row.cells[10].replaceChildren(badge);
        const button=document.createElement('button');button.type='button';button.className='quiet';button.innerHTML='<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-5-5 5 5-5 5"/></svg>Подробнее';button.onclick=()=>showMonthlyDetail(r);row.cells[11].replaceChildren(button);
    }
    const sum=key=>monthlyAccrualRows.reduce((n,r)=>n+monthlyMoney(r,key),0n);
    byId('monthly-earned').textContent=formatPaymentCents(sum('total_salary'));
    byId('monthly-extra').textContent=formatPaymentCents(sum('extra'));
    byId('monthly-total').textContent=formatPaymentCents(sum('total_salary')+sum('extra'));
    byId('monthly-accrual-summary').hidden=!monthlyAccrualReady;
    byId('monthly-accrual-table').hidden=!monthlyAccrualReady||!monthlyAccrualRows.length;
    byId('monthly-accrual-empty').hidden=!monthlyAccrualReady||!!monthlyAccrualRows.length;
    byId('monthly-accrual-export').disabled=!monthlyAccrualReady||!monthlyAccrualRows.length;
}
async function loadMonthlyAccruals(){
    updateMonthlyAccrualMonthLabel();
    if(byId('monthly-accrual-detail').open)byId('monthly-accrual-detail').close();
    byId('monthly-accrual-metrics').replaceChildren();byId('monthly-accrual-title').textContent='';byId('monthly-accrual-context').textContent='';
    resetMonthlyPaymentHistory();
    const version=++monthlyAccrualVersion;monthlyAccrualRows=[];monthlyAccrualReady=false;renderMonthlyAccruals();
    const status=byId('monthly-accrual-status');
    if(!byId('monthly-accrual-month').value){status.textContent='Выберите месяц';return;}
    status.textContent='Загрузка…';
    try{
        const result=await api('/api/timesheet/payment-registers/accounts?'+monthlyParams(),{method:'GET'});
        if(version!==monthlyAccrualVersion||!token)return;
        monthlyAccrualRows=result.accounts;monthlyAccrualReady=true;renderMonthlyAccruals();
        status.textContent=monthlyAccrualRows.length?'':'Начисления не найдены';
    }catch(error){if(version===monthlyAccrualVersion&&token){status.textContent=error.message+' · Отчёт по рабочим часам доступен отдельно.';}}
}
function setAccrualMode(monthly){
    byId('accrual-heading-actions').hidden=!monthly||byId('accruals-panel').hidden;
    byId('monthly-accrual-panel').hidden=!monthly;byId('period-accrual-panel').hidden=monthly;
    byId('monthly-accrual-mode').setAttribute('aria-pressed',String(monthly));byId('period-accrual-mode').setAttribute('aria-pressed',String(!monthly));
    if(monthly){accrualVersion++;loadMonthlyAccruals();}else{monthlyAccrualVersion++;openPeriodAccruals();}
}
function openAccruals(){
    if(!byId('monthly-accrual-month').value)byId('monthly-accrual-month').value=dateInput.value.slice(0,7);
    setAccrualMode(true);
}
byId('monthly-accrual-mode').addEventListener('click',()=>setAccrualMode(true));
byId('period-accrual-mode').addEventListener('click',()=>setAccrualMode(false));
byId('monthly-accrual-territory').addEventListener('change',()=>{refreshTerritoryRestaurants('monthly-accrual-territory','monthly-accrual-restaurant');loadMonthlyAccruals();});
for(const id of ['monthly-accrual-month','monthly-accrual-restaurant','monthly-accrual-sort'])byId(id).addEventListener('change',loadMonthlyAccruals);
byId('monthly-accrual-search').addEventListener('input',loadMonthlyAccruals);
byId('monthly-accrual-registers').addEventListener('click',()=>{byId('monthly-accrual-detail').close();showPage(9);});
byId('monthly-accrual-export').addEventListener('click',async()=>{
    const version=monthlyAccrualVersion,params=monthlyParams();params.set('format','xlsx');
    try{
        const file=await api('/api/timesheet/payment-registers/accounts?'+params,{method:'GET',binary:true});
        if(version!==monthlyAccrualVersion||!token)return;
        const url=URL.createObjectURL(file),link=document.createElement('a');link.href=url;link.download='accruals-'+params.get('month').slice(0,7)+'.xlsx';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(error){if(version===monthlyAccrualVersion&&token)byId('monthly-accrual-status').textContent=error.message;}
});
async function exportAccrualPeriod(from,to,status,matrix=false) {
    status.textContent='';
    if(!from || !to || from>to){status.textContent='Укажите корректный период';return;}
    try {
        const params=new URLSearchParams({date_from:from,date_to:to});
        if(matrix)params.set('format','matrix');
        const session=token;
        const file=await api('/api/timesheet/export_excel?'+params,{method:'GET',binary:true});
        if(!token||session!==token)return;
        const url=URL.createObjectURL(file), link=document.createElement('a');
        link.href=url;link.download=(matrix?'timesheet-':'accruals-')+from+'-'+to+'.xlsx';link.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(error){status.textContent=error.message;}
}
byId('accruals-export').addEventListener('click',()=>exportAccrualPeriod(byId('accruals-from').value,byId('accruals-to').value,byId('accruals-status')));
let reportVersion=0,reportCompaniesVersion=0,generatedReport=null;
const reportForm=byId('reports-form');
function invalidateReport(message=''){
    reportVersion++;generatedReport=null;byId('report-preview').hidden=true;byId('report-initial').hidden=false;
    byId('report-generate').disabled=false;reportForm.removeAttribute('aria-busy');
    for(const id of ['report-title','report-period','report-notice','report-head','report-rows','report-row-count'])byId(id).replaceChildren();
    byId('report-export').disabled=byId('report-print').disabled=true;
    byId('reports-status').textContent=message;
}
function resetReportCenter(){
    reportCompaniesVersion++;invalidateReport();reportForm.reset();
    reportForm.elements.company.replaceChildren(new Option('Все компании',''));
    const balance=reportForm.elements.report_type.querySelector('[value=balances]');balance.hidden=balance.disabled=true;
    byId('report-company-field').hidden=true;reportMode();
}
function reportMonthDates(){
    const m=reportForm.elements.month.value;if(!m)return;
    const end=new Date(m+'-01T12:00:00Z');end.setUTCMonth(end.getUTCMonth()+1,0);
    reportForm.elements.date_from.value=m+'-01';reportForm.elements.date_to.value=iso(end);
}
function reportMode(){
    const balance=reportForm.elements.report_type.value==='balances';
    byId('report-company-field').hidden=!balance;
    if(!balance)reportForm.elements.company.value='';
    if(balance){if(!reportForm.elements.month.value)reportForm.elements.month.value=reportForm.elements.date_from.value.slice(0,7)||dateInput.value.slice(0,7);reportMonthDates();}
    reportForm.elements.month.required=balance;
    reportForm.elements.date_from.readOnly=reportForm.elements.date_to.readOnly=balance;
}
async function loadReportCompanies(){
    const version=++reportCompaniesVersion,session=sessionRevision;
    try{
        const data=await api('/api/timesheet/payment-registers/companies',{method:'GET'});
        if(version!==reportCompaniesVersion||session!==sessionRevision||!token||!Array.isArray(data.companies))return;
        const select=reportForm.elements.company,prior=select.value;
        select.replaceChildren(new Option('Все компании',''),...data.companies.map(c=>new Option(c.name,String(c.id))));
        if([...select.options].some(o=>o.value===prior))select.value=prior;
        const balance=reportForm.elements.report_type.querySelector('[value=balances]');balance.hidden=balance.disabled=false;
    }catch(error){if(version===reportCompaniesVersion&&session===sessionRevision&&token){const balance=reportForm.elements.report_type.querySelector('[value=balances]');balance.hidden=balance.disabled=true;if(reportForm.elements.report_type.value==='balances'){reportForm.elements.report_type.value='hours';reportMode();invalidateReport();}}}
}
reportForm.addEventListener('input',event=>{
    if(['date_from','date_to'].includes(event.target.name)&&reportForm.elements.report_type.value!=='balances'){
        const from=reportForm.elements.date_from.value,to=reportForm.elements.date_to.value,m=from.slice(0,7);
        let fullMonth=false;
        if(from&&to){const end=new Date(m+'-01T12:00:00Z');end.setUTCMonth(end.getUTCMonth()+1,0);fullMonth=from===m+'-01'&&to===iso(end);}
        reportForm.elements.month.value=fullMonth?m:'';
    }
    invalidateReport('Параметры изменены. Сформируйте отчёт.');
});
reportForm.elements.month.addEventListener('change',()=>{reportMonthDates();invalidateReport('Параметры изменены. Сформируйте отчёт.');});
reportForm.elements.report_type.addEventListener('change',()=>{reportMode();invalidateReport('Параметры изменены. Сформируйте отчёт.');});
byId('report-territory').addEventListener('change',()=>{refreshTerritoryRestaurants('report-territory','report-restaurant');invalidateReport('Параметры изменены. Сформируйте отчёт.');});
function reportParams(){
    const fields=new FormData(reportForm);
    return new URLSearchParams({kind:fields.get('report_type'),date_from:fields.get('date_from'),date_to:fields.get('date_to'),restaurant:fields.get('restaurant'),territory:fields.get('territory'),search:fields.get('search'),company:fields.get('company')});
}
function renderReport(result){
    byId('report-title').textContent=result.title;byId('report-period').textContent=String(result.period??'').replace(/(\d{4})-(\d{2})-(\d{2})/g,'$3.$2.$1');byId('report-notice').textContent=result.notice||'';
    const head=byId('report-head').insertRow();
    for(const label of result.headers){const th=document.createElement('th');th.textContent=label;head.append(th);}
    for(const values of result.rows){
        const row=fillPaymentRow(byId('report-rows'),values.map((value,i)=>result.numeric.includes(i)&&value!=null?Number(value).toLocaleString('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:2}):value));
        for(const i of result.numeric)row.cells[i]?.classList.add('numeric');
    }
    byId('report-row-count').textContent='Строк: '+result.rows.length;
    byId('report-table').hidden=!result.rows.length;
    byId('report-empty').hidden=!!result.rows.length;byId('report-preview').hidden=false;byId('report-initial').hidden=true;
    byId('report-export').disabled=byId('report-print').disabled=!result.rows.length;
}
reportForm.addEventListener('submit',async e=>{
    e.preventDefault();invalidateReport();const version=reportVersion,session=sessionRevision,params=reportParams();
    if(params.get('date_from')>params.get('date_to')){byId('reports-status').textContent='Дата начала должна быть не позже даты окончания.';return;}
    byId('reports-status').textContent='Формирование…';
    byId('report-initial').hidden=true;byId('report-generate').disabled=true;reportForm.setAttribute('aria-busy','true');
    try{
        const result=await api('/api/timesheet/report-center?'+params,{method:'GET'});
        if(version!==reportVersion||session!==sessionRevision||!token)return;
        generatedReport={params,result};renderReport(result);byId('reports-status').textContent='';
    }catch(error){if(version===reportVersion&&session===sessionRevision&&token){byId('reports-status').textContent=error.message;byId('report-initial').hidden=false;}}
    finally{if(version===reportVersion&&session===sessionRevision){byId('report-generate').disabled=false;reportForm.removeAttribute('aria-busy');}}
});
byId('report-export').addEventListener('click',async()=>{
    if(!generatedReport)return;
    const version=reportVersion,session=sessionRevision,params=new URLSearchParams(generatedReport.params);
    params.set('format','xlsx');params.set('fingerprint',generatedReport.result.fingerprint);
    try{
        const file=await api('/api/timesheet/report-center?'+params,{method:'GET',binary:true});
        if(version!==reportVersion||session!==sessionRevision||!token)return;
        const url=URL.createObjectURL(file),link=document.createElement('a');link.href=url;link.download='report-'+params.get('kind')+'-'+params.get('date_from')+'.xlsx';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(error){
        if(version===reportVersion&&session===sessionRevision&&token){
            if(error.status===409)invalidateReport(error.message);
            else byId('reports-status').textContent=error.message;
        }
    }
});
byId('report-print').addEventListener('click',()=>{
    if(!generatedReport||!token||byId('report-preview').hidden)return;
    document.body.classList.add('report-print');
    try{window.print();}finally{document.body.classList.remove('report-print');}
});
function openReports(){
    const form=byId('reports-form');
    if(!form.elements.date_from.value){
        const d=dateInput.value;
        form.elements.month.value=d.slice(0,7);reportMonthDates();
    }
    refreshTerritoryRestaurants('report-territory','report-restaurant');
    if(!byId('reports-hours').hidden&&token)loadReportCompanies();
    const kol = byId('kol-form');
    if (!kol.elements.date_from.value) {
        kol.elements.date_from.value = form.elements.date_from.value;
        kol.elements.date_to.value = form.elements.date_to.value;
    }
    const select = kol.elements.restaurant_key, previous = select.value;
    select.replaceChildren(new Option('Вся сеть',''));
    for (const [key,name] of restaurantNames) if (key) select.add(new Option(name,key));
    select.value = previous;
    for (const id of ['kol-plan-form','kol-attribution-form']) {
        const picker = byId(id).elements.restaurant_key, prior = picker.value;
        picker.replaceChildren(new Option('Выберите ресторан', ''));
        for (const [key,name] of restaurantNames) if (key) picker.add(new Option(name,key));
        picker.value = prior;
    }


}

const kolForm = byId('kol-form');
let kolVersion = 0, kolReportVersion = 0;
const kolNumber = new Intl.NumberFormat('ru-RU', {minimumFractionDigits: 2, maximumFractionDigits: 2});
function kolValue(value,suffix='') {
    return value==null || !Number.isFinite(Number(value)) ? '—' : kolNumber.format(Number(value))+suffix;
}
function kolSummary(items){
    const band=document.createElement('div');band.className='summaryband';
    for(const [label,value] of items){
        const item=document.createElement('div'),small=document.createElement('small'),strong=document.createElement('strong');
        small.textContent=label;strong.textContent=value;item.append(small,strong);band.append(item);
    }
    return band;
}
function invalidateKolReport(message){
    kolReportVersion++;
    byId('kol-result').replaceChildren();
    byId('kol-status').textContent=message;
}
function showKol(periods) {
    const result = byId('kol-result');
    result.replaceChildren();
    if(periods.length===2){
        const [current,previous]=periods;
        const delta=(key,suffix)=>current.total[key]==null||previous.total[key]==null?'—':kolValue(Number(current.total[key])-Number(previous.total[key]),suffix);
        const heading=document.createElement('h3');heading.textContent='Изменение: основной период минус период сравнения';
        result.append(heading,kolSummary([['Товарооборот',delta('turnover',' ₽')],['Выплаты',delta('paid',' ₽')],['КОЛ',delta('percentage',' п. п.')],['План',delta('planned_percentage',' п. п.')]]));
    }
    for (const period of periods) {
        const section=document.createElement('section');section.className='kol-period';
        const title = document.createElement('h3');
        title.textContent = period.start + ' — ' + period.end;
        const notice = document.createElement('p');
        notice.className='dashboardnote';
        notice.hidden=!period.unattributed.count;
        if (period.unattributed.count) {
            notice.textContent = 'Выплат без привязки к ресторану: ' + period.unattributed.count +
                '. Показатели ресторанов и территорий появятся после сверки.';
        }
        const grid = document.createElement('table');
        const headers = grid.createTHead().insertRow();
        for (const label of ['Объект','Товарооборот','Выплаты','КОЛ, %','План, %','Отклонение, п. п.','Отклонение, ₽']) {
            const cell = document.createElement('th');
            cell.scope = 'col';
            cell.textContent = label;
            headers.append(cell);
        }
        const rows = grid.createTBody();
        const objects = [
            ...period.restaurants,
            ...period.territories.map(t => ({...t, name: t.territory_manager_id ? 'Территория ТУ №' + t.territory_manager_id : 'Без территории'})),
            {...period.total, name:'Итого'}
        ];
        for (const object of objects) {
            const row = rows.insertRow();
            if(object===objects[objects.length-1])row.className='kol-total';
            row.insertCell().textContent = object.name;
            for (const key of ['turnover','paid','percentage','planned_percentage','difference_pp','difference_rubles']) {
                row.insertCell().textContent = kolValue(object[key]);
            }
        }
        const wrap = document.createElement('div');
        wrap.className = 'tablebox';
        wrap.tabIndex = 0;
        wrap.append(grid);
        section.append(title,kolSummary([['Товарооборот',kolValue(period.total.turnover,' ₽')],['Выплаты',kolValue(period.total.paid,' ₽')],['КОЛ',kolValue(period.total.percentage,' %')],['План',kolValue(period.total.planned_percentage,' %')]]),notice,wrap);
        result.append(section);
    }
}
async function submitKol(exportExcel) {
    if (!kolForm.reportValidity()) return;
    const version = ++kolReportVersion;
    const status = byId('kol-status');
    status.textContent = '';
    const fields = new FormData(kolForm);
    const read = key => fields.get(key);
    const body = {date_from:read('date_from'), date_to:read('date_to'), restaurant_key:read('restaurant_key')};
    const comparisonFrom = read('comparison_from'), comparisonTo = read('comparison_to');
    if (comparisonFrom || comparisonTo) {
        if (!comparisonFrom || !comparisonTo) {
            status.textContent = 'Укажите обе даты периода сравнения';
            return;
        }
        body.comparison = {date_from:comparisonFrom, date_to:comparisonTo};
    }
    if(body.date_from>body.date_to||(body.comparison&&body.comparison.date_from>body.comparison.date_to)){
        status.textContent='Дата начала должна быть не позже окончания';return;
    }
    if(!exportExcel)byId('kol-result').replaceChildren();
    status.textContent=exportExcel?'Подготовка Excel…':'Расчёт КОЛ…';
    try {
        const data = await api('/api/timesheet/kol' + (exportExcel ? '/excel' : ''),
                               {body: JSON.stringify(body), binary:exportExcel});
        if (version !== kolReportVersion || !token) return;
        status.textContent='';
        if (exportExcel) {
            const url = URL.createObjectURL(data), link = document.createElement('a');
            link.href = url;
            link.download = 'WOKKER_KOL.xlsx';
            link.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
        } else {
            showKol(data.periods);
        }
    } catch (error) {
        if (version === kolReportVersion) status.textContent = error.message;
    }
}
kolForm.addEventListener('input',()=>invalidateKolReport('Параметры изменены. Рассчитайте КОЛ повторно.'));
kolForm.addEventListener('submit', e => {e.preventDefault(); submitKol(false);});
byId('kol-export').addEventListener('click', () => submitKol(true));

const kolPlanForm = byId('kol-plan-form');
async function loadKolPlans() {
    const version = ++kolVersion;
    const status = byId('kol-settings-status');
    const list = byId('kol-plan-result');
    list.replaceChildren();
    const restaurant = kolPlanForm.elements.restaurant_key.value;
    if (!restaurant) {status.textContent = 'Выберите ресторан';return;}
    try {
        const response = await api('/api/timesheet/kol/plans?' + new URLSearchParams({restaurant_key: restaurant}),
                                   {method:'GET'});
        if (version !== kolVersion || !token) return;
        status.textContent = response.plans.length ? '' : 'Планы ещё не заданы';
        for (const plan of response.plans) {
            const item = document.createElement('li');
            item.textContent = plan.effective_from + ' · ' + plan.percentage + '% · Автор №' + plan.created_by;
            list.append(item);
        }
    } catch (error) {
        if (version === kolVersion) status.textContent = error.message;
    }
}
let kolPayoutVersion = 0;
let nextKolPayout = null;
async function loadKolPayouts(before) {
    const version = ++kolPayoutVersion;
    const status = byId('kol-settings-status');
    const rows = byId('kol-payouts-rows');
    const next = byId('kol-payouts-next');
    next.hidden = true;
    rows.replaceChildren();
    status.textContent = 'Загрузка выплат…';
    try {
        const query = before ? '?' + new URLSearchParams({before}) : '';
        const result = await api('/api/timesheet/kol/attribution' + query, {method:'GET'});
        if (version !== kolPayoutVersion || !token) return;
        const form = byId('kol-attribution-form');
        for (const payment of result.payments) {
            const row = rows.insertRow();
            for (const value of [payment.id, payment.full_name || '№ ' + payment.user_id,
                                 payment.payment_date, kolNumber.format(payment.amount)]) {
                row.insertCell().textContent = value;
            }
            const button = document.createElement('button');
            button.type = 'button';
            button.textContent = 'Выбрать';
            button.addEventListener('click', () => {
                form.reset();
                form.elements.payment_id.value = payment.id;
                form.elements.restaurant_key.focus();
            });
            row.insertCell().append(button);
        }
        byId('kol-payouts').hidden = !result.payments.length;
        status.textContent = result.payments.length ? '' : 'Нет проведённых выплат без ресторана на этой странице';
        nextKolPayout = result.next_before;
        next.hidden = !nextKolPayout;
    } catch (error) {
        if (version === kolPayoutVersion) status.textContent = error.message;
    }
}
byId('kol-payouts-refresh').addEventListener('click', () => loadKolPayouts());
byId('kol-payouts-next').addEventListener('click', () => loadKolPayouts(nextKolPayout));

byId('kol-plan-history').addEventListener('click', loadKolPlans);
for (const [id, resource] of [['kol-plan-form','plans'],['kol-attribution-form','attribution']]) {
    byId(id).addEventListener('submit', async event => {
        event.preventDefault();
        const version = ++kolVersion;
        const status = byId('kol-settings-status');
        const payload = Object.fromEntries(new FormData(event.currentTarget));
        if (resource === 'attribution') payload.payment_id = Number(payload.payment_id);
        try {
            await api('/api/timesheet/kol/' + resource, {body:JSON.stringify(payload)});
            if (version !== kolVersion || !token) return;
            status.textContent = resource === 'plans' ? 'Версия плана сохранена' : 'Выплата сопоставлена';
            invalidateKolReport('Данные изменены. Рассчитайте КОЛ повторно.');
            if (resource === 'attribution') {
                event.target.reset();
                byId('kol-payouts').hidden = true;
                byId('kol-payouts-rows').replaceChildren();
                byId('kol-payouts-next').hidden = true;
                ++kolPayoutVersion;
            }
        } catch (error) {
            if (version === kolVersion) status.textContent = error.message;
        }
    });
}

const pageNames = ['Главная','Табели','Начисления','Отчёты','Согласование','Настройки','Загрузка табеля','Ставки сотрудников','Выплаты','Реестры','История загрузок','Сотрудники','КОЛ'];

const approvalLabels = {draft:'Подготовлен',tu_approved:'Утверждён ТУ',pending:'На согласовании HR',approved:'Утверждён HR',returned:'Возвращён на доработку'};
let approvalVersion = 0;
let approvalOverviewVersion = 0;
let approvalContext = null, approvalOverviewContext = null;
function clearApprovalDetail(){
    for (const id of ['approval-detail-flow','approval-actions','approval-history','approval-badge']) byId(id).replaceChildren();
    byId('approval-actions').inert=false;
    byId('approval-comment-field').inert=false;
    byId('approval-comment-field').hidden=true;
    byId('approval-history-section').hidden=true;byId('approval-history-empty').hidden=true;
    approvalContext=null;
}
function resetApproval(){
    approvalVersion++;
    approvalOverviewVersion++;
    approvalContext=null;approvalOverviewContext=null;
    byId('approval-cards').inert=false;byId('approval-actions').inert=false;byId('approval-comment-field').inert=false;
    for (const id of ['approval-cards','approval-detail-flow','approval-actions','approval-history','approval-overview-status','approval-status','approval-restaurant-name','approval-badge']) byId(id).replaceChildren();
    byId('approval-comment').value = '';
    byId('approval-details').hidden = true;
    byId('approval-comment-field').hidden=true;byId('approval-history-section').hidden=true;byId('approval-history-empty').hidden=true;
    byId('approval-detail-context').textContent='';
}
function approvalFlow(status){
    const flow=document.createElement('ol');
    flow.className='flow';
    flow.setAttribute('aria-label','Этапы согласования');
    const stages=[['draft','Подготовлен'],['tu_approved','Утверждён ТУ'],['pending','На согласовании HR'],['approved','Утверждён HR']];
    const currentIndex=stages.findIndex(([key])=>key===status);
    for (const [index,[key,label]] of stages.entries()){
        const item=document.createElement('li');
        item.textContent=label;
        if (key===status){item.className='current';item.setAttribute('aria-current','step');}
        else if(index<currentIndex)item.className='complete';
        flow.append(item);
    }
    if(status==='returned'){
        const item=document.createElement('li');item.className='current';item.setAttribute('aria-current','step');item.textContent='Возвращён на доработку';flow.append(item);
    }
    return flow;
}
function approvalOptions(data){
    const options=[];
    if(data.can_confirm_tu && ['draft','returned'].includes(data.status))options.push(['tu_confirm','Утвердить от имени ТУ']);
    if(data.can_submit && data.status==='tu_approved')options.push(['submit','Отправить HR']);
    if(data.can_approve&&data.status==='pending')options.push(['approve','Утвердить HR']);
    if(data.can_review&&data.status==='pending')options.push(['return','Вернуть на доработку']);
    if(data.can_review&&data.status==='approved')options.push(['reopen','Открыть повторно']);
    return options;
}

async function loadApprovalOverview() {
    const list = byId('approval-cards'), version = ++approvalOverviewVersion;
    const month = byId('approval-month').value, selected = byId('approval-restaurant').value;
    const context=JSON.stringify([sessionRevision,month,selected,byId('approval-territory').value]);
    const retained=!!month&&context===approvalOverviewContext&&list.childElementCount>0;
    list.inert=retained;
    if(!retained){list.replaceChildren();approvalOverviewContext=null;}
    const message = byId('approval-overview-status');
    message.textContent = retained?'Обновляем статусы · показаны предыдущие данные':month?'Загрузка статусов…':'Выберите месяц';
    if (!month) return;
    try {
        const response = await api('/api/timesheet/approval/overview?' + new URLSearchParams({month:month+'-01'}),{method:'GET'});
        if (version !== approvalOverviewVersion || byId('approval-panel').hidden) return;
        list.replaceChildren();list.inert=false;approvalOverviewContext=context;
        for (const item of response.restaurants || []) {
            if (!territoryMatches(item.key,'approval-territory') || (selected && selected !== item.key)) continue;
            const card = document.createElement('article');
            card.className = 'detail-card';
            const title = document.createElement('h3'), badge = document.createElement('span');
            title.textContent = item.name;
            badge.className = 'badge '+({approved:'ok',pending:'warn',returned:'err'}[item.status] || 'info');
            const dot=document.createElement('i');dot.setAttribute('aria-hidden','true');
            badge.append(dot,document.createTextNode(approvalLabels[item.status] || item.status));
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'quiet';
            button.innerHTML = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/></svg>История согласования';
            const openDetails = async (action) => {
                byId('approval-restaurant').value = item.key;
                byId('approval-comment').value = '';
                await loadApproval();
                if (byId('approval-restaurant').value !== item.key || byId('approval-month').value !== month || byId('approval-panel').hidden) return;
                const target = action ? byId('approval-actions').querySelector('[data-approval-action="'+action+'"]') : byId('approval-history-section');
                if (target && !target.hidden) {
                    target.scrollIntoView({block:'nearest'});
                    if (action) target.focus();
                } else byId('approval-details').scrollIntoView({block:'nearest'});
            };
            button.onclick = () => openDetails();
            const head=document.createElement('div'), actions=document.createElement('div');
            const identity=document.createElement('div'), territory=document.createElement('p');
            territory.className='muted';
            const minutes = item.worked_minutes;
            const hoursLabel = Number.isSafeInteger(minutes) && minutes >= 0 ? (minutes/60).toLocaleString('ru-RU',{maximumFractionDigits:2})+' ч' : 'Часы недоступны';
            territory.textContent=staffTerritory(item.key)+' · '+hoursLabel;
            identity.append(title,territory);
            head.className='panelhead';head.append(identity,badge);
            actions.className='actions';
            for(const [action,label] of approvalOptions(item)){
                const control=document.createElement('button');
                control.type='button';control.textContent=label;
                if(['tu_confirm','submit','approve'].includes(action))control.className='primary';
                control.onclick=()=>openDetails(action);
                actions.append(control);
            }
            actions.append(button);
            card.append(head,approvalFlow(item.status),actions);
            list.append(card);
        }
        message.textContent = list.children.length ? '' : 'Нет ресторанов по выбранным условиям';
    } catch (error) {
        if (version === approvalOverviewVersion) {list.replaceChildren();list.inert=false;approvalOverviewContext=null;message.textContent = error.message;}
    }
}

async function loadApproval(){
    const version=++approvalVersion, key=byId('approval-restaurant').value, month=byId('approval-month').value;
    const status=byId('approval-status'), actions=byId('approval-actions'), history=byId('approval-history');
    const context=JSON.stringify([sessionRevision,key,month,byId('approval-territory').value]);
    const retained=!!key&&!!month&&context===approvalContext;
    if(retained){
        actions.inert=true;byId('approval-comment-field').inert=true;
        status.textContent='Обновляем согласование · показаны предыдущие данные';
    }else{clearApprovalDetail();status.textContent='Загрузка…';}
    byId('approval-detail-context').textContent='';
    byId('approval-details').hidden = !key || !month;
    loadApprovalOverview();
    if(!key||!month) return;
    byId('approval-restaurant-name').textContent = restaurantNames.get(key) || key;
    byId('approval-detail-context').textContent=staffTerritory(key)+' · '+month.slice(5)+'.'+month.slice(0,4);
    const payload={restaurant_key:key,month_start:month+'-01'};
    try{
        const data=await api('/api/timesheet/approval/status',{body:JSON.stringify(payload)});
        if(version!==approvalVersion)return;
        clearApprovalDetail();approvalContext=context;
        status.textContent='';
        byId('approval-badge').className='badge '+({approved:'ok',pending:'warn',returned:'err'}[data.status]||'info');
        byId('approval-badge').textContent=approvalLabels[data.status]||data.status;
        byId('approval-detail-flow').replaceChildren(approvalFlow(data.status));
        byId('approval-history-section').hidden=false;
        byId('approval-history-empty').hidden=!!data.history.length;
        for(const h of data.history){
            const entry=document.createElement('article'),head=document.createElement('div'),transition=document.createElement('strong'),stamp=document.createElement('small');
            entry.className='approval-event';head.className='row';
            transition.textContent=(approvalLabels[h.previous_status]||h.previous_status||'—')+' → '+(approvalLabels[h.new_status]||h.new_status||'—');
            stamp.className='muted';stamp.textContent=attendanceHistoryDate(h.created_at);
            head.append(transition,stamp);entry.append(head);
            if(h.actor_name){const actor=document.createElement('p');actor.className='muted mini';actor.textContent=h.actor_name;entry.append(actor);}
            if(h.comment){const comment=document.createElement('p');comment.textContent=h.comment;entry.append(comment);}
            history.append(entry);
        }
        const options=approvalOptions(data);
        byId('approval-comment-field').hidden=!options.length;
        for(const [action,label] of options){
            const button=document.createElement('button');button.type='button';button.textContent=label;button.dataset.approvalAction=action;
            if(['tu_confirm','submit','approve'].includes(action))button.className='primary';
            button.addEventListener('click',async()=>{
                const comment=byId('approval-comment').value.trim();
                if(['return','reopen'].includes(action)&&!comment){status.textContent='Укажите причину';return;}
                if(action==='tu_confirm'&&!window.confirm('Утвердить табель от имени ТУ за '+month+'? Период будет закрыт для правок.'))return;
                if(action==='approve'&&!window.confirm('Утвердить табель за '+month+'? Начисления будут зафиксированы.'))return;
                for(const b of actions.querySelectorAll('button'))b.disabled=true;
                try{
                    await api('/api/timesheet/approval/transition',{body:JSON.stringify({...payload,action,comment,revision:data.revision})});
                    if(version===approvalVersion){byId('approval-comment').value='';await loadApproval();}
                }catch(e){
                    if(version!==approvalVersion)return;
                    for(const b of actions.querySelectorAll('button'))b.disabled=false;
                    actions.querySelector('[data-missing-rates-link]')?.remove();
                    if(e.details?.error==='missing_hourly_rates'){
                        const names=(e.details.employees||[]).map(employee=>employee.full_name).join(', ');
                        status.textContent='Утверждение невозможно: не назначена почасовая ставка. '+names;
                        const link=document.createElement('button');
                        link.type='button';link.dataset.missingRatesLink='true';
                        link.textContent='Перейти к ставкам сотрудников';
                        link.addEventListener('click',()=>document.querySelector('nav [data-page="7"]').click());
                        actions.append(link);
                    }else status.textContent=e.message;
                }
            });
            actions.append(button);
        }
    }catch(e){if(version===approvalVersion){clearApprovalDetail();status.textContent=e.message;}}
}
function openApproval(){
    refreshTerritoryRestaurants('approval-territory','approval-restaurant');
    if(!byId('approval-month').value)byId('approval-month').value=iso(new Date()).slice(0,7);
    loadApproval();
}
byId('approval-form').addEventListener('submit',e=>{e.preventDefault();loadApproval();});
byId('approval-territory').addEventListener('change',()=>{refreshTerritoryRestaurants('approval-territory','approval-restaurant');byId('approval-comment').value='';loadApproval();});
for(const id of ['approval-restaurant','approval-month'])byId(id).addEventListener('change',()=>{byId('approval-comment').value='';loadApproval();});

let roundingVersion = 0, roundingRevision = null;
function resetRounding(){
    roundingVersion++;
    roundingRevision=null;
    byId('rounding-form').hidden=true;
    byId('rounding-form').querySelector('button').disabled=true;
    byId('rounding-history').hidden=true;
    byId('rounding-rows').replaceChildren();
    byId('rounding-status').textContent='';
}
function renderRounding(data){
    roundingRevision=data.can_manage===false?null:data.revision;
    byId('rounding-step').disabled = data.can_manage===false;
    byId('rounding-step').value=String(data.step_minutes);
    const rows=byId('rounding-rows');
    rows.replaceChildren();
    for(const item of data.history){
        const row=rows.insertRow();
        for(const value of [item.created_at,item.actor_id,item.previous_step,item.new_step]){
            row.insertCell().textContent=value??'—';
        }
    }
    byId('rounding-form').hidden=false;
    byId('rounding-form').querySelector('button').disabled=data.can_manage===false;
    byId('rounding-history').hidden=settingsSection!=='work';
    byId('rounding-empty').hidden=!!data.history.length;byId('rounding-table').hidden=!data.history.length;
}
async function loadRounding(){
    resetRounding();
    const version=roundingVersion;
    byId('rounding-status').textContent='Загрузка…';
    try{
        const data=await api('/api/timesheet/rounding',{method:'GET'});
        if(version!==roundingVersion||!token)return;
        renderRounding(data);
        byId('rounding-status').textContent='';
    }catch(e){if(version===roundingVersion)byId('rounding-status').textContent=e.message;}
}
byId('rounding-form').addEventListener('submit',async e=>{
    e.preventDefault();
    if(roundingRevision===null)return;
    const version=roundingVersion, button=e.currentTarget.querySelector('button');
    button.disabled=true;
    try{
        const data=await api('/api/timesheet/rounding',{body:JSON.stringify({step_minutes:Number(byId('rounding-step').value),revision:roundingRevision})});
        if(version!==roundingVersion||!token)return;
        renderRounding(data);
        byId('rounding-status').textContent='Настройки сохранены';
    }catch(error){
        if(version!==roundingVersion)return;
        await loadRounding();
        if(roundingVersion===version+1)byId('rounding-status').textContent=error.message;
    }
});
let ratesVersion=0, ratesData=null;
function resetRates(){
    for(const dialog of document.querySelectorAll('dialog[data-rate-dialog]'))if(dialog.open)dialog.close();
    ratesVersion++;ratesData=null;
    for(const id of ['rates-rows','rate-request-rows','rate-history-rows'])byId(id).replaceChildren();
    byId('rates-status').textContent='';
    byId('rates-search').value='';
    byId('rates-restaurant').replaceChildren(new Option('Все рестораны',''));
}
function rateDialog(title, fields){
    return new Promise(resolve=>{
        const dialog=document.createElement('dialog');
        const form=document.createElement('form');form.method='dialog';
        const heading=document.createElement('h2');heading.textContent=title;form.append(heading);
        const inputs={};
        for(const field of fields){
            const label=document.createElement('label');label.textContent=field.label;
            const input=document.createElement(field.multiline?'textarea':'input');
            input.required=!!field.required;input.value=field.value||'';
            if(field.multiline)input.maxLength=2000;
            else{input.type='number';input.min='0';input.max='9999999999.99';input.step='0.01';input.inputMode='decimal';}
            label.append(input);form.append(label);inputs[field.key]=input;
        }
        const actions=document.createElement('div');actions.className='toolbar';
        const cancel=document.createElement('button');cancel.type='button';cancel.textContent='Отмена';
        const submit=document.createElement('button');submit.type='submit';submit.textContent='Подтвердить';
        actions.append(cancel,submit);form.append(actions);dialog.append(form);document.body.append(dialog);
        let result=null;
        cancel.addEventListener('click',()=>dialog.close());
        form.addEventListener('submit',event=>{
            event.preventDefault();result=Object.fromEntries(Object.entries(inputs).map(([key,input])=>[key,input.value.trim()]));dialog.close();
        });
        dialog.addEventListener('close',()=>{dialog.remove();resolve(result);},{once:true});
        dialog.dataset.rateDialog='true';dialog.showModal();
    });
}
function rateButton(cell,label,action){
    const b=document.createElement('button');b.type='button';b.textContent=label;
    b.addEventListener('click',async()=>{
        const version=ratesVersion,revision=sessionRevision;b.disabled=true;
        try{await action(version,revision);if(version===ratesVersion&&revision===sessionRevision&&token)await loadRates();}
        catch(e){if(version===ratesVersion)byId('rates-status').textContent=e.message;}
        finally{b.disabled=false;}
    });cell.append(b);
}
function rateFormCurrent(version,revision){
    if(!token||revision!==sessionRevision||byId('rates-panel').hidden)return false;
    if(version!==ratesVersion){byId('rates-status').textContent='Данные обновились. Откройте форму повторно.';return false;}
    return true;
}
function labelRateCells(row,labels){Array.from(row.cells).forEach((cell,i)=>{cell.dataset.label=labels[i];});}
function renderRateEmployees(){
    const rows=byId('rates-rows');rows.replaceChildren();
    if(!ratesData)return;
    const search=byId('rates-search').value.trim().toLowerCase(), restaurant=byId('rates-restaurant').value;
    for(const e of ratesData.employees){
        if(restaurant&&e.restaurant_key!==restaurant)continue;
        if(!matchesEmployeeSearch(e,search,[e.full_name,e.personnel_number]))continue;
        const row=rows.insertRow();
        for(const value of [e.full_name+(e.payment_type==='fixed'?' · Оклад':''),e.restaurant_name,e.rate])row.insertCell().textContent=value??'—';
        const actions=row.insertCell();
        labelRateCells(row,['Сотрудник','Ресторан','Ставка, ₽/ч','Действие']);
        if(ratesData.can_manage)rateButton(actions,'Изменить',async(version,revision)=>{
            const values=await rateDialog('Изменение ставки — '+e.full_name,[{key:'rate',label:'Новая ставка, ₽/ч',value:e.rate,required:true}]);
            if(!values||!rateFormCurrent(version,revision))return;
            const rate=values.rate;
            await api('/api/timesheet/individual-rate',{body:JSON.stringify({user_id:e.user_id,hourly_rate:rate.trim().replace(',','.')})});
        });
        if(ratesData.can_request)rateButton(actions,'Запросить',async(version,revision)=>{
            const values=await rateDialog('Запрос изменения — '+e.full_name,[{key:'rate',label:'Предлагаемая ставка, ₽/ч',value:e.rate,required:true},{key:'reason',label:'Причина изменения',multiline:true,required:true}]);
            if(!values||!rateFormCurrent(version,revision))return;
            const {rate,reason}=values;
            await api('/api/timesheet/rate-requests',{body:JSON.stringify({user_id:e.user_id,proposed_rate:rate.trim().replace(',','.'),reason})});
        });
    }
}
async function loadRates(){
    const version=++ratesVersion;ratesData=null;
    for(const id of ['rates-rows','rate-request-rows','rate-history-rows'])byId(id).replaceChildren();
    byId('rates-status').textContent='Загрузка…';
    try{
        const [data,requests,history]=await Promise.all([
            api('/api/timesheet/rate-employees',{method:'GET'}),
            api('/api/timesheet/rate-requests',{method:'GET'}),
            api('/api/timesheet/rate-history',{method:'GET'})]);
        if(version!==ratesVersion||!token)return;
        ratesData=data;
        const select=byId('rates-restaurant'),previous=select.value;
        select.replaceChildren(new Option('Все рестораны',''));
        for(const [key,name] of restaurantNames)if(key)select.add(new Option(name,key));
        select.value=previous;renderRateEmployees();
        for(const q of requests.requests){
            const row=byId('rate-request-rows').insertRow();
            for(const value of [q.full_name,q.proposed_rate,q.reason,({pending:'На рассмотрении',approved:'Согласовано',rejected:'Отклонено'})[q.status]||q.status])row.insertCell().textContent=value??'—';
            const actions=row.insertCell();
            labelRateCells(row,['Сотрудник','Новая ставка','Причина','Статус','Решение']);
            if(data.can_manage&&q.status==='pending')for(const [decision,label] of [['approved','Согласовать'],['rejected','Отклонить']]){
                rateButton(actions,label,async(version,revision)=>{
                    const values=await rateDialog(label+' — '+q.full_name,[{key:'comment',label:decision==='rejected'?'Причина отклонения':'Комментарий (необязательно)',multiline:true,required:decision==='rejected'}]);
                    if(!values||!rateFormCurrent(version,revision))return;
                    const comment=values.comment;
                    await api('/api/timesheet/rate-requests/'+encodeURIComponent(q.id)+'/decision',{body:JSON.stringify({decision,comment})});
                });
            }
        }
        for(const h of history.history){
            const row=byId('rate-history-rows').insertRow();
            for(const value of [h.full_name,h.previous_rate,h.new_rate,h.created_at,h.actor_id])row.insertCell().textContent=value??'—';
            labelRateCells(row,['Сотрудник','Было','Стало','Дата','Автор']);
        }
        byId('rates-status').textContent='';
    }catch(e){if(version===ratesVersion)byId('rates-status').textContent=e.message;}
}
byId('rates-search').addEventListener('input',renderRateEmployees);
byId('rates-restaurant').addEventListener('change',renderRateEmployees);
byId('rates-refresh').addEventListener('click',loadRates);
let settingsSection = 'work';
const registrySections = ['employees','restaurants','audit','matching'];
const financeSections = ['companies','coefficients','policy'];
function setWorkspaceTab(kind, value) {
    if (kind === 'upload') {
        byId('upload-file-panel').hidden = value !== 'file';
        byId('upload-history-panel').hidden = value !== 'history';
        byId('attendance-history-status').before(partialPanel);
    } else {
        settingsSection = value;byId('registry-editor').open=false;byId('registry-stale').setAttribute('aria-pressed','false');
        for(const section of ['general','options','operations'])byId('settings-'+section).hidden=value!==section;
        if(['general','options'].includes(value)&&token)loadWorkspaceSettings();
        if(value==='operations'&&token)loadWorkspaceAudit();
        byId('settings-kinds').hidden=value!=='kinds';
        if(value==='kinds'&&token)loadKinds();
        byId('settings-work').hidden = !['work','options'].includes(value);
        byId('rounding-history').hidden=value!=='work'||byId('rounding-form').hidden;
        byId('rounding-history-link').hidden=value!=='options';
        byId('settings-errors').hidden = value !== 'errors';
        byId('settings-matching').hidden = !registrySections.includes(value);
        byId('settings-companies').hidden = !financeSections.includes(value);
        byId('settings-policy-fields').hidden = value !== 'policy';
        closeFinanceForms();
        byId('payment-company-add').hidden=value!=='companies';
        byId('payment-coefficient-add').hidden=value!=='coefficients';
        byId('payment-company-history').hidden = value === 'policy';
        if(['companies','coefficients'].includes(value))renderCompanyDirectory();
        byId('settings-finance-title').textContent = ({companies:'Компании выплат',coefficients:'Коэффициенты компаний',policy:'Округление выплат'})[value] || 'Выплаты';
        byId('settings-registry-title').textContent = ({employees:'Сопоставления сотрудников',restaurants:'Сопоставления ресторанов',audit:'История изменений'})[value] || 'Постоянные соответствия';
        byId('settings-registry-audit').hidden = value !== 'audit' && value !== 'matching';
        byId('settings-registry-entries').hidden = value === 'audit';
        if (['employees','restaurants'].includes(value)) {
            byId('registry-form').elements.kind.value = value;
            updateRegistryChoices();
        }
        if (value === 'errors') {
            byId('settings-errors-content').append(partialPanel);
            partialPanel.open = true;
        }
    }
    document.querySelectorAll('[data-' + kind + ']').forEach(button => {
        button.setAttribute('aria-current', String(button.dataset[kind] === value));
    });
}
function closeFinanceForms(){
    byId('payment-company-history').querySelector('.tablebox').scrollLeft=0;
    for(const kind of ['company','coefficient']){
        byId('payment-'+kind+'-form').hidden=true;
        const button=byId('payment-'+kind+'-add');button.setAttribute('aria-expanded','false');
        button.textContent=kind==='company'?'Добавить компанию':'Добавить версию';
    }
}
for(const kind of ['company','coefficient']){
    byId('payment-'+kind+'-add').addEventListener('click',()=>{
        if(!token||byId('future-panel').hidden||byId('payment-companies').hidden)return;
        const form=byId('payment-'+kind+'-form'),button=byId('payment-'+kind+'-add'),open=form.hidden;
        closeFinanceForms();
        if(open){form.hidden=false;button.setAttribute('aria-expanded','true');button.textContent='Свернуть форму';form.querySelector('input,select')?.focus();}
    });
}
for (const kind of ['upload','settings']) {
    document.querySelectorAll('[data-' + kind + ']').forEach(button => button.addEventListener('click', () => {
        setWorkspaceTab(kind,button.dataset[kind]);
        if (kind === 'settings' && [...registrySections,'errors'].includes(button.dataset.settings)) loadMatchingRegistry();
        if (kind === 'settings' && button.dataset.settings === 'policy') loadPaymentPolicy();
    }));
}
byId('rounding-history-link').addEventListener('click',()=>setWorkspaceTab('settings','work'));
byId('settings-archive').addEventListener('click',() => {
    showPage(10);
    partialPanel.open = true;
});
byId('upload-matching-link').addEventListener('click', () => {
    showPage(5);
    setWorkspaceTab('settings','matching');
    loadMatchingRegistry();
});
setWorkspaceTab('upload','file');
setWorkspaceTab('settings','work');

const pageSubtitles = [
    'Рабочий обзор', 'Рабочее время сотрудников по дням', 'За часы — по утверждённым табелям',
    'Центр отчётности', 'Проверка и утверждение табелей', 'Справочники и правила расчёта',
    'Загрузите Excel, проверьте смены и сохраните отчёт', 'Почасовые ставки, запросы и история изменений',
    'Доплаты, резервирование и подтверждение фактических выплат', 'История и финансовая сверка',
    'Архив загрузок и результаты обработки', 'Карточки сотрудников, рестораны и почасовые ставки',
    'Фактические выплаты и товарооборот'
];
let staffVersion = 0;
let staffEmployees = [], staffPermissions = {}, staffSelection = null;
function resetStaff() {
    staffVersion++;
    staffEmployees = [];
    staffPermissions = {};staffSelection=null;
    for(const id of ['staff-rate-requests','staff-rate-history','staff-request-table','staff-history-table','staff-request-empty','staff-history-empty'])byId(id).hidden=true;
    for(const id of ['staff-request-rows','staff-history-rows','staff-request-status','staff-history-status'])byId(id).replaceChildren();
    byId('staff-card-title').textContent='';
    byId('staff-rate-link').hidden=true;
    byId('staff-rows').replaceChildren();
    byId('staff-list-table').hidden=true;byId('staff-list-empty').hidden=true;
    byId('staff-card-details').replaceChildren();
    byId('staff-status').textContent = '';
    if (byId('staff-card').open) byId('staff-card').close();
}
function showStaffCard(employee) {
    const dialog = byId('staff-card');
    staffSelection = employee;
    const rateLink=byId('staff-rate-link');
    rateLink.hidden=!(staffPermissions.can_manage||staffPermissions.can_request);
    rateLink.textContent=staffPermissions.can_manage?'Изменить ставку':'Запросить изменение ставки';
    byId('staff-card-title').textContent = employee.full_name;
    const details = byId('staff-card-details');
    details.replaceChildren();
    for (const [name,value] of Object.entries({
        'Табельный номер':employee.personnel_number,'Ресторан':employee.restaurant_name,
        'Территория':staffTerritory(employee.restaurant_key),'Должность':employee.position,'Часовая ставка':Number(employee.rate)>0 ? rub.format(Number(employee.rate))+' / ч' : 'Не назначена'
    })) {
        const block = document.createElement('div'), term = document.createElement('dt'), data = document.createElement('dd');
        term.textContent = name;
        data.textContent = value ?? '—';
        block.append(term,data);
        details.append(block);
    }
    dialog.showModal();
}
function staffTerritory(key){
    const value=restaurantTerritories.get(key);
    return value==='unassigned'?'Без территории':value?'Территория ТУ №'+value:'—';
}
async function editStaffRate(employee){
    const manage=staffPermissions.can_manage,request=staffPermissions.can_request;
    if(!token||!(manage||request)||byId('staff-panel').hidden)return;
    const version=staffVersion,revision=sessionRevision;
    if(byId('staff-card').open)byId('staff-card').close();
    const fields=[{key:'rate',label:'Новая ставка, ₽/ч',value:employee.rate,required:true}];
    if(!manage)fields.push({key:'reason',label:'Причина изменения',multiline:true,required:true});
    const values=await rateDialog((manage?'Изменить ставку':'Запросить изменение ставки')+' — '+employee.full_name+' · текущая ставка '+rub.format(employee.rate),fields);
    if(!values||!token||version!==staffVersion||revision!==sessionRevision||byId('staff-panel').hidden)return;
    const rate=values.rate.trim().replace(',','.');
    try{
        await api(manage?'/api/timesheet/individual-rate':'/api/timesheet/rate-requests',{body:JSON.stringify(manage?{user_id:employee.user_id,hourly_rate:rate}:{user_id:employee.user_id,proposed_rate:rate,reason:values.reason})});
        if(version===staffVersion&&revision===sessionRevision&&token&&!byId('staff-panel').hidden){await loadStaff();if(revision===sessionRevision&&token)byId('staff-status').textContent=manage?'Ставка сохранена':'Запрос отправлен';}
    }catch(error){if(version===staffVersion&&revision===sessionRevision)byId('staff-status').textContent=error.message;}
}
function renderStaff() {
    const search = byId('staff-search').value.trim().toLocaleLowerCase('ru');
    const restaurant = byId('staff-restaurant').value;
    const body = byId('staff-rows');
    body.replaceChildren();
    for (const employee of staffEmployees) {
        if (!territoryMatches(employee.restaurant_key,'staff-territory') || (restaurant && employee.restaurant_key !== restaurant)) continue;
        if (search && ![employee.full_name,employee.personnel_number].join(' ').toLocaleLowerCase('ru').includes(search)) continue;
        const row = fillPaymentRow(body,[employee.full_name,employee.restaurant_name,staffTerritory(employee.restaurant_key),Number(employee.rate)>0?rub.format(employee.rate):'Не назначена',null]);
        const name=document.createElement('strong');name.textContent=employee.full_name;row.cells[0].replaceChildren(name);
        if (employee.personnel_number) {
            const personnel = document.createElement('small');
            personnel.textContent = '№ '+employee.personnel_number;
            row.cells[0].append(personnel);
        }
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'quiet';
        button.textContent = 'Карточка';
        button.onclick = () => showStaffCard(employee);
        row.cells[4].replaceChildren(button);
        if(employee.position){const position=document.createElement('small');position.textContent=employee.position;row.cells[0].append(position);}
        if(staffPermissions.can_manage||staffPermissions.can_request){
            const rate=document.createElement('button');rate.type='button';rate.textContent=staffPermissions.can_manage?'Изменить ставку':'Запросить ставку';rate.onclick=()=>editStaffRate(employee);row.cells[4].append(rate);
        }
    }
    byId('staff-list-table').hidden=!body.rows.length;byId('staff-list-empty').hidden=!!body.rows.length;
    byId('staff-status').textContent = body.rows.length ? '' : 'Сотрудники не найдены';
}
async function loadStaff() {
    resetStaff();
    const version = staffVersion;
    refreshTerritoryRestaurants('staff-territory','staff-restaurant');
    byId('staff-status').textContent = 'Загрузка…';
    try {
        const result = await api('/api/timesheet/rate-employees',{method:'GET'});
        if (version !== staffVersion || !token) return;
        staffEmployees = result.employees;
        staffPermissions={can_manage:result.can_manage===true,can_request:result.can_request===true};
        renderStaff();
        const [requests,history]=await Promise.allSettled([
            api('/api/timesheet/rate-requests',{method:'GET'}),
            ...(staffPermissions.can_manage?[api('/api/timesheet/rate-history',{method:'GET'})]:[])
        ]);
        if(version!==staffVersion||!token)return;
        byId('staff-rate-requests').hidden=!(staffPermissions.can_manage||staffPermissions.can_request);
        byId('staff-rate-history').hidden=!staffPermissions.can_manage;
        if(requests.status==='fulfilled'){
            const rows=requests.value.requests||[];
            for(const q of rows){
                const row=fillPaymentRow(byId('staff-request-rows'),[q.full_name,q.proposed_rate,q.reason,({pending:'На рассмотрении',approved:'Согласовано',rejected:'Отклонено'})[q.status]||q.status,null]);
                const badge=document.createElement('span');badge.className='badge '+({pending:'warn',approved:'ok',rejected:'err'}[q.status]||'info');badge.textContent=row.cells[3].textContent;row.cells[3].replaceChildren(badge);
                if(staffPermissions.can_manage&&q.status==='pending')for(const [decision,label] of [['approved','Согласовать'],['rejected','Отклонить']]){
                    const button=document.createElement('button');button.type='button';button.textContent=label;
                    button.onclick=()=>decideStaffRate(q,decision,label);row.cells[4].append(button);
                }
            }
            byId('staff-request-table').hidden=!rows.length;
            byId('staff-request-empty').hidden=!!rows.length;
            byId('staff-request-status').textContent='';
        }else byId('staff-request-status').textContent=requests.reason.message;
        if(staffPermissions.can_manage){
            if(history?.status==='fulfilled'){
                const rows=history.value.history||[];
                for(const row of rows)fillPaymentRow(byId('staff-history-rows'),[row.full_name,row.previous_rate,row.new_rate,row.created_at,row.actor_id]);
                byId('staff-history-table').hidden=!rows.length;
                byId('staff-history-empty').hidden=!!rows.length;
                byId('staff-history-status').textContent='';
            }else byId('staff-history-status').textContent=history?.reason?.message||'История недоступна';
        }
    } catch(error) {
        if (version === staffVersion) byId('staff-status').textContent = error.message;
    }
}
byId('staff-sheet-link').addEventListener('click',()=>{
    if(!token||!staffSelection)return;
    const id=staffSelection.user_id;
    byId('staff-card').close();
    byId('matrix-territory').value='';
    refreshTerritoryRestaurants('matrix-territory','restaurant-filter');
    restaurantFilter.value='';
    byId('matrix-search').value='ID:'+id;
    showPage(1);
    renderMatrix();
});
async function decideStaffRate(q,decision,label){
    if(!staffPermissions.can_manage||!token||byId('staff-panel').hidden)return;
    const revision=sessionRevision,version=staffVersion;
    const values=await rateDialog(label+' — '+q.full_name,[{key:'comment',label:decision==='rejected'?'Причина отклонения':'Комментарий (необязательно)',multiline:true,required:decision==='rejected'}]);
    if(!values||!token||revision!==sessionRevision||version!==staffVersion||byId('staff-panel').hidden)return;
    try{
        await api('/api/timesheet/rate-requests/'+encodeURIComponent(q.id)+'/decision',{body:JSON.stringify({decision,comment:values.comment})});
        if(revision===sessionRevision&&version===staffVersion&&token)await loadStaff();
    }catch(error){if(revision===sessionRevision&&version===staffVersion)byId('staff-request-status').textContent=error.message;}
}
byId('staff-rate-link').addEventListener('click',()=>{
    if(staffSelection)editStaffRate(staffSelection);
});
byId('staff-search').addEventListener('input',renderStaff);
byId('staff-restaurant').addEventListener('change',renderStaff);
byId('staff-territory').addEventListener('change',()=>{refreshTerritoryRestaurants('staff-territory','staff-restaurant');renderStaff();});
let homeMonthVersion = 0;
async function loadHomeMonth() {
    const session = token, version = ++homeMonthVersion;
    const month = dateInput.value.slice(0,7);
    if (!session || !month) return;
    byId('home-month-label').textContent = 'Финансы и согласование · ' + month.slice(5) + '.' + month.slice(0,4);
    byId('home-finance').hidden = true;
    for (const id of ['home-review-card','home-approved-card']) byId(id).hidden = true;
    byId('home-approval-queue').textContent = 'Загрузка статусов…';
    resetHomeQueue();
    const [finance,approval,archive,supplements] = await Promise.allSettled([
        api('/api/timesheet/payment-registers/accounts',{method:'GET'}),
        api('/api/timesheet/approval/overview?' + new URLSearchParams({month:month+'-01'}),{method:'GET'}),
        api('/api/timesheet/import_attendance/partial_reports',{method:'GET'}),
        api('/api/timesheet/payment-registers/supplements',{method:'GET'})
    ]);
    if (version !== homeMonthVersion || session !== token || !token || month !== dateInput.value.slice(0,7)) return;
    if (finance.status === 'fulfilled' && Array.isArray(finance.value.accounts)) {
        const rows = finance.value.accounts.filter(account => account.month_start.slice(0,7) === month);
        for (const [id,keys] of Object.entries({total:['total_salary','extra'],paid:['paid'],debt:['debt'],available:['available']})) {
            const amount = rows.reduce((sum,row) => keys.reduce((total,key) => total+paymentCents(row[key]),sum),0n);
            byId('home-'+id).textContent = formatPaymentCents(amount);
        }
        byId('home-finance').hidden = false;
    }
    if(archive.status==='fulfilled'&&Array.isArray(archive.value.records)){
        const unresolved=archive.value.records.filter(report=>!report.resolved_at).length;
        byId('home-import-queue').textContent='Отчётов к обработке в списке: '+unresolved;
        byId('home-import-queue-row').hidden=false;
    }
    if(supplements.status==='fulfilled'&&Array.isArray(supplements.value.supplements)&&(supplements.value.can_create===true||supplements.value.can_decide===true)){
        byId('home-supplement-heading').textContent=supplements.value.can_decide?'Дополнительные выплаты':'Мои заявки на доплаты';
        byId('home-supplement-queue').textContent='На согласовании: '+supplements.value.supplements.filter(item=>item.state==='pending').length;
        byId('home-supplement-queue-row').hidden=false;
    }
    byId('home-register-queue-row').hidden=byId('home-finance').hidden;
    const statuses = approval.status === 'fulfilled' ? approval.value.restaurants : null;
    if (Array.isArray(statuses) && statuses.length) {
        const reviewed = statuses.filter(r=>['tu_approved','pending'].includes(r.status)).length;
        const approved = statuses.filter(r=>r.status==='approved').length;
        byId('home-review').textContent = reviewed;
        byId('home-approved').textContent = approved;
        for (const id of ['home-review-card','home-approved-card']) byId(id).hidden = false;
        byId('home-approval-queue').textContent = (statuses.length-approved)+' из '+statuses.length+' ресторанов';
    } else {
        byId('home-approval-queue').textContent = 'Нет доступных статусов';
    }
}
byId('matrix-approval-link').addEventListener('click',()=>{
    const month = dateInput.value.slice(0,7);
    if (month) byId('approval-month').value=month;
    const key = restaurantFilter.value;
    byId('approval-territory').value=byId('matrix-territory').value;
    refreshTerritoryRestaurants('approval-territory','approval-restaurant');
    byId('approval-restaurant').value=key;
    byId('approval-comment').value='';
    showPage(4);
});
byId('home-approval-link').addEventListener('click',()=>{
    byId('approval-month').value = dateInput.value.slice(0,7);
    showPage(4);
});
function resetHomeQueue(){
    for(const id of ['home-import-queue-row','home-supplement-queue-row','home-register-queue-row'])byId(id).hidden=true;
    for(const id of ['home-import-queue','home-supplement-queue'])byId(id).textContent='';
}
byId('home-import-errors-link').addEventListener('click',()=>{
    showPage(5);
    setWorkspaceTab('settings','errors');
    loadMatchingRegistry();
});
byId('home-supplement-link').addEventListener('click',()=>{
    showPage(8);
    for(const id of ['payment-extra-month','payment-extra-search','payment-extra-state','payment-extra-territory'])byId(id).value='';
    refreshTerritoryRestaurants('payment-extra-territory','payment-extra-restaurant');
    byId('payment-extra-restaurant').value='';
    renderPaymentSection('pending');
});

function showPage(index) {
    byId('mobileMenu').setAttribute('aria-expanded','false');
    byId('page-title').textContent = pageNames[index];
    byId('workspace-crumb').textContent = pageNames[index];
    byId('workspace-subtitle').textContent = pageSubtitles[index];
    byId('home-heading-actions').hidden=index!==0;
    byId('home-month-label').hidden=index!==0;
    byId('matrix-heading-actions').hidden=index!==1;
    byId('approval-heading-actions').hidden=index!==4;
    byId('accrual-heading-actions').hidden=index!==2;
    byId('staff-panel').hidden = index !== 11;
    if (index === 11 && token) loadStaff(); else resetStaff();
    if (index === 0 && token && !byId('attendance-shell').hidden) loadHomeMonth();
    byId('home-panel').hidden = index !== 0;
    byId('timesheet-panel').hidden = index !== 1;
    if(index===1&&token)loadMatrixApprovalStatuses();else matrixApprovalVersion++;
    byId('future-panel').hidden = index !== 5;
    byId('payment-panel').hidden = index !== 8;
    byId('register-standalone-slot').append(byId('register-panel'));
    byId('register-panel').hidden = index !== 9;
    if(index===8)renderPaymentSection('due');
    byId('payment-policy').hidden = ![8,9].includes(index);
    byId('payment-status').hidden = ![5,8,9].includes(index);
    if ([5,8,9].includes(index) && token) openPayments();
    if (index === 5 && token && settingsSection === 'policy') loadPaymentPolicy();
    if(index===5&&token&&['general','options'].includes(settingsSection))loadWorkspaceSettings();
    if(index===5&&token&&settingsSection==='operations')loadWorkspaceAudit();
    if(index!==5)resetWorkspaceAudit();
    if(index===5&&token&&settingsSection==='kinds')loadKinds();
    if(index!==5){resetDirectories();closeFinanceForms();}
    if (index === 9) {
        if(paymentSection==='history')byId('register-state').value='';
        paymentSection='registers';byId('register-state').disabled=false;byId('register-list-title').textContent='Реестры и резервы';
        byId('register-create-details').open = false;
        byId('register-create-slot').append(byId('payment-create'));
    }
    if (index === 8) byId('payment-overview').append(byId('payment-create'));
    byId('rates-panel').hidden = index !== 7;
    if(index===7&&token)loadRates();else resetRates();
    if(index===5 && token)loadRounding();else resetRounding();
    byId('approval-panel').hidden = index !== 4;
    if(index === 4 && token) openApproval();
    else {resetApproval();}
    byId('reports-panel').hidden = ![3,12].includes(index);
    byId('reports-hours').hidden = index !== 3;
    byId('reports-kol').hidden = index !== 12;
    if(index!==3){reportCompaniesVersion++;invalidateReport();}
    if ([3,12].includes(index)) openReports();
    byId('accruals-panel').hidden = index !== 2;
    if(index === 2 && token) openAccruals();
    byId('upload-panel').hidden = ![6,10].includes(index);
    if ([6,10].includes(index)) setWorkspaceTab('upload',index === 10 ? 'history' : 'file');
    if ([6,10].includes(index) && token) { loadAttendanceHistory(); loadMatchingRegistry(); }
    document.querySelectorAll('nav [data-page]').forEach(button => {
        if (Number(button.dataset.page) === index) button.setAttribute('aria-current','page');
        else button.removeAttribute('aria-current');
    });
}
const mobileMenu = byId('mobileMenu');
mobileMenu.addEventListener('click', () => {
    mobileMenu.setAttribute('aria-expanded', String(mobileMenu.getAttribute('aria-expanded') !== 'true'));
});
document.addEventListener('keydown',event=>{
    if(event.key==='Escape' && mobileMenu.getAttribute('aria-expanded')==='true' && window.matchMedia('(max-width:850px)').matches){
        mobileMenu.setAttribute('aria-expanded','false');
        mobileMenu.focus();
    }
});
document.querySelectorAll('[data-page]').forEach(button => {
    button.addEventListener('click', () => showPage(Number(button.dataset.page)));
});

let registryVersion = 0;
let registryBusy = false;
function resetMatchingRegistry() {
    registryVersion++;
    registryDirectory = {employees: [], restaurants: []};
    byId('registry-form').elements.target.replaceChildren();
    byId('matching-registry').hidden = true;
    archiveVersion++;
    partialPanel.hidden = true;
    partialPanel.open = false;
    partialList.replaceChildren();
    byId('registry-form').reset();byId('registry-editor').open=false;byId('registry-stale').setAttribute('aria-pressed','false');
    byId('registry-rows').replaceChildren();
    byId('registry-list-search').value = '';
    byId('registry-list-empty').hidden = true;
    byId('registry-history').replaceChildren();
    byId('registry-history-table').hidden=true;byId('registry-history-empty').hidden=true;
    byId('registry-status').textContent = '';
}
let registryDirectory = {employees: [], restaurants: []};
function updateRegistryChoices(selected = '') {
    const form = byId('registry-form');
    const kind = form.elements.kind.value;
    const search = byId('registry-search').value.trim().toLocaleLowerCase('ru');
    const target = form.elements.target;
    target.replaceChildren(new Option('Выберите значение', ''));
    for (const item of registryDirectory[kind]) {
        const label = kind === 'employees' ? [item.full_name, item.personnel_number, 'ID '+item.id].filter(Boolean).join(' — ') : item.name;
        if (!search || label.toLocaleLowerCase('ru').includes(search) || item.id === selected)
            target.add(new Option(label, item.id));
    }
    target.value = selected;
}
function openRegistryEntry(kind, source, target = '') {
    showPage(5);
    setWorkspaceTab('settings','matching');
    const form = byId('registry-form');
    form.elements.kind.value = kind;
    form.elements.source.value = source;
    byId('registry-search').value = '';
    updateRegistryChoices(target);
    byId('registry-editor').open=true;form.elements.target.focus();
}
function renderMatchingRegistry(data) {
    registryDirectory = {employees: data.employees || [], restaurants: data.restaurants || []};
    updateRegistryChoices(byId('registry-form').elements.target.value);
    const rows = byId('registry-rows');
    rows.replaceChildren();
    const kindLabel = kind => kind === 'employees' ? 'Сотрудник' : 'Ресторан';
    for (const entry of data.entries) {
        if (['employees','restaurants'].includes(settingsSection) && entry.kind !== settingsSection) continue;
        const row = rows.insertRow();
        const target = registryDirectory[entry.kind]?.find(item => String(item.id) === String(entry.target));
        const targetLabel = target ? (entry.kind === 'employees' ? [target.full_name, target.personnel_number].filter(Boolean).join(' · ') : target.name) : '—';
        const values = [kindLabel(entry.kind), entry.source, entry.target, targetLabel, entry.stale ? 'Устарело — требуется замена' : 'Активно'];
        row.dataset.search = values.join(' ');row.dataset.stale=String(!!entry.stale);
        for (const [index,value] of values.entries()) {
            const cell=row.insertCell();
            if(index===4){const badge=document.createElement('span');badge.className='badge '+(entry.stale?'warn':'ok');badge.textContent=value;cell.append(badge);}
            else cell.textContent=value;
        }
        const actions = row.insertCell();
        const edit = document.createElement('button');
        edit.type = 'button'; edit.textContent = 'Изменить';
        edit.onclick = () => openRegistryEntry(entry.kind, entry.source, entry.target);
        const remove = document.createElement('button');
        remove.type = 'button'; remove.textContent = 'Удалить';
        remove.onclick = () => {
            if (window.confirm('Удалить соответствие: ' + entry.source + '?'))
                changeMatchingRegistry('DELETE', {kind: entry.kind, source: entry.source});
        };
        actions.append(edit, remove);
    }
    filterRegistryRows();
    const history = byId('registry-history');
    history.replaceChildren();
    for (const entry of data.history) {
        const row = history.insertRow();
        for (const value of [kindLabel(entry.kind), entry.source, entry.previous_target,
            entry.new_target, entry.actor_id, entry.created_at?attendanceHistoryDate(entry.created_at):null])
            row.insertCell().textContent = value ?? '—';
    }
    byId('registry-history-table').hidden=!data.history.length;
    byId('registry-history-empty').hidden=!!data.history.length;
}
async function loadMatchingRegistry() {
    const version = ++registryVersion;
    try {
        const data = await api('/api/timesheet/matching', {method: 'GET'});
        if (version !== registryVersion || !token) return;
        renderMatchingRegistry(data);
        byId('matching-registry').hidden = false;
        partialPanel.hidden = false;
        if (settingsSection === 'errors' && partialPanel.open) loadPartialReports();
        byId('registry-status').textContent = '';
    } catch (error) {
        if (version === registryVersion) resetMatchingRegistry();
    }
}
async function changeMatchingRegistry(method, values) {
    if (registryBusy || !token || byId('matching-registry').hidden) return;
    registryBusy = true;
    const version = ++registryVersion;
    const status = byId('registry-status');
    try {
        const data = await api('/api/timesheet/matching', {method, body: JSON.stringify(values)});
        if (version !== registryVersion || !token) return;
        renderMatchingRegistry(data);
        byId('registry-form').reset();byId('registry-editor').open=false;
        if (['employees','restaurants'].includes(settingsSection)) byId('registry-form').elements.kind.value = settingsSection;
        updateRegistryChoices();
        clearAttendancePreview();
        status.textContent = 'Изменения сохранены';
        if (partialPanel.open) await loadPartialReports();
    } catch (error) {
        if (version === registryVersion) status.textContent = values.source + ' · ' + error.message;
    } finally { registryBusy = false; }
}
function filterRegistryRows() {
    const query = byId('registry-list-search').value.trim().toLocaleLowerCase('ru');
    let visible = 0;
    for (const row of byId('registry-rows').rows) {
        row.hidden = !row.dataset.search.toLocaleLowerCase('ru').includes(query)||(byId('registry-stale').getAttribute('aria-pressed')==='true'&&row.dataset.stale!=='true');
        if (!row.hidden) visible++;
    }
    byId('registry-list-empty').hidden = visible > 0;byId('registry-list-table').hidden=visible===0;
}
byId('registry-add').addEventListener('click',()=>{
    const form=byId('registry-form');form.reset();byId('registry-search').value='';
    if(['employees','restaurants'].includes(settingsSection))form.elements.kind.value=settingsSection;
    updateRegistryChoices();byId('registry-editor').open=true;form.elements.source.focus();
});
byId('registry-stale').addEventListener('click',()=>{const b=byId('registry-stale');b.setAttribute('aria-pressed',String(b.getAttribute('aria-pressed')!=='true'));filterRegistryRows();});
byId('registry-audit-link').addEventListener('click',()=>{setWorkspaceTab('settings','audit');loadMatchingRegistry();});
byId('registry-list-search').addEventListener('input', filterRegistryRows);
byId('registry-search').addEventListener('input', () => updateRegistryChoices());
byId('registry-form').elements.kind.addEventListener('change', () => {
    byId('registry-search').value = '';
    updateRegistryChoices();
});
byId('registry-refresh').addEventListener('click', loadMatchingRegistry);
byId('registry-form').addEventListener('submit', event => {
    event.preventDefault();
    changeMatchingRegistry('POST', Object.fromEntries(new FormData(event.currentTarget)));
});

const paymentApi = '/api/timesheet/payment-registers';
const paymentStates = {draft:'Черновик',reserved:'Резерв',approved:'Утверждён',confirmed:'Выплачен',cancelled:'Отменён',
    pending:'На согласовании HR', rejected:'Отклонено'};
const paymentActions = {reserve:'Зарезервировать',approve:'Утвердить HR',confirm:'Подтвердить выплату',cancel:'Отменить'};
let paymentVersion = 0, paymentDetailsVersion = 0, paymentSelection, paymentPolicy, paymentAccountRows = [];
let paymentRequests = new WeakMap();
let registerPreviewVersion=0,registerPreview=null;
let paymentCanApprove = false;
function resetPayments() {
    paymentVersion++;
    paymentDetailsVersion++;
    clearRegisterPreview();
    byId('payment-register-meta').replaceChildren();
    byId('payment-events-empty').hidden=true;
    byId('payment-register-unit').value='all';
    paymentSelection = undefined;
    paymentPolicy = undefined;
    paymentPolicySettings = null;
    paymentPolicyForm.hidden = true;
    byId('settings-payment-policy').textContent = '';
    paymentAccountRows = [];
    paymentCanApprove = false;
    paymentRequests = new WeakMap();
    paymentSupplementRows = [];
    resetSupplementWorkspace();
    paymentCompanyNames = new Map();paymentDirectoryCompanies=[];
    closeFinanceForms();resetDirectories();
    for(const id of ['payment-extra-month','payment-extra-search','payment-extra-state','payment-company-search','payment-company-state','payment-extra-territory','payment-extra-restaurant'])byId(id).value='';
    byId('payment-extra-empty').hidden=true;
    byId('payment-company-empty').hidden=true;
    for (const id of ['payment-panel','register-panel','payment-companies']) byId(id).querySelectorAll('form').forEach(form => form.reset());
    for (const id of ['payment-account-rows','payment-register-rows','payment-line-rows','payment-events','payment-actions','payment-company-rows','payment-supplement-rows']) {
        byId(id).replaceChildren();
    }
    for (const id of ['payment-policy','payment-register-title','payment-status','payment-dialog-status','register-totals']) byId(id).textContent = '';
    for (const id of ['payment-total','payment-paid','payment-reserved','payment-available']) byId(id).textContent = '—';
    for (const id of ['payment-create','payment-companies','payment-extra-new','payment-supplement-decision','register-list','legacy-period-panel']) byId(id).hidden = true;
    for (const id of ['payment-create','payment-coefficient-form']) byId(id).elements.company_id.replaceChildren();
    for (const id of ['register-company','payment-account-restaurant']) byId(id).replaceChildren(new Option('Все',''));
    updatePaymentSelection();
    for(const id of ['register-search','register-state','register-from','register-to','register-month'])byId(id).value='';byId('register-empty').hidden=true;
    renderPaymentSection('due');
    if (byId('payment-details').open) byId('payment-details').close();
    byId('payment-summary').hidden = true;
    byId('register-create-details').hidden = true;
    byId('register-create-details').open = false;
    paymentRegisterRows = [];
    legacyPeriodVersion++;
    byId('legacy-period-rows').replaceChildren();
    byId('legacy-period-form').hidden = true;
    byId('legacy-period-next').hidden = true;
    byId('legacy-period-status').textContent = '';
}
function fillPaymentRow(target, fields) {
    const row = target.insertRow();
    for (const value of fields) row.insertCell().textContent = value ?? '—';
    return row;
}
function paymentCents(value) {
    const [whole,fraction=''] = String(value ?? '0').split('.');
    return BigInt(whole + fraction.padEnd(2,'0'));
}
function formatPaymentCents(cents) {
    const n = cents < 0n ? -cents : cents;
    return (cents < 0n ? '−' : '') + (n / 100n).toLocaleString('ru-RU') + ',' + String(n % 100n).padStart(2,'0') + ' ₽';
}
function paymentAmount(value) {return value.trim().replace(',', '.');}
function paymentFields(form) {return Object.fromEntries(new FormData(form));}
function rememberPaymentRequest(form, body, key, scope='') {
    const signature = JSON.stringify([scope,body]);
    const prior = paymentRequests.get(form);
    const id = prior?.signature === signature ? prior.id : crypto.randomUUID();
    paymentRequests.set(form,{signature,id});
    return {...body,[key]:id};
}
async function savePayment(form, path, body) {
    const currentToken = token;
    const button = form.querySelector('button[type=submit]');
    button.disabled = true;
    try {
        const response = await api(path,{body:JSON.stringify(body)});
        if (token !== currentToken) return;
        paymentRequests.delete(form);
        form.reset();
        if(['payment-company-form','payment-coefficient-form'].includes(form.id))closeFinanceForms();
        await openPayments();
        if (token !== currentToken) return;
        if (response.id && (path === paymentApi || path.endsWith('/transition'))) {
            await openPaymentRegister(response.id);
        }
        if (token === currentToken) paymentStatus('Операция сохранена');
    } catch (error) {
        if (token === currentToken) paymentStatus(error.message);
    } finally {
        button.disabled = false;
    }
}
let paymentRegisterRows = [];
function paymentStatus(value) {
    byId('payment-status').textContent = value;
    byId('payment-dialog-status').textContent = value;
}
function renderPaymentRegisters() {
    const target = byId('payment-register-rows');
    target.replaceChildren();
    const state = byId('register-state').value, company = byId('register-company').value;
    const search = byId('register-search').value.trim().replace(/^№\s*/,'').toLocaleLowerCase('ru');
    const from = byId('register-from').value, to = byId('register-to').value,month=byId('register-month').value;
    const matches = paymentRegisterRows.filter(r => (!state || r.state === state) && (!company || String(r.company_id) === company) &&
        [r.id,r.company_name,r.current_company_name,r.created_by,r.creator_name].join(' ').toLocaleLowerCase('ru').includes(search) &&
        (paymentSection!=='history'||r.state==='confirmed') && (!month||(r.actual_date||r.planned_date).startsWith(month)) && (!from || (r.actual_date||r.planned_date) >= from) && (!to || (r.actual_date||r.planned_date) <= to));
    for (const register of matches) {
        const row = fillPaymentRow(target,['№'+register.id,registerDisplayDate(register.actual_date || register.planned_date),register.company_name ?? register.current_company_name ?? paymentCompanyNames.get(String(register.company_id)),
            register.employee_count??(register.lines?new Set(register.lines.map(l=>l.user_id)).size:'—'),
            registerDisplayMoney(register.state==='draft'?register.requested_total:register.amount),paymentStates[register.state],register.creator_name??register.created_by,register.confirmer_name??register.confirmed_by,null]);
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = 'Открыть №' + register.id;
        button.className = 'quiet';
        button.addEventListener('click', () => openPaymentRegister(register.id));
        row.cells[4].classList.add('numeric');
        const badge=document.createElement('span');badge.className='badge '+({draft:'info',reserved:'warn',approved:'info',confirmed:'ok',cancelled:'err'}[register.state]||'info');const dot=document.createElement('i');dot.setAttribute('aria-hidden','true');badge.append(dot,document.createTextNode(paymentStates[register.state]||register.state));row.cells[5].replaceChildren(badge);
        row.cells[8].replaceChildren(button);
        if(register.created_at){const small=document.createElement('small');small.textContent=registerDisplayDate(register.created_at);row.cells[0].append(small);}
        if(register.coefficient){const small=document.createElement('small');small.textContent='Коэффициент '+formatDirectoryCoefficient(register.coefficient);row.cells[2].append(small);}
    }
    byId('register-empty').hidden=!!matches.length;
    byId('register-list').hidden=!matches.length;
}
byId('payment-close').addEventListener('click',() => byId('payment-details').close());
byId('register-search').addEventListener('input',renderPaymentRegisters);
for (const id of ['register-state','register-from','register-to','register-company','register-month']) byId(id).addEventListener('change',renderPaymentRegisters);
byId('register-refresh').addEventListener('click',openPayments);
for (const state of ['draft','reserved','approved','confirmed','cancelled']) {
    byId('register-state').add(new Option(paymentStates[state],state));
}

const paymentPolicyForm = byId('payment-policy-form');
let paymentPolicySettings = null;
function renderPaymentPolicy(data) {
    paymentPolicySettings = data;
    const paused = data.hold?.paused === true;
    const text = !data.configured ? 'Финансовая политика выключена. Требуется утверждённая настройка.' :
        paused ? 'Проведение выплат приостановлено.' : 'Утверждённая политика действует.';
    byId('settings-payment-policy').textContent = [text,data.hold?.reason,
        data.hold ? 'Автор №' + data.hold.actor_id + ' · ' + data.hold.created_at : ''].filter(Boolean).join(' ');
    paymentPolicyForm.hidden = !data.configured;
    paymentPolicyForm.querySelector('button').textContent = paused ? 'Возобновить проведение' : 'Приостановить проведение';
}
async function loadPaymentPolicy() {
    const session = token;
    try {
        const data = await api(paymentApi+'/policy',{method:'GET'});
        if (session === token) renderPaymentPolicy(data);
    } catch (error) {
        if (session === token) byId('settings-payment-policy').textContent = error.message;
    }
}
paymentPolicyForm.addEventListener('submit',async event => {
    event.preventDefault();
    if (!paymentPolicySettings?.configured) return;
    const button = event.submitter, session = token;
    button.disabled = true;
    try {
        const data = await api(paymentApi+'/policy',{body: JSON.stringify({
            paused: paymentPolicySettings.hold?.paused !== true, reason: paymentPolicyForm.elements.reason.value
        })});
        if (session !== token) return;
        paymentPolicyForm.reset();
        renderPaymentPolicy(data);
        await openPayments();
    } catch (error) {
        if (session === token) byId('settings-payment-policy').textContent = error.message;
    } finally {button.disabled = false;}
});

let paymentCompanyNames = new Map();
let paymentDirectoryCompanies=[];
let paymentSupplementRows = [];
let supplementEmployees=[],supplementKinds=[],supplementCanCreate=false,supplementCanDecide=false,supplementEditing=null,supplementSelected=null,supplementAction=null;
const supplementLabels={draft:'Черновик',returned:'Возвращена на доработку',pending:'На согласовании HR',approved:'Согласована',rejected:'Отклонена'};
let paymentSection = 'due';
function renderPaymentSection(section) {
    const changed=paymentSection!==section;
    if(changed&&paymentSection==='history')byId('register-state').value='';
    paymentSection = section;
    byId('payment-overview').hidden = section !== 'due';
    byId('payment-extras').hidden = !['extras','pending'].includes(section);
    if(!byId('payment-panel').hidden){
        const registerMode=['registers','history'].includes(section);
        byId(registerMode?'payment-register-slot':'register-standalone-slot').append(byId('register-panel'));
        byId('register-panel').hidden=!registerMode;
        byId('register-list-title').textContent=section==='history'?'Подтверждённые выплаты':'Реестры и резервы';
        byId('register-create-details').hidden=section==='history'||!paymentCanApprove;
        byId('register-create-details').open=false;
        byId(registerMode?'register-create-slot':'payment-overview').append(byId('payment-create'));
    }
    byId('payment-extras-title').textContent = section === 'pending' ? 'Заявки на согласовании' : 'Заявки на дополнительные выплаты';
    for (const button of document.querySelectorAll('[data-pay-section]')) {
        if (button.dataset.paySection === section) button.setAttribute('aria-current','page');
        else button.removeAttribute('aria-current');
    }
    renderPaymentExtras();
    if(['registers','history'].includes(section)){
        if(changed)byId('register-state').value=section==='history'?'confirmed':'';
        byId('register-state').disabled=section==='history';
        renderPaymentRegisters();
    }else byId('register-state').disabled=false;
}
for (const button of document.querySelectorAll('[data-pay-section]')) {
    button.addEventListener('click',()=>{renderPaymentSection(button.dataset.paySection);if(['registers','history'].includes(button.dataset.paySection)&&token)openPayments();});
}

function renderPaymentExtras(){
    const rows=byId('payment-supplement-rows');
    rows.replaceChildren();
    const month=byId('payment-extra-month').value, restaurant=byId('payment-extra-restaurant').value;
    const search=byId('payment-extra-search').value.trim().replace(/^№\s*/,'').toLocaleLowerCase('ru');
    const state=paymentSection==='pending'?'pending':byId('payment-extra-state').value;
    byId('payment-extra-state-field').hidden=paymentSection==='pending';
    for(const item of paymentSupplementRows){
        if(!territoryMatches(item.restaurant_key,'payment-extra-territory') || (restaurant&&restaurant!==item.restaurant_key) ||
           (month&&!item.month_start.startsWith(month)) || (state&&item.state!==state) ||
           (search&&![item.id,item.user_id,item.full_name].join(' ').toLocaleLowerCase('ru').includes(search)))continue;
        const row=fillPaymentRow(rows,[item.full_name||'ID '+item.user_id,item.restaurant_name,item.month_start.slice(5,7)+'.'+item.month_start.slice(0,4),item.kind_name||'—',registerDisplayMoney(item.amount),supplementLabels[item.state]||item.state,item.creator_name||item.created_by,null]);
        row.cells[4].classList.add('numeric');
        const badge=document.createElement('span');
        badge.className='badge '+({approved:'ok',pending:'warn',rejected:'err',returned:'err'}[item.state]||'info');
        const dot=document.createElement('i');dot.setAttribute('aria-hidden','true');
        badge.append(dot,document.createTextNode(supplementLabels[item.state]||item.state));row.cells[5].replaceChildren(badge);
        const button=document.createElement('button');button.type='button';button.className='quiet';button.innerHTML='<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-5-5 5 5-5 5"/></svg>Открыть заявку';button.onclick=()=>openSupplementDetail(item);row.cells[7].replaceChildren(button);
    }
    const empty=byId('payment-extra-empty');
    empty.hidden=rows.rows.length>0;
    empty.textContent='Нет заявок по выбранным условиям.';
}
function resetSupplementWorkspace(){
    supplementEmployees=[];supplementKinds=[];supplementCanCreate=false;supplementCanDecide=false;
    supplementEditing=null;supplementSelected=null;supplementAction=null;
    for(const id of ['payment-extra-editor','payment-extra-detail'])if(byId(id).open)byId(id).close();
    for(const id of ['payment-extra-fields','payment-extra-actions','payment-extra-history','payment-extra-title','payment-extra-editor-status','payment-extra-decision-status'])byId(id).replaceChildren();
    for(const key of ['restaurant_key','user_id','kind_id'])byId('payment-supplement').elements[key].replaceChildren();
}
function supplementEditable(item){return supplementCanCreate&&['draft','returned'].includes(item.state);}
function fillSupplementEmployees(selected=''){
    const form=byId('payment-supplement');
    form.elements.user_id.replaceChildren(new Option('Выберите сотрудника',''),...supplementEmployees.filter(e=>e.restaurant_key===form.elements.restaurant_key.value).map(e=>new Option(e.full_name,String(e.user_id))));
    form.elements.user_id.value=selected;
}
function openSupplementEditor(item=null){
    if(!supplementCanCreate||(item&&!supplementEditable(item)))return;
    if(byId('payment-extra-detail').open)byId('payment-extra-detail').close();
    const form=byId('payment-supplement');form.reset();paymentRequests.delete(form);supplementEditing=item;
    form.elements.restaurant_key.replaceChildren(new Option('Выберите ресторан',''),...[...restaurantNames].map(([key,name])=>new Option(name,key)));
    form.elements.restaurant_key.value=item?.restaurant_key||'';
    fillSupplementEmployees(item?String(item.user_id):'');
    form.elements.kind_id.replaceChildren(new Option('Выберите вид',''),...supplementKinds.filter(k=>k.active).map(k=>new Option(k.name,k.id)));
    form.elements.kind_id.value=item?.kind_id||'';
    form.elements.month.value=item?.month_start.slice(0,7)||dateInput.value.slice(0,7);
    form.elements.amount.value=item?.amount||'';form.elements.planned_date.value=item?.planned_date||'';form.elements.reason.value=item?.comment||'';
    byId('payment-extra-editor-title').textContent=item?'Редактировать заявку':'Добавить выплату';
    byId('payment-extra-editor-status').textContent='';byId('payment-extra-editor').showModal();
}
function openSupplementDetail(item){
    supplementSelected=item;supplementAction=null;
    byId('payment-extra-title').textContent=(item.full_name||'ID '+item.user_id)+' · №'+item.id;
    const fields=byId('payment-extra-fields');fields.replaceChildren();
    for(const [label,value] of [['Сумма',item.amount+' ₽'],['Вид',item.kind_name],['Ресторан',item.restaurant_name],['Период',item.month_start],['Статус',supplementLabels[item.state]],['Создал',item.creator_name||item.created_by],['Дата создания',item.created_at],['Предполагаемая дата',item.planned_date],['Обоснование',item.comment]]){
        const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent=value??'—';fields.append(dt,dd);
    }
    const history=byId('payment-extra-history');history.replaceChildren();
    for(const event of item.history||[]){const line=document.createElement('p');line.textContent=[event.created_at,event.actor_name,({create:'Черновик создан',edit:'Заявка обновлена',submit:'Отправлена HR'})[event.action]||supplementLabels[event.action],event.comment].filter(Boolean).join(' · ');history.append(line);}
    if(!history.children.length){const line=document.createElement('p');line.textContent=[item.created_at,'Создана',item.decided_at,item.decision_reason].filter(Boolean).join(' · ')||'История прежних заявок не детализирована';history.append(line);}
    const actions=byId('payment-extra-actions');actions.replaceChildren();byId('payment-supplement-decision').hidden=true;
    const add=(label,fn)=>{const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=fn;actions.append(b);};
    const choose=action=>{supplementAction=action;const f=byId('payment-supplement-decision');f.reset();f.elements.reason.required=['returned','rejected'].includes(action);f.hidden=false;byId('payment-extra-decision-status').textContent='';};
    if(supplementEditable(item)){add('Редактировать',()=>openSupplementEditor(item));add('Отправить HR',()=>choose('submit'));}
    if(supplementCanDecide&&item.state==='pending'){add('Согласовать',()=>choose('approved'));add('Вернуть на доработку',()=>choose('returned'));add('Отклонить',()=>choose('rejected'));}
    if(!byId('payment-extra-detail').open)byId('payment-extra-detail').showModal();
}
byId('payment-extra-new').addEventListener('click',()=>openSupplementEditor());
byId('payment-supplement').elements.restaurant_key.addEventListener('change',()=>fillSupplementEmployees());
byId('payment-supplement').addEventListener('submit',async e=>{
    e.preventDefault();const form=e.currentTarget,button=e.submitter,revision=sessionRevision,item=supplementEditing;
    const fields=paymentFields(form),body={restaurant_key:fields.restaurant_key,user_id:Number(fields.user_id),month_start:fields.month+'-01',kind_id:fields.kind_id,amount:paymentAmount(fields.amount),planned_date:fields.planned_date||null,reason:fields.reason};
    button.disabled=true;
    try{
        await api(paymentApi+'/supplements'+(item?'/'+item.id+'/edit':''),{body:JSON.stringify(item?{...body,revision:item.revision}:rememberPaymentRequest(form,body,'request_id'))});
        if(revision!==sessionRevision)return;
        paymentRequests.delete(form);byId('payment-extra-editor').close();await openPayments();
        if(revision===sessionRevision)paymentStatus('Черновик сохранён');
    }catch(error){if(revision===sessionRevision)byId('payment-extra-editor-status').textContent=error.message;}finally{button.disabled=false;}
});
byId('payment-supplement-decision').addEventListener('submit',async e=>{
    e.preventDefault();const item=supplementSelected,action=supplementAction,button=e.submitter,revision=sessionRevision;
    if(!item||!action)return;
    button.disabled=true;
    try{
        await api(paymentApi+'/supplements/'+item.id+(action==='submit'?'/submit':'/decision'),{body:JSON.stringify({revision:item.revision,reason:e.currentTarget.elements.reason.value,decision:action})});
        if(revision!==sessionRevision)return;
        byId('payment-extra-detail').close();await openPayments();
        if(revision===sessionRevision)paymentStatus('Решение сохранено');
    }catch(error){if(revision===sessionRevision)byId('payment-extra-decision-status').textContent=error.message;}finally{button.disabled=false;}
});
let directoryVersion=0,kindRows=[],directorySelection=null;
function resetDirectories(){
    directoryVersion++;kindRows=[];directorySelection=null;
    byId('kind-rows').replaceChildren();byId('kind-status').textContent='';byId('kind-add').hidden=true;
    byId('kind-search').value='';byId('directory-form').reset();byId('directory-status').textContent='';
    if(byId('directory-editor').open)byId('directory-editor').close();
}
function renderKinds(){
    const body=byId('kind-rows');body.replaceChildren();
    const search=byId('kind-search').value.trim().toLocaleLowerCase('ru');
    for(const item of kindRows){
        if(!item.name.toLocaleLowerCase('ru').includes(search))continue;
        const row=fillPaymentRow(body,[item.name,item.active?'Активен':'Деактивирован',null]);
        const badge=document.createElement('span');badge.className='badge '+(item.active?'ok':'warn');badge.textContent=row.cells[1].textContent;row.cells[1].replaceChildren(badge);
        const button=document.createElement('button');button.type='button';button.textContent='Редактировать';button.onclick=()=>openDirectory('kind',item);row.cells[2].replaceChildren(button);
    }
    byId('kind-status').textContent=body.rows.length?'':'Виды не найдены';
}
async function loadKinds(){
    const version=++directoryVersion;
    kindRows=[];byId('kind-rows').replaceChildren();byId('kind-add').hidden=true;byId('kind-status').textContent='Загрузка…';
    try{
        const result=await api(paymentApi+'/supplement-kinds',{method:'GET'});
        if(version!==directoryVersion||!token)return;
        kindRows=result.kinds||[];byId('kind-add').hidden=false;renderKinds();
    }catch(error){if(version===directoryVersion&&token)byId('kind-status').textContent=error.message;}
}
function openDirectory(kind,item=null){
    if(!token||byId('future-panel').hidden)return;
    const form=byId('directory-form');form.reset();directorySelection={kind,item};
    byId('directory-title').textContent=kind==='company'?'Карточка компании':item?'Редактировать вид выплаты':'Добавить вид выплаты';
    byId('directory-company-fields').hidden=kind!=='company';form.elements.name.maxLength=kind==='company'?150:90;
    form.elements.name.value=item?.name||'';form.elements.tax_id.value=item?.tax_id||'';form.elements.comment.value=item?.comment||'';form.elements.active.checked=item?.active??true;
    byId('directory-status').textContent='';byId('directory-editor').showModal();
}
byId('kind-search').addEventListener('input',renderKinds);
byId('kind-add').addEventListener('click',()=>openDirectory('kind'));
byId('directory-form').addEventListener('submit',async e=>{
    e.preventDefault();const selection=directorySelection,revision=sessionRevision,form=e.currentTarget,button=e.submitter;
    if(!selection||!token)return;
    const {kind,item}=selection,body={name:form.elements.name.value,active:form.elements.active.checked};
    if(item)body.revision=item.revision;
    if(kind==='company'){body.tax_id=form.elements.tax_id.value;body.comment=form.elements.comment.value;}
    const path=paymentApi+(kind==='company'?'/companies':'/supplement-kinds')+(item?'/'+encodeURIComponent(item.id)+'/edit':'');
    button.disabled=true;
    try{
        await api(path,{body:JSON.stringify(body)});
        if(revision!==sessionRevision||directorySelection!==selection)return;
        byId('directory-editor').close();directorySelection=null;
        if(kind==='company')await openPayments();else await loadKinds();
    }catch(error){if(revision===sessionRevision&&directorySelection===selection)byId('directory-status').textContent=error.message;}
    finally{button.disabled=false;}
});
function formatDirectoryCoefficient(value){
    if(value==null||value==='')return '—';
    const text=String(value),match=/^(\d+)(?:\.(\d+))?$/.exec(text);
    return match?match[1]+','+(match[2]||'').replace(/0+$/,'').padEnd(2,'0'):text;
}
function renderCompanyDirectory(){
    const body=byId('payment-company-rows'),history=settingsSection==='coefficients';
    body.replaceChildren();
    byId('payment-company-history').querySelector('.tablebox').scrollLeft=0;
    byId('payment-company-history').dataset.mode=history?'coefficients':'companies';
    const headers=history?['Компания','Коэффициент','Действует с','Дата записи','Автор (ID)','Действия']:['Компания','ИНН','Коэффициент','Статус','Изменил (ID)','Действия'];
    const header=body.closest('table').tHead.rows[0];
    header.replaceChildren(...headers.map(label=>{
        const th=document.createElement('th');th.scope='col';th.textContent=label;return th;
    }));
    const date=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
    for(const company of paymentDirectoryCompanies){
        const versions=[...(company.history||[])].sort((a,b)=>String(b.from).localeCompare(String(a.from)));
        const current=versions.find(item=>item.from&&item.from<=date);
        for(const item of history?versions:[current||{}]){
            const row=fillPaymentRow(body,history
                ?[company.name,formatDirectoryCoefficient(item.coefficient),item.from?attendanceHistoryDate(item.from):null,item.created_at?attendanceHistoryDate(item.created_at):null,item.created_by,null]
                :[company.name,company.tax_id,formatDirectoryCoefficient(item.coefficient),company.active?'Активна':'Неактивна',company.updated_by??company.created_by,null]);
            row.cells[history?1:2].classList.add('numeric');
            const name=document.createElement('strong'),id=document.createElement('small');name.textContent=company.name;id.textContent='№'+company.id;row.cells[0].replaceChildren(name,id);
            if(!history){
                const badge=document.createElement('span');badge.className='badge '+(company.active?'ok':'warn');
                const dot=document.createElement('i');dot.setAttribute('aria-hidden','true');
                badge.append(dot,document.createTextNode(row.cells[3].textContent));row.cells[3].replaceChildren(badge);
            }
            const edit=document.createElement('button');edit.type='button';edit.className='quiet';
            edit.textContent=history&&company.active?'Добавить версию':'Карточка';
            edit.onclick=()=>{
                if(history&&company.active){
                    const form=byId('payment-coefficient-form');
                    if(form.hidden)byId('payment-coefficient-add').click();
                    if(!form.hidden){form.elements.company_id.value=String(company.id);form.elements.coefficient.focus();}
                }else openDirectory('company',company);
            };
            row.cells[5].replaceChildren(edit);
            row.dataset.search=(company.name+' '+company.id+' '+(company.tax_id||'')).toLocaleLowerCase('ru');
            row.dataset.state=company.active?'active':'inactive';
        }
    }
    filterPaymentCompanies();
}
function filterPaymentCompanies(){
    const search=byId('payment-company-search').value.trim().toLocaleLowerCase('ru').replace(/^№\s*/,'');
    const state=byId('payment-company-state').value;
    let visible=0;
    for(const row of byId('payment-company-rows').rows){
        row.hidden=!!(search&&!row.dataset.search.includes(search)||state&&state!==row.dataset.state);
        if(!row.hidden)visible++;
    }
    byId('payment-company-empty').hidden=visible>0;
}
byId('payment-extra-territory').addEventListener('change',()=>{
    refreshTerritoryRestaurants('payment-extra-territory','payment-extra-restaurant');renderPaymentExtras();
});
for(const id of ['payment-extra-restaurant','payment-extra-month','payment-extra-search','payment-extra-state'])
    byId(id).addEventListener('input',renderPaymentExtras);
for(const id of ['payment-company-search','payment-company-state'])
    byId(id).addEventListener('input',filterPaymentCompanies);

function visiblePaymentSelection() {
    return [...byId('payment-account-rows').rows].filter(row => !row.hidden && !row.querySelector('[type=checkbox]').disabled);
}
function updatePaymentSelection() {
    const eligible = visiblePaymentSelection();
    const selected = eligible.filter(row => row.querySelector('[type=checkbox]').checked);
    byId('payment-select-all').checked = !!eligible.length && eligible.length === selected.length;
    byId('payment-select-all').indeterminate = selected.length > 0 && selected.length < eligible.length;
    byId('payment-picked').textContent = new Set(selected.map(row => paymentAccountRows[Number(row.dataset.account)].user_id)).size;
    byId('payment-selected-count').textContent = selected.length;
    const amounts=selected.map(row=>paymentAmount(row.querySelector('input[name^=amount]').value));
    byId('payment-picked-total').textContent = amounts.some(value=>!/^\d+(?:\.\d{1,2})?$/.test(value))
        ? 'Проверьте суммы' : formatPaymentCents(amounts.reduce((sum,value)=>sum+paymentCents(value),0n));
}
function filterPaymentAccounts() {
    const month = byId('payment-account-month').value, restaurant = byId('payment-account-restaurant').value;
    const search = byId('payment-account-search').value.trim().toLocaleLowerCase('ru'), debt = byId('payment-account-debt').value;
    for (const row of byId('payment-account-rows').rows) {
        const account = paymentAccountRows[Number(row.dataset.account)];
        row.hidden = !territoryMatches(account.restaurant_key,'payment-account-territory') || (month && !account.month_start.startsWith(month)) ||
            (restaurant && account.restaurant_key !== restaurant) ||
            (search && !matchesEmployeeSearch(account,search,[account.full_name,account.personnel_number])) ||
            (debt === 'open' && Number(account.available) <= 0) ||
            (debt === 'reserved' && Number(account.reserved) <= 0) ||
            (debt === 'closed' && Number(account.debt) !== 0);
        const amount = row.querySelector('input[name^=amount]');
        amount.disabled = row.hidden || row.querySelector('[type=checkbox]').disabled;
    }
    const visibleAccounts = [...byId('payment-account-rows').rows].filter(row => !row.hidden)
        .map(row => paymentAccountRows[Number(row.dataset.account)]);
    byId('payment-account-table').hidden=!visibleAccounts.length;
    byId('payment-account-empty').hidden=!!visibleAccounts.length;
    byId('payment-select-all').disabled=!visiblePaymentSelection().length;
    for (const [id,keys] of Object.entries({total:['total_salary','extra'],paid:['paid'],reserved:['reserved'],available:['available']})) {
        const sum = visibleAccounts.reduce((n,account) => keys.reduce((x,key) => x + paymentCents(account[key]), n),0n);
        byId('payment-' + id).textContent = formatPaymentCents(sum);
    }
    updatePaymentSelection();
}
for (const id of ['payment-account-month','payment-account-restaurant','payment-account-search','payment-account-debt']) {
    byId(id).addEventListener('input',filterPaymentAccounts);
}
byId('payment-account-territory').addEventListener('change',()=>{
    refreshTerritoryRestaurants('payment-account-territory','payment-account-restaurant');filterPaymentAccounts();
});
byId('payment-select-all').addEventListener('change',event => {
    const checked = event.currentTarget.checked;
    for (const row of visiblePaymentSelection()) {
        const checkbox = row.querySelector('[type=checkbox]');
        if (checkbox.checked === checked) continue;
        checkbox.checked = checked;
        checkbox.dispatchEvent(new Event('change'));
    }
    updatePaymentSelection();
});

async function openPayments() {
    clearRegisterPreview();
    const version = ++paymentVersion;
    byId('payment-status').textContent = '';
    const [registers, accounts, companies, supplements] = await Promise.allSettled([
        api(paymentApi,{method:'GET'}), api(paymentApi+'/accounts',{method:'GET'}),
        api(paymentApi+'/companies',{method:'GET'}), api(paymentApi+'/supplements',{method:'GET'})
    ]);
    if (version !== paymentVersion || !token) return;
    for (const id of ['payment-register-rows','payment-account-rows','payment-company-rows','payment-supplement-rows']) byId(id).replaceChildren();
    const privileged = registers.status === 'fulfilled' && accounts.status === 'fulfilled' && companies.status === 'fulfilled';
    for (const id of ['payment-create','payment-companies']) byId(id).hidden = !privileged;
    supplementCanCreate=supplements.value?.can_create===true;
    supplementCanDecide=supplements.value?.can_decide===true;
    supplementEmployees=supplements.value?.employees||[];
    supplementKinds=supplements.value?.kinds||[];
    byId('payment-extra-new').hidden=!supplementCanCreate;
    paymentCanApprove = privileged && registers.value.can_approve;
    byId('payment-policy').textContent = '';
    byId('payment-summary').hidden = !privileged;
    byId('register-list').hidden = !privileged;byId('register-empty').hidden=true;
    byId('register-create-details').hidden = !privileged||paymentSection==='history';
    if (!privileged) byId('register-create-details').open = false;
    byId('legacy-period-panel').hidden = !privileged;
    paymentRegisterRows = [];paymentDirectoryCompanies=[];
    if (!privileged && !byId('register-panel').hidden) paymentStatus(registers.reason?.message || 'Данные выплат недоступны');
    if (privileged) {
        paymentPolicy = registers.value.policy;
        byId('payment-policy').textContent = paymentPolicy ? 'Правило резерва: вниз, коэффициент справочный.' :
            'Финансовая политика выключена. Для проведения выплат требуется утверждённая настройка. Доступны черновики и отмена.';

        paymentRegisterRows = registers.value.registers;
        paymentCompanyNames = new Map(companies.value.companies.map(x=>[String(x.id),x.name]));
        const company = byId('register-company'), selectedCompany = company.value;
        company.replaceChildren(new Option('Все',''),...[...paymentCompanyNames].map(([id,name])=>new Option(name,id)));
        company.value = selectedCompany;
        renderPaymentRegisters();
        const options = companies.value.companies.filter(x => x.active);
        for (const id of ['payment-create','payment-coefficient-form']) {
            byId(id).elements.company_id.replaceChildren(...options.map(x => new Option(x.name,String(x.id))));
        }
        paymentDirectoryCompanies=companies.value.companies;
        renderCompanyDirectory();
        paymentAccountRows = accounts.value.accounts;
        refreshTerritoryRestaurants('payment-account-territory','payment-account-restaurant');
        paymentAccountRows.forEach((account,index) => {
            const row = fillPaymentRow(byId('payment-account-rows'),[null,account.full_name,account.restaurant_name,account.month_start.slice(5,7)+'.'+account.month_start.slice(0,4),
                ...['total_salary','extra','reserved','paid','available'].map(key=>formatPaymentCents(paymentCents(account[key]))),
                account.needs_reconciliation ? 'Требуется сверка исторических выплат' :
                Number(account.debt) < 0 ? 'Переплата ' + String(account.debt).slice(1) + ' ₽ · на рассмотрение HR' :
                'Остаток задолженности ' + formatPaymentCents(paymentCents(account.debt)),null]);
            if(account.personnel_number){const number=document.createElement('small');number.textContent='№ '+account.personnel_number;row.cells[1].append(number);}
            for(let i=4;i<=8;i++)row.cells[i].classList.add('numeric');
            if(account.territory_key){const territory=document.createElement('small');territory.textContent=account.territory_key==='unassigned'?'Без территории':'Территория ТУ №'+account.territory_key;row.cells[2].append(territory);}
            const amount = document.createElement('input');
            amount.name = 'amount-' + index;
            amount.inputMode = 'decimal';
            amount.setAttribute('aria-label','Запросить выплаты сотруднику ' + account.full_name + ' за ' + account.month_start);
            amount.disabled = account.needs_reconciliation || Number(account.available) <= 0;
            if (account.needs_reconciliation) amount.placeholder = 'Требуется сверка';
            row.dataset.account = index;
            const checkbox = document.createElement('input');
            checkbox.type = 'checkbox';
            checkbox.disabled = amount.disabled;
            checkbox.setAttribute('aria-label','Выбрать '+account.full_name+' за '+account.month_start);
            checkbox.addEventListener('change',() => {
                amount.value = checkbox.checked ? String(account.available) : '';
                updatePaymentSelection();
            });
            amount.addEventListener('input',() => {
                checkbox.checked = !!amount.value.trim();
                updatePaymentSelection();
            });
            row.cells[0].replaceChildren(checkbox);
            row.cells[10].replaceChildren(amount);
        });
    }
    paymentSupplementRows = supplements.status === 'fulfilled' ? supplements.value.supplements : [];
    refreshTerritoryRestaurants('payment-extra-territory','payment-extra-restaurant');
    if (supplements.status === 'rejected') byId('payment-status').textContent = supplements.reason.message;
    if (!privileged && paymentSection === 'due') paymentSection = 'extras';
    renderPaymentSection(paymentSection);
    if (privileged) filterPaymentAccounts();
}
function registerDisplayMoney(value){return value==null||value===''||value==='—'?'—':formatPaymentCents(paymentCents(value));}
function registerDisplayDate(value){return value?attendanceHistoryDate(value):'—';}
async function openPaymentRegister(id) {
    const version = ++paymentDetailsVersion;
    const currentToken = token;
    try {
        const register = await api(paymentApi+'/'+id,{method:'GET'});
        if (version !== paymentDetailsVersion || token !== currentToken) return;
        paymentSelection = register;
        const result = byId('payment-details');
        if (!result.open) result.showModal();
        byId('payment-dialog-status').textContent = '';
        byId('payment-register-title').textContent = 'Реестр №' + id + ' · ' + paymentStates[register.state];
        const meta=byId('payment-register-meta');meta.replaceChildren();
        for(const [label,value] of [['Создан',registerDisplayDate(register.created_at)],['Автор (ID)',register.created_by],['Компания',register.company_name??paymentCompanyNames.get(String(register.company_id))],['Коэффициент',formatDirectoryCoefficient(register.coefficient)],['Действует с',registerDisplayDate(register.coefficient_from)],['Плановая дата',registerDisplayDate(register.planned_date)],['Фактическая дата',registerDisplayDate(register.actual_date)],['Подтвердил (ID)',register.confirmed_by],['Номер операции',register.external_reference]]){
            const block=document.createElement('div'),dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent=value??'—';block.append(dt,dd);meta.append(block);
        }
        byId('payment-register-unit').value='all';
        for (const key of ['payment-line-rows','payment-events','payment-actions']) byId(key).replaceChildren();
        byId('payment-transition').hidden = true;
        byId('payment-transition').reset();
        for (const line of register.lines) {
            const row=fillPaymentRow(byId('payment-line-rows'),[line.employee_name ?? line.user_id,line.restaurant_key,line.month_start?line.month_start.slice(5,7)+'.'+line.month_start.slice(0,4):null,
                registerDisplayMoney(line.hourly_rate),line.whole_hours,registerDisplayMoney(register.state==='draft'?line.requested:line.amount),registerDisplayMoney(line.debt_after)]);
            for(let i=3;i<=6;i++)row.cells[i].classList.add('numeric');
        }
        renderRegisterUnit();
        const whole = register.lines.reduce((hours,line) => hours + (line.whole_hours ?? 0),0);
        byId('register-totals').textContent = register.state === 'draft' ? 'Суммы будут проверены при резервировании' :
            'Часы выплаты: ' + whole + ' · ' + (register.state === 'confirmed' ? 'Выплачено' : 'Сумма по реестру') +
            ': ' + (register.lines.some(line => line.amount !== null) ? formatPaymentCents(register.lines.reduce((n,line)=>n+paymentCents(line.amount),0n)) : '—');
        byId('payment-events-empty').hidden=!!register.events.length;
        for (const event of register.events) {
            const row=document.createElement('li'),head=document.createElement('div'),title=document.createElement('strong'),stamp=document.createElement('small');
            head.className='row';title.textContent=paymentActions[event.action]??(event.action==='create'?'Создание':event.action);
            stamp.className='muted';stamp.textContent=registerDisplayDate(event.occurred_at);
            head.append(title,stamp);row.append(head);
            if(event.actor_id!=null){const actor=document.createElement('p');actor.className='muted mini';actor.textContent='Автор №'+event.actor_id;row.append(actor);}
            if(event.note){const note=document.createElement('p');note.textContent=event.note;row.append(note);}
            byId('payment-events').append(row);
        }
        const candidates = {draft:['reserve','cancel'],reserved:['approve','cancel'],approved:['confirm','cancel'],confirmed:[],cancelled:[]};
        for (const action of candidates[register.state]) {
            if (['approve','confirm'].includes(action) && !paymentCanApprove) continue;
            const button = document.createElement('button');
            button.textContent = paymentActions[action];
            if(action!=='cancel')button.className='primary';
            button.disabled = action !== 'cancel' && !paymentPolicy;
            button.addEventListener('click', () => {
                const form = byId('payment-transition');
                form.dataset.action = action;
                form.hidden = false;
                for (const name of ['reason','actual_date','external_reference','amount']) {
                    const field = form.elements[name];
                    const visible = name === 'reason' ? action === 'cancel' : action === 'confirm';
                    field.closest('label').hidden = !visible;
                    field.required = visible;
                }
            });
            byId('payment-actions').append(button);
        }
        if (register.state === 'confirmed' || (register.state === 'approved' && paymentPolicy === register.policy)) {
            for (const [sheet,label] of [['','Скачать Excel реестра'],['hours','Скачать «Выплаты часами»'],
                                         ['reconciliation','Скачать «Финансовая сверка»']]) {
                const button = document.createElement('button');
                button.type = 'button';
                button.textContent = label;
                button.addEventListener('click',async () => {
                    try {
                        const query = sheet ? '?' + new URLSearchParams({sheet}) : '';
                        const file = await api(paymentApi+'/'+id+'/excel'+query,{method:'GET',binary:true});
                        if (token !== currentToken) return;
                        const url = URL.createObjectURL(file), link = document.createElement('a');
                        link.href=url;
                        link.download='payment-register-'+id+(sheet ? '-'+sheet : '')+'.xlsx';
                        link.click();
                        setTimeout(()=>URL.revokeObjectURL(url),1000);
                    } catch(error) {if (token === currentToken) paymentStatus(error.message);}
                });
                byId('payment-actions').append(button);
            }
        }
    } catch(error) {if (token === currentToken) paymentStatus(error.message);}
}
const legacyPeriodForm = byId('legacy-period-form');
let legacyPeriodVersion = 0;
let legacyNext = null;
async function loadLegacyPeriods(before) {
    const version = ++legacyPeriodVersion;
    const status = byId('legacy-period-status'), rows = byId('legacy-period-rows');
    const next = byId('legacy-period-next');
    rows.replaceChildren();
    next.hidden = true;
    status.textContent = 'Загрузка…';
    try {
        const query = before ? '?' + new URLSearchParams({before}) : '';
        const result = await api(paymentApi + '/legacy-periods' + query,{method:'GET'});
        if (version !== legacyPeriodVersion || !token) return;
        legacyNext = result.next_before;
        next.hidden = !legacyNext;
        status.textContent = result.payments.length ? '' : 'Исторических выплат нет';
        for (const item of result.payments) {
            const row = fillPaymentRow(rows,[item.id,item.full_name || '№ ' + item.user_id,
                item.payment_date ?? 'Дата не указана',formatPaymentCents(paymentCents(item.amount)),null]);
            if (item.month_start) {
                row.cells[4].textContent = [item.month_start.slice(0,7),restaurantNames.get(item.restaurant_key) || item.restaurant_key,
                    item.reason,'автор №' + item.created_by,item.created_at].join(' · ');
            } else {
                const button = document.createElement('button');
                button.type = 'button';
                button.textContent = 'Указать период';
                button.onclick = () => {
                    legacyPeriodForm.reset();
                    legacyPeriodForm.hidden = false;
                    legacyPeriodForm.elements.payment_id.value = item.id;
                    legacyPeriodForm.elements.restaurant_key.replaceChildren(new Option('Выберите ресторан',''),
                        ...[...restaurantNames].map(([key,name]) => new Option(name,key)));
                    legacyPeriodForm.elements.restaurant_key.focus();
                };
                row.cells[4].replaceChildren(button);
            }
        }
    } catch (error) {
        if (version === legacyPeriodVersion) status.textContent = error.message;
    }
}
byId('legacy-period-refresh').addEventListener('click',() => loadLegacyPeriods());
byId('legacy-period-next').addEventListener('click',() => loadLegacyPeriods(legacyNext));
legacyPeriodForm.addEventListener('submit',async event => {
    event.preventDefault();
    const button = event.submitter;
    const active = token;
    const fields = paymentFields(legacyPeriodForm);
    button.disabled = true;
    try {
        await api(paymentApi + '/legacy-periods',{body:JSON.stringify({
            payment_id:Number(fields.payment_id),restaurant_key:fields.restaurant_key,
            month_start:fields.month + '-01',reason:fields.reason
        })});
        if (active !== token) return;
        legacyPeriodForm.hidden = true;
        await Promise.all([loadLegacyPeriods(),openPayments()]);
        if (active === token) byId('legacy-period-status').textContent = 'Расчётный период подтверждён';
    } catch (error) {
        if (active === token) byId('legacy-period-status').textContent = error.message;
    } finally { button.disabled = false; }
});

function renderRegisterUnit(){
    const unit=byId('payment-register-unit').value;
    const table=byId('payment-line-rows').closest('table');
    for(const row of table.rows)for(const [i,cell] of [...row.cells].entries())cell.hidden=unit==='rubles'?[3,4].includes(i):unit==='hours'?[5,6].includes(i):false;
}
byId('payment-register-unit').addEventListener('change',renderRegisterUnit);
function clearRegisterPreview(){
    registerPreviewVersion++;registerPreview=null;
    if(byId('payment-preview').open)byId('payment-preview').close();
    for(const id of ['payment-preview-company','payment-preview-policy','payment-preview-summary','payment-preview-rows','payment-preview-status'])byId(id).replaceChildren();
}
function registerInput(){
    const form=byId('payment-create'),data=paymentFields(form);
    const lines=visiblePaymentSelection().filter(row=>row.querySelector('[type=checkbox]').checked).map(row=>{
        const i=Number(row.dataset.account),item=paymentAccountRows[i];
        return {restaurant_key:item.restaurant_key,month_start:item.month_start,user_id:item.user_id,amount:paymentAmount(data['amount-'+i]||'')};
    });
    return {company_id:Number(data.company_id),planned_date:data.planned_date,lines};
}
byId('payment-create').addEventListener('submit',async event=>{
    event.preventDefault();clearRegisterPreview();
    const form=event.currentTarget,body=registerInput(),revision=sessionRevision,version=registerPreviewVersion,button=event.submitter;
    if(!body.lines.length){paymentStatus('Выберите сотрудников к выплате');return;}
    button.disabled=true;
    try{
        const result=await api(paymentApi+'/preview',{body:JSON.stringify(body)});
        if(revision!==sessionRevision||version!==registerPreviewVersion)return;
        registerPreview={body,result};
        byId('payment-preview-company').textContent=result.company_name+' · '+result.planned_date+' · коэффициент '+result.coefficient;
        byId('payment-preview-policy').textContent=(result.policy?'Расчёт по действующей политике.':'Предварительный расчёт: финансовая политика выключена.')+' Коэффициент справочный. Черновик не резервирует деньги; суммы повторно проверяются при резервировании.';
        const sum=key=>formatPaymentCents(result.lines.reduce((n,row)=>n+paymentCents(row[key]),0n));
        byId('payment-preview-summary').append(...[['Сотрудников',new Set(result.lines.map(row=>row.user_id)).size],['Запрошено',sum('requested')],['Расчётная сумма',sum('amount')],['Остаток после резерва',sum('debt_after')]].map(([label,value])=>{
            const div=document.createElement('div'),small=document.createElement('small'),strong=document.createElement('strong');small.textContent=label;strong.textContent=value;div.append(small,strong);return div;
        }));
        for(const line of result.lines)fillPaymentRow(byId('payment-preview-rows'),[line.employee_name,restaurantNames.get(line.restaurant_key)||line.restaurant_key,line.month_start,line.requested,line.hourly_rate,line.whole_hours,line.amount,line.debt_after]);
        byId('payment-preview').showModal();
    }catch(error){if(revision===sessionRevision&&version===registerPreviewVersion)paymentStatus(error.message);}finally{button.disabled=false;}
});
byId('payment-preview-confirm').addEventListener('click',async event=>{
    const preview=registerPreview,revision=sessionRevision,version=registerPreviewVersion,button=event.currentTarget;
    if(!preview)return;
    if(JSON.stringify(registerInput())!==JSON.stringify(preview.body)){byId('payment-preview-status').textContent='Выбор изменился. Вернитесь к суммам и повторите предпросмотр.';return;}
    button.disabled=true;
    try{
        const form=byId('payment-create');
        const body=rememberPaymentRequest(form,{...preview.body,preview_fingerprint:preview.result.fingerprint},'request_id');
        const result=await api(paymentApi,{body:JSON.stringify(body)});
        if(revision!==sessionRevision||version!==registerPreviewVersion)return;
        paymentRequests.delete(form);form.reset();clearRegisterPreview();showPage(9);
        if(result.id)await openPaymentRegister(result.id);
        if(revision===sessionRevision)paymentStatus('Черновик сформирован. Резервирование выполняется отдельно.');
    }catch(error){if(revision===sessionRevision&&version===registerPreviewVersion)byId('payment-preview-status').textContent=error.message;}finally{button.disabled=false;}
});
byId('payment-transition').addEventListener('submit',event => {
    event.preventDefault();
    if (!paymentSelection) return;
    const form = event.currentTarget, data = paymentFields(form);
    const body = {action:form.dataset.action,reason:data.reason,actual_date:data.actual_date,external_reference:data.external_reference,
        amount:paymentAmount(data.amount)};
    const path=paymentApi+'/'+paymentSelection.id+'/transition';
    savePayment(form,path,rememberPaymentRequest(form,body,'operation_id',path));
});
for (const [id,path] of [['payment-company-form','companies'],['payment-coefficient-form','companies']]) {
    byId(id).addEventListener('submit',event => {
        event.preventDefault();
        const form = event.currentTarget, body = paymentFields(form);
        let suffix = '/'+path;
        if (id==='payment-coefficient-form') suffix += '/'+Number(body.company_id)+'/coefficients';
        if (body.coefficient) body.coefficient = paymentAmount(body.coefficient);
        savePayment(form,paymentApi+suffix,body);
    });
}

let workspaceSettings=null,workspaceVersion=0,workspaceAuditVersion=0,workspaceAuditRows=[];
function resetWorkspaceAudit(){
    workspaceAuditVersion++;workspaceAuditRows=[];byId('workspace-audit-rows').replaceChildren();byId('workspace-audit-status').textContent='';
    byId('workspace-audit-search').value='';byId('workspace-audit-category').value='';
}
function resetWorkspaceSettings(){
    workspaceVersion++;workspaceSettings=null;byId('workspace-name').textContent='WOKKER · Табель 2.0';
    for(const id of ['workspace-general-form','workspace-options-form']){byId(id).reset();byId(id).hidden=true;}
    for(const id of ['workspace-general-status','workspace-options-status'])byId(id).textContent='';
    resetWorkspaceAudit();
}
function renderWorkspaceSettings(data){
    workspaceSettings=data;byId('workspace-name').textContent=data.name;
    const general=byId('workspace-general-form'),options=byId('workspace-options-form');
    general.elements.name.value=data.name;general.elements.month.value=data.default_month?.slice(0,7)||'';
    options.elements.suggestions.checked=data.suggestions===true;
    general.hidden=options.hidden=data.can_manage!==true;
    for(const id of ['workspace-general-status','workspace-options-status'])byId(id).textContent=data.can_manage?'':'Изменять настройки может только супер-администратор.';
}
async function loadWorkspaceSettings(initial=false){
    const version=++workspaceVersion,session=sessionRevision;
    workspaceSettings=null;
    for(const id of ['workspace-general-form','workspace-options-form'])byId(id).hidden=true;
    try{
        const data=await api('/api/timesheet/workspace',{method:'GET'});
        if(version!==workspaceVersion||session!==sessionRevision||!token)return;
        if(typeof data.name!=='string'||typeof data.suggestions!=='boolean'||!Number.isInteger(data.revision))throw Error('Настройки недоступны');
        renderWorkspaceSettings(data);
        if(initial&&data.default_month)dateInput.value=data.default_month;
    }catch(error){if(version===workspaceVersion&&session===sessionRevision&&token&&!initial)for(const id of ['workspace-general-status','workspace-options-status'])byId(id).textContent=error.message;}
}
for(const [id,status] of [['workspace-general-form','workspace-general-status'],['workspace-options-form','workspace-options-status']]){
    byId(id).addEventListener('submit',async e=>{
        e.preventDefault();const current=workspaceSettings,session=sessionRevision,version=workspaceVersion,button=e.submitter;
        if(!current?.can_manage||!token)return;
        const body={name:current.name,default_month:current.default_month,suggestions:current.suggestions,revision:current.revision};
        if(id==='workspace-general-form'){body.name=e.currentTarget.elements.name.value;body.default_month=e.currentTarget.elements.month.value?e.currentTarget.elements.month.value+'-01':null;}
        else body.suggestions=e.currentTarget.elements.suggestions.checked;
        button.disabled=true;
        try{
            const data=await api('/api/timesheet/workspace',{body:JSON.stringify(body)});
            if(version!==workspaceVersion||session!==sessionRevision||!token)return;
            renderWorkspaceSettings(data);byId(status).textContent='Настройки сохранены';
        }catch(error){
            if(version===workspaceVersion&&session===sessionRevision&&token){
                if(error.status===409){
                    await loadWorkspaceSettings();
                    if(workspaceVersion===version+1&&session===sessionRevision&&token&&workspaceSettings)byId(status).textContent='Настройки изменены другим пользователем. Загружены актуальные значения; проверьте их перед сохранением.';
                }else byId(status).textContent=error.message;
            }
        }
        finally{button.disabled=false;}
    });
}
function renderWorkspaceAudit(){
    const body=byId('workspace-audit-rows');body.replaceChildren();
    const search=byId('workspace-audit-search').value.trim().toLocaleLowerCase('ru'),category=byId('workspace-audit-category').value;
    for(const row of workspaceAuditRows){
        if(category&&row.category!==category||search&&![row.action,row.detail,row.actor_id].join(' ').toLocaleLowerCase('ru').includes(search))continue;
        fillPaymentRow(body,[row.created_at,row.actor_id,row.action,row.detail]);
    }
    byId('workspace-audit-status').textContent=body.rows.length?'':'Операции не найдены';
}
async function loadWorkspaceAudit(){
    const version=++workspaceAuditVersion;
    workspaceAuditRows=[];byId('workspace-audit-rows').replaceChildren();byId('workspace-audit-status').textContent='Загрузка…';
    try{
        const data=await api('/api/timesheet/workspace/audit',{method:'GET'});
        if(version!==workspaceAuditVersion||!token)return;
        workspaceAuditRows=data.events||[];renderWorkspaceAudit();
    }catch(error){if(version===workspaceAuditVersion&&token)byId('workspace-audit-status').textContent=error.message;}
}
byId('workspace-audit-refresh').addEventListener('click',loadWorkspaceAudit);
byId('workspace-audit-search').addEventListener('input',renderWorkspaceAudit);
byId('workspace-audit-category').addEventListener('change',renderWorkspaceAudit);

showPage(0);
startTimesheet();
