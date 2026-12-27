//! Shared single-stream and split-NDC reader. The desktop owns program XML, units presented
//! to the user and localized diagnostics. Never send a partial frame.
use crate::analysis::{f32at, i32at, median, read_entry};
use std::{fs::File, io::Write, path::Path};

mod v5;

fn known_status(status: u8) -> bool {
    matches!(status, 1..=5 | 7..=10 | 13 | 16 | 17 | 19..=22 | 26 | 27)
}

#[derive(Clone, Copy)]
struct Layout {
    version: u8,
    step_size: usize,
    run_size: usize,
    legacy_units: bool,
}

impl Layout {
    fn new(version: u8) -> Result<Self, String> {
        let (step_size, run_size) = match version {
            11 => (37, 47),
            14 => (37, 55),
            16 | 17 => (100, 100),
            _ => return Err("unsupported version".into()),
        };
        Ok(Self {
            version,
            step_size,
            run_size,
            legacy_units: matches!(version, 11 | 16),
        })
    }

    fn slots<'a>(
        &self,
        bytes: &'a [u8],
        kind: u8,
        size: usize,
    ) -> Result<impl Iterator<Item = &'a [u8]>, String> {
        if bytes.len() < 8192 || bytes.len() % 4096 != 0 || bytes[..4] != [kind, 0, self.version, 0]
        {
            return Err("incomplete or mixed NDC layout".into());
        }
        // The last four bytes of each page are never sample data.
        Ok(bytes[4096..]
            .chunks_exact(4096)
            .flat_map(move |page| page[132..4092].chunks_exact(size)))
    }
}

// Incremental sums within each gap, matching pandas' compensated group cumsum.
#[derive(Default)]
struct Sum {
    value: f64,
    correction: f64,
}
impl Sum {
    fn add(&mut self, v: f64) -> f64 {
        let y = v - self.correction;
        let next = self.value + y;
        self.correction = (next - self.value) - y;
        self.value = next;
        next
    }
}

#[derive(Default)]
struct Anchor {
    step: u32,
    time: f64,
    stamp_ms: i64,
    dt: f64,
    totals: [f64; 4],
    elapsed: Sum,
    charge: Sum,
    energy: Sum,
}

impl Anchor {
    fn load(row: &[u8], step: u32, legacy: bool) -> Result<Self, String> {
        let ms = i16::from_le_bytes(row[45..47].try_into().unwrap());
        if !(0..1000).contains(&ms) || i32at(row, 29) < 0 {
            return Err("invalid clock".into());
        }
        let totals = [5, 9, 13, 17].map(|p| {
            let v = f32at(row, p);
            if legacy {
                v / 3600.
            } else {
                v * 1000.
            }
        });
        Ok(Self {
            step,
            time: i32at(row, 0) as f64 / 1000.,
            dt: i32at(row, 29) as f64 / 1000.,
            stamp_ms: i32at(row, 33) as i64 * 1000 + ms as i64,
            totals,
            ..Self::default()
        })
    }

    fn point(
        &mut self,
        index: u32,
        voltage: f64,
        current: f64,
        gap: bool,
        interpolate: bool,
    ) -> Result<Point, String> {
        if self.step == 0 {
            return Err("no initial timer".into());
        }
        let mut values = if interpolate {
            self.totals.map(f64::abs)
        } else {
            self.totals
        };
        let mut elapsed = 0.;
        if gap {
            elapsed = self.elapsed.add(self.dt);
            let dq = self.dt * current / 3600.;
            let charge = self.charge.add(dq);
            let energy = self.energy.add(dq * voltage);
            values[0] += charge.max(0.);
            values[1] += (-charge).max(0.);
            values[2] += energy.max(0.);
            values[3] += (-energy).max(0.);
        }
        // Delegate unusually long timer gaps to the compatibility reader.
        if elapsed > 1e6 {
            return Err("gap too large".into());
        }
        let stamp = self.stamp_ms;
        let fields = [
            self.time + elapsed,
            voltage,
            current,
            values[0],
            values[1],
            values[2],
            values[3],
        ]
        .map(|v| v as f32);
        if fields.iter().any(|v| !v.is_finite()) {
            return Err("non-finite field".into());
        }
        Ok(Point {
            index,
            step: self.step,
            fields,
            stamp,
            elapsed,
        })
    }
}

pub(crate) struct Point {
    pub(crate) index: u32,
    pub(crate) step: u32,
    // Timer (s), V, mA, charge/discharge mAh, charge/discharge mWh.
    pub(crate) fields: [f32; 7],
    pub(crate) stamp: i64,
    pub(crate) elapsed: f64,
}

pub(crate) struct Program {
    pub(crate) cycle: u32,
    pub(crate) id: u32,
    pub(crate) status: u32,
}

pub(crate) struct Step {
    pub(crate) number: u32,
    pub(crate) start: u32,
    pub(crate) end: u32,
    pub(crate) flags: u32,
    pub(crate) half: u32,
    pub(crate) full: u32,
    pub(crate) peak: f32,
    pub(crate) current: f64,
    pub(crate) delta: f64,
}

