//! Half-cell validation and shared stability-window detection.
use std::slice;

// Configured current, duration and cutoff follow the four measured values.
// An absent termination condition is encoded as NaN.
fn complete(s: &[f64], plating: bool) -> bool {
    let (i, q, t, v, target, duration, cutoff) = (s[0], s[1], s[2], s[3], s[4], s[5], s[6]);
    if !i.is_finite()
        || !q.is_finite()
        || !target.is_finite()
        || target <= 0.
        || (if plating {
            i >= 0. || q <= 0.
        } else {
            i <= 0. || q < 0.
        })
        || (i.abs() - target).abs() > (0.03 * i.abs().max(target)).max(1e-5)
    {
        return false;
    }
    if !duration.is_nan() {
        return t.is_finite() && t >= duration * 0.99;
    }
    v.is_finite()
        && (if plating {
            v <= cutoff + 0.02
        } else {
            v >= cutoff - 0.02
        })
}

// SAFETY: rows has 14 doubles per pair. out has n doubles. NaN sends the pair
// back to the detailed diagnostic path, never to the valid-cycle count.
#[no_mangle]
pub unsafe extern "C" fn es_half_pairs(rows: *const f64, n: usize, out: *mut f64) -> i32 {
    if rows.is_null() || out.is_null() || n > isize::MAX as usize / 112 {
        return 1;
    }
    for (i, r) in slice::from_raw_parts(rows, n * 14)
        .chunks_exact(14)
        .enumerate()
    {
        *out.add(i) = if complete(&r[..7], true) && complete(&r[7..], false) {
            100.0 * r[8] / r[1]
        } else {
            f64::NAN
        };
    }
    0
}

// SAFETY: n hardware numbers and validity flags, n writable numbers. Missing
// or repeated hardware IDs must switch the entire formal series to index order.
#[no_mangle]
pub unsafe extern "C" fn es_half_formal(
    ids: *const i64,
    valid: *const u8,
    n: usize,
    mut skip: usize,
    out: *mut i64,
    start: *mut usize,
) -> i32 {
    if ids.is_null() || valid.is_null() || out.is_null() || start.is_null() {
        return 1;
    }
    let ids = slice::from_raw_parts(ids, n);
    let valid = slice::from_raw_parts(valid, n);
    let mut k = 0;
    while skip > 0 && k < n {
        if valid[k] != 0 {
            skip -= 1;
        }
        k += 1;
    }
    if skip != 0 {
        return 1;
    }
    *start = k;
    let tail = &ids[k..];
    let ordered = tail.iter().all(|&v| v >= 0) && tail.windows(2).all(|w| w[0] < w[1]);
    for (i, &v) in tail.iter().enumerate() {
        *out.add(i) = if ordered {
            let Some(number) = (v - tail[0]).checked_add(1) else {
                return 1;
            };
            number
        } else {
            i as i64 + 1
        };
    }
    0
}

fn median(values: &mut [f64]) -> f64 {
    values.sort_unstable_by(f64::total_cmp);
    let m = values.len() / 2;
    if values.len() % 2 == 0 {
        (values[m - 1] + values[m]) / 2.
    } else {
        values[m]
    }
}

fn window(points: &[(i64, f64)], first: i64, width: i64, buf: &mut [f64; 8]) -> usize {
    let left = points.partition_point(|p| p.0 < first);
    let mut n = 0;
    for &(id, y) in &points[left..] {
        if id - first >= width {
            break;
        }
        buf[n] = y;
        n += 1;
    }
    n
}

fn onset(points: &[(i64, f64)], last: i64) -> i64 {
    if points.len() < 12 {
        return 0;
    }
    let limit = last.min((last / 3).clamp(24, 100));
    let (mut baseline, mut after, mut deviation) = (-1., 0, 0.);
    let mut buf = [0.; 8];
    for first in 1..limit - 7 {
        let n = window(points, first, 8, &mut buf);
        if n < 7 {
            continue;
        }
        let centre = median(&mut buf[..n]);
        if centre <= baseline || buf[n - 1] - buf[0] > 5. {
            continue;
        }
        for v in &mut buf[..n] {
            *v = (*v - centre).abs();
        }
        let spread = median(&mut buf[..n]);
        if spread <= 1.5 {
            baseline = centre;
            after = first + 7;
            deviation = spread;
        }
    }
    if after == 0 {
        return 0;
    }
    let threshold = baseline - 2.0_f64.max(3. * 1.4826 * deviation);
    // Visit only windows with a recorded point. Gaps may span millions of cycles.
    let mut prev = after;
    let mut run = 0;
    for &(id, _) in points {
        for first in (id - 4).max(prev + 1)..=id.min(last - 4) {
            if first != prev + 1 {
                run = 0;
            }
            prev = first;
            let n = window(points, first, 5, &mut buf);
            if n < 4 || median(&mut buf[..n]) >= threshold {
                run = 0;
                continue;
            }
            run += 1;
            if run == 3 {
                let start = first - 2;
                return points
                    .iter()
                    .find(|&&(k, v)| k >= start && k < start + 5 && v < threshold)
                    .map_or(start, |p| p.0);
            }
        }
    }
    0
}

// SAFETY: ids and values have n entries. Result 0 denotes no sustained decline.
#[no_mangle]
pub unsafe extern "C" fn es_cycle_onset(
    ids: *const i64,
    values: *const f64,
    n: usize,
    out: *mut i64,
) -> i32 {
    if n == 0 || ids.is_null() || values.is_null() || out.is_null() {
        return 1;
    }
    let ids = slice::from_raw_parts(ids, n);
    if ids[0] < 0 || !ids.windows(2).all(|p| p[0] < p[1]) {
        return 1;
    }
    let pts: Vec<_> = ids
        .iter()
        .copied()
        .zip(slice::from_raw_parts(values, n).iter().copied())
        .filter(|p| (0.0..=105.).contains(&p.1))
        .collect();
    *out = onset(&pts, ids[n - 1]);
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn branch_limits() {
        let mut a = [-1., 1., 99., 0., 1., 100., f64::NAN];
        assert!(complete(&a, true));
        a[2] = 98.999;
        assert!(!complete(&a, true));
        assert!(complete(&[1., 0., 0., 0.98, 1., f64::NAN, 1.], false));
    }
    #[test]
    fn gap_and_onset() {
        let mut pts: Vec<_> = (1..=25).map(|i| (i, 98.)).collect();
        assert_eq!(onset(&pts, 100_000_000), 0);
        pts.extend((26..=35).map(|i| (i, 70.)));
        assert_eq!(onset(&pts, 35), 26);
    }
}
