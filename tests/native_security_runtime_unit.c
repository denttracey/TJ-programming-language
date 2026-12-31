/* Focused native security regressions. Run in a private temporary directory. */
#include "../runtime/tj_runtime.c"
static void require(int ok, const char *message) {
    if (!ok) { fprintf(stderr, "security: %s\n", message); exit(1); }
}
static void take_error(void) { require(tj_has_error(), "expected exception"); (void)tj_take_error(); }
static void take_error_message(const char *message) {
    require(tj_has_error(), "expected exception");
    V *error = tj_take_error();
    require(error && error->tag == TJ_ERROR_VALUE, "expected typed error");
    V *text = tj_error_message(error);
    require(text->text_len == strlen(message) && !memcmp(text->x.s, message, text->text_len), message);
}
/* The listener is nonblocking. A successful connect does not guarantee
 * the accept queue has been populated at the instant of the next call.
 * Keep readiness failures distinct from descriptor flag failures. */
static int64_t test_monotonic_ms(void) {
    struct timespec now;
    require(clock_gettime(CLOCK_MONOTONIC, &now) == 0, "monotonic clock");
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}
static int accept_with_deadline(V *listener) {
    int64_t deadline = test_monotonic_ms() + 5000;
    for (;;) {
        int fd = (int)tj_tcp_accept_ready(listener)->x.i;
        if (fd >= 0) return fd;
        require(fd == -2, "accept failed (not would-block)");
        int64_t remaining = deadline - test_monotonic_ms();
        require(remaining > 0, "accept readiness timed out");
        struct pollfd pfd = {.fd = (int)listener->x.i, .events = POLLIN};
        int rc = poll(&pfd, 1, (int)remaining);
        if (rc < 0 && errno == EINTR) continue;
        require(rc > 0, "accept readiness poll failed or timed out");
        require(!(pfd.revents & (POLLERR | POLLHUP | POLLNVAL)), "listener poll error");
    }
}
static void require_cloexec(int fd, const char *message) {
    require(fd >= 0, "invalid socket descriptor");
    int flags = fcntl(fd, F_GETFD);
    require(flags >= 0, "socket F_GETFD failed");
    require((flags & FD_CLOEXEC) != 0, message);
}

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "--child")) {
        int explicit_env = !strcmp(argv[2], "explicit");
        if (getenv("TJ_TLS_LIBRARY") || getenv("TJ_TEST_PARENT_SECRET")) return 10;
        if (explicit_env ? (!getenv("TJ_TEST_EXPLICIT") || strcmp(getenv("TJ_TEST_EXPLICIT"),"yes")) : getenv("TJ_TEST_EXPLICIT") != NULL) return 11;
        if (fcntl(77, F_GETFD) != -1 || errno != EBADF) return 12;
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "--tls-relative")) {
        setenv("TJ_TLS_LIBRARY", "not-absolute/libssl.3", 1);
        if (!tj_privileged_process()) require(!tj_truth(tj_tls_available()), "relative TLS provider accepted");
        puts("TLS override policy: PASS"); return 0;
    }
    TJGCFrame frame; void *roots[16] = {0}; tj_gc_enter(&frame,roots,16);
    roots[0]=tj_string_n("a\0b",3); roots[1]=tj_string_n("a\0c",3);
    require(!tj_truth(tj_secure_equals(roots[0],roots[1])),"embedded NUL mismatch");
    require(tj_truth(tj_secure_equals(roots[0],roots[0])),"exact secret rejected");
    require(!tj_truth(tj_secure_equals(roots[0],tj_string("a"))),"different length accepted");
    (void)tj_secure_equals(roots[0],tj_int(1)); take_error();
    roots[2]=tj_secure_random(tj_int(32)); roots[3]=tj_secure_random(tj_int(32));
    V *first=roots[2], *second=roots[3];
    require(first->tag==Y && first->x.bytes.n==32 && second->x.bytes.n==32 && memcmp(first->x.bytes.p,second->x.bytes.p,32),"secure random failure");
    (void)tj_secure_random(tj_int(0)); take_error();
    puts("secret comparison and secure randomness: PASS");
    roots[4]=tj_string("αβ😀z"); V *text=roots[4];
    require(tj_text_count(text)==4 && tj_text_offset(text,1)==2 && tj_text_offset(text,2)==4 && tj_text_offset(text,3)==8 && tj_text_offset(text,1)==2,"UTF-8 cursor");
    roots[5]=tj_substr(text,tj_int(1),tj_int(2)); V *slice=roots[5];
    require(slice->text_len==6 && !memcmp(slice->x.s,"β😀",6),"substring cursor");
    require(tj_binary_opcode(TJ_OP_ADD,tj_int(19),tj_int(23))->x.i==42,"numeric opcode");
    require(tj_truth(tj_binary_opcode(TJ_OP_EQ,roots[0],roots[0])),"equality opcode");
    require(tj_binary("-",tj_int(42),tj_int(3))->x.i==39,"legacy operator ABI");
    puts("Unicode cursor and operator ABI: PASS");
    char path[PATH_MAX]; require(realpath(argv[0],path)!=NULL,"executable path");
    setenv("TJ_TEST_PARENT_SECRET","secret",1); setenv("TJ_TLS_LIBRARY","relative/unsafe",1);
    int fd=open("/dev/null",O_RDONLY); require(fd>=0,"test fd"); require(dup2(fd,77)==77,"duplicate fd"); if(fd!=77) close(fd);
    require(fcntl(77,F_SETFD,0)==0,"clear close-on-exec");
    roots[6]=tj_string(path); roots[7]=tj_array(0); tj_push(roots[7],tj_string("--child")); tj_push(roots[7],tj_string("default"));
    require(tj_run_process(roots[6],roots[7])->x.i==0 && !tj_has_error(),"default process environment / descriptor isolation");
    roots[8]=tj_array(0); tj_push(roots[8],tj_string("TJ_TEST_EXPLICIT=yes"));
    tj_setindex(roots[7],tj_int(1),tj_string("explicit"));
    require(tj_run_process_env(roots[6],roots[7],roots[8])->x.i==0 && !tj_has_error(),"explicit environment");
    tj_push(roots[8],tj_string("TJ_TEST_EXPLICIT=no")); (void)tj_run_process_env(roots[6],roots[7],roots[8]);
    take_error_message("invalid process arguments or environment");
    const char *nul_message = "embedded NUL in external text argument";
    roots[13] = tj_string_n("/bin/true\0ignored", sizeof("/bin/true\0ignored") - 1);
    (void)tj_run_process(roots[13], roots[7]);
    take_error_message(nul_message);
    roots[14] = tj_array(0);
    tj_push(roots[14], tj_string("--child"));
    tj_push(roots[14], tj_string_n("default\0ignored", sizeof("default\0ignored") - 1));
    (void)tj_run_process(roots[6], roots[14]);
    take_error_message(nul_message);
    roots[15] = tj_array(0);
    tj_push(roots[15], tj_string("TJ_TEST_EXPLICIT=yes"));
    tj_push(roots[15], tj_string_n("OTHER=value\0ignored", sizeof("OTHER=value\0ignored") - 1));
    (void)tj_run_process_env(roots[6], roots[7], roots[15]);
    take_error_message(nul_message);
    tj_setindex(roots[15], tj_int(1), tj_string_n("OTHER\0ignored=value", sizeof("OTHER\0ignored=value") - 1));
    (void)tj_run_process_env(roots[6], roots[7], roots[15]);
    take_error_message(nul_message);
    tj_setindex(roots[15], tj_int(1), tj_string("not-an-assignment"));
    (void)tj_run_process_env(roots[6], roots[7], roots[15]);
    take_error_message("invalid process arguments or environment");
    (void)tj_run_process(tj_string(""), roots[7]);
    take_error_message("invalid runProcess arguments");
    roots[13] = roots[14] = roots[15] = NULL;
    puts("process embedded NUL diagnostics: PASS");
    close(77); unsetenv("TJ_TLS_LIBRARY");
    roots[9]=tj_tcp_listen_local(tj_int(0),tj_int(4)); int listener=((V*)roots[9])->x.i;
    require_cloexec(listener, "listener close-on-exec");
    require(tj_tcp_accept_ready(roots[9])->x.i == -2, "empty accept queue must return would-block");
    int port=tj_tcp_local_port(roots[9])->x.i;
    int connection=tj_socket_cloexec(AF_INET,SOCK_STREAM,0); require_cloexec(connection, "client close-on-exec");
    struct sockaddr_in address={0}; address.sin_family=AF_INET; address.sin_addr.s_addr=htonl(INADDR_LOOPBACK); address.sin_port=htons(port);
    require(connect(connection,(struct sockaddr*)&address,sizeof address)==0,"loopback connection");
    int accepted=accept_with_deadline(roots[9]); require_cloexec(accepted, "accepted close-on-exec");
    close(accepted); close(connection); close(listener);
    puts("child environment and descriptor isolation: PASS");
    char directory[]="/tmp/tj-security-unit.XXXXXX"; require(mkdtemp(directory)!=NULL,"private test directory");
    char original[PATH_MAX], link[PATH_MAX], large[PATH_MAX];
    snprintf(original,sizeof original,"%s/original",directory); snprintf(link,sizeof link,"%s/link",directory); snprintf(large,sizeof large,"%s/large",directory);
    roots[10]=tj_string(original); roots[11]=tj_string(link); roots[12]=tj_string(large);
    require(tj_truth(tj_write_file(roots[10],roots[0])),"write original");
    struct stat st; require(stat(original,&st)==0 && !(st.st_mode&077),"new file is not private");
    require(symlink(original,link)==0,"test symlink");
    (void)tj_write_file(roots[11],tj_string("bad")); take_error();
    require(!tj_truth(tj_write_bytes(roots[11],roots[2])),"binary symlink write");
    require(!tj_truth(tj_write_file_bytes_at(roots[11],tj_int(0),roots[2],tj_int(32))),"range symlink write");
    roots[13]=tj_read_file(roots[10]); require(tj_truth(tj_secure_equals(roots[0],roots[13])),"file changed or NUL truncated");
    fd=open(large,O_CREAT|O_EXCL|O_WRONLY,0600); require(fd>=0 && ftruncate(fd,(off_t)TJ_WHOLE_FILE_LIMIT+1)==0,"sparse oversized file"); close(fd);
    (void)tj_read_file(roots[12]); take_error(); (void)tj_read_bytes(roots[12]); take_error();
    unlink(large); unlink(link); unlink(original); rmdir(directory);
    puts("regular-file writes, symlink rejection, bounded reads: PASS");
    if (tj_truth(tj_tls_available())) {
        roots[14]=tj_string("localhost"); roots[15]=tj_string("");
        TJSSLCTX *ctx=tj_tls_new_context(0,0,roots[14],roots[15],roots[15],roots[15]); require(ctx!=NULL,"TLS context");
        require(tj_tls.SSL_CTX_ctrl(ctx,130,0,NULL)==0x0303,"TLS floor");
        require(tj_tls.SSL_CTX_set_options(ctx,0)&(UINT64_C(1)<<17),"TLS compression flag");
        tj_tls.SSL_CTX_free(ctx); puts("TLS 1.2 minimum and no compression: PASS");
    } else puts("TLS context: SKIP (provider unavailable)");
    tj_gc_leave(&frame); puts("native security runtime: PASS"); return 0;
}
