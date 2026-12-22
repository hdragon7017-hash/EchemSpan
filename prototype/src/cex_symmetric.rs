//! LAND symmetric-cell records, preserving clock discontinuities and blank slots.
use crate::analysis::{median, polarization, Half, Trace};
use std::{fs, path::Path};
#[derive(Clone, Copy)]
struct Sample {
    clock: u32,
    voltage: i16,
    current: i16,
    blank: bool,
}
struct Active {
    mode: i32,
    lo: usize,
    id: i32,
    scale: Option<f64>,
    end: Option<usize>,
}
fn u32_at(b: &[u8], i: usize) -> u32 {
    u32::from_le_bytes(b[i..i + 4].try_into().unwrap())
}
pub fn analyze(path: &Path) -> Result<Trace, String> {
    let data = fs::read(path).map_err(|e| e.to_string())?;
    if data.len() < 80
        || data.len() % 16 != 0
        || !data.starts_with(&[0x10, 0x11, 0x09, 0x88, 1, 0, 4, 0])
        || !matches!(&data[24..28], [5, 0xe0, 0x0a, 0xc0] | [6, 0xe0, 0x0a, 0xc0])
    {
        return Err("Unsupported CEX header".into());
    }
    let mut samples = Vec::new();
    let mut pending = Vec::new();
    let mut active: Vec<Active> = Vec::new();
    let mut marker = None;
    let mut mode: Option<i32> = None;
    let mut offset = 64;
    while offset < data.len() {
        let signature = u32_at(&data, offset);
        if signature < 0xffff0000 {
            // The legacy reader keeps the initial data and the terminal segment.
            // Before the first control, defer samples until the first control is seen.
            pending.push(Sample {
                clock: signature,
                voltage: i16::from_le_bytes(data[offset + 4..offset + 6].try_into().unwrap()),
                current: i16::from_le_bytes(data[offset + 6..offset + 8].try_into().unwrap()),
                blank: data[offset..offset + 16].iter().all(|v| *v == 0),
            });
            offset += 16;
            continue;
        }
        if mode.is_some() {
            samples.append(&mut pending);
        } else {
            pending.clear();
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
                return Err("Incomplete CEX block".into());
            }
            offset = end + 16;
            continue;
        }
        let kind = key & 0xffff;
        if !matches!(signature, 0xffffcccc | 0xffffcccd)
            || !matches!(kind, 0x22 | 0x33 | 0x44 | 0x88 | 0xb1 | 0xb2)
        {
            return Err("Unknown CEX control".into());
        }
        if kind == 0x44 {
            marker = Some(((state & 0x7fff) as i32, value));
        }
        if kind == 0x22 {
            let k = (value & 255) as i32;
            mode = Some(k);
            if matches!(k, 2 | 3) {
                let id = marker
                    .filter(|(_, direction)| *direction == u32::from(k == 2))
                    .map_or(-1, |(id, _)| id);
                let scale = match (value >> 8) & 255 {
                    5 => Some(1.),
                    4 => Some(10.),
                    _ => None,
                };
                active.push(Active {
                    mode: k,
                    lo: samples.len(),
                    id,
                    scale,
                    end: None,
                });
            } else if k == 0x70 {
                if let Some(a) = active.last_mut() {
                    if a.end.is_none() {
                        a.end = Some(samples.len());
                    }
                }
            } else {
                return Err("Unsupported CEX step".into());
            }
            marker = None;
        }
        offset += 16;
    }
    samples.append(&mut pending);
    if active.len() < 2 {
        return Err("No polarity reversal".into());
    }
    let mut start = 0;
    if active[0].mode == active[1].mode {
        if active.len() < 3 || active[1].mode == active[2].mode {
            return Err("Ambiguous CEX preplating".into());
        }
        let first = samples.get(active[0].lo).ok_or("Empty step")?.clock as i64;
        let second = samples.get(active[1].lo).ok_or("Empty step")?.clock as i64;
        let third = samples.get(active[2].lo).ok_or("Empty step")?.clock as i64;
        if second - first < 3 * (third - second) || third <= second {
            return Err("Ambiguous CEX preplating".into());
        }
        start = 1;
    }
    let begin = active[start].lo;
    let mut x = Vec::new();
    let mut y = Vec::new();
    let mut indices = Vec::new();
    let mut elapsed = 0.;
    let mut last: Option<f64> = None;
    let mut corrections = 0;
    for (i, p) in samples.iter().enumerate().skip(begin) {
        if p.blank {
            continue;
        }
        let time = p.clock as f64 * 0.01;
        if let Some(prev) = last {
            corrections += usize::from(time < prev);
            elapsed += (time - prev).max(0.);
        }
        last = Some(time);
        indices.push(i);
        x.push(elapsed / 3600.);
        y.push(p.voltage as f64 * (data[24] as f64 / 32256.) * 1000.);
    }
    if x.len() < 2 {
        return Err("Too few valid points".into());
    }
    let mut halves = Vec::new();
    for (i, a) in active.iter().enumerate().skip(start) {
        let next = active.get(i + 1).map(|n| n.lo);
        let end = a.end.or(next).unwrap_or(samples.len());
        if a.lo > end || end > samples.len() {
            return Err("Invalid CEX bounds".into());
        }
        let mut current: Vec<_> = samples[a.lo..end]
            .iter()
            .filter(|p| !p.blank)
            .map(|p| (p.current as f64).abs())
            .collect();
        let value = if current.is_empty() {
            None
        } else {
            a.scale
                .map(|s| median(&mut current) * s / 32256.)
                .filter(|v| *v != 0.)
        };
        let lo = indices.partition_point(|v| *v < a.lo);
        let hi = indices.partition_point(|v| *v < end);
        halves.push(Half {
            lo,
            hi,
            kind: a.mode,
            id: a.id,
            current: value,
            closed: a.end.is_some() || next.is_some(),
        });
    }
    let (cycles, skipped) = polarization(&halves, &x, &y);
    Ok(Trace {
        audit: (
            (samples[indices[0]].clock as f64 * 0.01 - samples[0].clock as f64 * 0.01) / 3600.,
            start != 0,
            samples.len() - begin - indices.len(),
            corrections,
        ),
        x,
        y,
        cycles,
        skipped,
    })
}
