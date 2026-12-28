/* Validate checked transactional direct rendering including long native scratch. */
#define TJ_COMPILER_VALUE_CACHE_BUILD 1
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *why){if(!ok){fprintf(stderr,"direct stream: %s\n",why);exit(1);}}
static int truth(V *v){return v&&v->tag==B&&v->x.b;}
int main(void){
    tj_compiler_parallel_enable();TJGCFrame frame;void *roots[8]={0};tj_gc_enter(&frame,roots,8);
    char path[]="/tmp/tj-r6-stream-unit.XXXXXX";int fd=mkstemp(path);require(fd>=0,"temp file");close(fd);
    V *name=roots[0]=tj_string(path),*empty=roots[1]=tj_array(0);
    V *fields=roots[2]=tj_array(2,tj_string("%1"),tj_string("i64"));
    V *pattern=roots[3]=tj_string("  $0 = $1 $v $$"),*replacement=roots[4]=tj_string("value");
    V *expected=roots[5]=tj_compiler_format_span_raw(fields,0,2,pattern,replacement);
    require(truth(tj_compiler_ir_stream(name,empty,tj_int(0))),"begin");
    require(truth(tj_compiler_ir_format(fields,tj_int(0),tj_int(2),pattern,replacement)),"format");
    char longtext[4097];memset(longtext,'x',4096);longtext[4096]=0;
    roots[6]=tj_string(longtext);roots[7]=tj_string("$v");
    require(truth(tj_compiler_ir_format(fields,tj_int(0),tj_int(2),roots[7],roots[6])),"long line");
    require(truth(tj_compiler_ir_stream(name,empty,tj_int(2))),"commit");
    FILE *f=fopen(path,"rb");require(f!=NULL,"read committed output");char line[4100];
    require(fgets(line,sizeof line,f)!=NULL,"first line");require(strlen(line)==expected->text_len+1&&!memcmp(line,expected->x.s,expected->text_len)&&line[expected->text_len]=='\n',"formatter mismatch");
    require(fgets(line,sizeof line,f)!=NULL&&strlen(line)==4097&&!memcmp(line,longtext,4096)&&line[4096]=='\n'&&fgetc(f)==EOF,"long line mismatch");fclose(f);
    require(truth(tj_compiler_ir_stream(name,empty,tj_int(0))),"begin failed transaction");
    require(!truth(tj_compiler_ir_format(fields,tj_int(0),tj_int(2),tj_string("$f"),replacement)),"invalid pattern accepted");
    require(tj_ir_stream_file==NULL&&tj_ir_stream_tmp==NULL,"failed transaction remains open");
    f=fopen(path,"rb");require(f!=NULL&&fgets(line,sizeof line,f)&&strlen(line)==expected->text_len+1&&!memcmp(line,expected->x.s,expected->text_len),"committed output overwritten");fclose(f);unlink(path);
    tj_gc_leave(&frame);tj_runtime_shutdown();puts("Transactional direct SSA formatter: PASS");return 0;
}
