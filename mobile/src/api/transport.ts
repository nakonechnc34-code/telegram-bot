const XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
const PDF = 'application/pdf';
const JSON_TYPE = 'application/json';

const endpoints = {
  health: { path: '/api/health', method: 'GET', mime: JSON_TYPE },
  controlPhoto: { path: '/api/control/checks/photo', method: 'POST', mime: JSON_TYPE },
  controlPdf: { path: '/api/control/checks/operational/pdf', method: 'POST', mime: PDF },
  salesExcel: { path: '/api/sales/export', method: 'POST', mime: XLSX },
  timesheetExcel: { path: '/api/timesheet/export_excel', method: 'GET', mime: XLSX },
} as const;

export type Operation = keyof typeof endpoints;

export interface ApiRequest {
  json?: Record<string, unknown>;
  token?: string;
  query?: {
    date_from: string;
    date_to: string;
    only_me?: 'true';
  };
  signal?: AbortSignal;
}

export interface ApiDocument {
  bytes: Uint8Array;
  mime: typeof XLSX | typeof PDF;
  name: string;
}

export interface ApiTransport {
  request(operation: 'health' | 'controlPhoto', options?: ApiRequest): Promise<unknown>;
  request(operation: 'controlPdf' | 'salesExcel' | 'timesheetExcel', options: ApiRequest): Promise<ApiDocument>;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(`Сервер отклонил запрос (HTTP ${status}).`);
    this.status = status;
  }
}

function httpsOrigin(value: string) {
  const url = new URL(value);
  if (url.protocol !== 'https:' || (value !== url.origin && value !== url.origin + '/')) {
    throw new Error('Требуется точный HTTPS origin.');
  }
  return url.origin;
}

function readFilename(header: string | null, extension: string) {
  const fallback = 'wokker-report.' + extension;
  if (!header) return fallback;
  const encoded = /(?:^|;)\s*filename\*=UTF-8''([^;]+)/i.exec(header)?.[1];
  const name = /(?:^|;)\s*filename="([^"]*)"|(?:^|;)\s*filename=([^;]+)/i.exec(header);
  let candidate = name?.[1] ?? name?.[2] ?? '';
  if (encoded) {
    try {
      candidate = decodeURIComponent(encoded.trim());
    } catch {
      return fallback;
    }
  }
  candidate = candidate.trim();
  if (!candidate.toLowerCase().endsWith('.' + extension) || candidate.startsWith('.') ||
      candidate.length > 150 || /[\u0000-\u001f\u007f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]/u.test(candidate)) {
    return fallback;
  }
  return candidate;
}

async function readBytes(response: Response, maxBytes: number) {
  const reader = response.body?.getReader();
  if (!reader) throw new Error('Сервер вернул пустой ответ.');
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    if (Number(response.headers.get('content-length')) > maxBytes) {
      throw new Error('Ответ превышает допустимый размер.');
    }
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > maxBytes) throw new Error('Ответ превышает допустимый размер.');
      chunks.push(value);
    }
  } catch (error) {
    await reader.cancel().catch(() => undefined);
    throw error;
  } finally {
    reader.releaseLock();
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return bytes;
}

function documentSignature(bytes: Uint8Array, mime: ApiDocument['mime']) {
  const expected = mime === PDF ? [0x25, 0x50, 0x44, 0x46, 0x2d] : [0x50, 0x4b, 0x03, 0x04];
  return expected.every((value, index) => bytes[index] === value);
}

export class HttpsApiTransport implements ApiTransport {
  private readonly origin: string;
  private readonly timeoutMs: number;

  constructor(origin: string, trustedOrigins: readonly string[], timeoutMs = 15_000) {
    this.origin = httpsOrigin(origin);
    this.timeoutMs = timeoutMs;
    if (!trustedOrigins.map(httpsOrigin).includes(this.origin)) {
      throw new Error('Сервер не входит в список доверенных адресов.');
    }
  }