#[derive(Default)]
struct Pairing {
    next_half: u32,
    deposition: bool,
    next_full: u32,
    first_direction: Option<bool>,
    pending: Option<u32>,
}
impl Pairing {
    fn groups(&mut self, program: &Program) -> (u32, u32) {
        // Half-cell deposition opens a pair; stripping can be unmatched.
        let discharge = matches!(program.status, 2 | 20);
        let half = if matches!(program.status, 1 | 2) {
            if discharge || !self.deposition {
                self.next_half += 1;
            }
            self.deposition = discharge;
            self.next_half
        } else {
            0
        };
        // Full cells may start in either direction. Never pair over a change
        // of hardware cycle, even if the next step is the opposite direction.
        let full = if matches!(program.status, 1 | 2 | 7 | 20) {
            let first = *self.first_direction.get_or_insert(discharge);
            if discharge == first || self.pending != Some(program.cycle) {
                self.next_full += 1;
                self.pending = Some(program.cycle);
            } else {
                self.pending = None;
            }
            self.next_full
        } else {
            0
        };
        (half, full)
    }
}

pub(crate) fn summarize(points: &[Point], programs: &[Program]) -> Result<Vec<Step>, String> {
    let mut steps = Vec::new();
    let mut pairing = Pairing::default();
    let mut start = 0;
    let mut currents = Vec::new();
    while start < points.len() {
        let first = &points[start];
        let program = programs
            .get(first.step as usize - 1)
            .ok_or("unknown step")?;
        let mut end = start + 1;
        while end < points.len() && points[end].step == first.step {
            end += 1;
        }
        if end < points.len() && points[end].step < first.step {
            return Err("noncontiguous step".into());
        }
        let capacity = if matches!(program.status, 2 | 20) {
            4
        } else {
            3
        };
        let mut peak = first.fields[capacity];
        let mut flags = u32::from(!(-0.1..=1.).contains(&(first.fields[0] as f64)));
        currents.clear();
        let mut prev = first;
        for p in &points[start..end] {
            if p.fields[0] as f64 - (prev.fields[0] as f64) < -0.1 {
                flags |= 2;
            }
            if p.fields[capacity] as f64 - (prev.fields[capacity] as f64) < -1e-5 {
                flags |= 4;
            }
            peak = peak.max(p.fields[capacity]);
            currents.push(p.fields[2] as f64);
            prev = p;
        }
        if prev.index - first.index != (end - start - 1) as u32 {
            flags |= 8;
        }
        let delta = prev.fields[capacity] as f64 - first.fields[capacity] as f64;
        if delta < -1e-6 {
            flags |= 16;
        }
        let (half, full) = pairing.groups(program);
        steps.push(Step {
            number: first.step,
            start: start as u32,
            end: end as u32,
            flags,
            half,
            full,
            peak,
            current: median(&mut currents),
            delta,
        });
        start = end;
    }
    Ok(steps)
}

pub(crate) fn validate_entry_count(count: usize) -> Result<(), String> {
    if count > 10000 {
        Err("Too many NDAX archive entries / NDAX 文件条目过多".into())
    } else {
        Ok(())
    }
}
pub(crate) fn decode(path: &Path) -> Result<(Vec<Point>, Vec<Program>), String> {
    let file = File::open(path).map_err(|e| e.to_string())?;
    let mut zip = zip::ZipArchive::new(file).map_err(|e| e.to_string())?;
    validate_entry_count(zip.len())?;
    let data = read_entry(&mut zip, "data.ndc")?;
    if data.get(2) == Some(&5) {
        if zip.file_names().any(|name| matches!(name, "data_step.ndc" | "data_runInfo.ndc")) {
            return Err("Mixed single-stream and split NDC files / NDC 数据布局混用".into());
        }
        return v5::decode(&data);
    }
    let layout = Layout::new(*data.get(2).ok_or("missing header")?)?;
    let info = read_entry(&mut zip, "data_step.ndc")?;
    let mut programs = Vec::new();
    for row in layout.slots(&info, 7, layout.step_size)? {
        if i32at(row, if layout.step_size == 37 { 4 } else { 33 }) == 0 {
            continue;
        }
        if i32at(row, 0) < 0
            || i32at(row, 4) <= 0
            || !known_status(row[24])
        {
            return Err("invalid program".into());
        }
        programs.push(Program {
            cycle: i32at(row, 0) as u32 + 1,
            id: i32at(row, 4) as u32,
            status: row[24] as u32,
        });
    }
    drop(info);
    let run = read_entry(&mut zip, "data_runInfo.ndc")?;
    // Validate the data page count before subtracting the header page.
    let samples = layout.slots(&data, 1, 8)?;
    let mut slots = vec![(0u32, 0u32); (data.len() / 4096 - 1) * 495];
    let mut prev = None;
    let mut number = 0;
    for (k, row) in layout.slots(&run, 18, layout.run_size)?.enumerate() {
        let index = i32at(row, 41);
        if index == 0 {
            continue;
        }
        let raw = i32at(row, 37);
        // Count transitions before deduplication, not absolute instrument IDs.
        if Some(raw) != prev {
            number += 1;
            prev = Some(raw);
        }
        let slot = slots
            .get_mut((index as usize).wrapping_sub(1))
            .ok_or("run index out of range")?;
        // Version 16 retains duplicate join keys in the reference reader.
        // It requires a one-to-many join rather than one record per sample.
        if slot.0 != 0 && layout.version == 16 {
            return Err("NDC 16 duplicate timer".into());
        }
        if slot.0 == 0 {
            let per_page = 3960 / layout.run_size;
            *slot = (
                number,
                ((k / per_page + 1) * 4096 + 132 + (k % per_page) * layout.run_size) as u32,
            );
        }
    }
    let interpolate = layout
        .slots(&data, 1, 8)?
        .zip(&slots)
        .any(|(row, s)| s.0 == 0 && f32at(row, 0) != 0.);
    let mut anchor = Anchor::default();
    let mut points = Vec::with_capacity(slots.len());
    for (i, (sample, (step, pos))) in samples.zip(slots).enumerate() {
        let mut v = f32at(sample, 0);
        if v == 0. {
            continue;
        }
        let mut current = f32at(sample, 4);
        if layout.legacy_units {
            v *= 1e-4;
        } else {
            current *= 1000.;
        }
        if step != 0 {
            anchor = Anchor::load(&run[pos as usize..], step, layout.legacy_units)?;
        }
        points.push(anchor.point(i as u32 + 1, v, current, step == 0, interpolate)?);
    }
    if points.is_empty() {
        return Err("no records".into());
    }
    Ok((points, programs))
}

