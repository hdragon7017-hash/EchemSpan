//! Local workbench IPC. Only inherited streams are used; no exposed file server.
use std::io::{Read, Write};
use std::sync::Mutex;
use tauri::{ipc::Response, Manager};

struct Desktop {
    payload: Mutex<Option<Vec<u8>>>,
    probe: bool,
    exports: Mutex<Vec<String>>,
    standalone: bool,
    allowed: Mutex<Vec<String>>,
    inputs: Mutex<Vec<crate::project::Inputs>>,
    probe_files: Option<std::path::PathBuf>,
}

fn send(value: serde_json::Value) -> Result<(), String> {
    let mut out = std::io::stdout().lock();
    writeln!(out, "{value}")
        .and_then(|_| out.flush())
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn desktop_data(state: tauri::State<Desktop>) -> Result<Response, String> {
    let bytes = state
        .payload
        .lock()
        .map_err(|e| e.to_string())?
        .take()
        .ok_or("No data")?;
    Ok(Response::new(bytes))
}

#[tauri::command]
async fn desktop_ready(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Desktop>,
    title: String,
) -> Result<bool, String> {
    window.set_title(&title).map_err(|e| e.to_string())?;
    if !state.probe {
        let restart = std::env::args_os()
            .nth(1)
            .is_some_and(|a| a == "--restart-after-update");
        if restart {
            // Keep WebView's event loop free while the parent checks this version.
            let child = window.clone();
            let shown = tauri::async_runtime::spawn_blocking(move || {
                crate::update::acknowledge_restart(|| child.show().map_err(|_| "install"))
            })
            .await;
            if !matches!(shown, Ok(Ok(()))) {
                window.app_handle().exit(1);
                return Err("Restart cancelled".into());
            }
        } else {
            window.show().map_err(|e| e.to_string())?;
        }
        let _ = window.set_focus();
    }
    if !state.standalone {
        send(serde_json::json!({"ready":true}))?;
    }
    Ok(state.probe)
}

#[tauri::command]
async fn desktop_pick(window: tauri::WebviewWindow, en: bool) -> Result<Vec<String>, String> {
    let app = window.app_handle().clone();
    let paths: Vec<String> = tauri::async_runtime::spawn_blocking(move || {
        let files = rfd::FileDialog::new()
            .set_parent(&window)
            .add_filter(
                if en {
                    "Electrochemical data"
                } else {
                    "电化学数据"
                },
                &["ndax", "cex", "txt", "csv", "xlsx"],
            )
            .add_filter(if en { "All files" } else { "所有文件" }, &["*"])
            .pick_files()
            .unwrap_or_default();
        files
            .into_iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect()
    })
    .await
    .map_err(|e| e.to_string())?;
    allow(&app, &paths);
    Ok(paths)
}

#[tauri::command]
fn desktop_finish(app: tauri::AppHandle, mut result: serde_json::Value) {
    if std::env::args_os().nth(1).is_some_and(|a| a == "--self-test") {
        if let Some(report) = result.as_object_mut() {
            report.insert("appVersion".into(), serde_json::json!(env!("CARGO_PKG_VERSION")));
        }
    }
    let valid = result.get("error").is_none();
    let success = send(result).is_ok() && valid;
    app.exit(if success { 0 } else { 1 });
}

pub fn run(probe: bool) {
    let mut data = Vec::new();
    const MAX_SCENE: u64 = 512 * 1024 * 1024;
    if std::io::stdin()
        .take(MAX_SCENE + 1)
        .read_to_end(&mut data)
        .is_err()
        || data.is_empty()
        || data.len() as u64 > MAX_SCENE
    {
        std::process::exit(2);
    }
    start(probe, data, false, vec![]);
}

#[tauri::command]
async fn native_folder(window: tauri::WebviewWindow) -> Result<Vec<String>, String> {
    let app = window.app_handle().clone();
    let paths: Vec<_> = tauri::async_runtime::spawn_blocking(move || {
        rfd::FileDialog::new()
            .set_parent(&window)
            .pick_folder()
            .into_iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect()
    })
    .await
    .map_err(|e| e.to_string())?;
    allow(&app, &paths);
    Ok(paths)
}

#[tauri::command]
async fn native_intake(
    app: tauri::AppHandle,
    paths: Vec<String>,
    classify: bool,
) -> Result<serde_json::Value, String> {
    {
        let state = app.state::<Desktop>();
        let allowed = state.allowed.lock().map_err(|e| e.to_string())?;
        if paths.len() > 4096 || !paths.iter().all(|p| allowed.contains(p)) {
            return Err("Select a file or folder first / 请先选择文件或文件夹".into());
        }
    }
    let result =
        tauri::async_runtime::spawn_blocking(move || crate::intake::collect(&paths, classify))
            .await
            .map_err(|e| e.to_string())??;
    let files: Vec<_> = result["files"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(|f| f["path"].as_str().map(String::from))
        .collect();
    allow(&app, &files);
    Ok(result)
}

#[tauri::command]
fn native_exports(state: tauri::State<Desktop>) -> Result<Vec<String>, String> {
    Ok(state.exports.lock().map_err(|e| e.to_string())?.clone())
}

fn record_export(window: &tauri::WebviewWindow, path: &std::path::Path) {
    if let Ok(mut files) = window.state::<Desktop>().exports.lock() {
        files.insert(0, path.to_string_lossy().into_owned());
        files.truncate(500);
    }
}

fn read_export_preview(path: &std::path::Path) -> Result<Vec<u8>, String> {
    const LIMIT: u64 = 64 * 1024 * 1024;
    let meta = std::fs::symlink_metadata(path).map_err(|e| e.to_string())?;
    if !meta.is_file()
        || meta.len() > LIMIT
        || !path
            .extension()
            .is_some_and(|s| s.eq_ignore_ascii_case("png"))
    {
        return Err("Invalid preview file / 请检查预览文件和大小".into());
    }
    let mut bytes = Vec::new();
    std::fs::File::open(path)
        .map_err(|e| e.to_string())?
        .take(LIMIT + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| e.to_string())?;
    if bytes.len() < 33
        || bytes.len() as u64 > LIMIT
        || !bytes.starts_with(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR")
    {
        return Err("Invalid PNG / PNG 格式无效".into());
    }
    let width = u32::from_be_bytes(bytes[16..20].try_into().unwrap());
    let height = u32::from_be_bytes(bytes[20..24].try_into().unwrap());
    if width == 0 || height == 0 || u64::from(width) * u64::from(height) > 100_000_000 {
        return Err("Unsupported image dimensions / 图片尺寸超出预览范围".into());
    }
    Ok(bytes)
}

#[tauri::command]
async fn native_preview(window: tauri::WebviewWindow, path: String) -> Result<Response, String> {
    // The session log is populated only after an export has succeeded.
    let allowed = window
        .state::<Desktop>()
        .exports
        .lock()
        .map_err(|e| e.to_string())?
        .contains(&path);
    if !allowed {
        return Err("Preview unavailable / 文件不在本次导出记录中".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        read_export_preview(std::path::Path::new(&path)).map(Response::new)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn native_presets() -> Result<Option<serde_json::Value>, String> {
    // Only read the original per-user template file. Never replace it.
    let path =
        std::path::PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or("Missing LocalAppData")?)
            .join("TafelAnalyzer")
            .join("parameter_templates.json");
    let file = match std::fs::File::open(path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(e.to_string()),
        Ok(file) => file,
    };
    let mut raw = Vec::new();
    file.take(1_048_577)
        .read_to_end(&mut raw)
        .map_err(|e| e.to_string())?;
    if raw.len() > 1_048_576 {
        return Err("Preset file too large".into());
    }
    serde_json::from_slice(&raw)
        .map(Some)
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn native_demo(app: tauri::AppHandle) -> Result<String, String> {
    let guard = crate::project::temporary()?;
    let file = guard.0.join("synthetic_chi_case1.txt");
    std::fs::write(
        &file,
        include_bytes!("../../samples/synthetic_chi_case1.txt"),
    )
    .map_err(|e| e.to_string())?;
    app.state::<Desktop>()
        .inputs
        .lock()
        .map_err(|e| e.to_string())?
        .push(guard);
    let path = file.to_string_lossy().into_owned();
    allow(&app, std::slice::from_ref(&path));
    Ok(path)
}

fn allow(app: &tauri::AppHandle, paths: &[String]) {
    if let Ok(mut selected) = app.state::<Desktop>().allowed.lock() {
        let mut known: std::collections::HashSet<_> = selected.iter().cloned().collect();
        selected.extend(paths.iter().filter(|p| known.insert((*p).clone())).cloned());
    }
}

#[tauri::command]
async fn workspace_vector_pdf(app: tauri::AppHandle, svg: String) -> Result<Response, String> {
    crate::vector_pdf::convert(app, svg)
        .await
        .map(Response::new)
}

#[tauri::command]
async fn workspace_trend(request: serde_json::Value) -> Result<serde_json::Value, String> {
    tauri::async_runtime::spawn_blocking(move || crate::trend::analyze(&request))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn workspace_analyze(
    app: tauri::AppHandle,
    route: String,
    path: String,
    options: serde_json::Value,
    en: bool,
) -> Result<Response, String> {
    if !app
        .state::<Desktop>()
        .allowed
        .lock()
        .map_err(|e| e.to_string())?
        .contains(&path)
    {
        return Err("Select a local file first".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let source = std::path::Path::new(&path);
        let mut options = options;
        if matches!(route.as_str(), "tafel" | "tafel_preview") && options.is_object() {
            options["_counts"] = true.into();
        }
        let (mut data, revision) = crate::source::analyze(source, || {
            crate::workspaces::analyze(&route, source, &options, en)
        })?;
        data["revision"] = revision.into();
        Ok(Response::new(
            serde_json::to_vec(&data).map_err(|e| e.to_string())?,
        ))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn workspace_save(
    window: tauri::WebviewWindow,
    request: tauri::ipc::Request<'_>,
) -> Result<bool, String> {
    let tauri::ipc::InvokeBody::Raw(payload) = request.body() else {
        return Err("Binary data required".into());
    };
    let bytes = payload.clone();
    let kind = if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        "png"
    } else if bytes.starts_with(b"\xef\xbb\xbf") {
        "csv"
    } else if bytes.starts_with(b"II*\x00") {
        "tiff"
    } else if bytes.starts_with(b"%PDF-")
        && bytes.windows(5).rev().take(1024).any(|v| v == b"%%EOF")
    {
        "pdf"
    } else if bytes.starts_with(b"<svg xmlns=\"http://www.w3.org/2000/svg\" ")
        && bytes.ends_with(b"</svg>")
    {
        "svg"
    } else {
        return Err("Invalid payload".into());
    };

    tauri::async_runtime::spawn_blocking(move || {
        let path = if let Some(folder) = &window.state::<Desktop>().probe_files {
            folder.join(format!("Preview.{kind}"))
        } else {
            let Some(path) = rfd::FileDialog::new()
                .set_parent(&window)
                .add_filter(kind, &[kind])
                .set_file_name(format!("EchemSpan.{kind}"))
                .save_file()
            else {
                return Ok(false);
            };
            path
        };
        if !path
            .extension()
            .is_some_and(|x| x.eq_ignore_ascii_case(std::ffi::OsStr::new(kind)))
        {
            return Err("File extension mismatch / 请核对扩展名".into());
        }
        create_output(&path, |f| f.write_all(&bytes).map_err(|e| e.to_string()))?;
        record_export(&window, &path);
        Ok(true)
    })
    .await
    .map_err(|e| e.to_string())?
}

pub fn standalone(args: &[std::ffi::OsString]) {
    let probe = args[0] == "--workspace-probe";
    let route = args
        .get(1)
        .map(|s| s.to_string_lossy())
        .unwrap_or_else(|| "tafel".into());
    let paths: Vec<_> = args
        .iter()
        .skip(2)
        .map(|s| s.to_string_lossy().into_owned())
        .collect();
    let info=serde_json::to_vec(&serde_json::json!({"standalone":true,"route":route,"paths":paths,"title":"EchemSpan","en":false})).unwrap();
    let mut data = (info.len() as u64).to_le_bytes().to_vec();
    data.extend(info);
    data.resize(data.len().next_multiple_of(8), 0);
    start(probe, data, true, paths);
}
pub(crate) fn start(probe: bool, data: Vec<u8>, standalone: bool, paths: Vec<String>) {
    let mut context = tauri::generate_context!();
    let config = &mut context.config_mut().app.windows[0];
    config.url = tauri::WebviewUrl::App("workbench.html".into());
    config.title = "EchemSpan".into();
    let probe_guard = if probe {
        Some(crate::project::temporary().expect("Temporary folder"))
    } else {
        None
    };

    let builder = tauri::Builder::default()
        .plugin(crate::offline::navigation())
        .setup(move |app| {
            let state = app.state::<Desktop>();
            crate::privacy::setup(app, probe, state.probe_files.as_deref())?;
            crate::update::setup(app, probe, standalone, state.probe_files.as_deref());
            Ok(())
        })
        .manage(crate::mcp_settings::FolderGrants::default())
        .manage(Desktop {
            payload: Mutex::new(Some(data)),
            exports: Mutex::new(Vec::new()),
            standalone,
            allowed: Mutex::new(paths),
            probe_files: probe_guard.as_ref().map(|g| g.0.clone()),
            inputs: Mutex::new(probe_guard.into_iter().collect()),
            probe,
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                if window.label() == "main" && window.state::<crate::update::Updater>().installing() {
                    api.prevent_close();
                }
            }
            if let tauri::WindowEvent::DragDrop(event) = event {
                let Some(w) = window.get_webview_window("main") else {
                    return;
                };
                match event {
                    tauri::DragDropEvent::Drop { paths, .. } => {
                        allow(
                            window.app_handle(),
                            &paths
                                .iter()
                                .map(|p| p.to_string_lossy().into_owned())
                                .collect::<Vec<_>>(),
                        );
                        if let Ok(json) = serde_json::to_string(paths) {
                            let _ = w.eval(format!("window.receiveDrop?.({json})"));
                        }
                    }
                    tauri::DragDropEvent::Enter { .. } => {
                        let _ = w.eval("document.body.classList.add('dragging')");
                    }
                    tauri::DragDropEvent::Leave => {
                        let _ = w.eval("document.body.classList.remove('dragging')");
                    }
                    _ => {}
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            crate::update::update_status,
            crate::update::update_preference,
            crate::update::update_check,
            crate::update::update_install,
            crate::mcp_settings::mcp_get_settings,
            crate::mcp_settings::mcp_set_settings,
            crate::mcp_settings::mcp_pick_folder,
            crate::privacy::privacy_status,
            crate::privacy::privacy_set,
            crate::privacy::privacy_clear,
            native_folder,
            native_intake,
            native_exports,
            native_preview,
            native_demo,
            native_presets,
            desktop_data,
            desktop_ready,
            desktop_pick,
            workspace_analyze,
            workspace_trend,
            workspace_vector_pdf,
            workspace_save,
            workspace_publish,
            workspace_project,
            desktop_finish
        ])
        .build(context);
    let app = match builder {
        Ok(app) => app,
        Err(error) => {
            let _ = writeln!(std::io::stderr(), "{}", crate::offline::diagnostic(error));
            std::process::exit(1)
        }
    };
    app.run(|app, event| {
        if let tauri::RunEvent::Exit = event {
            if let Ok(mut guards) = app.state::<Desktop>().inputs.lock() {
                guards.clear()
            }
        }
    });
}

pub(crate) fn create_output(
    path: &std::path::Path,
    write: impl FnOnce(&mut std::fs::File) -> Result<(), String>,
) -> Result<(), String> {
    crate::safe_output::create(path, write)
}

#[tauri::command]
async fn workspace_project(
    window: tauri::WebviewWindow,
    selected_path: Option<String>,
) -> Result<Response, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let path = if let Some(path) = selected_path {
            if !window
                .state::<Desktop>()
                .allowed
                .lock()
                .map_err(|e| e.to_string())?
                .contains(&path)
            {
                return Err("Select the project first".into());
            }
            let path = std::path::PathBuf::from(path);
            if !path.extension().is_some_and(|s| {
                s.eq_ignore_ascii_case("esproj") || s.eq_ignore_ascii_case("tafelproj")
            }) {
                return Err("Invalid project extension".into());
            }
            path
        } else if let Some(folder) = &window.state::<Desktop>().probe_files {
            let saved = folder.join("EchemSpan.esproj");
            if saved.exists() {
                saved
            } else {
                let state = window.state::<Desktop>();
                let selected = state.allowed.lock().map_err(|e| e.to_string())?;
                let path = std::path::PathBuf::from(selected.first().ok_or("No probe project")?);
                if !path
                    .extension()
                    .is_some_and(|s| s.eq_ignore_ascii_case("tafelproj"))
                {
                    return Err("Expected a legacy test project".into());
                }
                path
            }
        } else {
            let Some(path) = rfd::FileDialog::new()
                .set_parent(&window)
                .add_filter("EchemSpan", &["esproj", "tafelproj"])
                .pick_file()
            else {
                return Ok(Response::new(Vec::new()));
            };
            path
        };
        let legacy = path
            .extension()
            .is_some_and(|x| x.eq_ignore_ascii_case("tafelproj"));
        let (mut v, guard) = if legacy {
            crate::legacy::open(&path)?
        } else {
            crate::project::open(&path)?
        };
        // Project identity must not depend on a translated or suppressed alert.
        v["legacyImport"] = legacy.into();
        if window.state::<Desktop>().probe {
            v.as_object_mut().unwrap().remove("legacyNotice");
        }
        for sample in v["samples"].as_array_mut().ok_or("Missing samples")? {
            if let Some(pending) = sample.get("pending") {
                let source = std::path::Path::new(sample["path"].as_str().ok_or("Missing path")?);
                if pending["hasData"].as_bool()
                    != Some(source.metadata().map_err(|e| e.to_string())?.len() > 0)
                {
                    return Err("Inconsistent pending sample / 待处理样品的记录与数据不符".into());
                }
                if sample["revision"].is_null() {
                    sample["revision"] = crate::project::revision(source)?.into();
                }
            }
        }
        let mut paths: Vec<_> = v["samples"]
            .as_array()
            .unwrap()
            .iter()
            .map(|s| s["path"].as_str().unwrap().to_string())
            .collect();
        if let Some(path) = v["snapshot"]["path"].as_str() {
            paths.push(path.to_owned());
        }
        window
            .state::<Desktop>()
            .inputs
            .lock()
            .map_err(|e| e.to_string())?
            .push(guard);
        allow(window.app_handle(), &paths);
        Ok(Response::new(
            serde_json::to_vec(&v).map_err(|e| e.to_string())?,
        ))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn workspace_publish(
    window: tauri::WebviewWindow,
    request: tauri::ipc::Request<'_>,
) -> Result<bool, String> {
    let tauri::ipc::InvokeBody::Raw(raw) = request.body() else {
        return Err("Expected bytes".into());
    };
    let bytes = raw.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let (tag, payload) = bytes.split_first().ok_or("Empty input")?;
        let ext = match tag {
            1 => "esproj",
            2 => "xlsx",
            3 | 5 | 6 => "opju",
            4 | 7 => "tafelproj",
            _ => return Err("Unknown export".into()),
        };
        let path = if let Some(folder) = &window.state::<Desktop>().probe_files {
            folder.join(format!("EchemSpan.{ext}"))
        } else {
            let Some(path) = rfd::FileDialog::new()
                .set_parent(&window)
                .add_filter(ext, &[ext])
                .set_file_name(format!("EchemSpan.{ext}"))
                .save_file()
            else {
                return Ok(false);
            };
            path
        };
        if !path
            .extension()
            .is_some_and(|s| s.eq_ignore_ascii_case(std::ffi::OsStr::new(ext)))
        {
            return Err("Check extension / 请核对扩展名".into());
        }
        if matches!(tag, 3 | 5 | 6) {
            match tag {
                5 => crate::tafel_origin::export(&path, payload)?,
                6 => crate::publication_origin::export(&path, payload)?,
                _ => crate::origin::direct(&path, payload)?,
            }
            record_export(&window, &path);
            record_export(&window, &path.with_extension("png"));
            return Ok(true);
        }
        let data: serde_json::Value = serde_json::from_slice(payload).map_err(|e| e.to_string())?;
        if *tag == 7 {
            // Legacy exports serialize measurements from memory. Check their
            // actual source paths, never the display paths in the legacy file.
            let allowed = window.state::<Desktop>().allowed.lock().map_err(|e| e.to_string())?.clone();
            for sample in data["samples"].as_array().ok_or("Missing samples")? {
                if sample["data"].is_null() {
                    continue;
                }
                let check = &sample["sourceCheck"];
                let path = check["path"].as_str().ok_or("Missing source")?;
                if !allowed.iter().any(|p| p == path) {
                    return Err("Select the source first".into());
                }
                if check["revision"] != crate::source::revision(std::path::Path::new(path))? {
                    return Err("Source changed. Reimport before saving / 源文件已变化，请重新导入".into());
                }
            }
            let bytes = crate::legacy_save::encode(&data)?;
            create_output(&path, |file| {
                file.write_all(&bytes).map_err(|e| e.to_string())
            })?;
        } else if *tag == 1 || *tag == 4 {
            let allowed = window
                .state::<Desktop>()
                .allowed
                .lock()
                .map_err(|e| e.to_string())?
                .clone();
            if *tag == 4 {
                let raw = crate::legacy::bytes(&data, &allowed)?;
                create_output(&path, |f| f.write_all(&raw).map_err(|e| e.to_string()))?;
            } else {
                create_output(&path, |f| crate::project::save(f, data, &allowed))?;
            }
        } else {
            let x = crate::xlsx::workbook(&data)?;
            create_output(&path, |f| f.write_all(&x).map_err(|e| e.to_string()))?;
        }
        record_export(&window, &path);
        Ok(true)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod output_safety_tests {
    use super::create_output;
    use std::{
        fs,
        io::Write,
        time::{SystemTime, UNIX_EPOCH},
    };

    #[test]
    fn refuses_existing_sources_and_cleans_failed_writes() {
        let root = std::env::temp_dir().join(format!(
            "echemspan-output-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir(&root).unwrap();
        let source = root.join("input.xlsx");
        fs::write(&source, b"synthetic source").unwrap();
        assert!(create_output(&source, |f| f
            .write_all(b"changed")
            .map_err(|e| e.to_string()))
        .is_err());
        assert_eq!(fs::read(&source).unwrap(), b"synthetic source");
        let output = root.join("new.csv");
        assert!(create_output(&output, |f| {
            f.write_all(b"partial").unwrap();
            Err("synthetic write error".into())
        })
        .is_err());
        assert!(!output.exists());
        create_output(&output, |f| {
            f.write_all(b"Time,Value\n1,2\n").map_err(|e| e.to_string())
        })
        .unwrap();
        assert_eq!(fs::read(&output).unwrap(), b"Time,Value\n1,2\n");
        assert!(create_output(&output, |_| Ok(())).is_err());
        assert_eq!(fs::read(&output).unwrap(), b"Time,Value\n1,2\n");
        fs::remove_dir_all(root).unwrap();
    }
}
