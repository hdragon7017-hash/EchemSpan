use serde_json::{json, Map, Value};
use std::path::Path;

pub(super) const UNRECOGNIZED: &str = "无法识别有效的输入数据";

const ROUTES: [&str; 8] = [
    "tafel",
    "aurbach",
    "long_ce",
    "cycle_profiles",
    "symmetric_cycle",
    "symmetric_rate",
    "full_cycling",
    "full_rate",
];

fn supported(ext: &str, route: &str) -> bool {
    match ext {
        "txt" => route == "tafel",
        "csv" => matches!(route, "tafel" | "long_ce"),
        "xlsx" => route == "long_ce",
        "ndax" => route != "tafel",
        "cex" => !matches!(route, "tafel" | "aurbach"),
        _ => false,
    }
}

fn hints(path: &Path, allowed: &[&str]) -> Vec<String> {
    let name = path.to_string_lossy().to_lowercase();
    let has = |words: &[&str]| words.iter().any(|word| name.contains(word));
    let mut out = Vec::new();
    let mut add = |route: &str| {
        if allowed.contains(&route) && !out.iter().any(|v| v == route) {
            out.push(route.to_string());
        }
    };
    if has(&["tafel", "塔菲尔"]) {
        add("tafel");
    }
    if has(&["aurbach", "奥尔巴赫"]) {
        add("aurbach");
    }
    if has(&["long_ce", "long ce", "库仑效率", "coulombic efficiency"]) {
        add("long_ce");
    }
    if has(&["cycle_profiles", "cycle profile", "充放电曲线", "过电位"]) {
        add("cycle_profiles");
    }
    let tokens: Vec<&str> = name
        .split(|c: char| !c.is_ascii_alphanumeric())
        .filter(|s| !s.is_empty())
        .collect();
    let rate = tokens.contains(&"rate") || name.contains("倍率");
    let cycling = tokens.contains(&"cycling") || tokens.contains(&"cycle") || name.contains("循环");
    if tokens.contains(&"symmetric") || tokens.contains(&"symmetrical") || name.contains("对称电池")
    {
        if rate {
            add("symmetric_rate");
        }
        if cycling {
            add("symmetric_cycle");
        }
        if !rate && !cycling {
            add("symmetric_cycle");
            add("symmetric_rate");
        }
    }
    if has(&[
        "full_cell",
        "full cell",
        "full-cell",
        "full_rate",
        "full_cycling",
        "全电池",
    ]) {
        if rate {
            add("full_rate");
        }
        if cycling {
            add("full_cycling");
        }
        if !rate && !cycling {
            add("full_cycling");
            add("full_rate");
        }
    }
    out
}

// Require multiple measured cycles and ignore small instrument variation.
fn symmetric_current_route(currents: &[f64]) -> Option<&'static str> {
    if currents.len() < 2 || currents.iter().any(|v| !v.is_finite() || *v == 0.0) {
        return None;
    }
    let low = currents
        .iter()
        .map(|x| x.abs())
        .fold(f64::INFINITY, f64::min);
    let high = currents.iter().map(|x| x.abs()).fold(0.0, f64::max);
    Some(if high - low > 0.1 * high {
        "symmetric_rate"
    } else {
        "symmetric_cycle"
    })
}

// Without a name hint, a bipolar trace alone also fits some half cells.
// Require a timed, balanced current-reversal program with no voltage cutoff,
// then still check the actual plateaus and complete cycles below.
fn timed_reversals(path: &Path) -> Option<bool> {
    let mut archive = zip::ZipArchive::new(std::fs::File::open(path).ok()?).ok()?;
    crate::ndax::validate_entry_count(archive.len()).ok()?;
    let program = crate::analysis::program(&mut archive).ok()?;
    let mut found = false;
    for cycle in program.iter().filter(|s| s.kind == 5 && s.start > 0) {
        let mut active = program
            .iter()
            .filter(|s| s.id >= cycle.start && s.id < cycle.id && matches!(s.kind, 1 | 2));
        let (a, b) = (active.next()?, active.next()?);
        if active.next().is_some()
            || a.kind == b.kind
            || a.voltage.is_some()
            || b.voltage.is_some()
            || a.duration? <= 0.
            || a.duration? != b.duration?
            || a.current?.abs() != b.current?.abs()
        {
            return Some(false);
        }
        found = true;
    }
    Some(found)
}

