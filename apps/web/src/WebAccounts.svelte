<script lang="ts">
  import { onMount } from 'svelte';
  import type { ApiClient } from '../../../packages/investkitchen-client/apiClient';
  import { isTarget, observationInput, targetKey } from '../../../packages/investkitchen-client/manualPortfolio';
  import type { AccountState, AccountTarget } from '../../../packages/investkitchen-client/manualPortfolio';
  import { isObject } from '../../../packages/investkitchen-client/researchThesis';
  import ReviewCard from './ReviewCard.svelte';
  import { createWebReviews, readRecovery, reviewError } from './webReviews';
  import type { Review } from './webReviews';

  let { api, contextLink }: { api: ApiClient; contextLink?: (target: string) => string } = $props();
  type ListedAccount = AccountTarget & { registered: boolean; display_name: string | null };
  type InitialRow = { id: number; kind: 'position' | 'cash'; selected: boolean; symbol: string; venue: string; name: string; currency: string; value: string };
  type UpdateRow = { id: string; label: string; before: number | null; kind: 'position' | 'cash'; value: string; selected: boolean };
  type InitialValue = { selected: boolean; symbol: string; venue: string; name: string; quantity: number } | { selected: boolean; currency: string; amount: number };
  type UpdateValue = { row_id: string; value: number; selected: boolean };

  let accounts = $state<ListedAccount[]>([]);
  let canUpdate = $state(false);
  let listed = $state(false);
  let target = $state<ListedAccount>();
  let account = $state<AccountState>();
  let rows = $state<InitialRow[]>([]);
  let updates = $state<UpdateRow[]>([]);
  let displayName = $state('');
  let effectiveAt = $state(now());
  let precision = $state<'source_exact' | 'date_only'>('source_exact');
  let busy = $state(false);
  let message = $state('');
  let notice = $state('');
  let review = $state<Review>();
  let recovering = $state(Boolean(readRecovery('manual-portfolio')));
  let nextId = 0;
  const controller = new AbortController();
  const reviews = $derived(createWebReviews(api, 'manual-portfolio'));
  const locked = $derived(busy || Boolean(review) || recovering);

  function now() { return new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 19); }
  function pair(item: AccountTarget) { return `${item.portfolio_id}/${item.account_id}`; }
  function listedAccount(value: unknown): value is ListedAccount {
    return isTarget(value) && typeof value.registered === 'boolean' &&
      (typeof value.display_name === 'string' || value.display_name === null);
  }
  function numberValue(input: string, nonnegative: boolean): number | undefined {
    const text = input.trim();
    if (!/^-?\d+(?:\.\d+)?$/.test(text)) return;
    const value = Number(text);
    if (!Number.isFinite(value) || Math.abs(value) > Number.MAX_SAFE_INTEGER ||
        (nonnegative && value < 0) || (value === 0 && /[1-9]/.test(text))) return;
    return value;
  }
  function fillUpdates(state: AccountState) {
    updates = [
      ...state.positions.map((item) => ({ id: item.position_id, label: [item.display_name, item.symbol, item.venue, item.currency].filter(Boolean).join(' · ') || item.position_id, before: item.quantity, kind: 'position' as const, value: '', selected: false })),
      ...state.cash.map((item) => ({ id: item.cash_id, label: `${item.currency} ${item.cash_kind}`, before: item.amount, kind: 'cash' as const, value: '', selected: false })),
    ];
  }
  async function loadList() {
    busy = true; message = '';
    const result = await api.listManualAccounts(controller.signal);
    if (controller.signal.aborted) return;
    busy = false;
    if (result.kind !== 'ready') { message = reviewError(result.kind); return; }
    if (!result.data.accounts.every(listedAccount)) { message = '계좌 목록 형식을 확인할 수 없습니다.'; return; }
    accounts = result.data.accounts as ListedAccount[];
    canUpdate = result.data.can_update;
    listed = true;
    if (accounts.length === 1 && !target && !recovering) await choose(targetKey(accounts[0]));
  }
  async function choose(key: string) {
    if (locked) return;
    target = accounts.find((item) => targetKey(item) === key);
    account = undefined; rows = []; updates = []; displayName = ''; message = ''; notice = '';
    if (target?.registered) await refresh();
  }
  async function refresh() {
    if (!target || locked) return;
    busy = true; message = ''; notice = '';
    const result = await api.getManualAccount(target, controller.signal);
    if (controller.signal.aborted) return;
    busy = false;
    if (result.kind !== 'ready') { account = undefined; message = reviewError(result.kind); return; }
    account = result.data; fillUpdates(result.data);
    notice = '계좌 저장판을 조회했습니다.';
  }
  function addRow(kind: 'position' | 'cash') {
    rows = [...rows, { id: nextId++, kind, selected: true, symbol: '', venue: 'KRX', name: '', currency: 'KRW', value: '' }];
  }
  function initialValues(): InitialValue[] | undefined {
    const values: InitialValue[] = [];
    for (const row of rows) {
      const value = numberValue(row.value, row.kind === 'position');
      if (value === undefined) return;
      if (row.kind === 'position') {
        const symbol = row.symbol.trim().toUpperCase();
        const name = row.name.trim();
        if (!/^[0-9A-Z][0-9A-Z.-]{0,15}$/.test(symbol) || !name || name.length > 100 || /[\x00-\x1f]/.test(name)) return;
        values.push({ selected: row.selected, symbol, venue: row.venue, name, quantity: value });
      } else values.push({ selected: row.selected, currency: row.currency, amount: value });
    }
    return values;
  }
  function updateValues(): UpdateValue[] | undefined {
    const values: UpdateValue[] = [];
    for (const row of updates) {
      if (!row.value.trim() && !row.selected) continue;
      const value = numberValue(row.value, row.kind === 'position');
      if (value === undefined) return;
      values.push({ row_id: row.id, value, selected: row.selected });
    }
    return values;
  }
  async function inspect() {
    if (!target || !canUpdate || locked || readRecovery('manual-portfolio')) return;
    const observed = observationInput(effectiveAt, precision);
    const values = target.registered ? updateValues() : initialValues();
    const name = displayName.trim();
    if (!observed || !values?.length || values.length > 200 || !values.some((item) => item.selected) ||
        (!target.registered && (!name || name.length > 100 || /[\x00-\x1f]/.test(name))) ||
        (target.registered && !account)) {
      message = '관측 시각과 선택한 행을 확인하고 입력한 모든 행의 수량·금액을 채우세요.'; return;
    }
    const proposal = target.registered
      ? { mode: 'update', base_version: account!.version, observed_at: observed, rows: values }
      : { mode: 'initial', display_name: name, observed_at: observed, rows: values };
    busy = true; message = ''; notice = '';
    const result = await reviews.preview(pair(target), proposal, controller.signal);
    if (controller.signal.aborted) return;
    busy = false;
    if (result.kind !== 'ready') { message = reviewError(result.kind); return; }
    const view = result.data.review;
    const sameRows = Array.isArray(view.rows) && view.rows.length === values.length && values.every((row, index) => {
      const returned = (view.rows as unknown[])[index];
      if (!isObject(returned) || !Object.entries(row).every(([key, value]) => returned[key] === value)) return false;
      if ('row_id' in row) {
        const original = updates.find((item) => item.id === row.row_id);
        const label = account?.positions.find((item) => item.position_id === row.row_id)?.display_name ??
          account?.cash.find((item) => item.cash_id === row.row_id)?.currency ?? null;
        return Boolean(original) && returned.before === original?.before && returned.label === label;
      }
      return returned.row_id === ('symbol' in row ? `position:${row.venue}:${row.symbol}` : `cash:${row.currency}`);
    });
    if (view.mode !== proposal.mode || view.display_name !== (target.registered ? account?.display_name : name) ||
        !isObject(view.observed_at) || view.observed_at.value !== observed.value || view.observed_at.precision !== observed.precision || !sameRows) {
      message = '서버의 검토 내용이 입력과 일치하지 않습니다. 다시 조회하세요.'; return;
    }
    review = result.data;
  }
  async function reread(result: Record<string, unknown>, resultTarget: string, signal: AbortSignal) {
    if (typeof result.portfolio_id !== 'string' || typeof result.account_id !== 'string' ||
        typeof result.checkpoint_id !== 'string' || !result.checkpoint_id ||
        resultTarget !== `${result.portfolio_id}/${result.account_id}` || (review && resultTarget !== review.target)) return false;
    const selected = accounts.find((item) => pair(item) === resultTarget);
    if (!selected) return false;
    const current = await api.getManualAccount(selected, signal);
    if (current.kind !== 'ready' || signal.aborted || current.data.checkpoint_id !== result.checkpoint_id) return false;
    target = { ...selected, registered: true, display_name: current.data.display_name };
    accounts = accounts.map((item) => pair(item) === resultTarget ? target! : item);
    account = current.data; fillUpdates(current.data); rows = [];
    notice = '승인한 저장판 ID를 재조회에서 확인했습니다.';
    return true;
  }
  function finished() { review = undefined; recovering = false; }
  onMount(() => { void loadList(); return () => controller.abort(); });
