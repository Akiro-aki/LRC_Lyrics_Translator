<script lang="ts">
  import { tick } from 'svelte'
  import { api, type Counts, type Folder, type Job, type LyricsKind, type Sort, type Status, type Subfolder, type Track, type WriteOptions } from './lib/api'
  import JobBar from './lib/JobBar.svelte'
  import SettingsView from './lib/SettingsView.svelte'
  import Sidebar from './lib/Sidebar.svelte'
  import TrackList from './lib/TrackList.svelte'
  import TrackPanel from './lib/TrackPanel.svelte'

  const PAGE = 200

  let view = $state<'library' | 'settings'>('library')
  let status = $state<Status | null>(null)
  let folderId = $state<number | null>(null)
  let subfolder = $state('')
  let trees = $state<Record<number, Subfolder[]>>({}) // subfolders of the opened music folders
  let lyrics = $state<LyricsKind>('')
  let sort = $state<Sort>('artist')
  let query = $state('')
  let items = $state<Track[]>([])
  let total = $state(0)
  let counts = $state<Counts | null>(null)
  let folders = $state<Folder[]>([])
  let selectedId = $state<number | null>(null)
  let loading = $state(false)
  let job = $state<Job | null>(null)
  let fatal = $state<string | null>(null)
  let sidebar = $state<ReturnType<typeof Sidebar>>()
  let songPane = $state<HTMLElement>()

  const running = $derived(job !== null && (job.state === 'running' || job.state === 'queued'))
  const missingHere = $derived(
    folderId === null ? (counts?.missing ?? 0)
      : ((subfolder ? trees[folderId]?.find((s) => s.path === subfolder) : folders.find((f) => f.id === folderId))?.missing ?? 0),
  )

  let want = PAGE // how many songs to show; "Show more" raises it, a new filter resets it
  let latest = 0

  async function refresh() {
    const mine = ++latest
    loading = true
    try {
      const filter = { status, q: query.trim(), folder_id: folderId, subfolder, lyrics, sort }
      const found: Track[] = []
      let res
      do {
        res = await api.tracks({ ...filter, offset: found.length, limit: Math.min(want - found.length, 1000) })
        if (mine !== latest) return // a newer refresh has started
        found.push(...res.items)
      } while (res.items.length && found.length < Math.min(want, res.total))
      items = found
      total = res.total
      counts = res.counts
      await refreshFolders()
      fatal = null
    } catch (e) {
      if (mine === latest) fatal = (e as Error).message
    } finally {
      if (mine === latest) loading = false
    }
  }

  async function refreshFolders() {
    folders = await api.folders()
    await Promise.all(Object.keys(trees).map((id) => loadTree(Number(id))))
  }

  async function loadTree(id: number) {
    trees[id] = await api.subfolders(id)
  }

  // Reload the list whenever a filter changes; typing is debounced.
  let debounce: ReturnType<typeof setTimeout> | undefined
  $effect(() => {
    void status
    void folderId
    void subfolder
    void lyrics
    void sort
    const typed = query
    want = PAGE
    clearTimeout(debounce)
    debounce = setTimeout(() => refresh(), typed ? 200 : 0)
  })

  async function follow(started: Job) {
    job = started
    while (job && (job.state === 'running' || job.state === 'queued')) {
      await new Promise((r) => setTimeout(r, 600))
      try {
        job = await api.job(started.id)
      } catch {
        break
      }
      if (job.kind === 'scan' || job.done % 5 === 0) refresh()
    }
    refresh()
  }

  async function addFolder(path: string) {
    const res = await api.addFolder(path)
    folders = await api.folders()
    follow(res.job)
  }

  async function removeFolder(id: number) {
    await api.removeFolder(id)
    delete trees[id]
    if (folderId === id) { folderId = null; subfolder = '' }
    refresh()
  }

  async function batch(options: WriteOptions, ids?: number[]) {
    follow(await api.batch(ids ? { ids, options } : { status: 'missing', folder_id: folderId, subfolder, options }))
  }

  function changed(t: Track) {
    items = items.map((x) => (x.id === t.id ? t : x))
    api.tracks({ status, q: query.trim(), folder_id: folderId, subfolder, limit: 1 }).then((r) => (counts = r.counts))
    refreshFolders()
  }

  // Pick up a scan that was already running when the window opened.
  api.jobs().then((jobs) => {
    const active = jobs.find((j) => j.state === 'running' || j.state === 'queued')
    if (active) follow(active)
  }).catch(() => {})
</script>

<div class="app">
  <aside class="side">
    <Sidebar bind:this={sidebar} bind:view bind:status bind:folderId bind:subfolder {counts} {folders} {trees}
      onopenfolder={loadTree}      onaddfolder={addFolder} onremovefolder={removeFolder}
      onrescan={async () => follow(await api.scan(folderId))} />
  </aside>

  <main class="main">
    {#if fatal}
      <div class="fatal" role="alert">
        <p>The app can't reach its local server: {fatal}</p>
        <button class="btn" onclick={() => refresh()}>Try again</button>
      </div>
    {/if}
    {#if view === 'settings'}
      <SettingsView />
    {:else}
      <div class="library">
        <div class="songs">
          <TrackList {items} {total} {status} {missingHere} {loading} busy={running}
            hasFolders={folders.length > 0} bind:query bind:lyrics bind:sort bind:selectedId
            onmore={() => { want = items.length + PAGE; refresh() }} onbatch={batch}
            onpick={async () => { await tick(); songPane?.scrollIntoView({ block: 'start' }) }} onaddfolder={() => sidebar?.add()} />
        </div>
        <div class="detail" class:chosen={selectedId !== null} bind:this={songPane}>
          {#if selectedId !== null}
            <TrackPanel trackId={selectedId} onchange={changed} />
          {:else if folders.length}
            <div class="pick">
              <p>Choose a song to see its lyrics, find better ones, or add a translation.</p>
            </div>
          {/if}
        </div>
      </div>
    {/if}
    {#if job}
      <div class="job"><JobBar {job} oncancel={() => job && api.cancelJob(job.id)} ondismiss={() => (job = null)} /></div>
    {/if}
  </main>
</div>

<style>
  .app {
    display: grid;
    grid-template-columns: 236px minmax(0, 1fr);
    height: 100%;
  }
  .side { min-height: 0; border-right: 1px solid var(--rule); }
  .main { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .library {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: clamp(340px, 32vw, 400px) minmax(0, 1fr);
  }
  .songs { min-height: 0; border-right: 1px solid var(--rule); }
  .detail { min-height: 0; min-width: 0; background: var(--paper-raised); }
  .pick { padding: 40px 28px; color: var(--ink-faint); max-width: 40ch; font-size: var(--t-md); }
  .fatal {
    display: flex; align-items: center; gap: 12px; padding: 10px 16px;
    background: var(--cue-soft); font-size: var(--t-md);
  }
  .fatal p { margin: 0; flex: 1; }
  @media (max-width: 860px) {
    /* Narrow or zoomed in: one column, and the page scrolls instead of each pane. */
    .app { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto 1fr; height: auto; min-height: 100%; }
    .side { border-right: 0; border-bottom: 1px solid var(--rule); }
    .library { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto 1fr; }
    .songs { border-right: 0; border-bottom: 1px solid var(--rule); }
    .detail.chosen { min-height: 100vh; } /* room to scroll a picked song to the top */
    .job { position: sticky; bottom: 0; }
    :global(html) { scroll-padding-bottom: 72px; } /* keeps focus clear of the job bar */
  }
</style>
