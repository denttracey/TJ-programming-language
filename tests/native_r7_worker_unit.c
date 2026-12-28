/* Mutator-local immutable values must survive precise collection and must
 * never be used as a reason to skip locks while a worker still exists. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int yes, const char *why) {
    if (!yes) { fprintf(stderr,"R7 worker region: %s\n",why); exit(1); }
}
static long long worker(V *arg) {
    long long key=900000001LL+arg->x.i;
    if(tj_compiler_r7_lane_slabs) {
        V *a=make(I);
        require(tj_heap_slab((TJHeap*)a-1)!=NULL,"worker allocation not in lane slab");
    }
    V *i=tj_int(key), *s=tj_string_n("r7\0local",8);
    require(i->x.i==key && s->text_len==8,"initial values");
    if (tj_compiler_r7_local_cache) {
        require(tj_current_mutator->compiler_cache!=NULL,"missing local cache");
        require(tj_int(key)==i && tj_string_n("r7\0local",8)==s,"cache miss");
        for(int n=0;n<12;n++) {
            (void)tj_string("uncached long temporary string for collection pressure and cache root exercise");
            tj_gc_poll();
        }
        require(tj_int(key)==i && tj_string_n("r7\0local",8)==s,"cache root lost");
    }
    /* Private writes must preserve live edges across collection, including
     * idempotent stores and opt-in retirement of the allocating slab. */
    TJGCFrame frame; void *roots[4]={0}; tj_gc_enter(&frame,roots,4);
    roots[0]=tj_string("old child in worker private vector and record");
    roots[1]=tj_array(1,roots[0]);
    V *fields[]={(V*)"child",roots[0]};
    roots[2]=tj_struct_fixed("R8PrivateRecord",1,fields);
    V *arr=roots[1], *obj=roots[2];
    require(tj_object_private(arr)&&tj_object_private(obj),"worker ownership missing");
    for (int n=0;n<8;n++) { (void)make(I); tj_gc_poll(); }
    roots[3]=tj_string("new intentionally uncacheable child for R8 ownership-aware remembered edge regression");
    V *child=roots[3];
    tj_parallel_setindex(arr,tj_int(0),child); tj_parallel_setfield(obj,"child",child);
    tj_parallel_setindex(arr,tj_int(0),child); tj_parallel_setfield(obj,"child",child);
    roots[0]=roots[3]=NULL;
    if(tj_compiler_r7_lane_slabs && tj_compiler_r8_retire_slabs) {
        tj_compiler_arena_phase(tj_int(4));
        require(tj_local_slab==NULL,"function slab allocator reference not retired");
    }
    for(int n=0;n<12;n++){ (void)make(I); tj_gc_poll(); }
    require(tj_array_index_ref_raw(arr,0)==child && tj_parallel_field(obj,"child")==child && child->tag==S,"private edge lost after collection or retirement");
    tj_gc_leave(&frame);
    return key;
}
int main(void) {
    tj_compiler_parallel_enable();
    TJGCFrame f; void *roots[4]={0}; tj_gc_enter(&f,roots,4);
    require(tj_compiler_start_workers(tj_int(64))->x.i>=2,"worker admission");
    tj_rt_lock();
    roots[0]=tj_task_spawn((void*)worker,tj_int(1),2);
    roots[1]=tj_task_spawn((void*)worker,tj_int(2),2);
    tj_rt_unlock();
    tj_compiler_arena_phase(tj_int(5));
    require(!tj_compiler_final_read_region,"entered before join");
    tj_rt_lock();
    require(tj_task_join(roots[0])->x.i==900000002LL,"first result");
    require(tj_task_join(roots[1])->x.i==900000003LL,"second result");
    tj_rt_unlock(); roots[0]=roots[1]=NULL;
    for(int n=0;n<500&&!tj_compiler_final_read_region;n++) {
        tj_compiler_arena_phase(tj_int(5));
        if(!tj_compiler_final_read_region){struct timespec ts={0,1000000};nanosleep(&ts,NULL);}
    }
    if(tj_gc_env_size("TJ_COMPILER_R7_FINAL_READS",1)) {
        require(tj_compiler_final_read_region,"quiescent finalization rejected");
        roots[2]=tj_array(1,tj_string("quiescent"));
        require(tj_array_index_ref_raw(roots[2],0)->tag==S,"final region read");
        tj_rt_lock(); (void)tj_task_spawn((void*)worker,tj_int(3),2); tj_rt_unlock();
        require(tj_has_error(),"spawn allowed in finalization"); (void)tj_take_error();
    }
    tj_compiler_arena_phase(tj_int(7)); require(!tj_compiler_final_read_region,"region not cleared");
    tj_rt_lock();roots[3]=tj_task_spawn((void*)worker,tj_int(3),2);require(tj_task_join(roots[3])->x.i==900000004LL,"spawn after finalization");tj_rt_unlock();
    require(!tj_has_error(),"unexpected runtime error");
    tj_gc_leave(&f);tj_runtime_shutdown();puts("R7 local cache and final read region: PASS");return 0;
}
