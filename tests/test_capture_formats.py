#!/usr/bin/env python3
"""
test_capture_formats.py — verify ps4_bridge ingestion of every supported
capture format (hidraw, evtest, usb_sniffer, ds4drv hex) against synthetic
but protocol-accurate captures.

All captures are SUSPECT (synthetic; no real DualShock hardware on this
macOS host). Nothing here claims MEASURED.

Run:
    python3 tests/test_capture_formats.py
"""

import hashlib
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "host"))

from ps4_bridge import (
    parse_capture_file,
    parse_hidraw,
    parse_evtest,
    parse_usb_sniffer,
    reports_from_hex_lines,
    DS4_REPORT_LEN,
)

FAILURES = []


def check(name, got, want):
    if got != want:
        FAILURES.append(f"{name}: got {got!r}, want {want!r}")
        print(f"  FAIL {name}: got {got!r} want {want!r}")
    else:
        print(f"  ok   {name}: {got!r}")


def sha256_file(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


CAPTURES = os.path.join(REPO, "tests", "captures")


# ---------------------------------------------------------------------------
# 1. hidraw format
# ---------------------------------------------------------------------------
print("== hidraw ==")
hidraw_path = os.path.join(CAPTURES, "synthetic_hidraw.txt")
result = parse_capture_file(hidraw_path)
check("hidraw format detected", result.format, "hex")
check("hidraw report count", result.report_count, 3)
check("hidraw sha256 matches file", result.capture_sha256, sha256_file(hidraw_path))

ev = result.events
# Report 1: centered, no buttons, dpad released
check("hidraw r1 lx", ev[0].left_stick_x, 0)
check("hidraw r1 ly", ev[0].left_stick_y, 0)
check("hidraw r1 dpad", ev[0].dpad, -1)
check("hidraw r1 cross", ev[0].cross, False)
check("hidraw r1 l2", ev[0].l2_trigger, 0)
check("hidraw r1 accel_x", ev[0].accel_x, 0)
# Report 2: cross pressed, ly up 72, l2=200, r2=50, accel (2,-1,4)
check("hidraw r2 ly", ev[1].left_stick_y, 72)
check("hidraw r2 cross", ev[1].cross, True)
check("hidraw r2 circle", ev[1].circle, False)
check("hidraw r2 l2", ev[1].l2_trigger, 200)
check("hidraw r2 r2", ev[1].r2_trigger, 50)
check("hidraw r2 accel_x", ev[1].accel_x, 2)
check("hidraw r2 accel_y", ev[1].accel_y, -1)
check("hidraw r2 accel_z", ev[1].accel_z, 4)
# Report 3: all face buttons, dpad up, full triggers, accel clamp
check("hidraw r3 dpad", ev[2].dpad, 0)
check("hidraw r3 all_face",
      ev[2].cross and ev[2].circle and ev[2].square and ev[2].triangle, True)
check("hidraw r3 l2", ev[2].l2_trigger, 255)
check("hidraw r3 r2", ev[2].r2_trigger, 255)
check("hidraw r3 trackpad", ev[2].trackpad, True)
check("hidraw r3 ps", ev[2].ps, True)
check("hidraw r3 accel_x", ev[2].accel_x, 127)
check("hidraw r3 accel_y", ev[2].accel_y, 0)
check("hidraw r3 accel_z", ev[2].accel_z, 0)

# Direct parser entry point
direct = parse_hidraw(open(hidraw_path).read().splitlines())
check("hidraw direct parser count", len(direct), 3)


# ---------------------------------------------------------------------------
# 2. evtest format
# ---------------------------------------------------------------------------
print("== evtest ==")
evtest_path = os.path.join(CAPTURES, "synthetic_evtest.log")
result = parse_capture_file(evtest_path)
check("evtest format detected", result.format, "evtest")
check("evtest report count", result.report_count, 3)

ev = result.events
# Report 1: centered, dpad released
check("evtest r1 dpad", ev[0].dpad, -1)
check("evtest r1 cross", ev[0].cross, False)
check("evtest r1 l2", ev[0].l2_trigger, 0)
# Report 2: cross pressed, ly up 72, l2=200, r2=50
check("evtest r2 ly", ev[1].left_stick_y, 72)
check("evtest r2 cross", ev[1].cross, True)
check("evtest r2 l2", ev[1].l2_trigger, 200)
check("evtest r2 r2", ev[1].r2_trigger, 50)
check("evtest r2 dpad", ev[1].dpad, -1)
# Report 3: all face buttons, dpad up, full triggers
check("evtest r3 dpad", ev[2].dpad, 0)
check("evtest r3 all_face",
      ev[2].cross and ev[2].circle and ev[2].square and ev[2].triangle, True)
check("evtest r3 l2", ev[2].l2_trigger, 255)
check("evtest r3 r2", ev[2].r2_trigger, 255)


# ---------------------------------------------------------------------------
# 3. usb_sniffer JSON-lines format
# ---------------------------------------------------------------------------
print("== usb_sniffer ==")
usb_path = os.path.join(CAPTURES, "synthetic_usb_sniffer.jsonl")
result = parse_capture_file(usb_path)
check("usb_sniffer format detected", result.format, "usb_sniffer")
check("usb_sniffer report count", result.report_count, 3)

ev = result.events
check("usb r1 dpad", ev[0].dpad, -1)
check("usb r2 ly", ev[1].left_stick_y, 72)
check("usb r2 cross", ev[1].cross, True)
check("usb r2 l2", ev[1].l2_trigger, 200)
check("usb r2 accel_x", ev[1].accel_x, 2)
check("usb r3 dpad", ev[2].dpad, 0)
check("usb r3 all_face",
      ev[2].cross and ev[2].circle and ev[2].square and ev[2].triangle, True)
check("usb r3 accel_x", ev[2].accel_x, 127)


# ---------------------------------------------------------------------------
# 4. ds4drv hex lines (legacy format, same parser as hidraw)
# ---------------------------------------------------------------------------
print("== ds4drv hex lines ==")
lines = open(hidraw_path).read().splitlines()
reports = reports_from_hex_lines(lines)
check("ds4drv report count", len(reports), 3)
check("ds4drv report_id", reports[0][0], 0x01)
check("ds4drv buf len", len(reports[0][1]), DS4_REPORT_LEN)
# buf[0] must be report id
check("ds4drv buf[0] is report id", reports[0][1][0], 0x01)


# ---------------------------------------------------------------------------
# 5. Evidence envelope fields are present
# ---------------------------------------------------------------------------
print("== evidence envelope ==")
check("capture_sha256 is str", isinstance(result.capture_sha256, str), True)
check("source_file set", isinstance(result.source_file, str), True)
for e in ev:
    check("event has timestamp_us", isinstance(e.timestamp_us, int), True)
    check("event source", e.source, "usb_sniffer")


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
print()
if FAILURES:
    print(f"FAIL: {len(FAILURES)} failure(s):")
    for f in FAILURES:
        print(f"  - {f}")
    sys.exit(1)
print("PASS: all capture-format checks passed")
sys.exit(0)
