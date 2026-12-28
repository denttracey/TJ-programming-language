/* Packed edge snapshots and per-function scratch lifetime. */
#include "../runtime/tj_runtime.c"
static void require(int yes,const char *why){if(!yes){fprintf(stderr,"IR region: %s\n",why);exit(1);}}
static void error(void){require(tj_has_error(),"expected error");tj_take_error();}
int main(void){
 setenv("TJ_COMPILER_VALUE_CACHE","0",1);tj_compiler_parallel_enable();TJGCFrame f;void *roots[5]={0};tj_gc_enter(&f,roots,5);
 require(tj_compiler_ir_arenas,"IR arenas not enabled");
 tj_compiler_arena_phase(tj_int(0));
 V *ids=tj_array(0);roots[0]=ids;
 tj_push(ids,tj_int(1));tj_push(ids,tj_int(4294967295LL));
 V *packed=tj_compiler_packed_seal(ids);roots[1]=packed;
 require(packed->tag==Y&&tj_compiler_packed_len_i64(packed)==2,"packed edge shape");
 tj_setindex(ids,tj_int(0),tj_int(9));
 require(tj_compiler_packed_get_i64(packed,tj_int(0))==1&&tj_compiler_packed_get_i64(packed,tj_int(1))==4294967295LL,"snapshot changed");
 tj_push(ids,tj_int(-1));tj_compiler_packed_seal(ids);error();
 tj_setindex(ids,tj_int(2),tj_string("invalid"));tj_compiler_packed_seal(ids);error();
 tj_compiler_packed_get(packed,tj_int(2));error();
 tj_compiler_arena_phase(tj_int(3));require(tj_compiler_function_slab(),"scope inactive");
 V *live=tj_string("escaping IR scratch");roots[2]=live;
 require(tj_heap_slab((TJHeap*)live-1)!=NULL,"scratch not in slab");
 for(int i=0;i<10000;i++)(void)tj_string("temporary instruction");
 require(atomic_load(&tj_slab_reserved)<=1024u*1024u,"budget exceeded");
 tj_compiler_arena_phase(tj_int(4));require(!tj_compiler_function_slab()&&!tj_local_slab,"scope not retired");
 V *output=tj_string("emitted IR");roots[3]=output;
 require(!tj_heap_slab((TJHeap*)output-1),"output pinned in scratch slab");
 tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();
 require(!strcmp(live->x.s,"escaping IR scratch")&&!strcmp(output->x.s,"emitted IR"),"live values lost");
 roots[2]=NULL; tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();
 require(atomic_load(&tj_slab_reserved)==0,"dead slab retained");
 roots[4]=tj_compiler_start_workers(tj_int(32));require(tj_parallel_mode,"parallel transition");
 tj_compiler_arena_phase(tj_int(3));require(tj_compiler_function_slab(),"parallel scope inactive");
 roots[2]=tj_string("parallel scratch");tj_compiler_arena_phase(tj_int(4));
 tj_heap_publish();tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();
 require(!strcmp(((V*)roots[2])->x.s,"parallel scratch"),"parallel live value lost");
 roots[0]=roots[1]=roots[2]=roots[3]=roots[4]=NULL;tj_heap_publish();tj_gc_minor_streak=tj_gc_major_interval;tj_collect_heap();
 require(atomic_load(&tj_slab_reserved)==0,"parallel dead slab retained");
 tj_gc_leave(&f);puts("Packed edge and IR scratch lifetime: PASS");return 0;
}
