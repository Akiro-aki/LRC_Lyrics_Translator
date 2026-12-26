<script lang="ts">
  import { api, basename, duration, sourceName, syncLabel, type Alternative, type Track, type TrackDetail, type WriteOptions } from './api'
  import LyricSheet from './LyricSheet.svelte'
  import WriteOptionsForm from './WriteOptionsForm.svelte'
  import { revealFile, inDesktopApp } from './native'

  let { trackId, onchange }: { trackId: number; onchange: (t: Track) => void } = $props()

  let detail = $state<TrackDetail | null>(null)
  let loadError = $state<string | null>(null)
  let mode = $state<'current' | 'versions' | 'paste'>('current')
  let alternatives = $state<Alternative[]>([])
  let chosen = $state(0)
  let searching = $state(false)
  let lookupError = $state<string | null>(null)
  let saving = $state(false)
  let saved = $state(false)
  let saveError = $state<string | null>(null)
  let pasted = $state('')
  let options = $state<WriteOptions>({ target_lang: null, romanize: false, format: 'lrc', word_timing: null, overwrite: false })

  let visit = 0 // goes up on every load, so replies meant for an earlier song are ignored

  async function load(id: number) {
    const mine = ++visit
    detail = null
    loadError = null
    mode = 'current'
    alternatives = []
    lookupError = null
    saveError = null
    saved = false
    searching = false
    saving = false
    try {
      const found = await api.track(id)
      if (mine !== visit) return
      detail = found
      options.target_lang = found.target_lang
    } catch (e) {
      if (mine === visit) loadError = (e as Error).message
    }
  }

  $effect(() => {
    load(trackId)
  })

  const userFile = $derived(detail?.lyrics_owner === 'user')

  async function findVersions() {
    if (!detail) return
    const mine = visit
    mode = 'versions'
    searching = true
    lookupError = null
    alternatives = []
    try {
      const res = await api.lookup(detail.id)
      if (mine !== visit) return
      alternatives = res.alternatives
      chosen = 0
      if (!res.alternatives.length) lookupError = res.error ?? 'No source has lyrics for this song.'
    } catch (e) {
      if (mine === visit) lookupError = (e as Error).message
    } finally {
      if (mine === visit) searching = false
    }
  }

  async function save(kind: 'version' | 'paste') {
    if (!detail) return
    const mine = visit
    saving = true
    saveError = null
    try {
      const track =
        kind === 'version' ? await api.apply(detail.id, chosen, options) : await api.manual(detail.id, pasted, options)
      onchange(track)
      if (mine !== visit) return
      await load(track.id)
      saved = detail?.id === track.id
    } catch (e) {
      if (mine === visit) saveError = (e as Error).message
    } finally {
      if (mine === visit) saving = false
    }
  }

  function describe(t: TrackDetail): string {
    if (t.status === 'error') return `This file can't be read: ${t.error}`
    if (t.lyrics_file) {
      const who = t.lyrics_owner === 'ours' ? `from ${sourceName(t.lyrics_source)}` : 'made outside audio2lrc'
      const sync = t.lyrics_sync ? syncLabel[t.lyrics_sync].toLowerCase() : ''
      const tr = t.target_lang ? `, translated to ${t.target_lang}` : ''
      return `${basename(t.lyrics_file)}: ${sync}, ${who}${tr}.`
    }
    if (t.embedded === 'synced') return 'Synced lyrics are stored inside the audio file. Players that read them need nothing else.'
    if (t.embedded === 'plain') return 'Only unsynced lyrics are stored inside the audio file.'
    return 'No lyrics yet.'
  }

  const current = $derived(alternatives[chosen])

  // Read out by screen readers: only what changed, never the lyrics themselves.
  const announcement = $derived(
    searching ? 'Searching all sources…'
      : mode === 'versions' && alternatives.length ? `${alternatives.length} ${alternatives.length === 1 ? 'version' : 'versions'} found.`
      : saved ? 'Lyrics saved.' : '',
  )
</script>

