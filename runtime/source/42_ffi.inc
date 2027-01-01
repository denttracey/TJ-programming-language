/* Foreign code is trusted: use the actual platform C ABI, not a guessed
 * function prototype. Only copied data and unmanaged addresses cross it. */
#if __has_include(<ffi.h>)
#include <ffi.h>
#elif __has_include(<ffi/ffi.h>)
#include <ffi/ffi.h>
#else
#error "TJ native runtime requires libffi development headers"
#endif

#define TJ_FFI_MAX_ARGS 64
#define TJ_FFI_MAX_NODES 512
#define TJ_FFI_MAX_BUFFER (64u * 1024u * 1024u)
enum { TJ_FFI_FOREIGN, TJ_FFI_OWNED, TJ_FFI_FREED, TJ_FFI_HANDLER };
enum {
    TJ_FFI_VOID,
    TJ_FFI_I8,
    TJ_FFI_U8,
    TJ_FFI_I16,
    TJ_FFI_U16,
    TJ_FFI_I32,
    TJ_FFI_U32,
    TJ_FFI_I64,
    TJ_FFI_U64,
    TJ_FFI_F32,
    TJ_FFI_F64,
    TJ_FFI_PTR,
    TJ_FFI_CSTRING,
    TJ_FFI_STRUCT,
    TJ_FFI_CALLBACK
};
/* Dynamic resolution avoids a new linker dependency for programs not using
 * FFI. The development header determines the platform ABI and type layout. */
typedef struct {
    void *library;
    ffi_status (*prep)(ffi_cif *, ffi_abi, unsigned, ffi_type *, ffi_type **);
    ffi_status (*prep_var)(ffi_cif *, ffi_abi, unsigned, unsigned, ffi_type *, ffi_type **);
    void (*call)(ffi_cif *, void (*)(void), void *, void **);
    void *(*closure_alloc)(size_t, void **);
    void (*closure_free)(void *);
    ffi_status (*prep_closure)(ffi_closure *, ffi_cif *,
                               void (*)(ffi_cif *, void *, void **, void *), void *, void *);
    ffi_type *types[TJ_FFI_CSTRING + 1];
} TJFFIAPI;
static TJFFIAPI tj_ffi_api;
static pthread_once_t tj_ffi_once = PTHREAD_ONCE_INIT;
static void tj_ffi_init(void) {
#ifdef __APPLE__
    const char *paths[] = {"/usr/lib/libffi.dylib", "libffi.dylib", "libffi.8.dylib"};
#else
    const char *paths[] = {"libffi.so.8", "libffi.so"};
#endif
    void *lib = NULL;
    for (size_t i = 0; i < sizeof(paths) / sizeof(*paths) && !lib; ++i)
        lib = dlopen(paths[i], RTLD_NOW | RTLD_LOCAL);
    if (!lib)
        return;
    TJFFIAPI api = {0};
    api.prep = dlsym(lib, "ffi_prep_cif");
    api.prep_var = dlsym(lib, "ffi_prep_cif_var");
    api.call = dlsym(lib, "ffi_call");
    api.closure_alloc = dlsym(lib, "ffi_closure_alloc");
    api.closure_free = dlsym(lib, "ffi_closure_free");
    api.prep_closure = dlsym(lib, "ffi_prep_closure_loc");
    const char *types[] = {"void",   "sint8",  "uint8", "sint16", "uint16",  "sint32", "uint32",
                           "sint64", "uint64", "float", "double", "pointer", "pointer"};
    int valid = api.prep && api.prep_var && api.call;
    for (size_t i = 0; i < sizeof(types) / sizeof(*types); ++i) {
        char name[40];
        snprintf(name, sizeof(name), "ffi_type_%s", types[i]);
        api.types[i] = dlsym(lib, name);
        if (!api.types[i])
            valid = 0;
    }
    if (!valid) {
        dlclose(lib);
        return;
    }
    api.library = lib;
    tj_ffi_api = api;
}

