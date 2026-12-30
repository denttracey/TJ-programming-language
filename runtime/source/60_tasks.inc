/* Native tasks: one statically checked argument, int result. Each
 * callback is generated TJ code, registered with the mutator coordinator.
 * ABI codes: 0 boxed -> boxed (stage-0 typed lowering disabled), 1 i64 -> i64,
 * 2 ptr -> i64, 3 double -> i64, 4 i1 -> i64. Task IDs are one-use handles. */
/* Keep TLS-dependent setup and teardown out of the C frame that spans
 * a generated callback: taskYield may resume that frame on another worker. */
__attribute__((noinline)) static void tj_task_start(TJTask *task, TJMutator *m, TJGCFrame *frame,
                                                    void **roots) {
    tj_current_task = task;
    if (!tj_parallel_mode)
        tj_mutator_acquire();
    tj_mutator_register(m, 1);
    tj_gc_enter(frame, roots, 2);
}
__attribute__((noinline)) static void tj_task_finish(TJTask *task, TJMutator *m, TJGCFrame *frame,
                                                     void **roots, V *result, long long number) {
    if (task->abi != 0)
        result = tj_int(number);
    roots[1] = result;
    if (tj_parallel_mode) {
        tj_rt_lock();
        tj_sync_worker_exit(m);
    }
    if (tj_pending_error) {
        task->error = tj_take_error();
        tj_publish_value(task->error);
    } else if (!result || result->tag != I)
        task->error = tj_string("task did not return int");
    else
        task->result = result;
    task->arg = NULL;
    task->done = 1;
    tj_tasks_running--;
    if (tj_parallel_mode) {
        pthread_cond_broadcast(&tj_task_completed);
        tj_fiber_wake();
        tj_rt_unlock();
    }
    tj_gc_leave(frame);
    tj_mutator_unregister(m);
    if (!tj_parallel_mode)
        tj_mutator_release();
    tj_current_task = NULL;
    return;
}
__attribute__((noinline)) static void *tj_task_worker(void *raw) {
    TJTask *task = raw;
    TJMutator m;
    TJGCFrame frame;
    void *roots[2] = {NULL, NULL};
    tj_task_start(task, &m, &frame, roots);
    /* Spawn publishes the immutable callback/argument before pthread_create. */
    V *arg = task->arg;
    roots[0] = arg;
    V *result = NULL;
    long long number = 0;
    switch (task->abi) {
    case 0: {
        V *(*fn)(V *) = NULL;
        memcpy(&fn, &task->fn, sizeof fn);
        result = fn(arg);
        break;
    }
    case 1: {
        long long (*fn)(long long) = NULL;
        memcpy(&fn, &task->fn, sizeof fn);
        number = fn(tj_unbox_int(arg));
        break;
    }
    case 2: {
        long long (*fn)(V *) = NULL;
        memcpy(&fn, &task->fn, sizeof fn);
        number = fn(arg);
        break;
    }
    case 3: {
        long long (*fn)(double) = NULL;
        memcpy(&fn, &task->fn, sizeof fn);
        number = fn(tj_unbox_float(arg));
        break;
    }
    case 4: {
        long long (*fn)(_Bool) = NULL;
        memcpy(&fn, &task->fn, sizeof fn);
        number = fn(tj_unbox_bool(arg));
        break;
    }
    default:
        abort();
    }
    tj_task_finish(task, &m, &frame, roots, result, number);
    return NULL;
}
/* Native stackful tasks. Each suspended stack has its own registered
 * mutator and shadow frames. Workers only switch at explicit yield/wait
 * boundaries with no runtime/object locks held. Runnable new tasks may be
 * stolen. Opt-in migration is restricted to explicit taskYield boundaries;
 * suspended synchronization/IO/FFI calls remain pinned. */
#if TJ_FIBER_SUPPORTED
/* SysV x86-64 and AAPCS64 save exactly the ABI callee-saved state, plus
 * floating-point control. Stack memory is guarded on both ends. */
typedef struct {
    uint64_t words[24];
} TJContext;
#if defined(__x86_64__)
__attribute__((naked, noinline, no_sanitize_address, no_sanitize_thread)) static void
tj_context_switch(TJContext *from TJ_MAYBE_UNUSED, TJContext *to TJ_MAYBE_UNUSED) {
    __asm__ volatile("movq %rsp,0(%rdi)\n\t"
                     "movq %rbx,8(%rdi)\n\t"
                     "movq %rbp,16(%rdi)\n\t"
                     "movq %r12,24(%rdi)\n\t"
                     "movq %r13,32(%rdi)\n\t"
                     "movq %r14,40(%rdi)\n\t"
                     "movq %r15,48(%rdi)\n\t"
                     "stmxcsr 56(%rdi)\n\t"
                     "fnstcw 60(%rdi)\n\t"
                     "movq 0(%rsi),%rsp\n\t"
                     "movq 8(%rsi),%rbx\n\t"
                     "movq 16(%rsi),%rbp\n\t"
                     "movq 24(%rsi),%r12\n\t"
                     "movq 32(%rsi),%r13\n\t"
                     "movq 40(%rsi),%r14\n\t"
                     "movq 48(%rsi),%r15\n\t"
                     "ldmxcsr 56(%rsi)\n\t"
                     "fldcw 60(%rsi)\n\t"
                     "retq\n\t");
}
#elif defined(__aarch64__)
__attribute__((naked, noinline, no_sanitize_address, no_sanitize_thread)) static void
tj_context_switch(TJContext *from TJ_MAYBE_UNUSED, TJContext *to TJ_MAYBE_UNUSED) {
    __asm__ volatile("stp x19,x20,[x0,#0]\n\t"
                     "stp x21,x22,[x0,#16]\n\t"
                     "stp x23,x24,[x0,#32]\n\t"
                     "stp x25,x26,[x0,#48]\n\t"
                     "stp x27,x28,[x0,#64]\n\t"
                     "stp x29,x30,[x0,#80]\n\t"
                     "mov x2,sp\n\t"
                     "str x2,[x0,#96]\n\t"
                     "stp d8,d9,[x0,#104]\n\t"
                     "stp d10,d11,[x0,#120]\n\t"
                     "stp d12,d13,[x0,#136]\n\t"
                     "stp d14,d15,[x0,#152]\n\t"
                     "mrs x2,fpcr\n\t"
                     "str x2,[x0,#168]\n\t"
                     "mrs x2,fpsr\n\t"
                     "str x2,[x0,#176]\n\t"
                     "ldp x19,x20,[x1,#0]\n\t"
                     "ldp x21,x22,[x1,#16]\n\t"
                     "ldp x23,x24,[x1,#32]\n\t"
                     "ldp x25,x26,[x1,#48]\n\t"
                     "ldp x27,x28,[x1,#64]\n\t"
                     "ldp x29,x30,[x1,#80]\n\t"
                     "ldr x2,[x1,#96]\n\t"
                     "mov sp,x2\n\t"
                     "ldp d8,d9,[x1,#104]\n\t"
                     "ldp d10,d11,[x1,#120]\n\t"
                     "ldp d12,d13,[x1,#136]\n\t"
                     "ldp d14,d15,[x1,#152]\n\t"
                     "ldr x2,[x1,#168]\n\t"
                     "msr fpcr,x2\n\t"
                     "ldr x2,[x1,#176]\n\t"
                     "msr fpsr,x2\n\t"
                     "ret\n\t");
}
#endif
enum { TJ_FIBER_NEW, TJ_FIBER_READY, TJ_FIBER_WAIT, TJ_FIBER_IO, TJ_FIBER_BLOCKING, TJ_FIBER_DONE };
struct TJFiber {
    TJContext context;
    TJTask *task;
    TJMutator *mutator;
    TJFiber *next;
    void *mapping;
    size_t mapping_size;
    unsigned shard;
    int saved_errno, state, fd, io_result, io_errno, last_worker;
    struct pollfd *pollfds;
    nfds_t poll_count;
    TJBlockingJob *blocking_job;
    uint64_t epoch, deadline;
    V *error;
    void *stack_bottom;
    size_t stack_size;
#if TJ_ASAN
    void *asan_fake_stack;
#endif
#if TJ_TSAN
    void *tsan_context;
#endif
};
static _Thread_local TJContext tj_scheduler_context;
#if TJ_ASAN
static _Thread_local void *tj_scheduler_fake_stack;
static _Thread_local const void *tj_scheduler_stack_bottom;
static _Thread_local size_t tj_scheduler_stack_size;
#endif
#if TJ_TSAN
static _Thread_local void *tj_scheduler_tsan;
#endif
#if TJ_ASAN
__attribute__((noinline, no_sanitize_address, no_sanitize_thread)) static void
tj_asan_finish_resumed(TJFiber *fiber) {
    const void *bottom = NULL;
    size_t size = 0;
    __sanitizer_finish_switch_fiber(fiber->asan_fake_stack, &bottom, &size);
    tj_scheduler_stack_bottom = bottom;
    tj_scheduler_stack_size = size;
}
#endif
/* The bridge itself must not instrument accesses between start/switch/finish.
 * All ordinary runtime operations on either stack remain instrumented. */