fn applicable(route: &str, options: &Value) -> Value {
    let keys: &[&str] = match route {
        "tafel" => &["area", "auto", "bounds"],
        "aurbach" => &["area"],
        "long_ce" => &["activation", "diameter"],
        "cycle_profiles" => &["activation", "diameter", "cycles", "from", "to"],
        "full_cycling" | "full_rate" => &["mass", "loading", "formation", "cycles"],
        _ => &[],
    };
    let mut result = Map::new();
    for key in keys {
        if let Some(v) = options.get(*key).filter(|v| !v.is_null()) {
            result.insert((*key).into(), v.clone());
        }
    }
    Value::Object(result)
}

fn missing(route: &str, ext: &str, options: &Value) -> Vec<&'static str> {
    let mut required = Vec::new();
    if route == "tafel" && options.get("area").is_none() {
        required.push("area");
    }
    if route == "tafel" && options["auto"] == false && options.get("bounds").is_none() {
        required.push("bounds");
    }
    if route == "cycle_profiles" && options.get("diameter").is_none() {
        required.push("diameter");
    }
    if route == "long_ce" && matches!(ext, "csv" | "xlsx") && options.get("activation").is_none() {
        required.push("activation");
    }
    required
}

// CHI text headers are free-form. Only accept an explicitly named electrode
// area with cm² units before the data table, never a filename or a default.
fn chi_area(header: &str) -> Result<Option<f64>, ()> {
    let mut values = Vec::new();
    for line in header.lines() {
        let line = line.trim().trim_start_matches('\u{feff}');
        if has_chi_columns(line) {
            break;
        }
        let Some((key, value)) = line
            .split_once('=')
            .or_else(|| line.split_once(':'))
            .or_else(|| line.split_once(','))
        else {
            continue;
        };
        let key = key
            .trim()
            .trim_matches('"')
            .to_lowercase()
            .replace('²', "2")
            .replace('^', "");
        let value = value.trim().trim_matches('"').trim().to_lowercase();
        let key = key.replace(' ', "");
        let (label, key_unit) = if key.ends_with("(cm2)") {
            (&key[..key.len() - 5], true)
        } else if key.ends_with("/cm2") {
            (&key[..key.len() - 4], true)
        } else {
            (key.as_str(), false)
        };
        if !matches!(label, "area" | "electrodearea" | "电极面积") {
            continue;
        }
        // Strip only the unit. Joining digits or removing exponents could
        // turn malformed input (e.g. "1 2" or "1^2") into a different area.
        let value = if let Some(number) = ["cm2", "cm²", "cm^2"]
            .iter()
            .find_map(|unit| value.strip_suffix(*unit))
        {
            number.trim_end()
        } else if key_unit {
            value.as_str()
        } else {
            continue;
        };
        if let Ok(v) = value.parse::<f64>() {
            if v.is_finite() && v > 0.0 {
                values.push(v);
            } else {
                return Err(());
            }
        } else {
            return Err(());
        }
    }
    let Some(first) = values.first().copied() else {
        return Ok(None);
    };
    if values.iter().all(|v| *v == first) {
        Ok(Some(first))
    } else {
        Err(())
    }
}

fn text_header(path: &Path) -> Result<String, ()> {
    use std::io::Read;
    let mut header = Vec::new();
    std::fs::File::open(path)
        .map_err(|_| ())?
        .take(128 * 1024)
        .read_to_end(&mut header)
        .map_err(|_| ())?;
    if let Ok(text) = std::str::from_utf8(&header) {
        return Ok(text.to_owned());
    }
    let (text, _, bad) = encoding_rs::GB18030.decode(&header);
    if bad {
        return Err(());
    }
    Ok(text.into_owned())
}

fn has_chi_columns(header: &str) -> bool {
    header.lines().any(|line| {
        let values: Vec<String> = if line.contains(',') {
            line.split(',').collect::<Vec<_>>()
        } else if line.contains('\t') {
            line.split('\t').collect::<Vec<_>>()
        } else {
            line.split_whitespace().collect::<Vec<_>>()
        }
        .into_iter()
        .map(|v| {
            v.to_lowercase()
                .chars()
                .filter(|c| c.is_ascii_alphanumeric())
                .collect()
        })
        .collect();
        values.iter().any(|s| {
            matches!(
                s.as_str(),
                "potential" | "potentialv" | "potentialmv" | "e" | "ev" | "emv"
            )
        }) && values.iter().any(|s| {
            matches!(
                s.as_str(),
                "current" | "currenta" | "currentma" | "i" | "ia" | "ima"
            )
        })
    })
}

