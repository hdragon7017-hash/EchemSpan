use serde_json::{json, Value};
use std::collections::HashMap;

fn msg(en: bool, zh: &str, english: &str) -> String {
    if en { english } else { zh }.to_owned()
}
fn num(v: &Value, key: &str) -> Option<f64> {
    v.get(key)
        .and_then(|x| {
            x.as_f64()
                .or_else(|| x.as_str().and_then(|s| s.parse().ok()))
        })
        .filter(|x| x.is_finite())
}
fn text<'a>(v: &'a Value, key: &str) -> &'a str {
    v.get(key).and_then(Value::as_str).unwrap_or("")
}
fn flag(v: &Value, key: &str, default: bool) -> bool {
    v.get(key).and_then(Value::as_bool).unwrap_or(default)
}
fn general(x: f64, precision: usize) -> String {
    if x == 0.0 {
        return if x.is_sign_negative() {
            "-0".into()
        } else {
            "0".into()
        };
    }
    let sci = format!("{:.*e}", precision - 1, x);
    let (mant, ex) = sci.split_once('e').unwrap();
    let exponent: i32 = ex.parse().unwrap();
    if exponent >= -4 && exponent < precision as i32 {
        let decimals = (precision as i32 - 1 - exponent).max(0) as usize;
        let s = format!("{:.*}", decimals, x);
        if s.contains('.') {
            s.trim_end_matches('0').trim_end_matches('.').to_owned()
        } else {
            s
        }
    } else {
        let mant = mant.trim_end_matches('0').trim_end_matches('.');
        format!(
            "{}e{}{:02}",
            mant,
            if exponent < 0 { '-' } else { '+' },
            exponent.abs()
        )
        .replace(' ', "0")
    }
}
// Unicode 15.0 case folds that differ from lowercase (Python unicodedata 15.0).
fn casefold(s: &str) -> String {
    let mut out = String::new();
    for c in s.chars() {
        match c {
            '\u{b5}' => out.push_str("\u{3bc}"),
            '\u{df}' => out.push_str("\u{73}\u{73}"),
            '\u{149}' => out.push_str("\u{2bc}\u{6e}"),
            '\u{17f}' => out.push_str("\u{73}"),
            '\u{1f0}' => out.push_str("\u{6a}\u{30c}"),
            '\u{345}' => out.push_str("\u{3b9}"),
            '\u{390}' => out.push_str("\u{3b9}\u{308}\u{301}"),
            '\u{3b0}' => out.push_str("\u{3c5}\u{308}\u{301}"),
            '\u{3c2}' => out.push_str("\u{3c3}"),
            '\u{3d0}' => out.push_str("\u{3b2}"),
            '\u{3d1}' => out.push_str("\u{3b8}"),
            '\u{3d5}' => out.push_str("\u{3c6}"),
            '\u{3d6}' => out.push_str("\u{3c0}"),
            '\u{3f0}' => out.push_str("\u{3ba}"),
            '\u{3f1}' => out.push_str("\u{3c1}"),
            '\u{3f5}' => out.push_str("\u{3b5}"),
            '\u{587}' => out.push_str("\u{565}\u{582}"),
            '\u{13a0}'..='\u{13f5}' => out.push(c),
            '\u{13f8}'..='\u{13fd}' => out.push(char::from_u32(c as u32 - 8).unwrap()),
            '\u{1c80}' => out.push_str("\u{432}"),
            '\u{1c81}' => out.push_str("\u{434}"),
            '\u{1c82}' => out.push_str("\u{43e}"),
            '\u{1c83}' => out.push_str("\u{441}"),
            '\u{1c84}' => out.push_str("\u{442}"),
            '\u{1c85}' => out.push_str("\u{442}"),
            '\u{1c86}' => out.push_str("\u{44a}"),
            '\u{1c87}' => out.push_str("\u{463}"),
            '\u{1c88}' => out.push_str("\u{a64b}"),
            '\u{1e96}' => out.push_str("\u{68}\u{331}"),
            '\u{1e97}' => out.push_str("\u{74}\u{308}"),
            '\u{1e98}' => out.push_str("\u{77}\u{30a}"),
            '\u{1e99}' => out.push_str("\u{79}\u{30a}"),
            '\u{1e9a}' => out.push_str("\u{61}\u{2be}"),
            '\u{1e9b}' => out.push_str("\u{1e61}"),
            '\u{1e9e}' => out.push_str("\u{73}\u{73}"),
            '\u{1f50}' => out.push_str("\u{3c5}\u{313}"),
            '\u{1f52}' => out.push_str("\u{3c5}\u{313}\u{300}"),
            '\u{1f54}' => out.push_str("\u{3c5}\u{313}\u{301}"),
            '\u{1f56}' => out.push_str("\u{3c5}\u{313}\u{342}"),
            '\u{1f80}' => out.push_str("\u{1f00}\u{3b9}"),
            '\u{1f81}' => out.push_str("\u{1f01}\u{3b9}"),
            '\u{1f82}' => out.push_str("\u{1f02}\u{3b9}"),
            '\u{1f83}' => out.push_str("\u{1f03}\u{3b9}"),
            '\u{1f84}' => out.push_str("\u{1f04}\u{3b9}"),
            '\u{1f85}' => out.push_str("\u{1f05}\u{3b9}"),
            '\u{1f86}' => out.push_str("\u{1f06}\u{3b9}"),
            '\u{1f87}' => out.push_str("\u{1f07}\u{3b9}"),
            '\u{1f88}' => out.push_str("\u{1f00}\u{3b9}"),
            '\u{1f89}' => out.push_str("\u{1f01}\u{3b9}"),
            '\u{1f8a}' => out.push_str("\u{1f02}\u{3b9}"),
            '\u{1f8b}' => out.push_str("\u{1f03}\u{3b9}"),
            '\u{1f8c}' => out.push_str("\u{1f04}\u{3b9}"),
            '\u{1f8d}' => out.push_str("\u{1f05}\u{3b9}"),
            '\u{1f8e}' => out.push_str("\u{1f06}\u{3b9}"),
            '\u{1f8f}' => out.push_str("\u{1f07}\u{3b9}"),
            '\u{1f90}' => out.push_str("\u{1f20}\u{3b9}"),
            '\u{1f91}' => out.push_str("\u{1f21}\u{3b9}"),
            '\u{1f92}' => out.push_str("\u{1f22}\u{3b9}"),
            '\u{1f93}' => out.push_str("\u{1f23}\u{3b9}"),
            '\u{1f94}' => out.push_str("\u{1f24}\u{3b9}"),
            '\u{1f95}' => out.push_str("\u{1f25}\u{3b9}"),
            '\u{1f96}' => out.push_str("\u{1f26}\u{3b9}"),
            '\u{1f97}' => out.push_str("\u{1f27}\u{3b9}"),
            '\u{1f98}' => out.push_str("\u{1f20}\u{3b9}"),
            '\u{1f99}' => out.push_str("\u{1f21}\u{3b9}"),
            '\u{1f9a}' => out.push_str("\u{1f22}\u{3b9}"),
            '\u{1f9b}' => out.push_str("\u{1f23}\u{3b9}"),
            '\u{1f9c}' => out.push_str("\u{1f24}\u{3b9}"),
            '\u{1f9d}' => out.push_str("\u{1f25}\u{3b9}"),
            '\u{1f9e}' => out.push_str("\u{1f26}\u{3b9}"),
            '\u{1f9f}' => out.push_str("\u{1f27}\u{3b9}"),
            '\u{1fa0}' => out.push_str("\u{1f60}\u{3b9}"),
            '\u{1fa1}' => out.push_str("\u{1f61}\u{3b9}"),
            '\u{1fa2}' => out.push_str("\u{1f62}\u{3b9}"),
            '\u{1fa3}' => out.push_str("\u{1f63}\u{3b9}"),
            '\u{1fa4}' => out.push_str("\u{1f64}\u{3b9}"),
            '\u{1fa5}' => out.push_str("\u{1f65}\u{3b9}"),
            '\u{1fa6}' => out.push_str("\u{1f66}\u{3b9}"),
            '\u{1fa7}' => out.push_str("\u{1f67}\u{3b9}"),
            '\u{1fa8}' => out.push_str("\u{1f60}\u{3b9}"),
            '\u{1fa9}' => out.push_str("\u{1f61}\u{3b9}"),
            '\u{1faa}' => out.push_str("\u{1f62}\u{3b9}"),
            '\u{1fab}' => out.push_str("\u{1f63}\u{3b9}"),
            '\u{1fac}' => out.push_str("\u{1f64}\u{3b9}"),
            '\u{1fad}' => out.push_str("\u{1f65}\u{3b9}"),
            '\u{1fae}' => out.push_str("\u{1f66}\u{3b9}"),
            '\u{1faf}' => out.push_str("\u{1f67}\u{3b9}"),
            '\u{1fb2}' => out.push_str("\u{1f70}\u{3b9}"),
            '\u{1fb3}' => out.push_str("\u{3b1}\u{3b9}"),
            '\u{1fb4}' => out.push_str("\u{3ac}\u{3b9}"),
            '\u{1fb6}' => out.push_str("\u{3b1}\u{342}"),
            '\u{1fb7}' => out.push_str("\u{3b1}\u{342}\u{3b9}"),
            '\u{1fbc}' => out.push_str("\u{3b1}\u{3b9}"),
            '\u{1fbe}' => out.push_str("\u{3b9}"),
            '\u{1fc2}' => out.push_str("\u{1f74}\u{3b9}"),
            '\u{1fc3}' => out.push_str("\u{3b7}\u{3b9}"),
            '\u{1fc4}' => out.push_str("\u{3ae}\u{3b9}"),
            '\u{1fc6}' => out.push_str("\u{3b7}\u{342}"),
            '\u{1fc7}' => out.push_str("\u{3b7}\u{342}\u{3b9}"),
            '\u{1fcc}' => out.push_str("\u{3b7}\u{3b9}"),
            '\u{1fd2}' => out.push_str("\u{3b9}\u{308}\u{300}"),
            '\u{1fd3}' => out.push_str("\u{3b9}\u{308}\u{301}"),
            '\u{1fd6}' => out.push_str("\u{3b9}\u{342}"),
            '\u{1fd7}' => out.push_str("\u{3b9}\u{308}\u{342}"),
            '\u{1fe2}' => out.push_str("\u{3c5}\u{308}\u{300}"),
            '\u{1fe3}' => out.push_str("\u{3c5}\u{308}\u{301}"),
            '\u{1fe4}' => out.push_str("\u{3c1}\u{313}"),
            '\u{1fe6}' => out.push_str("\u{3c5}\u{342}"),
            '\u{1fe7}' => out.push_str("\u{3c5}\u{308}\u{342}"),
            '\u{1ff2}' => out.push_str("\u{1f7c}\u{3b9}"),
            '\u{1ff3}' => out.push_str("\u{3c9}\u{3b9}"),
            '\u{1ff4}' => out.push_str("\u{3ce}\u{3b9}"),
            '\u{1ff6}' => out.push_str("\u{3c9}\u{342}"),
            '\u{1ff7}' => out.push_str("\u{3c9}\u{342}\u{3b9}"),
            '\u{1ffc}' => out.push_str("\u{3c9}\u{3b9}"),
            '\u{ab70}'..='\u{abbf}' => out.push(char::from_u32(c as u32 - 38864).unwrap()),
            '\u{fb00}' => out.push_str("\u{66}\u{66}"),
            '\u{fb01}' => out.push_str("\u{66}\u{69}"),
            '\u{fb02}' => out.push_str("\u{66}\u{6c}"),
            '\u{fb03}' => out.push_str("\u{66}\u{66}\u{69}"),
            '\u{fb04}' => out.push_str("\u{66}\u{66}\u{6c}"),
            '\u{fb05}' => out.push_str("\u{73}\u{74}"),
            '\u{fb06}' => out.push_str("\u{73}\u{74}"),
            '\u{fb13}' => out.push_str("\u{574}\u{576}"),
            '\u{fb14}' => out.push_str("\u{574}\u{565}"),
            '\u{fb15}' => out.push_str("\u{574}\u{56b}"),
            '\u{fb16}' => out.push_str("\u{57e}\u{576}"),
            '\u{fb17}' => out.push_str("\u{574}\u{56d}"),
            _ => out.extend(c.to_lowercase()),
        }
    }
    out
}
fn mean(v: &[f64]) -> f64 {
    v.iter().sum::<f64>() / v.len() as f64
}
fn sd(v: &[f64]) -> Option<f64> {
    if v.len() < 2 {
        None
    } else {
        let m = mean(v);
        Some((v.iter().map(|x| (x - m) * (x - m)).sum::<f64>() / (v.len() - 1) as f64).sqrt())
    }
}
fn metric(r: &Value, name: &str) -> Option<f64> {
    match name {
        "density" => num(r, "density_ma_cm2"),
        "log_density" => num(r, "log_density"),
        "potential" => num(r, "potential_v"),
        "beta_anodic" => num(r, "anodic_slope")
            .filter(|x| *x != 0.0)
            .map(|x| 1000.0 / x.abs()),
        "beta_cathodic" => num(r, "cathodic_slope")
            .filter(|x| *x != 0.0)
            .map(|x| 1000.0 / x.abs()),
        _ => None,
    }
    .filter(|x| x.is_finite())
}

