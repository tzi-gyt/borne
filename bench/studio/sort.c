#include <stdio.h>
#include <stdint.h>
static uint32_t t[100000];
static void sift(uint32_t*a,int root,int n){for(;;){int l=root*2+1;if(l>=n)return;int c=l+1<n&&a[l]<a[l+1]?l+1:l;if(a[root]>=a[c])return;uint32_t x=a[root];a[root]=a[c];a[c]=x;root=c;}}
int main(){for(int p=0;p<5;p++){uint32_t s=12345;for(int i=0;i<100000;i++){s=s*1664525u+1013904223u;t[i]=s;}for(int k=49999;k>=0;k--)sift(t,k,100000);for(int e=99999;e>0;e--){uint32_t x=t[0];t[0]=t[e];t[e]=x;sift(t,0,e);}}printf("%u\n",t[50000]);}
