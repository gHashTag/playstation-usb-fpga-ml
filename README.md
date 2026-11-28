# PlayStation USB + FPGA/ML Prior Art

Prior art research and integration plan for connecting Sony PlayStation
hardware (DualShock/DualSense controller, PS Eye camera) over USB to a
t27/FPGA training/inference pipeline.

**Separate from `t27-lamb-labs`** — this repo holds PlayStation-specific
research only; `t27-lamb-labs` is the t27/FPGA golden-chain portfolio.

## Contents

| Path | What |
|---|---|
| `docs/PLAYSTATION_USB_RESEARCH.md` | 15 GitHub repos prior art (PlayStation direct, USB-IP for FPGA, FPGA ML pipelines) with links, stars, mapping |
| `docs/PLAYSTATION_USB_PLAN.md` | Recommended architecture, phased roadmap, interfaces, risks/blockers |
| `specs/ds4_ingest.t27` | `.t27` ingest spec: DS4 HID report normalization (sticks, triggers, buttons, d-pad, accel) with 6 non-vacuous test blocks |
| `host/ps4_bridge.py` | Host-side bridge: parses ds4drv USB HID reports → normalized `Ds4Event` → `.t27` vectors / JSON |
| `tests/test_ds4_ingest.py` | Verification: normalization math vs spec expectations, full-report parsing, spec non-vacuity, CLI smoke test |
| `tests/sample_reports.txt` | Synthetic but protocol-accurate ds4drv USB input reports (3 cases) |

## Phase 2 status: done

Host-side input via ds4drv → t27 pipeline:

- `specs/ds4_ingest.t27` defines the normalized controller event format (stick axes -128..127 with deadzone, triggers 0-255, buttons, d-pad, accel -128..127) with 6 test blocks (33 assertions total, all non-vacuous).
- `host/ps4_bridge.py` parses raw ds4drv HID reports (byte offsets per `chrippa/ds4drv#parse_report`) and emits `.t27`-compatible vector lines or JSON.
- `tests/test_ds4_ingest.py` verifies normalization against spec expectations and runs the CLI end-to-end: `PASS` (43 checks).

```
$ python3 tests/test_ds4_ingest.py
PASS: all checks passed
```

## What's blocked / not yet done

| Item | Status | Reason |
|---|---|---|
| Real ds4drv run (Linux + DualShock hardware) | SUSPECT | ds4drv is Linux-only (evdev); no controller on this macOS host |
| Full t27 pipeline (iverilog + yosys) on `ds4_ingest.t27` | Not yet | `t27c_lite.py` only compiles 2 hardcoded ternary specs; ingest-spec support is future work |
| RTL `usb_hid_host` core (FPGA fabric) | Phase 4 | Requires `nand2mario/usb_hid_host` adaptation |
| hls4ml/FINN inference deployment | Phase 5 | Xilinx-toolchain adaptation needed |

## Run the verification

```bash
python3 tests/test_ds4_ingest.py
```

Also exercises the bridge CLI:
```bash
python3 host/ps4_bridge.py tests/sample_reports.txt --vectors /tmp/out.vec --json /tmp/out.json
```

## Evidence labels (per repo convention)

- MEASURED: 15 repo star counts (GitHub API, Nov 2026), ds4drv byte offsets (verified against source), test results (this run)
- ESTIMATED: hls4ml/FINN adaptation effort, FPGA resource headroom
- TARGET: full end-to-end pipeline on real FPGA hardware
- SUSPECT: real ds4drv execution (no hardware), `usb_hid_host` DualSense coverage
