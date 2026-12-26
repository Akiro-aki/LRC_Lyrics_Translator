<script lang="ts">
  import { SvelteSet } from 'svelte/reactivity'
  import { basename, sourceName, statusLabel, syncLabel, type LyricsKind, type Sort, type Status, type Track, type WriteOptions } from './api'
  import StatusMark from './StatusMark.svelte'
  import WriteOptionsForm from './WriteOptionsForm.svelte'

  let {
    items,
    total,
    status,
    missingHere,
    query = $bindable(),
    lyrics = $bindable(),
    sort = $bindable(),
    selectedId = $bindable(),
    loading,
    busy,
    hasFolders,
    onmore,
    onpick,
    onbatch,
    onaddfolder,
  }: {
    items: Track[]
    total: number
    status: Status | null
    missingHere: number
    query: string
    lyrics: LyricsKind
    sort: Sort
    selectedId: number | null
    loading: boolean
    busy: boolean
    hasFolders: boolean
    onmore: () => void
    onpick: () => void
    onbatch: (options: WriteOptions, ids?: number[]) => void
    onaddfolder: () => void
  } = $props()

  const reversed: Record<Sort, Sort> = {
    artist: 'artist-desc', 'artist-desc': 'artist',
    'lyrics-worst': 'lyrics-best', 'lyrics-best': 'lyrics-worst',
    translated: 'untranslated', untranslated: 'translated',
  }

  let batchOpen = $state(false)
  let batchOptions = $state<WriteOptions>({ target_lang: null, romanize: false, format: 'lrc', word_timing: null, overwrite: false })

  // Ticked songs. Only the ones listed right now count, so no hidden song is ever changed.
  const ticked = new SvelteSet<number>()
  const picked = $derived(items.filter((t) => ticked.has(t.id)))
  const picking = $derived(picked.length > 0)
  const ownFiles = $derived(picked.some((t) => t.lyrics_owner === 'user'))
  let lastTicked: number | null = null

  // "Start" must not switch between the ticked songs and every missing song while the form is open.
  $effect(() => {
    void picking
    batchOpen = false
  })

  function tick(t: Track, range: boolean) {
    const to = items.indexOf(t)
    const from = range ? items.findIndex((x) => x.id === lastTicked) : -1
    const on = !ticked.has(t.id)
    for (const x of from < 0 ? [t] : items.slice(Math.min(from, to), Math.max(from, to) + 1)) {
      if (on) ticked.add(x.id)
      else ticked.delete(x.id)
    }
    lastTicked = t.id
  }

  function tickAll() {
    if (picked.length === items.length) ticked.clear()
    else for (const t of items) ticked.add(t.id)
  }

  function open(t: Track, e: MouseEvent) {
    if (e.ctrlKey || e.metaKey || e.shiftKey) return tick(t, e.shiftKey)
    selectedId = t.id
    onpick()
  }

  function start() {
    const options = { ...batchOptions, overwrite: ownFiles && batchOptions.overwrite }
    onbatch(options, picking ? picked.map((t) => t.id) : undefined)
    batchOpen = false
    batchOptions.overwrite = false
    ticked.clear()
  }

  function detail(t: Track): string {
    if (t.status === 'error') return 'Unreadable file'
    if (t.lyrics_sync) {
      const src = t.lyrics_owner === 'ours' ? sourceName(t.lyrics_source) : 'your own file'
      return `${syncLabel[t.lyrics_sync]}, ${src}${t.target_lang ? `, ${t.target_lang}` : ''}`
    }
    return statusLabel[t.status]
  }

  // One row takes the Tab key; the arrow keys move between rows.
  const tabStop = $derived(items.some((t) => t.id === selectedId) ? selectedId : items[0]?.id)

  function keynav(e: KeyboardEvent) {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
    e.preventDefault()
    const i = items.findIndex((t) => t.id === selectedId)
    const next = items[Math.max(0, Math.min(items.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))]
    if (next) {
      selectedId = next.id
      document.getElementById(`track-${next.id}`)?.focus()
    }
  }
</script>

