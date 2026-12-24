<script lang="ts">
  import type { EditionResult } from '../../../packages/investkitchen-client/apiClient';
  import { baselineRequest, compareEditions } from '../../../packages/investkitchen-client/editionComparison';
  import type { EditionComparison } from '../../../packages/investkitchen-client/editionComparison';
  import type { MarketEdition } from '../../../packages/investkitchen-client/marketEdition';
  import { href } from './routes';

  let { edition, intradayLink, loadEdition, expanded, toggle }: {
    edition: MarketEdition;
    expanded: boolean;
    toggle: () => void;
    intradayLink: (candidateId: string) => string;
    loadEdition: (id: string, signal: AbortSignal) => Promise<EditionResult>;
  } = $props();

  type Issue = 'missing-baseline' | 'invalid-baseline' | 'not-intraday' | 'mismatched-baseline' |
    'ambiguous-candidates' | 'unavailable-edition' | 'forbidden' | 'login-required' | 'invalid-id' | 'api-error';
  type Ready = Extract<EditionComparison, { kind: 'ready' }>;
  type View = { editionId: string; attempt: number } &
    ({ issue: Issue } | { baseline: MarketEdition; rows: Ready['rows'] });

  const messages: Record<Issue, string> = {
    'missing-baseline': '이 장중판에 기준 장전판이 기록되지 않았습니다.',
    'invalid-baseline': '이 장중판의 기준 장전판 참조를 확인할 수 없습니다.',
    'not-intraday': '장중판에서 비교할 수 있습니다.',
    'mismatched-baseline': '조회한 판이 지정된 장전판의 ID·시장·거래일·시점과 일치하지 않습니다.',
    'ambiguous-candidates': '중복 후보가 있어 두 판의 순서를 비교할 수 없습니다.',
    'unavailable-edition': '이 범위에서 지정된 장전판을 찾을 수 없습니다.',
    forbidden: '지정된 장전판을 읽을 권한이 없습니다.',
    'login-required': '세션을 확인하세요.',
    'invalid-id': '지정된 장전판의 ID를 확인할 수 없습니다.',
    'api-error': '기준 장전판 조회를 완료하지 못했습니다.',
  };

  let attempt = $state(0);
  let view = $state<View>();
  const pin = $derived(baselineRequest(edition));
  const loaded = $derived(view?.editionId === edition.edition_id && view.attempt === attempt ? view : undefined);
  const sources = $derived(new Map(edition.sources.map((source) => [source.source_id, source])));

  function gapSources(candidate: MarketEdition['candidates'][number]) {
    return [...new Set(candidate.evidence.flatMap((item) => item.source_ids))]
      .flatMap((id) => sources.get(id) ?? []);
  }

  function baselineLink(baseline: MarketEdition, candidate?: string) {
    return href({ page: 'today', date: baseline.trade_date, phase: 'preopen', edition: baseline.edition_id, candidate });
  }

  async function readBaseline(current: MarketEdition, id: string, run: number, cancelled: AbortSignal) {
    const key = { editionId: current.edition_id, attempt: run };
    const response = await loadEdition(id, AbortSignal.any([cancelled, AbortSignal.timeout(10_000)]));
    if (cancelled.aborted) return;
    if (response.kind !== 'ready') {
      view = { ...key, issue: response.kind };
      return;
    }
    const comparison = compareEditions(current, response.edition);
    view = comparison.kind === 'ready'
      ? { ...key, baseline: response.edition, rows: comparison.rows }
      : { ...key, issue: comparison.kind };
  }

  $effect(() => {
    if (pin.kind !== 'ready') return;
    const controller = new AbortController();
    void readBaseline(edition, pin.editionId, attempt, controller.signal);
    return () => controller.abort();
  });
</script>

<section class="panel" aria-labelledby="intraday-comparison">
  <h2 id="intraday-comparison">장전 대비 변화</h2>
  {#if pin.kind !== 'ready'}
    <p role="status">{messages[pin.kind]}</p>
  {:else if loaded === undefined}
    <p role="status">기준 장전판 확인 중…</p>
  {:else if 'issue' in loaded}
    <p role="status">{messages[loaded.issue]}</p>
    {#if loaded.issue === 'api-error' || loaded.issue === 'unavailable-edition'}
      <button onclick={() => attempt += 1}>기준판 다시 조회</button>
    {/if}
  {:else}
    {@const baseline = loaded.baseline}
    <h3>장전에 기록한 시황과 확인 조건</h3>
    <p class="summary">{baseline.summary}</p>
    {#if baseline.coverage === 'partial' && baseline.gaps?.length}
      <p class="muted">장전 자료 공백 · {baseline.gaps.join(' · ')}</p>
    {/if}
    <dl class="metadata">
      <div><dt>기준 장전판</dt><dd>{baseline.title} · 개정 {baseline.revision}</dd></div>
      <div><dt>장전 기준 시각</dt><dd><time datetime={baseline.source_cutoff_at}>{baseline.source_cutoff_at}</time></dd></div>
      {#if baseline.accepted_at}
        <div><dt>장전 저장소 수신 시각</dt><dd><time datetime={baseline.accepted_at}>{baseline.accepted_at}</time></dd></div>
      {/if}
      <div><dt>기준 판 ID</dt><dd class="identifier">{baseline.edition_id}</dd></div>
    </dl>
    <a class="button" href={baselineLink(baseline)}>기준 장전판과 출처 열기</a>

    <div class="candidate-comparison">
      <button aria-expanded={expanded} aria-controls="comparison-rows" onclick={toggle}>종목별 순위 변화와 자료 공백</button>
    </div>
    <div id="comparison-rows" hidden={!expanded}>
      {#if expanded}
        <p class="muted">순위는 각 저장판의 후보 배열 순서입니다. 시장 참여 폭·업종별 변화·거래대금은 비교용 수치로 제공되지 않습니다.</p>
        {#each loaded.rows as { candidateId, before, after } (candidateId)}
          <article class="source">
            <h3>{after?.candidate.name ?? before?.candidate.name}</h3>
            <p>장전 {before ? before.position + '위' : '판에 없음'} → 장중 {after ? after.position + '위' : '판에 없음'}</p>
            {#if before}
              <p><strong>장전 확인 조건</strong> {before.candidate.recheck}</p>
            {/if}
            {#if after}
              <p><strong>장중판 선정 사유</strong> {after.candidate.reason}</p>
              <p><strong>장중 확인 조건</strong> {after.candidate.recheck}</p>
              {#if after.candidate.evidence_gap}
                <p><strong>장중 자료 공백</strong> {after.candidate.evidence_gap}</p>
                {#each gapSources(after.candidate) as source (source.source_id)}
                  <p class="muted">{source.title} 확인 <time datetime={source.known_at}>{source.known_at}</time></p>
                {/each}
              {/if}
            {/if}
            <div class="actions">
              {#if after}
                <a href={intradayLink(candidateId)} aria-label={after.candidate.name + ' 장중 근거 열기'}>장중 근거 열기</a>
              {/if}
              {#if before}
                <a href={baselineLink(baseline, candidateId)} aria-label={before.candidate.name + ' 장전 근거 열기'}>장전 근거 열기</a>
              {/if}
            </div>
          </article>
        {:else}<p>두 판에 저장된 후보가 없습니다.</p>{/each}
      {/if}
    </div>
  {/if}
</section>

<style>
  .candidate-comparison { margin-top: 1rem; }
  .candidate-comparison button { margin-bottom: .75rem; }
</style>
