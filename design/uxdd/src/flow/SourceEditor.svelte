<script lang="ts">
  import {desk,stockNames,type Navigate,type Source} from './desk.svelte';
  import CompareEvidence from './CompareEvidence.svelte';
  import RevisionPanel from './RevisionPanel.svelte';
  let {go,source}:{go:Navigate;source?:Source}=$props();
  let company=$state('한빛전력'),title=$state(''),location=$state(''),text=$state(''),speaker=$state('');
  let preview=$state(false);
  let target=$state('');
  const available=$derived(desk.topics.filter(t=>source&&!desk.referenced(t.id,source.id)));
  let valid=$derived(title.trim()&&location.trim()&&text.trim());
  function save(){
    if(!valid||!preview)return;
    const id=desk.addSource({company,title:title.trim(),location:location.trim(),text:text.trim(),speaker:speaker.trim()});
    preview=false;go(id);
  }
</script>
{#if source}
  <div class="buttons">
    <button class="flat blue" onclick={()=>go('materials')}>‹ 자료 보관함</button>
    {#if source.kind}<button class="flat blue" onclick={()=>go('today')}>오늘 홈으로</button>{/if}
  </div>
  <h1>{source.title}</h1>
  <p class="subtitle">{source.company} · {source.location} {source.speaker?' · '+source.speaker:''}</p>
  <p class="excerpt">{source.text}</p>
  <div class="buttons"><button class="btn" onclick={()=>go(desk.begin(source!.company,'',source!.id).id)}>이 원문으로 상담</button></div>
  {#if available.length}
    <div class="buttons">
      <select class="pick" style="max-width:100%;min-width:0" bind:value={target} aria-label="참고자료를 연결할 연구">
        <option value="">연구 주제 선택</option>
        {#each available as t}<option value={t.id}>{t.question}</option>{/each}
      </select>
      <button class="minor" disabled={!target} onclick={()=>{desk.attach(target,source!.id);target=''}}>참고자료로 연결</button>
    </div>
  {/if}
  {#each desk.topics.filter(t=>desk.referenced(t.id,source!.id)) as t}
    <button class="listrow" onclick={()=>go(t.id)}>리서치 · {t.question} ›</button>
  {/each}
  <RevisionPanel {source} {go}/>
  <CompareEvidence company={source.company} source={source.id} {go}/>
{:else}
  <h1>원문 등록</h1>
  {#if preview}
    <div class="message">
      <h2>{title}</h2><p>{company} · {location} {speaker?' · '+speaker:''}</p>
      <p class="excerpt">{text}</p>
      <div class="buttons"><button class="minor" onclick={()=>preview=false}>다시 편집</button>
        <button class="btn" onclick={save}>지식에 저장 · 예시</button></div>
    </div>
  {:else}
    <form class="entry" onsubmit={e=>{e.preventDefault();if(valid)preview=true}}>
      <label>대상<select bind:value={company}>{#each [...stockNames,'시장'] as n}<option>{n}</option>{/each}</select></label>
      <label>자료 제목<input required maxlength="90" bind:value={title}/></label>
      <label>출처와 발췌 위치<input required maxlength="140" bind:value={location} placeholder="예) 12.15 정정 공시 3항"/></label>
      <label>원문<textarea required rows="4" maxlength="2000" bind:value={text} placeholder="가상 자료를 입력하세요."></textarea></label>
      <label>멘토 이름 (선택)<input maxlength="40" bind:value={speaker}/></label>
      <button class="btn" disabled={!valid}>원문 저장 검토</button>
    </form>
  {/if}
  <button class="flat" onclick={()=>go('materials')}>취소</button>
{/if}