pub fn analyze(request: &Value) -> Result<Value, String> {
    let en = flag(request, "en", false);
    let mut settings = json!({"metric":"density","semantic":"exchange","mode":"categorical","x_label":"条件","exclude_low_r_squared":false,"r_squared_threshold":0.95,"log_y":false,"descriptive_regression":false});
    if let Some(s) = request.get("settings").and_then(Value::as_object) {
        for (k, v) in s {
            settings[k] = v.clone();
        }
    }
    let threshold = num(&settings, "r_squared_threshold").unwrap_or(f64::NAN);
    if !(0.0..=1.0).contains(&threshold) {
        return Err(msg(
            en,
            "R² 阈值必须在 0 到 1 之间。",
            "The R² threshold must be between 0 and 1.",
        ));
    }
    let name = text(&settings, "metric");
    if ![
        "density",
        "log_density",
        "potential",
        "beta_anodic",
        "beta_cathodic",
    ]
    .contains(&name)
    {
        return Err("Invalid metric".into());
    }
    let rows = request
        .get("inputs")
        .and_then(Value::as_array)
        .ok_or("inputs must be an array")?;
    let mut included: Vec<Value> = vec![];
    let mut excluded: Vec<Value> = vec![];
    let mut groups: Vec<(String, Option<f64>, Vec<Value>)> = vec![];
    // Canonicalize signed zero, which Python treats as the same dictionary key.
    let mut group_index: HashMap<(String, Option<u64>), usize> = HashMap::new();
    let overflow = || {
        msg(
            en,
            "趋势计算超出有限数值范围。",
            "Trend calculation exceeds the finite numeric range.",
        )
    };
    for row in rows {
        let mut item = row.clone();
        let r = item.get("record").ok_or("Missing record")?.clone();
        if !item.is_object() || !r.is_object() {
            return Err("Invalid input record".into());
        }
        if item.get("include").is_none() {
            item["include"] = json!(true);
        }
        if text(&item, "label").is_empty() {
            item["label"] = json!(text(&r, "sample_name"));
        }
        if text(&item, "group").is_empty() {
            item["group"] = json!(text(&r, "record_id"));
        }
        if item.get("numeric_x").is_none() {
            item["numeric_x"] = Value::Null;
        }
        let group = text(&item, "group").trim().to_string();
        let reason = if !flag(&item, "include", true) {
            if !text(&r, "reason").is_empty() {
                text(&r, "reason").to_owned()
            } else {
                msg(en, "用户未纳入", "Excluded by user")
            }
        } else if group.is_empty() {
            msg(en, "分组不能为空", "Group cannot be empty")
        } else if !text(&r, "reason").is_empty() {
            text(&r, "reason").to_owned()
        } else if flag(&settings, "exclude_low_r_squared", false)
            && ["cathodic_r_squared", "anodic_r_squared"]
                .iter()
                .any(|k| num(&r, k).map_or(true, |x| x < threshold))
        {
            format!(
                "{}{}",
                if en {
                    "Either branch R² < "
                } else {
                    "任一支路 R² < "
                },
                general(threshold, 3)
            )
        } else if metric(&r, name).is_none() {
            msg(
                en,
                "所选指标没有有限数值。",
                "The selected metric has no finite value.",
            )
        } else if text(&settings, "mode") == "numeric" && num(&item, "numeric_x").is_none() {
            msg(en, "数值横轴必须为有限数", "Numeric X must be finite")
        } else {
            String::new()
        };
        if !reason.is_empty() {
            excluded.push(json!([item, reason]));
            continue;
        }
        // Frozen records originate from make_trend_records, which guarantees these fields.
        if num(&r, "density_ma_cm2").filter(|x| *x > 0.0).is_none()
            || num(&r, "log_density").is_none()
        {
            return Err(msg(
                en,
                "趋势记录缺少有效密度。",
                "Trend record lacks valid density.",
            ));
        }
        let x = if text(&settings, "mode") == "numeric" {
            num(&item, "numeric_x")
        } else {
            None
        };
        included.push(item.clone());
        let xbits = x.map(|v| if v == 0.0 { 0 } else { v.to_bits() });
        let index = *group_index
            .entry((group.clone(), xbits))
            .or_insert_with(|| {
                groups.push((group, x, Vec::new()));
                groups.len() - 1
            });
        groups[index].2.push(item);
    }
    if included.is_empty() {
        return Err(msg(en,"没有可用于趋势分析的结果；请检查状态、分组、横轴或 R² 筛选。","No results are available for trend analysis. Check statuses, groups, X values and the R² filter."));
    }
    let mut summaries: Vec<Value> = vec![];
    for (i, (group, x, items)) in groups.iter().enumerate() {
        let mv: Vec<_> = items
            .iter()
            .map(|v| metric(&v["record"], name).unwrap())
            .collect();
        let dv: Vec<_> = items
            .iter()
            .map(|v| num(&v["record"], "density_ma_cm2").unwrap())
            .collect();
        let lv: Vec<_> = items
            .iter()
            .map(|v| num(&v["record"], "log_density").unwrap())
            .collect();
        let dm = mean(&dv);
        let ds = sd(&dv);
        let avg = mean(&mv);
        let msd = sd(&mv);
        let lm = mean(&lv);
        let log_dm = dm.log10();
        let cv = ds.map(|v| v / dm * 100.0);
        if !dm.is_finite()
            || dm <= 0.0
            || !avg.is_finite()
            || !lm.is_finite()
            || !log_dm.is_finite()
            || ds.map_or(false, |v| !v.is_finite())
            || msd.map_or(false, |v| !v.is_finite())
            || cv.map_or(false, |v| !v.is_finite())
        {
            return Err(overflow());
        }
        summaries.push(json!({"key":format!("{}|{}|{}",group,x.map(|v|general(v,15)).unwrap_or_default(),i+1),"group":group,"x":x,"count":items.len(),"mean":avg,"sample_sd":msd,"density_mean":dm,"density_sample_sd":ds,"log_density_mean":lm,"log_of_density_mean":log_dm,"density_cv_percent":cv}));
    }
    let mut keyed: Vec<_> = summaries
        .into_iter()
        .map(|s| (casefold(text(&s, "group")), s))
        .collect();
    keyed.sort_by(|a, b| {
        a.0.cmp(&b.0)
            .then_with(|| {
                num(&a.1, "x")
                    .unwrap_or(f64::NEG_INFINITY)
                    .total_cmp(&num(&b.1, "x").unwrap_or(f64::NEG_INFINITY))
            })
            .then_with(|| text(&a.1, "key").cmp(text(&b.1, "key")))
    });
    let summaries: Vec<Value> = keyed.into_iter().map(|(_, s)| s).collect();
    let mut regressions = vec![];
    if flag(&settings, "descriptive_regression", false) && text(&settings, "mode") == "numeric" {
        let mut by_group: HashMap<&str, usize> = HashMap::new();
        let mut series: Vec<(&str, Vec<&Value>)> = Vec::new();
        for summary in &summaries {
            let group = text(summary, "group");
            let index = *by_group.entry(group).or_insert_with(|| {
                series.push((group, Vec::new()));
                series.len() - 1
            });
            series[index].1.push(summary);
        }
        for (group, rows) in series {
            if rows.len() < 3 {
                continue;
            }
            let xs: Vec<_> = rows.iter().map(|v| num(v, "x").unwrap()).collect();
            let ys: Vec<_> = rows.iter().map(|v| num(v, "mean").unwrap()).collect();
            let xm = mean(&xs);
            let ym = mean(&ys);
            let denom = xs.iter().map(|x| (x - xm).powi(2)).sum::<f64>();
            let numerator = xs
                .iter()
                .zip(&ys)
                .map(|(x, y)| (x - xm) * (y - ym))
                .sum::<f64>();
            if !xm.is_finite()
                || !ym.is_finite()
                || !denom.is_finite()
                || denom == 0.0
                || !numerator.is_finite()
            {
                return Err(overflow());
            }
            let slope = numerator / denom;
            let intercept = ym - slope * xm;
            let total = ys.iter().map(|y| (y - ym).powi(2)).sum::<f64>();
            let residual = xs
                .iter()
                .zip(&ys)
                .map(|(x, y)| (y - (slope * x + intercept)).powi(2))
                .sum::<f64>();
            let r2 = if total == 0.0 {
                1.0
            } else {
                1.0 - residual / total
            };
            if !slope.is_finite()
                || !intercept.is_finite()
                || !total.is_finite()
                || !residual.is_finite()
                || !r2.is_finite()
            {
                return Err(overflow());
            }
            regressions.push(json!({"group":group,"slope":slope,"intercept":intercept,"r_squared":r2,"count":rows.len()}));
        }
    }
    let baseline = request
        .get("baseline_key")
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty());
    let reference = if let Some(key) = baseline {
        Some(
            summaries
                .iter()
                .find(|s| text(s, "key") == key)
                .ok_or_else(|| {
                    msg(
                        en,
                        "所选基准不在当前分析结果中。",
                        "The selected reference is not in the current analysis.",
                    )
                })?["density_mean"]
                .as_f64()
                .unwrap(),
        )
    } else {
        None
    };
    let mut comp = serde_json::Map::new();
    for s in &summaries {
        let ratio = reference.map(|r| s["density_mean"].as_f64().unwrap() / r);
        let corrosion = text(&settings, "semantic") == "corrosion";
        let relative = ratio.map(|v| (v - 1.0) * 100.0);
        let ie = if corrosion {
            ratio.map(|v| (1.0 - v) * 100.0)
        } else {
            None
        };
        let ip = if corrosion {
            ratio.map(|v| 10.0 * (1.0 / v).log10())
        } else {
            None
        };
        if ratio.map_or(false, |v| !v.is_finite() || v <= 0.0)
            || relative.map_or(false, |v| !v.is_finite())
            || ie.map_or(false, |v| !v.is_finite())
            || ip.map_or(false, |v| !v.is_finite())
        {
            return Err(overflow());
        }
        comp.insert(
            text(s, "key").to_owned(),
            json!({"ratio":ratio,"relative_change_percent":relative,"ie_percent":ie,"ip_db":ip}),
        );
    }
    Ok(
        json!({"settings":settings,"included":included,"excluded":excluded,"summaries":summaries,"regressions":regressions,"baseline_key":null,"comparisons":comp}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    fn row(group: &str, x: f64, density: f64) -> Value {
        json!({"record":{"record_id":"id","sample_name":"sample","reason":"","density_ma_cm2":density,"log_density":0.0,"potential_v":1.0,"anodic_slope":1.0,"cathodic_slope":-1.0},"group":group,"numeric_x":x})
    }
    #[test]
    fn grouped_signed_zero_and_spaces() {
        let result = analyze(&json!({"inputs":[row(" 对照 ",0.0,2.0),row("对照",-0.0,4.0)],"settings":{"mode":"numeric"},"baseline_key":"对照|0|1"})).unwrap();
        assert_eq!(result["summaries"][0]["count"], 2);
        assert_eq!(result["comparisons"]["对照|0|1"]["ratio"], 1.0);
    }
    #[test]
    fn rejects_overflow_in_summaries_and_comparisons() {
        assert!(analyze(&json!({"inputs":[row("a",0.0,1e308),row("a",0.0,1e308)]})).is_err());
        assert!(analyze(
            &json!({"inputs":[row("a",0.0,1e-308),row("b",0.0,1e308)],"baseline_key":"a||1"})
        )
        .is_err());
    }
    #[test]
    fn rejects_unrepresentable_regression() {
        assert!(analyze(&json!({"inputs":[row("a",-1e308,1.0),row("a",0.0,2.0),row("a",1e308,3.0)],"settings":{"mode":"numeric","descriptive_regression":true}})).is_err());
    }
    #[test]
    fn malformed_inputs_are_errors() {
        for req in [
            json!(null),
            json!({"inputs":[null]}),
            json!({"inputs":[{"record":null}]}),
            json!({"inputs":[row("a",0.0,1.0)],"settings":{"r_squared_threshold":null}}),
        ] {
            assert!(analyze(&req).is_err());
        }
    }
}