static V *tj_ffi_error(const char *text) {
    return tj_throw(tj_string_n(text, strlen(text)));
}
static V *tj_ffi_token(void *address, size_t size, int kind) {
    V *v = tj_heap_atomic(sizeof(V));
    if (!v)
        abort();
    memset(v, 0, sizeof *v);
    v->tag = TJ_FFI_TOKEN;
    v->x.ffi.address = address;
    v->x.ffi.size = size;
    v->x.ffi.kind = kind;
    return v;
}
static int tj_ffi_valid_pointer(V *v) {
    return v && v->tag == TJ_FFI_TOKEN &&
           (v->x.ffi.kind == TJ_FFI_FOREIGN || v->x.ffi.kind == TJ_FFI_OWNED);
}
V *tj_ffi_alloc(V *size) {
    if (!size || size->tag != I || size->x.i < 0 || size->x.i > TJ_FFI_MAX_BUFFER)
        return tj_ffi_error("invalid FFI buffer size");
    size_t n = (size_t)size->x.i;
    void *memory = tj_libc_calloc(n ? n : 1, 1);
    if (!memory)
        return tj_ffi_error("FFI allocation failed");
    return tj_ffi_token(memory, n, TJ_FFI_OWNED);
}
V *tj_ffi_free(V *pointer) {
    if (!pointer || pointer->tag != TJ_FFI_TOKEN || pointer->x.ffi.kind != TJ_FFI_OWNED ||
        pointer->x.ffi.pins)
        return tj_ffi_error("FFI buffer is not owned, already freed or in use");
    tj_libc_free(pointer->x.ffi.address);
    pointer->x.ffi.address = NULL;
    pointer->x.ffi.kind = TJ_FFI_FREED;
    return tj_null();
}
static int tj_ffi_span(V *pointer, V *offset, size_t n) {
    return pointer && pointer->tag == TJ_FFI_TOKEN && pointer->x.ffi.kind == TJ_FFI_OWNED &&
           !pointer->x.ffi.pins && offset && offset->tag == I && offset->x.i >= 0 &&
           (uint64_t)offset->x.i <= pointer->x.ffi.size &&
           n <= pointer->x.ffi.size - (size_t)offset->x.i;
}
V *tj_ffi_read(V *pointer, V *offset, V *count) {
    if (!count || count->tag != I || count->x.i < 0 || count->x.i > TJ_FFI_MAX_BUFFER ||
        !tj_ffi_span(pointer, offset, (size_t)count->x.i))
        return tj_ffi_error("invalid FFI buffer span");
    return tj_bytes_copy((unsigned char *)pointer->x.ffi.address + offset->x.i, (size_t)count->x.i);
}
V *tj_ffi_write(V *pointer, V *offset, V *data) {
    if (!data || data->tag != Y || !tj_ffi_span(pointer, offset, data->x.bytes.n))
        return tj_ffi_error("invalid FFI buffer span");
    memcpy((unsigned char *)pointer->x.ffi.address + offset->x.i, data->x.bytes.p, data->x.bytes.n);
    return tj_null();
}
V *tj_ffi_is_null(V *pointer) {
    if (pointer && pointer->tag == N)
        return tj_bool(1);
    if (!tj_ffi_valid_pointer(pointer))
        return tj_ffi_error("invalid FFI pointer");
    return tj_bool(!pointer->x.ffi.address);
}
/* Handler references are generated by the checker/lowerer, never integer
 * addresses supplied by source programs. Their native ABI is V *(V *). */
V *tj_ffi_handler(void *target) {
    return tj_ffi_token(target, 0, TJ_FFI_HANDLER);
}
static char *tj_ffi_text(V *v) {
    if (!v || v->tag != S || tj_text_has_nul(v) || v->text_len > 1048576)
        return NULL;
    return tj_libc_strdup(v->x.s);
}

/* Retain handles while foreign pointers may exist. An entry is published
 * after dlopen (constructors may run foreign code); duplicate opens close
 * their extra reference. Bounded process-lifetime library ownership. */
