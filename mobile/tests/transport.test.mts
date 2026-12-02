import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiError, HttpsApiTransport, uploadControlPhoto } from '../src/api/transport.ts';

const origin = 'https://mobile-stand.invalid';
const token = 'a'.repeat(48);

test('requires a canonical and explicitly trusted HTTPS origin', () => {
  for (const address of [
    'http://mobile-stand.invalid',
    'https://mobile-stand.invalid.evil.invalid',
    'https://mobile-stand.invalid:8443',
    'https://mobile-stand.invalid/example',
    'https://someone@mobile-stand.invalid',
  ]) {
    assert.throws(() => new HttpsApiTransport(address, [origin]), /HTTPS|доверенных/);
  }
  assert.doesNotThrow(() => new HttpsApiTransport(origin + '/', [origin]));
});

test('sends Bearer only in headers and forbids redirects and cookies', async t => {
  t.mock.method(globalThis, 'fetch', async (url: URL, init: RequestInit) => {
    assert.equal(url.href, origin + '/api/timesheet/export_excel?date_from=2026-01-01&date_to=2026-01-31&only_me=true');
    assert.equal(new Headers(init.headers).get('authorization'), 'Bearer ' + token);
    assert.equal(init.redirect, 'error');
    assert.equal(init.credentials, 'omit');
    assert.equal(init.referrerPolicy, 'no-referrer');
    return new Response(new Uint8Array([0x50, 0x4b, 3, 4]), {
      headers: {
        'content-type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'content-disposition': 'attachment; filename="../../private.xlsx"',
      },
    });
  });
  const result = await new HttpsApiTransport(origin, [origin]).request('timesheetExcel', {
    token, query: { date_from: '2026-01-01', date_to: '2026-01-31', only_me: 'true' },
  });
  assert.equal(result.name, 'wokker-report.xlsx');
});

test('refuses missing tokens, malformed periods and unsupported operations before fetch', async t => {
  const fetch = t.mock.method(globalThis, 'fetch');
  const api = new HttpsApiTransport(origin, [origin]);
  await assert.rejects(api.request('controlPdf', { json: {} }), /токен/);
  await assert.rejects(api.request('timesheetExcel', {
    token, query: { date_from: '2026-01-01?token=invalid', date_to: '2026-01-31' },
  }), /период/);
  // @ts-expect-error negative test for a value from an untyped caller
  await assert.rejects(api.request('constructor'), /Операция недоступна/);
  assert.equal(fetch.mock.callCount(), 0);
});

test('normalizes HTTP rejection and checks MIME and binary header', async t => {
  const fetch = t.mock.method(globalThis, 'fetch');
  const api = new HttpsApiTransport(origin, [origin]);
  fetch.mock.mockImplementation(async () => new Response('private response body', { status: 403 }));
  await assert.rejects(api.request('controlPdf', { token, json: {} }), { name: 'Error', status: 403 });
  fetch.mock.mockImplementation(async () => new Response('<html>', { headers: { 'content-type': 'text/html' } }));
  await assert.rejects(api.request('controlPdf', { token, json: {} }), /тип ответа/);
  fetch.mock.mockImplementation(async () => new Response('wrong content', { headers: { 'content-type': 'application/pdf' } }));
  await assert.rejects(api.request('controlPdf', { token, json: {} }), /формату/);
  fetch.mock.mockImplementation(async () => new Response('%PDF-test', {
    headers: {
      'content-type': 'application/pdf',
      'content-disposition': "attachment; filename*=UTF-8''%D0%92%D0%9E%D0%9A%D0%9A%D0%95%D0%A0.pdf",
    },
  }));
  assert.equal((await api.request('controlPdf', { token, json: {} })).name, 'ВОККЕР.pdf');
});

test('caps streamed response and can cancel on deadline or caller request', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => new Response('x'.repeat(1024 * 1024 + 1),
    { headers: { 'content-type': 'application/json' } }));
  await assert.rejects(new HttpsApiTransport(origin, [origin]).request('health'), /размер/);
  fetch.mock.mockImplementation(async (_url, init?: RequestInit) => {
    const signal = init!.signal!;
    return new Promise((_resolve, reject) => {
      if (signal.aborted) reject(signal.reason);
      else signal.addEventListener('abort', () => reject(signal.reason), { once: true });
    });
  });
  await assert.rejects(new HttpsApiTransport(origin, [origin], 10).request('health'), { name: 'TimeoutError' });
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(new HttpsApiTransport(origin, [origin]).request('health', { signal: controller.signal }), { name: 'AbortError' });
});

test('encodes a photo in the existing CONTROL JSON contract', async t => {
  t.mock.method(globalThis, 'fetch', async (url: URL, init: RequestInit) => {
    assert.equal(url.pathname, '/api/control/checks/photo');
    assert.deepEqual(JSON.parse(init.body as string), {
      id: 1, question_key: '0:0', revision: 0, gallery_slot: 0, request_id: 'a'.repeat(32), photo: 'AP+A',
    });
    return new Response('{"id":2,"revision":1}', { headers: { 'content-type': 'application/json' } });
  });
  const api = new HttpsApiTransport(origin, [origin]);
  const draft = { id: 1, question_key: '0:0', revision: 0, gallery_slot: 0, request_id: 'a'.repeat(32) };
  await assert.rejects(uploadControlPhoto(api, new Blob(['x'], { type: 'text/plain' }), draft, token), /PNG/);
  const image = new Blob([new Uint8Array([0, 255, 128])], { type: 'image/png' });
  assert.deepEqual(await uploadControlPhoto(api, image, draft, token), { id: 2, revision: 1 });
  assert.equal(new ApiError(403).status, 403);
});
