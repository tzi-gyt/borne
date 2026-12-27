def f():
    N = 120
    R = range(N)
    a = [[(i + j) * 0.5 for j in R] for i in R]
    b = [[float(i) - j for j in R] for i in R]
    c = [[0.0] * N for _ in R]
    for r in range(20):
        for i in R:
            for j in R:
                s = 0.0
                for k in R:
                    s += a[i][k] * b[k][j]
                c[i][j] = s
    print(c[17][33])


f()
