#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include <stdbool.h>
#include <stddef.h>
typedef struct { double x, y, z, vx, vy, vz, m; } Body;
enum { N = 400, LIMIT = 5000000, SORT = 1000000, G = 512, PIX = 1048576, PART = 100000, S = 500, K = 9, L = 3000, H = 1048576 };
static uint8_t word1[L], word2[L]; static uint32_t row[L + 1], keys[H], hits[H];
static double ma[N][N], mb[N][N], mc[N][N];
static bool sieve_t[LIMIT]; static uint32_t data[SORT]; static uint8_t g1[G][G], g2[G][G];
static uint32_t src_px[PIX], dst_px[PIX]; static float part[9][PART];
static double nbody(uint32_t steps) {
  Body b[5];
  for (int i = 0; i < 5; i++) { double k = i; b[i] = (Body){k*1.7-2.0, 3.1-k*0.9, k*k*0.13, 0.1*k, 0.2-0.05*k, 0.01*k, i == 0 ? 39.47 : 0.03*k}; }
  for (uint32_t s = 0; s < steps; s++) {
    for (int i = 0; i < 5; i++) for (int j = i + 1; j < 5; j++) {
      double dx = b[i].x - b[j].x, dy = b[i].y - b[j].y, dz = b[i].z - b[j].z;
      double d2 = dx*dx + dy*dy + dz*dz + 0.01, mag = 0.001 / (d2 * sqrt(d2)), mi = b[i].m * mag, mj = b[j].m * mag;
      b[i].vx -= dx*mj; b[i].vy -= dy*mj; b[i].vz -= dz*mj; b[j].vx += dx*mi; b[j].vy += dy*mi; b[j].vz += dz*mi;
    }
    for (int i = 0; i < 5; i++) { b[i].x += 0.001*b[i].vx; b[i].y += 0.001*b[i].vy; b[i].z += 0.001*b[i].vz; }
  }
  return b[0].x + b[1].y + b[2].z;
}
static uint64_t mandel(uint32_t size) {
  uint64_t total = 0;
  for (uint32_t py = 0; py < size; py++) for (uint32_t px = 0; px < size; px++) {
    double cx = px * 3.0 / size - 2.0, cy = py * 2.0 / size - 1.0, x = 0, y = 0; int n = 0;
    while (n < 200 && x*x + y*y < 4.0) { double t = x*x - y*y + cx; y = 2.0*x*y + cy; x = t; n++; }
    total += n;
  }
  return total;
}
static void matmul(double a[N][N], double b[N][N], double c[N][N]) {
  for (int i = 0; i < N; i++) {
    for (int j = 0; j < N; j++) c[i][j] = 0;
    for (int k = 0; k < N; k++) { double v = a[i][k]; for (int j = 0; j < N; j++) c[i][j] += v * b[k][j]; }
  }
}
static uint64_t sieve(bool *t, size_t n) {
  uint64_t count = 0; memset(t, 0, n);
  for (size_t i = 2; i < n; i++) if (!t[i]) { count++; for (size_t j = i * i; j < n; j += i) t[j] = true; }
  return count;
}
static void sift(uint32_t *a, size_t start, size_t end) {
  size_t root = start;
  while (root < end) {
    size_t left = root * 2 + 1; if (left >= end) return;
    size_t child = left + 1 < end && a[left] < a[left + 1] ? left + 1 : left;
    if (a[root] >= a[child]) return;
    uint32_t t = a[root]; a[root] = a[child]; a[child] = t; root = child;
  }
}
static void heapsort_(uint32_t *a, size_t n) {
  for (size_t s = n / 2; s-- > 0;) sift(a, s, n);
  for (size_t e = n - 1; e >= 1; e--) { uint32_t t = a[0]; a[0] = a[e]; a[e] = t; sift(a, 0, e); }
}
static void life(uint8_t s[G][G], uint8_t d[G][G]) {
  for (int y = 1; y < G - 1; y++) for (int x = 1; x < G - 1; x++) {
    int n = s[y-1][x-1] + s[y-1][x] + s[y-1][x+1] + s[y][x-1] + s[y][x+1] + s[y+1][x-1] + s[y+1][x] + s[y+1][x+1];
    d[y][x] = n == 3 || (n == 2 && s[y][x] == 1);
  }
}
static void blend(uint32_t *dst, const uint32_t *src, size_t n) {
  for (size_t i = 0; i < n; i++) {
    uint32_t s = src[i], d = dst[i], a = s >> 24, na = 255 - a;
    uint32_t rb = (uint32_t)(((uint64_t)(s & 0xFF00FF) * a + (uint64_t)(d & 0xFF00FF) * na) >> 8) & 0xFF00FF, g = ((s >> 8 & 255) * a + (d >> 8 & 255) * na) >> 8;
    dst[i] = 0xFF000000u | rb | g << 8;
  }
}
static void particles(float *px, float *py, float *pz, float *vx, float *vy, float *vz, const float *ax, const float *ay, const float *az, float dt, size_t n) {
  for (size_t i = 0; i < n; i++) {
    vx[i] += ax[i]*dt; vy[i] += ay[i]*dt; vz[i] += az[i]*dt; px[i] += vx[i]*dt; py[i] += vy[i]*dt; pz[i] += vz[i]*dt;
  }
}
static double cell(int i, int j) { return 1.0 / ((i + j) * (i + j + 1) / 2 + i + 1); }
static void mul_a(const double *restrict v, double *restrict o) { for (int i = 0; i < S; i++) { double s = 0; for (int j = 0; j < S; j++) s += cell(i, j) * v[j]; o[i] = s; } }
static void mul_t(const double *restrict v, double *restrict o) { for (int i = 0; i < S; i++) { double s = 0; for (int j = 0; j < S; j++) s += cell(j, i) * v[j]; o[i] = s; } }
static double spectral(void) {
  double u[S], v[S], t[S], a = 0, b = 0; for (int i = 0; i < S; i++) u[i] = 1;
  for (int k = 0; k < 10; k++) { mul_a(u, t); mul_t(t, v); mul_a(v, t); mul_t(t, u); }
  for (int i = 0; i < S; i++) { a += u[i] * v[i]; b += v[i] * v[i]; }
  return sqrt(a / b);
}
static int64_t fannkuch(int n) {
  uint8_t p[K], q[K]; int count[K] = {0}, r = n; bool even = true; int64_t sum = 0, most = 0; for (int i = 0; i < K; i++) p[i] = i;
  for (;; even = !even) {
    for (; r > 1; r--) count[r - 1] = r;
    if (p[0]) { memcpy(q, p, K); int64_t flips = 0; while (q[0]) { int i = 0, j = q[0]; while (i < j) { uint8_t t = q[i]; q[i++] = q[j]; q[j--] = t; } flips++; } if (flips > most) most = flips; sum += even ? flips : -flips; }
    for (;;) { if (r >= n) return sum * 100 + most; uint8_t first = p[0]; for (int i = 0; i < r; i++) p[i] = p[i + 1]; p[r] = first; if (--count[r] > 0) break; r++; }
  }
}
static uint32_t distance(const uint8_t *a, const uint8_t *b, uint32_t *restrict row, size_t n, size_t m) {
  for (size_t j = 0; j <= m; j++) row[j] = j;
  for (size_t i = 0; i < n; i++) { uint32_t diag = row[0], left = i + 1; row[0] = left;
    for (size_t j = 0; j < m; j++) { uint32_t up = row[j + 1], x = (up < left ? up : left) + 1, y = diag + (a[i] != b[j]); left = x < y ? x : y; row[j + 1] = left; diag = up; } }
  return row[m];
}
static uint64_t count_keys(uint32_t *restrict keys, uint32_t *restrict hits, size_t n) {
  memset(keys, 0, H * 4); memset(hits, 0, H * 4); uint32_t s = 7; uint64_t sum = 0;
  for (size_t i = 0; i < n; i++) { s = s * 1664525u + 1013904223u; uint32_t k = (s >> 13) + 1, h = k * 2654435761u >> 12; while (keys[h] && keys[h] != k) h = (h + 1) % H; keys[h] = k; hits[h]++; }
  for (size_t i = 0; i < H; i++) sum += (uint64_t)hits[i] * hits[i];
  return sum;
}
static int64_t now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000LL + t.tv_nsec; }
#define BEST(prep, body) best = INT64_MAX; for (int rep = 0; rep < 5; rep++) { prep; int64_t t0 = now(); body; int64_t e = now() - t0; if (e < best) best = e; }
int main(void) {
  volatile uint32_t steps = 1000000, size = 600; int64_t best; volatile double r = 0; volatile uint64_t c = 0;
  BEST(, r = nbody(steps)) printf("nbody %ld %f\n", best, r);
  BEST(, c = mandel(size)) printf("mandelbrot %ld %lu\n", best, c);
  for (int i = 0; i < N; i++) for (int j = 0; j < N; j++) { ma[i][j] = (i + j) * 0.5; mb[i][j] = (double)i - j; }
  BEST(, matmul(ma, mb, mc)) printf("matrices %ld %f\n", best, mc[17][33]);
  BEST(, c = sieve(sieve_t, LIMIT)) printf("sieve %ld %lu\n", best, c);
  BEST(uint32_t s = 12345; for (int i = 0; i < SORT; i++) { s = s * 1664525u + 1013904223u; data[i] = s; }, heapsort_(data, SORT)) printf("sort %ld %u\n", best, data[SORT / 2]);
  BEST(uint32_t s = 99; for (int y = 0; y < G; y++) for (int x = 0; x < G; x++) { s = s * 1664525u + 1013904223u; g1[y][x] = s >> 16 & 1; },
       for (int k = 0; k < 100; k++) { life(g1, g2); life(g2, g1); })
  c = 0; for (int y = 0; y < G; y++) for (int x = 0; x < G; x++) c += g1[y][x];
  printf("life %ld %lu\n", best, c);
  for (uint64_t i = 0; i < PIX; i++) { src_px[i] = (uint32_t)(i * 2654435761u); dst_px[i] = (uint32_t)(i * 40503u); }
  BEST(, for (int k = 0; k < 20; k++) blend(dst_px, src_px, PIX))
  c = 0; for (int i = 0; i < PIX; i++) c = c * 31 + dst_px[i];
  printf("pixels %ld %lu\n", best, c);
  for (int k = 6; k < 9; k++) for (int i = 0; i < PART; i++) part[k][i] = (float)(i % 7) * 0.1f;
  BEST(, for (int k = 0; k < 200; k++) particles(part[0], part[1], part[2], part[3], part[4], part[5], part[6], part[7], part[8], 0.001f, PART))
  printf("particles %ld %f\n", best, part[0][12345]);
  BEST(, r = spectral()) printf("spectrum %ld %f\n", best, r);
  volatile int nine = 9; volatile int64_t f = 0; BEST(, f = fannkuch(nine)) printf("permutations %ld %ld\n", best, f);
  uint32_t s = 5; for (int i = 0; i < L; i++) { s = s * 1664525u + 1013904223u; word1[i] = s >> 16 & 3; word2[i] = s >> 20 & 3; }
  BEST(, c = distance(word1, word2, row, L, L)) printf("distance %ld %lu\n", best, c);
  BEST(, c = count_keys(keys, hits, 2000000)) printf("hashmap %ld %lu\n", best, c);
}
