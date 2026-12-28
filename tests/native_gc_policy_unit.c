/* Deterministic policy tests and runtime collection invariants. */
#include "../runtime/tj_runtime.c"
static void check(int ok,const char *why){if(!ok){fprintf(stderr,"GC policy: %s\n",why);exit(1);}}
static void collect(void){tj_heap_publish();tj_collect_heap();tj_stats_snapshot();}
int main(void){
 tj_parallel_enable();TJGCFrame frame;void *roots[3]={0};tj_gc_enter(&frame,roots,3);
 check(tj_gc_generational&&tj_gc_nursery_adaptive&&tj_gc_age_adaptive,"adaptive setup");
 check(sizeof(TJHeap)<=80,"header did not shrink on this ABI");
 check(sizeof(TJHeap)%_Alignof(max_align_t)==0,"payload alignment");
 // Deterministic survival samples; no wall-clock speed can grow the nursery.
 tj_gc_minor=1;tj_gc_nursery=16384;tj_gc_nursery_min=4096;tj_gc_nursery_max=65536;
 tj_gc_last_young=0;tj_gc_promotion_age=2;
 tj_gc_update_nursery(16384,16384,16384,8192);
 check(tj_gc_nursery==16384&&tj_gc_promotion_age==2,"single survival sample must not grow");
 tj_gc_last_young=0;tj_gc_update_nursery(16384,16384,16384,8192);
 check(tj_gc_nursery==20480&&tj_gc_promotion_age==1,"sustained young survival must grow boundedly");
 tj_gc_last_young=0;tj_gc_update_nursery(20480,20480,20480,0);
 tj_gc_last_young=0;tj_gc_update_nursery(20480,20480,20480,0);
 check(tj_gc_nursery==20480,"promoted survivors must not grow nursery");
 tj_gc_last_young=0;tj_gc_update_nursery(20480,0,20480,0);
 tj_gc_last_young=0;tj_gc_update_nursery(20480,0,20480,0);
 check(tj_gc_nursery==15360,"sustained low survival must shrink");
 tj_gc_nursery=65536;tj_gc_last_young=0;
 tj_gc_update_nursery(65536,65536,65536,65536);
 tj_gc_last_young=0;tj_gc_update_nursery(65536,65536,65536,65536);
 check(tj_gc_nursery==65536,"upper budget bound");
 tj_gc_nursery=4096;tj_gc_last_young=0;
 tj_gc_update_nursery(4096,0,4096,0);
 tj_gc_last_young=0;tj_gc_update_nursery(4096,0,4096,0);
 check(tj_gc_nursery==4096,"lower budget bound");
 // Old identity survives changing the promotion policy.
 tj_gc_nursery_adaptive=0;tj_gc_promotion_age=1;tj_gc_minor_streak=0;
 V *owner=tj_array(1,tj_string("old"));roots[0]=owner;collect();
 check(tj_gc_old((TJHeap*)owner-1),"old tag missing");
 tj_gc_promotion_age=4;check(tj_gc_old((TJHeap*)owner-1),"policy demoted an old object");
 V *child=tj_string("young");tj_setindex(owner,tj_int(0),child);collect();
 check(!strcmp(owner->x.a.a[0]->x.s,"young"),"child lost after age change");
 // Exercise separate minor/major history and tuner without timing noise.
 tj_gc_auto=1;tj_gc_tune=1;tj_gc_auto_max=8;tj_gc_parallel_min=16384;
 tj_gc_minor=1;tj_gc_previous_minor_count=50000;tj_gc_previous_minor_live=40000;
 unsigned chosen=0,seen=0;
 for(unsigned i=0;i<31;i++){chosen=tj_gc_select_workers(50000);seen|=1u<<chosen;tj_gc_record_timing(chosen,50000,chosen==1?1000000:5000000);}
 check((seen&((1u<<1)|(1u<<2)|(1u<<4)))==((1u<<1)|(1u<<2)|(1u<<4))&&chosen==1,"minor tuner did not select serial");
 tj_gc_minor=0;tj_gc_previous_count=50000;tj_gc_previous_live=40000;
 for(unsigned i=0;i<31;i++){chosen=tj_gc_select_workers(50000);tj_gc_record_timing(chosen,50000,chosen==4?1000000:5000000);}
 check(chosen==4,"major tuner contaminated by minor timings");
 tj_gc_minor=1;check(tj_gc_heuristic_workers(24000)==1,"small minor not serial");
 // Force a major on old growth instead of waiting for the minor interval.
 tj_gc_nursery_adaptive=0;tj_gc_auto=0;tj_gc_workers=1;tj_gc_promotion_age=1;
 roots[1]=tj_heap_atomic(32768);collect();check(tj_gc_old((TJHeap*)roots[1]-1),"large block not promoted");
 tj_gc_nursery_adaptive=1;tj_gc_nursery=4096;tj_gc_last_old=0;tj_gc_minor_streak=1;
 size_t pressure=tj_gc_pressure_majors;collect();check(tj_gc_pressure_majors==pressure+1&&!tj_gc_minor,"old growth did not force major");
 roots[0]=roots[1]=NULL;tj_gc_minor_streak=tj_gc_major_interval;collect();check(!tj_heap_count&&!tj_heap_bytes,"final graph leaked");
 tj_gc_leave(&frame);printf("GC adaptive policy: PASS header_bytes=%zu changes=%zu pressure_majors=%zu\n",sizeof(TJHeap),tj_gc_policy_changes,tj_gc_pressure_majors);return 0;
}
