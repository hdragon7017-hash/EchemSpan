//! LAND constant-current decoder, half-cell pairing, CE and voltage profiles.
use serde::Serialize;
use serde_json::json;
use std::{fs::File, io::Read, path::Path};

#[derive(Serialize, Debug)]
pub struct Step {
    pub number: usize,
    pub program_step: u32,
    pub cycle_marker: u32,
    pub plating: bool,
    pub current_ma: f64,
    pub capacity_mah: Vec<f64>,
    pub voltage_v: Vec<f64>,
    pub duration_s: f64,
    pub issue: &'static str,
}
#[derive(Clone, Copy)]
struct Sample {
    clock: u32,
    voltage: i16,
    current: i16,
    capacity: f32,
}
#[derive(Clone, Copy)]
struct Active {
    plating: bool,
    program: u32,
    marker: u32,
    scale: f64,
}
fn u32_at(data: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(data[at..at + 4].try_into().unwrap())
}
fn sample(data: &[u8], at: usize) -> Sample {
    Sample {
        clock: u32_at(data, at),
        voltage: i16::from_le_bytes(data[at + 4..at + 6].try_into().unwrap()),
        current: i16::from_le_bytes(data[at + 6..at + 8].try_into().unwrap()),
        capacity: f32::from_le_bytes(data[at + 8..at + 12].try_into().unwrap()),
    }
}
fn median(v: &mut [f64]) -> f64 {
    if v.is_empty() {
        return 0.0;
    }
    v.sort_by(f64::total_cmp);
    let n = v.len();
    if n % 2 == 1 {
        v[n / 2]
    } else {
        (v[n / 2 - 1] + v[n / 2]) / 2.
    }
}
fn finish(
    active: Active,
    data: &[Sample],
    number: usize,
    closed: bool,
    voltage_range: f64,
) -> Step {
    let mut currents: Vec<f64> = data
        .iter()
        .map(|p| (p.current as f64).abs() * (active.scale / 32256.))
        .collect();
    let capacity: Vec<f64> = data.iter().map(|p| p.capacity as f64 * 1000.).collect();
    let voltage: Vec<f64> = data
        .iter()
        .map(|p| p.voltage as f64 * (voltage_range / 32256.))
        .collect();
    let mut ratios = Vec::new();
    let mut invalid = false;
    for (i, p) in data.iter().enumerate() {
        invalid |=
            !capacity[i].is_finite() || capacity[i] < 0. || voltage[i].abs() > voltage_range * 1.02;
        if i + 1 < data.len() {
            let n = data[i + 1];
            let dt = (n.clock as i64 - p.clock as i64) as f64 * 0.01;
            let delta = capacity[i + 1] - capacity[i];
            invalid |= delta < -1e-7
                || dt < 0.
                || (p.current as i32) * (if active.plating { -1 } else { 1 }) < 0;
            let expected =
                ((p.current as f64 + n.current as f64) * (active.scale / 32256.)).abs() * 0.5 * dt
                    / 3600.;
            if expected > 1e-7 && delta > 0. {
                ratios.push(delta / expected);
            }
        }
    }
    if ratios.len() >= 3 {
        let m = median(&mut ratios);
        invalid |= !(0.97..=1.03).contains(&m);
    }
    let issue = if data.is_empty() {
        "empty"
    } else if invalid {
        "invalid"
    } else if !closed {
        "unfinished"
    } else {
        ""
    };
    Step {
        number,
        program_step: active.program,
        cycle_marker: active.marker,
        plating: active.plating,
        current_ma: median(&mut currents),
        capacity_mah: capacity,
        voltage_v: voltage,
        duration_s: data
            .last()
            .zip(data.first())
            .map_or(0., |(a, b)| (a.clock as i64 - b.clock as i64) as f64 * 0.01),
        issue,
    }
}
// Preserve bytes exactly, but stop oversized or growing inputs before allocation.
pub(crate) fn read_cex(path: &Path) -> Result<Vec<u8>, String> {
    const LIMIT: u64 = 1024 * 1024 * 1024;
    let file = File::open(path).map_err(|e| e.to_string())?;
    let meta = file.metadata().map_err(|e| e.to_string())?;
    if !meta.is_file() || meta.len() > LIMIT {
        return Err("CEX exceeds 1 GiB read limit / CEX 超过 1 GiB 读取上限".into());
    }
    let bytes = read_cex_limited(file, meta.len())?;
    if bytes.len() as u64 != meta.len() { return Err("CEX changed during read / 读取时文件已变化".into()); }
    crate::source::observe(path, &bytes);
    Ok(bytes)
}
fn read_cex_limited<R: Read>(reader: R, limit: u64) -> Result<Vec<u8>, String> {
    let mut data = Vec::new();
    data.try_reserve_exact(limit as usize + 1).map_err(|_| "Insufficient memory / 可用内存不足")?;
    reader.take(limit.saturating_add(1)).read_to_end(&mut data).map_err(|e| e.to_string())?;
    if data.len() as u64 > limit {
        return Err("CEX changed during read / 读取时文件已变化".into());
    }
    Ok(data)
}
pub fn decode(path: &Path) -> Result<Vec<Step>, String> {
    let data = read_cex(path)?;
    if data.len() < 80
        || data.len() % 16 != 0
        || !data.starts_with(&[0x10, 0x11, 0x09, 0x88, 1, 0, 4, 0])
        || !matches!(&data[24..28], [5, 0xe0, 0x0a, 0xc0] | [6, 0xe0, 0x0a, 0xc0])
    {
        return Err("Unsupported or incomplete CEX header".into());
    }
    let mut steps = Vec::new();
    let mut active: Option<Active> = None;
    let mut marker: Option<(u32, u32, u32)> = None;
    let mut points = Vec::new();
    let mut offset = 64;
    while offset < data.len() {
        let signature = u32_at(&data, offset);
        if signature < 0xffff0000 {
            if active.is_some() {
                points.push(sample(&data, offset));
            }
            offset += 16;
            continue;
        }
        let key = u32_at(&data, offset + 4);
        let value = u32_at(&data, offset + 8);
        let state = u32_at(&data, offset + 12);
        if signature == 0xffffaaaa {
            let size = (key >> 16) as usize;
            let end = offset.checked_add(16 + size).ok_or("Invalid block")?;
            if size % 16 != 0
                || end.checked_add(16).is_none_or(|n| n > data.len())
                || [
                    u32_at(&data, end),
                    u32_at(&data, end + 4),
                    u32_at(&data, end + 8),
                    u32_at(&data, end + 12),
                ] != [0xffffbbbb, key, value, state]
            {
                return Err(format!("Incomplete CEX block at {offset}"));
            }
            offset = end + 16;
            continue;
        }
        let kind = key & 0xffff;
        if !matches!(signature, 0xffffcccc | 0xffffcccd)
            || !matches!(kind, 0x22 | 0x33 | 0x44 | 0x88 | 0xb1 | 0xb2)
        {
            return Err(format!("Unsupported CEX record at {offset}"));
        }
        if kind == 0x44 {
            marker = Some((state >> 16, state & 0x7fff, value));
        }
        if kind == 0x22 {
            if let Some(a) = active.take() {
                steps.push(finish(a, &points, steps.len() + 1, true, data[24] as f64));
                points.clear();
            }
            let mode = value & 0xff;
            if mode != 0x70 {
                let scale = match (value >> 8) & 0xff {
                    5 => 1.,
                    4 => 10.,
                    _ => return Err(format!("Unsupported CEX range at {offset}")),
                };
                let (cycle, program, direction) =
                    marker.ok_or_else(|| format!("Missing CEX cycle marker at {offset}"))?;
                if !matches!(mode, 2 | 3) || direction != u32::from(mode == 2) {
                    return Err(format!("Invalid CEX direction at {offset}"));
                }
                active = Some(Active {
                    plating: mode == 2,
                    program,
                    marker: cycle,
                    scale,
                });
                marker = None;
            }
        }
        offset += 16;
    }
    if let Some(a) = active {
        steps.push(finish(a, &points, steps.len() + 1, false, data[24] as f64));
    }
    if steps.is_empty() {
        return Err("No supported CEX steps".into());
    }
    Ok(steps)
}
// Match _read_land_cex(include_frame=True). A rejected step remains in
// the cycle audit, but its samples never enter the paired profile frame.
fn profile_step(step: &Step) -> bool {
    step.issue.is_empty()
        && step.capacity_mah.len() >= 2
        && step.capacity_mah.len() == step.voltage_v.len()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    #[test]
    fn bounded_cex_read_accepts_boundary_and_rejects_excess() {
        assert_eq!(read_cex_limited(&b"abc"[..], 3).unwrap(), b"abc");
        assert!(read_cex_limited(&b"abcd"[..], 3).is_err());
        assert!(read_cex_limited(std::io::repeat(0), 16).is_err());
    }
    #[test]
    fn profiles_require_usable_steps_even_with_many_samples() {
        let mut s = Step {
            number: 1,
            program_step: 1,
            cycle_marker: 1,
            plating: true,
            current_ma: 1.,
            capacity_mah: vec![0., 0.1],
            voltage_v: vec![1., 2.],
            duration_s: 1.,
            issue: "",
        };
        assert!(profile_step(&s));
        for reason in ["invalid", "unfinished", "empty"] {
            s.issue = reason;
            assert!(!profile_step(&s));
        }
        s.issue = "";
        s.voltage_v.pop();
        assert!(!profile_step(&s));
        s.capacity_mah.pop();
        assert!(!profile_step(&s));
    }
    #[test]
    fn rejects_incomplete() {
        let p = std::env::temp_dir().join(format!("cex-{}", std::process::id()));
        fs::write(&p, [0; 80]).unwrap();
        assert!(decode(&p).is_err());
        fs::remove_file(p).unwrap();
    }
}

