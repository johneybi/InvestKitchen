<script lang="ts">
  import type { ApiClient } from '../../../packages/investkitchen-client/apiClient';
  import { isObject } from '../../../packages/investkitchen-client/researchThesis';
  import { reviewError } from './webReviews';

  type InterestItem = { market: string; symbol: string; name: string; theme: string };
  type SearchItem = { type: 'stock' | 'theme'; market: string; id: string; name: string; as_of: string; detail_ref: { edition_id: string } | null };
  type SearchResult = { items: SearchItem[]; total: number; next_offset: number | null };
  let { api, query, detailLink, interestLink, canWrite }: {
    api: ApiClient;
    query: string;
    detailLink: (edition: string, candidate?: string) => string;
    interestLink: (item: InterestItem) => void;
    canWrite: boolean;
  } = $props();

  const validResult = (value: unknown): value is SearchResult => isObject(value) &&
    Number.isSafeInteger(value.total) && (value.total as number) >= 0 &&
    (value.next_offset === null || (Number.isSafeInteger(value.next_offset) && (value.next_offset as number) > 0)) &&
    Array.isArray(value.items) && value.items.every((item: unknown) => isObject(item) &&
      (item.type === 'stock' || item.type === 'theme') &&
      ['market', 'id', 'name', 'as_of'].every((key) => typeof item[key] === 'string' && Boolean((item[key] as string).trim())) &&
      (item.detail_ref === null || (isObject(item.detail_ref) && typeof item.detail_ref.edition_id === 'string' && Boolean(item.detail_ref.edition_id))));

  let kind = $state('');
  let market = $state('');
  let asOf = $state('');
  let offset = $state(0);
  let retry = $state(0);
  let loading = $state(false);
  let error = $state('');
  let result = $state<SearchResult>();
  const limit = 30;

  $effect(() => {
    const currentQuery = query.trim();
    const currentKind = kind;
    const currentMarket = market.trim();
    const currentAsOf = asOf;
    const page = offset;
    const client = api;
    void retry;
    result = undefined;
    error = '';
    loading = false;
    if (!currentQuery) return;
    if (currentQuery.length > 200 || currentMarket.length > 128) { error = '검색어나 시장이 너무 깁니다.'; return; }
    const params = new URLSearchParams({ query: currentQuery, offset: String(page), limit: String(limit) });
    if (currentKind) params.set('kind', currentKind);
    if (currentMarket) params.set('market', currentMarket);
    if (currentAsOf) {
      const date = new Date(currentAsOf);
      if (Number.isNaN(date.valueOf())) { error = '기준 시각을 확인하세요.'; return; }
      params.set('as_of', date.toISOString());
    }
    const controller = new AbortController();
    loading = true;
    const timer = setTimeout(async () => {
      try {
        const response = await client.localRead(`/api/v1/search?${params}`, validResult,
          AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]));
        if (controller.signal.aborted) return;
        if (response.kind === 'ready') result = response.data;
        else error = reviewError(response.kind);
      } catch {
        if (!controller.signal.aborted) error = '검색을 완료할 수 없습니다. 다시 시도하세요.';
      } finally {
        if (!controller.signal.aborted) loading = false;
      }
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  });

  // The parent owns the search text; a changed query always starts at the first page.
  $effect(() => { void query; offset = 0; });
</script>

<section aria-label="종목·테마 검색">
  <div class="filters">
    <label>유형 <select bind:value={kind} onchange={() => offset = 0}>
      <option value="">전체</option><option value="stock">종목</option><option value="theme">테마</option>
    </select></label>
    <label>시장 <input bind:value={market} oninput={() => offset = 0} placeholder="전체 시장" maxlength="128" /></label>
    <label>기준 시각 <input type="datetime-local" bind:value={asOf} onchange={() => offset = 0} /></label>
  </div>
  {#if !query.trim()}<p class="muted">종목 이름, 식별자 또는 테마를 검색하세요.</p>
  {:else if loading}<p role="status">검색 중…</p>
  {:else if error}<p role="alert">{error}</p><button onclick={() => retry += 1}>다시 검색</button>
  {:else if result}
    {#if result.total === 0}<p>검색 결과가 없습니다.</p>
    {:else}
      <p class="muted">검색 결과 {result.total}건</p>
      <ul>
        {#each result.items as item (JSON.stringify([item.type, item.market, item.id]))}
          <li>
            <div>{#if item.detail_ref}<a href={detailLink(item.detail_ref.edition_id, item.type === 'stock' ? item.id : undefined)}>{item.name}</a>
              {:else}<strong>{item.name}</strong>{/if}
              <span class="muted"> {item.type === 'stock' ? '종목' : '테마'} · {item.market} · {item.id}</span>
              <div class="muted">기준 <time datetime={item.as_of}>{item.as_of}</time></div></div>
            <div class="actions">
              {#if canWrite}<button onclick={() => interestLink({ market: item.market, symbol: item.type === 'stock' ? item.id : '',
                name: item.name, theme: item.type === 'theme' ? item.name : '' })}>관심 추가</button>{/if}
            </div>
          </li>
        {/each}
      </ul>
      <div class="actions pages">
        {#if offset > 0}<button onclick={() => offset = Math.max(0, offset - limit)}>이전</button>{/if}
        {#if result.next_offset !== null}<button onclick={() => offset = result!.next_offset!}>다음</button>{/if}
      </div>
    {/if}
  {/if}
</section>

<style>
  .filters { display: flex; flex-wrap: wrap; gap: .5rem; margin-bottom: .75rem; }
  label { display: grid; gap: .25rem; font-size: .85rem; }
  select { font: inherit; padding: .55rem; border: 1px solid #cbd6cd; border-radius: .45rem; background: white; }
  ul { list-style: none; padding: 0; margin: 0; }
  li { display: grid; gap: .5rem; padding: .7rem 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
  .pages { margin-top: .75rem; }
</style>
