<script lang="ts">
  import {
    Search, Plus, PanelLeft, Menu, X, Sun, Moon, ChevronLeft,
    LayoutGrid, MessagesSquare, Star, ChartNoAxesCombined, Wallet, BookOpen,
    House, Files, Bookmark, Clock3, FlaskConical, SearchX, Network, Radio, ListChecks, NotebookPen, ChevronRight,
  } from '@lucide/svelte';
  import { asOfDay, categories, reports, sample, type Report } from './library';
  import Mark from './Mark.svelte';
  import PeriodPicker from './PeriodPicker.svelte';
  import Reader from './Reader.svelte';
  import './app.css';

  const knowledge = { label: '지식', icon: BookOpen };
  const areas = [
    { label: '오늘', icon: LayoutGrid }, { label: 'AI 대화', icon: MessagesSquare },
    { label: '관심 목록', icon: Star }, { label: '리서치', icon: ChartNoAxesCombined },
    { label: '포트폴리오', icon: Wallet }, knowledge,
  ];
  const sections = [
    { label: '지식 홈', icon: House }, { label: categories[0], icon: Network },
    { label: categories[1], icon: Radio }, { label: categories[2], icon: Files },
    { label: categories[3], icon: ListChecks }, { label: categories[4], icon: NotebookPen },
  ];
  const shortcutsMenu = [{ label: '북마크', icon: Bookmark }, { label: '나중에 보기', icon: Clock3 }];
  const groups = ['최근 변화', '엇갈린 근거', '검토할 후보'];
  let dark = $state(false);
  let collapsed = $state(false);
  let section = $state('지식 홈');
  let query = $state('');
  let days = $state(7);
  let group = $state(0);
  let selected = $state('delivery');
  let saved = $state(['issue', 'inventory']);
  let later = $state<string[]>([]);
  let added = $state(false);
  let search: HTMLInputElement;
  let mobileReader: HTMLDialogElement;
  let drawer: HTMLDialogElement;
  let guide: HTMLDialogElement;
  let add: HTMLDialogElement;
  let width = $state(1280);
  let notice = $state('');
  let undo = $state<(() => void) | undefined>();
  let timer: ReturnType<typeof setTimeout>;

  $effect(() => {
    if (width > 760) mobileReader.close();
    if (width >= 1024) drawer.close();
  });

  const data = $derived(added ? [sample, ...reports] : reports);
  const filtered = $derived(data.filter(item => {
    if (section === '북마크' && !saved.includes(item.id)) return false;
    if (section === '나중에 보기' && !later.includes(item.id)) return false;
    if (section === '지식 홈' && later.includes(item.id)) return false;
    if (section === '지식 홈' && asOfDay - item.day >= days) return false;
    if (categories.some(category => category === section) && !item.category.some(category => category === section)) return false;
    const content = [item.company, item.topic, item.headline, item.kind, item.impact, item.summary, item.next,
      item.record.claim, item.record.condition, ...item.evidence.flatMap(source => [source.text, source.location])];
    return content.join(' ').toLowerCase().includes(query.trim().toLowerCase());
  }));
  const lists = $derived([filtered, filtered.filter(r => r.conflict), filtered.filter(r => r.candidate)]);
  const visible = $derived(lists[group]);
  const current = $derived(visible.find(item => item.id === selected) ?? visible[0]);
  const collection = $derived(section === '자료 보관함' ? '출처 묶음' :
    section === '기업·산업·테마' ? '기업별 변경 근거' : section === '멘토·방송' ? '발언 이력' :
    section === '분석법' || section === '내 투자 원칙' ? '검토 후보' : '전체 자료');
  const empty = $derived(query ? '검색 결과가 없어요' : section === '나중에 보기' ? '보류한 자료가 없어요' :
    section === '북마크' ? '북마크한 자료가 없어요' : group === 2 ? '검토할 후보가 없어요' :
    group === 1 ? '엇갈린 근거가 없어요' : '이 기간에는 달라진 내용이 없어요');

  function notify(message: string, revert?: () => void) {
    clearTimeout(timer);
    notice = message;
    undo = revert;
    timer = setTimeout(() => { notice = ''; undo = undefined; }, 4200);
  }
  function go(label: string) {
    section = label;
    query = '';
    group = 0;
    days = 7;
    selected = '';
    drawer.close();
    window.scrollTo(0, 0);
  }
  function open(item: Report) {
    selected = item.id;
    if (width <= 760) mobileReader.showModal();
  }
  function toggle(item: Report, bucket: 'later' | 'saved') {
    const delayed = bucket === 'later';
    const old = delayed ? later : saved;
    const remove = old.includes(item.id);
    const next = remove ? old.filter(id => id !== item.id) : [...old, item.id];
    const leavesList = (delayed && (section === '지식 홈' || section === '나중에 보기')) ||
      (!delayed && section === '북마크');
    if (leavesList) {
      mobileReader.close();
      const i = visible.indexOf(item);
      selected = visible[i + 1]?.id ?? visible[i - 1]?.id ?? '';
    }
    if (delayed) later = next;
    else saved = next;
    notify(delayed ? (remove ? '보류를 해제했어요' : '나중에 보기로 옮겼어요') :
      (remove ? '북마크를 해제했어요' : '북마크에 추가했어요'), () => {
        if (delayed) later = old;
        else saved = old;
        selected = item.id;
      });
  }
  function example(id: string, tab: number) {
    guide.close();
    const item = reports.find(report => report.id === id);
    if (!item) return;
    if (later.includes(id)) go('나중에 보기');
    else {
      go('지식 홈');
      group = tab;
    }
    open(item);
  }
  function addSample() {
    added = true;
    add.close();
    go('지식 홈');
    group = 2;
    selected = sample.id;
    notify('검토할 후보에 예시 자료를 추가했어요');
  }
  function shortcuts(e: KeyboardEvent) {
    if (document.querySelector('dialog[open]')) return;
    if (e.key === '/' && !e.ctrlKey && !e.metaKey && e.target !== search) {
      e.preventDefault();
      search.focus();
    }
    if (e.key === 'Escape') { query = ''; search.blur(); }
  }
