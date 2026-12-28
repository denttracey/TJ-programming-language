/* Identical wide shadow-frame graph under scalar versus batched scanning. */
#include "../runtime/tj_runtime.c"
#define ROOTS 32768
#define ROUNDS 60
static int order_u64(const void *a,const void*b){uint64_t x=*(const uint64_t*)a,y=*(const uint64_t*)b;return x<y?-1:x>y;}
int main(void){
 TJGCFrame frame;void *roots[ROOTS]={0};tj_gc_enter(&frame,roots,ROOTS);
 for(int i=0;i<ROOTS;i+=8){V*v=tj_int(i/8);for(int j=0;j<8;j++)roots[i+j]=v;}
 uint64_t pause[ROUNDS],total=0;long long checksum=0;
 for(int r=0;r<ROUNDS;r++){
  for(int i=0;i<128;i++){int at=((r*128+i)*8)%ROOTS;V*v=tj_int(r*128+i);for(int j=0;j<8;j++)roots[at+j]=v;}
  uint64_t start=tj_slice_clock();tj_collect_heap();pause[r]=tj_slice_clock()-start;total+=pause[r];
  for(int i=0;i<ROOTS;i+=8)checksum+=((V*)roots[i])->x.i;
 }
 qsort(pause,ROUNDS,sizeof(*pause),order_u64);
 printf("checksum=%lld collections=%zu requests=%zu root_ns=%llu total_ns=%llu p95_ns=%llu max_ns=%llu header=%zu\n",checksum,tj_gc_collections,(size_t)tj_gc_allocations,(unsigned long long)atomic_load(&tj_profile_ns[TJ_PROF_GC_ROOTS]),(unsigned long long)total,(unsigned long long)pause[(ROUNDS*95+99)/100-1],(unsigned long long)pause[ROUNDS-1],sizeof(TJHeap));
 tj_gc_leave(&frame);return 0;
}
