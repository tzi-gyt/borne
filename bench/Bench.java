import java.util.function.*;
public class Bench {
  static final int N = 400, LIMIT = 5000000, SORT = 1000000, G = 512, PIX = 1048576, PART = 100000, S = 500, K = 9, L = 3000, H = 1048576;
  static class Body { double x, y, z, vx, vy, vz, m; }
  static double nbody(int steps) {
    Body[] b = new Body[5]; for (int i = 0; i < 5; i++) { Body q = b[i] = new Body(); double k = i; q.x = k*1.7-2.0; q.y = 3.1-k*0.9; q.z = k*k*0.13; q.vx = 0.1*k; q.vy = 0.2-0.05*k; q.vz = 0.01*k; q.m = i == 0 ? 39.47 : 0.03*k; }
    for (int s = 0; s < steps; s++) {
      for (int i = 0; i < 5; i++) { Body p = b[i]; for (int j = i + 1; j < 5; j++) { Body q = b[j]; double dx = p.x-q.x, dy = p.y-q.y, dz = p.z-q.z, d2 = dx*dx+dy*dy+dz*dz+0.01, mag = 0.001/(d2*Math.sqrt(d2)), mi = p.m*mag, mj = q.m*mag;
        p.vx -= dx*mj; p.vy -= dy*mj; p.vz -= dz*mj; q.vx += dx*mi; q.vy += dy*mi; q.vz += dz*mi; } }
      for (Body p : b) { p.x += 0.001*p.vx; p.y += 0.001*p.vy; p.z += 0.001*p.vz; }
    }
    return b[0].x + b[1].y + b[2].z;
  }
  static long mandel(int size) { long total = 0; for (int py = 0; py < size; py++) for (int px = 0; px < size; px++) { double cx = px*3.0/size-2.0, cy = py*2.0/size-1.0, x = 0, y = 0; int n = 0; while (n < 200 && x*x+y*y < 4.0) { double t = x*x-y*y+cx; y = 2.0*x*y+cy; x = t; n++; } total += n; } return total; }
  static void matmul(double[][] a, double[][] b, double[][] c) { for (int i = 0; i < N; i++) { double[] o = c[i]; java.util.Arrays.fill(o, 0); for (int k = 0; k < N; k++) { double v = a[i][k]; double[] r = b[k]; for (int j = 0; j < N; j++) o[j] += v*r[j]; } } }
  static long sieve(boolean[] t) { long c = 0; java.util.Arrays.fill(t, false); for (int i = 2; i < t.length; i++) if (!t[i]) { c++; for (long j = (long) i*i; j < t.length; j += i) t[(int) j] = true; } return c; }
  static void sift(int[] a, int start, int end) { int root = start; while (root < end) { int left = root*2+1; if (left >= end) return; int child = left+1 < end && Integer.compareUnsigned(a[left], a[left+1]) < 0 ? left+1 : left; if (Integer.compareUnsigned(a[root], a[child]) >= 0) return; int t = a[root]; a[root] = a[child]; a[child] = t; root = child; } }
  static void heapsort(int[] a) { for (int s = a.length/2-1; s >= 0; s--) sift(a, s, a.length); for (int e = a.length-1; e >= 1; e--) { int t = a[0]; a[0] = a[e]; a[e] = t; sift(a, 0, e); } }
  static void life(byte[][] s, byte[][] d) { for (int y = 1; y < G-1; y++) { byte[] u = s[y-1], m = s[y], w = s[y+1], o = d[y]; for (int x = 1; x < G-1; x++) { int n = u[x-1]+u[x]+u[x+1]+m[x-1]+m[x+1]+w[x-1]+w[x]+w[x+1]; o[x] = (byte) (n == 3 || (n == 2 && m[x] == 1) ? 1 : 0); } } }
  static void blend(int[] dst, int[] src) { for (int i = 0; i < dst.length; i++) { int s = src[i], d = dst[i], a = s >>> 24, na = 255-a; int rb = (int) (((long) (s & 0xFF00FF)*a + (long) (d & 0xFF00FF)*na) >>> 8) & 0xFF00FF, g = ((s >>> 8 & 255)*a + (d >>> 8 & 255)*na) >>> 8; dst[i] = 0xFF000000 | rb | g << 8; } }
  static void particles(float[] px, float[] py, float[] pz, float[] vx, float[] vy, float[] vz, float[] ax, float[] ay, float[] az, float dt) { for (int i = 0; i < px.length; i++) { vx[i] += ax[i]*dt; vy[i] += ay[i]*dt; vz[i] += az[i]*dt; px[i] += vx[i]*dt; py[i] += vy[i]*dt; pz[i] += vz[i]*dt; } }
  static double cell(int i, int j) { return 1.0 / ((i+j)*(i+j+1)/2+i+1); }
  static void mulA(double[] v, double[] o) { for (int i = 0; i < S; i++) { double s = 0; for (int j = 0; j < S; j++) s += cell(i, j)*v[j]; o[i] = s; } }
  static void mulT(double[] v, double[] o) { for (int i = 0; i < S; i++) { double s = 0; for (int j = 0; j < S; j++) s += cell(j, i)*v[j]; o[i] = s; } }
  static double spectral() { double[] u = new double[S], v = new double[S], t = new double[S]; java.util.Arrays.fill(u, 1); for (int k = 0; k < 10; k++) { mulA(u, t); mulT(t, v); mulA(v, t); mulT(t, u); } double a = 0, b = 0; for (int i = 0; i < S; i++) { a += u[i]*v[i]; b += v[i]*v[i]; } return Math.sqrt(a/b); }
  static long fannkuch(int n) {
    byte[] p = new byte[K], q = new byte[K]; int[] count = new int[K]; int r = n; long sum = 0, most = 0; for (int i = 0; i < K; i++) p[i] = (byte) i;
    for (boolean even = true; ; even = !even) {
      for (; r > 1; r--) count[r-1] = r;
      if (p[0] != 0) { System.arraycopy(p, 0, q, 0, K); long flips = 0; while (q[0] != 0) { int i = 0, j = q[0]; while (i < j) { byte t = q[i]; q[i++] = q[j]; q[j--] = t; } flips++; } most = Math.max(most, flips); sum += even ? flips : -flips; }
      while (true) { if (r >= n) return sum*100+most; byte first = p[0]; for (int i = 0; i < r; i++) p[i] = p[i+1]; p[r] = first; if (--count[r] > 0) break; r++; }
    }
  }
  static int distance(byte[] a, byte[] b, int[] row) { for (int j = 0; j <= b.length; j++) row[j] = j; for (int i = 0; i < a.length; i++) { int diag = row[0], left = i+1; row[0] = left; for (int j = 0; j < b.length; j++) { int up = row[j+1]; left = Math.min(Math.min(up, left)+1, diag + (a[i] == b[j] ? 0 : 1)); row[j+1] = left; diag = up; } } return row[b.length]; }
  static long countKeys(int[] keys, int[] hits, int n) { java.util.Arrays.fill(keys, 0); java.util.Arrays.fill(hits, 0); int s = 7; for (int i = 0; i < n; i++) { s = s*1664525+1013904223; int k = (s >>> 13)+1, h = k*(int) 2654435761L >>> 12; while (keys[h] != 0 && keys[h] != k) h = (h+1) % H; keys[h] = k; hits[h]++; } long sum = 0; for (int x : hits) sum += (long) x*x; return sum; }
  static long best(Runnable prep, Runnable f) { long b = Long.MAX_VALUE; for (int i = 0; i < 5; i++) { prep.run(); long t = System.nanoTime(); f.run(); b = Math.min(b, System.nanoTime()-t); } return b; }
  public static void main(String[] z) {
    java.util.Locale.setDefault(java.util.Locale.ROOT); Runnable no = () -> {}; double[] r = {0}; long[] c = {0};
    long t = best(no, () -> r[0] = nbody(1000000)); System.out.printf("nbody %d %f%n", t, r[0]);
    t = best(no, () -> c[0] = mandel(600)); System.out.println("mandelbrot " + t + " " + c[0]);
    double[][] a = new double[N][N], b = new double[N][N], m = new double[N][N]; for (int i = 0; i < N; i++) for (int j = 0; j < N; j++) { a[i][j] = (i+j)*0.5; b[i][j] = i-j; }
    t = best(no, () -> matmul(a, b, m)); System.out.printf("matrices %d %f%n", t, m[17][33]);
    boolean[] sv = new boolean[LIMIT]; t = best(no, () -> c[0] = sieve(sv)); System.out.println("sieve " + t + " " + c[0]);
    int[] d = new int[SORT]; t = best(() -> { int s = 12345; for (int i = 0; i < SORT; i++) { s = s*1664525+1013904223; d[i] = s; } }, () -> heapsort(d)); System.out.println("sort " + t + " " + Integer.toUnsignedString(d[SORT/2]));
    byte[][] g1 = new byte[G][G], g2 = new byte[G][G]; t = best(() -> { int s = 99; for (int y = 0; y < G; y++) for (int x = 0; x < G; x++) { s = s*1664525+1013904223; g1[y][x] = (byte) (s >>> 16 & 1); } }, () -> { for (int k = 0; k < 100; k++) { life(g1, g2); life(g2, g1); } });
    long n = 0; for (byte[] w : g1) for (byte v : w) n += v; System.out.println("life " + t + " " + n);
    int[] sp = new int[PIX], dp = new int[PIX]; for (int i = 0; i < PIX; i++) { sp[i] = i*(int) 2654435761L; dp[i] = i*40503; }
    t = best(no, () -> { for (int k = 0; k < 20; k++) blend(dp, sp); }); long h = 0; for (int v : dp) h = h*31+(v & 0xFFFFFFFFL); System.out.println("pixels " + t + " " + Long.toUnsignedString(h));
    float[][] p = new float[9][PART]; for (int k = 6; k < 9; k++) for (int i = 0; i < PART; i++) p[k][i] = (float) (i % 7)*0.1f;
    t = best(no, () -> { for (int k = 0; k < 200; k++) particles(p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], 0.001f); }); System.out.printf("particles %d %f%n", t, p[0][12345]);
    t = best(no, () -> r[0] = spectral()); System.out.printf("spectrum %d %f%n", t, r[0]);
    t = best(no, () -> c[0] = fannkuch(9)); System.out.println("permutations " + t + " " + c[0]);
    byte[] w1 = new byte[L], w2 = new byte[L]; int[] row = new int[L+1]; int s = 5; for (int i = 0; i < L; i++) { s = s*1664525+1013904223; w1[i] = (byte) (s >>> 16 & 3); w2[i] = (byte) (s >>> 20 & 3); }
    t = best(no, () -> c[0] = distance(w1, w2, row)); System.out.println("distance " + t + " " + c[0]);
    int[] keys = new int[H], hits = new int[H]; t = best(no, () -> c[0] = countKeys(keys, hits, 2000000)); System.out.println("hashmap " + t + " " + c[0]);
  }
}
