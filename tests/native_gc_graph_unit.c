/* White-box collector invariants. No native TJ compiler is required here.
 * The regular language-level graph fixture separately covers generated roots. */
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *message){if(!ok){fprintf(stderr,"GC graph unit: %s\n",message);exit(1);}}
int main(int argc,char **argv){
 int parallel=argc>1&&!strcmp(argv[1],"parallel");
 if(parallel)tj_parallel_enable();
 TJGCFrame frame;void *roots[4]={NULL,NULL,NULL,NULL};
 tj_gc_enter(&frame,roots,4);
 void **a=tj_heap_alloc(2*sizeof(void*),0),**b=tj_heap_alloc(2*sizeof(void*),0);
 void **opaque=tj_heap_alloc(sizeof(void*),1),**dead=tj_heap_alloc(sizeof(void*),0);
 require(a&&b&&opaque&&dead,"initial allocation failed");
 a[0]=b;b[0]=a;opaque[0]=dead;dead[0]=dead;
 /* Only an interior pointer roots the cyclic object pair. The atomic
  * payload is a live object, but its apparent pointer is NOT a root. */
 roots[0]=a+1;roots[1]=opaque;
 for(unsigned i=0;i<8192;i++)require(tj_heap_alloc(2*sizeof(void*),0)!=NULL,"temporary allocation failed");
 tj_gc_poll();
 tj_stats_snapshot();
 require(tj_heap_count==3,"cycle/interior root/atomic leaf marking or sweeping incorrect");
 require(tj_heap_bytes==5*sizeof(void*),"incorrect live-byte accounting");
 require(a[0]==b&&b[0]==a,"cyclic graph was damaged");
 if(parallel&&tj_gc_workers>1)require(tj_gc_parallel_reported,"parallel path not exercised");
 /* Explicit free of an indexed object must invalidate its old slot
  * before storage can be reused. Large interiors cross many logical
  * lookup pages, including the permitted one-past pointer. */
 size_t old_slot=tj_index_position((TJHeap*)opaque-1)+1;
 require(old_slot&&tj_trace_index[old_slot-1]==(TJHeap*)opaque-1,"missing persistent slot");
 roots[1]=NULL;tj_heap_free(opaque);
 require(tj_index_dead(tj_trace_index[old_slot-1]),"explicit free left stale index entry");
 unsigned char *large=tj_heap_atomic(65536);require(large!=NULL,"large allocation failed");
 large[12345]=42;roots[1]=large+65536;
 for(unsigned round=0;round<24;round++){
  void *temp=tj_heap_alloc(48,0);require(temp!=NULL,"temporary allocation failed");
  roots[2]=temp;
  tj_gc_poll();tj_stats_snapshot();
  require(tj_heap_count==4&&large[12345]==42&&a[0]==b&&b[0]==a,"persistent index lost a live object");
  TJHeap *prev=NULL;size_t live=0;
  for(size_t i=0;i<tj_trace_index_count;i++){
   TJHeap *h=tj_trace_index[i];if(tj_index_dead(h))continue;
   require(tj_index_position(h)==i,"persistent slot mismatch");
   require(!prev||(uintptr_t)prev<(uintptr_t)h,"index not strictly sorted");
   prev=h;live++;
  }
  require(live==4,"persistent index live count mismatch");
  /* Rebuild the immutable view without collecting, then exercise
   * lookup across pages, exact bases, ends and misses. */
  TJTrace view={0};view.count=tj_heap_count;require(tj_index_prepare(&view),"index preparation failed");
  for(size_t k=0;k<=65536;k+=257)require(tj_index_lookup(&view,(uintptr_t)large+k)==(TJHeap*)large-1,"large interior lookup failed");
  require(tj_index_lookup(&view,(uintptr_t)large+65536)==(TJHeap*)large-1,"one-past lookup failed");
  require(!tj_index_lookup(&view,(uintptr_t)large-1),"header address incorrectly traced");
  uintptr_t former=(uintptr_t)temp;
  require(tj_index_lookup(&view,former)==(TJHeap*)temp-1,"temporary lookup failed");
  roots[2]=NULL;tj_heap_free(temp);tj_stats_snapshot();
  TJTrace after={0};after.count=tj_heap_count;require(tj_index_prepare(&after),"post-free index preparation failed");
  require(!tj_index_lookup(&after,former),"page cache retained freed header");
  for(size_t j=0;j<after.count;j++)require(tj_index_position(after.index[j])==j,"post-free compacted slot mismatch");
 }
 if(parallel&&tj_gc_workers>1){
  require(tj_gc_pool_size==tj_gc_workers-1,"persistent GC pool size mismatch");
  require(atomic_load(&tj_gc_helper_creations)==tj_gc_pool_size,"collector workers recreated");
  require(atomic_load(&tj_gc_phase_dispatches)>2,"collector pool not reused");
 }
 if(tj_gc_auto){
  size_t old_count=tj_gc_previous_count,old_live=tj_gc_previous_live,old_min=tj_gc_parallel_min;
  unsigned old_max=tj_gc_auto_max;tj_gc_parallel_min=16384;tj_gc_previous_count=0;tj_gc_auto_max=8;
  require(tj_gc_select_workers(100)==1,"auto small heap must be serial");
  if(parallel){require(tj_gc_select_workers(50000)==2,"auto medium heap should choose two workers");require(tj_gc_select_workers(200000)==4,"auto large heap should choose four workers");require(tj_gc_select_workers(600000)==8,"auto huge heap should choose eight workers");}
  tj_gc_previous_count=100000;tj_gc_previous_live=1;require(tj_gc_select_workers(20000)==1,"auto mostly dead heap should stay serial");
  tj_gc_previous_count=old_count;tj_gc_previous_live=old_live;tj_gc_parallel_min=old_min;tj_gc_auto_max=old_max;
 }
 roots[0]=roots[1]=NULL;
 require(tj_heap_alloc(sizeof(void*),0)!=NULL,"final allocation failed");
 tj_gc_poll();tj_stats_snapshot();
 require(tj_heap_count==0&&tj_heap_bytes==0,"unrooted graph was not reclaimed");
 for(size_t i=0;i<tj_trace_index_count;i++)require(tj_index_dead(tj_trace_index[i]),"empty heap retained stale index entry");
 tj_gc_leave(&frame);
 printf("Native collector graph invariants: PASS (%s, GC workers=%u)\n",parallel?"parallel-capable":"legacy",tj_gc_workers);
 return 0;
}
