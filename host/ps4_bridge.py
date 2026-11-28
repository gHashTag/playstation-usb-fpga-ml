#!/usr/bin/env python3
"""
ps4_bridge.py — host-side DS4 input bridge for the t27 pipeline.

Reads DualShock 4 USB HID input reports from captured files and normalizes
them into t27-compatible controller events. Emits:
  * normalized JSON events
  * .t27-style vector lines (one line per report)
  * a validation report (evidence envelope, SUSPECT-labelled until real
    DualShock hardware is connected)

Supported capture formats (see docs/CAPTURE_FORMATS.md):
  * hidraw        — hex bytes per report, one report per line
                    (with or without a leading report-id byte)
  * evtest        — Linux evdev/evtest event log (EV_KEY / EV_ABS / EV_SYN)
  * usb_sniffer   — JSON lines; each line has 'report' (hex) or 'bytes'
  * ds4drv        — '<report_id> <hex bytes...>' synthetic hex lines

Format is auto-detected from file content.

Byte offsets per ds4drv.parse_report() (USB input report ID 0x01):
  buf[1..2]   left stick X/Y   (0-255, 128=center)
  buf[3..4]   right stick X/Y
  buf[5]      dpad(lo nibble) + cross/circle/square/triangle(hi bits)
  buf[6]      L1/L2/L3/R1/R2/R3/share/options
  buf[7]      trackpad/PS + timestamp hi
  buf[8]      L2 trigger (0-255)
  buf[9]      R2 trigger (0-255)
  buf[13..18] accel X/Y/Z (S16LE)

No real hardware on this host (macOS, no evdev). The bridge is exercised
against synthetic but protocol-accurate captures in tests/captures/.

Every emitted evidence envelope carries label "SUSPECT" — never "MEASURED"
— until a real controller is captured on Linux + evdev.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

# ---------------------------------------------------------------------------
# DS4 USB HID input report byte offsets (ds4drv.parse_report ground truth)
# ---------------------------------------------------------------------------

DS4_REPORT_LEN = 31          # report_id (buf[0]) + 30 data bytes
DS4_STICK_CENTER = 128
DS4_STICK_DEADZONE = 8
DEFAULT_REPORT_ID = 0x01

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

# evdev -> DS4 field mapping (linux/input-event-codes.h)
EV_ABS = 3
EV_KEY = 1
EV_SYN = 0
SYN_REPORT = 0

ABS_MAP = {
    0:  "left_stick_x",      # ABS_X
    1:  "left_stick_y",      # ABS_Y
    2:  "l2_trigger",        # ABS_Z / brake
    3:  "right_stick_x",     # ABS_RX
    4:  "right_stick_y",     # ABS_RY
    5:  "r2_trigger",        # ABS_RZ / gas
    16: "dpad_x",            # ABS_HAT0X
    17: "dpad_y",            # ABS_HAT0Y
}

BTN_MAP = {
    304: "cross",      # BTN_SOUTH
    305: "circle",     # BTN_EAST
    307: "triangle",   # BTN_NORTH
    308: "square",     # BTN_WEST
    310: "l1",         # BTN_TL
    311: "r1",         # BTN_TR
    312: "l2_btn",     # BTN_TL2
    313: "r2_btn",     # BTN_TR2
    314: "share",      # BTN_SELECT
    315: "options",    # BTN_START
    316: "ps",         # BTN_MODE
    317: "l3",         # BTN_THUMBL
    318: "r3",         # BTN_THUMBR
    320: "trackpad",   # BTN_TRIGGER / trackpad
}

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


def evdev_stick_normalize(raw: int) -> int:
    """Normalize evdev signed axis (-32768..32767) to -128..127 with deadzone."""
    # Map -32768..32767 -> 0..255 then apply stick_normalize.
    if raw >= 0:
        scaled = min(255, int((raw / 32767) * 127) + 128)
    else:
        scaled = max(0, 128 + int((raw / 32768) * 127))
    return stick_normalize(scaled)


def evdev_dpad(dx: int, dy: int) -> int:
    """Convert evdev hat X/Y (-1..0..1) to DS4 hat 0-7, 8=released."""
    if dx == 0 and dy == 0:
        return 8
    # hat: 0=up,1=up-right,2=right,3=down-right,4=down,5=down-left,6=left,7=up-left
    table = {
        (0, -1): 0, (1, -1): 1, (1, 0): 2, (1, 1): 3,
        (0, 1): 4, (-1, 1): 5, (-1, 0): 6, (-1, -1): 7,
    }
    return table.get((dx, dy), 8)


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
# Normalized event
# ---------------------------------------------------------------------------

@dataclass
class Ds4Event:
    timestamp_us: int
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
    source: str = "synthetic"

    def to_dict(self) -> dict:
        return asdict(self)

    def to_t27_vector(self) -> str:
        """Emit a single .t27-style test vector line (space-separated ints)."""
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


# ---------------------------------------------------------------------------
# Report parsing (raw HID bytes -> Ds4Event)
# ---------------------------------------------------------------------------

def parse_report(buf: bytes, report_id: int = DEFAULT_REPORT_ID,
                 timestamp_us: int = 0, source: str = "synthetic") -> Ds4Event:
    """Parse a ds4drv USB HID input report into a normalized Ds4Event.

    buf[0] is expected to be the report ID; data starts at buf[1].
    """
    if len(buf) < DS4_REPORT_LEN:
        raise ValueError(
            f"DS4 report too short: {len(buf)} bytes, need {DS4_REPORT_LEN}"
        )

    dpad_raw = buf[5] % 16
    btn_lo = buf[5]      # cross/circle/square/triangle + dpad
    btn_hi = buf[6]      # L1/L2/L3/R1/R2/R3/share/options
    btn_misc = buf[7]    # trackpad/PS + timestamp hi

    accel_x = struct.unpack_from("<h", buf, 13)[0]
    accel_y = struct.unpack_from("<h", buf, 15)[0]
    accel_z = struct.unpack_from("<h", buf, 17)[0]

    return Ds4Event(
        timestamp_us=timestamp_us,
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
        source=source,
    )


def _hex_tokens(line: str) -> List[int]:
    """Extract hex byte values from a whitespace-separated line."""
    tokens = line.split()
    vals = []
    for t in tokens:
        t = t.strip()
        if not t:
            continue
        if t.startswith("#"):
            break
        vals.append(int(t, 16))
    return vals


def reports_from_hex_lines(lines: List[str],
                           source: str = "ds4drv") -> List[Tuple[int, bytes]]:
    """Parse '<report_id> <hex bytes...>' or '<hex bytes...>' lines.

    Returns list of (report_id, buf) where buf[0] is the report id.
    """
    reports = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        vals = _hex_tokens(line)
        if not vals:
            continue
        if vals[0] in (0x01, 0x05) and len(vals) >= DS4_REPORT_LEN:
            report_id = vals[0]
            data = vals[1:]
        else:
            report_id = DEFAULT_REPORT_ID
            data = vals
        buf = bytes([report_id]) + bytes(data)
        if len(buf) < DS4_REPORT_LEN:
            # pad with zeros so short synthetic lines still parse deterministically
            buf = buf + bytes(DS4_REPORT_LEN - len(buf))
        reports.append((report_id, buf))
    return reports


# ---------------------------------------------------------------------------
# Format detectors
# ---------------------------------------------------------------------------

_JSON_LINE = re.compile(r"^\s*\{")
_EVTEST_LINE = re.compile(r"^Event:\s+time\s")


def _detect_format(lines: List[str]) -> str:
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if _JSON_LINE.match(s):
            return "usb_sniffer"
        if _EVTEST_LINE.match(s):
            return "evtest"
        # otherwise treat as hex lines (hidraw / ds4drv)
        return "hex"
    return "hex"


# ---------------------------------------------------------------------------
# hidraw parser
# ---------------------------------------------------------------------------

def parse_hidraw(lines: List[str],
                 timestamp_us: int = 0,
                 source: str = "hidraw") -> List[Ds4Event]:
    """Parse hidraw hex-dump lines into Ds4Events."""
    events = []
    for rid, buf in reports_from_hex_lines(lines, source=source):
        events.append(parse_report(buf, rid, timestamp_us, source=source))
    return events


# ---------------------------------------------------------------------------
# usb_sniffer parser (JSON lines)
# ---------------------------------------------------------------------------

def parse_usb_sniffer(lines: List[str],
                      timestamp_us: int = 0,
                      source: str = "usb_sniffer") -> List[Ds4Event]:
    """Parse usb_sniffer JSON-lines export into Ds4Events.

    Each line is a JSON object with one of:
      * "report": "<hex bytes>"  (report id may be included as first byte)
      * "bytes":  [int, int, ...] (raw bytes; report id prepended if absent)
      * "data":   base64 or hex string
    """
    events = []
    ts = timestamp_us
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            continue
        report_id = DEFAULT_REPORT_ID
        data: List[int] = []
        raw = obj.get("report") or obj.get("bytes") or obj.get("data")
        if isinstance(raw, str):
            # hex string
            try:
                data = [int(raw[i:i+2], 16) for i in range(0, len(raw), 2)]
            except ValueError:
                continue
        elif isinstance(raw, list):
            data = [int(b) & 0xFF for b in raw]
        else:
            continue
        if data and data[0] in (0x01, 0x05):
            report_id = data[0]
            data = data[1:]
        buf = bytes([report_id]) + bytes(data)
        if len(buf) < DS4_REPORT_LEN:
            buf = buf + bytes(DS4_REPORT_LEN - len(buf))
        if "timestamp_us" in obj:
            ts = int(obj["timestamp_us"])
        events.append(parse_report(buf, report_id, ts, source=source))
    return events


# ---------------------------------------------------------------------------
# evtest parser
# ---------------------------------------------------------------------------

@dataclass
class _EvdevState:
    timestamp_us: int = 0
    left_stick_x: int = 128
    left_stick_y: int = 128
    right_stick_x: int = 128
    right_stick_y: int = 128
    l2_trigger: int = 0
    r2_trigger: int = 0
    dpad_x: int = 0
    dpad_y: int = 0
    buttons: dict = field(default_factory=dict)
    accel_x: int = 0
    accel_y: int = 0
    accel_z: int = 0


def _evdev_state_to_event(state: _EvdevState, report_id: int,
                          source: str) -> Ds4Event:
    dpad = evdev_dpad(state.dpad_x, state.dpad_y)
    # Rebuild btn_lo / btn_hi bytes for button_pressed() reuse.
    btn_lo = 0
    if state.buttons.get("cross"):
        btn_lo |= BTN_CROSS
    if state.buttons.get("circle"):
        btn_lo |= BTN_CIRCLE
    if state.buttons.get("square"):
        btn_lo |= BTN_SQUARE
    if state.buttons.get("triangle"):
        btn_lo |= BTN_TRIANGLE
    btn_hi = 0
    if state.buttons.get("l1"):
        btn_hi |= BTN_L1
    if state.buttons.get("l2_btn"):
        btn_hi |= BTN_L2
    if state.buttons.get("l3"):
        btn_hi |= BTN_L3
    if state.buttons.get("r1"):
        btn_hi |= BTN_R1
    if state.buttons.get("r2_btn"):
        btn_hi |= BTN_R2
    if state.buttons.get("r3"):
        btn_hi |= BTN_R3
    if state.buttons.get("share"):
        btn_hi |= BTN_SHARE
    if state.buttons.get("options"):
        btn_hi |= BTN_OPTIONS
    btn_misc = 0
    if state.buttons.get("trackpad"):
        btn_misc |= BTN_TRACKPAD
    if state.buttons.get("ps"):
        btn_misc |= BTN_PS

    return Ds4Event(
        timestamp_us=state.timestamp_us,
        left_stick_x=evdev_stick_normalize(state.left_stick_x),
        left_stick_y=evdev_stick_normalize(state.left_stick_y),
        right_stick_x=evdev_stick_normalize(state.right_stick_x),
        right_stick_y=evdev_stick_normalize(state.right_stick_y),
        l2_trigger=trigger_normalize(state.l2_trigger),
        r2_trigger=trigger_normalize(state.r2_trigger),
        dpad=dpad_direction(dpad),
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
        accel_x=accel_normalize(state.accel_x),
        accel_y=accel_normalize(state.accel_y),
        accel_z=accel_normalize(state.accel_z),
        report_id=report_id,
        source=source,
    )


_EVENT_LINE = re.compile(
    r"^Event:\s+time\s+([\d.]+),\s+type\s+(\d+)\s*\([^)]*\),\s+"
    r"code\s+(\d+)\s*\([^)]*\),\s+value\s+(-?\d+)"
)


def parse_evtest(lines: List[str],
                 timestamp_us: int = 0,
                 source: str = "evtest") -> List[Ds4Event]:
    """Parse Linux evtest log into Ds4Events.

    Events are grouped into reports at EV_SYN/SYN_REPORT boundaries. Each
    completed report yields one Ds4Event. If no SYN_REPORT appears, a final
    report is emitted at end of file.
    """
    events: List[Ds4Event] = []
    state = _EvdevState()
    pending = False

    def emit() -> None:
        nonlocal pending
        if pending:
            events.append(_evdev_state_to_event(state, DEFAULT_REPORT_ID,
                                                source=source))
            pending = False

    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = _EVENT_LINE.match(s)
        if not m:
            continue
        ts_str, type_s, code_s, value_s = m.groups()
        ev_type = int(type_s)
        code = int(code_s)
        value = int(value_s)
        # timestamp: "1699999999.123456" -> microseconds
        state.timestamp_us = int(float(ts_str) * 1_000_000)

        if ev_type == EV_SYN and code == SYN_REPORT:
            emit()
            state = _EvdevState()
            state.timestamp_us = state.timestamp_us
            continue

        if ev_type == EV_ABS:
            name = ABS_MAP.get(code)
            if name == "left_stick_x":
                state.left_stick_x = value
            elif name == "left_stick_y":
                state.left_stick_y = value
            elif name == "right_stick_x":
                state.right_stick_x = value
            elif name == "right_stick_y":
                state.right_stick_y = value
            elif name == "l2_trigger":
                state.l2_trigger = max(0, min(255, value))
            elif name == "r2_trigger":
                state.r2_trigger = max(0, min(255, value))
            elif name == "dpad_x":
                state.dpad_x = max(-1, min(1, value))
            elif name == "dpad_y":
                state.dpad_y = max(-1, min(1, value))
            elif name == "accel_x":
                state.accel_x = value
            elif name == "accel_y":
                state.accel_y = value
            elif name == "accel_z":
                state.accel_z = value
            pending = True

        elif ev_type == EV_KEY:
            name = BTN_MAP.get(code)
            if name is not None:
                state.buttons[name] = bool(value)
                pending = True

    emit()  # final report if file ends without SYN_REPORT
    return events


# ---------------------------------------------------------------------------
# Unified capture-file parser (auto-detects format)
# ---------------------------------------------------------------------------

@dataclass
class CaptureResult:
    format: str
    events: List[Ds4Event]
    source_file: str
    capture_sha256: str
    report_count: int


def parse_capture_file(path: str,
                       source: Optional[str] = None) -> CaptureResult:
    """Auto-detect capture format and parse into Ds4Events.

    Computes SHA256 of the source file for the evidence envelope.
    """
    p = Path(path)
    raw = p.read_bytes()
    capture_sha256 = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()

    fmt = _detect_format(lines)
    src = source or fmt

    if fmt == "usb_sniffer":
        events = parse_usb_sniffer(lines, source=src)
    elif fmt == "evtest":
        events = parse_evtest(lines, source=src)
    else:  # hex: hidraw or ds4drv
        events = parse_hidraw(lines, source=src)

    return CaptureResult(
        format=fmt,
        events=events,
        source_file=str(p),
        capture_sha256=capture_sha256,
        report_count=len(events),
    )


# ---------------------------------------------------------------------------
# Dry-run pipeline: capture -> events -> vectors -> validation report
# ---------------------------------------------------------------------------

@dataclass
class ValidationReport:
    label: str = "SUSPECT"
    source: str = "synthetic_protocol_accurate"
    capture_file: Optional[str] = None
    capture_sha256: Optional[str] = None
    captured_at: Optional[str] = None
    controller: Optional[str] = None
    format: Optional[str] = None
    reports: int = 0
    events: int = 0
    t27_vectors: int = 0
    vectors: List[str] = field(default_factory=list)
    events_json: List[dict] = field(default_factory=list)
    validation: dict = field(default_factory=dict)
    simulation: dict = field(default_factory=lambda: {
        "tool": "none",
        "status": "NOT_RUN",
    })

    def to_dict(self) -> dict:
        return asdict(self)


def dry_run(capture_file: str,
            source: Optional[str] = None,
            out_vectors: Optional[str] = None,
            out_report: Optional[str] = None,
            out_events: Optional[str] = None) -> ValidationReport:
    """Run the full dry-run pipeline on a capture file.

    capture file -> normalized events -> .t27 vectors -> validation report.

    Returns the ValidationReport and optionally writes vectors / report /
    events JSON to disk.
    """
    result = parse_capture_file(capture_file, source=source)

    vectors = [e.to_t27_vector() for e in result.events]
    events_dicts = [e.to_dict() for e in result.events]

    # Validation: every event must produce a 24-field vector with in-range
    # values (sticks -128..127, triggers 0-255, dpad -1..7, buttons 0/1,
    # accel -128..127).
    errors: List[str] = []
    for i, e in enumerate(result.events):
        vec = vectors[i]
        fields = vec.split(" ")
        if len(fields) != 24:
            errors.append(f"event {i}: expected 24 fields, got {len(fields)}")
            continue
        f = [int(x) for x in fields]
        # stick ranges
        for idx in (0, 1, 2, 3):
            if not (-128 <= f[idx] <= 127):
                errors.append(f"event {i}: stick field {idx} out of range: {f[idx]}")
        # trigger ranges
        if not (0 <= f[4] <= 255):
            errors.append(f"event {i}: l2_trigger out of range: {f[4]}")
        if not (0 <= f[5] <= 255):
            errors.append(f"event {i}: r2_trigger out of range: {f[5]}")
        # dpad
        if not (-1 <= f[6] <= 7):
            errors.append(f"event {i}: dpad out of range: {f[6]}")
        # buttons (fields 7..20) must be 0/1
        for idx in range(7, 21):
            if f[idx] not in (0, 1):
                errors.append(f"event {i}: button field {idx} not binary: {f[idx]}")
        # accel ranges (fields 21..23)
        for idx in (21, 22, 23):
            if not (-128 <= f[idx] <= 127):
                errors.append(f"event {i}: accel field {idx} out of range: {f[idx]}")

    now = datetime.now(timezone.utc).isoformat()
    report = ValidationReport(
        label="SUSPECT",
        source=source or result.format,
        capture_file=capture_file,
        capture_sha256=result.capture_sha256,
        captured_at=now,
        controller="DS4",
        format=result.format,
        reports=result.report_count,
        events=len(result.events),
        t27_vectors=len(vectors),
        vectors=vectors,
        events_json=events_dicts,
        validation={"passed": len(errors) == 0, "errors": errors},
        simulation={"tool": "none", "status": "NOT_RUN"},
    )

    if out_vectors:
        with open(out_vectors, "w") as f:
            for v in vectors:
                f.write(v + "\n")
        print(f"wrote {out_vectors} ({len(vectors)} vectors)")
    if out_events:
        with open(out_events, "w") as f:
            json.dump(events_dicts, f, indent=2)
        print(f"wrote {out_events} ({len(events_dicts)} events)")
    if out_report:
        with open(out_report, "w") as f:
            json.dump(report.to_dict(), f, indent=2)
        print(f"wrote {out_report} (label={report.label}, "
              f"vectors={report.t27_vectors}, passed={report.validation['passed']})")

    if not out_vectors and not out_report and not out_events:
        for v in vectors:
            print(v)

    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    if len(sys.argv) < 2:
        print("usage: ps4_bridge.py <capture_file> "
              "[--vectors out.vec] [--json out.json] [--report out.report.json]",
              file=sys.stderr)
        return 2

    capture_file = sys.argv[1]
    out_vectors = None
    out_events = None
    out_report = None
    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--vectors" and i + 1 < len(args):
            out_vectors = args[i + 1]
            i += 2
        elif args[i] == "--json" and i + 1 < len(args):
            out_events = args[i + 1]
            i += 2
        elif args[i] == "--report" and i + 1 < len(args):
            out_report = args[i + 1]
            i += 2
        else:
            i += 1

    try:
        dry_run(capture_file, out_vectors=out_vectors,
                out_events=out_events, out_report=out_report)
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
