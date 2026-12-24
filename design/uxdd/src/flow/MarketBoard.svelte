<script lang="ts">
  import { RefreshCw, Star, ChevronRight, X, EyeOff, Eye } from '@lucide/svelte';
  import { desk, type Navigate } from './desk.svelte';
  import { tape } from './tape.svelte';
  import { macro, snapshot, sectors, fmt, signed, pct, tone, focusNews, usNews, newsKind, sentimentValue, type Member, type Sector, type Region, type SentimentMetric } from './market';
  import HomeSources from './HomeSources.svelte';
  import MarketLine from './MarketLine.svelte';
  import PersonalHome from './PersonalHome.svelte';
  import HomeChanges from './HomeChanges.svelte';
  import HomeBalance from './HomeBalance.svelte';
  import { personal } from './personal.svelte';
  import HomePanels from './HomePanels.svelte';
  import ItemActions from './ItemActions.svelte';
  import { indexItem, stockItem, groupItem, globalItem, newsItem, sentimentItem, type Item } from './today';
  import { stamp } from './market';
  import './market.css';

  let {go,openStock,ask,empty,failed:loadFailed,retry,pending}:{
    pending:string[];go:Navigate;openStock:(s:string)=>void;ask:(s:string)=>void;empty:boolean;failed:boolean;retry:()=>void
  }=$props();
  const failed=$derived(loadFailed||personal.savedOnly);
  const view=$derived(tape.current);
  const kr=$derived(view.region==='kr');
  const domestic=$derived(kr?view:snapshot(tape.tick,'kr'));
  const unit=$derived(kr?'억 원':'백만 달러');
  const news=$derived(kr?focusNews:usNews);
  const mentions=(name:string)=>news.filter(row=>row[4]===name&&!row[5]).length;
  const volume=(s:Sector)=>news.filter(row=>row[1]===s.name&&!row[5]).length;
  const us=sectors(0,'us');
  const world=$derived({kr:kr?view.groups:sectors(tape.tick,'kr'),us});
  const pairs=[['반도체','반도체'],['전력','전력기기'],['금융','금융'],['플랫폼','인터넷']];
  function across(r:Region,g:Sector){
    if(tape.region!==r){
      const other=snapshot(tape.tick,r);
      detail(groupItem(other,g),other);
      return;
    }
    inspect(g.name);
  }
  const issueRank=$derived(view.groups.filter(s=>volume(s)>0)
    .sort((a,b)=>volume(b)-volume(a)||b.turnover-a.turnover));
  const linked=$derived(pairs.flatMap(([left,right])=>{
    const usGroup=world.us.find(g=>g.name===left);
    const krGroup=world.kr.find(g=>g.name===right);
    return usGroup&&krGroup?[{us:usGroup,kr:krGroup}]:[];
  }));
  const comparisonRegions=['kr','us'] as const;
  const ranking=$derived(kr?['거래대금','외국인','기관','상승률','하락률']:['거래대금','상승률','하락률']);
  let sort=$state('거래대금');
  const ranked=$derived.by(()=>{
    const metric=(m:Member)=>sort==='외국인'?m.foreign:sort==='기관'?m.inst:sort==='상승률'?m.change:sort==='하락률'?-m.change:m.turnover;
    return view.members.filter(m=>tape.tab!=='관심'||desk.following.includes(m.name))
      .sort((a,b)=>metric(b)-metric(a));
  });
  let sources:HomeSources;
  let expanded:HTMLDialogElement;
  const origin=$derived(tape.tab==='뉴스·테마'?'뉴스·공시':tape.tab==='업종 지도'?'수급·업종':
    tape.tab==='글로벌 지표'?'해외 지표':'지수·종목');
  function changeRegion(r:Region){
    tape.region=r;
  }
  function openMarket(tab:string){
    if(tab==='ETF 자금'){sources.open(tab);return}
    tape.tab=tab;
    sort='거래대금';
    expanded.showModal();
    expanded.scrollTop=0;
  }
  let dialog:HTMLDialogElement;
  let special=$state.raw<Item>();
  let selectedSentiment=$state.raw<SentimentMetric>();
  const sentimentDays=['4일 전','3일 전','2일 전','전일','최근'];
  let reference=$state.raw<typeof view>();
  let selection=$state(0);
  function detail(item:Item,sourceView?:typeof view){
    inspect('');
    special=item;
    reference=sourceView;
  }
  function openSentiment(metric:SentimentMetric){
    detail(sentimentItem(view,metric),view);
    selectedSentiment=metric;
  }
  let selected=$state('');
  let ticker=$state('');
  let story=$state.raw<string[]>();
  let index=$state(-1);
  const group=$derived(view.groups.find(x=>x.name===selected));
  const member=$derived(view.members.find(m=>m.name===ticker));
  const entry=$derived(special??(story?newsItem(story):member?stockItem(view,member):group?groupItem(view,group):index>=0?indexItem(view,index):undefined));
  function inspect(sector:string,stock='',item?:string[],quote=-1){
    special=undefined;selectedSentiment=undefined;reference=undefined;selection++;
    selected=sector;ticker=stock;story=item;index=quote;
    dialog.showModal();
    dialog.scrollTop=0;
  }
  function follow(name:string){
    desk.following=desk.following.includes(name)?desk.following.filter(n=>n!==name):[...desk.following,name];
  }
