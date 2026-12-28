/* Independent reachability oracle for native CFG indexes and definition lookup. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void req(int ok, const char *why) { if (!ok) { fprintf(stderr,"R23: %s\n",why); exit(1); } }
static void set(V *b, int i, uint32_t x) { tj_compiler_packed_store(b->x.bytes.p+4*i,x); }
static uint32_t get(V *b,int i) { return tj_compiler_packed_load(b->x.bytes.p+4*i); }
/* A dominates B iff B becomes unreachable when A is removed. */
static int dominates(int succ[32][2],int a,int b) {
    if(a==0 || a==b) return 1;
    int seen[32]={0}, q[32]={0}, head=0,tail=1;seen[0]=1;
    while(head<tail){int x=q[head++];for(int k=0;k<2;k++){int t=succ[x][k];if(t && t!=a && !seen[t]){seen[t]=1;q[tail++]=t;}}}
    return !seen[b];
}
int main(void) {
    tj_compiler_parallel_enable();
    void *roots[7]={0};TJGCFrame frame;tj_gc_enter(&frame,roots,7);
    req(tj_compiler_start_workers(tj_int(64))->x.i>=2,"worker admission");
    uint32_t seed=0x7baf3231u; unsigned long long pairs=0;
    for(int trial=0;trial<128;trial++){
        int n=4+trial%29, succ[32][2]={{0}}, perm[32]={0}, total=0;
        for(int i=0;i<n;i++)perm[i]=i;
        for(int i=n-1;i>1;i--){seed=seed*1664525u+1013904223u;int j=1+seed%i;int t=perm[i];perm[i]=perm[j];perm[j]=t;}
        if(trial%2==0){for(int i=0;i<n-1;i++)succ[perm[i]][0]=perm[i+1];}
        else{for(int i=1;i<n;i++){int p=perm[(i-1)/2];succ[p][succ[p][0]!=0]=perm[i];}}
        for(int i=0;i<n;i++){seed=seed*1664525u+1013904223u;int t=1+seed%(n-1);if(!succ[i][0])succ[i][0]=t;else if(!succ[i][1] && succ[i][0]!=t)succ[i][1]=t;total+=(succ[i][0]!=0)+(succ[i][1]!=0);}
        V *s=roots[0]=tj_bytearray(tj_int(n*8));V *o=roots[1]=tj_bytearray(tj_int((n+1)*4));
        V *e=roots[2]=tj_bytearray(tj_int(total*4));V *d=roots[3]=tj_bytearray(tj_int(n*8));
        V *w=roots[4]=tj_bytearray(tj_int(n*28));V *loc=roots[5]=tj_bytearray(tj_int((n+2)*8));V *types=roots[6]=tj_bytearray(tj_int((n+2)*4));
        for(int i=0;i<n;i++){set(s,2*i,succ[i][0]);set(s,2*i+1,succ[i][1]);set(loc,2*i,i+2);set(loc,2*i+1,2);set(types,i,i+10);}
        set(loc,2*n,1);set(types,n,1);
        req(tj_compiler_packed_cfg_raw(s,o,e,d,w)==0,"valid CFG");
        int at=0;
        for(int b=0;b<n;b++){
            req(get(o,b)==(unsigned)at,"CSR offset");
            for(int a=0;a<n;a++) for(int k=0;k<2;k++) if(succ[a][k] && succ[a][k]==b) req(get(e,at++)==(unsigned)a,"CSR edge order");
            for(int a=0;a<n;a++){
                int oracle=dominates(succ,a,b);
                int got=get(d,2*a)<=get(d,2*b)&&get(d,2*b+1)<=get(d,2*a+1);
                req(got==oracle,"dominance oracle");
                req(tj_compiler_packed_def_at_raw(loc,types,d,a,b,2)==(oracle?a+10:0),"definition oracle");
                pairs++;
            }
            req(tj_compiler_packed_def_at_raw(loc,types,d,b,b,1)==0,"same position rejected");
            req(tj_compiler_packed_def_at_raw(loc,types,d,n,b,0)==UINT32_MAX,"parameter");
            req(tj_compiler_packed_def_at_raw(loc,types,d,n+1,b,0)==0,"undefined");
        }
        req(at==total&&get(o,n)==(unsigned)total,"CSR terminal offset");
        req(tj_compiler_packed_def_at_raw(loc,types,d,-1,0,0)==0,"negative ID");
        req(tj_compiler_packed_def_at_raw(loc,types,d,0,n,0)==0,"invalid block");
        req(tj_compiler_packed_cfg_raw(s,o,e,d,d)==3,"alias fallback");
        tj_publish_value(loc);req(tj_compiler_packed_def_at_raw(loc,types,d,0,0,2)==-1,"shared lookup fallback");
        tj_publish_value(s);req(tj_compiler_packed_cfg_raw(s,o,e,d,w)==3,"shared CFG fallback");
        tj_gc_poll();
    }
    V *s=roots[0]=tj_bytearray(tj_int(16));V *o=roots[1]=tj_bytearray(tj_int(12));V *e=roots[2]=tj_bytearray(tj_int(0));V *d=roots[3]=tj_bytearray(tj_int(16));V *w=roots[4]=tj_bytearray(tj_int(56));
    req(tj_compiler_packed_cfg_raw(s,o,e,d,w)==2,"unreachable rejected");
    set(s,0,2);req(tj_compiler_packed_cfg_raw(s,o,e,d,w)==1,"out of range edge");
    set(s,0,1);set(s,1,1);req(tj_compiler_packed_cfg_raw(s,o,e,d,w)==1,"duplicate edge");
    set(s,0,0);req(tj_compiler_packed_cfg_raw(s,o,e,d,w)==1,"missing first edge");
    req(!tj_has_error(),"no pending error");tj_gc_leave(&frame);tj_runtime_shutdown();
    printf("R23 native CFG: PASS (128 graphs, %llu dominance/definition pairs)\n",pairs);return 0;
}
