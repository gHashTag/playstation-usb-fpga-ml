# Accepted capture formats — ps4_bridge.py

Formats auto-detected from file content. All synthetic captures are
**SUSPECT**-labelled; none claim `MEASURED` until a real DualShock controller
is captured on Linux + evdev.

## 1. hidraw — hex bytes per report

One USB HID input report per line, whitespace-separated hex bytes.

```
# comment lines start with #
01 80 80 80 80 08 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
01 80 c8 80 80 28 00 00 c8 32 00 00 00 00 02 00 ff 00 04 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
```

- Leading `01` = HID report ID (USB input report 0x01). If omitted, `0x01`
  is prepended automatically.
- 30 data bytes expected after the report id; short lines are zero-padded so
  they parse deterministically (useful for hand-written synthetic captures).
- Byte offsets per `chrippa/ds4drv#parse_report`:
  - buf[1..2]  left stick X/Y   (0-255, 128=center)
  - buf[3..4]  right stick X/Y
  - buf[5]     dpad(lo nibble) + face buttons(hi bits)
  - buf[6]     L1/L2/L3/R1/R2/R3/share/options
  - buf[7]     trackpad/PS + timestamp hi
  - buf[8]     L2 trigger (0-255)
  - buf[9]     R2 trigger (0-255)
  - buf[13..18] accel X/Y/Z (S16LE)

Detected automatically: first non-comment line that is not JSON and does not
match the `evtest` `Event:` pattern is treated as hex.

## 2. evtest — Linux evdev/evtest event log

Output of `evtest /dev/input/eventX` while holding buttons / moving sticks.

```
Event: time 1699999999.123456, type 3 (EV_ABS), code 0 (ABS_X), value 200
Event: time 1699999999.123500, type 1 (EV_KEY), code 304 (BTN_SOUTH), value 1
Event: time 1699999999.123550, type 0 (EV_SYN), code 0 (SYN_REPORT), value 0
```

- Each `EV_SYN`/`SYN_REPORT` closes one report → one `Ds4Event`.
- `EV_ABS` codes map: `ABS_X/Y` → left stick, `ABS_RX/RY` → right stick,
  `ABS_Z` → L2 trigger, `ABS_RZ` → R2 trigger,
  `ABS_HAT0X/HAT0Y` → d-pad.
- `EV_KEY` codes map: `BTN_SOUTH` → cross, `BTN_EAST` → circle,
  `BTN_NORTH` → triangle, `BTN_WEST` → square, `BTN_TL/TR` → L1/R1,
  `BTN_TL2/TR2` → L2/R2 buttons, `BTN_SELECT/START` → share/options,
  `BTN_MODE` → PS, `BTN_THUMBL/R` → L3/R3.
- evdev signed axes (-32768..32767) are scaled to 0-255 then normalized the
  same way as HID reports (deadzone ±8 around 128).
- Detected automatically: lines matching `^Event: time ...`.

## 3. usb_sniffer — JSON lines export

One JSON object per line, exported from a USB capture tool.

```jsonl
{"report": "018080808008000000000000000000000000000000000000000000000000", "timestamp_us": 1699999999123456}
{"bytes": [1, 128, 128, 128, 128, 8, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]}
{"data": "0180c88080280000c832000000000200ff0004000000000000000000000000000000", "timestamp_us": 1699999999200000}
```

- `report` / `data`: hex string (report id may be the first byte; if it is
  `0x01` or `0x05` it is used as the report id and stripped from data).
- `bytes`: array of integers (0-255).
- `timestamp_us` (optional): override capture timestamp.
- Detected automatically: first non-comment line starting with `{`.

## 4. ds4drv — synthetic hex lines (legacy)

Same as hidraw but with an explicit leading report-id token:

```
<report_id> <hex byte 1> <hex byte 2> ...
01 80 80 80 80 08 00 00 ...
```

Indistinguishable from hidraw at parse time; both go through the same hex
parser.

## Evidence envelope (every dry-run emits)

Written with `--report out.report.json`. Label is always `SUSPECT` for
synthetic captures:

```json
{
  "label": "SUSPECT",
  "source": "hidraw",
  "capture_file": "tests/captures/synthetic_hidraw.txt",
  "capture_sha256": "<sha256 of capture file>",
  "captured_at": "2026-11-28T...Z",
  "controller": "DS4",
  "format": "hidraw",
  "reports": 3,
  "events": 3,
  "t27_vectors": 3,
  "vectors": ["...", "..."],
  "events_json": [{...}],
  "validation": {"passed": true, "errors": []},
  "simulation": {"tool": "none", "status": "NOT_RUN"}
}
```

After a real controller capture on Linux + evdev, `label` is changed to
`MEASURED`, `capture_sha256` and `captured_at` are fixed, and
`simulation.status` moves out of `NOT_RUN` only when an actual simulator
(iverilog/yosys) has been run against the emitted vectors.

## What is NOT a supported format

- Live `/dev/hidraw` or `/dev/input/eventX` device reading (no hardware on
  this macOS host). File capture only.
- Wireless (Bluetooth) DS4 — USB HID input report 0x01 only.
- DualSense-specific reports (haptics, adaptive triggers, mic) — not parsed;
  they fall into the `SUSPECT` risk bucket (see risk register).
