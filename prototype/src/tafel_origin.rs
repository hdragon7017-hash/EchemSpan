//! Prepare the two Tafel publication pages from the applied fit, without
//! reselecting observations, rereading a source file or refitting either branch.
use serde::Deserialize;
use serde_json::{json, Value};
use std::{fs, path::Path};

#[derive(Deserialize)]
struct Input {
    source: String,
    colors: Option<[String; 4]>,
    area: f64,
    // Potential (V), measured current (A), log10(|j| / (mA cm^-2)).
    measured: Vec<[f64; 3]>,
    // Slope, intercept, R², count, lower and upper potential (V).
    fits: [[f64; 6]; 2],
    // Potential (V), log10(|j| / (mA cm^-2)), density (mA cm^-2).
    cross: [f64; 3],
}

fn limits(lo: f64, hi: f64, divisions: f64) -> Result<[f64; 3], String> {
    let ideal = (hi - lo) / divisions;
    if !ideal.is_finite() || ideal <= 0. {
        return Err("Invalid Tafel graph range".into());
    }
    let power = 10f64.powf(ideal.log10().floor());
    let step = [1., 2., 2.5, 5., 10.]
        .iter()
        .map(|x| x * power)
        .find(|s| *s >= ideal && s.is_finite())
        .ok_or("Invalid Tafel step")?;
    let a = (lo / step).floor() * step;
    let b = (hi / step).ceil() * step;
    if !a.is_finite() || !b.is_finite() || a >= b {
        return Err("Invalid Tafel bounds".into());
    }
    Ok([a, b, step])
}

fn display_label(source: &str) -> String {
    let stem = Path::new(source)
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("Sample");
    let s = stem
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .replace('\\', "＼")
        .replace('(', "（")
        .replace(')', "）")
        .replace('%', "％")
        .replace('$', "＄");
    if s.chars().count() > 16 {
        s.chars().take(15).chain(['…']).collect()
    } else if s.is_empty() {
        "Sample".to_owned()
    } else {
        s
    }
}

// Equivalent to the classic annotation format .3g. Full precision is retained
// in the book irrespective of the three significant digits shown on the graph.
fn annotation(v: f64) -> String {
    let sci = format!("{v:.2e}");
    let (digits, exponent) = sci.split_once('e').unwrap();
    let exponent: i32 = exponent.parse().unwrap();
    fn trim(s: &str) -> &str {
        if s.contains('.') {
            s.trim_end_matches('0').trim_end_matches('.')
        } else {
            s
        }
    }
    if !(-4..3).contains(&exponent) {
        format!("{}e{:+03}", trim(digits), exponent)
    } else {
        trim(&format!("{:.*}", (2 - exponent) as usize, v)).to_string()
    }
}
fn column(folder: &Path, prefix: &str, index: usize, values: &[f64]) -> Result<(), String> {
    let mut bytes = Vec::with_capacity(values.len() * 8);
    for v in values {
        bytes.extend_from_slice(&v.to_le_bytes());
    }
    fs::write(folder.join(format!("{prefix}{index}.bin")), bytes).map_err(|e| e.to_string())
}
fn same(a: f64, b: f64) -> bool {
    a.is_finite() && b.is_finite() && (a - b).abs() <= 1e-12 * a.abs().max(b.abs()).max(1.0)
}

