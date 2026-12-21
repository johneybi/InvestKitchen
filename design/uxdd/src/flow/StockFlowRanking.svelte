<script lang="ts">
  import { fmt, pct, signed, tone, type Member, type Region } from './market';

  let {members,region,inspect,byTurnover=false}:{
    members:Member[]
    region:Region
    byTurnover?:boolean
    inspect:(sector:string,stock:string)=>void
  }=$props();
  const kr=$derived(region==='kr');
  const flow=$derived(kr&&!byTurnover);
  const title=$derived(flow?'종목 수급 상위':'종목 거래대금 상위');
  const leaders=$derived(members.map(stock=>({
    stock,amount:flow?stock.foreign+stock.inst:stock.turnover
  })).filter(({amount})=>amount>0)
    .sort((a,b)=>b.amount-a.amount||a.stock.name.localeCompare(b.stock.name,'ko'))
    .slice(0,5));
</script>

<section class="stock-rank" aria-label={title}>
  <div class="rank-title">
    <h3>{title}</h3>
    <small>{members.length}종목 기준 · {kr?'억 원':'백만 달러'}</small>
  </div>
  <div class="labels stock-row" class:kr={flow}>
    <span>종목</span>
    {#if flow}<span>외국인</span><span>기관</span><span>합산 순매수</span>
    {:else}<span>전일 대비</span><span>거래대금</span>{/if}
  </div>
  {#each leaders as {stock,amount},i (stock.name)}
    <button class="stock-row" class:kr={flow} data-flow-stock={stock.name} onclick={()=>inspect(stock.sector,stock.name)}>
      <span class="company"><small>{i+1}</small><span>{stock.name}</span><small>{stock.sector}</small></span>
      {#if flow}
        <span class={tone(stock.foreign)}>{signed(stock.foreign)}</span>
        <span class={tone(stock.inst)}>{signed(stock.inst)}</span>
        <b>{signed(amount)}</b>
      {:else}
        <span class={tone(stock.change)}>{pct(stock.change)}</span>
        <b>{fmt(amount)}</b>
      {/if}
    </button>
  {:else}
    <p>{flow?'합산 순매수가 양수인 종목이 없어요.':'거래대금이 확인된 종목이 없어요.'}</p>
  {/each}
</section>

<style>
  .stock-rank{min-width:0;container-type:inline-size}
  .rank-title,.company{display:flex;align-items:center;gap:8px}
  .rank-title{justify-content:space-between;min-height:26px;margin-bottom:9px;flex-wrap:wrap}
  .rank-title small{white-space:nowrap}
  h3{font-size:17px;letter-spacing:-.03em}
  .stock-row{display:grid;grid-template-columns:minmax(0,1.8fr) 1fr 1.1fr;align-items:center;gap:8px;min-height:44px;padding:4px;width:100%;border-bottom:1px solid var(--rule);font-size:14px;text-align:right;font-weight:560}
  .stock-row.kr{grid-template-columns:minmax(0,2.3fr) 1fr 1fr 1.2fr}
  .stock-row span:first-child{text-align:left}
  .company{font-weight:680}
  .company small{font-weight:500}
  .company small:first-child{width:13px;text-align:center}
  .labels{min-height:30px;font-size:12px;color:var(--sub);font-weight:500}
  .stock-row b{font-weight:740}
  button.stock-row:hover,button.stock-row:focus-visible{background:var(--gray)}
  p{padding:16px 4px;color:var(--sub)}
  @container (max-width:475px){
    .company small:last-child{display:none}
    .stock-row{gap:5px;font-size:13px;padding-inline:1px}
    .stock-row.kr{grid-template-columns:minmax(0,1.85fr) .96fr .91fr minmax(64px,1.1fr)}
    .company{gap:4px}
    .labels{font-size:12px}
  }
  @container (max-width:335px){
    h3{font-size:15px}
    .stock-row{font-size:12px;gap:3px}
    .labels{font-size:11px}
  }
</style>
