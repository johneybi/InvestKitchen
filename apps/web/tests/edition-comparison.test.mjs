import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { createServer } from 'vite';

const vite = await createServer({
  configFile: false,
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, watch: null, ws: false },
});
after(() => vite.close());

const { baselineRequest, compareEditions } = await vite.ssrLoadModule('/@fs/' +
  new URL('../../../packages/investkitchen-client/editionComparison.ts', import.meta.url).pathname
    .replace(/^\/(?=[A-Za-z]:)/, ''));

const P2 = '00000000-0000-0000-0000-000000000002';
const P3 = '00000000-0000-0000-0000-000000000003';
const INTRADAY = '00000000-0000-0000-0000-000000000101';

function edition(options = {}) {
  const {
    edition_id = INTRADAY,
    revision = 1,
    market = 'KR',
    trade_date = '2026-12-14',
    kind = 'intraday',
    candidates = [],
  } = options;
  const baseline_edition_id = Object.hasOwn(options, 'baseline_edition_id')
    ? options.baseline_edition_id
    : P2;
  return {
    status: 'ok', edition_id, revision, market, trade_date, kind, baseline_edition_id,
    source_cutoff_at: '2026-12-14T01:00:00Z', title: 'Synthetic edition',
    summary: 'Fabricated test input.', candidates, sources: [],
  };
}

const candidate = (candidate_id) => ({ candidate_id });

test('intraday comparison honors the exact pinned P2 edition', () => {
  const intraday = edition();
  assert.deepEqual(baselineRequest(intraday), { kind: 'ready', editionId: P2 });
  assert.deepEqual(baselineRequest(edition({ kind: 'preopen' })), { kind: 'not-intraday' });
});

test('comparison rejects a later P3 edition instead of substituting it for pinned P2', () => {
  const result = compareEditions(
    edition(),
    edition({ edition_id: P3, kind: 'preopen', baseline_edition_id: undefined }),
  );

  assert.deepEqual(result, { kind: 'mismatched-baseline' });
});

test('comparison rejects a baseline from another market, date, or edition kind', async (t) => {
  const cases = [
    ['another market', { market: 'US' }],
    ['another trade date', { trade_date: '2026-12-15' }],
    ['intraday kind', { kind: 'intraday' }],
  ];

  for (const [label, overrides] of cases) {
    await t.test(label, () => {
      const result = compareEditions(
        edition(),
        edition({ edition_id: P2, kind: 'preopen', baseline_edition_id: undefined, ...overrides }),
      );
      assert.deepEqual(result, { kind: 'mismatched-baseline' });
    });
  }
});

test('baseline request distinguishes missing, malformed, and self references', async (t) => {
  const cases = [
    ['missing reference', edition({ baseline_edition_id: undefined }), { kind: 'missing-baseline' }],
    ['numeric reference', edition({ baseline_edition_id: 2 }), { kind: 'invalid-baseline' }],
    ['malformed reference', edition({ baseline_edition_id: 'P2' }), { kind: 'invalid-baseline' }],
    ['self reference', edition({ baseline_edition_id: INTRADAY }), { kind: 'invalid-baseline' }],
    ['missing market metadata', edition({ market: '', baseline_edition_id: P2 }), { kind: 'invalid-baseline' }],
    ['missing date metadata', edition({ trade_date: '', baseline_edition_id: P2 }), { kind: 'invalid-baseline' }],
  ];

  for (const [label, input, expected] of cases) {
    await t.test(label, () => assert.deepEqual(baselineRequest(input), expected));
  }
});

test('an empty candidate set on both pinned editions is a valid comparison', () => {
  const result = compareEditions(
    edition(),
    edition({ edition_id: P2, kind: 'preopen', baseline_edition_id: undefined }),
  );

  assert.deepEqual(result, { kind: 'ready', rows: [] });
});

test('candidate movement preserves order and leaves missing placements undefined', () => {
  const beforeA = candidate('A');
  const beforeB = candidate('B');
  const afterB = candidate('B');
  const afterC = candidate('C');
  const result = compareEditions(
    edition({ candidates: [afterB, afterC] }),
    edition({ edition_id: P2, kind: 'preopen', baseline_edition_id: undefined, candidates: [beforeA, beforeB] }),
  );

  assert.equal(result.kind, 'ready');
  assert.deepEqual(result.rows.map(({ candidateId }) => candidateId), ['B', 'C', 'A']);
  const rows = new Map(result.rows.map((row) => [row.candidateId, row]));

  assert.deepEqual(rows.get('B'), {
    candidateId: 'B',
    before: { position: 2, candidate: beforeB },
    after: { position: 1, candidate: afterB },
  });
  assert.equal(rows.get('C').before, undefined);
  assert.equal(rows.get('C').before?.position, undefined);
  assert.equal(rows.get('A').after, undefined);
  assert.equal(rows.get('A').after?.position, undefined);
});

test('duplicate candidate IDs make the comparison ambiguous', async (t) => {
  const cases = [
    ['duplicate in baseline', [candidate('B'), candidate('B')], [candidate('B')]],
    ['duplicate intraday candidate', [candidate('B')], [candidate('B'), candidate('B')]],
  ];

  for (const [label, before, after] of cases) {
    await t.test(label, () => {
      const result = compareEditions(
        edition({ candidates: after }),
        edition({ edition_id: P2, kind: 'preopen', baseline_edition_id: undefined, candidates: before }),
      );
      assert.deepEqual(result, { kind: 'ambiguous-candidates' });
    });
  }
});
