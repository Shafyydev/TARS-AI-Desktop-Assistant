import unittest
from unittest.mock import patch, MagicMock

from tools.os_tools import (
    _validate_launch_command,
    _spawn_launch_process,
    _wrap_detached_start_cmd,
)
from tools.safety import (
    SafetyValidator,
    get_safety_audit_log,
    clear_safety_audit_log,
    check_safety_rules,
)


class TestLaunchCommandValidation(unittest.TestCase):
    def test_metacharacters_rejected_string(self):
        for ch in ["&", "|", ";", "`", "$", "(", ")", "<", ">", "^", "%", "\r", "\n", "\t"]:
            with self.assertRaises(ValueError):
                _validate_launch_command(f"start notepad {ch} calc")

    def test_null_byte_rejected(self):
        with self.assertRaises(ValueError):
            _validate_launch_command("notepad\x00calc")

    def test_metacharacters_rejected_list(self):
        with self.assertRaises(ValueError):
            _validate_launch_command(["cmd.exe", "/c", "echo", "a&b"])
        with self.assertRaises(ValueError):
            _validate_launch_command(("notepad", "foo|bar"))

    def test_null_byte_rejected_list(self):
        with self.assertRaises(ValueError):
            _validate_launch_command(["notepad", "a\x00b"])

    def test_legitimate_paths_accepted(self):
        _validate_launch_command("notepad.exe")
        _validate_launch_command(r"C:\Program Files\App\app.exe")
        _validate_launch_command(["explorer.exe", r"C:\Users\acer\Documents"])
        _validate_launch_command("start \"\" \"brave\"")

    def test_wrap_then_validate_consistent(self):
        wrapped = _wrap_detached_start_cmd("notepad")
        _validate_launch_command(wrapped)
        self.assertTrue(wrapped.lower().startswith("start"))

    def test_spawn_rejects_metachar_before_popen(self):
        with patch("tools.os_tools.subprocess.Popen") as mock_popen:
            with self.assertRaises(ValueError):
                _spawn_launch_process("notepad & calc", shell=True)
            mock_popen.assert_not_called()

    def test_spawn_rejects_post_wrap_metachar(self):
        with patch("tools.os_tools.subprocess.Popen") as mock_popen:
            with self.assertRaises(ValueError):
                _spawn_launch_process("a&b", shell=True)
            mock_popen.assert_not_called()

    def test_spawn_list_shell_false_calls_popen(self):
        with patch("tools.os_tools.subprocess.Popen") as mock_popen:
            mock_popen.return_value = MagicMock()
            proc = _spawn_launch_process(["explorer.exe", "C:\\Windows"], shell=False)
            self.assertIsNotNone(proc)
            mock_popen.assert_called_once()


class TestSafetyAuditLog(unittest.TestCase):
    def setUp(self):
        clear_safety_audit_log()
        self.safety = SafetyValidator()

    def tearDown(self):
        clear_safety_audit_log()

    def test_allowed_decision_recorded(self):
        is_allowed, req_confirm, reason = self.safety.evaluate_command("Get-Process")
        self.assertTrue(is_allowed)
        self.assertFalse(req_confirm)
        log = get_safety_audit_log()
        self.assertEqual(len(log), 1)
        self.assertTrue(log[0]["allowed"])
        self.assertFalse(log[0]["requires_confirmation"])

    def test_blocked_decision_recorded(self):
        is_allowed, req_confirm, reason = self.safety.evaluate_command("rmdir /s /q c:\\windows")
        self.assertFalse(is_allowed)
        log = get_safety_audit_log()
        self.assertEqual(len(log), 1)
        self.assertFalse(log[0]["allowed"])

    def test_confirmation_required_recorded(self):
        is_allowed, req_confirm, reason = self.safety.evaluate_command("git reset --hard HEAD~1")
        self.assertTrue(is_allowed)
        self.assertTrue(req_confirm)
        log = get_safety_audit_log()
        self.assertEqual(len(log), 1)
        self.assertTrue(log[0]["requires_confirmation"])

    def test_empty_command_recorded(self):
        is_allowed, req_confirm, reason = self.safety.evaluate_command("")
        self.assertFalse(is_allowed)
        log = get_safety_audit_log()
        self.assertEqual(len(log), 1)

    def test_clear_and_retrieve_limit(self):
        self.safety.evaluate_command("Get-Process")
        self.safety.evaluate_command("Get-Service")
        self.assertEqual(len(get_safety_audit_log()), 2)
        self.assertEqual(len(get_safety_audit_log(limit=1)), 1)
        clear_safety_audit_log()
        self.assertEqual(len(get_safety_audit_log()), 0)

    def test_check_safety_rules_returns_tuple(self):
        allowed, reason, req = check_safety_rules("Get-Process")
        self.assertTrue(allowed)
        self.assertFalse(req)


if __name__ == "__main__":
    unittest.main()
