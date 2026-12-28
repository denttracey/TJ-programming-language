/* Database handle tokens: stale handles and raw descriptors must be rejected.
   Run under ASan/UBSan, and under TSan for the close-versus-read race. */
#include "../runtime/tj_runtime.c"
#include <sys/wait.h>

static void require(int ok, const char *reason) {
    if (!ok) { fprintf(stderr, "DB handle unit: %s\n", reason); exit(1); }
}
static int threw(V *value) {
    int failed = tj_has_error();
    if (failed) tj_take_error();
    (void)value;
    return failed;
}
static V *open_db(const char *path, int create, int exclusive) {
    return tj_db_file_open(tj_string((char *)path), tj_bool(create), tj_bool(exclusive), tj_bool(0));
}

static V *race_handle;
static atomic_int reader_ready, reader_can_finish;
/* Uses the pin/unpin path directly: the thread is not a registered mutator, so it
   must not touch the managed heap. */
static void *reader_thread(void *arg) {
    (void)arg;
    unsigned char buf[16];
    size_t slot = 0;
    int fd = tj_db_acquire(race_handle, &slot);
    require(fd >= 0, "reader pins handle");
    atomic_store(&reader_ready, 1);
    while (!atomic_load(&reader_can_finish)) sched_yield();
    require(pread(fd, buf, sizeof buf, 0) >= 0, "reader uses its pinned descriptor");
    tj_db_release(slot);
    return NULL;
}