// Folder discovery may encounter notes or unrelated exports. Check only
// a bounded header before invoking the full parser for text candidates.
pub(super) fn possible_table(path: &Path) -> bool {
    let ext = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or_default();
    if !ext.eq_ignore_ascii_case("txt") && !ext.eq_ignore_ascii_case("csv") {
        return true;
    }
    let Ok(header) = text_header(path) else {
        return true;
    };
    if ext.eq_ignore_ascii_case("csv") {
        let lower = header.to_ascii_lowercase();
        if lower.contains("cycle") || lower.contains("循环") || lower.contains('\0') {
            return true;
        }
    }
    has_chi_columns(&header)
}

fn file_area(path: &Path) -> Result<Option<f64>, ()> {
    chi_area(&text_header(path)?)
}

// Match the established full-cell parser's instrument-specific mass fields.
fn file_mass(path: &Path, ext: &str) -> Option<f64> {
    use std::io::Read;
    let mass = if ext == "cex" {
        let mut header = [0u8; 32];
        std::fs::File::open(path)
            .ok()?
            .read_exact(&mut header)
            .ok()?;
        f32::from_le_bytes(header[28..32].try_into().ok()?) as f64 * 1000.0
    } else {
        let mut zip = zip::ZipArchive::new(std::fs::File::open(path).ok()?).ok()?;
        crate::ndax::validate_entry_count(zip.len()).ok()?;
        let raw = crate::analysis::read_entry(&mut zip, "Step.xml").ok()?;
        let text = if raw.starts_with(&[0xff, 0xfe]) || raw.starts_with(&[0xfe, 0xff]) {
            let enc = if raw[0] == 0xff {
                encoding_rs::UTF_16LE
            } else {
                encoding_rs::UTF_16BE
            };
            let (text, bad) = enc.decode_with_bom_removal(&raw);
            if bad {
                return None;
            }
            text.into_owned()
        } else if let Ok(text) = std::str::from_utf8(&raw) {
            text.trim_start_matches('\u{feff}').to_owned()
        } else {
            let (text, _, bad) = encoding_rs::GB18030.decode(&raw);
            if bad {
                return None;
            }
            text.into_owned()
        };
        let xml = roxmltree::Document::parse(&text).ok()?;
        xml.descendants()
            .find(|n| n.has_tag_name("Head_Info"))?
            .children()
            .find(|n| n.has_tag_name("SCQ"))?
            .attribute("Value")?
            .parse::<f64>()
            .ok()?
            / 1000.0
    };
    (mass.is_finite() && mass > 0.0).then_some(mass)
}

fn response(
    route: Option<&str>,
    candidates: &[String],
    required: &[&str],
    options: Value,
    message: &str,
) -> Value {
    json!({"status":if required.is_empty() && route.is_some() {"ready"} else {"needs_input"},"route":route,"candidates":candidates,"required":required,"message":message,"options":options})
}

