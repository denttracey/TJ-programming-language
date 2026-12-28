/* Fixed work for collector latency, throughput and RSS. Collector pauses
 * below exclude mutator rendezvous; the companion task benchmark includes
 * the runtime's measured aggregate rendezvous wait. */
#include "../runtime/tj_runtime.c"
#include <sys/resource.h>
#ifndef STABLE
#define STABLE 24000
#endif
#ifndef ROUNDS
#define ROUNDS 120
#endif
#ifndef GARBAGE
#define GARBAGE 2000
#endif
static int compare_ns(const void *a,const void *b){uint64_t x=*(const uint64_t*)a,y=*(const uint64_t*)b;return (x>y)-(x<y);}
static void collect(void){tj_heap_publish();tj_collect_heap();tj_stats_snapshot();}
static uint64_t percentile(uint64_t *v,unsigned n,unsigned pct){if(!n)return 0;qsort(v,n,sizeof(*v),compare_ns);return v[(n*pct+99)/100-1];}
static V *make_stable(int offset){V *a=tj_array(0);for(int i=0;i<STABLE;i++)tj_push(a,tj_int(i+offset));return a;}
int main(int argc,char **argv){
 int mixed=argc>1&&!strcmp(argv[1],"mixed"),transient=argc>1&&!strcmp(argv[1],"transient");
 if(tj_gc_env_size("TJ_BENCH_COMPILER_FRONTEND",0))tj_compiler_parallel_enable();else tj_parallel_enable();
 tj_profile_enabled=1;TJGCFrame frame;void *roots[2]={0};tj_gc_enter(&frame,roots,2);tj_profile_enabled=1;
 V *stable=transient?tj_array(1,tj_int(0)):make_stable(0),*changing=tj_array(1,tj_int(0));roots[0]=stable;roots[1]=changing;
 for(unsigned i=0;i<4;i++)collect();
 uint64_t all[ROUNDS],major[ROUNDS],minor[ROUNDS],total=0,start=tj_slice_clock();unsigned nmajor=0,nminor=0,serial=0,parallel=0;long long checksum=0;
 size_t alloc0=tj_gc_allocations,bytes0=tj_stats_total(3),refresh0=tj_gc_major_hint_refresh;int offset=0;
 for(unsigned r=0;r<ROUNDS;r++){
  if(mixed&&r%12==0){offset=(int)r;stable=make_stable(offset);roots[0]=stable;}
  for(int i=0;i<GARBAGE;i++)tj_int((long long)i+r);
  tj_setindex(changing,tj_int(0),tj_int(r));
  uint64_t before=tj_slice_clock();collect();uint64_t ns=tj_slice_clock()-before;all[r]=ns;total+=ns;
  if(tj_gc_minor)minor[nminor++]=ns;else major[nmajor++]=ns;
  if(tj_gc_last_worker_count>1)parallel++;else serial++;
  checksum+=tj_unbox_int(stable->x.a.a[transient?0:(r*661u)%STABLE])+tj_unbox_int(changing->x.a.a[0]);
 }
 uint64_t elapsed=tj_slice_clock()-start;size_t requests=tj_gc_allocations-alloc0,bytes=tj_stats_total(3)-bytes0,refresh=tj_gc_major_hint_refresh-refresh0;
 struct rusage ru;if(getrusage(RUSAGE_SELF,&ru))abort();size_t rss=(size_t)ru.ru_maxrss;
#ifdef __APPLE__
 rss/=1024;
#endif
 uint64_t p50=percentile(all,ROUNDS,50),p95=percentile(all,ROUNDS,95),p99=percentile(all,ROUNDS,99),mx=all[ROUNDS-1];
 uint64_t maj95=percentile(major,nmajor,95),majmax=nmajor?major[nmajor-1]:0,min95=percentile(minor,nminor,95);
 roots[0]=roots[1]=NULL;tj_gc_minor_streak=tj_gc_major_interval;collect();if(tj_heap_count||tj_heap_bytes)abort();tj_gc_leave(&frame);
 printf("checksum=%lld requests=%zu requested_bytes=%zu rss_kib=%zu collections=%d minor=%u major=%u serial=%u parallel=%u header_bytes=%zu refresh=%zu elapsed_ns=%llu collect_ns=%llu p50_ns=%llu p95_ns=%llu p99_ns=%llu max_ns=%llu major_p95_ns=%llu major_max_ns=%llu minor_p95_ns=%llu\n",checksum,requests,bytes,rss,ROUNDS,nminor,nmajor,serial,parallel,sizeof(TJHeap),refresh,(unsigned long long)elapsed,(unsigned long long)total,(unsigned long long)p50,(unsigned long long)p95,(unsigned long long)p99,(unsigned long long)mx,(unsigned long long)maj95,(unsigned long long)majmax,(unsigned long long)min95);
 return 0;
}
