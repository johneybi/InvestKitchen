<script lang="ts">
  import { onDestroy } from 'svelte';
  import type { ApiClient } from '../../../packages/investkitchen-client/apiClient';
  import { isObject } from '../../../packages/investkitchen-client/researchThesis';
  import ReviewCard from './ReviewCard.svelte';
  import { createWebReviews, readRecovery, reviewError } from './webReviews';
  import type { Review } from './webReviews';

  type Item = { market: string; symbol: string; name: string; theme: string };
  type StoredItem = Item & { added_at: string };
  type Watchlist = { version: number; items: StoredItem[] };
  let { api, canWrite, prefill, findEdition }: {
    api: ApiClient; canWrite: boolean; prefill?: Item; findEdition?: (symbol: string) => void;
  } = $props();

  const validItem = (value: unknown): value is Item => isObject(value) && typeof value.symbol === 'string' &&
    ['market', 'name', 'theme'].every((key) => typeof value[key] === 'string' && Boolean((value[key] as string).trim()));
  const validList = (value: unknown): value is Watchlist => isObject(value) &&
    Number.isSafeInteger(value.version) && (value.version as number) >= 0 && Array.isArray(value.items) &&
    value.items.every((item: unknown) => validItem(item) && typeof (item as StoredItem).added_at === 'string');

  let list = $state<Watchlist>();
  let message = $state('');
  let busy = $state(false);
  let loading = $state(true);
  let recovering = $state(Boolean(readRecovery('watchlist')));
  let review = $state<Review>();
  let proposed = $state<{ action: 'add' | 'remove'; item: Item }>();
  let form = $state<Item>({ market: 'KR', symbol: '', name: '', theme: '' });
  let onlyTheme = $state(false);
  let controller = new AbortController();
  const groups = $derived.by(() => {
    const byTheme = new Map<string, StoredItem[]>();
    for (const item of list?.items ?? []) {
      const items = byTheme.get(item.theme) ?? [];
      items.push(item);
      byTheme.set(item.theme, items);
    }
    return [...byTheme];
  });
  const reviews = $derived(createWebReviews(api, 'watchlist'));

  $effect(() => {
    if (prefill) { form = { ...prefill }; onlyTheme = prefill.symbol === '' && Boolean(prefill.theme); }
  });
  $effect(() => {
    const client = api;
    const abort = new AbortController();
    list = undefined;
    loading = true;
    void fetchList(client, AbortSignal.any([abort.signal, AbortSignal.timeout(10_000)]));
    return () => abort.abort();
  });
  onDestroy(() => controller.abort());

  async function fetchList(client: ApiClient, signal: AbortSignal): Promise<Watchlist | undefined> {
    try {
      const response = await client.localRead('/api/v1/watchlist', validList, signal);
      if (signal.aborted) {
        if (signal.reason?.name === 'TimeoutError') { list = undefined; message = '관심 목록 조회 시간이 초과됐습니다.'; }
        return;
      }
      if (response.kind === 'ready') {
        list = response.data;
        message = '';
        return response.data;
      }
      list = undefined;
      message = reviewError(response.kind);
    } catch {
      if (!signal.aborted || signal.reason?.name === 'TimeoutError') { list = undefined; message = '관심 목록을 조회할 수 없습니다.'; }
    } finally {
      if (!signal.aborted || signal.reason?.name === 'TimeoutError') loading = false;
    }
  }

  async function reload() {
    loading = true;
    await fetchList(api, AbortSignal.timeout(10_000));
    loading = false;
  }

  async function preview(action: 'add' | 'remove', item: Item) {
    if (!canWrite || !list || busy || review || recovering || readRecovery('watchlist')) return;
    const clean = { market: item.market.trim(), symbol: item.symbol.trim(), name: item.name.trim(), theme: item.theme.trim() };
    if (!validItem(clean)) { message = '시장, 종목 식별자, 이름과 테마를 모두 입력하세요.'; return; }
    busy = true;
    message = '';
    controller.abort();
    controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]);
    try {
      const response = await reviews.preview('', { action, base_version: list.version, item: clean }, signal);
      if (controller.signal.aborted) return;
      if (response.kind === 'ready') {
        const { before, after } = response.data.review;
        const sameKey = (value: Item) => value.market === clean.market && value.symbol === clean.symbol && value.theme === clean.theme;
        if (!((before === null || (validItem(before) && sameKey(before))) &&
              (action === 'remove' ? after === null : validItem(after) && sameKey(after)))) {
          message = '서버의 검토 내용을 확인할 수 없습니다. 다시 조회하세요.';
          return;
        }
        review = response.data;
        proposed = { action, item: clean };
      } else {
        if (response.kind === 'conflict') await fetchList(api, signal);
        message = reviewError(response.kind);
      }
    } catch { if (!controller.signal.aborted) message = '검토를 시작할 수 없습니다. 다시 시도하세요.'; }
    finally { busy = false; }
  }

  async function reread(result: Record<string, unknown>, target: string, signal: AbortSignal) {
    if (target !== '' || result.status !== 'applied' || !Number.isSafeInteger(result.version) || (result.version as number) < 0) return false;
    const current = await fetchList(api, signal);
    if (!current || current.version < (result.version as number)) return false;
    if (proposed && current.version === result.version) {
      const { item, action } = proposed;
      const found = current.items.some((row) => row.market === item.market && row.symbol === item.symbol && row.theme === item.theme);
      return action === 'add' ? found : !found;
    }
    return true;
  }
