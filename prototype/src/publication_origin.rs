//! Export all configured workspace scenes and their source audit tables.
use serde_json::{json, Value};
use std::{fs, path::Path};

fn tables(sample: &Value) -> Result<Vec<Value>, String> {
    let mut out = sample["data"]["tables"]
        .as_array()
        .cloned()
        .unwrap_or_default();
    if let Some(extra) = sample.get("audit") {
        for table in extra.as_array().ok_or("Invalid audit tables")? {
            let title = table["title"].as_str().ok_or("Missing audit title")?;
            if let Some(old) = out.iter_mut().find(|t| t["title"] == title) {
                *old = table.clone();
            } else {
                out.push(table.clone());
            }
        }
    }
    if let Some(metrics) = sample["data"]["metrics"].as_array() {
        out.push(json!({"title":"Metrics","headers":["Metric","Value","Unit"],"rows":metrics}));
    }
    // A supplied audit owns the raw columns. Otherwise retain source curves
    // alongside the possibly clipped or restyled graph data.
    if !sample["audit"].as_array().is_some_and(|a| !a.is_empty()) {
        if let Some(plots) = sample["data"]["plots"].as_array() {
            for (i, plot) in plots.iter().enumerate() {
                for (j, line) in plot["series"]
                    .as_array()
                    .ok_or("Invalid source plot")?
                    .iter()
                    .enumerate()
                {
                    let x = line["x"].as_array().ok_or("Missing source X")?;
                    let y = line["y"].as_array().ok_or("Missing source Y")?;
                    if x.len() != y.len() {
                        return Err("Invalid source series length".into());
                    }
                    let rows: Vec<_> = x.iter().zip(y).map(|(a, b)| json!([a, b])).collect();
                    out.push(json!({"title":format!("Source plot {} series {}",i+1,j+1),"headers":[plot["xlabel"],plot["ylabel"]],"rows":rows}));
                }
            }
        }
    }
    let mut rows = Vec::new();
    for key in [
        "name",
        "color",
        "onset",
        "cutoff",
        "best",
        "condition",
        "reason",
        "options",
        "metadata",
    ] {
        if let Some(v) = sample.get(key) {
            rows.push(json!([
                key,
                v.as_str()
                    .map(str::to_owned)
                    .unwrap_or_else(|| v.to_string())
            ]));
        }
    }
    if let Some(v) = sample["data"].get("params") {
        rows.push(json!(["params", v.to_string()]));
    }
    out.push(json!({"title":"Sample information","headers":["Field","Value"],"rows":rows}));
    for table in &out {
        let title = table["title"].as_str().ok_or("Missing table title")?;
        let headers = table["headers"]
            .as_array()
            .filter(|h| !h.is_empty() && h.len() <= 1024)
            .ok_or("Invalid table headers")?;
        if title.len() > 4096 || headers.iter().any(|h| !h.is_string()) {
            return Err("Invalid table title or header".into());
        }
        if let Some(units) = table.get("units") {
            let units = units
                .as_array()
                .filter(|u| u.len() == headers.len())
                .ok_or("Invalid table units")?;
            if units.iter().any(|u| !u.is_string()) {
                return Err("Invalid table units".into());
            }
        }
        for row in table["rows"].as_array().ok_or("Invalid table rows")? {
            let row = row
                .as_array()
                .filter(|r| r.len() == headers.len())
                .ok_or("Invalid table row")?;
            if row
                .iter()
                .any(|v| !(v.is_null() || v.is_number() || v.is_string() || v.is_boolean()))
            {
                return Err("Invalid table cell".into());
            }
        }
    }
    Ok(out)
}

// PowerShell ConvertFrom-Json may round numeric values. Stage every numeric
// cell as an IEEE-754 double; JSON carries only text, nulls and table metadata.
fn stage_table(
    table: &mut Value,
    folder: &Path,
    index: usize,
) -> Result<Vec<&'static str>, String> {
    let cols = table["headers"]
        .as_array()
        .ok_or("Invalid table headers")?
        .len();
    let rows = table["rows"].as_array_mut().ok_or("Invalid table rows")?;
    let mut kinds = Vec::with_capacity(cols);
    for col in 0..cols {
        let mut bytes = Vec::with_capacity(rows.len().saturating_mul(8));
        let (mut numeric, mut text) = (false, false);
        for row in rows.iter_mut() {
            let cell = &mut row[col];
            let value = if cell.is_number() {
                numeric = true;
                let value = cell.as_f64().ok_or("Invalid numeric cell")?;
                *cell = Value::Null;
                value
            } else {
                if !cell.is_null() {
                    text = true;
                }
                f64::NAN
            };
            bytes.extend_from_slice(&value.to_le_bytes());
        }
        let kind = if text {
            if numeric {
                "mixed"
            } else {
                "text"
            }
        } else {
            "numeric"
        };
        if kind != "text" {
            fs::write(folder.join(format!("audit{index}_{col}.bin")), bytes)
                .map_err(|e| e.to_string())?;
        }
        kinds.push(kind);
    }
    Ok(kinds)
}