fn measure(
    d: Option<&Step>,
    c: Option<&Step>,
    ce: f64,
    area: f64,
) -> (
    Option<f64>,
    Option<f64>,
    Option<f64>,
    Option<f64>,
    Option<f64>,
    &'static str,
) {
    if !ce.is_finite() || !d.is_some_and(profile_step) || !c.is_some_and(profile_step) {
        return (None, None, None, None, None, "Incomplete cycle");
    }
    fn branch(r: &Step, area: f64) -> Option<(Vec<f64>, Vec<f64>, Vec<f64>)> {
        if r.capacity_mah.len() < 3 || !r.issue.is_empty() {
            return None;
        }
        let first = r.capacity_mah[0];
        let q: Vec<f64> = r.capacity_mah.iter().map(|p| (p - first) / area).collect();
        let v: Vec<f64> = r.voltage_v.iter().map(|p| p * 1000.).collect();
        let end = *q.last()?;
        if end <= 0. || !end.is_finite() {
            return None;
        }
        let mut max = f64::NEG_INFINITY;
        let f = q
            .iter()
            .map(|x| {
                max = max.max(*x);
                (max / end).min(1.)
            })
            .collect();
        Some((q, v, f))
    }
    fn plateau(a: &Option<(Vec<f64>, Vec<f64>, Vec<f64>)>) -> Option<f64> {
        let (_, v, f) = a.as_ref()?;
        let mut x: Vec<_> = v
            .iter()
            .zip(f)
            .filter(|(_, f)| **f >= 0.5 && **f <= 0.75)
            .map(|(v, _)| *v)
            .collect();
        if x.len() < 3 {
            None
        } else {
            Some(median(&mut x))
        }
    }
    fn dip(a: &Option<(Vec<f64>, Vec<f64>, Vec<f64>)>, p: Option<f64>) -> Option<(f64, f64)> {
        let (q, v, f) = a.as_ref()?;
        let p = p?;
        let end = f.partition_point(|x| *x <= 0.75);
        if end == 0 {
            return None;
        }
        let mut ix = vec![0];
        for i in 1..end {
            if v[i] != v[i - 1] {
                ix.push(i);
            }
        }
        if ix.len() < 3 {
            return None;
        }
        let mut left = vec![0.; ix.len()];
        let mut right = left.clone();
        let mut max = f64::NEG_INFINITY;
        for (i, &j) in ix.iter().enumerate() {
            max = max.max(v[j]);
            left[i] = max;
        }
        max = f64::NEG_INFINITY;
        for (i, &j) in ix.iter().enumerate().rev() {
            max = max.max(v[j]);
            right[i] = max;
        }
        let mut best = None;
        for i in 1..ix.len() - 1 {
            let j = ix[i];
            if v[j] < v[ix[i - 1]]
                && v[j] < v[ix[i + 1]]
                && left[i - 1].min(right[i + 1]) - v[j] >= 0.5
                && f[j] <= 0.35
                && v[j] < 0.
                && p - v[j] >= 0.5
                && best.is_none_or(|x: usize| v[j] < v[x])
            {
                best = Some(j);
            }
        }
        best.map(|i| (v[i], q[i]))
    }
    let d = d.and_then(|r| branch(r, area));
    let c = c.and_then(|r| branch(r, area));
    let a = plateau(&d);
    let b = plateau(&c);
    let trough = dip(&d, a);
    let issue = if a.is_none() || b.is_none() {
        "Insufficient plateau samples"
    } else if trough.is_none() {
        "No resolved early dip"
    } else {
        ""
    };
    (
        a,
        b,
        trough.map(|x| a.unwrap() - x.0),
        trough.map(|x| x.0),
        trough.map(|x| x.1),
        issue,
    )
}

