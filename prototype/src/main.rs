#![windows_subsystem = "windows"]
mod offline;
mod update;
mod privacy;
mod source;
mod safe_output;
mod analysis;
mod legacy;
mod legacy_save;
mod cex;
mod cex_symmetric;
mod native;
mod mcp;
mod mcp_jobs;
mod mcp_settings;
mod mcp_analysis;
mod mcp_render;
mod intake;
mod summary;
mod origin;
mod origin_preview;
mod project;
mod xlsx;
mod full;
mod full_workspace;
mod tafel;
mod trend;
mod publication_origin;
mod tafel_origin;
mod vector_pdf;
mod tafel_workspace;
mod aurbach;
mod cycling;
mod half_workspace;
mod workspaces;
mod desktop;
mod ndax;
use analysis::Trace;
use std::{
    fs::{self, File},
    io::{BufWriter, Read, Write},
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
    time::Instant,
};
use tauri::{ipc::Response, Manager};
#[derive(Default)]
struct Session(Mutex<Option<Arc<Trace>>>);
struct Startup {
    started: Instant,
    file: Option<PathBuf>,
    report: Option<PathBuf>,
}

fn sample() -> Option<PathBuf> {
    let mut p = std::env::current_exe().ok()?;
    p.set_file_name("sample-path.txt");
    let path = PathBuf::from(fs::read_to_string(p).ok()?.trim());
    path.is_file().then_some(path)
}
fn parse(p: &Path) -> Result<Trace, String> {
    if !p
        .extension()
        .is_some_and(|s| s.eq_ignore_ascii_case("ndax"))
    {
        return Err("请打开 .ndax 对称电池文件".into());
    }
    let t = analysis::analyze(p)?;
    if t.x.last().copied().unwrap_or_default() <= 0. {
        return Err("测试时长必须大于零".into());
    }
    Ok(t)
}
fn csv(t: &Trace, cycles: bool, path: &Path) -> Result<(), String> {
    desktop::create_output(path, |file| write_csv(t, cycles, file).map_err(|e| e.to_string()))
}
fn write_csv(t: &Trace, cycles: bool, file: &mut File) -> std::io::Result<()> {
    let mut w = BufWriter::new(file);
    if cycles {
        writeln!(
            w,
            "Cycle,Stage,Time_h,Current_mA,First_mV,Reverse_mV,Polarization_mV"
        )?;
        for c in &t.cycles {
            writeln!(
                w,
                "{},{},{},{},{},{},{}",
                c.number,
                c.stage,
                c.time,
                c.current.map(|v| v.to_string()).unwrap_or_default(),
                c.first,
                c.reverse,
                (c.first - c.reverse).abs() / 2.
            )?;
        }
    } else {
        writeln!(w, "Time_h,Voltage_mV")?;
        for (x, y) in t.x.iter().zip(&t.y) {
            writeln!(w, "{x},{y}")?;
        }
    }
    w.flush()
}
#[tauri::command]
fn ready(
    window: tauri::WebviewWindow,
    start: tauri::State<Startup>,
) -> Result<serde_json::Value, String> {
    if start.report.is_none() {
        window.show().map_err(|e| e.to_string())?;
    }
    Ok(
        serde_json::json!({"probe":start.report.is_some(),"file":start.file,"sample":sample().is_some(),"ms":start.started.elapsed().as_secs_f64()*1000.}),
    )
}
#[derive(serde::Deserialize)]
struct Snapshot {
    name: String,
    n: usize,
    cycles: Vec<analysis::Cycle>,
    skipped: usize,
}

// The desktop passes its existing analysis through a private pipe. No reread,
// recalculation or persistent copy of the user's raw file is needed.
fn from_desktop(mut reader: impl Read) -> Result<(String, Trace), String> {
    let mut size = [0u8; 8];
    reader.read_exact(&mut size).map_err(|e| e.to_string())?;
    let len = u64::from_le_bytes(size);
    if len > 64 * 1024 * 1024 {
        return Err("数据头过大".into());
    }
    let meta: Snapshot =
        serde_json::from_reader(reader.by_ref().take(len)).map_err(|e| e.to_string())?;
    if !(2..=16_000_000).contains(&meta.n) {
        return Err("预览点数超出范围".into());
    }
    let mut array = || -> Result<Vec<f64>, String> {
        let mut bytes = vec![0; meta.n * 8];
        reader.read_exact(&mut bytes).map_err(|e| e.to_string())?;
        Ok(bytes
            .chunks_exact(8)
            .map(|a| f64::from_le_bytes(a.try_into().unwrap()))
            .collect())
    };
    let x = array()?;
    let y = array()?;
    if x.iter().chain(&y).any(|v| !v.is_finite())
        || x.windows(2).any(|a| a[1] < a[0])
        || x[meta.n - 1] <= 0.
    {
        return Err("时间轴或电压无效".into());
    }
    Ok((
        meta.name,
        Trace {
            x,
            y,
            cycles: meta.cycles,
            skipped: meta.skipped,
            audit: Default::default(),
        },
    ))
}

