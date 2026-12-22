//! Aurbach numeric kernels. Protocol checks and error messages remain in the caller.
use std::slice;

#[no_mangle]
pub unsafe extern "C" fn es_ace_capacity(
    values: *const f64,
    n: usize,
    start_time: f64,
    out: *mut f64,
) -> i32 {
    if values.is_null() || out.is_null() || n < 2 {
        return 1;
    }
    let a = slice::from_raw_parts(values, n);
    if start_time > 1.0
        || a.iter().any(|v| !v.is_finite())
        || a.windows(2).any(|w| w[1] - w[0] < -1e-5)
        || a[n - 1] <= a[0]
    {
        return 1;
    }
    *out = a[n - 1] - a[0];
    0
}

#[no_mangle]
pub unsafe extern "C" fn es_ace_efficiency(
    cycles: f64,
    qc: f64,
    qs: f64,
    qt: f64,
    out: *mut f64,
) -> i32 {
    if out.is_null() {
        return 1;
    }
    let cycling = cycles * qc;
    let denominator = cycling + qt;
    if denominator == 0.0 {
        return 1;
    }
    *out = 100.0 * (cycling + qs) / denominator;
    0
}

// Outputs contiguous group endpoints and exact medians of current.
#[no_mangle]
pub unsafe extern "C" fn es_ace_groups(
    steps: *const f64,
    programs: *const f64,
    statuses: *const i64,
    currents: *const f64,
    n: usize,
    starts: *mut usize,
    stops: *mut usize,
    medians: *mut f64,
    count: *mut usize,
) -> i32 {
    if steps.is_null()
        || programs.is_null()
        || statuses.is_null()
        || currents.is_null()
        || starts.is_null()
        || stops.is_null()
        || medians.is_null()
        || count.is_null()
    {
        return 1;
    }
    let (steps, programs, statuses, currents) = (
        slice::from_raw_parts(steps, n),
        slice::from_raw_parts(programs, n),
        slice::from_raw_parts(statuses, n),
        slice::from_raw_parts(currents, n),
    );
    if steps
        .iter()
        .chain(programs)
        .chain(currents)
        .any(|v| !v.is_finite())
    {
        return 1;
    }
    let mut groups = 0usize;
    let mut start = 0usize;
    while start < n {
        let mut stop = start + 1;
        while stop < n
            && steps[stop] == steps[start]
            && programs[stop] == programs[start]
            && statuses[stop] == statuses[start]
        {
            stop += 1;
        }
        let mut sorted = currents[start..stop].to_vec();
        sorted.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let mid = sorted.len() / 2;
        let median = if sorted.len() % 2 == 0 {
            (sorted[mid - 1] + sorted[mid]) / 2.0
        } else {
            sorted[mid]
        };
        *starts.add(groups) = start;
        *stops.add(groups) = stop;
        *medians.add(groups) = median;
        groups += 1;
        start = stop;
    }
    *count = groups;
    0
}
