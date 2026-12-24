<script lang="ts">
  import { ArrowDown, ChevronRight } from '@lucide/svelte';
  import { tape } from './tape.svelte';
  import { personal } from './personal.svelte';
  import { fmt, macro, pct, sentimentByRegion, sentimentValue, signed, snapshot, stamp, tone, type SentimentMetric, type Snapshot } from './market';
  import { breadthItem, globalItem, indexItem, type Item } from './today';
  import MarketLine from './MarketLine.svelte';

  let {openMarket,inspect,detail,openSentiment,empty,failed,retry}:{
    openMarket:(name:string)=>void;
    inspect:(group:string,stock?:string,item?:string[],quote?:number)=>void;
    detail:(item:Item,reference?:Snapshot)=>void;openSentiment:(metric:SentimentMetric)=>void;
    empty:boolean;failed:boolean;retry:()=>void
  }=$props();

  function jumpToMap(){
    const heading=document.getElementById('home-sector-map');
    heading?.focus({preventScroll:true});
    heading?.scrollIntoView({block:'start'});
  }
  const view=$derived(tape.current);
  const kr=$derived(view.region==='kr');
  const sentiment=$derived(sentimentByRegion[view.region]);
  const domestic=$derived(kr?view:snapshot(tape.tick,'kr'));
  const usClose=snapshot(0,'us');
  const crossMarket=$derived(kr?usClose:domestic);
  const crossQuote=$derived(crossMarket.quotes[0]);
  const indicators=$derived(macro(tape.tick));
  const contextTime=$derived(stamp(tape.tick));
  const sample=$derived(kr?view.quotes:[view.quotes[0]]);
  const down=$derived(sample.reduce((total,quote)=>total+quote.down,0));
  const institutions=$derived(sample.reduce((total,quote)=>total+quote.flows[1],0));
  const sectorMoves=$derived([
    {label:'강세',group:view.leaders.find(group=>group.change>0)},
    {label:'약세',group:view.leaders.filter(group=>group.change<0).at(-1)}
  ]);
  const headline=$derived(kr
    ?view.quotes[0].change>0&&down>view.size/2?'코스피 상승, 종목 절반 이상은 하락':'국내 시장 흐름'
    :view.quotes.every(q=>q.change>0)?'미국 3대 지수 상승 마감':'미국 정규장 마감');
</script>

