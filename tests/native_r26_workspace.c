#include "../runtime/tj_runtime.c"
#include "tj_test_require.h"
static void *exercise(void *arg) {
    uint32_t id = (uint32_t)(uintptr_t)arg;
    uint32_t *first = tj_graph_buffer(0, 256);
    TJ_TEST_REQUIRE(first);
    for (unsigned i = 0; i < 1000; i++) {
        uint32_t *a = tj_graph_buffer(0, 256);
        TJ_TEST_REQUIRE(a == first && !a[255]);
        a[255] = id;
        uint32_t *b = tj_graph_buffer(1, 256);
        TJ_TEST_REQUIRE(b && a != b && !b[0]);
        b[0] = id;
        sched_yield();
        TJ_TEST_REQUIRE(a[255] == id && b[0] == id);
    }
    void *large = tj_graph_buffer(0, 262145);
    TJ_TEST_REQUIRE(large && large != first);
    tj_graph_release(large, 262145);
    return NULL;
}
int main(void) {
    pthread_t threads[4];
    for (uintptr_t i = 0; i < 4; i++)
        TJ_TEST_REQUIRE(!pthread_create(&threads[i], NULL, exercise, (void *)(i+1)));
    for (int i = 0; i < 4; i++)
        TJ_TEST_REQUIRE(!pthread_join(threads[i], NULL));
    puts("4 workers, 4000 reuse cycles and oversized releases PASS");
}
