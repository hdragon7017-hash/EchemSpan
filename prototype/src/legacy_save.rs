//! Encode native Tafel snapshots as classic v1 JSON without accessing source paths.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::HashSet;

type Result<T> = std::result::Result<T, String>;
fn bad(s: &str) -> String {
    format!("Cannot save classic project: {s} / 无法保存经典项目")
}
fn number(v: &Value) -> Result<f64> {
    const MAX_EXACT: u64 = 1 << 53;
    if v.as_u64().is_some_and(|n| n > MAX_EXACT)
        || v.as_i64().is_some_and(|n| n.unsigned_abs() > MAX_EXACT)
    {
        return Err(bad("integer cannot be represented exactly"));
    }
    v.as_f64()
        .filter(|n| n.is_finite())
        .ok_or_else(|| bad("invalid finite number"))
}
fn text<'a>(v: &'a Value, max: usize) -> Result<&'a str> {
    v.as_str()
        .filter(|s| s.chars().count() <= max)
        .ok_or_else(|| bad("invalid text"))
}
fn range(v: &Value) -> Result<[f64; 2]> {
    let a = v
        .as_array()
        .filter(|a| a.len() == 2)
        .ok_or_else(|| bad("invalid range"))?;
    let r = [number(&a[0])?, number(&a[1])?];
    if r[0] >= r[1] {
        return Err(bad("invalid range"));
    }
    Ok(r)
}
fn same(a: f64, b: f64) -> bool {
    (a - b).abs() <= (2e-10 * a.abs().max(b.abs())).max(1e-12)
}
fn fit_signature(
    data: &Value,
    x: &[f64],
    current: &[f64],
    area: f64,
    bounds: [f64; 4],
) -> Result<Value> {
    let rows = data["tables"][1]["rows"]
        .as_array()
        .filter(|r| r.len() == 2)
        .ok_or_else(|| bad("fit results missing"))?;
    let metrics = data["metrics"]
        .as_array()
        .filter(|r| r.len() >= 3)
        .ok_or_else(|| bad("fit metrics missing"))?;
    let y: Vec<f64> = current
        .iter()
        .map(|n| (n.abs() * 1000. / area).log10())
        .collect();
    if y.iter().any(|n| !n.is_finite()) {
        return Err(bad("invalid current density"));
    }
    let mut fits = [[0.; 4]; 2];
    let mut result = Vec::new();
    for i in 0..2 {
        let row = rows[i]
            .as_array()
            .filter(|r| r.len() >= 7)
            .ok_or_else(|| bad("invalid fit result"))?;
        if unsafe {
            crate::tafel::es_tafel_fit(
                x.as_ptr(),
                y.as_ptr(),
                x.len(),
                bounds[2 * i],
                bounds[2 * i + 1],
                if i == 0 { -1 } else { 1 },
                fits[i].as_mut_ptr(),
            )
        } != 0
        {
            return Err(bad("fit cannot be reproduced"));
        }
        for j in 0..4 {
            let saved = number(&row[j + 1])?;
            if (j == 3 && saved != fits[i][j]) || (j != 3 && !same(saved, fits[i][j])) {
                return Err(bad("fit result does not match measurements"));
            }
        }
        for j in 0..2 {
            if !same(number(&row[5 + j])?, bounds[2 * i + j]) {
                return Err(bad("fit ranges do not match results"));
            }
        }
        if fits[i][3].fract() != 0.
            || fits[i][3] < 3.
            || fits[i][2] < -1e-8
            || fits[i][2] > 1.0000001
        {
            return Err(bad("invalid fit signature"));
        }
        result.push(json!({"slope":fits[i][0],"intercept":fits[i][1],"r_squared":fits[i][2],"count":fits[i][3] as u64,"potential_low_v":bounds[2*i],"potential_high_v":bounds[2*i+1]}));
    }
    let mut cross = [0.; 3];
    if unsafe {
        crate::tafel::es_tafel_cross(
            fits[0][0],
            fits[0][1],
            fits[1][0],
            fits[1][1],
            cross.as_mut_ptr(),
        )
    } != 0
    {
        return Err(bad("fit intersection cannot be reproduced"));
    }
    for i in 0..3 {
        if !same(number(&metrics[i][1])?, cross[i]) {
            return Err(bad("fit metrics do not match measurements"));
        }
    }
    Ok(
        json!({"equilibrium_potential_v":cross[0],"log_j0":cross[1],"j0_ma_cm2":cross[2],"cathodic":result[0],"anodic":result[1]}),
    )
}
fn sample(sample: &Value) -> Result<(Value, Option<[f64; 2]>)> {
    let path = text(&sample["path"], 32768)?;
    if path.is_empty() {
        return Err(bad("missing source path"));
    }
    let name = text(&sample["name"], 1024)?;
    if name.is_empty() {
        return Err(bad("missing sample name"));
    }
    let opts = &sample["options"];
    let area = if opts.get("area").is_none() {
        1.13
    } else {
        number(&opts["area"])?
    };
    if area <= 0. {
        return Err(bad("invalid area"));
    }
    if let Some(o) = opts.as_object() {
        if o.keys()
            .any(|k| !matches!(k.as_str(), "area" | "auto" | "bounds"))
        {
            return Err(bad("unsupported options"));
        }
    } else if !opts.is_null() {
        return Err(bad("invalid options"));
    }
    let pending = &sample["pending"];
    let (status, error, has_data) = if pending.is_null() {
        ("成功", "", true)
    } else {
        let status = text(&pending["status"], 100)?;
        let error = text(&pending["error"], 10000)?;
        let has = pending["hasData"]
            .as_bool()
            .ok_or_else(|| bad("invalid pending state"))?;
        if !matches!(
            (status, has),
            ("待计算", true) | ("拟合失败", true) | ("导入失败", false)
        ) {
            return Err(bad("inconsistent pending state"));
        }
        (status, error, has)
    };
    let data = &sample["data"];
    if has_data == data.is_null() {
        return Err(bad("pending state does not match data"));
    }
    let bounds_value = if status == "成功" {
        &data["params"]["bounds"]
    } else {
        &opts["bounds"]
    };
    // A pending automatic fit has no selected intervals yet. Classic requires
    // fields for them, so use its default controls and retain native options.
    let fallback = json!([-0.06, -0.03, 0.03, 0.06]);
    let bounds_value = if bounds_value.is_null() && status != "成功" {
        &fallback
    } else {
        bounds_value
    };
    let raw = bounds_value
        .as_array()
        .filter(|a| a.len() == 4)
        .ok_or_else(|| bad("pending or fitted sample has no explicit fit ranges"))?;
    let c = range(&json!([raw[0], raw[1]]))?;
    let a = range(&json!([raw[2], raw[3]]))?;
    if c[0].max(a[0]) <= c[1].min(a[1]) {
        return Err(bad("overlapping fit ranges"));
    }
    let bounds = [c[0], c[1], a[0], a[1]];
    let mut md = serde_json::Map::new();
    for (key, limit) in [
        ("sample_name", 200),
        ("experiment_date", 64),
        ("test_conditions", 2000),
        ("reference_electrode", 300),
        ("notes", 6000),
    ] {
        let v = sample["metadata"].get(key).unwrap_or(&Value::Null);
        let s = if v.is_null() { "" } else { text(v, limit)? };
        md.insert(key.into(), json!(s));
    }
    let mut embedded = Value::Null;
    let mut signature = Value::Null;
    if has_data {
        let counts = if let Some(raw) = data.get("skipped") {
            let entries = raw
                .as_array()
                .filter(|a| a.len() == 3)
                .ok_or_else(|| bad("invalid skipped-record counts"))?;
            let mut counts = [0u64; 3];
            for (i, v) in entries.iter().enumerate() {
                counts[i] = v
                    .as_u64()
                    .filter(|n| *n <= 9_007_199_254_740_991)
                    .ok_or_else(|| bad("invalid skipped-record counts"))?;
            }
            counts
        } else {
            [0u64; 3]
        };
        let rows = data["tables"][0]["rows"]
            .as_array()
            .filter(|v| !v.is_empty() && v.len() <= 1_000_000)
            .ok_or_else(|| bad("measurement rows missing or too many"))?;
        let mut x = Vec::with_capacity(rows.len());
        let mut current = Vec::with_capacity(rows.len());
        let mut direction = 0;
        for row in rows {
            let r = row
                .as_array()
                .filter(|r| r.len() >= 2)
                .ok_or_else(|| bad("invalid measurement row"))?;
            let v = number(&r[0])?;
            let i = number(&r[1])?;
            if i == 0. {
                return Err(bad("zero current in embedded measurements"));
            }
            if let Some(prev) = x.last() {
                let d = v - *prev;
                if f64::abs(d) > 1e-14 {
                    let n = if d > 0. { 1 } else { -1 };
                    if direction != 0 && direction != n {
                        return Err(bad("potential scan reverses"));
                    }
                    direction = n;
                }
            }
            x.push(v);
            current.push(i);
        }
        let mut hash = Sha256::new();
        for v in [&x, &current] {
            hash.update((v.len() as u64).to_le_bytes());
            for n in v {
                hash.update(n.to_le_bytes());
            }
        }
        hash.update(name.as_bytes());
        hash.update([0]);
        for count in counts {
            hash.update(count.to_string().as_bytes());
            hash.update([0]);
        }
        let hash: String = hash.finalize().iter().map(|b| format!("{b:02x}")).collect();
        embedded = json!({"source_name":name,"potentials_v":x,"currents_a":current,"skipped_zero":counts[0],"skipped_nonfinite":counts[1],"skipped_malformed":counts[2],"sha256":hash});
        if status == "成功" {
            signature = fit_signature(data, &x, &current, area, bounds)?;
        }
    }
    let styles = &sample["styles"];
    let mut plot_range = None;
    if !styles.is_null() {
        let object = styles.as_object().ok_or_else(|| bad("invalid style"))?;
        if let Some(v) = object.get("0") {
            let fields = v.as_object().ok_or_else(|| bad("invalid style"))?;
            if let Some(x) = fields.get("x") {
                plot_range = Some(range(x)?);
            }
        }
    }
    Ok((
        json!({"source_path":path,"source_snapshot":{"policy":"embedded_snapshot_only","source_exists_at_save":false,"embedded_sha256":embedded.get("sha256").cloned().unwrap_or(Value::Null)},"data":embedded,"parameters":{"area_cm2":area,"cathodic_range_v":c,"anodic_range_v":a},"status":status,"error":error,"metadata":md,"result_signature":signature}),
        plot_range,
    ))
}
fn trend(value: &Value, paths: &[String]) -> Result<Value> {
    if value.is_null() {
        return Ok(Value::Null);
    }
    if value["version"] != 1 {
        return Err(bad("unsupported trend state"));
    }
    let inputs = value["inputs"]
        .as_array()
        .filter(|v| v.len() == paths.len())
        .ok_or_else(|| bad("trend samples do not match"))?;
    let settings = &value["settings"];
    let metric = text(&settings["metric"], 500)?;
    let semantic = text(&settings["semantic"], 500)?;
    let mode = text(&settings["mode"], 500)?;
    text(&settings["x_label"], 500)?;
    if ![
        "density",
        "log_density",
        "potential",
        "beta_anodic",
        "beta_cathodic",
    ]
    .contains(&metric)
        || !["exchange", "corrosion"].contains(&semantic)
        || !["categorical", "numeric"].contains(&mode)
    {
        return Err(bad("unsupported trend settings"));
    }
    for k in ["exclude_low_r_squared", "log_y", "descriptive_regression"] {
        if !settings[k].is_boolean() {
            return Err(bad("invalid trend setting"));
        }
    }
    let threshold = number(&settings["r_squared_threshold"])?;
    if !(0.0..=1.0).contains(&threshold) {
        return Err(bad("invalid trend threshold"));
    }
    if !value["baseline_key"].is_null() {
        text(&value["baseline_key"], 500)?;
    }
    let mut used = HashSet::new();
    let mut ids = Vec::new();
    for path in paths {
        let mut id = path.clone();
        let mut suffix = 2;
        while used.contains(&id) {
            id = format!("{path}#{suffix}");
            suffix += 1;
        }
        used.insert(id.clone());
        ids.push(id);
    }
    let mut rows = Vec::new();
    for (i, row) in inputs.iter().enumerate() {
        let label = text(&row["label"], 500)?;
        let group = text(&row["group"], 500)?;
        let include = row["include"]
            .as_bool()
            .ok_or_else(|| bad("invalid trend inclusion"))?;
        let x = if row["numeric_x"].is_null() {
            Value::Null
        } else {
            json!(number(&row["numeric_x"])?)
        };
        rows.push((
            row["order"].as_u64().unwrap_or(u64::MAX),
            i,
            json!({"record_id":ids[i],"include":include,"label":label,"group":group,"numeric_x":x}),
        ));
    }
    rows.sort_by_key(|r| (r.0, r.1));
    Ok(
        json!({"version":1,"inputs":rows.into_iter().map(|r|r.2).collect::<Vec<_>>(),"settings":settings,"baseline_key":value["baseline_key"]}),
    )
}
pub fn encode(input: &Value) -> Result<Vec<u8>> {
    let samples = input["samples"]
        .as_array()
        .filter(|a| !a.is_empty() && a.len() <= 4096)
        .ok_or_else(|| bad("no samples or too many samples"))?;
    let active = input["active"]
        .as_u64()
        .filter(|n| (*n as usize) < samples.len())
        .ok_or_else(|| bad("invalid active sample"))?;
    let mut rows = Vec::new();
    let mut ranges = Vec::new();
    let mut paths = Vec::new();
    for item in samples {
        let (row, range) = sample(item)?;
        paths.push(row["source_path"].as_str().unwrap().to_owned());
        rows.push(row);
        ranges.push(range);
    }
    let params = rows[active as usize]["parameters"].clone();
    let mut lo = f64::INFINITY;
    let mut hi = f64::NEG_INFINITY;
    for row in &rows {
        if let Some(values) = row["data"]["potentials_v"].as_array() {
            for value in values {
                let n = number(value)?;
                lo = lo.min(n);
                hi = hi.max(n);
            }
        }
    }
    let auto_range = if lo.is_finite() && hi.is_finite() && lo < hi {
        [lo, hi]
    } else {
        [-0.2, 0.2]
    };
    let plot_range = ranges[active as usize].unwrap_or(auto_range);
    let trend = trend(&input["trend"], &paths)?;
    // Python requires a single-workspace state even when the batch view is active.
    let single = json!({"state_version":1,"source_path":null,"source_snapshot":{"policy":"embedded_snapshot_only","source_exists_at_save":false,"embedded_sha256":null},"data":null,"parameters":{"area_cm2":params["area_cm2"],"cathodic_range_v":params["cathodic_range_v"],"anodic_range_v":params["anodic_range_v"],"export_range_v":plot_range},"result_signature":null,"metadata":{},"quality_flags":[]});
    let skipped_known = samples
        .iter()
        .all(|s| s["data"].is_null() || s["data"].get("skipped").is_some());
    let native: Vec<Value> = samples
        .iter()
        .map(|s| json!({"options":s["options"],"styles":s["styles"],"skipped_counts_known":if s["data"].is_null(){Value::Null}else{json!(s["data"].get("skipped").is_some())}}))
        .collect();
    let batch = json!({"state_version":1,"common_parameters":params,"plot_range_v":plot_range,"rows":rows,"trend_state":trend,"quality_flags":[if skipped_known {"Embedded parsed measurements; source existence is unavailable in the native workspace."} else {"Embedded parsed measurements; some original skipped-row counts and source existence are unavailable in the native workspace."},"Native per-sample styles and active index are not restored by classic v1."]});
    // Bind the optional native state to the entire classic batch. A classic
    // editor may preserve unknown fields while modifying or reordering rows.
    let binding =
        serde_json::to_vec(&json!([batch, active, native])).map_err(|e| bad(&e.to_string()))?;
    let binding = crate::legacy::digest(&binding);
    let doc = json!({"format":"tafel-analyzer-project","version":1,"saved_at_utc":null,"active_view":"batch","single":single,"batch":batch,"echemspan_native":{"active":active,"samples":native,"binding":binding,"skipped_counts_known":skipped_known,"source_existence_known":false}});
    // Match the classic reader's limits so successful saves are readable there.
    let mut stack = vec![(&doc, 0usize)];
    let mut nodes = 0usize;
    while let Some((value, depth)) = stack.pop() {
        nodes += 1;
        if depth > 64 || nodes > 5_000_000 {
            return Err(bad("project exceeds classic reader limits"));
        }
        match value {
            Value::Array(values) => stack.extend(values.iter().map(|v| (v, depth + 1))),
            Value::Object(values) => stack.extend(values.values().map(|v| (v, depth + 1))),
            _ => {}
        }
    }
    let bytes = serde_json::to_vec(&doc).map_err(|e| bad(&e.to_string()))?;
    if bytes.len() > 256 * 1024 * 1024 {
        return Err(bad("project too large"));
    }
    Ok(bytes)
}
