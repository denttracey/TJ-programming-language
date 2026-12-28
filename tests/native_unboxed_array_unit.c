/* White-box checks for opt-in adaptive scalar storage. */
#include "../runtime/tj_runtime.c"
static void require(int ok, const char *why) { if (!ok) { fprintf(stderr,"unboxed array: %s\n",why); exit(1); } }
static void check_error(void) { require(tj_has_error(),"expected checked error"); (void)tj_take_error(); }
static void collect(void) { tj_heap_publish(); tj_collect_heap(); }
int main(int argc,char **argv) {
    if(argc>1 && !strcmp(argv[1],"parallel")) tj_parallel_enable();
    TJGCFrame frame; void *roots[12]={0}; tj_gc_enter(&frame,roots,12);
    roots[0]=tj_array(3,tj_int(INT64_MIN),tj_int(INT64_MAX),tj_int(-42));
    roots[1]=tj_array(2,tj_float(-0.0),tj_float(INFINITY));
    roots[2]=tj_array(3,tj_bool(1),tj_bool(0),tj_bool(1));
    roots[3]=tj_array(0); roots[4]=tj_int(0); roots[5]=tj_int(1); roots[6]=tj_int(2);
    V *a=roots[0], *f=roots[1], *b=roots[2], *grow=roots[3], *zero=roots[4], *one=roots[5], *two=roots[6];
    require(tj_unboxed_arrays,"mode not enabled");
    require(a->x.a.kind==I && f->x.a.kind==F && b->x.a.kind==B,"scalar layouts");
    require(((TJHeap*)a->x.a.data-1)->h.atomic && ((TJHeap*)b->x.a.data-1)->h.size==3,"atomic byte payload");
    for(int i=0;i<4;i++) collect();
    require(tj_parallel_index_int(a,zero)==INT64_MIN && tj_parallel_index_int(a,one)==INT64_MAX,"signed limits");
    require(signbit(tj_parallel_index_float(f,zero)) && isinf(tj_parallel_index_float(f,one)),"float representation");
    require(tj_parallel_index_bool(b,zero) && !tj_parallel_index_bool(b,one),"bool values");
    require(tj_array_index_int_raw(a,0)==INT64_MIN && tj_array_index_int_raw(a,1)==INT64_MAX,"raw signed limits");
    require(signbit(tj_array_index_float_raw(f,0)) && isinf(tj_array_index_float_raw(f,1)),"raw float limits");
    require(tj_array_index_bool_raw(b,0) && !tj_array_index_bool_raw(b,1),"raw boolean values");
    require(tj_array_index_float_raw(a,2)==-42.0,"raw widening fallback");
    (void)tj_array_index_int_raw(a,-1); check_error();
    (void)tj_array_index_bool_raw(a,0); check_error();
    (void)tj_array_index_float_raw(f,INT64_MAX); check_error();
    size_t before=tj_parallel_mode?tj_pending_heap_count:tj_gc_allocations;
    for(int i=0;i<1000;i++) require(tj_parallel_index_int(a,two)==-42,"unboxed read");
    require(before==(tj_parallel_mode?tj_pending_heap_count:tj_gc_allocations),"read allocated");
    for(int i=0;i<1024;i++) { tj_parallel_push(grow,tj_int(i)); if(i%31==0) collect(); }
    require(grow->x.a.kind==I && grow->x.a.n==1024 && tj_parallel_index_int(grow,tj_int(1023))==1023,"empty growth");
    tj_parallel_setindex(a,one,tj_int(123)); require(tj_parallel_index_int(a,one)==123,"scalar mutation");
    tj_parallel_setindex(b,one,tj_bool(1)); require(tj_parallel_index_bool(b,one),"bool mutation");
    tj_parallel_setindex(f,zero,tj_float(2.5)); require(tj_parallel_index_float(f,zero)==2.5,"float mutation");
    tj_compiler_array_extend(grow,grow); require(grow->x.a.n==2048 && tj_parallel_index_int(grow,tj_int(1024))==0,"self append");
    tj_compiler_array_truncate(grow,two); require(grow->x.a.n==2 && grow->x.a.kind==I,"truncate");
    roots[7]=tj_compiler_packed_seal(grow); require(tj_compiler_packed_get_raw_i64(roots[7],1)==1,"packed snapshot");
    V *alias=a; tj_parallel_setindex(a,one,tj_string("promoted")); collect();
    require(alias->x.a.kind==N && !strcmp(tj_parallel_index(alias,one)->x.s,"promoted") && tj_parallel_index_int(alias,two)==-42,"promotion preserves alias and references");
    require(tj_array_index_int_raw(alias,2)==-42,"raw access after promotion");
    (void)tj_array_index_int_raw(alias,1); check_error();
    tj_parallel_push(b,tj_string("mixed")); collect(); require(b->x.a.kind==N && tj_parallel_index_bool(b,one),"push promotion");
    roots[8]=tj_array(1,tj_string("x")); tj_compiler_array_extend(roots[8],grow); collect();
    require(tj_parallel_index_int(roots[8],two)==1,"mixed bulk append");
    roots[9]=tj_array(2,tj_int(9),tj_int(10)); tj_compiler_array_extend(roots[9],roots[8]); collect();
    require(((V*)roots[9])->x.a.kind==N && !strcmp(tj_parallel_index(roots[9],two)->x.s,"x"),"bulk promotion");
    require(!strcmp(str(grow),"[0, 1]"),"rendering");
    tj_parallel_index(grow,tj_int(-1)); check_error(); tj_parallel_setindex(grow,tj_int(99),zero); check_error();
    tj_parallel_index_bool(grow,zero); check_error();
    tj_gc_leave(&frame); puts("unboxed arrays: PASS"); return 0;
}
