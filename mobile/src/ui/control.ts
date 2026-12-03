import { createControlRequest, encodeControlImage, prepareControlImage } from '../api/control.ts';
import type { CheckSummary, ControlOutput, Question, Task } from '../api/control.ts';
import { ControlDraft, controlError } from '../api/control-draft.ts';
import { nativeSession, sessionErrorCode } from '../platform/session.ts';
import type { MobileIdentity } from '../platform/session.ts';

const outcomes: Record<string, string> = {
  new: 'Новая', in_progress: 'В работе', review: 'На проверке', closed: 'Устранено',
  passed: 'Соответствует', failed: 'Нарушение', excluded: 'Не применимо', evidence: 'Подтверждение',
  unanswered: 'Без ответа', unknown: 'Без оценки',
};
const answerLabels: Record<string, string> = { yes: 'Да', no: 'Нет', na: 'Не применимо', photo: 'Фото' };
const date = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'Europe/Moscow' });
const dateText = (value: string | null) => value ? date.format(new Date(value)) : '';
const scoreText = (value: number | null) => value === null ? 'Без оценки' : `${value.toLocaleString('ru-RU')}%`;

function node<K extends keyof HTMLElementTagNameMap>(tag: K, text = '', className = '') {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = className;
  return element;
}

function link(text: string, route: string) {
  const anchor = node('a', text, 'action-link control-link');
  anchor.href = route ? `#control/${route}` : '#control';
  return anchor;
}

function button(text: string, action: () => void | Promise<void>, error: (error: unknown) => void, secondary = true) {
  const element = node('button', text, secondary ? 'secondary' : '');
  element.type = 'button';
  element.addEventListener('click', async () => {
    if (element.disabled) return;
    element.disabled = true;
    try { await action(); } catch (failure) { error(failure); }
    finally { element.disabled = false; }
  });
  return element;
}

function card(title: string, ...children: Node[]) {
  const element = node('section', '', 'card control-card');
  if (title) element.append(node('h2', title));
  element.append(...children);
  return element;
}

function field<T extends HTMLElement>(name: string, input: T) {
  const label = node('label', '', 'control-field');
  label.append(node('span', name), input);
  return label;
}

function picker(label: string, action: (file: File) => void) {
  const input = node('input');
  input.type = 'file';
  input.accept = 'image/jpeg,image/png';
  input.addEventListener('change', () => {
    const file = input.files?.[0];
    input.value = '';
    if (file) action(file);
  });
  return { input, label: field(label, input) };
}

function options(values: { value: string; label: string }[]) {
  const select = node('select');
  for (const entry of values) {
    const option = node('option', entry.label);
    option.value = entry.value;
    select.append(option);
  }
  return select;
}

function notice(text: string) {
  const output = node('p', text, 'muted control-notice');
  output.setAttribute('role', 'status');
  return output;
}

function confirmation(title: string, text: string, confirmLabel: string, action: () => Promise<void>, error: (error: unknown) => void) {
  const dialog = node('dialog', '', 'card control-dialog');
  dialog.setAttribute('aria-label', title);
  const cancel = button('Отмена', () => dialog.close(), error);
  cancel.autofocus = true;
  const accept = button(confirmLabel, async () => { dialog.close(); await action(); }, error, false);
  const actions = node('div', '', 'control-actions');
  actions.append(cancel, accept);
  dialog.append(node('h2', title), node('p', text, 'muted'), actions);
  return { dialog, open: () => dialog.showModal() };
}

