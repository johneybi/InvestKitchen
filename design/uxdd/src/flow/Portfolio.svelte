<script lang="ts">
  import {desk, editable} from './desk.svelte';
  import StrategyEditor from './StrategyEditor.svelte';
  import Conditions from './Conditions.svelte';
  import {people, summary, money, weight, pathFor, bookFor, ledgerFor, planFor, ownerOf, selectedBook, type Book} from './portfolio';
  let {route, books, entities, go, receipts, pending} : {
    route:string; books:Book[]; entities:string[]; go:(r:string)=>void;
    receipts:string[]; pending:string[];
  } = $props();
  let owner = $derived(people.find(p=>p.id===ownerOf(route,books)) ?? people[0]);
  let mine = $derived(books.filter(b=>b.owner===owner.id));
  let book = $derived(selectedBook(route,books));
  let current = $derived(book ? [book] : mine);
  let all = $derived(summary(current));
  let owners=$derived(people.filter(p=>books.some(b=>b.owner===p.id)));
  let byPerson = $derived(owners.map(p=>({...p,...summary(books.filter(b=>b.owner===p.id))})));
  let categories = $derived([...new Set(byPerson.flatMap(p=>p.allocation.map(a=>a.name)).filter(n=>n!=='현금')), '현금']);
  let filter = $state('');
  let view = $derived(book && route===ledgerFor(book.id) ? 'history' : book && route===planFor(book.id) ? 'plan' : 'holdings');
  let visible = $derived(all.rows.filter(r=>!filter || r.sector===filter));
</script>