__attribute__((noinline, no_sanitize_address, no_sanitize_thread)) static void
tj_switch_to_scheduler(TJFiber *fiber, int done TJ_MAYBE_UNUSED) {
#if TJ_ASAN
    __sanitizer_start_switch_fiber(done ? NULL : &fiber->asan_fake_stack, tj_scheduler_stack_bottom,
                                   tj_scheduler_stack_size);
#endif
#if TJ_TSAN
    /* Queue publication synchronizes a migrated fiber with its next worker. */
    __tsan_switch_to_fiber(tj_scheduler_tsan, 0);
#endif
    tj_context_switch(&fiber->context, &tj_scheduler_context);
#if TJ_ASAN
    tj_asan_finish_resumed(fiber);
#endif
}
__attribute__((noinline, no_sanitize_address, no_sanitize_thread)) static void
tj_switch_to_fiber(TJFiber *fiber) {
#if TJ_ASAN
    __sanitizer_start_switch_fiber(&tj_scheduler_fake_stack, fiber->stack_bottom,
                                   fiber->stack_size);
#endif
#if TJ_TSAN
    tj_scheduler_tsan = __tsan_get_current_fiber();
    __tsan_switch_to_fiber(fiber->tsan_context, 0);
#endif
    tj_context_switch(&tj_scheduler_context, &fiber->context);
#if TJ_ASAN
    __sanitizer_finish_switch_fiber(tj_scheduler_fake_stack, NULL, NULL);
#endif
}
static _Atomic size_t tj_fiber_live, tj_fiber_peak, tj_fiber_switches, tj_fiber_migrations;
static void tj_fiber_entry(void) __attribute__((noreturn, no_sanitize_address, no_sanitize_thread));
static void tj_fiber_entry(void) {
    TJFiber *fiber = tj_running_fiber;
#if TJ_ASAN
    __sanitizer_finish_switch_fiber(NULL, &tj_scheduler_stack_bottom, &tj_scheduler_stack_size);
#endif
    tj_task_worker(fiber->task);
    fiber->state = TJ_FIBER_DONE;
    tj_switch_to_scheduler(fiber, 1);
    abort();
}
static TJFiber *tj_fiber_new(TJTask *task) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0)
        return NULL;
    size_t size = tj_gc_env_size("TJ_FIBER_STACK_BYTES", 512u * 1024u);
    if (size < 65536 || size > 16u * 1024u * 1024u)
        return NULL;
    size = (size + (size_t)page - 1) / (size_t)page * (size_t)page;
    size_t total = size + 2 * (size_t)page;
    void *mapping = mmap(NULL, total, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mapping == MAP_FAILED)
        return NULL;
    if (mprotect((char *)mapping + page, size, PROT_READ | PROT_WRITE)) {
        munmap(mapping, total);
        return NULL;
    }
    TJFiber *fiber = tj_libc_malloc(sizeof(*fiber));
    if (!fiber) {
        munmap(mapping, total);
        return NULL;
    }
    memset(fiber, 0, sizeof(*fiber));
    fiber->mapping = mapping;
    fiber->mapping_size = total;
    fiber->task = task;
    fiber->state = TJ_FIBER_NEW;
    fiber->last_worker = -1;
    fiber->stack_bottom = (char *)mapping + page;
    fiber->stack_size = size;
#if TJ_TSAN
    fiber->tsan_context = __tsan_create_fiber(0);
#endif
    uintptr_t top = (uintptr_t)mapping + (size_t)page + size;
    top &= ~(uintptr_t)15;
#if defined(__x86_64__)
    uintptr_t *stack = (uintptr_t *)top;
    stack[-1] = 0;
    stack[-2] = (uintptr_t)tj_fiber_entry;
    fiber->context.words[0] = (uintptr_t)&stack[-2];
    uint32_t mxcsr;
    uint16_t control;
    __asm__ volatile("stmxcsr %0" : "=m"(mxcsr));
    __asm__ volatile("fnstcw %0" : "=m"(control));
    memcpy((char *)&fiber->context + 56, &mxcsr, sizeof mxcsr);
    memcpy((char *)&fiber->context + 60, &control, sizeof control);
