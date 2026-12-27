//! Data-only MCP API. The agent never supplies scripts, chart JSON or output paths.
use crate::mcp_settings::{self as settings, Settings};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    io::Write,
    os::windows::process::CommandExt,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::atomic::{AtomicBool, Ordering},
    time::{Duration, Instant},
};

const METHODS: [&str; 8] = [
    "tafel",
    "aurbach",
    "long_ce",
    "cycle_profiles",
    "symmetric_cycle",
    "symmetric_rate",
    "full_cycling",
    "full_rate",
];
pub const TOOLS: [&str; 4] = [
    "inspect_data",
    "analyze_data",
    "export_origin",
    "process_batch",
];
const LIMIT: usize = 256;
pub fn list() -> Value {
    let positive =
        |description: &str| json!({"type":"number","exclusiveMinimum":0,"description":description});
    let count = |description: &str| json!({"type":"integer","minimum":0,"description":description});
    let options = json!({"type":"object","additionalProperties":false,"properties":{
        "area":positive("Tafel or Aurbach area (cm²)"),"diameter":positive("Half-cell electrode diameter (mm)"),
        "mass":positive("Active material mass (mg)"),"loading":positive("Cathode loading (mg/cm²)"),
        "activation":count("Half-cell activation cycles, including 0 if confirmed"),"formation":count("Full-cell formation cycles"),
        "cycles":{"type":"array","items":{"type":"integer","minimum":1},"minItems":1,"maxItems":1000,"description":"Selected formal cycles"},
        "from":{"type":"integer","minimum":1,"description":"First cycle for overpotential analysis"},
        "to":{"type":"integer","minimum":1,"description":"Last cycle for overpotential analysis"},
        "auto":{"type":"boolean","description":"Automatic Tafel fit selection"},
        "bounds":{"type":"array","items":{"type":"number"},"minItems":4,"maxItems":4,"description":"Manual Tafel ranges (V): cathodic low/high, anodic low/high"}
    }});
    let descriptions=[
        "Identify local electrochemical data and missing inputs. Returns no raw observations. Ask the user for required fields, never guess.",
        "Compute desktop-equivalent metrics with units. Read only. Confirm ambiguous methods or missing experimental parameters with the user.",
        "Analyze local samples and create editable Origin project(s) and PNG previews in EchemSpan导出 beside each source or the configured folder in restricted mode. Requires Origin. Never overwrites.",
        "Analyze a folder or ordered paths, group compatible samples by method and destination, overlay supported comparisons and export new editable Origin projects and PNGs. Requires Origin. Resolve needs_input before retrying."
    ];
    let tools:Vec<_>=TOOLS.iter().enumerate().map(|(i,name)|json!({
        "name":name,"description":descriptions[i],
        "annotations":{"readOnlyHint":i<2,"destructiveHint":false,"openWorldHint":false,"idempotentHint":i<2},
        "inputSchema":{"type":"object","additionalProperties":false,"properties":{
            "path":{"type":"string","minLength":1,"description":"Absolute local path explicitly provided by the user. A file selects only that file. A folder selects measurements recursively. Supply path or paths."},
            "paths":{"type":"array","minItems":1,"maxItems":LIMIT,"items":{"type":"string","minLength":1},"description":"Ordered absolute file/folder paths supplied by the user instead of path."},
            "method":{"type":"string","enum":METHODS,"description":"Omit to detect. Set only if confirmed for all selected inputs."},
            "options":options
        },"oneOf":[{"required":["path"]},{"required":["paths"]}]}
    })).collect();
    json!({"tools":tools})
}