<section class="overview" aria-label="시장 요약">
  {#if personal.savedOnly}
    <h2>저장 자료만 보기</h2>
    <p class="offline">외부 시세와 뉴스가 연결되지 않아 현재 지수와 수급, 종목 등락을 표시하지 않습니다.</p>
    <button class="minor" onclick={()=>personal.savedOnly=false}>시세 예시 켜기</button>
  {:else if failed}
    <h2>시세를 불러오지 못했어요</h2><p class="offline">시세를 다시 받으면 갱신을 재개합니다.</p>
    <button class="minor" onclick={retry}>다시 시도</button>
  {:else}
    <h2 class="market-heading">
      <button class="insight" onclick={()=>detail(breadthItem(view))}>{headline} <ChevronRight size={20}/></button>
    </h2>

    <div class="market-panel">
      <div class="market-body">
        <div class="indices" class:us={!kr}>
          {#each view.quotes as quote,i (quote.name)}
            <button class="index" onclick={()=>inspect('','',undefined,i)}>
              <span class="label">{quote.name}</span>
              <span class="numbers"><strong>{fmt(quote.point,2)}</strong><b class={tone(quote.change)}>{pct(quote.change)}</b></span>
              <MarketLine path={quote.path}/>
            </button>
          {/each}
        </div>

        <div class="signals" aria-label="시장 폭과 수급">
          <div class="signal">
            <span class="signal-label">시장 폭</span>
            <button onclick={()=>detail(breadthItem(view))}>
              <span>상승 <b class="rise">{fmt(view.up)}</b></span>
              <span>하락 <b class="fall">{fmt(down)}</b></span>
              <small>{kr?'표본 '+view.size+'종목':'S&P 500 표본'}</small>
            </button>
          </div>
          {#if kr}
            <div class="signal">
              <span class="signal-label">순매수</span>
              <div class="net-flow">
                <span>외국인 <b class={tone(view.foreign)}>{signed(view.foreign)}억</b></span>
                <span>기관 <b class={tone(institutions)}>{signed(institutions)}억</b></span>
              </div>
            </div>
          {/if}
          {#if !empty}
            <div class="signal">
              <button class="signal-label to-map" onclick={jumpToMap} aria-label="섹터맵으로 이동">섹터맵 <ArrowDown size={13}/></button>
              <div class="sector-moves">
                {#each sectorMoves as {label,group}}
                  {#if group}
                    <button title={label+' 업종'} onclick={()=>inspect(group.name)}>
                      {group.name} <b class={tone(group.change)}>{pct(group.change)}</b>
                    </button>
                  {/if}
                {/each}
                {#if sectorMoves.every(row=>!row.group)}<small>변동 없음</small>{/if}
              </div>
            </div>
          {/if}
        </div>
      </div>

      <div class="market-context" aria-label="글로벌 지표">
        <button onclick={()=>detail(indexItem(crossMarket,0),crossMarket)}>
          <span>{crossQuote.name}</span><b class={tone(crossQuote.change)}>{pct(crossQuote.change)}</b>
          <small>{kr?'미국 06:00 종가':'국내 '+crossMarket.time.slice(0,5)}</small>
        </button>
        {#each indicators.slice(0,2) as [name,value,change],i (name)}
          <button title={contextTime+' KST 기준'} onclick={()=>detail(globalItem(name,value,change,contextTime))}>
            <span>{name}</span>
            {#if i===0}<b>{value}원</b>{:else}<b class={tone(change)}>{pct(change)}</b>{/if}
          </button>
        {/each}
        <div class="sentiment" role="group" aria-label="시장 심리 · 합성 예시">
          {#each sentiment as metric (metric.label)}
            <button aria-haspopup="dialog" onclick={()=>openSentiment(metric)}>
              <span>{metric.label}</span><b>{sentimentValue(metric)}</b>
            </button>
          {/each}
        </div>
        <button class="context-link" onclick={()=>openMarket('글로벌 지표')}>글로벌 지표 <ChevronRight size={14}/></button>
      </div>
    </div>
  {/if}
</section>

<style>
  .offline{margin:12px 0;color:var(--sub)}
  .overview{min-width:0}
  .market-heading{margin:0 0 10px}
  .insight{gap:6px;line-height:1.3;font-size:clamp(19px,2.1cqi,25px);font-weight:750;letter-spacing:-.04em}
  .insight :global(svg){flex:none}
  .market-panel{border:1px solid #dce4ee;border-radius:12px;background:#fff}
  .market-body{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(280px,1fr);align-items:stretch}
  .indices{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:center}
  .indices.us{grid-template-columns:repeat(3,minmax(0,1fr))}
  .index{display:block;min-width:0;padding:16px clamp(12px,1.6cqi,22px)}
  .index+.index{border-inline-start:1px solid var(--rule)}
  .index:hover{background:#f7f9fc}
  .label{color:var(--slate);font-size:13px;font-weight:680}
  .numbers{display:flex;align-items:baseline;gap:2px 9px;flex-wrap:wrap;margin:3px 0 9px}
  .numbers strong{font-size:clamp(20px,2.35cqi,30px);line-height:1.2;letter-spacing:-.035em}
  .numbers b{font-size:14px}
  .index :global(svg){width:100%;height:clamp(42px,4.4cqi,58px)}
  .signals{display:grid;align-content:center;padding:12px clamp(12px,1.6cqi,22px);border-inline-start:1px solid var(--rule)}
  .signal{display:grid;grid-template-columns:56px minmax(0,1fr);align-items:baseline;gap:5px;min-height:36px;padding:2px 0;font-size:13px}
  .signal-label{font-weight:680;color:var(--slate)}
  .signal button,.sector-moves,.net-flow{display:flex;align-items:baseline;gap:2px 12px;flex-wrap:wrap;min-width:0}
  .signal button{min-height:29px}
  .signal .to-map{align-items:center;gap:2px;flex-wrap:nowrap;white-space:nowrap;color:#305e9c}
  .to-map:hover{text-decoration:underline}
  .signal button span,.sector-moves button,.net-flow span{white-space:nowrap}
  .market-context{--context-gap:clamp(9px,1.5cqi,20px);display:flex;align-items:center;gap:2px var(--context-gap);flex-wrap:wrap;
    padding:7px clamp(12px,1.6cqi,22px);border-top:1px solid var(--rule);background:#f6f8fb;border-radius:0 0 11px 11px}
  .market-context button{gap:4px 8px;flex-wrap:wrap;min-height:32px;font-size:13px}
  .market-context small{font-size:11px}
  .context-link{margin-inline-start:auto;color:var(--sub);font-weight:650}
  .sentiment{display:flex;align-items:baseline;gap:clamp(6px,1.1cqi,14px);margin:0;
    max-width:100%;font-size:13px;overflow-x:auto}
  .market-context .sentiment button{flex:none;flex-wrap:nowrap;gap:5px;white-space:nowrap;font-size:inherit}
  .market-context .sentiment button+button{border-inline-start:1px solid var(--rule);padding-inline-start:clamp(6px,1.2cqi,16px)}
  .sentiment button span{color:var(--sub);text-decoration:underline dotted;text-underline-offset:3px}
  .sentiment button:hover span,.sentiment button:focus-visible span{color:var(--blue)}
  .sentiment button:focus-visible{outline-offset:-2px}
  .sentiment b{font-weight:720;font-variant-numeric:tabular-nums}
  @container (min-width:1000px){
    .sentiment{border-inline-start:1px solid var(--rule);padding-inline-start:var(--context-gap)}
  }
  @container (max-width:740px){
    .market-body{grid-template-columns:1fr}
    .signals{border-inline-start:0;border-top:1px solid var(--rule);padding-top:8px;padding-bottom:7px}
    .sentiment{order:1;flex-basis:100%;padding-block:4px}
  }
  @container (max-width:440px){
    .insight{font-size:21px}
    .market-heading{margin-bottom:10px}
    .us .index{padding-inline:8px}
    .us .numbers strong{font-size:16px}
    .us .numbers b{font-size:12px}
    .market-context button{font-size:12px;min-height:30px}
    .context-link{margin-inline-start:0}
    .sentiment{font-size:11px}
    .market-context .sentiment button{gap:3px}
  }
  @container (max-width:340px){
    .market-context{padding-inline:7px}
    .sentiment{gap:4px}
    .market-context .sentiment button+button{padding-inline-start:4px}
  }
</style>