fn load_blocking(app: tauri::AppHandle, source: String) -> Result<Response, String> {
    let desktop = source == "--snapshot";
    let (name, trace, ms) = if desktop {
        let (name, t) = from_desktop(std::io::stdin().lock())?;
        (name, t, 0.)
    } else {
        let path = match source.as_str() {
            "" => rfd::FileDialog::new()
                .add_filter("Neware NDAX", &["ndax"])
                .pick_file()
                .ok_or("cancel")?,
            "sample" => sample().ok_or("找不到示例，请手动选取 NDAX 文件")?,
            _ => PathBuf::from(source),
        };
        let started = Instant::now();
        let trace = parse(&path)?;
        (
            path.file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned(),
            trace,
            started.elapsed().as_secs_f64() * 1000.,
        )
    };
    let t = Arc::new(trace);
    let info = serde_json::json!({"ms":ms,"name":name,"desktop":desktop,"n":t.x.len(),"cycles":t.cycles,"skipped":t.skipped});
    let mut out = vec![0u8; 8];
    serde_json::to_writer(&mut out, &info).map_err(|e| e.to_string())?;
    let offset = out.len().next_multiple_of(8);
    out.resize(offset, b' ');
    out[..8].copy_from_slice(&(offset as u64).to_le_bytes());
    out.reserve(t.x.len() * 16);
    for n in t.x.iter().chain(&t.y) {
        out.extend_from_slice(&n.to_le_bytes())
    }
    *app.state::<Session>()
        .0
        .lock()
        .map_err(|_| "读取状态异常")? = Some(t);
    Ok(Response::new(out))
}

#[tauri::command]
async fn load(app: tauri::AppHandle, source: String) -> Result<Response, String> {
    tauri::async_runtime::spawn_blocking(move || load_blocking(app, source))
        .await
        .map_err(|e| e.to_string())?
}
#[tauri::command]
async fn export_csv(app: tauri::AppHandle, cycles: bool) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let t = app
            .state::<Session>()
            .0
            .lock()
            .map_err(|_| "读取状态异常")?
            .clone()
            .ok_or("请先导入数据")?;
        let name = if cycles {
            "polarization.csv"
        } else {
            "voltage.csv"
        };
        let dest = rfd::FileDialog::new()
            .add_filter("CSV", &["csv"])
            .set_file_name(name)
            .save_file()
            .ok_or("cancel")?;
        csv(&t, cycles, &dest)?;
        Ok(dest.display().to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}
#[tauri::command]
fn report(app: tauri::AppHandle, start: tauri::State<Startup>, data: String) {
    if let Some(path) = &start.report {
        let result = File::create_new(path).and_then(|mut f| f.write_all(data.as_bytes()));
        app.exit(if result.is_ok() { 0 } else { 1 });
    }
}
// Headless regression entry point. COM printing needs a running WebView2 event loop.
fn vector_check(source: PathBuf, output: PathBuf) {
    let mut context = tauri::generate_context!();
    context.config_mut().app.windows[0].url =
        tauri::WebviewUrl::External("about:blank".parse().unwrap());
    tauri::Builder::default()
        .plugin(offline::navigation())
        .setup(move |app| {
            let handle = app.handle().clone();
            tauri::async_runtime::spawn(async move {
                let run = async {
                    if !output.extension().is_some_and(|s| s.eq_ignore_ascii_case("pdf")) || output.exists() {
                        return Err("Choose a new .pdf filename".to_owned());
                    }
                    let svg = String::from_utf8(offline::read_file(&source, 128 * 1024 * 1024)?).map_err(|_| "Invalid SVG encoding")?;
                    let pdf = vector_pdf::convert(handle.clone(), svg).await?;
                    desktop::create_output(&output, |f| f.write_all(&pdf).map_err(|e|e.to_string()))
                }.await;
                if let Err(e) = &run {
                    let _ = writeln!(std::io::stderr(), "{}", crate::offline::diagnostic(e));
                }
                handle.exit(if run.is_ok() { 0 } else { 1 });
            });
            Ok(())
        })
        .run(context)
        .expect("WebView2 initialization failed");
}

