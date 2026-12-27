local c={} local n=0 for p=1,30 do for i=0,149999 do c[i]=false end n=0 for i=2,149999 do if not c[i] then n=n+1 for j=i*2,149999,i do c[j]=true end end end end print(n)
