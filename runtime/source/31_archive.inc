/* Archive path validation and incremental checksums used by the native codecs. */
static int tj_archive_reserved_name(const unsigned char *name, size_t size) {
    size_t stem = 0;
    while (stem < size && name[stem] != '.')
        stem++;
    while (stem && name[stem - 1] == ' ')
        stem--;
    char word[5] = {0};
    if (stem < 3 || stem > sizeof word)
        return 0;
    for (size_t i = 0; i < 3; i++) {
        unsigned char c = name[i];
        word[i] = c >= 'A' && c <= 'Z' ? (char)(c + 32) : (char)c;
    }
    if (stem == 3)
        return !strcmp(word, "con") || !strcmp(word, "prn") || !strcmp(word, "aux") ||
               !strcmp(word, "nul");
    if (strcmp(word, "com") && strcmp(word, "lpt"))
        return 0;
    if (stem == 4)
        return name[3] >= '1' && name[3] <= '9';
    return name[3] == 0xc2 && (name[4] == 0xb9 || name[4] == 0xb2 || name[4] == 0xb3);
}

V *tj_archive_member_name(V *path, V *directory) {
    if (!path || path->tag != S || !directory || directory->tag != B || !path->text_len ||
        path->text_len > 4096)
        return tj_throw(tj_string("invalid archive entry name length"));
    const unsigned char *bytes = (const unsigned char *)path->x.s;
    size_t length = path->text_len;
    if (directory->x.b && bytes[length - 1] == '/')
        length--;
    for (size_t offset = 0, start = 0; offset <= length;) {
        if (offset == length || bytes[offset] == '/') {
            size_t size = offset - start;
            if (!size || bytes[offset - 1] == '.' || bytes[offset - 1] == ' ' ||
                tj_archive_reserved_name(bytes + start, size))
                return tj_throw(tj_string("Invalid or nonportable archive path component."));
            start = ++offset;
            continue;
        }
        unsigned char byte = bytes[offset];
        if (byte < 32 || byte == 127 || strchr(":\\<>\x22|?*", byte))
            return tj_throw(tj_string("Invalid or nonportable archive path character."));
        size_t width = tj_utf8_width(bytes + offset, length - offset);
        if (width == 1 && byte >= 128)
            return tj_throw(tj_string("Invalid UTF-8 in archive path."));
        offset += width;
    }
    return length == path->text_len ? path : tj_string_copy(path->x.s, length);
}

static unsigned tj_archive_combining_class(uint32_t code) {
    size_t lo = 0, hi = TJ_COUNT(tj_archive_classes);
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (tj_archive_classes[mid].code < code)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo < TJ_COUNT(tj_archive_classes) && tj_archive_classes[lo].code == code
               ? tj_archive_classes[lo].combining
               : 0;
}

typedef struct {
    uint32_t code;
    unsigned combining;
} TJArchiveScalar;

static void tj_archive_append_scalar(TJArchiveScalar *out, size_t *count, uint32_t code) {
    unsigned combining = tj_archive_combining_class(code);
    size_t i = (*count)++;
    while (i > 0 && combining && out[i - 1].combining > combining) {
        out[i] = out[i - 1];
        i--;
    }
    out[i] = (TJArchiveScalar){code, combining};
}

static void tj_archive_expand(TJArchiveScalar *out, size_t *used, uint32_t code,
                              const TJArchiveMap *map, size_t count, const uint32_t *values) {
    if (code >= 0xac00 && code <= 0xd7a3) {
        uint32_t syllable = code - 0xac00;
        tj_archive_append_scalar(out, used, 0x1100 + syllable / 588);
        tj_archive_append_scalar(out, used, 0x1161 + syllable % 588 / 28);
        if (syllable % 28)
            tj_archive_append_scalar(out, used, 0x11a7 + syllable % 28);
        return;
    }
    size_t lo = 0, hi = count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (map[mid].code < code)
            lo = mid + 1;
        else
            hi = mid;
    }
    if (lo == count || map[lo].code != code) {
        tj_archive_append_scalar(out, used, code);
    } else {
        for (size_t i = 0; i < map[lo].count; i++)
            tj_archive_append_scalar(out, used, values[map[lo].offset + i]);
    }
}