</script>

<svelte:window bind:innerWidth={width} onkeydown={shortcuts} />

{#snippet sidebar(compact: boolean)}
  <div class="side-title">
    {#if !compact}
      <span class="parent-area"><knowledge.icon size={18}/>{knowledge.label}</span>
    {/if}
    <button class="icon" aria-label={width < 1024 ? '메뉴 닫기' : compact ? '메뉴 펼치기' : '메뉴 접기'}
      onclick={() => width < 1024 ? drawer.close() : collapsed = !collapsed}>
      {#if width < 1024}<X size={19}/>{:else}<PanelLeft size={17}/>{/if}
    </button>
  </div>
  <nav class="sidenav" aria-label={knowledge.label + ' 하위 메뉴'}>
    {#each sections as link}
      <button class:active={section === link.label} aria-current={section === link.label ? 'page' : undefined}
        title={link.label} aria-label={link.label} onclick={() => go(link.label)}>
        <link.icon size={18}/>
        {#if !compact}{link.label}{/if}
      </button>
    {/each}
  </nav>
  <hr/>
  <nav class="sidenav" aria-label="따로 모아 보기">
    {#each shortcutsMenu as link}
      <button title={link.label} aria-label={link.label} aria-current={section === link.label ? 'page' : undefined}
        class:active={section === link.label} onclick={() => go(link.label)}>
        <link.icon size={18}/>
        {#if !compact}{link.label}<span>{link.label === '북마크' ? saved.length : later.length}</span>{/if}
      </button>
    {/each}
  </nav>
{/snippet}

{#snippet reader(item: Report)}
  {#key item.id}
    <Reader report={item} saved={saved.includes(item.id)} later={later.includes(item.id)}
      bookmark={() => toggle(item, 'saved')} defer={() => toggle(item, 'later')}/>
  {/key}
{/snippet}

<div class="app" class:dark class:collapsed>
  <header>
    <div class="brand">
      <button class="icon hamburger" aria-label="지식 메뉴 열기" onclick={() => drawer.showModal()}><Menu size={21}/></button>
      <button class="wordmark" onclick={() => go('지식 홈')}><Mark id="brand" size={36}/>InvestKitchen</button>
    </div>
    <nav class="areas" aria-label="제품 영역">
      {#each areas as area}
        <button aria-current={area === knowledge ? 'true' : undefined}
          onclick={() => area === knowledge ? go('지식 홈') : notify('이번 시안에서는 지식 영역을 둘러볼 수 있어요')}>
          <area.icon size={17}/>{area.label}
        </button>
      {/each}
    </nav>
    <div class="tools">
      <button class="icon" title={dark ? '라이트 모드' : '다크 모드'} aria-label={dark ? '라이트 모드' : '다크 모드'} onclick={() => dark = !dark}>
        {#if dark}<Sun size={18}/>{:else}<Moon size={18}/>{/if}
      </button>
      <Mark id="chef" size={34}/>
    </div>
  </header>

  <div class="workspace">
    <aside>{@render sidebar(collapsed)}</aside>
    <main>
      <div class="heading">
        <div class="title-row">
          <h1>{section}</h1>
          {#if section === '지식 홈'}<span class="date">12월 {asOfDay}일 화요일</span>{/if}
          <button class="guide" title="시안과 제품 기획의 관계" onclick={() => guide.showModal()}>
            <FlaskConical size={14}/>예시 안내
          </button>
        </div>
        <label class="search">
          <Search size={17}/>
          <input bind:this={search} aria-label="지식 검색" placeholder="기업, 주제, 원문 검색" bind:value={query}/>
          {#if query}
            <button class="icon" aria-label="검색어 지우기" onclick={() => { query = ''; search.focus(); }}><X size={16}/></button>
          {:else}<kbd>/</kbd>{/if}
        </label>
        <button class="primary" onclick={() => add.showModal()}><Plus size={18}/>자료 등록</button>
      </div>

      <div class="filters">
        {#if section === '지식 홈'}
          <div class="groups" aria-label="자료 분류">
            {#each groups as label, i}
              <button aria-pressed={group === i} onclick={() => { group = i; selected = ''; }}>
                {label} <span>{lists[i].length}</span>
              </button>
            {/each}
          </div>
          <PeriodPicker bind:days />
        {:else}
          <strong>{collection} <span>{filtered.length}</span></strong>
          <button class="back-home" onclick={() => go('지식 홈')}>지식 홈으로</button>
        {/if}
      </div>

      {#if current}
        <div class="columns">
          <div class="feed" aria-label="자료 목록">
            {#each visible as item (item.id)}
              <button class="entry" class:active={item.id === current.id && width > 760}
                aria-pressed={width > 760 ? item.id === current.id : undefined} onclick={() => open(item)}>
                <Mark id={item.mark} size={38}/>
                <span class="copy">
                  <span class="byline">{item.company}
                    {#if saved.includes(item.id)}<Bookmark size={14} fill="currentColor"/>{/if}
                    <time>{item.day === asOfDay ? item.time : item.day === asOfDay - 1 ? '어제' : '12월 ' + item.day + '일'}</time>
                  </span>
                  <strong>{item.headline}</strong>
                  <span class="meta">{section === '기업·산업·테마' ? item.topic : item.kind}<i></i>{item.impact}
                    {#if later.includes(item.id)}<Clock3 size={13}/>보류 중{/if}
                  </span>
                </span>
              </button>
            {/each}
          </div>
          {#if width > 760}
            <div class="detail">{@render reader(current)}</div>
          {/if}
        </div>
      {:else}
        <div class="empty">
          <SearchX size={32}/>
          <h2>{empty}</h2>
          <button class="secondary" onclick={() => query ? query = '' : go('지식 홈')}>{query ? '검색어 지우기' : '지식 홈으로'}</button>
        </div>
      {/if}
    </main>
  </div>

  <dialog class="drawer" bind:this={drawer} aria-label="지식 탐색">{@render sidebar(false)}</dialog>
  <dialog class="mobile-reader" bind:this={mobileReader} aria-label="자료 상세">
    <button class="return" onclick={() => mobileReader.close()}><ChevronLeft size={18}/>목록으로</button>
    {#if current && width <= 760}{@render reader(current)}{/if}
  </dialog>
  <dialog bind:this={guide} aria-label="시안과 제품 기획">
    <div class="dialog-head"><h2>시안과 제품 기획</h2><button class="icon" aria-label="안내 닫기" onclick={() => guide.close()}><X size={20}/></button></div>
    <p class="caption">2026년 12월 15일 기준의 가상 사례예요. 제품 기획서의 검토 과제에 예시 기업과 날짜, 공시 문구, 방송 발언을 붙였어요.</p>
    <div class="guide-notes">
      <b>현재 제품 웹</b>
      <p>원문과 인용 구간을 입력하고 저장을 승인한 뒤, 리서치에서 같은 원문을 인용한 가설의 이전 판과 새 판을 비교할 수 있어요.</p>
      <b>기획 단계 · 지식 홈 F26</b>
      <p>이전 대화를 찾지 않고 달라진 근거, 영향을 받은 기록, 다음 확인 조건을 짚을 수 있는지 살펴보세요.</p>
      <button onclick={() => example('delivery', 0)}>예정액이 줄면 가설을 바로 거둬야 할까?<ChevronRight size={16}/></button>
      <button onclick={() => example('issue', 0)}>인증은 끝났는데 무엇이 남았을까?<ChevronRight size={16}/></button>
      <button onclick={() => example('broadcast', 1)}>같은 방송을 옮긴 두 자료는 별개 근거일까?<ChevronRight size={16}/></button>
      <button onclick={() => example('method', 2)}>이 분석법을 다른 기업에도 써도 될까?<ChevronRight size={16}/></button>
      {#if current}
        <b>현재 항목 · {current.company}</b>
        <p>{current.reference}</p>
      {/if}
      <b>화면에서 시험 중인 부분</b>
      <p>상단 메뉴 배치, 북마크, 목록과 상세를 나란히 보는 방식은 디자인 제안이에요. 지식 하위 메뉴는 관련 예시를 모아 보여 줘요. 실제 저장과 AI 분석은 실행하지 않아요.</p>
    </div>
  </dialog>
  <dialog bind:this={add} aria-label="자료 등록">
    <div class="dialog-head"><h2>자료 등록</h2><button class="icon" aria-label="등록 닫기" onclick={() => add.close()}><X size={20}/></button></div>
    <p class="caption">시안에서는 아래 예시 자료만 추가할 수 있어요. 새로고침하면 초기화돼요.</p>
    <div class="excerpt">
      <b><Mark id={sample.mark} size={24}/>{sample.evidence[0].location}</b>
      <blockquote>{sample.evidence[0].text.split('\n')[0]}<br/><mark>{sample.evidence[0].highlight}</mark><br/>{sample.evidence[0].text.split('\n')[2]}</blockquote>
    </div>
    <button class="primary" onclick={addSample} disabled={added}>{added ? '이미 등록한 예시 자료예요' : '검토할 후보에 추가'}</button>
  </dialog>

  {#if notice}
    <div role="status" class="notice">
      {notice}
      {#if undo}<button onclick={() => { undo?.(); notice = ''; }}>되돌리기</button>{/if}
    </div>
  {/if}
</div>
