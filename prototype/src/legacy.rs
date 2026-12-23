//! Import classical Tafel projects using only their embedded snapshots.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::{Read, Write},
    path::Path,
};

type Result<T> = std::result::Result<T, String>;
fn failure(s: impl std::fmt::Display) -> String {
    format!("旧项目无法完整验证：{s}")
}
fn num(v: &Value) -> Result<f64> {
    v.as_f64()
        .filter(|x| x.is_finite())
        .ok_or_else(|| failure("无效数值"))
}
fn array(v: &Value) -> Result<&Vec<Value>> {
    v.as_array().ok_or_else(|| failure("数据格式无效"))
}
fn pair(v: &Value) -> Result<[f64; 2]> {
    let a = array(v)?;
    if a.len() != 2 {
        return Err(failure("拟合区间无效"));
    }
    let p = [num(&a[0])?, num(&a[1])?];
    if p[0] >= p[1] {
        return Err(failure("拟合区间无效"));
    }
    Ok(p)
}
fn checksum(data: &Value) -> Result<String> {
    let mut digest = Sha256::new();
    let mut size = 0;
    for key in ["potentials_v", "currents_a"] {
        let a = array(&data[key])?;
        if a.is_empty() || a.len() > 1_000_000 || (size != 0 && size != a.len()) {
            return Err(failure("电位与电流数组长度无效"));
        }
        size = a.len();
        digest.update((size as u64).to_le_bytes());
        for v in a {
            let n = num(v)?;
            if key == "currents_a" && n == 0.0 {
                return Err(failure("包含零电流"));
            }
            digest.update(n.to_le_bytes());
        }
    }
    let name = data["source_name"]
        .as_str()
        .filter(|s| !s.is_empty() && s.len() <= 4096)
        .ok_or_else(|| failure("样品名称无效"))?;
    digest.update(name.as_bytes());
    digest.update([0]);
    for key in ["skipped_zero", "skipped_nonfinite", "skipped_malformed"] {
        let count = data[key]
            .as_u64()
            .ok_or_else(|| failure("跳过记录数量无效"))?;
        digest.update(count.to_string().as_bytes());
        digest.update([0]);
    }
    Ok(digest
        .finalize()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect())
}
fn same(a: f64, b: f64) -> bool {
    (a - b).abs() <= (2e-10_f64 * a.abs().max(b.abs())).max(1e-12)
}
fn validate_signature(result: &Value, saved: &Value) -> Result<()> {
    let metrics = array(&result["metrics"])?;
    for (i, key) in ["equilibrium_potential_v", "log_j0", "j0_ma_cm2"]
        .iter()
        .enumerate()
    {
        if !same(num(&metrics[i][1])?, num(&saved[key])?) {
            return Err(failure("拟合结果校验不一致"));
        }
    }
    if num(&saved["j0_ma_cm2"])? <= 0.0 {
        return Err(failure("交换电流密度无效"));
    }
    for (i, branch) in ["cathodic", "anodic"].iter().enumerate() {
        let actual = &result["tables"][1]["rows"][i];
        let expected = &saved[branch];
        for (j, key) in [
            "slope",
            "intercept",
            "r_squared",
            "count",
            "potential_low_v",
            "potential_high_v",
        ]
        .iter()
        .enumerate()
        {
            let actual = num(&actual[j + 1])?;
            let expected = num(&expected[key])?;
            if (j == 3 && (expected.fract() != 0.0 || expected < 3.0 || actual != expected))
                || (j != 3 && !same(actual, expected))
            {
                return Err(failure("拟合参数校验不一致"));
            }
        }
    }
    Ok(())
}
// Optional native metadata is only a convenience. Reject the entire extension
// on any discrepancy and continue with the independently validated v1 data.
fn native_style(value: &Value) -> bool {
    let Some(styles) = value.as_object() else {
        return value.is_null();
    };
    styles.iter().all(|(index, style)| {
        if index.parse::<usize>().ok().filter(|i| *i < 64).is_none() {
            return false;
        }
        let Some(fields) = style.as_object() else {
            return false;
        };
        fields.iter().all(|(k, v)| match k.as_str() {
            "x" | "y" | "right" => pair(v).is_ok_and(|r| {
                let width = r[1] - r[0];
                width.is_finite() && width > r[0].abs().max(r[1].abs()).max(1e-270) * 1e-13
            }),
            "exportRange" => v
                .as_array()
                .is_some_and(|a| a.len() == 2 && a.iter().all(|x| x.is_null() || num(x).is_ok())),
            "font" | "width" | "radius" => num(v).is_ok_and(|x| match k.as_str() {
                "font" => (10.0..=24.0).contains(&x),
                "width" => (0.2..=8.0).contains(&x),
                _ => (0.5..=10.0).contains(&x),
            }),
            "publication" | "grid" | "legend" | "serif" => v.is_boolean(),
            "xlabel" | "ylabel" | "rightLabel" => {
                v.as_str().is_some_and(|s| s.chars().count() <= 96)
            }
            "colors" => v.as_object().is_some_and(|colors| {
                colors.iter().all(|(i, c)| {
                    i.parse::<usize>().ok().filter(|n| *n < 64).is_some()
                        && c.as_str().is_some_and(|s| {
                            s.len() == 7
                                && s.starts_with('#')
                                && s[1..].bytes().all(|b| b.is_ascii_hexdigit())
                        })
                })
            }),
            _ => false,
        })
    })
}
fn native_options(value: &Value, row: &Value) -> bool {
    if value.is_null() {
        return num(&row["parameters"]["area_cm2"]).ok() == Some(1.13);
    }
    let Some(opts) = value.as_object() else {
        return false;
    };
    if opts
        .keys()
        .any(|k| !matches!(k.as_str(), "area" | "auto" | "bounds"))
    {
        return false;
    }
    let area = opts.get("area").map_or(Some(1.13), |v| num(v).ok());
    if area != num(&row["parameters"]["area_cm2"]).ok() {
        return false;
    }
    if opts.get("auto").is_some_and(|v| !v.is_boolean()) {
        return false;
    }
    if let Some(v) = opts.get("bounds") {
        let Some(b) = v.as_array().filter(|b| b.len() == 4) else {
            return false;
        };
        let c = pair(&json!([b[0], b[1]]));
        let a = pair(&json!([b[2], b[3]]));
        if !matches!((c, a), (Ok(c), Ok(a)) if c[0].max(a[0]) > c[1].min(a[1])) {
            return false;
        }
    }
    true
}
fn restore_native(doc: &Value, samples: &mut [Value], batch_start: usize) -> Option<usize> {
    if doc["active_view"] != "batch" || batch_start != 0 {
        return None;
    }
    let ext = &doc["echemspan_native"];
    let active = ext["active"]
        .as_u64()
        .and_then(|n| usize::try_from(n).ok())
        .filter(|n| *n < samples.len())?;
    let entries = ext["samples"]
        .as_array()
        .filter(|a| a.len() == samples.len())?;
    let rows = doc["batch"]["rows"]
        .as_array()
        .filter(|a| a.len() == samples.len())?;
    let binding = serde_json::to_vec(&json!([doc["batch"], ext["active"], entries])).ok()?;
    if ext["binding"].as_str()? != digest(&binding) {
        return None;
    }
    for ((entry, row), sample) in entries.iter().zip(rows).zip(samples.iter()) {
        if !native_options(&entry["options"], row) || !native_style(&entry["styles"]) {
            return None;
        }
        let known = &entry["skipped_counts_known"];
        let valid_counts = if row["data"].is_null() {
            known.is_null()
        } else {
            known.is_boolean()
        };
        if !valid_counts {
            return None;
        }
        // A successful row is recalculated by the UI. Verify the restored
        // options produce exactly the previously validated fit before use.
        if !row["result_signature"].is_null() {
            let options = if entry["options"].is_null() {
                json!({})
            } else {
                entry["options"].clone()
            };
            let output = crate::workspaces::analyze(
                "tafel",
                Path::new(sample["path"].as_str()?),
                &options,
                false,
            )
            .ok()?;
            validate_signature(&output, &row["result_signature"]).ok()?;
        }
    }
    for (entry, sample) in entries.iter().zip(samples.iter_mut()) {
        sample["options"] = if entry["options"].is_null() {
            json!({})
        } else {
            entry["options"].clone()
        };
        sample["styles"] = if entry["styles"].is_null() {
            json!({})
        } else {
            entry["styles"].clone()
        };
        if entry["skipped_counts_known"] == false {
            sample["skipped"] = Value::Null;
        }
    }
    Some(active)
}
fn import_sample(
    row: &Value,
    folder: &Path,
    index: usize,
    plot_range: Option<&Value>,
    is_batch: bool,
) -> Result<Value> {
    let data = &row["data"];
    let has_data = !data.is_null();
    let signature = &row["result_signature"];
    let (status, error) = if is_batch {
        let status = row["status"]
            .as_str()
            .filter(|s| s.chars().count() <= 100)
            .ok_or_else(|| failure("样品状态无效"))?;
        let error = row["error"]
            .as_str()
            .filter(|s| s.chars().count() <= 10000)
            .ok_or_else(|| failure("样品错误信息无效"))?;
        let valid = match (has_data, signature.is_null(), status) {
            (true, false, "成功") => error.is_empty(),
            (true, true, "待计算" | "拟合失败") => true,
            (false, true, "导入失败") => true,
            _ => false,
        };
        if !valid {
            return Err(failure("样品状态与数据或拟合结果不一致"));
        }
        (status, error)
    } else if signature.is_null() {
        ("待计算", "")
    } else {
        ("成功", "")
    };
    if row["source_snapshot"]["policy"] != "embedded_snapshot_only"
        || !row["source_snapshot"]["source_exists_at_save"].is_boolean()
    {
        return Err(failure("嵌入数据溯源信息无效"));
    }
    if has_data {
        let hash = checksum(data)?;
        if data["sha256"].as_str() != Some(hash.as_str())
            || row["source_snapshot"]["embedded_sha256"].as_str() != Some(hash.as_str())
        {
            return Err(failure("嵌入数据校验失败"));
        }
    } else if !row["source_snapshot"]["embedded_sha256"].is_null() {
        return Err(failure("无数据样品包含嵌入数据指纹"));
    }
    let pars = &row["parameters"];
    let area = num(&pars["area_cm2"])?;
    if area <= 0. {
        return Err(failure("面积无效"));
    }
    let c = pair(&pars["cathodic_range_v"])?;
    let a = pair(&pars["anodic_range_v"])?;
    if c[0].max(a[0]) <= c[1].min(a[1]) {
        return Err(failure("拟合区间重叠"));
    }
    let options = json!({"area":area,"auto":false,"bounds":[c[0],c[1],a[0],a[1]]});
    let name = if has_data {
        data["source_name"].as_str().unwrap()
    } else {
        row["source_path"]
            .as_str()
            .filter(|s| s.chars().count() <= 32768)
            .ok_or_else(|| failure("样品路径无效"))?
    };
    let safe_name = name.rsplit(['/', '\\']).next().unwrap_or("sample").trim();
    let safe_name: String = safe_name
        .chars()
        .map(|c| {
            if c.is_control() || "<>:\"/\\|?*".contains(c) {
                '_'
            } else {
                c
            }
        })
        .take(120)
        .collect();
    let trimmed = safe_name.trim_matches([' ', '.']);
    let stem = trimmed
        .split('.')
        .next()
        .unwrap_or_default()
        .trim()
        .to_ascii_uppercase();
    let reserved = matches!(
        stem.as_str(),
        "CON" | "PRN" | "NUL" | "AUX" | "CONIN$" | "CONOUT$"
    ) || ((stem.starts_with("LPT") || stem.starts_with("COM"))
        && stem.chars().count() == 4
        && stem.ends_with(|c: char| c.is_ascii_digit() || matches!(c, '¹' | '²' | '³')));
    let safe_name = if trimmed.is_empty() || reserved {
        format!("sample-{index}.txt")
    } else if trimmed.to_ascii_lowercase().ends_with(".txt")
        || trimmed.to_ascii_lowercase().ends_with(".csv")
    {
        trimmed.to_owned()
    } else {
        format!("{trimmed}.txt")
    };
    let safe_name = if has_data {
        safe_name
    } else {
        format!("sample-{index}.txt")
    };
    let sub = crate::privacy::sample_dir(folder, index, &safe_name);
    fs::create_dir(&sub).map_err(failure)?;
    let path = sub.join(&safe_name);
    let mut file = fs::File::create_new(&path).map_err(failure)?;
    if has_data {
        writeln!(file, "Potential/V,Current/A").map_err(failure)?;
        for (x, y) in array(&data["potentials_v"])?
            .iter()
            .zip(array(&data["currents_a"])?)
        {
            writeln!(file, "{:.17e},{:.17e}", num(x)?, num(y)?).map_err(failure)?;
        }
    }
    file.sync_all().map_err(failure)?;
    if !signature.is_null() {
        let output =
            crate::workspaces::analyze("tafel", &path, &options, false).map_err(failure)?;
        validate_signature(&output, signature)?;
    }
    let styles = if let Some(range) = plot_range {
        json!({"0":{"x":pair(range)?}})
    } else {
        json!({})
    };
    let mut sample =
        json!({"name":safe_name,"path":path.to_string_lossy(),"options":options,"styles":styles});
    if has_data {
        sample["skipped"] = json!([
            data["skipped_zero"],
            data["skipped_nonfinite"],
            data["skipped_malformed"]
        ]);
    }
    if signature.is_null() {
        sample["pending"] = json!({"status":status,"error":error,"hasData":has_data});
    }
    Ok(sample)
}
pub fn open(path: &Path) -> Result<(Value, crate::project::Inputs)> {
    let file = fs::File::open(path).map_err(failure)?;
    if file.metadata().map_err(failure)?.len() > 256 * 1024 * 1024 {
        return Err(failure("文件过大"));
    }
    let mut original = Vec::new();
    file.take(256 * 1024 * 1024 + 1)
        .read_to_end(&mut original)
        .map_err(failure)?;
    if original.len() > 256 * 1024 * 1024 {
        return Err(failure("文件过大"));
    }
    let doc: Value = serde_json::from_slice(&original).map_err(failure)?;
    if doc["format"] != "tafel-analyzer-project"
        || doc["version"] != 1
        || !matches!(doc["active_view"].as_str(), Some("single" | "batch"))
    {
        return Err(failure("版本或文件类型不支持"));
    }
    let guard = crate::project::temporary()?;
    let mut samples = Vec::new();
    let single = &doc["single"];
    if !single.is_null() {
        if single["state_version"] != 1 {
            return Err(failure("单样品版本不支持"));
        }
        if !single["data"].is_null() {
            samples.push(import_sample(
                single,
                &guard.0,
                samples.len(),
                Some(&single["parameters"]["export_range_v"]),
                false,
            )?);
        } else if !single["result_signature"].is_null()
            || !single["source_snapshot"]["embedded_sha256"].is_null()
        {
            return Err(failure("单样品缺少嵌入数据"));
        }
    }
    let batch = &doc["batch"];
    let batch_start = samples.len();
    if !batch.is_null() {
        if batch["state_version"] != 1 {
            return Err(failure("批量版本不支持"));
        }
        let rows = array(&batch["rows"])?;
        if rows.len() > 4096 {
            return Err(failure("样品数量过多"));
        }
        for row in rows {
            samples.push(import_sample(
                row,
                &guard.0,
                samples.len(),
                Some(&batch["plot_range_v"]),
                true,
            )?);
        }
    }
    if samples.is_empty()
        || samples.len() > 4096
        || (doc["active_view"] == "batch" && batch_start == samples.len())
    {
        return Err(failure("没有可恢复的样品"));
    }
    let active = if doc["active_view"] == "batch" {
        batch_start
    } else {
        0
    };
    let active = restore_native(&doc, &mut samples, batch_start).unwrap_or(active);
    let snapshot = attach(&guard, &doc, &original)?;
    Ok((
        json!({"format":"EchemSpan","snapshot":snapshot,"version":1,"route":"tafel","active":active,"samples":samples,
      "legacyNotice":"已恢复可用的嵌入数据、拟合参数及样品状态。可在“项目与批量”查看原始实验信息和趋势分组，或导出原项目副本。"}),
        guard,
    ))
}
pub fn attach(guard: &crate::project::Inputs, doc: &Value, raw: &[u8]) -> Result<Value> {
    let target = guard.0.join("original.tafelproj");
    fs::File::create_new(&target)
        .and_then(|mut f| f.write_all(raw))
        .map_err(failure)?;
    let summary = |r: &Value| json!({"name":r["data"]["source_name"],"source":r["source_path"],"metadata":r["metadata"],"j0":r["result_signature"]["j0_ma_cm2"],"status":r["status"],"error":r["error"]});
    let rows: Vec<Value> = doc["batch"]["rows"]
        .as_array()
        .into_iter()
        .flatten()
        .map(summary)
        .collect();
    Ok(
        json!({"path":target,"digest":digest(raw),"single":summary(&doc["single"]),"rows":rows,"trend":doc["batch"]["trend_state"],"saved":doc["saved_at_utc"]}),
    )
}
pub fn digest(raw: &[u8]) -> String {
    Sha256::digest(raw)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}
