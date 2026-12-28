"use strict";
// Configuration rehearsal only. No persistence, provider access or delivery.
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
          '<p><strong>В разработке · выключено</strong></p><p>Учебная настройка маршрута. Данные не сохраняются, iiko и Telegram не подключены.</p>'+
          '<form id="stoplists-draft-form" autocomplete="off">'+
          '<div class="form-group"><label for="sl-territory">Территория</label><select id="sl-territory" class="form-input" required></select></div>'+
          '<fieldset class="form-group"><legend>Рестораны</legend><div id="sl-points"></div></fieldset>'+
          '<div class="form-group"><label for="sl-chat">ID группы Telegram</label><input id="sl-chat" class="form-input" type="text" inputmode="text" maxlength="17" pattern="-[1-9][0-9]{0,15}" required placeholder="-100…"></div>'+
          '<div class="form-group"><label for="sl-topic">ID темы (необязательно)</label><input id="sl-topic" class="form-input" inputmode="numeric" maxlength="10" pattern="[1-9][0-9]{0,9}"></div>'+
          '<p><label><input id="sl-monitor" type="checkbox"> Мгновенные уведомления (план)</label></p><p>Постановка и снятие стопа по выбранным ресторанам.</p>'+
          '<p><label><input id="sl-report" type="checkbox"> Сводный стоп-лист по расписанию (план)</label></p><p>Одна общая сводка текущих стоп-листов всех выбранных ресторанов.</p>'+
          '<div class="form-group"><label for="sl-time">Время отчёта, МСК</label><input id="sl-time" type="time" class="form-input" value="10:00"></div>'+
          '<fieldset class="form-group"><legend>Дни отчёта</legend><div id="sl-days"></div></fieldset>'+
          '<p>Желаемая резервная сверка источника: каждые 5 минут, не интервал отправки. Возможность и лимиты iiko ещё проверяются; мгновенная доставка не подтверждена.</p>'+
          '<button class="btn btn--primary" type="submit">Проверить черновик</button>'+
          '<p id="sl-status" role="status">Выключено · черновик не сохранён</p></form></section>';
        const selector=$('sl-territory'),form=$('stoplists-draft-form'),status=$('sl-status');
        const current=()=>active()&&form.isConnected;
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
        let revision=0;
        form.addEventListener('change',()=>{revision++;status.textContent='Выключено · черновик не сохранён';});
        form.addEventListener('input',()=>{revision++;status.textContent='Выключено · черновик не сохранён';});
        form.addEventListener('submit',async e=>{
            e.preventDefault();if(!current())return;
            const selected=kind=>Array.from(form.querySelectorAll('input[data-kind="'+kind+'"]:checked'),el=>el.value);
            const body={territory:selection.get(selector.value),restaurants:selected('restaurant'),
                chat:$('sl-chat').value.trim(),topic:$('sl-topic').value.trim(),time:$('sl-time').value,
                days:selected('day').map(Number),report:$('sl-report').checked,monitor:$('sl-monitor').checked};
            if(!body.restaurants.length||body.territory===undefined){
                status.textContent='Выберите территорию и рестораны.';return;
            }
            if(body.report&&(!body.days.length||!body.time)){
                status.textContent='Для сводки выберите дни и время отчёта.';return;
            }
            const started=++revision,button=form.querySelector('button[type="submit"]');button.disabled=true;
            try{
                const {data:result}=await api('/api/admin/stoplists-draft/validate',body);
                if(!current()||started!==revision)return;
                if(result?.valid!==true||result?.saved!==false||result?.active!==false)throw Error('invalid_result');
                status.textContent='Черновик проверен · не сохранён · мониторинг и отправка выключены.';
            }catch(_){if(current()&&started===revision)status.textContent='Черновик не проверен. Обновите список ресторанов.';}
            finally{if(current())button.disabled=false;}
        });
    } catch (_) {
        if(active())content.textContent='Стоп-листы пока недоступны.';
    }
}
