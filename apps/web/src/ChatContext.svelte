<script lang="ts">
  import type { ApiClient } from '../../../packages/investkitchen-client/apiClient';
  import { isObject } from '../../../packages/investkitchen-client/researchThesis';
  import { reviewError } from './webReviews';

  export type Context = { kind: 'account' | 'thesis' | 'source'; ref: string; version?: number; excerpt?: string };
  let { api, context, example }: { api: ApiClient; context: Context; example: boolean } = $props();
  let label = $state('');
  let coordinate = $state('');
  let issue = $state('');
  const title = $derived({ account: '계좌', thesis: '가설', source: '원문 구간' }[context.kind]);

  $effect(() => {
    const selected = context;
    label = ''; coordinate = ''; issue = '';
    if (example) {
      label = { account: '합성 수동 계좌', thesis: '합성 공급계약 가설 · 1판', source: '합성 공급계약 공시' }[selected.kind];
      coordinate = selected.kind === 'source' ? 'lines 1-1, chars [0,21)' : '';
      return;
    }
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]);
    void load(selected, signal);
    return () => controller.abort();
  });

  async function load(item: Context, signal: AbortSignal) {
    switch (item.kind) {
      case 'account': {
        const [portfolio_id, account_id] = item.ref.split('/');
        const result = await api.getManualAccount({ portfolio_id, account_id }, signal);
        if (signal.aborted) return;
        if (result.kind === 'ready') label = result.data.display_name;
        else issue = reviewError(result.kind);
        break;
      }
      case 'thesis': {
        const result = await api.getThesis(item.ref, { version: item.version }, '', signal);
        if (signal.aborted) return;
        if (result.kind === 'ready') label = `${result.data.thesis.subject_id} · ${result.data.thesis.horizon} · ${result.data.thesis.version}판`;
        else issue = reviewError(result.kind);
        break;
      }
      case 'source': {
        const result = await api.localRead(`/api/v1/knowledge-sources/${encodeURIComponent(item.ref)}`,
          (value): value is { excerpts: unknown[] } => isObject(value) && value.source_id === item.ref && Array.isArray(value.excerpts), signal);
        if (signal.aborted) return;
        if (result.kind !== 'ready') { issue = reviewError(result.kind); break; }
        const pin = result.data.excerpts.find((entry) => isObject(entry) && entry.source_version === item.excerpt);
        if (!isObject(pin) || typeof pin.text !== 'string' || typeof pin.source_locator !== 'string') issue = '고정한 원문 구간을 찾을 수 없습니다.';
        else { label = pin.text; coordinate = pin.source_locator; }
        break;
      }
    }
  }
</script>

{#if issue}<p role="alert">{issue}</p>
{:else if label}
  <dl class="metadata context">
    <div><dt>{title}</dt><dd>{label}</dd></div>
    {#if coordinate}<div><dt>원문 좌표</dt><dd>{coordinate}</dd></div>{/if}
  </dl>
{:else}<p role="status">대화 문맥 확인 중…</p>{/if}
