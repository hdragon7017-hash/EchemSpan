//! Native Origin automation. Only trusted script code is executed. Scene data
//! travels through stdin and output is staged outside the user's experiment.
use base64::{engine::general_purpose::STANDARD, Engine};
use serde_json::{json, Value};
use std::{
    fs::File,
    io::Read,
    os::windows::process::CommandExt,
    path::Path,
    process::{Command, Stdio},
};

fn err(e: impl std::fmt::Display) -> String {
    e.to_string()
}
fn axis(v: &[Value]) -> Result<f64, String> {
    let lo = v[0].as_f64().ok_or("Missing axis minimum")?;
    let hi = v[1].as_f64().ok_or("Missing axis maximum")?;
    let step = (hi - lo) / 6.;
    if !step.is_finite() || step <= 0. {
        return Err("Invalid axis bounds".into());
    }
    let scale = 10f64.powf(step.log10().floor());
    [1., 1.5, 2., 2.5, 3., 4., 5., 6., 8., 10.]
        .iter()
        .map(|v| v * scale)
        .find(|v| v.is_finite() && *v >= step && *v > 0.)
        .ok_or("Invalid tick increment".into())
}

fn template(scene: &Value) -> Option<&'static [u8]> {
    if scene["plotIndex"].as_u64().unwrap_or(0) != 0 {
        return None;
    }
    match scene["route"].as_str()? {
        "aurbach" => Some(include_bytes!("../../templates/AurbachCE.otpu")),
        "long_ce" => Some(include_bytes!("../../templates/LongCycleCE.otpu")),
        "cycle_profiles" => Some(include_bytes!("../../templates/CycleProfiles.otpu")),
        _ => None,
    }
}

pub(crate) fn prepare(scene: &mut Value, folder: &Path) -> Result<Value, String> {
    let limits = scene["limits"]
        .as_array()
        .filter(|x| x.len() == 4)
        .ok_or("Invalid limits")?;
    let (dx, dy) = (axis(&limits[..2])?, axis(&limits[2..])?);
    let second = !scene["rightLimits"].is_null();
    let dr = if second {
        Some(axis(
            scene["rightLimits"]
                .as_array()
                .filter(|v| v.len() == 2)
                .ok_or("Invalid right axis")?,
        )?)
    } else {
        None
    };
    for key in ["xlabel", "ylabel", "rightLabel"]
        .iter()
        .take(if second { 3 } else { 2 })
    {
        let label = scene[*key].as_str().ok_or("Missing axis title")?;
        if label.trim().is_empty() || label.len() > 1024 || label.chars().any(char::is_control) {
            return Err("Invalid axis title".into());
        }
    }
    if !scene["textSize"].is_null()
        && !scene["textSize"]
            .as_f64()
            .is_some_and(|n| (10.0..=24.0).contains(&n))
    {
        return Err("Invalid font size".into());
    }
    let tpl = template(scene);
    let style: Value = serde_json::from_str(THESIS_STYLE).map_err(err)?;
    let defaults = scene["originStyled"] != true && scene["route"].is_string();
    let series = scene["series"].as_array_mut().ok_or("Missing series")?;
    if series.is_empty() || series.len() > 8192 {
        return Err("Invalid series count".into());
    }
    let mut counts = [0, 0];
    for (i, line) in series.iter_mut().enumerate() {
        let idx = match line.get("axis") {
            None => 0,
            Some(n) if n == 0 => 0,
            Some(n) if n == 1 && second => 1,
            _ => return Err("Invalid axis binding".into()),
        };
        if let Some(label) = line.get("label").filter(|s| !s.is_null()) {
            if !label
                .as_str()
                .is_some_and(|s| s.len() <= 4096 && !s.chars().any(char::is_control))
            {
                return Err("Invalid series label".into());
            }
        }
        for key in ["width", "radius"] {
            if let Some(v) = line.get(key) {
                if !v.as_f64().is_some_and(|w| (0.0..=20.0).contains(&w)) {
                    return Err("Invalid curve style".into());
                }
            }
        }
        if let Some(v) = line.get("color") {
            if !v.as_str().is_some_and(|c| {
                c.len() == 7 && c.starts_with('#') && c[1..].bytes().all(|b| b.is_ascii_hexdigit())
            }) {
                return Err("Invalid color".into());
            }
        }
        let x = line["x"].as_array().ok_or("Missing X")?;
        let y = line["y"].as_array().ok_or("Missing Y")?;
        if x.len() != y.len() || x.len() > 16_000_000 {
            return Err("Invalid series length".into());
        }
        let n = x.len();
        if n > 0 {
            counts[idx] += 1;
            // COM receives native doubles. Nulls are Origin missing coordinates,
            // never zeroes, and numeric data never crosses a text formatter.
            let mut data = Vec::with_capacity(16 * n);
            for (a, b) in x.iter().zip(y) {
                for v in [a, b] {
                    let num = if v.is_null() {
                        f64::NAN
                    } else {
                        v.as_f64().ok_or("Invalid XY value")?
                    };
                    data.extend_from_slice(&num.to_le_bytes());
                }
            }
            std::fs::write(folder.join(format!("xy{i}.bin")), data).map_err(err)?;
        }
        let mut meta = json!({"count":n,"axis":idx,"color":line.get("color").cloned().unwrap_or(json!("#346f70"))});
        for key in ["width", "radius", "marker", "label", "dash"] {
            if let Some(v) = line.get(key) {
                meta[key] = v.clone();
            }
        }
        if defaults {
            meta["color"] = style["colors"][i % 4].clone();
            if meta["width"].as_f64() != Some(0.0) {
                meta["width"] = style["line_pt"].clone();
            }
            meta["radius"] = json!(style["marker"]["size_pt"].as_f64().unwrap() / 2.0);
        }
        *line = meta;
    }
    if counts[0] == 0 || second && counts[1] == 0 {
        return Err("Missing series for an active axis".into());
    }
    if let Some(bytes) = tpl {
        std::fs::write(folder.join("Graph.otpu"), bytes).map_err(err)?;
    }
    let mut meta = json!({});
    for key in [
        "xlabel",
        "ylabel",
        "rightLabel",
        "limits",
        "rightLimits",
        "publication",
        "hideLegend",
        "grid",
        "serif",
        "textSize",
        "ce",
        "series",
    ] {
        if let Some(v) = scene.get_mut(key) {
            meta[key] = v.take();
        }
    }
    Ok(
        json!({"scene":meta,"target":folder.join("Graph.opju"),"binary":true,"template":tpl.is_some(),"dx":dx,"dy":dy,"dr":dr}),
    )
}

