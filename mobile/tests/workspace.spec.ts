import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import type { MobileIdentity, MobileRole } from '../src/platform/session.ts';
import type { WorkspaceData } from '../src/platform/workspace-data.ts';

const menu = ['Главная', 'Персонал', 'Рестораны', 'Стандарты', 'Ещё'];
const roles: [MobileRole, string[]][] = [
  ['super_admin', menu], ['hr', menu], ['territory', menu], ['shift', menu],
  ['employee', ['Главная', 'Стандарты', 'Ещё']], ['guest', []],
];
const restaurants = [{ name: 'ВОККЕР · Центральный', address: 'Москва, Центральный район' }];
const news = [{ title: 'Обновление стандартов открытия', body: 'В разделе «Стандарты» опубликована памятка по открытию ресторана.',
  date: '2026-12-03T09:00:00Z', category: null }];
const sample: WorkspaceData = {
  home: {
    news, tasks: [{ title: 'Проверить подготовку зала', restaurant: restaurants[0].name, status: 'new', critical: false, due_at: '2026-12-04T11:00:00Z' }],
    notifications: [{ kind: 'check_assigned', restaurant: restaurants[0].name, created_at: '2026-12-03T11:00:00Z', read: false }],
    metrics: { restaurants: 1, people: 2 },
  },
  people: { people: [{ name: 'Сотрудник А', position: 'Кассир', restaurant: restaurants[0].name },
    { name: 'Сотрудник Б', position: 'Повар', restaurant: restaurants[0].name }] },
  restaurants: { restaurants },
  standards: { standards: [{ ...news[0], title: 'Открытие ресторана', category: 'Операции', body: 'Подготовьте зал и проверьте кассу перед открытием.' }] },
  control: { checks: [{ title: 'Проверка готовности ресторана', due_at: '2026-12-04T11:00:00Z', restaurant: restaurants[0].name, complete: false }] },
  sales: { restaurants, revenue: 155000, from: '2026-11-27', to: '2026-12-03' },
  timesheet: { restaurants: [...restaurants, { name: 'Офис', address: '' }] },
  personal_timesheet: { month: '2026-12-01', entries: [{ restaurant: restaurants[0].name, hours: 40 }] },
};

async function capture(page: Page, name: string) {
  const output = process.env.WOKKER_BROWSER_SCREENSHOTS;
  if (output) await page.screenshot({path: output + '/' + name + '.png', scale: 'css'});
}

async function signInFixture(page: Page, role: MobileRole, scenario = 'default') {
  const guest = role === 'guest';
  const manager = !guest && role !== 'employee';
  const identity: MobileIdentity = {
    role, profile: { display_name: guest ? 'Тайный гость' : 'Мария Иванова' },
    modules: { workspace: !guest, control: role !== 'employee' && scenario !== 'control_denied', sales: role === 'super_admin' || role === 'territory',
      timesheet: ['super_admin', 'hr', 'territory'].includes(role), personal_timesheet: !guest },
    sections: { home: !guest, people: manager, restaurants: manager, standards: !guest },
    restaurants: { control: [], sales: [], timesheet: [] },
  };
  const data = structuredClone(sample);
  if (!identity.modules.control) {
    delete data.home.tasks;
    delete data.home.notifications;
  }
  if (!manager) delete data.home.metrics;
  if (scenario === 'empty') {
    data.home.news = [];
    data.home.tasks = [];
    data.home.notifications = [];
  }
  await page.addInitScript(({ identity, data, scenario }) => {
    type Method = 'login' | 'refresh' | 'me' | 'workspace' | 'logout' | 'control';
    const calls: string[] = [];
    let attempts = 0;
    Object.assign(window, {
      androidBridge: {}, fixtureCalls: calls,
      Capacitor: {
        PluginHeaders: [{ name: 'MobileSession', methods: ['refresh', 'me', 'workspace', 'logout', 'login', 'control'].map(name => ({ name, rtype: 'promise' })) }],
        async nativePromise(_plugin: string, method: Method, input?: { section: keyof WorkspaceData }) {
          if (method === 'refresh' && scenario === 'signed_out') return { signed_out: true };
          if (method === 'refresh' || method === 'login') return { access_token: 'fixture', expires_in: 900 };
          if (method === 'me') return identity;
          if (method === 'logout') return { server_revoked: true };
          if (method === 'control') return { checks: [{ id: 713, definition: { title: data.control.checks[0].title, sections: [] },
            restaurant_key: 'demo', restaurant_name: data.control.checks[0].restaurant, due_at: data.control.checks[0].due_at,
            completed_at: null, can_complete: true }] };
          if (!input) throw new Error('section required');
          calls.push(input.section);
          if (input.section === 'home' && attempts++ === 0 && scenario !== 'default' && scenario !== 'empty') {
            await new Promise(resolve => setTimeout(resolve, 1000));
            throw { code: scenario };
          }
          return data[input.section];
        },
      },
    });
  }, { identity, data, scenario });
  await page.goto('/');
}

