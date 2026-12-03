/* ═══════════════════════════════════════════
   WOKKER ADMIN — FULLY FUNCTIONAL DASHBOARD
   ═══════════════════════════════════════════ */

window.addEventListener('error', e => { e.preventDefault(); console.error('[global]', e.error); });

const TOKEN_KEY = 'wokker_admin_token';
const LOGIN_RE = /^[a-z]{3}\d{2}$/;
let ME = null;
let _cache = {};
let _adminPermsMap = {};

const $ = id => document.getElementById(id);
const esc = s => (s == null ? '' : String(s)).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function getToken() { return localStorage.getItem(TOKEN_KEY) || ''; }
function setToken(t) { stopSecurityNotifications(); clearProtectedMedia(); localStorage.setItem(TOKEN_KEY, t); }
function clearToken() { stopSecurityNotifications(); localStorage.removeItem(TOKEN_KEY); clearProtectedMedia(); stopMedicalDocuments(); }
function getFileUrl(url) {
    if (!url) return '';
    return /^https?:/i.test(url) || url.startsWith('/') ? url : '/' + url;
}

const protectedMedia = new Map();

function releaseProtectedMedia(img) {
  const entry = protectedMedia.get(img);
  if (!entry) return;
  entry.controller.abort();
  if (entry.blob) URL.revokeObjectURL(entry.blob);
  protectedMedia.delete(img);
  img.removeAttribute('src');
}

function clearProtectedMedia() {
  for (const img of protectedMedia.keys()) releaseProtectedMedia(img);
}

function syncProtectedMedia() {
  for (const [img, entry] of protectedMedia) {
    if (!img.isConnected || img.dataset.protectedMedia !== entry.raw || entry.token !== getToken()) {
      releaseProtectedMedia(img);
    }
  }
  for (const img of document.querySelectorAll('img[data-protected-media]')) {
    if (protectedMedia.has(img)) continue;
    const raw = img.dataset.protectedMedia;
    if (!raw) continue;
    let url;
    try {
      url = new URL(raw, location.origin);
      if (!['http:', 'https:'].includes(url.protocol)) continue;
      url.searchParams.delete('token');
      url.searchParams.delete('webToken');
    } catch (_) { continue; }
    const token = getToken();
    const entry = { raw, token, controller: new AbortController(), blob: null };
    protectedMedia.set(img, entry);
    if (url.origin !== location.origin) {
      img.src = url.href;
      continue;
    }
    if (!token || !/^\/(uploads|api\/download)\//.test(url.pathname)) continue;
    fetch(url.href, {
      headers: { Authorization: 'Bearer ' + token },
      cache: 'no-store', redirect: 'error', signal: entry.controller.signal
    }).then(response => {
      if (!response.ok || !/^image\/(jpeg|png|gif|webp|avif|bmp|x-icon|vnd.microsoft.icon)(;|$)/i.test(response.headers.get('Content-Type') || '')) {
        throw new Error('Invalid image response');
      }
      return response.blob();
    }).then(blob => {
      if (protectedMedia.get(img) !== entry || !img.isConnected || getToken() !== token || img.dataset.protectedMedia !== raw) return;
      entry.blob = URL.createObjectURL(blob);
      img.src = entry.blob;
    }).catch(() => {});
  }
}

new MutationObserver(syncProtectedMedia).observe(document.documentElement, {
  childList: true, subtree: true, attributes: true, attributeFilter: ['data-protected-media']
});
window.addEventListener('storage', event => {
  if (event.key === TOKEN_KEY || event.key === null) { clearProtectedMedia(); stopSecurityNotifications(); }
});

let _cacheData = {};
async function cachedApi(path, body, ttl = 30000) {
    const key = path + (body ? JSON.stringify(body) : '');
    const now = Date.now();
    if (_cacheData[key] && now - _cacheData[key].time < ttl) return _cacheData[key].data;
    const token = getToken();
    const data = await api(path, body);
    if (token !== getToken()) throw new Error('unauthorized');
    _cacheData[key] = { data, time: now };
    return data;
}
function clearCache() { _cacheData = {}; _cache = {}; }

function toast(text, type) {
    const container = $('toasts');
    if (!container) return;
    const el = document.createElement('div');
    el.className = 'toast' + (type ? ' ' + type : '');
    el.textContent = text;
    container.appendChild(el);
    setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity 0.3s'; }, 2600);
    setTimeout(() => el.remove(), 3000);
}

function fmtDate(iso, withTime) {
    if (!iso) return '—';
    try {
        const d = new Date(iso);
        const pad = n => String(n).padStart(2, '0');
        const date = `${pad(d.getDate())}.${pad(d.getMonth()+1)}.${d.getFullYear()}`;
        if (!withTime) return date;
        return `${date} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    } catch (e) { return iso; }
}

async function api(path, body) {
    const sessionToken = getToken();
    const res = await fetch(path, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer ' + sessionToken,
        },
        body: JSON.stringify(body || {}),
    });
    if (sessionToken !== getToken()) throw new Error('unauthorized');
    if (res.status === 401) { clearToken(); showLogin(); throw new Error('unauthorized'); }
    if (res.status === 403) {
        let j = {};
        try { j = await res.json(); } catch (e) {}
        if (sessionToken !== getToken()) throw new Error('unauthorized');
        if (j.error === 'fired') { clearToken(); showLogin(); throw new Error('fired'); }
        throw new Error(j.error || 'forbidden');
    }
    if (!res.ok) {
        let msg = 'error';
        try { const j = await res.json(); msg = j.detail || j.error || msg; } catch (e) {}
        throw new Error(msg);
    }
    const result = await res.json();
    if (sessionToken !== getToken()) throw new Error('unauthorized');
    return result;
}

async function uploadFile(file) {
    const formData = new FormData();
    formData.append('file', file);
    try {
        const res = await fetch('/api/admin/upload', {
            method: 'POST',
            headers: { 'X-Token': getToken() },
            body: formData,
        });
        if (!res.ok) { const err = await res.json().catch(() => ({})); throw new Error(err.error || 'Upload failed'); }
        return await res.json();
    } catch (e) { throw new Error(e.message || 'Ошибка сети при загрузке файла'); }
}

function openSidebar() {
    const sidebar = $('sidebar'); const overlayEl = $('overlay');
    if (sidebar) sidebar.classList.add('sidebar--open');
    if (overlayEl) { overlayEl.classList.add('sidebar-overlay--show'); document.body.style.overflow = 'hidden'; }
}
function closeSidebar() {
    const sidebar = $('sidebar'); const overlayEl = $('overlay');
    if (sidebar) sidebar.classList.remove('sidebar--open');
    if (overlayEl) { overlayEl.classList.remove('sidebar-overlay--show'); document.body.style.overflow = ''; }
}

function isSuperAdmin() { return !!(ME && ME.is_super_admin); }
function isHR() {
    if (!ME) return false;
    if (ME.is_hr) return true;
    return String(ME.position || '').trim().toUpperCase() === 'HR';
}
function canPublish() { return isSuperAdmin() || isHR(); }
function workspaceAssignedPermission(permissions, key) {
    let p=permissions;
    if(typeof p==='string'){try{p=JSON.parse(p);}catch(_){return false;}}
    if(!p||typeof p!=='object'||Array.isArray(p)||!Object.hasOwn(p,key))return false;
    const value=p[key];
    // Sales and CONTROL require literal boolean true. Other grants follow the server's legacy parser.
    if(['sales_access','control_access','control_view_all','control_manage','control_receipts_view'].includes(key))return value===true;
    return value===true||value===1||value==='1'||(typeof value==='string'&&value.toLowerCase()==='true');
}
function hasPerm(perm) {
    if (!ME) return false;
    if (['sales_access','timesheet_access','control_access','control_view_all','control_manage'].includes(perm)) {
        return ['role','direct'].includes(workspacePermissionCell(ME,perm));
    }
    if (ME.is_super_admin || isHR()) return true;
    return workspaceAssignedPermission(ME.permissions,perm);
}


let workspaceFormBaseline=null;
let workspaceFormRevision=0;
function workspaceFormSnapshot() {
    const body=$('modal-body');
    if(!body)return '';
    const fields=[...body.querySelectorAll('input,select,textarea,[contenteditable="true"]')].filter(el=>!['perm-search','perm-assigned','paste-table-area'].includes(el.id)&&el.type!=='button'&&el.type!=='submit');
    return JSON.stringify(fields.map(el=>[
        el.id||el.name||el.getAttribute('data-col')||'',
        el.isContentEditable?el.innerHTML:el.type==='checkbox'||el.type==='radio'?el.checked:el.type==='file'?[...el.files].map(f=>[f.name,f.size,f.lastModified]):el.value
    ]).concat([...body.querySelectorAll('#n-image-preview,#n-image-preview-edit,#std-image-preview,#std-file-preview-box,#std-file-name')].map(el=>[el.id,el.getAttribute('src'),el.style.display,el.textContent])));
}
function workspaceDirtyForm() {
    return workspaceFormBaseline!==null && $('modal-overlay')?.classList.contains('show') && workspaceFormSnapshot()!==workspaceFormBaseline;
}
function workspaceCanDismiss() {
    return !workspaceDirtyForm()||window.confirm('Есть несохранённые изменения. Закрыть форму без сохранения?');
}

function openModal(title, bodyHtml, footerHtml, opts) {
    stopMedicalDocuments();
    workspaceFormBaseline=null;
    const revision=++workspaceFormRevision;
    opts = opts || {};
    const titleEl = $('modal-title'); if (titleEl) titleEl.textContent = title;
    const bodyEl = $('modal-body'); if (bodyEl) bodyEl.innerHTML = bodyHtml;
    const footerEl = $('modal-footer'); if (footerEl) footerEl.innerHTML = footerHtml || '';
    const boxEl = $('modal-box'); if (boxEl) boxEl.className = 'modal' + (opts.wide ? ' wide' : '') + (opts.drawer ? ' workspace-record-drawer' : '');
    const overlayEl = $('modal-overlay'); if (overlayEl) overlayEl.classList.add('show');
    // Capture after synchronous editor initialization (table rows, selects, existing attachments).
    queueMicrotask(()=>{
        if(revision!==workspaceFormRevision||!overlayEl?.classList.contains('show'))return;
        if($('modal-footer')?.querySelector('button[id*="save"],#create-news-btn'))workspaceFormBaseline=workspaceFormSnapshot();
    });
}
function closeModal() {
    stopMedicalDocuments();
    workspaceFormBaseline=null;
    workspaceFormRevision++;
    const overlayEl = $('modal-overlay'); if (overlayEl) overlayEl.classList.remove('show');
}

function showLogin() {
    stopSecurityNotifications();
    ME = null;
    _adminPermsMap = {};
    window._restaurants = [];
    window._tuCandidates = [];
    closeModal();
    closeSidebar();
    for (const id of ['modal-body','modal-footer','page-content','toasts']) {
        const node = $(id);
        if (node) node.replaceChildren();
    }
    const appEl = $('app'); const loginScreenEl = $('login-screen');
    if (appEl) appEl.style.display = 'none';
    if (loginScreenEl) loginScreenEl.style.display = 'flex';
    const errEl = $('login-error'); if (errEl) errEl.textContent = '';
    const loginInput = $('login-login'); const passInput = $('login-password');
    if (loginInput) loginInput.value = ''; if (passInput) passInput.value = '';
    clearCache();
}
function showApp() {
    const appEl = $('app'); const loginScreenEl = $('login-screen');
    if (appEl) appEl.style.display = 'block';
    if (loginScreenEl) loginScreenEl.style.display = 'none';
}

async function doLogin() {
    const loginInput = $('login-login'); const passwordInput = $('login-password');
    if (!loginInput || !passwordInput) return;
    const login = loginInput.value.trim().toLowerCase(); const password = passwordInput.value;
    const errEl = $('login-error'); errEl.textContent = '';
    if (!LOGIN_RE.test(login)) { errEl.textContent = 'Логин: 3 латинские буквы + 2 цифры'; return; }
    if (!password) { errEl.textContent = 'Введите пароль'; return; }
    const btn = $('login-btn'); btn.disabled = true; btn.textContent = 'Проверяем…';
    try {
        const res = await fetch('/api/admin/login', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ login, password }),
        });
        if (res.status === 401) { errEl.textContent = 'Неверный логин или пароль'; return; }
        if (res.status === 403) { errEl.textContent = 'Аккаунт уволен или нет прав администратора'; return; }
        if (!res.ok) { errEl.textContent = 'Ошибка сервера'; return; }
        const data = await res.json();
        if (!data.token) { errEl.textContent = 'Ошибка'; return; }
        setToken(data.token); clearCache();
        await checkAdminAndLoad();
    } catch (e) { errEl.textContent = 'Сеть недоступна'; }
    finally { btn.disabled = false; btn.textContent = 'Войти'; }
}

async function checkAdminAndLoad() {
    try {
        const res = await api('/api/admin/me', {});
        ME = res.profile;
        const nameEl = $('admin-name'); if (nameEl) nameEl.textContent = ME.full_name || '—';
        const loginEl = $('admin-login'); if (loginEl) loginEl.textContent = '@' + (ME.login || '');
        const roleEl = $('admin-role');
        if (roleEl) {
            roleEl.textContent = ME.is_super_admin ? 'Супер-админ' : isHR() ? 'HR' : 'Админ';
            roleEl.className = 'badge-role ' + (ME.is_super_admin ? 'super' : isHR() ? 'hr' : 'regular');
        }
        const adminsNav = $('nav-admins'); if (adminsNav) adminsNav.style.display = ME.is_super_admin ? 'flex' : 'none';
        const filesNav = $('nav-protected-files'); if (filesNav) filesNav.style.display = canPublish() ? 'flex' : 'none';
        const securityNav = $('nav-security'); if(securityNav) securityNav.style.display = canPublish()?'flex':'none';
        const avatarEl = $('topbar-avatar'); if (avatarEl && ME.full_name) avatarEl.textContent = ME.full_name.charAt(0).toUpperCase();
        showApp();
        startSecurityNotifications();
        if ('serviceWorker' in navigator && navigator.serviceWorker.controller) {
            navigator.serviceWorker.controller.postMessage({ type: 'SET_TOKEN', token: getToken() });
        }
        navigate('dashboard');
        refreshCounters();
    } catch (e) {
        showLogin();
        const errEl = $('login-error'); if (errEl) errEl.textContent = 'Ошибка: ' + e.message;
    }
}

const PAGE_TITLES = {
    dashboard: 'Дашборд', users: 'Сотрудники', medbooks: 'Медкнижки',
    news: 'Новости', standards: 'Стандарты', certification: 'Сертификация', faq: 'FAQ',
    restaurants: 'Рестораны', positions: 'Должности', citizenships: 'Гражданства',
    questions: 'Вопросы',
    admins: 'Администраторы', reports: 'Отчёты', protectedFiles: 'Защищённые файлы', security: 'Безопасность', audit: 'История'
};

function navigate(page, options) {
    if (!ME || !getToken() || (page === 'admins' && !isSuperAdmin()) || (['protectedFiles','security'].includes(page) && !canPublish()) || !Object.hasOwn(PAGE_LOADERS, page)) return;
    document.querySelectorAll('.nav-item').forEach(item => {
        item.classList.toggle('nav-item--active', item.dataset.page === page);
    });
    $('page-title').textContent = PAGE_TITLES[page] || page;
    // Presentation hook for page-specific styling; routing and permissions stay unchanged.
    $('page-content').dataset.page = page;
    $('page-content').innerHTML = '<div class="loading">Загрузка...</div>';
    const loader = PAGE_LOADERS[page];
    if (loader) {
        loader(options).then(() => refreshCounters()).catch(e => {
            console.error('load:', e);
            if (e.message !== 'unauthorized' && e.message !== 'fired') {
                $('page-content').innerHTML = '<div class="empty">Ошибка: ' + esc(e.message) + '</div>';
            }
        });
    }
}

async function refreshCounters() {
    try {
        const q = await api('/api/admin/questions', {});
        const open = (q.questions || []).filter(x => !x.replied).length;
        const qEl = $('q-count');
        if (qEl) { if (open > 0) { qEl.textContent = open; qEl.style.display = 'inline-block'; } else qEl.style.display = 'none'; }
    } catch (e) {}
    try {
        const n = await api('/api/admin/news', {});
        const pending = (n.news || []).filter(x => x.status === 'pending').length;
        const nEl = $('news-pending-count');
        if (nEl) { if (pending > 0 && canPublish()) { nEl.textContent = pending; nEl.style.display = 'inline-block'; } else nEl.style.display = 'none'; }
    } catch (e) {}
    try {
        const s = await api('/api/admin/standards', {});
        const pending = (s.standards || []).filter(x => x.status === 'pending').length;
        const sEl = $('standards-pending-count');
        if (sEl) { if (pending > 0 && canPublish()) { sEl.textContent = pending; sEl.style.display = 'inline-block'; } else sEl.style.display = 'none'; }
    } catch (e) {}
}

const GRADIENTS = [
    'linear-gradient(135deg, #4318FF 0%, #3311DB 100%)',
    'linear-gradient(135deg, #3965FF 0%, #00d2ff 100%)',
    'linear-gradient(135deg, #FFB547 0%, #FF7A00 100%)',
    'linear-gradient(135deg, #05CD99 0%, #12B76A 100%)',
    'linear-gradient(135deg, #EE5D50 0%, #F04438 100%)',
];
function getAvatarGradient(index) { return GRADIENTS[index % GRADIENTS.length]; }

// ═══════════════════════════════════════════
// DASHBOARD
// ═══════════════════════════════════════════
async function loadDashboard() {
    $('page-content').innerHTML = `
        <div class="stats-grid">
            <div class="neu-card neu-card--stat purple">
                <div class="neu-card__icon-wrapper">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>
                </div>
                <div class="neu-card__value" id="stat-active"><div class="skeleton skeleton-stat"></div></div>
                <div class="neu-card__label">Активные сотрудники</div>
            </div>
            <div class="neu-card neu-card--stat yellow">
                <div class="neu-card__icon-wrapper">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline><line x1="16" y1="13" x2="8" y2="13"></line><line x1="16" y1="17" x2="8" y2="17"></line><polyline points="10 9 9 9 8 9"></polyline></svg>
                </div>
                <div class="neu-card__value" id="stat-pending"><div class="skeleton skeleton-stat"></div></div>
                <div class="neu-card__label">На модерации</div>
            </div>
            <div class="neu-card neu-card--stat blue">
                <div class="neu-card__icon-wrapper">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"></path><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"></path></svg>
                </div>
                <div class="neu-card__value" id="stat-medbooks"><div class="skeleton skeleton-stat"></div></div>
                <div class="neu-card__label">Медкнижки</div>
            </div>
            <div class="neu-card neu-card--stat green">
                <div class="neu-card__icon-wrapper">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"></path><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>
                </div>
                <div class="neu-card__value" id="stat-questions"><div class="skeleton skeleton-stat"></div></div>
                <div class="neu-card__label">Вопросы</div>
            </div>
        </div>
        <div class="grid-2">
            <div class="neu-card">
                <div class="neu-card__header">
                    <div class="neu-card__header-title">Открытые вопросы</div>
                    <div class="neu-card__header-action" onclick="navigate('questions')">Смотреть все</div>
                </div>
                <div id="dash-questions"><div class="loading">Загрузка...</div></div>
            </div>
            <div class="neu-card">
                <div class="neu-card__header">
                    <div class="neu-card__header-title">Новые сотрудники</div>
                    <div class="neu-card__header-action" onclick="navigate('users')">Смотреть все</div>
                </div>
                <div id="dash-new-users"><div class="loading">Загрузка...</div></div>
            </div>
        </div>`;
    try {
        const data = await cachedApi('/api/admin/dashboard/summary', {}, 10000);
        const stats = data.stats || {};
        if ($('stat-active')) $('stat-active').textContent = stats.active || 0;
        if ($('stat-pending')) $('stat-pending').textContent = (stats.news_pending || 0) + (stats.standards_pending || 0);
        if ($('stat-medbooks')) $('stat-medbooks').textContent = stats.medbooks_alert || 0;
        if ($('stat-questions')) $('stat-questions').textContent = stats.questions_open || 0;

        const qsContainer = $('dash-questions');
        if (qsContainer) {
            const questions = (data.questions || []).slice(0, 5);
            qsContainer.innerHTML = questions.map(q => `
                <div style="display:flex; gap:16px; padding:16px 0; border-bottom:1px solid var(--border);">
                    <div style="flex:1;">
                        <div style="font-size:15px; font-weight:800; color:var(--text-main); margin-bottom:4px;">${esc(q.full_name || 'Сотрудник')}</div>
                        <div style="font-size:14px; color:var(--text-sec); font-weight:500;">${esc(q.text || '—')}</div>
                        <div style="font-size:12px; color:var(--text-sec); margin-top:8px;">${fmtDate(q.created_at, true)}</div>
                    </div>
                </div>`).join('') || '<div class="loading">Нет открытых вопросов</div>';
        }
        const usersContainer = $('dash-new-users');
        if (usersContainer) {
            const users = (data.users || []).slice(0, 5);
            usersContainer.innerHTML = users.map((u, i) => `
                <div style="display:flex; gap:16px; padding:16px 0; border-bottom:1px solid var(--border); align-items:center;">
                    <div class="avatar" style="background:${getAvatarGradient(i)}; width:40px; height:40px; border-radius:50%; display:flex; align-items:center; justify-content:center; color:#fff; font-weight:800; font-size:16px;">${(u.full_name||'?').charAt(0)}</div>
                    <div style="flex:1;">
                        <div style="font-size:15px; font-weight:800; color:var(--text-main);">${esc(u.full_name||'—')}</div>
                        <div style="font-size:13px; color:var(--text-sec); font-weight:500;">${esc(u.position||'')} · ${fmtDate(u.created_at)}</div>
                    </div>
                </div>`).join('') || '<div class="loading">Нет новых сотрудников</div>';
        }
    } catch (e) { console.error('Dashboard error:', e); }
}

// ═══════════════════════════════════════════
// USERS
// ═══════════════════════════════════════════

/* Presentation preferences: an allowlist of fixed values only. */
// Column visibility remains independent of the removed saved-view feature.
const WORKSPACE_COLUMNS_KEY='wokker_workspace_columns_v1';
function workspaceReadColumns() {
    try {
        const saved=localStorage.getItem(WORKSPACE_COLUMNS_KEY);
        const cols=saved===null?JSON.parse(localStorage.getItem('wokker_workspace_views_v1')||'{}')?.columns:JSON.parse(saved);
        return Array.isArray(cols)?[...new Set(cols.filter(n=>[0,2,3,4].includes(n)))]:[];
    } catch (_) {return [];}
}
function workspaceSaveColumns(columns) {
    try {localStorage.setItem(WORKSPACE_COLUMNS_KEY,JSON.stringify(columns));}
    catch (_) {toast('Браузер не разрешил сохранить настройки столбцов','error');}
}
function workspaceRetireSavedViews() {
    try {
        // Preserve the existing column preference, discard obsolete filter presets.
        if(localStorage.getItem(WORKSPACE_COLUMNS_KEY)===null&&localStorage.getItem('wokker_workspace_views_v1')!==null)
            localStorage.setItem(WORKSPACE_COLUMNS_KEY,JSON.stringify(workspaceReadColumns()));
        localStorage.removeItem('wokker_workspace_views_v1');
        localStorage.removeItem('wokker_workspace_views_extra_v1');
    }catch(_){}
}
workspaceRetireSavedViews();
function workspaceUserColumns(table, hidden) {
    if(!table?.isConnected)return;
    for(const row of table.closest('table').rows) {
        if(row.cells.length!==6)continue;
        [...row.cells].forEach((cell,i)=>{cell.hidden=hidden.includes(i);});
    }
}

async function loadUsers(options = {}) {
    let restaurantKey = typeof options?.restaurantKey === 'string' ? options.restaurantKey : '';
    const restaurantName = typeof options?.restaurantName === 'string' ? options.restaurantName : '';
    const canCreate = hasPerm('users_create');

    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header" style="display:flex; justify-content:space-between; align-items:flex-end; border-bottom:none; margin-bottom:20px; padding-bottom:0; flex-wrap:wrap; gap:16px;">
                <div class="subtabs" style="margin-bottom:0; border:none; padding:0; background:transparent;">
                    <button class="subtab active" data-tab="active">Активные</button>
                    <button class="subtab" data-tab="fired">Уволенные</button>
                </div>
                <div style="display:flex;gap:12px;">
                    <input class="form-input" id="users-search" placeholder="Поиск по ФИО, логину..." style="width:280px; border-radius:30px; padding:12px 20px;">
                    ${canCreate ? '<button class="btn btn--primary" onclick="openAddUser()">Добавить</button>' : ''}
                </div>
            </div>
            <div class="workspace-view-toolbar">
                <details id="wk-users-columns"><summary>Столбцы</summary><div class="workspace-column-options">${[[0,'Логин'],[2,'Должность'],[3,'Ресторан'],[4,'Статус']].map(([i,label])=>`<label><input type="checkbox" data-wk-column="${i}"> ${label}</label>`).join('')}<button type="button" class="btn btn--sm btn--ghost" id="wk-users-columns-reset">Все столбцы</button></div></details>
            </div>
            ${restaurantKey ? `<div class="workspace-scope" id="users-restaurant-scope"><span>Ресторан: <strong>${esc(restaurantName || restaurantKey)}</strong></span><button type="button" class="btn btn--sm btn--ghost" id="users-clear-restaurant">Сбросить фильтр</button></div>` : ''}
            <div class="table-wrap">
                <table class="t">
                    <thead>
                        <tr>
                            <th>Логин</th>
                            <th>Сотрудник</th>
                            <th>Должность</th>
                            <th>Ресторан</th>
                            <th>Статус</th>
                            <th>Действия</th>
                        </tr>
                    </thead>
                    <tbody id="users-table"><tr><td colspan="6" style="text-align:center;color:var(--text-sec);padding:40px;"><div class="loading">Загрузка...</div></td></tr></tbody>
                </table>
            </div>
        </div>`;

    let currentTab = 'active';
    let hiddenColumns = workspaceReadColumns();
    let currentSearch = typeof options?.search === 'string' ? options.search.slice(0,100) : '';
    const table = $('users-table');
    const sessionToken = getToken();
    let requestId = 0;
    const columnsBox=$('wk-users-columns');
    const syncColumns=()=>{
        columnsBox.querySelectorAll('[data-wk-column]').forEach(input=>{input.checked=!hiddenColumns.includes(Number(input.dataset.wkColumn));});
        workspaceUserColumns(table,hiddenColumns);
    };
    syncColumns();
    columnsBox.addEventListener('change',()=>{
        hiddenColumns=[...columnsBox.querySelectorAll('[data-wk-column]:not(:checked)')].map(input=>Number(input.dataset.wkColumn));
        workspaceSaveColumns(hiddenColumns);syncColumns();
    });
    $('wk-users-columns-reset').addEventListener('click',()=>{hiddenColumns=[];workspaceSaveColumns([]);syncColumns();});
    $('users-clear-restaurant')?.addEventListener('click', () => {
        restaurantKey = '';
        $('users-restaurant-scope')?.remove();
        loadUsersTable();
    });

    document.querySelectorAll('[data-tab]').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('[data-tab]').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            currentTab = btn.dataset.tab;
            loadUsersTable();
        });
    });

    const searchInput = $('users-search');
    searchInput.value = currentSearch;
    let timer = null;
    searchInput.addEventListener('input', () => {
        currentSearch = searchInput.value;
        clearTimeout(timer);
        timer = setTimeout(loadUsersTable, 250);
    });

    await loadUsersTable();

    async function loadUsersTable() {
        const ticket = ++requestId;
        if (!table.isConnected || getToken() !== sessionToken) return;
        try {
            const data = await cachedApi('/api/admin/users', { search: currentSearch, fired: currentTab === 'fired' }, 5000);
            if (!table.isConnected || ticket !== requestId || getToken() !== sessionToken) return;
            const users = (data.users || []).filter(u => !restaurantKey || u.restaurant_key === restaurantKey);
            const tbody = table;

            tbody.innerHTML = users.map((u, i) => {
                if (currentTab === 'fired') {
                    return `<tr>
                        <td>${u.login ? esc(u.login) : '<span class="tag">нет</span>'}</td>
                        <td><div class="name-cell"><div class="avatar" style="background:${getAvatarGradient(i)}">${esc((u.full_name||'?').charAt(0).toUpperCase())}</div><button type="button" class="workspace-record-link" data-user-card="${i}">${esc(u.full_name||'—')}</button></div></td>
                        <td>${esc(u.position||'—')}</td>
                        <td>${esc(u.restaurant_name||'—')}</td>
                        <td><span class="tag tag--amber">Уволен</span></td>
                        <td>
                            <div style="display:flex; gap:8px; white-space:nowrap;">
                                ${hasPerm('users_fire') ? `<button class="btn btn--sm btn--outline-success" onclick="restoreUser(${u.user_id})">Восстановить</button>` : ''}
                            </div>
                        </td>
                    </tr>`;
                }

                return `<tr>
                    <td>${u.login ? esc(u.login) : '<span class="tag">нет</span>'}</td>
                    <td>
                        <div class="name-cell">
                            <div class="avatar" style="background:${getAvatarGradient(i)}">${esc((u.full_name||'?').charAt(0).toUpperCase())}</div>
                            <div>
                                <button type="button" class="workspace-record-link" data-user-card="${i}">${esc(u.full_name||'—')}</button>
                                <div style="font-size:12px; color:var(--text-sec); margin-top:2px;">
                                    ${u.personnel_number ? 'Таб: '+esc(u.personnel_number) : ''} 
                                    ${u.payment_type === 'fixed' ? ' • Оклад' : ' • Почасовка'}
                                </div>
                            </div>
                        </div>
                    </td>
                    <td>${esc(u.position||'—')}</td>
                    <td>${esc(u.restaurant_name||'—')}</td>
                    <td><span class="tag ${u.is_fired ? 'tag--amber' : 'tag--green'}">${u.is_fired ? 'Уволен' : 'Активен'}</span></td>
                    <td>
                        <div style="display:flex; gap:8px; white-space:nowrap;">
                            ${!u.is_fired && hasPerm('users_edit') ? `<button class="btn btn--sm btn--outline" onclick="openEditUser(${u.user_id})">Изменить</button>` : ''}
                            ${!u.is_fired && !u.is_super_admin && hasPerm('users_fire') ? `<button class="btn btn--sm btn--outline-danger" onclick="fireUser(${u.user_id},'${esc(u.full_name||'')}')" ${u.is_admin && !isSuperAdmin() ? 'disabled' : ''}>Уволить</button>` : ''}
                        </div>
                    </td>
                </tr>`;
            }).join('') || '<tr><td colspan="6" style="text-align:center;color:var(--text-sec);padding:40px;">Нет сотрудников</td></tr>';
            syncColumns();
            tbody.querySelectorAll('[data-user-card]').forEach(button => button.addEventListener('click', () => {
                if (table.isConnected && getToken() === sessionToken) openWorkspaceUserCard(users[Number(button.dataset.userCard)]);
            }));
        } catch (e) {
            if (!table.isConnected || ticket !== requestId || getToken() !== sessionToken) return;
            table.innerHTML = `<tr><td colspan="6" style="text-align:center;color:var(--text-sec);padding:40px;">Ошибка: ${esc(e.message)}</td></tr>`;
        }
    }
}

