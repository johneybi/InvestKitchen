<script lang="ts">
  import type { Report } from './library';
  let { plan }: { plan: NonNullable<Report['delivery']> } = $props();
</script>

<div class="chart">
  {#each [plan.original, plan.revised] as value, i}
    <div class="bar">
      <span>{i ? '정정 후' : '정정 전'}</span>
      <div><i style:width={100 * value / plan.original + '%'}></i></div>
      <b>{value}억 원</b>
    </div>
  {/each}
  <div class="threshold"><span style:right={100 - 100 * plan.threshold / plan.original + '%'}>확정액 기준 {plan.threshold}억 원</span></div>
</div>

<style>
  .chart { position:relative; padding:0 0 29px; margin:18px 0 13px; }
  .bar { display:grid; grid-template-columns:50px 1fr 62px; align-items:center; color:var(--muted); font-size:13px; font-weight:570; }
  .bar + .bar { margin-top:10px; color:var(--accent); }
  .bar b { font-size:13px; text-align:right; }
  .bar div { background:var(--wash); border-radius:5px; }
  .bar i { display:block; height:13px; border-radius:5px; background:light-dark(#c6d0d8,#657582); }
  .bar + .bar i { background:var(--blue); }
  .threshold { position:absolute; inset:0 62px 0 50px; }
  .threshold span { position:absolute; white-space:nowrap; bottom:0; transform:translateX(50%); color:var(--sub); font-size:12px; font-weight:650; }
  .threshold span::before { position:absolute; content:''; border-left:1.5px dashed currentColor; left:50%; bottom:calc(100% + 6px); height:57px; }
</style>