fn main() {
    #[cfg(windows)]
    if !offline::initialize() {
        let _ = writeln!(std::io::stderr(), "Installation check failed. Restore the verified EchemSpan package.");
        std::process::exit(3);
    }
    #[cfg(not(debug_assertions))]
    std::panic::set_hook(Box::new(|_| {
        let _ = writeln!(std::io::stderr(), "Unexpected application error. Diagnostic details omitted.");
    }));
    let started = Instant::now();
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if args.len() == 1 && args[0] == "--mcp" {
        mcp::run();
        return;
    }
    if args.len() == 1 && args[0] == "--mcp-render" {
        mcp_render::run();
        return;
    }
    if args.len() == 1 && args[0] == "--origin-preview" {
        origin_preview::run();
        return;
    }
    if args.len() == 3 && args[0] == "--vector-pdf-check" {
        vector_check(PathBuf::from(&args[1]), PathBuf::from(&args[2]));
        return;
    }
    if args.len() == 1 && args[0] == "--trend" {
        let result = serde_json::from_reader(std::io::stdin().lock())
            .map_err(|e| e.to_string())
            .and_then(|request| trend::analyze(&request))
            .and_then(|output| serde_json::to_writer(std::io::stdout().lock(), &output)
                .map_err(|e| e.to_string()));
        if let Err(e) = result {
            let _ = writeln!(std::io::stderr(), "{}", crate::offline::diagnostic(e));
            std::process::exit(1);
        }
        return;
    }
    if args.len()==2 && args[0]=="--cex" {
        match cex::decode(Path::new(&args[1])){
            Ok(steps)=>serde_json::to_writer(std::io::stdout().lock(),&steps).unwrap(),
            Err(e)=>{let _=writeln!(std::io::stderr(), "{}", crate::offline::diagnostic(e));std::process::exit(1)}
        }
        return;
    }
    if native::dispatch(&args) {return;}
    if args.first().is_some_and(|a|a=="--workspace" || a=="--workspace-probe") {
        desktop::standalone(&args);
        return;
    }
    if args.len()==3 && args[0]=="--xlsx" {
        let result=(|| -> Result<(),String> {
            let bytes=offline::read_file(Path::new(&args[1]), 512 * 1024 * 1024)?;
            let input=serde_json::from_slice(&bytes).map_err(|e|e.to_string())?;
            let out=xlsx::workbook(&input)?;
            desktop::create_output(Path::new(&args[2]),|f|f.write_all(&out).map_err(|e|e.to_string()))
        })();
        if let Err(e)=result{let _=writeln!(std::io::stderr(), "{}", crate::offline::diagnostic(e));std::process::exit(1)}
        return;
    }
    if args.len()==4 && args[0]=="--analyze" {
        workspaces::run_cli(&args);
        return;
    }
    if args.len() == 1 && (args[0] == "--desktop" || args[0] == "--desktop-probe") {
        desktop::run(args[0] == "--desktop-probe");
        return;
    }
    if args.len() == 2 && args[0] == "--ndax" {
        let writer = BufWriter::with_capacity(256 * 1024, std::io::stdout().lock());
        if ndax::write_frame(Path::new(&args[1]), writer).is_err() {
            std::process::exit(2)
        }
        return;
    }
    if args.len() == 2 && args[0] == "--records" {
        let writer = BufWriter::with_capacity(256 * 1024, std::io::stdout().lock());
        if analysis::write_records(Path::new(&args[1]), writer).is_err() {
            std::process::exit(2)
        }
        return;
    }
    if args.len() == 3 && args[0] == "--verify" {
        let output = PathBuf::from(&args[2]);
        let result = (|| -> Result<(), String> {
            let t = parse(Path::new(&args[1]))?;
            let ms = started.elapsed().as_secs_f64() * 1000.;
            csv(&t, false, &output.with_extension("points.csv"))?;
            csv(&t, true, &output.with_extension("cycles.csv"))?;
            let mut f = File::create_new(&output).map_err(|e| e.to_string())?;
            write!(f, "{}", serde_json::json!({"ms":ms,"skipped":t.skipped}))
                .map_err(|e| e.to_string())
        })();
        if let Err(err) = result {
            if let Ok(mut f) = File::create_new(output.with_extension("err")) {
                let _ = write!(f, "{}", offline::diagnostic(err));
            }
            std::process::exit(1)
        }
        return;
    }
    let probe = args.len() == 3 && args[0] == "--probe";
    let startup = Startup {
        started,
        file: args.get(usize::from(probe)).map(PathBuf::from),
        report: probe.then(|| PathBuf::from(&args[2])),
    };
    tauri::Builder::default()
        .plugin(offline::navigation())
        .manage(Session::default())
        .manage(startup)
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, .. }) = event {
                if let (Some(w), Some(path)) = (window.get_webview_window("main"), paths.first()) {
                    if let Ok(arg) = serde_json::to_string(&path.to_string_lossy()) {
                        let _ = w.eval(format!("window.openSample?.({arg})"));
                    }
                }
            }
        })
        .invoke_handler(tauri::generate_handler![ready, load, export_csv, report])
        .run(tauri::generate_context!())
        .expect("EchemSpan startup failed");
}