</script>

<section class="panel stack" aria-labelledby="accounts-title" aria-busy={busy}>
  <div class="heading"><h2 id="accounts-title">내 계좌</h2>{#if target?.registered}<button disabled={locked} onclick={refresh}>다시 조회</button>{/if}</div>
  {#if busy}<p role="status">계좌 정보를 확인 중…</p>{/if}
  {#if message}<p role="alert">{message}</p>{/if}
  {#if notice}<p role="status">{notice}</p>{/if}
  {#if listed}
    {#if accounts.length}
      <label>계좌 선택 <select value={target ? targetKey(target) : ''} disabled={locked} onchange={(event) => choose(event.currentTarget.value)}>
        <option value="">계좌를 선택하세요</option>
        {#each accounts as item (targetKey(item))}<option value={targetKey(item)}>{item.display_name ?? item.account_id} · {item.portfolio_id} {item.registered ? '' : '· 미등록'}</option>{/each}
      </select></label>
    {:else}<p>조회 가능한 수동 계좌가 없습니다.</p>{/if}
  {:else if !busy}<button onclick={loadList}>계좌 목록 다시 조회</button>{/if}
  {#if target}
    {#if target.registered && account}
      <h3>{account.display_name}</h3><p>저장 기준 {account.checkpoint_at.value} · 관측 기준 {account.observed_at?.value ?? '기록 없음'}</p>
      {#if contextLink}<a href={contextLink(pair(target))}>계좌 맥락 보기</a>{/if}
      <div class="table-scroll"><table><caption>등록된 보유와 현금</caption><thead><tr><th>적용 선택</th><th>항목</th><th>현재 수량·금액</th><th>새 관측값</th></tr></thead><tbody>
        {#each updates as row (row.id)}<tr><td><input type="checkbox" aria-label={`${row.label} 적용 선택`} disabled={!canUpdate || locked} bind:checked={row.selected} /></td><th>{row.label}</th><td>{row.before ?? '미확인'}</td><td><input aria-label={`${row.label} 새 관측값`} inputmode="decimal" disabled={!canUpdate || locked} bind:value={row.value} /></td></tr>{/each}
      </tbody></table></div>
      <p>값을 입력하고 선택한 행만 적용합니다. 선택하지 않은 입력 행은 보류하여 검토합니다. 빈 행은 관측하지 않은 상태로 둡니다.</p>
    {:else if !target.registered}
      <h3>첫 수동 계좌 등록</h3><p>확인한 값만 입력하세요. 선택하지 않은 입력 행은 보류되며 저장되지 않습니다.</p>
      {#if canUpdate}
        <label>계좌 이름 <input maxlength="100" disabled={locked} bind:value={displayName} /></label>
        {#each rows as row (row.id)}
          <fieldset disabled={locked}><legend>{row.kind === 'position' ? '보유 종목' : '현금'}</legend>
            <label><input type="checkbox" bind:checked={row.selected} /> 적용 선택 (선택 해제 시 보류)</label>
            {#if row.kind === 'position'}
              <label>시장 <select bind:value={row.venue}><option>KRX</option><option>NYSE</option><option>NASDAQ</option></select></label>
              <label>종목 코드 <input maxlength="16" bind:value={row.symbol} /></label><label>종목 이름 <input maxlength="100" bind:value={row.name} /></label>
              <label>관측 수량 <input inputmode="decimal" bind:value={row.value} /></label>
            {:else}<label>통화 <select bind:value={row.currency}><option>KRW</option><option>USD</option></select></label>
              <label>관측 금액 <input inputmode="decimal" bind:value={row.value} /></label>{/if}
            <button type="button" onclick={() => rows = rows.filter((item) => item.id !== row.id)}>행 삭제</button>
          </fieldset>
        {/each}
        <div class="entry"><button disabled={locked || rows.length >= 200} onclick={() => addRow('position')}>보유 종목 추가</button><button disabled={locked || rows.length >= 200} onclick={() => addRow('cash')}>현금 추가</button></div>
      {/if}
    {/if}
    {#if !canUpdate}<p>읽기 전용 계좌입니다.</p>{/if}
    {#if canUpdate && (!target.registered || account)}
      <div class="entry"><label>관측 시각 <input type={precision === 'date_only' ? 'date' : 'datetime-local'} step={precision === 'source_exact' ? 1 : undefined} disabled={locked} bind:value={effectiveAt} /></label>
        <label>정밀도 <select disabled={locked} bind:value={precision} onchange={() => effectiveAt = precision === 'date_only' ? now().slice(0, 10) : now()}><option value="source_exact">날짜와 시각 (KST)</option><option value="date_only">날짜만</option></select></label>
        <button disabled={locked} onclick={inspect}>변경 미리보기</button></div>
    {/if}
  {/if}
  <ReviewCard {api} domain="manual-portfolio" {review} {reread} {finished}>
    {#if review}
      <p>계좌: {String(review.review.display_name)} ({review.target}) · 관측 시각: {effectiveAt}</p>
      <ul>{#if Array.isArray(review.review.rows)}{#each review.review.rows as item, index (index)}
        {#if isObject(item)}<li>{item.selected ? '적용' : '보류'} · {String(item.label ?? item.name ?? item.currency ?? item.row_id)}{item.symbol ? ` (${item.venue} · ${item.symbol})` : ''} · {item.before !== undefined ? `${item.before ?? '미확인'} → ` : ''}{String(item.value ?? item.quantity ?? item.amount)}</li>{/if}
      {/each}{/if}</ul>
    {/if}
  </ReviewCard>
</section>
<style>
  .stack { display: grid; gap: 1rem; }
  .heading { display: flex; align-items: center; justify-content: space-between; }
  .heading h2 { margin: 0; }
  .table-scroll { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; text-align: start; }
  th, td { padding: .5rem; border-bottom: 1px solid var(--line); text-align: start; }
  .entry, fieldset { display: flex; flex-wrap: wrap; align-items: end; gap: 1rem; }
  .entry label, fieldset label { display: grid; gap: .3rem; }
</style>
