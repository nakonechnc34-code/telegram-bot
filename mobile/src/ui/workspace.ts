import { version } from '../../package.json';
import { nativeSession, sessionErrorCode } from '../platform/session.ts';
import type { MobileIdentity, SessionAccess } from '../platform/session.ts';
import type { Publication, Restaurant, WorkspaceData, WorkspaceSection } from '../platform/workspace-data.ts';
import { setTheme, theme, themes } from './theme.ts';
import type { Theme } from './theme.ts';
import { createControlView } from './control.ts';

const container = document.querySelector<HTMLElement>('#workspace')!;
const loginScreen = document.querySelector<HTMLElement>('#login')!;
const navbar = document.querySelector<HTMLElement>('.tabs')!;
const account = document.querySelector<HTMLAnchorElement>('.account-link')!;
const brand = document.querySelector<HTMLAnchorElement>('.wordmark')!;

const navigation = {
  home: ['Главная', 'home'], people: ['Персонал', 'people'], restaurants: ['Рестораны', 'restaurants'],
  standards: ['Стандарты', 'standards'], more: ['Ещё', 'more'],
} as const;
const systems = {
  control: ['CONTROL', 'control'], sales: ['SALES', 'sales'],
  timesheet: ['Табель', 'clock'], personal_timesheet: ['Мой табель', 'clock'],
} as const;
const roles = {
  super_admin: 'Супер-администратор', hr: 'HR', territory: 'Территориальный управляющий',
  shift: 'Управляющий сменой', employee: 'Сотрудник', guest: 'Тайный гость',
};
const eventNames: Record<string, string> = {
  check_assigned: 'Назначена проверка', check_overdue: 'Просрочена проверка',
  task_assigned: 'Назначена задача', task_overdue: 'Просрочена задача',
  task_critical: 'Критическая задача', haccp_deviation: 'Отклонение HACCP',
};
const taskStates: Record<string, string> = { new: 'Новая', in_progress: 'В работе', review: 'На проверке' };
const day = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long', timeZone: 'Europe/Moscow' });
const rubles = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB', maximumFractionDigits: 0 });

type Tab = keyof typeof navigation;
type System = keyof typeof systems;
type Screen = WorkspaceSection | 'more' | 'schedule';
const entries = <T extends object>(record: T) => Object.keys(record) as (keyof T)[];

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className = '', text?: string) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name: string) {
  const node = el('span', 'icon i-' + name);
  node.setAttribute('aria-hidden', 'true');
  return node;
}

function link(key: Screen, label: string, glyph: string, className = 'action-link') {
  const anchor = el('a', className);
  anchor.href = '#' + key;
  anchor.append(icon(glyph), el('span', '', label));
  return anchor;
}

function heading(title: string, subtitle?: string) {
  const group = el('header', 'page-heading');
  const h1 = el('h1', '', title);
  h1.tabIndex = -1;
  group.append(h1);
  if (subtitle) group.append(el('p', 'muted', subtitle));
  return group;
}

function section(title: string, glyph: string, ...content: HTMLElement[]) {
  const group = el('section', 'section');
  const h2 = el('h2', 'section-heading');
  h2.append(icon(glyph), el('span', '', title));
  group.append(h2, ...content);
  return group;
}

function panel(message: string, className = '') {
  return el('p', 'card notice ' + className, message);
}

function line(title: string, subtitle?: string, chip?: string) {
  const row = el('li', 'row');
  const text = el('div', 'row-text');
  text.append(el('strong', '', title));
  if (subtitle) text.append(el('span', 'muted', subtitle));
  row.append(text);
  if (chip) row.append(el('span', 'chip', chip));
  return row;
}

function list<T>(items: T[], render: (item: T) => HTMLElement, empty: string) {
  if (!items.length) return panel(empty);
  const ul = el('ul', 'card rows');
  ul.append(...items.map(render));
  return ul;
}

function date(value: string | null) {
  return value ? day.format(new Date(value)) : '';
}

