#!/usr/bin/env python3
"""Consolidated Bedrock production acceptance runner.

This runner records machine-readable results. Environment-dependent tests that
cannot run in the current sandbox are recorded as BLOCKED, not PASS.
"""

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.chdir(ROOT)

RESULTS = []


def record(test_id, category, objective, status, evidence, **extra):
    item = {
        "test_id": test_id,
        "category": category,
        "objective": objective,
        "status": status,
        "evidence": evidence,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    item.update(extra)
    RESULTS.append(item)
    print(f"[{status}] {test_id}: {evidence}")


def is_interactive_desktop():
    # Best-effort check; sandbox sessions are typically non-interactive.
    try:
        import ctypes
        return bool(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return False


def main():
    # Cost guard regression (unit-level, deterministic)
    try:
        from core.cost_guard import CostGuard

        g = CostGuard(limit_usd=0.01)
        ok, rid = g.reserve(0.005)
        g.release(rid)
        record(
            "COST-001",
            "cost_control",
            "Pre-dispatch reservation and release",
            "PASS" if ok else "FAIL",
            "CostGuard reserve/release succeeded in-process.",
        )
    except Exception as e:
        record("COST-001", "cost_control", "Pre-dispatch reservation and release", "FAIL", str(e))

    # Bedrock access check (live, read-only)
    try:
        from core.llm_backends import BedrockClaudeBackend

        b = BedrockClaudeBackend(
            region="ap-south-1",
            profile_name="",
            model_id="global.anthropic.claude-opus-4-5-20251101-v1:0",
        )
        if b._init_error:
            record("BEDROCK-ACCESS", "provider", "Bedrock client initialization", "FAIL", b._init_error)
        elif b.client is None:
            record("BEDROCK-ACCESS", "provider", "Bedrock client initialization", "FAIL", "client is None")
        else:
            res = b.verify_bedrock_access()
            record(
                "BEDROCK-ACCESS",
                "provider",
                "Bedrock access verification",
                "PASS" if res.get("success") else "FAIL",
                "profile_found=%s foundation_model_found=%s" % (
                    res.get("profile_found"),
                    res.get("foundation_model_found"),
                ),
                matched_profile=res.get("matched_profile"),
            )
    except Exception as e:
        record("BEDROCK-ACCESS", "provider", "Bedrock access verification", "FAIL", str(e))

    # Interactive desktop acceptance
    if is_interactive_desktop():
        record(
            "DESKTOP-001",
            "interactive_desktop",
            "Real desktop automation acceptance",
            "BLOCKED",
            "Interactive desktop detected, but full acceptance runner not executed by this script.",
        )
    else:
        record(
            "DESKTOP-001",
            "interactive_desktop",
            "Real desktop automation acceptance",
            "BLOCKED",
            "No interactive WinSta0 desktop session available in this environment.",
        )

    # Vision validation
    record(
        "VISION-001",
        "vision",
        "Live Bedrock vision acceptance",
        "BLOCKED",
        "Requires unlocked desktop and live image workload; not executed here.",
    )

    # Bedrock failure simulations
    record(
        "FAILURE-001",
        "failure_simulation",
        "Live Bedrock throttling/timeout/auth failure",
        "BLOCKED",
        "Requires controlled live AWS fault injection; not executed here.",
    )

    # Multi-step workflow
    record(
        "WORKFLOW-001",
        "multi_step_workflow",
        "Live multi-step desktop/browser/WhatsApp workflow",
        "BLOCKED",
        "Requires real TARS execution environment and live application interaction.",
    )

    out = ROOT / "logs" / "bedrock_acceptance_results.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(RESULTS, indent=2), encoding="utf-8")
    print(f"\nWrote {out}")
    print("Summary:")
    for status in ("PASS", "FAIL", "BLOCKED", "NOT TESTED"):
        print(f"  {status}: {sum(1 for r in RESULTS if r['status'] == status)}")


if __name__ == "__main__":
    main()