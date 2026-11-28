#!/usr/bin/env python3
"""
test_dry_run.py — verify the dry-run pipeline:

    capture file -> normalized events -> .t27 vectors -> validation report

Every emitted report is SUSPECT-labelled (synthetic captures). Nothing
claims MEASURED until real hardware is connected.

Run:
    python3 tests/test_dry_run.py
"""

import hashlib
import json
import os
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "host"))

from ps4_bridge import dry_run, parse_capture_file

CAPTURES = os.path.join(REPO, "tests", "captures")

FAILURES = []


def check(name, got, want):
    if got != want:
        FAILURES.append(f"{name}: got {got!r}, want {want!r}")
        print(f"  FAIL {name}: got {got!r} want {want!r}")
    else:
        print(f"  ok   {name}: {got!r}")


def run_all_formats():
    """Dry-run over every capture format; each must produce a valid report."""
    for fname in ("synthetic_hidraw.txt", "synthetic_evtest.log",
                  "synthetic_usb_sniffer.jsonl"):
        path = os.path.join(CAPTURES, fname)
        print(f"== dry-run {fname} ==")
        with tempfile.TemporaryDirectory() as td:
            vec = os.path.join(td, "out.vec")
            evt = os.path.join(td, "out.json")
            rep = os.path.join(td, "report.json")
            report = dry_run(path, out_vectors=vec, out_report=rep,
                             out_events=evt)

            # Label must be SUSPECT, never MEASURED
            check(f"{fname} label", report.label, "SUSPECT")
            check(f"{fname} source", report.source,
                  {"synthetic_hidraw.txt": "hex",
                   "synthetic_evtest.log": "evtest",
                   "synthetic_usb_sniffer.jsonl": "usb_sniffer"}[fname])
            check(f"{fname} controller", report.controller, "DS4")
            check(f"{fname} capture_sha256", report.capture_sha256,
                  hashlib.sha256(open(path, "rb").read()).hexdigest())
            check(f"{fname} reports>0", report.reports > 0, True)
            check(f"{fname} events>0", report.events > 0, True)
            check(f"{fname} vectors==events", report.t27_vectors,
                  report.events)
            # Validation must pass
            check(f"{fname} validation passed", report.validation["passed"],
                  True)
            check(f"{fname} no errors", report.validation["errors"], [])
            # Simulation not run (no hardware / no iverilog invocation here)
            check(f"{fname} sim status", report.simulation["status"],
                  "NOT_RUN")

            # Vector file line count == events
            with open(vec) as f:
                vec_lines = [l for l in f.read().splitlines() if l.strip()]
            check(f"{fname} vec file lines", len(vec_lines), report.events)
            # Each vector has 24 fields
            for i, line in enumerate(vec_lines):
                fields = line.split()
                check(f"{fname} vector {i} 24 fields", len(fields), 24)

            # Events JSON parses and matches count
            with open(evt) as f:
                events = json.load(f)
            check(f"{fname} events json count", len(events), report.events)

            # Report JSON parses and has the evidence envelope keys
            with open(rep) as f:
                rep_dict = json.load(f)
            for key in ("label", "source", "capture_file",
                        "capture_sha256", "captured_at", "controller",
                        "format", "reports", "events", "t27_vectors",
                        "validation", "simulation"):
                check(f"{fname} report has {key}", key in rep_dict, True)


def test_short_report_errors():
    """A capture file with no parseable reports yields empty (not crash)."""
    print("== empty / no-report capture ==")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write("# only comments\n")
        empty_path = f.name
    try:
        report = dry_run(empty_path)
        check("empty capture events", report.events, 0)
        check("empty capture vectors", report.t27_vectors, 0)
        check("empty capture label SUSPECT", report.label, "SUSPECT")
    finally:
        os.unlink(empty_path)


def test_report_template_shape():
    """Validation report matches the evidence/template.json shape."""
    print("== evidence template shape ==")
    template = json.load(open(os.path.join(REPO, "evidence", "template.json")))
    path = os.path.join(CAPTURES, "synthetic_hidraw.txt")
    report = dry_run(path)
    rep_dict = report.to_dict()
    for key in template:
        check(f"template key {key} present", key in rep_dict, True)
    check("label is SUSPECT", rep_dict["label"], "SUSPECT")


def test_parse_capture_file_direct():
    """parse_capture_file returns a CaptureResult with expected fields."""
    print("== parse_capture_file direct ==")
    path = os.path.join(CAPTURES, "synthetic_evtest.log")
    result = parse_capture_file(path)
    check("result.format", result.format, "evtest")
    check("result.report_count>0", result.report_count > 0, True)
    check("result.capture_sha256 len", len(result.capture_sha256), 64)


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
print()
if FAILURES:
    print(f"FAIL: {len(FAILURES)} failure(s):")
    for f in FAILURES:
        print(f"  - {f}")
    sys.exit(1)
print("PASS: all dry-run checks passed")
sys.exit(0)
