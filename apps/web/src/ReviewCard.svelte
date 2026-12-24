<script lang="ts">
  import { onDestroy } from 'svelte';
  import type { Snippet } from 'svelte';
  import type { ApiClient } from '../../../packages/investkitchen-client/apiClient';
  import { createWebReviews, readRecovery, reviewError, saveRecovery } from './webReviews';
  import type { Review, ReviewResult } from './webReviews';

  let { api, domain, review, children, reread, finished }: {
    api: ApiClient;
    domain: string;
    review?: Review;
    children: Snippet;
    reread: (result: Record<string, unknown>, target: string, signal: AbortSignal) => Promise<boolean>;
    finished: () => void;
  } = $props();

  let requestId = $state('');
  let resultStatus = $state('');
  let message = $state('');
  let working = $state(false);
  let verifyPending = $state(false);
  let controller = new AbortController();
  const client = $derived(createWebReviews(api, domain));

  $effect(() => { requestId = readRecovery(domain); });
  onDestroy(() => controller.abort());

  function reset() {
    requestId = '';
    verifyPending = false;
    saveRecovery(domain, '');
    finished();
  }

  async function show(result: ReviewResult, signal: AbortSignal) {
    resultStatus = result.status;
    if (result.status === 'applied' && result.result !== null) {
      message = '승인 결과를 확인했습니다. 저장 자료를 다시 조회하는 중입니다.';
      const confirmed = await reread(result.result, result.target, signal);
      if (!signal.aborted && confirmed) {
        message = '저장 후 재조회 완료';
        reset();
      } else {
        message = '승인 결과가 있습니다. 저장 자료를 다시 확인하세요.';
        verifyPending = true;
      }
    } else if (result.status === 'pending') {
      verifyPending = true;
      message = '확정된 저장 결과가 없습니다. 결과를 다시 확인할 수 있습니다.';
    } else {
      message = result.status === 'cancelled' ? '검토를 취소했습니다.' : '검토가 만료됐습니다.';
      reset();
    }
  }

  async function run(action: 'approve' | 'cancel' | 'check') {
    if (working || (action === 'check' ? !requestId : !review)) return;
    working = true;
    resultStatus = '';
    message = action === 'check' ? '저장 결과 확인 중…' : action === 'approve' ? '승인 처리 중…' : '취소 확인 중…';
    controller.abort();
    controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]);
    try {
      const selected = review;
      if (action !== 'check' && selected) {
        requestId = selected.request_id;
        saveRecovery(domain, requestId);
      }
      const response = action === 'check' ? await client.result(requestId, signal) :
        await client.decide(selected!, action, signal);
      if (controller.signal.aborted) return;
      if (response.kind === 'ready') await show(response.data, signal);
      else {
        message = reviewError(response.kind);
        if (response.kind === 'api-error' || response.kind === 'login-required') verifyPending = true;
        else reset();
      }
    } catch {
      verifyPending = true;
      message = '저장 결과를 다시 확인하세요.';
    } finally {
      working = false;
    }
  }
</script>

{#if review && !verifyPending && (!requestId || requestId === review.request_id)}
  <section class="approval" aria-label="저장 검토">
    <h3>저장 검토</h3>
    {@render children()}
    <p class="muted">검토 만료 <time datetime={new Date(review.expires_at * 1000).toISOString()}>
      {new Date(review.expires_at * 1000).toLocaleTimeString('ko-KR')}
    </time></p>
    <div class="actions">
      <button class="primary" disabled={working} onclick={() => run('approve')}>승인</button>
      <button disabled={working} onclick={() => run('cancel')}>취소</button>
    </div>
  </section>
{/if}
{#if message}<p role="status">{message}</p>{/if}
{#if requestId && (!working && (verifyPending || !review || requestId !== review.request_id))}
  <button onclick={() => run('check')}>저장 결과 확인</button>
  {#if resultStatus === 'pending' && review && requestId === review.request_id}
    <button onclick={() => run('cancel')}>검토 취소</button>
  {/if}
{/if}

<style>
  .approval { margin-block: 1rem; border: 1px solid #9aa9a1; padding: 1rem; border-radius: .65rem; }
  .approval h3 { margin-top: 0; }
</style>
