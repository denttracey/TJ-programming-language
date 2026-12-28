/* White-box tests of the new marking metadata, queue and adaptive index. */
#include "../runtime/tj_runtime.c"
static void check(int ok,const char *message){if(!ok){fprintf(stderr,"GC marking unit: %s\n",message);exit(1);}}
static void collect(void){check(tj_heap_atomic(1)!=NULL,"collection trigger");tj_gc_poll();tj_stats_snapshot();}
int main(int argc,char **argv){
 int parallel=argc>1&&!strcmp(argv[1],"parallel");if(parallel)tj_parallel_enable();
 TJGCFrame frame;void *roots[12]={0};tj_gc_enter(&frame,roots,12);
 V *str=tj_string("retained"),*array=tj_array(1,str),*map=tj_map(1,tj_string("key"),array);
 V *object=tj_struct("Node",1,"field",map),*bytes=tj_bytes_copy((unsigned char*)"abc",3),*buffer=tj_bytearray(tj_int(4));
 roots[0]=object;roots[1]=bytes;roots[2]=buffer;
 check(((TJHeap*)str-1)->h.layout==TJ_PTR_BIT(x.s),"string descriptor");
 check(((TJHeap*)array-1)->h.layout==TJ_PTR_BIT(x.a.a),"array descriptor");
 check(((TJHeap*)map-1)->h.layout==(TJ_PTR_BIT(x.m.k)|TJ_PTR_BIT(x.m.v)|TJ_PTR_BIT(x.m.slots)),"map descriptor");
 check(((TJHeap*)object-1)->h.layout==(TJ_PTR_BIT(x.o.names)|TJ_PTR_BIT(x.o.vals)|TJ_PTR_BIT(x.o.type)|TJ_PTR_BIT(x.o.scalars)),"object descriptor");
 check(((TJHeap*)bytes-1)->h.layout==TJ_PTR_BIT(x.bytes.p)&&((TJHeap*)buffer-1)->h.layout==TJ_PTR_BIT(x.bytes.p),"binary descriptor");
 /* An integer field with pointer-shaped bits is not an actual reference.
  * The conservative fallback deliberately retains it. */
 uintptr_t false_root=(uintptr_t)tj_heap_alloc(16,0);array->text_len=(size_t)false_root;
 for(unsigned i=0;i<8192;i++)check(tj_heap_atomic(16)!=NULL,"dead allocation");
 collect();
 check(object->x.o.vals[0]==map&&!strcmp(object->x.o.names[0],"field")&&!strcmp(object->x.o.type,"Node"),"object fields reclaimed");
 check(map->x.m.v[0]==array&&map->x.m.slots&&map_lookup(&map->x.m,map->x.m.k[0])==0,"map backing reclaimed");
 check(array->x.a.a[0]==str&&!strcmp(str->x.s,"retained"),"array/string backing reclaimed");
 check(bytes->x.bytes.n==3&&!memcmp(bytes->x.bytes.p,"abc",3)&&buffer->x.bytes.n==4,"binary backing reclaimed");
 TJTrace view={0};view.count=tj_heap_count;check(tj_index_prepare(&view),"metadata index");
 check((tj_index_lookup(&view,false_root)!=NULL)==!tj_gc_precise,"pointer-shaped scalar metadata did not match mode");
 memset(roots,0,sizeof(roots));collect();check(tj_heap_count==0,"metadata roots leaked");
 /* A broad graph exceeds local queue capacity repeatedly; each child has
  * self and parent cycles, plus alias-heavy chunks in the wide root. */
 enum {NODES=2048,ALIASES=4};void **fan=tj_heap_alloc(NODES*ALIASES*sizeof(void*),0);roots[0]=fan;
 for(unsigned i=0;i<NODES;i++){
  void **node=tj_heap_alloc(2*sizeof(void*),0);node[0]=fan;node[1]=node;
  for(unsigned j=0;j<ALIASES;j++)fan[i*ALIASES+j]=node;
 }
 size_t old_local=atomic_load(&tj_mark_local_scans),old_shared=atomic_load(&tj_mark_shared_batches),old_batches=atomic_load(&tj_ref_batches);
 for(unsigned i=0;i<8192;i++)check(tj_heap_alloc(24,0)!=NULL,"fanout dead allocation");
 collect();check(tj_heap_count==NODES+1,"fanout graph lost or extra nodes retained");
 for(unsigned i=0;i<NODES;i++){
  void **node=fan[i*ALIASES];check(node[0]==fan&&node[1]==node,"fanout cycle corrupted");
  for(unsigned j=0;j<ALIASES;j++)check(fan[i*ALIASES+j]==node,"fanout alias corrupted");
 }
 if(tj_profile_enabled&&parallel&&!tj_gc_auto&&tj_gc_workers>1){
  check(atomic_load(&tj_mark_shared_batches)>old_shared,"shared donation not exercised");
  check((atomic_load(&tj_mark_local_scans)>old_local)==!!tj_gc_local_mark,"local mark path mismatch");
 }
 if(tj_profile_enabled)check((atomic_load(&tj_ref_batches)>old_batches)==!!tj_gc_batch_refs,"batched reference path mismatch");
 roots[0]=NULL;collect();check(tj_heap_count==0,"fanout graph leaked");
 /* Highly transient allocation rounds exercise direct rebuild and slot
  * invalidation after a prior collection left mostly tombstones. */
 roots[0]=tj_heap_alloc(sizeof(void*),0);
 for(unsigned i=0;i<16384;i++)check(tj_heap_atomic(16)!=NULL,"index seed allocation");
 collect();check(tj_heap_count==1,"short-lived seed not reclaimed");
 size_t old_rebuild=atomic_load(&tj_index_rebuilds);
 for(unsigned i=0;i<8192;i++)check(tj_heap_atomic(16)!=NULL,"index fresh allocation");
 collect();check(tj_heap_count==1,"short-lived second generation not reclaimed");
 check((atomic_load(&tj_index_rebuilds)>old_rebuild)==!!tj_gc_adaptive_index,"adaptive index path mismatch");
 TJHeap *live=(TJHeap*)roots[0]-1;check(live->h.index_slot&&tj_trace_index[tj_index_position(live)]==live,"rebuild slot invalid");
 roots[0]=NULL;tj_heap_free(live+1);check(tj_trace_index_count>0,"rebuild unexpectedly reset all slots");
 for(size_t i=0;i<tj_trace_index_count;i++)check(tj_index_dead(tj_trace_index[i]),"explicit free left a stale rebuilt slot");
 if(parallel){
  /* Deterministic synthetic measurements validate the tuner independently
   * of OS scheduling, CPU limits, or machine-specific timing variation. */
  tj_gc_auto=1;tj_gc_tune=1;tj_gc_auto_max=8;tj_gc_parallel_min=16384;
  tj_gc_previous_count=50000;tj_gc_previous_live=40000;memset(tj_gc_tuning,0,sizeof(tj_gc_tuning));
  unsigned selected=0,visited=0;
  for(unsigned i=0;i<24;i++){
   selected=tj_gc_select_workers(50000);visited|=1u<<selected;
   uint64_t ns=selected==2?UINT64_C(5000000):selected==1?UINT64_C(10000000):UINT64_C(7500000);
   tj_gc_record_timing(selected,50000,ns);
  }
  check((visited&((1u<<1)|(1u<<2)|(1u<<4)))==((1u<<1)|(1u<<2)|(1u<<4)),"tuner did not explore candidates");
  check(selected==2,"tuner failed to choose lower measured cost");
  tj_gc_auto=0;tj_gc_workers=4;check(tj_gc_select_workers(50000)==4,"explicit workers ignored");
 }
 tj_gc_leave(&frame);puts("GC marking metadata, fanout, batch discovery, adaptive index and tuner: PASS");return 0;
}