#else
    fiber->context.words[11] = (uintptr_t)tj_fiber_entry;
    fiber->context.words[12] = top;
    __asm__ volatile("mrs %0,fpcr" : "=r"(fiber->context.words[21]));
    __asm__ volatile("mrs %0,fpsr" : "=r"(fiber->context.words[22]));
#endif
    size_t n = atomic_fetch_add(&tj_fiber_live, 1) + 1, peak = atomic_load(&tj_fiber_peak);
    while (n > peak && !atomic_compare_exchange_weak(&tj_fiber_peak, &peak, n)) {
    }
    if (tj_parallel_trace_enabled && n > peak)
        fprintf(stderr, "TJ lightweight tasks live=%zu\n", n);
    return fiber;
}
static void tj_fiber_delete(TJFiber *fiber) {
#if TJ_TSAN
    __tsan_destroy_fiber(fiber->tsan_context);
#endif
    munmap(fiber->mapping, fiber->mapping_size);
    tj_libc_free(fiber);
    atomic_fetch_sub(&tj_fiber_live, 1);
}
__attribute__((noinline)) static void tj_fiber_prepare_suspend(TJFiber *fiber, int state) {
    fiber->mutator = tj_current_mutator;
    fiber->shard = tj_heap_shard;
    fiber->error = tj_pending_error;
    fiber->saved_errno = errno;
    fiber->state = state;
    if (tj_compiler_function_slab())
        tj_slab_retire(); /* Do not mix scratch epochs across fibers. */
    tj_world_park();      /* Flushes unpublished heap registrations. */
    tj_current_mutator = NULL;
    tj_current_task = NULL;
    tj_pending_error = NULL;
    tj_owner_id = 0;
    if (tj_parallel_trace_enabled && atomic_fetch_add(&tj_fiber_switches, 1) == 0)
        fprintf(stderr, "TJ lightweight task suspension active\n");
}
__attribute__((noinline)) static void tj_fiber_resume_after_switch(TJFiber *fiber) {
    tj_world_resume();
    errno = fiber->saved_errno;
}
__attribute__((noinline)) static void tj_fiber_switch_out(int state) {
    TJFiber *fiber = tj_running_fiber;
    tj_fiber_prepare_suspend(fiber, state);
    tj_switch_to_scheduler(fiber, 0);
    tj_fiber_resume_after_switch(fiber);
}
__attribute__((noinline)) static void tj_fiber_suspend_locked(int ready) {
    TJFiber *fiber = tj_running_fiber;
    fiber->epoch = atomic_load(&tj_fiber_epoch);
    tj_rt_unlock();
    tj_fiber_switch_out(ready ? TJ_FIBER_READY : TJ_FIBER_WAIT);
    tj_rt_lock();
}
static int tj_fiber_poll(int fd, int timeout) {
    int ready = tj_poll_readable_fd(fd, 0);
    if (ready || !timeout)
        return ready;
    TJFiber *fiber = tj_running_fiber;
    fiber->pollfds = NULL;
    fiber->fd = fd;
    fiber->deadline = tj_slice_clock() + (uint64_t)timeout * 1000000;
    tj_fiber_switch_out(TJ_FIBER_IO);
    return fiber->io_result;
}
/* pollfds points into a pinned suspended stack, never into managed storage. */
static int tj_fiber_poll_many(struct pollfd *fds, nfds_t n, int timeout) {
    int ready = tj_poll_many_entries(fds, n, 0);
    if (ready || !timeout)
        return ready;
    TJFiber *fiber = tj_running_fiber;
    fiber->pollfds = fds;
    fiber->poll_count = n;
    fiber->deadline = tj_slice_clock() + (uint64_t)timeout * 1000000;
    tj_fiber_switch_out(TJ_FIBER_IO);
    fiber->pollfds = NULL;
    errno = fiber->io_errno;
    return fiber->io_result;
}
static void tj_fiber_wait_blocking(TJBlockingJob *job) {
    TJFiber *fiber = tj_running_fiber;
    fiber->blocking_job = job;
    tj_rt_unlock();
    tj_fiber_switch_out(TJ_FIBER_BLOCKING);
    tj_rt_lock();
    fiber->blocking_job = NULL;
}
static int tj_fiber_ready(TJFiber *fiber, int probe_io) {
    if (fiber->state == TJ_FIBER_BLOCKING)
        return atomic_load_explicit(&fiber->blocking_job->done, memory_order_acquire);
    if (fiber->state == TJ_FIBER_READY)
        return 1;
    if (fiber->state == TJ_FIBER_WAIT)
        return fiber->epoch != atomic_load(&tj_fiber_epoch);
    if (fiber->state == TJ_FIBER_IO) {
        if (atomic_load_explicit(&fiber->task->cancelled, memory_order_acquire)) {
            fiber->io_result = -1;
            fiber->io_errno = ECANCELED;
            fiber->state = TJ_FIBER_READY;
            return 1;
        }
        int rc = probe_io
                     ? (fiber->pollfds ? tj_poll_many_entries(fiber->pollfds, fiber->poll_count, 0)
                                       : tj_poll_readable_fd(fiber->fd, 0))
                     : 0;
        fiber->io_errno = errno;
        if (rc || tj_slice_clock() >= fiber->deadline) {
            fiber->io_result = rc;
            fiber->state = TJ_FIBER_READY;
            return 1;
        }
    }
    return 0;
}
/* Level-triggered native wait backend for pinned fibers. A worker retains
 * its registrations across unchanged descriptor interests and applies
 * incremental changes. Descriptor lifecycle epochs and bounded refreshes
 * invalidate stale registrations. Ordinary native readiness is dispatched
 * directly; a bulk poll confirms exceptional/timeout/changed-fd cases.
 * No kernel wait occurs while holding the scheduler/world/runtime lock. */