</script>

{#snippet flow(q:typeof view.quotes[number])}
  <div class="mk-width">
    <span class="rise">상승 {fmt(q.up)}</span><span>보합 {fmt(q.flat)}</span><span class="fall">하락 {fmt(q.down)}</span>
  </div>
  <div class="mk-breadth"><span style:width={100*q.up/q.count+'%'}></span><span style:width={100*q.down/q.count+'%'}></span></div>
  {#if kr}
    <div class="mk-flows">
      {#each ['외국인','기관','↳ 연기금','개인'] as label,i}
        <div><small>{label}</small><strong class={tone(q.flows[i])}>{signed(q.flows[i])}</strong></div>
      {/each}
    </div>
  {:else}
    <div class="mk-width"><span>5일 <b class={tone(q.week)}>{pct(q.week)}</b></span><span>20일 <b class={tone(q.month)}>{pct(q.month)}</b></span></div>
  {/if}
{/snippet}

{#snippet tickers(list:Member[],compact=false)}
  <div class="mk-table">
    <div class="mk-trow mk-h" class:compact><span>종목</span><span>현재가</span><span>등락률</span>
      <span>거래대금</span>{#if kr}<span>외국인</span><span>기관</span>{/if}
    </div>
    {#each list as m}
      <button class="mk-trow" class:compact onclick={()=>inspect(m.sector,m.name)}>
        <span>{m.name}{#if !compact}<small>{m.sector}</small>{/if}</span>
        <span>{kr?'':'$'}{fmt(m.price,kr?0:2)}</span>
        <span class={tone(m.change)}>{pct(m.change)}</span>
        <span>{fmt(m.turnover)}</span>
        {#if kr}<span class={tone(m.foreign)}>{signed(m.foreign)}</span><span class={tone(m.inst)}>{signed(m.inst)}</span>{/if}
      </button>
    {:else}
      <p class="mk-hint">해당하는 {kr?'국내':'미국'} 종목이 없습니다.</p>
    {/each}
  </div>
{/snippet}

<div class="mk home" class:kr>
  <div class="mk-title">
    <h1>12월 15일{' '}<span>화요일</span></h1>
    <div class="mk-options">{#each ['국내','미국'] as label,i}
      <button aria-pressed={i===0?kr:!kr} onclick={()=>changeRegion(i===0?'kr':'us')}>{label}</button>
    {/each}</div>
    <div class="mk-clock">
      <button class="source-pill" onclick={()=>sources.open('지수·종목',true)} title="자료 출처 및 자동 갱신 설정">
        <span class:running={tape.auto&&!failed}></span>
        {personal.savedOnly?'저장 자료만':failed?'시세 미수신':(kr?view.time:'06:00 종가')+' KST · 합성 출처'}
        <ChevronRight size={13}/>
      </button>
      <button class="refresh-btn" aria-label="지금 갱신" title="지금 갱신" onclick={()=>tape.advance()} disabled={failed}><RefreshCw size={13}/></button>
    </div>
    <button class="minor conceal" aria-pressed={personal.hidden} title={personal.hidden?'개인정보 표시':'개인정보 가리기'}
      aria-label={personal.hidden?'개인정보 표시':'개인정보 가리기'} onclick={()=>personal.toggle()}>
      {#if personal.hidden}<Eye size={14}/><span>금액 숨김</span>{:else}<EyeOff size={14}/><span>가리기</span>{/if}
    </button>
    <button class="minor" disabled={failed} onclick={()=>{tape.prepare(desk.method);go('make-brief')}}>브리핑 만들기</button>
    <button class="btn" onclick={()=>ask('시장')} disabled={failed}>AI에 묻기</button>
  </div>

  <PersonalHome {inspect} {detail} {empty} {failed} {retry} {openMarket} {openSentiment}/>
  <HomePanels {go} {comparison} {inspect} {openMarket} {empty} {failed}>
    <HomeBalance showBasis={()=>sources.open('내 계좌')} {go} {pending}/>
    <HomeChanges {go} {ask} {openStock} market={domestic} quotesAvailable={!empty&&!failed}/>
  </HomePanels>

  <HomeSources bind:this={sources} {empty} {failed}/>
  <dialog class="expanded-market" aria-label={tape.tab+' 확대'} bind:this={expanded}>
    <div class="mk-heading">
      <h2>{tape.tab} · {kr?'국내':'미국'}</h2>
      <button class="blue" onclick={()=>sources.open(origin)}>자료 출처</button>
      <button aria-label="확대 닫기" onclick={()=>expanded.close()}><X size={19}/></button>
    </div>
    <p class="mk-hint">합성 자료 · {tape.tab==='글로벌 지표'?stamp(tape.tick)+' KST 확인':view.time+' KST · '+(kr?'국내 표본':'미국 정규장 종가')+' · '+unit+(kr?' · 수급은 예시':'')}</p>
    {#if tape.tab==='업종 지도'}
      <div class="mk-heading"><h2>업종별 흐름</h2><small>전일 종가 대비 · 거래대금{kr?'과 순매수':''} {unit}</small></div>
      <div class="mk-table">
        <div class="mk-trow mk-h"><span>업종</span><span>연속 등락</span><span>등락률</span><span>거래대금</span>{#if kr}<span>외국인</span><span>기관</span>{/if}</div>
        {#each view.leaders as s}
          <button class="mk-trow" onclick={()=>inspect(s.name)}>
            <span>{s.name}</span><span>{s.streak}일 {s.change>0?'상승':'하락'}</span>
            <span class={tone(s.change)}>{pct(s.change)}</span><span>{fmt(s.turnover)}</span>
            {#if kr}<span class={tone(s.foreign)}>{signed(s.foreign)}</span><span class={tone(s.inst)}>{signed(s.inst)}</span>{/if}
          </button>
        {/each}
      </div>
    {:else if tape.tab==='뉴스·테마'}
      <div class="mk-pair">
          <section>
            <div class="mk-heading"><h2>주요 뉴스</h2><small>한국 시각 · {news.length}건</small></div>
            {#each news as item}
              <button class="mk-news" onclick={()=>inspect(item[1],item[4],item)}>
                <time>{item[0]}</time><b>{item[1]}</b><span>{item[2]}</span>
              </button>
            {/each}
            {#if !kr}
              <div class="mk-heading"><h2>미국 대형 기술주</h2></div>
              <div class="mk-big">{#each view.members.filter(m=>['엔비디아','마이크로소프트','메타','테슬라','알파벳','아마존'].includes(m.name)) as m}
                <button onclick={()=>inspect(m.sector,m.name)}>{m.name} <b class={tone(m.change)}>{pct(m.change)}</b></button>
              {/each}</div>
            {/if}
          </section>
          {@render issues()}
      </div>
    {/if}
    {#if tape.tab==='종목 순위'||tape.tab==='관심'}
      <div class="mk-heading"><h2>{empty?0:ranked.length}개 종목 표본</h2><small>가격 {kr?'원':'달러'} · 거래대금·순매수 {unit}</small></div>
      {@render sortOptions()}
      {@render tickers(empty?[]:ranked)}
      {#if tape.tab==='관심'}<button class="minor" onclick={()=>go('watch')}>리서치에서 관심 목록 관리 ›</button>{/if}
    {/if}
    {#if tape.tab==='글로벌 지표'}
      <div class="mk-heading"><h2>선물·환율·금리·원자재</h2><small>전일 대비 · {macro(tape.tick).length}개 지표</small></div>
      <div class="mk-screen">
        {#each macro(tape.tick) as [label,value,delta]}
          <button onclick={()=>detail(globalItem(label,value,delta,stamp(tape.tick)))}><small>{label}</small><b>{value} <span class={tone(delta)}>{label==='미 10년물'?signed(delta,2)+'%p':pct(delta)}</span></b></button>
        {/each}
      </div>

      <div class="mk-overseas">
        <div class="mk-heading"><h2>미국과 국내 업종 비교</h2>
          <small>미국 06:00 종가 · 국내 {stamp(tape.tick)} · 각 시장 전일 대비</small>
        </div>
        <div class="mk-cross">
          {#each linked as pair}
            <div>
              {#each ['us','kr'] as r,i}
                {@const region=r==='kr'?'kr':'us'}
                {@const g=pair[region]}
                <button onclick={()=>across(region,g)}><span><small>{i?'국내':'미국'}</small>{g.name}</span><b class={tone(g.change)}>{pct(g.change)} ›</b></button>
              {/each}
            </div>
          {/each}
        </div>
      </div>
    {/if}
  </dialog>
  <dialog bind:this={dialog} aria-label="시황 상세" class="mk-detail">
    <div class="mk-heading">
      <h2>{special?.kind??view.quotes[index]?.name??(story?group?.name:member?.name??group?.name)} · {special?special.location.split(' · ')[1]:story?story[0]:view.time}</h2>
      <button aria-label="닫기" onclick={()=>dialog.close()}><X size={20}/></button>
    </div>
    {#if !selectedSentiment}
      <button class="source-hint" onclick={()=>sources.open(story?'뉴스·공시':special?.kind==='시장 폭'?'시장 폭':special?.kind==='글로벌 지표'?'해외 지표':group&&!member?'수급·업종':'지수·종목')}>
        {story?'합성 '+newsKind(story):'합성 자료'} · 출처와 기준 <ChevronRight size={13}/>
      </button>
    {/if}
    {#if selectedSentiment}
      {@const metric=selectedSentiment}
      <h3>{metric.label}</h3>
      <div class="sentiment-reading">
        <strong>{sentimentValue(metric)} <small>{metric.unit}</small></strong>
        <span>전일 대비 {signed(metric.path[4]-metric.path[3],metric.decimals)} {metric.unit}</span>
      </div>
      <section class="sentiment-history" aria-label="최근 5거래일 합성 값">
        <h4>최근 5거래일 · 합성 예시</h4>
        <MarketLine path={metric.path} color="#416eaa"/>
        <dl>
          {#each metric.path as value,i}
            <div><dt>{sentimentDays[i]}</dt><dd>{sentimentValue(metric,value)}</dd></div>
          {/each}
        </dl>
      </section>
      <h4>산출 기준</h4>
      <p>{metric.basis}</p>
    {:else if special}
      <h3>{special.title}</h3><p>{special.text}</p>
    {:else if index>=0}
      {@const q=view.quotes[index]}
      <h2>{fmt(q.point,2)}　<span class={tone(q.change)}>{pct(q.change)}</span></h2>
      <MarketLine path={q.path} large/>
      <div class="mk-width"><span>전일 종가 {fmt(q.path[0],2)}</span><span>5일 {pct(q.week)}</span><span>20일 {pct(q.month)}</span></div>
      {#if kr}<small>거래대금 {fmt(q.turnover/10000,2)}조 원 · 표본 {q.count}종목</small>{/if}
      {@render flow(q)}
      {#if kr}<small>순매수 · 억 원 / 연기금은 기관에 포함</small>{/if}
    {:else if group}
      {#if story}<h3>{story[0]} · {story[2]}</h3><p>{story[3]}</p>{/if}
      {#if entry&&!personal.hidden}
        {#key selection}<ItemActions {go} {view} item={entry}/>{/key}
      {/if}
      <div class="mk-width">
        <span>{group.name} <b class={tone(group.change)}>{pct(group.change)}</b></span>
        <span>5거래일 전 대비 {pct(group.week)}</span><span>20거래일 전 대비 {pct(group.month)}</span>
      </div>
      <p>{group.name} 업종 거래대금 {fmt(group.turnover)}{unit}{kr?' · 외국인 '+signed(group.foreign)+'억 · 기관 '+signed(group.inst)+'억':''}</p>
      {#if member}
        <div class="mk-selection">
          <div class="mk-heading"><h2>{member.name} <span class={tone(member.change)}>{pct(member.change)}</span></h2>
            {#if !personal.hidden}<button onclick={()=>follow(member!.name)}><Star size={16} fill={desk.following.includes(member.name)?'currentColor':'none'}/>{desk.following.includes(member.name)?'관심 해제':'관심에 추가'}</button>{/if}</div>
          {#if kr}
            <p>종목 순매수 · 외국인 {signed(member.foreign)}억 · 기관 {signed(member.inst)}억 · 합산 <b class={tone(member.foreign+member.inst)}>{signed(member.foreign+member.inst)}억 원</b></p>
          {:else}
            <p>종목 거래대금 {fmt(member.turnover)}백만 달러</p>
          {/if}
          <p>{kr?fmt(member.price)+'원':'$'+fmt(member.price,2)} · {member.streak}일 연속 {member.change>0?'상승':'하락'} · 목록 내 기사 {mentions(member.name)}건</p>
          <div class="buttons"><button class="minor" onclick={()=>openStock(member!.name)}>종목 모아보기</button>
            <button class="minor" onclick={()=>ask(member!.name)}>종목 상담</button>
          </div>
        </div>
      {/if}
      {#each news.filter(row=>row[1]===selected&&row!==story) as row}
        <button class="mk-news" onclick={()=>inspect(row[1],row[4],row)}><time>{row[0]}</time><b>{newsKind(row)}</b><span>{row[2]}</span></button>
      {/each}
      <div class="mk-heading"><h3>관련 종목</h3><small>{unit}</small></div>
      {@render tickers(empty?[]:group.stocks)}
    {/if}
    {#if entry&&!group&&!personal.hidden}
      {#key selection}<ItemActions {go} view={reference??view} item={entry}/>{/key}
    {/if}
  </dialog>
</div>

{#snippet sortOptions()}
  <div class="mk-options">
    {#each ranking as label}<button aria-pressed={sort===label} onclick={()=>sort=label}>{label}</button>{/each}
    <small>60일 신고가 · 가격 이력 부족</small>
  </div>
{/snippet}

{#snippet comparison()}
  <section class="comparison" aria-labelledby="home-sector-compare">
    <div class="comparison-heading">
      <h2 id="home-sector-compare">국내·미국 업종 비교</h2>
      <button onclick={()=>openMarket('글로벌 지표')}>글로벌 지표 <ChevronRight size={14}/></button>
    </div>
    {#if linked.length}
      <table class="sector-compare" aria-describedby="home-sector-compare-basis">
        <thead>
          <tr>
            <th scope="col">업종</th>
            <th scope="col">국내 <small>{stamp(tape.tick).slice(0,5)} 관측</small></th>
            <th scope="col">미국 <small>06:00 종가</small></th>
          </tr>
        </thead>
        <tbody>
          {#each linked as pair (pair.kr.name)}
            <tr>
              <th scope="row">
                {pair.kr.name===pair.us.name?pair.kr.name:pair.kr.name+' / '+pair.us.name}
                {#if pair.kr.change*pair.us.change<0}<small class="split">엇갈림</small>{/if}
              </th>
              {#each comparisonRegions as region}
                {@const sector=pair[region]}
                <td>
                  <button class={tone(sector.change)} onclick={()=>across(region,sector)}
                    aria-label={(region==='kr'?'국내 ':'미국 ')+sector.name+' '+pct(sector.change)+' 상세'}>
                    {pct(sector.change)}
                  </button>
                </td>
              {/each}
            </tr>
          {/each}
        </tbody>
      </table>
      <p class="comparison-basis" id="home-sector-compare-basis">각 시장 전일 종가 대비 · 시각은 KST</p>
    {:else}
      <p class="comparison-basis">두 시장을 비교할 수 있는 업종 자료가 없어요.</p>
    {/if}
  </section>
{/snippet}

{#snippet issues()}
  <section>
    <div class="mk-heading"><h2>기사 수와 거래대금</h2><small>목록 내 기사 · 공시 제외</small></div>
    {@render issueRows()}
  </section>
{/snippet}

{#snippet issueRows()}
  <div class="mk-issue mk-h"><span>업종</span><span>기사 수</span><span>거래대금</span>{#if kr}<span>외국인+기관</span>{/if}<span>등락률</span></div>
  {#each issueRank as s}
    <button class="mk-issue" onclick={()=>inspect(s.name)}><span>{s.name}</span><span>{volume(s)}건</span><span>{fmt(s.turnover)}</span>
      {#if kr}<span class={tone(s.foreign+s.inst)}>{signed(s.foreign+s.inst)}</span>{/if}<span class={tone(s.change)}>{pct(s.change)}</span>
    </button>
  {:else}
    <p class="mk-hint">기사와 연결된 업종이 없습니다.</p>
  {/each}
{/snippet}

<style>
  .comparison{min-width:0;container-type:inline-size}
  .comparison-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:32px;margin-bottom:11px}
  .comparison-heading button{gap:2px;min-height:32px;flex:none;color:#305e9c;font-size:12px}
  .sector-compare{width:100%;table-layout:fixed;border-collapse:collapse;text-align:right}
  .sector-compare thead{background:#f5f7fa}
  .sector-compare th,.sector-compare td{border-bottom:1px solid var(--rule)}
  .sector-compare th{padding:8px 10px;font-size:13px;font-weight:680}
  .sector-compare th:first-child{width:44%;text-align:left}
  .sector-compare th small{display:block;margin-top:2px;font-weight:500;white-space:nowrap}
  .sector-compare td{padding:0}
  .sector-compare td button{width:100%;min-height:46px;justify-content:flex-end;padding:6px 10px;font-weight:720;
    font-variant-numeric:tabular-nums;outline-offset:-3px}
  .sector-compare td button:hover{background:#f6f8fb}
  .sector-compare th .split{display:inline-block;margin:0 0 0 4px;padding:1px 5px;border-radius:4px;
    background:#edf2f9;color:#526887;font-size:11px;vertical-align:middle}
  .comparison-basis{margin:8px 0 0;color:var(--sub);font-size:12px}
  @container (max-width:370px){
    .sector-compare th,.sector-compare td button{padding-inline:7px;font-size:12px}
    .sector-compare th small{font-size:11px}
    .sector-compare th .split{margin-left:3px}
  }
  .expanded-market{width:min(1040px,96vw);max-height:89vh;padding:20px;overflow:auto;container-type:inline-size}
  .expanded-market>.mk-heading{gap:12px}
  .expanded-market>.mk-heading h2{margin-right:auto}
  .expanded-market>.mk-heading button.blue,.source-hint{color:#305e9c;font-size:13px}
  .source-hint{margin-bottom:10px}
  .sentiment-reading{display:flex;align-items:baseline;gap:4px 12px;flex-wrap:wrap;margin:6px 0 15px}
  .sentiment-reading strong{font-size:26px}
  .sentiment-reading span,.sentiment-history dt{font-size:12px;color:var(--sub)}
  .sentiment-history{margin-bottom:15px;padding:12px;background:#f5f8fc;border-radius:8px}
  .sentiment-history h4{margin-bottom:8px;font-size:13px}
  .sentiment-history :global(svg){width:80%;margin-inline:auto}
  .sentiment-history dl{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:4px;margin:8px 0 0;text-align:center}
  .sentiment-history dd{margin:2px 0 0;font-weight:700;font-variant-numeric:tabular-nums}
  .expanded-market>.mk-hint{font-size:12px;color:var(--sub);margin:7px 0 14px}
  @media (max-width:620px){.expanded-market{padding:12px}}
</style>
