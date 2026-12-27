const N = 400, LIMIT = 5000000, SORT = 1000000, G = 512, PIX = 1048576, PART = 100000, S = 500, K = 9, L = 3000, H = 1048576;
function nbody(steps) {
  const b = []; for (let i = 0; i < 5; i++) b.push({ x: i*1.7-2.0, y: 3.1-i*0.9, z: i*i*0.13, vx: 0.1*i, vy: 0.2-0.05*i, vz: 0.01*i, m: i === 0 ? 39.47 : 0.03*i });
  for (let s = 0; s < steps; s++) {
    for (let i = 0; i < 5; i++) { const p = b[i]; for (let j = i + 1; j < 5; j++) { const q = b[j], dx = p.x-q.x, dy = p.y-q.y, dz = p.z-q.z, d2 = dx*dx+dy*dy+dz*dz+0.01, mag = 0.001/(d2*Math.sqrt(d2)), mi = p.m*mag, mj = q.m*mag;
      p.vx -= dx*mj; p.vy -= dy*mj; p.vz -= dz*mj; q.vx += dx*mi; q.vy += dy*mi; q.vz += dz*mi; } }
    for (let i = 0; i < 5; i++) { const p = b[i]; p.x += 0.001*p.vx; p.y += 0.001*p.vy; p.z += 0.001*p.vz; }
  }
  return b[0].x + b[1].y + b[2].z;
}
function mandel(size) { let total = 0; for (let py = 0; py < size; py++) for (let px = 0; px < size; px++) { const cx = px*3.0/size-2.0, cy = py*2.0/size-1.0; let x = 0, y = 0, n = 0; while (n < 200 && x*x+y*y < 4.0) { const t = x*x-y*y+cx; y = 2.0*x*y+cy; x = t; n++; } total += n; } return total; }
function matmul(a, b, c) { for (let i = 0; i < N; i++) { for (let j = 0; j < N; j++) c[i*N+j] = 0; for (let k = 0; k < N; k++) { const v = a[i*N+k]; for (let j = 0; j < N; j++) c[i*N+j] += v*b[k*N+j]; } } }
function sieve(t) { let c = 0; t.fill(0); for (let i = 2; i < t.length; i++) if (!t[i]) { c++; for (let j = i*i; j < t.length; j += i) t[j] = 1; } return c; }
function sift(a, start, end) { let root = start; while (root < end) { const left = root*2+1; if (left >= end) return; const child = left+1 < end && a[left] < a[left+1] ? left+1 : left; if (a[root] >= a[child]) return; const t = a[root]; a[root] = a[child]; a[child] = t; root = child; } }
function heapsort(a) { for (let s = (a.length >> 1) - 1; s >= 0; s--) sift(a, s, a.length); for (let e = a.length - 1; e >= 1; e--) { const t = a[0]; a[0] = a[e]; a[e] = t; sift(a, 0, e); } }
function life(s, d) { for (let y = 1; y < G-1; y++) for (let x = 1; x < G-1; x++) { const i = y*G+x, n = s[i-G-1]+s[i-G]+s[i-G+1]+s[i-1]+s[i+1]+s[i+G-1]+s[i+G]+s[i+G+1]; d[i] = n === 3 || (n === 2 && s[i] === 1) ? 1 : 0; } }
function blend(dst, src) { for (let i = 0; i < dst.length; i++) { const s = src[i], d = dst[i], a = s >>> 24, na = 255 - a; const r = ((s >>> 16 & 255)*a + (d >>> 16 & 255)*na), b0 = (s & 255)*a + (d & 255)*na, rb = (((r + (b0 >>> 16)) >>> 8 & 255) << 16) | (b0 >>> 8 & 255), g = ((s >>> 8 & 255)*a + (d >>> 8 & 255)*na) >>> 8; dst[i] = 0xFF000000 | rb | g << 8; } }
function particles(px, py, pz, vx, vy, vz, ax, ay, az, dt) { for (let i = 0; i < px.length; i++) { vx[i] += ax[i]*dt; vy[i] += ay[i]*dt; vz[i] += az[i]*dt; px[i] += vx[i]*dt; py[i] += vy[i]*dt; pz[i] += vz[i]*dt; } }
function cell(i, j) { return 1.0 / ((((i+j)*(i+j+1)) >> 1)+i+1); }
function mulA(v, o) { for (let i = 0; i < S; i++) { let s = 0; for (let j = 0; j < S; j++) s += cell(i, j)*v[j]; o[i] = s; } }
function mulT(v, o) { for (let i = 0; i < S; i++) { let s = 0; for (let j = 0; j < S; j++) s += cell(j, i)*v[j]; o[i] = s; } }
function spectral() { const u = new Float64Array(S).fill(1), v = new Float64Array(S), t = new Float64Array(S); for (let k = 0; k < 10; k++) { mulA(u, t); mulT(t, v); mulA(v, t); mulT(t, u); } let a = 0, b = 0; for (let i = 0; i < S; i++) { a += u[i]*v[i]; b += v[i]*v[i]; } return Math.sqrt(a/b); }
function fannkuch(n) {
  const p = new Uint8Array(K), q = new Uint8Array(K), count = new Int32Array(K); let r = n, sum = 0, most = 0; for (let i = 0; i < K; i++) p[i] = i;
  for (let even = true; ; even = !even) {
    for (; r > 1; r--) count[r-1] = r;
    if (p[0]) { q.set(p); let flips = 0; while (q[0]) { let i = 0, j = q[0]; while (i < j) { const t = q[i]; q[i++] = q[j]; q[j--] = t; } flips++; } most = Math.max(most, flips); sum += even ? flips : -flips; }
    while (true) { if (r >= n) return sum*100+most; const first = p[0]; for (let i = 0; i < r; i++) p[i] = p[i+1]; p[r] = first; if (--count[r] > 0) break; r++; }
  }
}
function distance(a, b, row) { for (let j = 0; j <= b.length; j++) row[j] = j; for (let i = 0; i < a.length; i++) { let diag = row[0], left = i+1; row[0] = left; for (let j = 0; j < b.length; j++) { const up = row[j+1]; left = Math.min(Math.min(up, left)+1, diag + (a[i] === b[j] ? 0 : 1)); row[j+1] = left; diag = up; } } return row[b.length]; }
function countKeys(keys, hits, n) { keys.fill(0); hits.fill(0); let s = 7; for (let i = 0; i < n; i++) { s = (Math.imul(s, 1664525) + 1013904223) | 0; const k = (s >>> 13)+1; let h = Math.imul(k, 2654435761) >>> 12; while (keys[h] !== 0 && keys[h] !== k) h = (h+1) % H; keys[h] = k; hits[h]++; } let sum = 0; for (let i = 0; i < H; i++) sum += hits[i]*hits[i]; return sum; }
function best(prep, f) { let b = Infinity; for (let i = 0; i < 5; i++) { prep(); const t = process.hrtime.bigint(); f(); b = Math.min(b, Number(process.hrtime.bigint() - t)); } return b; }
const no = () => {}; let r, c, t;
t = best(no, () => r = nbody(1000000)); console.log("nbody", t, r.toFixed(6));
t = best(no, () => c = mandel(600)); console.log("mandelbrot", t, c);
const ma = new Float64Array(N*N), mb = new Float64Array(N*N), mc = new Float64Array(N*N); for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) { ma[i*N+j] = (i+j)*0.5; mb[i*N+j] = i-j; }
t = best(no, () => matmul(ma, mb, mc)); console.log("matrices", t, mc[17*N+33].toFixed(6));
const sv = new Uint8Array(LIMIT); t = best(no, () => c = sieve(sv)); console.log("sieve", t, c);
const d = new Uint32Array(SORT); t = best(() => { let s = 12345; for (let i = 0; i < SORT; i++) { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; d[i] = s; } }, () => heapsort(d)); console.log("sort", t, d[SORT/2]);
const g1 = new Uint8Array(G*G), g2 = new Uint8Array(G*G); t = best(() => { let s = 99; for (let i = 0; i < G*G; i++) { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; g1[i] = s >>> 16 & 1; } }, () => { for (let k = 0; k < 100; k++) { life(g1, g2); life(g2, g1); } }); console.log("life", t, g1.reduce((a, b) => a + b, 0));
const sp = new Uint32Array(PIX), dp = new Uint32Array(PIX); for (let i = 0; i < PIX; i++) { sp[i] = Math.imul(i, 2654435761); dp[i] = Math.imul(i, 40503); }
t = best(no, () => { for (let k = 0; k < 20; k++) blend(dp, sp); }); let h = 0n; for (const v of dp) h = (h * 31n + BigInt(v)) & 0xFFFFFFFFFFFFFFFFn; console.log("pixels", t, h.toString());
const p = []; for (let k = 0; k < 9; k++) { p.push(new Float32Array(PART)); if (k >= 6) for (let i = 0; i < PART; i++) p[k][i] = Math.fround(Math.fround(i % 7) * Math.fround(0.1)); }
t = best(no, () => { for (let k = 0; k < 200; k++) particles(...p, Math.fround(0.001)); }); console.log("particles", t, p[0][12345].toFixed(6));
t = best(no, () => r = spectral()); console.log("spectrum", t, r.toFixed(6));
t = best(no, () => c = fannkuch(9)); console.log("permutations", t, c);
const w1 = new Uint8Array(L), w2 = new Uint8Array(L), row = new Uint32Array(L+1); let s5 = 5; for (let i = 0; i < L; i++) { s5 = (Math.imul(s5, 1664525) + 1013904223) >>> 0; w1[i] = s5 >>> 16 & 3; w2[i] = s5 >>> 20 & 3; }
t = best(no, () => c = distance(w1, w2, row)); console.log("distance", t, c);
const keys = new Uint32Array(H), hits = new Uint32Array(H); t = best(no, () => c = countKeys(keys, hits, 2000000)); console.log("hashmap", t, c);
