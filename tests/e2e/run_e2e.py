#!/usr/bin/env python3
"""Unified CLI runner for the Shluz 4-tier opaque-box E2E test suite."""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import unittest
from pathlib import Path
from typing import Any

E2E_DIR = Path(__file__).resolve().parent
ROOT_DIR = E2E_DIR.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

TIER_MODULES: dict[str, str] = {
    "1": "test_tier1_features.py",
    "2": "test_tier2_boundaries.py",
    "3": "test_tier3_cross_feature.py",
    "4": "test_tier4_scenarios.py",
}


class _TrackingResult(unittest.TextTestResult):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.passed_count = 0

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        self.passed_count += 1


def _run_pattern(pattern: str, verbosity: int, stream: Any) -> tuple[_TrackingResult, float]:
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(E2E_DIR), pattern=pattern, top_level_dir=str(ROOT_DIR))
    runner = unittest.TextTestRunner(stream=stream, verbosity=verbosity, resultclass=_TrackingResult)
    t0 = time.monotonic()
    result = runner.run(suite)
    dt = time.monotonic() - t0
    return result, dt  # type: ignore[return-value]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Shluz E2E Test Runner")
    ap.add_argument("--tier", choices=("1", "2", "3", "4", "all"), default="all", help="Select E2E tier")
    ap.add_argument("--self-check", action="store_true", help="Run harness self-verification suite")
    ap.add_argument("--json", action="store_true", help="Emit JSON summary report")
    ap.add_argument("-v", "--verbose", action="store_true", help="Verbose unittest output")
    args = ap.parse_args(argv)

    verbosity = 2 if args.verbose else 1
    out_stream: Any = io.StringIO() if args.json else sys.stdout

    if args.self_check:
        res, dt = _run_pattern("test_harness_selftest.py", verbosity, out_stream)
        ok = res.wasSuccessful() and res.testsRun > 0 and len(res.skipped) == 0
        if args.json:
            payload = {
                "ok": ok,
                "self_check": True,
                "total": res.testsRun,
                "passed": res.passed_count,
                "failed": len(res.failures),
                "errors": len(res.errors),
                "skipped": len(res.skipped),
                "duration_sec": round(dt, 3),
                "failures": [
                    {"test": str(t), "kind": "failure", "trace": tb.strip().splitlines()[-1] if tb and tb.strip() else ""}
                    for t, tb in res.failures
                ]
                + [
                    {"test": str(t), "kind": "error", "trace": tb.strip().splitlines()[-1] if tb and tb.strip() else ""}
                    for t, tb in res.errors
                ],
            }
            sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0 if ok else 1

    tiers_to_run = list(TIER_MODULES.keys()) if args.tier == "all" else [args.tier]
    tier_reports: dict[str, Any] = {}
    all_failures: list[dict[str, str]] = []
    total_run = 0
    total_passed = 0
    total_failed = 0
    total_errors = 0
    total_skipped = 0
    t_all = time.monotonic()

    for tier_id in tiers_to_run:
        pat = TIER_MODULES[tier_id]
        if not args.json:
            sys.stdout.write(f"\n=== Running Tier {tier_id} ({pat}) ===\n")
            sys.stdout.flush()
        res, dt = _run_pattern(pat, verbosity, out_stream)
        total_run += res.testsRun
        total_passed += res.passed_count
        total_failed += len(res.failures)
        total_errors += len(res.errors)
        total_skipped += len(res.skipped)
        tier_ok = res.wasSuccessful() and res.testsRun > 0 and len(res.skipped) == 0
        tier_reports[f"tier{tier_id}"] = {
            "ok": tier_ok,
            "total": res.testsRun,
            "passed": res.passed_count,
            "failed": len(res.failures),
            "errors": len(res.errors),
            "skipped": len(res.skipped),
            "duration_sec": round(dt, 3),
        }
        for t, tb in res.failures:
            all_failures.append({"tier": tier_id, "test": str(t), "kind": "failure", "summary": tb.strip().splitlines()[-1] if tb and tb.strip() else ""})
        for t, tb in res.errors:
            all_failures.append({"tier": tier_id, "test": str(t), "kind": "error", "summary": tb.strip().splitlines()[-1] if tb and tb.strip() else ""})

    total_dt = time.monotonic() - t_all
    all_ok = total_run > 0 and total_failed == 0 and total_errors == 0 and total_skipped == 0

    if args.json:
        report = {
            "ok": all_ok,
            "total": total_run,
            "passed": total_passed,
            "failed": total_failed,
            "errors": total_errors,
            "skipped": total_skipped,
            "duration_sec": round(total_dt, 3),
            "tiers": tier_reports,
            "failures": all_failures,
        }
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(
            f"\nSummary: total={total_run} passed={total_passed} failed={total_failed} "
            f"errors={total_errors} skipped={total_skipped} duration={total_dt:.2f}s\n"
        )

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
