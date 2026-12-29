"use strict";
// Configuration rehearsal only. No provider access or delivery.
// Parse only self-contained private Telegram links, never request the URL.
function parseStoplistsTelegramLink(value){
    let u;try{u=new URL(value.trim());}catch(_){return null;}
    if(u.protocol!=='https:'||u.hostname!=='t.me'||u.port||u.username||u.password||u.search||u.hash)return null;
    const match=u.pathname.match(/^\/c\/([1-9][0-9]{0,12})(?:\/([1-9][0-9]{0,9}))?(?:\/([1-9][0-9]{0,9}))?\/?$/);
    if(!match)return null;
    return {chat:'-100'+match[1],topic:match[3]?match[2]:'',ambiguous:match[2]&&!match[3]?match[2]:''};
}


async function refreshStoplistsDraftNav() {
    $('nav-stoplists-draft')?.remove();
    const marker=$('nav-admins'),session=getToken();
    if (!PORTAL_ADMIN || !isSuperAdmin() || !marker || !session) return;
    try {
        const {data}=await api('/api/admin/stoplists-draft/read',{});
        if (session!==getToken() || !isSuperAdmin() || !marker.isConnected ||
            data?.draft!==true || data?.active!==false || !Array.isArray(data.points) || $('nav-stoplists-draft')) return;
        const button=document.createElement('button');
        button.id='nav-stoplists-draft';button.type='button';button.className='nav-item';
        button.dataset.page='stoplistsDraft';button.textContent='Стоп-листы';
        button.addEventListener('click',()=>{navigate('stoplistsDraft');closeSidebar();});
        marker.after(button);
    } catch (_) {}
}

