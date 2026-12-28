/* Bounded, trusted local PNG/JPEG input. No filesystem path from network data. */
#ifndef TJ_GUI_IMAGE_INPUT_H
#define TJ_GUI_IMAGE_INPUT_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#define TJ_IMAGE_LIMIT (8u * 1024u * 1024u)
#define TJ_IMAGE_DIM 1024
static uint32_t tj_img_be32(const unsigned char *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}
static int tj_img_dimensions(const unsigned char *p, size_t n, int *w, int *h) {
    if (n >= 33 && !memcmp(p, "\x89PNG\r\n\x1a\n", 8) && tj_img_be32(p + 8) == 13 &&
        !memcmp(p + 12, "IHDR", 4)) {
        uint32_t x = tj_img_be32(p + 16), y = tj_img_be32(p + 20);
        if (!x || !y || x > TJ_IMAGE_DIM || y > TJ_IMAGE_DIM)
            return 0;
        /* Require complete static PNG framing before invoking a decoder. */
        size_t i = 8;
        int seen_data = 0;
        while (n - i >= 12) {
            uint32_t len = tj_img_be32(p + i);
            if (len > n - i - 12)
                return 0;
            const unsigned char *type = p + i + 4;
            if (!memcmp(type, "acTL", 4) || (!memcmp(type, "IHDR", 4) && i != 8))
                return 0;
            if (!memcmp(type, "IDAT", 4))
                seen_data = 1;
            if (!memcmp(type, "IEND", 4)) {
                if (len || !seen_data || i + 12 != n)
                    return 0;
                *w = (int)x;
                *h = (int)y;
                return 1;
            }
            i += 12 + (size_t)len;
        }
        return 0;
    }
    if (n < 4 || p[0] != 0xff || p[1] != 0xd8 || p[n - 2] != 0xff || p[n - 1] != 0xd9)
        return 0;
    size_t i = 2;
    while (i < n) {
        if (p[i++] != 0xff)
            return 0;
        while (i < n && p[i] == 0xff)
            i++;
        if (i >= n)
            return 0;
        unsigned m = p[i++];
        if (m == 0xda || m == 0xd9 || m == 0x00 || m == 0xd8 || m == 0x01 ||
            (m >= 0xd0 && m <= 0xd7))
            return 0;
        if (n - i < 2)
            return 0;
        size_t size = ((unsigned)p[i] << 8) | p[i + 1];
        if (size < 2 || size > n - i)
            return 0;
        if (m == 0xc0 || m == 0xc1 || m == 0xc2) {
            if (size < 8)
                return 0;
            int y = (p[i + 3] << 8) | p[i + 4], x = (p[i + 5] << 8) | p[i + 6];
            if (!x || !y || x > TJ_IMAGE_DIM || y > TJ_IMAGE_DIM)
                return 0;
            *w = x;
            *h = y;
            return 2;
        }
        i += size;
    }
    return 0;
}
#ifndef TJ_IMAGE_DIMENSIONS_ONLY
static unsigned char *tj_img_read(const char *path, size_t *n, int *w, int *h, int *kind) {
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return NULL;
    struct stat st;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size < 4 || st.st_size > TJ_IMAGE_LIMIT) {
        close(fd);
        return NULL;
    }
    size_t size = (size_t)st.st_size;
    unsigned char *p = malloc(size);
    if (!p) {
        close(fd);
        return NULL;
    }
    size_t done = 0;
    while (done < size) {
        ssize_t k = read(fd, p + done, size - done);
        if (k <= 0) {
            free(p);
            close(fd);
            return NULL;
        }
        done += (size_t)k;
    }
    unsigned char extra;
    ssize_t more = read(fd, &extra, 1);
    close(fd);
    if (more != 0 || !(*kind = tj_img_dimensions(p, size, w, h))) {
        free(p);
        return NULL;
    }
    *n = size;
    return p;
}
#endif
#endif
