//! Independent Tafel computation. Report ambiguous fits for manual review.
use crate::tafel::{es_tafel_cross, es_tafel_fit, es_tafel_search};
use serde_json::{json, Value};
use std::path::Path;
#[cfg(test)]
use std::fs;

fn msg(en: bool, zh: &'static str, english: &'static str) -> String {
    if en { english } else { zh }.into()
}
fn columns(line: &str) -> Vec<&str> {
    if line.contains(',') {
        line.split(',').map(str::trim).collect()
    } else if line.contains('\t') {
        line.split('\t').map(str::trim).collect()
    } else {
        line.split_whitespace().collect()
    }
}
fn token(s: &str) -> String {
    s.to_lowercase()
        .chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .collect()
}

fn parse(bytes: &[u8], en: bool) -> Result<(Vec<f64>, Vec<f64>, [usize; 3]), String> {
    let text = if let Ok(s) = std::str::from_utf8(bytes) {
        s.trim_start_matches('\u{feff}').to_owned()
    } else {
        let (s, _, errors) = encoding_rs::GB18030.decode(bytes);
        if errors {
            return Err(msg(en, "无法解码文件。", "Cannot decode this file."));
        }
        s.into_owned()
    };
    let mut lines = text.lines();
    let mut header = None;
    for line in lines.by_ref() {
        let c = columns(line);
        let p = c.iter().position(|s| {
            matches!(
                token(s).as_str(),
                "potential" | "potentialv" | "potentialmv" | "e" | "ev" | "emv"
            )
        });
        let a = c.iter().position(|s| {
            matches!(
                token(s).as_str(),
                "current" | "currenta" | "currentma" | "i" | "ia" | "ima"
            )
        });
        if let (Some(p), Some(a)) = (p, a) {
            if !matches!(
                token(c[p]).as_str(),
                "potential" | "potentialv" | "e" | "ev"
            ) || !matches!(token(c[a]).as_str(), "current" | "currenta" | "i" | "ia")
            {
                return Err(msg(
                    en,
                    "电位须以 V、电流须以 A 为单位。",
                    "Potential must use V and current must use A.",
                ));
            }
            header = Some((p, a));
            break;
        }
    }
    let (p, a) = header.ok_or_else(|| {
        msg(
            en,
            "找不到电位和电流表头。",
            "Potential and current header not found.",
        )
    })?;
    let (mut x, mut current) = (Vec::new(), Vec::new());
    let mut skipped = [0usize; 3];
    for line in lines {
        if line.trim().is_empty() {
            continue;
        }
        let c = columns(line);
        let (Some(v), Some(j)) = (c.get(p), c.get(a)) else {
            skipped[2] += 1;
            continue;
        };
        let (Ok(v), Ok(j)) = (v.parse::<f64>(), j.parse::<f64>()) else {
            skipped[2] += 1;
            continue;
        };
        if v.is_finite() && j.is_finite() && j != 0.0 {
            x.push(v);
            current.push(j);
        } else if !v.is_finite() || !j.is_finite() {
            skipped[1] += 1;
        } else {
            skipped[0] += 1;
        }
    }
    if x.is_empty() {
        return Err(msg(en, "没有可用记录。", "No usable records."));
    }
    let mut sign = 0;
    for pair in x.windows(2) {
        let d = pair[1] - pair[0];
        if d.abs() > 1e-14 {
            let next = if d > 0.0 { 1 } else { -1 };
            if sign != 0 && sign != next {
                return Err(msg(
                    en,
                    "电位扫描方向反转。",
                    "The potential scan reverses direction.",
                ));
            }
            sign = next;
        }
    }
    Ok((x, current, skipped))
}

