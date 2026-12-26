<script lang="ts">
  import { api, statusLabel, type Counts, type Folder, type Status, type Subfolder } from './api'
  import StatusMark from './StatusMark.svelte'
  import { inDesktopApp, openReleasePage, pickFolder } from './native'

  let {
    view = $bindable(),
    status = $bindable(),
    typing = $bindable(false),
    folderId = $bindable(),
    subfolder = $bindable(),
    counts,
    folders,
    trees,
    onopenfolder,
    onaddfolder,
    onremovefolder,
    onrescan,
  }: {
    view: 'library' | 'settings'
    status: Status | null
    typing?: boolean
    folderId: number | null
    subfolder: string
    counts: Counts | null
    folders: Folder[]
    trees: Record<number, Subfolder[]>
    onopenfolder: (id: number) => Promise<void>
    onaddfolder: (path: string) => Promise<void>
    onremovefolder: (id: number) => void
    onrescan: () => void
  } = $props()

  const filters: (Status | null)[] = [null, 'missing', 'has-lyrics', 'embedded', 'error']

  // Show the folder's own name; the full path is in the tooltip.
  const folderName = (path: string) => path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || path
  // A network folder's local path is long and system-made, so show its address.
  const folderPath = (folder: Folder) => (folder.url ? decodeURIComponent(folder.url) : folder.path)
  // Which folders are open, as "id" or "id/sub/folder".
  let open = $state<Record<string, boolean>>({})
  function toggle(id: number, path = '') {
    const key = path ? `${id}/${path}` : `${id}`
    open[key] = !open[key]
    if (!path && open[key]) onopenfolder(id).catch(() => (open[key] = false))
  }
  // A subfolder shows when every folder above it is open.
  const shown = (id: number) => (trees[id] ?? []).filter((s) => {
    const parts = [`${id}`, ...s.path.split('/')]
    return parts.slice(0, -1).every((_, i) => open[parts.slice(0, i + 1).join('/')])
  })
  const hasInside = (id: number, path: string) => trees[id].some((s) => s.path.startsWith(path + '/'))
  function choose(id: number, path = '') {
    view = 'library'
    const again = folderId === id && subfolder === path
    folderId = again ? null : id
    subfolder = again ? '' : path
  }

  // In Docker the music folder and the settings come from the container's configuration.
  let managed = $state(true)
  api.health().then((h) => (managed = h.managed)).catch(() => (managed = false))

  let newPath = $state('')
  let connecting = $state(false)
  let newVersion = $state<string | null>(null)
  if (inDesktopApp) api.update().then((u) => (newVersion = u.version)).catch(() => {})
  let addError = $state<string | null>(null)

  export async function add() {
    addError = null
    if (inDesktopApp) {
      const picked = await pickFolder()
      if (picked) await submit(picked)
      return
    }
    typing = true
  }

  async function submit(path: string) {
    addError = null
    connecting = typing
    try {
      await onaddfolder(path)
      typing = false
      newPath = ''
    } catch (e) {
      addError = (e as Error).message
    } finally {
      connecting = false
    }
  }
</script>

