#!/usr/bin/env python3
"""Execute mutable arena, derived borrow, and physical root layout model checks."""
import native_strict_cfg_regression as harness
# Reuse the existing source/link/execution and strict trace checks.
harness.CASES = {
    '../tests/structured_packed_ir_test': b'Packed IR instruction and verifier: PASS\n',
    '../tests/structured_root_cfg_model_test': b'CFG root interference: PASS\n',
}
harness.BASE['TJ_COMPILER_EXTENDED_TYPED'] = '1'
if __name__ == '__main__':
    raise SystemExit(harness.main())