// Read-only cards deliberately use the already authorized list response.
function workspaceCardFields(fields) {
    return '<dl class="workspace-record-fields">' + fields.map(([label, value]) =>
        '<div><dt>' + esc(label) + '</dt><dd>' + esc(value == null || value === '' ? '—' : value) + '</dd></div>'
    ).join('') + '</dl>';
}

function openWorkspaceUserCard(user) {
    if (!user || !getToken() || $('page-content').dataset.page !== 'users') return;
    const token = getToken();
    const isFired = !!user.is_fired;
    const canEdit = !isFired && hasPerm('users_edit');
    const status = isFired ? 'Уволен' : 'Активен';
    const canLinkMedbook = !isFired && ['ok','expiring','invalid'].includes(user.medbook_status);
    const payment = user.payment_type === 'fixed' ? 'Фиксированный оклад' : user.payment_type === 'hourly' ? 'Почасовая' : '—';
    openModal('Карточка сотрудника',
        `<div class="workspace-record-header"><div class="workspace-record-avatar">${esc((user.full_name || '?').charAt(0).toUpperCase())}</div><div><h3>${esc(user.full_name || '—')}</h3><p>${esc(user.position || 'Должность не указана')}</p></div><span class="tag ${isFired ? 'tag--amber' : 'tag--green'}">${status}</span></div>
        <h4 class="workspace-record-section">Основные сведения</h4>${workspaceCardFields([['Логин',user.login],['Табельный номер',user.personnel_number],['Должность',user.position],['Ресторан',user.restaurant_name],['Тип оплаты',payment],['Дата трудоустройства',user.hire_date]])}
        ${user.restaurant_key ? '<button class="btn btn--outline" type="button" id="workspace-user-restaurant">Открыть ресторан →</button>' : ''}
        ${canLinkMedbook ? '<button class="btn btn--outline" type="button" id="workspace-user-medbook">Медкнижка →</button>' : ''}`,
        `<button class="btn btn--ghost" onclick="closeModal()">Закрыть</button>${canEdit ? '<button type="button" class="btn btn--primary" id="workspace-user-edit">Редактировать</button>' : ''}`, {wide:true,drawer:true});
    const valid = () => token === getToken() && $('page-content').dataset.page === 'users';
    $('workspace-user-edit')?.addEventListener('click', () => {
        if (valid() && hasPerm('users_edit')) openEditUser(user.user_id);
    });
    $('workspace-user-medbook')?.addEventListener('click', () => {
        if (!valid()) return;
        closeModal(); navigate('medbooks', {userId:user.user_id});
    });
    $('workspace-user-restaurant')?.addEventListener('click', () => {
        if (!valid()) return;
        closeModal(); navigate('restaurants', {restaurantKey:user.restaurant_key});
    });
}

