use serde::Serialize;
use std::{collections::HashMap, fs::File, io::Read, path::Path};
#[derive(Serialize, serde::Deserialize)]
pub struct Cycle {
    pub number: usize,
    pub stage: usize,
    pub time: f64,
    pub current: Option<f64>,
    pub first: f64,
    pub reverse: f64,
}
#[derive(Serialize)]
pub struct Trace {
    pub x: Vec<f64>,
    pub y: Vec<f64>,
    pub cycles: Vec<Cycle>,
    pub skipped: usize,
    #[serde(skip)]
    pub audit: (f64, bool, usize, usize),
}
#[derive(Clone)]
pub(crate) struct Program {
    pub(crate) id: i32,
    pub(crate) kind: i32,
    pub(crate) start: i32,
    pub(crate) current: Option<f64>,
    pub(crate) duration: Option<f64>,
    pub(crate) count: Option<usize>,
    pub(crate) voltage: Option<f64>,
}
pub(crate) struct Half {
    pub(crate) lo: usize,
    pub(crate) hi: usize,
    pub(crate) kind: i32,
    pub(crate) id: i32,
    pub(crate) current: Option<f64>,
    pub(crate) closed: bool,
}
pub(crate) fn i32at(x: &[u8], p: usize) -> i32 {
    i32::from_le_bytes(x[p..p + 4].try_into().unwrap())
}
pub(crate) fn f32at(x: &[u8], p: usize) -> f64 {
    f32::from_le_bytes(x[p..p + 4].try_into().unwrap()) as f64
}
fn near(a: f64, b: f64) -> bool {
    (a - b).abs() <= 0.1 * a.abs().max(b.abs())
}
pub(crate) fn median(a: &mut [f64]) -> f64 {
    a.sort_by(|x, y| x.total_cmp(y));
    let n = a.len();
    if n % 2 == 0 {
        (a[n / 2 - 1] + a[n / 2]) / 2.
    } else {
        a[n / 2]
    }
}
pub(crate) fn read_entry(z: &mut zip::ZipArchive<File>, name: &str) -> Result<Vec<u8>, String> {
    let f = z.by_name(name).map_err(|_| format!("NDAX 缺少 {name}"))?;
    let limit = match name {
        "Step.xml" => 4,
        "data.ndc" => 32,
        "data_step.ndc" => 64,
        _ => 512,
    } * 1024
        * 1024;
    if f.size() > limit {
        return Err(format!("{name} 超过原型读取上限"));
    }
    let size = f.size();
    let mut b = Vec::with_capacity(size as usize);
    f.take(size + 1)
        .read_to_end(&mut b)
        .map_err(|e| e.to_string())?;
    if b.len() as u64 != size {
        return Err(format!("{name} 数据长度异常"));
    }
    Ok(b)
}
fn blocks(bytes: &[u8], kind: u8) -> Result<impl Iterator<Item = &[u8]>, String> {
    if bytes.len() < 8192 || bytes.len() % 4096 != 0 || bytes[0] != kind || bytes[2] != 17 {
        return Err(format!("暂仅支持完整的 NDC 17/{kind} 数据"));
    }
    Ok(bytes[4096..].chunks_exact(4096))
}
struct Records {
    volts: Vec<f64>,
    times: Vec<f64>,
    steps: Vec<usize>,
    step_types: Vec<i32>,
}