pub fn analyze(
    route: &str,
    path: &Path,
    opts: &serde_json::Value,
    en: bool,
) -> Result<serde_json::Value, String> {
    if !matches!(route, "long_ce" | "cycle_profiles") {
        return Err("Unsupported CEX method / 请选择支持 CEX 的分析方法".into());
    }
    let steps = decode(path)?;
    let mut pairs: Vec<(Option<&Step>, Option<&Step>, f64)> = Vec::new();
    let mut d: Option<&Step> = None;
    fn add<'a>(
        pairs: &mut Vec<(Option<&'a Step>, Option<&'a Step>, f64)>,
        d: Option<&'a Step>,
        c: Option<&'a Step>,
    ) {
        let mut ce = f64::NAN;
        if let (Some(a), Some(b)) = (d, c) {
            if a.issue.is_empty() && b.issue.is_empty() {
                if let (Some(&dep), Some(&strip)) = (a.capacity_mah.last(), b.capacity_mah.last()) {
                    if dep > 0. {
                        ce = 100. * strip / dep;
                    }
                }
            }
        }
        pairs.push((d, c, ce));
    }
    for step in &steps {
        if step.plating {
            if let Some(previous) = d.take() {
                add(&mut pairs, Some(previous), None)
            }
            d = Some(step);
        } else {
            if d.is_some_and(|previous| step.cycle_marker != previous.cycle_marker + 1) {
                add(&mut pairs, d.take(), None);
            }
            add(&mut pairs, d.take(), Some(step));
        }
    }
    if d.is_some() {
        add(&mut pairs, d, None)
    }
    if !pairs.iter().any(|p| p.2.is_finite()) {
        return Err("No complete CEX cycle / CEX 没有可核实的完整循环".into());
    }
    let marker = |d: Option<&Step>, c: Option<&Step>| {
        d.map(|s| s.cycle_marker + 1)
            .or(c.map(|s| s.cycle_marker))
            .unwrap()
    };
    if pairs
        .windows(2)
        .any(|w| marker(w[0].0, w[0].1) >= marker(w[1].0, w[1].1))
    {
        return Err("CEX cycle markers repeat / CEX 循环标记重复或回退".into());
    }
    let err = "Confirm CEX activation count / 请手动确认活化圈数";
    let skip = if let Some(value) = opts["activation"].as_u64() {
        usize::try_from(value).map_err(|_| err)?
    } else {
        // Reproduce the classical CEX transition rule. Refuse ambiguous activation.
        let complete: Vec<_> = pairs.iter().filter(|p| p.2.is_finite()).collect();
        let transitions: Vec<_> = (1..complete.len())
            .filter(|&i| {
                let prev = (
                    complete[i - 1].0.unwrap().program_step,
                    complete[i - 1].1.unwrap().program_step,
                );
                let next = (
                    complete[i].0.unwrap().program_step,
                    complete[i].1.unwrap().program_step,
                );
                prev != next
            })
            .collect();
        if transitions.len() != 1 {
            return Err(err.into());
        }
        let n = transitions[0];
        if !(3..=5).contains(&n) || complete.len() < n + 2 || pairs.len() <= n {
            return Err(err.into());
        }
        let initial = (
            complete[0].0.unwrap().program_step,
            complete[0].1.unwrap().program_step,
        );
        let formal = (
            complete[n].0.unwrap().program_step,
            complete[n].1.unwrap().program_step,
        );
        if formal.0.min(formal.1) <= initial.0.max(initial.1)
            || !pairs[..n].iter().all(|p| p.2.is_finite())
            || !pairs[..=n]
                .iter()
                .enumerate()
                .all(|(i, p)| marker(p.0, p.1) as usize == i + 1)
            || !complete[..n].iter().all(|p| {
                p.0.unwrap()
                    .voltage_v
                    .last()
                    .is_some_and(|v| (v - 0.01).abs() < 0.002)
            })
        {
            return Err(err.into());
        }
        let durations: Vec<_> = complete[n..complete.len().min(n + 3)]
            .iter()
            .map(|p| p.0.unwrap().duration_s)
            .collect();
        let low = durations.iter().copied().fold(f64::INFINITY, f64::min);
        let high = durations.iter().copied().fold(f64::NEG_INFINITY, f64::max);
        if low <= 0. || high - low >= 0.5_f64.max(0.001 * high) {
            return Err(err.into());
        }
        n
    };
    let ids: Vec<_> = pairs
        .iter()
        .map(|(d, c, _)| {
            d.map(|s| s.cycle_marker + 1)
                .or(c.map(|s| s.cycle_marker))
                .unwrap() as i64
        })
        .collect();
    let valid: Vec<_> = pairs.iter().map(|p| u8::from(p.2.is_finite())).collect();
    let mut numbers = vec![0i64; pairs.len()];
    let mut start = 0;
    if unsafe {
        crate::cycling::es_half_formal(
            ids.as_ptr(),
            valid.as_ptr(),
            ids.len(),
            skip,
            numbers.as_mut_ptr(),
            &mut start,
        )
    } != 0
        || start >= pairs.len()
    {
        return Err(err.into());
    }
    let mut x = Vec::new();
    let mut y = Vec::new();
    let mut audit = vec![];
    let mut curves = vec![];
    let detailed = opts["_audit"] == true;
    let mut raw_branches = vec![];
    let selected = crate::half_workspace::selected_cycles(opts, route)?;
    let mut profiles = crate::half_workspace::ProfileSelection::default();
    let mut omitted = vec![];
    let mut over_rows = vec![];
    let mut over_x = vec![];
    let mut over_a = vec![];
    let mut over_b = vec![];
    let mut over_n = vec![];
    let diameter = opts["diameter"].as_f64().unwrap_or(12.);
    let area = std::f64::consts::PI * (diameter / 20.).powi(2);
    if diameter <= 0. || diameter > 1000. || area == 0. {
        return Err("Invalid diameter / 直径无效".into());
    }
    let (from, to) = crate::half_workspace::profile_bounds(opts, route)?;
    if route == "cycle_profiles"
        && !numbers[..pairs.len() - start]
            .iter()
            .any(|n| *n >= from && *n <= to)
    {
        return Err("No paired curves / 所选区间没有配对曲线".into());
    }
    if route == "cycle_profiles" {
        for (k, &(d, c, ce)) in pairs.iter().enumerate().take(start) {
            let (a, b, n, dip, capacity, issue) = measure(d, c, ce, area);
            over_rows.push(json!([
                if en { "Activation" } else { "活化" },
                k + 1,
                ids[k],
                a,
                b,
                n,
                dip,
                capacity,
                issue
            ]));
        }
    }
    for (k, &(d, c, ce)) in pairs.iter().enumerate().skip(start) {
        let number = numbers[k - start];
        audit.push(json!([
            number,
            ids[k],
            d.map(|s| s.number),
            c.map(|s| s.number),
            d.map(|s| s.capacity_mah.last().copied().unwrap_or(f64::NAN)),
            c.map(|s| s.capacity_mah.last().copied().unwrap_or(f64::NAN)),
            ce,
            if !ce.is_finite() {
                "Incomplete / 待核验"
            } else if ce > 100. {
                "Review / 超过 100%"
            } else {
                ""
            }
        ]));
        if ce.is_finite() {
            x.push(number);
            y.push(ce);
        }
        if route == "cycle_profiles" && number >= from && number <= to {
            let (a, b, n, dip, capacity, issue) = measure(d, c, ce, area);
            over_rows.push(json!([
                if en { "Formal" } else { "正式" },
                number,
                ids[k],
                a,
                b,
                n,
                dip,
                capacity,
                issue
            ]));
            over_x.push(number);
            over_a.push(a);
            over_b.push(b);
            over_n.push(n);
            let Some((dep, strip)) = d
                .filter(|s| profile_step(s))
                .zip(c.filter(|s| profile_step(s)))
            else {
                omitted.push(number);
                continue;
            };
            profiles.available(number);
            if selected.as_ref().is_some_and(|set| !set.contains(&number)) {
                continue;
            }
            profiles.included(number);
            for (r, color, label) in [(strip, "#27658b", "Charge"), (dep, "#c46646", "Discharge")] {
                let first = r.capacity_mah[0];
                let xx: Vec<_> = r.capacity_mah.iter().map(|p| (p - first) / area).collect();
                let yy = &r.voltage_v;
                if detailed {
                    raw_branches.push(json!(r.capacity_mah));
                }
                curves.push(json!({"x":xx,"y":yy,"label":if curves.len()<2{label}else{""},"color":color,"width":1.1,"cycle":number}));
            }
        }
    }
    let mut onset = 0;
    unsafe {
        crate::cycling::es_cycle_onset(x.as_ptr(), y.as_ptr(), x.len(), &mut onset);
    }
    let plot = if route == "cycle_profiles" {
        if curves.is_empty() && selected.is_none() {
            return Err("No paired curves / 所选区间没有配对曲线".into());
        }
        json!({"title":if en{"Profiles"}else{"充放电曲线"},"xlabel":"mAh cm⁻²","ylabel":"Voltage (V)","series":curves})
    } else {
        if x.is_empty() {
            return Err("No valid cycles / 无有效循环".into());
        }
        json!({"title":"CE","xlabel":"Cycle","ylabel":"CE (%)","series":[{"label":"CE","marker":"circle","width":0,"radius":2.2,"x":x,"y":y,"color":"#507fa9"}]})
    };
    let mut plots = vec![plot];
    let mut tables = vec![
        json!({"title":if en{"Cycles"}else{"循环记录"},"headers":["Cycle","ID","Dep. step","Strip step","Q dep (mAh)","Q strip (mAh)","CE (%)","Status"],"rows":audit}),
    ];
    if route == "cycle_profiles" {
        plots.push(json!({"title":if en{"Overpotentials"}else{"过电位"},"xlabel":"Cycle","ylabel":"Potential (mV)","series":[
          {"label":if en{"Plating"}else{"沉积平台"},"marker":"circle","width":0,"x":over_x,"y":over_a,"color":"#b55236"},
          {"label":if en{"Stripping"}else{"剥离平台"},"marker":"circle","width":0,"x":over_x,"y":over_b,"color":"#27658b"},
          {"label":if en{"Nucleation"}else{"成核过电位"},"marker":"circle","width":0,"x":over_x,"y":over_n,"color":"#6f538f"}]}));
        tables.push(json!({"title":if en{"Overpotential results"}else{"过电位结果"},"headers":["Phase","Cycle","ID","Plating (mV)","Stripping (mV)","Nucleation (mV)","Dip (mV)","Dip capacity (mAh/cm²)","Status"],"rows":over_rows}));
    }
    let mut params = json!({"activation":skip});
    if route == "cycle_profiles" {
        if let Some(set) = &selected {
            omitted = profiles.omitted(set);
        }
        profiles.apply(&mut params, &omitted);
    } else if !omitted.is_empty() {
        params["omitted"] = json!(omitted);
    }
    let mut result = json!({"params":params,"plots":plots,"tables":tables,
 "metrics":[[if en{"Activation"}else{"活化"},skip,""],[if en{"Valid"}else{"有效圈"},x.len(),""],[if en{"Formal"}else{"正式圈"},audit.len(),""],[if en{"Decline onset"}else{"下降起点"},if onset>0{Some(onset)}else{None},""]]});
    if detailed {
        let records: Vec<_> = pairs
            .iter()
            .enumerate()
            .map(|(k, &(d, c, ce))| {
                json!([
                    if k < start {
                        None
                    } else {
                        Some(numbers[k - start])
                    },
                    ids[k],
                    d.map(|s| s.number),
                    c.map(|s| s.number),
                    d.map(|s| s.program_step),
                    c.map(|s| s.program_step),
                    d.and_then(|s| s.capacity_mah.last()),
                    c.and_then(|s| s.capacity_mah.last()),
                    ce,
                    d.map(|s| s.current_ma.abs())
                ])
            })
            .collect();
        let mut currents: Vec<_> = pairs[start..]
            .iter()
            .filter(|p| p.2.is_finite())
            .filter_map(|p| p.0.map(|s| s.current_ma))
            .collect();
        let current = (!currents.is_empty() && opts["activation"].is_null())
            .then(|| crate::analysis::median(&mut currents));
        result["audit"] =
            json!({"records":records,"raw":raw_branches,"area":area,"programCurrent":current});
    }
    Ok(result)
}