function publication(item: Publication, lead = false) {
  const card = el('article', 'card publication' + (lead ? ' news-lead' : ''));
  const toggle = el('button', 'publication-toggle');
  toggle.type = 'button';
  toggle.setAttribute('aria-label', item.title);
  toggle.setAttribute('aria-expanded', 'false');
  const body = el('span', 'publication-summary');
  const meta = [item.category, date(item.date)].filter(Boolean).join(' · ');
  if (meta) body.append(el('span', 'publication-meta', meta));
  body.append(el('strong', '', item.title));
  if (lead && item.body) body.append(el('span', 'news-preview', item.body.slice(0, 144) + (item.body.length > 144 ? '…' : '')));
  toggle.append(body, icon('arrow'));
  const text = el('p', 'publication-text', item.body || 'Текст недоступен.');
  text.hidden = true;
  toggle.addEventListener('click', () => {
    text.hidden = !text.hidden;
    toggle.setAttribute('aria-expanded', String(!text.hidden));
  });
  card.append(toggle, text);
  return card;
}

function moduleLinks(identity: MobileIdentity, compact = false) {
  const group = el('div', compact ? 'system-grid' : 'card link-list');
  for (const key of entries(systems)) {
    if (identity.modules[key] && (key !== 'personal_timesheet' || !identity.modules.timesheet)) {
      const [label, glyph] = systems[key];
      group.append(link(key, label, glyph));
    }
  }
  return group.childElementCount ? group : panel('Рабочие системы пока недоступны.');
}

function restaurantList(items: Restaurant[]) {
  return list(items, item => line(item.name, item.address), 'Нет доступных ресторанов.');
}

function renderHome(data: WorkspaceData['home'], identity: MobileIdentity) {
  const elements: HTMLElement[] = [];
  const news = data.news.map((item, index) => publication(item, index === 0));
  elements.push(section('Новости компании', 'news', ...(news.length ? news : [panel('Опубликованных новостей пока нет.')])));
  const shift = el('div', 'card shift-card');
  shift.append(el('p', 'muted', 'График смен ещё не подключён.'), link('schedule', 'Личное расписание', 'arrow'));
  elements.push(section('Ближайшая смена', 'clock', shift));
  if (data.tasks) {
    elements.push(section('Актуальные задачи', 'control', list(data.tasks, task => line(
      task.title, [task.restaurant, date(task.due_at)].filter(Boolean).join(' · '),
      task.critical ? 'Срочно' : taskStates[task.status],
    ), 'Активных задач нет.')));
  }
  if (data.notifications) {
    elements.push(section('Уведомления', 'bell', list(data.notifications, notice => line(
      eventNames[notice.kind] ?? 'Событие CONTROL', notice.restaurant + ' · ' + date(notice.created_at),
      notice.read ? undefined : 'Новое',
    ), 'Новых событий нет.')));
  }
  elements.push(section('Быстрый доступ', 'more', moduleLinks(identity, true)));
  if (data.metrics) {
    const metrics = el('div', 'metric-grid');
    for (const [label, value] of [['Открытые рестораны', data.metrics.restaurants], ['Сотрудники', data.metrics.people]] as const) {
      const tile = el('div', 'card metric');
      tile.append(el('strong', '', String(value)), el('span', 'muted', label));
      metrics.append(tile);
    }
    elements.push(section('Рабочие показатели', 'sales', metrics));
  }
  return elements;
}