fn decode(z: &mut zip::ZipArchive<File>, strict: bool) -> Result<Records, String> {
    let d = read_entry(z, "data.ndc")?;
    let r = read_entry(z, "data_runInfo.ndc")?;
    let s = read_entry(z, "data_step.ndc")?;
    let mut volts = Vec::new();
    let mut indices = Vec::new();
    let mut position = 0;
    for block in blocks(&d, 1)? {
        for p in (132..4092).step_by(8) {
            position += 1;
            let v = f32at(block, p);
            if v != 0. {
                volts.push(v);
                indices.push(position);
            }
        }
    }
    let mut step_types = Vec::new();
    for block in blocks(&s, 7)? {
        for p in (132..4032).step_by(100) {
            if i32at(block, p + 33) != 0 {
                step_types.push(i32at(block, p + 4));
            }
        }
    }
    // NDC 17 stores one-based *physical* slot indices. Keep holes where
    // the instrument wrote zero voltage and prefer the first duplicate.
    let mut offsets = vec![0usize; position + 1];
    for (block_no, block) in blocks(&r, 18)?.enumerate() {
        for p in (132..4032).step_by(100) {
            let index = i32at(block, p + 41);
            if index == 0 {
                continue;
            }
            let slot = offsets
                .get_mut(index as usize)
                .ok_or("运行记录超出采样索引")?;
            if *slot == 0 {
                *slot = (block_no + 1) * 4096 + p;
            }
        }
    }
    let mut times = Vec::with_capacity(indices.len());
    let mut steps = Vec::with_capacity(indices.len());
    let mut time_ms = 0i64;
    let mut dt_ms = 0i64;
    let mut current_step = 0usize;
    for index in indices {
        let p = offsets[index];
        if p != 0 {
            time_ms = i32at(&r, p) as i64;
            dt_ms = i32at(&r, p + 29) as i64;
            current_step = i32at(&r, p + 37) as usize;
        } else {
            if strict {
                return Err("缺少独立计时，交由兼容读取器插值".into());
            }
            time_ms += dt_ms;
        }
        // Retain the original reader's float32 step timer precision.
        let prev_time = time_ms as f64 / 1000.;
        if current_step == 0 || current_step > step_types.len() {
            return Err("采样记录缺少有效工步信息".into());
        }
        times.push((prev_time as f32) as f64);
        steps.push(current_step);
    }
    drop(r);
    drop(offsets);
    Ok(Records {
        volts,
        times,
        steps,
        step_types,
    })
}

// Stable wire format: magic, count, then little-endian timer, V, step and program id.
// Match NewareNDA float32 raw fields. The desktop retains its f64 analysis.
pub fn write_records(path: &Path, mut out: impl std::io::Write) -> Result<(), String> {
    let file = File::open(path).map_err(|e| e.to_string())?;
    let mut zip = zip::ZipArchive::new(file).map_err(|e| e.to_string())?;
    crate::ndax::validate_entry_count(zip.len())?;
    let raw = decode(&mut zip, true)?;
    let send = |out: &mut dyn std::io::Write, bytes: &[u8]| {
        out.write_all(bytes).map_err(|e| e.to_string())
    };
    send(&mut out, b"ESNDAX01")?;
    send(&mut out, &(raw.steps.len() as u64).to_le_bytes())?;
    for (i, &step) in raw.steps.iter().enumerate() {
        send(&mut out, &(raw.times[i] as f32).to_le_bytes())?;
        send(&mut out, &(raw.volts[i] as f32).to_le_bytes())?;
        send(&mut out, &(step as u32).to_le_bytes())?;
        send(&mut out, &raw.step_types[step - 1].to_le_bytes())?;
    }
    out.flush().map_err(|e| e.to_string())
}

