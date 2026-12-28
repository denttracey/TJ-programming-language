package tj

import "strings"

// Only compiler-generated callable interfaces and wrappers qualify.
func callableNominalType(t string) bool {
	return strings.HasPrefix(t, "__tj_local_template_8_Callable_") || strings.HasPrefix(t, "__tj_local_callable_") || (strings.HasPrefix(t, "__tj_local_template_") && strings.Contains(t, "___tj_local_callable_type_"))
}
