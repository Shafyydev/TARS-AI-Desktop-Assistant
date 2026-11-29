"""
Central configuration loader for TARS (`config/settings.yaml`).

Provides safe, normalized accessors for `llm`, `execution`, `voice`, and `memory`
configuration blocks so every YAML setting is consumed consistently without duplicating
file-parsing logic or raising on missing files.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_SETTINGS_PATH = Path(__file__).resolve().parent.parent / "config" / "settings.yaml"


def load_settings(config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Loads the raw YAML settings mapping, returning ``{}`` if missing or unreadable."""
    target = Path(config_path) if config_path is not None else DEFAULT_SETTINGS_PATH
    try:
        if not target.exists():
            return {}
        import yaml

        with open(target, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_llm_settings(config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Returns the ``llm`` configuration dictionary from settings.yaml."""
    block = load_settings(config_path).get("llm")
    return dict(block) if isinstance(block, dict) else {}


def get_execution_settings(config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Returns normalized ``execution`` configuration settings with safe defaults."""
    raw = load_settings(config_path).get("execution")
    cfg = raw if isinstance(raw, dict) else {}
    try:
        ps_timeout = max(5, min(int(cfg.get("powershell_timeout_seconds", 30)), 300))
    except (TypeError, ValueError):
        ps_timeout = 30
    return {
        "powershell_timeout_seconds": ps_timeout,
        "auto_focus_window": bool(cfg.get("auto_focus_window", True)),
        "enable_browser_headless": bool(cfg.get("enable_browser_headless", False)),
        "safety_strict_mode": bool(cfg.get("safety_strict_mode", True)),
    }


def get_voice_settings(config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Returns normalized ``voice`` configuration settings with safe defaults."""
    raw = load_settings(config_path).get("voice")
    cfg = raw if isinstance(raw, dict) else {}
    return {
        "tts_engine": str(cfg.get("tts_engine", "edge-tts") or "edge-tts").strip().lower(),
        "voice_name": str(cfg.get("voice_name", "en-US-JennyNeural") or "en-US-JennyNeural").strip(),
        "speech_rate": str(cfg.get("speech_rate", "+0%") or "+0%").strip(),
        "speech_pitch": str(cfg.get("speech_pitch", "+0Hz") or "+0Hz").strip(),
        "energy_threshold": int(cfg.get("energy_threshold", 350) or 350),
        "pause_threshold": float(cfg.get("pause_threshold", 0.7) or 0.7),
    }
