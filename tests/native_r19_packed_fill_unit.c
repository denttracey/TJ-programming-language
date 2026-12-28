/* Atomic reservation, clock and ownership regression, including shared guards. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int ok, const char *reason) {
    if (!ok) { fprintf(stderr,"R19: %s\n",reason); exit(1); }
}
static void rejected(void) { require(tj_has_error(),"expected exception"); tj_take_error(); }
int main(void) {
    tj_compiler_parallel_enable();
    TJGCFrame f; void *roots[3]={0}; tj_gc_enter(&f,roots,3);
    roots[0]=tj_bytearray(tj_int(0));
    require(tj_compiler_start_workers(tj_int(64))->x.i>=2,"worker admission");
    V *p=roots[0];
    require(tj_object_private(p),"private buffer");
    uint64_t before=atomic_load(&tj_packed_readers[TJ_PACK_FILL]);
    require(tj_compiler_packed_fill_raw(p,257,UINT32_MAX)==0,"first span");
    require(tj_compiler_packed_fill_raw(p,0,11)==257,"empty span returns current offset");
    require(tj_compiler_packed_fill_raw(p,3,0x12345678)==257,"second span");
    require(atomic_load(&tj_packed_readers[TJ_PACK_FILL])==before,"private fill no shared reader lock");
    require(tj_compiler_packed_len_i64(p)==260,"length");
    for(int i=0;i<260;i++) require(tj_compiler_packed_get_raw_i64(p,i)==(i<257?UINT32_MAX:0x12345678),"contents");
    (void)tj_compiler_packed_fill_raw(p,LLONG_MAX,0); rejected();
    (void)tj_compiler_packed_fill_raw(p,-1,0); rejected();
    (void)tj_compiler_packed_fill_raw(p,1,-1); rejected();
    require(tj_compiler_packed_len_i64(p)==260,"invalid fills are transactional");
    roots[1]=tj_compiler_packed_seal(p);
    (void)tj_compiler_packed_fill_raw(roots[1],1,0); rejected();
    tj_publish_value(p);
    require(!tj_object_owner(p),"published owner cleared");
    before=atomic_load(&tj_packed_readers[TJ_PACK_FILL]);
    require(tj_compiler_packed_fill_raw(p,5,0)==260,"shared span");
    require(atomic_load(&tj_packed_readers[TJ_PACK_FILL])==before+1,"one shared reader lock per span");
    require(tj_compiler_packed_len_i64(roots[1])==260,"frozen independent snapshot");
    long long t=tj_monotonic_millis_raw();
    for(int i=0;i<64;i++) { (void)make(I); tj_gc_poll(); require(tj_monotonic_millis_raw()>=t,"monotonic clock"); }
    require(!tj_has_error(),"no pending errors");
    tj_gc_leave(&f); tj_runtime_shutdown(); puts("R19 packed fill and monotonic clock: PASS"); return 0;
}
