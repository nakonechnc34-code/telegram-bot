import '../ui/shell.css';

const views = new Map(
  [...document.querySelectorAll<HTMLElement>('.view')].map(view => [view.id, view]),
);
const tabs = document.querySelectorAll<HTMLAnchorElement>('.tabs a');

function showView(moveFocus: boolean) {
  const requested = location.hash.slice(1);
  const current = views.has(requested) ? requested : 'login';
  for (const [id, view] of views) {
    view.hidden = id !== current;
  }
  for (const tab of tabs) {
    if (tab.hash === '#' + current) {
      tab.setAttribute('aria-current', 'page');
    } else {
      tab.removeAttribute('aria-current');
    }
  }
  if (moveFocus) {
    views.get(current)?.querySelector('h1')?.focus();
  }
}

document.getElementById('login-form')?.addEventListener('submit', event => event.preventDefault());
window.addEventListener('hashchange', () => showView(true));
showView(false);
