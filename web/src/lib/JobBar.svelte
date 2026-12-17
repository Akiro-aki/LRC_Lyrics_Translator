<script lang="ts">
  import { basename, type Job } from './api'

  let { job, oncancel, ondismiss }: { job: Job; oncancel: () => void; ondismiss: () => void } = $props()

  const running = $derived(job.state === 'running' || job.state === 'queued')
  const pct = $derived(job.total ? Math.round((job.done / job.total) * 100) : 0)
  const summary = $derived.by(() => {
    if (job.kind === 'scan') {
      if (running) return job.total ? `Reading your library: ${job.done} of ${job.total} songs` : 'Reading your library…'
      if (job.state === 'failed') return `Couldn't read the library: ${job.error}`
      if (job.state === 'cancelled') return `Stopped reading the library after ${job.done} of ${job.total} songs`
      return job.ok ? `Library updated: ${job.ok} of ${job.total} songs were new or changed` : `Library is up to date: ${job.total} songs`
    }
    if (running) return `Finding lyrics: ${job.done} of ${job.total} songs, ${job.ok} saved`
    const parts = [`${job.ok} saved`]
    if (job.failed) parts.push(`${job.failed} not found`)
    if (job.skipped) parts.push(`${job.skipped} kept your own lyrics file`)
    return job.state === 'cancelled' ? `Stopped: ${parts.join(', ')}` : `Done: ${parts.join(', ')}`
  })
</script>

<div class="bar" role="status">
  <div class="text">
    <span>{summary}</span>
    {#if running && job.current}<span class="current">{basename(job.current)}</span>{/if}
  </div>
  {#if running}
    <div class="track" aria-hidden="true"><div class="fill" style="width: {pct}%"></div></div>
    <button class="btn quiet" onclick={oncancel}>Stop</button>
  {:else}
    <button class="btn quiet" onclick={ondismiss}>Dismiss</button>
  {/if}
</div>

<style>
  .bar {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 8px 14px;
    background: var(--paper-sunk);
    font-size: var(--t-sm);
  }
  .text { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .current { color: var(--ink-faint); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .track { width: 120px; height: 4px; border-radius: 2px; background: var(--rule); overflow: hidden; }
  .fill { height: 100%; background: var(--signal); transition: width 0.3s ease; }
</style>
