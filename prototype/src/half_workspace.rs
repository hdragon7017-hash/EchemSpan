use crate::{
    analysis::{self, Program},
    ndax::{self, Point, Step},
};
use serde_json::{json, Value};
use std::{fs::File, path::Path};

fn close(a: f64, b: f64, t: f64) -> bool {
    (a - b).abs() <= t * a.abs().max(b.abs())
}
fn target(p: &Program) -> Result<f64, String> {
    let q = p.current.unwrap_or(0.).abs() * p.duration.unwrap_or(0.) / 3600.;
    if q > 0. && q.is_finite() {
        Ok(q)
    } else {
        Err("Missing programmed current or time / 缺少定时或电流".into())
    }
}
struct Record<'a> {
    step: &'a Step,
    id: i32,
    kind: u32,
    cycle: u32,
    points: &'a [Point],
}
impl Record<'_> {
    fn row(&self, cfg: &Program) -> [f64; 7] {
        let last = &self.points[self.points.len() - 1];
        [
            self.step.current,
            self.step.delta,
            last.fields[0] as f64,
            last.fields[1] as f64,
            cfg.current.unwrap_or(f64::NAN),
            cfg.duration.unwrap_or(f64::NAN),
            cfg.voltage.unwrap_or(f64::NAN),
        ]
    }
}

fn ace(
    program: &[Program],
    rows: &[Record],
    points: &[Point],
    en: bool,
    detailed: bool,
) -> Result<Value, String> {
    let err = "Aurbach protocol incomplete / 工步、电流、容量或截止条件不符合 Aurbach 协议";
    let loops: Vec<_> = program.iter().filter(|s| s.kind == 5).collect();
    if loops.len() != 1 {
        return Err(err.into());
    }
    let lp = loops[0];
    let n = lp.count.ok_or(err)?;
    let cc: Vec<_> = program.iter().filter(|p| matches!(p.kind, 1 | 2)).collect();
    let pre = cc.partition_point(|p| p.id < lp.start);
    if !matches!(pre, 1 | 3)
        || cc.len() != pre + 3
        || lp.start <= 0
        || cc[pre + 1].id >= lp.id
        || cc[pre + 2].id <= lp.id
        || n > rows.len()
        || rows.len() != pre + 2 * n + 1
    {
        return Err(err.into());
    }
    let (res, a, b, last) = (cc[pre - 1], cc[pre], cc[pre + 1], cc[pre + 2]);
    let qc = target(b)?;
    let cutoff = last.voltage.ok_or(err)?;
    if res.kind != b.kind || a.kind == b.kind || a.kind != last.kind || !close(target(a)?, qc, 1e-4)
    {
        return Err(err.into());
    }
    let mut audit = Vec::new();
    for (i, r) in rows.iter().enumerate() {
        let expected = if i < pre {
            cc[i]
        } else if i == rows.len() - 1 {
            last
        } else if (i - pre) % 2 == 0 {
            a
        } else {
            b
        };
        let end = &r.points[r.points.len() - 1];
        let q = r.step.delta;
        if r.id != expected.id
            || r.kind as i32 != expected.kind
            || !close(
                r.step.current.abs(),
                expected.current.unwrap_or(0.).abs(),
                0.02,
            )
            || r.points.len() < 2
            || r.points[0].fields[0] > 1.
            || r.step.flags & 4 != 0
            || q <= 0.
        {
            return Err(err.into());
        }
        if i >= pre - 1
            && i < rows.len() - 1
            && (!close(end.fields[0] as f64, expected.duration.ok_or(err)?, 0.01)
                || !close(q, target(expected)?, 0.02))
        {
            return Err(err.into());
        }
        let v = end.fields[1] as f64;
        if i == rows.len() - 1
            && (if last.kind == 1 {
                v < cutoff - 0.02
            } else {
                v > cutoff + 0.02
            })
        {
            return Err(err.into());
        }
        audit.push(json!([
            r.step.number,
            r.id,
            r.step.current,
            end.fields[0] as f64,
            q,
            v
        ]));
    }
    let qt = rows[pre - 1].step.delta;
    let qs = rows[rows.len() - 1].step.delta;
    let mut ce = 0.;
    if unsafe { crate::aurbach::es_ace_efficiency(n as f64, qc, qs, qt, &mut ce) } != 0 {
        return Err(err.into());
    }
    let start = rows[0].step.start as usize;
    // Neware anchor and sampling interval are stored in integer milliseconds.
    let stamp = |p: &Point| p.stamp + (p.elapsed * 1000.).round() as i64;
    if points.windows(2).any(|w| stamp(&w[0]) > stamp(&w[1]))
        || stamp(points.last().unwrap()) <= stamp(&points[0])
    {
        return Err("Non-monotone clock / 时间戳无法重建".into());
    }
    let total = |p: &Point| (stamp(p) - stamp(&points[0])) as f64 / 1000.;
    let offset = total(&points[start]);
    let x: Vec<_> = points[start..]
        .iter()
        .map(|p| (total(p) - offset) / 3600.)
        .collect();
    let y: Vec<_> = points[start..].iter().map(|p| p.fields[1] as f64).collect();
    let mut output = json!({"metrics":[["CE",ce,"%"],["QT",qt,"mAh"],["QC",qc,"mAh"],["QS",qs,"mAh"],["n",n,""]],
 "plots":[{"title":if en{"Voltage"}else{"时间–电压"},"xlabel":"Time (h)","ylabel":"Voltage (V)","series":[{"x":x,"y":y,"color":"#c46646","label":"Aurbach CE"}]}],
 "tables":[{"title":if en{"Steps"}else{"工步核验"},"headers":["Step","Program","I (mA)","t (s)","Q (mAh)","V (V)"],"rows":audit}]});
    if detailed {
        output["audit"] = json!({"qtStep":res.id,"qcStep":b.id,"qsStep":last.id,
            "stripStep":a.id,"target":target(res)?,"reservoirCurrent":res.current,
            "current":b.current,"duration":b.duration,"cutoff":cutoff,
            "offset":offset,"removed":start,"elapsed":points[start..].iter().map(|p|total(p)-offset).collect::<Vec<_>>()});
    }
    Ok(output)
}