pub fn bytes(snapshot: &Value, allowed: &[String]) -> Result<Vec<u8>> {
    let path = snapshot["path"].as_str().ok_or("Missing snapshot")?;
    if !allowed.iter().any(|a| a == path)
        || Path::new(path).file_name() != Some(std::ffi::OsStr::new("original.tafelproj"))
    {
        return Err(failure("未知快照"));
    }
    let mut raw = Vec::new();
    fs::File::open(path)
        .map_err(failure)?
        .take(256 * 1024 * 1024 + 1)
        .read_to_end(&mut raw)
        .map_err(failure)?;
    if raw.len() > 256 * 1024 * 1024 || snapshot["digest"] != digest(&raw) {
        return Err(failure("快照已改变"));
    }
    Ok(raw)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn malformed_and_nonfinite_are_rejected() {
        assert!(checksum(&json!({"potentials_v":[1.0],"currents_a":[0.0],"source_name":"x","skipped_zero":0,"skipped_nonfinite":0,"skipped_malformed":0})).is_err());
        assert!(pair(&json!([1, 1])).is_err());
        assert!(!same(1.0, 1.1));
    }
    #[test]
    fn native_extension_fields_are_checked_before_restore() {
        let row = json!({"parameters":{"area_cm2":1.13}});
        assert!(native_options(&json!({"area":1.13,"auto":true}), &row));
        assert!(!native_options(&json!({"area":2.0,"auto":true}), &row));
        assert!(!native_options(&json!({"area":1.13,"auto":"true"}), &row));
        assert!(!native_options(&json!({"bounds":[0.0,2.0,1.0,3.0]}), &row));
        assert!(native_style(
            &json!({"0":{"y":[-3.0,5.0],"font":14,"colors":{"0":"#123456"}}})
        ));
        assert!(!native_style(&json!({"0":{"font":999}})));
        assert!(!native_style(&json!({"0":{"x":[1.0,1.0]}})));
        assert!(!native_style(&json!({"0":{"colors":{"0":"invalid"}}})));
    }
}