async function loadStoplistsDraft() {
    const content=$('page-content'),session=getToken();
    const active=()=>session===getToken() && isSuperAdmin() && content.dataset.page==='stoplistsDraft';
    try {
        const {data}=await api('/api/admin/stoplists-draft/read',{});
        if (!active()) return;
        if(data?.draft!==true || data?.active!==false || !Array.isArray(data.points)) throw Error('unavailable');
        const points=data.points;
        const territories=new Map(points.map(p=>[p.territory,p.territory_name||'Без территории']));
        content.innerHTML='<section class="card" aria-label="Стоп-листы"><h3>Стоп-листы</h3>'+
          '<p><strong>В разработке · выключено</strong></p><p id="sl-storage-note">Учебная настройка маршрута. Данные не сохраняются, iiko и Telegram не подключены.</p>'+
          '<div id="sl-readiness-panel" class="form-group" hidden><button id="sl-readiness" class="btn btn--outline" type="button">Проверить подключение БД</button><p id="sl-readiness-status" role="status" style="overflow-wrap:anywhere">Только сверка роли в рабочих соединениях. Ничего не сохраняется и не отправляется.</p></div>'+
          '<div id="sl-strict-tls-panel" class="form-group" hidden><button id="sl-strict-tls" class="btn btn--outline" type="button">Проверить новый режим защиты базы</button><p id="sl-strict-tls-status" role="status">Рабочие подключения не переключаются. Проверка того же адреса и порта.</p></div>'+
          '<div id="sl-legacy-tls-panel" class="form-group" hidden><button id="sl-legacy-tls" class="btn btn--outline" type="button">Проверить рабочие соединения перед обслуживанием</button><p id="sl-legacy-tls-status" role="status">Только проверка действующих подключений. Настройки не изменяются.</p></div>'+
          '<div id="sl-direct-tls-panel" class="form-group" hidden><button id="sl-direct-tls" class="btn btn--outline" type="button">Проверить прямое TLS-соединение</button><p id="sl-direct-tls-status" role="status">Проверка сети без входа в базу и без запросов к iiko.</p></div>'+
          '<div id="sl-derived-operator-panel" class="form-group" hidden><button id="sl-derived-operator" class="btn btn--outline" type="button">Сверить отдельное защищённое соединение</button><p id="sl-derived-operator-status" role="status">Только сверка того же проекта; рабочее подключение не меняется.</p></div>'+
          '<div id="sl-operator-tls-panel" class="form-group" hidden><button id="sl-operator-tls" class="btn btn--outline" type="button">Сверить защищённое подключение администратора</button><p id="sl-operator-tls-status" role="status">Только чтение параметров защищённого соединения.</p></div>'+
          '<div id="sl-common-gate-panel" class="form-group" hidden><button id="sl-common-gate" class="btn btn--outline" type="button">Сверить общий шлюз iiko</button><p id="sl-common-gate-status" role="status">Проверка обоих источников без запросов в iiko.</p></div>'+
          '<div id="sl-source-identity-panel" class="form-group" hidden><button id="sl-source-identity" class="btn btn--outline" type="button">Сверить источник iiko</button><p id="sl-source-identity-status" role="status">Только сравнение настроенных данных входа, без запроса в iiko.</p></div>'+
          '<div id="sl-drafts-panel" class="form-group" hidden><label for="sl-draft-select">Сохранённые черновики</label><select id="sl-draft-select" class="form-input"><option value="">Новый черновик</option></select></div>'+
          '<form id="stoplists-draft-form" autocomplete="off">'+
          '<div class="form-group"><label for="sl-territory">Территория</label><select id="sl-territory" class="form-input" required></select></div>'+
          '<fieldset class="form-group"><legend>Рестораны</legend><div id="sl-points"></div></fieldset>'+
          '<div class="form-group"><label for="sl-link">Ссылка Telegram (необязательно)</label><input id="sl-link" class="form-input" type="text" inputmode="url" placeholder="https://t.me/c/…"><button id="sl-parse-link" class="btn btn--outline" type="button">Разобрать ссылку</button><button id="sl-confirm-topic" class="btn btn--outline" type="button" hidden>Подтвердить ID темы</button><button id="sl-confirm-group" class="btn btn--outline" type="button" hidden>Подтвердить только группу</button><p id="sl-link-status" role="status"></p></div>'+
          '<div class="form-group"><label for="sl-chat">ID группы Telegram</label><input id="sl-chat" class="form-input" type="text" inputmode="text" maxlength="17" pattern="-[1-9][0-9]{0,15}" required placeholder="-100…"></div>'+
          '<div class="form-group"><label for="sl-topic">ID темы (необязательно)</label><input id="sl-topic" class="form-input" inputmode="numeric" maxlength="10" pattern="[1-9][0-9]{0,9}"></div>'+
          '<p><label><input id="sl-monitor" type="checkbox"> Мгновенные уведомления (план)</label></p><p>Постановка и снятие стопа по выбранным ресторанам.</p>'+
          '<p><label><input id="sl-report" type="checkbox"> Сводный стоп-лист по расписанию (план)</label></p><p>Одна общая сводка текущих стоп-листов всех выбранных ресторанов.</p>'+
          '<div class="form-group"><label for="sl-time">Время отчёта, МСК</label><input id="sl-time" type="time" class="form-input" value="10:00"></div>'+
          '<fieldset class="form-group"><legend>Дни отчёта</legend><div id="sl-days"></div></fieldset>'+
          '<p>Желаемая резервная сверка источника: каждые 5 минут, не интервал отправки. Возможность и лимиты iiko ещё проверяются; мгновенная доставка не подтверждена.</p>'+
          '<button class="btn btn--primary" type="submit">Проверить черновик</button> <button id="sl-save" class="btn btn--outline" type="button" hidden>Сохранить черновик</button>'+
          '<p id="sl-status" role="status">Выключено · черновик не сохранён</p></form></section>';
        const selector=$('sl-territory'),form=$('stoplists-draft-form'),status=$('sl-status');
        const current=()=>active()&&form.isConnected;
        // Explicit owner action in preview only; not a save, source or send.
        if(data.persistence===false){
            const readinessPanel=$('sl-readiness-panel'),readinessButton=$('sl-readiness'),readinessStatus=$('sl-readiness-status');
            readinessPanel.hidden=false;
            readinessButton.addEventListener('click',async()=>{
                if(!current()||readinessButton.disabled)return;
                readinessButton.disabled=true;
                readinessStatus.textContent='Проверяется роль в рабочих соединениях…';
                try{
                    const {data:result}=await api('/api/admin/stoplists-draft/readiness',{});
                    if(!current())return;
                    if(result?.status==='identity_unverified'&&result?.identity_confirmed===false&&result?.active===false){
                        readinessStatus.textContent='Роль не подтверждена. Настройки не изменены.';
                        return;
                    }
                    const labels={can_login:'Вход',superuser:'Superuser',bypass_rls:'Обход RLS',
                        create_role:'Создание ролей',create_database:'Создание БД',replication:'Репликация',
                        database_create:'CREATE в БД',database_create_grantable:'Выдача CREATE',
                        database_owner:'Владелец БД',has_direct_memberships:'Прямые членства'};
                    const flags=result?.role,keys=Object.keys(labels),version=result?.postgres_version_num;
                    if(result?.status!=='identity_confirmed'||result?.identity_confirmed!==true||result?.active!==false||
                        typeof result.runtime_role!=='string'||!/^[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}$/.test(result.runtime_role)||
                        !Number.isInteger(version)||version<100000||version>999999||
                        !flags||typeof flags!=='object'||Array.isArray(flags)||Object.keys(flags).length!==keys.length||
                        !keys.every(k=>typeof flags[k]==='boolean'))throw Error('unavailable');
                    const pg=Math.floor(version/10000)+'.'+(version%10000);
                    readinessStatus.textContent='Роль приложения подтверждена: '+result.runtime_role+
                        '. PostgreSQL '+pg+'. Совпадает в sync/async. '+
                        keys.map(k=>labels[k]+': '+(flags[k]?'да':'нет')).join('; ')+
                        '. Сохранение и отправка по-прежнему выключены.';
                }catch(_){
                    if(current())readinessStatus.textContent='Проверка недоступна. Настройки не изменены.';
                }finally{if(current())readinessButton.disabled=false;}
            });
        }

        if(data.persistence===true && data.source_identity_diagnostic===true){
            const panel=$('sl-source-identity-panel'),button=$('sl-source-identity'),output=$('sl-source-identity-status');
            panel.hidden=false;
            button.addEventListener('click',async()=>{
                if(!current()||button.disabled)return;
                button.disabled=true;
                output.textContent='Сверяются настройки…';
                try{
                    const {data:result}=await api('/api/admin/stoplists-draft/source-identity',{});
                    if(!current())return;
                    const tri=value=>value===true?'да':value===false?'нет':'неизвестно';
                    if(!result||Object.keys(result).length!==7||
                        typeof result.sales_configured!=='boolean'||typeof result.roster_configured!=='boolean'||
                        ![true,false,null].includes(result.same_company_key)||![true,false,null].includes(result.same_full_credential)||
                        result.stoplist_permission_verified!==false||result.provider_calls!==0||result.publication_allowed!==false)throw Error('unavailable');
                    output.textContent='Sales настроен: '+tri(result.sales_configured)+
                        '. Явки настроены: '+tri(result.roster_configured)+
                        '. Ключ компании совпадает: '+tri(result.same_company_key)+
                        '. Приложение и ключ полностью совпадают: '+tri(result.same_full_credential)+
                        '. Право чтения стоп-листов ещё не проверено. Запросов в iiko не было.';
                }catch(_){if(current())output.textContent='Сверка недоступна. Настройки не изменены.';}
                finally{if(current())button.disabled=false;}
            });
        }

        if(data.persistence===true && data.common_gate_off_diagnostic===true){
            const panel=$('sl-common-gate-panel'),button=$('sl-common-gate'),output=$('sl-common-gate-status');
            panel.hidden=false;
            button.addEventListener('click',async()=>{
                if(!current()||button.disabled)return;
                button.disabled=true;
                output.textContent='Проверяется общий шлюз…';
                try{
                    const {data:result}=await api('/api/admin/stoplists-draft/common-gate-off',{});
                    if(!current())return;
                    if(!result||Object.keys(result).length!==4||typeof result.both_lanes_verified!=='boolean'||
                        typeof result.status!=='string'||result.provider_calls!==0||result.publication_allowed!==false)throw Error('unavailable');
                    output.textContent=(result.both_lanes_verified?'Оба источника сверены. ':'Оба источника ещё не подтверждены. ')+
                        (result.status==='grant_matches'?'Шлюз готов к отдельному согласованию. ':result.status==='grant_inactive'?'Шлюз выключен. ':'Шлюз пока не готов. ')+
                        'Запросов в iiko не было. Настройки не изменены.';
                }catch(_){if(current())output.textContent='Сверка недоступна. Настройки не изменены.';}
                finally{if(current())button.disabled=false;}
            });
        }

        if(data.persistence===true && data.operator_tls_diagnostic===true){
            const panel=$('sl-operator-tls-panel'),button=$('sl-operator-tls'),output=$('sl-operator-tls-status');
            panel.hidden=false;
            button.addEventListener('click',async()=>{
                if(!current()||button.disabled)return;
                button.disabled=true;
                output.textContent='Проверяется защищённое соединение…';
                try{
                    const {data:result}=await api('/api/admin/stoplists-draft/operator-transport',{});
                    if(!current())return;
                    const keys=['dsn_matches','ca_matches','tls_verified','operator_role_verified'];
                    if(!result||Object.keys(result).length!==6||keys.some(k=>typeof result[k]!=='boolean')||
                       result.provider_calls!==0||result.publication_allowed!==false)throw Error('unavailable');
                    output.textContent=keys.every(k=>result[k])?
                        'Проверены адрес, сертификат, TLS и роль. Настройки не изменены.':
                        'Защищённое подключение администратора не подтверждено. Настройки не изменены.';
                }catch(_){if(current())output.textContent='Сверка недоступна. Настройки не изменены.';}
                finally{if(current())button.disabled=false;}
            });
        }

        if(data.persistence===true && data.derived_operator_tls_diagnostic===true){
            const panel=$('sl-derived-operator-panel'),button=$('sl-derived-operator'),output=$('sl-derived-operator-status');
            panel.hidden=false;
            button.addEventListener('click',async()=>{
                if(!current()||button.disabled)return;
                button.disabled=true;
                output.textContent='Проверяется отдельное защищённое соединение…';
                try{
                    const {data:result}=await api('/api/admin/stoplists-draft/derived-operator-transport',{});
                    if(!current())return;
                    const keys=['dsn_matches','ca_matches','tls_verified','operator_role_verified'];
                    if(!result||Object.keys(result).length!==7||keys.some(k=>typeof result[k]!=='boolean')||
                       result.provider_calls!==0||result.publication_allowed!==false||typeof result.reason!=='string')throw Error('unavailable');
                    const reasons={
                        flags_not_off:'Проверка разрешена только при выключенном источнике и шлюзе.',
                        legacy_dsn_unparseable:'Формат существующего подключения не распознан.',
                        legacy_pins_unqualified:'Не подтверждены точные настройки проекта.',
                        legacy_credential_unqualified:'Не совпадают база данных или данные входа отсутствуют.',
                        legacy_parameters_unqualified:'Существующее подключение содержит параметры, которые нельзя переносить.',
                        legacy_endpoint_unqualified:'Адрес, проект, порт или роль существующего подключения не совпадают с утверждёнными.',
                        ca_unqualified:'Сертификат не соответствует утверждённой проверке.',
                        strict_config_unqualified:'Параметры отдельного защищённого подключения не подтверждены.',
                        strict_endpoint_unqualified:'Отдельное подключение не соответствует утверждённому проекту.',
                        connection_unavailable:'Не удалось установить отдельное TLS-соединение: сеть, сертификат или авторизация не подтверждены.',
                        client_tls_unqualified:'TLS между приложением и сервером подключения не подтверждён.',
                        readonly_unqualified:'Не подтверждён режим чтения без записи.',
                        backend_tls_false:'Сервер базы подтвердил отсутствие TLS на своём соединении. Продолжение заблокировано.',
                        backend_tls_unqualified:'Не удалось подтвердить TLS на соединении сервера базы.',
                        role_unqualified:'TLS подтверждён, но роль администратора или права не прошли проверку.',
                        inspection_unavailable:'Не удалось закончить техническую сверку.',
                        verified:'Проверены тот же проект, сертификат, TLS и роль администратора.'
                    };
                    if(!Object.prototype.hasOwnProperty.call(reasons,result.reason)||
                       (result.reason==='verified')!==keys.every(k=>result[k]))throw Error('unavailable');
                    const yesNo=value=>value?'да':'нет';
                    output.textContent=reasons[result.reason]+
                        ' Адрес: '+yesNo(result.dsn_matches)+
                        '. Сертификат: '+yesNo(result.ca_matches)+
                        '. TLS: '+yesNo(result.tls_verified)+
                        '. Роль: '+yesNo(result.operator_role_verified)+
                        '. Рабочие настройки не изменены.';
                }catch(_){if(current())output.textContent='Сверка недоступна. Настройки не изменены.';}
                finally{if(current())button.disabled=false;}
            });
        }



        if(data.persistence===true && data.legacy_tls_strict_preflight===true){
            const panel=$('sl-strict-tls-panel'),button=$('sl-strict-tls'),output=$('sl-strict-tls-status');
            panel.hidden=false;
            button.addEventListener('click',async()=>{
                if(!current()||button.disabled)return;
                button.disabled=true;
                output.textContent='Проверяется предложенный режим…';
                try{
                    const {data:result}=await api('/api/admin/stoplists-draft/legacy-tls-strict-preflight',{});
                    if(!current())return;
                    const reasons={
                        configuration_unqualified:'Точное подключение или сертификат не подтверждены.',
                        mode_active:'Новый режим уже включён.',
                        sync_unavailable:'Синхронное защищённое соединение не подтверждено.',
                        async_unavailable:'Асинхронное защищённое соединение не подтверждено.',
                        identity_unqualified:'База, роль или режим чтения не подтверждены.',
                        verified:'Оба новых клиентских соединения с проверкой сертификата и имени сервера подтверждены.'
                    };
                    const booleans=['configuration_qualified','sync_verified','async_verified','principal_verified'];
                    const states=['yes','no','unverified'];
                    if(!result||Object.keys(result).length!==9||booleans.some(k=>typeof result[k]!=='boolean')||
                       !states.includes(result.sync_backend_tls)||!states.includes(result.async_backend_tls)||
                       !Object.prototype.hasOwnProperty.call(reasons,result.reason)||
                       result.provider_calls!==0||result.publication_allowed!==false||
                       (result.reason==='verified')!==booleans.every(k=>result[k]))throw Error('unavailable');
                    const label=v=>v==='yes'?'да':v==='no'?'нет':'не подтверждено';
                    output.textContent=reasons[result.reason]+
                        ' Серверный TLS: синхронный '+label(result.sync_backend_tls)+', асинхронный '+label(result.async_backend_tls)+
                        '. Рабочие настройки не изменены. Это не разрешение на глобальное обслуживание.';
                }catch(_){if(current())output.textContent='Проверка недоступна. Настройки не изменены.';}
                finally{if(current())button.disabled=false;}
            });
        }

        if(data.persistence===true && data.legacy_tls_diagnostic===true){
            const panel=$('sl-legacy-tls-panel'),button=$('sl-legacy-tls'),output=$('sl-legacy-tls-status');
            panel.hidden=false;
            button.addEventListener('click',async()=>{
                if(!current()||button.disabled)return;
                button.disabled=true;
                output.textContent='Проверяются рабочие соединения…';
                try{
                    const {data:result}=await api('/api/admin/stoplists-draft/legacy-tls-compatibility',{});
                    if(!current())return;
                    const modes=['disable','allow','prefer','require','verify-ca','verify-full','unspecified','unverified'];
                    const states=['yes','no','unverified'];
                    const stateKeys=['sync_client_tls','async_client_tls','sync_backend_tls','async_backend_tls'];
                    if(!result||Object.keys(result).length!==10||
                       !modes.includes(result.configured_sslmode)||!modes.includes(result.sync_effective_sslmode)||
                       stateKeys.some(k=>!states.includes(result[k]))||result.async_client_tls!=='unverified'||
                       typeof result.database_names_match!=='boolean'||typeof result.principal_names_match!=='boolean'||
                       result.provider_calls!==0||result.publication_allowed!==false)throw Error('unavailable');
                    const label=v=>v==='yes'?'да':v==='no'?'нет':'не подтверждено';
                    const mode=v=>v==='unspecified'?'не задан':v==='unverified'?'не подтверждён':v;
                    output.textContent='Режим: '+mode(result.configured_sslmode)+'. Синхронный клиент: '+mode(result.sync_effective_sslmode)+
                        ', TLS: '+label(result.sync_client_tls)+'. Асинхронный клиент: TLS не подтверждён через публичный интерфейс драйвера.'+
                        ' Серверный TLS: синхронный '+label(result.sync_backend_tls)+', асинхронный '+label(result.async_backend_tls)+
                        '. Имена базы: '+(result.database_names_match?'совпадают':'различаются')+
                        '. Роли: '+(result.principal_names_match?'совпадают':'не подтверждены')+
                        '. Проверка не гарантирует готовность к обслуживанию. Настройки не изменены.';
                }catch(_){if(current())output.textContent='Проверка недоступна. Настройки не изменены.';}
                finally{if(current())button.disabled=false;}
            });
        }

        if(data.persistence===true && data.direct_tls_diagnostic===true){
            const panel=$('sl-direct-tls-panel'),button=$('sl-direct-tls'),output=$('sl-direct-tls-status');
            panel.hidden=false;
            button.addEventListener('click',async()=>{
                if(!current()||button.disabled)return;
                button.disabled=true;
                output.textContent='Проверяется прямое TLS-соединение…';
                try{
                    const {data:result}=await api('/api/admin/stoplists-draft/direct-tls-probe',{});
                    if(!current())return;
                    const reasons={
                        disabled:'Диагностика выключена.',
                        flags_not_off:'Проверка разрешена только при выключенных источнике и шлюзе.',
                        pins_unqualified:'Точный прямой адрес проекта не подтверждён.',
                        ca_unqualified:'Утверждённый сертификат не подтверждён.',
                        dns_timeout:'DNS не ответил вовремя.',
                        dns_unavailable:'Не удалось получить прямой адрес.',
                        address_unqualified:'Нет подтверждённого публичного адреса.',
                        network_unavailable:'Сеть приложения не поддерживает или не достигает выбранный адрес.',
                        tcp_timeout:'Прямое соединение не открылось вовремя.',
                        tcp_unavailable:'Не удалось установить прямое соединение.',
                        ssl_request_timeout:'База не ответила на запрос TLS вовремя.',
                        ssl_request_unavailable:'Запрос TLS не завершён.',
                        server_tls_refused:'База отказалась от TLS.',
                        ssl_negotiation_unqualified:'Ответ на запрос TLS не подтверждён.',
                        certificate_unverified:'Подлинность сертификата прямого сервера не подтверждена.',
                        tls_timeout:'TLS не согласован вовремя.',
                        tls_unavailable:'Не удалось подтвердить TLS.',
                        tls_verified:'Прямой защищённый канал подтверждён. Права входа в базу ещё не проверялись.',
                        inspection_unavailable:'Техническая проверка недоступна.'
                    };
                    const keys=['dns_resolved','tcp_connected','ssl_negotiation_accepted','tls_verified','credentials_sent','publication_allowed'];
                    if(!result||Object.keys(result).length!==10||keys.some(k=>typeof result[k]!=='boolean')||
                       !Object.prototype.hasOwnProperty.call(reasons,result.reason)||!['none','ipv4','ipv6'].includes(result.address_family)||
                       result.credentials_sent!==false||result.publication_allowed!==false||
                       result.database_queries!==0||result.provider_calls!==0||
                       (result.reason==='tls_verified')!==result.tls_verified)throw Error('unavailable');
                    const yesNo=value=>value?'да':'нет';
                    output.textContent=reasons[result.reason]+
                        ' Сеть: '+(result.address_family==='none'?'нет адреса':result.address_family.toUpperCase())+
                        '. DNS: '+yesNo(result.dns_resolved)+
                        '. TCP: '+yesNo(result.tcp_connected)+
                        '. TLS: '+yesNo(result.tls_verified)+
                        '. Без входа в базу, без запросов к iiko.';
                }catch(_){if(current())output.textContent='Сверка недоступна. Настройки не изменены.';}
                finally{if(current())button.disabled=false;}
            });
        }

        const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent='Выберите территорию';placeholder.disabled=true;placeholder.selected=true;selector.append(placeholder);
        // Unassigned active points have an explicit, distinct selection.
        const selection=new Map();
        for(const [id,name] of territories){const option=document.createElement('option');option.value='t:'+id;option.textContent=name;selector.append(option);selection.set(option.value,id);}
        function checks(wrapper,values,prefix){
            wrapper.replaceChildren();
            for(const [key,name] of values){const label=document.createElement('label'),input=document.createElement('input');
                input.type='checkbox';input.value=String(key);input.dataset.kind=prefix;label.style.display='block';
                label.append(input,document.createTextNode(' '+name));wrapper.append(label);}
        }
        selector.addEventListener('change',()=>checks($('sl-points'),points.filter(p=>p.territory===selection.get(selector.value)).map(p=>[p.key,p.name]),'restaurant'));
        checks($('sl-days'),['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map((name,i)=>[i+1,name]),'day');
        let revision=0,draftId=null,draftVersion=0,drafts=new Map(),storageReady=false;
        const draftSelect=$('sl-draft-select'),saveButton=$('sl-save');
        const draftOption=(entry)=>{
            const option=document.createElement('option');
            option.value=entry.id;
            option.textContent=(territories.get(entry.plan.territory)||'Территория на сверку')+' · '+entry.plan.restaurants.length+' рест.';
            draftSelect.append(option);
        };
        function changed(){revision++;status.textContent='Выключено · изменения не сохранены';}
        form.addEventListener('change',changed);
        form.addEventListener('input',changed);
        let ambiguousTopic='',ambiguousChat='',linkNeedsReview=false,linkDerived=false;
        const confirmTopic=$('sl-confirm-topic'),confirmGroup=$('sl-confirm-group'),linkInput=$('sl-link'),linkStatus=$('sl-link-status');
        const clearAmbiguity=()=>{ambiguousTopic='';ambiguousChat='';confirmTopic.hidden=true;confirmGroup.hidden=true;linkStatus.textContent='';};
        linkInput.addEventListener('input',()=>{
            if(linkDerived){$('sl-chat').value='';$('sl-topic').value='';linkDerived=false;}
            linkNeedsReview=!!linkInput.value.trim();clearAmbiguity();
            linkStatus.textContent=linkNeedsReview?'Ссылка изменена. Разберите её или очистите поле.':'Ссылка очищена; используются числовые ID.';
        });
        function useManual(){
            linkInput.value='';linkNeedsReview=false;linkDerived=false;clearAmbiguity();
            linkStatus.textContent='Используется ручной числовой маршрут. Telegram не проверялся.';
        }
        $('sl-chat').addEventListener('input',()=>{if(ambiguousTopic&&$('sl-chat').value.trim()===ambiguousChat)return;useManual();$('sl-topic').value='';});
        $('sl-topic').addEventListener('input',()=>{if($('sl-topic').value.trim())useManual();});
        $('sl-parse-link').addEventListener('click',()=>{
            const parsed=parseStoplistsTelegramLink(linkInput.value);
            if(!parsed){linkNeedsReview=true;linkStatus.textContent='В ссылке нет однозначного ID группы. Введите числовые ID вручную; внешний Telegram не открывался.';return;}
            linkNeedsReview=false;linkDerived=true;clearAmbiguity();
            $('sl-chat').value=parsed.chat;$('sl-topic').value=parsed.topic;changed();
            if(parsed.ambiguous){
                ambiguousTopic=parsed.ambiguous;ambiguousChat=parsed.chat;confirmTopic.hidden=false;confirmGroup.hidden=false;
                linkStatus.textContent='Группа: '+parsed.chat+'. Число '+parsed.ambiguous+' может быть сообщением или темой. Подтвердите только если это ID темы.';
            }else linkStatus.textContent='Группа: '+parsed.chat+(parsed.topic?'; тема: '+parsed.topic:'. Без темы.');
        });
        confirmTopic.addEventListener('click',()=>{
            if(!ambiguousTopic||linkNeedsReview||$('sl-chat').value!==ambiguousChat)return;
            const id=ambiguousTopic;clearAmbiguity();$('sl-topic').value=id;changed();
            linkStatus.textContent='ID темы подтверждён вручную: '+id+'. Telegram не проверялся.';
        });
        confirmGroup.addEventListener('click',()=>{
            if(!ambiguousTopic||linkNeedsReview||$('sl-chat').value!==ambiguousChat)return;clearAmbiguity();$('sl-topic').value='';changed();
            linkStatus.textContent='Подтверждена только группа, без темы. Telegram не проверялся.';
        });
        const selected=kind=>Array.from(form.querySelectorAll('input[data-kind="'+kind+'"]:checked'),el=>el.value);
        const readPlan=()=>({territory:selection.get(selector.value),restaurants:selected('restaurant'),
            chat:$('sl-chat').value.trim(),topic:$('sl-topic').value.trim(),time:$('sl-time').value,
            days:selected('day').map(Number),report:$('sl-report').checked,monitor:$('sl-monitor').checked});
        function checkedPlan(){
            const body=readPlan();
            if(linkNeedsReview){status.textContent='Разберите ссылку или очистите её перед проверкой.';return null;}
            if(ambiguousTopic){status.textContent='Подтвердите ID темы или только группу.';return null;}
            if(!body.restaurants.length||body.territory===undefined){
                status.textContent='Выберите территорию и рестораны.';return null;
            }
            if(body.report&&(!body.days.length||!body.time)){
                status.textContent='Для сводки выберите дни и время отчёта.';return null;
            }
            if(!form.reportValidity())return null;
            return body;
        }
        draftSelect.addEventListener('change',()=>{
            if(!storageReady)return;
            const entry=drafts.get(draftSelect.value);
            draftId=entry?.id||null;draftVersion=entry?.revision||0;
            form.reset();linkNeedsReview=false;linkDerived=false;clearAmbiguity();
            const p=entry?.plan;
            selector.value=p&&selection.has('t:'+p.territory)?'t:'+p.territory:'';
            selector.dispatchEvent(new Event('change'));
            if(p){
                for(const input of form.querySelectorAll('input[data-kind="restaurant"]'))input.checked=p.restaurants.includes(input.value);
                for(const input of form.querySelectorAll('input[data-kind="day"]'))input.checked=p.days.includes(Number(input.value));
                $('sl-chat').value=p.chat;$('sl-topic').value=p.topic;$('sl-time').value=p.time;
                $('sl-report').checked=p.report;$('sl-monitor').checked=p.monitor;
            }
            status.textContent=entry?(entry.needs_recheck?'Черновик требует сверки территории и ресторанов · выключено':'Черновик сохранён · выключено'):'Выключено · черновик не сохранён';
        });
        if(data.persistence===true){
            try{
                const {data:stored}=await api('/api/admin/stoplists-draft/list',{});
                if(!current())return;
                if(stored?.active!==false||!Array.isArray(stored.drafts)||stored.drafts.length>100)throw Error('invalid_drafts');
                for(const entry of stored.drafts){
                    if(typeof entry.id!=='string'||!Number.isInteger(entry.revision)||entry.revision<1||!Array.isArray(entry.plan?.restaurants)||!Array.isArray(entry.plan?.days)||drafts.has(entry.id))throw Error('invalid_draft');
                    drafts.set(entry.id,entry);draftOption(entry);
                }
                storageReady=true;
                $('sl-drafts-panel').hidden=false;saveButton.hidden=false;
                $('sl-storage-note').textContent='Можно сохранить черновик. iiko, мониторинг и Telegram-отправка выключены.';
            }catch(_){if(current())$('sl-storage-note').textContent='Хранилище черновиков недоступно. Данные не сохраняются, iiko и Telegram выключены.';}
        }
        form.addEventListener('submit',async e=>{
            e.preventDefault();if(!current())return;
            const body=checkedPlan();if(!body)return;
            const started=++revision,button=form.querySelector('button[type="submit"]');button.disabled=true;
            try{
                const {data:result}=await api('/api/admin/stoplists-draft/validate',body);
                if(!current()||started!==revision)return;
                if(result?.valid!==true||result?.saved!==false||result?.active!==false)throw Error('invalid_result');
                status.textContent='Черновик проверен · не сохранён · мониторинг и отправка выключены.';
            }catch(_){if(current()&&started===revision)status.textContent='Черновик не проверен. Обновите список ресторанов.';}
            finally{if(current())button.disabled=false;}
        });
        saveButton.addEventListener('click',async()=>{
            if(!current()||!storageReady||saveButton.disabled)return;
            const plan=checkedPlan();if(!plan)return;
            if(!draftId){
                if(typeof crypto.randomUUID!=='function'){status.textContent='Сохранение недоступно в этом браузере.';return;}
                draftId=crypto.randomUUID();
            }
            const started=revision,id=draftId,version=draftVersion;
            saveButton.disabled=true;draftSelect.disabled=true;
            try{
                const {data:result}=await api('/api/admin/stoplists-draft/save',{id,revision:version,plan});
                if(!current())return;
                if(result?.saved!==true||result?.active!==false||result.id!==id||result.revision!==version+1)throw Error('invalid_save');
                draftVersion=result.revision;
                const entry={id,revision:draftVersion,plan,needs_recheck:false};
                const old=Array.from(draftSelect.options).find(o=>o.value===id);if(old)old.remove();
                drafts.set(id,entry);draftOption(entry);draftSelect.value=id;
                status.textContent=started===revision?'Черновик сохранён · мониторинг и отправка выключены.':'Предыдущая версия сохранена · текущие изменения не сохранены.';
            }catch(_){if(current())status.textContent='Сохранение не подтверждено. Повторите без изменения или обновите список черновиков.';}
            finally{if(current()){saveButton.disabled=false;draftSelect.disabled=false;}}
        });
    } catch (_) {
        if(active())content.textContent='Стоп-листы пока недоступны.';
    }
}
