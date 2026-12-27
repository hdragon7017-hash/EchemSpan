//! Standalone full-cell cycling calculations for Neware NDAX and LAND CEX files.
use serde_json::{json, Value};
use std::{collections::HashMap, fs::File, path::Path};

#[derive(Clone, Debug)]
struct Config {
    id: u32,
    kind: u32,
    current: Option<f64>,
    voltage: Option<f64>,
    start: Option<u32>,
    count: Option<usize>,
}
#[derive(Debug)]
struct Cycle {
    number: u32,
    charge: Option<f64>,
    discharge: Option<f64>,
    current: f64,
    program: u32,
    charge_step: Option<u32>,
    discharge_step: u32,
}

fn config(path: &Path) -> Result<(Vec<Config>, Option<f64>), String> {
    let mut archive = zip::ZipArchive::new(File::open(path).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    crate::ndax::validate_entry_count(archive.len())?;
    let raw = crate::analysis::read_entry(&mut archive, "Step.xml")?;
    let xml = if raw.starts_with(&[0xff, 0xfe]) || raw.starts_with(&[0xfe, 0xff]) {
        let enc = if raw[0] == 0xff {
            encoding_rs::UTF_16LE
        } else {
            encoding_rs::UTF_16BE
        };
        let (value, bad) = enc.decode_with_bom_removal(&raw);
        if bad {
            return Err("Invalid XML encoding".into());
        }
        value
    } else if let Ok(value) = std::str::from_utf8(&raw) {
        std::borrow::Cow::Borrowed(value.trim_start_matches('\u{feff}'))
    } else {
        let (value, _, bad) = encoding_rs::GB18030.decode(&raw);
        if bad {
            return Err("Invalid XML encoding".into());
        }
        value
    };
    let doc = roxmltree::Document::parse(&xml).map_err(|e| e.to_string())?;
    let head = doc.descendants().find(|n| n.has_tag_name("Head_Info"));
    let mass = head
        .and_then(|n| n.children().find(|n| n.has_tag_name("SCQ")))
        .and_then(|n| n.attribute("Value"))
        .and_then(|v| v.parse::<f64>().ok())
        .map(|x| x / 1000.)
        .filter(|x| x.is_finite() && *x > 0.);
    let section = doc
        .descendants()
        .find(|n| n.has_tag_name("Step_Info"))
        .ok_or("No programmed steps")?;
    let mut out = Vec::new();
    for node in section.children().filter(|n| n.is_element()) {
        let number = |attribute| -> Result<u32, String> {
            node.attribute(attribute)
                .ok_or("Missing program field")?
                .parse()
                .map_err(|_| "Invalid program field".into())
        };
        let field = |group: &str, tag: &str| {
            node.children()
                .find(|n| n.has_tag_name("Limit"))?
                .children()
                .find(|n| n.has_tag_name(group))?
                .children()
                .find(|n| n.has_tag_name(tag))?
                .attribute("Value")?
                .parse::<f64>()
                .ok()
                .filter(|x| x.is_finite())
        };
        let item = Config {
            id: number("Step_ID")?,
            kind: number("Step_Type")?,
            current: field("Main", "Curr"),
            voltage: field("Main", "Stop_Volt").map(|x| x / 10000.),
            start: field("Other", "Start_Step").map(|x| x as u32),
            count: field("Other", "Cycle_Count").map(|x| x as usize),
        };
        if out.iter().any(|s: &Config| s.id == item.id) {
            return Err("Duplicate programmed step".into());
        }
        out.push(item);
    }
    if out.is_empty() {
        return Err("No programmed steps".into());
    }
    Ok((out, mass))
}

fn manual_cycles(value: &Value) -> Result<Vec<usize>, String> {
    let requested = value.as_array().ok_or("Invalid cycle selection")?;
    if requested.is_empty() {
        return Err("Select at least one cycle".into());
    }
    let mut chosen = Vec::with_capacity(requested.len());
    for v in requested {
        let n = v
            .as_u64()
            .and_then(|v| usize::try_from(v).ok())
            .ok_or("Invalid cycle number")?;
        if n == 0 {
            return Err("Invalid cycle number".into());
        }
        chosen.push(n);
    }
    chosen.sort_unstable();
    chosen.dedup();
    Ok(chosen)
}

fn profile_ranges(numbers: &[usize], valid: impl Fn(usize) -> bool) -> Vec<[usize; 2]> {
    let mut ranges: Vec<[usize; 2]> = Vec::new();
    for (index, &number) in numbers.iter().enumerate() {
        if !valid(index) {
            continue;
        }
        if let Some(last) = ranges.last_mut() {
            if last[1].checked_add(1) == Some(number) {
                last[1] = number;
                continue;
            }
        }
        ranges.push([number, number]);
    }
    ranges
}

fn complete(c: &Cycle) -> bool {
    c.charge_step.is_some() && c.charge.is_some_and(|v| v > 0.) && c.discharge.is_some()
}

fn land_branch_valid(step: &crate::cex::Step, side: usize) -> bool {
    step.issue.is_empty() && step.plating == (side == 1) && step.capacity_mah.len() >= 2
}

fn ndax_branch_valid(step: &crate::ndax::Step) -> bool {
    step.end.saturating_sub(step.start) >= 2 && step.flags & 4 == 0
}

fn has_profile(
    c: &Cycle,
    land: bool,
    land_steps: &[crate::cex::Step],
    step_index: &HashMap<u32, &crate::ndax::Step>,
) -> bool {
    if !complete(c) {
        return false;
    }
    [c.charge_step.unwrap(), c.discharge_step]
        .into_iter()
        .enumerate()
        .all(|(side, n)| {
            if land {
                n.checked_sub(1)
                    .and_then(|i| land_steps.get(i as usize))
                    .is_some_and(|s| land_branch_valid(s, side))
            } else {
                step_index.get(&n).copied().is_some_and(ndax_branch_valid)
            }
        })
}

fn close(a: f64, b: f64) -> bool {
    (a - b).abs() <= 0.03 * a.abs().max(b.abs())
}
fn formation(cycles: &[Cycle], configs: &[Config], rate: bool) -> Option<usize> {
    let mut chunks = cycles
        .split(|_| false)
        .flat_map(|a| a.chunk_by(|x, y| x.program == y.program));
    let mut inferred = match (chunks.next(), chunks.next()) {
        (Some(a), Some(b)) if !a.is_empty() && !b.is_empty() => {
            let (low, high) = (a[0].current, b[0].current);
            if low != 0.
                && high != 0.
                && a.len() <= 5
                && (if rate {
                    close(low, high)
                } else {
                    high > low * 1.3
                })
            {
                Some(a.len())
            } else if rate && low != 0. && high > low * 1.1 {
                Some(0)
            } else {
                None
            }
        }
        _ => None,
    };
    let loops: Vec<_> = configs
        .iter()
        .filter_map(|s| {
            if s.kind != 5 {
                return None;
            }
            let (start, count) = (s.start?, s.count?);
            if count == 0 {
                return None;
            }
            configs
                .iter()
                .find(|p| p.id >= start && p.id < s.id && p.kind == 2)
                .map(|p| (count, p))
        })
        .collect();
    if loops.len() == 1 {
        inferred = Some(0);
    }
    if loops.len() >= 2 {
        let (count, first) = loops[0];
        let second = loops[1].1;
        if let (Some(a), Some(b)) = (
            first.current.filter(|v| *v != 0.),
            second.current.filter(|v| *v != 0.),
        ) {
            let suspected = if rate { close(a, b) } else { b > a * 1.3 };
            if (1..=5).contains(&count)
                && suspected
                && cycles.first().is_some_and(|c| c.program == first.id)
            {
                inferred = Some(count);
            } else if cycles
                .first()
                .is_some_and(|c| loops[1..].iter().any(|(_, p)| c.program == p.id))
                || (rate && b > a * 1.1)
            {
                inferred = Some(0);
            }
        }
    }
    inferred
}

pub fn analyze(path: &Path, options: &Value, rate: bool, en: bool) -> Result<Value, String> {
    let land = path
        .extension()
        .is_some_and(|v| v.eq_ignore_ascii_case("cex"));
    let (configs, default_mass) = if land {
        use std::io::Read;
        let mut header = [0u8; 32];
        File::open(path)
            .and_then(|mut f| f.read_exact(&mut header))
            .map_err(|e| e.to_string())?;
        (
            Vec::new(),
            Some(f32::from_le_bytes(header[28..32].try_into().unwrap()) as f64 * 1000.),
        )
    } else {
        config(path)?
    };
    let lookup: HashMap<_, _> = configs.iter().map(|s| (s.id, s)).collect();
    let mass = options
        .get("mass")
        .and_then(Value::as_f64)
        .or(default_mass)
        .filter(|v| v.is_finite() && *v > 0.)
        .ok_or("Enter the active material mass in mg")?;
    let (mut points, mut steps, mut cycles, mut land_steps) = (vec![], vec![], vec![], vec![]);
    if land {
        land_steps = crate::cex::decode(path)?;
        let first = land_steps[0].plating;
        let number = |s: &crate::cex::Step| {
            s.cycle_marker
                .checked_add(u32::from(!first || s.plating))
                .ok_or("Invalid cycle number")
        };
        let capacity = |s: &crate::cex::Step| {
            if s.issue.is_empty() {
                s.capacity_mah.last().copied()
            } else {
                None
            }
        };
        let mut i = 0;
        while i < land_steps.len() {
            let a = &land_steps[i];
            let id = number(a)?;
            let mut end = i + 1;
            if let Some(b) = land_steps.get(end) {
                if b.plating != first && number(b)? == id {
                    end += 1;
                }
            }
            let group = &land_steps[i..end];
            if let Some(d) = group.iter().find(|s| s.plating) {
                let c = group.iter().find(|s| !s.plating);
                cycles.push(Cycle {
                    number: id,
                    charge: c.and_then(capacity),
                    discharge: capacity(d),
                    current: d.current_ma,
                    program: d.program_step,
                    charge_step: c.map(|s| s.number as u32),
                    discharge_step: d.number as u32,
                });
            }
            i = end;
        }
    } else {
        let programs;
        (points, programs) = crate::ndax::decode(path)?;
        steps = crate::ndax::summarize(&points, &programs)?;
        let capacity = |s: &crate::ndax::Step, p: &crate::ndax::Program| -> Option<f64> {
            if s.peak < 0. || !s.peak.is_finite() {
                return None;
            }
            if s.end as usize == points.len() {
                let cutoff = lookup.get(&p.id)?.voltage?;
                let voltage = points[s.end as usize - 1].fields[1] as f64;
                if !(if matches!(p.status, 2 | 20) {
                    voltage <= cutoff + 0.015
                } else {
                    voltage >= cutoff - 0.015
                }) {
                    return None;
                }
            }
            Some(s.peak as f64)
        };

        let active: Vec<_> = steps.iter().filter(|s| s.full > 0).collect();
        for group in active.chunk_by(|a, b| a.full == b.full) {
            let discharge = group
                .iter()
                .copied()
                .find(|s| matches!(programs[s.number as usize - 1].status, 2 | 20));
            let Some(d) = discharge else { continue };
            let p = &programs[d.number as usize - 1];
            let charge = group
                .iter()
                .copied()
                .find(|s| !matches!(programs[s.number as usize - 1].status, 2 | 20));
            let current = lookup
                .get(&p.id)
                .and_then(|c| c.current)
                .filter(|v| *v != 0.)
                .unwrap_or((d.current as f32) as f64)
                .abs();
            cycles.push(Cycle {
                number: p.cycle,
                charge: charge.and_then(|s| capacity(s, &programs[s.number as usize - 1])),
                discharge: capacity(d, p),
                current,
                program: p.id,
                charge_step: charge.map(|s| s.number),
                discharge_step: d.number,
            });
        }
    }
    if !cycles.iter().any(|c| c.discharge.is_some()) {
        return Err("No completed discharge".into());
    }
    let formation = match options.get("formation") {
        Some(v) if !v.is_null() => v.as_u64().ok_or("Invalid formation cycles")? as usize,
        _ => formation(&cycles, &configs, rate).ok_or("Confirm formation cycles manually")?,
    };
    if formation >= cycles.len() {
        return Err("Formation count exceeds recorded cycles".into());
    }
    let formal = &cycles[formation..];
    let increasing = formal.windows(2).all(|w| w[0].number < w[1].number);
    let numbers: Vec<_> = formal
        .iter()
        .enumerate()
        .map(|(i, c)| {
            if increasing {
                (c.number - formal[0].number + 1) as usize
            } else {
                i + 1
            }
        })
        .collect();
    let mut x = Vec::new();
    let mut y = Vec::new();
    let mut ex = Vec::new();
    let mut ey = Vec::new();
    let mut rows = Vec::new();
    for (n, c) in numbers.iter().zip(formal) {
        let specific = c.discharge.map(|d| d * 1000. / mass);
        let ce = c
            .charge
            .filter(|v| *v != 0.)
            .and_then(|charge| c.discharge.map(|d| 100. * d / charge));
        rows.push(json!([
            n,
            c.number,
            c.charge,
            c.discharge,
            specific,
            ce,
            c.current,
            c.program
        ]));
        if let Some(value) = specific {
            x.push(*n);
            y.push(value);
            if let Some(e) = ce {
                ex.push(*n);
                ey.push(e);
            }
        }
    }
    let sample = path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("Sample");
    let mut metrics = Vec::new();
    if rate {
        let mut blocks = Vec::new();
        let mut start = 0;
        while start < formal.len() {
            let mut end = start + 1;
            while end < formal.len() && formal[end].program == formal[start].program {
                end += 1;
            }
            blocks.push((start, end));
            start = end;
        }
        let currents: Vec<_> = blocks.iter().map(|(a, _)| formal[*a].current).collect();
        let mut capacities = Vec::new();
        let mut ends = Vec::new();
        for (a, b) in &blocks {
            capacities.extend(formal[*a..*b].iter().filter_map(|c| c.discharge));
            ends.push(capacities.len());
        }
        let mut out = vec![0.; blocks.len() * 3];
        let code = unsafe {
            crate::full::es_full_rate(
                currents.as_ptr(),
                ends.as_ptr(),
                blocks.len(),
                capacities.as_ptr(),
                capacities.len(),
                mass,
                out.as_mut_ptr(),
            )
        };
        if code != 0 {
            return Err("Rate average requires the existing exact statistics calculation".into());
        }
        let mut before = 0;
        for (i, (a, b)) in blocks.iter().enumerate() {
            let count = ends[i] - before;
            before = ends[i];
            metrics.push(json!([
                sample,
                i + 1,
                numbers[*a],
                numbers[*b - 1],
                currents[i],
                count,
                if count > 0 { Some(out[3 * i]) } else { None },
                if out[3 * i + 1] > 0. {
                    Some(out[3 * i + 1] as usize)
                } else {
                    None
                },
                if out[3 * i + 2].is_finite() {
                    Some(out[3 * i + 2])
                } else {
                    None
                }
            ]));
        }
    } else if let Some(i) = y.iter().position(|v| *v > 0.) {
        let crossing = x
            .iter()
            .zip(&y)
            .find(|(n, v)| **n > x[i] && **v <= 0.8 * y[i])
            .map(|(n, _)| *n);
        metrics.push(json!([
            sample,
            x[i],
            y[i],
            x.last(),
            y.last(),
            100. * y[y.len() - 1] / y[i],
            crossing
        ]));
    } else {
        metrics.push(json!([sample, null, null, x.last(), y.last(), null, null]));
    }
    let headers = if rate {
        vec![
            "Sample",
            "Stage",
            "First cycle",
            "Last cycle",
            "Current (mA)",
            "Complete discharges",
            "Mean capacity (mAh/g)",
            "Recovery window (cycles)",
            "Recovery (%)",
        ]
    } else {
        vec![
            "Sample",
            "Baseline cycle",
            "Baseline capacity (mAh/g)",
            "Last completed discharge",
            "Last capacity (mAh/g)",
            "Retention (%)",
            "First cycle at ≤80%",
        ]
    };
    let manual = options
        .get("cycles")
        .filter(|v| !v.is_null())
        .map(manual_cycles)
        .transpose()?;
    // Keep the first matching step, as the original linear search did.
    let mut step_index = HashMap::new();
    for step in &steps {
        step_index.entry(step.number).or_insert(step);
    }
    let ranges = profile_ranges(&numbers, |i| {
        has_profile(&formal[i], land, &land_steps, &step_index)
    });
    let chosen = if let Some(manual) = manual {
        manual
    } else if rate {
        let mut chosen = Vec::new();
        for i in 0..formal.len() {
            if i == 0 || formal[i - 1].program != formal[i].program {
                chosen.push(numbers[i]);
            }
        }
        chosen
    } else {
        let available: Vec<_> = formal
            .iter()
            .zip(&numbers)
            .filter(|(c, _)| complete(c))
            .map(|(_, n)| *n)
            .collect();
        if available.first() != Some(&1) {
            Vec::new()
        } else {
            let baseline = {
                let mut v = y.iter().take(5).copied().collect::<Vec<_>>();
                v.sort_by(f64::total_cmp);
                if v.len() % 2 == 0 {
                    (v[v.len() / 2 - 1] + v[v.len() / 2]) / 2.
                } else {
                    v[v.len() / 2]
                }
            };
            let mut onset = 0_i64;
            if baseline != 0. {
                let ids: Vec<_> = x.iter().map(|&n| n as i64).collect();
                let values: Vec<_> = y.iter().map(|&v| v / baseline * 100.).collect();
                let code = unsafe {
                    crate::cycling::es_cycle_onset(
                        ids.as_ptr(),
                        values.as_ptr(),
                        ids.len(),
                        &mut onset,
                    )
                };
                if code != 0 {
                    onset = 0;
                }
                // Match the rapid measured-zero rule used by suggest_points.
                for j in 0..values.len() {
                    if values[j] != 0. {
                        continue;
                    }
                    if let Some(i) = ((j.saturating_sub(3))..j)
                        .rev()
                        .find(|&i| ids[j] - ids[i] <= 3 && values[i] >= 50.)
                    {
                        if onset == 0 || ids[j] < onset {
                            onset = (i + 1..=j)
                                .find(|&k| values[k] < 50.)
                                .map(|k| ids[k])
                                .unwrap_or(ids[j]);
                        }
                        break;
                    }
                }
            }
            let target = if onset > 0 {
                onset as usize
            } else {
                *available.last().unwrap()
            };
            let endpoint = *available
                .iter()
                .min_by_key(|n| (n.abs_diff(target), **n))
                .unwrap();
            let candidates: Vec<_> = available.into_iter().filter(|n| *n <= endpoint).collect();
            if candidates.len() <= 5 {
                candidates
            } else {
                let gap = (endpoint - 1) as f64 / 4.;
                let mut targets = Vec::new();
                for (limit, quantum) in [(400, 100), (150, 50), (30, 10), (30, 5), (1, 1)] {
                    if endpoint < limit {
                        continue;
                    }
                    targets = (1..4)
                        .map(|i| {
                            (((1. + gap * i as f64) / quantum as f64).round_ties_even()
                                * quantum as f64) as usize
                        })
                        .collect();
                    let anchors = [1, targets[0], targets[1], targets[2], endpoint];
                    if anchors.windows(2).all(|w| {
                        (w[1] as f64 - w[0] as f64) >= 0.5 * gap
                            && (w[1] as f64 - w[0] as f64) <= 1.5 * gap
                    }) {
                        break;
                    }
                }
                let mut picked = vec![1, endpoint];
                for target in targets {
                    if let Some(n) = candidates
                        .iter()
                        .filter(|n| !picked.contains(n))
                        .min_by_key(|n| (n.abs_diff(target), **n))
                    {
                        picked.push(*n);
                    }
                }
                picked.sort_unstable();
                picked
            }
        }
    };
    let mut profiles = Vec::new();
    let mut included = Vec::new();
    let mut omitted = Vec::new();
    let colors = if rate {
        vec![
            "#0072b2", "#d55e00", "#009e73", "#cc79a7", "#956700", "#332288", "#7b4428",
        ]
    } else {
        vec![
            "#97b4cd", "#8b0800", "#e51800", "#ff3e1c", "#ff5b00", "#ff9000",
        ]
    };
    for number in &chosen {
        // Formal numbers are strictly increasing but can have gaps.
        let Ok(idx) = numbers.binary_search(number) else {
            omitted.push(*number);
            continue;
        };
        let c = &formal[idx];
        if !complete(c) {
            omitted.push(*number);
            continue;
        }
        let branches = [c.charge_step.unwrap(), c.discharge_step];
        let mut data = Vec::with_capacity(2);
        for (side, n) in branches.into_iter().enumerate() {
            if land {
                let Some(step) = n.checked_sub(1).and_then(|i| land_steps.get(i as usize)) else {
                    break;
                };
                if !land_branch_valid(step, side) {
                    break;
                }
                let first = step.capacity_mah[0];
                let capacity = step
                    .capacity_mah
                    .iter()
                    .map(|q| (q - first) * (1000. / mass))
                    .collect::<Vec<_>>();
                data.push((capacity, step.voltage_v.clone()));
            } else {
                let Some(step) = step_index.get(&n).copied() else {
                    break;
                };
                if !ndax_branch_valid(step) {
                    break;
                }
                let raw = &points[step.start as usize..step.end as usize];
                let column = if side == 0 { 3 } else { 4 };
                let first = raw[0].fields[column] as f64;
                let capacity: Vec<_> = raw
                    .iter()
                    .map(|p| (p.fields[column] as f64 - first) * (1000. / mass))
                    .collect();
                let voltage: Vec<_> = raw.iter().map(|p| p.fields[1] as f64).collect();
                data.push((capacity, voltage));
            }
        }
        if data.len() != 2 {
            omitted.push(*number);
            continue;
        }
        let color = colors[included.len() % colors.len()];
        for (side, (capacity, voltage)) in data.into_iter().enumerate() {
            let label = if side == 0 {
                format!("Cycle {}", number)
            } else {
                String::new()
            };
            profiles.push(json!({"label":label,"color":color,"axis":0,"width":1.5,"marker":"none","x":capacity,"y":voltage}));
        }
        included.push(*number);
    }
    let mut series = vec![
        json!({"label":sample,"color":"#ed8e59","axis":0,"width":0,"marker":"circle","x":x,"y":y}),
    ];
    if !rate {
        series.push(json!({"label":"CE","color":"#ed8e59","axis":1,"width":0,"marker":"hollow","x":ex,"y":ey}));
    }
    let mut plots = vec![
        json!({"title":if rate {if en {"Full-cell rate"} else {"全电池倍率"}} else if en {"Full-cell cycling"} else {"全电池长循环"},
        "xlabel":if en {"Cycle number"} else {"循环号"},"ylabel":if en {"Discharge capacity (mAh/g)"} else {"放电比容量 (mAh/g)"},
        "rightLabel":if rate {""} else {"Coulombic efficiency (%)"},"grid":rate,"series":series}),
    ];
    if !profiles.is_empty() {
        plots.push(json!({"title":if en {"Charge and discharge"} else {"充放电曲线"},"xlabel":if en {"Specific capacity (mAh/g)"} else {"比容量 (mAh/g)"},"ylabel":if en {"Voltage (V)"} else {"电压 (V)"},"grid":false,"series":profiles}));
    }
    let mut summary = vec![
        json!([if en { "Mass" } else { "活性物质质量" }, mass, "mg"]),
        json!([if en { "Formation" } else { "活化圈数" }, formation, ""]),
    ];
    if rate {
        summary.push(json!([
            if en { "Stages" } else { "倍率段数" },
            metrics.len(),
            ""
        ]));
    } else if let Some(value) = metrics
        .first()
        .and_then(|r| r.get(5))
        .and_then(Value::as_f64)
    {
        summary.push(json!([
            if en { "Retention" } else { "容量保持率" },
            value,
            "%"
        ]));
    }
    let mut result = json!({"plots":plots,
        "tables":[{"title":if en {"Cycles"} else {"循环数据"},"headers":["Cycle","Instrument cycle","Charge (mAh)","Discharge (mAh)","Capacity (mAh/g)","CE (%)","Current (mA)","Program step"],"rows":rows},
        {"title":if en {"Metrics"} else {"分析指标"},"headers":headers,"rows":metrics}],
        "metrics":summary,"params":{"mass":mass,"formation":formation,"cycles":included,"omitted":omitted,"profileRanges":ranges}});
    if options["_audit"] == true {
        result["audit"] = json!({"records":cycles.iter().enumerate().map(|(i,c)| {
            let ce=c.charge.filter(|v|*v!=0.).and_then(|q|c.discharge.map(|d|100.*d/q));
            json!([i.checked_sub(formation).and_then(|k|numbers.get(k)),c.number,c.charge,c.discharge,ce,c.current,c.charge_step,c.discharge_step])
        }).collect::<Vec<_>>()});
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn manual_cycle_selection_defers_availability_to_drawing() {
        let choices = json!([30, 4, 1, 3, 30, 4]);
        assert_eq!(manual_cycles(&choices).unwrap(), [1, 3, 4, 30]);
        for bad in [
            json!([]),
            json!([0]),
            json!([-1]),
            json!([1.5]),
            json!(["1"]),
            json!("1"),
        ] {
            assert!(manual_cycles(&bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn ranges_cover_only_contiguous_drawable_cycle_numbers() {
        let nums = [1, 2, 3, 5, 7, 8, 10];
        assert_eq!(
            profile_ranges(&nums, |i| !matches!(i, 1 | 5)),
            [[1, 1], [3, 3], [5, 5], [7, 7], [10, 10]]
        );
        assert_eq!(
            profile_ranges(&nums, |_| true),
            [[1, 3], [5, 5], [7, 8], [10, 10]]
        );
        assert!(profile_ranges(&nums, |_| false).is_empty());
        assert!(profile_ranges(&[], |_| true).is_empty());
        assert_eq!(
            profile_ranges(&[usize::MAX], |_| true),
            [[usize::MAX, usize::MAX]]
        );
    }

    #[test]
    fn profile_requires_complete_valid_charge_and_discharge_steps() {
        let mut c = Cycle {
            number: 1,
            charge: Some(1.),
            discharge: Some(1.),
            current: 1.,
            program: 1,
            charge_step: Some(1),
            discharge_step: 2,
        };
        let step = |number, plating| crate::cex::Step {
            number,
            program_step: 1,
            cycle_marker: 1,
            plating,
            current_ma: 1.,
            capacity_mah: vec![0., 1.],
            voltage_v: vec![1., 2.],
            duration_s: 1.,
            issue: "",
        };
        let mut land = vec![step(1, false), step(2, true)];
        let empty = HashMap::new();
        assert!(has_profile(&c, true, &land, &empty));
        c.charge = Some(0.);
        assert!(!has_profile(&c, true, &land, &empty));
        c.charge = Some(1.);
        c.discharge = None;
        assert!(!has_profile(&c, true, &land, &empty));
        c.discharge = Some(1.);
        land[1].capacity_mah.pop();
        assert!(!has_profile(&c, true, &land, &empty));
        land[1].capacity_mah.push(1.);
        land[1].issue = "invalid";
        assert!(!has_profile(&c, true, &land, &empty));
        land[1].issue = "";
        land[1].plating = false;
        assert!(!has_profile(&c, true, &land, &empty));
        land[1].plating = true;
        c.discharge_step = 3;
        assert!(!has_profile(&c, true, &land, &empty));
        c.discharge_step = 2;
        let ndax = |number, start, end, flags| crate::ndax::Step {
            number,
            start,
            end,
            flags,
            half: 1,
            full: 1,
            peak: 1.,
            current: 1.,
            delta: 1.,
        };
        let charge = ndax(1, 0, 2, 0);
        let discharge = ndax(2, 2, 4, 0);
        let bad = ndax(2, 2, 3, 0);
        let flagged = ndax(2, 2, 4, 4);
        assert!(has_profile(
            &c,
            false,
            &[],
            &HashMap::from([(1, &charge), (2, &discharge)])
        ));
        assert!(!has_profile(&c, false, &[], &HashMap::from([(1, &charge)])));
        assert!(!has_profile(
            &c,
            false,
            &[],
            &HashMap::from([(1, &charge), (2, &bad)])
        ));
        assert!(!has_profile(
            &c,
            false,
            &[],
            &HashMap::from([(1, &charge), (2, &flagged)])
        ));
    }

    #[test]
    fn formation_uses_program_and_detects_ambiguity() {
        let c = |number, current, program| Cycle {
            number,
            charge: Some(1.),
            discharge: Some(1.),
            current,
            program,
            charge_step: None,
            discharge_step: 0,
        };
        assert_eq!(formation(&[c(1, 1., 1), c(2, 2., 2)], &[], false), Some(1));
        assert_eq!(formation(&[c(1, 1., 1), c(2, 1., 1)], &[], false), None);
        assert_eq!(formation(&[c(1, 1., 1), c(2, 2., 2)], &[], true), Some(0));
    }
}
