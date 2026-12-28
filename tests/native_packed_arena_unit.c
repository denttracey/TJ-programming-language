/* Packed arena ABI: run with both collectors, with and without ownership. */
#include "../runtime/tj_runtime.c"
static void check(int condition,const char *name) {
    if(!condition) { fprintf(stderr,"arena: %s\n",name); exit(1); }
}
static void error(void) { check(tj_has_error(),"missing error"); (void)tj_take_error(); }
int main(int argc,char **argv) {
    if(argc>1 && !strcmp(argv[1],"parallel")) tj_parallel_enable();
    TJGCFrame frame; void *roots[4]={0}; tj_gc_enter(&frame,roots,4);
    roots[0]=tj_bytearray(tj_int(0)); roots[1]=tj_bytearray(tj_int(0));
    V *rows=roots[0], *words=roots[1];
    for(int i=0;i<17;i++) check(tj_truth(tj_compiler_packed_push_raw(words,i)),"push");
    check(tj_compiler_packed_append_row_raw(rows,-1,2,-2147483648LL,1,2,4,3)==0,"first row");
    check(tj_compiler_packed_append_row_raw(rows,2147483647,UINT32_MAX,-2,0,0,0,0)==1,"second row");
    check(tj_compiler_packed_row_field_raw(rows,0,0)==-1 && tj_compiler_packed_row_field_raw(rows,0,2)==INT32_MIN && tj_compiler_packed_row_field_raw(rows,1,1)==UINT32_MAX,"signed/unsigned fields");
    check(tj_compiler_packed_operand_raw(rows,words,0,1,3)==2 && tj_compiler_packed_operand_raw(rows,words,0,2,5)==6,"operands and predecessors");
    check(tj_compiler_packed_operand_raw(rows,words,0,-1,3)==UINT32_MAX && tj_compiler_packed_operand_raw(rows,words,0,2,3)==UINT32_MAX,"out of span sentinel");
    size_t old=rows->x.bytes.n;
    (void)tj_compiler_packed_append_row_raw(rows,1,-1,0,0,0,0,0); error(); check(rows->x.bytes.n==old,"invalid append changed length");
    (void)tj_compiler_packed_row_field_raw(rows,LLONG_MAX,0); error();
    (void)tj_compiler_packed_operand_raw(rows,words,0,0,6); error();
    check(tj_compiler_packed_copy_raw(words,words,0,17)==17,"self copy with growth");
    for(int i=0;i<17;i++) check(tj_compiler_packed_get_raw_i64(words,17+i)==i,"overlapping copy contents");
    roots[2]=tj_compiler_packed_seal(words); V *sealed=roots[2];
    check(tj_compiler_packed_copy_raw(words,sealed,3,5)==34,"sealed source copy");
    check(tj_compiler_packed_copy_raw(words,sealed,0,0)==0,"empty copy");
    old=words->x.bytes.n;
    check(tj_compiler_packed_copy_raw(words,sealed,LLONG_MAX,1)==UINT32_MAX && words->x.bytes.n==old,"bad span changed length");
    check(tj_compiler_packed_copy_raw(words,sealed,1,LLONG_MAX)==UINT32_MAX && words->x.bytes.n==old,"overflow span");
    size_t capacity=words->x.bytes.cap; tj_buffer_clear(words); check(words->x.bytes.n==0 && words->x.bytes.cap==capacity,"bulk reset retains capacity");
    check(tj_compiler_packed_copy_raw(words,sealed,0,17)==0,"reuse");
    check(!tj_has_error(),"unexpected error");
    tj_gc_leave(&frame); puts("packed arena native ABI: PASS"); return 0;
}