/// Examine one already-authorized source. Results contain no source rows or plots.
pub fn examine(
    path: &Path,
    method: Option<&str>,
    options: &Value,
    presets: &Value,
    inspect: bool,
) -> Result<Value, String> {
    let ext = path
        .extension()
        .and_then(|x| x.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if !path.is_file() {
        return Err("无法读取普通输入文件".into());
    }
    if !matches!(ext.as_str(), "txt" | "csv" | "xlsx" | "ndax" | "cex") {
        return Err("不支持的输入格式".into());
    }
    if let Some(route) = method {
        if !ROUTES.contains(&route) || !supported(&ext, route) {
            return Err("此分析类型不支持该文件格式".into());
        }
    }
    let (mut output, revision) = crate::source::analyze(path, || {
        let mut allowed: Vec<&str> = ROUTES
            .iter()
            .copied()
            .filter(|r| supported(&ext, r))
            .collect();
        let mut negative = false;
        let mut positive = false;
        match ext.as_str() {
            "ndax" => {
                let (points, programs) =
                    crate::ndax::decode(path).map_err(|_| "无效的 NDAX 文件")?;
                if points.is_empty() || programs.is_empty() {
                    return Err("无效的 NDAX 文件".into());
                }
                // Half-cell analysis accepts only charge, discharge and rest
                // among the recorded steps. Do not infer cell identity from them.
                let mut half_supported = true;
                for point in &points {
                    negative |= point.fields[1] < 0.;
                    positive |= point.fields[1] > 0.;
                    let index = point.step.checked_sub(1).ok_or("无效的工步编号")? as usize;
                    let program = programs.get(index).ok_or("无效的工步编号")?;
                    if !matches!(program.status, 1 | 2 | 4) {
                        half_supported = false;
                    }
                }
                if method.is_none() && !half_supported {
                    allowed.retain(|r| !matches!(*r, "aurbach" | "long_ce" | "cycle_profiles"));
                }
            }
            "cex" => {
                let steps = crate::cex::decode(path).map_err(|_| "无效的 CEX 文件")?;
                for v in steps.iter().flat_map(|s| &s.voltage_v) {
                    negative |= *v < 0.;
                    positive |= *v > 0.;
                }
                if steps.is_empty() {
                    return Err("无效的 CEX 文件".into());
                }
            }
            _ => {
                let summary =
                    matches!(ext.as_str(), "csv" | "xlsx") && crate::summary::recognizes(path);
                let tafel = matches!(ext.as_str(), "txt" | "csv")
                    && crate::workspaces::analyze(
                        "tafel_preview",
                        path,
                        &json!({"area": 1.0}),
                        true,
                    )
                    .is_ok();
                if matches!(ext.as_str(), "txt" | "csv")
                    && !tafel
                    && !summary
                    && text_header(path).ok().is_some_and(|s| has_chi_columns(&s))
                {
                    return Err(
                        "电位电流数据无效或单位不符 / Invalid potential or current data or units"
                            .into(),
                    );
                }
                allowed.retain(|r| (*r == "long_ce" && summary) || (*r == "tafel" && tafel));
                if allowed.is_empty() {
                    return Err(UNRECOGNIZED.into());
                }
            }
        }
        if let Some(route) = method {
            if !allowed.contains(&route) {
                return Err("文件内容与指定分析类型不符".into());
            }
        }
        let candidates = if let Some(route) = method {
            vec![route.to_string()]
        } else {
            let mut h = hints(path, &allowed);
            // Folder names suggest intent. Do not silently use them when
            // the instrument data are inconsistent or cannot distinguish modes.
            if matches!(ext.as_str(), "ndax" | "cex") {
                let ace = allowed.contains(&"aurbach")
                    && crate::workspaces::analyze("aurbach", path, &json!({}), true).is_ok();
                if !ace
                    && h.is_empty()
                    && negative
                    && positive
                    && ext == "ndax"
                    && timed_reversals(path) == Some(true)
                {
                    h = vec!["symmetric_cycle".into(), "symmetric_rate".into()];
                }
                if ace {
                    if !h.iter().any(|r| r == "aurbach") {
                        h.push("aurbach".into());
                    }
                } else if h.iter().any(|r| r == "aurbach") {
                    h.clear();
                } else if h.iter().any(|r| r.starts_with("full_")) && (negative || !positive) {
                    h.clear();
                } else if h
                    .iter()
                    .any(|r| matches!(r.as_str(), "long_ce" | "cycle_profiles"))
                    && !(negative && positive)
                {
                    h.clear();
                } else if !h.is_empty() && h.iter().all(|r| r.starts_with("symmetric_")) {
                    let trace = if ext == "cex" {
                        crate::cex_symmetric::analyze(path)
                    } else {
                        crate::analysis::analyze_workspace(path)
                    };
                    let observed = trace.ok().and_then(|t| {
                        if !t.cycles.iter().all(|c| c.first * c.reverse < 0.) {
                            return None;
                        }
                        let currents: Option<Vec<f64>> =
                            t.cycles.iter().map(|c| c.current).collect();
                        currents.as_deref().and_then(symmetric_current_route)
                    });
                    h = match observed {
                        Some(r) if h.iter().any(|name| name == r) => vec![r.into()],
                        _ => Vec::new(),
                    };
                }
            }
            if h.is_empty() {
                allowed.iter().map(|s| s.to_string()).collect()
            } else {
                h
            }
        };
        if candidates.len() != 1 {
            return Ok(response(
                None,
                &candidates,
                &["method"],
                json!({}),
                "无法唯一确定分析类型，请选择方法",
            ));
        }
        let route = candidates[0].as_str();
        // Explicit request options override verified file metadata, which in
        // turn override persistent presets. Keep the resolved values with the
        // request so the renderer reproduces the same analysis.
        let mut opts = applicable(route, presets);
        let explicit = applicable(route, options);
        if route == "tafel" && explicit.get("area").is_none() {
            match file_area(path) {
                Ok(Some(area)) => opts["area"] = json!(area),
                Err(()) => {
                    return Ok(response(
                        Some(route),
                        &candidates,
                        &["area"],
                        explicit,
                        "文件中的电极面积有歧义，请确认面积及单位",
                    ))
                }
                Ok(None) => {}
            }
        }
        if matches!(route, "full_cycling" | "full_rate") && explicit.get("mass").is_none() {
            if let Some(mass) = file_mass(path, &ext) {
                opts["mass"] = json!(mass);
            }
        }
        for (key, value) in explicit.as_object().ok_or("Invalid options")? {
            opts[key] = value.clone();
        }
        if explicit["auto"] == true && explicit.get("bounds").is_none() {
            opts.as_object_mut().unwrap().remove("bounds");
        } else if opts.get("bounds").is_some() {
            opts["auto"] = false.into();
        }
        // Existing analyzers infer these counts from recorded program steps.
        // Let that inference run before a saved preset can override it.
        let inferred_key = if matches!(route, "full_cycling" | "full_rate") {
            Some("formation")
        } else if matches!(route, "long_ce" | "cycle_profiles")
            && matches!(ext.as_str(), "ndax" | "cex")
        {
            Some("activation")
        } else {
            None
        };
        if let Some(key) =
            inferred_key.filter(|key| explicit.get(*key).is_none() && opts.get(*key).is_some())
        {
            let mut probe = opts.clone();
            probe.as_object_mut().unwrap().remove(key);
            if let Ok(result) = crate::workspaces::analyze(route, path, &probe, true) {
                if let Some(value) = result["params"].get(key).filter(|v| v.as_u64().is_some()) {
                    opts[key] = value.clone();
                }
            }
        }
        let required = missing(route, &ext, &opts);
        if !required.is_empty() {
            return Ok(response(
                Some(route),
                &candidates,
                &required,
                opts,
                "请提供分析所需参数",
            ));
        }
        if inspect && !matches!(route, "full_cycling" | "full_rate") {
            return Ok(response(
                Some(route),
                &candidates,
                &[],
                opts,
                "已确定分析类型和所需参数",
            ));
        }
        match crate::workspaces::analyze(route, path, &opts, true) {
            Ok(result) => {
                let mut out = response(Some(route), &candidates, &[], opts, "分析完成");
                let mut params = Map::new();
                if let Some(values) = result.get("params") {
                    for key in ["mass", "activation", "formation", "bounds"] {
                        if let Some(value) = values.get(key).filter(|v| !v.is_null()) {
                            params.insert(key.into(), value.clone());
                        }
                    }
                    if matches!(route, "full_cycling" | "full_rate" | "cycle_profiles")
                        && explicit.get("cycles").is_some()
                    {
                        for key in ["cycles", "omitted", "profileRanges"] {
                            if let Some(value) = values.get(key) {
                                params.insert(key.into(), value.clone());
                            }
                        }
                    }
                }
                out["params"] = Value::Object(params);
                if !inspect {
                    out["metrics"] = result.get("metrics").cloned().unwrap_or(Value::Null);
                }
                Ok(out)
            }
            Err(e) => {
                let lower = e.to_lowercase();
                let key = if lower.contains("enter the active material mass") {
                    Some("mass")
                } else if lower.contains("confirm formation") {
                    Some("formation")
                } else if lower.contains("activation count") || lower.contains("确认活化圈数")
                {
                    Some("activation")
                } else if route == "tafel"
                    && (lower.contains("automatic ranges") || lower.contains("unstable fit"))
                {
                    Some("bounds")
                } else {
                    None
                };
                if let Some(key) = key {
                    Ok(response(
                        Some(route),
                        &candidates,
                        &[key],
                        opts,
                        "请确认分析参数后重试",
                    ))
                } else {
                    Err("文件无法按所选方法分析，请核对数据和参数".into())
                }
            }
        }
    })?;
    if !inspect {
        output["revision"] = json!(revision);
    }
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn area_requires_unambiguous_electrode_units_before_data() {
        assert_eq!(
            chi_area("Area (cm²) = 1.13\nPotential/V,Current/A\n0,1"),
            Ok(Some(1.13))
        );
        assert_eq!(
            chi_area("Electrode Area: 2.5 cm^2\nPotential/V,Current/A"),
            Ok(Some(2.5))
        );
        assert_eq!(
            chi_area("电极面积/cm2, 0.25\nPotential/V,Current/A"),
            Ok(Some(0.25))
        );
        assert_eq!(chi_area("Area = 1.13\nPotential/V,Current/A"), Ok(None));
        assert_eq!(
            chi_area("Surface area (cm2) = 4\nPotential/V,Current/A"),
            Ok(None)
        );
        assert_eq!(chi_area("Potential/V,Current/A\nArea (cm2)=2"), Ok(None));
        assert_eq!(
            chi_area("Area (cm2)=2\nArea (cm2)=3\nPotential/V,Current/A"),
            Err(())
        );
        assert_eq!(chi_area("Area (cm2)=0\nPotential/V,Current/A"), Err(()));
        assert_eq!(chi_area("Area = 1.13e-1 cm²"), Ok(Some(0.113)));
        for invalid in ["1 2", "1^2", "1²", "1 2 cm^2"] {
            assert_eq!(chi_area(&format!("Area (cm2)={invalid}")), Err(()));
        }
    }
    #[test]
    fn tafel_metadata_precedence_and_conflicts() {
        let temp = crate::privacy::temporary().unwrap();
        let file = temp.0.join("sample.txt");
        let source = include_str!("../../samples/synthetic_chi_case1.txt");
        std::fs::write(&file, format!("Electrode area (cm2) = 2.5\n{source}")).unwrap();
        let call = |options: Value, presets: Value| {
            examine(&file, None, &options, &presets, true).unwrap()
        };
        assert_eq!(call(json!({}), json!({"area":1.0}))["options"]["area"], 2.5);
        assert_eq!(
            call(json!({"area":3.0}), json!({"area":1.0}))["options"]["area"],
            3.0
        );
        std::fs::write(
            &file,
            format!("Area (cm2) = 2.5\nArea (cm2) = 3.0\n{source}"),
        )
        .unwrap();
        assert_eq!(
            call(json!({}), json!({"area":1.0}))["required"],
            json!(["area"])
        );
        assert_eq!(call(json!({"area":4.0}), json!({}))["options"]["area"], 4.0);
        std::fs::write(&file, source).unwrap();
        assert_eq!(call(json!({}), json!({}))["required"], json!(["area"]));
        assert_eq!(call(json!({}), json!({"area":1.0}))["options"]["area"], 1.0);
    }
    #[test]
    fn full_cell_mass_uses_instrument_metadata() {
        use std::io::Write;
        let temp = crate::privacy::temporary().unwrap();
        let ndax = temp.0.join("sample.ndax");
        let mut z = zip::ZipWriter::new(std::fs::File::create(&ndax).unwrap());
        z.start_file("Step.xml", zip::write::SimpleFileOptions::default())
            .unwrap();
        z.write_all(b"<Root><Head_Info><SCQ Value='2500'/></Head_Info><Step_Info/></Root>")
            .unwrap();
        z.finish().unwrap();
        assert_eq!(file_mass(&ndax, "ndax"), Some(2.5));
        let cex = temp.0.join("sample.cex");
        let mut bytes = [0u8; 32];
        bytes[28..32].copy_from_slice(&0.0025_f32.to_le_bytes());
        std::fs::write(&cex, bytes).unwrap();
        assert!((file_mass(&cex, "cex").unwrap() - 2.5).abs() < 1e-6);
    }
    #[test]
    fn routes_respect_format_and_ambiguous_names() {
        assert!(!supported("cex", "aurbach"));
        let allowed = ["symmetric_cycle", "symmetric_rate", "full_rate"];
        assert_eq!(
            hints(Path::new("symmetric.ndax"), &allowed),
            vec!["symmetric_cycle", "symmetric_rate"]
        );
        assert_eq!(
            hints(Path::new("symmetric_rate.ndax"), &allowed),
            vec!["symmetric_rate"]
        );
        assert!(hints(Path::new("unknown.ndax"), &allowed).is_empty());
        assert!(hints(Path::new("asymmetric-cycle.ndax"), &allowed).is_empty());
    }
    #[test]
    fn required_inputs_and_options_are_route_specific() {
        let opts = applicable("tafel", &json!({"auto":false,"mass":3,"loading":2}));
        assert_eq!(missing("tafel", "txt", &opts), vec!["area", "bounds"]);
        assert!(opts.get("mass").is_none());
        assert_eq!(
            missing("cycle_profiles", "cex", &json!({})),
            vec!["diameter"]
        );
        assert_eq!(missing("long_ce", "xlsx", &json!({})), vec!["activation"]);
        assert!(missing("full_rate", "ndax", &json!({"loading":2})).is_empty());
        assert_eq!(applicable("full_rate", &json!({"loading":2}))["loading"], 2);
        assert_eq!(applicable("aurbach", &json!({"area":1}))["area"], 1);
        assert_eq!(
            applicable("long_ce", &json!({"diameter":12}))["diameter"],
            12
        );
        assert!(missing("long_ce", "ndax", &json!({})).is_empty());
    }
    #[test]
    fn current_levels_and_word_boundaries() {
        assert_eq!(
            symmetric_current_route(&[1.0, 1.02]),
            Some("symmetric_cycle")
        );
        assert_eq!(symmetric_current_route(&[1.0, 2.0]), Some("symmetric_rate"));
        assert_eq!(symmetric_current_route(&[1.0]), None);
        assert_eq!(symmetric_current_route(&[1.0, 0.0]), None);
        let allowed = ["symmetric_cycle", "symmetric_rate"];
        assert_eq!(
            hints(Path::new("generated/symmetric.ndax"), &allowed).len(),
            2
        );
    }
    #[test]
    fn xlsx_summary_inspect_and_analyze() {
        use std::io::Write;
        use zip::write::SimpleFileOptions;
        let temp = crate::privacy::temporary().unwrap();
        let path = temp.0.join("summary.xlsx");
        let mut zip = zip::ZipWriter::new(std::fs::File::create(&path).unwrap());
        for (name, xml) in [
            (
                "xl/workbook.xml",
                r#"<workbook xmlns:r="urn:r"><sheets><sheet name="Summary" r:id="rId1"/></sheets></workbook>"#,
            ),
            (
                "xl/_rels/workbook.xml.rels",
                r#"<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>"#,
            ),
            (
                "xl/worksheets/sheet1.xml",
                r#"<worksheet><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Cycle</t></is></c><c r="B1" t="inlineStr"><is><t>CE%</t></is></c></row><row r="2"><c r="A2"><v>1</v></c><c r="B2"><v>98</v></c></row><row r="3"><c r="A3"><v>2</v></c><c r="B3"><v>99</v></c></row></sheetData></worksheet>"#,
            ),
        ] {
            zip.start_file(name, SimpleFileOptions::default()).unwrap();
            zip.write_all(xml.as_bytes()).unwrap();
        }
        zip.finish().unwrap();
        let inspect = examine(&path, None, &json!({}), &json!({}), true).unwrap();
        assert_eq!(inspect["required"], json!(["activation"]));
        let analyzed = examine(&path, None, &json!({"activation":0}), &json!({}), false).unwrap();
        assert_eq!(analyzed["status"], "ready");
        assert_eq!(analyzed["params"]["activation"], 0);
        assert!(analyzed["revision"]
            .as_str()
            .unwrap()
            .starts_with("sha256:"));
    }
    #[test]
    fn malformed_or_ambiguous_input_does_not_return_metrics() {
        let temp = crate::privacy::temporary().unwrap();
        let bad = temp.0.join("bad.csv");
        std::fs::write(&bad, b"not electrochemistry").unwrap();
        assert_eq!(
            examine(&bad, None, &json!({}), &json!({}), true).unwrap_err(),
            UNRECOGNIZED
        );
        std::fs::write(&bad, b"Potential/mV,Current/A\n0.5,0.1\n").unwrap();
        let wrong_units = examine(&bad, None, &json!({}), &json!({}), true).unwrap_err();
        assert_ne!(wrong_units, UNRECOGNIZED);
        assert!(wrong_units.contains("单位不符"));
        std::fs::write(&bad, b"E(V),I(A)\nno,data\n").unwrap();
        assert_ne!(
            examine(&bad, None, &json!({}), &json!({}), true).unwrap_err(),
            UNRECOGNIZED
        );
        let a = response(
            None,
            &["symmetric_cycle".into(), "symmetric_rate".into()],
            &["method"],
            json!({}),
            "select",
        );
        assert_eq!(a["status"], "needs_input");
        assert!(a.get("metrics").is_none());
    }
}
