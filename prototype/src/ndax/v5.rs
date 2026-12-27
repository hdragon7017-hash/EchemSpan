//! NDC 5 stores the program, clock and measurements in every sample.
//! Keep the range conversion per record, including when it changes within a step.
use super::{i32at, known_status, Point, Program};
use time::Date;

const PAGE: usize = 4096;
const RECORD: usize = 87;
const OFFSET: usize = 125;
const COUNT: usize = 45;

// mA per count. The sign denotes the instrument range family, not polarity.
fn scale(range: i32) -> Result<f64, String> {
    match range {
        -100_000_000 => Ok(10.),
        -200000 | -100000 | -60000 | -50000 | -40000 | -30000 | -20000 | -12000 | -10000
        | -6000 | -5000 | -3000 | -2000 | -1000 | 100 | 200 | 250 | 500 => Ok(0.01),
        -500 | -100 | 10 | 20 | 25 | 50 => Ok(0.001),
        -50 | -25 | -20 | -10 | 1 | 2 | 5 => Ok(0.0001),
        -5 | -2 | -1 => Ok(0.00001),
        1000 | 6000 | 10000 | 12000 | 20000 | 30000 | 40000 | 50000 | 60000 | 100000 | 200000 => {
            Ok(0.1)
        }
        0 => Ok(0.),
        _ => Err("Unsupported NDC 5 current range / 不支持的 NDC 5 电流量程".into()),
    }
}

// The device gives local calendar fields without an offset. Use a fixed time
// base for elapsed-time differences, independent of the computer's timezone.
fn clock(row: &[u8]) -> Option<i64> {
    let year = u16::from_le_bytes([row[75], row[76]]);
    if year == 0 {
        return None;
    }
    let date = Date::from_calendar_date(year.into(), row[77].try_into().ok()?, row[78]).ok()?;
    let local = date.with_hms(row[79], row[80], row[81]).ok()?;
    Some(local.assume_utc().unix_timestamp() * 1000)
}

pub(super) fn decode(data: &[u8]) -> Result<(Vec<Point>, Vec<Program>), String> {
    if data.len() < 2 * PAGE || data.len() % PAGE != 0 || data[..4] != [1, 0, 5, 0] {
        return Err("Invalid or truncated NDC 5 data / NDC 5 主数据不完整".into());
    }
    let mut points = Vec::new();
    let mut programs: Vec<Program> = Vec::new();
    let mut last_index = 0;
    for page in data[PAGE..].chunks_exact(PAGE) {
        for row in page[OFFSET..OFFSET + COUNT * RECORD].chunks_exact(RECORD) {
            // The bytes preceding the marker may contain a page pointer even
            // in an unused slot. Never ignore a damaged non-empty record.
            if row[7] == 0 && row[8..86].iter().all(|v| *v == 0) {
                continue;
            }
            let index = i32at(row, 8) as u32;
            let cycle = (i32at(row, 12) as u32)
                .checked_add(1)
                .ok_or("Invalid NDC 5 cycle")?;
            let id = u32::from(row[16]);
            let status = u32::from(row[17]);
            if row[7] != 0x55 || index <= last_index || id == 0 || !known_status(row[17]) {
                return Err("Invalid NDC 5 sample or step / NDC 5 记录或工步异常".into());
            }
            last_index = index;
            if !programs
                .last()
                .is_some_and(|p| (p.cycle, p.id, p.status) == (cycle, id, status))
            {
                programs.push(Program { cycle, id, status });
            }
            let factor = scale(i32at(row, 82))?;
            let current = i32at(row, 35);
            let totals = [43, 51, 59, 67]
                .map(|offset| i64::from_le_bytes(row[offset..offset + 8].try_into().unwrap()));
            if factor == 0. && (current != 0 || totals != [0; 4]) {
                return Err("Missing NDC 5 current range / NDC 5 电流量程缺失".into());
            }
            let [qc, qd, ec, ed] = totals.map(|v| v as f64 * factor / 3600.);
            let ms = u64::from_le_bytes(row[23..31].try_into().unwrap());
            points.push(Point {
                index,
                step: programs.len() as u32,
                fields: [
                    ms as f64 / 1000.,
                    i32at(row, 31) as f64 / 10000.,
                    current as f64 * factor,
                    qc,
                    qd,
                    ec,
                    ed,
                ]
                .map(|v| v as f32),
                stamp: clock(row).ok_or("Invalid NDC 5 date / NDC 5 记录时间无效")?,
                elapsed: 0.,
            });
        }
    }
    if points.is_empty() {
        return Err("No NDC 5 records / NDC 5 无有效记录".into());
    }
    Ok((points, programs))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample() -> Vec<u8> {
        let mut data = vec![0; 2 * PAGE];
        data[..4].copy_from_slice(&[1, 0, 5, 0]);
        let row = &mut data[PAGE + OFFSET..][..RECORD];
        row[7] = 0x55;
        row[8] = 1;
        row[16] = 2;
        row[17] = 2;
        row[23..31].copy_from_slice(&12345_u64.to_le_bytes());
        row[31..35].copy_from_slice(&(-1250_i32).to_le_bytes());
        row[35..39].copy_from_slice(&(-10000_i32).to_le_bytes());
        row[51..59].copy_from_slice(&36000000_i64.to_le_bytes());
        row[67..75].copy_from_slice(&18000000_i64.to_le_bytes());
        row[75..82].copy_from_slice(&[0xe8, 7, 2, 29, 23, 59, 59]);
        row[82] = 1;
        data
    }

    #[test]
    fn signed_values_and_hardware_cycle_boundary() {
        let mut data = sample();
        let start = PAGE + OFFSET;
        data.copy_within(start..start + RECORD, start + RECORD);
        data[start + RECORD + 8] = 2;
        data[start + RECORD + 12] = 1;
        let (points, programs) = decode(&data).unwrap();
        assert_eq!(points.len(), 2);
        assert_eq!(points[0].fields, [12.345, -0.125, -1., 0., 1., 0., 0.5]);
        assert_eq!(points[0].stamp, 1709251199000);
        assert_eq!(points[1].step, 2);
        assert_eq!(programs[1].cycle, 2);
        assert_eq!(programs[1].id, 2);
    }

    #[test]
    fn rejects_damaged_records_instead_of_returning_a_partial_frame() {
        let mut data = sample();
        assert!(decode(&data[..data.len() - 1]).is_err());
        let start = PAGE + OFFSET;
        data.copy_within(start..start + RECORD, start + RECORD);
        assert!(decode(&data).is_err()); // duplicate index
        data[start + RECORD + 8] = 2;
        for (offset, invalid) in [(7, 0), (17, 255), (77, 13), (78, 31), (82, 0), (82, 42)] {
            let mut damaged = data.clone();
            damaged[start + RECORD + offset] = invalid;
            assert!(decode(&damaged).is_err(), "offset {offset}");
        }
    }
}
