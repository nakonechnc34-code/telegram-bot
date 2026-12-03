import { readFile } from 'node:fs/promises';

const [, , port, fixture] = process.argv;
const { account } = JSON.parse(await readFile(fixture, 'utf8'));
const origin = `http://127.0.0.1:${port}`;

// Fill fields through the debug WebView so emulator keyboard timing cannot drop characters.
// The Android smoke still taps the real submit button and the APK authenticates against TLS.
async function fill() {
  const response = await fetch(`${origin}/json/list`, { signal: AbortSignal.timeout(3000) });
  const pages = await response.json();
  const page = pages.find(item => item.type === 'page' && /^https:\/\/localhost(?:\/|$)/.test(item.url));
  const path = new URL(page.webSocketDebuggerUrl).pathname;
  const socket = new WebSocket(`ws://127.0.0.1:${port}${path}`);
  try {
    await new Promise((resolve, reject) => {
      socket.addEventListener('open', resolve, { once: true });
      socket.addEventListener('error', reject, { once: true });
    });
    const expression = `(() => {
      const username = document.getElementById('username');
      const password = document.getElementById('password');
      if (!username || !password || username.disabled || password.disabled) return false;
      username.value = ${JSON.stringify(account.login)};
      password.value = ${JSON.stringify(account.password)};
      return true;
    })()`;
    return await new Promise((resolve, reject) => {
      socket.addEventListener('error', reject, { once: true });
      socket.addEventListener('message', ({ data }) => {
        const reply = JSON.parse(data);
        if (reply.id === 1) resolve(reply.result?.result?.value === true);
      });
      socket.send(JSON.stringify({ id: 1, method: 'Runtime.evaluate', params: { expression, returnByValue: true } }));
    });
  } finally {
    socket.close();
  }
}

const timeout = setTimeout(() => {
  console.error('Cannot fill the debug Android sign-in form within 10 seconds.');
  process.exit(1);
}, 10_000);

try {
  if (!(await fill())) throw new Error('Form unavailable');
} catch {
  // Never print protocol replies or field values.
  console.error('Cannot fill the debug Android sign-in form.');
  process.exitCode = 1;
} finally {
  clearTimeout(timeout);
}
