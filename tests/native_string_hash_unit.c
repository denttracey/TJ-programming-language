/* Immutable string hash cache: preserve historical hashes and equality. */
#include "../runtime/tj_runtime.c"
static void check(int ok, const char *why) { if (!ok) { fprintf(stderr,"hash: %s\n",why); exit(1); } }
static uint64_t expected(const char *s,size_t n) {
    uint64_t h=(UINT64_C(1469598103934665603)^S)*UINT64_C(1099511628211);
    for(size_t i=0;i<n;i++) h=(h^(unsigned char)s[i])*UINT64_C(1099511628211);
    return h;
}
int main(int argc,char **argv) {
    if(argc>1 && !strcmp(argv[1],"parallel")) tj_parallel_enable();
    TJGCFrame frame; void *roots[6]={0}; tj_gc_enter(&frame,roots,6);
    roots[0]=tj_string_n("a\0b",3); roots[1]=tj_string_n("a\0b",3); roots[2]=tj_string_n("a\0c",3);
    roots[3]=tj_string("αβ😀z"); roots[4]=tj_map(2,roots[0],tj_int(42),roots[2],tj_int(19));
    for(int i=0;i<6;i++) {
        tj_heap_publish(); tj_collect_heap();
        for(int k=0;k<4;k++) { V *v=roots[k]; uint64_t h=expected(v->x.s,v->text_len); check(map_hash(v)==h && map_hash(v)==h,"hash changed"); check(atomic_load(&v->x.text.hash)==h,"cache miss"); }
        check(tj_map_get(roots[4],roots[1],tj_int(-1))->x.i==42,"embedded NUL lookup");
        check(tj_map_get(roots[4],roots[2],tj_int(-1))->x.i==19,"distinct key lookup");
        check(tj_text_offset(roots[3],3)==8,"cursor overlap");
    }
    tj_gc_leave(&frame); puts("immutable string hash cache: PASS"); return 0;
}
