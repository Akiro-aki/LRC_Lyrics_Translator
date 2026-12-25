<script lang="ts">
  import type { WriteOptions } from './api'

  let {
    options = $bindable(),
    showOverwrite = false,
  }: { options: WriteOptions; showOverwrite?: boolean } = $props()

  let translate = $state(Boolean(options.target_lang))
  let lang = $state(options.target_lang ?? 'en')

  $effect(() => {
    options.target_lang = translate && lang.trim() ? lang.trim() : null
  })
  const layered = $derived(Boolean(options.target_lang) || options.romanize)
</script>

<fieldset class="opts">
  <legend class="visually-hidden">How to write the lyrics</legend>
  <label class="check">
    <input type="checkbox" bind:checked={translate} />
    Translate to
  </label>
  <input
    class="field lang mono"
    bind:value={lang}
    disabled={!translate}
    aria-label="Target language code"
    placeholder="en"
    maxlength="12"
  />
  <label class="check">
    <input type="checkbox" bind:checked={options.romanize} />
    Add romanization
  </label>
  {#if layered}
    <label class="format">
      <span>Write as</span>
      <select class="field" bind:value={options.format}>
        <option value="lrc">.lrc, extra lines under each line</option>
        <option value="ttml">.ttml, separate layers (Navidrome 0.63+)</option>
      </select>
    </label>
  {/if}
  {#if showOverwrite}
    <label class="check">
      <input type="checkbox" bind:checked={options.overwrite} />
      Replace lyrics files I made myself
    </label>
  {/if}
</fieldset>

<style>
  .opts {
    border: 0;
    margin: 0;
    padding: 0;
    min-width: 0;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px 14px;
    font-size: var(--t-md);
  }
  .check { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
  .check input { accent-color: var(--cue); }
  .lang { width: 4.5em; margin-left: -8px; }
  .format { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; max-width: 100%; color: var(--ink-soft); }
  .format .field { max-width: 100%; }
</style>