fn empty() -> Value {
    json!({})
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Args {
    path: Option<String>,
    paths: Option<Vec<String>>,
    method: Option<String>,
    #[serde(default = "empty")]
    options: Value,
}
struct Input {
    path: PathBuf,
    source: Value,
    explicit: bool,
}
const COUNT_ERROR: &str = "Select 1–256 measurement files / 每次请选择 1–256 份有效的测量数据";
const INPUT_ERROR: &str = "Unreadable or unsupported input / 请选择可读取的原始测量文件或文件夹";

fn inputs(
    cfg: &Settings,
    args: &mut Args,
    cancel: &AtomicBool,
) -> Result<(Vec<Input>, u64), String> {
    use std::{collections::HashSet, fs, os::windows::fs::MetadataExt};
    let paths = match (args.path.take(), args.paths.take()) {
        (Some(p), None) => vec![p],
        (None, Some(v)) if (1..=LIMIT).contains(&v.len()) => v,
        _ => return Err("Specify either path or paths / 请选择文件或目录".into()),
    };
    let roots: Vec<_> = paths.into_iter().map(PathBuf::from).collect();
    for root in &roots {
        cfg.authorize(root)?;
    }
    let mut files = Vec::new();
    let mut seen = HashSet::new();
    let mut ignored = 0;
    let mut visited = 0;
    // Retain the originating argument for same-name samples. A single file
    // never causes its parent or any sibling files to be enumerated.
    for (index, root) in roots.iter().enumerate() {
        let mut pending = vec![root.clone()];
        while let Some(path) = pending.pop() {
            if cancel.load(Ordering::Relaxed) {
                return Err("Cancelled".into());
            }
            let explicit = &path == root;
            let meta = fs::symlink_metadata(&path).map_err(|_| INPUT_ERROR)?;
            let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("");
            if meta.file_attributes() & 0x400 != 0
                || name.starts_with("~$")
                || (!explicit
                    && (name.starts_with('.')
                        || meta.file_attributes() & 0x6 != 0
                        || name.eq_ignore_ascii_case(settings::EXPORT_FOLDER)))
            {
                if explicit {
                    return Err(INPUT_ERROR.into());
                }
                ignored += 1;
                continue;
            }
            if meta.is_dir() {
                cfg.authorize(&path)?;
                if !seen.insert(path.canonicalize().map_err(|_| INPUT_ERROR)?) {
                    continue;
                }
                let mut children = Vec::new();
                for entry in fs::read_dir(&path).map_err(|_| INPUT_ERROR)? {
                    visited += 1;
                    if visited > 100_000 {
                        return Err("Folder too large / 文件夹包含超过十万项，请分批选择".into());
                    }
                    children.push(entry.map_err(|_| INPUT_ERROR)?.path());
                }
                children.sort();
                pending.extend(children.into_iter().rev());
                continue;
            }
            let ext = path
                .extension()
                .and_then(|e| e.to_str())
                .unwrap_or("")
                .to_ascii_lowercase();
            if !meta.is_file() || !matches!(ext.as_str(), "ndax" | "cex" | "xlsx" | "csv" | "txt") {
                if explicit {
                    return Err(INPUT_ERROR.into());
                }
                ignored += 1;
                continue;
            }
            cfg.authorize(&path)?;
            if !seen.insert(path.canonicalize().map_err(|_| INPUT_ERROR)?) {
                continue;
            }
            if files.len() >= 4096 {
                return Err(COUNT_ERROR.into());
            }
            let source = if cfg.direct_paths {
                let relative = if explicit {
                    Path::new(name)
                } else {
                    path.strip_prefix(root).map_err(|_| INPUT_ERROR)?
                };
                json!({"root":index+1,"relative":relative})
            } else {
                let (n, relative) = cfg
                    .roots
                    .iter()
                    .enumerate()
                    .find_map(|(n, r)| path.strip_prefix(r).ok().map(|p| (n, p)))
                    .ok_or(INPUT_ERROR)?;
                json!({"root":n+1,"relative":relative})
            };
            files.push(Input {
                path,
                source,
                explicit,
            });
        }
    }
    Ok((files, ignored))
}

struct Group {
    method: String,
    dir: PathBuf,
    items: Vec<Value>,
}
fn filename(dir: &Path, route: &str, items: &[Value]) -> Result<PathBuf, String> {
    let stem = if items.len() == 1 {
        Path::new(items[0]["path"].as_str().unwrap_or(""))
            .file_stem()
            .unwrap_or_default()
            .to_string_lossy()
            .chars()
            .filter(|c| c.is_alphanumeric() || matches!(c, '-' | '_'))
            .take(48)
            .collect::<String>()
    } else {
        format!("{}-samples", items.len())
    };
    for n in 1..=9999 {
        let suffix = if n == 1 {
            String::new()
        } else {
            format!("-{n}")
        };
        let p = dir.join(format!("EchemSpan_{route}_{stem}{suffix}.opju"));
        if crate::origin::check_target(&p).is_ok() {
            return Ok(p);
        }
    }
    Err("No available output name / 请更换导出目录".into())
}
fn render(target: &Path, route: &str, items: &[Value]) -> Result<(), String> {
    let mut child = Command::new(std::env::current_exe().map_err(|e| e.to_string())?)
        .arg("--mcp-render")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .creation_flags(0x08000000)
        .spawn()
        .map_err(|_| "Could not start Origin renderer")?;
    let request = json!({"target":target,"route":route,"items":items});
    let sent = child
        .stdin
        .take()
        .is_some_and(|mut s| serde_json::to_writer(&mut s, &request).is_ok() && s.flush().is_ok());
    let deadline = Instant::now() + Duration::from_secs(600);
    loop {
        match child.try_wait() {
            Ok(Some(_)) => break,
            Ok(None) if sent && Instant::now() < deadline => {
                std::thread::sleep(Duration::from_millis(75))
            }
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(
                    "Origin renderer timed out or disconnected / 请检查 Origin 及导出目录".into(),
                );
            }
        }
    }
    let output = child
        .wait_with_output()
        .map_err(|_| "Could not read Origin result")?;
    let response: Value = serde_json::from_slice(&output.stdout)
        .map_err(|_| "Renderer failed / 请检查 WebView2 和 Origin")?;
    if !output.status.success() || response["ok"] != true {
        return Err(crate::offline::diagnostic(
            response["error"].as_str().unwrap_or("Origin export failed"),
        ));
    }
    if !target.is_file() || !target.with_extension("png").is_file() {
        return Err("Incomplete export".into());
    }
    Ok(())
}