// Match half_cell_overpotential.py plateau and early dip selection.
fn measure(
    d: Option<&Record>,
    c: Option<&Record>,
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
    if !ce.is_finite()
        || !d.is_some_and(|r| r.points.len() >= 2 && r.step.flags & 4 == 0)
        || !c.is_some_and(|r| r.points.len() >= 2 && r.step.flags & 4 == 0)
    {
        return (None, None, None, None, None, "Incomplete cycle");
    }
    fn branch(r: &Record, col: usize, area: f64) -> Option<(Vec<f64>, Vec<f64>, Vec<f64>)> {
        if r.points.len() < 3 || r.step.flags & 4 != 0 {
            return None;
        }
        let first = r.points[0].fields[col] as f64;
        let q: Vec<f64> = r
            .points
            .iter()
            .map(|p| (p.fields[col] as f64 - first) / area)
            .collect();
        let v: Vec<f64> = r
            .points
            .iter()
            .map(|p| p.fields[1] as f64 * 1000.)
            .collect();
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
            Some(analysis::median(&mut x))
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
    let d = d.and_then(|r| branch(r, 4, area));
    let c = c.and_then(|r| branch(r, 3, area));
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

#[derive(Default)]
pub(crate) struct ProfileSelection {
    ranges: Vec<[i64; 2]>,
    cycles: Vec<i64>,
}

impl ProfileSelection {
    pub(crate) fn available(&mut self, number: i64) {
        if let Some(last) = self.ranges.last_mut() {
            if last[1].checked_add(1) == Some(number) {
                last[1] = number;
                return;
            }
        }
        self.ranges.push([number, number]);
    }

    pub(crate) fn included(&mut self, number: i64) {
        self.cycles.push(number);
    }

    pub(crate) fn omitted(&self, selected: &std::collections::BTreeSet<i64>) -> Vec<i64> {
        selected
            .iter()
            .copied()
            .filter(|n| self.cycles.binary_search(n).is_err())
            .collect()
    }

    pub(crate) fn apply(&self, params: &mut Value, omitted: &[i64]) {
        params["profileRanges"] = json!(self.ranges);
        params["cycles"] = json!(self.cycles);
        params["omitted"] = json!(omitted);
    }
}

pub(crate) fn profile_bounds(opts: &Value, route: &str) -> Result<(i64, i64), String> {
    if route != "cycle_profiles" {
        return Ok((
            opts["from"].as_i64().unwrap_or(1),
            opts["to"].as_i64().unwrap_or(i64::MAX),
        ));
    }
    let parse = |key: &str, default| -> Result<i64, String> {
        match opts.get(key) {
            None | Some(Value::Null) => Ok(default),
            Some(value) => value
                .as_i64()
                .filter(|v| *v > 0)
                .ok_or_else(|| "Invalid cycle range / 循环范围无效".into()),
        }
    };
    let (from, to) = (parse("from", 1)?, parse("to", i64::MAX)?);
    if from > to {
        return Err("Invalid cycle range / 循环范围无效".into());
    }
    Ok((from, to))
}

pub(crate) fn selected_cycles(
    opts: &Value,
    route: &str,
) -> Result<Option<std::collections::BTreeSet<i64>>, String> {
    if route != "cycle_profiles" || opts.get("cycles").is_none() {
        return Ok(None);
    }
    let error = "Invalid cycle selection / 圈号须为不重复的正整数";
    let mut set = std::collections::BTreeSet::new();
    for value in opts["cycles"].as_array().ok_or(error)? {
        let n = value.as_i64().filter(|v| *v > 0).ok_or(error)?;
        if !set.insert(n) {
            return Err(error.into());
        }
    }
    if set.is_empty() {
        return Err(error.into());
    }
    Ok(Some(set))
}

pub fn analyze(path: &Path, route: &str, opts: &Value, en: bool) -> Result<Value, String> {
    let mut zip = zip::ZipArchive::new(File::open(path).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    crate::ndax::validate_entry_count(zip.len())?;
    let prog = analysis::program(&mut zip)?;
    let (points, programs) = ndax::decode(path)?;
    if prog.windows(2).any(|p| p[0].id >= p[1].id)
        || points
            .iter()
            .any(|p| p.step == 0 || !p.fields.iter().all(|x| x.is_finite()))
    {
        return Err("Invalid steps / 工步异常".into());
    }
    let steps = ndax::summarize(&points, &programs)?;
    let mut rows = vec![];
    for s in &steps {
        let r = &programs[s.number as usize - 1];
        if r.status == 4 {
            continue;
        }
        if !matches!(r.status, 1 | 2) {
            return Err("Unsupported step / 不支持的工步，请核对测试程序".into());
        }
        rows.push(Record {
            step: s,
            id: r.id as i32,
            kind: r.status,
            cycle: r.cycle,
            points: &points[s.start as usize..s.end as usize],
        });
    }
    if route == "aurbach" {
        let detailed = opts["_audit"] == true;
        let mut out = ace(&prog, &rows, &points, en, detailed)?;
        if detailed {
            let mut later = 0;
            let removed = out["audit"]["removed"]
                .as_u64()
                .ok_or("Missing trace start")?;
            out["audit"]["steps"] = Value::Array(
                steps
                    .iter()
                    .map(|s| {
                        let p = &programs[s.number as usize - 1];
                        let end = &points[s.end as usize - 1];
                        let role = if p.status == 4 {
                            if s.end as u64 <= removed {
                                "Initial rest (removed)"
                            } else {
                                later += s.end - s.start;
                                "Rest (retained)"
                            }
                        } else if p.id as i64 == out["audit"]["qtStep"].as_i64().unwrap_or(-1) {
                            "Reservoir deposition"
                        } else if p.id as i64 == out["audit"]["qcStep"].as_i64().unwrap_or(-1) {
                            "Cycling deposition"
                        } else if p.id as i64 == out["audit"]["stripStep"].as_i64().unwrap_or(-1) {
                            "Cycling stripping"
                        } else if p.id as i64 == out["audit"]["qsStep"].as_i64().unwrap_or(-1) {
                            "Final stripping"
                        } else {
                            "Preconditioning"
                        };
                        json!([
                            s.number,
                            p.id,
                            p.status,
                            end.fields[0] as f64,
                            s.current,
                            (p.status != 4).then_some(s.delta),
                            end.fields[1] as f64,
                            s.end - s.start,
                            role
                        ])
                    })
                    .collect(),
            );
            out["audit"]["later"] = later.into();
        }
        return Ok(out);
    }
    let err = "Check activation count and test program / 请确认活化圈数和循环程序";
    let mut loops = vec![];
    for lp in prog.iter().filter(|p| p.kind == 5) {
        let cc: Vec<_> = prog
            .iter()
            .filter(|p| matches!(p.kind, 1 | 2) && p.id >= lp.start && p.id < lp.id)
            .collect();
        if lp.start <= 0 || cc.len() != 2 || cc[0].kind != 2 || cc[1].kind != 1 {
            return Err(err.into());
        }
        loops.push((cc[0], cc[1], lp.count.ok_or(err)?));
    }
    let mut pairs = vec![];
    let mut i = 0;
    while i < rows.len() {
        let mut d = None;
        let mut c = None;
        let key = rows[i].step.half;
        while i < rows.len() && rows[i].step.half == key {
            if rows[i].kind == 2 {
                d = Some(&rows[i]);
            } else {
                c = Some(&rows[i]);
            }
            i += 1;
        }
        let mut ce = f64::NAN;
        if let (Some(a), Some(b)) = (d, c) {
            if let Some(&(x, y, _)) = loops.iter().find(|(x, y, _)| a.id == x.id && b.id == y.id) {
                if a.step.flags == 0 && b.step.flags == 0 {
                    let data = [a.row(x), b.row(y)];
                    unsafe {
                        crate::cycling::es_half_pairs(data.as_ptr().cast(), 1, &mut ce);
                    }
                }
            }
        }
        pairs.push((d, c, ce));
    }
    if pairs.is_empty() || loops.is_empty() {
        return Err(err.into());
    }
    let &(a, b, _) = loops.last().unwrap();
    let skip = if let Some(skip) = opts["activation"].as_u64() {
        skip as usize
    } else {
        let count = match loops.as_slice() {
            [_] => 0,
            [(x, y, n), _] => {
                let (lo, hi) = (x.current.ok_or(err)?, a.current.ok_or(err)?);
                if lo <= 0.
                    || hi <= lo
                    || !close(lo, y.current.ok_or(err)?, 0.03)
                    || !close(hi, b.current.ok_or(err)?, 0.03)
                    || *n >= pairs.len()
                    || !pairs[..*n].iter().all(|(d, c, ce)| {
                        ce.is_finite()
                            && d.is_some_and(|s| s.id == x.id)
                            && c.is_some_and(|s| s.id == y.id)
                    })
                    || !pairs[*n].0.is_some_and(|s| s.id == a.id)
                {
                    return Err(err.into());
                }
                *n
            }
            _ => return Err(err.into()),
        };
        if prog
            .iter()
            .any(|s| matches!(s.kind, 1 | 2) && s.id < loops[0].0.id)
            || pairs[count..]
                .iter()
                .any(|(d, c, _)| d.is_some_and(|s| s.id != a.id) || c.is_some_and(|s| s.id != b.id))
        {
            return Err(err.into());
        }
        count
    };
    let ids: Vec<_> = pairs
        .iter()
        .map(|(d, c, _)| d.or(*c).unwrap().cycle as i64)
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
    let mut profiles = ProfileSelection::default();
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
    let (from, to) = profile_bounds(opts, route)?;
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
            d.map(|s| s.step.number),
            c.map(|s| s.step.number),
            d.map(|s| s.step.delta),
            c.map(|s| s.step.delta),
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
        }
        if route == "cycle_profiles"
            && number >= from
            && number <= to
            && d.is_some_and(|r| r.points.len() >= 2)
            && c.is_some_and(|r| r.points.len() >= 2)
        {
            profiles.available(number);
            if selected.as_ref().is_some_and(|set| !set.contains(&number)) {
                continue;
            }
            profiles.included(number);
            for (r, col, color, label) in [
                (c.unwrap(), 3, "#27658b", "Charge"),
                (d.unwrap(), 4, "#c46646", "Discharge"),
            ] {
                let first = r.points[0].fields[col] as f64;
                let xx: Vec<_> = r
                    .points
                    .iter()
                    .map(|p| (p.fields[col] as f64 - first) / area)
                    .collect();
                let yy: Vec<_> = r.points.iter().map(|p| p.fields[1] as f64).collect();
                if detailed {
                    raw_branches.push(json!(r
                        .points
                        .iter()
                        .map(|p| p.fields[col] as f64)
                        .collect::<Vec<_>>()));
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
    let mut result = json!({"params":{"activation":skip},"plots":plots,"tables":tables,
 "metrics":[[if en{"Activation"}else{"活化"},skip,""],[if en{"Valid"}else{"有效圈"},x.len(),""],[if en{"Formal"}else{"正式圈"},audit.len(),""],[if en{"Decline onset"}else{"下降起点"},if onset>0{Some(onset)}else{None},""]]});
    if route == "cycle_profiles" {
        let omitted = selected
            .as_ref()
            .map(|set| profiles.omitted(set))
            .unwrap_or_default();
        profiles.apply(&mut result["params"], &omitted);
    }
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
                    d.map(|s| s.step.number),
                    c.map(|s| s.step.number),
                    d.map(|s| s.id),
                    c.map(|s| s.id),
                    d.map(|s| s.step.delta),
                    c.map(|s| s.step.delta),
                    ce,
                    d.map(|s| s.step.current.abs())
                ])
            })
            .collect();
        let current = a.current.map(f64::abs);
        let capacity = target(a).ok();
        result["audit"] = json!({"records":records,"raw":raw_branches,"area":area,"programCurrent":current,"programCapacity":capacity});
    }
    Ok(result)
}

