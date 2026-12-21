<script lang="ts">
  import { ArrowLeft, ChevronRight } from '@lucide/svelte';
  import {desk} from './desk.svelte';
  import RevisionPanel from './RevisionPanel.svelte';
  import CompareEvidence from './CompareEvidence.svelte';
  import type { Topic } from './topics';

  let { route, go, topics = $bindable(), following = $bindable(), saved, tracked = $bindable(), target = $bindable(), entities, explain }: {
    route: string;
    go: (id: string) => void;
    topics: Topic[];
    following: string[];
    saved: boolean;
    tracked: string[];
    target: string;
    entities: string[];
    explain: (id: number) => void;
  } = $props();

  let topic = $derived(topics.find(t => t.id === route));
  let request=$state('');
  let question = $state('');
  let showTracked = $state(false);
  let add = $state(false);
  let related = $derived(topics.filter(t => !target || t.targets.includes(target)));
  let watchTarget = $derived(following.includes(target)?target:following[0]);
  let watchTopics = $derived(topics.filter(t=>t.targets.includes(watchTarget)));

  function start(event: SubmitEvent) {
    event.preventDefault();
    const title = question.trim();
    if (!title) return;
    const existing = topics.find(t => t.question === title);
    const id = existing?.id ?? 'topic-' + (topics.length + 1);
    if (!existing) topics = [{ id, question: title, targets: [] }, ...topics];
    question = '';
    target = '';
    go(id);
  }

  const toggle = (names: string[], name: string) =>
    names.includes(name) ? names.filter(n => n !== name) : [...names, name];
</script>

