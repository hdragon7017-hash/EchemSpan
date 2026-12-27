//! Isolated, hidden renderer for a single validated MCP export request.
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    io::{self, Write},
    path::{Path, PathBuf},
    sync::Mutex,
};
use tauri::Manager;

#[derive(Deserialize)]
struct Request {
    route: String,
    items: Vec<Item>,
    target: PathBuf,
}
#[derive(Deserialize)]
struct Item {
    name: Option<String>,
    path: PathBuf,
    options: Value,
    revision: String,
}
struct RenderState {
    input: Mutex<Option<Value>>,
    target: PathBuf,
    _destination: std::fs::File,
    tafel: bool,
    result: Mutex<Option<Result<(), String>>>,
}

fn prepare(request: Request) -> Result<RenderState, String> {
    if !matches!(
        request.route.as_str(),
        "tafel"
            | "aurbach"
            | "long_ce"
            | "cycle_profiles"
            | "symmetric_cycle"
            | "symmetric_rate"
            | "full_cycling"
            | "full_rate"
    ) || request.items.is_empty()
        || (request.route == "tafel" && request.items.len() != 1)
        || !request.target.is_absolute()
    {
        return Err("Invalid render request".into());
    }
    crate::origin::check_target(&request.target)?;
    let mut items = Vec::with_capacity(request.items.len());
    let mut destination = None;
    for item in request.items {
        if !item.path.is_absolute() || !item.options.is_object() {
            return Err("Invalid input".into());
        }
        destination = Some(crate::mcp_settings::validate_render(
            &item.path,
            &request.target,
        )?);
        let mut options = item.options;
        options.as_object_mut().unwrap().remove("_audit");
        options.as_object_mut().unwrap().remove("_counts");
        let mut normal_options = options.clone();
        if request.route == "tafel" {
            normal_options["_counts"] = true.into();
        }
        let (mut data, revision) = crate::source::analyze(&item.path, || {
            crate::workspaces::analyze(&request.route, &item.path, &normal_options, false)
        })?;
        if revision != item.revision {
            return Err("Source changed. Reimport before export / 数据源已变化，请重新导入".into());
        }
        data["revision"] = revision.clone().into();
        let audit = if request.route == "tafel" {
            Value::Null
        } else {
            let mut audit_options = options.clone();
            audit_options["_audit"] = true.into();
            let (mut detailed, audit_revision) = crate::source::analyze(&item.path, || {
                crate::workspaces::analyze(&request.route, &item.path, &audit_options, false)
            })?;
            let metrics = |v: &Value| {
                v["metrics"].as_array().map(|a| {
                    a.iter()
                        .map(|m| m.get(1).cloned().unwrap_or(Value::Null))
                        .collect::<Vec<_>>()
                })
            };
            if audit_revision != revision
                || metrics(&data) != metrics(&detailed)
                || detailed.get("audit").is_none()
            {
                return Err(
                    "Source changed. Reimport before export / 数据源已变化，请重新导入".into(),
                );
            }
            // NativeBooks only consumes these fields. Do not send a second
            // copy of every plot and measurement table to the webview.
            json!({"revision":audit_revision,"metrics":detailed["metrics"].take(),"audit":detailed["audit"].take()})
        };
        items.push(json!({"path":item.path, "name":item.name, "options":options, "data":data, "audit":audit}));
    }
    Ok(RenderState {
        input: Mutex::new(Some(json!({"route":request.route,"items":items}))),
        target: request.target,
        _destination: destination.ok_or("Missing output directory")?,
        tafel: request.route == "tafel",
        result: Mutex::new(None),
    })
}

#[tauri::command]
fn mcp_render_input(state: tauri::State<'_, RenderState>) -> Result<tauri::ipc::Response, String> {
    let input = state
        .input
        .lock()
        .map_err(|_| "Input unavailable")?
        .take()
        .ok_or("Input already delivered")?;
    serde_json::to_vec(&input)
        .map(tauri::ipc::Response::new)
        .map_err(|e| e.to_string())
}

#[tauri::command]
async fn mcp_render_finish(app: tauri::AppHandle, payload: Option<Value>, error: Option<String>) {
    let state = app.state::<RenderState>();
    let target = state.target.clone();
    let tafel = state.tafel;
    let result = match (payload, error) {
        (Some(payload), None) => tauri::async_runtime::spawn_blocking(move || {
            let bytes = serde_json::to_vec(&payload).map_err(|e| e.to_string())?;
            if tafel {
                crate::tafel_origin::export(Path::new(&target), &bytes)
            } else {
                crate::publication_origin::export(Path::new(&target), &bytes)
            }
        })
        .await
        .map_err(|e| e.to_string())
        .and_then(|r| r),
        (_, Some(error)) => Err(error),
        _ => Err("Missing render payload".into()),
    };
    if let Ok(mut output) = state.result.lock() {
        if output.is_none() {
            *output = Some(result);
        }
    }
    app.exit(0);
}

fn execute() -> Result<(), String> {
    let request: Request =
        serde_json::from_reader(io::stdin().lock()).map_err(|e| e.to_string())?;
    let state = prepare(request)?;
    let mut context = tauri::generate_context!();
    let window = &mut context.config_mut().app.windows[0];
    window.url = tauri::WebviewUrl::App("mcp-render.html".into());
    window.visible = false;
    let app = tauri::Builder::default()
        .plugin(
            tauri::plugin::Builder::<tauri::Wry>::new("mcp-render-offline")
                .on_navigation(|_, url| {
                    url.as_str() == "about:blank"
                        || (url.username().is_empty()
                            && url.password().is_none()
                            && url.port().is_none()
                            && matches!(
                                (url.scheme(), url.host_str()),
                                ("http" | "https", Some("tauri.localhost"))
                                    | ("tauri", Some("localhost"))
                            )
                            && url.path() == "/mcp-render.html"
                            && url.query().is_none()
                            && url.fragment().is_none())
                })
                .build(),
        )
        .manage(state)
        .invoke_handler(tauri::generate_handler![
            mcp_render_input,
            mcp_render_finish
        ])
        .build(context)
        .map_err(|e| e.to_string())?;
    let handle = app.handle().clone();
    app.run_return(|_, _| {});
    let state = handle.state::<RenderState>();
    let result = state
        .result
        .lock()
        .map_err(|e| e.to_string())?
        .take()
        .unwrap_or_else(|| Err("Renderer closed before completion".into()));
    result
}

pub fn run() {
    let result = execute();
    let output = match &result {
        Ok(()) => json!({"ok":true}),
        Err(error) => json!({"ok":false,"error":crate::offline::diagnostic(error)}),
    };
    let _ = writeln!(io::stdout().lock(), "{}", output);
    if result.is_err() {
        std::process::exit(1);
    }
}
