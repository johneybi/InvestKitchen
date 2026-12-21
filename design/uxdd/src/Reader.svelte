<script lang="ts">
  import { Bookmark, Clock3, ArrowUpRight, ChevronRight, CalendarDays, Check, Lightbulb, BookOpenText, X } from '@lucide/svelte';
  import Trend from './Trend.svelte';
  import Mark from './Mark.svelte';
  import type { Report } from './library';

  let { report, saved, later, bookmark, defer }: {
    report: Report; saved: boolean; later: boolean;
    bookmark: () => void; defer: () => void;
  } = $props();
  let sheet: HTMLDialogElement;
  let showRecord = $state(false);
  const sourceTitle = $derived(report.evidence.length === 1 ? '원문 보기' : '원문 대조');
  function inspect(record: boolean) {
    showRecord = record;
    if (!sheet.open) sheet.showModal();
    sheet.scrollTop = 0;
  }
</script>

<article aria-label="선택한 자료" class="reader">
  <div class="company">
    <Mark id={report.mark} size={36} />
    <div class="identity">
      <b>{report.company}</b>
      <span>확인 12.{report.day} {report.time}</span>
    </div>
    <button class="defer" class:chosen={later} aria-pressed={later} onclick={defer}>
      {#if later}<Check size={16}/>보류 해제{:else}<Clock3 size={16}/>나중에 보기{/if}
    </button>
    <button class="icon" aria-label={saved ? '북마크 해제' : '북마크 추가'} title={saved ? '북마크 해제' : '북마크 추가'}
      aria-pressed={saved} class:chosen={saved} onclick={bookmark}>
      <Bookmark size={19} fill={saved ? 'currentColor' : 'none'} />
    </button>
  </div>

  {#if report.delivery}
    {@const plan = report.delivery}
    <div class="measure">2027년 2분기 납품 예정액</div>
    <div class="result">
      <h2>{plan.revised}억 원</h2><span>정정 전보다 {plan.original - plan.revised}억 원 감소</span>
    </div>
    <Trend {plan}/>
  {:else}
    <div class="measure">{report.kind} · {report.topic}</div>
    <h2>{report.headline}</h2>
  {/if}

  <p class="summary">{report.summary}</p>
  <button class="record" onclick={() => inspect(true)}>
    <span class="bulb"><Lightbulb size={18}/></span>
    <span class="link"><small>{report.record.name}</small>{report.record.claim}</span>
    <ChevronRight size={17}/>
  </button>

  <div class="evidence">
    <div class="row">
      <h3>{report.conflict ? '엇갈린 근거' : report.candidate ? '검토 근거' : '판단의 근거'}</h3>
      <button class="more" onclick={() => inspect(false)}>{sourceTitle} <ArrowUpRight size={15} /></button>
    </div>
    {#each report.evidence as source}
      <div class="evidence-row">
        <span>{source.label}</span>
        <p>{source.highlight}{#if source.copies} · 재인용 {source.copies.length}건{/if}</p>
      </div>
    {/each}
  </div>
  <div class="next">
    <div><CalendarDays size={15}/>다음 확인 <span>{report.when}</span></div>
    <p>{report.next}</p>
  </div>
</article>

<dialog bind:this={sheet} aria-label={showRecord ? report.record.name : sourceTitle}>
  <div class="dialog-head">
    <h2>{showRecord ? report.record.name : sourceTitle}</h2>
    <button class="icon" aria-label="닫기" onclick={() => sheet.close()}><X size={20}/></button>
  </div>
  <p class="caption">{report.company} · {report.topic} · 가상 사례</p>
  {#if showRecord}
    <div class="excerpt">
      <b>{report.record.date} 기준 · {report.candidate ? '검토 중' : '당시 기록'}</b>
      <blockquote>{report.record.claim}</blockquote>
    </div>
    <div class="excerpt">
      <b>{report.candidate ? '적용 범위와 제한' : '판단을 바꿀 조건'}</b>
      <p class="hint">{report.record.condition}</p>
    </div>
    <div class="excerpt">
      <b>12.{report.day} 확인 · {report.impact}</b>
      <p class="hint">{report.summary}</p>
    </div>
  {:else}
    {#each report.evidence as source}
      {@const parts = source.text.split(source.highlight)}
      <div class="excerpt">
        <b><BookOpenText size={15}/>{source.label} · {source.location}</b>
        <blockquote>{parts[0]}<mark>{source.highlight}</mark>{parts[1]}</blockquote>
        {#if source.copies}
          <details>
            <summary>같은 원발언을 인용한 자료 {source.copies.length}건</summary>
            {#each source.copies as copy}<p>{copy}</p>{/each}
          </details>
        {/if}
      </div>
    {/each}
  {/if}
  <button class="switch" onclick={() => inspect(!showRecord)}>
    {showRecord ? sourceTitle : report.record.name + ' 보기'}<ChevronRight size={16}/>
  </button>
</dialog>

<style>
  .reader { padding:clamp(20px,1.9vw,30px); border:1px solid var(--rule); border-radius:22px;
    box-shadow:0 3px 10px #19293506,0 1px 3px #19293505; background:var(--paper); }
  .company,.row,.record,.defer,.more,.result,.next div,.switch { display:flex; align-items:center; }
  .company { gap:10px; margin-bottom:22px; }
  .identity { margin-right:auto; display:grid; gap:2px; }
  b { font-size:15px; font-weight:740; }
  .identity span,small { font-size:12px; font-weight:560; color:var(--muted); }
  .defer,.more,.switch { justify-content:center; gap:5px; font-size:13px; font-weight:640; }
  .defer { color:var(--sub); padding:0 10px; min-height:34px; border-radius:10px; background:var(--wash); }
  .defer:hover,.defer.chosen,.icon.chosen,.switch { background:var(--tint); color:var(--accent); }
  .icon:not(.chosen) { color:var(--sub); border:1px solid var(--rule); }
  .measure { color:var(--sub); font-size:14px; font-weight:640; margin-bottom:5px; }
  h2 { font-size:21px; line-height:1.35; letter-spacing:-.035em; }
  .result { gap:12px; flex-wrap:wrap; }
  .result h2 { font-size:30px; font-weight:800; letter-spacing:-.05em; }
  .result span { color:var(--orange); font-size:13px; font-weight:650; }
  .summary,.next p { color:var(--sub); font-size:14px; line-height:1.65; font-weight:510; }
  .summary { margin:12px 0 16px; }
  .record { background:var(--wash); width:100%; border-radius:14px; text-align:left; padding:14px; gap:12px; font-weight:640; line-height:1.5; }
  .record:hover { background:var(--tint); }
  .link { display:grid; gap:3px; flex:1; }
  .bulb { width:32px; height:32px; background:light-dark(#ffedc7,#594223); color:light-dark(#b87614,#ffc562);
    border-radius:11px; display:grid; place-content:center; }
  .more { color:var(--accent); min-height:32px; }
  .more:hover { text-decoration:underline; text-underline-offset:3px; }
  .row { justify-content:space-between; margin:15px 0 6px; }
  h3 { font-size:16px; font-weight:750; margin:0; }
  .evidence-row { display:flex; gap:12px; align-items:baseline; margin:7px 0; font-weight:570; }
  .evidence-row span { color:var(--muted); font-size:13px; flex:0 0 4.6em; }
  .next { border-top:1px solid var(--rule); margin-top:18px; padding-top:16px; }
  .next div { gap:7px; color:var(--accent); font-weight:690; }
  .next span { font-size:12px; color:var(--muted); margin-left:auto; font-weight:560; }
  .next p,.hint { margin-top:6px; }
  .switch { padding:11px 14px; border-radius:12px; width:100%; }
  blockquote { white-space:pre-line; }
  details { margin-top:9px; font-size:13px; color:var(--sub); }
  summary { cursor:pointer; color:var(--accent); margin-bottom:6px; }
  @media(max-width:760px) {
    .reader { border:0; border-radius:0; padding:0; box-shadow:none; }
    .company { gap:7px; }
    .identity span { font-size:11px; }
    .defer { font-size:12px; padding-inline:8px; }
    .record { gap:8px; padding:12px; }
  }
</style>
