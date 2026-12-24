<script lang="ts">
  import { ChevronRight } from '@lucide/svelte';
  import {desk} from './desk.svelte';
  import {type Report} from '../library';
  import {documents as reports, chip} from './evidence';

  let {route, go, entities}: {
    route: string; go: (route: string) => void; entities: string[];
  } = $props();
  let group = $state('최근 변화');
  let method = $state('');
  let principle = $state('');
  function addPrinciple(text:string){
    if(!text.trim()||desk.principles.some(rule=>rule.text===text.trim()))return;
    desk.principles.push({text:text.trim(),active:false});
    principle='';
  }
  function capture(d:Report){
    const part=d.evidence.at(-1)!;
    go(desk.addSource({company:d.company,title:d.headline,location:part.location,text:part.text,speaker:d.id==='memory'?'가상 멘토 B':d.id==='broadcast'?'멘토 A':''}));
  }
  const doc = $derived(reports.find(r => 'doc-'+r.id === route));
  const materials = reports.filter(d => d.category.includes('자료 보관함'));
  const broadcast = reports.find(d => d.id === 'broadcast')!;
  const updates=reports.filter(d=>!d.candidate&&(d.kind.includes('정정')||d.kind==='후속 공시'))
    .sort((a,b)=>b.day-a.day||b.time.localeCompare(a.time));
  const linked=$derived(desk.sources.filter(s=>desk.topics.some(t=>desk.referenced(t.id,s.id))));
  const displayed=$derived(desk.blank?[]:group==='최근 변화'?updates:reports.filter(d=>group==='엇갈린 근거'?d.conflict:d.candidate));
  const entry = (d: Report) => d.id === 'delivery' ? 'source' : d.id === 'method' ? 'methods' :
    d.id === 'principle' ? 'principles' : 'doc-'+d.id;
</script>

