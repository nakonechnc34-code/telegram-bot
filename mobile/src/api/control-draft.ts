import { encodeControlImage, prepareControlImage, RECEIPT_CHUNK, receiptUploadKey, requestKey } from './control.ts';
import type { Check, ControlRequest, DraftPayload, Question, RemoteDraft } from './control.ts';

const emptyDraft = (): DraftPayload => ({ answers: {}, comments: {}, index: 0 });
const ordered = <T>(values: Record<string, T>) => Object.entries(values).sort(([a], [b]) => a.localeCompare(b));
const canonical = (draft: DraftPayload) => JSON.stringify([
  ordered(draft.answers).map(([key, answer]) => [key, answer.value, answer.comment]), ordered(draft.comments), draft.index,
]);

interface PendingPhoto {
  kind: 'photo'; key: string; slot: number; requestId: string; file: string; revision?: number;
}
interface PendingReceipt {
  kind: 'receipt'; key: string; expected: string | null; file: Blob; offset: number; replace: boolean;
}

export class ControlDraft {
  readonly check: Check;
  readonly questions: { key: string; question: Question; section: number }[];
  remote: RemoteDraft;
  payload: DraftPayload;
  status = 'Черновик сохранён';
  busy = false;
  finishing = false;
  conflict = false;
  pending: PendingPhoto | PendingReceipt | null = null;
  onChange: () => void = () => undefined;
  private readonly request: ControlRequest;
  private saved: string;
  private saving: Promise<void> | null = null;
  private timer = 0;
  private disposed = false;

  constructor(check: Check, remote: RemoteDraft, request: ControlRequest) {
    this.check = check;
    this.remote = remote;
    this.request = request;
    this.payload = structuredClone(remote.draft ?? emptyDraft());
    this.saved = canonical(this.payload);
    this.questions = check.definition.sections.flatMap((section, index) => section.questions.map((question, offset) =>
      ({ key: `${index}:${offset}`, question, section: index })));
  }

  get dirty() { return canonical(this.payload) !== this.saved; }
  get hasLocalChanges() { return this.dirty || this.pending !== null || this.busy; }
  get section() { return this.questions[this.payload.index]?.section ?? 0; }

  dispose() {
    this.disposed = true;
    window.clearTimeout(this.timer);
    this.onChange = () => undefined;
  }

  private update(status: string) {
    this.status = status;
    this.onChange();
  }

  answer(key: string, value: string) {
    if (value) this.payload.answers[key] = { value, comment: this.payload.comments[key] ?? '' };
    else delete this.payload.answers[key];
    this.changed();
  }

  comment(key: string, comment: string) {
    if (comment) this.payload.comments[key] = comment;
    else delete this.payload.comments[key];
    const answer = this.payload.answers[key];
    if (answer) answer.comment = comment;
    this.changed();
  }

  selectSection(index: number) {
    const first = this.questions.findIndex(question => question.section === index);
    if (first < 0 || first === this.payload.index) return;
    this.payload.index = first;
    this.changed();
  }