static void tj_archive_utf8(char *out, size_t *size, uint32_t code) {
    if (code < 128) {
        out[(*size)++] = (char)code;
        return;
    }
    unsigned width = code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
    size_t start = *size;
    *size += width;
    for (size_t i = *size - 1; i > start; i--) {
        out[i] = (char)(0x80 | (code & 63));
        code >>= 6;
    }
    out[start] = (char)((0xffu << (8 - width)) | code);
}

/* Unicode canonical caseless comparison: NFD, full case fold, and NFD again. */
V *tj_archive_path_key(V *path) {
    if (!path || path->tag != S || path->text_len > 4096)
        return tj_throw(tj_string("Invalid archive path key."));
    size_t length = path->text_len;
    const unsigned char *p = (const unsigned char *)path->x.s;
    char ascii[4096];
    size_t i = 0;
    for (; i < length && p[i] < 128; i++)
        ascii[i] = p[i] >= 'A' && p[i] <= 'Z' ? (char)(p[i] + 32) : (char)p[i];
    if (i == length)
        return memcmp(ascii, p, length) ? tj_string_copy(ascii, length) : path;

    /* Both generated tables have at most four output scalars per input scalar. */
    TJArchiveScalar *nfd = tj_libc_malloc(4 * length * sizeof(*nfd));
    TJArchiveScalar *fold = tj_libc_malloc(16 * length * sizeof(*fold));
    char *utf8 = tj_libc_malloc(64 * length);
    if (!nfd || !fold || !utf8) {
        tj_libc_free(nfd);
        tj_libc_free(fold);
        tj_libc_free(utf8);
        return tj_throw(tj_string("Archive path normalization allocation failed."));
    }
    size_t decoded = 0, folded = 0, written = 0;
    for (i = 0; i < length;) {
        size_t width;
        uint32_t code = tj_utf8_code(p + i, length - i, &width);
        tj_archive_expand(nfd, &decoded, code, tj_archive_nfd, TJ_COUNT(tj_archive_nfd),
                          tj_archive_nfd_values);
        i += width;
    }
    for (i = 0; i < decoded; i++)
        tj_archive_expand(fold, &folded, nfd[i].code, tj_archive_fold, TJ_COUNT(tj_archive_fold),
                          tj_archive_fold_values);
    for (i = 0; i < folded; i++)
        tj_archive_utf8(utf8, &written, fold[i].code);
    V *key = tj_string_copy(utf8, written);
    tj_libc_free(nfd);
    tj_libc_free(fold);
    tj_libc_free(utf8);
    return key;
}

static int tj_archive_byte_span(V *data, V *offset, V *count) {
    return data && data->tag == Y && offset && offset->tag == I && offset->x.i >= 0 && count &&
           count->tag == I && count->x.i >= 0 && (uint64_t)offset->x.i <= data->x.bytes.n &&
           (uint64_t)count->x.i <= data->x.bytes.n - (size_t)offset->x.i;
}

V *tj_archive_byte_sum(V *data, V *offset, V *count) {
    if (!tj_archive_byte_span(data, offset, count))
        return tj_throw(tj_string("Invalid archive byte span."));
    uint64_t sum = 0;
    for (size_t i = 0; i < (size_t)count->x.i; i++)
        sum += data->x.bytes.p[offset->x.i + i];
    return tj_int((long long)sum);
}

V *tj_archive_match_length(V *data, V *left, V *right, V *count) {
    if (!tj_archive_byte_span(data, left, count) || !tj_archive_byte_span(data, right, count))
        return tj_throw(tj_string("Invalid archive match range."));
    size_t n = (size_t)count->x.i, i = 0;
    const unsigned char *a = data->x.bytes.p + left->x.i;
    const unsigned char *b = data->x.bytes.p + right->x.i;
    while (i < n && a[i] == b[i])
        i++;
    return tj_int((long long)i);
}

/* A back-reference can overlap the bytes it appends. Copy one seed span,
 * then double the available prefix without reading unwritten memory. */
V *tj_archive_copy_match(V *buffer, V *back, V *count) {
    if (!buffer || buffer->tag != Z || !back || back->tag != I || back->x.i <= 0 ||
        (uint64_t)back->x.i > buffer->x.bytes.n || !tj_buffer_size(count) ||
        (size_t)count->x.i > TJ_BYTEARRAY_LIMIT - buffer->x.bytes.n)
        return tj_buffer_error();
    size_t at = buffer->x.bytes.n, n = (size_t)count->x.i, distance = (size_t)back->x.i;
    if (n == 0)
        return tj_bool(1);
    if (!tj_buffer_reserve(buffer, at + n))
        return tj_buffer_error();
    unsigned char *p = buffer->x.bytes.p;
    size_t written = n < distance ? n : distance;
    memcpy(p + at, p + at - distance, written);
    while (written < n) {
        size_t step = n - written < written ? n - written : written;
        memcpy(p + at + written, p + at, step);
        written += step;
    }
    buffer->x.bytes.n = at + n;
    return tj_bool(1);
}

