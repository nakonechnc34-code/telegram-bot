// The portal desktop uses its own navigation and fixed light palette.
if (!PORTAL_ADMIN) {
/* WOKKER Control — dashboard presentation only. Existing API and permissions remain unchanged. */
(function () {
  'use strict';
  const dashboardMarkup = () => `
    <section class="sd-dashboard" aria-label="Обзор системы">
      <header class="sd-focus-toolbar">
        <div><p>Сотрудники, документы и задачи сети</p><p class="workspace-panel-sub">Показаны данные, доступные вашей роли</p></div>
        <button class="btn btn--primary" type="button" id="wk-overview-new-user" hidden>＋ Новый сотрудник</button>
      </header>
      <div id="sd-error" role="alert" hidden></div>

      <div class="workspace-overview-columns sd-focus-grid">
        <section class="sd-panel workspace-attention" aria-label="В центре внимания">
          <div class="sd-panel__head">
            <div><h2>В центре внимания</h2><p class="workspace-panel-sub">Что требует решения в первую очередь</p></div>
            <strong id="wk-attention-total" class="sd-focus-total" hidden></strong>
          </div>
          <div class="workspace-attention-tabs" role="group" aria-label="Категории задач">
            <button type="button" data-attention="all" aria-pressed="true">Все</button>
            <button type="button" data-attention="medbooks" aria-pressed="false">Медкнижки</button>
            <button type="button" data-attention="news" aria-pressed="false">Новости и стандарты</button>
            <button type="button" data-attention="questions" aria-pressed="false">Вопросы</button>
            <button type="button" data-attention="critical" aria-pressed="false">Срочные</button>
          </div>
          <div id="wk-attention-list" aria-live="polite"><div class="sd-empty">Загрузка…</div></div>
          <div class="workspace-attention-footer" hidden>
            <button type="button" class="sd-link" id="wk-attention-details" hidden>Показать сотрудников →</button>
            <button type="button" class="sd-link" id="wk-attention-more" hidden>Показать ещё</button>
            <span id="wk-attention-count"></span>
          </div>
        </section>

        <div class="workspace-overview-column sd-focus-side" hidden>
          <section class="sd-panel workspace-doc-summary" aria-label="Контроль медкнижек">
            <div class="sd-panel__head"><div><h3>Контроль медкнижек</h3><p class="workspace-panel-sub">Состояние документов в доступных ресторанах</p></div></div>
            <div class="workspace-doc-fallback"><strong id="wk-doc-alerts">—</strong><p class="workspace-panel-sub">Требуют внимания</p></div>
            <div id="wk-doc-chart" hidden>
              <p class="sd-document-total"><strong id="wk-doc-valid-total"></strong><span> действительны</span></p>
              <div id="wk-doc-ring" class="sd-document-bar" aria-hidden="true"></div>
              <div class="workspace-doc-legend" aria-label="Распределение медицинских книжек">
                <div><i class="wk-dot-ok"></i><span>Действительны</span><strong id="wk-doc-ok"></strong></div>
                <div><i class="wk-dot-exp"></i><span>Скоро истекают</span><strong id="wk-doc-exp"></strong></div>
                <div><i class="wk-dot-inv"></i><span>Недействительны</span><strong id="wk-doc-inv"></strong></div>
              </div>
            </div>
            <div class="sd-focus-panel-footer"><button type="button" class="sd-link" data-sd-page="medbooks">Открыть медкнижки →</button></div>
          </section>
          <section class="sd-panel" id="wk-recent-panel" aria-label="Последние действия" hidden>
            <div class="sd-panel__head"><div><h3>Последние действия</h3><p class="workspace-panel-sub">Журнал админ-панели</p></div></div>
            <div id="wk-recent-rows" aria-live="polite"><div class="sd-empty">Загрузка…</div></div>
            <div class="sd-focus-panel-footer"><button class="sd-link" type="button" data-sd-page="audit">Открыть историю →</button></div>
          </section>
        </div>
      </div>

      <section class="sd-focus-summary" aria-labelledby="sd-summary-title">
        <header class="sd-focus-summary-head">
          <h3 id="sd-summary-title">Сводка по сети</h3>
          <div class="workspace-overview-actions"><button class="sd-link" type="button" id="sd-refresh">↻ Обновить обзор</button><button type="button" class="sd-link" id="wk-overview-settings">Настроить обзор</button></div>
        </header>
        <div class="sd-metrics" aria-label="Ключевые показатели">
          <article class="sd-metric"><div><span class="sd-metric__label">Сотрудники</span><button class="workspace-metric-link" type="button" data-sd-page="users">Активные →</button></div><strong class="sd-metric__value" id="stat-active">—</strong></article>
          <article class="sd-metric" id="wk-med-metric-card"><div><span class="sd-metric__label">Документы</span><button class="workspace-metric-link" id="wk-metric-med" type="button" data-sd-page="medbooks">Требуют внимания →</button></div><strong class="sd-metric__value" id="stat-medbooks">—</strong></article>
          <article class="sd-metric"><div><span class="sd-metric__label">Модерация</span><button class="workspace-metric-link" type="button" id="wk-metric-moderation">Новости и стандарты ↑</button></div><strong class="sd-metric__value" id="stat-pending">—</strong></article>
          <article class="sd-metric"><div><span class="sd-metric__label">Вопросы</span><button class="workspace-metric-link" type="button" data-sd-page="questions">Открытые обращения →</button></div><strong class="sd-metric__value" id="stat-questions">—</strong></article>
        </div>
      </section>

      <section class="sd-focus-extra" aria-label="Дополнительные сведения">
        <div class="workspace-overview-columns">
          <div class="workspace-overview-column">
            <div class="workspace-network-grid workspace-network-single" id="wk-network-grid" hidden><section class="sd-panel" id="wk-network-panel" aria-label="Рестораны" hidden>
              <div class="sd-panel__head"><div><h4>Рестораны</h4><p class="workspace-panel-sub" id="wk-network-caption">Доступная выборка</p></div><button class="sd-link" type="button" data-sd-page="restaurants">Все рестораны →</button></div>
              <div id="wk-network-rows" aria-live="polite"><div class="sd-empty">Загрузка…</div></div>
            </section></div>
            <section class="sd-panel" data-workspace-block="questions" aria-label="Открытые вопросы">
              <div class="sd-panel__head"><h4>Открытые вопросы</h4><button class="sd-link" type="button" data-sd-page="questions">Все вопросы →</button></div>
              <div id="dash-questions" aria-live="polite"><div class="sd-empty">Загрузка…</div></div>
            </section>
          </div>
          <div class="workspace-overview-column">
            <section class="workspace-quick" data-workspace-block="quick" aria-label="Быстрые переходы"><strong>Быстрые переходы</strong>
              <button type="button" data-sd-page="users">Сотрудники →</button>
              <button type="button" data-sd-page="medbooks">Медкнижки →</button>
              <button type="button" data-sd-page="restaurants">Рестораны →</button>
              <button type="button" data-sd-page="admins">Права доступа →</button>
              <button type="button" data-sd-page="audit">История →</button>
            </section>
            <section class="sd-panel" data-workspace-block="employees" aria-label="Новые сотрудники">
              <div class="sd-panel__head"><h4>Новые сотрудники</h4><button class="sd-link" type="button" data-sd-page="users">Все сотрудники →</button></div>
              <div id="dash-new-users" aria-live="polite"><div class="sd-empty">Загрузка…</div></div>
            </section>
          </div>
        </div>
        <p class="sd-focus-role">Текущая роль: <strong id="wk-overview-role"></strong></p>
      </section>
    </section>`;
  function row(title, detail, marker) {
    return '<div class="sd-row"><div class="sd-row__mark" aria-hidden="true">' + esc(marker) +
      '</div><div class="sd-row__body"><div class="sd-row__title">' + esc(title) +
      '</div><div class="sd-row__detail">' + esc(detail) + '</div></div></div>';
  }
  const loadSoftDepthDashboard = async function () {
    const root = $('page-content');
    root.innerHTML = dashboardMarkup();
    const current = root.querySelector('.sd-dashboard');
    current.querySelector('#sd-refresh').addEventListener('click', () => { clearCache(); navigate('dashboard'); });
    current.querySelector('#wk-overview-settings').addEventListener('click', () => $('workspace-settings')?.click());
    const sessionToken = getToken();
    const active = () => current.isConnected && sessionToken === getToken() && !!ME;
    const mayReadMed = hasPerm('medbook_edit') || String(ME?.position || '').toLocaleLowerCase('ru').includes('территориальный');
    const role=isSuperAdmin()?'Суперадминистратор':isHR()?'HR':String(ME.position||'').trim()||'Администратор';
    current.querySelector('#wk-overview-role').textContent=role;
    const newUser=current.querySelector('#wk-overview-new-user');
    newUser.hidden=!hasPerm('users_create');
    newUser.addEventListener('click',()=>{if(active()&&hasPerm('users_create')){navigate('users');openAddUser();}});
    current.querySelector('#wk-metric-moderation').addEventListener('click',()=>{
      if (!active()) return;
      const tab=current.querySelector('[data-attention="news"]');
      tab.click();tab.focus();
    });
    const medPanel = current.querySelector('.workspace-doc-summary');
    if (!mayReadMed) {
      medPanel.hidden = true;
      current.querySelector('#wk-med-metric-card').hidden=true;
      current.querySelector('[data-attention="medbooks"]').hidden = true;
      current.querySelector('[data-attention="critical"]').hidden = true;
    }
    current.querySelectorAll('[data-sd-page]').forEach(button => {
      const nav = [...document.querySelectorAll('#nav .nav-item')].find(el => el.dataset.page === button.dataset.sdPage);
      if (!nav || nav.hidden || getComputedStyle(nav).display === 'none') { button.hidden = true; return; }
      button.addEventListener('click', () => {
        if (active() && !nav.hidden && getComputedStyle(nav).display !== 'none') nav.click();
      });
    });
    // Separate requests and failures: optional panels never block the main overview.
    const network=current.querySelector('#wk-network-panel'),recent=current.querySelector('#wk-recent-panel');
    const networkGrid=current.querySelector('#wk-network-grid');
    const territorial=!isSuperAdmin()&&!isHR()&&String(ME.position||'').toLocaleLowerCase('ru').includes('территориальный');
    const highRole=isSuperAdmin()||isHR();
    const visibleNav=page=>[...document.querySelectorAll('#nav .nav-item')].find(el=>el.dataset.page===page&&!el.hidden&&getComputedStyle(el).display!=='none');
    const networkAllowed=!!visibleNav('restaurants')&&(highRole||territorial);
    const auditAllowed=!!visibleNav('audit')&&highRole;
    network.hidden=!networkAllowed;recent.hidden=!auditAllowed;
    networkGrid.hidden=!networkAllowed;
    current.querySelector('.sd-focus-side').hidden = !auditAllowed && !mayReadMed;
    current.querySelector('.sd-focus-grid').classList.toggle('sd-focus-grid--single', !auditAllowed && !mayReadMed);
    const loadPanel=async (allowed,target,path,render)=>{
      if(!allowed)return;
      try{
        const data=await api(path,{});
        if(active()&&target.isConnected)render(data,target);
      }catch(e){if(active()&&target.isConnected)target.innerHTML='<div class="sd-empty">Данные недоступны</div>';}
    };
    void loadPanel(networkAllowed,current.querySelector('#wk-network-rows'),'/api/admin/restaurants',(data,target)=>{
      if(!Array.isArray(data.restaurants))throw Error('invalid restaurant response');
      const rests=data.restaurants;
      current.querySelector('#wk-network-caption').textContent=(territorial?'В вашей территории: ':'Доступно ресторанов: ')+rests.length;
      target.replaceChildren();
      for(const r of rests.slice(0,5)){
        if(typeof r.key!=='string'||!r.key)continue;
        const btn=document.createElement('button');btn.type='button';btn.className='workspace-network-row';
        const title=document.createElement('strong');title.textContent=r.name||r.key;
        const status=document.createElement('span');status.className='workspace-network-status';
        const closed=r.force_status==='closed';status.textContent=closed?'Принудительно закрыт':'Без принудительного закрытия';
        status.classList.toggle('workspace-network-closed',closed);
        btn.append(title,status);btn.addEventListener('click',()=>{if(active()&&visibleNav('restaurants')){navigate('restaurants',{restaurantKey:r.key});closeSidebar();}});
        target.append(btn);
      }
      if(!target.childElementCount)target.innerHTML='<div class="sd-empty">Нет доступных ресторанов</div>';
    });
    void loadPanel(auditAllowed,current.querySelector('#wk-recent-rows'),'/api/admin/audit',(data,target)=>{
      if(!Array.isArray(data.audit))throw Error('invalid audit response');
      const labels={set_permissions:'Изменение прав',change_password:'Изменение пароля',moderate_approve:'Согласование материала',moderate_reject:'Отклонение материала',moderate_batch_approve:'Пакетное согласование',moderate_batch_reject:'Пакетное отклонение'};
      // No actor identities, target IDs or free-text audit details on the dashboard.
      target.innerHTML=data.audit.slice(0,2).map(a=>`<div class="sd-focus-audit"><strong>${esc(Object.hasOwn(labels,a.action)?labels[a.action]:'Административная операция')}</strong><span>${esc(a.created_at?fmtDate(a.created_at,true):'Дата не указана')}</span></div>`).join('')||'<div class="sd-empty">Нет записей</div>';
    });
    try {
      const data = await cachedApi('/api/admin/dashboard/summary', {}, 10000);
      if (!active()) return;
      const stats = data.stats || {};
      const values = {
        'stat-active': stats.active || 0,
        'stat-pending': (stats.news_pending || 0) + (stats.standards_pending || 0),
        'stat-medbooks': mayReadMed ? (stats.medbooks_alert ?? '—') : '—',
        'stat-questions': stats.questions_open || 0
      };
      for (const [id, value] of Object.entries(values)) {
        const el = current.querySelector('#' + id);
        if (el) el.textContent = String(value);
      }
      const tasks = [];
      const groupedMedical = [];
      if (mayReadMed) {
        current.querySelector('#wk-doc-alerts').textContent = String(stats.medbooks_alert ?? '—');
        const breakdown = data.medbook_breakdown;
        if (breakdown && ['ok','expiring','invalid'].every(k => Number.isSafeInteger(breakdown[k]) && breakdown[k] >= 0)) {
          const {ok,expiring,invalid} = breakdown;
          const total = ok + expiring + invalid;
          if (Number.isSafeInteger(total)) {
            const good = total ? ok / total * 100 : 0;
            const warning = total ? (ok + expiring) / total * 100 : 0;
            const ring = current.querySelector('#wk-doc-ring');
            ring.style.setProperty('--wk-good', good + '%');
            ring.style.setProperty('--wk-warning', warning + '%');
            ring.classList.toggle('wk-doc-empty', total === 0);
            current.querySelector('#wk-doc-valid-total').textContent = ok + ' из ' + total;
            for (const [id,value] of [['ok',ok],['exp',expiring],['inv',invalid]]) current.querySelector('#wk-doc-' + id).textContent = String(value);
            current.querySelector('#wk-doc-chart').hidden = false;
            current.querySelector('.workspace-doc-fallback').hidden = true;
          }
        }
        if (stats.medbooks_alert > 0) {
          if (breakdown && Number.isSafeInteger(breakdown.invalid) && Number.isSafeInteger(breakdown.expiring) && breakdown.invalid>=0 && breakdown.expiring>=0 && breakdown.invalid+breakdown.expiring===stats.medbooks_alert) {
            const records=Array.isArray(data.medbook_alerts)?data.medbook_alerts:[];
            const seen=new Set();
            for(const status of ['invalid','expiring']){
              let shown=0;
              for(const item of records){
                const id=String(item.user_id??'');
                if(item.status!==status||!/^[1-9][0-9]*$/.test(id)||seen.has(id)||!item.full_name||shown>=breakdown[status])continue;
                seen.add(id);shown++;
                tasks.push({kind:'medbooks',status,userId:id,title:String(item.full_name),detail:status==='invalid'?'Недействительная медкнижка':'Медкнижка скоро истекает'});
              }
              if (breakdown[status] > 0) groupedMedical.push({
                kind:'medbooks', status, title:status==='invalid'?'Недействительные медкнижки':'Документы скоро истекают',
                detail:(status==='invalid'?'Требуют внимания: ':'Скоро истекают: ')+breakdown[status]
              });
              const remaining=breakdown[status]-shown;
              if(remaining>0)tasks.push({kind:'medbooks',status,title:status==='invalid'?'Недействительные медкнижки':'Истекающие медкнижки',detail:(status==='invalid'?'Требуют внимания: ':'Скоро истекают: ')+remaining});
            }
          }else {
            const fallback={kind:'medbooks',title:'Медицинские книжки',detail:'Требуют внимания: '+stats.medbooks_alert};
            tasks.push(fallback);groupedMedical.push(fallback);
          }
        }
      }
      if (stats.news_pending > 0) tasks.push({kind:'news',title:'Новости на согласовании',detail:'На модерации: ' + stats.news_pending+(highRole&&Array.isArray(data.news)&&data.news.length?' · '+data.news.slice(0,2).map(n=>String(n.title||'').slice(0,80)).filter(Boolean).join(' / '):'')});
      if (stats.standards_pending > 0) tasks.push({kind:'standards',title:'Стандарты на проверке',detail:'На модерации: ' + stats.standards_pending});
      if (stats.questions_open > 0) tasks.push({kind:'questions',title:'Вопросы без ответа',detail:'Ожидают ответа: ' + stats.questions_open});
      // Individual alerts come exclusively from the scoped server summary.
      const list = current.querySelector('#wk-attention-list');
      const footer=current.querySelector('.workspace-attention-footer');
      const more=current.querySelector('#wk-attention-more');
      const details=current.querySelector('#wk-attention-details');
      let category='all',expanded=false;
      const renderAttention = (kind) => {
        category=kind;
        if (!active()) return;
        current.querySelectorAll('[data-attention]').forEach(btn=>btn.setAttribute('aria-pressed',String(btn.dataset.attention===kind)));
        list.replaceChildren();
        const source = kind==='all' ? [...groupedMedical,...tasks.filter(task=>task.kind!=='medbooks')] : tasks;
        const filtered = source.filter(task=>(kind==='all'||task.kind===kind||(kind==='news'&&task.kind==='standards')||(kind==='critical'&&task.status==='invalid'))&&visibleNav(task.kind));
        const count=expanded||kind==='all'?filtered.length:Math.min(4,filtered.length);
        more.hidden=kind==='all'||filtered.length<=4;
        details.hidden=kind!=='all'||!groupedMedical.length||!visibleNav('medbooks');
        footer.hidden=!filtered.length;
        current.querySelector('#wk-attention-count').textContent=kind==='all'
          ? 'По срочности'
          : 'Показано '+count+' из '+filtered.length+' позиций';
        more.textContent=expanded?'Свернуть':'Показать ещё';
        for (const task of filtered.slice(0,count)) {
          const nav = [...document.querySelectorAll('#nav .nav-item')].find(el=>el.dataset.page===task.kind);
          if (!nav || nav.hidden || getComputedStyle(nav).display==='none') continue;
          const btn = document.createElement('button');
          btn.type = 'button'; btn.className = 'workspace-attention-row';
          const title = document.createElement('strong'); title.textContent=task.title;
          const detail = document.createElement('span'); detail.textContent=task.detail;
          const arrow = document.createElement('span'); arrow.textContent='›'; arrow.setAttribute('aria-hidden','true');
          const body = document.createElement('div'); body.append(title,detail);
          const mark=document.createElement('span');mark.className='workspace-attention-mark';mark.setAttribute('aria-hidden','true');
          mark.textContent=task.status==='invalid'?'!':task.status==='expiring'?'◷':task.kind==='questions'?'?':task.kind==='standards'?'✓':'▤';
          mark.classList.toggle('wk-alert-critical',task.status==='invalid');
          mark.classList.toggle('wk-alert-warning',task.status==='expiring');
          const badge=document.createElement('span');
          badge.className='sd-focus-status';
          badge.textContent=task.status==='invalid'?'Срочно':task.status==='expiring'?'Скоро истекают':task.kind==='questions'?'Открыто':task.kind==='medbooks'?'Требует внимания':'На согласовании';
          badge.classList.toggle('sd-status-critical',task.status==='invalid');
          badge.classList.toggle('sd-status-warning',task.status==='expiring');
          btn.append(mark,body,badge,arrow);
          btn.addEventListener('click',()=>{if(active()&&!nav.hidden&&getComputedStyle(nav).display!=='none'){
            if(task.status){navigate('medbooks',task.userId?{userId:task.userId}:{status:task.status});closeSidebar();}else nav.click();
          }});
          list.append(btn);
        }
        if (!list.childElementCount) {
          const empty=document.createElement('div');empty.className='sd-empty';empty.textContent='Нет задач по выбранной категории';list.append(empty);
        }
      };
      const safeCount = n => Number.isSafeInteger(n)&&n>=0 ? n : 0;
      const medCount = mayReadMed&&visibleNav('medbooks') ? safeCount(stats.medbooks_alert) : 0;
      const newsCount = (visibleNav('news')?safeCount(stats.news_pending):0)+(visibleNav('standards')?safeCount(stats.standards_pending):0);
      const questionsCount = visibleNav('questions')?safeCount(stats.questions_open):0;
      const taskTotal = medCount+newsCount+questionsCount;
      const taskBadge = current.querySelector('#wk-attention-total');
      taskBadge.textContent='Задач: '+taskTotal;
      taskBadge.hidden=false;
      const counts={all:taskTotal,medbooks:medCount,news:newsCount,questions:questionsCount,critical:safeCount(data.medbook_breakdown?.invalid)};
      current.querySelectorAll('[data-attention]').forEach(btn=>{
        btn.textContent += ' · '+counts[btn.dataset.attention];
        btn.addEventListener('click',()=>{expanded=false;renderAttention(btn.dataset.attention);});
      });
      details.addEventListener('click',()=>{
        current.querySelector('[data-attention="medbooks"]').click();
        current.querySelector('[data-attention="medbooks"]').focus();
      });
      more.addEventListener('click',()=>{expanded=!expanded;renderAttention(category);});
      renderAttention('all');
      const questions = (data.questions || []).slice(0, 5);
      const users = (data.users || []).slice(0, 5);
      current.querySelector('#dash-questions').innerHTML = questions.length
        ? questions.map(q => row(q.full_name || 'Сотрудник', (q.text || '—') + ' · ' + fmtDate(q.created_at, true), '?')).join('')
        : '<div class="sd-empty">Открытых вопросов нет</div>';
      current.querySelector('#dash-new-users').innerHTML = users.length
        ? users.map(u => row(u.full_name || '—', (u.position || 'Должность не указана') + ' · ' + fmtDate(u.created_at), (u.full_name || '?').charAt(0))).join('')
        : '<div class="sd-empty">Новых сотрудников нет</div>';
    } catch (e) {
      if (!current.isConnected || e.message === 'unauthorized' || e.message === 'fired') return;
      const error = current.querySelector('#sd-error');
      error.hidden = false;
      error.className = 'sd-error';
      error.textContent = 'Не удалось загрузить показатели. Попробуйте обновить страницу.';
      current.querySelector('#wk-attention-list').innerHTML = '<div class="sd-empty">Данные недоступны</div>';
      current.querySelector('#dash-questions').innerHTML = '<div class="sd-empty">Данные недоступны</div>';
      current.querySelector('#dash-new-users').innerHTML = '<div class="sd-empty">Данные недоступны</div>';
      console.error('Soft Depth dashboard:', e);
    }
  };
  PAGE_LOADERS.dashboard = loadSoftDepthDashboard;
})();

/* Search existing navigation; directory modes use the existing server-backed page loaders. */
document.addEventListener('DOMContentLoaded', () => {
    const trigger = document.getElementById('workspace-search');
    const app = document.getElementById('app');
    if (!trigger || !app || typeof HTMLDialogElement === 'undefined') return;
    const dialog = document.createElement('dialog');
    dialog.className = 'workspace-dialog';
    dialog.setAttribute('aria-label', 'Поиск разделов');
    dialog.innerHTML = '<div class="workspace-dialog__header"><input class="form-input" type="search" aria-label="Название раздела" placeholder="Введите название раздела"><button type="button" class="btn btn--ghost">Закрыть</button></div><div class="workspace-search-modes" role="group" aria-label="Область поиска"><button type="button" data-wk-search-mode="sections" aria-pressed="true">Разделы</button><button type="button" data-wk-search-mode="users" aria-label="Поиск по сотрудникам" aria-pressed="false">Сотрудники</button><button type="button" data-wk-search-mode="restaurants" aria-label="Поиск по ресторанам" aria-pressed="false">Рестораны</button></div><div class="workspace-dialog__list"></div><div class="workspace-dialog__hint">Enter — открыть первый результат · Esc — закрыть</div>';
    app.appendChild(dialog);
    const input = dialog.querySelector('input');
    const list = dialog.querySelector('.workspace-dialog__list');
    const visibleNav = () => [...app.querySelectorAll('#nav .nav-item')].filter(el => !el.disabled && !el.hidden && getComputedStyle(el).display !== 'none' && getComputedStyle(el).visibility !== 'hidden');
    const authenticatedUI = () => getComputedStyle(app).display !== 'none' && !!ME && !!getToken();
    let mode = 'sections';
    let ticket = 0;
    const navFor = page => visibleNav().find(el=>el.dataset.page===page);
    const canSearchDirectory = () => isSuperAdmin() || isHR() || String(ME?.position||'').toLocaleLowerCase('ru').includes('территориальный');
    const render = () => {
        ticket++;
        list.replaceChildren();
        const q = input.value.trim().toLocaleLowerCase('ru');
        if (mode !== 'sections') {
            const nav = navFor(mode);
            if (!canSearchDirectory() || !nav) return;
            if (q.length < 2) {
                const p=document.createElement('p');p.className='sd-empty';p.textContent='Введите не менее двух символов';list.append(p);return;
            }
            const query = input.value.trim().slice(0,100);
            const button=document.createElement('button');button.type='button';button.className='workspace-dialog__result';
            button.textContent=mode==='users'?'Найти сотрудников: '+query:'Найти рестораны: '+query;
            button.addEventListener('click',async()=>{
                if(!authenticatedUI()||!canSearchDirectory()||!navFor(mode)||!dialog.open)return;
                const currentMode=mode,token=getToken(),request=++ticket;
                if(currentMode==='users'){dialog.close();navigate('users',{search:query});closeSidebar();return;}
                button.disabled=true;button.textContent='Поиск…';
                try {
                    const data=await api('/api/admin/restaurants',{});
                    if(!dialog.open||request!==ticket||getToken()!==token||!authenticatedUI())return;
                    list.replaceChildren();
                    const matches=(data.restaurants||[]).filter(r=>[r.name,r.key,r.address].some(v=>String(v||'').toLocaleLowerCase('ru').includes(query.toLocaleLowerCase('ru')))).slice(0,20);
                    for(const r of matches){
                        const result=document.createElement('button');result.type='button';result.className='workspace-dialog__result';result.textContent=r.name||r.key;
                        result.addEventListener('click',()=>{if(dialog.open&&getToken()===token&&canSearchDirectory()&&navFor('restaurants')){dialog.close();navigate('restaurants',{restaurantKey:r.key});closeSidebar();}});
                        list.append(result);
                    }
                    if(!matches.length){const p=document.createElement('p');p.className='sd-empty';p.textContent='Рестораны не найдены';list.append(p);}
                }catch(e){if(dialog.open&&request===ticket&&getToken()===token){list.textContent='Не удалось выполнить поиск';}}
            });
            list.append(button);return;
        }
        for (const nav of visibleNav()) {
            const title = PAGE_TITLES[nav.dataset.page];
            if (!title || !title.toLocaleLowerCase('ru').includes(q)) continue;
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'workspace-dialog__result';
            button.textContent = title;
            button.addEventListener('click', () => {
                if (!authenticatedUI() || !visibleNav().includes(nav)) return dialog.close();
                dialog.close();
                nav.click();
            });
            list.append(button);
        }
        if (!list.childElementCount) {
            const empty = document.createElement('p');
            empty.className = 'sd-empty';
            empty.textContent = 'Раздел не найден';
            list.append(empty);
        }
    };
    const open = () => {
        if (!authenticatedUI() || document.querySelector('dialog[open]') || document.getElementById('modal-overlay').classList.contains('show')) return;
        input.value = '';
        mode='sections';
        for(const button of dialog.querySelectorAll('[data-wk-search-mode]')){
            button.hidden=button.dataset.wkSearchMode!=='sections'&&(!canSearchDirectory()||!navFor(button.dataset.wkSearchMode));
            button.setAttribute('aria-pressed',String(button.dataset.wkSearchMode===mode));
        }
        input.placeholder='Введите название раздела';
        render();
        dialog.showModal();
        input.focus();
    };
    trigger.addEventListener('click', open);
    dialog.querySelector('.workspace-dialog__header button').addEventListener('click', () => dialog.close());
    input.addEventListener('input', render);
    dialog.querySelectorAll('[data-wk-search-mode]').forEach(button=>button.addEventListener('click',()=>{
        if(button.hidden||!authenticatedUI())return;
        mode=button.dataset.wkSearchMode;
        dialog.querySelectorAll('[data-wk-search-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
        input.placeholder=mode==='sections'?'Введите название раздела':mode==='users'?'ФИО, логин, табельный номер':'Название, ключ или адрес';
        render();input.focus();
    }));
    dialog.addEventListener('close',()=>{ticket++;list.replaceChildren();input.value='';});
    // Search fields may consume the browser's default Escape action.
    dialog.addEventListener('keydown', e => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); dialog.close(); }
    });
    input.addEventListener('keydown', e => {
        if (e.key === 'Enter') { e.preventDefault(); list.querySelector('button')?.click(); }
        if (e.key === 'ArrowDown') { e.preventDefault(); list.querySelector('button')?.focus(); }
    });
    document.addEventListener('keydown', e => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k' && authenticatedUI() && !document.getElementById('modal-overlay').classList.contains('show')) {
            e.preventDefault(); open();
        }
    });
    new MutationObserver(() => {
        if (!authenticatedUI() && dialog.open) dialog.close();
    }).observe(app, { attributes:true, attributeFilter:['style'] });
});

