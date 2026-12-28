/* Main-task child process API. No shell expansion, no inherited arbitrary
 * descriptors, bounded nonblocking combined stdout/stderr. Monotonic handles
 * and waitpid before signaling prevent stale-PID termination. */
#define TJ_CHILD_LIMIT 16
static struct TJChild {
    int id, fd, status;
    pid_t pid;
} tj_children[TJ_CHILD_LIMIT];
static int tj_child_next = 1, tj_child_exit_registered;
static struct TJChild *tj_child_find(V *v) {
    if (!tj_gui_int(v, 1, INT_MAX))
        return NULL;
    for (int i = 0; i < TJ_CHILD_LIMIT; i++)
        if (tj_children[i].id == v->x.i)
            return &tj_children[i];
    return NULL;
}
static int tj_child_reap(struct TJChild *c) {
    if (c->pid <= 0)
        return 1;
    int st;
    pid_t p;
    do {
        p = waitpid(c->pid, &st, WNOHANG);
    } while (p < 0 && errno == EINTR);
    if (!p)
        return 1;
    if (p < 0) {
        if (errno == ECHILD) {
            c->pid = 0;
            c->status = 255;
            return 1;
        }
        return 0;
    }
    c->pid = 0;
    c->status = WIFEXITED(st) ? WEXITSTATUS(st) : WIFSIGNALED(st) ? 128 + WTERMSIG(st) : 255;
    return 1;
}
static void tj_child_cleanup(void) {
    for (int i = 0; i < TJ_CHILD_LIMIT; i++) {
        struct TJChild *c = &tj_children[i];
        if (!c->id)
            continue;
        if (c->pid > 0 && tj_child_reap(c) && c->pid > 0) {
            kill(c->pid, SIGKILL);
            int st;
            while (waitpid(c->pid, &st, 0) < 0 && errno == EINTR) {
            }
        }
        if (c->fd >= 0)
            close(c->fd);
        memset(c, 0, sizeof *c);
    }
}
V *tj_child_start(V *program, V *args) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("child process requires main task"));
    if (!tj_gui_text(program) || program->x.s[0] != '/' || !args || args->tag != A ||
        args->x.a.n > 64 || tj_child_next == INT_MAX)
        return tj_throw(tj_string("invalid child executable or arguments"));
    struct TJChild *c = NULL;
    for (int i = 0; i < TJ_CHILD_LIMIT; i++)
        if (!tj_children[i].id) {
            c = &tj_children[i];
            break;
        }
    if (!c)
        return tj_throw(tj_string("child process limit"));
    if (!tj_child_exit_registered) {
        if (atexit(tj_child_cleanup))
            return tj_throw(tj_string("child cleanup unavailable"));
        tj_child_exit_registered = 1;
    }
    char *argv[66];
    argv[0] = program->x.s;
    int n = args->x.a.n;
    for (int i = 0; i < n; i++) {
        V *v = tj_array_box(&args->x.a, (int)(i));
        if (!tj_gui_text(v))
            return tj_throw(tj_string("invalid child argument"));
        argv[i + 1] = v->x.s;
    }
    argv[n + 1] = NULL;
    int fds[2];
#if defined(__linux__)
    if (pipe2(fds, O_CLOEXEC))
        return tj_throw(tj_string("child pipe failed"));
#else
    if (pipe(fds))
        return tj_throw(tj_string("child pipe failed"));