static pthread_mutex_t tj_ffi_library_lock = PTHREAD_MUTEX_INITIALIZER;
static struct {
    char *path;
    void *handle;
} tj_ffi_libraries[128];
static void *tj_ffi_library(const char *path) {
    pthread_mutex_lock(&tj_ffi_library_lock);
    size_t i;
    for (i = 0; i < 128 && tj_ffi_libraries[i].path; ++i) {
        if (!strcmp(tj_ffi_libraries[i].path, path)) {
            void *handle = tj_ffi_libraries[i].handle;
            pthread_mutex_unlock(&tj_ffi_library_lock);
            return handle;
        }
    }
    pthread_mutex_unlock(&tj_ffi_library_lock);
    if (i == 128)
        return NULL;
    void *handle = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!handle)
        return NULL;
    pthread_mutex_lock(&tj_ffi_library_lock);
    for (i = 0; i < 128 && tj_ffi_libraries[i].path; ++i) {
        if (!strcmp(tj_ffi_libraries[i].path, path)) {
            void *existing = tj_ffi_libraries[i].handle;
            pthread_mutex_unlock(&tj_ffi_library_lock);
            dlclose(handle);
            return existing;
        }
    }
    char *copy = i < 128 ? tj_libc_strdup(path) : NULL;
    if (copy) {
        tj_ffi_libraries[i].path = copy;
        tj_ffi_libraries[i].handle = handle;
    }
    pthread_mutex_unlock(&tj_ffi_library_lock);
    if (!copy) {
        dlclose(handle);
        return NULL;
    }
    return handle;
}
typedef struct {
    char *library, *symbol;
    void *address;
} TJFFISymbol;
static void tj_ffi_resolve(void *opaque) {
    TJFFISymbol *s = opaque;
    void *lib = tj_ffi_library(s->library);
    if (!lib)
        return;
    dlerror();
    void *address = dlsym(lib, s->symbol);
    if (!dlerror())
        s->address = address;
}
static int tj_ffi_symbol_init(TJFFISymbol *s, V *library, V *symbol) {
    s->library = tj_ffi_text(library);
    s->symbol = tj_ffi_text(symbol);
    return s->library && s->library[0] == '/' && s->symbol && s->symbol[0];
}
static void tj_ffi_symbol_done(TJFFISymbol *s) {
    tj_libc_free(s->library);
    tj_libc_free(s->symbol);
}
V *tj_ffi_symbol(V *library, V *symbol) {
    TJFFISymbol s = {0};
    if (tj_ffi_symbol_init(&s, library, symbol))
        tj_blocking_run(tj_ffi_resolve, &s);
    tj_ffi_symbol_done(&s);
    if (!s.address)
        return tj_ffi_error("FFI library or symbol unavailable");
    return tj_ffi_token(s.address, 0, TJ_FFI_FOREIGN);
}