/* Workspace 10.5 — browser-only presentation preferences, never credentials or records. */
(function () {
    'use strict';
    const key = 'wokker_workspace_appearance_v1';
    const defaults = Object.freeze({theme:'light',density:'standard',quick:true,questions:true,employees:true});
    function normalize(value) {
        const v = value && typeof value === 'object' ? value : {};
        return {
            theme: v.theme === 'dark' ? 'dark' : 'light',
            density: v.density === 'compact' ? 'compact' : 'standard',
            quick: typeof v.quick === 'boolean' ? v.quick : true,
            questions: typeof v.questions === 'boolean' ? v.questions : true,
            employees: typeof v.employees === 'boolean' ? v.employees : true
        };
    }
    let settings = {...defaults};
    try { settings = normalize(JSON.parse(localStorage.getItem(key) || '{}')); } catch (_) {}
    const apply = () => {
        const root = document.documentElement;
        root.dataset.workspaceTheme = settings.theme;
        root.dataset.workspaceDensity = settings.density;
        for (const name of ['quick','questions','employees']) {
            root.setAttribute('data-workspace-' + name, settings[name] ? 'show' : 'hide');
        }
    };
    apply();
    document.addEventListener('DOMContentLoaded', () => {
        const app = document.getElementById('app');
        const trigger = document.getElementById('workspace-settings');
        if (!app || !trigger || typeof HTMLDialogElement === 'undefined') return;
        const dialog = document.createElement('dialog');
        dialog.className = 'workspace-dialog workspace-settings-dialog';
        dialog.setAttribute('aria-labelledby','workspace-settings-title');
        dialog.innerHTML = `
            <header class="workspace-settings-head"><div><h3 id="workspace-settings-title">Рабочее пространство</h3><p>Настройки оформления этого браузера</p></div><button type="button" class="btn btn--ghost" id="workspace-settings-close" aria-label="Закрыть настройки">✕</button></header>
            <div class="workspace-settings-body">
                <fieldset><legend>Цветовая тема</legend><div class="workspace-choice">
                    <label><input type="radio" name="wk-theme" value="light"><span>Светлая</span></label>
                    <label><input type="radio" name="wk-theme" value="dark"><span>Тёмная</span></label>
                </div></fieldset>
                <fieldset><legend>Плотность таблиц</legend><div class="workspace-choice">
                    <label><input type="radio" name="wk-density" value="standard"><span>Стандартная</span></label>
                    <label><input type="radio" name="wk-density" value="compact"><span>Компактная</span></label>
                </div></fieldset>
                <fieldset><legend>Блоки главного экрана</legend>
                    <label class="workspace-setting-toggle"><input type="checkbox" name="wk-quick"> Быстрые переходы</label>
                    <label class="workspace-setting-toggle"><input type="checkbox" name="wk-questions"> Открытые вопросы</label>
                    <label class="workspace-setting-toggle"><input type="checkbox" name="wk-employees"> Новые сотрудники</label>
                    <p class="workspace-settings-note">Ключевые показатели и уведомления об ошибках всегда видимы.</p>
                </fieldset>
                <p id="workspace-settings-status" role="status" class="workspace-settings-note"></p>
            </div>
            <footer class="workspace-settings-footer"><button type="button" class="btn btn--ghost" id="workspace-settings-reset">Сбросить</button><button type="button" class="btn btn--primary" id="workspace-settings-save">Сохранить</button></footer>`;
        app.appendChild(dialog);
        const syncForm = () => {
            dialog.querySelectorAll('input[name="wk-theme"]').forEach(el => {el.checked = el.value === settings.theme;});
            dialog.querySelectorAll('input[name="wk-density"]').forEach(el => {el.checked = el.value === settings.density;});
            for (const name of ['quick','questions','employees']) dialog.querySelector('[name="wk-' + name + '"]').checked = settings[name];
        };
        const status = dialog.querySelector('#workspace-settings-status');
        const active = () => !!ME && !!getToken() && getComputedStyle(app).display !== 'none';
        trigger.addEventListener('click', () => {
            if (!active() || document.querySelector('dialog[open]') || $('modal-overlay').classList.contains('show')) return;
            syncForm(); status.textContent = ''; dialog.showModal();
        });
        dialog.querySelector('#workspace-settings-close').addEventListener('click',()=>dialog.close());
        dialog.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();dialog.close();}});
        dialog.querySelector('#workspace-settings-reset').addEventListener('click',()=>{
            dialog.querySelectorAll('input[type="radio"]').forEach(el=>{el.checked=el.value===defaults.theme||el.value===defaults.density;});
            dialog.querySelectorAll('input[type="checkbox"]').forEach(el=>{el.checked=true;});
            status.textContent='Нажмите «Сохранить», чтобы применить стандартные настройки.';
        });
        dialog.querySelector('#workspace-settings-save').addEventListener('click',()=>{
            if (!active()) return dialog.close();
            settings = normalize({
                theme:dialog.querySelector('[name="wk-theme"]:checked')?.value,
                density:dialog.querySelector('[name="wk-density"]:checked')?.value,
                quick:dialog.querySelector('[name="wk-quick"]').checked,
                questions:dialog.querySelector('[name="wk-questions"]').checked,
                employees:dialog.querySelector('[name="wk-employees"]').checked
            });
            apply();
            // Persist only the five display choices, never arbitrary form values.
            const appearance = {
                theme: settings.theme === 'dark' ? 'dark' : 'light',
                density: settings.density === 'compact' ? 'compact' : 'standard',
                quick: settings.quick === true,
                questions: settings.questions === true,
                employees: settings.employees === true
            };
            try { localStorage.setItem(key, JSON.stringify(appearance)); }
            catch (_) { status.textContent='Настройки применены, но браузер не разрешил их сохранить.'; return; }
            dialog.close();
        });
        new MutationObserver(()=>{if(!active()&&dialog.open)dialog.close();}).observe(app,{attributes:true,attributeFilter:['style']});
    });
})();

