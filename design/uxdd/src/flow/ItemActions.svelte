<script lang="ts">
  import { desk,type Navigate } from './desk.svelte';
  import { matches, related, stored, discuss, type Item } from './today';
  import type { Snapshot } from './market';
  import { Bookmark, BookOpen, ChevronRight } from '@lucide/svelte';
  let {go,item,view}:{go:Navigate;item:Item;view:Snapshot}=$props();
  let preview=$state.raw<Item>();
  let target=$state('');
  let current=$derived(preview??item);
  let saved=$derived(stored(current));
  let docs=$derived(related(current));
  let topics=$derived(matches(current));
  let choices=$derived([...topics,...desk.topics.filter(t=>!topics.includes(t))]);
  function save(){
    if(!preview)return;
    const id=desk.addSource(preview);
    if(target)desk.attach(target,id);
    preview=undefined;
    go(id);
  }
</script>

<section class="connections">
  {#if preview}
    <h3>지식에 저장할 자료</h3>
    <p>{preview.title}</p><small>{preview.location} · 합성 예시</small>
    <p class="excerpt">{preview.text}</p>
    {#if choices.length}
      <label>연구에 참고자료로 연결
        <select bind:value={target} class="pick" aria-label="연결할 연구">
          <option value="">연결 안 함</option>
          {#each choices as t}<option value={t.id}>{t.question}</option>{/each}
        </select>
      </label>
    {/if}
    <div class="ops">
      <button class="minor" onclick={()=>{target='';preview=undefined}}>취소</button>
      <button class="btn" onclick={save}>{target?'저장하고 연구에 연결':'지식에 저장 · 예시'}</button>
    </div>
  {:else}
    <div class="ops">
      {#if saved}
        <button class="minor" onclick={()=>go(saved!.id)}><BookOpen size={15}/>지식에서 보기</button>
      {:else}
        <button class="btn" onclick={()=>preview=item}><Bookmark size={15}/>지식에 저장</button>
      {/if}
      <button class="minor" onclick={()=>discuss(item,go,view)}>이 자료로 상담</button>
    </div>
    {#each docs.slice(0,3) as d}
      <button class="ref" onclick={()=>go(d.key)}><span>관련 지식</span><span>{d.title}<small>{d.where}</small></span><ChevronRight size={14}/></button>
    {/each}
    {#each topics.slice(0,3) as t}
      <button class="ref" onclick={()=>go(t.id)}><span>관련 연구</span><span>{t.question}</span><ChevronRight size={14}/></button>
    {/each}
  {/if}
</section>
<style>
  .connections{border-top:1px solid var(--rule);padding-top:12px;margin:14px 0}
  .ops{display:flex;flex-wrap:wrap;gap:8px}
  .ops button{font-size:13px;min-height:34px;padding:6px 11px}
  .ref{width:100%;display:grid;grid-template-columns:58px 1fr 14px;border-top:1px solid var(--rule);padding:9px 0;font-size:13px}
  .ops+.ref{margin-top:12px}
  .ref span:first-child{color:var(--blue);font-size:12px}
  small{display:block;font-size:12px}
  .excerpt{white-space:pre-line;margin:8px 0}
  label{display:grid;gap:5px;margin:12px 0;font-weight:640}
  select{width:100%;min-width:0;max-width:100%;text-overflow:ellipsis}
</style>
