/* Run under the ordinary runtime and ASan/UBSan. */
#include "../runtime/tj_runtime.c"
static void require(int ok, const char *reason) {
    if (!ok) { fprintf(stderr, "R11 audit: %s\n", reason); exit(1); }
}
int main(void) {
    TJGCFrame frame; void *roots[6] = {0}; tj_gc_enter(&frame, roots, 6);
    require(tj_grow_cap(16, 17, sizeof(V *)) == 32, "capacity doubling");
    require(tj_grow_cap(16, SIZE_MAX, sizeof(V *)) == 0, "capacity overflow");
    require(tj_grow_cap(SIZE_MAX / 2 + 1, SIZE_MAX, 1) == SIZE_MAX, "capacity exact near limit");
    V *a = tj_array(0); roots[0] = a;
    V *b = tj_array(0); roots[1] = b;
    tj_push(a, b); tj_push(b, a);
    size_t original_length = a->text_len;
    require(tj_truth(tj_compiler_seal_graph(a)), "seal graph");
    require(tj_compiler_sealed(a) && tj_compiler_sealed(b), "cyclic seal flags");
    require(a->text_len == original_length, "seal must not change text length");
    tj_push(b, tj_int(1)); require(tj_has_error(), "sealed mutation accepted"); tj_take_error();
    require(tj_truth(tj_module_global_init(tj_int(47), tj_int(83))), "module growth");
    require(tj_module_global_read(tj_int(47))->x.i == 83, "module growth value");
    char path[] = "/tmp/tj-r11-fifo-XXXXXX";
    int fd=mkstemp(path); require(fd>=0,"mkstemp"); close(fd); unlink(path);
    require(mkfifo(path,0600)==0,"mkfifo"); errno=E2BIG;
    FILE *f=tj_regular_writer(path,0); int saved=errno; unlink(path);
    require(f==NULL && saved==EINVAL,"non-regular writer stale errno");
    V *err=tj_https_get_hex(tj_string("file:///tmp/not-allowed")); roots[2]=err;
    require(err->tag==S && !strcmp(err->x.s,"0|756e737570706f7274656420485454502055524c"),"uniform URL error");
    V *raw_error = tj_https_get_raw(tj_string("file:///tmp/not-allowed"), tj_string(""));
    require(raw_error->tag==N && tj_has_error(),"raw URL error uses exception");
    V *error = tj_take_error();
    require(error->tag == TJ_ERROR_VALUE, "raw URL error is typed");
    V *message = tj_error_message(error);
    require(!strcmp(message->x.s, "unsupported HTTP URL"), "raw URL error message");
    setenv("TJ_HTTP_USER_AGENT","R11-test",1);
    require(!strcmp(tj_http_user_agent(),"R11-test"),"custom agent"); unsetenv("TJ_HTTP_USER_AGENT");
    require(!strcmp(tj_http_user_agent(),"TJ-HTTP/1.0"),"default agent");
    V *map = tj_map(0); roots[3] = map;
    for (int i=0; i<2048; i++) {
        tj_setindex(map, tj_int(i), tj_int(i*3));
        require(!tj_has_error(), "map resize insertion");
        if ((i & 63)==0) tj_gc_poll();
    }
    for (int i=0; i<2048; i++)
        require(tj_map_get(map,tj_int(i),tj_null())->x.i==i*3,"map resize preserves entries");
    require(!map_rehash(&map->x.m, -1), "invalid map capacity rejected");
    require(tj_tohex((const unsigned char *)"x", SIZE_MAX)==NULL,"hex length overflow");
    tj_curl_buf invalid={0}; invalid.len=SIZE_MAX;
    require(tj_net_http_write("x",1,1,&invalid)==0 && invalid.failed,"HTTP buffer overflow");
    V *words = tj_bytearray(tj_int(4096)); roots[4] = words;
    require(words->tag == Z, "packed buffer allocation");
    require(tj_truth(tj_compiler_packed_set_raw(words, 0, 73)), "packed append");
    V *sealed = tj_compiler_packed_seal(words); roots[5] = sealed;
    require(tj_truth(tj_compiler_packed_retire(words, tj_int(0))), "packed retirement");
    require(words->x.bytes.p == NULL && words->x.bytes.cap == 0 && words->x.bytes.n == 0, "retired backing detached");
    tj_gc_poll();
    require(tj_compiler_packed_get_raw_i64(sealed, 0) == 73, "frozen copy after retirement");
    require(tj_truth(tj_compiler_packed_push_raw(words, 91)), "packed regrowth");
    require(tj_compiler_packed_get_raw_i64(words, 0) == 91, "regrown buffer content");
    size_t cap = words->x.bytes.cap;
    require(tj_truth(tj_compiler_packed_retire(words, tj_int(4096))), "small buffer retirement");
    require(words->x.bytes.cap == cap && words->x.bytes.n == 0, "small capacity reused");
    tj_compiler_packed_retire(sealed, tj_int(0));
    require(tj_has_error(), "immutable buffer retirement rejected"); tj_take_error();
    tj_gc_leave(&frame); puts("R11 native audit: PASS"); return 0;
}