const screenData = {
  home: renderHome,
  people: (data: WorkspaceData['people']) => [list(data.people, person => line(
    person.name, [person.position, person.restaurant].filter(Boolean).join(' · '),
  ), 'Нет сотрудников в доступных ресторанах.')],
  restaurants: (data: WorkspaceData['restaurants']) => [restaurantList(data.restaurants)],
  standards: (data: WorkspaceData['standards']) => data.standards.length
    ? data.standards.map(item => publication(item)) : [panel('Нет опубликованных стандартов.')],
  control: (data: WorkspaceData['control']) => [list(data.checks, check => line(
    check.title, check.restaurant + ' · ' + date(check.due_at), check.complete ? 'Завершена' : 'В работе',
  ), 'Доступных проверок нет.')],
  sales: (data: WorkspaceData['sales']) => [section('Выручка за 7 дней', 'sales',
    panel(data.revenue === null ? 'Продаж за период нет.' : rubles.format(data.revenue), 'revenue'),
    el('p', 'muted period', date(data.from) + ' — ' + date(data.to)),
  ), section('Открытые рестораны', 'restaurants', restaurantList(data.restaurants))],
  timesheet: (data: WorkspaceData['timesheet']) => [restaurantList(data.restaurants), link('personal_timesheet', 'Мой табель', 'clock')],
  personal_timesheet: (data: WorkspaceData['personal_timesheet']) => [list(data.entries,
    entry => line(entry.restaurant, new Intl.NumberFormat('ru-RU').format(entry.hours) + ' ч'),
    'За текущий месяц пока нет утверждённых часов.',
  )],
} satisfies { [K in WorkspaceSection]: (data: WorkspaceData[K], identity: MobileIdentity) => HTMLElement[] };

function contentFor<K extends WorkspaceSection>(screen: K, data: WorkspaceData[K], identity: MobileIdentity) {
  const render = screenData[screen] as (data: WorkspaceData[K], identity: MobileIdentity) => HTMLElement[];
  return render(data, identity);
}

function more(identity: MobileIdentity) {
  const chooser = el('fieldset', 'theme-options');
  chooser.append(Object.assign(el('legend', '', 'Тема оформления'), { className: 'visually-hidden' }));
  for (const value of entries(themes)) {
    const label = el('label', 'theme-choice');
    const radio = el('input');
    radio.type = 'radio';
    radio.name = 'appearance';
    radio.value = value;
    radio.checked = theme === value;
    radio.setAttribute('aria-label', themes[value]);
    radio.addEventListener('change', () => setTheme(radio.value as Theme));
    label.append(radio, el('span', '', themes[value]));
    chooser.append(label);
  }

  return [
    section('Доступные системы', 'more', moduleLinks(identity)),
    section('Личный кабинет', 'clock', link('schedule', 'Личное расписание', 'clock')),
    section('Настройки приложения', 'standards', chooser),
    el('p', 'version', 'Версия приложения ' + version),
  ];
}

function permitted(identity: MobileIdentity, screen: string): screen is Screen {
  if (identity.role === 'guest') return screen === 'control' && identity.modules.control;
  if (screen === 'more' || screen === 'schedule') return identity.modules.workspace;
  if (Object.hasOwn(identity.sections, screen)) return identity.sections[screen as keyof MobileIdentity['sections']];
  return Object.hasOwn(systems, screen) && identity.modules[screen as System];
}

