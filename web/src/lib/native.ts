// Bridges to the Tauri shell when the UI runs inside it; plain fallbacks in a browser.

type TauriDialog = { open: (o: { directory: boolean; multiple: boolean; title?: string }) => Promise<string | null> }
type TauriOpener = { revealItemInDir?: (path: string) => Promise<void>; openUrl?: (url: string) => Promise<void> }

const tauri = (window as unknown as { __TAURI__?: { dialog?: TauriDialog; opener?: TauriOpener } }).__TAURI__

export const inDesktopApp = Boolean(tauri)

/** Ask for a music folder: the system folder picker in the app, null in a browser. */
export async function pickFolder(): Promise<string | null> {
  if (tauri?.dialog) return tauri.dialog.open({ directory: true, multiple: false, title: 'Choose a music folder' })
  return null
}

/** Open the download page. The shell allows this one address only (see main.rs). */
export async function openReleasePage(): Promise<void> {
  await tauri?.opener?.openUrl?.('https://github.com/Akiro-aki/audio2lrc/releases/latest')
}

export async function revealFile(path: string): Promise<boolean> {
  if (tauri?.opener?.revealItemInDir) {
    await tauri.opener.revealItemInDir(path)
    return true
  }
  return false
}
