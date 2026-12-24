<script lang="ts">
  import { BookmarkCheck, BookOpen, ChevronRight } from '@lucide/svelte';
  import { desk, type Navigate } from './desk.svelte';
  import { tape } from './tape.svelte';
  import { focusNews, usNews, newsKind } from './market';
  import { matches, stored, related, newsItem } from './today';
  import { personal } from './personal.svelte';
  import type { Snippet } from 'svelte';
  import SectorMap from './SectorMap.svelte';

  let {go,comparison,inspect,openMarket,empty,failed,children}:{
    go:Navigate;comparison:Snippet;inspect:(group:string,stock?:string,item?:string[])=>void;
    openMarket:(tab:string)=>void;empty:boolean;failed:boolean;children:Snippet
  }=$props();
  const view=$derived(tape.current);
  const kr=$derived(view.region==='kr');
  const items=$derived((kr?focusNews:usNews).map(row=>{
    const d=newsItem(row);
    return {row,source:stored(d),docs:related(d),topics:matches(d),
      link:!kr?'':row[5]==='delivery'&&personal.delivery?'보유 공시':personal.balance.allocation.some(a=>a.name===row[1])?'업종 관련':'',
      follows:desk.following.includes(row[4])||desk.following.includes(row[1])};
  }));
  const feed=$derived(personal.feed);
  let showNews=$state(false);
  let comparing=$state(false);
  const visible=$derived(items.filter(i=>feed==='전체'||(feed==='보유 관련'?i.link:feed==='관심'?i.follows:i.topics.length)));
</script>

<div class="digest" class:single={personal.hidden||failed}>
  {#if !failed}
    <section class="home-news" aria-label="주요 뉴스">
      <div class="news-head">
        <h2>주요 뉴스</h2>
        {#if !personal.hidden}
          <div class="mk-options" role="group" aria-label="뉴스 범위">
            {#each ['전체','보유 관련','관심','연구 관련'] as option}
              <button aria-pressed={feed===option} onclick={()=>{personal.feed=option;showNews=false}}>{option}</button>
            {/each}
          </div>
        {/if}
      </div>
      <div class="news-summary">
        {#each (showNews?visible:visible.slice(0,5)) as e}
          {@const [time,sector,title,,stock]=e.row}
          <div class="headline">
            <button class="article" title={'합성 '+newsKind(e.row)+' · '+time+' KST'} onclick={()=>inspect(sector,stock,e.row)}>
              <time>{time}</time><b>{sector}</b>
              <span>{title}{#if !personal.hidden&&e.link}<small>{e.link}</small>{/if}</span>
            </button>
            {#if !personal.hidden&&e.source}
              <button class="taglink" onclick={()=>go(e.source!.id)}><BookmarkCheck size={13}/>보관됨</button>
            {:else if !personal.hidden&&e.docs.length}
              <button class="taglink" title={e.docs[0].title} onclick={()=>go(e.docs[0].key)}><BookOpen size={13}/>{e.docs.length===1?e.docs[0].where.replace('합성 자료 · ',''):'지식 '+e.docs.length}</button>
            {:else}
              <button class="arrowopen" aria-label={stock+' 뉴스 상세'} onclick={()=>inspect(sector,stock,e.row)}><ChevronRight size={14}/></button>
            {/if}
          </div>
        {:else}
          <div class="placeholder"><p>연결된 {kr?'국내':'미국'} 뉴스가 없어요.</p><button class="flat blue" onclick={()=>personal.feed='전체'}>전체 뉴스 보기</button></div>
        {/each}
        <div class="news-actions">
          {#if visible.length>5}
            <button aria-expanded={showNews} onclick={()=>showNews=!showNews}>{showNews?'뉴스 접기':'뉴스 더 보기'}</button>
          {/if}
          <button onclick={()=>openMarket('뉴스·테마')}>{kr?'뉴스와 수급 전체':'뉴스와 거래대금 전체'} <ChevronRight size={14}/></button>
        </div>
      </div>
    </section>
  {/if}
  {#if !personal.hidden}
    <aside class="account" aria-label="계좌 요약과 확인할 변화">
      {@render children()}
    </aside>
  {/if}
</div>

{#if !failed}
  {#if empty}
    <p class="placeholder">종목 시세가 없어 섹터맵과 순위를 표시할 수 없어요.</p>
  {:else}
    {#key view.region}<SectorMap {view} {inspect} {openMarket}/>{/key}
    <div class="market-links">
      <button aria-expanded={comparing} onclick={()=>comparing=!comparing}>{comparing?'업종 비교 접기':'국내·미국 업종 비교'}</button>
      <button onclick={()=>openMarket('종목 순위')}>전체 종목 순위 <ChevronRight size={14}/></button>
      {#if kr}<button onclick={()=>openMarket('ETF 자금')}>ETF 순유입 <ChevronRight size={14}/></button>{/if}
    </div>
    {#if comparing}{@render comparison()}{/if}
  {/if}
{/if}

<style>
  .digest{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(355px,1fr);gap:var(--home-gap);margin:var(--home-gap) 0 clamp(22px,2.2cqi,32px)}
  .digest:has(:global(details[open]),:global(.picklist),:global([aria-expanded=true])){align-items:start}
  .digest.single{grid-template-columns:minmax(0,1fr)}
  .digest:empty{display:none}
  .home-news,.account{min-width:0;border:1px solid #dce4ee;border-radius:12px;padding:14px clamp(14px,1.6cqi,20px);container-type:inline-size}
  .news-head,.headline,.market-links{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .news-head{justify-content:space-between;min-height:32px;margin-bottom:7px}
  .news-head .mk-options{gap:2px}
  .market-links{gap:8px 20px;justify-content:flex-end;margin:12px 0 20px}
  .market-links button{min-height:32px;font-size:13px;color:#305e9c;gap:2px}
  .market-links button:first-child{margin-right:auto}
  @container (max-width:840px){.digest{grid-template-columns:minmax(0,1fr)}}
  .news-actions{display:flex;gap:4px 16px;flex-wrap:wrap;margin-top:8px}
  .news-actions button{gap:2px;min-height:32px;color:#305e9c;font-size:12.5px}
  .taglink{color:#3467aa;gap:3px;max-width:110px;background:#eef4fe;border-radius:5px;padding:3px 6px;font-size:12px}
  .headline{border-bottom:1px solid var(--rule);min-height:46px;justify-content:space-between;flex-wrap:nowrap}
  .article{flex:1;min-width:0;display:grid;align-items:center;grid-template-columns:44px 62px minmax(0,1fr);font-size:13.5px;padding:10px 0}
  .article:hover span,.article:focus-visible span{color:var(--blue)}
  .article b{color:#526b90;font-size:12px}
  .article time{font-size:12px;font-weight:500}
  .article span{line-height:1.45;font-weight:600}
  .article small{display:inline-block;margin-left:6px;padding:1px 5px;border-radius:4px;background:#fff1dd;color:#91520c;font-size:11px;font-weight:620}
  .news-head .mk-options button{padding:4px 8px;font-size:12px}
  .arrowopen{color:#7d8ea2;justify-content:center;width:28px;min-height:30px}
  .placeholder{padding:18px;background:var(--gray);border-radius:8px}
  @container (max-width:450px){
    .article{grid-template-columns:42px 1fr;gap:3px;font-size:13.5px}
    .article span{grid-column:1/-1}
    .news-head .mk-options button{padding:5px 6px}
    .taglink{max-width:80px}
    .headline{align-items:center}
  }
</style>