</script>

<section class="panel" aria-labelledby="interest-heading">
  <h2 id="interest-heading">관심 종목·테마</h2>
  <p class="muted">종목과 테마의 연결을 관리합니다. 같은 종목을 여러 테마에 추가할 수 있습니다.</p>
  {#if loading}<p role="status">관심 목록 확인 중…</p>
  {:else if message && !list}<p role="alert">{message}</p><button onclick={reload}>다시 조회</button>
  {:else if list && !list.items.length}<p>등록된 관심 종목이 없습니다. 검색 결과나 아래 입력으로 시작하세요.</p>
  {:else if list}
    {#each groups as [theme, items] (theme)}
      <section class="group">
        <h3>{theme}</h3>
        <ul>
          {#each items as item (JSON.stringify([item.market, item.symbol, item.theme]))}
            <li><span><strong>{item.name}</strong> <span class="muted">{item.market} · {item.symbol}</span></span>
              {#if findEdition}<button onclick={() => findEdition?.(item.symbol || item.theme)}>최근 판 찾기</button>{/if}
              {#if canWrite}<button disabled={busy || Boolean(review) || recovering} onclick={() => preview('remove', item)}>관심 해제</button>{/if}</li>
          {/each}
        </ul>
      </section>
    {/each}
  {/if}
  {#if canWrite && list}
    <form onsubmit={(event) => { event.preventDefault();
      void preview('add', onlyTheme ? { ...form, symbol: '', name: form.theme } : form); }}>
      <h3>관심 종목·테마 추가</h3>
      <label><input type="checkbox" bind:checked={onlyTheme} disabled={busy || !!review || recovering} /> 테마만 추가</label>
      <label>시장 <input bind:value={form.market} required maxlength="128" disabled={busy || !!review || recovering} /></label>
      {#if !onlyTheme}
        <label>종목 식별자 <input bind:value={form.symbol} required maxlength="128" disabled={busy || !!review || recovering} /></label>
        <label>종목 이름 <input bind:value={form.name} required maxlength="128" disabled={busy || !!review || recovering} /></label>
      {/if}
      <label>테마 <input bind:value={form.theme} required maxlength="128" disabled={busy || !!review || recovering} /></label>
      <button class="primary" disabled={busy || Boolean(review) || recovering}>추가 검토</button>
    </form>
  {:else if !canWrite}<p class="muted">현재 세션에는 관심 목록 변경 권한이 없습니다.</p>{/if}
  {#if message && list}<p role="alert">{message}</p>{/if}
  <ReviewCard {api} domain="watchlist" {review} {reread} finished={() => { review = undefined; proposed = undefined; recovering = false; }}>
    {#if proposed && review}
      <p>{proposed.action === 'add' ? '추가' : '해제'} · {proposed.item.name} ({proposed.item.market} · {proposed.item.symbol}) · {proposed.item.theme}</p>
      <p>변경 전: {validItem(review.review.before) ? review.review.before.name : '연결 없음'} → 변경 후: {validItem(review.review.after) ? review.review.after.name : '연결 없음'}</p>
      <p class="muted">관심 연결만 변경합니다.</p>
    {/if}
  </ReviewCard>
</section>

<style>
  .group { margin-top: 1rem; }
  ul { list-style: none; padding: 0; margin: 0; }
  li { display: flex; justify-content: space-between; align-items: center; gap: .75rem; padding: .6rem 0; border-top: 1px solid var(--line); }
  form { display: grid; gap: .6rem; max-width: 32rem; margin-top: 1.5rem; }
  label { display: grid; gap: .25rem; }
</style>
