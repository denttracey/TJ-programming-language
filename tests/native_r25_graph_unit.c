/* Randomized oracle for native graph scan and direct root extraction. */
#define main r24_root_oracle_main
#include "native_r24_root_graph_unit.c"
#undef main
#include "tj_test_require.h"
#define MAXROW (EMAX+BCOUNT)
int main(void) {
    tj_compiler_parallel_enable();
    void *roots[13]={0}; TJGCFrame frame; tj_gc_enter(&frame,roots,13);
    unsigned checked=0, cyclic=0, acyclic=0;
    for(unsigned trial=0;trial<128;trial++) {
        uint32_t rows[MAXROW*7]={0}, words[MAXROW]={0}, handles[MAXROW]={0}, offsets[BCOUNT+1]={0};
        uint32_t ids[N], counts[N+MAXROW]={0}, defs[(N+MAXROW)*2]={0};
        unsigned char reach[BCOUNT][BCOUNT]={0}, fullreach[BCOUNT][BCOUNT]={0}, poll[BCOUNT]={0};
        uint32_t ends[BCOUNT];for(unsigned i=0;i<BCOUNT;i++)ends[i]=(i%3==0)?i%N:UINT32_MAX;
        unsigned e=0, r=0, w=0;
        memset(expected,0,sizeof expected); memset(succ,0,sizeof succ);
        for(unsigned b=0;b<BCOUNT;b++) {
            off[b]=e; offsets[b]=r;
            for(unsigned k=0;k<N;k++) if(k%BCOUNT==b) event[e++]=k+1;
            for(unsigned k=0;k<N;k++) if((random_word()>>29)==b) event[e++]=0x80000000u|(k+1);
            for(unsigned j=off[b];j<e;j++) {
                unsigned v=(event[j]&0x7fffffffu)-1;
                rows[r*7]=N+r; rows[r*7+1]=(event[j]&0x80000000u)?21:20; rows[r*7+2]=4;
                rows[r*7+3]=w; rows[r*7+4]=1; words[w++]=v; counts[v]++;
                handles[r]=r; defs[2*(N+r)]=b+2; defs[2*(N+r)+1]=r-offsets[b]+1;r++;
            }
            if(trial%2==0 && ((random_word()>>29)==0 || trial%4==0)) {
                poll[b]=1; rows[r*7]=N+r; rows[r*7+1]=16; rows[r*7+2]=4;
                handles[r]=r; defs[2*(N+r)]=b+2; defs[2*(N+r)+1]=r-offsets[b]+1;r++;
            }
            if(b+1<BCOUNT) succ[2*b]=b+2;
            if(b+1<BCOUNT && b && (random_word()&1)) {
                unsigned target=1+random_word()%BCOUNT;
                if(target!=succ[2*b]) succ[2*b+1]=target;
            }
        }
        if(trial%2==1) succ[2*(BCOUNT-1)]=2;
        off[BCOUNT]=e; offsets[BCOUNT]=r;
        for(unsigned i=0;i<N;i++){ids[i]=i+1;defs[2*i]=1;}
        for(unsigned b=0;b<BCOUNT;b++) for(unsigned j=0;j<2;j++) {
            unsigned t=succ[2*b+j];if(t){fullreach[b][t-1]=1;if(!poll[b]&&!poll[t-1]) reach[b][t-1]=1;}
        }
        for(unsigned k=0;k<BCOUNT;k++) for(unsigned i=0;i<BCOUNT;i++) for(unsigned j=0;j<BCOUNT;j++)
            {reach[i][j]|=reach[i][k]&reach[k][j];fullreach[i][j]|=fullreach[i][k]&fullreach[k][j];}
        int cycle=0;for(unsigned b=0;b<BCOUNT;b++)cycle|=reach[b][b];
        V *rv=roots[0]=packed(rows,r*7),*wv=roots[1]=packed(words,w),*hv=roots[2]=packed(handles,r),
          *ov=roots[3]=packed(offsets,BCOUNT+1),*sv=roots[4]=packed(succ,BCOUNT*2),
          *lv=roots[5]=tj_bytearray(tj_int((N+r)*8)),*uv=roots[6]=tj_bytearray(tj_int((N+r)*4)),
          *iv=roots[7]=packed(ids,N),*out=roots[8]=tj_bytearray(tj_int(N*N*4)),
          *tv=roots[9]=packed(ends,BCOUNT),*cv=roots[10]=tj_bytearray(tj_int((N+r)*4));
        V *snapshot=roots[11]=tj_compiler_packed_graph_snapshot(rv,wv,hv);
        long long position=0;
        for(unsigned b=0;b<BCOUNT;b++) {
            V *block=roots[12]=packed(handles+offsets[b],offsets[b+1]-offsets[b]);
            V *next=tj_compiler_packed_graph_matches(rv,wv,block,hv,tj_int(offsets[b]),snapshot,tj_int(position));
            TJ_TEST_REQUIRE(next->tag==I && next->x.i>=position);
            position=next->x.i;
            TJ_TEST_REQUIRE(tj_compiler_packed_graph_matches(rv,wv,block,hv,tj_int(-1),snapshot,tj_int(0))->x.i==-1);
            if(offsets[b]<offsets[b+1]) {
                unsigned h=handles[offsets[b]];
                uint32_t old=tj_compiler_packed_load(rv->x.bytes.p+28*h);
                tj_compiler_packed_store(rv->x.bytes.p+28*h,old+1);
                TJ_TEST_REQUIRE(tj_compiler_packed_graph_matches(rv,wv,block,hv,tj_int(offsets[b]),snapshot,tj_int(0))->x.i==-1);
                tj_compiler_packed_store(rv->x.bytes.p+28*h,old);
            }
        }
        TJ_TEST_REQUIRE((size_t)position==snapshot->x.bytes.n/4);
        memset(lv->x.bytes.p,0x5a,lv->x.bytes.n);memset(uv->x.bytes.p,0x5a,uv->x.bytes.n);
        TJ_TEST_REQUIRE(tj_graph_scan(rv,wv,hv,ov,sv,lv,uv,N,tv,cv)==(cycle?3:0));
        if(cycle){cyclic++;for(size_t i=0;i<lv->x.bytes.n;i++)TJ_TEST_REQUIRE(lv->x.bytes.p[i]==0x5a);for(size_t i=0;i<uv->x.bytes.n;i++)TJ_TEST_REQUIRE(uv->x.bytes.p[i]==0x5a);}
        else{acyclic++;for(unsigned i=0;i<N+r;i++){TJ_TEST_REQUIRE(tj_compiler_packed_load(lv->x.bytes.p+i*8)==defs[2*i]);TJ_TEST_REQUIRE(tj_compiler_packed_load(lv->x.bytes.p+i*8+4)==defs[2*i+1]);TJ_TEST_REQUIRE(tj_compiler_packed_load(uv->x.bytes.p+i*4)==counts[i]);checked+=3;}}
        if(!cycle)for(unsigned b=0;b<BCOUNT;b++)for(unsigned j=offsets[b];j<offsets[b+1];j++)if(rows[j*7+1]==21){
            unsigned value=words[rows[j*7+3]],safe=!fullreach[b][b];
            for(unsigned x=0;x<BCOUNT;x++)if(x==b||fullreach[b][x]){
                if(ends[x]==value)safe=0;
                for(unsigned k=offsets[x];k<offsets[x+1];k++)if((x!=b||k>j)&&rows[k*7+1]!=21&&rows[k*7+4]&&words[rows[k*7+3]]==value)safe=0;
            }
            TJ_TEST_REQUIRE(tj_compiler_packed_load(cv->x.bytes.p+4*(N+j))==safe);checked++;
        }
        for(unsigned b=0;b<BCOUNT;b++)for(unsigned j=off[b];j<off[b+1];j++)if(!(event[j]&0x80000000u)){memset(visited,0,sizeof visited);walk(event[j]-1,b,j+1);}
        TJ_TEST_REQUIRE(tj_graph_roots(rv,wv,hv,ov,sv,iv,out)==0);
        for(unsigned i=0;i<N;i++)for(unsigned j=0;j<N;j++){TJ_TEST_REQUIRE(tj_compiler_packed_load(out->x.bytes.p+4*(i*N+j))==expected[i][j]);checked++;}
        /* Malformed handle, output alias, and out-of-range span fail closed. */
        tj_compiler_packed_store(hv->x.bytes.p,r);
        TJ_TEST_REQUIRE(tj_graph_scan(rv,wv,hv,ov,sv,lv,uv,N,tv,cv)==3);
        TJ_TEST_REQUIRE(tj_graph_roots(rv,wv,hv,ov,sv,iv,out)==3);
        for(unsigned i=0;i<N;i++)for(unsigned j=0;j<N;j++)TJ_TEST_REQUIRE(tj_compiler_packed_load(out->x.bytes.p+4*(i*N+j))==expected[i][j]);
        tj_compiler_packed_store(hv->x.bytes.p,0);
        TJ_TEST_REQUIRE(tj_graph_scan(rv,wv,hv,ov,sv,lv,lv,N,tv,cv)==3);
        tj_compiler_packed_store(rv->x.bytes.p+12,w+1);
        TJ_TEST_REQUIRE(tj_graph_roots(rv,wv,hv,ov,sv,iv,out)==3);
        tj_gc_poll();
    }
    TJ_TEST_REQUIRE(acyclic&&cyclic);tj_gc_leave(&frame);tj_runtime_shutdown();
    printf("R25 graph: 128 graphs (%u acyclic, %u cyclic), %u oracle comparisons PASS\n",acyclic,cyclic,checked);
    return 0;
}
