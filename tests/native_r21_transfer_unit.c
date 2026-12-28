/* Verify destructive freezing and batched bounds validation with precise GC. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *why) {
    if(!ok){fprintf(stderr,"R21: %s\n",why);exit(1);}
}
static void rejected(void){require(tj_has_error(),"expected error");tj_take_error();}
int main(void){
    tj_compiler_parallel_enable();
    TJGCFrame frame; void *roots[8]={0}; tj_gc_enter(&frame,roots,8);
    require(tj_compiler_start_workers(tj_int(64))->x.i>=2,"worker admission");
    V *rows=roots[0]=tj_bytearray(tj_int(0));
    V *words=roots[1]=tj_bytearray(tj_int(0));
    V *handles=roots[2]=tj_bytearray(tj_int(0));
    require(tj_compiler_packed_fill_raw(words,512,97)==0,"initial operands");
    for(int i=0;i<64;i++)require(tj_compiler_packed_append_row_raw(rows,i,7,-4,0,2,2,2)==i,"row append");
    for(int i=0;i<64;i++)tj_compiler_packed_push_raw(handles,i);
    require(tj_compiler_packed_validate_rows(rows,handles,tj_int(512))->x.i==0,"batch valid");
    require(tj_compiler_packed_validate_rows(rows,handles,tj_int(3))->x.i==2,"invalid span");
    tj_compiler_packed_set_raw(handles,63,UINT32_MAX);
    require(tj_compiler_packed_validate_rows(rows,handles,tj_int(512))->x.i==1,"invalid handle");
    tj_compiler_packed_set_raw(handles,63,63);
    unsigned char *rp=rows->x.bytes.p,*wp=words->x.bytes.p;
    require(!tj_vector_is_inline(rows,rp)&&!tj_vector_is_inline(words,wp),"external slabs");
    V *fr=roots[3]=tj_compiler_packed_take(rows),*fw=roots[4]=tj_compiler_packed_take(words);
    require(fr->tag==Y&&fw->tag==Y&&fr->x.bytes.p==rp&&fw->x.bytes.p==wp,"zero-copy pointer identity");
    require(rows->x.bytes.n==0&&rows->x.bytes.p==NULL&&words->x.bytes.n==0&&words->x.bytes.p==NULL,"source detached");
    require(tj_compiler_packed_take(fr)==fr,"immutable identity");
    tj_compiler_packed_fill_raw(words,32,123);
    tj_compiler_packed_retire(rows,tj_int(0));
    tj_compiler_packed_retire(words,tj_int(0));
    tj_compiler_packed_set_raw(fr,0,0); rejected();
    tj_publish_value(handles);
    tj_compiler_packed_take(handles); rejected();
    require(tj_compiler_packed_len_i64(handles)==64,"published builder intact");
    tj_publish_value(fr);tj_publish_value(fw);
    roots[0]=roots[1]=NULL;
    for(int i=0;i<96;i++){(void)make(I);tj_gc_poll();}
    require(tj_compiler_packed_row_field_raw(fr,63,0)==63,"frozen row survives retirement and collection");
    require(tj_compiler_packed_row_field_raw(fr,63,2)==-4,"signed type code");
    require(tj_compiler_packed_operand_raw(fr,fw,63,1,3)==97,"frozen operand");
    require(tj_compiler_packed_validate_rows(fr,handles,tj_int(512))->x.i==0,"immutable batch");
    require(tj_compiler_packed_span_get_raw(fw,500,12,11)==97,"last valid span word");
    require(tj_compiler_packed_span_get_raw(fw,500,13,0)==UINT32_MAX,"oversized span rejected");
    require(tj_compiler_packed_span_get_raw(fw,-1,1,0)==UINT32_MAX,"negative start rejected");
    require(tj_compiler_packed_span_get_raw(fw,0,1,1)==UINT32_MAX,"missing span element");
    V *small=roots[5]=tj_bytearray(tj_int(4));
    tj_compiler_packed_set_raw(small,0,77);
    V *fs=roots[6]=tj_compiler_packed_take(small);
    require(fs->tag==Y&&tj_compiler_packed_len_i64(small)==0,"small transfer");
    tj_compiler_packed_push_raw(small,99);
    require(tj_compiler_packed_get_raw_i64(fs,0)==77,"small independent value");
    roots[7]=tj_bytearray(tj_int(3));
    tj_compiler_packed_take(roots[7]);rejected();
    require(!tj_has_error(),"no pending errors");
    tj_gc_leave(&frame);tj_runtime_shutdown();puts("R21 transfer and batch validation: PASS");return 0;
}
