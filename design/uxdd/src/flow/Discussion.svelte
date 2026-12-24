<script lang="ts">
  import { tick, untrack, type Snippet } from 'svelte';
  import { desk, editable, liveLabel, stockNames, editionLabel, type Thread, type Navigate } from './desk.svelte';
  import { tape } from './tape.svelte';
  import { bookFor,planFor } from './portfolio';
  import RevisionPanel from './RevisionPanel.svelte';
  import StrategyEditor from './StrategyEditor.svelte';
  import Conditions from './Conditions.svelte';
  let {go,thread,afterReply}:{go:Navigate;thread?:Thread;afterReply?:Snippet}=$props();
  let question=$state('');
  let subject=$state(untrack(()=>thread?.subject??'한빛전력'));
  let owner=$state(untrack(()=>thread?.account??''));
  let source=$state(untrack(()=>thread?.source??''));
  let account=$derived(desk.ownedBook(owner));
  let evidence=$derived(desk.findSource(source));
  let edition=$derived(thread?.edition??'');
  let context=$derived([subject,edition?editionLabel(edition):liveLabel(tape.current),account?.name??'계좌 정보 제외']);
  let last:HTMLElement;
  let reply=$state(false);
  let autofill=$state(true);
  function switchScope(company:string,id:string,ref:string){
    autofill=false;
    if(thread){
      const t=desk.begin(company,id,ref,edition);
      if(thread.subject===company&&thread.source===ref)t.clip=thread.clip;
      if(!thread.account && id && thread.subject===company && ref===thread.source){
        t.topic=thread.topic;
        t.version=thread.version;
      }
      go(t.id);
    }else {subject=company; owner=id;source=ref;question=''}
  }
  async function send(){
    if(!question.trim())return;
    const names=stockNames.filter(n=>question.includes(n));
    const target=autofill&&!source&&names.length===1?names[0]:subject;
    const t=thread??desk.begin(target,owner,source,edition||tape.capture(tape.current));
    desk.answer(t,question.trim());
    question='';
    if(!thread)go(t.id);
    else {reply=true;await tick();last?.scrollIntoView({block:'nearest'})}
  }
</script>
<section class="talk">
  <div class="badges">
    <span>{context[1]}</span>
    {#if thread?.isolated}
      <span>{subject}</span><span>계좌 정보 제외</span>
    {:else}
    <select aria-label="상담 대상" class="pick" value={subject} onchange={e=>switchScope(e.currentTarget.value,owner,'')}>
      {#each [...new Set([subject,'시장',...stockNames])] as name}<option>{name}</option>{/each}
    </select>
    <select aria-label="상담 계좌" class="pick" value={owner} onchange={e=>switchScope(subject,e.currentTarget.value,source)}>
      <option value="">계좌 정보 제외</option>
      {#each desk.ownedBooks as b}<option value={b.id}>{b.name}</option>{/each}
    </select>
    {#if desk.sources.length}
      <select aria-label="상담 원문" class="pick" value={source} onchange={e=>{
        const id=e.currentTarget.value;
        switchScope(desk.findSource(id)?.company??subject,owner,id);
      }}>
        <option value="">원문 연결</option>
        {#each desk.sources as d}<option value={d.id}>{d.title}</option>{/each}
      </select>
    {/if}
    {#if !desk.blank && !owner}<button onclick={()=>switchScope(subject,'manual',source)}>+ 연습 계좌 연결</button>{/if}
    {/if}
  </div>
  {#if thread?.topic && thread.version}
    <button class="flat blue" onclick={()=>{
      desk.selectedVersion={topic:thread!.topic!,version:thread!.version!};
      go(thread!.topic!);
    }}>가설 v{thread.version} · {desk.issueFor(thread)?.question} ›</button>
  {/if}
  {#if thread?.clip&&!evidence}<p class="muted">{thread.clip.location} · {thread.clip.title}</p>{/if}
  {#if evidence}<button class="flat blue" onclick={()=>go(source)}>{evidence.title} · {evidence.location} ›</button>{/if}
  {#if account}
    <div class="contextline">
      <button class="flat blue" onclick={()=>go(bookFor(owner))}>{account.name} · {account.positions.map(([n,q])=>n+' '+q+'주').join(' · ')||'보유 종목 없음'} ›</button>
      <button class="flat" onclick={()=>go(planFor(owner))}>운영 전략 · {desk.plan(owner)?.title??'미설정'} ›</button>
    </div>
  {/if}
  {#each thread?.turns??[] as turn}
    <p class="bubble">{turn.question}</p>
    <article class="reply">
      <small>인베스트 키친 · 모의 답변 · {editionLabel(edition)}</small>
      <p class="excerpt">{turn.reply}</p>
      {#if turn.method!=='제품 기본'}<p>점검 질문 · {turn.method==='참여 폭 점검 v1'?'상위 10개를 제외해도 과반이 상승했나?':turn.method}</p>{/if}
    </article>
  {/each}
  <div bind:this={last} aria-live="polite">{#if reply}<small>답변 {thread?.turns.length}건</small>{/if}</div>
  {#if afterReply}{@render afterReply()}{/if}
  {#if thread && thread.turns.length}
    <details><summary>사용한 지식과 제외 범위</summary>
      <p>{editionLabel(edition)} · {evidence?.title??thread.clip?.title??'추가 원문 없음'} · {account?.name??'계좌 정보 제외'}</p>
      {#if edition&&edition!=='none'}
        <button class="flat blue" onclick={()=>go(edition.startsWith('quote-')?edition:'brief-'+edition)}>{edition.startsWith('quote-')?'대화 기준 시황 보기':'기준판 보기'} ›</button>
      {/if}
    </details>
    {#if !account}<RevisionPanel {thread} {go}/>
    {:else if editable(account)}
      <StrategyEditor book={account} {go} {thread}/>
      <Conditions book={account} {thread} {go}/>
    {/if}
  {:else if account&&editable(account)}
    <StrategyEditor book={account} {go} {thread}/>
    <Conditions book={account} {go} {thread}/>
  {/if}
  <form class="entry composer" class:persistent={!!thread} onsubmit={e=>{e.preventDefault();send()}}>
    <div class="composer-context" role="group" aria-label="현재 대화 범위">
      {#each context as label}<span>{label}</span>{/each}
    </div>
    <label>{thread?.turns.length?'이어서 질문':'질문'}
      <textarea aria-label="질문 입력" maxlength="480" rows="2" placeholder={account?'비중을 더 늘리기 전에 무엇을 확인할까?':'기존 가설에서 바뀐 점은 뭐야?'} bind:value={question}></textarea>
    </label>
    <div class="buttons">
      <button class="btn" disabled={!question.trim()}>질문 보내기</button>
      {#if account}<button class="minor" type="button" onclick={()=>{question='비중을 확대하기 전에 시장 흐름과 내 기준을 점검해 줘.';send()}}>비중 확대 전 점검</button>{/if}
      {#if thread}<button class="minor" type="button" onclick={()=>{question='이 판단의 반대 근거는 뭐야?';send()}}>반대 근거만</button>{/if}
    </div>
  </form>
</section>

<style>
  .composer.persistent{position:static;background:white;border-top:1px solid var(--rule);margin-top:16px;padding:12px 0 6px;gap:8px}
  .composer-context{display:flex;flex-wrap:wrap;gap:4px 11px;color:var(--sub);font-size:12px}
  .composer-context span:first-child{font-weight:700}
  [aria-live]{scroll-margin-bottom:140px}
</style>