<section class="list">
  <div class="top">
    <input class="field search" type="search" bind:value={query} placeholder="Search songs"
      aria-label="Search songs" />
    {#if picking}
      <button class="btn primary" onclick={() => (batchOpen = !batchOpen)} disabled={busy} aria-expanded={batchOpen}>
        Find lyrics for {picked.length} selected
      </button>
    {:else if missingHere > 0 && !lyrics && (status === null || status === 'missing')}
      <button class="btn primary" onclick={() => (batchOpen = !batchOpen)} disabled={busy} aria-expanded={batchOpen}>
        Find lyrics for {missingHere} {missingHere === 1 ? 'song' : 'songs'}
      </button>
    {/if}
  </div>
  {#if batchOpen && (picking || !lyrics)}
    <div class="batch">
      {#if picking}
        <p class="explain">Saves the best lyrics found for {picked.length === 1 ? 'the selected song' : `each of the ${picked.length} selected songs`},
          replacing any audio2lrc saved before. Songs no source knows stay as they are.</p>
      {:else}
        <p class="explain">Saves the best lyrics found for each of the {missingHere} songs without lyrics. Songs no
          source knows stay as they are, and you can retry them later.</p>
      {/if}
      <WriteOptionsForm bind:options={batchOptions} showOverwrite={ownFiles} />
      <div class="batch-actions">
        <button class="btn primary" disabled={busy} onclick={start}>Start</button>
        <button class="btn quiet" onclick={() => (batchOpen = false)}>Cancel</button>
      </div>
    </div>
  {/if}

  {#if !hasFolders}
    <div class="empty">
      <p class="lead">Add a music folder to begin.</p>
      <p>audio2lrc reads the songs' tags, shows which ones have no lyrics, and saves a lyrics file next to each song.</p>
      <button class="btn primary" onclick={onaddfolder}>Add music folder</button>
    </div>
  {:else}
    <div class="bar">
      {#if items.length}
        <input class="tick" type="checkbox" checked={picked.length === items.length} indeterminate={picking && picked.length < items.length}
          onclick={tickAll} aria-label="Select all listed songs" title="Select all listed songs" />
      {/if}
      <p class="total" role="status">{picking ? `${picked.length} of ${total} selected` : `${total} ${total === 1 ? 'song' : 'songs'}`}</p>
      <label class="sort">
        Show
        <select class="field" bind:value={lyrics}>
          <option value="">Everything</option>
          <option value="word">Word by word</option>
          <option value="line">Line by line</option>
          <option value="plain">Plain text</option>
          <option value="translated">Translated</option>
          <option value="untranslated">Not translated</option>
        </select>
      </label>
    </div>
    <div class="bar">
      <label class="sort">
        Sort by
        <select class="field" bind:value={sort}>
          <option value="artist">Artist, A to Z</option>
          <option value="artist-desc">Artist, Z to A</option>
          <option value="lyrics-worst">No lyrics first</option>
          <option value="lyrics-best">Best synced first</option>
          <option value="translated">Translated first</option>
          <option value="untranslated">Not translated first</option>
        </select>
      </label>
      <button class="reverse" title="Reverse the order" aria-label="Reverse the order" onclick={() => (sort = reversed[sort])}>
        <svg viewBox="0 0 12 12" width="14" height="14" aria-hidden="true"><path d="M3.5 10V2M1.5 4l2-2 2 2M8.5 2v8M6.5 8l2 2 2-2" /></svg>
      </button>
    </div>
    {#if items.length === 0 && !loading}
      <div class="empty">
        <p class="lead">{query ? 'No songs match your search.' : lyrics ? 'No songs match this filter.' : status === 'missing' ? 'Every song has lyrics.' : 'No songs here.'}</p>
      </div>
    {:else}
      <ul class="rows" role="list" aria-label="Songs">
        {#each items as t (t.id)}
          <li>
            <input class="tick" type="checkbox" checked={ticked.has(t.id)} onclick={(e) => tick(t, e.shiftKey)}
              onkeydown={keynav} tabindex={t.id === tabStop ? 0 : -1} aria-label="Select {t.title ?? basename(t.path)}" />
            <button id="track-{t.id}" class="row" class:on={selectedId === t.id} onclick={(e) => open(t, e)}
              onkeydown={keynav} aria-current={selectedId === t.id ? 'true' : undefined} tabindex={t.id === tabStop ? 0 : -1}>
              <StatusMark status={t.status} />
              <span class="main">
                <span class="title">{t.title ?? basename(t.path)}</span>
                <span class="sub">{[t.artist, t.album].filter(Boolean).join(', ') || basename(t.path)}</span>
              </span>
              <span class="detail">{detail(t)}</span>
            </button>
          </li>
        {/each}
      </ul>
      {#if items.length < total}
        <button class="btn quiet more" onclick={onmore} disabled={loading}>Show more</button>
      {/if}
    {/if}
  {/if}
</section>

<style>
  .list {
    height: 100%;
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .top { display: flex; gap: 8px; padding: 16px 16px 8px; }
  .search { flex: 1; }
  .batch {
    margin: 0 16px 8px;
    padding: 10px 12px;
    border-radius: var(--radius-control);
    background: var(--paper-sunk);
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .batch-actions { display: flex; gap: 6px; }
  .explain { margin: 0; font-size: var(--t-sm); color: var(--ink-soft); }
  .bar { display: flex; align-items: center; gap: 12px; margin: 0 16px 6px; font-size: var(--t-sm); color: var(--ink-soft); }
  .total { margin: 0; flex: none; }
  .sort { display: flex; align-items: center; gap: 6px; margin-left: auto; min-width: 0; white-space: nowrap; }
  .reverse {
    appearance: none; border: 0; padding: 0; background: transparent; color: var(--ink-soft); cursor: pointer;
    width: 24px; height: 24px; flex: none; display: grid; place-items: center; border-radius: 4px; margin-left: -8px;
  }
  .reverse:hover { color: var(--ink); background: var(--paper-raised); }
  .reverse path { fill: none; stroke: currentColor; stroke-width: 1.2; stroke-linecap: round; stroke-linejoin: round; }
  .sort .field { padding: 3px 6px; font-size: var(--t-sm); min-width: 0; text-overflow: ellipsis; }
  .rows { list-style: none; margin: 0; padding: 0 8px 12px; overflow: auto; flex: 1; outline: none; }
  .rows li { display: flex; align-items: center; }
  .tick { flex: none; width: 16px; height: 16px; margin: 4px; accent-color: var(--cue); cursor: pointer; }
  .rows .tick { margin: 4px 0 4px 12px; }
  .row {
    appearance: none;
    flex: 1;
    min-width: 0;
    display: grid;
    grid-template-columns: 9px minmax(0, 1fr) auto;
    align-items: center;
    gap: 12px;
    padding: 7px 10px;
    border: 0;
    border-radius: var(--radius-control);
    background: transparent;
    text-align: left;
    cursor: pointer;
  }
  .row:hover { background: var(--paper-raised); }
  .row.on { background: var(--signal-soft); }
  .main { display: flex; flex-direction: column; min-width: 0; }
  .title, .sub { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .title { font-size: var(--t-md); font-weight: 560; }
  .sub { font-size: var(--t-sm); color: var(--ink-soft); }
  .detail { font-size: var(--t-xs); color: var(--ink-faint); text-align: right; max-width: 15em; }
  .empty { padding: 40px 24px; max-width: 46ch; color: var(--ink-soft); font-size: var(--t-md); }
  .lead { font-size: var(--t-lg); color: var(--ink); font-weight: 600; margin: 0 0 8px; }
  .empty .btn { margin-top: 10px; }
  .more { align-self: center; margin: 0 0 12px; }
  @media (max-width: 860px) {
    .list { height: auto; }
    .rows { flex: none; max-height: max(50vh, 240px); }
  }
  @media (max-width: 480px) {
    .top { flex-wrap: wrap; }
    .search { flex: 1 1 100%; }
    .detail { grid-column: 2; text-align: left; max-width: none; }
    .row { row-gap: 0; }
  }
</style>