// Only numeric stage coordinates and literal display text cross into Origin.
fn full_annotations(value: Option<&Value>) -> Result<Value, String> {
    let Some(v) = value else {
        return Ok(Value::Null);
    };
    let name = v["name"]
        .as_str()
        .filter(|s| s.len() <= 4096 && !s.chars().any(char::is_control))
        .ok_or("Invalid sample caption")?;
    let condition = v["condition"]
        .as_str()
        .filter(|s| s.len() <= 4096 && s.chars().all(|c| c == '\n' || !c.is_control()))
        .ok_or("Invalid experimental conditions")?;
    let rows = v["markers"]
        .as_array()
        .filter(|m| m.len() <= 512)
        .ok_or("Invalid rate markers")?;
    let mut markers = Vec::with_capacity(rows.len());
    for row in rows {
        let x = row["x"]
            .as_f64()
            .filter(|v| v.is_finite())
            .ok_or("Invalid stage cycle")?;
        let y = row["y"]
            .as_f64()
            .filter(|v| v.is_finite())
            .ok_or("Invalid stage ordinate")?;
        let current = row["text"]
            .as_str()
            .and_then(|s| s.parse::<f64>().ok())
            .filter(|v| v.is_finite() && *v > 0.)
            .ok_or("Invalid stage current")?;
        markers.push(json!({"x":x,"y":y,"current":current}));
    }
    Ok(json!({"name":name,"condition":condition,"markers":markers}))
}

pub(crate) fn prepare_plot(scene: &mut Value, dir: &Path, i: usize) -> Result<Value, String> {
    // Preserve only the bounded publication-specific layout metadata.
    // The generic scene preparer intentionally strips unknown properties.
    let route = scene["route"].as_str().unwrap_or("");
    let symmetric = matches!(route, "symmetric_cycle" | "symmetric_rate");
    let plot_index = scene["plotIndex"].as_u64().unwrap_or(0);
    let page_name = match route {
        "aurbach" => "Aurbach CE",
        "long_ce" if scene["title"] == "Full range" => "Long-cycle CE - all cycles",
        "long_ce" => "Long-cycle CE - comparison",
        "cycle_profiles" if plot_index == 0 => "Voltage-capacity profiles",
        "cycle_profiles" => "Half-cell overpotential",
        "symmetric_cycle" | "symmetric_rate" if plot_index == 0 => "Symmetric cell voltage",
        "symmetric_cycle" | "symmetric_rate" => "Symmetric cell polarization",
        "full_cycling" if plot_index == 0 => "Full cell cycling",
        "full_cycling" => "Full cell voltage profiles",
        "full_rate" if plot_index == 0 => "Full cell rate performance",
        "full_rate" => "Full cell voltage profiles",
        _ => "EchemSpan plot",
    };
    let page_name = format!("{} {}", page_name, i + 1);
    let annotations = match scene.get("aurbachAnnotations") {
        None | Some(Value::Null) => None,
        Some(v) => {
            let values = v
                .as_array()
                .filter(|v| v.len() == 3)
                .ok_or("Invalid Aurbach annotations")?;
            if scene["route"] != "aurbach"
                || values
                    .iter()
                    .any(|v| !v.as_f64().is_some_and(f64::is_finite))
            {
                return Err("Invalid Aurbach annotations".into());
            }
            Some(v.clone())
        }
    };
    let full = matches!(route, "full_cycling" | "full_rate") && plot_index <= 1;
    let rate = route == "full_rate";
    let annotations_full = if full {
        full_annotations(scene.get("fullCell").filter(|v| !v.is_null()))?
    } else {
        Value::Null
    };
    let tafel = route == "tafel";
    let wide = symmetric || route == "long_ce" || (route == "full_cycling" && plot_index == 0);
    let mut request = crate::origin::prepare(scene, dir)?;
    if full {
        let template: &[u8] = if plot_index == 0 {
            include_bytes!("../../templates/LongCycleCE.otpu")
        } else {
            include_bytes!("../../templates/CycleProfiles.otpu")
        };
        fs::write(dir.join("Graph.otpu"), template).map_err(|e| e.to_string())?;
        request["template"] = json!(true);
        request["fullCell"] =
            json!({"rate":rate,"profile":plot_index==1,"details":annotations_full});
    }
    request["wide"] = json!(wide);
    request["tafel"] = json!(tafel);
    request["pageName"] = json!(page_name);
    request["symmetricLayout"] = json!(symmetric);
    if let Some(v) = annotations {
        request["aurbachAnnotations"] = v;
    }
    request["dir"] = json!(dir);
    Ok(request)
}

