// Client for the local audio2lrc server. The server injects a per-launch
// token into index.html; every API call sends it back.

export type Status = 'has-lyrics' | 'embedded' | 'missing' | 'error'
/** What kind of lyrics to list; '' lists every song. */
export type LyricsKind = '' | Sync | 'translated' | 'untranslated'
export type Sort = 'artist' | 'artist-desc' | 'lyrics-worst' | 'lyrics-best' | 'translated' | 'untranslated'
export type Sync = 'word' | 'line' | 'plain'

export interface Track {
  id: number
  folder_id: number
  path: string
  title: string | null
  artist: string | null
  album: string | null
  duration: number | null
  embedded: 'none' | 'plain' | 'synced'
  lyrics_file: string | null
  lyrics_owner: 'ours' | 'user' | null
  lyrics_sync: Sync | null
  lyrics_source: string | null
  target_lang: string | null
  status: Status
  error: string | null
}

export interface Word { time: number; text: string }
export interface Line { time: number | null; text: string; words?: Word[]; end?: number }
export interface TrackDetail extends Track { lines: Line[] }

export interface Alternative {
  index: number
  source: string
  sync: Sync
  confidence: number | null
  matched: string | null
  attribution: string | null
  lines: Line[]
}

export interface Folder { id: number; path: string; url: string | null; tracks: number; missing: number }
/** A folder inside a music folder; `path` is relative to it, with / between names. */
export interface Subfolder { path: string; tracks: number; missing: number }
export type Counts = Record<Status | 'all', number>

export interface Job {
  id: number
  kind: 'scan' | 'batch'
  state: 'queued' | 'running' | 'done' | 'cancelled' | 'failed'
  total: number
  done: number
  ok: number
  failed: number
  skipped: number
  current: string | null
  error: string | null
  log: { at: number; message: string }[]
}

export interface WriteOptions {
  target_lang: string | null
  romanize: boolean
  format: 'lrc' | 'ttml'
  word_timing: boolean | null
  overwrite: boolean
}

export interface Provider { key: string; name: string; max_sync: 'word' | 'line' }
export type Settings = Record<string, unknown> & {
  lyrics_provider: string
  providers: string[]
  provider_timeout: number
  provider_concurrency: number
  translator_backend: string
  word_timing: boolean
  min_confidence: number | null
  check_updates: boolean
}

const token =
  document.querySelector<HTMLMetaElement>('meta[name="audio2lrc-token"]')?.content ??
  (import.meta.env.VITE_A2LRC_TOKEN as string | undefined) ??
  ''

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: {
      'x-audio2lrc-token': token,
      ...(body !== undefined ? { 'content-type': 'application/json' } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`
    try {
      const data = await res.json()
      if (typeof data.detail === 'string') message = data.detail
      else if (Array.isArray(data.detail)) message = data.detail.map((d: { msg: string }) => d.msg).join('; ')
    } catch {
      /* keep the status text */
    }
    throw new ApiError(res.status, message)
  }
  return res.json() as Promise<T>
}

const q = (params: Record<string, string | number | null | undefined>) => {
  const s = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== '') s.set(k, String(v))
  const text = s.toString()
  return text ? `?${text}` : ''
}

export const api = {
  health: () => call<{ version: string; managed: boolean }>('GET', '/health'),
  tracks: (p: { status?: Status | null; q?: string; folder_id?: number | null; subfolder?: string; lyrics?: LyricsKind; sort?: Sort; offset?: number; limit?: number }) =>
    call<{ items: Track[]; total: number; counts: Counts }>('GET', `/tracks${q(p)}`),
  track: (id: number) => call<TrackDetail>('GET', `/tracks/${id}`),
  lookup: (id: number) => call<{ alternatives: Alternative[]; error: string | null }>('POST', `/tracks/${id}/lookup`),
  apply: (id: number, index: number, options: WriteOptions) =>
    call<Track>('POST', `/tracks/${id}/apply`, { index, options }),
  manual: (id: number, text: string, options: WriteOptions) =>
    call<Track>('POST', `/tracks/${id}/manual`, { text, options }),
  update: () => call<{ version: string | null }>('GET', '/update'),
  folders: () => call<Folder[]>('GET', '/folders'),
  subfolders: (id: number) => call<Subfolder[]>('GET', `/folders/${id}/subfolders`),
  addFolder: (path: string) => call<Folder & { job: Job }>('POST', '/folders', { path }),
  removeFolder: (id: number) => call<{ ok: boolean }>('DELETE', `/folders/${id}`),
  scan: (folder_id: number | null = null) => call<Job>('POST', '/scan', { folder_id }),
  batch: (body: { ids?: number[]; status?: Status | null; folder_id?: number | null; subfolder?: string; options: WriteOptions }) =>
    call<Job>('POST', '/batch', body),
  jobs: () => call<Job[]>('GET', '/jobs'),
  job: (id: number) => call<Job>('GET', `/jobs/${id}`),
  cancelJob: (id: number) => call<{ ok: boolean }>('POST', `/jobs/${id}/cancel`),
  settings: () => call<Settings>('GET', '/settings'),
  saveSettings: (s: Partial<Settings>) => call<Settings>('PUT', '/settings', s),
  providers: () => call<Provider[]>('GET', '/providers'),
}

export function timecode(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return ''
  const m = Math.floor(seconds / 60)
  const s = seconds - m * 60
  return `${String(m).padStart(2, '0')}:${s.toFixed(2).padStart(5, '0')}`
}

export function duration(seconds: number | null | undefined): string {
  if (!seconds || seconds < 1) return ''
  const m = Math.floor(seconds / 60)
  return `${m}:${String(Math.round(seconds - m * 60)).padStart(2, '0')}`
}

const SOURCE_NAMES: Record<string, string> = {
  lrclib: 'LRCLIB',
  'lrclib.net': 'LRCLIB',
  'lrclib.net:link': 'LRCLIB link',
  betterlyrics: 'Better Lyrics',
  netease: 'NetEase Cloud Music',
  'music.163.com': 'NetEase Cloud Music',
  qqmusic: 'QQ Music',
  'y.qq.com': 'QQ Music',
  kugou: 'KuGou',
  'kugou.com': 'KuGou',
  embedded: 'Inside the audio file',
  manual: 'Pasted by you',
}

/** A lyrics source as people know it ("QQ Music", not "y.qq.com"). */
export function sourceName(source: string | null | undefined): string {
  if (!source) return ''
  return SOURCE_NAMES[source] ?? source
}

export function basename(path: string): string {
  return path.split(/[\\/]/).pop() ?? path
}

export const statusLabel: Record<Status, string> = {
  'has-lyrics': 'Has lyrics',
  embedded: 'Lyrics in file',
  missing: 'Missing',
  error: 'Unreadable',
}

export const syncLabel: Record<Sync, string> = {
  word: 'Word by word',
  line: 'Line by line',
  plain: 'Plain text',
}
