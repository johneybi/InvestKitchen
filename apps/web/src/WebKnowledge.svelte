<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import type { ApiClient } from '../../../packages/investkitchen-client/apiClient';
  import { isId, isObject, isThesisEdition } from '../../../packages/investkitchen-client/researchThesis';
  import type { EvidenceRef, ThesisEdition, ThesisRecord, ThesisSummary } from '../../../packages/investkitchen-client/researchThesis';
  import ReviewCard from './ReviewCard.svelte';
  import { createWebReviews, reviewError } from './webReviews';
  import type { Review } from './webReviews';

  type Excerpt = EvidenceRef & { text: string; source_locator: string; available_at: string };
  type Source = { source_id: string; source: { provider_or_publisher: string }; excerpts: Excerpt[] };
  type FullSource = Source & { text: string };
  type Edition = ThesisEdition & { condition_text?: string };
  let { api, mode, permissions, contextLink }: {
    api: ApiClient;
    mode: 'knowledge' | 'research';
    permissions: string[];
    contextLink: (kind: 'thesis' | 'source', ref: string, version?: number, excerpt?: string) => string;
  } = $props();
  const domain = $derived(mode === 'knowledge' ? 'knowledge-source' : 'web-thesis');
  const canWrite = $derived(permissions.includes(mode === 'knowledge' ? 'knowledge.write' : 'research_thesis.write'));
  const canRead = $derived(permissions.includes('knowledge.read') &&
    (mode === 'knowledge' || permissions.includes('research_thesis.read')));
  const reviews = $derived(createWebReviews(api, domain));
  const controller = new AbortController();
  const timeout = () => AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]);

  let sources = $state<Source[]>([]);
  let theses = $state<ThesisSummary[]>([]);
  let opened = $state<FullSource>();
  let current = $state<Edition>();
  let earlier = $state<Edition>();
  let manuscript = $state('');
  let quote = $state('');
  let publisher = $state('');
  let thesisId = $state('');
  let baseVersion = $state(0);
  let subject = $state('');
  let horizon = $state('');
  let claim = $state('');
  let condition = $state('');
  let sourceVersion = $state('');
  let editing = $state(false);
  let busy = $state(false);
  let error = $state('');
  let review = $state<Review>();

  const excerpts = $derived(sources.flatMap((source) => source.excerpts));
  const validExcerpt = (value: unknown): value is Excerpt => isObject(value) && isId(value.source_id) &&
    isId(value.source_version) && typeof value.source_locator === 'string' &&
    typeof value.available_at === 'string' && typeof value.text === 'string';
  const validSource = (value: unknown): value is Source => isObject(value) && isId(value.source_id) &&
    isObject(value.source) && typeof value.source.provider_or_publisher === 'string' &&
    Array.isArray(value.excerpts) && value.excerpts.every((item) => validExcerpt(item) && item.source_id === value.source_id);
  const validSummary = (value: unknown): value is ThesisSummary => isObject(value) && isId(value.thesis_id) &&
    isId(value.subject_id) && typeof value.horizon === 'string' && typeof value.as_of === 'string' &&
    typeof value.version === 'number' && Number.isSafeInteger(value.version) && value.version > 0;

  async function loadLists(signal: AbortSignal) {
    const sourceList = await api.localRead('/api/v1/knowledge-sources', (value): value is { items: Source[] } =>
      isObject(value) && Array.isArray(value.items) && value.items.every(validSource), signal);
    if (sourceList.kind !== 'ready') { error = reviewError(sourceList.kind); return false; }
    sources = sourceList.data.items;
    if (mode === 'knowledge') return true;
    const list = await api.localRead('/api/v1/research-theses', (value): value is { items: ThesisSummary[] } =>
      isObject(value) && Array.isArray(value.items) && value.items.every(validSummary), signal);
    if (list.kind !== 'ready') { error = reviewError(list.kind); return false; }
    theses = list.data.items;
    return true;
  }

  function readSource(id: string, signal: AbortSignal) {
    return api.localRead(`/api/v1/knowledge-sources/${encodeURIComponent(id)}`, (value): value is FullSource =>
      validSource(value) && value.source_id === id && 'text' in value && typeof value.text === 'string', signal);
  }

  function readThesis(id: string, version: number, signal: AbortSignal) {
    return api.localRead(`/api/v1/research-theses/${encodeURIComponent(id)}?version=${version}`,
      (value): value is Edition => isThesisEdition(value) && value.thesis.thesis_id === id && value.thesis.version === version &&
      (!('condition_text' in value) || typeof value.condition_text === 'string'), signal);
  }

  async function load() {
    busy = true;
    error = '';
    try { await loadLists(timeout()); } finally { busy = false; }
  }

  async function openSource(id: string) {
    busy = true; error = ''; opened = undefined;
    const result = await readSource(id, timeout());
    if (result.kind === 'ready') opened = result.data;
    else error = reviewError(result.kind);
    busy = false;
  }

  async function openThesis(id: string, version: number) {
    busy = true; error = ''; current = earlier = undefined; editing = false; review = undefined;
    const result = await readThesis(id, version, timeout());
    if (result.kind === 'ready') {
      current = result.data;
      if (version > 1) {
        const previous = await readThesis(id, version - 1, timeout());
        if (previous.kind === 'ready') earlier = previous.data;
        else error = reviewError(previous.kind);
      }
    } else error = reviewError(result.kind);
    busy = false;
  }

  function edit(base?: Edition) {
    const record = base?.thesis;
    thesisId = record?.thesis_id ?? 'thesis:' + crypto.randomUUID();
    baseVersion = record?.version ?? 0;
    subject = record?.subject_id ?? '';
    horizon = record?.horizon ?? '';
    claim = record?.thesis ?? '';
    condition = base?.condition_text ?? '';
    sourceVersion = record?.evidence_refs[0]?.source_version ?? '';
    error = ''; editing = true;
  }

  async function inspect(event: SubmitEvent) {
    event.preventDefault();
    if (busy) return;
    let target = '';
    let values: unknown;
    if (mode === 'knowledge') {
      values = { source_material: { text: manuscript, ...(publisher.trim() && { publisher: publisher.trim() }),
        ...(quote.trim() && { candidates: [{ quote }] }) } };
    } else {
      const excerpt = excerpts.find((entry) => entry.source_version === sourceVersion);
      if (!excerpt || !isId(subject.trim()) || !condition.trim()) { error = '대상 식별자, 고정 근거와 확인 조건을 입력하세요.'; return; }
      target = thesisId;
      const record: ThesisRecord = { schema_version: 1, thesis_id: target, version: baseVersion + 1,
        subject_id: subject.trim(), horizon: horizon.trim(), as_of: new Date().toISOString(), thesis: claim.trim(),
        evidence_refs: [{ source_id: excerpt.source_id, source_version: excerpt.source_version }],
        condition_ids: [`condition:${baseVersion + 1}`] };
      values = { base_version: baseVersion, selected_groups: ['thesis'],
        changes: { thesis: { record, condition_text: condition.trim() } } };
    }
    busy = true; error = '';
    try {
      const response = await reviews.preview(target, values, timeout());
      if (response.kind === 'ready') review = response.data;
      else error = reviewError(response.kind);
    } finally { busy = false; }
  }

  function finished() { review = undefined; }

  async function reread(result: Record<string, unknown>, target: string, signal: AbortSignal) {
    if (mode === 'knowledge' && target === '' && isId(result.source_id)) {
      const response = await readSource(result.source_id, signal);
      if (response.kind !== 'ready' || !response.data.excerpts.length || signal.aborted) return false;
      opened = response.data;
      manuscript = quote = publisher = '';
    } else if (mode === 'research' && target === result.thesis_id && isId(result.thesis_id) &&
               typeof result.version === 'number' && Number.isSafeInteger(result.version) && result.version > 0) {
      const response = await readThesis(result.thesis_id, result.version, signal);
      if (response.kind !== 'ready' || signal.aborted) return false;
      const previous = result.version === 1 ? undefined : await readThesis(result.thesis_id, result.version - 1, signal);
      if (previous && previous.kind !== 'ready') return false;
      earlier = previous?.data;
      current = response.data; editing = false;
    } else return false;
    return loadLists(signal);
  }

  function sourceReview(view: Record<string, unknown>) {
    if (!Array.isArray(view.candidates)) return [];
    return view.candidates.flatMap((item: unknown) => isObject(item) && Array.isArray(item.evidence) ?
      item.evidence.filter((entry: unknown): entry is { excerpt: string; source_locator: string } =>
        isObject(entry) && typeof entry.excerpt === 'string' && typeof entry.source_locator === 'string') : []);
  }

  onMount(() => { if (canRead) void load(); });
  onDestroy(() => controller.abort());
