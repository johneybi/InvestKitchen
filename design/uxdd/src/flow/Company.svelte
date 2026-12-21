<script lang="ts">
  import {desk,editable,stockNames} from './desk.svelte';
  import {personal} from './personal.svelte';
  import Conditions from './Conditions.svelte';
  import { tape } from './tape.svelte';
  import { snapshot, pct, fmt } from './market';
  import {people, summary, money, weight, pathFor, bookFor, ledgerFor, type Book} from './portfolio';
  import { documents } from './evidence';
  import type {Topic} from './topics';

  let {target,go,topics,books,accountOwner,following=$bindable()} : {
    target:string; go:(r:string)=>void; topics:Topic[]; books:Book[]; accountOwner:string;
    following:string[];
  } = $props();
  let region=$derived(snapshot(0,'us').members.some(m=>m.name===target)?'us' as const:'kr' as const);
  let market=$derived(snapshot(tape.tick,region));
  let quote=$derived(market.members.find(m=>m.name===target));
  let owner = $state('');
  const defaultOwner = $derived(accountOwner || (!personal.hidden && books.some(b=>b.owner==='me') ? 'me' : ''));
  let chosen = $derived(owner || defaultOwner);
  let active = $derived(personal.hidden || chosen === 'off' ? '' : chosen);
  let mine = $derived(books.filter(b=>b.owner===active));
  let overall = $derived(summary(mine));
  let stake = $derived(overall.rows.find(r=>r.stock===target));
  const symbol=$derived(stockNames.find(name=>name===target));
  const conditionBook=$derived(active==='me'?mine.find(b=>editable(b)&&b.positions.some(([name,qty])=>name===target&&qty>0)):undefined);
  let trades = $derived(mine.flatMap(b=>b.trades.filter(t=>t.stock===target).map(t=>({...t,book:b}))));
  let research = $derived(topics.filter(t=>t.targets.includes(target)));
  let docs = $derived(desk.blank?[]:documents.filter(d=>d.company===target || (target==='전력기기' && d.id==='delivery')));
  const notes:Record<string,string> = {
    '삼성전자':'반도체주가 반등했다. 업종 흐름과 기업의 실제 주문 변화를 나눠 본다.',
    '한빛전력':'10:20 정정 공시 · 내년 2분기 납품 예정액 120억 → 90억 원.',
    '한결반도체':'장비주 수요를 확인할 거래대금 집계가 지연됐다.',
    '전력기기':'한빛전력 납기 변경이 업종 전체의 변화인지 확인한다.'
  };
</script>

<div class="titleline">
  <h1>{target}</h1>
  <button class="minor" onclick={()=>following=following.includes(target)?following.filter(x=>x!==target):[...following,target]}>
    {following.includes(target)?'관심 해제':'관심에 추가'}
  </button>
