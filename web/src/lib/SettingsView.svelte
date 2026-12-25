<script lang="ts">
  import { api, sourceName, type Provider, type Settings } from './api'
  import { inDesktopApp } from './native'

  let settings = $state<Settings | null>(null)
  let providers = $state<Provider[]>([])
  let error = $state<string | null>(null)
  let saved = $state(false)
  let saving = $state(false)
  // Sources in the user's order; enabled ones first.
  let order = $state<{ key: string; name: string; max_sync: string; on: boolean }[]>([])

  async function load() {
    try {
      const [s, p] = await Promise.all([api.settings(), api.providers()])
      settings = s
      providers = p
      const byKey = new Map(p.map((x) => [x.key, x]))
      order = [
        ...s.providers.filter((k) => byKey.has(k)).map((k) => ({ ...byKey.get(k)!, on: true })),
        ...p.filter((x) => !s.providers.includes(x.key)).map((x) => ({ ...x, on: false })),
      ]
    } catch (e) {
      error = (e as Error).message
    }
  }
  load()

  let version = $state('')
  api.health().then((h) => (version = h.version)).catch(() => {})

  function move(i: number, by: number) {
    const j = i + by
    if (j < 0 || j >= order.length) return
    const copy = [...order]
    ;[copy[i], copy[j]] = [copy[j], copy[i]]
    order = copy
  }

  async function save(e: SubmitEvent) {
    e.preventDefault()
    if (!settings) return
    saving = true
    error = null
    saved = false
    try {
      const enabled = order.filter((o) => o.on).map((o) => o.key)
      const body: Partial<Settings> = { ...settings, providers: enabled }
      if (!enabled.length) throw new Error('Turn on at least one lyrics source.')
      settings = await api.saveSettings(body)
      saved = true
    } catch (err) {
      error = (err as Error).message
    } finally {
      saving = false
    }
  }

  const backends = [
    { key: 'google', name: 'Google Translate (free, no key)' },
    { key: 'libretranslate', name: 'LibreTranslate' },
    { key: 'openai', name: 'OpenAI-compatible API' },
    { key: 'gemini', name: 'Google Gemini' },
  ]
</script>