export function createWorkspace(onLogout: () => void, onUnauthorized: () => void) {
  let identity: MobileIdentity | null = null;
  let access: SessionAccess | null = null;
  let view: Screen | null = null;
  let controlPath = '';
  let revision = 0;
  const control = createControlView(() => access?.access_token ?? null, () => identity, onUnauthorized);

  async function load<K extends WorkspaceSection>(screen: K, profile: MobileIdentity, token: SessionAccess, target: HTMLElement) {
    const pending = ++revision;
    const loading = panel('Загрузка…', 'loading');
    loading.setAttribute('role', 'status');
    target.replaceChildren(loading);
    target.setAttribute('aria-busy', 'true');
    try {
      const data = await nativeSession!.workspace({ access_token: token.access_token, section: screen });
      if (pending === revision) target.replaceChildren(...contentFor(screen, data, profile));
    } catch (error) {
      if (pending !== revision) return;
      const code = sessionErrorCode(error);
      if (code === 'invalid_session' || code === 'forbidden') {
        target.replaceChildren(panel(code === 'forbidden' ? 'Доступ к разделу изменился.' : 'Проверяем сессию…'));
        onUnauthorized();
        return;
      }
      const message = panel(code === 'network' ? 'Нет сети. Проверьте подключение.' : 'Не удалось загрузить данные.');
      message.setAttribute('role', 'status');
      const retry = el('button', 'secondary', 'Повторить');
      retry.addEventListener('click', () => void load(screen, profile, token, target));
      target.replaceChildren(message, retry);
    } finally {
      if (pending === revision) target.removeAttribute('aria-busy');
    }
  }

  function show(moveFocus = false, force = false) {
    loginScreen.hidden = !!identity;
    container.hidden = !identity;
    const profile = identity;
    const token = access;
    const guest = profile?.role === 'guest';
    navbar.hidden = !profile || guest;
    account.hidden = !profile || guest;
    brand.href = profile ? guest ? '#control' : '#home' : '#login';
    if (!profile || !token) {
      control.clear();
      revision++;
      view = null;
      container.replaceChildren();
      navbar.replaceChildren();
      account.textContent = '';
      return;
    }
    const requested = location.hash.slice(1);
    const subroute = requested.startsWith('control/') && profile.modules.control ? requested.slice(8) : '';
    const requestedScreen = subroute ? 'control' : requested;
    const fallback = profile.modules.workspace ? 'home' : profile.modules.control ? 'control' : null;
    const screen = permitted(profile, requestedScreen) ? requestedScreen : fallback;
    if (view === screen && !force && (screen !== 'control' || subroute === controlPath)) return;
    controlPath = subroute;
    if (!profile.modules.control) control.clear();
    else if (screen !== 'control') control.detach();
    view = screen;
    revision++;
    account.textContent = profile.profile.display_name.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join('').toLocaleUpperCase('ru');
    navbar.replaceChildren();
    if (!guest && screen !== null) {
      for (const key of entries(navigation)) {
        if (!permitted(profile, key)) continue;
        const [label, glyph] = navigation[key];
        const tab = link(key, label, glyph, 'tab');
        const parent: Tab = screen === 'schedule' || Object.hasOwn(systems, screen) ? 'more' : screen as Tab;
        if (key === parent) tab.setAttribute('aria-current', 'page');
        navbar.append(tab);
      }
    }
    container.replaceChildren();
    if (moveFocus) window.scrollTo(0, 0);
    if (screen === null) {
      container.append(heading('Тайный гость'), panel('Нет доступных рабочих разделов.'));
    } else if (screen === 'home') {
      const hero = heading(profile.profile.display_name, roles[profile.role]);
      hero.className = 'hero';
      hero.prepend(el('span', 'greeting', 'Здравствуйте'));
      container.append(hero);
    } else {
      if (!guest && (screen === 'schedule' || Object.hasOwn(systems, screen))) container.append(link('more', 'К разделу «Ещё»', 'back', 'back-link'));
      const name = screen === 'schedule' ? 'Личное расписание'
        : Object.hasOwn(systems, screen) ? systems[screen as System][0]
        : navigation[screen as Tab][0];
      container.append(heading(name, screen === 'more' ? profile.profile.display_name : undefined));
    }
    if (screen === 'more') container.append(...more(profile));
    else if (screen === 'schedule') container.append(panel('График рабочих смен ещё не подключён.'));
    else if (screen !== null) {
      const target = el('div', 'screen-content');
      container.append(target);
      if (screen === 'control') control.show(target, subroute);
      else void load(screen, profile, token, target);
    }
    if (guest || screen === 'more') {
      const logout = el('button', 'secondary logout', 'Выйти из аккаунта');
      logout.addEventListener('click', onLogout);
      container.append(logout);
    }
    if (moveFocus) container.querySelector('h1')?.focus({ preventScroll: true });
  }

  return {
    show,
    hasPendingControlChanges: control.hasLocalChanges,
    setIdentity(profile: MobileIdentity | null, token: SessionAccess | null, focus = false) {
      const changed = JSON.stringify(identity) !== JSON.stringify(profile) || access !== token;
      identity = profile;
      access = token;
      show(focus, changed);
    },
  };
}