fn prepare(data: Input, folder: &Path) -> Result<Value, String> {
    let Input {
        source,
        colors,
        area,
        measured,
        fits,
        cross,
    } = data;
    if let Some(palette) = &colors {
        if palette.iter().any(|c| {
            c.len() != 7
                || !c.starts_with('#')
                || !c.as_bytes()[1..].iter().all(u8::is_ascii_hexdigit)
        }) {
            return Err("Invalid Origin palette".into());
        }
    }
    let [potential, log, density] = cross;
    if source.trim().is_empty()
        || source.chars().any(char::is_control)
        || source.len() > 4096
        || area <= 0.
        || !area.is_finite()
        || measured.len() < 3
        || density <= 0.
        || !cross.iter().all(|v| v.is_finite())
        || !same(density.log10(), log)
    {
        return Err("Invalid Tafel result / Tafel 结果无效".into());
    }
    let mut curve: [Vec<f64>; 13] = Default::default();
    let mut obs: [Vec<f64>; 4] = Default::default();
    let mut results = vec![
        json!(["Source file", source, ""]),
        json!(["Electrode area", area, "cm^2"]),
        json!(["Corrosion potential", potential, "V"]),
        json!(["Corrosion current density", density, "mA/cm^2"]),
        json!(["log10(|j_corr| / (mA cm^-2))", log, ""]),
        json!(["Accepted data points", measured.len(), ""]),
    ];
    let (mut fit_left, mut fit_right) = (potential, potential);
    let (mut fit_bottom, mut fit_top) = (log, log);
    let mut branches = Vec::new();
    for [x, current, y] in &measured {
        if !x.is_finite()
            || !current.is_finite()
            || !same((current.abs() * 1000. / area).log10(), *y)
        {
            return Err(
                "Current density and applied area disagree / 电流、面积与密度不一致".into(),
            );
        }
        curve[0].push(*x);
        curve[1].push(*y);
        curve[6].push(*current);
    }
    curve[7].push(potential);
    curve[8].push(log);
    for (i, [slope, intercept, r2, count, lo, hi]) in fits.into_iter().enumerate() {
        if lo >= hi
            || !fits[i].iter().all(|v| v.is_finite())
            || count < 3.
            || !same(slope * potential + intercept, log)
        {
            return Err("Inconsistent fitted branch / 拟合支路与交点不符".into());
        }
        for [x, _, y] in &measured {
            if (lo..=hi).contains(x) {
                obs[i * 2].push(*x);
                obs[i * 2 + 1].push(*y);
                fit_bottom = fit_bottom.min(*y);
                fit_top = fit_top.max(*y);
            }
        }
        if count != obs[i * 2].len() as f64 {
            return Err("Selected point count mismatch / 拟合选区点数不符".into());
        }
        let ys = [slope * lo + intercept, slope * hi + intercept];
        let upper = ys[0].max(ys[1]);
        fit_left = fit_left.min(lo);
        fit_right = fit_right.max(hi);
        fit_bottom = fit_bottom.min(ys[0].min(ys[1]));
        fit_top = fit_top.max(upper);
        curve[2 + i * 2] = vec![lo, hi];
        curve[3 + i * 2] = ys.to_vec();
        let near = potential.clamp(lo, hi);
        let extra = if near == potential {
            [f64::NAN; 2]
        } else {
            [near.min(potential), near.max(potential)]
        };
        curve[9 + i * 2] = extra.to_vec();
        curve[10 + i * 2] = extra.map(|x| slope * x + intercept).to_vec();
        let name = ["Cathodic", "Anodic"][i];
        for (label, value, unit) in [
            ("range start", lo, "V"),
            ("range end", hi, "V"),
            ("slope", slope, "decade/V"),
            ("intercept", intercept, ""),
            ("R squared", r2, ""),
            ("point count", count, ""),
        ] {
            results.push(json!([format!("{name} {label}"), value, unit]));
        }
        branches.push(json!({"lo":lo,"hi":hi,"upper":upper}));
    }
    // The reference template has [-0.3, 0.3] V and [-3, 2] decades.
    // As in the classic exporter, reuse those scales when they cover the view.
    let left = measured[0][0].min(measured.last().unwrap()[0]);
    let right = measured[0][0].max(measured.last().unwrap()[0]);
    let mx = if left > -0.3 || right < 0.3 || potential <= -0.3 || potential >= 0.3 {
        limits(left, right, 5.)?
    } else {
        [-0.3, 0.3, 0.1]
    };
    let (mut low, mut high) = (f64::INFINITY, f64::NEG_INFINITY);
    for [x, _, y] in &measured {
        if (mx[0]..=mx[1]).contains(x) {
            low = low.min(*y);
            high = high.max(*y);
        }
    }
    let my = if low >= -3. && low < high && high <= 2. {
        [-3., 2., 1.]
    } else {
        limits(low, high, 5.)?
    };
    let pad = (fit_right - fit_left) * 0.07;
    let span = fit_top - fit_bottom;
    let fx = limits(fit_left - pad, fit_right + pad, 6.)?;
    let fy = limits(fit_bottom - 0.46 * span, fit_top + 0.20 * span, 6.)?;
    let style: Value = serde_json::from_str(
        include_str!("../../templates/ThesisTafelStyle.json").trim_start_matches('\u{feff}'),
    )
    .map_err(|e| e.to_string())?;
    fs::write(
        folder.join("Template.opju"),
        include_bytes!("../../templates/TafelOrigin.opju"),
    )
    .map_err(|e| e.to_string())?;
    for (i, col) in curve.iter().enumerate() {
        column(folder, "c", i, col)?;
    }
    for (i, col) in obs.iter().enumerate() {
        column(folder, "o", i, col)?;
    }
    let mut numbers = Vec::with_capacity(17 * 8);
    for row in results.iter().skip(1) {
        numbers.extend_from_slice(
            &row[1]
                .as_f64()
                .ok_or("Invalid Tafel results")?
                .to_le_bytes(),
        );
    }
    fs::write(folder.join("results.bin"), numbers).map_err(|e| e.to_string())?;
    Ok(
        json!({"target":folder.join("Graph.opju"),"style":style,"source":source,"colors":colors,
        "sample":display_label(&source),"area":area,"counts":curve.each_ref().map(Vec::len),
        "observations":obs.each_ref().map(Vec::len),"measured":([mx,my].concat()),"fit":([fx,fy].concat()),
        "branches":branches,"cross":cross,"annotation":[annotation(density),annotation(potential).replace('-', "−")],
        "results":results}),
    )
}

