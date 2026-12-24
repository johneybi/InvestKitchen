<script lang="ts">
  import {desk, type Navigate, type Thread} from './desk.svelte';
  import {stocks, summary, money, planFor, type Book, type Strategy} from './portfolio';
  let {book,thread,go}:{book:Book;thread?:Thread;go:Navigate}=$props();
  const sectors=[...new Set(Object.values(stocks).map(s=>s[0])),'현금'];
  let active=$derived(desk.plan(book.id));
  let draft=$derived(desk.drafts[book.id]);
  let entry=$state<Strategy>();
  let comparing=$state(false);
  function edit(){
    entry={...(draft?.plan??active??{title:'',policy:'',sector:'전력기기',threshold:25,direction:'이상',review:'12월 15일 마감'})};
    comparing=false;
  }
  function save(e:SubmitEvent){
    e.preventDefault();
    if(!entry?.title.trim()||!entry.policy.trim())return;
    desk.drafts[book.id]={plan:{...entry},thread:thread?.id??draft?.thread??'',
      snapshot:money(summary([book]).total)+' · '+desk.exposure(book,entry)};
    entry=undefined;
  }
</script>
{#if entry}
  <form class="entry" onsubmit={save}>
    <h3>{book.name} · 전략 초안</h3>
    <label>전략 이름<input required maxlength="40" bind:value={entry.title}/></label>
    <label>운용 원칙<textarea rows="2" required maxlength="400" bind:value={entry.policy}></textarea></label>
    <div class="fields">
      <label>점검 대상<select bind:value={entry.sector}>{#each sectors as s}<option>{s}</option>{/each}</select></label>
      <label>재검토 비중 (%)<input type="number" step="0.1" min="0" max="100" required bind:value={entry.threshold}/></label>
      <label>비교 기준<select bind:value={entry.direction}><option>이상</option><option>미만</option></select></label>
      <label>점검 시점<select bind:value={entry.review}><option>12월 15일 마감</option><option>주간 마감</option><option>월말</option><option>분기 말</option></select></label>
    </div>
    <div class="buttons"><button class="minor" type="button" onclick={()=>entry=undefined}>취소</button>
      <button class="btn" disabled={!entry.title.trim()||!entry.policy.trim()}>전략 초안 저장</button></div>
  </form>
{:else if draft}
  <section class="message">
    <small>저장한 초안 · 미적용</small><h3>{draft.plan.title}</h3><p>{draft.plan.policy}</p>
    <p>{draft.plan.review} · {draft.plan.sector} {draft.plan.threshold}% {draft.plan.direction}</p>
    <small>작성 당시 {draft.snapshot} / 현재 {desk.exposure(book,draft.plan)}</small>
    {#if comparing}
      <p>현재 적용 중 · {active?active.title+' · '+active.policy+' · '+active.sector+' '+active.threshold+'% '+active.direction:'미설정'}</p>
      <div class="buttons"><button class="minor" onclick={()=>comparing=false}>취소</button>
        <button class="btn" onclick={()=>{
          desk.plans[book.id]={...draft.plan};
          delete desk.drafts[book.id]; comparing=false;go(planFor(book.id));
        }}>{book.name}에 적용 · 예시</button></div>
    {:else}
      <div class="buttons">
        <button class="minor" onclick={edit}>초안 수정</button>
        <button class="btn" onclick={()=>comparing=true}>전략 변경 검토</button>
        {#if !thread}<button class="flat blue" onclick={()=>go(draft.thread||desk.begin(book.positions[0]?.[0]??'시장',book.id).id)}>대화에서 이어쓰기</button>{/if}
      </div>
    {/if}
  </section>
{:else}<button class="minor" onclick={edit}>{active?'전략 변경안 작성':'전략 초안 작성'}</button>{/if}
