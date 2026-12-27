use std::time::Instant;
#[derive(Clone, Copy, Default)]
struct Body { x: f64, y: f64, z: f64, vx: f64, vy: f64, vz: f64, m: f64 }
const N: usize = 400; const LIMIT: usize = 5000000; const SORT: usize = 1000000; const G: usize = 512; const PIX: usize = 1048576; const PART: usize = 100000; const S: usize = 500; const K: usize = 9; const L: usize = 3000; const H: usize = 1048576;
type Mat = [[f64; N]; N]; type Grid = [[u8; G]; G];
fn nbody(steps: u32) -> f64 {
    let mut b = [Body::default(); 5];
    for i in 0..5 { let k = i as f64; b[i] = Body { x: k*1.7-2.0, y: 3.1-k*0.9, z: k*k*0.13, vx: 0.1*k, vy: 0.2-0.05*k, vz: 0.01*k, m: if i == 0 { 39.47 } else { 0.03*k } }; }
    for _ in 0..steps {
        for i in 0..5 { for j in i+1..5 {
            let dx = b[i].x - b[j].x; let dy = b[i].y - b[j].y; let dz = b[i].z - b[j].z;
            let d2 = dx*dx + dy*dy + dz*dz + 0.01; let mag = 0.001 / (d2 * d2.sqrt()); let mi = b[i].m * mag; let mj = b[j].m * mag;
            b[i].vx -= dx*mj; b[i].vy -= dy*mj; b[i].vz -= dz*mj; b[j].vx += dx*mi; b[j].vy += dy*mi; b[j].vz += dz*mi;
        } }
        for q in b.iter_mut() { q.x += 0.001*q.vx; q.y += 0.001*q.vy; q.z += 0.001*q.vz; }
    }
    b[0].x + b[1].y + b[2].z
}
fn mandel(size: u32) -> u64 {
    let mut total = 0u64;
    for py in 0..size { for px in 0..size {
        let cx = px as f64 * 3.0 / size as f64 - 2.0; let cy = py as f64 * 2.0 / size as f64 - 1.0;
        let (mut x, mut y, mut n) = (0.0f64, 0.0f64, 0u32);
        while n < 200 && x*x + y*y < 4.0 { let t = x*x - y*y + cx; y = 2.0*x*y + cy; x = t; n += 1; }
        total += n as u64;
    } }
    total
}
fn matmul(a: &Mat, b: &Mat, c: &mut Mat) {
    for i in 0..N {
        for j in 0..N { c[i][j] = 0.0; }
        for k in 0..N { let v = a[i][k]; for j in 0..N { c[i][j] += v * b[k][j]; } }
    }
}
fn sieve(t: &mut [bool]) -> u64 {
    let mut count = 0; t.fill(false);
    for i in 2..t.len() { if !t[i] { count += 1; let mut j = i * i; while j < t.len() { t[j] = true; j += i; } } }
    count
}
fn sift(a: &mut [u32], start: usize, end: usize) {
    let mut root = start;
    while root < end {
        let left = root * 2 + 1; if left >= end { return; }
        let child = if left + 1 < end && a[left] < a[left + 1] { left + 1 } else { left };
        if a[root] >= a[child] { return; }
        a.swap(root, child); root = child;
    }
}
fn heapsort(a: &mut [u32]) {
    for s in (0..a.len() / 2).rev() { sift(a, s, a.len()); }
    for e in (1..a.len()).rev() { a.swap(0, e); sift(a, 0, e); }
}
fn life(s: &Grid, d: &mut Grid) {
    for y in 1..G-1 { for x in 1..G-1 {
        let n = s[y-1][x-1] + s[y-1][x] + s[y-1][x+1] + s[y][x-1] + s[y][x+1] + s[y+1][x-1] + s[y+1][x] + s[y+1][x+1];
        d[y][x] = (n == 3 || (n == 2 && s[y][x] == 1)) as u8;
    } }
}
fn blend(dst: &mut [u32], src: &[u32]) {
    for (d, &s) in dst.iter_mut().zip(src) {
        let a = s >> 24; let na = 255 - a;
        let rb = (((s & 0xFF00FF) as u64 * a as u64 + (*d & 0xFF00FF) as u64 * na as u64) >> 8) as u32 & 0xFF00FF;
        let g = ((s >> 8 & 255) * a + (*d >> 8 & 255) * na) >> 8;
        *d = 0xFF000000 | rb | g << 8;
    }
}
fn particles(px: &mut [f32], py: &mut [f32], pz: &mut [f32], vx: &mut [f32], vy: &mut [f32], vz: &mut [f32], ax: &[f32], ay: &[f32], az: &[f32], dt: f32) {
    for i in 0..px.len() {
        vx[i] += ax[i]*dt; vy[i] += ay[i]*dt; vz[i] += az[i]*dt; px[i] += vx[i]*dt; py[i] += vy[i]*dt; pz[i] += vz[i]*dt;
    }
}
fn cell(i: usize, j: usize) -> f64 { 1.0 / (((i + j) * (i + j + 1) / 2 + i + 1) as u32) as f64 }
fn mul_a(v: &[f64; S], o: &mut [f64; S]) { for i in 0..S { let mut s = 0.0; for j in 0..S { s += cell(i, j) * v[j]; } o[i] = s; } }
fn mul_t(v: &[f64; S], o: &mut [f64; S]) { for i in 0..S { let mut s = 0.0; for j in 0..S { s += cell(j, i) * v[j]; } o[i] = s; } }
fn spectral() -> f64 {
    let (mut u, mut v, mut t) = ([1.0; S], [0.0; S], [0.0; S]);
    for _ in 0..10 { mul_a(&u, &mut t); mul_t(&t, &mut v); mul_a(&v, &mut t); mul_t(&t, &mut u); }
    let (mut a, mut b) = (0.0, 0.0); for i in 0..S { a += u[i] * v[i]; b += v[i] * v[i]; }
    (a / b).sqrt()
}
fn fannkuch(n: usize) -> i64 {
    let mut p = [0u8; K]; let mut count = [0usize; K]; let mut r = n; let mut even = true; let mut sum = 0i64; let mut most = 0i64;
    for i in 0..K { p[i] = i as u8; }
    loop {
        while r > 1 { count[r - 1] = r; r -= 1; }
        if p[0] != 0 { let mut q = p; let mut flips = 0i64;
            while q[0] != 0 { let mut i = 0; let mut j = q[0] as usize; while i < j { q.swap(i, j); i += 1; j -= 1; } flips += 1; }
            most = most.max(flips); if even { sum += flips } else { sum -= flips } }
        loop { if r >= n { return sum * 100 + most; } let first = p[0]; for i in 0..r { p[i] = p[i + 1]; } p[r] = first; count[r] -= 1; if count[r] > 0 { break; } r += 1; }
        even = !even;
    }
}
fn distance(a: &[u8], b: &[u8], row: &mut [u32]) -> u32 {
    let row = &mut row[..b.len() + 1]; for j in 0..row.len() { row[j] = j as u32; }
    for (i, &x) in a.iter().enumerate() { let mut diag = row[0]; let mut left = i as u32 + 1; row[0] = left;
        for (&y, cell) in b.iter().zip(&mut row[1..]) { let up = *cell; left = (up.min(left) + 1).min(diag + (x != y) as u32); *cell = left; diag = up; } }
    row[b.len()]
}
fn count_keys(keys: &mut [u32; H], hits: &mut [u32; H], n: usize) -> u64 {
    keys.fill(0); hits.fill(0); let mut s = 7u32;
    for _ in 0..n { s = s.wrapping_mul(1664525).wrapping_add(1013904223); let k = (s >> 13) + 1; let mut h = (k.wrapping_mul(2654435761) >> 12) as usize; while keys[h] != 0 && keys[h] != k { h = (h + 1) % H; } keys[h] = k; hits[h] += 1; }
    hits.iter().map(|&x| x as u64 * x as u64).sum()
}
fn best<S, F: FnMut(&mut S)>(st: &mut S, mut prep: impl FnMut(&mut S), mut f: F) -> u128 {
    let mut b = u128::MAX; for _ in 0..5 { prep(st); let t = Instant::now(); f(st); b = b.min(t.elapsed().as_nanos()); } b
}
fn main() {
    let mut r = 0.0; let t = best(&mut r, |_| {}, |r| *r = std::hint::black_box(nbody(std::hint::black_box(1000000)))); println!("nbody {t} {r:.6}");
    let mut c = 0; let t = best(&mut c, |_| {}, |c| *c = std::hint::black_box(mandel(std::hint::black_box(600)))); println!("mandelbrot {t} {c}");
    let mut m: Box<[Mat; 3]> = unsafe { Box::new_zeroed().assume_init() };
    for i in 0..N { for j in 0..N { m[0][i][j] = (i + j) as f64 * 0.5; m[1][i][j] = i as f64 - j as f64; } }
    let t = best(&mut m, |_| {}, |m| { let [a, b, c] = &mut **m; matmul(a, b, c) }); println!("matrices {t} {:.6}", m[2][17][33]);
    let mut v = (vec![false; LIMIT], 0); let t = best(&mut v, |_| {}, |v| v.1 = sieve(&mut v.0)); println!("sieve {t} {}", v.1);
    let mut d = vec![0u32; SORT]; let t = best(&mut d, |d| { let mut s = 12345u32; for x in d.iter_mut() { s = s.wrapping_mul(1664525).wrapping_add(1013904223); *x = s; } }, |d| heapsort(d)); println!("sort {t} {}", d[SORT / 2]);
    let mut g: Box<[Grid; 2]> = unsafe { Box::new_zeroed().assume_init() };
    let t = best(&mut g, |g| { let mut s = 99u32; for y in 0..G { for x in 0..G { s = s.wrapping_mul(1664525).wrapping_add(1013904223); g[0][y][x] = (s >> 16 & 1) as u8; } } },
        |g| { let [a, b] = &mut **g; for _ in 0..100 { life(a, b); life(b, a); } });
    println!("life {t} {}", g[0].iter().flatten().map(|&x| x as u64).sum::<u64>());
    let mut p: (Vec<u32>, Vec<u32>) = ((0..PIX as u64).map(|i| (i * 40503) as u32).collect(), (0..PIX as u64).map(|i| (i * 2654435761) as u32).collect());
    let t = best(&mut p, |_| {}, |p| for _ in 0..20 { blend(&mut p.0, &p.1) }); println!("pixels {t} {}", p.0.iter().fold(0u64, |c, &v| c.wrapping_mul(31).wrapping_add(v as u64)));
    let mut q: Vec<Vec<f32>> = (0..9).map(|k| (0..PART).map(|i| if k >= 6 { (i % 7) as f32 * 0.1 } else { 0.0 }).collect()).collect();
    let t = best(&mut q, |_| {}, |q| { let [a, b, c, d, e, f, g, h, i] = &mut q[..] else { return }; for _ in 0..200 { particles(a, b, c, d, e, f, g, h, i, 0.001) } });
    println!("particles {t} {:.6}", q[0][12345]);
    let t = best(&mut r, |_| {}, |r| *r = std::hint::black_box(spectral())); println!("spectrum {t} {r:.6}");
    let mut f = 0i64; let t = best(&mut f, |_| {}, |f| *f = fannkuch(std::hint::black_box(9))); println!("permutations {t} {f}");
    let mut s = 5u32; let (mut w1, mut w2, mut row) = (vec![0u8; L], vec![0u8; L], vec![0u32; L + 1]); for i in 0..L { s = s.wrapping_mul(1664525).wrapping_add(1013904223); w1[i] = (s >> 16 & 3) as u8; w2[i] = (s >> 20 & 3) as u8; }
    let mut e = 0u32; let t = best(&mut e, |_| {}, |e| *e = distance(&w1, &w2, &mut row)); println!("distance {t} {e}");
    let mut kh: Box<[[u32; H]; 2]> = unsafe { Box::new_zeroed().assume_init() }; let t = best(&mut c, |_| {}, |c| { let [k, h] = &mut *kh; *c = count_keys(k, h, 2000000) }); println!("hashmap {t} {c}");
}
