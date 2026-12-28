/* Inline pointer tails must be scanned precisely and remembered at their base. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int ok, const char *why) {
    if (!ok) { fprintf(stderr, "inline fields: %s\n", why); exit(1); }
}
static void collect(int major) {
    tj_heap_publish();
    tj_gc_minor_streak = major ? tj_gc_major_interval : 0;
    tj_collect_heap();
}
static V *record(V *child) {
    V *args[]={(V *)"child",child,(V *)"number",tj_int(5)};
    return tj_struct_fixed("R5Record",2,args);
}
static V *fresh_child(void) {
    return tj_string("An intentionally long uncacheable value used to test a remembered inline field across a minor collection.");
}
static V *mutate(V *arg) {
    TJGCFrame frame; void *roots[2]={arg,NULL}; tj_gc_enter(&frame,roots,2);
    V *child=fresh_child(); roots[1]=child;
    tj_parallel_setfield(arg,"child",child);
    tj_field_set_int_raw(arg,"number",7654321);
    tj_gc_leave(&frame);return tj_int(1);
}
int main(void) {
    tj_compiler_parallel_enable();
    TJGCFrame frame; void *roots[3]={0}; tj_gc_enter(&frame,roots,3);
    roots[2]=fresh_child(); V *a=record(roots[2]); roots[0]=a;
    V *b=record(tj_int(7)); roots[1]=b; roots[2]=NULL;
    int inlined=tj_compiler_r5_inline && tj_compact_values;
    require((a->x.o.vals==(V **)(a+1))==inlined,"layout selection");
    require(a->x.o.vals!=b->x.o.vals,"mutable storage aliases");
    collect(1);
    require(tj_field(a,"child")->tag==S,"precise tracing lost child");
    for(unsigned i=0;i<tj_gc_promotion_age+2;i++)collect(0);
    if(tj_gc_generational)require(tj_gc_old((TJHeap *)a-1),"owner not promoted");
    V *child=fresh_child(); tj_setfield(a,"child",child);
    if(tj_gc_generational){TJHeap *owner=(TJHeap *)(inlined?(void*)a:(void*)a->x.o.vals)-1;
        require(atomic_load(&owner->h.remembered),"write barrier did not remember owner");}
    collect(0);
    require(tj_field(a,"child")==child && child->tag==S,"young child lost");
    tj_field_set_int_raw(a,"number",1234567);
    collect(0);require(tj_field_int(a,"number")==1234567,"raw field write lost");
    require(tj_field_int(b,"number")==5,"independent field changed");
    /* The object may contain itself. Exact tracing must terminate. */
    tj_setfield(a,"child",a);collect(1);require(tj_field(a,"child")==a,"cycle lost");
    if (getenv("TJ_R5_TEST_PARALLEL")) {
        require(tj_compiler_start_workers(tj_int(64))->x.i>=2,"worker admission failed");
        tj_rt_lock();
        roots[2]=tj_task_spawn((void *)mutate,a,0);
        V *result=tj_task_join(roots[2]);
        require(result && result->tag==I && result->x.i==1,"worker result lost");
        tj_rt_unlock();roots[2]=NULL;collect(0);
        require(tj_field(a,"child")->tag==S && tj_field_int(a,"number")==7654321,"published worker mutation lost");
    }
    roots[0]=roots[1]=NULL;collect(1);
    require(!tj_has_error(),"unexpected runtime error");
    tj_gc_leave(&frame); tj_runtime_shutdown(); puts("Compiler inline fields: PASS");return 0;
}
