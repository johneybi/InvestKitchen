<script lang="ts">
  import {desk,editionLabel,type Navigate,type Thread,type Source} from './desk.svelte';
  import type {Topic} from './topics';
  import {untrack} from 'svelte';
  let {go,topic,source,thread}:{go:Navigate;topic?:Topic;source?:Source;thread?:Thread}=$props();
  let current=$derived(topic??(thread?desk.issueFor(thread):undefined));
  let versions=$derived((current&&desk.versions[current.id])||[]);
  let latest=$derived(versions.at(-1));
  let bound=$derived(source?.id||latest?.source||thread?.source||'');
  let question=$state(''), claim=$state(''),test=$state(''),ref=$state(''),judgment=$state('');
  let edit=$state(false), preview=$state(false);
  let selected=$state(untrack(()=>topic&&desk.selectedVersion?.topic===topic.id?desk.selectedVersion.version:versions.length));
  let edition=$derived(thread?desk.editionSource(thread):undefined);
  let original=$derived(ref==='edition'?edition:desk.findSource(ref));
  let valid=$derived(question.trim()&&claim.trim()&&test.trim()&&original);
  let index=$derived(selected||versions.length);
  let chosen=$derived(versions[index-1]);
  let prior=$derived(versions[index-2]);
  function start(){
    question=current?.question??thread?.turns[0]?.question??(source?source.company+'의 어떤 전제가 달라졌을까?':'');
    claim=latest?.claim??'';
    test=latest?.test??'';
    ref=bound||edition?.id||desk.sources.find(s=>!thread||s.company===thread.subject)?.id||'';
    judgment=(current && desk.comparison[current.id]?.verdict) || latest?.judgment||'';
    edit=true;preview=false;
  }
  function save(){
    if(!valid||!preview||!original)return;
    const id=desk.save(question.trim(),original.company,{source:ref==='edition'?desk.addSource(original):ref,claim:claim.trim(),test:test.trim(),
      judgment:judgment.trim(),edition:thread?.edition??(desk.ready?desk.today:'none')},current);
    selected=desk.versions[id].length;
    desk.selectedVersion=undefined;
    if(thread){
      thread.topic=id;
      thread.version=selected;
    }
    preview=edit=false;
    if(!thread)go(id);
  }
</script>

{#if edit}
  {#if preview}
    <div class="message">
      <h3>{question} · v{versions.length+1}</h3>
      {#if latest}<p>이전 주장 · {latest.claim}</p>{/if}
      <p>새 주장 · {claim}</p><p>반증 기준 · {test}</p>
      <p>근거 · {original?.title} · {original?.location}</p>
      {#if judgment}<p>{judgment}</p>{/if}
      <div class="buttons"><button class="minor" onclick={()=>preview=false}>다시 편집</button>
        <button class="btn" onclick={save}>가설 v{versions.length+1}로 저장 · 예시</button></div>
    </div>
  {:else}
    <form class="entry" onsubmit={e=>{e.preventDefault();if(valid)preview=true}}>
      <h3>가설 v{versions.length+1}</h3>
      {#if current && latest}<small>v{versions.length} 기준 수정 · 저장 후 이전 판도 열 수 있습니다.</small>{/if}
      <label>연구 질문<input required maxlength="180" bind:value={question} disabled={!!current}/></label>
      <label>근거 원문<select required bind:value={ref}>
        <option value="">원문 선택</option>
        {#if edition}<option value="edition">상담 기준판 · {edition.title}</option>{/if}
        {#each desk.sources as s}<option value={s.id}>{s.company} · {s.title} · {s.location}</option>{/each}
      </select></label>
      {#if original}<p>{original.text}</p>{/if}
      <label>내 가설<textarea rows="2" required maxlength="500" bind:value={claim}></textarea></label>
      <label>반증 기준<input required maxlength="220" bind:value={test} placeholder="어떤 결과가 나오면 이 판단을 바꿀까?"/></label>
      <label>근거에 대한 판단 (선택)<textarea rows="2" maxlength="400" bind:value={judgment}></textarea></label>
      <button class="btn" disabled={!valid}>가설 저장 검토</button>
    </form>
  {/if}
  <button class="flat" onclick={()=>edit=false}>취소</button>
{:else}
  {#if topic && chosen}
    {@const evidence=desk.findSource(chosen.source)}
    <section class="block">
      <h2>가설 판본</h2>
      <div class="buttons">
        {#each versions as _,i}<button class="minor" aria-pressed={index===i+1} onclick={()=>selected=i+1}>v{i+1}</button>{/each}
      </div>
      <small>{editionLabel(chosen.edition)}</small>
      <p><b>주장</b> · {chosen.claim}</p><p><b>반증 기준</b> · {chosen.test}</p>
      {#if chosen.judgment}<p>{chosen.judgment}</p>{/if}
      {#if evidence}<button class="flat blue" onclick={()=>go(evidence.id)}>{evidence.title} · {evidence.location} ›</button>{/if}
      {#if prior}
        <section class="message">
          <h3>v{index-1} → v{index}</h3>
          {#if prior.judgment!==chosen.judgment}<p>이전 근거 판단 · {prior.judgment||'없음'}</p>{/if}
          <p>{prior.claim===chosen.claim?'주장 유지':'이전 주장 · '+prior.claim}</p>
          <p>{prior.test===chosen.test?'반증 기준 유지':'이전 기준 · '+prior.test}</p>
          <p>{prior.source===chosen.source?'같은 원문 구간':'근거 변경 · '+desk.findSource(prior.source)?.title+' → '+evidence?.title}</p>
        </section>
      {/if}
      <button class="minor" onclick={()=>{
        const t=desk.begin(evidence?.company??'시장','',chosen.source);
        t.topic=topic!.id;t.version=index;
        desk.answer(t,'v'+index+'의 반대 근거를 검토해 줘. '+chosen.claim+' / '+chosen.test);
        go(t.id);
      }}>이 판으로 반대 근거 검토</button>
    </section>
  {/if}
  <div class="buttons">
    {#if thread && current}
      <button class="flat blue" onclick={()=>{
        desk.selectedVersion={topic:current!.id,version:thread!.version??versions.length};
        go(current!.id);
      }}>리서치에서 v{thread.version??versions.length} 보기 ›</button>
    {/if}
    {#if desk.sources.length||edition}
      <button class="minor" onclick={start}>{versions.length?'가설 수정':thread?'가설로 저장':'새 가설 작성'}</button>
    {:else}<button class="minor" onclick={()=>go('capture')}>근거 원문 등록</button>{/if}
  </div>
{/if}
