/* Language synchronization primitives. Generated calls hold the runtime
 * object lock. A blocking wait parks its mutator with stable compiler roots,
 * then releases the object lock. It resumes the mutator before reentering the
 * object lock, so a collector cannot deadlock against waiting threads. */
static TJSync *tj_sync_find_locked(uint64_t id, int kind) {
    for (TJSync *s = tj_sync[tj_sync_bucket(id)]; s; s = s->next)
        if (s->id == id && s->kind == kind)
            return s;
    return NULL;
}
static int tj_sync_id(V *handle, uint64_t *id) {
    if (!tj_parallel_mode || !handle || handle->tag != I || handle->x.i <= 0)
        return 0;
    *id = (uint64_t)handle->x.i;
    return 1;
}
/* Mutex/channel lifetime remains protected by the legacy writer guard.
 * Atomic handles use only a bucket lock for lifetime and value access. */
static TJSync *tj_sync_find(V *handle, int kind) {
    uint64_t id;
    if (!tj_sync_id(handle, &id))
        return NULL;
    size_t bucket = tj_sync_bucket(id);
    pthread_mutex_lock(&tj_sync_locks[bucket]);
    TJSync *s = tj_sync_find_locked(id, kind);
    pthread_mutex_unlock(&tj_sync_locks[bucket]);
    return s;
}
static TJSync *tj_sync_new(int kind) {
    if (!tj_parallel_mode)
        return NULL;
    TJSync *s = tj_libc_malloc(sizeof(*s));
    if (!s)
        return NULL;
    memset(s, 0, sizeof(*s));
    uint64_t id = atomic_load_explicit(&tj_sync_next, memory_order_relaxed);
    do {
        if (id > INT64_MAX) {
            tj_libc_free(s);
            return NULL;
        }
    } while (!atomic_compare_exchange_weak_explicit(&tj_sync_next, &id, id + 1,
                                                    memory_order_relaxed, memory_order_relaxed));
    atomic_init(&s->value, 0);
    s->kind = kind;
    s->id = id;
    size_t bucket = tj_sync_bucket(id);
    pthread_mutex_lock(&tj_sync_locks[bucket]);
    s->next = tj_sync[bucket];
    tj_sync[bucket] = s;
    pthread_mutex_unlock(&tj_sync_locks[bucket]);
    return s;
}
static V *tj_sync_error(const char *why) {
    return tj_throw(tj_string((char *)why));
}
static void tj_sync_wait(TJSync *s) {
    s->waiters++;
    if (tj_running_fiber) {
        tj_fiber_suspend_locked(0);
        s->waiters--;
        return;
    }
    tj_writer_leave();
    tj_world_park();
    int rc = pthread_cond_wait(&tj_sync_changed, &tj_object_lock);
    pthread_mutex_unlock(&tj_object_lock);
    tj_world_resume();
    tj_rt_lock();
    s->waiters--;
    if (rc)
        abort();
}
static void tj_sync_wake(void) {
    pthread_cond_broadcast(&tj_sync_changed);
    tj_fiber_wake();
}
static void tj_sync_retire_locked(TJSync *s) {
    TJSync **link = &tj_sync[tj_sync_bucket(s->id)];
    while (*link && *link != s)
        link = &(*link)->next;
    if (!*link)
        abort();
    *link = s->next;
    tj_libc_free(s->items);
    tj_libc_free(s);
}
static void tj_sync_retire(TJSync *s) {
    size_t bucket = tj_sync_bucket(s->id);
    pthread_mutex_lock(&tj_sync_locks[bucket]);
    tj_sync_retire_locked(s);
    pthread_mutex_unlock(&tj_sync_locks[bucket]);
}
/* All ownership changes still run under the runtime writer guard. A
 * mutator owns only its own mutex list; completion need not scan every
 * synchronization bucket or contend with independent atomic operations. */
