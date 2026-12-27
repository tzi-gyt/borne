#include <stdio.h>
static unsigned fib(int n){return n<2?n:fib(n-1)+fib(n-2);} int main(){printf("%u\n",fib(32));}
