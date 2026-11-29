// Mobile CONTROL is an operational client. Desktop remains the management workspace.
// This is a presentation restriction; server-side role and restaurant authorization remain authoritative.
(() => {
  const app = document.getElementById('app');
  const nav = app.querySelector('.mobile-nav');
  const more = document.getElementById('mobileMore');
  const aside = app.querySelector('aside');
  const title = document.getElementById('title');
  const mobile = matchMedia('(max-width:650px)');
  const allowed = new Set(['checks', 'tasks', 'logout']);
  const close = () => {
    app.classList.remove('menu-open');
    more.setAttribute('aria-expanded', 'false');
  };
  function sync() {
    for (const button of nav.querySelectorAll('[data-target]')) {
      const target = document.getElementById(button.dataset.target);
      const hidden = !allowed.has(target.id) || target.hidden || target.disabled;
      if (button.hidden !== hidden) button.hidden = hidden;
      const active = mobile.matches && !app.hidden && !hidden &&
        ((target.id === 'checks' && !document.getElementById('checksPanel').hidden) ||
         (target.id === 'tasks' && !document.getElementById('tasksPanel').hidden));
      button.classList.toggle('active', active);
      if (active) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    }
    if (app.hidden || !mobile.matches) { close(); return; }
    const checks = document.getElementById('checks');
    if (!checks.hidden && !checks.disabled &&
        (!['Проверки', 'Задачи'].includes(title.textContent) ||
         (document.getElementById('checksPanel').hidden && document.getElementById('tasksPanel').hidden))) checks.click();
  }
  for (const button of nav.querySelectorAll('[data-target]')) {
    button.addEventListener('click', () => {
      const target = document.getElementById(button.dataset.target);
      if (!mobile.matches || !allowed.has(target.id) || target.hidden || target.disabled) return;
      close();
      target.click();
      sync();
    });
  }
  more.addEventListener('click', () => {
    if (!mobile.matches) return;
    more.setAttribute('aria-expanded', String(app.classList.toggle('menu-open')));
  });
  aside.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button) return;
    if (mobile.matches && !allowed.has(button.id)) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
    close();
  }, true);
  document.addEventListener('keydown', event => { if (event.key === 'Escape') close(); });
  const observer = new MutationObserver(sync);
  observer.observe(app, {attributes:true, attributeFilter:['hidden']});
  observer.observe(aside, {subtree:true, attributes:true, attributeFilter:['hidden','disabled']});
  observer.observe(title, {childList:true, characterData:true, subtree:true});
  for (const id of ['checksPanel','tasksPanel']) observer.observe(document.getElementById(id), {attributes:true, attributeFilter:['hidden']});
  mobile.addEventListener('change', sync);
  sync();
})();
