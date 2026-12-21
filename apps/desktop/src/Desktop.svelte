<script lang="ts">
  import { onMount } from 'svelte';
  import { invoke } from '@tauri-apps/api/core';
  import App from '../../web/src/App.svelte';
  import { createNativeTransport } from './nativeTransport';

  const transport = createNativeTransport(invoke);
  let phase = $state<'loading' | 'ready' | 'needs_setup' | 'unavailable'>('loading');
  let password = $state('');
  let repeat = $state('');
  let error = $state('');

  async function connect() {
    phase = 'loading';
    try { phase = await invoke('start_local_service'); }
    catch { phase = 'unavailable'; }
  }

  async function initialize(event: SubmitEvent) {
    event.preventDefault();
    if (password !== repeat) { error = '암호가 일치하지 않습니다.'; return; }
    const credentials = password;
    password = repeat = '';
    try {
      await invoke('initialize_local_profile', { password: credentials });
      await connect();
    } catch { error = '프로필을 생성하지 못했습니다.'; }
  }

  onMount(() => { void connect(); });
</script>

{#if phase === 'ready'}
  <App nativeTransport={transport} />
{:else}
  <main class="desktop-setup">
    <h1>InvestKitchen</h1>
    {#if phase === 'loading'}
      <p role="status">로컬 서비스를 준비하고 있습니다.</p>
    {:else if phase === 'needs_setup'}
      <h2>처음 사용할 로컬 프로필</h2>
      <p>등록할 사용자는 local입니다. 암호를 입력해 빈 프로필을 만듭니다.</p>
      <form onsubmit={initialize}>
        <label>암호 <input type="password" bind:value={password} minlength="16" maxlength="512" required /></label>
        <label>암호 확인 <input type="password" bind:value={repeat} minlength="16" maxlength="512" required /></label>
        <button type="submit">프로필 생성</button>
        {#if error}<p role="alert">{error}</p>{/if}
      </form>
    {:else}
      <p role="alert">로컬 서비스에 연결할 수 없습니다. 개발 환경과 프로필을 확인하세요.</p>
      <button onclick={connect}>다시 연결</button>
    {/if}
  </main>
{/if}

<style>
  .desktop-setup { max-width: 480px; margin: 10vh auto; padding: 24px; }
  form, label { display: grid; gap: 12px; }
</style>