// ESFRAME2: little-endian u64 counts, 52-byte points then 56-byte steps.
// Serialize fields explicitly to avoid platform padding or pointer lifetimes.
pub fn write_frame(path: &Path, mut out: impl Write) -> Result<(), String> {
    let (points, programs) = decode(path)?;
    let steps = summarize(&points, &programs)?;
    let mut send = |bytes: &[u8]| out.write_all(bytes).map_err(|e| e.to_string());
    send(b"ESFRAME2")?;
    send(&(points.len() as u64).to_le_bytes())?;
    send(&(steps.len() as u64).to_le_bytes())?;
    for p in &points {
        send(&p.index.to_le_bytes())?;
        send(&p.step.to_le_bytes())?;
        for value in p.fields {
            send(&value.to_le_bytes())?;
        }
        // Keep anchor and elapsed separate. pandas picks us or ns resolution
        // for the whole column based on its floating-point time increments.
        send(&p.stamp.to_le_bytes())?;
        send(&p.elapsed.to_le_bytes())?;
    }
    for s in steps {
        let program = &programs[s.number as usize - 1];
        for v in [
            s.number,
            s.start,
            s.end,
            program.cycle,
            program.id,
            program.status,
            s.flags,
            s.half,
            s.full,
        ] {
            send(&v.to_le_bytes())?;
        }
        send(&s.peak.to_le_bytes())?;
        send(&s.current.to_le_bytes())?;
        send(&s.delta.to_le_bytes())?;
    }
    out.flush().map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn archive_entry_limit_is_inclusive() {
        assert!(validate_entry_count(10000).is_ok());
        assert!(validate_entry_count(10001).is_err());
    }

    #[test]
    fn cycle_directions_and_orphans() {
        let mut pairs = Pairing::default();
        let mut add = |cycle, status| {
            pairs.groups(&Program {
                cycle,
                id: 1,
                status,
            })
        };
        assert_eq!(add(1, 2), (1, 1));
        assert_eq!(add(1, 4), (0, 0));
        assert_eq!(add(1, 1), (1, 1));
        assert_eq!(add(2, 2), (2, 2));
        assert_eq!(add(3, 2), (3, 3));
        assert_eq!(add(4, 1), (3, 4));
        assert_eq!(add(4, 1), (4, 4));
        assert_eq!(add(5, 20), (0, 5));
        assert_eq!(add(5, 7), (0, 5));
    }

    #[test]
    fn missing_anchor_and_incomplete_pages_are_rejected() {
        assert!(Anchor::default().point(1, 1., 1., true, true).is_err());
        assert!(Layout::new(11)
            .unwrap()
            .slots(&[1, 0, 11, 0], 1, 8)
            .is_err());
        assert!(Layout::new(12).is_err());
    }

    #[test]
    fn step_quality_checks_use_raw_f32_fields_and_f64_deltas() {
        let point = |index, time, capacity, current| Point {
            index,
            step: 1,
            stamp: 0,
            elapsed: 0.,
            fields: [time, 1., current, 0., capacity, 0., 0.],
        };
        let rows = [point(1, 2., 0.8, -2.), point(3, 1., 0.1, -1.)];
        let steps = summarize(
            &rows,
            &[Program {
                cycle: 1,
                id: 1,
                status: 2,
            }],
        )
        .unwrap();
        assert_eq!(steps[0].flags, 31);
        assert_eq!(steps[0].peak, 0.8_f32);
        assert_eq!(steps[0].current, -1.5);
        assert_eq!(steps[0].delta, 0.1_f32 as f64 - 0.8_f32 as f64);
    }
}
