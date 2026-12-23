/* Desktop-only same-point identity reconciliation. Server authority is mandatory. */
const iikoSamePointReview = (() => {
    const prefix = '/api/admin/iiko-identity-review/same-point/';
    const uid = /^[1-9][0-9]{0,18}$/;
    const validId = v => typeof v === 'string' && uid.test(v) && BigInt(v) <= 9223372036854775807n;
    const validHandle = v => typeof v === 'string' && v.length >= 24 && v.length <= 2048 &&
        /^[A-Za-z0-9._~=-]+$/.test(v);
    function mount(host, restaurant, session, isLive) {
        const node = (tag, text, cls) => {
            const n = document.createElement(tag);
            if (text) n.textContent = text;
            if (cls) n.className = cls;
            return n;
        };
        const root = node('section','','card iiko-identity-review');
        root.append(node('h3','Добавить точную привязку iiko'),
            node('p','Только действующие сотрудники выбранного ресторана, которых ещё нет в карте. Сверка не меняет явки, график или карточки.'));
        const load = node('button','Показать сотрудников без привязки','btn btn--ghost');
        const label = node('label','Сотрудник без привязки');
        const staff = node('select','','form-input');
        staff.id = 'iiko-same-point-staff'; label.htmlFor = staff.id;
        const verify = node('button','Проверить одного в iiko','btn btn--primary');
        const approve = node('button','Подтвердить привязку','btn btn--primary');
        const status = node('p','','form-hint');
        status.setAttribute('aria-live','polite');
        status.id = 'iiko-same-point-status';
        [load,verify,approve].forEach(b=>b.type='button');
        const actions = node('div','','iiko-identity-actions');
        actions.append(load,verify);
        root.append(label,staff,actions,status); host.append(root);
        let epoch=0, busy=false, people=[], candidate=null, timer=null, closed=false;
        const live = (v,k) => !closed && isLive() && session===getToken() &&
            ME?.is_super_admin===true && root.isConnected && v===epoch && restaurant.value===k;
        function discard() {
            candidate=null;
            if(timer!==null) { clearTimeout(timer); timer=null; }
        }
        function controls() {
            load.disabled=busy||!restaurant.value;
            staff.disabled=busy||!people.length;
            verify.disabled=busy||!people.includes(staff.value);
            // A disabled .btn may still have CSS display:inline-flex. Before evidence exists,
            // keep the confirmation control out of the DOM/focus/accessibility tree entirely.
            if(candidate && !approve.isConnected)actions.append(approve);
            else if(!candidate && approve.isConnected)approve.remove();
            approve.disabled=busy||!candidate||candidate.expires<=Date.now();
        }
        function setPeople(rows) {
            people=rows.map(r=>r.wokker_user_id);
            const blank=node('option','Выбери сотрудника'); blank.value='';
            staff.replaceChildren(blank);
            for(const r of rows) {
                const opt=node('option',r.display_name);opt.value=r.wokker_user_id;staff.append(opt);
            }
            controls();
        }
        function reset() { epoch++;busy=false;discard();status.textContent='';setPeople([]); }
        function changedStaff() {
            epoch++;busy=false;discard();status.textContent='';controls();
        }
        restaurant.addEventListener('change',reset);
        staff.addEventListener('change',changedStaff);
        const messages = {
            no_eligible:'Нет действующих сотрудников без привязки в этом ресторане.',
            not_found:'Точного подтверждённого совпадения нет. Это не значит, что сотрудник не выходил.',
            ambiguous:'Найден неоднозначный результат. Привязка не предлагается.',
            conflict:'Обнаружен конфликт. Не переносите карточку и не создавайте дубликат.',
            waiting:'Лимит iiko занят. Повторите вручную позже: автоповтора нет.',
            unavailable:'Сверка недоступна. Данные не подтверждены.',
            recheck:'Данные изменились. Нужно заново проверить сотрудника.'
        };
        function message(v) { return Object.hasOwn(messages,v)?messages[v]:messages.unavailable; }
        load.addEventListener('click',async()=>{
            if(load.disabled) return;
            reset(); const v=epoch,k=restaurant.value; busy=true;controls();
            status.textContent='Проверяем карточки выбранного ресторана…';
            try {
                const data=await api(prefix+'staff',{restaurant:k});
                if(!live(v,k))return;
                const rows=data?.items;
                if(data?.status==='no_eligible'){status.textContent=messages.no_eligible;return;}
                if(!Array.isArray(rows)||rows.length>100||rows.some(r=>!validId(r?.wokker_user_id)||
                    typeof r.display_name!=='string'||!r.display_name.trim()||r.display_name.length>250)||
                    new Set(rows.map(r=>r.wokker_user_id)).size!==rows.length) throw Error();
                setPeople(rows);status.textContent=rows.length?'Выбери сотрудника. Запрос к iiko ещё не выполнялся.':messages.no_eligible;
            } catch { if(live(v,k)) status.textContent=messages.unavailable; }
            finally { if(live(v,k)){busy=false;controls();} }
        });
        verify.addEventListener('click',async()=>{
            if(verify.disabled)return;
            discard();const v=++epoch,k=restaurant.value,id=staff.value;busy=true;controls();
            status.textContent='Проверяем один табельный номер в iiko…';
            try {
                const data=await api(prefix+'verify',{restaurant:k,wokker_user_id:id});
                if(!live(v,k)||staff.value!==id)return;
                if(data?.status!=='verified'){status.textContent=message(data?.status);return;}
                const expires=Date.parse(data.expires_at);
                if(!validHandle(data.review_handle)||typeof data.expires_at!=='string'||
                    !Number.isFinite(expires)||expires<=Date.now()||expires-Date.now()>15*60000)throw Error();
                candidate={handle:data.review_handle,expires,id,k};
                status.textContent='Найдено точное уникальное совпадение в этой организации. Подтверди добавление привязки отдельно.';
                timer=setTimeout(()=>{if(live(v,k)&&candidate){discard();status.textContent=messages.recheck;controls();}},
                    expires-Date.now());
            } catch { if(live(v,k))status.textContent=messages.unavailable; }
            finally { if(live(v,k)){busy=false;controls();} }
        });
        approve.addEventListener('click',async()=>{
            if(approve.disabled||!candidate)return;
            const {handle,expires,id,k}=candidate;
            if(expires<=Date.now()||k!==restaurant.value||id!==staff.value){discard();controls();return;}
            discard();const v=++epoch;busy=true;controls();
            status.textContent='Подтверждаем только эту привязку…';
            try {
                const data=await api(prefix+'approve',{restaurant:k,wokker_user_id:id,review_handle:handle});
                if(!live(v,k)||staff.value!==id)return;
                if(data?.status!=='approved'){status.textContent=message(data?.status);return;}
                setPeople([]);status.textContent='Проверенная привязка сохранена. Фактические явки зависят от источника и отдельно проверяются.';
            } catch { if(live(v,k))status.textContent='Подтверждение не проверено. Обнови список и проверь состояние.'; }
            finally { if(live(v,k)){busy=false;controls();} }
        });
        setPeople([]);
        return ()=>{ closed=true; reset();restaurant.removeEventListener('change',reset); };
    }
    return {mount};
})();