pub(crate) fn program(z: &mut zip::ZipArchive<File>) -> Result<Vec<Program>, String> {
    let raw = read_entry(z, "Step.xml")?;
    let decoded = if raw.starts_with(&[0xff, 0xfe]) || raw.starts_with(&[0xfe, 0xff]) {
        {
            let encoding = if raw[0] == 0xff {
                encoding_rs::UTF_16LE
            } else {
                encoding_rs::UTF_16BE
            };
            let (text, bad) = encoding.decode_with_bom_removal(&raw);
            if bad {
                return Err("工步 XML 编码无效".into());
            }
            text
        }
    } else if let Ok(text) = std::str::from_utf8(&raw) {
        std::borrow::Cow::Borrowed(text.trim_start_matches('\u{feff}'))
    } else {
        let (text, _, bad) = encoding_rs::GB18030.decode(&raw);
        if bad {
            return Err("工步 XML 编码无效".into());
        }
        text
    };
    let doc = roxmltree::Document::parse(&decoded).map_err(|e| e.to_string())?;
    let info = doc
        .descendants()
        .find(|n| n.has_tag_name("Step_Info"))
        .ok_or("缺少 Step_Info")?;
    let mut program = Vec::new();
    for n in info.children().filter(|n| n.is_element()) {
        let id = n
            .attribute("Step_ID")
            .ok_or("缺少工步编号")?
            .parse()
            .map_err(|_| "工步编号无效")?;
        let kind = n
            .attribute("Step_Type")
            .ok_or("缺少工步类型")?
            .parse()
            .map_err(|_| "工步类型无效")?;
        let field = |name: &str| {
            let section = if matches!(name, "Start_Step" | "Cycle_Count") {
                "Other"
            } else {
                "Main"
            };
            n.children()
                .find(|x| x.has_tag_name("Limit"))?
                .children()
                .find(|x| x.has_tag_name(section))?
                .children()
                .find(|x| x.has_tag_name(name))
                .and_then(|x| x.attribute("Value"))
                .and_then(|x| x.parse::<f64>().ok())
                .filter(|x| x.is_finite())
        };
        program.push(Program {
            id,
            kind,
            start: field("Start_Step").unwrap_or(0.) as i32,
            current: field("Curr"),
            duration: field("Time").map(|x| x / 1000.),
            count: field("Cycle_Count")
                .filter(|x| *x > 0. && x.fract() == 0.)
                .map(|x| x as usize),
            voltage: field("Stop_Volt").map(|x| x / 10000.),
        });
    }
    Ok(program)
}
pub fn analyze(path: &Path) -> Result<Trace, String> {
    analyze_inner(path, false)
}
pub fn analyze_workspace(path: &Path) -> Result<Trace, String> {
    analyze_inner(path, true)
}
fn analyze_inner(path: &Path, shared: bool) -> Result<Trace, String> {
    let file = File::open(path).map_err(|e| e.to_string())?;
    let mut z = zip::ZipArchive::new(file).map_err(|e| e.to_string())?;
    crate::ndax::validate_entry_count(z.len())?;
    let program = program(&mut z)?;
    let mut scheduled = HashMap::new();
    let mut starts = Vec::new();
    for step in &program {
        if step.kind == 5 && step.start > 0 {
            let active: Vec<_> = program
                .iter()
                .filter(|s| s.id >= step.start && s.id < step.id && (s.kind == 1 || s.kind == 2))
                .collect();
            if active.len() == 2 && active[0].kind != active[1].kind {
                starts.push(active[0].id);
                for s in active {
                    scheduled.insert(s.id, s.clone());
                }
            }
        }
    }
    let start = *starts.first().ok_or("未发现恒流充放电循环程序")?;
    let Records {
        volts,
        times,
        steps,
        step_types,
    } = if shared {
        let (points, programs) = crate::ndax::decode(path)?;
        if points.iter().any(|p| {
            p.step == 0
                || p.step as usize > programs.len()
                || !p.fields[0].is_finite()
                || p.fields[0] < 0.
                || !p.fields[1].is_finite()
        }) {
            return Err("无效的对称电池工步或采样记录".into());
        }
        Records {
            volts: points.iter().map(|p| p.fields[1] as f64).collect(),
            times: points.iter().map(|p| p.fields[0] as f64).collect(),
            steps: points.iter().map(|p| p.step as usize).collect(),
            step_types: programs.iter().map(|p| p.id as i32).collect(),
        }
    } else {
        decode(&mut z, false)?
    };
    let begin = steps
        .iter()
        .position(|s| step_types[*s - 1] == start)
        .ok_or("没有正式循环记录")?;
    let mut x = Vec::with_capacity(volts.len() - begin);
    let mut y = Vec::with_capacity(volts.len() - begin);
    let mut elapsed = 0.;
    let mut last = 0.;
    let mut elapsed_selected = 0.;
    let mut removed = 0.;
    let mut corrections = 0;
    for i in 0..volts.len() {
        let inc = if i == 0 || steps[i] != steps[i - 1] {
            times[i]
        } else {
            times[i] - times[i - 1]
        };
        elapsed += inc;
        if !times[i].is_finite() || times[i] < 0. || !volts[i].is_finite() {
            return Err("采样时间或电压无效".into());
        }
        if i >= begin {
            if i == begin {
                removed = (elapsed - times[0]) / 3600.;
            } else {
                corrections += usize::from(elapsed < last);
                elapsed_selected += (elapsed - last).max(0.);
            }
            x.push(elapsed_selected / 3600.);
            y.push(volts[i] * 1000.);
            last = elapsed;
        }
    }
    if x.len() < 2 {
        return Err("有效时间点不足".into());
    }
    let mut halves = Vec::new();
    let mut lo = begin;
    while lo < steps.len() {
        let mut hi = lo + 1;
        while hi < steps.len() && steps[hi] == steps[lo] {
            hi += 1
        }
        let id = step_types[steps[lo] - 1];
        if let Some(p) = scheduled.get(&id) {
            halves.push(Half {
                lo: lo - begin,
                hi: hi - begin,
                kind: p.kind,
                id,
                current: p.current.map(f64::abs),
                closed: hi < steps.len() || p.duration.map_or(false, |d| times[hi - 1] >= d - 1.),
            });
        }
        lo = hi;
    }
    let (cycles, skipped) = polarization(&halves, &x, &y);
    Ok(Trace {
        audit: (
            removed,
            program
                .iter()
                .any(|p| matches!(p.kind, 1 | 2) && p.id < start),
            0,
            corrections,
        ),
        x,
        y,
        cycles,
        skipped,
    })
}
pub(crate) fn polarization(halves: &[Half], x: &[f64], y: &[f64]) -> (Vec<Cycle>, usize) {
    let mut cycles = Vec::new();
    let mut skipped = 0;
    let mut groups: Vec<Vec<&Half>> = Vec::new();
    let direction = halves.first().map(|h| h.kind).unwrap_or(0);
    for h in halves {
        if h.kind == direction || groups.is_empty() {
            groups.push(Vec::new())
        }
        groups.last_mut().unwrap().push(h);
    }
    let mut stage = 0;
    let mut previous = None;
    let mut stage_current = None;
    for (n, g) in groups.iter().enumerate() {
        if g.len() != 2 || g[0].kind != direction || g.iter().any(|h| !h.closed) {
            skipped += 1;
            continue;
        }
        if let (Some(a), Some(b)) = (g[0].current, g[1].current) {
            if a != 0. && b != 0. && !near(a, b) {
                skipped += 1;
                continue;
            }
        }
        let mut plateau = Vec::new();
        for h in g {
            if h.hi - h.lo < 3 || x[h.hi - 1] <= x[h.lo] {
                break;
            }
            let span = x[h.hi - 1] - x[h.lo];
            let a = x[h.lo] + 0.25 * span;
            let b = x[h.lo] + 0.75 * span;
            let mut values: Vec<f64> = (h.lo..h.hi)
                .filter(|&i| x[i] >= a && x[i] <= b)
                .map(|i| y[i])
                .collect();
            if values.len() < 3 {
                break;
            }
            plateau.push(median(&mut values));
        }
        if plateau.len() != 2 {
            skipped += 1;
            continue;
        }
        let current = match (g[0].current, g[1].current) {
            (Some(a), Some(b)) if a != 0. && b != 0. => Some((a + b) / 2.),
            _ => None,
        };
        let key = (g[0].id, g[1].id);
        let same_program = previous.is_some_and(|old: (i32, i32)| {
            (old.0 == key.0 || old.0 < 0 || key.0 < 0) && (old.1 == key.1 || old.1 < 0 || key.1 < 0)
        });
        if !same_program || matches!((current,stage_current),(Some(a),Some(b)) if !near(a,b)) {
            stage += 1;
            previous = Some(key);
            stage_current = current
        } else {
            let old = previous.unwrap();
            previous = Some((
                if old.0 < 0 { key.0 } else { old.0 },
                if old.1 < 0 { key.1 } else { old.1 },
            ));
            if stage_current.is_none() {
                stage_current = current;
            }
        }
        cycles.push(Cycle {
            number: n + 1,
            stage,
            time: x[g[0].lo],
            current,
            first: plateau[0],
            reverse: plateau[1],
        });
    }
    (cycles, skipped)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn test_median_and_tolerance() {
        assert_eq!(median(&mut [4., 1., 2., 3.]), 2.5);
        assert!(near(1., 1.1));
        assert!(!near(1., 1.2));
    }
    #[test]
    fn reject_invalid_ndc_format() {
        assert!(blocks(&[], 1).is_err());
        assert!(blocks(&vec![0; 8192], 1).is_err());
    }
}
