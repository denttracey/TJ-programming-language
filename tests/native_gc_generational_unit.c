/* White-box tests for nonmoving generations and remembered-buffer barriers. */
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *message){if(!ok){fprintf(stderr,"generational GC: %s\n",message);exit(1);}}
static TJHeap *header(void *p){return (TJHeap*)p-1;}
/* Inline slots are an interior pointer, never an independently allocated
 * heap block. The remembered owner is the array header in compact mode. */
static TJHeap *array_storage_header(V *a){
 return header(tj_vector_is_inline(a,a->x.a.data)?(void*)a:a->x.a.data);
}
static void verify_generations(void){
 size_t bytes=0,young=0,remembered=0,expected=0,heap_count=0,expected_young=0,expected_bytes=0;
 for(unsigned shard=0;shard<TJ_HEAP_SHARDS;shard++){
  TJHeap *prev=NULL;
  for(TJHeap *h=tj_heap_heads[shard];h;h=h->h.next){
   require(++heap_count<=tj_heap_count,"cycle in primary list");
   require(h->h.shard==shard&&h->h.prev==prev,"primary link invariant");prev=h;
   if(tj_gc_old(h)){
    unsigned dirty=atomic_load(&h->h.remembered);
    require(!h->h.clean_candidate,"stale clean candidate");
    require(h->h.atomic?!dirty:h->h.tracked||dirty,"unclassified old block not remembered");
    if(dirty)expected++;else require(!h->h.gen_prev&&!h->h.gen_next,"clean old block linked");
   }else{expected_young++;expected_bytes+=h->h.size;}
  }
  prev=NULL;
  for(TJHeap *h=tj_young_heads[shard];h;h=h->h.gen_next){
   require(++young<=tj_heap_count&&!tj_gc_old(h)&&h->h.shard==shard&&h->h.gen_prev==prev,"nursery link invariant");prev=h;bytes+=h->h.size;
  }
  prev=NULL;
  for(TJHeap *h=tj_remembered_heads[shard];h;h=h->h.gen_next){
   require(++remembered<=tj_heap_count&&tj_gc_old(h)&&!h->h.atomic&&atomic_load(&h->h.remembered)&&h->h.shard==shard&&h->h.gen_prev==prev,"remembered link invariant");prev=h;
  }
 }
 require(heap_count==tj_heap_count&&young==expected_young&&bytes==expected_bytes&&young==atomic_load(&tj_young_count)&&bytes==atomic_load(&tj_young_bytes)&&remembered==expected,"generation counter mismatch");
}
static void collect(void){tj_heap_publish();tj_collect_heap();tj_stats_snapshot();verify_generations();}
static void force_major_collection(void){tj_gc_minor_streak=tj_gc_major_interval;collect();require(!tj_gc_minor,"major not selected");}
static int indexed(void *p){if(!tj_heap_count)return 0;TJTrace view={0};view.count=tj_heap_count;require(tj_index_prepare(&view),"index preparation");return tj_index_lookup(&view,(uintptr_t)p)!=NULL;}
int main(int argc,char **argv){
 if(argc>1&&!strcmp(argv[1],"parallel"))tj_parallel_enable();
 TJGCFrame frame;void *roots[8]={0};tj_gc_enter(&frame,roots,8);
 require(tj_gc_generational,"mode not selected");tj_profile_enabled=1;
 V *zero=tj_int(0),*key=tj_int(1),*arr=tj_array(1,zero),*map=tj_map(1,key,zero),*obj=tj_struct("Box",1,"value",zero);
 roots[0]=arr;roots[1]=map;roots[2]=obj;roots[3]=key;roots[5]=zero;
 void **raw=tj_heap_calloc(1,sizeof(void*));roots[4]=raw;
 for(unsigned i=0;i<tj_gc_promotion_age+2;i++)collect();
 require(tj_gc_old(header(arr))&&tj_gc_old(array_storage_header(arr)),"promotion did not occur");
 require(!atomic_load(&array_storage_header(arr)->h.remembered)&&!atomic_load(&header(map->x.m.v)->h.remembered)&&!atomic_load(&header(obj->x.o.vals)->h.remembered),"clean old buffers still dirty");
 /* Dead nursery head and old primary successor must unlink separately.
  * Exercise exactly the shape that a nursery-only sweep must preserve. */
 size_t old_count=tj_heap_count;void *dead_head=tj_heap_malloc(37);uintptr_t dead_head_addr=(uintptr_t)dead_head;
 tj_gc_minor_streak=0;collect();require(tj_heap_count==old_count&&!indexed((void*)dead_head_addr),"nursery head damaged old primary list");
 V *a=tj_string("array child"),*b=tj_string("map child"),*c=tj_string("object child");
 tj_setindex(arr,zero,a);tj_setindex(map,key,b);tj_setfield(obj,"value",c);
 *raw=tj_string("untracked child");
 require(atomic_load(&array_storage_header(arr)->h.remembered)&&atomic_load(&header(map->x.m.v)->h.remembered)&&atomic_load(&header(obj->x.o.vals)->h.remembered),"old store not remembered");
 V *dead=tj_int(989);uintptr_t dead_address=(uintptr_t)dead;
 collect();require(tj_gc_minor,"minor not selected");
 require(!indexed((void*)dead_address),"dead nursery object not reclaimed");
 require(!strcmp(tj_field(obj,"value")->x.s,"object child")&&!strcmp(tj_index(arr,zero)->x.s,"array child")&&!strcmp(tj_index(map,key)->x.s,"map child")&&!strcmp(((V*)*raw)->x.s,"untracked child"),"old to young child lost");
 /* Growth replaces the backing buffer. Old header is conservative, new
  * backing is young, and later writes into its promoted buffer re-dirty it. */
 for(int i=0;i<96;i++){tj_push(arr,tj_int(i));tj_setindex(map,tj_int(i+100),tj_int(i));if(i%7==0)collect();}
 require(arr->x.a.n==97&&map->x.m.n==97&&tj_unbox_int(arr->x.a.a[96])==95,"growth lost values");
 for(unsigned i=0;i<tj_gc_promotion_age+2;i++)collect();
 V *oldarr=arr;roots[0]=NULL;tj_gc_minor_streak=0;collect();require(indexed(oldarr),"minor reclaimed old object");
 force_major_collection();require(!indexed(oldarr),"major retained unreachable old object");
 /* An unreachable old owner still retains a young child in a minor.
  * Its full collection must reclaim both. */
 V *orphan=tj_struct("Orphan",1,"child",zero);roots[6]=orphan;
 for(unsigned i=0;i<tj_gc_promotion_age+2;i++)collect();
 V *child=tj_string("reachable only through old garbage");tj_setfield(orphan,"child",child);roots[6]=NULL;tj_gc_minor_streak=0;collect();
 require(indexed(orphan)&&indexed(child),"minor dropped old-owner child");
 force_major_collection();require(!indexed(orphan)&&!indexed(child),"major retained unreachable old/young pair");
 /* Pending allocations freed before publication never enter either list. */
 void *pending=tj_heap_malloc(64);tj_heap_free(pending);collect();
 require(tj_gc_minors&&tj_gc_majors&&atomic_load(&tj_gc_promoted)&&tj_gc_cleaned&&atomic_load(&tj_gc_barrier_writes),"generation counters not exercised");
 if(tj_gc_barrier_elide)require(atomic_load(&tj_gc_barrier_skips)>0,"young barrier elision not exercised");
 else require(!atomic_load(&tj_gc_barrier_skips),"disabled elision still skipped");
 if(tj_parallel_mode&&tj_gc_workers>1)require(tj_gc_parallel_reported,"parallel GC not exercised");
 memset(roots,0,sizeof roots);force_major_collection();require(!tj_heap_count&&!tj_heap_bytes,"major failed to reclaim graph");
 tj_gc_leave(&frame);printf("Generational graph invariants: PASS (workers=%u elide=%d)\n",tj_gc_workers,tj_gc_barrier_elide);return 0;
}
