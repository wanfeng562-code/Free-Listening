use serde_json::{json, Value};
use std::{fs::OpenOptions, io::{BufRead, BufReader, Write}, path::PathBuf, process::{Child, Command}, sync::{Arc, Mutex}, time::{Duration, Instant}};
use tauri::{Emitter, Manager};
use raw_window_handle::{HasWindowHandle, RawWindowHandle};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{self, Sender};

pub struct Player {
    child: Mutex<Option<Child>>,
    writer: Arc<Mutex<Option<Sender<Value>>>>,
    host: Mutex<isize>,
    media_controls: Mutex<Option<souvlaki::MediaControls>>,
}

impl Player {
    pub fn new() -> Self { Self { child: Mutex::new(None), writer: Arc::new(Mutex::new(None)), host: Mutex::new(0), media_controls: Mutex::new(None) } }
    pub fn connected(&self) -> bool { self.writer.lock().unwrap().is_some() }
    pub fn initialize_host(&self, app: &tauri::AppHandle) -> Result<(), String> { self.host(app).map(|_| ()) }

    fn host(&self, app: &tauri::AppHandle) -> Result<isize, String> {
        let mut handle = self.host.lock().unwrap();
        if *handle != 0 { return Ok(*handle); }
        #[cfg(windows)] {
            use windows_sys::Win32::UI::WindowsAndMessaging::*;
            let window = app.get_webview_window("main").ok_or("主窗口不可用")?;
            let raw = window.window_handle().map_err(|e| e.to_string())?;
            if let RawWindowHandle::Win32(parent) = raw.as_raw() {
                let class: Vec<u16> = "STATIC\0".encode_utf16().collect();
                let hwnd = unsafe { CreateWindowExW(0, class.as_ptr(), std::ptr::null(), WS_CHILD | WS_CLIPSIBLINGS, 0, 0, 1, 1, parent.hwnd.get() as _, std::ptr::null_mut(), std::ptr::null_mut(), std::ptr::null()) };
                if hwnd.is_null() { return Err("原生视频宿主创建失败".into()); }
                *handle = hwnd as isize;
            }
        }
        #[cfg(not(windows))] { let _ = app; return Err("当前发行版的原生视频宿主仅验证 Windows".into()); }
        Ok(*handle)
    }

    pub fn ensure(&self, app: &tauri::AppHandle) -> Result<(), String> {
        let mut child = self.child.lock().unwrap();
        if let Some(process) = child.as_mut() {
            if process.try_wait().map_err(|e| e.to_string())?.is_none() { return Ok(()); }
        }
        *self.writer.lock().unwrap() = None;
        let host = self.host(app)?;
        let pipe = if cfg!(windows) { format!(r"\\.\pipe\freelisten-{}", uuid::Uuid::new_v4()) } else { format!("/tmp/freelisten-{}", uuid::Uuid::new_v4()) };
        let resource = app.path().resource_dir().map_err(|e| e.to_string())?;
        let bundled = resource.join(if cfg!(windows) { "mpv.exe" } else { "mpv" });
        let executable = std::env::var_os("FREELISTEN_MPV").map(PathBuf::from).unwrap_or_else(|| if bundled.is_file() { bundled } else { PathBuf::from("mpv") });
        let mut command = Command::new(executable);
        command.args(["--idle=yes", "--no-config", "--no-terminal", "--osc=no", "--input-default-bindings=no", "--input-vo-keyboard=no", "--autoload-files=no", "--hwdec=auto-safe", "--tls-verify=yes", "--ytdl=no"]);
        command.arg(format!("--input-ipc-server={pipe}")).arg(format!("--wid={}", host as u32));
        command.stdin(std::process::Stdio::null()).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null());
        super::hidden(&mut command);
        *child = Some(command.spawn().map_err(|_| "未找到可运行的 mpv，请配置 FREELISTEN_MPV 或安装播放器".to_string())?);
        let writer = Arc::clone(&self.writer); let observer_app = app.clone();
        std::thread::spawn(move || {
            let started = Instant::now();
            let connection = loop {
                match OpenOptions::new().read(true).write(true).open(&pipe) {
                    Ok(file) => break file,
                    Err(_) if started.elapsed() < Duration::from_secs(8) => std::thread::sleep(Duration::from_millis(30)),
                    Err(_) => { let _ = observer_app.emit("player-state", json!({"state":"error","error":"mpv 通信连接失败"})); return; }
                }
            };
            let mut output = match connection.try_clone() { Ok(file) => file, Err(_) => return };
            for (index, property) in ["time-pos", "duration", "pause", "paused-for-cache", "volume", "speed", "track-list"].iter().enumerate() {
                let message = json!({"command":["observe_property",index,property]}).to_string() + "\n";
                if output.write_all(message.as_bytes()).is_err() { return; }
            }
            // Windows serializes synchronous reads/writes on the same pipe handle.
            // A separate client executes commands and consumes their acknowledgements.
            let command_connection = match OpenOptions::new().read(true).write(true).open(&pipe) { Ok(file) => file, Err(_) => return };
            let (sender, receiver) = mpsc::channel::<Value>();
            let command_app = observer_app.clone();
            std::thread::spawn(move || {
                let mut io = BufReader::new(command_connection);
                let mut request_id = 0u64;
                for mut command in receiver {
                    request_id += 1;
                    command["request_id"] = json!(request_id);
                    if io.get_mut().write_all((command.to_string() + "\n").as_bytes()).is_err() { break; }
                    loop {
                        let mut line = String::new();
                        if io.read_line(&mut line).unwrap_or(0) == 0 { return; }
                        let Ok(reply) = serde_json::from_str::<Value>(&line) else { continue };
                        if reply["request_id"].as_u64() == Some(request_id) {
                            if reply["error"] != "success" { let _ = command_app.emit("player-state", json!({"state":"error","error":"播放器拒绝操作，请检查媒体格式或重新加载"})); }
                            break;
                        }
                    }
                }
            });
            *writer.lock().unwrap() = Some(sender);
            let mut paused = false; let mut buffering = false; let mut loaded = false;
            for line in BufReader::new(connection).lines() {
                let Ok(line) = line else { break };
                let Ok(event) = serde_json::from_str::<Value>(&line) else { continue };
                let update = match event["event"].as_str() {
                    Some("property-change") => match event["name"].as_str() {
                        Some("time-pos") if event["data"].is_number() => json!({"position_ms":event["data"].as_f64().unwrap_or(0.0)*1000.0}),
                        Some("duration") if event["data"].is_number() => json!({"duration_ms":event["data"].as_f64().unwrap_or(0.0)*1000.0}),
                        Some("pause") => { paused = event["data"].as_bool().unwrap_or(false); if !loaded { continue; } json!({"state":if paused {"paused"} else if buffering {"buffering"} else {"playing"}}) },
                        Some("paused-for-cache") => { buffering = event["data"].as_bool().unwrap_or(false); if !loaded { continue; } json!({"state":if paused {"paused"} else if buffering {"buffering"} else {"playing"}}) },
                        Some("volume") => json!({"volume":event["data"].as_f64().unwrap_or(80.0)}),
                        Some("speed") => json!({"rate":event["data"].as_f64().unwrap_or(1.0)}),
                        Some("track-list") => json!({"tracks":event["data"]}),
                        _ => continue,
                    },
                    Some("start-file") => { loaded = false; json!({"state":"loading"}) },
                    Some("end-file") if event["reason"] == "eof" => { loaded = false; json!({"state":"ended"}) },
                    Some("end-file") if event["reason"] == "error" => { loaded = false; json!({"state":"error","error":"媒体加载失败，请重新解析或检查文件"}) },
                    Some("file-loaded") => { loaded = true; json!({"state":if paused {"paused"} else {"playing"},"error":null}) },
                    _ => continue,
                };
                let _ = observer_app.emit("player-state", update);
            }
            *writer.lock().unwrap() = None;
        });
        // Media controls are native, and remain attached for the lifetime of the player.
        let hwnd = match app.get_webview_window("main").and_then(|w| w.window_handle().ok().map(|h| h.as_raw())) { Some(RawWindowHandle::Win32(h)) => Some(h.hwnd.get() as *mut std::ffi::c_void), _ => None };
        if let Ok(mut controls) = souvlaki::MediaControls::new(souvlaki::PlatformConfig { dbus_name: "freelisten", display_name: "FreeListen", hwnd }) {
            let app = app.clone();
            let _ = controls.attach(move |event| {
                use souvlaki::MediaControlEvent::*;
                let action = match event { Next => "next", Previous => "previous", Play => "play", Pause => "pause", Toggle => "toggle", _ => return };
                let _ = app.emit("media-action", action);
            });
            *self.media_controls.lock().unwrap() = Some(controls);
        }
        Ok(())
    }

    fn send(&self, value: Value) -> Result<(), String> {
        let writer = self.writer.lock().unwrap();
        let Some(sender) = writer.as_ref() else { return Err("播放器尚未就绪".into()); };
        sender.send(value).map_err(|_| "播放器通信已断开".into())
    }

    pub fn load(&self, source: &Value, mode: &str, position: f64, generation: u64, active: &AtomicU64) -> Result<(), String> {
        let streams = source["streams"].as_array().ok_or("缺少媒体流")?;
        let main = streams.iter().find(|s| s["kind"] == "video").unwrap_or(&streams[0]);
        let mut options = json!({"start":(position.max(0.0) / 1000.0).to_string(), "vid":if mode=="audio" {"no"} else {"auto"}});
        if let Some(audio) = streams.iter().find(|s| s["kind"] == "audio" && s["url"] != main["url"]) { options["audio-file"] = audio["url"].clone(); }
        {
            let writer = self.writer.lock().unwrap();
            if active.load(Ordering::SeqCst) != generation { return Ok(()); }
            let Some(sender) = writer.as_ref() else { return Err("播放器通信已断开".into()); };
            sender.send(json!({"command":["loadfile",main["url"],"replace",-1,options]})).map_err(|_| "播放器通信失败".to_string())?;
            sender.send(json!({"command":["set_property","pause",false]})).map_err(|_| "播放器通信失败".to_string())?;
        }
        if let Some(controls) = self.media_controls.lock().unwrap().as_mut() {
            let _ = controls.set_metadata(souvlaki::MediaMetadata { title: source["title"].as_str(), artist: source["artist"].as_str(), duration: source["duration_ms"].as_u64().map(Duration::from_millis), ..Default::default() });
            let _ = controls.set_playback(souvlaki::MediaPlayback::Playing { progress: None });
        }
        Ok(())
    }

    pub fn control(&self, command: &str, value: Value) -> Result<(), String> {
        if !self.connected() && ["pause", "stop"].contains(&command) { return Ok(()); }
        let data = match command {
            "play" => json!(["set_property","pause",false]), "pause" => json!(["set_property","pause",true]), "stop" => json!(["stop"]),
            "seek" => json!(["seek",value.as_f64().ok_or("无效进度")?.max(0.0),"absolute"]),
            "volume" => json!(["set_property","volume",value.as_f64().ok_or("无效音量")?.clamp(0.0,100.0)]),
            "rate" => json!(["set_property","speed",value.as_f64().ok_or("无效倍速")?.clamp(0.25,4.0)]),
            "audio-track" => json!(["set_property","aid",value]), "subtitle-track" => json!(["set_property","sid",value]),
            "subtitle-file" => { let path = value.as_str().ok_or("无效字幕路径")?; if !PathBuf::from(path).is_file() { return Err("字幕文件不存在".into()); } json!(["sub-add",path,"select"]) },
            _ => return Err("不支持的播放器操作".into()),
        };
        self.send(json!({"command":data}))?;
        if let Some(controls) = self.media_controls.lock().unwrap().as_mut() {
            let playback = match command {
                "play" => Some(souvlaki::MediaPlayback::Playing { progress: None }),
                "pause" => Some(souvlaki::MediaPlayback::Paused { progress: None }),
                "stop" => Some(souvlaki::MediaPlayback::Stopped),
                _ => None,
            };
            if let Some(playback) = playback { let _ = controls.set_playback(playback); }
        }
        Ok(())
    }

    pub fn bounds(&self, app: &tauri::AppHandle, x:f64, y:f64, width:f64, height:f64, scale:f64) -> Result<(), String> {
        let hwnd = self.host(app)?;
        #[cfg(windows)] unsafe {
            use windows_sys::Win32::UI::WindowsAndMessaging::*;
            if width <= 0.0 || height <= 0.0 { ShowWindow(hwnd as _, SW_HIDE); }
            else { SetWindowPos(hwnd as _, HWND_TOP, (x*scale) as i32, (y*scale) as i32, (width*scale) as i32, (height*scale) as i32, SWP_NOACTIVATE | SWP_SHOWWINDOW); }
        }
        Ok(())
    }

    pub fn shutdown(&self) {
        let _ = self.send(json!({"command":["quit"]}));
        if let Some(mut child) = self.child.lock().unwrap().take() { let _ = child.kill(); let _ = child.wait(); }
        *self.writer.lock().unwrap() = None;
    }
}
