/* Immutable row/spans remain valid across mutation, retirement and GC. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int ok, const char *reason) {
    if (!ok) { fprintf(stderr, "R20: %s\n", reason); exit(1); }
}
static void rejected(void) { require(tj_has_error(), "expected exception"); tj_take_error(); }
int main(void) {
    tj_compiler_parallel_enable();
    TJGCFrame frame; void *roots[8]={0}; tj_gc_enter(&frame, roots, 8);
    roots[0]=tj_bytearray(tj_int(0)); roots[1]=tj_bytearray(tj_int(0));
    require(tj_compiler_start_workers(tj_int(64))->x.i>=2,"worker admission");
    V *rows=roots[0], *words=roots[1];
    require(tj_compiler_packed_fill_raw(words,4,17)==0,"operands");
    require(tj_compiler_packed_append_row_raw(rows,-1,7,-4,0,2,2,2)==0,"instruction row");
    roots[2]=tj_compiler_packed_seal(rows); roots[3]=tj_compiler_packed_seal(words);
    tj_publish_value(rows); tj_publish_value(words);
    V *fr=roots[2], *fw=roots[3]; tj_publish_value(fr); tj_publish_value(fw);
#ifndef TJ_DISABLE_PACKED_PROFILE
    uint64_t field_before=atomic_load(&tj_packed_readers[TJ_PACK_FIELD]);
    uint64_t operand_before=atomic_load(&tj_packed_readers[TJ_PACK_OPERAND]);
#endif
    require(tj_compiler_packed_row_field_raw(fr,0,0)==-1,"signed SSA ID");
    require(tj_compiler_packed_row_field_raw(fr,0,2)==-4,"signed type code");
    require(tj_compiler_packed_row_field_raw(fr,0,1)==7,"opcode");
    require(tj_compiler_packed_operand_raw(fr,fw,0,1,3)==17,"argument");
    require(tj_compiler_packed_operand_raw(fr,fw,0,1,5)==17,"predecessor");
    require(tj_compiler_packed_operand_raw(fr,fw,0,2,3)==UINT32_MAX,"missing argument");
#ifndef TJ_DISABLE_PACKED_PROFILE
    require(atomic_load(&tj_packed_readers[TJ_PACK_FIELD])==field_before,"frozen field lock-free");
    require(atomic_load(&tj_packed_readers[TJ_PACK_OPERAND])==operand_before,"frozen operand lock-free");
#endif
    (void)tj_compiler_packed_row_field_raw(fr,1,0); rejected();
    (void)tj_compiler_packed_row_field_raw(fr,0,7); rejected();
    (void)tj_compiler_packed_operand_raw(fr,fw,0,0,4); rejected();
    (void)tj_compiler_packed_set_raw(fr,0,0); rejected();
    (void)tj_compiler_packed_set_raw(rows,1,99);
    (void)tj_compiler_packed_set_raw(words,0,123);
    require(tj_compiler_packed_row_field_raw(rows,0,1)==99,"mutable source modified");
    require(tj_compiler_packed_operand_raw(rows,words,0,0,3)==123,"mutable operands modified");
    roots[0]=NULL; roots[1]=NULL;
    for (int i=0;i<32;i++) { (void)make(I); tj_gc_poll(); }
    require(tj_compiler_packed_row_field_raw(fr,0,1)==7,"snapshot independent of mutable source");
    require(tj_compiler_packed_operand_raw(fr,fw,0,0,3)==17,"operand snapshot independent of mutable source");
    /* Publish a shared batch with duplicate roots and a private cyclic child.
     * The destination's barrier must retain the children after the source is released. */
    roots[4]=tj_array(0);
    tj_publish_value(roots[4]);
    roots[5]=tj_array(1,tj_null());
    roots[6]=tj_array(1,roots[5]);
    tj_setindex(roots[5],tj_int(0),roots[6]);
    roots[7]=tj_array(3,roots[5],roots[6],roots[5]);
    require(tj_object_private(roots[5]) && tj_object_private(roots[6]),"private cyclic children");
    require(tj_truth(tj_compiler_array_extend(roots[4],roots[7])),"batch extend");
    require(!tj_object_owner(roots[5]) && !tj_object_owner(roots[6]),"batch transitively publishes children");
    require(tj_object_private(roots[7]),"source container remains private");
    require(tj_truth(tj_compiler_array_extend(roots[4],roots[4])),"self-alias batch extend");
    require(roots[4] && ((V*)roots[4])->x.a.n==6,"self extension length");
    roots[5]=NULL; roots[6]=NULL; roots[7]=NULL;
    for (int i=0;i<32;i++) { (void)make(I); tj_gc_poll(); }
    V *dest=roots[4];
    require(dest->x.a.a[0]==dest->x.a.a[2] && dest->x.a.a[0]==dest->x.a.a[3],"duplicate root identity");
    require(dest->x.a.a[0]->x.a.a[0]==dest->x.a.a[1],"first cycle edge");
    require(dest->x.a.a[1]->x.a.a[0]==dest->x.a.a[0],"second cycle edge");
    require(!tj_has_error(),"no pending exceptions");
    tj_gc_leave(&frame); tj_runtime_shutdown(); puts("R20 immutable numeric view: PASS"); return 0;
}