fn prepare(mut input: Value, folder: &Path) -> Result<Value, String> {
    let classic_layout = match input.get("classicLayout") {
        None | Some(Value::Null) => false,
        Some(v) => v.as_bool().ok_or("Invalid classic layout")?,
    };
    let samples = input["samples"]
        .as_array()
        .filter(|s| !s.is_empty() && s.len() <= 4096)
        .ok_or("Invalid samples")?;
    let mut audit = Vec::new();
    for (i, sample) in samples.iter().enumerate() {
        let name = sample["name"]
            .as_str()
            .filter(|s| !s.trim().is_empty())
            .ok_or("Missing sample name")?;
        for mut table in tables(sample)? {
            let kinds = stage_table(&mut table, folder, audit.len())?;
            audit.push(json!({"sample":i,"name":name,"table":table,"kinds":kinds}));
        }
    }
    if audit.len() > 8192 {
        return Err("Too many audit tables".into());
    }
    let scenes = input["plots"]
        .as_array_mut()
        .filter(|s| !s.is_empty() && s.len() <= 128)
        .ok_or("Invalid plots")?;
    let mut prepared = Vec::new();
    for (i, scene) in scenes.iter_mut().enumerate() {
        let dir = folder.join(format!("plot{i}"));
        fs::create_dir(&dir).map_err(|e| e.to_string())?;
        let request = prepare_plot(scene, &dir, i)?;
        prepared.push(request);
    }
    Ok(
        json!({"target":folder.join("Graph.opju"),"plots":prepared,"audit":audit,"classicLayout":classic_layout}),
    )
}

pub fn export(path: &Path, payload: &[u8]) -> Result<(), String> {
    crate::origin::check_target(path)?;
    let input = serde_json::from_slice(payload).map_err(|e| e.to_string())?;
    let guard = crate::project::temporary()?;
    let request = prepare(input, &guard.0)?;
    crate::origin::render(
        path,
        &guard.0,
        &request,
        include_str!("publication_origin.ps1"),
        2400,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn full_cell_marker_validation() {
        let mut input = json!({"name":"electrode","condition":"Cathode loading 1.31 mg/cm²",
            "markers":[{"x":4,"y":0.17,"text":"0.005"}]});
        let meta = full_annotations(Some(&input)).unwrap();
        assert_eq!(meta["markers"][0]["current"], 0.005);
        for bad in ["-0.5", "Infinity", "NaN", "1 extra"] {
            input["markers"][0]["text"] = json!(bad);
            assert!(full_annotations(Some(&input)).is_err());
        }
        assert!(full_annotations(None).unwrap().is_null());
    }
    #[test]
    fn audit_replaces_matching_tables_and_rejects_bad_rows() {
        let mut sample = json!({"name":"sample","data":{"tables":[{"title":"Cycles","headers":["A"],"rows":[[1]]}]},"audit":[{"title":"Cycles","headers":["B"],"rows":[[null]]}]});
        let result = tables(&sample).unwrap();
        assert_eq!(result[0]["headers"][0], "B");
        sample["audit"][0]["rows"] = json!([[1, 2]]);
        assert!(tables(&sample).is_err());
    }
    #[test]
    fn audit_numeric_cells_are_binary_and_mixed_text_stays_in_json() {
        let guard = crate::project::temporary().unwrap();
        let value = 30.066666666666666_f64;
        let mut table = json!({"headers":["numeric","mixed","text"],
            "rows":[[value,value,"alpha"],[null,"quoted",null]]});
        assert_eq!(
            stage_table(&mut table, &guard.0, 0).unwrap(),
            ["numeric", "mixed", "text"]
        );
        for col in 0..2 {
            let bytes = fs::read(guard.0.join(format!("audit0_{col}.bin"))).unwrap();
            assert_eq!(
                f64::from_le_bytes(bytes[..8].try_into().unwrap()).to_bits(),
                value.to_bits()
            );
            assert!(f64::from_le_bytes(bytes[8..].try_into().unwrap()).is_nan());
        }
        assert_eq!(
            table["rows"],
            json!([[null, null, "alpha"], [null, "quoted", null]])
        );
        assert!(!guard.0.join("audit0_2.bin").exists());
    }
}
