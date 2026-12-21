<script lang="ts">
  import type { MarketEdition } from '../../../packages/investkitchen-client/marketEdition';
  import type { EditionResult } from '../../../packages/investkitchen-client/apiClient';
  import { phases } from './routes';
  import type { MarketView } from './routes';
  import IntradayComparison from './IntradayComparison.svelte';

  let { edition, selected, view, updateView, link, loadEdition, loadOriginal }: {
    edition: MarketEdition;
    selected?: string;
    view: MarketView;
    updateView: (change: MarketView) => void;
    loadEdition: (id: string, signal: AbortSignal) => Promise<EditionResult>;
    link: (page: 'today' | 'chat', candidateId?: string) => string;
    loadOriginal?: (signal: AbortSignal) => Promise<string | undefined>;
  } = $props();
  let originalOpen = $state(false);
  let original = $state<string>();
  let originalError = $state(false);
  const editionKey = $derived(edition.edition_id);

  $effect(() => { void editionKey; originalOpen = false; });
  $effect(() => {
    const read = loadOriginal;
    if (!originalOpen || !read) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]);
    original = undefined;
    originalError = false;
    void read(signal).then((value) => {
      if (!controller.signal.aborted) {
        original = value;
        originalError = value === undefined;
      }
    });
    return () => controller.abort();
  });

  const phase = $derived(phases.find(([key]) => key === edition.kind)?.[1]);
  const materialsOpen = $derived(view.materials ?? Boolean(selected));
  const selectedCandidate = $derived(edition.candidates.find((item) => item.candidate_id === selected));
  const sources = $derived(new Map(edition.sources.map((source) => [source.source_id, source])));
  const selectedSource = $derived(view.source ? sources.get(view.source) : undefined);
  const evidenceBacked = $derived(selectedCandidate?.evidence.some((item) =>
    item.source_ids.some((id) => sources.has(id))));

  function safeLink(url: string | undefined) {
    if (!url) return undefined;
    try {
      const link = new URL(url);
      return link.protocol === 'https:' && !link.username && !link.password ? link.href : undefined;
    } catch {
      return undefined;
    }
  }
</script>