<section class="panel">
  <p class="visually-hidden" role="status">{announcement}</p>
  {#if loadError}
    <p class="error" role="alert">{loadError}</p>
  {:else if !detail}
    <p class="faint">Loading…</p>
  {:else}
    <header class="head">
      <h2 class="title">{detail.title ?? basename(detail.path)}</h2>
      <p class="meta">
        <span>{[detail.artist, detail.album].filter(Boolean).join(', ') || basename(detail.path)}</span>
        {#if duration(detail.duration)}<span class="mono len">{duration(detail.duration)}</span>{/if}
      </p>
      <p class="state">{describe(detail)}</p>
      <div class="actions">
        <button class="btn primary" onclick={findVersions} disabled={searching || detail.status === 'error'}>
          {searching ? 'Searching all sources…' : 'Find lyrics'}
        </button>
        <button class="btn" onclick={() => (mode = mode === 'paste' ? 'current' : 'paste')} disabled={detail.status === 'error'}>
          Paste lyrics
        </button>
        {#if inDesktopApp}
          <button class="btn quiet" onclick={() => revealFile(detail!.path)}>Show in folder</button>
        {/if}
      </div>
    </header>

    {#if mode === 'versions'}
      <div class="versions">
        {#if searching}
          <p class="faint">Asking every lyrics source. This takes a few seconds.</p>
        {:else if lookupError}
          <p class="error" role="alert">{lookupError}</p>
        {:else}
          <div class="choices" role="radiogroup" aria-label="Lyrics versions">
            {#each alternatives as alt (alt.index)}
              <label class="choice" class:on={chosen === alt.index}>
                <input class="visually-hidden" type="radio" name="version" value={alt.index} bind:group={chosen} />
                <span class="src">{sourceName(alt.source)}</span>
                <span class="kind">{syncLabel[alt.sync]}</span>
                {#if alt.confidence !== null}
                  <span class="conf mono" title="How sure the match is">{Math.round(alt.confidence * 100)}% match</span>
                {/if}
              </label>
            {/each}
          </div>
          {#if current}
            {#if current.attribution}<p class="credit">{current.attribution}</p>{/if}
            <div class="savebar">
              <WriteOptionsForm bind:options showOverwrite={userFile} />
              <button class="btn primary" onclick={() => save('version')} disabled={saving || (userFile && !options.overwrite)}>
                {saving ? 'Saving…' : 'Use this version'}
              </button>
            </div>
            {#if userFile && !options.overwrite}
              <p class="hint">This song has a lyrics file made outside audio2lrc. Tick "Replace lyrics files I made myself" to replace it.</p>
            {/if}
            {#if saveError}<p class="error" role="alert">{saveError}</p>{/if}
            <div class="scroll"><LyricSheet lines={current.lines} /></div>
          {/if}
        {/if}
      </div>
    {:else if mode === 'paste'}
      <div class="paste">
        <label for="paste-box" class="label">Paste LRC, Enhanced LRC or TTML lyrics</label>
        <textarea id="paste-box" class="field box mono" bind:value={pasted} rows="12"
          placeholder="[00:12.34]First line&#10;[00:15.80]Second line"></textarea>
        <div class="savebar">
          <WriteOptionsForm bind:options showOverwrite={userFile} />
          <button class="btn primary" onclick={() => save('paste')} disabled={saving || !pasted.trim() || (userFile && !options.overwrite)}>
            {saving ? 'Saving…' : 'Save lyrics'}
          </button>
        </div>
        {#if saveError}<p class="error" role="alert">{saveError}</p>{/if}
      </div>
    {:else}
      <div class="scroll">
        <LyricSheet lines={detail.lines} empty="Use Find lyrics to search every source, or paste lyrics you already have." />
      </div>
    {/if}
  {/if}
</section>

<style>
  .panel {
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 14px;
    padding: 22px 26px 0;
    min-width: 0;
  }
  .head { display: flex; flex-direction: column; gap: 6px; }
  .title {
    font-family: var(--lyric);
    font-size: var(--t-2xl);
    font-weight: 600;
    line-height: 1.15;
    margin: 0;
    overflow-wrap: anywhere;
  }
  .meta {
    margin: 0;
    display: flex;
    flex-wrap: wrap;
    gap: 4px 14px;
    color: var(--ink-soft);
    font-size: var(--t-md);
  }
  .len { color: var(--ink-faint); font-size: var(--t-sm); padding-top: 1px; }
  .state { margin: 4px 0 0; font-size: var(--t-sm); color: var(--ink-soft); max-width: 70ch; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
  .versions, .paste { display: flex; flex-direction: column; gap: 12px; min-height: 0; flex: 1; }
  .choices { display: flex; flex-wrap: wrap; gap: 6px; }
  .choice {
    position: relative;
    display: grid;
    grid-template-columns: auto;
    text-align: left;
    gap: 1px;
    padding: 7px 12px;
    border-radius: var(--radius-control);
    border: 1px solid var(--rule);
    background: transparent;
    cursor: pointer;
    font-size: var(--t-sm);
  }
  .choice:has(:focus-visible) { outline: 2px solid var(--signal); outline-offset: 2px; }
  .choice.on { border-color: var(--signal); background: var(--signal-soft); }
  .src { font-weight: 600; }
  .kind, .conf { color: var(--ink-soft); }
  .credit { margin: 0; font-size: var(--t-sm); color: var(--ink-faint); }
  .savebar {
    display: flex;
    flex-wrap: wrap;
    align-items: end;
    gap: 10px 16px;
    padding: 10px 12px;
    border-radius: var(--radius-control);
    background: var(--paper-sunk);
  }
  .savebar > :global(.opts) { flex: 1 1 250px; }
  .scroll { overflow: auto; flex: 1; min-height: 0; padding-bottom: 28px; }
  .label { font-size: var(--t-md); color: var(--ink-soft); }
  .box { width: 100%; resize: vertical; font-size: var(--t-sm); line-height: 1.5; }
  .faint { color: var(--ink-faint); font-size: var(--t-md); }
  .hint { margin: 0; font-size: var(--t-sm); color: var(--warn); }
  .error { margin: 0; color: var(--warn); font-size: var(--t-md); }
  @media (max-width: 480px) {
    .panel { padding: 18px 16px 0; }
  }
</style>
