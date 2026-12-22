//! Print the application's restricted static SVG through a hidden WebView2.
use std::sync::{
    atomic::{AtomicBool, AtomicU64, Ordering},
    mpsc, Arc,
};
use std::time::Duration;
use tauri::{WebviewUrl, WebviewWindowBuilder};
use webview2_com::Microsoft::Web::WebView2::Win32::{ICoreWebView2Environment6, ICoreWebView2_16};
use webview2_com::{NavigationCompletedEventHandler, PrintToPdfStreamCompletedHandler};
use windows::core::{Interface, PWSTR};

static NEXT_WINDOW: AtomicU64 = AtomicU64::new(0);

fn validate(svg: &str) -> Result<[f64; 2], String> {
    // Reject active content, links, external resources and unsupported effects before
    // parsing. Only elements emitted by EchemVector are permitted.
    if svg.len() > 128 * 1024 * 1024 {
        return Err("SVG is too large".into());
    }
    let doc = roxmltree::Document::parse(svg).map_err(|e| format!("Invalid SVG: {e}"))?;
    let root = doc.root_element();
    if root.tag_name().name() != "svg"
        || root.tag_name().namespace() != Some("http://www.w3.org/2000/svg")
    {
        return Err("Invalid SVG root".into());
    }
    for n in doc.descendants().filter(|n| n.is_element()) {
        if n.tag_name().namespace() != Some("http://www.w3.org/2000/svg")
            || !matches!(
                n.tag_name().name(),
                "svg" | "defs" | "clipPath" | "g" | "path" | "rect" | "circle" | "text"
            )
        {
            return Err("Unsupported SVG element".into());
        }
        for a in n.attributes() {
            if a.namespace().is_some()
                || !matches!(
                    a.name(),
                    "width"
                        | "height"
                        | "viewBox"
                        | "id"
                        | "clip-path"
                        | "x"
                        | "y"
                        | "d"
                        | "fill"
                        | "stroke"
                        | "stroke-width"
                        | "stroke-dasharray"
                        | "cx"
                        | "cy"
                        | "r"
                        | "transform"
                        | "text-anchor"
                        | "dominant-baseline"
                        | "style"
                        | "textLength"
                        | "lengthAdjust"
                )
            {
                return Err("Unsupported SVG attribute".into());
            }
            let value = a.value().to_ascii_lowercase();
            if a.name() != "clip-path"
                && (value.contains("url(")
                    || value.contains("@import")
                    || value.contains("expression("))
            {
                return Err("External SVG resource is not allowed".into());
            }
            if a.name() == "clip-path"
                && !(value.starts_with("url(#plot")
                    && value.ends_with(')')
                    && value[9..value.len() - 1]
                        .chars()
                        .all(|c| c.is_ascii_digit()))
            {
                return Err("Invalid clipping path".into());
            }
        }
    }
    let mut dimensions = [0.0_f64; 2];
    for (index, attr) in ["width", "height"].into_iter().enumerate() {
        let value: f64 = root
            .attribute(attr)
            .ok_or("Missing SVG dimensions")?
            .parse()
            .map_err(|_| "Invalid SVG dimensions")?;
        if !value.is_finite() || value < 200.0 || value > 40_000.0 {
            return Err("PDF page dimensions must be between 1 and 200 inches".into());
        }
        dimensions[index] = value;
    }
    Ok(dimensions)
}

