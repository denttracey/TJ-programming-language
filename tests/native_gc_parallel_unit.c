/* White-box checks for compact headers, roots, owner saturation and RW locks. */
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *why){if(!ok){fprintf(stderr,"parallel GC: %s\n",why);exit(1);}}
static _Atomic int reader_ready,reader_release,writer_entered;
static void *read_task(void *p){tj_object_read_acquire(p);atomic_store(&reader_ready,1);while(!atomic_load(&reader_release))sched_yield();tj_object_read_release(p);return NULL;}
static void *write_task(void *p){tj_object_acquire(p);atomic_store(&writer_entered,1);tj_object_release(p);return NULL;}
static void collect(void){tj_heap_publish();tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();tj_stats_snapshot();}
int main(int argc,char **argv){
 int transition=argc>1, require_workers=argc>2;
 if(transition){setenv("TJ_COMPILER_VALUE_CACHE","0",1);tj_compiler_parallel_enable();}else tj_parallel_enable();TJGCFrame frame;void *roots[128]={0};tj_gc_enter(&frame,roots,128);
 require(sizeof(TJHeap)==64,"64-bit heap header size");
 for(int i=0;i<128;i++)roots[i]=tj_int(1000+i);
 collect();for(int i=0;i<128;i++){V *v=roots[i];require(v->x.i==1000+i,"wide shadow frame");require((uintptr_t)v%_Alignof(TJHeap)==0,"payload alignment");TJHeap*h=(TJHeap*)v-1;require(h->h.index_slot!=0,"published index");h->h.index_slot=UINT32_MAX;require(tj_trace_index[tj_index_position(h)]==h,"saturated index fallback");}
 require(tj_index_hint((size_t)UINT32_MAX)==UINT32_MAX,"index saturation");
 if(transition){
  require(!tj_parallel_mode,"frontend must be serial");
  size_t old_count=tj_heap_count,old_bytes=tj_heap_bytes;
  unsigned requested=tj_compiler_requested_workers;
  V *selected=tj_compiler_start_workers(tj_int(32));
  long long admitted=(long long)selected->x.i; /* selected is unrooted: read it before collect() can free it */
  require(admitted>=1&&admitted<=requested,"worker admission");
  if(require_workers)require(admitted>=2,"at least two compiler workers required");
  require(tj_parallel_mode==(admitted>1),"late transition/fallback");
  if(tj_parallel_mode){tj_heap_publish();tj_stats_snapshot();require(tj_heap_count>=old_count&&tj_heap_bytes>=old_bytes,"seeded shard accounting");}
  collect();if(require_workers){require(tj_gc_last_worker_count>=2,"parallel marking required");printf("Actual compiler workers=%lld mark workers=%u sweep workers=%u\n",admitted,tj_gc_last_worker_count,tj_gc_last_sweep_count);}for(int i=0;i<128;i++)require(((V*)roots[i])->x.i==1000+i,"pre-transition root survives");
 }
 V *fields[6]={(V*)"a",tj_int(301),(V*)"dup",tj_int(302),(V*)"dup",tj_int(303)};V *obj=tj_struct_fixed("Test",3,fields);roots[0]=obj;
 require(tj_field(obj,"dup")->x.i==302,"first-match field hint");require(tj_field(obj,"a")->x.i==301&&tj_field(obj,"dup")->x.i==302,"field hint miss");
 pthread_t reader,writer;tj_object_read_acquire(obj);require(!pthread_create(&reader,NULL,read_task,obj),"reader creation");
 if(tj_object_shared_reads){while(!atomic_load(&reader_ready))sched_yield();require(atomic_load(tj_object_busy(obj))==2,"two concurrent readers");require(!pthread_create(&writer,NULL,write_task,obj),"writer creation");while(!(atomic_load(tj_object_busy(obj))&TJ_OBJECT_WRITER))sched_yield();require(!atomic_load(&writer_entered),"writer entered before readers drained");tj_object_read_release(obj);atomic_store(&reader_release,1);pthread_join(reader,NULL);pthread_join(writer,NULL);require(atomic_load(&writer_entered),"writer did not enter");}
 else{tj_object_read_release(obj);atomic_store(&reader_release,1);pthread_join(reader,NULL);}
 memset(roots,0,sizeof roots);
 collect();
 /* Worker admission can box small integers. The byte cache deliberately
  * keeps those boxes alive after the program clears its roots. */
 size_t cached_count=0;
 for (size_t i=0;i<sizeof(tj_byte_boxes)/sizeof(tj_byte_boxes[0]);i++)
  cached_count+=atomic_load(&tj_byte_boxes[i])!=NULL;
 require(tj_heap_count==cached_count,"dead objects retained");
 atomic_store(&tj_next_owner,UINT32_MAX-1u);require(tj_new_owner()==UINT32_MAX-1u&&tj_new_owner()==UINT32_MAX&&tj_new_owner()==0&&tj_new_owner()==0,"owner wraparound");
 tj_gc_leave(&frame);printf("Compact header, batched roots, field hints, shared readers: PASS (%zu bytes)\n",sizeof(TJHeap));return 0;
}
