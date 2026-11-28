#!/usr/bin/env python3
"""
ps4_bridge.py — host-side DS4 input bridge for the t27 pipeline.

Reads DualShock 4 USB HID input reports (as parsed by chrippa/ds4drv),
normalizes them into t27-compatible controller events, and emits t27
test vectors that can be fed into the .t27 ingest pipeline.

Byte offsets per ds4drv.parse_report() (USB input report ID 0x01):
  buf[1..2]  left stick X/Y   (0-255, 128=center)
  buf[3..4]  right stick X/Y
  buf[5]     dpad lo-nibble + cross/circle/square/triangle
  buf[6]     L1/L2/L3/R1/R2/R3/share/options
  buf[7]     trackpad/PS + timestamp hi
  buf[8]     L2 trigger (0-255)
  buf[9]     R2 trigger (0-255)
  buf[13..18] accel X/Y/Z (S16LE)

No real hardware on this host (macOS, no evdev). The bridge is exercised
against synthetic but protocol-accurate ds4drv reports in tests/.

Output: JSON lines with normalized events, plus a .t27 vector file.
"""

from __future__ import annotations

import json
import struct
import sys
from dataclasses import asdict, dataclass
from typing import List, Tuple


# ---------------------------------------------------------------------------
# DS4 USB HID input report byte offsets (ds4drv.parse_report ground truth)
# ---------------------------------------------------------------------------
DS4_REPORT_LEN = 31
DS4_STICK_CENTER = 128
DS4_STICK_DEADZONE = 8

# Button masks (ds4drv buf[5] / buf[6])
BTN_CROSS = 0x20
BTN_CIRCLE = 0x40
BTN_SQUARE = 0x10
BTN_TRIANGLE = 0x80
BTN_L1 = 0x01
BTN_L2 = 0x04
BTN_L3 = 0x40
BTN_R1 = 0x02
BTN_R2 = 0x08
BTN_R3 = 0x80
BTN_SHARE = 0x10
BTN_OPTIONS = 0x20
BTN_TRACKPAD = 0x02
BTN_PS = 0x01


# ---------------------------------------------------------------------------
# Normalization (mirrors specs/ds4_ingest.t27 exactly)
# ---------------------------------------------------------------------------

def stick_normalize(raw: int) -> int:
    """Normalize stick axis 0-255 (128=center) to -128..127 with deadzone."""
    if raw > DS4_STICK_CENTER:
        if raw - DS4_STICK_CENTER <= DS4_STICK_DEADZONE:
            return 0
        return raw - DS4_STICK_CENTER
    if raw < DS4_STICK_CENTER:
        if DS4_STICK_CENTER - raw <= DS4_STICK_DEADZONE:
            return 0
        return -(DS4_STICK_CENTER - raw)
    return 0


def trigger_normalize(raw: int) -> int:
    """Trigger 0-255, linear pass-through."""
    return raw


