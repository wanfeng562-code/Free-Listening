#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod player;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{fs, path::PathBuf, process::{Child, Command}, sync::Mutex, time::{Duration, Instant}};
use tauri::{Emitter, Manager};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};
use std::sync::atomic::{AtomicU64, Ordering};
use std::io::Write;

fn shutdown_service(config: &Bootstrap) {
    if let Some(address) = config.url.strip_prefix("http://") {
        if address.starts_with("127.0.0.1:") {
            if let Ok(address) = address.parse() {
                if let Ok(mut connection) = std::net::TcpStream::connect_timeout(&address, Duration::from_secs(2)) {
                    let request = format!("POST /api/v1/system/shutdown HTTP/1.1\r\nHost: {address}\r\nAuthorization: Bearer {}\r\nContent-Length: 2\r\nConnection: close\r\nContent-Type: application/json\r\n\r\n{{}}", config.token);
                    let _ = connection.write_all(request.as_bytes());
                }
            }
        }
    }
}

#[derive(Clone, Serialize, Deserialize)]
struct Bootstrap { url: String, token: String }

struct DesktopState {
    bootstrap: Bootstrap,
    service: Mutex<Option<Child>>,
    player: player::Player,
    active_load: AtomicU64,
}

fn hidden(command: &mut Command) {
    #[cfg(windows)] {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }
}

