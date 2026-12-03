import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import test from 'node:test';
import { HttpsApiTransport, uploadControlPhoto } from '../src/api/transport.ts';

const fixture = JSON.parse(fs.readFileSync(process.env.MOBILE_STAND_READY!, 'utf8'));
const api = new HttpsApiTransport(fixture.origin, [fixture.origin]);
const python = process.env.MOBILE_STAND_PYTHON!;
const period = { date_from: '2026-01-01', date_to: '2026-01-31' };

function workbook(bytes: Uint8Array): { sheet: string; row: unknown[] } {
  const script = [
    'import io, json, sys',
    'from openpyxl import load_workbook',
    'wb = load_workbook(io.BytesIO(sys.stdin.buffer.read()), read_only=True, data_only=True)',
    'ws = wb.active',
    'print(json.dumps({"sheet": ws.title, "row": list(ws.values)[1]}, default=str))',
    'wb.close()',
  ].join('\n');
  return JSON.parse(execFileSync(python, ['-c', script], { input: bytes, encoding: 'utf8' }));
}

test('existing health route gets JSON over trusted TLS', async () => {
  const health = await api.request('health') as Record<string, unknown>;
  assert.equal(health.status, 'healthy');
  assert.equal(health.database, 'ok');
});

test('existing CONTROL handler stores PNG and returns a real PDF', async () => {
  const png = execFileSync(python, ['-c', 'import sys; from PIL import Image; Image.new("RGB",(16,16),"red").save(sys.stdout.buffer,format="PNG")']);
  const token = fixture.control;
  const draft = { id: fixture.check, question_key: '0:0', revision: 0, gallery_slot: 0, request_id: 'a'.repeat(32) };
  const upload = await uploadControlPhoto(api, new Blob([new Uint8Array(png)], { type: 'image/png' }), draft, token) as { id: number; revision: number };
  assert.equal(upload.revision, 1);
  assert.ok(Number(upload.id) > 0);
  assert.deepEqual(await uploadControlPhoto(api, new Blob([new Uint8Array(png)], { type: 'image/png' }), draft, token), upload);

  const answers = { '0:0': { value: 'yes', comment: '' } };
  async function post(path: string, payload: object) {
    const response = await fetch(fixture.origin + '/api/control/checks/' + path, {
      method: 'POST', redirect: 'error',
      headers: { 'content-type': 'application/json', authorization: 'Bearer ' + token },
      body: JSON.stringify(payload),
    });
    const text = await response.text();
    assert.equal(response.status, 200, text);
    return JSON.parse(text);
  }
  const saved = await post('draft/save', {
    id: fixture.check, revision: upload.revision, draft: { answers, comments: {}, index: 0 },
  });
  await post('complete', { id: fixture.check, revision: saved.revision, answers });
  const pdf = await api.request('controlPdf', { token, json: { id: fixture.check } });
  assert.match(pdf.name, /\.pdf$/);
  assert.ok(pdf.bytes.length > 10_000);
  assert.match(Buffer.from(pdf.bytes).subarray(-100).toString('ascii'), /%%EOF/);
});

test('real SALES and Табель workbooks contain the synthetic rows', async () => {
  const sales = await api.request('salesExcel', {
    token: fixture.sales, json: { restaurant_key: fixture.restaurant, ...period },
  });
  const sale = workbook(sales.bytes);
  assert.equal(sale.sheet, 'Товарооборот');
  assert.equal(sale.row[4], 'Учебная позиция');
  assert.equal(sale.row[7], 340);
  const timesheet = await api.request('timesheetExcel', { token: fixture.timesheet, query: { ...period, only_me: 'true' } });
  const hours = workbook(timesheet.bytes);
  assert.equal(hours.sheet, 'Табель');
  assert.deepEqual(hours.row.slice(1, 6), ['HR', 'Учебный ресторан', 8, 300, 2400]);
});

test('existing protected routes reject absent session or another module token', async () => {
  await assert.rejects(api.request('controlPdf', { token: fixture.sales, json: { id: fixture.check } }), { status: 403 });
  await assert.rejects(api.request('timesheetExcel', { token: fixture.control, query: period }), { status: 401 });
  await assert.rejects(api.request('salesExcel', { token: 'z'.repeat(48), json: period }), { status: 403 });
});