pub fn check_target(path: &Path) -> Result<(), String> {
    if !path
        .extension()
        .is_some_and(|v| v.eq_ignore_ascii_case("opju"))
        || path.exists()
        || path.with_extension("png").exists()
    {
        return Err("Choose a new .opju filename".into());
    }
    Ok(())
}

pub fn direct(path: &Path, payload: &[u8]) -> Result<(), String> {
    check_target(path)?;
    let mut scene: Value = serde_json::from_slice(payload).map_err(err)?;
    let guard = crate::project::temporary()?;
    // Workspace exports share the complete project's renderer and specialist
    // annotations. Keep the untagged, caller-styled low-level bridge compatible.
    if scene["originStyled"] == true || scene["route"].is_string() {
        let plot = crate::publication_origin::prepare_plot(&mut scene, &guard.0, 0)?;
        let request =
            json!({"target":guard.0.join("Graph.opju"),"quick":true,"plots":[plot],"audit":[]});
        return render(
            path,
            &guard.0,
            &request,
            include_str!("publication_origin.ps1"),
            2400,
        );
    }
    let request = prepare(&mut scene, &guard.0)?;
    render(path, &guard.0, &request, include_str!("origin.ps1"), 2400)
}

const THESIS_STYLE: &str = include_str!("../../templates/ThesisStyle/ThesisStyle.json");

// The script and the template always come from the application resources.
// Project and sample data are sent separately over stdin and binary columns.
pub fn render(
    path: &Path,
    folder: &Path,
    request: &Value,
    script: &'static str,
    width: u32,
) -> Result<(), String> {
    let target = folder.join("Graph.opju");
    let source = format!(
        "$esStyle=ConvertFrom-Json '{}'\n{}\n{}",
        THESIS_STYLE.replace('\'', "''"),
        include_str!("origin_style.ps1"),
        script
    );
    let script = source.as_str();
    let encoded = STANDARD.encode(
        script
            .encode_utf16()
            .flat_map(u16::to_le_bytes)
            .collect::<Vec<_>>(),
    );
    let powershell =
        std::path::PathBuf::from(std::env::var_os("SystemRoot").ok_or("Missing SystemRoot")?)
            .join(r"System32\WindowsPowerShell\v1.0\powershell.exe");
    let mut command = Command::new(powershell);
    command.args(["-NoProfile", "-NonInteractive"]);
    if encoded.len() <= 32_000 {
        command.args(["-EncodedCommand", &encoded]);
    } else {
        // Avoid the Windows command-line length limit for complex templates.
        command.args(["-Command", script]);
    }
    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .creation_flags(0x08000000)
        .spawn()
        .map_err(err)?;
    let result = serde_json::to_writer(child.stdin.take().ok_or("Missing stdin")?, request);
    let output = child.wait_with_output().map_err(err)?;
    if !output.status.success() {
        return Err(String::from_utf8_lossy(&output.stderr)
            .chars()
            .take(500)
            .collect());
    }
    result.map_err(err)?;
    let png = crate::origin_preview::cleaned(folder, width)
        .unwrap_or_else(|| target.with_extension("png"));
    let mut header = [0; 24];
    File::open(&png)
        .and_then(|mut f| f.read_exact(&mut header))
        .map_err(err)?;
    if &header[..8] != b"\x89PNG\r\n\x1a\n"
        || header[16..20] != width.to_be_bytes()
        || header[20..24] == [0; 4]
        || target.metadata().map_err(err)?.len() < 1024
    {
        return Err("Invalid Origin preview or project".into());
    }
    let mut project = File::open(&target).map_err(err)?;
    let mut preview = File::open(&png).map_err(err)?;
    crate::safe_output::create_pair(
        path,
        |out| std::io::copy(&mut project, out).map(|_| ()).map_err(err),
        &path.with_extension("png"),
        |out| std::io::copy(&mut preview, out).map(|_| ()).map_err(err),
    )
}

#[cfg(test)]
mod output_safety_tests {
    use super::check_target;
    use std::{
        fs,
        time::{SystemTime, UNIX_EPOCH},
    };
    #[test]
    fn requires_unused_project_and_preview_names() {
        let root = std::env::temp_dir().join(format!(
            "echemspan-origin-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir(&root).unwrap();
        let path = root.join("figure.opju");
        assert!(check_target(&path).is_ok());
        fs::write(path.with_extension("png"), b"synthetic preview").unwrap();
        assert!(check_target(&path).is_err());
        assert_eq!(
            fs::read(path.with_extension("png")).unwrap(),
            b"synthetic preview"
        );
        fs::remove_file(path.with_extension("png")).unwrap();
        fs::write(&path, b"synthetic source").unwrap();
        assert!(check_target(&path).is_err());
        assert_eq!(fs::read(&path).unwrap(), b"synthetic source");
        assert!(check_target(&root.join("figure.txt")).is_err());
        fs::remove_dir_all(root).unwrap();
    }
}