fn auto_bounds(x: &[f64], current: &[f64], y: &[f64], en: bool) -> Result<[f64; 4], String> {
    let pivot_index = current
        .iter()
        .enumerate()
        .min_by(|a, b| a.1.abs().total_cmp(&b.1.abs()))
        .unwrap()
        .0;
    let pivot = x[pivot_index];
    let mut left: Vec<f64> = x
        .iter()
        .zip(current)
        .filter_map(|(&v, &i)| (v < pivot).then_some(i))
        .collect();
    if left.is_empty() {
        return Err(msg(en, "无法区分支路。", "Cannot identify branches."));
    }
    left.sort_by(f64::total_cmp);
    let m = left.len() / 2;
    let median = if left.len() % 2 == 0 {
        (left[m - 1] + left[m]) / 2.0
    } else {
        left[m]
    };
    if median == 0.0 {
        return Err(msg(en, "无法区分支路。", "Cannot identify branches."));
    }
    let mut result = [0.; 4];
    for (branch, sign) in [-1, 1].iter().enumerate() {
        let mask: Vec<u8> = x
            .iter()
            .zip(current)
            .map(|(&v, &j)| {
                let side = if branch == 0 { v < pivot } else { v > pivot };
                let expected = if branch == 0 {
                    median.signum()
                } else {
                    -median.signum()
                };
                u8::from(side && j.signum() == expected)
            })
            .collect();
        let mut vals: Vec<f64> = x
            .iter()
            .zip(&mask)
            .filter_map(|(&v, &m)| (m != 0).then_some(v))
            .collect();
        vals.sort_by(f64::total_cmp);
        vals.dedup_by(|a, b| *a == *b);
        if vals.len() >= 5 {
            let limit = vals.iter().map(|v| (v - pivot).abs()).fold(0., f64::max);
            let near: Vec<_> = vals
                .iter()
                .copied()
                .filter(|v| {
                    let d = (v - pivot).abs();
                    d >= 0.10 * limit && d <= 0.25 * limit
                })
                .collect();
            if near.len() >= 5 {
                vals = near;
            }
        }
        if vals.len() < 5 {
            return Err(msg(
                en,
                "支路点数不足，需手动选区。",
                "Insufficient points for automatic selection.",
            ));
        }
        let count = vals.len().min(31);
        // NumPy's integer linspace floors floating-point samples and explicitly
        // fixes the last point to the upper endpoint.
        let step = (vals.len() - 1) as f64 / (count - 1) as f64;
        let ids: Vec<usize> = (0..count)
            .map(|i| {
                if i + 1 == count {
                    vals.len() - 1
                } else {
                    (i as f64 * step).floor() as usize
                }
            })
            .collect();
        let minimum = ((vals.len() as f64 * 0.2).ceil() as usize).max(5);
        let mut bounds = Vec::new();
        for &l in &ids {
            for &r in &ids {
                if r >= l && r - l + 1 >= minimum {
                    bounds.extend([vals[l], vals[r]]);
                }
            }
        }
        let span = (vals[vals.len() - 1] - vals[0]).max(f64::EPSILON);
        let mut out = [0.; 2];
        let status = unsafe {
            es_tafel_search(
                x.as_ptr(),
                y.as_ptr(),
                mask.as_ptr(),
                x.len(),
                bounds.as_ptr(),
                bounds.len(),
                span,
                *sign,
                out.as_mut_ptr(),
            )
        };
        if status != 0 {
            return Err(msg(
                en,
                "自动选区结果不唯一，请手动指定拟合区间。",
                "Automatic ranges are ambiguous. Select them manually.",
            ));
        }
        result[branch * 2..branch * 2 + 2].copy_from_slice(&out);
    }
    Ok(result)
}

fn measurements(
    path: &Path,
    options: &Value,
    en: bool,
) -> Result<(Vec<f64>, Vec<f64>, Vec<f64>, [usize; 3]), String> {
    let bytes = crate::offline::read_file(path, 256 * 1024 * 1024)
        .map_err(|e| format!("{}: {e}", msg(en, "无法读取文件", "Cannot read file")))?;
    crate::source::observe(path, &bytes);
    let (x, current, skipped) = parse(&bytes, en)?;
    let area = match options.get("area") {
        None => 1.13,
        Some(v) => v
            .as_f64()
            .ok_or_else(|| msg(en, "面积无效。", "Invalid area."))?,
    };
    if !area.is_finite() || area <= 0. {
        return Err(msg(en, "面积必须大于零。", "Area must be positive."));
    }
    let y: Vec<f64> = current
        .iter()
        .map(|v| (v.abs() * 1000. / area).log10())
        .collect();
    if y.iter().any(|v| !v.is_finite()) {
        return Err(msg(en, "电流密度无效。", "Invalid current density."));
    }
    Ok((x, current, y, skipped))
}

