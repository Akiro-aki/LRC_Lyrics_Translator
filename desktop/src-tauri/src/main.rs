//! The audio2lrc desktop shell.
//!
//! It starts the bundled lyrics server (a sidecar), waits for its
//! "AUDIO2LRC_READY <url>" line, and then shows the library UI that the
//! server hosts on 127.0.0.1. The UI page is allowed exactly three
//! native calls (the folder picker, "show in folder" and opening the download
//! page), and only from the server's own address.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::sync::Mutex;

use tauri::ipc::CapabilityBuilder;
use tauri::{AppHandle, Manager, RunEvent, Url, WebviewWindow};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

const READY: &str = "AUDIO2LRC_READY ";
const RELEASE_PAGE: &str = "https://github.com/Akiro-aki/audio2lrc/releases/latest";
const STDERR_KEEP: usize = 4000;

#[derive(Default)]
struct Server {
    child: Mutex<Option<CommandChild>>,
    ready: Mutex<bool>,
}

fn main_window(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("main")
}

fn show_ui(app: &AppHandle, url: &str) -> Result<(), String> {
    let url = Url::parse(url.trim()).map_err(|e| format!("bad server address {url:?}: {e}"))?;
    if url.host_str() != Some("127.0.0.1") {
        return Err(format!("refusing a server that is not on 127.0.0.1: {url}"));
    }
    let origin = format!("http://127.0.0.1:{}/*", url.port().unwrap_or(80));
    app.add_capability(
        CapabilityBuilder::new("library-ui")
            .remote(origin)
            .window("main")
            .permission("dialog:allow-open")
            .permission("opener:allow-reveal-item-in-dir")
            .permission_scoped(
                "opener:allow-open-url",
                vec![serde_json::json!({ "url": RELEASE_PAGE })],
                vec![],
            ),
    )
    .map_err(|e| format!("could not grant the UI its permissions: {e}"))?;
    let window = main_window(app).ok_or("the main window is gone")?;
    window.navigate(url).map_err(|e| format!("could not open the library: {e}"))?;
    Ok(())
}

fn report_failure(app: &AppHandle, message: &str) {
    let started = *app.state::<Server>().ready.lock().unwrap();
    if !started {
        // Still on the start-up page: show the message there.
        if let Some(window) = main_window(app) {
            let arg = serde_json::to_string(message).unwrap_or_else(|_| "\"\"".into());
            let _ = window.eval(&format!("window.showStartupError({arg})"));
        }
        return;
    }
    let handle = app.clone();
    app.dialog()
        .message(format!(
            "The lyrics server inside audio2lrc stopped, so the app has to close.\n\n{message}"
        ))
        .title("audio2lrc stopped")
        .kind(MessageDialogKind::Error)
        .show(move |_| handle.exit(1));
}

fn start_server(app: &AppHandle) -> Result<(), String> {
    let pid = std::process::id().to_string();
    let command = app
        .shell()
        .sidecar("audio2lrc-server")
        .map_err(|e| format!("the bundled server is missing: {e}"))?
        .args(["--parent-pid", &pid]);
    let (mut events, child) = command
        .spawn()
        .map_err(|e| format!("could not start the bundled server: {e}"))?;
    *app.state::<Server>().child.lock().unwrap() = Some(child);

    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let mut stderr = String::new();
        while let Some(event) = events.recv().await {
            match event {
                CommandEvent::Stdout(bytes) => {
                    let line = String::from_utf8_lossy(&bytes);
                    if let Some(url) = line.trim().strip_prefix(READY) {
                        match show_ui(&app, url) {
                            Ok(()) => *app.state::<Server>().ready.lock().unwrap() = true,
                            Err(message) => report_failure(&app, &message),
                        }
                    }
                }
                CommandEvent::Stderr(bytes) => {
                    stderr.push_str(&String::from_utf8_lossy(&bytes));
                    stderr.push('\n');
                    if stderr.len() > STDERR_KEEP {
                        let cut = stderr.len() - STDERR_KEEP;
                        let cut = (cut..stderr.len()).find(|&i| stderr.is_char_boundary(i)).unwrap_or(0);
                        stderr.drain(..cut);
                    }
                }
                CommandEvent::Error(message) => stderr.push_str(&message),
                CommandEvent::Terminated(status) => {
                    let exiting = app.state::<Server>().child.lock().unwrap().is_none();
                    if !exiting {
                        let code = status.code.map(|c| c.to_string()).unwrap_or_else(|| "a signal".into());
                        let detail = stderr.trim();
                        let message = if detail.is_empty() {
                            format!("It exited with {code}.")
                        } else {
                            format!("It exited with {code}:\n{detail}")
                        };
                        report_failure(&app, &message);
                    }
                    break;
                }
                _ => {}
            }
        }
    });
    Ok(())
}

fn stop_server(app: &AppHandle) {
    if let Some(child) = app.state::<Server>().child.lock().unwrap().take() {
        let _ = child.kill();
    }
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            // A second launch just brings the open window forward.
            if let Some(window) = main_window(app) {
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(Server::default())
        .setup(|app| {
            if let Err(message) = start_server(app.handle()) {
                report_failure(app.handle(), &message);
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("could not build the audio2lrc window");

    app.run(|app, event| {
        if let RunEvent::Exit = event {
            stop_server(app);
        }
    });
}