#if defined(__linux__) || defined(__APPLE__)
#define TJ_HAVE_REACTOR 1
#define TJ_REACTOR_MAX_FDS 16384
#if defined(__linux__)
#define TJ_REACTOR_NAME "epoll"
typedef struct epoll_event TJNativeEvent;
#else
#define TJ_REACTOR_NAME "kqueue"
typedef struct kevent TJNativeEvent;
#endif
typedef struct {
    int queue, wake_read, wake_write;
    struct pollfd *fds, *registered;
    size_t cap, reg_cap, reg_count;
    TJNativeEvent *events;
    size_t event_cap;
    uint64_t fd_epoch;
    unsigned idle_waits;
    size_t adds, reuses, dispatches, confirmations, direct_events;
} TJReactor;
static int tj_reactor_flags(int fd) {
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0)
        return 0;
    flags = fcntl(fd, F_GETFD, 0);
    return flags >= 0 && fcntl(fd, F_SETFD, flags | FD_CLOEXEC) >= 0;
}
static int tj_reactor_ctl(TJReactor *r, int fd, short events, int add) {
#if defined(__linux__)
    struct epoll_event e = {0};
    e.data.fd = fd;
    if (events & POLLIN)
        e.events |= EPOLLIN;
    if (events & POLLOUT)
        e.events |= EPOLLOUT;
    return epoll_ctl(r->queue, add ? EPOLL_CTL_ADD : EPOLL_CTL_DEL, fd, &e) == 0;
#else
    if (!events)
        return 0;
    struct kevent changes[2];
    int n = 0;
    if (events & POLLIN) {
        EV_SET(&changes[n], (uintptr_t)fd, EVFILT_READ, add ? (EV_ADD | EV_ENABLE) : EV_DELETE, 0,
               0, NULL);
        n++;
    }
    if (events & POLLOUT) {
        EV_SET(&changes[n], (uintptr_t)fd, EVFILT_WRITE, add ? (EV_ADD | EV_ENABLE) : EV_DELETE, 0,
               0, NULL);
        n++;
    }
    if (!n)
        return 0;
    if (add)
        return kevent(r->queue, changes, n, NULL, 0, NULL) == 0;
    /* A changelist can partially succeed. Delete filters independently so
     * an absent READ filter cannot leave a WRITE filter from this epoch. */
    int ok = 1;
    for (int i = 0; i < n; i++)
        if (kevent(r->queue, &changes[i], 1, NULL, 0, NULL) < 0 && errno != ENOENT &&
            errno != EBADF)
            ok = 0;
    return ok;
#endif
}
static int tj_reactor_reset(TJReactor *r) {
    int old = r->queue, fresh;
#if defined(__linux__)
    fresh = epoll_create1(EPOLL_CLOEXEC);
#else
    fresh = kqueue();
    if (fresh >= 0 && fcntl(fresh, F_SETFD, FD_CLOEXEC) < 0) {
        close(fresh);
        fresh = -1;
    }
#endif
    if (fresh < 0) {
        if (old >= 0)
            close(old);
        r->queue = -1;
        return 0;
    }
    /* Preserve the queue's fd number on reset. Otherwise a newly created
     * internal queue could occupy a user's just-closed fd during fallback. */
    if (old >= 0) {
        if (dup2(fresh, old) < 0) {
            close(fresh);
            close(old);
            r->queue = -1;
            return 0;
        }
        close(fresh);
        fresh = old;
        if (fcntl(fresh, F_SETFD, FD_CLOEXEC) < 0) {
            close(fresh);
            r->queue = -1;
            return 0;
        }
    }
    r->queue = fresh;
    if (!tj_reactor_ctl(r, r->wake_read, POLLIN, 1)) {
        close(r->queue);
        r->queue = -1;
        return 0;
    }
    return 1;
}
static int tj_reactor_init(TJReactor *r) {
    memset(r, 0, sizeof(*r));
    r->queue = r->wake_read = r->wake_write = -1;
    int pipes[2];
    if (pipe(pipes) < 0)
        return 0;
    r->wake_read = pipes[0];
    r->wake_write = pipes[1];
    if (!tj_reactor_flags(pipes[0]) || !tj_reactor_flags(pipes[1]) || !tj_reactor_reset(r)) {
        close(pipes[0]);
        close(pipes[1]);
        r->wake_read = r->wake_write = -1;
        return 0;
    }
    return 1;
}
static void tj_reactor_destroy(TJReactor *r) {
    if (r->queue >= 0)
        close(r->queue);
    if (r->wake_read >= 0)
        close(r->wake_read);
    if (r->wake_write >= 0)
        close(r->wake_write);
    tj_libc_free(r->fds);
    tj_libc_free(r->registered);
    tj_libc_free(r->events);
}
static int tj_reactor_fd_cmp(const void *a, const void *b) {
    int x = ((const struct pollfd *)a)->fd, y = ((const struct pollfd *)b)->fd;
    return (x > y) - (x < y);
}
static int tj_reactor_append(TJReactor *r, size_t *n, int fd, short events) {
    if (fd < 0)
        return 1;
    if (*n >= TJ_REACTOR_MAX_FDS)
        return 0;
    if (*n == r->cap) {
        size_t cap = r->cap ? r->cap * 2 : 64;
        void *p = tj_libc_realloc(r->fds, cap * sizeof(*r->fds));
        if (!p)
            return 0;
        r->fds = p;
        r->cap = cap;
    }
    r->fds[(*n)++] = (struct pollfd){fd, events, 0};
    return 1;
}
static void tj_reactor_drain(TJReactor *r) {
    char buf[256];
    ssize_t n;
    do {
        n = read(r->wake_read, buf, sizeof buf);
    } while (n > 0 || (n < 0 && errno == EINTR));
}
/* Delete only registrations from the retained snapshot. Rebuild on a
 * failed delete; stale registrations must never cross a user-code epoch. */
static void tj_reactor_clear(TJReactor *r) {
    int clean = 1;
    if (r->queue >= 0)
        for (size_t i = 0; i < r->reg_count; i++)
            if (!tj_reactor_ctl(r, r->registered[i].fd, r->registered[i].events, 0))
                clean = 0;
    r->reg_count = 0;
    r->idle_waits = 0;
    if (!clean && r->queue >= 0) {
#if defined(__APPLE__)
        close(r->queue);
        r->queue = -1;
#else
        tj_reactor_reset(r);
#endif
    }
}
static struct pollfd *tj_reactor_lookup(TJReactor *r, size_t n, int fd) {
    if (fd < 0)
        return NULL;
    size_t lo = 0, hi = n;
    while (lo < hi) {
        size_t m = lo + (hi - lo) / 2;
        if (r->fds[m].fd < fd)
            lo = m + 1;
        else
            hi = m;
    }
    return lo < n && r->fds[lo].fd == fd ? &r->fds[lo] : NULL;
}
static short tj_reactor_revents(TJReactor *r, size_t n, int fd, short interests) {
    struct pollfd *p = tj_reactor_lookup(r, n, fd);
    return p ? p->revents & (interests | POLLERR | POLLHUP | POLLNVAL) : 0;
}
/* Apply the difference of two sorted interest snapshots. Any failed change
 * may leave a partially updated kernel queue: close it before fallback.
 * No new queue is created until all current user descriptors are valid. */
