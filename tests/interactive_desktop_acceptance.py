"""Standalone Interactive Windows Desktop Acceptance Runner (WinSta0\\Default).

Run directly from an unlocked interactive Windows console terminal
(PowerShell / Command Prompt in WinSta0\\Default):

    python tests/interactive_desktop_acceptance.py

This runner strictly verifies the active desktop station and thread/input
desktop before attempting GUI sign-off tests. When executed from an isolated
non-default desktop (such as WinSta0\\exebox-...), it marks desktop GUI scenarios
as BLOCKED_BY_SANDBOX_DESKTOP instead of reporting simulated or false passes.
"""
from __future__ import annotations

import argparse
import ctypes
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psutil
import pyautogui
import win32api
import win32con
import win32gui
import win32process
import win32service

from tools import browser_automation as ba
from tools import gui_tools as gui
from tools import interaction_tools as it
from tools import os_tools
from tools import ui_automation as uia
from tools.verification import verify_action


UOI_NAME = 2


def _uoi_name(handle: Any) -> str:
    if not handle:
        return "UNKNOWN"
    try:
        buf = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_uint(0)
        ok = ctypes.windll.user32.GetUserObjectInformationW(
            int(handle),
            UOI_NAME,
            ctypes.byref(buf),
            ctypes.sizeof(buf),
            ctypes.byref(needed),
        )
        if ok:
            return str(buf.value)
    except Exception:
        pass
    return "UNKNOWN"


def inspect_desktop_session() -> Dict[str, Any]:
    """Captures exact WinSta0 / desktop isolation state without crossing boundaries."""
    hwinsta = None
    hdesk = None
    in_desk = None
    try:
        hwinsta = win32service.GetProcessWindowStation()
    except Exception:
        pass
    try:
        hdesk = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    except Exception:
        pass
    try:
        in_desk = win32service.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
    except Exception:
        in_desk = None

    winsta_name = _uoi_name(hwinsta)
    thread_desk = _uoi_name(hdesk)
    input_desk = _uoi_name(in_desk) if in_desk else "UNAVAILABLE"

    if in_desk:
        try:
            win32service.CloseDesktop(in_desk)
        except Exception:
            pass

    fg_hwnd = 0
    fg_title = ""
    try:
        fg_hwnd = int(win32gui.GetForegroundWindow() or 0)
        if fg_hwnd:
            fg_title = win32gui.GetWindowText(fg_hwnd) or ""
    except Exception:
        pass

    enum_count = 0
    enum_err = None
    try:
        wins: List[int] = []

        def _cb(hwnd: int, _p: Any) -> bool:
            if win32gui.IsWindowVisible(hwnd):
                wins.append(hwnd)
            return True

        win32gui.EnumWindows(_cb, None)
        enum_count = len(wins)
    except Exception as exc:
        enum_err = f"{type(exc).__name__}: {exc}"

    is_default = (winsta_name.lower() == "winsta0") and (thread_desk.lower() == "default")
    return {
        "pid": os.getpid(),
        "window_station": winsta_name,
        "thread_desktop": thread_desk,
        "input_desktop": input_desk,
        "is_interactive_default": is_default,
        "screen_dimensions": gui.get_screen_dimensions(),
        "initial_cursor": gui.get_mouse_position(),
        "initial_foreground_hwnd": fg_hwnd,
        "initial_foreground_title": fg_title,
        "initial_visible_windows": enum_count,
        "enum_windows_error": enum_err,
    }


def _snapshot_pids(proc_names: Set[str]) -> Set[int]:
    out: Set[int] = set()
    targets = {p.lower() for p in proc_names}
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = (proc.info.get("name") or "").lower()
            if name in targets:
                out.add(int(proc.info["pid"]))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return out


