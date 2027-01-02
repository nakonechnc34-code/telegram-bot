/* ═══════════════════════════════════════════
   WOKKER ADMIN — FULLY FUNCTIONAL DASHBOARD
   ═══════════════════════════════════════════ */

window.addEventListener('error', e => { e.preventDefault(); console.error('[global]', e.error); });

const TOKEN_KEY = 'wokker_admin_token';
const PORTAL_ADMIN = document.querySelector('meta[name="wokker-portal"]')?.content === 'admin';
let portalSession = PORTAL_ADMIN ? Symbol('portal-admin-session') : null;
let portalNavigating = false;
const portalImagePreviews = new Map();
const LOGIN_RE = /^[a-z]{3}\d{2}$/;
let ME = null;
let _cache = {};
let _adminPermsMap = {};
let desktopPermissionDraft = null;

const $ = id => document.getElementById(id);
const esc = s => (s == null ? '' : String(s)).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function getToken() { return PORTAL_ADMIN ? portalSession : localStorage.getItem(TOKEN_KEY) || ''; }
function setToken(t) { if (!PORTAL_ADMIN) localStorage.setItem(TOKEN_KEY, t); }
function clearToken() {
    if (PORTAL_ADMIN) portalSession = null;
    else localStorage.removeItem(TOKEN_KEY);
}
function adminHeaders(multipart = false) {
    if (PORTAL_ADMIN) return { 'X-Wokker-Portal': 'admin' };
    return multipart ? { 'X-Token': getToken() } : { 'Authorization': 'Bearer ' + getToken() };
}
function clearPortalPreviews() { portalImagePreviews.clear(); }
function portalImageName(raw) {
    if (!raw) return '';
    try {
        const url = new URL(raw, location.origin);
        if (url.origin !== location.origin || url.search || url.hash) return '';
        return url.pathname.match(/^\/(?:uploads|api\/download)\/([A-Za-z0-9][A-Za-z0-9_.-]{0,156}\.(?:avif|gif|jpe?g|png|webp))$/i)?.[1] || '';
    } catch (_) { return ''; }
}
function imageData(blob) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = reject;
        reader.readAsDataURL(blob);
    });
}
function adminImageAttributes(raw) {
    const name = PORTAL_ADMIN && portalImageName(raw);
    if (!name) return 'src="' + esc(getFileUrl(raw)) + '"';
    const preview = portalImagePreviews.get(name);
    return preview ? 'src="' + esc(preview) + '"' : 'data-portal-image="' + esc(name) + '"';
}
function loadPortalImages() {
    for (const image of document.querySelectorAll('img[data-portal-image]')) {
        const name = image.dataset.portalImage;
        delete image.dataset.portalImage;
        const session = getToken();
        if (!session) continue;
        fetch('/api/admin/content-image', {
            method:'POST', credentials:'same-origin', cache:'no-store',
            headers:{'Content-Type':'application/json',...adminHeaders()},
            body:JSON.stringify({name}),
        }).then(response => {
            if (!response.ok || !response.headers.get('Content-Type')?.startsWith('image/')) return null;
            return response.blob();
        }).then(blob => blob && imageData(blob)).then(url => {
            if (url && image.isConnected && getToken() === session) image.src = url;
        }).catch(() => {});
    }
}
function getFileUrl(url) {
    if (!url) return '';
    if (/^https?:\/\//i.test(url) || url.startsWith('data:')) return url;
    const cleanPath = url.startsWith('/') ? url : '/' + url;
    if (PORTAL_ADMIN) return portalImagePreviews.get(portalImageName(cleanPath)) || '';
    return cleanPath + (cleanPath.includes('?') ? '&' : '?') + 'webToken=' + encodeURIComponent(getToken());
}

let _cacheData = {};
async function cachedApi(path, body, ttl = 30000) {
    if (isTerritoryAdmin()) return api(path, body);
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
    el.setAttribute('role', type === 'error' ? 'alert' : 'status');
    container.appendChild(el);
    setTimeout(() => el.classList.add('toast-exiting'), 2600);
    setTimeout(() => el.remove(), 3000);
}

function beginAdminSave(button, pendingText='Сохраняю…') {
    if (!button?.isConnected || button.disabled) return null;
    const label=button.textContent;
    button.disabled=true;
    button.classList.add('workspace-save-pending');
    button.setAttribute('aria-busy','true');
    button.textContent=pendingText;
    return ()=>{
        button.disabled=false;
        button.classList.remove('workspace-save-pending');
        button.removeAttribute('aria-busy');
        button.textContent=label;
    };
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
            ...adminHeaders(),
        },
        body: JSON.stringify(body || {}),
        ...(PORTAL_ADMIN ? {credentials:'same-origin', cache:'no-store'} : {}),
    });
    if (sessionToken !== getToken()) throw new Error('unauthorized');
    if (res.status === 401) { clearToken(); showLogin(); throw new Error('unauthorized'); }
    if (res.status === 403) {
        let j = {};
        try { j = await res.json(); } catch (e) {}
        if (sessionToken !== getToken()) throw new Error('unauthorized');
        if (j.error === 'fired') { clearToken(); showLogin(); throw new Error('fired'); }
        if (isTerritoryAdmin() && res.status === 403) {
            clearToken(); showLogin(); throw new Error('unauthorized');
        }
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
            headers: adminHeaders(true),
            body: formData,
            ...(PORTAL_ADMIN ? {credentials:'same-origin', cache:'no-store'} : {}),
        });
        if (!res.ok) { const err = await res.json().catch(() => ({})); throw new Error(err.error || 'Upload failed'); }
        const payload = await res.json();
        const imageName = PORTAL_ADMIN && portalImageName(payload.url);
        if (imageName && /^image\/(?:avif|gif|jpeg|png|webp)$/.test(file.type)) {
            portalImagePreviews.set(imageName, await imageData(file));
        }
        return payload;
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
function canPublish() { return isSuperAdmin() || ME?.operations_delegate === true || isHR(); }
function workspaceAssignedPermission(permissions, key) {
    let p=permissions;
    if(typeof p==='string'){try{p=JSON.parse(p);}catch(_){return false;}}
    if(!p||typeof p!=='object'||Array.isArray(p)||!Object.hasOwn(p,key))return false;
    const value=p[key];
    // Sales and CONTROL require literal boolean true. Other grants follow the server's legacy parser.
    if(['admin_access','academy_access','sales_access','control_access','control_view_all','control_manage','control_receipts_view'].includes(key))return value===true;
    return value===true||value===1||value==='1'||(typeof value==='string'&&value.toLowerCase()==='true');
}
function isTerritoryAdmin() { return ME?.territory_admin_limited === true; }
function hasPerm(perm) {
    if (!ME) return false;
    if (isTerritoryAdmin() && !['admin_access','users_create','users_edit'].includes(perm)) return false;
    if (['admin_access','academy_access','academy_edit','sales_access','timesheet_access','control_access','control_view_all','control_manage','control_receipts_view'].includes(perm)) {
        return ['role','direct'].includes(workspacePermissionCell(ME,perm));
    }
    if (ME.operations_delegate === true) return ['role','direct'].includes(workspacePermissionCell(ME,perm));
    if (ME.is_super_admin || isHR()) return true;
    return workspaceAssignedPermission(ME.permissions,perm);
}


let workspaceFormBaseline=null;
let workspaceFormRevision=0;
let accessibleModalRestore = null;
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
    closeEmployeePasswordResetDialog();
    workspaceFormBaseline=null;
    const revision=++workspaceFormRevision;
    opts = opts || {};
    const titleEl = $('modal-title'); if (titleEl) titleEl.textContent = title;
    const bodyEl = $('modal-body'); if (bodyEl) bodyEl.innerHTML = bodyHtml;
    const footerEl = $('modal-footer'); if (footerEl) footerEl.innerHTML = footerHtml || '';
    const boxEl = $('modal-box'); if (boxEl) boxEl.className = 'modal' + (opts.wide ? ' wide' : '') + (opts.drawer ? ' workspace-record-drawer' : '');
    if (opts.accessible) {
        accessibleModalRestore = opts.accessible;
        boxEl.setAttribute('role','dialog');
        boxEl.setAttribute('aria-modal','true');
        boxEl.setAttribute('aria-labelledby','modal-title');
        boxEl.setAttribute('tabindex','-1');
        $('app').inert = true;
        queueMicrotask(() => { if(revision === workspaceFormRevision) boxEl.focus(); });
    }
    const overlayEl = $('modal-overlay'); if (overlayEl) overlayEl.classList.add('show');
    // Capture after synchronous editor initialization (table rows, selects, existing attachments).
    queueMicrotask(()=>{
        if(revision!==workspaceFormRevision||!overlayEl?.classList.contains('show'))return;
        if($('modal-footer')?.querySelector('button[id*="save"],#create-news-btn'))workspaceFormBaseline=workspaceFormSnapshot();
    });
}
function dismissDesktopReview() {
    const box = $('modal-box');
    if (!accessibleModalRestore || !box.classList.contains('desktop-review-dialog')) return closeModal();
    if (desktopPermissionDraft?.isSaving() || box.classList.contains('desktop-review-closing')) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return closeModal();
    const revision = workspaceFormRevision;
    box.classList.add('desktop-review-closing');
    const exit = box.getAnimations().find(animation => animation.animationName === 'desktop-review-out');
    const finish = () => { if (workspaceFormRevision === revision) closeModal(); };
    if (exit) exit.finished.then(finish, finish);
    else finish();
}

function closeModal() {
    closeEmployeePasswordResetDialog();
    const onboardingPassword=$('first-login-new-password');
    if(onboardingPassword)onboardingPassword.textContent='';
    workspaceFormBaseline=null;
    workspaceFormRevision++;
    const overlayEl = $('modal-overlay'); if (overlayEl) overlayEl.classList.remove('show');
    if (accessibleModalRestore) {
        const box = $('modal-box'), restore = accessibleModalRestore;
        accessibleModalRestore = null;
        ['role','aria-modal','aria-labelledby','tabindex'].forEach(attr=>box.removeAttribute(attr));
        box.classList.remove('desktop-review-dialog','desktop-review-closing');
        $('app').inert = false;
        if (restore.isConnected) restore.focus();
    }
}

function showLogin() {
    ME = null;
    desktopPermissionDraft = null;
    clearPortalPreviews();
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
    if (loginScreenEl) loginScreenEl.style.display = PORTAL_ADMIN ? 'none' : 'flex';
    if (PORTAL_ADMIN && !portalNavigating) {
        portalNavigating = true;
        location.replace('/');
    }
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
    if (PORTAL_ADMIN) return;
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
        if (res.status === 409 && (await res.json()).error === 'first_login_required') { location.assign('https://wokkeruser.ru/first-login'); return; }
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
            roleEl.textContent = ME.is_super_admin ? 'Супер-админ' : isHR() ? 'HR' : ME.operations_delegate ? 'Руководитель проекта' : 'Админ';
            roleEl.className = 'badge-role ' + (ME.is_super_admin ? 'super' : isHR() ? 'hr' : 'regular');
        }
        const adminsNav = $('nav-admins'); if (adminsNav) adminsNav.style.display = ME.is_super_admin ? 'flex' : 'none';
        $('nav-notification-positions')?.remove();
        if (PORTAL_ADMIN && ME.is_super_admin === true && adminsNav) {
            const session = getToken();
            api('/api/admin/notification-positions/read', {}).then(({data}) => {
                if (typeof data?.draft !== 'boolean' || session !== getToken() || !adminsNav.isConnected || $('nav-notification-positions')) return;
                const button = document.createElement('button');
                button.id = 'nav-notification-positions';
                button.type = 'button';
                button.className = 'nav-item';
                button.dataset.page = 'notificationPositions';
                button.textContent = 'Уведомления';
                if ($('page-content').dataset.page === 'notificationPositions') {
                    button.classList.add('nav-item--active');
                    button.setAttribute('aria-current','page');
                }
                button.addEventListener('click', () => { navigate('notificationPositions'); closeSidebar(); });
                adminsNav.after(button);
            }).catch(() => {});
        }
        if (typeof refreshStoplistsDraftNav === 'function') void refreshStoplistsDraftNav();
        $('nav-medbook-grant-diagnostics')?.remove();
        if (PORTAL_ADMIN && ME.is_super_admin === true && adminsNav) {
            const button = document.createElement('button');
            button.id = 'nav-medbook-grant-diagnostics';
            button.className = 'nav-item';
            button.type = 'button';
            button.textContent = 'Проверить права на медкнижки';
            $('nav').append(button);
            button.addEventListener('click', async () => {
                const session = getToken(), reset = beginAdminSave(button, 'Проверяю…');
                if (!reset) return;
                try {
                    const {keys, enabled} = await api('/api/admin/mobile-medbook-grant/diagnostics', {});
                    if (!button.isConnected || session !== getToken()) return;
                    if (!Number.isSafeInteger(keys) || !Number.isSafeInteger(enabled)
                        || enabled < 0 || keys < enabled) throw new Error('invalid_counts');
                    openModal('Права на мобильные медкнижки',
                        '<p>Записей с ключом: <strong>'+keys+'</strong></p><p>Активных прав: <strong>'+enabled+'</strong></p>',
                        '<button type="button" class="btn btn--ghost" onclick="closeModal()">Закрыть</button>');
                } catch (_) {
                    if (button.isConnected && session === getToken()) toast('Проверка прав сейчас недоступна.', 'error');
                } finally { reset(); }
            });
        }
        $('nav').classList.toggle('territory-limited', isTerritoryAdmin());
        const avatarEl = $('topbar-avatar'); if (avatarEl && ME.full_name) avatarEl.textContent = ME.full_name.charAt(0).toUpperCase();
        showApp();
        if (!PORTAL_ADMIN && 'serviceWorker' in navigator && navigator.serviceWorker.controller) {
            navigator.serviceWorker.controller.postMessage({ type: 'SET_TOKEN', token: getToken() });
        }
        navigate(PORTAL_ADMIN || isTerritoryAdmin() ? 'users' : 'dashboard');
        if (!PORTAL_ADMIN && !isTerritoryAdmin()) refreshCounters();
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
    admins: 'Администраторы', notificationPositions: 'Уведомления по должностям',
    stoplistsDraft: 'Стоп-листы', reports: 'Отчёты', audit: 'История'
};

