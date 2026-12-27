'use strict';
const byId=id=>document.getElementById(id);
const form=byId('first-login'), status=byId('status'), open=byId('open');
const endpoint='/api/portal/first-login-challenge';
let completed=false;
async function check(){
    try{
        const res=await fetch(endpoint,{credentials:'same-origin',cache:'no-store'});
        if(!res.ok || (await res.json()).ok!==true) throw Error();
        form.hidden=false;
        status.textContent='';
    }catch{
        status.textContent='Время для обновления пароля истекло или вход недоступен. Войдите заново.';
        form.hidden=true;
    }
}
form.addEventListener('submit',async e=>{
    e.preventDefault();
    const next=byId('permanent'), confirm=byId('confirm'),button=byId('submit');
    if(button.disabled || form.hidden) return;
    if(next.value!==confirm.value){status.textContent='Новые пароли не совпадают.';confirm.focus();return;}
    button.disabled=true;
    status.textContent='Сохраняем…';
    try{
        const res=await fetch(endpoint,{method:'POST',credentials:'same-origin',cache:'no-store',
            headers:{'Content-Type':'application/json'},body:JSON.stringify({new_password:next.value})});
        if(res.ok && (await res.json()).ok===true){
            completed=true;
            document.querySelector("main").classList.add("complete");
            form.reset();form.hidden=true;
            status.textContent='Пароль установлен. Теперь можно продолжить работу в Wokker.';
            open.textContent='Продолжить работу';
            open.focus();
        }else if(res.status===401){
            form.hidden=true;
            status.textContent='Время для обновления пароля истекло. Войдите заново.';
        }else{
            status.textContent=({400:'Новый пароль должен отличаться от текущего и содержать не менее 12 символов.',
                429:'Слишком много попыток. Попробуйте чуть позже.'})[res.status] || 'Не удалось сохранить пароль. Попробуйте ещё раз.';
        }
    }catch{
        status.textContent='Не удалось связаться с порталом. Попробуйте ещё раз.';
    }finally{
        form.reset();button.disabled=false;
    }
});
open.addEventListener('click',async e=>{
    if(completed) return;
    e.preventDefault();
    try { await fetch(endpoint,{method:'DELETE',credentials:'same-origin',cache:'no-store'}); }
    finally { location.assign('/'); }
});
window.addEventListener('pagehide',()=>form.reset());
window.addEventListener('pageshow',e=>{if(e.persisted && !completed)check();});
check();