/// Render in a private hidden window; PDF is returned in memory.
pub async fn convert(app: tauri::AppHandle, svg: String) -> Result<Vec<u8>, String> {
    let [width, height] = validate(&svg)?;
    let temporary = crate::project::temporary()?;
    let file = temporary.0.join("chart.html");
    // The document has no active content. SVG elements and attributes have already
    // been validated and CSP forbids external resources even if parsing changes.
    let html = format!(
        r#"<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><style>@page{{size:{w}in {h}in;margin:0}}html,body{{margin:0;padding:0;width:{w}in;height:{h}in}}svg{{display:block;width:{w}in;height:{h}in}}</style></head><body>{svg}</body></html>"#,
        w = width / 200.0,
        h = height / 200.0
    );
    std::fs::write(&file, html).map_err(|e| format!("Cannot write temporary chart: {e}"))?;
    let url = tauri::Url::from_file_path(&file).map_err(|_| "Cannot create temporary chart URL")?;
    let label = format!(
        "vector-pdf-{}-{}",
        std::process::id(),
        NEXT_WINDOW.fetch_add(1, Ordering::Relaxed)
    );
    let permitted = url.clone();
    let window = WebviewWindowBuilder::new(
        &app,
        label,
        WebviewUrl::External("about:blank".parse().unwrap()),
    )
    .on_navigation(move |u| u.as_str() == "about:blank" || *u == permitted)
    .visible(false)
    .skip_taskbar(true)
    .build()
    .map_err(|e| format!("Cannot create PDF renderer: {e}"))?;
    let (tx, rx) = mpsc::channel::<Result<Vec<u8>, String>>();
    let setup_tx = tx.clone();
    let target = url.to_string();
    let setup = window.with_webview(move |view| {
        let result: windows::core::Result<()> = (|| unsafe {
            let core = view.controller().CoreWebView2()?;
            core.Settings()?.SetIsScriptEnabled(false)?;
            let env: ICoreWebView2Environment6 = view.environment().cast()?;
            let settings = env.CreatePrintSettings()?;
            settings.SetPageWidth(width / 200.0)?;
            settings.SetPageHeight(height / 200.0)?;
            settings.SetMarginTop(0.0)?;
            settings.SetMarginBottom(0.0)?;
            settings.SetMarginLeft(0.0)?;
            settings.SetMarginRight(0.0)?;
            settings.SetShouldPrintBackgrounds(true)?;
            let printed = Arc::new(AtomicBool::new(false));
            let event_tx = setup_tx.clone();
            let expected = target.clone();
            let handler = NavigationCompletedEventHandler::create(Box::new(move |sender, args| {
                let result: windows::core::Result<()> = (|| {
                    let Some(core) = sender else { return Ok(()) };
                    let mut source = PWSTR::null();
                    core.Source(&mut source)?;
                    if webview2_com::take_pwstr(source) != expected {
                        return Ok(());
                    }
                    if printed.swap(true, Ordering::SeqCst) {
                        return Ok(());
                    }
                    let args = args.ok_or(windows::core::Error::empty())?;
                    let mut ok = windows::core::BOOL(0);
                    args.IsSuccess(&mut ok)?;
                    if !ok.as_bool() {
                        let _ = event_tx.send(Err("Failed to load PDF chart".into()));
                        return Ok(());
                    }
                    let print_tx = event_tx.clone();
                    let callback = PrintToPdfStreamCompletedHandler::create(Box::new(
                        move |status, stream| {
                            let output = (|| -> Result<Vec<u8>, String> {
                                status.map_err(|e| format!("PDF printing failed: {e}"))?;
                                let stream = stream.ok_or("PDF printing returned no stream")?;
                                let mut bytes = Vec::new();
                                let mut chunk = [0_u8; 65536];
                                loop {
                                    let mut read = 0u32;
                                    stream
                                        .Read(
                                            chunk.as_mut_ptr().cast(),
                                            chunk.len() as u32,
                                            Some(&mut read),
                                        )
                                        .ok()
                                        .map_err(|e| format!("Cannot read PDF: {e}"))?;
                                    if read == 0 {
                                        break;
                                    }
                                    if bytes.len() + read as usize > 512 * 1024 * 1024 {
                                        return Err("PDF is too large".into());
                                    }
                                    bytes.extend_from_slice(&chunk[..read as usize]);
                                }
                                if !bytes.starts_with(b"%PDF-") {
                                    return Err("Invalid PDF data".into());
                                }
                                Ok(bytes)
                            })();
                            let _ = print_tx.send(output);
                            Ok(())
                        },
                    ));
                    let printer: ICoreWebView2_16 = core.cast()?;
                    printer.PrintToPdfStream(&settings, &callback)?;
                    Ok(())
                })();
                if let Err(e) = result {
                    let _ = event_tx.send(Err(format!("PDF print failed: {e}")));
                }
                Ok(())
            }));
            let mut token = 0;
            core.add_NavigationCompleted(&handler, &mut token)?;
            let wide = webview2_com::CoTaskMemPWSTR::from(target.as_str());
            core.Navigate(*wide.as_ref().as_pcwstr())?;
            Ok(())
        })();
        if let Err(e) = result {
            let _ = setup_tx.send(Err(format!("Cannot initialize PDF renderer: {e}")));
        }
    });
    if let Err(e) = setup {
        let _ = window.close();
        return Err(format!("Cannot access PDF renderer: {e}"));
    }
    drop(tx);
    let result = match tauri::async_runtime::spawn_blocking(move || {
        rx.recv_timeout(Duration::from_secs(120))
    })
    .await
    {
        Ok(result) => result.map_err(|e| format!("PDF rendering did not complete: {e}")),
        Err(e) => Err(format!("PDF rendering task failed: {e}")),
    };
    let _ = window.close();
    drop(temporary);
    result?
}
