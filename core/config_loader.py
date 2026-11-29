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


def validate_startup_config(
    config_path: Optional[Path] = None,
    safety_rules_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Validates configuration files, safety rule schema, and system prerequisites cleanly at boot.
    Never exposes or returns raw credentials/API keys.
    """
    import json
    import psutil

    cfg_target = Path(config_path) if config_path is not None else DEFAULT_SETTINGS_PATH
    rules_target = (
        Path(safety_rules_path)
        if safety_rules_path is not None
        else Path(__file__).resolve().parent.parent / "config" / "safety_rules.json"
    )
    errors: list[str] = []
    warnings: list[str] = []

    raw_cfg: Dict[str, Any] = {}
    if not cfg_target.exists():
        errors.append(f"Missing config file: {cfg_target}")
    else:
        raw_cfg = load_settings(cfg_target)
        if not raw_cfg:
            errors.append(f"Config file is empty or invalid YAML: {cfg_target}")

    llm_cfg = raw_cfg.get("llm") if isinstance(raw_cfg.get("llm"), dict) else {}
    provider = str(llm_cfg.get("provider") or "").strip().lower()
    model = str(llm_cfg.get("model") or "").strip()
    if provider not in {"groq", "nvidia", "bedrock"}:
        errors.append(f"Unsupported configured llm.provider '{provider or 'missing'}'.")
    if not model:
        warnings.append("llm.model is empty in settings.yaml; backend default will apply.")

    routing_cfg = llm_cfg.get("routing") if isinstance(llm_cfg.get("routing"), dict) else {}
    if isinstance(routing_cfg, dict):
        for key in ("default_provider", "complex_provider", "vision_provider"):
            val = str(routing_cfg.get(key) or "").strip().lower()
            if val and val not in {"groq", "nvidia", "bedrock"}:
                errors.append(f"Unsupported llm.routing.{key} '{val}'.")
        try:
            threshold = int(routing_cfg.get("complexity_threshold", 60))
            if threshold < 0 or threshold > 100:
                warnings.append("llm.routing.complexity_threshold should be between 0 and 100.")
        except (TypeError, ValueError):
            warnings.append("llm.routing.complexity_threshold must be an integer.")
        try:
            max_cost = float(routing_cfg.get("max_cost_per_task_usd", 0.0))
            if max_cost < 0:
                warnings.append("llm.routing.max_cost_per_task_usd must be non-negative.")
        except (TypeError, ValueError):
            warnings.append("llm.routing.max_cost_per_task_usd must be numeric.")
        policy = str(routing_cfg.get("fallback_policy") or "configured").strip().lower()
        if policy not in {"none", "configured"}:
            errors.append(f"Unsupported llm.routing.fallback_policy '{policy}'.")

    if not rules_target.exists():
        errors.append(f"Missing safety rules file: {rules_target}")
    else:
        try:
            rules_data = json.loads(rules_target.read_text(encoding="utf-8"))
            if not isinstance(rules_data, dict) or not rules_data.get("blocked_commands"):
                warnings.append("safety_rules.json defines no blocked_commands.")
        except Exception as exc:
            errors.append(f"Invalid safety_rules.json: {exc}")

    disk_free_gb: Optional[float] = None
    try:
        du = psutil.disk_usage(str(cfg_target.parent))
        disk_free_gb = round(du.free / (1024 ** 3), 2)
        if disk_free_gb < 0.5:
            warnings.append(f"Low disk free space ({disk_free_gb} GB).")
    except Exception:
        pass

    exec_cfg = get_execution_settings(cfg_target)
    voice_cfg = get_voice_settings(cfg_target)

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "provider": provider,
            "model": model,
            "powershell_timeout_seconds": exec_cfg["powershell_timeout_seconds"],
            "safety_strict_mode": exec_cfg["safety_strict_mode"],
            "tts_engine": voice_cfg["tts_engine"],
            "disk_free_gb": disk_free_gb,
        },
    }
