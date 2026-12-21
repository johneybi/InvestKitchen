<script lang="ts">
  import { ChevronDown, ChevronRight } from '@lucide/svelte';
  import { desk, price, type Navigate } from './desk.svelte';
  import { personal as home, share } from './personal.svelte';
  import { bookFor, planFor, summary } from './portfolio';
  import { pct, tone, type Snapshot } from './market';

  let {go, ask, openStock, market, quotesAvailable}:{
    go:Navigate; ask:(s:string)=>void; openStock:(s:string)=>void; market:Snapshot; quotesAvailable:boolean
  }=$props();
  const manual=$derived(home.books.find(b=>b.id==='manual'));
  const plan=$derived(manual&&desk.plan(manual.id));
  const power=$derived(manual&&summary([manual]));
  const sector=$derived(power?.allocation.find(a=>a.name==='전력기기'));
  const hanbitQuote=$derived(quotesAvailable?market.members.find(m=>m.name==='한빛전력'):undefined);
  const samsungQuote=$derived(quotesAvailable?market.members.find(m=>m.name==='삼성전자'):undefined);
  const reviewed=$derived(home.latest.filter(id=>home.seen(id)));
  const due=$derived(desk.observations.filter(c=>home.books.some(b=>b.id===c.account)));
  const count=$derived(home.fresh.length+due.length);
  let more=$state(false);
</script>

