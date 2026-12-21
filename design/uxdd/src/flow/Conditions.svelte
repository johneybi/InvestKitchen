<script lang="ts">
  import { desk, closing, price, editable, stockNames, editionLabel, type Thread, type Navigate, type Observation } from './desk.svelte';
  import { planFor, summary, weight, type Book, type Stock } from './portfolio';
  import { personal } from './personal.svelte';
  import { untrack } from 'svelte';
  let {book,thread,go,review=false,symbol}:{book?:Book;thread?:Thread;go:Navigate;review?:boolean;symbol?:Stock}=$props();
  let owner=$derived(book??desk.ownedBook(desk.selected));
  let showAll=$derived(!book&&!desk.selected&&desk.ownedBooks.length>0);
  let targetBooks=$derived(book?[book]:owner?[owner]:desk.ownedBooks);
  let conditions=$derived(desk.observations.filter(o=>targetBooks.some(b=>b.id===o.account)&&(!symbol||o.stock===symbol)));
  let strategyRows=$derived(!book?targetBooks.flatMap(b=>{
    const plan=desk.plan(b.id);
    if(!plan)return [];
    const sum=summary([b]);
    const amt=sum.allocation.find(a=>a.name===plan.sector)?.amount??0;
    const missing=personal.variant==='일부 계좌 미수신'&&b.id==='manual';
    const current=missing?'계좌 미수신':personal.variant==='평가 자료 없음'||!sum.total?'비중 미확인':'참고 비중 '+weight(amt,sum.total);
    return [{book:b,plan,current}];
  }):[]);
  let stock=$state<Stock>(untrack(()=>symbol??stockNames.find(s=>s===thread?.subject)??book?.positions[0]?.[0]??'한빛전력'));
  let amount=$state<number|undefined>(100000);
  let direction=$state<Observation['direction']>('이상');
  let reason=$state('');
  let editing=$state(false);
  let preview=$state(false);
  let duplicate=$derived(conditions.some(c=>c.price===amount&&c.direction===direction&&c.stock===stock));
  let valid=$derived(amount && Number.isSafeInteger(amount)&&amount>0&&reason.trim()&&!duplicate);
  function approve(){
    if(!owner||!editable(owner)||!valid||!preview||!amount)return;
    const topic=thread?.subject===stock?thread.topic??'':'';
    desk.observations.push({account:owner.id,stock,price:amount,direction,reason:reason.trim(),
      thread:thread?.id??'',topic,version:topic?(thread?.version??desk.versions[topic]?.length??0):0,edition:thread?.edition??(desk.ready?desk.today:'none')});
    desk.selected=owner.id;
    editing=preview=false;
    reason='';
  }
</script>
<section class="block">
  <div class="titleline"><h2>{review?'계좌별 확인 조건':desk.today==='next'?'12월 16일 확인 결과':'12월 16일 확인할 조건'}</h2>
    {#if !book}
      <select class="pick" aria-label="조건 확인 계좌" bind:value={desk.selected}>
        <option value="">전체 계좌 ({desk.ownedBooks.length}개)</option>
        {#each desk.ownedBooks as a}<option value={a.id}>{a.name}</option>{/each}
      </select>
    {/if}
  </div>
  {#if owner || showAll}
    {#if !book&&owner&&!editable(owner)}<p class="muted">읽기 전용 계좌</p>{/if}
    {#each conditions as c}
      {@const observed=closing[c.stock]}
      {@const verdict=observed===undefined?'미확인':(c.direction==='이상'?observed>=c.price:observed<c.price)?'충족':'미충족'}
      {@const accName=desk.ownedBook(c.account)?.name}
      <div class="checkline">
        <strong>{#if showAll&&accName}{accName} · {/if}{c.stock} · 12.15 종가 {price(c.price)} {c.direction}</strong>
        <p>{c.reason}</p>
        {#if desk.today==='next'}
          <p><b>{verdict}</b> · {observed===undefined?'확정 종가 미제공':price(observed)+' · 12.15 15:35 합성 종가 집계'}</p>
        {:else}<small>승인됨 · {editionLabel(c.edition)} · 12.16 확인 예정</small>{/if}
        <div class="buttons">
          {#if c.topic}<button class="flat blue" onclick={()=>{desk.selectedVersion={topic:c.topic,version:c.version};go(c.topic)}}>가설 v{c.version} 보기</button>{/if}
          {#if c.thread}<button class="flat blue" onclick={()=>go(c.thread)}>당시 상담</button>{/if}
          {#if !book}<button class="flat blue" onclick={()=>go(planFor(c.account))}>운영 전략</button>
          {:else if thread}<button class="flat blue" onclick={()=>go(planFor(c.account))}>계좌에서 보기</button>{/if}
        </div>
      </div>
    {:else}
      {#if !strategyRows.length}<p class="muted">등록한 조건이 없습니다.</p>{/if}
    {/each}
    {#if strategyRows.length}
      {#each strategyRows as row (row.book.id)}
        <div class="checkline">
          <strong>{row.book.name} · {row.plan.sector} 비중 {row.plan.threshold}% {row.plan.direction} 재검토</strong>
          <p>{row.plan.title} · {row.current} · {row.plan.review} 기준 판정 대기</p>
          <div class="buttons">
            <button class="flat blue" onclick={()=>go(planFor(row.book.id))}>운영 전략 보기 ›</button>
          </div>
        </div>
      {/each}
    {/if}
  {:else if !desk.ownedBooks.length}
    <button class="minor" onclick={()=>go('register')}>수동 계좌 만들기</button>
  {/if}
  {#if book && editable(book) && !review && desk.today!=='next'}
    {#if editing}
      {#if preview}
        <div class="message">
          <h3>{book.name} · {stock}</h3>
          <p>12월 15일 확정 종가 {price(amount??0)} {direction} · 12월 16일 확인</p>
          <p>{reason}</p>
          <div class="buttons"><button class="minor" onclick={()=>preview=false}>다시 편집</button>
          <button class="btn" onclick={approve}>관찰 조건 승인 · 예시</button></div>
        </div>
      {:else}
        <form class="entry" onsubmit={e=>{e.preventDefault();if(valid)preview=true}}>
          <div class="fields">
            {#if !symbol}<label>종목<select bind:value={stock}>{#each stockNames as n}<option>{n}</option>{/each}</select></label>{/if}
            <label>12.15 확정 종가 (원)<input type="number" min="1" required bind:value={amount}/></label>
            <label>비교 기준<select bind:value={direction}><option>이상</option><option>미만</option></select></label>
          </div>
          <label>확인 이유<input bind:value={reason} maxlength="150" required/></label>
          {#if duplicate}<p>같은 조건이 이미 있습니다.</p>{/if}
          <button class="btn" disabled={!valid}>조건 검토</button>
        </form>
      {/if}
      <button class="flat" onclick={()=>{editing=preview=false}}>취소</button>
    {:else}<button class="minor" onclick={()=>editing=true}>관찰 조건 추가</button>{/if}
  {/if}
</section>
