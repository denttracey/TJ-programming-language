#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int64_t count = strtoll(argv[1], NULL, 10), sum = 0;
    for (int64_t i = 0; i < count; ++i) sum += i / 7 + i % 13 - i / 31;
    printf("%" PRId64 "\n", sum);
    return 0;
}
