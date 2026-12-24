<script lang="ts">
  import { onDestroy } from 'svelte';
  import type { ApiClient } from '../../../packages/investkitchen-client/apiClient';
  import ReviewCard from './ReviewCard.svelte';
  import { createWebReviews, reviewError } from './webReviews';
  import type { Review } from './webReviews';
  import { href, phases } from './routes';
  import type { Phase } from './routes';

  let { api }: { api: ApiClient } = $props();
  const domain = 'market-import';
  const reviews = $derived(createWebReviews(api, domain));
  let file = $state<File>();
  let fileInput: HTMLInputElement;
  let busy = $state(false);
  let message = $state('');
  let review = $state<Review>();
  let accepted = $state<{ date: string; phase: Phase; id: string }>();
  let controller = new AbortController();
  const view = $derived(review?.review);

  onDestroy(() => controller.abort());

  function finished() {
    review = undefined;
    file = undefined;
    if (fileInput) fileInput.value = '';
  }

  function choose(event: Event) {
    controller.abort();
    const input = event.currentTarget as HTMLInputElement;
    file = input.files?.[0];
    accepted = undefined;
    review = undefined;
    message = '';
  }

  async function preview() {
    if (!file || busy) return;
    busy = true;
    message = '';
    controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]);
    try {
      if (file.size > 2_798_252) throw new Error('oversized');
      // The server decodes the original file text and verifies the signed payload bytes.
      const text = await file.text();
      const result = await reviews.preview('', { file: text }, signal);
      if (controller.signal.aborted) return;
      if (result.kind === 'ready') review = result.data;
      else message = reviewError(result.kind);
    } catch {
      message = '가져올 시장판 파일의 형식이나 크기를 확인하세요.';
    } finally {
      busy = false;
    }
  }

  async function reread(result: Record<string, unknown>, target: string, signal: AbortSignal) {
    const id = result.edition_id;
    if (target !== '' || typeof id !== 'string' || (review && review.review.edition_id !== id)) return false;
    const response = await api.getEdition(id, '', signal);
    if (response.kind !== 'ready' || signal.aborted) return false;
    const { edition } = response;
    if (edition.revision !== result.revision || !edition.trade_date || edition.trade_date !== result.trade_date ||
        (edition.kind !== 'preopen' && edition.kind !== 'intraday') || edition.kind !== result.kind) return false;
    accepted = { date: edition.trade_date, phase: edition.kind, id };
    return true;
  }
</script>

<details class="panel">
  <summary>첫 시장판 가져오기</summary>
  <p>신뢰한 발행자가 서명한 JSON 파일을 선택하세요.</p>
  <form onsubmit={(event) => { event.preventDefault(); void preview(); }}>
    <label>시장판 파일 <input bind:this={fileInput} type="file" accept="application/json,.json" disabled={busy || !!review} onchange={choose} /></label>
    {#if !review}<button class="primary" disabled={!file || busy}>파일 검토</button>{/if}
  </form>
  {#if message}<p role="alert">{message}</p>{/if}
  <ReviewCard {api} {domain} {review} {reread} {finished}>
    {#if view}
      <dl class="metadata">
        <div><dt>제목</dt><dd>{view.title}</dd></div>
        <div><dt>거래일</dt><dd>{view.trade_date} · {phases.find(([key]) => key === view.kind)?.[1]} · 개정 {view.revision}</dd></div>
        <div><dt>발행자</dt><dd>{view.publisher_id}</dd></div>
        <div><dt>발행 시각</dt><dd>{view.published_at}</dd></div>
        <div><dt>원문 기준 시각</dt><dd>{view.source_cutoff_at}</dd></div>
        <div><dt>발행 키 지문</dt><dd class="identifier">{view.key_id}</dd></div>
      </dl>
      {#if view.already_present}<p>이미 보관된 같은 판입니다.</p>{/if}
    {/if}
  </ReviewCard>
  {#if accepted}
    <div class="actions">
      <a href={href({ page: 'today', date: accepted.date, phase: accepted.phase })}>해당 거래일 최신판 열기</a>
      <a href={href({ page: 'today', date: accepted.date, phase: accepted.phase, edition: accepted.id })}>가져온 원판 열기</a>
    </div>
  {/if}
</details>
