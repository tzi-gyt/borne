const c=new Uint8Array(150000);let n=0;for(let p=0;p<30;p++){for(let i=0;i<150000;i++)c[i]=0;n=0;for(let i=2;i<150000;i++)if(!c[i]){n++;for(let j=i*2;j<150000;j+=i)c[j]=1;}}console.log(n);
