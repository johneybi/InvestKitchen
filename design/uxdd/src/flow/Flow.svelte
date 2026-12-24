<script lang="ts">
  import { tick, onMount } from 'svelte';
  import { LayoutGrid, MessagesSquare, ChartNoAxesCombined, Wallet, BookOpen, Search,
    Settings2, ArrowUpRight, ArrowRight, ArrowLeft, ChevronRight, ChevronDown, Check, X, ListTree, RotateCcw,
    PanelRight, Files, CircleHelp, FileText, TriangleAlert, Menu } from '@lucide/svelte';
  import { documents as reports } from './evidence';
  import { ownerOf, selectedBook, stocks } from './portfolio';
  import { chatExamples, desk, liveLabel } from './desk.svelte';
  import AccountEditor from './AccountEditor.svelte';
  import Discussion from './Discussion.svelte';
  import SourceEditor from './SourceEditor.svelte';
  import { personal } from './personal.svelte';
  import MarketBoard from './MarketBoard.svelte';
  import { tape } from './tape.svelte';
  import { sectors, type Snapshot } from './market';
  import Reports from './Reports.svelte';
  import TradingDay from './TradingDay.svelte';
  import Conditions from './Conditions.svelte';
  import './session.css';
  import Portfolio from './Portfolio.svelte';
  import Company from './Company.svelte';
  const delivery = reports.find(item=>item.id==='delivery')!;
  import Mark from '../Mark.svelte';
  import { areas, day, journey, scenarios, spec, specs } from './content';
  import Sidebar from './Sidebar.svelte';
  import Knowledge from './Knowledge.svelte';
  import { guides, nav, starts } from './navigation';
  import Research from './Research.svelte';
  import { interests } from './topics';
  import './flow.css';

  const icons = [LayoutGrid, MessagesSquare, ChartNoAxesCombined, Wallet, BookOpen, Settings2];
  const marketNames=['kr','us'].flatMap(r=>sectors(0,r==='kr'?'kr':'us').flatMap(g=>g.stocks.map(m=>m.name)));
  const holdings = ['한빛전력','한결반도체'];
  let topics = $derived(desk.topics);
  let target = $state('');
  let tracked = $state<string[]>([]);
  let docSaved = $state(false);
  const entities = Array.from(new Set([...interests, '미래반도체', ...Object.keys(stocks),...marketNames]));
  let units = $derived(desk.units);
  let books = $derived(desk.books);
  let accountOwner = $state('');
  let incomingOwner = '';
  let entityReturn = $state({route:'today',label:'홈',area:0});
  const entityKey = (name:string) => 'entity-'+entities.indexOf(name);
  let linked = $derived(topics.filter(t => t.source === 'delivery'));
  const home = () => {
    const key=location.hash.slice(1);
    if(['','today','markets','open','mid','close'].includes(key))return 'today';
    if(key==='reports')return desk.ready&&!tape.reports.length?'mid':'reports';
    if(['make-brief','import'].includes(key))return key;
    if(key.startsWith('report-'))return tape.reports.some(b=>b.id===key)?key:'reports';
    if(key.startsWith('quote-'))return tape.contexts[key]?key:'today';
    if(/^brief-(open|mid|close|next)$/.test(key))return key.slice(6);
    const r=key;
    if(['next','register','capture'].includes(r))return r;
    if(r.startsWith('conversation-'))return desk.threads.some(t=>t.id===r)?r:'new';
    if(r.startsWith('record-'))return desk.findSource(r)?r:'materials';
    if(r.startsWith('edit-'))return desk.personal.some(b=>'edit-'+b.id===r)?r:'account';
    if(desk.blank){
      if(['update','history','pension','plan','compare','chat-update'].includes(r)||r.startsWith('owner-'))return 'account';
      if(['thesis','evidence'].includes(r))return 'research';
      if(!desk.mentors && (r.startsWith('doc-')||r==='chat-source'))return 'capture';
      if(['topic-breadth','topic-delivery','topic-cycle','topic-memory'].includes(r))return 'research';
    }
    if (r==='samsung') return entityKey('삼성전자');
    if (r==='compare' || ownerOf(r,books)) return r;
    if (r==='research' || Object.hasOwn(guides,r)) return r;
    if (entities.some((_,i)=>r==='entity-'+i) || reports.some(d=>r==='doc-'+d.id)) return r;
    if (r.startsWith('topic-')) return topics.some(t => t.id === r) ? r : 'research';
    return specs.some(f=>f.route === r && r !== 'search') ? r || 'today' : 'today';
  };
  let route = $state(home());
  const isBriefing = () => location.hash.startsWith('#brief-')||location.hash==='#reports';
  let briefing=$state(isBriefing());
  let isTopic = $derived(route === 'research' || route.startsWith('topic-'));
  let isEntity = $derived(route.startsWith('entity-'));
  let thread=$derived(desk.threads.find(t=>t.id===route||t.sample===route));
  let editor=$derived(route==='register'||route.startsWith('edit-'));
  let record=$derived(desk.findSource(route));
  let reportPage=$derived(['reports','make-brief'].includes(route)||route.startsWith('report-')||route.startsWith('quote-'));
  let focusId = $derived(reportPage||route==='import'||route==='open'?1 : route==='today'?2 : isTopic ? 0 : thread ? (thread.sample&&guides[thread.sample] || (desk.isMarket(thread)?25:5)) : editor ? 15 :
    route==='next'?1 : route==='capture'||record?19 : route.startsWith('plan-') ? 16 :
    (route==='compare' || route.startsWith('owner-') || route.startsWith('book-') || route.startsWith('trades-')) ? 14 : route.startsWith('doc-') ? 19 : route.startsWith('entity-') ? 27 :
    guides[route] ?? specs.find(f=>f.route === route)?.id ?? 2);
  let page = $derived(route==='today'||reportPage ? {
    ...spec(focusId),name:route==='today'?'홈':route.startsWith('quote-')?'대화 기준 시황':'브리핑',
    ask:route==='today'?'시장 방향, 내 잔고의 시점, 다시 확인할 근거를 한 화면에서 찾을 수 있나?':'시황에서 내 연구와 관련 지식을 찾아보고 오늘의 근거를 남길 수 있나?',
    after:route==='today'?'본인 계좌만 합산한다. 시세가 갱신돼도 저장 평가는 유지되고, 원문을 읽어도 마감 기준과 가설은 남는다.':'브리핑을 만들거나 대화를 시작할 때 기준 시각과 시장 수치를 고정한다.',
    verified:''
  } : isEntity ? {
    ...spec(27),name:'종목 모아보기',area:4,
    ask:'같은 기업의 시황, 연구, 보유와 출처를 한 곳에서 찾을 수 있나?',
    after:'개인 자료는 선택한 사람 범위에서만 열고, 발언과 가설은 각각 원래 기록으로 연결한다.',
    verified:''
  } : isTopic ? {
    area: 2, name: route === 'research' ? '연구 주제' : '주제 상세', code: 'IA',
    ask: '종목이나 가설을 정하지 않고도 질문 한 줄로 시작할 수 있나?',
    after: '주제에 가설과 쟁점을 필요할 때 연결한다. 원문은 지식에서 관리하고 해석은 질문마다 따로 남긴다.',
    verified: ''
  } : focusId === 14 && !['history','book-manual'].includes(route) ? {
    ...spec(14), name:route==='compare'?'사람별 비교':'자산 구성',
    ask:'누구의 어느 계좌를 합산한 비중인지 알 수 있나?',
    after:'한 사람의 계좌만 합산한다. 현금을 포함한 평가액을 기준으로 섹터와 종목 비중을 확인한다.',
    verified:''
  } : {...spec(focusId),name:route==='knowledge'?'최근 변화':route==='mentors'?'멘토':spec(focusId).name});
  let heading = $derived(thread?.title??thread?.turns[0]?.question??(thread?(desk.isMarket(thread)?'장세 분석':thread.subject+' 상담'):page.name));
  let mapId = $derived(isTopic ? 11 : focusId);
  let area = $derived(page.area);
  let showRail = $derived(!isEntity && (area === 1 || area === 3));
  let subCurrent = $derived(
    area === 0 ? (route === 'today' ? 'today' : (route === 'checks' || (!briefing && route === 'next')) ? 'checks' : 'reports') :
    area === 2 ? (route === 'watch' ? 'watch' : 'research') :
    area === 4 ? ((route === 'source' || route.startsWith('doc-')) ? 'materials' : route) :
    route
  );
  let AIcon=$derived(icons[area]);
  let phase: keyof typeof day = $derived(route === 'open' ? 'open' : route === 'close' ? 'close' : 'mid');
  let story = $derived(day[phase]);
  let notes = $state(false);
  let side = $state(false);
  let variant = $state('기본');
  let empty = $derived(variant==='종목 없음');
  let compare = $state(0);
  let thesisVersion = $state(2);
  let saved = $state(false);

  let chosen = $state([true, false]);
  let edits = $state([12,9]);
  let changed = $derived(holdings.map((_,i)=>i).filter(i=>chosen[i] && edits[i]!==units[i]));
  let checked = $derived(changed.length > 0 && changed.every(i=>Number.isInteger(edits[i]) && edits[i]>=0 && edits[i]<=999999));
  let receipts = $state<string[]>([]);
  let pending = $state<string[]>([]);
  let modal: HTMLDialogElement;
  let panel = $state('map');
  let info = $state(2);
  let note = $derived(spec(info));
  let find = $state('');
  let filtered = $derived(specs.filter(f=> (f.code+areas[f.area]+f.name+f.ask+f.work).toLowerCase().includes(find.toLowerCase().trim())));
  let match = $state('');
  let searchLinks = [
    ...entities.map((name,i)=>[name, '대상별 누적 기록', 'entity-'+i]),
    ...reports.filter(d=>d.id!=='delivery').map(d=>[d.headline, '지식 · '+d.company,
      d.id==='method'?'methods':d.id==='principle'?'principles':'doc-'+d.id]),
    ['한빛전력 · 정정 공시','지식 · 12월 15일 10:20','source'],['한빛전력 · 내년 2분기 납품 가설','리서치 · 원문과 판본','thesis'],
    ['한결반도체 · 장비 수요','리서치 · 투자 지연 비교','topic-cycle'],['시황','오늘 · 국내와 미국 시장','today'],['브리핑','오늘 · 시점별 자료','reports']
  ];
  let lookup = $derived([...(desk.blank?searchLinks.slice(0,entities.length):searchLinks),
    ...desk.sources.map(s=>[s.title,'지식 · '+s.company+' · '+s.location,s.id]), ...topics.map(t =>
    [t.question, ['리서치', ...t.targets].join(' · '), t.id]
  )].filter(x => x.join(' ').includes(match.trim())));
  let step = $derived(isEntity ? -1 : [1,2,3,4].includes(focusId) ? (focusId===1?0:focusId===4?6:1) : area===4?2:area===2?3:area===1?4:area===3?5:-1);
  let boardOpen = $state(false);


  let returned = $state('');

  let frame: HTMLElement;
  let detail = $state<HTMLElement>();
  let field = $state<HTMLInputElement>();
  const crumb='today';
  let preview = $state(false);
  function rememberDay(){
    if(route==='today'||route==='checks'||route==='next')desk.today=route==='next'?'next':'mid';
  }
  const resetScenario = () => {variant='기본';side=false;preview=false;};
  let lastScroll=0;
  function selectRoute(){
    if(route==='today')lastScroll=window.scrollY;
    const next=home();
    if(next.startsWith('entity-')&&!isEntity){
      const label=route==='checks'||route==='next'&&!briefing?'확인할 조건':briefing?'브리핑':page.name;
      entityReturn={route,label,area};
    }
    route=next;
    startExample(route);
    personal.mark(route);
    briefing=isBriefing();
    if(desk.selectedVersion?.topic!==route)desk.selectedVersion=undefined;
    const account=selectedBook(route,books);
    if(account)desk.selected=account.owner==='me'?account.id:'';
    else if(route==='compare'||route==='checks'||route.startsWith('owner-'))desk.selected='';
    accountOwner=route.startsWith('entity-') ? incomingOwner : '';
    incomingOwner='';
    resetScenario();
    if(route==='today')variant=personal.variant;
    modal?.close();
    rememberDay();
    tick().then(()=>{
      const anchor = returned ? document.getElementById(returned) : undefined;
      returned='';
      if(anchor){anchor.focus();anchor.scrollIntoView({block:'center'});}
      else {window.scrollTo(0,route==='today'?lastScroll:0);frame?.focus({preventScroll:true})}
    });
  }
  function go(r:string){
    if(r==='search'){show('lookup');return;}
    if(!r)return;
    incomingOwner=r.startsWith('entity-') ? (isEntity?accountOwner:ownerOf(route,books)??'') : '';
    modal?.close(); side=false;
    if(location.hash==='#'+r)selectRoute(); else location.hash=r;
  }
  function askLive(subject:string,s:Snapshot=tape.current){
    if(subject==='challenge'){ask('challenge');return;}
    ask(subject==='시장'?'market':'chat',subject,tape.capture(s));
  }
  function ask(where:string,subject='한빛전력',origin=''){
    if(where==='challenge'){
      if(!desk.ready){go('import');return}
      recall('challenge');return
    }
    const company=where==='market'?'시장':subject;
    const t=desk.begin(company,'','',origin||tape.capture(tape.current));
    desk.answer(t,company==='시장'?'시장이 전반적으로 강해진 걸까?':company+'에서 지금 무엇을 확인해야 해?');
    go(t.id);
  }
  function startExample(key:string){
    const example=chatExamples.find(item=>item.key===key);
    if(!example||!desk.ready||(desk.blank&&key!=='challenge'))return;
    const previous=desk.threads.find(t=>t.sample===key);
    if(previous)return previous;
    const t=desk.begin(example.subject,key==='chat-update'?'manual':'','','mid');
    t.sample=key;
    t.title=example.title;
    if(key==='challenge'||key==='chat-source'){
      const record=key==='challenge'?delivery:reports.find(item=>item.id==='broadcast')!;
      const part=record.evidence.at(-1)!;
      t.clip={title:record.headline,company:record.company,location:part.location,text:part.text,speaker:key==='chat-source'?'멘토 A':''};
      t.isolated=true;
      if(key==='challenge'&&!desk.blank)t.topic='topic-delivery';
    }
    desk.answer(t,example.question);
    return t;
  }
  function recall(key:string){
    go(startExample(key)?.id??key);
  }
  async function show(name:string, id=mapId){
    side=false; panel=name; info=id; find=''; match='';
    await tick();
    if(!modal.open)modal.showModal();
    if(name==='lookup')field?.focus();
    if(detail)detail.scrollTop=0;
  }
  function jump(id:number){
    const f=spec(id);
    if(!f.route){show('map',id);return;}
    if([5,9,25].includes(id))ask(f.route);else go(id===4?'brief-close':f.route);
  }
  function inputKey(e:KeyboardEvent){
    if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){e.preventDefault();show('lookup');}
    if(e.key==='Escape')side=false;
  }
  function commitUnits(){
    if(!checked || !preview)return;
    pending=holdings.filter((_,i)=>!chosen[i]&&edits[i]!==units[i]);
    receipts=changed.map(i=>holdings[i]+' '+units[i]+'주 → '+edits[i]+'주');
    for(const i of changed)units[i]=edits[i];
    if(personal.variant==='일부 계좌 미수신')personal.variant='기본';
    preview=false; chosen=[false,false]; go('book-manual');
  }
  onMount(()=>{
    rememberDay();
    startExample(route);
    personal.mark(route);
    const timer=setInterval(()=>{if(tape.auto&&variant!=='조회 실패')tape.advance()},10000);
    return ()=>clearInterval(timer);
  });
