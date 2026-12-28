#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../../selfhost"
awk '/^fn main\(\):/{exit} {print}' lexer.tj > compiler_frontend.tj
awk '/^fn main\(\):/{exit} {print}' parser.tj >> compiler_frontend.tj
cat builtins.tj builtin_llvm_declarations_generated.tj checker.tj ir/config.tj ir/model.tj ir/effects.tj ir/call_opt.tj ir/conditional.tj ir/private_objects.tj ir/lower.tj llvmgen.tj frontend_smoke_main.tj >> compiler_frontend.tj
awk '/^fn main\(\):/{exit} {print}' lexer.tj > checker_smoke.tj
awk '/^fn main\(\):/{exit} {print}' parser.tj >> checker_smoke.tj
cat builtins.tj builtin_llvm_declarations_generated.tj checker.tj checker_smoke_main.tj >> checker_smoke.tj
awk '/^fn main\(\):/{exit} {print}' lexer.tj > llvm_smoke.tj
awk '/^fn main\(\):/{exit} {print}' parser.tj >> llvm_smoke.tj
cat builtins.tj builtin_llvm_declarations_generated.tj checker.tj ir/config.tj ir/model.tj ir/effects.tj ir/call_opt.tj ir/conditional.tj ir/private_objects.tj ir/lower.tj llvmgen.tj llvm_smoke_main.tj >> llvm_smoke.tj
awk '/^fn main\(\):/{exit} {print}' lexer.tj > string_methods_smoke.tj
awk '/^fn main\(\):/{exit} {print}' parser.tj >> string_methods_smoke.tj
cat builtins.tj builtin_llvm_declarations_generated.tj checker.tj ir/config.tj ir/model.tj ir/effects.tj ir/call_opt.tj ir/conditional.tj ir/private_objects.tj ir/lower.tj llvmgen.tj string_methods_smoke_main.tj >> string_methods_smoke.tj
# Full TJ-owned compiler executable: concatenate the canonical compiler stages
# and the driver entry point, omitting each component's standalone smoke main.
awk '/^fn main\(\):/{exit} {print}' lexer.tj > compiler_driver.tj
awk '/^fn main\(\):/{exit} {print}' parser.tj >> compiler_driver.tj
cat builtins.tj builtin_llvm_declarations_generated.tj checker.tj ir/config.tj ir/model.tj ir/effects.tj ir/call_opt.tj ir/conditional.tj ir/private_objects.tj ir/lower.tj llvmgen.tj driver.tj >> compiler_driver.tj
