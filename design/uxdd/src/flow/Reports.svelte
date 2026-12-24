<script lang="ts">
  import { desk, type Navigate } from './desk.svelte';
  import { tape } from './tape.svelte';
  import type { Snippet } from 'svelte';
  import { fmt, pct, signed, type Snapshot } from './market';
  import MarketLine from './MarketLine.svelte';
  import { briefItem } from './today';
  import ItemActions from './ItemActions.svelte';
  let {route,go,ask,briefingPicker}:{route:string;go:Navigate;ask:(s:string,view:Snapshot)=>void;briefingPicker:Snippet<[string]>}=$props();
  const draft=$derived(route==='make-brief');
  const report=$derived(draft?tape.draft:route==='reports'?tape.reports[0]:tape.reports.find(r=>r.id===route));
  const s=$derived(report?.market??tape.contexts[route]);
</script>
{#if s}
  <button class="flat blue" onclick={()=>go('today')}>‹ 홈으로</button>
  <div class="titleline">
    <h1>{report?.heading??'대화에 사용한 시황'}</h1>
    {#if report&&!draft}{@render briefingPicker(report.id)}{/if}
  </div>
  <p class="subtitle">12.15 · {s.time} KST 기준 · {s.region==='kr'?'국내':'미국'}{report?' · '+report.method:''}{draft?' · 미리보기':''}</p>
  {#each report?.notes??[s.summary] as note}<p>{note}</p>{/each}
  {#each s.quotes as q}
    <div class="block">
      <h2>{q.name}　{fmt(q.point,2)}　{pct(q.change)}</h2>
      <MarketLine path={q.path}/>
      <p>상승 {fmt(q.up)} · 보합 {fmt(q.flat)} · 하락 {fmt(q.down)}</p>
      {#if s.region==='kr'}<p>외국인 {signed(q.flows[0])}억 · 기관 {signed(q.flows[1])}억 · 개인 {signed(q.flows[3])}억</p>{/if}
    </div>
  {/each}
  <details><summary>업종과 주요 종목 ›</summary>
    {#each s.leaders as group}
      <div class="block"><b>{group.name} {pct(group.change)}</b>
        <p>{group.stocks.map(m=>m.name+' '+pct(m.change)).join(' · ')}</p></div>
    {/each}
  </details>
  {#if !draft&&report}
    <ItemActions {go} item={briefItem(report)} view={s}/>
  {/if}
  <div class="buttons">
    {#if draft}
      <button class="minor" onclick={()=>{tape.draft=undefined;go('today')}}>취소</button>
      <button class="btn" onclick={()=>go(tape.save()??'reports')}>브리핑 보관</button>
    {:else}
      {#if !report}<button class="minor" onclick={()=>go('reports')}>브리핑</button>{/if}
      <button class="btn" onclick={()=>ask('시장',s!)}>이 시점으로 묻기</button>
    {/if}
  </div>
{:else}
  <div class="titleline"><h1>브리핑</h1><button class="minor" onclick={()=>go('today')}>홈으로</button></div>
  <p class="subtitle">홈에서 ‘브리핑 만들기’를 누르면 해당 시각의 시장 정보를 저장할 수 있어요.</p>
  <button class="minor" onclick={()=>go('import')}>합성 브리핑 가져오기</button>
{/if}
