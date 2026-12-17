<script lang="ts">
  import { timecode, type Line } from './api'

  let { lines, empty = 'No lyrics' }: { lines: Line[]; empty?: string } = $props()

  // A line that shares the previous line's time is a translation or
  // romanization stacked under it in the .lrc: show it as a continuation.
  const rows = $derived(
    lines.map((line, i) => ({
      line,
      continuation: i > 0 && line.time !== null && line.time === lines[i - 1].time,
      marker: line.time === null && /^\[.*\]$/.test(line.text),
    })),
  )
  const synced = $derived(lines.some((l) => l.time !== null))

  // Seconds a word is held: until the next word, or the line's end.
  function held(line: Line, i: number): number {
    const words = line.words!
    const next = i + 1 < words.length ? words[i + 1].time : (line.end ?? words[i].time + 0.6)
    return Math.max(0.05, next - words[i].time)
  }

  let hot = $state<string | null>(null)
</script>

{#if lines.length === 0}
  <p class="empty">{empty}</p>
{:else}
  <ol class="sheet" class:synced>
    {#each rows as { line, continuation, marker }, i (i)}
      <li class="row" class:continuation class:marker>
        {#if synced}
          <span class="time mono" aria-hidden={continuation}>{continuation ? '' : timecode(line.time)}</span>
        {/if}
        {#if line.words && line.words.length}
          <!-- The strip under the line is the song's rhythm: each segment is as
               long as its word is held, so pauses and stretched notes show. -->
          <span class="text timed">
            <span class="said">{#each line.words as word, w (w)}<span class="word" class:hot={hot === `${i}:${w}`}
                  role="presentation"
                  onmouseenter={() => (hot = `${i}:${w}`)} onmouseleave={() => (hot = null)}
                  title="{timecode(word.time)}, held {held(line, w).toFixed(2)} s">{word.text}</span>{/each}</span>
            <span class="strip" aria-hidden="true">
              {#each line.words as word, w (w)}<span class="seg" class:hot={hot === `${i}:${w}`}
                  role="presentation"
                  style="flex-grow: {held(line, w)}"
                  onmouseenter={() => (hot = `${i}:${w}`)} onmouseleave={() => (hot = null)}></span>{/each}
            </span>
          </span>
        {:else}
          <span class="text">{line.text}</span>
        {/if}
      </li>
    {/each}
  </ol>
{/if}

<style>
  .empty {
    color: var(--ink-faint);
    font-size: var(--t-md);
    margin: 0;
    max-width: 52ch;
  }
  .sheet {
    list-style: none;
    margin: 0;
    padding: 0;
    font-family: var(--lyric);
    font-size: var(--t-lg);
    line-height: 1.55;
    max-width: 46em;
  }
  .row {
    display: grid;
    grid-template-columns: 1fr;
    column-gap: 18px;
    padding: 3px 0;
  }
  .synced .row { grid-template-columns: 5.6em 1fr; }
  .time {
    font-family: var(--ui);
    font-size: var(--t-sm);
    color: var(--ink-faint);
    padding-top: 0.25em;
    text-align: right;
  }
  .text { min-width: 0; overflow-wrap: anywhere; }
  .continuation { padding-top: 0; }
  .continuation .text {
    font-family: var(--ui);
    font-size: var(--t-md);
    color: var(--ink-soft);
  }
  .marker .text {
    font-family: var(--ui);
    font-size: var(--t-sm);
    color: var(--ink-faint);
    font-style: italic;
  }
  .timed {
    justify-self: start;
    display: inline-flex;
    flex-direction: column;
    gap: 3px;
    padding-bottom: 6px;
    max-width: 100%;
  }
  .said { white-space: pre-wrap; }
  .word { border-radius: 2px; transition: background-color 0.12s; }
  .word.hot { background: var(--cue-soft); }
  .strip { display: flex; gap: 2px; height: 4px; }
  .seg {
    min-width: 2px;
    border-radius: 1px;
    background: var(--cue);
    opacity: 0.45;
    transition: opacity 0.12s;
  }
  .seg.hot { opacity: 1; }
</style>