{#snippet notice(id:string)}
  {#if id==='source'&&home.delivery}
    <details name="home-impact">
      <summary>
        <span class="badge">정정 공시</span>
        <b>한빛전력 · 납품 예정액 120억 → 90억 원</b>
        <time>10:20</time>
        <ChevronDown size={16}/>
      </summary>
      <div class="impact-pills">
        <button class="pill hold" onclick={()=>openStock('한빛전력')}>
          {home.chosen?.name??'전체 계좌'} {home.valued?share(home.delivery.amount,home.balance.total):home.delivery.qty+'주'}
          {#if hanbitQuote} · 오늘 <b class={tone(hanbitQuote.change)}>{pct(hanbitQuote.change)}</b>{/if}
        </button>
        <button class="pill warn" onclick={()=>go('topic-delivery')}>납품 가설 · 확정액 대기</button>
        {#if manual&&power&&sector&&plan?.sector==='전력기기'}
          <button class="pill" onclick={()=>go('plan')}>
            {home.chosen?'전력기기':'연습 계좌 전력기기'} {home.valued?share(sector.amount,power.total):'비중 미확인'} · {plan.review.replace('12월 15일 ','')} {plan.threshold}% {plan.direction}
          </button>
        {/if}
      </div>
      <p>2분기 예정액 중 30억 원이 3분기로 넘어갔어요. 총계약액은 그대로예요. <b>2분기 확정 납품액이 100억 원 이상인지</b> 실적 발표에서 확인하세요.</p>
      <div class="links">
        <button class="minor compact" onclick={()=>go('source')}>원문 대조</button>
        <button class="btn compact" onclick={()=>ask('challenge')}>AI로 내 가설 영향 보기</button>
        <button class="flat" onclick={()=>openStock('한빛전력')}>종목 모아보기 ›</button>
        <button class="flat" onclick={()=>go(home.chosen?bookFor(home.chosen.id):'account')}>{home.chosen?.name??'계좌'} 보기 ›</button>
      </div>
    </details>
  {:else if id==='doc-memory'&&home.chips}
    <details name="home-impact">
      <summary>
        <span class="badge research">산업 메모</span>
        <b>반도체 · 재고 감소, 주문도 늘었을까?</b>
        <span class="inline-meta">{home.valued?'내 비중 '+share(home.chips.amount,home.balance.total):'비중 미확인'}{#if samsungQuote} · 삼성전자 <b class={tone(samsungQuote.change)}>{pct(samsungQuote.change)}</b>{/if}</span>
        <time>10:00</time>
        <ChevronDown size={16}/>
      </summary>
      <p>반도체 업황 반등이 실제 장비·소재 신규 주문으로 이어졌는지 다음 공시·출하량에서 함께 확인해요.</p>
      <div class="links">
        <button class="minor compact" onclick={()=>go('doc-memory')}>산업 메모 보기</button>
        <button class="minor compact" onclick={()=>ask('삼성전자')}>AI에 묻기</button>
        <button class="flat" onclick={()=>go('topic-memory')}>연구 질문 ›</button>
      </div>
    </details>
  {/if}
{/snippet}

<section aria-label="지금 확인할 변화">
  <div class="heading">
    <h2>지금 확인할 변화 <span>{count}</span></h2>
    <button onclick={()=>go('checks')}>확인할 조건 <ChevronRight size={14}/></button>
  </div>
  <div class="updates">
    {#each home.fresh as route (route)}{@render notice(route)}{/each}
    {#each due.slice(0,more?due.length:3-home.fresh.length) as c (c)}
      {@const owner=home.books.find(b=>b.id===c.account)}
      <details>
        <summary>
          <span class="badge research">마감 대기</span><b>{c.stock} 종가 {price(c.price)} {c.direction}</b>
          <ChevronDown size={16}/>
        </summary>
        <p>{owner?.name} · {c.reason}</p>
        <div class="links"><button onclick={()=>go(planFor(c.account))}>운영 전략</button><button onclick={()=>go('checks')}>조건 보기</button></div>
      </details>
    {/each}
    {#if !count}
      <p class="calm">{home.books.length?'새로 확인할 변화가 없습니다.':home.missing?'잔고를 갱신하면 관련 변화를 볼 수 있어요.':'관심 종목과 연구 질문을 등록해 보세요.'}</p>
      <div class="links"><button onclick={()=>go('watch')}>관심 관리</button><button onclick={()=>go('research')}>연구 질문 보기</button></div>
    {/if}
    {#if count>3}
      <button class="remaining" aria-expanded={more} onclick={()=>more=!more}>{more?'접기':'변화 더 보기'} {more?'':count-3+'건'}</button>
    {/if}
    {#if reviewed.length}
      <button class="history" aria-expanded={home.history} onclick={()=>home.history=!home.history}>읽은 자료 {reviewed.length}건 {home.history?'접기':'다시 보기'}</button>
      {#if home.history}
        <div class="reviewed">{#each reviewed as id}{@render notice(id)}{/each}</div>
      {/if}
    {/if}
  </div>
</section>
<style>
  section{margin:6px 0 0;padding:9px 0 0;border-top:1px solid var(--rule)}
  details[open] summary :global(svg){transform:rotate(180deg)}
  summary{cursor:pointer}
  summary:hover b{color:var(--blue)}
  .heading{display:flex;align-items:center;justify-content:space-between;gap:4px 10px;flex-wrap:wrap;margin-bottom:4px}
  h2 span,.history,.remaining{color:#305e9c}
  .heading button,.history,.remaining{font-size:13px;min-height:30px}
  .heading>button{color:var(--sub);gap:2px}
  .heading h2{font-size:15px}
  .heading h2 span{margin-inline-start:4px;font-size:13px}
  .updates{min-width:0}
  details{border:0;margin:0}
  details+details{border-top:1px solid var(--rule)}
  summary{display:flex;align-items:center;gap:8px;font-size:13.5px;padding:9px 0}
  summary:focus-visible{outline-offset:-2px}
  summary::-webkit-details-marker{display:none}
  summary b{flex:1;min-width:0}
  summary :global(svg){color:var(--sub)}
  .inline-meta{font-size:12px;color:var(--sub);font-weight:560;white-space:nowrap}
  .badge{font-size:11.5px;font-weight:680;background:#fff1dd;color:#91520c;border-radius:5px;padding:2px 7px;flex:none}
  .research{color:#345d87;background:#edf3fa}
  .impact-pills{display:flex;flex-wrap:wrap;gap:6px;margin:2px 0 9px}
  .pill{font-size:12px;font-weight:620;padding:4px 9px;border-radius:6px;background:#f4f7fb;border:1px solid #dce4ee;color:var(--slate);min-height:26px}
  .pill.hold{background:#eef4fe;border-color:#c4d8f5;color:#2154a3}
  .pill.warn{background:#fff7eb;border-color:#f0ddbe;color:#87530e}
  .links{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:10px 0 12px}
  .compact{min-height:32px;padding:5px 11px;font-size:12.5px;border-radius:7px}
  .links .flat{font-size:12.5px;min-height:30px;padding:0 4px}
  p{margin:0;font-size:13.5px;color:#506177;line-height:1.6}
  .calm{margin-top:8px}
  .history,.remaining{margin:8px 12px 0 0}
  @container (max-width:620px){
    .inline-meta{display:none}
  }
  @container (max-width:395px){
    .heading button{font-size:12px}
    summary{gap:6px;flex-wrap:wrap;font-size:13px}
    summary time{display:none}
    .badge{font-size:11px;padding:2px 5px}
  }
</style>
