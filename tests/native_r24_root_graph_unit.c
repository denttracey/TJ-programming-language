/* Independent oracle for the compact native interference graph. */
#include "../runtime/tj_runtime.c"
#include "tj_test_require.h"
static uint32_t seed = 1234567;
static uint32_t random_word(void) { seed = seed * 1664525u + 1013904223u; return seed; }
#define N 12
#define BCOUNT 8
#define EMAX (N*3)
static uint32_t event[EMAX], off[BCOUNT+1], succ[BCOUNT*2];
static unsigned char expected[N][N], visited[BCOUNT][EMAX+1];
/* Enumerate program positions with the root live. Root/clear events are writes. */
static void walk(unsigned k, unsigned b, unsigned pos) {
    if (visited[b][pos]) return;
    visited[b][pos]=1;
    if (pos == off[b+1]) {
        for (unsigned j=0;j<2;j++) if (succ[2*b+j]) {
            unsigned t=succ[2*b+j]-1; walk(k,t,off[t]);
        }
        return;
    }
    unsigned v=(event[pos]&0x7fffffffu)-1;
    if (v==k && (event[pos]&0x80000000u)) return;
    if (v!=k) expected[k][v]=expected[v][k]=1;
    walk(k,b,pos+1);
}
static V *packed(const uint32_t *data,size_t n) {
    V *v=tj_bytearray(tj_int((long long)n*4));
    for(size_t i=0;i<n;i++) tj_compiler_packed_store(v->x.bytes.p+4*i,data[i]);
    return v;
}
int main(void) {
    /* No collection while native inputs are unrooted. All buffers are retained
       by explicit GC roots in the same manner as the other native unit tests. */
    tj_compiler_parallel_enable();
    void *roots[4]={0}; TJGCFrame frame; tj_gc_enter(&frame,roots,4);
    V *ev=NULL,*of=NULL,*su=NULL,*out=NULL;
    unsigned long checked=0;
    for(unsigned trial=0;trial<128;trial++) {
        unsigned n=0;
        memset(expected,0,sizeof expected); memset(succ,0,sizeof succ);
        for(unsigned b=0;b<BCOUNT;b++) {
            off[b]=n;
            for(unsigned k=0;k<N;k++) if (k%BCOUNT==b) event[n++]=k+1;
            for(unsigned k=0;k<N;k++) if ((random_word()>>29)==b) event[n++]=0x80000000u| (k+1);
            if(b+1<BCOUNT) succ[2*b]=b+2;
            if(b && (random_word()&1)) succ[2*b+1]=2+random_word()%(BCOUNT-1);
        }
        off[BCOUNT]=n;
        for(unsigned b=0;b<BCOUNT;b++) for(unsigned p=off[b];p<off[b+1];p++) if (!(event[p]&0x80000000u)) {
            memset(visited,0,sizeof visited); walk(event[p]-1,b,p+1);
        }
        ev=roots[0]=packed(event,n);of=roots[1]=packed(off,BCOUNT+1);su=roots[2]=packed(succ,BCOUNT*2);
        out=roots[3]=tj_bytearray(tj_int(N*N*4));
        TJ_TEST_REQUIRE(tj_root_graph(ev,of,su,out)==0);
        for(unsigned i=0;i<N;i++) for(unsigned j=0;j<N;j++) {
            TJ_TEST_REQUIRE(tj_compiler_packed_load(out->x.bytes.p+4*(i*N+j))==expected[i][j]);checked++;
        }
        /* Malformed successor must return fallback without modifying output. */
        tj_compiler_packed_store(su->x.bytes.p,BCOUNT+1);
        TJ_TEST_REQUIRE(tj_root_graph(ev,of,su,out)==3);
        for(unsigned i=0;i<N;i++) for(unsigned j=0;j<N;j++) TJ_TEST_REQUIRE(tj_compiler_packed_load(out->x.bytes.p+4*(i*N+j))==expected[i][j]);
        tj_gc_poll();
    }
    tj_gc_leave(&frame);tj_runtime_shutdown();
    printf("R24 native root graph: 128 graphs, %lu interference comparisons PASS\n",checked);
    return 0;
}
