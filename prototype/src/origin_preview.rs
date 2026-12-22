//! Repair Origin's unattended SVG text decorations in an isolated WebView2.
//! Only receives the staged images over stdin. No paths or filesystem commands
//! are exposed to the renderer. The original PNG remains a compatibility fallback.
use base64::{engine::general_purpose::STANDARD, Engine};
use std::{
    fs::File,
    io::{Read, Write},
    os::windows::process::CommandExt,
    path::Path,
    process::{Command, Stdio},
    sync::Mutex,
    time::Duration,
};
use tauri::ipc::Response;

const LIMIT: u64 = 64 * 1024 * 1024;
struct Panels(Mutex<Vec<String>>);

#[tauri::command]
fn preview_panels(state: tauri::State<Panels>) -> Result<Response, String> {
    let panels = std::mem::take(&mut *state.0.lock().map_err(|_| "Preview unavailable")?);
    Ok(Response::new(
        serde_json::to_vec(&panels).map_err(|e| e.to_string())?,
    ))
}

#[tauri::command]
fn preview_done(app: tauri::AppHandle, png: String) {
    let ok = png.len() <= 48 * 1024 * 1024
        && STANDARD.decode(png).is_ok_and(|bytes| {
            bytes.starts_with(b"\x89PNG\r\n\x1a\n")
                && std::io::stdout().lock().write_all(&bytes).is_ok()
        });
    app.exit(if ok { 0 } else { 1 });
}

pub fn run() {
    // A failed preview must never leave an export waiting on a hidden renderer.
    std::thread::spawn(|| {
        std::thread::sleep(Duration::from_secs(60));
        std::process::exit(1);
    });
    let mut input = Vec::new();
    if std::io::stdin()
        .lock()
        .take(LIMIT * 2 + 1)
        .read_to_end(&mut input)
        .is_err()
        || input.len() as u64 > LIMIT * 2
    {
        std::process::exit(1);
    }
    let Ok(panels) = serde_json::from_slice::<Vec<String>>(&input) else {
        std::process::exit(1)
    };
    if !(1..=2).contains(&panels.len())
        || panels.iter().map(String::len).sum::<usize>() > LIMIT as usize
    {
        std::process::exit(1);
    }
    drop(input);
    let mut context = tauri::generate_context!();
    let config = &mut context.config_mut().app.windows[0];
    config.url = tauri::WebviewUrl::App("origin-render.html".into());
    config.visible = false;
    config.skip_taskbar = true;
    tauri::Builder::default()
        .plugin(crate::offline::navigation())
        .manage(Panels(Mutex::new(panels)))
        .invoke_handler(tauri::generate_handler![preview_panels, preview_done])
        .run(context)
        .expect("Preview renderer failed");
}

pub fn cleaned(folder: &Path, width: u32) -> Option<std::path::PathBuf> {
    let names: &[&str] = match width {
        2400 => &["Graph.svg"],
        2800 => &["measured.svg", "fitted.svg"],
        _ => return None,
    };
    let mut budget = LIMIT;
    let mut panels = Vec::new();
    for name in names {
        let file = File::open(folder.join(name)).ok()?;
        let len = file.metadata().ok()?.len();
        budget = budget.checked_sub(len)?;
        let mut svg = String::new();
        file.take(len).read_to_string(&mut svg).ok()?;
        if !svg.contains("<svg") {
            return None;
        }
        panels.push(svg);
    }
    let mut child = Command::new(std::env::current_exe().ok()?)
        .arg("--origin-preview")
        .creation_flags(0x08000000)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let sent = serde_json::to_writer(child.stdin.take()?, &panels);
    drop(panels);
    let output = child.wait_with_output().ok()?;
    let bytes = output.stdout;
    if sent.is_err()
        || !output.status.success()
        || bytes.len() < 24
        || !bytes.starts_with(b"\x89PNG\r\n\x1a\n")
        || bytes[16..20] != width.to_be_bytes()
        || bytes[20..24] == [0; 4]
    {
        return None;
    }
    let png = folder.join("Clean.png");
    File::create_new(&png).ok()?.write_all(&bytes).ok()?;
    Some(png)
}