static int tj_reactor_update(TJReactor *r, size_t n) {
    if (n > r->reg_cap) {
        void *p = tj_libc_realloc(r->registered, n * sizeof(*r->registered));
        if (!p)
            return 0;
        r->registered = p;
        r->reg_cap = n;
    }
    size_t a = 0, b = 0;
    int ok = 1;
    while (a < r->reg_count || b < n) {
        if (a < r->reg_count && b < n && r->registered[a].fd == r->fds[b].fd) {
            if (r->registered[a].events == r->fds[b].events)
                r->reuses++;
            else {
                if (!tj_reactor_ctl(r, r->registered[a].fd, r->registered[a].events, 0) ||
                    !tj_reactor_ctl(r, r->fds[b].fd, r->fds[b].events, 1)) {
                    ok = 0;
                    break;
                }
                r->adds++;
            }
            a++;
            b++;
        } else if (a < r->reg_count && (b == n || r->registered[a].fd < r->fds[b].fd)) {
            if (!tj_reactor_ctl(r, r->registered[a].fd, r->registered[a].events, 0)) {
                ok = 0;
                break;
            }
            a++;
        } else {
            if (!tj_reactor_ctl(r, r->fds[b].fd, r->fds[b].events, 1)) {
                ok = 0;
                break;
            }
            r->adds++;
            b++;
        }
    }
    if (!ok) {
        close(r->queue);
        r->queue = -1;
        r->reg_count = 0;
        r->idle_waits = 0;
        return 0;
    }
    if (n)
        memcpy(r->registered, r->fds, n * sizeof(*r->registered));
    r->reg_count = n;
    return 1;
}
/* Ordinary read/write notifications need no second syscall. Exceptional
 * notifications are deliberately confirmed with poll, since EV_EOF is
 * not identical to POLLHUP and errors can accompany normal readiness. */
static int tj_reactor_native_events(TJReactor *r, size_t unique, int count) {
    for (int i = 0; i < count; i++) {
        TJNativeEvent *e = &r->events[i];
        int fd;
        short flags = 0;
#if defined(__linux__)
        fd = e->data.fd;
        if (e->events & ~(EPOLLIN | EPOLLOUT))
            return 0;
        if (e->events & EPOLLIN)
            flags |= POLLIN;
        if (e->events & EPOLLOUT)
            flags |= POLLOUT;
#else
        fd = (int)e->ident;
        if (e->flags & (EV_ERROR | EV_EOF))
            return 0;
        if (e->filter == EVFILT_READ)
            flags = POLLIN;
        else if (e->filter == EVFILT_WRITE)
            flags = POLLOUT;
        else
            return 0;
#endif
        if (fd == r->wake_read)
            continue;
        struct pollfd *p = tj_reactor_lookup(r, unique, fd);
        if (!p)
            return 0;
        p->revents |= flags & p->events;
    }
    return 1;
}
static void tj_reactor_dispatch(TJReactor *r, size_t unique, TJFiber *pending) {
    uint64_t now = tj_slice_clock();
    for (TJFiber *f = pending; f; f = f->next)
        if (f->state == TJ_FIBER_IO) {
            int result = 0;
            f->io_errno = 0;
            if (f->task && atomic_load_explicit(&f->task->cancelled, memory_order_acquire)) {
                result = -1;
                f->io_errno = ECANCELED;
            } else if (f->pollfds) {
                for (nfds_t i = 0; i < f->poll_count; i++) {
                    struct pollfd *p = &f->pollfds[i];
                    p->revents = tj_reactor_revents(r, unique, p->fd, p->events);
                    result += p->revents != 0;
                }
            } else {
                short flags = tj_reactor_revents(r, unique, f->fd, POLLIN);
                result = flags & (POLLERR | POLLNVAL) ? -1
                         : flags & POLLIN             ? 1
                         : flags & POLLHUP            ? -1
                                                      : 0;
            }
            if (result || now >= f->deadline) {
                f->io_result = result;
                f->state = TJ_FIBER_READY;
                r->dispatches++;
            }
        }
}
/* Return whether all parked I/O requests were checked. A failed snapshot
 * leaves the legacy individual readiness check available. */
