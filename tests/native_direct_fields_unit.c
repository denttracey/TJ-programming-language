/* Direct field pack, raw mutation, aliasing, legacy fallback and tracing. */
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *msg) { if(!ok){fprintf(stderr,"direct field unit: %s\n",msg);exit(1);} }
static void collect_now(void){tj_heap_publish();tj_collect_heap();}
int main(int argc,char **argv) {
    if(argc>1&&!strcmp(argv[1],"parallel"))tj_parallel_enable();
    TJGCFrame frame;void *roots[8]={0};tj_gc_enter(&frame,roots,8);
    TJDirectField pack[]={{.name="n",.scalar.i=INT64_MIN,.tag=I},{.name="f",.scalar.f=-0.0,.tag=F},{.name="b",.scalar.b=1,.tag=B},{.name="ref",.reference=tj_string("child"),.tag=N}};
    roots[3]=pack[3].reference;
    tj_heap_publish();tj_stats_snapshot();size_t constructor_before=tj_gc_allocations;
    V *v=tj_struct_direct("Mixed",4,pack);roots[0]=v;roots[3]=NULL;
    tj_heap_publish();tj_stats_snapshot();
    int inlined=tj_compact_values&&tj_gc_precise&&!tj_compiler_cache_enabled;
    require(tj_gc_allocations-constructor_before==(inlined?1:3),"direct constructor allocation count");
    require((v->x.o.vals==(V **)(v+1))==inlined,"reference storage layout");
    if(inlined)require(v->x.o.scalars==(TJScalarField *)(v->x.o.vals+4),"inline scalar storage");
    else require(((TJHeap *)v->x.o.scalars-1)->h.atomic,"fallback scalar storage not atomic");
    require(v->x.o.scalars&&v->x.o.names==(char **)(v->x.o.scalars+4),"combined scalar/name storage");
    require(!v->x.o.vals[0]&&!v->x.o.vals[1]&&!v->x.o.vals[2],"scalar pointer slots not empty");
    require(tj_field_int(v,"n")==INT64_MIN&&signbit(tj_field_float(v,"f"))&&tj_field_bool(v,"b"),"native width");
    roots[1]=tj_field(v,"n");
    for(int i=0;i<4;i++)collect_now();
    require(!strcmp(tj_field(v,"ref")->x.s,"child"),"reference lost");
    tj_heap_publish();tj_stats_snapshot();size_t before=tj_gc_allocations;
    for(int i=0;i<1000;i++){tj_field_set_int_raw(v,"n",i);tj_field_set_float_raw(v,"f",(double)i);tj_field_set_bool_raw(v,"b",i%2);}
    tj_heap_publish();tj_stats_snapshot();
    require(tj_gc_allocations==before,"raw setters allocated");
    require(tj_field_int(v,"n")==999&&tj_field_float(v,"f")==999.0&&tj_field_bool(v,"b"),"raw writes");
    require(((V*)roots[1])->x.i==INT64_MIN,"materialized snapshot mutated");
    tj_parallel_setfield(v,"n",tj_string("young"));collect_now();require(!strcmp(tj_field(v,"n")->x.s,"young"),"young reference lost");
    tj_field_set_int_raw(v,"n",42);collect_now();require(tj_field_int(v,"n")==42&&!v->x.o.vals[0],"reference to scalar");
    V *legacy=tj_struct("Legacy",1,"value",tj_string("boxed"));roots[2]=legacy;
    require(!legacy->x.o.scalars,"legacy fixture has raw storage");
    tj_field_set_int_raw(legacy,"value",17);collect_now();require(tj_field_int(legacy,"value")==17,"legacy fallback lost value");
    tj_field_set_int_raw(v,"missing",1);require(tj_has_error(),"missing field accepted");tj_take_error();
    if(!tj_parallel_mode){tj_compiler_seal_graph(v);tj_field_set_int_raw(v,"n",1);require(tj_has_error(),"sealed write accepted");tj_take_error();require(tj_field_int(v,"n")==42,"sealed write changed value");}
    tj_gc_leave(&frame);puts("Direct field unit: PASS");return 0;
}
