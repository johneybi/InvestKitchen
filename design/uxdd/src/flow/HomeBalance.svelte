<script lang="ts">
  import { ChevronDown, ChevronRight } from '@lucide/svelte';
  import { desk, type Navigate } from './desk.svelte';
  import { personal as home, share, updateFor } from './personal.svelte';
  import { bookFor, money, planFor, summary } from './portfolio';

  let {go,pending,showBasis}:{
    go:Navigate;pending:string[];showBasis:()=>void
  }=$props();
  let picking=$state(false);
  let showBooks=$state(false);
  const balance=$derived(home.balance);
  const selected=$derived(home.chosen);
  const plan=$derived(selected&&desk.plan(selected.id));
  const colors:Record<string,string>={'반도체':'#426ba9','전력기기':'#c48344','분산형 펀드':'#518b87','현금':'#afb9ca','소재':'#826aa6','금융':'#6b8154'};
</script>

<section class="funds" aria-label="내 계좌">
  <div class="topline">
    <button class="heading" onclick={()=>go(selected?bookFor(selected.id):'account')}>내 계좌 <ChevronRight size={15}/></button>
    {#if home.own.length}
      <select aria-label="홈 계좌 범위" value={home.scope} onchange={e=>{home.select(e.currentTarget.value);picking=false}}>
        <option value="">나 · 전체 계좌</option>
        {#each home.own as b}<option value={b.id}>{b.name}</option>{/each}
      </select>
      {#if home.writable.length}
        <button class="update" onclick={()=>home.writable.length===1?go(updateFor(home.writable[0])):picking=!picking}>{picking?'닫기':'계좌 갱신'}</button>
      {:else}<small>조회 전용</small>{/if}
    {/if}
  </div>
  {#if picking}
    <div class="picklist"><b>갱신할 계좌</b>
      {#each home.writable as b}<button onclick={()=>go(updateFor(b))}>{b.name} ›</button>{/each}
    </div>
  {/if}
  {#if home.own.length}
    {#if home.missing}
      <button class="notice" onclick={()=>go('update')}>확인 필요 · 연습 계좌 미수신 · {home.books.length}/{home.range.length}개 확인 ›</button>
    {:else if pending.length&&home.range.some(b=>b.id==='manual')}
      <button class="notice" onclick={()=>go('update')}>확인 필요 · 연습 계좌 {pending.join(', ')} 변경 보류 ›</button>
    {/if}
    {#if home.books.length}
      <button class="value" onclick={()=>go(selected?bookFor(selected.id):'account')}>
        <span>
          <small>{home.valued?'총평가액':'확인한 보유'}</small>
          <strong>{home.valued?money(balance.total):balance.rows.length+'종목'}</strong>
        </span>
        <span>
          <small>{home.missing?'확인한 현금':'현금'}</small>
          <b>{money(balance.cash)} {home.valued&&balance.total?'· '+share(balance.cash,balance.total):''}</b>
        </span>
      </button>
      {#if home.valued&&balance.total}
        <div class="alloc-bar" aria-label="자산 배분 비율">
          {#each balance.allocation as a}
            <span style:width={100*a.amount/balance.total+'%'} style:background={colors[a.name]??'#9aa8bc'} title={a.name+' '+share(a.amount,balance.total)}></span>
          {/each}
        </div>
        <div class="alloc-legend">
          {#each balance.allocation as a}
            <span><i style:background={colors[a.name]??'#9aa8bc'}></i>{a.name} <b>{share(a.amount,balance.total)}</b></span>
          {/each}
        </div>
      {:else if !home.valued}
        <p>{home.missing?'미수신 계좌를 제외했어요.':'평가 가격을 받지 못했어요.'} 전체 평가액과 비중은 미확인입니다.</p>
      {/if}
      <div class="account-tools">
        {#if !selected}
          <button class="show-books" aria-expanded={showBooks} onclick={()=>showBooks=!showBooks}>계좌별 잔고와 전략 <ChevronDown size={14}/></button>
        {:else}
          <button class="plan" onclick={()=>go(planFor(selected.id))}>운영 전략 · {plan?.title??'전략 설정'} ›</button>
        {/if}
        <button class="basis" title="잔고 출처와 계산 기준" onclick={showBasis}>12.15 11:20 기준 <ChevronRight size={13}/></button>
      </div>
      {#if selected}
        {#if plan}
          <p>{plan.policy}</p>
          <small>{plan.review} · {plan.sector} {plan.threshold}% {plan.direction} 재검토</small>
        {/if}
      {:else if showBooks}
        {#each home.books as b}
          <div class="account">
            <button onclick={()=>home.select(b.id)}><b>{b.name}</b><span>{home.valued?money(summary([b]).total):summary([b]).rows.length+'종목'}</span></button>
            <button onclick={()=>go(planFor(b.id))}>{desk.plan(b.id)?.title??'전략 설정'} <ChevronRight size={13}/></button>
          </div>
        {/each}
      {/if}
    {:else}
      <p>잔고가 확인되면 보유 수량과 현금을 표시합니다.</p>
    {/if}
  {:else}
    <p>계좌를 등록하면 시장과 함께 내 보유 종목의 변화도 볼 수 있어요.</p>
    <button class="minor" onclick={()=>go('register')}>수동 계좌 만들기</button>
  {/if}
</section>
<style>
  .funds{min-width:0;container-type:inline-size}
  .topline,.account,.account button,.picklist{display:flex;align-items:center;gap:8px}
  .topline,.picklist{flex-wrap:wrap}
  .topline{min-height:32px}
  .heading{font-weight:750;font-size:17px;margin-right:auto}
  .update,.picklist button,.plan,.account button+button{color:#305e9c;font-size:13px}
  .update,select{border:1px solid #d8e1ec;border-radius:6px;padding:4px 8px;min-height:30px;font-size:13px;background:white;max-width:48%}
  select{font-family:inherit;color:inherit}
  .value{display:grid;width:100%;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:10px;margin:12px 0 8px;align-items:end}
  .value span{display:grid;gap:2px}
  .value strong{font-size:24px;letter-spacing:-.045em;line-height:1.15}
  .value b{font-size:14.5px}
  .value span+span{border-inline-start:1px solid var(--rule);padding-inline-start:12px}
  .alloc-bar{display:flex;height:9px;border-radius:999px;overflow:hidden;background:#e8edf4;margin:12px 0 7px}
  .alloc-bar span{display:block;height:100%}
  .alloc-legend{display:flex;flex-wrap:wrap;gap:4px 11px;font-size:11.5px;color:var(--sub);margin-bottom:10px}
  .alloc-legend span{display:inline-flex;align-items:center;gap:4px;white-space:nowrap}
  .alloc-legend i{width:7px;height:7px;border-radius:2px;display:inline-block}
  .account{justify-content:space-between;font-size:13px;border-top:1px solid var(--rule)}
  .account button{min-height:42px;gap:3px}
  .account button:first-child{flex:1;max-width:50%;justify-content:space-between;flex-wrap:wrap}
  .account button+button{justify-content:end}
  .picklist,.notice{margin-top:9px}
  .notice{color:#924915;font-size:13px}
  .plan{font-weight:700}
  p{font-size:13px;color:#52647b;margin:9px 0}
  .account-tools{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 8px;align-items:center;border-top:1px solid #dfe5ed;padding-top:6px}
  .account-tools button{gap:3px;min-height:30px}
  .show-books{font-size:13px}
  .show-books[aria-expanded=true] :global(svg){transform:rotate(180deg)}
  .basis{font-size:12px;color:#5d6c80}
  @container (max-width:399px){
    .value strong{font-size:23px}
    .value b{font-size:14px}
    .value{margin:14px 0 5px}
    .account button,.account button+button{font-size:12px}
    .topline{gap:6px}
    .heading{font-size:16px}
    .update,select{padding:4px 6px;font-size:12px}
  }
  @container (max-width:296px){
    .value strong{font-size:21px}
    .value span+span{padding-inline-start:8px}
    .value b{font-size:13px}
    .heading{font-size:15px}
    .account-tools{gap:2px 6px}
    .show-books{font-size:12px}
  }
</style>
