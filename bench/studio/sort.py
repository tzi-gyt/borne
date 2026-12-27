def sift(a, root, n):
    while True:
        l = root * 2 + 1
        if l >= n:
            return
        c = l + 1 if l + 1 < n and a[l] < a[l + 1] else l
        if a[root] >= a[c]:
            return
        a[root], a[c] = a[c], a[root]
        root = c


def f():
    t = [0] * 100000
    for p in range(5):
        s = 12345
        for i in range(100000):
            s = (s * 1664525 + 1013904223) & 0xFFFFFFFF
            t[i] = s
        for k in range(49999, -1, -1):
            sift(t, k, 100000)
        for e in range(99999, 0, -1):
            t[0], t[e] = t[e], t[0]
            sift(t, 0, e)
    print(t[50000])


f()
