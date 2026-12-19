// Bridges to the Tauri shell when the UI runs inside it; plain fallbacks in a browser.

type TauriDialog = { open: (o: { directory: boolean; multiple: boolean; title?: string }) => Promise<string | null> }
type TauriOpener = { revealItemInDir?: (path: string) => Promise<void> }

const tauri = (window as unknown as { __TAURI__?: { dialog?: TauriDialog; opener?: TauriOpener } }).__TAURI__

export const inDesktopApp = Boolean(tauri)

/** Where to post to sign out, when the server asks for a password (the Docker web UI). */
export const signOutUrl =
  document.querySelector<HTMLMetaElement>('meta[name="audio2lrc-sign-out"]')?.content ?? null

/** Ask for a music folder: the system folder picker in the app, null in a browser. */
export async function pickFolder(): Promise<string | null> {
  if (tauri?.dialog) return tauri.dialog.open({ directory: true, multiple: false, title: 'Choose a music folder' })
  return null
}

export async function revealFile(path: string): Promise<boolean> {
  if (tauri?.opener?.revealItemInDir) {
    await tauri.opener.revealItemInDir(path)
    return true
  }
  return false
}
