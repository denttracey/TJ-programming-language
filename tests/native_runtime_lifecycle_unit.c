/* Exercise actual quiescent cleanup and stale index hints. */
#include "../runtime/tj_runtime.c"
static void check(int condition,const char *msg){if(!condition){fprintf(stderr,"lifecycle: %s\n",msg);abort();}}
static void raw_increment(void *p){++*(int*)p;}
static V *worker(V *arg){(void)arg;int n=0;tj_rt_lock();tj_blocking_run(raw_increment,&n);tj_rt_unlock();return tj_int(n);}
int main(int argc,char **argv){
 int parallel=argc>1&&!strcmp(argv[1],"parallel");
 if(parallel)tj_parallel_enable();
 TJGCFrame frame;void *roots[4]={0};tj_gc_enter(&frame,roots,4);
 void **array=tj_heap_alloc(6000*sizeof(void*),0);roots[0]=array;
 for(size_t i=0;i<6000;i++)array[i]=tj_heap_alloc(24,0);
 tj_gc_poll();tj_stats_snapshot();check(tj_heap_count==6001,"retained graph count");
 TJHeap *h=(TJHeap*)array[3000]-1;size_t pos=tj_index_position(h);
 h->h.index_slot=(pos+1)%tj_trace_index_count+1;
 check(tj_index_position(h)==pos,"stale hint resolution");
 void *dead=array[3000];array[3000]=NULL;tj_heap_free(dead);
 check(tj_index_dead(tj_trace_index[pos]),"stale hint explicit free");
 tj_gc_poll();tj_stats_snapshot();check(tj_heap_count==6000,"reclaimed graph count");
 if(parallel){tj_rt_lock();roots[1]=tj_sync_mutex_create();roots[2]=tj_sync_channel_create(tj_int(2));roots[3]=tj_task_spawn((void*)worker,tj_int(0),0);V *result=tj_task_join(roots[3]);check(result&&result->tag==I&&result->x.i==1,"helper task result");tj_rt_unlock();check(atomic_load(&tj_pool_workers)>0,"scheduler used");if(tj_fibers_enabled)check(tj_blocking_workers>0,"blocking pool used");}
 tj_gc_leave(&frame);tj_runtime_shutdown();tj_runtime_shutdown();
 check(tj_shutdown_complete,"shutdown incomplete");check(tj_heap_count==0&&tj_heap_bytes==0,"heap not reclaimed");check(!tj_trace_index&&!tj_trace_queue,"collector workspace not reclaimed");check(!atomic_load(&tj_pool_workers)&&!tj_blocking_workers&&!tj_gc_pool_size,"worker pools not reclaimed");
 for(unsigned i=0;i<TJ_SYNC_BUCKETS;i++)check(!tj_sync[i],"sync registry not reclaimed");
 puts("Native runtime lifecycle, stale hints and idempotent shutdown: PASS");return 0;
}
