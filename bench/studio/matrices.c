#include <stdio.h>
#define N 120
static double a[N][N],b[N][N],c[N][N];
int main(){for(int i=0;i<N;i++)for(int j=0;j<N;j++){a[i][j]=(i+j)*0.5;b[i][j]=(double)i-j;}for(int r=0;r<20;r++)for(int i=0;i<N;i++)for(int j=0;j<N;j++){double s=0;for(int k=0;k<N;k++)s+=a[i][k]*b[k][j];c[i][j]=s;}printf("%.6g\n",c[17][33]);}
