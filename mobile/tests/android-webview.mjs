import { readFile } from 'node:fs/promises';
import { setTimeout as delay } from 'node:timers/promises';

const [, , port, action, selector, label = ''] = process.argv;
const deadline = Date.now() + 12_000;
const base = `127.0.0.1:${port}`;

async function connect() {
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://${base}/json/list`, { signal: AbortSignal.timeout(1000) });
      const page = (await response.json()).find(item => item.type === 'page' && new URL(item.url).origin === 'https://localhost');
      if (page) {
        const socket = new WebSocket(`ws://${base}${new URL(page.webSocketDebuggerUrl).pathname}`);
        await new Promise((resolve, reject) => {
          socket.addEventListener('open', resolve, { once: true });
          socket.addEventListener('error', reject, { once: true });
        });
        return socket;
      }
    } catch { /* The WebView may still be starting. */ }
    await delay(200);
  }
  throw new Error('WebView unavailable');
}

function locate({ selector, label }) {
  const normalize = value => value.trim().replace(/\s+/g, ' ');
  const element = Array.from(document.querySelectorAll(selector)).find(node =>
    (!label || node.getAttribute('aria-label') === label || normalize(node.textContent) === label)
      && node.getClientRects().length && !node.matches(':disabled'),
  );
  if (!element) return null;
  const hit = () => {
    const rect = element.getBoundingClientRect();
    const x = (rect.left + rect.right) / 2;
    const y = (rect.top + rect.bottom) / 2;
    return element.contains(document.elementFromPoint(x, y)) ? { x, y } : null;
  };
  const visible = hit();
  if (visible) return visible;
  element.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  return hit();
}

function value({ selector, label, action }) {
  const field = document.querySelector(selector);
  if (!field || field.disabled || !field.getClientRects().length) return false;
  if (action === 'checkValue') return field.value === label;
  field.value = label;
  field.dispatchEvent(new Event('input', { bubbles: true }));
  field.dispatchEvent(new Event('change', { bubbles: true }));
  return field.value === label;
}

function fill(account) {
  const username = document.getElementById('username');
  const password = document.getElementById('password');
  if (!username || !password || username.disabled || password.disabled) return false;
  username.value = account.login;
  password.value = account.password;
  return true;
}

async function run(socket) {
  let nextId = 0;
  function call(method, params) {
    const id = ++nextId;
    return new Promise((resolve, reject) => {
      const listener = ({ data }) => {
        const reply = JSON.parse(data);
        if (reply.id !== id) return;
        socket.removeEventListener('message', listener);
        if (reply.error || reply.result?.exceptionDetails) reject(new Error('WebView command failed'));
        else resolve(reply.result);
      };
      socket.addEventListener('message', listener);
      socket.send(JSON.stringify({ id, method, params }));
    });
  }
  const gesture = action === 'confirm' ? 'tap' : action;
  if (action === 'confirm') {
    await call('Page.enable', {});
    socket.addEventListener('message', ({ data }) => {
      if (JSON.parse(data).method === 'Page.javascriptDialogOpening') void call('Page.handleJavaScriptDialog', { accept: true });
    });
  }
  const expression = action === 'fill'
    ? `(${fill})(${JSON.stringify(JSON.parse(await readFile(selector, 'utf8')).account)})`
    : action === 'file'
      ? `document.querySelector(${JSON.stringify(selector)})`
      : `(${action === 'value' || action === 'checkValue' ? value : locate})(${JSON.stringify({ selector, label, action: gesture })})`;
  while (Date.now() < deadline) {
    const { result } = await call('Runtime.evaluate', { expression, returnByValue: action !== 'file' });
    if (action === 'file' && result.objectId) {
      await call('DOM.setFileInputFiles', { files: [label], objectId: result.objectId });
      return;
    }
    if (result.value) {
      if (gesture === 'tap') {
        await call('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [result.value] });
        await call('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
      }
      return;
    }
    await delay(150);
  }
  throw new Error('WebView action timed out');
}

const target = action === 'fill' ? 'test login fields' : `${selector} ${label}`;
const timer = setTimeout(() => {
  console.error(`Android WebView timed out: ${action} ${target}`);
  process.exit(1);
}, 15_000);

let socket;
try {
  socket = await connect();
  await run(socket);
} catch {
  // Never emit protocol replies or field values.
  console.error(`Android WebView could not ${action}: ${target}`);
  process.exitCode = 1;
} finally {
  socket?.close();
  clearTimeout(timer);
}