def button_pressed(byte: int, mask: int) -> bool:
    """Check if mask bit is set in byte (no bitwise & in .t27 subset)."""
    if mask == 0:
        return False
    return ((byte // mask) % 2) == 1


def dpad_direction(hat: int) -> int:
    """D-pad hat: 0-7 = direction, 8 = released -> -1."""
    if hat == 8:
        return -1
    return hat


def accel_normalize(raw: int) -> int:
    """Signed accel raw -> scale to -128..127 (divide by 256, clamp)."""
    if raw > 32512:
        return 127
    if raw < -32768:
        return -128
    return raw // 256


# ---------------------------------------------------------------------------
# Report parsing
# ---------------------------------------------------------------------------

@dataclass
class Ds4Event:
    left_stick_x: int
    left_stick_y: int
    right_stick_x: int
    right_stick_y: int
    l2_trigger: int
    r2_trigger: int
    dpad: int
    cross: bool
    circle: bool
    square: bool
    triangle: bool
    l1: bool
    l2_btn: bool
    l3: bool
    r1: bool
    r2_btn: bool
    r3: bool
    share: bool
    options: bool
    trackpad: bool
    ps: bool
    accel_x: int
    accel_y: int
    accel_z: int
    report_id: int

    def to_dict(self) -> dict:
        return asdict(self)

    def to_t27_vector(self) -> str:
        """Emit a single .t27-style test vector line."""
        fields = [
            self.left_stick_x, self.left_stick_y,
            self.right_stick_x, self.right_stick_y,
            self.l2_trigger, self.r2_trigger,
            self.dpad,
            int(self.cross), int(self.circle), int(self.square), int(self.triangle),
            int(self.l1), int(self.l2_btn), int(self.l3),
            int(self.r1), int(self.r2_btn), int(self.r3),
            int(self.share), int(self.options),
            int(self.trackpad), int(self.ps),
            self.accel_x, self.accel_y, self.accel_z,
        ]
        return " ".join(str(f) for f in fields)


def parse_report(buf: bytes, report_id: int = 0x01) -> Ds4Event:
    """Parse a ds4drv USB HID input report into a normalized Ds4Event."""
    if len(buf) < DS4_REPORT_LEN:
        raise ValueError(
            f"DS4 report too short: {len(buf)} bytes, need {DS4_REPORT_LEN}"
        )

    # Byte [0] is report ID; data starts at [1].
    dpad_raw = buf[5] % 16
    btn_lo = buf[5]      # cross/circle/square/triangle + dpad
    btn_hi = buf[6]      # L1/L2/L3/R1/R2/R3/share/options
    btn_misc = buf[7]    # trackpad/PS + timestamp hi

    accel_x = struct.unpack_from("<h", buf, 13)[0]
    accel_y = struct.unpack_from("<h", buf, 15)[0]
    accel_z = struct.unpack_from("<h", buf, 17)[0]

    return Ds4Event(
        left_stick_x=stick_normalize(buf[1]),
        left_stick_y=stick_normalize(buf[2]),
        right_stick_x=stick_normalize(buf[3]),
        right_stick_y=stick_normalize(buf[4]),
        l2_trigger=trigger_normalize(buf[8]),
        r2_trigger=trigger_normalize(buf[9]),
        dpad=dpad_direction(dpad_raw),
        cross=button_pressed(btn_lo, BTN_CROSS),
        circle=button_pressed(btn_lo, BTN_CIRCLE),
        square=button_pressed(btn_lo, BTN_SQUARE),
        triangle=button_pressed(btn_lo, BTN_TRIANGLE),
        l1=button_pressed(btn_hi, BTN_L1),
        l2_btn=button_pressed(btn_hi, BTN_L2),
        l3=button_pressed(btn_hi, BTN_L3),
        r1=button_pressed(btn_hi, BTN_R1),
        r2_btn=button_pressed(btn_hi, BTN_R2),
        r3=button_pressed(btn_hi, BTN_R3),
        share=button_pressed(btn_hi, BTN_SHARE),
        options=button_pressed(btn_hi, BTN_OPTIONS),
        trackpad=button_pressed(btn_misc, BTN_TRACKPAD),
        ps=button_pressed(btn_misc, BTN_PS),
        accel_x=accel_normalize(accel_x),
        accel_y=accel_normalize(accel_y),
        accel_z=accel_normalize(accel_z),
        report_id=report_id,
    )


def reports_from_lines(lines: List[str]) -> List[Tuple[int, bytes]]:
    """Parse synthetic report lines: '<report_id> <hex bytes...>'."""
    reports = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        report_id = int(parts[0], 16)
        data = bytes([report_id]) + bytes(int(p, 16) for p in parts[1:])
        reports.append((report_id, data))
    return reports


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: ps4_bridge.py <report_file> [--vectors out.vec] [--json out.json]",
              file=sys.stderr)
        return 2

    report_file = sys.argv[1]
    vectors_out = None
    json_out = None
    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--vectors" and i + 1 < len(args):
            vectors_out = args[i + 1]
            i += 2
        elif args[i] == "--json" and i + 1 < len(args):
            json_out = args[i + 1]
            i += 2
        else:
            i += 1

    with open(report_file) as f:
        lines = f.readlines()

    reports = reports_from_lines(lines)
    events = [parse_report(data, rid) for rid, data in reports]

    if json_out:
        with open(json_out, "w") as f:
            json.dump([e.to_dict() for e in events], f, indent=2)
        print(f"wrote {json_out} ({len(events)} events)")

    if vectors_out:
        with open(vectors_out, "w") as f:
            for e in events:
                f.write(e.to_t27_vector() + "\n")
        print(f"wrote {vectors_out} ({len(events)} vectors)")

    if not json_out and not vectors_out:
        for e in events:
            print(json.dumps(e.to_dict()))

    return 0


if __name__ == "__main__":
    sys.exit(main())