export function createControlView(access: () => string | null, identity: () => MobileIdentity | null, onUnauthorized: () => void) {
  const api = createControlRequest(access, onUnauthorized);
  const drafts = new Map<number, ControlDraft>();
  let knownChecks: CheckSummary[] | null = null;
  let knownTasks: Task[] | null = null;
  let current: HTMLElement | null = null;
  let activeDraft: ControlDraft | undefined;
  let generation = 0;
  let accountEpoch = 0;
  const errorTo = (output: HTMLElement) => (error: unknown) => { output.textContent = controlError(error); };

  function detach() {
    generation++;
    if (activeDraft) activeDraft.onChange = () => undefined;
    activeDraft = undefined;
    current = null;
  }

  function clear() {
    detach();
    accountEpoch++;
    for (const draft of drafts.values()) draft.dispose();
    drafts.clear();
    knownChecks = null;
    knownTasks = null;
  }

  function resumePending() {
    if (!activeDraft || activeDraft.conflict) return;
    const action = activeDraft.pending ? activeDraft.retryAttachment() : activeDraft.save();
    void action.catch(() => undefined);
  }
  window.addEventListener('online', resumePending);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) resumePending(); });
  window.addEventListener('beforeunload', event => {
    if ([...drafts.values()].some(draft => draft.hasLocalChanges)) event.preventDefault();
  });

  async function checks(force = false) {
    if (!knownChecks || force) {
      const epoch = accountEpoch;
      const items = (await api('checks')).checks;
      if (epoch !== accountEpoch) throw new Error('invalid_session');
      knownChecks = items;
    }
    return knownChecks;
  }

  function row(check: CheckSummary) {
    const item = node('article', '', 'card control-card control-check');
    item.append(node('span', check.restaurant_name, 'muted'), node('h3', check.definition.title));
    if (check.completed_at) {
      item.append(node('p', `${dateText(check.completed_at)} · ${scoreText(check.score)}`, 'muted'), link('Открыть отчёт', `report/${check.id}`));
    } else {
      item.append(node('p', `Срок · ${dateText(check.due_at)}`, 'muted'));
      if (check.can_complete) item.append(link(check.in_progress ? 'Продолжить проверку' : 'Открыть проверку', `check/${check.id}`));
    }
    return item;
  }

  async function dashboard(target: HTMLElement, valid: () => boolean) {
    const entries = await checks(true);
    if (!valid()) return;
    const profile = identity()!;
    const shortcuts = node('div', '', 'control-actions');
    if (profile.control_self_start) shortcuts.append(link('Начать аудит', 'start'));
    if (profile.role !== 'guest') shortcuts.append(link('Задачи по устранению', 'tasks'));
    target.replaceChildren(shortcuts);
    if (profile.restaurants.control.length) {
      const available = node('details', '', 'card control-card');
      available.append(node('summary', `Доступные рестораны · ${profile.restaurants.control.length}`));
      const list = node('ul', '', 'control-list');
      list.append(...profile.restaurants.control.map(restaurant => node('li', restaurant.name)));
      available.append(list);
      target.append(available);
    }
    const filter = options([{ value: '', label: 'Все рестораны' }, ...Array.from(new Map(entries.map(check =>
      [check.restaurant_key, check.restaurant_name])).entries(), ([value, label]) => ({ value, label }))]);
    if (entries.length) target.append(field('Ресторан', filter));
    const groups = node('div', '', 'screen-content');
    function render() {
      const selected = entries.filter(entry => !filter.value || entry.restaurant_key === filter.value);
      const pending = selected.filter(check => !check.completed_at);
      const definitions = [
        { title: 'Назначенные проверки', rows: pending.filter(check => !check.in_progress) },
        { title: 'В процессе', rows: pending.filter(check => check.in_progress) },
        { title: 'Завершённые проверки', rows: selected.filter(check => check.completed_at) },
      ];
      groups.replaceChildren(...definitions.map(group => {
        const section = node('section', '', 'section');
        section.append(node('h2', `${group.title} · ${group.rows.length}`),
          ...(group.rows.length ? group.rows.map(row) : [notice('Проверок пока нет.') ]));
        return section;
      }));
    }
    filter.addEventListener('change', render);
    render();
    target.append(groups);
  }

  async function start(target: HTMLElement, valid: () => boolean) {
    if (!identity()?.control_self_start) throw new Error('forbidden');
    const data = await api('catalog');
    if (!valid()) return;
    const output = notice('');
    const restaurants = options([{ value: '', label: 'Выберите ресторан' }, ...data.restaurants.map(item => ({ value: item.key, label: item.name }))]);
    const templates = options([{ value: '', label: 'Выберите чек-лист' }, ...data.templates.map(item => ({ value: String(item.id), label: `${item.title} · ${item.question_count} вопр.` }))]);
    target.replaceChildren(link('К проверкам', ''), card('Новый аудит', field('Ресторан', restaurants), field('Чек-лист', templates),
      button('Начать проверку', async () => {
        const template = data.templates.find(item => String(item.id) === templates.value);
        if (!restaurants.value || !template) { output.textContent = 'Выберите ресторан и чек-лист.'; return; }
        const { check } = await api('start', { restaurant_key: restaurants.value, template_id: template.id, version: template.version });
        if (!valid()) return;
        knownChecks = [...(knownChecks ?? []).filter(item => item.id !== check.id), check];
        location.replace(`#control/check/${check.id}`);
      }, errorTo(output), false), output));
  }

  function imageViewer(title: string, operation: 'draftPhoto' | 'reportPhoto' | 'taskPhoto' | 'correctionPhoto', body: Record<string, unknown>, valid: () => boolean) {
    const holder = node('div', '', 'control-image');
    const output = notice('');
    const cache = new Map<boolean, ControlOutput['draftPhoto']>();
    const preview = operation === 'draftPhoto';
    async function show(thumbnail: boolean) {
      const asset = cache.get(thumbnail) ?? await api(operation, thumbnail ? { ...body, thumbnail: true } : body);
      if (!valid() || !holder.isConnected) return;
      cache.set(thumbnail, asset);
      const image = node('img');
      image.alt = title;
      image.decoding = 'async';
      image.src = `data:${asset.mime};base64,${asset.base64}`;
      holder.replaceChildren(image, ...(thumbnail ? [button('Открыть оригинал', () => show(false), errorTo(output))] : []),
        button('Скрыть фотографию', () => holder.replaceChildren(load, output), errorTo(output)), output);
    }
    const load = button(title, () => show(preview), errorTo(output));
    holder.append(load, output);
    return holder;
  }

  function answer(draft: ControlDraft, key: string, question: Question) {
    const stored = draft.payload.answers[key]?.value ?? '';
    if (question.type === 'photo') return node('p', 'Ответ будет сохранён вместе с фотографией.', 'muted');
    const input = question.type === 'yes_no_na' ? options([
      { value: '', label: 'Выберите ответ' }, { value: 'yes', label: 'Да' }, { value: 'no', label: 'Нет' },
      ...(question.critical ? [] : [{ value: 'na', label: 'Не применимо' }]),
    ]) : question.type === 'text' ? node('textarea') : node('input');
    input.value = stored;
    if (input instanceof HTMLInputElement) { input.inputMode = 'decimal'; input.maxLength = 64; }
    if (input instanceof HTMLTextAreaElement) input.maxLength = 4000;
    input.addEventListener(input instanceof HTMLSelectElement ? 'change' : 'input', () => {
      draft.answer(key, input instanceof HTMLInputElement ? input.value.replace(',', '.') : input.value);
    });
    const label = field('Ответ', input);
    if (question.lower !== undefined && question.upper !== undefined) label.append(node('small', `Норма · ${question.lower}–${question.upper}`, 'muted'));
    return label;
  }

  function renderAudit(target: HTMLElement, draft: ControlDraft, valid: () => boolean) {
    const status = notice(draft.status);
    const progress = notice('');
    const section = draft.section;
    const definition = draft.check.definition;
    const refresh = () => { if (valid()) renderAudit(target, draft, valid); };
    const buttons = node('div', '', 'control-actions');
    const sectionPicker = options(definition.sections.map((entry, index) => ({ value: String(index), label: entry.title })));
    sectionPicker.value = String(section);
    sectionPicker.addEventListener('change', () => { draft.selectSection(Number(sectionPicker.value)); refresh(); });
    const fields = node('div', '', 'screen-content');
    const affected: { refresh: () => void }[] = [];
    let subgroup = '';
    for (const { key, question } of draft.questions.filter(item => item.section === section)) {
      const sub = question.subcategory ?? question.subtitle ?? '';
      if (sub && sub !== subgroup) fields.append(node('h2', sub));
      subgroup = sub;
      const comment = node('textarea');
      comment.maxLength = 4000;
      comment.value = draft.payload.comments[key] ?? '';
      comment.addEventListener('input', () => draft.comment(key, comment.value));
      const photos = node('div', '', 'control-photos');
      const galleryBatch = 6;
      let photoLimit = galleryBatch;
      const attach = picker(question.photo_required || question.type === 'photo' ? 'Фото обязательно' : 'Добавить фото', file => {
        const occupied = new Set(draft.remote.photos.filter(photo => photo.question_key === key).map(photo => photo.gallery_slot));
        let slot = 0;
        while (occupied.has(slot)) slot++;
        if (slot <= 32767) void draft.photo(file, key, slot).catch(() => undefined);
      });
      attach.label.classList.add('control-photo-picker');
      let photoStamp = '';
      function refreshPhotos() {
        const items = draft.remote.photos.filter(photo => photo.question_key === key);
        attach.input.disabled = draft.busy || draft.pending !== null || draft.conflict || items.length >= 32768;
        const stamp = items.map(photo => `${photo.id}:${photo.gallery_slot}`).join(',') + `:${draft.busy || !!draft.pending || draft.conflict}:${photoLimit}`;
        if (stamp === photoStamp) return;
        photoStamp = stamp;
        photos.replaceChildren(...items.sort((a, b) => a.gallery_slot - b.gallery_slot).slice(0, photoLimit).map(photo => {
          const replacement = picker(`Заменить фото ${photo.gallery_slot + 1}`, file => void draft.photo(file, key, photo.gallery_slot).catch(() => undefined));
          const remove = button(`Удалить фото ${photo.gallery_slot + 1}`, async () => {
            if (window.confirm('Удалить фотографию из черновика?')) await draft.removePhoto(photo.id);
          }, errorTo(status));
          replacement.input.disabled = remove.disabled = draft.busy || draft.pending !== null || draft.conflict;
          return card('', imageViewer(`Показать фото ${photo.gallery_slot + 1}`, 'draftPhoto', { id: draft.check.id, photo_id: photo.id }, valid), replacement.label, remove);
        }));
        if (items.length > photoLimit) photos.append(button('Показать ещё фото', () => { photoLimit += galleryBatch; refreshPhotos(); }, errorTo(status)));
      }
      affected.push({ refresh: refreshPhotos });
      const marker = [question.required || question.critical ? 'Обязательно' : '', question.critical ? 'Критический вопрос' : ''].filter(Boolean).join(' · ');
      fields.append(card(question.text, ...(marker ? [node('span', marker, 'muted')] : []), answer(draft, key, question),
        field(question.comment_required ? 'Комментарий обязателен' : 'Комментарий', comment), photos, attach.label));
    }
    if (section > 0) buttons.append(button('Предыдущая категория', () => { draft.selectSection(section - 1); refresh(); }, errorTo(status)));
    if (section < definition.sections.length - 1) buttons.append(button('Следующая категория', () => { draft.selectSection(section + 1); refresh(); }, errorTo(status)));
    const receiptStatus = notice('');
    const keepReceiptSize = node('input');
    keepReceiptSize.type = 'checkbox';
    const receiptSizeLabel = node('label', '', 'control-check-option');
    receiptSizeLabel.append(keepReceiptSize, node('span', 'Сохранить полное разрешение чека'));
    const receipt = picker('Прикрепить чек', file => void draft.receipt(file, keepReceiptSize.checked).catch(() => undefined));
    receipt.input.id = 'control-receipt-file';
    const retry = button('Повторить отправку вложения', () => draft.retryAttachment(), errorTo(status));
    const save = button('Сохранить сейчас', () => draft.save(), errorTo(status));
    const conflict = node('div', '', 'control-actions');
    const acceptRemote = confirmation('Взять серверную версию?', 'Несохранённые ответы и вложения будут заменены серверным черновиком.', 'Взять версию',
      async () => { await draft.replaceWithServer(false); refresh(); }, errorTo(status));
    const keepLocal = confirmation('Сохранить мои изменения?', 'Ваши ответы будут отправлены поверх полученной серверной версии.', 'Сохранить мою версию',
      async () => { await draft.replaceWithServer(true); refresh(); }, errorTo(status));
    conflict.append(button('Взять серверную версию', acceptRemote.open, errorTo(status)),
      button('Сохранить мои изменения', keepLocal.open, errorTo(status)));
    const commit = confirmation('Завершить проверку?', 'Сервер зафиксирует ответы, оценку и задачи по нарушениям.', 'Подтвердить завершение', async () => {
      if (await draft.finish()) {
        draft.dispose();
        drafts.delete(draft.check.id);
        knownChecks = null;
        if (valid()) location.replace(`#control/report/${draft.check.id}`);
      }
    }, errorTo(status));
    const finish = button('Завершить проверку', () => {
      const invalid = draft.invalidQuestion();
      if (invalid) {
        draft.selectSection(invalid.section);
        refresh();
        draft.status = `Проверьте обязательные поля · ${invalid.question.text}`;
        draft.onChange();
        return;
      }
      if (draft.check.definition.receipt_required && !draft.remote.retained_receipt && !draft.remote.receipt_key) {
        status.textContent = 'Прикрепите обязательный чек.';
        return;
      }
      commit.open();
    }, errorTo(status), false);
    target.replaceChildren(link('К проверкам', ''), card(definition.title, node('p', draft.check.restaurant_name, 'muted'),
      ...(draft.check.rework_reason ? [notice(draft.check.rework_reason)] : []), progress, field('Категория вопросов', sectionPicker)),
      fields, buttons, ...(definition.receipt_required ? [card('Обязательный чек', receiptStatus, receiptSizeLabel, receipt.label)] : []),
      card('Сохранение', status, retry, conflict, save, finish), acceptRemote.dialog, keepLocal.dialog, commit.dialog);
    draft.onChange = () => {
      if (!valid()) return;
      progress.textContent = `Ответы · ${Object.keys(draft.payload.answers).length} из ${draft.questions.length}`;
      status.textContent = draft.status;
      receiptStatus.textContent = draft.remote.retained_receipt || draft.remote.receipt_key ? 'Чек сохранён на сервере' : 'JPG или PNG до 5 МБ';
      receipt.label.hidden = !!draft.remote.retained_receipt;
      receiptSizeLabel.hidden = receipt.label.hidden;
      receipt.input.disabled = draft.busy || draft.pending !== null || draft.conflict;
      keepReceiptSize.disabled = receipt.input.disabled;
      retry.hidden = !draft.pending || draft.conflict;
      retry.disabled = draft.busy;
      finish.disabled = draft.busy || draft.pending !== null || draft.conflict;
      save.disabled = draft.busy || draft.pending !== null || draft.conflict;
      conflict.hidden = !draft.conflict;
      fields.inert = draft.finishing;
      for (const item of affected) item.refresh();
    };
    draft.onChange();
  }

  async function audit(id: number, target: HTMLElement, valid: () => boolean) {
    let draft = drafts.get(id);
    if (!draft) {
      const check = (await checks()).find(item => item.id === id);
      if (!check || !check.can_complete || check.completed_at) throw new Error('not_found');
      const remote = await api('draft', { id });
      if (!valid()) return;
      draft = new ControlDraft({ ...check, definition: remote.definition }, remote, api);
      drafts.set(id, draft);
    }
    if (!valid()) return;
    activeDraft = draft;
    renderAudit(target, draft, valid);
  }

  async function report(id: number, target: HTMLElement, valid: () => boolean) {
    const { report: data } = await api('report', { id });
    if (!valid()) return;
    const output = notice('');
    const open = button('Открыть загруженный PDF', async () => {
      const token = access();
      if (!token) throw new Error('invalid_session');
      try { await nativeSession!.openControlPdf({ id, access_token: token }); }
      catch (error) { throw new Error(sessionErrorCode(error)); }
    }, errorTo(output));
    open.hidden = true;
    target.replaceChildren(link('К проверкам', ''), card('Итоговый отчёт', node('h3', data.title),
      node('p', `${data.restaurant_name} · ${dateText(data.completed_at)}`, 'muted'),
      node('strong', scoreText(data.score), 'control-score'),
      ...(data.privacy_pending ? [notice('Часть материалов закрыта до проверки приватности.')] : []),
      button('Получить PDF', async () => {
        output.textContent = 'Подготавливаем PDF…';
        const result = await api('pdf', { id });
        if (!valid()) return;
        open.hidden = false;
        output.textContent = `PDF получен · ${Math.max(1, Math.round(result.size / 1024))} КБ`;
      }, errorTo(output), false), open, output));
    const violations = node('section', '', 'section');
    violations.append(node('h2', `Нарушения · ${data.violations.length}`));
    if (!data.violations.length) violations.append(notice('Нарушений нет.'));
    for (const violation of data.violations) {
      const correction = violation.correction;
      violations.append(card(violation.text, node('p', violation.section, 'muted'),
        ...(violation.comment ? [node('p', violation.comment)] : []),
        node('p', correction ? `Устранение · ${outcomes[correction.status] ?? correction.status}` : 'Статус устранения недоступен', 'muted'),
        ...violation.before_photo_ids.map((photo_id, index) => imageViewer(`Фото нарушения ${index + 1}`, 'reportPhoto', { id, photo_id }, valid)),
        ...(correction?.after_photo_ids ?? []).map((photo_id, index) => imageViewer(`Фото устранения ${index + 1}`, 'correctionPhoto', { id: Number(correction!.id), kind: 'after', photo_id }, valid))));
    }
    target.append(violations, card('История сопоставимых проверок', ...data.history.map(item =>
      node('p', `${dateText(item.completed_at)} · ${scoreText(item.score)}`))));
    for (const section of data.sections) {
      const details = node('details', '', 'card control-card');
      details.append(node('summary', section.title));
      for (const item of section.items) {
        const result = item.value == null ? '' : answerLabels[String(item.value)] ?? String(item.value);
        details.append(card(item.text, node('p', [outcomes[item.status], result].filter(Boolean).join(' · '), 'muted'),
          ...(item.comment ? [node('p', item.comment)] : []),
          ...item.photo_ids.map((photo_id, index) => imageViewer(`Фото ответа ${index + 1}`, 'reportPhoto', { id, photo_id }, valid))));
      }
      target.append(details);
    }
  }

  async function tasks(target: HTMLElement, valid: () => boolean) {
    const { tasks: items } = await api('tasks');
    if (!valid()) return;
    knownTasks = items;
    target.replaceChildren(link('К проверкам', ''), node('h2', 'Задачи по устранению'));
    if (!items.length) target.append(notice('Нет назначенных задач.'));
    for (const item of items) target.append(card(item.description, node('p', item.restaurant_name, 'muted'),
      node('p', [outcomes[item.status], dateText(item.due_at)].filter(Boolean).join(' · ')), link('Открыть задачу', `task/${item.id}`)));
  }

  async function task(id: number, target: HTMLElement, valid: () => boolean) {
    const items = knownTasks ?? (await api('tasks')).tasks;
    const actorTask = items.find(item => item.id === id);
    if (!actorTask) throw new Error('not_found');
    const evidence = await api('taskEvidence', { id });
    if (!valid()) return;
    const output = notice('');
    const error = errorTo(output);
    const actions = node('div', '', 'control-actions');
    async function change(action: string, body: Record<string, unknown> = {}) {
      output.textContent = 'Сохраняем задачу…';
      try { await api('task', { id, action, ...body }); }
      catch (failure) {
        if (!(failure instanceof Error) || failure.message !== 'network') throw failure;
        const refreshed = (await api('tasks')).tasks.find(entry => entry.id === id);
        if (!refreshed || refreshed.status === actorTask!.status) throw failure;
      }
      if (valid()) location.replace('#control/tasks');
    }
    if (actorTask.status === 'new') actions.append(button('Взять в работу', () => change('start'), error, false));
    if (actorTask.status === 'in_progress') {
      const comment = node('textarea');
      comment.maxLength = 4000;
      let file: File | undefined;
      const selected = notice('');
      const pick = picker('Фото устранения', choice => { file = choice; selected.textContent = `Выбрано · ${choice.name}`; });
      actions.append(field('Что исправлено?', comment), pick.label, selected, button('Отправить на проверку', async () => {
        if (!file || !comment.value.trim()) { output.textContent = 'Добавьте фото и опишите исправление.'; return; }
        const image = await encodeControlImage(await prepareControlImage(file));
        if (valid()) await change('submit', { comment: comment.value.trim(), photo: image });
      }, error, false));
    }
    target.replaceChildren(link('К задачам', 'tasks'), taskSummary(actorTask), actions, output,
      ...evidence.before_photos.map((photo, index) => imageViewer(`Фото до исправления ${index + 1}`, 'taskPhoto', { id, kind: 'before', photo_id: photo.id }, valid)),
      ...evidence.after.map((photo, index) => imageViewer(`Фото после исправления ${index + 1}`, 'taskPhoto', { id, kind: 'after', photo_id: photo.id }, valid)),
      card('История задачи', ...evidence.history.map(item => node('p', [dateText(item.created_at),
        ({ assign: 'Назначена', start: 'Взята в работу', submit: 'Отправлена', approve: 'Принята', return: 'Возвращена' } as Record<string, string>)[item.action], item.comment].filter(Boolean).join(' · ')))));
  }

  function taskSummary(item: Task) {
    return card(item.description, node('p', item.restaurant_name, 'muted'), node('p', outcomes[item.status] ?? item.status));
  }

  function show(target: HTMLElement, path: string) {
    detach();
    current = target;
    const ticket = generation;
    const valid = () => current === target && generation === ticket && !!identity()?.modules.control;
    const open = async () => {
      target.replaceChildren(notice('Загрузка CONTROL…'));
      try {
        if (path === 'start') await start(target, valid);
        else if (path === 'tasks' && identity()?.role !== 'guest') await tasks(target, valid);
        else {
          const match = /^(check|report|task)\/([1-9]\d{0,14})$/.exec(path);
          if (!match) await dashboard(target, valid);
          else if (match[1] === 'check') await audit(Number(match[2]), target, valid);
          else if (match[1] === 'report') await report(Number(match[2]), target, valid);
          else if (identity()?.role !== 'guest') await task(Number(match[2]), target, valid);
          else throw new Error('forbidden');
        }
      } catch (error) {
        if (!valid()) return;
        const output = notice(controlError(error));
        target.replaceChildren(output, ...(path ? [link('К проверкам', '')] : []), button('Повторить', open, errorTo(output)));
      }
    };
    void open();
  }

  return { show, clear, detach, hasLocalChanges: () => [...drafts.values()].some(draft => draft.hasLocalChanges) };
}
