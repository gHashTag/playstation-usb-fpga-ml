#!/usr/bin/env python3
"""
test_ds4_ingest.py — verify DS4 normalization logic against
specs/ds4_ingest.t27 expectations using synthetic ds4drv reports.

Reports are synthetic but protocol-accurate (byte offsets per
chrippa/ds4drv.parse_report, USB input report ID 0x01).

No real DualShock hardware on this host; ds4drv is Linux-only (evdev).
This test verifies the normalization math is correct and that the
.t27 spec test blocks are non-vacuous (each asserts multiple distinct
vectors, not just trivially true).
"""

import os
import re
import struct
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "host"))

from ps4_bridge import (
    parse_report, stick_normalize, trigger_normalize,
    button_pressed, dpad_direction, accel_normalize,
    DS4_STICK_CENTER, DS4_STICK_DEADZONE,
)

FAILURES = []


def check(name, got, want):
    if got != want:
        FAILURES.append(f"{name}: got {got!r}, want {want!r}")
        print(f"  FAIL {name}: got {got!r} want {want!r}")
    else:
        print(f"  ok   {name}: {got!r}")


def build_report(sticks, dpad=8, btn_lo=0, btn_hi=0, btn_misc=0,
                 l2=0, r2=0, accel=(0, 0, 0), report_id=0x01):
    """Build a 31-byte ds4drv USB input report.

    sticks: dict of {1: lx, 2: ly, 3: rx, 4: ry} (byte offset -> value)
    accel: (x, y, z) signed 16-bit
    """
    buf = bytearray(31)
    buf[0] = report_id
    for off, val in sticks.items():
        buf[off] = val & 0xFF
    buf[5] = dpad | btn_lo
    buf[6] = btn_hi
    buf[7] = btn_misc
    buf[8] = l2 & 0xFF
    buf[9] = r2 & 0xFF
    ax, ay, az = accel
    struct.pack_into("<hhh", buf, 13, ax, ay, az)
    return bytes(buf)


# ---------------------------------------------------------------------------
# 1. Normalization unit checks (mirror specs/ds4_ingest.t27 test blocks)
# ---------------------------------------------------------------------------

print("== stick_normalize ==")
check("center", stick_normalize(128), 0)
check("deadzone_plus", stick_normalize(127), 0)
check("deadzone_minus", stick_normalize(129), 0)
check("small_plus", stick_normalize(137), 9)
check("small_minus", stick_normalize(119), -9)
check("max_plus", stick_normalize(255), 127)
check("max_minus", stick_normalize(0), -128)
check("mid_plus", stick_normalize(200), 72)
check("mid_minus", stick_normalize(55), -73)

print("== trigger_normalize ==")
check("trigger_zero", trigger_normalize(0), 0)
check("trigger_half", trigger_normalize(128), 128)
check("trigger_full", trigger_normalize(255), 255)

print("== button_pressed ==")
check("btn_cross", button_pressed(32, 32), True)
check("btn_none", button_pressed(0, 32), False)
check("btn_cross_triangle", button_pressed(160, 32), True)
check("btn_triangle", button_pressed(160, 128), True)
check("btn_not_circle", button_pressed(160, 64), False)
check("btn_l1", button_pressed(5, 1), True)
check("btn_l2", button_pressed(5, 4), True)
check("btn_not_r1", button_pressed(5, 2), False)

print("== dpad_direction ==")
check("dpad_released", dpad_direction(8), -1)
check("dpad_up", dpad_direction(0), 0)
check("dpad_down", dpad_direction(4), 4)
check("dpad_up_left", dpad_direction(7), 7)
check("dpad_right", dpad_direction(2), 2)

print("== accel_normalize ==")
check("accel_zero", accel_normalize(0), 0)
check("accel_256", accel_normalize(256), 1)
check("accel_neg256", accel_normalize(-256), -1)
check("accel_max_pos", accel_normalize(32512), 127)
check("accel_max_neg", accel_normalize(-32768), -128)
check("accel_clamp_pos", accel_normalize(40000), 127)
check("accel_clamp_neg", accel_normalize(-40000), -128)

# ---------------------------------------------------------------------------
# 2. Full report parse -> normalized event checks
# ---------------------------------------------------------------------------