</script>

<svelte:window onhashchange={selectRoute} onkeydown={inputKey}/>
<svelte:head><title>{page.name} · 인베스트 키친 화면 설계</title></svelte:head>
  {#snippet briefingPicker(value:string)}
    {#if tape.reports.length||desk.ready}
      <label class="edition-picker">판본
        <select class="pick" aria-label="브리핑 판본" {value} onchange={e=>go(e.currentTarget.value)}>
          {#if tape.reports.length}
            <optgroup label="이 탭에서 저장한 브리핑">
              {#each tape.reports as item,i (item.id)}
                <option value={item.id}>{i===0?'최신 · ':''}{item.market.region==='kr'?'국내':'미국'} · 12.15 {item.market.time}</option>
              {/each}
            </optgroup>
          {/if}
          {#if desk.ready}
            <optgroup label="합성 판본">
              {#each ['open','mid','close'] as key}
                {@const edition=day[key as keyof typeof day]}
                <option value={'brief-'+key}>12.15 · {edition.time} · {edition.edition}</option>
              {/each}
              <option value="brief-next">12.16 · 08:20 · 장전 1판</option>
            </optgroup>
          {/if}
        </select>
      </label>
    {/if}
  {/snippet}
  {#snippet guide()}
    <div class="guidehead"><span>설계 노트</span><button title="예시 초기화" aria-label="예시 초기화" onclick={()=>show('reset')}><RotateCcw size={15}/></button></div>
    <section class="guideblock">
      <h3>하루 동선</h3>
      <div class="timeline">
        {#each journey as item,i}
          <button class:now={step===i} aria-current={step===i?'step':undefined} onclick={()=>{if(item[2]==='challenge')ask('challenge');else go(item[2])}}>
            <span class="point"></span><time>{item[0]}</time><span>{item[1]}</span>
          </button>
        {/each}
      </div>
    </section>
    <section class="guideblock">
      <div class="smallhead"><span>검토할 질문</span><b>{page.code}</b></div>
      <h3 class="question">{page.ask}</h3>
      <p>{page.after}</p>
      {#if area===3}<p>이름 아래에는 해당 명의의 계좌만 펼친다. 섹터를 눌러 보유 종목을 좁혀도 비중의 분모는 유지한다.</p>{/if}
      <button class="flat blue" onclick={()=>show('map')}>{isTopic?'연관 기능 · 가설 보기':'기능 설계 보기'} <ArrowRight size={14}/></button>
    </section>
    <section class="guideblock">
      <div class="smallhead"><span>{page.verified?'웹 1에서 확인한 범위':'기획 단계'}</span></div>
      <p>{page.verified||'아직 제품 동작으로 검증하지 않았습니다. 현재 화면은 기획을 검토하는 모의 동선입니다.'}</p>
    </section>
    {#if ['today','open','mid','close'].includes(route)}
      <section class="guideblock">
        <div class="smallhead"><span>예외 상태 시험</span></div>
        <div class="variants">
          {#each (route==='close'?['기본','마감 미제공','조회 실패']:route==='today'?['기본','평가 자료 없음','일부 계좌 미수신','변화 없음','종목 없음','조회 실패']:['기본','종목 없음','조회 실패']) as v}
            <button aria-pressed={variant===v} onclick={()=>{variant=v;if(route==='today')personal.variant=v;modal.close()}}>{v}</button>
          {/each}
        </div>
      </section>
    {/if}
    <button class="maplink" onclick={()=>show('map')}><ListTree size={16}/>전체 설계 지도 · 34<ChevronRight size={14}/></button>
    <small>시황·발언·보유·체결은 모두 가상입니다. AI와 계좌에 연결되지 않으며 변경한 값은 새로고침할 때 초기화됩니다.</small>
  {/snippet}

<header>
  <button class="hamb" class:has-rail={showRail} aria-label="하위 메뉴" aria-expanded={side} onclick={()=>side=!side}><Menu/></button>
  <button class="logo" onclick={()=>go('today')}><Mark id="brand" size={33}/>InvestKitchen</button>
  <nav class="primary" aria-label="영역">
    {#each areas.slice(0,5) as name,i}
      {@const Icon=icons[i]}
      <button aria-current={(isEntity?entityReturn.area:area)===i?'page':undefined} onclick={()=>go(i===0?'today':starts[i])}>
        <Icon size={17}/>{name}
        {#if i===0 && !personal.hidden && personal.fresh.length}
          <span class="nav-badge" aria-label={'확인할 변화 '+personal.fresh.length+'건'}>{personal.fresh.length}</span>
        {/if}
      </button>
    {/each}
  </nav>
  <div class="actions">
    <button class="find" aria-label="통합 검색" onclick={()=>show('lookup')}><Search size={17}/><span>통합 검색</span><kbd>Ctrl K</kbd></button>
    <button class="settings-btn" aria-label="상태·설정" aria-current={area===5?'page':undefined} onclick={()=>go('settings')}><Settings2 size={17}/><span>설정</span></button>
    <button class="toggle" aria-label="설계 노트" aria-pressed={notes} onclick={()=>{if(window.matchMedia('(max-width: 1000px)').matches)show('journey');else notes=!notes}}><PanelRight size={17}/><span>설계 노트</span></button>
  </div>
</header>

<div class="layout" class:notes class:no-rail={!showRail}>
  {#if showRail}
    {#if side}<button class="scrim" aria-label="메뉴 닫기" onclick={()=>side=false}></button>{/if}
    <aside class:side>
      <div class="area"><AIcon size={19}/>{areas[area]}</div>
      <Sidebar {briefing} {route} {area} {go} {recall} {books} {entities}
        activeChat={route}/>
    </aside>
  {/if}

  <main bind:this={frame} tabindex="-1">
    <div class="inner" class:wide-market={route==='today'}>
    {#if showRail}
      <div class="crumb"><span>{areas[area]}</span><ChevronRight size={13}/><span>{route==='register'?'계좌 등록':route==='new'?'새 대화':route==='history' || route.startsWith('trades-')?'매매내역':focusId===16?'운영 전략':route==='book-manual'?'보유·성과':thread?heading:page.name}</span>
        <button class="code" onclick={()=>show('map')}>합성 예시 <CircleHelp size={13}/></button></div>
    {:else if isEntity}
      <div class="entity-bar">
        <button class="flat blue" onclick={()=>go(entityReturn.route)}><ArrowLeft size={15}/> {entityReturn.label} · 돌아가기</button>
        <div class="entity-pills" role="group" aria-label="주요 종목 전환">
          {#each ['삼성전자','한빛전력','한결반도체','새봄소재'] as company}
            {@const key='entity-'+entities.indexOf(company)}
            <button aria-current={route===key?'page':undefined} onclick={()=>go(key)}>{company}</button>
          {/each}
          <button class="code" onclick={()=>show('map')}>합성 예시 <CircleHelp size={13}/></button>
        </div>
      </div>
    {:else}
      <nav class="subtabs" aria-label="하위 메뉴">
        {#if area === 0}
          <button aria-current={subCurrent==='today'?'page':undefined} onclick={()=>go('today')}>홈</button>
          <button aria-current={subCurrent==='reports'?'page':undefined} onclick={()=>go('reports')}>브리핑 {#if tape.reports.length}<span>{tape.reports.length}</span>{/if}</button>
          <button aria-current={subCurrent==='checks'?'page':undefined} onclick={()=>go('checks')}>확인할 조건</button>
        {:else}
          {#each nav[area] as [key,name]}
            <button aria-current={subCurrent===key?'page':undefined} onclick={()=>go(key)}>{name}</button>
          {/each}
        {/if}
        <button class="code" onclick={()=>show('map')}>합성 예시 <CircleHelp size={13}/></button>
      </nav>
    {/if}
    {#if route==='today'}
      {#key route}<MarketBoard {pending} {go} openStock={stock=>go(entityKey(stock))} ask={askLive} {empty}
        failed={variant==='조회 실패'} retry={()=>{variant='기본';if(route==='today')personal.variant='기본'}}/>{/key}
    {:else if reportPage}
      <Reports {go} {route} ask={askLive} {briefingPicker}/>
    {:else if route==='import'||route==='next'}
      <TradingDay {go} {briefing} importing={route==='import'} {briefingPicker}/>
    {:else if ['open','mid','close'].includes(route)}
      <div class="titleline">
        <h1>12.15 · {story.edition} 브리핑</h1>
        {@render briefingPicker('brief-'+route)}
      </div>
      {#if variant==='조회 실패' || variant==='마감 미제공'}
        <div class="empty"><TriangleAlert/><h2>{variant==='조회 실패'?'시장판을 불러오지 못했어요':'확정 마감판이 아직 없어요'}</h2>
          <p>{variant==='조회 실패'?'현재 연결에 문제가 있습니다. 다른 거래일의 자료로 바꾸지 않았습니다.':'오늘 장중판은 11:20에 작성됐습니다. 종가와 마감 결과는 확인할 수 없습니다.'}</p>
          <button class="btn" onclick={()=>variant==='조회 실패'?variant='기본':go('brief-mid')}>{variant==='조회 실패'?'다시 시도':'11:20 장중판 열기'}</button>
        </div>
      {:else}
        <div class="market-info">
          <small>합성 판본 · {story.time} 기준</small>
          <button class="flat blue" onclick={()=>go('today')}>홈으로 ›</button>
        </div>
        <article class="lead">
          <h2>{story.headline}</h2><p>{story.lead}</p>
        </article>
        {#if route==='open'}
          <section class="openstats">
            {#each [['미국 반도체','+2.30%'],['나스닥','+1.06%'],['달러·원 야간','−4.20원']] as a}
              <div><small>{a[0]}</small><strong>{a[1]}</strong></div>
            {/each}
          </section>
        {:else}
          {@const closing=route==='close'}
          <section class="chart" aria-label="상승 종목 비율 비교">
            <div class="charttitle"><h3>상승 종목 비율</h3><span>국내 표본 300개 · 전일 종가 대비</span></div>
            <div class="measure"><div></div><div class="scale"><span>0</span><span>확인 기준 50%</span><span>100%</span></div></div>
            {#each [['전체',closing?47:41],['상위 10개 제외',closing?45:39]] as pair,i}
              <div class="measure"><span>{pair[0]}</span>
                <div class="bar"><span class:secondary={i===1} style:width={pair[1]+'%'}></span></div>
                <strong>{pair[1]}%</strong>
              </div>
            {/each}
          </section>
        {/if}
        <section class="conditions">
          <h3>{phase==='mid'?'오후에 확인할 조건':phase==='close'?'다음 거래일의 질문':'개장 후 확인할 조건'}</h3>
          <p>{story.focus} {story.alt}</p>
        </section>
        <div class="tools" style="flex-wrap:wrap">
          {#if briefing && phase!=='close'}<button class="flat" onclick={()=>go('checks')}>오늘 확인할 조건</button>{/if}
          <button class="flat" onclick={()=>show('marketSource')}><Files size={15}/>출처와 기준</button>
          {#if route==='mid'&&!desk.blank}<button class="flat" onclick={()=>go('topic-breadth')}>반등 관련 연구 보기</button>{/if}
          <button class="flat blue" onclick={()=>ask('market','시장',route)}><MessagesSquare size={16}/>이 장세 묻기</button>
        </div>
        {#if briefing && !empty && route==='mid'}
          <div class="buttons">
            <b>종목 모아보기</b>
            {#each ['삼성전자',...holdings] as stock}
              <button class="minor" onclick={()=>go(entityKey(stock))}>{stock} ↗</button>
            {/each}
          </div>
          <small>삼성전자 · 업종 반등 이후 신규 주문 증가 여부 미확인</small>
        {/if}
        {#if route==='close'}
          {#if desk.method!=='제품 기본'}
            <section class="message">
              <h3>내 분석법 · {desk.method}</h3>
              <p>{desk.method==='참여 폭 점검 v1'?'전체 47% · 상위 10개 제외 45%로 두 기준 모두 과반 미달입니다.':'직접 설정한 점검 질문 · 판단 보류'}</p>
              <button class="flat blue" onclick={()=>go('methods')}>분석법 변경 ›</button>
            </section>
          {/if}
          <section class="block">
            <h2>오늘의 대조</h2>
            <div class="rows">
              <p>시장 참여 폭 <b>과반 미달 · 47%</b></p>
              <p>한빛전력 납품 전제 <b>확정액 미공개</b></p>
              {#if desk.mine.length}<p>{desk.account(desk.selected)?.name??desk.mine[0].name} <b>확인된 체결 없음</b></p>{/if}
            </div>
            <p class="muted">시장 결과와 기업의 전제는 따로 확인합니다. 잔고 수정은 체결로 기록하지 않습니다.</p>
            <button class="btn" onclick={()=>go('checks')}>다음 확인 조건 보기 <ArrowRight size={16}/></button>
          </section>
        {/if}
        {#if empty}
          <section class="block"><h3>연결된 종목이 없습니다</h3><p class="muted">이 판에는 시장 요약과 확인 조건만 있습니다.</p></section>
        {:else}
          {#if route==='mid'}
            <section class="block">
              <h2>장전과 달라진 점</h2>
              <button id="correction" class="news" onclick={()=>go('source')}><Mark id="power" size={38}/>
                <span><strong>한빛전력의 내년 2분기 납품 예정액이 줄었습니다</strong>
                <span>120억 원 → 90억 원 <i>·</i> 정정 공시 10:20 <i>·</i> 가설 v2 연결</span></span>
                <b>원문 대조 <ChevronRight size={16}/></b>
              </button>
            </section>
          {/if}
          <details class="related" bind:open={boardOpen}>
            <summary>관련 재료 <span>2</span><ChevronDown size={16}/></summary>
            <p class="muted">판에 실린 순서입니다. 시장 중요도나 거래대금 순위와 다를 수 있습니다.</p>
            {#each (route==='open'?[1,0]:[0,1]) as i,j}
              <div class="material"><b>{j+1}</b><Mark id={i===0?'power':'chip'} size={30}/><div><button class="flat" onclick={()=>go('entity-'+i)}>{holdings[i]}</button> <small>{i===0?'중장기':'단기'}</small>
                <p>{i===1?(route==='open'?'장비 수요가 거래대금으로 이어지는지 오전에 확인합니다.':'오전 거래대금 수신 지연으로 수요 강도를 판단하기 어렵습니다.'):route==='open'?'내년 2분기 납품 예정액 120억 원. 확정액은 분기 말에 확인합니다.':'장전 2위에서 1위로 이동했습니다. 정정 공시의 예정액과 분기 확정액은 구분해야 합니다.'}</p></div>
                <button class="minor" id={'consult'+i} onclick={()=>ask('chat',holdings[i],route)}>AI 상담</button>
              </div>
            {/each}
          </details>
        {/if}
      {/if}
    {:else if route==='checks'}
      <h1>확인할 조건</h1>
      <Conditions {go} review/>
      <button class="flat blue" onclick={()=>go('next')}>다음 거래일 · 12.16 ›</button>
      {#each [['12월 15일 장 마감','시장 참여 폭','상위 10개를 제외해도 과반인지 마감 때 확인',crumb],['2분기 실적 공개일','한빛전력 납품액','같은 범위의 확정액 100억 원 이상인지 미확인',desk.blank?'source':'thesis']] as row}
        <button class="listrow" onclick={()=>go(row[3])}><span><small>{row[0]}</small><strong>{row[1]}</strong><p>{row[2]}</p></span><ChevronRight size={18}/></button>
      {/each}
    {:else if isEntity}
      {#key route}
        <Company target={entities[Number(route.slice(7))]} {topics} {go} {books} {accountOwner} bind:following={desk.following}/>
      {/key}
    {:else if record || route==='capture'}
      {#key route}<SourceEditor source={record} {go}/>{/key}
    {:else if area===4 && route!=='source'}
      <Knowledge {route} {go} {entities}/>
    {:else if route==='source'}
      <div class="titleline"><h1>원문 대조</h1><span class="tag">합성 공시</span></div>
      <p class="subtitle"><button class="flat blue" onclick={()=>go('entity-0')}>한빛전력</button> · 2027년 2분기 공급계약</p>
      <button class="flat" onclick={()=>go('materials')}><ArrowLeft size={14}/>자료 보관함</button>
      <div class="pair">
        {#each delivery.evidence as s,i}
          {@const chunks=s.text.split(s.highlight)}
          <section class="paper" class:new={i===1}>
            <h3>{s.label}</h3><small>{s.location.split(' · ')[0]}</small>
            <blockquote>“{chunks[0]}<mark>{s.highlight}</mark>{chunks[1]}”</blockquote>
            <p><FileText size={15}/>{s.location.split(' · ').slice(1).join(' · ')}</p>
          </section>
        {/each}
      </div>
      <div class="message"><h3>예정액이 30억 원 감소했습니다</h3><p>납기 일부가 3분기로 옮겨졌고 총계약액은 그대로입니다. 실제 납품액은 2027년 2분기 마감 후 확인합니다.</p></div>
      <div class="buttons">
        {#if desk.ready&&!desk.blank}<button class="btn" onclick={()=>ask('challenge')}>이 정정 공시를 AI에 묻기</button>{/if}
        <button class="minor" onclick={()=>go(desk.addSource({title:'납품 일정 정정 공시',company:'한빛전력',text:delivery.evidence[1].text,location:delivery.evidence[1].location,speaker:''}))}>정정 발췌를 내 자료에 추가</button>
      </div>
      <section class="block">
        <h2>이 원문을 쓰는 연구 · {linked.length}건</h2>
        {#each linked as t}
          <button class="listrow" onclick={()=>go(t.id)}>{t.question}<ChevronRight size={16}/></button>
        {/each}
      </section>
      {#if !desk.blank}
      <section class="block">
        <h2>영향을 받는 가설</h2><p>“{delivery.record.claim}”</p>
        <div class="buttons"><button class="btn" onclick={()=>{thesisVersion=2;go('thesis')}}>가설 v2와 대조 <ArrowRight size={16}/></button>
        <button class="minor" onclick={()=>{returned='correction';go('brief-mid')}}>장중판으로</button></div>
      </section>{/if}
    {:else if isTopic || route==='watch'}
      {#key route}<Research {route} {go} {saved} bind:topics={desk.topics} bind:following={desk.following} bind:target bind:tracked {entities} explain={(id)=>show('map',id)}/>{/key}
    {:else if route==='thesis'||route==='evidence'}
      <button class="flat blue" onclick={()=>go('topic-delivery')}><ArrowLeft size={15}/>연구 주제 · 전력기기 납품</button>
      <div class="byline"><Mark id="power" size={26}/>한빛전력 <b>·</b> 내년 2분기 납품</div>
      <h1>{route==='thesis'?'납품 가설의 전제':'무엇이 전제를 바꿀까?'}</h1>
      {#if route==='thesis'}
        <div class="tabs">
          {#each [2,3] as v}
            <button aria-pressed={thesisVersion===v} onclick={()=>thesisVersion=v}>v{v} {v===2?'기존 가설':saved?'보관한 판':'수정안'}</button>
          {/each}
        </div>
        <div class="statement">
          <small>{thesisVersion===2?'12월 5일 · 최초 공시 기준':'12월 15일 · 정정 공시 반영'}</small>
          <h2>{delivery.record.claim}</h2>
          <p>{thesisVersion===2?'예정액 120억 원을 근거로 설정했습니다. 분기 말까지 실제로 납품한 금액이 기준 미만이면 전제를 철회합니다.':'예정액이 90억 원으로 줄어 근거가 약해졌습니다. 기준은 그대로 유지하고 2분기 확정액이 발표된 뒤 판단합니다.'}</p>
        </div>
        <div class="rows">
          <p>기준으로 삼은 지표 <b>2분기 확정 납품액</b></p>
          <p>납품 예정액 <b>{thesisVersion===2?'120억 원':'120억 → 90억 원'}</b></p>
          <p>확정 납품액 <b>아직 미공개</b></p>
        </div>
        <button class="flat blue" onclick={()=>go('source')}>정정 공시 대조하기 <ArrowUpRight size={15}/></button>
        <div class="buttons">
          {#if thesisVersion===2}<button class="btn" onclick={()=>thesisVersion=3}>{saved?'보관한 v3 보기':'v3 변경점 검토'}</button>
          {:else if !saved}<button class="btn" onclick={()=>saved=true}>v3로 보관하기 · 예시</button>{/if}
          <button class="minor" onclick={()=>ask('challenge')}>반대 근거 검토</button>
          <button class="minor" onclick={()=>go('evidence')}>판정 기준 시험</button>
        </div>
        {#if saved}<p class="success" role="status"><Check size={16}/>v3를 예시로 보관했습니다. v2와 계좌 조건은 그대로입니다.</p>{/if}
      {:else}
        <p class="subtitle">가설 v2 · 2027년 2분기, 같은 계약의 확정 납품액 100억 원이 기준입니다.</p>
        <h3>비교할 자료 선택</h3>
        <div class="buttons">
          {#each scenarios as opt,i}<button class="minor" aria-pressed={compare===i} onclick={()=>compare=i}>{opt[0]}</button>{/each}
        </div>
        <section class="message" aria-live="polite"><small>독립된 예시 · 원판 유지</small><h2>{scenarios[compare][1]}</h2><p>{scenarios[compare][2]}</p></section>
        <div class="buttons"><button class="minor" onclick={()=>go('thesis')}>가설로 돌아가기</button><button class="btn" onclick={()=>ask('challenge')}>정정 예시로 검토</button></div>
      {/if}
    {:else if route==='new'}
      <h1>새 대화</h1>

      <div class="buttons">
        <button class="minor" onclick={()=>ask('chat')}>종목 상담</button>
        <button class="minor" onclick={()=>go(desk.blank?(desk.mine.length?'edit-'+desk.mine[0].id:'register'):'chat-update')}>계좌 갱신</button>
        <button class="minor" onclick={()=>go(desk.blank?'capture':'chat-source')}>자료 등록</button>
        <button class="minor" onclick={()=>ask('challenge')}>반대 근거만</button>
      </div>
      <Discussion {go}/>
      <button class="field" onclick={()=>ask('market','시장')}>
        이번 반등이 대형주 밖으로 번지고 있을까? <ArrowRight size={16}/>
      </button>

    {:else if route==='chat-update'||thread?.sample==='chat-update'}
      <h1>연습 계좌 수량 확인</h1>
      {#snippet updateAction()}
        <section class="inline-action" aria-label="계좌 수량 변경 검토">
          <h3>연습 계좌 · 한빛전력 {units[0]}주 → 12주</h3>
          <p>최종 수량만 비교합니다. 다른 보유 종목과 매매내역은 그대로 둡니다.</p>
          <div class="buttons">
            {#if units[0]!==12}
              <button class="btn" onclick={()=>{edits=[12,units[1]];chosen=[true,false];go('update')}}>변경안 검토</button>
            {:else}
              <button class="minor" onclick={()=>go('book-manual')}>같은 수량입니다 · 계좌 보기</button>
            {/if}
          </div>
        </section>
      {/snippet}
      {#if thread}
        {#key thread.id}<Discussion {thread} {go} afterReply={updateAction}/>{/key}
      {:else}
        {@render updateAction()}
      {/if}
    {:else if route==='chat-source'||thread?.sample==='chat-source'}
      <div class="titleline"><h1>방송 발언의 정정 구간</h1><button class="minor" onclick={()=>go('capture')}>원문 직접 입력</button></div>
      {#snippet sourceAction()}
        <section class="inline-action" aria-label="자료 대조 및 등록">
          <h3>멘토 A · 12월 14일 후속 방송 03분 20초</h3>
          <p>인증용 샘플과 첫 납품을 구분한 발언입니다. 이미 보관한 원문과 같은 구간입니다.</p>
          <div class="buttons">
            <button class="minor" onclick={()=>go('doc-broadcast')}>기존 원문 열기</button>
            {#if !docSaved}
              <button class="btn" onclick={()=>{
                desk.addSource({title:'계약 연장 계획과 실제 체결을 구분하기',company:'새봄소재',text:'계약 연장 계획을 검토하고 있다. 체결 여부는 미확인이다.',location:'합성 자료실 · 12월 15일 2행',speaker:''});
                docSaved=true;
              }}>새 발췌 지식에 저장 · 예시</button>
            {:else}
              <button class="minor" onclick={()=>go('materials')}>자료 보관함에서 확인 ›</button>
            {/if}
          </div>
        </section>
      {/snippet}
      {#if thread}
        {#key thread.id}<Discussion {thread} {go} afterReply={sourceAction}/>{/key}
      {:else}
        {@render sourceAction()}
      {/if}
    {:else if thread}
      <h1>{heading}</h1>
      {#snippet challengeAction()}
        <section class="inline-action" aria-label="반대 근거 후속 검토">
          <h3>정정 공시 근거 확인 · 가설 수정 검토</h3>
          <p>2분기 납품 예정액이 120억에서 90억 원으로 조정됐습니다. 원문과 가설 v3 수정안을 나란히 대조할 수 있습니다.</p>
          <div class="buttons">
            <button class="minor" onclick={()=>go('source')}>원문 대조</button>
            {#if !desk.blank}<button class="btn" onclick={()=>{thesisVersion=3;go('thesis')}}>가설 v3 수정안 비교</button>{/if}
          </div>
        </section>
      {/snippet}
      {#key thread.id}<Discussion {thread} {go} afterReply={thread.sample==='challenge'?challengeAction:undefined}/>{/key}
      {#if thread.edition!=='none'}
        <button class="flat blue" onclick={()=>{
          const i=holdings.indexOf(thread!.subject);
          returned=i<0?'':'consult'+i;go(thread!.edition.startsWith('quote-')?'today':'brief-'+thread!.edition);
        }}>‹ {thread.edition.startsWith('quote-')?'현재 시황으로':'원판으로'}</button>
      {/if}
    {:else if area===1}
      <h1>{route==='citations'?'사용한 지식':route==='market'?'장세 분석':'종목 상담'}</h1>
      <p class="subtitle">{liveLabel(tape.current)} · 계좌 정보 제외</p>
      <button class="btn" onclick={()=>ask(route==='market'?'market':'chat')}>상담 시작</button>
    {:else if editor}
      {#key route}<AccountEditor book={desk.personal.find(b=>'edit-'+b.id===route)} {go}/>{/key}
    {:else if area===3 && route!=='update'}
      {#key route}
        <Portfolio {route} {books} {entities} {go} {receipts} {pending}/>
      {/key}
    {:else if route==='update'}
      <h1>{preview?'변경 내용 확인':'계좌 갱신'}</h1>
      <p class="subtitle">나 / 연습 계좌 · 현재 보유한 최종 수량을 입력하고 반영할 행만 선택하세요.</p>
      <div class="ledger">
        <div><span>선택</span><span>종목</span><span>저장 수량</span><span>변경 수량</span></div>
        {#each holdings as c,i}
          <div>
            {#if preview}<span>{changed.includes(i)?'반영':edits[i]===units[i]?'유지':'보류'}</span>{:else}<input type="checkbox" aria-label={c+' 반영'} bind:checked={chosen[i]}/>{/if}
            <strong>{c}</strong><span>{units[i]}주</span>
            {#if preview}<strong>{chosen[i]?edits[i]:units[i]}주</strong>{:else}<input type="number" aria-label={c+' 수량'} min="0" max="999999" bind:value={edits[i]}/>{/if}
          </div>
        {/each}
      </div>
      <div class="message"><h3>{changed.length}건 변경 · {2-changed.length}건 유지</h3>
        <p>{checked?changed.map(i=>holdings[i]+' '+units[i]+'주 → '+edits[i]+'주').join(' · '):'변경할 행을 고르고 수량을 0부터 999,999 사이의 정수로 입력하세요.'}</p>
        <p>승인 전에는 잔고가 바뀌지 않습니다.</p>
      </div>
      <div class="buttons">
        <button class="minor" onclick={()=>{if(preview)preview=false;else{edits=[...units];chosen=[false,false];go('book-manual')}}}>{preview?'다시 편집':'취소'}</button>
        <button class="btn" disabled={!checked} onclick={()=>{if(preview)commitUnits();else preview=true}}>{preview?'선택한 '+changed.length+'건 반영 · 예시':'변경 내용 검토'}</button>
      </div>
    {:else}
      {#if route==='models'}
        <h1>AI 모델·구독</h1><p class="subtitle">모델 미연결 · 대화 예시만 사용합니다.</p>
      {:else if route==='extensions'}
        <h1>확장 기능</h1><p class="subtitle">분석법 묶음 가져오기 · 공식 연결 · 개인 확장</p>
        <p>설치된 확장이 없습니다. 계좌 파일은 검토 후 선택한 계좌에만 반영합니다.</p>
        <button class="minor" onclick={()=>show('map',34)}>연결 권한 설계 보기</button>
      {:else if route==='data'}
        <h1>데이터 관리</h1>
        <button class="listrow" onclick={()=>show('map',31)}>백업과 복원 · 설계 보기</button>
        <button class="listrow" onclick={()=>show('map',32)}>선택 자료 내보내기·가져오기 · 설계 보기</button>
      {:else if route==='developer'}
        <h1>개발자</h1>
        <button class="listrow" onclick={()=>show('map',23)}>개발자 기능 지도 · 설계 보기</button>
        <button class="listrow" onclick={()=>show('map',24)}>연동 검토 · 설계 보기</button>
      {:else}
        <h1>상태·연결</h1><p class="subtitle">이 시안에는 실제 프로필이나 계좌가 연결되지 않았습니다.</p>
        <div class="rows"><p>자료 <b>합성 예시</b></p><p>실제 모델·계좌 연결 <b>사용하지 않음</b></p><p>변경 보존 <b>새로고침 전까지</b></p></div>
        <button class="minor" onclick={()=>show('start')}>{desk.blank?'기존 예시로 돌아가기':'빈 상태로 시작'}</button>
      {/if}
    {/if}
    <div class="mobiletools"><button onclick={()=>show('map')}><ListTree size={16}/>전체 설계 지도</button><button onclick={()=>show('journey')}>하루 동선 <ChevronRight size={15}/></button></div>
    </div>
  </main>

  {#if notes}<section class="guide" aria-label="설계 노트">{@render guide()}</section>{/if}
</div>

<dialog bind:this={modal} class:wide={panel==='map'} aria-label={panel==='map'?'전체 설계 지도':panel==='lookup'?'통합 검색':'화면 검토'}>
  <div class="dialoghead"><h2>{panel==='start'?'예시 전환':panel==='map'?'전체 설계 지도':panel==='lookup'?'통합 검색':panel==='reset'?'예시를 초기화할까요?':panel==='journey'?'화면 검토':'출처와 기준'}</h2>
    <button class="square" aria-label="닫기" onclick={()=>modal.close()}><X size={19}/></button></div>
  {#if panel==='map'}
    <div class="map">
      <div class="catalog">
        <label class="field"><Search size={15}/><input aria-label="기능 찾기" placeholder="이름 또는 F 번호" value={find} oninput={e=>{
          find=e.currentTarget.value;
          if(filtered.length && !filtered.some(f=>f.id===info))info=filtered[0].id;
          if(detail)detail.scrollTop=0;
        }}/></label>
        {#each areas as a,i}
          {#if filtered.some(f=>f.area===i)}<small>{a}</small>{/if}
          {#each filtered.filter(f=>f.area===i) as f}
            <button class:now={info===f.id} onclick={()=>{info=f.id;if(detail)detail.scrollTop=0}}><span>{f.code}</span>{f.name}</button>
          {/each}
        {/each}
        {#if !filtered.length}<p>일치하는 기능이 없습니다.</p>{/if}
      </div>
      <div class="mapdetail" bind:this={detail}>
        {#if !filtered.length}<p class="muted">기능 번호나 검색어를 바꿔 보세요.</p>{:else}
        <div class="byline">{areas[note.area]} · {note.code}</div>
        <h2>{note.name}</h2>
        <h3>{note.ask}</h3>
        <div class="specdata"><small>먼저 보여 줄 정보</small><p>{note.info}</p>
          <small>행동과 확인 기준</small><p>{note.after}</p>
          <small>웹 1 검증 범위</small><p>{note.verified||'기획 단계 · 제품 검증 전'}</p>
          <small>연결 작업 · WEB</small><p class="ids">{note.work}</p>
        </div>
        {#if note.route}<button class="btn" onclick={()=>jump(info)}>관련 장면 열기 <ArrowRight size={16}/></button>
        {:else}<p class="muted">정보와 동선 설계만 제공하는 항목입니다.</p>{/if}
        {/if}
      </div>
    </div>
  {:else if panel==='lookup'}
    <div class="inside">
      <label class="field"><Search size={16}/><input aria-label="예시 통합 검색어" placeholder="한빛전력, 반도체, 시황…" bind:this={field} bind:value={match}/></label>
      {#each lookup as row}
        <button class="listrow" onclick={()=>go(row[2])}><span><strong>{row[0]}</strong><small>{row[1]}</small></span><ChevronRight size={16}/></button>
      {:else}<p>일치하는 예시 자료가 없습니다.</p>{/each}
    </div>
  {:else if panel==='start'}
    <div class="inside">
      <p>화면을 전환하면 이 탭에서 입력한 예시와 변경 내역이 초기화됩니다.</p>
      <div class="buttons"><button class="minor" onclick={()=>modal.close()}>취소</button>
        <button class="btn" onclick={()=>location.assign(location.pathname+(desk.blank?'#today':'?start=empty#today'))}>{desk.blank?'기존 예시 열기':'빈 상태로 시작'}</button>
      </div>
    </div>
  {:else if panel==='reset'}
    <div class="inside"><p>이 탭에서 입력한 기록을 모두 지우고 처음 상태로 돌아갑니다.</p>
    <div class="buttons"><button class="minor" onclick={()=>modal.close()}>취소</button><button class="btn" onclick={()=>location.reload()}>초기화</button></div></div>
  {:else if panel==='journey'}
    <section class="guide inmodal">{@render guide()}</section>
  {:else}
    <div class="inside"><h3>12월 15일 · {story.edition}</h3><p>{story.source}</p>
      <p>{phase==='open'?'전 거래일 미국 지수와 직전 야간 환율 변화의 예시입니다.':'상승 종목 수를 전체 표본 300개와 상위 10개를 뺀 290개로 각각 나눠 반올림했습니다. 비교 기준은 전일 종가입니다.'}</p>
      <p class="muted">시장 수치와 공시는 화면 검토를 위해 구성했습니다.</p>
      {#if phase!=='open'}<button class="minor" onclick={()=>go('brief-open')}>지정 장전 2판 보기 <ArrowRight size={16}/></button>{/if}
    </div>
  {/if}
</dialog>
