import unittest
from unittest.mock import patch, MagicMock

from tools.ui_automation import (
    _retry_call,
    click_ui_element_resilient,
    type_into_ui_element_resilient,
    click_ui_element,
    type_into_ui_element,
)
from tools.browser_automation import (
    browser_wait_for_selector,
    reset_browser_session,
    browser_close,
)


class TestRetryCall(unittest.TestCase):
    def test_success_first_attempt(self):
        fn = MagicMock(return_value={"success": True, "message": "ok"})
        res = _retry_call(fn, "arg", retries=3, delay=0)
        self.assertTrue(res["success"])
        self.assertEqual(fn.call_count, 1)

    def test_transient_failure_then_success(self):
        fn = MagicMock(side_effect=[
            {"success": False, "error": "transient"},
            {"success": True, "message": "ok"},
        ])
        res = _retry_call(fn, retries=3, delay=0)
        self.assertTrue(res["success"])
        self.assertEqual(fn.call_count, 2)

    def test_retry_exhaustion(self):
        fn = MagicMock(return_value={"success": False, "error": "fail"})
        res = _retry_call(fn, retries=3, delay=0)
        self.assertFalse(res["success"])
        self.assertEqual(fn.call_count, 3)

    def test_exception_recorded(self):
        fn = MagicMock(side_effect=RuntimeError("boom"))
        res = _retry_call(fn, retries=2, delay=0)
        self.assertFalse(res["success"])
        self.assertIn("boom", res["error"])
        self.assertEqual(fn.call_count, 2)

    def test_bounds_retries_minimum_one(self):
        fn = MagicMock(return_value={"success": False, "error": "fail"})
        res = _retry_call(fn, retries=0, delay=0)
        self.assertFalse(res["success"])
        self.assertEqual(fn.call_count, 1)

    def test_no_duplicate_after_success(self):
        fn = MagicMock(side_effect=[
            {"success": True, "message": "ok"},
            {"success": True, "message": "duplicate"},
        ])
        res = _retry_call(fn, retries=3, delay=0)
        self.assertEqual(fn.call_count, 1)


class TestClickResilient(unittest.TestCase):
    def test_success(self):
        with patch("tools.ui_automation.click_ui_element", return_value={"success": True, "message": "clicked"}) as m:
            res = click_ui_element_resilient("OK", window_title="Dlg", retries=2)
            self.assertTrue(res["success"])
            self.assertEqual(m.call_count, 1)

    def test_transient_then_success(self):
        with patch("tools.ui_automation.click_ui_element", side_effect=[
            {"success": False, "error": "transient"},
            {"success": True, "message": "clicked"},
        ]) as m:
            res = click_ui_element_resilient("OK", retries=3)
            self.assertTrue(res["success"])
            self.assertEqual(m.call_count, 2)

    def test_exhausted(self):
        with patch("tools.ui_automation.click_ui_element", return_value={"success": False, "error": "fail"}) as m:
            res = click_ui_element_resilient("OK", retries=2)
            self.assertFalse(res["success"])
            self.assertEqual(m.call_count, 2)


class TestTypeResilient(unittest.TestCase):
    def test_success(self):
        with patch("tools.ui_automation.type_into_ui_element", return_value={"success": True, "message": "typed"}) as m:
            res = type_into_ui_element_resilient("Edit", "hi", retries=2)
            self.assertTrue(res["success"])
            self.assertEqual(m.call_count, 1)

    def test_transient_then_success(self):
        with patch("tools.ui_automation.type_into_ui_element", side_effect=[
            {"success": False, "error": "transient"},
            {"success": True, "message": "typed"},
        ]) as m:
            res = type_into_ui_element_resilient("Edit", "hi", retries=3)
            self.assertTrue(res["success"])
            self.assertEqual(m.call_count, 2)

    def test_exhausted(self):
        with patch("tools.ui_automation.type_into_ui_element", return_value={"success": False, "error": "fail"}) as m:
            res = type_into_ui_element_resilient("Edit", "hi", retries=2)
            self.assertFalse(res["success"])
            self.assertEqual(m.call_count, 2)


class TestBrowserWaitForSelector(unittest.TestCase):
    def test_session_unavailable(self):
        with patch("tools.browser_automation._page", None):
            res = browser_wait_for_selector("#x", timeout=1)
            self.assertFalse(res["success"])
            self.assertIn("No active browser page", res["error"])

    def test_selector_appears(self):
        fake_page = MagicMock()
        fake_page.is_closed.return_value = False
        fake_page.wait_for_selector.return_value = None
        with patch("tools.browser_automation._page", fake_page):
            res = browser_wait_for_selector("#ready", timeout=2)
            self.assertTrue(res["success"])
            fake_page.wait_for_selector.assert_called_once()

    def test_timeout(self):
        fake_page = MagicMock()
        fake_page.is_closed.return_value = False
        fake_page.wait_for_selector.side_effect = Exception("Timeout")
        with patch("tools.browser_automation._page", fake_page):
            res = browser_wait_for_selector("#nope", timeout=1)
            self.assertFalse(res["success"])

    def test_closed_page(self):
        fake_page = MagicMock()
        fake_page.is_closed.return_value = True
        with patch("tools.browser_automation._page", fake_page):
            res = browser_wait_for_selector("#x", timeout=1)
            self.assertFalse(res["success"])


class TestResetBrowserSession(unittest.TestCase):
    def test_successful_reset(self):
        with patch("tools.browser_automation.browser_close", return_value={"success": True, "message": "closed"}) as bc:
            with patch("tools.browser_automation._browser", MagicMock()):
                res = reset_browser_session()
                self.assertTrue(res["success"])
                bc.assert_called_once()

    def test_repeated_reset(self):
        with patch("tools.browser_automation.browser_close", return_value={"success": True, "message": "closed"}):
            r1 = reset_browser_session()
            r2 = reset_browser_session()
            self.assertTrue(r1["success"])
            self.assertTrue(r2["success"])

    def test_cleanup_failure_propagated(self):
        with patch("tools.browser_automation.browser_close", return_value={"success": False, "error": "boom"}):
            res = reset_browser_session()
            self.assertFalse(res["success"])
            self.assertIn("boom", res["error"])

    def test_no_stale_references_after_reset(self):
        import tools.browser_automation as ba
        with patch("tools.browser_automation.browser_close", return_value={"success": True, "message": "closed"}):
            reset_browser_session()
            self.assertIsNone(ba._page)
            self.assertIsNone(ba._browser)
            self.assertIsNone(ba._context)
            self.assertIsNone(ba._playwright)


if __name__ == "__main__":
    unittest.main()
