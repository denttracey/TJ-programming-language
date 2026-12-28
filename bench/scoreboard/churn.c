#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef struct { int64_t a, b; } Pair;
/* Keep allocation observable at this translation-unit boundary. */
__attribute__((noinline)) static Pair *make_pair(int64_t i) {
    Pair *p = malloc(sizeof(*p));
    if (!p) exit(2);
    p->a=i; p->b=i*3+7;
    return p;
}
int main(int argc,char **argv) {
    if(argc!=2) return 2;
    int64_t count=strtoll(argv[1],NULL,10),i=0,sum=0;
    Pair *ring[256];
    for (;i<256;i++) ring[i]=make_pair(i);
    for (;i<count;i++) {
        size_t index=(size_t)(i%256);
        Pair *old=ring[index];
        if(old->a!=i-256 || old->b!=(i-256)*3+7) return 3;
        sum+=old->a+old->b;
        ring[index]=make_pair(i);
        free(old);
    }
    for (i=0;i<256;i++) {sum+=ring[i]->a+ring[i]->b; free(ring[i]);}
    printf("%" PRId64 "\n",sum); return 0;
}