{#if !books.length}
  <h1>포트폴리오</h1>
  <section class="block"><h2>등록한 계좌가 없습니다</h2>
    <button class="btn" onclick={()=>go('register')}>수동 계좌 만들기</button></section>
{:else if route==='compare'}
  <h1>사람별 비교</h1>
  <p class="subtitle">12월 15일 11:20 기준 · 현금 포함</p>
  <div class="matrix">
    <table>
      <thead><tr><th>섹터</th>{#each byPerson as p}
        <th><button class="flat blue" onclick={()=>go(pathFor(p.id))}>{p.name} ↗</button></th>
      {/each}</tr></thead>
      <tbody>
        <tr><th>총평가액</th>{#each byPerson as p}<td>{money(p.total)}</td>{/each}</tr>
        {#each categories as sector}
          <tr><th>{sector}</th>
            {#each byPerson as p}
              {@const amount = p.allocation.find(s=>s.name===sector)?.amount ?? 0}
              <td>{weight(amount,p.total)}
                <span class="track" class:cash={sector==='현금'} aria-hidden="true"><span style:width={weight(amount,p.total)}></span></span>
              </td>
            {/each}
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
  <section class="block">
    <h2>주요 보유 종목</h2>
    {#each byPerson as p}
      <button class="listrow" onclick={()=>go(pathFor(p.id))}>
        <span><strong>{p.name} · 계좌 {books.filter(b=>b.owner===p.id).length}개</strong>
        <p>{p.rows.slice(0,3).map(r=>r.stock+' '+weight(r.amount,p.total)).join(' · ')}</p></span>상세 ›
      </button>
    {/each}
  </section>
{:else}
  <div class="titleline"><h1>{owner.name} · {book?.name ?? '전체 계좌'}</h1>
    {#if book?.id==='manual'}<button class="btn" onclick={()=>go('update')}>계좌 갱신</button>
    {:else if book && editable(book)}<button class="btn" onclick={()=>go('edit-'+book!.id)}>계좌 갱신</button>
    {:else if !book && owner.id==='me'}<button class="minor" onclick={()=>go('register')}>계좌 추가</button>{/if}
    {#if owners.length>1}<button class="minor compact-nav" onclick={()=>go('compare')}>사람별 비교</button>{/if}
  </div>
  <p class="muted">12월 15일 11:20 기준{book && !editable(book)?' · 조회 전용':''}</p>
  <div class="buttons compact-nav">
    {#if owners.length>1}<select aria-label="계좌 명의자" value={owner.id} onchange={e=>go(pathFor(e.currentTarget.value))}>
      {#each owners as p}<option value={p.id}>{p.name}</option>{/each}
    </select>{/if}
    <button class="minor" aria-pressed={!book} onclick={()=>go(pathFor(owner.id))}>전체</button>
    {#each mine as a}<button class="minor" aria-pressed={book?.id===a.id} onclick={()=>go(bookFor(a.id))}>{a.name}</button>{/each}
  </div>
  {#if book}
    <div class="tabs">
      <button aria-pressed={view==='holdings'} onclick={()=>go(bookFor(book!.id))}>보유·성과</button>
      <button aria-pressed={view==='history'} onclick={()=>go(ledgerFor(book!.id))}>매매내역</button>
      <button aria-pressed={view==='plan'} onclick={()=>go(planFor(book!.id))}>운영 전략</button>
    </div>
  {/if}
  {#if view==='history' && book}
    <section class="block"><h2>확인된 체결</h2>
      {#each book.trades as trade}
        <button class="listrow" onclick={()=>go('entity-'+entities.indexOf(trade.stock))}>{trade.stock} · {trade.text} ›</button>
      {:else}<p>가져온 매매내역이 없습니다.</p>{/each}
      {#each desk.changes[book.id]??[] as line}<p>{line} · 잔고 갱신</p>{/each}
      {#if book.id==='manual'}
        <h3>최근 보유 수량 변경</h3>
        {#each receipts as receipt}<p>{receipt} · 잔고 갱신</p>
        {:else}<p>수량 변경 이력이 없습니다.</p>{/each}
        <button class="flat blue" onclick={()=>go('chat-update')}>수량 변경 상담 보기</button>
      {/if}
    </section>
  {:else if view==='plan' && book}
    {@const strategy = desk.plan(book.id)}
    {#if strategy}
    {@const amount = all.allocation.find(a=>a.name===strategy.sector)?.amount ?? 0}
    <section class="strategy">
      <small>적용 중</small>
      <h2>{strategy.title}</h2>
      <p>{strategy.policy}</p>
      {#if book.id==='manual'}<button class="flat blue" onclick={()=>go('topic-delivery')}>관련 연구 보기 ›</button>{/if}
    </section>
    <section class="block">
      <h2>관찰 조건</h2>
      <p>{strategy.review} · {strategy.sector} 비중 {strategy.threshold}% {strategy.direction}이면 전략 재검토</p>
      <div class="rows">
        <p>현재 {strategy.sector} 비중 <b>{weight(amount,all.total)}</b></p>
        <p>{strategy.sector} 평가액 <b>{money(amount)}</b></p>
        <p>계좌 총평가액 <b>{money(all.total)}</b></p>
      </div>
      <p class="muted">장중 기준 · {strategy.review} 확정값 미확인</p>
    </section>
    {:else}<p class="subtitle">아직 적용한 전략이 없습니다.</p>{/if}
    {#if editable(book)}
      <div class="buttons">
        <button class="minor" onclick={()=>go(desk.begin(book!.positions[0]?.[0]??'시장',book!.id).id)}>계좌 상담</button>
      </div>
      <StrategyEditor {book} {go}/>
      <Conditions {book} {go}/>
    {/if}
  {:else}
    {#if book?.id==='manual' && receipts.length}
      <section class="message" role="status"><h3>선택한 {receipts.length}건을 반영했습니다</h3>
        <p>{receipts.join(' · ')}</p>{#if pending.length}<p>{pending.join(', ')} 변경안은 보류했습니다.</p>{/if}
      </section>
    {/if}
    <div class="openstats">
      <div><small>총평가액</small><strong>{money(all.total)}</strong></div>
      <div><small>현금</small><strong>{money(all.cash)}</strong></div>
      <div><small>보유 종목</small><strong>{all.rows.length}개</strong></div>
    </div>
    {#if book}
      <button class="strategy-link" onclick={()=>go(planFor(book!.id))}>
        <span>운영 전략</span><strong>{desk.plan(book.id)?.title??'미설정'} ›</strong>
      </button>
    {:else}
      <section class="overview">
        <div class="account-head">
          <h2>계좌별 운영 전략</h2><small>평가액</small><small>계좌 비중</small>
        </div>
        {#each mine as a}
          {@const value = summary([a]).total}
          <div class="account-row">
            <button onclick={()=>go(bookFor(a.id))}>{a.name} ›</button>
            <button class="blue" onclick={()=>go(planFor(a.id))}>{desk.plan(a.id)?.title??'미설정'} ›</button>
            <span>{money(value)}</span><b>{weight(value,all.total)}</b>
          </div>
        {/each}
      </section>
    {/if}
    {#if book && editable(book)}
      <div class="buttons">
        <button class="minor" onclick={()=>go(desk.begin(book!.positions[0]?.[0]??'시장',book!.id).id)}>계좌 상담</button>
        {#if desk.blank}<button class="minor" onclick={()=>go('watch')}>관심 목록</button>{/if}
      </div>
    {/if}
    <section class="distribution">
      <div class="titleline"><h2>섹터별 비중</h2><small>현금 포함 총평가액 기준</small></div>
      {#each all.allocation as a}
        <button class="weight" aria-pressed={filter===a.name} onclick={()=>filter=filter===a.name?'':a.name}>
          <span>{a.name}</span>
          <span aria-hidden="true" class="track" class:cash={a.name==='현금'}>
            <span style:width={weight(a.amount,all.total)}></span>
          </span>
          <span>{money(a.amount)}</span><b>{weight(a.amount,all.total)}</b>
        </button>
      {/each}
    </section>
    <section class="block"><div class="titleline"><h2>{filter ? filter+' · ' : ''}보유 내역</h2>
      {#if filter}<button class="flat blue" onclick={()=>filter=''}>전체 보기</button>{/if}</div>
      {#if filter==='현금'}
        {#each current as a}<button class="listrow" onclick={()=>go(bookFor(a.id))}>{a.name} · {money(a.cash)}</button>{/each}
      {:else}
        {#each visible as row}
          <button class="listrow" onclick={()=>go('entity-'+entities.indexOf(row.stock))}>
            <span><strong>{row.stock} ↗</strong><small>{row.sector} · {row.qty}주 · {money(row.amount)}</small>
              {#if !book}<small>{mine.flatMap(a=>a.positions.filter(([s,q])=>s===row.stock&&q>0).map(([,q])=>a.name+' '+q+'주')).join(' / ')}</small>{/if}
            </span><b>{weight(row.amount,all.total)}</b>
          </button>
        {:else}<p>선택한 섹터에 보유 종목이 없습니다.</p>{/each}
      {/if}
    </section>
    {#if book?.id==='manual'}
      <section class="block"><h2>성과와 시장 비교</h2>
        <p>지난달 계좌 +8.2% · 비교지수 +9.0% · 차이 −0.8%p</p>
        <p>시장 반등에 참여한 결과만으로 종목 선택의 효과는 판단하기 어렵습니다. 기존 한도와 근거를 확인하세요.</p>
        <button class="flat blue" onclick={()=>go('brief-close')}>마감 복기 보기</button>
      </section>
    {:else if book}<p class="muted">이 계좌의 과거 성과 자료는 없습니다.</p>{/if}
  {/if}
{/if}

<style>
  select{font:inherit;padding:7px;border:1px solid var(--rule);border-radius:6px;background:white}
  .strategy{margin-top:24px}
  .strategy p{margin:8px 0}
  .strategy-link{gap:18px;width:100%}
  .strategy-link strong{color:var(--blue)}
  .overview h2,.distribution h2{font-size:19px}
  .account-head,.distribution .titleline{margin-bottom:8px}
  .account-head{display:grid;grid-template-columns:1fr 104px 68px;gap:12px;text-align:right;align-items:baseline}
  .account-head h2{text-align:left}
  .account-row,.weight{display:grid;align-items:center;grid-template-columns:106px 1fr 104px 68px;gap:12px;width:100%;text-align:right}
  .account-row{border-bottom:1px solid var(--rule);min-height:44px}
  .account-row button{min-height:42px;justify-self:start}
  .distribution{margin-top:24px}
  .weight{padding:10px 0;font-size:15px}
  .weight span:first-child{text-align:left}
  .weight b{font-size:17px}
  .weight:hover,.weight[aria-pressed=true]{color:var(--blue);background:var(--sky)}
  .weight[aria-pressed=true] span:first-child{text-decoration:underline;text-underline-offset:4px}
  .track,.track>span{display:block;border-radius:4px}
  .track{height:18px;background:#e5ebf3}
  .track>span{height:100%;background:var(--blue)}
  .track.cash>span{background:#62758c}
  td .track{height:9px;margin-top:5px}
  .matrix{overflow-x:auto;margin:18px 0}
  table{width:100%;table-layout:fixed;text-align:right;border-collapse:collapse;white-space:nowrap}
  th,td{border-bottom:1px solid var(--rule);padding:12px 6px}
  th:first-child{text-align:left}
  @media(min-width:761px){.compact-nav{display:none}}
  @media(max-width:700px){
    .account-head,.account-row,.weight{grid-template-columns:1fr 75px 57px;gap:4px 10px;font-size:14px}
    .account-row{padding:8px 0;row-gap:0}
    .account-row button{min-height:32px}
    .account-row .blue,.weight .track{grid-column:1/-1;grid-row:2}
    .weight .track{height:14px}
    .weight b{font-size:16px}
    .distribution .titleline{gap:5px}
    .distribution small{font-size:12px}
    table,select{font-size:13px}
    table{min-width:310px}
    th,td{padding:10px 3px}
    .titleline h1{font-size:20px}
  }
</style>
