<script lang="ts">
  import { onMount, tick, untrack } from 'svelte';
  import { createApiClient } from '../../../packages/investkitchen-client/apiClient';
  import type { ApiTransport, InvestKitchenSession, SessionCredentials } from '../../../packages/investkitchen-client/apiClient';
  import type { MarketEdition } from '../../../packages/investkitchen-client/marketEdition';
  import { createBrowserTransport } from './browserTransport';
  import { createExampleTransport } from './exampleTransport';
  import { exampleDate, exampleMode, href, marketDate, menu, phases, readRoute } from './routes';
  import type { MarketView, Route } from './routes';
  import Edition from './Edition.svelte';
  import MarketImport from './MarketImport.svelte';
  import WebAccounts from './WebAccounts.svelte';
  import WebKnowledge from './WebKnowledge.svelte';
  import WebInterest from './WebInterest.svelte';
  import WebSearch from './WebSearch.svelte';
  import ChatContext from './ChatContext.svelte';
  import type { Context } from './ChatContext.svelte';
  import { isObject } from '../../../packages/investkitchen-client/researchThesis';
  import { setReviewOwner } from './webReviews';

  let { nativeTransport }: { nativeTransport?: ApiTransport } = $props();
  const example = untrack(() => !nativeTransport && exampleMode());
  const api = createApiClient(untrack(() => nativeTransport ?? (example ? createExampleTransport() : createBrowserTransport())));
  const entry = location.pathname;
  const defaultDate = example ? exampleDate : marketDate();
  const sessionMessages: Record<string, string> = {
    'login-required': '사용자와 암호를 확인하세요.',
    forbidden: '세션 요청이 거절되었습니다. 연결을 다시 확인하세요.',
    'api-error': '로컬 서비스에 연결할 수 없습니다.',
  };
  const readMessages: Record<string, string> = {
    forbidden: '이 사용자에게 시장판 읽기 권한이 없습니다.',
    'not_published': '선택한 거래일과 시점에 발행된 판이 없습니다.',
    'unavailable-edition': '이 범위에서 저장판을 찾을 수 없습니다.',
    delayed: '저장판 조회가 지연되고 있습니다. 잠시 뒤 다시 시도하세요.',
    disconnected: '로컬 서비스에 연결할 수 없습니다. 서버를 실행한 후 다시 시도하세요.',
    invalid: '저장판 응답을 확인할 수 없습니다.',
    'not-supported': '마감판 자료는 아직 제공되지 않습니다.',
  };

  let route = $state(readRoute(location.hash));
  let session = $state<InvestKitchenSession>();
  let health = $state<{ port: number; sample: boolean }>();
  let sessionStatus = $state(example ? 'example' : 'checking');
  let sessionMessage = $state('');
  let busy = $state(false);
  let sessionChannel: BroadcastChannel | undefined;
  let recheckPending = false;
  let subject = $state('');
  let password = $state('');
  let query = $state('');
  let searchOpen = $state(false);
  type InterestItem = { market: string; symbol: string; name: string; theme: string };
  let interestPrefill = $state<InterestItem>();
  const contexts = new Map<string, Context>();
  let draft = $state('');
  let retry = $state(0);
  let editionView = $state<{ key: string; edition?: MarketEdition; issue?: string }>({ key: '' });
  const queryDate = $derived(route.date ?? defaultDate);
  const canRead = $derived(example || (sessionStatus === 'ready' && Boolean(session)));
  const workKey = $derived(JSON.stringify([route.page, route.phase, route.edition, queryDate, retry, session?.subject]));
  const loaded = $derived(canRead && editionView.key === workKey ? editionView : undefined);
  const edition = $derived(loaded?.edition);
  const date = $derived(route.date ?? edition?.trade_date ?? defaultDate);
  const candidate = $derived(edition?.candidates.find((item) => item.candidate_id === route.candidate));
  const phaseLabel = $derived(phases.find(([key]) => key === route.phase)?.[1] ?? '최신 시점');
  const title = $derived(menu.find(([key]) => key === route.page)?.[1] ??
    (route.page === 'status' ? '연결 상태' : '설정'));
  const pinnedRoute: Route = $derived({ ...route, page: 'today' });
  const context = $derived(route.context && contexts.get(route.context.ref));
  const canSearch = $derived(canRead && !example && session?.permissions.includes('watchlist.read'));
  const canTrack = $derived(Boolean(session?.permissions.includes('watchlist.update')));
  const normalized = $derived(query.trim().toLocaleLowerCase());
  const matches = (value: string) => value.toLocaleLowerCase().includes(normalized);
  const foundMenus = $derived(normalized ? menu.filter(([, label]) => matches(label)) : []);
  const foundCandidates = $derived(normalized ? edition?.candidates.filter((item) =>
    matches(item.name + ' ' + item.candidate_id)) ?? [] : []);
  const foundSources = $derived(normalized ? edition?.sources.filter((item) =>
    matches(item.title + ' ' + item.publisher)) ?? [] : []);

  function clearContent() {
    setReviewOwner();
    editionView = { key: '' };
    draft = '';
    query = '';
    searchOpen = false;
    interestPrefill = undefined;
    contexts.clear();
  }

  async function updateSession(operation: 'status' | 'login' | 'refresh' | 'logout', credentials?: SessionCredentials) {
    if (busy) return;
    busy = true;
    sessionMessage = '';
    const signal = AbortSignal.timeout(10_000);
    try {
      if (operation === 'logout') {
        clearContent();
        session = undefined;
        sessionStatus = 'checking';
        const result = await api.logout(signal);
        if (result.kind === 'ready') {
          sessionStatus = 'login-required';
          sessionChannel?.postMessage('changed');
        } else {
          sessionStatus = 'logout-failed';
          sessionMessage = '로그아웃을 완료하지 못했습니다.';
        }
        return;
      }
      if (operation === 'status') {
        clearContent();
        session = undefined;
        sessionStatus = 'checking';
      }
      if (operation === 'status' || operation === 'login') {
        const connection = await api.health(signal);
        if (connection.kind !== 'ready' || (!nativeTransport && connection.data.port !== Number(location.port))) {
          clearContent();
          health = undefined;
          session = undefined;
          sessionStatus = 'disconnected';
          sessionMessage = '로컬 서비스에 연결할 수 없습니다.';
          return;
        }
        health = connection.data;
      }
      const result = await api.session(operation, signal, credentials);
      if (result.kind === 'ready') {
        setReviewOwner(result.data.subject);
        session = result.data;
        sessionStatus = 'ready';
        if (operation === 'login') sessionChannel?.postMessage('changed');
      } else {
        clearContent();
        session = undefined;
        sessionStatus = result.kind;
        if (result.kind === 'api-error' && !result.status) health = undefined;
        sessionMessage = sessionMessages[result.kind] ?? '세션을 확인할 수 없습니다.';
        if (result.kind === 'login-required' && operation !== 'login') {
          sessionMessage = operation === 'refresh' ? '세션이 만료되었습니다. 다시 로그인하세요.' : '';
        }
        if (result.kind === 'api-error' && result.status) {
          sessionMessage = '로컬 서비스가 세션 요청을 처리하지 못했습니다.';
        }
        if (result.kind === 'api-error' && result.status === 429) {
          sessionMessage = '로그인 시도가 많습니다. 잠시 뒤 다시 시도하세요.';
        }
      }
    } finally {
      busy = false;
      if (recheckPending) {
        recheckPending = false;
        void updateSession('status');
      }
    }
  }

  function recheckSession() {
    clearContent();
    session = undefined;
    sessionStatus = 'checking';
    if (busy) recheckPending = true;
    else void updateSession('status');
  }

  function login(event: SubmitEvent) {
    event.preventDefault();
    const credentials = { subject: subject.trim(), password };
    password = '';
    void updateSession('login', credentials);
  }

  function updateRoute() {
    route = readRoute(location.hash);
    searchOpen = false;
    if (example) query = '';
    draft = '';
  }

  onMount(() => {
    updateRoute();
    const unsubscribe = api.onSessionLost(() => {
      clearContent();
      session = undefined;
      sessionStatus = 'login-required';
      sessionMessage = '세션이 만료되었습니다. 다시 로그인하세요.';
    });
    if (!example) {
      sessionChannel = new BroadcastChannel('investkitchen-web-session');
      sessionChannel.onmessage = recheckSession;
      void updateSession('status');
    }
    return () => {
      unsubscribe();
      sessionChannel?.close();
      sessionChannel = undefined;
    };
  });

  function restore(event: PageTransitionEvent) {
    if (event.persisted && !example) recheckSession();
  }

  $effect(() => {
    if (!session || sessionStatus !== 'ready') return;
    const expiry = session.expires_at;
    const timer = setTimeout(() => {
      clearContent();
      session = undefined;
      sessionStatus = 'login-required';
      sessionMessage = '세션이 만료되었습니다. 다시 로그인하세요.';
    }, Math.max(0, expiry * 1000 - Date.now()));
    return () => clearTimeout(timer);
  });

  async function load(current: Route, tradeDate: string, key: string, signal: AbortSignal) {
    const showIssue = (issue: string) => { if (!signal.aborted) editionView = { key, issue }; };
    let editionId = current.edition;
    let selectedKind = current.phase;
    if (!editionId) {
      if (current.phase === 'close') return showIssue('not-supported');
      const selection = await api.findEdition({ market: 'KR', trade_date: tradeDate, kind: current.phase }, signal);
      if (signal.aborted) return;
      if (selection.kind !== 'ready') {
        return showIssue(selection.kind === 'api-error'
          ? selection.status === 503 ? 'delayed' : selection.status ? 'invalid' : 'disconnected'
          : selection.kind);
      }
      if (selection.data.status === 'not_published') return showIssue('not_published');
      editionId = selection.data.edition_id;
      selectedKind = selection.data.kind;
    }
    const detail = await api.getEdition(editionId, '', signal);
    if (signal.aborted) return;
    if (detail.kind !== 'ready') {
      return showIssue(detail.kind === 'api-error'
        ? detail.status === 503 ? 'delayed' : detail.status ? 'invalid' : 'disconnected'
        : detail.kind);
    }
    if (detail.edition.market !== 'KR' ||
        ((!current.edition || current.date) && detail.edition.trade_date !== tradeDate) ||
        (selectedKind !== undefined && detail.edition.kind !== selectedKind)) return showIssue('invalid');
    editionView = { key, edition: detail.edition };
  }

  $effect(() => {
    const key = workKey;
    const selected = untrack(() => route);
    if (!canRead || (selected.page !== 'today' && !(selected.page === 'chat' && selected.edition))) return;
    if (untrack(() => loaded?.edition)) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]);
    signal.addEventListener('abort', () => {
      if (!controller.signal.aborted) editionView = { key, issue: 'disconnected' };
    }, { once: true });
    void load(selected, queryDate, key, signal).finally(() => {
      controller.abort();
    });
    return () => controller.abort();
  });

  function selectDate(event: Event) {
    const selected = (event.currentTarget as HTMLInputElement).value;
    if (selected) location.hash = href({ page: 'today', date: selected, phase: route.phase });
  }

  function marketLink(page: 'today' | 'chat', id: string, candidateId?: string) {
    const { materials, comparison, source } = route;
    return href({
      page, date, phase: route.phase, edition: id, candidate: candidateId,
      materials: candidateId ? true : materials ?? (route.candidate ? true : undefined), comparison, source,
    });
  }

  function detailLink(editionId: string, candidateId?: string) {
    return href({ page: 'today', edition: editionId, candidate: candidateId, materials: candidateId ? true : undefined });
  }

  function interestLink(item: InterestItem) {
    if (!canTrack) return;
    interestPrefill = item;
    searchOpen = false;
    location.hash = href({ page: 'interest' });
  }

  function contextLink(kind: Context['kind'], ref: string, version?: number, excerpt?: string) {
    const known = [...contexts].find(([, item]) => item.kind === kind && item.ref === ref &&
      item.version === version && item.excerpt === excerpt);
    const opaque = known?.[0] ?? 'ctx-' + crypto.randomUUID();
    if (!known) contexts.set(opaque, { kind, ref, version, excerpt });
    return href({ page: 'chat', context: { kind, ref: opaque, version } });
  }

  async function original(current: MarketEdition, signal: AbortSignal) {
    const result = await api.localRead(`/api/v1/market-editions/${current.edition_id}/original`,
      (value): value is { body_markdown: string } => isObject(value) && value.status === 'ok' &&
      value.edition_id === current.edition_id && value.revision === current.revision &&
      typeof value.body_markdown === 'string', signal);
    return result.kind === 'ready' ? result.data.body_markdown : undefined;
  }

  function updateMarketView(change: MarketView) {
    if (!edition) return;
    const current = edition;
    const next = { ...route, ...change, date, edition: current.edition_id };
    history.replaceState(history.state, '', href(next));
    route = next;
    editionView = { key: workKey, edition: current };
  }

  function showSource(id: string) {
    query = '';
    updateMarketView({ source: id });
  }

  $effect(() => {
    if (route.page !== 'today' || !edition) return;
    const source = route.source && edition.sources.some((item) => item.source_id === route.source);
    const target = source ? 'source-' + route.source : route.candidate ? 'candidate-' + route.candidate : undefined;
    if (!target) return;
    let active = true;
    void tick().then(() => { if (active) document.getElementById(target)?.focus(); });
    return () => { active = false; };
  });
