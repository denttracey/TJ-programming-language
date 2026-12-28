/* Compiler-only immutable schema sharing; deliberately collide same name/arity. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int ok, const char *why) {
    if (!ok) { fprintf(stderr, "compiler cache: %s\n", why); exit(1); }
}
static V *record(const char *type, const char *field, V *value) {
    V *args[] = {(V *)field, value};
    return tj_struct_fixed((char *)type, 1, args);
}
int main(void) {
    tj_compiler_parallel_enable();
    TJGCFrame frame;
    void *roots[10] = {0};
    tj_gc_enter(&frame, roots, 10);
    int cache = tj_compiler_r4_cache && tj_compact_values;
    char type[]="CacheTest", field[]="original";
    V *a = record(type, field, tj_string("alpha")); roots[0]=a;
    V *b = record(type, field, tj_string("beta")); roots[1]=b;
    require((a->x.o.names==b->x.o.names)==cache,"schema sharing mismatch");
    require(a->x.o.vals!=b->x.o.vals,"shared mutable values");
    field[0]='X'; type[0]='X';
    require(tj_object_is(a,"CacheTest"),"borrowed mutable type name");
    require(!strcmp(tj_field(a,"original")->x.s,"alpha"),"borrowed mutable field name");
    tj_setfield(b,"original",tj_string("changed"));
    require(!strcmp(tj_field(a,"original")->x.s,"alpha"),"mutation escaped record");
    V *c=record("CacheTest","different",tj_string("gamma")); roots[2]=c;
    require(c->x.o.names!=a->x.o.names,"collision reused incompatible schema");
    require(!strcmp(tj_field(c,"different")->x.s,"gamma"),"collision field");
    V *d=record("CacheTest","different",tj_string("delta")); roots[3]=d;
    require((c->x.o.names==d->x.o.names)==cache,"post-collision cache mismatch");
    V *left=tj_string_n("A\0",2),*right=tj_string_n("B",1);roots[4]=left;roots[5]=right;
    V *text=tj_binary_opcode(TJ_OP_ADD,left,right);roots[6]=text;
    V *text2=tj_binary_opcode(TJ_OP_ADD,left,right);roots[7]=text2;
    require(text->text_len==3&&!memcmp(text->x.s,"A\0B",3),"embedded NUL concat");
    require((text==text2)==tj_compiler_r4_cache,"text cache mismatch");
    V *parts=tj_array(0);roots[8]=parts;tj_push(parts,left);tj_push(parts,right);
    V *joined=tj_join_strings(parts,tj_string(""));roots[9]=joined;
    require(joined->text_len==3&&!memcmp(joined->x.s,"A\0B",3),"embedded NUL join");
    /* Drop the cached schema's original owners, collect, then check that
       cache lookup is still valid. Also ensure evicted but live records survive. */
    roots[2]=roots[3]=NULL;
    for(int i=0;i<3;i++){tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();}
    require(!strcmp(tj_field(a,"original")->x.s,"alpha"),"evicted live schema lost");
    V *again=record("CacheTest","different",tj_string("again"));roots[2]=again;
    require(!strcmp(tj_field(again,"different")->x.s,"again"),"cache schema lost across GC");
    require(!strcmp(tj_field(b,"original")->x.s,"changed"),"mutation lost across GC");
    require(!tj_has_error(),"unexpected runtime error");
    tj_gc_leave(&frame);
    puts("Compiler schema and short-string cache: PASS");
    return 0;
}