{#snippet item(d: Report,withImpact=false)}
  <button class="listrow" onclick={() => go(entry(d))}>
    <span><small>{d.company} · {d.kind}</small><strong>{d.headline}</strong>{#if withImpact}<small>{d.summary}</small>{/if}</span><ChevronRight size={16}/>
  </button>
{/snippet}

{#if route==='knowledge'}
  <div class="titleline"><h1>최근 변화</h1><button class="minor" onclick={()=>go('capture')}>원문 등록</button></div>
  <div class="tabs">
    {#each ['최근 변화','엇갈린 근거','검토 후보'] as g}
      <button aria-pressed={group===g} onclick={()=>group=g}>{g}</button>
    {/each}
  </div>
  {#if group==='최근 변화'}
    <p class="subtitle">기존 판단에 영향을 줄 정정·후속 공시와 리서치에 연결한 근거를 확인합니다.</p>
    {#each linked as source (source.id)}
      <button class="listrow" onclick={()=>go(source.id)}>
        <span><small>{source.company} · 리서치에 연결한 근거</small><strong>{source.title}</strong></span><ChevronRight size={16}/>
      </button>
    {/each}
  {:else if group==='엇갈린 근거'}
    {#each desk.topics.filter(t=>desk.comparison[t.id]) as t}<button class="listrow" onclick={()=>go(t.id)}>{t.question} ›</button>{/each}
  {/if}
  {#each displayed as d (d.id)}{@render item(d,group==='최근 변화')}
  {:else}{#if group==='최근 변화'&&!linked.length}<p class="muted">확인할 근거 변화가 없습니다.</p>
  {:else if group==='검토 후보'}<p class="muted">검토 후보가 없습니다.</p>{/if}{/each}
{:else if route==='materials'}
  <div class="titleline"><h1>자료 보관함</h1><button class="minor" onclick={()=>go('capture')}>원문 등록</button></div>
  {#each desk.sources as s}<button class="listrow" onclick={()=>go(s.id)}>{s.company} · {s.title} ›</button>{/each}
  {#if !desk.blank}{#each materials as d}{@render item(d)}{/each}
  {:else if !desk.sources.length}<p class="subtitle">등록한 자료가 없습니다.</p>{/if}
{:else if route==='mentors'}
  <h1>멘토</h1>
  {#each desk.sources.filter(s=>s.speaker) as s}<button class="listrow" onclick={()=>go(s.id)}>{s.speaker} · {s.title} ›</button>{/each}
  <div class="buttons"><button class="minor" onclick={()=>go('capture')}>발언 등록</button>
    {#if !desk.mentors}<button class="minor" onclick={()=>desk.mentors=true}>예시 방송 불러오기</button>{/if}
  </div>
  {#if desk.mentors}
  <h2>가상 멘토 B · 삼성전자</h2>
  <button class="listrow" onclick={()=>go('doc-memory')}><span><small>{chip.evidence[1].location}</small>{chip.evidence[1].text}</span></button>
  <h2>멘토 A · 새봄소재</h2>
  {#each broadcast.evidence as part}
    <button class="listrow" onclick={()=>go('doc-broadcast')}><span><small>{part.label} · {part.location}</small>{part.text}</span><ChevronRight size={16}/></button>
  {/each}
  {/if}
{:else if route==='methods' || route==='principles'}
  {@const isMethod = route==='methods'}
  {@const d = reports.find(r=>r.id===(isMethod?'method':'principle'))!}
  <h1>{isMethod?'분석법':'내 투자 원칙'}</h1>
  {#if isMethod}
    <h3>기본 분석법 · 마감 브리핑과 새 답변</h3>
    <div class="buttons">
      {#each ['제품 기본','참여 폭 점검 v1',...desk.methods] as label}
        <button class="minor" aria-pressed={desk.method===label} onclick={()=>desk.method=label}>{label}</button>
      {/each}
    </div>
    <button class="flat blue" onclick={()=>go('brief-close')}>마감판에서 확인 ›</button>
    <form class="entry" onsubmit={e=>{e.preventDefault();if(method.trim()&&!desk.methods.includes(method.trim())){desk.methods.push(method.trim());method='';}}}>
      <label>내 점검 질문<input required bind:value={method} maxlength="120" placeholder="예) 지수와 동일 가중 상승률이 같은 방향인가?"/></label>
      <button class="minor" disabled={!method.trim()||['제품 기본','참여 폭 점검 v1',...desk.methods].includes(method.trim())}>내 분석법으로 저장</button>
    </form>
    {#if desk.methods.length}<small>직접 등록한 점검 질문 · 효과 미검증</small>{/if}
  {:else}
    <form class="entry" onsubmit={e=>{e.preventDefault();addPrinciple(principle)}}>
      <label>원칙 추가<input required maxlength="160" placeholder="예) 확정 실적이 나오면 예정액과 대조한다." bind:value={principle}/></label>
      <button class="minor" disabled={!principle.trim()||desk.principles.some(rule=>rule.text===principle.trim())}>내 원칙에 추가</button>
    </form>
    {#each desk.principles as rule (rule.text)}
      <div class="block">
        <small>{rule.active?'새 모의 답변에 적용 중':'적용 일시중지'}</small>
        <p>{rule.text}</p>
        <button class="minor" aria-pressed={rule.active} onclick={()=>rule.active=!rule.active}>{rule.active?'적용 중지':'새 답변에 적용'}</button>
      </div>
    {/each}
  {/if}
  {#if !desk.blank}<section class="block">
    <small>검토 후보</small>
    <h2>{d.headline}</h2><p>{d.summary}</p><p>{d.next}</p>
    {#if !isMethod}
      <button class="minor" disabled={desk.principles.some(rule=>rule.text===d.record.claim)} onclick={()=>addPrinciple(d.record.claim)}>{desk.principles.some(rule=>rule.text===d.record.claim)?'추가됨':'이 후보를 내 원칙에 추가'}</button>
    {/if}
  </section>{:else if !isMethod&&!desk.principles.length}<p class="subtitle">저장한 원칙이 없습니다.</p>{/if}
{:else if doc}
  <button class="flat blue" onclick={()=>go('materials')}>자료 보관함</button>
  <h1>{doc.headline}</h1>
  {#if entities.includes(doc.company)}
    <button class="flat blue" onclick={()=>go('entity-'+entities.indexOf(doc.company))}>{doc.company} 모아보기 ›</button>
  {/if}
  <p class="subtitle">{doc.company} · {doc.kind}</p>
  {#each doc.evidence as part}
    <section class="block"><h3>{part.label}</h3><small>{part.location}</small><p>{part.text}</p></section>
  {/each}
  <button class="minor" onclick={()=>capture(doc)}>발췌를 내 자료에 추가</button>
  {#if doc.id==='broadcast'}<button class="listrow" onclick={()=>go('mentors')}>멘토 A 발언 이력</button>{/if}
{/if}