typedef struct TJFFIType TJFFIType;
typedef struct TJFFIJob TJFFIJob;
typedef struct TJFFIClosure TJFFIClosure;
typedef struct TJFFIAllocation TJFFIAllocation;
struct TJFFIType {
    int kind, count;
    ffi_type *abi;
    ffi_type aggregate;
    TJFFIType **children;
    ffi_type **elements;
    size_t *offsets;
    TJFFIType *next;
};
struct TJFFIAllocation {
    void *data;
    TJFFIAllocation *next;
};
struct TJFFIClosure {
    TJFFIClosure *next;
    TJFFIJob *job;
    TJFFIType *type;
    ffi_cif cif;
    ffi_closure *closure;
    void *entry;
    V *(*handler)(V *);
};
struct TJFFIJob {
    TJFFISymbol symbol;
    ffi_cif cif;
    TJFFIType *types;
    TJFFIAllocation *allocations;
    TJFFIClosure *closures;
    TJFFIType *result_type;
    ffi_type *arg_types[TJ_FFI_MAX_ARGS];
    void *args[TJ_FFI_MAX_ARGS], *result;
    V *pinned[TJ_FFI_MAX_NODES];
    int pin_count, nodes, argc, fixed, ok;
    _Atomic int callback_failed;
    pthread_t thread;
    void **error_root;
};
static void *tj_ffi_memory(TJFFIJob *j, size_t n) {
    if (n > TJ_FFI_MAX_BUFFER)
        return NULL;
    TJFFIAllocation *a = tj_libc_malloc(sizeof(*a));
    if (!a)
        return NULL;
    a->data = tj_libc_calloc(n ? n : 1, 1);
    if (!a->data) {
        tj_libc_free(a);
        return NULL;
    }
    a->next = j->allocations;
    j->allocations = a;
    return a->data;
}
static void tj_ffi_cleanup(TJFFIJob *j) {
    while (j->closures) {
        TJFFIClosure *c = j->closures;
        j->closures = c->next;
        if (c->closure)
            tj_ffi_api.closure_free(c->closure);
    }
    for (int i = 0; i < j->pin_count; ++i)
        --j->pinned[i]->x.ffi.pins;
    while (j->allocations) {
        TJFFIAllocation *a = j->allocations;
        j->allocations = a->next;
        tj_libc_free(a->data);
        tj_libc_free(a);
    }
    tj_ffi_symbol_done(&j->symbol);
}
static TJFFIType *tj_ffi_parse_type(TJFFIJob *j, const char **text, int depth) {
    if (depth > 8 || ++j->nodes > TJ_FFI_MAX_NODES)
        return NULL;
    const char *p = *text;
    const char *start = p;
    while (isalnum((unsigned char)*p) || *p == '_')
        ++p;
    size_t n = p - start;
    const char *names[] = {"void", "i8",  "u8",  "i16", "u16",     "i32",    "u32",     "i64",
                           "u64",  "f32", "f64", "ptr", "cstring", "struct", "callback"};
    int kind = -1;
    for (unsigned k = 0; k < sizeof(names) / sizeof(*names); ++k)
        if (strlen(names[k]) == n && !memcmp(names[k], start, n))
            kind = (int)k;
    if (kind < 0)
        return NULL;
    TJFFIType *t = tj_ffi_memory(j, sizeof(*t));
    if (!t)
        return NULL;
    t->kind = kind;
    if (kind <= TJ_FFI_CSTRING) {
        t->abi = tj_ffi_api.types[kind];
        *text = p;
        return t;
    }
    if (*p++ != '(')
        return NULL;
    TJFFIType *children[TJ_FFI_MAX_ARGS + 1];
    do {
        if (t->count >= TJ_FFI_MAX_ARGS)
            return NULL;
        TJFFIType *child = tj_ffi_parse_type(j, &p, depth + 1);
        if (!child || (child->kind == TJ_FFI_VOID && (kind != TJ_FFI_CALLBACK || t->count != 0)) ||
            child->kind == TJ_FFI_CALLBACK)
            return NULL;
        children[t->count++] = child;
        if (*p == ')')
            break;
        if (*p != ',')
            return NULL;
        ++p;
    } while (1);
    if (*p++ != ')')
        return NULL;
    t->children = tj_ffi_memory(j, (size_t)t->count * sizeof(*t->children));
    t->elements = tj_ffi_memory(j, (size_t)(t->count + 1) * sizeof(*t->elements));
    t->offsets = tj_ffi_memory(j, (size_t)t->count * sizeof(*t->offsets));
    if (!t->children || !t->elements || !t->offsets)
        return NULL;
    for (int i = 0; i < t->count; ++i) {
        t->children[i] = children[i];
        t->elements[i] = children[i]->abi;
    }
    if (kind == TJ_FFI_STRUCT) {
        t->aggregate.type = FFI_TYPE_STRUCT;
        t->aggregate.elements = t->elements;
        t->abi = &t->aggregate;
        ffi_cif probe;
        if (tj_ffi_api.prep(&probe, FFI_DEFAULT_ABI, 0, t->abi, NULL) != FFI_OK ||
            t->abi->size > TJ_FFI_MAX_BUFFER)
            return NULL;
        size_t offset = 0;
        for (int i = 0; i < t->count; ++i) {
            ffi_type *field = t->elements[i];
            if (!field->alignment)
                return NULL;
            offset = (offset + field->alignment - 1) / field->alignment * field->alignment;
            t->offsets[i] = offset;
            offset += field->size;
            if (offset > t->abi->size)
                return NULL;
        }
    } else {
        t->abi = tj_ffi_api.types[TJ_FFI_PTR];
    }
    *text = p;
    return t;
}
static TJFFIType *tj_ffi_type(TJFFIJob *j, V *v) {
    if (!v || v->tag != S || tj_text_has_nul(v) || v->text_len > 4096)
        return NULL;
    const char *p = v->x.s;
    TJFFIType *t = tj_ffi_parse_type(j, &p, 0);
    return t && !*p ? t : NULL;
}
static int tj_ffi_pack(TJFFIJob *, TJFFIType *, V *, void *, int);
static V *tj_ffi_unpack(TJFFIType *t, void *data, int result) {
    switch (t->kind) {
    case TJ_FFI_VOID:
        return tj_null();
    case TJ_FFI_I8:
        return tj_int(result ? (int8_t) * (ffi_sarg *)data : *(int8_t *)data);
    case TJ_FFI_U8:
        return tj_int(result ? (uint8_t) * (ffi_arg *)data : *(uint8_t *)data);
    case TJ_FFI_I16:
        return tj_int(result ? (int16_t) * (ffi_sarg *)data : *(int16_t *)data);
    case TJ_FFI_U16:
        return tj_int(result ? (uint16_t) * (ffi_arg *)data : *(uint16_t *)data);
    case TJ_FFI_I32:
        return tj_int(result ? (int32_t) * (ffi_sarg *)data : *(int32_t *)data);
    case TJ_FFI_U32:
        return tj_int(result ? (uint32_t) * (ffi_arg *)data : *(uint32_t *)data);
    case TJ_FFI_I64:
        return tj_int(*(int64_t *)data);
    case TJ_FFI_U64:
        return tj_int(tj_wrap_i64(*(uint64_t *)data));
    case TJ_FFI_F32:
        return tj_float(*(float *)data);
    case TJ_FFI_F64:
        return tj_float(*(double *)data);
    case TJ_FFI_PTR:
        return tj_ffi_token(*(void **)data, 0, TJ_FFI_FOREIGN);
    case TJ_FFI_CSTRING: {
        char *p = *(char **)data;
        if (!p)
            return tj_null();
        size_t n = strnlen(p, 1048577);
        return n <= 1048576 ? tj_string_n(p, n) : tj_ffi_error("FFI text limit");
    }
    case TJ_FFI_STRUCT: {
        void *roots[1] = {0};
        TJGCFrame frame;
        tj_gc_enter(&frame, roots, 1);
        V *a = roots[0] = tj_array_new_storage(t->count, 0);
        for (int i = 0; i < t->count; ++i) {
            a->x.a.a[i] = tj_ffi_unpack(t->children[i], (unsigned char *)data + t->offsets[i], 0);
            if (tj_has_error())
                break;
        }
        tj_gc_leave(&frame);
        return a;
    }
    default:
        return tj_ffi_error("invalid FFI result type");
    }
}
/* Callback results cannot borrow a TJ string or pointer buffer beyond the
 * enclosing call. Pointers are explicit tokens. No callback may be retained
 * or invoked on another thread. */