fn start_service(app: &tauri::AppHandle) -> Result<(Child, Bootstrap), Box<dyn std::error::Error>> {
    let directory = std::env::var_os("FREELISTEN_DATA_DIR").map(PathBuf::from).unwrap_or(app.path().app_local_data_dir()?.join("v2"));
    fs::create_dir_all(&directory)?;
    let bootstrap_path = directory.join(format!("bootstrap-{}.json", uuid::Uuid::new_v4()));
    let mut command;
    if cfg!(debug_assertions) {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf();
        let executable = if cfg!(windows) { root.join(".venv/Scripts/python.exe") } else { root.join(".venv/bin/python") };
        command = Command::new(executable);
        command.env("PYTHONPATH", root.join("backend")).args(["-m", "freelisten"]);
    } else {
        let resources = app.path().resource_dir()?;
        command = Command::new(resources.join(if cfg!(windows) { "freelisten-service.exe" } else { "freelisten-service" }));
        command.env("FREELISTEN_FFMPEG", resources.join(if cfg!(windows) { "ffmpeg.exe" } else { "ffmpeg" }));
        command.env("FREELISTEN_FFPROBE", resources.join(if cfg!(windows) { "ffprobe.exe" } else { "ffprobe" }));
    }
    hidden(&mut command);
    command.args(["--mode", "desktop", "--port", "0", "--data-dir"]).arg(&directory).arg("--bootstrap-file").arg(&bootstrap_path);
    command.stdin(std::process::Stdio::null()).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null());
    let mut child = command.spawn()?;
    let started = Instant::now();
    loop {
        if let Ok(bytes) = fs::read(&bootstrap_path) {
            if let Ok(config) = serde_json::from_slice::<Bootstrap>(&bytes) {
                // Credentials live only in native process memory after the startup handshake.
                fs::remove_file(&bootstrap_path)?;
                return Ok((child, config));
            }
        }
        if child.try_wait()?.is_some() || started.elapsed() > Duration::from_secs(30) {
            let _ = child.kill(); let _ = child.wait();
            return Err("媒体服务启动失败，请检查 Python 服务与运行依赖".into());
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

#[tauri::command]
fn bootstrap(state: tauri::State<DesktopState>) -> Bootstrap { state.bootstrap.clone() }

#[tauri::command]
async fn player_load(app: tauri::AppHandle, state: tauri::State<'_, DesktopState>, source: Value, mode: String, position: f64) -> Result<(), String> {
    let generation = state.active_load.fetch_add(1, Ordering::SeqCst) + 1;
    if mode != "audio" && mode != "video" { return Err("播放类型无效".into()); }
    let streams = source["streams"].as_array().ok_or("缺少媒体流")?;
    let prefix = format!("{}/api/v1/streams/", state.bootstrap.url);
    if streams.is_empty() || streams.iter().any(|s| !s["url"].as_str().unwrap_or("").starts_with(&prefix)) { return Err("不允许播放未注册的媒体地址".into()); }
    state.player.ensure(&app)?;
    let deadline = Instant::now();
    while !state.player.connected() {
        if deadline.elapsed() > Duration::from_secs(8) { return Err("无法连接 mpv，请确认播放器可运行".into()); }
        tokio::time::sleep(Duration::from_millis(25)).await;
    }
    state.player.load(&source, &mode, position, generation, &state.active_load)
}

#[tauri::command]
fn player_command(state: tauri::State<DesktopState>, command: String, value: Value) -> Result<(), String> {
    if command == "pause" || command == "stop" { state.active_load.fetch_add(1, Ordering::SeqCst); }
    state.player.control(&command, value)
}

#[tauri::command]
fn video_bounds(app: tauri::AppHandle, state: tauri::State<DesktopState>, x: f64, y: f64, width: f64, height: f64, scale: f64) -> Result<(), String> {
    state.player.bounds(&app, x, y, width, height, scale)
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().with_handler(|app, shortcut, event| {
            if event.state() == ShortcutState::Pressed {
                let text = shortcut.to_string().to_lowercase();
                let action = if text.contains("right") { "next" } else if text.contains("left") { "previous" } else { "toggle" };
                let _ = app.emit("media-action", action);
            }
        }).build())
        .invoke_handler(tauri::generate_handler![bootstrap, player_load, player_command, video_bounds])
        .setup(|app| {
            let (service, bootstrap) = start_service(app.handle())?;
            let player = player::Player::new();
            // Child HWNDs belong to the UI thread for their entire lifetime.
            player.initialize_host(app.handle())?;
            app.manage(DesktopState { bootstrap, service: Mutex::new(Some(service)), player, active_load: AtomicU64::new(0) });
            let show = MenuItem::with_id(app, "show", "打开自由听", true, None::<&str>)?;
            let toggle = MenuItem::with_id(app, "toggle", "播放 / 暂停", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &toggle, &quit])?;
            let mut tray = TrayIconBuilder::new().tooltip("自由听 · FreeListen").menu(&menu).on_menu_event(|app, event| match event.id.as_ref() {
                "show" => if let Some(window) = app.get_webview_window("main") { let _ = window.show(); let _ = window.set_focus(); },
                "toggle" => { let _ = app.emit("media-action", "toggle"); },
                "quit" => app.exit(0), _ => (),
            });
            if let Some(icon) = app.default_window_icon() { tray = tray.icon(icon.clone()); }
            tray.build(app)?;
            for shortcut in ["Ctrl+Alt+P", "Ctrl+Alt+Right", "Ctrl+Alt+Left"] {
                // A shortcut already owned by another app should not prevent startup.
                let _ = app.global_shortcut().register(shortcut);
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("无法启动自由听")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                let state = app.state::<DesktopState>();
                state.player.shutdown();
                shutdown_service(&state.bootstrap);
                if let Some(mut child) = state.service.lock().unwrap().take() {
                    let deadline = Instant::now();
                    while child.try_wait().ok().flatten().is_none() && deadline.elapsed() < Duration::from_secs(6) { std::thread::sleep(Duration::from_millis(50)); }
                    if child.try_wait().ok().flatten().is_none() {
                        #[cfg(windows)] { let mut cmd = Command::new("taskkill"); cmd.args(["/PID", &child.id().to_string(), "/T", "/F"]); hidden(&mut cmd); let _ = cmd.output(); }
                        let _ = child.kill();
                    }
                    let _ = child.wait();
                };
            }
        });
}