for (const [role, tabs] of roles) {
  test(`role ${role} only sees its sections`, async ({ page }) => {
    await signInFixture(page, role);
    const navigation = page.getByRole('navigation');
    if (role === 'guest') {
      await expect(page.getByRole('heading', { name: 'CONTROL' })).toBeVisible();
      await expect(page.getByText('Проверка готовности ресторана')).toBeVisible();
      await expect(navigation).toBeHidden();
      await page.goto('/#more');
      await expect(page.getByRole('heading', { name: 'CONTROL' })).toBeVisible();
      await expect(page.getByText('Доступные системы')).toHaveCount(0);
    } else {
      await expect(navigation.getByRole('link')).toHaveText(tabs);
      await expect(page.getByRole('heading', { name: 'Новости компании' })).toBeVisible();
      if (role === 'employee') {
        await expect(page.getByRole('heading', { name: 'Рабочие показатели' })).toHaveCount(0);
        await page.goto('/#people');
        await expect(page.getByRole('heading', { name: 'Мария Иванова' })).toBeVisible();
        await expect(page.getByText('Сотрудник А')).toHaveCount(0);
      } else {
        await expect(page.getByRole('heading', { name: 'Рабочие показатели' })).toBeVisible();
        await navigation.getByRole('link', { name: 'Персонал' }).click();
        await expect(page.getByText('Сотрудник А')).toBeVisible();
        await page.goBack();
        await expect(page.getByRole('heading', { name: 'Новости компании' })).toBeVisible();
      }
    }
  });
}

test('compact sign-in keeps the keyboard focus order', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 360 });
  await signInFixture(page, 'employee', 'signed_out');
  await page.getByLabel('Логин', { exact: true }).fill('pilot');
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Пароль', { exact: true })).toBeFocused();
  await expect(page.getByRole('button', { name: 'Войти', exact: true })).toBeInViewport();
});

test('guest without CONTROL grant has only sign-out', async ({ page }) => {
  await signInFixture(page, 'guest', 'control_denied');
  await page.goto('/#control');
  await expect(page.getByText('Нет доступных рабочих разделов.')).toBeVisible();
  await expect(page.getByRole('navigation')).toBeHidden();
  await expect(page.getByRole('heading', { name: 'CONTROL' })).toHaveCount(0);
  expect(await page.evaluate(() => (window as Window & { fixtureCalls?: string[] }).fixtureCalls)).toEqual([]);
  await expect(page.getByRole('button', { name: 'Выйти из аккаунта' })).toBeVisible();
});

test('news order, actual destination screens, office isolation and bounded layouts', async ({ page }) => {
  await signInFixture(page, 'super_admin');
  const nav = page.getByRole('navigation');
  await expect(page.locator('.screen-content h2').first()).toHaveText('Новости компании');
  await expect(page.getByRole('heading', { name: 'Ближайшая смена' })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await capture(page, 'home-light');
  await page.evaluate(() => document.documentElement.style.setProperty('--safe-area-inset-bottom', '24px'));
  expect(await nav.evaluate(node => getComputedStyle(node).paddingBottom)).toBe('28px');
  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({ width, height: 640 });
    const dimensions = await page.evaluate(() => ({
      width: document.documentElement.scrollWidth,
      navBottom: document.querySelector('.tabs')!.getBoundingClientRect().bottom,
    }));
    expect(dimensions.width).toBe(width);
    expect(dimensions.navBottom).toBeLessThanOrEqual(640);
  }
  await nav.getByRole('link', { name: 'Стандарты' }).click();
  await page.getByRole('button', { name: 'Открытие ресторана', exact: true }).click();
  await expect(page.getByText('Подготовьте зал и проверьте кассу перед открытием.')).toBeVisible();
  await capture(page, 'standards');
  await nav.getByRole('link', { name: 'Рестораны' }).click();
  await expect(page.getByText(restaurants[0].name)).toBeVisible();
  await expect(page.getByText('Офис', { exact: true })).toHaveCount(0);
  await capture(page, 'restaurants');
  await nav.getByRole('link', { name: 'Ещё' }).click();
  await page.getByRole('link', { name: 'Табель', exact: true }).click();
  await expect(page.getByText('Офис', { exact: true })).toBeVisible();
});

test('theme persists, system mode follows platform and logout clears the workspace', async ({ page }) => {
  await signInFixture(page, 'hr');
  await page.getByRole('link', { name: 'Ещё' }).click();
  await page.getByRole('radio', { name: 'Тёмная' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  expect(await page.locator('html').evaluate(node => getComputedStyle(node).backgroundColor)).toBe('rgb(38, 39, 40)');
  await capture(page, 'more-dark');
  await page.reload();
  await expect(page.getByRole('radio', { name: 'Тёмная' })).toBeChecked();
  await page.getByRole('radio', { name: 'Системная' }).click();
  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.emulateMedia({ colorScheme: 'light' });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.getByRole('button', { name: 'Выйти из аккаунта' }).click();
  await expect(page.getByText('Вы вышли из аккаунта.')).toBeVisible();
  await expect(page.getByRole('navigation')).toBeHidden();
  await expect(page.getByText('Мария Иванова')).toHaveCount(0);
});

for (const scenario of ['network', 'server_error', 'empty']) {
  test(`home handles ${scenario}`, async ({ page }) => {
    await signInFixture(page, 'super_admin', scenario);
    if (scenario === 'empty') {
      await expect(page.getByText('Опубликованных новостей пока нет.')).toBeVisible();
      await expect(page.getByText('Активных задач нет.')).toBeVisible();
    } else {
      await expect(page.getByText('Загрузка…', { exact: true })).toBeVisible();
      await expect(page.getByText(scenario === 'network' ? 'Нет сети. Проверьте подключение.' : 'Не удалось загрузить данные.')).toBeVisible();
      await page.getByRole('button', { name: 'Повторить', exact: true }).click();
      await expect(page.getByText(news[0].title, { exact: true })).toBeVisible();
    }
  });
}