pub fn export(path: &Path, payload: &[u8]) -> Result<(), String> {
    crate::origin::check_target(path)?;
    let data: Input = serde_json::from_slice(payload).map_err(|e| e.to_string())?;
    let guard = crate::project::temporary()?;
    let request = prepare(data, &guard.0)?;
    crate::origin::render(
        path,
        &guard.0,
        &request,
        include_str!("tafel_origin.ps1"),
        2800,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    fn example() -> Input {
        Input {
            source: "Synthetic(1).txt".into(),
            colors: None,
            area: 1.,
            measured: (-3..=3)
                .map(|i| {
                    let x = i as f64 / 10.;
                    [x, 10f64.powf(x.abs()) / 1000., x.abs()]
                })
                .collect(),
            fits: [[-1., 0., 1., 4., -0.3, 0.], [1., 0., 1., 3., 0.1, 0.3]],
            cross: [0., 0., 1.],
        }
    }
    #[test]
    fn extrapolation_is_distinct_and_empty_if_intersection_is_in_fit() {
        let guard = crate::project::temporary().unwrap();
        let meta = prepare(example(), &guard.0).unwrap();
        assert_eq!(meta["sample"], "Synthetic（1）");
        assert_eq!(meta["observations"], json!([4, 4, 3, 3]));
        assert_eq!(meta["results"].as_array().unwrap().len(), 18);
        let col = |k: &str| {
            fs::read(guard.0.join(k))
                .unwrap()
                .chunks_exact(8)
                .map(|v| f64::from_le_bytes(v.try_into().unwrap()))
                .collect::<Vec<_>>()
        };
        assert!(col("c9.bin").iter().all(|v| v.is_nan()));
        assert_eq!(col("c11.bin"), [0., 0.1]);
        assert_eq!(col("results.bin").len(), 17);
    }
    #[test]
    fn inconsistent_counts_or_wrong_applied_area_do_not_export() {
        let guard = crate::project::temporary().unwrap();
        let mut input = example();
        input.fits[0][3] += 1.;
        assert!(prepare(input, &guard.0).is_err());
        let mut input = example();
        input.area = 2.;
        assert!(prepare(input, &guard.0).is_err());
        assert!(!guard.0.join("Graph.opju").exists());
    }
    #[test]
    fn annotation_uses_three_significant_figures() {
        assert_eq!(annotation(-0.11169), "-0.112");
        assert_eq!(annotation(1.00025e-8), "1e-08");
        assert_eq!(annotation(2.3456), "2.35");
        assert_eq!(annotation(0.), "0");
    }
}