/* The alphabet is at most 256 bytes. Move a byte or indexed entry to the
 * front in place, returning its old rank or the selected value. */
V *tj_archive_move_to_front(V *alphabet, V *entry, V *by_index) {
    if (!alphabet || alphabet->tag != Z || alphabet->x.bytes.n > 256 || !entry || entry->tag != I ||
        entry->x.i < 0 || entry->x.i > 255 || !by_index || by_index->tag != B)
        return tj_buffer_error();
    unsigned char *p = alphabet->x.bytes.p;
    size_t at = (size_t)entry->x.i;
    if (by_index->x.b) {
        if (at >= alphabet->x.bytes.n)
            return tj_buffer_error();
    } else {
        const unsigned char *match = memchr(p, (int)at, alphabet->x.bytes.n);
        if (!match)
            return tj_buffer_error();
        at = (size_t)(match - p);
    }
    unsigned char byte = p[at];
    if (at) {
        memmove(p + 1, p, at);
        p[0] = byte;
    }
    return tj_int(by_index->x.b ? byte : (long long)at);
}

static uint32_t tj_archive_crc_table[256], tj_archive_bzip_crc_table[256];
static pthread_once_t tj_archive_crc_once = PTHREAD_ONCE_INIT;
static void tj_archive_init_crc(void) {
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t remainder = i;
        for (unsigned bit = 0; bit < 8; bit++)
            remainder = (remainder >> 1) ^ ((remainder & 1) ? UINT32_C(0xedb88320) : 0);
        tj_archive_crc_table[i] = remainder;
        remainder = i << 24;
        for (unsigned bit = 0; bit < 8; bit++)
            remainder = (remainder << 1) ^ ((remainder >> 31) ? UINT32_C(0x04c11db7) : 0);
        tj_archive_bzip_crc_table[i] = remainder;
    }
}

V *tj_archive_crc32(V *data, V *offset, V *count, V *seed) {
    if (!data || data->tag != Y || !offset || offset->tag != I || offset->x.i < 0 || !count ||
        count->tag != I || count->x.i < 0 || !seed || seed->tag != I ||
        (uint64_t)offset->x.i > data->x.bytes.n ||
        (uint64_t)count->x.i > data->x.bytes.n - (size_t)offset->x.i)
        return tj_throw(tj_string("Invalid CRC-32 input range."));
    pthread_once(&tj_archive_crc_once, tj_archive_init_crc);
    uint32_t crc = ~(uint32_t)seed->x.i;
    const unsigned char *bytes = data->x.bytes.p + offset->x.i;
    for (size_t i = 0; i < (size_t)count->x.i; i++)
        crc = (crc >> 8) ^ tj_archive_crc_table[(crc ^ bytes[i]) & 255];
    return tj_int(~crc);
}

V *tj_archive_bzip_crc(V *data) {
    if (!data || data->tag != Y)
        return tj_throw(tj_string("Invalid bzip2 CRC input."));
    pthread_once(&tj_archive_crc_once, tj_archive_init_crc);
    uint32_t crc = UINT32_MAX;
    for (size_t i = 0; i < data->x.bytes.n; i++)
        crc = (crc << 8) ^ tj_archive_bzip_crc_table[(crc >> 24) ^ data->x.bytes.p[i]];
    return tj_int(~crc);
}

/* Archive inputs are user-selected paths. Resolve each component through its
 * open parent and keep the final descriptor for reading and validation. */
