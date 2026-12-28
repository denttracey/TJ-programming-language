/* Identical live graph, mutations, allocations and explicit collection schedule
 * in both GC modes. Collector-only pauses exclude waiting for mutators. */
#include "../runtime/tj_runtime.c"
#define OLD_COUNT 24000
#define ROUNDS 36
#define GARBAGE 2000
static int compare_ns(const void *a,const void *b){uint64_t x=*(const uint64_t*)a,y=*(const uint64_t*)b;return (x>y)-(x<y);}
static void collect(void){tj_heap_publish();tj_collect_heap();tj_stats_snapshot();}
int main(void){
 tj_parallel_enable();TJGCFrame frame;void *roots[2]={0};tj_gc_enter(&frame,roots,2);
 V *stable=tj_array(0),*changing=tj_array(1,tj_int(0));roots[0]=stable;roots[1]=changing;
 for(int i=0;i<OLD_COUNT;i++)tj_push(stable,tj_int(i));
 for(unsigned i=0;i<4;i++)collect();
 uint64_t pause[ROUNDS],total=0,start=tj_slice_clock();long long checksum=0;
 size_t initial_allocations=tj_gc_allocations,initial_minor=tj_gc_minors,initial_major=tj_gc_majors,initial_minor_swept=atomic_load(&tj_gc_minor_swept),initial_major_swept=atomic_load(&tj_gc_major_swept);
 for(unsigned r=0;r<ROUNDS;r++){
  for(int i=0;i<GARBAGE;i++)tj_int((long long)i+r);
  tj_setindex(changing,tj_int(0),tj_int(r));
  uint64_t before=tj_slice_clock();collect();pause[r]=tj_slice_clock()-before;total+=pause[r];
  checksum+=tj_unbox_int(stable->x.a.a[(r*661u)%OLD_COUNT])+tj_unbox_int(changing->x.a.a[0]);
 }
 uint64_t elapsed=tj_slice_clock()-start;size_t allocation_requests=tj_gc_allocations-initial_allocations;
 size_t minor=tj_gc_minors-initial_minor,major=tj_gc_generational?tj_gc_majors-initial_major:ROUNDS;
 size_t minor_swept=atomic_load(&tj_gc_minor_swept)-initial_minor_swept,major_swept=atomic_load(&tj_gc_major_swept)-initial_major_swept;
 qsort(pause,ROUNDS,sizeof(*pause),compare_ns);
 roots[0]=roots[1]=NULL;tj_gc_minor_streak=tj_gc_major_interval;collect();if(tj_heap_count||tj_heap_bytes)abort();
 tj_gc_leave(&frame);
 printf("checksum=%lld allocations=%zu collections=%d minor=%zu major=%zu minor_swept=%zu major_swept=%zu elapsed_ns=%llu collect_ns=%llu p50_ns=%llu p95_ns=%llu max_ns=%llu\n",checksum,allocation_requests,ROUNDS,minor,major,minor_swept,major_swept,(unsigned long long)elapsed,(unsigned long long)total,(unsigned long long)pause[ROUNDS/2],(unsigned long long)pause[(ROUNDS*95+99)/100-1],(unsigned long long)pause[ROUNDS-1]);
 return 0;
}
