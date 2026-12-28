/* Compiler-only region storage, serial shard sweep and transition accounting. */
#include "../runtime/tj_runtime.c"
static void require(int yes,const char *why){if(!yes){fprintf(stderr,"compiler epochs: %s\n",why);exit(1);}}
static void check_lists(void){
 size_t bytes=0,count=0,young=0,yn=0;
 unsigned occupied=0;
 for(unsigned s=0;s<TJ_HEAP_SHARDS;s++){
  size_t b=0,n=0;TJHeap *prev=NULL;
  for(TJHeap *h=tj_heap_heads[s];h;h=h->h.next){require(h->h.prev==prev&&h->h.shard==s,"heap link");prev=h;b+=h->h.size;n++;}
  if(n)occupied++;
  if(tj_parallel_mode){require(b==atomic_load(&tj_heap_stats[s].bytes),"shard bytes");require(n==atomic_load(&tj_heap_stats[s].count),"shard count");}
  bytes+=b;count+=n;
  prev=NULL;
  for(TJHeap *h=tj_young_heads[s];h;h=h->h.gen_next){require(h->h.gen_prev==prev&&h->h.shard==s&&!tj_gc_old(h),"young links");prev=h;young+=h->h.size;yn++;}
 }
 tj_stats_snapshot();require(bytes==tj_heap_bytes&&count==tj_heap_count,"global totals");
 require(young==tj_young_bytes&&yn==tj_young_count,"nursery totals");
 if(!tj_parallel_mode&&count>1024&&tj_compiler_parallel_sweep)require(occupied>1,"serial sharding not active");
}
int main(void){
 setenv("TJ_COMPILER_VALUE_CACHE","0",1);tj_compiler_parallel_enable();TJGCFrame f;void *roots[2]={0};tj_gc_enter(&f,roots,2);
 V *a=tj_array(0);roots[0]=a;
 for(int i=0;i<20000;i++){tj_push(a,tj_int(100000+i));(void)tj_string("discarded scratch");}
 check_lists();
 if(tj_compiler_arenas){require(tj_local_slab!=NULL,"arena missing");require(tj_heap_slab((TJHeap*)a-1)!=NULL,"small object outside arena");}
 tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();check_lists();
 if(tj_compiler_arenas)require(tj_local_slab==NULL,"collector failed to retire epoch");
 for(int i=0;i<20000;i++)require(a->x.a.a[i]->x.i==100000+i,"retained graph lost");
 roots[1]=tj_int(12);V *width=tj_compiler_start_workers(roots[1]);require(width->x.i>=2&&tj_parallel_mode,"parallel transition failed");
 tj_heap_publish();check_lists();
 for(int i=0;i<4096;i++)tj_push(a,tj_int(200000+i));
 tj_heap_publish();tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();check_lists();
 for(int i=0;i<4096;i++)require(a->x.a.a[i+20000]->x.i==200000+i,"post-transition edge lost");
 roots[0]=roots[1]=NULL;tj_heap_publish();tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();check_lists();
 require(!tj_heap_bytes&&!tj_heap_count,"unreachable graph retained");
 tj_gc_leave(&f);puts("compiler arena and sharded sweep transition: PASS");return 0;
}
