/* Variable-width formatting, exact bytes, raw offsets and abort semantics. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *why){if(!ok){fprintf(stderr,"R7 stream: %s\n",why);exit(1);}}
static int truth(V *v){return v&&v->tag==B&&v->x.b;}
static void verify(const char *path,const char *expected){
    FILE *f=fopen(path,"rb");require(f!=NULL,"read output");
    size_t n=strlen(expected);char *buf=malloc(n+1);require(buf!=NULL,"buffer");
    require(fread(buf,1,n,f)==n&&!memcmp(buf,expected,n)&&fgetc(f)==EOF,"output mismatch");fclose(f);free(buf);
}
int main(void){
    tj_compiler_parallel_enable();TJGCFrame f;void *roots[12]={0};tj_gc_enter(&f,roots,12);
    char path[]="/tmp/tj-r7-stream.XXXXXX";int fd=mkstemp(path);require(fd>=0,"temp file");close(fd);
    V *name=roots[0]=tj_string(path), *empty=roots[1]=tj_array(0), *none=roots[2]=tj_string("");
    V *call=roots[3]=tj_array(7,tj_string("%4"),tj_string("ptr"),tj_string("old"),tj_string("i64"),tj_string("1"),tj_string("ptr"),tj_string("%3"));
    V *gep=roots[4]=tj_array(8,tj_string("%5"),tj_string("["),tj_string("4 x i64]"),tj_string("%4"),tj_string("i64"),tj_string("0"),tj_string("i64"),tj_string("1"));
    V *phi=roots[5]=tj_array(6,tj_string("%6"),tj_string("i64"),tj_string("1"),tj_string("entry"),tj_string("%7"),tj_string("loop"));
    roots[6]=tj_string("$C");roots[7]=tj_string("$G");roots[8]=tj_string("$P");roots[9]=tj_string("replacement");
    const char *expected="  %4 = call ptr @replacement(i64 1, ptr %3)\n  %5 = getelementptr [4 x i64], ptr %4, i64 0, i64 1\n  %6 = phi i64 [ 1, %entry ], [ %7, %loop ]\n";
    require(truth(tj_compiler_ir_stream(name,empty,tj_int(0))),"begin");
    require(truth(tj_compiler_ir_format_raw(call,0,7,roots[6],roots[9])),"raw call");
    require(truth(tj_compiler_ir_format(gep,tj_int(0),tj_int(8),roots[7],none)),"boxed gep");
    require(truth(tj_compiler_ir_format_raw(phi,0,6,roots[8],none)),"raw phi");
    require(truth(tj_compiler_ir_stream(name,empty,tj_int(2))),"commit");verify(path,expected);
    require(truth(tj_compiler_ir_stream(name,empty,tj_int(0))),"begin malformed");
    require(!truth(tj_compiler_ir_format_raw(call,0,6,roots[6],none)),"odd width accepted");
    require(!tj_ir_stream_file&&!tj_ir_stream_tmp,"bad width not aborted");(void)tj_take_error();verify(path,expected);
    require(truth(tj_compiler_ir_stream(name,empty,tj_int(0))),"begin invalid span");
    require(!truth(tj_compiler_ir_format_raw(phi,-1,6,roots[8],none)),"negative span accepted");
    (void)tj_take_error();verify(path,expected);
    /* Native scratch must also handle an arbitrary-width call beyond 2048 bytes. */
    char longval[4097];memset(longval,'x',4096);longval[4096]=0;
    roots[10]=tj_array(5,none,tj_string("void"),tj_string("large"),tj_string("ptr"),tj_string(longval));
    require(truth(tj_compiler_ir_stream(name,empty,tj_int(0))),"begin long call");
    require(truth(tj_compiler_ir_format_raw(roots[10],0,5,roots[6],none)),"long call");
    require(truth(tj_compiler_ir_stream(name,empty,tj_int(2))),"commit long call");
    char buf[4200];snprintf(buf,sizeof buf,"  call void @large(ptr %s)\n",longval);verify(path,buf);
    unlink(path);tj_gc_leave(&f);tj_runtime_shutdown();puts("R7 variable-width transactional SSA: PASS");return 0;
}
