#!/bin/sh
# Marks the keys as uninitialised for Valgrind, which then reports any branch or index that depends on them.
set -e; cd "$(dirname "$0")"; T=$(mktemp -d)
cat > $T/ct.bn <<'B'
import "crypto.bn"
export fn ct_x25519(k: Key32, p: [32]u8, mut o: Key32) { x25519(k, p, mut o) }
export fn ct_seal(k: Key32, n: [12]secret u8, a: []u8, mut d: []secret u8, mut t: [16]secret u8) { aead_seal(k, n, a, mut d, mut t) }
export fn ct_hkdf(k: Key32, c: []u8, mut o: []secret u8) { expand_label(k, "key", c, mut o) }
export fn ct_leak(k: Key32) -> u32 { return if reveal(k[3]) > 7 { 1 } else { 2 } }
fn print_str(s: []u8) { _ = s.len }
B
cat > $T/m.c <<'C'
#include <valgrind/memcheck.h>
#include <string.h>
#include <stdio.h>
typedef unsigned char u8;
void ct_x25519(const u8*,const u8*,u8*); void ct_seal(const u8*,const u8*,const u8*,long,u8*,long,u8*); void ct_hkdf(const u8*,const u8*,long,u8*,long); unsigned ct_leak(const u8*);
int main(int c,char**v){u8 k[32],p[32]={9},o[32],n[12],d[1500],t[16],h[32]; memset(k,7,32);memset(n,1,12);memset(d,3,1500);memset(h,5,32);
 VALGRIND_MAKE_MEM_UNDEFINED(k,32);VALGRIND_MAKE_MEM_UNDEFINED(n,12);VALGRIND_MAKE_MEM_UNDEFINED(d,1500);
 if(c>1){volatile unsigned x=ct_leak(k);return x>5;}
 ct_x25519(k,p,o);ct_seal(k,n,h,5,d,1500,t);ct_hkdf(k,h,32,o,32);puts("done");return 0;}
C
../borne build $T/ct.bn --freestanding -o $T/ct.o; clang -O1 $T/m.c $T/ct.o -o $T/ct -no-pie
echo "--- real operations"; valgrind -q --error-exitcode=9 $T/ct 2>&1 | tail -3 && echo "no dependency on secrets"
echo "--- control (a deliberate leak, must be detected)"; valgrind --error-exitcode=9 $T/ct x 2>&1 | grep "ERROR SUMMARY"; rm -rf $T