static int tj_archive_open_path(const char *path) {
    int fd = open(*path == '/' ? "/" : ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd < 0)
        return -1;
#ifdef __APPLE__
    /* macOS presents these system paths as aliases for /private directories. */
    if (!strncmp(path, "/tmp/", 5) || !strcmp(path, "/tmp") || !strncmp(path, "/var/", 5) ||
        !strcmp(path, "/var") || !strncmp(path, "/etc/", 5) || !strcmp(path, "/etc")) {
        close(fd);
        fd = open("/private", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (fd < 0)
            return -1;
    }
#endif
    while (*path) {
        while (*path == '/')
            path++;
        if (!*path)
            break;
        size_t size = strcspn(path, "/");
        if (size > NAME_MAX) {
            close(fd);
            return -1;
        }
        char component[NAME_MAX + 1];
        memcpy(component, path, size);
        component[size] = 0;
        path += size;
        while (*path == '/')
            path++;
        int flags = O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK;
        if (*path)
            flags |= O_DIRECTORY;
        int child = openat(fd, component, flags);
        close(fd);
        if (child < 0)
            return -1;
        fd = child;
    }
    return fd;
}

V *tj_archive_open_input(V *path) {
    if (!path || path->tag != S || !path->text_len || tj_text_has_nul(path))
        return tj_throw(tj_string("Invalid archive input path."));
    int fd = tj_archive_open_path(path->x.s);
    struct stat st;
    if (fd < 0)
        return tj_throw(tj_string("Cannot open archive input. Check for links or permissions."));
    if (fstat(fd, &st) || !S_ISREG(st.st_mode)) {
        close(fd);
        return tj_throw(tj_string("Archive input is not a regular file."));
    }
    long long handle = tj_db_register(fd);
    if (handle < 0) {
        close(fd);
        return tj_throw(tj_string("Could not register archive input."));
    }
    return tj_int(handle);
}

V *tj_archive_input_stamp(V *handle) {
    size_t slot;
    struct stat st;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0)
        return tj_throw(tj_string("Cannot inspect archive input."));
    int rc = fstat(fd, &st);
    tj_db_release(slot);
    if (rc)
        return tj_throw(tj_string("Cannot inspect archive input."));
#ifdef __APPLE__
    long modified = st.st_mtimespec.tv_nsec, changed = st.st_ctimespec.tv_nsec;
#else
    long modified = st.st_mtim.tv_nsec, changed = st.st_ctim.tv_nsec;
#endif
    char stamp[256];
    snprintf(stamp, sizeof stamp, "%lld:%lld:%lld:%ld:%lld:%ld", (long long)st.st_ino,
             (long long)st.st_size, (long long)st.st_mtime, modified, (long long)st.st_ctime,
             changed);
    return tj_string(stamp);
}

static int tj_archive_compare_name(const void *a, const void *b) {
    return strcmp(*(char *const *)a, *(char *const *)b);
}

V *tj_archive_path_kind(V *path) {
    if (!path || path->tag != S || !path->text_len || tj_text_has_nul(path))
        return tj_throw(tj_string("Invalid archive input path."));
    int fd = tj_archive_open_path(path->x.s);
    struct stat st;
    if (fd < 0)
        return tj_throw(tj_string("Cannot open archive input. Check for links or permissions."));
    int rc = fstat(fd, &st);
    close(fd);
    if (!rc && S_ISREG(st.st_mode))
        return tj_int(1);
    if (!rc && S_ISDIR(st.st_mode))
        return tj_int(2);
    return tj_throw(tj_string("Archive input is a special file."));
}

/* Stored timestamps use UTC so the same input has the same ZIP header in
 * every process timezone. The DOS fields are clamped to the format range. */
V *tj_archive_source_metadata(V *path) {
    if (!path || path->tag != S || !path->text_len || tj_text_has_nul(path))
        return tj_throw(tj_string("Invalid archive input path."));
    int fd = tj_archive_open_path(path->x.s);
    if (fd < 0)
        return tj_throw(tj_string("Cannot open archive input."));
    struct stat st;
    int rc = fstat(fd, &st);
    close(fd);
    if (rc || (!S_ISREG(st.st_mode) && !S_ISDIR(st.st_mode)))
        return tj_throw(tj_string("Cannot read archive input metadata."));
    struct tm utc;
    unsigned date = 33, clock = 0;
    time_t modified = st.st_mtime;
    if (gmtime_r(&modified, &utc) && utc.tm_year >= 80) {
        if (utc.tm_year > 207) {
            date = 127u << 9 | 12u << 5 | 31u;
            clock = 23u << 11 | 59u << 5 | 29u;
        } else {
            date = (unsigned)(utc.tm_year - 80) << 9 | (unsigned)(utc.tm_mon + 1) << 5 |
                   (unsigned)utc.tm_mday;
            clock =
                (unsigned)utc.tm_hour << 11 | (unsigned)utc.tm_min << 5 | (unsigned)utc.tm_sec / 2;
        }
    }
    char fields[160];
    snprintf(fields, sizeof fields, "%lld:%u:%u:%u:%u:%u", (long long)modified,
             (unsigned)(st.st_mode & 0777), (unsigned)st.st_uid, (unsigned)st.st_gid, date, clock);
    return tj_string(fields);
}