static void tj_sync_mutex_attach(TJSync *s, TJMutator *m) {
    s->owner = m;
    s->owned_next = m->owned_mutexes;
    s->owned_link = &m->owned_mutexes;
    if (s->owned_next)
        s->owned_next->owned_link = &s->owned_next;
    m->owned_mutexes = s;
}
static void tj_sync_mutex_detach(TJSync *s) {
    if (!s->owned_link)
        abort();
    *s->owned_link = s->owned_next;
    if (s->owned_next)
        s->owned_next->owned_link = s->owned_link;
    s->owned_next = NULL;
    s->owned_link = NULL;
    s->owner = NULL;
}
static void tj_sync_worker_exit(TJMutator *m) {
    while (m->owned_mutexes) {
        TJSync *s = m->owned_mutexes;
        tj_sync_mutex_detach(s);
        s->poisoned = 1;
    }
    tj_sync_wake();
}
V *tj_sync_mutex_create(void) {
    TJSync *s = tj_sync_new(TJ_MUTEX);
    return s ? tj_int((long long)s->id) : tj_sync_error("mutex allocation failed");
}
V *tj_sync_mutex_lock(V *id) {
    TJSync *s = tj_sync_find(id, TJ_MUTEX);
    if (!s)
        return tj_sync_error("invalid mutex handle");
    if (s->owner == tj_current_mutator)
        return tj_sync_error("mutex is not recursive");
    while (s->owner && !s->poisoned) {
        if (tj_task_is_cancelled())
            return tj_sync_error("task cancelled");
        tj_sync_wait(s);
    }
    if (s->poisoned)
        return tj_sync_error("mutex owner exited while locked");
    tj_sync_mutex_attach(s, tj_current_mutator);
    return tj_bool(1);
}
V *tj_sync_mutex_unlock(V *id) {
    TJSync *s = tj_sync_find(id, TJ_MUTEX);
    if (!s || s->owner != tj_current_mutator)
        return tj_sync_error("mutex unlock by non-owner");
    tj_sync_mutex_detach(s);
    tj_sync_wake();
    return tj_bool(1);
}
V *tj_sync_mutex_destroy(V *id) {
    TJSync *s = tj_sync_find(id, TJ_MUTEX);
    if (!s || s->owner || s->waiters)
        return tj_sync_error("invalid or busy mutex");
    tj_sync_retire(s);
    return tj_bool(1);
}
V *tj_sync_atomic_create(V *value) {
    if (!value || value->tag != I)
        return tj_sync_error("atomic value must be int");
    TJSync *s = tj_sync_new(TJ_ATOMIC);
    if (!s)
        return tj_sync_error("atomic allocation failed");
    atomic_store(&s->value, value->x.i);
    return tj_int((long long)s->id);
}
static V *tj_sync_atomic_op(V *handle, V *value, int op) {
    uint64_t id;
    if (!tj_sync_id(handle, &id) || ((op == 1 || op == 2) && (!value || value->tag != I)))
        return tj_sync_error("invalid atomic operation");
    size_t bucket = tj_sync_bucket(id);
    pthread_mutex_lock(&tj_sync_locks[bucket]);
    TJSync *s = tj_sync_find_locked(id, TJ_ATOMIC);
    if (!s) {
        pthread_mutex_unlock(&tj_sync_locks[bucket]);
        return tj_sync_error("invalid atomic handle");
    }
    int64_t result = 0;
    switch (op) {
    case 0:
        result = atomic_load(&s->value);
        break;
    case 1: {
        int64_t old = atomic_fetch_add(&s->value, value->x.i);
        result = (int64_t)((uint64_t)old + (uint64_t)value->x.i);
        break;
    }
    case 2:
        atomic_store(&s->value, value->x.i);
        break;
    case 3:
        tj_sync_retire_locked(s);
        break;
    default:
        abort();
    }
    pthread_mutex_unlock(&tj_sync_locks[bucket]);
    return op < 2 ? tj_int(result) : tj_bool(1);
}
V *tj_sync_atomic_load(V *id) {
    return tj_sync_atomic_op(id, NULL, 0);
}
V *tj_sync_atomic_add(V *id, V *delta) {
    return tj_sync_atomic_op(id, delta, 1);
}
V *tj_sync_atomic_store(V *id, V *value) {
    return tj_sync_atomic_op(id, value, 2);
}
V *tj_sync_atomic_destroy(V *id) {
    return tj_sync_atomic_op(id, NULL, 3);
}
V *tj_sync_channel_create(V *capacity) {
    if (!capacity || capacity->tag != I || capacity->x.i < 0 || capacity->x.i > TJ_CHANNEL_LIMIT)
        return tj_sync_error("invalid channel capacity");
    TJSync *s = tj_sync_new(TJ_CHANNEL);
    if (!s)
        return tj_sync_error("channel allocation failed");
    s->cap = (size_t)capacity->x.i;
    s->items = tj_libc_malloc((s->cap ? s->cap : 1) * sizeof(void *));
    if (!s->items) {
        tj_sync_retire(s);
        return tj_sync_error("channel allocation failed");
    }
    memset(s->items, 0, (s->cap ? s->cap : 1) * sizeof(void *));
    return tj_int((long long)s->id);
}
V *tj_sync_channel_send(V *id, V *value) {
    TJSync *s = tj_sync_find(id, TJ_CHANNEL);
    if (!s)
        return tj_sync_error("invalid channel handle");
    if (s->cap) {
        while (!s->closed && s->count == s->cap) {
            if (tj_task_is_cancelled())
                return tj_sync_error("task cancelled");
            tj_sync_wait(s);
        }
        if (s->closed)
            return tj_sync_error("send on closed channel");
        tj_publish_value(value);
        s->items[(s->head + s->count) % s->cap] = value;
        s->count++;
        tj_sync_wake();
        return tj_bool(1);
    }
    while (!s->closed && (!s->receivers || s->count)) {
        if (tj_task_is_cancelled())
            return tj_sync_error("task cancelled");
        tj_sync_wait(s);
    }
    if (s->closed)
        return tj_sync_error("send on closed channel");
    if (s->sent == UINT64_MAX)
        return tj_sync_error("channel sequence exhausted");
    tj_publish_value(value);
    uint64_t ticket = ++s->sent;
    s->items[0] = value;
    s->count = 1;
    tj_sync_wake();
    while (!s->closed && s->received < ticket) {
        if (tj_task_is_cancelled()) {
            s->items[0] = NULL;
            s->count = 0;
            tj_sync_wake();
            return tj_sync_error("task cancelled");
        }
        tj_sync_wait(s);
    }
    return s->received >= ticket ? tj_bool(1) : tj_sync_error("send on closed channel");
}
V *tj_sync_channel_receive(V *id) {
    TJSync *s = tj_sync_find(id, TJ_CHANNEL);
    if (!s)
        return tj_sync_error("invalid channel handle");
    s->receivers++;
    tj_sync_wake();
    while (!s->closed && !s->count && !tj_task_is_cancelled())
        tj_sync_wait(s);
    s->receivers--;
    if (!s->closed && !s->count && tj_task_is_cancelled())
        return tj_sync_error("task cancelled");
    if (!s->count)
        return tj_sync_error("receive on closed empty channel");
    size_t cap = s->cap ? s->cap : 1;
    V *value = s->items[s->head];
    s->items[s->head] = NULL;
    s->head = (s->head + 1) % cap;
    s->count--;
    if (!s->cap)
        s->received = s->sent;
    tj_sync_wake();
    return value;
}
V *tj_sync_channel_receive_int(V *id) {
    V *v = tj_sync_channel_receive(id);
    if (tj_has_error())
        return v;
    return v && v->tag == I ? v : tj_sync_error("channel message is not int");
}
V *tj_sync_channel_receive_string(V *id) {
    V *v = tj_sync_channel_receive(id);
    if (tj_has_error())
        return v;
    return v && v->tag == S ? v : tj_sync_error("channel message is not string");
}
V *tj_sync_channel_close(V *id) {
    TJSync *s = tj_sync_find(id, TJ_CHANNEL);
    if (!s || s->closed)
        return tj_sync_error("invalid or closed channel");
    s->closed = 1;
    if (!s->cap) {
        s->items[0] = NULL;
        s->count = 0;
    }
    tj_sync_wake();
    return tj_bool(1);
}
V *tj_sync_channel_destroy(V *id) {
    TJSync *s = tj_sync_find(id, TJ_CHANNEL);
    if (!s || !s->closed || s->count || s->waiters || s->receivers)
        return tj_sync_error("channel must be closed, drained and idle");
    tj_sync_retire(s);
    return tj_bool(1);
}
