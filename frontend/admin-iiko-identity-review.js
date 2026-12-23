/* Desktop-only, scoped preparation. Local files are not retained or sent directly. */
const iikoIdentityUI = (() => {
    const prefix = '/api/admin/iiko-identity-review/';
    const mapHeader = ['restaurant_key','organization_id','attendance_type_ids'];
    const employeeHeader = ['organization_id','iiko_employee_id','personnel_number','is_fired'];
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    const maxFile = 500 * 1024;
    let activeSection = null;
    let restaurants = [];
    let scopeSession = null;
    let samePointAllowed = false;
    let closeSamePoint = null;
    let closeRuntimeRole = null;
    let runtimeRoleAllowed = false;
    let dedicatedLinkCheck = false;

    function el(tag, text = '', className = '') {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    }

    function close() {
        closeRuntimeRole?.(); closeRuntimeRole = null;
        closeSamePoint?.(); closeSamePoint = null;
        activeSection?.querySelectorAll('input[type=file]').forEach(input => { input.value = ''; });
        activeSection = null;
    }

    function strip() {
        close();
        restaurants = [];
        scopeSession = null;
        samePointAllowed = false;
        runtimeRoleAllowed = false;
        dedicatedLinkCheck = false;
        $('nav-iiko-identity-review')?.remove();
    }

    function csv(text, header) {
        const rows = [];
        const source = text.replace(/^\uFEFF/, '');
        let row = [], value = '', quote = false, closed = false;
        function pushCell() { row.push(value.trim()); value = ''; closed = false; }
        function pushRow() {
            pushCell();
            if (row.some(Boolean)) rows.push(row);
            if (rows.length > 5001) throw Error('too_large');
            row = [];
        }
        for (let i = 0; i < source.length; i++) {
            const c = source[i];
            if (quote) {
                if (c === '"') {
                    if (source[i+1] === '"') { value += '"'; i++; }
                    else { quote = false; closed = true; }
                } else value += c;
            } else if (c === ',') pushCell();
            else if (c === '\r' || c === '\n') {
                pushRow();
                if (c === '\r' && source[i+1] === '\n') i++;
            } else if (c === '"' && value === '' && !closed) quote = true;
            else if (c === '"' || closed || c === '\0') throw Error('csv');
            else value += c;
            if (value.length > 1024) throw Error('too_large');
        }
        if (quote) throw Error('csv');
        if (row.length || value || closed) pushRow();
        if (JSON.stringify(rows.shift()) !== JSON.stringify(header) ||
            rows.some(cells => cells.length !== header.length || cells.some(cell=>/[\u0000-\u001f\u007f]/.test(cell)))) throw Error('columns');
        return rows;
    }

    async function read(input, header) {
        const file = input.files?.[0];
        if (!file) throw Error('missing_file');
        if (!/\.csv$/i.test(file.name)) throw Error('extension');
        if (file.size < 1 || file.size > maxFile) throw Error('too_large');
        let text;
        try { text = new TextDecoder('utf-8', {fatal:true}).decode(await file.arrayBuffer()); }
        catch (_) { throw Error('csv'); }
        return csv(text, header);
    }

    function locationFor(rows, key) {
        const matched = rows.filter(row => row[0] === key);
        if (matched.length !== 1) throw Error('scope');
        const [, organization, typeList] = matched[0];
        if (!uuid.test(organization)) throw Error('mapping');
        const types = typeList.split(';').map(type => type.trim().toLowerCase());
        if (!types.length || types.length > 8 || types.some(type=>!uuid.test(type)) ||
            new Set(types).size !== types.length) throw Error('mapping');
        return {restaurant_key:key, organization_id:organization.toLowerCase(), attendance_type_ids:types};
    }

    function employeesFor(rows, organization) {
        return rows.filter(row => row[0].toLowerCase() === organization).map(([, employee, number, fired]) => {
            if (!uuid.test(employee) || number.length > 50 || !['','true','false'].includes(fired))
                throw Error('employees');
            return {organization_id:organization, iiko_employee_id:employee.toLowerCase(),
                    personnel_number:number, is_fired:fired === '' ? null : fired === 'true'};
        }).filter(row => row.is_fired === false);
    }

    function captions(result, host) {
        const values = result?.counts;
        if (!values || typeof values !== 'object' || Array.isArray(values) || result.onboarding_verified !== false)
            throw Error('invalid_counts');
        const group = el('dl', '', 'iiko-identity-counts');
        const labels = [
            ['matched_employees','Совпали по табельному номеру'],
            ['unmatched_attendance_groups_excluded','Не нашли пару в выбранном ресторане'],
            ['duplicate_groups_excluded','Дубли и неоднозначные соответствия'],
            ['iiko_ineligible_outside_or_missing','Не включено в сверку'],
        ];
        for (const [key,label] of labels) {
            const count = values[key] ?? 0;
            if (!Number.isSafeInteger(count) || count < 0 || count > 10000) throw Error('invalid_counts');
            const metric = el('div', '', 'iiko-identity-metric');
            metric.append(el('dt', label), el('dd', String(count)));
            group.append(metric);
        }
        host.replaceChildren(group, el('p', 'Отсутствие пары не означает, что человека нужно создавать.', 'form-hint'));
    }

    async function nav() {
        strip();
        if (!PORTAL_ADMIN || !(ME?.is_super_admin === true || isHR()) || !getToken()) return;
        const session = getToken(), users = document.querySelector('#nav [data-page="users"]');
        if (!users) return;
        try {
            const result = await api(prefix + 'scope', {});
            if (getToken() !== session || !users.isConnected || $('nav-iiko-identity-review')) return;
            if (!result || Object.keys(result).some(k=>!["restaurants","same_point_review","runtime_role_check","dedicated_link_check"].includes(k)) ||
                (Object.hasOwn(result,"same_point_review") && result.same_point_review!==true) ||
                (Object.hasOwn(result,"runtime_role_check") && result.runtime_role_check!==true) ||
                (Object.hasOwn(result,"dedicated_link_check") && result.dedicated_link_check!==true) ||
                !Array.isArray(result.restaurants) || result.restaurants.length > 200 ||
                result.restaurants.some(row=>typeof row?.key !== 'string' || !row.key || row.key.length > 200 ||
                                             typeof row.name !== 'string' || !row.name || row.name.length > 200) ||
                new Set(result.restaurants.map(row=>row.key)).size !== result.restaurants.length) return;
            restaurants = result.restaurants;
            scopeSession = session;
            samePointAllowed = result.same_point_review === true && ME?.is_super_admin === true;
            runtimeRoleAllowed = result.runtime_role_check === true && ME?.is_super_admin === true;
            dedicatedLinkCheck = result.dedicated_link_check === true && runtimeRoleAllowed;
            const button = el('button', 'Сверка с iiko', 'nav-item');
            button.id = 'nav-iiko-identity-review';
            button.dataset.page = 'iikoIdentityReview';
            button.type = 'button';
            button.addEventListener('click', () => { navigate('iikoIdentityReview'); closeSidebar(); });
            users.after(button);
        } catch (_) {
            // Missing or forbidden capabilities remain invisible.
        }
    }

    function control(label, id) {
        const field = el('div', '', 'form-group');
        const caption = el('label',label);
        caption.htmlFor = id;
        const input = el('input', '', 'form-input');
        input.id = id;
        input.type = 'file';
        input.accept = '.csv,text/csv';
        field.append(caption,input);
        return [field,input];
    }

    const messages = {
        missing_file:'Выбери оба CSV-файла.', extension:'Подходит только CSV-файл в UTF-8.',
        columns:'Колонки CSV не совпадают с шаблоном. ФИО, логины и другие лишние поля не принимаются.',
        csv:'CSV не удалось прочитать. Проверь формат UTF-8 и кавычки.',
        too_large:'Файл слишком большой или пустой. Используй выгрузку до 500 КБ.',
        scope:'Для выбранного ресторана нужна ровно одна строка в карте соответствий.',
        mapping:'В карте выбранного ресторана проверь UUID точки и типов рабочей явки.',
        employees:'В списке выбранной точки проверь UUID сотрудника, табельный номер и признак увольнения.',
        invalid_mapping:'Сверка отклонена. Проверь привязки и дубли.',
    };

    function runtimeRole(root, session, dedicated = false) {
        const panel = el('section', '', 'iiko-identity-review');
        panel.append(el('h3',dedicated ? 'Отдельное подключение для привязок' : 'Проверка подключения к базе'),
            el('p','Проверка только читает служебный статус подключения. Ничего не изменяется; это не разрешение на миграцию.'));
        const button = el('button',dedicated ? 'Проверить отдельное подключение' : 'Проверить подключение к базе','btn btn--ghost');
        button.type = 'button';
        const result = el('p','','form-hint');
        result.id = dedicated ? 'iiko-dedicated-link-status' : 'iiko-runtime-role-status';
        result.setAttribute('aria-live','polite');
        panel.append(button,result); root.append(panel);
        let stopped = false;
        const live = () => !stopped && root === activeSection && root.isConnected &&
            session === getToken() && PORTAL_ADMIN && ME?.is_super_admin === true && runtimeRoleAllowed && (!dedicated || dedicatedLinkCheck);
        const verdicts = dedicated ? {
            not_configured:'Отдельное подключение не настроено. Основное подключение для привязок не используется.',
            dedicated_candidate:'Ограниченная роль подключилась к той же базе. Прежде чем включать привязки, оператор должен подготовить и проверить хранилище.',
            dedicated_ready:'Отдельное подключение и права хранилища проверены. Привязки автоматически не включены.',
            operator_review:'Отдельное подключение не прошло проверку. Не включай привязки; нужна проверка оператором базы.'
        } : {
            restricted_candidate:'По ограниченному тесту подключение подходит для дальнейшей проверки.',
            privileged_or_shared:'Подключение с повышенными или общими правами. Нужна проверка администратором базы.',
            operator_review:'Недостаточно данных. Нужна проверка администратором базы.'
        };
        button.addEventListener('click',async()=>{
            if (!live() || button.disabled) return;
            button.disabled=true;
            result.textContent='Проверяю подключение…';
            try {
                // Use the ordinary authenticated admin transport headers, and
                // classify HTTP status without displaying raw errors or bodies.
                const res=await fetch(prefix+'scope',{
                    method:'POST',headers:{'Content-Type':'application/json',...adminHeaders()},
                    credentials:'same-origin',cache:'no-store',redirect:'error',
                    body:JSON.stringify({check:dedicated ? 'dedicated_link_store' : 'backend_role'})
                });
                if (!live()) return;
                if(res.status===401){ clearToken(); showLogin(); return; }
                if(res.status===403){result.textContent='Проверка недоступна с текущими правами.';return;}
                if(res.status===429){result.textContent='Лимит проверки занят. Повтори вручную позже.';return;}
                if(!res.ok) throw Error();
                const data=await res.json();
                if(!live()) return;
                if(!data || Object.keys(data).length!==1 || !Object.hasOwn(verdicts,data.verdict)) throw Error();
                result.textContent=verdicts[data.verdict];
            } catch { if(live()) result.textContent='Проверка недоступна. Заключение не получено.'; }
            finally { if(live()) button.disabled=false; }
        });
        return ()=>{stopped=true;result.textContent='';button.disabled=true;};
    }

    async function page() {
        closeRuntimeRole?.(); closeRuntimeRole = null;
        closeSamePoint?.(); closeSamePoint = null;
        const host = $('page-content'), session = getToken();
        if (!PORTAL_ADMIN || scopeSession !== session || !$('nav-iiko-identity-review')) return;
        const root = el('section', '', 'card iiko-identity-review');
        activeSection = root;
        host.replaceChildren(root);
        root.append(el('h3', 'Сверка сотрудников'));
        root.append(el('p', 'Сопоставляем табельные номера в выбранном ресторане. Учётные записи не создаются, данные не меняются.'));
        if (runtimeRoleAllowed && ME?.is_super_admin === true) {
            const closePrimary = runtimeRole(root,session);
            const closeDedicated = dedicatedLinkCheck ? runtimeRole(root,session,true) : null;
            closeRuntimeRole = () => { closePrimary(); closeDedicated?.(); };
        }
        if (!restaurants.length) {
            root.append(el('p', 'Нет активных ресторанов для сверки.', 'empty'));
            return;
        }
        const form = el('form');
        const scope = el('div', '', 'form-group');
        const label = el('label', 'Ресторан');
        label.htmlFor = 'iiko-identity-restaurant';
        const select = el('select', '', 'form-input');
        select.id = label.htmlFor;
        const prompt = el('option', 'Выбери ресторан');
        prompt.value = '';
        select.append(prompt);
        for (const row of restaurants) {
            const option = el('option', row.name);
            option.value = row.key;
            select.append(option);
        }
        scope.append(label,select);
        const [mapField,mapFile] = control('Карта ресторанов и типов явки (CSV)', 'iiko-identity-map');
        const [employeesField,employeesFile] = control('Сотрудники iiko (CSV)', 'iiko-identity-employees');
        const hint = el('p', 'Файлы читаются здесь. При проверке передаются только коды и идентификаторы выбранного ресторана. Ведущие нули сохраняются.', 'form-hint');
        const template = el('details', '', 'iiko-identity-template');
        template.append(el('summary', 'Как подготовить CSV'),
            el('p', 'Карта: restaurant_key,organization_id,attendance_type_ids. Разделитель типов внутри поля: точка с запятой.'),
            el('p', 'Сотрудники: organization_id,iiko_employee_id,personnel_number,is_fired. is_fired: true, false или пусто, если неизвестно.'));
        const actions = el('div', '', 'iiko-identity-actions');
        const submit = el('button', 'Проверить', 'btn btn--primary');
        submit.type = 'submit';
        const download = el('button', 'Скачать поля Wokker для сверки', 'btn btn--ghost');
        download.type = 'button';
        actions.append(submit,download);
        const status = el('p', '', 'form-hint');
        status.setAttribute('role','status');
        const result = el('div');
        result.setAttribute('aria-live','polite');
        form.append(scope,mapField,employeesField,hint,template,actions,status,result);
        root.append(form);
        if (samePointAllowed && ME?.is_super_admin === true && typeof iikoSamePointReview !== 'undefined') {
            closeSamePoint = iikoSamePointReview.mount(root, select, session,
                () => root === activeSection && root.isConnected && samePointAllowed);
        }
        let busy = false, revision = 0;
        const live = (id, key) => root.isConnected && root === activeSection && session === getToken() &&
            id === revision && key === select.value;
        function controls() {
            submit.disabled = busy || !select.value || !mapFile.files?.length || !employeesFile.files?.length;
            download.disabled = busy || !select.value;
        }
        function changed() {
            revision++;
            status.textContent = '';
            result.replaceChildren();
            controls();
        }
        for (const field of [select,mapFile,employeesFile]) field.addEventListener('change',changed);
        controls();

        form.addEventListener('submit',async event => {
            event.preventDefault();
            if (submit.disabled || busy) return;
            const key = select.value, id = ++revision;
            busy = true; controls(); result.replaceChildren(); status.textContent = 'Проверяем выбранные файлы…';
            try {
                const location = locationFor(await read(mapFile,mapHeader),key);
                const employees = employeesFor(await read(employeesFile,employeeHeader),location.organization_id);
                if (!live(id,key)) return;
                if (!employees.length) {
                    status.textContent = 'В CSV нет подтверждённых действующих сотрудников выбранного ресторана. Сверку не запускали.';
                    return;
                }
                const request = {locations:[location],employees};
                if (new TextEncoder().encode(JSON.stringify(request)).length > 500*1024) throw Error('too_large');
                status.textContent = 'Сверяем табельные номера…';
                const data = await api(prefix + 'preview',request);
                if (!live(id,key)) return;
                captions(data,result);
                status.textContent = 'Сверка готова. Данные не изменены.';
            } catch (error) {
                if (live(id,key)) status.textContent = Object.hasOwn(messages,error.message)
                    ? messages[error.message] : 'Не удалось выполнить сверку. Проверь доступ и попробуй снова.';
            } finally { busy = false; if (root.isConnected) controls(); }
        });

        download.addEventListener('click', async () => {
            if (download.disabled || busy) return;
            const key = select.value, id = ++revision;
            busy = true; controls(); result.replaceChildren(); status.textContent = 'Готовим узкую выгрузку…';
            try {
                const data = await api(prefix + 'export',{restaurants:[key]});
                if (!live(id,key)) return;
                if (!Array.isArray(data?.items) || data.items.length > 5000 ||
                    data.items.some(row=>typeof row?.wokker_user_id !== 'string' ||
                        typeof row.personnel_number !== 'string' || row.restaurant_key !== key))
                    throw Error('invalid_export');
                if (!data.items.length) { status.textContent = 'Нет записей для выгрузки в этом ресторане.'; return; }
                const items = data.items.map(row => ({wokker_user_id:row.wokker_user_id,restaurant_key:key,personnel_number:row.personnel_number}));
                const url = URL.createObjectURL(new Blob([JSON.stringify({items})],{type:'application/json'}));
                const link = el('a');
                link.href = url;
                link.download = 'wokker-identity-review.private.json';
                root.append(link); link.click(); link.remove();
                setTimeout(()=>URL.revokeObjectURL(url),1000);
                status.textContent = 'Выгрузка сохранена. Храни её в закрытой папке.';
            } catch (_) {
                if (live(id,key)) status.textContent = 'Не удалось скачать выгрузку. Проверь доступ и попробуй снова.';
            } finally { busy = false; if (root.isConnected) controls(); }
        });
    }
    return {nav,page,strip,close};
})();

function refreshIikoIdentityNav() { return iikoIdentityUI.nav(); }
function loadIikoIdentityReview() { return iikoIdentityUI.page(); }
function clearIikoIdentityView() { iikoIdentityUI.strip(); }
function closeIikoIdentityForm() { iikoIdentityUI.close(); }