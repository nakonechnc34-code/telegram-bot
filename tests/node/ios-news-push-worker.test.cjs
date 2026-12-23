const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../../frontend/sw.js'), 'utf8');
const kind = 'wokker.ios.news.v1';
const origin = 'https://wokkeruser.ru';

function worker() {
    const handlers = {}, shown = [], opened = [], pending = [];
    let closed = 0;
    vm.runInNewContext(source, {
        URL,
        self: {location: {origin}, addEventListener(name, fn) { handlers[name] = fn; },
            registration: {async showNotification(title, options) { shown.push({title, ...options}); }},
            clients: {async openWindow(url) { opened.push(url); }}}
    });
    const waitUntil = promise => pending.push(promise);
    return {
        shown, opened, pending,
        receive(data) { handlers.push({data, waitUntil}); },
        click(data) { handlers.notificationclick({notification: {data, close() { closed++; }}, waitUntil}); },
        closed: () => closed
    };
}

test('iPhone worker ignores Android release, work markers, and malformed payloads', () => {
    const w = worker();
    w.receive(null);
    w.receive({json() { throw new SyntaxError('invalid JSON'); }});
    for (const payload of [null, 3, [], 'x', {kind: 'android_release'}, {kind: 'work_event'},
        {kind, title: 'Private detail'}, {kind, url: 'https://other.invalid'}]) {
        w.receive({json: () => payload});
    }
    assert.equal(w.pending.length, 0);
    assert.deepEqual(w.shown, []);
});

test('iPhone news notification has no headline, private data or Android version', async () => {
    const w = worker();
    w.receive({json: () => ({kind})});
    assert.equal(w.pending.length, 1);
    await w.pending[0];
    assert.deepEqual(JSON.parse(JSON.stringify(w.shown)),
        [{title: 'Wokker', body: 'Новая новость в Wokker.', data: {kind}}]);
});

test('Only iPhone news taps are handled, and only the fixed news route opens', async () => {
    const w = worker();
    w.click(undefined);
    w.click({kind: 'android_release'});
    assert.equal(w.closed(), 0);
    assert.deepEqual(w.opened, []);
    w.click({kind, url: 'https://other.invalid'});
    assert.equal(w.closed(), 1);
    assert.equal(w.pending.length, 1);
    await w.pending[0];
    assert.deepEqual(w.opened, [origin + '/mobile/news']);
});

test('work push uses a fixed local destination and no user data or APK payloads', async () => {
    const w=worker(), handle='aa000000-0000-4000-8000-000000000033';
    for (const bad of [{kind:'android.release',handle},{kind:'wokker.ios.schedule.v2',handle:'https://test.invalid'},
        {kind:'wokker.ios.news.v2',handle,url:'/admin'}, {kind:'wokker.ios.unknown.v2',handle}]) {
        w.receive({json:()=>bad});
        w.click(bad);
    }
    assert.equal(w.pending.length,0);
    for(const topic of ['news','schedule']) {
        const marker={kind:'wokker.ios.'+topic+'.v2',handle};
        w.receive({json:()=>marker});
        assert.equal(w.shown.at(-1).tag,handle);
        w.click(w.shown.at(-1).data);
    }
    await Promise.all(w.pending);
    assert.deepEqual(w.opened,Array(2).fill(origin+'/mobile#work-'+handle));
    assert.equal(w.closed(),2);
});