V *tj_archive_directory_names(V *path) {
    if (!path || path->tag != S || !path->text_len || tj_text_has_nul(path))
        return tj_throw(tj_string("Invalid archive directory."));
    int fd = tj_archive_open_path(path->x.s);
    if (fd < 0)
        return tj_throw(tj_string("Cannot open archive directory."));
    DIR *dir = fdopendir(fd);
    if (!dir) {
        close(fd);
        return tj_throw(tj_string("Cannot read archive directory."));
    }
    char **names = NULL;
    size_t count = 0, capacity = 0;
    int bad = 0;
    while (!bad) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (!entry) {
            bad = errno != 0;
            break;
        }
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, ".."))
            continue;
        if (count == capacity) {
            size_t next = capacity ? capacity * 2 : 32;
            if (next > INT_MAX || next > SIZE_MAX / sizeof(*names)) {
                bad = 1;
                break;
            }
            char **grown = tj_libc_realloc(names, next * sizeof(*names));
            if (!grown) {
                bad = 1;
                break;
            }
            names = grown;
            capacity = next;
        }
        char *name = tj_libc_strdup(entry->d_name);
        if (!name) {
            bad = 1;
            break;
        }
        names[count++] = name;
    }
    closedir(dir);
    TJGCFrame frame;
    void *roots[2] = {NULL, NULL};
    tj_gc_enter(&frame, roots, 2);
    if (!bad) {
        if (count > 1)
            qsort(names, count, sizeof(*names), tj_archive_compare_name);
        roots[0] = make(A);
    }
    for (size_t i = 0; i < count; i++) {
        if (!bad) {
            roots[1] = tj_string(names[i]);
            tj_push(roots[0], roots[1]);
        }
        tj_libc_free(names[i]);
    }
    tj_libc_free(names);
    V *result = roots[0];
    tj_gc_leave(&frame);
    return bad ? tj_throw(tj_string("Cannot list archive directory.")) : result;
}

V *tj_archive_crc64(V *data, V *seed) {
    if (!data || data->tag != Y || !seed || seed->tag != Y || seed->x.bytes.n != 8)
        return tj_throw(tj_string("Invalid CRC-64 input."));
    uint64_t value = 0;
    for (size_t i = 0; i < 8; i++)
        value |= (uint64_t)seed->x.bytes.p[i] << (8 * i);
    value = ~value;
    for (size_t i = 0; i < data->x.bytes.n; i++) {
        value ^= data->x.bytes.p[i];
        for (unsigned bit = 0; bit < 8; bit++)
            value = (value >> 1) ^ ((value & 1) ? UINT64_C(0xc96c5795d7870f42) : 0);
    }
    value = ~value;
    unsigned char result[8];
    for (size_t i = 0; i < 8; i++)
        result[i] = (unsigned char)(value >> (8 * i));
    return tj_bytes_copy(result, sizeof result);
}

V *tj_archive_publish(V *handle, V *temporary, V *destination) {
    if (!temporary || !destination || temporary->tag != S || destination->tag != S ||
        tj_text_has_nul(temporary) || tj_text_has_nul(destination))
        return tj_throw(tj_string("Invalid archive output path."));
    size_t slot;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0)
        return tj_throw(tj_string("Invalid archive output handle."));
    struct stat opened, named;
    int ok = !fstat(fd, &opened) && !lstat(temporary->x.s, &named) && S_ISREG(named.st_mode) &&
             opened.st_dev == named.st_dev && opened.st_ino == named.st_ino &&
             !link(temporary->x.s, destination->x.s);
    tj_db_release(slot);
    if (!ok)
        return tj_throw(tj_string("Could not publish archive. Choose an unused output name."));
    return tj_null();
}

V *tj_archive_remove_directory(V *path) {
    if (!path || path->tag != S || !path->text_len || tj_text_has_nul(path))
        return tj_bool(0);
    return tj_bool(rmdir(path->x.s) == 0);
}
