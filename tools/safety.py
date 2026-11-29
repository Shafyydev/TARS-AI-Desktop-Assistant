"""Safety and security validator for TARS execution commands."""
import json
import re
import time
from pathlib import Path
from typing import Tuple, Optional, List, Dict, Any

# In-memory safety audit trail (most recent first, capped).
_SAFETY_AUDIT_LOG: List[Dict[str, Any]] = []
_SAFETY_AUDIT_CAP = 500


def _record_audit(command: str, allowed: bool, requires_confirmation: bool, reason: str) -> None:
    entry = {
        "timestamp": time.time(),
        "command": (command or "")[:200],
        "allowed": bool(allowed),
        "requires_confirmation": bool(requires_confirmation),
        "reason": reason,
    }
    _SAFETY_AUDIT_LOG.append(entry)
    if len(_SAFETY_AUDIT_LOG) > _SAFETY_AUDIT_CAP:
        del _SAFETY_AUDIT_LOG[: len(_SAFETY_AUDIT_LOG) - _SAFETY_AUDIT_CAP]


def get_safety_audit_log(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Returns a copy of the safety audit trail (newest last)."""
    if limit is None:
        return list(_SAFETY_AUDIT_LOG)
    return list(_SAFETY_AUDIT_LOG[-limit:])


def clear_safety_audit_log() -> None:
    _SAFETY_AUDIT_LOG.clear()


class SafetyValidator:
    """Validates commands and actions to prevent unintended system destruction."""

    def __init__(self, config_path: Optional[Path] = None):
        if config_path is None:
            config_path = Path(__file__).resolve().parent.parent / "config" / "safety_rules.json"
        
        self.config_path = config_path
        self.blocked_commands = []
        self.confirmation_patterns = []
        self.protected_paths = []
        self._load_rules()

    def _load_rules(self) -> None:
        """Loads safety rules from JSON configuration."""
        if self.config_path.exists():
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.blocked_commands = [c.lower().strip() for c in data.get("blocked_commands", [])]
                    self.confirmation_patterns = [
                        re.compile(p, re.IGNORECASE) for p in data.get("confirmation_required_patterns", [])
                    ]
                    self.protected_paths = [p.lower() for p in data.get("protected_paths", [])]
            except Exception as e:
                print(f"[Warning] Failed to load safety rules: {e}")

    @staticmethod
    def _normalize(text: str) -> str:
        """Normalizes whitespace and case for reliable matching."""
        return re.sub(r"\s+", " ", text.strip()).lower()

    def evaluate_command(self, command: str) -> Tuple[bool, bool, str]:
        """
        Evaluates a shell/OS command (fail-closed on missing, empty, or non-string input).
        
        Returns:
            (is_allowed: bool, requires_confirmation: bool, reason: str)
        """
        if not isinstance(command, str) or not command.strip():
            _record_audit(command if isinstance(command, str) else "", False, True, "Empty or malformed command rejected by safety protocol.")
            return False, True, "Empty or malformed command rejected by safety protocol."

        cmd_clean = self._normalize(command)

        # 1. Check outright blocked commands
        for blocked in self.blocked_commands:
            normalized_blocked = self._normalize(blocked)
            if normalized_blocked in cmd_clean:
                _record_audit(command, False, False, f"Command contains blocked destructive sequence: '{blocked}'")
                return False, False, f"Command contains blocked destructive sequence: '{blocked}'"

        # 2. Check protected system paths
        for path in self.protected_paths:
            normalized_path = self._normalize(path)
            if normalized_path in cmd_clean and any(destructive in cmd_clean for destructive in ["rm", "del", "remove", "rd"]):
                _record_audit(command, False, False, f"Attempted deletion targeting protected system path: '{path}'")
                return False, False, f"Attempted deletion targeting protected system path: '{path}'"

        # 3. Check patterns that require human confirmation
        for pattern in self.confirmation_patterns:
            if pattern.search(cmd_clean) or pattern.search(command):
                _record_audit(command, True, True, f"Command matches sensitive pattern '{pattern.pattern}'. Confirmation required.")
                return True, True, f"Command matches sensitive pattern '{pattern.pattern}'. Confirmation required."

        _record_audit(command, True, False, "Command is safe to execute.")
        return True, False, "Command is safe to execute."


_default_safety_validator = SafetyValidator()


def check_safety_rules(command: str) -> Tuple[bool, str, bool]:
    """
    Evaluates a command against safety rules.
    Returns:
        (is_allowed: bool, reason: str, requires_confirmation: bool)
    """
    is_allowed, req_confirm, reason = _default_safety_validator.evaluate_command(command)
    return is_allowed, reason, req_confirm

