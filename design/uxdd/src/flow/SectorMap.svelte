<!-- Adapted from QUILT Overview Lab's hts-sector-map and hts-strength. -->
<script lang="ts">
  import { ArrowLeft, ChevronRight, Maximize2, X } from '@lucide/svelte';
  import { tick } from 'svelte';
  import { prefersReducedMotion } from 'svelte/motion';
  import StockFlowRanking from './StockFlowRanking.svelte';
  import { treemap } from './hts-treemap';
  import { fmt, pct, signed, tone, type Snapshot } from './market';

  let {view, inspect, openMarket}:{
    view:Snapshot;inspect:(sector:string,stock?:string)=>void;openMarket:(name:string)=>void
  }=$props();
  const kr=$derived(view.region==='kr');
  const unit=$derived(kr?'억 원':'백만 달러');
  let width=$state(700), height=$state(610);
  let industry=$state(''), preview=$state('');
  let highlight=$state<string>(), selected=$state<string>();
  let expanded=$state(false);
  let dialog=$state<HTMLDialogElement>(), enlarge=$state<HTMLButtonElement>();
  let canvas:HTMLDivElement;
  const tree=$derived(treemap(view.groups,industry,width||700,height||610));
  const visible=$derived(tree.sectors.flatMap(s=>s.hidden?[]:s.tiles));
  const hover=$derived(visible.find(t=>t.row.name===highlight));
  const pinned=$derived(visible.find(t=>t.row.name===selected));
  const emphasis=$derived(preview||hover?.row.sector||'');
  const active=$derived(hover??pinned??visible[0]);
  const current=$derived(active.row);
  const strongest=$derived(view.leaders.slice(0,5));
  const peak=$derived(Math.max(...strongest.map(row=>Math.abs(row.change)),0.01));

  function leave(){preview='';highlight=undefined}
  function previewSector(name:string){
    if(!industry) preview=name;
  }
  function pin(name:string){
    selected=selected===name?undefined:name;
    leave();
  }
  async function zoom(name:string){
    industry=name;
    selected=undefined;
    leave();
    await tick();
    const target=canvas.querySelector<HTMLButtonElement>('[data-sector]:not([inert]) [data-sector-title]');
    target?.focus({preventScroll:true});
    if(canvas.getBoundingClientRect().top<90){
      canvas.scrollIntoView({block:'start',behavior:prefersReducedMotion.current?'instant':'smooth'});
    }
  }
  async function expand(){
    leave();
    expanded=true;
    await tick();
    dialog?.showModal();
  }
  async function restore(){
    expanded=false;
    leave();
    await tick();
    enlarge?.focus({preventScroll:true});
  }
  // 한 번의 Tab으로 지도에 들어가고 방향키로 인접한 칸을 찾는다.
  function navigate(event: KeyboardEvent & { currentTarget: HTMLButtonElement }, index: string) {
      if (event.key === 'Escape') {
          highlight = undefined;
          selected = undefined;
          return;
      }
      if (!['ArrowDown', 'ArrowLeft', 'ArrowUp', 'ArrowRight', 'Home', 'End'].includes(event.key))
          return;
      event.preventDefault();
      const tile = visible.find((t) => t.row.name === index)!;
      const horizontal = event.key === 'ArrowLeft' || event.key === 'ArrowRight';
      const sign = event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? -1 : 1;
      const { x, y, width: w, height: h } = tile.box;
      let best = Infinity;
      let next = tile;
      for (const other of visible) {
          const b = other.box;
          const dx = b.x + b.width / 2 - x - w / 2,
              dy = b.y + b.height / 2 - y - h / 2;
          const forward = (horizontal ? dx : dy) * sign;
          const across = horizontal ? Math.abs(dy) : Math.abs(dx);
          const overlap = horizontal ? (h + b.height) / 2 : (w + b.width) / 2;
          const score = forward + across * 0.7 + (across >= overlap - 0.001 ? 200 : 0);
          if (forward > 0.001 && score < best) {
              best = score;
              next = other;
          }
      }
      if (event.key === 'Home') next = visible[0];
      if (event.key === 'End') next = visible[visible.length - 1];
      event.currentTarget
          .closest('[data-treemap]')
          ?.querySelector<HTMLButtonElement>('[data-symbol="' + next.row.name + '"]')
          ?.focus();
  }