static int tj_reactor_wait(TJReactor *r, TJFiber *pending) {
    size_t n = 0;
    uint64_t now = tj_slice_clock(), deadline = now + UINT64_C(20000000);
    int valid = 1;
    for (TJFiber *f = pending; f; f = f->next)
        if (f->state == TJ_FIBER_IO) {
            if (f->deadline < deadline)
                deadline = f->deadline;
            if (f->pollfds) {
                for (nfds_t i = 0; i < f->poll_count; i++)
                    if (!tj_reactor_append(r, &n, f->pollfds[i].fd, f->pollfds[i].events)) {
                        valid = 0;
                        break;
                    }
            } else if (!tj_reactor_append(r, &n, f->fd, POLLIN))
                valid = 0;
            if (!valid)
                break;
        }
    if (!valid) {
        tj_reactor_clear(r);
        struct timespec tick = {0, 1000000};
        nanosleep(&tick, NULL);
        tj_reactor_drain(r);
        return 0;
    }
    if (n > 1)
        qsort(r->fds, n, sizeof(*r->fds), tj_reactor_fd_cmp);
    size_t unique = 0;
    for (size_t i = 0; i < n; i++) {
        if (unique && r->fds[unique - 1].fd == r->fds[i].fd)
            r->fds[unique - 1].events |= r->fds[i].events;
        else
            r->fds[unique++] = r->fds[i];
    }
    /* Invalidate on public descriptor lifecycle changes and periodically
     * refresh even when the snapshot is unchanged (external fd reuse). */
    uint64_t epoch = atomic_load_explicit(&tj_io_fd_epoch, memory_order_acquire);
    if (r->fd_epoch != epoch || r->idle_waits >= 8)
        tj_reactor_clear(r);
    r->fd_epoch = epoch;
    if (r->queue < 0) {
        int all_valid = 1;
        for (size_t i = 0; i < unique; i++)
            if (fcntl(r->fds[i].fd, F_GETFD) < 0) {
                all_valid = 0;
                break;
            }
        if (all_valid)
            tj_reactor_reset(r);
    }
    int native_ok = r->queue >= 0;
    if (native_ok)
        native_ok = tj_reactor_update(r, unique);
    size_t event_count = 2 * (unique + 1); /* kqueue can deliver two filters per fd */
    if (native_ok && event_count > r->event_cap) {
        void *p = tj_libc_realloc(r->events, event_count * sizeof(*r->events));
        if (!p)
            native_ok = 0;
        else {
            r->events = p;
            r->event_cap = event_count;
        }
    }
    now = tj_slice_clock();
    int timeout = now >= deadline ? 0 : (int)((deadline - now + 999999) / 1000000);
    int rc = -1;
    if (native_ok) {
#if defined(__linux__)
        rc = epoll_wait(r->queue, r->events, (int)event_count, timeout);
#else
        struct timespec ts = {timeout / 1000, (long)(timeout % 1000) * 1000000};
        rc = kevent(r->queue, NULL, 0, r->events, (int)event_count, &ts);
#endif
        if (rc >= 0 || errno == EINTR) {
            if (tj_io_trace && !atomic_exchange(&tj_io_native_reported, 1))
                fprintf(stderr, "TJ native I/O wait: %s\n", TJ_REACTOR_NAME);
        } else
            native_ok = 0;
    }
    if (native_ok) {
        r->idle_waits++;
        if (rc > 0 && epoch == atomic_load_explicit(&tj_io_fd_epoch, memory_order_acquire) &&
            tj_reactor_native_events(r, unique, rc))
            r->direct_events += (size_t)rc;
        else {
            rc = poll(r->fds, (nfds_t)unique, 0);
            r->confirmations++;
        }
    } else {
        tj_reactor_clear(r);
        if (tj_io_trace && !atomic_exchange(&tj_io_fallback_reported, 1))
            fprintf(stderr, "TJ native I/O fallback: poll\n");
        size_t with_wake = unique;
        if (tj_reactor_append(r, &with_wake, r->wake_read, POLLIN)) {
            now = tj_slice_clock();
            timeout = now >= deadline ? 0 : (int)((deadline - now + 999999) / 1000000);
            rc = poll(r->fds, (nfds_t)with_wake, timeout);
        } else {
            struct timespec tick = {0, 1000000};
            nanosleep(&tick, NULL);
        }
    }
    tj_reactor_drain(r);
    if (rc < 0)
        return 0;
    tj_reactor_dispatch(r, unique, pending);
    return 1;
}
#else
#define TJ_HAVE_REACTOR 0
#endif
static void tj_fiber_run(TJFiber *fiber) {
    if (fiber->last_worker >= 0 && fiber->last_worker != tj_pool_worker_index) {
        if (atomic_fetch_add(&tj_fiber_migrations, 1) == 0 && tj_parallel_trace_enabled)
            fprintf(stderr, "TJ lightweight task migration active\n");
    }
    fiber->last_worker = tj_pool_worker_index;
    tj_running_fiber = fiber;
    tj_current_mutator = fiber->mutator;
    tj_current_task = fiber->mutator ? fiber->task : NULL;
    tj_heap_shard = fiber->shard;
    tj_owner_id = fiber->mutator ? fiber->mutator->owner_id : 0;
    tj_pending_error = fiber->error;
    errno = fiber->saved_errno;
    tj_switch_to_fiber(fiber);
    tj_running_fiber = NULL;
    tj_current_mutator = NULL;
    tj_current_task = NULL;
    tj_pending_error = NULL;
    tj_owner_id = 0;
}
#else
static void tj_fiber_suspend_locked(int ready) {
    (void)ready;
    abort();
}
static void tj_fiber_wait_blocking(TJBlockingJob *job) {
    (void)job;
    abort();
}
static int tj_fiber_poll(int fd, int timeout) {
    (void)fd;
    (void)timeout;
    abort();
}
static int tj_fiber_poll_many(struct pollfd *fds, nfds_t n, int timeout) {
    (void)fds;
    (void)n;
    (void)timeout;
    abort();
}
#endif
static void tj_fiber_wake(void) {
    if (!tj_fibers_enabled)
        return;
    pthread_mutex_lock(&tj_pool_lock);
    atomic_fetch_add(&tj_fiber_epoch, 1);
    tj_pool_notify_locked(1);
    pthread_mutex_unlock(&tj_pool_lock);
}
/* Queue operations have independent locks. The shared scheduler mutex is
 * only for worker creation, idle accounting and sleep/wake coordination.
 * Publish the aggregate count while holding the deque lock, and recheck
 * that count and the wake epoch under the sleep mutex before blocking. */