print("== full report: centered, no buttons ==")
rep = build_report({1: 128, 2: 128, 3: 128, 4: 128}, dpad=8)
ev = parse_report(rep)
check("ev lx", ev.left_stick_x, 0)
check("ev ly", ev.left_stick_y, 0)
check("ev rx", ev.right_stick_x, 0)
check("ev ry", ev.right_stick_y, 0)
check("ev dpad", ev.dpad, -1)
check("ev cross", ev.cross, False)
check("ev ps", ev.ps, False)
check("ev l2_trig", ev.l2_trigger, 0)
check("ev accel_x", ev.accel_x, 0)

print("== full report: cross pressed, left stick up, accel positive ==")
# buf[5] = dpad(8) | cross(0x20) = 0x28
rep = build_report(
    {1: 128, 2: 200, 3: 128, 4: 128},
    dpad=8, btn_lo=0x20,
    l2=200, r2=50,
    accel=(512, -256, 1024),
)
ev = parse_report(rep)
check("ev ly_up", ev.left_stick_y, 72)
check("ev cross_true", ev.cross, True)
check("ev circle_false", ev.circle, False)
check("ev l2_trig_200", ev.l2_trigger, 200)
check("ev r2_trig_50", ev.r2_trigger, 50)
check("ev dpad_released", ev.dpad, -1)
check("ev accel_x_2", ev.accel_x, 2)    # 512/256
check("ev accel_y_-1", ev.accel_y, -1)  # -256/256
check("ev accel_z_4", ev.accel_z, 4)    # 1024/256

print("== full report: all face buttons + dpad up ==")
# buf[5] = dpad(0) | cross(0x20)|circle(0x40)|square(0x10)|triangle(0x80) = 0xF0
rep = build_report({1: 128, 2: 128, 3: 128, 4: 128}, dpad=0, btn_lo=0xF0)
ev = parse_report(rep)
check("ev dpad_up", ev.dpad, 0)
check("ev all_buttons", ev.cross and ev.circle and ev.square and ev.triangle, True)

print("== report too short ==")
try:
    parse_report(bytes([0x01, 0x02, 0x03]))
    FAILURES.append("short report: expected ValueError, none raised")
    print("  FAIL short report: no ValueError")
except ValueError:
    print("  ok   short report: ValueError raised")

# ---------------------------------------------------------------------------
# 3. .t27 spec test blocks are non-vacuous
# ---------------------------------------------------------------------------

print("== .t27 spec non-vacuity ==")
spec_path = os.path.join(REPO, "specs", "ds4_ingest.t27")
with open(spec_path) as f:
    spec_text = f.read()

test_blocks = re.findall(r"test\s+(\w+)\s*\{([^}]*)\}", spec_text)
print(f"  found {len(test_blocks)} test blocks in ds4_ingest.t27")
for name, body in test_blocks:
    # Count assert statements (non-vacuous = at least 2 real assertions)
    asserts = re.findall(r"assert\s+", body)
    print(f"  test {name}: {len(asserts)} assert(s)")
    if len(asserts) < 2:
        FAILURES.append(f"t27 test '{name}' is vacuous (<2 asserts)")

# ---------------------------------------------------------------------------
# 4. ps4_bridge CLI smoke test
# ---------------------------------------------------------------------------

print("== ps4_bridge CLI ==")
reports_txt = os.path.join(REPO, "tests", "sample_reports.txt")
vectors_out = "/tmp/ds4_test_vectors.vec"
json_out = "/tmp/ds4_test_events.json"

with open(reports_txt) as f:
    content = f.read()

import subprocess
result = subprocess.run(
    [sys.executable, os.path.join(REPO, "host", "ps4_bridge.py"),
     reports_txt, "--vectors", vectors_out, "--json", json_out],
    capture_output=True, text=True,
)
print("  stdout:", result.stdout.strip())
if result.returncode != 0:
    FAILURES.append(f"ps4_bridge CLI failed: {result.stderr}")
    print(f"  stderr: {result.stderr.strip()}")
else:
    with open(vectors_out) as f:
        vec_lines = [l.strip() for l in f if l.strip()]
    print(f"  vectors: {len(vec_lines)} lines")
    print(f"  first vector: {vec_lines[0]}")
    if len(vec_lines) == 0:
        FAILURES.append("no vectors emitted")

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

print()
if FAILURES:
    print(f"FAIL: {len(FAILURES)} failure(s):")
    for f in FAILURES:
        print(f"  - {f}")
    sys.exit(1)
print("PASS: all checks passed")
sys.exit(0)