pub fn call(name: &str, arguments: Value, cancel: &AtomicBool) -> Result<Value, String> {
    let cfg = settings::enabled()?;
    let mut args: Args =
        serde_json::from_value(arguments).map_err(|_| "Invalid arguments / 输入参数无效")?;
    if args
        .method
        .as_deref()
        .is_some_and(|r| !METHODS.contains(&r))
    {
        return Err("Unknown method".into());
    }
    settings::check_options(&args.options, false)?;
    if args.options.get("bounds").is_some() {
        args.options["auto"] = false.into()
    }
    let (files, mut ignored) = inputs(&cfg, &mut args, cancel)?;
    let inspect = name == "inspect_data";
    let export = matches!(name, "export_origin" | "process_batch");
    let mut items = vec![];
    let mut groups: Vec<Group> = vec![];
    let mut status = "ok";
    for Input {
        path,
        source,
        explicit,
    } in files
    {
        if cancel.load(Ordering::Relaxed) {
            return Err("Cancelled".into());
        }
        cfg.authorize(&path)?;
        if !explicit && !crate::mcp_analysis::possible_table(&path) {
            ignored += 1;
            continue;
        }
        let mut result = match crate::mcp_analysis::examine(
            &path,
            args.method.as_deref(),
            &args.options,
            &cfg.presets,
            inspect,
        ) {
            Ok(result) => result,
            Err(e) if !explicit && e == crate::mcp_analysis::UNRECOGNIZED => {
                ignored += 1;
                continue;
            }
            Err(e) => json!({"status":"error","message":crate::offline::diagnostic(e)}),
        };
        if items.len() >= LIMIT {
            return Err(COUNT_ERROR.into());
        }
        result["file"] = json!(path.file_name().unwrap_or_default().to_string_lossy());
        result["source"] = source;
        if result["status"] == "error" {
            status = "error";
        } else if result["status"] != "ready" && status == "ok" {
            status = "needs_input";
        } else if export && result["status"] == "ready" {
            let method = result["route"].as_str().ok_or("Missing method")?;
            let input = json!({"path":path,"revision":result["revision"],"options":result["options"],"index":items.len()});
            let dir = cfg.destination(&path)?;
            if let Some(group) = groups.iter_mut().find(|g| {
                g.method == method && g.dir == dir && method != "tafel" && g.items.len() < 32
            }) {
                group.items.push(input);
            } else {
                groups.push(Group {
                    method: method.into(),
                    dir,
                    items: vec![input],
                });
            }
        }
        result
            .as_object_mut()
            .ok_or("Invalid result")?
            .remove("revision");
        items.push(result);
    }
    if items.is_empty() {
        return Err(COUNT_ERROR.into());
    }
    let mut outputs = vec![];
    let mut error = None;
    if export && status == "ok" {
        let _lock = settings::export_lock()?;
        // Do not create output folders until every sample is ready. Re-read
        // settings before committing, and validate again inside the renderer.
        let active = settings::enabled()?;
        if active.direct_paths != cfg.direct_paths {
            return Err("Access mode changed / 访问模式已更改，请重试".into());
        }
        for group in &groups {
            if cancel.load(Ordering::Relaxed) {
                return Err("Cancelled".into());
            }
            let first = Path::new(group.items[0]["path"].as_str().ok_or(INPUT_ERROR)?);
            if active.destination(first)? != group.dir {
                return Err("Output folder changed / 导出目录已更改，请重试".into());
            }
            active.prepare_destination(first)?;
        }
        for Group {
            method,
            dir,
            items: mut group,
        } in groups
        {
            if cancel.load(Ordering::Relaxed) {
                return Err("Cancelled".into());
            }
            if group.len() > 1 {
                // Keep overlay legends compact. The sample mapping is returned
                // alongside the original relative path and stored in the book.
                for (n, entry) in group.iter_mut().enumerate() {
                    let alias = format!("S{:02}", n + 1);
                    let ix = entry["index"].as_u64().unwrap() as usize;
                    items[ix]["sample"] = json!(alias);
                    entry["name"] = json!(alias);
                }
            }
            let target = filename(&dir, &method, &group).and_then(|target| {
                render(&target, &method, &group)?;
                Ok(target)
            });
            let target = match target {
                Ok(path) => path,
                Err(e) => {
                    error=Some(format!("{}: {}. Check local Origin and PowerShell / 请检查本机 Origin、PowerShell 及导出目录",method,crate::offline::diagnostic(e)));
                    status = if outputs.is_empty() {
                        "error"
                    } else {
                        "partial"
                    };
                    break;
                }
            };
            let indices: Vec<u64> = group
                .iter()
                .filter_map(|x| x["index"].as_u64().map(|i| i + 1))
                .collect();
            outputs.push(json!({"route":method,"samples":group.len(),"itemNumbers":indices,"opju":target,"png":target.with_extension("png")}));
        }
    }
    let mut report = json!({"status":status,"items":items,"ignored":ignored,"outputs":outputs});
    if let Some(e) = error {
        report["message"] = e.into()
    }
    Ok(report)
}