static TJTask *tj_pool_pop(unsigned worker, int oldest) {
    TJTaskQueue *q = &tj_pool_queues[worker];
    TJTask *t = NULL;
    pthread_mutex_lock(&q->lock);
    if (q->count) {
        unsigned i = oldest ? q->head : (q->head + q->count - 1) % TJ_TASK_LIMIT;
        t = q->items[i];
        q->items[i] = NULL;
        q->count--;
        if (oldest)
            q->head = (q->head + 1) % TJ_TASK_LIMIT;
        atomic_fetch_sub_explicit(&tj_pool_count, 1, memory_order_release);
    }
    pthread_mutex_unlock(&q->lock);
    return t;
}
static TJTask *tj_pool_take(unsigned worker) {
    TJTask *t = tj_pool_pop(worker, 0);
    if (t)
        return t;
    unsigned workers = atomic_load_explicit(&tj_pool_workers, memory_order_acquire);
    for (unsigned offset = 1; offset < workers; offset++) {
        t = tj_pool_pop((worker + offset) % workers, 1);
        if (!t)
            continue;
        if (tj_parallel_trace_enabled && atomic_fetch_add(&tj_pool_steals, 1) == 0)
            fprintf(stderr, "TJ pool work stealing active\n");
        return t;
    }
    return NULL;
}
static void tj_pool_enqueue(TJTask *task, unsigned worker) {
    TJTaskQueue *q = &tj_pool_queues[worker];
    pthread_mutex_lock(&q->lock);
    if (q->count >= TJ_TASK_LIMIT)
        abort();
    q->items[(q->head + q->count) % TJ_TASK_LIMIT] = task;
    q->count++;
    atomic_fetch_add_explicit(&tj_pool_count, 1, memory_order_release);
    pthread_mutex_unlock(&q->lock);
    pthread_mutex_lock(&tj_pool_lock);
    tj_pool_notify_locked(0);
    pthread_mutex_unlock(&tj_pool_lock);
    return;
}
static void *tj_pool_worker(void *index) {
    unsigned worker = (unsigned)(uintptr_t)index;
    tj_pool_worker_index = (int)worker;
#if TJ_FIBER_SUPPORTED
    if (tj_fibers_enabled) {
        TJFiber *pending = NULL, **pending_tail = &pending;
        int prefer_resume = 0;
#if TJ_HAVE_REACTOR
        TJReactor reactor;
        int use_reactor = tj_io_native && tj_reactor_init(&reactor);
#endif
        for (;;) {
            pthread_mutex_lock(&tj_pool_lock);
            tj_pool_idle++;
            TJFiber *fiber = NULL;
            int probe_io = 1;
            for (;;) {
                if (tj_pool_stop) {
                    if (pending)
                        abort();
                    tj_pool_idle--;
                    pthread_mutex_unlock(&tj_pool_lock);
#if TJ_HAVE_REACTOR
                    if (use_reactor)
                        tj_reactor_destroy(&reactor);
#endif
                    tj_slab_retire();
                    return NULL;
                }
                uint64_t epoch = atomic_load(&tj_fiber_epoch);
                pthread_mutex_unlock(&tj_pool_lock);
                TJFiber **ready = &pending;
                int has_io = 0;
                while (*ready && !tj_fiber_ready(*ready, probe_io)) {
                    if ((*ready)->state == TJ_FIBER_IO)
                        has_io = 1;
                    ready = &(*ready)->next;
                }
                if (!*ready || (!prefer_resume &&
                                atomic_load_explicit(&tj_pool_count, memory_order_acquire))) {
                    TJTask *task = atomic_load_explicit(&tj_pool_count, memory_order_acquire)
                                       ? tj_pool_take(worker)
                                       : NULL;
                    if (task) {
                        fiber = task->fiber;
                        prefer_resume = 1;
                    }
                }
                if (!fiber && *ready) {
                    fiber = *ready;
                    *ready = fiber->next;
                    if (!*ready)
                        pending_tail = ready;
                    prefer_resume = 0;
                }
                pthread_mutex_lock(&tj_pool_lock);
                if (fiber)
                    break;
                if (tj_pool_stop || atomic_load_explicit(&tj_pool_count, memory_order_acquire) ||
                    epoch != atomic_load(&tj_fiber_epoch)) {
                    probe_io = 1;
                    continue;
                }
                if (has_io) {
#if TJ_HAVE_REACTOR
                    if (use_reactor) {
                        tj_reactor_wake_fd[worker] = reactor.wake_write;
                        tj_reactor_waiting[worker] = 1;
                        pthread_mutex_unlock(&tj_pool_lock);
                        probe_io = !tj_reactor_wait(&reactor, pending);
                        pthread_mutex_lock(&tj_pool_lock);
                        tj_reactor_waiting[worker] = 0;
                        continue;
                    }
#endif
                    struct timespec until;
                    clock_gettime(CLOCK_REALTIME, &until);
                    until.tv_nsec += 1000000;
                    if (until.tv_nsec >= 1000000000) {
                        until.tv_sec++;
                        until.tv_nsec -= 1000000000;
                    }
                    pthread_cond_timedwait(&tj_pool_ready, &tj_pool_lock, &until);
                } else {
#if TJ_HAVE_REACTOR
                    if (use_reactor && reactor.reg_count) {
                        pthread_mutex_unlock(&tj_pool_lock);
                        tj_reactor_clear(&reactor);
                        pthread_mutex_lock(&tj_pool_lock);
                        if (tj_pool_stop ||
                            atomic_load_explicit(&tj_pool_count, memory_order_acquire) ||
                            epoch != atomic_load(&tj_fiber_epoch)) {
                            probe_io = 1;
                            continue;
                        }
                    }
#endif
                    pthread_cond_wait(&tj_pool_ready, &tj_pool_lock);
                }
                probe_io = 1;
            }
            tj_pool_idle--;
            pthread_mutex_unlock(&tj_pool_lock);
            tj_fiber_run(fiber);
            if (fiber->state == TJ_FIBER_DONE)
                tj_fiber_delete(fiber);
            else if (tj_fiber_migration && fiber->state == TJ_FIBER_READY &&
                     atomic_load(&tj_pool_workers) > 1) {
                /* Publish the entire suspended stack through the destination deque.
                 * No access to fiber/task is permitted after publication. */
                tj_pool_enqueue(fiber->task, (worker + 1) % atomic_load(&tj_pool_workers));
            } else {
                fiber->next = NULL;
                *pending_tail = fiber;
                pending_tail = &fiber->next;
            }
        }
    }
#endif
    for (;;) {
        pthread_mutex_lock(&tj_pool_lock);
        tj_pool_idle++;
        TJTask *task = NULL;
        for (;;) {
            while (!tj_pool_stop && !atomic_load_explicit(&tj_pool_count, memory_order_acquire))
                pthread_cond_wait(&tj_pool_ready, &tj_pool_lock);
            if (tj_pool_stop) {
                tj_pool_idle--;
                pthread_mutex_unlock(&tj_pool_lock);
                tj_slab_retire();
                return NULL;
            }
            pthread_mutex_unlock(&tj_pool_lock);
            task = tj_pool_take(worker);
            pthread_mutex_lock(&tj_pool_lock);
            if (task)
                break;
        }
        tj_pool_idle--;
        pthread_mutex_unlock(&tj_pool_lock);
        tj_task_worker(task);
    }
    return NULL;
}
static int tj_pool_grow(void) {
    unsigned index = atomic_load_explicit(&tj_pool_workers, memory_order_relaxed);
    int rc = pthread_mutex_init(&tj_pool_queues[index].lock, NULL);
    if (rc)
        return rc;
    /* Compiler lowering executes deeply nested generated code. Darwin's
     * default secondary pthread stack can be only 512 KiB, unlike Linux.
     * Match the compiler fiber stack floor, preserving larger platform defaults
     * and the default pthread guard. Ordinary application pools are unchanged. */
    if (tj_compiler_process && !tj_fibers_enabled) {
        pthread_attr_t attr;
        rc = pthread_attr_init(&attr);
        if (!rc) {
            size_t stack_size = 0;
            rc = pthread_attr_getstacksize(&attr, &stack_size);
            if (!rc && stack_size < 4u * 1024u * 1024u)
                rc = pthread_attr_setstacksize(&attr, 4u * 1024u * 1024u);
            if (!rc)
                rc = pthread_create(&tj_pool_threads[index], &attr, tj_pool_worker,
                                    (void *)(uintptr_t)index);
            pthread_attr_destroy(&attr);
        }
    } else {
        rc =
            pthread_create(&tj_pool_threads[index], NULL, tj_pool_worker, (void *)(uintptr_t)index);
    }
    if (rc) {
        pthread_mutex_destroy(&tj_pool_queues[index].lock);
        return rc;
    }
    atomic_store_explicit(&tj_pool_workers, index + 1, memory_order_release);
    if (tj_parallel_trace_enabled)
        fprintf(stderr, "TJ pool workers=%u\n", tj_pool_workers);
    return 0;
}
static int tj_pool_submit(TJTask *task) {
    pthread_mutex_lock(&tj_pool_lock);
    unsigned target = tj_pool_initial;
    /* Compiler callbacks are leaf jobs: unlike arbitrary application tasks,
     * they never wait for nested tasks. Keep the admitted compiler pool fixed.
     * The general pthread growth policy bypassed compiler RSS admission and
     * could grow to 64 workers during bursts of lowering/render submissions. */
    if (!tj_compiler_process && !tj_fibers_enabled && tj_pool_count >= tj_pool_idle &&
        tj_pool_workers < TJ_POOL_LIMIT && target <= tj_pool_workers)
        target = tj_pool_workers + 1;
    while (tj_pool_workers < target) {
        int rc = tj_pool_grow();
        if (rc) {
            pthread_mutex_unlock(&tj_pool_lock);
            return rc;
        }
    }
#if TJ_FIBER_SUPPORTED
    if (tj_fibers_enabled) {
        task->fiber = tj_fiber_new(task);
        if (!task->fiber) {
            pthread_mutex_unlock(&tj_pool_lock);
            return ENOMEM;
        }
    }
#endif
    unsigned worker = tj_pool_worker_index >= 0 ? (unsigned)tj_pool_worker_index
                                                : tj_pool_next++ % tj_pool_workers;
    pthread_mutex_unlock(&tj_pool_lock);
    tj_pool_enqueue(task, worker);
    return 0;
}
V *tj_task_spawn(void *fn, V *arg, int abi) {
    if (tj_compiler_final_read_region)
        return tj_throw(tj_string("cannot spawn inside compiler finalization region"));
    if (!fn || abi < 0 || abi > 4)
        return tj_throw(tj_string("invalid task callback"));
    if (tj_task_next_id >= (UINT64_C(1) << 40))
        return tj_throw(tj_string("task ID exhausted"));
    size_t limit = tj_fibers_enabled ? TJ_TASK_LIMIT : TJ_LEGACY_TASK_LIMIT;
    size_t i = 0;
    while (i < limit && tj_tasks[i].used)
        i++;
    if (i == limit)
        return tj_throw(tj_string("task limit reached; join completed tasks"));
    if (i >= tj_task_slots)
        tj_task_slots = i + 1;
    tj_publish_value(arg);
    TJTask *task = &tj_tasks[i];
    memset(task, 0, sizeof(*task));
    atomic_init(&task->cancelled, 0);
    task->used = 1;
    task->id = tj_task_next_id++;
    task->fn = fn;
    task->arg = arg;
    task->abi = abi;
    tj_tasks_running++;
    if ((tj_parallel_mode ? tj_pool_submit(task)
                          : pthread_create(&task->thread, NULL, tj_task_worker, task)) != 0) {
        tj_tasks_running--;
        memset(task, 0, sizeof(*task));
        return tj_throw(tj_string("native thread creation failed"));
    }
    V *handle = make(TJ_TASK_HANDLE);
    handle->x.i = (long long)task->id;
    return handle;
}
V *tj_task_join(V *id) {
    if (!id || id->tag != TJ_TASK_HANDLE || id->x.i <= 0)
        return tj_throw(tj_string("invalid task handle"));
    if (!tj_parallel_mode && tj_current_mutator->worker)
        return tj_throw(tj_string("task join is main-thread only in this preview"));
    TJTask *task = NULL;
    for (size_t i = 0; i < tj_task_slots; i++)
        if (tj_tasks[i].used && tj_tasks[i].id == (uint64_t)id->x.i) {
            task = &tj_tasks[i];
            break;
        }
    if (!task || task->claimed)
        return tj_throw(tj_string("unknown or already joined task"));
    if (tj_parallel_mode && tj_current_task) {
        for (TJTask *p = task; p; p = p->waiting_on)
            if (p == tj_current_task)
                return tj_throw(tj_string("task join cycle"));
        tj_current_task->waiting_on = task;
    }
    task->claimed = 1;
    pthread_t thread = task->thread;
    /* No managed C temporaries are live across the blocking operation except
     * the registered handle and the task's explicitly traced roots. */
    int status;
    if (tj_parallel_mode) {
        status = 0;
        while (!task->done) {
            if (tj_task_is_cancelled()) {
                task->claimed = 0;
                if (tj_current_task)
                    tj_current_task->waiting_on = NULL;
                return tj_sync_error("task cancelled");
            }
            if (tj_running_fiber) {
                tj_fiber_suspend_locked(0);
                continue;
            }
            tj_writer_leave();
            tj_world_park();
            status = pthread_cond_wait(&tj_task_completed, &tj_object_lock);
            pthread_mutex_unlock(&tj_object_lock);
            tj_world_resume();
            tj_rt_lock();
            if (status)
                break;
        }
        if (tj_current_task)
            tj_current_task->waiting_on = NULL;
    } else {
        tj_mutator_release();
        status = pthread_join(thread, NULL);
        tj_mutator_acquire();
    }
    if (status) {
        task->claimed = 0;
        return tj_throw(tj_string("native thread join failed"));
    }
    V *result = task->result, *error = task->error;
    memset(task, 0, sizeof(*task));
    if (error)
        return tj_throw(error);
    return result ? result : tj_throw(tj_string("task result missing"));
}
/* Cancellation is cooperative and sticky; it never asynchronously unwinds
 * foreign code. The callback chooses cleanup at explicit checkpoints. */
