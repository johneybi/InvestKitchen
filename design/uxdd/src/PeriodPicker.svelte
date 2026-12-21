<script lang="ts">
  import { tick } from 'svelte';
  import { CalendarDays, Check, ChevronDown } from '@lucide/svelte';
  import { asOfDay } from './library';

  let { days = $bindable() }: { days: number } = $props();
  const periods = [1, 3, 7];
  const menuId = $props.id();
  const label = (n: number) => n === 1 ? '오늘' : '최근 ' + n + '일';
  const range = (n: number) => n === 1 ? '12.' + asOfDay : '12.' + String(asOfDay - n + 1).padStart(2, '0') + ' – 12.' + asOfDay;
  let root: HTMLDivElement;
  let trigger: HTMLButtonElement;
  const options: HTMLButtonElement[] = [];
  let open = $state(false);

  async function expand() {
    open = true;
    await tick();
    options[periods.indexOf(days)]?.focus({ preventScroll: true });
  }
  function close() {
    open = false;
    trigger.focus({ preventScroll: true });
  }
  function dismiss(event: Event) {
    if (open && !root.contains(event.target as Node)) open = false;
  }
  function navigate(event: KeyboardEvent, index: number) {
    switch (event.key) {
      case 'ArrowDown': index = (index + 1) % periods.length; break;
      case 'ArrowUp': index = (index + periods.length - 1) % periods.length; break;
      case 'Home': index = 0; break;
      case 'End': index = periods.length - 1; break;
      case 'Escape':
        event.preventDefault();
        event.stopPropagation();
        close();
        return;
      case 'Tab':
        close();
        return;
      default: return;
    }
    event.preventDefault();
    options[index].focus({ preventScroll: true });
  }
</script>

<svelte:window onpointerdown={dismiss} onfocusin={dismiss} />

<div class="period-picker" bind:this={root}>
  <button class="trigger" bind:this={trigger} aria-label={'조회 기간, ' + label(days)}
    aria-haspopup="menu" aria-controls={open ? menuId : undefined} aria-expanded={open}
    onclick={() => open ? close() : expand()}
    onkeydown={(event) => {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        expand();
      }
    }}>
    <CalendarDays size={16}/>{label(days)}<ChevronDown size={15}/>
  </button>
  {#if open}
    <div class="choices" id={menuId} role="menu" aria-label="조회 기간">
      {#each periods as n, i}
        <button role="menuitemradio" aria-checked={days === n} tabindex="-1"
          bind:this={options[i]} onkeydown={(event) => navigate(event, i)}
          onclick={() => { days = n; close(); }}>
          <span>{label(n)}</span>
          <small>{range(n)}</small>
          {#if n === days}<Check size={16} strokeWidth={2.6}/>{/if}
        </button>
      {/each}
    </div>
  {/if}
</div>

<style>
  .period-picker { position:relative; justify-self:end; }
  .trigger {
    display:flex; align-items:center; justify-content:flex-end; gap:7px;
    min-height:35px; min-width:115px;
    color:var(--sub); font-size:13px; font-weight:650; white-space:nowrap;
  }
  .trigger :global(svg:last-child) { transition:transform .24s var(--ease); }
  .trigger:hover, .trigger[aria-expanded=true] { color:var(--accent); }
  .trigger[aria-expanded=true] :global(svg:last-child) { transform:rotate(180deg); }
  .choices {
    position:absolute; top:calc(100% + 7px); right:0; z-index:2;
    padding:6px; width:222px; max-width:calc(100vw - 36px);
    border:1px solid var(--rule); border-radius:16px; background:var(--paper);
    box-shadow:0 3px 7px #162f4510,0 12px 35px #162f451a;
    transform-origin:top right; animation:reveal .2s var(--ease);
  }
  @keyframes reveal { from { opacity:0; transform:scale(.965) translateY(-4px); } }
  .choices button {
    display:grid; grid-template-columns:1fr auto 16px; gap:10px; align-items:center;
    width:100%; padding:0 11px; height:43px; border-radius:10px;
    text-align:left; font-size:14px; font-weight:620;
  }
  .choices button:hover { background:var(--wash); }
  .choices button:focus-visible { outline-offset:-2px; }
  .choices button[aria-checked=true] { background:var(--tint); color:var(--accent); font-weight:730; }
  small { color:var(--muted); font-size:12px; font-weight:530; letter-spacing:0; }
  [aria-checked=true] small { color:inherit; }
  @media (max-width:760px) {
    .trigger { min-height:38px; min-width:98px; gap:5px; }
    .choices button { height:46px; }
  }
  @media (max-width:360px) {
    .trigger { min-width:83px; }
    .trigger :global(svg:first-child) { display:none; }
  }
</style>