  request(operation: 'health' | 'controlPhoto', options?: ApiRequest): Promise<unknown>;
  request(operation: 'controlPdf' | 'salesExcel' | 'timesheetExcel', options: ApiRequest): Promise<ApiDocument>;
  async request(operation: Operation, options: ApiRequest = {}) {
    if (!Object.hasOwn(endpoints, operation)) throw new Error('Операция недоступна.');
    const { path, method, mime } = endpoints[operation];
    const url = new URL(path, this.origin);
    if (operation === 'timesheetExcel') {
      const { date_from, date_to, only_me } = options.query ?? {};
      if (!date_from || !date_to || !/^\d{4}-\d{2}-\d{2}$/.test(date_from) ||
          !/^\d{4}-\d{2}-\d{2}$/.test(date_to) || (only_me !== undefined && only_me !== 'true')) {
        throw new Error('Некорректный период выгрузки.');
      }
      url.searchParams.set('date_from', date_from);
      url.searchParams.set('date_to', date_to);
      if (only_me) url.searchParams.set('only_me', only_me);
    }
    const headers = new Headers({ Accept: mime });
    if (operation !== 'health') {
      if (!options.token || !/^[A-Za-z0-9._~-]{32,256}$/.test(options.token)) {
        throw new Error('Для этой операции нужен токен доступа.');
      }
      headers.set('Authorization', 'Bearer ' + options.token);
    }
    let body: string | undefined;
    if (method === 'POST') {
      if (!options.json) throw new Error('Запрос требует JSON.');
      headers.set('Content-Type', JSON_TYPE);
      body = JSON.stringify(options.json);
    }

    const abort = new AbortController();
    const cancel = () => abort.abort(options.signal?.reason);
    if (options.signal?.aborted) cancel();
    options.signal?.addEventListener('abort', cancel, { once: true });
    const timer = setTimeout(() => abort.abort(new DOMException('Сервер не ответил вовремя.', 'TimeoutError')), this.timeoutMs);
    try {
      const response = await fetch(url, {
        method, headers, body, signal: abort.signal,
        redirect: 'error',
        credentials: 'omit',
        cache: 'no-store',
        referrerPolicy: 'no-referrer',
      });
      if (!response.ok) {
        await response.body?.cancel();
        throw new ApiError(response.status);
      }
      if (response.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== mime) {
        await response.body?.cancel();
        throw new Error('Сервер вернул неожиданный тип ответа.');
      }
      const bytes = await readBytes(response, mime === JSON_TYPE ? 1024 * 1024 : 25 * 1024 * 1024);
      if (mime === JSON_TYPE) return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
      if (!documentSignature(bytes, mime)) throw new Error('Файл не соответствует ожидаемому формату.');
      const extension = mime === PDF ? 'pdf' : 'xlsx';
      return { bytes, mime, name: readFilename(response.headers.get('content-disposition'), extension) };
    } finally {
      clearTimeout(timer);
      options.signal?.removeEventListener('abort', cancel);
    }
  }
}

interface PhotoDraft {
  id: number;
  question_key: string;
  revision: number;
  gallery_slot: number;
  request_id: string;
}

export async function uploadControlPhoto(
  transport: ApiTransport, image: Blob, draft: PhotoDraft, token: string, signal?: AbortSignal,
) {
  if (!['image/jpeg', 'image/png'].includes(image.type) || image.size === 0 || image.size > 5 * 1024 * 1024) {
    throw new Error('Выберите PNG или JPEG размером до 5 МБ.');
  }
  const bytes = new Uint8Array(await image.arrayBuffer());
  const chunks: string[] = [];
  for (let offset = 0; offset < bytes.length; offset += 8192) {
    chunks.push(String.fromCharCode(...bytes.subarray(offset, offset + 8192)));
  }
  return transport.request('controlPhoto', { json: { ...draft, photo: btoa(chunks.join('')) }, token, signal });
}
