# Design note: minimal `t27c_lite.py` extension for DS4 ingest specs

**Status:** design note only. `t27c_lite.py` is NOT modified here.
**Constraint:** do not break the two existing golden specs
(`stream_ternary_mac.t27`, `comb_ternary_dot.t27`).

## Problem

`specs/ds4_ingest.t27` defines DS4 HID report normalization
(stick axes, triggers, buttons, d-pad, accel) with 6 non-vacuous test blocks,
but `t27c_lite.py` only compiles two hardcoded ternary spec patterns:
1. `stream_ternary_mac.t27` (clocked dot27 + streaming wrapper)
2. `comb_ternary_dot.t27` (combinational on_comb)

There is no code path to parse or emit an *ingest* spec like `ds4_ingest.t27`,
so `.t27` vector output from `ps4_bridge.py` cannot yet be consumed by
`t27c_lite.py` end-to-end. That is future work (Phase 2.5 → 4 boundary).

## Minimal extension (design, not implemented)

Add a third compile pattern triggered by spec-shape detection, gated behind a
flag so existing behaviour is unchanged by default:

```
t27c_lite.py --mode ingest specs/ds4_ingest.t27
```

### 1. Parse (new function `parse_ingest_spec`)

Detect an ingest spec by the presence of `pub fn <name>(...) -> bool / i32 / u8`
with `test` blocks and NO `dot27` / `on_clock` / `on_comb` constructs.
Parse:
- `pub const` declarations → constant table (names → values).
- `pub fn` signatures + bodies → AST-lite: if/return chains, comparisons,
  arithmetic (`-`, `/`, `%`), bool/logic.
- `test <name> { assert ...; }` blocks → conformance vectors.

Reuse the existing `_parse_codes`/`_parse_tmul` helpers only if the spec uses
trit codes; `ds4_ingest.t27` does not, so a minimal expression evaluator is
enough (comparisons, integer arithmetic, bool returns).

### 2. Golden (new function `golden_ingest`)

Symbolically evaluate each parsed `pub fn` over its input domain (bounded:
u8 inputs 0..255, i32 inputs -32768..32768, bool inputs) to produce expected
outputs for every `assert` in the spec's `test` blocks. This mirrors the
existing `golden_dot27` pattern (parse → golden from spec text only).

### 3. Emit (new function `emit_ingest_verilog`)

Emit structural Verilog:
- combinational logic for each `pub fn` (muxes from if/return chains),
- input ports for each function argument,
- output port for the return value,
- testbench driving each `assert` vector and checking `==`.

No clock, no state, no reset — purely combinational, matching the ingest
spec semantics.

### 4. Gate integration

Add an `ingest` gate to the regression flow (G6-G8 analogue) that runs
`t27c_lite.py --mode ingest` over `specs/ds4_ingest.t27`, verifies
iverilog bit-exactness against the spec's own `assert` vectors, and emits
evidence JSON + sha256 (matching the `EVIDENCE_SCHEMA.md` labels).

## What must NOT change

- `parse_spec()` / `parse_comb_spec()` signatures and behaviour.
- `emit_verilog()` / `emit_stream_verilog()` output for the two golden specs.
- `SPEC_SHA`, `COMB_SPEC_SHA`, `REPO`, `OUTDIR` constants.
- CLI defaults (no `--mode` → compile the two golden specs as today).

## Risk

- `ds4_ingest.t27` uses `i32`/`u8` types and `bool` returns that the current
  parser regexes (`fn dot27(a: u64, b: u64) -> i8`, `fn on_comb(...) -> i8`)
  do not recognize. The ingest parser needs its own type handling — do not
  retrofit it onto the ternary parser.
- `.t27` subset does not include bitwise `&`; `button_pressed` uses
  division/modulo. The emitted Verilog must replicate that convention exactly
  (see `TMUL_TXT` out-of-spec handling) to stay bit-exact with the Python
  golden.

## Evidence label

Until `t27c_lite.py` is extended and iverilog/yosys run against
`ds4_ingest.t27`, all DS4 ingest results are **ESTIMATED** (design) or
**SUSPECT** (synthetic captures). Nothing is `MEASURED`.
