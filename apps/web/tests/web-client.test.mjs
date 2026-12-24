import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';
import { after, test } from 'node:test';
import { createServer } from 'vite';

const vite = await createServer({
  configFile: false,
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, watch: null, ws: false },
});
after(() => vite.close());
const { createApiClient } = await vite.ssrLoadModule('/@fs/' +
  new URL('../../../packages/investkitchen-client/apiClient.ts', import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/, ''));
const { isMarketEdition } = await vite.ssrLoadModule('/@fs/' +
  new URL('../../../packages/investkitchen-client/marketEdition.ts', import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/, ''));
const { createExampleTransport } = await vite.ssrLoadModule('/src/exampleTransport.ts');
const { readRoute, href } = await vite.ssrLoadModule('/src/routes.ts');
const signal = new AbortController().signal;
const query = { market: 'KR', trade_date: '2026-06-05' };
const routeKeys = ['page', 'date', 'phase', 'edition', 'candidate', 'materials', 'comparison', 'source'];
function assertRouteState(actual, expected) {
  for (const key of routeKeys) assert.equal(actual[key], expected[key], key);
}

test('isolated example opens a validated edition with a stable candidate route', async () => {
  const api = createApiClient(createExampleTransport());
  const result = await api.findEdition(query, signal);
  assert.equal(result.kind, 'ready');
  assert.equal(result.data.status, 'ok');
  const detail = await api.getEdition(result.data.edition_id, '', signal);
  assert.equal(detail.kind, 'ready');
  const route = { page: 'chat', date: query.trade_date, phase: 'preopen',
    edition: detail.edition.edition_id, candidate: detail.edition.candidates[1].candidate_id };
  assertRouteState(readRoute(href(route)), route);
  assert.equal((await api.findEdition({ ...query, kind: 'intraday' }, signal)).data.status, 'not_published');
});

test('edition themes accept string arrays and legacy editions without themes', () => {
  const editionId = '8f14e45f-ea82-4a8d-9a73-1a2b3c4d5e6f';
  const edition = {
    status: 'ok', edition_id: editionId, revision: 1, source_cutoff_at: '2026-06-05T08:00:00+09:00',
    title: '시황 예시', summary: '요약', candidates: [], sources: [],
  };
  assert.equal(isMarketEdition({ ...edition, themes: ['반도체', '전력'] }, editionId), true);
  assert.equal(isMarketEdition(edition, editionId), true);
  for (const themes of [null, '반도체', {}, ['반도체', 2], [null], [undefined]]) {
    assert.equal(isMarketEdition({ ...edition, themes }, editionId), false, JSON.stringify(themes));
  }
});

test('edition route state restores only for a valid pinned today or chat route', () => {
  const edition = '8f14e45f-ea82-4a8d-9a73-1a2b3c4d5e6f';
  const today = {
    page: 'today', date: '2026-06-05', phase: 'intraday', edition,
    materials: true, comparison: true, source: 'b_rank-1',
  };
  const todayHref = href(today);
  assertRouteState(readRoute(todayHref), today);
  const todayParams = new URLSearchParams(todayHref.split('?')[1]);
  assert.equal(todayParams.get('materials'), '1');
  assert.equal(todayParams.get('comparison'), '1');
  assert.equal(todayParams.get('source'), 'b_rank-1');

  const chat = { page: 'chat', date: today.date, edition, materials: false, source: 'source_2' };
  const chatHref = href(chat);
  assertRouteState(readRoute(chatHref), chat);
  assert.equal(new URLSearchParams(chatHref.split('?')[1]).get('materials'), '0');
  assert.equal(new URLSearchParams(chatHref.split('?')[1]).has('comparison'), false);
  const maxSource = { page: 'today', edition, source: 's'.repeat(64) };
  assertRouteState(readRoute(href(maxSource)), maxSource);

  const oldLink = '#/chat?date=2026-06-05&phase=intraday&edition=' + edition + '&candidate=KRX:005930';
  assertRouteState(readRoute(oldLink), {
    page: 'chat', date: '2026-06-05', phase: 'intraday', edition, candidate: 'KRX:005930',
  });
  const restoredOldLink = readRoute(oldLink);
  assert.equal(href(restoredOldLink), oldLink.replace('KRX:005930', 'KRX%3A005930'));

  for (const route of [
    '#/today?materials=1&comparison=1&source=valid',
    '#/today?edition=invalid&materials=1&comparison=1&source=valid',
    `#/research?edition=${edition}&materials=1&comparison=1&source=valid`,
  ]) {
    const restored = readRoute(route);
    assert.equal(restored.page, route.startsWith('#/research') ? 'research' : 'today');
    assert.equal(restored.materials, undefined);
    assert.equal(restored.comparison, undefined);
    assert.equal(restored.source, undefined);
  }
  const invalidValues = readRoute(`#/today?edition=${edition}&materials=yes&comparison=0&source=%3Fbad`);
  assert.equal(invalidValues.page, 'today');
  assert.equal(invalidValues.edition, edition);
  assert.equal(invalidValues.materials, undefined);
  assert.equal(invalidValues.comparison, undefined);
  assert.equal(invalidValues.source, undefined);
  for (const source of ['', 's'.repeat(65), '?bad']) {
    const params = new URLSearchParams({ edition, source });
    assert.equal(readRoute(`#/today?${params}`).source, undefined, `source length/content: ${source.length}`);
  }
  const omitted = href({ page: 'today', edition, date: today.date, phase: 'intraday' });
  assert.equal(new URLSearchParams(omitted.split('?')[1]).has('materials'), false);
  assert.equal(new URLSearchParams(omitted.split('?')[1]).has('comparison'), false);
  assert.equal(new URLSearchParams(omitted.split('?')[1]).has('source'), false);
});

test('client refuses malformed selections and picks the HTTP status for a source failure', async () => {
  let code = 200;
  const api = createApiClient({
    profile: 'product',
    async get(path, { headers }) {
      assert.equal(path, '/api/v1/market-editions?market=KR&trade_date=2026-06-05');
      assert.deepEqual(headers, { Accept: 'application/json' });
      return Response.json({ status: 'ok', ...query, edition_id: '../wrong' }, { status: code });
    },
  });
  assert.equal((await api.findEdition(query, signal)).kind, 'api-error');
  code = 503;
  assert.deepEqual(await api.findEdition(query, signal), { kind: 'api-error', status: 503 });
  code = 403;
  assert.deepEqual(await api.findEdition(query, signal), { kind: 'forbidden' });
});

test('web views use the client rather than calling a transport directly', async () => {
  const dir = new URL('../src/', import.meta.url);
  for (const name of await readdir(dir)) {
    if (!name.endsWith('.svelte')) continue;
    const source = await readFile(new URL(name, dir), 'utf8');
    assert.doesNotMatch(source, /\b(?:fetch|invoke)\s*\(/, name);
  }
});