/* Platform launcher: plain links only; no token transfer or automatic sign-in. */
document.addEventListener('DOMContentLoaded',()=>{
    const trigger=$('workspace-platforms'),app=$('app');
    if(!trigger||!app||typeof HTMLDialogElement==='undefined')return;
    const dialog=document.createElement('dialog');
    dialog.className='workspace-dialog workspace-platform-dialog';
    dialog.setAttribute('aria-label','Платформы WOKKER');
    dialog.innerHTML='<header class="workspace-settings-head"><div><h3>Платформы WOKKER</h3><p>Независимые системы и условия входа</p></div><button type="button" class="btn btn--ghost" aria-label="Закрыть платформы">✕</button></header><div class="workspace-platform-list"></div>';
    app.append(dialog);
    const list=dialog.querySelector('.workspace-platform-list');
    const active=()=>!!ME&&!!getToken()&&getComputedStyle(app).display!=='none';
    trigger.addEventListener('click',()=>{
        if(!active()||document.querySelector('dialog[open]')||$('modal-overlay').classList.contains('show'))return;
        list.replaceChildren();
        const granted=key=>['role','direct'].includes(workspacePermissionCell(ME,key));
        const sales=granted('sales_access');
        const tab=granted('timesheet_access');
        const control=granted('control_access');
        const academy=granted('academy_access');
        const entries=[
            ['WOKKER Admin','Текущее рабочее пространство',null],
            ['WOKKER Sales',sales?'Отдельный вход по логину и паролю':workspacePermissionCell(ME,'sales_access')==='unknown'?'Доступ не подтверждён':'Нет назначенного доступа',sales?'/sales':null],
            ['WOKKER Табель',tab?'Отдельная сессия Табеля':workspacePermissionCell(ME,'timesheet_access')==='unknown'?'Доступ не подтверждён':'Нет доступа по текущим правилам',tab?'/timesheet':null],
            ['WOKKER Academy',academy?'Вход через учётную запись сотрудника':workspacePermissionCell(ME,'academy_access')==='unknown'?'Доступ не подтверждён':'Нет назначенного доступа',academy?'/academy':null],
            ['WOKKER Control',control?'Отдельная сессия CONTROL':workspacePermissionCell(ME,'control_access')==='unknown'?'Доступ не подтверждён':'Нет назначенного доступа',control?'/control':null]
        ];
        for(const [name,detail,url] of entries){
            const item=document.createElement(url?'a':'div');
            item.className='workspace-platform-item';
            if(url){item.href=url;item.target='_blank';item.rel='noopener noreferrer';}
            const title=document.createElement('strong');title.textContent=name;
            const text=document.createElement('span');text.textContent=detail;
            item.append(title,text);list.append(item);
        }
        dialog.showModal();
    });
    dialog.querySelector('header button').addEventListener('click',()=>dialog.close());
    dialog.addEventListener('close',()=>list.replaceChildren());
    dialog.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();dialog.close();}});
    new MutationObserver(()=>{if(!active()&&dialog.open)dialog.close();}).observe(app,{attributes:true,attributeFilter:['style']});
});

}
