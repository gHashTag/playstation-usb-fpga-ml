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
|| `tests/sample_reports.txt` | Synthetic but protocol-accurate ds4drv USB input reports (3 cases) ||
|| `tests/test_capture_formats.py` | Verification of all four capture formats (hidraw, evtest, usb_sniffer, ds4drv hex) against synthetic protocol-accurate captures in `tests/captures/` ||
|| `tests/test_dry_run.py` | Dry-run pipeline: capture file → normalized events → `.t27` vectors → SUSPECT-labelled validation report ||
|| `evidence/template.json` | Evidence envelope template: capture SHA256, timestamp, source, label (SUSPECT until real hardware) ||
|| `DESIGN_NOTE_t27c_lite_extension.md` | Design note: minimal `t27c_lite.py` extension for ingest specs (design only; `t27c_lite.py` not modified) ||

## Phase 2 status: done

Host-side input via ds4drv → t27 pipeline:

- `specs/ds4_ingest.t27` defines the normalized controller event format (stick axes -128..127 with deadzone, triggers 0-255, buttons, d-pad, accel -128..127) with 6 test blocks (33 assertions total, all non-vacuous).
- `host/ps4_bridge.py` parses raw ds4drv HID reports (byte offsets per `chrippa/ds4drv#parse_report`) and emits `.t27`-compatible vector lines or JSON.
- `tests/test_ds4_ingest.py` verifies normalization against spec expectations and runs the CLI end-to-end: `PASS` (43 checks).

```bash
$ python3 tests/test_ds4_ingest.py
PASS: all checks passed
```

## Phase 2.5 status: done (without hardware)

The pipeline is hardware-ready; every path is exercised with synthetic protocol-accurate captures and labelled **SUSPECT** — nothing claims `MEASURED` until a real DualShock is captured on Linux + evdev.

- `docs/CAPTURE_FORMATS.md` documents the four accepted capture formats: `hidraw` hex dump, `evtest` evdev log, `usb_sniffer` JSON-lines, `ds4drv` synthetic hex. Format is auto-detected from file content.
- `host/ps4_bridge.py` `dry_run()` runs capture file → normalized events → `.t27` vectors → validation report (evidence envelope with `capture_sha256`, `captured_at`, `label`, `validation.passed`, `simulation.status=NOT_RUN`).
- `tests/test_capture_formats.py` verifies all four formats produce correct normalized events.
- `tests/test_dry_run.py` verifies the dry-run pipeline: vector count == event count, 24 fields per vector, validation passes, label stays `SUSPECT`, simulation stays `NOT_RUN`.
- `evidence/template.json` is the evidence envelope template filled by every dry-run.
- `DESIGN_NOTE_t27c_lite_extension.md` designs the minimal `t27c_lite.py` extension for ingest specs (not implemented yet; `t27c_lite.py` untouched, golden specs unbroken).

```bash
$ python3 tests/test_ds4_ingest.py
PASS: all checks passed
$ python3 tests/test_capture_formats.py
PASS: all capture-format checks passed
$ python3 tests/test_dry_run.py
PASS: all dry-run checks passed
```

Example dry run:
```bash
python3 host/ps4_bridge.py tests/captures/synthetic_hidraw.txt \
  --vectors /tmp/out.vec --json /tmp/out.json --report /tmp/report.json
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
