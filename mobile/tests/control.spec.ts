import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import type { Check, DraftPayload, RemoteDraft } from '../src/api/control.ts';

const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLttAAAAABJRU5ErkJggg==', 'base64');

declare global {
  interface Window { auditHarness: { remote: RemoteDraft; mode: string; offsets: number[]; saves: number; completions: number } }
}

async function fixture(page: Page) {
  await page.addInitScript(() => {
    const check: Check = {
      id: 101, restaurant_key: 'sample', restaurant_name: 'Учебный ресторан', due_at: '2027-01-01T10:00:00Z',
      completed_at: null, score: null, can_complete: true, definition: { title: 'Пилотный аудит', receipt_required: true,
        sections: [{ title: 'Зал', questions: [{ type: 'yes_no_na', text: 'Чистые столы', required: true,
          photo_required: true, comment_required: true, subcategory: 'Подготовка' }] }] },
    };
    const remote: RemoteDraft = { ...JSON.parse(sessionStorage.getItem('mock-server-draft') ?? '{"revision":0,"draft":null,"photos":[]}'), definition: check.definition };
    const harness = { remote, mode: '', offsets: [] as number[], saves: 0, completions: 0 };
    Object.assign(window, {
      androidBridge: {}, auditHarness: harness,
      Capacitor: {
        PluginHeaders: [{ name: 'MobileSession', methods: ['refresh', 'me', 'control', 'logout', 'openControlPdf'].map(name => ({ name, rtype: 'promise' })) }],
        async nativePromise(_plugin: string, method: string, input: { operation?: string; body?: Record<string, unknown> }) {
          if (method === 'refresh') return { access_token: 'fixture', expires_in: 900 };
          if (method === 'logout') return { server_revoked: true };
          if (method === 'me') return { role: 'guest', profile: { display_name: 'Тайный гость' },
            modules: { workspace: false, control: true, sales: false, timesheet: false, personal_timesheet: false },
            sections: { home: false, people: false, restaurants: false, standards: false },
            control_self_start: true, restaurants: { control: [], sales: [], timesheet: [] } };
          const body = input.body ?? {};
          if (input.operation === 'checks') return { checks: [check] };
          if (input.operation === 'draft') {
            if (harness.mode === 'offline') throw { code: 'network' };
            return structuredClone(remote);
          }
          if (input.operation === 'save') {
            if (harness.mode === 'offline') throw { code: 'network' };
            if (body.revision !== remote.revision) throw { code: 'draft_conflict' };
            remote.draft = structuredClone(body.draft as DraftPayload);
            harness.saves++;
            remote.revision++;
            sessionStorage.setItem('mock-server-draft', JSON.stringify(remote));
            if (harness.mode === 'lost_ack') throw { code: 'network' };
            return { revision: remote.revision };
          }
          if (input.operation === 'photo') {
            remote.photos = [{ id: '7', question_key: String(body.question_key), gallery_slot: Number(body.gallery_slot) }];
            return { id: 7, revision: ++remote.revision };
          }
          if (input.operation === 'receiptChunk') {
            harness.offsets.push(Number(body.offset));
            if (harness.mode === 'receipt_interrupted') { harness.mode = ''; throw { code: 'network' }; }
            if (body.finalize) {
              remote.receipt_key = String(body.receipt_key);
              return { offset: Number(body.upload_length), receipt_key: remote.receipt_key };
            }
            return { offset: Number(body.offset) + 512 * 1024 };
          }
          if (input.operation === 'complete') { harness.completions++; check.completed_at = '2027-01-01T10:00:00Z'; return { score: 0, violations: 1 }; }
          if (input.operation === 'report') return { report: { title: check.definition.title, restaurant_name: check.restaurant_name,
            completed_at: check.completed_at, score: 0, privacy_pending: false, history: [], sections: [],
            violations: [{ key: '0:0', text: 'Чистые столы', comment: 'Исправить', section: 'Зал', before_photo_ids: [], correction: null }] } };
          if (input.operation === 'pdf') return { name: 'WOKKER-Control.pdf', size: 13000 };
          throw { code: 'forbidden' };
        },
      },
    });
  });
  await page.goto('/');
  await page.getByRole('link', { name: 'Открыть проверку' }).click();
  await expect(page.getByRole('heading', { name: 'Чистые столы' })).toBeVisible();
}

test('CONTROL retains edits during disconnection and reconciles a lost save acknowledgement', async ({ page }) => {
  await fixture(page);
  await page.evaluate(() => window.auditHarness.mode = 'offline');
  const comment = page.getByLabel('Комментарий обязателен');
  await page.getByRole('combobox', { name: 'Ответ', exact: true }).selectOption('no');
  await comment.fill('Осталось при отключении');
  await expect(page.getByText('Связь прервалась.', { exact: false })).toBeVisible();
  await expect(comment).toHaveValue('Осталось при отключении');
  await page.evaluate(() => window.auditHarness.mode = 'lost_ack');
  await page.getByRole('button', { name: 'Сохранить сейчас' }).click();
  await expect(page.getByText('Черновик сохранён', { exact: true })).toBeVisible();
  expect(await page.evaluate(() => window.auditHarness.saves)).toBe(1);
  await page.reload();
  await expect(page.getByLabel('Комментарий обязателен')).toHaveValue('Осталось при отключении');
});

test('CONTROL offers an explicit revision choice and supports receipt retries and report access', async ({ page }) => {
  await fixture(page);
  await page.evaluate(() => {
    const remote = window.auditHarness.remote;
    remote.revision = 2;
    remote.draft = { answers: {}, comments: {}, index: 0 };
  });
  await page.getByRole('combobox', { name: 'Ответ', exact: true }).selectOption('no');
  await page.getByLabel('Комментарий обязателен').fill('Исправить');
  await expect(page.getByText('Ревизия черновика изменилась.', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Сохранить мои изменения' }).click();
  await page.getByRole('button', { name: 'Сохранить мою версию' }).click();
  await expect(page.getByText('Черновик сохранён', { exact: true })).toBeVisible();
  await page.getByLabel('Фото обязательно').setInputFiles({ name: 'audit.png', buffer: png, mimeType: 'image/png' });
  await expect(page.getByText('Фото сохранено', { exact: true })).toBeVisible();
  await page.evaluate(() => window.auditHarness.mode = 'receipt_interrupted');
  await page.getByLabel('Прикрепить чек').setInputFiles({ name: 'receipt.jpg', buffer: Buffer.alloc(512 * 1024 + 128), mimeType: 'image/jpeg' });
  await page.getByRole('button', { name: 'Повторить отправку вложения' }).click();
  await expect(page.getByText('Чек сохранён на сервере')).toBeVisible();
  expect(await page.evaluate(() => window.auditHarness.offsets)).toEqual([0, 0, 512 * 1024]);
  await page.getByRole('button', { name: 'Завершить проверку' }).click();
  await page.getByRole('button', { name: 'Подтвердить завершение' }).click();
  await expect(page.getByRole('heading', { name: 'Итоговый отчёт' })).toBeVisible();
  await page.getByRole('button', { name: 'Получить PDF' }).click();
  await expect(page.getByRole('button', { name: 'Открыть загруженный PDF' })).toBeVisible();
  expect(await page.evaluate(() => window.auditHarness.completions)).toBe(1);
  await expect(page.getByRole('navigation')).toBeHidden();
});