/// Raw-data review is deliberately separate from fitting. No intercept, slope
/// or fit metric can be exported from an unfinished sample.
pub fn preview(path: &Path, options: &Value, en: bool) -> Result<Value, String> {
    let (x, current, y, skipped) = measurements(path, options, en)?;
    let rows: Vec<_> = x
        .iter()
        .zip(current)
        .zip(&y)
        .map(|((&v, i), &j)| json!([v, i, j]))
        .collect();
    let title = if en { "Measurements" } else { "原始数据" };
    let mut out = json!({"plots":[{"title":title,"xlabel":if en {"Potential (V)"} else {"电位 (V)"},
        "ylabel":"log₁₀[j/(mA cm⁻²)]","series":[{"label":title,"color":"#2c7fb8","width":0,"marker":"circle","x":x,"y":y}]}],
        "tables":[{"title":title,"headers":["Potential (V)","Current (A)","log₁₀(j)"],"rows":rows}],
        "metrics":[],"params":{"preview":true}});
    if options["_counts"] == true {
        out["skipped"] = json!(skipped);
    }
    Ok(out)
}

pub fn analyze(path: &Path, options: &Value, en: bool) -> Result<Value, String> {
    let (x, current, y, skipped) = measurements(path, options, en)?;
    let auto = match options.get("auto") {
        None => true,
        Some(v) => v
            .as_bool()
            .ok_or_else(|| msg(en, "选区选项无效。", "Invalid range option."))?,
    };
    let bounds = if auto {
        auto_bounds(&x, &current, &y, en)?
    } else if let Some(v) = options.get("bounds") {
        let v = v
            .as_array()
            .filter(|a| a.len() == 4)
            .ok_or_else(|| msg(en, "拟合范围无效。", "Invalid fit ranges."))?;
        let mut b = [0.; 4];
        for (i, n) in v.iter().enumerate() {
            b[i] = n
                .as_f64()
                .ok_or_else(|| msg(en, "拟合范围无效。", "Invalid fit ranges."))?;
        }
        b
    } else {
        [-0.06, -0.03, 0.03, 0.06]
    };
    if !bounds.iter().all(|v| v.is_finite())
        || bounds[0] >= bounds[1]
        || bounds[2] >= bounds[3]
        || bounds[0].max(bounds[2]) <= bounds[1].min(bounds[3])
    {
        return Err(msg(
            en,
            "拟合范围无效或重叠。",
            "Fit ranges are invalid or overlap.",
        ));
    }
    let mut fits = [[0.; 4]; 2];
    for (i, sign) in [-1, 1].iter().enumerate() {
        let status = unsafe {
            es_tafel_fit(
                x.as_ptr(),
                y.as_ptr(),
                x.len(),
                bounds[i * 2],
                bounds[i * 2 + 1],
                *sign,
                fits[i].as_mut_ptr(),
            )
        };
        if status != 0 {
            return Err(msg(
                en,
                "拟合不稳定，请核对支路斜率、区间和有效点数。",
                "Unstable fit. Check the range, branch slope and valid points.",
            ));
        }
    }
    let mut cross = [0.; 3];
    if unsafe {
        es_tafel_cross(
            fits[0][0],
            fits[0][1],
            fits[1][0],
            fits[1][1],
            cross.as_mut_ptr(),
        )
    } != 0
    {
        return Err(msg(
            en,
            "交点无法稳定计算。",
            "The intersection cannot be calculated stably.",
        ));
    }
    let l = |zh: &'static str, english: &'static str| -> &'static str {
        if en {
            english
        } else {
            zh
        }
    };
    let mut series = vec![
        json!({"label":l("实验数据","Measured"),"color":"#2c7fb8","width":0,"marker":"circle","x":x,"y":y}),
    ];
    for i in 0..2 {
        let x0 = bounds[i * 2].min(cross[0]);
        let x1 = bounds[i * 2 + 1].max(cross[0]);
        series.push(json!({"label":if i==0 {l("阴极拟合","Cathodic fit")} else {l("阳极拟合","Anodic fit")},"color":if i==0 {"#d95f0e"} else {"#1b9e77"},"width":1.5,"marker":"none","x":[x0,x1],"y":[fits[i][0]*x0+fits[i][1],fits[i][0]*x1+fits[i][1]]}));
    }
    series.push(json!({"label":l("交点","Intersection"),"color":"#dc143c","width":0,"marker":"x","x":[cross[0]],"y":[cross[1]]}));
    let rows: Vec<Value> = x
        .iter()
        .zip(&current)
        .zip(&y)
        .map(|((&v, &i), &j)| json!([v, i, j]))
        .collect();
    let mut out = json!({"plots":[{"title":"Tafel","xlabel":l("电位 (V)","Potential (V)"),"ylabel":"log₁₀[j/(mA cm⁻²)]","series":series,"bands":[[bounds[0],bounds[1],"#b16d4714"],[bounds[2],bounds[3],"#27776c14"]]}],
        "tables":[{"title":l("原始数据","Measurements"),"headers":["Potential (V)","Current (A)","log₁₀(j)"],"rows":rows},
                  {"title":l("拟合结果","Fits"),"headers":["Branch","Slope","Intercept","R²","N","Low (V)","High (V)"],"rows":[[l("阴极","Cathodic"),fits[0][0],fits[0][1],fits[0][2],fits[0][3],bounds[0],bounds[1]],[l("阳极","Anodic"),fits[1][0],fits[1][1],fits[1][2],fits[1][3],bounds[2],bounds[3]]]}],
        "metrics":[[l("交点电位","Intersection potential"),cross[0],"V"],["log₁₀(j₀)",cross[1],""],[l("交换电流密度","Exchange current density"),cross[2],"mA/cm²"]],"params":{"bounds":bounds}});
    if options["_counts"] == true {
        out["skipped"] = json!(skipped);
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn parsing_rejects_reverse_and_wrong_units() {
        assert!(parse(b"Potential/V,Current/A\n0,1\n1,2\n0,3", true).is_err());
        assert!(parse(b"Potential/mV,Current/A\n0,1\n1,2", true).is_err());
        let (x, y, skipped) = parse(
            b"Potential/V,Current/A,log(i/A)\n0,0,0\n1,2,9\n2,nan,9\n3,4,9",
            true,
        )
        .unwrap();
        assert_eq!(skipped, [1, 1, 0]);
        assert_eq!(x, [1., 3.]);
        assert_eq!(y, [2., 4.]);
    }
    #[test]
    fn uncertain_auto_does_not_invent_selection() {
        assert!(auto_bounds(&[0., 1., 2.], &[-1., 1., 2.], &[0., 1., 2.], true).is_err());
    }
    #[test]
    fn synthetic_manual_fit_matches_reference() {
        let path = std::env::temp_dir().join(format!("echemspan-tafel-{}.txt", std::process::id()));
        fs::write(&path, b"Potential/V,Current/A\n-0.06,-3.164422351842e-03\n-0.05,-2.535440617979e-03\n-0.04,-2.031479496900e-03\n-0.03,-1.627689056119e-03\n0.03,1.672579014511e-03\n0.04,2.129688292612e-03\n0.05,2.711723741803e-03\n0.06,3.452827194179e-03\n").unwrap();
        let result = analyze(&path, &json!({"auto":false,"area":1.13}), true);
        let _ = fs::remove_file(path);
        let result = result.unwrap();
        let exchange = result["metrics"][2][1].as_f64().unwrap();
        assert!((exchange - 0.7293781070910785).abs() < 1e-11);
        assert_eq!(result["tables"][0]["rows"].as_array().unwrap().len(), 8);
    }
}