</script>

<svelte:window onhashchange={updateRoute} onpageshow={restore} />

<div class="layout">
  <aside class="sidebar">
    <a class="brand" href="#/today" aria-label="인베스트 키친 오늘">
      <span class="brand-mark" aria-hidden="true">IK</span>
      <span>인베스트 키친</span>
    </a>
    <nav aria-label="주 메뉴">
      {#each menu as [page, label]}
        <a href={href({ page })} aria-current={route.page === page ? 'page' : undefined}>{label}</a>
      {/each}
    </nav>
    <nav class="side-footer" aria-label="서비스 메뉴">
      <a href="#/status" aria-current={route.page === 'status' ? 'page' : undefined}><span class="dot" class:active={Boolean(health) || example}></span> 연결 상태</a>
      <a href="#/settings" aria-current={route.page === 'settings' ? 'page' : undefined}>설정</a>
    </nav>
  </aside>

  <div class="workspace">
    <header class="global">
      <div class="search">
        <label class="sr-only" for="search">통합 검색</label>
        <input type="search" id="search" placeholder={canSearch ? '종목·테마 검색' : '메뉴, 열린 판의 종목·출처 검색'}
          maxlength="200" bind:value={query} onfocus={() => searchOpen = true} oninput={() => searchOpen = true}
          onkeydown={(event) => { if (event.key === 'Escape') searchOpen = false; }} />
        {#if canSearch}
          <section class="search-results" aria-label="검색 결과" hidden={!searchOpen || !normalized}>
            <WebSearch {api} {query} {detailLink} {interestLink} canWrite={canTrack} />
          </section>
        {:else if normalized}
          <section class="search-results" aria-label="검색 결과">
            {#each foundMenus as [page, label]}<a href={href({ page })} onclick={() => query = ''}>{label}</a>{/each}
            {#if edition}
              {#each foundCandidates as item}
                <a href={marketLink('today', edition.edition_id, item.candidate_id)} onclick={() => query = ''}>{item.name}</a>
              {/each}
              {#if route.page === 'today'}
                {#each foundSources as item}<button onclick={() => showSource(item.source_id)}>{item.title}</button>{/each}
              {/if}
            {/if}
            {#if !foundMenus.length && !foundCandidates.length && !(route.page === 'today' && foundSources.length)}
              <p>검색 결과가 없습니다.</p>
            {/if}
          </section>
        {/if}
      </div>
      {#if !nativeTransport && !import.meta.env.DEV}<a class="mode" href={example ? entry : entry + '?mode=example'}>{example ? '제품 모드' : '예시 보기'}</a>{/if}
    </header>

    <main id="main">
      <div class="page-header">
        <h1>{title}</h1>
        <span class="mode-label" class:example>{example ? '예시 · 합성 자료' : health?.sample ? '제품 · 합성 시험 자료' : '제품 · 로컬 저장소'}</span>
      </div>

      {#if route.page === 'settings' || route.page === 'status'}
        <section class="panel">
          <h2>{route.page === 'settings' ? '로컬 세션' : 'Windows 로컬 서비스'}</h2>
          {#if example}<p>예시 모드에서는 로컬 서비스에 요청을 보내지 않습니다.</p>
          {:else if session && sessionStatus === 'ready'}
            <p>연결됨 · 127.0.0.1:{health?.port} · {session.subject}</p>
            <p>시장판 권한 · {session.permissions.includes('market_edition.read') ? '읽기' : '없음'}</p>
            <p>세션 만료 · <time datetime={new Date(session.expires_at * 1000).toISOString()}>{new Date(session.expires_at * 1000).toLocaleTimeString('ko-KR')}</time></p>
          {:else}<p>{sessionStatus === 'checking' ? '연결 확인 중' : sessionStatus === 'login-required' ? '로그인 필요' : sessionMessage}</p>{/if}
          {#if !example}
            <div class="actions">
              {#if session}
                {#if route.page === 'status'}
                  <button disabled={busy} onclick={() => updateSession('status')}>연결 다시 확인</button>
                {/if}
                <button disabled={busy} onclick={() => updateSession('refresh')}>세션 갱신</button>
                <button disabled={busy} onclick={() => updateSession('logout')}>로그아웃</button>
              {:else if sessionStatus === 'logout-failed'}
                <button disabled={busy} onclick={() => updateSession('logout')}>로그아웃 다시 시도</button>
              {:else}
                <button disabled={busy} onclick={() => updateSession('status')}>연결 다시 확인</button>
              {/if}
            </div>
          {/if}
        </section>
      {/if}

      {#if !canRead && !example && sessionStatus !== 'logout-failed'}
        <section class="panel login" aria-labelledby="login-heading">
          {#if sessionStatus === 'checking'}<p role="status">세션 확인 중…</p>
          {:else}
            <h2 id="login-heading">로컬 로그인</h2>
            {#if sessionMessage}<p role="alert">{sessionMessage}</p>{/if}
            <form onsubmit={login}>
              <label>사용자 <input bind:value={subject} autocomplete="username" required maxlength="128" /></label>
              <label>암호 <input type="password" bind:value={password} autocomplete="current-password" required maxlength="512" /></label>
              <button class="primary" disabled={busy}>로그인</button>
            </form>
          {/if}
        </section>
      {:else if sessionStatus === 'logout-failed' && route.page !== 'status' && route.page !== 'settings'}
        <section class="panel">
          <p role="alert">{sessionMessage}</p>
          <button disabled={busy} onclick={() => updateSession('logout')}>로그아웃 다시 시도</button>
        </section>
      {:else if canRead && route.page === 'today'}
        {#if session?.permissions.includes('market_edition.import')}<MarketImport {api} />{/if}
        <div class="today-controls">
          <nav class="phases" aria-label="시장 시점">
            <a href={href({ page: 'today', date })} aria-current={!route.phase ? 'page' : undefined}>최신</a>
            {#each phases as [key, label]}
              <a href={href({ page: 'today', date, phase: key })} aria-current={route.phase === key ? 'page' : undefined}>{label}</a>
            {/each}
          </nav>
          <label class="date">거래일 <input type="date" value={date} onchange={selectDate} /></label>
        </div>
        {#if edition}
          <Edition {edition} selected={candidate?.candidate_id} view={route} updateView={updateMarketView}
            loadEdition={(id, signal) => api.getEdition(id, '', signal)}
            loadOriginal={example ? undefined : (signal) => original(edition!, signal)}
            link={(page, id) => marketLink(page, edition!.edition_id, id)} />
          {#if candidate && canTrack}
            <div class="actions"><button onclick={() => interestLink({ market: edition?.market ?? 'KR',
              symbol: candidate!.candidate_id, name: candidate!.name, theme: edition?.themes?.length === 1 ? edition.themes[0] : '' })}>
              관심에 추가</button></div>
          {/if}
        {:else if loaded?.issue}
          <section class="panel empty">
            <h2>{phaseLabel} 시장판</h2>
            <p role="status">{readMessages[loaded.issue] ?? '시장판을 읽을 수 없습니다.'}</p>
            {#if loaded.issue === 'disconnected' || loaded.issue === 'delayed' || loaded.issue === 'invalid'}
              <button onclick={() => retry += 1}>다시 조회</button>
            {/if}
            {#if route.edition}<a href={href({ page: 'today', phase: route.phase, date })}>최신 판 확인</a>{/if}
          </section>
        {:else}<p role="status">저장판 확인 중…</p>{/if}
      {:else if canRead && route.page === 'chat'}
        <section class="panel chat">
          <h2>{candidate ? '종목 상담' : route.edition ? '장세 질문' : '새 대화'}</h2>
          <a class="return" href={href(pinnedRoute)}>← {route.edition ? '저장판으로 돌아가기' : '오늘로 돌아가기'}</a>
          {#if route.edition && !edition}
            <p role="status">{loaded?.issue ? readMessages[loaded.issue] ?? '저장판을 읽을 수 없습니다.' : '저장판 확인 중…'}</p>
            {#if loaded?.issue === 'disconnected' || loaded?.issue === 'delayed'}
              <button onclick={() => retry += 1}>다시 조회</button>
            {/if}
          {:else if route.candidate && !candidate}
            <p role="status">저장판에 해당 종목이 없습니다.</p>
          {:else}
            {#if edition}
              <dl class="metadata context">
                <div><dt>저장판</dt><dd>{edition.title} · 개정 {edition.revision}</dd></div>
                <div><dt>판 ID</dt><dd class="identifier">{edition.edition_id}</dd></div>
                <div><dt>기준 시각</dt><dd><time datetime={edition.source_cutoff_at}>{edition.source_cutoff_at}</time></dd></div>
                {#if candidate}<div><dt>종목</dt><dd>{candidate.name} · {candidate.candidate_id}</dd></div>{/if}
              </dl>
              <a href="#/chat" onclick={() => { draft = ''; }}>문맥 해제</a>
            {:else if route.context}
              {#if context}<ChatContext {api} {context} {example} />
              {:else}<p>이 탭에서 원래 화면의 문맥을 다시 선택하세요.</p>{/if}
              <a href="#/chat" onclick={() => { draft = ''; }}>문맥 해제</a>
            {/if}
            <label class="composer">질문 초안 <textarea placeholder={candidate ? candidate.name + '에 대해 묻기' : '시장에 대해 묻기'} bind:value={draft}></textarea></label>
            <p class="muted">모델 연결과 대화 전송은 준비 중입니다.</p>
          {/if}
        </section>
      {:else if canRead && !example && route.page === 'interest'}
        {#if canSearch}<WebInterest {api} canWrite={canTrack} prefill={interestPrefill}
          findEdition={(symbol) => { query = symbol; searchOpen = true; document.getElementById('search')?.focus(); }} />
        {:else}<p>관심 목록을 읽을 권한이 없습니다.</p>{/if}
      {:else if canRead && !example && route.page === 'accounts'}
        <WebAccounts {api} contextLink={(target) => contextLink('account', target)} />
      {:else if canRead && session && !example && (route.page === 'knowledge' || route.page === 'research')}
        {#key route.page}<WebKnowledge {api} mode={route.page} permissions={session.permissions} {contextLink} />{/key}
      {:else if canRead && example && (route.page === 'accounts' || route.page === 'research' || route.page === 'knowledge')}
        <section class="panel">
          {#if route.page === 'accounts'}<a href={contextLink('account', 'example-account')}>합성 계좌로 대화</a>
          {:else if route.page === 'research'}<a href={contextLink('thesis', 'example-thesis', 1)}>합성 가설 1판으로 대화</a>
          {:else}<a href={contextLink('source', 'example-source', undefined, 'example-span')}>합성 원문 구간으로 대화</a>{/if}
        </section>
      {:else if canRead && route.page !== 'settings' && route.page !== 'status'}
        <section class="panel empty">
          <h2>{title}</h2>
          <p>이 메뉴의 데이터 연결은 준비 중입니다.</p>
          <a href="#/today">오늘로 돌아가기</a>
        </section>
      {/if}
    </main>
  </div>
</div>