static int tj_ffi_callback_result(TJFFIType *t) {
    if (t->kind == TJ_FFI_CSTRING || t->kind == TJ_FFI_CALLBACK)
        return 0;
    if (t->kind == TJ_FFI_STRUCT)
        for (int i = 0; i < t->count; ++i)
            if (!tj_ffi_callback_result(t->children[i]))
                return 0;
    return 1;
}
static void tj_ffi_callback(ffi_cif *cif, void *result, void **args, void *opaque) {
    TJFFIClosure *c = opaque;
    TJFFIJob *j = c->job;
    TJFFIType *t = c->type;
    if (cif->rtype->type != FFI_TYPE_VOID)
        memset(result, 0, cif->rtype->size);
    if (!pthread_equal(j->thread, pthread_self()) || atomic_load(&j->callback_failed)) {
        atomic_store(&j->callback_failed, 1);
        return;
    }
    if (tj_parallel_mode) {
        tj_world_resume();
        tj_rt_lock();
    }
    void *roots[2] = {0};
    TJGCFrame frame;
    tj_gc_enter(&frame, roots, 2);
    V *a = roots[0] = tj_array_new_storage(t->count - 1, 0);
    for (int i = 1; i < t->count; ++i) {
        a->x.a.a[i - 1] = tj_ffi_unpack(t->children[i], args[i - 1], 0);
        if (tj_has_error())
            break;
    }
    if (!tj_has_error()) {
        tj_rt_unlock();
        roots[1] = c->handler(a);
        tj_rt_lock();
        if (!tj_has_error() && t->children[0]->kind != TJ_FFI_VOID &&
            !tj_ffi_pack(j, t->children[0], roots[1], result, 1))
            atomic_store(&j->callback_failed, 1);
    }
    if (tj_has_error()) {
        *j->error_root = tj_take_error();
        atomic_store(&j->callback_failed, 1);
    }
    tj_gc_leave(&frame);
    if (tj_parallel_mode) {
        tj_rt_unlock();
        tj_world_park();
    }
}
static int tj_ffi_pack(TJFFIJob *j, TJFFIType *t, V *v, void *data, int callback_result) {
    if (!v)
        return 0;
    if (t->kind >= TJ_FFI_I8 && t->kind <= TJ_FFI_U64) {
        if (v->tag != I)
            return 0;
        int64_t x = v->x.i;
        switch (t->kind) {
        case TJ_FFI_I8:
            if (x < INT8_MIN || x > INT8_MAX)
                return 0;
            *(int8_t *)data = x;
            break;
        case TJ_FFI_U8:
            if (x < 0 || x > UINT8_MAX)
                return 0;
            *(uint8_t *)data = x;
            break;
        case TJ_FFI_I16:
            if (x < INT16_MIN || x > INT16_MAX)
                return 0;
            *(int16_t *)data = x;
            break;
        case TJ_FFI_U16:
            if (x < 0 || x > UINT16_MAX)
                return 0;
            *(uint16_t *)data = x;
            break;
        case TJ_FFI_I32:
            if (x < INT32_MIN || x > INT32_MAX)
                return 0;
            *(int32_t *)data = x;
            break;
        case TJ_FFI_U32:
            if (x < 0 || x > UINT32_MAX)
                return 0;
            *(uint32_t *)data = x;
            break;
        case TJ_FFI_I64:
            *(int64_t *)data = x;
            break;
        case TJ_FFI_U64:
            *(uint64_t *)data = (uint64_t)x;
            break;
        }
        return 1;
    }
    if (t->kind == TJ_FFI_F32 || t->kind == TJ_FFI_F64) {
        if (v->tag != F)
            return 0;
        if (t->kind == TJ_FFI_F32)
            *(float *)data = (float)v->x.f;
        else
            *(double *)data = v->x.f;
        return 1;
    }
    if (t->kind == TJ_FFI_PTR) {
        if (v->tag == N) {
            *(void **)data = NULL;
            return 1;
        }
        if (!tj_ffi_valid_pointer(v))
            return 0;
        if (v->x.ffi.kind == TJ_FFI_OWNED) {
            /* Callback-produced buffers cannot be pinned by an unmanaged
             * job without retaining a new traced reference. */
            if (callback_result || j->pin_count >= TJ_FFI_MAX_NODES)
                return 0;
            ++v->x.ffi.pins;
            j->error_root[1 + j->pin_count] = v;
            j->pinned[j->pin_count++] = v;
        }
        *(void **)data = v->x.ffi.address;
        return 1;
    }
    if (t->kind == TJ_FFI_CSTRING) {
        if (callback_result || v->tag != S || tj_text_has_nul(v) || v->text_len > 1048576)
            return 0;
        char *s = tj_ffi_memory(j, v->text_len + 1);
        if (!s)
            return 0;
        memcpy(s, v->x.s, v->text_len);
        *(char **)data = s;
        return 1;
    }
    if (t->kind == TJ_FFI_STRUCT) {
        if (v->tag != A || v->x.a.n != t->count)
            return 0;
        for (int i = 0; i < t->count; ++i) {
            V scratch = {0};
            if (!tj_ffi_pack(j, t->children[i], tj_array_view(&v->x.a, i, &scratch),
                             (unsigned char *)data + t->offsets[i], callback_result))
                return 0;
        }
        return 1;
    }
    if (t->kind == TJ_FFI_CALLBACK) {
        if (callback_result || v->tag != TJ_FFI_TOKEN || v->x.ffi.kind != TJ_FFI_HANDLER ||
            tj_running_fiber || !tj_ffi_callback_result(t->children[0]) ||
            !tj_ffi_api.closure_alloc || !tj_ffi_api.prep_closure || !tj_ffi_api.closure_free)
            return 0;
        TJFFIClosure *c = tj_ffi_memory(j, sizeof(*c));
        if (!c)
            return 0;
        c->next = j->closures;
        j->closures = c;
        c->job = j;
        c->type = t;
        c->handler = v->x.ffi.address;
        if (tj_ffi_api.prep(&c->cif, FFI_DEFAULT_ABI, (unsigned)(t->count - 1), t->elements[0],
                            t->elements + 1) != FFI_OK)
            return 0;
        c->closure = tj_ffi_api.closure_alloc(sizeof(ffi_closure), &c->entry);
        if (!c->closure ||
            tj_ffi_api.prep_closure(c->closure, &c->cif, tj_ffi_callback, c, c->entry) != FFI_OK)
            return 0;
        *(void **)data = c->entry;
        return 1;
    }
    return 0;
}
static void tj_ffi_execute(void *opaque) {
    TJFFIJob *j = opaque;
    if (!j->symbol.address)
        tj_ffi_resolve(&j->symbol);
    if (!j->symbol.address)
        return;
    j->thread = pthread_self();
    tj_ffi_api.call(&j->cif, FFI_FN(j->symbol.address), j->result, j->args);
    j->ok = 1;
}
static V *tj_ffi_invoke(V *library, V *symbol, V *pointer, V *signature, V *args) {
    pthread_once(&tj_ffi_once, tj_ffi_init);
    if (!tj_ffi_api.library)
        return tj_ffi_error("libffi runtime unavailable");
    TJFFIJob j = {.fixed = -1};
    atomic_init(&j.callback_failed, 0);
    void *roots[TJ_FFI_MAX_NODES + 1] = {0};
    TJGCFrame frame;
    tj_gc_enter(&frame, roots, TJ_FFI_MAX_NODES + 1);
    j.error_root = roots;
    const char *error = "invalid FFI signature or argument";
    V *out = NULL;
    if (pointer) {
        if (!tj_ffi_valid_pointer(pointer) || !pointer->x.ffi.address)
            goto done;
        if (pointer->x.ffi.kind == TJ_FFI_OWNED) {
            ++pointer->x.ffi.pins;
            roots[1 + j.pin_count] = pointer;
            j.pinned[j.pin_count++] = pointer;
        }
        j.symbol.address = pointer->x.ffi.address;
    } else if (!tj_ffi_symbol_init(&j.symbol, library, symbol)) {
        goto done;
    }
    if (!signature || signature->tag != A || !args || args->tag != A ||
        args->x.a.n > TJ_FFI_MAX_ARGS || signature->x.a.n < 1 || signature->x.a.n > args->x.a.n + 2)
        goto done;
    V scratch = {0};
    j.result_type = tj_ffi_type(&j, tj_array_view(&signature->x.a, 0, &scratch));
    if (!j.result_type || j.result_type->kind == TJ_FFI_CALLBACK)
        goto done;
    for (int i = 1; i < signature->x.a.n; ++i) {
        V ts = {0}, as = {0};
        V *descriptor = tj_array_view(&signature->x.a, i, &ts);
        if (descriptor && descriptor->tag == S && descriptor->text_len == 3 &&
            !memcmp(descriptor->x.s, "...", 3)) {
            if (j.fixed >= 0 || !j.argc)
                goto done;
            j.fixed = j.argc;
            continue;
        }
        if (j.argc >= args->x.a.n)
            goto done;
        TJFFIType *type = tj_ffi_type(&j, descriptor);
        if (!type || type->kind == TJ_FFI_VOID ||
            (j.fixed >= 0 &&
             (type->kind == TJ_FFI_F32 || (type->kind >= TJ_FFI_I8 && type->kind <= TJ_FFI_U16))))
            goto done;
        j.arg_types[j.argc] = type->abi;
        j.args[j.argc] = tj_ffi_memory(&j, type->abi->size);
        if (!j.args[j.argc] ||
            !tj_ffi_pack(&j, type, tj_array_view(&args->x.a, j.argc, &as), j.args[j.argc], 0))
            goto done;
        ++j.argc;
    }
    if (j.argc != args->x.a.n || (j.fixed >= 0 && j.fixed == j.argc))
        goto done;
    ffi_status status = j.fixed < 0 ? tj_ffi_api.prep(&j.cif, FFI_DEFAULT_ABI, j.argc,
                                                      j.result_type->abi, j.arg_types)
                                    : tj_ffi_api.prep_var(&j.cif, FFI_DEFAULT_ABI, j.fixed, j.argc,
                                                          j.result_type->abi, j.arg_types);
    if (status != FFI_OK)
        goto done;
    size_t n = j.result_type->abi->size;
    j.result = tj_ffi_memory(&j, n > sizeof(ffi_arg) ? n : sizeof(ffi_arg));
    if (!j.result)
        goto done;
    error = "FFI library or symbol unavailable";
    if (j.closures) {
        /* Native callbacks reenter this exact mutator. Never dispatch the
         * external invocation to a blocking worker or migrate its C stack. */
        if (tj_parallel_mode) {
            tj_rt_unlock();
            tj_world_park();
        }
        tj_ffi_execute(&j);
        if (tj_parallel_mode) {
            tj_world_resume();
            tj_rt_lock();
        }
    } else {
        tj_blocking_run(tj_ffi_execute, &j);
    }
    if (atomic_load(&j.callback_failed)) {
        error = "FFI callback failed or invoked on a foreign thread";
        goto done;
    }
    if (j.ok)
        out = tj_ffi_unpack(j.result_type, j.result, 1);
done:
    tj_ffi_cleanup(&j);
    if (roots[0])
        out = tj_throw(roots[0]);
    else if (!out)
        out = tj_ffi_error(error);
    tj_gc_leave(&frame);
    return out;
}
V *tj_ffi_call(V *library, V *symbol, V *signature, V *args) {
    return tj_ffi_invoke(library, symbol, NULL, signature, args);
}
V *tj_ffi_call_ptr(V *pointer, V *signature, V *args) {
    if (!pointer)
        return tj_ffi_error("invalid FFI pointer");
    return tj_ffi_invoke(NULL, NULL, pointer, signature, args);
}

V *tj_ffi_field(V *aggregate, V *index) {
    if (!aggregate || aggregate->tag != A || !index || index->tag != I || index->x.i < 0 ||
        index->x.i >= aggregate->x.a.n)
        return tj_ffi_error("invalid FFI aggregate index");
    return tj_index(aggregate, index);
}
