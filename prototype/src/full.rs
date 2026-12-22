use std::slice;
#[no_mangle]
pub unsafe extern "C" fn es_full_points(
    ids: *const i64,
    discharge: *const f64,
    charge: *const f64,
    n: usize,
    mass: f64,
    numbers: *mut i64,
    capacities: *mut f64,
    efficiency: *mut f64,
) -> i32 {
    if ids.is_null()
        || discharge.is_null()
        || charge.is_null()
        || numbers.is_null()
        || capacities.is_null()
        || efficiency.is_null()
        || mass == 0.0
    {
        return 1;
    }
    let ids = slice::from_raw_parts(ids, n);
    let d = slice::from_raw_parts(discharge, n);
    let c = slice::from_raw_parts(charge, n);
    let monotonic = ids.windows(2).all(|w| w[0] < w[1]);
    if n > 0
        && monotonic
        && ids[n - 1]
            .checked_sub(ids[0])
            .and_then(|x| x.checked_add(1))
            .is_none()
    {
        return 1;
    }
    for i in 0..n {
        *numbers.add(i) = if monotonic {
            ids[i] - ids[0] + 1
        } else {
            (i + 1) as i64
        };
        *capacities.add(i) = d[i] * 1000.0 / mass;
        *efficiency.add(i) = if c[i] != 0.0 {
            100.0 * d[i] / c[i]
        } else {
            f64::NAN
        };
    }
    0
}
#[no_mangle]
pub unsafe extern "C" fn es_full_ranges(
    steps: *const i64,
    n: usize,
    starts: *mut usize,
    stops: *mut usize,
    count: *mut usize,
) -> i32 {
    if steps.is_null() || starts.is_null() || stops.is_null() || count.is_null() {
        return 1;
    }
    let steps = slice::from_raw_parts(steps, n);
    let (mut i, mut k) = (0, 0);
    while i < n {
        let mut j = i + 1;
        while j < n && steps[j] == steps[i] {
            j += 1;
        }
        *starts.add(k) = i;
        *stops.add(k) = j;
        k += 1;
        i = j;
    }
    *count = k;
    0
}
#[no_mangle]
pub unsafe extern "C" fn es_full_retention(
    numbers: *const i64,
    caps: *const f64,
    n: usize,
    out: *mut f64,
    indices: *mut i64,
) -> i32 {
    if numbers.is_null() || caps.is_null() || out.is_null() || indices.is_null() {
        return 1;
    }
    let c = slice::from_raw_parts(caps, n);
    let nums = slice::from_raw_parts(numbers, n);
    let first = match c.iter().position(|x| *x > 0.0) {
        Some(i) => i,
        None => return 1,
    };
    *out = 100.0 * c[n - 1] / c[first];
    *indices = first as i64;
    *indices.add(1) = -1;
    for i in 0..n {
        if nums[i] > nums[first] && c[i] <= 0.8 * c[first] {
            *indices.add(1) = i as i64;
            break;
        }
    }
    0
}

// Add only when the sum is exact (FastTwoSum). Otherwise Python's rational
// statistics.mean remains authoritative. A single final division is rounded.
fn exact_mean(values: &[f64]) -> Option<f64> {
    let mut sum = 0.0_f64;
    for &x in values {
        let (a, b) = if sum.abs() >= x.abs() {
            (sum, x)
        } else {
            (x, sum)
        };
        sum = a + b;
        if !sum.is_finite() || sum - a != b {
            return None;
        }
    }
    Some(sum / values.len() as f64)
}

// SAFETY: currents and ends each hold k items, capacities n, and out 3*k.
// Ends are offsets into the packed valid discharge capacities, not cycle IDs.
#[no_mangle]
pub unsafe extern "C" fn es_full_rate(
    currents: *const f64,
    ends: *const usize,
    k: usize,
    capacities: *const f64,
    n: usize,
    mass: f64,
    out: *mut f64,
) -> i32 {
    if currents.is_null()
        || ends.is_null()
        || capacities.is_null()
        || out.is_null()
        || k == 0
        || !mass.is_finite()
        || mass <= 0.0
    {
        return 1;
    }
    let currents = slice::from_raw_parts(currents, k);
    let ends = slice::from_raw_parts(ends, k);
    let caps = slice::from_raw_parts(capacities, n);
    if ends[k - 1] != n || !ends.windows(2).all(|w| w[0] <= w[1]) {
        return 1;
    }
    let initial = &caps[..ends[0]];
    let first = currents[0];
    let mut left = false;
    let mut start = 0;
    for (i, &end) in ends.iter().enumerate() {
        let current = currents[i];
        let block = &caps[start..end];
        start = end;
        let mut row = [f64::NAN, 0., f64::NAN];
        if !block.is_empty() {
            let Some(avg) = exact_mean(block) else {
                return 1;
            };
            row[0] = avg * 1000. / mass;
        }
        if i > 0 && current != 0. && first != 0. {
            if (current - first).abs() > 0.03 * current.abs().max(first.abs()) {
                left = true;
            } else if left && !initial.is_empty() && !block.is_empty() {
                let len = block.len().min(initial.len());
                row[1] = len as f64;
                let Some(base) = exact_mean(&initial[..len]) else {
                    return 1;
                };
                if base > 0. {
                    let Some(avg) = exact_mean(&block[..len]) else {
                        return 1;
                    };
                    row[2] = 100. * avg / base;
                }
            }
        }
        out.add(i * 3).copy_from_nonoverlapping(row.as_ptr(), 3);
    }
    0
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn mean_or_fallback() {
        assert_eq!(exact_mean(&[1., 0.5, 0.25]), Some(1.75 / 3.));
        assert_eq!(exact_mean(&[1., 1e-20]), None);
    }
}
