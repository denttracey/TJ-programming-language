package tj

import _ "embed"

//go:embed tj_runtime.c.txt
var embeddedRuntime []byte

func runtimeSource() ([]byte, error) { return embeddedRuntime, nil }