V *tj_sync_task_cancel(V *id) {
    if (!id || id->tag != TJ_TASK_HANDLE || id->x.i <= 0)
        return tj_sync_error("invalid task handle");
    for (size_t i = 0; i < tj_task_slots; i++)
        if (tj_tasks[i].used && tj_tasks[i].id == (uint64_t)id->x.i) {
            if (tj_tasks[i].done)
                return tj_bool(0);
            atomic_store_explicit(&tj_tasks[i].cancelled, 1, memory_order_release);
            tj_sync_wake();
            pthread_cond_broadcast(&tj_task_completed);
            return tj_bool(1);
        }
    return tj_bool(0);
}
V *tj_sync_task_cancelled(void) {
    return tj_bool(tj_task_is_cancelled());
}
__attribute__((noinline)) static V *tj_yield_result(void) {
    return tj_bool(1);
}
__attribute__((noinline)) V *tj_task_yield(void) {
    if (tj_running_fiber)
        tj_fiber_suspend_locked(1);
    else if (tj_parallel_mode) {
        tj_rt_unlock();
        tj_world_park();
        sched_yield();
        tj_world_resume();
        tj_rt_lock();
    } else if (tj_tasks_running) {
        tj_mutator_release();
        tj_mutator_acquire();
        tj_current_mutator->slice_started_ns = tj_slice_clock();
    }
    return tj_yield_result();
}