def _terminate_new_pids(before_pids: Set[int], proc_names: Set[str]) -> List[int]:
    killed: List[int] = []
    targets = {p.lower() for p in proc_names}
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pid = int(proc.info["pid"])
            name = (proc.info.get("name") or "").lower()
            if name in targets and pid not in before_pids:
                proc.terminate()
                killed.append(pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return killed


def _visible_windows_by_proc_or_title(proc_names: Set[str], title_substr: str = "") -> List[Dict[str, Any]]:
    matches: List[Dict[str, Any]] = []
    targets = {p.lower() for p in proc_names}
    sub = title_substr.lower()
    try:
        def _cb(hwnd: int, _p: Any) -> bool:
            try:
                if win32gui.IsWindowVisible(hwnd):
                    title = (win32gui.GetWindowText(hwnd) or "").strip()
                    _, pid = win32process.GetWindowThreadProcessId(hwnd)
                    pname = (psutil.Process(pid).name() or "").lower()
                    if title and ((pname in targets) or (sub and sub in title.lower())):
                        matches.append({
                            "hwnd": int(hwnd),
                            "pid": int(pid),
                            "process": pname,
                            "title": title,
                            "class": win32gui.GetClassName(hwnd) or "",
                            "rect": list(win32gui.GetWindowRect(hwnd)),
                        })
            except Exception:
                pass
            return True

        win32gui.EnumWindows(_cb, None)
    except Exception:
        pass
    return matches


def _wait_for_new_window(
    before_hwnds: Set[int],
    before_pids: Set[int],
    proc_names: Set[str],
    title_substr: str = "",
    timeout: float = 6.0,
) -> Tuple[Set[int], List[Dict[str, Any]]]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        after_pids = _snapshot_pids(proc_names)
        new_pids = after_pids - before_pids
        all_wins = _visible_windows_by_proc_or_title(proc_names, title_substr=title_substr)
        new_wins = [w for w in all_wins if w["hwnd"] not in before_hwnds]
        if new_wins:
            return new_pids, new_wins
        time.sleep(0.2)
    after_pids = _snapshot_pids(proc_names)
    new_pids = after_pids - before_pids
    all_wins = _visible_windows_by_proc_or_title(proc_names, title_substr=title_substr)
    new_wins = [w for w in all_wins if w["hwnd"] not in before_hwnds]
    return new_pids, new_wins


class _MiniHubHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/":
            body = (
                "<!doctype html><html><head><title>TARS Default Sign-Off Hub</title></head>"
                "<body><button id='okBtn' onclick=\"document.getElementById('out').innerText='SIGNED_OFF_DOM'\">Verify</button>"
                "<div id='out'>WAIT</div></body></html>"
            )
        else:
            body = "<!doctype html><html><body>Not Found</body></html>"
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _clear_notepad_buffer_and_close(hwnd: int) -> None:
    """Clears unsaved Notepad content before closing so Save prompt does not linger."""
    try:
        win32gui.SetForegroundWindow(hwnd)
        time.sleep(0.15)
    except Exception:
        pass
    try:
        if int(win32gui.GetForegroundWindow() or 0) == int(hwnd):
            gui.press_keys(["ctrl", "a"])
            time.sleep(0.05)
            gui.press_keys(["backspace"])
            time.sleep(0.1)
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        time.sleep(0.25)
    except Exception:
        pass


def run_interactive_acceptance(output_path: Path, run_browser_check: bool = True) -> Dict[str, Any]:
    env = inspect_desktop_session()
    results: Dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "environment": env,
        "scenarios": [],
    }
    scenarios: List[Dict[str, Any]] = results["scenarios"]

    def record(cid: str, title: str, status: str, layer: str, evidence: Dict[str, Any], notes: str = "") -> None:
        scenarios.append({
            "id": cid,
            "title": title,
            "status": status,
            "layer_verified": layer,
            "evidence": evidence,
            "notes": notes,
        })
        print(f"[{status}] {cid}: {notes}", flush=True)

    if not env["is_interactive_default"]:
        msg = (
            f"Refusing interactive GUI sign-off inside non-default desktop "
            f"'{env['window_station']}\\{env['thread_desktop']}'. "
            "Run this script directly from a PowerShell/CMD window inside WinSta0\\Default."
        )
        for cid, title in (
            ("S1_MouseMovementAndReadback", "Real mouse movement & cursor readback"),
            ("S2_NotepadTypingFocusAndShortcuts", "Notepad launch, focus, typing, shortcuts & readback"),
            ("S3_RealScreenshotCapture", "Actual Windows GDI screenshot capture"),
            ("S4_WindowSnappingAndAppInteraction", "Window snapping, resize & focus restore"),
        ):
            record(cid, title, "BLOCKED_BY_SANDBOX_DESKTOP", "desktop_blocked", {"environment": env}, msg)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
        print(f"\nSaved blocked diagnostic -> {output_path}", flush=True)
        return results

    orig_clip = os_tools.read_clipboard()
    orig_cursor = env["initial_cursor"]
    dims = env["screen_dimensions"]
    sw, sh = int(dims.get("width", 1920)), int(dims.get("height", 1080))
    before_np = _snapshot_pids({"notepad.exe"})
    before_np_hwnds = {w["hwnd"] for w in _visible_windows_by_proc_or_title({"notepad.exe"}, title_substr="notepad")}
    spawned_hwnd: Optional[int] = None

    try:
        # -----------------------------------------------------------------
        # S1: REAL MOUSE MOVEMENT & CURSOR READBACK
        # -----------------------------------------------------------------
        tx1, ty1 = max(120, int(sw * 0.35)), max(120, int(sh * 0.35))
        mv_abs = gui.move_mouse(tx1, ty1, duration=0.12)
        time.sleep(0.05)
        pos1 = win32api.GetCursorPos()
        abs_ok = abs(pos1[0] - tx1) <= 4 and abs(pos1[1] - ty1) <= 4

        dx, dy = 85, -45
        mv_rel = gui.move_mouse_relative(dx, dy, duration=0.12)
        time.sleep(0.05)
        pos2 = win32api.GetCursorPos()
        rel_ok = abs(pos2[0] - (pos1[0] + dx)) <= 4 and abs(pos2[1] - (pos1[1] + dy)) <= 4

        # Restore cursor politely
        try:
            pyautogui.moveTo(orig_cursor["x"], orig_cursor["y"], duration=0.05)
        except Exception:
            pass

        s1_ok = bool(mv_abs.get("success") and mv_rel.get("success") and abs_ok and rel_ok)
        record(
            "S1_MouseMovementAndReadback",
            "Real mouse movement & cursor readback",
            "PASS" if s1_ok else "FAIL",
            "winsta0_default_os_cursor",
            {
                "initial_cursor": orig_cursor,
                "target_abs": [tx1, ty1],
                "move_mouse_res": mv_abs,
                "readback_abs": list(pos1),
                "abs_within_4px": abs_ok,
                "delta_rel": [dx, dy],
                "move_mouse_relative_res": mv_rel,
                "readback_rel": list(pos2),
                "rel_within_4px": rel_ok,
            },
            f"Absolute move readback={pos1} (target={(tx1, ty1)}); relative move readback={pos2}.",
        )

        # -----------------------------------------------------------------
        # S2: NOTEPAD LAUNCH, FOCUS, TYPING, SHORTCUTS & UIA READBACK
        # -----------------------------------------------------------------
        np_launch = os_tools.launch_application("notepad")
        new_np_pids, np_wins = _wait_for_new_window(
            before_np_hwnds, before_np, {"notepad.exe"}, title_substr="notepad", timeout=6.0
        )
        if np_wins:
            spawned_hwnd = int(np_wins[0]["hwnd"])

        if spawned_hwnd is None:
            record(
                "S2_NotepadTypingFocusAndShortcuts",
                "Notepad launch, focus, typing, shortcuts & readback",
                "FAIL",
                "winsta0_default_gui_window",
                {"notepad_launch": np_launch, "spawned_pids": sorted(new_np_pids), "before_hwnds": sorted(before_np_hwnds)},
                "Did not detect a dedicated newly spawned Notepad HWND (refusing to type into pre-existing user Notepad windows).",
            )
            record(
                "S3_RealScreenshotCapture",
                "Actual Windows GDI screenshot capture",
                "FAIL",
                "real_gdi_screenshot",
                {},
                "Skipped because S2 could not isolate a dedicated test Notepad HWND.",
            )
            record(
                "S4_WindowSnappingAndAppInteraction",
                "Window snapping, maximize/minimize & app interaction",
                "FAIL",
                "winsta0_default_hwnd_rect",
                {},
                "Skipped because S2 could not isolate a dedicated test Notepad HWND.",
            )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
            return results

        focus_query = "untitled" if before_np_hwnds else "notepad"
        foc_res = gui.focus_window(focus_query)
        time.sleep(0.2)
        fg_after_focus = int(win32gui.GetForegroundWindow() or 0)
        if fg_after_focus != spawned_hwnd:
            # Ensure our dedicated spawned window holds foreground rather than any existing Notepad window
            try:
                win32gui.SetForegroundWindow(spawned_hwnd)
                time.sleep(0.15)
                fg_after_focus = int(win32gui.GetForegroundWindow() or 0)
            except Exception:
                pass
        fg_title_after_focus = win32gui.GetWindowText(fg_after_focus) if fg_after_focus else ""
        active_uia = uia.get_active_window()
        uia_elems = uia.get_ui_elements(window_title=fg_title_after_focus or "Notepad")
        v_active_ok = verify_action("active_window:Notepad")
        v_active_neg = verify_action("active_window:DefinitelyNotOpenWindow999")

        # Click inside spawned Notepad client area only if it holds foreground
        click_editor_res = None
        if fg_after_focus == spawned_hwnd:
            l, t, r, b = win32gui.GetWindowRect(spawned_hwnd)
            cx = l + (r - l) // 2
            cy = t + (b - t) // 2
            click_editor_res = gui.click_coordinate(cx, cy)
            time.sleep(0.15)

        token_ascii = f"TARS_DESKTOP_SIGNOFF_{int(time.time())}"
        type_res = (
            gui.type_text(token_ascii, interval=0.005, press_enter=True)
            if int(win32gui.GetForegroundWindow() or 0) == spawned_hwnd
            else {"success": False, "error": "Dedicated Notepad HWND is not foreground."}
        )
        time.sleep(0.12)
        ascii_readback_ok = False
        clip_after_ascii: Dict[str, Any] = {}
        if int(win32gui.GetForegroundWindow() or 0) == spawned_hwnd and type_res.get("success"):
            os_tools.write_clipboard("__CLEAR__")
            gui.press_keys(["ctrl", "a"])
            time.sleep(0.08)
            gui.press_keys(["ctrl", "c"])
            time.sleep(0.12)
            clip_after_ascii = os_tools.read_clipboard()
            ascii_readback_ok = token_ascii in str(clip_after_ascii.get("content") or "")

        token_uni = "TARS_UNICODE_VERIFIED — Δ"
        smart_type_res = (
            it.smart_type(token_uni, press_enter=False)
            if int(win32gui.GetForegroundWindow() or 0) == spawned_hwnd
            else {"success": False, "error": "Dedicated Notepad HWND is not foreground."}
        )
        time.sleep(0.12)
        uni_readback_ok = False
        clip_after_uni: Dict[str, Any] = {}
        if int(win32gui.GetForegroundWindow() or 0) == spawned_hwnd and smart_type_res.get("success"):
            os_tools.write_clipboard("__CLEAR2__")
            gui.press_keys(["ctrl", "a"])
            time.sleep(0.08)
            gui.press_keys(["ctrl", "c"])
            time.sleep(0.12)
            clip_after_uni = os_tools.read_clipboard()
            uni_readback_ok = token_uni in str(clip_after_uni.get("content") or "")

        focus_verified = (fg_after_focus == spawned_hwnd) and ("notepad" in fg_title_after_focus.lower())
        s2_ok = (
            bool(np_launch.get("success"))
            and bool(foc_res.get("success"))
            and focus_verified
            and bool(v_active_ok.get("verified"))
            and not bool(v_active_neg.get("verified"))
            and bool(type_res.get("success"))
            and ascii_readback_ok
            and bool(smart_type_res.get("success"))
            and uni_readback_ok
        )
        record(
            "S2_NotepadTypingFocusAndShortcuts",
            "Notepad launch, focus, typing, shortcuts & readback",
            "PASS" if s2_ok else "FAIL",
            "winsta0_default_gui_window",
            {
                "notepad_launch": np_launch,
                "spawned_pids": sorted(new_np_pids),
                "visible_notepad_windows": np_wins,
                "focus_window_res": foc_res,
                "foreground_hwnd": fg_after_focus,
                "foreground_title": fg_title_after_focus,
                "uia_active_window": active_uia,
                "uia_elements_count": uia_elems.get("count", 0),
                "verify_active_notepad": v_active_ok,
                "verify_active_negative": v_active_neg,
                "click_editor_res": click_editor_res,
                "type_text_token": token_ascii,
                "clipboard_after_ascii": clip_after_ascii,
                "ascii_readback_ok": ascii_readback_ok,
                "smart_type_token": token_uni,
                "clipboard_after_unicode": clip_after_uni,
                "unicode_readback_ok": uni_readback_ok,
            },
            (
                f"Notepad focused ('{fg_title_after_focus}'), UIA controls={uia_elems.get('count', 0)}, "
                f"Ctrl+A/Ctrl+C verified ASCII={ascii_readback_ok}, Unicode={uni_readback_ok}."
            ),
        )

        # -----------------------------------------------------------------
        # S3: REAL WINDOWS SCREENSHOT CAPTURE
        # -----------------------------------------------------------------
        shot_name = f"interactive_accept_{int(time.time())}.png"
        shot_res = gui.take_screenshot(shot_name)
        shot_extrema = None
        shot_bytes = 0
        shot_nonblank = False
        if shot_res.get("success") and shot_res.get("filepath"):
            sp = Path(shot_res["filepath"])
            if sp.exists():
                shot_bytes = sp.stat().st_size
                from PIL import Image
                with Image.open(sp) as img:
                    shot_extrema = img.getextrema()
                if isinstance(shot_extrema, (list, tuple)) and len(shot_extrema) >= 3:
                    shot_nonblank = any(ch[0] != ch[1] for ch in shot_extrema[:3])

        s3_ok = bool(shot_res.get("success")) and shot_bytes > 1000 and shot_nonblank
        record(
            "S3_RealScreenshotCapture",
            "Actual Windows GDI screenshot capture",
            "PASS" if s3_ok else "FAIL",
            "real_gdi_screenshot",
            {
                "take_screenshot_res": shot_res,
                "file_bytes": shot_bytes,
                "rgb_extrema": shot_extrema,
                "has_real_pixel_variance": shot_nonblank,
            },
            f"Captured {shot_res.get('width')}x{shot_res.get('height')} screenshot ({shot_bytes} bytes), pixel_variance={shot_nonblank}.",
        )

        # -----------------------------------------------------------------
        # S4: WINDOW SNAPPING, MAXIMIZE/MINIMIZE & APP INTERACTION
        # -----------------------------------------------------------------
        win_snap_target = fg_title_after_focus or focus_query
        try:
            win32gui.SetForegroundWindow(spawned_hwnd)
        except Exception:
            pass
        rect_before = list(win32gui.GetWindowRect(spawned_hwnd)) if spawned_hwnd else None
        snap_left = os_tools.snap_window("left", win_snap_target)
        time.sleep(0.35)
        rect_left = list(win32gui.GetWindowRect(spawned_hwnd)) if spawned_hwnd else None

        snap_right = os_tools.snap_window("right", win_snap_target)
        time.sleep(0.35)
        rect_right = list(win32gui.GetWindowRect(spawned_hwnd)) if spawned_hwnd else None

        max_res = gui.maximize_active_window(win_snap_target)
        time.sleep(0.3)
        rect_max = list(win32gui.GetWindowRect(spawned_hwnd)) if spawned_hwnd else None

        min_res = gui.minimize_active_window(win_snap_target)
        time.sleep(0.3)
        is_iconic_after_min = bool(win32gui.IsIconic(spawned_hwnd)) if spawned_hwnd else False
        restore_foc = gui.focus_window(win_snap_target)
        time.sleep(0.2)

        geom_changed = bool(
            rect_left and rect_right and (
                rect_left != rect_right
                and (rect_right[0] > rect_left[0] or (rect_max and (rect_max[2] - rect_max[0]) > (rect_left[2] - rect_left[0])))
            )
        )

        pw_evidence: Dict[str, Any] = {"skipped": not run_browser_check}
        pw_ok = True
        if run_browser_check:
            old_cdp = os.environ.get("TARS_BROWSER_CDP_PORT")
            os.environ["TARS_BROWSER_CDP_PORT"] = "59223"
            httpd = socketserver.TCPServer(("127.0.0.1", 0), _MiniHubHandler)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                b_nav = ba.browser_navigate(f"http://127.0.0.1:{port}/")
                b_clk = ba.browser_click_element("#okBtn")
                b_txt = ba.browser_extract_text("#out")
                pw_ok = bool(b_nav.get("success") and b_clk.get("success") and b_txt.get("text") == "SIGNED_OFF_DOM")
                pw_evidence = {"navigate": b_nav, "click": b_clk, "extract": b_txt}
            finally:
                try:
                    ba.browser_close()
                except Exception:
                    pass
                httpd.shutdown()
                httpd.server_close()
                if old_cdp is None:
                    os.environ.pop("TARS_BROWSER_CDP_PORT", None)
                else:
                    os.environ["TARS_BROWSER_CDP_PORT"] = old_cdp

        s4_ok = (
            bool(snap_left.get("success"))
            and bool(snap_right.get("success"))
            and bool(max_res.get("success"))
            and bool(min_res.get("success"))
            and bool(restore_foc.get("success"))
            and geom_changed
            and pw_ok
        )
        record(
            "S4_WindowSnappingAndAppInteraction",
            "Window snapping, maximize/minimize & app interaction",
            "PASS" if s4_ok else "FAIL",
            "winsta0_default_hwnd_rect",
            {
                "rect_before": rect_before,
                "snap_left": snap_left,
                "rect_left": rect_left,
                "snap_right": snap_right,
                "rect_right": rect_right,
                "maximize": max_res,
                "rect_max": rect_max,
                "minimize": min_res,
                "is_iconic_after_min": is_iconic_after_min,
                "restore_focus": restore_foc,
                "geometry_verified_changed": geom_changed,
                "playwright_check": pw_evidence,
            },
            (
                f"Rect transitions before={rect_before}, left={rect_left}, right={rect_right}, "
                f"max={rect_max}, iconic={is_iconic_after_min}, pw_ok={pw_ok}."
            ),
        )
    finally:
        if spawned_hwnd:
            _clear_notepad_buffer_and_close(spawned_hwnd)
        _terminate_new_pids(before_np, {"notepad.exe"})
        if isinstance(orig_clip, dict) and orig_clip.get("success") and isinstance(orig_clip.get("content"), str):
            os_tools.write_clipboard(orig_clip["content"])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    print(f"\nSaved interactive desktop acceptance evidence -> {output_path}", flush=True)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="TARS Interactive WinSta0\\Default Desktop Acceptance Runner")
    parser.add_argument(
        "--output",
        default=str(ROOT / "logs" / "interactive_desktop_acceptance_results.json"),
        help="Path to write JSON evidence report (default: logs/interactive_desktop_acceptance_results.json)",
    )
    parser.add_argument(
        "--skip-browser",
        action="store_true",
        help="Skip Playwright Brave check during interactive desktop sign-off.",
    )
    args = parser.parse_args()

    res = run_interactive_acceptance(Path(args.output), run_browser_check=not args.skip_browser)
    statuses = [s["status"] for s in res.get("scenarios", [])]
    if all(st == "PASS" for st in statuses) and statuses:
        return 0
    if any(st == "BLOCKED_BY_SANDBOX_DESKTOP" for st in statuses):
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
