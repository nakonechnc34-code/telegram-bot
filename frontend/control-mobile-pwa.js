(()=>{'use strict';
const $=id=>document.getElementById(id);
let prompt=null;
const standalone=matchMedia('(display-mode: standalone)').matches||navigator.standalone===true;
const ios=/iPad|iPhone|iPod/.test(navigator.userAgent)||navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1;
function status(){const x=$('connectionNotice');x.hidden=navigator.onLine;x.textContent='Нет интернета. Ответы текущей проверки остаются в открытом окне. Не закрывайте приложение до синхронизации.'}
window.addEventListener('online',status);window.addEventListener('offline',status);status();
function show(){if(!standalone&&!sessionStorage.getItem('control_install_dismissed'))$('installNotice').hidden=false}
window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();prompt=e;show()});
if(ios)show();
$('installControl').onclick=async()=>{if(prompt){const event=prompt;prompt=null;try{await event.prompt();const choice=await event.userChoice;if(choice.outcome==='accepted')$('installNotice').hidden=true}catch{ $('installHelp').hidden=false;$('installHelp').textContent='Используйте меню браузера для установки.'}}else{$('installHelp').hidden=false;$('installHelp').textContent=ios?'В Safari нажмите «Поделиться», затем «На экран Домой».':'Откройте меню браузера и выберите установку приложения.'}};
$('dismissInstall').onclick=()=>{sessionStorage.setItem('control_install_dismissed','1');$('installNotice').hidden=true};
window.addEventListener('appinstalled',()=>{$('installNotice').hidden=true;prompt=null});
if('serviceWorker' in navigator&&window.isSecureContext&&/^\/control\/mobile\/?$/.test(location.pathname)){
 navigator.serviceWorker.register('/control-mobile-sw.js',{scope:'/control/mobile',updateViaCache:'none'}).catch(()=>{});
}
})();