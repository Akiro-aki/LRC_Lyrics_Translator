<script lang="ts">
  import type { Status } from './api'
  let { status }: { status: Status } = $props()
</script>

<span class="mark {status}" aria-hidden="true"></span>

<style>
  /* Shape and colour both carry the status, so it never relies on colour alone. */
  .mark {
    display: inline-block;
    width: 9px;
    height: 9px;
    flex: none;
  }
  .has-lyrics { background: var(--ok); border-radius: 50%; }
  .embedded { border: 2px solid var(--embedded); border-radius: 50%; }
  .missing { border: 2px solid var(--cue); border-radius: 2px; transform: rotate(45deg) scale(0.85); }
  .error { background: var(--warn); clip-path: polygon(50% 0, 100% 100%, 0 100%); }
</style>
