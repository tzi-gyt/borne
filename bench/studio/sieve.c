#include <stdio.h>
static unsigned char c[150000];
int main(){int n=0;for(int p=0;p<30;p++){for(int i=0;i<150000;i++)c[i]=0;n=0;for(int i=2;i<150000;i++)if(!c[i]){n++;for(int j=i*2;j<150000;j+=i)c[j]=1;}}printf("%d\n",n);}