int main(void) {
    TJGCFrame frame; void *roots[8] = {0}; tj_gc_enter(&frame, roots, 8);
    char path[] = "/tmp/tj-db-handle-XXXXXX";
    int tmp = mkstemp(path); require(tmp >= 0, "mkstemp"); close(tmp);

    V *h1 = open_db(path, 0, 0); roots[0] = h1;
    require(h1->tag == I && h1->x.i > 0, "open returns a token");
    /* Tokens are not descriptor numbers. */
    require(h1->x.i > INT_MAX / 2 || h1->x.i >= (1LL << TJ_DB_SLOT_BITS), "token carries a generation");

    V *data = tj_bytes_copy((const unsigned char *)"0123456789abcdef", 16); roots[1] = data;
    require(!threw(tj_db_file_write(h1, tj_int(0), data)), "write");
    V *back = tj_db_file_read(h1, tj_int(4), tj_int(6)); roots[2] = back;
    require(!tj_has_error() && back->tag == Y && back->x.bytes.n == 6 &&
            !memcmp(back->x.bytes.p, "456789", 6), "read round trip");
    require(!threw(tj_db_file_sync(h1)), "sync");
    V *size = tj_db_file_size(h1);
    require(!tj_has_error() && size->x.i == 16, "size");
    require(!threw(tj_db_file_truncate(h1, tj_int(8))), "truncate");
    require(tj_db_file_size(h1)->x.i == 8, "truncated size");

    /* Guessed integers, including real descriptor numbers, are rejected. */
    for (long long guess = -1; guess < 64; guess++) {
        require(threw(tj_db_file_read(tj_int(guess), tj_int(0), tj_int(1))),
                "invalid small integer must fail");
    }
    int raw = open(path, O_RDWR);
    require(raw >= 0, "raw open");
    tj_db_file_read(tj_int(raw), tj_int(0), tj_int(1));
    require(tj_has_error(), "raw descriptor number must not work as a handle");
    tj_take_error();
    close(raw);

    /* Close invalidates the token; the slot is reused with a new generation. */
    require(!threw(tj_db_file_close(h1)), "close");
    tj_db_file_read(h1, tj_int(0), tj_int(1));
    require(tj_has_error(), "stale token read"); tj_take_error();
    tj_db_file_sync(h1); require(tj_has_error(), "stale token sync"); tj_take_error();
    tj_db_file_truncate(h1, tj_int(0)); require(tj_has_error(), "stale token truncate"); tj_take_error();
    tj_db_file_size(h1); require(tj_has_error(), "stale token size"); tj_take_error();
    tj_db_file_close(h1); require(tj_has_error(), "double close"); tj_take_error();

    char path2[] = "/tmp/tj-db-handle2-XXXXXX";
    tmp = mkstemp(path2); require(tmp >= 0, "mkstemp 2"); close(tmp);
    V *h2 = open_db(path2, 0, 0); roots[3] = h2;
    require(h2->tag == I && h2->x.i > 0 && h2->x.i != h1->x.i, "reused slot gets a new token");
    require((h2->x.i & (TJ_DB_SLOT_LIMIT - 1)) == (h1->x.i & (TJ_DB_SLOT_LIMIT - 1)),
            "closed slot is reused");
    V *stale_write = tj_db_file_write(h1, tj_int(0), data); (void)stale_write;
    require(tj_has_error(), "stale token must not write through the reused slot");
    tj_take_error();
    require(tj_db_file_size(h2)->x.i == 0, "new file untouched by stale token");

    /* WAL helpers reject stale and malformed tokens before touching memory. */
    V *salt = tj_bytes_copy((const unsigned char *)"12345678", 8); roots[4] = salt;
    tj_db_wal_reset(h1, tj_int(1), salt); require(tj_has_error(), "wal reset stale"); tj_take_error();
    tj_db_wal_backfill(h1, tj_int(1), tj_bool(1)); require(tj_has_error(), "wal backfill stale"); tj_take_error();
    tj_db_wal_read_mark(h1, tj_int(1), tj_int(1)); require(tj_has_error(), "wal mark stale"); tj_take_error();
    tj_db_wal_find_frame(h1, tj_int(1), tj_int(1)); require(tj_has_error(), "wal find stale"); tj_take_error();
    tj_db_wal_publish(h1, h2, tj_int(0), tj_int(1), tj_int(1)); require(tj_has_error(), "wal publish stale"); tj_take_error();
    tj_db_wal_lock(h1, tj_int(120)); require(tj_has_error(), "wal lock stale"); tj_take_error();
    tj_db_wal_lock(h2, tj_int(1)); require(tj_has_error(), "wal lock bad offset"); tj_take_error();
    tj_db_file_lock_shared(h1, tj_int(123), tj_int(1)); require(tj_has_error(), "shared lock stale"); tj_take_error();

    /* Deterministic deferred close: a pinned descriptor survives close until released. */
    {
        V *hp = open_db(path2, 0, 0); roots[5] = hp;
        size_t pin = 0; int pinned_fd = tj_db_acquire(hp, &pin);
        require(pinned_fd >= 0, "pin");
        require(!threw(tj_db_file_close(hp)), "close while pinned");
        require(fcntl(pinned_fd, F_GETFD) != -1, "descriptor must stay open while pinned");
        size_t again = 0; require(tj_db_acquire(hp, &again) < 0, "closed token cannot be pinned again");
        tj_db_release(pin);
        require(fcntl(pinned_fd, F_GETFD) == -1 && errno == EBADF, "descriptor closes with the last user");
    }

    /* Concurrent close while another thread is mid-operation. */
    for (int round = 0; round < 200; round++) {
        V *h = open_db(path2, 0, 0); roots[5] = h;
        race_handle = h;
        atomic_store(&reader_ready, 0);
        atomic_store(&reader_can_finish, 0);
        pthread_t t; require(pthread_create(&t, NULL, reader_thread, NULL) == 0, "thread");
        while (!atomic_load(&reader_ready)) sched_yield();
        require(!threw(tj_db_file_close(h)), "close while reader holds a pin");
        atomic_store(&reader_can_finish, 1);
        require(pthread_join(t, NULL) == 0, "join reader");
        tj_db_file_read(h, tj_int(0), tj_int(1)); require(tj_has_error(), "read after raced close");
        tj_take_error();
    }

    /* Grow the table across several allocations and retain all live tokens. */
    enum { MANY = 40 };
    void *many[MANY] = {0};
    TJGCFrame many_frame;
    tj_gc_enter(&many_frame, many, MANY);
    for (int i = 0; i < MANY; i++) {
        V *handle = open_db(path2, 0, 0);
        many[i] = handle;
        require(handle->x.i > 0, "many open");
    }
    for (int i = 0; i < MANY; i++) require(!threw(tj_db_file_close(many[i])), "many close");
    tj_gc_leave(&many_frame);

    /* R45 paths use the same registry as the primary open and close operations. */
    V *read_only = tj_db_file_open_read(tj_string(path), tj_bool(0)); roots[6] = read_only;
    require(!tj_has_error() && read_only->x.i > 0, "read-only open returns a token");
    require(!threw(tj_db_file_read(read_only, tj_int(0), tj_int(8))), "read-only token read");
    require(threw(tj_db_file_write(read_only, tj_int(0), data)), "read-only token rejects writes");
    require(!threw(tj_db_file_close(read_only)), "close read-only token");
    require(threw(tj_db_file_size(read_only)), "stale read-only token rejected");
    require(threw(tj_db_file_unlink(h2, tj_string(path))), "sidecar identity mismatch rejected");
    require(!threw(tj_db_file_unlink(h2, tj_string(path2))), "live sidecar token unlinks the right file");

    require(!threw(tj_db_file_close(h2)), "close second");
    tj_db_sync_parent(tj_string(path2)); require(!tj_has_error(), "sync parent");
    tj_db_sync_parent(tj_string("relative-name-with-no-slash"));
    require(!tj_has_error(), "a relative name syncs the current directory");
    tj_db_sync_parent(tj_string("/tj-no-such-directory/file.db"));
    require(tj_has_error(), "missing parent directory is reported"); tj_take_error();
    unlink(path); unlink(path2);
    tj_gc_leave(&frame);
    puts("Database handle tokens: PASS");
    return 0;
}