</div>
<p class="muted">12월 15일 {market.time} 기준</p>
<div class="hub">
  <section>
    <h2>오늘</h2>
    <button class="flat blue" onclick={()=>go(desk.begin(target,'','',tape.capture(market)).id)}>AI 상담 ›</button>
    {#if quote}<p>{quote.sector} · {pct(quote.change)} · 거래대금 {fmt(quote.turnover)}{region==='kr'?'억 원':'백만 달러'}</p>{/if}
    {#if target==='국내 시장'}<p>{market.summary}</p>{:else if notes[target]}<p>{notes[target]}</p>{/if}
    <button class="flat blue" onclick={()=>{tape.region=region;tape.tab='종합';go('today')}}>현재 시황 보기 ›</button>
  </section>
  <section>
    <h2>리서치</h2>
    {#each research as t}
      <button class="flat blue" onclick={()=>go(t.id)}>{t.question} ›</button>
      {#if t.observation}<p>{t.observation}</p>{/if}
    {:else}<p>연결된 연구가 없습니다.</p>
      <button class="flat blue" onclick={()=>go('research')}>질문 남기기 ›</button>
    {/each}
    {#if !desk.blank && target==='한빛전력'}<button class="flat blue" onclick={()=>go('thesis')}>납품 가설과 변경 이력 ›</button>{/if}
  </section>
  <section>
    <h2>포트폴리오</h2>
    {#if personal.hidden}
      <p class="muted">개인정보 가리기가 켜져 있어요.</p>
      <button class="flat blue" onclick={()=>go('today')}>홈에서 표시 설정 ›</button>
    {:else if books.length}
      <div class="buttons people">
        {#each people.filter(p=>books.some(b=>b.owner===p.id)) as p}
          <button class="minor" aria-pressed={active===p.id} onclick={()=>owner=active===p.id?'off':p.id}>{p.id==='me'&&!active?'내 보유 보기':p.name}</button>
        {/each}
      </div>
    {/if}
    {#if active}<small>{people.find(p=>p.id===active)?.name} · 전체 계좌 기준</small>{/if}
    {#if !personal.hidden&&!books.length}<p>등록한 계좌가 없습니다.</p>{/if}
    {#if active}
      {#if stake}
        <strong>{stake.qty}주 · {money(stake.amount)} · 전체의 {weight(stake.amount,overall.total)}</strong>
        <small>{stake.sector} 전체 비중 · {weight(overall.allocation.find(a=>a.name===stake.sector)?.amount ?? 0,overall.total)}</small>
        {#each mine as b}
          {@const position=b.positions.find(([name])=>name===target)}
          {#if position && position[1]>0}
            <button class="flat blue" onclick={()=>go(bookFor(b.id))}>{b.name} · {position[1]}주 ›</button>
          {/if}
        {/each}
      {:else}<p>보유 내역이 없습니다.</p>{/if}
      {#each trades as t}
        <button class="flat blue" onclick={()=>go(ledgerFor(t.book.id))}>{t.book.name} · {t.text} ›</button>
      {:else}<small>확인된 체결 없음</small>{/each}
      <button class="flat blue" onclick={()=>go(pathFor(active))}>섹터별 비중 보기 ›</button>
      <button class="flat blue" onclick={()=>go('compare')}>사람별 비교 ›</button>
      {#if conditionBook&&symbol}
        <details>
          <summary>{conditionBook.name} · 관찰 조건</summary>
          <Conditions book={conditionBook} {symbol} {go}/>
        </details>
      {/if}
    {/if}
  </section>
  <section>
    <h2>지식</h2>
    {#each desk.sources.filter(d=>d.company===target) as s}
      <button class="flat blue" onclick={()=>go(s.id)}>{s.title} · {s.location} ›</button>
    {/each}
    {#each docs as d}
      <button class="flat blue" onclick={()=>go(d.id==='delivery'?'source':'doc-'+d.id)}>{d.headline} ›</button>
      <p>{d.summary}</p>
    {:else}{#if !desk.sources.some(s=>s.company===target)}<p>연결된 원문이 없습니다.</p>{/if}{/each}
    {#if desk.mentors && target==='삼성전자'}
      <button class="flat blue" onclick={()=>go('mentors')}>가상 멘토 B · 업종 반등과 주문 회복 구분 ›</button>
    {:else if desk.mentors && target==='새봄소재'}
      <button class="flat blue" onclick={()=>go('mentors')}>멘토 A · 발언 정정 보기 ›</button>
    {:else}<small>연결된 멘토 발언 없음</small>{/if}
  </section>
</div>
<style>
  .hub{display:grid;grid-template-columns:1fr 1fr;gap:6px 26px;margin-top:16px}
  section{display:grid;align-content:start;justify-items:start;gap:9px;padding:18px 0;border-top:1px solid var(--rule);min-width:0}
  p,.flat{font-size:14px;line-height:1.65}
  .people{display:flex;flex-wrap:wrap;gap:6px;margin:0}
  .minor{font-size:13px;padding:6px 10px}
  @media(max-width:1100px){.hub{grid-template-columns:1fr}}
</style>