<section class="settings">
  <h2 class="title">Settings</h2>
  {#if !settings}
    <p class="faint">{error ?? 'Loading…'}</p>
  {:else}
    <form onsubmit={save}>
      <fieldset>
        <legend>Lyrics sources</legend>
        <p class="help">When you look for lyrics, every source that's turned on is asked, in this order. Word-by-word
          timing wins over line timing, then the better match, then the higher source.</p>
        <ol class="sources">
          {#each order as src, i (src.key)}
            <li class:off={!src.on}>
              <label class="check">
                <input type="checkbox" bind:checked={src.on} />
                <span class="src">{sourceName(src.key)}</span>
              </label>
              <span class="kind">{src.max_sync === 'word' ? 'Word by word' : 'Line by line'}</span>
              <span class="moves">
                <button type="button" class="btn quiet tiny" onclick={() => move(i, -1)} disabled={i === 0}
                  aria-label="Move {sourceName(src.key)} up">Up</button>
                <button type="button" class="btn quiet tiny" onclick={() => move(i, 1)} disabled={i === order.length - 1}
                  aria-label="Move {sourceName(src.key)} down">Down</button>
              </span>
            </li>
          {/each}
        </ol>
        <label class="line">
          <span>Better Lyrics API key</span>
          <input class="field" type="password" autocomplete="off" bind:value={settings.betterlyrics_api_key}
            placeholder="Optional: without it, only popular songs" />
        </label>
        <label class="line">
          <span>Wait for each source up to</span>
          <span class="unit"><input class="field num mono" type="number" min="1" max="120" step="1"
            bind:value={settings.provider_timeout} /> seconds</span>
        </label>
        <label class="line">
          <span>Ask this many sources at once</span>
          <input class="field num mono" type="number" min="1" max="16" bind:value={settings.provider_concurrency} />
        </label>
      </fieldset>

      <fieldset>
        <legend>Translation</legend>
        <label class="line">
          <span>Translate with</span>
          <select class="field" bind:value={settings.translator_backend}>
            {#each backends as b (b.key)}<option value={b.key}>{b.name}</option>{/each}
          </select>
        </label>
        {#if settings.translator_backend === 'libretranslate'}
          <label class="line"><span>Server address</span>
            <input class="field" bind:value={settings.libretranslate_url} placeholder="https://libretranslate.com" /></label>
          <label class="line"><span>API key</span>
            <input class="field" type="password" autocomplete="off" bind:value={settings.libretranslate_api_key} /></label>
        {:else if settings.translator_backend === 'openai'}
          <label class="line"><span>API address</span>
            <input class="field" bind:value={settings.openai_base_url} placeholder="https://api.openai.com/v1" /></label>
          <label class="line"><span>Model</span>
            <input class="field" bind:value={settings.openai_model} placeholder="gpt-4o-mini" /></label>
          <label class="line"><span>API key</span>
            <input class="field" type="password" autocomplete="off" bind:value={settings.openai_api_key} /></label>
        {:else if settings.translator_backend === 'gemini'}
          <label class="line"><span>Model</span>
            <input class="field" bind:value={settings.gemini_model} placeholder="gemini-flash-lite-latest" /></label>
          <label class="line"><span>API key</span>
            <input class="field" type="password" autocomplete="off" bind:value={settings.gemini_api_key} /></label>
        {/if}
      </fieldset>

      <fieldset>
        <legend>Lyrics files</legend>
        <label class="check">
          <input type="checkbox" bind:checked={settings.word_timing} />
          Save word-by-word timing in .lrc files (Enhanced LRC)
        </label>
        <p class="help">Players that don't support Enhanced LRC show the timing tags as text, so this is off unless you
          know your player handles it. Navidrome 0.63 and newer does.</p>
      </fieldset>

      {#if inDesktopApp}
        <fieldset>
          <legend>Updates</legend>
          <label class="check">
            <input type="checkbox" bind:checked={settings.check_updates} />
            Tell me when a new version is out
          </label>
          <p class="help">Asks GitHub for the latest version each time the app starts. Nothing is installed for you.</p>
        </fieldset>
      {/if}

      <div class="savebar">
        <button class="btn primary" type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save settings'}</button>
        {#if saved}<span class="ok" role="status">Settings saved.</span>{/if}
        {#if error}<span class="error" role="alert">{error}</span>{/if}
      </div>
    </form>
  {/if}
  {#if version}<p class="help version">audio2lrc {version}</p>{/if}
</section>

<style>
  .settings { padding: 22px 28px 40px; overflow: auto; height: 100%; max-width: 760px; }
  .title { font-family: var(--lyric); font-size: var(--t-2xl); font-weight: 600; margin: 0 0 18px; }
  fieldset { border: 0; padding: 0; margin: 0 0 30px; display: flex; flex-direction: column; gap: 10px; }
  legend { font-size: var(--t-lg); font-weight: 650; padding: 0; margin-bottom: 8px; }
  .help { margin: 0; font-size: var(--t-sm); color: var(--ink-soft); max-width: 66ch; }
  .version { margin-top: 30px; user-select: text; }
  .sources { list-style: none; margin: 4px 0; padding: 0; border-radius: var(--radius-control); background: var(--paper-sunk); }
  .sources li { display: grid; grid-template-columns: 1fr auto auto; align-items: center; gap: 12px; padding: 6px 10px; }
  .sources li + li { border-top: 1px solid var(--rule); }
  .sources li.off .src { color: var(--ink-faint); }
  .kind { font-size: var(--t-sm); color: var(--ink-soft); }
  .moves { display: flex; }
  .tiny { padding: 2px 8px; font-size: var(--t-sm); }
  .check { display: inline-flex; align-items: center; gap: 8px; font-size: var(--t-md); cursor: pointer; }
  .check input { accent-color: var(--cue); }
  .line { display: grid; grid-template-columns: 16em minmax(0, 24em); align-items: center; gap: 12px; font-size: var(--t-md); }
  .line > span:first-child { color: var(--ink-soft); }
  .num { width: 5em; }
  .unit { display: inline-flex; align-items: center; gap: 8px; color: var(--ink-soft); }
  .savebar { display: flex; align-items: center; gap: 14px; }
  .ok { color: var(--ok); font-size: var(--t-md); }
  .error { color: var(--warn); font-size: var(--t-md); }
  .faint { color: var(--ink-faint); }
  @media (max-width: 720px) { .line { grid-template-columns: 1fr; gap: 4px; } }
</style>
