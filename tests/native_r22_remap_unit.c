/* Transactional packed remapping: native oracle, aliasing, ownership and GC. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void req(int ok,const char *why){if(!ok){fprintf(stderr,"R22: %s\n",why);exit(1);}}
int main(void){
    tj_compiler_parallel_enable();
    void *roots[8]={0}; TJGCFrame frame; tj_gc_enter(&frame,roots,8);
    req(tj_compiler_start_workers(tj_int(64))->x.i>=2,"worker admission");
    V *src=roots[0]=tj_bytearray(tj_int(0)), *map=roots[1]=tj_bytearray(tj_int(0));
    V *dst=roots[2]=tj_bytearray(tj_int(0));
    for(int i=0;i<256;i++) tj_compiler_packed_push_raw(map,(i*17)%257+1);
    uint32_t seed=123456789u;
    unsigned long long checked=0;
    for(int trial=0;trial<128;trial++){
        tj_compiler_packed_retire(src,tj_int(65536));
        tj_compiler_packed_retire(dst,tj_int(65536));
        unsigned n=1+(unsigned)trial*3;
        for(unsigned i=0;i<n;i++){seed=seed*1664525u+1013904223u;tj_compiler_packed_push_raw(src,seed%256);}
        req(tj_compiler_packed_remap_raw(dst,src,map,0,n)==0,"valid remap");
        for(unsigned i=0;i<n;i++){
            long long a=tj_compiler_packed_get_raw_i64(src,i);
            req(tj_compiler_packed_get_raw_i64(dst,i)==(a*17)%257,"independent oracle");checked++;
        }
        req(tj_compiler_packed_remap_raw(dst,src,map,n,1)==UINT32_MAX,"out of range");
        req(tj_compiler_packed_len_i64(dst)==n,"transaction unchanged");
        tj_gc_poll();
    }
    tj_compiler_packed_retire(src,tj_int(0));
    tj_compiler_packed_push_raw(src,0);tj_compiler_packed_push_raw(src,1);
    req(tj_compiler_packed_remap_raw(src,src,map,0,2)==2,"self alias");
    req(tj_compiler_packed_get_raw_i64(src,2)==0&&tj_compiler_packed_get_raw_i64(src,3)==17,"self alias data");
    tj_compiler_packed_set_raw(map,1,0);
    req(tj_compiler_packed_remap_raw(src,src,map,0,2)==UINT32_MAX&&tj_compiler_packed_len_i64(src)==4,"missing mapping rollback");
    req(tj_compiler_packed_remap_raw(map,src,map,0,1)==UINT32_MAX,"map alias rejected");
    tj_compiler_packed_set_raw(map,1,18);
    V *frozen=roots[3]=tj_compiler_packed_take(map);
    tj_publish_value(src);
    req(tj_compiler_packed_remap_raw(dst,src,frozen,0,2)!=UINT32_MAX,"shared source immutable map");
    tj_publish_value(dst);
    req(tj_compiler_packed_remap_raw(dst,src,frozen,0,2)==UINT32_MAX,"shared destination fallback");
    V *rows=roots[4]=tj_bytearray(tj_int(0)), *handles=roots[5]=tj_bytearray(tj_int(0));
    V *locations=roots[6]=tj_bytearray(tj_int(512*8));
    for(unsigned i=0;i<512;i++) {
        req(tj_compiler_packed_append_row_raw(rows,i,7,-4,0,0,0,0)==i,"definition row");
        tj_compiler_packed_push_raw(handles,511-i);
    }
    req(tj_compiler_packed_index_block_raw(rows,handles,locations,9)==0,"block index");
    for(unsigned i=0;i<512;i++) {
        req(tj_compiler_packed_get_raw_i64(locations,2*i)==11,"indexed block");
        req(tj_compiler_packed_get_raw_i64(locations,2*i+1)==512-i,"indexed position");
    }
    req(tj_compiler_packed_index_block_raw(rows,handles,locations,9)==1,"duplicate block definitions");
    tj_compiler_packed_retire(locations,tj_int(65536));
    tj_compiler_packed_fill_raw(locations,1024,0);
    tj_compiler_packed_set_raw(handles,511,511);
    req(tj_compiler_packed_index_block_raw(rows,handles,locations,0)==1,"duplicate inside block");
    tj_compiler_packed_retire(locations,tj_int(65536));
    tj_compiler_packed_fill_raw(locations,1024,0);
    tj_compiler_packed_set_raw(handles,511,512);
    req(tj_compiler_packed_index_block_raw(rows,handles,locations,0)==1,"invalid row handle");
    tj_compiler_packed_retire(locations,tj_int(65536));
    tj_compiler_packed_fill_raw(locations,1024,0);
    tj_compiler_packed_set_raw(handles,511,0);
    tj_publish_value(rows); tj_publish_value(handles);
    req(tj_compiler_packed_index_block_raw(rows,handles,locations,0)==0,"shared read sources");
    tj_publish_value(locations);
    req(tj_compiler_packed_index_block_raw(rows,handles,locations,0)==2,"shared location fallback");
    req(tj_compiler_packed_index_block_raw(rows,handles,rows,0)==2,"index alias rejected");
    req(!tj_has_error(),"no pending errors");
    tj_gc_leave(&frame);tj_runtime_shutdown();printf("R22 native remap and index: PASS (%llu remapped words, 512 definitions)\n",checked);return 0;
}