{#snippet twist(id: number, path: string, name: string)}
  {@const isOpen = !!open[path ? `${id}/${path}` : `${id}`]}
  <button class="twist" class:open={isOpen} aria-expanded={isOpen} aria-label="Folders in {name}"
    onclick={() => toggle(id, path)}>
    <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M4.5 2.5 8 6l-3.5 3.5" /></svg>
  </button>
{/snippet}

<nav class="side" aria-label="Library">
  <h1 class="app">audio2lrc</h1>

  <ul class="list filters" role="list">
    {#each filters as f (f ?? 'all')}
      <li>
        <button
          class="item"
          class:on={view === 'library' && status === f}
          aria-current={view === 'library' && status === f ? 'page' : undefined}
          onclick={() => { view = 'library'; status = f }}
        >
          {#if f}<StatusMark status={f} />{:else}<span class="all" aria-hidden="true"></span>{/if}
          <span class="name">{f ? statusLabel[f] : 'All songs'}</span>
          <span class="count mono">{counts ? counts[f ?? 'all'] : ''}</span>
        </button>
      </li>
    {/each}
  </ul>

  <h2 class="group">Music folders</h2>
  <ul class="list folders" class:tall={Object.values(open).some(Boolean)} role="list">
    {#each folders as folder (folder.id)}
      <li class="folder" class:on={view === 'library' && folderId === folder.id && !subfolder}>
        {@render twist(folder.id, '', folderName(folderPath(folder)))}
        <button class="item" onclick={() => choose(folder.id)} title={folderPath(folder)}
          aria-current={view === 'library' && folderId === folder.id && !subfolder ? 'page' : undefined}>
          <span class="name">{folderName(folderPath(folder))}</span>
          <span class="count mono">{folder.tracks}</span>
        </button>
        {#if !managed}
          <button class="remove" title="Stop watching {folderPath(folder)}" aria-label="Remove {folderPath(folder)}"
            onclick={() => onremovefolder(folder.id)}>×</button>
        {/if}
      </li>
      {#each shown(folder.id) as sub (sub.path)}
        {@const names = sub.path.split('/')}
        {@const on = view === 'library' && folderId === folder.id && subfolder === sub.path}
        <li class="folder" class:on style:padding-left="{Math.min(names.length, 6) * 12}px">
          {#if hasInside(folder.id, sub.path)}{@render twist(folder.id, sub.path, names[names.length - 1])}
          {:else}<span class="twist" aria-hidden="true"></span>{/if}
          <button class="item" onclick={() => choose(folder.id, sub.path)} title={sub.path}
            aria-current={on ? 'page' : undefined}>
            <span class="name">{names[names.length - 1]}</span>
            <span class="count mono">{sub.tracks}</span>
          </button>
        </li>
      {/each}
    {/each}
  </ul>
  {#if typing}
    <form class="addform" onsubmit={(e) => { e.preventDefault(); submit(newPath) }}>
      <!-- svelte-ignore a11y_autofocus -->
      <input class="field" bind:value={newPath} disabled={connecting}
        placeholder={inDesktopApp ? 'smb://nas/music' : '/path/to/music or smb://nas/music'}
        aria-label={inDesktopApp ? 'Network folder address' : 'Folder path or network address'} autofocus />
      {#if connecting}<p class="hint" role="status">Connecting… If a sign-in window opens, enter your password there.</p>{/if}
      <div class="row">
        <button class="btn" type="submit" disabled={connecting || !newPath.trim()}>Add folder</button>
        <button class="btn quiet" type="button" disabled={connecting} onclick={() => { typing = false; addError = null }}>Cancel</button>
      </div>
    </form>
  {:else}
    <div class="row">
      {#if !managed}<button class="btn quiet small" onclick={add}>Add folder</button>{/if}
      {#if inDesktopApp}<button class="btn quiet small" onclick={() => { addError = null; typing = true }}>Add network folder</button>{/if}
      {#if folders.length}<button class="btn quiet small" onclick={onrescan}>Rescan</button>{/if}
    </div>
  {/if}
  {#if addError}<p class="error" role="alert">{addError}</p>{/if}

  <div class="bottom">
    {#if newVersion}
      <button class="item" title="Open the download page" onclick={openReleasePage}>
        <span class="name">Update available: {newVersion}</span>
      </button>
    {/if}
    {#if !managed}
      <button class="item" class:on={view === 'settings'} aria-current={view === 'settings' ? 'page' : undefined}
        onclick={() => (view = 'settings')}>
        <span class="name">Settings</span>
      </button>
    {/if}
  </div>
</nav>

<style>
  .side {
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 18px 12px 14px;
    background: var(--paper-sunk);
    overflow: auto;
  }
  .app {
    font-size: var(--t-xl);
    font-weight: 750;
    letter-spacing: -0.01em;
    margin: 0 8px 14px;
    font-variation-settings: 'MONO' 0, 'CASL' 0.4;
  }
  .group {
    font-size: var(--t-sm);
    font-weight: 600;
    color: var(--ink-soft);
    margin: 18px 8px 4px;
  }
  .list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 1px; }
  .item {
    appearance: none;
    width: 100%;
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 6px 8px;
    border: 0;
    border-radius: var(--radius-control);
    background: transparent;
    text-align: left;
    font-size: var(--t-md);
    cursor: pointer;
  }
  .item:hover { background: var(--paper); }
  .item.on, .folder.on .item { background: var(--paper-raised); font-weight: 600; }
  .all { width: 9px; height: 9px; border-radius: 2px; background: var(--ink-faint); flex: none; }
  .name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .count { font-size: var(--t-sm); color: var(--ink-faint); }
  .folder { display: flex; align-items: center; }
  .folder .item { flex: 1; width: auto; min-width: 0; }
  .folder .item { padding-left: 4px; }
  /* A long tree scrolls by itself, so the buttons below it stay in reach. */
  .folders.tall { flex: 0 1 auto; min-height: 96px; overflow: auto; }
  .twist {
    appearance: none; border: 0; padding: 0; background: transparent; color: var(--ink-soft);
    width: 24px; height: 24px; flex: none; display: grid; place-items: center; border-radius: 4px;
  }
  button.twist { cursor: pointer; }
  button.twist:hover { color: var(--ink); background: var(--paper); }
  .twist path { fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
  .twist.open svg { transform: rotate(90deg); }
  .remove {
    appearance: none; border: 0; background: transparent; color: var(--ink-faint);
    width: 24px; height: 24px; border-radius: 4px; cursor: pointer; font-size: 1rem;
  }
  .remove:hover { color: var(--ink); background: var(--paper); }
  .row { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
  .small { font-size: var(--t-sm); padding: 4px 8px; }
  .addform { display: flex; flex-direction: column; gap: 6px; margin-top: 4px; }
  .hint { color: var(--ink-soft); font-size: var(--t-sm); margin: 0; }
  .error { color: var(--warn); font-size: var(--t-sm); margin: 4px 8px; }
  .bottom { margin-top: auto; padding-top: 12px; }
  @media (max-width: 860px) {
    .side { height: auto; }
    .filters { flex-flow: row wrap; }
    .folders.tall { max-height: 50vh; }
  }
</style>