</script>

<section aria-label="섹터맵" class="quilt-sector">
  {#if expanded}
    <dialog aria-label="섹터맵 크게 보기" bind:this={dialog} onclose={restore}>
      {@render board()}
    </dialog>
  {:else}
    {@render board()}
  {/if}
</section>

{#snippet board()}
  <div class="heatboard" class:expanded>
    <div class="map-heading">
      <h2 id="home-sector-map" tabindex="-1">섹터맵</h2>
      <small>{visible.length}종목 · 면적은 가상 시총 · 색은 전일 대비</small>
      <small class="stamp">합성 · {view.time} KST</small>
      <span class="scale" aria-label="등락률 색상 범위">−4% <b></b> +4%</span>
      {#if expanded}
        <button class="icon" aria-label="크게 보기 닫기" onclick={()=>dialog?.close()}><X size={18}/></button>
      {:else}
        <button class="icon" aria-label="섹터맵 크게 보기" bind:this={enlarge} onclick={expand}><Maximize2 size={17}/></button>
      {/if}
    </div>
    {#if industry}
      <div class="zoom-tools">
        <button onclick={()=>zoom('')}><ArrowLeft size={15}/>전체 업종 보기</button>
        <button onclick={()=>inspect(industry)}>{industry} 뉴스와 구성 종목 <ChevronRight size={14}/></button>
      </div>
    {/if}
    <div class="heat-layout">
      <div class="heat-main">
        <div class="canvas" data-treemap bind:this={canvas} bind:clientWidth={width} bind:clientHeight={height}>
          {#each tree.sectors as sector (sector.name)}
            {@const {frame}=sector}
            <div role="group" aria-label={sector.name+' 업종'} class="sector" data-sector={sector.name}
              style:left={frame.x+'px'} style:top={frame.y+'px'} style:width={frame.width+'px'}
              style:height={frame.height+'px'} style:--head={tree.header+'px'}
              class:spotlit={emphasis===sector.name} class:muted={!!emphasis&&emphasis!==sector.name}
              class:hidden-sector={sector.hidden} inert={sector.hidden}>
              <button class="sector-label" data-sector-title
                aria-label={sector.name+(industry?' 축소':' 확대')+' '+pct(sector.rate)}
                onpointerenter={e=>{if(e.pointerType!=='touch') preview=sector.name}}
                onpointerleave={()=>preview=''} onblur={()=>preview=''}
                onclick={()=>zoom(industry?'':sector.name)}>
                {#if industry}<ArrowLeft size={14}/>{/if}
                <span>{sector.name}</span>
                {#if !industry}<ChevronRight size={13}/>{/if}
                <b class={sector.rate>0?'up':sector.rate<0?'down':''}>{pct(sector.rate)}</b>
              </button>
              <div class="stocks" data-sector-body>
                {#each sector.tiles as tile (tile.row.name)}
                  {@const {row,local}=tile}
                  <button class="tile" class:up={row.change>0} class:down={row.change<0}
                    class:focused={hover?hover===tile:pinned===tile}
                    style:left={local.x+'%'} style:top={local.y+'%'} style:width={local.width+'%'}
                    style:height={local.height+'%'} style:--heat={Math.min(1,Math.abs(row.change)/4)}
                    data-symbol={row.name}
                    aria-label={row.name+' · '+row.sector+' · '+pct(row.change)+' · 시가총액 '+fmt(row.marketCap)+unit}
                    aria-pressed={selected===row.name} tabindex={tile===(pinned??visible[0])?0:-1}
                    onpointerenter={e=>{if(e.pointerType!=='touch') highlight=row.name}} onpointerleave={leave}
                    onfocus={()=>highlight=row.name} onblur={leave}
                    onclick={()=>pin(row.name)} onkeydown={e=>navigate(e,row.name)}>
                    <span class="face">
                      <span class="name">{row.name}</span>
                      <span class="short">{row.name.slice(0,2)}</span>
                      <strong>{pct(row.change)}</strong>
                    </span>
                  </button>
                {/each}
              </div>
            </div>
          {/each}
          {#if hover}
            {@const box=hover.box}
            <div class="tip" aria-hidden="true" class:below={box.y<14}
              style:left={'clamp(81px,'+(box.x+box.width/2)+'%,100% - 81px)'}
              style:top={(box.y<14?Math.min(box.y+box.height,75):box.y)+'%'}>
              {current.name} · {pct(current.change)}
            </div>
          {/if}
        </div>
        <button class="stock-readout" onclick={()=>inspect(current.sector,current.name)}>
          <span><b>{current.name}</b> <b class={tone(current.change)}>{pct(current.change)}</b>
            <small>{kr?fmt(current.price)+'원':'$'+fmt(current.price,2)} · {current.sector}</small>
          </span>
          <span>시총 {fmt(current.marketCap)}{unit}
            <small>{industry?'업종 내':'전체 표본'} 비중 {(industry?active.sectorShare:active.share).toFixed(2)}%</small>
          </span>
          {#if kr}
            <span class="net">외국인 <b class={tone(current.foreign)}>{signed(current.foreign)}억</b>
              <small>기관 <b class={tone(current.inst)}>{signed(current.inst)}억</b></small>
            </span>
          {/if}
          <ChevronRight size={16}/>
        </button>
      </div>
      <div class="ranks" class:domestic={kr}>
        <section class="strength" aria-label="섹터 강도">
          <div class="rank-title">
            <h3>섹터 강도</h3>
            <button onclick={()=>openMarket('업종 지도')}>업종별 전체 수치 ›</button>
          </div>
          <div class="strength-row keys"><span>업종</span><span>전일 대비</span><span>거래대금({unit})</span></div>
          {#each strongest as row,i (row.name)}
            <button class="strength-row" class:linked={(industry||emphasis)===row.name}
              aria-expanded={industry===row.name}
              onpointerenter={e=>{if(e.pointerType!=='touch')previewSector(row.name)}} onpointerleave={leave}
              onfocus={()=>previewSector(row.name)} onblur={leave} onclick={()=>zoom(industry===row.name?'':row.name)}>
              <span><small>{i+1}</small>{row.name}</span>
              <span class="gauge">
                <i aria-hidden="true"><i style:width={100*Math.abs(row.change)/peak+'%'} class={tone(row.change)}></i></i>
                <b class={tone(row.change)}>{pct(row.change)}</b>
              </span>
              <span>{fmt(row.turnover)}</span>
            </button>
          {/each}
        </section>
        {#if kr}<StockFlowRanking members={view.members} region={view.region} {inspect}/>{/if}
        <StockFlowRanking members={view.members} region={view.region} byTurnover {inspect}/>
      </div>
    </div>
  </div>
{/snippet}
<style>
  .quilt-sector{min-width:0}
  .quilt-sector dialog{width:min(97vw,1650px);max-width:99vw;max-height:96dvh;overscroll-behavior:contain;padding:clamp(13px,2vw,28px);margin:auto}
  .heatboard{container-type:inline-size;--canvas-plain:#fff;--foreground:var(--ink);--background:#fff;--hot:#e68994;--cold:#90aede;--mid:#ebedf2;--overlay-shadow:0 2px 10px #1b385429}
  .heat-layout{--map-height:clamp(410px,46cqw,560px)}
  .expanded .heat-layout{--map-height:clamp(520px,calc(94dvh - 179px),940px)}
  .heat-main{min-width:0;container-type:inline-size}
  .map-heading,.scale,.rank-title,.zoom-tools,.stock-readout{display:flex;align-items:center}
  .map-heading{gap:14px;min-height:34px;margin-bottom:12px}
  .map-heading h2{font-size:19px;scroll-margin-top:calc(var(--top) + 18px)}
  .scale{margin-left:auto;gap:7px;font-size:12px;color:var(--sub)}
  .scale b{width:90px;height:8px;border-radius:6px;background:linear-gradient(90deg,var(--cold),var(--mid),var(--hot))}
  .icon{width:32px;height:32px;justify-content:center;color:var(--slate)}
  .icon:hover{background:var(--gray);border-radius:6px}
  .stock-readout{width:100%;gap:10px 20px;justify-content:space-between;padding:13px 3px 0;font-size:13px;min-height:65px}
  .stock-readout span:first-child{font-size:15px}
  .stock-readout small{display:block;margin-top:2px;font-weight:550}
  .stock-readout .net{font-size:12px}
  .zoom-tools,.rank-title{justify-content:space-between;gap:8px;flex-wrap:wrap}
  .zoom-tools{margin-bottom:10px}
  .zoom-tools button,.rank-title button{color:#305e9c;min-height:24px;font-size:13px}
  .ranks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:clamp(14px,2cqw,32px);margin-top:24px}
  .ranks.domestic{grid-template-columns:minmax(0,1fr) minmax(0,1.16fr) minmax(0,.96fr)}
  .strength{min-width:0;container-type:inline-size}
  .rank-title{margin-bottom:9px;min-height:26px}
  @container (max-width:920px){
    .ranks.domestic{grid-template-columns:repeat(2,minmax(0,1fr))}
    .domestic .strength{grid-column:1/-1}
  }
  @container (max-width:660px){
    .ranks,.ranks.domestic{grid-template-columns:minmax(0,1fr);gap:26px}
  }
  .rank-title h3{font-size:17px;letter-spacing:-.03em}
  .strength-row{display:grid;width:100%;grid-template-columns:1fr 1.7fr 1fr;gap:10px;align-items:center;min-height:44px;text-align:right;font-size:14px;font-weight:560;padding:4px;border-bottom:1px solid var(--rule)}
  .strength-row span:first-child{display:flex;gap:8px;align-items:center;text-align:left;font-weight:680}
  .strength-row small{width:13px;text-align:center;font-weight:500}
  .gauge{display:grid;grid-template-columns:1fr 62px;align-items:center;gap:5px}
  .gauge i{display:block;height:7px;border-radius:3px;background:var(--gray)}
  .gauge i i{background:currentColor;opacity:.72}
  .strength-row.keys{font-size:12px;min-height:30px;color:var(--sub);font-weight:500}
  .strength-row.keys span:first-child{font-weight:500}
  .strength-row.linked,.strength-row:hover{background:var(--gray)}
  @container (max-width:840px){
    .strength-row{font-size:13px;gap:5px;grid-template-columns:minmax(75px,1fr) 1.45fr minmax(87px,1fr)}
    .strength-row span:first-child{gap:4px}
    .stamp{display:none}
  }
  @container (max-width:645px){
    .map-heading{gap:8px}
    .map-heading h2{font-size:16px}
    .map-heading small{font-size:11px}
    .scale,.stock-readout .net{display:none}
    .icon{margin-left:auto}
    .stock-readout{font-size:12px;gap:8px}
    .stock-readout span:first-child{font-size:13px}
  }
  @container (max-width: 579px){.heat-layout .canvas{height:672px}}
  @container (max-width: 434px){.heat-layout .canvas{height:834px}}
  @container (max-width: 344px){
    .map-heading small{max-width:176px}
    .strength-row{font-size:12px;padding-inline:1px;grid-template-columns:minmax(68px,1fr) 1.2fr minmax(77px,1fr)}
    .gauge{grid-template-columns:1fr 51px}
    .rank-title h3{font-size:15px}
    .strength-row.keys,.stock-readout small{font-size:11px}
  }
  .canvas {
      position: relative;
      isolation: isolate;
      overflow: hidden;
      height: var(--map-height);
      background: var(--canvas-plain);
  }
  .sector {
      position: absolute;
      container-type: size;
      border-radius: 7px;
      overflow: hidden;
      --band: light-dark(#465362, #354453);
      background: var(--band);
  }
  .sector-label {
      width: 100%;
      height: var(--head);
      padding: 0 9px;
      color: #fff;
      gap: 2px;
      font-size: 13px;
      font-weight: 680;
      letter-spacing: -0.01em;
      white-space: nowrap;
      text-align: left;
  }
  .sector-label :global(svg) {
      opacity: 0.72;
      flex: none;
  }
  .sector-label b {
      margin-left: auto;
      font-size: 12px;
      font-weight: 620;
  }
  .sector-label b.up {
      color: #ffbec4;
  }
  .sector-label b.down {
      color: #b7d8ff;
  }
  .sector-label:hover :global(svg) {
      translate: 2px 0;
  }
  .sector-label:hover {
      background: #ffffff12;
  }
  @container (max-width:157px) {
      .sector-label {
          padding: 0 6px;
          font-size: 12px;
      }
      .sector-label b {
          font-size: 11px;
      }
  }
  @container (max-width:135px) {
      .sector-label :global(svg) {
          display: none;
      }
  }
  @container (max-width:121px) {
      .sector-label b {
          display: none;
      }
  }
  @container (max-width:96px) {
      .sector-label {
          padding: 0 4px;
          font-size: 11px;
      }
  }
  .stocks {
      position: absolute;
      inset: var(--head) 0 0;
      background: var(--canvas-plain);
  }
  .sector.spotlit {
      --band: light-dark(#243442, #56697e);
      box-shadow: 0 0 0 2px var(--band);
  }
  .hidden-sector {
      opacity: 0;
      pointer-events: none;
      visibility: hidden;
  }
  .sector:not(.hidden-sector) {
      z-index: 1;
  }
  .tile {
      justify-content: center;
      position: absolute;
      container-type: size;
      border-radius: 2px;
      overflow: hidden;
      --end: var(--mid);
      --tile-ink: var(--foreground);
      padding: 0;
      border: none;
      box-shadow: inset 0 0 0 0.5px var(--canvas-plain);
      background: color-mix(in srgb, var(--end) calc(7% + var(--heat) * 93%), var(--mid));
  }
  .tile.up {
      --end: var(--hot);
      --tile-ink: light-dark(#852139, #ffd6df);
  }
  .tile.down {
      --end: var(--cold);
      --tile-ink: light-dark(#143e7b, #d6ebff);
  }
  .tile.focused,
  .tile:focus-visible {
      z-index: 3;
      box-shadow: inset 0 0 0 2px var(--tile-ink);
  }
  .muted {
      opacity: 0.64;
  }
  .face {
      width: 100%;
      display: flex;
      align-items: center;
      justify-content: center;
      flex-direction: column;
      gap: 1px;
      font-size: clamp(11px, min(15cqw, 19cqh), 18px);
      line-height: 1.27;
      color: var(--foreground);
      font-weight: 670;
      letter-spacing: -0.035em;
      white-space: nowrap;
  }
  .face strong {
      font-size: 0.94em;
      font-weight: 600;
      letter-spacing: -0.012em;
      color: var(--tile-ink);
  }
  .short {
      display: none;
  }
  @container (max-width:76px){
    .face strong{display:none}
  }
  @container (max-width:68px) and (min-height:54px){
    .name{white-space:normal;word-break:break-all;text-wrap:balance;padding:0 1px}
  }
  @container (max-width:55px) and (max-height:53px){
    .name{display:none}
    .short{display:block}
  }
  @container (max-width:39px) or (max-height:31px){
    .face strong{display:none}
  }
  @container (max-width:25px) or (max-height:18px){
    .face{display:none}
  }
  .tip {
      position: absolute;
      pointer-events: none;
      z-index: 5;
      background: var(--foreground);
      color: var(--background);
      font-size: 12px;
      line-height: 1.5;
      font-weight: 620;
      border-radius: 9px;
      padding: 6px 10px;
      box-shadow: var(--overlay-shadow);
      transform: translate(-50%, calc(-100% - 6px));
      white-space: nowrap;
  }
  .tip.below {
      transform: translate(-50%, 6px);
  }

  .canvas{scroll-margin-top:106px}
  .name,.short{max-width:100%;overflow:hidden;text-overflow:ellipsis}
  .sector-label:focus-visible{outline-offset:-3px}
  .sector-label:hover{color:white}
  @media (prefers-reduced-motion:no-preference){
    .sector,.tile{transition:left .32s cubic-bezier(.22,1,.36,1),top .32s cubic-bezier(.22,1,.36,1),width .32s cubic-bezier(.22,1,.36,1),height .32s cubic-bezier(.22,1,.36,1),opacity .15s,background-color .25s}
    .hidden-sector{transition:opacity .12s,visibility 0s .12s}
  }
</style>
