<script lang="ts">
  import { chatExamples, desk, editionLabel } from './desk.svelte';
  import { tape } from './tape.svelte';
  import { people, ownerOf, bookFor, pathFor, selectedBook, type Book } from './portfolio';
  import { nav } from './navigation';
  let { briefing, area, route, go, recall, activeChat, books, entities }: {
    briefing:boolean; area: number; route: string; go: (route: string) => void;
    recall: (route: string) => void; activeChat: string; books: Book[]; entities: string[];
  } = $props();
  let filter = $state('전체');
  let query = $state('');
  let recent = $derived(desk.threads.map(t=>({
    id:t.id, sample:t.sample, kind:t.account?'계좌':desk.isMarket(t)?'장세 분석':t.sample==='chat-source'?'자료':'종목 상담',
    label:t.title??t.turns[0]?.question??t.subject+' 상담', time:editionLabel(t.edition)
  })));
  let examples = $derived(desk.blank?[]:chatExamples.filter(example=>!recent.some(item=>item.sample===example.key)));
  function matches(kind:string,label:string){
    return (filter==='전체'||filter===kind)&&label.toLowerCase().includes(query.trim().toLowerCase());
  }
  const person = $derived(ownerOf(route,books));
  const current = $derived(
    area === 2 ? (route === 'watch' ? 'watch' : 'research') :
    area === 4 && (route === 'source' || route.startsWith('doc-')) ? 'materials' :
    area === 4 && route.startsWith('entity-') ? '' : route
  );
</script>

<nav aria-label="하위 메뉴" class="sub">
  {#if area === 0}
    <button aria-current={route==='today'?'page':undefined} onclick={()=>go('today')}>홈</button>
    <button aria-current={briefing||!['today','checks','next'].includes(route)?'page':undefined} onclick={()=>go('reports')}>브리핑 <span>{tape.reports.length||''}</span></button>
    <button aria-current={route==='checks'||(!briefing&&route==='next')?'page':undefined} onclick={()=>go('checks')}>확인할 조건</button>
  {:else if area === 1}
    <button onclick={() => {query=''; filter='전체'; go('new')}}>＋ 새 대화</button>
    <label class="field"><input placeholder="대화 찾기" aria-label="대화 찾기" bind:value={query}/></label>
    <select aria-label="대화 유형" bind:value={filter}>
      {#each ['전체','종목 상담','장세 분석','계좌','자료'] as option}<option>{option}</option>{/each}
    </select>
    <div class="chat-list">
      <small>최근 대화</small>
      {#each recent.filter(item=>matches(item.kind,item.label+' '+item.time)) as item (item.id)}
        <button class="chat-row" title={item.label} aria-current={item.id===activeChat||item.sample===activeChat?'page':undefined} onclick={()=>recall(item.id)}>
          <span class="chat-title">{item.label}</span><span class="chat-meta">{item.kind} · {item.time}</span>
        </button>
      {:else}<p class="muted">일치하는 최근 대화가 없습니다.</p>{/each}
      {#if examples.some(item=>matches(item.kind,item.title))}
        <small>예시 대화</small>
        {#each examples.filter(item=>matches(item.kind,item.title)) as item (item.key)}
          <button class="chat-row" onclick={()=>recall(item.key)}>
            <span class="chat-title">{item.title}</span><span class="chat-meta">{item.kind} · 12.15 장중</span>
          </button>
        {/each}
      {/if}
    </div>
  {:else if area===3}
    {#each people.filter(p=>!desk.blank||p.id==='me') as p}
      {@const owned = books.filter(b=>b.owner===p.id)}
      <button aria-current={route===pathFor(p.id)?'page':undefined}
        aria-expanded={person===p.id} onclick={()=>go(pathFor(p.id))}>
        {p.name}<span>계좌 {owned.length}개</span>
      </button>
      {#if person===p.id}
        <div class="accounts" role="group" aria-label={p.name+' 계좌'}>
          {#each owned as b}
            <button aria-current={selectedBook(route,books)?.id===b.id?'page':undefined}
              onclick={()=>go(bookFor(b.id))}>{b.name}</button>
          {/each}
        </div>
      {/if}
    {/each}
    {#if !desk.blank}<button aria-current={route==='compare'?'page':undefined} onclick={()=>go('compare')}>사람별 비교</button>{/if}
  {:else if route.startsWith('entity-')}
    {#each ['삼성전자','한빛전력','한결반도체','새봄소재'] as company}
      {@const key='entity-'+entities.indexOf(company)}
      <button aria-current={route===key?'page':undefined} onclick={()=>go(key)}>{company}</button>
    {/each}
    <button onclick={()=>go('watch')}>관심 목록</button>
  {:else}
    {#each nav[area] as [key,name]}
      <button aria-current={current === key ? 'page' : undefined} onclick={() => go(key)}>{name}</button>
    {/each}
  {/if}
</nav>

<style>
  .sub{min-width:0;min-height:0;overflow:auto;align-content:start}
  .chat-list{min-width:0}
  .chat-list small{display:block}
  .chat-list p{margin:2px 9px 12px;font-size:12px}
  .sub .chat-row{display:grid;justify-content:stretch;text-align:left;gap:3px}
  .sub .chat-title{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-clamp:2;overflow:hidden;color:inherit;font-size:13px;font-weight:inherit}
  .sub .chat-meta{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:11px}
  .sub button {width:100%}
  .sub button span { font-size:12px; color:var(--low); font-weight:500; }
  .sub button[aria-expanded=true] {font-weight:700}
  .accounts {margin-left:18px; padding-left:5px; border-left:1px solid var(--rule)}
  .accounts button {font-size:13px}
  .sub select, .sub small { font: inherit; font-size: 13px; padding: 9px; margin: 4px 0; color:var(--low); }
  .sub select { background: white; border: 1px solid var(--rule); border-radius: 6px; }
</style>
