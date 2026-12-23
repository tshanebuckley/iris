//! recap-fast: compiled versions of recap's slowest steps.
//!
//! Every function here has a Python twin in recap (recap.fast) that gives the same result, value
//! for value; recap uses this module when it is installed and its Python twin when it is not.
//! Nothing here decides anything: these are the same computations, done faster.

use numpy::ndarray::{Array2, ArrayView2};
use numpy::{IntoPyArray, PyArray2, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use std::collections::VecDeque;

/// Morphological reconstruction by dilation of `seed` under `mask`, with the 3 x 3 neighbourhood
/// (8-connected): the largest image that is nowhere above `mask` and whose every regional maximum
/// comes from `seed`. `seed` must be nowhere above `mask`.
///
/// Vincent's hybrid algorithm (1993): one pass down, one pass up, then a queue for what is left.
/// The result is unique, and only values of the two images are ever copied (no arithmetic), so it
/// is identical, bit for bit, to skimage.morphology.reconstruction(seed, mask, method="dilation").
fn reconstruct(seed: ArrayView2<f64>, mask: ArrayView2<f64>) -> Array2<f64> {
    let (h, w) = seed.dim();
    // (row by row, whatever memory layout or strides the arrays came with)
    let mut o: Vec<f64> = seed.iter().copied().collect();
    let m: Vec<f64> = mask.iter().copied().collect();
    let done = |o: Vec<f64>| Array2::from_shape_vec((h, w), o).expect("h * w values");
    if h == 0 || w == 0 {
        return done(o);
    }
    let at = |y: usize, x: usize| y * w + x;

    // the neighbours seen before a pixel in a pass down (N+) and in a pass up (N-)
    const BEFORE: [(isize, isize); 4] = [(-1, -1), (-1, 0), (-1, 1), (0, -1)];
    const AFTER: [(isize, isize); 4] = [(1, 1), (1, 0), (1, -1), (0, 1)];
    const ALL: [(isize, isize); 8] = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)];
    let inside = |y: isize, x: isize| y >= 0 && x >= 0 && (y as usize) < h && (x as usize) < w;

    // pass down
    for y in 0..h {
        for x in 0..w {
            let mut v = o[at(y, x)];
            for (dy, dx) in BEFORE {
                let (ny, nx) = (y as isize + dy, x as isize + dx);
                if inside(ny, nx) {
                    let n = o[at(ny as usize, nx as usize)];
                    if n > v {
                        v = n;
                    }
                }
            }
            let cap = m[at(y, x)];
            o[at(y, x)] = if v < cap { v } else { cap };
        }
    }
    // pass up; what may still spread afterwards goes into the queue
    let mut queue: VecDeque<usize> = VecDeque::new();
    for y in (0..h).rev() {
        for x in (0..w).rev() {
            let mut v = o[at(y, x)];
            for (dy, dx) in AFTER {
                let (ny, nx) = (y as isize + dy, x as isize + dx);
                if inside(ny, nx) {
                    let n = o[at(ny as usize, nx as usize)];
                    if n > v {
                        v = n;
                    }
                }
            }
            let cap = m[at(y, x)];
            let v = if v < cap { v } else { cap };
            o[at(y, x)] = v;
            for (dy, dx) in AFTER {
                let (ny, nx) = (y as isize + dy, x as isize + dx);
                if inside(ny, nx) {
                    let q = at(ny as usize, nx as usize);
                    if o[q] < v && o[q] < m[q] {
                        queue.push_back(at(y, x));
                        break;
                    }
                }
            }
        }
    }
    // the queue: a pixel raises each neighbour that is lower than it and below its own cap
    while let Some(p) = queue.pop_front() {
        let (y, x) = (p / w, p % w);
        let v = o[p];
        for (dy, dx) in ALL {
            let (ny, nx) = (y as isize + dy, x as isize + dx);
            if inside(ny, nx) {
                let q = at(ny as usize, nx as usize);
                if o[q] < v && m[q] != o[q] {
                    o[q] = if v < m[q] { v } else { m[q] };
                    queue.push_back(q);
                }
            }
        }
    }
    done(o)
}

