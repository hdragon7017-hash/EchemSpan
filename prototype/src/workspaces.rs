use serde_json::{json, Value};
use std::{io::Write, path::Path};

fn upper(value: f64, minimum: f64) -> f64 {
    let step = (value / 7.).max(minimum);
    let base = 10_f64.powf(step.log10().floor());
    let gap = [1., 2., 2.5, 3., 5., 6., 10.]
        .into_iter()
        .map(|v| v * base)
        .find(|v| *v >= step)
        .unwrap_or(step);
    (value / gap).ceil() * gap
}

fn symmetric(path: &Path, en: bool, detailed: bool) -> Result<Value, String> {
    let t = if path
        .extension()
        .is_some_and(|s| s.eq_ignore_ascii_case("cex"))
    {
        crate::cex_symmetric::analyze(path)?
    } else {
        crate::analysis::analyze_workspace(path)?
    };
    if t.x.len() < 2 || t.x.len() != t.y.len() || t.x.last().is_some_and(|v| *v <= 0.) {
        return Err("Invalid time series".into());
    }
    let time = *t.x.last().ok_or("Empty trace")?;
    let peak = t.y.iter().map(|v| v.abs()).fold(0., f64::max);
    let bound = if peak <= 100. {
        100.
    } else if peak <= 150. {
        150.
    } else {
        upper(peak, 50.)
    };
    let mut plots = vec![
        json!({"title":if en{"Voltage"}else{"时间–电压"},"xlabel":"Time (h)","ylabel":"Voltage (mV)",
 "limits":[0.,upper(time.max(0.01),0.),-bound,bound],"series":[{"label":"V","x":t.x,"y":t.y,"color":"#5084ac","width":1.1}]}),
    ];
    let mut rows = vec![];
    let mut x = vec![];
    let mut y = vec![];
    for c in &t.cycles {
        let v = (c.first - c.reverse).abs() / 2.;
        rows.push(json!([
            c.number, c.stage, c.time, c.current, c.first, c.reverse, v
        ]));
        x.push(c.number);
        y.push(v);
    }
    let mut stages = vec![];
    let mut alerts = vec![];
    let mut start = 0;
    while start < t.cycles.len() {
        let first = &t.cycles[start];
        let end = start + t.cycles[start..].partition_point(|c| c.stage == first.stage);
        let mut currents: Vec<_> = t.cycles[start..end]
            .iter()
            .filter_map(|c| c.current)
            .collect();
        let current = if currents.is_empty() {
            None
        } else {
            Some(crate::analysis::median(&mut currents))
        };
        let values = &y[start..end];
        let avg = values.iter().sum::<f64>() / (end - start) as f64;
        stages.push(json!([
            first.stage,
            first.number,
            x[end - 1],
            end - start,
            current,
            avg,
            crate::analysis::median(&mut values.to_vec())
        ]));
        if end - start >= 8 && x[start + 4] - x[start] == 4 {
            let reference = crate::analysis::median(&mut values[..5].to_vec());
            if reference >= 1. {
                for high in [false, true] {
                    if let Some(i) = (start + 5..end - 2).find(|&i| {
                        x[i + 2] - x[i] == 2
                            && y[i..i + 3].iter().all(|v| {
                                if high {
                                    *v >= reference * 2.
                                } else {
                                    *v <= reference * 0.25
                                }
                            })
                    }) {
                        alerts.push(json!([
                            first.stage,
                            x[i],
                            t.cycles[i].time,
                            if high { "High" } else { "Low" },
                            reference,
                            y[i]
                        ]));
                    }
                }
            }
        }
        start = end;
    }
    alerts.sort_by_key(|r| r[1].as_u64());
    if !x.is_empty() {
        plots.push(json!({"title":if en{"Polarization"}else{"逐圈极化"},"xlabel":"Cycle","ylabel":"Polarization (mV)",
 "limits":[0.,upper(*x.last().unwrap() as f64,1.),0.,upper(y.iter().copied().fold(1.,f64::max),0.)],
 "series":[{"label":"ΔV / 2","x":x,"y":y,"color":"#5084ac","width":1.3}]}));
    }
    let mut result = json!({"plots":plots,"metrics":[[if en{"Duration"}else{"时长"},time,"h"],[if en{"Cycles"}else{"循环数"},x.len(),""],[if en{"Skipped"}else{"跳过"},t.skipped,""],[if en{"Stages"}else{"阶段"},stages.len(),""]],
 "tables":[{"title":if en{"Cycles"}else{"极化明细"},"headers":["Cycle","Stage","Time (h)","I (mA)","V1 (mV)","V2 (mV)","Polarization (mV)"],"rows":rows},
 {"title":if en{"Stages"}else{"阶段统计"},"headers":["Stage","Start","End","N","I (mA)","Mean (mV)","Median (mV)"],"rows":stages},
 {"title":if en{"Alerts"}else{"异常标记"},"headers":["Stage","Cycle","Time (h)","Change","Reference (mV)","Value (mV)"],"rows":alerts}]});
    if detailed {
        result["audit"] = json!({"removed":t.audit.0,"preplating":t.audit.1,"omitted":t.audit.2,"corrections":t.audit.3});
    }
    Ok(result)
}

pub fn analyze(route: &str, path: &Path, options: &Value, en: bool) -> Result<Value, String> {
    let ext = path
        .extension()
        .and_then(|v| v.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if route == "tafel_preview" && path.is_file() && matches!(ext.as_str(), "txt" | "csv") {
        return crate::tafel_workspace::preview(path, options, en);
    }
    if route == "long_ce" && matches!(ext.as_str(), "xlsx" | "csv") && path.is_file() {
        return crate::summary::analyze(path, options, en);
    }
    if ext == "cex" && path.is_file() && matches!(route, "long_ce" | "cycle_profiles") {
        return crate::cex::analyze(route, path, options, en);
    }
    if !path.is_file()
        || (if route == "tafel" {
            !matches!(ext.as_str(), "txt" | "csv")
        } else {
            ext != "ndax"
                && !(ext == "cex"
                    && matches!(
                        route,
                        "full_rate" | "full_cycling" | "symmetric_cycle" | "symmetric_rate"
                    ))
        })
    {
        return Err(if en {
            "Select an input supported by this method."
        } else {
            "此分析方法不支持该格式，请核对输入文件与分析方法。"
        }
        .into());
    }
    match route {
        "tafel" => crate::tafel_workspace::analyze(path, options, en),
        "full_cycling" | "full_rate" => {
            crate::full_workspace::analyze(path, options, route == "full_rate", en)
        }
        "long_ce" | "cycle_profiles" | "aurbach" => {
            crate::half_workspace::analyze(path, route, options, en)
        }
        "symmetric_cycle" | "symmetric_rate" => symmetric(path, en, options["_audit"] == true),
        _ => Err("Unknown workspace".into()),
    }
}

pub fn run_cli(args: &[std::ffi::OsString]) {
    let run = || -> Result<(), String> {
        let opts: Value =
            serde_json::from_str(&args[3].to_string_lossy()).map_err(|e| e.to_string())?;
        let data = analyze(
            &args[1].to_string_lossy(),
            Path::new(&args[2]),
            &opts,
            false,
        )?;
        serde_json::to_writer(std::io::stdout().lock(), &data).map_err(|e| e.to_string())
    };
    if let Err(e) = run() {
        let _ = writeln!(std::io::stderr(), "{}", crate::offline::diagnostic(e));
        std::process::exit(1);
    }
}
