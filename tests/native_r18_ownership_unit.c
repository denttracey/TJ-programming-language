/* Admission and publication invariants for R18's shallow seal and ownership. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *reason) {
    if (!ok) { fprintf(stderr,"R18 ownership: %s\n",reason); exit(1); }
}
static long long worker(V *record) {
    TJGCFrame f; void *roots[2]={record,NULL}; tj_gc_enter(&f,roots,2);
    require(tj_compiler_sealed(record),"published record seal");
    require(!tj_object_owner(record),"record owner cleared on publication");
    V *child=tj_parallel_field(record,"child"); roots[1]=child;
    require(!tj_object_owner(child),"mutable child owner cleared on publication");
    require(!tj_compiler_sealed(child),"shallow seal must preserve child mutability");
    tj_parallel_setindex(child,tj_int(0),tj_int(97));
    for(int i=0;i<8;i++){ (void)make(I); tj_gc_poll(); }
    require(tj_parallel_index(child,tj_int(0))->x.i==97,"shared child write survives GC");
    tj_gc_leave(&f); return 97;
}
int main(void) {
    tj_compiler_parallel_enable();
    TJGCFrame f; void *roots[7]={0}; tj_gc_enter(&f,roots,7);
    V *child=tj_array(1,tj_int(1)); roots[0]=child;
    V *fields[]={(V*)"child",child};
    V *rec=tj_struct_fixed("R18Record",1,fields); roots[1]=rec;
    require(tj_truth(tj_compiler_seal_record(rec)),"shallow seal");
    require(tj_compiler_sealed(rec)&&!tj_compiler_sealed(child),"shallow semantics");
    tj_setfield(rec,"child",tj_null()); require(tj_has_error(),"sealed record write rejected"); tj_take_error();
    tj_setindex(child,tj_int(0),tj_int(2)); require(!tj_has_error(),"child remains mutable");
    V *deep=tj_array(1,tj_int(3)); roots[2]=deep;
    V *df[]={(V*)"child",deep}; roots[3]=tj_struct_fixed("R18Record",1,df);
    require(tj_truth(tj_compiler_seal_record(roots[3])),"second shallow seal");
    require(tj_truth(tj_compiler_seal_graph(roots[3]))&&tj_compiler_sealed(deep),"deep traversal through shallow record");
    roots[4]=tj_array(1,tj_int(42));
    uint64_t owner=tj_object_owner(roots[4]);
    if(tj_gc_env_size("TJ_COMPILER_R18_EARLY_OWNERSHIP",1)&&tj_ownership_enabled)
        require(owner&&tj_object_private(roots[4]),"early main ownership");
    require(tj_compiler_start_workers(tj_int(64))->x.i>=2,"worker admission");
    if(owner)require(tj_object_owner(roots[4])==owner&&tj_object_private(roots[4]),"owner preserved across admission");
    tj_compiler_seal_record(rec); require(tj_has_error(),"parallel seal rejected"); tj_take_error();
    tj_rt_lock(); roots[5]=tj_task_spawn((void*)worker,rec,2); tj_rt_unlock();
    tj_rt_lock(); require(tj_task_join(roots[5])->x.i==97,"worker result"); tj_rt_unlock();
    require(tj_parallel_index(child,tj_int(0))->x.i==97,"published child visible");
    if(owner)require(tj_object_private(roots[4]),"unpublished sibling remains private");
    require(!tj_has_error(),"unexpected runtime error");
    tj_gc_leave(&f); tj_runtime_shutdown(); puts("R18 ownership and shallow seal: PASS"); return 0;
}
