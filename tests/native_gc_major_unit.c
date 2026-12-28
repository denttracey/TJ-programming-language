/* Exact major-index hints must preserve every live entry and tombstone. */
#include "../runtime/tj_runtime.c"
static void check(int ok,const char *why){if(!ok){fprintf(stderr,"GC major index: %s\n",why);exit(1);}}
static void collect(void){tj_heap_publish();tj_collect_heap();tj_stats_snapshot();}
static void force_major_collection(void){tj_gc_minor_streak=tj_gc_major_interval;collect();check(!tj_gc_minor,"not major");}
int main(void){
 tj_parallel_enable();TJGCFrame frame;void *roots[1]={0};tj_gc_enter(&frame,roots,1);
 check(tj_gc_generational,"generational mode required");
 V *arr=tj_array(0);roots[0]=arr;
 for(int i=0;i<10000;i++)tj_push(arr,tj_int(i));
 force_major_collection();force_major_collection();
 size_t refresh=tj_gc_major_hint_refresh;
 if(tj_gc_major_auto){
  check(!tj_gc_major_refresh_needed(10000,0),"auto must avoid low-churn refresh");
  force_major_collection();check(tj_gc_major_hint_refresh==refresh,"unexpected low-churn refresh");
  check(tj_gc_major_refresh_needed(10000,20000),"auto must refresh high churn");
 }
 for(int i=0;i<20000;i++)tj_int(i);
 force_major_collection();
 check((tj_gc_major_hint_refresh>refresh)==!!tj_gc_major_exact,"major index refresh was not selected as expected");
 size_t live=0;
 for(size_t i=0;i<tj_trace_index_count;i++){
  TJHeap *h=tj_trace_index[i];if(tj_index_dead(h))continue;live++;
  check(tj_index_position(h)==i,"invalid live index slot");
  if(tj_gc_major_exact)check(h->h.index_slot==i+1,"inexact slot after refresh");
 }
 check(live==tj_heap_count,"live count mismatch");
 for(int i=0;i<10000;i+=97)check(tj_unbox_int(arr->x.a.a[i])==i,"retained value changed");
 roots[0]=NULL;force_major_collection();check(!tj_heap_count&&!tj_heap_bytes,"unreachable old graph retained");
 tj_gc_leave(&frame);printf("Major index integrity: PASS exact=%d refreshes=%zu\n",tj_gc_major_exact,tj_gc_major_hint_refresh);return 0;
}