/// reconstruction(seed, mask): see `reconstruct`. Both are 2D float64 arrays of one shape; seed
/// must be nowhere above mask, and neither may hold NaN.
#[pyfunction]
fn reconstruction<'py>(
    py: Python<'py>,
    seed: PyReadonlyArray2<'py, f64>,
    mask: PyReadonlyArray2<'py, f64>,
) -> PyResult<Bound<'py, PyArray2<f64>>> {
    let (s, m) = (seed.as_array(), mask.as_array());
    if s.dim() != m.dim() {
        return Err(PyValueError::new_err("seed and mask must have the same shape"));
    }
    if s.iter().zip(m.iter()).any(|(a, b)| a.is_nan() || b.is_nan() || a > b) {
        return Err(PyValueError::new_err("seed must be nowhere above mask, and neither may hold NaN"));
    }
    let (s, m) = (s.to_owned(), m.to_owned()); // (our own copies: the work runs without Python's lock)
    let out = py.allow_threads(|| reconstruct(s.view(), m.view()));
    Ok(out.into_pyarray(py))
}

/// The exact Euclidean distance of every true pixel of `mask` to the nearest false pixel (0 on the
/// false pixels); `None` when the mask has no false pixel (there is nothing to measure to).
///
/// Meijster's two passes (2000), in whole numbers: the squared distance is exact, and its square
/// root is the correctly rounded one, so the result is identical, bit for bit, to
/// scipy.ndimage.distance_transform_edt(mask), whose values are square roots of the same whole
/// numbers.
fn edt(mask: ArrayView2<bool>) -> Option<Array2<f64>> {
    let (h, w) = mask.dim();
    if h == 0 || w == 0 {
        return Some(Array2::zeros((h, w)));
    }
    let m: Vec<bool> = mask.iter().copied().collect();
    if m.iter().all(|&v| v) {
        return None;
    }
    const FAR: i64 = 1 << 28; // (farther than any pixel of an image can be: its square still fits)
    // pass 1, down and up each column: the distance to the nearest false pixel of the same column
    let mut g = vec![FAR; h * w];
    for x in 0..w {
        if !m[x] {
            g[x] = 0;
        }
        for y in 1..h {
            let p = y * w + x;
            g[p] = if !m[p] { 0 } else if g[p - w] < FAR { g[p - w] + 1 } else { FAR };
        }
        for y in (0..h - 1).rev() {
            let p = y * w + x;
            if g[p + w] < g[p] {
                g[p] = g[p + w] + 1;
            }
        }
    }
    // pass 2, along each row: the lowest of the parabolas (x - i)^2 + g(i)^2
    let mut out = vec![0f64; h * w];
    let mut s = vec![0usize; w]; // the columns whose parabolas make the lower envelope
    let mut t = vec![0i64; w]; // from where on each of them is the lowest
    for y in 0..h {
        let row = &g[y * w..(y + 1) * w];
        let f = |x: i64, i: usize| (x - i as i64) * (x - i as i64) + row[i] * row[i];
        // (the first column from which parabola u is not above parabola i; i < u)
        let sep = |i: usize, u: usize| {
            let (a, b) = (i as i64, u as i64);
            (b * b - a * a + row[u] * row[u] - row[i] * row[i]).div_euclid(2 * (b - a))
        };
        let mut q = 0usize;
        s[0] = 0;
        t[0] = 0;
        for u in 1..w {
            while f(t[q], s[q]) > f(t[q], u) {
                if q == 0 {
                    q = usize::MAX; // (empty)
                    break;
                }
                q -= 1;
            }
            if q == usize::MAX {
                q = 0;
                s[0] = u;
                t[0] = 0;
            } else {
                let from = 1 + sep(s[q], u);
                if from < w as i64 {
                    q += 1;
                    s[q] = u;
                    t[q] = from;
                }
            }
        }
        for x in (0..w).rev() {
            out[y * w + x] = (f(x as i64, s[q]) as f64).sqrt();
            if x as i64 == t[q] && q > 0 {
                q -= 1;
            }
        }
    }
    Some(Array2::from_shape_vec((h, w), out).expect("h * w values"))
}

/// distance_transform_edt(mask): see `edt`. A 2D bool array. Returns None when every pixel is
/// true (the caller then uses the plain library, which has its own answer for that).
#[pyfunction]
fn distance_transform_edt<'py>(
    py: Python<'py>,
    mask: PyReadonlyArray2<'py, bool>,
) -> PyResult<Option<Bound<'py, PyArray2<f64>>>> {
    let m = mask.as_array().to_owned();
    if m.dim().0.max(m.dim().1) > (1 << 20) {
        return Err(PyValueError::new_err("the image is too large (more than 1048576 pixels along a side)"));
    }
    let out = py.allow_threads(|| edt(m.view()));
    Ok(out.map(|a| a.into_pyarray(py)))
}

#[pymodule]
fn recap_fast(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    m.add_function(wrap_pyfunction!(reconstruction, m)?)?;
    m.add_function(wrap_pyfunction!(distance_transform_edt, m)?)?;
    Ok(())
}
