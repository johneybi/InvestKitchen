import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { createServer } from 'vite';

const vite = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, watch: null, ws: false } });
after(() => vite.close());
const { createNativeTransport } = await vite.ssrLoadModule('/src/nativeTransport.ts');
const { createApiClient } = await vite.ssrLoadModule('/@fs/' +
  new URL('../../../packages/investkitchen-client/apiClient.ts', import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/, ''));

test('native client selects only the IPC transport and preserves local response status', async () => {
  const calls = [];
  const transport = createNativeTransport(async (command, args) => {
    calls.push([command, args]);
    return { status: 401, body: '{}' };
  });
  const api = createApiClient(transport);
  const signal = new AbortController().signal;
  const result = await api.findEdition({ market: 'KR', trade_date: '2026-11-20' }, signal);
  assert.equal(result.kind, 'login-required');
  assert.equal(calls[0][0], 'local_request');
  assert.match(calls[0][1].path, /^\/api\/v1\/market-editions\?/);
  assert.equal(calls[0][1].method, 'GET');
  await transport.localSession('login', { subject: 'local', password: 'synthetic' }, signal);
  assert.deepEqual(calls[1][1], { method: 'POST', path: '/api/v1/local-session', body: { subject: 'local', password: 'synthetic' } });
  await transport.postLocal('/api/v1/watchlist/previews', { item: 'synthetic' }, signal);
  assert.equal(calls[2][1].path, '/api/v1/watchlist/previews');
  await transport.localSession('refresh', undefined, signal);
  assert.equal(calls[3][1].path, '/api/v1/local-session/refresh');
});

test('aborted operations are not sent', async () => {
  const transport = createNativeTransport(async () => { throw new Error('unexpected IPC'); });
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(transport.get('/healthz', { signal: controller.signal, headers: {} }), { name: 'AbortError' });
});
