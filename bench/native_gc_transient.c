/* Same fixed C workload can be linked with either runtime revision. */
#ifndef TJ_RUNTIME_SOURCE
#define TJ_RUNTIME_SOURCE "../runtime/tj_runtime.c"
#endif
#include TJ_RUNTIME_SOURCE
int main(void){
 enum {ROUNDS=96,OBJECTS=16384};tj_parallel_enable();
 void *roots[1]={NULL};TJGCFrame frame;tj_gc_enter(&frame,roots,1);
 uint64_t *anchor=tj_heap_atomic(sizeof(uint64_t));if(!anchor)return 1;*anchor=73;roots[0]=anchor;
 uint64_t checksum=0;uint64_t start=tj_slice_clock();
 for(unsigned round=0;round<ROUNDS;round++){
  for(unsigned i=0;i<OBJECTS;i++){
   uint64_t *p=tj_heap_atomic(16);if(!p)return 1;*p=(uint64_t)round*OBJECTS+i;checksum+=*p;
  }
  tj_gc_poll();tj_stats_snapshot();if(tj_heap_count!=1||*anchor!=73){fputs("transient collector invariant failed\n",stderr);return 1;}
 }
 uint64_t n=(uint64_t)ROUNDS*OBJECTS;
 if(checksum!=n*(n-1)/2)return 1;
 printf("Native transient GC: PASS checksum=%llu elapsed_ms=%.3f\n",(unsigned long long)checksum,(tj_slice_clock()-start)/1000000.0);
 tj_gc_leave(&frame);return 0;
}
