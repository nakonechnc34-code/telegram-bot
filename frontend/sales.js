(function () {
    'use strict';

    const inPortal = document.querySelector('meta[name="wokker-portal"]')?.content === 'sales';
    const portalSession = Symbol('portal-browser-session');
    const salesSessionKey = inPortal ? 'wokker_portal_sales_report' : 'wokker_sales_report';

    const state = {
        token: null,
        restaurantKey: null,
        period: '1d',
        restaurants: [],
        dashboardData: null,
        detailPage: 1,
        view: 'overview',
        reportIndex: null,
        dashboardRequest: 0,
        dashboardController: null,
        selectedRestaurants: null,
        productsRequest: 0,
        recordsRequest: 0,
    };

    const DOM = {};

    function cacheDOM() {
        DOM.content = document.getElementById('sales-page-content');
        DOM.restaurantPicker = document.getElementById('v47-multi-select');
        DOM.restaurantTrigger = document.getElementById('restaurant-select');
        DOM.periodSelect = document.getElementById('period-select');
        DOM.channelSelect = document.getElementById('sales-channel-select');
        DOM.territorySelect = document.getElementById('sales-territory-select');
        DOM.dateFrom = document.getElementById('sales-date-from');
        DOM.dateTo = document.getElementById('sales-date-to');
        DOM.adminAvatar = document.getElementById('sales-topbar-avatar');
        DOM.detailModal = document.getElementById('detail-modal');
        DOM.btnSearchDetail = document.getElementById('btn-search-detail');
        DOM.recordsTbody = document.getElementById('records-tbody');
        DOM.recordsPagination = document.getElementById('records-pagination');
        DOM.toastContainer = document.getElementById('toast-container');
        DOM.sidebar = document.getElementById('sales-sidebar');
        DOM.sidebarClose = document.getElementById('sales-sidebar-close');
        DOM.sidebarBackdrop = document.getElementById('sales-sidebar-backdrop');
        DOM.menuToggle = document.getElementById('menu-toggle');
        DOM.workspace = document.querySelector('.workspace');
    }

    function getToken() { return inPortal ? portalSession : sessionStorage.getItem('wokker_sales_token') || null; }
    function clearSalesState() {
        cancelLiveTurnover();
        if (!inPortal) sessionStorage.removeItem('wokker_sales_token');
        sessionStorage.removeItem(salesSessionKey);
        state.reportIndex = null;
        state.token = null;
        state.canEnterSalesTurnover = false;
        document.querySelector('[data-view="manual-turnover"]')?.setAttribute('hidden','');
        executiveCardValues.clear();
        executiveReviewedAlerts.clear();
        document.getElementById('executive-search-dialog')?.close();
        document.querySelectorAll('.executive-metric-dialog[open]').forEach(dialog=>dialog.close());
        executiveChartCleanup?.();
        state.dashboardData=null;
        state.selectedRestaurants=null;
        executiveLayoutScope='legacy';
        invalidateDashboardRequest();
        state.view='overview';
        DOM.content.replaceChildren();
        document.querySelectorAll('.side-nav [data-view]').forEach(button=>{
            const active=button.dataset.view==='overview';
            button.classList.toggle('active',active);
            if(active)button.setAttribute('aria-current','page');
            else button.removeAttribute('aria-current');
        });
        document.getElementById('view-title').textContent='Обзор';
        DOM.restaurantPicker.open=false;
        DOM.periodSelect.value='1d';
        document.querySelectorAll('[data-rest-period]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.restPeriod==='1d')));
        DOM.channelSelect.value='all';
        DOM.territorySelect.value='all';
        state.restaurants=[];state.activeRestaurants=[];
        syncTerritoryOptions();
        syncExecutiveChannelFilter();
        setSalesMenuOpen(false, false);
        document.getElementById('sales-app-shell').hidden = true;
    }
    function showSalesLogin(message='') {
        clearSalesState();
        document.getElementById('sales-login-screen').hidden = inPortal;
        if (inPortal) { location.replace('/'); return; }
        document.getElementById('sales-login-error').textContent = message;
    }
    function showSalesApp() {
        document.getElementById('sales-login-screen').hidden = true;
        document.getElementById('sales-app-shell').hidden = false;
    }
    async function submitSalesLogin(event) {
        event.preventDefault();
        const login = document.getElementById('sales-login-name').value.trim();
        const password = document.getElementById('sales-login-password').value;
        const errorEl = document.getElementById('sales-login-error');
        errorEl.textContent = '';
        try {
            const response = await fetch('/api/sales/login', {
                method:'POST', headers:{'Content-Type':'application/json'},
                body:JSON.stringify({login,password})
            });
            const result = await response.json();
            if (response.status === 409 && result.error === 'first_login_required') { location.assign('https://wokkeruser.ru/first-login'); return; }
            if (!response.ok || !result.success) throw new Error(result.error || 'Ошибка входа');
            sessionStorage.setItem('wokker_sales_token', result.token);
            document.getElementById('sales-login-password').value = '';
            await startSales();
        } catch (error) { errorEl.textContent = error.message; }
    }
    async function salesLogout() {
        if (inPortal) {
            try {
                const response = await fetch('/api/portal/logout', {
                    method:'POST', credentials:'same-origin', cache:'no-store',
                    headers:{'Content-Type':'application/json'}, body:'{}'
                });
                if (!response.ok) throw new Error('Выйти не удалось');
                showSalesLogin();
            } catch (_) { showToast('Не удалось завершить сеанс. Повторите попытку.', 'error'); }
            return;
        }
        try { await apiFetch('/api/sales/logout', {method:'POST',body:'{}'}); } catch (_) {}
        showSalesLogin();
    }
    const esc = value => String(value == null ? '' : value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

    function formatCurrency(value) {
        if (value == null || isNaN(value)) return '0 ₽';
        return new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB', minimumFractionDigits: 0, maximumFractionDigits: 0 }).format(value);
    }

    function formatNumber(value) {
        if (value == null || isNaN(value)) return '0';
        return new Intl.NumberFormat('ru-RU').format(value);
    }

    function formatDate(dateStr) {
        if (!dateStr) return '—';
        const d = new Date(dateStr);
        return d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });
    }

    function showToast(message, type = 'success') {
        const toast = document.createElement('div');
        toast.className = `toast ${type}`;
        toast.textContent = message;
        DOM.toastContainer.appendChild(toast);
        setTimeout(() => toast.remove(), 4000);
    }

    async function apiFetch(url, options = {}, responseType = "json") {
        const auth = inPortal ? {'X-Wokker-Portal':'sales'} : {'Authorization':'Bearer ' + (getToken() || '')};
        const res = await fetch(url, {
            ...options,
            ...(inPortal ? {credentials:'same-origin', cache:'no-store'} : {}),
            headers: { 'Content-Type':'application/json', ...(options.headers || {}), ...auth },
        });
        if (options.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
        if (res.status === 401 || (!inPortal && res.status === 403)) { showSalesLogin('Сессия завершена или право доступа отозвано'); throw new Error('unauthorized'); }
        if (!res.ok) { let msg = 'error'; try { const j = await res.json(); msg = j.error || msg; } catch (e) {} throw new Error(msg); }
        return responseType === "blob" ? res.blob() : res.json();
    }

    async function loadRestaurants() {
        try {
            const res = await apiFetch('/api/sales/restaurants', { method: 'POST', body: JSON.stringify({directory_only:true}) });
            if (res.success && res.data) {
                state.activeRestaurants = res.data;
                state.restaurants = res.data;
                syncTerritoryOptions();
            }
        } catch (e) { console.error(e); }
    }

    const overviewChoiceFilters=[];
    function bindOverviewChoice(select, label, title, iconPath) {
        const panel=document.createElement('details');
        panel.className='sales-choice-filter';
        panel.innerHTML=`<summary aria-labelledby="${label} ${select.id}-choice-text">
            <svg class="sales-filter-symbol" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${iconPath}"/></svg>
            <span class="sales-choice-value" id="${select.id}-choice-text"></span>
            <svg class="sales-filter-chevron" aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="m4 6 4 4 4-4"/></svg>
        </summary><div class="sales-choice-menu"><div class="sales-filter-menu-title"></div><div class="sales-choice-options"></div></div>`;
        const trigger=panel.querySelector('summary');
        const text=panel.querySelector('.sales-choice-value');
        const options=panel.querySelector('.sales-choice-options');
        panel.querySelector('.sales-filter-menu-title').textContent=title;
        select.after(panel);
        select.parentElement.classList.add('sales-filter-enhanced');
        let rendered='';
        const update=()=>{
            const option=select.selectedOptions[0];
            text.textContent=option?.textContent||'';
            text.title=text.textContent;
            panel.dataset.filtered=String(select.value!==''&&select.value!=='all');
            if(!panel.open)return;
            const signature=JSON.stringify(Array.from(select.options,opt=>[opt.text,opt.value,opt.selected,opt.disabled]));
            if(signature===rendered)return;
            rendered=signature;
            options.replaceChildren(...Array.from(select.options, opt=>{
                const item=document.createElement('button');
                item.type='button';
                item.className='sales-choice-option';
                item.setAttribute('aria-pressed',String(opt.selected));
                if(opt.value==='all'){
                    item.classList.add('sales-choice-global');
                    const title=document.createElement('span');
                    const strong=document.createElement('strong');
                    strong.textContent=opt.textContent;
                    const note=document.createElement('small');
                    note.textContent=select===DOM.territorySelect?'Без фильтра по территории':'Без фильтра по каналу';
                    note.setAttribute('aria-hidden','true');
                    title.append(strong,note);item.append(title);
                }else{item.textContent=opt.textContent;}
                const mark=document.createElementNS('http://www.w3.org/2000/svg','svg');
                mark.setAttribute('viewBox','0 0 16 16');
                mark.setAttribute('aria-hidden','true');
                const path=document.createElementNS(mark.namespaceURI,'path');
                path.setAttribute('d','m3.5 8 3 3 6-6');
                mark.append(path);item.append(mark);
                item.disabled=opt.disabled;
                item.onclick=()=>{
                    panel.open=false;trigger.focus();
                    if(select.value!==opt.value){
                        select.value=opt.value;
                        select.dispatchEvent(new Event('change',{bubbles:true}));
                    }
                };
                if(opt.value==='all' && select.options.length>1){
                    const caption=document.createElement('div');
                    caption.className='sales-choice-subheading';
                    caption.setAttribute('aria-hidden','true');
                    caption.textContent=select===DOM.territorySelect?'Отдельные территории':'Отдельные каналы';
                    return [item,caption];
                }
                return [item];
            }).flat());
        };
        const close=()=>{panel.open=false;};
        overviewChoiceFilters.push({panel,trigger,update,close});
        select.addEventListener('change',update);
        panel.addEventListener('toggle',()=>{
            if(!panel.open)return;
            DOM.restaurantPicker.open=false;
            overviewChoiceFilters.filter(other=>other.panel!==panel).forEach(other=>other.close());
            update();
        });
        panel.addEventListener('keydown',e=>{
            if(!['ArrowDown','ArrowUp','Home','End'].includes(e.key))return;
            e.preventDefault();
            if(!panel.open)panel.open=true;
            update();
            const buttons=[...options.querySelectorAll('button:not(:disabled)')];
            if(!buttons.length)return;
            const index=buttons.indexOf(document.activeElement);
            const next=e.key==='Home'?0:e.key==='End'?buttons.length-1:
                e.key==='ArrowDown'?(index+1)%buttons.length:
                (index<=0?buttons.length-1:index-1);
            buttons[next]?.focus();
        });
        update();
    }
    function syncOverviewChoices(){overviewChoiceFilters.forEach(filter=>filter.update());}

    function territoryKey(r){return r.territory_manager_id==null?'unassigned':String(r.territory_manager_id);}
    function territoryName(r){return r.territory_manager_name||'Без территории';}
    function availableRestaurants(){const value=DOM.territorySelect.value;return !value||value==='all'?state.restaurants:state.restaurants.filter(r=>territoryKey(r)===value);}
    function effectiveRestaurantKeys(){
        const available=availableRestaurants().map(r=>r.key);
        if(state.selectedRestaurants!==null)return state.selectedRestaurants.filter(k=>available.includes(k));
        return DOM.territorySelect.value==='all'||!DOM.territorySelect.value?null:available;
    }
    function singleRestaurantKey(){
        const keys=state.selectedRestaurants===null?null:effectiveRestaurantKeys();
        return keys?.length===1?keys[0]:null;
    }
    function syncRestaurantOptions(){
        const available=availableRestaurants();
        const all=state.selectedRestaurants===null;
        const selected=new Set(all?available.map(r=>r.key):effectiveRestaurantKeys());
        const options=document.getElementById('sales-restaurant-options');
        const search=document.getElementById('rest-search');
        const allCheck=document.getElementById('rest-all');
        const apply=document.getElementById('exec-rest-apply');
        const reset=document.getElementById('exec-rest-reset');
        const name=available.find(r=>selected.has(r.key))?.name;
        DOM.restaurantPicker.dataset.filtered=String(!all);
        document.getElementById('sales-restaurant-selection').textContent=all?'Все рестораны':
            selected.size===1?name:selected.size?'Выбрано: '+selected.size:'Нет выбранных точек';
        search.value='';
        options.replaceChildren();
        const rows=available.map(r=>{
            const row=document.createElement('div');
            row.className='sales-picker-row';
            const label=document.createElement('label');
            label.className='rest-restaurant-option';
            const input=document.createElement('input');
            input.type='checkbox';input.className='rest-restaurant-check';input.value=r.key;
            const text=document.createElement('span');text.textContent=r.name;
            label.append(input,text);
            row.append(label);options.append(row);
            return {row,input,name:r.name.toLocaleLowerCase('ru')};
        });
        let draftAll=all;
        const checked=()=>rows.filter(r=>r.input.checked).map(r=>r.input.value);
        const refresh=()=>{
            const keys=checked();
            allCheck.checked=draftAll;
            allCheck.indeterminate=!draftAll&&keys.length>0&&keys.length<rows.length;
            allCheck.disabled=!rows.length;
            const changed=draftAll!==all||keys.length!==selected.size||keys.some(k=>!selected.has(k));
            document.getElementById('exec-rest-count').textContent='Выбрано '+keys.length+' из '+rows.length;
            apply.disabled=!changed||!keys.length;
            reset.disabled=!changed;
        };
        function resetDraft(){
            draftAll=all;
            rows.forEach(r=>{r.input.checked=selected.has(r.input.value);});
            refresh();
        }
        function commit(keys, useAll){
            state.selectedRestaurants=useAll?null:keys;
            DOM.restaurantPicker.open=false;
            DOM.restaurantTrigger.focus();
            syncRestaurantOptions();
            loadDashboard();
        }
        const filter=()=>{
            const term=search.value.trim().toLocaleLowerCase('ru');
            rows.forEach(r=>{r.row.hidden=!r.name.includes(term);});
            document.getElementById('sales-restaurant-empty').hidden=rows.some(r=>!r.row.hidden);
        };
        search.oninput=filter;
        allCheck.onchange=()=>{
            draftAll=allCheck.checked;
            rows.forEach(r=>{r.input.checked=draftAll;});
            refresh();
        };
        rows.forEach(r=>{r.input.onchange=()=>{draftAll=checked().length===rows.length;refresh();};});
        apply.onclick=()=>{const keys=checked();if(keys.length)commit(keys,draftAll);};
        reset.onclick=resetDraft;
        DOM.restaurantPicker.ontoggle=()=>{
            if(DOM.restaurantPicker.open){overviewChoiceFilters.forEach(filter=>filter.close());}
            else {search.value='';filter();resetDraft();}
        };
        resetDraft();
        filter();
    }
    function syncTerritoryOptions(){
        const previous=DOM.territorySelect.value;
        const groups=new Map(state.restaurants.map(r=>[territoryKey(r),territoryName(r)]));
        DOM.territorySelect.replaceChildren(new Option('Все территории','all'));
        [...groups].sort((a,b)=>a[1].localeCompare(b[1],'ru')).forEach(([key,name])=>DOM.territorySelect.add(new Option(name,key)));
        DOM.territorySelect.value=groups.has(previous)?previous:'all';
        syncOverviewChoices();
        syncRestaurantOptions();
    }
    const executiveChannelViews=new Set(['overview','restaurants','channels','factors','deviations','discounts']);
    const executiveChannelLabels={all:'Все каналы',hall:'Касса',delivery:'Доставка',app:'Приложение',kiosk:'Киоск',other:'Не распределено'};
    const overviewChannels=[
        ['hall','Зал','#ba2437'],['delivery','Доставка','#536f90'],['app','Приложение','#14795f'],
        ['kiosk','Киоск','#8260ad'],['other','Не распределено','#a6afb9']
    ];
    const hasChannelActivity=item=>item!=null&&(item.has_activity===true||item.checks>0||(item.sales!=null&&item.sales!==0));
    function syncExecutiveChannelFilter(){DOM.workspace.dataset.salesView=state.view;
        if(state.view!=='overview')overviewChoiceFilters.forEach(filter=>filter.close());
        const headings={overview:['Обзор продаж','Оперативная аналитика товарооборота сети'],restaurants:['Паспорт эффективности','Сравнение ресторанов по чекам, среднему чеку и вкладу в территорию'],plans:['Выполнение плана','Цели продаж и отклонения по ресторанам'],factors:['Факторы изменения ТО','Разложение изменения выручки на количество чеков и средний чек'],channels:['Эффективность каналов','Зал и доставка: вклад в изменение продаж'],deviations:['Контроль отклонений','Приоритеты для территориального управляющего'],reports:['Отчёты','Быстрый доступ к рабочей аналитике'],ratings:['Рейтинг продаж','Продажи в штуках по ресторанам'],'manual-turnover':['Ручной товарооборот','Фактические суммы, внесённые вручную'],settings:['Настройки','Подключение iiko, каналы продаж и получатели отчёта'],discounts:['Скидки','Сумма и доля скидок']};
        const heading=headings[state.view];if(heading){document.getElementById('v47-page-title').textContent=heading[0];document.getElementById('v47-page-subtitle').textContent=heading[1];}
        document.getElementById('sales-mobile-filter-toggle').hidden=['reports','ratings','manual-turnover'].includes(state.view);
        document.getElementById('btn-export').hidden=['ratings','manual-turnover'].includes(state.view);
        if(state.view!=='overview'){document.querySelector('.v47-page-actions .v47-workspace-select')?.remove();document.querySelector('.v47-page-actions #executive-customize')?.remove();}document.getElementById('sales-channel-field').hidden=!executiveChannelViews.has(state.view);document.getElementById('sales-territory-field').hidden=!(executiveChannelViews.has(state.view)||state.view==='plans');}
    let liveTurnoverTimer, liveTurnoverController;
    function cancelLiveTurnover() {
        clearTimeout(liveTurnoverTimer);
        liveTurnoverController?.abort();
        liveTurnoverController = null;
    }
    function liveTurnoverText(live) {
        return live.loaded_at ? 'Обновлено в ' + live.loaded_at + ' МСК' :
            'Включая загруженные продажи текущего часа';
    }
    function overviewRefreshControls() {
        const get=id=>document.getElementById(id)?.value;
        const focus=document.activeElement;
        const tracked=document.querySelectorAll('[data-sales-chart-series],[data-v47-mode],[data-v47-metric],#sales-turnover-chart,#v47-chart-zoom,#v47-chart-reset');
        return {mode:get('exec-chart-mode'),metric:get('v47-chart-metric'),zoom:get('v47-chart-zoom'),
            series:Object.fromEntries([...DOM.content.querySelectorAll('[data-sales-chart-series]')].map(e=>[e.dataset.salesChartSeries,e.checked])),
            focus:[...tracked].indexOf(focus)};
    }
    function restoreOverviewRefreshControls(saved) {
        const mode=document.getElementById('exec-chart-mode'),metric=document.getElementById('v47-chart-metric'),
            zoom=document.getElementById('v47-chart-zoom');
        if(!mode||!metric||!zoom)return;
        if(saved.metric){metric.value=saved.metric;metric.dispatchEvent(new Event('change'));}
        if(saved.mode)mode.value=saved.mode;
        if(saved.zoom)zoom.value=Math.min(Number(saved.zoom),Number(zoom.max));
        for(const e of DOM.content.querySelectorAll('[data-sales-chart-series]')){
            const val=saved.series[e.dataset.salesChartSeries];
            if(val!=null&&!e.disabled)e.checked=val;
        }
        mode.dispatchEvent(new Event('change'));
        if(saved.focus>=0){
            document.querySelectorAll('[data-sales-chart-series],[data-v47-mode],[data-v47-metric],#sales-turnover-chart,#v47-chart-zoom,#v47-chart-reset')[saved.focus]?.focus({preventScroll:true});
        }
    }

    function watchLiveTurnover(payload, requestId) {
        liveTurnoverTimer = setTimeout(async () => {
            if (requestId !== state.dashboardRequest || state.view !== 'overview' ||
                DOM.periodSelect.value !== '1d' || !state.token || DOM.workspace.hidden) return;
            if (document.hidden) { watchLiveTurnover(payload, requestId); return; }
            const controller = new AbortController();
            liveTurnoverController = controller;
            const deadline = setTimeout(() => controller.abort(), 15000);
            try {
                const res = await apiFetch('/api/sales/dashboard', {method:'POST',signal:controller.signal,
                    body:JSON.stringify({...payload,live_turnover:'only'})});
                if (controller.signal.aborted || requestId !== state.dashboardRequest) return;
                const current = state.dashboardData?.overview?.live_today, next = res.data?.live_today;
                const card = document.getElementById('v47-live-turnover');
                if (!card || !current || !next) return;
                if (next.date !== current.date) { loadDashboard(); return; }
                const closedChanged=Boolean(next.closed_revision&&next.closed_revision!==current.closed_revision);
                const isBusy=()=>Boolean(document.querySelector('dialog[open],#executive-customize[aria-expanded="true"]'));
                // The live number can update independently. Keep the revision
                // of the chart/table until an actual full refresh succeeds.
                state.dashboardData.overview.live_today={...next,closed_revision:current.closed_revision};
                card.querySelector('strong').textContent=next.turnover==null?'Нет данных':money(next.turnover);
                card.querySelector('[data-live-checked-at]').textContent=liveTurnoverText(next);
                card.dataset.executiveValue=next.turnover==null?'':String(next.turnover);
                if(Array.isArray(next.channels) && (next.turnover!==current.turnover || JSON.stringify(next.channels)!==JSON.stringify(current.channels)))syncLiveChannelDisplay(state.dashboardData);
                if(closedChanged&&!isBusy()){
                    const complete=await apiFetch('/api/sales/dashboard',{method:'POST',signal:controller.signal,
                        body:JSON.stringify({...payload,live_turnover:'include'})});
                    if(controller.signal.aborted||requestId!==state.dashboardRequest||document.hidden||isBusy())return;
                    if(!complete.success||!complete.data?.overview?.live_today?.closed_revision)throw new Error('Нет подтверждения обновления обзора');
                    const saved=overviewRefreshControls();
                    state.dashboardData=complete.data;
                    renderDashboard(complete.data);
                    restoreOverviewRefreshControls(saved);
                }
            } catch (_) {
                if (requestId !== state.dashboardRequest) return;
                const note = document.querySelector('#v47-live-turnover [data-live-checked-at]');
                const last = state.dashboardData?.overview?.live_today;
                if (note && last) note.textContent = liveTurnoverText(last) + ' · не удалось обновить';
            } finally {
                clearTimeout(deadline);
                if (liveTurnoverController === controller) {
                    liveTurnoverController = null;
                    if (requestId === state.dashboardRequest) watchLiveTurnover(payload, requestId);
                }
            }
        }, 60000);
    }

    function invalidateDashboardRequest() {
        clearTimeout(ratingBoardTimer);
        cancelLiveTurnover();
        state.dashboardController?.abort();
        state.dashboardController = null;
        document.getElementById('btn-export').disabled=false;
        return ++state.dashboardRequest;
    }

    async function loadDashboard() {
        const requestId = invalidateDashboardRequest();
        syncExecutiveChannelFilter();
        const exportButton=document.getElementById('btn-export');
        if(state.view==='reports' && state.reportIndex!==null)return;
        if(state.view==='ratings'){renderRatingBoard();return;}
        if(state.view==='manual-turnover'){renderManualTurnover();return;}
        if(state.view==='settings'){await loadOrderTypeSettings();return;}
        if(state.view==='plans'){await renderExecutivePlans();return;}
        executiveChartCleanup?.();
        const previousOverview=state.view==='overview'?DOM.content.querySelector('.v47-overview'):null;
        state.dashboardData=null;
        let restaurantKey=singleRestaurantKey();
        const selectedPeriod=DOM.periodSelect.value;
        if (selectedPeriod!=='custom')dashboardDateRange();
        const period=selectedPeriod==='yesterday'?'custom':selectedPeriod;
        if (period === 'custom' && (!DOM.dateFrom.value || !DOM.dateTo.value)) {
            DOM.content.innerHTML = '<div class="loading">Выберите начало и конец периода</div>';
            return;
        }
        if (period === 'custom' && DOM.dateFrom.value > DOM.dateTo.value) {
            DOM.content.innerHTML = '<div class="loading">Дата начала должна быть не позднее даты окончания</div>';
            return;
        }

        if(previousOverview){
            previousOverview.inert=true;
            previousOverview.classList.add('v47-stale-overview');
            if(!DOM.content.querySelector('.v47-overview-refresh')){
                const badge=document.createElement('div');
                badge.className='v47-overview-refresh';
                badge.setAttribute('role','status');
                badge.textContent='Обновляем · на экране предыдущие данные';
                previousOverview.before(badge);
            }
            exportButton.disabled=true;
        }else DOM.content.innerHTML = '<div class="loading">Загрузка аналитики…</div>';

        const controller = new AbortController();
        state.dashboardController = controller;
        const {signal} = controller;
        try {
            const refreshDirectory = executiveChannelViews.has(state.view);
            const unrestricted = state.selectedRestaurants === null &&
                (!DOM.territorySelect.value || DOM.territorySelect.value === 'all');
            const dates = {date_from: DOM.dateFrom.value, date_to: DOM.dateTo.value};
            const channel = refreshDirectory ? DOM.channelSelect.value : 'all';
            const payload = {restaurant_key:null, restaurant_keys:null, period, ...dates, channel};
            if (state.view === 'overview' && period === '1d') payload.live_turnover = 'include';
            const requestDashboard = () => apiFetch('/api/sales/dashboard',
                {method:'POST',signal,body:JSON.stringify(payload)});
            const requestDirectory = () => apiFetch('/api/sales/restaurants',
                {method:'POST',signal,body:JSON.stringify({directory_only:true,...dates})});
            const applyDirectory = (directory) => {
                state.restaurants = directory.data || [];
                syncTerritoryOptions();
            };

            let res;
            if (refreshDirectory && unrestricted) {
                // Both endpoints enforce the logged-in user's scope on the server.
                // With no explicit filter, the analytics request needs no directory data.
                const [directory, analytics] = await Promise.all([requestDirectory(),requestDashboard()]);
                if (requestId !== state.dashboardRequest) return;
                applyDirectory(directory);
                res = analytics;
            } else {
                if (refreshDirectory) {
                    const directory = await requestDirectory();
                    if (requestId !== state.dashboardRequest) return;
                    applyDirectory(directory);
                    restaurantKey = singleRestaurantKey();
                }
                // An explicit selection must still be resolved against this period's directory.
                Object.assign(payload,{restaurant_key:restaurantKey, restaurant_keys:effectiveRestaurantKeys()});
                res = await requestDashboard();
            }

            if (requestId !== state.dashboardRequest) return;
            if (res.success && res.data) {
                state.dashboardData = res.data;
                renderDashboard(res.data);
                if(payload.live_turnover && res.data.overview?.live_today)watchLiveTurnover(payload,requestId);
                if(previousOverview)DOM.content.querySelector('.sales-leading-chart-area')?.classList.add('v47-chart-refreshed');
            } else {
                DOM.content.innerHTML = '<div class="loading">Ошибка загрузки данных</div>';
            }
        } catch (e) {
            if (signal.aborted || requestId !== state.dashboardRequest) return;
            controller.abort();
            DOM.content.innerHTML = `<div class="loading">Ошибка: ${esc(e.message)} <button class="btn btn-secondary" id="retry-sales">Повторить</button></div>`;
            document.getElementById('retry-sales')?.addEventListener('click',loadDashboard);
        } finally {
            if (state.dashboardController === controller) {
                state.dashboardController = null;
                exportButton.disabled=false;
            }
        }
    }


    // Register implemented reports here; the catalog is the reports landing page.
    const salesReportCatalog=[
        {name:'Сравнение ежечастно',description:'Сравнение накопленного товарооборота ресторанов за две даты до выбранного часа: зал, доставка, общий ТО и динамика.',open:renderHourlyComparison},
        {name:'Товарооборот по ресторанам',description:'ТО ресторанов за выбранную дату или период: зал, доставка и итоги.',open:renderRestaurantTurnoverReport},
        {name:'По типу заказа',description:'ТО, чеки и доли зала и доставки за выбранный период.',open:renderOrderTypeReport},
        {name:'SSSG и SSTG',description:'Динамика ТО и чеков: общий, зал, доставка; три режима сравнения.',open:renderSameStoreGrowth},
        {name:'Почасовая выручка',description:'Средняя выручка по часам за три последних одноимённых дня недели.',open:renderHourlyAverage},
        {name:'Факторы роста',description:'Что изменило выручку: число чеков или средний чек.',analytics:'factors'},
        {name:'Каналы продаж',description:'Сравнение продаж по каналам и ресторанам.',analytics:'channels'},
        {name:'Отклонения',description:'Какие рестораны просели относительно периода сравнения.',analytics:'deviations'}
    ];
    const salesAnalyticReports=new Set(['factors','channels','deviations','discounts']);
    const salesReportGroups=[
        {name:'Товарооборот',description:'Сеть, рестораны и часы',indexes:[1,0,4]},
        {name:'Динамика',description:'Рост и отклонения',indexes:[5,7,3]},
        {name:'Каналы и заказы',description:'Откуда приходят продажи',indexes:[6,2]},
    ];
    function saveReportState(){
        if((state.view!=='reports'&&!salesAnalyticReports.has(state.view))||state.reportIndex===null)return;
        const filters=Object.fromEntries(Array.from(DOM.content.querySelectorAll('.hourly-report-filters input, .hourly-report-filters select')).map(el=>[el.id,el.value]));
        const serialized = JSON.stringify({index:state.reportIndex,filters});
        if (inPortal) sessionStorage.setItem(salesSessionKey,serialized);
        else sessionStorage.setItem('wokker_sales_report',serialized);
    }
    function restoreReportFilters(){
        let saved;
        try{saved=JSON.parse(sessionStorage.getItem(salesSessionKey));}catch(_){return;}
        if(!saved||saved.index!==state.reportIndex)return;
        for(const el of DOM.content.querySelectorAll('.hourly-report-filters input, .hourly-report-filters select')){
            const value=saved.filters?.[el.id];
            if(typeof value==='string'&&(el.tagName!=='SELECT'||Array.from(el.options).some(o=>o.value===value)))el.value=value;
        }
    }
    // Persist only report identifiers, never report contents or filter data.
    function executiveReportPrefs(){
        let raw={};
        try{raw=JSON.parse(localStorage.getItem('wokker-sales-report-prefs-v1:'+executiveLayoutScope))||{};}catch(_){}
        const clean=items=>Array.isArray(items)?[...new Set(items.filter(i=>Number.isInteger(i)&&i>=0&&i<salesReportCatalog.length))]:[];
        return {favorites:clean(raw.favorites),recent:clean(raw.recent).slice(0,5)};
    }
    function executiveSaveReportPrefs(prefs){
        try{localStorage.setItem('wokker-sales-report-prefs-v1:'+executiveLayoutScope,JSON.stringify(prefs));}catch(_){showToast('Не удалось сохранить настройки отчётов','error');}
    }
    function executiveVisitReport(index){
        if(state.view!=='reports')document.querySelector('.side-nav [data-view="reports"]').click();
        openReport(index);
    }
    function executiveQuickSearch(){
        if(!state.token||document.getElementById('sales-app-shell').hidden)return;
        if(document.getElementById('executive-search-dialog'))return;
        const previousFocus=document.activeElement;
        const dialog=document.createElement('dialog');
        dialog.id='executive-search-dialog';dialog.className='executive-search-dialog';
        dialog.setAttribute('aria-labelledby','executive-search-title');
        dialog.innerHTML='<div class="executive-search-heading"><h2 id="executive-search-title">Быстрый поиск</h2><button type="button" class="btn btn-secondary" aria-label="Закрыть поиск">Esc</button></div><label class="executive-search-label">Раздел или отчёт<input type="search" class="form-input" placeholder="Например, почасовая выручка" autocomplete="off"></label><div class="executive-search-results"></div>';
        document.body.append(dialog);
        const input=dialog.querySelector('input'), results=dialog.querySelector('.executive-search-results');
        const entries=[...Array.from(document.querySelectorAll('.side-nav [data-view]:not([hidden])')).map(b=>({name:b.textContent.trim(),type:'Раздел',description:'',run:()=>b.click()})),...salesReportCatalog.map((r,i)=>({name:r.name,description:r.description,type:'Отчёт',run:()=>executiveVisitReport(i)}))];
        let current=0;
        const buttons=()=>Array.from(results.querySelectorAll('button'));
        const select=i=>{const list=buttons();if(!list.length)return;current=(i+list.length)%list.length;list.forEach((b,j)=>b.classList.toggle('is-current',j===current));list[current].scrollIntoView({block:'nearest'});};
        const render=()=>{
            const term=input.value.trim().toLocaleLowerCase('ru');results.replaceChildren();current=0;
            const filtered=entries.filter(e=>(e.name+' '+e.description+' '+e.type).toLocaleLowerCase('ru').includes(term));
            filtered.forEach(e=>{const b=document.createElement('button');b.type='button';b.className='executive-search-result';const name=document.createElement('strong'), type=document.createElement('small');name.textContent=e.name;type.textContent=e.type;b.append(name,type);b.onclick=()=>{dialog.close();e.run();};results.append(b);});
            if(!filtered.length){const p=document.createElement('p');p.textContent='Ничего не найдено';results.append(p);}else select(0);
        };
        dialog.querySelector('.executive-search-heading button').onclick=()=>dialog.close();
        dialog.addEventListener('close',()=>{dialog.remove();if(previousFocus?.isConnected)previousFocus.focus();},{once:true});
        dialog.addEventListener('click',e=>{if(e.target===dialog){const rect=dialog.getBoundingClientRect();if(e.clientX<rect.left||e.clientX>rect.right||e.clientY<rect.top||e.clientY>rect.bottom)dialog.close();}});
        input.addEventListener('input',render);
        input.addEventListener('keydown',e=>{if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();select(current+(e.key==='ArrowDown'?1:-1));}else if(e.key==='Enter'){e.preventDefault();buttons()[current]?.click();}});
        dialog.showModal();render();input.focus();
    }
    function openReport(index){
        if(!Number.isInteger(index)||!salesReportCatalog[index])return;
        invalidateDashboardRequest();
        state.reportIndex=index;
        const report=salesReportCatalog[index];
        state.view=report.analytics||'reports';
        syncExecutiveChannelFilter();
        document.getElementById('v47-page-title').textContent=report.name;
        document.getElementById('v47-page-subtitle').textContent=salesReportCatalog[index].description;
        const prefs=executiveReportPrefs();prefs.recent=[index,...prefs.recent.filter(i=>i!==index)].slice(0,5);executiveSaveReportPrefs(prefs);
        if(report.analytics)loadDashboard();
        else report.open();
        saveReportState();
    }
    function renderReportCatalog(){
        invalidateDashboardRequest();
        state.view='reports';
        state.reportIndex=null;
        syncExecutiveChannelFilter();
        sessionStorage.removeItem(salesSessionKey);
        const prefs=executiveReportPrefs();
        const shortcuts=(title,ids)=>ids.length?'<section class="panel executive-report-shortcuts"><h3>'+title+'</h3><div>'+ (ids.length?ids.map(i=>'<button type="button" class="btn btn-secondary" data-report-index="'+i+'">'+esc(salesReportCatalog[i].name)+'</button>').join(''):'<p class="section-note">Пока нет отчётов</p>')+'</div></section>':'';
        DOM.content.innerHTML=
          shortcuts('Избранные отчёты',prefs.favorites)+shortcuts('Недавно открытые',prefs.recent)+
          '<section class="sales-report-catalog sales-report-hub" aria-label="Список отчётов">'+salesReportGroups.map(group=>
            '<section class="panel sales-report-group"><div class="sales-report-group-heading"><h3>'+esc(group.name)+'</h3><span>'+esc(group.description)+'</span></div>'+
            group.indexes.map(i=>{const report=salesReportCatalog[i],favorite=prefs.favorites.includes(i);return '<div class="executive-report-row"><button type="button" class="sales-report-catalog-row" data-report-index="'+i+'"><strong>'+esc(report.name)+'</strong><span class="sales-report-description">'+esc(report.description)+'</span></button><button type="button" class="executive-report-star" aria-pressed="'+favorite+'" data-favorite-index="'+i+'" aria-label="'+esc((favorite?'Убрать из избранного: ':'В избранное: ')+report.name)+'">'+(favorite?'★':'☆')+'</button></div>';}).join('')+'</section>').join('')+'</section>';
        DOM.content.querySelectorAll('[data-report-index]').forEach(button=>button.addEventListener('click',()=>openReport(Number(button.dataset.reportIndex))));
        DOM.content.querySelectorAll('[data-favorite-index]').forEach(button=>button.addEventListener('click',()=>{
            const i=Number(button.dataset.favoriteIndex),config=executiveReportPrefs();
            config.favorites=config.favorites.includes(i)?config.favorites.filter(n=>n!==i):[...config.favorites,i];
            executiveSaveReportPrefs(config);renderReportCatalog();DOM.content.querySelector('[data-favorite-index="'+i+'"]')?.focus();
        }));
    }
    function renderRestaurantTurnoverReport(){
        const today=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
        DOM.content.innerHTML='<section class="panel"><button type="button" class="btn sales-report-back" id="turnover-back">← К списку отчётов</button><div class="hourly-report-filters"><label>С даты <input type="date" class="form-input" id="turnover-from" value="'+today+'"></label><label>По дату <input type="date" class="form-input" id="turnover-to" value="'+today+'"></label><button class="btn btn-primary" id="turnover-load">Сформировать</button></div><div id="turnover-result" aria-live="polite"></div></section>';
        document.getElementById('turnover-back').addEventListener('click',renderReportCatalog);
        const result=document.getElementById('turnover-result');
        let request=0;
        async function load(){
            const id=++request, date_from=document.getElementById('turnover-from').value,date_to=document.getElementById('turnover-to').value;
            if(!date_from||!date_to||date_from>date_to){result.textContent='Выберите корректный период';return;}
            result.textContent='Загрузка…';
            try{
                const res=await apiFetch('/api/sales/restaurant-turnover',{method:'POST',body:JSON.stringify({date_from,date_to})});
                if(id!==request||!result.isConnected)return;
                const rows=res.data||[],groups=new Map();
                for(const r of rows){const key=r.territory_manager_id??'unassigned';if(!groups.has(key))groups.set(key,{name:r.territory_manager_name||'Без территории',items:[]});groups.get(key).items.push(r);}
                const sum=items=>{const available=items.filter(r=>r.turnover!=null);return available.length?Object.fromEntries(['hall','delivery','total'].map(k=>[k,available.reduce((a,r)=>a+r.turnover[k],0)])):null;};
                const cells=v=>['hall','delivery','total'].map(k=>'<td>'+ (v==null?'—':money(v[k]))+'</td>').join('');
                const line=(name,v,cls='')=>'<tr class="'+cls+'"><th scope="row">'+esc(name)+'</th>'+cells(v)+'</tr>';
                const coverage=items=>items.filter(r=>r.turnover!=null).length+'/'+items.length;
                result.innerHTML='<h3>Итог компании: '+(sum(rows)==null?'—':money(sum(rows).total))+'</h3><p class="section-note">'+esc(formatDate(date_from))+' — '+esc(formatDate(date_to))+' · Рестораны с данными: '+coverage(rows)+'</p><div class="turnover-report-scroll"><table class="turnover-report-table"><thead><tr><th>Ресторан</th><th>Зал</th><th>Доставка</th><th>Общий ТО</th></tr></thead><tbody>'+Array.from(groups.values()).map(g=>'<tr class="turnover-territory"><th colspan="4">'+esc(g.name)+' · '+coverage(g.items)+'</th></tr>'+g.items.map(r=>line(r.name,r.turnover)).join('')+line('Итого по территории',sum(g.items),'turnover-total')).join('')+line('Итого компания',sum(rows),'turnover-total')+'</tbody></table></div><p class="section-note">— нет данных. Итоги включают доступные отчёты; общий ТО включает нераспределённые каналы.</p>';
            }catch(e){if(id===request&&result.isConnected)result.textContent='Ошибка: '+e.message;}
        }
        restoreReportFilters();document.getElementById('turnover-load').addEventListener('click',load);load();
    }

    function renderOrderTypeReport(){
        const today=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
        DOM.content.innerHTML='<section class="panel"><button type="button" class="btn sales-report-back" id="order-type-back">← К списку отчётов</button><div class="hourly-report-filters"><label>С даты <input type="date" class="form-input" id="order-type-from" value="'+today+'"></label><label>По дату <input type="date" class="form-input" id="order-type-to" value="'+today+'"></label><button class="btn btn-primary" id="order-type-load">Сформировать</button></div><div id="order-type-result" aria-live="polite"></div></section>';
        document.getElementById('order-type-back').addEventListener('click',renderReportCatalog);
        const result=document.getElementById('order-type-result');
        let request=0;
        async function load(){
            const id=++request, date_from=document.getElementById('order-type-from').value,date_to=document.getElementById('order-type-to').value;
            if(!date_from||!date_to||date_from>date_to){result.textContent='Выберите корректный период';return;}
            result.textContent='Загрузка…';
            try{
                const res=await apiFetch('/api/sales/order-type-report',{method:'POST',body:JSON.stringify({date_from,date_to})});
                if(id!==request||!result.isConnected)return;
                const rows=res.data||[],groups=new Map();
                for(const r of rows){const key=r.territory_manager_id??'unassigned';if(!groups.has(key))groups.set(key,{name:r.territory_manager_name||'Без территории',items:[]});groups.get(key).items.push(r);}
                const sum=items=>{
                    const available=items.filter(r=>r.metrics!=null);
                    if(!available.length)return null;
                    return Object.fromEntries(['total','hall','delivery'].map(k=>[k,{sales:available.reduce((a,r)=>a+r.metrics[k].sales,0),checks:available.some(r=>r.metrics[k].checks==null)?null:available.reduce((a,r)=>a+r.metrics[k].checks,0)}]));
                };
                const pct=(n,d)=>n==null||d==null||d===0?'—':(100*n/d).toLocaleString('ru-RU',{maximumFractionDigits:1})+'%';
                const count=n=>n==null?'—':n.toLocaleString('ru-RU');
                const cells=v=>{
                    if(v==null)return '<td>—</td>'.repeat(10);
                    const values=[money(v.total.sales),count(v.total.checks)];
                    for(const k of ['hall','delivery'])values.push(money(v[k].sales),pct(v[k].sales,v.total.sales),count(v[k].checks),pct(v[k].checks,v.total.checks));
                    return values.map(t=>'<td>'+esc(t)+'</td>').join('');
                };
                const line=(name,v,cls='')=>'<tr class="'+cls+'"><th scope="row">'+esc(name)+'</th>'+cells(v)+'</tr>';
                const coverage=items=>items.filter(r=>r.metrics!=null).length+'/'+items.length;
                result.innerHTML='<p class="section-note">'+esc(formatDate(date_from))+' — '+esc(formatDate(date_to))+' · Рестораны с данными: '+coverage(rows)+'</p><div class="turnover-report-scroll"><table class="turnover-report-table order-type-report"><thead><tr><th rowspan="2">Ресторан</th><th colspan="2">Общие</th><th colspan="4" class="order-type-hall">Зал</th><th colspan="4" class="order-type-delivery">Доставка</th></tr><tr><th>Общий ТО</th><th>Общие чеки</th>'+('<th>ТО</th><th>% ТО</th><th>Чеки</th><th>% чеков</th>').repeat(2)+'</tr></thead><tbody>'+Array.from(groups.values()).map(g=>'<tr class="turnover-territory"><th colspan="11">'+esc(g.name)+' · '+coverage(g.items)+'</th></tr>'+g.items.map(r=>line(r.name,r.metrics)).join('')+line('Итого по территории',sum(g.items),'turnover-total')).join('')+line('Итого компания (доступные рестораны)',sum(rows),'turnover-total')+'</tbody></table></div><p class="section-note">— нет данных, неполные данные по чекам или нулевой знаменатель. Итоги по доступным отчётам. Общие показатели включают нераспределённые каналы, поэтому доли могут не составлять 100%.</p>';
            }catch(e){if(id===request&&result.isConnected)result.textContent='Ошибка: '+e.message;}
        }
        restoreReportFilters();document.getElementById('order-type-load').addEventListener('click',load);load();
    }

    function renderHourlyAverage(){
        DOM.content.innerHTML='<section class="panel"><button type="button" class="btn sales-report-back" id="avg-back">← К списку отчётов</button><div class="hourly-report-filters"><label>Ресторан <select class="form-input" id="avg-rest" disabled></select></label><button class="btn btn-primary" id="avg-load">Обновить</button></div><div id="avg-result" aria-live="polite"></div></section>';
        const select=document.getElementById('avg-rest'),result=document.getElementById('avg-result');
        select.replaceChildren(...(state.activeRestaurants||[]).map(r=>new Option(r.name,r.key)));
        restoreReportFilters();
        let seq=0;
        async function load(){
            const id=++seq;
            result.textContent='Загрузка…';
            try{
                const res=await apiFetch('/api/sales/hourly-average',{method:'POST',body:JSON.stringify({restaurant_key:select.value||null})});
                if(id!==seq||!result.isConnected)return;
                select.replaceChildren(...(res.restaurants||[]).map(r=>new Option(r.name,r.key)));
                select.value=res.restaurant_key||'';select.disabled=!res.restaurants.length;saveReportState();
                if(!res.restaurant_key){result.textContent='Нет доступных ресторанов';return;}
                const names=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'],days=res.days;
                const cell=v=>'<td>'+esc(v==null?'—':money(v))+'</td>';
                const rows=Array.from({length:24},(_,h)=>'<tr><th scope="row">'+String(h).padStart(2,'0')+':00</th>'+days.map(d=>cell(d.hours[h])).join('')+'</tr>').join('');
                result.innerHTML='<div class="turnover-report-scroll"><table class="turnover-report-table"><thead><tr><th>Час</th>'+days.map((d,i)=>'<th>'+names[i]+' ('+d.available.length+'/3)</th>').join('')+'</tr></thead><tbody>'+rows+'</tbody></table></div><p class="section-note">Средняя выручка за отдельный час, не накопительно. Последние три завершённых одноимённых дня по Москве. Отсутствующие дни исключаются; отсутствующий час в загруженном дне считается нулём. Полнота загрузки дня не проверяется.</p><p class="section-note">'+days.map((d,i)=>names[i]+': '+d.dates.map(x=>esc(formatDate(x))+(d.available.includes(x)?'':' (нет данных)')).join(', ')).join(' · ')+'</p>';
            }catch(e){if(id===seq&&result.isConnected)result.textContent='Ошибка: '+e.message;}
        }
        document.getElementById('avg-back').addEventListener('click',renderReportCatalog);
        document.getElementById('avg-load').addEventListener('click',load);
        select.addEventListener('change',load);load();
    }

    function renderSameStoreGrowth(){
        const today=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
        const shift=(value,mode)=>{
            const d=new Date(value+'T12:00:00Z');
            if(mode==='week')d.setUTCDate(d.getUTCDate()-7);
            else {const m=d.getUTCMonth();d.setUTCFullYear(d.getUTCFullYear()-1);if(d.getUTCMonth()!==m)d.setUTCDate(0);}
            return d.toISOString().slice(0,10);
        };
        DOM.content.innerHTML='<section class="panel"><button type="button" class="btn sales-report-back" id="growth-back">← К списку отчётов</button><div class="hourly-report-filters"><label>Режим <select class="form-input" id="growth-mode"><option value="year">Прошлый год</option><option value="week">Прошлая неделя</option><option value="custom">Свой период</option></select></label><label>Текущий с <input type="date" class="form-input" id="growth-from" value="'+today+'"></label><label>Текущий по <input type="date" class="form-input" id="growth-to" value="'+today+'"></label><label>Сравнение с <input type="date" class="form-input" id="growth-prior-from"></label><label>Сравнение по <input type="date" class="form-input" id="growth-prior-to"></label><button class="btn btn-primary" id="growth-load">Сформировать</button></div><div id="growth-result" aria-live="polite"></div></section>';
        const el=id=>document.getElementById('growth-'+id);
        const result=el('result');
        let request=0;
        function sync(){
            const mode=el('mode').value;
            for(const k of ['from','to']){
                const prior=el('prior-'+k);
                prior.disabled=mode!=='custom';
                if(mode!=='custom')prior.value=el(k).value?shift(el(k).value,mode):'';
            }
        }
        async function load(){
            const id=++request;sync();
            const a={date_from:el('from').value,date_to:el('to').value},b={date_from:el('prior-from').value,date_to:el('prior-to').value};
            const valid=p=>p.date_from&&p.date_to&&p.date_from<=p.date_to;
            if(!valid(a)||!valid(b)){result.textContent='Выберите корректные периоды';return;}
            const duration=p=>(Date.parse(p.date_to)-Date.parse(p.date_from))/86400000;
            if(duration(a)!==duration(b)&&el('mode').value==='custom'){result.textContent='Выберите периоды одинаковой продолжительности';return;}
            result.textContent='Загрузка…';
            try{
                const fetchPeriod=p=>apiFetch('/api/sales/order-type-report',{method:'POST',body:JSON.stringify(p)});
                const [current,prior]=await Promise.all([fetchPeriod(a),fetchPeriod(b)]);
                if(id!==request||!result.isConnected)return;
                const previous=new Map((prior.data||[]).map(r=>[r.key,r.metrics]));
                const rows=(current.data||[]).map(r=>({...r,prior:previous.get(r.key)})),groups=new Map();
                for(const r of rows){const k=r.territory_manager_id??'unassigned';if(!groups.has(k))groups.set(k,{name:r.territory_manager_name||'Без территории',items:[]});groups.get(k).items.push(r);}
                const comparable=items=>items.filter(r=>r.metrics!=null&&r.prior!=null);
                const growth=(items,k,m)=>{
                    const paired=comparable(items).filter(r=>r.metrics[k][m]!=null&&r.prior[k][m]!=null);
                    if(!paired.length)return null;
                    const base=paired.reduce((n,r)=>n+r.prior[k][m],0),now=paired.reduce((n,r)=>n+r.metrics[k][m],0);
                    return base===0?null:100*(now-base)/base;
                };
                const cell=v=>v==null?'<td>—</td>':'<td class="'+(v>0?'growth-positive':v<0?'growth-negative':'')+'">'+(v>0?'+':'')+v.toLocaleString('ru-RU',{maximumFractionDigits:1})+'%</td>';
                const line=(name,items,cls='')=>'<tr class="'+cls+'"><th scope="row">'+esc(name)+'</th>'+['total','hall','delivery'].map(k=>cell(growth(items,k,'sales'))+cell(growth(items,k,'checks'))).join('')+'</tr>';
                const coverage=items=>comparable(items).length+'/'+items.length;
                result.innerHTML='<p class="section-note">Текущий: '+esc(formatDate(a.date_from))+' — '+esc(formatDate(a.date_to))+' · База: '+esc(formatDate(b.date_from))+' — '+esc(formatDate(b.date_to))+' · Сопоставимые рестораны: '+coverage(rows)+'</p><div class="turnover-report-scroll"><table class="turnover-report-table growth-report"><thead><tr><th rowspan="2">Ресторан</th><th colspan="2">Общие</th><th colspan="2" class="order-type-hall">Зал</th><th colspan="2" class="order-type-delivery">Доставка</th></tr><tr>'+('<th>SSSG</th><th>SSTG</th>').repeat(3)+'</tr></thead><tbody>'+Array.from(groups.values()).map(g=>'<tr class="turnover-territory"><th colspan="7">'+esc(g.name)+' · '+coverage(g.items)+'</th></tr>'+g.items.map(r=>line(r.name,[r])).join('')+line('Итого по территории',g.items,'turnover-total')).join('')+line('Итого компания (доступные рестораны)',rows,'turnover-total')+'</tbody></table></div><p class="section-note">SSSG — динамика ТО, SSTG — динамика чеков. Сопоставимость определяется наличием данных в обоих периодах, а не датой открытия. Для каждого показателя используются парные доступные данные; полнота всех дней не гарантируется. — нет базы или база равна нулю.</p>';
            }catch(e){if(id===request&&result.isConnected)result.textContent='Ошибка: '+e.message;}
        }
        el('back').addEventListener('click',renderReportCatalog);
        for(const k of ['mode','from','to','prior-from','prior-to'])el(k).addEventListener('change',()=>{++request;sync();result.textContent='Нажмите «Сформировать»';});
        el('load').addEventListener('click',load);load();
    }

    function renderHourlyComparison(){
        const now=new Date(), today=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(now);
        const priorDate=new Date(today+'T12:00:00Z');priorDate.setUTCDate(priorDate.getUTCDate()-7);
        const hour=Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Moscow',hour:'2-digit',hourCycle:'h23'}).format(now));
        DOM.content.innerHTML='<section class="panel sales-hourly-report"><button type="button" class="btn sales-report-back" id="sales-report-back">← К списку отчётов</button><p>Накопленный ТО до выбранного часа (МСК). Сравниваются одинаковые часы обеих дат.</p><div class="hourly-report-filters"><label>Предыдущая дата <input class="form-input" type="date" id="hourly-prior" value="'+priorDate.toISOString().slice(0,10)+'"></label><label>Текущая дата <input class="form-input" type="date" id="hourly-current" value="'+today+'"></label><label>До времени <select class="form-input" id="hourly-cutoff">'+Array.from({length:25},(_,h)=>'<option value="'+h+'" '+(h===hour?'selected':'')+'>'+String(h).padStart(2,'0')+':00</option>').join('')+'</select></label><button class="btn btn-primary" id="hourly-refresh">Сформировать</button></div><div id="hourly-result" aria-live="polite"></div></section>';
        document.getElementById('sales-report-back').addEventListener('click',renderReportCatalog);
        const result=document.getElementById('hourly-result');
        let request=0;
        async function load(){
            const id=++request;
            const current=document.getElementById('hourly-current').value,previous=document.getElementById('hourly-prior').value,cutoff=Number(document.getElementById('hourly-cutoff').value);
            if(!current||!previous||current===previous){result.textContent='Выберите две разные даты';return;}
            result.textContent='Загрузка…';
            try{
                const res=await apiFetch('/api/sales/hourly-comparison',{method:'POST',body:JSON.stringify({current,previous,cutoff})});
                if(id!==request||!result.isConnected)return;
                const rows=res.data||[];
                const value=(x,k)=>x==null?null:x[k];
                const cell=v=>v==null?'—':money(v);
                const change=(a,b)=>a==null||b==null?null:a-b;
                const percent=(a,b)=>a==null||b==null||b===0?null:(a/b-1)*100;
                const tone=d=>d>0?'hourly-up':d<0?'hourly-down':'';
                const delta=(a,b)=>{const d=change(a,b),p=percent(a,b);return '<td class="'+tone(d)+'">'+(d==null?'—':(d>0?'+':'')+money(d))+'</td><td class="'+tone(p)+'">'+(p==null?'—':(p>0?'+':'')+p.toFixed(1).replace('.',',')+'%')+'</td>';};
                const sum=(side,items=rows)=>Object.fromEntries(['hall','delivery','total'].map(k=>{const values=items.map(r=>value(r[side],k)).filter(v=>v!=null&&Number.isFinite(Number(v)));return [k,values.length?values.reduce((a,v)=>a+Number(v),0):null];}));
                const coverage=(items=rows)=>'Отчёты: '+items.filter(r=>value(r.previous,'total')!=null).length+'/'+items.length+' за '+formatDate(previous)+'; '+items.filter(r=>value(r.current,'total')!=null).length+'/'+items.length+' за '+formatDate(current);
                const groups=new Map();
                for(const r of rows){
                    const key=r.territory_manager_id??'unassigned';
                    if(!groups.has(key))groups.set(key,{name:r.territory_manager_name||(r.territory_manager_id==null?'Без территории':'ТУ #'+r.territory_manager_id),items:[]});
                    groups.get(key).items.push(r);
                }
                const company={name:'Компания (доступные рестораны)',current:sum('current'),previous:sum('previous')};
                const heading='<thead><tr><th>Канал продаж</th><th>'+esc(formatDate(previous))+'</th><th>'+esc(formatDate(current))+'</th><th>Разница, ₽</th><th>Динамика, %</th></tr></thead>';
                const lines=r=>['hall','delivery','total'].map(k=>'<tr class="'+(k==='total'?'hourly-total':'')+'"><th>'+({hall:'Касса',delivery:'Доставка',total:'Общий ТО'}[k])+'</th><td>'+cell(value(r.previous,k))+'</td><td>'+cell(value(r.current,k))+'</td>'+delta(value(r.current,k),value(r.previous,k))+'</tr>').join('');
                const block=(r,kind='')=>'<tr class="hourly-restaurant-heading '+kind+'"><th colspan="5">'+esc(r.name)+'</th></tr>'+lines(r);
                const mobileCard=(r,kind='')=>'<article class="hourly-mobile-card '+kind+'"><h4>'+esc(r.name)+'</h4><table>'+heading+'<tbody>'+lines(r)+'</tbody></table></article>';
                result.innerHTML='<div class="hourly-company-top"><h3>Итог компании</h3><p class="section-note">'+esc(coverage())+'</p><div class="hourly-table-scroll"><table class="hourly-report-table">'+heading+'<tbody>'+lines(company)+'</tbody></table></div><div class="hourly-mobile-results">'+mobileCard(company,'hourly-company')+'</div></div><div class="hourly-report-filters hourly-analysis-controls"><label>Рестораны<select class="form-input" id="hourly-direction"><option value="all">Все</option><option value="up">Рост</option><option value="down">Падение</option></select></label><label>Сортировка<select class="form-input" id="hourly-sort"><option value="name">По названию</option><option value="up">Наибольший рост, %</option><option value="down">Наибольшее падение, %</option></select></label></div><div id="hourly-groups"></div><p class="section-note">— нет данных или базы сравнения. Общий ТО включает нераспределённые каналы. Итоги по всем доступным ресторанам территории и компании, независимо от фильтра; итоги суммируют имеющиеся отчёты; при неполном покрытии сравнение может быть нерепрезентативным.</p>';
                const direction=result.querySelector('#hourly-direction'),sort=result.querySelector('#hourly-sort'),target=result.querySelector('#hourly-groups');
                const metric=r=>percent(value(r.current,'total'),value(r.previous,'total'));
                const renderGroups=()=>{
                    const collapsed=new Set(Array.from(target.querySelectorAll('details:not([open])')).map(d=>d.dataset.group));
                    target.innerHTML=Array.from(groups.entries()).sort((a,b)=>a[1].name.localeCompare(b[1].name,'ru')).map(([key,g])=>{
                        const items=g.items.filter(r=>{const d=change(value(r.current,'total'),value(r.previous,'total'));return direction.value==='all'||(direction.value==='up'?d>0:d<0);}).sort((a,b)=>{
                            if(sort.value==='name')return a.name.localeCompare(b.name,'ru');
                            const x=metric(a),y=metric(b);if(x==null||y==null)return x==null?(y==null?0:1):-1;
                            return sort.value==='up'?y-x:x-y;
                        });
                        if(!items.length)return '';
                        const summary={name:'Итого: '+g.name+' · '+coverage(g.items),current:sum('current',g.items),previous:sum('previous',g.items)};
                        return '<details class="hourly-territory-details" data-group="'+esc(String(key))+'" '+(collapsed.has(String(key))?'':'open')+'><summary>Территория: '+esc(g.name)+' · '+items.length+' / '+g.items.length+'</summary><div class="hourly-table-scroll"><table class="hourly-report-table">'+heading+'<tbody>'+items.map(r=>block(r)).join('')+block(summary,'hourly-summary')+'</tbody></table></div><div class="hourly-mobile-results">'+items.map(r=>mobileCard(r)).join('')+mobileCard(summary,'hourly-summary')+'</div></details>';
                    }).join('')||'<p>Нет ресторанов по выбранному фильтру</p>';
                };
                direction.addEventListener('change',renderGroups);sort.addEventListener('change',renderGroups);renderGroups();
            }catch(e){if(id===request&&result.isConnected)result.textContent='Ошибка: '+e.message;}
        }
        restoreReportFilters();document.getElementById('hourly-refresh').addEventListener('click',load);
        load();
    }

    const money = formatCurrency;
    function restRows(rows) {
        return rows.map((r,i) => '<tr><td>'+(i+1)+'</td><td><strong>'+esc(r.name)+'</strong></td><td>'+money(r.total_sales)+'</td></tr>').join('');
    }
    function dashboardDateRange() {
        const today=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
        if(DOM.periodSelect.value==='custom')return;
        const count={'1d':1,'7d':7,'30d':30,'90d':90,'365d':365}[DOM.periodSelect.value]||1;
        const start=new Date(today+'T12:00:00Z');
        const yesterday=DOM.periodSelect.value==='yesterday';
        start.setUTCDate(start.getUTCDate()-(yesterday?1:count-1));
        DOM.dateFrom.value=start.toISOString().slice(0,10);
        DOM.dateTo.value=yesterday?DOM.dateFrom.value:today;
    }

    // Store only non-sensitive layout preferences, never financial values or tokens.
    const overviewChannelKeys=overviewChannels.map(([key])=>key);
    const executiveCardIds=['sales',...overviewChannelKeys,'checks','average','discounts'];
    const executiveCardValues=new Map();
    let executiveLayoutScope='legacy';
    const executivePresetLayouts={
        network:{name:'Управление сетью',order:[...executiveCardIds],hidden:[]},
        operations:{name:'Оперативный контроль',order:['change','sales','hall','delivery','checks','average','discounts'],hidden:['discounts']},
        finance:{name:'Финансовая аналитика',order:['sales','discounts','average','checks','change','hall','delivery'],hidden:['delivery']},
        personal:{name:'Мой дашборд',order:[...executiveCardIds],hidden:[]}
    };
    const executiveWidgetIds=['trend','structure','ranking','insights'];
    const executiveWidgetNames={trend:'Динамика товарооборота',structure:'Структура продаж',ranking:'Эффективность ресторанов',insights:'WOKKER Insights'};
    function normalizeExecutiveLayout(saved){
        saved=saved&&typeof saved==='object'?saved:{};
        const order=Array.isArray(saved.order)?[...new Set(saved.order.filter(k=>executiveCardIds.includes(k)))]:[];
        const hidden=Array.isArray(saved.hidden)?[...new Set(saved.hidden.filter(k=>executiveCardIds.includes(k)))].slice(0,executiveCardIds.length-1):[];
        const widgets=Array.isArray(saved.widgets)?[...new Set(saved.widgets.filter(k=>executiveWidgetIds.includes(k)))]:[];
        const validWidgets=key=>Array.isArray(saved[key])?[...new Set(saved[key].filter(k=>executiveWidgetIds.includes(k)))]:[];
        return {widgets:[...widgets,...executiveWidgetIds.filter(k=>!widgets.includes(k))],hiddenWidgets:validWidgets('hiddenWidgets').slice(0,3),wideWidgets:validWidgets('wideWidgets'),compact:!!saved.compact,order:[...order,...executiveCardIds.filter(k=>!order.includes(k))],hidden,chartSize:['compact','standard','large'].includes(saved.chartSize)?saved.chartSize:'standard',chartWidth:['normal','wide'].includes(saved.chartWidth)?saved.chartWidth:'normal'};
    }
    function executiveProfileKey(){return 'wokker-sales-executive-profiles-v1:'+executiveLayoutScope;}
    function executiveProfiles(){
        let saved={};
        try{saved=JSON.parse(localStorage.getItem(executiveProfileKey()))||{};}catch(_){}
        const profiles=Object.fromEntries(Object.entries(executivePresetLayouts).map(([id,p])=>[id,{name:p.name,...normalizeExecutiveLayout(saved.profiles?.[id]||p)}]));
        if(saved.profiles&&typeof saved.profiles==='object')Object.entries(saved.profiles).slice(0,24).forEach(([id,p])=>{
            if(/^custom-[a-z0-9-]{1,60}$/.test(id)&&typeof p?.name==='string'&&p.name.trim())profiles[id]={name:p.name.slice(0,60),...normalizeExecutiveLayout(p)};
        });
        const active=Object.prototype.hasOwnProperty.call(profiles,saved.active)?saved.active:'personal';
        return {active,profiles};
    }
    function executiveWriteProfiles(config){try{localStorage.setItem(executiveProfileKey(),JSON.stringify(config));}catch(_){showToast('Не удалось сохранить расположение в браузере','error');}}
    function executiveLayout(){const config=executiveProfiles();return normalizeExecutiveLayout(config.profiles[config.active]);}
    function executiveSave(layout){const config=executiveProfiles();config.profiles[config.active]={...config.profiles[config.active],...normalizeExecutiveLayout(layout)};executiveWriteProfiles(config);}
    function executiveMetricDetail(id,title){
        const data=state.dashboardData;
        if(!data)return;
        const metrics={sales:'sales',average:'avg_check',checks:'checks',discounts:'discounts',delivery:'delivery',hall:'hall',app:'app',kiosk:'kiosk',other:'other',change:'sales'};
        const metric=metrics[id];if(!metric)return;
        if(document.querySelector('.executive-metric-dialog[open]'))return;
        const dialog=document.createElement('dialog');dialog.className='executive-search-dialog executive-metric-dialog v47-drawer';dialog.setAttribute('aria-label',title+' по ресторанам');
        const top=document.createElement('div');top.className='executive-search-heading';
        const heading=document.createElement('h2');heading.textContent=title+' по ресторанам';
        const close=document.createElement('button');close.type='button';close.className='btn btn-secondary';close.textContent='Закрыть';close.onclick=()=>dialog.close();top.append(heading,close);dialog.append(top);
        const period=document.createElement('p');period.className='section-note executive-metric-period';const previous=data.overview?.previous_metrics||{};period.textContent='Канал: '+(executiveChannelLabels[data.overview?.channel||'all']||'Все каналы')+' · Период: '+formatDate(DOM.dateFrom.value)+' — '+formatDate(DOM.dateTo.value)+(previous.date_from?' · Сравнение: '+formatDate(previous.date_from)+' — '+formatDate(previous.date_to):'')+(data.overview?.cutoff_hour==null?'':' · До '+String(data.overview.cutoff_hour).padStart(2,'0')+':00 МСК');dialog.append(period);
        const wrap=document.createElement('div');wrap.className='table-wrap executive-table';
        const table=document.createElement('table');table.className='table';
        const discountDetail=id==='discounts';
        table.innerHTML='<thead><tr><th>Ресторан</th><th>Текущий период</th><th>Сравнение</th><th>Изменение</th>'+(discountDetail?'<th>Доля скидок</th><th>Прошлая доля</th><th>Изм., п.п.</th>':'')+'</tr></thead><tbody></tbody>';
        const body=table.querySelector('tbody'), format=v=>v==null?'—':metric==='checks'?formatNumber(v):money(v);
        const rows=[...(data.executive_restaurants||[])];
        rows.sort((a,b)=>(b.current?.[discountDetail?'discount_share':metric]??-Infinity)-(a.current?.[discountDetail?'discount_share':metric]??-Infinity));
        rows.forEach(r=>{const c=r.current?.[metric],p=r.previous?.[metric];const tr=document.createElement('tr');const values=[r.name,format(c),format(p),format(c==null||p==null?null:c-p)];if(discountDetail){const cs=r.current?.discount_share,ps=r.previous?.discount_share;values.push(cs==null?'—':cs.toFixed(1)+'%',ps==null?'—':ps.toFixed(1)+'%',cs==null||ps==null?'—':((cs-ps)>0?'+':'')+(cs-ps).toFixed(1));}values.forEach((value,i)=>{const td=document.createElement(i===0?'th':'td');if(i===0)td.scope='row';td.textContent=value;tr.append(td);});body.append(tr);});
        if(!rows.length){const tr=document.createElement('tr'),td=document.createElement('td');td.colSpan=discountDetail?7:4;td.textContent='Нет данных за выбранный период';tr.append(td);body.append(tr);}
        wrap.append(table);dialog.append(wrap);
        const exportButton=document.createElement('button');exportButton.className='btn btn-secondary';exportButton.type='button';exportButton.textContent='Экспорт CSV';exportButton.onclick=()=>executiveExportTable(table,'sales-kpi-'+id+'.csv');dialog.append(exportButton);
        const focus=document.activeElement;dialog.addEventListener('close',()=>{dialog.remove();if(focus?.isConnected)focus.focus();},{once:true});document.body.append(dialog);dialog.showModal();
    }

    function executiveCards(){
        const grid=DOM.content.querySelector('.sales-v2-kpis');
        if(!grid)return;
        const layout=executiveLayout(), cards=new Map(Array.from(grid.children).map(c=>[c.dataset.executiveCard,c]));
        const widgetGrid=DOM.content.querySelector('.sales-chart-filter-layout'),widgets=new Map(Array.from(widgetGrid.querySelectorAll('[data-widget]')).map(w=>[w.dataset.widget,w]));
        const bar=document.createElement('div');bar.className='executive-layout-toolbar';
        bar.innerHTML='<div class="executive-profile-bar"><label>Рабочее пространство <select class="form-input" id="executive-profile-select"></select></label><button type="button" class="btn btn-secondary" id="executive-customize" aria-expanded="false"><svg class="sales-action-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h8m4 0h4M4 17h4m4 0h8M14 4v6M10 14v6"/></svg>Настроить дашборд</button></div><div class="executive-layout-options" hidden></div>';
        grid.before(bar);
        const toggle=bar.querySelector('#executive-customize'), options=bar.querySelector('.executive-layout-options'), profileSelect=bar.querySelector('#executive-profile-select');
        const actions=document.querySelector('.v47-page-actions');actions.querySelector('#executive-customize')?.remove();actions.querySelector('.v47-workspace-select')?.remove();
        const profileControl=profileSelect.closest('label');profileControl.className='v47-workspace-select';profileControl.replaceChildren(profileSelect);profileSelect.setAttribute('aria-label','Рабочее пространство');actions.prepend(profileControl,toggle);
        bar.querySelector('.executive-profile-bar')?.remove();
        const fillProfiles=()=>{const config=executiveProfiles();profileSelect.replaceChildren();Object.entries(config.profiles).forEach(([id,p])=>{const op=document.createElement('option');op.value=id;op.textContent=p.name;profileSelect.append(op);});profileSelect.value=config.active;};
        fillProfiles();
        const switchProfile=id=>{const config=executiveProfiles();if(!Object.prototype.hasOwnProperty.call(config.profiles,id))return;config.active=id;executiveWriteProfiles(config);Object.assign(layout,normalizeExecutiveLayout(config.profiles[id]));apply();if(editing)refresh();};
        profileSelect.onchange=()=>{if(editing)executiveSave(layout);switchProfile(profileSelect.value);};

        const groups=[['Продажи по каналам',overviewChannelKeys],['Чеки и скидки',['checks','average','discounts']]].map(([name,ids])=>{
            const section=document.createElement('section'), heading=document.createElement('h3');
            section.className='v47-kpi-group';section.setAttribute('aria-label',name);
            heading.textContent=name;section.append(heading);return {section,ids};
        });
        let editing=false, dragged=null;
        const apply=()=>{layout.order.forEach(id=>{const c=cards.get(id);if(c){grid.append(c);c.hidden=!editing&&layout.hidden.includes(id);c.draggable=editing;c.classList.toggle('executive-editable',editing);const detail=c.querySelector('.executive-metric-open');if(detail)detail.disabled=editing;}});
            const formerOrder=['sales','hall','delivery','checks','average','discounts','app','kiosk','other'];
            const grouped=!editing&&!layout.hidden.some(id=>cards.has(id))&&
                [executiveCardIds,formerOrder].some(order=>layout.order.every((id,i)=>id===order[i]));
            if(grouped)grid.prepend(cards.get('sales'));
            grid.classList.toggle('v47-kpis-grouped',grouped);
            groups.forEach(({section,ids})=>{
                if(!grouped){section.remove();return;}
                const present=ids.map(id=>cards.get(id)).filter(Boolean);
                if(present.length){present.forEach(card=>section.append(card));grid.append(section);}
                else section.remove();
            });
            const chart=DOM.content.querySelector('.sales-chart-filter-layout');if(chart){chart.dataset.chartSize=layout.chartSize;chart.dataset.chartWidth=layout.chartWidth;layout.widgets.forEach(id=>{const w=widgets.get(id);if(w){chart.append(w);w.hidden=!editing&&layout.hiddenWidgets.includes(id);w.classList.toggle('v47-wide',layout.wideWidgets.includes(id));w.classList.toggle('v47-editing',editing);w.draggable=editing;}});}grid.closest('.v47-overview').classList.toggle('v47-compact',layout.compact);};
        const refresh=()=>{
            options.replaceChildren();
            const visibleOrder=layout.order.filter(id=>cards.has(id));
            visibleOrder.forEach(id=>{
                const card=cards.get(id);
                const line=document.createElement('div');line.className='executive-layout-option';
                const label=document.createElement('label'), check=document.createElement('input');check.type='checkbox';check.checked=!layout.hidden.includes(id);
                label.append(check,document.createTextNode(card.querySelector('.sales-v2-kpi-heading span:last-child').textContent));
                check.onchange=()=>{layout.hidden=layout.hidden.filter(k=>k!==id);if(!check.checked){if(layout.hidden.filter(id=>cards.has(id)).length>=cards.size-1){check.checked=true;return;}layout.hidden.push(id);}apply();};
                line.append(label);
                [-1,1].forEach(step=>{const b=document.createElement('button');b.type='button';b.className='btn btn-secondary';b.textContent=step<0?'↑':'↓';b.setAttribute('aria-label',(step<0?'Выше: ':'Ниже: ')+label.textContent);const i=visibleOrder.indexOf(id);b.disabled=i+step<0||i+step>=visibleOrder.length;b.onclick=()=>{const j=layout.order.indexOf(id),k=layout.order.indexOf(visibleOrder[i+step]);[layout.order[j],layout.order[k]]=[layout.order[k],layout.order[j]];apply();refresh();};line.append(b);});
                options.append(line);
            });
            const widgetTitle=document.createElement('h3');widgetTitle.textContent='Аналитические блоки';options.append(widgetTitle);
            layout.widgets.forEach(id=>{
                const line=document.createElement('div');line.className='executive-layout-option v47-widget-option';
                const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.checked=!layout.hiddenWidgets.includes(id);label.append(check,document.createTextNode(executiveWidgetNames[id]));
                check.onchange=()=>{layout.hiddenWidgets=layout.hiddenWidgets.filter(k=>k!==id);if(!check.checked){if(layout.hiddenWidgets.length>=widgets.size-1){check.checked=true;return;}layout.hiddenWidgets.push(id);}apply();};
                line.append(label);
                [-1,1].forEach(step=>{const b=document.createElement('button');b.type='button';b.className='btn btn-secondary';b.textContent=step<0?'↑':'↓';b.setAttribute('aria-label',(step<0?'Выше: ':'Ниже: ')+executiveWidgetNames[id]);const i=layout.widgets.indexOf(id);b.disabled=i+step<0||i+step>=layout.widgets.length;b.onclick=()=>{const j=layout.widgets.indexOf(id);[layout.widgets[j],layout.widgets[j+step]]=[layout.widgets[j+step],layout.widgets[j]];apply();refresh();};line.append(b);});
                const wide=document.createElement('button');wide.type='button';wide.className='btn btn-secondary';wide.textContent='↔';wide.setAttribute('aria-label','На всю ширину: '+executiveWidgetNames[id]);wide.setAttribute('aria-pressed',String(layout.wideWidgets.includes(id)));wide.onclick=()=>{layout.wideWidgets=layout.wideWidgets.includes(id)?layout.wideWidgets.filter(k=>k!==id):[...layout.wideWidgets,id];apply();refresh();};line.append(wide);options.append(line);
            });
            const density=document.createElement('label'),dense=document.createElement('input');dense.type='checkbox';dense.checked=layout.compact;density.append(dense,document.createTextNode('Компактная плотность'));dense.onchange=()=>{layout.compact=dense.checked;apply();};options.append(density);
            const reset=document.createElement('button');reset.type='button';reset.className='btn btn-secondary';reset.textContent='Сбросить расположение';reset.onclick=()=>{Object.assign(layout,normalizeExecutiveLayout({}));apply();refresh();};options.append(reset);
            const profileTools=document.createElement('div');profileTools.className='executive-profile-tools';
            const name=document.createElement('input');name.type='text';name.maxLength=60;name.placeholder='Название нового пространства';name.className='form-input';name.setAttribute('aria-label','Название рабочего пространства');
            const create=document.createElement('button');create.type='button';create.className='btn btn-secondary';create.textContent='Создать пространство';
            create.onclick=()=>{const title=name.value.trim();if(!title){name.focus();return;}const config=executiveProfiles();if(Object.keys(config.profiles).length>=20){showToast('Достигнут лимит рабочих пространств','error');return;}const id='custom-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,8);config.profiles[config.active]={...config.profiles[config.active],...normalizeExecutiveLayout(layout)};config.profiles[id]={name:title,...normalizeExecutiveLayout(layout)};config.active=id;executiveWriteProfiles(config);fillProfiles();refresh();};
            profileTools.append(name,create);
            const active=executiveProfiles().active;
            if(active.startsWith('custom-')){const remove=document.createElement('button');remove.type='button';remove.className='btn btn-secondary';remove.textContent='Удалить пространство';remove.onclick=()=>{const config=executiveProfiles();delete config.profiles[config.active];config.active='personal';executiveWriteProfiles(config);fillProfiles();Object.assign(layout,normalizeExecutiveLayout(config.profiles.personal));apply();refresh();};profileTools.append(remove);}
            const sizes=document.createElement('div');sizes.className='executive-profile-tools';
            const sizeControls=[['chartSize','Высота графика',[['compact','Компактная'],['standard','Стандартная'],['large','Увеличенная']]],['chartWidth','Ширина графика',[['normal','С фильтром сбоку'],['wide','На всю ширину']]]];
            sizeControls.forEach(([key,title,values])=>{const label=document.createElement('label'),select=document.createElement('select');label.textContent=title;select.className='form-input';select.setAttribute('aria-label',title);values.forEach(([value,text])=>{const o=document.createElement('option');o.value=value;o.textContent=text;select.append(o);});select.value=layout[key];select.onchange=()=>{layout[key]=select.value;apply();};label.append(select);sizes.append(label);});
            options.append(sizes,profileTools);
        };
        toggle.onclick=()=>{editing=!editing;toggle.textContent=editing?'Готово':'Настроить дашборд';toggle.setAttribute('aria-expanded',String(editing));options.hidden=!editing;bar.hidden=!editing;if(editing)refresh();else executiveSave(layout);apply();};
        let draggedWidget=null;
        widgets.forEach((w,id)=>{
            w.addEventListener('dragstart',e=>{if(!editing){e.preventDefault();return;}draggedWidget=id;e.dataTransfer.setData('text/plain',id);e.dataTransfer.effectAllowed='move';});
            w.addEventListener('dragover',e=>{if(editing&&draggedWidget)e.preventDefault();});
            w.addEventListener('drop',e=>{if(!editing||!draggedWidget)return;e.preventDefault();const from=layout.widgets.indexOf(draggedWidget),to=layout.widgets.indexOf(id);layout.widgets.splice(from,1);layout.widgets.splice(to,0,draggedWidget);draggedWidget=null;apply();refresh();});
            w.addEventListener('dragend',()=>{draggedWidget=null;});
        });
        const bindCard=(card,id)=>{
            const title=id==='sales'?'Товарооборот':card.querySelector('.sales-v2-kpi-heading span:last-child').textContent;
            const detail=document.createElement('button');detail.type='button';detail.className='executive-metric-open v47-card-hit';detail.textContent='По ресторанам';detail.setAttribute('aria-label',title+' по ресторанам');detail.onclick=()=>{if(!editing)executiveMetricDetail(id,title);};
            card.append(detail);
            card.addEventListener('dragstart',e=>{if(!editing){e.preventDefault();return;}dragged=id;e.dataTransfer.setData('text/plain',id);e.dataTransfer.effectAllowed='move';});
            card.addEventListener('dragover',e=>{if(editing&&dragged)e.preventDefault();});
            card.addEventListener('drop',e=>{if(!editing||!dragged)return;e.preventDefault();const from=layout.order.indexOf(dragged),to=layout.order.indexOf(id);layout.order.splice(from,1);layout.order.splice(to,0,dragged);dragged=null;apply();refresh();});
            card.addEventListener('dragend',()=>{dragged=null;});
            const value=card.querySelector('strong'), target=Number(card.dataset.executiveValue), raw=card.dataset.executiveValue;
            const prev=executiveCardValues.get(id);executiveCardValues.set(id,raw===''?null:target);
            if(raw===''||!Number.isFinite(target)||prev==null||prev===target||matchMedia('(prefers-reduced-motion: reduce)').matches)return;
            const final=value.textContent, fmt=card.dataset.executiveFormat;
            const format=n=>fmt==='percent'?n.toFixed(1)+'%':fmt==='number'?formatNumber(Math.round(n)):money(n);
            const start=performance.now();
            function tick(now){if(!value.isConnected)return;const t=Math.min(1,(now-start)/340);value.textContent=t===1?final:format(prev+(target-prev)*(1-Math.pow(1-t,3)));if(t<1)requestAnimationFrame(tick);}
            requestAnimationFrame(tick);
        };
        cards.forEach(bindCard);
        refreshOverviewChannelCards=(data)=>{
            if(!grid.isConnected)return;
            const updated=overviewChannelKpis(data);
            let layoutChanged=false;
            for(const id of overviewChannelKeys){
                const card=cards.get(id), html=updated[id];
                if(!html){if(card){card.remove();cards.delete(id);layoutChanged=true;}continue;}
                const template=document.createElement('template');template.innerHTML=html;
                const next=template.content.firstElementChild;
                if(!card){
                    cards.set(id,next);grid.append(next);bindCard(next,id);layoutChanged=true;continue;
                }
                const value=card.querySelector('strong');
                value.replaceWith(next.querySelector('strong')); // cancel a prior number animation
                card.querySelector('.sales-v2-kpi-footer').replaceWith(next.querySelector('.sales-v2-kpi-footer'));
                card.querySelector('.sales-kpi-comparison')?.remove();
                card.dataset.executiveValue=next.dataset.executiveValue;
                executiveCardValues.set(id,Number(card.dataset.executiveValue));
            }
            if(layoutChanged){apply();if(editing)refresh();}
        };
        bar.hidden=true;apply();
    }

    function renderHourlyPlanRows(rows, configured){
        const value=n=>n==null?'—':money(n);
        if(!configured)return '<tr><td colspan="5">Настройте состав зала, чтобы увидеть темп плана.</td></tr>';
        return rows.map(r=>{
            const p=r.pace||{}, goal=p.plan_to_now, fact=p.actual;
            const comparable=goal>0 && fact!=null;
            const diff=comparable?Math.round((fact-goal)*100)/100:null;
            const status= r.plan==null?'План не задан'
                : r.plan===0?'План равен нулю'
                : p.history_days<2 || !r.pace?'История: '+Number(p.history_days||0)+' из 3 полных дней · нужно 2'
                : !p.as_of?'Нет подтверждённого снимка iiko на сегодня'
                : !comparable?'План к этому времени равен нулю'
                : diff<0?'Отстаёт':diff>0?'Опережает':'По плану';
            const hours=(p.hourly_plan||[]).map((amount,h)=>({amount,h})).filter(item=>item.amount>0);
            const breakdown=hours.length?'<details data-pace-key="'+esc(r.key)+'"><summary>План по часам</summary><ul>'+hours.map(({amount,h})=>'<li>'+String(h).padStart(2,'0')+':00 · '+value(amount)+'</li>').join('')+'</ul></details>':'';
            return '<tr><th scope="row">'+esc(r.name)+'</th><td>'+value(r.plan)+breakdown+'</td><td>'+value(goal)+'</td><td>'+value(fact??r.actual)+(p.as_of?' <small>на '+esc(p.as_of)+' МСК</small>':'')+'</td><td class="'+(diff==null||diff===0?'':diff<0?'negative':'positive')+'">'+status+
                (comparable?' · '+(100*fact/goal).toFixed(1)+'% · '+(diff>0?'+':'')+value(diff):'')+'</td></tr>';
        }).join('')||'<tr><td colspan="5">Нет ресторанов для выбранных условий</td></tr>';
    }

    function watchHourlyPlans(params, requestId, revision){
        liveTurnoverTimer=setTimeout(async()=>{
            if(requestId!==state.dashboardRequest||state.view!=='plans'||!state.token||DOM.workspace.hidden)return;
            if(document.hidden){watchHourlyPlans(params,requestId,revision);return;}
            const controller=new AbortController();
            liveTurnoverController=controller;
            const deadline=setTimeout(()=>controller.abort(),15000);
            try{
                const res=await apiFetch('/api/sales/plans',{method:'POST',signal:controller.signal,body:JSON.stringify(params)});
                if(controller.signal.aborted||requestId!==state.dashboardRequest)return;
                if(!res.data?.intraday){void renderExecutivePlans();return;}
                const {restaurants}=res.data;
                const ready=res.data.pace_ready??res.data.hall_configured;
                const current=JSON.stringify([restaurants,ready]);
                if(current!==revision){
                    const body=document.querySelector('#exec-plan-table tbody');
                    const opened=new Set([...body.querySelectorAll('details[open]')].map(e=>e.dataset.paceKey));
                    body.innerHTML=renderHourlyPlanRows(restaurants,ready);
                    body.querySelectorAll('details').forEach(e=>{e.open=opened.has(e.dataset.paceKey);});
                    revision=current;
                }
                document.getElementById('exec-pace-error').textContent='';
            }catch(_){
                const note=document.getElementById('exec-pace-error');
                if(note&&requestId===state.dashboardRequest)note.textContent='Не удалось обновить. Показан последний полученный снимок.';
            }finally{
                clearTimeout(deadline);
                if(liveTurnoverController===controller){
                    liveTurnoverController=null;
                    if(requestId===state.dashboardRequest)watchHourlyPlans(params,requestId,revision);
                }
            }
        },60000);
    }

    async function renderExecutivePlans(){
        const requestId=invalidateDashboardRequest();
        dashboardDateRange();
        const from=DOM.dateFrom.value,to=DOM.dateTo.value;
        DOM.content.innerHTML='<div class="intro"><div><h2>План-факт</h2><p>Дневные планы и фактические продажи из отчётов iiko.</p></div></div><section class="panel"><div class="loading">Загрузка планов…</div></section>';
        if(!from||!to||from>to){DOM.content.querySelector('.loading').textContent='Выберите корректный период.';return;}
        try{
            const [directory,historic]=await Promise.all([
                apiFetch('/api/sales/restaurants',{method:'POST',body:JSON.stringify({directory_only:true})}),
                apiFetch('/api/sales/restaurants',{method:'POST',body:JSON.stringify({directory_only:true,date_from:from,date_to:to})})
            ]);
            if(state.view!=='plans'||requestId!==state.dashboardRequest)return;
            state.activeRestaurants=directory.data||[];
            state.restaurants=[...new Map([...state.activeRestaurants,...(historic.data||[])].map(r=>[r.key,r])).values()];
            syncTerritoryOptions();
            const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'}).format(new Date());
            const channel=state.planChannel||(from===to&&from===today?'hall':'all');
            const params={action:'get',channel,date_from:from,date_to:to,restaurant_key:singleRestaurantKey(),restaurant_keys:effectiveRestaurantKeys()};
            const res=await apiFetch('/api/sales/plans',{method:'POST',body:JSON.stringify(params)});
            if(state.view!=='plans'||requestId!==state.dashboardRequest)return;
            const data=res.data||{}, rows=data.restaurants||[], days=data.days;
            const value=n=>n==null?'—':money(n);
            const complete=r=>r.plan_days===days&&r.plan!=null;
            const comparable=r=>complete(r)&&r.actual_days===days&&r.actual!=null;
            const pct=r=>comparable(r)&&r.plan>0?r.actual/r.plan*100:null;
            const diff=r=>comparable(r)?r.actual-r.plan:null;
            const planAll=rows.length&&rows.every(complete)?rows.reduce((n,r)=>n+r.plan,0):null;
            const actualAll=rows.some(r=>r.actual!=null)?rows.reduce((n,r)=>n+(r.actual??0),0):null;
            const coverage=rows.reduce((n,r)=>n+r.actual_days,0);
            const possible=rows.length*days;
            const tile=(title,v,note='',tone='')=>'<article class="panel executive-section-metric"><span>'+title+'</span><strong class="'+tone+'">'+v+'</strong><small>'+note+'</small></article>';
            const fullFact=possible>0&&coverage===possible;
            const totalDifference=fullFact&&planAll!=null&&actualAll!=null?actualAll-planAll:null;
            const totalPercent=totalDifference!=null&&planAll>0?actualAll/planAll*100:null;
            const tone=d=>d==null?'':d<0?'negative':d>0?'positive':'';
            const factNote=fullFact?(channel==='hall'?'Зал':'Все каналы')+' · все ресторан-дни':'Загружено '+coverage+' / '+possible+' ресторан-дней';
            const bars=rows.map(r=>{const p=pct(r),d=diff(r);return '<div class="v47-analysis-bar"><div><b>'+esc(r.name)+'</b><strong class="'+tone(d)+'">'+(p==null?'—':p.toFixed(1)+'%')+'</strong></div>'+(p==null?'<p class="section-note">'+(!r.plan_days?'План не задан':!complete(r)?'План заполнен не на все дни':!r.actual_days?'Нет данных о выручке':!comparable(r)?'Выручка загружена не за все дни':'План равен нулю; процент не рассчитывается')+'</p>':'<div class="v47-meter" aria-hidden="true"><i class="'+tone(d)+'" style="width:'+Math.max(0,Math.min(100,p))+'%"></i></div>')+'<div class="v47-plan-bar-note"><span>'+value(r.actual)+' / '+value(r.plan)+'</span><span>'+value(d)+'</span></div></div>';}).join('');
            DOM.content.innerHTML='<div class="intro"><div><h2>План-факт</h2><p>'+esc(formatDate(from)+' — '+formatDate(to))+' · Факт по загруженным данным</p></div></div>'+
                '<section class="panel"><label>Вид плана <select id="exec-plan-channel" class="form-input"><option value="all">Весь ТО</option><option value="hall">Зал</option></select></label></section>'+
                (data.can_edit?'<section class="panel"><h3>Распределить месячный план</h3><p class="section-note">Выберите ресторан и задайте сумму на месяц. Расчёт ничего не сохраняет.</p><form id="exec-plan-month" class="executive-compare-controls"><label>Ресторан<select class="form-input" id="exec-plan-month-restaurant" required></select></label><label>Месяц<input type="month" class="form-input" id="exec-plan-month-date" min="2000-01" max="2100-12" required></label><label>План на месяц, ₽<input class="form-input" id="exec-plan-month-amount" type="number" min="0" max="999999999999.99" step="0.01" required></label><button class="btn btn-primary" type="submit">Рассчитать по дням</button></form><div id="exec-plan-month-preview" aria-live="polite"></div></section>':'')+
                (data.intraday?'<section class="panel"><h3>Темп дневного плана · '+(channel==='hall'?'зал':'все каналы')+'</h3><p class="section-note">План к минуте снимка iiko, накопительно за день. Почасовые доли по тому же дню недели за последние три недели.</p><p id="exec-pace-error" class="section-note" role="status"></p><div class="table-wrap executive-table"><table class="table" id="exec-plan-table"><thead><tr><th>Ресторан</th><th>План на день</th><th>План к этому времени</th><th>Факт</th><th>Темп</th></tr></thead><tbody>'+renderHourlyPlanRows(rows,data.pace_ready??data.hall_configured)+'</tbody></table></div></section>':
                '<section class="executive-section-metrics v47-plan-summary">'+tile('План',value(planAll),'План выбранного периода')+tile('Факт',value(actualAll),factNote)+tile('Выполнение',totalPercent==null?'—':totalPercent.toFixed(1)+'%',fullFact?'От установленного плана':'Не хватает данных',tone(totalDifference))+tile('Отклонение',value(totalDifference),'Факт минус план',tone(totalDifference))+'</section>'+
                '<section class="panel v47-analytics-visual"><h3>Выполнение по ресторанам</h3><p class="section-note">'+esc(factNote)+'. Выполнение и отклонение показаны только при наличии плана и факта за каждый выбранный день. Факт текущего дня может измениться.</p><div class="v47-analysis-bars">'+(bars||'<p class="section-note">Нет ресторанов для выбранных условий</p>')+'</div></section>'+
                '<section class="panel"><h3>Плановые показатели</h3><div class="table-wrap executive-table"><table class="table" id="exec-plan-table"><thead><tr><th>Ресторан</th><th>План</th><th>Факт</th><th>Выполнение</th><th>Отклонение</th><th>Дни плана / факта</th></tr></thead><tbody>'+rows.map(r=>{
                    const p=pct(r),d=diff(r);
                    return '<tr><th scope="row">'+esc(r.name)+'</th><td>'+value(r.plan)+(r.plan!=null&&!complete(r)?' <small>(часть)</small>':'')+'</td><td>'+value(r.actual)+(r.actual!=null&&r.actual_days<days?' <small>(часть)</small>':'')+'</td><td>'+(p==null?'—':'<div class="exec-plan-progress"><strong>'+p.toFixed(1)+'%</strong><span><i style="width:'+Math.max(0,Math.min(p,100))+'%"></i></span></div>')+'</td><td class="'+(d==null?'':d<0?'negative':'positive')+'">'+value(d)+'</td><td>'+r.plan_days+'/'+days+' · '+r.actual_days+'/'+days+'</td></tr>';
                }).join('')+'</tbody></table></div></section>')+
                (data.can_edit&&from===to?'<section class="panel"><h3>Установить дневной план</h3><form id="exec-plan-form" class="executive-compare-controls"><label>Ресторан<select class="form-input" id="exec-plan-restaurant" required></select></label><label>План, ₽<input class="form-input" id="exec-plan-amount" type="number" min="0" max="999999999999.99" step="0.01" required></label><button class="btn btn-primary" type="submit">Сохранить план</button></form></section>':data.can_edit?'<section class="panel"><p>Для редактирования плана выберите один день в фильтре.</p></section>':'<section class="panel"><p>Планы редактирует супер-администратор.</p></section>');
            const type=document.getElementById('exec-plan-channel');
            type.value=channel;
            type.onchange=()=>{state.planChannel=type.value;renderExecutivePlans();};
            if(data.intraday)watchHourlyPlans(params,requestId,JSON.stringify([rows,data.pace_ready??data.hall_configured]));
            const monthForm=document.getElementById('exec-plan-month');
            if(monthForm){
                const restaurant=document.getElementById('exec-plan-month-restaurant'), month=document.getElementById('exec-plan-month-date'),
                    total=document.getElementById('exec-plan-month-amount'), preview=document.getElementById('exec-plan-month-preview');
                state.activeRestaurants.forEach(r=>restaurant.add(new Option(r.name,r.key)));
                if(state.activeRestaurants.some(r=>r.key===singleRestaurantKey()))restaurant.value=singleRestaurantKey();
                month.value=from.slice(0,7);
                let revision=0;
                monthForm.addEventListener('input',()=>{revision++;preview.replaceChildren();});
                monthForm.addEventListener('submit',async e=>{
                    e.preventDefault();
                    const parts=month.value.split('-').map(Number);
                    if(parts.length!==2||parts[0]<2000||parts[0]>2100||parts[1]<1||parts[1]>12)return;
                    const last=new Date(Date.UTC(parts[0],parts[1],0)).getUTCDate();
                    const payload={channel,restaurant_key:restaurant.value,date_from:month.value+'-01',date_to:month.value+'-'+last,amount:total.value};
                    const current=++revision, button=monthForm.querySelector('button');
                    preview.textContent='Рассчитываем план…';button.disabled=true;
                    try{
                        const proposal=(await apiFetch('/api/sales/plans',{method:'POST',body:JSON.stringify({...payload,action:'preview_month'})})).data;
                        if(current!==revision||!preview.isConnected)return;
                        const currency=n=>new Intl.NumberFormat('ru-RU',{style:'currency',currency:'RUB',minimumFractionDigits:2}).format(Number(n));
                        const weekday=d=>new Intl.DateTimeFormat('ru-RU',{weekday:'short',timeZone:'UTC'}).format(new Date(d+'T00:00:00Z'));
                        preview.innerHTML='<h4>План по дням · '+esc(currency(proposal.total))+'</h4><p class="section-note">'+
                            (proposal.history_days?'Дней истории в расчёте: '+esc(proposal.history_days):'Истории недостаточно: сумма распределена равномерно.')+
                            '</p><details open><summary>Посмотреть все дни</summary><div class="table-wrap executive-table"><table class="table"><thead><tr><th>Дата</th><th>День</th><th>План</th></tr></thead><tbody>'+
                            proposal.days.map(d=>'<tr><th scope="row">'+esc(formatDate(d.date))+'</th><td>'+esc(weekday(d.date))+'</td><td>'+esc(currency(d.amount))+'</td></tr>').join('')+
                            '</tbody></table></div></details>'+
                            (proposal.existing_days?'<label><input id="exec-plan-replace" type="checkbox"> Заменить существующие планы ('+esc(proposal.existing_days)+' дн.)</label>':'')+
                            '<button class="btn btn-primary" type="button" id="exec-plan-save-month">Сохранить месячный план</button>';
                        const save=preview.querySelector('#exec-plan-save-month'), replace=preview.querySelector('#exec-plan-replace');
                        if(replace){save.disabled=true;replace.onchange=()=>{save.disabled=!replace.checked;};}
                        save.onclick=async()=>{
                            save.disabled=true;
                            try{
                                await apiFetch('/api/sales/plans',{method:'POST',body:JSON.stringify({...payload,action:'save_month',version:proposal.version,replace:!!replace?.checked})});
                                showToast('Месячный план сохранён');
                                if(state.view==='plans'&&requestId===state.dashboardRequest)await renderExecutivePlans();
                            }catch(err){
                                showToast(err.message,'error');
                                if(preview.isConnected)preview.textContent=err.message;
                            }
                        };
                    }catch(err){if(current===revision&&preview.isConnected)preview.textContent=err.message;}
                    finally{button.disabled=false;}
                });
            }
            const form=document.getElementById('exec-plan-form');
            if(form){
                const select=document.getElementById('exec-plan-restaurant'), amount=document.getElementById('exec-plan-amount');
                rows.filter(r=>state.activeRestaurants.some(active=>active.key===r.key)).forEach(r=>{const option=document.createElement('option');option.value=r.key;option.textContent=r.name;select.append(option);});
                const prefill=()=>{amount.value=rows.find(r=>r.key===select.value)?.plan??'';};select.onchange=prefill;prefill();
                form.addEventListener('submit',async e=>{e.preventDefault();const button=form.querySelector('button');button.disabled=true;try{
                    await apiFetch('/api/sales/plans',{method:'POST',body:JSON.stringify({action:'save',channel,date_from:from,date_to:to,restaurant_key:select.value,amount:amount.value})});
                    showToast('План сохранён');if(state.view==='plans'&&requestId===state.dashboardRequest)await renderExecutivePlans();
                }catch(e){showToast(e.message,'error');}finally{button.disabled=false;}});
            }

        }catch(e){if(state.view==='plans'&&requestId===state.dashboardRequest)DOM.content.innerHTML='<section class="panel"><p role="alert">'+esc(e.message)+'</p><button class="btn btn-secondary" id="exec-plan-retry">Повторить</button></section>',document.getElementById('exec-plan-retry').onclick=renderExecutivePlans;}
    }

    function executiveDownloadCSV(rows,filename){
        const csv=rows.map(row=>row.map(cell=>{
            let value=String(cell??'').trim();
            // Spreadsheet formula protection, including leading control characters.
            if(/^[=+@-]/.test(value)&&!/^[+-]?[\d\s,.]+(?:\s?[₽%])?$/.test(value))value="'"+value;
            return '"'+value.replace(/"/g,'""')+'"';
        }).join(';')).join('\r\n');
        const url=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv;charset=utf-8'}));
        const link=document.createElement('a');link.href=url;link.download=filename;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }
    function executiveTableRows(table){
        return Array.from(table.querySelectorAll('tr:not([hidden])')).map(row=>Array.from(row.cells).filter(cell=>!cell.querySelector('button')||cell.querySelector('select,.exec-alert-state,.v47-passport-link')).map(cell=>cell.querySelector('select')?.selectedOptions[0]?.textContent??cell.querySelector('.exec-alert-state')?.textContent??cell.querySelector('.v47-passport-link')?.textContent.replace(/ →$/,'')??cell.textContent.trim()));
    }
    function executiveExportTable(table,filename){executiveDownloadCSV(executiveTableRows(table),filename);}
    function executiveExportPage(){
        const filename='sales-'+state.view+'.csv';
        if(state.view==='plans'){const table=document.getElementById('exec-plan-table');if(table){executiveExportTable(table,filename);return;}}
        if(state.view==='overview'){
            const cards=Array.from(DOM.content.querySelectorAll('.sales-v2-kpi:not([hidden])'));
            if(!cards.length){showToast('Дождитесь загрузки данных','error');return;}
            const rows=[['Канал продаж',executiveChannelLabels[state.dashboardData?.overview?.channel||'all']||'Все каналы'],['Показатель','Значение','Предыдущий период'],...cards.map(card=>[card.querySelector('.sales-v2-kpi-heading span:last-child').textContent,(card.dataset.executiveValue===''?'—':card.dataset.executiveFormat==='number'?formatNumber(Number(card.dataset.executiveValue)):card.dataset.executiveFormat==='percent'?Number(card.dataset.executiveValue).toFixed(1)+'%':money(Number(card.dataset.executiveValue))),card.querySelector('.sales-kpi-comparison b')?.textContent||'—'])];
            const live=state.dashboardData?.overview?.live_today;
            if(live){
                const summary=state.dashboardData?.overview;
                rows.splice(3,0,['ТО за сопоставимые часы',summary?.total_sales==null?'Нет данных':money(summary.total_sales),
                    summary?.previous_metrics?.total_sales==null?'Нет данных':money(summary.previous_metrics.total_sales)]);
            }
            const originalChart=state.dashboardData?.turnover_chart?executiveChartWindow(state.dashboardData.turnover_chart):null;
            const mode=document.getElementById('exec-chart-mode')?.value||'interval';
            const metric=document.getElementById('v47-chart-metric')?.value||'sales';
            const chart=originalChart?executiveChartData(originalChart,mode,metric):null;
            if(chart)chart.points=chart.points.slice(Number(document.getElementById('v47-chart-zoom')?.value)||0);
            if(chart?.points?.length){
                rows.push([],['Режим графика',mode==='cumulative'?'Накопительный по загруженным интервалам':'За каждый интервал']);
                if(metric==='sales'){
                    rows.push([],['Период','ТО','Касса','Доставка','Приложение','Киоск','ТО сравнения','Касса сравнения','Доставка сравнения','Приложение сравнения','Киоск сравнения']);
                    chart.points.forEach(p=>rows.push([p.label,...['total','hall','delivery','app','kiosk'].map(k=>p.has_data===false?'':p[k]??''),...['total','hall','delivery','app','kiosk'].map(k=>p.previous_has_data===false?'':p.previous?.[k]??'')]));
                }else{const label=metric==='checks'?'Чеки':'Скидки';rows.push([],['Период',label,label+' сравнения']);chart.points.forEach(p=>rows.push([p.label,p.has_data===false?'':p.total??'',p.previous_has_data===false?'':p.previous?.total??'']));}
            }
            const ranking=DOM.content.querySelector('.v47-ranking:not([hidden]) table');if(ranking){rows.push([],['Эффективность ресторанов'],...Array.from(ranking.rows).map(row=>Array.from(row.cells).map(cell=>cell.textContent.trim())));}
            executiveDownloadCSV(rows,filename);return;
        }
        if(state.view==='reports'&&state.reportIndex===null){
            executiveDownloadCSV([['Отчёт','Описание'],...salesReportCatalog.map(r=>[r.name,r.description])],filename);return;
        }
        const tables=Array.from(DOM.content.querySelectorAll('table')).filter(t=>!t.closest('.hourly-mobile-results,[hidden]'));
        if(!tables.length){showToast('Нет загруженных данных для экспорта','error');return;}
        const rows=[];
        tables.forEach((table,i)=>{if(i)rows.push([]);rows.push(...executiveTableRows(table));});
        executiveDownloadCSV(rows,filename);
    }

    const executiveReviewedAlerts=new Set();
    function renderExecutiveAnalytics(data,view){
        const all=data.executive_restaurants||[];
        const rows=all;
        const val=(v,format=money)=>v==null?'—':format(v);
        const percent=v=>Number(v).toFixed(1)+'%';
        const delta=(c,p)=>c==null||p==null?null:c-p;
        const growth=(c,p)=>c==null||p==null||p<=0?null:(c/p-1)*100;
        const signed=(v,format=money)=>v==null?'—':(v>0?'+':'')+format(v);
        const change=(v,format=money)=>'<span class="'+(v==null?'':v<0?'negative':v>0?'positive':'')+'">'+esc(signed(v,format))+'</span>';
        const factor=r=>{
            const c=r.current,p=r.previous;
            if(!c||!p||c.checks==null||p.checks==null||c.avg_check==null||p.avg_check==null)return [null,null];
            return [(c.checks-p.checks)*p.avg_check,c.checks*(c.avg_check-p.avg_check)];
        };
        const alertLabels={sales:'Общий ТО',hall:'Касса',delivery:'Доставка'};
        const titles={restaurants:'Рестораны',channels:'Каналы продаж',factors:'Факторы роста',deviations:'Отклонения',discounts:'Скидки'};
        const subtitles={restaurants:'Показатели ресторанов и сравнение двух точек.',channels:'Вклад зала, доставки и нераспределённых продаж в изменение ТО.',factors:'Изменение ТО за счёт количества чеков и среднего чека.',deviations:'Рестораны с отрицательной динамикой относительно периода сравнения.',discounts:'Сумма и доля скидок от товарооборота до скидок.'};
        const prior=data.overview?.previous_metrics||{};
        const period=DOM.dateFrom.value+' — '+DOM.dateTo.value;
        const comparison=prior.date_from&&prior.date_to?prior.date_from+' — '+prior.date_to:'Нет периода сравнения';
        const head=cols=>'<thead><tr>'+cols.map(c=>'<th scope="col">'+esc(c)+'</th>').join('')+'</tr></thead>';
        const table=(cols,body)=>'<div class="table-wrap executive-table"><table class="table">'+head(cols)+'<tbody>'+body+'</tbody></table></div>';
        const tr=(r,cells)=>'<tr><th scope="row">'+esc(r.name)+'</th>'+cells.map(c=>'<td>'+c+'</td>').join('')+'</tr>';
        DOM.content.innerHTML='<div class="intro"><div><h2>'+titles[view]+'</h2><p>'+subtitles[view]+'</p><p class="section-note">Период: '+esc(period)+' · Сравнение: '+esc(comparison)+' · '+esc(executiveChannelLabels[data.overview?.channel||'all']||'Все каналы')+'</p></div></div>'+
          (view==='restaurants'?'<section class="panel v47-restaurant-compare"><h3>Сравнение ресторанов</h3><div class="executive-compare-controls"><label>Ресторан A<select id="exec-compare-a" class="form-input"></select></label><label>Ресторан B<select id="exec-compare-b" class="form-input"></select></label></div><div id="exec-compare-result"></div></section>':'')+
          '<section class="panel"><div class="executive-compare-controls"><label>Поиск ресторана<input id="exec-rest-search" type="search" class="form-input" placeholder="Название"></label>'+(view==='deviations'?'<label>Порог падения<select id="exec-threshold" class="form-input"><option value="0">Любое</option><option value="5">От 5%</option><option value="10">От 10%</option><option value="15">От 15%</option></select></label>':'')+'</div><div id="exec-analytics-result"></div></section>';
        if(view==='factors'||view==='discounts'){
            const b=document.createElement('button');b.type='button';b.className='btn btn-secondary';b.id='v47-discount-detail';b.textContent=view==='factors'?'Скидки':'К факторам роста';
            b.onclick=()=>{if(view==='discounts'){executiveVisitReport(salesReportCatalog.findIndex(report=>report.analytics==='factors'));return;}state.view='discounts';document.getElementById('view-title').textContent='Скидки';loadDashboard();};
            DOM.content.querySelector('.intro').append(b);
        }
        if(salesAnalyticReports.has(view)){
            const back=document.createElement('button');
            back.type='button';back.className='btn btn-secondary sales-report-back';
            back.textContent='← К списку отчётов';
            back.addEventListener('click',()=>{renderReportCatalog();DOM.content.querySelector('[data-report-index]')?.focus();});
            DOM.content.prepend(back);
        }
        const result=document.getElementById('exec-analytics-result');
        const mainPanel=result.closest('section');mainPanel.classList.add('v47-analytics-panel');
        const panelHeading=document.createElement('h3');panelHeading.textContent=({restaurants:'Паспорт эффективности',channels:'Вклад каналов по ресторанам',factors:'Факторы по ресторанам',deviations:'Очередь внимания',discounts:'Скидки по ресторанам'})[view];mainPanel.prepend(panelHeading);
        const visual=document.createElement('section');visual.className='panel v47-analytics-visual';if(view==='factors')mainPanel.before(visual);else mainPanel.after(visual);
        const cards=document.createElement('section');cards.className='executive-section-metrics';cards.setAttribute('aria-label','Сводные показатели');DOM.content.querySelector('.intro').after(cards);
        const tile=(title,value,note='')=>'<article class="panel executive-section-metric"><span>'+esc(title)+'</span><strong>'+esc(value)+'</strong><small>'+esc(note)+'</small></article>';
        const aggregate=(list,side,field)=>{const values=list.map(r=>r[side]?.[field]);return values.length&&values.every(v=>v!=null)?values.reduce((n,v)=>n+Number(v),0):null;};
        const ratio=(n,d)=>n!=null&&d!=null&&d>0?n/d:null;
        function renderSectionMetrics(list,alerts=[]){
            const n=aggregate(list,'current','sales'),p=aggregate(list,'previous','sales'),c=aggregate(list,'current','checks'),pc=aggregate(list,'previous','checks'),d=aggregate(list,'current','discounts');
            const avg=ratio(n,c),oldAvg=ratio(p,pc);let html='';
            if(view==='deviations')html=tile('Отклонений',String(alerts.length))+tile('Ресторанов',String(new Set(alerts.map(x=>x.r.key)).size))+tile('Проверено',String(alerts.filter(x=>executiveReviewedAlerts.has(x.id)).length),'Только в текущем сеансе')+tile('Порог',document.getElementById('exec-threshold').value+'%','Сигналы не суммируются');
            else if(view==='factors'){const f=factor({current:{checks:c,avg_check:avg},previous:{checks:pc,avg_check:oldAvg}});html=tile('Изменение ТО',val(delta(n,p)), 'Факт минус сравнение')+tile('Эффект чеков',val(f[0]),'При прежнем среднем чеке')+tile('Эффект среднего чека',val(f[1]),'При текущем числе чеков')+tile('Средний чек',val(avg),'Было '+val(oldAvg));}
            else if(view==='channels'){
                const channelCard=(k,label)=>{
                    const now=aggregate(list,'current',k),before=aggregate(list,'previous',k),checks=aggregate(list,'current',k+'_checks'),oldChecks=aggregate(list,'previous',k+'_checks');
                    const average=ratio(now,checks),oldAverage=ratio(before,oldChecks);
                    const active=list.filter(r=>r.current?.[k+'_has_activity']===true);
                    const covered=active.filter(r=>Number.isSafeInteger(r.current[k+'_checks'])&&r.current[k+'_checks']>=0);
                    const unassessed=list.filter(r=>r.current?.iiko_check_coverage_incomplete===true&&r.current?.[k+'_has_activity']!==true).length;
                    const partial=checks==null&&covered.length>0&&(covered.length<active.length||unassessed>0);
                    const pointWord=unassessed%10===1&&unassessed%100!==11?'точка':
                        [2,3,4].includes(unassessed%10)&&![12,13,14].includes(unassessed%100)?'точки':'точек';
                    const extra=unassessed?' · ещё '+unassessed+' '+pointWord+' без полной сверки канала':'';
                    const coverage=partial?'<small>Подтверждено '+formatNumber(covered.reduce((n,r)=>n+r.current[k+'_checks'],0))+' шт. · '+covered.length+' из '+active.length+' точек с активностью'+extra+'</small>':
                        checks==null&&unassessed?'<small>Без полной сверки канала: ещё '+unassessed+' '+pointWord+'</small>':'';
                    return '<article class="panel v47-channel-card"><h3>'+label+'</h3><div class="v47-channel-value"><strong>'+val(now)+'</strong>'+change(growth(now,before),percent)+'</div><p class="section-note">Было '+val(before)+'</p><div class="v47-channel-mini"><div><span>Чеки</span><strong>'+val(checks,formatNumber)+'</strong><small>Было '+val(oldChecks,formatNumber)+' · '+change(growth(checks,oldChecks),percent)+'</small>'+coverage+'</div><div><span>Средний чек</span><strong>'+val(average)+'</strong><small>Было '+val(oldAverage)+' · '+change(growth(average,oldAverage),percent)+'</small></div></div></article>';
                };
                html=channelCard('hall','Зал')+channelCard('delivery','Доставка');
                const other=aggregate(list,'current','other'),oldOther=aggregate(list,'previous','other');
                if(other!==0||oldOther!==0)html+='<article class="panel v47-channel-other"><span>Не распределено</span><strong>'+val(other)+'</strong><small>Было '+val(oldOther)+' · '+change(delta(other,oldOther))+'</small></article>';
                cards.classList.add('v47-channel-summary');
            }
            else if(view==='discounts')html=tile('Скидки',val(d))+tile('Доля скидок',val(n!=null&&d!=null&&n+d>0?100*d/(n+d):null,percent),'От ТО до скидок')+tile('Прошлые скидки',val(aggregate(list,'previous','discounts')))+tile('Чистый ТО',val(n));
            else{const leader=[...list].filter(r=>r.current?.avg_check!=null).sort((a,b)=>b.current.avg_check-a.current.avg_check)[0];html=tile('Чеки',val(c,formatNumber),'Было '+val(pc,formatNumber))+tile('Средний чек',val(avg),'Было '+val(oldAvg))+tile('Лидер по среднему чеку',leader?.name||'—',leader?val(leader.current.avg_check):'Нет данных')+tile('Ресторанов в выборке',String(list.length),'По выбранным фильтрам');}
            cards.innerHTML=html;
        }
        const renderVisual=list=>{
            visual.hidden=!['restaurants','factors'].includes(view);
            if(visual.hidden)return;
            let entries=[],title='',note='';
            if(view==='restaurants'){
                title='Сравнение среднего чека';note='Текущий период · по каждому ресторану';
                entries=[...list].sort((a,b)=>(b.current?.avg_check??-Infinity)-(a.current?.avg_check??-Infinity)).map(r=>({name:r.name,value:r.current?.avg_check,color:'blue'}));
            }else{
                title='Из чего сложилось изменение';const n=aggregate(list,'current','sales'),p=aggregate(list,'previous','sales'),c=aggregate(list,'current','checks'),pc=aggregate(list,'previous','checks');
                const effects=factor({current:{checks:c,avg_check:ratio(n,c)},previous:{checks:pc,avg_check:ratio(p,pc)}});
                note='Прошлый ТО '+val(p)+' → текущий ТО '+val(n)+'. Два эффекта в сумме равны изменению при полной сопоставимости данных.';
                entries=[{name:'Количество чеков',value:effects[0]},{name:'Средний чек',value:effects[1]}];
            }
            const max=Math.max(1,...entries.map(e=>Math.abs(e.value??0)));
            visual.innerHTML='<h3>'+title+'</h3><p class="section-note">'+esc(note)+'</p><div class="v47-analysis-bars">'+(entries.map(e=>'<div class="v47-analysis-bar"><div><b>'+esc(e.name)+'</b><strong>'+ (view==='factors'?change(e.value):val(e.value))+'</strong></div>'+(e.value==null?'<span class="section-note">Нет данных</span>':'<div class="v47-meter" aria-hidden="true"><i class="'+(e.color|| (e.value<0?'negative':'positive'))+'" style="width:'+Math.min(100,100*Math.abs(e.value)/max)+'%"></i></div>')+'</div>').join('')||'<p class="section-note">Нет данных для выбранных условий</p>')+'</div>';
        };
        const summary=document.createElement('section');summary.className='panel executive-territory-summary';
        if(view==='restaurants'){
            // V4.7: KPI → passport → average-check chart. Keep additional tools below.
            visual.after(summary);
            summary.after(DOM.content.querySelector('.v47-restaurant-compare'));
        }else if(view==='factors'||view==='channels'){
            // The approved analytical table follows the primary KPIs/visual.
            mainPanel.after(summary);
        }else result.closest('section').before(summary);
        function renderTerritorySummary(filtered){
            if(view==='deviations'){summary.hidden=true;return;}
            summary.hidden=false;
            const directory=new Map(state.restaurants.map(r=>[r.key,r]));
            const groups=new Map();
            filtered.forEach(r=>{const rest=directory.get(r.key)||r,k=territoryKey(rest);if(!groups.has(k))groups.set(k,{name:territoryName(rest),rows:[]});groups.get(k).rows.push(r);});
            // Only compare like-for-like covered restaurants; disclose incomplete totals.
            function aggregate(list,side,field){
                const values=list.map(r=>r[side]?.[field]);
                return values.length&&values.every(v=>v!=null)?values.reduce((n,v)=>n+Number(v),0):null;
            }
            const groupRow=(name,list)=>{
                const current=aggregate(list,'current','sales'),previous=aggregate(list,'previous','sales');
                const checks=aggregate(list,'current','checks'),discounts=aggregate(list,'current','discounts');
                return tr({name},[String(list.length),val(current),val(previous),change(delta(current,previous)),change(growth(current,previous),percent),val(checks,formatNumber),val(current!=null&&checks>0?current/checks:null),val(discounts)]);
            };
            const list=[...groups.values()].sort((a,b)=>a.name.localeCompare(b.name,'ru'));
            summary.innerHTML='<h3>Сводка по территориям</h3><p class="section-note">Итоги по отфильтрованным ресторанам. Прочерк — отсутствуют данные хотя бы одной точки.</p>'+table(['Территория','Ресторанов','ТО','Прошлый ТО','Изм., ₽','Изм., %','Чеки','Средний чек','Скидки'],filtered.length?groupRow('Итого по выборке',filtered)+list.map(g=>groupRow(g.name,g.rows)).join(''):'<tr><td colspan="9">Нет данных для выбранных условий</td></tr>');
        }
        const render=()=>{
            const term=document.getElementById('exec-rest-search').value.toLocaleLowerCase('ru').trim();
            let filtered=rows.filter(r=>r.name.toLocaleLowerCase('ru').includes(term));
            const threshold=Number(document.getElementById('exec-threshold')?.value||0);
            const alerts=view==='deviations'?filtered.flatMap(r=>Object.entries(alertLabels).flatMap(([metric,label])=>{if(data.overview?.channel&&data.overview.channel!=='all'&&metric!=='sales'&&metric!==data.overview.channel)return [];const c=r.current?.[metric],p=r.previous?.[metric],g=growth(c,p);if(g==null||g>=0||g>-threshold)return [];return [{r,label,c,p,g,id:JSON.stringify([period,comparison,data.overview?.channel||'all',data.overview?.cutoff_hour,r.key,metric,c,p])}];})).sort((a,b)=>(a.c-a.p)-(b.c-b.p)):[];
            filtered.sort((a,b)=>view==='discounts'?(b.current?.discount_share??-Infinity)-(a.current?.discount_share??-Infinity):view==='deviations'?(delta(a.current?.sales,a.previous?.sales)??Infinity)-(delta(b.current?.sales,b.previous?.sales)??Infinity):(b.current?.sales??-Infinity)-(a.current?.sales??-Infinity));
            let cols,body;
            if(view==='deviations'){cols=['Ресторан','Территория','Показатель','Текущий ТО','Прошлый ТО','Изменение, ₽','Изменение, %','Статус'];body=alerts.map((x,i)=>tr(x.r,[esc(territoryName(state.restaurants.find(r=>r.key===x.r.key)||x.r)),x.label,val(x.c),val(x.p),change(delta(x.c,x.p)),change(x.g,percent),'<span class="exec-alert-state">'+(executiveReviewedAlerts.has(x.id)?'Проверено':'Требует внимания')+'</span> <button type="button" class="btn btn-secondary exec-alert-action" data-alert-index="'+i+'" aria-pressed="'+executiveReviewedAlerts.has(x.id)+'">'+(executiveReviewedAlerts.has(x.id)?'Отменить отметку':'Отметить')+'</button>']));}
            else if(view==='channels'){cols=['Ресторан','Зал ТО','Δ зал %','Δ зал ₽','Доставка ТО','Δ доставка %','Δ доставка ₽','Сигнал'];body=filtered.map(r=>{const h=delta(r.current?.hall,r.previous?.hall),d=delta(r.current?.delivery,r.previous?.delivery);const signal=h==null||d==null?'—':h<0&&d>0?'Зал ↓ / доставка ↑':d<0&&h>0?'Доставка ↓ / зал ↑':h<0&&d<0?'Оба канала ↓':'—';return tr(r,[val(r.current?.hall),change(growth(r.current?.hall,r.previous?.hall),percent),change(h),val(r.current?.delivery),change(growth(r.current?.delivery,r.previous?.delivery),percent),change(d),esc(signal)]);});}
            else if(view==='factors'){cols=['Ресторан','Δ ТО, %','Δ чеков, %','Δ ср. чека, %','Эффект чеков, ₽','Эффект ср. чека, ₽','Итого Δ, ₽'];body=filtered.map(r=>{const f=factor(r),c=r.current,p=r.previous;return tr(r,[change(growth(c?.sales,p?.sales),percent),change(growth(c?.checks,p?.checks),percent),change(growth(c?.avg_check,p?.avg_check),percent),change(f[0]),change(f[1]),change(delta(c?.sales,p?.sales))]);});}
            else if(view==='discounts'){cols=['Ресторан','Чистый ТО','Скидки','Доля скидок','Прошлая доля','Изменение, п.п.'];body=filtered.map(r=>tr(r,[val(r.current?.sales),val(r.current?.discounts),val(r.current?.discount_share,percent),val(r.previous?.discount_share,percent),val(delta(r.current?.discount_share,r.previous?.discount_share),v=>(v>0?'+':'')+v.toFixed(1))]));}
            else{
                const total=aggregate(filtered,'current','sales');
                cols=['Ресторан','ТО','Чеки','Средний чек','Δ чеков','Δ среднего чека','Доля ТО'];
                const cells=(list)=>{
                    const n=aggregate(list,'current','sales'),p=aggregate(list,'previous','sales');
                    const c=aggregate(list,'current','checks'),pc=aggregate(list,'previous','checks');
                    const average=ratio(n,c),previousAverage=ratio(p,pc);
                    return [val(n),val(c,formatNumber),val(average),change(growth(c,pc),percent),change(growth(average,previousAverage),percent),val(total>0&&n!=null?100*n/total:null,percent)];
                };
                const groups=new Map();
                const directory=new Map(state.restaurants.map(r=>[r.key,r]));
                for(const r of filtered){
                    const rest=directory.get(r.key)||r,key=territoryKey(rest);
                    if(!groups.has(key))groups.set(key,{name:territoryName(rest),rows:[]});
                    groups.get(key).rows.push(r);
                }
                const restaurantRow=r=>'<tr data-passport-key="'+esc(r.key)+'"><th scope="row">'+esc(r.name)+'</th>'+cells([r]).map(c=>'<td>'+c+'</td>').join('')+'</tr>';
                const subtotal=(name,list)=>'<tr class="v47-passport-total"><th scope="row">'+esc(name)+'</th>'+cells(list).map(c=>'<td>'+c+'</td>').join('')+'</tr>';
                body=filtered.length?[subtotal('Итого компания (выборка)',filtered),...Array.from(groups.values()).sort((a,b)=>a.name.localeCompare(b.name,'ru')).flatMap(g=>[
                    '<tr class="v47-passport-group"><th colspan="7">'+esc(g.name)+' · '+g.rows.length+'</th></tr>',
                    ...g.rows.map(restaurantRow),
                    subtotal('Итого по территории',g.rows)
                ])]:[];
            }
            result.innerHTML=table(cols,body.join('')||'<tr><td colspan="'+cols.length+'">Нет данных для выбранных условий</td></tr>');
            renderTerritorySummary(filtered);
            renderSectionMetrics(filtered,alerts);
            renderVisual(filtered);
            if(view==='restaurants')result.querySelectorAll('tr[data-passport-key]').forEach(row=>{const r=filtered.find(r=>String(r.key)===row.dataset.passportKey);if(!r)return;const button=document.createElement('button');button.type='button';button.className='v47-passport-link';button.textContent=r.name+' →';button.onclick=()=>executiveRestaurantDetail(r);row.querySelector('th').replaceChildren(button);});
            if(view==='deviations')result.querySelectorAll('[data-alert-index]').forEach(button=>button.onclick=()=>{const x=alerts[Number(button.dataset.alertIndex)];if(!x)return;if(executiveReviewedAlerts.has(x.id))executiveReviewedAlerts.delete(x.id);else executiveReviewedAlerts.add(x.id);const index=button.dataset.alertIndex;render();result.querySelector('[data-alert-index="'+index+'"]')?.focus();});
        };
        document.getElementById('exec-rest-search').addEventListener('input',render);
        document.getElementById('exec-threshold')?.addEventListener('change',render);
        if(view==='restaurants'){
            const a=document.getElementById('exec-compare-a'),b=document.getElementById('exec-compare-b');
            [a,b].forEach(select=>{all.forEach(r=>{const op=document.createElement('option');op.value=r.key;op.textContent=r.name;select.append(op);});});
            if(b.options.length>1)b.selectedIndex=1;
            const compare=()=>{
                const left=all.find(r=>r.key===a.value),right=all.find(r=>r.key===b.value);
                const el=document.getElementById('exec-compare-result');
                if(!left||!right||left.key===right.key){el.textContent='Выберите два разных ресторана.';return;}
                const metrics=[['Товарооборот','sales',money],['Чеки','checks',formatNumber],['Средний чек','avg_check',money],['Скидки','discounts',money],['Доля скидок','discount_share',percent],['Зал','hall',money],['Доставка','delivery',money]];
                el.innerHTML=table(['Показатель',left.name,right.name],metrics.map(([label,key,fmt])=>'<tr><th scope="row">'+label+'</th><td>'+val(left.current?.[key],fmt)+'</td><td>'+val(right.current?.[key],fmt)+'</td></tr>').join(''));
            };
            a.addEventListener('change',compare);b.addEventListener('change',compare);compare();
        }
        render();
    }


    function overviewChannelSource(data){
        const overview=data.overview||{}, live=overview.live_today;
        if(Array.isArray(live?.channels))return {rows:live.channels,total:live.turnover,live:true};
        return {rows:data.by_order_type||[],total:overview.has_data===false?null:overview.total_sales??null,live:false};
    }
    function overviewChannelRows(source,p){
        const n=source.total;
        const channels=overviewChannels.map(([key,type,color])=>{
            const item=source.rows.find(x=>x.type===type);
            if(!hasChannelActivity(item)||n==null)return null;
            const value=item.sales,prior=source.live?null:(p[key+'_sales']??item.previous_sales??null);
            return {label:executiveChannelLabels[key],key,color,value,prior,share:n>0?100*value/n:null};
        }).filter(Boolean);
        const valid=n>0&&channels.every(c=>c.value>=0)&&Math.abs(channels.reduce((a,c)=>a+c.value,0)-n)<.01;
        return {channels,valid};
    }
    function overviewSalesStructure(data){
        const source=overviewChannelSource(data),n=source.total,p=data.overview?.previous_metrics||{};
        const val=v=>v==null?'—':money(v);
        const header=(title,note)=>'<div class="v47-panelhead"><div><h3>'+title+'</h3><p>'+note+'</p></div></div>';
        const trend=(a,b)=>{const v=a==null||!(b>0)?null:(a/b-1)*100;return '<span class="'+(v>0?'positive':v<0?'negative':'')+'">'+(v==null?'—':(v>0?'↗ +':v<0?'↘ ':'')+v.toFixed(1)+'%')+'</span>';};
        const {channels,valid}=overviewChannelRows(source,p);
        let offset=0;const segments=channels.filter(c=>c.share>0).map(c=>{const start=offset;offset+=c.share;return c.color+' '+start+'% '+offset+'%';});
        const ring=valid?'conic-gradient('+segments.join(',')+')':'#e5e9ef';
        const channelList=channels.map(c=>'<button type="button" class="v47-channel-row" data-v47-channel="'+c.key+'"><span><i style="background:'+c.color+'"></i>'+c.label+' · '+(valid?c.share.toFixed(1)+'%':'—')+'</span><strong>'+val(c.value)+'</strong>'+(source.live?'':trend(c.value,c.prior))+'</button>').join('');
        const leader=valid?[...channels].sort((a,b)=>b.value-a.value)[0]:null;
        const structure='<section class="sales-v2-panel v47-widget v47-structure" data-widget="structure">'+header('Структура продаж',source.live?'С начала дня, включая текущий час':'Доля каналов в товарообороте')+'<div class="v47-donut-wrap"><div class="v47-donut" style="background:'+ring+'" aria-hidden="true"><div><b>'+(valid?'100%':'—')+'</b></div></div><div class="v47-channel-list">'+channelList+'</div></div><div class="v47-insight-note"><b>'+(leader?leader.label+' — основной канал':'Структура недоступна')+'</b><p>'+(valid?(source.live?'По данным последней загрузки из iiko.':'Сравнение по выбранным ресторанам и периоду.'):'Нет положительного полного ТО для расчёта долей.')+'</p></div></section>';
        return structure;
    }
    function bindOverviewChannelLinks(root){
        root.querySelectorAll('[data-v47-channel]').forEach(button=>button.onclick=()=>{
            const channel=button.dataset.v47Channel;
            DOM.channelSelect.value=DOM.channelSelect.value===channel?'all':channel;
            DOM.channelSelect.dispatchEvent(new Event('change'));
        });
    }
    let refreshOverviewChannelCards=null;
    function syncLiveChannelDisplay(data){
        const structure=DOM.content.querySelector('.v47-structure');
        if(!structure)return;
        const focused=document.activeElement?.dataset?.v47Channel;
        const template=document.createElement('template');
        template.innerHTML=overviewSalesStructure(data);
        structure.replaceChildren(...template.content.firstElementChild.childNodes);
        bindOverviewChannelLinks(structure);
        if(focused)structure.querySelector('[data-v47-channel="'+focused+'"]')?.focus({preventScroll:true});
        const insight=DOM.content.querySelector('.v47-insight-channel-share');
        const {channels,valid}=overviewChannelRows(overviewChannelSource(data),{});
        if(insight)insight.textContent=valid?channels.filter(c=>c.share>0).map(c=>c.label+' '+c.share.toFixed(1)+'%').join(' · '):'Доли каналов не рассчитаны.';
        refreshOverviewChannelCards?.(data);
    }

    // V4.7 overview widgets: the approved information architecture, backed by API data.
    function executiveOverviewWidgets(data){
        const o=data.overview||{},p=o.previous_metrics||{},rows=data.executive_restaurants||[];
        const n=o.has_data===false?null:o.total_sales??null,base=p.total_sales??null;
        const val=v=>v==null?'—':money(v), diff=(a,b)=>a==null||b==null?null:a-b;
        const pct=(a,b)=>a==null||b==null||b<=0?null:(a/b-1)*100;
        const sign=(v,fmt=money)=>v==null?'—':(v>0?'+':'')+fmt(v);
        const tone=v=>v==null||v===0?'':v>0?'positive':'negative';
        const trend=(a,b)=>{const v=pct(a,b);return '<span class="'+tone(v)+'">'+(v==null?'—':(v>0?'↗ ':v<0?'↘ ':'')+sign(v,x=>x.toFixed(1)+'%'))+'</span>';};
        const header=(title,note)=>'<div class="v47-panelhead"><div><h3>'+title+'</h3><p>'+note+'</p></div></div>';
        const {channels,valid}=overviewChannelRows(overviewChannelSource(data),p);
        const structure=overviewSalesStructure(data);
        const cols=[['name','Ресторан'],['sales','ТО, ₽'],['previous','Было'],['delta','Разница'],['growth','Динамика']];
        const ranking='<section class="sales-v2-panel v47-widget v47-ranking" data-widget="ranking">'+header('Товарооборот по ресторанам','Нажмите на ресторан для детализации')+'<div class="v47-ranking-toolbar"><div role="group" aria-label="Строки ресторанов"><button type="button" data-v47-rank-filter="all" aria-pressed="true">Все рестораны</button><button type="button" data-v47-rank-filter="loss" aria-pressed="false">Снижение ТО</button></div><span class="v47-rank-count" aria-live="polite"></span></div><div class="table-wrap"><table class="table v47-ranking-table"><thead><tr>'+cols.map(([key,label])=>'<th scope="col" data-sort-header="'+key+'"><button type="button" data-v47-sort="'+key+'">'+label+'</button></th>').join('')+'</tr></thead><tbody id="v47-ranking-body"></tbody><tfoot><tr><th>Итого</th><td>'+val(n)+'</td><td>'+val(base)+'</td><td class="'+tone(diff(n,base))+'">'+sign(diff(n,base))+'</td><td>'+(pct(n,base)==null?'—':'<span class="v47-rank-delta '+tone(pct(n,base))+'">'+new Intl.NumberFormat('ru-RU',{style:'percent',maximumFractionDigits:1,signDisplay:'exceptZero'}).format(pct(n,base)/100)+'</span>')+'</td></tr></tfoot></table></div></section>';
        const comparable=rows.filter(r=>r.current?.sales!=null&&r.previous?.sales!=null);
        const losses=comparable.filter(r=>r.current.sales<r.previous.sales).sort((a,b)=>(a.current.sales-a.previous.sales)-(b.current.sales-b.previous.sales));
        const worst=losses[0],change=diff(n,base),g=pct(n,base);
        const item=(symbol,title,description,kind='',channel=false)=>'<div class="v47-insight-item"><span class="v47-insight-icon '+kind+'" aria-hidden="true">'+symbol+'</span><div><h4>'+title+'</h4><p'+(channel?' class="v47-insight-channel-share"':'')+'>'+description+'</p></div></div>';
        const insights='<section class="sales-v2-panel v47-widget v47-insights" data-widget="insights">'+header('WOKKER Insights','Автоматические выводы')+
            item('↗',change==null?'Недостаточно данных':change>0?'Положительная динамика':change<0?'Снижение товарооборота':'Без изменений',change==null?'Нет данных для сравнения.':'Изменение ТО: '+sign(change)+(g==null?'':' ('+sign(g,x=>x.toFixed(1)+'%')+')')+'.',change<0?'warn':'')+
            item('◎',worst?'Требуют внимания':'Контроль ресторанов',worst?esc(worst.name)+': '+sign(diff(worst.current.sales,worst.previous.sales))+'. Сопоставимых точек: '+comparable.length+'.':comparable.length?'Снижение среди сопоставимых точек не выявлено.':'Нет сопоставимых данных.',worst?'warn':'')+
            item('◷','Структура выручки',valid?channels.filter(c=>c.share>0).map(c=>c.label+' '+c.share.toFixed(1)+'%').join(' · '):'Доли каналов не рассчитаны.','neutral',true)+'</section>';
        return {structure,ranking,insights};
    }
    function bindExecutiveOverviewWidgets(data){
        const root=DOM.content,rows=data.executive_restaurants||[],body=root.querySelector('#v47-ranking-body');
        const panel=body.closest('.v47-ranking');
        const footer=panel.querySelector('tfoot');
        const count=panel.querySelector('.v47-rank-count');
        let sort='sales',descending=true,onlyLoss=false;
        const percent=new Intl.NumberFormat('ru-RU',{style:'percent',maximumFractionDigits:1,signDisplay:'exceptZero'});
        const metric=(r,k)=>k==='name'?r.name:k==='sales'?r.current?.sales:k==='previous'?r.previous?.sales:k==='delta'?r.current?.sales==null||r.previous?.sales==null?null:r.current.sales-r.previous.sales:r.current?.sales==null||!(r.previous?.sales>0)?null:(r.current.sales/r.previous.sales-1)*100;
        const signed=(n,fmt=money)=>n==null?'—':(n>0?'+':'')+fmt(n);
        const tone=v=>v==null||v===0?'':v>0?'positive':'negative';
        const render=()=>{
            const shown=onlyLoss?rows.filter(r=>metric(r,'delta')<0):rows;
            footer.hidden=onlyLoss;
            count.textContent='Показано '+shown.length+' из '+rows.length;
            const ordered=[...shown].sort((a,b)=>{const x=metric(a,sort),y=metric(b,sort);if(x==null)return y==null?0:1;if(y==null)return -1;return (typeof x==='string'?x.localeCompare(y,'ru'):x-y)*(descending?-1:1);});
            body.innerHTML=ordered.map((r,i)=>{const c=r.current?.sales,p=r.previous?.sales,d=metric(r,'delta'),g=metric(r,'growth');return '<tr><th scope="row"><button type="button" class="v47-restaurant-link" data-v47-rest="'+i+'"><span>'+String(i+1).padStart(2,'0')+'</span> '+esc(r.name)+'</button></th><td>'+(c==null?'—':money(c))+'</td><td>'+(p==null?'—':money(p))+'</td><td class="v47-delta-amount '+tone(d)+'">'+signed(d)+'</td><td>'+(g==null?'—':'<span class="v47-rank-delta '+tone(g)+'">'+percent.format(g/100)+'</span>')+'</td></tr>';}).join('')||'<tr><td colspan="5">'+(onlyLoss?'Снижение среди сопоставимых ресторанов не найдено':'Нет данных за выбранный период')+'</td></tr>';
            root.querySelectorAll('[data-sort-header]').forEach(h=>{const active=h.dataset.sortHeader===sort;h.setAttribute('aria-sort',active?(descending?'descending':'ascending'):'none');});
            body.querySelectorAll('[data-v47-rest]').forEach(b=>b.onclick=()=>executiveRestaurantDetail(ordered[Number(b.dataset.v47Rest)]));
        };
        const filters=panel.querySelectorAll('[data-v47-rank-filter]');
        filters.forEach(button=>button.onclick=()=>{
            onlyLoss=button.dataset.v47RankFilter==='loss';
            filters.forEach(filter=>filter.setAttribute('aria-pressed',String(filter===button)));
            render();
        });
        root.querySelectorAll('[data-v47-sort]').forEach(b=>b.onclick=()=>{const key=b.dataset.v47Sort;descending=sort===key?!descending:key!=='name';sort=key;render();});
        bindOverviewChannelLinks(root);
        render();
    }
    function executiveRestaurantDetail(row){
        if(!row)return;
        const overview=state.dashboardData?.overview||{}, previous=overview.previous_metrics||{};
        const range=(from,to)=>!from?'—':formatDate(from)+(to&&to!==from?' – '+formatDate(to):'');
        const cutoff=overview.cutoff_hour==null?'':' · до '+String(overview.cutoff_hour).padStart(2,'0')+':00 МСК';
        const now=row.current?.sales??null, before=row.previous?.sales??null, delta=now==null||before==null?null:now-before;
        const percent=delta==null||before<=0?null:new Intl.NumberFormat('ru-RU',{style:'percent',maximumFractionDigits:1,signDisplay:'exceptZero'}).format(delta/before);
        const shown=(value,fmt=money)=>value==null?'Нет данных':fmt(value);
        const dialog=document.createElement('dialog');
        dialog.className='executive-metric-dialog v47-drawer v47-restaurant-drawer';
        dialog.setAttribute('aria-label',row.name);
        dialog.innerHTML='<header class="v47-restaurant-drawer-head"><div><p>ДЕТАЛИЗАЦИЯ РЕСТОРАНА</p><h2></h2></div><button type="button" class="btn btn-secondary">Закрыть</button></header>'+
            '<div class="v47-restaurant-drawer-context">'+esc(range(DOM.dateFrom.value,DOM.dateTo.value)+cutoff)+'<span>'+esc(executiveChannelLabels[overview.channel||'all']||'Все каналы')+'</span></div>'+
            '<section class="v47-restaurant-drawer-hero" aria-label="Сводка товарооборота"><p>Товарооборот</p><strong>'+shown(now)+'</strong><div>'+
            '<div><small>Период сравнения'+(previous.date_from?' · '+esc(range(previous.date_from,previous.date_to)):'')+'</small><b>'+shown(before)+'</b></div>'+
            '<div><small>Разница</small><b class="'+(delta>0?'positive':delta<0?'negative':'')+'">'+
            (delta==null?'Нет данных':(delta>0?'+':'')+money(delta)+(percent?' <span>('+percent+')</span>':''))+'</b></div></div></section>'+
            '<section aria-label="Показатели ресторана" class="v47-restaurant-drawer-metrics"><h3>Показатели ресторана</h3><div class="table-wrap">'+
            '<table class="table"><thead><tr><th scope="col">Показатель</th><th scope="col">Текущий период</th><th scope="col">Сравнение</th></tr></thead><tbody></tbody></table></div></section>'+
            '<footer><button type="button" class="btn btn-primary">Показать только этот ресторан</button></footer>';
        dialog.querySelector('h2').textContent=row.name;
        dialog.querySelector('header button').onclick=()=>dialog.close();
        const body=dialog.querySelector('tbody');
        const channelRows=overviewChannels.filter(([key])=>hasChannelActivity({sales:row.current?.[key],checks:row.current?.[key+'_checks'],has_activity:row.current?.[key+'_has_activity']})).map(([key])=>[executiveChannelLabels[key],key,money]);
        for(const [label,k,fmt] of [...channelRows,['Чеки','checks',formatNumber],['Средний чек','avg_check',money],['Скидки','discounts',money]]){
            const tr=document.createElement('tr');
            const head=document.createElement('th');head.scope='row';head.textContent=label;tr.append(head);
            for(const metric of [row.current,row.previous]){
                const cell=document.createElement('td');cell.textContent=shown(metric?.[k],fmt);tr.append(cell);
            }
            body.append(tr);
        }
        dialog.querySelector('footer button').onclick=()=>{dialog.close();state.selectedRestaurants=[row.key];syncRestaurantOptions();loadDashboard();};
        const origin=document.activeElement;
        dialog.addEventListener('close',()=>{dialog.remove();if(origin?.isConnected)origin.focus();},{once:true});
        document.body.append(dialog);dialog.showModal();
    }

    function overviewComparison(prior,current,previous,format,share=false){
                const dates=(prior.date_from&&prior.date_to?formatDate(prior.date_from)+(prior.date_from===prior.date_to?'':' — '+formatDate(prior.date_to)):'Аналогичный период')+(prior.cutoff_hour==null?'':' до '+String(prior.cutoff_hour).padStart(2,'0')+':00');
                let delta='';
                if(current!=null&&previous!=null){
                    if(share){const d=current-previous;delta='<span class="sales-kpi-delta '+(d>0?'up':d<0?'down':'')+'">'+(d>0?'+':'')+d.toFixed(1)+' п.п.</span>';}
                    else if(previous>0){const d=(current/previous-1)*100;delta='<span class="sales-kpi-delta '+(d>0?'up':d<0?'down':'')+'">'+(d>0?'+':'')+d.toFixed(1)+'%</span>';}
                }
                return '<div class="sales-kpi-comparison"><small>'+esc(dates)+'</small><div><span class="v47-prior-label">Ранее</span><b>'+(previous==null?'Нет данных':format(previous))+'</b>'+delta+'</div></div>';
    }
    const overviewKpi=(id,icon,title,value,subtitle,change,raw,fmt='money',live=false)=>'<article class="sales-v2-kpi"'+(live?' id="v47-live-turnover"':'')+' data-executive-card="'+id+'" data-executive-value="'+(raw==null?'':Number(raw))+'" data-executive-format="'+fmt+'"><div class="sales-v2-kpi-heading"><span class="sales-v2-icon" aria-hidden="true">'+icon+'</span><span>'+title+'</span></div><strong>'+value+'</strong><div class="sales-v2-kpi-footer"><span'+(live?' data-live-checked-at':'')+'>'+subtitle+'</span></div>'+change+'</article>';
    function overviewChannelKpis(data){
        const source=overviewChannelSource(data),prior=data.overview?.previous_metrics||{};
        return Object.fromEntries(overviewChannels.map(([key,type])=>{
            const item=source.rows.find(r=>r.type===type);
            if(!hasChannelActivity(item)&&!(item==null&&!source.live&&['hall','delivery'].includes(key)))return [key,''];
            const amount=source.total==null?null:item?.sales??null, base=prior[key+'_sales']??item?.previous_sales??null;
            const share=amount!=null&&source.total>0?(100*amount/source.total).toFixed(1)+'% от товарооборота':'';
            const subtitle=share;
            return [key,overviewKpi(key,'₽',executiveChannelLabels[key],amount==null?'—':money(amount),subtitle,
                source.live?(base==null?'':'<div class="sales-kpi-comparison"><div><span class="v47-prior-label">Ранее</span><b>'+money(base)+'</b></div></div>'):overviewComparison(prior,amount,base,money),amount)];
        }));
    }

    function renderDashboard(data) {
        const {overview:o, daily_trend:trend=[], by_restaurant:restaurants=[], by_order_type:orderTypes=[], previous_total_sales:previousSales=0} = data;
        const turnoverChart=executiveChartWindow(data.turnover_chart||{points:[],granularity:'day',previous_has_data:false});
        const view=state.view;
        const intro = (title,subtitle,tag='ДАННЫЕ ИЗ ОТЧЁТОВ') => '<div class="intro"><div><h2>'+title+'</h2><p>'+subtitle+'</p></div><span class="eyebrow-tag">'+tag+'</span></div>';
        const table=(title,heads,rows,empty='Нет данных за выбранный период')=>'<section class="table-wrap"><div class="table-title">'+title+'</div><table class="table"><thead><tr>'+heads.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+(rows||'<tr><td colspan="'+heads.length+'" class="text-center">'+empty+'</td></tr>')+'</tbody></table></section>';
        if(view==='plans') {
            renderExecutivePlans();
        } else if(['restaurants','channels','factors','deviations','discounts'].includes(view)) {
            renderExecutiveAnalytics(data,view);
        } else if(view==='reports') {
            renderReportCatalog();
        } else if(view==='products') {
            DOM.content.innerHTML=intro('Товарная аналитика','Рейтинг блюд и категорий по данным загруженных отчётов.')+
            '<section class="panel"><div class="loading">Загрузка товаров…</div></section>';
            loadProducts();
        } else if(view==='records') {
            DOM.content.innerHTML=intro('Детализация продаж','Журнал продаж с поиском по товарам, категориям и датам.')+
            '<section class="panel"><div class="detail-filters"><input type="text" class="form-input" placeholder="Название товара" id="inline-product"><input type="text" class="form-input" placeholder="Категория" id="inline-category"><input type="date" class="form-input" id="inline-from"><input type="date" class="form-input" id="inline-to"><button class="btn btn-primary" id="inline-search">Найти</button></div><div id="inline-results" aria-live="polite"><div class="loading">Загрузка записей…</div></div><div class="pagination" id="inline-pagination"></div></section>';
            document.getElementById('inline-search').addEventListener('click',()=>loadInlineRecords(1));
            loadInlineRecords(1);
        } else {
            const growth=(current,previous)=>previous>0?((current-previous)*100/previous):null;
            const growthClass=(current,previous)=>{const n=growth(current,previous);return n===null?'':n<0?'negative':'positive';};
            const total=o.has_data===false?null:(o.total_sales??null);
            const previous=previousSales||0;
            const signedChange = (current,prior) => {
                const n=growth(current,prior);
                return '<span class="sales-change '+growthClass(current,prior)+'">'+(n===null?'Нет базы':(n>0?'↑ ':n<0?'↓ ':'→ ')+Math.abs(n).toFixed(1)+'%')+'</span>';
            };
            const prior=o.previous_metrics||{};
            const comparison=(...args)=>overviewComparison(prior,...args);
            const kpi=overviewKpi,channelKpis=overviewChannelKpis(data);

            const availableDates=DOM.dateFrom.value&&DOM.dateTo.value?formatDate(DOM.dateFrom.value)+(DOM.dateFrom.value===DOM.dateTo.value?'':' — '+formatDate(DOM.dateTo.value)):(trend.length?formatDate(trend[0].date)+' — '+formatDate(trend[trend.length-1].date):'Нет загруженных данных');
            const coverage=o.history_coverage;
            const coverageText=coverage && Number.isSafeInteger(coverage.stored_point_days) &&
                Number.isSafeInteger(coverage.requested_point_days) && coverage.stored_point_days>=0 &&
                coverage.requested_point_days>coverage.stored_point_days
                ? 'Сохранено в WOKKER: '+coverage.stored_point_days+' из '+coverage.requested_point_days+
                    ' пар «ресторан × день». Итог только по сохранённым данным.' : '';
            const widgets=executiveOverviewWidgets(data);
            const missingMetric=o.has_iiko_revenue?'Нет данных':'—';
            const live = o.live_today;
            const priorTotal=prior.total_sales??null;
            const turnoverDelta=total==null||priorTotal==null?null:total-priorTotal;
            const turnoverPercent=turnoverDelta==null||priorTotal<=0?null:turnoverDelta/priorTotal;
            const fmtTurnoverPct=new Intl.NumberFormat('ru-RU',{style:'percent',maximumFractionDigits:1,signDisplay:'exceptZero'});
            const turnoverComparison='<div class="v47-turnover-comparison"><div><small>Прошлый период</small><b>'+
                (priorTotal==null?'Нет данных':money(priorTotal))+'</b></div><div><small>Разница</small><b class="'+
                (turnoverDelta>0?'positive':turnoverDelta<0?'negative':'')+'">'+
                (turnoverDelta==null?'Нет данных':(turnoverDelta>0?'+':'')+money(turnoverDelta))+
                (turnoverPercent==null?'':' <span>('+fmtTurnoverPct.format(turnoverPercent)+')</span>')+'</b></div></div>';
            DOM.content.innerHTML=
                '<div class="sales-v2-dashboard v47-overview">'+
                '<div class="executive-comparison-note v47-comparison"><strong>Текущий период: '+esc(availableDates)+'</strong><span>Сравнение: '+esc(prior.date_from?formatDate(prior.date_from)+(prior.date_to&&prior.date_to!==prior.date_from?' — '+formatDate(prior.date_to):''):'Нет данных о периоде сравнения')+'</span></div>'+
                '<div class="sales-v2-kpis sales-v4-kpis sales-compact-kpis">'+
                  kpi('sales','₽',live?'Товарооборот сейчас':'Товарооборот',live?(live.turnover==null?'Нет данных':money(live.turnover)):(total==null?'—':money(total)),
                      live?esc(liveTurnoverText(live)):esc(coverageText),live?'<div class="v47-turnover-comparison"><div><small>Прошлый период</small><b>'+(priorTotal==null?'Нет данных':money(priorTotal))+'</b></div></div>':turnoverComparison,live?live.turnover:total,'money',Boolean(live))+
                  Object.values(channelKpis).join('')+
                  kpi('checks','▣','Количество чеков',o.checks==null?missingMetric:formatNumber(o.checks),'',comparison(o.checks,prior.checks,formatNumber),o.checks,'number')+
                  kpi('average','▤','Средний чек',o.avg_check==null?missingMetric:money(o.avg_check),'',comparison(o.avg_check,prior.avg_check,money),o.avg_check)+
                  kpi('discounts','%','Скидки',o.discounts==null?missingMetric:money(o.discounts),o.discounts==null||total==null||total+o.discounts<=0?'Нет данных о доле':(100*o.discounts/(total+o.discounts)).toFixed(1)+'% от ТО до скидок',comparison(o.discounts,prior.discounts,money),o.discounts)+
                '</div>'+
                '<div class="sales-chart-filter-layout">'+
                '<section class="sales-v2-panel sales-leading-chart v47-widget" data-widget="trend"><div class="v47-panelhead"><div><h3>Динамика товарооборота</h3><p>'+esc(availableDates)+'</p></div></div>'+
                '<div class="executive-chart-mode v47-chart-tools"><div class="v47-chart-segments" role="group" aria-label="Показатель графика"><span>Показатель:</span><button type="button" data-v47-metric="sales" aria-pressed="true">ТО</button><button type="button" data-v47-metric="checks" aria-pressed="false">Чеки</button><button type="button" data-v47-metric="discounts" aria-pressed="false">Скидки</button></div><div class="v47-chart-segments v47-chart-mode-segments" role="group" aria-label="Режим графика"><button type="button" data-v47-mode="cumulative" aria-pressed="true">Накопительно</button><button type="button" data-v47-mode="interval" aria-pressed="false">'+(turnoverChart.granularity==='hour'?'По часам':'По дням')+'</button></div><select hidden aria-label="Показатель графика" id="v47-chart-metric"><option value="sales">Товарооборот</option><option value="checks">Чеки</option><option value="discounts">Скидки</option></select><select hidden aria-label="Режим графика" id="exec-chart-mode"><option value="cumulative" selected>Накопительно</option><option value="interval">'+(turnoverChart.granularity==='hour'?'По часам':'По дням')+'</option></select></div><span id="exec-chart-mode-note" class="sales-v2-muted v47-sr-only"></span>'+
                '<div class="sales-chart-switches"><label><input type="checkbox" data-sales-chart-series="total" checked> Общий ТО</label><label><input type="checkbox" data-sales-chart-series="hall"> Касса</label><label><input type="checkbox" data-sales-chart-series="delivery"> Доставка</label><label><input type="checkbox" data-sales-chart-series="app"> Приложение</label><label><input type="checkbox" data-sales-chart-series="kiosk"> Киоск</label><label><input type="checkbox" data-sales-chart-series="previous" '+(turnoverChart.previous_has_data?'checked':'disabled')+'> '+esc(turnoverChart.comparison_label||'Аналогичный период')+'</label></div>'+
                '<div class="rest-graph-area sales-leading-chart-area"><canvas id="sales-turnover-chart" tabindex="0" role="img" aria-label="График товарооборота. Стрелки влево и вправо для просмотра значений" aria-describedby="executive-chart-reading"></canvas><div class="executive-chart-tooltip" id="executive-chart-tooltip" hidden></div></div>'+
                '<div class="v47-chart-scale"><label for="v47-chart-zoom">Масштаб</label><input id="v47-chart-zoom" type="range" min="0" max="'+Math.max(0,turnoverChart.points.length-3)+'" value="0"><button type="button" class="btn btn-secondary" id="v47-chart-reset">Весь период</button></div>'+
                '<div class="executive-chart-reading" id="executive-chart-reading" aria-live="polite">Наведите на график или используйте стрелки на клавиатуре.</div>'+
                '<p class="sales-v2-muted">Для сравнения используются фактически загруженные данные iiko. Каналы определяются настройками способов оплаты.</p></section>'+
                widgets.structure+widgets.ranking+widgets.insights+'</div>'+
                '</div>';
            bindExecutiveOverviewWidgets(data);
            executiveCards();
            const chartControls=Array.from(DOM.content.querySelectorAll('[data-sales-chart-series]'));
            const mode=document.getElementById('exec-chart-mode');
            const zoom=document.getElementById('v47-chart-zoom');
            const metric=document.getElementById('v47-chart-metric');
            const chartButtons=(attribute,select)=>{const buttons=[...DOM.content.querySelectorAll('['+attribute+']')];const sync=()=>buttons.forEach(b=>b.setAttribute('aria-pressed',String(b.getAttribute(attribute)===select.value)));buttons.forEach(b=>b.onclick=()=>{select.value=b.getAttribute(attribute);select.dispatchEvent(new Event('change'));});select.addEventListener('change',sync);sync();};
            chartButtons('data-v47-metric',metric);chartButtons('data-v47-mode',mode);
            const getChart=()=>{const chart=executiveChartData(turnoverChart,mode.value,metric.value);return {...chart,points:chart.points.slice(Number(zoom.value)||0)};};
            const drawLeadingChart=()=>{document.getElementById('exec-chart-mode-note').textContent=mode.value==='cumulative'?'Накопление по загруженным интервалам; пропуски не заменяются нулями.':'';renderTurnoverChart(getChart(),chartControls.filter(el=>el.checked&&!el.disabled).map(el=>el.dataset.salesChartSeries),mode.value);};
            zoom.addEventListener('input',()=>{drawLeadingChart();zoom.dispatchEvent(new Event('change'));});
            document.getElementById('v47-chart-reset').onclick=()=>{zoom.value='0';zoom.dispatchEvent(new Event('change'));};
            metric.addEventListener('change',()=>{chartControls.forEach(c=>{const key=c.dataset.salesChartSeries;if(['hall','delivery','app','kiosk'].includes(key)){c.disabled=metric.value!=='sales';c.closest('label').hidden=c.disabled;}if(key==='total'){c.checked=true;c.parentElement.lastChild.textContent=metric.value==='checks'?' Чеки':metric.value==='discounts'?' Скидки':' Общий ТО';}});drawLeadingChart();});
            mode.addEventListener('change',drawLeadingChart);
            chartControls.forEach(el=>el.addEventListener('change',drawLeadingChart));
            bindExecutiveChart(turnoverChart,[...chartControls,mode,zoom,metric],drawLeadingChart,getChart);
            requestAnimationFrame(drawLeadingChart);
        }
    }

    function salesSettingsCard(id, icon, title, description, body) {
        return '<details class="sales-settings-card" id="'+id+'"><summary>'+
            '<span class="sales-settings-icon" aria-hidden="true">'+icon+'</span>'+
            '<span class="sales-settings-label"><strong>'+title+'</strong><span>'+description+'</span></span>'+
            '<span class="sales-settings-chevron" aria-hidden="true"></span></summary>'+
            '<div class="sales-settings-body">'+body+'</div></details>';
    }

    function bindRatingCashCheck() {
        const panel=document.getElementById('sales-iiko-rating-check');
        if(!panel)return;
        const form=panel.querySelector('form'), result=panel.querySelector('[role="status"]');
        const rows=panel.querySelector('tbody'), detail=panel.querySelector('[data-rating-check-detail]');
        function showBreakdown(breakdown){
            rows.replaceChildren();
            detail.hidden=!Array.isArray(breakdown)||!breakdown.length;
            if(detail.hidden)return;
            for(const line of breakdown){
                const row=document.createElement('tr');
                const hour=Number.isInteger(line.opening_hour)&&line.opening_hour>=0&&line.opening_hour<24
                    ? String(line.opening_hour).padStart(2,'0')+':00' : '—';
                const statuses=[['Возврат',line.status?.Storned],['Заказ удалён',line.status?.OrderDeleted]]
                    .filter(([,flag])=>flag==='Да'||flag==='Нет')
                    .map(([label,flag])=>label+': '+flag.toLowerCase()).join(' · ');
                for(const value of [line.product_label||line.product_id, hour, line.payment_types.join(' + '), line.quantity, statuses||'—']){
                    const cell=document.createElement('td');
                    cell.textContent=value;
                    row.append(cell);
                }
                rows.append(row);
            }
        }
        const submit=form.querySelector('button'), restaurant=form.elements.restaurant_key;
        const fields=[restaurant,form.elements.day,form.elements.category];
        let loading=false, loaded=false;
        panel.addEventListener('toggle',async()=>{
            if(!panel.open||loading||loaded)return;
            loading=true;
            result.textContent='Загружаю рестораны…';
            try {
                const data=await apiFetch('/api/sales/iiko/configured-restaurants',{method:'POST',body:'{}'});
                for(const item of data.restaurants || [])restaurant.add(new Option(item.name,item.key));
                loaded=true;
                submit.disabled=restaurant.options.length<2;
                result.textContent=submit.disabled?'Нет ресторанов с настройками iiko.':'';
            } catch(e) {result.textContent='Не удалось загрузить рестораны. Закрой и открой блок, чтобы повторить.';}
            finally {loading=false;}
        });
        form.addEventListener('change',()=>{result.textContent='';showBreakdown();});
        form.addEventListener('submit',async event=>{
            event.preventDefault();
            if(submit.disabled)return;
            const body=Object.fromEntries(new FormData(form));
            submit.disabled=true;
            fields.forEach(el=>{el.disabled=true;});
            result.textContent='Сверяю с iiko…';
            showBreakdown();
            try {
                const data=await apiFetch('/api/sales/iiko/rating-cash-check',{method:'POST',body:JSON.stringify(body)});
                let label;
                if(data.outcome==='preview'&&Number.isInteger(data.quantity))label='Свежий расчёт: '+data.quantity+' шт.';
                else if(data.outcome==='ambiguous_payments'){
                    label='Не все оплаты удалось отнести к каналу.';
                    if(Number.isInteger(data.confirmed_quantity))label+=' Подтверждено: '+data.confirmed_quantity+' шт.';
                } else if(data.outcome==='no_cash_receipts') label='Подтверждённых кассовых продаж нет.';
                else if(data.outcome==='no_product_rows') label='iiko не вернула строки выбранных товаров. Ноль не подтверждён.';
                else if(data.outcome==='not_configured') label='Не настроены товары категории или кассовые способы оплаты.';
                else label='Свежий итог не подтверждён.';
                result.textContent=label+' Сохранённый рейтинг не изменён.';
                showBreakdown(data.breakdown);
            } catch(e) {
                result.textContent=e.message==='error'?'Не удалось выполнить сверку.':e.message;
            } finally {
                fields.forEach(el=>{el.disabled=false;});
                submit.disabled=false;
            }
        });
    }

    function bindEmergencySync() {
        const panel=document.getElementById('sales-iiko-emergency');
        if(!panel)return;
        const form=panel.querySelector('form');
        const status=panel.querySelector('[role="status"]');
        const preview=panel.querySelector('.table-wrap');
        const first=form.elements.first, second=form.elements.second, day=form.elements.day;
        const previewBtn=form.querySelector('button[type="submit"]');
        const todayButton=form.querySelector('[data-resync-today]');
        const moscowToday=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'}).format(new Date());
        day.max=moscowToday();
        todayButton.addEventListener('click',()=>{day.max=moscowToday();day.value=day.max;reset();});
        const pause=panel.querySelector('[data-resync-pause]');
        const checkPause=panel.querySelector('[data-resync-pause-check]');
        const moscowTime=new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',
            day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'});
        async function refreshPause(){
            if(checkPause.disabled)return;
            checkPause.disabled=true;
            pause.textContent='Проверяю паузу в Sales…';
            try {
                const state=await apiFetch('/api/sales/iiko/pause-status');
                if(state.paused_until===null)pause.textContent='Пауза в Sales не активна.';
                else {
                    const until=new Date(state.paused_until??NaN);
                    if(!Number.isFinite(until.getTime()))throw new Error('Invalid deadline');
                    pause.textContent='Запросы на паузе до '+moscowTime.format(until)+' МСК.';
                }
            } catch(e) {pause.textContent='Не удалось узнать срок паузы.';}
            finally {checkPause.disabled=false;}
        }
        checkPause.addEventListener('click',refreshPause);
        const approval=panel.querySelector('input[type="checkbox"]');
        const commit=panel.querySelector('[data-resync-apply]');
        const controls=panel.querySelector('[data-resync-confirm]');
        let version, busy=false, loading=false, loaded=false;
        const reset=()=>{
            version=null;controls.hidden=true;approval.checked=false;commit.disabled=true;
            preview.replaceChildren();preview.hidden=true;status.textContent='';
        };
        form.addEventListener('change',reset);
        approval.addEventListener('change',()=>{commit.disabled=!approval.checked || !version || busy;});
        panel.addEventListener('toggle',async()=>{
            if(!panel.open)return;
            void refreshPause();
            if(loaded || loading)return;
            loading=true;status.textContent='Загружаю рестораны…';
            try {
                const data=await apiFetch('/api/sales/iiko/configured-restaurants',{method:'POST',body:'{}'});
                for(const item of data.restaurants || []){
                    first.add(new Option(item.name,item.key));
                    second.add(new Option(item.name,item.key));
                }
                loaded=true;previewBtn.disabled=first.options.length<2;
                status.textContent=previewBtn.disabled?'Нет ресторанов с заполненными данными iiko.':'';
            } catch(e) {status.textContent='Не удалось загрузить рестораны. Закрой и открой блок, чтобы повторить.';}
            finally {loading=false;}
        });
        const messages={ready:'Можно заменить',empty:'iiko не вернула данные',replace_file:'Старые данные будут сохранены в архиве',
            deleted:'Импорт был удалён вручную',live_foreign:'Сегодня есть данные другого источника. Замена заблокирована',
            live_regression:'iiko вернула сумму ниже текущей. Замена заблокирована',
            live_incomplete:'В ответе iiko пропали ранее загруженные часы или способы оплаты',missing_metrics:'iiko не вернула прежние метрики чеков и скидок',imported:'Данные обновлены',unchanged:'Уже совпадает'};
        const rub=value=>value===null?'Нет данных':
            new Intl.NumberFormat('ru-RU',{style:'currency',currency:'RUB'}).format(Number(value));
        function show(data){
            preview.innerHTML='<table class="data-table"><thead><tr><th scope="col">Ресторан / точка iiko</th><th scope="col">Было в Sales</th><th scope="col">Новая сумма iiko</th><th scope="col">Статус</th></tr></thead><tbody>'+
                data.rows.map(row=>'<tr><th scope="row">'+esc(row.name)+'<br><small>'+esc(row.iiko_name)+' · '+esc(row.iiko_code)+'</small></th>'+
                    '<td>'+esc(rub(row.before))+'</td><td>'+esc(rub(row.after))+'</td><td>'+esc(messages[row.status]||'Не изменено')+'</td></tr>').join('')+
                '</tbody></table>';
            preview.hidden=false;
        }
        async function run(apply){
            if(busy || (apply && (!version || !approval.checked)))return;
            if(!form.reportValidity())return;
            if(second.value && second.value===first.value){reset();status.textContent='Выбери два разных ресторана.';return;}
            const request={action:apply?'apply':'preview',restaurant_keys:[first.value,second.value].filter(Boolean),day:day.value};
            if(apply)request.version=version;
            reset();busy=true;
            for(const input of [first,second,day,todayButton,previewBtn])input.disabled=true;
            status.textContent=apply?'Перепроверяю iiko и обновляю Sales…':'Запрашиваю выручку iiko. Данные не меняются…';
            try {
                const data=await apiFetch('/api/sales/iiko/emergency-sync',{method:'POST',body:JSON.stringify(request)});
                show(data);
                version=data.version || null;controls.hidden=!version;
                if(data.applied){status.textContent='Синхронизация завершена. Проверь выбранный день в обзоре.';}
                else {status.textContent=version?(request.day===moscowToday()
                    ?'Сверь точки и подтверди. При замене Sales заново запросит iiko: за сегодня сумма может вырасти.'
                    :'Сверь дату, название и код каждой точки, затем подтверди замену.'):
                    'Замена заблокирована. Данные ни одного из выбранных ресторанов не изменены.';}
            } catch(e) {
                status.textContent=e.message==='unauthorized'?'Сессия завершена. Войди снова.':e.message;
                if(e.message!=='unauthorized')void refreshPause();
            }
            finally {busy=false;for(const input of [first,second,day,todayButton,previewBtn])input.disabled=false;}
        }
        form.addEventListener('submit',e=>{e.preventDefault();run(false);});
        commit.addEventListener('click',()=>run(true));
    }

    function renderManualTurnover() {
        if (!state.canEnterSalesTurnover) {
            DOM.content.replaceChildren();
            return;
        }
        const today = new Intl.DateTimeFormat('en-CA', {timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
        DOM.content.innerHTML = `<section class="panel sales-manual-panel">
            <h2>Ввод фактической выручки</h2>
            <p class="section-note">Отдельный журнал за день. Ручная сумма не заменяет данные iiko и пока не включается в сводки или план-факт.</p>
            <form class="sales-manual-form">
                <label>Учётный день (МСК)<input type="date" name="day" class="form-input" required max="${today}" value="${today}"></label>
                <label>Ресторан<select name="restaurant" class="form-input" required disabled></select></label>
                <p class="sales-manual-note" data-source></p>
                <label>Чистый товарооборот, ₽<input class="form-input" name="amount" inputmode="decimal" maxlength="15" placeholder="Например, 52143,90" required disabled></label>
                <label>Основание<textarea name="note" class="form-input" rows="2" maxlength="300" required disabled placeholder="Например, по итоговой сверке за день"></textarea></label>
                <div class="sales-manual-actions"><button type="submit" class="btn btn-primary" disabled>Сохранить сумму</button>
                <button type="button" class="btn btn-secondary" data-reload>Обновить день</button></div>
                <p class="sales-manual-note" role="status" aria-live="polite"></p>
            </form>
        </section>`;
        const form=DOM.content.querySelector('.sales-manual-form'), fields=form.elements;
        const day=fields.day, restaurant=fields.restaurant, amount=fields.amount, note=fields.note;
        const save=form.querySelector('button[type="submit"]'), status=form.querySelector('[role="status"]');
        const source=form.querySelector('[data-source]'), reload=form.querySelector('[data-reload]');
        let rows=[], generation=0, controller, loading=false, saving=false;
        const selected=()=>rows.find(item=>item.key===restaurant.value);
        const current=()=>form.isConnected && state.view==='manual-turnover';
        const enableFields=()=>{
            const editable=Boolean(selected())&&!loading&&!saving;
            day.disabled=saving;
            restaurant.disabled=loading||saving||!rows.length;
            reload.disabled=loading||saving;
            save.disabled=amount.disabled=note.disabled=!editable;
        };
        function showSelection() {
            const row=selected();
            amount.value=row?.amount??'';
            note.value='';
            source.textContent=row
                ? (row.amount==null?'Ручной суммы пока нет.':'Последняя ручная запись: '+row.amount.replace('.',',')+' ₽. Основание: '+row.note+'.')
                    +(row.has_sales?' В Sales уже есть выручка из основного источника. Она не изменится.':' В основном источнике нет загруженных строк за этот день.')
                : '';
            enableFields();
        }
        async function loadDay(preferred='', message='') {
            controller?.abort();
            const call=++generation;
            rows=[];
            loading=false;
            restaurant.replaceChildren(new Option('Выберите ресторан',''));
            showSelection();
            if (!day.value || !day.checkValidity()) {status.textContent='Выберите дату не позднее сегодняшней.';return;}
            loading=true;
            enableFields();
            status.textContent='Загружаем рестораны…';
            controller=new AbortController();
            try {
                const res=await apiFetch('/api/sales/manual-turnover?day='+encodeURIComponent(day.value),{signal:controller.signal});
                if(!current()||call!==generation)return;
                rows=res.restaurants||[];
                restaurant.replaceChildren(new Option('Выберите ресторан',''),...rows.map(row=>new Option(row.name,row.key)));
                if(rows.some(row=>row.key===preferred))restaurant.value=preferred;
                status.textContent=message||(rows.length?'':'Нет открытых ресторанов в доступном списке.');
            } catch(error) {
                if(current()&&call===generation&&error.name!=='AbortError') status.textContent=error.message;
            } finally {
                if(current()&&call===generation){loading=false;showSelection();}
            }
        }
        day.addEventListener('change',()=>loadDay(restaurant.value));
        restaurant.addEventListener('change',showSelection);
        reload.addEventListener('click',()=>loadDay(restaurant.value));
        form.addEventListener('submit',async event=>{
            event.preventDefault();
            const row=selected();
            if(!row||saving||loading)return;
            saving=true;
            enableFields();
            status.textContent='Сохраняем…';
            try {
                const res=await apiFetch('/api/sales/manual-turnover',{method:'POST',
                    body:JSON.stringify({day:day.value,restaurant_key:row.key,amount:amount.value.trim(),note:note.value.trim(),revision:row.revision})});
                if(current()&&res.success){saving=false;await loadDay(row.key,'Ручная сумма сохранена. Данные iiko не изменились.');}
            } catch(error) {
                if(current())status.textContent=error.message;
            } finally {saving=false;if(current())enableFields();}
        });
        loadDay();
    }

    async function loadOrderTypeSettings() {
        let paymentCard=document.getElementById('sales-settings-payments');
        if(!paymentCard){
            const iikoSourcePreview=`<details id="sales-iiko-source"><summary>Проверить выручку одной точки</summary><form id="sales-iiko-source-preview">
                <p class="section-note">Выбери ресторан с настройками iiko или введи название и код вручную. Проверка сохранённого снимка не обращается к iiko; если дата не выбрана, проверяется сегодня. Продажи не изменятся.</p>
                <label for="sales-iiko-card">Ресторан из карточки</label> <select id="sales-iiko-card" name="restaurant_key"><option value="">Ввести название и код вручную</option></select>
                <p class="section-note" id="sales-iiko-card-status" role="status"></p>
                <fieldset id="sales-iiko-manual"><label>Название <input type="text" name="name" maxlength="150" required></label> <label>Код <input type="text" name="code" maxlength="40" required></label></fieldset>
                <label>Закрытый день <input type="date" name="day" required></label> <button class="btn" type="submit">Получить выручку iiko</button> <button class="btn" type="submit" value="breakdown">Показать по часам и оплатам</button> <button class="btn" type="submit" value="receipt-metrics">Проверить чеки и скидки</button> <button class="btn" type="submit" value="receipt-channel-checks">Сверить чеки по каналам</button> <button class="btn" type="submit" value="receipt-import" formnovalidate>Проверить автоимпорт чеков за сегодня</button> <button class="btn" type="submit" value="receipt-attribution" formnovalidate>Проверить источники и пересечения чеков за сегодня</button> <button class="btn" type="submit" value="receipt-evidence">Сверить уникальные чеки за выбранный день</button> <button class="btn" type="submit" value="receipt-order-evidence">Сверить чеки по заказам и оплатам (без записи)</button> <button class="btn" type="submit" value="snapshot-diagnostic" formnovalidate>Проверить снимок почасового плана</button>
                <p class="section-note" id="sales-iiko-source-result" role="status"></p><div class="table-wrap" id="sales-iiko-source-breakdown" hidden></div></form></details>`;
            const iikoCheckHistory=`<details id="sales-iiko-check-history"><summary>Дозагрузить историю чеков по каналам</summary>
                <form>
                    <p class="section-note">Только закрытые дни с сохранённым снимком iiko. Для одного ресторана укажи одну дату в обоих полях. Товарооборот, скидки и уже сохранённые итоги не меняются.</p>
                    <label for="sales-check-history-restaurant">Ресторан</label> <select id="sales-check-history-restaurant" name="restaurant_key" required><option value="" selected disabled>Выбери ресторан</option><option value="__all__" data-all-restaurants>Все рестораны</option></select>
                    <label>С даты <input type="date" name="start_day"></label>
                    <label>По дату <input type="date" name="end_day"></label>
                    <button class="btn" type="submit">Дозагрузить чеки</button>
                    <button class="btn" type="button" data-history-stop disabled>Остановить</button>
                    <button class="btn" type="button" data-history-refresh>Обновить статус</button>
                </form><p class="section-note" role="status"></p></details>`;
            const iikoSavedOlap='<details><summary>Сохранённые OLAP-отчёты</summary><p class="section-note">Показывает названия шаблонов из iiko. Без загрузки продаж.</p><button class="btn" id="sales-iiko-saved-olap" type="button">Показать сохранённые отчёты</button><p class="section-note" id="sales-iiko-saved-olap-status" role="status"></p><ul id="sales-iiko-saved-olap-list" hidden></ul></details>';
            const iikoRatingCheck=`<details id="sales-iiko-rating-check"><summary>Сверить рейтинг с iiko</summary>
                <p class="section-note">Свежий расчёт для одного ресторана, одной категории и закрытого дня. Не меняет сохранённый рейтинг.</p>
                <form>
                    <label>Ресторан <select name="restaurant_key" required><option value="">Выбери ресторан</option></select></label>
                    <label>Закрытый день <input type="date" name="day" required></label>
                    <label>Категория <select name="category" required><option value="starters">Закуски</option><option value="extras">Допы</option><option value="topping">Топпинг</option><option value="lemonades">Лимонады</option></select></label>
                    <button class="btn" type="submit" disabled>Сверить рейтинг</button>
                </form><p class="section-note" role="status"></p>
                <div class="table-wrap" data-rating-check-detail hidden>
                    <p class="section-note">Только позиции свежего расчёта. Время — час открытия заказа; «—» означает, что iiko не вернул час. Несколько кассовых способов в одном чеке показаны вместе.</p>
                    <table class="data-table"><thead><tr><th scope="col">Товар</th><th scope="col">Час открытия</th><th scope="col">Тип оплаты</th><th scope="col">Количество</th><th scope="col">Статус</th></tr></thead><tbody></tbody></table>
                </div></details>`;
            const iikoEmergency=`<details id="sales-iiko-emergency"><summary>Экстренная синхронизация</summary>
                <p class="section-note">Перезагружает выручку iiko за сегодня или прошлый день для одной или двух точек. За сегодня Sales не заменит данные пустым, неполным ответом или ответом с меньшей суммой.</p>
                <p class="section-note" data-resync-pause aria-live="polite"></p>
                <p class="section-note">Если iiko указала срок ожидания, Sales учитывает его, но ждёт не меньше 30 минут. Это время, с которого Sales снова разрешит запросы, а не гарантия ответа iiko.</p>
                <button class="btn" type="button" data-resync-pause-check>Проверить паузу</button>
                <form><label>Дата для пересчёта <input type="date" name="day" required></label> <button class="btn" type="button" data-resync-today>Сегодня</button>
                    <label>Первый ресторан <select name="first" required><option value="">Выбери ресторан</option></select></label>
                    <label>Второй ресторан (необязательно) <select name="second"><option value="">Не выбран</option></select></label>
                    <button class="btn" type="submit" disabled>Сравнить до и после</button></form>
                <p class="section-note" role="status"></p><div class="table-wrap" hidden></div>
                <div data-resync-confirm hidden><label><input type="checkbox"> Я сверил точки и подтверждаю замену данных на выбранную дату</label>
                    <button class="btn btn-primary" type="button" data-resync-apply disabled>Подтвердить замену</button></div></details>`;
            const iikoPanel=state.canCheckIiko?salesSettingsCard('sales-settings-iiko','↻','Подключение iiko',
                'Доступ к iiko, выручка по точкам и исправление прошлых дней.',
                '<p class="section-note">Эти проверки не загружают продажи и не меняют данные.</p><button class="btn btn-primary" id="sales-iiko-check" type="button">Проверить доступ к iiko</button><p class="section-note" id="sales-iiko-check-status" role="status"></p><details><summary>Диагностика соединения</summary><p class="section-note">Без прокси показываем два замера: отдельный DNS/TCP/TLS и штатное подключение Sales. Проверка не отправляет ключи и не загружает продажи. HTTP-ответ не подтверждает доступ к API.</p><button class="btn" id="sales-iiko-transport" type="button">Сравнить соединения</button><p class="section-note" id="sales-iiko-transport-status" role="status"></p></details>'+iikoSavedOlap+iikoSourcePreview+iikoCheckHistory+iikoRatingCheck+iikoEmergency):'';
            const mailPanel=state.canCheckIiko?salesSettingsCard('sales-settings-daily-report','✉','Письмо с товарооборотом',
                'Получатели отчёта за вчера. Плановое время: 10:00 МСК.',
                '<form id="sales-daily-report-form" hidden><label for="sales-daily-report-recipients">Получатели</label>'+
                '<textarea class="form-input" id="sales-daily-report-recipients" rows="4" maxlength="5200" spellcheck="false" autocapitalize="off" aria-describedby="sales-daily-report-help"></textarea>'+
                '<p class="section-note" id="sales-daily-report-help">По одному адресу на строку, до 20 получателей. Выбирайте только адреса, которым разрешено видеть товарооборот всей сети.</p>'+
                '<p class="section-note" id="sales-daily-report-delivery"></p>'+
                '<button class="btn btn-primary" type="submit">Сохранить получателей</button></form>'+
                '<div id="sales-daily-report-status" class="section-note" role="status"></div><button hidden class="btn btn-secondary" id="sales-daily-report-retry" type="button">Повторить загрузку</button>'):'';
            const goalFields=[['starters','Закуски'],['extras','Допы'],['topping','Топпинг'],['lemonades','Лимонады']];
            const goalPanel=state.canCheckIiko?salesSettingsCard('sales-settings-rating-goals','◎','Цели продаж',
                'Четыре дневные цели в штуках. Одна цель на категорию для каждого ресторана.',
                '<form id="sales-rating-goals-form" hidden><p class="section-note">Изменения действуют с сегодняшнего дня по Москве. Прошлые дни не пересчитываются. Пустое поле означает, что цель не задана.</p>'+
                '<div class="hourly-report-filters">'+goalFields.map(([key,label])=>'<label>'+label+
                    '<input class="form-input" type="number" step="1" min="1" max="100000" inputmode="numeric" name="'+key+'"></label>').join('')+'</div>'+
                '<button type="submit" class="btn btn-primary">Сохранить цели</button></form>'+
                '<p class="section-note" role="status"></p><button class="btn btn-secondary" type="button" data-rating-retry hidden>Загрузить заново</button>'):'';
            const productPanel=state.canCheckIiko?salesSettingsCard('sales-settings-rating-products','◉','Товары для рейтинга',
                'Выбери позиции из справочника iiko для каждой категории.',
                '<div class="sales-rating-category-buttons" role="group" aria-label="Категории товаров">'+goalFields.map(([key,label])=>
                '<button type="button" class="btn btn-secondary" aria-pressed="false" data-product-category="'+key+'">'+label+'</button>').join('')+'</div>'+
                '<p class="section-note" role="status" data-product-status>Выбери категорию.</p>'+
                '<button type="button" class="btn btn-secondary" data-product-retry hidden>Загрузить заново</button>'+
                '<form data-product-form hidden><label>Поиск по названию или коду<input class="form-input" type="search" maxlength="160" data-product-search></label>'+
                '<p class="section-note" data-product-count></p>'+
                '<label class="rating-product-check"><input type="checkbox" data-product-selected>Только выбранные</label>'+
                '<div class="rating-product-list" data-product-items></div>'+
                '<div class="sales-rating-category-buttons"><button type="button" class="btn btn-secondary" data-product-more hidden>Показать ещё</button>'+
                '<button type="submit" class="btn btn-primary" disabled>Сохранить товары</button></div></form>'):'';
            const telegramPanel=state.canCheckIiko?salesSettingsCard('sales-settings-telegram-demo','✉','Рейтинг в Telegram',
                'Расписание по территориям и отдельный демопост в личку.',
                '<div data-telegram-schedule><p class="section-note">Добавь @Wok_kerbot в группу с правом писать. Скопируй ссылку на сообщение внутри нужной темы.</p>'+
                '<button type="button" class="btn btn-secondary" data-tg-load>Открыть расписание</button>'+
                '<p class="section-note" data-tg-status role="status"></p>'+
                '<form data-tg-form hidden><label>Территория<select class="form-input" data-tg-territory></select></label>'+
                '<label>Ссылка на сообщение внутри темы<input class="form-input" type="url" maxlength="250" required data-tg-link></label>'+
                '<label>Время по Москве<input class="form-input" required maxlength="96" data-tg-slots placeholder="12:00, 14:00, 16:00"></label>'+
                '<p class="section-note" data-tg-summary></p>'+
                '<div class="sales-rating-category-buttons">'+
                '<button type="submit" class="btn btn-primary">Сохранить без отправки</button>'+
                '<button type="button" class="btn btn-secondary" data-tg-test hidden>Проверить тему</button>'+
                '<button type="button" class="btn btn-secondary" data-tg-enable hidden>Включить рассылку</button>'+
                '<button type="button" class="btn btn-secondary" data-tg-disable hidden>Остановить рассылку</button></div></form></div>'+
                '<hr><p class="section-note">Отдельный демопост в личку с условными цифрами.</p>'+
                '<button type="button" class="btn btn-secondary" data-telegram-prepare>Подготовить демопост</button>'+
                '<a class="btn btn-secondary" data-telegram-link target="_blank" rel="noopener noreferrer" hidden>Открыть бота и нажать «Старт»</a>'+
                '<button type="button" class="btn btn-primary" data-telegram-send hidden>Отправить один демопост</button>'+
                '<p class="section-note" data-telegram-status role="status"></p>'):'';
            DOM.content.innerHTML='<div class="sales-settings-list" aria-label="Разделы настроек">'+iikoPanel+
                salesSettingsCard('sales-settings-payments','₽','Способы оплаты',
                    'Касса, доставка, приложение и киоск.','<div id="sales-settings-payments-content"></div>')+goalPanel+productPanel+mailPanel+telegramPanel+'</div>';
            bindTelegramDemo();
            bindTelegramSchedule();
            bindDailyReportSettings();
            bindRatingGoalSettings(goalFields);
            bindRatingProductSettings();
            bindEmergencySync();
            bindRatingCashCheck();
            const iikoButton=document.getElementById('sales-iiko-check');
            if(iikoButton)iikoButton.addEventListener('click',async()=>{
                const result=document.getElementById('sales-iiko-check-status');
                iikoButton.disabled=true;result.textContent='Проверяю доступ…';
                try {
                    const value=await apiFetch('/api/sales/iiko/check',{method:'POST',body:'{}'});
                    result.textContent='Доступ подтверждён: организаций '+value.organizations+', полей отчёта продаж '+value.fields+'. Продажи не загружены.';
                } catch(e) {result.textContent=e.message==='unauthorized'?'Сессия завершена. Войди снова.':e.message;}
                finally {iikoButton.disabled=false;}
            });
            const iikoTransport=document.getElementById('sales-iiko-transport');
            if(iikoTransport)iikoTransport.addEventListener('click',async()=>{
                const result=document.getElementById('sales-iiko-transport-status');
                iikoTransport.disabled=true;result.textContent='Проверяю соединения…';
                const reasons={dns:'адрес не найден',timeout:'истекло время ожидания',tls:'сбой TLS',
                    protocol:'неполный HTTP-ответ',network:'сетевая ошибка'};
                const networkPhases={dns_lookup:'DNS',tcp_connect:'TCP',tls_handshake:'TLS'};
                const phases={...networkPhases,prepare:'подготовка',connect:'соединение: DNS, TCP или TLS',write_request:'отправка',
                    wait_headers:'ожидание ответа',headers_received:'получение ответа'};
                const describe=(title,item)=>{
                    const timings=Object.entries(networkPhases).filter(([key])=>Number.isFinite(item.timings_ms?.[key]))
                        .map(([key,label])=>label+': '+item.timings_ms[key]+' мс').join(', ');
                    return title+': '+(item.result==='http'?'HTTP '+item.status:
                        (reasons[item.result]||'ошибка')+(phases[item.phase]?' ('+phases[item.phase]+')':''))+
                        ' · '+item.elapsed_ms+' мс'+(timings?' ('+timings+')':'')+'.';
                };
                try{
                    const value=await apiFetch('/api/sales/iiko/transport-check',{method:'POST',body:'{}'});
                    result.textContent=value.mode==='shared_proxy'?
                        describe('Общий прокси',value.standard)+' Отдельного замера нет; HTTP-ответ мог прийти от прокси.':
                        describe('Отдельный замер DNS/TCP/TLS',value.standard)+' '+describe('Штатное подключение Sales',value.sales);
                }catch(e){result.textContent=e.message==='unauthorized'?'Сессия завершена. Войди снова.':e.message;}
                finally{iikoTransport.disabled=false;}
            });
            const iikoSavedButton=document.getElementById('sales-iiko-saved-olap');
            if(iikoSavedButton)iikoSavedButton.addEventListener('click',async()=>{
                if(iikoSavedButton.disabled)return;
                const result=document.getElementById('sales-iiko-saved-olap-status');
                const list=document.getElementById('sales-iiko-saved-olap-list');
                list.replaceChildren();list.hidden=true;
                iikoSavedButton.disabled=true;result.textContent='Запрашиваю список отчётов…';
                try {
                    const value=await apiFetch('/api/sales/iiko/saved-olap',{method:'POST',body:'{}'});
                    const names=value.names||[];
                    result.textContent=value.count===0?'iiko не вернул сохранённых отчётов для этого подключения.':
                        'Сохранённых отчётов: '+value.count+'.'+(value.count>names.length?' Показаны первые '+names.length+' по алфавиту.':'');
                    for(const name of names){
                        const item=document.createElement('li');
                        item.textContent=name;list.append(item);
                    }
                    list.hidden=names.length===0;
                } catch(e) {result.textContent=e.message==='unauthorized'?'Сессия завершена. Войди снова.':e.message;}
                finally {iikoSavedButton.disabled=false;}
            });
            const checkHistory=document.getElementById('sales-iiko-check-history');
            if(checkHistory){
                const form=checkHistory.querySelector('form'), status=checkHistory.querySelector('[role=status]');
                const start=form.querySelector('button[type=submit]'), stop=form.querySelector('[data-history-stop]');
                const scope=form.querySelector('[name=restaurant_key]');
                let pending=false, timer, loadingScope=false;
                const loadScope=async()=>{
                    if(loadingScope)return;
                    loadingScope=true;
                    try{
                        const response=await apiFetch('/api/sales/iiko/configured-restaurants',{method:'POST',body:'{}'});
                        if(!scope.isConnected)return;
                        const current=scope.value;
                        for(const option of Array.from(scope.options).slice(2))option.remove();
                        for(const {key,name} of (response.restaurants||[]))scope.add(new Option(name,key));
                        if(current&&Array.from(scope.options).some(option=>option.value===current))scope.value=current;
                    }catch(e){if(scope.isConnected)status.textContent='Не удалось загрузить рестораны.';}
                    finally{loadingScope=false;}
                };
                const sync=async(action)=>{
                    if(pending)return;
                    pending=true;
                    start.disabled=true; stop.disabled=true;
                    clearTimeout(timer);
                    try {
                        let payload={action};
                        if(action==='start'){
                            const all=scope.selectedOptions[0]?.hasAttribute('data-all-restaurants');
                            if(!scope.value&&!all){
                                status.textContent='Выбери ресторан или явно укажи «Все рестораны».';
                                stop.disabled=true; start.disabled=false; return;
                            }
                            payload={action,start_day:form.elements.start_day.value,end_day:form.elements.end_day.value};
                            if(!all)payload.restaurant_key=scope.value;
                        }
                        const options=action?{method:'POST',body:JSON.stringify(payload)}:{};
                        const p=await apiFetch('/api/sales/iiko/checks-history',options);
                        const states={idle:'Загрузка ещё не запускалась',running:'Сверка и дозагрузка идут',
                            finished:'Проход завершён',stopped:'Загрузка остановлена',paused:'Пауза iiko',
                            provider_stopped:'iiko не подтвердила следующий запрос; загрузка остановлена',
                            restaurant_unavailable:'Ресторан закрыт либо его настройки iiko не подтверждены однозначно',
                            failed:'Загрузка остановлена из-за ошибки'};
                        status.textContent=(states[p.state]||'Статус неизвестен')+'.'+(p.candidates==null?'':' Снимков в очереди: '+p.candidates+
                            '. Дозагружено: '+p.filled+'. Не подтвердилось: '+p.unconfirmed+
                            '. Без сохранённого почасового итога: '+(p.no_hourly??0)+'. Изменились за время сверки: '+p.changed+'. Уже заполнены: '+p.already+'.')+
                            (p.paused_until?' До '+new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',
                                day:'numeric',month:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(p.paused_until))+' МСК.':'');
                        start.disabled=p.state==='running';
                        stop.disabled=p.state!=='running';
                        if(checkHistory.open&&p.state==='running')timer=setTimeout(()=>checkHistory.isConnected&&sync(),5000);
                    }catch(error){status.textContent=error.message;start.disabled=false;stop.disabled=false;}
                    finally{pending=false;}
                };
                checkHistory.addEventListener('toggle',()=>{if(checkHistory.open){loadScope();sync();}else clearTimeout(timer);});
                form.addEventListener('submit',event=>{event.preventDefault();void sync('start');});
                stop.addEventListener('click',()=>sync('stop'));
                form.querySelector('[data-history-refresh]').addEventListener('click',()=>sync());
            }
            const iikoSourceForm=document.getElementById('sales-iiko-source-preview');
            const iikoCard=document.getElementById('sales-iiko-card');
            const iikoManual=document.getElementById('sales-iiko-manual');
            const iikoSourceDetails=document.getElementById('sales-iiko-source');
            if(iikoSourceDetails){
                const cardStatus=document.getElementById('sales-iiko-card-status');
                let loadingCards=false;
                const syncCardMode=()=>{
                    iikoManual.disabled=Boolean(iikoCard.value);
                    iikoManual.hidden=iikoManual.disabled;
                };
                iikoCard.addEventListener('change',()=>{
                    syncCardMode();
                    document.getElementById('sales-iiko-source-result').textContent='';
                    const table=document.getElementById('sales-iiko-source-breakdown');
                    table.replaceChildren();table.hidden=true;
                });
                iikoSourceDetails.addEventListener('toggle',async()=>{
                    if(!iikoSourceDetails.open||loadingCards)return;
                    loadingCards=true;
                    cardStatus.textContent='Загружаю рестораны из карточек…';
                    try{
                        const value=await apiFetch('/api/sales/iiko/configured-restaurants',{method:'POST',body:'{}'});
                        if(!iikoCard.isConnected)return;
                        const current=iikoCard.value;
                        const items=Array.isArray(value.restaurants)?value.restaurants:[];
                        iikoCard.replaceChildren(new Option('Ввести название и код вручную',''));
                        for(const {key,name} of items)iikoCard.add(new Option(name,key));
                        if(items.some(item=>item.key===current))iikoCard.value=current;
                        syncCardMode();
                        cardStatus.textContent=items.length?'':'В карточках пока нет заполненных данных iiko.';
                    }catch(e){if(iikoCard.isConnected)cardStatus.textContent='Не удалось загрузить список ресторанов. Можно ввести данные вручную.';}
                    finally{loadingCards=false;}
                });
            }
            if(iikoSourceForm)iikoSourceForm.addEventListener('submit',async(event)=>{
                event.preventDefault();
                const buttons=[...iikoSourceForm.querySelectorAll('button[type="submit"]')];
                if(buttons.some(button=>button.disabled))return;
                const result=document.getElementById('sales-iiko-source-result');
                const breakdown=document.getElementById('sales-iiko-source-breakdown');
                const fields=Object.fromEntries(new FormData(iikoSourceForm));
                if(!fields.restaurant_key)delete fields.restaurant_key;
                if(event.submitter?.value==='breakdown')fields.breakdown=true;
                breakdown.replaceChildren();breakdown.hidden=true;
                if(event.submitter?.value==='receipt-metrics'){
                    if(!fields.restaurant_key){result.textContent='Для сверки чеков и скидок выбери ресторан из карточек.';return;}
                    fields.receipt_metrics=true;
                }
                if(event.submitter?.value==='receipt-channel-checks'){
                    if(!fields.restaurant_key){result.textContent='Для сверки чеков по каналам выбери ресторан из карточек.';return;}
                    fields.receipt_channel_checks=true;
                }
                if(['receipt-evidence','receipt-order-evidence'].includes(event.submitter?.value)){
                    if(!fields.restaurant_key){result.textContent='Выбери один ресторан и закрытый день за последние 7 дней.';return;}
                    fields[event.submitter.value.replaceAll('-','_')]=true;
                }
                if(['receipt-import','receipt-attribution'].includes(event.submitter?.value)){
                    if(!fields.restaurant_key){result.textContent='Для диагностики выбери ресторан из карточек.';return;}
                    fields[event.submitter.value.replace('-','_')]=true;
                    fields.day=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
                }
                const snapshot=event.submitter?.value==='snapshot-diagnostic';
                if(snapshot){
                    if(!fields.restaurant_key){result.textContent='Для проверки снимка выбери ресторан из карточек.';return;}
                    if(!fields.day)fields.day=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
                }
                iikoCard.disabled=true;
                buttons.forEach(button=>button.disabled=true);
                result.textContent=snapshot?'Читаю сохранённый снимок…':fields.receipt_order_evidence?'Сверяю счётчики iiko на уровне заказов и оплат…':(fields.receipt_attribution||fields.receipt_evidence)?'Проверяю источники и пересечения чеков в iiko…':fields.receipt_channel_checks?'Сверяю чеки по каналам с почасовым итогом iiko…':(fields.receipt_metrics||fields.receipt_import)?'Запрашиваю дневные итоги чеков и скидок в iiko…':'Запрашиваю выручку в iiko…';
                try {
                    if(snapshot){
                        const value=await apiFetch('/api/sales/iiko/snapshot-diagnostic',{method:'POST',body:JSON.stringify({restaurant_key:fields.restaurant_key,day:fields.day})});
                        const reasons={accepted:'снимок проходит проверку',hall_not_configured:'не настроены способы оплаты для зала',
                            no_snapshot:'нет связанного снимка iiko',import_not_completed:'импорт снимка не завершён',
                            no_rows:'у снимка нет связанных строк',no_timestamp:'нет времени снимка',
                            different_moscow_day:'снимок получен не в день отчёта по Москве',future_timestamp:'время снимка позже текущего',
                            invalid_hour:'есть строки без корректного часа',nonzero_later_hour:'есть ненулевая выручка позже часа снимка'};
                        const describe=channel=>{
                            const item=value.channels[channel];
                            return (reasons[item.reason]||'результат не определён')
                                +(item.invalid_hours?' (строк без часа: '+item.invalid_hours+')':'')
                                +(item.later_hours.length?' (часы: '+item.later_hours.map(hour=>String(hour).padStart(2,'0')+':00').join(', ')+')':'');
                        };
                        result.textContent=value.restaurant_name+' · '+formatDate(value.day)+
                            (value.snapshot_moscow?' · время снимка: '+value.snapshot_moscow+' МСК':'')+
                            '. Все каналы: '+describe('all')+'. Зал: '+describe('hall')+'. '+
                            (value.historical?'Показан последний сохранённый снимок за выбранный день, а не его состояние в момент ошибки. ':'')+
                            'Данные не менялись.';
                        return;
                    }
                    const value=await apiFetch('/api/sales/iiko/source-preview',{method:'POST',body:JSON.stringify(fields)});
                    if(fields.receipt_channel_checks){
                        const r=value.receipt_channel_checks || {};
                        const reason={different:'Чеки по оплатам не сошлись с независимым итогом iiko',
                            no_verified_hourly_total:'Нет подтверждённого почасового итога iiko',
                            provider_error:'iiko не вернула разбивку по оплатам',time_budget:'iiko не успела вернуть разбивку',
                            invalid_rows:'В разбивке iiko есть неподходящие строки'};
                        const matched=r.channel_checks==='matched' && Number.isSafeInteger(r.verified_checks) && r.verified_checks>=0;
                        const h=r.channel_hours_by_day?.[value.day];
                        const partial=r.channel_checks==='partial'&&h&&Number.isSafeInteger(h.verified_hours)&&Number.isSafeInteger(h.observed_hours)&&Number.isSafeInteger(r.verified_checks);
                        result.textContent=(value.restaurant_name || iikoCard.selectedOptions[0]?.textContent || 'Ресторан')+
                            ' · '+formatDate(value.day)+'. '+(matched ? 'Сверка прошла: чеков '+formatNumber(r.verified_checks) :
                                partial ? 'Частичная сверка: '+h.verified_hours+' из '+h.observed_hours+' часов, подтверждено '+formatNumber(r.verified_checks)+' чеков; с расхождением выручки '+h.payment_turnover_mismatch_hours+', числа чеков '+h.hourly_check_mismatch_hours :
                                (reason[r.channel_checks] || 'Разбивка не подтверждена'))+'. Импорт не запускался.';
                        return;
                    }
                    if(fields.receipt_order_evidence){
                        const e=value.receipt_order_evidence||{}, saved=e.stored_comparison||{};
                        const reason={order_or_status_fields_unavailable:'iiko не подтвердил поля ID заказа, возврата или удаления.',
                            no_verified_hourly_total:'Нет независимого почасового итога.',
                            order_rows_unavailable:'Не удалось получить ограниченный отчёт по заказам.',
                            order_identity_conflict:'ID заказа встречается повторно или в разных часах/статусах.',
                            order_totals_mismatch:'Счётчики или выручка по заказам не сошлись с независимым итогом.',
                            order_payment_identity_conflict:'Оплаты не соответствуют заказу, часу или статусу.',
                            duplicate_order_payment:'В отчёте по заказам и оплатам есть повторная группа.',
                            payment_buckets_mismatch:'По оплатам отличаются группы или суммы от базовой выручки.',
                            order_payment_amount_mismatch:'Выручка по оплатам не сошлась с итогом самого заказа.',
                            order_payment_count_mismatch:'Счётчики оплат не покрывают независимый счётчик заказа.',
                            time_budget:'Не хватило времени на ограниченную проверку.',
                            provider_throttled:'iiko ограничил запросы. Не повторяй проверку сейчас.',
                            provider_error:'iiko не вернул один из двух отчётов.',
                            invalid_rows:'В отчётах есть неподтверждённые поля или значения.'};
                        const parts=[value.restaurant_name+' · '+formatDate(value.day)+'.'];
                        if(e.state==='reconciled'){
                            parts.push('Сошлись '+e.covered_hours+' час. Независимый счётчик iiko: '+e.independent_checks+
                                '; групп заказов: '+e.order_groups+' (это не число фискальных чеков).');
                            parts.push('По оплатам одного канала: '+['Зал','Доставка','Приложение','Киоск'].map(k=>
                                (k==='Зал'?'Касса':k)+' '+e.confirmed_channels[k]).join(', ')+'.');
                            parts.push('Остаются без привязки: возврат/удаление '+e.unresolved.returns_or_deleted+
                                ', отрицательные суммы '+e.unresolved.negative_amount+', нет правила оплаты '+e.unresolved.missing_mapping+
                                ', смешанные каналы '+e.unresolved.multiple_channels+'.');
                            parts.push('Несколько оплат внутри одного канала: '+e.same_channel_multiple_payment_checks+
                                '; сумма счётчиков по группам «заказ × оплата»: '+e.order_payment_group_checks+'.');
                            if(saved.state==='compared')parts.push('В сохранённой разбивке на том же основании: '+saved.confirmed_checks+
                                ' чеков в '+saved.covered_hours+' из '+saved.observed_hours+' час.');
                            else parts.push('Сохранённая разбивка отсутствует или не совпадает с текущим основанием сравнения.');
                        }else{
                            parts.push(reason[e.state]||'Доказательство не получено.');
                            const d=e.details||{};
                            if(e.state==='order_totals_mismatch')parts.push('Независимо: '+d.independent_checks+
                                '; в группах заказов: '+d.order_group_checks+'; часов с разным числом '+d.check_mismatch_hours+
                                ', с разной выручкой '+d.turnover_mismatch_hours+', отсутствуют '+d.missing_hours+', лишних '+d.extra_hours+'.');
                            if(e.state==='payment_buckets_mismatch')parts.push('Пропущено групп заказов '+d.missing_order_groups+
                                ', групп оплат '+d.missing_buckets+', лишних оплат '+d.extra_buckets+', с разной выручкой '+d.turnover_mismatch_buckets+'.');
                            if(Number.isSafeInteger(d.mismatching_order_groups))parts.push('Групп заказов с расхождением: '+d.mismatching_order_groups+'.');
                            if(saved.state==='compared')parts.push('В сохранённой разбивке на том же основании: '+saved.confirmed_checks+
                                ' чеков в '+saved.covered_hours+' из '+saved.observed_hours+' час.');
                        }
                        parts.push('Ничего не импортировано и не записано.');result.textContent=parts.join(' ');return;
                    }
                    if(fields.receipt_evidence){
                        const r=value.receipt_attribution||{}, e=r.receipt_evidence||{}, w=r.web_filter_check||{};
                        const parts=[value.restaurant_name+' · '+formatDate(value.day)+'.'];
                        if(e.channels_in_covered_hours){
                            parts.push('Подтверждено часов: '+e.covered_hours+' из '+e.observed_hours+'.');
                            parts.push(e.state==='complete'?'Уникальных чеков за день: '+e.day_unique_receipts+'.':
                                'Полный итог не подтверждён. Только в сверенных часах: '+e.covered_receipts+' чеков.');
                            parts.push('Выручка сверенных часов: '+e.covered_turnover+' ₽.');
                            parts.push('По правилам оплат в сверенных часах: '+['Зал','Доставка','Приложение','Киоск'].map(k=>
                                (k==='Зал'?'Касса':k)+' '+e.channels_in_covered_hours[k]).join(', ')+'.');
                            parts.push('С несколькими оплатами: '+e.overlap_in_covered_hours+
                                '. Без правила оплаты: '+e.unknown_in_covered_hours.missing_mapping+
                                '; сразу несколько каналов: '+e.unknown_in_covered_hours.multiple_channels+'.');
                        }else{
                            parts.push(r.receipt_overlap==='identity_unavailable'?'iiko не подтвердил идентификатор именно чека.':'Разбивка по уникальным чекам не подтверждена.');
                            if(r.receipt_field?.candidate_count){
                                parts.push('В каталоге iiko полей-кандидатов: '+r.receipt_field.candidate_count+
                                    '; неподтверждённых имён: '+r.receipt_field.unrecognized_names+
                                    '; без типа ID: '+r.receipt_field.not_typed_id+'; без группировки: '+r.receipt_field.not_groupable+'.');
                            }
                            if(r.order_source==='verified_coverage')parts.push('По группировке iiko без однозначного источника: '+r.source_unknown_receipts+' из '+r.hourly_receipt_total+'.');
                        }
                        if(w.state==='compared')parts.push('Обычный итог iiko: '+w.wokker_receipts+
                            '; с фильтрами веб-офиса: '+(w.web_default_receipts??'нет строк')+'. Часов с расхождением: '+w.differing_hours+'.');
                        else parts.push('Сравнение с фильтрами веб-офиса не подтверждено.');
                        parts.push('Импорт не запускался.');result.textContent=parts.join(' ');return;
                    }
                    if(fields.receipt_attribution){
                        const r=value.receipt_attribution;
                        const reason=new Map([
                            ['identity_unavailable','iiko не подтвердил доступность идентификатора именно чека'],
                            ['source_unavailable','iiko не подтвердил доступность поля «Источник заказа»'],
                            ['no_verified_hourly_total','нет подтверждённого почасового итога'],
                            ['provider_error','iiko не вернул отчёт'],
                            ['invalid_rows','строки отчёта iiko не прошли проверку'],
                            ['baseline_mismatch','итоги не сошлись с проверенным отчётом по часам или оплатам'],
                            ['time_budget','не хватило времени на запрос отчёта'],
                        ]);
                        const overlap=r.receipt_overlap==='verified'
                            ? 'Подтверждённых уникальных чеков: '+r.hourly_receipt_total+
                              '. Из них с несколькими способами оплаты: '+r.overlapping_receipts+
                              ' (повторных учётов по оплатам: '+r.repeated_payment_count+').'
                            : 'Пересечения оплат: '+(reason.get(r.receipt_overlap)||'результат не подтверждён')+'.';
                        const source=r.order_source==='verified_coverage'
                            ? 'Источник заказа: из '+r.hourly_receipt_total+' чеков без однозначного источника '+r.source_unknown_receipts+'.'
                            : 'Источник заказа: '+(reason.get(r.order_source)||'результат не подтверждён')+'.';
                        result.textContent=overlap+' '+source+' Каналы WOKKER не назначались. Данные не записывались.';
                        return;
                    }
                    if(fields.receipt_import){
                        const r=value.receipt_import, t=r.days?.[value.day];
                        const channelStatus=r.channel_checks_by_day?.[value.day];
                        const channelMeaning=new Map([
                            ['matched','суммы по оплатам и число чеков сошлись'],
                            ['partial','часть часов подтверждена, остальные не сошлись'],
                            ['payment_turnover_mismatch','не совпали группы оплат или суммы выручки по ним'],
                            ['hourly_check_mismatch','число чеков по оплатам не сошлось с общим числом чеков по часам'],
                            ['no_verified_hourly_total','нет подтверждённого общего числа чеков по часам'],
                            ['no_revenue','нет строк с продажами'],
                            ['disabled','проверка разбивки отключена'],
                            ['time_budget','не хватило времени на запрос разбивки'],
                            ['provider_error','iiko не вернул отчёт по оплатам'],
                            ['invalid_rows','iiko вернул некорректные строки отчёта по оплатам'],
                        ]);
                        const meaning={matched:'Отчёты совпали',different:'Отчёты не сошлись по часам',
                            no_revenue:'Нет выручки',fields_missing:'Не найдены поля чеков или скидок',
                            time_budget:'Первый отчёт исчерпал время запроса',
                            provider_error:'Дополнительный отчёт не ответил или вернул ошибку',
                            invalid_rows:'Дополнительный отчёт вернул неожиданные строки'};
                        result.textContent=(r.enabled?'Автоимпорт чеков включён. ':'Автоимпорт чеков выключен. ')+
                            (meaning[r.result]||'Результат не подтверждён')+'.'+
                            (t?' За сегодня: часов с выручкой '+t.revenue_hours+', часов в отчёте чеков '+t.metrics_hours+
                                ', отсутствуют '+t.missing_hours+', лишних '+t.extra_hours+
                                ', с разной выручкой '+t.different_turnover_hours+'.':'')+
                            (channelMeaning.has(channelStatus)?' Разбивка за сегодня: '+channelMeaning.get(channelStatus)+'.':'')+
                            ' Данные не записывались.';
                        return;
                    }
                    if(fields.receipt_metrics){
                        const m=value.receipt_metrics;
                        const sum=n=>n==null?'нет данных':money(Number(n));
                        const count=n=>n==null?'нет данных':formatNumber(n);
                        result.textContent='iiko за день без разбивки по оплатам: выручка '+sum(m.revenue)+
                            ', чеки '+count(m.checks)+', скидки '+sum(m.discount)+'. '+
                            'Это диагностические данные. Уникальность чеков при смешанной оплате сверяется отдельно. Импорт не запускался.';
                        return;
                    }
                    const amount=Number(value.revenue).toLocaleString('ru-RU',{style:'currency',currency:'RUB'});
                    result.textContent='Выручка iiko '+amount+'. '+(value.department_id?'ID подразделения '+value.department_id+'. ':'Точка найдена в справочнике iiko. ')+'Данные Sales не изменились.';
                    if(Array.isArray(value.rows)&&value.rows.length){
                        const table=document.createElement('table');
                        table.className='table';
                        table.createCaption().textContent=(value.restaurant_name || fields.name?.trim() || 'Ресторан')+' · '+formatDate(value.day);
                        const header=table.createTHead().insertRow();
                        for(const title of ['Час открытия','Способ оплаты iiko','Выручка']){
                            const th=document.createElement('th');th.scope='col';th.textContent=title;header.append(th);
                        }
                        const rows=table.createTBody();
                        for(const record of value.rows){
                            const row=rows.insertRow();
                            row.insertCell().textContent=String(record.hour).padStart(2,'0')+':00';
                            row.insertCell().textContent=record.payment_method;
                            row.insertCell().textContent=Number(record.revenue).toLocaleString('ru-RU',{style:'currency',currency:'RUB'});
                        }
                        breakdown.append(table);breakdown.hidden=false;
                    }
                } catch(e) {result.textContent=e.message==='unauthorized'?'Сессия завершена. Войди снова.':e.message;}
                finally {iikoCard.disabled=false;buttons.forEach(button=>button.disabled=false);}
            });
            paymentCard=document.getElementById('sales-settings-payments');
            paymentCard.addEventListener('toggle',()=>{if(paymentCard.open&&!paymentCard.dataset.loaded)loadPaymentSettings(paymentCard);});
        }
        // Date controls change just this card. iiko and mail remain interactive.
        if(paymentCard.open)await loadPaymentSettings(paymentCard);
        else delete paymentCard.dataset.loaded;
    }

    function bindTelegramDemo() {
        const card=document.getElementById('sales-settings-telegram-demo');
        if(!card)return;
        const prepare=card.querySelector('[data-telegram-prepare]'), send=card.querySelector('[data-telegram-send]'),
            link=card.querySelector('[data-telegram-link]'), note=card.querySelector('[data-telegram-status]');
        const call=(action)=>apiFetch('/api/sales/settings/telegram-demo',{method:'POST',body:JSON.stringify({action})});
        prepare.addEventListener('click',async()=>{
            prepare.disabled=true;link.hidden=send.hidden=true;link.removeAttribute('href');
            note.textContent='Проверяю бота…';
            try {
                const res=await call('prepare');
                const url=new URL(res.url);
                if(url.origin!=='https://t.me'||url.pathname.toLowerCase()!=='/wok_kerbot'||!url.searchParams.get('start'))throw new Error('Ссылка на бота не подтверждена.');
                link.href=url.href;
                link.hidden=send.hidden=false;
                note.textContent='Открой ссылку, нажми «Старт», затем вернись сюда. Ссылка действует 15 минут.';
            } catch(e) {note.textContent=e.message;} finally {prepare.disabled=false;}
        });
        send.addEventListener('click',async()=>{
            prepare.disabled=send.disabled=true;note.textContent='Проверяю личку и отправляю…';
            try {
                await call('send');link.hidden=send.hidden=true;link.removeAttribute('href');
                note.textContent='Демопост отправлен в подтверждённую личку.';
            } catch(e) {note.textContent=e.message;} finally {prepare.disabled=send.disabled=false;}
        });
    }

    function bindTelegramSchedule() {
        const panel=document.querySelector('[data-telegram-schedule]');
        if(!panel)return;
        const el=name=>panel.querySelector('[data-tg-'+name+']');
        const form=el('form'), territory=el('territory'), status=el('status');
        const controls=Array.from(panel.querySelectorAll('button,input,select'));
        let items=[], busy=false;
        const api='/api/sales/settings/telegram-schedule';
        const selected=()=>items.find(row=>row.user_id===territory.value);
        const unsaved=()=>{
            const row=selected();
            return !row || el('link').value.trim()!==(row.topic_link||'') ||
                el('slots').value.trim()!==(row.slots||[]).join(', ');
        };
        const render=()=>{
            const row=selected();
            form.hidden=!row;
            if(!row)return;
            el('link').value=row.topic_link||'';
            el('slots').value=(row.slots||[]).join(', ');
            el('summary').textContent=row.revision
                ?row.chat_title+' · тема '+row.topic_id+' · '+(row.enabled?'Рассылка включена':
                    row.test_state==='sent'?'Тест доставлен. Убедись, что он в нужной теме.':
                    row.test_state==='attempted'?'Доставка теста не подтверждена. Проверь тему перед повторным сохранением.':
                    'Рассылка выключена. Сначала проверь тему.')
                :'Расписание ещё не задано.';
            el('test').hidden=!row.revision||row.test_state!=='pending';
            el('enable').hidden=row.enabled||row.test_state!=='sent';
            el('disable').hidden=!row.enabled;
        };
        const reload=async(id)=>{
            const data=await apiFetch(api);
            items=data.territories||[];
            territory.replaceChildren(...items.map(row=>new Option(row.full_name,row.user_id)));
            if(items.some(row=>row.user_id===id))territory.value=id;
            render();
        };
        const run=async(work)=>{
            if(busy)return;
            busy=true;controls.forEach(c=>c.disabled=true);
            try {await work();}
            catch(e){status.textContent=e.message==='unauthorized'?'Сессия завершена. Войди снова.':e.message;}
            finally {busy=false;controls.forEach(c=>c.disabled=false);}
        };
        const action=(name, fields={})=>{
            const row=selected();
            if(!row)return;
            return run(async()=>{
                status.textContent='Подожди…';
                try {
                    await apiFetch(api,{method:'POST',body:JSON.stringify({action:name,territory_id:row.user_id,revision:row.revision,...fields})});
                } catch(e) {
                    if(name==='test')await reload(row.user_id);
                    throw e;
                }
                await reload(row.user_id);
                status.textContent=({save:'Сохранено. Сообщения не отправлены.',test:'Отправлен один тест, без рабочих данных.',enable:'Рассылка включена на выбранное время.',disable:'Рассылка остановлена.'})[name];
            });
        };
        territory.addEventListener('change',()=>{status.textContent='';render();});
        el('load').addEventListener('click',()=>run(async()=>{
            status.textContent='Загружаю расписание…';
            await reload(territory.value);
            status.textContent=items.length?'':'Нет активных территорий.';
            el('load').hidden=items.length>0;
        }));
        form.addEventListener('submit',e=>{
            e.preventDefault();
            if(selected()?.enabled&&!window.confirm('Сохранение изменений остановит рассылку. Продолжить?'))return;
            action('save',{link:el('link').value,slots:el('slots').value.trim().split(/[\s,;]+/)});
        });
        el('test').addEventListener('click',()=>{
            if(unsaved()){status.textContent='Сначала сохрани изменения.';return;}
            if(window.confirm('Отправить один тест без рабочих данных в сохранённую тему?'))action('test');
        });
        el('enable').addEventListener('click',()=>{
            const row=selected();
            if(unsaved()){status.textContent='Сначала сохрани изменения.';return;}
            if(row&&window.confirm('Отправлять рабочий рейтинг выбранной территории в «'+row.chat_title+'», тема '+row.topic_id+', по расписанию '+row.slots.join(', ')+' МСК?'))action('enable');
        });
        el('disable').addEventListener('click',()=>action('disable'));
    }

    async function loadPaymentSettings(card) {
        const panel=card.querySelector('#sales-settings-payments-content');
        const requestId=++state.dashboardRequest;
        const isCurrent=()=>state.view==='settings'&&requestId===state.dashboardRequest&&panel.isConnected;
        card.dataset.loaded='1';
        panel.innerHTML='<div class="loading" role="status">Загрузка способов оплаты…</div>';
        try {
            dashboardDateRange();
            const from=DOM.dateFrom.value,to=DOM.dateTo.value;
            if(!from||!to||from>to){panel.innerHTML='<p class="section-note">Выберите корректный период в фильтрах.</p>';return;}
            const res=await apiFetch('/api/sales/order-type-settings',{method:'POST',body:JSON.stringify({action:'get',date_from:from,date_to:to})});
            if(!isCurrent())return;
            const d=res.data||{}, mapping=d.mapping||{}, methods=d.methods||[], turnover=d.turnover||{}, amounts=turnover.methods||{};
            const channels=['Зал','Доставка','Не распределено','Приложение','Киоск'];
            const hall=new Set(Array.isArray(d.hall_methods)?d.hall_methods:methods.filter(m=>mapping[m]==='Зал'));
            const channelLabel=t=>t==='Зал'?'Касса':t;
            const hasAmount=m=>Object.prototype.hasOwnProperty.call(amounts,m);
            panel.innerHTML=
            '<section class="panel"><h3>Товарооборот по каналам</h3><p class="section-note">'+esc(formatDate(from)+' — '+formatDate(to))+' · Все доступные рестораны. Предварительный расчёт до сохранения.</p><div class="executive-channel-summary" id="executive-channel-summary" aria-live="polite"></div></section>'+
                '<section class="panel"><h3>Распределение способов оплаты</h3><p class="section-note">Канал продаж и зал для плана — разные настройки. Отметьте «Зал», если этот способ оплаты входит в план-факт зала. Рейтинг продаж по-прежнему берёт только кассу.</p>'+
                '<label class="executive-method-search">Поиск способа оплаты<input class="form-input" type="search" id="executive-method-search" placeholder="Например, Наличные"></label>'+
                '<div class="table-wrap"><table class="table"><thead><tr><th>Способ оплаты iiko</th><th>Товарооборот</th><th>Канал продаж</th><th>Зал для плана</th></tr></thead><tbody>'+
                methods.map(m=>'<tr data-payment-row><td>'+esc(m)+'</td><td class="executive-amount">'+(hasAmount(m)?money(amounts[m]):'—')+'</td><td><select class="form-input order-type-select" data-method="'+esc(m)+'" '+(d.can_edit?'':'disabled')+'>'+
                    channels.map(t=>'<option value="'+t+'" '+((mapping[m]||'Не распределено')===t?'selected':'')+'>'+channelLabel(t)+'</option>').join('')+'</select></td><td><input type="checkbox" class="order-hall-check" aria-label="Включить в зал: '+esc(m)+'" data-method="'+esc(m)+'" '+(hall.has(m)?'checked ':'')+(d.can_edit?'':'disabled')+'></td></tr>').join('')+
                (turnover.unidentified_sales?'<tr><td>Способ оплаты не указан</td><td class="executive-amount">'+money(turnover.unidentified_sales)+'</td><td>Не распределено</td><td>—</td></tr>':'')+
                '</tbody></table></div>'+(!d.hall_configured?'<p class="section-note">Состав зала ещё не задан. Пока план-факт зала использует прежний расчёт по кассе.</p>':'')+(d.can_edit?'<button class="btn btn-primary" id="save-order-types">Сохранить настройки</button>':'<p class="section-note">Редактирование доступно администратору сети.</p>')+'</section>';
            const selects=Array.from(panel.querySelectorAll('.order-type-select'));
            const hallChecks=Array.from(panel.querySelectorAll('.order-hall-check'));
            const controls=[...selects,...hallChecks];
            const preview=()=>{
                const totals=Object.fromEntries(channels.map(c=>[c,0]));
                totals['Не распределено']=Number(turnover.unidentified_sales||0);
                selects.forEach(select=>{if(hasAmount(select.dataset.method))totals[select.value]+=Number(amounts[select.dataset.method]);});
                const selectedHall=hallChecks.filter(c=>c.checked&&hasAmount(c.dataset.method));
                const hallTotal=selectedHall.reduce((sum,c)=>sum+Number(amounts[c.dataset.method]),0);
                document.getElementById('executive-channel-summary').innerHTML=channels.map(c=>'<div class="executive-channel-tile"><span>'+channelLabel(c)+'</span><strong>'+(turnover.has_data?money(totals[c]):'—')+'</strong></div>').join('')+
                    '<div class="executive-channel-tile"><span>Зал для плана</span><strong>'+(selectedHall.length?money(hallTotal):'—')+'</strong></div>';
            };
            preview();
            controls.forEach(control=>control.addEventListener('change',preview));
            document.getElementById('executive-method-search').addEventListener('input',e=>{
                const term=e.target.value.toLocaleLowerCase('ru').trim();
                panel.querySelectorAll('[data-payment-row]').forEach(row=>{row.hidden=!row.cells[0].textContent.toLocaleLowerCase('ru').includes(term);});
            });
            if(d.can_edit)document.getElementById('save-order-types').addEventListener('click',async()=>{
                const updated=Object.fromEntries(selects.map(select=>[select.dataset.method,select.value]));
                const btn=document.getElementById('save-order-types');btn.disabled=true;
                const hallMethods=hallChecks.filter(c=>c.checked).map(c=>c.dataset.method);
                controls.forEach(control=>control.disabled=true);
                try{
                    await apiFetch('/api/sales/order-type-settings',{method:'POST',body:JSON.stringify({action:'save',mapping:updated,hall_methods:hallMethods})});
                    state.dashboardData=null;
                    showToast('Настройки типов заказа сохранены');
                    if(isCurrent())await loadPaymentSettings(card);
                }catch(e){showToast('Ошибка сохранения: '+e.message,'error');}
                finally{btn.disabled=false;controls.forEach(control=>control.disabled=false);}
            });
        }catch(e){
            if(!isCurrent())return;
            panel.innerHTML='<p class="section-note" role="status">Не удалось загрузить способы оплаты.</p>'+
                '<button type="button" class="btn btn-secondary">Повторить загрузку</button>';
            panel.querySelector('button').onclick=()=>loadPaymentSettings(card);
        }
    }

    function bindRatingProductSettings() {
        const card=document.getElementById('sales-settings-rating-products');
        if(!card)return;
        const buttons=[...card.querySelectorAll('[data-product-category]')], status=card.querySelector('[data-product-status]'),
            retry=card.querySelector('[data-product-retry]'), form=card.querySelector('form'), search=form.querySelector('[data-product-search]'),
            selectedOnly=form.querySelector('[data-product-selected]'), list=form.querySelector('[data-product-items]'),
            count=form.querySelector('[data-product-count]'), more=form.querySelector('[data-product-more]'), save=form.querySelector('[type=submit]');
        const base='/api/sales/settings/rating-products', drafts=new Map();
        let catalogue=null, category=null, busy=false, limit=30;
        const kinds={DISH:'Блюдо',MODIFIER:'Модификатор',GOODS:'Товар',PREPARED:'Полуфабрикат',SERVICE:'Услуга'};
        const normalize=value=>value.trim().toLocaleLowerCase('ru').replaceAll('ё','е');
        const setBusy=value=>{busy=value;for(const b of [...buttons,retry,search,selectedOnly,more])b.disabled=value;save.disabled=true;};
        const refreshCount=()=>{
            const draft=drafts.get(category);
            count.textContent='Выбрано: '+draft.selection.size+' из 300';
            save.disabled=busy||(draft.selection.size===draft.initial.size&&[...draft.selection].every(id=>draft.initial.has(id)));
        };
        function draw() {
            const draft=drafts.get(category), items=[...catalogue.values()];
            for(const id of draft.selection) if(!catalogue.has(id))
                items.unshift({id,name:'Недоступная позиция',code:id.slice(0,8),kind:''});
            const query=normalize(search.value);
            const filtered=items.filter(p=>(!selectedOnly.checked||draft.selection.has(p.id))&&
                (!query||normalize(p.name).includes(query)||normalize(p.code).includes(query)));
            const nodes=filtered.slice(0,limit).map(p=>{
                const label=document.createElement('label'), box=document.createElement('input'), name=document.createElement('span');
                label.className='rating-product-check';box.type='checkbox';box.dataset.productId=p.id;
                box.checked=draft.selection.has(p.id);
                name.textContent=p.name;
                const meta=document.createElement('small');meta.textContent=[p.code,kinds[p.kind]].filter(Boolean).join(' · ');
                name.append(meta);label.append(box,name);return label;
            });
            if(!nodes.length){const empty=document.createElement('p');empty.className='section-note';empty.textContent='Товары не найдены.';nodes.push(empty);}
            list.replaceChildren(...nodes);more.hidden=filtered.length<=limit;refreshCount();
        }
        async function open(key,reload=false) {
            if(busy)return;
            category=key;
            for(const button of buttons)button.setAttribute('aria-pressed',String(button.dataset.productCategory===key));
            form.hidden=true;retry.hidden=true;search.value='';selectedOnly.checked=false;limit=30;
            setBusy(true);status.textContent='Загружаю товары…';
            try{
                if(!catalogue){
                    const data=await apiFetch(base+'/catalogue',{method:'GET'});
                    catalogue=new Map(data.items.map(p=>[p.id,p]));
                }
                if(reload||!drafts.has(key)){
                    const data=await apiFetch(base+'/'+key,{method:'GET'});
                    drafts.set(key,{revision:data.revision,initial:new Set(data.product_ids),selection:new Set(data.product_ids)});
                }
                if(card.isConnected){form.hidden=false;status.textContent='';draw();}
            }catch(err){
                if(card.isConnected){status.textContent=err.message;retry.hidden=false;}
            }finally{setBusy(false);if(!form.hidden)refreshCount();}
        }
        for(const button of buttons)button.addEventListener('click',()=>open(button.dataset.productCategory));
        retry.addEventListener('click',()=>open(category,true));
        for(const control of [search,selectedOnly])control.addEventListener('input',()=>{limit=30;draw();});
        more.addEventListener('click',()=>{limit+=30;draw();});
        list.addEventListener('change',e=>{
            const box=e.target,id=box.dataset.productId;if(!id)return;
            const draft=drafts.get(category);
            if(busy){box.checked=draft.selection.has(id);return;}
            if(box.checked&&draft.selection.size>=300){box.checked=false;status.textContent='Можно выбрать не больше 300 позиций.';return;}
            if(box.checked)draft.selection.add(id);else draft.selection.delete(id);
            if(selectedOnly.checked&&!box.checked)box.closest('label').remove();
            refreshCount();status.textContent='';
        });
        form.addEventListener('submit',async e=>{
            e.preventDefault();if(busy||save.disabled)return;
            const key=category,draft=drafts.get(key);
            setBusy(true);retry.hidden=true;list.querySelectorAll('input').forEach(box=>box.disabled=true);status.textContent='Сохраняю товары…';
            try{
                const data=await apiFetch(base+'/'+key,{method:'PUT',body:JSON.stringify({revision:draft.revision,product_ids:[...draft.selection]})});
                drafts.set(key,{revision:data.revision,initial:new Set(data.product_ids),selection:new Set(data.product_ids)});
                if(card.isConnected){draw();status.textContent='Товары сохранены.';}
            }catch(err){
                if(card.isConnected){status.textContent=err.message;retry.hidden=false;}
            }finally{
                setBusy(false);list.querySelectorAll('input').forEach(box=>box.disabled=false);refreshCount();
            }
        });
    }

    function bindRatingGoalSettings(fields) {
        const card=document.getElementById('sales-settings-rating-goals');
        if(!card)return;
        const form=card.querySelector('form'), status=card.querySelector('[role="status"]'),
            retry=card.querySelector('[data-rating-retry]'), submit=form.querySelector('button'),
            url='/api/sales/settings/rating-goals', inputs=fields.map(([key])=>form.elements.namedItem(key));
        let snapshot=null, busy=false;
        const paint=data=>{
            if(data?.ok!==true||typeof data.day!=='string'||!Number.isInteger(data.revision)||!data.goals)
                throw new Error('В ответе нет настроек целей.');
            snapshot=data;
            for(const input of inputs)input.value=data.goals[input.name]??'';
            form.hidden=false;
        };
        const load=async()=>{
            if(busy)return;
            busy=true;retry.hidden=true;form.hidden=true;snapshot=null;
            status.textContent='Загружаю цели…';
            try{const data=await apiFetch(url,{method:'GET'});if(card.isConnected){paint(data);status.textContent='';}}
            catch(err){if(card.isConnected){status.textContent='Не удалось загрузить цели.';retry.hidden=false;}}
            finally{busy=false;}
        };
        card.addEventListener('toggle',()=>{if(card.open&&!snapshot)load();});
        retry.addEventListener('click',load);
        form.addEventListener('submit',async e=>{
            e.preventDefault();
            if(busy||!snapshot||!form.reportValidity())return;
            const goals=Object.fromEntries(inputs.map(input=>[input.name,input.value===''?null:Number(input.value)]));
            busy=true;submit.disabled=true;inputs.forEach(input=>input.disabled=true);
            retry.hidden=true;status.textContent='Сохраняю цели…';
            try{
                const data=await apiFetch(url,{method:'PUT',body:JSON.stringify({goals,day:snapshot.day,revision:snapshot.revision})});
                if(card.isConnected){paint(data);status.textContent='Цели сохранены.';}
            }catch(err){
                if(card.isConnected){status.textContent=err.message==='unauthorized'?'Сессия завершена. Войди снова.':err.message;retry.hidden=false;}
            }finally{busy=false;submit.disabled=false;inputs.forEach(input=>input.disabled=false);}
        });
    }

    function bindDailyReportSettings() {
        const card=document.getElementById('sales-settings-daily-report');
        if(!card)return;
        const form=card.querySelector('form'), recipients=form.querySelector('textarea');
        const button=form.querySelector('button'), status=card.querySelector('#sales-daily-report-status');
        const retry=card.querySelector('#sales-daily-report-retry'), delivery=card.querySelector('#sales-daily-report-delivery');
        let busy=false, loaded=false;
        const url='/api/sales/settings/daily-report';
        const show=data=>{
            if(!Array.isArray(data.recipients))throw new Error('Сервер не вернул список получателей.');
            recipients.value=data.recipients.join('\n');
            const schedule=data.schedule==='10:00'&&data.timezone==='Europe/Moscow'?'10:00 МСК':'настроенное время';
            delivery.textContent=data.delivery_enabled===true?'Рассылка включена: '+schedule+'.':'Рассылка выключена. Сохранение получателей не отправляет письма.';
            loaded=true;
            form.hidden=false;
        };
        const load=async()=>{
            if(busy||loaded)return;
            busy=true;retry.hidden=true;status.textContent='Загружаю список получателей…';
            try{show(await apiFetch(url,{method:'GET'}));status.textContent='';}
            catch{status.textContent='Не удалось загрузить получателей.';retry.hidden=false;}
            finally{busy=false;}
        };
        card.addEventListener('toggle',()=>{if(card.open)load();});
        retry.addEventListener('click',load);
        form.addEventListener('submit',async(event)=>{
            event.preventDefault();
            if(busy||!loaded)return;
            const entries=recipients.value.split(/\r?\n/).map(line=>line.trim()).filter(Boolean);
            if(entries.length>20){status.textContent='Можно указать не больше 20 получателей.';return;}
            busy=true;button.disabled=true;recipients.disabled=true;status.textContent='Сохраняю список…';
            try{
                show(await apiFetch(url,{method:'PUT',body:JSON.stringify({recipients:entries})}));
                status.textContent='Получатели сохранены. Письмо не отправлено.';
            }catch(e){status.textContent=e.message==='unauthorized'?'Сессия завершена. Войди снова.':'Не удалось сохранить: '+e.message;}
            finally{busy=false;button.disabled=false;recipients.disabled=false;}
        });
    }

    let ratingBoardTimer;
    const ratingSelection={category:'topping',period:'yesterday',restaurant:'',descending:true};
    function renderRatingBoard(){
        const categories=[['starters','Закуски'],['extras','Допы'],['topping','Топпинг'],['lemonades','Лимонады']];
        const moscow=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'});
        const relative=(days)=>moscow.format(new Date(Date.now()+days*86400e3));
        DOM.content.innerHTML='<section class="sales-rating-board">'+
            '<div class="rating-board-filters"><select class="form-input" aria-label="Период" data-rating-period>'+
            '<option value="today">Сегодня</option><option value="yesterday">Вчера</option><option value="week">7 дней</option>'+
            '<option value="month">30 дней</option><option value="custom">Свои даты</option></select>'+
            '<select class="form-input" aria-label="Ресторан" data-rating-restaurant></select>'+
            '<div class="rating-board-dates" hidden><label>С даты <input class="form-input" type="date" data-rating-from></label>'+
            '<label>По дату <input class="form-input" type="date" data-rating-to></label></div></div>'+
            '<div class="rating-board-categories" role="group" aria-label="Категории">'+categories.map(([key,label])=>
                '<button type="button" data-rating-category="'+key+'" aria-pressed="false">'+label+'</button>').join('')+'</div>'+
            '<div class="rating-board-goal"><div><strong>Цель на ресторан</strong><small>Одна на все рестораны</small></div>'+
                '<output data-rating-goal aria-label="Цель на ресторан в штуках">—</output></div>'+
            '<div class="rating-board-sheet"><table><thead><tr><th scope="col">Ресторан</th><th scope="col" aria-sort="descending">'+
            '<button type="button" data-rating-sort>Продано <span aria-hidden="true">↓</span></button></th></tr></thead>'+
            '<tbody data-rating-rows></tbody></table><p class="section-note" data-rating-status role="status"></p></div></section>';
        const el=DOM.content.querySelector('.sales-rating-board'), find=name=>el.querySelector('[data-rating-'+name+']'),
            period=find('period'), restaurant=find('restaurant'), from=find('from'), to=find('to'), rows=find('rows'),
            goal=find('goal'), status=find('status'), sort=find('sort'), dates=el.querySelector('.rating-board-dates');
        const buttons=[...el.querySelectorAll('[data-rating-category]')];
        restaurant.replaceChildren(new Option('Все рестораны',''),...(state.activeRestaurants||[]).map(r=>new Option(r.name,r.key)));
        if([...restaurant.options].some(o=>o.value===ratingSelection.restaurant))restaurant.value=ratingSelection.restaurant;
        else ratingSelection.restaurant='';
        period.value=ratingSelection.period;
        from.min=to.min=relative(-29);from.max=to.max=relative(0);
        from.value=ratingSelection.start||relative(-1);to.value=ratingSelection.end||relative(-1);
        let seq=0, snapshot=null;
        const isCurrent=n=>n===seq&&el.isConnected&&state.view==='ratings';
        const paint=()=>{
            if(!snapshot)return;
            const n=snapshot.period_goal;
            goal.textContent=n==null?'—':formatNumber(n)+' шт.';
            goal.title=n==null?'Цель за выбранный период не задана':'';
            const asc=!ratingSelection.descending;
            sort.lastElementChild.textContent=asc?'↑':'↓';
            sort.parentElement.setAttribute('aria-sort',asc?'ascending':'descending');
            const sorted=[...snapshot.rows].sort((a,b)=>{
                if(a.quantity==null || b.quantity==null){
                    if(a.quantity!==b.quantity)return a.quantity==null?1:-1;
                }else if(a.quantity!==b.quantity)return asc?a.quantity-b.quantity:b.quantity-a.quantity;
                return a.name.localeCompare(b.name,'ru');
            });
            rows.replaceChildren(...sorted.map(row=>{
                const tr=document.createElement('tr'), header=document.createElement('th'), td=document.createElement('td');
                header.scope='row';header.textContent=row.name;
                if(row.quantity==null){
                    td.classList.add('rating-missing');
                    if(Number.isInteger(row.last_known_quantity)){
                        const date=new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}).format(new Date(row.stale_since));
                        td.textContent=formatNumber(row.last_known_quantity)+' шт. · данные от '+date+' МСК'+(row.partial?' · неполные данные':'');
                    }else if(Number.isInteger(row.confirmed_quantity)){
                        td.textContent=formatNumber(row.confirmed_quantity)+' шт. · неполные данные';
                    }else td.textContent='Нет данных';
                }else{
                    const value=document.createElement('strong'), unit=document.createElement('small');
                    if(Number.isInteger(n)&&n>0){
                        const progress=row.quantity/n;
                        value.className='rating-quantity-'+(progress>=1?'green':progress>=.82?'olive':progress>=.60?'gold':progress>=.4?'orange':'red');
                    }
                    value.textContent=formatNumber(row.quantity);unit.textContent=' шт.';td.append(value,unit);
                }
                tr.append(header,td);return tr;
            }));
            status.textContent=!snapshot.configured?'Товары категории или кассовый канал ещё не настроены.':
                !sorted.length?'Нет доступных ресторанов.':
                sorted.some(r=>r.quantity==null)?'Данные за выбранный период ещё не полные. Рейтинг обновляется автоматически.':'';
        };
        async function load(silent=false){
            clearTimeout(ratingBoardTimer);
            const id=++seq,preset=period.value;
            ratingSelection.period=preset;ratingSelection.restaurant=restaurant.value;
            dates.hidden=preset!=='custom';
            let first,last=relative(0);
            if(preset==='today')first=last;
            else if(preset==='yesterday')first=last=relative(-1);
            else if(preset==='week')first=relative(-6);
            else if(preset==='month')first=relative(-29);
            else{first=from.value;last=to.value;ratingSelection.start=first;ratingSelection.end=last;}
            if(!silent){snapshot=null;rows.replaceChildren();goal.textContent='—';}
            if(!first||!last||first>last||first<from.min||last>to.max){
                status.textContent='Выбери корректные даты в пределах последних 30 дней.';return;
            }
            if(!silent)status.textContent='Загружаю рейтинг…';
            try{
                const r=await apiFetch('/api/sales/rating',{method:'POST',body:JSON.stringify({
                    category:ratingSelection.category,date_from:first,date_to:last,restaurant_keys:restaurant.value?[restaurant.value]:[]
                })});
                if(!isCurrent(id))return;
                snapshot=r;paint();
            }catch(err){
                if(isCurrent(id))status.textContent=snapshot?'Не удалось обновить рейтинг. Показаны последние данные.':err.message;
            }finally{
                if(isCurrent(id))ratingBoardTimer=setTimeout(()=>{if(isCurrent(id))load(true);},60000);
            }
        }
        const paintCategory=()=>buttons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.ratingCategory===ratingSelection.category)));
        for(const b of buttons)b.addEventListener('click',()=>{ratingSelection.category=b.dataset.ratingCategory;paintCategory();load();});
        for(const control of [period,restaurant,from,to])control.addEventListener('change',()=>load());
        sort.addEventListener('click',()=>{ratingSelection.descending=!ratingSelection.descending;paint();});
        paintCategory();load();
    }


    async function loadProducts() {
        const requestId=++state.productsRequest;
        try {
            const result=await apiFetch('/api/sales/products',{method:'POST',body:JSON.stringify({restaurant_key:singleRestaurantKey(),period:DOM.periodSelect.value})});
            if(requestId!==state.productsRequest||state.view!=='products')return;
            const data=result.data||{}, products=data.products||[], categories=data.categories||[];
            const row=(r,i)=>'<tr><td>'+(i+1)+'</td><td><strong>'+esc(r.name)+'</strong></td><td>'+esc(r.category||'—')+'</td><td>'+formatNumber(r.quantity)+'</td><td>'+money(r.sales)+'</td><td>'+money(r.profit)+'</td></tr>';
            const categoryRow=(r,i)=>'<tr><td>'+(i+1)+'</td><td><strong>'+esc(r.name)+'</strong></td><td>'+formatNumber(r.quantity)+'</td><td>'+money(r.sales)+'</td><td>'+money(r.profit)+'</td></tr>';
            DOM.content.innerHTML='<div class="intro"><div><h2>Продажи по товарам</h2><p>Топ-100 товаров и топ-50 категорий по выручке за выбранный период.</p></div></div>'+
                '<section class="table-wrap"><div class="table-title">Рейтинг товаров</div><table class="table"><thead><tr><th>№</th><th>Товар</th><th>Категория</th><th>Количество</th><th>Выручка</th><th>Прибыль по отчёту</th></tr></thead><tbody>'+(products.map(row).join('')||'<tr><td colspan="6" class="text-center">Товарных данных нет. Загрузите отчёт с названиями товаров.</td></tr>')+'</tbody></table></section>'+
                '<section class="table-wrap"><div class="table-title">Категории</div><table class="table"><thead><tr><th>№</th><th>Категория</th><th>Количество</th><th>Выручка</th><th>Прибыль по отчёту</th></tr></thead><tbody>'+(categories.map(categoryRow).join('')||'<tr><td colspan="5" class="text-center">Нет категорий</td></tr>')+'</tbody></table></section>';
        }catch(e){if(requestId===state.productsRequest&&state.view==='products')DOM.content.innerHTML='<section class="panel"><div class="empty-state"><strong>Не удалось загрузить товары</strong>'+esc(e.message)+'</div><button class="btn btn-secondary" id="retry-products">Повторить</button></section>',document.getElementById('retry-products').addEventListener('click',loadProducts);}
    }

    async function loadInlineRecords(page=1) {
        if(state.view!=='records')return;
        state.detailPage=page;
        const requestId=++state.recordsRequest;
        const target=document.getElementById('inline-results');
        target.innerHTML='<div class="loading">Загрузка…</div>';
        try{
            const res=await apiFetch('/api/sales/records',{method:'POST',body:JSON.stringify({
                restaurant_key:singleRestaurantKey(),page,limit:50,
                product_name:document.getElementById('inline-product').value.trim()||null,
                category:document.getElementById('inline-category').value.trim()||null,
                date_from:document.getElementById('inline-from').value||null,
                date_to:document.getElementById('inline-to').value||null
            })});
            if(state.view!=='records'||requestId!==state.recordsRequest)return;
            const d=res.data||{}, rows=d.records||[];
            target.innerHTML='<div class="table-wrap"><table class="table"><thead><tr><th>Дата</th><th>Ресторан</th><th>Товар</th><th>Категория</th><th>Количество</th><th>Выручка</th><th>Прибыль</th></tr></thead><tbody>'+
                (rows.map(r=>'<tr><td>'+formatDate(r.sale_date)+'</td><td>'+esc(r.restaurant_name||r.restaurant_key)+'</td><td>'+esc(r.product_name||'—')+'</td><td>'+esc(r.category||'—')+'</td><td>'+(r.quantity==null?'—':formatNumber(r.quantity))+'</td><td>'+money(r.total_amount)+'</td><td>'+money(r.profit_amount)+'</td></tr>').join('')||'<tr><td colspan="7" class="text-center">По выбранным фильтрам записей нет</td></tr>')+'</tbody></table></div>';
            const pager=document.getElementById('inline-pagination');pager.replaceChildren();
            const info=document.createElement('span');info.textContent='Записей: '+formatNumber(d.total||0)+' · Страница '+page+' из '+(d.pages||1);pager.appendChild(info);
            if(page>1){const prev=document.createElement('button');prev.className='btn btn-secondary';prev.textContent='← Назад';prev.addEventListener('click',()=>loadInlineRecords(page-1));pager.appendChild(prev);}
            if(page<(d.pages||1)){const next=document.createElement('button');next.className='btn btn-secondary';next.textContent='Далее →';next.addEventListener('click',()=>loadInlineRecords(page+1));pager.appendChild(next);}
        }catch(e){if(state.view==='records'&&requestId===state.recordsRequest)target.innerHTML='<div class="empty-state"><strong>Ошибка загрузки</strong>'+esc(e.message)+'</div>';}
    }

    // One observer per dashboard; release it when leaving or replacing the chart.
    let executiveChartCleanup=null;
    function executiveChartWindow(chart){
        if(chart.granularity!=='hour'||!Number.isInteger(chart.cutoff_hour))return chart;
        const points=(chart.points||[]).filter(p=>{const h=Number(String(p.label).split(':')[0]);return Number.isInteger(h)&&h<chart.cutoff_hour;});
        const first=points.findIndex(p=>p.has_data===true||p.previous_has_data===true);
        return {...chart,points:first<0?points:points.slice(first)};
    }
    function executiveChartData(chart,mode,metric='sales'){
        if(metric!=='sales'){chart={...chart,metric,points:(chart.points||[]).map(p=>({...p,total:p[metric]??null,hall:null,delivery:null,previous:{total:p.previous?.[metric]??null,hall:null,delivery:null}}))};}
        if(mode!=='cumulative')return chart;
        const keys=['total','hall','delivery','app','kiosk'];
        const current=Object.fromEntries(keys.map(k=>[k,0])),previous={...current};
        const accumulate=(source,present,totals)=>{
            const result={};
            for(const k of keys){
                const n=source?.[k];
                if(present===false||n==null||!Number.isFinite(Number(n)))result[k]=null;
                else{totals[k]+=Number(n);result[k]=totals[k];}
            }
            return result;
        };
        return {...chart,points:(chart.points||[]).map(p=>({...p,...accumulate(p,p.has_data,current),previous:accumulate(p.previous,p.previous_has_data,previous)}))};
    }

    function bindExecutiveChart(chart,controls,draw,getChart=()=>chart){
        executiveChartCleanup?.();
        const canvas=document.getElementById('sales-turnover-chart'),tooltip=document.getElementById('executive-chart-tooltip'),reading=document.getElementById('executive-chart-reading');
        if(!canvas||!tooltip||!reading)return;
        const parent=canvas.parentElement;
        const guide=document.createElement('span');
        guide.className='v47-chart-guide';guide.hidden=true;guide.setAttribute('aria-hidden','true');
        canvas.after(guide);
        let active=-1,frame=0;
        const names={total:'Общий ТО',hall:'Касса',delivery:'Доставка',app:'Приложение',kiosk:'Киоск'};
        const selected=()=>controls.filter(c=>c.checked&&!c.disabled).map(c=>c.dataset.salesChartSeries);
        const clear=()=>{active=-1;tooltip.hidden=true;guide.hidden=true;const pts=getChart().points||[];const last=pts.findLastIndex(p=>p.has_data!==false&&p.total!=null||p.previous_has_data!==false&&p.previous?.total!=null);if(last>=0){inspect(last,false);active=-1;}else reading.textContent='Нет данных за выбранный период.';};
        const inspect=(index,showTooltip=true)=>{
            const points=getChart().points||[];
            if(!points.length){clear();return;}
            active=Math.max(0,Math.min(index,points.length-1));
            const point=points[active],keys=selected(),lines=[],tipRows=[];
            const metric=getChart().metric||'sales';
            const format=(source,key,available)=>available===false||source?.[key]==null?'Нет данных':metric==='checks'?formatNumber(source[key]):money(source[key]);
            const shown=keys.filter(k=>Object.hasOwn(names,k)),field=shown[0]||'total';
            const current=point.has_data===false?null:point[field],prior=point.previous_has_data===false?null:point.previous?.[field];
            const delta=current!=null&&prior!=null?current-prior:null,change=delta!=null&&prior>0?100*delta/prior:null;
            const fmt=v=>v==null?'—':metric==='checks'?formatNumber(v):money(v);
            const signed=v=>(v>0?'+':'')+fmt(v);
            const changeLabel=change==null?'':new Intl.NumberFormat('ru-RU',{style:'percent',maximumFractionDigits:1,signDisplay:'exceptZero'}).format(change/100);
            shown.forEach(k=>{
                const label=k==='total'&&metric!=='sales'?(metric==='checks'?'Чеки':'Скидки'):names[k];
                const currentValue=format(point,k,point.has_data);
                lines.push(label+': '+currentValue);
                tipRows.push({kind:'current',label:shown.length===1?'Этот период':label,value:currentValue});
                if(k===field||keys.includes('previous')){
                    const previousValue=format(point.previous,k,point.previous_has_data);
                    lines.push('Сравнение · '+label+': '+previousValue);
                    tipRows.push({kind:'prior',label:shown.length===1?'Период сравнения':'Сравнение · '+label,value:previousValue});
                }
            });
            if(delta!=null&&shown.length){
                const value=signed(delta)+(changeLabel?' ('+changeLabel+')':'');
                lines.push('Разница: '+value);
                tipRows.push({kind:delta>0?'gain':delta<0?'loss':'delta',label:'Разница',value});
            }
            if(!lines.length){active=-1;tooltip.hidden=true;guide.hidden=true;reading.textContent='Выберите показатель графика.';return;}
            const label=String(point.label||'');
            tooltip.replaceChildren();
            const title=document.createElement('strong');
            title.textContent=getChart().granularity==='day'&&/^\d{4}-\d{2}-\d{2}$/.test(label)?formatDate(label):label;
            tooltip.append(title);
            tipRows.forEach(row=>{
                const el=document.createElement('div'), tag=document.createElement('span'), value=document.createElement('b');
                el.className='v47-chart-tip-row';el.dataset.tipKind=row.kind;
                tag.textContent=row.label;value.textContent=row.value;el.append(tag,value);tooltip.append(el);
            });
            tooltip.hidden=!showTooltip;guide.hidden=!showTooltip;
            const width=parent.clientWidth,plot=Math.max(1,width-85);
            const x=65+(points.length===1?plot/2:plot*active/(points.length-1));
            guide.style.left=x+'px';
            const tipWidth=tooltip.offsetWidth;
            const side=x+12+tipWidth<=width?x+12:x-12-tipWidth;
            tooltip.style.left=Math.max(0,Math.min(side,width-tipWidth))+'px';
            reading.replaceChildren();[[label+' · текущий',fmt(current)],[label+' · база',fmt(prior)],['Разница',delta==null?'—':(delta>0?'+':'')+fmt(delta)],['Динамика',changeLabel||'—']].forEach(([name,value],i)=>{const div=document.createElement('div'),small=document.createElement('small'),strong=document.createElement('strong');small.textContent=name;strong.textContent=value;if(i>1&&delta!=null)strong.className=delta>0?'positive':delta<0?'negative':'';div.append(small,strong);reading.append(div);});
            const accessible=document.createElement('span');accessible.className='v47-sr-only';accessible.textContent=label+' · '+lines.join(' · ');reading.append(accessible);
        };
        const position=e=>{const points=getChart().points||[];const rect=canvas.getBoundingClientRect();const plot=Math.max(1,rect.width-85);inspect(Math.round((e.clientX-rect.left-65)/plot*(points.length-1)));};
        const key=e=>{const points=getChart().points||[];if(!['ArrowLeft','ArrowRight','Home','End','Escape'].includes(e.key))return;e.preventDefault();if(e.key==='Escape'){clear();return;}inspect(e.key==='Home'?0:e.key==='End'?points.length-1:active<0?0:active+(e.key==='ArrowRight'?1:-1));};
        const redraw=()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>{if(!canvas.isConnected){executiveChartCleanup?.();return;}draw();if(active>=0)inspect(active);else clear();});};
        canvas.addEventListener('pointermove',position);canvas.addEventListener('pointerdown',position);canvas.addEventListener('pointerleave',clear);canvas.addEventListener('keydown',key);canvas.addEventListener('blur',clear);
        controls.forEach(c=>c.addEventListener('change',redraw));
        const observer=new ResizeObserver(redraw);observer.observe(parent);clear();
        executiveChartCleanup=()=>{observer.disconnect();cancelAnimationFrame(frame);controls.forEach(c=>c.removeEventListener('change',redraw));executiveChartCleanup=null;};
    }

    function renderTurnoverChart(chart, selected, mode='interval') {
        const canvas=document.getElementById('sales-turnover-chart');
        if(!canvas)return;
        const points=chart.points||[], parent=canvas.parentElement;
        const bounds=parent.getBoundingClientRect();
        if(!bounds.width||!bounds.height)return;
        const ratio=window.devicePixelRatio||1, W=bounds.width, H=bounds.height;
        canvas.width=Math.round(W*ratio);canvas.height=Math.round(H*ratio);
        canvas.style.width=W+'px';canvas.style.height=H+'px';
        const ctx=canvas.getContext('2d');ctx.scale(ratio,ratio);
        const series={
            total:{color:'#c92c35',value:p=>Number(p.total||0)},
            hall:{color:'#2563eb',value:p=>Number(p.hall||0)},
            delivery:{color:'#0d9488',value:p=>Number(p.delivery||0)},
            app:{color:'#148051',value:p=>Number(p.app||0)},
            kiosk:{color:'#8260ad',value:p=>Number(p.kiosk||0)},
        };
        const channels=selected.filter(key=>Object.prototype.hasOwnProperty.call(series,key));
        const visible=[...channels];
        if(selected.includes('previous')&&chart.previous_has_data){
            channels.forEach(key=>{
                const priorKey='previous_'+key;
                series[priorKey]={color:key==='total'?'#536f90':series[key].color,value:p=>Number((p.previous||{})[key]||0),previous:true};
                visible.push(priorKey);
            });
        }
        const hasData=(p,key)=>{const prior=series[key].previous;const field=prior?key.slice(9):key;const source=prior?p.previous:p;return (prior?p.previous_has_data:p.has_data)!==false&&source?.[field]!=null&&Number.isFinite(Number(source[field]));};
        const pad={left:65,right:20,top:20,bottom:44}, width=Math.max(1,W-pad.left-pad.right), height=Math.max(1,H-pad.top-pad.bottom);
        const amounts=points.flatMap(p=>visible.filter(key=>hasData(p,key)).map(key=>series[key].value(p)));
        const min=Math.min(0,...amounts),max=Math.max(1,...amounts)*1.12,range=max-min;
        ctx.clearRect(0,0,W,H);ctx.font='11px sans-serif';
        for(let i=0;i<=4;i++){
            const y=pad.top+height*i/4;
            ctx.strokeStyle='#e1e7ef';ctx.setLineDash([3,4]);ctx.beginPath();ctx.moveTo(pad.left,y);ctx.lineTo(W-pad.right,y);ctx.stroke();ctx.setLineDash([]);
            ctx.fillStyle='#6b7280';ctx.textAlign='right';const v=max-range*i/4;ctx.fillText(Math.abs(v)>=1e6?(v/1e6).toFixed(1)+' млн':Math.abs(v)>=1000?(v/1000).toFixed(Math.abs(v)<10000?1:0)+' тыс.':formatNumber(v),pad.left-8,y+4);
        }
        visible.forEach((key,seriesIndex)=>{
            const item=series[key];ctx.strokeStyle=item.color;ctx.lineWidth=2.5;
            if(mode==='interval'){const bw=Math.max(1,Math.min(18,width/Math.max(1,points.length)/Math.max(1,visible.length+1))),zero=pad.top+height*max/range;ctx.fillStyle=item.color;points.forEach((p,i)=>{if(!hasData(p,key))return;const x=pad.left+(points.length===1?width/2:width*i/(points.length-1))+(seriesIndex-(visible.length-1)/2)*bw,y=pad.top+height*(max-item.value(p))/range;ctx.fillRect(x-bw/2,Math.min(y,zero),bw-0.5,Math.abs(zero-y));});return;}
            if(key==='total'&&mode==='cumulative'){const gradient=ctx.createLinearGradient(0,pad.top,0,pad.top+height);gradient.addColorStop(0,'#c9253524');gradient.addColorStop(1,'#c9253500');let segment=[];const fill=()=>{if(segment.length<2){segment=[];return;}ctx.beginPath();segment.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));const zero=pad.top+height*max/range;ctx.lineTo(segment.at(-1)[0],zero);ctx.lineTo(segment[0][0],zero);ctx.closePath();ctx.fillStyle=gradient;ctx.fill();segment=[];};points.forEach((p,i)=>{if(!hasData(p,key)){fill();return;}segment.push([pad.left+(points.length===1?width/2:width*i/(points.length-1)),pad.top+height*(max-item.value(p))/range]);});fill();}
            ctx.setLineDash(item.previous?[6,4]:[]);
            ctx.beginPath();let drawing=false;
            points.forEach((p,i)=>{
                if(!hasData(p,key)){drawing=false;return;}
                const x=pad.left+(points.length===1?width/2:width*i/(points.length-1));
                const y=pad.top+height*(max-item.value(p))/range;
                if(!drawing)ctx.moveTo(x,y);else ctx.lineTo(x,y);
                drawing=true;
            });
            ctx.stroke();ctx.setLineDash([]);
            if(points.length===1||points.filter(p=>hasData(p,key)).length===1){
                points.forEach((p,i)=>{
                    if(!hasData(p,key))return;
                    const x=pad.left+(points.length===1?width/2:width*i/(points.length-1));
                    const y=pad.top+height*(max-item.value(p))/range;
                    ctx.beginPath();ctx.arc(x,y,3,0,Math.PI*2);ctx.fillStyle=item.color;ctx.fill();
                });
            }
        });
        ctx.fillStyle='#6b7280';ctx.textAlign='center';ctx.font='10px sans-serif';
        const step=Math.max(1,Math.ceil(points.length/7));
        points.forEach((p,i)=>{
            if(i%step!==0&&i!==points.length-1)return;
            const x=pad.left+(points.length===1?width/2:width*i/(points.length-1));
            const label=chart.granularity==='day'?String(p.label||'').slice(8,10)+'.'+String(p.label||'').slice(5,7):p.label;
            ctx.fillText(label,x,H-13);
        });
        if(!visible.length){ctx.textAlign='center';ctx.fillStyle='#6b7280';ctx.fillText('Выберите показатель',W/2,H/2);}
        else if(!points.some(p=>visible.some(key=>hasData(p,key)))){ctx.textAlign='center';ctx.fillStyle='#6b7280';ctx.fillText('Нет данных за выбранный период',W/2,H/2);}
    }

    // --- MODALS ---
    async function loadRecords(page = 1) {
        state.detailPage = page;
        try {
            const res = await apiFetch('/api/sales/records', {
                method: 'POST',
                body: JSON.stringify({
                    restaurant_key: singleRestaurantKey(), page, limit: 50,
                    product_name: document.getElementById('detail-search-product').value.trim() || null,
                    category: document.getElementById('detail-search-category').value.trim() || null,
                    date_from: document.getElementById('detail-date-from').value || null,
                    date_to: document.getElementById('detail-date-to').value || null,
                }),
            });
            if (res.success && res.data) renderRecords(res.data);
        } catch (e) { console.error(e); }
    }

    function renderRecords(data) {
        const { records, total, page, pages } = data;
        DOM.recordsTbody.innerHTML = records.length > 0
            ? records.map(r => `
                <tr>
                    <td>${formatDate(r.sale_date)}</td>
                    <td>${esc(r.restaurant_name || r.restaurant_key)}</td>
                    <td>${esc(r.product_name || '—')}</td>
                    <td>${r.quantity ?? '—'}</td>
                    <td>${formatCurrency(r.total_amount)}</td>
                    <td>${formatCurrency(r.profit_amount)}</td>
                </tr>
            `).join('')
            : '<tr><td colspan="6" class="text-center">Нет данных</td></tr>';

        if (pages > 1) {
            let html = `<span style="font-size:13px;color:#6B7280;">Стр. ${page} из ${pages}</span> `;
            if (page > 1) html += `<button class="btn btn-secondary" onclick="window._salesPrevPage()">← Назад</button> `;
            if (page < pages) html += `<button class="btn btn-secondary" onclick="window._salesNextPage()">Вперёд →</button>`;
            DOM.recordsPagination.innerHTML = html;
        } else {
            DOM.recordsPagination.innerHTML = '';
        }
    }

    window._salesPrevPage = () => loadRecords(state.detailPage - 1);
    window._salesNextPage = () => loadRecords(state.detailPage + 1);

    function setSalesMenuOpen(open, restoreFocus = true) {
        const wasOpen = DOM.sidebar.classList.contains('open');
        DOM.sidebar.classList.toggle('open', open);
        DOM.menuToggle.setAttribute('aria-expanded', String(open));
        DOM.workspace.inert = open;
        if (open) DOM.sidebarClose.focus();
        else if (wasOpen && restoreFocus) DOM.menuToggle.focus();
    }

    function bindEvents() {
        const navLinks = document.querySelectorAll('.side-nav [data-view]');
        navLinks.forEach(button => button.addEventListener('click', () => {
            invalidateDashboardRequest();
            executiveChartCleanup?.();
            state.view = button.dataset.view;
            syncExecutiveChannelFilter();
            state.reportIndex = null;
            sessionStorage.removeItem(salesSessionKey);
            ++state.recordsRequest;
            ++state.productsRequest;
            navLinks.forEach(link => {
                const active = link === button;
                link.classList.toggle('active', active);
                if (active) link.setAttribute('aria-current', 'page');
                else link.removeAttribute('aria-current');
            });
            document.getElementById('view-title').textContent = button.textContent.trim();
            setSalesMenuOpen(false);
            if(state.view==='reports')renderReportCatalog();
            else loadDashboard();
        }));

        document.getElementById('executive-search-trigger').addEventListener('click',executiveQuickSearch);
        document.addEventListener('keydown',e=>{
            if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&state.token&&!document.getElementById('sales-app-shell').hidden){e.preventDefault();executiveQuickSearch();}
        });
        DOM.content.addEventListener('change',saveReportState);
        DOM.menuToggle.addEventListener('click', () => setSalesMenuOpen(true));
        DOM.sidebarClose.addEventListener('click', () => setSalesMenuOpen(false));
        DOM.sidebarBackdrop.addEventListener('click', () => setSalesMenuOpen(false));
        window.matchMedia('(max-width: 850px)').addEventListener('change', () => setSalesMenuOpen(false, false));

        const mobileFilterToggle=document.getElementById('sales-mobile-filter-toggle');
        const salesTopbar=document.querySelector('.topbar');
        const setMobileFiltersOpen=open=>{
            salesTopbar.classList.toggle('mobile-filters-open',open);
            mobileFilterToggle.setAttribute('aria-expanded',String(open));
        };
        mobileFilterToggle.addEventListener('click',()=>setMobileFiltersOpen(!salesTopbar.classList.contains('mobile-filters-open')));
        bindOverviewChoice(DOM.territorySelect,'sales-territory-label','Выбор территории',
            'M20 10c0 5-8 10-8 10s-8-5-8-10a8 8 0 1 1 16 0M14.5 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0');
        bindOverviewChoice(DOM.channelSelect,'sales-channel-label','Выбор канала',
            'M4 8h16M4 16h16M14 5v6M9 13v6');
        document.addEventListener('click',event=>{
            overviewChoiceFilters.forEach(filter=>{if(filter.panel.open&&!event.composedPath().includes(filter.panel))filter.close();});
            if(DOM.restaurantPicker.open&&!event.composedPath().includes(DOM.restaurantPicker))DOM.restaurantPicker.open=false;
        });
        document.addEventListener('keydown', event => {
            if (event.key !== 'Escape') return;
            const active=overviewChoiceFilters.find(filter=>filter.panel.open);
            if (active) {active.close();active.trigger.focus();}
            else if (DOM.restaurantPicker.open) {DOM.restaurantPicker.open=false;DOM.restaurantTrigger.focus();}
            else if (DOM.sidebar.classList.contains('open')) setSalesMenuOpen(false);
            else setMobileFiltersOpen(false);
        });

        function updateDateControls() {
            const custom = DOM.periodSelect.value === 'custom';
            document.getElementById('custom-from-field').hidden = !custom;
            document.getElementById('custom-to-field').hidden = !custom;
            loadDashboard();
        }
        const updatePresetButtons=()=>document.querySelectorAll('[data-rest-period]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.restPeriod===DOM.periodSelect.value)));
        document.querySelectorAll('[data-rest-period]').forEach(b=>b.addEventListener('click',()=>{DOM.periodSelect.value=b.dataset.restPeriod;DOM.periodSelect.dispatchEvent(new Event('change'));}));
        DOM.periodSelect.addEventListener('change',()=>{updatePresetButtons();updateDateControls();});updatePresetButtons();
        DOM.dateFrom.addEventListener('change', () => { if (DOM.periodSelect.value === 'custom') loadDashboard(); });
        DOM.dateTo.addEventListener('change', () => { if (DOM.periodSelect.value === 'custom') loadDashboard(); });
        DOM.channelSelect.addEventListener('change',loadDashboard);
        DOM.territorySelect.addEventListener('change',()=>{state.selectedRestaurants=null;DOM.restaurantPicker.open=false;syncRestaurantOptions();loadDashboard();});

        document.getElementById('btn-detail').addEventListener('click', () => {
            state.detailPage = 1;
            DOM.detailModal.classList.add('active');
            loadRecords(1);
        });
        document.getElementById('close-detail-modal').addEventListener('click', () => DOM.detailModal.classList.remove('active'));
        DOM.detailModal.addEventListener('click', (e) => { if (e.target === DOM.detailModal) DOM.detailModal.classList.remove('active'); });
        DOM.btnSearchDetail.addEventListener('click', () => loadRecords(1));
        document.getElementById('btn-export').addEventListener('click',executiveExportPage);
    }

    async function startSales() {
        state.token = getToken();
        if (!state.token) { showSalesLogin(); return; }
        try {
            const meRes = await apiFetch('/api/sales/me', {method:'POST',body:'{}'});
            state.canCheckIiko=meRes.can_check_iiko===true;
            state.canEnterSalesTurnover=meRes.can_enter_sales_turnover===true;
            document.querySelector('[data-view="manual-turnover"]').hidden=!state.canEnterSalesTurnover;
            document.querySelector('.side-nav [data-view="ratings"]').hidden=false;
            state.canPreviewIiko=meRes.can_preview_iiko===true;
            state.iikoRestaurantKeys=Array.isArray(meRes.iiko_restaurant_keys)?meRes.iiko_restaurant_keys:[];
            executiveLayoutScope=typeof meRes.layout_scope==='string'&&/^[0-9]+$/.test(meRes.layout_scope)?meRes.layout_scope:'legacy';
            DOM.adminAvatar.textContent = (meRes.full_name || 'W').charAt(0).toUpperCase();
        } catch (_) { showSalesLogin('Войдите по логину и паролю'); return; }
        showSalesApp();
        await loadRestaurants();
        let saved;
        try{saved=JSON.parse(sessionStorage.getItem(salesSessionKey));}catch(_){}
        if(saved&&Number.isInteger(saved.index)&&salesReportCatalog[saved.index]){
            state.view='reports';
            syncExecutiveChannelFilter();
            document.querySelectorAll('.side-nav [data-view]').forEach(button=>{
                const active=button.dataset.view==='reports';
                button.classList.toggle('active',active);
                if(active){button.setAttribute('aria-current','page');document.getElementById('view-title').textContent=button.textContent.trim();}
                else button.removeAttribute('aria-current');
            });
            openReport(saved.index);
        }else loadDashboard();
        if (!state.eventsBound) {
            bindEvents();
            state.eventsBound = true;
            // Viewport height changes on mobile must never rebuild report DOM.
        }
    }

    async function init() {
        cacheDOM();
        if (!inPortal) document.getElementById('sales-login-form').addEventListener('submit',submitSalesLogin);
        if (inPortal) {
            document.getElementById('sales-portal-home').hidden = false;
            window.addEventListener('pagehide', () => { document.getElementById('sales-app-shell').hidden = true; });
            window.addEventListener('pageshow', event => {
                if (event.persisted) { clearSalesState(); startSales(); }
            });
        }
        document.getElementById('sales-logout').addEventListener('click',salesLogout);
        if (!getToken()) { showSalesLogin(); return; }
        await startSales();
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
