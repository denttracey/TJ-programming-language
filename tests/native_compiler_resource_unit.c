/* White-box checks for compiler-only memory and collection policy. */
#include "../runtime/tj_runtime.c"
static void require(int yes,const char *why){if(!yes){fprintf(stderr,"compiler resources: %s\n",why);exit(1);}}
int main(void){
 require(tj_compiler_dispatch_limit(4,768,256)==4,"admit current width");
 require(tj_compiler_dispatch_limit(4,768,550)==2,"reduce under measured pressure");
 require(tj_compiler_dispatch_limit(4,128,256)==1,"serial fallback");
 require(tj_compiler_dispatch_limit(2,768,128)==2,"no oscillation");
 require(tj_compiler_dispatch_limit(8,0,SIZE_MAX)==1,"overflow-safe pressure");
 require(tj_compiler_observe_wave(64,200,420,2)==110,"learn observed lane growth");
 require(tj_compiler_observe_wave(110,420,421,4)==110,"reserve is conservative");
 require(tj_compiler_observe_wave(64,0,SIZE_MAX,1)==SIZE_MAX,"overflow-safe observation");
 require(tj_compiler_dispatch_limit_reserved(4,768,400,110)==2,"learned reserve reduces width");
 require(tj_compiler_dispatch_limit_reserved(4,768,400,SIZE_MAX)==1,"large reserve falls back");
 const char *saved_workers=getenv("TJ_COMPILER_WORKERS");
 char *old_workers=saved_workers?strdup(saved_workers):NULL;
 const char *saved_budget=getenv("TJ_COMPILER_MEMORY_BUDGET_MB");
 char *old_budget=saved_budget?strdup(saved_budget):NULL;
 unsetenv("TJ_COMPILER_MEMORY_BUDGET_MB");
 setenv("TJ_COMPILER_WORKERS","auto",1);
 setenv("TJ_COMPILER_R10_AUTO","1",1);
 require(tj_compiler_memory_budget()==768,"auto default budget");
 require(tj_compiler_initial_lane_reserve()==64,"auto lane reserve");
 require(!tj_compiler_enough_functions(193)&&tj_compiler_enough_functions(256),"workload admission");
 require(tj_compiler_worker_limit()>=1&&tj_compiler_worker_limit()<=6,"auto CPU bound");
 setenv("TJ_COMPILER_MEMORY_BUDGET_MB","128",1);
 require(tj_compiler_worker_limit()==1,"auto constrained serial");
 unsetenv("TJ_COMPILER_MEMORY_BUDGET_MB");
 setenv("TJ_COMPILER_R10_AUTO","0",1);
 require(tj_compiler_memory_budget()==512&&tj_compiler_initial_lane_reserve()==128,"legacy policy");
 require(tj_compiler_enough_functions(8),"legacy threshold");
 unsetenv("TJ_COMPILER_R10_AUTO");
 if(old_workers){setenv("TJ_COMPILER_WORKERS",old_workers,1);free(old_workers);}else unsetenv("TJ_COMPILER_WORKERS");
 if(old_budget){setenv("TJ_COMPILER_MEMORY_BUDGET_MB",old_budget,1);free(old_budget);}else unsetenv("TJ_COMPILER_MEMORY_BUDGET_MB");
 unsigned headroom=0;
 require(tj_compiler_adapt_dispatch(4,4,768,700,&headroom)==1,"pressure down to serial");
 require(tj_compiler_adapt_dispatch(1,4,768,128,&headroom)==1,"first recovery wave");
 require(tj_compiler_adapt_dispatch(1,4,768,128,&headroom)==2,"recover worker");
 require(tj_compiler_adapt_dispatch(2,2,768,128,&headroom)==2,"admission ceiling");
 setenv("TJ_COMPILER_VALUE_CACHE","0",1);tj_compiler_parallel_enable();TJGCFrame frame;void *roots[1]={0};tj_gc_enter(&frame,roots,1);
 require(!tj_parallel_mode,"compiler frontend remains serial");
 require(tj_compiler_policy,"adaptive compiler policy required");
 require(tj_gc_generational&&tj_gc_nursery_adaptive,"compiler policy setup");
 require(tj_compiler_resident_mib()>0,"RSS sampling");
 roots[0]=tj_array(0);V *a=roots[0];
 for(int i=0;i<24000;i++)tj_push(a,tj_int(i+1000));
 tj_gc_minor_streak=tj_gc_major_interval;
 tj_collect_heap();
 require(!tj_gc_minor&&!tj_parallel_mode,"serial frontend major collection");
 require(tj_gc_last_worker_count>=1,"collector worker count");
 if(tj_gc_workers>1&&!tj_gc_auto)require(tj_gc_last_worker_count==tj_gc_workers,"major mark helpers not admitted");
 for(int i=0;i<24000;i++)require(a->x.a.a[i]->x.i==i+1000,"live value lost");
 roots[0]=NULL;tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();
 require(!tj_heap_count&&!tj_heap_bytes,"unreachable graph retained");
 tj_gc_leave(&frame);
 printf("Compiler resource policy and serial-frontend major marking: PASS (workers=%u)\n",tj_gc_last_worker_count);return 0;
}
