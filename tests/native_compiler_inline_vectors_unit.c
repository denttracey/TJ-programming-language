/* Inline vector tails must survive precise tracing, growth and promotion. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *why){if(!ok){fprintf(stderr,"inline vectors: %s\n",why);exit(1);}}
static void collect(int major){tj_heap_publish();tj_gc_minor_streak=major?tj_gc_major_interval:0;tj_collect_heap();}
static V *child(void){return tj_string("An intentionally long uncacheable string for testing young references in compiler vector storage.");}
static V *mutate(V *a){
    TJGCFrame frame;void *roots[2]={a,NULL};tj_gc_enter(&frame,roots,2);
    roots[1]=child();tj_parallel_setindex(a,tj_int(0),roots[1]);
    tj_parallel_push(a,a);tj_gc_leave(&frame);return tj_int(1);
}
int main(void){
    tj_compiler_parallel_enable(); TJGCFrame frame; void *roots[5]={0}; tj_gc_enter(&frame,roots,5);
    roots[4]=child(); V *a=tj_array(2,roots[4],tj_int(7)); roots[0]=a; roots[4]=NULL;
    int inlined=tj_compiler_r6_vectors && tj_compact_values;
    require(tj_vector_is_inline(a,a->x.a.data)==inlined,"reference layout");
    collect(1); require(tj_array_box(&a->x.a,0)->tag==S,"reference tracing");
    for(unsigned i=0;i<tj_gc_promotion_age+2;i++) collect(0);
    roots[4]=child(); tj_setindex(a,tj_int(0),roots[4]); roots[4]=NULL;
    if(tj_gc_generational){TJHeap *h=(TJHeap *)(inlined?(void*)a:a->x.a.data)-1;require(atomic_load(&h->h.remembered),"reference barrier");}
    collect(0); require(tj_array_box(&a->x.a,0)->tag==S,"young reference lost");
    tj_push(a,a); collect(0); require(!tj_vector_is_inline(a,a->x.a.data)&&tj_array_box(&a->x.a,2)==a,"growth or cycle");
    roots[4]=child();tj_push(a,roots[4]);roots[4]=NULL;collect(0);require(tj_array_box(&a->x.a,3)->tag==S,"grown array reference lost");
    int64_t vals[]={11,22,33};V *b=tj_array_int_fixed(3,vals);roots[1]=b;
    require(tj_vector_is_inline(b,b->x.a.data)==inlined,"scalar layout");
    for(unsigned i=0;i<tj_gc_promotion_age+2;i++)collect(0);
    roots[4]=child();tj_setindex(b,tj_int(1),roots[4]);roots[4]=NULL;collect(0);
    require(!b->x.a.kind&&tj_array_box(&b->x.a,0)->x.i==11&&tj_array_box(&b->x.a,1)->tag==S&&tj_array_box(&b->x.a,2)->x.i==33,"scalar promotion");
    V *z=tj_bytearray(tj_int(0));roots[2]=z;require(tj_vector_is_inline(z,z->x.bytes.p)==inlined,"byte layout");
    for(unsigned i=0;i<tj_gc_promotion_age+2;i++)collect(0);
    for(int i=0;i<100;i++)tj_compiler_packed_push_raw(z,123456+i);
    collect(0);collect(1);require(!tj_vector_is_inline(z,z->x.bytes.p),"byte growth");
    for(int i=0;i<100;i++)require(tj_compiler_packed_get_raw_i64(z,i)==123456+i,"packed data lost");
    if(getenv("TJ_R6_TEST_PARALLEL")){
        roots[3]=tj_array(2,tj_string("old"),tj_int(2)); V *shared=roots[3];
        for(unsigned i=0;i<tj_gc_promotion_age+2;i++)collect(0);
        require(tj_compiler_start_workers(tj_int(64))->x.i>=2,"worker admission");
        tj_rt_lock();roots[4]=tj_task_spawn((void*)mutate,shared,0);
        V *result=tj_task_join(roots[4]);require(result && result->tag==I&&result->x.i==1,"worker result");
        tj_rt_unlock();roots[4]=NULL;collect(0);
        require(tj_array_box(&shared->x.a,0)->tag==S&&tj_array_box(&shared->x.a,2)==shared,"worker growth/write lost");
    }
    require(!tj_has_error(),"runtime error");tj_gc_leave(&frame);tj_runtime_shutdown();puts("Compiler inline vectors: PASS");return 0;
}
