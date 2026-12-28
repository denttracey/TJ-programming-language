#ifndef TJ_TEST_REQUIRE_H
#define TJ_TEST_REQUIRE_H

#include <stdio.h>
#include <stdlib.h>

/* Always evaluated, even under -DNDEBUG, unlike assert(). */
#define TJ_TEST_REQUIRE(cond)                                                                    \
    do {                                                                                         \
        if (!(cond)) {                                                                           \
            fprintf(stderr, "%s:%d: requirement failed: %s\n", __FILE__, __LINE__, #cond);       \
            abort();                                                                             \
        }                                                                                        \
    } while (0)

#endif
