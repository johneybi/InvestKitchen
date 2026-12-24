<script lang="ts">
  import {desk,type Navigate} from './desk.svelte';
  import {untrack} from 'svelte';
  let {company,go,source=''}:{company:string;go:Navigate;source?:string}=$props();
  let opinions=$derived(desk.sources.filter(d=>d.company===company&&d.speaker));
  let speaker=$state(untrack(()=>opinions.find(d=>d.id===source)?.id??opinions[0]?.id??''));
  let note=$derived(desk.findSource(speaker));
  let topics=$derived(desk.topics.filter(t=>t.targets.includes(company)));
  let topic=$state(untrack(()=>topics.find(t=>desk.versions[t.id])?.id??topics[0]?.id??''));
  let original=$derived(desk.topics.find(t=>t.id===topic));
  let result=$state(''),verdict=$state('판단 보류');
  let prior=$derived(desk.comparison[topic]);
  function record(){
    if(!note||!original||!result.trim())return;
    const own=verdict+' · '+result.trim();
    desk.comparison[topic]={speaker:note.id,own:original.observation??original.question,verdict:own};
    result='';
  }
</script>
{#if opinions.length && topics.length}
  <section class="block">
    <h2>내 판단과 멘토 의견</h2>
    <form class="entry" onsubmit={e=>{e.preventDefault();record()}}>
      <label>내 연구<select bind:value={topic}>{#each topics as t}<option value={t.id}>{t.question}</option>{/each}</select></label>
      <p>{original?.observation||original?.question}</p>
      <label>대조할 의견<select bind:value={speaker}>{#each opinions as s}<option value={s.id}>{s.speaker} · {s.title}</option>{/each}</select></label>
      {#if note}<p>{note.text}</p><small>{note.location}</small>{/if}
      <label>검토 결과<select bind:value={verdict}><option>판단 보류</option><option>기존 판단 유지</option><option>가설 수정 검토</option></select></label>
      <label>판단 근거<input bind:value={result} required maxlength="280" placeholder="어떤 전제나 확인 시점이 다른가요?"/></label>
      <button class="minor" disabled={!result.trim()}>연구에 대조 결과 남기기</button>
    </form>
    {#if prior}<p role="status">{prior.verdict}</p>
      <button class="flat blue" onclick={()=>go(topic)}>연구에서 확인 ›</button>{/if}
  </section>
{/if}
