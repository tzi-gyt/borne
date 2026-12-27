def f():
    c = [False] * 150000
    n = 0
    for p in range(30):
        for i in range(150000):
            c[i] = False
        n = 0
        for i in range(2, 150000):
            if not c[i]:
                n += 1
                for j in range(i * 2, 150000, i):
                    c[j] = True
    print(n)


f()
