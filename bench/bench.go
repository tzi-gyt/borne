package main
import ("fmt"; "math"; "time")
type Body struct{ x, y, z, vx, vy, vz, m float64 }
const (N = 400; LIMIT = 5000000; SORT = 1000000; G = 512; PIX = 1048576; PART = 100000; S = 500; K = 9; L = 3000; H = 1048576)
type Mat [N][N]float64
type Grid [G][G]uint8
var ma, mb, mc Mat; var g1, g2 Grid; var keys, hits [H]uint32
func nbody(steps int) float64 {
	var b [5]Body
	for i := 0; i < 5; i++ { k := float64(i); m := 0.03 * k; if i == 0 { m = 39.47 }; b[i] = Body{k*1.7 - 2.0, 3.1 - k*0.9, k * k * 0.13, 0.1 * k, 0.2 - 0.05*k, 0.01 * k, m} }
	for s := 0; s < steps; s++ {
		for i := 0; i < 5; i++ { for j := i + 1; j < 5; j++ {
			p, q := &b[i], &b[j]; dx, dy, dz := p.x-q.x, p.y-q.y, p.z-q.z
			d2 := dx*dx + dy*dy + dz*dz + 0.01; mag := 0.001 / (d2 * math.Sqrt(d2)); mi, mj := p.m*mag, q.m*mag
			p.vx -= dx * mj; p.vy -= dy * mj; p.vz -= dz * mj; q.vx += dx * mi; q.vy += dy * mi; q.vz += dz * mi } }
		for i := range b { p := &b[i]; p.x += 0.001 * p.vx; p.y += 0.001 * p.vy; p.z += 0.001 * p.vz }
	}
	return b[0].x + b[1].y + b[2].z
}
func mandel(size int) uint64 {
	var total uint64
	for py := 0; py < size; py++ { for px := 0; px < size; px++ {
		cx, cy := float64(px)*3.0/float64(size)-2.0, float64(py)*2.0/float64(size)-1.0; x, y, n := 0.0, 0.0, 0
		for n < 200 && x*x+y*y < 4.0 { t := x*x - y*y + cx; y = 2.0*x*y + cy; x = t; n++ }
		total += uint64(n) } }
	return total
}
func matmul(a, b, c *Mat) {
	for i := 0; i < N; i++ {
		for j := range c[i] { c[i][j] = 0 }
		for k := 0; k < N; k++ { v := a[i][k]; row := &b[k]; out := &c[i]; for j := range out { out[j] += v * row[j] } } }
}
func sieve(t []bool) uint64 {
	var count uint64; for i := range t { t[i] = false }
	for i := 2; i < len(t); i++ { if !t[i] { count++; for j := i * i; j < len(t); j += i { t[j] = true } } }
	return count
}
func sift(a []uint32, start, end int) {
	root := start
	for root < end { left := root*2 + 1; if left >= end { return }; child := left; if left+1 < end && a[left] < a[left+1] { child = left + 1 }
		if a[root] >= a[child] { return }; a[root], a[child] = a[child], a[root]; root = child }
}
func heapsort(a []uint32) { for s := len(a)/2 - 1; s >= 0; s-- { sift(a, s, len(a)) }; for e := len(a) - 1; e >= 1; e-- { a[0], a[e] = a[e], a[0]; sift(a, 0, e) } }
func life(s, d *Grid) {
	for y := 1; y < G-1; y++ { u, m, w, o := &s[y-1], &s[y], &s[y+1], &d[y]
		for x := 1; x < G-1; x++ { n := u[x-1] + u[x] + u[x+1] + m[x-1] + m[x+1] + w[x-1] + w[x] + w[x+1]; if n == 3 || (n == 2 && m[x] == 1) { o[x] = 1 } else { o[x] = 0 } } }
}
func blend(dst, src []uint32) {
	src = src[:len(dst)]
	for i := range dst { s, d := src[i], dst[i]; a := s >> 24; na := 255 - a
		rb := uint32((uint64(s&0xFF00FF)*uint64(a)+uint64(d&0xFF00FF)*uint64(na))>>8) & 0xFF00FF; g := ((s>>8&255)*a + (d>>8&255)*na) >> 8
		dst[i] = 0xFF000000 | rb | g<<8 }
}
func particles(px, py, pz, vx, vy, vz, ax, ay, az []float32, dt float32) {
	for i := range px { vx[i] += ax[i] * dt; vy[i] += ay[i] * dt; vz[i] += az[i] * dt; px[i] += vx[i] * dt; py[i] += vy[i] * dt; pz[i] += vz[i] * dt }
}
func cell(i, j int) float64 { return 1.0 / float64((i+j)*(i+j+1)/2+i+1) }
func mulA(v, o *[S]float64) { for i := range o { s := 0.0; for j := range v { s += cell(i, j) * v[j] }; o[i] = s } }
func mulT(v, o *[S]float64) { for i := range o { s := 0.0; for j := range v { s += cell(j, i) * v[j] }; o[i] = s } }
func spectral() float64 {
	var u, v, t [S]float64; for i := range u { u[i] = 1 }
	for k := 0; k < 10; k++ { mulA(&u, &t); mulT(&t, &v); mulA(&v, &t); mulT(&t, &u) }
	a, b := 0.0, 0.0; for i := range u { a += u[i] * v[i]; b += v[i] * v[i] }
	return math.Sqrt(a / b)
}
func fannkuch(n int) int64 {
	var p [K]uint8; var count [K]int; r, even, sum, most := n, true, int64(0), int64(0); for i := range p { p[i] = uint8(i) }
	for ; ; even = !even {
		for ; r > 1; r-- { count[r-1] = r }
		if p[0] != 0 { q := p; flips := int64(0)
			for q[0] != 0 { i, j := 0, int(q[0]); for i < j { q[i], q[j] = q[j], q[i]; i++; j-- }; flips++ }
			most = max(most, flips); if even { sum += flips } else { sum -= flips } }
		for { if r >= n { return sum*100 + most }; first := p[0]; for i := 0; i < r; i++ { p[i] = p[i+1] }; p[r] = first; count[r]--; if count[r] > 0 { break }; r++ }
	}
}
func distance(a, b []uint8, row []uint32) uint32 {
	row = row[:len(b)+1]; for j := range row { row[j] = uint32(j) }
	for i, x := range a { diag, left := row[0], uint32(i+1); row[0] = left; r := row[1:][:len(b)]
		for j, y := range b { up := r[j]; d := diag; if x != y { d++ }; left = min(min(up, left)+1, d); r[j] = left; diag = up } }
	return row[len(b)]
}
func countKeys(keys, hits *[H]uint32, n int) uint64 {
	clear(keys[:]); clear(hits[:]); s, sum := uint32(7), uint64(0)
	for i := 0; i < n; i++ { s = s*1664525 + 1013904223; k := s>>13 + 1; h := k * 2654435761 >> 12; for keys[h] != 0 && keys[h] != k { h = (h + 1) % H }; keys[h] = k; hits[h]++ }
	for _, x := range hits { sum += uint64(x) * uint64(x) }
	return sum
}
func best(prep, f func()) int64 { b := int64(math.MaxInt64); for i := 0; i < 5; i++ { prep(); t := time.Now(); f(); if e := time.Since(t).Nanoseconds(); e < b { b = e } }; return b }
func main() {
	no := func() {}; var r float64; var c uint64
	t := best(no, func() { r = nbody(1000000) }); fmt.Printf("nbody %d %f\n", t, r)
	t = best(no, func() { c = mandel(600) }); fmt.Println("mandelbrot", t, c)
	for i := 0; i < N; i++ { for j := 0; j < N; j++ { ma[i][j] = float64(i+j) * 0.5; mb[i][j] = float64(i) - float64(j) } }
	t = best(no, func() { matmul(&ma, &mb, &mc) }); fmt.Printf("matrices %d %f\n", t, mc[17][33])
	sv := make([]bool, LIMIT); t = best(no, func() { c = sieve(sv) }); fmt.Println("sieve", t, c)
	d := make([]uint32, SORT); t = best(func() { s := uint32(12345); for i := range d { s = s*1664525 + 1013904223; d[i] = s } }, func() { heapsort(d) }); fmt.Println("sort", t, d[SORT/2])
	t = best(func() { s := uint32(99); for y := range g1 { for x := range g1[y] { s = s*1664525 + 1013904223; g1[y][x] = uint8(s >> 16 & 1) } } }, func() { for k := 0; k < 100; k++ { life(&g1, &g2); life(&g2, &g1) } })
	c = 0; for y := range g1 { for x := range g1[y] { c += uint64(g1[y][x]) } }; fmt.Println("life", t, c)
	sp, dp := make([]uint32, PIX), make([]uint32, PIX); for i := range sp { sp[i] = uint32(uint64(i) * 2654435761); dp[i] = uint32(uint64(i) * 40503) }
	t = best(no, func() { for k := 0; k < 20; k++ { blend(dp, sp) } }); c = 0; for _, v := range dp { c = c*31 + uint64(v) }; fmt.Println("pixels", t, c)
	var p [9][]float32; for k := range p { p[k] = make([]float32, PART); if k >= 6 { for i := range p[k] { p[k][i] = float32(i%7) * 0.1 } } }
	t = best(no, func() { for k := 0; k < 200; k++ { particles(p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], 0.001) } }); fmt.Printf("particles %d %f\n", t, p[0][12345])
	t = best(no, func() { r = spectral() }); fmt.Printf("spectrum %d %f\n", t, r)
	var f int64; t = best(no, func() { f = fannkuch(9) }); fmt.Println("permutations", t, f)
	s := uint32(5); w1, w2, row := make([]uint8, L), make([]uint8, L), make([]uint32, L+1); for i := range w1 { s = s*1664525 + 1013904223; w1[i] = uint8(s >> 16 & 3); w2[i] = uint8(s >> 20 & 3) }
	t = best(no, func() { c = uint64(distance(w1, w2, row)) }); fmt.Println("distance", t, c)
	t = best(no, func() { c = countKeys(&keys, &hits, 2000000) }); fmt.Println("hashmap", t, c)
}