  private changed() {
    if (this.disposed) return;
    if (!this.conflict) this.update('Есть несохранённые изменения');
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => { void this.save().catch(() => undefined); }, 650);
  }

  private assertLive() { if (this.disposed) throw new Error('invalid_session'); }

  private async saveSnapshot() {
    this.assertLive();
    if (!this.dirty) return;
    if (this.conflict) throw new Error('draft_conflict');
    const snapshot = structuredClone(this.payload);
    const stamp = canonical(snapshot);
    const revision = this.remote.revision;
    this.update('Сохраняем черновик…');
    try {
      const { revision: next } = await this.request('save', { id: this.check.id, revision, draft: snapshot });
      this.remote.revision = next;
    } catch (error) {
      const code = error instanceof Error ? error.message : '';
      if (code !== 'network' && code !== 'draft_conflict') throw error;
      this.assertLive();
      const remote = await this.request('draft', { id: this.check.id });
      this.assertLive();
      if (remote.draft && canonical(remote.draft) === stamp) this.remote = remote;
      else if (remote.revision === revision && code === 'network') {
        const { revision: next } = await this.request('save', { id: this.check.id, revision, draft: snapshot });
        this.remote.revision = next;
      } else throw new Error('draft_conflict');
    }
    this.saved = stamp;
    this.update(this.dirty ? 'Есть несохранённые изменения' : 'Черновик сохранён');
  }

  private fail(error: unknown) {
    const code = error instanceof Error ? error.message : '';
    if (['draft_conflict', 'receipt_conflict', 'upload_conflict'].includes(code)) this.conflict = true;
    this.update(controlError(error));
  }

  async save() {
    if (this.disposed || this.busy || this.pending || !this.dirty) return;
    if (!this.saving) {
      this.saving = this.flush().catch(error => { this.fail(error); throw error; }).finally(() => { this.saving = null; });
    }
    return this.saving;
  }

  private async flush() {
    while (this.dirty) await this.saveSnapshot();
  }

  private async exclusive(action: () => Promise<void>): Promise<void> {
    if (this.busy) return;
    this.assertLive();
    this.busy = true;
    window.clearTimeout(this.timer);
    this.onChange();
    try {
      await this.saving?.catch(() => undefined);
      this.assertLive();
      await action();
    } catch (error) {
      this.fail(error);
      throw error;
    } finally {
      this.busy = false;
      this.onChange();
      if (!this.pending && this.dirty && !this.conflict && this.status.startsWith('Черновик')) this.changed();
    }
  }

  async replaceWithServer(keepLocal: boolean) {
    await this.exclusive(async () => {
      const remote = await this.request('draft', { id: this.check.id });
      this.assertLive();
      this.remote = remote;
      this.saved = canonical(remote.draft ?? emptyDraft());
      if (!keepLocal) this.payload = structuredClone(remote.draft ?? emptyDraft());
      this.conflict = false;
      if (!keepLocal) this.pending = null;
      else if (this.pending?.kind === 'photo') {
        this.pending.revision = undefined;
        this.pending.requestId = requestKey();
      } else if (this.pending?.kind === 'receipt') {
        this.pending.expected = remote.receipt_key ?? null;
        this.pending.key = await receiptUploadKey(this.check.id, this.pending.expected, this.pending.file);
        this.pending.offset = 0;
        this.pending.replace = true;
      }
      if (keepLocal) await this.flush();
      this.update('Черновик сохранён');
    });
  }

  async photo(file: File, key: string, slot: number) {
    await this.exclusive(async () => {
      if (this.pending) throw new Error('pending_attachment');
      this.update('Готовим фотографию…');
      const encoded = await encodeControlImage(await prepareControlImage(file));
      this.pending = { kind: 'photo', key, slot, requestId: requestKey(), file: encoded };
      await this.transfer();
    });
  }

  async receipt(file: File, keepSize = false) {
    await this.exclusive(async () => {
      if (this.pending) throw new Error('pending_attachment');
      this.update('Готовим чек…');
      const prepared = await prepareControlImage(file, true, keepSize);
      const expected = this.remote.receipt_key ?? null;
      const key = await receiptUploadKey(this.check.id, expected, prepared);
      this.pending = { kind: 'receipt', file: prepared, key, expected, offset: 0, replace: false };
      await this.transfer();
    });
  }

  retryAttachment() { return this.exclusive(() => this.transfer()); }

  private async transfer() {
    this.assertLive();
    if (this.conflict) throw new Error('draft_conflict');
    const pending = this.pending;
    if (!pending) return;
    const id = this.check.id;
    if (pending.kind === 'photo') {
      if (pending.revision === undefined) {
        await this.flush();
        pending.revision = this.remote.revision;
      }
      this.update('Отправляем фотографию…');
      const result = await this.request('photo', { id, question_key: pending.key, gallery_slot: pending.slot,
        request_id: pending.requestId, revision: pending.revision, photo: pending.file });
      this.assertLive();
      this.remote.revision = result.revision;
      this.remote.photos = this.remote.photos.filter(photo => photo.question_key !== pending.key || photo.gallery_slot !== pending.slot);
      this.remote.photos.push({ id: String(result.id), question_key: pending.key, gallery_slot: pending.slot });
      if (this.questions.find(question => question.key === pending.key)?.question.type === 'photo') this.answer(pending.key, 'photo');
    } else {
      if (pending.offset === 0) await this.flush();
      const body = { id, expected_key: pending.expected, receipt_key: pending.key, upload_length: pending.file.size };
      let finalized = false;
      while (pending.offset < pending.file.size) {
        this.assertLive();
        const offset = pending.offset;
        const chunk = await encodeControlImage(pending.file.slice(offset, offset + RECEIPT_CHUNK));
        this.assertLive();
        this.update(`Отправляем чек · ${Math.floor(offset / pending.file.size * 100)}%`);
        const response = await this.request('receiptChunk', { ...body, offset, chunk, replace: offset === 0 && pending.replace,
          finalize: offset + RECEIPT_CHUNK >= pending.file.size });
        if (!Number.isInteger(response.offset) || response.offset <= offset || response.offset > pending.file.size ||
          (response.offset !== pending.file.size && response.offset % RECEIPT_CHUNK !== 0)) throw new Error('server_error');
        pending.offset = response.offset;
        finalized = response.offset === pending.file.size && response.receipt_key === pending.key;
      }
      this.update('Сохраняем чек · 100%');
      this.assertLive();
      if (!finalized) {
        try {
          const result = await this.request('receipt', body);
          if (result.receipt_key !== pending.key) throw new Error('server_error');
        } catch (error) {
          if (!(error instanceof Error) || error.message !== 'network') throw error;
          this.assertLive();
          const remote = await this.request('draft', { id });
          if (remote.receipt_key !== pending.key) throw error;
        }
      }
      this.assertLive();
      this.remote.receipt_key = pending.key;
    }
    this.pending = null;
    await this.flush();
    this.update(pending.kind === 'photo' ? 'Фото сохранено' : 'Чек сохранён');
  }

  async removePhoto(photoId: string) {
    await this.exclusive(async () => {
      if (this.pending) throw new Error('pending_attachment');
      await this.flush();
      const photo = this.remote.photos.find(item => item.id === photoId);
      if (!photo) return;
      try {
        const result = await this.request('removePhoto', { id: this.check.id, photo_id: photo.id, revision: this.remote.revision });
        this.remote.revision = result.revision;
        this.remote.photos = this.remote.photos.filter(item => item.id !== photoId);
      } catch (error) {
        if (!(error instanceof Error) || error.message !== 'network') throw error;
        this.assertLive();
        const remote = await this.request('draft', { id: this.check.id });
        if (remote.photos.some(item => item.id === photoId)) throw error;
        this.remote = remote;
      }
      this.assertLive();
      if (!this.remote.photos.some(item => item.question_key === photo.question_key) &&
        this.questions.find(item => item.key === photo.question_key)?.question.type === 'photo') this.answer(photo.question_key, '');
      await this.flush();
      this.update('Фото удалено');
    });
  }

  invalidQuestion() {
    return this.questions.find(({ key, question }) => {
      const value = this.payload.answers[key]?.value;
      if (question.type === 'photo' && (value || question.required || question.critical)) return value !== 'photo' ||
        !this.remote.photos.some(photo => photo.question_key === key) || !!question.comment_required && !this.payload.comments[key]?.trim();
      if (!value) return question.required || question.critical;
      if (value === 'na') return question.critical;
      if (question.type === 'text' && !value.trim()) return true;
      if (question.type === 'number' || question.type === 'temperature') {
        if (!/^[+-]?(?:\d+(?:\.\d{0,4})?|\.\d{1,4})$/.test(value) || Math.abs(Number(value)) > 1_000_000) return true;
      }
      return (question.comment_required && !this.payload.comments[key]?.trim()) ||
        (question.photo_required && !this.remote.photos.some(photo => photo.question_key === key));
    });
  }

  async finish(): Promise<boolean> {
    if (this.busy) return false;
    let completed = false;
    this.finishing = true;
    try {
      await this.exclusive(async () => {
        if (this.pending) throw new Error('pending_attachment');
        if (this.conflict) throw new Error('draft_conflict');
        await this.flush();
        if (this.check.definition.receipt_required && !this.remote.retained_receipt && !this.remote.receipt_key) throw new Error('receipt_required');
        this.update('Завершаем проверку…');
        this.assertLive();
        try {
          await this.request('complete', { id: this.check.id, revision: this.remote.revision, answers: this.payload.answers,
            ...(this.remote.receipt_key ? { receipt_key: this.remote.receipt_key } : {}) });
        } catch (error) {
          if (!(error instanceof Error) || !['network', 'already_completed'].includes(error.message)) throw error;
          this.assertLive();
          // A lost completion response is settled by reading the protected report.
          await this.request('report', { id: this.check.id }).catch(() => { throw error; });
        }
        completed = true;
      });
    } finally {
      this.finishing = false;
      this.onChange();
    }
    return completed;
  }
}