<article aria-labelledby="edition-name">
  <section class="panel edition-header">
    <p class="muted edition-label">{edition.market} · {edition.trade_date} · {phase} · 개정 {edition.revision}</p>
    <h2 id="edition-name">{edition.title}</h2>
    <h3>시황과 전망</h3>
    <p class="summary">{edition.summary}</p>
    {#if loadOriginal}
      <button aria-expanded={originalOpen} onclick={() => originalOpen = !originalOpen}>{originalOpen ? '발행 원문 닫기' : '발행 원문 읽기'}</button>
      {#if originalOpen}
        {#if originalError}<p role="alert">발행 원문을 읽을 수 없습니다. 다시 열어 확인하세요.</p>
        {:else if original === undefined}<p role="status">발행 원문 조회 중…</p>
        {:else}<pre class="report-original">{original}</pre>{/if}
      {/if}
    {/if}
    <p class="muted">별도 전망 항목 미제공</p>
    {#if edition.themes?.length}
      <ul class="themes" aria-label="이 판의 테마">
        {#each edition.themes as theme}<li>{theme}</li>{/each}
      </ul>
    {/if}
    {#if edition.coverage === 'partial'}
      <p class="muted">자료 일부 미도착 · {edition.gaps?.join(' · ') || '세부 내용 미제공'}</p>
    {/if}
    <dl class="metadata">
      <div><dt>기준 시각</dt><dd><time datetime={edition.source_cutoff_at}>{edition.source_cutoff_at}</time></dd></div>
      {#if edition.published_at}
        <div><dt>발행 시각</dt><dd><time datetime={edition.published_at}>{edition.published_at}</time></dd></div>
      {/if}
      {#if edition.accepted_at}
        <div><dt>저장소 수신 시각</dt><dd><time datetime={edition.accepted_at}>{edition.accepted_at}</time></dd></div>
      {/if}
      <div><dt>판 ID</dt><dd class="identifier">{edition.edition_id}</dd></div>
    </dl>
    <section class="edition-sources" aria-labelledby="sources">
      <h3 id="sources">이 판의 출처 <span class="count">{edition.sources.length}</span></h3>
      <div class="actions">
        {#each edition.sources as source (source.source_id)}
          <button aria-label={source.title + ' 출처 보기'} aria-pressed={selectedSource?.source_id === source.source_id}
            onclick={() => updateView({ source: source.source_id })}>{source.title}</button>
        {:else}<p>저장된 출처가 없습니다.</p>{/each}
      </div>
      {#if selectedSource}
        {@const external = safeLink(selectedSource.url)}
        <article class="source" id={'source-' + selectedSource.source_id} tabindex="-1" aria-label={selectedSource.title}>
          <h3>{selectedSource.title}</h3>
          <p class="muted">{selectedSource.publisher} · <time datetime={selectedSource.known_at}>{selectedSource.known_at}</time></p>
          <p>{selectedSource.excerpt}</p>
          {#if external}<a href={external} target="_blank" rel="noopener noreferrer">원문 열기</a>{/if}
          {#if selectedSource.document_ref}<p class="identifier">{selectedSource.document_ref}</p>{/if}
          <button onclick={() => updateView({ source: undefined })}>출처 접기</button>
        </article>
      {/if}
    </section>
    <a class="button" href={link('chat')}>이 판으로 장세 질문</a>
  </section>

  {#if edition.kind === 'intraday'}
    <IntradayComparison {edition} {loadEdition} intradayLink={(id) => link('today', id)}
      expanded={Boolean(view.comparison)} toggle={() => updateView({ comparison: !view.comparison })} />
  {/if}

  <section class="panel" aria-labelledby="related-materials-heading">
    <h2 id="related-materials-heading">관련 재료</h2>
    {#if edition.candidates.length}
      <button aria-expanded={materialsOpen} aria-controls="related-materials"
        onclick={() => updateView({ materials: !materialsOpen })}>
        관련 재료 {edition.candidates.length}건 {materialsOpen ? '접기' : '펼치기'}
      </button>
      <div id="related-materials" hidden={!materialsOpen}>
        {#if materialsOpen}
          <div class="edition-grid">
            <ol class="candidate-list" aria-label="저장판 후보 순서">
              {#each edition.candidates as item, index (item.candidate_id)}
                <li>
                  <a class="candidate" id={'candidate-' + item.candidate_id} href={link('today', item.candidate_id)}
                    aria-current={selected === item.candidate_id ? 'true' : undefined}>
                    <span class="muted">{index + 1}번</span>
                    <strong>{item.name}</strong>
                    <span class="muted">{item.candidate_id}</span>
                  </a>
                </li>
              {/each}
            </ol>
            {#if selectedCandidate}
              <section aria-labelledby="evidence">
                <h3 id="evidence">{selectedCandidate.name} 근거</h3>
                <p>{selectedCandidate.reason}</p>
                {#if evidenceBacked}
                  <p><strong>다음 확인</strong> {selectedCandidate.recheck}</p>
                {/if}
                {#each selectedCandidate.evidence as item}
                  <div class="evidence">
                    <p>{item.text}</p>
                    {#each item.source_ids as id}
                      {@const source = sources.get(id)}
                      {#if source}
                        <button class="source-link" onclick={() => updateView({ source: id })}>{source.title}</button>
                      {/if}
                    {/each}
                  </div>
                {/each}
                {#if selectedCandidate.evidence_gap}<p>{selectedCandidate.evidence_gap}</p>{/if}
                <a class="button primary" href={link('chat', selectedCandidate.candidate_id)}>이 종목 AI 상담</a>
              </section>
            {/if}
          </div>
        {/if}
      </div>
    {:else}<p>이 판에 저장된 관련 종목이 없습니다.</p>{/if}
  </section>
</article>

<style>
  .report-original { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; }
  .edition-header h3 { margin-top: .75rem; }
  .themes { display: flex; flex-wrap: wrap; gap: .4rem; margin: 0 0 .75rem; padding: 0; list-style: none; }
  .themes li { padding: .2rem .5rem; background: var(--tint); border-radius: .35rem; }
  .edition-sources { margin-bottom: 1rem; }
  .edition-sources .source { margin-top: .75rem; }
  .edition-grid { margin-top: 1rem; }
  .candidate-list { margin: 0; padding: 0; list-style: none; }
</style>
