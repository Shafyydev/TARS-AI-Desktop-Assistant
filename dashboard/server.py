"""FastAPI backend for the TARS dashboard (no changes to existing TARS modules)."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Ensure project root is importable and cwd for relative paths (memory.db, logs, config)
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in os.sys.path:
    os.sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import tools  # noqa: E402
from core.brain import TARSAgent  # noqa: E402
from core.scheduler import get_default_scheduler  # noqa: E402

app = FastAPI(title="TARS Dashboard", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://127.0.0.1:8000", "http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
_agent_lock = threading.Lock()
_agent: Optional[TARSAgent] = None

# Interactive voice runtime mute sync between terminal voice loop and dashboard UI.
_voice_runtime_active = False
_mic_muted = False
_voice_speaker: Any = None
_ui_opened_event = threading.Event()

# Interactive confirmation state for destructive tools invoked from the dashboard.
_confirm_event = threading.Event()
_confirm_result = False
_confirm_pending: Optional[Dict[str, Any]] = None


def register_voice_runtime(active: bool = True, speaker: Any = None, agent: Any = None) -> None:
    """Registers the main.py voice loop runtime and shared agent with the dashboard server."""
    global _voice_runtime_active, _voice_speaker, _agent
    _voice_runtime_active = bool(active)
    if speaker is not None:
        _voice_speaker = speaker
    if agent is not None:
        with _agent_lock:
            _agent = agent


def reset_ui_open_signal() -> None:
    """Clears the dashboard-rendered readiness signal before opening a browser tab."""
    _ui_opened_event.clear()


def wait_for_ui_open(timeout: float = 2.5) -> bool:
    """Waits briefly until the dashboard frontend mounts and requests initial status."""
    return _ui_opened_event.wait(timeout=timeout)


def is_mic_muted() -> bool:
    """Returns True when the user muted microphone listening from the dashboard."""
    return _mic_muted


def _current_voice_snapshot() -> Dict[str, Any]:
    """Returns live speaker status & normalized energy envelope combined with mic mute state."""
    speaking = False
    level = 0.0
    if _voice_speaker is not None:
        try:
            st = _voice_speaker.current_voice_state()
            speaking = bool(st.get("speaking", False))
            level = float(st.get("level", 0.0))
        except Exception:
            speaking = bool(getattr(_voice_speaker, "is_speaking", False))
            level = 0.65 if speaking else 0.0
    return {
        "speaking": speaking,
        "level": level,
        "muted": _mic_muted,
        "runtime_active": _voice_runtime_active,
    }


def _dashboard_confirm(tool_name: str, arguments: dict) -> bool:
    global _confirm_pending, _confirm_result
    _confirm_pending = {"tool": tool_name, "arguments": arguments}
    _confirm_event.clear()
    _confirm_result = False
    # Block (up to 60s) for an explicit /api/confirm call from the client.
    _confirm_event.wait(timeout=60.0)
    pending = _confirm_pending
    _confirm_pending = None
    return bool(_confirm_result)


class ChatRequest(BaseModel):
    prompt: str


class ConfirmRequest(BaseModel):
    approved: bool = False


class MicStateRequest(BaseModel):
    muted: bool = False


def get_agent() -> TARSAgent:
    global _agent
    if _agent is None:
        with _agent_lock:
            if _agent is None:
                _agent = TARSAgent()
                _agent.set_confirmation_callback(_dashboard_confirm)
    return _agent


def _read_jsonl_tail(path: Path, limit: int = 50) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return []
    items: List[Dict[str, Any]] = []
    for line in lines[-limit:]:
        line = line.strip()
        if not line:
            continue
        try:
            items.append(json.loads(line))
        except Exception:
            items.append({"raw": line})
    return list(reversed(items))


def _sqlite_rows(db_path: Path, query: str, params: tuple = ()) -> List[Dict[str, Any]]:
    if not db_path.exists():
        return []
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    try:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute(query, params)
        rows = cur.fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {"ok": True, "service": "tars-dashboard", "time": datetime.now().isoformat()}


@app.get("/api/status")
def status() -> Dict[str, Any]:
    _ui_opened_event.set()
    agent = get_agent()
    telemetry = {}
    try:
        telemetry = tools.get_system_telemetry()
    except Exception as e:
        telemetry = {"error": str(e)}
    p = agent.settings.get("personality", {})
    orch_llm = getattr(getattr(agent, "orchestrator", None), "llm", None)
    return {
        "online": True,
        "assistant": agent.settings.get("assistant", {"name": "TARS"}),
        "personality": {
            "humor": int(float(p.get("humor", 0.75)) * 100),
            "honesty": int(float(p.get("honesty", 0.90)) * 100),
            "sarcasm": int(float(p.get("sarcasm", 0.60)) * 100),
        },
        "llm": {
            "provider": getattr(orch_llm, "provider", None) or agent.settings.get("llm", {}).get("provider"),
            "model": getattr(orch_llm, "model", None) or agent.settings.get("llm", {}).get("model"),
            "available": bool(getattr(orch_llm, "available", lambda: False)()),
            "supports_vision": bool(getattr(orch_llm, "supports_vision", lambda: False)()),
        },
        "telemetry": telemetry,
        "mic": {"muted": _mic_muted, "runtime_active": _voice_runtime_active},
        "voice": _current_voice_snapshot(),
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "cwd": str(Path.cwd()),
    }


@app.get("/api/voice")
def get_voice_telemetry() -> Dict[str, Any]:
    """Returns instantaneous TARS voice output state and normalized audio level."""
    return _current_voice_snapshot()


@app.websocket("/ws/voice")
async def voice_telemetry_stream(websocket: WebSocket) -> None:
    """Streams ~30Hz live TARS speech amplitude and status updates to the 3D hologram orb."""
    await websocket.accept()
    last_sent: Optional[Dict[str, Any]] = None
    last_ts = 0.0
    try:
        while True:
            snap = _current_voice_snapshot()
            now = time.monotonic()
            changed = (
                last_sent is None
                or snap["speaking"] != last_sent["speaking"]
                or snap["muted"] != last_sent["muted"]
                or snap["runtime_active"] != last_sent["runtime_active"]
            )
            if snap["speaking"] or changed or (now - last_ts) >= 0.25:
                await websocket.send_json(snap)
                last_sent = snap
                last_ts = now
            await asyncio.sleep(0.02)
    except (WebSocketDisconnect, Exception):
        pass


@app.get("/api/mic")
def get_mic_state() -> Dict[str, Any]:
    """Returns current dashboard/runtime microphone mute state."""
    return {"muted": _mic_muted, "runtime_active": _voice_runtime_active}


@app.post("/api/mic")
def set_mic_state(req: MicStateRequest) -> Dict[str, Any]:
    """Mutes or unmutes hands-free microphone listening across UI and backend."""
    global _mic_muted
    _mic_muted = bool(req.muted)
    if _mic_muted and _voice_speaker is not None:
        try:
            _voice_speaker.stop()
        except Exception:
            pass
    return {"muted": _mic_muted, "runtime_active": _voice_runtime_active}


@app.get("/api/history")
def history(limit: int = 30) -> Dict[str, Any]:
    limit = max(1, min(limit, 200))
    rows = _sqlite_rows(
        ROOT / "memory.db",
        "SELECT id, timestamp, role, content, tool_calls FROM conversation_history ORDER BY id DESC LIMIT ?",
        (limit,),
    )
    for r in rows:
        tc = r.get("tool_calls")
        if isinstance(tc, str):
            try:
                r["tool_calls"] = json.loads(tc or "[]")
            except Exception:
                r["tool_calls"] = []
        ts = r.get("timestamp")
        if ts:
            try:
                r["datetime"] = datetime.fromtimestamp(float(ts)).isoformat()
            except Exception:
                r["datetime"] = None
    return {"items": list(reversed(rows))}


@app.get("/api/preferences")
def preferences() -> Dict[str, Any]:
    rows = _sqlite_rows(
        ROOT / "memory.db",
        "SELECT key, value, updated_at FROM user_memories ORDER BY updated_at DESC",
    )
    for r in rows:
        v = r.get("value")
        if isinstance(v, str):
            try:
                r["value"] = json.loads(v)
            except Exception:
                pass
    return {"items": rows}


@app.get("/api/tool-logs")
def tool_logs(limit: int = 50) -> Dict[str, Any]:
    limit = max(1, min(limit, 200))
    items = _read_jsonl_tail(ROOT / "logs" / "tool_calls.jsonl", limit=limit)
    return {"items": items}


@app.get("/api/reminders")
def reminders() -> Dict[str, Any]:
    try:
        scheduler = get_default_scheduler()
        items = scheduler.list_reminders()
        return {"success": True, "items": items}
    except Exception as e:
        return {"success": False, "error": str(e), "items": []}


@app.get("/api/screenshot")
def screenshot() -> Any:
    try:
        res = tools.take_screenshot()
        path = (res.get("filepath") or res.get("path")) if isinstance(res, dict) else None
        if path and Path(path).exists():
            return FileResponse(path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    raise HTTPException(status_code=404, detail="Screenshot unavailable")


@app.get("/api/confirm/pending")
def confirm_pending() -> Dict[str, Any]:
    """Returns the destructive action currently awaiting confirmation (if any)."""
    return {"pending": _confirm_pending}


@app.post("/api/confirm")
def confirm(req: ConfirmRequest) -> Dict[str, Any]:
    """Approves or rejects the destructive action currently awaiting confirmation."""
    global _confirm_result
    _confirm_result = bool(req.approved)
    _confirm_event.set()
    return {"approved": _confirm_result}


@app.post("/api/chat")
def chat(req: ChatRequest) -> Dict[str, Any]:
    prompt = (req.prompt or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt is required")
    agent = get_agent()
    statuses: List[str] = []

    def on_status(msg: str) -> None:
        statuses.append(msg)

    t0 = time.time()
    with _agent_lock:
        result = agent.run_agent_loop(prompt, on_status_update=on_status)
    elapsed = round(time.time() - t0, 3)
    # Ensure JSON-serializable result
    try:
        json.dumps(result, default=str)
        safe_result = result
    except Exception:
        safe_result = json.loads(json.dumps(result, default=str))
    return {
        "prompt": prompt,
        "response": safe_result.get("response"),
        "success": safe_result.get("success"),
        "steps": safe_result.get("steps", []),
        "statuses": statuses,
        "duration_sec": elapsed,
    }


class ProviderSwitchRequest(BaseModel):
    provider: str
    model: Optional[str] = None


@app.get("/api/providers")
def providers() -> Dict[str, Any]:
    """Returns the status of all configured LLM backends."""
    try:
        from core.llm_provider import LLMProvider
        statuses = LLMProvider.list_provider_statuses()
        agent = get_agent()
        current = {
            "provider": getattr(agent.orchestrator.llm, "provider", None),
            "model": getattr(agent.orchestrator.llm, "model", None),
        }
        return {"success": True, "current": current, "providers": statuses}
    except Exception as e:
        return {"success": False, "error": str(e), "providers": []}


@app.post("/api/switch-provider")
def switch_provider(req: ProviderSwitchRequest) -> Dict[str, Any]:
    """Switches the active LLM provider at runtime."""
    agent = get_agent()
    try:
        result = agent.orchestrator.llm.switch_provider(req.provider, req.model)
        return dict(result)
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/cancel-task")
def cancel_task() -> Dict[str, Any]:
    """Cancels the currently running orchestrated task."""
    agent = get_agent()
    try:
        agent.orchestrator.cancel()
        return {"success": True, "message": "Task cancellation requested."}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/tools")
def list_tools() -> Dict[str, Any]:
    """Returns the list of all registered tool names."""
    agent = get_agent()
    names = sorted(agent.tool_registry.keys())
    return {"success": True, "count": len(names), "tools": names}


@app.get("/api/tasks")
def get_tasks() -> Dict[str, Any]:
    """Returns current task state, session history, interrupted checkpoints, and recent snapshots."""
    agent = get_agent()
    orch = getattr(agent, "orchestrator", None)
    current = orch.current_task.to_dict() if orch and getattr(orch, "current_task", None) else None
    history = [t.to_dict() for t in (getattr(orch, "task_history", [])[-10:] if orch else [])]
    interrupted = orch.get_interrupted_tasks(limit=10) if orch and hasattr(orch, "get_interrupted_tasks") else []
    mem = getattr(agent, "memory", None)
    snapshots = mem.get_recent_task_snapshots(limit=10) if mem and hasattr(mem, "get_recent_task_snapshots") else []
    return {
        "success": True,
        "current_task": current,
        "history": history,
        "interrupted_tasks": interrupted,
        "recent_snapshots": snapshots,
    }


@app.get("/api/diagnostics")
def get_diagnostics() -> Dict[str, Any]:
    """Runs non-destructive startup config, voice, browser, and memory readiness checks."""
    from core.config_loader import validate_startup_config
    from tools.browser_automation import get_browser_session_status

    agent = get_agent()
    mem = getattr(agent, "memory", None)
    orch = getattr(agent, "orchestrator", None)
    return {
        "success": True,
        "startup_config": validate_startup_config(),
        "browser": get_browser_session_status(),
        "memory_schema_version": getattr(mem, "SCHEMA_VERSION", None),
        "interrupted_tasks_count": len(orch.get_interrupted_tasks()) if orch and hasattr(orch, "get_interrupted_tasks") else 0,
    }


@app.get("/")
def index() -> FileResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Dashboard UI not found")
    return FileResponse(
        index_path,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
        },
    )


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
