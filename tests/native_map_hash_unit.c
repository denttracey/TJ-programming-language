/* Verify SipHash reference vectors and deletion, ordered compaction and capacity reclamation. */
#include "../runtime/tj_runtime.c"
static void require(int yes, const char *why) {
    if (!yes) {
        fprintf(stderr, "map hash: %s\n", why);
        exit(1);
    }
}
int main(void) {
    const uint64_t k0 = UINT64_C(0x0706050403020100), k1 = UINT64_C(0x0f0e0d0c0b0a0908);
    unsigned char data[16];
    for (unsigned i = 0; i < sizeof data; i++)
        data[i] = i;
    require(tj_siphash24(data, 0, k0, k1) == UINT64_C(0x726fdb47dd0e0e31), "empty vector");
    require(tj_siphash24(data, 1, k0, k1) == UINT64_C(0x74f839c593dc67fd), "one-byte vector");
    require(tj_siphash24(data, 15, k0, k1) == UINT64_C(0xa129ca6149be45e5), "15-byte vector");
    require(tj_siphash24(data, 16, k0, k1) == UINT64_C(0x3f2acc7f57c29bdb), "16-byte vector");
    TJGCFrame frame;
    void *roots[4] = {0};
    tj_gc_enter(&frame, roots, 4);
    V *m = tj_map(0);
    roots[0] = m;
    for (int i = 0; i < 1000; ++i) {
        V *k = tj_int(i);
        roots[1] = k;
        V *v = tj_int(i + 1);
        roots[2] = v;
        require(map_put(&m->x.m, k, v), "insert");
    }
    V *snapshot = tj_map_keys(m);
    roots[3] = snapshot;
    int cap = m->x.m.cap, slots_cap = m->x.m.slots_cap;
    V key = {.tag = I, .x.i = 0};
    for (int i = 0; i < 1000; i += 2) {
        key.x.i = i;
        require(tj_truth(tj_map_delete(m, &key)), "delete");
        require(!tj_truth(tj_map_delete(m, &key)), "missing delete");
    }
    require(m->x.m.n == 500 && m->x.m.cap == cap && m->x.m.slots_cap == slots_cap, "capacity");
    for (int i = 0; i < 500; ++i) {
        key.x.i = i * 2 + 1;
        require(map_lookup(&m->x.m, &key) == i, "ordered surviving key");
        require(m->x.m.v[i]->x.i == key.x.i + 1, "stored value");
        require(!m->x.m.k[i + 500] && !m->x.m.v[i + 500], "cleared backing slots");
    }
    require(snapshot->x.a.n == 1000, "snapshot retained");
    /* A partial compaction interval must still produce a dense snapshot. */
    key.x.i = 3;
    require(tj_truth(tj_map_delete(m, &key)), "delete within interval");
    V *current = tj_map_keys(m);
    require(current->x.a.n == 499, "holes omitted from snapshot");
    for (int i = 0; i < 499; ++i) {
        V scratch = {0};
        V *entry = tj_array_view(&current->x.a, i, &scratch);
        require(entry->x.i == (i == 0 ? 1 : i * 2 + 3), "snapshot order");
    }
    for (int i = 5; i < 1000; i += 2) {
        key.x.i = i;
        require(tj_truth(tj_map_delete(m, &key)), "shrink delete");
    }
    require(m->x.m.n == 1 && m->x.m.cap < cap && m->x.m.slots_cap < slots_cap,
            "sparse capacity reclaimed");
    for (int i = 0; i < 2000; i++) {
        roots[1] = tj_int(i + 1000);
        roots[2] = tj_int(i);
        require(map_put(&m->x.m, roots[1], roots[2]), "churn insert");
        require(tj_truth(tj_map_delete(m, roots[1])), "churn delete");
    }
    require(m->x.m.used <= 2 && m->x.m.cap <= 16 && m->x.m.slots_cap <= 16,
            "bounded churn backing");
    key.x.i = 1;
    require(tj_truth(tj_map_delete(m, &key)), "last delete");
    require(!m->x.m.n && !m->x.m.used && !m->x.m.cap && !m->x.m.slots_cap &&
            !m->x.m.k && !m->x.m.v && !m->x.m.slots, "empty releases backing");
    require(snapshot->x.a.n == 1000, "old snapshot unchanged");
    require(map_hash(tj_string("test")) == map_hash(tj_string("test")), "consistent keyed hash");
    require(map_hash(tj_float(0.0)) == map_hash(tj_float(-0.0)), "signed zero hash");
    tj_gc_leave(&frame);
    puts("map hash and deletion: PASS");
}