async function openAddUser() {
    let restaurants = [], positions = [], citizens = [];
    try {
        const r = await api('/api/admin/restaurants', {}); restaurants = (r.restaurants || []).filter(r => r.force_status !== 'closed' && String(r.key || '').trim().toLowerCase() !== 'office' && String(r.name || '').trim().toLocaleLowerCase('ru') !== 'офис');
        const p = await api('/api/admin/positions', {}); positions = (p.positions || []).filter(x => !x.is_archived);
        const c = await api('/api/admin/citizenships', {}); citizens = c.citizenships || [];
    } catch (e) {}

    openModal('Добавить сотрудника', `
        <div class="form-group"><label>ФИО</label><input class="form-input" id="user-full-name" placeholder="Иванов Иван Иванович"></div>
        <div class="form-group"><label>Пароль</label><input class="form-input" id="user-password" type="password"></div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Телефон</label><input class="form-input" id="user-phone"></div>
            <div class="form-group"><label>Дата рождения</label><input class="form-input" id="user-birth" placeholder="ДД.ММ.ГГГГ"></div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Должность</label><select class="form-select" id="user-position">${positions.map(p=>`<option value="${esc(p.name)}">${esc(p.name)}</option>`).join('')}</select></div>
            <div class="form-group"><label>Ресторан</label><select class="form-select" id="user-restaurant"><option value="">—</option>${restaurants.map(r=>`<option value="${esc(r.key)}">${esc(r.name)}</option>`).join('')}</select></div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Гражданство</label><select class="form-select" id="user-citizen">${citizens.map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('')}</select></div>
            <div class="form-group"><label>Дата трудоустройства</label><input class="form-input" id="user-hire" type="date"></div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Табельный номер</label><input class="form-input" id="user-persnum" placeholder="Например: 1024"></div>
            <div class="form-group"><label>Тип оплаты</label><select class="form-select" id="user-payment"><option value="hourly">Почасовая</option><option value="fixed">Фиксированный оклад</option></select></div>
        </div>
        <p id="user-guest-info" class="form-hint" hidden>Тайный гость получит доступ только к WOKKER CONTROL. Административные права не выдаются.</p>
        <div class="form-hint" id="user-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="user-save">Создать</button>`);

    const guestInfo = () => { $('user-guest-info').hidden = $('user-position').value.trim().toLocaleLowerCase('ru') !== 'тайный гость'; };
    $('user-position').addEventListener('change',guestInfo); guestInfo();
    $('user-save').addEventListener('click', async () => {
        const errEl = $('user-error'); errEl.textContent = '';
        const fn = $('user-full-name').value.trim();
        const pw = $('user-password').value;
        if (!fn || !pw) { errEl.textContent = 'Заполните ФИО и пароль'; return; }
        try {
            await api('/api/admin/user/create', {
                full_name: fn, password: pw, phone: $('user-phone').value.trim(),
                birth_date: $('user-birth').value.trim(), position: $('user-position').value,
                restaurant_key: $('user-restaurant').value, citizenship_id: $('user-citizen').value,
                hire_date: $('user-hire').value, personnel_number: $('user-persnum').value.trim(),
                payment_type: $('user-payment').value
            });
            clearCache();
            toast('Сотрудник создан', 'success'); closeModal(); loadUsers();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function openEditUser(uid) {
    let user, restaurants, positions, citizens;
    try {
        const uData = await api('/api/admin/user/get', { user_id: uid }); user = uData.user;
        const r = await api('/api/admin/restaurants', {}); restaurants = (r.restaurants || []).filter(r => r.force_status !== 'closed' && String(r.key || '').trim().toLowerCase() !== 'office' && String(r.name || '').trim().toLocaleLowerCase('ru') !== 'офис');
        const p = await api('/api/admin/positions', {}); positions = p.positions || [];
        const c = await api('/api/admin/citizenships', {}); citizens = c.citizenships || [];
    } catch (e) { toast('Ошибка: ' + e.message, 'error'); return; }

    openModal('Редактировать: ' + (user.full_name||''), `
        <div class="form-group"><label>Логин</label><input class="form-input" value="${esc(user.login||'')}" readonly></div>
        <div class="form-group"><label>ФИО</label><input class="form-input" id="ed-full-name" value="${esc(user.full_name||'')}"></div>
        <div class="form-group"><label>Новый пароль (оставьте пустым, если не нужно менять)</label><input class="form-input" id="ed-password" type="password"></div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Телефон</label><input class="form-input" id="ed-phone" value="${esc(user.phone||'')}"></div>
            <div class="form-group"><label>Дата рождения</label><input class="form-input" id="ed-birth" value="${esc(user.birth_date||'')}"></div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Должность</label><select class="form-select" id="ed-position">${positions.filter(p=>!p.is_archived).map(p=>`<option value="${esc(p.name)}" ${p.name===user.position?'selected':''}>${esc(p.name)}</option>`).join('')}</select></div>
            <div class="form-group"><label>Ресторан</label><select class="form-select" id="ed-restaurant"><option value="" ${restaurants.some(r=>r.key===user.restaurant_key)?'':'selected'}>${user.restaurant_key && !restaurants.some(r=>r.key===user.restaurant_key)?'Текущее назначение (недоступно)':'—'}</option>${restaurants.map(r=>`<option value="${esc(r.key)}" ${r.key===user.restaurant_key?'selected':''}>${esc(r.name)}</option>`).join('')}</select></div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Гражданство</label><select class="form-select" id="ed-citizen">${citizens.map(c=>`<option value="${c.id}" ${c.id===user.citizenship_id?'selected':''}>${esc(c.name)}</option>`).join('')}</select></div>
            <div class="form-group"><label>Дата трудоустройства</label><input class="form-input" id="ed-hire" type="date" value="${esc(user.hire_date||'')}"></div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Табельный номер</label><input class="form-input" id="ed-persnum" value="${esc(user.personnel_number||'')}"></div>
            <div class="form-group"><label>Тип оплаты</label><select class="form-select" id="ed-payment"><option value="hourly" ${user.payment_type==='hourly'?'selected':''}>Почасовая</option><option value="fixed" ${user.payment_type==='fixed'?'selected':''}>Фиксированный оклад</option></select></div>
        </div>
        ${isSuperAdmin() && !user.is_super_admin ? `<div class="form-group"><label style="display:flex;align-items:center;gap:8px;"><input type="checkbox" id="ed-isadmin" ${user.is_admin?'checked':''}> Права администратора</label></div>` : ''}
        ${(isSuperAdmin() || isHR()) && !user.is_super_admin && !user.is_fired ? `<div class="form-group" id="ed-guest-control-group" hidden><label style="display:flex;align-items:center;gap:8px;"><input type="checkbox" id="ed-guest-control" ${user.permissions?.control_access===true?'checked':''}> Доступ к WOKKER CONTROL</label><p class="form-hint">Разрешает вход тайному гостю и назначение проверок. Не выдаёт права администратора.</p></div>` : ''}
        ${isSuperAdmin() && !user.is_fired ? (user.is_super_admin ? `<div class="form-group"><label style="display:flex;align-items:center;gap:8px;"><input type="checkbox" checked disabled> CONTROL: просмотр и скачивание чеков</label><p class="form-hint">Полный доступ по роли супер-администратора.</p></div>` : `<div class="form-group"><label style="display:flex;align-items:center;gap:8px;"><input type="checkbox" id="ed-receipts" ${workspaceAssignedPermission(user.permissions,"control_receipts_view")?'checked':''}> CONTROL: просмотр и скачивание чеков</label><p class="form-hint">Отдельное право. Не предоставляет вход в CONTROL или доступ к другим ресторанам.</p></div>`) : ''}
        <div class="form-hint" id="ed-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="ed-save">Сохранить</button>`);

    const wasGuest = String(user.position||'').trim().toLocaleLowerCase('ru') === 'тайный гость';
    const guestSelected = () => $('ed-position').value.trim().toLocaleLowerCase('ru') === 'тайный гость';
    const refreshGuestControl = () => {
        const group=$('ed-guest-control-group'), access=$('ed-guest-control');
        if(!group || !access)return;
        group.hidden=!guestSelected();
        if(guestSelected() && !wasGuest)access.checked=true;
    };
    $('ed-position').addEventListener('change',refreshGuestControl);
    refreshGuestControl();
    $('ed-save').addEventListener('click', async () => {
        const errEl = $('ed-error'); errEl.textContent = '';
        const updates = {
            full_name: $('ed-full-name').value.trim(),
            phone: $('ed-phone').value.trim(), birth_date: $('ed-birth').value.trim(),
            position: $('ed-position').value,
            citizenship_id: $('ed-citizen').value, hire_date: $('ed-hire').value,
            personnel_number: $('ed-persnum').value.trim(), payment_type: $('ed-payment').value,
        };
        const selectedRestaurant = $('ed-restaurant').value;
        const originalRestaurant = user.restaurant_key || '';
        if (selectedRestaurant !== originalRestaurant && (selectedRestaurant || restaurants.some(r=>r.key===originalRestaurant))) {
            updates.restaurant_key = selectedRestaurant;
        }
        const pw = $('ed-password').value; if (pw) updates.password = pw;
        if (isSuperAdmin() && !user.is_super_admin && $('ed-isadmin').checked!==!!user.is_admin) updates.is_admin = $('ed-isadmin').checked;
        if (guestSelected() && $('ed-guest-control')) updates.guest_control_access = $('ed-guest-control').checked;
        if ($('ed-receipts') && $('ed-receipts').checked!==workspaceAssignedPermission(user.permissions,'control_receipts_view')) updates.control_receipts_view=$('ed-receipts').checked;
        try {
            await api('/api/admin/user/update', { user_id: uid, updates });
            clearCache();
            toast('Сохранено', 'success'); closeModal(); loadUsers();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function fireUser(uid, name) {
    if (!confirm(`Уволить ${name}?`)) return;
    try { await api('/api/admin/user/fire', { user_id: uid }); clearCache(); toast('Сотрудник уволен', 'success'); loadUsers(); }
    catch (e) { toast('Ошибка: ' + e.message, 'error'); }
}

async function restoreUser(uid) {
    if (!confirm('Восстановить сотрудника?')) return;
    try { await api('/api/admin/user/restore', { user_id: uid }); clearCache(); toast('Сотрудник восстановлен', 'success'); loadUsers(); }
    catch (e) { toast('Ошибка: ' + e.message, 'error'); }
}

// ═══════════════════════════════════════════
// MEDBOOKS
// ═══════════════════════════════════════════
let _medTab = 'staff';
async function loadMedbooks(options = {}) {
    const root = $('page-content');
    const token = getToken();
    const marker = document.createElement('div');
    marker.className = 'loading'; marker.textContent = 'Загрузка...';
    root.replaceChildren(marker);
    let data;
    try {
        data = await api('/api/admin/medbooks', {});
    } catch (e) {
        if (marker.isConnected && token === getToken() && !['unauthorized','fired'].includes(e.message))
            root.innerHTML = '<div class="empty">' + (e.message === 'forbidden' ? 'Нет доступа к медицинским книжкам' : 'Ошибка: ' + esc(e.message)) + '</div>';
        return;
    }
    if (!marker.isConnected || token !== getToken()) return;
    let selectedUid = options?.userId == null ? null : String(options.userId);
    const requestedStatus=['ok','invalid','expiring'].includes(options?.status)?options.status:'all';
    if (selectedUid !== null || requestedStatus!=='all') _medTab = 'staff';
    _medTab = _medTab || 'staff';
    let statusFilter = requestedStatus, search = '', restaurantFilter = '', priority = false, reasonFilter = '';
    const canEdit = hasPerm('medbook_edit');

    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header" style="display:flex; justify-content:space-between; align-items:flex-end; border-bottom:none; margin-bottom:20px; padding-bottom:0;">
                <div class="subtabs" style="margin-bottom:0; border:none; padding:0; background:transparent;">
                    <button class="subtab ${_medTab==='staff'?'active':''}" data-mt="staff">Сотрудники</button>
                    <button class="subtab ${_medTab==='doctors'?'active':''}" data-mt="doctors">Врачи</button>
                    <button class="subtab ${_medTab==='tests'?'active':''}" data-mt="tests">Анализы</button>
                    <button class="subtab ${_medTab==='vaccines'?'active':''}" data-mt="vaccines">Прививки</button>
                </div>
            </div>
            <div id="med-content"></div>
        </div>`;

    document.querySelectorAll('[data-mt]').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('[data-mt]').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            _medTab = btn.dataset.mt;
            renderMedContent(data);
        });
    });

    renderMedContent(data);

    function renderMedContent(d) {
        if (_medTab === 'staff') {
            const users = d.users || [];
            const ok = users.filter(u => u.medbook_status === 'ok').length;
            const exp = users.filter(u => u.medbook_status === 'expiring').length;
            const inv = users.filter(u => u.medbook_status === 'invalid').length;
            const statuses = {ok:['tag--green','Действительна'],expiring:['tag--amber','Скоро истекает'],invalid:['tag--pink','Недействительна']};
            const reasonLabels={missing:'Не заполнено',expired:'Просрочено',invalid_date:'Некорректная дата'};
            const restaurants = [...new Set(users.map(u => u.restaurant_name || ''))].filter(Boolean).sort((a,b)=>a.localeCompare(b,'ru'));
            $('med-content').innerHTML = `
                <div class="workspace-doc-header"><div><h3>Контроль медицинских книжек</h3><p>Статусы рассчитаны сервером. В выборке — доступные вам сотрудники.</p></div><button type="button" class="btn btn--outline" id="med-refresh">Обновить</button></div>
                <div class="workspace-doc-stats" aria-label="Фильтр по состоянию">
                    ${[['all','Все сотрудники',users.length],['invalid','Недействительны',inv],['expiring','Скоро истекают',exp],['ok','Действительны',ok]].map(([key,label,count])=>`<button type="button" class="workspace-doc-stat" data-med-status="${key}" aria-pressed="${statusFilter===key}"><span>${label}</span><strong>${count}</strong></button>`).join('')}
                </div>
                <div class="workspace-doc-toolbar">
                    <select class="form-select" id="med-reason" aria-label="Причина недействительности"><option value="">Все причины</option>${Object.entries(reasonLabels).map(([key,label])=>`<option value="${key}" ${key===reasonFilter?'selected':''}>${label} (${users.filter(u=>Array.isArray(u.medbook_issue_reasons)&&u.medbook_issue_reasons.includes(key)).length})</option>`).join('')}</select>
                    <input class="form-input" id="med-search" type="search" placeholder="Поиск по ФИО, должности" aria-label="Поиск сотрудников" value="${esc(search)}">
                    <select class="form-select" id="med-restaurant" aria-label="Ресторан"><option value="">Все рестораны</option>${restaurants.map(r=>`<option value="${esc(r)}" ${r===restaurantFilter?'selected':''}>${esc(r)}</option>`).join('')}</select>
                    <label><input id="med-priority" type="checkbox" ${priority?'checked':''}> Сначала проблемные</label>
                    <button class="btn btn--sm btn--ghost" id="med-reset" type="button">Сбросить</button>
                </div>
                <div class="workspace-doc-meta"><output id="med-count" aria-live="polite"></output><span id="med-scope"></span></div>
                <div class="table-wrap">
                    <table class="t"><thead><tr><th>ФИО</th><th>Должность</th><th>Ресторан</th><th>Статус</th><th>Действия</th></tr></thead>
                    <tbody id="med-users-table"></tbody></table>
                </div>`;
            const body = $('med-users-table');
            const renderRows = () => {
                if (!body.isConnected || token !== getToken()) return;
                const q = search.trim().toLocaleLowerCase('ru');
                const filtered = users.filter(u =>
                    (selectedUid === null || String(u.user_id) === selectedUid) &&
                    (statusFilter === 'all' || u.medbook_status === statusFilter) &&
                    (!reasonFilter || (Array.isArray(u.medbook_issue_reasons) && u.medbook_issue_reasons.includes(reasonFilter))) &&
                    (!restaurantFilter || u.restaurant_name === restaurantFilter) &&
                    (!q || [u.full_name,u.position].some(v=>String(v||'').toLocaleLowerCase('ru').includes(q)))
                );
                if (priority) {
                    const order = {invalid:0,expiring:1,ok:2};
                    filtered.sort((a,b)=>(order[a.medbook_status]??3)-(order[b.medbook_status]??3));
                }
                $('med-count').textContent = 'Показано ' + filtered.length + ' из ' + users.length;
                $('med-scope').textContent = selectedUid === null ? '' : 'Выбран сотрудник · Сбросить для всех';
                body.innerHTML = filtered.map((u,i)=>{
                    const [st,tx] = statuses[u.medbook_status] || ['','Нет данных'];
                    return `<tr><td><div class="name-cell"><div class="avatar" style="background:${getAvatarGradient(i)}">${esc((u.full_name||'?').charAt(0).toUpperCase())}</div>${esc(u.full_name||'—')}</div></td>
                        <td>${esc(u.position||'—')}</td><td>${esc(u.restaurant_name||'—')}</td><td><span class="tag ${st}">${tx}</span>${Array.isArray(u.medbook_issue_reasons)?u.medbook_issue_reasons.filter(key=>Object.hasOwn(reasonLabels,key)).map(key=>`<small class="workspace-med-reason">${reasonLabels[key]}</small>`).join(''):''}</td>
                        <td>${canEdit ? `<button type="button" class="btn btn--sm btn--outline" data-med-edit="${i}">Изменить</button>` : ''}</td></tr>`;
                }).join('') || '<tr><td colspan="5" class="empty">Нет доступных сотрудников по выбранным условиям</td></tr>';
                body.querySelectorAll('[data-med-edit]').forEach(btn=>btn.addEventListener('click',()=>{
                    if (body.isConnected && token===getToken() && hasPerm('medbook_edit')) openEditMedbook(filtered[Number(btn.dataset.medEdit)].user_id);
                }));
                root.querySelectorAll('[data-med-status]').forEach(btn=>btn.setAttribute('aria-pressed',String(btn.dataset.medStatus===statusFilter)));
            };
            root.querySelectorAll('[data-med-status]').forEach(btn=>btn.addEventListener('click',()=>{statusFilter=btn.dataset.medStatus;renderRows();}));
            $('med-reason').addEventListener('change',e=>{reasonFilter=e.target.value;renderRows();});
            $('med-search').addEventListener('input',e=>{search=e.target.value;renderRows();});
            $('med-restaurant').addEventListener('change',e=>{restaurantFilter=e.target.value;renderRows();});
            $('med-priority').addEventListener('change',e=>{priority=e.target.checked;renderRows();});
            $('med-reset').addEventListener('click',()=>{
                selectedUid=null;statusFilter='all';search='';restaurantFilter='';priority=false;reasonFilter='';$('med-reason').value='';
                $('med-search').value='';$('med-restaurant').value='';$('med-priority').checked=false;renderRows();
            });
            $('med-refresh').addEventListener('click',()=>navigate('medbooks',{userId:selectedUid,status:statusFilter}));
            renderRows();
        } else {
            const typeMap = { doctors: 'doctor', tests: 'test', vaccines: 'vaccine' };
            const typeLabel = { doctors: 'Врач', tests: 'Анализ', vaccines: 'Вакцина' };
            const list = d[_medTab] || [];
            const canManage = hasPerm('medbook_edit') || hasPerm({doctors:'medbook_doctors_manage',tests:'medbook_tests_manage',vaccines:'medbook_vaccines_manage'}[_medTab]);
            const type = typeMap[_medTab];
            $('med-content').innerHTML = `
                <div style="margin-bottom:16px;">
                    ${canManage ? `<button class="btn btn--primary" onclick="openAddMedDir('${type}')">Добавить ${typeLabel[_medTab].toLowerCase()}</button>` : ''}
                </div>
                <div class="table-wrap">
                    <table class="t"><thead><tr><th>Название</th><th>Срок (мес)</th><th>Обяз.</th><th>Действия</th></tr></thead>
                    <tbody>${list.map(item => `<tr>
                        <td style="font-weight:600;">${esc(item.name)}</td><td>${item.validity_months||'—'}</td>
                        <td>${item.required ? '<span class="tag tag--green">Да</span>' : '<span class="tag tag--amber">Нет</span>'}</td>
                        <td>
                            <div style="display:flex; gap:8px; white-space:nowrap;">
                                ${canManage ? `<button class="btn btn--sm btn--outline" onclick="editMedDirItem(${item.id},'${type}','${esc(item.name)}',${item.validity_months||0},${item.required})">Изменить</button>
                                <button class="btn btn--sm btn--outline-danger" onclick="deleteMedDirItem('${type}',${item.id})">Удалить</button>` : ''}
                            </div>
                        </td>
                    </tr>`).join('') || '<tr><td colspan="4" style="text-align:center;padding:40px;">Пусто</td></tr>'}</tbody></table></div>`;
        }
    }
}

async function openEditMedbook(uid) {
    if (!hasPerm('medbook_edit')) { toast('Нет права', 'error'); return; }
    const sessionToken = getToken(), initialRevision = workspaceFormRevision;
    let user, medbook, doctors = [], tests = [], vaccines = [];
    try {
        const d = await api('/api/admin/medbook/get', { user_id: uid });
        if (sessionToken !== getToken() || initialRevision !== workspaceFormRevision) return;
        user = d.user; medbook = d.medbook || {}; doctors = d.doctors || []; tests = d.tests || []; vaccines = d.vaccines || [];
    } catch (e) { toast('Ошибка: ' + e.message, 'error'); return; }

    const renderSection = (list, source) => list.map(item => {
        const dateStr = (medbook[source] && medbook[source][item.id]) || '';
        return `<div class="form-group"><label>${esc(item.name)}${item.required ? ' *' : ''}</label>
            <input class="form-input med-date" data-src="${source}" data-id="${item.id}" value="${esc(dateStr)}" placeholder="ДД.ММ.ГГГГ">
            <div class="form-hint med-status" data-msrc="${source}" data-mid="${item.id}"></div></div>`;
    }).join('');

    openModal('Медкнижка: ' + (user.full_name||''), `
        <div style="margin-bottom:20px; font-size:15px;"><strong>${esc(user.full_name||'—')}</strong> — ${esc(user.position||'')}</div>
        <div class="form-hint" style="margin-bottom:12px; color:var(--primary);">Формат даты: ДД.ММ.ГГГГ</div>
        <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:20px;">
            <div><h4 style="margin-bottom:12px;color:var(--primary); font-size:14px;">Врачи</h4>${renderSection(doctors, 'doctors')}</div>
            <div><h4 style="margin-bottom:12px;color:var(--blue); font-size:14px;">Анализы</h4>${renderSection(tests, 'tests')}</div>
            <div><h4 style="margin-bottom:12px;color:var(--green); font-size:14px;">Прививки</h4>${renderSection(vaccines, 'vaccines')}</div>
        </div>
        <div class="form-hint error" id="med-error"></div>
        <section id="medical-documents" style="margin-top:24px;padding-top:16px;border-top:1px solid var(--border);">
            <h4>Медицинские документы</h4>
            <p class="form-hint">PDF, JPEG, PNG до 10 МБ. Документы сохраняются отдельно от дат медкнижки.</p>
            <div class="form-group"><label for="medical-scan-reference">Обследование</label>
                <select class="form-select" id="medical-scan-reference"><option value="">Общий документ</option></select>
            </div>
            <div id="medical-scan-replacement" class="form-hint" hidden></div>
            <div class="workspace-view-toolbar">
                <input class="form-input" type="file" id="medical-scan-file" accept="application/pdf,image/jpeg,image/png" aria-label="Выбрать медицинский документ">
                <button type="button" class="btn btn--primary" id="medical-scan-upload">Загрузить скан</button>
                <button type="button" class="btn btn--ghost" id="medical-scan-refresh">Обновить</button>
                <button type="button" class="btn btn--ghost" id="medical-scan-cancel-replace" hidden>Отменить замену</button>
            </div>
            <label><input type="checkbox" id="medical-scan-history"> Показать предыдущие версии</label>
            <div id="medical-scan-status" class="form-hint" aria-live="polite"></div>
            <div id="medical-scan-list"></div>
        </section>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="med-save">Сохранить</button>`);

    bindMedicalDocuments(uid, sessionToken, {doctor: doctors, test: tests, vaccine: vaccines});

    $('med-save').addEventListener('click', async () => {
        const errEl = $('med-error'); errEl.textContent = '';
        const mb = { doctors: {}, tests: {}, vaccines: {} };
        document.querySelectorAll('.med-date').forEach(inp => {
            const src = inp.dataset.src, id = inp.dataset.id, val = inp.value.trim();
            if (val) { if (!mb[src]) mb[src] = {}; mb[src][id] = val; }
        });
        try {
            await api('/api/admin/medbook/save', { user_id: uid, medbook: mb });
            clearCache();
            toast('Медкнижка сохранена', 'success'); closeModal(); loadMedbooks();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function openAddMedDir(type) {
    const labels = { doctor:'Врача', test:'Анализ', vaccine:'Вакцину' };
    openModal(`Добавить ${labels[type]}`, `
        <div class="form-group"><label>Название</label><input class="form-input" id="med-dir-name" maxlength="100"></div>
        <div class="form-group"><label>Срок действия (месяцев)</label><input class="form-input" id="med-dir-months" type="number" value="12" min="1" max="120"></div>
        <label style="display:flex;align-items:center;gap:8px;margin-bottom:16px;cursor:pointer;"><input type="checkbox" id="med-dir-required" checked> <span>Обязательный</span></label>
        <div class="form-hint" id="med-dir-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="med-dir-save">Сохранить</button>`);
    $('med-dir-save').addEventListener('click', async () => {
        const errEl = $('med-dir-error'); errEl.textContent = '';
        const name = $('med-dir-name').value.trim();
        if (!name) { errEl.textContent = 'Введите название'; return; }
        try {
            await api('/api/admin/medbook/reference/add', { type, name, validity_months: parseInt($('med-dir-months').value)||12, required: $('med-dir-required').checked });
            clearCache();
            toast('Добавлено', 'success'); closeModal(); loadMedbooks();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function editMedDirItem(id, type, name, months, required) {
    const labels = { doctor:'Врача', test:'Анализ', vaccine:'Вакцину' };
    openModal(`Редактировать ${labels[type]}`, `
        <div class="form-group"><label>Название</label><input class="form-input" id="ed-med-dir-name" value="${esc(name)}" maxlength="100"></div>
        <div class="form-group"><label>Срок (месяцев)</label><input class="form-input" id="ed-med-dir-months" type="number" value="${months}" min="1" max="120"></div>
        <label style="display:flex;align-items:center;gap:8px;margin-bottom:16px;cursor:pointer;"><input type="checkbox" id="ed-med-dir-required" ${required?'checked':''}> <span>Обязательный</span></label>
        <div class="form-hint" id="ed-med-dir-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="ed-med-dir-save">Сохранить</button>`);
    $('ed-med-dir-save').addEventListener('click', async () => {
        const errEl = $('ed-med-dir-error'); errEl.textContent = '';
        const nameVal = $('ed-med-dir-name').value.trim();
        if (!nameVal) { errEl.textContent = 'Введите название'; return; }
        try {
            await api('/api/admin/medbook/reference/update', { type, id, name: nameVal, validity_months: parseInt($('ed-med-dir-months').value)||12, required: $('ed-med-dir-required').checked });
            clearCache();
            toast('Сохранено', 'success'); closeModal(); loadMedbooks();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function deleteMedDirItem(type, id) {
    if (!confirm('Удалить?')) return;
    try { await api('/api/admin/medbook/reference/delete', { type, id }); clearCache(); toast('Удалено', 'success'); loadMedbooks(); }
    catch (e) { toast('Ошибка: ' + e.message, 'error'); }
}

// ═══════════════════════════════════════════
// NEWS & STANDARDS HELPERS
// ═══════════════════════════════════════════
let _uploadedNewsImageUrl = '';
let _uploadedStandardImageUrl = '';
let _uploadedStandardFileUrl = '';
let _uploadedStandardFileName = '';
let _tableHeaders = [];
let _tableRows = [];
const STANDARD_GROUPS = ['Пищевая Безопасность', 'Касса', 'Горячий цех', 'Холодный цех', 'Общее'];

function cleanHTML(html) {
    if (!html) return '';
    const allowed = new Set([
        'P','BR','DIV','SPAN','B','STRONG','I','EM','U','H1','H2','H3','H4','H5','H6',
        'UL','OL','LI','TABLE','THEAD','TBODY','TR','TH','TD','BLOCKQUOTE','FONT'
    ]);
    const styles = new Set([
        'color','background-color','font-size','font-weight','font-style','font-family',
        'text-align','text-decoration','line-height','white-space','margin','margin-top',
        'margin-bottom','padding','padding-left','text-indent'
    ]);
    const discarded = new Set(['SCRIPT','STYLE','IFRAME','OBJECT','EMBED','FORM','TEMPLATE','SVG','MATH']);
    const template = document.createElement('template');
    template.innerHTML = String(html);
    function rebuild(node) {
        if (node.nodeType === Node.TEXT_NODE) return document.createTextNode(node.textContent || '');
        const fragment = document.createDocumentFragment();
        if (node.nodeType !== Node.ELEMENT_NODE) return fragment;
        const tag = node.tagName.toUpperCase();
        if (node.namespaceURI !== 'http://www.w3.org/1999/xhtml' || discarded.has(tag)) return fragment;
        const el = allowed.has(tag) ? document.createElement(tag.toLowerCase()) : fragment;
        if (allowed.has(tag)) {
            for (const property of styles) {
                const value = node.style.getPropertyValue(property);
                if (!value || /[<>\\]/.test(value) || /url\s*\(|expression\s*\(|@import/i.test(value)) continue;
                el.style.setProperty(property, value);
            }
            if (tag === 'FONT') {
                const color = node.getAttribute('color') || '';
                if (/^(?:#[0-9a-f]{3,8}|[a-z]{1,24}|rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\))$/i.test(color)) {
                    el.style.setProperty('color', color);
                }
            }
            if (tag === 'TD' || tag === 'TH') {
                for (const attr of ['colspan', 'rowspan']) {
                    const value = node.getAttribute(attr) || '';
                    if (/^[1-9]\d{0,2}$/.test(value)) el.setAttribute(attr, value);
                }
            }
        }
        for (const child of node.childNodes) el.appendChild(rebuild(child));
        return el;
    }
    const result = document.createElement('div');
    for (const child of template.content.childNodes) result.appendChild(rebuild(child));
    return result.innerHTML.trim();
}

// Convert Word clipboard class-based text colors into inline styles before insertion.
function preserveStandardClipboardColors(html) {
    if (!html || !/<style\b/i.test(html)) return html;
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const colors = new Map();
    doc.querySelectorAll('style').forEach(style => {
        const ruleRe = /([^{}]+)\{([^{}]*)\}/g;
        let match;
        while ((match = ruleRe.exec(style.textContent || ''))) {
            const declaration = match[2].match(/(?:^|;)\s*color\s*:\s*(#[0-9a-fA-F]{3,8}|rgba?\([^;)]*\)|[a-zA-Z]{1,24})\s*(?:!important)?\s*(?:;|$)/i);
            if (!declaration) continue;
            match[1].split(',').forEach(selector => {
                selector = selector.trim();
                const classMatch = selector.match(/^(?:[a-zA-Z][\\w-]*)?\\.([a-zA-Z_][\\w-]*)$/);
                if (classMatch) colors.set(classMatch[1], declaration[1]);
            });
        }
        style.remove();
    });
    doc.body.querySelectorAll('*').forEach(el => {
        for (const cls of el.classList) {
            if (colors.has(cls) && !el.style.color) el.style.color = colors.get(cls);
        }
    });
    return doc.body.innerHTML;
}

function bindStandardDocxImport() {
    const editor = $('std-body');
    const fileInput = $('std-docx-file');
    const button = $('std-docx-import');
    if (!editor || !fileInput || !button) return;
    button.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', async () => {
        const file = fileInput.files?.[0];
        if (!file) return;
        if (!file.name.toLowerCase().endsWith('.docx') || file.size > 3 * 1024 * 1024) {
            toast('Выберите файл Word .docx размером до 3 МБ', 'error');
            fileInput.value = '';
            return;
        }
        if (editor.innerText.trim() && !confirm('Заменить текущий текст содержимым Word?')) {
            fileInput.value = '';
            return;
        }
        const form = new FormData();
        form.append('file', file);
        button.disabled = true;
        try {
            const response = await fetch('/api/admin/standard/import-docx', {
                method: 'POST', headers: { 'X-Token': getToken() }, body: form
            });
            const data = await response.json();
            if (!response.ok || !data.ok) throw new Error(data.error || 'Ошибка импорта Word');
            editor.innerHTML = cleanHTML(data.html);
            toast('Документ Word импортирован. Проверьте текст и нажмите «Сохранить».', 'success');
        } catch (err) {
            toast(err.message || 'Ошибка импорта Word', 'error');
        } finally {
            button.disabled = false;
            fileInput.value = '';
        }
    });
}

function bindStandardRichPaste() {
    const editor = $('std-body');
    if (!editor) return;
    editor.addEventListener('paste', event => {
        const html = event.clipboardData?.getData('text/html') || '';
        if (!/<style\b/i.test(html)) return;
        event.preventDefault();
        document.execCommand('insertHTML', false, cleanHTML(preserveStandardClipboardColors(html)));
    });
}

function parsePastedTableData(rawText, htmlData) {
    if (htmlData && htmlData.includes('<table')) {
        try {
            const doc = new DOMParser().parseFromString(htmlData, 'text/html');
            const trs = Array.from(doc.querySelectorAll('tr'));
            const parsed = trs.map(tr => Array.from(tr.querySelectorAll('th, td')).map(c => (c.textContent || '').trim()));
            if (parsed.length > 0 && parsed[0].length > 0) {
                const maxCols = Math.max(...parsed.map(r => r.length));
                const headers = parsed[0].map((h, i) => h || `Колонка ${i + 1}`);
                while (headers.length < maxCols) headers.push(`Колонка ${headers.length + 1}`);
                const rows = parsed.slice(1).map(r => {
                    const row = [];
                    for (let i = 0; i < maxCols; i++) row.push(r[i] || '');
                    return row;
                });
                return { headers, rows: rows.length ? rows : [Array(maxCols).fill('')] };
            }
        } catch (e) {}
    }

    const lines = String(rawText || '').split(/\r?\n/).map(l => l.trimEnd()).filter(l => l.trim().length > 0);
    if (!lines.length) return null;
    const delim = lines[0].includes('\t') ? '\t' : (lines[0].includes(';') ? ';' : null);
    if (!delim) return null;

    const matrix = lines.map(l => l.split(delim).map(cell => cell.trim()));
    const maxCols = Math.max(...matrix.map(r => r.length));
    if (maxCols < 2) return null;

    const headers = matrix[0].map((h, i) => h || `Колонка ${i + 1}`);
    while (headers.length < maxCols) headers.push(`Колонка ${headers.length + 1}`);
    const rows = matrix.slice(1).map(r => {
        const row = [];
        for (let i = 0; i < maxCols; i++) row.push(r[i] || '');
        return row;
    });
    return { headers, rows: rows.length ? rows : [Array(maxCols).fill('')] };
}

function bindTablePasteHandler() {
    const pasteArea = $('paste-table-area');
    if (!pasteArea) return;
    const applyParsed = (rawText, htmlData) => {
        const result = parsePastedTableData(rawText, htmlData);
        if (!result) return false;
        _tableHeaders = result.headers;
        _tableRows = result.rows;
        const container = $('table-editor-container');
        if (container) container.innerHTML = renderTableEditor(_tableHeaders, _tableRows);
        toast('Таблица распознана и загружена в редактор', 'success');
        return true;
    };

    pasteArea.addEventListener('paste', e => {
        const text = e.clipboardData?.getData('text/plain') || '';
        const html = e.clipboardData?.getData('text/html') || '';
        if (applyParsed(text, html)) {
            setTimeout(() => { pasteArea.value = ''; }, 0);
        }
    });

    pasteArea.addEventListener('input', () => {
        if (!pasteArea.value.trim()) return;
        const result = parsePastedTableData(pasteArea.value, '');
        if (result) {
            _tableHeaders = result.headers;
            _tableRows = result.rows;
            const container = $('table-editor-container');
            if (container) container.innerHTML = renderTableEditor(_tableHeaders, _tableRows);
        }
    });
}

// ═══════════════════════════════════════════
// NEWS
// ═══════════════════════════════════════════

function workspaceBatchToolbar() {
    return '<div class="workspace-batch-toolbar"><label><input type="checkbox" id="wk-batch-all"> Выбрать до 100</label><span id="wk-batch-count" aria-live="polite">Выбрано: 0</span><button type="button" class="btn btn--sm btn--outline-success" data-wk-batch-action="approve" disabled>Принять выбранные</button><button type="button" class="btn btn--sm btn--outline-danger" data-wk-batch-action="reject" disabled>Отклонить выбранные</button></div><p id="wk-batch-status" role="status" class="workspace-batch-status"></p>';
}
function bindWorkspaceBatchModeration(kind) {
    const root=$('page-content'), all=$('wk-batch-all');
    if(!all||!canPublish())return;
    const token=getToken(), count=$('wk-batch-count'), notice=$('wk-batch-status');
    const boxes=[...root.querySelectorAll('[data-wk-batch-id]')];
    const actions=[...root.querySelectorAll('[data-wk-batch-action]')];
    const selected=()=>boxes.filter(b=>b.checked).map(b=>Number(b.dataset.wkBatchId));
    let busy=false;
    const active=()=>all.isConnected&&token===getToken()&&canPublish();
    const update=()=>{
        if(!active())return;
        const n=selected().length;
        count.textContent='Выбрано: '+n;
        all.checked=n===Math.min(100,boxes.length)&&n>0;
        all.indeterminate=n>0&&!all.checked;
        all.disabled=busy;
        boxes.forEach(b=>b.disabled=busy||(!b.checked&&n>=100));
        actions.forEach(b=>b.disabled=busy||!n||n>100);
    };
    all.addEventListener('change',()=>{boxes.forEach((b,i)=>b.checked=all.checked&&i<100);update();});
    boxes.forEach(b=>b.addEventListener('change',update));
    actions.forEach(button=>button.addEventListener('click',async()=>{
        if(!active()||busy)return;
        const ids=selected(),action=button.dataset.wkBatchAction;
        if(!ids.length||ids.length>100||!confirm((action==='approve'?'Принять':'Отклонить')+' выбранные материалы ('+ids.length+')?'))return;
        busy=true;update();notice.textContent='Выполняется…';
        const individual=[...root.querySelectorAll('[data-wk-batch-single]')];
        individual.forEach(b=>b.disabled=true);
        try{
            const res=await api('/api/admin/content/moderate-batch',{kind,action,ids});
            if(!active())return;
            if(res.ok!==true||res.updated!==ids.length)throw Error('Неподтверждённый результат');
            clearCache();
            toast('Обработано: '+res.updated,'success');
            navigate(kind==='news'?'news':'standards');
        }catch(e){
            if(active()){
                notice.textContent='Не удалось подтвердить обработку. Обновите список перед повтором: '+e.message;
                // Do not retry an uncertain request automatically.
                const refresh=document.createElement('button');refresh.type='button';refresh.className='btn btn--sm btn--outline';refresh.textContent='Обновить список';
                refresh.addEventListener('click',()=>{if(active()){clearCache();navigate(kind==='news'?'news':'standards');}});
                notice.append(document.createTextNode(' '),refresh);
            }
        }
        // Keep this selection locked until refresh, including on an uncertain network result.
    }));
    update();
}

async function loadNews() {
    const token=getToken(), root=$('page-content'), marker=root.firstElementChild;
    const data = await cachedApi('/api/admin/news', {});
    if(token!==getToken()||!marker?.isConnected||root.dataset.page!=='news')return;
    const all = data.news || [];
    const pending = all.filter(n => n.status === 'pending');
    const others = all.filter(n => n.status !== 'pending');
    const canCreate = hasPerm('news_write') || hasPerm('news_suggest') || canPublish();
    const canEdit = hasPerm('news_edit');
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header">
                <div class="neu-card__header-title">Новости</div>
                ${canCreate ? '<button class="btn btn--primary" onclick="openAddNews()">Создать</button>' : ''}
            </div>
            ${canPublish() && pending.length ? `
                <div style="background:var(--yellow-bg); border:1px solid #fde68a; border-radius:8px; padding:16px; margin-bottom:24px;">
                    <strong style="color:var(--yellow); font-size:14px;">На модерации: ${pending.length}</strong>
                    ${workspaceBatchToolbar()}
                    <div style="display:flex;flex-direction:column;gap:8px;margin-top:12px;">
                        ${pending.map(n => `
                            <div style="display:flex;gap:12px;align-items:center;padding:12px;background:var(--bg-card);border:1px solid var(--border);border-radius:6px;box-shadow:var(--shadow-sm);">
                                <input type="checkbox" data-wk-batch-id="${Number(n.id)}" aria-label="Выбрать: ${esc(n.title||'Материал')}">
                                <div style="flex:1;"><strong style="font-size:14px;">${esc(n.title)}</strong><br><span style="font-size:12px;color:var(--text-sec);">${esc(n.proposed_by||'')} · ${fmtDate(n.created_at)}</span></div>
                                <button class="btn btn--sm btn--outline-success" data-wk-batch-single onclick="approveNews(${n.id})">Принять</button>
                                <button class="btn btn--sm btn--outline-danger" data-wk-batch-single onclick="rejectNews(${n.id})">Отклонить</button>
                            </div>`).join('')}
                    </div>
                </div>` : ''}
            <div class="table-wrap">
                <table class="t"><thead><tr><th>Фото</th><th>Заголовок</th><th>Автор</th><th>Дата</th><th>Статус</th><th>Действия</th></tr></thead>
                <tbody id="news-table">${others.map(n => {
                    const st = n.status==='published'?'tag--green':n.status==='scheduled'?'tag--blue':'tag--amber';
                    const tx = n.status==='published'?'Опубликована':n.status==='scheduled'?'Запланирована':'На модерации';
                    let acts = '';
                    if (n.status==='pending' && canPublish()) acts += `<button class="btn btn--sm btn--outline-success" onclick="approveNews(${n.id})">Принять</button>`;
                    if (n.status==='pending' && canPublish()) acts += `<button class="btn btn--sm btn--outline-danger" style="margin-left:8px;" onclick="rejectNews(${n.id})">Отклонить</button>`;
                    if (canEdit) acts += `<button class="btn btn--sm btn--outline" style="margin-left:8px;" onclick="openNewsEdit(${n.id})">Изменить</button>`;
                    if (canEdit && n.status !== 'pending') acts += `<button class="btn btn--sm btn--outline-danger" style="margin-left:8px;" onclick="deleteNews(${n.id})">Удалить</button>`;
                    return `<tr><td style="text-align:center;">${n.image_url ? `<img data-protected-media="${esc(getFileUrl(n.image_url))}" style="width:48px;height:48px;object-fit:cover;border-radius:6px;box-shadow:var(--shadow-sm);">` : '<span style="color:var(--text-sec);">—</span>'}</td>
                        <td style="font-weight:600;">${esc(n.title||'—')}</td><td>${esc(n.proposed_by||'—')}</td><td style="color:var(--text-sec);">${fmtDate(n.created_at)}</td><td><span class="tag ${st}">${tx}</span></td><td>${acts}</td></tr>`;
                }).join('') || '<tr><td colspan="6" style="text-align:center;padding:40px;">Нет новостей</td></tr>'}</tbody></table>
            </div>
        </div>`;
    bindWorkspaceBatchModeration('news');
}


function bindWorkspaceMaterialPreview(kind) {
    const body = $('modal-body');
    const box = $('modal-box');
    const standard = kind === 'standard';
    const title = standard ? $('std-title') : ($('n-title') || $('edit-n-title'));
    if (!title || !body || !box) return;
    const form = document.createElement('section');
    form.className = 'workspace-material-form';
    while (body.firstChild) form.append(body.firstChild);
    const panel = document.createElement('aside');
    panel.className = 'workspace-material-preview';
    panel.setAttribute('aria-label','Предпросмотр материала');
    panel.innerHTML = '<header><strong>Предпросмотр</strong><span>Черновик · не опубликован</span></header><div class="workspace-preview-card"><p id="wk-preview-meta"></p><h3 id="wk-preview-title"></h3><div id="wk-preview-content"></div><p id="wk-preview-attachment"></p></div><p class="workspace-preview-note">Предпросмотр содержания. Итоговое форматирование может отличаться.</p>';
    const layout = document.createElement('div');
    layout.className = 'workspace-material-layout';
    layout.append(form,panel);body.append(layout);
    box.classList.add('workspace-material-wide');
    const field = id => form.querySelector('#'+id);
    const out = id => panel.querySelector('#'+id);
    const update = () => {
        if (!layout.isConnected) return;
        out('wk-preview-title').textContent = title.value.trim() || 'Заголовок материала';
        const content = out('wk-preview-content');
        content.replaceChildren();
        const level = field('n-level') || field('edit-n-level');
        const intent = field('n-intent');
        const label = el => el?.selectedOptions?.[0]?.textContent || '';
        out('wk-preview-meta').textContent = standard
            ? [field('std-number')?.value,label(field('std-group'))].filter(Boolean).join(' · ')
            : [label(level),label(intent),intent?.value==='schedule'?field('n-publish-at')?.value:''].filter(Boolean).join(' · ');
        if (standard && field('std-content-type')?.value === 'table') {
            const table = document.createElement('table');
            const head = table.createTHead().insertRow();
            const headers = [...form.querySelectorAll('#table-editor-container thead input')];
            for (const input of headers) {const th=document.createElement('th');th.textContent=input.value;head.append(th);}
            const tbody = table.createTBody();
            const rows = [...form.querySelectorAll('#table-editor-rows tr')];
            for (const row of rows.slice(0,30)) {
                const tr=tbody.insertRow();
                for (const input of row.querySelectorAll('input')) tr.insertCell().textContent=input.value;
            }
            if (headers.length) content.append(table);
            if (rows.length>30) {const p=document.createElement('p');p.textContent='Предпросмотр первых 30 строк';content.append(p);}
        } else {
            const text = standard ? field('std-body')?.innerText : (field('n-body')||field('edit-n-body'))?.value;
            const p=document.createElement('p');p.textContent=text?.trim()||'Здесь появится текст материала';content.append(p);
        }
        const imageBox=standard?field('std-image-preview-box'):(field('n-image-preview-box')||field('n-image-preview-box-edit'));
        const hasImage=imageBox && imageBox.style.display!=='none' && !!imageBox.querySelector('img')?.getAttribute('src');
        const fileBox=field('std-file-preview-box');
        const fileName=fileBox&&fileBox.style.display!=='none'?field('std-file-name')?.textContent:'';
        out('wk-preview-attachment').textContent=[hasImage?'Фото прикреплено':'',fileName?'Файл: '+fileName:''].filter(Boolean).join(' · ');
    };
    form.addEventListener('input',update);form.addEventListener('change',update);
    // Observe only the form: DOCX import, attachments and table row mutations also refresh the preview.
    const observer=new MutationObserver(update);
    observer.observe(form,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['style','src']});
    const cleanup=new MutationObserver(()=>{
        if(!layout.isConnected||!$('modal-overlay').classList.contains('show')){
            observer.disconnect();cleanup.disconnect();
        }
    });
    cleanup.observe(body,{childList:true});cleanup.observe($('modal-overlay'),{attributes:true,attributeFilter:['class']});
    update();
}

async function openAddNews() {
    const canPublishFlag = canPublish();
    _uploadedNewsImageUrl = '';
    openModal(canPublishFlag ? 'Новая новость' : 'Предложить новость', `
        <div class="form-group">
            <label>Фотография (опционально)</label>
            <input type="file" id="n-image-file" accept="image/*" style="display:none;">
            <button type="button" class="btn btn--ghost" id="n-image-btn" style="width:100%;padding:24px;border:2px dashed var(--border);border-radius:8px;">Прикрепить фото</button>
            <div id="n-image-preview-box" style="display:none;margin-top:16px;text-align:center;">
                <img id="n-image-preview" style="max-width:100%;max-height:150px;border-radius:8px;object-fit:contain;box-shadow:var(--shadow-sm);">
            </div>
        </div>
        <div class="form-group"><label>Заголовок</label><input class="form-input" id="n-title" maxlength="100"></div>
        <div class="form-group"><label>Текст</label><textarea class="form-textarea" id="n-body" rows="6"></textarea></div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Уровень</label><select class="form-select" id="n-level"><option value="normal">Обычная</option><option value="announcement">Объявление</option><option value="event">Событие</option></select></div>
            <div class="form-group"><label>Действие</label><select class="form-select" id="n-intent">${canPublishFlag ? '<option value="publish">Опубликовать</option><option value="schedule">Отложить</option>' : ''}<option value="suggest">Предложить</option></select></div>
        </div>
        <div class="form-group" id="n-sched-time" style="display:none;"><label>Дата и время</label><input class="form-input" type="datetime-local" id="n-publish-at"></div>
        <div class="form-hint" id="news-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="create-news-btn">${canPublishFlag ? 'Создать' : 'Предложить'}</button>`);

    bindWorkspaceMaterialPreview('news');
    $('n-image-btn').addEventListener('click', () => $('n-image-file').click());
    $('n-image-file').addEventListener('change', async (e) => {
        const file = e.target.files[0];
        if (!file) return;
        if (file.size > 15 * 1024 * 1024) { toast('Файл слишком большой (макс 15MB)', 'error'); return; }
        const btn = $('n-image-btn');
        btn.textContent = 'Загрузка...';
        btn.disabled = true;
        try {
            const res = await uploadFile(file);
            _uploadedNewsImageUrl = res.url;
            $('n-image-preview').dataset.protectedMedia = getFileUrl(res.url);
            $('n-image-preview-box').style.display = 'block';
            btn.textContent = 'Фото загружено';
            btn.style.borderColor = 'var(--green)';
            btn.style.color = 'var(--green)';
        } catch (err) {
            toast(err.message, 'error');
            btn.textContent = 'Прикрепить фото';
        } finally { btn.disabled = false; }
    });

    $('n-intent').addEventListener('change', e => {
        $('n-sched-time').style.display = e.target.value === 'schedule' ? 'block' : 'none';
    });

    $('create-news-btn').addEventListener('click', async () => {
        const errEl = $('news-error'); errEl.textContent = '';
        const title = $('n-title').value.trim(), body = $('n-body').value.trim();
        if (!title || !body) { errEl.textContent = 'Заполните заголовок и текст'; return; }
        const bodyReq = {
            title, body, level: $('n-level').value, intent: $('n-intent').value,
            image_url: _uploadedNewsImageUrl
        };
        if (bodyReq.intent === 'schedule') {
            const dt = $('n-publish-at').value;
            if (!dt) { errEl.textContent = 'Укажите дату'; return; }
            bodyReq.publish_at = new Date(dt).toISOString();
        }
        try {
            await api('/api/admin/news/add', bodyReq);
            clearCache();
            toast('Новость создана', 'success'); closeModal(); loadNews();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function openNewsEdit(id) {
    if (!hasPerm('news_edit')) { toast('Нет права', 'error'); return; }
    let newsData;
    try { newsData = await cachedApi('/api/admin/news', {}); } catch (e) { return; }
    const n = (newsData.news || []).find(x => x.id === id);
    if (!n) return;

    _uploadedNewsImageUrl = n.image_url || '';
    openModal('Редактировать новость', `
        <div class="form-group">
            <label>Фотография</label>
            <input type="file" id="n-image-file-edit" accept="image/*" style="display:none;">
            <button type="button" class="btn btn--ghost" id="n-image-btn-edit" style="width:100%;padding:24px;border:2px dashed var(--border);border-radius:8px;">${n.image_url ? 'Заменить фото' : 'Прикрепить фото'}</button>
            <div id="n-image-preview-box-edit" style="display:${n.image_url ? 'block' : 'none'};margin-top:16px;text-align:center;">
                <img id="n-image-preview-edit" data-protected-media="${esc(getFileUrl(n.image_url))}" style="max-width:100%;max-height:150px;border-radius:8px;object-fit:contain;box-shadow:var(--shadow-sm);">
            </div>
        </div>
        <div class="form-group"><label>Заголовок</label><input class="form-input" id="edit-n-title" value="${esc(n.title)}"></div>
        <div class="form-group"><label>Текст</label><textarea class="form-textarea" id="edit-n-body" rows="6">${esc(n.body)}</textarea></div>
        <div class="form-group"><label>Уровень</label><select class="form-select" id="edit-n-level"><option value="normal" ${n.level==='normal'?'selected':''}>Обычная</option><option value="announcement" ${n.level==='announcement'?'selected':''}>Объявление</option><option value="event" ${n.level==='event'?'selected':''}>Событие</option></select></div>
        <div class="form-hint" id="edit-news-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="save-news-btn">Сохранить</button>`);

    bindWorkspaceMaterialPreview('news');
    $('n-image-btn-edit').addEventListener('click', () => $('n-image-file-edit').click());
    $('n-image-file-edit').addEventListener('change', async (e) => {
        const file = e.target.files[0];
        if (!file) return;
        if (file.size > 15 * 1024 * 1024) { toast('Файл слишком большой (макс 15MB)', 'error'); return; }
        const btn = $('n-image-btn-edit');
        btn.textContent = 'Загрузка...';
        btn.disabled = true;
        try {
            const res = await uploadFile(file);
            _uploadedNewsImageUrl = res.url;
            $('n-image-preview-edit').dataset.protectedMedia = getFileUrl(res.url);
            $('n-image-preview-box-edit').style.display = 'block';
            btn.textContent = 'Фото загружено';
        } catch (err) {
            toast(err.message, 'error');
            btn.textContent = 'Заменить фото';
        } finally { btn.disabled = false; }
    });

    $('save-news-btn').addEventListener('click', async () => {
        const errEl = $('edit-news-error'); errEl.textContent = '';
        try {
            await api('/api/admin/news/update', {
                id,
                title: $('edit-n-title').value.trim(),
                body: $('edit-n-body').value.trim(),
                level: $('edit-n-level').value,
                image_url: _uploadedNewsImageUrl
            });
            clearCache();
            toast('Сохранено', 'success'); closeModal(); loadNews();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function approveNews(id) { try { await api('/api/admin/news/approve', { id }); clearCache(); toast('Одобрено', 'success'); loadNews(); } catch (e) { toast('Ошибка: ' + e.message, 'error'); } }
async function rejectNews(id) { try { await api('/api/admin/news/reject', { id }); clearCache(); toast('Отклонено', 'success'); loadNews(); } catch (e) { toast('Ошибка: ' + e.message, 'error'); } }
async function deleteNews(id) { if (!confirm('Удалить?')) return; try { await api('/api/admin/news/delete', { id }); clearCache(); toast('Удалено', 'success'); loadNews(); } catch (e) { toast('Ошибка: ' + e.message, 'error'); } }

// ═══════════════════════════════════════════
// STANDARDS
// ═══════════════════════════════════════════
async function loadStandards() {
    const token=getToken(), root=$('page-content'), marker=root.firstElementChild;
    const data = await cachedApi('/api/admin/standards', {});
    if(token!==getToken()||!marker?.isConnected||root.dataset.page!=='standards')return;
    const all = data.standards || [];
    const pending = all.filter(s => s.status === 'pending');
    const others = all.filter(s => s.status !== 'pending');
    const canCreate = hasPerm('standards_edit') || canPublish();
    const canEdit = hasPerm('standards_edit');
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header">
                <div class="neu-card__header-title">Стандарты</div>
                ${canCreate ? '<button class="btn btn--primary" onclick="openAddStandard()">Создать</button>' : ''}
            </div>
            ${canPublish() && pending.length ? `
                <div style="background:var(--yellow-bg); border:1px solid #fde68a; border-radius:8px; padding:16px; margin-bottom:24px;">
                    <strong style="color:var(--yellow); font-size:14px;">На согласовании: ${pending.length}</strong>
                    ${workspaceBatchToolbar()}
                    <div style="display:flex;flex-direction:column;gap:8px;margin-top:12px;">
                        ${pending.map(s => `
                            <div style="display:flex;gap:12px;align-items:center;padding:12px;background:var(--bg-card);border:1px solid var(--border);border-radius:6px;box-shadow:var(--shadow-sm);">
                                <input type="checkbox" data-wk-batch-id="${Number(s.id)}" aria-label="Выбрать: ${esc(s.title||'Материал')}">
                                <div style="flex:1;"><strong style="font-size:14px;">${esc(s.title)}</strong> <span class="tag tag--purple">${esc(s.group_name||'')}</span><br><span style="font-size:12px;color:var(--text-sec);">${esc(s.proposed_by||'')} · ${fmtDate(s.created_at)}</span></div>
                                <button class="btn btn--sm btn--outline-success" data-wk-batch-single onclick="approveStandard(${s.id})">Принять</button>
                                <button class="btn btn--sm btn--outline-danger" data-wk-batch-single onclick="rejectStandard(${s.id})">Отклонить</button>
                            </div>`).join('')}
                    </div>
                </div>` : ''}
            <div class="table-wrap">
                <table class="t"><thead><tr><th>Фото</th><th>Номер</th><th>Группа</th><th>Заголовок</th><th>Файл</th><th>Статус</th><th>Действия</th></tr></thead>
                <tbody id="standards-table">${others.map(s => {
                    const st = s.status==='published'?'tag--green':'tag--amber';
                    const tx = s.status==='published'?'Опубликован':'На модерации';
                    let acts = '';
                    if (s.status==='pending' && canPublish()) acts += `<button class="btn btn--sm btn--outline-success" onclick="approveStandard(${s.id})">Принять</button>`;
                    if (s.status==='pending' && canPublish()) acts += `<button class="btn btn--sm btn--outline-danger" style="margin-left:8px;" onclick="rejectStandard(${s.id})">Отклонить</button>`;
                    if (canEdit) acts += `<button class="btn btn--sm btn--outline" style="margin-left:8px;" onclick="openStdEdit(${s.id})">Изменить</button>`;
                    if (canEdit && s.status !== 'pending') acts += `<button class="btn btn--sm btn--outline-danger" style="margin-left:8px;" onclick="deleteStandard(${s.id})">Удалить</button>`;
                    return `<tr><td style="text-align:center;">${s.image_url ? `<img data-protected-media="${esc(getFileUrl(s.image_url))}" style="width:48px;height:48px;object-fit:cover;border-radius:6px;box-shadow:var(--shadow-sm);">` : '<span style="color:var(--text-sec);">—</span>'}</td>
                        <td><span class="tag">${esc(s.number||'—')}</span></td><td><span class="tag tag--purple">${esc(s.group_name||'Общее')}</span></td>
                        <td style="font-weight:600;">${esc(s.title||'—')}</td><td>${s.file_url ? 'Да' : '—'}</td>
                        <td><span class="tag ${st}">${tx}</span></td><td>${acts}</td></tr>`;
                }).join('') || '<tr><td colspan="7" style="text-align:center;padding:40px;">Нет стандартов</td></tr>'}</tbody></table>
            </div>
        </div>`;
    bindWorkspaceBatchModeration('standards');
}

function renderTableEditor(headers, rows) {
    const headerHtml = headers.map((h, i) =>
        `<th style="padding:4px;"><input class="form-input" style="padding:8px;border-radius:6px;font-size:13px;text-align:center;" value="${esc(h)}" onchange="updateTableHeaders()" data-col="${i}"></th>`
    ).join('');
    const rowsHtml = rows.map((row, rIdx) =>
        `<tr>${headers.map((_, cIdx) =>
            `<td style="padding:4px;"><input class="form-input" style="padding:8px;border-radius:6px;font-size:13px;" value="${esc(row[cIdx]||'')}" onchange="updateTableCell(${rIdx},${cIdx})"></td>`
        ).join('')}<td style="padding:4px;"><button type="button" class="btn btn--sm btn--outline-danger" onclick="removeTableRow(${rIdx})">Удал.</button></td></tr>`
    ).join('');
    return `<div style="overflow-x:auto;padding-bottom:8px;">
        <table style="width:100%;border-collapse:collapse;min-width:600px;">
            <thead><tr>${headerHtml}<th></th></tr></thead>
            <tbody id="table-editor-rows">${rowsHtml}</tbody>
        </table>
    </div>
    <div style="display:flex;gap:8px;margin-top:16px;">
        <button type="button" class="btn btn--outline" style="font-size:12px;" onclick="addTableRow()">Добавить строку</button>
    </div>`;
}

window.updateTableHeaders = function () {
    const inputs = Array.from(document.querySelectorAll('#table-editor-container thead input'));
    _tableHeaders = inputs.map(i => i.value);
    _tableRows = _tableRows.map(r => {
        const newR = [];
        for (let i = 0; i < _tableHeaders.length; i++) newR.push(r[i] || '');
        return newR;
    });
    const container = document.getElementById('table-editor-container');
    if (container) container.innerHTML = renderTableEditor(_tableHeaders, _tableRows);
};
window.updateTableCell = function (rIdx, cIdx) {
    const inputs = document.querySelectorAll(`#table-editor-rows tr:nth-child(${rIdx+1}) input`);
    if (inputs[cIdx]) _tableRows[rIdx][cIdx] = inputs[cIdx].value;
};
window.addTableRow = function () {
    _tableRows.push(Array(_tableHeaders.length).fill(''));
    const container = document.getElementById('table-editor-container');
    if (container) container.innerHTML = renderTableEditor(_tableHeaders, _tableRows);
};
window.removeTableRow = function (rIdx) {
    _tableRows.splice(rIdx, 1);
    const container = document.getElementById('table-editor-container');
    if (container) container.innerHTML = renderTableEditor(_tableHeaders, _tableRows);
};

function switchContentTypeUI(type) {
    const textArea = $('std-text-area');
    const tableArea = $('std-table-area');
    if (textArea) textArea.style.display = type === 'table' ? 'none' : 'block';
    if (tableArea) tableArea.style.display = type === 'table' ? 'block' : 'none';
    if (type === 'table' && !_tableHeaders.length) {
        _tableHeaders = ['Колонка 1', 'Колонка 2', 'Колонка 3'];
        _tableRows = [['', '', '']];
        const container = $('table-editor-container');
        if (container) container.innerHTML = renderTableEditor(_tableHeaders, _tableRows);
    }
}

function renderFilePreviewUI() {
    const box = $('std-file-preview-box');
    const btn = $('std-file-btn');
    if (!box) return;
    if (_uploadedStandardFileUrl) {
        box.style.display = 'flex';
        if ($('std-file-name')) $('std-file-name').textContent = _uploadedStandardFileName || 'Файл';
        if ($('std-file-status')) $('std-file-status').textContent = 'Готов к сохранению';
        if (btn) btn.style.display = 'none';
    } else {
        box.style.display = 'none';
        if (btn) btn.style.display = 'block';
    }
}

async function openAddStandard() {
    _uploadedStandardImageUrl = '';
    _uploadedStandardFileUrl = '';
    _uploadedStandardFileName = '';
    _tableHeaders = [];
    _tableRows = [];

    const groupOpts = STANDARD_GROUPS.map(g => `<option value="${g}">${g}</option>`).join('');
    openModal('Новый стандарт', `
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group">
                <label>Обложка (фото)</label>
                <input type="file" id="std-image-file" accept="image/*" style="display:none;">
                <button type="button" class="btn btn--ghost" id="std-image-btn" style="width:100%;padding:16px;border:2px dashed var(--border);border-radius:8px;">Прикрепить фото</button>
                <div id="std-image-preview-box" style="display:none;margin-top:12px;text-align:center;">
                    <img id="std-image-preview" style="max-width:100%;max-height:100px;border-radius:8px;object-fit:contain;box-shadow:var(--shadow-sm);">
                </div>
            </div>
            <div class="form-group">
                <label>Документ (PDF, Word, Excel)</label>
                <input type="file" id="std-file-file" accept=".pdf,.doc,.docx,.xls,.xlsx,.txt,.csv" style="display:none;">
                <button type="button" class="btn btn--ghost" id="std-file-btn" style="width:100%;padding:16px;border:2px dashed var(--border);border-radius:8px;">Прикрепить файл</button>
                <div id="std-file-preview-box" style="display:none;margin-top:12px;padding:12px;background:var(--bg-hover);border:1px solid var(--border);border-radius:8px;align-items:center;gap:12px;box-shadow:var(--shadow-sm);">
                    <div style="flex:1;min-width:0;">
                        <div id="std-file-name" style="font-weight:700;font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"></div>
                        <div id="std-file-status" style="font-size:12px;color:var(--text-sec);"></div>
                    </div>
                    <button type="button" class="btn btn--sm btn--outline-danger" onclick="_uploadedStandardFileUrl='';_uploadedStandardFileName='';renderFilePreviewUI();">Удал.</button>
                </div>
            </div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Номер стандарта</label><input class="form-input" id="std-number" placeholder="СТ-001"></div>
            <div class="form-group"><label>Группа</label><select class="form-select" id="std-group">${groupOpts}</select></div>
        </div>
        <div class="form-group"><label>Заголовок</label><input class="form-input" id="std-title" maxlength="150"></div>
        <div class="form-group"><label>Тип контента</label><select class="form-select" id="std-content-type" onchange="switchContentTypeUI(this.value)"><option value="text">Текст</option><option value="table">Таблица</option></select></div>
        <div id="std-text-area">
            <div class="form-group"><label>Текст стандарта</label><input type="file" id="std-docx-file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" style="display:none;"><button type="button" class="btn btn--ghost" id="std-docx-import" style="margin-bottom:10px;">Импортировать из Word (.docx)</button><div contenteditable="true" id="std-body" class="rich-editor"></div></div>
        </div>
        <div id="std-table-area" style="display:none;margin-bottom:24px;">
            <div class="form-group" style="background:var(--green-bg);padding:16px;border-radius:8px;border:1px dashed #6ee7b7;">
                <label style="color:var(--green);">Вставить таблицу из Excel/Word (Ctrl+V)</label>
                <textarea class="form-textarea" id="paste-table-area" placeholder="Скопируйте таблицу из Excel и вставьте сюда..." style="min-height:80px;font-size:13px;background:var(--bg-card);margin-bottom:0;"></textarea>
                <div class="form-hint" style="color:var(--green);opacity:0.8;">После вставки таблица появится ниже. Вы сможете её отредактировать.</div>
            </div>
            <label style="display:block;font-size:12px;font-weight:700;color:var(--text-sec);margin-bottom:8px;text-transform:uppercase;">Ручная настройка</label>
            <div id="table-editor-container"></div>
        </div>
        <div class="form-hint" id="std-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="std-save">Создать</button>`);

    bindTablePasteHandler();
    bindStandardRichPaste();
    bindStandardDocxImport();
    bindWorkspaceMaterialPreview('standard');

    $('std-image-btn').addEventListener('click', () => $('std-image-file').click());
    $('std-image-file').addEventListener('change', async (e) => {
        const f = e.target.files[0]; if (!f) return;
        const btn = $('std-image-btn'); btn.disabled = true; btn.textContent = 'Загрузка...';
        try {
            const res = await uploadFile(f);
            _uploadedStandardImageUrl = res.url;
            $('std-image-preview').dataset.protectedMedia = getFileUrl(res.url);
            $('std-image-preview-box').style.display = 'block';
            btn.textContent = 'Фото загружено';
        } catch (err) { toast(err.message, 'error'); btn.textContent = 'Прикрепить фото'; }
        finally { btn.disabled = false; }
    });

    $('std-file-btn').addEventListener('click', () => $('std-file-file').click());
    $('std-file-file').addEventListener('change', async (e) => {
        const f = e.target.files[0]; if (!f) return;
        const btn = $('std-file-btn'); btn.disabled = true; btn.textContent = 'Загрузка...';
        try {
            const res = await uploadFile(f);
            _uploadedStandardFileUrl = res.url;
            _uploadedStandardFileName = res.name || f.name;
            renderFilePreviewUI();
        } catch (err) { toast(err.message, 'error'); btn.textContent = 'Прикрепить файл'; }
        finally { btn.disabled = false; }
    });

    $('std-save').addEventListener('click', async () => {
        const errEl = $('std-error'); errEl.textContent = '';
        try {
            const contentType = $('std-content-type').value;
            const cleanedBody = cleanHTML($('std-body').innerHTML);
            const plainText = ($('std-body').innerText || '').trim();
            const hasTableData = contentType === 'table' && _tableHeaders.length > 0;
            const payload = {
                number: $('std-number').value.trim(),
                title: $('std-title').value.trim(),
                body: cleanedBody || (hasTableData ? `<p>${esc($('std-title').value.trim())}</p>` : ''),
                image_url: _uploadedStandardImageUrl,
                group_name: $('std-group').value,
                content_type: contentType,
                content_data: contentType === 'table' ? { headers: _tableHeaders, rows: _tableRows } : null,
                file_url: _uploadedStandardFileUrl,
                file_name: _uploadedStandardFileName,
            };
            if (!payload.title || (!plainText && !hasTableData && !_uploadedStandardFileUrl)) {
                errEl.textContent = 'Заполните заголовок и содержание стандарта';
                return;
            }
            await api('/api/admin/standard/add', payload);
            clearCache();
            toast('Стандарт создан', 'success');
            closeModal();
            loadStandards();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function openStdEdit(sid) {
    if (!hasPerm('standards_edit')) { toast('Нет права', 'error'); return; }
    let std;
    try {
        const data = await cachedApi('/api/admin/standards', {});
        std = (data.standards || []).find(x => x.id === sid);
        if (!std) { toast('Стандарт не найден', 'error'); return; }
    } catch (e) { toast('Ошибка: ' + e.message, 'error'); return; }

    _uploadedStandardImageUrl = std.image_url || '';
    _uploadedStandardFileUrl = std.file_url || '';
    _uploadedStandardFileName = std.file_name || '';
    _tableHeaders = (std.content_data && std.content_data.headers) || [];
    _tableRows = (std.content_data && std.content_data.rows) || [];

    const groupOpts = STANDARD_GROUPS.map(g => `<option value="${g}" ${g === std.group_name ? 'selected' : ''}>${g}</option>`).join('');

    openModal('Редактировать стандарт', `
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group">
                <label>Обложка</label>
                <input type="file" id="std-image-file" accept="image/*" style="display:none;">
                <button type="button" class="btn btn--ghost" id="std-image-btn" style="width:100%;padding:16px;border:2px dashed var(--border);border-radius:8px;">${std.image_url ? 'Заменить фото' : 'Прикрепить фото'}</button>
                <div id="std-image-preview-box" style="display:${std.image_url ? 'block' : 'none'};margin-top:12px;text-align:center;">
                    <img id="std-image-preview" data-protected-media="${esc(getFileUrl(std.image_url))}" style="max-width:100%;max-height:100px;border-radius:8px;box-shadow:var(--shadow-sm);">
                </div>
            </div>
            <div class="form-group">
                <label>Документ</label>
                <input type="file" id="std-file-file" accept=".pdf,.doc,.docx,.xls,.xlsx,.txt,.csv" style="display:none;">
                <button type="button" class="btn btn--ghost" id="std-file-btn" style="width:100%;padding:16px;border:2px dashed var(--border);border-radius:8px;${std.file_url ? 'display:none;' : ''}">Прикрепить файл</button>
                <div id="std-file-preview-box" style="display:${std.file_url ? 'flex' : 'none'};margin-top:12px;padding:12px;background:var(--bg-hover);border:1px solid var(--border);border-radius:8px;align-items:center;gap:12px;box-shadow:var(--shadow-sm);">
                    <div style="flex:1;min-width:0;">
                        <div id="std-file-name" style="font-weight:700;font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(std.file_name || 'Файл')}</div>
                        <div id="std-file-status" style="font-size:12px;color:var(--text-sec);">Готов к сохранению</div>
                    </div>
                    <button type="button" class="btn btn--sm btn--outline-danger" onclick="_uploadedStandardFileUrl='';_uploadedStandardFileName='';renderFilePreviewUI();">Удал.</button>
                </div>
            </div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Номер</label><input class="form-input" id="std-number" value="${esc(std.number || '')}"></div>
            <div class="form-group"><label>Группа</label><select class="form-select" id="std-group">${groupOpts}</select></div>
        </div>
        <div class="form-group"><label>Заголовок</label><input class="form-input" id="std-title" value="${esc(std.title || '')}"></div>
        <div class="form-group"><label>Тип контента</label><select class="form-select" id="std-content-type" onchange="switchContentTypeUI(this.value)"><option value="text" ${std.content_type !== 'table' ? 'selected' : ''}>Текст</option><option value="table" ${std.content_type === 'table' ? 'selected' : ''}>Таблица</option></select></div>
        <div id="std-text-area" style="display:${std.content_type === 'table' ? 'none' : 'block'};">
            <div class="form-group"><label>Текст</label><input type="file" id="std-docx-file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" style="display:none;"><button type="button" class="btn btn--ghost" id="std-docx-import" style="margin-bottom:10px;">Импортировать из Word (.docx)</button><div contenteditable="true" id="std-body" class="rich-editor">${cleanHTML(std.body || '')}</div></div>
        </div>
        <div id="std-table-area" style="display:${std.content_type === 'table' ? 'block' : 'none'};margin-bottom:24px;">
            <div class="form-group" style="background:var(--green-bg);padding:16px;border-radius:8px;border:1px dashed #6ee7b7;">
                <label style="color:var(--green);">Вставить таблицу из Excel (Ctrl+V)</label>
                <textarea class="form-textarea" id="paste-table-area" style="min-height:80px;font-size:13px;background:var(--bg-card);margin-bottom:0;"></textarea>
            </div>
            <div id="table-editor-container"></div>
        </div>
        <div class="form-hint" id="std-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="std-save">Сохранить</button>`);

    if (std.content_type === 'table' && _tableHeaders.length) {
        $('table-editor-container').innerHTML = renderTableEditor(_tableHeaders, _tableRows);
    }
    bindTablePasteHandler();
    bindStandardRichPaste();
    bindStandardDocxImport();
    bindWorkspaceMaterialPreview('standard');

    $('std-image-btn').addEventListener('click', () => $('std-image-file').click());
    $('std-image-file').addEventListener('change', async (e) => {
        const f = e.target.files[0]; if (!f) return;
        const btn = $('std-image-btn'); btn.disabled = true; btn.textContent = 'Загрузка...';
        try {
            const res = await uploadFile(f);
            _uploadedStandardImageUrl = res.url;
            $('std-image-preview').dataset.protectedMedia = getFileUrl(res.url);
            $('std-image-preview-box').style.display = 'block';
            btn.textContent = 'Фото загружено';
        } catch (err) { toast(err.message, 'error'); btn.textContent = 'Прикрепить фото'; }
        finally { btn.disabled = false; }
    });

    $('std-file-btn').addEventListener('click', () => $('std-file-file').click());
    $('std-file-file').addEventListener('change', async (e) => {
        const f = e.target.files[0]; if (!f) return;
        const btn = $('std-file-btn'); btn.disabled = true; btn.textContent = 'Загрузка...';
        try {
            const res = await uploadFile(f);
            _uploadedStandardFileUrl = res.url;
            _uploadedStandardFileName = res.name || f.name;
            renderFilePreviewUI();
        } catch (err) { toast(err.message, 'error'); btn.textContent = 'Прикрепить файл'; }
        finally { btn.disabled = false; }
    });

    $('std-save').addEventListener('click', async () => {
        const errEl = $('std-error'); errEl.textContent = '';
        try {
            const contentType = $('std-content-type').value;
            const cleanedBody = cleanHTML($('std-body').innerHTML);
            const plainText = ($('std-body').innerText || '').trim();
            const hasTableData = contentType === 'table' && _tableHeaders.length > 0;
            const payload = {
                id: sid,
                number: $('std-number').value.trim(),
                title: $('std-title').value.trim(),
                body: cleanedBody || (hasTableData ? `<p>${esc($('std-title').value.trim())}</p>` : ''),
                image_url: _uploadedStandardImageUrl,
                group_name: $('std-group').value,
                content_type: contentType,
                content_data: contentType === 'table' ? { headers: _tableHeaders, rows: _tableRows } : null,
                file_url: _uploadedStandardFileUrl,
                file_name: _uploadedStandardFileName,
            };
            if (!payload.title || (!plainText && !hasTableData && !_uploadedStandardFileUrl)) {
                errEl.textContent = 'Заполните заголовок и содержание стандарта';
                return;
            }
            await api('/api/admin/standard/update', payload);
            clearCache();
            toast('Сохранено', 'success');
            closeModal();
            loadStandards();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function approveStandard(id) { try { await api('/api/admin/standard/approve', { id }); clearCache(); toast('Одобрено', 'success'); loadStandards(); } catch (e) { toast('Ошибка: ' + e.message, 'error'); } }
async function rejectStandard(id) { try { await api('/api/admin/standard/reject', { id }); clearCache(); toast('Отклонено', 'success'); loadStandards(); } catch (e) { toast('Ошибка: ' + e.message, 'error'); } }
async function deleteStandard(id) { if (!confirm('Удалить стандарт?')) return; try { await api('/api/admin/standard/delete', { id }); clearCache(); toast('Удалено', 'success'); loadStandards(); } catch (e) { toast('Ошибка: ' + e.message, 'error'); } }

// ═══════════════════════════════════════════
// CERTIFICATION
// ═══════════════════════════════════════════
async function loadCertification() {
    const canEdit = hasPerm('certification_edit');
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header">
                <div class="neu-card__header-title">Вопросы сертификации</div>
                ${canEdit ? '<button class="btn btn--primary" onclick="openAddCertQuestion()">Создать</button>' : ''}
            </div>
            <div id="cert-list"><div class="loading">Загрузка...</div></div>
        </div>`;
    try {
        const data = await cachedApi('/api/admin/certification', {});
        const questions = data.questions || [];
        $('cert-list').innerHTML = questions.map(q => `
            <div class="neu-card" style="margin-bottom:16px; box-shadow: none; border: 1px solid var(--border);">
                <div style="display:flex;justify-content:space-between;gap:16px;">
                    <div style="flex:1;">
                        <div style="font-weight:700;margin-bottom:8px; font-size:15px;">${esc(q.question)}</div>
                        <div style="font-size:13px;color:var(--text-sec); line-height:1.6;">
                            A) ${esc(q.option_a)}<br>
                            B) ${esc(q.option_b)}<br>
                            C) ${esc(q.option_c)}<br>
                            D) ${esc(q.option_d)}
                        </div>
                        <div style="margin-top:12px;"><span class="tag tag--green">Правильный: ${esc((q.correct_option || '').toUpperCase())}</span></div>
                    </div>
                    ${canEdit ? `<button class="btn btn--sm btn--outline-danger" style="align-self:flex-start;" onclick="deleteCertQuestion(${q.id})">Удалить</button>` : ''}
                </div>
            </div>
        `).join('') || '<div class="empty">Нет вопросов</div>';
    } catch (e) { $('cert-list').innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`; }
}

function openAddCertQuestion() {
    openModal('Новый вопрос', `
        <div class="form-group"><label>Вопрос</label><textarea class="form-textarea" id="cq-question"></textarea></div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>A</label><input class="form-input" id="cq-a"></div>
            <div class="form-group"><label>B</label><input class="form-input" id="cq-b"></div>
            <div class="form-group"><label>C</label><input class="form-input" id="cq-c"></div>
            <div class="form-group"><label>D</label><input class="form-input" id="cq-d"></div>
        </div>
        <div class="form-group"><label>Правильный ответ</label><select class="form-select" id="cq-correct"><option value="a">A</option><option value="b">B</option><option value="c">C</option><option value="d">D</option></select></div>
        <div class="form-hint" id="cq-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="cq-save">Сохранить</button>`);
    $('cq-save').addEventListener('click', async () => {
        const errEl = $('cq-error'); errEl.textContent = '';
        try {
            await api('/api/admin/certification/add', {
                question: $('cq-question').value.trim(),
                option_a: $('cq-a').value.trim(),
                option_b: $('cq-b').value.trim(),
                option_c: $('cq-c').value.trim(),
                option_d: $('cq-d').value.trim(),
                correct_option: $('cq-correct').value,
            });
            clearCache();
            toast('Добавлено', 'success'); closeModal(); loadCertification();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function deleteCertQuestion(id) {
    if (!confirm('Удалить вопрос?')) return;
    try { await api('/api/admin/certification/delete', { id }); clearCache(); toast('Удалено', 'success'); loadCertification(); }
    catch (e) { toast('Ошибка: ' + e.message, 'error'); }
}

// ═══════════════════════════════════════════
// FAQ
// ═══════════════════════════════════════════
async function loadFAQ() {
    const canEdit = hasPerm('faq_edit');
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header">
                <div class="neu-card__header-title">FAQ</div>
                ${canEdit ? '<button class="btn btn--primary" onclick="openAddFaq()">Создать</button>' : ''}
            </div>
            <div id="faq-list"><div class="loading">Загрузка...</div></div>
        </div>`;
    try {
        const data = await cachedApi('/api/admin/faq', {});
        const faq = data.faq || [];
        $('faq-list').innerHTML = faq.map(f => `
            <div class="neu-card" style="margin-bottom:16px; box-shadow: none; border: 1px solid var(--border);">
                <div style="display:flex;justify-content:space-between;gap:16px;">
                    <div style="flex:1;">
                        <div style="font-weight:700;margin-bottom:8px; font-size:15px;">${esc(f.question)}</div>
                        <div style="font-size:13px;color:var(--text-sec);white-space:pre-wrap;">${esc(f.answer)}</div>
                    </div>
                    ${canEdit ? `<button class="btn btn--sm btn--outline-danger" style="align-self:flex-start;" onclick="deleteFaq(${f.id})">Удалить</button>` : ''}
                </div>
            </div>
        `).join('') || '<div class="empty">Нет записей</div>';
    } catch (e) { $('faq-list').innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`; }
}

function openAddFaq() {
    openModal('Новый FAQ', `
        <div class="form-group"><label>Вопрос</label><input class="form-input" id="faq-q"></div>
        <div class="form-group"><label>Ответ</label><textarea class="form-textarea" id="faq-a" rows="5"></textarea></div>
        <div class="form-hint" id="faq-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="faq-save">Сохранить</button>`);
    $('faq-save').addEventListener('click', async () => {
        const errEl = $('faq-error'); errEl.textContent = '';
        try {
            await api('/api/admin/faq/add', { question: $('faq-q').value.trim(), answer: $('faq-a').value.trim() });
            clearCache();
            toast('Добавлено', 'success'); closeModal(); loadFAQ();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function deleteFaq(id) {
    if (!confirm('Удалить?')) return;
    try { await api('/api/admin/faq/delete', { id }); clearCache(); toast('Удалено', 'success'); loadFAQ(); }
    catch (e) { toast('Ошибка: ' + e.message, 'error'); }
}

// ═══════════════════════════════════════════
// POSITIONS
// ═══════════════════════════════════════════
async function loadPositions() {
    const canEdit = hasPerm('positions_edit');
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header">
                <div class="neu-card__header-title">Должности</div>
                ${canEdit ? '<button class="btn btn--primary" onclick="openAddPosition()">Создать</button>' : ''}
            </div>
            <div id="pos-list"><div class="loading">Загрузка...</div></div>
        </div>`;
    try {
        const data = await cachedApi('/api/admin/positions', {});
        const positions = data.positions || [];
        $('pos-list').innerHTML = `<div class="table-wrap"><table class="t"><thead><tr><th>Должность</th><th>Статус</th><th>Действия</th></tr></thead><tbody>
        ${positions.map(p => `<tr>
            <td style="font-weight:600;">${esc(p.name)}</td>
            <td>${p.is_archived ? '<span class="tag tag--amber">В архиве</span>' : '<span class="tag tag--green">Активна</span>'}</td>
            <td>
                <div style="display:flex; gap:8px; white-space:nowrap;">
                    ${canEdit && !p.is_archived ? `<button class="btn btn--sm btn--outline" onclick="archivePosition(${p.id})">В архив</button>` : ''}
                </div>
            </td>
        </tr>`).join('')}
        </tbody></table></div>`;
    } catch (e) { $('pos-list').innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`; }
}

function openAddPosition() {
    openModal('Новая должность', `
        <div class="form-group"><label>Название</label><input class="form-input" id="pos-name"></div>
        <div class="form-hint" id="pos-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="pos-save">Сохранить</button>`);
    $('pos-save').addEventListener('click', async () => {
        const errEl = $('pos-error'); errEl.textContent = '';
        try {
            await api('/api/admin/position/add', { name: $('pos-name').value.trim() });
            clearCache();
            toast('Добавлено', 'success'); closeModal(); loadPositions();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function archivePosition(id) {
    if (!confirm('Отправить в архив?')) return;
    try { await api('/api/admin/position/archive', { id }); clearCache(); toast('В архиве', 'success'); loadPositions(); }
    catch (e) { toast('Ошибка: ' + e.message, 'error'); }
}

// ═══════════════════════════════════════════
// CITIZENSHIPS
// ═══════════════════════════════════════════
async function loadCitizenships() {
    const canEdit = hasPerm('citizenships_edit');
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header">
                <div class="neu-card__header-title">Гражданства</div>
                ${canEdit ? '<button class="btn btn--primary" onclick="openAddCitizenship()">Создать</button>' : ''}
            </div>
            <div id="cit-list"><div class="loading">Загрузка...</div></div>
        </div>`;
    try {
        const data = await cachedApi('/api/admin/citizenships', {});
        const list = data.citizenships || [];
        $('cit-list').innerHTML = `<div class="table-wrap"><table class="t"><thead><tr><th>Название</th><th>Действия</th></tr></thead><tbody>
        ${list.map(c => `<tr>
            <td style="font-weight:600;">${esc(c.name)}</td>
            <td>
                <div style="display:flex; gap:8px; white-space:nowrap;">
                    ${canEdit ? `<button class="btn btn--sm btn--outline-danger" onclick="deleteCitizenship(${c.id})">Удалить</button>` : ''}
                </div>
            </td>
        </tr>`).join('')}
        </tbody></table></div>`;
    } catch (e) { $('cit-list').innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`; }
}

function openAddCitizenship() {
    openModal('Новое гражданство', `
        <div class="form-group"><label>Название</label><input class="form-input" id="cit-name"></div>
        <div class="form-hint" id="cit-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="cit-save">Сохранить</button>`);
    $('cit-save').addEventListener('click', async () => {
        const errEl = $('cit-error'); errEl.textContent = '';
        try {
            await api('/api/admin/citizenship/add', { name: $('cit-name').value.trim() });
            clearCache();
            toast('Добавлено', 'success'); closeModal(); loadCitizenships();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function deleteCitizenship(id) {
    if (!confirm('Удалить?')) return;
    try { await api('/api/admin/citizenship/delete', { id }); clearCache(); toast('Удалено', 'success'); loadCitizenships(); }
    catch (e) { toast('Ошибка: ' + e.message, 'error'); }
}

// ═══════════════════════════════════════════
// RESTAURANTS
// ═══════════════════════════════════════════
async function loadRestaurants(options = {}) {
    const root = $('page-content');
    const token = getToken();
    // Mark this request independently from any later navigation to the same section.
    const marker = document.createElement('div');
    marker.className = 'loading'; marker.textContent = 'Загрузка...';
    root.replaceChildren(marker);
    try {
        const data = await api('/api/admin/restaurants', {});
        if (!marker.isConnected || token !== getToken()) return;
        const rests = data.restaurants || [];
        const tus = data.tu_candidates || [];
        window._restaurants = rests;
        window._tuCandidates = tus;
        const canEdit = hasPerm('restaurant_edit');
        const canCreate = hasPerm('restaurant_create');
        const canTU = hasPerm('restaurant_tu');
        $('page-content').innerHTML = `
            <div class="neu-card">
                <div class="neu-card__header">
                    <div class="neu-card__header-title">Рестораны</div>
                    ${canCreate ? '<button class="btn btn--primary" onclick="openAddRestaurant()">Создать</button>' : ''}
                </div>
                <div class="table-wrap">
                    <table class="t"><thead><tr><th>Название</th><th>Ключ</th><th>Адрес</th><th>ТУ</th><th>Статус</th><th>Действия</th></tr></thead>
                    <tbody>
                    ${rests.map((r,i) => `<tr>
                        <td><button type="button" class="workspace-record-link" data-restaurant-card="${i}">${esc(r.name)}</button></td>
                        <td><span class="tag">${esc(r.key)}</span></td>
                        <td>${esc(r.address || '—')}</td>
                        <td>${esc(r.territory_manager_name || '—')}</td>
                        <td>${r.force_status === 'closed' ? '<span class="tag tag--pink">Закрыт</span>' : '<span class="tag tag--green">Открыт</span>'}</td>
                        <td>
                            <div style="display:flex; gap:8px; white-space:nowrap;">
                                ${canEdit ? `<button class="btn btn--sm btn--outline" onclick="openEditRestaurant('${esc(r.key)}')">Изменить</button>` : ''}
                                ${canTU ? `<button class="btn btn--sm btn--outline" onclick="openTURestaurant('${esc(r.key)}',${r.territory_manager_id || 'null'})">ТУ</button>` : ''}
                                ${canEdit ? `<button class="btn btn--sm btn--outline-danger" onclick="toggleRestaurantStatus('${esc(r.key)}','${r.force_status || 'open'}')">${r.force_status === 'closed' ? 'Открыть' : 'Закрыть'}</button>` : ''}
                            </div>
                        </td>
                    </tr>`).join('') || '<tr><td colspan="6" style="text-align:center;padding:40px;">Нет ресторанов</td></tr>'}
                    </tbody></table>
                </div>
            </div>`;
        root.querySelectorAll('[data-restaurant-card]').forEach(button => button.addEventListener('click', () => {
            if (button.isConnected && token === getToken()) openWorkspaceRestaurantCard(rests[Number(button.dataset.restaurantCard)]);
        }));
        if (options?.restaurantKey) {
            const selected = rests.find(r => r.key === options.restaurantKey);
            if (selected) openWorkspaceRestaurantCard(selected);
            else toast('Ресторан недоступен или не найден', 'error');
        }
    } catch (e) { if (marker.isConnected && token === getToken()) root.innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`; }
}

function openWorkspaceRestaurantCard(restaurant) {
    if (!restaurant || !getToken() || $('page-content').dataset.page !== 'restaurants') return;
    const token = getToken();
    const closed = restaurant.force_status === 'closed';
    openModal('Карточка ресторана',
        `<div class="workspace-record-header"><div class="workspace-record-avatar">W</div><div><h3>${esc(restaurant.name || restaurant.key)}</h3><p>${esc(restaurant.address || 'Адрес не указан')}</p></div><span class="tag ${closed ? 'tag--pink' : 'tag--green'}">${closed ? 'Закрыт' : 'Открыт'}</span></div>
        <h4 class="workspace-record-section">Основные сведения</h4>${workspaceCardFields([['Ключ ресторана',restaurant.key],['Территориальный управляющий',restaurant.territory_manager_name],['Адрес',restaurant.address],['Телефон',restaurant.phone],['Часы работы',restaurant.hours],['Организация',restaurant.org]])}
        <button class="btn btn--outline" type="button" id="workspace-restaurant-team">Сотрудники ресторана →</button>`,
        `<button class="btn btn--ghost" onclick="closeModal()">Закрыть</button>${hasPerm('restaurant_tu') ? '<button type="button" class="btn btn--outline" id="workspace-restaurant-tu">Назначить ТУ</button>' : ''}${hasPerm('restaurant_edit') ? '<button type="button" class="btn btn--primary" id="workspace-restaurant-edit">Редактировать</button>' : ''}`, {wide:true,drawer:true});
    const valid = () => token === getToken() && $('page-content').dataset.page === 'restaurants';
    $('workspace-restaurant-team').addEventListener('click', () => {
        if (!valid()) return;
        closeModal(); navigate('users', {restaurantKey:restaurant.key, restaurantName:restaurant.name});
    });
    $('workspace-restaurant-edit')?.addEventListener('click', () => {
        if (valid() && hasPerm('restaurant_edit')) openEditRestaurant(restaurant.key);
    });
    $('workspace-restaurant-tu')?.addEventListener('click', () => {
        if (valid() && hasPerm('restaurant_tu')) openTURestaurant(restaurant.key, restaurant.territory_manager_id);
    });
}

function openAddRestaurant() {
    openModal('Новый ресторан', `
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Ключ (латиница)</label><input class="form-input" id="rest-key" placeholder="restaurant_1"></div>
            <div class="form-group"><label>Название</label><input class="form-input" id="rest-name"></div>
        </div>
        <div class="form-group"><label>Адрес</label><input class="form-input" id="rest-address"></div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Телефон</label><input class="form-input" id="rest-phone"></div>
            <div class="form-group"><label>Часы работы</label><input class="form-input" id="rest-hours"></div>
        </div>
        <div class="form-group"><label>Организация</label><input class="form-input" id="rest-org"></div>
        <div class="form-hint" id="rest-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="rest-save">Создать</button>`);
    $('rest-save').addEventListener('click', async () => {
        const errEl = $('rest-error'); errEl.textContent = '';
        try {
            await api('/api/admin/restaurant/add', {
                key: $('rest-key').value.trim(),
                name: $('rest-name').value.trim(),
                address: $('rest-address').value.trim(),
                phone: $('rest-phone').value.trim(),
                hours: $('rest-hours').value.trim(),
                org: $('rest-org').value.trim(),
            });
            clearCache();
            toast('Создан', 'success'); closeModal(); loadRestaurants();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

function openEditRestaurant(key) {
    const r = (window._restaurants || []).find(x => x.key === key);
    if (!r) return;
    openModal('Редактировать: ' + (r.name || key), `
        <div class="form-group"><label>Название</label><input class="form-input" id="er-name" value="${esc(r.name || '')}"></div>
        <div class="form-group"><label>Адрес</label><input class="form-input" id="er-address" value="${esc(r.address || '')}"></div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Телефон</label><input class="form-input" id="er-phone" value="${esc(r.phone || '')}"></div>
            <div class="form-group"><label>Часы</label><input class="form-input" id="er-hours" value="${esc(r.hours || '')}"></div>
        </div>
        <div class="form-group"><label>Организация</label><input class="form-input" id="er-org" value="${esc(r.org || '')}"></div>
        <div class="form-hint" id="er-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="er-save">Сохранить</button>`);
    $('er-save').addEventListener('click', async () => {
        const errEl = $('er-error'); errEl.textContent = '';
        try {
            await api('/api/admin/restaurant/update', {
                key,
                updates: {
                    name: $('er-name').value.trim(),
                    address: $('er-address').value.trim(),
                    phone: $('er-phone').value.trim(),
                    hours: $('er-hours').value.trim(),
                    org: $('er-org').value.trim(),
                }
            });
            clearCache();
            toast('Сохранено', 'success'); closeModal(); loadRestaurants();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

function openTURestaurant(key, currentTu) {
    const tus = window._tuCandidates || [];
    const opts = '<option value="">— Не назначен —</option>' + tus.map(t =>
        `<option value="${t.user_id}" ${t.user_id === currentTu ? 'selected' : ''}>${esc(t.full_name)}</option>`
    ).join('');
    openModal('Территориальный управляющий', `
        <div class="form-group"><label>ТУ</label><select class="form-select" id="tu-select">${opts}</select></div>
        <div class="form-hint" id="tu-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="tu-save">Сохранить</button>`);
    $('tu-save').addEventListener('click', async () => {
        const errEl = $('tu-error'); errEl.textContent = '';
        try {
            const val = $('tu-select').value;
            await api('/api/admin/restaurant/tu', { key, territory_manager_id: val ? parseInt(val) : null });
            clearCache();
            toast('Сохранено', 'success'); closeModal(); loadRestaurants();
        } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
    });
}

async function toggleRestaurantStatus(key, currentStatus) {
    const newStatus = currentStatus === 'closed' ? 'open' : 'closed';
    try {
        await api('/api/admin/restaurant/status', { key, status: newStatus });
        clearCache();
        toast('Статус обновлён', 'success');
        loadRestaurants();
    } catch (e) { toast('Ошибка: ' + e.message, 'error'); }
}

// ═══════════════════════════════════════════
// QUESTIONS
// ═══════════════════════════════════════════
async function loadQuestions() {
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header"><div class="neu-card__header-title">Вопросы от сотрудников</div></div>
            <div id="q-list"><div class="loading">Загрузка...</div></div>
        </div>`;
    try {
        const data = await cachedApi('/api/admin/questions', {});
        const list = data.questions || [];
        $('q-list').innerHTML = list.map(q => `
            <div class="neu-card" style="margin-bottom:16px; box-shadow: none; border: 1px solid var(--border);">
                <div style="display:flex;justify-content:space-between;gap:16px;">
                    <div style="flex:1;">
                        <div style="font-weight:700;margin-bottom:8px; font-size:15px;">${esc(q.full_name || 'Сотрудник')}</div>
                        <div style="font-size:14px;color:var(--text-sec);white-space:pre-wrap;">${esc(q.text)}</div>
                        <div style="font-size:12px;color:var(--text-sec);margin-top:8px;">${fmtDate(q.created_at, true)}</div>
                    </div>
                    <div>${q.replied ? '<span class="tag tag--green">Отвечен</span>' : '<span class="tag tag--amber">Ожидает</span>'}</div>
                </div>
            </div>
        `).join('') || '<div class="empty">Нет вопросов</div>';
    } catch (e) { $('q-list').innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`; }
}

// ═══════════════════════════════════════════
// ADMINS
// ═══════════════════════════════════════════
async function loadAdmins() {
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header"><div class="neu-card__header-title">Администраторы</div>${isSuperAdmin()?'<button type="button" class="btn btn--outline" id="workspace-permission-matrix">Матрица полномочий</button>':''}</div>
            <div id="admins-list"><div class="loading">Загрузка...</div></div>
        </div>`;
    try {
        const matrixButton = $('workspace-permission-matrix');
        const listRoot = $('admins-list');
        const token = getToken();
        const data = await api('/api/admin/admins', {});
        if(!listRoot?.isConnected || token!==getToken() || !isSuperAdmin()) return;
        const admins = data.admins || [];
        matrixButton?.addEventListener('click',()=>openWorkspacePermissionMatrix());
        _adminPermsMap = {};
        $('admins-list').innerHTML = `<div class="table-wrap"><table class="t"><thead><tr><th>ФИО</th><th>Логин</th><th>Роль</th><th>Действия</th></tr></thead><tbody>
        ${admins.map(a => {
            let acts = '';
            if (isSuperAdmin() && !a.is_super_admin) {
                let parsedPerms = {};
                try {
                    parsedPerms = typeof a.permissions === 'string' ? JSON.parse(a.permissions || '{}') : (a.permissions || {});
                } catch (e) {}
                _adminPermsMap[a.user_id] = {
                    name: a.full_name || '',
                    permissions: parsedPerms,
                };
                acts = `<button class="btn btn--sm btn--outline" onclick="openEditPermissions(${a.user_id})">Права</button>`;
            }
            return `<tr>
                <td style="font-weight:600;">${esc(a.full_name || '—')}</td>
                <td>@${esc(a.login || '')}</td>
                <td>${a.is_super_admin ? '<span class="tag tag--purple">Суперадмин</span>' : '<span class="tag tag--blue">Админ</span>'}</td>
                <td>
                    <div style="display:flex; gap:8px; white-space:nowrap;">
                        ${acts}
                    </div>
                </td>
            </tr>`;
        }).join('')}
        </tbody></table></div>`;
    } catch (e) { $('admins-list').innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`; }
}


function workspacePermissionCell(user,key) {
    const value=user?.workspace_permissions?.[key];
    return ['role','direct','none'].includes(value)?value:'unknown';
}
async function openWorkspacePermissionMatrix() {
    if(!isSuperAdmin()||$('page-content').dataset.page!=='admins')return;
    const token=getToken(), root=$('admins-list'), trigger=$('workspace-permission-matrix');
    if(!root?.isConnected||!trigger||trigger.disabled)return;
    trigger.disabled=true;
    try{
        const [directory,permissions]=await Promise.all([api('/api/admin/admins',{}),api('/api/admin/permissions-list',{})]);
        if(token!==getToken()||!root.isConnected||!isSuperAdmin())return;
        if(!Array.isArray(directory.admins)||!Array.isArray(permissions.permissions)||!permissions.permissions.length)throw Error('Неполный ответ сервера');
        const admins=directory.admins;
        const keys=permissions.permissions;
        const names={role:'По роли',direct:'Назначено',none:'Нет',unknown:'Не подтверждено'};
        openModal('Матрица полномочий',
            `<p class="workspace-matrix-note">Серверная сводка базовых разрешений и правил входа Sales, Табеля и CONTROL. Не заменяет проверку конкретной операции, территории или сессии.</p>
            <div class="workspace-matrix-legend"><span>По роли — наследуемое</span><span>Назначено — индивидуальное</span><span>Нет — отсутствует по этим правилам</span></div>
            <input id="wk-matrix-filter" class="form-input" placeholder="Поиск разрешения" aria-label="Поиск разрешения">
            <div class="workspace-matrix-scroll"><table class="t workspace-matrix"><thead><tr><th>Разрешение</th>${admins.map(a=>`<th>${esc(a.full_name||a.login||'—')}</th>`).join('')}</tr></thead><tbody>${keys.map(p=>`<tr data-wk-perm="${esc(p.key)}"><th scope="row">${esc(p.label||p.key)}</th>${admins.map(a=>{const state=workspacePermissionCell(a,p.key);return `<td><span class="wk-matrix-cell wk-matrix-${state}">${names[state]}</span></td>`;}).join('')}</tr>`).join('')}</tbody></table></div>`,
            '<button type="button" class="btn btn--ghost" onclick="closeModal()">Закрыть</button>',{wide:true});
        $('modal-box').classList.add('workspace-matrix-wide');
        $('wk-matrix-filter').addEventListener('input',e=>{
            const q=e.target.value.trim().toLocaleLowerCase('ru');
            $('modal-body').querySelectorAll('[data-wk-perm]').forEach(row=>{row.hidden=!(row.dataset.wkPerm+' '+row.firstElementChild.textContent).toLocaleLowerCase('ru').includes(q);});
        });
    }catch(e){if(token===getToken()&&root.isConnected)toast('Не удалось загрузить матрицу: '+e.message,'error');}
    finally{if(trigger.isConnected)trigger.disabled=false;}
}

async function openEditPermissions(uid) {
    if (!isSuperAdmin() || !_adminPermsMap[uid]) return;
    const meta = _adminPermsMap[uid];
    const activePerms = meta.permissions || {};
    const sessionToken = getToken();
    const sameSession = () => isSuperAdmin() && !!sessionToken && getToken() === sessionToken;
    const onAdminsPage = () => $('page-content').dataset.page === 'admins';
    let permsList;
    try {
        const data = await api('/api/admin/permissions-list', {});
        if (!sameSession() || !onAdminsPage()) return;
        if (!Array.isArray(data.permissions) || !data.permissions.length) throw new Error('Список разрешений пуст');
        permsList = data.permissions;
    } catch (e) { toast('Ошибка загрузки списка прав', 'error'); return; }
    // Categories are presentation only. The server remains the source of permission keys.
    const groups = [
        ['Сотрудники', ['users_create','users_edit','users_fire']],
        ['Медицинские книжки', ['medbook_edit','medbook_doctors_manage','medbook_tests_manage','medbook_vaccines_manage']],
        ['Рестораны и справочники', ['restaurant_tu','restaurant_create','restaurant_edit','positions_edit','citizenships_edit']],
        ['Новости и стандарты', ['news_write','news_edit','news_suggest','standards_edit']],
        ['Коммуникации и обучение', ['faq_edit','questions_reply','certification_edit','academy_edit']],
        ['Чек-листы', ['checklist_create','checklist_edit']],
        ['Доступ к платформам', ['timesheet_access','sales_access']],
        ['WOKKER CONTROL', ['control_access','control_view_all','control_manage','control_receipts_view']]
    ];
    const known = new Set(groups.flatMap(g => g[1]));
    groups.push(['Другие разрешения', permsList.filter(p => !known.has(p.key)).map(p => p.key)]);
    const before = new Set(permsList.filter(p => workspaceAssignedPermission(activePerms,p.key)).map(p => p.key));
    const escape = esc;
    const sections = groups.map(([title, keys]) => {
        const list = permsList.filter(p => keys.includes(p.key));
        if (!list.length) return '';
        return `<fieldset class="workspace-perm-group"><legend>${escape(title)}</legend>
            <div class="workspace-perm-grid">${list.map(p => `<label class="workspace-perm-item"><input type="checkbox" class="perm-checkbox" value="${escape(p.key)}" ${before.has(p.key) ? 'checked' : ''}><span>${escape(p.label)}</span></label>`).join('')}</div></fieldset>`;
    }).join('');
    openModal('Настройка прав администратора', `
        <div class="workspace-perm-heading"><div><strong>${escape(meta.name)}</strong><p>Индивидуальные разрешения. Полномочия, наследуемые по роли, могут действовать независимо от этого списка.</p></div><output id="perm-count" aria-live="polite"></output></div>
        <div class="workspace-perm-toolbar"><input class="form-input" id="perm-search" type="search" placeholder="Поиск разрешений" aria-label="Поиск разрешений"><label><input id="perm-assigned" type="checkbox"> Только назначенные</label></div>
        <div id="perm-groups">${sections}</div><p id="perm-empty" hidden>Разрешения не найдены</p><div class="form-hint error" id="perm-error" role="alert"></div>
        `, `<button class="btn btn--ghost" id="perm-cancel">Отмена</button><button class="btn btn--primary" id="perm-save">Сохранить</button>`, {wide:true});
    const body = $('modal-body'), save = $('perm-save'), cancel = $('perm-cancel');
    const boxes = [...body.querySelectorAll('.perm-checkbox')];
    const selection = () => new Set(boxes.filter(c => c.checked).map(c => c.value));
    const update = () => {
        const chosen = selection();
        $('perm-count').textContent = 'Назначено ' + chosen.size + ' из ' + boxes.length;
        const q = $('perm-search').value.trim().toLocaleLowerCase('ru');
        for (const box of boxes) {
            const item = box.closest('label');
            item.hidden = ($('perm-assigned').checked && !box.checked) || !(item.textContent + ' ' + box.value).toLocaleLowerCase('ru').includes(q);
        }
        let visible = 0;
        for (const group of body.querySelectorAll('.workspace-perm-group')) {
            group.hidden = !group.querySelector('.workspace-perm-item:not([hidden])');
            if (!group.hidden) visible++;
        }
        $('perm-empty').hidden = visible > 0;
        save.disabled = chosen.size === before.size && [...chosen].every(k => before.has(k));
    };
    $('perm-search').addEventListener('input', update);
    $('perm-assigned').addEventListener('change', update);
    boxes.forEach(box => box.addEventListener('change', update));
    cancel.addEventListener('click', () => closeModal());
    update();
    save.addEventListener('click', async () => {
        if (!sameSession() || !onAdminsPage() || save.disabled) return;
        const chosen = selection();
        const added = [...chosen].filter(k => !before.has(k)).length;
        const removed = [...before].filter(k => !chosen.has(k)).length;
        if (!window.confirm('Изменить права? Добавлено: ' + added + ', отозвано: ' + removed + '.')) return;
        const errEl = $('perm-error');
        errEl.textContent = '';
        save.disabled = true; cancel.disabled = true;
        boxes.forEach(box => { box.disabled = true; });
        try {
            await api('/api/admin/set-permissions', { user_id: uid, permissions: Object.fromEntries([...chosen].map(k => [k,true])) });
            clearCache();
            if (!sameSession() || !onAdminsPage()) return;
            toast('Права обновлены', 'success');
            if (save.isConnected) closeModal();
            await loadAdmins();
        } catch (e) {
            if (errEl.isConnected) errEl.textContent = 'Ошибка: ' + e.message;
        } finally {
            if (save.isConnected && $('modal-overlay').classList.contains('show')) {
                boxes.forEach(box => { box.disabled = false; });
                cancel.disabled = false; update();
            }
        }
    });
}

// ═══════════════════════════════════════════
// REPORTS
// ═══════════════════════════════════════════
async function loadReports() {
    $('page-content').innerHTML = '<div class="loading">Загрузка...</div>';
    try {
        const data = await api('/api/admin/reports', {});
        const r = data.report || {};
        $('page-content').innerHTML = `
            <div class="stats-grid">
                <div class="neu-card neu-card--stat purple"><div class="neu-card__label">Активные сотрудники</div><div class="neu-card__value">${r.active || 0}</div></div>
                <div class="neu-card neu-card--stat yellow"><div class="neu-card__label">На модерации</div><div class="neu-card__value">${(r.news_pending || 0) + (r.standards_pending || 0)}</div></div>
                <div class="neu-card neu-card--stat blue"><div class="neu-card__label">Медкнижки</div><div class="neu-card__value">${r.medbooks_alert || 0}</div></div>
                <div class="neu-card neu-card--stat green"><div class="neu-card__label">Вопросы</div><div class="neu-card__value">${r.questions_open || 0}</div></div>
            </div>`;
    } catch (e) {
        $('page-content').innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`;
    }
}

// ═══════════════════════════════════════════
// AUDIT
// ═══════════════════════════════════════════
async function loadAudit() {
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header"><div class="neu-card__header-title">История действий</div></div>
            <div id="audit-list"><div class="loading">Загрузка...</div></div>
        </div>`;
    const root=$('audit-list'),token=getToken();
    try {
        const data = await api('/api/admin/audit', {});
        if(!root.isConnected||token!==getToken())return;
        const list = data.audit || [];
        const actions=[...new Set(list.map(a=>String(a.action||'')).filter(Boolean))].sort();
        root.innerHTML=`<div class="workspace-view-toolbar"><input class="form-input" type="search" id="wk-audit-search" aria-label="Поиск в истории" placeholder="Поиск по действию, объекту или деталям"><select class="form-select" id="wk-audit-action" aria-label="Тип действия"><option value="">Все действия</option>${actions.map(a=>`<option value="${esc(a)}">${esc(a)}</option>`).join('')}</select><button type="button" class="btn btn--sm btn--ghost" id="wk-audit-reset">Сбросить</button></div><p id="wk-audit-count" class="workspace-audit-count" aria-live="polite"></p><div class="table-wrap"><table class="t"><thead><tr><th>Дата</th><th>Действие</th><th>Объект</th><th>Детали</th></tr></thead><tbody id="wk-audit-rows"></tbody></table></div>`;
        const render=()=>{
            if(!root.isConnected||token!==getToken())return;
            const q=$('wk-audit-search').value.trim().toLocaleLowerCase('ru'), action=$('wk-audit-action').value;
            const filtered=list.filter(a=>(!action||a.action===action)&&(!q||[a.action,a.target_type,a.target_id,a.details].some(v=>String(v??'').toLocaleLowerCase('ru').includes(q))));
            $('wk-audit-count').textContent='Показано '+filtered.length+' из '+list.length+' загруженных записей';
            $('wk-audit-rows').innerHTML=filtered.map(a=>`<tr><td style="white-space:nowrap;color:var(--text-sec);font-size:12px;">${esc(fmtDate(a.created_at,true))}</td><td style="font-weight:600;">${esc(a.action||'—')}</td><td><span class="tag">${esc((a.target_type||'')+' '+(a.target_id||''))}</span></td><td style="font-size:13px;color:var(--text-sec);">${esc(a.details||'')}</td></tr>`).join('')||'<tr><td colspan="4" class="empty">Нет записей по выбранным условиям</td></tr>';
        };
        $('wk-audit-search').addEventListener('input',render);
        $('wk-audit-action').addEventListener('change',render);
        $('wk-audit-reset').addEventListener('click',()=>{$('wk-audit-search').value='';$('wk-audit-action').value='';render();});
        render();
    }catch(e){if(root.isConnected&&token===getToken())root.innerHTML=`<div class="empty">Ошибка: ${esc(e.message)}</div>`;}
}

// ═══════════════════════════════════════════
// PAGE LOADERS
// ═══════════════════════════════════════════
const PAGE_LOADERS = {
    dashboard: loadDashboard,
    users: loadUsers,
    medbooks: loadMedbooks,
    news: loadNews,
    standards: loadStandards,
    certification: loadCertification,
    faq: loadFAQ,
    restaurants: loadRestaurants,
    positions: loadPositions,
    citizenships: loadCitizenships,
    questions: loadQuestions,
    admins: loadAdmins,
    reports: loadReports,
    audit: loadAudit,
    protectedFiles: loadProtectedFiles,
    security: loadSecurityOverview,
};

// ═══════════════════════════════════════════
// INIT
// ═══════════════════════════════════════════
document.addEventListener('DOMContentLoaded', () => {
    // Login
    $('login-btn')?.addEventListener('click', doLogin);
    $('login-password')?.addEventListener('keypress', e => { if (e.key === 'Enter') doLogin(); });
    $('login-login')?.addEventListener('input', e => {
        e.target.value = e.target.value.toLowerCase().replace(/[^a-z0-9]/g, '').slice(0, 5);
    });

    // Logout
    $('logout-btn')?.addEventListener('click', async () => {
        try { await api('/api/auth/logout', { webToken: getToken() }); } catch (e) {}
        clearToken(); clearCache(); showLogin();
    });

    // Change password
    $('change-password-btn')?.addEventListener('click', () => {
        openModal('Сменить пароль', `
            <div class="form-group"><label>Текущий пароль</label><input class="form-input" id="cp-old" type="password"></div>
            <div class="form-group"><label>Новый пароль</label><input class="form-input" id="cp-new" type="password"></div>
            <div class="form-hint" id="cp-error"></div>
        `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="cp-save">Сохранить</button>`);
        $('cp-save').addEventListener('click', async () => {
            const errEl = $('cp-error'); errEl.textContent = '';
            try {
                await api('/api/admin/change-password', { old_password: $('cp-old').value, new_password: $('cp-new').value });
                toast('Пароль изменён', 'success'); closeModal();
            } catch (e) { errEl.textContent = 'Ошибка: ' + e.message; }
        });
    });

    // Nav
    document.querySelectorAll('.nav-item').forEach(item => {
        item.addEventListener('click', () => {
            navigate(item.dataset.page);
            closeSidebar();
        });
    });

    // Sidebar
    $('hamburger')?.addEventListener('click', openSidebar);
    $('overlay')?.addEventListener('click', closeSidebar);

    // Explicit dismissals are guarded; successful save and forced logout call closeModal directly.
    $('modal-overlay')?.addEventListener('click', e => {
        const button=e.target.closest('button');
        const dismiss=e.target===$('modal-overlay')||button?.id==='modal-close'||button?.id==='perm-cancel'||(button&&$('modal-footer')?.contains(button)&&['Отмена','Закрыть'].includes(button.textContent.trim()));
        if(dismiss&&!workspaceCanDismiss()){e.preventDefault();e.stopImmediatePropagation();}
    },true);
    $('modal-close')?.addEventListener('click', closeModal);
    $('modal-overlay')?.addEventListener('click', e => { if (e.target === $('modal-overlay')) closeModal(); });
    document.addEventListener('keydown',e=>{
        if(e.key==='Escape'&&$('modal-overlay')?.classList.contains('show')&&!document.querySelector('dialog[open]')){
            e.preventDefault();if(workspaceCanDismiss())closeModal();
        }
    });
    window.addEventListener('beforeunload',e=>{if(workspaceDirtyForm()){e.preventDefault();e.returnValue='';}});

    // Auto-init
    if (getToken()) {
        checkAdminAndLoad();
    } else {
        showLogin();
    }
});


async function loadProtectedFiles() {
    if (!canPublish()) return;
    const token = getToken();
    const host = $('page-content');
    host.innerHTML = '<div class="neu-card"><div class="neu-card__header"><div class="neu-card__header-title">Управление старыми вложениями</div></div><p class="form-hint">Укажите точное имя файла из закрытого отчёта инвентаризации. Содержимое файлов здесь не раскрывается. Перед согласованием проверьте происхождение, содержимое и допустимую аудиторию отдельно. Медицинские и персональные документы нельзя публиковать как общие материалы.</p><form id="pf-search" class="workspace-view-toolbar"><input class="form-input" id="pf-name" maxlength="255" required aria-label="Имя файла" placeholder="Имя файла с расширением"><button class="btn btn--primary" type="submit">Проверить</button></form><div id="pf-results" aria-live="polite"></div></div>';
    const root = $('pf-results'), form = $('pf-search'), input = $('pf-name');
    let revision = 0;
    const alive = () => root.isConnected && host.dataset.page === 'protectedFiles' && getToken() === token && canPublish();
    const kindNames = {news:'Новость', standard:'Стандарт', academy:'Урок Академии'};
    const statusNames = {published:'Опубликован', draft:'Черновик', pending:'На согласовании', rejected:'Отклонён'};
    const inspect = async filename => {
        const rev = ++revision;
        root.innerHTML = '<div class="loading">Загрузка...</div>';
        try {
            const data = await api('/api/admin/protected-files/inspect', {filename});
            if (!alive() || rev !== revision) return;
            const refs = Array.isArray(data.references) ? data.references : [];
            const history = Array.isArray(data.history) ? data.history : [];
            root.innerHTML = '<h3>Файл: '+esc(data.filename)+'</h3><p class="form-hint">'+(data.exists?'Файл найден':'Файл отсутствует или небезопасен')+' · '+(data.registered?'Зарегистрированный файл':'Старое вложение')+'</p>'+
                '<div class="table-wrap"><table class="t"><thead><tr><th>Материал</th><th>Статус</th><th>Согласование</th><th>Действие</th></tr></thead><tbody>'+
                (refs.map((r,i)=>{
                    const mid = Number(r.material_id);
                    const valid = Number.isSafeInteger(mid) && mid>0;
                    const approve = valid && !data.registered && data.exists && r.status==='published' && !r.approved_by;
                    const revoke = valid && r.has_grant;
                    return '<tr><td>'+esc(kindNames[r.kind]||r.kind)+' №'+esc(r.material_id)+'</td><td>'+esc(statusNames[r.status]||r.status||'Связь отсутствует')+'</td><td>'+esc(r.approved_by?'Согласовано · ID '+r.approved_by:'Нет действующего согласования')+'</td><td>'+
                        (approve?'<button type="button" class="btn btn--sm btn--primary" data-pf-approve="'+i+'">Согласовать</button>':'')+
                        (revoke?'<button type="button" class="btn btn--sm btn--outline-danger" data-pf-revoke="'+i+'">Отозвать</button>':'')+'</td></tr>';
                }).join('')||'<tr><td colspan="4" class="empty">Связанные материалы не найдены</td></tr>')+
                '</tbody></table></div>'+(data.references_truncated?'<p class="form-hint">Показаны первые 200 связей.</p>':'')+
                '<h3>История действий</h3><div class="table-wrap"><table class="t"><thead><tr><th>Дата</th><th>Действие</th><th>Материал</th><th>ID администратора</th></tr></thead><tbody>'+
                (history.map(r=>'<tr><td>'+esc(fmtDate(r.created_at,true))+'</td><td>'+esc(r.action==='approve'?'Согласование':r.action==='auto_revoke'?'Автоматический отзыв':'Отзыв')+'</td><td>'+esc(kindNames[r.kind]||r.kind)+' №'+esc(r.material_id)+'</td><td>'+esc(r.actor_id??'Система')+'</td></tr>').join('')||'<tr><td colspan="4" class="empty">Нет действий</td></tr>')+
                '</tbody></table></div>'+(data.history_truncated?'<p class="form-hint">Показаны последние 100 действий.</p>':'');
            for (const btn of root.querySelectorAll('[data-pf-approve],[data-pf-revoke]')) {
                btn.addEventListener('click', async () => {
                    if (!alive() || rev!==revision) return;
                    const action = btn.hasAttribute('data-pf-approve')?'approve':'revoke';
                    const row = refs[Number(btn.dataset.pfApprove ?? btn.dataset.pfRevoke)];
                    if (!row) return;
                    const question = action==='approve'?'Подтверждаете, что лично проверили происхождение и содержимое файла, он не содержит персональных или медицинских данных и предназначен для общесетевой публикации?':'Отозвать согласование? Доступ через эту связь будет закрыт.';
                    if (!window.confirm(question)) return;
                    const buttons = [...root.querySelectorAll('[data-pf-approve],[data-pf-revoke]')];
                    buttons.forEach(b=>b.disabled=true);
                    try {
                        await api('/api/admin/protected-files/legacy-grant', {filename,kind:row.kind,material_id:Number(row.material_id),action,confirmed:true});
                        if (alive() && rev===revision) await inspect(filename);
                    } catch (e) {
                        if (alive() && rev===revision) { toast(e.message,'error'); buttons.forEach(b=>b.disabled=false); }
                    }
                });
            }
        } catch(e) {
            if (alive() && rev===revision) root.innerHTML='<div class="empty">Ошибка: '+esc(e.message)+'</div>';
        }
    };
    form.addEventListener('submit', e=>{e.preventDefault(); if(alive()&&input.value.trim()) inspect(input.value.trim());});
}


let medicalDocumentController = null;
function stopMedicalDocuments() {
    if (medicalDocumentController) medicalDocumentController.abort();
    medicalDocumentController = null;
    const input = $('medical-scan-file');
    if (input) input.value = '';
    const list = $('medical-scan-list');
    if (list) list.replaceChildren();
    const status = $('medical-scan-status');
    if (status) status.textContent = '';
}

function bindMedicalDocuments(uid, token, catalogs = {}) {
    const root = $('medical-documents');
    if (!root || !token || !/^[1-9][0-9]*$/.test(String(uid))) return;
    const controller = new AbortController();
    medicalDocumentController = controller;
    const revision = workspaceFormRevision;
    const base = '/api/admin/medbook/documents/' + encodeURIComponent(String(uid));
    const input = $('medical-scan-file'), upload = $('medical-scan-upload'), refresh = $('medical-scan-refresh');
    const status = $('medical-scan-status'), list = $('medical-scan-list');
    const reference = $('medical-scan-reference'), history = $('medical-scan-history');
    const replacementHint = $('medical-scan-replacement'), cancelReplacement = $('medical-scan-cancel-replace');
    const labels = {doctor:'Врачи',test:'Анализы',vaccine:'Прививки'};
    for (const [kind,label] of Object.entries(labels)) {
        const group = document.createElement('optgroup'); group.label=label;
        for (const item of (Array.isArray(catalogs[kind]) ? catalogs[kind] : [])) {
            const id=Number(item.id);
            if(!Number.isInteger(id)||id<1||id>=2**31)continue;
            const option=document.createElement('option');
            option.value=kind+':'+id;option.textContent=String(item.name||'');group.append(option);
        }
        if(group.children.length)reference.append(group);
    }
    const extensions = {'application/pdf':'pdf','image/jpeg':'jpg','image/png':'png'};
    const alive = () => !controller.signal.aborted && root.isConnected &&
        revision === workspaceFormRevision && getToken() === token && hasPerm('medbook_edit');
    let busy = false, replacing = null, documents = [];
    const resetReplacement = () => {
        replacing=null; input.value=''; reference.disabled=busy;
        replacementHint.hidden=true;replacementHint.textContent='';
        cancelReplacement.hidden=true;upload.textContent='Загрузить скан';
    };
    const setBusy = value => { busy = value; upload.disabled = value; refresh.disabled = value;
        reference.disabled=value||!!replacing; history.disabled=value; cancelReplacement.disabled=value;
        input.disabled=value; list.querySelectorAll('button').forEach(button=>button.disabled=value); };
    cancelReplacement.addEventListener('click',()=>{if(alive()&&!busy){resetReplacement();status.textContent='';}});
    const beginReplacement=doc=>{
        if(!alive()||busy||doc.current===false)return;
        input.value=''; replacing=doc; reference.disabled=true;
        replacementHint.hidden=false;replacementHint.textContent='Замена: '+(doc.reference_name||'Общий документ')+'. Предыдущая версия останется в истории.';
        cancelReplacement.hidden=false;upload.textContent='Сохранить новую версию';
        input.focus();
    };
    const request = async (path, options={}) => {
        if (!alive()) throw new Error('Сессия изменена');
        const res = await fetch(path,{...options,headers:{...options.headers,Authorization:'Bearer '+token},
            cache:'no-store',redirect:'error',signal:controller.signal});
        if (!alive()) throw new Error('Сессия изменена');
        if (res.status===401) { clearToken(); showLogin(); throw new Error('unauthorized'); }
        if (!res.ok) {
            const error = await res.json().catch(()=>({}));
            if (!alive()) throw new Error('Сессия изменена');
            if (error.error==='fired') { clearToken(); showLogin(); }
            throw new Error(error.error==='medical_file_blocked'?'Документ заблокирован антивирусной проверкой. Обратитесь к администратору.':error.error==='medical_scanner_unavailable'?'Антивирусная проверка недоступна. Передача документа заблокирована.':res.status===403||res.status===404?'Нет доступа к документам':res.status===413?'Файл превышает 10 МБ':'Не удалось выполнить операцию');
        }
        return res;
    };
    const load = async () => {
        const response = await request(base);
        const data = await response.json();
        if (!alive()) return;
        documents = Array.isArray(data.documents)?data.documents:[];
        if(replacing&&!documents.some(d=>d.id===replacing.id&&d.current!==false))resetReplacement();
        render();
        status.textContent=data.truncated?'Показаны последние 100 документов.':'';
    };
    const render=()=>{
        if(!alive())return;
        list.replaceChildren();
        const table = document.createElement('table');
        table.className = 't';
        table.innerHTML = '<thead><tr><th>Обследование</th><th>Дата загрузки</th><th>Формат</th><th>Размер</th><th>Версия</th><th>Действия</th></tr></thead>';
        const tbody = table.createTBody();
        for (const doc of documents) {
            if(doc.current===false&&!history.checked)continue;
            if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(doc.id||'') || !extensions[doc.media_type]) continue;
            const row = tbody.insertRow();
            for (const value of [doc.reference_name||'Общий документ',fmtDate(doc.created_at,true),extensions[doc.media_type].toUpperCase(),Math.ceil(Number(doc.size||0)/1024)+' КБ',doc.current===false?'Предыдущая':'Актуальная']) row.insertCell().textContent=String(value);
            const button = document.createElement('button');
            button.type='button';button.className='btn btn--sm btn--ghost';button.textContent='Скачать';
            const actions=row.insertCell();actions.append(button);button.disabled=busy;
            if(doc.current!==false){const replaceButton=document.createElement('button');replaceButton.type='button';replaceButton.className='btn btn--sm btn--ghost';replaceButton.textContent='Заменить';replaceButton.disabled=busy;replaceButton.addEventListener('click',()=>beginReplacement(doc));actions.append(replaceButton);}
            button.addEventListener('click',async()=>{
                if (!alive()||busy) return;
                setBusy(true);status.textContent='Скачивание…';
                try {
                    const res=await request(base+'/'+encodeURIComponent(doc.id));
                    const blob=await res.blob();
                    if (!alive()) return;
                    const url=URL.createObjectURL(blob);
                    try {
                        const link=document.createElement('a');
                        link.href=url;link.download='medical-document.'+extensions[doc.media_type];
                        document.body.append(link);link.click();link.remove();
                    } finally { setTimeout(()=>URL.revokeObjectURL(url),1000); }
                    status.textContent='Документ скачивается.';
                } catch(e) { if(alive()) status.textContent=e.message; }
                finally { if(alive()) setBusy(false); }
            });
        }
        if(tbody.rows.length) { const wrap=document.createElement('div');wrap.className='table-wrap';wrap.append(table);list.append(wrap); }
        else list.textContent=documents.length?'Нет актуальных документов в загруженном списке':'Документы не загружены';
    };
    history.addEventListener('change',render);
    const refreshList=async()=>{
        if(!alive()||busy)return;
        setBusy(true);status.textContent='Загрузка списка…';
        try { await load(); }
        catch(e) { if(alive()){list.replaceChildren();status.textContent=e.message;} }
        finally {if(alive())setBusy(false);}
    };
    refresh.addEventListener('click',refreshList);
    upload.addEventListener('click',async()=>{
        if(!alive()||busy)return;
        const file=input.files?.[0];
        if(!file||!extensions[file.type]||file.size<1||file.size>10*1024*1024){
            status.textContent='Выберите PDF, JPEG или PNG размером до 10 МБ.';return;
        }
        const wasReplacement=!!replacing;
        if(wasReplacement&&!window.confirm('Сохранить новую версию? Предыдущая версия останется в истории.'))return;
        const headers={'Content-Type':file.type};
        if(replacing)headers['X-Medical-Replaces']=replacing.id;
        else if(reference.value){
            const [kind,id]=reference.value.split(':');
            headers['X-Medical-Reference-Kind']=kind;headers['X-Medical-Reference-Id']=id;
        }
        setBusy(true);status.textContent='Загрузка документа…';
        try{
            await request(base,{method:'POST',headers,body:file});
            if(!alive())return;
            resetReplacement();
            try { await load(); if(alive()) status.textContent=wasReplacement?'Новая версия сохранена.':'Документ сохранён.'; }
            catch(e){if(alive()){list.replaceChildren();status.textContent='Документ сохранён, но список не обновился. Нажмите «Обновить».';}}
        }catch(e){if(alive())status.textContent=e.message;}
        finally{if(alive())setBusy(false);}
    });
    refreshList();
}


async function loadSecurityOverview() {
    if(!canPublish())return;
    const token=getToken(),host=$('page-content');
    host.innerHTML='<div class="neu-card"><div class="neu-card__header"><div class="neu-card__header-title">Антивирусная защита медицинских документов</div><button id="sec-refresh" class="btn btn--ghost" type="button">Обновить</button></div><div id="sec-overview" aria-live="polite"></div></div><div class="neu-card" style="margin-top:16px"><div class="neu-card__header"><div class="neu-card__header-title">Инциденты безопасности</div><button id="incident-refresh" type="button" class="btn btn--ghost">Обновить</button></div><div id="incident-center" aria-live="polite"></div></div>';
    const root=$('sec-overview'),refresh=$('sec-refresh');
    const alive=()=>root.isConnected&&host.dataset.page==='security'&&token===getToken()&&canPublish();
    const available={available:'Доступен',unavailable:'Недоступен',not_configured:'Не настроен',busy:'Проверка занята'};
    const freshness={fresh:'Не старше 48 часов',stale:'Старше 48 часов',unknown:'Не определена'};
    const verdicts={blocked:'Заблокирован',unavailable:'Сканер недоступен'};
    const operations={upload:'Загрузка',download:'Скачивание'};
    let busy=false;
    const load=async()=>{
        if(!alive()||busy)return;
        busy=true;refresh.disabled=true;root.textContent='Проверка…';
        try{
            const data=await api('/api/admin/security/overview',{});
            if(!alive())return;
            const scanner=data.scanner||{},counts=data.last_24h||{};
            const warnings=[];
            if(scanner.availability!=='available')warnings.push('Антивирус недоступен или его состояние не подтверждено.');
            if(scanner.freshness!=='fresh')warnings.push('Актуальность антивирусной базы требует проверки.');
            if(Number(counts.blocked)>0)warnings.push('За последние 24 часа обнаружены заблокированные документы.');
            if(Number(counts.unavailable)>0)warnings.push('За последние 24 часа были отказы сканирования.');
            root.innerHTML='<div class="form-group"><strong>Состояние сканера:</strong> '+esc(available[scanner.availability]||'Не определено')+
                '<p>Версия движка: '+esc(scanner.engine_version||'—')+' · База: '+esc(scanner.database_version||'—')+'</p>'+
                '<p>Возраст базы: '+esc(freshness[scanner.freshness]||'Не определён')+'</p>'+
                '<p>Последняя проверка: '+esc(scanner.checked_at?fmtDate(scanner.checked_at,true):'—')+'</p></div>'+
                '<h3>События за 24 часа</h3><p>Блокировки: '+esc(counts.blocked??'—')+' · Отказы сканирования: '+esc(counts.unavailable??'—')+'</p>'+
                (warnings.length?'<div role="alert" class="form-hint error">'+warnings.map(w=>'<p>'+esc(w)+'</p>').join('')+'</div>':'<p class="form-hint">По отображаемым показателям предупреждений нет.</p>')+
                '<h3>Последние события</h3><label for="sec-filter">Тип события</label><select class="form-select" id="sec-filter"><option value="">Все события</option><option value="blocked">Блокировки</option><option value="unavailable">Отказы сканирования</option></select><div class="table-wrap"><table class="t"><thead><tr><th>Дата</th><th>Операция</th><th>Результат</th></tr></thead><tbody id="sec-events"></tbody></table></div>'+
                (data.truncated?'<p class="form-hint">Показаны последние 100 событий.</p>':'');
            const events=Array.isArray(data.events)?data.events:[];
            const render=()=>{
                if(!alive())return;
                const filter=$('sec-filter').value;
                $('sec-events').innerHTML=events.filter(e=>!filter||e.verdict===filter).map(e=>'<tr><td>'+esc(fmtDate(e.created_at,true))+'</td><td>'+esc(operations[e.operation]||'—')+'</td><td>'+esc(verdicts[e.verdict]||'—')+'</td></tr>').join('')||'<tr><td colspan="3" class="empty">Нет событий</td></tr>';
            };
            $('sec-filter').addEventListener('change',render);render();
        }catch(e){if(alive())root.textContent='Не удалось получить сведения о безопасности.';}
        finally{busy=false;if(alive())refresh.disabled=false;}
    };
    refresh.addEventListener('click',load);await Promise.all([load(),bindSecurityIncidents(token,host)]);
}


async function bindSecurityIncidents(token,host) {
    const root=$('incident-center'),refresh=$('incident-refresh');
    if(!root||!refresh)return;
    const alive=()=>root.isConnected&&host.dataset.page==='security'&&getToken()===token&&canPublish();
    const kinds={blocked_file:'Блокировка документа',scanner_unavailable:'Недоступность сканера',signature_stale:'Устаревшая база'};
    const states={open:'Новый',acknowledged:'В работе',resolved:'Закрыт'};
    const severity={critical:'Критический',high:'Высокий'};
    const responseStates={overdue:'Просрочено',pending:'Ожидает реакции',late:'Принят с опозданием',on_time:'Принят вовремя',unknown:'Не определено'};
    const actions={created:'Создан',acknowledged:'Принят в работу',resolved:'Закрыт',recovered:'Восстановление обнаружено',recurred:'Повторный сбой'};
    let busy=false;
    const disable=value=>{busy=value;refresh.disabled=value;root.querySelectorAll('button').forEach(b=>b.disabled=value);};
    const load=async()=>{
        if(!alive()||busy)return;
        disable(true);root.textContent='Загрузка…';
        try{
            const data=await api('/api/admin/security/incidents',{});
            if(!alive())return;
            const counts=data.counts||{},notice=data.notifications||{},rows=Array.isArray(data.incidents)?data.incidents:[];
            root.innerHTML='<p><strong>Новые: '+esc(counts.open??'—')+'</strong> · В работе: '+esc(counts.acknowledged??'—')+' · Закрытые: '+esc(counts.resolved??'—')+'</p>'+
                (Number(counts.open)>0?'<p role="alert" class="form-hint error">Есть новые инциденты, требующие рассмотрения. Критических: '+esc(notice.critical??'—')+' · Просрочено: '+esc(notice.overdue??'—')+'</p>':'')+
                '<div class="table-wrap"><table class="t"><thead><tr><th>Инцидент</th><th>Приоритет</th><th>Создан</th><th>Срок реакции</th><th>Реакция</th><th>Статус</th><th>Восстановление</th><th>Действия</th></tr></thead><tbody id="incident-rows"></tbody></table></div><div id="incident-history"></div><p id="incident-error" class="form-hint error" role="status"></p>'+
                (data.truncated?'<p class="form-hint">Показаны до 100 инцидентов, незакрытые в начале списка.</p>':'');
            const tbody=$('incident-rows');
            for(const item of rows){
                if(typeof item.id!=='string'||!/^[1-9][0-9]{0,18}$/.test(item.id))continue;
                const row=tbody.insertRow();
                for(const v of [kinds[item.kind]||'—',severity[item.severity]||'—',fmtDate(item.created_at,true),item.response_due_at?fmtDate(item.response_due_at,true):'—',responseStates[item.response_state]||'—',states[item.status]||'—',item.recovered_at?fmtDate(item.recovered_at,true):'—'])row.insertCell().textContent=v; if(item.response_state==='overdue'||item.response_state==='late')row.cells[4].classList.add('error');
                const cell=row.insertCell();
                const add=(label,action)=>{
                    const btn=document.createElement('button');btn.className='btn btn--sm btn--ghost';btn.type='button';btn.textContent=label;cell.append(btn);
                    btn.addEventListener('click',async()=>{
                        if(!alive()||busy)return;
                        if(action!=='history'&&!window.confirm(action==='acknowledged'?'Принять инцидент в работу?':'Подтверждаете завершение проверки и закрытие инцидента?'))return;
                        disable(true);$('incident-error').textContent='';
                        try{
                            const result=await api('/api/admin/security/incidents/action',{incident_id:item.id,action,confirmed:true});
                            if(!alive())return;
                            if(action==='history'){
                                const history=Array.isArray(result.history)?result.history:[];
                                $('incident-history').innerHTML='<h3>История инцидента №'+esc(item.id)+'</h3>'+history.map(h=>'<p>'+esc(fmtDate(h.created_at,true))+' · '+esc(actions[h.action]||'—')+' · '+esc(h.actor_id??'Система')+'</p>').join('')+(result.truncated?'<p>История ограничена последними 100 событиями.</p>':'');
                            }else{disable(false);await load();refreshSecurityNotifications();}
                        }catch(e){if(alive())$('incident-error').textContent='Не удалось выполнить действие. Обновите список и проверьте состояние инцидента.';}
                        finally{if(alive())disable(false);}
                    });
                };
                add('История','history');
                if(item.status==='open')add('В работу','acknowledged');
                if(item.status==='acknowledged'&&(item.kind==='blocked_file'||item.recovered_at))add('Закрыть','resolved');
            }
            if(!tbody.rows.length){const row=tbody.insertRow();const cell=row.insertCell();cell.colSpan=8;cell.textContent='Нет инцидентов';}
        }catch(e){if(alive())root.textContent='Не удалось получить список инцидентов.';}
        finally{if(alive())disable(false);}
    };
    refresh.addEventListener('click',load);await load();
}


let securityNoticeSession=null;
function stopSecurityNotifications(){
    if(securityNoticeSession){
        clearTimeout(securityNoticeSession.timer);
        securityNoticeSession.controller?.abort();
    }
    securityNoticeSession=null;
    const badge=$('security-incident-count');
    if(badge){badge.textContent='';badge.style.display='none';badge.removeAttribute('title');}
}
function startSecurityNotifications(){
    stopSecurityNotifications();
    const token=getToken();
    if(!canPublish()||!token)return;
    const session={token,timer:null,controller:null,previous:null};
    securityNoticeSession=session;
    refreshSecurityNotifications();
}
async function refreshSecurityNotifications(){
    const session=securityNoticeSession;
    if(!session)return;
    const alive=()=>securityNoticeSession===session&&session.token===getToken()&&canPublish();
    if(!alive()){stopSecurityNotifications();return;}
    if(session.controller)return;
    clearTimeout(session.timer);
    const badge=$('security-incident-count');
    if(!document.hidden){
        const controller=new AbortController();session.controller=controller;
        const timeout=setTimeout(()=>controller.abort(),8000);
        try{
            const res=await fetch('/api/admin/security/notifications',{method:'POST',
                headers:{'Authorization':'Bearer '+session.token,'Content-Type':'application/json'},
                body:'{}',cache:'no-store',redirect:'error',signal:controller.signal});
            if(!alive())return;
            if(res.status===401){clearToken();showLogin();return;}
            if(res.status===403){stopSecurityNotifications();return;}
            if(!res.ok)throw Error('notification request failed');
            const data=await res.json();
            if(!alive())return;
            const valid=n=>Number.isSafeInteger(n)&&n>=0;
            if(!valid(data.open)||!valid(data.critical)||!valid(data.overdue))throw Error('invalid counters');
            if(badge){
                badge.textContent=data.open>99?'99+':String(data.open);
                badge.style.display=data.open?'inline-block':'none';
                badge.title='Новых: '+data.open+'; критических: '+data.critical+'; просрочено: '+data.overdue;
            }
            const prev=session.previous;
            if(data.open>0&&(!prev||data.open>prev.open||data.critical>prev.critical||data.overdue>prev.overdue)){
                toast('Безопасность: новых '+data.open+', критических '+data.critical+', просрочено '+data.overdue,'error');
            }
            session.previous=data;
        }catch(e){
            if(alive()&&badge){badge.textContent='!';badge.title='Состояние уведомлений не подтверждено';badge.style.display='inline-block';}
        }finally{clearTimeout(timeout);session.controller=null;}
    }
    if(alive())session.timer=setTimeout(refreshSecurityNotifications,60000);
}