#endif
    int ok = 1;
    for (int i = 0; i < 2; i++) {
        if (fds[i] < 3) {
            int x = fcntl(fds[i], F_DUPFD_CLOEXEC, 3);
            if (x < 0) {
                ok = 0;
                break;
            }
            close(fds[i]);
            fds[i] = x;
        } else if (fcntl(fds[i], F_SETFD, FD_CLOEXEC) < 0) {
            ok = 0;
            break;
        }
    }
    int flags = fcntl(fds[0], F_GETFL, 0);
    if (flags < 0 || fcntl(fds[0], F_SETFL, flags | O_NONBLOCK) < 0)
        ok = 0;
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attr;
    int have_actions = 0, have_attr = 0, error = EINVAL;
    pid_t pid = 0;
    if (ok && posix_spawn_file_actions_init(&actions) == 0) {
        have_actions = 1;
        if (posix_spawnattr_init(&attr) == 0) {
            have_attr = 1;
            sigset_t empty, defaults;
            sigemptyset(&empty);
            sigemptyset(&defaults);
            sigaddset(&defaults, SIGPIPE);
            short spawn_flags = POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF;
            error = posix_spawn_file_actions_addopen(&actions, 0, "/dev/null", O_RDONLY, 0);
            if (!error)
                error = posix_spawn_file_actions_adddup2(&actions, fds[1], 1);
            if (!error)
                error = posix_spawn_file_actions_adddup2(&actions, fds[1], 2);
#if defined(__APPLE__) && defined(POSIX_SPAWN_CLOEXEC_DEFAULT)
            spawn_flags |= POSIX_SPAWN_CLOEXEC_DEFAULT;
#elif defined(__GLIBC__)
#if __GLIBC_PREREQ(2, 34)
            if (!error)
                error = posix_spawn_file_actions_addclosefrom_np(&actions, 3);
#else
            error = ENOTSUP;
#endif
#else
            error = ENOTSUP;
#endif
            if (!error)
                error = posix_spawnattr_setflags(&attr, spawn_flags);
            if (!error)
                error = posix_spawnattr_setsigmask(&attr, &empty);
            if (!error)
                error = posix_spawnattr_setsigdefault(&attr, &defaults);
            if (!error)
                error = posix_spawn(&pid, program->x.s, &actions, &attr, argv, environ);
        }
    }
    if (have_attr)
        posix_spawnattr_destroy(&attr);
    if (have_actions)
        posix_spawn_file_actions_destroy(&actions);
    close(fds[1]);
    if (error) {
        close(fds[0]);
        return tj_throw(tj_string("child process launch failed"));
    }
    *c = (struct TJChild){.id = tj_child_next++, .fd = fds[0], .status = -1, .pid = pid};
    return tj_int(c->id);
}
V *tj_child_read(V *id) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("child process requires main task"));
    struct TJChild *c = tj_child_find(id);
    if (!c)
        return tj_throw(tj_string("stale child handle"));
    if (c->fd < 0)
        return tj_bytes_copy(NULL, 0);
    unsigned char buf[8192];
    ssize_t n;
    do {
        n = read(c->fd, buf, sizeof buf);
    } while (n < 0 && errno == EINTR);
    if (n < 0 && TJ_ERRNO_WOULD_BLOCK(errno))
        return tj_bytes_copy(NULL, 0);
    if (n < 0)
        return tj_throw(tj_string("child output read failed"));
    if (!n) {
        close(c->fd);
        c->fd = -1;
    }
    return tj_bytes_copy(buf, n);
}
V *tj_child_status(V *id) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("child process requires main task"));
    struct TJChild *c = tj_child_find(id);
    if (!c || !tj_child_reap(c))
        return tj_throw(tj_string("child status failed"));
    return tj_int(c->pid > 0 ? -1 : c->status);
}
V *tj_child_signal(V *id, V *force) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("child process requires main task"));
    struct TJChild *c = tj_child_find(id);
    if (!c || !force || force->tag != B || !tj_child_reap(c))
        return tj_bool(0);
    if (!c->pid)
        return tj_bool(1);
    int r = kill(c->pid, force->x.b ? SIGKILL : SIGTERM);
    return tj_bool(!r || errno == ESRCH);
}
V *tj_child_close(V *id) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("child process requires main task"));
    struct TJChild *c = tj_child_find(id);
    if (!c || !tj_child_reap(c) || c->pid > 0)
        return tj_bool(0);
    if (c->fd >= 0)
        close(c->fd);
    memset(c, 0, sizeof *c);
    return tj_bool(1);
}
