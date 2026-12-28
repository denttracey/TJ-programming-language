# Native YAML parser, graph and safe configuration library

TJ's first-party `lib/yaml.tj` has no external YAML, Go or Python application dependency. The parser composes a bounded representation graph before a caller chooses safe JSON construction or graph serialization. PyYAML is used only by the independent emitter **test**, not by compiled TJ applications.

```tj
import "lib/yaml"

fn main():
    let config=yaml::safe_load("server:\n  host: localhost\n  ports: [8080, 8443]\n".encode())
    let server=yaml::get(config,"server")
    let host=yaml::string_value(yaml::get(server,"host"))
    let port=yaml::int_value(yaml::at(yaml::get(server,"ports"),0))
    let host_field=yaml::field("host",yaml::from_string(host))
    let port_field=yaml::field("port",yaml::from_int(port))
    let result=yaml::mapping([host_field,port_field])
    println(yaml::safe_dump(result).decode())
```

Load, inspect, construct, and dump safe documents with a single
`import "lib/yaml"`. The YAML library uses TJ's native JSON document model
internally and keeps its existing load and dump signatures.

| Operation | YAML API |
|---|---|
| Read a mapping | `get`, `get_or`, `has`, `fields` |
| Read a sequence | `at`, `items` |
| Inspect a value | `kind`, `string_value`, `int_value`, `number_text`, `bool_value` |
| Build scalars | `from_string`, `from_int`, `from_float`, `from_bool`, `null_value` |
| Build collections | `field`, `mapping`, `sequence`, `documents` |

`get` raises for an absent key. `get_or` uses its fallback only for
an absent key. A present YAML null remains null. `at` is zero-indexed.
Use `documents()` for an empty, typed list of values or documents.
`int_value` requires an integer lexeme within TJ's integer range.

## Representation and graph API

- `compose(data: bytes) -> yaml::Graph`: one document, or an empty graph (root -1). `compose_all(data) -> []yaml::Graph`: materialized bounded document stream.
- `Graph.root` is the document-local root index into `Graph.nodes`. `GraphNode.kind` is `scalar`, `sequence` or `mapping`; `children` contains node indices, alternating key/value indices for mappings. Scalars have their decoded raw value, presentation style and explicit tag. An empty tag denotes implicit resolution. Explicit tags are expanded through the document's tag handles; custom tags are data, not code. Aliases are edges to existing node identities, including cycles. `anchor` and explicit document markers preserve presentation information for diagnostics.
- `resolved_tag(node) -> string`: resolve the YAML 1.2 core tag without converting a scalar to a fixed-width number.
- `dump_graph(graph) -> bytes` and `dump_graph_all(graphs) -> bytes`: flow-style YAML emission with explicit mapping keys, preserving scalar meaning, explicit tags and graph/alias identity. Anchor names may be deterministically renamed, and anchors are assigned automatically to repeated nodes in manually constructed graphs. Comments, original presentation layout and directives are not preserved verbatim.
- `construct_safe(graph) -> json::Document`: construct only safe core-schema data representable by the legacy JSON configuration interface. Reject cycles, complex keys, nonfinite numbers, unsupported tags and duplicate projected keys. Acyclic aliases expand to bounded copies.
- `project_json(graph)` and `project_json_all(data)`: **explicit lossy JSON projection**, intended for interoperability and test-suite comparisons. An unknown tagged scalar projects to its raw string; tagged collections project to their shape. Tags and acyclic graph identity are lost in this projection, not in the graph itself. It does not execute arbitrary constructors. This is not the default `safe_load` policy.

```tj
let graph=yaml::compose("&root !example [*root, {? [a,b] : .inf}]".encode())
let root=graph.nodes[graph.root]
# root.children[0] is graph.root: the self-alias is an edge, not expansion.
println(yaml::dump_graph(graph).decode())
```

## Safe configuration API

- `safe_load(data: bytes) -> json::Document` and `parse(data)`: compose then construct safe core data. `safe_load_all(data) -> []json::Document`: materialized bounded stream. Empty stream yields an empty list; single-load rejects multiple documents.
- `safe_dump(doc) -> bytes`: indented YAML with sorted mapping keys, quoted strings and Unicode enabled by default.
- `dump_options() -> DumpOptions` and `safe_dump_with(doc, options)`: choose `indent`, `sort_keys`, `default_flow_style`, `explicit_start`, `explicit_end`, `allow_unicode`.
- `safe_dump_all(docs)` and `safe_dump_all_with(docs, options)`: emit a bounded stream with explicit starts without mutating caller options.
- `stringify(doc)`: legacy JSON flow syntax; `valid(data)` checks safe construction, not just syntax.

YAML 1.2 core resolution treats `yes`, `on` and dates as strings. Arbitrary object construction is always prohibited. Optional YAML 1.1 types (such as `!!omap`, `!!set`, `!!binary`) and application tags are preserved by compose and graph emission; safe JSON construction rejects them rather than silently dropping information. The projection API is an explicit alternative when the caller only needs JSON-compatible content. Nonfinite and complex-key values are accessible through the graph even when not constructible as JSON. PyYAML-inspired naming and options do not imply identical Python return types, implicit 1.1 resolution, keyword arguments or arbitrary constructors.

## Syntax, limits and qualification scope

UTF-8/16/32 BOM/signature decoding; document-local directives, tags and anchors; nested block/flow collections; plain, quoted, literal and folded scalars; escape handling; explicit/complex keys; graph cycles and aliases. The finite pinned upstream `data-2022-01-17` suite is evaluated by reconstructed parser events (308 valid, 94 invalid per compiler), independent of construction. Graph-emitter tests compare parsed graph semantics with upstream expectations using PyYAML parser events and a YAML 1.2 core resolver. These checks are not a proof of universal conformance. Limits remain intentional: 1 MiB aggregate input/output, 256 documents, 48 recursive levels, 32,768 parser nodes, 4,096 entries per collection, 128 anchors, 4,096 aliases/expansions, bounded JSON construction. No streaming or unrestricted resource use. `safe_load` has a JSON numeric/type/key policy, not an arbitrary YAML typed-object model. A graph is not a lossless concrete-syntax tree.

## Qualification commands

From the source tree, use the same compiler pair and pinned data release:

```sh
python3 tests/native_yaml.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_yaml_graph.py ./tjc ./tjc-stage2-rebuilt --suite /path/to/yaml-test-suite --report-json /tmp/yaml-graph.json
python3 tests/native_yaml_graph_emit.py ./tjc ./tjc-stage2-rebuilt --suite /path/to/yaml-test-suite --report-json /tmp/yaml-emitter.json
python3 tests/native_yaml_conformance.py ./tjc ./tjc-stage2-rebuilt --graph-projection --suite /path/to/yaml-test-suite --report-json /tmp/yaml-graph-projection.json
python3 tests/native_yaml_conformance.py ./tjc ./tjc-stage2-rebuilt --core-constructor --suite /path/to/yaml-test-suite --report-json /tmp/yaml-safe-policy.json
```

The core-constructor audit explicitly identifies valid documents rejected by the safe policy. Cases without JSON projections belong to the separate graph audit. The independent emitter test requires PyYAML (e.g. install `PyYAML==6.0.3` in a test-only Python venv). References: https://yaml.org/spec/1.2.2/ and https://github.com/yaml/yaml-test-suite.