</script>

<section class="panel">
  {#if !canRead}<p>이 사용자에게 자료 조회 권한이 없습니다.</p>
  {:else}
    {#if busy}<p role="status">저장 자료 확인 중…</p>{/if}
    {#if error}<p role="alert">{error}</p><button disabled={busy} onclick={load}>목록 다시 조회</button>{/if}
    {#if mode === 'knowledge'}
      <h2>저장한 원문</h2>
      {#each sources as item (item.source_id)}
        <button disabled={busy || !!review} onclick={() => openSource(item.source_id)}>
          {item.source.provider_or_publisher} · {item.excerpts[0]?.text.slice(0, 52) ?? '원문 열기'}
        </button>
      {:else}<p>저장한 원문이 없습니다.</p>{/each}
      {#if opened}
        <h3>원문</h3>
        <p class="exact-text">{opened.text}</p>
        {#each opened.excerpts as item (item.source_version)}
          <blockquote>{item.text}</blockquote>
          <p>{item.source_locator}</p>
          <a href={contextLink('source', item.source_id, undefined, item.source_version)}>이 원문 구간으로 대화</a>
        {/each}
        <p><a href="#/research">리서치에서 가설 만들기</a></p>
      {/if}
      {#if canWrite}
        <h2>원문 직접 입력</h2>
        <form onsubmit={inspect}>
          <label>원문 <textarea bind:value={manuscript} required maxlength="12000" disabled={busy || !!review}></textarea></label>
          <label>인용할 구간 <textarea bind:value={quote} maxlength="2500" disabled={busy || !!review}></textarea></label>
          <label>발행자 <input bind:value={publisher} maxlength="256" disabled={busy || !!review} /></label>
          {#if !review}<button class="primary" disabled={busy}>원문 저장 검토</button>{/if}
        </form>
      {/if}
    {:else}
      <h2>연구 가설</h2>
      <div class="actions">
        {#each theses as item (item.thesis_id)}
          <button disabled={busy || !!review} onclick={() => openThesis(item.thesis_id, item.version)}>
            {item.subject_id} · {item.horizon} · {item.version}판
          </button>
        {:else}<p>저장한 가설이 없습니다.</p>{/each}
      </div>
      {#if current}
        <section class="thesis-versions" aria-label="가설 판본 비교">
          {#each earlier ? [earlier, current] : [current] as edition (edition.thesis.version)}
            <section>
              <h3>{edition.thesis.version}판 · {edition.thesis.horizon}</h3>
              <p class="exact-text">{edition.thesis.thesis}</p>
              {#if edition.condition_text}<p>확인 조건 · {edition.condition_text}</p>{/if}
              {#each edition.evidence.sources as item (item.source_version)}
                {@const pinned = excerpts.find((excerpt) => excerpt.source_version === item.source_version && excerpt.source_id === item.source_id)}
                <blockquote>{item.text}</blockquote>
                {#if pinned}<p>{pinned.source_locator}</p>{/if}
              {/each}
              <a href={contextLink('thesis', edition.thesis.thesis_id, edition.thesis.version)}>이 가설 판본으로 대화</a>
            </section>
          {/each}
        </section>
        {#if earlier}
          <p>판본 차이 · {[
            earlier.thesis.horizon !== current.thesis.horizon && '기간 변경',
            earlier.thesis.thesis !== current.thesis.thesis && '주장 변경',
            earlier.condition_text !== current.condition_text && '확인 조건 변경',
            JSON.stringify(earlier.thesis.evidence_refs) !== JSON.stringify(current.thesis.evidence_refs) ? '근거 변경' : '같은 원문 구간',
          ].filter(Boolean).join(' · ')}</p>
        {/if}
      {/if}
      {#if canWrite && !review}
        {#if !excerpts.length}<p><a href="#/knowledge">지식에서 원문을 먼저 저장하세요.</a></p>
        {:else}
          <div class="actions">
            <button disabled={busy} onclick={() => edit()}>새 가설</button>
            {#if current}<button disabled={busy} onclick={() => edit(current)}>새 판 작성</button>{/if}
          </div>
        {/if}
      {/if}
      {#if editing}
        <form onsubmit={inspect}>
          <label>대상 식별자 <input bind:value={subject} placeholder="KRX:000001" required maxlength="128" disabled={busy || !!review || baseVersion > 0} /></label>
          <label>기간 <input bind:value={horizon} required maxlength="100" disabled={busy || !!review} /></label>
          <label>주장 <textarea bind:value={claim} required maxlength="8000" disabled={busy || !!review}></textarea></label>
          <label>확인 조건 <textarea bind:value={condition} required maxlength="2000" disabled={busy || !!review}></textarea></label>
          <label>원문 구간 <select aria-label="원문 구간" bind:value={sourceVersion} required disabled={busy || !!review}>
            <option value="">선택</option>
            {#each excerpts as item (item.source_version)}<option value={item.source_version}>{item.text.slice(0, 80)} · {item.source_locator}</option>{/each}
          </select></label>
          {#if !review}<button class="primary" disabled={busy}>가설 저장 검토</button>{/if}
        </form>
      {/if}
    {/if}
    {#if canWrite}
      <ReviewCard {api} {domain} {review} {reread} {finished}>
        {#if review && mode === 'knowledge'}
          <p class="exact-text">{manuscript}</p>
          {#each sourceReview(review.review) as item}<blockquote>{item.excerpt}</blockquote><p>{item.source_locator}</p>{/each}
        {:else if review}
          <p>{subject} · {horizon} · {baseVersion + 1}판</p>
          {#if baseVersion && current}<p class="exact-text">이전 주장 · {current.thesis.thesis}</p>{/if}
          <p class="exact-text">주장 · {claim}</p>
          <p class="exact-text">확인 조건 · {condition}</p>
          <blockquote>{excerpts.find((entry) => entry.source_version === sourceVersion)?.text}</blockquote>
        {/if}
      </ReviewCard>
    {/if}
  {/if}
</section>

<style>
  form { display: grid; gap: .65rem; max-width: 54rem; }
  label { display: grid; gap: .3rem; }
  form button { justify-self: start; }
  textarea { min-height: 5rem; }
  select { padding: .65rem; max-width: 100%; }
  blockquote { margin-inline: 0; padding: .75rem 1rem; border-left: 3px solid var(--line); white-space: pre-wrap; }
  .exact-text { white-space: pre-wrap; overflow-wrap: anywhere; }
  .thesis-versions { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 18rem), 1fr)); gap: 1rem; }
</style>