const DESKTOP_ADMIN_PAGES = ['users', 'medbooks', 'admins', 'notificationPositions', 'stoplistsDraft', 'restaurants', 'positions', 'citizenships', 'audit'];
function setupDesktopAdmin() {
    const nav = $('nav');
    const pages = Object.fromEntries([...nav.querySelectorAll('[data-page]')].map(button => [button.dataset.page,button]));
    const directories = document.createElement('div');
    directories.className = 'sd-nav-heading';
    directories.textContent = 'Справочники';
    nav.setAttribute('aria-label','Разделы админ-панели');
    // Keep owner-only capability-probed links mounted while rebuilding the desktop rail.
    // They remain hidden until their existing same-origin scope checks succeed.
    const yandexNav=['yandex-nav-heading','vendor-review-nav','yandex-ratings-nav'].map(id=>$(id)).filter(Boolean);
    nav.replaceChildren(pages.users, pages.medbooks, pages.admins, ...yandexNav, directories, pages.restaurants, pages.positions, pages.citizenships, pages.audit);
    pages.citizenships.lastChild.textContent = 'Гражданство';
    pages.audit.classList.add('desktop-nav-secondary');
    const header = $('desktop-admin-header');
    header.hidden = false;
    const back = $('portal-admin-home');
    back.textContent = 'На портал';
    header.firstElementChild.append(back);
    document.querySelectorAll('.topbar-right').forEach(node => node.remove());
    const profile = $('admin-name').parentNode;
    const avatar = document.createElement('span');
    avatar.className = 'desktop-admin-profile-avatar';
    avatar.id = 'topbar-avatar';
    avatar.setAttribute('aria-hidden','true');
    profile.prepend(avatar);
}

