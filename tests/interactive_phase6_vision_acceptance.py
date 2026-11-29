"""Standalone Interactive Phase 6 Visual Desktop Acceptance Runner (WinSta0\\Default).

Run directly from an unlocked interactive Windows console terminal:

    python tests/interactive_phase6_vision_acceptance.py
    python tests/interactive_phase6_vision_acceptance.py --with-bedrock

Strictly inspects active window station / desktop before executing live GUI vision tests.
If executed from a non-default sandbox desktop (WinSta0\\exebox-...), desktop scenarios
are honestly marked BLOCKED_BY_SANDBOX_DESKTOP rather than faked.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.vision import prepare_image_payload
from core.visual_agent import VisualDesktopController, compute_image_diff_ratio, visual_verify
from tests.interactive_desktop_acceptance import (
    _snapshot_pids,
    _terminate_new_pids,
    inspect_desktop_session,
)
from tools import gui_tools as gui
from tools import os_tools


def run_acceptance(*, with_bedrock: bool = False) -> Dict[str, Any]:
    session = inspect_desktop_session()
    report: Dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "with_bedrock": bool(with_bedrock),
        "session": session,
        "scenarios": {},
    }

    if not session.get("is_interactive_default"):
        for key in (
            "V1_real_screenshot_and_preprocess",
            "V2_notepad_launch_and_pixel_diff_verify",
            "V3_structured_visual_scene_analysis",
            "V4_closed_loop_visual_controller",
        ):
            report["scenarios"][key] = {
                "status": "BLOCKED_BY_SANDBOX_DESKTOP",
                "reason": (
                    f"Executed in isolated desktop {session.get('window_station')}\\{session.get('thread_desktop')}; "
                    "live visual GUI acceptance must run inside interactive WinSta0\\Default."
                ),
            }
        report["overall_status"] = "BLOCKED_BY_SANDBOX_DESKTOP"
        return report

    # V1: Real desktop capture + Pillow preprocessing pipeline
    shot1 = gui.take_screenshot(f"phase6_v1_before_{int(time.time())}.png")
    prep1, err1 = prepare_image_payload(shot1["filepath"]) if shot1.get("success") and shot1.get("filepath") else (None, shot1.get("error"))
    v1_ok = bool(shot1.get("success") and prep1 is not None)
    report["scenarios"]["V1_real_screenshot_and_preprocess"] = {
        "status": "PASS" if v1_ok else "FAIL",
        "screenshot_path": shot1.get("filepath"),
        "image": prep1.metadata_dict() if prep1 else None,
        "error": err1,
    }

    # V2: Launch Notepad, type sentinel text, capture after screenshot, compute pixel diff & offline verify
    before_pids = _snapshot_pids({"notepad.exe"})
    notepad_shot = None
    diff_res = None
    verify_res = None
    v2_ok = False
    v2_err = None
    try:
        launch = os_tools.launch_application("notepad")
        time.sleep(1.0)
        focused = gui.focus_window("Notepad")
        if focused.get("success"):
            gui.type_text("TARS Phase 6 visual check")
            time.sleep(0.4)
        shot2 = gui.take_screenshot(f"phase6_v2_notepad_{int(time.time())}.png")
        notepad_shot = shot2.get("filepath")
        if v1_ok and notepad_shot:
            diff_res = compute_image_diff_ratio(shot1["filepath"], notepad_shot)
            verify_res = visual_verify(
                "Verify Notepad launched and changed the desktop screen",
                before_screenshot=shot1["filepath"],
                after_screenshot=notepad_shot,
                expected_window="Notepad",
                vision_provider="bedrock" if with_bedrock else None,
            )
            v2_ok = bool(launch.get("success") and diff_res.get("screen_changed") and verify_res.get("verified"))
        else:
            v2_err = "Screenshot prerequisite failed."
    except Exception as exc:
        v2_err = str(exc)
    finally:
        gui.close_active_window()
        time.sleep(0.3)
        _terminate_new_pids(before_pids, {"notepad.exe"})

    report["scenarios"]["V2_notepad_launch_and_pixel_diff_verify"] = {
        "status": "PASS" if v2_ok else "FAIL",
        "after_screenshot": notepad_shot,
        "diff": diff_res,
        "verify": verify_res,
        "error": v2_err,
    }

    # V3: Optional live structured Bedrock scene description on real desktop
    if not with_bedrock:
        report["scenarios"]["V3_structured_visual_scene_analysis"] = {
            "status": "SKIPPED_NO_CLOUD_FLAG",
            "reason": "Pass --with-bedrock to execute live paid Claude Opus 4.5 vision on the real desktop screenshot.",
        }
    else:
        scene_res = gui.inspect_screen(
            "Identify visible windows and active controls cleanly.",
            structured=True,
            vision_provider="bedrock",
        )
        v3_ok = bool(scene_res.get("success") and scene_res.get("vision_used") and (scene_res.get("visual_scene") or {}).get("structured"))
        report["scenarios"]["V3_structured_visual_scene_analysis"] = {
            "status": "PASS" if v3_ok else "FAIL",
            "result": scene_res,
        }

    # V4: End-to-end closed-loop VisualDesktopController on interactive desktop
    if not with_bedrock:
        report["scenarios"]["V4_closed_loop_visual_controller"] = {
            "status": "SKIPPED_NO_CLOUD_FLAG",
            "reason": "Pass --with-bedrock to execute closed-loop Bedrock Opus 4.5 visual controller on desktop.",
        }
    else:
        before_pids = _snapshot_pids({"notepad.exe"})
        v4_res: Dict[str, Any] = {}
        try:
            os_tools.launch_application("notepad")
            time.sleep(1.0)
            gui.focus_window("Notepad")
            time.sleep(0.3)
            ctrl = VisualDesktopController(vision_provider="bedrock", max_attempts=3, settle_seconds=0.4)
            v4_res = ctrl.run(
                "Type 'TARS_VISUAL_LOOP_OK' into the open Notepad editor so the text is visible on screen."
            )
            # Clear text cleanly before close so no Save prompt hangs cleanup
            gui.press_keys(["ctrl", "a"])
            time.sleep(0.1)
            gui.press_keys(["backspace"])
            time.sleep(0.1)
        except Exception as exc:
            v4_res = {"success": False, "error": str(exc)}
        finally:
            gui.close_active_window()
            time.sleep(0.3)
            _terminate_new_pids(before_pids, {"notepad.exe"})

        report["scenarios"]["V4_closed_loop_visual_controller"] = {
            "status": "PASS" if v4_res.get("success") else "FAIL",
            "result": v4_res,
        }

    statuses = [s["status"] for s in report["scenarios"].values()]
    report["overall_status"] = "FAIL" if "FAIL" in statuses else "PASS"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Interactive Phase 6 Desktop Vision Acceptance Runner")
    parser.add_argument("--with-bedrock", action="store_true", help="Enable live Bedrock Claude Opus 4.5 vision call")
    args = parser.parse_args()

    out = run_acceptance(with_bedrock=args.with_bedrock)
    logs_dir = ROOT / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    out_file = logs_dir / "interactive_phase6_vision_results.json"
    out_file.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"Saved report -> {out_file}")
    print(f"Overall status: {out['overall_status']}")
    return 0 if out["overall_status"] == "PASS" else 2 if out["overall_status"] == "BLOCKED_BY_SANDBOX_DESKTOP" else 1


if __name__ == "__main__":
    raise SystemExit(main())