{#snippet row(t: Topic)}
  <button class="listrow" onclick={() => go(t.id)}>
    <span>
      <strong>{t.question}</strong>
      {#if t.observation}<p>{t.observation}</p>{/if}
      <small>{t.targets.join(' · ') || '열린 질문'}{t.id === 'topic-delivery' ? ' · 가설 v' + (saved ? 3 : 2) : ''}</small>
    </span>
    <ChevronRight size={16}/>
  </button>
{/snippet}

{#if route === 'research'}
  <h1>연구 주제</h1>
  <div class="buttons">
    <button class="minor" aria-pressed={!showTracked} onclick={()=>showTracked=false}>전체</button>
    <button class="minor" aria-pressed={showTracked} onclick={()=>showTracked=true}>쟁점 추적 중 · {tracked.length}</button>
  </div>
  {#if showTracked}
    {#each topics.filter(t=>tracked.includes(t.id)) as t}{@render row(t)}
    {:else}<p>아직 추적하는 쟁점이 없습니다. 연구 안에서 추적할 쟁점을 고르세요.</p>{/each}
  {:else}
  <form class="field" onsubmit={start}>
    <input aria-label="새 연구 질문" placeholder="예) 반도체 업황이 좋아져도 장비주는 왜 조용할까?" maxlength="180" bind:value={question}/>
    <button class="flat blue" style="flex:none" disabled={!question.trim()}>질문 남기기</button>
  </form>
  {#if topics.some(t => !t.observation)}
    <section class="block">
      <h2>새로 남긴 질문</h2>
      {#each topics.filter(t => !t.observation) as t}{@render row(t)}{/each}
    </section>
  {/if}
  <section class="block">
    <h2>다시 살펴볼 질문</h2>
    {#if !topics.some(t=>t.observation)}<p>아직 저장한 가설이 없습니다.</p><button class="minor" onclick={()=>go('materials')}>자료 보관함</button>{/if}
    {#each topics.filter(t => t.observation) as t}{@render row(t)}{/each}
  </section>
  {/if}
  <button class="listrow" onclick={() => go('watch')}>관심 목록 <ChevronRight size={16}/></button>
{:else if route === 'watch'}
  <div class="titleline">
    <h1>관심 목록</h1>
    <button class="minor" aria-expanded={add} onclick={()=>add=!add}>관심 추가</button>
  </div>
  {#if add}
    <div class="buttons">
      {#each entities.filter(name=>!following.includes(name)) as name}
        <button class="minor" onclick={()=>{following=[...following,name]; target=name; add=false}}>＋ {name}</button>
      {:else}<p>추가할 대상이 없습니다.</p>{/each}
    </div>
  {/if}
  <div class="buttons">
    {#each following as name}
      <button class="minor" aria-pressed={watchTarget===name} onclick={()=>target=name}>{name}</button>
    {:else}<p>관심에 추가한 대상이 없습니다.</p>{/each}
  </div>
  {#if watchTarget}
    <h2>{watchTarget} · 연구 {watchTopics.length}건</h2>
    <div class="buttons">
      <button class="flat blue" onclick={()=>go('entity-'+entities.indexOf(watchTarget))}>누적 기록 보기</button>
      <button class="flat blue" onclick={()=>go(desk.begin(watchTarget).id)}>종목 상담</button>
      <button class="flat" onclick={()=>{following=toggle(following,watchTarget); target=''}}>관심 해제</button>
    </div>
    {#each watchTopics as t}{@render row(t)}
    {:else}<p>아직 연결된 연구가 없습니다.</p>{/each}
  {/if}
  <button class="listrow" onclick={() => go('research')}>연구 주제로 <ChevronRight size={16}/></button>
{:else if topic}
  <button class="flat blue" onclick={() => go('research')}><ArrowLeft size={15}/>연구 주제</button>
  <h1>{topic.question}</h1>
  {#if topic.observation}
    <div class="badges">{#each topic.targets as name}
      {#if entities.includes(name)}<button onclick={()=>go('entity-'+entities.indexOf(name))}>{name}</button>
      {:else}<span>{name}</span>{/if}
    {/each}</div>
    <section class="message"><h3>현재 판단</h3><p>{topic.observation}</p></section>
    <h3>다음에 확인할 것</h3><p>{topic.next}</p>
  {:else}
    <p class="subtitle">관련 대상</p>
    <div class="buttons">
      {#each entities as name}
        <button class="minor" aria-pressed={topic.targets.includes(name)}
          onclick={() => { if (topic) topic.targets = toggle(topic.targets, name); }}>{name}</button>
      {/each}
    </div>
    <p class="muted">연결 대상 · {topic.targets.join(', ') || '없음'}</p>
  {/if}
  {#if topic.id === 'topic-delivery'}
    <div class="buttons">
      <button class="btn" onclick={() => go('thesis')}>납품 가설 보기</button>
      <button class="minor" onclick={() => go('evidence')}>근거와 반증</button>
    </div>
  {/if}
  {#if topic.id==='topic-cycle'}
    <section class="block">
      <h3>미해결 쟁점</h3>
      <p>납기 변경이 한 회사의 검수 일정 때문일까, 여러 고객사의 투자 지연 때문일까?</p>
      <div class="buttons">
        <button class="minor" aria-pressed={tracked.includes(topic.id)}
          onclick={()=>{if(topic) tracked=toggle(tracked,topic.id)}}>
          {tracked.includes(topic.id)?'추적 중지':'이 쟁점 추적 · 예시'}
        </button>
        <button class="flat" onclick={()=>explain(13)}>추가 조사 절차 보기</button>
      </div>
    </section>
  {/if}
  {#key topic.id}
    {#if desk.references[topic.id]?.length}
      <section class="block">
        <h3>연결한 참고자료</h3>
        {#each desk.references[topic.id] as id}
          {@const ref=desk.findSource(id)}
          {#if ref}<button class="listrow" onclick={()=>go(id)}><span>{ref.title}<small>{ref.location}</small></span>›</button>{/if}
        {/each}
      </section>
    {/if}
    <RevisionPanel {topic} {go}/>
    {#if desk.comparison[topic.id]}
      {@const c=desk.comparison[topic.id]}
      <section class="message"><h3>멘토 의견 대조</h3><p>당시 판단 · {c.own}</p><p>{c.verdict}</p>
        <button class="flat blue" onclick={()=>go(c.speaker)}>{desk.findSource(c.speaker)?.title} ›</button></section>
    {/if}
    {#each topic.targets as company}<CompareEvidence {company} {go}/>{/each}
  {/key}
  <details><summary>추가 조사{desk.requests[topic.id]?' · 요청안 저장됨':''}</summary>
    {#if desk.requests[topic.id]}<p>{desk.requests[topic.id]}</p><small>미전송 · 결과 미확인</small>{/if}
    <form class="entry" onsubmit={e=>{e.preventDefault();if(topic&&request.trim()){desk.requests[topic.id]=request.trim(); request='';}}}>
      <label>확인할 자료와 질문<input required maxlength="250" bind:value={request}/></label>
      <button class="minor" disabled={!request.trim()}>조사 요청안 저장</button>
    </form>
  </details>
  <section class="block">
    <h3>연결한 자료</h3>
    {#each desk.sources.filter(d=>!desk.references[topic!.id]?.includes(d.id)&&desk.versions[topic!.id]?.some(v=>v.source===d.id)) as s}
      <button class="listrow" onclick={()=>go(s.id)}>{s.title} · {s.location} ›</button>
    {/each}
    {#if topic.source === 'delivery'}
      <button class="listrow" onclick={() => go('source')}>지식 · 한빛전력 납품 일정 정정 공시 <ChevronRight size={16}/></button>
    {:else if topic.source === 'memory'}
      <button class="listrow" onclick={()=>go('doc-memory')}>지식 · 메모리 산업 메모와 가상 멘토 B 발언 <ChevronRight size={16}/></button>
    {:else if topic.source === 'mid'}
      <button class="listrow" onclick={() => go('brief-mid')}>오늘 · 11:20 장중판 <ChevronRight size={16}/></button>
    {:else if !desk.blank}
      <button class="listrow" onclick={() => { if (topic) topic.source = 'delivery'; }}>지식에서 한빛전력 정정 공시 연결 · 예시</button>
    {/if}
  </section>
  {#if topic.source === 'delivery'}
    <section class="block">
      <h3>같은 원문을 쓰는 다른 연구</h3>
      {#each topics.filter(t => t.source === 'delivery' && t.id !== topic?.id) as other}
        {@render row(other)}
      {/each}
    </section>
  {/if}
{/if}