function navigate(page, options) {
    if (isTerritoryAdmin() && !['users','restaurants'].includes(page)) return;
    if (!ME || !getToken() || (page === 'admins' && !isSuperAdmin()) || !Object.hasOwn(PAGE_LOADERS, page)) return;
    if (page === 'notificationPositions' && (!PORTAL_ADMIN || !isSuperAdmin())) return;
    if (page === 'stoplistsDraft' && (!PORTAL_ADMIN || !isSuperAdmin() || !$('nav-stoplists-draft'))) return;
    if (PORTAL_ADMIN) {
        if (!DESKTOP_ADMIN_PAGES.includes(page)) return;
        if (desktopPermissionDraft?.isSaving()) return;
        if (desktopPermissionDraft?.isDirty() && !window.confirm('Сбросить несохранённые изменения прав?')) return;
        desktopPermissionDraft = null;
    }
    document.querySelectorAll('.nav-item').forEach(item => {
        item.classList.toggle('nav-item--active', item.dataset.page === page);
        if (item.dataset.page === page) item.setAttribute('aria-current','page');
        else item.removeAttribute('aria-current');
    });
    $('page-title').textContent = PAGE_TITLES[page] || page;
    // Presentation hook for page-specific styling; routing and permissions stay unchanged.
    $('page-content').dataset.page = page;
    $('page-content').innerHTML = '<div class="loading">Загрузка...</div>';
    const loader = PAGE_LOADERS[page];
    if (loader) {
        loader(options).then(() => { if (!PORTAL_ADMIN && !isTerritoryAdmin()) return refreshCounters(); }).catch(e => {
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
    const initialRestaurantKey = typeof options?.restaurantKey === 'string' ? options.restaurantKey : '';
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
                    <input class="form-input" id="users-search" aria-label="Поиск сотрудников" placeholder="Поиск по ФИО, логину..." style="width:280px; border-radius:30px; padding:12px 20px;">
                    ${canCreate ? '<button class="btn btn--primary" onclick="openAddUser()">Добавить</button>' : ''}
                </div>
            </div>
            <div class="workspace-view-toolbar">
                <select class="form-select" id="users-position-filter" aria-label="Должность" disabled><option value="">Все должности</option></select>
                <select class="form-select" id="users-restaurant-filter" aria-label="Ресторан" disabled><option value="">Все рестораны</option></select>
                <button type="button" class="btn btn--sm btn--ghost" id="users-reset-filters" disabled>Сбросить фильтры</button>
                <span id="users-result-count" class="workspace-audit-count" role="status"></span>
                <details id="wk-users-columns"><summary>Столбцы</summary><div class="workspace-column-options">${[[0,'Логин'],[2,'Должность'],[3,'Ресторан'],[4,'Статус']].map(([i,label])=>`<label><input type="checkbox" data-wk-column="${i}"> ${label}</label>`).join('')}<button type="button" class="btn btn--sm btn--ghost" id="wk-users-columns-reset">Все столбцы</button></div></details>
            </div>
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
    let linkedRestaurantKey = initialRestaurantKey;
    let restaurantKey = initialRestaurantKey;
    let position = '';
    const positionFilter = $('users-position-filter');
    const restaurantFilter = $('users-restaurant-filter');
    const resetFilters = $('users-reset-filters');
    const resultCount = $('users-result-count');
    const searchInput = $('users-search');
    let timer = null;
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
    const updateReset = () => {
        resetFilters.disabled = !currentSearch && !position && !restaurantKey;
    };
    const reload = () => {
        clearTimeout(timer);
        updateReset();
        return loadUsersTable();
    };
    positionFilter.addEventListener('change', () => {
        position = positionFilter.value;
        reload();
    });
    restaurantFilter.addEventListener('change', () => {
        restaurantKey = restaurantFilter.value;
        linkedRestaurantKey = '';
        reload();
    });
    resetFilters.addEventListener('click', () => {
        position = restaurantKey = linkedRestaurantKey = currentSearch = '';
        positionFilter.value = restaurantFilter.value = searchInput.value = '';
        searchInput.focus();
        reload();
    });

    const tabs = [...$('page-content').querySelectorAll('[data-tab]')];
    tabs.forEach(btn => {
        btn.addEventListener('click', () => {
            tabs.forEach(b => b.classList.toggle('active', b === btn));
            currentTab = btn.dataset.tab;
            reload();
        });
    });

    searchInput.value = currentSearch;
    updateReset();
    searchInput.addEventListener('input', () => {
        currentSearch = searchInput.value;
        ++requestId;
        clearTimeout(timer);
        updateReset();
        timer = setTimeout(loadUsersTable, 250);
    });

    await loadUsersTable();

    async function loadUsersTable() {
        const ticket = ++requestId;
        if (!table.isConnected || getToken() !== sessionToken) return;
        try {
            const search = currentSearch.trim();
            const fired = currentTab === 'fired';
            // Build choices from the authorized list for this tab, not just the search hits.
            const allRows = cachedApi('/api/admin/users', { search: '', fired }, 5000);
            const [all, data] = await Promise.all([
                allRows,
                search ? cachedApi('/api/admin/users', { search, fired }, 5000) : allRows,
            ]);
            if (!table.isConnected || ticket !== requestId || getToken() !== sessionToken) return;

            const positions = new Map();
            const restaurants = new Map();
            for (const user of all.users || []) {
                if (user.position) positions.set(user.position, user.position);
                if (user.office_employee) {
                    restaurants.set(OFFICE_ASSIGNMENT, 'Офис');
                } else if (user.restaurant_key && user.restaurant_name) {
                    restaurants.set(user.restaurant_key, user.restaurant_name);
                }
            }
            if (linkedRestaurantKey && !restaurants.has(linkedRestaurantKey)) {
                restaurants.set(linkedRestaurantKey, restaurantName || linkedRestaurantKey);
            }
            function setChoices(select, choices, defaultLabel, selected) {
                const sorted = [...choices].sort((a, b) => a[1].localeCompare(b[1], 'ru'));
                select.replaceChildren(new Option(defaultLabel, ''),
                    ...sorted.map(([key, name]) => new Option(name, key)));
                select.value = choices.has(selected) ? selected : '';
                select.disabled = !choices.size;
                return select.value;
            }
            position = setChoices(positionFilter, positions, 'Все должности', position);
            restaurantKey = setChoices(restaurantFilter, restaurants, 'Все рестораны', restaurantKey);
            updateReset();

            const matchingFilters = user => (!position || user.position === position)
                && (!restaurantKey || (user.office_employee ? OFFICE_ASSIGNMENT : user.restaurant_key) === restaurantKey);
            const users = (data.users || []).filter(matchingFilters);
            resultCount.textContent = `Показано: ${users.length} из ${(all.users || []).length}`;
            const tbody = table;

            tbody.innerHTML = users.map((u, i) => {
                if (currentTab === 'fired') {
                    return `<tr>
                        <td>${u.login ? esc(u.login) : '<span class="tag">нет</span>'}</td>
                        <td><div class="name-cell"><div class="avatar" style="background:${getAvatarGradient(i)}">${esc((u.full_name||'?').charAt(0).toUpperCase())}</div><button type="button" class="workspace-record-link" data-user-card="${i}">${esc(u.full_name||'—')}</button></div></td>
                        <td>${esc(u.position||'—')}</td>
                        <td>${esc(employeeAssignmentLabel(u))}</td>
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
                    <td>${esc(employeeAssignmentLabel(u))}</td>
                    <td><span class="tag ${u.is_fired ? 'tag--amber' : 'tag--green'}">${u.is_fired ? 'Уволен' : 'Активен'}</span></td>
                    <td>
                        <div style="display:flex; gap:8px; white-space:nowrap;">
                            ${!u.is_fired && hasPerm('users_edit') && (!isTerritoryAdmin() || (!u.is_admin && !u.is_super_admin)) ? `<button class="btn btn--sm btn--outline" onclick="openEditUser(${u.user_id})">Изменить</button>` : ''}
                            ${!u.is_fired && !u.is_super_admin && hasPerm('users_fire') ? `<button class="btn btn--sm btn--outline-danger" onclick="fireUser(${u.user_id},'${esc(u.full_name||'')}')" ${u.is_admin && !isSuperAdmin() ? 'disabled' : ''}>Уволить</button>` : ''}
                        </div>
                    </td>
                </tr>`;
            }).join('') || `<tr><td colspan="6" style="text-align:center;color:var(--text-sec);padding:40px;">${search || position || restaurantKey ? 'По заданным условиям сотрудники не найдены' : 'Нет сотрудников'}</td></tr>`;
            syncColumns();
            tbody.querySelectorAll('[data-user-card]').forEach(button => button.addEventListener('click', () => {
                if (table.isConnected && getToken() === sessionToken) openWorkspaceUserCard(users[Number(button.dataset.userCard)]);
            }));
        } catch (e) {
            if (!table.isConnected || ticket !== requestId || getToken() !== sessionToken) return;
            resultCount.textContent = '';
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
    const canEdit = !isFired && hasPerm('users_edit') && (!isTerritoryAdmin() || (!user.is_admin && !user.is_super_admin));
    const status = isFired ? 'Уволен' : 'Активен';
    const canLinkMedbook = !isFired && ['ok','expiring','invalid'].includes(user.medbook_status);
    const payment = user.payment_type === 'fixed' ? 'Фиксированный оклад' : user.payment_type === 'hourly' ? 'Почасовая' : '—';
    openModal('Карточка сотрудника',
        `<div class="workspace-record-header"><div class="workspace-record-avatar">${esc((user.full_name || '?').charAt(0).toUpperCase())}</div><div><h3>${esc(user.full_name || '—')}</h3><p>${esc(user.position || 'Должность не указана')}</p></div><span class="tag ${isFired ? 'tag--amber' : 'tag--green'}">${status}</span></div>
        <h4 class="workspace-record-section">Основные сведения</h4>${workspaceCardFields([['Логин',user.login],['Табельный номер',user.personnel_number],['Должность',user.position],['Место работы',employeeAssignmentLabel(user)],['Тип оплаты',payment],['Дата трудоустройства',user.hire_date]])}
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

const OFFICE_ASSIGNMENT = '__wokker_employee_office__';
function canAssignOfficeEmployee() {
    return isSuperAdmin() || isHR() || !String(ME?.position || '').toLocaleLowerCase('ru').includes('территориальный');
}
function employeeOfficeOption(selected = false) {
    return canAssignOfficeEmployee() ? `<option value="${OFFICE_ASSIGNMENT}" ${selected ? 'selected' : ''}>Офис</option>` : '';
}
function employeeAssignmentLabel(user) {
    if (user.office_employee) return 'Офис';
    const extra=user.additional_restaurant_names||[];
    return extra.length ? 'Мобильный: '+[user.restaurant_name,...extra].filter(Boolean).join(', ') : (user.restaurant_name||'—');
}

function mobileAssignmentForm(prefix) {
    return `<div class="form-group mobile-assignment">
        <label class="mobile-assignment-toggle"><input type="checkbox" id="${prefix}-mobile"> Мобильный сотрудник</label>
        <fieldset id="${prefix}-mobile-locations" hidden>
            <legend>Дополнительные рестораны</legend>
            <p class="form-hint">Укажите основной ресторан выше. Здесь можно выбрать другие точки той же территории.</p>
            <div class="mobile-assignment-options" id="${prefix}-mobile-options"></div>
        </fieldset>
    </div>`;
}

function bindMobileAssignment(prefix, restaurants, user={}) {
    const main=$(prefix+'-restaurant'), toggle=$(prefix+'-mobile'), position=$(prefix+'-position');
    const box=$(prefix+'-mobile-locations'), options=$(prefix+'-mobile-options');
    const initial=user.additional_restaurant_keys||[];
    const chosen=new Set(initial);
    const original=main.value;
    toggle.checked=initial.length>0;
    const validRest = r => r && !['closed','temporarily_closed','temporary_closed'].includes(r.force_status);
    function paint(){
        const primary=restaurants.find(r=>r.key===main.value);
        const guest=position.value.trim().toLocaleLowerCase('ru')==='тайный гость';
        toggle.disabled=guest||main.value===OFFICE_ASSIGNMENT;
        if(toggle.disabled)toggle.checked=false;
        box.hidden=!toggle.checked;
        options.replaceChildren();
        const scope=primary?.territory_manager_id;
        const eligible=scope ? restaurants.filter(r=>validRest(primary)&&validRest(r)&&r.key!==primary.key
            && String(r.territory_manager_id)===String(scope)) : [];
        if(!eligible.length){
            options.textContent='Сначала выберите основной ресторан с другими открытыми точками на его территории.';
        }
        for(const r of eligible){
            const label=document.createElement('label'), check=document.createElement('input');
            check.type='checkbox';check.value=r.key;check.checked=chosen.has(r.key);
            check.addEventListener('change',()=>check.checked?chosen.add(r.key):chosen.delete(r.key));
            label.append(check,document.createTextNode(r.name));options.append(label);
        }
    }
    for(const input of [main,toggle,position])input.addEventListener('change',paint);
    paint();
    return () => {
        if(!toggle.checked)return initial.length?[]:undefined;
        const visible=[...options.querySelectorAll('input:checked')].map(e=>e.value);
        if(main.value===original && initial.length && initial.every(x=>chosen.has(x)) && [...chosen].every(x=>initial.includes(x)))
            return undefined;
        if(!visible.length)throw Error('Выберите хотя бы один дополнительный ресторан.');
        return visible;
    };
}

function employeeAssignmentError(error) {
    return ({
        invalid_mobile_restaurants:'Проверьте основной ресторан и список дополнительных точек.',
        mobile_restaurants_require_same_territory:'Все выбранные рестораны должны быть открыты и относиться к одной территории.',
    })[error.message] || error.message;
}

function showFirstLoginPassword(login, password) {
    openModal('Данные для первого входа', `
        <p>Передайте сотруднику лично. Пароль показан один раз и действует 72 часа.</p>
        <p>Логин: <strong id="first-login-new-user"></strong></p>
        <p>Временный пароль: <code id="first-login-new-password"></code></p>
        <p>Сотрудник создаст свой пароль на <a href="/first-login">странице первого входа</a>.</p>
    `, '<button class="btn btn--primary" type="button" id="first-login-done">Готово</button>');
    $('first-login-new-user').textContent=login||'';
    $('first-login-new-password').textContent=password;
    $('first-login-done').addEventListener('click',closeModal);
}

async function openAddUser() {
    if (!hasPerm('users_create')) return;
    const token=getToken(), revision=workspaceFormRevision;
    let restaurants, positions, citizens, firstLoginEnabled=false;
    try {
        const [r,p,c,first] = await Promise.all([
            api('/api/admin/restaurants', {}), api('/api/admin/positions', {}), api('/api/admin/citizenships', {}),
            api('/api/admin/user/first-login-mode', {}).catch(()=>null)
        ]);
        firstLoginEnabled=first?.enabled===true;
        restaurants=(r.restaurants||[]).filter(r=>r.force_status!=='closed'&&String(r.key||'').trim().toLowerCase()!=='office'&&String(r.name||'').trim().toLocaleLowerCase('ru')!=='офис');
        positions=(p.positions||[]).filter(x=>!x.is_archived);
        citizens=c.citizenships||[];
    } catch (e) {
        if(token===getToken()&&revision===workspaceFormRevision&&!['unauthorized','fired'].includes(e.message))
            toast('Не удалось загрузить справочники. Откройте форму ещё раз.', 'error');
        return;
    }
    if(token!==getToken()||revision!==workspaceFormRevision||!hasPerm('users_create')||$('page-content').dataset.page!=='users')return;

    openModal('Добавить сотрудника', `
        <form id="user-create-form" class="user-create-form" novalidate>
            <p class="user-create-intro">Заполните карточку. Поля со звёздочкой обязательны.</p>
            <div class="user-create-grid">
                <section class="user-create-section" aria-labelledby="user-create-personal">
                    <h4 id="user-create-personal"><span aria-hidden="true">01</span> Личные данные</h4>
                    <div class="form-group"><label for="user-full-name">ФИО <span class="user-create-required" aria-hidden="true">*</span></label><input class="form-input" id="user-full-name" placeholder="Иванов Иван Иванович" autocomplete="off" required aria-describedby="user-full-name-error"><small id="user-full-name-error" class="user-create-field-error" hidden>Введите ФИО сотрудника</small></div>
                    <div class="user-create-pair">
                        <div class="form-group"><label for="user-phone">Телефон</label><input class="form-input" id="user-phone" type="tel" autocomplete="off" placeholder="+7"></div>
                        <div class="form-group"><label for="user-birth">Дата рождения</label><input class="form-input" id="user-birth" autocomplete="off" placeholder="ДД.ММ.ГГГГ"></div>
                    </div>
                    <div class="form-group"><label for="user-citizen">Гражданство</label><select class="form-select" id="user-citizen">${citizens.map(c=>`<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('')}</select></div>
                </section>
                <section class="user-create-section" aria-labelledby="user-create-work">
                    <h4 id="user-create-work"><span aria-hidden="true">02</span> Работа</h4>
                    <div class="user-create-pair">
                        <div class="form-group"><label for="user-position">Должность</label><select class="form-select" id="user-position">${positions.map(p=>`<option value="${esc(p.name)}">${esc(p.name)}</option>`).join('')}</select></div>
                        <div class="form-group"><label for="user-restaurant">Место работы (ресторан или офис)</label><select class="form-select" id="user-restaurant"><option value="">Не выбрано</option>${employeeOfficeOption()}${restaurants.map(r=>`<option value="${esc(r.key)}">${esc(r.name)}</option>`).join('')}</select></div>
                        <div class="form-group"><label for="user-hire">Дата трудоустройства</label><input class="form-input" id="user-hire" type="date"></div>
                        <div class="form-group"><label for="user-persnum">Табельный номер</label><input class="form-input" id="user-persnum" autocomplete="off" placeholder="Например: 1024"></div>
                    </div>
                    ${mobileAssignmentForm('user')}
                    <div class="form-group"><label for="user-payment">Тип оплаты</label><select class="form-select" id="user-payment"><option value="hourly">Почасовая</option><option value="fixed">Фиксированный оклад</option></select></div>
                </section>
            </div>
            <section class="user-create-section user-create-access" aria-labelledby="user-create-access">
                <div><h4 id="user-create-access"><span aria-hidden="true">03</span> Вход в систему</h4>
                <p class="form-hint">Права к платформам настраиваются отдельно.</p></div>
                ${firstLoginEnabled ? '<p class="form-hint">Wokker создаст индивидуальный временный пароль. Сотрудник сменит его при первом входе.</p>' : ''}
                <div class="form-group" id="user-password-group"><label for="user-password">Пароль <span class="user-create-required" aria-hidden="true">*</span></label><input class="form-input" id="user-password" type="password" autocomplete="new-password" required aria-describedby="user-password-error"><small id="user-password-error" class="user-create-field-error" hidden>Задайте пароль сотрудника</small></div>
                <p id="user-guest-info" class="user-create-notice" hidden>Тайный гость получит доступ только к WOKKER CONTROL. Административные права не выдаются.</p>
            </section>
            <p class="user-create-error" id="user-error" role="alert"></p>
        </form>
    `, `<p class="user-create-ready" id="user-create-ready" role="status" hidden>✓ Обязательные поля заполнены</p><button class="btn btn--ghost" type="button" id="user-create-cancel">Отмена</button><button class="btn btn--primary" type="submit" form="user-create-form" id="user-save">Создать сотрудника</button>`, {wide:true});
    $('modal-box').classList.add('user-create-modal');
    const getMobile=bindMobileAssignment('user',restaurants);
    const form=$('user-create-form'), save=$('user-save'), errEl=$('user-error'), fullName=$('user-full-name'), password=$('user-password');
    const ready=$('user-create-ready');
    const useTemporary=()=>firstLoginEnabled;
    const refreshReady=()=>{ready.hidden=!(fullName.value.trim()&&(useTemporary()||password.value));};
    const guestInfo=()=>{
        const guest=$('user-position').value.trim().toLocaleLowerCase('ru')==='тайный гость';
        $('user-guest-info').hidden=!guest;
        const temporary=useTemporary();
        $('user-password-group').hidden=temporary;
        password.required=!temporary;
        password.disabled=temporary;
        if(temporary){password.value='';setFieldError(password,false);}
        refreshReady();
    };
    $('user-position').addEventListener('change',guestInfo);
    guestInfo();
    $('user-create-cancel').addEventListener('click',closeModal);
    function setFieldError(field, invalid){
        field.setAttribute('aria-invalid',String(invalid));
        $(field.id+'-error').hidden=!invalid;
    }
    for(const field of [fullName,password])field.addEventListener('input',()=>{
        if(field.value.trim()&&field.getAttribute('aria-invalid')==='true')setFieldError(field,false);
    });
    form.addEventListener('input',refreshReady);
    const isCurrent=()=>form.isConnected&&$('modal-overlay').classList.contains('show')&&getToken()===token;
    fullName.focus();
    form.addEventListener('submit',async event=>{
        event.preventDefault();
        if(save.disabled||!isCurrent())return;
        errEl.textContent='';
        const fn=fullName.value.trim(),temporary=useTemporary(),pw=temporary?'':password.value;
        setFieldError(fullName,!fn);setFieldError(password,!temporary&&!pw);
        if(!fn||(!temporary&&!pw)){(!fn?fullName:password).focus();return;}
        const reset=beginAdminSave(save, 'Создаю…');
        if(!reset)return;
        form.setAttribute('aria-busy','true');
        try {
            const result=await api('/api/admin/user/create', {
                full_name: fn, ...(temporary ? {first_login:true} : {password:pw}), phone: $('user-phone').value.trim(),
                birth_date: $('user-birth').value.trim(), position: $('user-position').value,
                restaurant_key: $('user-restaurant').value === OFFICE_ASSIGNMENT ? '' : $('user-restaurant').value,
                ...($('user-restaurant').value === OFFICE_ASSIGNMENT ? {office_employee: true} : {}),
                additional_restaurant_keys:getMobile(),
                citizenship_id: $('user-citizen').value,
                hire_date: $('user-hire').value, personnel_number: $('user-persnum').value.trim(),
                payment_type: $('user-payment').value
            });
            if(token!==getToken())return;
            clearCache();
            toast('Сотрудник создан', 'success');
            if(isCurrent()) {
                password.value='';
                if(temporary&&typeof result?.first_login?.temporary_password==='string'){
                    showFirstLoginPassword(result.user?.login,result.first_login.temporary_password);
                } else closeModal();
            }
            if($('page-content').dataset.page==='users')loadUsers();
        } catch (e) { if(isCurrent())errEl.textContent='Ошибка: '+employeeAssignmentError(e); }
        finally { form.removeAttribute('aria-busy');reset(); }
    });
}

// Dedicated action: never include this grant in the employee/profile save.
function bindMobileMedbookGrant(uid, isCurrent) {
    const group=$('ed-mobile-medbook-grant'), button=$('ed-medbook-grant-button');
    if (!group || !button) return;
    const label=$('ed-medbook-grant-state'), note=$('ed-medbook-grant-note');
    const position=$('ed-position'), admin=$('ed-isadmin');
    let state=null, busy=false;
    const eligibleInForm=()=>position.value.trim().replace(/\s+/g,' ').toLocaleLowerCase('ru')==='специалист по стандартам'
        && Boolean(admin?.checked) === (state?.admin_flagged === true);
    const paint=()=>{
        if (!isCurrent() || !group.isConnected) return;
        group.hidden=!state || !eligibleInForm();
        if (!state) return;
        label.textContent=state.enabled?'Мобильные «Медкнижки»: доступ выдан':'Мобильные «Медкнижки»: доступ не выдан';
        button.textContent=state.enabled?'Отозвать доступ':'Выдать доступ';
        button.disabled=busy;
        group.setAttribute('aria-busy',String(busy));
    };
    const read=async()=>{
        try {
            state=await api('/api/admin/mobile-medbook-grant/read',{user_id:uid});
        } catch (_) { state=null; }
        paint();
    };
    position.addEventListener('change',paint);
    admin?.addEventListener('change',paint);
    button.addEventListener('click',async()=>{
        if (!state || busy || !isCurrent() || !eligibleInForm()) return;
        busy=true;
        const enabled=!state.enabled;
        note.textContent='';paint();
        try {
            state=await api('/api/admin/mobile-medbook-grant/save',{
                user_id:uid,enabled,revision:state.revision,
            });
            if (isCurrent()) note.textContent=enabled?'Доступ выдан.':'Доступ отозван.';
        } catch (e) {
            if (isCurrent()) {
                if (e.message==='medbook_grant_reload_required') {
                    await read();
                    if (isCurrent()) note.textContent='Доступ уже изменился. Проверьте текущее состояние.';
                } else {
                    note.textContent='Изменить доступ не удалось. Откройте карточку заново.';
                    await read();
                }
            }
        } finally { busy=false;paint(); }
    });
    read();
}

// The server capability and reset endpoint remain the only authorization sources.
// This set is session-local: an ambiguous response must not be blindly retried.
let employeePasswordResetDialog = null;
const uncertainEmployeePasswordResets = new Set();

function closeEmployeePasswordResetDialog() {
    const active=employeePasswordResetDialog;
    if (!active) return;
    employeePasswordResetDialog=null;
    active.clearSecret();
    active.dialog.close();
    active.dialog.remove();
}

function bindEmployeePasswordReset(uid, user, resetButton, saveButton, isCurrent) {
    const status=$('ed-password-reset-status');
    const changed='При следующем входе сотрудник задаст новый пароль.';
    const uncertain='Результат сброса не подтверждён. Проверьте историю действий; не повторяйте сброс.';
    if(uncertainEmployeePasswordResets.has(uid)){
        status.textContent=uncertain;
        resetButton.disabled=true;
        return;
    }
    resetButton.addEventListener('click',()=>{
        if(!isCurrent() || resetButton.disabled || saveButton.disabled || employeePasswordResetDialog) return;
        const dialog=document.createElement('dialog');
        dialog.className='employee-reset-dialog';
        dialog.setAttribute('aria-labelledby','employee-reset-title');
        const lock='<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/></svg>';
        const title='<span class="employee-reset-icon">'+lock+'</span><h2 id="employee-reset-title">Сбросить пароль?</h2>';
        dialog.innerHTML=title+'<p class="employee-reset-subject"></p><ul><li>Текущий пароль перестанет действовать.</li><li>Все активные сеансы сотрудника завершатся.</li><li>Будет создан временный пароль на 72 часа.</li></ul><div class="employee-reset-note">При следующем входе сотрудник задаст новый пароль. Логин и права доступа не изменятся.</div><div class="employee-reset-buttons"><button type="button" class="employee-reset-secondary" id="employee-reset-cancel">Отмена</button><button type="button" class="employee-reset-primary" id="employee-reset-confirm">Сбросить пароль</button></div>';
        dialog.querySelector('.employee-reset-subject').textContent=user.full_name||user.login||'Сотрудник';
        let pending=false;
        const active={dialog,clearSecret:()=>{}};
        employeePasswordResetDialog=active;
        const current=()=>employeePasswordResetDialog===active && isCurrent();
        const finish=()=>{if(employeePasswordResetDialog===active)closeEmployeePasswordResetDialog();if(isCurrent())resetButton.focus();};
        dialog.addEventListener('cancel',e=>{e.preventDefault();if(!pending)finish();});
        dialog.querySelector('#employee-reset-cancel').addEventListener('click',finish);
        dialog.querySelector('#employee-reset-confirm').addEventListener('click',async()=>{
            if(pending || !current() || resetButton.disabled || saveButton.disabled) return;
            pending=true;
            resetButton.disabled=true;
            saveButton.disabled=true;
            // Do not retry after an ambiguous response; a write might have succeeded.
            uncertainEmployeePasswordResets.add(uid);
            dialog.querySelector('#employee-reset-cancel').disabled=true;
            const confirmButton=dialog.querySelector('#employee-reset-confirm');
            confirmButton.disabled=true;
            confirmButton.textContent='Сбрасываем…';
            try {
                const r=await api('/api/admin/user/password-reset',{user_id:uid});
                if(!current())return;
                if(r?.ok!==true || r.login!==user.login || typeof r.first_login?.temporary_password!=='string' || !r.first_login.temporary_password || r.first_login.hours!==72)throw Error('reset_outcome_unknown');
                status.textContent=changed;
                status.classList.add('employee-reset-status-success');
                dialog.innerHTML='<span class="employee-reset-icon employee-reset-success-icon" aria-hidden="true">✓</span><h2 id="employee-reset-title">Пароль сброшен</h2><p class="employee-reset-success-note">'+changed+'</p><p>Передайте данные лично. Временный пароль показывается только один раз и действует 72 часа.</p><div class="employee-reset-secret"><span>Логин</span><strong id="first-login-new-user"></strong></div><div class="employee-reset-secret employee-reset-secret-password"><label for="employee-reset-password">Временный пароль</label><input id="employee-reset-password" type="password" readonly autocomplete="off" spellcheck="false"><button type="button" class="employee-reset-reveal" id="employee-reset-reveal" aria-pressed="false">Показать</button></div><div class="employee-reset-buttons"><button class="employee-reset-primary" type="button" id="employee-reset-done">Готово</button></div>';
                dialog.querySelector('#first-login-new-user').textContent=r.login;
                const field=dialog.querySelector('#employee-reset-password');
                const reveal=dialog.querySelector('#employee-reset-reveal');
                field.value=r.first_login.temporary_password;
                active.clearSecret=()=>{field.value='';field.type='password';};
                reveal.addEventListener('click',()=>{
                    if(!current())return;
                    const shown=field.type==='password';
                    field.type=shown?'text':'password';
                    reveal.textContent=shown?'Скрыть':'Показать';
                    reveal.setAttribute('aria-pressed',String(shown));
                });
                dialog.querySelector('#employee-reset-done').addEventListener('click',finish);
                dialog.querySelector('#employee-reset-done').focus();
                uncertainEmployeePasswordResets.delete(uid);
            } catch (_) {
                if(!current())return;
                active.clearSecret();
                status.classList.remove('employee-reset-status-success');
                status.textContent=uncertain;
                dialog.innerHTML='<span class="employee-reset-icon" aria-hidden="true">!</span><h2 id="employee-reset-title">Результат не подтверждён</h2><p>'+uncertain+'</p><div class="employee-reset-buttons"><button class="employee-reset-secondary" type="button" id="employee-reset-done">Закрыть</button></div>';
                dialog.querySelector('#employee-reset-done').addEventListener('click',finish);
                dialog.querySelector('#employee-reset-done').focus();
            } finally {
                pending=false;
                if(isCurrent())saveButton.disabled=false;
            }
        });
        document.body.append(dialog);
        dialog.showModal();
        dialog.querySelector('#employee-reset-cancel').focus();
    });
}

async function openEditUser(uid) {
    let user, restaurants, positions, citizens, passwordReset=false, legacyPasswordEdit=false;
    const requestToken=getToken(), requestRevision=workspaceFormRevision;
    try {
        const uData = await api('/api/admin/user/get', { user_id: uid });
        user = uData.user;
        passwordReset = uData.password_reset_enabled === true && !isTerritoryAdmin();
        legacyPasswordEdit = uData.legacy_password_edit_allowed === true;
        const r = await api('/api/admin/restaurants', {}); restaurants = (r.restaurants || []).filter(r => r.force_status !== 'closed' && String(r.key || '').trim().toLowerCase() !== 'office' && String(r.name || '').trim().toLocaleLowerCase('ru') !== 'офис');
        const p = await api('/api/admin/positions', {}); positions = p.positions || [];
        const c = await api('/api/admin/citizenships', {}); citizens = c.citizenships || [];
    } catch (e) { toast('Ошибка: ' + e.message, 'error'); return; }

    if (!requestToken || requestToken !== getToken() || requestRevision !== workspaceFormRevision) return;
    openModal('Редактировать: ' + (user.full_name||''), `
        <div class="form-group"><label>Логин</label><input class="form-input" value="${esc(user.login||'')}" readonly></div>
        <div class="form-group"><label>ФИО</label><input class="form-input" id="ed-full-name" value="${esc(user.full_name||'')}"></div>
        ${passwordReset ? '<div class="form-group"><label>Вход в Wokker</label><div class="employee-reset-card"><span class="employee-reset-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/></svg></span><div class="employee-reset-info"><strong>Пароль сотрудника</strong><small id="ed-password-reset-status" role="status">Управление доступом к аккаунту</small></div><button class="employee-reset-action" type="button" id="ed-password-reset">Сбросить пароль</button></div></div>' : legacyPasswordEdit
            ? '<div class="form-group"><label>Новый пароль (оставьте пустым, если не нужно менять)</label><input class="form-input" id="ed-password" type="password"></div>'
            : '<div class="form-group"><label>Вход в Wokker</label><small id="ed-password-unavailable">' + (isSuperAdmin() ? 'Изменение пароля недоступно для этого сотрудника.' : 'Для изменения пароля обратитесь к суперадминистратору.') + '</small></div>'}
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Телефон</label><input class="form-input" id="ed-phone" value="${esc(user.phone||'')}"></div>
            <div class="form-group"><label>Дата рождения</label><input class="form-input" id="ed-birth" value="${esc(user.birth_date||'')}"></div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Должность</label><select class="form-select" id="ed-position">${positions.filter(p=>!p.is_archived).map(p=>`<option value="${esc(p.name)}" ${p.name===user.position?'selected':''}>${esc(p.name)}</option>`).join('')}</select></div>
            <div class="form-group"><label for="ed-restaurant">Место работы (ресторан или офис)</label><select class="form-select" id="ed-restaurant"><option value="" ${!user.office_employee && !restaurants.some(r=>r.key===user.restaurant_key)?'selected':''}>${!user.office_employee && user.restaurant_key && !restaurants.some(r=>r.key===user.restaurant_key)?'Текущее назначение (недоступно)':'Не выбрано'}</option>${employeeOfficeOption(user.office_employee)}${restaurants.map(r=>`<option value="${esc(r.key)}" ${!user.office_employee && r.key===user.restaurant_key?'selected':''}>${esc(r.name)}</option>`).join('')}</select></div>
        </div>
        ${mobileAssignmentForm('ed')}
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Гражданство</label><select class="form-select" id="ed-citizen">${citizens.map(c=>`<option value="${c.id}" ${c.id===user.citizenship_id?'selected':''}>${esc(c.name)}</option>`).join('')}</select></div>
            <div class="form-group"><label>Дата трудоустройства</label><input class="form-input" id="ed-hire" type="date" value="${esc(user.hire_date||'')}"></div>
        </div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Табельный номер</label><input class="form-input" id="ed-persnum" value="${esc(user.personnel_number||'')}"></div>
            <div class="form-group"><label>Тип оплаты</label><select class="form-select" id="ed-payment"><option value="hourly" ${user.payment_type==='hourly'?'selected':''}>Почасовая</option><option value="fixed" ${user.payment_type==='fixed'?'selected':''}>Фиксированный оклад</option></select></div>
        </div>
        ${isSuperAdmin() && !user.is_super_admin ? `<div class="form-group"><label style="display:flex;align-items:center;gap:8px;"><input type="checkbox" id="ed-isadmin" ${user.is_admin?'checked':''}> Права администратора</label><p class="form-hint">Для руководителя проекта и HR включает рабочие права по всей сети. Для остальных вход в платформы назначается отдельно в разделе «Администраторы».</p></div>` : ''}
        ${(isSuperAdmin() || isHR()) && !user.is_super_admin && !user.is_fired ? `<div class="form-group" id="ed-guest-control-group" hidden><label style="display:flex;align-items:center;gap:8px;"><input type="checkbox" id="ed-guest-control" ${user.permissions?.control_access===true?'checked':''}> Доступ к WOKKER CONTROL</label><p class="form-hint">Разрешает вход тайному гостю и назначение проверок. Не выдаёт права администратора.</p></div>` : ''}
        ${PORTAL_ADMIN && isSuperAdmin() && !user.is_super_admin && !user.is_fired
          && String(user.position||'').trim().replace(/\s+/g,' ').toLocaleLowerCase('ru')==='специалист по стандартам' ? `
        <section class="form-group" id="ed-mobile-medbook-grant" aria-labelledby="ed-medbook-grant-state" hidden>
            <p id="ed-medbook-grant-state"><strong>Мобильные «Медкнижки»</strong></p>
            <p class="form-hint">Только просмотр и внесение дат по сети. Без сканов и доступа в админ-панель.</p>
            <button type="button" class="btn btn--sm btn--ghost" id="ed-medbook-grant-button" disabled>Управление доступом</button>
            <p class="form-hint" id="ed-medbook-grant-note" role="status"></p>
        </section>` : ''}
        <div class="form-hint" id="ed-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="ed-save">Сохранить</button>`);

    const getMobile=bindMobileAssignment('ed',restaurants,user);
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
    const editSave=$('ed-save'), editToken=getToken(), editRevision=workspaceFormRevision;
    const editIsCurrent=()=>editSave.isConnected&&editToken===getToken()&&editRevision===workspaceFormRevision;
    bindMobileMedbookGrant(uid,editIsCurrent);
    const resetPassword=$('ed-password-reset');
    if(resetPassword) bindEmployeePasswordReset(Number(uid), user, resetPassword, editSave, editIsCurrent);
    editSave.addEventListener('click', async () => {
        if(!editIsCurrent()||editSave.disabled)return;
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
        if (selectedRestaurant === OFFICE_ASSIGNMENT) {
            if (!user.office_employee) {
                updates.restaurant_key = '';
                updates.office_employee = true;
            }
        } else if (user.office_employee && canAssignOfficeEmployee()) {
            updates.restaurant_key = selectedRestaurant;
            updates.office_employee = false;
        } else if (selectedRestaurant !== originalRestaurant && (selectedRestaurant || restaurants.some(r=>r.key===originalRestaurant))) {
            updates.restaurant_key = selectedRestaurant;
        }
        const pw = $('ed-password')?.value; if (pw) updates.password = pw;
        if (isSuperAdmin() && !user.is_super_admin && $('ed-isadmin').checked!==!!user.is_admin) updates.is_admin = $('ed-isadmin').checked;
        if (guestSelected() && $('ed-guest-control')) updates.guest_control_access = $('ed-guest-control').checked;
        const reset=beginAdminSave(editSave);
        if(!reset)return;
        try {
            updates.additional_restaurant_keys=getMobile();
            await api('/api/admin/user/update', { user_id: uid, updates });
            if(editToken!==getToken())return;
            clearCache();
            toast('Сохранено', 'success');
            if(editIsCurrent())closeModal();
            if($('page-content').dataset.page==='users')loadUsers();
        } catch (e) { if(editIsCurrent())errEl.textContent = 'Ошибка: ' + employeeAssignmentError(e); }
        finally { reset(); }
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
                <div class="workspace-doc-header"><div><h3>Контроль медицинских книжек</h3><p>Статусы рассчитаны сервером. В выборке — доступные вам сотрудники.</p></div><button type="button" class="btn btn--outline" id="med-refresh">Обновить</button></div><p id="med-refresh-status" role="status" class="workspace-batch-status"></p>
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
            const refresh=$('med-refresh');
            refresh.addEventListener('click',async()=>{
                if(refresh.disabled||!body.isConnected||token!==getToken())return;
                const tabs=root.querySelector('.subtabs');
                const sections=[tabs,root.querySelector('.workspace-doc-stats'),root.querySelector('.workspace-doc-toolbar'),body.closest('.table-wrap')].filter(Boolean);
                refresh.disabled=true;sections.forEach(section=>{section.inert=true;});
                $('med-refresh-status').textContent='Обновляем список · показаны предыдущие данные';
                try{
                    const fresh=await api('/api/admin/medbooks',{});
                    if(!body.isConnected||token!==getToken())return;
                    data=fresh;
                    // A removed restaurant must never remain as a hidden, misleading filter.
                    if(restaurantFilter&&!fresh.users?.some(u=>u.restaurant_name===restaurantFilter))restaurantFilter='';
                    tabs.inert=false;
                    renderMedContent(data);
                    $('med-refresh-status').textContent='Список обновлён';
                    $('med-refresh').focus();
                }catch(e){
                    if(body.isConnected&&token===getToken()){
                        // Fail closed on any unverifiable refresh of personal data.
                        root.replaceChildren();
                        const error=document.createElement('div');error.className='empty';
                        error.textContent=e.message==='forbidden'?'Нет доступа к медицинским книжкам':'Не удалось обновить медицинские книжки';
                        const retry=document.createElement('button');retry.type='button';retry.className='btn btn--outline';retry.textContent='Повторить';
                        retry.addEventListener('click',()=>navigate('medbooks',{userId:selectedUid,status:statusFilter}));
                        root.append(error,retry);
                    }
                }
            });
            renderRows();
        } else {
            const typeMap = { doctors: 'doctor', tests: 'test', vaccines: 'vaccine' };
            const typeLabel = { doctors: 'Врач', tests: 'Анализ', vaccines: 'Вакцина' };
            const list = d[_medTab] || [];
            const canManage = hasPerm('medbook_edit') || hasPerm({doctors:'medbook_doctors_manage',tests:'medbook_tests_manage',vaccines:'medbook_vaccines_manage'}[_medTab]);
            const type = typeMap[_medTab];
            $('med-content').innerHTML = `
                <div style="margin-bottom:16px;">
                    ${canManage ? `<button type="button" class="btn btn--primary" id="med-dir-add">Добавить ${typeLabel[_medTab].toLowerCase()}</button>` : ''}
                </div>
                <div class="table-wrap">
                    <table class="t"><thead><tr><th>Название</th><th>Срок действия</th><th>Обязательность</th><th>Действия</th></tr></thead>
                    <tbody>${list.map((item, index) => `<tr>
                        <td style="font-weight:600;">${esc(item.name)}</td><td>${type === 'test' && item.validity_months === null ? 'Без срока' : esc(item.validity_months ? item.validity_months + ' мес.' : '—')}</td>
                        <td>${type === 'test'
                            ? esc(item.requirement_scope === 'selected' ? `По гражданству (${item.citizenship_ids?.length || 0})`
                                : item.requirement_scope === 'optional' ? 'Нет' : 'Для всех')
                            : item.required ? '<span class="tag tag--green">Да</span>' : '<span class="tag tag--amber">Нет</span>'}</td>
                        <td>
                            <div style="display:flex; gap:8px; white-space:nowrap;">
                                ${canManage ? `<button type="button" class="btn btn--sm btn--outline" data-med-dir-edit="${index}">Изменить</button>
                                <button class="btn btn--sm btn--outline-danger" onclick="deleteMedDirItem('${type}',${item.id})">Удалить</button>` : ''}
                            </div>
                        </td>
                    </tr>`).join('') || '<tr><td colspan="4" style="text-align:center;padding:40px;">Пусто</td></tr>'}</tbody></table></div>`;
            $('med-dir-add')?.addEventListener('click', () => openMedReference(type));
            $('med-content').querySelectorAll('[data-med-dir-edit]').forEach(button => {
                button.addEventListener('click', () => openMedReference(type, list[Number(button.dataset.medDirEdit)]));
            });
        }
    }
}

async function openEditMedbook(uid) {
    if (!hasPerm('medbook_edit')) { toast('Нет права', 'error'); return; }
    const token=getToken(), revision=workspaceFormRevision, page=$('page-content').dataset.page;
    let user, medbook, medbookRevision, doctors = [], tests = [], vaccines = [];
    try {
        const d = await api('/api/admin/medbook/get', { user_id: uid });
        user = d.user; medbook = d.medbook || {}; medbookRevision = d.revision; doctors = d.doctors || []; tests = d.tests || []; vaccines = d.vaccines || [];
    } catch (e) {
        if(token===getToken()&&revision===workspaceFormRevision)toast('Ошибка: ' + e.message, 'error');
        return;
    }
    if(token!==getToken()||revision!==workspaceFormRevision||!hasPerm('medbook_edit')||$('page-content').dataset.page!==page)return;

    const renderSection = (list, source) => list.map(item => {
        const dateStr = (medbook[source] && medbook[source][item.id]) || '';
        const isTest = source === 'tests';
        const hints = {expired:'Просрочен', expiring:'Скоро истекает', invalid_date:'Некорректная дата'};
        const status = isTest && (item.status === 'missing'
            ? (item.required ? 'Обязательный анализ не внесён' : 'Не обязателен')
            : hints[item.status]);
        const labelId = `med-date-${source}-${Number(item.id)}`;
        return `<div class="form-group"><label for="${labelId}">${esc(item.name)}${item.required ? ' *' : ''}</label>
            <input id="${labelId}" class="form-input med-date" data-src="${source}" data-id="${Number(item.id)}" value="${esc(dateStr)}" placeholder="ДД.ММ.ГГГГ">
            ${isTest && item.validity_months === null ? '<div class="form-hint">Без срока действия</div>' : ''}
            ${status ? `<div class="form-hint med-status ${item.required ? 'error' : ''}">${status}</div>` : ''}
            <small class="form-hint admin-med-unsaved" hidden>Изменено, ещё не сохранено</small></div>`;
    }).join('');

    const section=(title, list, source)=>`<section class="admin-med-section" aria-labelledby="admin-med-${source}">
        <h4 id="admin-med-${source}">${title}</h4>
        ${renderSection(list, source)||'<p class="form-hint">Нет записей в справочнике</p>'}
    </section>`;
    openModal('Медкнижка: ' + (user.full_name||''), `
        <div class="admin-med-caption">${esc(user.position||'Медицинские записи сотрудника')} · Формат даты: ДД.ММ.ГГГГ</div>
        <div class="admin-med-grid" id="admin-med-edit">
            ${section('Врачи',doctors,'doctors')}
            ${section('Анализы',tests,'tests')}
            ${section('Прививки',vaccines,'vaccines')}
        </div>
        <p class="form-hint error" id="med-error" role="alert"></p>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="med-save">Сохранить</button>`, {wide:true});
    $('modal-box').classList.add('admin-med-modal');
    const save=$('med-save'), fields=$('admin-med-edit'), editRevision=workspaceFormRevision;
    const isCurrent=()=>save.isConnected&&editRevision===workspaceFormRevision&&token===getToken();
    fields.querySelectorAll('.med-date').forEach(input=>{
        const group=input.closest('.form-group'), previous=group.querySelector('.med-status');
        const unsaved=group.querySelector('.admin-med-unsaved'), original=input.value.trim();
        input.addEventListener('input',()=>{
            const changed=input.value.trim()!==original;
            if(previous)previous.hidden=changed;
            unsaved.hidden=!changed;
        });
    });
    fields.querySelector('.med-date')?.focus({preventScroll:true});
    save.addEventListener('click', async () => {
        if(!isCurrent()||save.disabled)return;
        const errEl = $('med-error'); errEl.textContent = '';
        // Retain keys that are not editable in this form, e.g. retired items.
        const mb = { ...medbook };
        for (const section of ['doctors','tests','vaccines']) mb[section] = {...mb[section]};
        fields.querySelectorAll('.med-date').forEach(inp => {
            const src = inp.dataset.src, id = inp.dataset.id, val = inp.value.trim();
            if (val) mb[src][id] = val; else delete mb[src][id];
        });
        const reset=beginAdminSave(save);
        if(!reset)return;
        try {
            await api('/api/admin/medbook/save', { user_id: uid, medbook: mb, revision: medbookRevision });
            if(token!==getToken())return;
            clearCache();
            toast('Медкнижка сохранена', 'success');
            if(isCurrent())closeModal();
            if($('page-content').dataset.page==='medbooks')loadMedbooks();
        } catch (e) {
            if(isCurrent())errEl.textContent = e.message === 'medbook_reload_required'
                ? 'Запись изменилась. Закройте и откройте карточку заново. Ваши правки не сохранены.'
                : 'Ошибка: ' + e.message;
        }
        finally { reset(); }
    });
}

async function openMedReference(type, item = null) {
    const labels = { doctor:['Добавить врача','Редактировать врача'], test:['Добавить анализ','Редактировать анализ'], vaccine:['Добавить вакцину','Редактировать вакцину'] };
    const isTest = type === 'test';
    const root = $('med-content');
    const token = getToken();
    let citizenships = [];
    if (isTest) {
        try {
            citizenships = (await api('/api/admin/citizenships', {})).citizenships || [];
        } catch (e) {
            if (root?.isConnected && token === getToken()) toast('Не удалось загрузить список гражданств', 'error');
            return;
        }
        if (!root?.isConnected || token !== getToken() || _medTab !== 'tests') return;
    }
    const withoutExpiry = isTest && item?.validity_months === null;
    const scope = item?.requirement_scope === 'legacy' ? 'all' : (item?.requirement_scope || 'all');
    const selectedIds = new Set(item?.citizenship_ids || []);
    openModal(labels[type][item ? 1 : 0], `
        <div class="form-group"><label for="med-dir-name">Название</label><input class="form-input" id="med-dir-name" value="${esc(item?.name || '')}" maxlength="100"></div>
        <div class="form-group"><label for="med-dir-months">Срок действия (месяцев)</label><input class="form-input" id="med-dir-months" type="number" value="${esc(item?.validity_months ?? (withoutExpiry ? '' : 12))}" min="1" max="120" ${withoutExpiry ? 'disabled' : ''}></div>
        ${isTest ? `
            <div class="form-group"><label><input type="checkbox" id="med-dir-no-expiry" ${withoutExpiry ? 'checked' : ''}> Без срока действия</label></div>
            <div class="form-group"><label for="med-dir-scope">Кому обязателен</label>
                <select class="form-select" id="med-dir-scope">
                    ${[['all','Всем сотрудникам'],['selected','Только выбранным гражданствам'],['optional','Никому (необязательный)']].map(([value,label]) =>
                        `<option value="${value}" ${scope === value ? 'selected' : ''}>${label}</option>`).join('')}
                </select>
            </div>
            <fieldset id="med-dir-citizenships" class="form-group" ${scope === 'selected' ? '' : 'hidden'}>
                <legend>Гражданства</legend>
                ${citizenships.map(c => `<label class="med-rule-citizenship"><input type="checkbox" name="med-dir-citizenship" value="${esc(c.id)}" ${selectedIds.has(c.id) ? 'checked' : ''}> ${esc(c.name)}</label>`).join('')
                    || '<p class="form-hint">Сначала добавьте гражданства в справочник.</p>'}
                <p class="form-hint">Сотрудникам без указанного гражданства это правило не применяется.</p>
            </fieldset>` : `
            <div class="form-group"><label><input type="checkbox" id="med-dir-required" ${!item || item.required ? 'checked' : ''}> Обязательный</label></div>`}
        <div class="form-hint error" id="med-dir-error" role="alert"></div>
    `, '<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="med-dir-save">Сохранить</button>');
    const months = $('med-dir-months');
    const noExpiry = $('med-dir-no-expiry');
    const scopeField = $('med-dir-scope');
    const save = $('med-dir-save');
    noExpiry?.addEventListener('change', () => { months.disabled = noExpiry.checked; });
    scopeField?.addEventListener('change', () => { $('med-dir-citizenships').hidden = scopeField.value !== 'selected'; });
    save.addEventListener('click', async () => {
        const errEl = $('med-dir-error');
        errEl.textContent = '';
        const name = $('med-dir-name').value.trim();
        if (!name) { errEl.textContent = 'Введите название'; return; }
        const validity = noExpiry?.checked ? null : months.valueAsNumber;
        if (validity !== null && (!Number.isInteger(validity) || validity < 1 || validity > 120)) {
            errEl.textContent = 'Укажите срок от 1 до 120 месяцев'; return;
        }
        const payload = { type, name, validity_months: validity };
        if (item) payload.id = item.id;
        if (isTest) {
            payload.requirement_scope = scopeField.value;
            payload.citizenship_ids = scopeField.value === 'selected'
                ? [...$('med-dir-citizenships').querySelectorAll('input:checked')].map(input => Number(input.value))
                : [];
            if (scopeField.value === 'selected' && !payload.citizenship_ids.length) {
                errEl.textContent = 'Выберите хотя бы одно гражданство'; return;
            }
        } else payload.required = $('med-dir-required').checked;
        const reset=beginAdminSave(save);
        if(!reset)return;
        try {
            await api('/api/admin/medbook/reference/' + (item ? 'update' : 'add'), payload);
            clearCache();
            if (save.isConnected && root?.isConnected && token === getToken()) {
                toast(item ? 'Сохранено' : 'Добавлено', 'success'); closeModal(); loadMedbooks();
            }
        } catch (e) {
            errEl.textContent = e.message === 'invalid_citizenships'
                ? 'Список гражданств изменился. Откройте настройки анализа заново.' : 'Ошибка: ' + e.message;
        } finally { reset(); }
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

// DOMPurify 3.5.3 is served locally. Keep this list aligned with utils/security.py.
function cleanHTML(html) {
    if (!html) return '';
    if (!window.DOMPurify?.isSupported) throw new Error('Не удалось загрузить защиту редактора');
    const fragment = DOMPurify.sanitize(String(html), {
        ALLOWED_TAGS: 'p br strong b i em u ul ol li h1 h2 h3 h4 h5 h6 table thead tbody tr th td blockquote a span div img font'.split(' '),
        ALLOWED_ATTR: 'href rel colspan rowspan src alt width height color style'.split(' '),
        ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false, RETURN_DOM_FRAGMENT: true
    });
    const properties = ['color','background-color','font-size','font-weight','font-style',
        'font-family','text-align','text-decoration','line-height','white-space','margin',
        'margin-top','margin-bottom','padding','padding-left','text-indent'];
    for (const el of fragment.querySelectorAll('[style]')) {
        const values = properties.map(name => [name, el.style.getPropertyValue(name)]);
        el.removeAttribute('style');
        for (const [name, value] of values) {
            if (value && !/[<>\\]|url\s*\(|expression\s*\(|var\s*\(|@import/i.test(value)) el.style.setProperty(name, value);
        }
    }
    for (const img of fragment.querySelectorAll('img[src]')) {
        if (!/^(?:https?:\/\/|\/(?!\/))/i.test(img.getAttribute('src'))) img.removeAttribute('src');
    }
    const box = document.createElement('div');
    box.append(fragment);
    return box.innerHTML.trim();
}

// Convert Word clipboard class-based text colors into inline styles before insertion.
function preserveStandardClipboardColors(html) {
    if (!html || !/<style\b/i.test(html)) return html;
    const doc = DOMPurify.sanitize(html, {
        RETURN_DOM_FRAGMENT: true, FORCE_BODY: true,
        ALLOWED_TAGS: 'style p br strong b i em u ul ol li h1 h2 h3 h4 h5 h6 table thead tbody tr th td blockquote a span div img font'.split(' '),
        ALLOWED_ATTR: ['class','style','color','href','src','alt','width','height','colspan','rowspan'],
        ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false
    });
    const colors = new Map();
    doc.querySelectorAll('style').forEach(style => {
        const ruleRe = /([^{}]+)\{([^{}]*)\}/g;
        let match;
        while ((match = ruleRe.exec(style.textContent || ''))) {
            const declaration = match[2].match(/(?:^|;)\s*color\s*:\s*(#[0-9a-fA-F]{3,8}|rgba?\([^;)]*\)|[a-zA-Z]{1,24})\s*(?:!important)?\s*(?:;|$)/i);
            if (!declaration) continue;
            match[1].split(',').forEach(selector => {
                selector = selector.trim();
                const classMatch = selector.match(/^(?:[a-zA-Z][\w-]*)?\.([a-zA-Z_][\w-]*)$/);
                if (classMatch) colors.set(classMatch[1], declaration[1]);
            });
        }
        style.remove();
    });
    doc.querySelectorAll('*').forEach(el => {
        for (const cls of el.classList) {
            if (colors.has(cls) && !el.style.color) el.style.color = colors.get(cls);
        }
    });
    const box = document.createElement('div');
    box.append(doc);
    return box.innerHTML;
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
                method: 'POST', headers: adminHeaders(true), body: form,
                ...(PORTAL_ADMIN ? {credentials:'same-origin', cache:'no-store'} : {})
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
        if (!html) return;
        event.preventDefault();
        document.execCommand('insertHTML', false, cleanHTML(preserveStandardClipboardColors(html)));
    });
}

function parsePastedTableData(rawText, htmlData) {
    if (htmlData && htmlData.includes('<table')) {
        try {
            const doc = DOMPurify.sanitize(htmlData, {
                RETURN_DOM_FRAGMENT: true,
                ALLOWED_TAGS: ['table','thead','tbody','tfoot','tr','th','td','br'],
                ALLOWED_ATTR: [], ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false
            });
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
    const readBack=async()=>{
        if(!active())return;
        clearCache();
        notice.textContent='Обновляем список · показаны предыдущие данные';
        const locked=[...root.querySelectorAll('button,input,select')];
        locked.forEach(control=>{control.disabled=true;});
        try{
            await (kind==='news'?loadNews():loadStandards());
            if(token===getToken()&&!PORTAL_ADMIN&&!isTerritoryAdmin())await refreshCounters();
        }catch(e){
            if(!active())return;
            if(e.message==='forbidden'){
                root.replaceChildren();const denied=document.createElement('div');denied.className='empty';denied.textContent='Нет доступа';root.append(denied);return;
            }
            notice.textContent='Не удалось обновить список. Повторите только получение списка.';
            const retry=document.createElement('button');retry.type='button';retry.className='btn btn--sm btn--outline';retry.textContent='Обновить список';
            retry.addEventListener('click',readBack);notice.append(document.createTextNode(' '),retry);
        }
    };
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
            await readBack();
        }catch(e){
            if(active()){
                notice.textContent='Не удалось подтвердить обработку. Обновите список перед повтором: '+e.message;
                // Do not retry an uncertain request automatically.
                const refresh=document.createElement('button');refresh.type='button';refresh.className='btn btn--sm btn--outline';refresh.textContent='Обновить список';
                refresh.addEventListener('click',readBack);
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
                    return `<tr><td style="text-align:center;">${n.image_url ? `<img ${adminImageAttributes(n.image_url)} style="width:48px;height:48px;object-fit:cover;border-radius:6px;box-shadow:var(--shadow-sm);">` : '<span style="color:var(--text-sec);">—</span>'}</td>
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
            $('n-image-preview').src = getFileUrl(res.url);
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
                <img id="n-image-preview-edit" ${adminImageAttributes(n.image_url)} style="max-width:100%;max-height:150px;border-radius:8px;object-fit:contain;box-shadow:var(--shadow-sm);">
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
            $('n-image-preview-edit').src = getFileUrl(res.url);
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
                    return `<tr><td style="text-align:center;">${s.image_url ? `<img ${adminImageAttributes(s.image_url)} style="width:48px;height:48px;object-fit:cover;border-radius:6px;box-shadow:var(--shadow-sm);">` : '<span style="color:var(--text-sec);">—</span>'}</td>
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
            $('std-image-preview').src = getFileUrl(res.url);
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
                    <img id="std-image-preview" ${adminImageAttributes(std.image_url)} style="max-width:100%;max-height:100px;border-radius:8px;box-shadow:var(--shadow-sm);">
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
            $('std-image-preview').src = getFileUrl(res.url);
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
    catch (e) {
        const messages = {
            citizenship_used_in_medbook_rules: 'Гражданство используется в правилах анализов. Сначала измените правило.',
            citizenship_in_use: 'Гражданство используется в карточках сотрудников.',
        };
        toast(messages[e.message] || 'Ошибка: ' + e.message, 'error');
    }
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
    const canManageIntegrations = (isSuperAdmin()) && !['office', 'офис'].includes(String(restaurant.key || '').trim().toLowerCase()) && String(restaurant.name || '').trim().toLowerCase() !== 'офис';
    openModal('Карточка ресторана',
        `<div class="workspace-record-header"><div class="workspace-record-avatar">W</div><div><h3>${esc(restaurant.name || restaurant.key)}</h3><p>${esc(restaurant.address || 'Адрес не указан')}</p></div><span class="tag ${closed ? 'tag--pink' : 'tag--green'}">${closed ? 'Закрыт' : 'Открыт'}</span></div>
        <h4 class="workspace-record-section">Основные сведения</h4>${workspaceCardFields([['Ключ ресторана',restaurant.key],['Территориальный управляющий',restaurant.territory_manager_name],['Адрес',restaurant.address],['Телефон',restaurant.phone],['Часы работы',restaurant.hours],['Время приёмки',restaurant.receiving_window],['Организация',restaurant.org]])}
        <button class="btn btn--outline" type="button" id="workspace-restaurant-team">Сотрудники ресторана →</button>`,
        `<button class="btn btn--ghost" onclick="closeModal()">Закрыть</button>${hasPerm('restaurant_tu') ? '<button type="button" class="btn btn--outline" id="workspace-restaurant-tu">Назначить ТУ</button>' : ''}${canManageIntegrations ? '<button type="button" class="btn btn--outline" id="workspace-restaurant-integrations">iiko и почта</button>' : ''}${hasPerm('restaurant_edit') ? '<button type="button" class="btn btn--primary" id="workspace-restaurant-edit">Редактировать</button>' : ''}`, {wide:true,drawer:true});
    const valid = () => token === getToken() && $('page-content').dataset.page === 'restaurants';
    $('workspace-restaurant-team').addEventListener('click', () => {
        if (!valid()) return;
        closeModal(); navigate('users', {restaurantKey:restaurant.key, restaurantName:restaurant.name});
    });
    $('workspace-restaurant-edit')?.addEventListener('click', () => {
        if (valid() && hasPerm('restaurant_edit')) openEditRestaurant(restaurant.key);
    });
    $('workspace-restaurant-integrations')?.addEventListener('click', () => {
        if (valid() && canManageIntegrations) openRestaurantIntegrations(restaurant);
    });
    $('workspace-restaurant-tu')?.addEventListener('click', () => {
        if (valid() && hasPerm('restaurant_tu')) openTURestaurant(restaurant.key, restaurant.territory_manager_id);
    });
}

async function openRestaurantIntegrations(restaurant) {
    const token = getToken(), previous = workspaceFormRevision;
    const call = (action, data={}) => api('/api/admin/restaurant/integrations', {action, key:restaurant.key, ...data});
    const samePage = () => token === getToken() && $('page-content').dataset.page === 'restaurants';
    let saved;
    try {
        saved = (await call('read')).settings || {};
    } catch (e) {
        if (samePage() && previous === workspaceFormRevision) toast(e.message, 'error');
        return;
    }
    if (!samePage() || previous !== workspaceFormRevision || !$('modal-overlay')?.classList.contains('show')) return;
    openModal('Настройки ресторана: ' + (restaurant.name || restaurant.key), `
        <div role="tablist" aria-label="Интеграции ресторана" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px">
            <button type="button" class="btn btn--outline" role="tab" id="ri-iiko-tab" aria-controls="ri-iiko-panel" aria-selected="true">iiko</button>
            <button type="button" class="btn btn--outline" role="tab" id="ri-email-tab" aria-controls="ri-email-panel" aria-selected="false" tabindex="-1">Почта ресторана</button>
        </div>
        <section id="ri-iiko-panel" role="tabpanel" aria-labelledby="ri-iiko-tab">
            <p class="form-hint">Название и код должны совпадать со справочником iikoChain. Автоимпорт здесь не включается.</p>
            <div class="form-group"><label for="ri-iiko-name">Название точки в iiko</label><input id="ri-iiko-name" class="form-input" maxlength="150" value="${esc(saved.iiko_name || '')}"></div>
            <div class="form-group"><label for="ri-iiko-code">Код точки в iiko</label><input id="ri-iiko-code" class="form-input" maxlength="40" value="${esc(saved.iiko_code || '')}"></div>
            <button id="ri-check" type="button" class="btn btn--outline">Проверить точку в iiko</button>
        </section>
        <section id="ri-email-panel" role="tabpanel" aria-labelledby="ri-email-tab" hidden>
            <p class="form-hint">Адрес для будущих уведомлений WOKKER Control. Сохранение не отправляет письма.</p>
            <div class="form-group"><label for="ri-email">Электронная почта ресторана</label><input id="ri-email" type="email" autocomplete="off" class="form-input" maxlength="254" value="${esc(saved.restaurant_email || '')}"></div>
        </section>
        <p class="form-hint" id="ri-status" role="status"></p>
        `, '<button class="btn btn--ghost" type="button" onclick="closeModal()">Закрыть</button><button class="btn btn--primary" type="button" id="ri-save">Сохранить раздел</button>');
    const revision = workspaceFormRevision, valid = () => samePage() && revision === workspaceFormRevision;
    const tabs = [$('ri-iiko-tab'), $('ri-email-tab')];
    const panels = [$('ri-iiko-panel'), $('ri-email-panel')];
    const status = $('ri-status'), save = $('ri-save'), check = $('ri-check');
    let active = 0, pending = false;
    const inputValues = () => [
        {iiko_name:$('ri-iiko-name').value.trim(), iiko_code:$('ri-iiko-code').value.trim()},
        {restaurant_email:$('ri-email').value.trim()},
    ];
    const savedValues = () => [
        {iiko_name:saved.iiko_name || '', iiko_code:saved.iiko_code || ''},
        {restaurant_email:saved.restaurant_email || ''},
    ];
    const clean = (i) => JSON.stringify(inputValues()[i]) === JSON.stringify(savedValues()[i]);
    const refresh = () => {
        save.disabled = pending || clean(active);
        check.disabled = pending || !clean(0) || !saved.iiko_code;
    };
    const activate = (index, focus=false) => {
        active = index;
        tabs.forEach((tab, i) => {
            tab.tabIndex = i === active ? 0 : -1;
            tab.setAttribute('aria-selected', String(i === active));
            panels[i].hidden = i !== active;
        });
        if (focus) tabs[index].focus();
        status.textContent = '';
        refresh();
    };
    tabs.forEach((tab, index) => {
        tab.addEventListener('click', () => { if (!pending) activate(index); });
        tab.addEventListener('keydown', (event) => {
            if (!pending && ['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) {
                event.preventDefault();
                activate(event.key === 'Home' ? 0 : event.key === 'End' ? 1 : 1 - index, true);
            }
        });
    });
    panels.forEach(panel => panel.addEventListener('input', () => {
        status.textContent = !clean(0) && active === 0 ? 'Сначала сохрани изменения, затем проверь точку.' : '';
        refresh();
    }));
    $('modal-footer').querySelector('.btn--ghost').onclick = () => {
        if (!pending && (clean(0) && clean(1) || window.confirm('Есть несохранённые изменения. Закрыть настройки?'))) closeModal();
    };
    const setPending = (value) => {
        pending = value;
        panels.forEach(panel => panel.querySelectorAll('input').forEach(input => {input.disabled = value;}));
        refresh();
    };
    save.addEventListener('click', async () => {
        if (pending || clean(active)) return;
        const section = active, values = inputValues()[section];
        if (section === 0 && Boolean(values.iiko_name) !== Boolean(values.iiko_code)) {
            status.textContent = 'Укажи название и код точки вместе.';
            return;
        }
        if (section === 1 && !$('ri-email').reportValidity()) return;
        setPending(true);
        try {
            saved = (await call(section === 0 ? 'save_iiko' : 'save_email', values)).settings;
            if (!valid()) return;
            if (section === 0) {
                $('ri-iiko-name').value = saved.iiko_name || '';
                $('ri-iiko-code').value = saved.iiko_code || '';
            } else $('ri-email').value = saved.restaurant_email || '';
            status.textContent = 'Настройки сохранены.';
            if (clean(0) && clean(1)) workspaceFormBaseline = workspaceFormSnapshot();
        } catch (e) { if (valid()) status.textContent = e.message; }
        finally { if (valid()) setPending(false); }
    });
    check.addEventListener('click', async () => {
        if (pending || !clean(0) || !saved.iiko_code) return;
        setPending(true);
        status.textContent = 'Ищу точку в iiko…';
        try {
            const result = await call('check_iiko');
            if (valid()) status.textContent = result.matched ? 'Название и код совпали со справочником iiko.' : 'Точка не подтверждена.';
        } catch (e) { if (valid()) status.textContent = e.message; }
        finally { if (valid()) setPending(false); }
    });
    activate(0);
}

const workWeekDays = ['Пн','Вт','Ср','Чт','Пт','Сб','Вс'];
function workHoursInterval(value) {
    const m = /^(?:(?:ежедневно|пн\s*[-–—]\s*вс)\s*[:：]?\s*)?([01]\d|2[0-3]):([0-5]\d)\s*[-–—]\s*([01]\d|2[0-4]):([0-5]\d)$/i.exec(value.trim());
    if (!m) return undefined;
    const a = Number(m[1])*60+Number(m[2]), b = Number(m[3])*60+Number(m[4]);
    return a < b && b <= 1440 ? [m[1]+':'+m[2],m[3]+':'+m[4]] : undefined;
}
function decodeWorkHours(value) {
    const daily = workHoursInterval(value);
    if (daily) return workWeekDays.map(() => daily);
    const parts = value.split(';'), week = new Map();
    if (parts.length !== 7) return null;
    for (const part of parts) {
        const m = /^([А-Яа-я]{2})\s*:\s*(.+)$/.exec(part.trim());
        if (!m) return null;
        const day = workWeekDays.find(d => d.toLowerCase() === m[1].toLowerCase());
        const period = m[2] === 'выходной' ? null : workHoursInterval(m[2]);
        if (!day || week.has(day) || period === undefined) return null;
        week.set(day, period);
    }
    return workWeekDays.map(day => week.get(day));
}
function workHoursFields(prefix, raw) {
    const week = decodeWorkHours(raw);
    const rows = workWeekDays.map((day,i) => {
        const p = week?.[i], closed = week && p === null;
        return '<div class="work-week-row"><strong>'+day+'</strong>'+
            '<input aria-label="'+day+' открытие" data-work-open class="form-input" placeholder="10:00" maxlength="5" value="'+(p?.[0] || '')+'"'+(closed?' disabled':'')+'>'+
            '<input aria-label="'+day+' закрытие" data-work-close class="form-input" placeholder="22:00" maxlength="5" value="'+(p?.[1] || '')+'"'+(closed?' disabled':'')+'>'+
            '<label><input data-work-closed type="checkbox"'+(closed?' checked':'')+'> Выходной</label></div>';
    }).join('');
    return '<fieldset id="'+prefix+'-work-week" class="work-week"><legend>Часы работы по дням</legend>'+
        (raw && !week ? '<p class="form-hint">Текущая запись: '+esc(raw)+'. Заполни дни, чтобы заменить её; иначе она сохранится.</p>' : '')+
        '<div class="work-week-row work-week-head" aria-hidden="true"><span>День</span><span>Открытие</span><span>Закрытие</span><span></span></div>'+rows+
        '<div class="work-week-copy"><label>Копировать из <select data-work-source aria-label="День для копирования">'+
        workWeekDays.map((d,i)=>'<option value="'+i+'">'+d+'</option>').join('')+
        '</select></label><button type="button" class="btn btn--outline" data-work-copy>На остальные дни</button></div></fieldset>';
}
function bindWorkHours(prefix) {
    const root = $(prefix+'-work-week'), rows = Array.from(root.querySelectorAll('.work-week-row:not(.work-week-head)'));
    let dirty = false;
    const controls = row => [row.querySelector('[data-work-open]'),row.querySelector('[data-work-close]'),row.querySelector('[data-work-closed]')];
    for (const row of rows) {
        const [a,b,c] = controls(row);
        for (const input of [a,b]) input.addEventListener('input',()=>{ dirty = true; });
        c.addEventListener('change',()=>{ a.disabled = b.disabled = c.checked; dirty = true; });
    }
    const source = root.querySelector('[data-work-source]');
    root.querySelector('[data-work-copy]').addEventListener('click',()=>{
        const [a,b,c] = controls(rows[Number(source.value)]);
        if (!c.checked && !workHoursInterval(a.value+'–'+b.value)) {
            a.focus(); return;
        }
        for (const row of rows) {
            const [ra,rb,rc] = controls(row);
            ra.value=a.value; rb.value=b.value; rc.checked=c.checked; ra.disabled=rb.disabled=c.checked;
        }
        dirty = true;
    });
    return () => {
        if (!dirty) return {};
        return {work_hours_week:rows.map((row,i)=>{
            const [a,b,c] = controls(row);
            if (c.checked) return null;
            const p = workHoursInterval(a.value.trim()+'–'+b.value.trim());
            if (!p) throw Error(workWeekDays[i]+': укажи часы в формате ЧЧ:ММ (в пределах дня) или отметь выходной.');
            return p;
        })};
    };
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
        </div>
        ${workHoursFields("rest", "")}
        <div class="form-group"><label>Организация</label><input class="form-input" id="rest-org"></div>
        <div class="form-hint" id="rest-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="rest-save">Создать</button>`);
    const workHours = bindWorkHours('rest');
    $('rest-save').addEventListener('click', async () => {
        const errEl = $('rest-error'); errEl.textContent = '';
        try {
            await api('/api/admin/restaurant/add', {
                key: $('rest-key').value.trim(),
                name: $('rest-name').value.trim(),
                address: $('rest-address').value.trim(),
                phone: $('rest-phone').value.trim(),
                ...workHours(),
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
    const canSetReceiving = isSuperAdmin() && String(r.key).toLowerCase() !== 'office' && String(r.name).trim().toLowerCase() !== 'офис';
    const [receivingFrom='',receivingTo=''] = (r.receiving_window || '').split('–');
    openModal('Редактировать: ' + (r.name || key), `
        <div class="form-group"><label>Название</label><input class="form-input" id="er-name" value="${esc(r.name || '')}"></div>
        <div class="form-group"><label>Адрес</label><input class="form-input" id="er-address" value="${esc(r.address || '')}"></div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
            <div class="form-group"><label>Телефон</label><input class="form-input" id="er-phone" value="${esc(r.phone || '')}"></div>
        </div>
        ${workHoursFields("er", r.hours || "")}
        <div class="form-group"><label>Организация</label><input class="form-input" id="er-org" value="${esc(r.org || '')}"></div>
        ${canSetReceiving ? `<div class="form-row" style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
          <div class="form-group"><label for="er-receiving-from">Приёмка с</label><input class="form-input" type="time" id="er-receiving-from" value="${esc(receivingFrom)}"></div>
          <div class="form-group"><label for="er-receiving-to">Приёмка до</label><input class="form-input" type="time" id="er-receiving-to" value="${esc(receivingTo)}"></div>
        </div><p class="form-hint">Время приёмки попадёт в бланк поставщику. Часы работы не изменятся.</p>` : ''}
        <div class="form-hint" id="er-error"></div>
    `, `<button class="btn btn--ghost" onclick="closeModal()">Отмена</button><button class="btn btn--primary" id="er-save">Сохранить</button>`);
    const workHours = bindWorkHours('er');
    $('er-save').addEventListener('click', async () => {
        const errEl = $('er-error'); errEl.textContent = '';
        try {
            const from = $('er-receiving-from')?.value || '';
            const to = $('er-receiving-to')?.value || '';
            if (canSetReceiving && (!!from !== !!to || (from && from === to))) {
                errEl.textContent = 'Укажи разное время начала и окончания приёмки или оставь оба поля пустыми.';
                return;
            }
            await api('/api/admin/restaurant/update', {
                key,
                updates: {
                    name: $('er-name').value.trim(),
                    address: $('er-address').value.trim(),
                    phone: $('er-phone').value.trim(),
                    ...workHours(),
                    org: $('er-org').value.trim(),
                    ...(canSetReceiving ? {receiving_window: from ? from+'–'+to : ''} : {}),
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
// Desktop portal only: these controls edit the same legacy boolean grants, not portal presets.
async function loadDesktopAdminDirectory() {
    const content = $('page-content'), session = getToken();
    content.innerHTML = '<div class="desktop-admin-list-head"><button type="button" class="btn btn--outline" id="workspace-permission-matrix">Матрица полномочий</button><button type="button" class="btn btn--outline" id="desktop-admin-audit">Журнал изменений</button></div><section class="neu-card desktop-admin-list"><div id="admins-list"><div class="loading">Загрузка…</div></div></section>';
    const root = $('admins-list');
    $('desktop-admin-audit').onclick = () => navigate('audit');
    $('workspace-permission-matrix').onclick = openWorkspacePermissionMatrix;
    try {
        const {admins} = await api('/api/admin/admins', {});
        if (!root.isConnected || getToken() !== session || !isSuperAdmin()) return;
        if (!Array.isArray(admins)) throw new Error('Неполный ответ сервера');
        root.innerHTML = '<div class="desktop-admin-filters"><input aria-label="Поиск администратора" type="search" class="form-input" placeholder="Найти по имени или логину"><select aria-label="Должность" class="form-select"><option value="">Все должности</option></select></div><div class="table-wrap"><table class="t"><thead><tr><th>Администратор</th><th>Должность</th><th>Источник полномочий</th><th>Действия</th></tr></thead><tbody></tbody></table></div><p class="desktop-admin-list-foot" aria-live="polite"></p>';
        const query = root.querySelector('input'), scope = root.querySelector('select');
        const options = [...new Set(admins.map(a => a.position).filter(Boolean))].sort((a,b) => a.localeCompare(b,'ru'));
        for (const position of options) scope.add(new Option(position, position));
        const render = () => {
            const q = query.value.trim().toLocaleLowerCase('ru');
            const rows = admins.filter(a => (!scope.value || a.position === scope.value) && [a.full_name,a.login].some(v => String(v || '').toLocaleLowerCase('ru').includes(q)));
            root.querySelector('tbody').innerHTML = rows.map((a,i) => {
                const identity = a.full_name || '—';
                const summary = Object.values(a.workspace_permissions || {});
                const assigned = summary.includes('direct');
                const source = a.is_super_admin ? 'Системные' : assigned ? 'Назначено лично' : summary.includes('role') ? 'По роли' : summary.includes('none') ? 'Нет в сводке' : 'Нет данных';
                const editable = !a.is_super_admin && (typeof a.user_id === 'number' ? Number.isSafeInteger(a.user_id) && a.user_id > 0 : /^[1-9]\d{0,18}$/.test(a.user_id));
                return '<tr><td><div class="desktop-admin-person"><span class="desktop-admin-initials" aria-hidden="true">'+esc(adminInitials(identity))+'</span><div><b>'+esc(identity)+'</b><small>@'+esc(a.login || '—')+'</small></div></div></td><td>'+esc(a.is_super_admin ? 'Суперадмин' : a.position || 'Не указана')+'</td><td><span class="tag '+(a.is_super_admin ? '' : assigned ? 'desktop-admin-source-personal' : summary.includes('role') ? 'tag--green' : '')+'">'+source+'</span></td><td>'+(editable ? '<button type="button" class="btn btn--outline btn--sm" data-edit-admin="'+i+'" aria-label="Права: '+esc(identity)+'">Права</button>' : '<span class="desktop-admin-subtle">'+(a.is_super_admin ? 'Не редактируются' : 'Недоступно')+'</span>')+'</td></tr>';
            }).join('') || '<tr><td colspan="4" class="empty">Нет совпадений</td></tr>';
            root.querySelector('.desktop-admin-list-foot').textContent = 'Показано '+rows.length+' из '+admins.length+' · Изменять разрешения может только суперадмин';
            root.querySelectorAll('[data-edit-admin]').forEach(button => button.onclick = () => openDesktopAdminPermissions(rows[Number(button.dataset.editAdmin)],root,button));
        };
        query.addEventListener('input',render);scope.addEventListener('change',render);render();
    } catch (error) {
        if (root.isConnected && getToken() === session) root.innerHTML = '<div class="empty">Ошибка: '+esc(error.message)+'</div>';
    }
}
function adminInitials(name) {
    return String(name || '').trim().split(/\s+/).slice(0,2).map(text => [...text][0] || '').join('').toLocaleUpperCase('ru') || '—';
}

async function openDesktopAdminPermissions(person, list, trigger) {
    if (!isSuperAdmin() || person.is_super_admin || trigger.disabled || desktopPermissionDraft?.isSaving()) return;
    const session = getToken(), content = $('page-content');
    const active = () => getToken() === session && isSuperAdmin() && content.dataset.page === 'admins';
    trigger.disabled = true;
    try {
        const {permissions} = await api('/api/admin/permissions-list', {});
        if (!active() || !list.isConnected) return;
        if (!Array.isArray(permissions) || !permissions.length || permissions.some(p => typeof p?.key !== 'string')) throw new Error('Список разрешений недоступен');
        const groups = [
            ['Wokker Control', ['control_access','control_view_all','control_manage','control_receipts_view','checklist_create','checklist_edit']],
            ['Sales', ['sales_access']],
            ['Сотрудники',['users_create','users_edit','users_fire']],
            ['Табель',['timesheet_access']],
            ['Медкнижки',['medbook_edit','medbook_doctors_manage','medbook_tests_manage','medbook_vaccines_manage']],
            ['Справочники',['restaurant_tu','restaurant_create','restaurant_edit','positions_edit','citizenships_edit']],
            ['Администрирование',['admin_access']],
        ];
        const seen = new Set(groups.flatMap(g => g[1]));
        groups.push(['Другие действующие права',permissions.map(p=>p.key).filter(k=>!seen.has(k))]);
        const data = groups.map(([title,keys])=>({title,items:keys.map(k=>permissions.find(p=>p.key===k)).filter(Boolean)})).filter(g=>g.items.length);
        let raw = person.permissions;
        if (typeof raw === 'string') raw = raw.trim() ? JSON.parse(raw) : {};
        if ((raw != null && (typeof raw !== 'object' || Array.isArray(raw))) ||
                Object.keys(raw || {}).some(k => !["mobile_medbooks_network","mobile_medbooks_network_flagged"].includes(k)
                    && !permissions.some(p => p.key === k))) {
            throw new Error('Включены отдельные настройки. Чтобы не перезаписать их, этот профиль нельзя изменить здесь.');
        }
        const expectedPermissions = {...(raw || {})};
        const initial = new Set(permissions.filter(p=>workspaceAssignedPermission(person.permissions,p.key)).map(p=>p.key));
        const chosen = new Set(initial);
        const changed = () => permissions.filter(p=>initial.has(p.key)!==chosen.has(p.key));
        let saving = false, stale = false;
        desktopPermissionDraft = {isDirty:()=>changed().length>0, isSaving:()=>saving};
        const name = person.full_name || 'Администратор';
        const sources = {role:'По роли',direct:'Действует',none:'Не действует',unknown:'Не подтверждено'};
        const label = p => ({control_access:'Вход в Wokker Control',control_view_all:'Просматривать все рестораны',control_manage:'Управлять проверками',control_receipts_view:'Просматривать и скачивать чеки'}[p.key] || p.label || p.key);
        const legacyNote = k => ({
            control_view_all:'Некоторые должности уже видят всю сеть по роли.',
            control_manage:'Действует в области, которую Control определяет для этой роли.',
            control_receipts_view:'Единое разрешение текущей системы. Раздельная настройка пока недоступна.',
            medbook_edit:'Только для раздела внутри админ-панели. Для портала и приложения доступ специалисту по стандартам выдаётся отдельно в карточке сотрудника.',
        }[k] || '');
        content.innerHTML = '<button type="button" class="btn btn--ghost desktop-rights-back">← Администраторы</button><div class="desktop-admin-person desktop-rights-person"><span class="desktop-admin-initials" aria-hidden="true">'+esc(adminInitials(name))+'</span><div><h3 tabindex="-1">'+esc(name)+'</h3><small>'+esc(person.position || 'Администратор')+' · @'+esc(person.login || '—')+'</small></div></div><section class="desktop-rights" aria-label="Права администратора"><nav class="desktop-rights-nav" aria-label="Группы разрешений"><p>Права по разделам</p>'+data.map((g,i)=>'<button type="button" class="btn" aria-pressed="'+(i===0)+'" data-studio-tab="'+i+'">'+esc(g.title)+'</button>').join('')+'</nav><div class="desktop-rights-main">'+data.map((g,i)=>'<section data-studio-group="'+i+'" '+(i===0?'':'hidden')+'><h3>'+esc(g.title)+'</h3><div class="desktop-rights-row desktop-rights-captions"><span>Разрешение</span><span>Сводка сервера</span><span>Личное право</span></div>'+g.items.map(p=>'<label class="desktop-rights-row"><span><strong>'+esc(label(p))+'</strong>'+(legacyNote(p.key)?'<small>'+esc(legacyNote(p.key))+'</small>':'')+'</span><span class="desktop-admin-subtle">'+sources[workspacePermissionCell(person,p.key)]+'</span><span class="desktop-rights-switch"><input type="checkbox" aria-label="'+esc(label(p))+'" value="'+esc(p.key)+'" '+(chosen.has(p.key)?'checked':'')+'><i aria-hidden="true"></i></span></label>').join('')+'</section>').join('')+'<p class="desktop-rights-note">Отметка меняет личное разрешение. Ролевые правила и границы по ресторанам проверяет сервер каждого раздела. Раздельных прав на чтение и скачивание чеков, область управления и доступ к автору в этом редакторе пока нет.</p></div><div class="desktop-rights-footer"><output aria-live="polite"></output><button type="button" class="btn btn--ghost" id="desktop-rights-reset">Отменить изменения</button><button type="button" class="btn btn--primary" id="desktop-rights-review">Проверить изменения</button></div></section>';
        const boxes = [...content.querySelectorAll('.desktop-rights-switch input')];
        const review = $('desktop-rights-review'), reset = $('desktop-rights-reset');
        const update = () => {
            const n = changed().length;
            content.querySelector('output').textContent = stale ? 'Права уже изменены. Откройте настройки заново.' : n ? 'Изменений: '+n : 'Изменений нет';
            review.disabled = saving || stale || n === 0;
            reset.disabled = saving || n === 0;
        };
        content.querySelector('h3').focus();
        content.querySelector('.desktop-rights-back').onclick = () => navigate('admins');
        content.querySelectorAll('[data-studio-tab]').forEach(tab=>tab.onclick = () => {
            content.querySelector('.desktop-rights').classList.add('desktop-rights-tabbed');
            content.querySelectorAll('[data-studio-tab]').forEach(b=>b.setAttribute('aria-pressed',String(b===tab)));
            content.querySelectorAll('[data-studio-group]').forEach(group=>group.hidden = group.dataset.studioGroup !== tab.dataset.studioTab);
        });
        boxes.forEach(box=>box.onchange = () => {if(box.checked) chosen.add(box.value); else chosen.delete(box.value);update();});
        reset.onclick = () => {chosen.clear(); for (const key of initial) chosen.add(key);boxes.forEach(box=>box.checked=initial.has(box.value));update();};
        review.onclick = () => {
            if (!active() || review.disabled) return;
            openModal('Проверка изменений','<div class="desktop-rights-check"><p>'+esc(name)+' · '+esc(person.position || 'Администратор')+'</p>'+changed().map(p=>'<div class="desktop-review-row"><b>'+esc(label(p))+'</b><small>'+ (initial.has(p.key)?'Назначено':'Не назначено')+' → <span class="tag '+(chosen.has(p.key)?'tag--green':'desktop-admin-source-personal')+'">'+(chosen.has(p.key)?'Назначить':'Отозвать')+'</span></small></div>').join('')+'<p class="desktop-rights-note">Изменения затронут личные разрешения этого администратора, но не права по должности.</p><div role="alert" class="form-hint error" id="desktop-rights-error"></div></div>', '<button type="button" class="btn btn--ghost" id="desktop-rights-back">Назад</button><button type="button" class="btn btn--primary" id="desktop-rights-confirm">Подтвердить</button>',{accessible:review});
            const back = $('desktop-rights-back'), apply = $('desktop-rights-confirm');
            $('modal-box').classList.add('desktop-review-dialog');
            back.onclick = dismissDesktopReview;
            apply.onclick = async () => {
                if (!active() || saving || stale || !apply.isConnected || !changed().length || $('modal-box').classList.contains('desktop-review-closing')) return;
                const error = $('desktop-rights-error');
                saving = true; apply.disabled = true; back.disabled = true; update();
                const template = Object.fromEntries([...chosen].map(k=>[k,true]));
                try {
                    // Same route and authorization as before; no client-assigned roles/scope keys.
                    await api('/api/admin/set-permissions',{user_id:person.user_id,permissions:template,expected_permissions:expectedPermissions});
                    if (!active()) return;
                    clearCache();desktopPermissionDraft = null;closeModal();toast('Права обновлены','success');
                    await loadDesktopAdminDirectory();
                } catch (e) {
                    if (active() && error?.isConnected) {
                        if (e.message === 'permissions_changed') {
                            stale = true;
                            error.textContent = 'Права уже изменили в другом окне. Вернитесь к списку администраторов и откройте права заново.';
                        } else error.textContent = 'Не удалось сохранить: '+e.message;
                    }
                } finally {
                    saving = false;
                    if (active() && apply.isConnected) {apply.disabled = stale; back.disabled = false;}
                    if (review.isConnected) update();
                }
            };
        };
        update();
    } catch (error) {
        if (active()) toast('Не удалось открыть права: '+error.message,'error');
    } finally { trigger.disabled = false; }
}

async function loadAdmins() {
    if (PORTAL_ADMIN) return loadDesktopAdminDirectory();
    $('page-content').innerHTML = `
        <div class="neu-card">
            <div class="neu-card__header"><div class="neu-card__header-title">Администраторы</div>${isSuperAdmin()?'<button type="button" class="btn btn--outline" id="workspace-permission-matrix">Матрица полномочий</button>':''}</div>
            <p class="form-hint">Назначь роль в карточке сотрудника, затем выбери «Права» рядом с его именем. У супер-администратора вход во все платформы по роли.</p>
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
            `<p class="workspace-matrix-note">Серверная сводка разрешений и правил входа в платформы WOKKER. Не заменяет проверку конкретной операции, территории или сессии.</p>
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
        ['WOKKER User Admin', ['admin_access']],
        ['WOKKER Sales', ['sales_access']],
        ['WOKKER Табель', ['timesheet_access']],
        ['WOKKER CONTROL', ['control_access','control_view_all','control_manage','control_receipts_view']],
        ['WOKKER Academy', ['academy_access','academy_edit']],
        ['Сотрудники', ['users_create','users_edit','users_fire']],
        ['Медицинские книжки', ['medbook_edit','medbook_doctors_manage','medbook_tests_manage','medbook_vaccines_manage']],
        ['Рестораны и справочники', ['restaurant_tu','restaurant_create','restaurant_edit','positions_edit','citizenships_edit']],
        ['Новости и стандарты', ['news_write','news_edit','news_suggest','standards_edit']],
        ['Коммуникации и обучение', ['faq_edit','questions_reply','certification_edit']],
        ['Чек-листы', ['checklist_create','checklist_edit']]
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
        <div class="workspace-perm-heading"><div><strong>${escape(meta.name)}</strong><p>Вход в каждую платформу назначается отдельно. Просмотр чеков требует также входа в CONTROL. Роль ограничивает действия внутри платформы.</p></div><output id="perm-count" aria-live="polite"></output></div>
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
async function loadNotificationPositions() {
    const content = $('page-content'), session = getToken();
    const active = () => content.dataset.page === 'notificationPositions' && session === getToken();
    try {
        const {data} = await api('/api/admin/notification-positions/read', {});
        if (!active()) return;
        function render(doc) {
            if (typeof doc.draft !== 'boolean') throw new Error('invalid_matrix');
            const cell = (position, kind) => position + '|' + kind;
            const saved = new Set(doc.denied.map(d => cell(d.position, d.kind)));
            content.innerHTML = `<section class="card" aria-label="Получатели уведомлений">
              <h3>Получатели по должностям</h3>
              <p>${doc.unified === true
                  ? '<strong>Общие правила для Android и iPhone.</strong> Отправка требует отдельного включения каждого канала и согласия на устройстве. Обновления APK доступны только на Android.'
                  : doc.news_policy_active === true
                  ? '<strong>Правила новостей действуют на Android.</strong> Остальные столбцы пока черновик. iPhone не подключён.'
                  : '<strong>Черновик правил.</strong> Сохранение не влияет на действующую рассылку. iPhone пока не подключён.'}</p>
              <p>Отметка разрешает получать уведомления только в пределах обычных прав на раздел и ресторан и при согласии на устройстве. Сними отметку, чтобы запретить отправку должности.</p>
              <div class="table-wrap" tabindex="0" role="region" aria-label="Матрица должностей и уведомлений">
              <table class="t"><caption>Запреты на отправку по должностям</caption>
              <thead><tr><th scope="col">Должность</th>${doc.kinds.map(k => `<th scope="col"><strong>${esc(k.label)}</strong><br><small>${esc(k.status)}</small></th>`).join('')}</tr></thead>
              <tbody>${doc.positions.map(p => `<tr><th scope="row">${esc(p.label)}${p.aliases.length ? `<br><small>${esc(p.aliases.join(', '))}</small>` : ''}</th>
                ${doc.kinds.map(k => p.kinds.includes(k.key)
                    ? `<td><input type="checkbox" data-position="${esc(p.key)}" data-kind="${esc(k.key)}" aria-label="${esc('Получать: '+p.label+', '+k.label)}" ${!saved.has(cell(p.key,k.key)) ? 'checked' : ''}></td>`
                    : '<td>Не предусмотрено</td>').join('')}</tr>`).join('')}</tbody></table></div>
              <p>Тайные гости, аудиторы и неизвестные должности не получают доступ через эту матрицу.</p>
              <p id="notification-positions-status" role="status" aria-live="polite"></p>
              <button type="button" class="btn btn--ghost" id="notification-positions-reset">Отменить правки</button>
              <button type="button" class="btn btn--primary" id="notification-positions-save">${doc.unified === true || doc.news_policy_active === true ? 'Сохранить правила' : 'Сохранить черновик'}</button>
            </section>`;
            const boxes = [...content.querySelectorAll('input[data-position][data-kind]')];
            const save = $('notification-positions-save'), reset = $('notification-positions-reset');
            const status = $('notification-positions-status');
            let pending = false;
            const dirty = () => boxes.some(b => b.checked === saved.has(cell(b.dataset.position,b.dataset.kind)));
            const update = () => { save.disabled = pending || !dirty(); reset.disabled = pending || !dirty(); };
            desktopPermissionDraft = { isSaving: () => pending, isDirty: dirty };
            boxes.forEach(b => b.addEventListener('change', () => { status.textContent = ''; update(); }));
            reset.onclick = () => {
                boxes.forEach(b => { b.checked = !saved.has(cell(b.dataset.position,b.dataset.kind)); });
                status.textContent = '';
                update();
            };
            save.onclick = async () => {
                if (pending || !dirty()) return;
                const end = beginAdminSave(save, 'Сохраняю…');
                if (!end) return;
                pending = true;
                boxes.forEach(b => { b.disabled = true; });
                update();
                const denied = boxes.filter(b => !b.checked).map(b => ({position:b.dataset.position,kind:b.dataset.kind}));
                try {
                    const {data: updated} = await api('/api/admin/notification-positions/save', {revision:doc.revision,denied});
                    if (!active()) return;
                    render(updated);
                    $('notification-positions-status').textContent = updated.unified === true
                        ? 'Сохранено. Ограничения применяются к обоим каналам. Старые события повторно не отправляются.'
                        : updated.news_policy_active === true
                        ? 'Сохранено. Правила общесетевых новостей действуют для новых отправок.'
                        : 'Черновик сохранён. Рассылка не изменена.';
                } catch (e) {
                    if (active()) status.textContent = e.message === 'matrix_conflict'
                        ? 'Другой администратор уже изменил черновик. Обнови раздел перед сохранением.'
                        : 'Не удалось сохранить черновик. Правки на экране не потеряны.';
                } finally {
                    pending = false;
                    end();
                    if (save.isConnected) { boxes.forEach(b => { b.disabled = false; }); update(); }
                }
            };
            update();
        }
        render(data);
    } catch (e) {
        if (active()) content.innerHTML = '<div class="empty">Настройка уведомлений пока недоступна.</div>';
    }
}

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
    notificationPositions: loadNotificationPositions,
    stoplistsDraft: async () => { if (typeof loadStoplistsDraft === 'function') await loadStoplistsDraft(); },
    reports: loadReports,
    audit: loadAudit,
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
        if (PORTAL_ADMIN) {
            try {
                await api('/api/portal/logout', {});
            } catch (_) {
                toast('Не удалось выйти. Попробуйте ещё раз.', 'error');
                return;
            }
        } else {
            try { await api('/api/auth/logout', { webToken: getToken() }); } catch (_) {}
        }
        clearToken(); clearCache(); showLogin();
    });

    window.addEventListener('pagehide', closeEmployeePasswordResetDialog);
    if (PORTAL_ADMIN) {
        setupDesktopAdmin();
        $('portal-admin-home').hidden = false;
        $('login-screen').style.display = 'none';
        const images = new MutationObserver(loadPortalImages);
        for (const id of ['page-content', 'modal-body']) images.observe($(id), {childList:true, subtree:true});
        // Never paint a previously rendered admin workspace restored from history.
        window.addEventListener('pagehide', () => {
            $('app').style.display = 'none';
            portalSession = Symbol('portal-admin-return');
            clearCache();
            clearPortalPreviews();
        });
        window.addEventListener('pageshow', event => {
            if (event.persisted && !portalNavigating) checkAdminAndLoad();
        });
    }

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
    $('modal-close')?.addEventListener('click', dismissDesktopReview);
    $('modal-overlay')?.addEventListener('click', e => { if (e.target === $('modal-overlay')) dismissDesktopReview(); });
    document.addEventListener('keydown',e=>{
        if (e.key === 'Tab' && accessibleModalRestore) {
            const box = $('modal-box');
            const fields = [...box.querySelectorAll('button:not(:disabled),input:not(:disabled),a[href]')].filter(el=>el.getClientRects().length);
            if (!fields.length) {e.preventDefault();return;}
            const first = fields[0], last = fields.at(-1), active = document.activeElement;
            if (e.shiftKey && (active === first || active === box)) { e.preventDefault();last.focus(); }
            else if (!e.shiftKey && active === last) { e.preventDefault();first.focus(); }
        }
        if(e.key==='Escape'&&$('modal-overlay')?.classList.contains('show')&&!document.querySelector('dialog[open]')){
            e.preventDefault();if(workspaceCanDismiss())dismissDesktopReview();
        }
    });
    window.addEventListener('beforeunload',e=>{if(workspaceDirtyForm() || desktopPermissionDraft?.isDirty()){e.preventDefault();e.returnValue='';}});

    // Auto-init
    if (getToken()) {
        checkAdminAndLoad();
    } else {
        showLogin();
    }
});
