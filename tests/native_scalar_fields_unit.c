/* Opt-in scalar field storage, precise edges and dynamic materialization. */
#include "../runtime/tj_runtime.c"
static void check(int ok, const char *message) {
    if (!ok) { fprintf(stderr, "scalar fields: %s\n", message); exit(1); }
}
static void collect(void) { tj_heap_publish(); tj_collect_heap(); }
int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "parallel")) tj_parallel_enable();
    TJGCFrame frame; void *roots[8] = {0}; tj_gc_enter(&frame, roots, 8);
    V *items[] = {(V *)"integer", tj_int(INT64_MIN), (V *)"float", tj_float(-0.0),
                  (V *)"boolean", tj_bool(1), (V *)"dynamic", tj_string("initial")};
    V *obj = tj_struct_fixed("Mixed", 4, items); roots[0] = obj;
    check(!!obj->x.o.scalars == !!tj_unboxed_fields, "representation toggle");
    if (tj_unboxed_fields) {
        check(!obj->x.o.vals[0] && !obj->x.o.vals[1] && !obj->x.o.vals[2] && obj->x.o.vals[3], "traced slot separation");
        check(((TJHeap *)obj->x.o.scalars - 1)->h.atomic, "scalar payload must be atomic");
    }
    check(tj_parallel_field_int(obj, "integer") == INT64_MIN, "integer width");
    check(signbit(tj_parallel_field_float(obj, "float")), "negative zero");
    check(tj_parallel_field_bool(obj, "boolean"), "boolean value");
    roots[1] = tj_parallel_field(obj, "integer");
    for (int i = 0; i < 6; ++i) collect();
    tj_parallel_setfield(obj, "integer", tj_int(INT64_MAX));
    check(tj_parallel_field_int(obj, "integer") == INT64_MAX, "integer update");
    check(((V *)roots[1])->x.i == INT64_MIN, "snapshot alias changed");
    V *young = tj_string("young reference");
    tj_parallel_setfield(obj, "integer", young);
    if (tj_unboxed_fields) check(obj->x.o.scalars[0].tag == N && obj->x.o.vals[0] == young, "scalar to reference");
    collect();
    check(!strcmp(tj_parallel_field(obj,"integer")->x.s,"young reference"), "remembered reference reclaimed");
    tj_parallel_setfield(obj, "integer", tj_int(42));
    tj_parallel_setfield(obj, "dynamic", tj_bool(0));
    collect();
    check(tj_parallel_field_int(obj,"integer")==42 && !tj_parallel_field_bool(obj,"dynamic"), "reference to scalar");
    check(strstr(str(obj),"integer: 42") != NULL, "object rendering");
    V *legacy=tj_struct("Legacy",1,"value",tj_int(9)); roots[2]=legacy;
    collect(); check(tj_parallel_field_int(legacy,"value")==9, "variadic constructor");
    if (!tj_parallel_mode) {
        tj_compiler_seal_graph(obj);
        tj_setfield(obj,"integer",tj_int(7));
        check(tj_has_error(), "sealed mutation not rejected");
        tj_take_error(); check(tj_field_int(obj,"integer")==42,"sealed value changed");
    }
    tj_gc_leave(&frame); puts("Scalar fields: PASS"); return 0;
}