#[cfg(test)]
mod profile_tests {
    use super::*;

    #[test]
    fn selection_records_ranges_and_missing_manual_cycles() {
        let mut profiles = ProfileSelection::default();
        for n in [1, 2, 4, 5, 9] {
            profiles.available(n);
        }
        for n in [1, 4] {
            profiles.included(n);
        }
        let selected = selected_cycles(&json!({"cycles":[9, 1, 4, 7, 100]}), "cycle_profiles")
            .unwrap()
            .unwrap();
        assert_eq!(profiles.omitted(&selected), [7, 9, 100]);
        let mut params = json!({"activation":3});
        profiles.apply(&mut params, &profiles.omitted(&selected));
        assert_eq!(params["profileRanges"], json!([[1, 2], [4, 5], [9, 9]]));
        assert_eq!(params["cycles"], json!([1, 4]));
        assert_eq!(params["omitted"], json!([7, 9, 100]));
        let none = ProfileSelection::default();
        assert_eq!(none.omitted(&selected), [1, 4, 7, 9, 100]);
    }

    #[test]
    fn manual_cycles_and_bounds_retain_invalid_input_errors() {
        for cycles in [
            json!([]),
            json!([1, 1]),
            json!([0]),
            json!([-1]),
            json!([1.5]),
            json!(["1"]),
            json!(null),
        ] {
            assert!(selected_cycles(&json!({"cycles":cycles}), "cycle_profiles").is_err());
        }
        for bounds in [
            json!({"from":0}),
            json!({"to":-1}),
            json!({"from":4,"to":3}),
            json!({"from":"1"}),
            json!({"to":1.5}),
        ] {
            assert!(profile_bounds(&bounds, "cycle_profiles").is_err());
        }
        assert_eq!(
            profile_bounds(&json!({}), "cycle_profiles").unwrap(),
            (1, i64::MAX)
        );
        assert_eq!(
            profile_bounds(&json!({"from":3,"to":3}), "cycle_profiles").unwrap(),
            (3, 3)
        );
        assert_eq!(
            profile_bounds(&json!({"from":0}), "long_ce").unwrap(),
            (0, i64::MAX)
        );
    }
}