const messages: Record<string, string> = {
  network: 'Связь прервалась. Изменения остались на этом экране. Повторите после подключения.',
  tls: 'Защищённое соединение с сервером недоступно.',
  forbidden: 'Это действие недоступно по вашим правам.',
  invalid_session: 'Сессия истекла. Дождитесь восстановления входа.',
  not_found: 'Объект недоступен или больше не существует.',
  draft_conflict: 'Ревизия черновика изменилась. Выберите, какую версию оставить.',
  receipt_conflict: 'Чек изменился на сервере. Сверьте черновик перед повтором.',
  upload_conflict: 'На сервере изменилась загрузка. Сверьте черновик перед повтором.',
  already_completed: 'Проверка уже завершена. Обновите список проверок.',
  template_changed: 'Чек-лист обновился. Откройте список снова.',
  invalid_image: 'Выберите изображение JPG или PNG размером до 5 МБ.',
  invalid_photo: 'Сервер отклонил фотографию. Выберите другой файл.',
  invalid_receipt: 'Сервер отклонил чек. Выберите читаемый JPG или PNG.',
  receipt_required: 'Прикрепите обязательный чек.',
  pending_attachment: 'Сначала завершите сохранение текущего вложения.',
  required_answer: 'Заполните обязательные ответы.',
  photo_required: 'Добавьте обязательную фотографию.',
  comment_required: 'Заполните обязательный комментарий.',
  invalid_number: 'Проверьте введённое число.',
  invalid_transition: 'Статус задачи уже изменился. Откройте список задач заново.',
  request_limit: 'Размер отправляемых данных превышает допустимый лимит.',
  response_limit: 'Отчёт превышает допустимый размер для пилотной сборки.',
  report_photo_limit: 'PDF превышает серверный лимит вложений.',
  no_pdf_viewer: 'На устройстве нет приложения для открытия PDF.',
};

export function controlError(error: unknown) {
  const code = error instanceof Error ? error.message : '';
  return messages[code] ?? 'Не удалось выполнить действие. Повторите попытку.';
}
