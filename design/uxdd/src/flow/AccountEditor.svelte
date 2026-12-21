<script lang="ts">
  import { desk, stockNames, type Navigate } from './desk.svelte';
  import { bookFor, money, summary, type Book } from './portfolio';
  import { untrack } from 'svelte';
  let {book,go}:{book?:Book;go:Navigate}=$props();
  let name=$state(untrack(()=>book?.name??''));
  let cash=$state<number|undefined>(untrack(()=>book?.cash));
  let quantities=$state(untrack(()=>stockNames.map(n=>book?.positions.find(([a])=>a===n)?.[1]??0)));
  let preview=$state(false);
  let candidate:Book=$derived({
    id:book?.id??'local-'+(desk.personal.length+1),owner:'me',name:name.trim(),
    positions:stockNames.map((s,i):Book['positions'][number]=>[s,quantities[i]]).filter(([,n])=>n>0),
    cash:cash??0,trades:[]
  });
  let snapshot=$derived(summary([candidate]));
  let duplicate=$derived(desk.books.some(b=>b.owner==='me'&&b.name===candidate.name&&b.id!==book?.id));
  let valid=$derived(!duplicate&&name.trim()&&cash!==undefined&&[cash,...quantities].every(v=>Number.isInteger(v)&&v>=0&&v<=999999)&&snapshot.total>0);
  let diff=$derived([...stockNames.map((s,i)=>{
    const before=book?.positions.find(([a])=>a===s)?.[1]??0;
    return before!==quantities[i]?s+' '+before+'주 → '+quantities[i]+'주':'';
  }),book && book.cash===cash?'':'현금 '+(book?money(book.cash)+' → ':'')+money(candidate.cash)].filter(Boolean));
  function apply(){
    if(!valid||!preview||!diff.length)return;
    const value=candidate;
    preview=false;
    if(book){
      desk.changes[value.id]=[...diff,...(desk.changes[value.id]??[])];
      desk.personal=desk.personal.map(b=>b.id===value.id?value:b);
    }else desk.personal.push(value);
    desk.selected=value.id;
    go(bookFor(value.id));
  }
</script>
<h1>{book?'계좌 갱신':'수동 계좌 만들기'}</h1>
<p class="subtitle">원화 · 12월 15일 11:20 기준 · 가상 잔고만 입력하세요.</p>
{#if preview}
  <h2>{name} · {money(snapshot.total)}</h2>
  <div class="rows">{#each diff as line}<p>{line}</p>{/each}</div>
  <div class="buttons"><button class="minor" onclick={()=>preview=false}>다시 편집</button>
    <button class="btn" onclick={apply}>{book?'변경 반영':'계좌 등록'} · 예시</button></div>
{:else}
  <form class="entry" onsubmit={e=>{e.preventDefault();if(valid&&diff.length)preview=true}}>
    <label>계좌 이름<input bind:value={name} maxlength="30" disabled={!!book} placeholder="예) 장기 투자" required/></label>
    {#if duplicate}<p>같은 이름의 계좌가 있습니다.</p>{/if}
    <label>현금 (만 원)<input type="number" min="0" max="999999" bind:value={cash} required/></label>
    <h3>보유 수량 (주)</h3>
    <div class="fields">
      {#each stockNames as stock,i}
        <label>{stock}<input type="number" min="0" max="999999" bind:value={quantities[i]} required/></label>
      {/each}
    </div>
    <p>총평가액 <b>{money(snapshot.total)}</b></p>
    {#if !snapshot.total}<small>보유 종목 수량 또는 현금을 입력하세요.</small>{/if}
    <button class="btn" disabled={!valid||!diff.length}>{book?'변경 내용 검토':'등록 내용 검토'}</button>
  </form>
{/if}
<button class="flat" onclick={()=>go(book?bookFor(book.id):'account')}>취소</button>
