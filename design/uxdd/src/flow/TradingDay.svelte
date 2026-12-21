<script lang="ts">
  import {desk, type Navigate} from './desk.svelte';
  import {day} from './content';
  import type { Snippet } from 'svelte';
  import Conditions from './Conditions.svelte';
  let {go,briefing,importing,briefingPicker}:{go:Navigate;briefing:boolean;importing:boolean;briefingPicker:Snippet<[string]>}=$props();
  let review=$state(false);
</script>
{#if importing}
  <h1>첫 시장판 가져오기</h1>
  <p class="subtitle">12월 15일 화요일 · 합성 예시만 사용합니다. 새로고침하면 입력한 내용은 사라집니다.</p>
  <section class="block">
    <h2>국내 시장 · 장전부터 마감까지</h2>
    <p>장전 2판 · 장중 1판 · 마감 1판</p>
    {#if review}
      <div class="message"><h3>08:20 · {day.open.headline}</h3><p>{day.open.lead}</p><small>{day.open.source}</small></div>
      <div class="buttons"><button class="minor" onclick={()=>review=false}>취소</button>
        <button class="btn" onclick={()=>{desk.ready=true;go('reports')}}>시장판 가져오기 · 예시</button></div>
    {:else}<button class="btn" onclick={()=>review=true}>가져올 판 검토</button>{/if}
  </section>
  <section class="block">
    <h2>내 기록</h2>
    <div class="buttons">
      <button class="minor" onclick={()=>go(desk.mine.length?'account':'register')}>{desk.mine.length?'계좌 보기':'수동 계좌 만들기'}</button>
      <button class="minor" onclick={()=>go('watch')}>관심 목록</button>
      <button class="minor" onclick={()=>go('capture')}>원문 등록</button>
    </div>
  </section>
{:else}
  <div class="titleline"><h1>12월 16일 · {briefing?'장전 브리핑':'확인할 조건'}</h1>
    {#if briefing}{@render briefingPicker('brief-next')}
    {:else}<button class="minor" onclick={()=>go('checks')}>‹ 전일 조건</button>{/if}</div>
  {#if briefing}
    <small>장전 1판 · 08:20 기준</small>
  <article class="lead"><h2>반등이 대형주 밖으로 이어졌는지 확인할 때입니다</h2>
    <p>어제 상승 종목은 41%에서 47%로 늘었고 상위 10개를 제외하면 45%였습니다. 두 비율 모두 과반에 못 미쳤습니다. 오늘은 개장 이후 두 지표가 함께 50%를 넘는지 살펴봅니다.</p>
    <small>12.15 마감 1판 · 15:35 합성 종가 집계</small>
  </article>
    <div class="buttons"><button class="minor" onclick={()=>go(desk.begin('시장','','','next').id)}>이 장세 묻기</button></div>
  {/if}
  <Conditions {go} review/>
  <section class="block"><h2>다시 살펴볼 연구</h2>
    {#each desk.topics.filter(t=>desk.versions[t.id]||desk.requests[t.id]) as t}
      <button class="listrow" onclick={()=>go(t.id)}><span>{t.question}
        <small>{t.next??desk.requests[t.id]} · 결과 미확인</small></span>›</button>
    {:else}<p>새로 저장한 가설이 없습니다.</p>{/each}
    <button class="flat blue" onclick={()=>go('research')}>연구 주제 열기 ›</button>
  </section>
{/if}
