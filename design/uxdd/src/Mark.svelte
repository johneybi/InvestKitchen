<script lang="ts">
  let { id, size = 38 }: { id: string; size?: number } = $props();
</script>

<svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true" fill="none">
  {#if id === 'brand'}
    <path d="M4 27C4 19 10 13 17 12V9a3 3 0 0 1 6 0v3c8 1 13 7 13 15H4Z" fill="#528af0"/>
    <path d="M3 30h34c-1 3-3 5-7 5H10c-4 0-6-2-7-5Z" fill="#2760c9"/>
    <path d="M12 23v-1m6 1v-4m6 4v-7" stroke="white" stroke-width="3" stroke-linecap="round"/>
    <path d="m33 2 1.7 4.3L39 8l-4.3 1.7L33 14l-1.7-4.3L27 8l4.3-1.7Z" fill="#efab42"/>
  {:else if id === 'chef'}
    <circle cx="20" cy="20" r="20" fill="#ffe5b2"/>
    <path d="M6 38q14-16 28 0" fill="#658fdd"/>
    <rect x="9" y="12" width="22" height="21" rx="10.5" fill="#ffce91" stroke="#503628" stroke-width="1.4"/>
    <path d="M11 19v-3a5.2 5.2 0 1 1 4-9 6.5 6.5 0 0 1 11 0 5.2 5.2 0 1 1 3 9v3Z" fill="white" stroke="#503628" stroke-width="1.4"/>
    <path d="M16 23v1m8-1v1m-6 3q2 2.5 4 0" stroke="#503628" stroke-width="1.9" stroke-linecap="round"/>
    <path d="M12 26h2m12 0h2" stroke="#f58d76" stroke-width="2" stroke-linecap="round"/>
  {:else if id === 'chip'}
    <circle cx="20" cy="20" r="20" fill="#3878ed"/>
    <path d="m8 19 5-8h6l-5 8zm12 0 5-8h6l-5 8zm-6 10 5-8h6l-5 8Z" fill="white"/>
    <path d="M8 19h6l5 10h-6z" fill="#abcdff"/>
  {:else if id === 'power'}
    <circle cx="20" cy="20" r="20" fill="#ffeed4"/>
    <path d="M20 7h8L17 24H8z" fill="#ffa51f"/>
    <path d="M21 16h11L16 34l3-11h-4z" fill="#ef731c"/>
  {:else if id === 'robot'}
    <circle cx="20" cy="20" r="20" fill="#8163de"/>
    <rect x="8" y="12" width="24" height="18" rx="7" fill="white"/>
    <path d="M15 20v2m10-2v2" stroke="#7956d2" stroke-width="3.5" stroke-linecap="round"/>
    <path d="M20 8v5" stroke="white" stroke-width="2.5" stroke-linecap="round"/>
  {:else if id === 'bio'}
    <circle cx="20" cy="20" r="20" fill="#d4f6e9"/>
    <path d="M15 9a5 5 0 0 1 10 0v22a5 5 0 0 1-10 0Z" transform="rotate(40 20 20)" fill="#23b38b"/>
    <rect x="15" y="5" width="10" height="30" rx="5" transform="rotate(-50 20 20)" fill="#219976" opacity=".72"/>
    <circle cx="20" cy="20" r="4.5" fill="white"/>
  {:else if id === 'material'}
    <circle cx="20" cy="20" r="20" fill="#263b58"/>
    <path d="m8 25 12 6 12-6-12-6z" fill="#7eb5ff"/>
    <path d="m8 20 12 6 12-6-12-6z" fill="#b0d6ff"/>
    <path d="m8 15 12 6 12-6-12-6z" fill="white"/>
  {:else}
    <circle cx="20" cy="20" r="20" fill="#e4f4fb"/>
    <path d="M7 21Q7 9 19 9v12zm14-2h12Q33 31 21 31z" fill="#2eacca"/>
    <path d="M9 24h9v9zm13-8V7l9 9z" fill="#3b82e0"/>
  {/if}
</svg>
