import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createServer } from 'node:net';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import { setTimeout as pause } from 'node:timers/promises';

const { chromium } = await import(pathToFileURL(resolve(process.argv[2])).href);
const socket = createServer();
await new Promise((done, reject) => socket.listen(0, '127.0.0.1', done).on('error', reject));
const port = socket.address().port;
await new Promise(done => socket.close(done));
const origin = `http://127.0.0.1:${port}`;
const root = fileURLToPath(new URL('..', import.meta.url));
const vite = fileURLToPath(new URL('../node_modules/vite/bin/vite.js', import.meta.url));
const service = spawn(process.execPath, [vite, 'preview', '--host', '127.0.0.1', '--port', String(port), '--strictPort'],
  { cwd: root, windowsHide: true, stdio: 'ignore' });
let browser;
try {
  for (let i = 0; i < 100; i++) {
    if (service.exitCode !== null) throw new Error('Preview exited');
    try { if ((await fetch(origin)).ok) break; } catch {}
    await pause(100);
  }
  browser = await chromium.launch({ channel: 'msedge', headless: true, args: [
    '--disable-background-networking', '--disable-component-update', '--disable-sync',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
  ] });
  const blocked = [];
  const errors = [];
  const context = await browser.newContext({ serviceWorkers: 'block' });
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin || url.pathname.startsWith('/api/')) {
      blocked.push(url.origin + url.pathname);
      return route.abort();
    }
    return route.continue();
  });
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(error.message));
  for (const width of [320, 375, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(origin + '/flow.html#today');
    await page.getByRole('button', { name: '섹터맵으로 이동' }).waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `overflow at ${width}`);
    await page.getByRole('button', { name: '섹터맵으로 이동' }).click();
  }
  await page.getByText('주요 뉴스', { exact: true }).first().waitFor();
  await page.goto(origin + '/flow.html?start=empty#today');
  await page.getByRole('button', { name: '수동 계좌 만들기' }).waitFor();
  await page.goto(origin + '/flow.html#brief-open');
  await page.getByRole('heading', { name: /브리핑/ }).first().waitFor();
  await page.goto(origin + '/');
  await page.locator('h1').first().waitFor();
  assert.deepEqual(blocked, []);
  assert.deepEqual(errors, []);
  console.log('PASS independent design entries, four viewport widths, market-to-map, empty and pinned views; no external/API requests');
} finally {
  await browser?.close();
  if (service.exitCode === null) {
    const exit = once(service, 'exit');
    service.kill();
    await exit;
  }
}
