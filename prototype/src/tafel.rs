//! All inputs are borrowed for the duration of the call. No state crosses analyses.
use std::slice;

// Compensated reductions keep small changes in potential and log current visible.
#[derive(Default)]
struct Sum {
    sum: f64,
    error: f64,
}
impl Sum {
    fn add(&mut self, v: f64) {
        let adjusted = v - self.error;
        let next = self.sum + adjusted;
        self.error = (next - self.sum) - adjusted;
        self.sum = next;
    }
}

enum Fit {
    Valid([f64; 4]),
    Skip,
    Review,
}

fn fit(x: &[f64], y: &[f64], mask: Option<&[u8]>, low: f64, high: f64, sign: i32) -> Fit {
    let mut sx = Sum::default();
    let mut sy = Sum::default();
    let (mut min, mut max) = (f64::INFINITY, f64::NEG_INFINITY);
    let mut y_scale = 1.0_f64;
    let mut first = [0.0; 3];
    let mut distinct = 0;
    let mut n = 0;
    for (i, &v) in x.iter().enumerate() {
        if !(low <= v && v <= high) {
            continue;
        }
        if mask.is_some_and(|m| m[i] == 0) {
            return Fit::Skip;
        }
        if distinct < 3 && !first[..distinct].contains(&v) {
            first[distinct] = v;
            distinct += 1;
        }
        min = min.min(v);
        max = max.max(v);
        y_scale = y_scale.max(y[i].abs());
        sx.add(v);
        sy.add(y[i]);
        n += 1;
    }
    if distinct < 3 {
        return Fit::Skip;
    }
    // Preserve the NumPy rank decision on ill-conditioned intervals.
    if max - min <= 1e-5 * min.abs().max(max.abs()).max(1.0) {
        return Fit::Review;
    }
    let count = n as f64;
    let (mx, my) = (sx.sum / count, sy.sum / count);
    let (mut xx, mut xy, mut yy) = (Sum::default(), Sum::default(), Sum::default());
    for (&v, &j) in x.iter().zip(y) {
        if low <= v && v <= high {
            let (dx, dy) = (v - mx, j - my);
            xx.add(dx * dx);
            xy.add(dx * dy);
            yy.add(dy * dy);
        }
    }
    if yy.sum <= f64::EPSILON * y_scale * y_scale * count * 128.0 {
        return Fit::Review;
    }
    let slope = xy.sum / xx.sum;
    let intercept = my - slope * mx;
    if slope.abs() * (max - min) <= 1e-9 * y_scale {
        return Fit::Review;
    }
    if slope * (sign as f64) <= 0.0 {
        return Fit::Skip;
    }
    let mut rss = Sum::default();
    for (&v, &j) in x.iter().zip(y) {
        if low <= v && v <= high {
            let residual = j - (slope * v + intercept);
            rss.add(residual * residual);
        }
    }
    let out = [slope, intercept, 1.0 - rss.sum / yy.sum, count];
    if out.iter().all(|a| a.is_finite()) {
        Fit::Valid(out)
    } else {
        Fit::Review
    }
}

// SAFETY: caller provides n aligned doubles in each input, and 4 writable doubles.
#[no_mangle]
pub unsafe extern "C" fn es_tafel_fit(
    x: *const f64,
    y: *const f64,
    n: usize,
    low: f64,
    high: f64,
    sign: i32,
    out: *mut f64,
) -> i32 {
    if x.is_null() || y.is_null() || out.is_null() {
        return 1;
    }
    if let Fit::Valid(v) = fit(
        slice::from_raw_parts(x, n),
        slice::from_raw_parts(y, n),
        None,
        low,
        high,
        sign,
    ) {
        out.copy_from_nonoverlapping(v.as_ptr(), 4);
        return 0;
    }
    1
}

// SAFETY: x, y and mask contain n items. bounds contains m doubles; out holds two.
#[no_mangle]
pub unsafe extern "C" fn es_tafel_search(
    x: *const f64,
    y: *const f64,
    mask: *const u8,
    n: usize,
    bounds: *const f64,
    m: usize,
    span: f64,
    sign: i32,
    out: *mut f64,
) -> i32 {
    if x.is_null()
        || y.is_null()
        || mask.is_null()
        || bounds.is_null()
        || out.is_null()
        || m % 2 != 0
    {
        return 1;
    }
    let x = slice::from_raw_parts(x, n);
    let y = slice::from_raw_parts(y, n);
    let mask = slice::from_raw_parts(mask, n);
    let mut best = f64::NEG_INFINITY;
    let mut runner = best;
    let mut choice = [0.0; 2];
    for b in slice::from_raw_parts(bounds, m).chunks_exact(2) {
        let r2 = match fit(x, y, Some(mask), b[0], b[1], sign) {
            Fit::Skip => continue,
            Fit::Review => return 1,
            Fit::Valid(v) => v[2],
        };
        // Refer threshold and ranking ties to the original solver.
        if (r2 - 0.98).abs() < 1e-10 {
            return 1;
        }
        if r2 < 0.98 {
            continue;
        }
        let score = r2 + 0.01 * ((b[1] - b[0]) / span);
        if score > best {
            runner = best;
            best = score;
            choice.copy_from_slice(b);
        } else {
            runner = runner.max(score);
        }
    }
    if !best.is_finite() || best - runner < 1e-10 {
        return 1;
    }
    out.copy_from_nonoverlapping(choice.as_ptr(), 2);
    0
}

// SAFETY: out points to three writable doubles.
#[no_mangle]
pub unsafe extern "C" fn es_tafel_cross(c: f64, b: f64, a: f64, d: f64, out: *mut f64) -> i32 {
    let den = c - a;
    if out.is_null()
        || !den.is_finite()
        || den.abs() <= f64::EPSILON * c.abs().max(a.abs()).max(1.0) * 32.0
    {
        return 1;
    }
    let e = (d - b) / den;
    let log = c * e + b;
    let j = 10.0_f64.powf(log);
    if !j.is_finite() || j == 0.0 || !e.is_finite() {
        return 1;
    }
    out.copy_from_nonoverlapping([e, log, j].as_ptr(), 3);
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn duplicates_and_mask() {
        let x = [1., 2., 2., 3.];
        let y = [2., 4., 4., 6.];
        assert!(matches!(fit(&x, &y, None, 1., 2., 1), Fit::Skip));
        assert!(matches!(
            fit(&x, &y, Some(&[1, 0, 1, 1]), 1., 3., 1),
            Fit::Skip
        ));
        let Fit::Valid(v) = fit(&x, &y, None, 1., 3., 1) else {
            panic!()
        };
        assert_eq!(v, [2., 0., 1., 4.]);
    }
    #[test]
    fn parallel_and_overflow() {
        let mut v = [0.; 3];
        unsafe {
            assert_ne!(es_tafel_cross(1., 0., 1., 1., v.as_mut_ptr()), 0);
            assert_ne!(es_tafel_cross(-1., 400., 1., 400., v.as_mut_ptr()), 0);
        }
    }
}
